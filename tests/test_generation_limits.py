"""Bounded rejection/repair for configuration edge cases."""

import random
import unittest
from unittest.mock import patch

from strategy.model import BoardModel, GameState
from strategy.settings import GENERATOR_VERSION, MINE, MOUNTAIN, GameSettings


class GenerationLimitTests(unittest.TestCase):
    def test_impossible_free_areas_and_spacing_are_rejected(self):
        for kwargs in ({"map_size": 8, "start_clear_radius": 8},
                       {"map_size": 12, "min_start_distance": 23},
                       {"resource_radius": 2}, {"start_mine_count": 3}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                GameSettings(**kwargs)
        board = BoardModel(settings=GameSettings(map_size=8, min_start_distance=4),
                           faction_ids=tuple(range(8)))
        old_arrays = board.owner, board.terrain, board.power
        with self.assertRaisesRegex(ValueError, "расстояние"):
            board.setup()
        self.assertIs(board.owner, old_arrays[0])
        self.assertIs(board.terrain, old_arrays[1])
        self.assertIs(board.power, old_arrays[2])
        self.assertEqual(board.world_revision, 0)
        compact = BoardModel(settings=GameSettings(map_size=8, start_clear_radius=0),
                             faction_ids=tuple(range(8)))
        compact.setup()
        self.assertEqual(len(compact.starts), 8)

    def test_custom_starts_obey_explicit_spacing(self):
        board = BoardModel(settings=GameSettings(map_size=12, min_start_distance=10))
        with self.assertRaisesRegex(ValueError, "расстояние"):
            board.setup({1: (0, 0), 2: (0, 7)})
        board.setup({1: (0, 0), 2: (11, 11)})
        self.assertEqual(board.starts[2], (11, 11))

    def test_unknown_generator_version_does_not_generate_a_mislabeled_world(self):
        board = BoardModel(settings=GameSettings(map_size=8, generator_version=GENERATOR_VERSION + 1))
        with self.assertRaisesRegex(ValueError, "версия"):
            board.setup()

    def test_extreme_density_uses_bounded_placement_layers_and_single_repair(self):
        class CountingRandom(random.Random):
            shuffles = 0
            def shuffle(self, sequence):
                self.shuffles += 1
                super().shuffle(sequence)
        for mountains, mines in ((1.0, 0.0), (.8, .15), (0.0, 1.0)):
            with self.subTest(mountains=mountains, mines=mines):
                rng = CountingRandom(128)
                board = BoardModel(64, faction_ids=tuple(range(8)), mountain_density=mountains,
                                   mine_density=mines, rng=rng)
                layers = {"soft_calls": 0}
                real_soft = board._generate_soft_terrain
                def soft_layer(protected):
                    layers["soft_calls"] += 1
                    layers["base_shuffles"] = rng.shuffles
                    before = rng.shuffles
                    real_soft(protected)
                    layers["soft_shuffles"] = rng.shuffles - before
                with patch.object(board, "_generate_soft_terrain", side_effect=soft_layer), \
                        patch.object(board, "_repair_connectivity", wraps=board._repair_connectivity) as repair:
                    board.setup()
                self.assertEqual(layers, {"soft_calls": 1, "base_shuffles": 1, "soft_shuffles": 1})
                self.assertEqual(repair.call_count, 1)
                self.assertEqual(rng.shuffles, 2, "GEN5 placement and soft terrain are separate bounded layers")
                self.assertLessEqual(board.repaired_mountains, 64 * 64)
                self.assertEqual(len(board.reachable()),
                                 sum(cell != MOUNTAIN for row in board.terrain for cell in row))
                if mountains == 0:
                    self.assertGreater(sum(row.count(MINE) for row in board.terrain), 3000)

    def test_actual_seed_is_saved_and_reproduces_an_automatically_seeded_world(self):
        state = GameState.new_game(GameSettings(map_size=12))
        self.assertIsInstance(state.settings.seed, int)
        replica = GameState.new_game(state.settings)
        self.assertEqual(replica.board.terrain, state.board.terrain)
        self.assertEqual(replica.board.owner, state.board.owner)
        self.assertEqual(replica.board.power, state.board.power)
        self.assertEqual(replica.rng_ai.getstate(), state.rng_ai.getstate())


if __name__ == "__main__":
    unittest.main()
