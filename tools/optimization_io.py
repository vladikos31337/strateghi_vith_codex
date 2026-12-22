"""Baseline-only CURRENT-rich I/O measurements through real Tk entry points.

Run only in the orchestrator's exclusive CPU window. No production module is
modified. All saves, slot rings and records live in TemporaryDirectory. Cold
means a fresh Python process/application, not a flushed OS filesystem cache.
RSS and tracemalloc are separate runs: never compare tracer timings to RSS runs.

Examples (these are expensive, explicit diagnostics, not test discovery):
  python tools/optimization_io.py --output artifacts/optimization/io_before.json
  python tools/optimization_io.py --routes all --repeats 1 --temperatures warm \
      --output artifacts/optimization/io_entrypoints_before.json
  python tools/optimization_io.py --routes snapshot --memory tracemalloc \
      --repeats 1 --temperatures cold --output artifacts/optimization/io_allocations.json
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timezone
import gc
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from tools.optimization_common import (
    environment, fingerprint, persistent_equal, process_memory, rng_fingerprint, summarize_seconds,
)

ROUTES = (
    "snapshot", "manual-ctrl-s", "manual-menu", "manual-pause", "autosave",
    "load-path", "load-menu", "load-ctrl-o", "main-continue", "catalog",
    "legacy-load", "legacy-continue",
)
DEFAULT_ROUTES = "manual-menu,autosave,load-path"
SEED = "yellow-rich-io-v1"  # Exact seed of ui_yellow_io_check.py / Stage8.


def write_report(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def source_fingerprints():
    names = [str(path.relative_to(SOURCE)).replace("\\", "/") for path in sorted((SOURCE / "strategy").glob("*.py"))]
    names.append("tools/yellow_fixtures.py")
    result = {name: hashlib.sha256((SOURCE / name).read_bytes()).hexdigest() for name in names}
    for path in (Path(__file__), PROJECT / "tools/optimization_common.py"):
        result["harness:" + path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def source_identity():
    marker = SOURCE / ".baseline_revision"
    return {"directory": str(SOURCE), "baseline_revision": marker.read_text(encoding="utf-8").strip()
            if marker.exists() else None}


class Trace:
    """Low-frequency phase timing, with no recursive pack/unpack monkeypatch."""

    def __init__(self):
        self.started = None
        self.events = []
        self.local = threading.local()
        # A collection can start while recording a newly allocated event.
        self.lock = threading.RLock()
        self.gc_started = {}

    def begin(self):
        self.events.clear()
        self.started = time.perf_counter()
        gc.callbacks.append(self.gc_callback)

    def end(self):
        if self.gc_callback in gc.callbacks:
            gc.callbacks.remove(self.gc_callback)
        self.started = None

    def record(self, name, started):
        origin = self.started
        if origin is not None:
            with self.lock:
                self.events.append({"stage": name, "start_seconds": started - origin,
                                    "seconds": time.perf_counter() - started,
                                    "thread_id": threading.get_native_id()})

    def wrap(self, name, function):
        def call(*args, **options):
            started = time.perf_counter()
            previous = getattr(self.local, "stage", None)
            self.local.stage = name
            try:
                return function(*args, **options)
            finally:
                self.local.stage = previous
                self.record(name, started)
        return call

    def gc_callback(self, phase, info):
        key = threading.get_native_id(), info["generation"]
        if phase == "start":
            self.gc_started[key] = time.perf_counter()
        elif key in self.gc_started:
            self.record(f"gc_generation_{key[1]}", self.gc_started.pop(key))

    def summary(self):
        stages = {}
        for item in self.events:
            stages.setdefault(item["stage"], []).append(item["seconds"])
        result = {name: summarize_seconds(values) for name, values in stages.items()}
        for name, values in stages.items():
            result[name]["total_seconds"] = sum(values)
        # Document/pack time is a derived exclusive remainder, not a recursive
        # function profiler. The full validation roundtrip remains untouched.
        serial = sum(item["seconds"] for item in self.events if item["stage"] == "serialize_total")
        preflight = sum(item["seconds"] for item in self.events if item["stage"] == "preflight_validate")
        encode = sum(item["seconds"] for item in self.events if item["stage"] == "json_encode")
        if serial:
            result["document_pack_and_other_exclusive_seconds"] = max(0, serial - preflight - encode)
        return result


class TracedFile:
    def __init__(self, handle, trace):
        self.handle, self.trace = handle, trace

    def __getattr__(self, name):
        return getattr(self.handle, name)

    def __enter__(self):
        self.handle.__enter__()
        return self

    def __exit__(self, *values):
        return self.handle.__exit__(*values)

    def read(self, *args):
        return self.trace.wrap("file_read", self.handle.read)(*args)

    def write(self, *args):
        return self.trace.wrap("file_write", self.handle.write)(*args)

    def flush(self):
        return self.trace.wrap("file_flush", self.handle.flush)()


def install_instrumentation(stack, trace, app, directory):
    from strategy import persistence as saves
    from strategy.ui import StrategyGame
    from strategy.rendering import MapRenderer

    serial = saves._serialize_game
    decode = saves._decode_document
    real_open = Path.open
    real_temporary = saves.tempfile.NamedTemporaryFile
    directory = Path(directory).resolve()

    def decoding(document, **options):
        name = "preflight_validate" if getattr(trace.local, "serializing", False) else "load_validate"
        return trace.wrap(name, decode)(document, **options)

    def serializing(*args, **options):
        trace.local.serializing = True
        try:
            return trace.wrap("serialize_total", serial)(*args, **options)
        finally:
            trace.local.serializing = False

    def opening(path, *args, **options):
        handle = real_open(path, *args, **options)
        # The prepared reference lives in the coordinator's separate TEMP
        # directory; trace its reads as well as worker-local slot reads.
        return TracedFile(handle, trace)

    def temporary(*args, **options):
        handle = real_temporary(*args, **options)
        return TracedFile(handle, trace) if Path(handle.name).resolve().is_relative_to(directory) else handle

    stack.enter_context(patch.object(saves, "_serialize_game", serializing))
    stack.enter_context(patch.object(saves, "_decode_document", decoding))
    stack.enter_context(patch.object(Path, "open", opening))
    stack.enter_context(patch.object(saves.tempfile, "NamedTemporaryFile", temporary))
    for module, name, label in (
        (saves, "snapshot_for_save", "snapshot_capture"),
        (saves, "snapshot_presentation", "presentation_capture"),
        (saves, "_encode_json", "json_encode"),
        (saves.json, "loads", "json_parse"),
        (saves, "_atomic_write", "atomic_write_total"),
        (saves, "load_game", "load_total"),
        (saves.os, "fsync", "file_fsync"),
        (saves.os, "replace", "file_replace"),
        (app, "install_candidate", "candidate_install"),
        (app, "_background", "gui_load_submit"),
        (MapRenderer, "render_map", "map_draw"),
        (StrategyGame, "_presentation", "presentation_live_read"),
        (StrategyGame, "_write_manual_save", "gui_manual_save_callback"),
        (StrategyGame, "_save_autosave", "gui_autosave_submit"),
        (StrategyGame, "_poll_autosave", "gui_save_poll"),
        (StrategyGame, "_install_loaded", "existing_session_install"),
        (StrategyGame, "_render_frame", "frame_draw"),
    ):
        stack.enter_context(patch.object(module, name, trace.wrap(label, getattr(module, name))))
    prepare = StrategyGame.prepare_loaded_candidate
    stack.enter_context(patch.object(StrategyGame, "prepare_loaded_candidate",
                                    staticmethod(trace.wrap("candidate_remaining_phases", prepare))))
    # Optional optimized services do not exist in the immutable BEFORE tree.
    # Keep baseline instrumentation unchanged and time real asynchronous
    # completion in the selected current source, not a cheap submit callback.
    try:
        from strategy.io_ui_adapter import SessionIOAdapter
        from strategy import io_coordinator
    except ImportError:
        pass
    else:
        for name, label in (("io_capture_begin", "gui_capture_begin"),
                            ("io_capture_end", "gui_capture_end")):
            stack.enter_context(patch.object(SessionIOAdapter, name,
                trace.wrap(label, getattr(SessionIOAdapter, name))))
        stack.enter_context(patch.object(io_coordinator, "finalize_snapshot",
            trace.wrap("snapshot_runtime_finalize", io_coordinator.finalize_snapshot)))
        capture = io_coordinator.iter_capture_for_save
        def capture_steps(*args, **options):
            iterator = capture(*args, **options)
            try:
                while True:
                    started = time.perf_counter()
                    try:
                        progress = next(iterator)
                    except StopIteration as finished:
                        trace.record("snapshot_capture_execution", started)
                        return finished.value
                    trace.record("snapshot_capture_execution", started)
                    yield progress
            finally:
                iterator.close()
        stack.enter_context(patch.object(io_coordinator, "iter_capture_for_save", capture_steps))


def saves_idle(app):
    game = app.session
    owner = app if game is None or game.application is not None else game.root
    service = getattr(owner, "_io_coordinator", None)
    if service is not None:
        return not service.jobs
    return game is None or not game.saving_active


def loads_idle(app):
    service = getattr(app, "_load_service", None)
    if service is not None:
        return service.active is None and service.pending is None
    return app._poll is None


def capture_block_seconds(events, elapsed):
    begin, total = None, 0.
    for event in events:
        if event["stage"] == "gui_capture_begin":
            begin = event["start_seconds"]
        elif event["stage"] == "gui_capture_end" and begin is not None:
            total += max(0., min(elapsed, event["start_seconds"]) - max(0., begin))
            begin = None
    if begin is not None:
        total += max(0., elapsed - begin)
    return total


class Heartbeat:
    def __init__(self, root, app, memory):
        self.root, self.app, self.memory = root, app, memory
        self.after = None
        self.times, self.memories = [], []
        self.camera_events, self.block_attempts = [], []
        self.next_memory = 0

    def beat(self):
        from strategy.rules import Action
        now = time.perf_counter()
        self.times.append(now)
        if self.memory == "rss" and now >= self.next_memory:
            self.memories.append({"seconds": now - self.times[0], **process_memory()})
            self.next_memory = now + .1
        game = self.app.session
        if game is not None and not game.paused and not game.handoff_active and len(self.times) % 4 == 0:
            previous = game.camera.x, game.camera.y, game.camera.zoom
            direction = 1 if len(self.times) % 8 else -1
            game.camera.pan(direction * 12, direction * 8)
            game.camera.zoom_at(200, 150, 1.02 if direction > 0 else 1 / 1.02)
            game.request_render("view")
            if previous != (game.camera.x, game.camera.y, game.camera.zoom):
                self.camera_events.append(now)
        if game is not None and (game.saving_active or game.paused) and len(self.block_attempts) < 3:
            result = game._apply_action(Action("recruit", game.actor, target=game.state.factions[game.actor].start))
            self.block_attempts.append({"at": now, "ok": result.ok, "code": result.code})
        self.after = self.root.after(5, self.beat)

    def start(self):
        self.times = [time.perf_counter()]
        self.after = self.root.after(5, self.beat)

    def stop(self, operation_started, operation_elapsed):
        if self.after is not None:
            self.root.after_cancel(self.after)
            self.after = None
        self.times.append(time.perf_counter())  # Includes install/final draw tail.
        pairs = list(zip(self.times, self.times[1:]))
        gaps = [b - a for a, b in pairs]
        operation_gaps = [b - a for a, b in pairs
                          if b >= operation_started and a <= operation_started + operation_elapsed]
        operation_end = operation_started + operation_elapsed
        return {"gaps_seconds": summarize_seconds(gaps), "sample_count": len(gaps),
                "operation_gaps_seconds": summarize_seconds(operation_gaps),
                "sample_gaps_seconds": gaps, "operation_sample_gaps_seconds": operation_gaps,
                "window": "250ms prelude + operation + tail until >=200 samples (3s tail cap); operation gaps also reported separately",
                "camera_changes": sum(operation_started <= at <= operation_end for at in self.camera_events),
                "sampling_window_camera_changes": len(self.camera_events),
                "blocked_attempts": [{"after_operation_start_seconds": item["at"] - operation_started,
                                      "ok": item["ok"], "code": item["code"]}
                                     for item in self.block_attempts if operation_started <= item["at"] <= operation_end],
                "rss_samples": self.memories}


def widgets(widget):
    yield widget
    for child in widget.winfo_children():
        yield from widgets(child)


def button(widget, title):
    return next(child for child in widgets(widget)
                if child.winfo_class() in {"TButton", "Button"} and child.cget("text") == title)


def shortcut(root, code, keysym):
    root.focus_force()
    options = {"state": 4}
    options["keycode" if root.tk.call("tk", "windowingsystem") == "win32" else "keysym"] = (
        code if root.tk.call("tk", "windowingsystem") == "win32" else keysym)
    root.event_generate("<KeyPress>", **options)
    root.event_generate("<KeyRelease>", **options)


def wait(root, condition, deadline):
    while not condition() and time.perf_counter() < deadline:
        root.update()
        time.sleep(.002)
    root.update()
    return condition()


def setup_state(size, sides):
    # Select the immutable fixture authoring source explicitly, independently
    # of whether the current tools directory is a package or a namespace.
    spec = importlib.util.spec_from_file_location("optimization_selected_fixture", SOURCE / "tools/yellow_fixtures.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    state, metadata = module.build_rich_yellow(size=size, faction_count=sides, seed=SEED, full_memory=True)
    state.settings = state.board.settings = replace(state.settings, display_speed="fast", sound_enabled=False)
    if state.current_faction.controller != "human":
        raise RuntimeError("I/O fixture must start with a human, without a running AI")
    return state, metadata


def fill_ring(reference, directory):
    """Fixture authoring only: same validated world, distinct slot sequences."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    text = Path(reference).read_bytes()
    if not text.startswith(b"{"):
        raise RuntimeError("Prepared fixture is not a JSON object")
    for index in range(3):
        (directory / f"autosave-{index}.json").write_bytes(
            b'{"autosave_sequence":' + str(index + 1).encode("ascii") + b"," + text[1:])


