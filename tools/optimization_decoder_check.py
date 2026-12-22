"""Differential OLD-decoder acceptance, including turn and legacy boundaries.

Explicitly load trusted Python source from a selected Git baseline export.
Only its persistence control flow is historical; relative imports deliberately
use the current unchanged model/domain validation APIs. No player saves or Tk.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

from optimization_common import persistent_fingerprint
from yellow_ai_behavior import atomic_report, source_manifest


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))


def load_old(source):
    name = "strategy._before_optimization_persistence"
    path = source / "strategy" / "persistence.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def documents():
    from strategy import persistence as saves
    from strategy.intel import refresh_intel
    from strategy.model import Faction, GameState
    from strategy.rules import Action, Rules
    from strategy.settings import GameSettings
    from strategy.statistics import ensure_stats
    from strategy.turns import PHASES

    def position():
        state = GameState.new_game(GameSettings(map_size=8, seed="decoder-contract",
            mountain_density=0, mine_density=0, ruin_density=0, forest_density=0,
            swamp_density=0, river_density=0, fog_enabled=True, start_mode="single"),
            factions=[Faction(0, "Human"), Faction("0", "Bot", "bot")])
        refresh_intel(state)
        ensure_stats(state, game_id="decoder-contract")
        return state

    def document(state):
        return json.loads(saves.dumps_game(state))

    result = [("current", document(position()), True)]
    state = position()
    cell = state.board.starts[0]
    state.set_building(cell, "tower")
    current_tower = document(state)
    result.append(("current_tower", current_tower, True))
    old_tower = deepcopy(current_tower)
    old_tower["save_version"] = old_tower["settings"]["save_version"] = 1
    old_tower["settings"]["rules_version"], old_tower["settings"]["generator_version"] = 1, 2
    old_tower["board"].pop("armies")
    old_tower["board"].pop("next_lot_ids")
    for field in ("buildings", "capitals", "world_turns"):
        old_tower["extensions"].pop(field, None)
    result.append(("legacy_generator2_scalar_tower", old_tower, True))

    state = position()
    state.settings = state.board.settings = replace(state.settings, supply_enabled=True)
    for target in ((1, 1), (1, 2)):
        state.board.set_owner(*target, 0)
        state.board.set_power(*target, 3)
    state.board.set_owner(*state.board.starts[0], "0")
    state.bind_economy()
    lost = document(state)
    result.append(("historical_start_lost_current_capital_valid", lost, True))
    none_capital = deepcopy(lost)
    caps = saves._unpack(none_capital["extensions"]["capitals"])
    caps[0] = None
    none_capital["extensions"]["capitals"] = saves._pack(caps)
    result.append(("missing_current_capital_same_repair_policy", none_capital, None))
    invalid_capital = deepcopy(lost)
    caps[0] = state.board.starts["0"]
    invalid_capital["extensions"]["capitals"] = saves._pack(caps)
    result.append(("foreign_current_capital_rejected", invalid_capital, False))

    state = position()
    state.factions[0].gold = 10
    if not Rules().apply(state, Action("spy", 0, target=(3, 3))).ok:
        raise AssertionError("Real paid reconnaissance fixture failed")
    result.append(("paid_spy_and_exploration_revisions", document(state), True))
    for prefix in range(len(PHASES) + 1):
        state = position()
        if not Rules().end_turn(state, max_begin_phases=prefix).ok:
            raise AssertionError("Real partial incoming-turn fixture failed")
        result.append((f"real_begin_prefix_{prefix}", document(state), True))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.exists() or not output.is_relative_to(PROJECT):
        parser.error("Require a fresh project output")
    from strategy import persistence as current
    baseline = args.baseline_source.resolve()
    old = load_old(baseline)
    report = {"schema": "optimization-decoder-differential-v1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_source": str(baseline), "baseline_persistence_sha256": hashlib.sha256(
            (baseline / "strategy" / "persistence.py").read_bytes()).hexdigest(),
        "current_source_before": source_manifest(PROJECT),
        "scope": "Actual old persistence module control flow, imported as strategy alias; relative model/domain imports are current. No GUI or player saves. Compare acceptance and ALL serialized authoritative fields, presentation, both RNGs and intel revisions.",
        "rows": []}
    try:
        for label, document, expected in documents():
            raw = json.dumps(document, ensure_ascii=False)
            row = {"case": label, "expected_acceptance": expected}
            loaded = []
            for name, module in (("old", old), ("new", current)):
                try:
                    result = module.loads_game(raw)
                except ValueError as error:
                    row[name] = {"accepted": False, "error": str(error)}
                    loaded.append(None)
                else:
                    row[name] = {"accepted": True,
                        "state_sha256": persistent_fingerprint(result.state, result.presentation)}
                    loaded.append(result)
            row["acceptance_equal"] = row["old"]["accepted"] == row["new"]["accepted"]
            row["all_fields_equal"] = (row["old"].get("state_sha256") == row["new"].get("state_sha256"))
            row["current_wire_equal"] = (loaded[0] is None and loaded[1] is None or
                loaded[0] is not None and loaded[1] is not None and
                current.dumps_game(loaded[0].state, loaded[0].presentation) ==
                current.dumps_game(loaded[1].state, loaded[1].presentation))
            row["expected_outcome"] = expected is None or row["new"]["accepted"] is expected
            report["rows"].append(row)
            if not (row["acceptance_equal"] and row["all_fields_equal"]
                    and row["current_wire_equal"] and row["expected_outcome"]):
                raise AssertionError(f"Old/new decoder mismatch: {label}")
        report["status"] = "complete"
    except BaseException as error:
        report.update(status="error", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        report["current_source_after"] = source_manifest(PROJECT)
        report["source_unchanged"] = report["current_source_before"] == report["current_source_after"]
        output.parent.mkdir(parents=True, exist_ok=True)
        atomic_report(output, report)
    print(f"Decoder differential: {len(report['rows'])} cases exact", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
