"""Проверка растра без окна; настоящие Tk-тесты включаются отдельно:

PowerShell: $env:NEIROSET_GUI_TESTS='1'; python -m unittest test_neiroset_render -v
"""

import os
import random
import tkinter as tk
import unittest

from neiroset import (
    AI, BACKGROUND, CELL_SIZE, COLORS, DETAIL_CELL_SIZE, MAP_SIZES,
    MAX_DETAIL_CELLS, MIN_ZOOM, MINE, MOUNTAIN, MOUNTAIN_COLOR,
    PLAYER, BoardModel, Camera, MapRenderer, WorldRaster,
)


def decode_ppm(data):
    magic, dimensions, depth, pixels = data.split(b"\n", 3)
    assert magic == b"P6" and depth == b"255"
    width, height = map(int, dimensions.split())
    assert len(pixels) == width * height * 3
    return width, height, pixels


class RasterTests(unittest.TestCase):
    def test_pixel_colors_match_screen_to_cell_at_fractional_boundaries(self):
        """Каждый пиксель, включая границы и пустые поля, проверяем по камере."""
        for size in MAP_SIZES:
            raster = WorldRaster()
            raster.rows = [[bytes((r, c, (r + c) % 256)) for c in range(size)]
                           for r in range(size)]
            camera = Camera(size, 173, 117)
            cases = (
                (0, 0, MIN_ZOOM),
                (0.17, 0.63, 3.1 / CELL_SIZE),
                (10.13, 7.21, 17.037 / CELL_SIZE),
                (size - 3.01, size - 2.37, 5.3 / CELL_SIZE),
                (-2.13, -3.72, 2.72 / CELL_SIZE),
                (-200.5, -200.7, MIN_ZOOM),
                (size + 5.1, size + 8.3, MIN_ZOOM),
            )
            for x, y, zoom in cases:
                camera.x, camera.y, camera.zoom = x, y, zoom
                with self.subTest(size=size, x=x, y=y, zoom=zoom):
                    width, height, pixels = decode_ppm(
                        raster.ppm(camera.width, camera.height, x, y, camera.cell_size))
                    bg = bytes.fromhex(BACKGROUND[1:])
                    for py in range(height):
                        for px in range(width):
                            cell = camera.screen_to_cell(px, py)
                            color = bg if cell is None else raster.rows[cell[0]][cell[1]]
                            offset = (py * width + px) * 3
                            self.assertEqual(pixels[offset:offset + 3], color,
                                             f"pixel={(px, py)}, cell={cell}")

    def test_minimap_has_correct_extent_and_corners_for_all_sizes(self):
        for size in MAP_SIZES:
            board = BoardModel(size)
            board.set_owner(0, 0, PLAYER)
            board.set_owner(size - 1, size - 1, AI)
            raster = WorldRaster()
            raster.sync(board)
            width, height, pixels = decode_ppm(raster.ppm(208, 208, 0, 0, 208 / size))
            self.assertEqual((width, height), (208, 208))
            self.assertEqual(pixels[:3], bytes.fromhex(COLORS[PLAYER][1:]))
            self.assertEqual(pixels[-3:], bytes.fromhex(COLORS[AI][1:]))
            self.assertNotIn(bytes.fromhex(BACKGROUND[1:]), [pixels[i:i + 3]
                             for i in range(0, len(pixels), 3)])

    def test_world_cache_changes_only_when_world_changes(self):
        board = BoardModel(64)
        raster = WorldRaster()
        self.assertTrue(raster.sync(board))
        rows = raster.rows
        board.set_power(0, 0, 12)
        self.assertFalse(raster.sync(board))
        self.assertIs(raster.rows, rows)
        for x in (0, .13, 14.7):
            raster.ppm(127, 89, x, 3.12, 4.7)
        self.assertEqual(raster.build_count, 1)
        board.set_owner(0, 0, PLAYER)
        self.assertTrue(raster.sync(board))
        self.assertEqual(raster.rows[0][0], bytes.fromhex(COLORS[PLAYER][1:]))
        board.terrain[0][0] = MINE
        board.terrain[0][1] = MOUNTAIN
        board.world_revision += 1
        self.assertTrue(raster.sync(board))
        self.assertNotEqual(raster.rows[0][0], bytes.fromhex(COLORS[PLAYER][1:]))
        self.assertEqual(raster.rows[0][1], bytes.fromhex(MOUNTAIN_COLOR[1:]))
        replacement = BoardModel(100)
        self.assertTrue(raster.sync(replacement))
        self.assertEqual(len(raster.rows), 100)
        self.assertIs(raster.board, replacement)


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1",
                     "Tk checks require explicit NEIROSET_GUI_TESTS=1")
class TkRenderTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.canvas = tk.Canvas(self.root, width=900, height=600, highlightthickness=0)
        self.renderer = MapRenderer(self.canvas)

    def tearDown(self):
        self.root.destroy()

    def test_hover_only_moves_persistent_overlays(self):
        for size in MAP_SIZES:
            with self.subTest(size=size):
                board, camera = BoardModel(size), Camera(size, 900, 600)
                board.set_owner(0, 0, PLAYER)
                board.set_owner(0, 1, PLAYER)
                board.set_power(0, 0, 4)
                self.renderer.render_map(board, camera, view_changed=True)
                ids = self.canvas.find_all()
                updates = self.renderer.tile_updates
                for index in range(500):
                    hover = (index % 8, index % 12)
                    self.renderer.render_overlays(board, camera, (0, 0), hover)
                self.assertEqual(self.canvas.find_all(), ids)
                self.assertEqual(self.renderer.tile_updates, updates)
                self.assertEqual(self.renderer.raster.build_count, 0)
                self.assertEqual(self.renderer.overview_updates, 0)

    def test_visible_tiles_reused_and_dirty_tile_updates_locally(self):
        for size in MAP_SIZES:
            with self.subTest(size=size):
                board, camera = BoardModel(size), Camera(size, 900, 600)
                self.renderer.render_map(board, camera, view_changed=True)
                self.assertEqual(self.renderer.mode, "detail")
                r0, r1, c0, c1 = camera.visible_bounds()
                self.assertEqual(set(self.renderer.tiles),
                                 {(r, c) for r in range(r0, r1) for c in range(c0, c1)})
                cell = (r0, c0)
                ids = self.canvas.find_all()
                updates = self.renderer.tile_updates
                board.set_power(*cell, 123)
                self.renderer.render_map(board, camera)
                self.assertEqual(self.renderer.tile_updates, updates + 1)
                self.assertEqual(self.canvas.find_all(), ids)
                for x, y in ((size, 0), (size, size), (0, size), (0, 0), (size / 2, size / 2)):
                    camera.center_on(x, y)
                    self.renderer.render_map(board, camera, view_changed=True)
                    r0, r1, c0, c1 = camera.visible_bounds()
                    expected = {(r, c) for r in range(r0, r1) for c in range(c0, c1)}
                    self.assertEqual(set(self.renderer.tiles), expected)
                    for (r, c), (rect, icon, number) in self.renderer.tiles.items():
                        x1, y1, x2, y2 = self.canvas.coords(rect)
                        sx, sy = camera.cell_to_screen(r, c, center=True)
                        self.assertAlmostEqual((x1 + x2) / 2, sx)
                        self.assertAlmostEqual((y1 + y2) / 2, sy)
                    self.assertLessEqual(len(self.renderer.tiles) + len(self.renderer.pool),
                                         MAX_DETAIL_CELLS)
                # Частые движения внутри одной области не создают объектов.
                ids = self.canvas.find_all()
                for _ in range(20):
                    camera.pan(.1, -.1)
                    self.renderer.render_map(board, camera, view_changed=True)
                self.assertEqual(self.canvas.find_all(), ids)

    def test_fresh_overview_uses_one_image_for_entire_world(self):
        for size in MAP_SIZES:
            with self.subTest(size=size):
                board, camera = BoardModel(size), Camera(size, 900, 600)
                board.set_owner(0, 0, PLAYER)
                board.set_owner(size - 1, size - 1, AI)
                camera.zoom = MIN_ZOOM
                camera.clamp()
                self.renderer.render_map(board, camera, view_changed=True)
                self.assertEqual(self.renderer.mode, "overview")
                self.assertEqual(self.renderer.tiles, {})
                self.assertEqual(self.renderer.pool, [])
                self.assertEqual(len(self.canvas.find_all()), 7)  # 1 image + 6 overlays
                self.assertEqual(self.canvas.type(self.renderer.overview_item), "image")
                self.assertEqual(self.renderer.overview_photo.width(), camera.width)
                self.assertEqual(self.renderer.overview_photo.height(), camera.height)
                first = camera.cell_to_screen(0, 0, center=True)
                self.assertEqual(self.renderer.overview_photo.get(round(first[0]), round(first[1])),
                                 tuple(bytes.fromhex(COLORS[PLAYER][1:])))
                builds, renders = self.renderer.raster.build_count, self.renderer.overview_updates
                board.set_power(0, 0, 9)
                self.renderer.render_map(board, camera)
                self.assertEqual(self.renderer.raster.build_count, builds)
                self.assertEqual(self.renderer.overview_updates, renders)
                for _ in range(20):
                    self.renderer.render_overlays(board, camera, (0, 0), (1, 1))
                self.assertEqual(self.renderer.overview_updates, renders)
                # Миникарта может первой синхронизировать общий цветовой кэш.
                board.set_owner(0, 0, AI)
                self.renderer.raster.sync(board)
                self.renderer.render_map(board, camera)
                self.assertEqual(self.renderer.overview_updates, renders + 1)
                self.assertEqual(self.renderer.overview_photo.get(round(first[0]), round(first[1])),
                                 tuple(bytes.fromhex(COLORS[AI][1:])))

    def test_pan_and_zoom_do_not_rebuild_world_and_pool_is_bounded(self):
        board, camera = BoardModel(150), Camera(150, 1000, 700)
        self.renderer.render_map(board, camera, view_changed=True)
        self.renderer.raster.sync(board)  # Миникарта тоже использует этот кэш.
        builds = self.renderer.raster.build_count
        rng = random.Random(42)
        max_tiles = 0
        for index in range(36):
            camera.zoom = (24.01, 30, 45, 68, 136, 8, 2.72)[index % 7] / CELL_SIZE
            camera.center_on(rng.randrange(150), rng.randrange(150))
            self.renderer.render_map(board, camera, view_changed=True)
            self.assertEqual(self.renderer.raster.build_count, builds)
            max_tiles = max(max_tiles, len(self.renderer.tiles) + len(self.renderer.pool))
            self.assertLessEqual(max_tiles, MAX_DETAIL_CELLS)
            self.assertLessEqual(len(self.canvas.find_all()), MAX_DETAIL_CELLS * 3 + 7)
        print(f"\nRenderer: pooled visible tiles <= {max_tiles}; Canvas items <= {len(self.canvas.find_all())}")

    def test_replacement_board_refreshes_existing_visible_items(self):
        camera = Camera(100, 900, 600)
        board = BoardModel(100)
        board.set_owner(0, 0, PLAYER)
        self.renderer.render_map(board, camera, view_changed=True)
        rect = self.renderer.tiles[(0, 0)][0]
        self.assertEqual(self.canvas.itemcget(rect, "fill"), COLORS[PLAYER])
        board = BoardModel(100)
        board.set_owner(0, 0, AI)
        self.renderer.render_map(board, camera)
        self.assertEqual(self.canvas.itemcget(rect, "fill"), COLORS[AI])

    def test_overview_clips_fractional_view_to_correct_tk_pixels(self):
        board, camera = BoardModel(64), Camera(64, 173, 117)
        for r in range(64):
            for c in range(64):
                board.set_owner(r, c, PLAYER if (r + c) % 2 else AI)
        camera.zoom, camera.x, camera.y = 3.1 / CELL_SIZE, .17, .63
        self.renderer.render_map(board, camera, view_changed=True)
        image = self.renderer.overview_photo
        for py in range(camera.height):
            for px in range(camera.width):
                r, c = camera.screen_to_cell(px, py)
                self.assertEqual(image.get(px, py), tuple(bytes.fromhex(COLORS[board.owner[r][c]][1:])))


    def test_many_routes_have_bounded_pool_clip_crossing_segments_and_prioritize_attack(self):
        camera = Camera(150, 1000, 700)
        camera.center_on(75, 50)
        path = [(50, c) for c in range(150)]
        orders = [{"id": index, "source": path[0], "path": path, "index": 0}
                  for index in range(1000)]
        self.renderer.render_orders(camera, orders, target={"source": (50, 74), "target": (50, 75)})
        self.assertLessEqual(len(self.renderer.order_lines), self.renderer.MAX_ORDER_LINES)
        shown = [item for item in self.renderer.order_lines
                 if self.canvas.itemcget(item, "state") == "normal"]
        self.assertEqual(len(shown), self.renderer.MAX_ORDER_LINES)
        self.assertEqual(self.canvas.itemcget(shown[0], "fill"), "#f38ba8")
        for item in shown:
            points = self.canvas.coords(item)
            self.assertTrue(all(-.001 <= point <= camera.width + .001 for point in points[::2]))
            self.assertTrue(all(-.001 <= point <= camera.height + .001 for point in points[1::2]))
        # Both endpoints lie outside the viewport; the crossing part survives.
        self.assertEqual(self.canvas.coords(shown[-1])[0], 0)
        self.assertAlmostEqual(self.canvas.coords(shown[-1])[-2], camera.width)
        camera.zoom = MIN_ZOOM
        camera.clamp()
        self.renderer.render_orders(camera, orders, selected_cells={(r, c) for r in range(150) for c in range(150)})
        shown = [item for item in self.renderer.order_lines
                 if self.canvas.itemcget(item, "state") == "normal"]
        self.assertLessEqual(len(shown), self.renderer.MAX_OVERVIEW_LINES)
        self.assertLessEqual(len(self.renderer.selection_rects), 1)
        self.renderer.render_orders(camera, orders, visible=False)
        self.assertTrue(all(self.canvas.itemcget(item, "state") == "hidden"
                            for item in self.renderer.order_lines))


if __name__ == "__main__":
    unittest.main()
