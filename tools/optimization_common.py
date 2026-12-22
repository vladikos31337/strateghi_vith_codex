"""Read-only benchmark proofs and process metrics; no game or serializer calls.

Fingerprinting belongs outside measured intervals.  It visits the explicit save
schema directly, including frozen event views, and never warms model/view/save
caches.  This module has no dependency on a selected ``strategy`` source tree.
"""

from __future__ import annotations

import ctypes
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from functools import lru_cache
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import sys


COMMON_VERSION = 3


def canonical(value):
    """Typed JSON values, preserving tuple/list and numeric/string map keys."""
    if value is None or type(value) in (str, int, float, bool):
        return {"type": type(value).__name__, "value": value}
    if isinstance(value, Mapping):
        pairs = [(canonical(key), canonical(item)) for key, item in value.items()]
        pairs.sort(key=lambda pair: _json(pair[0]))
        return {"type": "mapping", "items": pairs}
    if is_dataclass(value) and not isinstance(value, type):
        return {"type": "dataclass", "class": type(value).__qualname__,
                "fields": [[field.name, canonical(getattr(value, field.name))]
                           for field in fields(value)]}
    if isinstance(value, (tuple, list, set, frozenset)):
        values = [canonical(item) for item in value]
        if isinstance(value, (set, frozenset)):
            values.sort(key=_json)
        return {"type": type(value).__name__, "items": values}
    raise TypeError(f"Unsupported benchmark proof value: {type(value).__name__}")


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":"))


def _small_tag(value):
    """A bounded-size, typed immutable proof-cache key, never game authority."""
    kind = type(value)
    if value is None or kind is bool:
        return kind.__name__, value
    if kind is int and value.bit_length() <= 64:
        return "int", value
    if kind is str and len(value) <= 64:
        return "str", value
    if kind is float:
        # Python considers -0.0 == 0.0, but canonical JSON preserves their sign.
        return "float", repr(value)
    if kind is tuple and len(value) <= 4:
        children = []
        for item in value:
            if type(item) not in (str, int, float, bool, type(None)):
                return None
            child = _small_tag(item)
            if child is None:
                return None
            children.append(child)
        return "tuple", tuple(children)
    return None


@lru_cache(maxsize=4096)
def _small_canonical_token(tag):
    # One shared LRU (not one per model/viewer/field) has at most4096 entries.
    # Only small immutable values enter it; no state/cohort/view is retained.
    kind, value = tag
    if kind == "tuple":
        return '{"items":[' + ",".join(_small_canonical_token(item) for item in value) + '],"type":"tuple"}'
    if kind == "float":
        value = float(value)
    return '{"type":"' + kind + '","value":' + _json(value) + '}'


def _key_token(value):
    tag = _small_tag(value)
    return _small_canonical_token(tag) if tag is not None else _json(canonical(value))


def proof_token_cache_info():
    return _small_canonical_token.cache_info()._asdict()


def clear_proof_token_cache():
    _small_canonical_token.cache_clear()


def digest(value):
    # Emit the same sorted canonical JSON, with bounded temporary storage. A
    # fully explored 150x150/eight-side proof must not allocate a second giant
    # tagged tree plus JSON string before a memory baseline starts.
    hasher, parts, length = hashlib.sha256(), [], 0
    for token in _canonical_tokens(value):
        parts.append(token)
        length += len(token)
        if length >= 65536:
            hasher.update("".join(parts).encode("utf-8"))
            parts, length = [], 0
    if parts:
        hasher.update("".join(parts).encode("utf-8"))
    return hasher.hexdigest()


