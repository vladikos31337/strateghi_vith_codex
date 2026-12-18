"""One actual Tk heartbeat measurement around a full150×8 autosave."""
from __future__ import annotations
import copy
import gc
import json
from pathlib import Path
import platform
import sys
import tempfile
import threading
import time
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import benchmark_green as bench
from strategy.ui import StrategyGame
from strategy.persistence import LoadedGame
from strategy.intel import cache_stats

state = bench.late_fixture(150)
ai = bench.one_ai_turn(state)
root = tk.Tk()
root.attributes("-alpha", 0)
directory = tempfile.TemporaryDirectory()
game = StrategyGame(root, prompt_new_game=False, maximize=False, save_dir=directory.name)
errors = []
root.report_callback_exception = lambda *error: errors.append(str(error[1]))
root.geometry("1100x760+40+40")
with patch.object(game, "_begin_actor"):
    assert game._install_loaded(LoadedGame(state, {"viewer_id": 0, "camera": {"x": 0, "y": 0, "zoom": 1}}))
    root.update()
    before = (state.revision, state.turn_number, state.rng_ai.getstate(),
              tuple((actor, faction.gold) for actor, faction in state.factions.items()),
              copy.deepcopy(state.bookmarks), sum(map(sum, state.board.power)), len(state.events))
    geometry = dict(cache_stats(state))
    diagnostic_start = time.perf_counter()
    collections, collection_starts, slow_callbacks = [], {}, []
    def gc_event(phase, info):
        thread = threading.get_ident()
        key = (thread, info["generation"])
        if phase == "start":
            collection_starts[key] = time.perf_counter()
        else:
            ended = time.perf_counter()
            began = collection_starts.pop(key, ended)
            collections.append({"generation": info["generation"], "thread_id": thread,
                                "thread_name": threading.current_thread().name,
                                "at_seconds": began - diagnostic_start,
                                "duration_seconds": ended - began,
                                "collected": info.get("collected", 0)})
    gc.callbacks.append(gc_event)
    for callback_name in ("_save_autosave", "_poll_autosave", "_begin_actor",
                           "_plan_ai_step", "_view", "_render", "_refresh_continue"):
        original_callback = getattr(game, callback_name)
        def timed_callback(*args, _original=original_callback, _name=callback_name, **kwargs):
            began = time.perf_counter()
            try:
                return _original(*args, **kwargs)
            finally:
                duration = time.perf_counter() - began
                if duration > .1:
                    slow_callbacks.append({"name": _name, "at_seconds": began - diagnostic_start,
                                           "duration_seconds": duration,
                                           "thread_name": threading.current_thread().name})
        setattr(game, callback_name, timed_callback)
    markers, camera_steps = [time.perf_counter()], []
    def pulse():
        markers.append(time.perf_counter())
        if game.saving_active:
            if len(markers) % 4 == 0:
                game.camera.pan(5 if len(markers) % 8 else -5, 0)
                game.request_render("view")
                game._set_hover((10, len(markers) % 12))
                camera_steps.append(time.perf_counter())
            root.after(10, pulse)
    started = time.perf_counter()
    assert game._save_autosave()
    root.after(10, pulse)
    deadline = started + 90
    while game.saving_active and time.perf_counter() < deadline:
        root.update()
        time.sleep(.001)
    elapsed = time.perf_counter() - started
    assert not game.saving_active, "Autosave exceeded90s."
    root.update()
    after = (state.revision, state.turn_number, state.rng_ai.getstate(),
             tuple((actor, faction.gold) for actor, faction in state.factions.items()),
             copy.deepcopy(state.bookmarks), sum(map(sum, state.board.power)), len(state.events))
    assert before == after, "Autosave/camera mutated authoritative state."
    assert cache_stats(state) == geometry, "Camera rebuilt visibility."
    gaps = [b - a for a, b in zip(markers, markers[1:])]
    files = [path for path in game._autosaves.paths if path.exists()]
    report = {
        "python": platform.python_version(), "tk": root.tk.call("info", "patchlevel"),
        "windowing_system": root.tk.call("tk", "windowingsystem"),
        "screen": [root.winfo_screenwidth(), root.winfo_screenheight()],
        "size": 150, "factions": 8, "known_cells": sum(len(record["cells"]) for record in state.intel.values()),
        "bytes": max((path.stat().st_size for path in files), default=0),
        "autosave_seconds": elapsed, "max_heartbeat_gap_seconds": max(gaps),
        "heartbeat_samples": len(markers), "camera_steps": len(camera_steps),
        "state_unchanged": before == after, "geometry_unchanged": cache_stats(state) == geometry,
        "callback_errors": errors, "prelude_ai": ai,
        "main_thread_id": threading.get_ident(), "gc_collections": collections,
        "slow_callbacks": slow_callbacks,
        "heartbeat_gaps_over_100ms": [{"at_seconds": a - diagnostic_start, "duration_seconds": b - a}
                                     for a, b in zip(markers, markers[1:]) if b - a > .1],
    }
    gc.callbacks.remove(gc_event)
for callback in root.tk.call("after", "info"):
    root.after_cancel(callback)
game.close()
report["pending_after_shutdown"] = len(root.tk.call("after", "info"))
directory.cleanup()
Path(__file__).with_name("gui_late_autosave_diagnostic.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps(report))
assert not errors
assert report["max_heartbeat_gap_seconds"] < .5, "GUI heartbeat exceeded500ms."
