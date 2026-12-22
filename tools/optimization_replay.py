"""Reconstruct the observed late AI position using unmodified production turns.

No player saves, GUI, synthetic decisions, planner shortcuts or cache changes.
The historical report contains aggregates, not executable command packets. This
tool therefore replays the prefix and validates every non-timing observation.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import importlib
import json
from pathlib import Path
import platform
import sys
from time import perf_counter

import yellow_ai_behavior as behavior


TIMING_FIELDS = {
    "planning_seconds", "whole_turn_seconds", "first_plan_accepted_seconds",
    "first_planned_command_seconds", "max_generator_slice_seconds", "plan_accept_trace",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def compare_row(actual, expected):
    """Keep every historical logical field; exclude wall-clock observations."""
    def logical(row):
        # The immutable reference is JSON: its coordinate tuples are lists.
        # Compare the same observation wire shape, not Python container aliases.
        result = json.loads(json.dumps(row, ensure_ascii=False))
        result["plans"] = [{key: value for key, value in plan.items() if key not in TIMING_FIELDS}
                           for plan in result["plans"]]
        return result
    left, right = logical(actual), logical(expected)
    if left != right:
        differences = [key for key in set(left) | set(right) if left.get(key) != right.get(key)]
        raise AssertionError(f"Reference divergence at global turn {expected['global_turn']}: {differences}")


@contextmanager
def command_trace(api, state):
    """Observation-only delegates: production still owns every decision/effect."""
    cls = api.ai_turn.AITurn
    old_accept, old_done, old_iter = cls.accept, cls.command_done, api.ai_turn.iter_ai_turn
    data = {"plans": [], "executed": [], "yield_work_cursor": []}

    def accept(controller, plan):
        before_rng = behavior.digest(state.rng_ai.getstate())
        result = old_accept(controller, plan)
        if controller.state is state:
            data["plans"].append({
                "accepted": bool(result), "base_revision": plan.base_revision,
                "actor": plan.actor, "work_done": plan.work_done, "stop_reason": plan.stop_reason,
                "commands": [behavior.native(api.ai.command_to_dict(command)) for command in plan.commands],
                "commands_sha256": behavior.digest(behavior.native([
                    api.ai.command_to_dict(command) for command in plan.commands])),
                "rng_before_sha256": before_rng,
                "rng_after_sha256": behavior.digest(state.rng_ai.getstate()),
                "plan_rng_after_sha256": behavior.digest(plan.rng_after),
                "memory_sha256": behavior.digest(behavior.native(plan.memory)),
                "remaining_work": controller.context["remaining"],
                "pending_cursor": state.ai_memory.get(controller.actor, {}).get("pending_plan", {}).get("cursor"),
            })
        return result

    def done(controller, command, result):
        returned = old_done(controller, command, result)
        if controller.state is state:
            data["executed"].append({
                "command": behavior.native(api.ai.command_to_dict(command)), "ok": bool(result.ok),
                "reason": result.reason,
                "pending_cursor": state.ai_memory.get(controller.actor, {}).get("pending_plan", {}).get("cursor"),
                "event_count": len(state.events), "revision": state.revision,
            })
        return returned

    def iterator(*args, **kwargs):
        inner = old_iter(*args, **kwargs)
        actor = state.current_actor
        while True:
            try:
                value = next(inner)
            except StopIteration as finished:
                return finished.value
            memory = state.ai_memory.get(actor, {})
            context = memory.get("turn_context", {})
            data["yield_work_cursor"].append([
                context.get("spent"), context.get("remaining"),
                memory.get("pending_plan", {}).get("cursor"),
            ])
            yield value

    cls.accept, cls.command_done, api.ai_turn.iter_ai_turn = accept, done, iterator
    try:
        yield data
    finally:
        cls.accept, cls.command_done, api.ai_turn.iter_ai_turn = old_accept, old_done, old_iter


def checkpoint(api, state, path, persistence):
    started = perf_counter()
    before_rng = behavior.digest(state.rng_ai.getstate()), behavior.digest(state.board.rng.getstate())
    encoded_before = persistence.dumps_game(state)
    persistence.save_game(path, state)
    loaded = persistence.load_game(path).state
    encoded_loaded = persistence.dumps_game(loaded)
    if encoded_before != encoded_loaded:
        raise AssertionError("Full persistent checkpoint does not round-trip exactly")
    after_rng = behavior.digest(state.rng_ai.getstate()), behavior.digest(state.board.rng.getstate())
    if before_rng != after_rng:
        raise AssertionError("Checkpoint operation changed the live RNG")
    actor = state.current_actor
    memory = state.ai_memory.get(actor, {})
    return {
        "path": str(path), "bytes": path.stat().st_size,
        "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "persistent_sha256": hashlib.sha256(encoded_before.encode("utf-8")).hexdigest(),
        "full_gameplay_sha256": behavior.full_game_signature(state),
        "ai_rng_sha256": before_rng[0], "world_rng_sha256": before_rng[1],
        "actor": actor, "turn_number": state.turn_number, "round_number": state.round_number,
        "phase": state.phase,
        "turn_context": json.loads(json.dumps(memory.get("turn_context", {}))),
        "pending_plan_sha256": behavior.digest(behavior.native(memory.get("pending_plan"))),
        "orders_sha256": behavior.digest(behavior.native(state.orders)),
        "intel_sha256": behavior.digest(behavior.native(state.intel)),
        "events_sha256": behavior.digest(behavior.native([
            (event.kind, event.actor, event.cell, event.payload,
             [(who, view.kind, view.actor, view.cell, view.payload) for who, view in event.views.items()])
            for event in state.events])),
        "roundtrip_exact": True, "elapsed_seconds_excluded_from_turn_timing": perf_counter() - started,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--reference", type=Path, default=Path("artifacts/yellow_ai_current_f69031f.json"))
    parser.add_argument("--case", default="campaign_64_seed_202")
    parser.add_argument("--before-global-turn", type=int, default=39)
    parser.add_argument("--output-dir", type=Path, default=Path(".local/optimization/late64_202"))
    parser.add_argument("--report", type=Path, default=Path("artifacts/optimization/replay_late64_202.json"))
    args = parser.parse_args(argv)
    project = Path(__file__).resolve().parents[1]
    output = args.output_dir.resolve()
    safe_root = (project / ".local" / "optimization").resolve()
    if not output.is_relative_to(safe_root):
        parser.error("Checkpoints must remain inside this project's .local/optimization")
    checkpoint_path = output / f"before_global_{args.before_global_turn}.json"
    if checkpoint_path.exists() or args.report.exists():
        parser.error("Refusing to overwrite an existing checkpoint/report")
    source = args.source_root.resolve()
    reference = json.loads(args.reference.read_text(encoding="utf-8-sig"))
    case = next(item for item in reference["cases"] if item["id"] == args.case)
    manifest = behavior.source_manifest(source)
    api = behavior.load_game_api(source, "domain", "yellow")
    persistence = importlib.import_module("strategy.persistence")
    settings = api.settings.GameSettings(**case["settings"])
    factions = [api.model.Faction(**{**record, "start": tuple(record["start"]) if record.get("start") is not None else None})
                for record in case["factions"]]
    report = {
        "status": "running", "started_utc": now(), "source": manifest,
        "tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "historical_reference": str(args.reference),
        "historical_reference_sha256": hashlib.sha256(args.reference.read_bytes()).hexdigest(),
        "case": args.case, "before_global_turn": args.before_global_turn,
        "environment": {"python": sys.version, "platform": platform.platform()},
        "scope": "Exact production prefix replay; observation instrumentation and checkpoint/digest I/O excluded from baseline-performance claims.",
        "settings": asdict(settings), "factions": case["factions"], "rows": [],
        "historical_contains_executable_commands": False,
    }
    output.mkdir(parents=True, exist_ok=True)
    started = perf_counter()
    try:
        state = api.model.GameState.new_game(settings, factions=factions)
        initial = behavior.describe_case(state, args.case)
        keys = ("initial_world_sha256", "initial_full_gameplay_sha256", "initial_ai_rng_sha256", "initial_world_rng_sha256", "starting_positions")
        for key in keys:
            if json.loads(json.dumps(initial[key], ensure_ascii=False)) != case[key]:
                raise AssertionError(f"Initial reference mismatch: {key}")
        report["initial_exact"] = True
        tracker = behavior.ContactTracker(api, state)
        for expected in case["turns"]:
            if state.turn_number == args.before_global_turn:
                report["checkpoint"] = checkpoint(api, state, checkpoint_path, persistence)
                behavior.atomic_report(args.report, report)
                print(f"CHECKPOINT global={state.turn_number} actor={state.current_actor} exact_roundtrip=True", flush=True)
            if state.turn_number != expected["global_turn"] or state.current_actor != expected["actor"]:
                raise AssertionError("Production authority token diverged before replay turn")
            turn_started = perf_counter()
            with command_trace(api, state) as trace:
                actual = behavior.play_own_turn(api, state, tracker, expected["own_turn"], controller="domain")
            compare_row(actual, expected)
            report["rows"].append({
                "global_turn": expected["global_turn"], "actor": expected["actor"], "own_turn": expected["own_turn"],
                "reference_exact": True, "observation": actual, "production_trace": trace,
                "trace_sha256": behavior.digest(trace),
                "diagnostic_elapsed_seconds": perf_counter() - turn_started,
            })
            behavior.atomic_report(args.report, report)
            print(f"REFERENCE MATCH global={expected['global_turn']} actor={expected['actor']} own={expected['own_turn']} commands={len(trace['executed'])} spent={actual['plans'][0]['work']} diagnostic={perf_counter()-turn_started:.3f}s", flush=True)
        final_hash = behavior.full_game_signature(state)
        if final_hash != case["final_full_gameplay_sha256"]:
            raise AssertionError("Final physical/economic/AI-RNG/world-RNG hash diverged")
        if "checkpoint" not in report:
            raise AssertionError("Requested checkpoint boundary was not reached")
        report.update(status="complete", final_gameplay_sha256=final_hash, final_reference_exact=True,
                      all_rows_reference_exact=True, source_unchanged=behavior.source_manifest(source)==manifest)
        if not report["source_unchanged"]:
            raise AssertionError("Frozen source changed during reconstruction")
    except BaseException as error:
        report.update(status="error", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        report.update(finished_utc=now(), total_diagnostic_seconds=perf_counter()-started)
        behavior.atomic_report(args.report, report)
    print(f"DONE rows={len(report['rows'])} exact=True checkpoint={checkpoint_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
