"""Независимые инварианты мира и навигации.

Tk-проверки работают только при явном NEIROSET_GUI_TESTS=1 и не берут фокус.
"""

import math
import os
import random
import unittest
from collections import deque
from unittest.mock import patch

from strategy.camera import Camera
from strategy.model import BoardModel, Faction, GameState
from strategy.rendering import MapRenderer, WorldRaster, faction_color
from strategy.settings import (
    BACKGROUND, CELL_SIZE, FACTION_COLORS, GameSettings, MAP_SIZES,
    MAX_DETAIL_CELLS, MAX_ZOOM, MINE, MIN_ZOOM, MOUNTAIN, MOUNTAIN_COLOR,
    NEUTRAL, PLAIN,
)


IDS = (0, "north", -5, "east", 23, "south", 101, "west")


def independent_distances(board, start):
    """Оракул без BoardModel.neighbors/reachable."""
    distances, queue = {start: 0}, deque([start])
    while queue:
        r, c = queue.popleft()
        for nr, nc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
            if (0 <= nr < board.size and 0 <= nc < board.size
                    and board.terrain[nr][nc] != MOUNTAIN and (nr, nc) not in distances):
                distances[(nr, nc)] = distances[(r, c)] + 1
                queue.append((nr, nc))
    return distances


def world_signature(board):
    return (board.size, tuple(board.starts.items()), tuple(map(tuple, board.terrain)),
            tuple(map(tuple, board.owner)), tuple(map(tuple, board.power)))


class ProductionWorldTests(unittest.TestCase):
    def test_sizes_and_two_to_eight_factions_clear_starts_density_and_connectivity(self):
        for size in MAP_SIZES:
            for count in range(2, 9):
                with self.subTest(size=size, factions=count):
                    settings = GameSettings(map_size=size, seed=f"navigation-{size}-{count}")
                    board = BoardModel(settings=settings, faction_ids=IDS[:count])
                    board.setup()
                    self.assertEqual(len(board.starts), count)
                    self.assertEqual(len(set(board.starts.values())), count)
                    reached = independent_distances(board, next(iter(board.starts.values())))
                    passable = sum(terrain != MOUNTAIN for row in board.terrain for terrain in row)
                    self.assertEqual(len(reached), passable)
                    self.assertTrue(all(cell in reached for cell in board.starts.values()))
                    for who, (r, c) in board.starts.items():
                        self.assertEqual(board.owner[r][c], who)
                        self.assertEqual(board.power[r][c], settings.initial_power)
                        self.assertEqual(board.count_cells(who), 1)
                        self.assertEqual(board.calc_income(who), settings.plain_income)
                        radius = settings.start_clear_radius
                        for nr in range(max(0, r - radius), min(size, r + radius + 1)):
                            for nc in range(max(0, c - radius), min(size, c + radius + 1)):
                                self.assertEqual(board.terrain[nr][nc], PLAIN)
                    for r in range(size):
                        for c in range(size):
                            self.assertEqual(board.terrain[r][c], board.terrain[size - 1 - r][size - 1 - c])
                    mines = sum(row.count(MINE) for row in board.terrain)
                    mountains = sum(row.count(MOUNTAIN) for row in board.terrain)
                    self.assertLessEqual(abs(mines - size * size * settings.mine_density), 2)
                    # При обычной плотности ремонт может снять немного гор.
                    self.assertGreater(mountains, size * size * settings.mountain_density * .8)
                    self.assertLessEqual(mountains, round(size * size * settings.mountain_density) + 2)

    def test_comparable_start_resources_are_reachable_at_bounded_equal_distance(self):
        for size in MAP_SIZES:
            for count in range(2, 9):
                with self.subTest(size=size, factions=count):
                    settings = GameSettings(map_size=size, seed=f"resources-{size}-{count}")
                    board = BoardModel(settings=settings, faction_ids=IDS[:count])
                    board.setup()
                    self.assertTrue(board.balanced_resources)
                    nearest = []
                    for who, cell in board.starts.items():
                        distances = independent_distances(board, cell)
                        local_mines = sorted(distance for (r, c), distance in distances.items()
                                             if distance <= settings.resource_radius
                                             and board.terrain[r][c] == MINE)
                        self.assertEqual(len(local_mines), settings.start_mine_count)
                        self.assertTrue(all(distance <= settings.resource_radius for distance in local_mines))
                        self.assertTrue(all(distance > settings.start_clear_radius for distance in local_mines))
                        nearest.append(local_mines[0])
                    self.assertLessEqual(max(nearest) - min(nearest), 1)

    def test_same_seed_and_settings_are_repeatable_despite_global_random_calls(self):
        for count in (2, 5, 8):
            settings = GameSettings(map_size=64, seed=f"repeat-{count}")
            first = BoardModel(settings=settings, faction_ids=IDS[:count])
            first.setup()
            for _ in range(500):
                random.random()
            second = BoardModel(settings=settings, faction_ids=IDS[:count])
            second.setup()
            self.assertEqual(world_signature(first), world_signature(second))

    def test_ai_and_world_random_streams_do_not_influence_one_another(self):
        settings = GameSettings(map_size=64, seed="independent-streams")
        factions = lambda: [Faction(who, str(who)) for who in IDS[:4]]
        first = GameState.new_game(settings, factions=factions())
        second = GameState.new_game(settings, factions=factions())
        self.assertIsNot(first.board.rng, first.rng_ai)
        self.assertEqual(world_signature(first.board), world_signature(second.board))
        untouched_ai = second.rng_ai.getstate()
        for _ in range(1000):
            first.rng_ai.random()
        first.board.setup()
        second.board.setup()
        self.assertEqual(world_signature(first.board), world_signature(second.board))
        self.assertEqual(second.rng_ai.getstate(), untouched_ai)
        self.assertNotEqual(first.rng_ai.getstate(), second.rng_ai.getstate())

    def test_blank_seed_resolves_to_reusable_configuration_seed(self):
        state = GameState.new_game(GameSettings(map_size=64))
        self.assertIsNotNone(state.settings.seed)
        replay = GameState.new_game(state.settings)
        self.assertEqual(world_signature(state.board), world_signature(replay.board))

    def test_small_test_map_remains_usable_and_zero_density_has_no_objects(self):
        for size, count, clear_radius in ((8, 2, 2), (12, 4, 1), (16, 8, 1)):
            settings = GameSettings(map_size=size, start_clear_radius=clear_radius,
                                    mountain_density=0, mine_density=0, seed="small")
            board = BoardModel(settings=settings, faction_ids=IDS[:count])
            board.setup()
            self.assertTrue(all(terrain == PLAIN for row in board.terrain for terrain in row))
            self.assertEqual(len(independent_distances(board, board.starts[IDS[0]])), size * size)


