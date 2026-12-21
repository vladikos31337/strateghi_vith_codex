"""Incremental faction knowledge, immutable projections and event-time redaction."""
from __future__ import annotations

from dataclasses import dataclass
import copy
from itertools import count
from types import MappingProxyType

from .events import EventView, freeze
from .settings import BUILDING_TYPES, MINE, MOUNTAIN, NEUTRAL, TERRAIN_TYPES, WATER, terrain_is_passable

UNKNOWN, EXPLORED, VISIBLE = 0, 1, 2
UNKNOWN_TERRAIN = -1
_EPOCHS = count(1)


@dataclass(frozen=True)
class CellView:
    status: int
    owner: str | int | None
    terrain: int
    power: int | None
    income: int | None
    tower: bool
    objects: object
    supplied: bool | None = None
    capital: bool | None = None
    building: str | None = None
    army: tuple | None = None

    status_name = property(lambda self: ("unknown", "explored", "visible")[self.status])


@dataclass(frozen=True)
class FactionView:
    viewer_id: str | int
    size: int
    faction_ids: tuple
    public_alive_ids: tuple
    visibility: tuple
    owner: tuple
    terrain: tuple
    power: tuple
    towers: frozenset
    starts: object
    territories: object
    income: object
    spies: tuple
    turns_started: int
    revision: int
    world_revision: int
    world_id: int
    dirty_cells: frozenset
    plain_income: int
    mine_income: int
    objects: object
    ruins: object
    pillage: object
    unit_type: str
    known_cells: frozenset
    known_mines: frozenset
    buildings: object
    capital: tuple | None
    supplied: frozenset
    cell_incomes: object
    armies: object
    next_lot_id: int
    logistics: object
    logistics_next_id: int
    last_recruit: object
    recruit_usage: object
    upkeep: object

    epoch = property(lambda self: self.world_id)

    def in_bounds(self, cell):
        return (isinstance(cell, (list, tuple)) and len(cell) == 2
                and all(type(value) is int for value in cell)
                and 0 <= cell[0] < self.size and 0 <= cell[1] < self.size)

    def neighbors(self, r, c):
        return [(r + dr, c + dc) for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1))
                if self.is_passable((r + dr, c + dc))]

    def is_passable(self, cell):
        return self.in_bounds(cell) and terrain_is_passable(self.terrain[cell[0]][cell[1]])

    def count_cells(self, who):
        return len(self.territories.get(who, ()))

    def calc_income(self, who):
        return self.income.get(who, 0)

    def is_visible(self, cell):
        return self.in_bounds(cell) and self.visibility[cell[0]][cell[1]] == VISIBLE

    def status(self, cell):
        return self.visibility[cell[0]][cell[1]] if self.in_bounds(cell) else UNKNOWN

    def cell(self, r, c):
        terrain, owner = self.terrain[r][c], self.owner[r][c]
        income = None
        own = (r, c) in self.territories.get(self.viewer_id, ())
        if own:
            income = self.cell_incomes.get((r, c), 0)
        return CellView(self.visibility[r][c], owner, terrain, self.power[r][c], income,
                        (r, c) in self.towers, self.objects.get((r, c), MappingProxyType({})),
                        (r, c) in self.supplied if own else None,
                        (r, c) == self.capital if own else None, self.buildings.get((r, c)),
                        self.armies.get((r, c), ()) if self.visibility[r][c] == VISIBLE else None)

@dataclass(frozen=True)
class KnowledgeContext:
    before_visible: object


def _record(state, actor):
    return state.intel.setdefault(actor, {
        "cells": {}, "spies": [], "turns_started": 0, "last_begin_turn": None,
        "revision": 0, "world_revision": 0, "known_starts": {actor: state.board.starts.get(actor)},
    })


def _area(size, center, radius):
    r, c = center
    for rr in range(max(0, r - radius), min(size, r + radius + 1)):
        for cc in range(max(0, c - radius), min(size, c + radius + 1)):
            yield rr, cc


