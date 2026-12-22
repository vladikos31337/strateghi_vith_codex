"""Separate JSON encoder diagnosis on one unchanged CURRENT rich document.

Run only in an allocated CPU window. Fixture/preflight/reference/hash/report
costs are excluded. These empty-window Tk measurements isolate GIL handoff;
they do not replace the full game I/O/navigation responsiveness measurements.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter, sleep
from unittest.mock import patch

from optimization_common import environment, process_memory, summarize_seconds
from optimization_routes import Heartbeat
from yellow_ai_behavior import atomic_report, source_manifest


PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))


def legacy_encoder(document):
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    parts, fragments, characters = [], [], 0
    for chunk in encoder.iterencode(document):
        fragments.append(chunk)
        characters += len(chunk)
        if characters >= 65536:
            parts.append("".join(fragments))
            fragments.clear()
            characters = 0
            sleep(.001)
    if fragments:
        parts.append("".join(fragments))
    return "".join(parts)


def whole_c_encoder(document):
    return json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, choices=(64, 100, 150), default=150)
    parser.add_argument("--sides", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--encoders", nargs="+", choices=("legacy_python", "whole_c", "record_c"),
                        default=("legacy_python", "whole_c", "record_c"))
    parser.add_argument("--reference-report", type=Path,
                        help="Require the exact packed wire document from a previous codec diagnosis.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if not output.is_relative_to(PROJECT) or output.exists() or args.repeats < 1:
        parser.error("Require a fresh project output and positive repeats")
    from strategy import persistence as saves
    from tools.yellow_fixtures import build_rich_yellow
    import tkinter as tk

    started = perf_counter()
    state, fixture = build_rich_yellow(size=args.size, faction_count=args.sides,
        seed="yellow-rich-io-v1", full_memory=True)
    setup_seconds = perf_counter() - started
    document = []
    def collect(value):
        document.append(value)
        return "{}"
    started = perf_counter()
    with patch.object(saves, "_encode_json", collect):
        saves.dumps_game(state)
    preflight_seconds = perf_counter() - started
    if len(document) != 1:
        raise AssertionError("Expected one real preflight-validated document")
    document = document[0]
    started = perf_counter()
    reference = whole_c_encoder(document)
    reference_hash = hashlib.sha256(reference.encode("utf-8")).hexdigest()
    byte_count = len(reference.encode("utf-8"))
    del reference
    reference_seconds = perf_counter() - started
    previous = None
    if args.reference_report is not None:
        previous = json.loads(args.reference_report.read_text(encoding="utf-8"))
        if reference_hash != previous["wire_sha256"] or byte_count != previous["bytes"]:
            raise AssertionError("Fixture/packed document differs from the previous diagnosis")

    root = tk.Tk()
    root.attributes("-alpha", 0)
    root.geometry("600x360+40+40")
    root.update()
    errors = []
    root.report_callback_exception = lambda kind, value, _trace: errors.append(
        {"type": kind.__name__, "message": str(value)})
    functions = {"legacy_python": legacy_encoder,
                 "whole_c": whole_c_encoder, "record_c": saves._encode_json}
    functions = {name: functions[name] for name in args.encoders}
    report = {"schema": "optimization-codec-v1", "status": "running",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "environment": environment(root), "source_before": source_manifest(PROJECT),
        "fixture": fixture, "seed": "yellow-rich-io-v1", "bytes": byte_count,
        "wire_sha256": reference_hash, "fixture_setup_seconds_excluded": setup_seconds,
        "document_preflight_seconds_excluded": preflight_seconds,
        "reference_and_hash_seconds_excluded": reference_seconds,
        "encoders": list(functions),
        "previous_wire_exact": previous is not None,
        "scope": "Same packed document, no model mutation. Encoder timings exclude hash/setup/preflight. Empty real Tk window isolates worker GIL effects. Short C operations have small heartbeat N; their p95 is descriptive, not a validated SLA.",
        "rows": []}
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_report(output, report)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="codec-diagnostic") as pool:
            for repetition in range(args.repeats):
                for name, function in functions.items():
                    def encode():
                        with saves._acyclic_serialization():
                            begin = perf_counter()
                            result = function(document)
                            return result, perf_counter() - begin
                    pulse = Heartbeat(root)
                    before = process_memory()
                    pulse.start()
                    begin = perf_counter()
                    future = pool.submit(encode)
                    while not future.done():
                        root.update()
                        sleep(.002)
                    text, seconds = future.result()
                    elapsed, heartbeat = perf_counter() - begin, pulse.stop()
                    after = process_memory()
                    actual_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
                    row = {"repeat": repetition + 1, "encoder": name,
                        "encoder_seconds": seconds, "operation_seconds": elapsed,
                        "heartbeat": heartbeat, "memory_before": before, "memory_after": after,
                        "wire_exact": actual_hash == reference_hash}
                    report["rows"].append(row)
                    if not row["wire_exact"]:
                        raise AssertionError(f"Encoder {name} changed JSON wire bytes")
                    del text, future
                    atomic_report(output, report)
                    print(f"{name} repeat {repetition+1}: {seconds:.6f}s, gap {heartbeat['including_operation_boundaries']['max']:.6f}s, exact=True", flush=True)
        report["status"] = "completed" if not errors else "callback_errors"
    except BaseException as error:
        report.update(status="error", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        report["errors"] = errors
        report["source_after"] = source_manifest(PROJECT)
        report["source_unchanged"] = report["source_before"] == report["source_after"]
        report["callbacks_before_close"] = list(root.tk.splitlist(root.tk.call("after", "info")))
        root.destroy()
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        report["summary"] = {name: summarize_seconds([
            row["encoder_seconds"] for row in report["rows"] if row["encoder"] == name]) for name in functions}
        atomic_report(output, report)
    return 0 if report["status"] == "completed" and not report["callbacks_before_close"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
