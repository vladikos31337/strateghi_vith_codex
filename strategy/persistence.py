"""Versioned JSON saves, immutable event views and atomic autosave slots."""

from __future__ import annotations

import json
import gc
import math
import os
import random
import re
from datetime import datetime, timezone
import tempfile
import threading
from contextlib import contextmanager
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import sleep

from .events import EventView, GameEvent
from .model import BoardModel, Faction, GameState, SAFE_PHASES, STATE_EXTENSION_FIELDS
from .settings import (
    GENERATOR_VERSION, MAX_ZOOM, MIN_ZOOM, MINE, MOUNTAIN, NEUTRAL,
    RULES_VERSION, SAVE_VERSION, SUPPORTED_GENERATOR_VERSIONS, GameSettings,
    SUPPORTED_RULES_VERSIONS, SUPPORTED_SAVE_VERSIONS, WATER,
)

FORMAT = "tk-strategy-save"
MAX_BYTES = 64 * 1024 * 1024
MAX_EVENTS = 100000
MAX_INTEGER = 2 ** 63 - 1
_GC_LOCK = threading.RLock()
_GC_USERS = 0
_GC_RESTORE = False


@contextmanager
def _acyclic_serialization():
    """Avoid repeated full-heap scans of large, short-lived acyclic JSON trees.

    Reference counting still releases every temporary tree before exit. Restore
    the previous process GC setting exactly; never force a GUI-blocking collect.
    The user count also handles overlapping saves without premature re-enabling.
    """
    global _GC_USERS, _GC_RESTORE
    with _GC_LOCK:
        if _GC_USERS == 0:
            _GC_RESTORE = gc.isenabled()
            if _GC_RESTORE:
                gc.disable()
        _GC_USERS += 1
    try:
        yield
    finally:
        with _GC_LOCK:
            _GC_USERS -= 1
            if _GC_USERS == 0 and _GC_RESTORE:
                gc.enable()


def _encode_json(document):
    """C-encode bounded physical batches; keep opaque legacy records cooperative.

    Intel cells dominate large saves. Their fixed known object schema permits
    groups of128 adjacent records in one small C call. Arbitrary preserved
    legacy objects use the original Python iterator, never one giant C call.
    Every other byte/key/list order is the standard compact JSON encoding.
    """
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))

    def bounded_cell(entry):
        if not isinstance(entry, list) or len(entry) != 2:
            return False
        record = entry[1]
        if not isinstance(record, dict) or record.get("type") != "map" or not isinstance(record.get("items"), list):
            return False
        fields = record["items"]
        if len(fields) != 4:
            return False
        for pair in fields:
            if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str):
                return False
            if pair[0] == "objects":
                objects = pair[1]
                if not isinstance(objects, dict) or objects.get("type") != "map" or not isinstance(objects.get("items"), list):
                    return False
                return all(isinstance(item, list) and len(item) == 2
                           and isinstance(item[0], str) and item[0] in {"building", "ruin", "pillage"}
                           for item in objects["items"])
        return False

    def cell_items(items):
        pending, first = [], True
        for entry in items:
            safe = bounded_cell(entry)
            if pending and (not safe or len(pending) >= 128):
                yield ("" if first else ",") + encoder.encode(pending)[1:-1]
                pending.clear()
                first = False
            if safe:
                pending.append(entry)
            else:
                if not first:
                    yield ","
                yield from encoder.iterencode(entry)
                first = False
        if pending:
            yield ("" if first else ",") + encoder.encode(pending)[1:-1]

    def pieces(value, level=0, path=()):
        tagged = (isinstance(value, dict) and len(value) == 2
                  and isinstance(value.get("type"), str)
                  and value.get("type") in {"map", "list", "tuple", "set", "frozenset"}
                  and isinstance(value.get("items"), list))
        if isinstance(value, dict) and (level < 2 or tagged and (level < 5 or len(value["items"]) > 256)):
            yield "{"
            for index, (key, item) in enumerate(value.items()):
                encoded_key = encoder.encode(key) if isinstance(key, str) else encoder.encode({key: None})[1:-6]
                yield ("," if index else "") + encoded_key + ":"
                if tagged and key == "items":
                    yield "["
                    if level == 4 and path[:2] == ("extensions", "intel") and path[-1:] == ("cells",):
                        yield from cell_items(item)
                    else:
                        for position, entry in enumerate(item):
                            if position:
                                yield ","
                            if value["type"] == "map":
                                yield "[" + encoder.encode(entry[0]) + ","
                                component = entry[0] if isinstance(entry[0], (str, int)) else None
                                yield from pieces(entry[1], level + 1, path + (component,))
                                yield "]"
                            else:
                                yield from pieces(entry, level + 1, path)
                    yield "]"
                else:
                    yield from pieces(item, level + 1, path + (key,))
            yield "}"
        elif isinstance(value, (list, tuple)) and len(value) > 256:
            yield "["
            for index, item in enumerate(value):
                if index:
                    yield ","
                yield from pieces(item, level + 1, path)
            yield "]"
        else:
            yield encoder.encode(value)

    parts, fragments, characters = [], [], 0
    for chunk in pieces(document):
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


class SaveError(ValueError):
    """Malformed or incompatible save; no live game was changed."""


