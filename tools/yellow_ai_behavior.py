"""Headless OLD/FIXED/YELLOW behavior sampler; never reads/writes player saves.

Run each source tree in its own Python process. Example:
python tools/yellow_ai_behavior.py --source-root .local/yellow_baseline_ea18 \
    --preset legacy --label OLD_EA18 --sizes 64 100 --seeds 101 202 303 404 505 \
    --own-turns 20 --output artifacts/yellow_ai_baseline_ea18.json
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import platform
import random
from collections import Counter
from collections.abc import Mapping
from contextlib import contextmanager
import sys
from dataclasses import asdict, replace
from datetime import datetime, timezone
from time import perf_counter
from types import SimpleNamespace


RUNNER_VERSION = 5
DEFAULT_SEEDS = (101, 202, 303, 404, 505)
PROFILES = ("aggressor", "economist", "defender")
PRIMARY = {"capture", "recruit", "move", "attack", "shoot", "build", "spy", "refund",
           "logistics_changed", "logistics_paused", "logistics_cancelled"}


def native(value):
    """Plain report values; typed keys/tuples stay distinct for canonical hashes."""
    if isinstance(value, Mapping):
        return {"map": [[native(key), native(item)] for key, item in
                        sorted(value.items(), key=lambda pair: (type(pair[0]).__name__, repr(pair[0]))) ]}
    if isinstance(value, tuple):
        return {"tuple": [native(item) for item in value]}
    if isinstance(value, (list, set, frozenset)):
        values = sorted(value, key=repr) if isinstance(value, (set, frozenset)) else value
        return [native(item) for item in values]
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise TypeError(f"Unsupported report value: {type(value).__name__}")


def digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def source_manifest(source):
    paths = sorted((source / "strategy").glob("*.py"))
    paths += [path for path in (source / "neiroset.py",) if path.exists()]
    files = {path.relative_to(source).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in paths}
    marker = source / ".baseline_revision"
    return {"root": str(source), "declared_commit": marker.read_text(encoding="utf-8").strip()
            if marker.exists() else None, "files_sha256": files, "tree_sha256": digest(files)}


def load_game_api(source, controller, preset="legacy"):
    if "strategy" in sys.modules:
        raise RuntimeError("Run each source tree in a fresh Python process.")
    if not (source / "strategy" / "ai.py").is_file():
        raise ValueError(f"No strategy/ai.py under source root: {source}")
    sys.path.insert(0, str(source))
    modules = {name: importlib.import_module("strategy." + name)
               for name in ("settings", "model", "rules", "ai", "orders", "intel")}
    if controller == "domain":
        modules["ai_turn"] = importlib.import_module("strategy.ai_turn")
    if preset == "yellow":
        modules["configuration"] = importlib.import_module("strategy.configuration")
    for module in modules.values():
        if source not in Path(module.__file__).resolve().parents:
            raise RuntimeError(f"Imported outside the selected source: {module.__file__}")
    return SimpleNamespace(**modules)


def atomic_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".partial.tmp")
    try:
        temporary.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2),
                             encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def snapshot(api, state, actor):
    board = state.board
    cells = board.territories[actor]
    minimum = state.settings.min_garrison
    troops = [board.power[r][c] for r, c in cells]
    neutral_frontier, enemy_frontier = set(), set()
    for cell in cells:
        for nr, nc in board.neighbors(*cell):
            owner = board.owner[nr][nc]
            if owner is api.settings.NEUTRAL:
                neutral_frontier.add((nr, nc))
            elif owner != actor:
                enemy_frontier.add((nr, nc))
    armies = getattr(board, "armies", None)
    composition = Counter()
    cohorts = []
    veterans = ready_shooters = 0
    for cell in sorted(cells):
        groups = armies.get(cell, ()) if armies is not None else ({"type": "infantry", "count": board.power[cell[0]][cell[1]], "xp": 0, "shot_used": False, "charge_used": False},)
        aggregate = Counter()
        for group in groups:
            kind, count = group["type"], group["count"]
            composition[kind] += count
            aggregate[kind, group["xp"], group["shot_used"], group["charge_used"]] += count
            veterans += count if group["xp"] >= 3 else 0
            ready_shooters += count if kind in {"archer", "artillery"} and not group["shot_used"] else 0
        cohorts.append((cell, sorted(aggregate.items())))
    articles = state.income_breakdown(actor) if hasattr(state, "income_breakdown") else {}
    phase = getattr(state, "turn_phases", {}).get(actor, {})
    receipts = phase.get("receipts", {})
    financial = {"global_turn": phase.get("turn_number"), "initial": phase.get("initial"),
                 "income": receipts.get("income", {}).get("income", 0),
                 "eligible_base_used": receipts.get("income", {}).get("eligible_base"),
                 "upkeep_paid": receipts.get("upkeep", {}).get("paid", 0),
                 "demobilized": receipts.get("upkeep", {}).get("demobilize", 0),
                 "isolation_losses": receipts.get("world", {}).get("losses", 0)}
    price = getattr(api.rules, "capture_price", lambda settings, terrain: settings.capture_cost)
    result = {
        "actor": actor, "area": len(cells),
        "mines": sum(board.terrain[r][c] == api.settings.MINE for r, c in cells),
        "base_income": sum(board.base_cell_income(r, c) for r, c in cells),
        "effective_income": board.calc_income(actor), "gold": state.factions[actor].gold,
        "supplied_base_income": articles.get("supplied_base_income"),
        "supply_lost": articles.get("supply_lost", 0), "pillage_lost": articles.get("pillage_lost", 0),
        "market_bonus": articles.get("market_bonus", 0), "own_begin_finances": financial,
        "composition": dict(composition), "veterans": veterans, "ready_shooters": ready_shooters,
        "combat_losses": state.stats.get("losses", {}).get(actor, 0),
        "buildings": dict(Counter(kind for cell, kind in getattr(state, "buildings", {}).items() if cell in cells)),
        "permanent_directives": len(getattr(state, "logistics", {}).get(actor, {})),
        "troops": sum(troops), "field_army": sum(max(0, power - minimum) for power in troops),
        "army_cells_above_garrison": sum(power > minimum for power in troops),
        "max_stack": max(troops, default=0), "neutral_frontier_cells": len(neutral_frontier),
        "enemy_frontier_cells": len(enemy_frontier),
        "affordable_neutral_frontier": sum(state.factions[actor].gold >= price(state.settings, board.terrain[r][c])
                                            for r, c in neutral_frontier),
    }
    result["physical_sha256"] = digest(native({"cells": sorted(cells), "cohorts": cohorts,
        "gold": result["gold"], "effective_income": result["effective_income"]}))
    return result


class ContactTracker:
    def __init__(self, api, state):
        self.api = api
        self.observed = {}
        self.geometric = {}
        self.battle = None
        self.effective_battle = None
        self.per_side_battle = {}
        for actor in state.turn_order:
            view = api.intel.view_for(state, actor)
            for r in range(board_size := state.board.size):
                for c in range(board_size):
                    if (view.is_visible((r, c)) and view.owner[r][c] is not api.settings.NEUTRAL
                            and view.owner[r][c] != actor):
                        self.observed.setdefault(actor, self.point(state, "initial", (r, c)))
            for cell in state.board.territories[actor]:
                self.inspect_adjacency(state, cell, "initial")

    @staticmethod
    def point(state, phase, cell=None, event=None):
        data = event.payload if event is not None else {}
        return {"global_turn": data.get("turn", state.turn_number), "round": data.get("round", state.round_number),
                "current_actor": event.actor if event is not None else state.current_actor, "phase": phase,
                "cell": list(cell) if cell is not None else None}

    def inspect_adjacency(self, state, cell, phase, event=None):
        if not state.board.in_bounds(cell):
            return
        owner = state.board.owner[cell[0]][cell[1]]
        if owner is self.api.settings.NEUTRAL:
            return
        for neighbor in state.board.neighbors(*cell):
            enemy = state.board.owner[neighbor[0]][neighbor[1]]
            if enemy is not self.api.settings.NEUTRAL and enemy != owner:
                self.geometric.setdefault(owner, self.point(state, phase, cell, event))
                self.geometric.setdefault(enemy, self.point(state, phase, neighbor, event))

    def consume(self, state, events, phase):
        for event in events:
            if event.kind == "enemy_spotted":
                self.observed.setdefault(event.actor, self.point(state, phase, event.cell, event))
            if event.kind in {"attack", "shoot"}:
                point = self.point(state, phase, event.cell, event)
                point["kind"] = event.kind
                self.battle = self.battle or point
                if event.payload.get("attacker_losses", 0) + event.payload.get("defender_losses", 0) > 0:
                    self.effective_battle = self.effective_battle or point
                self.per_side_battle.setdefault(event.actor, point)
                defender = event.payload.get("defender")
                if defender is not None:
                    self.per_side_battle.setdefault(defender, point)
            if event.cell is not None:
                self.inspect_adjacency(state, event.cell, phase, event)

    def as_dict(self, state):
        return {"first_battle": self.battle, "first_battle_with_casualties": self.effective_battle, "sides": [
            {"actor": actor, "first_observed_enemy": self.observed.get(actor),
             "first_orthogonal_front_contact": self.geometric.get(actor),
             "first_battle": self.per_side_battle.get(actor)}
            for actor in state.turn_order]}


def actual_events(api, state, start, tracker, phase):
    events = state.events[start:]
    tracker.consume(state, events, phase)
    return events


def execute_plan(api, state, tracker, *, max_route_steps):
    """Exactly the old controller: one accepted snapshot, then every queued action."""
    plan_start = perf_counter()
    generator = api.ai.iter_ai_plan(state)
    yields = 0
    for _ in range(state.settings.ai_work_budget + 100):
        try:
            next(generator)
            yields += 1
        except StopIteration as result:
            plan = result.value
            break
    else:
        raise RuntimeError("Planner failed deterministic yield bound")
    planning_seconds = perf_counter() - plan_start
    if not api.ai.accept_plan(state, plan):
        raise RuntimeError("Unchanged headless state rejected its own plan")
    queue = api.ai.pending_commands(state)
    rejected = []
    route_steps = 0
    attempted = 0
    engine = api.orders.OrdersEngine(state)
    for command in queue:
        if state.winner is not None:
            api.ai.clear_pending(state)
            break
        start = len(state.events)
        result = api.ai.execute_command(state, command)
        api.ai.advance_pending(state)
        attempted += 1
        if not result.ok:
            rejected.append({"kind": command.kind, "source": command.source, "target": command.target,
                             "code": getattr(result, "code", ""), "reason": result.reason})
        actual_events(api, state, start, tracker, "command")
        while engine.active and state.winner is None:
            if route_steps >= max_route_steps:
                raise RuntimeError("Harness deterministic route-step bound exceeded")
            start = len(state.events)
            engine.step()
            route_steps += 1
            actual_events(api, state, start, tracker, "route_step")
    if engine.active and state.winner is None:
        raise RuntimeError("Own turn still has unfinished routes")
    return {
        "planning_seconds": round(planning_seconds, 6), "work": plan.work_units,
        "budget": state.settings.ai_work_budget, "yields": yields,
        "planned_commands": len(plan.commands), "attempted_commands": attempted,
        "rejected_commands": rejected, "route_step_batches": route_steps,
        "observed_stop_reason": ("work_budget" if plan.work_units >= state.settings.ai_work_budget
                                 else "empty_plan" if not plan.commands else "planned_queue_exhausted"),
    }


def execute_domain_turn(api, state, tracker):
    """Use production's shared whole-turn driver; never invent harness replans."""
    actor = state.current_actor
    generator = api.ai_turn.iter_ai_turn(state, end_turn=True)
    cursor, yields = len(state.events), 0
    started = perf_counter()
    maximum_slice = 0.0
    bound = state.settings.ai_work_budget * 3 + state.board.size ** 2 + 1000
    with observe_turn_timing(api, state, actor, started) as timing:
        for _ in range(bound):
            slice_started = perf_counter()
            try:
                next(generator)
                yields += 1
            except StopIteration as result:
                maximum_slice = max(maximum_slice, perf_counter() - slice_started)
                summary = result.value
                actual_events(api, state, cursor, tracker, "domain_step")
                break
            maximum_slice = max(maximum_slice, perf_counter() - slice_started)
            actual_events(api, state, cursor, tracker, "domain_step")
            cursor = len(state.events)
        else:
            raise RuntimeError("Shared AI-turn driver exceeded deterministic harness bound")
    spent, remaining = summary.work_spent, summary.remaining_work
    if spent < 0 or remaining < 0 or spent + remaining != state.settings.ai_work_budget:
        raise RuntimeError("Whole-own-turn work ledger does not conserve its budget")
    return {
        "planning_seconds": None, "whole_turn_seconds": round(perf_counter() - started, 6),
        "first_plan_accepted_seconds": timing["first_plan_accepted_seconds"],
        "first_planned_command_seconds": timing["first_planned_command_seconds"],
        "max_generator_slice_seconds": round(maximum_slice, 6),
        "plan_accept_trace": timing["plans"],
        "work": spent, "remaining_work": remaining, "budget": state.settings.ai_work_budget,
        "yields": yields, "passes": summary.passes, "planned_commands": None,
        "attempted_commands": len(summary.commands), "failures": list(summary.failures),
        "rejected_commands": [{"reason": reason} for reason in summary.failures], "route_step_batches": None,
        "observed_stop_reason": summary.stop_reason,
        "end_turn_committed": summary.end_turn_committed,
        "ledger": dict(state.ai_memory.get(actor, {}).get("turn_context", {})),
    }


