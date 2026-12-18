"""Проекции для панелей. Экономика и списки принадлежат только viewer_id.

Функции не импортируют Tk, не изменяют мир и не вычисляют бой самостоятельно.
События читаются из сохранённых представлений, без обращения к будущему миру.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .rules import Action, ActionResult, Rules, preview_ruin_reward
from .settings import MINE, MOUNTAIN, NEUTRAL
from .intel import view_for, UNKNOWN, VISIBLE


def _viewer(state, viewer_id, owner_id=None):
    if (isinstance(viewer_id, bool) or not isinstance(viewer_id, (str, int))
            or viewer_id not in state.factions):
        raise ValueError("Неизвестный наблюдатель.")
    if owner_id is not None and (type(owner_id) not in (str, int) or owner_id != viewer_id):
        raise PermissionError("Экономика и полный список чужих владений недоступны.")
    return viewer_id


@dataclass(frozen=True)
class TerritoryRow:
    cell: tuple[int, int]
    terrain: str
    power: int
    income: int
    tower: bool


@dataclass(frozen=True)
class OwnedOverview:
    owner_id: str | int
    rows: tuple[TerritoryRow, ...]
    territories: int
    mines: int
    troops: int
    towers: int
    income: int


def owned_overview(state, viewer_id, *, owner_id=None, kind="all",
                   sort_by="cell", reverse=False) -> OwnedOverview:
    owner = _viewer(state, viewer_id, owner_id)
    if kind not in {"all", "mines", "armies", "towers"}:
        raise ValueError("Неизвестный список владений.")
    if sort_by not in {"cell", "terrain", "power", "income", "tower"}:
        raise ValueError("Неизвестный столбец сортировки.")
    board = state.board
    rows = []
    for r, c in board.territories[owner]:
        terrain = board.terrain[r][c]
        rows.append(TerritoryRow((r, c), "Шахта" if terrain == MINE else "Земля",
                                 board.power[r][c], board.cell_income(r, c),
                                 (r, c) in board.towers))
    totals = (len(rows), sum(row.terrain == "Шахта" for row in rows),
              sum(row.power for row in rows), sum(row.tower for row in rows),
              board.calc_income(owner))
    filtered = [row for row in rows if
                kind == "all" or kind == "mines" and row.terrain == "Шахта"
                or kind == "armies" and row.power > state.settings.min_garrison
                or kind == "towers" and row.tower]
    filtered.sort(key=lambda row: (getattr(row, sort_by), row.cell), reverse=reverse)
    return OwnedOverview(owner, tuple(filtered), *totals)


@dataclass
class _Ledger:
    opening: int | None = None
    last_balance: int | None = None
    income_received: int = 0
    rewards_received: int = 0
    adjustments: int = 0
    expenses: dict[str, int] = field(default_factory=dict)

    def consume(self, event, viewer):
        view = event.for_faction(viewer)
        if view is None or view.actor != viewer:
            return
        before, after = view.payload.get("gold_before"), view.payload.get("gold_after")
        if type(before) is not int or type(after) is not int:
            return
        if self.opening is None:
            self.opening = before
        if self.last_balance is not None:
            self.adjustments += before - self.last_balance
        delta = after - before
        if delta < 0:
            key = view.payload.get("action", view.kind)
            if not isinstance(key, str):
                key = view.kind
            self.expenses[key] = self.expenses.get(key, 0) - delta
        elif delta > 0 and view.kind == "turn":
            self.income_received += delta
        elif delta > 0:
            self.rewards_received += delta
        self.last_balance = after


@dataclass(frozen=True)
class EconomicReport:
    owner_id: str | int
    gold: int
    territories: int
    mines: int
    land_income: int
    mine_income: int
    lost_income: int
    next_income: int
    projected_gold: int
    opening_gold: int
    income_received: int
    rewards_received: int
    expenses: dict[str, int]
    spent_total: int
    adjustments: int
    accounted_balance: int


def economic_report(state, viewer_id, *, owner_id=None, _ledger=None) -> EconomicReport:
    owner = _viewer(state, viewer_id, owner_id)
    board = state.board
    cells = board.territories[owner]
    mines = sum(board.terrain[r][c] == MINE for r, c in cells)
    land_income = (len(cells) - mines) * state.settings.plain_income
    mine_income = mines * state.settings.mine_income
    actual_income = board.calc_income(owner)
    ledger = _ledger if _ledger is not None else _Ledger()
    if _ledger is None:
        for event in state.events:
            ledger.consume(event, owner)
    gold = state.factions[owner].gold
    opening = gold if ledger.opening is None else ledger.opening
    adjustments = ledger.adjustments + (0 if ledger.last_balance is None else gold - ledger.last_balance)
    spent = sum(ledger.expenses.values())
    accounted = opening + ledger.income_received + ledger.rewards_received + adjustments - spent
    return EconomicReport(owner, gold, len(cells), mines, land_income, mine_income,
                          max(0, land_income + mine_income - actual_income), actual_income,
                          gold + actual_income, opening, ledger.income_received,
                          ledger.rewards_received, dict(ledger.expenses), spent,
                          adjustments, accounted)


@dataclass(frozen=True)
class ActionAvailability:
    action: Action
    ok: bool
    reason: str
    cost: int
    path: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class InspectorReport:
    cell: tuple[int, int]
    owner_id: str | int | None
    owner_name: str
    terrain: str
    power: int | None
    income: int | None
    potential_income: int | None
    tower: bool | None
    owned_by_viewer: bool
    actions: dict[str, ActionAvailability]
    unit_type: str = "infantry"
    ruin: dict | None = None
    pillage: dict | None = None
    reward_note: str = ""


def _blind_attack(state, viewer, view, target, source, amount, options=None):
    if options is not None and (not isinstance(options, dict) or
                               "pillage" in options and type(options["pillage"]) is not bool):
        return ActionResult(False, "Выберите аннексию или разграбление.", [], code="invalid_pillage")
    if not view.in_bounds(target):
        return ActionResult(False, "Клетка находится вне карты.", [], code="invalid_cell")
    r, c = target
    known = view.cell(r, c)
    if known.status == UNKNOWN or known.owner in (NEUTRAL, viewer) or known.terrain == MOUNTAIN:
        return ActionResult(False, "Нет сведений о вражеском секторе.", [], code="no_intel")
    if state.current_actor != viewer:
        return ActionResult(False, "Действия доступны в ваш ход.", [], code="wrong_actor")
    from .orders import OrdersEngine
    engine = OrdersEngine(state)
    candidates = [cell for cell in view.neighbors(r, c) if view.owner[cell[0]][cell[1]] == viewer
                  and view.power[cell[0]][cell[1]] is not None and engine.available(viewer, cell) > 0]
    if source is not None:
        source = tuple(source)
        candidates = [source] if source in candidates else []
    if not candidates:
        return ActionResult(False, "Нет вашей соседней армии для атаки.", [], code="no_attacker")
    source = max(candidates, key=lambda cell: view.power[cell[0]][cell[1]])
    available = engine.available(viewer, source)
    if amount is not None and (isinstance(amount, bool) or not isinstance(amount, int) or not 1 <= amount <= available):
        return ActionResult(False, "Не хватает свободных войск; гарнизон и резервы должны остаться.", [],
                            code="invalid_amount")
    known_pillage = getattr(known, "objects", {}).get("pillage")
    if options and options.get("pillage") and known_pillage and known_pillage.get("claimed"):
        return ActionResult(False, "По имеющимся данным сектор уже разграблен. Выберите аннексию.", [],
                            source=source, target=tuple(target), code="already_pillaged")
    return ActionResult(True, "Нет сведений о текущем гарнизоне. Исход боя неизвестен.", [],
                        source=source, target=tuple(target), code="hidden_defender")


def inspector_report(state, viewer_id, cell, *, source=None, amount=None, rules=None):
    viewer = _viewer(state, viewer_id)
    view = view_for(state, viewer)
    if not view.in_bounds(cell):
        raise ValueError("Клетка находится вне карты.")
    cell = tuple(cell)
    r, c = cell
    info = view.cell(r, c)
    owner, terrain = info.owner, info.terrain
    visible, known = info.status == VISIBLE, info.status != UNKNOWN
    owned = visible and owner == viewer
    rules = rules if rules is not None else Rules(state.settings)
    actions = {}
    for kind in ("capture", "recruit", "move", "attack", "build_tower", "spy"):
        candidate = Action(kind, viewer, source=source if kind in {"move", "attack"} else None,
                           target=cell, amount=amount if kind in {"move", "attack"} else None)
        path = ()
        if kind == "spy":
            result = rules.validate(state, candidate)
        elif kind == "attack" and not visible:
            result = _blind_attack(state, viewer, view, cell, source, amount)
        elif not visible:
            result = ActionResult(False, "Нет текущих сведений. Сначала разведайте область.", [], code="no_intel")
        else:
            if kind == "move" and view.in_bounds(source) and tuple(source) != cell:
                sr, sc = source
                if view.owner[sr][sc] == viewer and owner == viewer:
                    from .orders import find_route
                    route = find_route(state, viewer, tuple(source), cell)
                    if route and len(route) > 1:
                        path = tuple(route)
                        candidate = Action("move", viewer, source=tuple(source), target=route[1], amount=amount)
            result = rules.validate(state, candidate)
        actions[kind] = ActionAvailability(candidate, result.ok, result.reason, result.cost, path)
    terrain_name = ("Неизвестно" if not known else "Гора" if terrain == MOUNTAIN else
                    "Шахта" if terrain == MINE else "Земля")
    name = "Неизвестно" if not known else "Нейтральная" if owner is NEUTRAL else state.factions[owner].name
    if known and not visible:
        name += " (последние данные)"
    potential = None if not visible else 0 if terrain == MOUNTAIN else (
        state.settings.mine_income if terrain == MINE else state.settings.plain_income)
    objects = getattr(info, "objects", {}) if known else {}
    ruin = dict(objects["ruin"]) if objects.get("ruin") else None
    pillage = dict(objects["pillage"]) if objects.get("pillage") else None
    reward = preview_ruin_reward(ruin)
    note = reward["note"] if reward else ""
    if note and not visible:
        note = "По последним данным: " + note
    return InspectorReport(cell, owner, name, terrain_name, info.power, info.income, potential,
                           info.tower if known else None, owned, actions,
                           getattr(state.settings, "unit_type", "infantry"), ruin, pillage, note)


def forecast_attack(state, viewer_id, target, *, source=None, amount=None, rules=None, options=None):
    viewer = _viewer(state, viewer_id)
    view = view_for(state, viewer)
    if not view.in_bounds(target):
        return ActionResult(False, "Клетка находится вне карты.", [], code="invalid_cell")
    if not view.is_visible(target):
        return _blind_attack(state, viewer, view, target, source, amount, options)
    rules = rules if rules is not None else Rules(state.settings)
    result = rules.forecast(state, Action("attack", viewer, source=source, target=target, amount=amount,
                                         options={} if options is None else options))
    if result.ok and result.combat is not None and result.combat.captured:
        # Прогноз награды строится только по разрешённому объекту. Даже если
        # backend знает скрытую награду, она не должна появиться в отчёте.
        info = view.cell(*target)
        objects = getattr(info, "objects", {})
        result.reward_preview = preview_ruin_reward(objects.get("ruin"), result.combat.target_remaining)
        result.final_target_power = (result.reward_preview["power_after"] if result.reward_preview is not None
                                     else result.combat.target_remaining)
        notes = [result.reward_preview["note"]] if result.reward_preview else []
        if result.pillage_preview:
            notes.append(f"Разграбление: +{result.pillage_preview['loot']} монет; "
                         f"без дохода на {result.pillage_preview['remaining']} начисления.")
        result.reward_note = " ".join(notes)
    return result


@dataclass(frozen=True)
class Notification:
    event_index: int
    kind: str
    text: str
    cell: tuple[int, int] | None
    turn: int | None
    round_number: int | None


def _notification(event, index, viewer):
    view = event.for_faction(viewer)
    if view is None or view.kind == "hidden":
        return None
    data, kind = view.payload, view.kind
    own = view.actor == viewer
    text = None
    if kind == "attack" and (own or data.get("defender") == viewer):
        lost = data.get("owner_before") == viewer and data.get("owner_after") != viewer
        text = ("Потеряна шахта" if data.get("terrain") == MINE else "Потеряна территория") if lost else (
            "Ваша атака" if own else "Атака на вашу территорию")
    elif kind == "capture" and own and data.get("terrain") == MINE:
        text = "Захвачена шахта"
    elif own and kind in {"order_done", "order_stopped", "order_cancelled"}:
        text = {"order_done": "Приказ выполнен", "order_stopped": "Приказ остановлен",
                "order_cancelled": "Приказ отменён"}[kind]
        if data.get("reason"):
            text += f": {data['reason']}"
    elif own and kind in {"reward", "build", "spotted", "enemy_spotted", "spy", "eliminated", "victory"}:
        text = {"reward": "Получена награда", "build": "Построена башня",
                "spotted": "Замечен противник", "enemy_spotted": "Замечен противник",
                "spy": "Разведана область", "eliminated": "Ваша сторона выбыла",
                "victory": "Победа"}[kind]
        if kind == "reward":
            reward_kind, amount = data.get("reward_kind"), data.get("amount")
            if reward_kind in {"gold", "pillage"} and type(amount) is int:
                text = f"Награда: +{amount} монет"
            elif reward_kind == "reinforcement" and type(amount) is int:
                text = f"Награда: +{amount} пехоты"
            elif reward_kind == "intel":
                text = "Награда: разведданные об удалённой области"
    if text is None:
        return None
    # Только разрешённое cell из зафиксированного EventView.
    return Notification(index, kind, text, view.cell, data.get("turn"), data.get("round"))


def notifications(state, viewer_id, *, limit=200):
    viewer = _viewer(state, viewer_id)
    if limit < 1:
        return ()
    result = []
    for index in range(len(state.events) - 1, -1, -1):
        item = _notification(state.events[index], index, viewer)
        if item is not None:
            result.append(item)
            if len(result) >= limit:
                break
    return tuple(result)


class ReportCache:
    """Кэшируется по ревизии, а денежный журнал дополняется только новыми events."""
    def __init__(self):
        self._key = None
        self._values = {}
        self._ledger_key = None
        self._ledger = _Ledger()
        self._processed = 0
        self._last_event = None
        self._notice_key = None
        self._notice_processed = 0
        self._notice_last = None
        self._notice_items = []

    def _bind(self, state, viewer):
        key = (state, state.revision, state.board.world_revision, viewer)
        if key != self._key:
            self._key, self._values = key, {}
        ledger_key = (state, viewer)
        if (ledger_key != self._ledger_key or self._processed > len(state.events)
                or self._processed and state.events[self._processed - 1] is not self._last_event):
            self._ledger_key, self._ledger = ledger_key, _Ledger()
            self._processed, self._last_event = 0, None
        if (ledger_key != self._notice_key or self._notice_processed > len(state.events)
                or self._notice_processed and state.events[self._notice_processed - 1] is not self._notice_last):
            self._notice_key = ledger_key
            self._notice_processed, self._notice_last, self._notice_items = 0, None, []

    def economy(self, state, viewer):
        self._bind(state, viewer)
        if "economy" not in self._values:
            for event in state.events[self._processed:]:
                self._ledger.consume(event, viewer)
            self._processed = len(state.events)
            self._last_event = state.events[-1] if state.events else None
            self._values["economy"] = economic_report(state, viewer, _ledger=self._ledger)
        return self._values["economy"]

    def owned(self, state, viewer, **options):
        self._bind(state, viewer)
        key = ("owned", tuple(sorted(options.items())))
        if key not in self._values:
            self._values[key] = owned_overview(state, viewer, **options)
        return self._values[key]

    def notifications(self, state, viewer):
        self._bind(state, viewer)
        if "notifications" not in self._values:
            for index in range(self._notice_processed, len(state.events)):
                item = _notification(state.events[index], index, viewer)
                if item is not None:
                    self._notice_items.append(item)
            self._notice_items = self._notice_items[-200:]
            self._notice_processed = len(state.events)
            self._notice_last = state.events[-1] if state.events else None
            self._values["notifications"] = tuple(reversed(self._notice_items))
        return self._values["notifications"]
