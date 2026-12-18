"""Заключительные межсистемные проверки через публичные правила, без GUI."""

import copy
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from strategy.ai import (
    accept_plan, advance_pending, clear_pending, execute_command,
    pending_commands, plan_ai_actions,
)
from strategy.events import freeze
from strategy.intel import EXPLORED, VISIBLE, ensure_intel, refresh_intel, view_for
from strategy.model import BoardModel, Faction, GameState, STATE_EXTENSION_FIELDS
from strategy.orders import OrdersEngine, reserved_at
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.records import RecordManager
from strategy.reports import economic_report, forecast_attack
from strategy.rules import Action, Rules
from strategy.scenarios import build_scenario, scenario_status
from strategy.settings import GameSettings, MINE, NEUTRAL
from strategy.statistics import current_stats, ended_results, history_for


ROOT = Path(__file__).resolve().parents[1]
GREEN_IDS = {
    "86", "87", "91", "92", "76", "95", "01", "02", "08", "03", "04", "06", "07",
    "05", "09", "10", "11", "22", "23", "58", "26", "37", "38", "27", "39", "40",
    "41", "12", "30", "31", "32", "67", "66", "68", "69", "72", "71", "35", "74",
    "73", "61", "75", "42", "20", "16", "57", "33", "80", "84", "90", "93",
}


def small_state(*, size=8, fog=True, base_radius=0, bot_zero=False, placements=None):
    settings = GameSettings(map_size=size, seed="green-integration", ruin_density=0,
                            mountain_density=0, mine_density=0, start_clear_radius=0,
                            fog_enabled=fog, base_vision_radius=base_radius, ai_work_budget=6000)
    board = BoardModel(settings=settings, faction_ids=(0, "red", -7))
    default = [(0, (0, 0), 3), ("red", (size - 1, size - 1), 3), (-7, (size - 1, 0), 3)]
    for who, cell, power in default if placements is None else placements:
        board.set_owner(*cell, who)
        board.set_power(*cell, power)
    board.starts = {0: (0, 0), "red": (size - 1, size - 1), -7: (size - 1, 0)}
    return GameState(board, factions=[
        Faction(0, "Нулевая", "bot" if bot_zero else "human", 40, "tactician", "balanced"),
        Faction("red", "Красная", "human", 40), Faction(-7, "Седьмая", "bot", 40)])


def gameplay(state):
    intel = {who: {key: copy.deepcopy(value) for key, value in record.items()
                   if key not in {"revision", "world_revision"}}
             for who, record in state.intel.items()}
    return (state.settings, tuple(map(tuple, state.board.owner)), tuple(map(tuple, state.board.power)),
            tuple(map(tuple, state.board.terrain)), frozenset(state.board.towers),
            tuple((who, faction.gold) for who, faction in state.factions.items()),
            state.current_actor, state.turn_number, state.round_number, state.phase,
            state.rng_ai.getstate(), state.board.rng.getstate(), tuple(state.events),
            freeze(intel), freeze(state.orders), freeze(state.rallies), freeze(state.groups),
            freeze(state.bookmarks), freeze(state.ruins), freeze(state.pillage), freeze(state.stats),
            freeze(state.ai_memory), freeze(state.scenario))


def finish_pending(state, case):
    engine = OrdersEngine(state)
    case.assertTrue(all(result.ok for result in engine.drain()))
    for _ in range(500):
        if not pending_commands(state):
            return
        if state.winner is not None:
            clear_pending(state)
            return
        command = pending_commands(state)[0]
        result = execute_command(state, command)
        case.assertTrue(result.ok, (command, result.reason))
        advance_pending(state)
        case.assertTrue(all(result.ok for result in engine.drain()))
    case.fail("Prepared pending queue did not terminate")


