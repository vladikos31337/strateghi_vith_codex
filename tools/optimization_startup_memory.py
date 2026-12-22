"""Bare main-menu memory in one fresh process; no world fixture or user saves."""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

from optimization_common import environment, process_memory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Preserve previous measurements; choose a new output")
    source = args.source.resolve()
    sys.path.insert(0, str(source))
    import tkinter as tk
    from strategy.main_menu import GameApplication
    from strategy.model import BoardModel, GameState
    if not Path(sys.modules[GameApplication.__module__].__file__).resolve().is_relative_to(source):
        raise RuntimeError("Wrong source tree")
    with tempfile.TemporaryDirectory(prefix="tk-strategy-bare-menu-") as temporary:
        root = tk.Tk()
        root.attributes("-alpha", 0)
        errors = []
        root.report_callback_exception = lambda kind, value, tb: errors.append(str(value))
        started = time.perf_counter()
        app = GameApplication(root, save_dir=Path(temporary) / "slots", maximize=False,
                              records_path=Path(temporary) / "records.json")
        root.geometry("1100x760+40+40")
        root.update()
        initialization_seconds = time.perf_counter() - started
        for _ in range(10):
            root.update()
            time.sleep(.02)
        memory = process_memory()
        objects = gc.get_objects()  # Read-only audit, after the memory sample.
        model_count = sum(isinstance(value, GameState) for value in objects)
        board_count = sum(isinstance(value, BoardModel) for value in objects)
        del objects
        report = {"scope": "fresh process, bare main menu, empty temporary saves, no fixture; no tracemalloc",
            "source": str(source), "source_files": {str(path.relative_to(source)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted((source / "strategy").glob("*.py"))},
            "environment": environment(root), "initialization_seconds": initialization_seconds,
            "memory": memory, "session_none": app.session is None,
            "game_states": model_count, "boards": board_count,
            "callbacks": len(root.tk.call("after", "info")),
            "images": len(root.tk.call("image", "names")),
            "strategy_threads": [thread.name for thread in threading.enumerate() if thread.name.startswith("strategy-")],
            "errors": errors}
        app.close()
        report["shutdown_callbacks"] = len(root.tk.call("after", "info"))
    report["passed"] = bool(report["session_none"] and not model_count and not board_count
        and not report["callbacks"] and not report["strategy_threads"] and not errors and not report["shutdown_callbacks"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
