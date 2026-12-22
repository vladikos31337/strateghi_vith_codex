"""Actual async-load lifecycle without strong references to replaced models.

Run only in Root's separate CPU window. Diagnostic GC is outside operation
timings and heartbeat; no user saves are read or written.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import asdict
import gc
import json
from pathlib import Path
import sys
import tempfile
import time
import weakref

from optimization_common import environment, persistent_equal, process_memory, rng_fingerprint


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--size", type=int, default=150)
    parser.add_argument("--sides", type=int, default=8)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--idle-seconds", type=float, default=3.)
    parser.add_argument("--new-between", action="store_true", help="Create a fresh real party between successive loads")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists() or args.cycles < 1:
        parser.error("Require new output and positive cycles")
    source = args.source.resolve()
    sys.path.insert(0, str(source))
    import tkinter as tk
    from strategy.main_menu import GameApplication
    from strategy import persistence as saves
    from tools.yellow_fixtures import build_rich_yellow
    import optimization_io as io
    io.SOURCE = source
    if not Path(saves.__file__).resolve().is_relative_to(source):
        raise RuntimeError("Wrong strategy source tree")
    rows, references, errors = [], [], []
    with tempfile.TemporaryDirectory(prefix="tk-strategy-load-lifecycle-") as temporary:
        directory = Path(temporary)
        state, metadata = build_rich_yellow(size=args.size, faction_count=args.sides,
            seed="yellow-rich-io-v1", full_memory=True)
        expected = saves.snapshot_for_save(state)
        expected_rng = rng_fingerprint(expected)
        path = saves.save_game(directory / "candidate.json", state,
            {"viewer_id": state.current_actor, "camera": {"x": 1., "y": 1., "zoom": .10}})
        root = tk.Tk()
        root.attributes("-alpha", 0)
        root.report_callback_exception = lambda kind, value, tb: errors.append(str(value))
        app = GameApplication(root, save_dir=directory / "slots", records_path=directory / "records.json", maximize=False)
        root.geometry("1100x760+40+40")
        if not app.install_candidate(saves.LoadedGame(state, {"viewer_id": state.current_actor}), source="new"):
            raise RuntimeError("Initial state install failed")
        app.session.autosave_enabled = False
        root.update()
        initial_settings = asdict(state.settings)
        del state  # No original/before/LoadedGame reference survives the setup.
        try:
            for cycle in range(args.cycles):
                new_party = None
                if args.new_between:
                    from strategy.configuration import BotConfig, NewGameConfig
                    references.append(weakref.ref(app.session.state))
                    generation_started = time.perf_counter()
                    candidate = NewGameConfig(map_size=args.size,
                        bots=tuple(BotConfig(name=f"ИИ {index + 1}") for index in range(args.sides - 1)),
                        seed=f"lifecycle-new-{cycle}", sound_enabled=False).prepare()
                    generation_seconds = time.perf_counter() - generation_started
                    install_started = time.perf_counter()
                    if not app.install_candidate(saves.LoadedGame(candidate, {}), source="new"):
                        raise RuntimeError("New-game lifecycle candidate install failed")
                    root.update()
                    new_party = {"generation_seconds": generation_seconds,
                                 "install_and_first_draw_seconds": time.perf_counter() - install_started}
                    app.session.autosave_enabled = False
                    del candidate
                previous_id = id(app.session.state)
                references.append(weakref.ref(app.session.state))
                trace = io.Trace()
                heartbeat = io.Heartbeat(root, app, "rss")
                heartbeat.start()
                memory_before = process_memory()
                trace.begin()
                started = time.perf_counter()
                with ExitStack() as stack:
                    io.install_instrumentation(stack, trace, app, directory)
                    app.load_path(path)
                    deadline = started + 120
                    loaded = io.wait(root, lambda: io.loads_idle(app), deadline)
                    if not loaded or id(app.session.state) == previous_id:
                        raise RuntimeError("Load did not replace candidate")
                    install_finished = time.perf_counter() - started
                    app.resume()
                    root.update()
                    elapsed = time.perf_counter() - started
                trace.end()
                # Natural idle is measured separately; it is not force-GC.
                idle_end = time.perf_counter() + args.idle_seconds
                while time.perf_counter() < idle_end:
                    root.update()
                    time.sleep(.002)
                beat = heartbeat.stop(started, elapsed)
                row = {"cycle": cycle + 1, "load_and_first_draw_seconds": elapsed,
                    "new_party_separate_from_load": new_party,
                    "load_through_install_seconds": install_finished,
                    "heartbeat": beat, "stages": trace.summary(), "timeline": trace.events,
                    "memory_before": memory_before, "memory_after_natural_idle": process_memory(),
                    "old_states_alive_naturally": sum(ref() is not None for ref in references),
                    "all_fields_exact": persistent_equal(app.session.state, expected),
                    "rng_exact": rng_fingerprint(app.session.state) == expected_rng,
                    "tk_images": len(root.tk.call("image", "names")),
                    "callbacks": len(root.tk.call("after", "info"))}
                rows.append(row)
            # Diagnostic collection distinguishes cycles from retained roots.
            # It is explicitly not part of user-path latency or heartbeat.
            gc_started = time.perf_counter()
            collected = gc.collect()
            collection_seconds = time.perf_counter() - gc_started
            old_after_gc = sum(ref() is not None for ref in references)
            report = {"scope": "real async UI loads; old state retained only by weakref/id; detached expected oracle included in RSS",
                "environment": environment(root), "source": io.source_fingerprints(),
                "fixture": metadata, "settings": initial_settings, "rows": rows,
                "diagnostic_gc_outside_timings": {"seconds": collection_seconds, "collected": collected,
                    "old_states_alive_after_gc": old_after_gc}, "errors": errors,
                "functional_pass": all(row["all_fields_exact"] and row["rng_exact"] for row in rows) and not errors and old_after_gc == 0,
                "responsive_at_0_5s": all(row["heartbeat"]["gaps_seconds"]["max"] < .5 for row in rows)}
        finally:
            app.close()
        report["shutdown_callbacks"] = len(root.tk.call("after", "info"))
        report["temporary_files_only"] = True
        io.write_report(args.output, report)
    return 0 if report["functional_pass"] and report["responsive_at_0_5s"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