def detached_consistency_proof(state, directory):
    """Functional proof on a private clone, outside every performance sample.

    Current GUI autosave still freezes its live state. This probe demonstrates
    what the existing detached helper guarantees; it does not pretend that the
    GUI already resumes gameplay after capture.
    """
    from concurrent.futures import ThreadPoolExecutor
    from strategy import persistence as saves
    from strategy.rules import Action, Rules

    private = saves.snapshot_for_save(state)
    capture_api = "synchronous snapshot oracle"
    try:
        from strategy.io_snapshot import iter_capture_for_save, finalize_snapshot
    except ImportError:
        captured = saves.snapshot_for_save(private)
    else:
        capture_api = "cooperative GUI capture, finalized only after detachment"
        iterator = iter_capture_for_save(private)
        while True:
            try:
                next(iterator)
            except StopIteration as done:
                captured = finalize_snapshot(done.value)
                break
    expected = fingerprint(captured)
    source_equal_at_capture = fingerprint(private) == expected == fingerprint(state)
    started, release = threading.Event(), threading.Event()
    path = Path(directory) / "detached-proof.json"

    def write_detached():
        started.set()
        if not release.wait(120):
            raise TimeoutError("Detached proof worker was not released")
        return saves.save_game(path, captured)

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="io-private-proof") as pool:
        future = pool.submit(write_detached)
        try:
            if not started.wait(5):
                raise TimeoutError("Detached proof worker did not start")
            actor = private.current_actor
            applied = Rules(private.settings).apply(private, Action(
                "recruit", actor, target=private.factions[actor].start,
                options={"unit_type": "infantry"}))
            # Private QA-only trait changes exercise every physical cohort
            # field independently of the legitimate recruitment above. They
            # do not modify balance or claim to be rewards earned in gameplay.
            from strategy.armies import army_at, identity_refs, replace_traits
            changed_traits = set()
            for cell in sorted(private.board.territories[actor]):
                original_groups = army_at(private.board, cell)
                groups = [dict(group) for group in original_groups]
                changed = False
                for group in groups:
                    if group["type"] in {"archer", "artillery"} and "shot_used" not in changed_traits:
                        group["shot_used"] = not group["shot_used"]
                        changed_traits.add("shot_used")
                        changed = True
                    if group["type"] == "cavalry" and "charge_used" not in changed_traits:
                        group["charge_used"] = not group["charge_used"]
                        changed_traits.add("charge_used")
                        changed = True
                    if "xp" not in changed_traits:
                        group["xp"] = (group["xp"] + 1) % (private.settings.veteran_xp + 1)
                        changed_traits.add("xp")
                        changed = True
                if changed:
                    replace_traits(private.board, cell, identity_refs(original_groups), groups)
                if len(changed_traits) == 3:
                    break
            private.rng_ai.random()  # Private QA source only, never the app/model.
            source_changed = fingerprint(private) != expected
            snapshot_unchanged = fingerprint(captured) == expected
        finally:
            release.set()
        future.result()
    loaded = saves.load_game(path)
    result = {"scope": "private clone only; excluded from timings and heartbeat",
              "capture_api": capture_api, "changed_cohort_traits": sorted(changed_traits),
              "source_equal_at_capture": source_equal_at_capture,
              "private_gameplay_action_ok": applied.ok, "private_source_changed": source_changed,
              "detached_snapshot_unchanged": snapshot_unchanged,
              "written_snapshot_exact": fingerprint(loaded.state) == expected,
              "original_source_unchanged": fingerprint(state) == expected,
              "bytes": path.stat().st_size}
    result["passed"] = all(result[key] for key in (
        "source_equal_at_capture", "private_gameplay_action_ok", "private_source_changed",
        "detached_snapshot_unchanged", "written_snapshot_exact", "original_source_unchanged"))
    return result


