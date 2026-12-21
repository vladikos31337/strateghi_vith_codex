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
    effective_attack: int | None = None
    raw_attack_numerator: int = 0
    raw_attack_denominator: int = 1
    raw_defense_numerator: int = 0
    raw_defense_denominator: int = 1
    attacker_selection: tuple = ()
    defender_selection: tuple = ()
    attacker_survivors: tuple = ()
    defender_survivors: tuple = ()
    attacker_lost: tuple = ()
    defender_lost: tuple = ()
    support: tuple = ()
    flank_percent: float = 0
    attack_notes: tuple[str, ...] = ()

    @property
    def target_remaining(self) -> int:
        return self.attacker_remaining if self.captured else self.defender_remaining

    @property
    def attack_power(self) -> int:
        return self.committed if self.effective_attack is None else self.effective_attack

    @property
    def defense_power(self) -> int:
        return self.defender_before if self.effective_defense is None else self.effective_defense

    @property
    def unit_type(self) -> str:
        kinds = {item["type"] for item in self.attacker_selection}
        return next(iter(kinds)) if len(kinds) == 1 else "mixed" if kinds else "infantry"

    @property
    def support_cells(self):
        return tuple(cell for cell, _ in self.support)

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


def recruit_price(settings, terrain_building, unit_type="infantry"):
    price = settings.recruit_cost if unit_type == "infantry" else getattr(settings, unit_type + "_cost")
    return max(1, price - (1 if terrain_building == "barracks" and settings.rules_version >= 2 else 0))


def recruit_quote(settings, terrain_building, unit_type="infantry"):
    base = settings.recruit_cost if unit_type == "infantry" else getattr(settings, unit_type + "_cost")
    final = recruit_price(settings, terrain_building, unit_type)
    return {"base": base, "discount": base - final, "final": final, "unit_type": unit_type}


def supercover_line(source, target):
    """Integer center-to-center supercover, including both corner-touch cells."""
    y, x = source
    dy, dx = target[0] - y, target[1] - x
    ny, nx, iy, ix = abs(dy), abs(dx), 0, 0
    sy, sx = (1 if dy > 0 else -1), (1 if dx > 0 else -1)
    result = [tuple(source)]
    while ix < nx or iy < ny:
        decision = (1 + 2 * ix) * ny - (1 + 2 * iy) * nx
        if decision == 0:
            for cell in ((y, x + sx), (y + sy, x)):
                if cell not in result:
                    result.append(cell)
            x, y, ix, iy = x + sx, y + sy, ix + 1, iy + 1
        elif decision < 0:
            x, ix = x + sx, ix + 1
        else:
            y, iy = y + sy, iy + 1
        if (y, x) not in result:
            result.append((y, x))
    return tuple(result)


def line_of_fire(state, actor, source, target):
    from .intel import UNKNOWN, action_view
    view = action_view(state, actor)
    cells = supercover_line(source, target)
    middle = tuple(cell for cell in cells if cell not in (tuple(source), tuple(target)))
    # All knowledge is checked before any intermediate terrain is consulted.
    if any(view.status(cell) == UNKNOWN for cell in middle):
        return cells, False, "Нет данных о линии огня."
    if any(view.terrain[r][c] == MOUNTAIN for r, c in middle):
        return cells, True, "Горы перекрывают линию огня."
    return cells, True, ""


def _count(segments):
    return sum(item["count"] for item in segments)


def _ceil(value):
    return (value.numerator + value.denominator - 1) // value.denominator


def _veteran(settings, item):
    return (Fraction(1) + Fraction(str(getattr(settings, "veteran_bonus", .1)))) \
        if item["xp"] >= getattr(settings, "veteran_xp", 3) else Fraction(1)


def _percent(value):
    return f"{float(Fraction(str(value)) * 100):g}"


def _attack_unit_strength(settings, item, building):
    value = Fraction(*defaults.MELEE_WEIGHTS[item["type"]]) * _veteran(settings, item)
    if item["type"] == "cavalry":
        value *= (1 - Fraction(str(settings.cavalry_fort_penalty)) if building == "fort" else
                  1 + Fraction(str(settings.cavalry_charge_bonus)) if not item["charge_used"] else 1)
    return value


