"""Compact physical warrior ranges. All reads and selectors are pure."""
from __future__ import annotations

from collections import Counter, OrderedDict
from contextvars import ContextVar
from collections.abc import Mapping

from .events import freeze
from .settings import INFANTRY, UNIT_TYPES

FIELDS = frozenset({"lot_id", "offset", "count", "type", "xp", "shot_used", "charge_used", "recruit_id"})
REF_FIELDS = frozenset({"lot_id", "offset", "count", "type"})


class SelectionError(ValueError):
    pass


def actor_key(actor):
    if type(actor) is int:
        return (0, actor)
    if isinstance(actor, str) and actor:
        return (1, actor)
    raise SelectionError("Некорректный ID происхождения армии.")


def _lot(value):
    if not isinstance(value, (tuple, list)) or len(value) != 2 or type(value[1]) is not int or value[1] < 1:
        raise SelectionError("Некорректный идентификатор партии войск.")
    actor_key(value[0])
    return tuple(value)


def _ref(item):
    if not isinstance(item, Mapping) or not REF_FIELDS <= set(item) or set(item) - FIELDS:
        raise SelectionError("Некорректная ссылка на отряды.")
    lot = _lot(item["lot_id"])
    if (type(item["offset"]) is not int or item["offset"] < 0
            or type(item["count"]) is not int or item["count"] < 1
            or not isinstance(item["type"], str) or item["type"] not in UNIT_TYPES):
        raise SelectionError("Некорректный диапазон или тип отрядов.")
    return dict(lot_id=lot, offset=item["offset"], count=item["count"], type=item["type"])


def segment(item):
    ref = _ref(item)
    if set(item) != FIELDS or type(item["xp"]) is not int or not 0 <= item["xp"] <= 3:
        raise SelectionError("Некорректный опыт группы.")
    if type(item["shot_used"]) is not bool or type(item["charge_used"]) is not bool:
        raise SelectionError("Некорректная готовность группы.")
    origin = None if item["recruit_id"] is None else _lot(item["recruit_id"])
    return dict(ref, xp=item["xp"], shot_used=item["shot_used"], charge_used=item["charge_used"], recruit_id=origin)


def casualty_key(item):
    lot = _lot(item["lot_id"])
    return (item["xp"], UNIT_TYPES.index(item["type"]), actor_key(lot[0]), lot[1], item["offset"])


def selection_key(item):
    # Send the experienced/valuable warriors; leave a cheap rookie garrison.
    lot = _lot(item["lot_id"])
    return (-item["xp"], -UNIT_TYPES.index(item["type"]), actor_key(lot[0]), lot[1], item["offset"])


def count_troops(items):
    return sum(item["count"] for item in items)


def composition(items):
    counts = Counter()
    for item in items:
        counts[item["type"]] += item["count"]
    return dict(counts)


def identity_refs(items):
    if not isinstance(items, (tuple, list)) or any(not isinstance(item, Mapping) for item in items):
        raise SelectionError("Физические отряды должны быть списком диапазонов.")
    return tuple(_ref(item) if set(item) == REF_FIELDS else _ref(segment(item)) for item in items)


def _piece(item, offset, count):
    return dict(item, offset=offset, count=count)


def _disjoint(items):
    grouped = {}
    for item in items:
        key = _lot(item["lot_id"])
        grouped.setdefault(key, []).append((item["offset"], item["offset"] + item["count"]))
    for ranges in grouped.values():
        ranges.sort()
        if any(end > nxt for (_, end), (nxt, _) in zip(ranges, ranges[1:])):
            raise SelectionError("Физические диапазоны войск пересекаются.")


def validate_identity_refs(items):
    refs = identity_refs(items)
    _disjoint(refs)
    return refs


_PLANNING_NORMALIZER = ContextVar("authorized_planning_normalizer", default=None)
_ROW_FIELDS = ("lot_id", "offset", "count", "type", "xp", "shot_used", "charge_used", "recruit_id")


