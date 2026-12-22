"""Explicit Tk checks of the stage-4 world, costs and authorized projections."""
import copy
import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from strategy.main_menu import GameApplication
from strategy.configuration import NewGameConfig
from strategy.model import BoardModel, GameState, Faction
from strategy.settings import GameSettings, FOREST, SWAMP, WATER, BRIDGE, MINE, MAX_DETAIL_CELLS
from strategy.rules import Action
from strategy.reports import economic_report, inspector_report
from strategy.intel import refresh_intel, cache_stats
from strategy import persistence as saves
from strategy import ui as ui_module


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1", "Explicit Tk GUI run required")
class YellowWorldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.root.geometry("1100x760+40+40")
        self.errors = []
        self.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.app = GameApplication(self.root, save_dir=self.tmp.name, maximize=False)
        self.sound = patch.object(ui_module, "play_sound")
        self.confirm = patch.object(ui_module.messagebox, "askyesno", return_value=True)
        self.sound.start()
        self.confirm.start()

    def tearDown(self):
        self.app.close()
        deadline = time.monotonic() + 8
        while self.root.tk.call("after", "info") and time.monotonic() < deadline:
            self.root.update(); time.sleep(.002)
        self.sound.stop()
        self.confirm.stop()
        self.assertFalse(self.root.tk.call("after", "info"))
        self.tmp.cleanup()
        self.assertEqual(self.errors, [])

    def until(self, condition, timeout=8):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertTrue(condition(), self.app.status.get())

    def fixture(self, *, fog=False, rules_version=2):
        cfg = GameSettings(map_size=32, seed="world-ui", mountain_density=0, mine_density=0,
                           ruin_density=0, forest_density=0, swamp_density=0, river_density=0,
                           rules_version=rules_version, supply_enabled=rules_version >= 2,
                           fog_enabled=fog, base_vision_radius=0, display_speed="fast", sound_enabled=False)
        board = BoardModel(settings=cfg, faction_ids=(1, 2))
        board.starts = {1: (5, 5), 2: (31, 31)}
        board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
        own = {(5, 5): 10, (5, 6): 1, (5, 7): 10, (6, 5): 1, (6, 6): 1,
               (7, 5): 1, (8, 5): 8, (8, 7): 1, (10, 10): 3}
        for who, cells in ((1, own), (2, {(5, 8): 2, (31, 31): 3})):
            for cell, power in cells.items():
                board.set_owner(*cell, who)
                board.set_power(*cell, power)
        if rules_version >= 2:
            for cell, terrain in (((5, 6), FOREST), ((5, 8), FOREST), ((4, 5), SWAMP),
                                  ((4, 6), WATER), ((7, 6), WATER), ((8, 6), BRIDGE),
                                  ((9, 6), WATER), ((8, 7), MINE)):
                board.set_terrain(*cell, terrain)
        state = GameState(board, factions=[Faction(1, "Вы", gold=100, start=(5, 5)),
                                           Faction(2, "ИИ", "bot", gold=0, start=(31, 31))])
        state.refresh_economy()
        refresh_intel(state)
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": 1}), source="new"))
        session = self.app.session
        session.autosave_enabled = False
        session.camera.x, session.camera.y, session.camera.zoom = 2.2, 2.1, .75
        session.request_render("view", "world", "hud")
        self.root.update()
        return session

    def inspect(self, cell):
        panel = self.app.session.panels
        panel._ensure_window()
        panel.window.attributes("-alpha", 0)
        panel.window.withdraw()
        panel.select_cell(cell)
        panel._render_inspector()
        return panel

    def click(self, cell):
        session = self.app.session
        x, y = session.cell_to_screen(*cell, center=True)
        self.assertTrue(0 <= x < session.camera.width and 0 <= y < session.camera.height)
        session.canvas.event_generate("<ButtonPress-1>", x=round(x), y=round(y))
        session.canvas.event_generate("<ButtonRelease-1>", x=round(x), y=round(y))
        self.root.update()

    def test_swamp_water_bridge_clicks_routes_and_supply_after_pan_zoom(self):
        session = self.fixture()
        self.assertEqual(session._view().cell(8, 7).income, 0)
        before = session.state.factions[1].gold
        self.inspect((4, 5))
        self.assertIn("(6)", session.panels.buttons["capture"].cget("text"))
        x, y = session.cell_to_screen(4, 5, center=True)
        session.on_mouse_move(SimpleNamespace(x=x, y=y))
        self.assertIn("6 монеты", session.hint_lbl.cget("text"))
        self.click((4, 5))
        self.assertEqual((session.board.owner[4][5], session.state.factions[1].gold), (1, before - 6))
        self.click((4, 6))
        self.assertEqual((session.board.owner[4][6], session.state.factions[1].gold), (None, before - 6))
        self.assertIn("непроходимо", session.status_lbl.cget("text"))
        self.click((8, 6))
        self.assertEqual(session.state.factions[1].gold, before - 9)
        self.assertEqual(session._view().cell(8, 7).income, 3)
        self.assertTrue(session.issue_route((8, 5), (8, 7), 5).ok)
        self.until(lambda: not session.orders.active)
        self.assertEqual([session.board.power[8][c] for c in (5, 6, 7)], [3, 1, 6])

    def test_real_build_buttons_discount_forest_fort_and_shared_market_preview(self):
        session = self.fixture()
        panel = self.inspect((5, 6))
        gold = session.state.factions[1].gold
        panel.buttons["build_fort"].invoke()
        panel._render_inspector()
        self.assertEqual((session.state.buildings[(5, 6)], session.state.factions[1].gold), ("fort", gold - 8))
        self.assertIn("Защита: +50%", panel.inspector_text.get())
        self.assertTrue(panel.buttons["build_barracks"].instate(["disabled"]))
        panel.buttons["build_barracks"].invoke()
        self.assertEqual(session.state.factions[1].gold, gold - 8)
        session.state.set_building((5, 8), "fort")
        refresh_intel(session.state)
        session.select_source((5, 7))
        panel = self.inspect((5, 8))
        self.assertIn("Эффективная защита: 3 (+50%)", panel.forecast_text.get())
        with patch.object(ui_module.messagebox, "askyesno", return_value=True) as confirm:
            self.assertTrue(session.confirm_attack((5, 7), (5, 8)).ok)
            self.assertIn("Эффективная защита: 3 (+50%)", confirm.call_args.args[1])
        self.assertEqual((session.board.owner[5][8], session.state.buildings[(5, 8)]), (1, "fort"))
        panel = self.inspect((6, 5))
        panel.buttons["build_barracks"].invoke()
        panel._render_inspector()
        self.assertIn("(1)", panel.buttons["recruit"].cget("text"))
        gold = session.state.factions[1].gold
        panel.buttons["recruit"].invoke()
        self.assertEqual(session.state.factions[1].gold, gold - 1)
        panel = self.inspect((6, 6))
        preview = inspector_report(session.state, 1, (6, 6)).actions["build_market"].income_preview
        self.assertIsNotNone(preview)
        self.assertIn(f"{preview['before']} → {preview['after']}", panel.inspector_text.get())
        gold = session.state.factions[1].gold
        panel.buttons["build_market"].invoke()
        self.assertEqual(session.state.factions[1].gold, gold - 10)
        report = economic_report(session.state, 1)
        self.assertEqual(report.next_income, preview["after"])
        panel._render_economy()
        self.assertIn(f"Бонус рынков: +{report.market_bonus}", panel.economy_text.get())
        self.assertIn(f"Потери из-за изоляции: −{report.supply_lost}", panel.economy_text.get())
        panel.window.deiconify()
        panel.window.geometry("790x460")
        self.root.update()
        panel.inspector_canvas.yview_moveto(1)
        self.root.update()
        self.assertLess(panel.inspector_canvas.yview()[0], 1)
        self.assertEqual(panel.inspector_canvas.yview()[1], 1)

    def test_own_supply_layer_capital_relocation_historical_bookmark_and_save(self):
        session = self.fixture()
        session.camera.zoom = .04
        session.set_layer("supply", True)
        self.root.update()
        self.assertNotEqual(session.renderer.raster.rows[5][5], session.renderer.raster.rows[10][10])
        self.assertEqual(session._view().capital, (5, 5))
        self.assertEqual(session.minimap.itemcget(session._mini_capital, "state"), "normal")
        self.assertEqual(len(session.canvas.find_withtag("capital")), 1)
        session.board.set_owner(5, 5, 2)
        session.state.refresh_economy()
        refresh_intel(session.state)
        session.draw()
        self.root.update()
        self.assertEqual(session._view().capital, (5, 7))
        self.assertEqual(session.state.factions[1].start, (5, 5))
        with patch.object(session, "focus_cell", wraps=session.focus_cell) as focus:
            session.focus_capital()
            focus.assert_called_with((5, 7))
            session.jump_bookmark("base")
            focus.assert_called_with((5, 5))
        path = Path(self.tmp.name) / "world.json"
        gold, rng = session.state.factions[1].gold, session.state.rng_ai.getstate()
        self.assertTrue(session.request_save(path))
        self.until(lambda: path.exists() and not self.app._io_coordinator.jobs)
        previous = session.state
        self.assertTrue(session.load_game(path))
        self.until(lambda: session.state is not previous and self.app._load_service.active is None
                   and self.app._load_service.pending is None)
        self.app.resume()
        self.assertEqual((session.state.settings.rules_version, session.state.settings.generator_version,
                          session.state.settings.save_version), (2, 5, 2))
        self.assertEqual((session._view().capital, session.state.factions[1].start), ((5, 7), (5, 5)))
        self.assertEqual((session.state.factions[1].gold, session.state.rng_ai.getstate()), (gold, rng))

    def test_hidden_buildings_foreign_capital_supply_and_power_do_not_leak(self):
        session = self.fixture(fog=True)
        session.state.set_building((5, 8), "fort")
        session.board.set_power(5, 8, 50000)
        refresh_intel(session.state)
        session.draw()
        self.root.update()
        self.assertNotIn((5, 8), session._view().buildings)
        self.assertEqual(session._minimap_raster.rows[5][8], b"\0\0\0")
        self.assertTrue(session.spy_at((5, 8)).ok)
        current = session._view().cell(5, 8)
        self.assertEqual(current.building, "fort")
        self.assertIsNone(current.supplied)
        self.assertIsNone(current.capital)
        self.assertTrue(session.rules.end_turn(session.state).ok)
        self.assertTrue(session.rules.end_turn(session.state).ok)
        session._begin_actor()
        self.root.update()
        view = session._view()
        self.assertFalse(view.is_visible((5, 8)))
        self.assertEqual(view.buildings[(5, 8)], "fort")
        before = copy.deepcopy(session._minimap_raster.rows)
        session.state.set_building((5, 8), "market")
        session.board.set_power(5, 8, 60000)
        refresh_intel(session.state)
        session.draw()
        self.root.update()
        self.assertIs(session._view(), view)
        self.assertEqual(session._minimap_raster.rows, before)
        panel = self.inspect((5, 8))
        self.assertIn("Форт", panel.inspector_text.get())
        self.assertNotIn("Рынок", panel.inspector_text.get())
        self.assertNotIn("60000", panel.inspector_text.get() + panel.forecast_text.get() +
                         session.hint_lbl.cget("text") + session.status_lbl.cget("text"))

    def test_legacy_rules_hide_new_mechanics_and_new_setup_uses_current_defaults(self):
        session = self.fixture(rules_version=1)
        panel = self.inspect((5, 5))
        for kind in ("build_fort", "build_barracks", "build_market"):
            self.assertEqual(panel.buttons[kind].grid_info(), {})
        self.assertIn("классические правила", panel.inspector_text.get())
        self.assertEqual(session._layers_menu.entrycget(session._supply_layer_index, "state"), "disabled")
        session.set_layer("supply", True)
        self.assertFalse(session.map_layers["supply"])
        self.app.new_game()
        editor = self.app.new_game_editor
        cfg = editor.collect()
        self.assertEqual((cfg.map_size, cfg.start_mode, cfg.placement_mode), (100, "district", "close"))
        self.assertEqual((cfg.forest_density, cfg.swamp_density, cfg.river_density), (.08, .04, .015))
        self.assertFalse(editor.vars["isolation_attrition"].get())
        editor.vars["isolation_attrition"].set(True)
        self.assertTrue(editor.collect().settings().isolation_attrition)
        self.assertTrue(editor.collect().settings().supply_enabled)
        editor.vars["forest_density"].set("nan")
        editor.start()
        self.assertTrue(editor.error.get())
        self.assertIs(self.app.session, session)
        editor.cancel()

    def test_all_sizes_overview_bounded_hover_and_camera_do_not_rebuild_world(self):
        for size in (64, 100, 150):
            with self.subTest(size=size):
                state = NewGameConfig(map_size=size, seed=f"world-overview-{size}", display_speed="fast",
                                      sound_enabled=False).prepare()
                self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {}), source="new"))
                session = self.app.session
                session.autosave_enabled = False
                session.camera.zoom = .04
                session.request_render("view", "world")
                self.root.update()
                self.assertEqual(session.renderer.mode, "overview")
                self.assertFalse(session.renderer.tiles)
                self.assertLessEqual(len(session.renderer.pool), MAX_DETAIL_CELLS)
                self.assertLess(len(session.canvas.find_all()), MAX_DETAIL_CELLS * 3 + 300)
                revision, builds, stats = state.board.world_revision, session._minimap_raster.build_count, dict(cache_stats(state))
                updates = session.renderer.tile_updates
                with patch.object(state.board, "rebuild_statistics", wraps=state.board.rebuild_statistics) as rebuild:
                    for index in range(8):
                        session._set_hover((index, index))
                        session.camera.pan(12, 8)
                        session.request_render("view")
                        self.root.update_idletasks()
                    rebuild.assert_not_called()
                self.assertEqual((state.board.world_revision, session._minimap_raster.build_count,
                                  dict(cache_stats(state)), session.renderer.tile_updates),
                                 (revision, builds, stats, updates))
