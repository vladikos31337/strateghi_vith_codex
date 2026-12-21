"""GEN4 regressions: terrain paths, deterministic resources, and rollback."""

import copy
import random
import unittest
from collections import deque
from dataclasses import replace
from unittest.mock import patch

from strategy.model import BoardModel, GameState, measure_start_distances, placement_distance_band
from strategy.persistence import dumps_game, loads_game
from strategy.settings import GENERATOR_VERSION, GameSettings, MINE, MOUNTAIN


def signature(board):
    return (board.starts, board.start_cells, board.owner, board.power, board.terrain,
            board.resource_guarantees, board.generated_ruins)


def distances(board, source):
    result, queue = {source: 0}, deque([source])
    while queue:
        r, c = queue.popleft()
        for nr, nc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
            if (0 <= nr < board.size and 0 <= nc < board.size
                    and board.terrain[nr][nc] != MOUNTAIN and (nr, nc) not in result):
                result[nr, nc] = result[r, c] + 1
                queue.append((nr, nc))
    return result


class YellowGenerationTests(unittest.TestCase):
    def test_seed_replays_odd_factions_and_global_rng_cannot_change_world(self):
        self.addCleanup(random.setstate, random.getstate())
        settings = GameSettings(map_size=64, seed="007", placement_mode="close", start_mode="district")
        boards = []
        for global_seed in (1, 909):
            random.seed(global_seed)
            board = BoardModel(settings=settings, faction_ids=(0, "0", -7, "west", 22))
            board.setup()
            boards.append(board)
        self.assertEqual(signature(boards[0]), signature(boards[1]))
        b = boards[0]
        self.assertEqual(b.size, 64)
        for r in range(b.size):
            for c in range(b.size):
                self.assertEqual(b.terrain[r][c], b.terrain[b.size - 1 - r][b.size - 1 - c])

    def test_every_reserved_mine_has_short_real_path_and_equal_local_quota(self):
        for seed in (0, "different-seed"):
            for count in (3, 7, 8):
                settings = GameSettings(map_size=64, seed=seed, placement_mode="close", start_mode="district")
                b = BoardModel(settings=settings, faction_ids=tuple(range(count)))
                b.setup()
                self.assertTrue(b.balanced_resources)
                for who, source in b.starts.items():
                    paths = distances(b, source)
                    nearby = [cell for cell, length in paths.items()
                              if length <= settings.resource_radius and b.terrain[cell[0]][cell[1]] == MINE]
                    self.assertEqual(len(nearby), settings.start_mine_count)
                    self.assertEqual(set(nearby), set(b.resource_guarantees[who]))
                    self.assertEqual(len(paths), sum(t != MOUNTAIN for row in b.terrain for t in row))

    def test_generation_failure_restores_old_world_references_caches_and_rng(self):
        b = BoardModel(settings=GameSettings(map_size=64, seed=42, placement_mode="close", start_mode="district"))
        b.setup()
        base = b.starts[b.faction_ids[0]]
        b.towers.add(base)
        b._pillage[base] = {"claimed": True, "remaining": 2}
        old_fields = b.__dict__.copy()
        old_signature = copy.deepcopy(signature(b))
        old_rng = b.rng.getstate()
        with patch.object(b, "_repair_start_routes", side_effect=ValueError("forced late failure")):
            with self.assertRaisesRegex(ValueError, "forced late failure"):
                b.setup()
        self.assertEqual(signature(b), old_signature)
        self.assertEqual(b.rng.getstate(), old_rng)
        for field in ("owner", "power", "terrain", "towers", "_pillage", "territories", "income"):
            self.assertIs(b.__dict__[field], old_fields[field])
        self.assertEqual(b._pillage[base]["remaining"], 2)

    def test_impossible_minimum_spacing_rejects_without_partial_reset(self):
        b = BoardModel(settings=GameSettings(map_size=64, seed=3, placement_mode="close"))
        b.setup()
        old = copy.deepcopy(signature(b))
        old_rng = b.rng.getstate()
        b.settings = replace(b.settings, min_start_distance=100)
        with self.assertRaisesRegex(ValueError, "минимальное расстояние"):
            b.setup()
        self.assertEqual(signature(b), old)
        self.assertEqual(b.rng.getstate(), old_rng)

    def test_all_mountain_density_repairs_bounded_routes_without_mines(self):
        for preset in ("close", "normal", "far"):
            b = BoardModel(settings=GameSettings(map_size=64, seed=1, placement_mode=preset,
                           start_mode="district", mountain_density=1, mine_density=0, ruin_density=0),
                           faction_ids=tuple(range(8)))
            b.setup()
            band = placement_distance_band(64, 8, preset)
            self.assertTrue(all(band["min"] <= n <= band["max"] for n in measure_start_distances(b).values()))
            self.assertLessEqual(b.repaired_mountains, b.size ** 2)
            reached = distances(b, next(iter(b.starts.values())))
            self.assertEqual(len(reached), sum(t != MOUNTAIN for row in b.terrain for t in row))

    def test_saved_historical_and_current_generators_load_without_world_generation(self):
        state = GameState.new_game(GameSettings(map_size=12, seed=8, ruin_density=0))
        old_world = copy.deepcopy(signature(state.board))
        for version in (2, 3, 4, GENERATOR_VERSION):
            state.settings = state.board.settings = replace(state.settings, generator_version=version)
            wire = dumps_game(state)
            with patch.object(BoardModel, "setup", side_effect=AssertionError("loader regenerated")):
                loaded = loads_game(wire).state
            self.assertEqual(loaded.settings.generator_version, version)
            self.assertEqual(signature(loaded.board), old_world)
            self.assertEqual(loaded.turn_number, state.turn_number)
            self.assertEqual(loaded.rng_ai.getstate(), state.rng_ai.getstate())
        self.assertGreaterEqual(GENERATOR_VERSION, 4)


if __name__ == "__main__":
    unittest.main()
