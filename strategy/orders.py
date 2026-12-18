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


def _cell(board, value):
    return tuple(value) if board.in_bounds(value) else None


def current_cell(order):
    return tuple(order["path"][order["index"]])


def reserved_at(state, actor, cell, exclude_order_id=None):
    cell = tuple(cell)
    return sum(order["amount"] for order in state.orders
               if order.get("status") == ACTIVE and order.get("actor") == actor
               and order.get("id") != exclude_order_id and current_cell(order) == cell)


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
    for order in state.orders:
        if order.get("id") == identifier and order.get("status") == ACTIVE:
            index, path = order["index"], order["path"]
            if (order["actor"] == action.actor and current_cell(order) == action.source
                    and index + 1 < len(path) and tuple(path[index + 1]) == action.target
                    and type(action.amount) is int and action.amount == order["amount"]):
                return order
    return None


def commit_order_move(state, order):
    order["index"] += 1
    if order["index"] == len(order["path"]) - 1:
        order["status"], order["reason"] = "done", "Приказ выполнен."
        return [state.emit("order_done", order["actor"], current_cell(order),
                           {"order_id": order["id"], "source": order["source"],
                            "target": order["target"], "amount": order["amount"]})]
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
        cell = _cell(self.state.board, cell)
        if cell is None or self.state.board.owner[cell[0]][cell[1]] != actor:
            return 0
        return max(0, self.state.board.power[cell[0]][cell[1]]
                   - self.state.settings.min_garrison - reserved_at(self.state, actor, cell))

    def _actor_reason(self, actor):
        if isinstance(actor, bool) or not isinstance(actor, (str, int)) or actor not in self.state.factions:
            return "Неизвестная сторона."
        if actor != self.state.current_actor:
            return "Сейчас ход другой стороны."
        if actor not in self.state.alive_ids:
            return "Эта сторона выбыла."
        if len(self.state.alive_ids) <= 1:
            return "Партия завершена."
        return ""

    def queue_route(self, actor, source, target, amount=None, *, path=None):
        reason = self._actor_reason(actor)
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
        available = self.available(actor, source)
        amount = available if amount is None else amount
        if type(amount) is not int or not 1 <= amount <= available:
            return OrderResult(False, "Не хватает свободных войск; гарнизон1 и резервы должны остаться.", "invalid_amount")
        identifier = max((item.get("id", 0) for item in self.state.orders), default=0) + 1
        order = dict(id=identifier, actor=actor, source=source, target=target,
                     amount=amount, path=path, index=0, status=ACTIVE, reason="")
        self.state.orders.append(order)
        event = self.state.emit("order_issued", actor, source,
                                {"order_id": identifier, "source": source, "target": target,
                                 "amount": amount, "path": path})
        return OrderResult(True, order=order, events=[event])

    issue = queue_route

    def _stop(self, order, reason, *, cancelled=False):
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
        for order in self.state.orders:
            if order.get("id") == order_id and order.get("status") == ACTIVE:
                if actor != self.state.current_actor or actor != order["actor"]:
                    return OrderResult(False, "Нельзя отменить чужой приказ.", "wrong_actor")
                return self._stop(order, "Приказ отменён; войска остались на месте.", cancelled=True)
        return OrderResult(False, "Активный приказ не найден.", "not_found")

    def reconcile(self):
        """Release impossible reserves after capture/casualties, without moving."""
        results, occupied = [], {}
        for order in self.state.orders:
            if order.get("status") != ACTIVE:
                continue
            actor, cell = order["actor"], current_cell(order)
            if len(self.state.alive_ids) <= 1:
                results.append(self._stop(order, "Партия завершена."))
                continue
            if actor not in self.state.alive_ids or self.state.board.owner[cell[0]][cell[1]] != actor:
                results.append(self._stop(order, "Исходная армия или её территория потеряна."))
                continue
            key = actor, cell
            power = self.state.board.power[cell[0]][cell[1]] - self.state.settings.min_garrison
            occupied[key] = occupied.get(key, 0) + order["amount"]
            if occupied[key] > power:
                occupied[key] -= order["amount"]
                results.append(self._stop(order, "После потерь недостаточно войск для фиксированного приказа."))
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
                            amount=order["amount"], options={"order_id": order["id"]})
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

    def batch_group(self, actor, sources, target, amount=None):
        results, seen = [], set()
        for raw_source in sources:
            source = _cell(self.state.board, raw_source)
            if source is None:
                results.append(OrderResult(False, "Некорректная клетка группы.", "invalid_cell"))
            elif source in seen:
                results.append(OrderResult(False, "Источник повторяется в группе.", "duplicate_source"))
            else:
                seen.add(source)
                results.append(self.queue_route(actor, source, target, amount))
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
        if actor != self.state.current_actor or name not in self.state.groups.get(actor, {}):
            return OrderResult(False, "Группа не найдена или принадлежит другой стороне.", "not_found")
        del self.state.groups[actor][name]
        self.state.touch()
        return OrderResult(True)

    def issue_group(self, actor, name, target, amount=None):
        sources = self.state.groups.get(actor, {}).get(name)
        if sources is None:
            return GroupResult([OrderResult(False, "Группа не найдена.", "not_found")])
        return self.batch_group(actor, sources, target, amount)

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
        if actor != self.state.current_actor or source not in self.state.rallies.get(actor, {}):
            return OrderResult(False, "Точка сбора не найдена.", "not_found")
        del self.state.rallies[actor][source]
        event = self.state.emit("rally_cancelled", actor, source, {"source": source})
        return OrderResult(True, events=[event])


def dispatch_recruit(state, actor, source, amount=1):
    target = state.rallies.get(actor, {}).get(source)
    if target is None:
        return []
    result = OrdersEngine(state).queue_route(actor, source, target, amount=amount)
    if result.ok:
        return result.events
    return [state.emit("order_stopped", actor, source,
                       {"source": source, "target": target, "amount": amount,
                        "reason": result.reason, "rally": True})]


def validate_order_extensions(state):
    """Validate persisted orders/reserves without executing or repairing them."""
    identifiers = set()
    required = {"id", "actor", "source", "target", "amount", "path", "index", "status", "reason"}
    for order in state.orders:
        if not isinstance(order, dict) or set(order) != required:
            raise ValueError("Неполная или неизвестная структура приказа.")
        identifier, actor = order["id"], order["actor"]
        if type(identifier) is not int or identifier < 1 or identifier in identifiers:
            raise ValueError("Некорректный или повторяющийся ID приказа.")
        identifiers.add(identifier)
        if isinstance(actor, bool) or not isinstance(actor, (str, int)) or actor not in state.factions:
            raise ValueError("Неизвестная сторона приказа.")
        if type(order["amount"]) is not int or order["amount"] < 1:
            raise ValueError("Некорректное фиксированное число войск.")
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
