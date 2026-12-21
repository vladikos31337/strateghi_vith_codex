"""Independent terrain BFS checks for real full-world NEW placement presets."""

from collections import deque
import json
import unittest
from unittest.mock import patch

from strategy.configuration import NewGameConfig, prepare_new_game
from strategy.model import BoardModel, Faction, GameState, measure_start_distances, placement_distance_band
from strategy.persistence import dumps_game, loads_game
from strategy.settings import GENERATOR_VERSION, GameSettings, MINE, MOUNTAIN, NEUTRAL, WATER


IDS = (0, "red", -7, "0", 19, "blue", -55, "last")
PRESETS = ("close", "normal", "far")


def distances(terrain, sources, stop_cells=None, max_distance=None):
    """Orthogonal BFS independent of Board.neighbors/reachable/placement code."""
    size = len(terrain)
    found = {cell: 0 for cell in sources}
    queue = deque(sources)
    while queue:
        row, col = queue.popleft()
        if stop_cells is not None and (row, col) in stop_cells:
            return found[(row, col)]
        if max_distance is not None and found[(row, col)] >= max_distance:
            continue
        for nr, nc in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1)):
            if (0 <= nr < size and 0 <= nc < size and terrain[nr][nc] not in {MOUNTAIN, WATER}
                    and (nr, nc) not in found):
                found[(nr, nc)] = found[(row, col)] + 1
                queue.append((nr, nc))
    return None if stop_cells is not None else found


def actual_distances(board):
    regions = {who: set(cells) for who, cells in board.start_cells.items()}
    return {who: distances(board.terrain, cells, set().union(
        *(foreign for other, foreign in regions.items() if other != who)))
        for who, cells in regions.items()}


def world(board):
    return (board.terrain, board.owner, board.power, board.starts, board.start_cells,
            board.resource_guarantees, board.generated_ruins, board.rng.getstate())