@contextmanager
def observe_turn_timing(api, state, actor, started):
    """Timing-only delegates; never score, accept, execute or replan independently."""
    cls = api.ai_turn.AITurn
    original_start, original_accept, original_done = cls.start_planning, cls.accept, cls.command_done
    trace = {"plans": [], "first_plan_accepted_seconds": None, "first_planned_command_seconds": None}
    latest = None

    def selected(controller):
        return controller.state is state and controller.actor == actor

    def start(controller):
        nonlocal latest
        stamp = perf_counter() - started
        result = original_start(controller)
        if selected(controller):
            latest = {"started_seconds": round(stamp, 6)}
            trace["plans"].append(latest)
        return result

    def accept(controller, plan):
        result = original_accept(controller, plan)
        if selected(controller):
            stamp = round(perf_counter() - started, 6)
            if latest is not None:
                latest.update(finished_seconds=stamp, accepted=bool(result), commands=len(plan.commands))
            if result and trace["first_plan_accepted_seconds"] is None:
                trace["first_plan_accepted_seconds"] = stamp
        return result

    def done(controller, command, result):
        returned = original_done(controller, command, result)
        if selected(controller) and trace["first_planned_command_seconds"] is None:
            trace["first_planned_command_seconds"] = round(perf_counter() - started, 6)
        return returned

    cls.start_planning, cls.accept, cls.command_done = start, accept, done
    try:
        yield trace
    finally:
        cls.start_planning, cls.accept, cls.command_done = original_start, original_accept, original_done