def _canonical_tokens(value):
    if value is None or type(value) in (str, int, float, bool):
        tag = _small_tag(value)
        yield (_small_canonical_token(tag) if tag is not None else
               '{"type":' + _json(type(value).__name__) + ',"value":' + _json(value) + '}')
    elif isinstance(value, Mapping):
        # Dictionary keys are small typed IDs/cells, not copies of values.
        pairs = sorted((_key_token(key), item) for key, item in value.items())
        yield '{"items":['
        for index, (key, item) in enumerate(pairs):
            yield ("," if index else "") + "[" + key + ","
            yield from _canonical_tokens(item)
            yield "]"
        yield '],"type":"mapping"}'
    elif is_dataclass(value) and not isinstance(value, type):
        yield '{"class":' + _json(type(value).__qualname__) + ',"fields":['
        for index, field in enumerate(fields(value)):
            yield ("," if index else "") + "[" + _json(field.name) + ","
            yield from _canonical_tokens(getattr(value, field.name))
            yield "]"
        yield '],"type":"dataclass"}'
    elif isinstance(value, (tuple, list, set, frozenset)):
        yield '{"items":['
        items = (sorted((_key_token(item) for item in value))
                 if isinstance(value, (set, frozenset)) else value)
        for index, item in enumerate(items):
            if index:
                yield ","
            if isinstance(value, (set, frozenset)):
                yield item
            else:
                yield from _canonical_tokens(item)
        yield '],"type":' + _json(type(value).__name__) + '}'
    else:
        raise TypeError(f"Unsupported benchmark proof value: {type(value).__name__}")


def persistent_projection(state, presentation=None):
    """Direct authoritative save fields; no asdict/deepcopy of MappingProxy.

    The selected source's extension registry supplies every persisted extension.
    Derived supply/statistics/intel/runtime indices are deliberately excluded,
    as they are excluded by ``persistence._serialize_game``.  Source hashes in a
    benchmark report bind this schema to the implementation being measured.
    """
    board = state.board
    persistence = importlib.import_module(type(state).__module__.rsplit(".", 1)[0] + ".persistence")
    return {
        "settings": state.settings,
        "board": {name: getattr(board, name) for name in (
            "size", "faction_ids", "owner", "power", "terrain", "armies",
            "next_lot_ids", "starts", "towers", "world_revision",
            "repaired_mountains", "balanced_resources", "resource_guarantees")},
        "factions": [state.factions[actor] for actor in board.faction_ids],
        "state": {name: getattr(state, name) for name in (
            "turn_order", "current_index", "round_number", "turn_number", "revision", "phase")},
        "rng": {"world": board.rng.getstate(), "ai": state.rng_ai.getstate()},
        "events": state.events,
        "extensions": {name: getattr(state, name, None)
                       for name in persistence.STATE_EXTENSION_FIELDS},
        "presentation": presentation if presentation is not None else {},
    }


def persistent_fingerprint(state, presentation=None):
    return digest(persistent_projection(state, presentation))


# Small shared aliases for benchmark consumers; neither serializes nor loads.
fingerprint = persistent_fingerprint


def _typed_key(value):
    """Strict hashable key for rare differently ordered mapping/set fallback."""
    kind = type(value)
    if value is None or kind in (str, int, bool):
        return kind.__name__, value
    if kind is float:
        if not math.isfinite(value):
            raise ValueError("Non-finite value in benchmark proof")
        return "float", repr(value)
    if kind is tuple:
        return "tuple", tuple(_typed_key(item) for item in value)
    if kind is frozenset:
        return "frozenset", frozenset(_typed_key(item) for item in value)
    if is_dataclass(value) and not isinstance(value, type):
        return "dataclass", kind.__qualname__, tuple(
            (field.name, _typed_key(getattr(value, field.name))) for field in fields(value))
    raise TypeError(f"Unsupported benchmark mapping/set key: {kind.__name__}")


def _keys_equal(left, right):
    if left is right:
        return True
    kind = type(left)
    if kind is not type(right):
        return False
    if left is None or kind in (str, int, bool):
        return left == right
    if kind is float:
        if not math.isfinite(left) or not math.isfinite(right):
            raise ValueError("Non-finite value in benchmark proof")
        return repr(left) == repr(right)
    if kind is tuple:
        return len(left) == len(right) and all(_keys_equal(a, b) for a, b in zip(left, right))
    return _typed_key(left) == _typed_key(right)