class IntegratedCheckpointTests(unittest.TestCase):
    def test_one_checkpoint_preserves_all_live_extensions_and_resumes_once(self):
        state = small_state(size=32, fog=True, base_radius=2, bot_zero=True, placements=[
            (0, (0, 0), 3), (0, (3, 1), 8), (0, (3, 2), 4), (0, (3, 3), 2),
            (0, (4, 4), 8), ("red", (3, 4), 1), ("red", (31, 31), 3), (-7, (31, 0), 3)])
        state.board.terrain[3][4] = MINE
        state.board.rebuild_statistics()
        state.ruins[(2, 1)] = {"kind": "gold", "amount": state.settings.ruin_gold,
                               "center": None, "radius": 0, "used": False}
        state.mark_object_changed((2, 1))
        rules, engine = Rules(), OrdersEngine(state)
        for action in (Action("build_tower", 0, target=(3, 1)),
                       Action("capture", 0, target=(2, 1)),
                       Action("spy", 0, target=(20, 20)),
                       Action("attack", 0, (4, 4), (3, 4), amount=4, options={"pillage": True})):
            self.assertTrue(rules.apply(state, action).ok)
        self.assertTrue(engine.save_group(0, "Передовые", [(3, 1), (3, 3)]))
        self.assertTrue(engine.set_rally(0, (2, 1), (3, 3)).ok)
        self.assertTrue(engine.set_rally(0, (3, 3), (3, 1)).ok)
        state.bookmarks = {0: {"user": {"x": 1.25, "y": 2.5, "zoom": .75}},
                           "red": {"user": {"x": 20.5, "y": 20.5, "zoom": 1.0}}}
        state.touch()
        before_preview = gameplay(state)
        plan = plan_ai_actions(state)
        self.assertEqual(gameplay(state), before_preview)
        self.assertGreater(len(plan.commands), 1)
        self.assertTrue(accept_plan(state, plan))
        # Реальный принятый ИИ-приказ или hire-rally создаёт активный маршрут.
        for _ in range(30):
            self.assertTrue(pending_commands(state))
            command = pending_commands(state)[0]
            self.assertTrue(execute_command(state, command).ok)
            advance_pending(state)
            if engine.active:
                order = engine.active[0]
                if len(order["path"]) - order["index"] > 2:
                    self.assertTrue(all(result.ok for result in engine.step(order["id"])))
                break
        else:
            self.fail("Prepared AI did not create an actual active route")
        self.assertTrue(engine.active)
        self.assertTrue(pending_commands(state))
        self.assertTrue(state.board.towers)
        self.assertTrue(state.ruins[(2, 1)]["used"])
        self.assertEqual(state.pillage[(3, 4)], {"claimed": True, "remaining": 3})
        self.assertTrue(state.intel[0]["spies"])
        for field in ("orders", "groups", "rallies", "bookmarks", "intel", "ruins",
                      "pillage", "stats", "ai_memory"):
            self.assertTrue(getattr(state, field), field)
        report = economic_report(state, 0)
        self.assertEqual(report.accounted_balance, state.factions[0].gold)
        self.assertEqual(report.adjustments, 0)
        presentation = {"camera": {"x": 1.25, "y": 2.5, "zoom": .75, "width": 1200, "height": 700},
                        "viewer_id": "red"}
        text = dumps_game(state, presentation)
        with patch.object(Rules, "apply", side_effect=AssertionError("load replayed action")), \
             patch("strategy.ai.iter_ai_plan", side_effect=AssertionError("load began AI")):
            loaded = loads_game(text)
        restored = loaded.state
        self.assertEqual(loaded.presentation, presentation)
        self.assertEqual(restored.events, state.events)
        for field in STATE_EXTENSION_FIELDS:
            self.assertEqual(freeze(getattr(restored, field)), freeze(getattr(state, field)), field)
        self.assertEqual(restored.rng_ai.getstate(), state.rng_ai.getstate())
        self.assertEqual(restored.board.calc_income(0), state.board.calc_income(0))
        finish_pending(state, self)
        finish_pending(restored, self)
        # Один реальный обход очереди: срок шпионажа и одно начисление владельцу.
        for current in (state, restored):
            for _ in range(3):
                self.assertTrue(rules.end_turn(current).ok)
            self.assertFalse(current.intel[0]["spies"])
            self.assertEqual(current.pillage[(3, 4)]["remaining"], 2)
            self.assertEqual(economic_report(current, 0).adjustments, 0)
        self.assertEqual(gameplay(restored), gameplay(state))
        rewards = [event for event in restored.events if event.kind == "reward"]
        self.assertEqual([event.payload["reward_kind"] for event in rewards], ["gold", "pillage"])
        for event in restored.events:
            if event.actor == 0:
                allowed = event.for_faction("red").payload
                self.assertNotIn("gold_before", allowed)
                self.assertNotIn("gold_after", allowed)

    def test_tie_forecast_followed_by_recruit_ruin_capture_matches_actual_losses_and_ledger(self):
        state = small_state(fog=False, placements=[
            (0, (0, 0), 3), (0, (1, 1), 8), ("red", (1, 2), 7),
            ("red", (7, 7), 3), (-7, (7, 0), 3)])
        target = (1, 2)
        state.ruins[target] = {"kind": "reinforcement", "amount": state.settings.ruin_reinforcements,
                              "center": None, "radius": 0, "used": False}
        state.mark_object_changed(target)
        rules = Rules()
        preview = forecast_attack(state, 0, target, source=(1, 1))
        self.assertFalse(preview.combat.captured)
        tied = rules.apply(state, Action("attack", 0, (1, 1), target))
        self.assertEqual(tied.combat, preview.combat)
        self.assertEqual((state.board.power[1][1], state.board.power[1][2]), (1, 1))
        self.assertFalse(state.ruins[target]["used"])
        for _ in range(2):
            self.assertTrue(rules.apply(state, Action("recruit", 0, target=(1, 1))).ok)
        before = forecast_attack(state, 0, target, source=(1, 1))
        self.assertEqual((before.combat.target_remaining, before.final_target_power), (1, 3))
        result = rules.apply(state, Action("attack", 0, (1, 1), target))
        self.assertEqual(result.combat, before.combat)
        self.assertEqual(state.board.power[1][2], before.final_target_power)
        self.assertEqual(current_stats(state, 0)["losses_since_origin"], 8)
        self.assertEqual(history_for(state, 0, "red"), ())
        reloaded = loads_game(dumps_game(state)).state
        self.assertEqual(reloaded.board.power, state.board.power)
        self.assertEqual(economic_report(reloaded, 0), economic_report(state, 0))
        self.assertEqual(economic_report(state, 0).spent_total, 4)
        self.assertEqual(economic_report(state, 0).adjustments, 0)