def worker(args):
    import tkinter as tk
    from strategy.main_menu import GameApplication
    from strategy.persistence import LoadedGame
    from strategy import persistence as saves
    import strategy.ui as ui_module

    started_utc = datetime.now(timezone.utc).isoformat()
    setup_started = time.perf_counter()
    state, metadata = setup_state(args.size, args.sides)
    fixture_setup_seconds = time.perf_counter() - setup_started
    source_memory_before_proof = process_memory()
    proof_started = time.perf_counter()
    source_hash, source_rng = fingerprint(state), rng_fingerprint(state)
    initial_proof_seconds = time.perf_counter() - proof_started
    source_memory_after_proof = process_memory()
    oracle_started = time.perf_counter()
    expected_oracle = saves.snapshot_for_save(state)
    oracle_capture_seconds = time.perf_counter() - oracle_started
    oracle_memory = process_memory()
    if not persistent_equal(state, expected_oracle):
        raise RuntimeError("Private expected snapshot differs from the initial complete model")
    route = args.routes
    root, app, game = None, None, None
    trace = Trace()
    errors, results = [], []
    last_environment = None
    cleanup_seconds = []
    heartbeat = None
    with tempfile.TemporaryDirectory(prefix="tk-strategy-io-worker-") as temporary:
        directory = Path(temporary)
        save_dir = directory / "saves"
        if route != "autosave" or args.autosave_ring == "populated":
            fill_ring(args.fixture, save_dir)
        trial_count = args.repeats + (1 if args.temperatures == "warm" else 0)
        try:
            for index in range(trial_count):
                prepare_trial_started = time.perf_counter()
                if app is None:
                    root = tk.Tk()
                    root.attributes("-alpha", 0)
                    root.report_callback_exception = lambda kind, value, _tb: errors.append(
                        {"type": kind.__name__, "message": str(value)})
                    app = GameApplication(root, save_dir=save_dir, records_path=directory / "records.json", maximize=False)
                    root.geometry("1100x760+40+40")
                    root.update()
                    if route != "main-continue":
                        if not app.install_candidate(LoadedGame(state, {"viewer_id": state.current_actor}), source="new"):
                            raise RuntimeError("Initial fixture install failed")
                        game = app.session
                        game.autosave_enabled = False
                        game.camera.zoom = .10
                        game.camera.center_on(args.size / 2, args.size / 2)
                        game.request_render("view", "world", "hud")
                        root.update()
                if game is not None:
                    app.resume()
                    root.update()
                    if route == "manual-pause":
                        app.show_pause()
                    game.autosave_enabled = route == "autosave"
                root.focus_force()
                root.update()
                path = directory / f"manual-{index}.json"
                before = app.session.state if app.session is not None else state
                # The source oracle is computed once per fresh worker. Every
                # iteration still checks the entire post-operation model and
                # every selected saved/loaded file. Rehashing the unchanged
                # source before each repeat adds no stronger invariant.
                model_before, rng_before = source_hash, rng_fingerprint(before)
                before_geometry = ((app.session.camera.width, app.session.camera.height, app.session.board.size)
                                   if app.session is not None else None)
                ring_before = {path: (path.stat().st_mtime_ns, path.stat().st_size)
                               for path in save_dir.glob("autosave-*.json")}
                gc_before = gc.isenabled()
                memory_before = process_memory()
                if args.memory == "tracemalloc":
                    if not tracemalloc.is_tracing():
                        tracemalloc.start()
                    tracemalloc.reset_peak()
                    allocation_before = tracemalloc.get_traced_memory()[0]
                warmup = args.temperatures == "warm" and index == 0
                heartbeat = Heartbeat(root, app, args.memory)
                heartbeat.start()
                prelude_deadline = time.perf_counter() + .25
                while time.perf_counter() < prelude_deadline:
                    root.update()
                    time.sleep(.002)
                trace.begin()
                started = time.perf_counter()
                operation_utc = datetime.now(timezone.utc).isoformat()
                prepare_trial_seconds = started - prepare_trial_started
                deadline = started + args.timeout
                outcome, snapshot = None, None
                with ExitStack() as stack:
                    install_instrumentation(stack, trace, app, directory)
                    stack.enter_context(patch.object(ui_module, "play_sound"))
                    stack.enter_context(patch.object(ui_module.filedialog, "asksaveasfilename", return_value=str(path)))
                    stack.enter_context(patch.object(ui_module.filedialog, "askopenfilename", return_value=str(args.fixture)))
                    if route == "snapshot":
                        snapshot = saves.snapshot_for_save(before)
                        outcome = True
                    elif route == "manual-menu":
                        game.file_menu.invoke(0)
                        outcome = wait(root, lambda: saves_idle(app), deadline) and path.exists()
                    elif route == "manual-ctrl-s":
                        shortcut(root, 83, "s")
                        outcome = wait(root, lambda: saves_idle(app), deadline) and path.exists()
                    elif route == "manual-pause":
                        app.buttons["save"].invoke()
                        outcome = wait(root, lambda: saves_idle(app), deadline) and path.exists()
                    elif route == "autosave":
                        outcome = game._save_autosave()
                        wait(root, lambda: saves_idle(app), deadline)
                        changed = [candidate for candidate in save_dir.glob("autosave-*.json")
                                   if ring_before.get(candidate) != (candidate.stat().st_mtime_ns, candidate.stat().st_size)]
                        if changed:
                            path = max(changed, key=lambda p: p.stat().st_mtime_ns)
                        outcome = bool(outcome and changed and saves_idle(app))
                    elif route == "load-path":
                        app.load_path(args.fixture)
                        outcome = wait(root, lambda: loads_idle(app), deadline)
                    elif route in {"load-menu", "load-ctrl-o", "catalog"}:
                        if route == "load-ctrl-o":
                            shortcut(root, 79, "o")
                        else:
                            game.file_menu.invoke(1)
                        if route == "catalog":
                            outcome = wait(root, lambda: loads_idle(app), deadline)
                        else:
                            # The real native picker callback is invoked; only its
                            # returned filename is injected. A cancelled catalog
                            # job is deliberately NOT drained or bypassed.
                            button(app._dialog, "Открыть файл…").invoke()
                            outcome = wait(root, lambda: loads_idle(app), deadline)
                    elif route == "main-continue":
                        app.buttons["continue"].invoke()
                        outcome = wait(root, lambda: loads_idle(app), deadline)
                    elif route == "legacy-load":
                        outcome = game.load_game(args.fixture)
                        outcome = wait(root, lambda: loads_idle(app), deadline) and outcome
                    elif route == "legacy-continue":
                        outcome = game.continue_game()
                        outcome = wait(root, lambda: loads_idle(app), deadline) and outcome
                    else:
                        raise ValueError(f"Unknown route: {route}")
                    root.update()
                    paused_load = bool(app.session is not None and app.session.paused)
                    loaded_camera_equal = None
                    if route in {"load-path", "load-menu", "load-ctrl-o", "main-continue", "legacy-load", "legacy-continue"} and app.session is not None:
                        from strategy.camera import Camera
                        actual_camera = app.session.camera
                        expected_camera = Camera(args.size, actual_camera.width, actual_camera.height)
                        expected_camera.x, expected_camera.y, expected_camera.zoom = 1., 1., .10
                        expected_camera.clamp()
                        loaded_camera_equal = all(abs(getattr(actual_camera, key) - getattr(expected_camera, key)) < 1e-8
                                                  for key in ("x", "y", "zoom"))
                    install_finished = time.perf_counter() - started
                    # Loaded scenes are intentionally paused. Reveal and first
                    # actual map draw are measured separately and remain within
                    # the heartbeat stream, rather than stopping at state swap.
                    if route in {"load-path", "load-menu", "load-ctrl-o", "main-continue", "legacy-load", "legacy-continue"} and app.session is not None:
                        app.resume()
                        root.update()
                    elapsed = time.perf_counter() - started
                trace.end()
                memory_after = process_memory()
                allocation = None
                if args.memory == "tracemalloc":
                    current, peak = tracemalloc.get_traced_memory()
                    allocation = {"before": allocation_before, "current": current, "peak": peak,
                                  "scope": "Python allocations since tracer start, separate instrumentation run"}
                tail_deadline = time.perf_counter() + 3.
                while len(heartbeat.times) < 201 and time.perf_counter() < tail_deadline:
                    root.update()
                    time.sleep(.002)
                beat = heartbeat.stop(started, elapsed)
                print(json.dumps({"measurement_complete": True, "route": route, "index": index,
                                  "warmup": warmup, "elapsed_seconds": elapsed,
                                  "maximum_heartbeat_seconds": beat["gaps_seconds"]["max"],
                                  "proofs_complete": False}), flush=True)
                current = app.session.state if app.session is not None else before
                after_equal, after_rng = persistent_equal(current, expected_oracle), rng_fingerprint(current)
                snapshot_equal = persistent_equal(snapshot, expected_oracle) if snapshot is not None else None
                # The fingerprints were deliberately outside the deadline.
                timed_out = elapsed >= args.timeout
                saved_file_equal = None
                saved_validation_error = None
                if route.startswith("manual-") or route == "autosave":
                    # Full reader validation is outside the operation timer;
                    # retain it rather than trusting a successful return alone.
                    try:
                        persisted = saves.load_game(path)
                        saved_file_equal = persistent_equal(persisted.state, expected_oracle)
                        del persisted
                    except (saves.SaveError, OSError) as error:
                        saved_file_equal = False
                        saved_validation_error = {"type": type(error).__name__, "message": str(error)}
                loaded_new_candidate = (current is not before if route in {
                    "load-path", "load-menu", "load-ctrl-o", "main-continue", "legacy-load", "legacy-continue"} else None)
                queue_size = getattr(getattr(app, "_worker", None), "_work_queue", None)
                result = {
                    "route": route, "index": index, "warmup": warmup,
                    "started_utc": operation_utc,
                    "prepare_trial_seconds": prepare_trial_seconds,
                    "temperature": args.temperatures, "elapsed_seconds": elapsed,
                    "load_through_paused_install_seconds": install_finished if "load" in route or route == "main-continue" else None,
                    "paused_immediately_after_load": paused_load,
                    "resume_and_first_draw_seconds": elapsed - install_finished if "load" in route or route == "main-continue" else None,
                    "outcome": bool(outcome), "timed_out": timed_out,
                    "heartbeat": beat, "stages": trace.summary(), "timeline": list(trace.events),
                    "model_unchanged_or_exact_load": after_equal,
                    "fixture_model_exact": after_equal,
                    "rng_unchanged": after_rng == rng_before == source_rng,
                    "snapshot_equal": snapshot_equal,
                    "saved_file_exact": saved_file_equal,
                    "saved_validation_error": saved_validation_error,
                    "loaded_new_candidate": loaded_new_candidate,
                    "loaded_camera_exact": loaded_camera_equal,
                    "gameplay_blocked_seconds": (capture_block_seconds(trace.events, elapsed)
                        if getattr(app, "_io_coordinator", None) is not None and (route.startswith("manual-") or route == "autosave")
                        else elapsed if route.startswith("manual-") or route == "autosave" else install_finished),
                    "block_policy": ("cooperative detached snapshot" if getattr(app, "_io_coordinator", None) is not None
                                      and (route.startswith("manual-") or route == "autosave") else
                                     "live-state write freeze" if route == "autosave" else
                                     "synchronous Tk callback" if route.startswith("manual-") or route == "snapshot" else
                                     "current scene paused while closed candidate is checked"),
                    "geometry_unchanged": (before_geometry == (app.session.camera.width, app.session.camera.height, app.session.board.size)
                                           if before_geometry is not None and app.session is not None else None),
                    "gc_enabled_before": gc_before, "gc_enabled_after": gc.isenabled(),
                    "memory_before_operation": memory_before, "memory_after_operation": memory_after,
                    "python_allocations": allocation,
                    "bytes": (path.stat().st_size if path.exists() else None)
                             if route.startswith("manual-") or route == "autosave" else Path(args.fixture).stat().st_size,
                    "lifecycle": {"menu_job_serial": app._job_serial,
                                  "menu_queued_jobs": queue_size.qsize() if queue_size is not None else 0,
                                  "save_active": bool(app.session is not None and app.session.saving_active),
                                  "callback_errors": list(errors)},
                }
                result["functional_pass"] = bool(outcome and not timed_out and not errors and
                    result["model_unchanged_or_exact_load"] and result["rng_unchanged"] and snapshot_equal is not False
                    and saved_file_equal is not False and loaded_camera_equal is not False
                    and loaded_new_candidate is not False
                    and result["geometry_unchanged"] is not False and result["gc_enabled_after"] == gc_before)
                result["responsive_at_0_5s"] = beat["gaps_seconds"]["max"] < .5
                results.append(result)
                if app._dialog is not None:
                    app._close_dialog()
                if route == "main-continue":
                    last_environment = environment(root)
                    cleanup_started = time.perf_counter()
                    app.close()
                    cleanup_seconds.append(time.perf_counter() - cleanup_started)
                    results[-1]["shutdown_callbacks"] = len(root.tk.call("after", "info"))
                    app, root, game = None, None, None
                else:
                    game = app.session
            env = environment(root) if root is not None else last_environment or environment()
        finally:
            trace.end()
            if heartbeat is not None and heartbeat.after is not None and root is not None:
                root.after_cancel(heartbeat.after)
                heartbeat.after = None
            if app is not None:
                cleanup_started = time.perf_counter()
                app.close()
                cleanup_seconds.append(time.perf_counter() - cleanup_started)
            shutdown = len(root.tk.call("after", "info")) if root is not None else max(
                (item.get("shutdown_callbacks", 0) for item in results), default=0)
            if tracemalloc.is_tracing():
                tracemalloc.stop()
    measured = [item for item in results if not item["warmup"]]
    final_proof_started = time.perf_counter()
    final_hash = fingerprint(current)
    final_proof_seconds = time.perf_counter() - final_proof_started
    report = {"schema": "optimization-io-baseline-v1", "route": route,
              "started_utc": started_utc,
              "environment": env, "fixture": metadata, "seed": SEED,
              "memory_mode": args.memory, "temperature": args.temperatures,
              "initial_autosave_ring": args.autosave_ring if route == "autosave" else "three populated reference slots",
              "cold_definition": "fresh Python/application; OS cache is not flushed; GUI draw is warmed before timing",
              "source_fingerprints": source_fingerprints(), "results": results,
              "source": source_identity(),
              "elapsed_seconds": summarize_seconds(item["elapsed_seconds"] for item in measured),
              "heartbeat_max_seconds": summarize_seconds(item["heartbeat"]["gaps_seconds"]["max"] for item in measured),
              "source_memory_before_proof": source_memory_before_proof,
              "source_memory_after_proof": source_memory_after_proof,
              "fixture_setup_seconds": fixture_setup_seconds, "initial_fingerprint_seconds": initial_proof_seconds,
              "final_fingerprint_seconds": final_proof_seconds,
              "initial_persistent_fingerprint": source_hash, "final_persistent_fingerprint": final_hash,
              "initial_final_fingerprint_exact": final_hash == source_hash,
              "private_expected_oracle_capture_seconds": oracle_capture_seconds,
              "memory_after_private_expected_oracle": oracle_memory,
              "close_and_worker_drain_seconds": cleanup_seconds,
              "proof_scope": "ALL persisted fields: strict typed structural comparison per iteration/file, canonical fingerprint initially/finally; all proofs outside measurement",
              "file_chooser": "real callbacks; deterministic TEMP filename injected; physical/native chooser interaction excluded",
              "rss_scope": "sampled process RSS/PrivateBytes; OS peak counters are lifetime-to-date and include setup/proofs",
              "functional_pass": all(item["functional_pass"] for item in measured) and shutdown == 0 and final_hash == source_hash,
              "responsive_at_0_5s": all(item["responsive_at_0_5s"] for item in measured),
              "shutdown_callbacks": shutdown, "temporary_files_only": True}
    write_report(args.output, report)
    print(json.dumps({key: report[key] for key in ("route", "temperature", "functional_pass", "responsive_at_0_5s", "elapsed_seconds", "heartbeat_max_seconds", "shutdown_callbacks")}))
    return 0 if report["functional_pass"] and report["responsive_at_0_5s"] else 1