@dataclass(frozen=True)
class LoadedGame:
    state: GameState
    presentation: dict
    autosave_sequence: int = 0
    path: Path | None = None

    @property
    def camera(self):
        return self.presentation.get("camera", {})

    @property
    def phase(self):
        return self.state.phase


def _fail(message):
    raise SaveError(message)


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        from concurrent.futures import CancelledError
        raise CancelledError("Загрузка отменена.")


def _integer(value, name, low=0, high=MAX_INTEGER):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        _fail(f"Некорректное целое значение {name}.")
    return value


def _id(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)) or value == "":
        _fail("Некорректный ID стороны.")
    if isinstance(value, str) and len(value) > 256:
        _fail("ID стороны слишком длинный.")
    if isinstance(value, int) and not -MAX_INTEGER <= value <= MAX_INTEGER:
        _fail("ID стороны вне допустимого диапазона.")
    return value


def _cell(value, size, *, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        _fail("Некорректные координаты клетки.")
    r = _integer(value[0], "row", 0, size - 1)
    c = _integer(value[1], "column", 0, size - 1)
    return r, c


def _mapping(value, name):
    if not isinstance(value, dict):
        _fail(f"{name} должен быть объектом JSON.")
    return value


def _pack(value, depth=0, _canonical=None):
    if depth > 32:
        _fail("Слишком глубокие данные сохранения.")
    # This proves codec identity, not validity: ALL domain validators still run.
    # Noncanonical container subclasses and MappingProxy use the old decoder.
    if _canonical is not None and type(value) not in (dict, list, tuple, set, frozenset, str, int, float, bool, type(None)):
        _canonical[0] = False
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            _fail("Сохранение содержит NaN или Infinity.")
        return value
    if isinstance(value, Mapping):
        return {"type": "map", "items": [[_pack(key, depth + 1, _canonical), _pack(item, depth + 1, _canonical)]
                                       for key, item in value.items()]}
    if isinstance(value, (list, tuple, set, frozenset)):
        kind = ("tuple" if isinstance(value, tuple) else "frozenset" if isinstance(value, frozenset)
                else "set" if isinstance(value, set) else "list")
        return {"type": kind, "items": [_pack(item, depth + 1, _canonical) for item in value]}
    _fail(f"Нельзя сохранить объект {type(value).__name__}.")



def _pack_intel(value, board_size, canonical):
    """Preserve every wire item, intern only newly packed immutable templates.

    Coordinates repeat in the eight memories; terrain/owner/tower pairs repeat
    within them. Per-document caches never contain a live record/container,
    never cross games, and are bounded by map area and64 scalar templates.
    Any unusual shape/type uses the normal depth/finite/type-checking packer.
    Domain validation still runs afterwards on the separate preflight state.
    """
    if type(value) is not dict:
        return _pack(value, _canonical=canonical)
    coordinates, pairs = {}, {}
    empty_objects = {"type": "map", "items": []}
    record_keys = {"terrain", "owner", "tower", "objects"}

    def scalar_pair(name, item):
        key = name, type(item), item
        pair = pairs.get(key)
        if pair is None:
            pair = [name, item]
            if len(pairs) < 64:
                pairs[key] = pair
        return pair

    def record_wire(record):
        if (type(record) is not dict or record.keys() != record_keys
                or type(record["terrain"]) is not int
                or type(record["owner"]) not in (int, str, type(None))
                or type(record["tower"]) is not bool or type(record["objects"]) is not dict):
            return _pack(record, 3, canonical)
        fields = []
        for name, item in record.items():
            if type(name) is not str:
                return _pack(record, 3, canonical)
            if name == "objects":
                fields.append([name, empty_objects if not item else _pack(item, 4, canonical)])
            else:
                fields.append(scalar_pair(name, item))
        return {"type": "map", "items": fields}

    def cells_wire(cells):
        items = []
        for cell, record in cells.items():
            if (type(cell) is tuple and len(cell) == 2 and type(cell[0]) is int and type(cell[1]) is int
                    and 0 <= cell[0] < board_size and 0 <= cell[1] < board_size):
                coordinate = coordinates.get(cell)
                if coordinate is None:
                    coordinate = {"type": "tuple", "items": [cell[0], cell[1]]}
                    coordinates[cell] = coordinate
            else:
                coordinate = _pack(cell, 3, canonical)
            items.append([coordinate, record_wire(record)])
        return {"type": "map", "items": items}

    actors = []
    for actor, entry in value.items():
        who = _pack(actor, 1, canonical)
        if (type(entry) is dict and type(entry.get("cells")) is dict
                and all(type(name) is str for name in entry)):
            fields = [[name, cells_wire(item) if name == "cells" else _pack(item, 2, canonical)]
                      for name, item in entry.items()]
            packed = {"type": "map", "items": fields}
        else:
            packed = _pack(entry, 1, canonical)
        actors.append([who, packed])
    return {"type": "map", "items": actors}


def _unpack(value, depth=0):
    if depth > 32:
        _fail("Слишком глубокие данные сохранения.")
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            _fail("Неконечное число в сохранении.")
        return value
    if (not isinstance(value, dict) or len(value) != 2 or "type" not in value or "items" not in value
            or not isinstance(value["items"], list)):
        _fail("Некорректный тег данных сохранения.")
    kind, items = value["type"], value["items"]
    if kind == "map":
        result = {}
        for pair in items:
            if not isinstance(pair, list) or len(pair) != 2:
                _fail("Некорректная запись словаря.")
            key, item = _unpack(pair[0], depth + 1), _unpack(pair[1], depth + 1)
            try:
                if key in result:
                    _fail("Повторяющийся ключ словаря.")
                result[key] = item
            except TypeError as error:
                raise SaveError("Изменяемый ключ словаря.") from error
        return result
    unpacked = [_unpack(item, depth + 1) for item in items]
    if kind == "list":
        return unpacked
    if kind == "tuple":
        return tuple(unpacked)
    if kind in {"set", "frozenset"}:
        try:
            return set(unpacked) if kind == "set" else frozenset(unpacked)
        except TypeError as error:
            raise SaveError("Некорректный элемент множества.") from error
    _fail("Неизвестный тег данных сохранения.")


def _plain(value, depth=0):
    """Copy presentation data without arbitrary objects or non-string JSON keys."""
    if depth > 16:
        _fail("Слишком глубокие настройки представления.")
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            _fail("Неконечное число в настройках представления.")
        return value
    if isinstance(value, (list, tuple)):
        return [_plain(item, depth + 1) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _plain(item, depth + 1) for key, item in value.items()}
    _fail("В представлении допустимы только обычные данные JSON.")


def _presentation(value):
    data = _plain(value)
    _mapping(data, "presentation")
    if "camera" in data:
        camera = _mapping(data["camera"], "camera")
        for name in ("x", "y", "zoom"):
            coordinate = camera.get(name)
            if isinstance(coordinate, bool) or not isinstance(coordinate, (int, float)) or not math.isfinite(coordinate):
                _fail(f"Некорректное поле камеры {name}.")
        if not MIN_ZOOM <= camera["zoom"] <= MAX_ZOOM:
            _fail("Масштаб камеры выходит за допустимые пределы.")
        for name in ("width", "height"):
            if name in camera:
                _integer(camera[name], name, 1, 100000)
    return data


def _rng_state(value):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        _fail("Некорректное состояние RNG.")
    version, numbers, gauss = value
    if isinstance(version, bool) or not isinstance(version, int) or version != 3 or not isinstance(numbers, (tuple, list)) or len(numbers) != 625:
        _fail("Неподдерживаемое состояние RNG.")
    state = tuple(_integer(item, "RNG", 0, (2 ** 32 - 1) if index < 624 else 624)
                  for index, item in enumerate(numbers))
    if gauss is not None and (isinstance(gauss, bool) or not isinstance(gauss, (int, float)) or not math.isfinite(gauss)):
        _fail("Некорректный кэш RNG.")
    rng = random.Random()
    rng.setstate((3, state, gauss))
    return rng


def _encode_event(event):
    return {"kind": event.kind, "actor": event.actor, "cell": event.cell,
            "payload": _pack(event.payload),
            "views": [{"faction": who, "kind": view.kind, "actor": view.actor,
                       "cell": view.cell, "payload": _pack(view.payload)}
                      for who, view in event.views.items()]}


def _decode_event(data, faction_ids, size):
    _mapping(data, "event")
    def view_fields(item):
        kind = item.get("kind")
        if not isinstance(kind, str) or not kind or len(kind) > 100:
            _fail("Некорректный вид события.")
        actor = item.get("actor")
        if actor is not None and _id(actor) not in faction_ids:
            _fail("Неизвестная сторона события.")
        cell = _cell(item.get("cell"), size, nullable=True)
        payload = _unpack(item.get("payload"))
        if not isinstance(payload, dict):
            _fail("Данные события должны быть словарём.")
        return kind, actor, cell, payload
    fields = view_fields(data)
    views = data.get("views")
    if not isinstance(views, list) or len(views) > len(faction_ids):
        _fail("Некорректные представления события.")
    result = {}
    for view in views:
        _mapping(view, "event view")
        who = _id(view.get("faction"))
        if who not in faction_ids or who in result:
            _fail("Неизвестная или повторяющаяся сторона представления.")
        result[who] = EventView(*view_fields(view))
    return GameEvent(*fields, result)


def _decode_document(document, *, _borrowed_extensions=None, cancelled=None):
    _check_cancelled(cancelled)
    _mapping(document, "save")
    if document.get("format") != FORMAT:
        _fail("Это не сохранение данной игры.")
    if _integer(document.get("save_version"), "save_version", 1) not in SUPPORTED_SAVE_VERSIONS:
        _fail("Неподдерживаемая версия сохранения.")
    config = _mapping(document.get("settings"), "settings")
    try:
        settings = GameSettings(**config)
    except (TypeError, ValueError) as error:
        raise SaveError(f"Некорректные настройки: {error}") from error
    if (settings.rules_version not in SUPPORTED_RULES_VERSIONS
            or settings.generator_version not in SUPPORTED_GENERATOR_VERSIONS
            or settings.save_version not in SUPPORTED_SAVE_VERSIONS):
        _fail("Несовместимая версия правил или генератора.")
    board_data = _mapping(document.get("board"), "board")
    if _integer(board_data.get("size"), "size", 4, 512) != settings.map_size:
        _fail("Размер карты не совпадает с настройками.")
    ids = board_data.get("faction_ids")
    if not isinstance(ids, list) or not 2 <= len(ids) <= 8:
        _fail("Некорректное число сторон.")
    ids = tuple(_id(who) for who in ids)
    if len(set(ids)) != len(ids):
        _fail("Повторяющиеся ID сторон.")
    board = BoardModel(settings=settings, faction_ids=ids)
    n = board.size
    for field in ("owner", "power", "terrain"):
        grid = board_data.get(field)
        if not isinstance(grid, list) or len(grid) != n or any(not isinstance(row, list) or len(row) != n for row in grid):
            _fail(f"Некорректная размерность {field}.")
    for r in range(n):
        if r % 32 == 0:
            _check_cancelled(cancelled)
        for c in range(n):
            terrain = _integer(board_data["terrain"][r][c], "terrain", 0, 6 if settings.rules_version >= 2 else 2)
            power = _integer(board_data["power"][r][c], "power")
            owner = board_data["owner"][r][c]
            if owner is not NEUTRAL and _id(owner) not in ids:
                _fail("Неизвестный владелец территории.")
            if (owner is NEUTRAL and power != 0) or (owner is not NEUTRAL and power < settings.min_garrison):
                _fail("Некорректный гарнизон территории.")
            if terrain in {MOUNTAIN, WATER} and (owner is not NEUTRAL or power != 0):
                _fail("Гора не может иметь владельца или гарнизон.")
            board.owner[r][c], board.power[r][c], board.terrain[r][c] = owner, power, terrain
    starts = board_data.get("starts")
    if not isinstance(starts, list) or len(starts) != len(ids):
        _fail("Некорректные стартовые позиции.")
    board.starts = {}
    for entry in starts:
        _mapping(entry, "start")
        who = _id(entry.get("faction"))
        if who not in ids or who in board.starts:
            _fail("Некорректная сторона старта.")
        cell = _cell(entry.get("cell"), n)
        if not board.is_passable(cell):
            _fail("Стартовая позиция в горе.")
        board.starts[who] = cell
    if len(set(board.starts.values())) != len(ids):
        _fail("Стартовые позиции пересекаются.")
    board.start_cells = board._allocate_districts(board.starts)
    towers = board_data.get("towers", [])
    if not isinstance(towers, list) or len(towers) > n * n:
        _fail("Некорректные башни.")
    board.towers = {_cell(cell, n) for cell in towers}
    if len(board.towers) != len(towers):
        _fail("Повторяющиеся башни.")
    for r, c in board.towers:
        if board.owner[r][c] is NEUTRAL or not board.is_passable((r, c)):
            _fail("Башня находится на недопустимой клетке.")
    board.world_revision = _integer(board_data.get("world_revision", 0), "world_revision")
    board.repaired_mountains = _integer(board_data.get("repaired_mountains", 0), "repaired_mountains", 0, n * n)
    board.balanced_resources = board_data.get("balanced_resources", False)
    if not isinstance(board.balanced_resources, bool):
        _fail("Некорректный признак баланса ресурсов.")
    guarantees = _unpack(board_data.get("resource_guarantees", _pack({})))
    if not isinstance(guarantees, dict) or any(who not in ids for who in guarantees):
        _fail("Некорректные стартовые ресурсы.")
    board.resource_guarantees = {}
    for who, cells in guarantees.items():
        if not isinstance(cells, (tuple, list)):
            _fail("Некорректный список шахт.")
        values = tuple(_cell(cell, n) for cell in cells)
        if any(board.terrain[r][c] != MINE for r, c in values):
            _fail("Стартовый ресурс не является шахтой.")
        board.resource_guarantees[who] = values
    if "armies" in board_data:
        from .armies import validate_armies, segment
        board.armies = _unpack(board_data["armies"])
        board.next_lot_ids = _unpack(board_data.get("next_lot_ids"))
        try:
            validate_armies(board)
            board.armies = {tuple(cell): [segment(item) for item in groups]
                            for cell, groups in board.armies.items()}
        except (TypeError, ValueError, KeyError) as error:
            raise SaveError(f"Некорректный состав армии: {error}") from error
    board.rebuild_statistics()
    board.dirty_cells.clear()
    rng = _mapping(document.get("rng"), "rng")
    board.rng = _rng_state(rng.get("world"))
    ai_rng = _rng_state(rng.get("ai"))
    faction_data = document.get("factions")
    if not isinstance(faction_data, list) or len(faction_data) != len(ids):
        _fail("Некорректный список сторон.")
    factions = {}
    for item in faction_data:
        _mapping(item, "faction")
        try:
            faction = Faction(**item)
        except (TypeError, ValueError) as error:
            raise SaveError(f"Некорректная сторона: {error}") from error
        _id(faction.id)
        _integer(faction.gold, "gold")
        if faction.id not in ids or faction.id in factions or faction.start != board.starts[faction.id]:
            _fail("Стороны и стартовые позиции не согласованы.")
        factions[faction.id] = faction
    state_data = _mapping(document.get("state"), "state")
    order = state_data.get("turn_order")
    if not isinstance(order, list):
        _fail("Некорректная очередь ходов.")
    for who in order:
        _id(who)
    phase = state_data.get("phase")
    if not isinstance(phase, str) or phase not in SAFE_PHASES:
        _fail("Неподдерживаемая фаза игры.")
    events = document.get("events", [])
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        _fail("Некорректный или слишком длинный журнал.")
    decoded_events = [_decode_event(event, ids, n) for event in events]
    try:
        state = GameState(
            board, settings, factions, order,
            current_index=_integer(state_data.get("current_index"), "current_index", 0, len(ids) - 1),
            round_number=_integer(state_data.get("round_number"), "round_number", 1),
            turn_number=_integer(state_data.get("turn_number"), "turn_number", 1),
            revision=_integer(state_data.get("revision"), "revision"),
            events=decoded_events, rng_ai=ai_rng, phase=phase, defer_economy=True)
    except (TypeError, ValueError) as error:
        raise SaveError(f"Некорректное состояние партии: {error}") from error
    if not state.alive_ids:
        _fail("В сохранении не осталось ни одной живой стороны.")
    if len(state.alive_ids) > 1 and state.current_actor not in state.alive_ids:
        _fail("Текущая сторона выбыла; сохранение находится вне безопасной границы хода.")
    extensions = _mapping(document.get("extensions", {}), "extensions")
    if set(extensions) - set(STATE_EXTENSION_FIELDS):
        _fail("Неизвестный раздел расширения состояния.")
    for name, factory in STATE_EXTENSION_FIELDS.items():
        _check_cancelled(cancelled)
        if name == "intel" and _borrowed_extensions is not None and name in _borrowed_extensions:
            # Only _serialize_game supplies this exact source while packing it.
            # The reader never accepts an external shortcut; validate_intel is
            # unchanged and runs on this read-only source in a NEW GameState.
            value = _borrowed_extensions[name]
        else:
            value = _unpack(extensions[name]) if name in extensions else factory()
        if not isinstance(value, factory):
            _fail(f"Неправильный тип раздела {name}.")
        setattr(state, name, value)
    if "turn_phases" not in extensions:
        from .turns import initialize_turn_baseline
        initialize_turn_baseline(state, legacy=True)
    if "logistics_next_ids" not in extensions:
        state.logistics_next_ids = dict.fromkeys(state.factions, 1)
    from .turns import normalize_loaded_turn_fields
    normalize_loaded_turn_fields(state)
    from .orders import normalize_loaded_order_extensions
    normalize_loaded_order_extensions(state)
    if "armies" not in board_data:
        from . import orders as order_module
        migrate = getattr(order_module, "migrate_order_extensions", None)
        if migrate is not None:
            try:
                migrate(state)
            except (TypeError, ValueError, KeyError) as error:
                raise SaveError(f"Не удалось восстановить старые резервы: {error}") from error
    try:
        state.validate_extensions()
    except (TypeError, ValueError, KeyError) as error:
        raise SaveError(f"Некорректные приказы, группы или точки сбора: {error}") from error
    from .statistics import ensure_stats
    ensure_stats(state, loaded=True)
    presentation = _presentation(document.get("presentation", {}))
    sequence = _integer(document.get("autosave_sequence", 0), "autosave_sequence")
    _check_cancelled(cancelled)
    return LoadedGame(state, presentation, sequence)


def _serialize_game(state, presentation=None):
    if not isinstance(state.events, list) or len(state.events) > MAX_EVENTS:
        _fail("Некорректный или слишком длинный журнал.")
    board = state.board
    extensions, borrowed = {}, {}
    for name, factory in STATE_EXTENSION_FIELDS.items():
        value = getattr(state, name, factory())
        canonical = [True] if name == "intel" else None
        extensions[name] = (_pack_intel(value, board.size, canonical) if name == "intel"
                            else _pack(value))
        if canonical is not None and canonical[0]:
            borrowed[name] = value
    document = {
        "format": FORMAT, "save_version": SAVE_VERSION,
        "metadata": _state_metadata(state),
        "settings": asdict(state.settings),
        "board": {
            "size": board.size, "faction_ids": list(board.faction_ids),
            "owner": board.owner, "power": board.power, "terrain": board.terrain,
            "armies": _pack(board.armies), "next_lot_ids": _pack(board.next_lot_ids),
            "starts": [{"faction": who, "cell": cell} for who, cell in board.starts.items()],
            "towers": sorted(board.towers), "world_revision": board.world_revision,
            "repaired_mountains": board.repaired_mountains,
            "balanced_resources": board.balanced_resources,
            "resource_guarantees": _pack(board.resource_guarantees),
        },
        "factions": [asdict(state.factions[who]) for who in board.faction_ids],
        "state": {"turn_order": state.turn_order, "current_index": state.current_index,
                  "round_number": state.round_number, "turn_number": state.turn_number,
                  "revision": state.revision, "phase": state.phase},
        "rng": {"world": board.rng.getstate(), "ai": state.rng_ai.getstate()},
        "events": [_encode_event(event) for event in state.events],
        "extensions": extensions,
        "presentation": _presentation(presentation or {}),
    }
    _decode_document(document, _borrowed_extensions=borrowed)  # Same strict checks, without copying canonical intel twice.
    result = _encode_json(document)
    if len(result.encode("utf-8")) > MAX_BYTES:
        _fail("Сохранение превышает допустимый размер.")
    return result


def dumps_game(state, presentation=None):
    with _acyclic_serialization():
        try:
            return _serialize_game(state, presentation)
        except SaveError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError, UnicodeError) as error:
            raise SaveError(f"Нельзя сохранить некорректное состояние: {error}") from error


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _fail("Повторяющийся ключ JSON.")
        result[key] = value
    return result