def typed_equal(left, right):
    """All-fields structural equality with canonical's typed container families.

    Same-order maps use a linear zip; reordered maps use typed key lookup.
    Mapping/MappingProxy belong to canonical's one Mapping family. Tuple/list,
    set/frozenset and primitive bool/int/float/string remain strictly distinct.
    Identity skips are safe for the detached immutable snapshots used by callers.
    This is a proof comparator, never a replacement for the strict save reader.
    """
    pending = [(left, right)]
    while pending:
        a, b = pending.pop()
        kind = type(a)
        if kind is float:
            if type(b) is not float:
                return False
            if not math.isfinite(a) or not math.isfinite(b):
                raise ValueError("Non-finite value in benchmark proof")
            if repr(a) != repr(b):
                return False
            continue
        if a is b:
            continue
        if isinstance(a, Mapping):
            if not isinstance(b, Mapping) or len(a) != len(b):
                return False
            mark = len(pending)
            for (ak, av), (bk, bv) in zip(a.items(), b.items()):
                if not _keys_equal(ak, bk):
                    del pending[mark:]
                    lookup = {_typed_key(key): value for key, value in b.items()}
                    for key, value in a.items():
                        typed_key = _typed_key(key)
                        if typed_key not in lookup:
                            return False
                        pending.append((value, lookup[typed_key]))
                    break
                pending.append((av, bv))
            continue
        if is_dataclass(a) and not isinstance(a, type):
            if (not is_dataclass(b) or isinstance(b, type)
                    or kind.__qualname__ != type(b).__qualname__):
                return False
            af, bf = fields(a), fields(b)
            if tuple(field.name for field in af) != tuple(field.name for field in bf):
                return False
            pending.extend((getattr(a, field.name), getattr(b, field.name)) for field in af)
            continue
        if kind is not type(b):
            return False
        if a is None or kind in (str, int, bool):
            if a != b:
                return False
        elif kind in (tuple, list):
            if len(a) != len(b):
                return False
            pending.extend(zip(a, b))
        elif kind in (set, frozenset):
            if len(a) != len(b) or {_typed_key(item) for item in a} != {_typed_key(item) for item in b}:
                return False
        else:
            raise TypeError(f"Unsupported benchmark proof value: {kind.__name__}")
    return True


def persistent_equal(left, right, presentation_left=None, presentation_right=None):
    """Compare every persistent field without serialization/refresh/hash work."""
    return typed_equal(persistent_projection(left, presentation_left),
                       persistent_projection(right, presentation_right))


def rng_fingerprint(state):
    return digest({"world": state.board.rng.getstate(), "ai": state.rng_ai.getstate()})


def summarize_seconds(samples):
    """Seconds; p95 is the nearest-rank value ceil(.95*n), with no interpolation."""
    values = sorted(float(sample) for sample in samples)
    if not values:
        return {"count": 0, "min": None, "median": None, "p95": None, "max": None}
    return {"count": len(values), "min": values[0], "median": statistics.median(values),
            "p95": values[max(0, math.ceil(.95 * len(values)) - 1)], "max": values[-1]}


def process_memory():
    """OS process bytes, independent of Python's optional tracemalloc tracer.

    Windows PrivateUsage is current private commit; PeakPagefileUsage is its
    OS-reported process peak.  A peak is lifetime-to-date, never reset per case.
    Other platforms explicitly identify their fallback and unavailable fields.
    """
    result = {"rss_bytes": None, "peak_rss_bytes": None, "private_bytes": None,
              "peak_private_bytes": None, "method": None, "pid": os.getpid()}
    if sys.platform == "win32":
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in (
                    "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                    "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                    "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        result.update(rss_bytes=counters.WorkingSetSize, peak_rss_bytes=counters.PeakWorkingSetSize,
                      private_bytes=counters.PrivateUsage, peak_private_bytes=counters.PeakPagefileUsage,
                      method="Win32.GetProcessMemoryInfo.PROCESS_MEMORY_COUNTERS_EX")
        return result
    result["method"] = "resource.getrusage+procfs-if-available"
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        result["peak_rss_bytes"] = int(peak if sys.platform == "darwin" else peak * 1024)
        status = Path("/proc/self/statm")
        if status.exists():
            result["rss_bytes"] = int(status.read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (ImportError, OSError, ValueError):
        result["method"] = "unavailable"
    return result


def environment(root=None):
    result = {"python": sys.version, "platform": platform.platform(), "pid": os.getpid(),
              "processor": platform.processor(), "logical_cpus": os.cpu_count(),
              "common_version": COMMON_VERSION, "percentile": "nearest rank ceil(.95*n)"}
    if root is not None:
        result.update(tk=str(root.tk.call("info", "patchlevel")),
                      windowing_system=root.tk.call("tk", "windowingsystem"),
                      screen=[root.winfo_screenwidth(), root.winfo_screenheight()],
                      tk_scaling=float(root.tk.call("tk", "scaling")), geometry=root.geometry())
    return result