def coordinator(args):
    from strategy import persistence as saves
    state, metadata = setup_state(args.size, args.sides)
    routes = ROUTES if args.routes == "all" else tuple(args.routes.split(","))
    if not routes or any(route not in ROUTES for route in routes):
        raise ValueError("Invalid --routes; choose " + ",".join(ROUTES))
    temperatures = tuple(args.temperatures.split(","))
    if any(value not in {"cold", "warm"} for value in temperatures):
        raise ValueError("--temperatures must be cold, warm, or cold,warm")
    report = {"schema": "optimization-io-coordinator-v1", "fixture": metadata,
              "started_utc": datetime.now(timezone.utc).isoformat(),
              "environment": environment(), "memory_mode": args.memory,
              "scope": "CURRENT authored QA, not campaign/balance/FPS; no production changes",
              "source_fingerprints": source_fingerprints(), "runs": []}
    report["source"] = source_identity()
    with tempfile.TemporaryDirectory(prefix="tk-strategy-io-prepared-") as directory:
        directory = Path(directory)
        fixture = directory / "reference.json"
        prepare_started = time.perf_counter()
        saves.save_game(fixture, state, {"viewer_id": state.current_actor, "session_mode": "paused",
                                        "camera": {"x": 1., "y": 1., "zoom": .10}})
        report["reference_bytes"] = fixture.stat().st_size
        report["reference_save_setup_seconds"] = time.perf_counter() - prepare_started
        if args.detach_proof:
            report["detached_consistency_proof"] = detached_consistency_proof(state, directory)
        # Preparation is finished before any child starts. Cold children never
        # call save/loads merely to prepare their reference input.
        del state
        for route in routes:
            for temperature in temperatures:
                count = args.repeats if temperature == "cold" else 1
                for index in range(count):
                    output = directory / f"{route}-{temperature}-{index}.json"
                    command = [sys.executable, str(Path(__file__).resolve()), "--_worker",
                               "--routes", route, "--temperatures", temperature,
                               "--repeats", str(1 if temperature == "cold" else args.repeats),
                               "--size", str(args.size), "--sides", str(args.sides),
                               "--source", str(SOURCE),
                               "--memory", args.memory, "--timeout", str(args.timeout),
                               "--autosave-ring", args.autosave_ring,
                               "--fixture", str(fixture), "--output", str(output)]
                    process = subprocess.Popen(command, cwd=PROJECT, stdout=subprocess.PIPE,
                                               stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                               env={**os.environ, "PYTHONIOENCODING": "utf-8", "OPTIMIZATION_IO_CHILD": "1"})
                    log_tail = []
                    for line in process.stdout:
                        print(line.rstrip(), flush=True)
                        log_tail.append(line)
                        log_tail = log_tail[-100:]
                    exit_code = process.wait()
                    item = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {
                        "route": route, "temperature": temperature, "functional_pass": False,
                        "worker_error": "".join(log_tail)[-6000:]}
                    item["worker_exit_code"] = exit_code
                    report["runs"].append(item)
                    write_report(args.output, report)  # Partial failures are preserved.
                    print(json.dumps({"route": route, "temperature": temperature, "index": index,
                                      "exit_code": exit_code, "functional_pass": item["functional_pass"]}), flush=True)
    grouped = {}
    for run in report["runs"]:
        values = grouped.setdefault((run["route"], run["temperature"]), [])
        values.extend(item for item in run.get("results", []) if not item["warmup"])
    report["summary"] = [
        {"route": route, "temperature": temperature,
         "elapsed_seconds": summarize_seconds(item["elapsed_seconds"] for item in values),
         "heartbeat_window_seconds": summarize_seconds(gap for item in values for gap in item["heartbeat"]["sample_gaps_seconds"]),
         "heartbeat_operation_seconds": summarize_seconds(gap for item in values for gap in item["heartbeat"]["operation_sample_gaps_seconds"]),
         "functional_pass": all(item["functional_pass"] for item in values),
         "responsive_at_0_5s": all(item["responsive_at_0_5s"] for item in values)}
        for (route, temperature), values in grouped.items()]
    report["functional_pass"] = all(item["functional_pass"] for item in report["runs"])
    if args.detach_proof:
        report["functional_pass"] = report["functional_pass"] and report["detached_consistency_proof"]["passed"]
    report["responsive_at_0_5s"] = all(item.get("responsive_at_0_5s", False) for item in report["runs"])
    report["passed"] = report["functional_pass"] and report["responsive_at_0_5s"]
    report["temporary_files_only"] = True
    write_report(args.output, report)
    return 0 if report["passed"] else 1


