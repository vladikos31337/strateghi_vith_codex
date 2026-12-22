"""Finite final A comparison on two frozen Git exports; no implicit benchmark.

Without --run this prints the ordered jobs only. --run executes exactly six
alternating cold children, two initial+3 warm series, and two separate profiles.
Every turn reloads the same private checkpoint and must match its full golden.
No map regeneration, AI setting changes, wall-clock decision cutoff or GUI.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter

from optimization_common import environment, summarize_seconds
from yellow_ai_behavior import atomic_report, source_manifest


PROJECT = Path(__file__).resolve().parents[1]
PRIVATE = PROJECT / ".local" / "optimization"
PUBLIC = PROJECT / "artifacts" / "optimization"
WORKER = Path(__file__).with_name("optimization_ai.py")
PROOF_KEYS = ("initial_persistent_fingerprint", "final_persistent_fingerprint",
              "initial_rng_fingerprint", "final_rng_fingerprint", "commands_sha256",
              "per_command_outcome_sha256", "work_cursor_sha256", "spent", "remaining",
              "stop_reason")
METRICS = ("first_plan_seconds", "first_planned_actual_action_seconds", "whole_turn_seconds",
           "first_any_actual_action_seconds", "whole_turn_process_cpu_seconds",
           "load_seconds", "max_generator_slice_seconds")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def physical_memory():
    if sys.platform != "win32":
        return {"available": False}
    import ctypes
    from ctypes import wintypes
    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (name, ctypes.c_ulonglong) for name in (
                "total", "free", "page_total", "page_free", "virtual_total", "virtual_free", "extended_free")]
    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MemoryStatus)]
    kernel.GlobalMemoryStatusEx.restype = wintypes.BOOL
    if not kernel.GlobalMemoryStatusEx(ctypes.byref(status)):
        return {"available": False, "error": ctypes.get_last_error()}
    return {"available": True, "total_bytes": status.total, "free_bytes": status.free,
            "memory_load_percent": status.load}


def python_processes():
    """Metadata only; never inspect command lines, tokens or unrelated files.

    CPU deltas of stable background Python PIDs describe the comparison window.
    Process enumeration and report I/O are outside the child's turn timer.
    """
    if sys.platform != "win32":
        return {"available": False, "reason": "Windows process metadata only"}
    command = ("@(Get-Process -Name python,pythonw -ErrorAction SilentlyContinue | "
               "Select-Object Id,CPU,WorkingSet64,StartTime) | ConvertTo-Json -Compress")
    try:
        data = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                              capture_output=True, text=True, timeout=10, check=True)
        rows = json.loads(data.stdout.strip() or "[]")
        rows = [rows] if isinstance(rows, dict) else rows
        return {"available": True, "at_utc": utc(), "rows": rows, "physical_memory": physical_memory(),
                "scope": "all Python PIDs including coordinator; no command lines"}
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return {"available": False, "reason": type(error).__name__}


def background_delta(before, after):
    previous = {row["Id"]: row for row in before.get("rows", [])}
    result = []
    for row in after.get("rows", []):
        old = previous.get(row["Id"])
        if (row["Id"] == os.getpid() or old is None
                or old.get("StartTime") != row.get("StartTime")
                or old.get("CPU") is None or row.get("CPU") is None):
            continue
        result.append({"pid": row["Id"], "cpu_seconds": max(0, row["CPU"] - old["CPU"]),
                       "rss_before_bytes": old.get("WorkingSet64"),
                       "rss_after_bytes": row.get("WorkingSet64")})
    return result


def validate(raw, job, spec, expected):
    if (raw.get("status") != "complete" or raw.get("source_unchanged") is not True
            or raw.get("source") != spec["sources"][job["source"]]
            or raw.get("checkpoint_sha256") != spec["checkpoint_sha256"]
            or raw.get("mode") != job["mode"] or raw.get("warmth") != job["warmth"]
            or len(raw.get("samples", [])) != job["repeats"]):
        raise AssertionError(f"Incomplete or mismatched report for {job['id']}")
    for sample in raw["samples"]:
        if not sample.get("golden_trace_exact") or any(sample.get(key) != expected[key] for key in PROOF_KEYS):
            raise AssertionError(f"Gameplay/RNG/work differs in {job['id']}")
        prefix = sample.get("starting_actor_prefix")
        if not isinstance(prefix, dict) or set(prefix) != {"actor", "turn_number", "pending", "scope"}:
            raise AssertionError("Missing starting-prefix scope metadata")
        if prefix["pending"]:
            raise AssertionError("This checkpoint must enter after the starting actor's complete prefix")
        for item in sample.get("incoming_actor_prefix_at_end", []):
            if item["actor"] == sample.get("starting_actor_prefix", {}).get("actor"):
                raise AssertionError("Incoming prefix was mislabeled as the starting actor")
    if job["mode"] == "profile":
        sample = raw["samples"][0]
        if sample.get("memory", {}).get("samples") != 1 or not sample.get("profiler_overhead"):
            raise AssertionError("Final profile must disable OS polling and remain separate from timing")


def summary(master):
    result = {}
    for source in ("before", "final"):
        result[source] = {}
        for warmth in ("cold", "warm"):
            samples = []
            for entry in master["jobs"]:
                job = entry["job"]
                if (entry.get("status") == "complete" and job["mode"] == "timing"
                        and job["source"] == source and job["warmth"] == warmth):
                    raw = json.loads(Path(entry["report"]).read_text(encoding="utf-8-sig"))
                    samples.extend(raw["samples"][1:] if warmth == "warm" else raw["samples"])
            result[source][warmth] = {key: summarize_seconds([sample[key] for sample in samples])
                                      for key in METRICS if samples and all(key in x for x in samples)}
    result["paired_cold_speedup"] = {}
    for metric in ("first_plan_seconds", "first_planned_actual_action_seconds", "whole_turn_seconds"):
        before, final = [], []
        for source, target in (("before", before), ("final", final)):
            for entry in master["jobs"]:
                if (entry.get("status") == "complete" and entry["job"]["source"] == source
                        and entry["job"]["warmth"] == "cold" and entry["job"]["mode"] == "timing"):
                    target.append(json.loads(Path(entry["report"]).read_text(encoding="utf-8-sig"))["samples"][0][metric])
        result["paired_cold_speedup"][metric] = summarize_seconds([x / y for x, y in zip(before, final)])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, default=PROJECT / ".local/optimization_baseline_a6954e5")
    parser.add_argument("--final", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, default=PRIVATE / "late64_202/before_global_39.json")
    parser.add_argument("--golden", type=Path, default=PUBLIC / "replay_late64_202_ATTEMPT2.json")
    parser.add_argument("--reference", type=Path, default=PUBLIC / "A_before_cold_1.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run", action="store_true", help="Explicitly execute the finite comparison")
    parser.add_argument("--resume", action="store_true", help="Reuse verified completed children; preserve failed attempts")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if not any(output.is_relative_to(base.resolve()) for base in (PRIVATE, PUBLIC)):
        parser.error("Reports must remain inside optimization's private/public directories")
    if not args.checkpoint.resolve().is_relative_to(PRIVATE.resolve()):
        parser.error("Only synthetic optimization checkpoints may be read")
    sources = {key: source_manifest(path.resolve()) for key, path in (("before", args.before), ("final", args.final))}
    if any(not re.fullmatch("[0-9a-f]{40}", item.get("declared_commit") or "") for item in sources.values()):
        parser.error("Both sources require a frozen Git export with a full SHA marker")
    if sources["before"]["tree_sha256"] == sources["final"]["tree_sha256"]:
        parser.error("Before and final source trees must differ")
    reference = json.loads(args.reference.read_text(encoding="utf-8-sig"))
    expected = {key: reference["samples"][0][key] for key in PROOF_KEYS}
    spec = {"sources": sources, "checkpoint_sha256": sha(args.checkpoint), "golden_sha256": sha(args.golden),
            "reference_sha256": sha(args.reference), "worker_sha256": sha(WORKER),
            "common_sha256": sha(Path(__file__).with_name("optimization_common.py"))}
    jobs = []
    for index in range(1, 4):
        for source in ("before", "final"):
            jobs.append(dict(id=f"cold_{index}_{source}", source=source, mode="timing", warmth="cold", repeats=1))
    jobs += [dict(id=f"warm_{source}", source=source, mode="timing", warmth="warm", repeats=4)
             for source in ("before", "final")]
    jobs += [dict(id=f"clean_profile_{source}", source=source, mode="profile", warmth="cold", repeats=1)
             for source in ("before", "final")]
    if not args.run:
        print(json.dumps({"status": "plan only; no child executed", "jobs": jobs, "spec": spec}, indent=2))
        return 0
    if output.exists():
        if not args.resume:
            parser.error("Existing master requires --resume; it is never silently overwritten")
        master = json.loads(output.read_text(encoding="utf-8-sig"))
        if master.get("spec") != spec or [item["job"] for item in master.get("jobs", [])] != jobs:
            parser.error("Resume inputs/tool hashes changed; use a new report")
        if master.get("status") in {"interrupted", "error"}:
            master.setdefault("previous_stops", []).append({
                key: master.get(key) for key in ("status", "stopped_utc", "error")})
            master.pop("error", None)
            master.pop("stopped_utc", None)
        master["status"] = "running"
    else:
        master = dict(status="running", started_utc=utc(), environment=environment(), spec=spec,
                      jobs=[dict(job=job, status="pending", attempts=[]) for job in jobs],
                      method="3 alternating fresh cold pairs; per-source warm initial+3; two separate single-thread profiles",
                      method_notes=[
                          "Cold means fresh interpreter, not an OS-cache flush.",
                          "Every warm iteration reloads the same checkpoint and a fresh model; the initial iteration is excluded.",
                          "Operation durations use median/range/N; p95 from three operation durations is descriptive, not a reliable tail estimate.",
                          "Headless generator slices are not Tk heartbeat measurements.",
                          "Existing automatic-route action is separate from the first actual action of the newly accepted plan.",
                          "Starting actor prefix was already completed before this checkpoint; measured prefix calls at end belong to the incoming actor.",
                          "Coordinator setup/proofs/process metadata/report I/O are excluded from child turn timing."])
    try:
        for entry in master["jobs"]:
            job = entry["job"]
            if entry["status"] == "complete":
                raw = json.loads(Path(entry["report"]).read_text(encoding="utf-8-sig"))
                validate(raw, job, spec, expected)
                continue
            # A user interrupt can happen after a child completed but before
            # its master entry was updated. Reuse that verified raw evidence.
            recovered = False
            if args.resume:
                for previous in reversed(entry["attempts"]):
                    previous_path = Path(previous["report"])
                    if not previous_path.exists():
                        continue
                    raw = json.loads(previous_path.read_text(encoding="utf-8-sig"))
                    if raw.get("status") == "complete":
                        validate(raw, job, spec, expected)
                        entry.update(status="complete", report=str(previous_path), recovered_complete_child=True)
                        atomic_report(output, master)
                        recovered = True
                        break
            if recovered:
                continue
            attempt = len(entry["attempts"]) + 1
            path = output.with_name(f"{output.stem}_{job['id']}_attempt{attempt}.json")
            if path.exists():
                raise FileExistsError(f"Refusing to overwrite {path}")
            command = [sys.executable, "-u", str(WORKER), "--source-root", sources[job["source"]]["root"],
                       "--checkpoint", str(args.checkpoint.resolve()), "--golden", str(args.golden.resolve()),
                       "--mode", job["mode"], "--warmth", job["warmth"], "--repeats", str(job["repeats"]),
                       "--profile-dir", str(PRIVATE / "profiles/final_pairs"), "--output", str(path)]
            before = python_processes()
            attempt_data = dict(report=str(path), command=command, started_utc=utc(), background_before=before)
            entry["attempts"].append(attempt_data)
            entry["status"] = "running"
            atomic_report(output, master)
            print(f"Starting {job['id']} ({job['mode']}, {job['repeats']} reloads)", flush=True)
            started = perf_counter()
            child_env = dict(os.environ, PYTHONIOENCODING="utf-8")
            completed = subprocess.run(command, cwd=PROJECT, env=child_env,
                                       capture_output=True, text=True, encoding="utf-8", errors="replace")
            after = python_processes()
            attempt_data.update(returncode=completed.returncode, finished_utc=utc(),
                coordinator_wall_seconds=perf_counter() - started, stdout=completed.stdout, stderr=completed.stderr,
                background_after=after, stable_background_python_deltas=background_delta(before, after),
                background_scope="child lifetime including load/proofs; warm child covers initial plus three turns")
            if completed.returncode:
                raise RuntimeError(f"{job['id']} failed; its raw report and output are preserved")
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            validate(raw, job, spec, expected)
            entry.update(status="complete", report=str(path))
            master["summary"] = summary(master)
            atomic_report(output, master)
            print(completed.stdout.strip(), flush=True)
        master.update(status="complete", finished_utc=utc(), all_gameplay_proofs_equal=True)
    except BaseException as error:
        master.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "error",
                      stopped_utc=utc(), error=f"{type(error).__name__}: {error}")
        raise
    finally:
        master["summary"] = summary(master)
        atomic_report(output, master)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
