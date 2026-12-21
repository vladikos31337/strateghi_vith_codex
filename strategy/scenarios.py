"""Базовые уроки классической пехоты (rules1); обычная новая партия использует CURRENT."""

from __future__ import annotations

import copy
import random
import uuid

from .model import BoardModel, Faction, GameState
from .settings import GameSettings, MINE, MOUNTAIN, PLAIN


HUMAN, OPPONENT = 0, "raiders"
VERSION = 1
_CATALOG = {
    "save_mine": {
        "id": "save_mine", "title": "Спасти шахту", "map_size": 8, "max_own_turns": 4,
        "human_id": HUMAN, "seed": "scenario:save_mine:v1", "focus": (3, 3),
        "description": "Соседняя армия противника сильнее шахтного гарнизона. "
                       "Переведите 5 из резерва (4,3) на шахту (4,4), затем атакуйте (4,5).",
        "goal": "Сохранить шахту (4,4) и разбить вражеский отряд в секторе (4,5).",
        "parameters": {"source": (3, 2), "mine": (3, 3), "target": (3, 4),
                       "critical_cells": ((3, 3),)},
    },
    "reinforce_route": {
        "id": "reinforce_route", "title": "Провести подкрепление", "map_size": 8,
        "max_own_turns": 3, "human_id": HUMAN, "seed": "scenario:reinforce_route:v1",
        "focus": (3, 2),
        "description": "A (4,2): 8, B (4,3): 4, C (4,4): 2. Отдайте один дальний приказ "
                       "A→C ровно на 5 через B. Покупка войск в C условие не выполняет.",
        "goal": "Завершить приказ на 5 отрядов A→B→C, получив ровно 3/4/7 пехоты.",
        "parameters": {"source": (3, 1), "middle": (3, 2), "target": (3, 3), "amount": 5,
                       "expected_powers": {(3, 1): 3, (3, 2): 4, (3, 3): 7},
                       "critical_cells": ((3, 1), (3, 2), (3, 3)), "initial_troops": 14},
    },
    "break_pass": {
        "id": "break_pass", "title": "Прорваться через проход", "map_size": 12,
        "max_own_turns": 5, "human_id": HUMAN, "seed": "scenario:break_pass:v1",
        "focus": (5, 6),
        "description": "В горной стене один проход. Сначала переведите 7 из резерва (6,5) "
                       "к передовому отряду (6,6), затем возьмите (6,7) и (6,8). "
                       "Неудачная первая атака теряет критические силы и завершает урок.",
        "goal": "Реальными атаками захватить проход (6,7) и сектор за ним (6,8).",
        "parameters": {"source": (5, 4), "staging": (5, 5), "gate": (5, 6),
                       "target": (5, 7), "critical_cells": ((5, 4), (5, 5)),
                       "fail_on_failed_gate_attack": True},
    },
}
_DYNAMIC = {"version", "status", "message", "completed_own_turns",
            "last_completed_turn", "start_turn_number"}


def scenario_catalog():
    return tuple(copy.deepcopy(definition) for definition in _CATALOG.values())


def _put(board, owner, cell, power):
    board.set_owner(*cell, owner)
    board.set_power(*cell, power)