class CompactMemo:
    def __init__(self, *, entries=1024, cohorts=8192):
        self.max_entries, self.max_cohorts = entries, cohorts
        self.values, self.retained_cohorts = OrderedDict(), 0
        self.hits = self.misses = 0

    def clear(self):
        self.values.clear()
        self.retained_cohorts = 0

    def normalize(self, items, calculate, make_key):
        if type(items) not in (tuple, list):
            return calculate(items)
        key = make_key(items)
        if key is None:
            return calculate(items)
        found = self.values.get(key)
        if found is not None:
            self.values.move_to_end(key)
            self.hits += 1
            return [dict(zip(_ROW_FIELDS, row)) for row in found]
        self.misses += 1
        result = calculate(items)  # All strict checks still run on a miss.
        rows = tuple(tuple(item[field] for field in _ROW_FIELDS) for item in result)
        weight = len(key) + len(rows)
        if self.max_entries < 1 or weight > self.max_cohorts:
            return result
        while self.values and (len(self.values) >= self.max_entries
                               or self.retained_cohorts + weight > self.max_cohorts):
            previous, value = self.values.popitem(last=False)
            self.retained_cohorts -= len(previous) + len(value)
        self.values[key] = rows
        self.retained_cohorts += weight
        return result  # It shares no mutable dict/list with the immutable rows.


def iterate_with_normalization(iterator, memo):
    """Preserve every yield and return value; never retain an active UI scope."""
    try:
        while True:
            token = _PLANNING_NORMALIZER.set(memo)
            try:
                try:
                    value = next(iterator)
                except StopIteration as result:
                    return result.value
            finally:
                _PLANNING_NORMALIZER.reset(token)
            yield value
    finally:
        iterator.close()

def compact(items):
    """Normalize with the original strict implementation or a scoped value memo."""
    memo = _PLANNING_NORMALIZER.get()
    return (_compact_uncached(items) if memo is None else
            memo.normalize(items, _compact_uncached, _canonical_read_signature))


def _compact_uncached(items):
    if not isinstance(items, (tuple, list)):
        raise SelectionError("Состав армии должен быть списком групп.")
    values = [segment(item) for item in items]
    _disjoint(values)
    values.sort(key=lambda item: (actor_key(item["lot_id"][0]), item["lot_id"][1], item["offset"]))
    result = []
    for item in values:
        if (result and result[-1]["offset"] + result[-1]["count"] == item["offset"]
                and all(result[-1][key] == item[key] for key in FIELDS - {"offset", "count"})):
            result[-1]["count"] += item["count"]
        else:
            result.append(item)
    return result


def _canonical_read_signature(values):
    """Only scalar canonical cohorts may take the planning read-cache path.

    Include every trait and physical identity, including typed IDs. A direct
    fixture edit is detected even if it did not use a model mutator. Other
    supported Mapping/container shapes keep the original recursive freeze path.
    """
    result = []
    for item in values:
        if type(item) is not dict or item.keys() != FIELDS:
            return None
        lot, recruit = item["lot_id"], item["recruit_id"]
        if (type(lot) is not tuple or len(lot) != 2 or type(lot[0]) not in (str, int)
                or type(lot[1]) is not int
                or recruit is not None and (type(recruit) is not tuple or len(recruit) != 2
                    or type(recruit[0]) not in (str, int) or type(recruit[1]) is not int)
                or type(item["offset"]) is not int or type(item["count"]) is not int
                or type(item["xp"]) is not int or type(item["type"]) is not str
                or type(item["shot_used"]) is not bool or type(item["charge_used"]) is not bool):
            return None
        result.append((type(lot[0]), lot, item["offset"], item["count"], item["type"],
                       item["xp"], item["shot_used"], item["charge_used"],
                       None if recruit is None else (type(recruit[0]), recruit)))
    return tuple(result)


def army_at(board, cell):
    if not board.in_bounds(cell):
        raise SelectionError("Армия находится за пределами карты.")
    values = board.armies.get(tuple(cell), ())
    if board.owner[cell[0]][cell[1]] is not None and count_troops(values) != board.power[cell[0]][cell[1]]:
        raise SelectionError("Состав армии не совпадает с численностью; завершите импорт карты.")
    if getattr(board, "_planning_only", False) is True:
        signature = _canonical_read_signature(values)
        if signature is not None:
            cache = board.__dict__.setdefault("_planning_army_reads", {})
            cached = cache.get(tuple(cell))
            if cached is None or cached[0] != signature:
                cached = signature, tuple(freeze(item) for item in values)
                cache[tuple(cell)] = cached
            return cached[1]
    return tuple(freeze(item) for item in values)