def summarize_events(events, actor):
    own = [event for event in events if event.actor == actor]
    counts = {kind: sum(event.kind == kind for event in own) for kind in sorted(PRIMARY)}
    victories = sum(event.kind == "attack" and event.payload.get("captured", False) for event in own)
    spent = sum(event.payload.get("cost", 0) for event in own if event.kind in PRIMARY)
    rewards = sum(max(0, event.payload.get("gold_after", 0) - event.payload.get("gold_before", 0))
                  for event in own if event.kind == "reward")
    refunds = sum(event.payload.get("refund", 0) for event in own if event.kind == "refund")
    upkeep = sum(event.payload.get("paid", 0) for event in own if event.kind == "upkeep")
    income = sum(event.payload.get("income", 0) for event in own if event.kind == "turn")
    losses = sum(event.payload.get("attacker_losses", 0) for event in own if event.kind in {"attack", "shoot"})
    losses += sum(event.payload.get("defender_losses", 0) for event in events
                  if event.kind in {"attack", "shoot"} and event.payload.get("defender") == actor)
    return {"actions": counts, "neutral_captures": counts["capture"], "attacks": counts["attack"],
            "shots": counts["shoot"], "damaging_shots": sum(event.kind == "shoot" and event.payload.get("damage", 0) > 0 for event in own),
            "combat_losses_in_event_window": losses, "gold_refunds": refunds,
            "directives_changed": counts["logistics_changed"],
            "gold_upkeep_in_event_window": upkeep, "gold_income_in_event_window": income,
            "enemy_captures": victories, "gold_spent_actions": spent, "gold_rewards": rewards,
            "idle_no_actions": not any(counts.values()),
            "idle_no_expansion_or_attack": counts["capture"] == counts["attack"] == 0,
            "idle_no_expansion_or_combat": counts["capture"] == counts["attack"] == counts["shoot"] == 0}


