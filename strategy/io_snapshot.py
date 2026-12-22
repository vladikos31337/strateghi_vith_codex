"""Cooperative authoritative snapshots; mutable data detaches before worker use."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
import random
from time import perf_counter

from .model import BoardModel, GameState, STATE_EXTENSION_FIELDS
from .persistence import SaveError


@dataclass(frozen=True)
class CaptureProgress:
    field: str
    copied_nodes: int


class Copier:
    def __init__(self, budget_seconds):
        self.budget = budget_seconds
        self.deadline = perf_counter() + budget_seconds
        self.nodes = 0
        self.field = "initial"

    def tick(self, amount=1):
        self.nodes += amount
        if self.nodes % 128 < amount and perf_counter() >= self.deadline:
            yield CaptureProgress(self.field, self.nodes)
            self.deadline = perf_counter() + self.budget

    def copy(self, value, depth=0):
        yield from self.tick()
        if depth > 32:
            raise SaveError("Слишком глубокие данные снимка.")
        if value is None or isinstance(value, (str, bool, int, float)):
            return value
        if isinstance(value, Mapping):
            result = {}
            for key, item in value.items():
                copied_key = yield from self.copy(key, depth + 1)
                copied_item = yield from self.copy(item, depth + 1)
                result[copied_key] = copied_item
            return result
        if isinstance(value, (list, tuple, set, frozenset)):
            result = []
            for item in value:
                result.append((yield from self.copy(item, depth + 1)))
            return result if isinstance(value, list) else type(value)(result)
        raise SaveError(f"Недопустимый объект снимка: {type(value).__name__}.")


def iter_capture_for_save(state, *, budget_seconds=.006):
    if not 0 < budget_seconds <= .05:
        raise ValueError("Invalid capture budget")
    if getattr(state, "_planning_only", False):
        raise SaveError("Нельзя сохранять планирующий клон как настоящую партию.")
    copy = Copier(budget_seconds)
    yield CaptureProgress("initial", 0)
    copy.deadline = perf_counter() + budget_seconds
    original = state.board
    board = object.__new__(BoardModel)
    for name in ("settings", "size", "mountain_density", "mine_density", "faction_ids",
                 "world_revision", "repaired_mountains", "balanced_resources", "_intel_epoch"):
        setattr(board, name, getattr(original, name))
    for name in ("owner", "power", "terrain"):
        copy.field = "board." + name
        rows = []
        for row in getattr(original, name):
            rows.append(row[:])
            yield from copy.tick(len(row))
        setattr(board, name, rows)
    for name in ("territories", "income", "dirty_cells", "towers", "starts", "start_cells",
                 "resource_guarantees", "generated_ruins", "armies", "next_lot_ids",
                 "_troop_totals", "_owned_path_versions"):
        copy.field = "board." + name
        setattr(board, name, (yield from copy.copy(getattr(original, name))))
    board._intel_deltas = []
    board.rng = random.Random()
    board.rng.setstate(original.rng.getstate())
    detached = object.__new__(GameState)
    detached.board, detached.settings = board, state.settings
    detached.factions = {actor: replace(faction) for actor, faction in state.factions.items()}
    detached.turn_order = list(state.turn_order)
    for name in ("current_index", "round_number", "turn_number", "revision", "phase"):
        setattr(detached, name, getattr(state, name))
    detached.events = list(state.events)  # Deeply immutable event/view objects.
    detached._logistics_versions = dict(state._logistics_versions)
    detached._hire_versions = dict(state._hire_versions)
    detached.rng_ai = random.Random()
    detached.rng_ai.setstate(state.rng_ai.getstate())
    for name in STATE_EXTENSION_FIELDS:
        copy.field = name
        value = getattr(state, name)
        if name != "intel":
            setattr(detached, name, (yield from copy.copy(value)))
            continue
        intel = {}
        for actor, entry in value.items():
            copied = {}
            for key, item in entry.items():
                if key != "cells":
                    copied[key] = yield from copy.copy(item)
                    continue
                cells = {}
                for cell, record in item.items():
                    # The normal memory schema has three immutable scalar
                    # fields and objects. Avoid a generator for each scalar,
                    # while the fallback still detaches hostile/noncanonical
                    # data for the unchanged strict writer to reject.
                    if (isinstance(record, dict)
                            and set(record) == {"terrain", "owner", "tower", "objects"}
                            and all(record[name] is None or type(record[name]) in (str, bool, int)
                                    for name in ("terrain", "owner", "tower"))):
                        # Coordinate keys and flat object values are immutable;
                        # keep those values without creating generators for
                        # millions of scalar leaves. Every dict is still new.
                        if isinstance(cell, tuple) and len(cell) == 2 and type(cell[0]) is int and type(cell[1]) is int:
                            copied_cell = cell
                        else:
                            copied_cell = yield from copy.copy(cell)
                        objects = record["objects"]
                        if type(objects) is dict and (not objects or all(
                                value is None or type(value) in (str, bool, int, float) for value in objects.values())):
                            objects = objects.copy()
                        else:
                            objects = yield from copy.copy(objects)
                        cells[copied_cell] = {**record, "objects": objects}
                    else:
                        copied_cell = yield from copy.copy(cell)
                        cells[copied_cell] = yield from copy.copy(record)
                    yield from copy.tick()
                copied[key] = cells
            intel[actor] = copied
        detached.intel = intel
    detached._capture_runtime_pending = True
    return detached


def finalize_snapshot(detached):
    """Worker-only, detached state only; no source or Tk reference is accepted."""
    if not getattr(detached, "_capture_runtime_pending", False):
        return detached
    from .armies import rebuild_index
    board = detached.board
    rebuild_index(board)
    board._pillage, board._ruins = detached.pillage, detached.ruins
    board._buildings, board._capitals = detached.buildings, detached.capitals
    board._supplied, board._cell_incomes, board._income_articles = {}, {}, {}
    board._supply_dirty = set(board.faction_ids)
    board._economy_dirty = set(board.faction_ids)
    board._supply_rebuilds, board._economy_bound = 0, True
    board._economy_versions, board._economy_knowledge, board._previous_cell_incomes = {}, {}, {}
    detached.bind_economy()
    detached._capture_runtime_pending = False
    return detached