def resolve_troops(board, cell, identity_selection):
    if not isinstance(identity_selection, (tuple, list)) or not identity_selection:
        raise SelectionError("Выбор отрядов должен быть непустым списком диапазонов.")
    current = army_at(board, cell)
    refs = [_ref(item) for item in identity_selection]
    _disjoint(refs)
    result = []
    for ref in refs:
        first, last = ref["offset"], ref["offset"] + ref["count"]
        found = 0
        for item in current:
            if tuple(item["lot_id"]) != ref["lot_id"] or item["type"] != ref["type"]:
                continue
            start, end = max(first, item["offset"]), min(last, item["offset"] + item["count"])
            if start < end:
                result.append(_piece(item, start, end - start))
                found += end - start
        if found != ref["count"]:
            raise SelectionError("Зарезервированные физические отряды потеряны или перемещены.")
    return tuple(compact(result))


def _subtract(items, refs):
    result = []
    for item in items:
        intervals = [(item["offset"], item["offset"] + item["count"])]
        for ref in refs:
            if tuple(ref["lot_id"]) != tuple(item["lot_id"]) or ref["type"] != item["type"]:
                continue
            begin, end = ref["offset"], ref["offset"] + ref["count"]
            next_intervals = []
            for left, right in intervals:
                if left < min(right, begin):
                    next_intervals.append((left, min(right, begin)))
                if max(left, end) < right:
                    next_intervals.append((max(left, end), right))
            intervals = next_intervals
        result.extend(_piece(item, left, right - left) for left, right in intervals)
    return result


def reserved_refs(state, actor, cell, exclude_order_id=None):
    from . import orders
    accessor = getattr(orders, "reserved_troops", None)
    if accessor is not None:
        return tuple(_ref(item) for item in accessor(state, actor, cell, exclude_order_id))
    result = []
    for order in state.orders:
        if (order.get("status") == "active" and order.get("actor") == actor
                and order.get("id") != exclude_order_id
                and tuple(order["path"][order["index"]]) == tuple(cell)):
            if "troops" in order:
                result.extend(order["troops"])
            else:
                free = _subtract(army_at(state.board, cell), result)
                needed = order["amount"]
                for item in sorted(free, key=selection_key):
                    amount = min(item["count"], needed)
                    if amount:
                        result.append(_ref(_piece(item, item["offset"], amount)))
                        needed -= amount
                    if not needed:
                        break
    return tuple(_ref(item) for item in result)


def select_troops(state, actor, cell, amount=None, composition=None, *, selection=None,
                  exclude_order_id=None, leave_garrison=True, allowed_types=None, require_shot_ready=False):
    board = state.board
    if type(actor) not in (str, int) or actor not in state.factions or not board.in_bounds(cell) or board.owner[cell[0]][cell[1]] != actor:
        raise SelectionError("Исходный сектор должен принадлежать стороне.")
    current = army_at(board, cell)
    from . import orders
    certified = (selection is not None and exclude_order_id is not None
                 and orders.authorized_reservation(state, actor, cell, exclude_order_id, selection))
    if certified:
        reservations, free = (), current
        capacity = max(0, board.power[cell[0]][cell[1]]
                       - (state.settings.min_garrison if leave_garrison else 0)
                       - orders.reserved_at(state, actor, cell, exclude_order_id))
    else:
        reservations = reserved_refs(state, actor, cell, exclude_order_id)
        _disjoint(reservations)
        free = _subtract(current, reservations)
        capacity = max(0, count_troops(free) - (state.settings.min_garrison if leave_garrison else 0))
    allowed = set(UNIT_TYPES if allowed_types is None else allowed_types)
    if not allowed <= set(UNIT_TYPES):
        raise SelectionError("Неизвестный допустимый тип войск.")
    eligible = [item for item in free if item["type"] in allowed and not (require_shot_ready and item["shot_used"])]
    requested = None
    if composition is not None:
        if not isinstance(composition, Mapping) or not composition:
            raise SelectionError("Укажите непустой состав отрядов.")
        requested = dict(composition)
        if any(key not in UNIT_TYPES or type(value) is not int or value < 1 for key, value in requested.items()):
            raise SelectionError("Некорректный состав отрядов.")
    if amount is not None and (type(amount) is not int or amount < 1):
        raise SelectionError("Нужно хотя бы одно подразделение.")
    if requested is not None and amount is not None and sum(requested.values()) != amount:
        raise SelectionError("Число и состав отрядов не совпадают.")
    if selection is not None:
        selected = resolve_troops(board, cell, selection)
        available = certified or count_troops(_subtract(selected, reservations)) == count_troops(selected)
        if (not available or any(item["type"] not in allowed or require_shot_ready and item["shot_used"] for item in selected)
                or amount is not None and count_troops(selected) != amount
                or requested is not None and globals()["composition"](selected) != requested):
            raise SelectionError("Выбранные отряды заняты, не готовы или не соответствуют составу.")
    else:
        needed = (sum(requested.values()) if requested is not None else amount
                  if amount is not None else min(capacity, count_troops(eligible)))
        selected, remaining = [], dict(requested) if requested is not None else None
        for item in sorted(eligible, key=selection_key):
            take = min(item["count"], needed if remaining is None else remaining.get(item["type"], 0))
            if take:
                selected.append(_piece(item, item["offset"], take))
                needed -= take
                if remaining is not None:
                    remaining[item["type"]] -= take
            if not needed:
                break
        if needed:
            raise SelectionError("Недостаточно свободных отрядов указанного состава.")
    if not selected or count_troops(selected) > capacity:
        raise SelectionError("В источнике должен остаться гарнизон1 и чужие резервы.")
    return tuple(compact(selected))


