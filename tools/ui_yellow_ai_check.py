"""Explicit real-Tk rich YELLOW first-plan diagnostic; never player save I/O.

Run only in an exclusive CPU window after the natural brain is ready:
  python tools/ui_yellow_ai_check.py --size 150 --sides 8 --output artifacts/yellow/rich_ui.json
This is an authored QA position, not a balance/campaign/FPS measurement.
"""
from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=150)
    parser.add_argument("--sides", type=int, default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    from tools.yellow_fixtures import build_rich_yellow
    from strategy.main_menu import GameApplication
    from strategy.rules import Rules
    from strategy.settings import MIN_ZOOM, MAX_DETAIL_CELLS
    from strategy.persistence import LoadedGame
    import strategy.ai as ai_module
    import strategy.ui as ui_module

    fixture_started = time.monotonic()
    state, metadata = build_rich_yellow(size=args.size, faction_count=args.sides,
                                       seed="yellow-rich-ui-v1", full_memory=True)
    # Real incoming-turn preparation belongs to closed-fixture setup here;
    # the timed UI run includes its existing dispatch and first natural plan.
    result = Rules(state.settings).end_turn(state)
    if not result.ok:
        raise RuntimeError(result.reason)
    fixture_seconds = time.monotonic() - fixture_started
    actor = state.current_actor
    root = tk.Tk()
    root.attributes("-alpha", 0)
    errors, accepted, markers, statuses = [], [], [], []
    callback_metrics = {}
    root.report_callback_exception = lambda kind, value, _tb: errors.append({"type": kind.__name__, "message": str(value)})
    callback = [None]
    real_accept = ai_module.accept_plan
    report = {"fixture": metadata, "fixture_setup_seconds": fixture_seconds,
              "scope": "Authored current YELLOW QA; incoming preparation excluded; dispatch+first natural plan+camera included",
              "actor": actor, "size": args.size, "sides": args.sides}
    with tempfile.TemporaryDirectory() as directory:
        app = GameApplication(root, save_dir=directory, maximize=False)
        try:
            app.install_candidate(LoadedGame(state, {"viewer_id": state.turn_order[0]}))
            game = app.session
            game.autosave_enabled = False
            root.geometry("1100x760+40+40")
            root.update_idletasks()
            game.set_display_options(speed="fast", sound=False)
            game.camera.zoom = max(MIN_ZOOM, .10, game.camera.width * 1.2 / (args.size * 68),
                                   game.camera.height * 1.2 / (args.size * 68))
            game.camera.center_on(args.size / 2, args.size / 2)
            camera_updates = [0]
            def heartbeat():
                markers.append(time.monotonic())
                if len(markers) % 4 == 0:
                    before = game.camera.x, game.camera.y
                    game.camera.pan(12, 8)
                    game.request_render("view")
                    camera_updates[0] += (game.camera.x, game.camera.y) != before
                if not accepted:
                    callback[0] = root.after(5, heartbeat)
            def accept(current, plan):
                ok = real_accept(current, plan)
                if ok:
                    accepted.append({"actor": plan.actor, "turn": plan.turn_number,
                                     "work": plan.work_done, "commands": len(plan.commands),
                                     "kinds": [command.kind for command in plan.commands]})
                return ok
            def timed(name, function):
                def call(*values, **options):
                    before = time.monotonic()
                    try:
                        return function(*values, **options)
                    finally:
                        duration = time.monotonic() - before
                        item = callback_metrics.setdefault(name, {"calls": 0, "max_seconds": 0, "total_seconds": 0,
                                                                  "first_started_after_seconds": before - started})
                        item["calls"] += 1
                        item["max_seconds"] = max(item["max_seconds"], duration)
                        item["total_seconds"] += duration
                        item["last_finished_after_seconds"] = time.monotonic() - started
                return call
            started = time.monotonic()
            markers.append(started)
            with patch.object(ai_module, "accept_plan", side_effect=accept), \
                    patch.object(game, "_schedule_ai_run"), patch.object(ui_module, "play_sound"), \
                    patch.object(game, "_plan_ai_step", side_effect=timed("plan", game._plan_ai_step)), \
                    patch.object(game, "_orders_tick", side_effect=timed("orders", game._orders_tick)), \
                    patch.object(game, "_render", side_effect=timed("render", game._render)):
                callback[0] = root.after(5, heartbeat)
                app.resume()
                while not accepted and not errors and time.monotonic() - started < 20:
                    root.update()
                    statuses.append(game.status_lbl.cget("text"))
                    time.sleep(.002)
            elapsed = time.monotonic() - started
            if callback[0] is not None:
                root.after_cancel(callback[0])
                callback[0] = None
            gaps = [b - a for a, b in zip(markers, markers[1:])]
            report.update(elapsed_seconds=elapsed, accepted=accepted, heartbeat_samples=len(markers),
                          maximum_heartbeat_seconds=max(gaps, default=0), camera_updates=camera_updates[0],
                          renderer_mode=game.renderer.mode, canvas_items=len(game.canvas.find_all()),
                          visible_tiles=len(game.renderer.tiles), pooled_tiles=len(game.renderer.pool),
                          distinct_statuses=sorted(set(statuses)), callback_errors=errors,
                          timed_out=not bool(accepted), callback_metrics=callback_metrics,
                          execution={"phase": game.state.phase, "actor": game.actor, "ai_busy": game.ai_busy,
                                     "waiting_orders": getattr(game, "_ai_waiting_for_orders", False),
                                     "orders_busy": game._orders_busy, "pending_order_ids": len(game._orders_pending_ids),
                                     "active_orders": [{"id": order["id"], "index": order["index"], "path_cells": len(order["path"])}
                                                       for order in tuple(game.orders.active)[:3]],
                                     "planning_serial": game._planning_serial,
                                     "planner_present": game._planner is not None,
                                     "context": {key: game.state.ai_memory.get(actor, {}).get("turn_context", {}).get(key)
                                                 for key in ("initial", "spent", "remaining", "passes_started", "passes_finished", "stop_reason")}})
            planning_started = callback_metrics.get("plan", {}).get("first_started_after_seconds")
            report.update(actual_display_speed=game.state.settings.display_speed,
                          dispatch_elapsed_seconds=planning_started,
                          first_plan_elapsed_seconds=elapsed - planning_started if planning_started is not None else None,
                          environment={"python": sys.version, "os": platform.platform(),
                                       "tk": root.tk.call("package", "require", "Tk"),
                                       "tcl": root.tk.call("info", "patchlevel"),
                                       "windowing_system": root.tk.call("tk", "windowingsystem"),
                                       "screen": [root.winfo_screenwidth(), root.winfo_screenheight()],
                                       "tk_scaling": float(root.tk.call("tk", "scaling")),
                                       "window": root.geometry()})
            report["passed"] = bool(accepted and not errors and max(gaps, default=0) < .5
                                    and camera_updates[0] > 0 and game.renderer.mode == "overview"
                                    and len(game.renderer.pool) <= MAX_DETAIL_CELLS
                                    and len(game.canvas.find_all()) < MAX_DETAIL_CELLS * 3 + 1000)
        finally:
            if callback[0] is not None:
                root.after_cancel(callback[0])
            app.close()
    report["shutdown_callbacks"] = len(root.tk.call("after", "info"))
    report["passed"] = report.get("passed", False) and report["shutdown_callbacks"] == 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "fixture"}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