def build_scenario(identifier):
    if not isinstance(identifier, str) or identifier not in _CATALOG:
        raise ValueError("Неизвестный учебный сценарий.")
    definition = copy.deepcopy(_CATALOG[identifier])
    settings = GameSettings(
        map_size=definition["map_size"], seed=definition["seed"], fog_enabled=False,
        rules_version=1, capture_cost=3, recruit_cost=2, plain_income=1, mine_income=3,
        unit_type="infantry", min_garrison=1, initial_power=3,
        start_mode="single", placement_mode="legacy",
        forest_density=0, swamp_density=0, river_density=0,
        supply_enabled=False, isolation_attrition=False, upkeep_enabled=False,
        ruin_density=0, mountain_density=0, mine_density=0, start_clear_radius=0,
        start_mine_count=0, initial_gold=10 if identifier == "reinforce_route" else 6,
        ai_difficulty="tactician", ai_personality="aggressor", sound_enabled=False)
    board = BoardModel(settings=settings, faction_ids=(HUMAN, OPPONENT),
                       rng=random.Random(settings.seed))
    params, enemy_base = definition["parameters"], (settings.map_size - 1, settings.map_size - 1)
    if identifier == "save_mine":
        _put(board, HUMAN, params["source"], 8)
        _put(board, HUMAN, params["mine"], 2)
        board.terrain[params["mine"][0]][params["mine"][1]] = MINE
        _put(board, OPPONENT, params["target"], 4)
        _put(board, OPPONENT, enemy_base, 1)
        personality = "aggressor"
    elif identifier == "reinforce_route":
        for key, power in (("source", 8), ("middle", 4), ("target", 2)):
            _put(board, HUMAN, params[key], power)
        _put(board, OPPONENT, enemy_base, 1)
        personality = "defender"
    else:
        for row in range(settings.map_size):
            board.terrain[row][6] = MOUNTAIN
        board.terrain[params["gate"][0]][params["gate"][1]] = PLAIN
        _put(board, HUMAN, params["source"], 8)
        _put(board, HUMAN, params["staging"], 3)
        _put(board, OPPONENT, params["gate"], 5)
        _put(board, OPPONENT, params["target"], 2)
        _put(board, OPPONENT, enemy_base, 1)
        personality = "aggressor"
    board.starts = {HUMAN: params["source"], OPPONENT: enemy_base}
    board.rebuild_statistics()
    board.world_revision += 1
    factions = [
        Faction(HUMAN, "Вы", "human", settings.initial_gold, start=params["source"]),
        Faction(OPPONENT, "Учебный противник", "bot", 0, "tactician", personality, enemy_base),
    ]
    state = GameState(board, factions=factions, rng_ai=random.Random(settings.seed + ":ai"))
    state.scenario = {
        **definition, "version": VERSION, "status": "running", "message": definition["goal"],
        "completed_own_turns": 0, "last_completed_turn": None, "start_turn_number": 1,
    }
    from .intel import ensure_intel
    ensure_intel(state)
    from .statistics import ensure_stats
    ensure_stats(state, game_id="g-" + uuid.uuid4().hex)
    return state


def restart_scenario(state_or_id):
    identifier = state_or_id if isinstance(state_or_id, str) else getattr(state_or_id, "scenario", {}).get("id")
    return build_scenario(identifier)


def scenario_status(state):
    scenario = getattr(state, "scenario", None)
    if not scenario:
        return None
    result = copy.deepcopy(scenario)
    result["turns_left"] = max(0, scenario["max_own_turns"] - scenario["completed_own_turns"])
    result["own_turn"] = min(scenario["max_own_turns"], scenario["completed_own_turns"] + 1)
    return result


def _captured_by_attack(state, actor, target):
    return any(event.kind == "attack" and event.actor == actor and event.cell == target
               and event.payload.get("captured") is True for event in state.events)


def _goal_done(state):
    scenario, board = state.scenario, state.board
    actor, params = scenario["human_id"], scenario["parameters"]
    target = params["target"]
    owned = lambda cell: board.owner[cell[0]][cell[1]] == actor
    if scenario["id"] == "save_mine":
        return owned(params["mine"]) and owned(target) and _captured_by_attack(state, actor, target)
    if scenario["id"] == "break_pass":
        return owned(params["gate"]) and owned(target) and _captured_by_attack(state, actor, target)
    expected = params["expected_powers"]
    if not all(owned(cell) and board.power[cell[0]][cell[1]] == value for cell, value in expected.items()):
        return False
    route = (params["source"], params["middle"], target)
    for order in state.orders:
        if (order["actor"] == actor and order["status"] == "done"
                and order["source"] == params["source"] and order["target"] == target
                and order["amount"] == params["amount"] and tuple(order["path"]) == route
                and any(event.kind == "order_done" and event.actor == actor
                        and event.payload.get("order_id") == order["id"] for event in state.events)):
            return True
    return False


def _failure(state):
    scenario, board = state.scenario, state.board
    actor, params = scenario["human_id"], scenario["parameters"]
    if actor not in state.alive_ids:
        return "Вы потеряли все территории."
    for cell in params["critical_cells"]:
        if board.owner[cell[0]][cell[1]] != actor:
            return "Шахта потеряна." if scenario["id"] == "save_mine" else "Потерян критический сектор."
    if scenario["id"] == "reinforce_route":
        troops = sum(board.power[r][c] for r, c in board.territories[actor])
        if troops < params["initial_troops"]:
            return "Потеряны критические отряды: исходных сил для учебного маршрута больше нет."
    if scenario["id"] == "break_pass":
        if any(event.kind == "attack" and event.actor == actor and event.cell == params["gate"]
               and event.payload.get("captured") is False
               and event.payload.get("attacker_losses", 0) > 0 for event in state.events):
            return "Потеряны критические силы в неудачной атаке прохода. Сначала подтяните резерв."
    if state.winner is not None:
        return "Партия завершена, но учебное условие не выполнено."
    return ""