def _write(board, cell, values):
    cell = tuple(cell)
    values = compact(values)
    old = board.armies.get(cell, [])
    if old == values:
        return
    if "_planning_army_reads" in board.__dict__:
        board._planning_army_reads.pop(cell, None)
    for lot in {tuple(item["lot_id"]) for item in old}:
        locations = board._lot_index.get(lot, {})
        locations.pop(cell, None)
        if not locations:
            board._lot_index.pop(lot, None)
    for item in values:
        board._lot_index.setdefault(item["lot_id"], {}).setdefault(cell, []).append(
            (item["offset"], item["offset"] + item["count"]))
    if values:
        board.armies[cell] = values
    else:
        board.armies.pop(cell, None)
    old_power, new_power = board.power[cell[0]][cell[1]], count_troops(values)
    owner = board.owner[cell[0]][cell[1]]
    if owner in board._troop_totals:
        board._troop_totals[owner] += new_power - count_troops(old)
    board.power[cell[0]][cell[1]] = new_power
    board._intel_deltas.append(("army", cell, None, None))
    if old_power != new_power:
        board._intel_deltas.append(("power", cell, old_power, new_power))
    board.dirty_cells.add(cell)


def remove_troops(board, cell, segments):
    if isinstance(segments, (tuple, list)) and not segments:
        return ()
    resolved = resolve_troops(board, cell, segments)
    _write(board, cell, _subtract(army_at(board, cell), resolved))
    return resolved


def add_troops(board, cell, segments):
    if not board.is_passable(cell) or board.owner[cell[0]][cell[1]] is None:
        raise SelectionError("Отрядам нужен свой проходимый сектор.")
    incoming = compact(segments)
    for item in incoming:
        actor, seq = item["lot_id"]
        if actor not in board.faction_ids or seq >= board.next_lot_ids[actor]:
            raise SelectionError("Партия войск не выделена локальным счётчиком.")
        begin, end = item["offset"], item["offset"] + item["count"]
        for intervals in board._lot_index.get(item["lot_id"], {}).values():
            if any(begin < right and left < end for left, right in intervals):
                raise SelectionError("Физические отряды уже находятся на карте.")
    _write(board, cell, [*army_at(board, cell), *incoming])
    return tuple(incoming)


def transfer_troops(board, source, target, segments):
    resolved = resolve_troops(board, source, segments)
    if not board.is_passable(target) or board.owner[target[0]][target[1]] != board.owner[source[0]][source[1]]:
        raise SelectionError("Переброска возможна только между своими проходимыми секторами.")
    target_values = compact([*army_at(board, target), *resolved])
    remaining = _subtract(army_at(board, source), resolved)
    _write(board, source, remaining)
    _write(board, target, target_values)
    return resolved


def _birth(board, actor, unit_type, count, provenance=False):
    if unit_type not in UNIT_TYPES or type(count) is not int or count < 1:
        raise SelectionError("Некорректное пополнение.")
    sequence = board.next_lot_ids.get(actor, 1)
    lot = (actor, sequence)
    board.next_lot_ids[actor] = sequence + 1
    return dict(lot_id=lot, offset=0, count=count, type=unit_type, xp=0,
                shot_used=False, charge_used=False, recruit_id=lot if provenance else None)