def main(argv=None):
    global SOURCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", default=DEFAULT_ROUTES)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--temperatures", default="cold,warm")
    parser.add_argument("--memory", choices=("rss", "tracemalloc", "none"), default="rss")
    parser.add_argument("--autosave-ring", choices=("empty", "populated"), default="empty",
                        help="Empty matches the original rich-I/O case; populated separately measures cold slot-validation overhead")
    parser.add_argument("--size", type=int, default=150)
    parser.add_argument("--source", type=Path, default=PROJECT,
                        help="Selected strategy source tree (immutable BEFORE export or current AFTER)")
    parser.add_argument("--sides", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=120.)
    parser.add_argument("--detach-proof", action="store_true", help="Additional slow, private-clone consistency proof, outside timing")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--fixture", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.repeats < 1 or args.timeout <= 0 or args.size not in (64, 100, 150) or not 2 <= args.sides <= 8:
        parser.error("Require repeats>=1, timeout>0, size64/100/150 and sides2..8")
    if args._worker and (os.environ.get("OPTIMIZATION_IO_CHILD") != "1" or args.fixture is None
                         or not args.fixture.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())):
        parser.error("Internal workers accept only coordinator-owned temporary fixtures")
    SOURCE = args.source.resolve()
    if not (SOURCE / "strategy/persistence.py").is_file():
        parser.error("--source must contain the selected strategy package")
    sys.path.insert(0, str(SOURCE))
    return worker(args) if args._worker else coordinator(args)


if __name__ == "__main__":
    raise SystemExit(main())