def loads_game(text, *, cancelled=None):
    # The profile proved repeated generation-2 scans of acyclic JSON trees.
    # Share the existing nested/thread-safe guard and restore GC exactly.
    with _acyclic_serialization():
        try:
            _check_cancelled(cancelled)
            if not isinstance(text, (str, bytes)) or len(text.encode("utf-8") if isinstance(text, str) else text) > MAX_BYTES:
                _fail("Сохранение слишком велико или имеет неверный тип.")
            document = json.loads(text, object_pairs_hook=_unique_pairs,
                                  parse_constant=lambda value: _fail(f"Недопустимое число {value}."))
            try:
                _check_cancelled(cancelled)
                return _decode_document(document, cancelled=cancelled)
            finally:
                del document
        except SaveError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError, UnicodeError) as error:
            raise SaveError(f"Повреждённое сохранение: {error}") from error


def _atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         prefix=f".{path.name}.", suffix=".tmp",
                                         dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return path


def save_game(path, state, presentation=None):
    return _atomic_write(path, dumps_game(state, presentation))


def load_game(path, *, cancelled=None):
    _check_cancelled(cancelled)
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        _fail("Файл сохранения слишком велик.")
    with path.open("rb") as handle:
        text = handle.read(MAX_BYTES + 1)
    _check_cancelled(cancelled)
    loaded = loads_game(text, cancelled=cancelled)
    return LoadedGame(loaded.state, loaded.presentation, loaded.autosave_sequence, path)