def add_recruit(state, actor, cell, unit_type=INFANTRY, count=1, *, provenance=True):
    if type(actor) not in (str, int) or actor not in state.factions or not state.board.is_passable(cell) or state.board.owner[cell[0]][cell[1]] != actor:
        raise SelectionError("Пополнение требует принадлежащий стороне сектор.")
    previous = state.board.next_lot_ids[actor]
    item = _birth(state.board, actor, unit_type, count, provenance)
    try:
        add_troops(state.board, cell, [item])
    except Exception:
        state.board.next_lot_ids[actor] = previous
        raise
    return (item,)


def legacy_set_power(board, cell, amount):
    owner = board.owner[cell[0]][cell[1]]
    if owner is None:
        if tuple(cell) in board.armies:
            _write(board, cell, [])
        board.power[cell[0]][cell[1]] = amount
        return
    current = board.armies.get(tuple(cell), ())
    total = count_troops(current)
    if total < amount:
        _write(board, cell, [*current, _birth(board, owner, INFANTRY, amount - total)])
    elif total > amount:
        survivors, _ = split_losses(current, total - amount)
        _write(board, cell, survivors)


def migrate_scalar_armies(board):
    rebuild_index(board)
    for r in range(board.size):
        for c in range(board.size):
            legacy_set_power(board, (r, c), board.power[r][c])


def rebuild_index(board):
    index = {}
    for cell, groups in board.armies.items():
        for item in groups:
            lot = _lot(item["lot_id"])
            index.setdefault(lot, {}).setdefault(tuple(cell), []).append(
                (item["offset"], item["offset"] + item["count"]))
    board._lot_index = index


def _coverage(items):
    groups = {}
    for item in items:
        groups.setdefault((tuple(item["lot_id"]), item["type"]), []).append(
            (item["offset"], item["offset"] + item["count"]))
    result = {}
    for key, intervals in groups.items():
        merged = []
        for left, right in sorted(intervals):
            if merged and merged[-1][1] == left:
                merged[-1] = (merged[-1][0], right)
            else:
                merged.append((left, right))
        result[key] = tuple(merged)
    return result


def split_losses(segments, count):
    values = compact(segments)
    if type(count) is not int or not 0 <= count <= count_troops(values):
        raise SelectionError("Некорректные потери.")
    lost, remaining = [], count
    for item in sorted(values, key=casualty_key):
        take = min(item["count"], remaining)
        if take:
            lost.append(_piece(item, item["offset"], take))
            remaining -= take
    return tuple(compact(_subtract(values, lost))), tuple(compact(lost))


def evolve_segments(segments, xp_delta=0, shot_used=None, charge_used=None):
    if type(xp_delta) is not int or xp_delta < 0 or any(value is not None and type(value) is not bool for value in (shot_used, charge_used)):
        raise SelectionError("Некорректное изменение опыта/готовности.")
    return tuple(compact([dict(item, xp=min(3, item["xp"] + xp_delta),
                              shot_used=item["shot_used"] if shot_used is None else shot_used,
                              charge_used=item["charge_used"] if charge_used is None else charge_used)
                          for item in segments]))


def replace_traits(board, cell, old_refs, transformed):
    current = resolve_troops(board, cell, old_refs)
    replacement = compact(transformed)
    if _coverage(current) != _coverage(replacement):
        raise SelectionError("Изменение признаков не должно менять физических воинов.")
    _write(board, cell, [*_subtract(army_at(board, cell), current), *replacement])
    return tuple(replacement)


def apply_losses(board, cell, count, participants=None):
    if type(count) is int and count == 0:
        return ()
    selected = army_at(board, cell) if participants is None else resolve_troops(board, cell, participants)
    _, lost = split_losses(selected, count)
    remove_troops(board, cell, lost)
    return lost


def mark_used(state, segments, reason):
    if not isinstance(reason, str) or not reason:
        raise SelectionError("Не указана причина использования пополнения.")
    for item in segments:
        origin = item.get("recruit_id")
        if origin is not None:
            used = set(state.recruit_usage.get(tuple(origin), ()))
            changed = reason not in used
            used.add(reason)
            state.recruit_usage[tuple(origin)] = used
            if changed and tuple(origin)[0] in state.factions:
                state.mark_private_changed(tuple(origin)[0], "hire")


