"""Общие правила для интерфейса, ИИ и прогноза; модуль не импортирует Tk."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from . import settings as defaults
from .settings import NEUTRAL, MOUNTAIN


@dataclass(frozen=True)
class Action:
    kind: str
    actor: str | int
    source: tuple[int, int] | None = None
    target: tuple[int, int] | None = None
    amount: int | None = None
    options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        # Координаты из структурированного сохранения приходят списками.
        for name in ("source", "target"):
            value = getattr(self, name)
            if isinstance(value, list):
                object.__setattr__(self, name, tuple(value))
        if isinstance(self.options, dict):
            object.__setattr__(self, "options", dict(self.options))


@dataclass(frozen=True)
class CombatForecast:
    attacker_before: int
    defender_before: int
    committed: int
    source_remaining: int
    attacker_remaining: int
    defender_remaining: int
    captured: bool
    attacker_losses: int
    defender_losses: int
    effective_defense: int | None = None
    defense_multiplier_numerator: int = 1
    defense_multiplier_denominator: int = 1
    defense_notes: tuple[str, ...] = ()

    @property
    def target_remaining(self) -> int:
        return self.attacker_remaining if self.captured else self.defender_remaining

    @property
    def attack_power(self) -> int:
        return self.committed

    @property
    def defense_power(self) -> int:
        return self.defender_before if self.effective_defense is None else self.effective_defense

    @property
    def unit_type(self) -> str:
        return "infantry"

    @property
    def defense_percent(self) -> float:
        return float((Fraction(self.defense_multiplier_numerator, self.defense_multiplier_denominator) - 1) * 100)


def calculate_combat(attacker_power: int, defender_power: int,
                     amount: int | None = None, min_garrison: int = 1, *,
                     defense_multiplier=Fraction(1), defense_notes=()) -> CombatForecast:
    """Единственный расчёт боя, используемый и прогнозом, и выполнением.

    Отправляется выбранное число или весь гарнизон кроме обязательного остатка.
    Победа строго при атаке > защиты. При равенстве защитник сохраняет минимум1,
    как в исходной игре; потери считаются по фактическим остаткам.
    """
    for name, value in (("attacker_power", attacker_power),
                        ("defender_power", defender_power), ("min_garrison", min_garrison)):
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{name} must be an integer")
    if min_garrison < 1 or defender_power < 0:
        raise ValueError("Invalid garrison or defender power")
    committed = attacker_power - min_garrison if amount is None else amount
    if (not isinstance(committed, int) or isinstance(committed, bool)
            or committed < 1 or committed > attacker_power - min_garrison):
        raise ValueError("Attack must leave the minimum source garrison")
    if isinstance(defense_multiplier, bool) or not isinstance(defense_multiplier, (int, Fraction)):
        raise ValueError("Defense multiplier must be exact")
    multiplier = Fraction(defense_multiplier)
    if multiplier < 1:
        raise ValueError("Defense multiplier must be at least one")
    numerator, denominator = multiplier.numerator, multiplier.denominator
    # One rounding after the total defense contribution; no second damage cut.
    effective = (defender_power * numerator + denominator - 1) // denominator
    captured = committed > effective
    attacker_remaining = committed - effective if captured else 0
    defender_remaining = 0 if captured else max(
        min_garrison, defender_power - committed * denominator // numerator)
    return CombatForecast(
        attacker_before=attacker_power, defender_before=defender_power,
        committed=committed, source_remaining=attacker_power - committed,
        attacker_remaining=attacker_remaining, defender_remaining=defender_remaining,
        captured=captured, attacker_losses=committed - attacker_remaining,
        defender_losses=defender_power - defender_remaining,
        effective_defense=effective if multiplier != 1 else None,
        defense_multiplier_numerator=numerator,
        defense_multiplier_denominator=denominator,
        defense_notes=tuple(defense_notes),
    )


def preview_ruin_reward(ruin, garrison=None):
    """Чистый общий прогноз по уже разрешённой записи руин.

    Передавать сюда можно как авторитетную запись Rules, так и сохранённую
    запись объекта из FactionView. Функция не обращается к скрытой карте.
    """
    if not ruin or ruin.get("used"):
        return None
    kind, amount = ruin["kind"], ruin["amount"]
    final = garrison
    if kind == "gold":
        note = f"Руины после захвата: +{amount} монет."
    elif kind == "reinforcement":
        final = None if garrison is None else garrison + amount
        note = f"Руины после захвата: +{amount} пехоты."
    elif kind == "intel":
        note = "Руины после захвата: разведданные об удалённой области до вашего следующего хода."
    else:
        raise ValueError("Неизвестная награда руин.")
    return {"kind": kind, "amount": amount, "center": ruin["center"],
            "radius": ruin["radius"], "power_after": final, "note": note}


def defense_modifiers(settings, terrain, building=None):
    """Pure shared modifier over either authoritative or authorized memory data."""
    if settings.rules_version < 2:
        return Fraction(1), ()
    bonus, notes = Fraction(0), []
    if terrain == getattr(defaults, "FOREST", 3):
        value = Fraction(str(settings.forest_defense_bonus))
        bonus += value
        if value:
            notes.append(f"Лес +{value * 100}%")
    if building == "fort":
        value = Fraction(str(settings.fort_defense_bonus))
        bonus += value
        if value:
            notes.append(f"Форт +{value * 100}%")
    return Fraction(1) + bonus, tuple(notes)


def capture_price(settings, terrain):
    """Neutral capture price over authoritative or permitted terrain knowledge."""
    multiplier = (settings.swamp_capture_multiplier if settings.rules_version >= 2
                  and terrain == getattr(defaults, "SWAMP", 4) else 1)
    return settings.capture_cost * multiplier


@dataclass
class ActionResult:
    ok: bool
    reason: str = ""
    events: list = field(default_factory=list)
    combat: CombatForecast | None = None
    code: str = ""
    cost: int = 0
    source: tuple[int, int] | None = None
    target: tuple[int, int] | None = None
    amount: int | None = None
    winner: str | int | None = None
    reward_preview: dict | None = None
    final_target_power: int | None = None
    reward_note: str = ""
    pillage_preview: dict | None = None
    unit_type: str = "infantry"
    income_preview: dict | None = None

    def __bool__(self):
        return self.ok


class Rules:
    BUILDINGS = {"build_tower": "tower", "build_fort": "fort",
                 "build_barracks": "barracks", "build_market": "market"}
    ACTIONS = frozenset({"capture", "recruit", "move", "attack", "spy", "end_turn", *BUILDINGS})

    def __init__(self, settings=None):
        self.settings = settings

    @staticmethod
    def _fail(code, reason) -> ActionResult:
        return ActionResult(False, reason=reason, code=code)

    @staticmethod
    def _cell(board, cell):
        if (not isinstance(cell, tuple) or len(cell) != 2
                or any(not isinstance(value, int) or isinstance(value, bool) for value in cell)):
            return None
        r, c = cell
        return cell if 0 <= r < board.size and 0 <= c < board.size else None

    @staticmethod
    def _minimum(settings):
        return getattr(settings, "min_garrison", 1)

    @staticmethod
    def _yellow(settings):
        return settings.rules_version >= 2

    @staticmethod
    def _building(state, cell):
        return getattr(state, "buildings", {}).get(cell) or (
            "tower" if cell in state.board.towers else None)

    @classmethod
    def _defense(cls, state, target):
        row, col = target
        return defense_modifiers(state.settings, state.board.terrain[row][col], cls._building(state, target))

    def validate(self, state, action: Action) -> ActionResult:
        """Проверка без мутации, денежных расходов, журнала или случайности."""
        if not isinstance(action, Action):
            return self._fail("invalid_action", "Некорректный приказ.")
        if not isinstance(action.kind, str) or action.kind not in self.ACTIONS:
            return self._fail("unknown_action", "Неизвестный приказ.")
        if state.phase == "finished":
            return self._fail("game_over", "Партия или учебная задача уже завершена.")
        if state.phase == "handoff":
            return self._fail("handoff", "Сначала передайте ход следующему игроку.")
        if (not isinstance(action.actor, (str, int)) or isinstance(action.actor, bool)
                or action.actor not in state.factions):
            return self._fail("unknown_actor", "Неизвестная сторона.")
        if action.actor != state.current_actor:
            return self._fail("wrong_turn", "Сейчас ход другой стороны.")
        if action.actor not in state.alive_ids:
            return self._fail("eliminated", "Эта сторона уже выбыла.")
        if len(state.alive_ids) <= 1:
            return self._fail("game_over", "Партия завершена.")
        if self.settings is not None and self.settings != state.settings:
            return self._fail("settings_mismatch", "Правила не соответствуют настройкам этой партии.")
        if not isinstance(action.options, dict):
            return self._fail("invalid_options", "Некорректные параметры приказа.")
        if "unit_type" in action.options and action.options["unit_type"] != state.settings.unit_type:
            return self._fail("unsupported_unit", "Доступна только базовая пехота.")
        if "pillage" in action.options and type(action.options["pillage"]) is not bool:
            return self._fail("invalid_pillage", "Выберите аннексию или разграбление до атаки.")
        if action.options.get("pillage") and action.kind != "attack":
            return self._fail("invalid_pillage", "Разграбление доступно только при атаке вражеского сектора.")
        if "order_id" in action.options and action.kind != "move":
            return self._fail("invalid_order", "Резерв приказа доступен только его точному шагу.")
        if action.kind == "end_turn":
            if any(order.get("status") == "active" and order.get("actor") == action.actor
                   for order in state.orders):
                return self._fail("orders_pending", "Дождитесь выполнения приказов или отмените их.")
            return ActionResult(True)

        board = state.board
        settings = self.settings if self.settings is not None else state.settings
        target = self._cell(board, action.target)
        if target is None:
            return self._fail("invalid_target", "Выберите клетку внутри карты.")
        r, c = target
        passable = board.is_passable(target) if hasattr(board, "is_passable") else board.terrain[r][c] != MOUNTAIN
        if not passable and action.kind != "spy":
            return self._fail("impassable", "Вода и горы непроходимы.")
        owner = board.owner[r][c]
        result = ActionResult(True, target=target)
        if action.kind == "spy":
            if action.source is not None or action.amount is not None:
                return self._fail("invalid_spy", "Для разведки нужны только координаты области.")
            result.cost = settings.spy_cost
        elif action.kind == "capture":
            if owner != NEUTRAL:
                return self._fail("not_neutral", "Захватывать так можно только нейтральную клетку.")
            if not board.has_adjacent_owner(r, c, action.actor):
                return self._fail("not_adjacent", "Нужна соседняя принадлежащая вам клетка.")
            if action.amount is not None and (type(action.amount) is not int or action.amount != 1):
                return self._fail("invalid_amount", "Захват размещает один отряд.")
            result.cost, result.amount = capture_price(settings, board.terrain[r][c]), 1
        elif action.kind == "recruit":
            if owner != action.actor:
                return self._fail("not_owned", "Нанимать можно только на своей клетке.")
            if action.amount is not None and (type(action.amount) is not int or action.amount != 1):
                return self._fail("invalid_amount", "Один приказ найма добавляет один отряд.")
            result.cost, result.amount = settings.recruit_cost, 1
            if self._yellow(settings) and self._building(state, target) == "barracks":
                result.cost = max(1, result.cost - 1)
        elif action.kind in self.BUILDINGS:
            if action.kind != "build_tower" and not self._yellow(settings):
                return self._fail("unsupported_rules", "Эта постройка недоступна по правилам сохранённой партии.")
            if owner != action.actor:
                return self._fail("not_owned", "Строить можно только на своей клетке.")
            occupied = self._building(state, target)
            if occupied:
                names = {"tower": "сторожевая башня", "fort": "форт", "barracks": "казарма", "market": "рынок"}
                reason = (f"На этой клетке уже есть {names[occupied]}." if occupied == self.BUILDINGS[action.kind]
                          else "В секторе одно место для постройки; оно уже занято.")
                return self._fail("already_built", reason)
            if self._yellow(settings) and state.ruins.get(target) and not state.ruins[target]["used"]:
                return self._fail("unexplored_ruin", "Сначала исследуйте руины; строить можно после получения награды.")
            if action.amount is not None:
                return self._fail("invalid_amount", "Для постройки не задаётся число отрядов.")
            result.cost = getattr(settings, self.BUILDINGS[action.kind] + "_cost")
        else:
            source = action.source
            if source is None and action.kind == "attack":
                from .orders import reserved_at
                candidates = [cell for cell in board.neighbors(r, c)
                              if board.owner[cell[0]][cell[1]] == action.actor
                              and board.power[cell[0]][cell[1]] - self._minimum(settings)
                              - reserved_at(state, action.actor, cell) > 0]
                source = max(candidates, key=lambda cell: board.power[cell[0]][cell[1]]
                             - reserved_at(state, action.actor, cell)) if candidates else None
            source = self._cell(board, source)
            if source is None:
                return self._fail("invalid_source", "Выберите клетку с вашей армией.")
            sr, sc = source
            if board.owner[sr][sc] != action.actor:
                return self._fail("not_owned_source", "Исходная клетка должна принадлежать вам.")
            if target not in board.neighbors(sr, sc):
                return self._fail("not_adjacent", "Цель должна быть соседней проходимой клеткой.")
            if action.kind == "move" and owner != action.actor:
                return self._fail("not_owned", "Переброска возможна только на свою клетку.")
            if action.kind == "attack" and (owner == NEUTRAL or owner == action.actor):
                return self._fail("not_enemy", "Атаковать можно только вражескую клетку.")
            if (action.kind == "attack" and action.options.get("pillage")
                    and state.pillage.get(target, {}).get("claimed")):
                return self._fail("already_pillaged", "Сектор уже разграблен. Выберите аннексию: повторной добычи нет.")
            from .orders import authorized_order, reserved_at
            route_order = authorized_order(state, action) if "order_id" in action.options else None
            if "order_id" in action.options and route_order is None:
                return self._fail("invalid_order", "Шаг не соответствует активному приказу.")
            excluded = route_order["id"] if route_order is not None else None
            available = (board.power[sr][sc] - self._minimum(settings)
                         - reserved_at(state, action.actor, source, excluded))
            amount = available if action.amount is None else action.amount
            if type(amount) is not int or amount < 1 or amount > available:
                return self._fail("invalid_amount", "Нужен хотя бы один отряд; в источнике должен остаться гарнизон1.")
            result.source, result.amount = source, amount
        if state.factions[action.actor].gold < result.cost:
            result.ok, result.code = False, "insufficient_gold"
            result.reason = f"Нужно {result.cost} монет."
        return result

    def forecast(self, state, action: Action) -> ActionResult:
        result = self.validate(state, action)
        if (isinstance(action, Action) and action.kind == "build_market"
                and (result.ok or result.code == "insufficient_gold")
                and hasattr(state, "preview_building_income")):
            result.income_preview = state.preview_building_income(action.actor, result.target, "market")
        if result.ok and action.kind == "attack":
            sr, sc = result.source
            r, c = result.target
            settings = self.settings if self.settings is not None else state.settings
            multiplier, notes = self._defense(state, result.target)
            result.combat = calculate_combat(
                state.board.power[sr][sc], state.board.power[r][c],
                result.amount, self._minimum(settings), defense_multiplier=multiplier,
                defense_notes=notes)
        if result.ok and action.kind in {"capture", "attack"}:
            captured = action.kind == "capture" or result.combat.captured
            result.final_target_power = 1 if action.kind == "capture" else result.combat.target_remaining
            if captured:
                result.reward_preview = preview_ruin_reward(
                    state.ruins.get(result.target), result.final_target_power)
                notes = []
                if result.reward_preview is not None:
                    result.final_target_power = result.reward_preview["power_after"]
                    notes.append(result.reward_preview["note"])
                if action.kind == "attack" and action.options.get("pillage"):
                    settings = self.settings if self.settings is not None else state.settings
                    result.pillage_preview = {"loot": settings.pillage_loot, "remaining": settings.pillage_turns}
                    notes.append(f"Разграбление: +{settings.pillage_loot} монет; "
                                 f"доход сектора пропущен на {settings.pillage_turns} начисления.")
                result.reward_note = " ".join(notes)
        return result

    def apply(self, state, action: Action) -> ActionResult:
        """Одна проверка/транзакция. В журнал пишет только state.emit, не UI."""
        result = self.forecast(state, action)
        if not result.ok:
            return result
        from .intel import begin_action
        from .statistics import ensure_stats
        ensure_stats(state)
        journal_start = len(state.events)
        completed_turn = state.turn_number
        previous_context = getattr(state, "_knowledge_context", None)
        context = begin_action(state, action)
        state._knowledge_context = context
        try:
            result = self._apply_validated(state, action, result, context)
            if not getattr(state, "_planning_only", False):
                if action.kind == "attack":
                    from .statistics import record_combat
                    for index, event in enumerate(state.events[journal_start:], journal_start + 1):
                        if event.kind == "attack":
                            record_combat(state, action.actor, event.payload["defender"],
                                          result.combat, event_token=index)
                            break
                if state.scenario:
                    from .scenarios import evaluate_scenario
                    evaluate_scenario(state,
                                      completed_actor=action.actor if action.kind == "end_turn" else None,
                                      completed_turn=completed_turn if action.kind == "end_turn" else None)
                from .statistics import finalize_game
                finalize_game(state)
            # Включает также enemy_spotted и события приказов, которые уже
            # добавлены через emit. Ничего повторно не записываем в журнал.
            result.events = list(state.events[journal_start:])
            return result
        finally:
            state._knowledge_context = previous_context

    def _apply_validated(self, state, action, result, context):
        if action.kind == "end_turn":
            return self._end_turn(state, action, result, context)
        board = state.board
        route_order = None
        if "order_id" in action.options:
            from .orders import authorized_order
            route_order = authorized_order(state, action)
        r, c = result.target
        owner_before, power_before = board.owner[r][c], board.power[r][c]
        living_before = set(state.alive_ids)
        faction = state.factions[action.actor]
        gold_before = faction.gold
        faction.gold -= result.cost
        payload = {
            "action": action.kind, "source": result.source, "target": result.target,
            "amount": result.amount, "cost": result.cost,
            "gold_before": gold_before, "gold_after": faction.gold,
            "owner_before": owner_before, "power_before": power_before,
            "terrain": board.terrain[r][c],
            "unit_type": getattr(state.settings, "unit_type", "infantry"),
            "round": state.round_number, "turn": state.turn_number,
        }
        event_kind = action.kind
        if action.kind == "spy":
            from .intel import add_spy
            spy = add_spy(state, action.actor, result.target)
            payload.update(center=spy["center"], radius=spy["radius"], expires_on=spy["expires_on"])
        elif action.kind == "capture":
            board.set_owner(r, c, action.actor)
            board.set_power(r, c, 1)
        elif action.kind == "recruit":
            board.set_power(r, c, power_before + 1)
        elif action.kind in self.BUILDINGS:
            building = self.BUILDINGS[action.kind]
            if hasattr(state, "set_building"):
                state.set_building(result.target, building)
            else:
                board.towers.add(result.target)
                board.world_revision += 1
                board.dirty_cells.add(result.target)
            event_kind = "build"
            payload["building"] = building
        elif action.kind == "move":
            sr, sc = result.source
            payload["source_before"] = board.power[sr][sc]
            board.set_power(sr, sc, board.power[sr][sc] - result.amount)
            board.set_power(r, c, power_before + result.amount)
            payload["source_after"] = board.power[sr][sc]
        elif action.kind == "attack":
            sr, sc = result.source
            combat = result.combat
            board.set_power(sr, sc, combat.source_remaining)
            if combat.captured:
                board.set_owner(r, c, action.actor)
            board.set_power(r, c, combat.target_remaining)
            payload.update(
                captured=combat.captured, source_before=combat.attacker_before,
                source_after=combat.source_remaining,
                attacker_losses=combat.attacker_losses, defender_losses=combat.defender_losses,
                defender=owner_before,
            )
            payload["pillage"] = bool(action.options.get("pillage"))
        rewards = []
        successfully_captured = (action.kind == "capture" or
                                 action.kind == "attack" and result.combat.captured)
        if successfully_captured:
            reward = self._grant_ruin_reward(state, action.actor, result.target)
            if reward is not None:
                rewards.append(reward)
            if action.kind == "attack" and action.options.get("pillage"):
                state.set_pillage(result.target, state.settings.pillage_turns, claimed=True)
                before_loot = faction.gold
                faction.gold += state.settings.pillage_loot
                rewards.append({
                    "reward_kind": "pillage", "amount": state.settings.pillage_loot,
                    "gold_before": before_loot, "gold_after": faction.gold,
                    "remaining": state.settings.pillage_turns,
                })
            result.final_target_power = board.power[r][c]
        payload.update(owner_after=board.owner[r][c], power_after=board.power[r][c])
        if hasattr(state, "refresh_economy"):
            state.refresh_economy()
        from .intel import refresh_after_action
        refresh_after_action(state, context)
        result.events.append(state.emit(event_kind, actor=action.actor, cell=result.target, payload=payload))
        for reward in rewards:
            reward.update(round=state.round_number, turn=state.turn_number)
            result.events.append(state.emit("reward", actor=action.actor, cell=result.target, payload=reward))
        if route_order is not None:
            from .orders import commit_order_move
            result.events.extend(commit_order_move(state, route_order))
        if action.kind == "recruit":
            from .orders import dispatch_recruit
            result.events.extend(dispatch_recruit(state, action.actor, result.target, result.amount))
        for faction_id in state.turn_order:
            if faction_id in living_before and faction_id not in state.alive_ids:
                result.events.append(state.emit(
                    "eliminated", actor=faction_id, cell=result.target,
                    payload={"by": action.actor, "round": state.round_number, "turn": state.turn_number}))
        if len(living_before) > 1 and len(state.alive_ids) == 1:
            result.winner = state.alive_ids[0]
            state.phase = "finished"
            result.events.append(state.emit("victory", actor=result.winner, cell=result.target,
                                            payload={"round": state.round_number, "turn": state.turn_number}))
        if action.kind == "attack":
            from .orders import OrdersEngine
            for stopped in OrdersEngine(state, self).reconcile():
                result.events.extend(stopped.events)
        return result

    @staticmethod
    def _grant_ruin_reward(state, actor, cell):
        record = state.ruins.get(cell)
        if record is None or record["used"]:
            return None
        # Использована ДО выдачи. Перезагрузка и повторный захват не выдают
        # награду снова, даже если территория позже меняет владельца.
        record["used"] = True
        state.mark_object_changed(cell)
        kind, amount = record["kind"], record["amount"]
        reward = {"reward_kind": kind, "amount": amount, "reason": "ruins"}
        if kind == "gold":
            faction = state.factions[actor]
            reward["gold_before"] = faction.gold
            faction.gold += amount
            reward["gold_after"] = faction.gold
        elif kind == "reinforcement":
            r, c = cell
            reward.update(power_before=state.board.power[r][c],
                          power_after=state.board.power[r][c] + amount, unit_type="infantry")
            state.board.set_power(r, c, state.board.power[r][c] + amount)
        elif kind == "intel":
            from .intel import grant_ruin_intel
            spy = grant_ruin_intel(state, actor, cell)
            reward.update(center=spy["center"], radius=spy["radius"], expires_on=spy["expires_on"])
        else:
            raise ValueError("Неизвестная награда руин.")
        return reward

    def _end_turn(self, state, action, result, context=None):
        previous = state.current_actor
        from .statistics import record_completed_turn
        record_completed_turn(state, previous)
        state.advance_turn()
        incoming = state.current_actor
        from .intel import begin_turn, refresh_after_action
        # Истекает в НАЧАЛЕ следующего хода заказчика, включая сохранённые
        # шпионские области и очередь с пропущенными выбывшими сторонами.
        begin_turn(state, incoming)
        if hasattr(state, "begin_world_turn"):
            world_turn = state.begin_world_turn(incoming)
            if world_turn["losses"]:
                result.events.append(state.emit("attrition", actor=incoming,
                                                cell=world_turn["cells"][0], payload=world_turn))
        faction = state.factions[incoming]
        before = faction.gold
        income_breakdown = state.income_breakdown(incoming) if hasattr(state, "income_breakdown") else None
        income = state.board.calc_income(incoming)
        faction.gold += income
        # Третья подавленная возможность ещё не даёт денег. Только после неё
        # remaining=0 открывает обычный доход для СЛЕДУЮЩЕГО начисления.
        pillage_ticks = state.tick_pillage(incoming) if state.pillage else []
        refresh_after_action(state, context)
        result.events.append(state.emit(
            "turn", actor=incoming, payload={
                "previous": previous, "next": incoming, "income": income,
                "gold_before": before, "gold_after": faction.gold,
                "round": state.round_number, "turn": state.turn_number,
                "pillage_ticks": pillage_ticks,
                **({"income_breakdown": income_breakdown} if income_breakdown is not None else {}),
            }))
        return result

    def end_turn(self, state):
        return self.apply(state, Action("end_turn", state.current_actor))