def play_own_turn(api, state, tracker, own_index, *, extra_snapshot=False, controller="baseline"):
    actor, global_turn, round_number = state.current_actor, state.turn_number, state.round_number
    before = snapshot(api, state, actor)
    start = len(state.events)
    if controller == "domain":
        if extra_snapshot:
            raise ValueError("A manual second OLD snapshot is not the shared whole-turn controller.")
        plans = [execute_domain_turn(api, state, tracker)]
    else:
        plans = [execute_plan(api, state, tracker,
                              max_route_steps=state.settings.ai_work_budget + state.board.size ** 2)]
        if extra_snapshot and state.winner is None:
            plans.append(execute_plan(api, state, tracker,
                                      max_route_steps=state.settings.ai_work_budget + state.board.size ** 2))
    after = snapshot(api, state, actor)
    events = state.events[start:]
    result = {"actor": actor, "own_turn": own_index, "global_turn": global_turn,
              "round": round_number, "before": before, "after_actions": after, "plans": plans,
              **summarize_events(events, actor), "end_turn_calls": 0}
    result["area_delta"] = after["area"] - before["area"]
    result["wallet_accounting_exact"] = (
        before["gold"] - result["gold_spent_actions"] - result["gold_upkeep_in_event_window"]
        + result["gold_rewards"] + result["gold_refunds"] + result["gold_income_in_event_window"] == after["gold"])
    result["idle_no_physical_progress"] = before["physical_sha256"] == after["physical_sha256"]
    memory = state.ai_memory.get(actor, {})
    result["bank_goal"] = memory.get("bank_goal")
    result["diagnostic_extra_snapshot_same_turn"] = extra_snapshot
    if controller == "domain":
        result["end_turn_calls"] = int(plans[0]["end_turn_committed"])
        if state.winner is None and not result["end_turn_calls"]:
            raise RuntimeError("Nonterminal production own turn failed to end exactly once")
        if result["end_turn_calls"] and state.turn_number <= global_turn:
            raise RuntimeError("Production claimed end_turn without advancing the authority token")
    elif state.winner is None:
        api.ai.clear_pending(state)
        boundary_start = len(state.events)
        ended = api.rules.Rules(state.settings).end_turn(state)
        if not ended.ok:
            raise RuntimeError(f"End turn rejected after completed queue: {ended.reason}")
        result["end_turn_calls"] = 1
        actual_events(api, state, boundary_start, tracker, "handoff")
    result["after_transition_global_turn"] = state.turn_number
    result["after_transition_actor"] = state.current_actor
    return result


def game_signature(state):
    return digest({"owner": state.board.owner, "terrain": state.board.terrain,
                   "power": state.board.power, "starts": list(state.board.starts.items()),
                   "ruins": sorted((list(cell), record) for cell, record in state.ruins.items())})


def full_game_signature(state):
    """Current full physical/economic state, separate from historical world hash."""
    return digest(native({"owner": state.board.owner, "terrain": state.board.terrain,
        "power": state.board.power, "armies": getattr(state.board, "armies", {}),
        "buildings": getattr(state, "buildings", {}), "capitals": getattr(state, "capitals", {}),
        "ruins": state.ruins, "pillage": state.pillage, "logistics": getattr(state, "logistics", {}),
        "gold": {actor: state.factions[actor].gold for actor in state.turn_order},
        "current_actor": state.current_actor, "turn": state.turn_number, "round": state.round_number,
        "ai_rng": state.rng_ai.getstate(), "world_rng": state.board.rng.getstate()}))


