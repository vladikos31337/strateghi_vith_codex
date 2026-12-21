"""Actual old-rules whole-own-turn behavior and persistent shared work bounds."""
from dataclasses import replace
import copy
import unittest

from test_yellow_ai_reproductions import build_position, repro_a, repro_b, repro_c
from strategy import ai
from strategy.ai_turn import AITurn, meaningful_signature, run_ai_turn
from strategy.intel import refresh_intel, view_for
from strategy.orders import OrdersEngine
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.rules import Action, Rules
from strategy.settings import MINE


class ActiveAITurnTests(unittest.TestCase):
    def test_A_all_profiles_expand_without_neutral_guard_three(self):
        for profile in ("balanced", "aggressor", "economist", "defender"):
            with self.subTest(profile=profile):
                state = repro_a(profile)
                result = run_ai_turn(state, end_turn=False)
                self.assertEqual(state.board.count_cells("bot"), 3)
                self.assertEqual(state.factions["bot"].gold, 1)
                self.assertEqual([command.kind for command in result.commands], ["capture", "capture"])
                self.assertFalse(result.failures)
                self.assertEqual(state.turn_number, 1)

    def test_B_full_production_driver_replans_new_knowledge_in_same_turn(self):
        state = repro_b()
        result = run_ai_turn(state, end_turn=False)
        self.assertEqual(state.board.count_cells("bot"), 31)
        self.assertEqual(state.factions["bot"].gold, 0)
        self.assertEqual(sum(command.kind == "capture" for command in result.commands), 30)
        self.assertGreaterEqual(result.passes, 2)
        self.assertEqual(state.turn_number, 1)
        self.assertEqual(state.round_number, 1)
        self.assertFalse(any(event.kind == "turn" for event in state.events))
        ledger = state.ai_memory["bot"]["turn_context"]
        self.assertEqual(ledger["initial"], ledger["spent"] + ledger["remaining"])
        self.assertLessEqual(result.work_spent, 50000)

    def test_C_concentration_reaches_seven_and_attacks_without_any_hire_or_money(self):
        state = repro_c()
        result = run_ai_turn(state, end_turn=False)
        attacks = [event for event in state.events if event.kind == "attack"]
        self.assertEqual(len(attacks), 1)
        self.assertEqual(attacks[0].payload["source_before"], 7)
        self.assertEqual(attacks[0].payload["amount"], 6)
        self.assertEqual(attacks[0].payload["power_before"], 5)
        self.assertEqual(attacks[0].payload["gold_before"], 0)
        self.assertTrue(attacks[0].payload["captured"])
        self.assertEqual(state.board.owner[3][4], "bot")
        self.assertFalse(any(command.kind == "recruit" for command in result.commands))
        self.assertEqual(state.factions["bot"].gold, 0)
        self.assertEqual([state.board.power[3][c] for c in (1, 2, 3, 4)], [1, 1, 1, 1])

    def test_real_known_threat_defends_valuable_mine_instead_of_unrelated_plain_expansion(self):
        state = build_position(16, 7, "defender", {(0, 0): 3, (0, 1): 1},
                               {(0, 2): 12, (15, 15): 3})
        state.board.terrain[0][1] = MINE
        state.board.rebuild_statistics()
        refresh_intel(state)
        result = run_ai_turn(state, end_turn=False)
        self.assertGreater(state.board.power[0][1], 1)
        self.assertFalse(any(command.kind == "capture" for command in result.commands))
        self.assertTrue(any(command.kind in {"route", "recruit"} for command in result.commands))

    def test_neutral_no_funds_garrisons_do_not_trade_troops_for_four_turns(self):
        state = build_position(12, 0, "balanced", {(3, 3): 3, (3, 4): 1}, {(11, 11): 3})
        state.settings = state.board.settings = replace(state.settings, plain_income=0, mine_income=0)
        state.board.rebuild_statistics()
        for _ in range(4):
            result = run_ai_turn(state)
            self.assertFalse(any(command.kind == "route" for command in result.commands))
            self.assertTrue(Rules().end_turn(state))
        self.assertEqual((state.board.power[3][3], state.board.power[3][4]), (3, 1))

    def test_no_three_idle_own_turns_with_safe_affordable_expansion(self):
        state = repro_a()
        areas = [state.board.count_cells("bot")]
        for _ in range(3):
            result = run_ai_turn(state)
            areas.append(state.board.count_cells("bot"))
            self.assertTrue(result.end_turn_committed)
            self.assertTrue(Rules().end_turn(state))
        self.assertTrue(all(b > a for a, b in zip(areas, areas[1:])), areas)

    def test_same_turn_budget_is_not_reset_by_accept_replan_new_controller_or_checkpoint(self):
        state = repro_b()
        result = run_ai_turn(state, end_turn=False)
        before = copy.deepcopy(state.ai_memory["bot"]["turn_context"])
        again = AITurn(state)
        self.assertEqual(again.context["remaining"], before["remaining"])
        self.assertEqual(again.next_decision(), "end")
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(AITurn(restored).context, before)
        self.assertEqual(result.work_spent, before["spent"])

    def test_partial_paused_work_is_charged_saved_and_does_not_commit_rng_or_revision(self):
        state = repro_b()
        controller = AITurn(state)
        before_revision, before_rng = state.revision, state.rng_ai.getstate()
        planning = controller.start_planning()
        self.assertIsNone(next(planning))
        self.assertGreater(planning.work_done, 0)
        charged = planning.work_done
        remaining = controller.context["remaining"]
        self.assertEqual(controller.context["spent"], charged)
        self.assertEqual(state.revision, before_revision)
        self.assertEqual(state.rng_ai.getstate(), before_rng)
        planning.pause()
        restored = loads_game(dumps_game(state)).state
        resumed = AITurn(restored)
        self.assertEqual(resumed.context["remaining"], remaining)
        self.assertEqual(resumed.context["spent"], charged)
        self.assertEqual(restored.rng_ai.getstate(), before_rng)
        second = resumed.start_planning()
        self.assertIsNone(next(second))
        self.assertLess(resumed.context["remaining"], remaining)
        second.discard()

    def test_completed_stale_plan_is_charged_and_retry_does_not_refund(self):
        state = repro_a()
        controller = AITurn(state)
        planning = controller.start_planning()
        try:
            while True:
                next(planning)
        except StopIteration as result:
            plan = result.value
        spent, rng = controller.context["spent"], state.rng_ai.getstate()
        self.assertGreater(spent, 0)
        state.touch()
        self.assertFalse(controller.accept(plan))
        self.assertEqual(controller.context["spent"], spent)
        self.assertEqual(state.rng_ai.getstate(), rng)
        self.assertEqual(controller.next_decision(), "plan")
        retry = controller.start_planning()
        try:
            while True:
                next(retry)
        except StopIteration as result:
            self.assertTrue(controller.accept(result.value))
        self.assertGreater(controller.context["spent"], spent)

    def test_tiny_whole_turn_work_limit_terminates_without_overspend_or_reset(self):
        state = repro_b()
        state.settings = state.board.settings = replace(state.settings, ai_work_budget=200)
        result = run_ai_turn(state, end_turn=False)
        self.assertEqual(result.work_spent, 200)
        self.assertEqual(result.remaining_work, 0)
        self.assertEqual(result.stop_reason, "work_limit")
        before = copy.deepcopy(state.board.owner)
        self.assertEqual(AITurn(state).next_decision(), "end")
        self.assertEqual(state.board.owner, before)

    def test_metadata_revisions_logs_and_completed_order_ids_are_not_game_progress(self):
        state = repro_c()
        controller = AITurn(state)
        before = meaningful_signature(state)
        state.touch()
        state.emit("rally_changed", "bot", (3, 1), {"note": "metadata only"})
        self.assertEqual(meaningful_signature(state), before)
        engine = OrdersEngine(state)
        issued = engine.issue("bot", (3, 1), (3, 2), 1)
        self.assertTrue(issued)
        self.assertNotEqual(meaningful_signature(state), before)
        engine.cancel(issued.order["id"])
        self.assertEqual(meaningful_signature(state), before)
        self.assertEqual(controller.context["spent"], 0)

    def test_legacy_accepted_queue_resumes_exactly_but_gets_no_unknown_work_refill(self):
        state = repro_a()
        plan = ai.plan_ai_actions(state)
        self.assertTrue(ai.accept_plan(state, plan))
        controller = AITurn(state)
        self.assertTrue(controller.context["legacy_budget_unknown"])
        self.assertEqual(controller.context["remaining"], 0)
        result = run_ai_turn(state)
        self.assertEqual(state.board.count_cells("bot"), 3)
        self.assertEqual(result.work_spent, 0)
        self.assertEqual(result.stop_reason, "legacy_budget_unknown_until_next_turn")
        self.assertTrue(result.end_turn_committed)
        self.assertTrue(Rules().end_turn(state))
        self.assertEqual(AITurn(state).context["remaining"], 50000)

    def test_speed_options_do_not_change_actions_rng_wallet_or_shared_work(self):
        normal = repro_b()
        fast = loads_game(dumps_game(normal)).state
        fast.settings = fast.board.settings = replace(fast.settings, display_speed="fast", sound_enabled=False)
        one, two = run_ai_turn(normal, end_turn=False), run_ai_turn(fast, end_turn=False)
        self.assertEqual(one.commands, two.commands)
        self.assertEqual((one.work_spent, one.remaining_work), (two.work_spent, two.remaining_work))
        self.assertEqual(normal.board.owner, fast.board.owner)
        self.assertEqual(normal.board.power, fast.board.power)
        self.assertEqual(normal.rng_ai.getstate(), fast.rng_ai.getstate())

    def test_corrupt_work_ledger_is_rejected_before_save_or_load(self):
        state = repro_a()
        AITurn(state)
        original = copy.deepcopy(state.ai_memory["bot"]["turn_context"])
        for changes in ({"remaining": 50001}, {"spent": -1}, {"initial": 1},
                        {"actor": "enemy"}, {"turn_number": 999}, {"passes_finished": 4}):
            state.ai_memory["bot"]["turn_context"] = {**copy.deepcopy(original), **changes}
            with self.subTest(changes=changes), self.assertRaises(SaveError):
                dumps_game(state)


if __name__ == "__main__":
    unittest.main()
