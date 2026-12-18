"""Reproduce final backend measurements; run while GUI tests are idle.

python -B benchmark_green.py --tk-patchlevel 8.6.15
No graphical window, presentation sleeps, sound or claimed FPS are involved.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import sys
import tempfile
from time import perf_counter
import tkinter as tk

from strategy.ai import accept_plan, advance_pending, clear_pending, execute_command, iter_ai_plan, pending_commands
from strategy.intel import EXPLORED, VISIBLE, ensure_intel, view_for
from strategy.model import Faction, GameState, STATE_EXTENSION_FIELDS
from strategy.orders import OrdersEngine
from strategy.persistence import load_game, save_game, snapshot_for_save
from strategy.persistence import AutoSaveManager
from strategy import persistence as storage
from strategy.rules import Action, Rules
from strategy.settings import MOUNTAIN, NEUTRAL, GameSettings
from strategy.statistics import ensure_stats

IDS = (0, "north", -7, "east", 23, "south", 101, "west")


def factions():
    return [Faction(actor, f"Faction {index}", "bot", 2000,
                    "novice" if index == 6 else "tactician",
                    ("aggressor", "economist", "defender")[index % 3])
            for index, actor in enumerate(IDS)]


def config(size):
    return GameSettings(map_size=size, seed=f"green-final-{size}", start_mode="district",
                        initial_gold=2000, fog_enabled=True, display_speed="fast")


def environment(tk_patchlevel=None):
    processor = platform.processor()
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                processor = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return {"measured_utc": datetime.now(timezone.utc).isoformat(),
            "python": sys.version, "os": platform.platform(), "cpu": processor,
            "logical_cpus": os.cpu_count(), "tcl_patchlevel": tk.Tcl().eval("info patchlevel"),
            "tk_major_minor": tk.TkVersion, "tk_patchlevel_from_gui_check": tk_patchlevel,
            "graphical_window_created": False}


def timing_summary(values):
    return {"samples_ms": [round(value, 3) for value in values],
            "min_ms": round(min(values), 3), "median_ms": round(median(values), 3),
            "max_ms": round(max(values), 3)}


def late_fixture(size):
    """Dense valid scenario, with full past map memory but no hidden current powers."""
    state = GameState.new_game(config(size), factions())
    board = state.board
    for r in range(size):
        for c in range(size):
            if board.terrain[r][c] == MOUNTAIN:
                board.owner[r][c], board.power[r][c] = NEUTRAL, 0
                continue
            owner = IDS[min(7, c * 8 // size)]
            if (r * 17 + c * 13) % 23 == 0:
                owner = NEUTRAL
            board.owner[r][c] = owner
            board.power[r][c] = (3 + (r * 31 + c * 7) % 29
                                 + (100 if (r * 19 + c * 11) % 211 == 0 else 0)) if owner is not NEUTRAL else 0
    board.towers = {(r, c) for r in range(size) for c in range(size)
                    if board.owner[r][c] is not NEUTRAL and (r * size + c) % 137 == 0}
    for cell, reward in state.ruins.items():
        reward["used"] = board.owner[cell[0]][cell[1]] is not NEUTRAL
    state.pillage = {(r, c): {"claimed": True, "remaining": (r * 7 + c * 11) % 4}
                     for r in range(size) for c in range(size)
                     if board.owner[r][c] is not NEUTRAL and (r * size + c) % 19 == 0}
    board.rebuild_statistics()
    state.bind_economy()
    state.current_index, state.turn_number, state.round_number = 0, 97, 13
    state.phase, state.revision, state.events, state.stats = "bot", 10000, [], {}
    state.intel = {}
    for index, actor in enumerate(IDS):
        cells = {}
        for r in range(size):
            for c in range(size):
                cell, objects = (r, c), {}
                if cell in state.ruins:
                    objects["ruin"] = dict(state.ruins[cell])
                if cell in state.pillage:
                    objects["pillage"] = dict(state.pillage[cell])
                cells[cell] = {"terrain": board.terrain[r][c], "owner": board.owner[r][c],
                               "tower": cell in board.towers, "objects": objects}
        state.intel[actor] = {
            "cells": cells, "spies": [], "turns_started": 13 if index == 0 else 12,
            "last_begin_turn": 97 if index == 0 else 89 + index,
            "revision": 1, "world_revision": 1, "known_starts": dict(board.starts)}
    state._intel_runtime = None
    ensure_intel(state)
    ensure_stats(state, loaded=True)
    rules = Rules()
    # Real shared-rule actions/turn snapshots accompany the synthetic baseline.
    for actor in IDS:
        assert state.current_actor == actor
        owned = sorted(board.territories[actor])
        source = next((cell for cell in owned if any(board.owner[r][c] == actor
                                                   for r, c in board.neighbors(*cell))), owned[0])
        neighbor = next((cell for cell in board.neighbors(*source) if board.owner[cell[0]][cell[1]] == actor), None)
        if neighbor is not None:
            engine = OrdersEngine(state)
            assert engine.set_rally(actor, source, neighbor).ok
            assert engine.save_group(actor, "Reserve", owned[:3]).ok
            result = engine.issue(actor, source, neighbor, 1)
            if result.ok:
                engine.drain()
        assert rules.apply(state, Action("recruit", actor, target=source)).ok
        OrdersEngine(state).drain()
        neutral = next((target for cell in owned for target in board.neighbors(*cell)
                        if board.owner[target[0]][target[1]] is NEUTRAL), None)
        if neutral is not None:
            assert rules.apply(state, Action("capture", actor, target=neutral)).ok
        state.bookmarks[actor] = {"base": board.starts[actor],
                                 "user": {"x": size / 4, "y": size / 5, "zoom": .73}}
        assert rules.end_turn(state).ok
    assert state.current_actor == IDS[0]
    center = min(board.territories[IDS[0]])
    assert rules.apply(state, Action("spy", IDS[0], target=center)).ok
    for actor in IDS:
        view = view_for(state, actor)
        assert len(view.known_cells) == size * size
        assert any(status == EXPLORED for row in view.visibility for status in row)
        assert all(power is None for r, row in enumerate(view.power) for c, power in enumerate(row)
                   if view.visibility[r][c] != VISIBLE)
    return state


def one_ai_turn(state):
    actor, before_events = state.current_actor, len(state.events)
    before_troops = sum(sum(row) for row in state.board.power)
    before_gold = sum(faction.gold for faction in state.factions.values())
    started, yields, longest = perf_counter(), 0, 0.0
    generator = iter_ai_plan(state)
    while True:
        piece = perf_counter()
        try:
            next(generator)
        except StopIteration as result:
            longest = max(longest, perf_counter() - piece)
            plan = result.value
            break
        longest = max(longest, perf_counter() - piece)
        yields += 1
        assert yields <= state.settings.ai_work_budget + 1024
    planning_ms = (perf_counter() - started) * 1000
    assert plan.work_done <= state.settings.ai_work_budget
    assert accept_plan(state, plan)
    executed, routes = 0, 0
    engine, rules = OrdersEngine(state), Rules(state.settings)
    while pending_commands(state):
        command = pending_commands(state)[0]
        result = execute_command(state, command, rules)
        if not result.ok:
            raise AssertionError(f"Planned command failed: {command}: {result.reason}")
        advance_pending(state)
        executed += 1
        routes += command.kind == "route"
        engine.drain()
    clear_pending(state)
    assert rules.end_turn(state).ok
    elapsed_ms = (perf_counter() - started) * 1000
    events = state.events[before_events:]
    created = sum(1 for event in events if event.kind in {"capture", "recruit"})
    created += sum(event.payload.get("amount", 0) for event in events
                   if event.kind == "reward" and event.payload.get("reward_kind") == "reinforcement")
    lost = sum(event.payload["attacker_losses"] + event.payload["defender_losses"]
               for event in events if event.kind == "attack")
    costs = sum(event.payload.get("cost", 0) for event in events)
    rewards = sum(event.payload.get("gold_after", 0) - event.payload.get("gold_before", 0)
                  for event in events if event.kind == "reward" and "gold_after" in event.payload)
    incomes = sum(event.payload["income"] for event in events if event.kind == "turn")
    assert sum(sum(row) for row in state.board.power) == before_troops + created - lost
    assert sum(faction.gold for faction in state.factions.values()) == before_gold - costs + rewards + incomes
    return {"actor": actor, "planning_ms": round(planning_ms, 3), "full_turn_ms": round(elapsed_ms, 3),
            "work": plan.work_done, "yields": yields, "commands": executed, "routes": routes,
            "longest_generator_slice_ms": round(longest * 1000, 3), "actual_events": len(events),
            "troop_conservation": True, "economy_conservation": True}


def verify_roundtrip(before, after):
    fields = {
        "settings": before.settings == after.settings,
        "board_size": before.board.size == after.board.size,
        **{name: getattr(before.board, name) == getattr(after.board, name)
           for name in ("owner", "power", "terrain", "faction_ids", "starts", "towers",
                        "income", "territories", "world_revision", "resource_guarantees")},
        "factions": {actor: asdict(value) for actor, value in before.factions.items()}
                    == {actor: asdict(value) for actor, value in after.factions.items()},
        **{name: getattr(before, name) == getattr(after, name)
           for name in ("turn_order", "current_index", "round_number", "turn_number", "revision", "phase", "events")},
        "world_rng": before.board.rng.getstate() == after.board.rng.getstate(),
        "ai_rng": before.rng_ai.getstate() == after.rng_ai.getstate(),
        **{name: getattr(before, name) == getattr(after, name) for name in STATE_EXTENSION_FIELDS},
    }
    if not all(fields.values()):
        raise AssertionError(f"Roundtrip mismatch: {[name for name, value in fields.items() if not value]}")
    return fields


def benchmark(size, trials, *, retained=None, warm_autosave=False):
    samples = []
    if retained is None:
        for _ in range(trials):
            gc.collect()
            started = perf_counter()
            generated = GameState.new_game(config(size), factions())
            samples.append((perf_counter() - started) * 1000)
            del generated
    started = perf_counter()
    state = late_fixture(size)
    setup_ms = (perf_counter() - started) * 1000
    full_turn = one_ai_turn(state)
    info = {
        "size": size, "factions": 8, "fog": True,
        "generation": retained["generation"] if retained else timing_summary(samples),
        "synthetic_setup_ms_excluded_from_turn": round(setup_ms, 3),
        "owned_cells": sum(len(cells) for cells in state.board.territories.values()),
        "infantry": sum(sum(row) for row in state.board.power), "mines": sum(row.count(1) for row in state.board.terrain),
        "towers": len(state.board.towers), "ruins": len(state.ruins),
        "used_ruins": sum(record["used"] for record in state.ruins.values()),
        "pillage_records": len(state.pillage), "active_pillage": sum(record["remaining"] > 0 for record in state.pillage.values()),
        "intel_memory_cells": sum(len(entry["cells"]) for entry in state.intel.values()),
        "journal_events": len(state.events), "statistics_frames": sum(len(value) for value in state.stats["history"].values()),
        "ai_turn": full_turn,
        "serialization": "format1; bounded Python iterencode64KiB; cooperative1ms; acyclic GC guard",
    }
    presentation = {"camera": {"x": size / 3, "y": size / 4, "zoom": .42},
                    "viewer_id": IDS[0], "layers": {"owners": True, "resources": True}}
    with tempfile.TemporaryDirectory(prefix="neiroset-benchmark-") as directory:
        path = Path(directory) / "late-game.json"
        started = perf_counter()
        snapshot = snapshot_for_save(state)
        info["snapshot_capture_ms"] = round((perf_counter() - started) * 1000, 3)
        del snapshot
        started = perf_counter()
        save_game(path, state, presentation)
        info["atomic_save_ms"] = round((perf_counter() - started) * 1000, 3)
        info["save_bytes"] = path.stat().st_size
        info["save_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        started = perf_counter()
        loaded = load_game(path)
        info["load_ms"] = round((perf_counter() - started) * 1000, 3)
        info["roundtrip_fields"] = verify_roundtrip(state, loaded.state)
        assert loaded.presentation == presentation
        del loaded
        if warm_autosave:
            manager = AutoSaveManager(Path(directory) / "autosaves")
            warmup = []
            for _ in range(3):
                started = perf_counter()
                manager.save(state, presentation)
                warmup.append((perf_counter() - started) * 1000)
            original_loader, reads = storage.load_game, []
            def counted_loader(path):
                reads.append(str(path))
                return original_loader(path)
            storage.load_game = counted_loader
            try:
                started = perf_counter()
                latest_path = manager.save(state, presentation)
                warmed_ms = (perf_counter() - started) * 1000
            finally:
                storage.load_game = original_loader
            assert not reads
            restored = load_game(latest_path)
            assert restored.autosave_sequence == 4
            verify_roundtrip(state, restored.state)
            info["autosave"] = {
                "warmup_three_slots_ms": [round(value, 3) for value in warmup],
                "warm_fourth_ms": round(warmed_ms, 3), "existing_validated_slots": 3,
                "unchanged_slot_full_reads": len(reads), "loaded_sequence": restored.autosave_sequence,
                "save_bytes": latest_path.stat().st_size, "full_roundtrip": True}
    return info


def markdown(report):
    env = report["environment"]
    lines = ["# Final backend measurements", "",
             f"Python: {env['python'].splitlines()[0]}", f"OS: {env['os']}",
             f"CPU: {env['cpu']} ({env['logical_cpus']} logical processors)",
             f"Tcl: {env['tcl_patchlevel']}; Tk: {env['tk_patchlevel_from_gui_check'] or env['tk_major_minor']}",
             "", "Measured sequentially without GUI focus, graphic delays or other test processes.",
             "AI includes planning, one accepted RNG commit, every shared-rule action/route, and end turn.",
             "Save includes validation, cooperative chunked encoding, flush/fsync and atomic replacement;",
             "load includes full validation. The encoder yields to preserve GUI responsiveness.",
             "Synthetic setup is reported separately. Full past memory covers all cells for all eight factions;",
             "current enemy powers remain hidden outside each faction's actual sight.", "",
             "| Map | Generation min/median/max ms | AI plan/full-turn ms | Work / yields / commands | Save MiB | Atomic save / load ms |",
             "|---|---:|---:|---:|---:|---:|"]
    for item in report["results"]:
        gen, ai = item["generation"], item["ai_turn"]
        lines.append(f"| {item['size']}×{item['size']} | {gen['min_ms']}/{gen['median_ms']}/{gen['max_ms']} "
                     f"| {ai['planning_ms']}/{ai['full_turn_ms']} | {ai['work']}/{ai['yields']}/{ai['commands']} "
                     f"| {item['save_bytes'] / 1024 ** 2:.2f} | {item['atomic_save_ms']}/{item['load_ms']} |")
    lines += ["", "All listed world/faction/queue/RNG/event/frozen-view/knowledge/object/statistics fields",
              "roundtripped exactly. Troop and wallet accounting passed after each measured AI turn.",
              "These are backend timings, not FPS or a guarantee for other hardware.",
              "Actual window behavior, physical wheel/MMB, DPI and other window managers need manual checks.", ""]
    for item in report["results"]:
        if "autosave" in item:
            auto = item["autosave"]
            lines += [f"Warm{item['size']}×{item['size']} autosave with three validated existing slots: "
                      f"{auto['warm_fourth_ms']}ms, {auto['unchanged_slot_full_reads']} full rereads, "
                      f"sequence{auto['loaded_sequence']}, exact state roundtrip.", ""]
    if report.get("timing_passes"):
        lines += ["Generation samples are retained from the earlier isolated pass of unchanged generator code;",
                  "AI turns and all save/load/autosave timings were measured again after the final encoder fix.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[64, 100, 150])
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("BENCHMARKS.json"))
    parser.add_argument("--tk-patchlevel")
    parser.add_argument("--refresh-io", action="store_true", help="Retain generation trials, remeasure AI and final I/O.")
    parser.add_argument("--warm-autosave", action="store_true", help="Measure the fourth150x150 autosave after warming three slots.")
    args = parser.parse_args()
    if args.trials < 1 or any(size not in (64, 100, 150) for size in args.sizes):
        parser.error("Use positive trials and supported map sizes64/100/150.")
    previous = json.loads(args.output.read_text(encoding="utf-8")) if args.refresh_io else None
    if previous:
        backup = args.output.with_name(args.output.stem + "_before_stream.json")
        if not backup.exists():
            backup.write_text(json.dumps(previous, ensure_ascii=False, indent=2), encoding="utf-8")
            old_md = args.output.with_suffix(".md")
            if old_md.exists():
                backup.with_suffix(".md").write_text(old_md.read_text(encoding="utf-8"), encoding="utf-8")
    report = {"environment": environment(args.tk_patchlevel), "command": sys.argv,
              "results": [], "interpretation": "Backend timings; no FPS measurement."}
    if previous:
        report["timing_passes"] = {
            "generation_retained_from_utc": previous["environment"].get("measured_utc"),
            "final_ai_and_io_utc": report["environment"]["measured_utc"],
            "generation_code_unchanged": True, "encoder": "bounded_iterencode64KiB+GCguard"}
    for size in args.sizes:
        print(f"Benchmark {size}...", flush=True)
        retained = next((item for item in previous["results"] if item["size"] == size), None) if previous else None
        if args.refresh_io and retained is None:
            raise ValueError(f"No recorded generation samples for {size}.")
        result = benchmark(size, args.trials, retained=retained,
                           warm_autosave=args.warm_autosave and size == 150)
        report["results"].append(result)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        args.output.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
        print(json.dumps({key: value for key, value in result.items()
                          if key not in {"roundtrip_fields", "save_sha256"}}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
