"""Deterministic, resumable faction AI using shared rules and fixed-N routes."""
from __future__ import annotations

import copy
import random
from collections import deque
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from .events import freeze
from .model import BoardModel, Faction, GameState
from .orders import OrdersEngine
from .rules import Action, Rules
from .settings import AI, MINE, MOUNTAIN, NEUTRAL, UNIT_TYPES, terrain_is_passable


def _thaw(value):
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_thaw(item) for item in value]
    return value


def _copy_data(value):
    """Copy model containers, including frozen views, without pickle hooks."""
    if isinstance(value, Mapping):
        return {key: _copy_data(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return tuple(_copy_data(item) for item in value)
    if isinstance(value, list):
        return [_copy_data(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return type(value)(_copy_data(item) for item in value)
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise ValueError("Команда содержит неподдерживаемые данные.")


def _gameplay_settings(settings):
    return {key: value for key, value in asdict(settings).items()
            if key not in {"display_speed", "sound_enabled"}}


@dataclass(frozen=True)
class RouteCommand:
    actor: str | int
    source: tuple[int, int]
    target: tuple[int, int]
    amount: int
    path: tuple = ()
    kind: str = "route"
    composition: object = None
    selection: tuple = ()


@dataclass(frozen=True)
class AISnapshot:
    actor: str | int
    base_revision: int
    settings: object
    faction_ids: tuple
    public_alive_ids: tuple
    turn_order: tuple
    turn_number: int
    round_number: int
    owner: tuple
    power: tuple
    terrain: tuple
    starts: object
    towers: frozenset
    orders: tuple
    rallies: object
    gold: int
    difficulty: str
    personality: str
    memory: object
    rng_state: tuple
    complete_information: bool = True
    visibility: tuple = ()
    ruins: object = None
    pillage: object = None
    known_cells: frozenset = frozenset()
    known_mines: frozenset = frozenset()
    buildings: object = None
    capital: tuple | None = None
    supplied: frozenset = frozenset()
    armies: object = None
    next_lot_id: int = 1
    logistics: object = None
    logistics_next_id: int = 1
    last_recruit: object = None
    recruit_usage: object = None

    @classmethod
    def from_state(cls, state, actor=None):
        actor = state.current_actor if actor is None else actor
        faction = state.factions[actor]
        from .intel import action_view
        view = action_view(state, actor)
        return cls(actor, state.revision, state.settings, view.faction_ids,
                   view.public_alive_ids, tuple(state.turn_order), state.turn_number,
                   state.round_number, view.owner, view.power, view.terrain,
                   freeze(view.starts), view.towers,
                   tuple(freeze(order) for order in state.orders if order.get("actor") == actor),
                   freeze({actor: state.rallies.get(actor, {})}), faction.gold,
                   faction.difficulty, faction.personality,
                   freeze(state.ai_memory.get(actor, {})), state.rng_ai.getstate(),
                   not state.settings.fog_enabled, view.visibility, view.ruins, view.pillage,
                   view.known_cells, view.known_mines, view.buildings, view.capital, view.supplied,
                   view.armies, view.next_lot_id, view.logistics, view.logistics_next_id,
                   view.last_recruit, view.recruit_usage)

    size = property(lambda self: len(self.owner))
    unit_type = property(lambda self: self.settings.unit_type)

    def is_passable(self, cell):
        return (isinstance(cell, (tuple, list)) and len(cell) == 2
                and all(type(value) is int and 0 <= value < self.size for value in cell)
                and terrain_is_passable(self.terrain[cell[0]][cell[1]]))

    def in_bounds(self, cell):
        return (isinstance(cell, (tuple, list)) and len(cell) == 2
                and all(type(value) is int and 0 <= value < self.size for value in cell))

    def status(self, cell):
        if not self.in_bounds(cell):
            return 0
        return self.visibility[cell[0]][cell[1]] if self.visibility else 2


class _PlanningState(GameState):
    @property
    def alive_ids(self):
        # A partial view cannot invent victory merely because enemies are hidden.
        if not getattr(self, "_complete_information", True):
            return self._public_alive_ids
        return super().alive_ids


def _simulation_steps(snapshot, budget):
    if not budget.take():
        return None
    yield
    board = BoardModel(settings=snapshot.settings, faction_ids=snapshot.faction_ids)
    board.owner, board.power, board.terrain = ([list(row) for row in grid]
                                             for grid in (snapshot.owner, snapshot.power, snapshot.terrain))
    for r in range(snapshot.size):
        for c in range(snapshot.size):
            unknown = board.terrain[r][c] == -1
            unseen = bool(snapshot.visibility) and snapshot.visibility[r][c] != 2
            if unknown or (unseen and board.owner[r][c] != snapshot.actor):
                board.owner[r][c], board.power[r][c], board.terrain[r][c] = NEUTRAL, 0, MOUNTAIN
            elif board.power[r][c] is None:
                board.power[r][c] = 0
        if r % 32 == 31:
            if not budget.take():
                return None
            yield
    board.starts, board.towers = dict(snapshot.starts), set(snapshot.towers)
    board.armies = {}
    board.next_lot_ids = dict.fromkeys(snapshot.faction_ids, 1)
    for index, (cell, groups) in enumerate((snapshot.armies or {}).items()):
        if board.owner[cell[0]][cell[1]] is not NEUTRAL:
            # Cohort values are scalar traits and immutable identity tuples.
            # Copy the records directly instead of recursively thawing each key.
            copied = [dict(item) for item in groups]
            board.armies[tuple(cell)] = copied
            for item in copied:
                origin, sequence = item["lot_id"]
                board.next_lot_ids[origin] = max(board.next_lot_ids[origin], sequence + 1)
        if index % 256 == 255:
            if not budget.take():
                return None
            yield
    board.next_lot_ids[snapshot.actor] = snapshot.next_lot_id
    board.rebuild_statistics(refresh_economy=False)
    if not budget.take():
        return None
    yield
    factions = [Faction(who, str(who), "bot", snapshot.gold if who == snapshot.actor else 0,
                        snapshot.difficulty if who == snapshot.actor else "normal",
                        snapshot.personality if who == snapshot.actor else "balanced")
                for who in snapshot.faction_ids]
    state = _PlanningState(board, factions=factions, turn_order=snapshot.turn_order,
                           current_index=snapshot.turn_order.index(snapshot.actor),
                           turn_number=snapshot.turn_number, round_number=snapshot.round_number,
                           defer_economy=True)
    state._complete_information, state._public_alive_ids = snapshot.complete_information, snapshot.public_alive_ids
    state._planning_only = True
    board._planning_only = True
    state._knowledge_source = snapshot
    state.orders = [_thaw(order) for order in snapshot.orders]
    state.ruins = _thaw(snapshot.ruins or {})
    state.pillage = _thaw(snapshot.pillage or {})
    state.buildings = {tuple(cell): kind for cell, kind in (snapshot.buildings or {}).items()
                       if board.is_passable(cell) and board.owner[cell[0]][cell[1]] is not NEUTRAL}
    state.capitals = {who: snapshot.capital if who == snapshot.actor else None for who in snapshot.faction_ids}
    state.logistics = {snapshot.actor: _copy_data(snapshot.logistics or {})}
    state.logistics_next_ids[snapshot.actor] = snapshot.logistics_next_id
    state.last_recruits = {snapshot.actor: _copy_data(snapshot.last_recruit)} if snapshot.last_recruit is not None else {}
    state.recruit_usage = _copy_data(snapshot.recruit_usage or {})
    state.bind_economy()
    if not budget.take():
        return None
    yield
    state.rallies = {who: {tuple(source): tuple(target) for source, target in points.items()}
                     for who, points in snapshot.rallies.items()}
    return state


def _simulation(snapshot):
    iterator = _simulation_steps(snapshot, _Budget(100000000))
    while True:
        try:
            next(iterator)
        except StopIteration as result:
            return result.value


@dataclass(frozen=True)
class AIPlan:
    actor: str | int
    base_revision: int
    commands: tuple
    rng_after: tuple
    memory: dict
    work_done: int
    settings_signature: dict
    turn_number: int
    stop_reason: str = ""
    bank_goal: dict | None = None
    revision = property(lambda self: self.base_revision)
    actions = property(lambda self: self.commands)
    memory_after = property(lambda self: self.memory)
    work_units = property(lambda self: self.work_done)

    def __iter__(self):
        return iter(self.commands)

    def __len__(self):
        return len(self.commands)

    @classmethod
    def from_snapshot(cls, snapshot, commands, *, rng_after=None, memory=None,
                      work_done=0, stop_reason="", bank_goal=None):
        saved = _copy_data(snapshot.memory if memory is None else memory)
        saved.pop("pending_plan", None)
        saved.pop("turn_context", None)
        return cls(snapshot.actor, snapshot.base_revision, tuple(commands),
                   snapshot.rng_state if rng_after is None else rng_after, saved, work_done,
                   _gameplay_settings(snapshot.settings), snapshot.turn_number, stop_reason, bank_goal)


def command_to_dict(command):
    if isinstance(command, RouteCommand):
        data = dict(kind="route", actor=command.actor, source=command.source,
                    target=command.target, amount=command.amount, path=list(command.path))
        if command.composition is not None:
            data["composition"] = _thaw(command.composition)
        if command.selection:
            data["selection"] = _thaw(command.selection)
        return data
    if isinstance(command, Action):
        return dict(kind=command.kind, actor=command.actor, source=command.source,
                    target=command.target, amount=command.amount, options=_copy_data(command.options))
    raise ValueError("Неизвестная команда ИИ.")


def command_from_dict(data):
    if not isinstance(data, dict):
        raise ValueError("Некорректная команда ИИ.")
    if data.get("kind") == "route":
        if set(data) - {"kind", "actor", "source", "target", "amount", "path", "composition", "selection"}:
            raise ValueError("Неизвестные поля маршрута ИИ.")
        if "selection" in data and (not isinstance(data["selection"], (list, tuple)) or not data["selection"]):
            raise ValueError("Некорректный выбор физических отрядов маршрута.")
        if "path" in data and not isinstance(data["path"], (list, tuple)):
            raise ValueError("Некорректная форма маршрута.")
        return RouteCommand(data["actor"], tuple(data["source"]), tuple(data["target"]),
                            data["amount"], tuple(tuple(cell) for cell in data.get("path", ())),
                            composition=data.get("composition"), selection=tuple(data.get("selection", ())))
    return Action(**data)


def has_pending_plan(state, actor=None):
    actor = state.current_actor if actor is None else actor
    pending = state.ai_memory.get(actor, {}).get("pending_plan")
    return (isinstance(pending, dict) and pending.get("actor") == actor
            and pending.get("turn_number") == state.turn_number)


def pending_commands(state, actor=None):
    actor = state.current_actor if actor is None else actor
    if not has_pending_plan(state, actor):
        return ()
    pending = state.ai_memory[actor]["pending_plan"]
    return tuple(command_from_dict(data) for data in pending["commands"][pending["cursor"]:])


restore_pending_plan = pending_commands


def advance_pending(state, actor=None):
    actor = state.current_actor if actor is None else actor
    if not has_pending_plan(state, actor):
        return False
    pending = state.ai_memory[actor]["pending_plan"]
    if pending["cursor"] >= len(pending["commands"]):
        pending["status"] = "complete"
        return False
    pending["cursor"] += 1
    pending["status"] = "complete" if pending["cursor"] == len(pending["commands"]) else "pending"
    state.touch()
    return True


def clear_pending(state, actor=None):
    actor = state.current_actor if actor is None else actor
    memory = state.ai_memory.get(actor, {})
    if "pending_plan" in memory:
        del memory["pending_plan"]
        state.touch()


def accept_plan(state, plan):
    if (not isinstance(plan, AIPlan) or state.current_actor != plan.actor
            or state.revision != plan.base_revision or state.turn_number != plan.turn_number
            or _gameplay_settings(state.settings) != plan.settings_signature):
        return False
    try:
        memory = _copy_data(plan.memory)
    except ValueError:
        return False
    if "turn_context" in state.ai_memory.get(plan.actor, {}):
        memory["turn_context"] = state.ai_memory[plan.actor]["turn_context"]
    memory["pending_plan"] = {
        "actor": plan.actor, "turn_number": state.turn_number,
        "accepted_revision": plan.base_revision, "status": "pending" if plan.commands else "complete",
        "commands": [command_to_dict(command) for command in plan.commands], "cursor": 0}
    try:
        _validate_pending(state, plan.actor, memory["pending_plan"])
    except (TypeError, ValueError, KeyError):
        return False
    state.rng_ai.setstate(plan.rng_after)
    state.ai_memory[plan.actor] = memory
    state.touch()
    return True


commit_plan = accept_plan


def _validate_command(state, data, actor):
    if (not isinstance(data, dict) or data.get("actor") != actor
            or isinstance(data.get("actor"), bool) or not isinstance(data.get("actor"), (str, int))):
        raise ValueError("Команда ИИ принадлежит другой стороне.")
    if data.get("kind") not in {"capture", "recruit", "undo_recruit", "set_logistics", "pause_logistics", "cancel_logistics", "move", "attack", "build_tower", "build_fort", "build_barracks", "build_market", "shoot", "route"}:
        raise ValueError("Неизвестная команда ИИ.")
    command = command_from_dict(data)
    if command.kind not in {"undo_recruit", "pause_logistics", "cancel_logistics"} and not state.board.in_bounds(command.target):
        raise ValueError("Цель ИИ находится за пределами карты.")
    source = command.source
    if source is not None and not state.board.in_bounds(source):
        raise ValueError("Источник ИИ находится за пределами карты.")
    if command.kind in {"route", "move"} and source is None:
        raise ValueError("Для перемещения ИИ нужен источник.")
    if command.kind in {"set_logistics", "pause_logistics", "cancel_logistics"} and source is None:
        raise ValueError("Постоянному маршруту нужен источник.")
    if command.kind == "undo_recruit" and (source is not None or command.target is not None or command.amount is not None):
        raise ValueError("Отмена найма не принимает координаты или количество.")
    if command.amount is not None and (type(command.amount) is not int or command.amount < 1):
        raise ValueError("Некорректное число войск команды ИИ.")
    if isinstance(command, RouteCommand):
        if command.amount is None or command.source == command.target:
            raise ValueError("Некорректный приказ маршрута ИИ.")
        if command.path and (len(command.path) < 2 or len(command.path) > state.board.size ** 2
                             or command.path[0] != source or command.path[-1] != command.target
                             or len(set(command.path)) != len(command.path)
                             or any(not state.board.in_bounds(cell) for cell in command.path)
                             or any(abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1
                                    for a, b in zip(command.path, command.path[1:]))):
            raise ValueError("Некорректный подготовленный маршрут ИИ.")
    elif not isinstance(command.options, dict):
        raise ValueError("Некорректные параметры команды ИИ.")
    elif "order_id" in command.options and (type(command.options["order_id"]) is not int
                                            or command.options["order_id"] < 1
                                            or command.kind != "move"):
        raise ValueError("Некорректный резерв команды ИИ.")
    if isinstance(command, Action):
        if "unit_type" in command.options and command.options["unit_type"] not in (UNIT_TYPES if state.settings.rules_version >= 2 else (state.settings.unit_type,)):
            raise ValueError("Неизвестный тип войск команды ИИ.")
        if "pillage" in command.options and (command.kind != "attack" or not isinstance(command.options["pillage"], bool)):
            raise ValueError("Некорректный режим атаки ИИ.")
    if state.settings.rules_version == 1 and command.kind in {"shoot", "build_fort", "build_barracks", "build_market", "undo_recruit", "set_logistics", "pause_logistics", "cancel_logistics"}:
        raise ValueError("Команда не поддерживается сохранёнными правилами1.")
    options = dict(composition=command.composition, selection=command.selection) if isinstance(command, RouteCommand) else command.options
    for key in ("enabled", "paused"):
        if key in options and type(options[key]) is not bool:
            raise ValueError("Некорректное состояние постоянного маршрута.")
    if "reserve" in options and (not isinstance(options["reserve"], dict)
            or any(kind not in UNIT_TYPES or type(count) is not int or count < 0 for kind, count in options["reserve"].items())):
        raise ValueError("Некорректный резерв постоянного маршрута.")
    mix, selected = options.get("composition"), options.get("selection")
    if isinstance(command, Action) and "selection" in options and selected is not None and (not isinstance(selected, (list, tuple)) or not selected):
        raise ValueError("Некорректный выбор физических отрядов команды.")
    if mix is not None:
        if (not isinstance(mix, Mapping) or not mix
                or any(kind not in UNIT_TYPES or type(count) is not int or count < 1 for kind, count in mix.items())
                or command.amount is not None and sum(mix.values()) != command.amount):
            raise ValueError("Некорректный состав команды ИИ.")
    if selected:
        from .armies import validate_identity_refs, count_troops, composition
        if not isinstance(selected, (list, tuple)):
            raise ValueError("Некорректные физические отряды команды ИИ.")
        refs = validate_identity_refs(selected)
        if any(ref["lot_id"][0] not in state.factions for ref in refs):
            raise ValueError("Неизвестное происхождение отрядов ИИ.")
        if command.amount is not None and count_troops(refs) != command.amount or mix is not None and composition(refs) != dict(mix):
            raise ValueError("Физические отряды не соответствуют составу команды.")


def _validate_pending(state, actor, pending):
    if (not isinstance(pending, dict) or pending.get("actor") != actor
            or isinstance(pending.get("actor"), bool) or not isinstance(pending.get("actor"), (str, int))):
        raise ValueError("Некорректная очередь ИИ.")
    commands, cursor = pending.get("commands"), pending.get("cursor")
    if not isinstance(commands, list) or type(cursor) is not int or not 0 <= cursor <= len(commands):
        raise ValueError("Некорректный курсор очереди ИИ.")
    if type(pending.get("turn_number")) is not int or not 1 <= pending["turn_number"] <= state.turn_number:
        raise ValueError("Некорректный номер хода очереди ИИ.")
    if type(pending.get("accepted_revision")) is not int or not 0 <= pending["accepted_revision"] <= state.revision:
        raise ValueError("Некорректная ревизия очереди ИИ.")
    if pending.get("status") != ("complete" if cursor == len(commands) else "pending"):
        raise ValueError("Статус очереди ИИ не соответствует её курсору.")
    for data in commands:
        _validate_command(state, data, actor)


def validate_ai_memory(state):
    for actor, memory in state.ai_memory.items():
        if (isinstance(actor, bool) or not isinstance(actor, (str, int))
                or actor not in state.factions or not isinstance(memory, dict)):
            raise ValueError("Некорректная сторона или память ИИ.")
        if "pending_plan" in memory:
            _validate_pending(state, actor, memory["pending_plan"])
        if "turn_context" in memory:
            from .ai_turn import validate_turn_context
            validate_turn_context(state, actor, memory["turn_context"])
        if "fronts" in memory:
            if not isinstance(memory["fronts"], (tuple, list)):
                raise ValueError("Некорректный список фронтов ИИ.")
            ids = set()
            for front in memory["fronts"]:
                if (not isinstance(front, dict) or type(front.get("id")) is not int
                        or front["id"] < 1 or front["id"] in ids
                        or not state.board.in_bounds(front.get("anchor"))
                        or not state.board.in_bounds(front.get("target"))
                        or type(front.get("since_turn")) is not int
                        or not 1 <= front["since_turn"] <= state.turn_number
                        or front.get("kind") not in {"mine", "attack", "expand", "ruin", "restore"}):
                    raise ValueError("Некорректный фронт ИИ.")
                ids.add(front["id"])
        for field in ("reserve_sites",):
            if field in memory and (not isinstance(memory[field], (tuple, list))
                                    or any(not state.board.in_bounds(cell) for cell in memory[field])):
                raise ValueError("Некорректные резервные позиции ИИ.")
        if "objectives" in memory:
            if not isinstance(memory["objectives"], (tuple, list)):
                raise ValueError("Некорректные цели ИИ.")
            for item in memory["objectives"]:
                if (not isinstance(item, dict) or type(item.get("front_id")) is not int
                        or item["front_id"] < 1 or not state.board.in_bounds(item.get("target"))
                        or item.get("kind") not in {"mine", "attack", "expand", "ruin", "restore"}):
                    raise ValueError("Некорректная цель ИИ.")
        if "last_routes" in memory:
            if not isinstance(memory["last_routes"], (tuple, list)):
                raise ValueError("Некорректная история маршрутов ИИ.")
            for item in memory["last_routes"]:
                if (not isinstance(item, dict) or not state.board.in_bounds(item.get("source"))
                        or not state.board.in_bounds(item.get("target")) or type(item.get("amount")) is not int
                        or item["amount"] < 1 or type(item.get("turn")) is not int
                        or not 1 <= item["turn"] <= state.turn_number):
                    raise ValueError("Некорректный маршрут памяти ИИ.")
        if "refreshed_turn" in memory and (type(memory["refreshed_turn"]) is not int
                                          or not 1 <= memory["refreshed_turn"] <= state.turn_number):
            raise ValueError("Некорректный номер обновления памяти ИИ.")
        goal = memory.get("bank_goal")
        if goal is not None:
            if (not isinstance(goal, Mapping) or goal.get("kind") not in {"expand", "reinforce", "capture", "recruit", "build_fort", "build_barracks", "build_market", "build_tower"}
                    or not state.board.in_bounds(goal.get("target"))
                    or any(type(goal.get(key)) is not int or goal[key] < (0 if key == "have" else 1)
                           for key in ("cost", "have", "missing"))
                    or goal["cost"] - goal["have"] != goal["missing"]
                    or goal.get("unit_type", "infantry") not in UNIT_TYPES):
                raise ValueError("Некорректная конкретная цель накопления ИИ.")


def execute_command(state, command, rules=None):
    if isinstance(command, RouteCommand):
        return OrdersEngine(state, rules).queue_route(
            command.actor, command.source, command.target, command.amount,
            path=list(command.path) if command.path else None,
            composition=command.composition, selection=command.selection or None)
    return (rules if rules is not None else Rules(state.settings)).apply(state, command)


class _Budget:
    def __init__(self, maximum, progress=None):
        self.maximum, self.done = maximum, 0
        self.progress = progress
        if progress is not None:
            progress.work_done = 0

    def take(self):
        if self.done >= self.maximum:
            return False
        self.done += 1
        if self.progress is not None:
            self.progress.work_done = self.done
        return True

    exhausted = property(lambda self: self.done >= self.maximum)
    yield_now = property(lambda self: self.done % 128 == 0)


@dataclass
class PlannerProgress:
    """Public caller-owned work meter; it never mutates the planning source."""
    work_done: int = 0


def _path(state, source, target, budget):
    parents, queue = {source: None}, deque([source])
    while queue and budget.take():
        cell = queue.popleft()
        if cell == target:
            path = []
            while cell is not None:
                path.append(cell)
                cell = parents[cell]
            return tuple(reversed(path))
        for nxt in state.board.neighbors(*cell):
            if nxt not in parents and state.board.owner[nxt[0]][nxt[1]] == state.current_actor:
                parents[nxt] = cell
                queue.append(nxt)
        if budget.yield_now:
            yield
    return None


WEIGHTS = {
    "balanced": dict(expand=40, mine=130, attack=100, attack_mine=170, defend=145, buildup=65),
    "aggressor": dict(expand=25, mine=85, attack=190, attack_mine=220, defend=85, buildup=110),
    "economist": dict(expand=65, mine=210, attack=70, attack_mine=180, defend=100, buildup=45),
    "defender": dict(expand=20, mine=100, attack=65, attack_mine=130, defend=230, buildup=40),
}


def _enemy_pressure(board, actor, cell, ignore_enemy=None):
    return max((board.power[r][c] - 1 for r, c in board.neighbors(*cell)
                if (r, c) != ignore_enemy and board.owner[r][c] is not NEUTRAL
                and board.owner[r][c] != actor), default=0)


def _desired(board, actor, cell, personality, ignore_enemy=None):
    pressure = _enemy_pressure(board, actor, cell, ignore_enemy)
    important = board.terrain[cell[0]][cell[1]] == MINE or cell in board.towers
    # Neutral borders are not threats. Recipient needs and donor reserves use
    # this SAME observed-risk rule, rather than inventing a mandatory guard3.
    guard = 1
    if pressure:
        margin = 2 if personality == "defender" else 1 if important else 0
        guard = max(guard, pressure + margin)
    return guard


def _strategic_goals(snapshot, state, owned, budget):
    """Retained fronts and observed remote resources direct actual decisions."""
    memory, goals = _thaw(snapshot.memory), {}
    def retain(target, kind, retained):
        if not state.board.in_bounds(target):
            return
        target = tuple(target)
        r, c = target
        if not snapshot.is_passable((r, c)):
            return
        if kind == "restore":
            if (not state.settings.supply_enabled or snapshot.owner[r][c] != snapshot.actor
                    or target in state.supplied_cells(snapshot.actor)):
                return
        elif snapshot.owner[r][c] == snapshot.actor:
            return
        if kind == "mine" and snapshot.terrain[r][c] != MINE:
            return
        if kind == "ruin" and ((snapshot.ruins or {}).get(target, {}).get("used", True)):
            return
        if kind in {"expand", "attack"}:
            kind = "expand" if snapshot.owner[r][c] is NEUTRAL else "attack"
        current = goals.get(target)
        if current is None or retained and not current["retained"]:
            goals[target] = {"target": target, "kind": kind, "retained": retained}
    for item in memory.get("fronts", []) + memory.get("objectives", []):
        if not budget.take():
            return []
        if isinstance(item, dict):
            retain(item.get("target"), item.get("kind", "expand"), True)
        if budget.yield_now:
            yield
    resources = set(snapshot.known_mines) | set(snapshot.ruins or {})
    for target in sorted(resources):
        if not budget.take():
            break
        kind = "ruin" if target in (snapshot.ruins or {}) and not snapshot.ruins[target]["used"] else "mine"
        retain(target, kind, False)
        if budget.yield_now:
            yield
    origin = max(owned, key=lambda cell: state.board.power[cell[0]][cell[1]]) if owned else (0, 0)
    ordered = sorted(goals.values(), key=lambda item: (
        not item["retained"], item["kind"] not in {"mine", "ruin"},
        abs(item["target"][0] - origin[0]) + abs(item["target"][1] - origin[1]), item["target"]))
    return ordered[:snapshot.settings.ai_max_fronts * 2]


def _goal_bonus(state, actor, cell, goals, *, site=False):
    best = 0
    for goal in goals:
        target = goal["target"]
        if (state.board.owner[target[0]][target[1]] == actor
                and (goal["kind"] != "restore" or target in state.supplied_cells(actor))):
            continue
        def distance_to(pos):
            return goal.get("distances", {}).get(pos, abs(target[0] - pos[0]) + abs(target[1] - pos[1]))
        distance = distance_to(cell)
        retained = goal["retained"]
        if site:
            value = max(0, 24 - distance * 3) + (12 if retained and distance <= 2 else 0)
        elif cell == target:
            value = 65 if retained else 35
        else:
            origins = [pos for pos in state.board.neighbors(*cell) if state.board.owner[pos[0]][pos[1]] == actor]
            progress = min((distance_to((r, c)) for r, c in origins), default=distance)
            value = (15 + max(0, 12 - distance) + (15 if retained else 0)) if progress > distance else 0
        best = max(best, value)
    return best


def _front_memory(snapshot, state, frontier, targets, routes, goals=()):
    old = _thaw(snapshot.memory)
    previous = old.get("fronts", [])
    fronts, used = [], set()
    next_id = max((item.get("id", 0) for item in previous if isinstance(item, dict)), default=0) + 1
    goal_targets = {item["target"]: item for item in goals}
    candidates = set(targets) | set(goal_targets)
    for cell in sorted(candidates, key=lambda cell: (cell not in goal_targets,
                                                    state.ruins.get(cell, {}).get("used", True),
                                                    state.board.terrain[cell[0]][cell[1]] != MINE, cell)):
        if state.board.owner[cell[0]][cell[1]] == snapshot.actor:
            continue
        neighbors = [pos for pos in state.board.neighbors(*cell)
                     if state.board.owner[pos[0]][pos[1]] == snapshot.actor]
        if not neighbors:
            if cell not in goal_targets:
                continue
            neighbors = [pos for pos in frontier if state.board.owner[pos[0]][pos[1]] == snapshot.actor]
            if not neighbors:
                continue
        anchor = min(neighbors, key=lambda pos: (abs(pos[0] - cell[0]) + abs(pos[1] - cell[1]), pos))
        if any(abs(anchor[0] - item["anchor"][0]) + abs(anchor[1] - item["anchor"][1])
               < max(3, snapshot.size // 8) for item in fronts):
            continue
        matching = [(abs(anchor[0] - item["anchor"][0]) + abs(anchor[1] - item["anchor"][1]), item)
                    for item in previous if isinstance(item, dict) and item.get("id") not in used
                    and isinstance(item.get("anchor"), (tuple, list)) and len(item["anchor"]) == 2]
        near = min(matching, key=lambda pair: pair[0]) if matching else None
        if near and near[0] <= max(4, snapshot.size // 4):
            identifier, since = near[1]["id"], near[1].get("since_turn", snapshot.turn_number)
        else:
            identifier, since = next_id, snapshot.turn_number
            next_id += 1
        used.add(identifier)
        fronts.append(dict(id=identifier, anchor=anchor, target=cell, since_turn=since,
                           kind=goal_targets[cell]["kind"] if cell in goal_targets else
                           "ruin" if cell in state.ruins and not state.ruins[cell]["used"] else
                           "mine" if state.board.terrain[cell[0]][cell[1]] == MINE else
                           "attack" if state.board.owner[cell[0]][cell[1]] is not NEUTRAL else "expand"))
        if len(fronts) >= snapshot.settings.ai_max_fronts:
            break
    old.update(fronts=fronts,
               objectives=[dict(front_id=item["id"], target=item["target"], kind=item["kind"]) for item in fronts],
               reserve_sites=[cell for cell in sorted(state.board.territories[snapshot.actor])
                              if cell not in frontier and state.board.power[cell[0]][cell[1]] > 1][:32],
               last_routes=routes, refreshed_turn=snapshot.turn_number)
    old.pop("pending_plan", None)
    old.pop("turn_context", None)
    return old


def iter_ai_plan(position, ai_gold=None, *, actor=None, rules=None, rng=None,
                 work_limit=None, progress=None):
    """Yield deterministic work batches, returning AIPlan (legacy board: tuples)."""
    legacy = isinstance(position, BoardModel)
    if legacy:
        actor = AI if actor is None else actor
        original = position
        board = BoardModel(settings=original.settings, faction_ids=original.faction_ids)
        board.owner, board.power, board.terrain = ([row[:] for row in grid] for grid in
                                                  (original.owner, original.power, original.terrain))
        board.starts, board.towers = dict(original.starts), set(original.towers)
        board.armies = copy.deepcopy(original.armies)
        board.next_lot_ids = dict(original.next_lot_ids)
        board.generated_ruins = copy.deepcopy(original._ruins)
        board.rebuild_statistics()
        position = GameState(board, factions=[
            Faction(fid, str(fid), "bot", ai_gold or 0) for fid in original.faction_ids],
            current_index=original.faction_ids.index(actor))
        position.pillage = copy.deepcopy(original._pillage)
        position.buildings = copy.deepcopy(original.buildings)
        position.capitals = dict(original._capitals)
        position.bind_economy()
    snapshot = position if isinstance(position, AISnapshot) else AISnapshot.from_state(position, actor)
    local_rng = random.Random()
    local_rng.setstate(rng.getstate() if rng is not None else snapshot.rng_state)
    maximum = snapshot.settings.ai_work_budget
    if work_limit is not None:
        if type(work_limit) is not int or work_limit < 0:
            raise ValueError("Planning work limit must be a nonnegative integer.")
        maximum = min(maximum, work_limit)
    budget = _Budget(maximum, progress)
    simulation = yield from _simulation_steps(snapshot, budget)
    if simulation is None:
        memory = _copy_data(snapshot.memory)
        memory.pop("pending_plan", None)
        memory.pop("turn_context", None)
        plan = AIPlan(snapshot.actor, snapshot.base_revision, (), local_rng.getstate(), memory,
                      budget.done, _gameplay_settings(snapshot.settings), snapshot.turn_number, "work_limit")
        return [] if legacy else plan
    if not legacy and snapshot.settings.rules_version >= 2:
        from .ai_yellow import plan_yellow
        return (yield from plan_yellow(snapshot, simulation, budget, local_rng))
    board, actor = simulation.board, snapshot.actor
    rules, commands, routes = Rules(snapshot.settings), [], []
    engine = OrdersEngine(simulation, rules)
    frontier, targets, important, owned = set(), set(), set(), []
    needs = []
    routed_sources, routed_targets, spent_targets = set(), set(), set()
    weights, novice, scanned = WEIGHTS[snapshot.personality], snapshot.difficulty in {"novice", "easy"}, False
    stop_reason, bank_goal = "no_useful_actions", None
    for cell in sorted(board.territories[actor]):
        if not budget.take():
            break
        owned.append(cell)
        if board.terrain[cell[0]][cell[1]] == MINE or cell in board.towers:
            important.add(cell)
        adjacent = board.neighbors(*cell)
        if any(board.owner[r][c] != actor for r, c in adjacent):
            frontier.add(cell)
            targets.update(pos for pos in adjacent if board.owner[pos[0]][pos[1]] != actor)
        if budget.yield_now:
            yield
    else:
        scanned = True
    goals = []
    if scanned:
        goals = yield from _strategic_goals(snapshot, simulation, owned, budget)
    while scanned and not budget.exhausted and len(simulation.alive_ids) > 1:
        candidates = []
        for target in sorted(targets, key=lambda cell: (simulation.ruins.get(cell, {}).get("used", True),
                                                       board.terrain[cell[0]][cell[1]] != MINE, cell)):
            if not budget.take():
                break
            r, c = target
            owner = board.owner[r][c]
            if owner != actor and target not in spent_targets:
                kind = "capture" if owner is NEUTRAL else "attack"
                options = {"unit_type": snapshot.unit_type}
                if kind == "attack":
                    options["pillage"] = (snapshot.personality == "aggressor"
                                         and not simulation.pillage.get(target, {}).get("claimed", False))
                action = Action(kind, actor, target=target, options=options)
                preview = rules.forecast(simulation, action)
                if preview.ok and (kind == "capture" or preview.combat.captured):
                    score = (weights["mine"] if board.terrain[r][c] == MINE else weights["expand"]) if kind == "capture" else (
                        weights["attack_mine"] if board.terrain[r][c] == MINE else weights["attack"])
                    if kind == "attack":
                        # The historical tuple API has no amount field. Its
                        # simulation must use the same full attack its caller
                        # will execute; modern AIPlan keeps guarded partials.
                        amount = None
                        if not legacy:
                            guard = _desired(board, actor, preview.source, snapshot.personality, target)
                            amount = min(engine.available(actor, preview.source),
                                         board.power[preview.source[0]][preview.source[1]] - guard)
                        action = Action("attack", actor, source=preview.source, target=target,
                                        amount=amount, options=options)
                        preview = rules.forecast(simulation, action)
                        if not preview.ok or not preview.combat.captured:
                            continue
                    reward = simulation.ruins.get(target)
                    if reward and not reward["used"]:
                        score += (reward["amount"] * (12 if reward["kind"] == "gold" else 16)
                                  if reward["kind"] != "intel" else 45)
                    score += _goal_bonus(simulation, actor, target, goals)
                    candidates.append((score, action, None))
            if budget.yield_now:
                yield
        needs = []
        for cell in sorted(frontier | important):
            if not budget.take():
                break
            if board.owner[cell[0]][cell[1]] != actor:
                continue
            adjacent = board.neighbors(*cell)
            enemies = [pos for pos in adjacent if board.owner[pos[0]][pos[1]] is not NEUTRAL
                       and board.owner[pos[0]][pos[1]] != actor]
            pressure = _enemy_pressure(board, actor, cell)
            desired = _desired(board, actor, cell, snapshot.personality)
            defensive_need = desired > board.power[cell[0]][cell[1]]
            attack_need = min((board.power[r][c] + 1
                               + _desired(board, actor, cell, snapshot.personality, (r, c))
                               for r, c in enemies), default=desired)
            desired = max(desired, attack_need)
            deficit = desired - board.power[cell[0]][cell[1]]
            if deficit > 0:
                defense_score = weights["defend"] + min(30, deficit * 2) if pressure and defensive_need else 0
                offense_score = weights["buildup"] if enemies and board.power[cell[0]][cell[1]] < attack_need else 0
                score = max(defense_score, offense_score)
                score += _goal_bonus(simulation, actor, cell, goals, site=True)
                needs.append((score, cell, deficit))
                action = Action("recruit", actor, target=cell, options={"unit_type": snapshot.unit_type})
                if rules.validate(simulation, action).ok:
                    candidates.append((score, action, None))
            if budget.yield_now:
                yield
        if not legacy and needs:
            for source in sorted(owned, key=lambda cell: (-board.power[cell[0]][cell[1]], cell)):
                if not budget.take():
                    break
                if budget.yield_now:
                    yield
                if source in routed_sources or source in routed_targets:
                    continue
                surplus = engine.available(actor, source) - max(0, _desired(board, actor, source, snapshot.personality) - 1)
                if surplus > 0:
                    eligible = [need for need in needs if need[1] != source]
                    if eligible:
                        score, target, deficit = max(eligible, key=lambda item: (
                            item[0], -abs(item[1][0] - source[0]) - abs(item[1][1] - source[1]), item[1]))
                        if not any(item["source"] == target and item["target"] == source for item in routes):
                            candidates.append((score + 1, None, (source, target, min(surplus, deficit))))
                            break
        if not candidates or budget.exhausted:
            break
        chosen = local_rng.choice(candidates) if novice else max(
            ((score + local_rng.random() * .001, action, route) for score, action, route in candidates),
            key=lambda item: item[0])
        _, command, route = chosen
        if route is not None:
            source, target, amount = route
            path = yield from _path(simulation, source, target, budget)
            routed_sources.add(source)
            if path is None:
                if budget.exhausted:
                    break
                continue
            from .armies import identity_refs, select_troops
            picked = select_troops(simulation, actor, source, amount)
            command = RouteCommand(actor, source, target, amount, path, selection=identity_refs(picked))
        if not budget.take():
            break
        result = execute_command(simulation, command, rules)
        if not result.ok:
            if route is None:
                break
            continue
        commands.append(command)
        if isinstance(command, RouteCommand):
            routed_targets.add(command.target)
            routes.append(dict(source=command.source, target=command.target, amount=command.amount, turn=snapshot.turn_number))
        elif command.kind in {"capture", "attack"}:
            spent_targets.add(command.target)
            cell = command.target
            owned.append(cell)
            frontier.add(cell)
            targets.update(pos for pos in board.neighbors(*cell) if board.owner[pos[0]][pos[1]] != actor)
            if board.terrain[cell[0]][cell[1]] == MINE:
                important.add(cell)
        while engine.active and budget.take():
            engine.step()
            yield
        if budget.yield_now:
            yield
    memory = _front_memory(snapshot, simulation, frontier, targets, routes, goals)
    if budget.exhausted:
        stop_reason = "work_limit"
    else:
        gold = simulation.factions[actor].gold
        fundable = any(board.base_cell_income(*cell) > 0 for cell in board.territories[actor])
        neutral = next((cell for cell in sorted(targets)
                        if board.owner[cell[0]][cell[1]] is NEUTRAL
                        and board.is_passable(cell)
                        and board.has_adjacent_owner(*cell, actor)), None)
        if fundable and neutral is not None and gold < snapshot.settings.capture_cost:
            bank_goal = {"kind": "expand", "target": neutral, "cost": snapshot.settings.capture_cost,
                         "have": gold, "missing": snapshot.settings.capture_cost - gold}
            stop_reason = "save_goal"
        elif fundable and needs:
            if gold < snapshot.settings.recruit_cost:
                target = max(needs, key=lambda item: item[0])[1]
                bank_goal = {"kind": "reinforce", "target": target, "cost": snapshot.settings.recruit_cost,
                             "have": gold, "missing": snapshot.settings.recruit_cost - gold}
                stop_reason = "save_goal"
    if bank_goal is not None:
        memory["bank_goal"] = bank_goal
    else:
        memory.pop("bank_goal", None)
    plan = AIPlan(actor, snapshot.base_revision, tuple(commands), local_rng.getstate(), memory,
                  budget.done, _gameplay_settings(snapshot.settings), snapshot.turn_number,
                  stop_reason, bank_goal)
    if legacy:
        return [("attack", command.source, command.target) if command.kind == "attack" else
                ("reinforce" if command.kind == "recruit" else command.kind, command.target)
                for command in commands if isinstance(command, Action)]
    return plan


def plan_ai_actions(position, ai_gold=None, **kwargs):
    planner = iter_ai_plan(position, ai_gold, **kwargs)
    while True:
        try:
            next(planner)
        except StopIteration as result:
            return result.value