def _automatic_melee_selection(state, actor, source, target, amount, excluded=None):
    """Best known contribution, using only own groups and permitted target data."""
    from .armies import select_troops, selection_key
    from .intel import action_view
    free = select_troops(state, actor, source, leave_garrison=False, exclude_order_id=excluded)
    available = _count(free) - state.settings.min_garrison
    needed = available if amount is None else amount
    if type(needed) is not int or not 1 <= needed <= available:
        raise ValueError("Нужно оставить гарнизон1 и чужие резервы.")
    building = (getattr(action_view(state, actor), "buildings", None) or {}).get(target)
    result = []
    for item in sorted(free, key=lambda group: (-_attack_unit_strength(state.settings, group, building), selection_key(group))):
        take = min(needed, item["count"])
        if take:
            result.append({**item, "count": take})
            needed -= take
        if not needed:
            break
    return tuple(result)


def calculate_mixed_combat(settings, attacker_before, attackers, defenders, *, terrain,
                           building=None, support=()):
    """Pure compact-cohort forecast; actual execution commits these exact records."""
    from .armies import evolve_segments, split_losses
    multiplier, defense_notes = defense_modifiers(settings, terrain, building)
    yellow = settings.rules_version >= 2
    attack, defense = Fraction(0), Fraction(0)
    attack_notes = []
    if yellow and any(item["xp"] >= getattr(settings, "veteran_xp", 3) for item in attackers):
        attack_notes.append(f"Ветераны: +{_percent(settings.veteran_bonus)}% только к своему вкладу")
    if yellow and any(item["type"] in {"archer", "artillery"} for item in attackers):
        attack_notes.append("Лучники и артиллерия в ближнем бою: ½ силы")
    for item in attackers:
        value = item["count"] * (_attack_unit_strength(settings, item, building) if yellow else 1)
        if yellow and item["type"] == "cavalry":
            if building == "fort":
                attack_notes.append(f"Кавалерия против форта −{_percent(settings.cavalry_fort_penalty)}%")
            elif not item["charge_used"]:
                attack_notes.append(f"Натиск кавалерии +{_percent(settings.cavalry_charge_bonus)}%")
        attack += value
    flank = Fraction(str(getattr(settings, "flank_bonus", .25))) if yellow and len(support) >= 3 else Fraction(0)
    if flank:
        attack *= 1 + flank
        attack_notes.append(f"Фланг +{_percent(settings.flank_bonus)}%")
    for item in defenders:
        weight = Fraction(*defaults.MELEE_WEIGHTS[item["type"]]) if yellow else Fraction(1)
        defense += item["count"] * weight * (_veteran(settings, item) if yellow else 1)
    defense *= multiplier
    defense_notes = list(defense_notes)
    if yellow and any(item["xp"] >= getattr(settings, "veteran_xp", 3) for item in defenders):
        defense_notes.append(f"Ветераны: +{_percent(settings.veteran_bonus)}% только к своему вкладу")
    if yellow and any(item["type"] in {"archer", "artillery"} for item in defenders):
        defense_notes.append("Лучники и артиллерия в ближнем бою: ½ защиты")
    a, d, na, nd = _ceil(attack), _ceil(defense), _count(attackers), _count(defenders)
    captured = a > d
    lost_a = min(na - 1, int(na * d / attack)) if captured else na
    lost_d = nd if captured else min(nd - 1, int(nd * a / defense)) if defense else 0
    alive_a, dead_a = split_losses(attackers, lost_a)
    alive_d, dead_d = split_losses(defenders, lost_d)
    xp = 1 if yellow and lost_a + lost_d else 0
    evolved_a = []
    for item in alive_a:
        charge = True if yellow and item["type"] == "cavalry" and building != "fort" else None
        evolved_a.extend(evolve_segments((item,), xp_delta=xp, charge_used=charge))
    alive_d = evolve_segments(alive_d, xp_delta=xp)
    return CombatForecast(
        attacker_before, nd, na, attacker_before - na, _count(evolved_a), _count(alive_d), captured,
        lost_a, lost_d, effective_defense=d if multiplier != 1 or d != nd else None,
        defense_multiplier_numerator=multiplier.numerator, defense_multiplier_denominator=multiplier.denominator,
        defense_notes=tuple(defense_notes), effective_attack=a if a != na else None,
        raw_attack_numerator=attack.numerator, raw_attack_denominator=attack.denominator,
        raw_defense_numerator=defense.numerator, raw_defense_denominator=defense.denominator,
        attacker_selection=tuple(attackers), defender_selection=tuple(defenders),
        attacker_survivors=tuple(evolved_a), defender_survivors=tuple(alive_d),
        attacker_lost=tuple(dead_a), defender_lost=tuple(dead_d), support=tuple(support) if flank else (),
        flank_percent=float(flank * 100), attack_notes=tuple(dict.fromkeys(attack_notes)))


