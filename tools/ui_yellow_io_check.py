"""Explicit CURRENT-rich Tk I/O diagnostic; all save/load files are temporary.

PREPARE/compile is safe during campaigns. Run only in Root's exclusive CPU window:
 python tools/ui_yellow_io_check.py --output artifacts/yellow/rich_io_CURRENT.json
Manual save is the documented synchronous API: its blocking gap is reported,
not disguised as a responsive operation. Background save and application load
retain the fixed0.5s heartbeat criterion.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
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
    from tools.yellow_fixtures import build_rich_yellow, describe_rich_yellow
    from strategy.main_menu import GameApplication
    from strategy.camera import Camera
    from strategy.persistence import LoadedGame
    from strategy import persistence as saves
    from strategy.rules import Action
    import strategy.ui as ui_module

    setup_started = time.monotonic()
    state, metadata = build_rich_yellow(size=args.size, faction_count=args.sides,
                                       seed="yellow-rich-io-v1", full_memory=True)
    if state.current_faction.controller != "human":
        raise RuntimeError("The I/O diagnostic requires a human current actor; no AI is started")
    errors = []
    root = tk.Tk(); root.attributes("-alpha", 0)
    root.report_callback_exception = lambda kind, value, _tb: errors.append({"type": kind.__name__, "message": str(value)})
    report = {"fixture": metadata, "scope": "Authored CURRENT YELLOW rich position, not campaign/balance/FPS evidence"}
    heartbeat = {"after": None, "times": [], "camera_changes": 0, "mode": None, "guard_state": None}
    def digest(current):
        return hashlib.sha256(saves.dumps_game(current).encode("utf-8")).hexdigest()
    with tempfile.TemporaryDirectory() as directory:
        app = GameApplication(root, save_dir=directory, records_path=Path(directory) / "records.json", maximize=False)
        try:
            app.install_candidate(LoadedGame(state, {"viewer_id": state.current_actor}), source="new")
            game = app.session; game.autosave_enabled = False
            game.set_display_options(speed="fast", sound=False)
            root.geometry("1100x760+40+40")
            game.camera.zoom = .10; game.camera.center_on(args.size / 2, args.size / 2)
            game.request_render("view", "world", "hud"); root.update()
            original_rng = state.rng_ai.getstate(), state.board.rng.getstate()
            original_geometry = game.board.size, game.camera.width, game.camera.height
            original_hash = digest(state)
            report["setup_and_baseline_digest_seconds"] = time.monotonic() - setup_started
            def beat():
                if heartbeat["mode"] == "load" and game.state is not heartbeat["guard_state"]:
                    return
                heartbeat["times"].append(time.monotonic())
                if heartbeat["mode"] == "background" and len(heartbeat["times"]) % 4 == 0:
                    old = game.camera.x, game.camera.y, game.camera.zoom
                    direction = 1 if len(heartbeat["times"]) % 8 else -1
                    game.camera.pan(12 * direction, 8 * direction)
                    game.camera.zoom_at(200, 150, 1.02 if direction > 0 else 1 / 1.02)
                    game.request_render("view")
                    heartbeat["camera_changes"] += (game.camera.x, game.camera.y, game.camera.zoom) != old
                heartbeat["after"] = root.after(5, beat)
            def start(mode):
                heartbeat.update(mode=mode, times=[time.monotonic()], camera_changes=0, guard_state=game.state)
                heartbeat["after"] = root.after(5, beat)
                return heartbeat["times"][0]
            def stop(started):
                root.update()
                if heartbeat["after"] is not None:
                    root.after_cancel(heartbeat["after"])
                    heartbeat["after"] = None
                gaps = [b - a for a, b in zip(heartbeat["times"], heartbeat["times"][1:])]
                return {"elapsed_seconds": time.monotonic() - started,
                        "maximum_heartbeat_seconds": max(gaps, default=0),
                        "heartbeat_samples": len(heartbeat["times"]),
                        "camera_changes": heartbeat["camera_changes"]}
            with patch.object(ui_module, "play_sound"):
                manual_path = Path(directory) / "manual-current.json"
                started = start("manual")
                manual_ok = game.request_save(manual_path)
                report["manual_save"] = stop(started)
                report["manual_save"].update(ok=manual_ok, bytes=manual_path.stat().st_size if manual_path.exists() else None,
                                              synchronous=True,
                                              responsive=report["manual_save"]["maximum_heartbeat_seconds"] < .5)
                report["manual_state_unchanged"] = digest(game.state) == original_hash
                saved_camera = dict(game._presentation()["camera"])
                game.autosave_enabled = True
                started = start("background")
                background_started = game._save_autosave()
                future = game._save_future
                blocked = game._apply_action(Action("recruit", game.actor, target=game.state.factions[game.actor].start))
                while game.saving_active and time.monotonic() - started < 90:
                    root.update(); time.sleep(.002)
                report["background_save"] = stop(started)
                report["background_save"].update(started=background_started, timed_out=game.saving_active,
                                                  gameplay_blocked=not blocked.ok and blocked.code == "saving")
                try:
                    background_path = future.result() if future is not None and future.done() else None
                except Exception as error:
                    background_path = None
                    report["background_save"]["error"] = {"type": type(error).__name__, "message": str(error)}
                report["background_save"]["bytes"] = background_path.stat().st_size if background_path is not None else None
                report["background_state_unchanged"] = digest(game.state) == original_hash
                report["background_rng_unchanged"] = (game.state.rng_ai.getstate(), game.board.rng.getstate()) == original_rng
                report["background_geometry_unchanged"] = (game.board.size, game.camera.width, game.camera.height) == original_geometry
                if background_path is not None:
                    previous = game.state
                    started = start("load")
                    app.load_path(background_path)
                    while app._poll is not None and time.monotonic() - started < 90:
                        root.update(); time.sleep(.002)
                    report["application_load"] = stop(started)
                    report["application_load"].update(ok=game.state is not previous, timed_out=app._poll is not None,
                                                       paused=game.paused, actor=game.actor)
                    report["loaded_state_equal"] = digest(game.state) == original_hash
                    report["loaded_rng_equal"] = (game.state.rng_ai.getstate(), game.board.rng.getstate()) == original_rng
                    expected = Camera(args.size, game.camera.width, game.camera.height)
                    expected.x, expected.y, expected.zoom = saved_camera["x"], saved_camera["y"], saved_camera["zoom"]
                    expected.clamp()
                    report["loaded_camera_equal"] = all(abs(getattr(game.camera, name) - getattr(expected, name)) < 1e-8
                                                        for name in ("x", "y", "zoom"))
                report["environment"] = {"python": sys.version, "os": platform.platform(),
                    "tk": root.tk.call("package", "require", "Tk"), "tcl": root.tk.call("info", "patchlevel"),
                    "windowing_system": root.tk.call("tk", "windowingsystem"),
                    "screen": [root.winfo_screenwidth(), root.winfo_screenheight()],
                    "scaling": float(root.tk.call("tk", "scaling")), "window": root.geometry(),
                    "display_speed": game.state.settings.display_speed}
                report["callback_errors"] = errors
                report["temporary_files_only"] = True
                report["passed"] = bool(manual_ok and not errors and report["manual_state_unchanged"] and
                    report["background_state_unchanged"] and report["background_rng_unchanged"] and
                    report["background_geometry_unchanged"] and report["background_save"]["gameplay_blocked"] and
                    not report["background_save"]["timed_out"] and report["background_save"]["camera_changes"] > 0 and
                    report["background_save"]["maximum_heartbeat_seconds"] < .5 and
                    report.get("loaded_state_equal", False) and report.get("loaded_rng_equal", False) and
                    report.get("loaded_camera_equal", False) and report["application_load"]["maximum_heartbeat_seconds"] < .5)
        finally:
            if heartbeat["after"] is not None:
                root.after_cancel(heartbeat["after"])
            app.close()
    report["shutdown_callbacks"] = len(root.tk.call("after", "info"))
    report["passed"] = report.get("passed", False) and report["shutdown_callbacks"] == 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "fixture"}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