class _Runtime:
    def __init__(self, state):
        self.board = state.board
        self.intel = state.intel
        self.epoch = next(_EPOCHS)
        self.model_epoch = getattr(state.board, "_intel_epoch", 0)
        self.settings = (state.settings.fog_enabled, state.settings.base_vision_radius,
                         state.settings.tower_radius)
        self.coverage = {actor: [0] * (state.board.size ** 2) for actor in state.factions}
        self.visible = {actor: set() for actor in state.factions}
        self.frozen_visible = {}
        self.visibility_changed = set()
        self.dirty = {actor: set() for actor in state.factions}
        self.observed_dirty = {actor: set() for actor in state.factions}
        self.observed_power = {actor: {} for actor in state.factions}
        self.observed_armies = {actor: {} for actor in state.factions}
        self.allocators = dict(state.board.next_lot_ids)
        self.private_tokens = {actor: _private_token(state, actor) for actor in state.factions}
        self.private_projection_tokens = {}
        self.views = {}
        self.towers = frozenset(state.board.towers)
        self.world_revision = state.board.world_revision
        self.spy_signatures = {}
        state._intel_geometry_builds = getattr(state, "_intel_geometry_builds", 0) + 1
        self.geometry_rebuilds = state._intel_geometry_builds
        self.geometry_updates = 0
        self.projection_builds = 0
        self.economy_versions = dict(state.board._economy_versions)

    def contribute(self, actor, cell, radius, delta):
        n = self.board.size
        values, visible, dirty = self.coverage[actor], self.visible[actor], self.dirty[actor]
        for rr, cc in _area(n, cell, radius):
            index = rr * n + cc
            before = values[index] > 0
            values[index] += delta
            if values[index] < 0:
                raise ValueError("Некорректный счётчик видимости.")
            after = values[index] > 0
            if before != after:
                if after:
                    visible.add((rr, cc))
                else:
                    visible.discard((rr, cc))
                dirty.add((rr, cc))
                self.observed_dirty[actor].add((rr, cc))
                self.visibility_changed.add(actor)
        self.geometry_updates += 1

    def mark(self, actor, cell):
        self.dirty[actor].add(cell)
        self.observed_dirty[actor].add(cell)


def ensure_intel(state):
    return refresh_intel(state)