_METADATA_CACHE = {}
_HEADER = re.compile(r'\A\s*\{(?:"autosave_sequence":([0-9]+),)?"format":"tk-strategy-save","save_version":([0-9]+),"metadata":')
_SEQUENCE_HEADER = re.compile(rb'\A\s*\{"autosave_sequence":([0-9]+),')


def _metadata_name(name):
    # Display hints stay small; the real faction name in the world is preserved.
    return name[:255] + "…" if isinstance(name, str) and len(name) > 256 else name


def _state_metadata(state):
    return {"map_size": state.board.size,
            "factions": [{"id": who, "name": _metadata_name(state.factions[who].name),
                          "controller": state.factions[who].controller}
                         for who in state.board.faction_ids],
            "turn_number": state.turn_number, "round_number": state.round_number,
            "rules_version": state.settings.rules_version,
            "generator_version": state.settings.generator_version,
            "save_version": SAVE_VERSION}


def _metadata_fields(value):
    value = _mapping(value, "metadata")
    result = {name: _integer(value.get(name), name, 1) for name in (
        "turn_number", "round_number", "rules_version", "generator_version", "save_version")}
    result["map_size"] = _integer(value.get("map_size"), "map_size", 4, 512)
    factions = value.get("factions")
    if not isinstance(factions, list) or not 2 <= len(factions) <= 8:
        _fail("Некорректный список сторон в описании сохранения.")
    seen, players = set(), []
    for faction in factions:
        faction = _mapping(faction, "metadata faction")
        who, name, controller = _id(faction.get("id")), faction.get("name"), faction.get("controller")
        if who in seen or not isinstance(name, str) or not name.strip() or controller not in {"human", "bot"}:
            _fail("Некорректная сторона в описании сохранения.")
        seen.add(who)
        players.append({"id": who, "name": _metadata_name(name), "controller": controller})
    result.update(factions=players, faction_count=len(players),
                  human_count=sum(item["controller"] == "human" for item in players),
                  bot_count=sum(item["controller"] == "bot" for item in players))
    return result


