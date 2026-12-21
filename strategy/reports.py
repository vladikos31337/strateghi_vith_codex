"""Проекции для панелей. Экономика и списки принадлежат только viewer_id.

Функции не импортируют Tk, не изменяют мир и не вычисляют бой самостоятельно.
События читаются из сохранённых представлений, без обращения к будущему миру.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import settings as defaults
from .rules import Action, ActionResult, Rules, defense_modifiers, preview_ruin_reward, recruit_quote
from .settings import MINE, MOUNTAIN, NEUTRAL
from .intel import action_view, view_for, UNKNOWN, VISIBLE


def _terrain_name(terrain):
    return {getattr(defaults, "FOREST", 3): "Лес", getattr(defaults, "SWAMP", 4): "Болото",
            getattr(defaults, "WATER", 5): "Река", getattr(defaults, "BRIDGE", 6): "Переправа",
            MOUNTAIN: "Гора", MINE: "Шахта"}.get(terrain, "Земля")


def _base_income(settings, terrain):
    if terrain in {MOUNTAIN, getattr(defaults, "WATER", 5)}:
        return 0
    if terrain == MINE:
        return settings.mine_income
    if terrain == getattr(defaults, "FOREST", 3):
        return getattr(settings, "forest_income", 0)
    if terrain == getattr(defaults, "SWAMP", 4):
        return getattr(settings, "swamp_income", settings.plain_income)
    return settings.plain_income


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
    building: str | None = None
    supplied: bool | None = None
    capital: bool | None = None
    army: tuple = ()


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
    if kind not in {"all", "mines", "armies", "towers", "buildings", "isolated"}:
        raise ValueError("Неизвестный список владений.")
    if sort_by not in {"cell", "terrain", "power", "income", "tower"}:
        raise ValueError("Неизвестный столбец сортировки.")
    board = state.board
    rows = []
    yellow = state.settings.rules_version >= 2
    supplied = state.supplied_cells(owner) if yellow and hasattr(state, "supplied_cells") else None
    capital = getattr(state, "capitals", {}).get(owner) if yellow else None
    for r, c in board.territories[owner]:
        terrain = board.terrain[r][c]
        rows.append(TerritoryRow((r, c), _terrain_name(terrain),
                                 board.power[r][c], board.cell_income(r, c),
                                 (r, c) in board.towers, getattr(state, "buildings", {}).get((r, c)),
                                 (r, c) in supplied if supplied is not None else None,
                                 (r, c) == capital if yellow else None,
                                 tuple(getattr(board, "armies", {}).get((r, c), ()))))
    totals = (len(rows), sum(row.terrain == "Шахта" for row in rows),
              sum(row.power for row in rows), sum(row.tower for row in rows),
              board.calc_income(owner))
    filtered = [row for row in rows if
                kind == "all" or kind == "mines" and row.terrain == "Шахта"
                or kind == "armies" and row.power > state.settings.min_garrison
                or kind == "towers" and row.tower
                or kind == "buildings" and row.building is not None
                or kind == "isolated" and row.supplied is False]
    filtered.sort(key=lambda row: (getattr(row, sort_by), row.cell), reverse=reverse)
    return OwnedOverview(owner, tuple(filtered), *totals)


@dataclass
class _Ledger:
    opening: int | None = None
    last_balance: int | None = None
    income_received: int = 0
    rewards_received: int = 0
    refunds_received: int = 0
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
        elif delta > 0 and view.kind == "refund":
            self.refunds_received += delta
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
    forest_income: int = 0
    swamp_income: int = 0
    supply_lost: int = 0
    pillage_lost: int = 0
    market_bonus: int = 0
    supplied_base_income: int = 0
    base_income: int = 0
    refunds_received: int = 0
    net_spent: int = 0
    upkeep: dict | None = None


def economic_report(state, viewer_id, *, owner_id=None, _ledger=None) -> EconomicReport:
    owner = _viewer(state, viewer_id, owner_id)
    board = state.board
    cells = board.territories[owner]
    mines = sum(board.terrain[r][c] == MINE for r, c in cells)
    if hasattr(state, "income_breakdown"):
        breakdown = state.income_breakdown(owner)
    else:
        land = (len(cells) - mines) * state.settings.plain_income
        mine = mines * state.settings.mine_income
        actual = board.calc_income(owner)
        breakdown = {"land": land, "mine": mine, "forest": 0, "swamp": 0,
                     "base_income": land + mine, "supply_lost": 0,
                     "pillage_lost": max(0, land + mine - actual), "market_bonus": 0,
                     "supplied_base_income": actual, "total": actual}
    land_income, mine_income = breakdown["land"], breakdown["mine"]
    actual_income = board.calc_income(owner)
    ledger = _ledger if _ledger is not None else _Ledger()
    if _ledger is None:
        for event in state.events:
            ledger.consume(event, owner)
    gold = state.factions[owner].gold
    opening = gold if ledger.opening is None else ledger.opening
    adjustments = ledger.adjustments + (0 if ledger.last_balance is None else gold - ledger.last_balance)
    spent = sum(ledger.expenses.values())
    accounted = opening + ledger.income_received + ledger.rewards_received + ledger.refunds_received + adjustments - spent
    upkeep = None
    projected = gold + actual_income
    if hasattr(state.settings, "upkeep_enabled"):
        from .economy import forecast_upkeep
        upkeep = forecast_upkeep(state, owner, gold=projected, eligible_base=breakdown["supplied_base_income"])
        projected = upkeep["gold_after"]
    return EconomicReport(owner, gold, len(cells), mines, land_income, mine_income,
                          breakdown["supply_lost"] + breakdown["pillage_lost"], actual_income,
                          projected, opening, ledger.income_received,
                          ledger.rewards_received, dict(ledger.expenses), spent,
                          adjustments, accounted, breakdown["forest"], breakdown["swamp"],
                          breakdown["supply_lost"], breakdown["pillage_lost"],
                          breakdown["market_bonus"], breakdown["supplied_base_income"],
                          breakdown["base_income"], ledger.refunds_received,
                          spent - ledger.refunds_received, upkeep)


@dataclass(frozen=True)
class ActionAvailability:
    action: Action
    ok: bool
    reason: str
    cost: int
    path: tuple[tuple[int, int], ...] = ()
    income_preview: dict | None = None
    amount: int | None = None
    selection: tuple = ()
    source_remaining: int | None = None
    source: tuple[int, int] | None = None
    refund: int = 0
    upkeep_preview: dict | None = None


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
    building: str | None = None
    supplied: bool | None = None
    capital: bool | None = None
    income_reason: str = ""
    defense_notes: tuple[str, ...] = ()
    defense_percent: float | None = None
    army: tuple = ()
    recruit_quote: dict | None = None


def _blind_attack(state, viewer, view, target, source, amount, options=None):
    if options is not None and (not isinstance(options, dict) or
                               "pillage" in options and type(options["pillage"]) is not bool):
        return ActionResult(False, "Выберите аннексию или разграбление.", [], code="invalid_pillage")
    if not view.in_bounds(target):
        return ActionResult(False, "Клетка находится вне карты.", [], code="invalid_cell")
    r, c = target
    known = view.cell(r, c)
    if known.status == UNKNOWN or known.owner in (NEUTRAL, viewer) or known.terrain in {MOUNTAIN, getattr(defaults, "WATER", 5)}:
        return ActionResult(False, "Нет сведений о вражеском секторе.", [], code="no_intel")
    if state.current_actor != viewer:
        return ActionResult(False, "Действия доступны в ваш ход.", [], code="wrong_actor")
    if state.phase in {"handoff", "finished"}:
        return ActionResult(False, "Действия сейчас недоступны.", [], code=state.phase)
    from .orders import OrdersEngine
    engine = OrdersEngine(state)
    candidates = [cell for cell in view.neighbors(r, c) if view.owner[cell[0]][cell[1]] == viewer
                  and view.power[cell[0]][cell[1]] is not None and engine.available(viewer, cell) > 0]
    if source is not None:
        if not view.in_bounds(source):
            return ActionResult(False, "Выберите свою соседнюю армию.", [], code="invalid_source")
        source = tuple(source)
        candidates = [source] if source in candidates else []
    if not candidates:
        return ActionResult(False, "Нет вашей соседней армии для атаки.", [], code="no_attacker")
    chosen = None
    for candidate in sorted(candidates, key=lambda cell: -view.power[cell[0]][cell[1]]):
        available = engine.available(viewer, candidate)
        if hasattr(state.board, "armies"):
            from .armies import select_troops
            try:
                selected = select_troops(state, viewer, candidate, amount,
                    options.get("composition") if options else None,
                    selection=options.get("selection") if options else None)
            except ValueError:
                continue
            committed = sum(group["count"] for group in selected)
        else:
            committed, selected = available if amount is None else amount, ()
            if type(committed) is not int or not 1 <= committed <= available:
                continue
        chosen = candidate, committed, tuple(selected)
        break
    if chosen is None:
        return ActionResult(False, "Не хватает свободных войск указанного состава; гарнизон и резервы должны остаться.", [],
                            code="invalid_amount")
    source, committed, selected = chosen
    known_pillage = getattr(known, "objects", {}).get("pillage")
    if options and options.get("pillage") and known_pillage and known_pillage.get("claimed"):
        return ActionResult(False, "По имеющимся данным сектор уже разграблен. Выберите аннексию.", [],
                            source=source, target=tuple(target), code="already_pillaged")
    return ActionResult(True, "Нет сведений о текущем гарнизоне. Исход боя неизвестен.", [],
                        source=source, target=tuple(target), amount=committed, selection=selected,
                        source_remaining=view.power[source[0]][source[1]] - committed, code="hidden_defender")


def inspector_report(state, viewer_id, cell, *, source=None, amount=None, rules=None,
                     recruit_type="infantry", composition=None, selection=None):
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
    kinds = ["capture", "recruit", "move", "attack", "build_tower", "spy"]
    if state.settings.rules_version >= 2:
        kinds.extend(("build_fort", "build_barracks", "build_market", "shoot", "undo_recruit"))
    for kind in kinds:
        army_action = kind in {"move", "attack", "shoot"}
        options = {"unit_type": recruit_type} if kind == "recruit" else (
            {**({"composition": composition} if composition is not None else {}),
             **({"selection": selection} if selection is not None else {})} if army_action else {})
        candidate = Action(kind, viewer, source=source if army_action else None,
                           target=None if kind == "undo_recruit" else cell,
                           amount=amount if army_action else None, options=options)
        path = ()
        if kind in {"spy", "undo_recruit"}:
            result = rules.forecast(state, candidate) if kind == "undo_recruit" else rules.validate(state, candidate)
        elif kind == "attack" and not visible:
            result = _blind_attack(state, viewer, view, cell, source, amount, options)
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
                        candidate = Action("move", viewer, source=tuple(source), target=route[1], amount=amount, options=options)
            result = rules.forecast(state, candidate) if kind in {"build_market", "recruit"} else rules.validate(state, candidate)
        actions[kind] = ActionAvailability(candidate, result.ok, result.reason, result.cost, path,
                                           result.income_preview, result.amount, result.selection,
                                           result.source_remaining, result.source, result.refund, result.upkeep_preview)
    terrain_name = "Неизвестно" if not known else _terrain_name(terrain)
    name = "Неизвестно" if not known else "Нейтральная" if owner is NEUTRAL else state.factions[owner].name
    if known and not visible:
        name += " (последние данные)"
    potential = None if not visible else _base_income(state.settings, terrain)
    objects = getattr(info, "objects", {}) if known else {}
    ruin = dict(objects["ruin"]) if objects.get("ruin") else None
    pillage = dict(objects["pillage"]) if objects.get("pillage") else None
    reward = preview_ruin_reward(ruin)
    note = reward["note"] if reward else ""
    if note and not visible:
        note = "По последним данным: " + note
    building = objects.get("building") if known else None
    if building is None and known and info.tower:
        building = "tower"
    yellow = state.settings.rules_version >= 2
    supplied = (cell in view.supplied if yellow and owned and getattr(view, "supplied", None) is not None else None)
    capital = (cell == view.capital if yellow and owned and hasattr(view, "capital") else None)
    income_reason = ""
    if owned:
        if supplied is False:
            income_reason = "Нет пути снабжения от столицы."
        elif pillage and pillage["remaining"] > 0:
            income_reason = f"Разграблен: осталось пропустить {pillage['remaining']} начисления."
        elif terrain == getattr(defaults, "FOREST", 3):
            income_reason = "Лес не даёт базового дохода."
    multiplier, defense_notes = defense_modifiers(state.settings, terrain, building) if known else (None, ())
    defense_percent = float((multiplier - 1) * 100) if multiplier is not None else None
    army = tuple(getattr(view, "armies", {}).get(cell, ())) if visible else ()
    classes = {item["type"] for item in army}
    unit_type = next(iter(classes)) if len(classes) == 1 else "mixed" if classes else "unknown"
    price = (recruit_quote(state.settings, building, recruit_type)
             if owned and recruit_type in defaults.UNIT_TYPES and (yellow or recruit_type == "infantry") else None)
    return InspectorReport(cell, owner, name, terrain_name, info.power, info.income, potential,
                           info.tower if known else None, owned, actions,
                           unit_type, ruin, pillage, note,
                           building, supplied, capital, income_reason, defense_notes, defense_percent, army, price)


def forecast_attack(state, viewer_id, target, *, source=None, amount=None, rules=None, options=None,
                    composition=None, selection=None):
    viewer = _viewer(state, viewer_id)
    view = action_view(state, viewer)
    if not view.in_bounds(target):
        return ActionResult(False, "Клетка находится вне карты.", [], code="invalid_cell")
    action_options = {} if options is None else dict(options) if isinstance(options, dict) else options
    if isinstance(action_options, dict):
        if composition is not None:
            action_options["composition"] = composition
        if selection is not None:
            action_options["selection"] = selection
    if not view.is_visible(target):
        return _blind_attack(state, viewer, view, target, source, amount, action_options)
    rules = rules if rules is not None else Rules(state.settings)
    result = rules.forecast(state, Action("attack", viewer, source=source, target=target, amount=amount,
                                         options=action_options))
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


def forecast_shot(state, viewer_id, target, *, source=None, amount=None, rules=None,
                  composition=None, selection=None):
    viewer = _viewer(state, viewer_id)
    view = action_view(state, viewer)
    if not view.in_bounds(target):
        return ActionResult(False, "Клетка находится вне карты.", [], code="invalid_cell")
    if not view.is_visible(target):
        return ActionResult(False, "Обстрел требует текущих сведений о вражеском секторе.", [], code="no_intel")
    rules = rules if rules is not None else Rules(state.settings)
    options = {**({"composition": composition} if composition is not None else {}),
               **({"selection": selection} if selection is not None else {})}
    return rules.forecast(state, Action("shoot", viewer, source=source, target=target,
                                        amount=amount, options=options))


def shot_targets(state, viewer_id, source, *, amount=None, composition=None):
    """Default24 range cells; all legality/knowledge comes from shared Rules."""
    viewer = _viewer(state, viewer_id)
    view = action_view(state, viewer)
    if not view.in_bounds(source):
        return ()
    row, col = source
    maximum = max(state.settings.archer_range, state.settings.artillery_range)
    return tuple((r, c) for r in range(max(0, row - maximum), min(view.size, row + maximum + 1))
                 for c in range(max(0, col - maximum), min(view.size, col + maximum + 1))
                 if 1 <= abs(row - r) + abs(col - c) <= maximum
                 and forecast_shot(state, viewer, (r, c), source=tuple(source), amount=amount,
                                   composition=composition).ok)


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
    if kind == "shoot" and (own or data.get("defender") == viewer):
        text = "Ваш обстрел" if own else "Обстрел вашей территории"
    elif kind == "attack" and (own or data.get("defender") == viewer):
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
    elif own and kind == "attrition":
        text = f"Потери от изоляции: {data.get('losses', 0)} воинов"
    elif own and kind == "refund":
        text = f"Возвращено за отменённый найм: {data.get('refund', 0)} монет"
    elif own and kind == "upkeep":
        text = f"Содержание армии: {data.get('paid', 0)} монет"
        if data.get("demobilize"):
            text += f"; распущено {data['demobilize']} воинов"
    elif own and kind.startswith("logistics_"):
        text = {"logistics_changed": "Постоянный маршрут изменён", "logistics_paused": "Состояние постоянного маршрута изменено",
                "logistics_cancelled": "Постоянный маршрут удалён", "logistics_blocked": "Постоянный маршрут остановлен"}.get(kind)
        if text and data.get("reason"):
            text += ": " + data["reason"]
    elif own and kind in {"reward", "build", "spotted", "enemy_spotted", "spy", "eliminated", "victory"}:
        text = {"reward": "Получена награда", "build": "Построена башня",
                "spotted": "Замечен противник", "enemy_spotted": "Замечен противник",
                "spy": "Разведана область", "eliminated": "Ваша сторона выбыла",
                "victory": "Победа"}[kind]
        if kind == "build":
            text = {"tower": "Построена сторожевая башня", "fort": "Построен форт",
                    "barracks": "Построена казарма", "market": "Построен рынок"}.get(
                        data.get("building"), "Построено здание")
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
        self._logistics_path_key = None
        self._logistics_paths = {}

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

    def logistics(self, state, viewer):
        viewer = _viewer(state, viewer)
        directives = getattr(state, "logistics", {}).get(viewer, {})
        path_key = (state.board, state.board._intel_epoch,
                    getattr(state.board, "_owned_path_versions", {}).get(viewer, 0), viewer)
        if path_key != self._logistics_path_key:
            self._logistics_paths = {}
            self._logistics_path_key = path_key
        pairs = {(tuple(source), tuple(item["target"])) for source, item in directives.items()}
        self._logistics_paths = {pair: path for pair, path in self._logistics_paths.items() if pair in pairs}
        from .orders import find_route
        for source, target in pairs:
            if (source, target) not in self._logistics_paths:
                path = find_route(state, viewer, source, target)
                self._logistics_paths[source, target] = tuple(path) if path else ()
        result = []
        for source, item in sorted(directives.items(), key=lambda pair: pair[1]["id"]):
            source, target = tuple(source), tuple(item["target"])
            path = self._logistics_paths[source, target]
            reason = item["reason"]
            if not path and item["enabled"]:
                reason = "Нет пути по своим клеткам."
            result.append({**item, "source": source, "target": target, "reserve": dict(item["reserve"]),
                           "path": path, "reason": reason,
                           "source_owned": state.board.owner[source[0]][source[1]] == viewer,
                           "target_owned": state.board.owner[target[0]][target[1]] == viewer})
        return tuple(result)