def refresh_intel(state, *, emit_spotted=False):
    if getattr(state, "_planning_only", False):
        return None
    board, n = state.board, state.board.size
    state.refresh_economy()
    for actor in state.factions:
        entry = _record(state, actor)
        # A defeated requester never begins another turn. Its temporary effects
        # end immediately; their observations remain ordinary explored memory.
        if not board.territories[actor] and entry["spies"]:
            entry["spies"] = []
            entry["revision"] += 1
    runtime = getattr(state, "_intel_runtime", None)
    signature = (state.settings.fog_enabled, state.settings.base_vision_radius, state.settings.tower_radius)
    initial = (runtime is None or runtime.board is not board or runtime.intel is not state.intel
               or runtime.model_epoch != getattr(board, "_intel_epoch", 0) or runtime.settings != signature)
    known_losses = {}
    if initial:
        runtime = state._intel_runtime = _Runtime(state)
        for actor in state.factions:
            if not state.settings.fog_enabled:
                runtime.coverage[actor] = [1] * (n * n)
                runtime.visible[actor] = {(r, c) for r in range(n) for c in range(n)}
            else:
                for cell in board.territories[actor]:
                    runtime.contribute(actor, cell, state.settings.base_vision_radius, 1)
                for cell in board.towers:
                    if board.owner[cell[0]][cell[1]] == actor:
                        runtime.contribute(actor, cell, state.settings.tower_radius, 1)
                for spy in state.intel[actor]["spies"]:
                    runtime.contribute(actor, spy["center"], spy["radius"], 1)
            runtime.dirty[actor].update(state.intel[actor]["cells"])
            runtime.dirty[actor].update(runtime.visible[actor])
            runtime.observed_dirty[actor].update(runtime.dirty[actor])
            runtime.spy_signatures[actor] = tuple((tuple(spy["center"]), spy["radius"], spy["expires_on"])
                                                  for spy in state.intel[actor]["spies"])
            runtime.frozen_visible[actor] = frozenset(runtime.visible[actor])
        runtime.visibility_changed.clear()
        before = {actor: frozenset() for actor in state.factions}
    else:
        before = dict(runtime.frozen_visible)
        for kind, cell, old, new in getattr(board, "_intel_deltas", ()):
            if kind == "owner" and state.settings.fog_enabled:
                if old is not NEUTRAL:
                    known_losses[(old, cell)] = new
                for actor, delta in ((old, -1), (new, 1)):
                    if actor is not NEUTRAL:
                        runtime.contribute(actor, cell, state.settings.base_vision_radius, delta)
                        if cell in runtime.towers:
                            runtime.contribute(actor, cell, state.settings.tower_radius, delta)
            for actor in state.factions:
                if cell in before[actor] or cell in runtime.visible[actor]:
                    runtime.mark(actor, cell)
        new_towers = frozenset(board.towers) if board.world_revision != runtime.world_revision else runtime.towers
        if new_towers != runtime.towers:
            for cell in new_towers ^ runtime.towers:
                owner = board.owner[cell[0]][cell[1]]
                if owner is not NEUTRAL and state.settings.fog_enabled:
                    runtime.contribute(owner, cell, state.settings.tower_radius,
                                       1 if cell in new_towers else -1)
                for actor in state.factions:
                    if cell in runtime.visible[actor] or cell in before[actor]:
                        runtime.mark(actor, cell)
            runtime.towers = new_towers
        for actor in state.factions:
            spies = state.intel[actor]["spies"]
            signature_spies = tuple((tuple(spy["center"]), spy["radius"], spy["expires_on"]) for spy in spies)
            old_spies = runtime.spy_signatures[actor]
            if old_spies != signature_spies:
                if state.settings.fog_enabled:
                    for center, radius, expiry in old_spies:
                        runtime.contribute(actor, center, radius, -1)
                    for center, radius, expiry in signature_spies:
                        runtime.contribute(actor, center, radius, 1)
                runtime.spy_signatures[actor] = signature_spies
                state.intel[actor]["revision"] += 1
            if actor in runtime.visibility_changed:
                runtime.frozen_visible[actor] = frozenset(runtime.visible[actor])
        runtime.visibility_changed.clear()
        runtime.world_revision = board.world_revision
    economic_changed = set()
    private_changed = {actor for actor in state.factions
                       if runtime.private_tokens.get(actor) != _private_token(state, actor)}
    runtime.private_tokens = {actor: _private_token(state, actor) for actor in state.factions}
    allocator_changed = {actor for actor in state.factions
                         if runtime.allocators.get(actor) != board.next_lot_ids.get(actor)}
    runtime.allocators = dict(board.next_lot_ids)
    for actor in state.factions:
        if runtime.economy_versions.get(actor) != board._economy_versions.get(actor):
            economic_changed.add(actor)
            runtime.dirty[actor].update(board.territories[actor])
    runtime.economy_versions = dict(board._economy_versions)
    if hasattr(board, "_intel_deltas"):
        board._intel_deltas.clear()
    spotted = []
    for actor in state.factions:
        entry = state.intel[actor]
        colored = actor in economic_changed
        changed = colored or actor in allocator_changed or actor in private_changed
        for cell in runtime.observed_dirty[actor]:
            r, c = cell
            old = entry["cells"].get(cell)
            before_status = VISIBLE if cell in before[actor] else EXPLORED if old else UNKNOWN
            if cell in runtime.visible[actor]:
                objects = {key: value for key, value in old.get("objects", {}).items()
                           if key not in {"ruin", "pillage", "building"}} if old else {}
                if cell in state.buildings:
                    objects["building"] = state.buildings[cell]
                if cell in state.ruins:
                    objects["ruin"] = copy.deepcopy(state.ruins[cell])
                if cell in state.pillage:
                    objects["pillage"] = {key: state.pillage[cell][key] for key in ("claimed", "remaining")}
                record = {"terrain": board.terrain[r][c], "owner": board.owner[r][c],
                          "tower": cell in board.towers, "objects": objects}
                if record != old:
                    entry["cells"][cell] = record
                    colored = changed = True
                if board.owner[r][c] is not NEUTRAL and board.owner[r][c] != actor:
                    if cell not in before[actor] or not old or old["owner"] != board.owner[r][c]:
                        spotted.append((actor, cell, board.owner[r][c], board.power[r][c]))
                for who, start in board.starts.items():
                    if cell == start and board.owner[r][c] == who:
                        if entry["known_starts"].get(who) != cell:
                            colored = changed = True
                        entry["known_starts"][who] = cell
            elif (actor, cell) in known_losses and old is not None:
                # Owners know that their own sector was lost even when its
                # capture removed the last source of sight. Army strength stays hidden.
                new_owner = known_losses[(actor, cell)]
                if old["owner"] != new_owner:
                    entry["cells"][cell] = {**old, "owner": new_owner}
                    colored = changed = True
            status = VISIBLE if cell in runtime.visible[actor] else EXPLORED if cell in entry["cells"] else UNKNOWN
            if not initial and before_status != status:
                colored = changed = True
            if status == VISIBLE:
                previous_power = runtime.observed_power[actor].get(cell)
                if previous_power is not None and previous_power != board.power[r][c]:
                    changed = True
                runtime.observed_power[actor][cell] = board.power[r][c]
                fingerprint = tuple(tuple(item[field] for field in
                                          (("lot_id", "offset", "count", "type", "xp", "shot_used", "charge_used", "recruit_id")
                                           if board.owner[r][c] == actor else
                                           ("lot_id", "offset", "count", "type", "xp", "shot_used", "charge_used")))
                                    for item in board.armies.get(cell, ()))
                previous_army = runtime.observed_armies[actor].get(cell)
                if previous_army is not None and previous_army != fingerprint:
                    changed = True
                runtime.observed_armies[actor][cell] = fingerprint
            else:
                runtime.observed_power[actor].pop(cell, None)
                runtime.observed_armies[actor].pop(cell, None)
        if changed:
            entry["revision"] += 1
        if colored:
            entry["world_revision"] += 1
        runtime.observed_dirty[actor].clear()
    if emit_spotted and not initial:
        for actor, cell, enemy, power in spotted:
            state.emit("enemy_spotted", actor, cell, {"enemy": enemy, "power": power,
                                                    "turn": state.turn_number, "round": state.round_number})
    return runtime


