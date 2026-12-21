"""Проверки модели без создания окна: python -m unittest test_neiroset_model -v."""

import importlib.machinery
import importlib.util
import math
import random
import unittest
from unittest.mock import patch
from pathlib import Path

import neiroset as game


def load_original():
    path = Path(__file__).with_name("neiroset_original.py.bak")
    loader = importlib.machinery.SourceFileLoader("original_neiroset", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class GenerationTests(unittest.TestCase):
    def assert_world(self, board):
        n = board.size
        walkable = {(r, c) for r in range(n) for c in range(n)
                    if board.terrain[r][c] != game.MOUNTAIN}
        self.assertEqual(board.reachable(), walkable)
        self.assertIn((n - 1, n - 1), walkable)
        self.assertEqual(board.owner[0][0], game.PLAYER)
        self.assertEqual(board.owner[n - 1][n - 1], game.AI)
        self.assertEqual(board.power[0][0], 3)
        self.assertEqual(board.power[n - 1][n - 1], 3)
        for r in range(n):
            for c in range(n):
                self.assertEqual(board.terrain[r][c], board.terrain[n - 1 - r][n - 1 - c])
        for r in range(game.START_CLEAR_RADIUS + 1):
            for c in range(game.START_CLEAR_RADIUS + 1):
                self.assertEqual(board.terrain[r][c], game.PLAIN)
                self.assertEqual(board.terrain[n - 1 - r][n - 1 - c], game.PLAIN)

    def test_all_sizes_and_seeds(self):
        for n in game.MAP_SIZES:
            for seed in range(5):
                with self.subTest(size=n, seed=seed):
                    board = game.BoardModel(n, rng=random.Random(seed))
                    board.setup()
                    self.assert_world(board)
                    mountains = sum(row.count(game.MOUNTAIN) for row in board.terrain)
                    mines = sum(row.count(game.MINE) for row in board.terrain)
                    self.assertEqual(mines, 2 * round(n * n * game.MINE_DENSITY / 2))
                    self.assertEqual(mountains + board.repaired_mountains,
                                     2 * round(n * n * game.MOUNTAIN_DENSITY / 2))
                    self.assertEqual(board.count_cells(game.PLAYER), 1)
                    self.assertEqual(board.calc_income(game.AI), 1)

    def test_dense_generation_repairs_without_retries(self):
        class CountingRandom(random.Random):
            shuffles = 0

            def shuffle(self, sequence):
                self.shuffles += 1
                super().shuffle(sequence)

        for n in game.MAP_SIZES:
            for density, mines in ((.8, .1), (1.0, 0.0)):
                with self.subTest(size=n, density=density):
                    rng = CountingRandom(612)
                    board = game.BoardModel(n, mountain_density=density, mine_density=mines, rng=rng)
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
                    self.assertEqual(repair.call_count, 1, "Connectivity is repaired once, without regenerating the world")
                    self.assert_world(board)
                    self.assertGreater(board.repaired_mountains, 0)
                    self.assertEqual(rng.shuffles, 2, "GEN5 base and soft layers each shuffle once")
                    self.assertLessEqual(board.repaired_mountains, n * n)

    def test_restart_replaces_every_array_and_clears_state(self):
        board = game.BoardModel(64, rng=random.Random(44))
        board.setup()
        board.set_owner(0, 1, game.PLAYER)
        board.set_power(0, 1, 900)
        old_arrays = (board.owner, board.power, board.terrain)
        revision = board.world_revision
        board.setup()
        for old, new in zip(old_arrays, (board.owner, board.power, board.terrain)):
            self.assertIsNot(old, new)
        self.assertEqual(board.power[0][1], 0)
        self.assertEqual(board.count_cells(game.PLAYER), 1)
        self.assertEqual(board.calc_income(game.PLAYER), 1)
        self.assertFalse(board.dirty_cells)
        self.assertGreater(board.world_revision, revision)

    def test_density_validation_and_default_size(self):
        self.assertEqual(game.BoardModel().size, 100)
        for kwargs in ({"size": 2}, {"mountain_density": -.1},
                       {"mountain_density": .9, "mine_density": .2}):
            with self.assertRaises(ValueError):
                game.BoardModel(**kwargs)


class StatisticsAndRulesTests(unittest.TestCase):
    def assert_statistics(self, board):
        for who in (game.PLAYER, game.AI):
            expected = {(r, c) for r in range(board.size) for c in range(board.size)
                        if board.owner[r][c] == who}
            income = sum(3 if board.terrain[r][c] == game.MINE else 1 for r, c in expected)
            self.assertEqual(board.territories[who], expected)
            self.assertEqual(board.count_cells(who), len(expected))
            self.assertEqual(board.calc_income(who), income)

    def test_incremental_statistics_with_captures_losses_and_mines(self):
        for size in game.MAP_SIZES:
            with self.subTest(size=size):
                board = game.BoardModel(size, rng=random.Random(17))
                board.setup()
                cells = [(r, c) for r in range(size) for c in range(size)
                         if board.terrain[r][c] != game.MOUNTAIN]
                rng = random.Random(31)
                rng.shuffle(cells)
                for index, (r, c) in enumerate(cells[:1000]):
                    board.set_owner(r, c, game.PLAYER if index % 2 else game.AI)
                self.assert_statistics(board)
                for r, c in cells[:500]:
                    board.set_owner(r, c, game.NEUTRAL)
                for r, c in cells[500:1000]:
                    board.set_owner(r, c, game.AI)
                self.assert_statistics(board)
                revision = board.world_revision
                for r, c in cells[500:1000]:
                    board.set_owner(r, c, game.AI)
                    board.set_power(r, c, 5)
                self.assertEqual(board.world_revision, revision)
                self.assert_statistics(board)

    def test_statistics_read_does_not_scan_board(self):
        board = game.BoardModel(150, rng=random.Random(6))
        board.setup()

        class NoScan:
            def __iter__(self):
                raise AssertionError("Запрещён полный обход карты")

            def __getitem__(self, _index):
                raise AssertionError("Запрещено чтение карты")

        board.owner = board.terrain = NoScan()
        self.assertEqual(board.count_cells(game.PLAYER), 1)
        self.assertEqual(board.count_cells(game.AI), 1)
        self.assertEqual(board.calc_income(game.PLAYER), 1)
        self.assertEqual(board.calc_income(game.AI), 1)

    def test_neighbors_and_attacker_match_original(self):
        original = load_original()
        board = game.BoardModel(8)
        rng = random.Random(82)
        for r in range(8):
            for c in range(8):
                board.terrain[r][c] = rng.choice((game.PLAIN, game.PLAIN, game.MINE, game.MOUNTAIN))
                if board.terrain[r][c] != game.MOUNTAIN:
                    board.set_owner(r, c, rng.choice((game.PLAYER, game.AI, game.NEUTRAL)))
                    board.set_power(r, c, rng.randrange(1, 10))
        old = original.BoardModel()
        old.owner, old.power, old.terrain = board.owner, board.power, board.terrain
        for r in range(8):
            for c in range(8):
                self.assertEqual(board.neighbors(r, c), old.neighbors(r, c))
                for who in (game.PLAYER, game.AI):
                    self.assertEqual(board.has_adjacent_owner(r, c, who), old.has_adjacent_owner(r, c, who))
                    self.assertEqual(board.best_attacker(r, c, who), old.best_attacker(r, c, who))

    def test_ai_plan_is_legal_deterministic_and_does_not_repeat_capture(self):
        for board_seed in range(10):
            # This is an explicitly fully specified tactical regression.
            board = game.BoardModel(settings=game.GameSettings(map_size=8, fog_enabled=False))
            rng = random.Random(board_seed)
            for r in range(8):
                for c in range(8):
                    board.terrain[r][c] = rng.choice((game.PLAIN, game.PLAIN, game.MINE, game.MOUNTAIN))
                    if board.terrain[r][c] != game.MOUNTAIN:
                        board.set_owner(r, c, rng.choice((game.PLAYER, game.AI, game.NEUTRAL)))
                        board.set_power(r, c, rng.randrange(1, 10))
            for gold in (0, 1, 2, 3, 6, 18, 100):
                for seed in range(4):
                    with self.subTest(board=board_seed, gold=gold, seed=seed):
                        owners = [row[:] for row in board.owner]
                        powers = [row[:] for row in board.power]
                        actual = game.plan_ai_actions(board, gold, rng=random.Random(seed))
                        expected = game.plan_ai_actions(board, gold, rng=random.Random(seed))
                        self.assertEqual(actual, expected)
                        self.assertEqual(board.owner, owners)
                        self.assertEqual(board.power, powers)
                        captures = [item[1] for item in actual if item[0] == "capture"]
                        self.assertEqual(len(captures), len(set(captures)))
                        self.assertLessEqual(sum(3 if item[0] == "capture" else
                                                 2 if item[0] == "reinforce" else 0
                                                 for item in actual), gold)
                        execution = game.BoardModel(board.size, settings=board.settings)
                        execution.owner = [row[:] for row in board.owner]
                        execution.power = [row[:] for row in board.power]
                        execution.terrain = [row[:] for row in board.terrain]
                        execution.rebuild_statistics()
                        state = game.GameState(execution, factions=[
                            game.Faction(game.PLAYER, "Human", gold=6),
                            game.Faction(game.AI, "Bot", "bot", gold=gold)], current_index=1)
                        for item in actual:
                            if item[0] == "attack":
                                action = game.Action("attack", game.AI, source=item[1], target=item[2])
                            else:
                                action = game.Action("recruit" if item[0] == "reinforce" else item[0],
                                                     game.AI, target=item[1])
                            # The new plan can capture first, then recruit there
                            # or attack from that newly acquired position.
                            result = game.Rules().apply(state, action)
                            self.assertTrue(result.ok, (item, result.reason))

    def test_ai_planner_yields_without_mutating_the_world(self):
        board = game.BoardModel(100)
        for r in range(100):
            for c in range(100):
                board.set_owner(r, c, game.PLAYER if c < 50 else game.AI)
                board.set_power(r, c, 2)
        owners, powers = [row[:] for row in board.owner], [row[:] for row in board.power]
        planner, yields = game.iter_ai_plan(board, 30), 0
        while True:
            try:
                next(planner)
                yields += 1
            except StopIteration as result:
                self.assertTrue(result.value)
                break
        self.assertGreaterEqual(yields, 38)
        self.assertEqual(board.owner, owners)
        self.assertEqual(board.power, powers)


class CameraTests(unittest.TestCase):
    def test_coordinate_roundtrip_after_pan_and_zoom_all_sizes(self):
        for size in game.MAP_SIZES:
            camera = game.Camera(size, width=1123, height=741)
            for zoom in (game.MIN_ZOOM, .18, .51, 1, game.MAX_ZOOM):
                camera.zoom = zoom
                for wx, wy in ((0, 0), (size / 2, size / 2), (size, size)):
                    camera.center_on(wx, wy)
                    for r, c in ((0, 0), (size // 2, size // 2), (size - 1, size - 1)):
                        x, y = camera.cell_to_screen(r, c, center=True)
                        self.assertEqual(camera.screen_to_cell(x, y), (r, c))
                        x1, y1 = camera.cell_to_screen(r, c)
                        self.assertAlmostEqual(x - x1, camera.cell_size / 2)
                        self.assertAlmostEqual(y - y1, camera.cell_size / 2)

    def test_cursor_anchor_stays_fixed_interior(self):
        for size in game.MAP_SIZES:
            camera = game.Camera(size, width=900, height=600)
            camera.center_on(size / 2, size / 2)
            for x, y in ((17, 22), (450, 300), (880, 577)):
                for factor in (1.15, 1 / 1.15, 1.2, 1 / 1.2):
                    before = camera.screen_to_world(x, y)
                    camera.zoom_at(x, y, factor)
                    after = camera.screen_to_world(x, y)
                    self.assertAlmostEqual(before[0], after[0], places=10)
                    self.assertAlmostEqual(before[1], after[1], places=10)

    def test_all_edges_and_zoom_limits(self):
        for size in game.MAP_SIZES:
            camera = game.Camera(size, width=900, height=600)
            for dx, dy in ((-1e8, -1e8), (1e8, -1e8), (-1e8, 1e8), (1e8, 1e8)):
                camera.pan(dx, dy)
                self.assertEqual(camera.x, 0 if dx < 0 else size - 900 / camera.cell_size)
                self.assertEqual(camera.y, 0 if dy < 0 else size - 600 / camera.cell_size)
                r0, r1, c0, c1 = camera.visible_bounds()
                self.assertTrue(0 <= r0 < r1 <= size)
                self.assertTrue(0 <= c0 < c1 <= size)
            camera.zoom_at(450, 300, 1e-10)
            self.assertEqual(camera.zoom, game.MIN_ZOOM)
            self.assertAlmostEqual(camera.x, (size - 900 / camera.cell_size) / 2)
            self.assertAlmostEqual(camera.y, (size - 600 / camera.cell_size) / 2)
            self.assertEqual(camera.visible_bounds(), (0, size, 0, size))
            self.assertIsNone(camera.screen_to_cell(0, 0))
            camera.zoom_at(450, 300, 1e10)
            self.assertEqual(camera.zoom, game.MAX_ZOOM)

    def test_outside_map_never_resolves_to_a_cell(self):
        camera = game.Camera(100, 800, 600)
        for r, c in ((-1, 0), (0, -1), (100, 0), (0, 100)):
            self.assertIsNone(camera.screen_to_cell(*camera.cell_to_screen(r, c, center=True)))

    def test_resize_clamps_camera_without_changing_world(self):
        camera = game.Camera(150, 800, 600)
        camera.center_on(150, 150)
        camera.width, camera.height = 1400, 1000
        camera.clamp()
        self.assertAlmostEqual(camera.x, 150 - 1400 / camera.cell_size)
        self.assertAlmostEqual(camera.y, 150 - 1000 / camera.cell_size)
        self.assertEqual(camera.size, 150)


if __name__ == "__main__":
    unittest.main()