class NavigationMathTests(unittest.TestCase):
    def test_camera_corners_resize_and_scale_do_not_change_world(self):
        for size in MAP_SIZES:
            camera = Camera(size, 900, 600)
            for width, height in ((320, 240), (1280, 720), (2560, 1440)):
                for zoom in (MIN_ZOOM, .23, 1, MAX_ZOOM):
                    camera.width, camera.height, camera.zoom = width, height, zoom
                    for x, y in ((-1e9, -1e9), (1e9, 1e9), (-1e9, 1e9), (1e9, -1e9)):
                        camera.x, camera.y = x, y
                        camera.clamp()
                        for actual, extent, direction in ((camera.x, width, x), (camera.y, height, y)):
                            visible = extent / camera.cell_size
                            expected = ((size - visible) / 2 if visible >= size else
                                        0 if direction < 0 else size - visible)
                            self.assertAlmostEqual(actual, expected)
                        for r, c in ((0, 0), (size - 1, size - 1), (0, size - 1),
                                     (size - 1, 0), (size // 2, size // 2)):
                            px, py = camera.cell_to_screen(r, c, center=True)
                            self.assertEqual(camera.screen_to_cell(px, py), (r, c))
                        r0, r1, c0, c1 = camera.visible_bounds()
                        self.assertTrue(0 <= r0 < r1 <= size)
                        self.assertTrue(0 <= c0 < c1 <= size)
                        self.assertEqual(camera.size, size)

    def test_wheel_anchor_is_fixed_when_not_constrained_by_edges(self):
        for size in MAP_SIZES:
            for px, py in ((0, 0), (120, 90), (239, 179)):
                camera = Camera(size, 240, 180)
                camera.center_on(size / 2, size / 2)
                for factor in (1.15, 1.15, 1 / 1.15, 1 / 1.15):
                    before = camera.screen_to_world(px, py)
                    camera.zoom_at(px, py, factor)
                    after = camera.screen_to_world(px, py)
                    self.assertAlmostEqual(before[0], after[0], places=10)
                    self.assertAlmostEqual(before[1], after[1], places=10)
                camera.zoom_at(px, py, 1e9)
                self.assertEqual(camera.zoom, MAX_ZOOM)
                camera.zoom_at(px, py, 1e-9)
                self.assertEqual(camera.zoom, MIN_ZOOM)

    def test_arbitrary_camera_positions_pick_exact_raster_pixel(self):
        for size in MAP_SIZES:
            raster = WorldRaster()
            # Уникальный цвет клетки независимо от самой реализации палитры.
            raster.rows = [[bytes((r, c, (r + c) % 256)) for c in range(size)]
                           for r in range(size)]
            camera = Camera(size, 151, 103)
            for x, y, tile in ((0, 0, 2.72), (.17, .63, 3.1), (10.13, 7.21, 17.037),
                               (-8.31, -5.72, 2.72), (size - 5.3, size - 9.1, 5.7)):
                camera.x, camera.y, camera.zoom = x, y, tile / CELL_SIZE
                data = raster.ppm(camera.width, camera.height, x, y, camera.cell_size)
                header, dimensions, depth, pixels = data.split(b"\n", 3)
                self.assertEqual(header, b"P6")
                self.assertEqual(len(pixels), camera.width * camera.height * 3)
                bg = bytes.fromhex(BACKGROUND[1:])
                for py in range(camera.height):
                    for px in range(camera.width):
                        cell = camera.screen_to_cell(px, py)
                        expected = bg if cell is None else raster.rows[cell[0]][cell[1]]
                        index = (py * camera.width + px) * 3
                        self.assertEqual(pixels[index:index + 3], expected)

    def test_terrain_and_all_eight_faction_palettes_do_not_collide(self):
        board = BoardModel(64, faction_ids=IDS)
        colors = [faction_color(board, who) for who in IDS]
        self.assertEqual(len(set(colors)), 8)
        self.assertEqual(tuple(colors), FACTION_COLORS)
        self.assertNotIn(MOUNTAIN_COLOR, colors)
        self.assertNotIn(faction_color(board, NEUTRAL), colors)
        self.assertEqual(faction_color(board, 0), FACTION_COLORS[0])


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1",
                     "Hidden Tk renderer checks require NEIROSET_GUI_TESTS=1")
class NavigationTkTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        if self.root.winfo_exists():
            self.root.destroy()

    def test_fresh_overview_has_one_image_and_persistent_highlights(self):
        import tkinter as tk
        for size in MAP_SIZES:
            canvas = tk.Canvas(self.root)
            renderer = MapRenderer(canvas)
            board, camera = BoardModel(size, faction_ids=IDS), Camera(size, 900, 600)
            for index, who in enumerate(IDS):
                board.set_owner(index, 0, who)
            camera.zoom = MIN_ZOOM
            camera.clamp()
            renderer.render_map(board, camera, view_changed=True)
            self.assertEqual(renderer.mode, "overview")
            self.assertEqual(len(canvas.find_all()), 7)
            self.assertFalse(renderer.tiles)
            self.assertFalse(renderer.pool)
            ids, images, builds = canvas.find_all(), renderer.overview_updates, renderer.raster.build_count
            for index in range(100):
                renderer.render_overlays(board, camera, (0, 0), (index % 8, 1), actor=0)
            self.assertEqual(canvas.find_all(), ids)
            self.assertEqual(renderer.overview_updates, images)
            self.assertEqual(renderer.raster.build_count, builds)
            canvas.destroy()

    def test_detail_visible_pool_and_targeted_update_are_bounded(self):
        import tkinter as tk
        board, camera = BoardModel(150, faction_ids=IDS), Camera(150, 1000, 700)
        canvas, renderer = tk.Canvas(self.root), None
        renderer = MapRenderer(canvas)
        for index in range(20):
            camera.zoom = (24.01, 30, 45, 68, 136)[index % 5] / CELL_SIZE
            camera.center_on((index * 37) % 150, (index * 53) % 150)
            renderer.render_map(board, camera, view_changed=True)
            r0, r1, c0, c1 = camera.visible_bounds()
            expected = {(r, c) for r in range(r0, r1) for c in range(c0, c1)}
            self.assertEqual(set(renderer.tiles), expected)
            self.assertLessEqual(len(renderer.tiles) + len(renderer.pool), MAX_DETAIL_CELLS)
            self.assertLessEqual(len(canvas.find_all()), MAX_DETAIL_CELLS * 3 + 7)
        updates, ids = renderer.tile_updates, canvas.find_all()
        cell = next(iter(renderer.tiles))
        board.set_power(*cell, 999)
        renderer.render_map(board, camera)
        self.assertEqual(renderer.tile_updates, updates + 1)
        self.assertEqual(canvas.find_all(), ids)

    def test_shared_raster_background_does_not_consume_main_image_revision(self):
        import tkinter as tk
        board, camera = BoardModel(64, faction_ids=IDS), Camera(64, 900, 600)
        board.set_owner(0, 0, 0)
        camera.zoom = MIN_ZOOM
        camera.clamp()
        renderer = MapRenderer(tk.Canvas(self.root))
        renderer.render_map(board, camera, view_changed=True)
        before = renderer.overview_updates
        board.set_owner(0, 0, "north")
        renderer.raster.sync(board)  # Предполагаем, что миникарта обновилась первой.
        renderer.render_map(board, camera)
        self.assertEqual(renderer.overview_updates, before + 1)
        self.assertEqual(renderer.overview_revision, renderer.raster.revision)
        x, y = camera.cell_to_screen(0, 0, center=True)
        self.assertEqual(renderer.overview_photo.get(round(x), round(y)),
                         tuple(bytes.fromhex(faction_color(board, "north")[1:])))

    def test_minimap_hover_camera_and_floats_only_update_their_layers(self):
        from strategy.ui import StrategyGame
        game = StrategyGame(self.root, prompt_new_game=False, maximize=False)
        self.root.update_idletasks()
        bg, builds = game.minimap_background_updates, game.renderer.raster.build_count
        updates, ids = game.renderer.tile_updates, game.canvas.find_all()
        with patch.object(game.board, "rebuild_statistics", side_effect=AssertionError("full recount")), \
             patch.object(game.board, "count_cells", side_effect=AssertionError("hover reads statistics")):
            for index in range(20):
                game._set_hover((index % 8, (index * 3) % 8))
                self.root.update_idletasks()
        self.assertEqual(game.renderer.tile_updates, updates)
        self.assertEqual(game.canvas.find_all(), ids)
        game.camera.pan(731, 419)
        game.request_render("view")
        self.root.update_idletasks()
        self.assertEqual(game.minimap_background_updates, bg)
        self.assertEqual(game.renderer.raster.build_count, builds)
        # Off-camera effects are intentionally collapsed (feature35). Anchor
        # this rendering check to a currently visible screen position.
        event_cell = game.screen_to_cell(game.camera.width / 2, game.camera.height / 2)
        game.add_float_text(*event_cell, "event")
        self.root.update_idletasks()
        item = game.float_texts[-1]
        updates = game.renderer.tile_updates
        game._cancel_after("_float_after")
        game._animate_floats()
        self.root.update_idletasks()
        self.assertEqual(game.renderer.tile_updates, updates)
        x, y = game.cell_to_screen(*event_cell, center=True)
        actual = game.canvas.coords(item["id"])
        self.assertAlmostEqual(actual[0], x)
        self.assertAlmostEqual(actual[1], y - item["rise"] * game.camera.cell_size)
        self.assertEqual(game.minimap_background_updates, bg)
        game.board.set_power(0, 0, 55)
        game.draw()
        self.root.update_idletasks()
        self.assertEqual(game.minimap_background_updates, bg)
        game.board.set_owner(0, 1, game.actor)
        game.draw()
        self.root.update_idletasks()
        self.assertEqual(game.minimap_background_updates, bg + 1)
        # Прекращаем after без root.destroy: tearDown владеет этим скрытым окном.
        for name in ("_render_after", "_float_after", "_ai_after", "_pan_after"):
            game._cancel_after(name)


if __name__ == "__main__":
    unittest.main()
