"""Isolated large-save phase/GC profile with a non-Tk main-thread heartbeat."""
from concurrent.futures import ThreadPoolExecutor
import gc
import json
from pathlib import Path
import sys
import tempfile
import threading
from time import perf_counter, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import benchmark_green as bench
from strategy import persistence as saves


def main():
    state = bench.late_fixture(150)
    bench.one_ai_turn(state)
    traces, collections = [], []
    originals = {name: getattr(saves, name) for name in ("_serialize_game", "_decode_document", "_atomic_write", "_pack", "_encode_json")}
    original_dumps = json.dumps
    active_gc = {}
    def trace(name, phase):
        traces.append((perf_counter(), name, phase))
    def wrapper(name, function):
        def call(*args, **kwargs):
            trace(name, "start")
            try:
                return function(*args, **kwargs)
            finally:
                trace(name, "end")
        return call
    def pack(value, depth=0):
        is_intel = (depth == 0 and isinstance(value, dict) and len(value) == 8
                    and isinstance(next(iter(value.values()), None), dict)
                    and "cells" in next(iter(value.values()), {}))
        if not is_intel:
            return originals["_pack"](value, depth)
        return wrapper("pack_intel", originals["_pack"])(value, depth)
    def collected(phase, info):
        generation = info["generation"]
        if phase == "start":
            active_gc[generation] = perf_counter()
        else:
            began = active_gc.pop(generation, perf_counter())
            collections.append((generation, began, perf_counter() - began, info["collected"]))
    saves._pack = pack
    saves._serialize_game = wrapper("serialize", originals["_serialize_game"])
    saves._decode_document = wrapper("decode_preflight", originals["_decode_document"])
    saves._atomic_write = wrapper("atomic_write", originals["_atomic_write"])
    saves._encode_json = wrapper("json_iterencode", originals["_encode_json"])
    json.dumps = wrapper("json_dumps", original_dumps)
    gc.callbacks.append(collected)
    start = perf_counter()
    pulses = [start]
    with tempfile.TemporaryDirectory() as directory:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(saves.AutoSaveManager(directory).save, state)
            while not future.done():
                sleep(.01)
                pulses.append(perf_counter())
            path = future.result()
            pulses.append(perf_counter())
            size = path.stat().st_size
    gc.callbacks.remove(collected)
    for name, function in originals.items():
        setattr(saves, name, function)
    json.dumps = original_dumps
    gc_info = {}
    for generation in range(3):
        values = [duration * 1000 for gen, began, duration, count in collections if gen == generation]
        gc_info[generation] = {"calls": len(values), "total_ms": sum(values), "max_ms": max(values, default=0)}
    report = {"bytes": size, "duration_ms": (pulses[-1] - start) * 1000,
              "max_main_heartbeat_gap_ms": max(b - a for a, b in zip(pulses, pulses[1:])) * 1000,
              "heartbeats": len(pulses), "gc": gc_info,
              "long_gaps": [{"start_ms": (a - start) * 1000, "end_ms": (b - start) * 1000,
                             "gap_ms": (b - a) * 1000}
                            for a, b in zip(pulses, pulses[1:]) if b - a > .1],
              "phases": [{"at_ms": (time - start) * 1000, "name": name, "phase": phase}
                         for time, name, phase in traces]}
    output = Path(__file__).with_name("save_backend_profile.json")
    output.write_text(original_dumps(report, indent=2), encoding="utf-8")
    print(original_dumps(report, indent=2))


if __name__ == "__main__":
    main()
