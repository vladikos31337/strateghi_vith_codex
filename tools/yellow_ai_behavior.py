"""Headless OLD/FIXED/YELLOW behavior sampler; never reads/writes player saves.

Run each source tree in its own Python process. Example:
python tools/yellow_ai_behavior.py --source-root .local/yellow_baseline_ea18 \
    --label OLD_EA18 --sizes 64 100 --seeds 101 202 303 404 505 \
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
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from time import perf_counter
from types import SimpleNamespace


RUNNER_VERSION = 3
DEFAULT_SEEDS = (101, 202, 303, 404, 505)
PRIMARY = {"capture", "recruit", "move", "attack", "build", "spy"}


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


def load_game_api(source, controller):
    if "strategy" in sys.modules:
        raise RuntimeError("Run each source tree in a fresh Python process.")
    if not (source / "strategy" / "ai.py").is_file():
        raise ValueError(f"No strategy/ai.py under source root: {source}")
    sys.path.insert(0, str(source))
    modules = {name: importlib.import_module("strategy." + name)
               for name in ("settings", "model", "rules", "ai", "orders", "intel")}
    if controller == "domain":
        modules["ai_turn"] = importlib.import_module("strategy.ai_turn")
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
    return {
        "actor": actor, "area": len(cells),
        "mines": sum(board.terrain[r][c] == api.settings.MINE for r, c in cells),
        "base_income": sum(board.base_cell_income(r, c) for r, c in cells),
        "effective_income": board.calc_income(actor), "gold": state.factions[actor].gold,
        "troops": sum(troops), "field_army": sum(max(0, power - minimum) for power in troops),
        "army_cells_above_garrison": sum(power > minimum for power in troops),
        "max_stack": max(troops, default=0), "neutral_frontier_cells": len(neutral_frontier),
        "enemy_frontier_cells": len(enemy_frontier),
        "affordable_neutral_frontier": len(neutral_frontier)
        if state.factions[actor].gold >= state.settings.capture_cost else 0,
    }


class ContactTracker:
    def __init__(self, api, state):
        self.api = api
        self.observed = {}
        self.geometric = {}
        self.battle = None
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
    def point(state, phase, cell=None):
        return {"global_turn": state.turn_number, "round": state.round_number,
                "current_actor": state.current_actor, "phase": phase,
                "cell": list(cell) if cell is not None else None}

    def inspect_adjacency(self, state, cell, phase):
        if not state.board.in_bounds(cell):
            return
        owner = state.board.owner[cell[0]][cell[1]]
        if owner is self.api.settings.NEUTRAL:
            return
        for neighbor in state.board.neighbors(*cell):
            enemy = state.board.owner[neighbor[0]][neighbor[1]]
            if enemy is not self.api.settings.NEUTRAL and enemy != owner:
                self.geometric.setdefault(owner, self.point(state, phase, cell))
                self.geometric.setdefault(enemy, self.point(state, phase, neighbor))

    def consume(self, state, events, phase):
        for event in events:
            if event.kind == "enemy_spotted":
                self.observed.setdefault(event.actor, self.point(state, phase, event.cell))
            if event.kind == "attack":
                point = self.point(state, phase, event.cell)
                self.battle = self.battle or point
                self.per_side_battle.setdefault(event.actor, point)
                defender = event.payload.get("defender")
                if defender is not None:
                    self.per_side_battle.setdefault(defender, point)
            if event.cell is not None:
                self.inspect_adjacency(state, event.cell, phase)

    def as_dict(self, state):
        return {"first_battle": self.battle, "sides": [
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
    bound = state.settings.ai_work_budget * 3 + state.board.size ** 2 + 1000
    for _ in range(bound):
        try:
            next(generator)
            yields += 1
        except StopIteration as result:
            summary = result.value
            actual_events(api, state, cursor, tracker, "domain_step")
            break
        actual_events(api, state, cursor, tracker, "domain_step")
        cursor = len(state.events)
    else:
        raise RuntimeError("Shared AI-turn driver exceeded deterministic harness bound")
    spent, remaining = summary.work_spent, summary.remaining_work
    if spent < 0 or remaining < 0 or spent + remaining != state.settings.ai_work_budget:
        raise RuntimeError("Whole-own-turn work ledger does not conserve its budget")
    return {
        "planning_seconds": None, "whole_turn_seconds": round(perf_counter() - started, 6),
        "work": spent, "remaining_work": remaining, "budget": state.settings.ai_work_budget,
        "yields": yields, "passes": summary.passes, "planned_commands": None,
        "attempted_commands": len(summary.commands), "failures": list(summary.failures),
        "rejected_commands": [{"reason": reason} for reason in summary.failures], "route_step_batches": None,
        "observed_stop_reason": summary.stop_reason,
        "end_turn_committed": summary.end_turn_committed,
        "ledger": dict(state.ai_memory.get(actor, {}).get("turn_context", {})),
    }


def summarize_events(events, actor):
    own = [event for event in events if event.actor == actor]
    counts = {kind: sum(event.kind == kind for event in own) for kind in sorted(PRIMARY)}
    victories = sum(event.kind == "attack" and event.payload.get("captured", False) for event in own)
    spent = sum(event.payload.get("cost", 0) for event in own if event.kind in PRIMARY)
    rewards = sum(max(0, event.payload.get("gold_after", 0) - event.payload.get("gold_before", 0))
                  for event in own if event.kind == "reward")
    return {"actions": counts, "neutral_captures": counts["capture"], "attacks": counts["attack"],
            "enemy_captures": victories, "gold_spent_actions": spent, "gold_rewards": rewards,
            "idle_no_actions": not any(counts.values()),
            "idle_no_expansion_or_attack": counts["capture"] == counts["attack"] == 0}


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
        before["gold"] - result["gold_spent_actions"] + result["gold_rewards"] == after["gold"])
    result["diagnostic_extra_snapshot_same_turn"] = extra_snapshot
    if controller == "domain":
        result["end_turn_calls"] = int(plans[0]["end_turn_committed"])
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


def campaign_state(api, size, seed, args):
    settings = api.settings.GameSettings(
        map_size=size, seed=seed, ai_difficulty="tactician", ai_personality="balanced",
        ai_work_budget=args.work_budget, display_speed="fast", sound_enabled=False)
    if (settings.capture_cost, settings.recruit_cost, settings.plain_income, settings.mine_income) != (3, 2, 1, 3):
        raise ValueError("This baseline preset requires OLD prices3/2 and incomes1/3")
    factions = [api.model.Faction(index + 1, f"Bot {index + 1}", "bot", settings.initial_gold,
                                  "tactician", "balanced") for index in range(args.factions)]
    return api.model.GameState.new_game(settings, factions=factions)


def repro_state(api, case, personality="balanced", fog=None, pillage_loot=0):
    size, gold = {"A": (16, 7), "B": (32, 90), "C": (12, 0)}[case]
    fog = case == "B" if fog is None else fog
    settings = api.settings.GameSettings(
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
            "initial_ai_rng_sha256": digest(state.rng_ai.getstate()),
            "initial_world_rng_sha256": digest(state.board.rng.getstate()),
            "starting_positions": [{"actor": actor, "cell": state.board.starts[actor]}
                                   for actor in state.turn_order],
            "turns": [], "status": "in_progress", "termination_reason": None}


def run_campaign(api, report, path, args, size, seed):
    state = campaign_state(api, size, seed, args)
    case = describe_case(state, f"campaign_{size}_seed_{seed}")
    case.update(size=size, seed=seed, sample="source-default-generated",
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
        case["status"] = "complete"
        case["at_stop"] = [snapshot(api, state, actor) for actor in state.turn_order]
        case["last_own_turn_after_actions"] = [
            {"actor": actor, "metrics": next((row["after_actions"] for row in reversed(case["turns"])
                                             if row["actor"] == actor), None)}
            for actor in state.turn_order]
        case["note"] = "Every completed turn called end once. Horizon is after transition: " \
                       "the next actor may already have its next incoming income."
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
    if args.source_root is None or not args.label:
        parser.error("--source-root and --label are required for an actual simulation.")
    source = args.source_root.resolve()
    api = load_game_api(source, args.controller)
    manifest = source_manifest(source)
    report = {
        "runner_version": RUNNER_VERSION, "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "started_utc": datetime.now(timezone.utc).isoformat(), "status": "in_progress",
        "label": args.label, "source": manifest, "command": sys.argv,
        "environment": {"python": sys.version, "platform": platform.platform()},
        "matrix": {"sizes": args.sizes, "seeds": args.seeds, "own_turns": args.own_turns,
                   "factions": args.factions, "work_budget_per_own_turn": args.work_budget},
        "controller": args.controller,
        "repro_pillage_loot": args.repro_pillage_loot if args.suite == "repros" else None,
        "definitions": {
            "field_army": "Total warriors above minimum1 per owned cell; not a new game rule.",
            "first_observed_enemy": "Initial FactionView or actual enemy_spotted event; diagnostic observer only.",
            "first_orthogonal_front_contact": "Actual passable orthogonal foreign-neighbor ownership.",
            "income": "base_income unsuppressed via shared board helper; effective_income cached actual next rate.",
            "idling": "Separate no-primary-actions and no-expansion/attack flags; recruitment is not expansion.",
            "decisions": "No GUI, timers, animation RNG or wall-clock cutoff. "
                         + ("One old accepted plan per turn." if args.controller == "baseline" else
                            "Production shared whole-own-turn driver, persisted common budget."),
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
        atomic_report(output, report)
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