def save_metadata(path, *, cancelled=None):
    """Lightweight display hints only; loading always validates the entire file.

    Our optional front header avoids decoding a large world just to show a
    catalog. Older/reordered files are parsed once, without GameState restore.
    Cache entries contain small immutable-by-convention metadata only, never
    a loaded party. Selected load paths do not trust this cache.
    """
    _check_cancelled(cancelled)
    path = Path(path)
    status = path.stat()
    if status.st_size > MAX_BYTES:
        _fail("Файл сохранения слишком велик.")
    key, signature = str(path.resolve()), (status.st_mtime_ns, status.st_size)
    cached = _METADATA_CACHE.get(key)
    if cached is not None and cached[0] == signature:
        # Do not let a caller mutate the small metadata cache through a return.
        return _snapshot_plain(cached[1])
    result, sequence = None, 0
    with path.open("rb") as handle:
        prefix = handle.read(16384)
        try:
            text = prefix.decode("utf-8")
            match = _HEADER.match(text)
            if match is not None:
                sequence = _integer(int(match.group(1) or 0), "autosave_sequence")
                version = _integer(int(match.group(2)), "save_version", 1)
                if version not in SUPPORTED_SAVE_VERSIONS:
                    _fail("Неподдерживаемая версия сохранения.")
                value, end = json.JSONDecoder(object_pairs_hook=_unique_pairs).raw_decode(text, match.end())
                if text[end:end + 1] == ",":
                    result = _metadata_fields(value)
        except (SaveError, ValueError, UnicodeError, TypeError, RecursionError, OverflowError):
            result = None
        if result is None:
            handle.seek(0)
            raw = handle.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                _fail("Файл сохранения слишком велик.")
            with _acyclic_serialization():
                try:
                    document = json.loads(raw, object_pairs_hook=_unique_pairs,
                        parse_constant=lambda value: _fail(f"Недопустимое число {value}."))
                    _mapping(document, "save")
                    if document.get("format") != FORMAT or document.get("save_version") not in SUPPORTED_SAVE_VERSIONS:
                        _fail("Это не совместимое сохранение данной игры.")
                    config = GameSettings(**_mapping(document.get("settings"), "settings"))
                    turn = _mapping(document.get("state"), "state")
                    factions = [Faction(**_mapping(item, "faction")) for item in document.get("factions", ())]
                    result = _metadata_fields({"map_size": config.map_size,
                        "factions": [{"id": item.id, "name": item.name, "controller": item.controller} for item in factions],
                        "turn_number": turn.get("turn_number"), "round_number": turn.get("round_number"),
                        "rules_version": config.rules_version,
                        "generator_version": config.generator_version,
                        "save_version": document.get("save_version")})
                    sequence = _integer(document.get("autosave_sequence", 0), "autosave_sequence")
                except SaveError:
                    raise
                except (ValueError, TypeError, KeyError, AttributeError, IndexError, UnicodeError, RecursionError) as error:
                    raise SaveError(f"Повреждено описание сохранения: {error}") from error
                finally:
                    if "document" in locals():
                        del document
    _check_cancelled(cancelled)
    result.update(path=str(path), autosave_sequence=sequence, mtime_ns=status.st_mtime_ns,
                  date=datetime.fromtimestamp(status.st_mtime, timezone.utc).isoformat(),
                  metadata_only=True)
    after = path.stat()
    if signature == (after.st_mtime_ns, after.st_size):
        if len(_METADATA_CACHE) >= 64:
            _METADATA_CACHE.pop(next(iter(_METADATA_CACHE)))
        _METADATA_CACHE[key] = signature, _snapshot_plain(result)
    return result


