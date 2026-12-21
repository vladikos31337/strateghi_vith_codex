"""Actual AI own-turn control: shared persistent work ledger and lawful replans.

The low-level planner remains read-only. This controller charges its separate
public meter at each yielded slice, including discarded/paused computations.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from collections.abc import Mapping

from . import ai
from .intel import view_for
from .orders import OrdersEngine, current_cell
from .rules import Rules


def _plain(value):
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


def meaningful_signature(state, actor=None):
    actor = state.current_actor if actor is None else actor
    view = view_for(state, actor)
    active = sorted(
        (current_cell(order), tuple(order["target"]), order["amount"],
         tuple(tuple(cell) for cell in order["path"][order["index"]:]))
        for order in state.orders if order.get("actor") == actor and order.get("status") == "active")
    rallies = sorted((tuple(source), tuple(target))
                     for source, target in state.rallies.get(actor, {}).items())
    def traits(items):
        grouped = {}
        for item in items:
            key = (item["type"], item["xp"], item["shot_used"], item["charge_used"])
            grouped[key] = grouped.get(key, 0) + item["count"]
        return [(key, count) for key, count in sorted(grouped.items())]
    army_data = [(cell, traits(groups)) for cell, groups in sorted(view.armies.items())]
    logistics = [(tuple(source), tuple(directive["target"]), sorted(directive["reserve"].items()), directive["enabled"])
                 for source, directive in sorted(view.logistics.items())]
    reserved_data = []
    from .armies import resolve_troops, SelectionError
    for order in state.orders:
        if order.get("actor") == actor and order.get("status") == "active":
            try:
                groups = resolve_troops(state.board, current_cell(order), order.get("troops", ()))
                reserved_data.append((current_cell(order), traits(groups)))
            except SelectionError:
                reserved_data.append((current_cell(order), "damaged"))
    data = [state.factions[actor].gold, view.owner, view.terrain, view.power, view.visibility,
            sorted(view.towers), [(who, view.starts[who]) for who in view.faction_ids if who in view.starts],
            [(cell, _plain(objects)) for cell, objects in sorted(view.objects.items())],
            view.public_alive_ids, active, rallies, army_data, sorted(reserved_data, key=repr),
            sorted(view.buildings.items()), view.capital, sorted(view.supplied), logistics]
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _context(state, actor, *, fresh=False):
    memory = state.ai_memory.setdefault(actor, {})
    existing = memory.get("turn_context")
    if (isinstance(existing, dict) and existing.get("actor") == actor
            and existing.get("turn_number") == state.turn_number):
        return existing
    # An old accepted queue has no historical work meter. Execute it exactly,
    # but do not grant it a new computation budget until its next own turn.
    unknown = not fresh and (ai.has_pending_plan(state, actor) or any(
        order.get("actor") == actor and order.get("status") == "active" for order in state.orders))
    initial = 0 if unknown else state.settings.ai_work_budget
    context = {
        "version": 1, "actor": actor, "turn_number": state.turn_number,
        "configured_limit": state.settings.ai_work_budget, "legacy_budget_unknown": bool(unknown),
        "initial": initial, "remaining": initial, "spent": 0,
        "passes_started": 0, "passes_finished": 0, "commands_attempted": 0,
        "progress_batches": 0, "status": "active",
        "stop_reason": "legacy_budget_unknown_until_next_turn" if unknown else "",
        "accepted_signature": None, "accepted_commands": 0,
        "last_plan_signature": None, "last_plan_stop_reason": "",
        "settled_signatures": [], "end_committed": False,
    }
    memory["turn_context"] = context
    return context


def initialize_fresh_ai_context(state, actor):
    if type(actor) not in (str, int) or actor != state.current_actor:
        raise ValueError("Инициализировать бюджет можно только для текущей стороны.")
    if state.factions[actor].controller != "bot":
        return None
    return _context(state, actor, fresh=True)


@dataclass(frozen=True)
class AITurnResult:
    actor: str | int
    turn_number: int
    stop_reason: str
    work_spent: int
    remaining_work: int
    passes: int
    commands: tuple
    failures: tuple
    end_turn_committed: bool
    action_result: object = None

    ok = property(lambda self: self.action_result.ok if self.action_result is not None else True)
    reason = property(lambda self: self.action_result.reason if self.action_result is not None
                      and not self.action_result.ok else self.stop_reason)
    events = property(lambda self: self.action_result.events if self.action_result is not None else [])


class PlanningPass:
    def __init__(self, controller):
        self.controller = controller
        self.progress = ai.PlannerProgress()
        self.charged = 0
        self.finished = False
        self.signature = None
        self.preparation_work = 0
        controller.context["passes_started"] += 1
        controller.context["status"] = "active"
        self.iterator = self._iterate()

    work_done = property(lambda self: self.progress.work_done)

    def __iter__(self):
        return self

    def _preparation_unit(self):
        if self.controller.context["remaining"] <= 0:
            return False
        self.preparation_work += 1
        self.progress.work_done = self.preparation_work
        return True

    def _limit_plan(self):
        state, actor = self.controller.state, self.controller.actor
        memory = ai._copy_data(state.ai_memory.get(actor, {}))
        memory.pop("pending_plan", None)
        memory.pop("turn_context", None)
        return ai.AIPlan(actor, state.revision, (), state.rng_ai.getstate(), memory,
                         self.work_done, ai._gameplay_settings(state.settings), state.turn_number, "work_limit")

    def _iterate(self):
        # A public, charged slice precedes snapshot/signature preparation. This
        # separates it from the real incoming-turn callbacks without free work.
        if not self._preparation_unit():
            return self._limit_plan()
        yield
        if self.controller.context["remaining"] <= 0:
            return self._limit_plan()
        self.signature = meaningful_signature(self.controller.state, self.controller.actor)
        history = self.controller.context["settled_signatures"]
        if not history:
            history.append(self.signature)
        self._preparation_unit()
        yield
        if self.controller.context["remaining"] <= 0:
            return self._limit_plan()
        snapshot = ai.AISnapshot.from_state(self.controller.state, self.controller.actor)
        self._preparation_unit()
        yield
        if self.controller.context["remaining"] <= 0:
            return self._limit_plan()
        owner = self

        class OffsetProgress:
            @property
            def work_done(self):
                return owner.progress.work_done - owner.preparation_work

            @work_done.setter
            def work_done(self, value):
                owner.progress.work_done = owner.preparation_work + value

        plan = yield from ai.iter_ai_plan(snapshot, work_limit=self.controller.context["remaining"],
                                          progress=OffsetProgress())
        return replace(plan, work_done=self.work_done)

    def _charge(self):
        delta = self.progress.work_done - self.charged
        if delta < 0:
            raise RuntimeError("Planner work meter moved backwards.")
        if delta:
            context = self.controller.context
            if delta > context["remaining"]:
                raise RuntimeError("Planner exceeded the shared own-turn budget.")
            context["remaining"] -= delta
            context["spent"] += delta
            self.charged += delta

    def __next__(self):
        if self.finished:
            raise StopIteration
        try:
            return next(self.iterator)
        except StopIteration as result:
            self.finished = True
            context = self.controller.context
            context["passes_finished"] += 1
            context["last_plan_signature"] = self.signature
            context["last_plan_stop_reason"] = result.value.stop_reason
            self.controller.last_pass = self
            raise
        finally:
            self._charge()

    def discard(self, reason="stale"):
        if not self.finished:
            self.iterator.close()
            self._charge()
            self.finished = True
        self.controller.reject(reason)

    def pause(self):
        self.discard("paused")
        self.controller.context["status"] = "paused"


class AITurn:
    def __init__(self, state, actor=None):
        self.state = state
        self.actor = state.current_actor if actor is None else actor
        if (isinstance(self.actor, bool) or not isinstance(self.actor, (str, int))
                or self.actor != state.current_actor):
            raise ValueError("AI control requires the current faction.")
        self.turn_number = state.turn_number
        self.context = _context(state, self.actor)
        self.last_pass = None
        self.commands, self.failures = [], []
        self.result = None

    def _current(self):
        return (self.state.current_actor == self.actor and self.state.turn_number == self.turn_number
                and self.state.phase not in {"finished", "handoff"})

    def start_planning(self):
        if not self._current() or self.context["remaining"] <= 0:
            raise ValueError("No current planning budget remains.")
        return PlanningPass(self)

    def accept(self, plan):
        if not self._current() or not ai.accept_plan(self.state, plan):
            self.reject("stale")
            return False
        self.context["accepted_signature"] = (self.last_pass.signature if self.last_pass is not None
                                               else meaningful_signature(self.state, self.actor))
        self.context["accepted_commands"] = len(plan.commands)
        self.context["last_plan_stop_reason"] = plan.stop_reason
        self.context["stop_reason"] = ""
        return True

    def reject(self, reason="stale"):
        self.context["stop_reason"] = reason

    def command_done(self, command, result):
        self.context["commands_attempted"] += 1
        self.commands.append(command)
        if not result.ok:
            self.failures.append(result.reason)

    def next_decision(self):
        if not self._current():
            return "finished"
        if self.context["end_committed"]:
            return "finished"
        if OrdersEngine(self.state).active:
            return "orders"
        if ai.pending_commands(self.state, self.actor):
            return "execute"
        context = self.context
        if context["status"] in {"stopped", "finished"}:
            return "end"
        accepted = context["accepted_signature"]
        if accepted is not None:
            signature = meaningful_signature(self.state, self.actor)
            ai.clear_pending(self.state, self.actor)
            if signature == accepted:
                context["stop_reason"] = (context["last_plan_stop_reason"] if context["accepted_commands"] == 0
                                          else "no_progress") or "no_useful_actions"
                context["status"] = "stopped"
                return "end"
            if signature in context["settled_signatures"]:
                context["stop_reason"], context["status"] = "repeated_state", "stopped"
                return "end"
            context["settled_signatures"].append(signature)
            context["progress_batches"] += 1
            context["accepted_signature"] = None
        if context["remaining"] <= 0:
            context["stop_reason"] = ("legacy_budget_unknown_until_next_turn" if context["legacy_budget_unknown"]
                                      else "work_limit")
            context["status"] = "stopped"
            return "end"
        return "plan"

    def finish(self, end_turn=True):
        if self.result is not None:
            return self.result
        current = self._current()
        same_turn = self.state.current_actor == self.actor and self.state.turn_number == self.turn_number
        if current and (OrdersEngine(self.state).active or ai.pending_commands(self.state, self.actor)):
            raise ValueError("Complete or cancel the pending AI actions and routes first.")
        context = self.context
        if same_turn:
            ai.clear_pending(self.state, self.actor)
        if same_turn and self.state.phase == "finished":
            context["stop_reason"] = "game_over"
            engine = OrdersEngine(self.state)
            for order in tuple(engine.active):
                engine.cancel(order["id"], actor=self.actor)
        action_result = None
        if end_turn and current and not context["end_committed"]:
            action_result = Rules(self.state.settings).end_turn(self.state)
            context["end_committed"] = bool(action_result.ok)
        context["status"] = "finished"
        self.result = AITurnResult(
            self.actor, self.turn_number, context["stop_reason"] or "no_useful_actions",
            context["spent"], context["remaining"], context["passes_started"],
            tuple(self.commands), tuple(self.failures), context["end_committed"], action_result)
        return self.result


def iter_ai_turn(state, actor=None, *, end_turn=True):
    controller = AITurn(state, actor)
    while True:
        decision = controller.next_decision()
        if decision == "plan":
            planning = controller.start_planning()
            plan = yield from planning
            controller.accept(plan)
        elif decision == "orders":
            OrdersEngine(state).step()
            yield
        elif decision == "execute":
            command = ai.pending_commands(state)[0]
            result = ai.execute_command(state, command)
            ai.advance_pending(state)
            controller.command_done(command, result)
            yield
        else:
            return controller.finish(end_turn=end_turn and decision == "end")


def run_ai_turn(state, actor=None, *, end_turn=True):
    iterator = iter_ai_turn(state, actor, end_turn=end_turn)
    while True:
        try:
            next(iterator)
        except StopIteration as result:
            return result.value


def validate_turn_context(state, actor, context):
    if (not isinstance(context, dict) or type(context.get("version")) is not int or context["version"] != 1
            or context.get("actor") != actor or isinstance(context.get("actor"), bool)
            or not isinstance(context.get("actor"), (str, int))):
        raise ValueError("Invalid AI turn work context.")
    for field in ("turn_number", "configured_limit", "initial", "remaining", "spent", "passes_started",
                  "passes_finished", "commands_attempted", "progress_batches", "accepted_commands"):
        if type(context.get(field)) is not int or context[field] < (1 if field == "turn_number" else 0):
            raise ValueError("Invalid AI turn work counter.")
    if context["turn_number"] > state.turn_number or context["spent"] + context["remaining"] != context["initial"]:
        raise ValueError("Invalid shared AI turn work accounting.")
    if not isinstance(context.get("legacy_budget_unknown"), bool):
        raise ValueError("Invalid AI turn compatibility flag.")
    if context["configured_limit"] < 1:
        raise ValueError("Invalid configured AI computation budget.")
    if context["initial"] > context["configured_limit"]:
        raise ValueError("Invalid AI turn work ceiling.")
    if not context["legacy_budget_unknown"] and context["initial"] != context["configured_limit"]:
        raise ValueError("Invalid AI own-turn initial computation budget.")
    if context["remaining"] > context["initial"] or context["passes_finished"] > context["passes_started"]:
        raise ValueError("Invalid AI turn work progress.")
    if (context["legacy_budget_unknown"] and context["initial"] != 0
            or not isinstance(context.get("end_committed"), bool)):
        raise ValueError("Invalid AI turn compatibility flags.")
    if context.get("status") not in {"active", "paused", "stopped", "finished"}:
        raise ValueError("Invalid AI turn context status.")
    for field in ("stop_reason", "last_plan_stop_reason"):
        if not isinstance(context.get(field), str):
            raise ValueError("Invalid AI stop reason.")
    for field in ("accepted_signature", "last_plan_signature"):
        value = context.get(field)
        if value is not None and (not isinstance(value, str) or len(value) != 64
                                  or any(char not in "0123456789abcdef" for char in value)):
            raise ValueError("Invalid AI progress signature.")
    if (not isinstance(context.get("settled_signatures"), list)
            or any(not isinstance(value, str) or len(value) != 64
                   or any(char not in "0123456789abcdef" for char in value)
                   for value in context["settled_signatures"])):
        raise ValueError("Invalid AI progress history.")
