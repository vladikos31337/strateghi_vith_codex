"""Selected-checkpoint AI timing/profiling; never changes production policy.

Each repeat reloads the same private checkpoint. Cold means a fresh interpreter;
warm means repeated checkpoint loads in one interpreter, not a second turn on a
mutated world. Full fingerprints/hashes and report I/O are outside turn timing.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import cProfile
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import importlib
import io
import json
from pathlib import Path
import pstats
import subprocess
import sys
import threading
from time import perf_counter, process_time
import tracemalloc

import optimization_common as common
import yellow_ai_behavior as behavior


@contextmanager
def observe(api, state):
    ai, turn, rules, intel = api.ai, api.ai_turn, api.rules, api.intel
    old_accept, old_done = turn.AITurn.accept, turn.AITurn.command_done
    old_apply, old_signature = rules.Rules.apply, turn.meaningful_signature
    old_begin = rules.Rules.resume_begin_turn
    snapshot_descriptor = ai.AISnapshot.__dict__["from_state"]
    old_snapshot, old_view, old_simulation = ai.AISnapshot.from_state, intel.action_view, ai._simulation_steps
    data = {"plans": [], "commands": [], "actions": [], "work_cursor": [],
            "incoming_prefix_at_end": [],
            "preparation_seconds": {"signature": 0., "snapshot": 0., "action_view_including_nested": 0., "simulation_steps": 0.}}
    start = [None]

    def accept(controller, plan):
        value = old_accept(controller, plan)
        if controller.state is state:
            data["plans"].append((plan, bool(value), perf_counter()-start[0]))
        return value

    def done(controller, command, result):
        value = old_done(controller, command, result)
        if controller.state is state:
            memory = state.ai_memory.get(controller.actor, {})
            # OrderResult holds the live mutable order dictionary. Preserve its
            # small command-boundary packet; frozen events/combat are stable.
            recorded = (replace(result, order=ai._copy_data(result.order))
                        if getattr(result, "order", None) is not None else result)
            data["commands"].append((command, recorded, memory.get("pending_plan", {}).get("cursor"),
                                     state.revision, len(state.events), perf_counter()-start[0]))
        return value

    def apply(self, position, action):
        value = old_apply(self, position, action)
        if position is state and value.ok and action.kind in {
                "capture", "move", "attack", "shoot", "recruit", "undo_recruit",
                "build_tower", "build_fort", "build_market", "build_barracks"}:
            data["actions"].append((action, value, perf_counter()-start[0]))
        return value

    def begin(self, position, *args, **kwargs):
        began = perf_counter()
        actor, turn_number = position.current_actor, position.turn_number
        try:
            return old_begin(self, position, *args, **kwargs)
        finally:
            if position is state:
                data["incoming_prefix_at_end"].append({
                    "actor": actor, "turn_number": turn_number,
                    "seconds": perf_counter() - began,
                    "scope": "incoming actor prefix inside end_turn; not the starting actor's completed prefix"})

    def signature(*args, **kwargs):
        began = perf_counter()
        try:
            return old_signature(*args, **kwargs)
        finally:
            data["preparation_seconds"]["signature"] += perf_counter()-began

    def snapshot(cls, *args, **kwargs):
        began = perf_counter()
        try:
            return old_snapshot(*args, **kwargs)
        finally:
            data["preparation_seconds"]["snapshot"] += perf_counter()-began

    def view(*args, **kwargs):
        began = perf_counter()
        try:
            return old_view(*args, **kwargs)
        finally:
            data["preparation_seconds"]["action_view_including_nested"] += perf_counter()-began

    def simulation(*args, **kwargs):
        iterator = old_simulation(*args, **kwargs)
        while True:
            began = perf_counter()
            try:
                value = next(iterator)
            except StopIteration as result:
                data["preparation_seconds"]["simulation_steps"] += perf_counter()-began
                return result.value
            data["preparation_seconds"]["simulation_steps"] += perf_counter()-began
            yield value

    turn.AITurn.accept, turn.AITurn.command_done = accept, done
    rules.Rules.apply, turn.meaningful_signature = apply, signature
    rules.Rules.resume_begin_turn = begin
    ai.AISnapshot.from_state = classmethod(snapshot)
    intel.action_view, ai._simulation_steps = view, simulation
    try:
        yield data, start
    finally:
        turn.AITurn.accept, turn.AITurn.command_done = old_accept, old_done
        rules.Rules.apply, turn.meaningful_signature = old_apply, old_signature
        rules.Rules.resume_begin_turn = old_begin
        ai.AISnapshot.from_state = snapshot_descriptor
        intel.action_view, ai._simulation_steps = old_view, old_simulation


def run_one(api, persistence, args, index, golden):
    loaded_at = perf_counter()
    state = persistence.load_game(args.checkpoint).state
    load_seconds = perf_counter()-loaded_at
    initial = common.persistent_fingerprint(state)
    initial_rng = common.rng_fingerprint(state)
    actor = state.current_actor
    from strategy.turns import pending_turn_phases
    starting_prefix = {"actor": actor, "turn_number": state.turn_number,
                       "pending": list(pending_turn_phases(state)),
                       "scope": "checkpoint entry; the actor's prefix is already complete in this fixture"}
    profile = cProfile.Profile() if args.mode == "profile" else None
    rss = [common.process_memory()]
    stop_polling = threading.Event()

    def poll():
        while not stop_polling.wait(.1):
            rss.append(common.process_memory())

    thread = threading.Thread(target=poll, name="benchmark-os-memory", daemon=True)
    if args.mode == "prep-memory":
        from strategy.orders import OrdersEngine
        engine = OrdersEngine(state)
        while engine.active:
            engine.step()
        before = common.persistent_fingerprint(state)
        tracemalloc.start()
        began = perf_counter()
        signature = api.ai_turn.meaningful_signature(state)
        snapshot = api.ai.AISnapshot.from_state(state)
        current_bytes, peak_bytes = tracemalloc.get_traced_memory()
        statistics = tracemalloc.take_snapshot().statistics("lineno")[:20]
        elapsed = perf_counter()-began
        tracemalloc.stop()
        after = common.persistent_fingerprint(state)
        if before != after:
            raise AssertionError("Read-only preparation changed persistent state")
        return dict(mode=args.mode, scope="signature+authorized snapshot after production initial routes drained; not fullturn", load_seconds=load_seconds,
                    seconds=elapsed, traced_current_bytes=current_bytes, traced_peak_bytes=peak_bytes,
                    top_allocations=[str(item) for item in statistics], persistent_unchanged=True,
                    snapshot_actor=snapshot.actor, meaningful_signature=signature, os_memory=common.process_memory())
    with observe(api, state) as (trace, clock):
        iterator = api.ai_turn.iter_ai_turn(state, end_turn=True)
        maximum_slice = 0.
        # This interpreter's cProfile includes interleaved polling-thread
        # events in its graph. Profile single-threaded; OS memory is measured
        # separately in unprofiled timing runs and the prep-memory mode.
        if profile is None:
            thread.start()
        clock[0] = perf_counter()
        cpu_started = process_time()
        if profile:
            profile.enable()
        try:
            while True:
                began = perf_counter()
                try:
                    next(iterator)
                except StopIteration as result:
                    maximum_slice = max(maximum_slice, perf_counter()-began)
                    summary = result.value
                    break
                maximum_slice = max(maximum_slice, perf_counter()-began)
                memory = state.ai_memory.get(actor, {})
                context = memory.get("turn_context", {})
                trace["work_cursor"].append([context.get("spent"), context.get("remaining"),
                                              memory.get("pending_plan", {}).get("cursor")])
        finally:
            elapsed = perf_counter()-clock[0]
            cpu_elapsed = process_time()-cpu_started
            if profile:
                profile.disable()
            stop_polling.set()
            if thread.is_alive():
                thread.join()
    # All recursive copies, canonical hashes and report creation follow timing.
    commands = [behavior.native(api.ai.command_to_dict(command)) for command, *_ in trace["commands"]]
    expected_commands = [entry["command"] for entry in golden["executed"]]
    plans = []
    for plan, accepted, stamp in trace["plans"]:
        plans.append(dict(accepted=accepted, seconds=stamp, work=plan.work_done, stop_reason=plan.stop_reason,
                          commands_sha256=behavior.digest(behavior.native([api.ai.command_to_dict(command) for command in plan.commands])),
                          rng_after_sha256=behavior.digest(plan.rng_after), memory_sha256=behavior.digest(behavior.native(plan.memory))))
    exact = commands == expected_commands and trace["work_cursor"] == golden["yield_work_cursor"]
    exact = exact and all(
        item["commands_sha256"] == original["commands_sha256"]
        and item["rng_after_sha256"] == original["plan_rng_after_sha256"]
        and item["memory_sha256"] == original["memory_sha256"]
        and item["work"] == original["work_done"] and item["stop_reason"] == original["stop_reason"]
        for item, original in zip(plans, golden["plans"])) and len(plans) == len(golden["plans"])
    exact = exact and [item[2] for item in trace["commands"]] == [item["pending_cursor"] for item in golden["executed"]]
    exact = exact and all(
        bool(result.ok) == original["ok"] and result.reason == original["reason"]
        and revision == original["revision"] and event_count == original["event_count"]
        for (_, result, _, revision, event_count, _), original
        in zip(trace["commands"], golden["executed"]))
    if not exact:
        raise AssertionError("Exact golden commands/RNG/memory/work-yield/cursor trace diverged")
    outcome_hash = common.digest([(command, result, cursor, revision, event_count)
                                 for command, result, cursor, revision, event_count, _ in trace["commands"]])
    first_plan = trace["plans"][0][2] if trace["plans"] else None
    first_planned = next((stamp for _, _, stamp in trace["actions"]
                          if first_plan is not None and stamp >= first_plan), None)
    result = dict(mode=args.mode, repeat=index, warmth=args.warmth, load_seconds=load_seconds,
                  whole_turn_seconds=elapsed, first_plan_seconds=first_plan,
                  whole_turn_process_cpu_seconds=cpu_elapsed,
                  starting_actor_prefix=starting_prefix,
                  incoming_actor_prefix_at_end=trace["incoming_prefix_at_end"],
                  first_any_actual_action_seconds=trace["actions"][0][2] if trace["actions"] else None,
                  first_planned_actual_action_seconds=first_planned, max_generator_slice_seconds=maximum_slice,
                  preparation_seconds=trace["preparation_seconds"],
                  initial_persistent_fingerprint=initial, initial_rng_fingerprint=initial_rng,
                  final_persistent_fingerprint=common.persistent_fingerprint(state), final_rng_fingerprint=common.rng_fingerprint(state),
                  commands_sha256=common.digest(commands), per_command_outcome_sha256=outcome_hash,
                  work_cursor_sha256=common.digest(trace["work_cursor"]),
                  commands=len(commands), plans=plans, golden_trace_exact=True,
                  spent=summary.work_spent, remaining=summary.remaining_work, stop_reason=summary.stop_reason,
                  end_turn_committed=summary.end_turn_committed,
                  memory={"samples":len(rss),
                          "scope": "before turn only; profiling disables the polling thread" if profile else "initial and sampled during the unprofiled turn",
                          **{key:max(item[key] or 0 for item in rss) for key in (
                      "rss_bytes", "private_bytes", "peak_rss_bytes", "peak_private_bytes")}},
                  interpretation="Headless measured turn includes lightweight timing/outcome references and OS polling; expensive hashes/load/report excluded. Nested preparation measurements overlap.")
    if args.save_final is not None and index == 0:
        args.save_final.parent.mkdir(parents=True, exist_ok=True)
        persistence.save_game(args.save_final, state)
        if common.persistent_fingerprint(state) != result["final_persistent_fingerprint"]:
            raise AssertionError("Post-timing save changed final persistent state")
        result["saved_final_checkpoint"] = {
            "path": str(args.save_final),
            "file_sha256": hashlib.sha256(args.save_final.read_bytes()).hexdigest(),
            "persistent_fingerprint": result["final_persistent_fingerprint"],
            "excluded_from_turn_timing": True,
        }
    if profile:
        path = args.profile_dir / f"{args.output.stem}_{args.warmth}_{index}.prof"
        if path.exists():
            raise FileExistsError(f"Refusing to overwrite an existing profile: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        profile.dump_stats(str(path))
        output = io.StringIO()
        pstats.Stats(profile, stream=output).sort_stats("cumulative").print_stats(40)
        result.update(profile_path=str(path), profile_top_cumulative=output.getvalue(), profiler_overhead=True)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, default=Path(".local/optimization/late64_202/before_global_39.json"))
    parser.add_argument("--golden", type=Path, default=Path("artifacts/optimization/replay_late64_202_ATTEMPT2.json"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile-dir", type=Path, default=Path(".local/optimization/profiles"))
    parser.add_argument("--save-final", type=Path, help="Optional private after-turn checkpoint, saved outside measured time")
    parser.add_argument("--mode", choices=("timing", "profile", "prep-memory"), default="timing")
    parser.add_argument("--warmth", choices=("cold", "warm"), default="cold")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args(argv)
    if args.output.exists() or args.repeats < 1:
        parser.error("Require new output and positive repeats")
    project = Path(__file__).resolve().parents[1]
    private = (project / ".local" / "optimization").resolve()
    if not args.checkpoint.resolve().is_relative_to(private):
        parser.error("Only synthetic checkpoints inside .local/optimization may be read")
    if not args.profile_dir.resolve().is_relative_to(private):
        parser.error("Profiles must remain inside .local/optimization")
    if args.save_final is not None and (not args.save_final.resolve().is_relative_to(private)
                                        or args.save_final.exists()):
        parser.error("Final checkpoint must be new and inside .local/optimization")
    if not any(args.output.resolve().is_relative_to(base) for base in (
            private, (project / "artifacts" / "optimization").resolve())):
        parser.error("Reports must remain in optimization's private/public artifact directories")
    if args.warmth == "cold" and args.repeats != 1:
        parser.error("A cold repeat requires its own Python interpreter")
    source = args.source_root.resolve()
    manifest = behavior.source_manifest(source)
    api = behavior.load_game_api(source, "domain", "yellow")
    persistence = importlib.import_module("strategy.persistence")
    golden = json.loads(args.golden.read_text(encoding="utf-8-sig"))
    target = next(item["production_trace"] for item in golden["rows"] if item["global_turn"] == 39)
    report = dict(status="running", started_utc=datetime.now(timezone.utc).isoformat(), source=manifest,
                  tool_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), environment=common.environment(),
                  checkpoint_sha256=hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
                  mode=args.mode, warmth=args.warmth, samples=[])
    try:
        for index in range(args.repeats):
            result = run_one(api, persistence, args, index, target)
            if args.warmth == "warm":
                result["warmth"] = "initial-in-same-process-series" if index == 0 else "same-process-warm"
            report["samples"].append(result)
            if args.mode != "prep-memory":
                for key in ("initial_persistent_fingerprint", "final_persistent_fingerprint", "final_rng_fingerprint",
                            "commands_sha256", "per_command_outcome_sha256", "work_cursor_sha256"):
                    if result[key] != report["samples"][0][key]:
                        raise AssertionError(f"Repeated checkpoint changed {key}")
                print(f"{args.mode}/{args.warmth}/{index}: first={result['first_plan_seconds']:.3f}s planned_action={result['first_planned_actual_action_seconds']:.3f}s whole={result['whole_turn_seconds']:.3f}s exact=True", flush=True)
            else:
                print(f"prep-memory: {result['seconds']:.3f}s traced_peak={result['traced_peak_bytes']} exact=True", flush=True)
            behavior.atomic_report(args.output, report)
        report["status"] = "complete"
        report["source_unchanged"] = behavior.source_manifest(source) == manifest
        if not report["source_unchanged"]:
            raise AssertionError("Frozen source changed")
        if args.mode != "prep-memory":
            eligible = report["samples"][1:] if args.warmth == "warm" else report["samples"]
            report["summary_scope"] = ("Same-process repeats, excluding the initial warmup; each reloads the same checkpoint and fresh model."
                                       if args.warmth == "warm" else "Fresh interpreter, same checkpoint.")
            report["summary"] = {key: common.summarize_seconds([item[key] for item in eligible])
                                 for key in ("first_plan_seconds", "first_planned_actual_action_seconds", "whole_turn_seconds")}
    except BaseException as error:
        report.update(status="error", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        behavior.atomic_report(args.output, report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