def _sequence_hint(path):
    """Recognize only our exact first-field prefix; unknown JSON is read fully."""
    with Path(path).open("rb") as handle:
        match = _SEQUENCE_HEADER.match(handle.read(256))
    return _integer(int(match.group(1)), "autosave_sequence") if match is not None else None


class AutoSaveManager:
    def __init__(self, directory, *, slots=3, prefix="autosave"):
        _integer(slots, "slots", 1, 10)
        if not isinstance(prefix, str) or not prefix or not all(char.isalnum() or char in "-_" for char in prefix):
            _fail("Некорректный префикс автосохранений.")
        self.directory, self.slots, self.prefix = Path(directory), slots, prefix
        self.last_loaded_path = None
        self.skipped_paths = ()
        # Only metadata of a fully validated file or our successful atomic
        # write is cached. Never retain entire loaded games between saves.
        self._slot_cache = {}
        self._last_sequence = 0

    @property
    def paths(self):
        return tuple(self.directory / f"{self.prefix}-{index}.json" for index in range(self.slots))

    def _valid(self, *, reuse_cache=False):
        valid, skipped = [], []
        for path in self.paths:
            if not path.exists():
                self._slot_cache.pop(path, None)
                continue
            try:
                status = path.stat()
                signature = status.st_mtime_ns, status.st_size
                cached = self._slot_cache.get(path)
                if reuse_cache and cached is not None and cached[:2] == signature:
                    valid.append((cached[2], status.st_mtime_ns, path, None))
                    continue
                loaded = load_game(path)
                self._last_sequence = max(self._last_sequence, loaded.autosave_sequence)
                after = path.stat()
                if signature == (after.st_mtime_ns, after.st_size):
                    self._slot_cache[path] = (*signature, loaded.autosave_sequence)
                else:
                    self._slot_cache.pop(path, None)
                valid.append((loaded.autosave_sequence, status.st_mtime_ns, path,
                              None if reuse_cache else loaded))
                if reuse_cache:
                    del loaded
            except (SaveError, OSError):
                self._slot_cache.pop(path, None)
                skipped.append(path)
        self.skipped_paths = tuple(skipped)
        return valid

    def save(self, state, presentation=None):
        valid = self._valid(reuse_cache=True)
        sequence = _integer(max(self._last_sequence, max((item[0] for item in valid), default=0)) + 1,
                            "autosave_sequence", 1)
        valid_paths = {item[2] for item in valid}
        target = next((path for path in self.paths if path not in valid_paths),
                      min(valid, key=lambda item: (item[0], item[1]))[2] if valid else self.paths[0])
        text = dumps_game(state, presentation)
        # dumps_game deliberately has no root autosave_sequence. Inserting that
        # single metadata field avoids parsing and encoding a large world twice.
        prefix = '{"autosave_sequence":' + str(sequence) + ','
        if len(text.encode("utf-8")) + len(prefix) - 1 > MAX_BYTES:
            _fail("Автосохранение превышает допустимый размер.")
        _atomic_write(target, prefix + text[1:])
        status = target.stat()
        self._slot_cache[target] = (status.st_mtime_ns, status.st_size, sequence)
        self._last_sequence = sequence
        self.skipped_paths = tuple(path for path in self.skipped_paths if path != target)
        return target

    def load_latest(self, *, cancelled=None):
        candidates, skipped = [], []
        for path in self.paths:
            _check_cancelled(cancelled)
            if not path.exists():
                continue
            try:
                status, loaded = path.stat(), None
                signature = status.st_mtime_ns, status.st_size
                sequence = _sequence_hint(path)
                if sequence is None:
                    # Preserve support for reordered/legacy JSON. A header is
                    # a ranking hint, never a successful validity check.
                    loaded = load_game(path, cancelled=cancelled)
                    sequence = loaded.autosave_sequence
                candidates.append((sequence, signature, path, loaded))
            except (SaveError, OSError):
                skipped.append(path)
        for sequence, signature, path, prepared in sorted(candidates,
                key=lambda item: (item[0], item[1][0]), reverse=True):
            _check_cancelled(cancelled)
            try:
                loaded = prepared if prepared is not None else load_game(path, cancelled=cancelled)
            except (SaveError, OSError):
                skipped.append(path)
                self._slot_cache.pop(path, None)
                continue
            after = path.stat()
            if loaded.autosave_sequence != sequence or signature != (after.st_mtime_ns, after.st_size):
                # Atomic replacement raced with the lightweight ranking read.
                # Fall back to the original full-ring method for this rare case.
                valid = self._valid()
                if not valid:
                    self.last_loaded_path = None
                    return None
                latest = max(valid, key=lambda item: (item[0], item[1]))
                self.last_loaded_path = latest[2]
                return latest[3]
            self._last_sequence = max(self._last_sequence, loaded.autosave_sequence)
            self._slot_cache[path] = (*signature, loaded.autosave_sequence)
            self.last_loaded_path, self.skipped_paths = path, tuple(skipped)
            return loaded
        self.last_loaded_path, self.skipped_paths = None, tuple(skipped)
        return None