refresh_visibility = refresh_intel


def begin_action(state, action=None):
    runtime = refresh_intel(state)
    return KnowledgeContext(MappingProxyType(dict(runtime.frozen_visible))) if runtime else None


begin_context = begin_action


def refresh_after_action(state, context=None, *, emit_spotted=True):
    return refresh_intel(state, emit_spotted=emit_spotted)


def add_spy(state, actor, target):
    if (isinstance(actor, bool) or not isinstance(actor, (str, int)) or actor not in state.factions
            or not state.board.in_bounds(target)):
        raise ValueError("Некорректная сторона или область разведки.")
    if getattr(state, "_intel_runtime", None) is None and not getattr(state, "_planning_only", False):
        ensure_intel(state)
    entry = _record(state, actor)
    record = {"center": tuple(target), "radius": state.settings.spy_radius,
              "expires_on": entry["turns_started"] + 1}
    entry["spies"].append(record)
    return dict(record)


def grant_ruin_intel(state, actor, ruin_cell):
    ruin_cell = tuple(ruin_cell)
    record = state.ruins.get(ruin_cell)
    if (actor not in state.factions or not record or record["kind"] != "intel"
            or not record["used"]):
        raise ValueError("Нет полученной награды разведки из этих руин.")
    if getattr(state, "_intel_runtime", None) is None and not getattr(state, "_planning_only", False):
        ensure_intel(state)
    entry = _record(state, actor)
    area = {"center": tuple(record["center"]), "radius": record["radius"],
            "expires_on": entry["turns_started"] + 1, "origin": ruin_cell}
    entry["spies"].append(area)
    return dict(area)


def begin_turn(state, actor):
    if getattr(state, "_planning_only", False):
        return
    if isinstance(actor, bool) or not isinstance(actor, (str, int)) or actor not in state.factions:
        raise ValueError("Неизвестная сторона начала хода.")
    ensure_intel(state)
    entry = _record(state, actor)
    if entry["last_begin_turn"] == state.turn_number:
        return
    entry["last_begin_turn"] = state.turn_number
    entry["turns_started"] += 1
    entry["spies"] = [spy for spy in entry["spies"] if spy["expires_on"] > entry["turns_started"]]
    entry["revision"] += 1
    refresh_intel(state)


