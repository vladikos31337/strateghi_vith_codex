"""Explicit real-Tk consumers of shared mixed-army and ranged rules."""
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
from strategy.model import BoardModel, GameState, Faction
from strategy.settings import GameSettings, MOUNTAIN, PLAIN
from strategy.armies import army_at, add_recruit, remove_troops, replace_traits, evolve_segments, composition
from strategy.intel import refresh_intel
from strategy.statistics import ensure_stats
from strategy.reports import forecast_attack, forecast_shot, shot_targets
from strategy import persistence as saves
from strategy import ui as ui_module


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1", "Explicit Tk GUI run required")
class YellowArmiesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.errors = []
        self.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.app = GameApplication(self.root, save_dir=self.tmp.name, maximize=False)
        self.sound = patch.object(ui_module, "play_sound")
        self.info = patch.object(ui_module.messagebox, "showinfo")
        self.confirm = patch.object(ui_module.messagebox, "askyesno", return_value=True)
        self.sound.start(); self.info.start(); self.confirm.start()

    def tearDown(self):
        service = getattr(self.app, "_io_coordinator", None)
        if service is not None:
            self.until(lambda: not service.jobs and service.active is None)
        self.app.close()
        self.sound.stop(); self.info.stop(); self.confirm.stop()
        self.assertFalse(self.root.tk.call("after", "info"))
        self.tmp.cleanup()
        self.assertEqual(self.errors, [])

    def until(self, condition, timeout=8):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertTrue(condition(), self.app.status.get())

    def fixture(self, *, fog=False, rules_version=2, human_opponent=False, spy_radius=1):
        settings = GameSettings(map_size=16, seed="army-ui", mountain_density=0, mine_density=0,
                                ruin_density=0, forest_density=0, swamp_density=0, river_density=0,
                                supply_enabled=False, fog_enabled=fog, base_vision_radius=0,
                                spy_radius=spy_radius, rules_version=rules_version,
                                display_speed="fast", sound_enabled=False)
        board = BoardModel(settings=settings, faction_ids=(0, 2))
        board.starts = {0: (5, 5), 2: (15, 15)}
        board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
        own = {(5, 5): 6, (5, 6): 1, (5, 7): 1, (5, 8): 1,
               (6, 5): 1, (6, 6): 2, (4, 6): 2}
        for owner, cells in ((0, own), (2, {(6, 7): 5, (15, 15): 3})):
            for cell, power in cells.items():
                board.set_owner(*cell, owner)
                board.set_power(*cell, power)
        state = GameState(board, factions=[Faction(0, "Вы", gold=100, start=(5, 5)),
                                           Faction(2, "Другой", "human" if human_opponent else "bot",
                                                   gold=0, start=(15, 15))])
        if rules_version >= 2:
            state.set_building((6, 5), "barracks")
        ensure_stats(state)
        refresh_intel(state)
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": 0}), source="new"))
        session = self.app.session
        session.autosave_enabled = False
        session.camera.x, session.camera.y, session.camera.zoom = 2.2, 2.1, .9
        session.request_render("view", "world")
        self.root.update()
        return session

    def refresh(self):
        session = self.app.session
        refresh_intel(session.state)
        session.draw()
        self.root.update()

    def inspect(self, cell):
        panel = self.app.session.panels
        panel._ensure_window()
        panel.window.attributes("-alpha", 0)
        panel.window.withdraw()
        panel.select_cell(cell)
        panel._render_inspector()
        return panel

    def set_army(self, cell, kind, count, *, xp=0, shot_used=False, charge_used=False):
        state = self.app.session.state
        remove_troops(state.board, cell, army_at(state.board, cell))
        born = add_recruit(state, state.board.owner[cell[0]][cell[1]], cell, kind, count, provenance=False)
        replace_traits(state.board, cell, born, evolve_segments(born, xp_delta=xp, shot_used=shot_used,
                                                               charge_used=charge_used))
        self.refresh()

    @staticmethod
    def mixed(panel, **counts):
        for kind, variable in panel.composition_values.items():
            variable.set(str(counts.get(kind, 0)))
        panel.composition_mode.set(True)

    def click(self, cell, button=1):
        session = self.app.session
        x, y = session.cell_to_screen(*cell, center=True)
        self.assertTrue(0 <= x < session.camera.width and 0 <= y < session.camera.height)
        session.canvas.event_generate(f"<ButtonPress-{button}>", x=round(x), y=round(y))
        if button != 3:
            session.canvas.event_generate(f"<ButtonRelease-{button}>", x=round(x), y=round(y))
        self.root.update()

    def test_hire_type_prices_require_barracks_and_show_cohort_readiness(self):
        session = self.fixture()
        panel = self.inspect((5, 5))
        panel.recruit_type.set("Конница")
        panel._render_inspector()
        self.assertTrue(panel.buttons["recruit"].instate(["disabled"]))
        self.assertIn("казарм", panel.reasons["recruit"].get().lower())
        for title, key, price in (("Конница", "cavalry", 3), ("Лучники", "archer", 3),
                                   ("Полевая артиллерия", "artillery", 7)):
            panel = self.inspect((6, 5))
            panel.recruit_type.set(title)
            panel._render_inspector()
            self.assertIn(f"({price})", panel.buttons["recruit"].cget("text"))
            before = session.state.factions[0].gold
            panel.buttons["recruit"].invoke()
            self.assertEqual(session.state.factions[0].gold, before - price)
            self.assertEqual(composition(army_at(session.board, (6, 5)))[key], 1)
        panel._render_inspector()
        self.assertIn("готово к выстрелу 1", panel.army_text.get())
        self.assertIn("готово к натиску 1", panel.army_text.get())

    def test_partial_mixed_mouse_move_and_saved_route_keep_exact_xp_flags(self):
        session = self.fixture()
        cav = add_recruit(session.state, 0, (5, 5), "cavalry", 4, provenance=False)
        arc = add_recruit(session.state, 0, (5, 5), "archer", 3, provenance=False)
        replace_traits(session.board, (5, 5), cav, evolve_segments(cav, xp_delta=3, charge_used=True))
        replace_traits(session.board, (5, 5), arc, evolve_segments(arc, shot_used=True))
        self.refresh()
        session.select_source((5, 5))
        panel = self.inspect((5, 6))
        self.mixed(panel, cavalry=2, archer=1)
        self.click((5, 6), button=3)
        self.assertEqual(composition(army_at(session.board, (5, 6))), {"infantry": 1, "cavalry": 2, "archer": 1})
        selected = [group for group in army_at(session.board, (5, 6)) if group["type"] != "infantry"]
        self.assertTrue(all(group["xp"] == 3 and group["charge_used"] for group in selected if group["type"] == "cavalry"))
        self.assertTrue(all(group["shot_used"] for group in selected if group["type"] == "archer"))
        self.assertTrue(session.issue_route((5, 6), (5, 8), 2, composition={"cavalry": 2}).ok)
        session._cancel_after("_orders_after")
        session._orders_tick(session._generation, session.state)
        self.app.show_pause()
        path = Path(self.tmp.name) / "mixed-route.json"
        self.assertTrue(self.app.save_session(path))
        ticket = self.app._io_coordinator.jobs[-1].ticket
        self.until(lambda: ticket.status in {"written", "failed", "cancelled"})
        self.assertEqual(ticket.status, "written", ticket.error)
        self.assertTrue(path.exists())
        previous = session.state
        self.app.load_path(path)
        self.until(lambda: session.state is not previous)
        self.app.resume()
        self.until(lambda: not session.orders.active)
        groups = [group for group in army_at(session.board, (5, 8)) if group["type"] == "cavalry"]
        self.assertEqual(sum(group["count"] for group in groups), 2)
        self.assertTrue(all(group["xp"] == 3 and group["charge_used"] for group in groups))

    def test_shot_mode_shared_targets_cancel_once_and_own_turn_readiness_reset(self):
        session = self.fixture()
        add_recruit(session.state, 0, (6, 5), "archer", 4, provenance=False)
        self.refresh()
        session.select_source((6, 5))
        self.assertTrue(session.begin_shot_mode())
        self.assertEqual(session._refresh_shot_targets(), shot_targets(session.state, 0, (6, 5)))
        self.assertIn((6, 7), session._shot_targets)
        before = saves.dumps_game(session.state)
        with patch.object(ui_module.messagebox, "askyesno", return_value=False):
            self.assertIsNone(session.confirm_shot((6, 5), (6, 7)))
        self.assertEqual(saves.dumps_game(session.state), before)
        self.click((6, 7))
        self.assertEqual((session.board.owner[6][7], session.board.power[6][7], session.board.power[6][5]), (2, 3, 5))
        self.assertFalse(session._shoot_target_mode)
        panel = self.inspect((6, 5))
        self.assertIn("готово к выстрелу 0", panel.army_text.get())
        self.assertFalse(session.confirm_shot((6, 5), (6, 7)).ok)
        self.assertTrue(session.rules.end_turn(session.state).ok)
        self.assertTrue(session.rules.end_turn(session.state).ok)
        session._begin_actor()
        groups = [group for group in army_at(session.board, (6, 5)) if group["type"] == "archer"]
        self.assertTrue(all(not group["shot_used"] and group["xp"] == 1 for group in groups))
        self.assertTrue(session.confirm_shot((6, 5), (6, 7)).ok)
        self.assertEqual(session.board.power[6][7], 1)

    def test_charge_veteran_flank_preview_support_arrows_and_fort_penalty(self):
        session = self.fixture()
        self.set_army((5, 5), "infantry", 1)
        cav = add_recruit(session.state, 0, (5, 5), "cavalry", 4, provenance=False)
        replace_traits(session.board, (5, 5), cav, evolve_segments(cav, xp_delta=3))
        session.board.set_owner(5, 6, 2)
        session.board.set_power(5, 6, 5)
        self.refresh()
        preview = forecast_attack(session.state, 0, (5, 6), source=(5, 5), amount=4,
                                  composition={"cavalry": 4})
        self.assertEqual((preview.combat.attack_power, preview.combat.flank_percent), (7, 25))
        session.select_source((5, 5))
        def observe(_title, message, **_kwargs):
            self.assertIn("Сила атаки: 7", message)
            self.assertEqual(tuple(session._attack_preview["support_cells"]), preview.combat.support_cells)
            ids = tuple(session.renderer.order_lines)
            coordinates = tuple(tuple(session.canvas.coords(item)) for item in ids)
            session.camera.pan(30, 20)
            session.camera.zoom_at(200, 150, 1.15)
            session.request_render("view", "orders")
            self.root.update_idletasks()
            self.assertEqual(tuple(session.renderer.order_lines), ids)
            self.assertNotEqual(tuple(tuple(session.canvas.coords(item)) for item in ids), coordinates)
            return True
        with patch.object(ui_module.messagebox, "askyesno", side_effect=observe):
            self.assertTrue(session.confirm_attack((5, 5), (5, 6), 4, composition={"cavalry": 4}).ok)
        survivors = army_at(session.board, (5, 6))
        self.assertTrue(all(group["xp"] == 3 and group["charge_used"] for group in survivors))
        self.assertIn("ветеран", self.inspect((5, 6)).army_text.get())
        self.set_army((5, 5), "infantry", 1)
        add_recruit(session.state, 0, (5, 5), "cavalry", 3, provenance=False)
        session.board.set_owner(5, 6, 2)
        session.board.set_power(5, 6, 1)
        session.state.set_building((5, 6), "fort")
        session.board.set_power(4, 6, 1)
        session.board.set_power(6, 6, 1)
        self.refresh()
        result = session.confirm_attack((5, 5), (5, 6), 3, composition={"cavalry": 3})
        self.assertTrue(result.ok)
        self.assertEqual(result.combat.attack_power, 3)
        self.assertTrue(all(not group["charge_used"] for group in army_at(session.board, (5, 6))))

    def test_unknown_line_has_same_result_for_secret_terrain_then_reveal(self):
        session = self.fixture(fog=True, spy_radius=0)
        session.board.set_owner(2, 2, 0); session.board.set_power(2, 2, 1)
        add_recruit(session.state, 0, (2, 2), "archer", 4, provenance=False)
        session.board.set_owner(2, 4, 2); session.board.set_power(2, 4, 5)
        session.board.set_terrain(2, 3, MOUNTAIN)
        self.refresh()
        self.assertTrue(session.spy_at((2, 4)).ok)
        self.assertFalse(session._view().is_visible((2, 3)))
        first = forecast_shot(session.state, 0, (2, 4), source=(2, 2))
        session.board.set_terrain(2, 3, PLAIN)
        self.refresh()
        second = forecast_shot(session.state, 0, (2, 4), source=(2, 2))
        self.assertEqual((first.ok, first.reason, first.ranged), (second.ok, second.reason, second.ranged))
        self.assertFalse(first.ok)
        self.assertIn("Нет данных", first.reason)
        self.assertNotIn((2, 4), shot_targets(session.state, 0, (2, 2)))
        self.assertTrue(session.spy_at((2, 3)).ok)
        self.assertTrue(forecast_shot(session.state, 0, (2, 4), source=(2, 2)).ok)

    def test_trait_only_detail_update_does_not_rebuild_overview_or_minimap(self):
        session = self.fixture()
        born = add_recruit(session.state, 0, (6, 5), "archer", 4, provenance=False)
        self.refresh()
        session.set_layer("threats", True)
        session.camera.zoom = .04
        session.request_render("view", "world")
        self.root.update()
        before = (session.renderer.raster.build_count, session.renderer.overview_updates,
                  session._minimap_raster.build_count)
        replace_traits(session.board, (6, 5), born, evolve_segments(born, xp_delta=1, shot_used=True))
        self.refresh()
        self.assertEqual((session.renderer.raster.build_count, session.renderer.overview_updates,
                          session._minimap_raster.build_count), before)
        session.camera.zoom = 1
        session.request_render("view")
        self.root.update()
        updates = session.renderer.tile_updates
        current = [group for group in army_at(session.board, (6, 5)) if group["type"] == "archer"]
        replace_traits(session.board, (6, 5), current, evolve_segments(current, shot_used=False))
        self.refresh()
        self.assertEqual(session.renderer.tile_updates, updates + 1)
        self.assertIn("Л", session.canvas.itemcget(session.renderer.tiles[(6, 5)][2], "text"))

    def test_hotseat_clears_composition_shot_mode_and_legacy_hides_controls(self):
        session = self.fixture(human_opponent=True)
        session.select_source((5, 5))
        panel = self.inspect((5, 5))
        panel.recruit_type.set("Конница")
        self.mixed(panel, cavalry=98765, archer=43210)
        session._shoot_target_mode = True
        session._shot_targets = ((6, 7),)
        session.end_turn()
        self.assertTrue(session.handoff_active)
        self.assertFalse(session._shoot_target_mode)
        self.assertEqual(session._shot_targets, ())
        self.assertFalse(panel.composition_mode.get())
        self.assertTrue(all(variable.get() == "0" for variable in panel.composition_values.values()))
        self.assertEqual((panel.recruit_type.get(), panel.army_text.get()), ("Пехота", ""))
        self.assertTrue(all(not reason.get() for reason in panel.reasons.values()))
        session = self.fixture(rules_version=1)
        panel = self.inspect((5, 5))
        self.assertEqual(panel.composition_frame.winfo_manager(), "")
        self.assertEqual(panel.recruit_frame.winfo_manager(), "")
        self.assertEqual(panel.buttons["shoot"].grid_info(), {})
        self.assertEqual(session._combat_controls_menu.entrycget(session._shoot_menu_index, "state"), "disabled")

    def test_blind_mixed_confirmation_shows_only_own_packet_and_source_remainder(self):
        session = self.fixture(fog=True, spy_radius=0)
        self.set_army((5, 5), "infantry", 1)
        add_recruit(session.state, 0, (5, 5), "cavalry", 3, provenance=False)
        session.board.set_owner(5, 6, 2)
        session.board.set_power(5, 6, 60000)
        self.refresh()
        self.assertTrue(session.spy_at((5, 6)).ok)
        self.assertTrue(session.rules.end_turn(session.state).ok)
        self.assertTrue(session.rules.end_turn(session.state).ok)
        session._begin_actor()
        self.assertFalse(session._view().is_visible((5, 6)))
        session.board.set_power(5, 6, 70000)
        self.refresh()
        before = saves.dumps_game(session.state)
        with patch.object(ui_module.messagebox, "askyesno", return_value=False) as confirm:
            self.assertIsNone(session.confirm_attack((5, 5), (5, 6), 2, composition={"cavalry": 2}))
            text = confirm.call_args.args[1]
        self.assertIn("Отправить воинов: 2; в источнике останется 2", text)
        self.assertIn("Конница: 2", text)
        self.assertIn("Исход боя и потери неизвестны", text)
        self.assertNotIn("60000", text)
        self.assertNotIn("70000", text)
        self.assertEqual(saves.dumps_game(session.state), before)