class IntegratedOrdersAndKnowledgeTests(unittest.TestCase):
    def test_cross_group_partial_failures_mid_save_then_block_cancel_preserve_actual_armies(self):
        state = small_state(fog=False, placements=[
            (0, (3, 1), 8), (0, (3, 2), 4), (0, (3, 3), 8),
            ("red", (7, 7), 3), (-7, (7, 0), 3)])
        engine = OrdersEngine(state)
        batch = engine.batch_group(0, [(3, 1), (3, 1), (3, 3), (7, 7)], (3, 2), amount=5)
        self.assertEqual((len(batch.successful), len(batch.failed)), (2, 2))
        first_id = batch.successful[0].order["id"]
        self.assertTrue(all(result.ok for result in engine.step(first_id)))
        self.assertEqual(state.board.power[3][1:4], [3, 9, 8])
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(reserved_at(loaded, 0, (3, 3)), 5)
        self.assertTrue(all(result.ok for result in OrdersEngine(loaded).drain()))
        self.assertEqual(loaded.board.power[3][1:4], [3, 14, 3])
        self.assertEqual(sum(loaded.board.power[3][1:4]), 20)
        # Подготовленное внешнее изменение владельца проверяет реальный stop.
        blocked = small_state(fog=False, placements=[
            (0, (3, 1), 8), (0, (3, 2), 4), (0, (3, 3), 2),
            ("red", (7, 7), 3), (-7, (7, 0), 3)])
        route = OrdersEngine(blocked)
        issued = route.queue_route(0, (3, 1), (3, 3), 5)
        route.step()
        self.assertEqual(blocked.board.power[3][1:4], [3, 9, 2])
        blocked.board.set_owner(3, 3, "red")
        blocked.touch()
        route.step()
        self.assertEqual(issued.order["status"], "stopped")
        self.assertEqual(blocked.board.power[3][1:4], [3, 9, 2])
        self.assertEqual(reserved_at(blocked, 0, (3, 2)), 0)
        actual = Rules().apply(blocked, Action("attack", 0, (3, 2), (3, 3), amount=5))
        self.assertTrue(actual.combat.captured)
        self.assertEqual(blocked.board.power[3][1:4], [3, 4, 3])
        cancelled = small_state(fog=False, placements=[
            (0, (3, 1), 8), (0, (3, 2), 4), (0, (3, 3), 2),
            ("red", (7, 7), 3), (-7, (7, 0), 3)])
        engine = OrdersEngine(cancelled)
        order = engine.queue_route(0, (3, 1), (3, 3), 5).order
        engine.step()
        self.assertTrue(engine.cancel(order["id"]).ok)
        restored = loads_game(dumps_game(cancelled)).state
        self.assertEqual(OrdersEngine(restored).drain(), [])
        self.assertEqual(restored.board.power[3][1:4], [3, 9, 2])

    def test_eliminated_caster_loses_spy_forever_keeps_explored_memory_and_queue_skips_zero(self):
        state = small_state(placements=[
            (0, (0, 0), 3), ("red", (0, 1), 10), ("red", (7, 7), 1), (-7, (7, 0), 3)])
        rules = Rules()
        self.assertTrue(rules.apply(state, Action("spy", 0, target=(4, 4))).ok)
        self.assertEqual(view_for(state, 0).cell(4, 4).status, VISIBLE)
        self.assertTrue(rules.end_turn(state).ok)
        killed = rules.apply(state, Action("attack", "red", (0, 1), (0, 0), amount=5))
        self.assertTrue(killed.combat.captured)
        self.assertEqual(state.alive_ids, ("red", -7))
        self.assertFalse(state.intel[0]["spies"])
        cell = view_for(state, 0).cell(4, 4)
        self.assertEqual((cell.status, cell.power), (EXPLORED, None))
        self.assertEqual(state.stats["losses"][0], 3)
        restored = loads_game(dumps_game(state)).state
        for _ in range(4):
            self.assertTrue(rules.end_turn(restored).ok)
            self.assertNotEqual(restored.current_actor, 0)
            self.assertFalse(restored.intel[0]["spies"])
            self.assertIsNone(view_for(restored, 0).cell(4, 4).power)
        self.assertEqual(restored.round_number, 3)

    def test_hidden_strength_does_not_change_real_ai_choices_and_later_reveal_does_not_rewrite_history(self):
        state = small_state(size=32, bot_zero=True, base_radius=2)
        state.board.terrain[0][1] = MINE
        state.board.rebuild_statistics()
        state.board.world_revision += 1
        state.touch()
        ensure_intel(state)
        other = loads_game(dumps_game(state)).state
        other.board.set_power(31, 31, 987654)
        other.touch()
        refresh_intel(other)
        one, two = view_for(state, 0), view_for(other, 0)
        self.assertEqual((one.owner, one.power, one.terrain), (two.owner, two.power, two.terrain))
        first, second = plan_ai_actions(state), plan_ai_actions(other)
        self.assertTrue(first.commands)
        self.assertEqual(first.commands, second.commands)
        self.assertEqual(first.rng_after, second.rng_after)
        self.assertEqual(first.memory, second.memory)
        rules = Rules()
        self.assertTrue(rules.end_turn(state).ok)
        recruited = rules.apply(state, Action("recruit", "red", target=(31, 31)))
        self.assertTrue(recruited.ok)
        event = next(event for event in recruited.events if event.kind == "recruit")
        hidden = event.for_faction(0)
        self.assertEqual(hidden.kind, "hidden")
        rules.end_turn(state)
        rules.end_turn(state)
        self.assertTrue(rules.apply(state, Action("spy", 0, target=(31, 31))).ok)
        self.assertEqual(view_for(state, 0).cell(31, 31).power, 4)
        self.assertEqual(event.for_faction(0), hidden)
        self.assertNotIn("gold_after", hidden.payload)

    def test_future_or_expired_spy_and_unproved_ruin_source_are_rejected_on_save(self):
        for expires in (0, 999):
            state = small_state()
            ensure_intel(state)
            state.intel[0]["spies"] = [{"center": (4, 4), "radius": 1, "expires_on": expires}]
            with self.assertRaises(SaveError):
                dumps_game(state)
        state = small_state()
        ensure_intel(state)
        state.intel[0]["spies"] = [{"center": (4, 4), "radius": 1, "expires_on": 1, "origin": (2, 2)}]
        with self.assertRaises(SaveError):
            dumps_game(state)