def view_for(state, actor):
    if isinstance(actor, bool) or not isinstance(actor, (str, int)) or actor not in state.factions:
        raise ValueError("Неизвестный наблюдатель.")
    runtime = refresh_intel(state)
    if runtime is None:
        raise ValueError("Планирующему клону нельзя повторно открывать карту.")
    entry, n = state.intel[actor], state.board.size
    old = runtime.views.get(actor)
    if old is not None and old.revision == entry["revision"] and old.public_alive_ids == state.alive_ids:
        return old
    dirty = set(runtime.dirty[actor])
    if old is None:
        visibility = [tuple([UNKNOWN] * n) for _ in range(n)]
        owners = [tuple([NEUTRAL] * n) for _ in range(n)]
        terrain = [tuple([UNKNOWN_TERRAIN] * n) for _ in range(n)]
        powers = [tuple([None] * n) for _ in range(n)]
        dirty.update(entry["cells"])
        dirty.update(runtime.visible[actor])
        towers = set()
    else:
        visibility, owners, terrain, powers = (list(rows) for rows in
                                              (old.visibility, old.owner, old.terrain, old.power))
        towers = set(old.towers)
    by_row = {}
    for r, c in dirty:
        by_row.setdefault(r, []).append(c)
    for r, columns in by_row.items():
        status_row, owner_row, terrain_row, power_row = map(list, (visibility[r], owners[r], terrain[r], powers[r]))
        for c in columns:
            cell, remembered = (r, c), entry["cells"].get((r, c))
            visible = cell in runtime.visible[actor]
            status_row[c] = VISIBLE if visible else EXPLORED if remembered else UNKNOWN
            owner_row[c] = remembered["owner"] if remembered else NEUTRAL
            terrain_row[c] = remembered["terrain"] if remembered else UNKNOWN_TERRAIN
            power_row[c] = state.board.power[r][c] if visible else None
            if remembered and remembered["tower"]:
                towers.add(cell)
            else:
                towers.discard(cell)
        visibility[r], owners[r], terrain[r], powers[r] = map(tuple, (status_row, owner_row, terrain_row, power_row))
    if old is not None and old.world_revision == entry["world_revision"]:
        territories, incomes = old.territories, old.income
        objects, ruins, pillage = old.objects, old.ruins, old.pillage
        known_mines = old.known_mines
    else:
        territories = MappingProxyType({actor: frozenset(state.board.territories[actor])})
        incomes = MappingProxyType({actor: state.board.calc_income(actor)})
        objects_data = dict(old.objects) if old else {}
        for cell in dirty:
            known_objects = entry["cells"].get(cell, {}).get("objects", {})
            if known_objects:
                objects_data[cell] = freeze(known_objects)
            else:
                objects_data.pop(cell, None)
        objects = MappingProxyType(objects_data)
        ruins = MappingProxyType({cell: values["ruin"] for cell, values in objects_data.items() if "ruin" in values})
        pillage = MappingProxyType({cell: values["pillage"] for cell, values in objects_data.items() if "pillage" in values})
        mines = set(old.known_mines) if old else set()
        for cell in dirty:
            if entry["cells"].get(cell, {}).get("terrain") == MINE:
                mines.add(cell)
            else:
                mines.discard(cell)
        known_mines = frozenset(mines)
    serial = entry["turns_started"]
    log_key, hire_key = (state._logistics_versions[actor], serial), (state._hire_versions[actor], serial)
    old_private = runtime.private_projection_tokens.get(actor)
    logistics = old.logistics if old is not None and old_private and old_private[0] == log_key else freeze(state.logistics.get(actor, {}))
    if old is not None and old_private and old_private[1] == hire_key:
        last_recruit, usage = old.last_recruit, old.recruit_usage
    else:
        last_recruit = freeze(state.last_recruits.get(actor))
        usage = freeze({origin: reasons for origin, reasons in state.recruit_usage.items() if tuple(origin)[0] == actor})
    from .economy import forecast_upkeep
    view = FactionView(actor, n, tuple(state.board.faction_ids), tuple(state.alive_ids),
                       tuple(visibility), tuple(owners), tuple(terrain), tuple(powers),
                       frozenset(towers), MappingProxyType({who: tuple(cell) for who, cell in entry["known_starts"].items()}),
                       territories, incomes,
                       tuple(freeze(spy) for spy in entry["spies"]), entry["turns_started"],
                       entry["revision"], entry["world_revision"], runtime.epoch, frozenset(dirty),
                       state.settings.plain_income, state.settings.mine_income,
                       objects, ruins, pillage, state.settings.unit_type,
                       old.known_cells if old is not None and old.world_revision == entry["world_revision"]
                       else frozenset(entry["cells"]), known_mines,
                       MappingProxyType({cell: values["building"] for cell, values in objects.items()
                                         if "building" in values}),
                       state.capitals.get(actor), state.supplied_cells(actor),
                       MappingProxyType(dict(state.board._cell_incomes.get(actor, {}))),
                       _project_armies(state, actor, dirty, old, runtime.visible[actor]),
                       state.board.next_lot_ids[actor], logistics, state.logistics_next_ids.get(actor, 1),
                       last_recruit, usage, freeze(forecast_upkeep(state, actor)))
    runtime.views[actor] = view
    runtime.dirty[actor].clear()
    runtime.projection_builds += 1
    runtime.private_projection_tokens[actor] = (log_key, hire_key)
    return view