def autosave(directory, state, presentation=None):
    return AutoSaveManager(directory).save(state, presentation)


def load_latest_autosave(directory):
    return AutoSaveManager(directory).load_latest()


def _snapshot_plain(value):
    """Copy the documented plain extension containers, never GUI/callbacks."""
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, Mapping):
        return {_snapshot_plain(key): _snapshot_plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_snapshot_plain(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_snapshot_plain(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return type(value)(_snapshot_plain(item) for item in value)
    raise SaveError(f"Недопустимый объект снимка: {type(value).__name__}.")


def snapshot_presentation(presentation):
    return _presentation(presentation)


def snapshot_for_save(state):
    """Detach at an action boundary; encoding/validation/writing may run off-thread.

    Event objects are deeply immutable and safely shared. Everything mutable in
    the authoritative model is copied explicitly; no Tk/runtime/context fields
    are copied, and generic deepcopy never touches MappingProxy event payloads.
    """
    if getattr(state, "_planning_only", False):
        raise SaveError("Нельзя сохранить планирующий клон как настоящую партию.")
    original = state.board
    board = object.__new__(BoardModel)
    for name in ("settings", "size", "mountain_density", "mine_density", "faction_ids",
                 "world_revision", "repaired_mountains", "balanced_resources", "_intel_epoch"):
        setattr(board, name, getattr(original, name))
    for name in ("owner", "power", "terrain"):
        setattr(board, name, [row[:] for row in getattr(original, name)])
    board.territories = {actor: set(cells) for actor, cells in original.territories.items()}
    board.income = dict(original.income)
    board.dirty_cells, board.towers = set(original.dirty_cells), set(original.towers)
    board.starts, board.start_cells = dict(original.starts), dict(original.start_cells)
    board.resource_guarantees = dict(original.resource_guarantees)
    board.generated_ruins = _snapshot_plain(original.generated_ruins)
    board.armies = _snapshot_plain(original.armies)
    board.next_lot_ids = dict(original.next_lot_ids)
    board._troop_totals = dict(original._troop_totals)
    board._owned_path_versions = dict(original._owned_path_versions)
    from .armies import rebuild_index
    rebuild_index(board)
    board._intel_deltas = []
    board.rng = random.Random()
    board.rng.setstate(original.rng.getstate())
    detached = object.__new__(GameState)
    detached.board, detached.settings = board, state.settings
    detached.factions = {actor: replace(faction) for actor, faction in state.factions.items()}
    detached.turn_order = list(state.turn_order)
    for name in ("current_index", "round_number", "turn_number", "revision", "phase"):
        setattr(detached, name, getattr(state, name))
    detached.events = list(state.events)
    detached._logistics_versions = dict(state._logistics_versions)
    detached._hire_versions = dict(state._hire_versions)
    detached.rng_ai = random.Random()
    detached.rng_ai.setstate(state.rng_ai.getstate())
    for name in STATE_EXTENSION_FIELDS:
        if name != "intel":
            setattr(detached, name, _snapshot_plain(getattr(state, name)))
    intel = {}
    for actor, entry in state.intel.items():
        copied = dict(entry)
        copied["cells"] = {
            tuple(cell): {**record, "objects": _snapshot_plain(record["objects"])}
            for cell, record in entry["cells"].items()}
        copied["spies"] = _snapshot_plain(entry["spies"])
        copied["known_starts"] = dict(entry["known_starts"])
        intel[actor] = copied
    detached.intel = intel
    board._pillage, board._ruins = detached.pillage, detached.ruins
    board._buildings, board._capitals = detached.buildings, detached.capitals
    board._supplied, board._cell_incomes, board._income_articles = {}, {}, {}
    board._supply_dirty, board._economy_dirty = set(board.faction_ids), set(board.faction_ids)
    board._supply_rebuilds, board._economy_bound = 0, True
    board._economy_versions, board._economy_knowledge, board._previous_cell_incomes = {}, {}, {}
    detached.bind_economy()
    return detached


dumps = dumps_game
loads = loads_game
