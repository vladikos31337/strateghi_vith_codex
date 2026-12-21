"""Подготовленные уроки выполняются настоящими Rules/Orders/честным ИИ."""

import unittest
from unittest.mock import patch

from strategy.ai import (
    accept_plan, advance_pending, clear_pending, execute_command,
    pending_commands, plan_ai_actions,
)
from strategy.model import GameState
from strategy.orders import OrdersEngine
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.rules import Action, Rules
from strategy.scenarios import (
    HUMAN, OPPONENT, build_scenario, evaluate_scenario, restart_scenario,
    scenario_catalog, scenario_status, validate_scenario,
)
from strategy.settings import CURRENT_RULES_VERSION, GameSettings, MINE, MOUNTAIN
from strategy.configuration import NewGameConfig


def bot_turn(state, case):
    case.assertEqual(state.current_faction.controller, "bot")
    plan = plan_ai_actions(state)
    case.assertTrue(accept_plan(state, plan))
    attempted = []
    while pending_commands(state) and scenario_status(state)["status"] == "running":
        command = pending_commands(state)[0]
        result = execute_command(state, command)
        case.assertTrue(result.ok, (command, result.reason))
        advance_pending(state)
        attempted.append(command)
        engine = OrdersEngine(state)
        while engine.active and scenario_status(state)["status"] == "running":
            case.assertTrue(all(result.ok for result in engine.step()))
    if scenario_status(state)["status"] != "running":
        clear_pending(state)
        return attempted
    case.assertTrue(Rules().end_turn(state).ok)
    case.assertEqual(state.current_actor, HUMAN)
    return attempted


def initial_world(state):
    return (state.settings, tuple(map(tuple, state.board.owner)),
            tuple(map(tuple, state.board.terrain)), tuple(map(tuple, state.board.power)),
            tuple((who, faction.gold) for who, faction in state.factions.items()),
            state.board.rng.getstate(), state.rng_ai.getstate(), state.scenario)