def legacy_settings(api, **overrides):
    """Pin effective GREEN rules, including disabled YELLOW systems, explicitly.

    Generator/save metadata uses the selected source's supported version. An
    immutable ea18/70c590 export therefore retains gen3; current legacy keeps
    gen5 metadata and cannot be advertised as an exact same-settings pair.
    """
    values = dict(capture_cost=3, recruit_cost=2, plain_income=1, mine_income=3,
        initial_gold=6, initial_power=3, unit_type="infantry", min_garrison=1,
        mountain_density=6/64, mine_density=4/64, ruin_density=.01,
        forest_density=0, swamp_density=0, river_density=0,
        start_clear_radius=2, min_start_distance=1, start_mode="single", placement_mode="legacy",
        district_size=4, start_mine_count=2, resource_radius=6,
        ruin_gold=5, ruin_reinforcements=2, ruin_intel_radius=1,
        pillage_loot=5, pillage_turns=3, tower_cost=6, tower_radius=3,
        base_vision_radius=2, fog_enabled=True, spy_cost=4, spy_radius=1,
        supply_enabled=False, isolation_attrition=False, upkeep_enabled=False,
        rules_version=1, generator_version=api.settings.GENERATOR_VERSION,
        save_version=api.settings.SAVE_VERSION, ai_difficulty="tactician", ai_personality="balanced",
        ai_work_budget=50000, ai_max_fronts=3, display_speed="fast", sound_enabled=False)
    values.update(overrides)
    supported = api.settings.GameSettings.__dataclass_fields__
    return api.settings.GameSettings(**{key: value for key, value in values.items() if key in supported})


def campaign_state(api, size, seed, args):
    if args.preset == "yellow":
        settings = api.configuration.NewGameConfig(map_size=size, seed=seed,
            display_speed="fast", sound_enabled=False).settings()
        settings = replace(settings, ai_work_budget=args.work_budget)
        if not (settings.rules_version == api.settings.CURRENT_RULES_VERSION and settings.supply_enabled
                and settings.upkeep_enabled and settings.start_mode == "district" and settings.placement_mode == "close"):
            raise ValueError("YELLOW must use the current fresh NEW-party factory with every implemented system.")
        index = DEFAULT_SEEDS.index(seed) if seed in DEFAULT_SEEDS else args.seeds.index(seed)
        profiles = [PROFILES[(index + offset) % len(PROFILES)] for offset in range(args.factions)]
    else:
        settings = legacy_settings(api, map_size=size, seed=seed, ai_work_budget=args.work_budget)
        profiles = ["balanced"] * args.factions
    factions = [api.model.Faction(index + 1, f"Bot {index + 1}", "bot", settings.initial_gold,
                                  "tactician", profiles[index]) for index in range(args.factions)]
    return api.model.GameState.new_game(settings, factions=factions)


def repro_state(api, case, personality="balanced", fog=None, pillage_loot=0):
    size, gold = {"A": (16, 7), "B": (32, 90), "C": (12, 0)}[case]
    fog = case == "B" if fog is None else fog
    settings = legacy_settings(api,
        map_size=size, seed=17, initial_gold=gold, mountain_density=0,
        mine_density=0, ruin_density=0, fog_enabled=fog, base_vision_radius=2,
        ai_work_budget=50000, display_speed="fast", sound_enabled=False, pillage_loot=pillage_loot)
    board = api.model.BoardModel(settings=settings, faction_ids=("bot", "enemy"))
    own = {(0, 0): 3} if case == "A" else {(3, 3): 3} if case == "B" else {
        (3, 1): 3, (3, 2): 3, (3, 3): 3}
    enemy = {(size - 1, size - 1): 3}
    if case == "C":
        enemy[(3, 4)] = 5
    for actor, cells in (("bot", own), ("enemy", enemy)):
        for cell, power in cells.items():
            board.set_owner(*cell, actor)
            board.set_power(*cell, power)
    board.starts = {"bot": next(iter(own)), "enemy": next(iter(enemy))}
    return api.model.GameState(
        board, factions=[api.model.Faction("bot", "Bot", "bot", gold, "tactician", personality),
                          api.model.Faction("enemy", "Enemy", "bot", 0, "tactician", "balanced")],
        rng_ai=random.Random(17))


def describe_case(state, identifier):
    return {"id": identifier, "settings": asdict(state.settings),
            "factions": [asdict(state.factions[actor]) for actor in state.turn_order],
            "initial_world_sha256": game_signature(state),
            "initial_full_gameplay_sha256": full_game_signature(state),
            "initial_ai_rng_sha256": digest(state.rng_ai.getstate()),
            "initial_world_rng_sha256": digest(state.board.rng.getstate()),
            "starting_positions": [{"actor": actor, "cell": state.board.starts[actor]}
                                   for actor in state.turn_order],
            "turns": [], "status": "in_progress", "termination_reason": None}


