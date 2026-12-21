"""Final current-brain gates: retained savings, exact guard, production and IO."""

import copy
import random
import unittest

from test_yellow_ai_strategy import BOT, ENEMY, tactical, set_groups
from strategy.ai import plan_ai_actions
from strategy.ai_turn import run_ai_turn
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.rules import Action, Rules
from strategy.settings import MINE


class YellowAIModelTests(unittest.TestCase):
    def test_trait_summary_keeps_shared_strength_capture_and_count_losses_exact(self):
        from strategy.ai_yellow import _trait_estimate
        from strategy.rules import calculate_mixed_combat
        from strategy.settings import GameSettings, UNIT_TYPES, FOREST, PLAIN
        rng = random.Random(991)
        settings = GameSettings()
        for _ in range(50):
            sides = []
            for actor in (BOT, ENEMY):
                sides.append([dict(lot_id=(actor, index + 1), offset=0, count=rng.randrange(1, 21),
                                   type=rng.choice(UNIT_TYPES), xp=rng.randrange(4), shot_used=bool(rng.randrange(2)),
                                   charge_used=bool(rng.randrange(2)), recruit_id=None) for index in range(12)])
            terrain, building = rng.choice((FOREST, PLAIN)), rng.choice((None, "fort"))
            options = dict(terrain=terrain, building=building)
            n = sum(item["count"] for item in sides[0]) + 1
            original = calculate_mixed_combat(settings, n, *sides, **options)
            compact = calculate_mixed_combat(settings, n, _trait_estimate(sides[0], BOT),
                                             _trait_estimate(sides[1], ENEMY), **options)
            attrs = ("captured", "attack_power", "defense_power", "attacker_losses", "defender_losses",
                     "raw_attack_numerator", "raw_attack_denominator", "raw_defense_numerator", "raw_defense_denominator")
            self.assertEqual(tuple(getattr(original, key) for key in attrs), tuple(getattr(compact, key) for key in attrs))

    def test_large_perception_batches_replan_same_own_turn_without_eight_action_cap(self):
        from test_ai import fixture
        state = fixture(size=100, gold=60, owned={(50, 50): 3}, enemies={(0, 0): 3}, personality="economist")
        result = run_ai_turn(state, end_turn=False)
        self.assertFalse(result.failures)
        self.assertGreater(len(result.commands), 8)
        self.assertGreater(result.passes, 1)
        self.assertEqual(result.work_spent + result.remaining_work, 50000)
        self.assertEqual((state.current_actor, state.turn_number), ("bot", 1))
        self.assertEqual(state.factions["bot"].gold, 0)

    def test_saves_one_then_two_coins_for_real_safe_mine_and_buys_on_third_own_turn(self):
        state = tactical(owned={(0, 0): 3, (3, 3): 3}, gold=1,
            enemies={(14, 14): 3, (3, 4): 20}, terrain={(0, 1): MINE},
            passable={(0, 0), (0, 1), (3, 3), (3, 4), (14, 14)}, buildings={(3, 4): "fort"})
        balances = []
        for turn in range(3):
            before = len(state.events)
            result = run_ai_turn(state)
            self.assertFalse(result.failures)
            self.assertEqual(result.work_spent + result.remaining_work, 50000)
            events = [event for event in state.events[before:] if event.actor == BOT]
            self.assertFalse(any(event.kind == "recruit" and event.cell == (3, 3) for event in events))
            balances.append(state.factions[BOT].gold)
            if turn < 2:
                goal = state.ai_memory[BOT]["bank_goal"]
                self.assertEqual((goal["kind"], goal["target"], goal["cost"]), ("capture", (0, 1), 3))
                self.assertEqual(goal["missing"], 3 - goal["have"])
                self.assertTrue(Rules().end_turn(state).ok)
        self.assertEqual(balances, [1, 2, 0])
        self.assertEqual(state.board.owner[0][1], BOT)

    def test_retained_bank_target_changes_real_first_command_on_equal_current_view(self):
        first = []
        for target in ((2, 3), (3, 4)):
            state = tactical(owned={(3, 3): 3}, gold=3, personality="economist",
                terrain={(2, 3): MINE, (3, 4): MINE},
                passable={(3, 3), (2, 3), (3, 4), (14, 14)})
            state.ai_memory[BOT] = {"bank_goal": {"kind": "capture", "target": target,
                "cost": 3, "have": 2, "missing": 1, "unit_type": "infantry"}}
            plan = plan_ai_actions(state)
            self.assertTrue(plan.commands)
            self.assertEqual((plan.commands[0].kind, plan.commands[0].target), ("capture", target))
            first.append(plan.commands[0].target)
        self.assertNotEqual(first[0], first[1])

    def test_default_strong_reserve_send_leaves_actual_weak_suffix_safe(self):
        state = tactical(owned={(3, 2): 100, (3, 3): 1}, gold=0, personality="defender",
            enemies={(2, 2): 46, (3, 4): 80, (14, 14): 3}, terrain={(3, 3): MINE},
            passable={(3, 2), (3, 3), (2, 2), (3, 4), (14, 14)})
        state.factions[ENEMY].gold = 100
        set_groups(state, (3, 2), ("infantry", 50, 3, False, False),
                   ("infantry", 50, 0, False, False))
        result = run_ai_turn(state)
        self.assertFalse(result.failures)
        self.assertTrue(any(command.kind == "route" for command in result.commands))
        preview = Rules().forecast(state, Action("attack", ENEMY, source=(2, 2), target=(3, 2)))
        self.assertTrue(preview.ok)
        self.assertFalse(preview.combat.captured)

    def test_rear_factory_stops_production_at_real_packet_and_reuses_directive_id(self):
        state = tactical(owned={(3, 1): 2, (3, 2): 1, (3, 3): 2}, gold=10,
            enemies={(3, 4): 7, (14, 14): 3}, terrain={(3, 3): MINE}, personality="defender",
            buildings={(3, 1): "barracks"}, passable={(3, c) for c in range(1, 5)} | {(14, 14)})
        result = run_ai_turn(state)
        self.assertFalse(result.failures)
        self.assertTrue(any(command.kind == "set_logistics" for command in result.commands))
        self.assertTrue(any(command.kind == "route" for command in result.commands))
        self.assertTrue(any(command.kind == "recruit" and command.target == (3, 1) for command in result.commands))
        self.assertGreater(state.factions[BOT].gold, 0)
        identifier = state.logistics[BOT][(3, 1)]["id"]
        Rules().end_turn(state)
        again = run_ai_turn(state)
        self.assertFalse(again.failures)
        self.assertEqual(state.logistics[BOT][(3, 1)]["id"], identifier)
        self.assertFalse(any(command.kind == "set_logistics" for command in again.commands))

    def test_generated_pending_actions_and_known_new_goal_memory_roundtrip_or_reject(self):
        from strategy.ai import accept_plan
        state = tactical(owned={(3, 3): 1}, gold=6,
            enemies={(3, 5): 6, (14, 14): 3}, buildings={(3, 3): "barracks"},
            passable={(3, 3), (3, 5), (14, 14)})
        plan = plan_ai_actions(state)
        self.assertTrue(accept_plan(state, plan))
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(loaded.ai_memory, state.ai_memory)
        self.assertEqual(loaded.rng_ai.getstate(), state.rng_ai.getstate())
        state.ai_memory[BOT]["bank_goal"] = 42
        with self.assertRaises(SaveError):
            dumps_game(state)


if __name__ == "__main__":
    unittest.main()