class PreparedScenarioTests(unittest.TestCase):
    def test_catalog_small_maps_only_existing_systems_and_independent_metadata(self):
        catalog = scenario_catalog()
        self.assertEqual({item["id"] for item in catalog}, {"save_mine", "reinforce_route", "break_pass"})
        for item in catalog:
            self.assertIn(item["map_size"], (8, 12))
            self.assertTrue(3 <= item["max_own_turns"] <= 5)
            state = build_scenario(item["id"])
            validate_scenario(state)
            self.assertEqual(state.current_actor, HUMAN)
            self.assertEqual(state.scenario["status"], "running")
            self.assertFalse(state.settings.fog_enabled)
            self.assertEqual(state.settings.rules_version, 1)
            self.assertEqual((state.settings.capture_cost, state.settings.recruit_cost,
                              state.settings.plain_income, state.settings.mine_income), (3, 2, 1, 3))
            self.assertFalse(state.settings.supply_enabled or state.settings.upkeep_enabled
                             or state.settings.isolation_attrition)
            self.assertEqual((state.settings.forest_density, state.settings.swamp_density,
                              state.settings.river_density), (0, 0, 0))
            self.assertEqual(state.settings.ruin_density, 0)
            self.assertFalse(state.ruins)
            self.assertEqual(state.turn_number, 1)
            self.assertEqual(state.scenario["completed_own_turns"], 0)
            self.assertEqual(len(state.alive_ids), 2)
            reached = state.board.reachable(state.board.starts[HUMAN])
            self.assertIn(state.board.starts[OPPONENT], reached)
        catalog[0]["parameters"]["mine"] = (0, 0)
        self.assertEqual(build_scenario("save_mine").scenario["parameters"]["mine"], (3, 3))
        # Pinning basic lessons must never downgrade the ordinary NEW factory.
        current = NewGameConfig().settings()
        self.assertEqual(current.rules_version, CURRENT_RULES_VERSION)
        self.assertTrue(current.supply_enabled and current.upkeep_enabled)

    def test_save_mine_solution_survives_real_bot_turn_then_wins_with_real_attack(self):
        state, rules = build_scenario("save_mine"), Rules()
        moved = rules.apply(state, Action("move", HUMAN, (3, 2), (3, 3), amount=5))
        self.assertTrue(moved.ok)
        self.assertEqual((state.board.power[3][2], state.board.power[3][3]), (3, 7))
        self.assertTrue(rules.end_turn(state).ok)
        actions = bot_turn(state, self)
        self.assertTrue(actions, "Opponent must use the real funded planning/execution path")
        before = rules.forecast(state, Action("attack", HUMAN, (3, 3), (3, 4)))
        self.assertTrue(before.combat.captured)
        captured = rules.apply(state, Action("attack", HUMAN, (3, 3), (3, 4)))
        self.assertTrue(captured.ok)
        self.assertTrue(captured.combat.captured)
        self.assertEqual(state.board.owner[3][3], HUMAN)
        self.assertEqual(state.board.terrain[3][3], MINE)
        self.assertEqual(state.scenario["status"], "won")
        self.assertLessEqual(state.scenario["completed_own_turns"], 4)
        self.assertIsNone(state.winner)  # Учебная цель, а не уничтожение дальней базы.
        self.assertEqual(state.phase, "finished")

    def test_save_mine_failure_is_actual_bot_capture_not_scripted_mutation(self):
        state, rules = build_scenario("save_mine"), Rules()
        self.assertTrue(rules.end_turn(state).ok)
        actions = bot_turn(state, self)
        self.assertTrue(any(action.kind == "attack" for action in actions))
        self.assertEqual(state.board.owner[3][3], OPPONENT)
        self.assertEqual(state.scenario["status"], "lost")
        self.assertIn("Шахта", state.scenario["message"])
        self.assertTrue(any(event.kind == "attack" and event.cell == (3, 3)
                            and event.payload["captured"] for event in state.events))

    def test_reinforce_solution_uses_fixed_five_route_and_order_done(self):
        state, rules = build_scenario("reinforce_route"), Rules()
        self.assertTrue(rules.end_turn(state).ok)
        bot_turn(state, self)
        engine = OrdersEngine(state)
        issued = engine.queue_route(HUMAN, (3, 1), (3, 3), amount=5)
        self.assertTrue(issued.ok)
        self.assertEqual(issued.order["path"], [(3, 1), (3, 2), (3, 3)])
        self.assertTrue(all(result.ok for result in engine.drain()))
        self.assertEqual(state.board.power[3][1:4], [3, 4, 7])
        self.assertEqual(issued.order["status"], "done")
        self.assertTrue(any(event.kind == "order_done" for event in state.events))
        self.assertEqual(state.scenario["status"], "won")
        self.assertEqual(state.scenario["completed_own_turns"], 1)

    def test_buying_five_at_target_or_direct_transfers_do_not_fake_route_goal(self):
        bought = build_scenario("reinforce_route")
        for _ in range(5):
            self.assertTrue(Rules().apply(bought, Action("recruit", HUMAN, target=(3, 3))).ok)
        self.assertEqual(bought.board.power[3][3], 7)
        self.assertEqual(bought.scenario["status"], "running")
        direct = build_scenario("reinforce_route")
        for source, target in (((3, 1), (3, 2)), ((3, 2), (3, 3))):
            self.assertTrue(Rules().apply(direct, Action("move", HUMAN, source, target, amount=5)).ok)
        self.assertEqual(direct.board.power[3][1:4], [3, 4, 7])
        self.assertEqual(direct.scenario["status"], "running")
        self.assertFalse(any(event.kind == "order_done" for event in direct.events))

    def test_break_pass_first_turn_solution_is_two_real_successful_attacks(self):
        state, rules = build_scenario("break_pass"), Rules()
        self.assertTrue(all(state.board.terrain[r][6] == MOUNTAIN for r in range(12) if r != 5))
        self.assertTrue(rules.apply(state, Action("move", HUMAN, (5, 4), (5, 5), amount=7)).ok)
        for source, target in (((5, 5), (5, 6)), ((5, 6), (5, 7))):
            result = rules.apply(state, Action("attack", HUMAN, source, target))
            self.assertTrue(result.ok)
            self.assertTrue(result.combat.captured)
        self.assertEqual(state.board.owner[5][6:8], [HUMAN, HUMAN])
        self.assertEqual(state.scenario["status"], "won")
        self.assertEqual(state.scenario["completed_own_turns"], 0)
        self.assertEqual(len([event for event in state.events if event.kind == "attack"]), 2)
        self.assertIsNone(state.winner)

    def test_break_pass_failed_attack_loses_critical_infantry_and_finishes_lesson(self):
        state = build_scenario("break_pass")
        result = Rules().apply(state, Action("attack", HUMAN, (5, 5), (5, 6)))
        self.assertTrue(result.ok)
        self.assertFalse(result.combat.captured)
        self.assertEqual(result.combat.attacker_losses, 2)
        self.assertEqual(state.board.power[5][5], 1)
        self.assertEqual(state.scenario["status"], "lost")
        self.assertIn("критические силы", state.scenario["message"])