def summarize_case(case):
    rows = case["turns"]
    plans = [plan for row in rows for plan in row["plans"]]
    def largest(field):
        values = [plan[field] for plan in plans if plan.get(field) is not None]
        return max(values) if values else None
    def streak(actor, field):
        best = current = 0
        for row in rows:
            if row["actor"] != actor:
                continue
            current = current + 1 if row.get(field, False) else 0
            best = max(best, current)
        return best
    actors = [entry["id"] for entry in case["factions"]]
    return {"captures": sum(row["neutral_captures"] for row in rows),
        "enemy_captures": sum(row["enemy_captures"] for row in rows),
        "attacks": sum(row["attacks"] for row in rows), "shots": sum(row["shots"] for row in rows),
        "damaging_shots": sum(row["damaging_shots"] for row in rows),
        "upkeep_paid_on_completed_own_begins": sum(row["before"]["own_begin_finances"]["upkeep_paid"] for row in rows),
        "demobilized_on_completed_own_begins": sum(row["before"]["own_begin_finances"]["demobilized"] for row in rows),
        "wallet_accounting_exact": all(row["wallet_accounting_exact"] for row in rows),
        "timing": {"max_whole_turn_seconds": largest("whole_turn_seconds"),
                   "max_first_plan_accepted_seconds": largest("first_plan_accepted_seconds"),
                   "max_first_planned_command_seconds": largest("first_planned_command_seconds"),
                   "max_generator_slice_seconds": largest("max_generator_slice_seconds")},
        "stop_reasons": dict(Counter(plan["observed_stop_reason"] for row in rows for plan in row["plans"])),
        "idle_streaks": [{"actor": actor, "no_actions": streak(actor, "idle_no_actions"),
                          "no_physical_progress": streak(actor, "idle_no_physical_progress"),
                          "no_expansion_or_combat": streak(actor, "idle_no_expansion_or_combat")} for actor in actors],
        "bank_goals": [{"actor": row["actor"], "own_turn": row["own_turn"], "goal": row["bank_goal"]}
                       for row in rows if row["bank_goal"] is not None]}