def grant_combat_xp(state, survivors, combat_token):
    if state.xp_tokens.get("last") == combat_token:
        return False
    for cell, items in survivors:
        current = resolve_troops(state.board, cell, items)
        replace_traits(state.board, cell, current, evolve_segments(current, xp_delta=1))
    state.xp_tokens["last"] = combat_token
    return True


def reset_readiness(state, actor):
    if type(actor) not in (str, int) or actor not in state.factions:
        raise SelectionError("Неизвестная сторона сброса готовности.")
    if state.readiness_turns.get(actor) == state.turn_number:
        return False
    for cell in tuple(state.board.territories[actor]):
        if not any(item["shot_used"] or item["charge_used"] for item in state.board.armies.get(cell, ())):
            continue
        current = army_at(state.board, cell)
        _write(state.board, cell, evolve_segments(current, shot_used=False, charge_used=False))
    state.readiness_turns[actor] = state.turn_number
    return True


def cleanup_turn_provenance(state, actor):
    if type(actor) not in (str, int) or actor not in state.factions:
        raise SelectionError("Неизвестная сторона очистки найма.")
    state.last_recruits.pop(actor, None)
    state.mark_private_changed(actor, "hire")
    for origin in tuple(state.recruit_usage):
        if tuple(origin)[0] == actor:
            state.recruit_usage.pop(origin)
    for cell, groups in tuple(state.board.armies.items()):
        if any(item["recruit_id"] is not None and tuple(item["recruit_id"])[0] == actor for item in groups):
            cleaned = [dict(item, recruit_id=None) if item["recruit_id"] is not None
                       and tuple(item["recruit_id"])[0] == actor else dict(item) for item in groups]
            _write(state.board, cell, cleaned)


def validate_armies(board):
    if not isinstance(board.armies, dict) or not isinstance(board.next_lot_ids, dict) or set(board.next_lot_ids) != set(board.faction_ids):
        raise SelectionError("Некорректные армии или локальные счётчики.")
    for actor, counter in board.next_lot_ids.items():
        actor_key(actor)
        if type(counter) is not int or counter < 1:
            raise SelectionError("Некорректный счётчик физических групп.")
    all_groups = []
    for cell, groups in board.armies.items():
        if not board.is_passable(cell) or board.owner[cell[0]][cell[1]] is None or not isinstance(groups, list) or not groups:
            raise SelectionError("Армия находится в недопустимом секторе.")
        for item in groups:
            checked = segment(item)
            actor, sequence = checked["lot_id"]
            if actor not in board.faction_ids or sequence >= board.next_lot_ids[actor]:
                raise SelectionError("Партия войск опережает локальный счётчик.")
            if checked["recruit_id"] is not None and checked["recruit_id"] != checked["lot_id"]:
                raise SelectionError("Некорректное происхождение пополнения.")
            if board.settings.rules_version == 1 and (checked["type"] != INFANTRY or checked["xp"] or checked["shot_used"] or checked["charge_used"]):
                raise SelectionError("Правила1 поддерживают только исходную пехоту.")
            all_groups.append(checked)
        if count_troops(groups) != board.power[cell[0]][cell[1]]:
            raise SelectionError("Состав армии и число воинов не совпадают.")
    _disjoint(all_groups)
    for r in range(board.size):
        for c in range(board.size):
            if board.owner[r][c] is not None and count_troops(board.armies.get((r, c), ())) != board.power[r][c]:
                raise SelectionError("В сохранении отсутствует состав занятого сектора.")


def validate_army_extensions(state):
    validate_armies(state.board)
    for actor, token in state.readiness_turns.items():
        actor_key(actor)
        if actor not in state.factions or type(token) is not int or not 1 <= token <= state.turn_number:
            raise SelectionError("Некорректная фаза готовности армии.")
    for origin, reasons in state.recruit_usage.items():
        actor, seq = _lot(origin)
        if (actor not in state.factions or seq >= state.board.next_lot_ids[actor]
                or not isinstance(reasons, (set, frozenset))
                or any(not isinstance(reason, str) or not reason or len(reason) > 100 for reason in reasons)):
            raise SelectionError("Некорректные зависимости пополнения.")
    if set(state.xp_tokens) - {"last"}:
        raise SelectionError("Неизвестная отметка опыта.")
    token = state.xp_tokens.get("last")
    if token is not None and (isinstance(token, bool) or not isinstance(token, (int, str, tuple))):
        raise SelectionError("Некорректная отметка опыта.")