class YellowPlacementTests(unittest.TestCase):
    def assert_world(self, board):
        size = board.size
        self.assertEqual((len(board.terrain), {len(row) for row in board.terrain}), (size, {size}))
        self.assertEqual((len(board.owner), {len(row) for row in board.owner}), (size, {size}))
        reached = distances(board.terrain, [next(iter(board.starts.values()))])
        passable = {(r, c) for r in range(size) for c in range(size) if board.terrain[r][c] not in {MOUNTAIN, WATER}}
        self.assertEqual(set(reached), passable)
        mines = {(r, c) for r in range(size) for c in range(size) if board.terrain[r][c] == MINE}
        self.assertLessEqual(abs(len(mines) - size * size * board.settings.mine_density), 2)
        mountains = sum(value == MOUNTAIN for row in board.terrain for value in row)
        self.assertLessEqual(abs(mountains + board.repaired_mountains
                                 - size * size * board.settings.mountain_density), 2)
        self.assertGreater(mountains, size * size * board.settings.mountain_density * .6)
        self.assertLessEqual(set(board.generated_ruins), passable)
        self.assertLessEqual(abs(len(board.generated_ruins) - size * size * board.settings.ruin_density), 2)
        self.assertTrue(all(board.terrain[r][c] == board.terrain[size - 1 - r][size - 1 - c]
                            for r in range(size) for c in range(size)))
        self.assertTrue(board.balanced_resources)
        occupied = set()
        for who, cells in board.start_cells.items():
            expected_count = board.settings.district_size if board.settings.start_mode == "district" else 1
            self.assertEqual(len(cells), expected_count)
            self.assertFalse(occupied.intersection(cells))
            occupied.update(cells)
            self.assertEqual(set(cells), board.territories[who])
            self.assertTrue(all(board.owner[r][c] == who for r, c in cells))
            self.assertEqual(sum(board.power[r][c] for r, c in cells),
                             board.settings.initial_power + expected_count - 1)
            sr, sc = board.starts[who]
            radius = board.settings.start_clear_radius
            self.assertTrue(all(board.terrain[r][c] not in {MINE, MOUNTAIN}
                                for r in range(max(0, sr - radius), min(size, sr + radius + 1))
                                for c in range(max(0, sc - radius), min(size, sc + radius + 1))))
            local = distances(board.terrain, [(sr, sc)], max_distance=board.settings.resource_radius)
            nearby = mines.intersection(local)
            self.assertEqual(len(nearby), 2)
            self.assertEqual(nearby, set(board.resource_guarantees[who]))
            self.assertTrue(all(local[cell] > radius for cell in nearby))
        self.assertEqual(sum(value is not NEUTRAL for row in board.owner for value in row), len(occupied))

    def test_all_sizes_two_to_eight_sides_real_path_bands_monotonic_and_resources(self):
        measured = {}
        self.measured = measured
        for size in (64, 100, 150):
            for count in range(2, 9):
                for preset in PRESETS:
                    with self.subTest(size=size, count=count, preset=preset):
                        settings = GameSettings(map_size=size, seed=17, placement_mode=preset, start_mode="district")
                        board = BoardModel(settings=settings, faction_ids=IDS[:count])
                        board.setup()
                        self.assert_world(board)
                        actual = actual_distances(board)
                        self.assertEqual(measure_start_distances(board), actual)
                        band = placement_distance_band(size, count, preset, "district")
                        self.assertEqual(band["metric"], "nearest_foreign_start_area_orthogonal_path")
                        self.assertTrue(all(band["min"] <= value <= band["max"] for value in actual.values()))
                        if preset == "close":
                            # A public, useful close-distance target independent of ring formulas.
                            self.assertTrue(all(9 <= value <= 20 for value in actual.values()))
                        measured[(size, count, preset)] = actual
                for who in IDS[:count]:
                    self.assertLess(measured[(size, count, "close")][who], measured[(size, count, "normal")][who])
                    self.assertLess(measured[(size, count, "normal")][who], measured[(size, count, "far")][who])
        for count in range(2, 9):
            for who in IDS[:count]:
                self.assertLessEqual(abs(measured[(64, count, "close")][who]
                                         - measured[(150, count, "close")][who]), 2)
                self.assertLess(measured[(64, count, "far")][who], measured[(150, count, "far")][who])

    def test_multiple_seeds_single_and_district_are_deterministic_without_retries(self):
        for seed in (101, 202, "203"):
            for start_mode in ("single", "district"):
                with self.subTest(seed=seed, start_mode=start_mode):
                    settings = GameSettings(map_size=64, seed=seed, placement_mode="close", start_mode=start_mode)
                    first = BoardModel(settings=settings, faction_ids=IDS)
                    second = BoardModel(settings=settings, faction_ids=IDS)
                    with patch.object(first, "_setup_in_place", wraps=first._setup_in_place) as generation:
                        first.setup()
                    self.assertEqual(generation.call_count, 1)
                    second.setup()
                    self.assertEqual(world(first), world(second))
                    self.assert_world(first)
                    actual = actual_distances(first)
                    band = placement_distance_band(64, 8, "close", start_mode)
                    self.assertTrue(all(band["min"] <= value <= band["max"] for value in actual.values()))

    def test_numeric_and_text_seed_differ_and_ai_rng_does_not_change_world(self):
        integer = prepare_new_game(NewGameConfig(map_size=64, seed=123))
        text = prepare_new_game(NewGameConfig(map_size=64, seed="123"))
        self.assertNotEqual(integer.board.terrain, text.board.terrain)
        self.assertEqual((integer.settings.seed, text.settings.seed), (123, "123"))
        expected = world(integer.board)
        for _ in range(20):
            integer.rng_ai.random()
        self.assertEqual(world(integer.board), expected)
        again = prepare_new_game(NewGameConfig(map_size=64, seed=123))
        self.assertEqual(world(integer.board), world(again.board))

    def test_start_footprints_do_not_move_with_current_ownership(self):
        board = BoardModel(settings=GameSettings(map_size=64, seed=17, start_mode="district", placement_mode="close"))
        board.setup()
        expected = actual_distances(board)
        first, second = board.faction_ids
        for who, cells in board.start_cells.items():
            for row, col in cells:
                board.set_owner(row, col, second if who == first else first)
        self.assertEqual(measure_start_distances(board), expected)
        self.assertEqual(actual_distances(board), expected)

    def test_legacy_two_three_and_current_load_never_regenerate_or_replace_typed_seed(self):
        for version in (2, 3, GENERATOR_VERSION):
            with self.subTest(version=version):
                state = GameState.new_game(GameSettings(map_size=64, seed="123", placement_mode="legacy"),
                                           factions=[Faction(0, "Zero"), Faction("red", "Red", "bot")])
                encoded = json.loads(dumps_game(state))
                encoded["settings"]["generator_version"] = version
                if version < 4:
                    encoded["settings"].pop("placement_mode", None)
                before = (state.board.terrain, state.board.owner, state.board.power, state.board.starts,
                          state.rng_ai.getstate(), state.factions[0].gold)
                with patch.object(BoardModel, "setup", side_effect=AssertionError("load regenerated world")), \
                     patch("strategy.intel.begin_turn", side_effect=AssertionError("load advanced turn")):
                    loaded = loads_game(json.dumps(encoded)).state
                self.assertEqual((loaded.board.terrain, loaded.board.owner, loaded.board.power, loaded.board.starts,
                                  loaded.rng_ai.getstate(), loaded.factions[0].gold), before)
                self.assertEqual(loaded.settings.generator_version, version)
                self.assertEqual(loaded.settings.seed, "123")
                self.assertEqual(loaded.settings.placement_mode, "legacy")
                fresh = NewGameConfig(map_size=64, seed=loaded.settings.seed).settings()
                self.assertEqual(fresh.generator_version, GENERATOR_VERSION)
                self.assertEqual(fresh.placement_mode, "close")


if __name__ == "__main__":
    unittest.main()