class IntegratedModesAndCompatibilityTests(unittest.TestCase):
    def test_district_connectivity_and_resource_objects_work_before_faction_zero_elimination(self):
        state = GameState.new_game(GameSettings(map_size=64, seed="integrated-district",
                                               start_mode="district", district_size=4),
                                   factions=[Faction(0, "Zero"), Faction("red", "Red", "bot"),
                                             Faction(-7, "Seven", "bot")])
        reached = state.board.reachable()
        occupied = set()
        for who in state.factions:
            cells = state.board.territories[who]
            self.assertEqual(len(cells), 4)
            self.assertEqual(sorted(state.board.power[r][c] for r, c in cells), [1, 1, 1, 3])
            self.assertFalse(occupied & cells)
            occupied.update(cells)
            self.assertIn(state.factions[who].start, reached)
        self.assertTrue(set(state.ruins) <= reached)
        self.assertTrue(all((r, c) in reached for r in range(64) for c in range(64)
                            if state.board.terrain[r][c] == MINE))

    def test_handoff_load_is_inert_and_fresh_world_has_independent_identity(self):
        state = small_state()
        rules = Rules()
        self.assertTrue(rules.end_turn(state).ok)
        state.phase = "handoff"
        before = gameplay(state)
        with patch.object(Rules, "apply", side_effect=AssertionError("load acted")), \
             patch("strategy.intel.begin_turn", side_effect=AssertionError("load paid/expired turn")):
            restored = loads_game(dumps_game(state)).state
        self.assertEqual(restored.phase, "handoff")
        self.assertEqual(gameplay(restored), before)
        wallet = restored.factions["red"].gold
        self.assertFalse(rules.apply(restored, Action("recruit", "red", target=(7, 7))).ok)
        restored.phase = "human"  # Ready не вызывает end_turn или повторный доход.
        self.assertEqual(restored.factions["red"].gold, wallet)
        settings = GameSettings(map_size=8, seed="same-new-world", ruin_density=0)
        old, fresh = GameState.new_game(settings), GameState.new_game(settings)
        self.assertNotEqual(old.stats["game_id"], fresh.stats["game_id"])
        self.assertNotEqual(view_for(old, 1).world_id, view_for(fresh, 1).world_id)
        old.board.set_power(0, 0, 123)
        self.assertEqual(fresh.board.power[0][0], 3)

    def test_legacy_generator_two_is_read_without_rebuild_and_new_game_uses_three(self):
        legacy = GameState.new_game(GameSettings(map_size=8, seed="gen-two-integrated", ruin_density=0))
        before = legacy.board.terrain, legacy.board.owner, legacy.board.power
        document = json.loads(dumps_game(legacy))
        document["settings"]["generator_version"] = 2
        for field in ("unit_type", "start_mode", "district_size", "ruin_density", "ruin_gold",
                      "ruin_reinforcements", "ruin_intel_radius", "pillage_loot", "pillage_turns"):
            document["settings"].pop(field, None)
        with patch.object(BoardModel, "setup", side_effect=AssertionError("load regenerated world")):
            restored = loads_game(json.dumps(document)).state
        self.assertEqual(restored.settings.generator_version, 2)
        self.assertEqual((restored.board.terrain, restored.board.owner, restored.board.power), before)
        current = GameState.new_game(GameSettings(map_size=8, seed="gen-three-integrated"))
        self.assertEqual(current.settings.generator_version, 3)

    def test_scenario_with_two_alive_records_once_after_reload_and_main_stays_unlimited(self):
        state = build_scenario("reinforce_route")
        engine = OrdersEngine(state)
        self.assertTrue(engine.queue_route(0, (3, 1), (3, 3), 5).ok)
        self.assertTrue(all(result.ok for result in engine.drain()))
        self.assertEqual(scenario_status(state)["status"], "won")
        self.assertEqual(len(state.alive_ids), 2)
        self.assertIsNone(state.winner)
        self.assertEqual(ended_results(state)["winner"], 0)
        checkpoint = dumps_game(state)
        with tempfile.TemporaryDirectory() as directory:
            manager = RecordManager(Path(directory) / "records.json")
            self.assertTrue(manager.record(state))
            with patch.object(Rules, "apply", side_effect=AssertionError("load rewarded again")):
                restored = loads_game(checkpoint).state
            before = restored.board.power[3][1:4], restored.factions[0].gold, len(restored.events)
            self.assertFalse(manager.record(restored))
            self.assertEqual(len(manager.load()), 1)
            self.assertEqual(manager.load()[0]["winner"], 0)
            self.assertEqual((restored.board.power[3][1:4], restored.factions[0].gold, len(restored.events)), before)
        main = GameState.new_game(GameSettings(map_size=8, seed="main-no-orders-limit", ruin_density=0))
        for _ in range(12):
            self.assertTrue(Rules().end_turn(main).ok)
        self.assertIsNone(scenario_status(main))
        self.assertIsNone(main.winner)
        self.assertNotEqual(main.phase, "finished")

    def test_51_id_spec_progress_and_behavior_audit_have_exactly_the_same_ids(self):
        spec = set(re.findall(r"^- (\d{2}):", (ROOT / "GREEN_SPEC.md").read_text(encoding="utf-8"), re.M))
        progress = re.findall(r"^\|\s*(\d{2})\s*\|", (ROOT / "GREEN_PROGRESS.md").read_text(encoding="utf-8"), re.M)
        audit = re.findall(r"^\|\s*(\d{2})\s*\|", (ROOT / "INTEGRATION_AUDIT.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(GREEN_IDS), 51)
        self.assertEqual(spec, GREEN_IDS)
        self.assertEqual(len(progress), 51)
        self.assertEqual(len(audit), 51)
        self.assertEqual(set(progress), GREEN_IDS)
        self.assertEqual(set(audit), GREEN_IDS)


if __name__ == "__main__":
    unittest.main()