def _project_armies(state, actor, dirty, old, visible):
    from .armies import army_at
    projected = dict(old.armies) if old is not None else {}
    for cell in dirty:
        if cell in visible and state.board.owner[cell[0]][cell[1]] is not NEUTRAL:
            values = army_at(state.board, cell)
            projected[cell] = values if state.board.owner[cell[0]][cell[1]] == actor else tuple(
                freeze(dict(item, recruit_id=None)) for item in values)
        else:
            projected.pop(cell, None)
    return MappingProxyType(projected)


def _private_token(state, actor):
    return (state._logistics_versions.get(actor, 0), state._hire_versions.get(actor, 0),
            state.factions[actor].gold, state.board.total_troops(actor),
            state.logistics_next_ids.get(actor, 1))


def action_view(state, actor):
    source = getattr(state, "_knowledge_source", None)
    if getattr(state, "_planning_only", False):
        if source is None or source.actor != actor:
            raise ValueError("У планирующего клона нет разрешённого источника знаний.")
        return source
    runtime = getattr(state, "_intel_runtime", None)
    board = state.board
    vision = (state.settings.fog_enabled, state.settings.base_vision_radius, state.settings.tower_radius)
    clean = (runtime is not None and runtime.board is board and runtime.intel is state.intel
             and runtime.model_epoch == board._intel_epoch and runtime.settings == vision
             and runtime.world_revision == board.world_revision
             and not board._intel_deltas and not board._supply_dirty and not board._economy_dirty
             and runtime.towers == frozenset(board.towers)
             and runtime.allocators == board.next_lot_ids
             and runtime.economy_versions == board._economy_versions)
    if clean and any(runtime.private_tokens.get(who) != _private_token(state, who) for who in state.factions):
        clean = False
    if clean:
        for who in state.factions:
            entry = state.intel.get(who)
            if (entry is None or runtime.observed_dirty[who]
                    or not board.territories[who] and entry["spies"]
                    or runtime.spy_signatures.get(who) != tuple(
                        (tuple(spy["center"]), spy["radius"], spy["expires_on"]) for spy in entry["spies"])):
                clean = False
                break
    if clean:
        return view_for(state, actor)
    # Forecasting cold/dirty knowledge must not mutate the persistent journal
    # or consume discoveries before the real action context is established.
    from .persistence import snapshot_for_save
    detached = snapshot_for_save(state)
    return view_for(detached, actor)