class ScenarioClockAndPersistenceTests(unittest.TestCase):
    def test_deadline_counts_only_completed_human_turns_once_and_leaves_bot_turns_free(self):
        state, rules = build_scenario("reinforce_route"), Rules()
        for human_turn in range(1, 4):
            old_global_turn = state.turn_number
            self.assertTrue(rules.end_turn(state).ok)
            self.assertEqual(state.scenario["completed_own_turns"], human_turn)
            before = len(state.events), state.revision
            evaluate_scenario(state, completed_actor=HUMAN, completed_turn=old_global_turn)
            self.assertEqual((len(state.events), state.revision), before)
            if human_turn < 3:
                bot_turn(state, self)
                self.assertEqual(state.scenario["completed_own_turns"], human_turn)
                self.assertEqual(state.scenario["status"], "running")
            else:
                self.assertEqual(state.scenario["status"], "lost")
                self.assertIn("Лимит", state.scenario["message"])
                self.assertEqual(state.phase, "finished")

    def test_goal_can_finish_on_last_available_human_turn_without_extra_waiting(self):
        state, rules = build_scenario("reinforce_route"), Rules()
        for _ in range(2):
            self.assertTrue(rules.end_turn(state).ok)
            bot_turn(state, self)
        self.assertEqual(scenario_status(state)["own_turn"], 3)
        engine = OrdersEngine(state)
        self.assertTrue(engine.queue_route(HUMAN, (3, 1), (3, 3), amount=5).ok)
        self.assertTrue(all(result.ok for result in engine.drain()))
        self.assertEqual(state.scenario["status"], "won")
        self.assertEqual(state.scenario["completed_own_turns"], 2)

    def test_finished_scenario_is_idempotent_and_more_actions_do_not_change_it(self):
        state = build_scenario("reinforce_route")
        engine = OrdersEngine(state)
        engine.queue_route(HUMAN, (3, 1), (3, 3), 5)
        engine.drain()
        before = state.revision, len(state.events), state.factions[HUMAN].gold
        evaluate_scenario(state)
        evaluate_scenario(state, completed_actor=HUMAN, completed_turn=state.turn_number)
        self.assertEqual((state.revision, len(state.events), state.factions[HUMAN].gold), before)
        self.assertFalse(Rules().apply(state, Action("recruit", HUMAN, target=(3, 3))).ok)
        self.assertFalse(Rules().end_turn(state).ok)
        self.assertEqual((state.revision, len(state.events), state.factions[HUMAN].gold), before)

    def test_restart_is_fresh_deterministic_world_and_counters_with_new_record_identity(self):
        for item in scenario_catalog():
            state = build_scenario(item["id"])
            baseline = initial_world(build_scenario(item["id"]))
            old_id = state.stats["game_id"]
            state.factions[HUMAN].gold += 500
            state.scenario["status"], state.scenario["message"] = "lost", "test"
            state.phase = "finished"
            restarted = restart_scenario(state)
            self.assertEqual(initial_world(restarted), baseline)
            self.assertNotEqual(restarted.stats["game_id"], old_id)
            self.assertEqual(restarted.events, [])
            self.assertEqual(restarted.orders, [])
            self.assertEqual(restarted.ai_memory, {})
            self.assertEqual(restarted.phase, "human")
            validate_scenario(restarted)

    def test_load_mid_route_has_no_actions_callbacks_income_or_automatic_evaluation(self):
        state = build_scenario("reinforce_route")
        engine = OrdersEngine(state)
        engine.queue_route(HUMAN, (3, 1), (3, 3), 5)
        engine.step()
        self.assertEqual(state.board.power[3][1:4], [3, 9, 2])
        text = dumps_game(state)
        with patch("strategy.scenarios.evaluate_scenario", side_effect=AssertionError("load evaluated goal")), \
             patch.object(Rules, "apply", side_effect=AssertionError("load replayed action")), \
             patch("strategy.ai.iter_ai_plan", side_effect=AssertionError("load planned a bot")):
            restored = loads_game(text).state
        self.assertEqual(restored.scenario, state.scenario)
        self.assertEqual(restored.settings, state.settings)
        self.assertEqual(restored.events, state.events)
        self.assertEqual(restored.board.power[3][1:4], [3, 9, 2])
        self.assertEqual(restored.factions[HUMAN].gold, state.factions[HUMAN].gold)
        self.assertTrue(all(result.ok for result in OrdersEngine(restored).drain()))
        self.assertEqual(restored.board.power[3][1:4], [3, 4, 7])
        self.assertEqual(restored.scenario["status"], "won")

    def test_saved_deadline_and_finished_result_are_preserved_without_recounting(self):
        state = build_scenario("reinforce_route")
        Rules().end_turn(state)
        bot_turn(state, self)
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(restored.scenario["completed_own_turns"], 1)
        self.assertEqual(restored.scenario["last_completed_turn"], 1)
        for _ in range(2):
            Rules().end_turn(restored)
            if restored.scenario["status"] == "running":
                bot_turn(restored, self)
        self.assertEqual(restored.scenario["status"], "lost")
        again = loads_game(dumps_game(restored)).state
        self.assertEqual(again.scenario, restored.scenario)
        self.assertEqual(again.events, restored.events)

    def test_unknown_or_modified_saved_scenario_metadata_is_rejected(self):
        with self.assertRaises(ValueError):
            build_scenario("campaign editor")
        for key, value in (("id", "missing"), ("version", 999), ("human_id", False),
                           ("completed_own_turns", True), ("max_own_turns", 99)):
            state = build_scenario("reinforce_route")
            state.scenario[key] = value
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    validate_scenario(state)
                with self.assertRaises(SaveError):
                    dumps_game(state)

    def test_status_is_a_read_only_copy_and_main_mode_has_no_tutorial_turn_limit(self):
        state = build_scenario("reinforce_route")
        status = scenario_status(state)
        status["parameters"]["amount"] = 999
        self.assertEqual(state.scenario["parameters"]["amount"], 5)
        main = GameState.new_game(GameSettings(map_size=8, seed="unlimited-main", ruin_density=0))
        for _ in range(20):
            self.assertTrue(Rules().end_turn(main).ok)
        self.assertIsNone(scenario_status(main))
        self.assertEqual(main.turn_number, 21)
        self.assertNotEqual(main.phase, "finished")


if __name__ == "__main__":
    unittest.main()
