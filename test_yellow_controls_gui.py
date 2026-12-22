"""Explicit Tk keys/text history, exact hire undo and permanent logistics."""
import copy
import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from strategy.main_menu import GameApplication
from strategy.model import BoardModel, GameState, Faction
from strategy.settings import GameSettings
from strategy.rules import Action, Rules
from strategy.armies import army_at, identity_refs
from strategy.statistics import ensure_stats
from strategy.intel import refresh_intel
from strategy.reports import economic_report
from strategy.turns import pending_turn_phases
from strategy import persistence as saves
from strategy import ui as ui_module


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1", "Explicit Tk GUI run required")
class YellowControlsTests(unittest.TestCase):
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

    def fixture(self, *, human_opponent=False, upkeep=False, owner=0):
        other = 2 if owner != 2 else 1
        cfg = GameSettings(map_size=16, seed="controls-ui", mountain_density=0, mine_density=0,
                           ruin_density=0, forest_density=0, swamp_density=0, river_density=0,
                           supply_enabled=False, upkeep_enabled=upkeep, fog_enabled=False,
                           display_speed="fast", sound_enabled=False)
        board = BoardModel(settings=cfg, faction_ids=(owner, other))
        board.starts = {owner: (5, 5), other: (15, 15)}
        board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
        for cell, power in (((5, 5), 1), ((5, 6), 1), ((5, 7), 1), ((6, 5), 1)):
            board.set_owner(*cell, owner); board.set_power(*cell, power)
        board.set_owner(15, 15, other); board.set_power(15, 15, 3)
        state = GameState(board, factions=[Faction(owner, "Вы", gold=100, start=(5, 5)),
                                           Faction(other, "Другой", "human" if human_opponent else "bot",
                                                   gold=0, start=(15, 15))])
        state.set_building((6, 5), "barracks")
        ensure_stats(state); refresh_intel(state)
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": owner}), source="new"))
        session = self.app.session
        session.autosave_enabled = False
        session.camera.x, session.camera.y, session.camera.zoom = 2.2, 2.1, 1
        session.request_render("view", "world", "hud")
        self.root.update()
        return session

    def press(self, widget, key=None, *, code=None, state=0):
        widget.focus_force(); self.root.update()
        options = {"state": state}
        if code is not None and self.root.tk.call("tk", "windowingsystem") == "win32":
            options["keycode"] = code
        else:
            options["keysym"] = key
        widget.event_generate("<KeyPress>", **options)
        widget.event_generate("<KeyRelease>", **options)
        self.root.update()

    def type_text(self, widget, value):
        widget.focus_force(); widget.icursor(tk.END); self.root.update()
        if self.root.tk.call("tk", "windowingsystem") == "win32":
            import ctypes as ctypes
            from ctypes import wintypes
            send = ctypes.windll.user32.SendMessageW
            send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            send.restype = wintypes.LPARAM
            for character in value:
                send(widget.winfo_id(), 0x102, ord(character), 0)  # Only this owned entry HWND.
                self.root.update()
        else:
            for character in value:
                widget.event_generate("<KeyPress>", keysym=character)
                widget.event_generate("<KeyRelease>", keysym=character)
                self.root.update()

    def inspect(self, cell):
        panel = self.app.session.panels
        panel._ensure_window(); panel.window.attributes("-alpha", 0); panel.window.withdraw()
        panel.select_cell(cell); panel._render_inspector()
        return panel

    def test_native_entry_text_undo_never_undoes_hire_and_shortcuts_precede_button_class(self):
        session = self.fixture()
        self.assertTrue(session._apply_action(Action("recruit", 0, target=(5, 5))).ok)
        self.app.new_game()
        editor = self.app.new_game_editor
        entry = next(widget for widget in editor.players.winfo_children() if widget.winfo_class() == "TEntry")
        self.type_text(entry, "A"); first = entry.get()
        self.type_text(entry, "B"); self.assertNotEqual(entry.get(), first)
        self.press(entry, "z", code=90, state=4)
        self.assertEqual(entry.get(), first)
        self.type_text(entry, " ")
        self.assertEqual(entry.get(), first + " ")
        self.press(entry, "z", code=90, state=4)
        self.assertEqual(entry.get(), first)
        self.assertEqual((session.board.power[5][5], session.state.factions[0].gold), (2, 98))
        turn = session.state.turn_number
        with patch.object(session, "request_save") as save, patch.object(self.app, "load_catalog") as load:
            self.press(entry, "s", code=83, state=4)
            self.press(entry, "o", code=79, state=4)
            self.press(entry, "Return", code=13, state=4)
            save.assert_not_called(); load.assert_not_called()
        self.assertEqual(session.state.turn_number, turn)
        value = editor.human_names[0]
        editor.cancel(); self.assertEqual(value.get(), first)
        self.app.resume()
        self.press(session.canvas, "z", code=90, state=4)
        self.assertEqual((session.board.power[5][5], session.state.factions[0].gold), (1, 100))
        target = Path(self.tmp.name) / "shortcut-save.json"
        tickets = []
        original_save = session.request_save
        def requested(*args, **kwargs):
            accepted = original_save(*args, **kwargs)
            if accepted:
                tickets.append(self.app._io_coordinator.jobs[-1].ticket)
            return accepted
        with patch.object(session, "_select_save_path", return_value=str(target)), \
                patch.object(session, "request_save", side_effect=requested) as save:
            self.press(session.canvas, "s", code=83, state=4)
            save.assert_called_once_with()
        self.assertEqual(len(tickets), 1)
        self.until(lambda: tickets[0].status in {"written", "failed", "cancelled"})
        self.assertEqual(tickets[0].status, "written", tickets[0].error)
        self.assertTrue(target.exists())
        with patch.object(self.app, "load_catalog") as load:
            self.press(session.canvas, "o", code=79, state=4)
            load.assert_called_once()
        panel = self.inspect((5, 5)); panel.window.deiconify(); self.root.update()
        before_end = (session.state.turn_number, session.state.factions[0].gold)
        self.press(session.end_turn_btn, "space", code=32)
        self.assertEqual((session.state.turn_number, session.state.factions[0].gold), before_end)
        with patch.object(session, "end_turn") as end:
            before = session.board.power[5][5]
            self.press(panel.buttons["recruit"], "Return", code=13, state=4)
            end.assert_called_once()
            self.assertEqual(session.board.power[5][5], before)
            self.press(session.canvas, "space", code=32)
            self.assertEqual(end.call_count, 1)
            self.press(session.end_turn_btn, "Return", code=13, state=4)
            self.assertEqual(end.call_count, 2)

    def test_exact_refund_later_barracks_and_dependent_guard_move_return_reserve(self):
        session = self.fixture()
        old = identity_refs(army_at(session.board, (5, 5)))
        session._apply_action(Action("recruit", 0, target=(5, 5)))
        self.assertTrue(session.issue_route((5, 5), (5, 6), 1, selection=old).ok)
        self.assertTrue(session.issue_route((5, 6), (5, 5), 1, selection=old).ok)
        self.assertFalse(session.undo_hire().ok)
        self.assertEqual((session.board.power[5][5], session.state.factions[0].gold), (2, 98))
        session = self.fixture()
        session._apply_action(Action("recruit", 0, target=(5, 5)))
        session.on_wheel(type("Wheel", (), {"x": 150, "y": 150, "delta": -120})())
        self.inspect((5, 5))
        session._apply_action(Action("build_barracks", 0, target=(5, 5)))
        panel = self.inspect((5, 5))
        self.assertIn("обычная цена 2; скидка казармы 1; к оплате 1", panel.inspector_text.get())
        self.assertEqual(session.undo_hire().refund, 2)
        self.assertEqual((session.board.power[5][5], session.state.factions[0].gold), (1, 92))
        session = self.fixture()
        session._apply_action(Action("recruit", 0, target=(5, 5)))
        self.assertTrue(session.issue_route((5, 5), (5, 7), 1).ok)
        session.cancel_orders()
        self.assertFalse(session.undo_hire().ok)

    def test_esc_fullscreen_modes_pause_curtain_and_context_build_keys(self):
        session = self.fixture()
        self.press(session.canvas, "F11")
        self.assertTrue(session._fullscreen)
        session.begin_build_mode()
        self.press(session.canvas, "Escape")
        self.assertFalse(session._building_context)
        self.assertTrue(session._fullscreen)
        self.assertFalse(session.paused)
        self.press(session.canvas, "Escape")
        self.assertFalse(session._fullscreen)
        self.assertTrue(session.paused)
        self.press(self.app.buttons["resume"], "Escape")
        self.assertFalse(session.paused)
        session.select_source((5, 5))
        session.begin_build_mode()
        self.assertIn("1 — форт", session.status_lbl.cget("text"))
        self.press(session.canvas, "1", code=49)
        self.assertEqual(session.state.buildings[(5, 5)], "fort")
        self.assertFalse(session._building_context)
        session = self.fixture(human_opponent=True)
        session.end_turn(); self.assertTrue(session.handoff_active)
        self.press(session.ready_btn, "F11"); self.assertTrue(session.handoff_active)
        self.press(session.ready_btn, "Escape")
        self.assertTrue(session.handoff_active); self.assertTrue(session.paused)
        self.app.resume(); self.assertTrue(session.handoff_active)
        self.assertEqual(session.gold_lbl.cget("text"), "")

    def test_network_pause_edit_paths_initial_snapshot_and_separate_inflight_cancel(self):
        session = self.fixture()
        for col, power in ((5, 8), (6, 4), (7, 2)):
            session.board.set_power(5, col, power)
        refresh_intel(session.state)
        self.app.show_pause()
        panel = self.inspect((5, 5)); panel.show_network((5, 5)); panel.window.attributes("-alpha", 0)
        for source, target, reserve in (((5, 5), (5, 6), 3), ((5, 6), (5, 7), 2)):
            panel._network_source = source
            panel.network_target_row.set(str(target[0] + 1)); panel.network_target_col.set(str(target[1] + 1))
            panel.network_reserve["infantry"].set(str(reserve))
            panel.network_save_button.invoke()
        self.assertEqual(len(session.state.logistics[0]), 2)
        self.assertFalse(session.orders.active)
        self.app.resume(); session.draw(); self.root.update()
        ids = tuple(session.renderer.network_lines)
        positions = tuple(tuple(session.canvas.coords(item)) for item in ids)
        session.camera.pan(20, 10); session.camera.zoom_at(100, 100, 1.15)
        session.request_render("view"); self.root.update_idletasks()
        self.assertEqual(tuple(session.renderer.network_lines), ids)
        self.assertNotEqual(tuple(tuple(session.canvas.coords(item)) for item in ids), positions)
        self.app.show_pause()
        self.assertTrue(session.rules.end_turn(session.state).ok)
        self.assertTrue(session.rules.end_turn(session.state).ok)
        self.app.resume(); self.until(lambda: not session.orders.active)
        self.assertEqual([session.board.power[5][col] for col in (5, 6, 7)], [3, 7, 4])
        self.app.show_pause()
        result = session.apply_logistics_action(Action("set_logistics", 0, source=(5, 5), target=(5, 7),
                                                      options={"reserve": {"infantry": 1}}))
        self.assertTrue(result.ok)
        self.assertTrue(session.rules.end_turn(session.state).ok); self.assertTrue(session.rules.end_turn(session.state).ok)
        self.app.resume(); session._cancel_after("_orders_after")
        session._orders_tick(session._generation, session.state)
        self.app.show_pause(); before = [session.board.power[5][col] for col in (5, 6, 7)]
        self.assertTrue(session.orders.active)
        self.assertTrue(session.apply_logistics_action(Action("pause_logistics", 0, source=(5, 5), options={"paused": True})).ok)
        self.assertTrue(session.apply_logistics_action(Action("cancel_logistics", 0, source=(5, 5))).ok)
        self.assertTrue(session.orders.active)
        panel._cancel_deliveries()
        self.assertFalse(session.orders.active)
        self.assertEqual([session.board.power[5][col] for col in (5, 6, 7)], before)

    def test_prefix_load_resumes_closed_candidate_before_ready_and_never_replays(self):
        cfg = GameSettings(map_size=16, seed="prefix-ui", mountain_density=0, mine_density=0, ruin_density=0,
                           fog_enabled=False, supply_enabled=False, upkeep_enabled=True, display_speed="fast", sound_enabled=False)
        board = BoardModel(settings=cfg, faction_ids=("prev", 0))
        board.starts = {"prev": (0, 0), 0: (10, 10)}
        board.start_cells = {actor: (cell,) for actor, cell in board.starts.items()}
        for who, cell, power in (("prev", (0, 0), 3), (0, (10, 10), 50), (0, (10, 11), 1)):
            board.set_owner(*cell, who); board.set_power(*cell, power)
        state = GameState(board, factions=[Faction("prev", "Предыдущий", gold=98765), Faction(0, "Ноль", gold=0)])
        ensure_stats(state); refresh_intel(state)
        state.logistics[0] = {(10, 10): {"id": 1, "target": (10, 11), "reserve": {"infantry": 2},
                                       "enabled": True, "reason": "", "last_dispatch_turn": 0}}
        state.logistics_next_ids[0] = 2
        self.assertTrue(Rules(state.settings).end_turn(state, max_begin_phases=2).ok)
        self.assertTrue(pending_turn_phases(state))
        self.assertEqual(state.factions[0].gold, 2)
        path = Path(self.tmp.name) / "prefix.json"
        saves.save_game(path, state, {"viewer_id": "prev"})
        loaded = saves.load_game(path)
        self.assertEqual(loaded.state.factions[0].gold, 2)  # Reader stayed inert.
        self.assertTrue(self.app.install_candidate(loaded))
        session = self.app.session; session.autosave_enabled = False
        self.assertFalse(pending_turn_phases(session.state))
        self.assertEqual(session.state.factions[0].gold, 0)
        self.assertEqual(sum(sum(row) for row in session.board.power), 29)
        self.assertTrue(session.handoff_active)
        self.assertEqual(session.renderer.tiles, {})
        self.assertEqual(session.finance_text.get(), "")
        self.app.resume()
        before = (session.state.phase, session.state.turn_number, session.state.factions[0].gold,
                  copy.deepcopy(session.state.orders), list(session.state.events), session.state.rng_ai.getstate())
        session.ready_handoff()
        self.assertEqual((session.state.phase, session.state.turn_number, session.state.factions[0].gold,
                          session.state.orders, session.state.events, session.state.rng_ai.getstate()), before)
        self.until(lambda: not session.orders.active)
        self.assertEqual([session.board.power[10][col] for col in (10, 11)], [2, 24])

    def test_upkeep_hire_price_breakdown_and_endturn_preview_match_actual_receipt(self):
        session = self.fixture(upkeep=True)
        session.board.set_power(5, 5, 100)
        session.state.factions[0].gold = 1
        refresh_intel(session.state)
        panel = self.inspect((6, 5))
        self.assertIn("обычная цена 2; скидка казармы 1; к оплате 1", panel.inspector_text.get())
        self.assertIn("После найма: следующий доход", panel.inspector_text.get())
        panel.buttons["recruit"].invoke()
        quote = economic_report(session.state, 0).upkeep
        self.assertGreater(quote["demobilize"], 0)
        self.assertEqual(session.state.factions[0].gold, 0)
        with patch.object(ui_module.messagebox, "askyesno", return_value=True) as confirm:
            self.press(session.canvas, "Return", code=13, state=4)
            self.assertIn(str(quote["demobilize"]), confirm.call_args.args[1])
            self.until(lambda: session.actor == 0 and not session.ai_busy)
        receipt = session.state.turn_phases[0]["receipts"]["upkeep"]
        self.assertEqual((receipt["demobilize"], receipt["paid"], session.state.factions[0].gold),
                         (quote["demobilize"], quote["final_cost"], quote["gold_after"]))
        self.assertTrue(all(session.board.power[row][col] >= 1 for row, col in session.board.territories[0]))