def event_views(state, kind, actor, cell, payload, context=None):
    if getattr(state, "_planning_only", False):
        return {who: EventView(kind, actor, cell, payload) for who in state.factions}
    runtime = refresh_intel(state)
    context = context or getattr(state, "_knowledge_context", None)
    before = context.before_visible if context else runtime.frozen_visible
    source = payload.get("source")
    source = tuple(source) if isinstance(source, (tuple, list)) and len(source) == 2 else None
    target = tuple(cell) if cell is not None else None
    private = (kind.startswith("order_") or kind.startswith("rally_") or kind.startswith("logistics_")
               or kind in {"spy", "reward", "enemy_spotted", "attrition", "capital_relocated",
                           "upkeep", "demobilize", "recruit_undo", "undo_recruit", "hire_undo", "refund"})
    views = {}
    for viewer in state.factions:
        own = actor == viewer
        defender = kind in {"attack", "shoot"} and payload.get("defender", payload.get("owner_before")) == viewer
        before_cells, after_cells = before.get(viewer, ()), runtime.frozen_visible[viewer]
        before_target, after_target = target in before_cells, target in after_cells
        before_source = source is not None and source in before_cells
        after_source = source is not None and source in after_cells
        seen_source = before_source or after_source
        seen_target = before_target or after_target
        public = kind in {"turn", "eliminated", "victory"}
        visible = own or defender or public or (not private and seen_target)
        if private and not own:
            visible = False
        if not visible:
            views[viewer] = EventView("hidden")
            continue
        data = dict(payload)
        if not own:
            allowed = {"action", "round", "turn", "captured", "source", "target", "amount",
                       "power_before", "power_after", "owner_before", "owner_after",
                       "source_before", "source_after", "attacker_losses", "defender_losses",
                       "defender", "terrain", "building", "previous", "next", "by"}
            data = {key: value for key, value in data.items() if key in allowed}
            for key in ("gold_before", "gold_after", "cost", "income", "price", "expenses", "balance",
                        "path", "order_id", "expires_on", "center", "radius"):
                data.pop(key, None)
        if not own and not seen_source:
            for key in ("source", "source_before", "source_after", "amount", "attacker_losses"):
                data.pop(key, None)
        if not own and not before_source:
            data.pop("source_before", None)
        if not own and not after_source:
            data.pop("source_after", None)
        if not own and not after_target:
            data.pop("attacker_losses", None)
        if not own and not before_target and not defender:
            for key in ("power_before", "owner_before", "defender_losses"):
                data.pop(key, None)
        if not own and not after_target:
            for key in ("power_after", "owner_after", "power"):
                data.pop(key, None)
        if kind == "attack" and not before_target and not defender:
            for key in ("power_before", "owner_before", "defender_losses", "defender"):
                data.pop(key, None)
            allowed_attack = {"action", "round", "turn", "captured", "source", "target", "amount",
                              "cost", "gold_before", "gold_after", "source_before", "source_after",
                              "attacker_losses", "power_after", "owner_after", "terrain", "building"}
            data = {key: value for key, value in data.items() if key in allowed_attack}
        if kind == "attack" and not after_target:
            for key in ("power_after", "owner_after", "power", "defender_losses"):
                data.pop(key, None)
        if kind == "attack" and not before_target and not after_target:
            data.pop("terrain", None)
            data.pop("building", None)
        if not seen_target and not own and not defender:
            for key in ("target", "terrain", "building", "captured", "defender", "by"):
                data.pop(key, None)
        authorized_cell = target if own or defender or seen_target else None
        views[viewer] = EventView(kind, actor, authorized_cell, data)
    return views


def cache_stats(state):
    runtime = getattr(state, "_intel_runtime", None)
    return {"geometry_rebuilds": runtime.geometry_rebuilds if runtime else 0,
            "geometry_updates": runtime.geometry_updates if runtime else 0,
            "projection_builds": runtime.projection_builds if runtime else 0}


