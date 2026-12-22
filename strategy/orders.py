"""Own-territory fixed-N routes, reservations, groups and recruitment rallies."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from .rules import Action, Rules

ACTIVE = "active"
STATUSES = frozenset({"active", "done", "cancelled", "stopped"})


@dataclass
class OrderResult:
    ok: bool
    reason: str = ""
    code: str = ""
    order: dict | None = None
    events: list = field(default_factory=list)

    def __bool__(self):
        return self.ok


@dataclass
class GroupResult:
    results: list

    @property
    def successful(self):
        return [result for result in self.results if result.ok]

    @property
    def failed(self):
        return [result for result in self.results if not result.ok]

    def __bool__(self):
        return bool(self.successful)


class _OrderIndex:
    """Transient lookup/coverage cache, maintained by every order mutator.

    Reconcile rebuilds it from authoritative dictionaries, including controlled
    fixture edits. It is never serialized or used to repair an army.
    """
    def __init__(self, state):
        self.container, self.length = state.orders, len(state.orders)
        self.by_id, self.cells, self.positions, self.totals, self.coverage = {}, {}, {}, {}, {}
        self.safe, self.conflicts = True, set()
        ranges = {}
        for order in state.orders:
            identifier = order["id"]
            if identifier in self.by_id:
                self.safe = False
                self.conflicts.add(identifier)
            self.by_id[identifier] = order
            if order.get("status") != ACTIVE:
                continue
            self.add(order)
            if "troops" not in order:
                self.safe = False
            for ref in order.get("troops", ()):
                try:
                    key = tuple(ref["lot_id"]), ref["type"]
                    ranges.setdefault(key, []).append((ref["offset"], ref["offset"] + ref["count"], identifier))
                except (KeyError, TypeError):
                    self.safe = False
        for intervals in ranges.values():
            previous_end, previous_id = -1, None
            for begin, end, identifier in sorted(intervals):
                if begin < previous_end:
                    self.safe = False
                    self.conflicts.update((previous_id, identifier))
                if end > previous_end:
                    previous_end, previous_id = end, identifier

    def add(self, order):
        identifier = order["id"]
        self.by_id[identifier] = order
        self.length = len(self.container)
        if order.get("status") != ACTIVE:
            return
        key = order["actor"], current_cell(order)
        self.positions[identifier] = key, order["amount"]
        self.cells.setdefault(key, {})[identifier] = order
        self.totals[key] = self.totals.get(key, 0) + order["amount"]
        self.coverage.pop(key, None)

    def remove(self, identifier):
        old = self.positions.pop(identifier, None)
        if old is None:
            return
        key, amount = old
        self.cells[key].pop(identifier, None)
        self.totals[key] -= amount
        if not self.cells[key]:
            self.cells.pop(key)
            self.totals.pop(key, None)
        self.coverage.pop(key, None)

    def merged(self, key):
        if key not in self.coverage:
            groups = {}
            for order in self.cells.get(key, {}).values():
                for ref in order.get("troops", ()):
                    identity = tuple(ref["lot_id"]), ref["type"]
                    groups.setdefault(identity, []).append((ref["offset"], ref["offset"] + ref["count"]))
            result = []
            for (lot, kind), intervals in groups.items():
                combined = []
                for begin, end in sorted(intervals):
                    if combined and begin <= combined[-1][1]:
                        combined[-1] = combined[-1][0], max(end, combined[-1][1])
                    else:
                        combined.append((begin, end))
                result.extend({"lot_id": lot, "type": kind, "offset": begin, "count": end - begin}
                              for begin, end in combined)
            self.coverage[key] = tuple(result)
        return self.coverage[key]


def _order_index(state, *, rebuild=False):
    cached = getattr(state, "_order_runtime_index", None)
    if rebuild or cached is None or cached.container is not state.orders or cached.length != len(state.orders):
        cached = _OrderIndex(state)
        state._order_runtime_index = cached
    return cached


def _cell(board, value):
    return tuple(value) if board.in_bounds(value) else None


def current_cell(order):
    return tuple(order["path"][order["index"]])


def reserved_at(state, actor, cell, exclude_order_id=None):
    if type(actor) not in (str, int) or actor not in state.factions:
        return 0
    index, key = _order_index(state), (actor, tuple(cell))
    result = index.totals.get(key, 0)
    position = index.positions.get(exclude_order_id)
    return result - position[1] if position is not None and position[0] == key else result


def identity_refs(segments):
    return tuple({"lot_id": tuple(item["lot_id"]), "offset": item["offset"],
                  "count": item["count"], "type": item["type"]} for item in segments)


def _identity_signature(segments):
    return sorted(((tuple(item["lot_id"]), item["offset"], item["count"], item["type"])
                   for item in segments), key=repr)


def reserved_troops(state, actor, cell, exclude_order_id=None):
    """Physical ranges only; XP and readiness are resolved at each real step."""
    if type(actor) not in (str, int) or actor not in state.factions:
        return ()
    index, key = _order_index(state), (actor, tuple(cell))
    if not index.safe:
        return tuple(segment for order in index.cells.get(key, {}).values()
                     if order["id"] != exclude_order_id for segment in order.get("troops", ()))
    excluded = index.by_id.get(exclude_order_id)
    excluded_refs = (excluded.get("troops", ()) if index.positions.get(exclude_order_id, (None,))[0] == key else ())
    result = []
    for ref in index.merged(key):
        pieces = [(ref["offset"], ref["offset"] + ref["count"])]
        for own in excluded_refs:
            if tuple(own["lot_id"]) != tuple(ref["lot_id"]) or own["type"] != ref["type"]:
                continue
            begin, end = own["offset"], own["offset"] + own["count"]
            next_pieces = []
            for left, right in pieces:
                if left < min(right, begin):
                    next_pieces.append((left, min(right, begin)))
                if max(left, end) < right:
                    next_pieces.append((max(left, end), right))
            pieces = next_pieces
        result.extend({**ref, "offset": left, "count": right - left} for left, right in pieces)
    return tuple(result)


def authorized_reservation(state, actor, cell, order_id, selection):
    """Certify an existing exact packet; no selection/substitution is performed."""
    if type(actor) not in (str, int) or actor not in state.factions or type(order_id) is not int or selection is None:
        return False
    index = _order_index(state)
    order = index.by_id.get(order_id)
    if not index.safe or order is None or order.get("status") != ACTIVE:
        return False
    if index.positions.get(order_id, (None,))[0] != (actor, tuple(cell)):
        return False
    try:
        return _identity_signature(selection) == _identity_signature(order.get("troops", ()))
    except (KeyError, TypeError, ValueError):
        return False


def find_route(state, actor, source, target):
    board = state.board
    source, target = _cell(board, source), _cell(board, target)
    if source is None or target is None:
        return None
    if board.owner[source[0]][source[1]] != actor or board.owner[target[0]][target[1]] != actor:
        return None
    parents, queue = {source: None}, deque([source])
    while queue:
        cell = queue.popleft()
        if cell == target:
            path = []
            while cell is not None:
                path.append(cell)
                cell = parents[cell]
            return path[::-1]
        for nxt in board.neighbors(*cell):
            if nxt not in parents and board.owner[nxt[0]][nxt[1]] == actor:
                parents[nxt] = cell
                queue.append(nxt)
    return None


def authorized_order(state, action):
    """Return a matching order, or None; an ID is not a reservation bypass."""
    identifier = action.options.get("order_id")
    if type(identifier) is not int or action.kind != "move":
        return None
    order = _order_index(state).by_id.get(identifier)
    if order is not None:
        if order.get("status") == ACTIVE:
            index, path = order["index"], order["path"]
            if (order["actor"] == action.actor and current_cell(order) == action.source
                    and index + 1 < len(path) and tuple(path[index + 1]) == action.target
                    and type(action.amount) is int and action.amount == order["amount"]):
                if "troops" in order and "selection" in action.options:
                    try:
                        if _identity_signature(action.options["selection"]) != _identity_signature(order["troops"]):
                            return None
                    except (KeyError, TypeError, ValueError):
                        return None
                return order
    return None


def commit_order_move(state, order):
    index = _order_index(state)
    index.remove(order["id"])
    order["index"] += 1
    if order["index"] == len(order["path"]) - 1:
        order["status"], order["reason"] = "done", "Приказ выполнен."
        return [state.emit("order_done", order["actor"], current_cell(order),
                           {"order_id": order["id"], "source": order["source"],
                            "target": order["target"], "amount": order["amount"]})]
    index.add(order)
    return []


class OrdersEngine:
    def __init__(self, state, rules=None):
        self.state = state
        self.rules = rules if rules is not None else Rules(state.settings)

    @property
    def active(self):
        return tuple(order for order in self.state.orders
                     if order.get("status") == ACTIVE and order.get("actor") == self.state.current_actor)

    def available(self, actor, cell):
        if type(actor) not in (str, int) or actor not in self.state.factions:
            return 0
        cell = _cell(self.state.board, cell)
        if cell is None or self.state.board.owner[cell[0]][cell[1]] != actor:
            return 0
        return max(0, self.state.board.power[cell[0]][cell[1]]
                   - self.state.settings.min_garrison - reserved_at(self.state, actor, cell))

    def _actor_reason(self, actor, *, during_begin=False):
        if isinstance(actor, bool) or not isinstance(actor, (str, int)) or actor not in self.state.factions:
            return "Неизвестная сторона."
        if actor != self.state.current_actor:
            return "Сейчас ход другой стороны."
        if actor not in self.state.alive_ids:
            return "Эта сторона выбыла."
        if len(self.state.alive_ids) <= 1:
            return "Партия завершена."
        if self.state.phase == "finished" or self.state.phase == "handoff" and not during_begin:
            return "Сейчас приказы недоступны."
        if not during_begin and hasattr(self.state, "turn_phases"):
            from .turns import pending_turn_phases
            if pending_turn_phases(self.state):
                return "Сначала завершите подготовку хода."
        return ""

    def queue_route(self, actor, source, target, amount=None, *, path=None, composition=None, selection=None, _during_begin=False):
        reason = self._actor_reason(actor, during_begin=_during_begin)
        if reason:
            return OrderResult(False, reason, "wrong_actor")
        source, target = _cell(self.state.board, source), _cell(self.state.board, target)
        if source is None or target is None:
            return OrderResult(False, "Некорректная клетка маршрута.", "invalid_cell")
        if source == target:
            return OrderResult(False, "Армия уже находится в цели.", "already_there")
        if path is not None:
            if not isinstance(path, (tuple, list)) or not 2 <= len(path) <= self.state.board.size ** 2:
                return OrderResult(False, "Некорректный подготовленный маршрут.", "invalid_path")
            path = [_cell(self.state.board, cell) for cell in path]
            if (None in path or len(set(path)) != len(path) or path[0] != source or path[-1] != target
                    or any(self.state.board.owner[r][c] != actor for r, c in path)
                    or any(b not in self.state.board.neighbors(*a) for a, b in zip(path, path[1:]))):
                return OrderResult(False, "Подготовленный маршрут больше не проходим по своим клеткам.", "invalid_path")
        else:
            path = find_route(self.state, actor, source, target)
        if path is None:
            return OrderResult(False, "Нет маршрута по своим клеткам.", "no_route")
        troops = None
        if hasattr(self.state.board, "armies"):
            from .armies import SelectionError, select_troops
            try:
                troops = select_troops(self.state, actor, source, amount, composition, selection=selection)
            except (SelectionError, ValueError) as error:
                return OrderResult(False, str(error), "invalid_amount")
            amount = sum(item["count"] for item in troops)
        else:
            available = self.available(actor, source)
            amount = available if amount is None else amount
            if type(amount) is not int or not 1 <= amount <= available:
                return OrderResult(False, "Не хватает свободных войск; гарнизон1 и резервы должны остаться.", "invalid_amount")
        identifier = max((item.get("id", 0) for item in self.state.orders), default=0) + 1
        order = dict(id=identifier, actor=actor, source=source, target=target,
                     amount=amount, path=path, index=0, status=ACTIVE, reason="")
        if troops is not None:
            order["troops"] = identity_refs(troops)
        index = _order_index(self.state)
        self.state.orders.append(order)
        index.add(order)
        if troops is not None:
            from .armies import mark_used
            mark_used(self.state, troops, "reservation")
            self.rules.mark_dependent_garrison(self.state, actor, source)
        event = self.state.emit("order_issued", actor, source,
                                {"order_id": identifier, "source": source, "target": target,
                                 "amount": amount, "path": path})
        return OrderResult(True, order=order, events=[event])

    issue = queue_route

    def _stop(self, order, reason, *, cancelled=False):
        _order_index(self.state).remove(order["id"])
        order["status"] = "cancelled" if cancelled else "stopped"
        order["reason"] = reason
        event = self.state.emit("order_cancelled" if cancelled else "order_stopped",
                                order["actor"], current_cell(order),
                                {"order_id": order["id"], "source": order["source"],
                                 "target": order["target"], "amount": order["amount"],
                                 "reason": reason})
        return OrderResult(cancelled, reason, order["status"], order, [event])

    def cancel(self, order_id, actor=None):
        if type(order_id) is not int:
            return OrderResult(False, "Некорректный ID приказа.", "not_found")
        actor = self.state.current_actor if actor is None else actor
        if type(actor) not in (str, int) or actor not in self.state.factions:
            return OrderResult(False, "Неизвестная сторона.", "wrong_actor")
        for order in self.state.orders:
            if order.get("id") == order_id and order.get("status") == ACTIVE:
                if actor != self.state.current_actor or actor != order["actor"]:
                    return OrderResult(False, "Нельзя отменить чужой приказ.", "wrong_actor")
                return self._stop(order, "Приказ отменён; войска остались на месте.", cancelled=True)
        return OrderResult(False, "Активный приказ не найден.", "not_found")

    def _all_active_packets_valid(self, index):
        """Certify disjoint packet ranges once per occupied army, without mutation."""
        if not index.safe or len(self.state.alive_ids) <= 1:
            return False
        from .armies import resolve_troops
        board, alive = self.state.board, self.state.alive_ids
        try:
            for key, packets in index.cells.items():
                actor, cell = key
                if actor not in alive or board.owner[cell[0]][cell[1]] != actor:
                    return False
                total = index.totals[key]
                if total > board.power[cell[0]][cell[1]] - self.state.settings.min_garrison:
                    return False
                # Totals alone would miss two packets whose amounts were swapped.
                for order in packets.values():
                    if sum(ref["count"] for ref in order.get("troops", ())) != order["amount"]:
                        return False
                resolved = resolve_troops(board, cell, index.merged(key))
                if sum(item["count"] for item in resolved) != total:
                    return False
        except (ValueError, KeyError, TypeError, IndexError):
            return False
        return True

    def reconcile(self):
        """Release impossible reserves after capture/casualties, without moving."""
        index = _order_index(self.state, rebuild=True)
        if self._all_active_packets_valid(index):
            return []
        results, occupied = [], {}
        for order in self.state.orders:
            if order.get("status") != ACTIVE:
                continue
            if order["id"] in index.conflicts:
                results.append(self._stop(order, "Одни физические воины указаны в нескольких резервах."))
                continue
            actor, cell = order["actor"], current_cell(order)
            if len(self.state.alive_ids) <= 1:
                results.append(self._stop(order, "Партия завершена."))
                continue
            if actor not in self.state.alive_ids or self.state.board.owner[cell[0]][cell[1]] != actor:
                results.append(self._stop(order, "Исходная армия или её территория потеряна."))
                continue
            if hasattr(self.state.board, "armies"):
                from .armies import resolve_troops
                try:
                    resolved = resolve_troops(self.state.board, cell, order.get("troops", ()))
                    if sum(item["count"] for item in resolved) != order["amount"]:
                        raise ValueError("Fixed identities missing")
                except ValueError:
                    results.append(self._stop(order, "Потеряны конкретные воины приказа; замена другими не допускается."))
                    continue
            key = actor, cell
            power = self.state.board.power[cell[0]][cell[1]] - self.state.settings.min_garrison
            occupied[key] = occupied.get(key, 0) + order["amount"]
            if occupied[key] > power:
                occupied[key] -= order["amount"]
                results.append(self._stop(order, "После потерь недостаточно войск для фиксированного приказа."))
        if not index.safe:
            _order_index(self.state, rebuild=True)
        return results

    def step(self, order_id=None, *, order_ids=None):
        if order_id is not None and order_ids is not None:
            raise ValueError("Задайте один ID или набор ID приказов.")
        if order_ids is not None:
            selected = set(order_ids)
            if any(type(identifier) is not int or identifier < 1 for identifier in selected):
                raise ValueError("ID приказов должны быть положительными целыми.")
        else:
            selected = {order_id} if order_id is not None else None
        results = self.reconcile()
        for order in self.active:
            if selected is not None and order["id"] not in selected:
                continue
            if self.state.board.owner[current_cell(order)[0]][current_cell(order)[1]] != order["actor"]:
                results.append(self._stop(order, "Текущая клетка потеряна."))
                continue
            source, target = current_cell(order), tuple(order["path"][order["index"] + 1])
            action = Action("move", order["actor"], source=source, target=target,
                            amount=order["amount"], options={"order_id": order["id"],
                                **({"selection": order["troops"]} if "troops" in order else {})})
            result = self.rules.apply(self.state, action)
            results.append(result if result.ok else self._stop(order, result.reason))
        return results

    def drain(self, max_steps=None):
        bound = sum(len(order["path"]) - 1 - order["index"] for order in self.active)
        if max_steps is not None:
            if type(max_steps) is not int or max_steps < 0:
                raise ValueError("max_steps должен быть неотрицательным целым.")
            bound = min(bound, max_steps)
        results = []
        for _ in range(bound):
            if not self.active:
                break
            results.extend(self.step())
        return results

    def batch_group(self, actor, sources, target, amount=None, *, composition=None):
        results, seen = [], set()
        for raw_source in sources:
            source = _cell(self.state.board, raw_source)
            if source is None:
                results.append(OrderResult(False, "Некорректная клетка группы.", "invalid_cell"))
            elif source in seen:
                results.append(OrderResult(False, "Источник повторяется в группе.", "duplicate_source"))
            else:
                seen.add(source)
                results.append(self.queue_route(actor, source, target, amount, composition=composition))
        return GroupResult(results)

    def save_group(self, actor, name, sources):
        reason = self._actor_reason(actor)
        if reason:
            return OrderResult(False, reason, "wrong_actor")
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            return OrderResult(False, "Задайте имя группы до80 символов.", "invalid_name")
        cells = [_cell(self.state.board, cell) for cell in sources]
        if not cells or None in cells or len(set(cells)) != len(cells):
            return OrderResult(False, "Нужны разные клетки своей группы.", "invalid_sources")
        if any(self.state.board.owner[r][c] != actor for r, c in cells):
            return OrderResult(False, "В группу входят чужие клетки.", "not_owned")
        self.state.groups.setdefault(actor, {})[name] = cells
        self.state.touch()
        return OrderResult(True)

    def delete_group(self, actor, name):
        if type(actor) not in (str, int) or actor not in self.state.factions or actor != self.state.current_actor or name not in self.state.groups.get(actor, {}):
            return OrderResult(False, "Группа не найдена или принадлежит другой стороне.", "not_found")
        del self.state.groups[actor][name]
        self.state.touch()
        return OrderResult(True)

    def issue_group(self, actor, name, target, amount=None, *, composition=None):
        sources = self.state.groups.get(actor, {}).get(name)
        if sources is None:
            return GroupResult([OrderResult(False, "Группа не найдена.", "not_found")])
        return self.batch_group(actor, sources, target, amount, composition=composition)

    def set_rally(self, actor, source, target):
        reason = self._actor_reason(actor)
        if reason:
            return OrderResult(False, reason, "wrong_actor")
        source, target = _cell(self.state.board, source), _cell(self.state.board, target)
        if source is None or target is None or source == target or find_route(self.state, actor, source, target) is None:
            return OrderResult(False, "Точка сбора требует маршрут по своим клеткам.", "no_route")
        self.state.rallies.setdefault(actor, {})[source] = target
        event = self.state.emit("rally_changed", actor, source, {"source": source, "target": target})
        return OrderResult(True, events=[event])

    def cancel_rally(self, actor, source):
        source = _cell(self.state.board, source)
        if type(actor) not in (str, int) or actor not in self.state.factions or actor != self.state.current_actor or source not in self.state.rallies.get(actor, {}):
            return OrderResult(False, "Точка сбора не найдена.", "not_found")
        del self.state.rallies[actor][source]
        event = self.state.emit("rally_cancelled", actor, source, {"source": source})
        return OrderResult(True, events=[event])

    def validate_logistics(self, actor, source, target=None, reserve=None, *, enabled=True, operation="set"):
        reason = self._actor_reason(actor)
        if reason:
            return OrderResult(False, reason, "wrong_actor")
        if self.state.settings.rules_version < 2:
            return OrderResult(False, "Постоянные маршруты недоступны в старых правилах.", "unsupported_rules")
        source = _cell(self.state.board, source)
        existing = getattr(self.state, "logistics", {}).get(actor, {}).get(source)
        if source is None or operation != "set" and existing is None:
            return OrderResult(False, "Маршрут не найден.", "not_found")
        if operation == "cancel" or operation == "pause" and not enabled:
            return OrderResult(True, order=existing)
        if type(enabled) is not bool:
            return OrderResult(False, "Выберите включённое или приостановленное состояние.", "invalid_enabled")
        target = _cell(self.state.board, target if operation == "set" else existing["target"])
        if target is None or source == target:
            return OrderResult(False, "Нужны разные клетки начала и цели.", "invalid_target")
        reserve = existing["reserve"] if operation == "pause" else ({} if reserve is None else reserve)
        from .settings import UNIT_TYPES
        if (not isinstance(reserve, dict) or any(kind not in UNIT_TYPES or type(count) is not int or count < 0
                                                for kind, count in reserve.items())):
            return OrderResult(False, "Резерв задаётся неотрицательным числом воинов каждого класса.", "invalid_reserve")
        reserve = {kind: count for kind, count in reserve.items() if count}
        if enabled and find_route(self.state, actor, source, target) is None:
            return OrderResult(False, "Нет проходимого пути по своим клеткам.", "no_route")
        graph = {tuple(cell): tuple(item["target"]) for cell, item in
                 getattr(self.state, "logistics", {}).get(actor, {}).items() if item["enabled"]}
        if enabled:
            graph[source] = target
        else:
            graph.pop(source, None)
        done = set()
        for origin in graph:
            seen, cell = set(), origin
            while cell in graph and cell not in done:
                if cell in seen:
                    return OrderResult(False, "Цикл постоянных маршрутов запрещён.", "cycle")
                seen.add(cell)
                cell = graph[cell]
            done.update(seen)
        return OrderResult(True, order={"source": source, "target": target, "reserve": reserve, "enabled": enabled})

    def set_logistics(self, actor, source, target, reserve=None, *, enabled=True):
        validated = self.validate_logistics(actor, source, target, reserve, enabled=enabled)
        if not validated.ok:
            return validated
        data = validated.order
        source = data["source"]
        directives = self.state.logistics.setdefault(actor, {})
        old = directives.get(source)
        identifier = old["id"] if old else self.state.logistics_next_ids.get(actor, 1)
        if old is None:
            self.state.logistics_next_ids[actor] = identifier + 1
        directive = {"id": identifier, "target": data["target"], "reserve": data["reserve"],
                     "enabled": enabled, "reason": "" if enabled else "Приостановлен.",
                     "last_dispatch_turn": old["last_dispatch_turn"] if old else 0}
        directives[source] = directive
        event = self.state.emit("logistics_changed", actor, source,
                                 {"directive_id": identifier, "target": data["target"], "reserve": data["reserve"], "enabled": enabled})
        return OrderResult(True, order=directive, events=[event])

    def pause_logistics(self, actor, source, paused=True):
        if type(paused) is not bool:
            return OrderResult(False, "Некорректное состояние паузы.", "invalid_enabled")
        checked = self.validate_logistics(actor, source, enabled=not paused, operation="pause")
        if not checked.ok:
            return checked
        source = tuple(source)
        directive = self.state.logistics[actor][source]
        directive["enabled"], directive["reason"] = not paused, "Приостановлен." if paused else ""
        event = self.state.emit("logistics_paused", actor, source,
                                 {"directive_id": directive["id"], "paused": paused})
        return OrderResult(True, order=directive, events=[event])

    def cancel_logistics(self, actor, source):
        checked = self.validate_logistics(actor, source, operation="cancel")
        if not checked.ok:
            return checked
        source = tuple(source)
        directive = self.state.logistics[actor].pop(source)
        event = self.state.emit("logistics_cancelled", actor, source, {"directive_id": directive["id"]})
        return OrderResult(True, order=directive, events=[event])


def prepare_logistics(state, actor):
    """Pure ALL-source snapshot; no reservation, event, move or used marker."""
    from .armies import composition, select_troops
    entries = []
    for source, directive in sorted(getattr(state, "logistics", {}).get(actor, {}).items(), key=lambda item: item[1]["id"]):
        if not directive["enabled"]:
            continue
        source, target = tuple(source), tuple(directive["target"])
        entry = {"id": directive["id"], "source": source, "target": target, "amount": 0,
                 "troops": (), "path": [], "reason": "", "status": "prepared", "order_id": None}
        path = find_route(state, actor, source, target)
        if path is None:
            entry.update(status="blocked", reason="Нет пути по своим клеткам; маршрут приостановлен.")
        else:
            try:
                free = select_troops(state, actor, source, leave_garrison=False)
                counts = composition(free)
                send = {kind: max(0, count - directive["reserve"].get(kind, 0)) for kind, count in counts.items()}
                send = {kind: count for kind, count in send.items() if count}
                amount = min(sum(send.values()), sum(counts.values()) - state.settings.min_garrison)
                if amount > 0:
                    troops = select_troops(state, actor, source, amount,
                                          send if sum(send.values()) == amount else None)
                    entry.update(amount=amount, troops=identity_refs(troops), path=path)
                else:
                    entry.update(status="idle", reason="Нет свободного избытка сверх резерва и гарнизона.")
            except ValueError as error:
                entry.update(status="idle", reason=str(error))
        entries.append(entry)
    return {"turn": state.turn_number, "actor": actor, "entries": entries, "cursor": 0}


def issue_prepared_logistics(state, actor, prepared, limit=None):
    """Issue from one persisted initial snapshot; never advance a route here."""
    if prepared["turn"] != state.turn_number or prepared["actor"] != actor or state.current_actor != actor:
        raise ValueError("Снимок постоянных маршрутов не относится к текущему ходу.")
    results, issued = [], 0
    engine = OrdersEngine(state)
    while prepared["cursor"] < len(prepared["entries"]) and (limit is None or issued < limit):
        entry = prepared["entries"][prepared["cursor"]]
        directive = state.logistics.get(actor, {}).get(tuple(entry["source"]))
        if directive is not None and directive["id"] == entry["id"] and directive["last_dispatch_turn"] != state.turn_number:
            if entry["status"] == "prepared" and entry["amount"]:
                result = engine.queue_route(actor, entry["source"], entry["target"], entry["amount"],
                                             path=entry["path"], selection=entry["troops"], _during_begin=True)
                results.append(result)
                if result.ok:
                    result.order.update(logistics_id=entry["id"], logistics_turn=state.turn_number)
                    entry.update(status="issued", order_id=result.order["id"])
                    directive["reason"] = ""
                else:
                    entry.update(status="blocked", reason=result.reason)
            if entry["status"] == "blocked":
                directive.update(enabled=False, reason=entry["reason"])
                state.emit("logistics_blocked", actor, entry["source"],
                           {"directive_id": entry["id"], "target": entry["target"], "reason": entry["reason"]})
            directive["last_dispatch_turn"] = state.turn_number
        prepared["cursor"] += 1
        issued += 1
    if issued and hasattr(state, "mark_private_changed"):
        state.mark_private_changed(actor, "logistics")
    return results


def dispatch_recruit(state, actor, source, amount=1, *, troops=None):
    target = state.rallies.get(actor, {}).get(source)
    if target is None:
        return []
    result = OrdersEngine(state).queue_route(actor, source, target, amount=amount, selection=troops)
    if result.ok:
        return result.events
    return [state.emit("order_stopped", actor, source,
                       {"source": source, "target": target, "amount": amount,
                        "reason": result.reason, "rally": True})]


def migrate_order_extensions(state):
    """One explicit legacy-reader boundary; no commands, births or events."""
    from .armies import select_troops
    for order in state.orders:
        if "troops" in order:
            continue
        order["troops"] = ()
        if order.get("status") != ACTIVE:
            continue
        try:
            troops = select_troops(state, order["actor"], current_cell(order), order["amount"],
                                   exclude_order_id=order["id"])
            order["troops"] = identity_refs(troops)
        except ValueError:
            order["status"] = "stopped"
            order["reason"] = "Старый приказ остановлен: исходные войска недоступны."
    state.__dict__.pop("_order_runtime_index", None)


def normalize_loaded_order_extensions(state):
    """Canonical coordinate aliases on a detached loaded candidate only.

    JSON list/tuple cell aliases denote the same cell. Preserve the surrounding
    containers and all physical references; malformed values remain for strict
    validation. Live validation and gameplay never call this normalizer.
    """
    def coordinate(value):
        return tuple(value) if state.board.in_bounds(value) else value

    def references(values):
        if isinstance(values, (tuple, list)):
            for ref in values:
                if isinstance(ref, dict) and isinstance(ref.get("lot_id"), list):
                    ref["lot_id"] = tuple(ref["lot_id"])

    if isinstance(state.orders, list):
        for order in state.orders:
            if not isinstance(order, dict):
                continue
            for key in ("source", "target"):
                if key in order:
                    order[key] = coordinate(order[key])
            if isinstance(order.get("path"), list):
                order["path"] = [coordinate(value) for value in order["path"]]
            references(order.get("troops"))
    if isinstance(state.groups, dict):
        for groups in state.groups.values():
            if not isinstance(groups, dict):
                continue
            for name, sources in groups.items():
                if isinstance(sources, (list, tuple, set, frozenset)):
                    groups[name] = type(sources)(coordinate(value) for value in sources)
    for directives in getattr(state, "logistics", {}).values():
        if isinstance(directives, dict):
            for directive in directives.values():
                if isinstance(directive, dict) and "target" in directive:
                    directive["target"] = coordinate(directive["target"])
    for receipt in getattr(state, "last_recruits", {}).values():
        if isinstance(receipt, dict):
            if "cell" in receipt:
                receipt["cell"] = coordinate(receipt["cell"])
            references(receipt.get("troops"))
    for record in getattr(state, "turn_phases", {}).values():
        receipts = record.get("receipts", {}) if isinstance(record, dict) else {}
        if not isinstance(receipts, dict):
            continue
        prepared = receipts.get("dispatch_prepared", {})
        for entry in prepared.get("entries", ()) if isinstance(prepared, dict) else ():
            if not isinstance(entry, dict):
                continue
            for key in ("source", "target"):
                if key in entry:
                    entry[key] = coordinate(entry[key])
            if isinstance(entry.get("path"), list):
                entry["path"] = [coordinate(value) for value in entry["path"]]
            references(entry.get("troops"))
        upkeep = receipts.get("upkeep", {})
        for removed in upkeep.get("removed", ()) if isinstance(upkeep, dict) else ():
            if isinstance(removed, dict):
                if "cell" in removed:
                    removed["cell"] = coordinate(removed["cell"])
                references(removed.get("troops"))
    state.__dict__.pop("_order_runtime_index", None)


def validate_order_extensions(state):
    """Validate persisted orders/reserves without executing or repairing them."""
    identifiers = set()
    reservations = {}
    required = {"id", "actor", "source", "target", "amount", "path", "index", "status", "reason"}
    for order in state.orders:
        if not isinstance(order, dict) or not required <= set(order) or set(order) - required - {"troops", "logistics_id", "logistics_turn"}:
            raise ValueError("Неполная или неизвестная структура приказа.")
        identifier, actor = order["id"], order["actor"]
        if type(identifier) is not int or identifier < 1 or identifier in identifiers:
            raise ValueError("Некорректный или повторяющийся ID приказа.")
        identifiers.add(identifier)
        if isinstance(actor, bool) or not isinstance(actor, (str, int)) or actor not in state.factions:
            raise ValueError("Неизвестная сторона приказа.")
        if type(order["amount"]) is not int or order["amount"] < 1:
            raise ValueError("Некорректное фиксированное число войск.")
        for field in ("logistics_id", "logistics_turn"):
            if field in order and (type(order[field]) is not int or order[field] < 1
                                  or field == "logistics_turn" and order[field] > state.turn_number):
                raise ValueError("Некорректная связь с постоянным маршрутом.")
        path = order["path"]
        if not isinstance(path, list) or not 2 <= len(path) <= state.board.size ** 2:
            raise ValueError("Некорректный путь приказа.")
        cells = [_cell(state.board, cell) for cell in path]
        if None in cells or len(set(cells)) != len(cells):
            raise ValueError("Маршрут содержит некорректные клетки или цикл.")
        if _cell(state.board, order["source"]) != cells[0] or _cell(state.board, order["target"]) != cells[-1]:
            raise ValueError("Начало и конец не совпадают с маршрутом.")
        if any(abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1 for a, b in zip(cells, cells[1:])):
            raise ValueError("В маршруте есть несоседние клетки.")
        if type(order["index"]) is not int or not 0 <= order["index"] < len(path):
            raise ValueError("Некорректная текущая позиция приказа.")
        if not isinstance(order["status"], str) or order["status"] not in STATUSES or not isinstance(order["reason"], str):
            raise ValueError("Некорректный статус приказа.")
        if order["status"] == "done" and order["index"] != len(path) - 1:
            raise ValueError("Выполненный приказ не достиг цели.")
        troops = order.get("troops")
        if hasattr(state.board, "armies") and troops is None:
            raise ValueError("Современный приказ должен содержать точные ссылки на воинов.")
        if troops is not None:
            if not isinstance(troops, (tuple, list)):
                raise ValueError("Некорректный состав приказа.")
            amount = 0
            local = {}
            for ref in troops:
                if not isinstance(ref, dict) or set(ref) != {"lot_id", "offset", "count", "type"}:
                    raise ValueError("Некорректная точная ссылка приказа.")
                lot = ref["lot_id"]
                if (not isinstance(lot, (list, tuple)) or len(lot) != 2 or type(lot[0]) not in (str, int)
                        or lot[0] not in state.factions or type(lot[1]) is not int or lot[1] < 0
                        or type(ref["offset"]) is not int or ref["offset"] < 0
                        or type(ref["count"]) is not int or ref["count"] < 1
                        or ref["type"] not in {"infantry", "cavalry", "archer", "artillery"}):
                    raise ValueError("Некорректный диапазон воинов приказа.")
                amount += ref["count"]
                key, interval = (tuple(lot), ref["type"]), (ref["offset"], ref["offset"] + ref["count"])
                for start, end in local.get(key, ()):
                    if start < interval[1] and interval[0] < end:
                        raise ValueError("Воины повторяются внутри приказа.")
                local.setdefault(key, []).append(interval)
                if order["status"] == ACTIVE:
                    for start, end in reservations.get(key, ()):
                        if start < interval[1] and interval[0] < end:
                            raise ValueError("Одни воины зарезервированы несколькими приказами.")
                    reservations.setdefault(key, []).append(interval)
            if (order["status"] == ACTIVE or troops) and amount != order["amount"]:
                raise ValueError("Фиксированное число не совпадает с составом приказа.")
        if order["status"] == ACTIVE:
            if order["index"] == len(path) - 1:
                raise ValueError("Активный приказ уже находится в цели.")
            cell = cells[order["index"]]
            # A battle may have invalidated this reservation just before saving.
            # The next engine step stops it without sending or recreating troops.
    for actor, groups in state.groups.items():
        if isinstance(actor, bool) or actor not in state.factions or not isinstance(groups, dict):
            raise ValueError("Некорректная сторона или набор групп.")
        for name, sources in groups.items():
            if not isinstance(name, str) or not name.strip() or len(name) > 80:
                raise ValueError("Некорректное имя группы.")
            if not isinstance(sources, (list, tuple, set, frozenset)) or not sources:
                raise ValueError("Некорректные источники группы.")
            cells = [_cell(state.board, cell) for cell in sources]
            if None in cells or len(set(cells)) != len(cells):
                raise ValueError("Некорректные или повторяющиеся клетки группы.")
    for actor, rallies in state.rallies.items():
        if isinstance(actor, bool) or actor not in state.factions or not isinstance(rallies, dict):
            raise ValueError("Некорректная сторона или набор точек сбора.")
        for source, target in rallies.items():
            source, target = _cell(state.board, source), _cell(state.board, target)
            if source is None or target is None or source == target:
                raise ValueError("Некорректная точка сбора.")