def evaluate_scenario(state, *, completed_actor=None, completed_turn=None):
    scenario = getattr(state, "scenario", None)
    if not scenario or getattr(state, "_planning_only", False):
        return scenario_status(state)
    if scenario["status"] != "running":
        return scenario_status(state)
    changed = False
    if (type(completed_actor) in (str, int) and completed_actor == scenario["human_id"]):
        token = state.turn_number - 1 if completed_turn is None else completed_turn
        if (type(token) is int and scenario["start_turn_number"] <= token <= state.turn_number
                and (scenario["last_completed_turn"] is None or token > scenario["last_completed_turn"])):
            scenario["completed_own_turns"] += 1
            scenario["last_completed_turn"] = token
            changed = True
    if _goal_done(state):
        status, message = "won", "Учебная задача выполнена!"
    else:
        failure = _failure(state)
        expired = scenario["completed_own_turns"] >= scenario["max_own_turns"]
        status = "lost" if failure or expired else "running"
        message = failure or ("Лимит ваших ходов исчерпан." if expired else scenario["goal"])
    if status != "running":
        scenario["status"], scenario["message"] = status, message
        state.phase = "finished"
        state.emit("scenario", actor=scenario["human_id"], cell=scenario["focus"],
                   payload={"scenario_id": scenario["id"], "status": status, "message": message,
                            "completed_own_turns": scenario["completed_own_turns"],
                            "round": state.round_number, "turn": state.turn_number})
    elif changed:
        state.touch()
    return scenario_status(state)


def validate_scenario(state):
    scenario = getattr(state, "scenario", {})
    if not scenario:
        return
    if not isinstance(scenario, dict) or scenario.get("id") not in _CATALOG:
        raise ValueError("Неизвестный сохранённый сценарий.")
    definition = _CATALOG[scenario["id"]]
    if set(scenario) != set(definition) | _DYNAMIC:
        raise ValueError("Некорректные поля сценария.")
    if scenario["version"] != VERSION or type(scenario["version"]) is not int:
        raise ValueError("Несовместимая версия сценария.")
    if any(not _same_data(scenario[key], value) for key, value in definition.items()):
        raise ValueError("Сохранённые условия сценария не совпадают с подготовленным уроком.")
    if (state.board.size != definition["map_size"] or state.settings.seed != definition["seed"]
            or state.settings.fog_enabled or state.settings.ruin_density != 0
            or set(state.factions) != {HUMAN, OPPONENT}
            or state.factions[HUMAN].controller != "human"
            or state.factions[OPPONENT].controller != "bot"):
        raise ValueError("Позиция не соответствует настройкам учебного сценария.")
    if scenario["status"] not in {"running", "won", "lost"} or not isinstance(scenario["message"], str):
        raise ValueError("Некорректный результат сценария.")
    count, limit = scenario["completed_own_turns"], scenario["max_own_turns"]
    if (type(count) is not int or not 0 <= count <= limit
            or type(scenario["start_turn_number"]) is not int or scenario["start_turn_number"] != 1):
        raise ValueError("Некорректный счётчик ваших ходов.")
    token = scenario["last_completed_turn"]
    if (token is None and count != 0 or token is not None
            and (type(token) is not int or not 1 <= token <= state.turn_number or count == 0)):
        raise ValueError("Некорректный токен завершённого хода.")
    if scenario["status"] != "running" and state.phase != "finished":
        raise ValueError("Завершённый сценарий должен иметь завершённую фазу.")


def _same_data(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return len(actual) == len(expected) and all(
            any(_same_data(key, other_key) and _same_data(value, other_value)
                for other_key, other_value in expected.items()) for key, value in actual.items())
    if isinstance(expected, (list, tuple)):
        return len(actual) == len(expected) and all(_same_data(a, b) for a, b in zip(actual, expected))
    return actual == expected