def validate_intel(state):
    for actor, entry in state.intel.items():
        if isinstance(actor, bool) or not isinstance(actor, (str, int)) or actor not in state.factions or not isinstance(entry, dict):
            raise ValueError("Некорректная сторона разведки.")
        required = {"cells", "spies", "turns_started", "last_begin_turn", "revision", "world_revision", "known_starts"}
        if set(entry) != required:
            raise ValueError("Некорректные поля памяти разведки.")
        for field in ("turns_started", "revision", "world_revision"):
            if type(entry[field]) is not int or entry[field] < 0:
                raise ValueError("Некорректный счётчик разведки.")
        if entry["turns_started"] > state.turn_number:
            raise ValueError("Счётчик разведки опережает номер хода.")
        if entry["last_begin_turn"] is not None and (type(entry["last_begin_turn"]) is not int
                                                    or not 1 <= entry["last_begin_turn"] <= state.turn_number):
            raise ValueError("Некорректный ход начала разведки.")
        if not isinstance(entry["cells"], dict) or not isinstance(entry["known_starts"], dict):
            raise ValueError("Некорректная карта памяти разведки.")
        for cell, record in entry["cells"].items():
            if not state.board.in_bounds(cell) or not isinstance(record, dict) or set(record) != {"terrain", "owner", "tower", "objects"}:
                raise ValueError("Некорректная клетка разведки.")
            if type(record["terrain"]) is not int or record["terrain"] not in TERRAIN_TYPES:
                raise ValueError("Некорректная известная местность.")
            if record["owner"] is not NEUTRAL and (isinstance(record["owner"], bool)
                                                   or not isinstance(record["owner"], (str, int))
                                                   or record["owner"] not in state.factions):
                raise ValueError("Неизвестный владелец в памяти разведки.")
            if not isinstance(record["tower"], bool) or not isinstance(record["objects"], dict):
                raise ValueError("Некорректная память объектов.")
            if record["terrain"] in {MOUNTAIN, WATER} and (record["owner"] is not NEUTRAL or record["tower"]):
                raise ValueError("Невозможные владелец или башня на известной горе.")
            if "building" in record["objects"] and (not isinstance(record["objects"]["building"], str)
                                                      or record["objects"]["building"] not in BUILDING_TYPES):
                raise ValueError("Некорректная память здания.")
            if "ruin" in record["objects"]:
                known = record["objects"]["ruin"]
                actual = state.ruins.get(tuple(cell))
                if (not isinstance(known, dict) or set(known) != {"kind", "amount", "center", "radius", "used"}
                        or actual is None or not isinstance(known["used"], bool)
                        or any(known[key] != actual[key] for key in ("kind", "amount", "center", "radius"))
                        or known["used"] and not actual["used"]):
                    raise ValueError("Некорректная память руин.")
            if "pillage" in record["objects"]:
                known = record["objects"]["pillage"]
                actual = state.pillage.get(tuple(cell))
                if (not isinstance(known, dict) or set(known) != {"claimed", "remaining"}
                        or actual is None or known["claimed"] is not True
                        or type(known["remaining"]) is not int
                        or not actual["remaining"] <= known["remaining"] <= state.settings.pillage_turns):
                    raise ValueError("Некорректная память разграбления.")
        for who, cell in entry["known_starts"].items():
            if (isinstance(who, bool) or not isinstance(who, (str, int))
                    or who not in state.factions or not state.board.in_bounds(cell)
                    or tuple(cell) != state.board.starts.get(who)):
                raise ValueError("Некорректная известная стартовая позиция.")
        if entry["known_starts"].get(actor) != state.board.starts.get(actor):
            raise ValueError("Память должна сохранять собственный исходный старт.")
        if not isinstance(entry["spies"], list):
            raise ValueError("Некорректный список разведчиков.")
        for spy in entry["spies"]:
            if (not isinstance(spy, dict) or set(spy) not in ({"center", "radius", "expires_on"},
                                                            {"center", "radius", "expires_on", "origin"})
                    or not state.board.in_bounds(spy["center"]) or type(spy["radius"]) is not int
                    or type(spy["expires_on"]) is not int
                    or spy["expires_on"] != entry["turns_started"] + 1):
                raise ValueError("Некорректная область или срок разведки.")
            if "origin" in spy:
                origin = tuple(spy["origin"]) if state.board.in_bounds(spy["origin"]) else None
                reward = state.ruins.get(origin)
                if (not reward or reward["kind"] != "intel" or not reward["used"]
                        or tuple(spy["center"]) != tuple(reward["center"]) or spy["radius"] != reward["radius"]):
                    raise ValueError("Награда разведки не соответствует руинам.")
            elif spy["radius"] != state.settings.spy_radius:
                raise ValueError("Радиус платной разведки не соответствует настройкам.")