def run_campaign(api, report, path, args, size, seed):
    state = campaign_state(api, size, seed, args)
    case = describe_case(state, f"campaign_{size}_seed_{seed}")
    case.update(size=size, seed=seed, sample=args.preset + "-explicit-preset",
                preset=args.preset,
                policy="old_one_snapshot" if args.controller == "baseline" else "shared_domain_whole_own_turn")
    report["cases"].append(case)
    tracker = ContactTracker(api, state)
    counts = {actor: 0 for actor in state.turn_order}
    atomic_report(path, report)
    started = perf_counter()
    try:
        while state.winner is None and any(counts[actor] < args.own_turns for actor in state.alive_ids):
            actor = state.current_actor
            if counts[actor] >= args.own_turns:
                raise RuntimeError("Turn queue exceeded the per-side diagnostic horizon")
            row = play_own_turn(api, state, tracker, counts[actor] + 1, controller=args.controller)
            counts[actor] += 1
            case["turns"].append(row)
            case["contacts"] = tracker.as_dict(state)
            case["completed_own_turns"] = [{"actor": actor, "count": count} for actor, count in counts.items()]
            case["elapsed_seconds"] = round(perf_counter() - started, 3)
            atomic_report(path, report)
            print(f"{case['id']}: side={actor} own={counts[actor]} area={row['after_actions']['area']} "
                  f"mine={row['after_actions']['mines']} gold={row['after_actions']['gold']} "
                  f"caps={row['neutral_captures']} attacks={row['attacks']} "
                  f"work={sum(plan['work'] for plan in row['plans'])}", flush=True)
        case["termination_reason"] = "victory" if state.winner is not None else "own_turn_horizon"
        case["winner"] = state.winner
        case["final_full_gameplay_sha256"] = full_game_signature(state)
        case["status"] = "complete"
        case["at_stop"] = [snapshot(api, state, actor) for actor in state.turn_order]
        case["last_own_turn_after_actions"] = [
            {"actor": actor, "metrics": next((row["after_actions"] for row in reversed(case["turns"])
                                             if row["actor"] == actor), None)}
            for actor in state.turn_order]
        case["summary"] = summarize_case(case)
        case["note"] = "Each nonterminal own turn ends exactly once; a winning combat may finish before end. " \
                       "At-stop is after transition: the next actor may already have unplayed income/upkeep."
    except BaseException as error:
        case["status"], case["termination_reason"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "error", type(error).__name__
        case["error"] = str(error)
        raise
    finally:
        case["contacts"] = tracker.as_dict(state)
        case["elapsed_seconds"] = round(perf_counter() - started, 3)
        atomic_report(path, report)


def run_repros(api, report, path, controller, pillage_loot):
    variants = [("A_" + profile, "A", profile, False, False)
                for profile in ("balanced", "aggressor", "defender", "economist")]
    variants += [("B_first_snapshot", "B", "economist", True, False),
                 ("B_manual_extra_snapshot_same_turn", "B", "economist", True, True),
                 ("B_full_vision_counterfactual", "B", "economist", False, False),
                 ("C_empty_ai", "C", "aggressor", False, False)]
    if controller == "domain":
        variants = [item for item in variants if not item[4]]
        variants = [(("B_shared_whole_turn" if name == "B" and fog else
                      "C_concentration" if name == "C" else identifier),
                     name, profile, fog, extra) for identifier, name, profile, fog, extra in variants]
    for identifier, name, profile, fog, extra in variants:
        state = repro_state(api, name, profile, fog, pillage_loot)
        case = describe_case(state, identifier)
        report["cases"].append(case)
        tracker = ContactTracker(api, state)
        case["turns"].append(play_own_turn(api, state, tracker, 1, extra_snapshot=extra, controller=controller))
        case.update(status="complete", termination_reason="single_reproduction_turn",
                    contacts=tracker.as_dict(state), diagnostic_counterfactual=extra or name == "B" and not fog)
        atomic_report(path, report)
        row = case["turns"][0]
        print(f"{identifier}: area={row['after_actions']['area']} gold={row['after_actions']['gold']} "
              f"caps={row['neutral_captures']} recruits={row['actions']['recruit']} "
              f"attacks={row['attacks']}", flush=True)
    # Independent feasibility witness, NOT credited as successful AI behavior.
    state = repro_state(api, "C", "aggressor", False, pillage_loot)
    steps = []
    for action in (api.rules.Action("move", "bot", (3, 1), (3, 2), amount=2),
                   api.rules.Action("move", "bot", (3, 2), (3, 3), amount=4),
                   api.rules.Action("attack", "bot", (3, 3), (3, 4))):
        result = api.rules.Rules(state.settings).apply(state, action)
        steps.append({"kind": action.kind, "ok": result.ok, "reason": result.reason,
                      "captured": result.combat.captured if result.combat else None})
    report["manual_feasibility_not_ai"] = {"case": "C", "actions": steps,
                                         "after": snapshot(api, state, "bot")}
    atomic_report(path, report)


def compare_reports(old_path, fixed_path, output):
    """Reject changed worlds/rules; aggregate only actually completed paired runs."""
    old = json.loads(old_path.read_text(encoding="utf-8"))
    fixed = json.loads(fixed_path.read_text(encoding="utf-8"))
    if any(report.get("preset", "legacy") != "legacy" for report in (old, fixed)):
        raise ValueError("Causal OLD/FIXED pairing requires the same legacy rules; YELLOW is a separate descriptive series.")
    if any(report["status"] != "complete" or not report["source_unchanged"] for report in (old, fixed)):
        raise ValueError("Both inputs must be complete, unchanged-source reports.")
    if old.get("controller", "baseline") != "baseline" or fixed.get("controller") != "domain":
        raise ValueError("Compare the actual OLD one-snapshot path against the production domain driver.")
    old_cases, new_cases = ({case["id"]: case for case in report["cases"]} for report in (old, fixed))
    if set(old_cases) != set(new_cases):
        raise ValueError("Paired case IDs differ; do not compare a changed seed/map matrix.")
    result = {"status": "complete", "old_report": str(old_path), "fixed_report": str(fixed_path),
              "old_source": old["source"], "fixed_source": fixed["source"], "pairs": []}
    for identifier, before in old_cases.items():
        after = new_cases[identifier]
        checks = {name: before[name] == after[name] for name in (
            "settings", "factions", "initial_world_sha256", "initial_ai_rng_sha256",
            "initial_world_rng_sha256", "starting_positions")}
        if not all(checks.values()):
            raise ValueError(f"{identifier} changed paired input: {[key for key, ok in checks.items() if not ok]}")
        pair = {"id": identifier, "paired_inputs_exact": checks}
        for label, case in (("old", before), ("fixed", after)):
            rows = case["turns"]
            failures = sum(len(plan.get("rejected_commands", ())) for row in rows for plan in row["plans"])
            pair[label] = {
                "termination": case["termination_reason"], "winner": case.get("winner"),
                "completed_own_turns": case["completed_own_turns"],
                "at_stop": case["at_stop"], "last_own_turn_after_actions": case["last_own_turn_after_actions"],
                "captures": sum(row["neutral_captures"] for row in rows),
                "enemy_captures": sum(row["enemy_captures"] for row in rows),
                "attacks": sum(row["attacks"] for row in rows),
                "recruits": sum(row["actions"]["recruit"] for row in rows),
                "moves": sum(row["actions"]["move"] for row in rows),
                "idle_no_actions": sum(row["idle_no_actions"] for row in rows),
                "no_expansion_or_attack": sum(row["idle_no_expansion_or_attack"] for row in rows),
                "stop_reasons": dict(Counter(plan["observed_stop_reason"] for row in rows for plan in row["plans"])),
                "rejected_commands": failures,
                "wallet_accounting_exact": all(row["wallet_accounting_exact"] for row in rows),
                "contacts": case["contacts"], "elapsed_seconds": case["elapsed_seconds"],
            }
        result["pairs"].append(pair)
    result["interpretation"] = "Same initial world/rules/RNG; source policy differs. Metrics are observations, not proof of global balance or promised battle turn."
    atomic_report(output, result)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", "--source", type=Path)
    parser.add_argument("--label")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--suite", choices=("campaign", "repros"), default="campaign")
    parser.add_argument("--preset", choices=("legacy", "yellow"),
                        help="Required explicit effective rules: pinned GREEN1 or fresh current NEW-party factory")
    parser.add_argument("--controller", choices=("baseline", "domain"), default="baseline",
                        help="domain uses production strategy.ai_turn, never a harness replan loop")
    parser.add_argument("--repro-pillage-loot", type=int, default=0,
                        help="Reproductions only:0 isolates no-bonus C; campaign keeps source default5")
    parser.add_argument("--replace-report", action="store_true", help="Explicitly replace an existing report")
    parser.add_argument("--compare-reports", nargs=2, type=Path, metavar=("OLD", "FIXED"))
    parser.add_argument("--sizes", nargs="+", type=int, default=[64, 100])
    parser.add_argument("--seeds", nargs="+", type=int, default=list(DEFAULT_SEEDS))
    parser.add_argument("--own-turns", type=int, default=20)
    parser.add_argument("--factions", type=int, default=2)
    parser.add_argument("--work-budget", type=int, default=50000)
    args = parser.parse_args(argv)
    if not 1 <= args.own_turns <= 100 or not 2 <= args.factions <= 8 or args.work_budget < 1:
        parser.error("Use positive deterministic budgets and 2..8 factions.")
    output = args.output.resolve()
    if output.exists() and not args.replace_report:
        parser.error("Report already exists; choose a fresh path to preserve immutable observations.")
    if any(part.lower() == "saves" for part in output.parts):
        parser.error("Diagnostic artifacts must not be written into player saves.")
    if args.compare_reports:
        return compare_reports(*(path.resolve() for path in args.compare_reports), output)
    if args.preset is None:
        parser.error("--preset legacy or yellow must be explicit; never inherit a loaded/default ruleset.")
    if args.preset == "yellow" and (args.controller != "domain" or args.suite != "campaign"):
        parser.error("YELLOW campaigns use the production domain driver; exact A/B/C remain legacy/no-bonus fixtures.")
    if args.source_root is None or not args.label:
        parser.error("--source-root and --label are required for an actual simulation.")
    source = args.source_root.resolve()
    manifest = source_manifest(source)
    api = load_game_api(source, args.controller, args.preset)
    if source_manifest(source)["tree_sha256"] != manifest["tree_sha256"]:
        raise RuntimeError("Selected source changed while its game modules were importing")
    report = {
        "runner_version": RUNNER_VERSION, "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "started_utc": datetime.now(timezone.utc).isoformat(), "status": "in_progress",
        "label": args.label, "source": manifest, "command": sys.argv,
        "environment": {"python": sys.version, "platform": platform.platform()},
        "matrix": {"sizes": args.sizes, "seeds": args.seeds, "own_turns": args.own_turns,
                   "factions": args.factions, "work_budget_per_own_turn": args.work_budget},
        "controller": args.controller,
        "preset": args.preset,
        "comparison_scope": ("Historical OLD/FIXED strict pairing only when settings/world/RNG exact."
                             if args.preset == "legacy" else
                             "Current YELLOW rules/terrain/placement/profiles; descriptive outcomes, not an isolated causal AI comparison."),
        "repro_pillage_loot": args.repro_pillage_loot if args.suite == "repros" else None,
        "definitions": {
            "field_army": "All-class warrior count above minimum1 per owned cell; the same field count used by current upkeep.",
            "first_observed_enemy": "Initial FactionView or actual enemy_spotted event; diagnostic observer only.",
            "first_orthogonal_front_contact": "Actual passable orthogonal foreign-neighbor ownership.",
            "first_battle": "Performed melee or ranged combat; first_battle_with_casualties separately excludes zero-damage shots.",
            "income": "base_income unsuppressed via shared board helper; effective_income cached actual next rate.",
            "own_begin_finances": "Actual saved incoming-phase income/upkeep/demobilization, separate from the next income rate after pillage ticks.",
            "physical_sha256": "Own cell/trait counts/gold/rate; excludes lot IDs, provenance, log and revision metadata.",
            "yellow_profiles": "Seed ordinal rotates aggressor/economist/defender across sides; difficulty stays tactician for every side.",
            "idling": "Separate no-primary-actions, no-physical-progress and no-expansion/combat flags; the historical no-expansion/attack key is retained unchanged.",
            "decisions": "No GUI, timers, animation RNG or wall-clock cutoff. "
                         + ("One old accepted plan per turn." if args.controller == "baseline" else
                            "Production shared whole-own-turn driver, persisted common budget."),
            "timing": "whole_turn includes production execution/end transition and observer overhead; first_plan_accepted is a timing-only delegate around production accept, first_planned_command excludes pre-existing route dispatch; generator slice is not a measured Tk heartbeat.",
        },
        "cases": [],
    }
    if args.suite == "repros":
        report["matrix"] = {
            "suite": "exact_A_B_C_reproductions", "case_sizes": {"A": 16, "B": 32, "C": 12},
            "ai_rng_seed": 17, "factions": 2, "pillage_loot": args.repro_pillage_loot,
            "work_budget": 50000,
            "legacy_B_extra": "Separate manual two-snapshot counterfactual, not the normal OLD own-turn policy.",
        }
    atomic_report(output, report)
    try:
        if args.suite == "repros":
            run_repros(api, report, output, args.controller, args.repro_pillage_loot)
        else:
            for size in args.sizes:
                for seed in args.seeds:
                    run_campaign(api, report, output, args, size, seed)
                    if source_manifest(source)["tree_sha256"] != manifest["tree_sha256"]:
                        raise RuntimeError("Selected source changed during diagnostic run")
        report["status"] = "complete"
    except KeyboardInterrupt:
        report["status"] = "interrupted"
    except Exception as error:
        report["status"], report["error"] = "error", f"{type(error).__name__}: {error}"
        raise
    finally:
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        report["source_unchanged"] = source_manifest(source)["tree_sha256"] == manifest["tree_sha256"]
        if not report["source_unchanged"]:
            report["status"], report["error"] = "error", "Selected source changed during diagnostic run"
        atomic_report(output, report)
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
