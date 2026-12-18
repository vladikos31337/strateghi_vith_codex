"""Authoritative turn snapshots and private live-history projections."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from .events import freeze

SCHEMA_VERSION = 1


def _actor_exists(state, actor):
    return isinstance(actor, (str, int)) and not isinstance(actor, bool) and actor in state.factions


def _legacy_id(state):
    data = [state.settings.seed, state.settings.map_size, state.board.faction_ids,
            state.turn_order, state.turn_number, state.round_number, state.revision,
            state.board.owner, state.board.power,
            [(actor, state.factions[actor].gold, state.factions[actor].controller,
              state.factions[actor].difficulty, state.factions[actor].personality)
             for actor in state.turn_order],
            {key: value for key, value in asdict(state.settings).items()
             if key not in {"display_speed", "sound_enabled"}}]
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "legacy-" + hashlib.sha256(encoded).hexdigest()


def _frame(state, actor, kind, losses, complete, previous=None):
    return {
        "kind": kind, "actor": actor, "turn": state.turn_number, "round": state.round_number,
        "territories": state.board.count_cells(actor), "income": state.board.calc_income(actor),
        "troops": sum(state.board.power[r][c] for r, c in state.board.territories[actor]),
        "combat_losses": losses if complete else None, "losses_since_origin": losses,
        "turn_losses": losses - (previous["losses_since_origin"] if previous else 0),
    }


def ensure_stats(state, *, loaded=False, game_id=None):
    if getattr(state, "_planning_only", False):
        return state.stats
    if state.stats.get("schema_version") == SCHEMA_VERSION:
        return state.stats
    complete = not loaded and state.turn_number == 1 and not state.events
    if game_id is not None:
        complete = True
    previous = state.stats
    state.stats = {
        "schema_version": SCHEMA_VERSION, "game_id": game_id or _legacy_id(state),
        "history_complete": complete, "origin": "initial" if complete else "loaded",
        "history": {}, "losses": {actor: 0 for actor in state.factions},
        "last_combat_event": len(state.events), "last_completed_turn": 0,
        "final": None, "recorded": False,
    }
    if previous:
        state.stats["legacy_payload"] = previous
    for actor in state.turn_order:
        state.stats["history"][actor] = [_frame(state, actor, state.stats["origin"], 0, complete)]
    return state.stats


def record_completed_turn(state, actor=None):
    if getattr(state, "_planning_only", False):
        return False
    actor = state.current_actor if actor is None else actor
    if not _actor_exists(state, actor) or actor != state.current_actor:
        raise ValueError("Можно завершить снимок только текущей стороны.")
    stats = ensure_stats(state)
    if state.turn_number <= stats["last_completed_turn"]:
        return False
    history = stats["history"][actor]
    history.append(_frame(state, actor, "turn", stats["losses"][actor],
                          stats["history_complete"], history[-1]))
    stats["last_completed_turn"] = state.turn_number
    return True


def record_combat(state, attacker, defender, combat, *, event_token):
    if getattr(state, "_planning_only", False):
        return False
    stats = ensure_stats(state)
    if type(event_token) is not int or event_token <= stats["last_combat_event"]:
        return False
    if not _actor_exists(state, attacker) or not _actor_exists(state, defender):
        raise ValueError("Неизвестный участник боя.")
    stats["losses"][attacker] += combat.attacker_losses
    stats["losses"][defender] += combat.defender_losses
    stats["last_combat_event"] = event_token
    return True


def history_for(state, viewer_id, faction_id=None):
    requested = viewer_id if faction_id is None else faction_id
    if (not _actor_exists(state, viewer_id) or not _actor_exists(state, requested)
            or requested != viewer_id and _ending(state) is None):
        return ()
    stats = ensure_stats(state)
    return tuple(freeze(frame) for frame in stats["history"][requested])


def current_stats(state, viewer_id):
    if not _actor_exists(state, viewer_id):
        raise ValueError("Неизвестная сторона статистики.")
    stats = ensure_stats(state)
    return freeze(_frame(state, viewer_id, "current", stats["losses"][viewer_id],
                         stats["history_complete"], stats["history"][viewer_id][-1]))


def result_category(state):
    scenario = getattr(state, "scenario", {})
    scenario_id = scenario.get("id", scenario.get("scenario_id", "")) if scenario else ""
    humans = sum(faction.controller == "human" for faction in state.factions.values())
    return {
        "map_size": state.board.size, "start_mode": state.settings.start_mode,
        "mode": "scenario" if scenario_id else "hotseat" if humans >= 2 else "conquest",
        "factions": len(state.factions),
        "difficulties": sorted(faction.difficulty for faction in state.factions.values()
                               if faction.controller == "bot"),
        "scenario_id": scenario_id,
    }


def _ending(state):
    scenario = getattr(state, "scenario", {})
    status = scenario.get("status")
    if status in {"won", "win", "lost", "loss"}:
        won = status in {"won", "win"}
        actor = scenario.get("human_id", scenario.get("player", scenario.get("actor", scenario.get("player_id"))))
        return actor if won else None, "scenario_win" if won else "scenario_loss"
    if state.winner is not None:
        return state.winner, "victory"
    return None


def finalize_game(state):
    if getattr(state, "_planning_only", False):
        return None
    ending = _ending(state)
    if ending is None:
        return None
    stats = ensure_stats(state)
    if stats["final"] is not None:
        return freeze(stats["final"])
    winner, outcome = ending
    results = []
    for actor in state.turn_order:
        history = stats["history"][actor]
        frame = _frame(state, actor, "end", stats["losses"][actor],
                       stats["history_complete"], history[-1])
        history.append(frame)
        results.append({**frame, "name": state.factions[actor].name,
                        "controller": state.factions[actor].controller,
                        "difficulty": state.factions[actor].difficulty,
                        "personality": state.factions[actor].personality})
    stats["final"] = {
        "game_id": stats["game_id"], "category": result_category(state), "winner": winner,
        "outcome": outcome, "turns": state.turn_number, "rounds": state.round_number,
        "history_complete": stats["history_complete"], "results": results,
    }
    state.phase = "finished"
    state.touch()
    return freeze(stats["final"])


def ended_results(state):
    if _ending(state) is None:
        return None
    summary = finalize_game(state)
    return freeze({**dict(summary), "history": state.stats["history"]})


def validate_statistics(state):
    stats = state.stats
    if not stats:
        return
    if "schema_version" not in stats:
        if any(key in stats for key in ("game_id", "history", "losses", "final", "last_completed_turn")):
            raise ValueError("Неполная схема статистики.")
        return  # Old opaque extensions are upgraded to a current-only baseline.
    if stats["schema_version"] != SCHEMA_VERSION or type(stats["schema_version"]) is not int:
        raise ValueError("Неподдерживаемая схема статистики.")
    required = {"schema_version", "game_id", "history_complete", "origin", "history", "losses",
                "last_combat_event", "last_completed_turn", "final", "recorded"}
    if not required <= set(stats):
        raise ValueError("Неполные поля статистики.")
    if not isinstance(stats["game_id"], str) or not stats["game_id"] or len(stats["game_id"]) > 100:
        raise ValueError("Некорректный ID партии.")
    if not isinstance(stats["history_complete"], bool) or not isinstance(stats["recorded"], bool):
        raise ValueError("Некорректные флаги статистики.")
    if stats["origin"] not in {"initial", "loaded"}:
        raise ValueError("Некорректное происхождение истории.")
    if stats["history_complete"] != (stats["origin"] == "initial"):
        raise ValueError("Неизвестная история не может называться полной.")
    for field in ("last_combat_event", "last_completed_turn"):
        maximum = len(state.events) if field == "last_combat_event" else state.turn_number
        if type(stats[field]) is not int or not 0 <= stats[field] <= maximum:
            raise ValueError("Некорректный токен статистики.")
    if (not isinstance(stats["history"], dict) or set(stats["history"]) != set(state.factions)
            or not isinstance(stats["losses"], dict) or set(stats["losses"]) != set(state.factions)):
        raise ValueError("Статистика содержит неверные стороны.")
    for actor, losses in stats["losses"].items():
        if isinstance(actor, bool) or not isinstance(actor, (str, int)):
            raise ValueError("Некорректный ID статистики.")
        if type(losses) is not int or losses < 0:
            raise ValueError("Некорректные боевые потери.")
        frames = stats["history"][actor]
        if not isinstance(frames, list) or not frames:
            raise ValueError("Пустая история стороны.")
        if not isinstance(frames[0], dict) or frames[0].get("kind") != stats["origin"]:
            raise ValueError("История не содержит исходного реального снимка.")
        if stats["history_complete"] and (frames[0].get("turn") != 1 or frames[0].get("round") != 1):
            raise ValueError("Полная история должна начинаться с новой партии.")
        previous_turn, previous_losses = 0, 0
        for frame in frames:
            if (not isinstance(frame, dict) or frame.get("actor") != actor
                    or isinstance(frame.get("actor"), bool) or not isinstance(frame.get("actor"), (str, int))):
                raise ValueError("Некорректная сторона снимка.")
            if frame.get("kind") not in {"initial", "loaded", "turn", "end"}:
                raise ValueError("Некорректный вид снимка.")
            for key in ("turn", "round", "territories", "income", "troops", "losses_since_origin", "turn_losses"):
                low = 1 if key in {"turn", "round"} else 0
                if type(frame.get(key)) is not int or frame[key] < low:
                    raise ValueError("Некорректное значение снимка.")
            if (not previous_turn <= frame["turn"] <= state.turn_number
                    or frame["round"] > state.round_number or frame["territories"] > state.board.size ** 2
                    or frame["losses_since_origin"] < previous_losses
                    or frame["losses_since_origin"] > losses):
                raise ValueError("Неверная последовательность истории.")
            expected_losses = frame["losses_since_origin"] if stats["history_complete"] else None
            if (frame.get("combat_losses") != expected_losses
                    or stats["history_complete"] and type(frame.get("combat_losses")) is not int):
                raise ValueError("История приписывает неизвестные потери.")
            if frame["turn_losses"] != frame["losses_since_origin"] - previous_losses:
                raise ValueError("Потери снимка не сходятся с предыдущим состоянием.")
            previous_turn, previous_losses = frame["turn"], frame["losses_since_origin"]
        end_count = sum(frame["kind"] == "end" for frame in frames)
        if end_count != (1 if stats["final"] is not None else 0):
            raise ValueError("История содержит повторный или преждевременный итог.")
    final = stats["final"]
    if final is not None:
        if (not isinstance(final, dict) or final.get("game_id") != stats["game_id"]
                or final.get("outcome") not in {"victory", "scenario_win", "scenario_loss"}
                or final.get("winner") is not None and (isinstance(final["winner"], bool)
                                                       or final["winner"] not in state.factions)
                or not isinstance(final.get("results"), list) or len(final["results"]) != len(state.factions)):
            raise ValueError("Некорректные итоги партии.")
        if _ending(state) is None:
            raise ValueError("Живая партия содержит итоговую статистику.")
        if (final.get("category") != result_category(state) or final.get("turns") != state.turn_number
                or final.get("rounds") != state.round_number or final.get("history_complete") != stats["history_complete"]
                or (final["winner"], final["outcome"]) != _ending(state)):
            raise ValueError("Итог не соответствует этой партии.")
        for actor, result in zip(state.turn_order, final["results"]):
            expected = {**stats["history"][actor][-1], "name": state.factions[actor].name,
                        "controller": state.factions[actor].controller,
                        "difficulty": state.factions[actor].difficulty,
                        "personality": state.factions[actor].personality}
            if result != expected or result.get("kind") != "end":
                raise ValueError("Итоговая сторона не соответствует последнему снимку.")
    elif stats["recorded"]:
        raise ValueError("Незавершённая партия не может иметь записанный итог.")
