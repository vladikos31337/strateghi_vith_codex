"""Legacy three-field attack tuples must describe their simulated actions."""

import copy
import random
import unittest

from strategy.ai import plan_ai_actions
from strategy.model import BoardModel, Faction, GameState
from strategy.rules import Action, Rules
from strategy.settings import AI, MINE, MOUNTAIN, NEUTRAL, PLAIN, PLAYER, GameSettings


class LegacyAIAdapterTests(unittest.TestCase):
    def test_partial_attack_cannot_be_lost_by_legacy_tuple_conversion(self):
        original = BoardModel(settings=GameSettings(map_size=8, fog_enabled=False))
        rng = random.Random(9)
        for r in range(8):
            for c in range(8):
                original.terrain[r][c] = rng.choice((PLAIN, PLAIN, MINE, MOUNTAIN))
                if original.terrain[r][c] != MOUNTAIN:
                    owner = rng.choice((PLAYER, AI, NEUTRAL))
                    power = rng.randrange(1, 10)  # Keep the original seeded draw order.
                    original.set_owner(r, c, owner)
                    original.set_power(r, c, 0 if owner is NEUTRAL else power)
        before = copy.deepcopy((original.owner, original.power, original.terrain))
        rng_before = original.rng.getstate()
        for seed in (1, 2, 3):
            with self.subTest(seed=seed):
                commands = plan_ai_actions(original, 100, rng=random.Random(seed))
                self.assertEqual(commands, plan_ai_actions(original, 100, rng=random.Random(seed)))
                board = BoardModel(settings=original.settings)
                board.owner, board.power, board.terrain = copy.deepcopy(before)
                board.rebuild_statistics()
                state = GameState(board, factions=[Faction(PLAYER, "Human"),
                                  Faction(AI, "Bot", "bot", gold=100)], current_index=1)
                total = lambda: sum(board.power[r][c] for r in range(8) for c in range(8)
                                    if board.owner[r][c] is not NEUTRAL)
                expected = total()
                for item in commands:
                    if item[0] == "attack":
                        self.assertEqual(len(item), 3)
                        action = Action("attack", AI, source=item[1], target=item[2])
                    else:
                        self.assertEqual(len(item), 2)
                        action = Action("recruit" if item[0] == "reinforce" else item[0], AI, target=item[1])
                    result = Rules().apply(state, action)
                    self.assertTrue(result.ok, (seed, item, result.reason))
                    if action.kind == "attack":
                        expected -= result.combat.attacker_losses + result.combat.defender_losses
                    else:
                        expected += 1
                    self.assertEqual(total(), expected)
                    self.assertTrue(all(board.power[r][c] >= 1 for cells in board.territories.values()
                                        for r, c in cells))
                self.assertGreaterEqual(state.factions[AI].gold, 0)
        self.assertEqual((original.owner, original.power, original.terrain), before)
        self.assertEqual(original.rng.getstate(), rng_before)


if __name__ == "__main__":
    unittest.main()