@dataclass(frozen=True)
class RangedForecast:
    source_before: int
    defender_before: int
    committed: int
    damage: int
    defender_remaining: int
    participants: tuple
    defenders: tuple
    shooter_survivors: tuple
    defender_survivors: tuple
    defender_lost: tuple
    line_cells: tuple
    known_line: bool = True
    notes: tuple = ()

    @property
    def target_remaining(self):
        return self.defender_remaining

    @property
    def source_remaining(self):
        return self.source_before

    @property
    def attacker_losses(self):
        return 0

    @property
    def defender_losses(self):
        return self.damage


def calculate_ranged_combat(settings, source_before, shooters, defenders, *, terrain,
                            building=None, line_cells=()):
    from .armies import evolve_segments, split_losses
    forest = Fraction(str(settings.forest_defense_bonus)) if terrain == defaults.FOREST else Fraction(0)
    fort = Fraction(str(settings.fort_defense_bonus)) if building == "fort" else Fraction(0)
    damage = Fraction(0)
    for item in shooters:
        raw = Fraction(str(getattr(settings, item["type"] + "_damage", .5 if item["type"] == "archer" else 1)))
        denominator = 1 + forest + (fort if item["type"] == "archer" else 0)
        damage += item["count"] * raw * _veteran(settings, item) / denominator
    count = _count(defenders)
    veterans = sum(item["count"] for item in defenders if item["xp"] >= getattr(settings, "veteran_xp", 3))
    damage /= 1 + Fraction(str(getattr(settings, "veteran_bonus", .1))) * Fraction(veterans, count)
    losses = min(count - 1, damage.numerator // damage.denominator)
    survivors, lost = split_losses(defenders, losses)
    xp = int(losses > 0)
    return RangedForecast(source_before, count, _count(shooters), losses, count - losses,
                          tuple(shooters), tuple(defenders),
                          tuple(evolve_segments(shooters, xp_delta=xp, shot_used=True)),
                          tuple(evolve_segments(survivors, xp_delta=xp)), tuple(lost), tuple(line_cells),
                          notes=(f"Лучники: урон {settings.archer_damage:g}, дальность {settings.archer_range}; "
                                 f"артиллерия: урон {settings.artillery_damage:g}, дальность {settings.artillery_range}, без бонуса форта.",
                                 f"Ветераны: +{_percent(settings.veteran_bonus)}% к своему урону; "
                                 "защита от обстрела зависит от доли ветеранов."))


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
    selection: tuple = ()
    ranged: RangedForecast | None = None
    source_remaining: int | None = None
    refund: int = 0
    upkeep_preview: dict | None = None
    recruit_quote: dict | None = None

    def __bool__(self):
        return self.ok


class Rules:
    BUILDINGS = {"build_tower": "tower", "build_fort": "fort",
                 "build_barracks": "barracks", "build_market": "market"}
    LOGISTICS = frozenset({"set_logistics", "pause_logistics", "cancel_logistics"})
    ACTIONS = frozenset({"capture", "recruit", "undo_recruit", "move", "attack", "shoot", "spy", "end_turn", *BUILDINGS, *LOGISTICS})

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

    @staticmethod
    def mark_dependent_garrison(state, actor, cell, *, excluded_order_id=None, supporters=()):
        """Commit-only dependency: a temporary hired guard enabled another action."""
        receipt = getattr(state, "last_recruits", {}).get(actor)
        if (not receipt or receipt["consumed"] or receipt["turn_number"] != state.turn_number
                or tuple(receipt["cell"]) != tuple(cell)):
            return
        from .armies import mark_used, select_troops
        try:
            free = select_troops(state, actor, cell, leave_garrison=False, exclude_order_id=excluded_order_id)
            if _count(free) - _count(supporters) != state.settings.min_garrison:
                return
            newborn = select_troops(state, actor, cell, 1, selection=receipt["troops"],
                                     leave_garrison=False, exclude_order_id=excluded_order_id)
        except ValueError:
            return
        for fresh in newborn:
            if any(tuple(item["lot_id"]) == tuple(fresh["lot_id"])
                   and item["offset"] < fresh["offset"] + fresh["count"]
                   and fresh["offset"] < item["offset"] + item["count"] for item in supporters):
                return
        mark_used(state, newborn, "dependent_garrison")

    def _support(self, state, actor, source, target, attackers):
        if not self._yellow(state.settings) or not hasattr(state.board, "armies"):
            return ()
        from .armies import select_troops
        support = [(source, tuple(attackers))]
        for cell in state.board.neighbors(*target):
            if cell == source or state.board.owner[cell[0]][cell[1]] != actor:
                continue
            try:
                chosen = select_troops(state, actor, cell, 1)
            except ValueError:
                continue
            support.append((cell, tuple(chosen)))
        return tuple(support) if len(support) >= 3 else ()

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
        if hasattr(state, "turn_phases"):
            from .turns import pending_turn_phases
            if pending_turn_phases(state):
                return self._fail("turn_preparing", "Сначала завершите подготовку текущего хода.")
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
        unit_type = action.options.get("unit_type", "infantry")
        if (unit_type not in getattr(defaults, "UNIT_TYPES", ("infantry",))
                or not self._yellow(state.settings) and unit_type != "infantry"
                or action.kind != "recruit" and unit_type != "infantry"):
            return self._fail("unsupported_unit", "Этот класс войск недоступен для приказа.")
        if any(key in action.options for key in ("selection", "composition")) and action.kind not in {"move", "attack", "shoot"}:
            return self._fail("invalid_selection", "Состав задаётся только для переброски, атаки или обстрела.")
        if "pillage" in action.options and type(action.options["pillage"]) is not bool:
            return self._fail("invalid_pillage", "Выберите аннексию или разграбление до атаки.")
        if action.options.get("pillage") and action.kind != "attack":
            return self._fail("invalid_pillage", "Разграбление доступно только при атаке вражеского сектора.")
        if "order_id" in action.options and action.kind != "move":
            return self._fail("invalid_order", "Резерв приказа доступен только его точному шагу.")
        if action.kind == "end_turn":
            limit = action.options.get("begin_phases")
            if limit is not None and (type(limit) is not int or limit < 0):
                return self._fail("invalid_phase_limit", "Некорректная граница подготовки хода.")
            if any(order.get("status") == "active" and order.get("actor") == action.actor
                   for order in state.orders):
                return self._fail("orders_pending", "Дождитесь выполнения приказов или отмените их.")
            return ActionResult(True)

        if action.kind == "undo_recruit":
            if not self._yellow(state.settings):
                return self._fail("unsupported_rules", "Отмена найма недоступна по старым правилам.")
            if action.source is not None or action.target is not None or action.amount is not None:
                return self._fail("invalid_undo", "Отменяется только последний успешный найм этого хода.")
            receipt = getattr(state, "last_recruits", {}).get(action.actor)
            if not receipt or receipt["turn_number"] != state.turn_number or receipt["consumed"]:
                return self._fail("no_recruit", "Нет последнего неотменённого найма в этом ходу.")
            usages = [reason for ref in receipt["troops"]
                      for reason in state.recruit_usage.get(tuple(ref["lot_id"]), ())]
            if usages:
                reason = ("Пополнение использовано как обязательный гарнизон." if "dependent_garrison" in usages
                          else "Пополнение уже участвовало в действии или резервировалось; отмена недоступна.")
                return self._fail("recruit_used", reason)
            from .armies import select_troops
            try:
                selected = select_troops(state, action.actor, receipt["cell"], 1, selection=receipt["troops"])
            except ValueError:
                return self._fail("recruit_used", "Нельзя убрать именно это пополнение и сохранить гарнизон1.")
            if any(item["recruit_id"] is None or tuple(item["recruit_id"]) != tuple(item["lot_id"])
                   or item["xp"] != 0 or item["shot_used"] or item["charge_used"] for item in selected):
                return self._fail("recruit_used", "Отмена доступна только исходному неиспользованному пополнению.")
            return ActionResult(True, source=tuple(receipt["cell"]), target=tuple(receipt["cell"]),
                                amount=1, selection=tuple(selected), refund=receipt["paid"],
                                unit_type=receipt["unit_type"],
                                source_remaining=state.board.power[receipt["cell"][0]][receipt["cell"][1]] - 1)

        if action.kind in self.LOGISTICS:
            from .orders import OrdersEngine
            engine = OrdersEngine(state, self)
            if action.kind == "set_logistics":
                checked = engine.validate_logistics(action.actor, action.source, action.target,
                            action.options.get("reserve"), enabled=action.options.get("enabled", True))
            else:
                paused = action.options.get("paused", True)
                if type(paused) is not bool:
                    return self._fail("invalid_enabled", "Выберите состояние паузы.")
                checked = engine.validate_logistics(action.actor, action.source,
                    operation="cancel" if action.kind == "cancel_logistics" else "pause", enabled=not paused)
            if not checked.ok:
                return self._fail(checked.code, checked.reason)
            return ActionResult(True, source=tuple(action.source),
                                target=tuple(action.target) if action.target is not None else tuple(action.source))

        board = state.board
        settings = self.settings if self.settings is not None else state.settings
        target = self._cell(board, action.target)
        if target is None:
            return self._fail("invalid_target", "Выберите клетку внутри карты.")
        r, c = target
        if action.kind == "shoot":
            if not self._yellow(settings):
                return self._fail("unsupported_rules", "Обстрел недоступен по правилам сохранённой партии.")
            from .intel import VISIBLE, action_view
            projection = action_view(state, action.actor)
            if projection.status(target) != VISIBLE:
                return self._fail("no_intel", "Обстрел требует текущих сведений о вражеском секторе.")
            if projection.owner[r][c] in (NEUTRAL, action.actor):
                return self._fail("not_enemy", "Обстрел возможен только по видимому вражескому сектору.")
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
            building = self._building(state, target)
            if unit_type != "infantry" and building != "barracks":
                return self._fail("barracks_required", "Этот класс нанимается только в казарме.")
            result.cost, result.amount, result.unit_type = recruit_price(settings, building, unit_type), 1, unit_type
            result.recruit_quote = recruit_quote(settings, building, unit_type)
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
            if action.kind != "shoot" and target not in board.neighbors(sr, sc):
                return self._fail("not_adjacent", "Цель должна быть соседней проходимой клеткой.")
            if action.kind == "move" and owner != action.actor:
                return self._fail("not_owned", "Переброска возможна только на свою клетку.")
            if action.kind in {"attack", "shoot"} and (owner == NEUTRAL or owner == action.actor):
                return self._fail("not_enemy", "Атаковать можно только вражескую клетку.")
            if (action.kind == "attack" and action.options.get("pillage")
                    and state.pillage.get(target, {}).get("claimed")):
                return self._fail("already_pillaged", "Сектор уже разграблен. Выберите аннексию: повторной добычи нет.")
            from .orders import authorized_order, reserved_at
            route_order = authorized_order(state, action) if "order_id" in action.options else None
            if "order_id" in action.options and route_order is None:
                return self._fail("invalid_order", "Шаг не соответствует активному приказу.")
            excluded = route_order["id"] if route_order is not None else None
            if hasattr(board, "armies"):
                from .armies import select_troops
                selection = action.options.get("selection")
                if route_order is not None:
                    selection = route_order.get("troops", selection)
                allowed = None
                if action.kind == "shoot":
                    distance = abs(sr - r) + abs(sc - c)
                    allowed = [kind for kind in ("archer", "artillery")
                               if 1 <= distance <= getattr(settings, kind + "_range")]
                    if not allowed:
                        return self._fail("out_of_range", "Цель вне дальности обстрела.")
                    _, _, reason = line_of_fire(state, action.actor, source, target)
                    if reason:
                        return self._fail("no_line_of_fire", reason)
                try:
                    if (action.kind == "attack" and self._yellow(settings) and selection is None
                            and action.options.get("composition") is None):
                        selection = _automatic_melee_selection(state, action.actor, source, target, action.amount, excluded)
                    selected = select_troops(state, action.actor, source, action.amount,
                        action.options.get("composition"), selection=selection, exclude_order_id=excluded,
                        leave_garrison=action.kind != "shoot", allowed_types=allowed,
                        require_shot_ready=action.kind == "shoot")
                except ValueError as error:
                    return self._fail("invalid_amount", str(error))
                result.selection, amount = tuple(selected), _count(selected)
                classes = {item["type"] for item in selected}
                result.unit_type = next(iter(classes)) if len(classes) == 1 else "mixed"
            else:
                available = (board.power[sr][sc] - self._minimum(settings)
                             - reserved_at(state, action.actor, source, excluded))
                amount = available if action.amount is None else action.amount
                if type(amount) is not int or amount < 1 or amount > available:
                    return self._fail("invalid_amount", "Нужен хотя бы один отряд; в источнике должен остаться гарнизон1.")
            result.source, result.amount = source, amount
            result.source_remaining = board.power[sr][sc] - (0 if action.kind == "shoot" else amount)
        if state.factions[action.actor].gold < result.cost:
            result.ok, result.code = False, "insufficient_gold"
            result.reason = f"Нужно {result.cost} монет."
        return result

    def forecast(self, state, action: Action) -> ActionResult:
        result = self.validate(state, action)
        if result.ok and action.kind in {"recruit", "undo_recruit", "end_turn"}:
            from .economy import forecast_upkeep, income_quote
            articles = income_quote(state, action.actor)
            income = articles["total"]
            after_action = state.factions[action.actor].gold - result.cost + result.refund
            delta = 1 if action.kind == "recruit" else -1 if action.kind == "undo_recruit" else 0
            result.upkeep_preview = {**forecast_upkeep(state, action.actor,
                gold=after_action + income, eligible_base=articles["supplied_base_income"], troops_delta=delta),
                "after_action_gold": after_action, "next_income": income}
        if (isinstance(action, Action) and action.kind == "build_market"
                and (result.ok or result.code == "insufficient_gold")
                and hasattr(state, "preview_building_income")):
            result.income_preview = state.preview_building_income(action.actor, result.target, "market")
        if result.ok and action.kind == "attack":
            sr, sc = result.source
            r, c = result.target
            settings = self.settings if self.settings is not None else state.settings
            if hasattr(state.board, "armies"):
                from .armies import army_at
                result.combat = calculate_mixed_combat(settings, state.board.power[sr][sc], result.selection,
                    army_at(state.board, result.target), terrain=state.board.terrain[r][c],
                    building=self._building(state, result.target),
                    support=self._support(state, action.actor, result.source, result.target, result.selection))
            else:
                multiplier, notes = self._defense(state, result.target)
                result.combat = calculate_combat(
                    state.board.power[sr][sc], state.board.power[r][c],
                    result.amount, self._minimum(settings), defense_multiplier=multiplier,
                    defense_notes=notes)
        if result.ok and action.kind == "shoot":
            from .armies import army_at
            r, c = result.target
            result.ranged = calculate_ranged_combat(state.settings, state.board.power[result.source[0]][result.source[1]],
                result.selection, army_at(state.board, result.target), terrain=state.board.terrain[r][c],
                building=self._building(state, result.target), line_cells=supercover_line(result.source, result.target))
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
                if action.kind in {"attack", "shoot"}:
                    from .statistics import record_combat
                    for index, event in enumerate(state.events[journal_start:], journal_start + 1):
                        if event.kind == action.kind:
                            record_combat(state, action.actor, event.payload["defender"],
                                          result.combat if action.kind == "attack" else result.ranged, event_token=index)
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
        if action.kind in self.LOGISTICS:
            from .orders import OrdersEngine
            engine = OrdersEngine(state, self)
            if action.kind == "set_logistics":
                applied = engine.set_logistics(action.actor, action.source, action.target,
                                action.options.get("reserve"), enabled=action.options.get("enabled", True))
            elif action.kind == "pause_logistics":
                applied = engine.pause_logistics(action.actor, action.source, action.options.get("paused", True))
            else:
                applied = engine.cancel_logistics(action.actor, action.source)
            result.events.extend(applied.events)
            return result
        if action.kind == "undo_recruit":
            from .armies import remove_troops
            receipt = state.last_recruits[action.actor]
            receipt["consumed"] = True
            receipt["reason"] = "Найм отменён."
            state.mark_private_changed(action.actor, "hire")
            remove_troops(state.board, result.target, result.selection)
            faction = state.factions[action.actor]
            before = faction.gold
            faction.gold += result.refund
            from .intel import refresh_after_action
            refresh_after_action(state, context)
            result.events.append(state.emit("refund", action.actor, result.target,
                {"action": "recruit", "amount": 1, "unit_type": receipt["unit_type"],
                 "refund": result.refund, "gold_before": before, "gold_after": faction.gold,
                 "turn": state.turn_number, "round": state.round_number}))
            return result
        board = state.board
        modern = hasattr(board, "armies")
        if modern:
            from .armies import add_recruit, add_troops, mark_used, remove_troops, replace_traits, transfer_troops
        newborn = ()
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
            "unit_type": result.unit_type,
            "round": state.round_number, "turn": state.turn_number,
        }
        event_kind = action.kind
        if action.kind == "spy":
            from .intel import add_spy
            spy = add_spy(state, action.actor, result.target)
            payload.update(center=spy["center"], radius=spy["radius"], expires_on=spy["expires_on"])
        elif action.kind == "capture":
            board.set_owner(r, c, action.actor)
            if modern:
                add_recruit(state, action.actor, result.target, "infantry", 1, provenance=False)
            else:
                board.set_power(r, c, 1)
        elif action.kind == "recruit":
            if modern:
                newborn = add_recruit(state, action.actor, result.target, result.unit_type)
                payload["recruit_id"] = tuple(newborn[0]["lot_id"])
                if self._yellow(state.settings):
                    from .orders import identity_refs
                    state.last_recruits[action.actor] = {
                        "turn_number": state.turn_number, "cell": result.target, "unit_type": result.unit_type,
                        "troops": identity_refs(newborn), "paid": result.cost, "consumed": False, "reason": ""}
                    state.mark_private_changed(action.actor, "hire")
            else:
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
            if modern:
                moved = transfer_troops(board, result.source, result.target, result.selection)
                mark_used(state, moved, "move")
                self.mark_dependent_garrison(state, action.actor, result.source,
                                             excluded_order_id=route_order["id"] if route_order else None)
            else:
                board.set_power(sr, sc, board.power[sr][sc] - result.amount)
                board.set_power(r, c, power_before + result.amount)
            payload["source_after"] = board.power[sr][sc]
        elif action.kind == "attack":
            sr, sc = result.source
            combat = result.combat
            if modern:
                remove_troops(board, result.source, combat.attacker_selection)
                remove_troops(board, result.target, combat.defender_selection)
                if combat.captured:
                    board.set_owner(r, c, action.actor)
                add_troops(board, result.target,
                           combat.attacker_survivors if combat.captured else combat.defender_survivors)
                mark_used(state, (*combat.attacker_selection, *combat.defender_selection), "melee")
                for cell, supporters in combat.support:
                    if cell != result.source:
                        mark_used(state, supporters, "support")
                        self.mark_dependent_garrison(state, action.actor, cell, supporters=supporters)
                self.mark_dependent_garrison(state, action.actor, result.source)
            else:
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
        elif action.kind == "shoot":
            ranged = result.ranged
            replace_traits(board, result.source, ranged.participants, ranged.shooter_survivors)
            remove_troops(board, result.target, ranged.defenders)
            add_troops(board, result.target, ranged.defender_survivors)
            mark_used(state, (*ranged.participants, *ranged.defenders), "shoot")
            payload.update(source_before=ranged.source_before, source_after=ranged.source_before,
                           damage=ranged.damage, attacker_losses=0, defender_losses=ranged.damage,
                           defender=owner_before, captured=False)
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
            result.events.extend(dispatch_recruit(state, action.actor, result.target, result.amount,
                                                  troops=newborn if modern else None))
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
        if action.kind in {"attack", "shoot"}:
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
            if hasattr(state.board, "armies"):
                from .armies import add_recruit
                add_recruit(state, actor, cell, "infantry", amount, provenance=False)
            else:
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
        from .armies import cleanup_turn_provenance
        cleanup_turn_provenance(state, previous)
        state.advance_turn()
        from .turns import ensure_turn_phase
        record = ensure_turn_phase(state)
        record["receipts"].setdefault("world", {"previous": previous})
        resumed = self.resume_begin_turn(state, max_phases=action.options.get("begin_phases"), context=context)
        result.events.extend(resumed.events)
        return result

    def resume_begin_turn(self, state, *, max_phases=None, context=None):
        """Explicit closed-candidate continuation; readers and Ready never call implicitly."""
        from .turns import ensure_turn_phase, mark_turn_phase, pending_turn_phases
        from .intel import begin_action, begin_turn, refresh_after_action
        from .orders import OrdersEngine, prepare_logistics, issue_prepared_logistics
        from .armies import reset_readiness
        from .economy import settle_upkeep
        from .ai_turn import initialize_fresh_ai_context
        if max_phases is not None and (type(max_phases) is not int or max_phases < 0):
            raise ValueError("Граница подготовки должна быть неотрицательным целым числом.")
        if state.phase == "finished":
            return self._fail("game_over", "Партия завершена.")
        actor = state.current_actor
        record = ensure_turn_phase(state, actor)
        journal_start = len(state.events)
        previous_context = getattr(state, "_knowledge_context", None)
        context = context or begin_action(state)
        state._knowledge_context = context
        try:
            phases = pending_turn_phases(state, actor)
            if max_phases is not None:
                phases = phases[:max_phases]
            for phase in phases:
                receipt = {}
                if phase == "world":
                    previous = record["receipts"].get("world", {}).get("previous")
                    begin_turn(state, actor)  # expiry before supply/income/view
                    receipt = state.begin_world_turn(actor)
                    receipt["previous"] = previous
                    refresh_after_action(state, context)
                    if receipt["losses"]:
                        state.emit("attrition", actor, receipt["cells"][0], receipt)
                elif phase == "income":
                    receipt = record["receipts"].get("income")
                    if receipt is None:
                        breakdown = state.income_breakdown(actor)
                        faction = state.factions[actor]
                        before, income = faction.gold, breakdown["total"]
                        faction.gold += income
                        ticks = state.tick_pillage(actor) if state.pillage else []
                        receipt = {"income": income, "eligible_base": breakdown["supplied_base_income"],
                                   "gold_before": before, "gold_after": faction.gold,
                                   "breakdown": breakdown, "pillage_ticks": ticks}
                        record["receipts"]["income"] = receipt
                    refresh_after_action(state, context)
                    if not receipt.get("event_index"):
                        state.emit("turn", actor, payload={
                            "previous": record["receipts"]["world"].get("previous"), "next": actor,
                            "income": receipt["income"], "gold_before": receipt["gold_before"], "gold_after": receipt["gold_after"],
                            "turn": state.turn_number, "round": state.round_number,
                            "pillage_ticks": receipt["pillage_ticks"], "income_breakdown": receipt["breakdown"],
                            "eligible_base": receipt["eligible_base"]})
                        receipt["event_index"] = len(state.events)
                elif phase == "upkeep":
                    base = record["receipts"]["income"]["eligible_base"]
                    receipt = settle_upkeep(state, actor, eligible_base=base)
                    refresh_after_action(state, context)
                    if receipt["enabled"] and not receipt.get("event_index"):
                        state.emit("upkeep", actor, payload={**receipt, "action": "upkeep",
                            "turn": state.turn_number, "round": state.round_number})
                        receipt["event_index"] = len(state.events)
                elif phase == "reconcile":
                    stopped = OrdersEngine(state, self).reconcile()
                    receipt = {"stopped": len(stopped)}
                elif phase == "readiness":
                    receipt = {"reset": bool(reset_readiness(state, actor))}
                elif phase == "ai_budget":
                    initialize_fresh_ai_context(state, actor)
                    receipt = {"initialized": True, "turn": state.turn_number}
                elif phase == "dispatch_prepared":
                    receipt = prepare_logistics(state, actor)
                elif phase == "dispatch_issued":
                    prepared = record["receipts"]["dispatch_prepared"]
                    issue_prepared_logistics(state, actor, prepared)
                    receipt = {"cursor": prepared["cursor"], "issued": sum(
                        entry["status"] == "issued" for entry in prepared["entries"])}
                mark_turn_phase(state, actor, phase, receipt)
            if not pending_turn_phases(state, actor):
                state.phase = state.current_faction.controller
            refresh_after_action(state, context)
            return ActionResult(True, events=list(state.events[journal_start:]), code="turn_preparing" if pending_turn_phases(state) else "")
        finally:
            state._knowledge_context = previous_context

    def end_turn(self, state, *, max_begin_phases=None):
        options = {} if max_begin_phases is None else {"begin_phases": max_begin_phases}
        return self.apply(state, Action("end_turn", state.current_actor, options=options))
