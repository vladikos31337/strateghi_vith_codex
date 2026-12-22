"""Actual Tk scheduler on a private exact AI checkpoint, no synthetic replans.

Compile/preparation is safe without a display; execution requires its own CPU
window. All reports/checkpoints stay under .local. Source imports are isolated.
The session is paused during load/initial painting/proofs; only resume_session
starts the timed production scheduler. Stop before the next actor's scheduler.

python tools/optimization_ai_gui.py --source-root .local/optimization_baseline_a6954e5 \
  --checkpoint .local/optimization/late64_202/before_global_39.json \
  --oracle-final .local/optimization/late64_202/after_global39.json \
  --speed fast --repeats 1 --output .local/optimization/A_GUI_BEFORE.json
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import importlib
import json
from pathlib import Path
import tempfile
from time import perf_counter, sleep
from types import SimpleNamespace

from optimization_common import (canonical, digest, environment, persistent_equal,
                                 persistent_fingerprint, process_memory, rng_fingerprint)
from optimization_routes import (CallProbe, Heartbeat, local_path, overview_zoom,
                                 scene_counts)
from yellow_ai_behavior import atomic_report, load_game_api, source_manifest


VERSION = 1


@contextmanager
def production_observers(api, state, actor, started):
    """Only tiny immutable receipts inside timings; encode/hash after stopping."""
    cls = api.ai_turn.AITurn
    original_accept, original_done = cls.accept, cls.command_done
    original_apply = api.rules.Rules.apply
    trace = {"plans": [], "executed": [], "first_plan_seconds": None,
             "first_any_actual_action": None, "first_planned_actual_action": None}
    def accept(controller, plan):
        accepted = original_accept(controller, plan)
        if controller.state is state and controller.actor == actor:
            stamp = perf_counter() - started
            trace["plans"].append({"seconds": stamp, "accepted": bool(accepted),
                "work": plan.work_done, "stop_reason": plan.stop_reason,
                "commands": tuple(plan.commands), "base_revision": plan.base_revision})
            if accepted and trace["first_plan_seconds"] is None:
                trace["first_plan_seconds"] = stamp
        return accepted
    def done(controller, command, result):
        returned = original_done(controller, command, result)
        if controller.state is state and controller.actor == actor:
            trace["executed"].append({"command": command, "ok": bool(result.ok),
                "reason": result.reason,
                "cursor": state.ai_memory.get(actor, {}).get("pending_plan", {}).get("cursor")})
        return returned
    def apply(rules, current, action=None):
        result = original_apply(rules, current, action)
        if (current is state and action is not None and action.actor == actor
                and result.ok and action.kind != "end_turn"):
            record = {"seconds": perf_counter() - started, "kind": action.kind}
            if trace["first_any_actual_action"] is None:
                trace["first_any_actual_action"] = record
            if trace["first_plan_seconds"] is not None and trace["first_planned_actual_action"] is None:
                trace["first_planned_actual_action"] = record
        return result
    cls.accept, cls.command_done, api.rules.Rules.apply = accept, done, apply
    try:
        yield trace
    finally:
        cls.accept, cls.command_done, api.rules.Rules.apply = original_accept, original_done, original_apply


def trace_proof(api, trace):
    executed = [{"command": api.ai.command_to_dict(item["command"]),
                 "ok": item["ok"], "reason": item["reason"], "cursor": item["cursor"]}
                for item in trace["executed"]]
    plans = [{"accepted": item["accepted"], "work": item["work"],
              "stop_reason": item["stop_reason"], "base_revision": item["base_revision"],
              "commands": [api.ai.command_to_dict(command) for command in item["commands"]]}
             for item in trace["plans"]]
    return {"plans": canonical(plans), "executed": canonical(executed),
            "plans_sha256": digest(plans), "executed_sha256": digest(executed),
            "command_count": len(executed), "rejected": sum(not item["ok"] for item in executed)}


def run_once(api, checkpoint, oracle_text, args):
    import tkinter as tk
    ui = importlib.import_module("strategy.ui")
    load_started = perf_counter()
    loaded = api.persistence.loads_game(checkpoint)
    load_seconds = perf_counter() - load_started
    state, actor, turn = loaded.state, loaded.state.current_actor, loaded.state.turn_number
    if state.current_faction.controller != "bot":
        raise ValueError("Exact AI GUI diagnostic needs the checkpoint's current actor to be a bot")
    root = tk.Tk()
    try:
        root.attributes("-alpha", 0.0)
    except tk.TclError:
        root.withdraw()
    errors = []
    root.report_callback_exception = lambda kind, value, _tb: errors.append(
        {"type": kind.__name__, "message": str(value)})
    with tempfile.TemporaryDirectory(prefix="strategy-ai-gui-") as temporary:
        sound = ui.play_sound
        ui.play_sound = lambda *_: None
        app = ui.StrategyGame(root, prompt_new_game=False, maximize=False, initial_state=state,
            initial_presentation=loaded.presentation, initial_mode="paused", autosave=False,
            save_dir=temporary, records_path=Path(temporary) / "records.json")
        root.geometry("1100x760+40+40")
        app.set_display_options(speed=args.speed, sound=False)
        root.update_idletasks()
        app.camera.zoom = overview_zoom(app)
        app.camera.center_on(app.board.size / 2, app.board.size / 2)
        # Paint while paused, without calling resume/_begin_actor or a planner.
        paint_started = perf_counter()
        with app.renderer.canvas_batch():
            app._render_frame({"view", "world", "overlay", "orders", "hud", "floats"})
        root.update_idletasks()
        first_paint_seconds = perf_counter() - paint_started
        initial = persistent_fingerprint(state)
        initial_rng = rng_fingerprint(state)
        memory_before = process_memory()
        old_begin = app._begin_actor
        boundary = {"finished_seconds": None, "actor": None, "turn": None}
        pulse, calls = Heartbeat(root), CallProbe()
        nav = {"scheduled": args.navigation_steps, "attempts": 0,
               "actual_camera_changes": 0, "hover_events": 0, "after": None}
        started = None
        def begin_boundary():
            if app.actor != actor or state.turn_number != turn:
                boundary.update(finished_seconds=perf_counter() - started,
                                actor=app.actor, turn=state.turn_number)
                app.pause_session()
                return
            return old_begin()
        app._begin_actor = begin_boundary
        for name in ("_begin_actor", "_plan_ai_step", "_run_ai_step", "_orders_tick", "_render"):
            calls.wrap(app, name)
        first_plan_callback = [None]
        timed_plan_step = app._plan_ai_step
        def plan_entry(*values, **options):
            if first_plan_callback[0] is None:
                first_plan_callback[0] = perf_counter() - started
            return timed_plan_step(*values, **options)
        app._plan_ai_step = plan_entry
        def navigate():
            nav["after"] = None
            if boundary["finished_seconds"] is not None or app.paused:
                return
            index = nav["attempts"]
            if index < args.navigation_steps:
                previous = app.camera.x, app.camera.y, app.camera.zoom
                dx, dy = ((12, 6), (-12, 6), (-12, -6), (12, -6))[(index // 12) % 4]
                app.camera.pan(dx, dy)
                app.request_render("view")
                nav["actual_camera_changes"] += previous != (app.camera.x, app.camera.y, app.camera.zoom)
                app.on_mouse_move(SimpleNamespace(x=(index * 41) % app.camera.width,
                                                  y=(index * 31) % app.camera.height))
                nav["hover_events"] += 1
                nav["attempts"] += 1
                nav["after"] = root.after(20, navigate)
        before_scene = scene_counts(app)
        timed_out = False
        try:
            started = perf_counter()
            pulse.start()
            with production_observers(api, state, actor, started) as trace:
                nav["after"] = root.after(20, navigate)
                app.resume_session()
                while boundary["finished_seconds"] is None and not errors:
                    root.update()
                    if state.winner is not None and state.phase == "finished":
                        boundary.update(finished_seconds=perf_counter() - started,
                                        actor=app.actor, turn=state.turn_number)
                        app.pause_session()
                        break
                    if perf_counter() - started > args.timeout_seconds:
                        timed_out = True
                        app.pause_session()
                        break
                    sleep(.002)
            heartbeat = pulse.stop()
            if nav["after"] is not None:
                root.after_cancel(nav["after"])
                nav["after"] = None
            memory_after = process_memory()
            # Everything below is outside the operation/heartbeat measurement.
            final_fingerprint = persistent_fingerprint(state)
            final_rng = rng_fingerprint(state)
            proof = trace_proof(api, trace)
            oracle_equal = None
            if oracle_text is not None:
                oracle = api.persistence.loads_game(oracle_text).state
                oracle.settings = replace(oracle.settings, display_speed=args.speed, sound_enabled=False)
                oracle.board.settings = oracle.settings
                oracle_equal = persistent_equal(oracle, state)
            context = state.ai_memory.get(actor, {}).get("turn_context", {})
            row = {"load_seconds_excluded": load_seconds,
                "initial_paint_seconds_excluded": first_paint_seconds,
                "environment": environment(root), "initial_actor": actor, "initial_turn": turn,
                "initial_persistent_fingerprint": initial, "initial_rng_fingerprint": initial_rng,
                "initial_scene": before_scene, "final_scene": scene_counts(app),
                "actual_display_speed": state.settings.display_speed,
                "preparation_before_first_plan_callback_seconds": first_plan_callback[0],
                "first_plan_accepted_seconds": trace["first_plan_seconds"],
                "first_any_actual_rules_action": trace["first_any_actual_action"],
                "first_actual_rules_action_after_accept": trace["first_planned_actual_action"],
                "whole_own_turn_seconds": boundary["finished_seconds"],
                "plan_accept_times": [item["seconds"] for item in trace["plans"]],
                "heartbeat": heartbeat, "navigation": nav, "callbacks": calls.stats,
                "response_targets": {
                    "maximum_gap_le_point5": heartbeat["including_operation_boundaries"]["max"] <= .5,
                    "p95_gap_le_point1": heartbeat["including_operation_boundaries"]["p95"] <= .1,
                    "gaps_count": heartbeat["including_operation_boundaries"]["count"],
                    "note": "Targets are observations, separate from functional completion; no whole-turn latency SLA is invented."},
                "memory_before_operation": memory_before, "memory_after_operation_before_proofs": memory_after,
                "final_persistent_fingerprint": final_fingerprint, "final_rng_fingerprint": final_rng,
                "final_actor": state.current_actor, "final_turn": state.turn_number,
                "phase": state.phase, "paused_before_incoming_scheduler": app.paused,
                "ledger": {key: context.get(key) for key in ("initial", "spent", "remaining", "status", "stop_reason")},
                "active_orders": len(app.orders.active), "trace": proof,
                "headless_final_all_persistent_fields_equal": oracle_equal,
                "timed_out": timed_out, "errors": errors}
        finally:
            calls.close()
            app._begin_actor = old_begin
            if nav["after"] is not None:
                root.after_cancel(nav["after"])
            app.close()
            ui.play_sound = sound
            try:
                callbacks_after_close = root.tk.call("after", "info")
            except tk.TclError:
                callbacks_after_close = ()
        row["callbacks_after_close"] = list(callbacks_after_close)
        row["checks"] = {"no_timeout": not timed_out, "no_callback_errors": not errors,
            "no_callbacks_after_close": not callbacks_after_close,
            "next_actor_scheduler_not_run": (row["final_turn"] == turn + 1 or state.winner is not None)
                                            and row["paused_before_incoming_scheduler"],
            "no_rejected_commands": proof["rejected"] == 0,
            "spent_plus_remaining_exact": context.get("spent", 0) + context.get("remaining", 0) == context.get("initial"),
            "navigation_changed_camera": nav["actual_camera_changes"] > 0}
        if oracle_text is not None:
            row["checks"]["headless_final_exact"] = oracle_equal is True
        return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--oracle-final", type=Path)
    parser.add_argument("--golden-report", type=Path)
    parser.add_argument("--speed", choices=("normal", "fast"), default="fast")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--navigation-steps", type=int, default=120)
    parser.add_argument("--timeout-seconds", type=float, default=600)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.oracle_final and not args.golden_report:
        parser.error("Require a real headless final checkpoint or an approved UI golden report")
    output = local_path(args.output)
    if output.exists():
        parser.error("Preserve baseline reports: choose a fresh output name")
    if args.repeats < 1 or args.navigation_steps < 1 or args.timeout_seconds <= 0:
        parser.error("Repeat/step/observer-timeout values must be positive")
    checkpoint_path = local_path(args.checkpoint)
    checkpoint = checkpoint_path.read_text(encoding="utf-8")
    oracle_text = local_path(args.oracle_final).read_text(encoding="utf-8") if args.oracle_final else None
    golden = json.loads(local_path(args.golden_report).read_text(encoding="utf-8")) if args.golden_report else None
    if golden and not oracle_text and args.speed != golden["arguments"]["speed"]:
        parser.error("Cross-speed all-field proof requires --oracle-final for display-only normalization")
    source = args.source_root.resolve()
    api = load_game_api(source, "domain", "yellow")
    api.persistence = importlib.import_module("strategy.persistence")
    report = {"version": VERSION, "status": "running", "created_utc": datetime.now(timezone.utc).isoformat(),
        "source_before": source_manifest(source), "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "common_sha256": hashlib.sha256(Path(__file__).with_name("optimization_common.py").read_bytes()).hexdigest(),
        "checkpoint": str(checkpoint_path), "checkpoint_sha256": hashlib.sha256(checkpoint.encode("utf-8")).hexdigest(),
        "arguments": {key: str(value) if isinstance(value, Path) else value for key, value in vars(args).items()},
        "scope": "Actual StrategyGame scheduler, same checkpoint; setup/paint/proofs/report excluded. Camera/hover are read-only. Sound off; requested display speed recorded.",
        "navigation_scope": "The same ordered at-most120-step navigation sequence is scheduled every20ms until the operation ends; actual delivered count is recorded, not claimed identical when operation durations differ.",
        "proof_scope": "Strict reader unchanged; all fields compared to optional real headless final state. Display speed/sound alone normalized on detached oracle. No headless simulation is run by this tool.",
        "rows": []}
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_report(output, report)
    try:
        for repeat in range(args.repeats):
            row = run_once(api, checkpoint, oracle_text, args)
            row["repeat"] = repeat + 1
            if golden:
                expected = golden["rows"][0]
                row["checks"]["golden_checkpoint_exact"] = report["checkpoint_sha256"] == golden["checkpoint_sha256"]
                # canonical encodes game tuple/list types explicitly; its own
                # mapping-pair carriers become JSON arrays when reports are read.
                native_trace = json.loads(json.dumps(row["trace"], ensure_ascii=False))
                row["checks"]["golden_commands_exact"] = native_trace == expected["trace"]
                row["checks"]["golden_final_rng_exact"] = row["final_rng_fingerprint"] == expected["final_rng_fingerprint"]
                if args.speed == golden["arguments"]["speed"]:
                    row["checks"]["golden_all_persistent_exact"] = row["final_persistent_fingerprint"] == expected["final_persistent_fingerprint"]
            report["rows"].append(row)
            atomic_report(output, report)
            print(f"Actual AI GUI repeat {repeat+1} checkpointed", flush=True)
        report["status"] = "completed" if all(all(row["checks"].values()) for row in report["rows"]) else "completed_with_failed_checks"
    except BaseException as error:
        report.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "error",
                      error={"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        report["source_after"] = source_manifest(source)
        report["source_unchanged"] = report["source_before"] == report["source_after"]
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        atomic_report(output, report)
    return 0 if report["status"] == "completed" and report["source_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
