"""Интеграционные проверки с настоящим Tk.

Явный запуск (PowerShell):
  $env:NEIROSET_GUI_TESTS='1'; python -m unittest -v test_neiroset_gui
Окно прозрачно во время тестов; нужен доступный графический сеанс.
"""
import os
import time
import tkinter as tk
import unittest
import tempfile
import copy
import threading
import random
from pathlib import Path
from dataclasses import replace
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

import neiroset as game
import strategy.ui as ui_module
import strategy.ai as ai_module
from strategy import persistence as saves


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1",
                     "Нужен явный запуск с NEIROSET_GUI_TESTS=1 и графический сеанс")
class TkIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        try:
            cls.root.attributes("-alpha", 0.0)
        except tk.TclError:
            cls.root.withdraw()
        cls.initial_save_tmp = tempfile.TemporaryDirectory()
        cls.app = game.StrategyGame(cls.root, prompt_new_game=False, maximize=False,
                                    save_dir=cls.initial_save_tmp.name)
        cls.errors = []
        cls.root.report_callback_exception = lambda *error: cls.errors.append(error)
        cls.sound = patch.object(ui_module, "play_sound")
        cls.messages = patch.object(game.messagebox, "showinfo")
        cls.confirmation = patch.object(game.messagebox, "askyesno", return_value=True)
        cls.sound.start()
        cls.messages.start()
        cls.confirmation.start()
        cls.root.geometry("1100x760+40+40")
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        cls.sound.stop()
        cls.messages.stop()
        cls.confirmation.stop()
        cls.app.close()
        cls.initial_save_tmp.cleanup()

    def setUp(self):
        self.save_tmp = tempfile.TemporaryDirectory()
        self.app.save_dir = Path(self.save_tmp.name)
        self.app._autosaves = saves.AutoSaveManager(self.app.save_dir, slots=3)
        self.app._continue_available = False
        self.app.file_menu.entryconfigure(2, state=tk.DISABLED)
        self.app.save_status.set("")
        self.app.autosave_enabled = True
        self.app.panels.amount_mode.set("all")
        self.app.panels.amount_value.set("1")
        self.app.reset_game(100, settings=replace(self.app.state.settings, map_size=100, fog_enabled=False,
                                                 start_mode="single", ruin_density=0),
                            factions=[game.Faction(1, "Вы", controller="human"),
                                          game.Faction(2, "ИИ", controller="bot")])
        self.app.set_display_options(speed="normal", sound=True)
        self.app.exit_fullscreen()
        self.root.state("normal")
        self.root.geometry("1100x760+40+40")
        self.root.update()
        self.app.canvas.focus_force()
        self.root.update()
        self.errors.clear()

    def tearDown(self):
        if self.app._setup_dialog is not None:
            self.app._setup_dialog.event_generate("<Escape>")
            self.root.update()
        self.app._clear_keys()
        self.app._cancel_after("_ai_after")
        self.app._cancel_after("_orders_after")
        self.app.pause_session()
        self.wait_autosave(timeout=30)
        self.wait_loading()
        self.app._detach_autosave()
        self.app.ai_busy = False
        self.app.stats_panel.close()
        if self.app.panels.window is not None:
            self.app.panels.window.withdraw()
        self.save_tmp.cleanup()
        self.assertEqual(self.errors, [], "Ошибка в callback Tk")

    def pump(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)

    def wait_until(self, predicate, timeout, message):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertTrue(predicate(), message)

    def save_and_wait(self, path):
        """For roundtrip cases: accepted request is not a completed write."""
        if not self.app.request_save(path):
            return False
        owner = self.app.application or self.root
        ticket = owner._io_coordinator.jobs[-1].ticket
        self.wait_autosave()
        return ticket.status == "written"

    def wait_loading(self, timeout=5):
        service = self.app._load_service
        if service is not None:
            self.wait_until(lambda: service.active is None and service.pending is None,
                            timeout, "Загрузка не завершилась на согласованной границе")

    def load_and_wait(self, path):
        previous, generation = self.app.state, self.app._generation
        if not self.app.load_game(path):
            return False
        self.wait_loading()
        return self.app.state is not previous and self.app._generation != generation

    def continue_and_wait(self):
        previous, generation = self.app.state, self.app._generation
        if not self.app.continue_game():
            return False
        self.wait_loading()
        return self.app.state is not previous and self.app._generation != generation

    def gate_capture(self, release):
        """Hold capture cooperatively, so tests can inspect its actual barrier."""
        from strategy import io_coordinator
        original = io_coordinator.iter_capture_for_save
        def capture(state, *args, **kwargs):
            while not release.is_set():
                yield
            return (yield from original(state, *args, **kwargs))
        return patch.object(io_coordinator, "iter_capture_for_save", capture)

    def event(self, r, c):
        x, y = self.app.cell_to_screen(r, c, center=True)
        return SimpleNamespace(x=round(x), y=round(y))

    def key_event(self, widget, key, *, release=False):
        sequence = "<KeyRelease>" if release else "<KeyPress>"
        vk = {"w": 87, "a": 65, "s": 83, "d": 68}
        if self.root.tk.call("tk", "windowingsystem") == "win32" and key in vk:
            # В русской раскладке Tk не умеет синтезировать keysym латинской буквы.
            widget.event_generate(sequence, keycode=vk[key])
        else:
            widget.event_generate(sequence, keysym=key)

    def click(self, r, c, button=1, modifiers=0):
        event = self.event(r, c)
        self.assertGreaterEqual(event.x, 0)
        self.assertLess(event.x, self.app.camera.width)
        self.assertGreaterEqual(event.y, 0)
        self.assertLess(event.y, self.app.camera.height)
        self.app.canvas.event_generate(f"<ButtonPress-{button}>", x=event.x, y=event.y, state=modifiers)
        self.app.canvas.event_generate(f"<ButtonRelease-{button}>", x=event.x, y=event.y, state=modifiers)
        self.root.update_idletasks()

    def plain_board(self, size=100):
        self.app.reset_game(size, settings=replace(self.app.state.settings, map_size=size,
                                                   mountain_density=0, mine_density=0, ruin_density=0))
        return self.app.board

    def center_fixture(self, size=100):
        board = self.plain_board(size)
        board.set_owner(30, 30, game.PLAYER)
        board.set_power(30, 30, 5)
        self.app.gold = 20
        self.app.camera.x, self.app.camera.y, self.app.camera.zoom = 25.2, 27.1, .73
        self.app.request_render("view", "world")
        self.root.update_idletasks()
        return board

    def test_sizes_restart_and_persistent_panels(self):
        for size in game.MAP_SIZES:
            with self.subTest(size=size):
                self.app.reset_game(size)
                self.root.update_idletasks()
                self.assertEqual((self.app.board.size, self.app.camera.size), (size, size))
                self.assertEqual((self.app.turn, self.app.gold, self.app.ai_gold), (1, 6, 6))
                self.assertEqual(self.app.board.power[0][0], 3)
                self.assertEqual(self.app.board.count_cells(game.AI), 1)
                self.assertEqual(self.app.screen_to_cell(3, 3), (0, 0))
                for widget in (self.app.turn_lbl, self.app.gold_lbl, self.app.end_turn_btn,
                               self.app.minimap, self.app.canvas):
                    self.assertTrue(widget.winfo_ismapped())

    def test_actions_after_pan_and_zoom(self):
        for size in game.MAP_SIZES:
            with self.subTest(size=size):
                self.app.reset_game(size)
                self.check_actions_after_pan_and_zoom(size)

    def check_actions_after_pan_and_zoom(self, size):
        board = self.center_fixture(size)
        self.click(30, 30)
        self.assertEqual(self.app.selected, (30, 30))
        self.click(30, 30)
        self.assertEqual((board.power[30][30], self.app.gold), (6, 18))
        self.click(30, 31)
        self.assertEqual((board.owner[30][31], board.power[30][31], self.app.gold),
                         (game.PLAYER, 1, 15))
        self.click(30, 30)
        self.click(30, 31, button=3)
        self.assertEqual((board.power[30][30], board.power[30][31]), (1, 6))
        self.assertEqual(self.app.selected, (30, 31))
        board.set_owner(30, 32, game.AI)
        board.set_power(30, 32, 2)
        self.click(30, 32)
        self.assertEqual((board.owner[30][32], board.power[30][32], board.power[30][31]),
                         (game.PLAYER, 3, 1))
        board.set_owner(31, 32, game.AI)
        board.set_power(31, 32, 8)
        self.click(30, 32)
        self.click(31, 32)
        self.assertEqual((board.owner[31][32], board.power[31][32], board.power[30][32]),
                         (game.AI, 6, 1))
        self.assertEqual(self.app.gold, 15)

    def test_invalid_moves_do_not_spend_gold_or_change_power(self):
        board = self.center_fixture()
        self.click(33, 33)  # Нет смежных своих земель.
        self.assertEqual(self.app.gold, 20)
        self.assertEqual(board.owner[33][33], game.NEUTRAL)
        self.app.gold = 1
        self.click(30, 30)
        self.click(30, 30)
        self.assertEqual(board.power[30][30], 5)
        self.click(30, 31)
        self.assertEqual(board.owner[30][31], game.NEUTRAL)
        self.assertIsNone(self.app.selected)
        old_count = board.count_cells(game.PLAYER)
        self.app.on_left_click(SimpleNamespace(x=100000, y=100000))
        self.assertEqual(board.count_cells(game.PLAYER), old_count)
        board.terrain[30][31] = game.MOUNTAIN
        self.app.gold = 20
        self.click(30, 31)
        self.assertEqual(self.app.gold, 20)
        # Release за границей окна всё ещё может попадать в клетки мира.
        self.app.camera.x, self.app.camera.y = 0, 0
        self.app.camera.zoom = 1
        self.app.selected = (0, 0)
        self.app._on_left_press(SimpleNamespace(x=1, y=1))
        self.app._on_left_release(SimpleNamespace(x=-1, y=1))
        self.assertEqual(self.app.gold, 20)
        self.assertIsNone(self.app.screen_to_cell(self.app.camera.width + 2, 1))

    def test_mouse_drag_never_performs_game_action(self):
        board = self.center_fixture()
        self.app.selected = (30, 30)
        start = self.event(30, 30)
        old = (self.app.gold, board.power[30][30], board.count_cells(game.PLAYER))
        # Даже без Пробела движение более порога не должно стать игровым кликом.
        self.app.canvas.event_generate("<ButtonPress-1>", x=start.x, y=start.y)
        self.app.canvas.event_generate("<Motion>", x=start.x + 30, y=start.y + 20)
        self.app.canvas.event_generate("<ButtonRelease-1>", x=start.x, y=start.y)
        self.root.update_idletasks()
        self.assertEqual((self.app.gold, board.power[30][30], board.count_cells(game.PLAYER)), old)
        for button in (1, 2):
            with self.subTest(button=button):
                if button == 1:
                    self.app.canvas.event_generate("<KeyPress-space>")
                before = (self.app.camera.x, self.app.camera.y)
                self.app.canvas.event_generate(f"<ButtonPress-{button}>", x=start.x, y=start.y)
                self.app.canvas.event_generate("<Motion>", x=start.x + 40, y=start.y + 35)
                # ПКМ в ходе перетаскивания также не перебрасывает войска.
                self.app.on_right_click(self.event(30, 31))
                self.app.canvas.event_generate(f"<ButtonRelease-{button}>",
                                               x=start.x + 40, y=start.y + 35)
                if button == 1:
                    self.app.canvas.event_generate("<KeyRelease-space>")
                self.root.update_idletasks()
                self.assertLess(self.app.camera.x, before[0])
                self.assertLess(self.app.camera.y, before[1])
                self.assertEqual((self.app.gold, board.power[30][30], board.count_cells(game.PLAYER)), old)

    def test_keyboard_arrows_wasd_and_text_field_focus(self):
        self.app.camera.center_on(50, 50)
        for key, axis, sign in (("d", "x", 1), ("Right", "x", 1), ("a", "x", -1),
                                ("Left", "x", -1), ("s", "y", 1), ("Down", "y", 1),
                                ("w", "y", -1), ("Up", "y", -1)):
            before = getattr(self.app.camera, axis)
            self.key_event(self.app.canvas, key)
            # update() обрабатывает события до опустошения очереди. Отпускаем
            # клавишу таймером, как настоящим событием, даже при тяжёлом кадре.
            self.root.after(20, lambda k=key: self.key_event(self.app.canvas, k, release=True))
            self.pump(.022)
            after = getattr(self.app.camera, axis)
            self.assertGreater((after - before) * sign, 0, key)
        entry = tk.Entry(self.root)
        entry.place(x=20, y=10)
        entry.insert(0, "Текст")
        entry.icursor(tk.END)
        entry.focus_force()
        self.root.update()
        before = (self.app.camera.x, self.app.camera.y)
        self.key_event(entry, "w")
        self.key_event(entry, "w", release=True)
        typed = entry.get()
        # Windows Tk генерирует KeyPress по VK без WM_CHAR, поэтому буква может
        # отсутствовать. Пробел ниже проходит обычную обработку ввода Tk.
        self.assertTrue(typed.startswith("Текст"))
        entry.event_generate("<KeyPress-space>")
        entry.event_generate("<KeyRelease-space>")
        self.root.update()
        self.assertEqual(entry.get(), typed + " ")
        self.assertEqual((self.app.camera.x, self.app.camera.y), before)
        self.assertFalse(self.app._space_down)
        entry.destroy()

    def test_focus_loss_cancels_drag_and_new_click_still_works(self):
        board = self.center_fixture()
        self.app._space_down = True
        self.app._on_left_press(self.event(30, 30))
        self.assertIsNotNone(self.app._drag)
        entry = tk.Entry(self.root)
        entry.place(x=20, y=10)
        entry.focus_force()
        self.root.update()
        self.assertIsNone(self.app._drag)
        self.assertIsNone(self.app._left_press)
        self.assertFalse(self.app._space_down)
        before = (self.app.camera.x, self.app.camera.y)
        self.app.on_mouse_move(SimpleNamespace(x=100, y=100))
        self.assertEqual((self.app.camera.x, self.app.camera.y), before)
        entry.destroy()
        # Первый клик после другого виджета выбирает клетку, а не теряется.
        self.click(30, 30)
        self.assertEqual(self.app.selected, (30, 30))
        self.assertEqual(board.power[30][30], 5)

    def test_native_wheel_binding_and_x11_callbacks(self):
        self.app.camera.center_on(50, 50)
        x, y = 320, 220
        world = self.app.camera.screen_to_world(x, y)
        self.app.canvas.event_generate("<MouseWheel>", x=x, y=y, delta=120)
        self.root.update_idletasks()
        self.assertAlmostEqual(self.app.camera.zoom, 1.15)
        self.assertEqual(self.app.camera.screen_to_world(x, y), world)
        self.app.canvas.event_generate("<MouseWheel>", x=x, y=y, delta=-120)
        self.root.update_idletasks()
        self.assertAlmostEqual(self.app.camera.zoom, 1)
        for number, factor in ((4, 1.15), (5, 1)):
            self.app.on_wheel(SimpleNamespace(x=x, y=y, num=number, delta=0))
            self.assertAlmostEqual(self.app.camera.zoom, factor)
        self.app.on_wheel(SimpleNamespace(x=x, y=y, num=None, delta=1))
        self.assertAlmostEqual(self.app.camera.zoom, 1.15)

    def test_minimap_frame_click_and_background_cache(self):
        self.root.update_idletasks()
        count = self.app.minimap_background_updates
        extent, pad = self.app.mini_size, self.app.mini_pad
        self.app.minimap.event_generate("<ButtonPress-1>", x=pad + extent * 3 // 4,
                                       y=pad + extent * 3 // 4)
        self.root.update_idletasks()
        cx = self.app.camera.x + self.app.camera.width / self.app.camera.cell_size / 2
        self.assertAlmostEqual(cx, 75)
        self.assertEqual(self.app.minimap_background_updates, count)
        self.app.camera.pan(70, 50)
        self.app.request_render("view")
        self.root.update_idletasks()
        self.assertEqual(self.app.minimap_background_updates, count)
        frame = self.app.minimap.coords(self.app._mini_view)
        self.assertAlmostEqual(frame[0], pad + self.app.camera.x / 100 * extent)
        self.app.board.set_owner(0, 1, game.PLAYER)
        self.app.draw()
        self.root.update_idletasks()
        self.assertEqual(self.app.minimap_background_updates, count + 1)
        self.app.board.set_power(0, 1, 8)
        self.app.draw()
        self.root.update_idletasks()
        self.assertEqual(self.app.minimap_background_updates, count + 1)

    def test_floats_follow_world_and_do_not_redraw_map(self):
        self.center_fixture()
        self.app.add_float_text(30, 30, "event")
        self.root.update_idletasks()
        item = self.app.float_texts[-1]
        self.app.camera.pan(32, 18)
        self.app.camera.zoom_at(300, 200, 1.15)
        self.app.request_render("view")
        self.root.update_idletasks()
        x, y = self.app.cell_to_screen(30, 30, center=True)
        coords = self.app.canvas.coords(item["id"])
        self.assertAlmostEqual(coords[0], x)
        self.assertAlmostEqual(coords[1], y - item["rise"] * self.app.camera.cell_size)
        updates = self.app.renderer.tile_updates
        self.app._cancel_after("_float_after")
        self.app._animate_floats()
        self.root.update_idletasks()
        self.assertEqual(self.app.renderer.tile_updates, updates)

    def test_hover_coalesces_without_redrawing_or_recounting_world(self):
        self.center_fixture()
        updates = self.app.renderer.tile_updates
        items = self.app.canvas.find_all()
        with patch.object(self.app.board, "rebuild_statistics", side_effect=AssertionError("full scan")):
            with patch.object(self.app, "_render", wraps=self.app._render) as render:
                for col in range(29, 35):
                    self.app._set_hover((30, col))
                    self.app.request_render("overlay")
                self.root.update_idletasks()
                self.assertEqual(render.call_count, 1)
            self.assertEqual(self.app.canvas.find_all(), items)
            self.assertEqual(self.app.renderer.tile_updates, updates)
            self.app.camera.pan(14, 14)
            self.app.request_render("view")
            self.root.update_idletasks()
        self.assertGreater(self.app.renderer.tile_updates, updates)
        updates = self.app.renderer.tile_updates
        self.app._set_hover((30, 31))
        self.root.update_idletasks()
        self.assertEqual(self.app.renderer.tile_updates, updates)

    def test_resize_and_fullscreen_key_bindings(self):
        initial_size = self.app.board.size
        widths = []
        min_width, min_height = self.root.minsize()
        for geometry in (f"{min_width}x{min_height}+40+40", "1200x800+40+40"):
            self.root.geometry(geometry)
            self.pump(.06)
            widths.append(self.app.canvas.winfo_width())
            self.assertEqual(self.app.camera.width, widths[-1])
            self.assertEqual(self.app.board.size, initial_size)
            for widget in (self.app.turn_lbl, self.app.gold_lbl, self.app.end_turn_btn, self.app.minimap):
                self.assertTrue(widget.winfo_ismapped())
                self.assertGreaterEqual(widget.winfo_rootx(), self.root.winfo_rootx())
                self.assertGreaterEqual(widget.winfo_rooty(), self.root.winfo_rooty())
                self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(),
                                     self.root.winfo_rootx() + self.root.winfo_width() + 1)
                self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                     self.root.winfo_rooty() + self.root.winfo_height() + 1)
        self.assertGreater(widths[1], widths[0])
        self.app.canvas.focus_force()
        self.app.canvas.event_generate("<F11>")
        self.pump(.08)
        self.assertTrue(self.app._fullscreen)
        self.assertTrue(self.root.attributes("-fullscreen"))
        self.app.canvas.event_generate("<Escape>")
        self.pump(.08)
        self.assertFalse(self.app._fullscreen)
        self.assertFalse(self.root.attributes("-fullscreen"))
        self.root.state("zoomed")
        self.pump(.06)
        self.assertEqual(self.root.state(), "zoomed")
        self.app.canvas.event_generate("<F11>")
        self.pump(.06)
        self.app.canvas.event_generate("<F11>")
        self.pump(.06)
        self.assertFalse(self.app._fullscreen)
        self.assertEqual(self.root.state(), "zoomed")

    def test_new_game_dialog_size_choice_and_modal_shortcuts(self):
        self.app.new_game_dialog()
        self.root.update()
        dialog = self.app._setup_dialog
        self.assertIs(self.root.grab_current(), dialog)
        old = (self.app.camera.x, self.app.camera.y)
        dialog.event_generate("<KeyPress-d>")
        self.app.toggle_fullscreen()
        self.root.update()
        self.assertEqual((self.app.camera.x, self.app.camera.y), old)
        self.assertFalse(self.app._fullscreen)
        frame = dialog.winfo_children()[0]
        radios = [widget for widget in frame.winfo_children() if isinstance(widget, tk.Radiobutton)]
        self.assertEqual(len(radios), 3)
        radios[-1].invoke()
        buttons = frame.winfo_children()[-1].winfo_children()
        buttons[0].invoke()
        self.root.update_idletasks()
        self.assertEqual(self.app.board.size, 150)
        self.assertIsNone(self.app._setup_dialog)
        self.assertIsNone(self.root.grab_current())

    def test_new_game_dialog_pauses_ai_and_cancel_resumes(self):
        self.app.ai_gold = 20
        self.end_turn()
        self.app.new_game_dialog()
        old_count = self.app.board.count_cells(game.AI)
        old_gold = self.app.ai_gold
        self.pump(.3)
        self.assertTrue(self.app.ai_busy)
        self.assertEqual(self.app.ai_gold, old_gold)
        self.assertEqual(self.app.board.count_cells(game.AI), old_count)
        self.app._setup_dialog.focus_force()
        self.root.update()
        self.app._setup_dialog.event_generate("<Escape>")
        self.assertIsNone(self.app._setup_dialog)
        self.pump(.75)
        self.assertLess(self.app.ai_gold, old_gold)

    def test_seed_entry_copy_and_repeat_preserves_type(self):
        try:
            previous_clipboard = self.root.clipboard_get()
        except tk.TclError:
            previous_clipboard = None
        try:
            self.app.new_game_dialog()
            self.app._setup_vars["seed"].set('"007"')
            self.app._setup_vars["size"].set(64)
            frame = self.app._setup_dialog.winfo_children()[0]
            frame.winfo_children()[-1].winfo_children()[0].invoke()
            self.root.update_idletasks()
            self.assertEqual(self.app.state.settings.seed, "007")
            self.assertIsInstance(self.app.state.settings.seed, str)
            terrain = [row[:] for row in self.app.board.terrain]
            starts = dict(self.app.board.starts)
            self.app.copy_seed_btn.invoke()
            copied = self.root.clipboard_get()
            self.assertEqual(copied, '"007"')
            self.assertEqual(self.app.seed_var.get(), copied)
            self.app.new_game_dialog()
            self.app._setup_vars["seed"].set(copied)
            frame = self.app._setup_dialog.winfo_children()[0]
            frame.winfo_children()[-1].winfo_children()[0].invoke()
            self.root.update_idletasks()
            self.assertEqual(self.app.board.terrain, terrain)
            self.assertEqual(self.app.board.starts, starts)
            self.assertEqual(self.app.state.settings.seed, "007")
            self.assertIn(f"v{self.app.state.settings.generator_version}",
                          self.app.view_lbl.cget("text"))
        finally:
            self.root.clipboard_clear()
            if previous_clipboard is not None:
                self.root.clipboard_append(previous_clipboard)

    def test_blank_seed_gets_actual_value_and_entry_does_not_pan(self):
        self.app.new_game_dialog()
        self.assertEqual(self.app._setup_vars["size"].get(), 100)
        self.assertEqual(self.app._setup_vars["seed"].get(), "")
        self.app._setup_vars["seed_entry"].focus_force()
        self.root.update()
        before = (self.app.camera.x, self.app.camera.y, self.app.camera.zoom)
        self.key_event(self.app._setup_vars["seed_entry"], "d")
        self.key_event(self.app._setup_vars["seed_entry"], "d", release=True)
        self.app._setup_vars["seed_entry"].event_generate("<space>")
        self.app._setup_vars["seed_entry"].event_generate("<KeyRelease-space>")
        self.assertEqual((self.app.camera.x, self.app.camera.y, self.app.camera.zoom), before)
        self.app._setup_vars["seed"].set("")
        frame = self.app._setup_dialog.winfo_children()[0]
        frame.winfo_children()[-1].winfo_children()[0].invoke()
        self.root.update_idletasks()
        self.assertIsInstance(self.app.state.settings.seed, int)
        self.assertEqual(self.app.seed_var.get(), str(self.app.state.settings.seed))
        self.assertNotEqual(self.app.seed_var.get(), "None")
        for value in (0, 67, -10, "Старт", "123", " пробел "):
            self.assertEqual(self.app.parse_seed(self.app.format_seed(value)), value)

    def test_eight_slot_setup_with_seed_fits_screen(self):
        self.app.new_game_dialog()
        self.app._setup_vars["count"].set(8)
        dialog = self.app._setup_dialog
        self.root.update_idletasks()
        self.assertLessEqual(dialog.winfo_reqwidth(), self.root.winfo_screenwidth())
        self.assertLessEqual(dialog.winfo_reqheight() + 40, self.root.winfo_screenheight())
        for row in dialog.winfo_children()[0].winfo_children()[-2].winfo_children():
            self.assertTrue(row.winfo_ismapped())
        dialog.focus_force()
        self.root.update()
        dialog.event_generate("<Escape>")

    def test_multi_faction_dialog_and_palette_without_terrain_conflict(self):
        self.app.new_game_dialog()
        self.app._setup_vars["count"].set(8)
        for index, (name, controller) in enumerate(self.app._setup_vars["slots"]):
            name.set(f"Сторона {index + 1}")
            controller.set("Человек")
        frame = self.app._setup_dialog.winfo_children()[0]
        frame.winfo_children()[-1].winfo_children()[0].invoke()
        self.root.update_idletasks()
        self.assertEqual(len(self.app.state.factions), 8)
        self.assertEqual(len(self.app.state.alive_ids), 8)
        self.assertEqual(len(self.app.board.starts), 8)
        self.assertEqual(sum(self.app.minimap.itemcget(item, "state") != "hidden"
                             for item in self.app._mini_starts), 8)
        from strategy.rendering import faction_color
        colors = {faction_color(self.app.board, fid) for fid in self.app.state.factions}
        self.assertEqual(len(colors), 8)
        self.assertNotIn(game.MOUNTAIN_COLOR, colors)

    def test_arbitrary_ids_turn_queue_and_skipped_elimination(self):
        factions = [game.Faction(fid, f"Сторона {fid}", controller="human")
                    for fid in (0, "red", 17, 98)]
        self.app.reset_game(64, factions=factions)
        self.root.update_idletasks()
        self.assertEqual(self.app.actor, 0)
        start = self.app.board.starts[0]
        self.click(*start)
        with patch.object(self.app.rules, "apply", wraps=self.app.rules.apply) as apply:
            self.click(*start)
            self.assertEqual(apply.call_args.args[1].kind, "recruit")
        self.assertEqual(self.app.board.power[start[0]][start[1]], 4)
        self.assertEqual(self.app.state.factions[0].gold, 4)
        for cell in tuple(self.app.board.territories[17]):
            self.app.board.set_owner(*cell, game.NEUTRAL)
        self.end_turn()
        self.assertEqual(self.app.actor, "red")
        self.end_turn()
        self.assertEqual(self.app.actor, 98)
        self.assertEqual(self.app.state.round_number, 1)
        self.end_turn()
        self.assertEqual(self.app.actor, 0)
        self.assertEqual(self.app.state.round_number, 2)
        self.assertIsNone(self.app.selected)
        self.assertEqual(self.app.state.factions[0].gold, 5)

    def test_multiple_bot_controllers_execute_shared_rules(self):
        self.app.reset_game(64, factions=[game.Faction(7, "Человек", "human"),
                                          game.Faction("bot-x", "Бот X", "bot"),
                                          game.Faction(0, "Бот 0", "bot")])
        with patch.object(self.app.rules, "apply", wraps=self.app.rules.apply) as apply:
            self.end_turn()
            deadline = time.monotonic() + 6
            while self.app.ai_busy and time.monotonic() < deadline:
                self.root.update()
                time.sleep(.002)
            actors = {call.args[1].actor for call in apply.call_args_list}
            self.assertTrue({"bot-x", 0}.issubset(actors))
        self.assertFalse(self.app.ai_busy)
        self.assertEqual(self.app.actor, 7)
        self.assertEqual(self.app.state.round_number, 2)
        self.assertEqual(self.app.state.turn_number, 4)
        captures = [event for event in self.app.state.events if event.kind == "capture"]
        keys = [(event.actor, event.cell) for event in captures]
        self.assertEqual(len(keys), len(set(keys)))

    def test_stale_callback_does_not_forget_new_game_timer(self):
        self.end_turn()
        old_generation = self.app._generation
        self.app.reset_game(64, factions=[game.Faction("new-bot", "Новый бот", "bot"),
                                          game.Faction("human", "Человек", "human")])
        new_timer = self.app._ai_after
        self.assertIsNotNone(new_timer)
        self.app._plan_ai_step(old_generation)
        self.app._run_ai_step(deque(), old_generation)
        self.assertEqual(self.app._ai_after, new_timer)

    def test_manual_save_load_restores_human_state_camera_without_income(self):
        path = self.app.save_dir / "manual.json"
        self.click(0, 0)
        self.click(0, 0)
        self.click(0, 1)
        self.app.camera.x, self.app.camera.y, self.app.camera.zoom = 23.2, 34.1, .73
        self.app.request_render("view")
        self.root.update_idletasks()
        gold, events = self.app.gold, len(self.app.state.events)
        rng = self.app.state.rng_ai.getstate()
        self.assertTrue(self.save_and_wait(path))
        self.assertTrue(path.exists())
        self.app.reset_game(64)
        self.app.add_float_text(0, 0, "old")
        self.assertTrue(self.load_and_wait(path))
        self.root.update_idletasks()
        self.assertEqual(self.app.board.size, 100)
        self.assertEqual(self.app.gold, gold)
        self.assertEqual(len(self.app.state.events), events)
        self.assertEqual(self.app.state.rng_ai.getstate(), rng)
        self.assertEqual(self.app.board.power[0][0], 4)
        self.assertEqual(self.app.board.owner[0][1], game.PLAYER)
        self.assertAlmostEqual(self.app.camera.x, 23.2)
        self.assertAlmostEqual(self.app.camera.y, 34.1)
        self.assertAlmostEqual(self.app.camera.zoom, .73)
        self.assertEqual(self.app.float_texts, [])
        self.assertIsNone(self.app.selected)
        self.assertIsNone(self.app.hover_cell)
        self.assertIsNone(self.app._ai_after)
        self.assertTrue(self.load_and_wait(path))
        self.assertEqual(self.app.gold, gold)
        self.assertEqual(len(self.app.state.events), events)

    def test_save_requested_during_ai_waits_for_completed_turn(self):
        # Historical name: saves now capture a safe in-flight boundary instead
        # of waiting for the entire bot turn. Saving must not discard its pass.
        state = self.old_rules_bot_fixture(32, gold=90, owned={(3, 3): 3},
                                          enemies={(31, 31): 3}, fog=True)
        path = self.app.save_dir / "queued.json"
        with patch.object(self.app, "_schedule_plan_step"):
            self.assertTrue(self.app._install_loaded(saves.LoadedGame(state, {"viewer_id": 0})))
            for _ in range(8):
                self.app._plan_ai_step(self.app._generation)
            planner = self.app._planner
            context = copy.deepcopy(state.ai_memory["bot"]["turn_context"])
            rng = state.rng_ai.getstate()
            self.assertTrue(self.app.request_save(path))
            self.assertFalse(path.exists())
            self.wait_autosave()
            loaded = saves.load_game(path)
            self.assertEqual(loaded.state.current_actor, "bot")
            self.assertEqual(loaded.state.turn_number, 1)
            self.assertEqual(loaded.state.factions["bot"].gold, 90)
            self.assertEqual(loaded.phase, "bot")
            self.assertEqual(loaded.state.ai_memory["bot"]["turn_context"], context)
            self.assertEqual(loaded.state.rng_ai.getstate(), rng)
            self.assertIs(self.app._planner, planner)
            self.assertEqual(state.ai_memory["bot"]["turn_context"], context)
        self.app._schedule_plan_step()
        self.wait_ai_turn(timeout=6)
        self.assertEqual((self.app.actor, state.turn_number), (0, 2))
        self.assertEqual(len(self.app._pending_saves), 0)
        self.assertNotIn("after#", path.read_text(encoding="utf-8"))

    def test_pending_save_cancelled_by_reset_load_and_new_game_dialog(self):
        manual = self.app.save_dir / "human.json"
        self.assertTrue(self.save_and_wait(manual))
        for operation in ("reset", "load", "new"):
            with self.subTest(operation=operation):
                path = self.app.save_dir / f"cancel-{operation}.json"
                self.end_turn()
                old_generation = self.app._generation
                self.app._applying_action = True
                try:
                    self.assertTrue(self.app.request_save(path))
                    ticket = self.root._io_coordinator.jobs[-1].ticket
                    if operation == "reset":
                        self.app.reset_game(64)
                    elif operation == "load":
                        self.assertTrue(self.load_and_wait(manual))
                    else:
                        self.app.new_game_dialog()
                        self.app._setup_dialog.focus_force()
                        self.root.update()
                        self.app._setup_dialog.event_generate("<Escape>")
                        self.app.reset_game(100)
                finally:
                    self.app._applying_action = False
                self.app._plan_ai_step(old_generation)
                self.app._run_ai_step(deque(), old_generation)
                self.pump(.06)
                self.assertFalse(path.exists())
                self.assertEqual(ticket.status, "cancelled")
                self.assertTrue(ticket.error)
                self.assertEqual(len(self.app._pending_saves), 0)

    def test_autosave_ring_continue_falls_back_from_corruption(self):
        self.app.reset_game(64, factions=[game.Faction(1, "Первый", "human"),
                                          game.Faction(2, "Второй", "human")])
        for _ in range(5):
            self.end_turn()
        paths = self.app._autosaves.paths
        self.assertEqual(sum(path.exists() for path in paths), 3)
        latest = self.app._autosaves.load_latest()
        self.assertEqual(latest.state.turn_number, 6)
        newest_path = self.app._autosaves.last_loaded_path
        newest_path.write_text("{broken", encoding="utf-8")
        self.assertTrue(self.continue_and_wait())
        self.assertEqual(self.app.state.turn_number, 5)
        self.assertIn("Повреждённые", self.app.save_status.get())
        if self.app.handoff_active:
            self.app.ready_handoff()
        self.assertEqual(str(self.app.file_menu.entrycget(2, "state")), "normal")
        self.app.new_game_dialog()
        frame = self.app._setup_dialog.winfo_children()[0]
        buttons = frame.winfo_children()[-1].winfo_children()
        continuation = [button for button in buttons if button.cget("text") == "Продолжить"]
        self.assertEqual(len(continuation), 1)
        continuation[0].invoke()
        self.wait_loading()
        self.assertIsNone(self.app._setup_dialog)
        self.assertEqual(self.app.state.turn_number, 5)
        for path in paths:
            path.write_text("invalid", encoding="utf-8")
        before = self.app.state
        self.app._refresh_continue()
        self.assertFalse(self.continue_and_wait())
        self.assertFalse(self.app._continue_available)
        self.assertIs(self.app.state, before)

    def test_corrupt_load_and_failed_save_leave_live_game_untouched(self):
        from strategy import io_ui_adapter
        path = self.app.save_dir / "corrupt.json"
        path.write_text("{broken", encoding="utf-8")
        prior_file = path.read_bytes()
        before, generation = self.app.state, self.app._generation
        gold = self.app.gold
        self.assertFalse(self.load_and_wait(path))
        self.assertIs(self.app.state, before)
        self.assertEqual(self.app._generation, generation)
        self.assertEqual(self.app.gold, gold)
        self.assertIn("Загрузка отменена", self.app.save_status.get())
        with patch.object(io_ui_adapter, "save_game", side_effect=OSError("test write failure")):
            self.assertFalse(self.save_and_wait(path))
        self.assertIs(self.app.state, before)
        self.assertEqual(path.read_bytes(), prior_file)
        self.assertIn("test write failure", self.app.save_status.get())

    def test_loading_bot_phase_resumes_without_repeating_income(self):
        self.end_turn()
        bot_save = self.app._autosaves.load_latest()
        path = self.app._autosaves.last_loaded_path
        self.assertEqual(bot_save.phase, "bot")
        # Waiting for background I/O may already let the natural AI spend on
        # its first command. Loading restores the checkpoint, not that future.
        gold, count = bot_save.state.factions[game.AI].gold, len(bot_save.state.events)
        rng = bot_save.state.rng_ai.getstate()
        old_generation = self.app._generation
        for _ in range(2):
            with patch.object(self.app, "_begin_actor"):
                self.assertTrue(self.load_and_wait(path))
            self.assertEqual(self.app.ai_gold, gold)
            self.assertEqual(len(self.app.state.events), count)
            self.assertEqual(self.app.state.turn_number, 2)
            self.assertEqual(self.app.state.rng_ai.getstate(), rng)
        self.app._begin_actor()
        timer = self.app._ai_after
        self.app._plan_ai_step(old_generation)
        self.assertEqual(self.app._ai_after, timer)
        deadline = time.monotonic() + 4
        while self.app.ai_busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertFalse(self.app.ai_busy)
        self.assertEqual(self.app.gold, 7)
        self.assertEqual(self.app.state.turn_number, 3)
        self.assertLessEqual(self.app.ai_gold, gold)

    def test_file_dialog_return_cannot_save_a_replaced_game(self):
        path = self.app.save_dir / "replaced.json"
        def choose():
            self.app.reset_game(64)
            return str(path)
        with patch.object(self.app, "_select_save_path", side_effect=choose):
            self.assertFalse(self.app.request_save())
        self.assertFalse(path.exists())
        self.assertIn("партия изменилась", self.app.save_status.get())

    def test_pending_save_waits_for_orders_boundary_hook(self):
        path = self.app.save_dir / "orders.json"
        self.app._orders_busy = True
        self.app._applying_action = True  # Inside one atomic route step.
        try:
            self.assertTrue(self.app.request_save(path))
            self.app._flush_pending_saves()
            self.pump(.02)
            self.assertFalse(path.exists())
            self.app._applying_action = False
            self.app._orders_busy = False
            self.app._flush_pending_saves()
            self.wait_autosave()
            self.assertTrue(path.exists())
            self.assertEqual(saves.load_game(path).state.turn_number, self.app.state.turn_number)
        finally:
            self.app._applying_action = self.app._orders_busy = False

    def route_fixture(self):
        board = self.plain_board(64)
        for cell, power in (((10, 10), 8), ((10, 11), 4), ((10, 12), 2)):
            board.set_owner(*cell, game.PLAYER)
            board.set_power(*cell, power)
        self.app.camera.center_on(11, 10)
        self.app.request_render("view", "world")
        self.root.update_idletasks()
        return board

    def wait_orders(self):
        deadline = time.monotonic() + 3
        while self.app._orders_busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertFalse(self.app._orders_busy)

    def test_partial_one_all_transfer_and_confirmed_attack_forecast(self):
        for mode, value, expected in (("one", "1", (7, 5)), ("part", "3", (5, 7)),
                                      ("all", "1", (1, 11))):
            board = self.route_fixture()
            self.app.panels.amount_mode.set(mode)
            self.app.panels.amount_value.set(value)
            self.click(10, 10)
            self.click(10, 11, button=3)
            self.assertEqual((board.power[10][10], board.power[10][11]), expected)
        board = self.route_fixture()
        board.set_owner(10, 11, game.AI)
        board.set_power(10, 11, 2)
        self.app.panels.amount_mode.set("part")
        self.app.panels.amount_value.set("5")
        self.app.selected = (10, 10)
        self.app.selected_cells = {(10, 10)}
        seen = []
        def decline(title, message, **_kwargs):
            seen.append(message)
            self.assertIsNotNone(self.app._attack_preview)
            self.assertTrue(any(self.app.canvas.itemcget(item, "state") == "normal"
                                for item in self.app.renderer.order_lines))
            return False
        with patch.object(game.messagebox, "askyesno", side_effect=decline):
            self.click(10, 11)
        self.assertEqual((board.power[10][10], board.power[10][11]), (8, 2))
        self.assertIn("5", seen[0])
        self.assertIsNone(self.app._attack_preview)
        with patch.object(game.messagebox, "askyesno", return_value=True) as confirm:
            self.click(10, 11)
            self.assertEqual(confirm.call_count, 1)
        self.assertEqual((board.owner[10][11], board.power[10][10], board.power[10][11]),
                         (game.PLAYER, 3, 3))

    def test_far_right_click_route_fixed_amount_arrows_and_cancel(self):
        board = self.route_fixture()
        self.app.panels.amount_mode.set("part")
        self.app.panels.amount_value.set("5")
        self.click(10, 10)
        self.click(10, 12, button=3)
        self.assertTrue(self.app._orders_busy)
        self.assertEqual(str(self.app.end_turn_btn.cget("state")), "disabled")
        self.root.update_idletasks()
        line = self.app.renderer.order_lines[0]
        self.assertEqual(self.app.canvas.coords(line)[:2],
                         list(self.app.cell_to_screen(10, 10, center=True)))
        self.app.camera.pan(31, 23)
        self.app.camera.zoom_at(300, 180, 1.15)
        self.app.request_render("view")
        self.root.update_idletasks()
        self.assertEqual(self.app.canvas.coords(line)[:2],
                         list(self.app.cell_to_screen(10, 10, center=True)))
        self.app._cancel_after("_orders_after")
        self.app._orders_tick(self.app._generation, self.app.state)
        self.assertEqual((board.power[10][10], board.power[10][11], board.power[10][12]), (3, 9, 2))
        self.app.cancel_orders()
        self.pump(.12)
        self.assertEqual((board.power[10][10], board.power[10][11], board.power[10][12]), (3, 9, 2))
        self.assertEqual(self.app.canvas.itemcget(line, "state"), "hidden")
        self.assertEqual(str(self.app.end_turn_btn.cget("state")), "normal")
        self.app.issue_route((10, 11), (10, 12), amount=5)
        self.assertEqual((board.power[10][10], board.power[10][11], board.power[10][12]), (3, 4, 7))

    def test_ctrl_group_partial_failures_crossing_routes_conserve_troops(self):
        board = self.route_fixture()
        board.set_power(10, 12, 8)
        for cell, power in (((11, 11), 2), ((12, 11), 1)):
            board.set_owner(*cell, game.PLAYER)
            board.set_power(*cell, power)
        self.app.request_render("world")
        self.root.update_idletasks()
        total = sum(map(sum, board.power))
        for cell in ((10, 10), (10, 12), (12, 11)):
            self.click(*cell, modifiers=0x4)
        self.assertEqual(len(self.app.selected_cells), 3)
        self.assertTrue(self.app.save_selected_group("front").ok)
        self.app.panels.amount_mode.set("part")
        self.app.panels.amount_value.set("5")
        self.app.choose_group_target("front")
        self.click(11, 11)
        self.assertEqual(len(self.app.orders.active), 2)
        self.assertIn("1 отклонено", self.app.status_lbl.cget("text"))
        self.wait_orders()
        self.assertEqual(sum(map(sum, board.power)), total)
        self.assertEqual((board.power[10][10], board.power[10][11], board.power[10][12],
                          board.power[11][11], board.power[12][11]), (3, 4, 3, 12, 1))

    def test_save_after_route_step_load_resumes_fixed_amount_without_income(self):
        board = self.route_fixture()
        path = self.app.save_dir / "mid-route.json"
        self.app.issue_route((10, 10), (10, 12), amount=5)
        self.app.request_save(path)
        self.assertFalse(path.exists())
        self.app._cancel_after("_orders_after")
        self.app._orders_tick(self.app._generation, self.app.state)
        self.app._cancel_after("_orders_after")
        self.wait_autosave()
        self.assertTrue(path.exists(), self.app.save_status.get())
        loaded = saves.load_game(path)
        self.assertEqual(loaded.phase, "orders")
        self.assertEqual(loaded.state.orders[-1]["index"], 1)
        self.assertEqual(loaded.state.orders[-1]["amount"], 5)
        self.app.cancel_orders()
        self.assertTrue(self.load_and_wait(path))
        self.assertTrue(self.app._orders_busy or self.app.state.orders[-1]["status"] == "done")
        gold = self.app.gold
        self.wait_orders()
        self.assertEqual(self.app.gold, gold)
        self.assertEqual((self.app.board.power[10][10], self.app.board.power[10][11],
                          self.app.board.power[10][12]), (3, 4, 7))
        self.assertEqual(self.app.state.turn_number, 1)

    def test_rally_ui_routes_only_new_recruit_and_can_cancel(self):
        board = self.route_fixture()
        self.assertTrue(self.app.choose_rally((10, 10)))
        self.click(10, 12)
        self.assertEqual(self.app.state.rallies[game.PLAYER][(10, 10)], (10, 12))
        self.app.select_source((10, 10))
        self.click(10, 10)
        self.assertTrue(self.app._orders_busy)
        self.assertEqual(self.app.orders.active[0]["amount"], 1)
        self.wait_orders()
        self.assertEqual((board.power[10][10], board.power[10][11], board.power[10][12]), (8, 4, 3))
        self.app.cancel_rally((10, 10))
        self.assertNotIn((10, 10), self.app.state.rallies[game.PLAYER])
        self.click(10, 10)
        self.assertFalse(self.app._orders_busy)
        self.assertEqual(board.power[10][10], 9)

    def test_bookmarks_original_lost_base_and_saved_previous_view(self):
        self.app.board.set_owner(10, 10, game.PLAYER)
        self.app.board.set_power(10, 10, 5)
        self.app.board.set_owner(0, 0, game.NEUTRAL)
        self.app.board.set_power(0, 0, 0)
        self.app.camera.x, self.app.camera.y, self.app.camera.zoom = 40, 40, .8
        self.app.save_bookmark()
        self.app.focus_cell((20, 20))
        self.assertTrue(self.app.jump_bookmark("previous"))
        self.assertEqual(self.app.camera.x, 40)
        self.assertTrue(self.app.jump_bookmark("base"))
        self.assertEqual((self.app.camera.x, self.app.camera.y), (0, 0))
        path = self.app.save_dir / "bookmarks.json"
        self.assertTrue(self.save_and_wait(path))
        self.app.reset_game(64)
        self.assertTrue(self.load_and_wait(path))
        self.assertTrue(self.app.jump_bookmark("user"))
        self.assertEqual((self.app.camera.x, self.app.camera.y, self.app.camera.zoom), (40, 40, .8))
        self.app.selected = (10, 10)
        self.assertTrue(self.app.jump_bookmark("army"))
        self.assertEqual(self.app.state.factions[game.PLAYER].start, (0, 0))

    def test_map_layers_change_visible_and_overview_without_world_mutation(self):
        board = self.center_fixture()
        board.terrain[30][31] = game.MINE
        board.set_owner(30, 31, game.AI)
        board.set_power(30, 31, 5)
        board.rebuild_statistics()
        self.app.request_render("view", "world")
        self.root.update_idletasks()
        revision = board.world_revision
        self.app.set_layer("owners", False)
        self.app.set_layer("resources", False)
        self.app.set_layer("threats", True)
        self.root.update_idletasks()
        rect, icon, _ = self.app.renderer.tiles[(30, 31)]
        self.assertEqual(self.app.canvas.itemcget(rect, "fill"), game.COLORS[game.NEUTRAL])
        self.assertEqual(self.app.canvas.itemcget(icon, "state"), "hidden")
        self.assertEqual(self.app.canvas.itemcget(rect, "outline"), "#fb923c")
        self.assertEqual(board.world_revision, revision)
        refreshes = self.app.panels.refresh_count
        self.app._set_hover((30, 32))
        self.root.update_idletasks()
        self.assertEqual(self.app.panels.refresh_count, refreshes)
        self.app.camera.zoom = game.MIN_ZOOM
        self.app.camera.clamp()
        self.app.request_render("view")
        self.root.update_idletasks()
        self.assertEqual(self.app.renderer.mode, "overview")
        self.assertEqual(self.app.renderer.raster.rows[30][31], bytes.fromhex("c66d3f"))
        self.assertEqual(board.world_revision, revision)

    def test_victory_during_other_route_keeps_finished_phase_and_final_save(self):
        board = self.route_fixture()
        board.set_owner(63, 63, game.NEUTRAL)
        board.set_power(63, 63, 0)
        board.set_owner(20, 20, game.PLAYER)
        board.set_power(20, 20, 5)
        board.set_owner(20, 21, game.AI)
        board.set_power(20, 21, 1)
        self.app.issue_route((10, 10), (10, 12), 5)
        generation, state = self.app._generation, self.app.state
        self.assertTrue(self.app._orders_busy)
        self.assertTrue(self.app.confirm_attack((20, 20), (20, 21)).ok)
        self.assertTrue(self.app.game_over)
        self.assertEqual(self.app.state.phase, "finished")
        self.app._orders_tick(generation, state)
        self.app.cancel_orders()
        self.pump(.12)
        self.assertEqual(self.app.state.phase, "finished")
        self.assertFalse(self.app._orders_busy)
        self.assertEqual(str(self.app.end_turn_btn.cget("state")), "disabled")
        path = self.app.save_dir / "victory.json"
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.assertEqual(saves.load_game(path).phase, "finished")

    def test_orders_camera_responsive_and_stale_step_cannot_touch_new_game(self):
        board = self.route_fixture()
        for column in range(13, 19):
            board.set_owner(10, column, game.PLAYER)
            board.set_power(10, column, 1)
        self.app.issue_route((10, 10), (10, 18), 5)
        self.app.canvas.focus_force()
        before = self.app.camera.x
        self.key_event(self.app.canvas, "d")
        self.root.after(30, lambda: self.key_event(self.app.canvas, "d", release=True))
        self.pump(.04)
        self.assertGreater(self.app.camera.x, before)
        self.assertTrue(self.app._orders_busy)
        generation, state = self.app._generation, self.app.state
        self.route_fixture()
        self.app.issue_route((10, 10), (10, 12), 5)
        timer = self.app._orders_after
        self.app._orders_tick(generation, state)
        self.assertEqual(self.app._orders_after, timer)
        self.assertEqual(self.app.board.power[10][10], 8)

    def test_notification_click_uses_frozen_permitted_location_only(self):
        from strategy.events import EventView, GameEvent
        self.app.state.events.append(GameEvent(
            "attack", game.AI, (50, 50), {"defender": game.PLAYER},
            {game.PLAYER: EventView("attack", game.AI, None, {"defender": game.PLAYER})}))
        self.app.state.touch()
        panel = self.app.panels
        panel._ensure_window()
        panel.window.withdraw()
        panel._render_notifications()
        self.assertIsNone(panel._notices[0].cell)
        self.app.camera.center_on(45, 45)
        before = (self.app.camera.x, self.app.camera.y)
        panel.notice_tree.selection_set("0")
        panel._focus_notice()
        self.assertEqual((self.app.camera.x, self.app.camera.y), before)
        self.app.state.emit("order_done", game.PLAYER, (10, 12))
        panel._render_notifications()
        self.assertEqual(panel._notices[0].cell, (10, 12))
        panel.notice_tree.selection_set("0")
        panel._focus_notice()
        self.assertEqual(self.app.screen_to_cell(self.app.camera.width / 2,
                                                 self.app.camera.height / 2), (10, 12))

    def test_thousand_orders_yield_to_gui_and_conserve_troops(self):
        board = self.route_fixture()
        board.set_power(10, 10, 2001)
        board.set_power(10, 11, 1)
        board.set_power(10, 12, 1)
        total = sum(map(sum, board.power))
        for _ in range(1000):
            self.assertTrue(self.app.orders.queue_route(game.PLAYER, (10, 10), (10, 12), 1).ok)
        markers, timed_out = [], []
        def marker():
            markers.append(time.monotonic())
            if self.app._orders_busy:
                self.root.after(5, marker)
        def timeout():
            timed_out.append(True)
            self.app.cancel_orders()
        self.app._start_orders()
        self.app.draw()
        self.root.after(5, marker)
        timeout_id = self.root.after(15000, timeout)
        started = time.monotonic()
        while self.app._orders_busy and not timed_out:
            self.root.update()
            time.sleep(.002)
        self.root.after_cancel(timeout_id)
        elapsed = time.monotonic() - started
        self.assertFalse(timed_out)
        self.assertEqual(sum(map(sum, board.power)), total)
        self.assertEqual((board.power[10][10], board.power[10][11], board.power[10][12]), (1001, 1, 1001))
        self.assertGreater(len(markers), 5)
        gaps = [b - a for a, b in zip(markers, markers[1:])]
        self.assertLess(max(gaps), .7)
        self.assertLessEqual(len(self.app.renderer.order_lines), self.app.renderer.MAX_ORDER_LINES)
        print(f"\n1000 routes: {elapsed:.3f}s; maximum GUI heartbeat gap {max(gaps):.3f}s")

    def test_human_viewer_keeps_economy_hud_and_base_during_bot_turn(self):
        self.app.gold, self.app.ai_gold = 11, 987654
        panel = self.app.panels
        panel._ensure_window()
        panel.window.attributes("-alpha", 0)
        panel.show_economy()
        self.end_turn()
        self.root.update_idletasks()
        self.assertEqual(self.app.actor, game.AI)
        self.assertEqual(self.app.viewer_id, game.PLAYER)
        self.assertEqual(panel.viewer, game.PLAYER)
        self.assertEqual(panel.cache.economy(self.app.state, panel.viewer).gold, 11)
        self.assertIn("11", self.app.gold_lbl.cget("text"))
        self.assertNotIn("987655", panel.economy_text.get())
        self.assertNotIn("987655", self.app.gold_lbl.cget("text"))
        self.app.camera.center_on(90, 90)
        self.app.jump_bookmark("base")
        self.assertEqual((self.app.camera.x, self.app.camera.y), (0, 0))
        self.app.focus_player()
        self.assertEqual((self.app.camera.x, self.app.camera.y), (0, 0))

    def end_turn(self):
        """Inspect the paid incoming boundary before allowing bot commands.

        These ordinary flow fixtures control scheduling, not rules/work. The
        explicit async tests use raw end_turn and verify gameplay during writes.
        """
        with patch.object(self.app, "_schedule_plan_step"), patch.object(self.app, "_schedule_ai_run"):
            self.app.end_turn()
            self.wait_autosave()
        if self.app.handoff_active:
            self.app.ready_handoff()
        elif self.app.ai_busy:
            if self.app._planner is not None:
                self.app._schedule_plan_step()
            else:
                self.app._resume_bot()

    def acknowledge_loaded_view(self):
        self.assertTrue(self.app.handoff_active)
        state = self.app.state
        before = (state.current_index, state.turn_number, state.round_number, state.phase,
                  {who: faction.gold for who, faction in state.factions.items()},
                  state.rng_ai.getstate(), copy.deepcopy(state.orders), copy.deepcopy(state.ai_memory))
        self.app.ready_handoff()
        self.assertFalse(self.app.handoff_active)
        self.assertEqual((state.current_index, state.turn_number, state.round_number, state.phase,
                          {who: faction.gold for who, faction in state.factions.items()},
                          state.rng_ai.getstate(), state.orders, state.ai_memory), before)

    def wait_autosave(self, timeout=15):
        owner = self.app.application or self.root
        service = getattr(owner, "_io_coordinator", None)
        self.wait_until(lambda: service is None or not service.jobs and service.active is None,
                        timeout, "Не завершена запись принятого снимка")
        self.assertFalse(self.app.saving_active)

    def wait_ai_turn(self, timeout=8):
        deadline = time.monotonic() + timeout
        while self.app.ai_busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertFalse(self.app.ai_busy)

    def old_rules_bot_fixture(self, size, *, gold, owned, enemies,
                              personality="economist", fog=False, pillage_loot=0):
        """Exact plain old-rules positions, without generation or initial salary."""
        settings = game.GameSettings(map_size=size, seed="old-rules-ui-repro",
                                     mountain_density=0, mine_density=0, ruin_density=0,
                                     forest_density=0, swamp_density=0, river_density=0,
                                     rules_version=1, supply_enabled=False, upkeep_enabled=False,
                                     start_mode="single", fog_enabled=fog,
                                     pillage_loot=pillage_loot,
                                     ai_work_budget=50000, display_speed="fast", sound_enabled=False)
        board = game.BoardModel(settings=settings, faction_ids=(0, "bot"))
        for owner, cells in ((0, enemies), ("bot", owned)):
            for cell, power in cells.items():
                board.set_owner(*cell, owner)
                board.set_power(*cell, power)
        board.starts = {0: next(iter(enemies)), "bot": next(iter(owned))}
        board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
        factions = [game.Faction(0, "Человек", "human", gold=7, start=board.starts[0]),
                    game.Faction("bot", "ИИ", "bot", gold=gold, difficulty="tactician",
                                 personality=personality, start=board.starts["bot"])]
        state = game.GameState(board, factions=factions, current_index=1,
                               rng_ai=random.Random(17))
        from strategy.statistics import ensure_stats
        ensure_stats(state)
        self.app.autosave_enabled = False
        return state

    def test_bot_replans_newly_discovered_expansion_in_same_own_turn(self):
        state = self.old_rules_bot_fixture(32, gold=90, owned={(3, 3): 3},
                                          enemies={(31, 31): 3}, fog=True)
        accepted = []
        real_accept = ai_module.accept_plan

        def accept(current, plan):
            result = real_accept(current, plan)
            if result:
                accepted.append((current.current_actor, current.turn_number, plan.work_done))
            return result

        with patch.object(ai_module, "accept_plan", side_effect=accept):
            self.assertTrue(self.app._install_loaded(saves.LoadedGame(state, {"viewer_id": 0})))
            self.wait_ai_turn()
        self.assertGreaterEqual(len(accepted), 2, "Newly explored land needs a fresh same-turn snapshot")
        self.assertTrue(all(actor == "bot" and turn == 1 for actor, turn, _ in accepted))
        self.assertEqual(self.app.board.count_cells("bot"), 31)
        self.assertEqual(sum(event.kind == "capture" and event.actor == "bot"
                             for event in state.events), 30)
        self.assertEqual((state.current_actor, state.turn_number, state.factions[0].gold), (0, 2, 8))
        self.assertEqual(state.factions["bot"].gold, 0)
        self.assertLessEqual(sum(work for _, _, work in accepted), state.settings.ai_work_budget)
        self.assertIsNone(self.app._ai_after)

    def test_bot_concentrates_two_routes_then_attacks_without_gold(self):
        state = self.old_rules_bot_fixture(12, gold=0,
                                          owned={(3, 1): 3, (3, 2): 3, (3, 3): 3},
                                          enemies={(3, 4): 5, (11, 11): 3},
                                          personality="aggressor")
        commands, combats, markers, marker_after = [], [], [time.monotonic()], [None]
        real_execute = ui_module.execute_command

        def execute(current, command, **kwargs):
            result = real_execute(current, command, **kwargs)
            commands.append((command.kind, command.source, command.target,
                             getattr(command, "amount", None), result.ok))
            if command.kind == "attack" and result.combat is not None:
                combat = result.combat
                combats.append((combat.attacker_before, combat.committed,
                                combat.defender_before, combat.captured))
            return result

        def marker():
            markers.append(time.monotonic())
            if self.app.ai_busy:
                marker_after[0] = self.root.after(5, marker)

        try:
            with patch.object(ui_module, "execute_command", side_effect=execute):
                self.assertTrue(self.app._install_loaded(saves.LoadedGame(state, {"viewer_id": 0})))
                marker()
                self.wait_ai_turn()
        finally:
            if marker_after[0] is not None:
                self.root.after_cancel(marker_after[0])
        self.assertTrue(all(command[-1] for command in commands), commands)
        self.assertGreaterEqual(sum(command[0] == "route" for command in commands), 2, commands)
        self.assertTrue(any(kind == "attack" and target == (3, 4)
                            for kind, _, target, _, _ in commands), commands)
        attack_index = next(i for i, command in enumerate(commands) if command[0] == "attack")
        self.assertGreaterEqual(sum(command[0] == "route" for command in commands[:attack_index]), 2, commands)
        self.assertEqual(combats[0], (7, 6, 5, True))
        self.assertFalse(any(command[0] == "recruit" for command in commands[:attack_index]))
        self.assertEqual(self.app.board.owner[3][4], "bot")
        self.assertEqual([self.app.board.power[3][column] for column in range(1, 5)], [1, 1, 1, 1])
        self.assertEqual((state.current_actor, state.turn_number, state.factions["bot"].gold), (0, 2, 0))
        self.assertFalse(self.app.orders.active)
        self.assertGreater(len(markers), 2)
        self.assertLess(max(b - a for a, b in zip(markers, markers[1:])), .5)

    def test_bot_spends_only_legitimate_pillage_income_after_concentration(self):
        state = self.old_rules_bot_fixture(12, gold=0,
                                          owned={(3, 1): 3, (3, 2): 3, (3, 3): 3},
                                          enemies={(3, 4): 5, (11, 11): 3},
                                          personality="aggressor", pillage_loot=5)
        self.assertTrue(self.app._install_loaded(saves.LoadedGame(state, {"viewer_id": 0})))
        self.wait_ai_turn()
        self.assertEqual(self.app.board.owner[3][4], "bot")
        rewards = [event for event in state.events if event.actor == "bot" and event.kind == "reward"]
        self.assertEqual([(event.payload["reward_kind"], event.payload["amount"]) for event in rewards],
                         [("pillage", 5)])
        self.assertEqual(sum(event.kind == "capture" and event.actor == "bot" for event in state.events), 1)
        self.assertEqual(state.factions["bot"].gold, 2)
        self.assertFalse(any(event.kind == "recruit" and event.actor == "bot" for event in state.events))

    def test_bot_midturn_checkpoint_keeps_remaining_work_queue_and_rng(self):
        state = self.old_rules_bot_fixture(32, gold=90, owned={(3, 3): 3},
                                          enemies={(31, 31): 3}, fog=True)
        # Stop on the accepted-queue boundary, before its first command. This
        # is the data boundary a future pause UI will save, not a finished turn.
        with patch.object(self.app, "_schedule_ai_run"):
            self.assertTrue(self.app._install_loaded(saves.LoadedGame(state, {"viewer_id": 0})))
            deadline = time.monotonic() + 4
            while "pending_plan" not in state.ai_memory.get("bot", {}) and time.monotonic() < deadline:
                self.root.update()
                time.sleep(.002)
        self.app._cancel_after("_ai_after")
        context = state.ai_memory["bot"]["turn_context"]
        self.assertGreater(context["spent"], 0)
        self.assertLess(context["remaining"], context["initial"])
        self.assertEqual(context["spent"] + context["remaining"], context["initial"])
        self.assertEqual(state.ai_memory["bot"]["pending_plan"]["cursor"], 0)
        remaining, rng = context["remaining"], state.rng_ai.getstate()
        path = self.app.save_dir / "bot-ownturn-checkpoint.json"
        saves.save_game(path, state, self.app._presentation())
        loaded = saves.load_game(path).state
        self.assertEqual(loaded.ai_memory["bot"]["turn_context"]["remaining"], remaining)
        self.assertEqual(loaded.ai_memory["bot"]["pending_plan"]["cursor"], 0)
        self.assertEqual(loaded.rng_ai.getstate(), rng)

        self.app._resume_bot()
        self.wait_ai_turn()
        uninterrupted = saves.dumps_game(self.app.state)
        with patch.object(self.app, "_schedule_ai_run"):
            self.assertTrue(self.load_and_wait(path))
        self.assertEqual(self.app.state.ai_memory["bot"]["turn_context"]["remaining"], remaining)
        self.assertEqual(self.app.state.rng_ai.getstate(), rng)
        self.assertEqual((self.app.actor, self.app.state.turn_number,
                          self.app.state.factions["bot"].gold), ("bot", 1, 90))
        self.app._resume_bot()
        self.wait_ai_turn()
        self.assertEqual(saves.dumps_game(self.app.state), uninterrupted)

    def test_discarded_planner_work_is_not_refunded_or_committed_to_rng(self):
        state = self.old_rules_bot_fixture(32, gold=90, owned={(3, 3): 3},
                                          enemies={(31, 31): 3}, fog=True)
        self.assertTrue(self.app._install_loaded(saves.LoadedGame(state, {"viewer_id": 0})))
        generation, token, serial = self.app._generation, self.app._ai_turn_token, self.app._planning_serial
        rng = state.rng_ai.getstate()
        for _ in range(50):
            self.app._cancel_after("_ai_after")
            self.app._plan_ai_step(generation, token, serial)
            if state.ai_memory["bot"]["turn_context"]["spent"]:
                break
        context = state.ai_memory["bot"]["turn_context"]
        spent, remaining = context["spent"], context["remaining"]
        self.assertGreater(spent, 0)
        self.assertIsNotNone(self.app._planner)
        state.touch()  # A log/cursor-style revision change is not new intelligence.
        self.app._cancel_after("_ai_after")
        self.app._plan_ai_step(generation, token, serial)
        self.assertGreater(self.app._planning_serial, serial)
        self.assertGreaterEqual(context["spent"], spent)
        self.assertLessEqual(context["remaining"], remaining)
        self.assertEqual(context["spent"] + context["remaining"], context["initial"])
        self.assertEqual(state.rng_ai.getstate(), rng)
        self.app.reset_game(64)
        self.app._plan_ai_step(generation, token, serial)
        self.assertFalse(self.app.ai_busy)
        self.assertEqual(state.rng_ai.getstate(), rng)

    def test_bot_boundary_save_blocks_plan_command_and_order_callbacks(self):
        state = self.old_rules_bot_fixture(32, gold=90, owned={(3, 3): 3},
                                          enemies={(31, 31): 3}, fog=True)
        with patch.object(self.app, "_schedule_ai_run"):
            self.assertTrue(self.app._install_loaded(saves.LoadedGame(state, {"viewer_id": 0})))
            deadline = time.monotonic() + 4
            while "pending_plan" not in state.ai_memory.get("bot", {}) and time.monotonic() < deadline:
                self.root.update()
                time.sleep(.002)
        self.app._cancel_after("_ai_after")
        self.assertIn("pending_plan", state.ai_memory["bot"])
        self.app.autosave_enabled = True
        capture_release, started, release = threading.Event(), threading.Event(), threading.Event()
        frozen, resumptions, captured = [], [], []
        real_save, real_begin = self.app._autosaves.save, self.app._begin_actor

        def delayed(current, presentation):
            captured.append(current)
            frozen.append(saves.dumps_game(current, presentation))
            started.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release its own save worker")
            frozen.append(saves.dumps_game(current, presentation))
            return real_save(current, presentation)

        def begin():
            resumptions.append((self.app.actor, self.app.state.turn_number))
            real_begin()

        try:
            with patch.object(self.app._autosaves, "save", side_effect=delayed), \
                    patch.object(self.app, "_begin_actor", side_effect=begin), self.gate_capture(capture_release):
                self.assertTrue(self.app._save_autosave())
                self.wait_until(lambda: self.app._io_capture_active, 2, "Capture did not begin")
                before = saves.dumps_game(state)
                self.app._plan_ai_step(self.app._generation)
                self.app._cancel_after("_ai_after")
                self.app._run_ai_step(generation=self.app._generation)
                self.app._cancel_after("_ai_after")
                self.app._orders_tick(self.app._generation, state)
                self.app._run_ai_step(generation=self.app._generation)
                self.pump(.04)
                self.assertEqual(saves.dumps_game(state), before)
                capture_release.set()
                self.wait_until(started.is_set, 2, "Detached save worker did not start")
                self.assertFalse(self.app.saving_active)
                self.assertIsNot(captured[0], state)
                # Unlike capture, a detached write must allow the bot to finish.
                self.wait_ai_turn()
                self.assertNotEqual(saves.dumps_game(state), before)
                self.assertEqual((self.app.actor, state.turn_number), (0, 2))
                self.assertEqual(sum(event.kind == "capture" and event.actor == "bot"
                                     for event in state.events), 30)
                release.set()
                self.wait_autosave()
        finally:
            capture_release.set()
            release.set()
        self.assertGreaterEqual(len(frozen), 2)
        self.assertTrue(all(frozen[i] == frozen[i + 1] for i in range(0, len(frozen), 2)))
        self.assertEqual(resumptions.count(("bot", 1)), 1)
        self.assertEqual(len(resumptions), len(set(resumptions)))

    def test_normal_and_fast_display_produce_identical_world_rng_and_events(self):
        snapshots = []
        self.app.autosave_enabled = False
        for speed in ("normal", "fast"):
            settings = game.GameSettings(map_size=64, seed="display-does-not-play",
                                          display_speed=speed, sound_enabled=False)
            self.app.reset_game(settings=settings, factions=[
                game.Faction(1, "Человек", "human"), game.Faction(2, "Тактик", "bot",
                                                               difficulty="tactician", personality="economist")])
            self.app.ai_gold = 12
            self.end_turn()
            self.wait_ai_turn()
            state = self.app.state
            snapshots.append((copy.deepcopy(state.board.owner), copy.deepcopy(state.board.power),
                              {key: faction.gold for key, faction in state.factions.items()},
                              state.turn_number, state.round_number, state.revision,
                              state.phase, state.board.world_revision, state.rng_ai.getstate(),
                              list(state.events), copy.deepcopy(state.ai_memory),
                              {key: copy.deepcopy(value) for key, value in state.stats.items()
                               if key not in {"game_id", "recorded"}}))
        self.assertEqual(snapshots[0], snapshots[1])

    def test_display_toggle_and_muted_offcamera_effects_do_not_change_rng(self):
        rng, revision = self.app.state.rng_ai.getstate(), self.app.state.revision
        self.app.set_display_options(speed="fast", sound=False)
        self.assertEqual(self.app.state.rng_ai.getstate(), rng)
        self.assertEqual(self.app.state.revision, revision)
        self.assertEqual(self.app.state.settings, self.app.board.settings)
        self.assertEqual(self.app.state.settings, self.app.rules.settings)
        with patch.object(ui_module, "play_sound") as sound:
            result = self.app._apply_action(game.Action("recruit", game.PLAYER, target=(0, 0)))
            self.assertTrue(result.ok)
            sound.assert_not_called()
        self.app.set_display_options(speed="normal", sound=False)
        before = len(self.app.canvas.find_all())
        with patch.object(self.app.canvas, "create_text", wraps=self.app.canvas.create_text) as create:
            for _ in range(1000):
                self.app.add_float_text(99, 99, "+1")
            create.assert_not_called()
        self.assertEqual(len(self.app.canvas.find_all()), before)
        self.assertLessEqual(len(self.app.float_texts), 40)
        self.assertGreaterEqual(self.app._collapsed_events, 1000)
        self.app.set_display_options(speed="accelerated", sound=False)
        path = self.app.save_dir / "display.json"
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.assertTrue(self.load_and_wait(path))
        self.assertEqual(self.app.state.settings.display_speed, "accelerated")
        self.assertFalse(self.app.state.settings.sound_enabled)
        self.assertEqual(self.app._speed_var.get(), "accelerated")
        self.assertFalse(self.app._sound_var.get())

    def test_bot_setup_difficulty_and_personality_are_independent(self):
        self.app.new_game_dialog()
        self.app._setup_vars["count"].set(3)
        self.app._setup_vars["slots"][1][1].set("ИИ")
        self.app._setup_vars["slots"][2][1].set("ИИ")
        self.app._setup_vars["traits"][1][0].set("Новичок")
        self.app._setup_vars["traits"][1][1].set("Агрессор")
        self.app._setup_vars["traits"][2][0].set("Тактик")
        self.app._setup_vars["traits"][2][1].set("Защитник")
        frame = self.app._setup_dialog.winfo_children()[0]
        frame.winfo_children()[-1].winfo_children()[0].invoke()
        self.assertEqual((self.app.state.factions[2].difficulty, self.app.state.factions[2].personality),
                         ("novice", "aggressor"))
        self.assertEqual((self.app.state.factions[3].difficulty, self.app.state.factions[3].personality),
                         ("tactician", "defender"))
        self.assertFalse(self.app.ai_busy)

    def test_zero_legal_bot_actions_finish_once(self):
        last = self.app.board.size - 1
        self.app.board.terrain[last - 1][last] = game.MOUNTAIN
        self.app.board.terrain[last][last - 1] = game.MOUNTAIN
        self.app.board.set_power(last, last, 1)
        self.app.ai_gold = 0
        self.app.set_display_options(speed="fast", sound=False)
        with patch.object(ai_module, "accept_plan", wraps=ai_module.accept_plan) as accept:
            self.end_turn()
            self.wait_ai_turn()
            self.assertEqual(accept.call_count, 1)
        self.assertEqual(self.app.state.turn_number, 3)
        self.assertEqual(self.app.gold, 7)
        self.assertIsNone(self.app._ai_after)

    def test_visual_options_can_change_during_planning_without_stale_rules(self):
        self.end_turn()
        rng = self.app.state.rng_ai.getstate()
        self.app.set_display_options(speed="fast", sound=False)
        self.assertEqual(self.app.state.rng_ai.getstate(), rng)
        self.wait_ai_turn()
        self.assertEqual(self.app.state.turn_number, 3)
        self.assertEqual(self.app.rules.settings, self.app.state.settings)
        self.assertEqual(self.app.board.settings, self.app.state.settings)
        self.assertNotIn("настрой", self.app.status_lbl.cget("text").lower())

    def test_restart_and_revision_change_while_planning_discard_old_snapshot(self):
        captured = []

        def delayed(snapshot, *_args, **_kwargs):
            captured.append(snapshot)
            for _ in range(1000):
                yield None
            raise AssertionError("This test must restart before accepting a plan")

        def dispatch_owned_step():
            # Run the actual registered callback, not a replacement planner.
            # Raw Tcl cancellation leaves its Python callit command alive;
            # executing callit cleans that command exactly as normal dispatch.
            timer = self.app._ai_after
            self.assertIsNotNone(timer)
            script, kind = self.root.tk.call("after", "info", timer)
            self.assertEqual(kind, "timer")
            self.root.tk.call("after", "cancel", timer)
            completed = []
            def dispatch():
                self.root.tk.call(*self.root.tk.splitlist(script))
                completed.append(True)
            self.root.after_idle(dispatch)
            # Idle dispatch does not run the next newly scheduled timer.
            self.root.update_idletasks()
            self.assertEqual(completed, [True])

        with patch.object(ai_module, "iter_ai_plan", side_effect=delayed), \
                patch.object(ai_module, "accept_plan", wraps=ai_module.accept_plan) as accept:
            self.end_turn()
            state = self.app.state
            generation, token, serial = self.app._generation, self.app._ai_turn_token, self.app._planning_serial
            planner, rng = self.app._planner, state.rng_ai.getstate()
            self.assertIsNotNone(planner)
            # Preparation/signature/snapshot are three public yields. Advance
            # once more to enter the delayed planner with that real snapshot.
            for _ in range(4):
                dispatch_owned_step()
            self.assertEqual(len(captured), 1)
            self.assertEqual(captured[0].base_revision, state.revision)
            context = state.ai_memory[self.app.actor]["turn_context"]
            spent, remaining = context["spent"], context["remaining"]
            self.assertGreater(spent, 0)
            state.touch()  # A real revision change at a known suspended yield.
            dispatch_owned_step()
            self.assertGreater(self.app._planning_serial, serial)
            self.assertTrue(planner.finished)
            self.assertGreaterEqual(context["spent"], spent)
            self.assertLessEqual(context["remaining"], remaining)
            self.assertEqual(context["spent"] + context["remaining"], context["initial"])
            self.assertEqual(state.rng_ai.getstate(), rng)
            current_timer = self.app._ai_after
            self.app._plan_ai_step(generation, token, serial)
            self.assertEqual(self.app._ai_after, current_timer)
            self.app.reset_game(64)
            new_rng = self.app.state.rng_ai.getstate()
            self.app._plan_ai_step(generation, token, serial)
            self.pump(.015)
            accept.assert_not_called()
            self.assertFalse(self.app.ai_busy)
            self.assertEqual(state.rng_ai.getstate(), rng)
            self.assertEqual(self.app.state.rng_ai.getstate(), new_rng)

    def test_pending_bot_route_then_attack_reload_resumes_remaining_queue(self):
        from strategy.ai import RouteCommand, plan_ai_actions, accept_plan
        board = self.route_fixture()
        for cell, power in (((10, 10), 8), ((10, 11), 1), ((10, 12), 1)):
            board.set_owner(*cell, game.AI)
            board.set_power(*cell, power)
        board.set_owner(10, 13, game.PLAYER)
        board.set_power(10, 13, 2)
        self.app.set_display_options(speed="fast", sound=False)
        self.assertTrue(self.app.rules.end_turn(self.app.state).ok)
        self.app._begin_actor()
        self.app._cancel_after("_ai_after")
        self.app._discard_planner("scripted_queue")
        starting_gold = self.app.ai_gold
        base = plan_ai_actions(self.app.state)
        route = RouteCommand(actor=game.AI, source=(10, 10), target=(10, 12), amount=5,
                             path=((10, 10), (10, 11), (10, 12)))
        scripted = replace(base, commands=(route, game.Action("attack", game.AI, source=(10, 12),
                                                            target=(10, 13), amount=5),
                                            game.Action("recruit", game.AI, target=(10, 13))))
        self.assertTrue(accept_plan(self.app.state, scripted))
        self.app._run_ai_step(generation=self.app._generation)
        self.assertEqual(self.app.state.ai_memory[game.AI]["pending_plan"]["cursor"], 1)
        self.app._cancel_after("_orders_after")
        self.app._orders_tick(self.app._generation, self.app.state)
        # This accepted script is the final plan of an exhausted computation
        # budget. Resume its exact cursor/N without creating a later new plan.
        context = self.app._turn_controller().context
        context["spent"], context["remaining"] = context["initial"], 0
        path = self.app.save_dir / "pending-bot-route.json"
        saves.save_game(path, self.app.state, self.app._presentation())
        with patch.object(ai_module, "iter_ai_plan", side_effect=AssertionError("Must resume pending queue")):
            self.assertTrue(self.load_and_wait(path))
            self.wait_ai_turn()
        self.assertEqual((self.app.board.power[10][10], self.app.board.power[10][11],
                          self.app.board.power[10][12], self.app.board.power[10][13]), (3, 1, 1, 4))
        self.assertEqual(self.app.board.owner[10][13], game.AI)
        self.assertEqual(self.app.ai_gold, starting_gold - 2)
        self.assertEqual(self.app.state.turn_number, 3)
        self.assertEqual(sum(event.kind == "recruit" and event.actor == game.AI
                             for event in self.app.state.events), 1)

    def test_large_snapshot_planning_heartbeat_and_midplan_visual_toggle(self):
        settings = game.GameSettings(map_size=150, seed="GUI-plan-150", mountain_density=0,
                                      mine_density=0, display_speed="normal", sound_enabled=False)
        self.app.reset_game(settings=settings)
        self.app.autosave_enabled = False
        board = self.app.board
        for r in range(150):
            for c in range(150):
                board.owner[r][c] = game.PLAYER if c < 75 else game.AI
                board.power[r][c] = 1
        board.rebuild_statistics()
        board.world_revision += 1
        # This is fixture construction, equivalent to loading an already rich
        # world. Build its initial visibility before measuring AI callbacks.
        from strategy.intel import refresh_intel
        refresh_intel(self.app.state)
        self.app._view()
        self.root.update_idletasks()
        markers, accepted, timed_out = [time.monotonic()], [], []
        real_accept = ai_module.accept_plan
        def accept(state, plan):
            result = real_accept(state, plan)
            accepted.append((result, plan.work_done))
            return result
        def marker():
            markers.append(time.monotonic())
            if not accepted and not timed_out:
                self.root.after(5, marker)
        def timeout():
            timed_out.append(True)
            self.app.reset_game(64)
        started = time.monotonic()
        with patch.object(ai_module, "accept_plan", side_effect=accept):
            self.end_turn()
            self.app._cancel_after("_ai_after")
            self.app._plan_ai_step(self.app._generation)
            serial = self.app._planning_serial
            self.assertFalse(accepted, "150×150 preparation must yield before completion")
            self.app.set_display_options(speed="fast", sound=False)
            self.root.after(5, marker)
            timeout_id = self.root.after(8000, timeout)
            while not accepted and not timed_out:
                self.root.update()
                time.sleep(.002)
            self.root.after_cancel(timeout_id)
        elapsed = time.monotonic() - started
        self.assertFalse(timed_out)
        self.assertEqual(len(accepted), 1)
        self.assertTrue(accepted[0][0])
        self.assertEqual(self.app._planning_serial, serial)
        self.assertGreater(len(markers), 5)
        self.assertLess(max(b - a for a, b in zip(markers, markers[1:])), .5)
        self.app.reset_game(64)
        print(f"\n150x150 AI planning: {elapsed:.3f}s; {accepted[0][1]} work units; "
              f"maximum heartbeat gap {max(b - a for a, b in zip(markers, markers[1:])):.3f}s")

    def test_winning_bot_command_advances_persisted_cursor_before_finished_phase(self):
        from strategy.ai import plan_ai_actions, accept_plan
        board = self.route_fixture()
        board.set_owner(0, 0, game.NEUTRAL)
        board.set_power(0, 0, 0)
        for cell, power in (((10, 10), 8), ((10, 11), 1), ((10, 12), 5)):
            board.set_owner(*cell, game.AI)
            board.set_power(*cell, power)
        board.set_owner(10, 13, game.PLAYER)
        board.set_power(10, 13, 1)
        # This test supplies an accepted script; prevent any natural command
        # from running while a background autosave is awaited by the helper.
        self.assertTrue(self.app.rules.end_turn(self.app.state).ok)
        self.app._begin_actor()
        self.app._cancel_after("_ai_after")
        base = plan_ai_actions(self.app.state)
        scripted = replace(base, commands=(game.Action("attack", game.AI, source=(10, 12), target=(10, 13)),
                                            game.Action("recruit", game.AI, target=(10, 13))))
        self.assertTrue(accept_plan(self.app.state, scripted))
        seen_cursor = []
        real_advance = ui_module.advance_pending
        def advance(state, actor=None):
            result = real_advance(state, actor)
            seen_cursor.append(state.ai_memory[game.AI]["pending_plan"]["cursor"])
            return result
        with patch.object(ui_module, "advance_pending", side_effect=advance):
            self.app._run_ai_step(generation=self.app._generation)
        self.assertTrue(self.app.game_over)
        self.assertEqual(self.app.state.phase, "finished")
        self.assertEqual(seen_cursor, [1])
        self.assertNotIn("pending_plan", self.app.state.ai_memory[game.AI])
        self.assertFalse(any(event.kind == "recruit" for event in self.app.state.events))
        path = self.app.save_dir / "completed-plan-victory.json"
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.assertNotIn("pending_plan", saves.load_game(path).state.ai_memory[game.AI])

    def fog_fixture(self, *, radius=1, count=2, bot=False):
        from strategy.intel import refresh_intel
        factions = [game.Faction(index, f"Сторона {index}", "bot" if bot and index == 2 else "human")
                    for index in range(1, count + 1)]
        settings = game.GameSettings(map_size=64, seed="private-view-fixture", mountain_density=0,
                                      mine_density=0, ruin_density=0, fog_enabled=True, base_vision_radius=radius,
                                      display_speed="normal", sound_enabled=False)
        self.app.reset_game(settings=settings, factions=factions)
        self.app.board.set_owner(40, 40, 2)
        self.app.board.set_power(40, 40, 50000)
        self.app.state.factions[2].gold = 987654
        refresh_intel(self.app.state)
        self.app.draw()
        self.root.update_idletasks()
        return self.app.board

    def test_unknown_enemy_cannot_leak_through_map_mini_hints_panels_or_routes(self):
        from strategy.reports import forecast_attack
        board = self.fog_fixture()
        self.app.state.orders.append(dict(id=999, actor=2, source=(40, 40), target=(40, 42), amount=1,
                                          path=[(40, 40), (40, 41), (40, 42)], index=0, status="active", reason=""))
        self.app.camera.center_on(40, 40)
        self.app.request_render("view", "world", "orders")
        self.root.update_idletasks()
        rect, _, number = self.app.renderer.tiles[(40, 40)]
        self.assertEqual(self.app.canvas.itemcget(rect, "fill"), "#000000")
        self.assertEqual(self.app.canvas.itemcget(number, "text"), "")
        self.assertEqual(self.app._minimap_raster.rows[40][40], b"\0\0\0")
        self.assertEqual(sum(self.app.minimap.itemcget(item, "state") != "hidden"
                             for item in self.app._mini_starts), 1)
        self.assertFalse(any(self.app.canvas.itemcget(item, "state") == "normal"
                             for item in self.app.renderer.order_lines))
        self.app._set_hover((40, 40))
        panel = self.app.panels
        panel._ensure_window()
        panel.window.withdraw()
        panel.select_cell((40, 40))
        panel._render_inspector()
        with patch.object(self.app.rules, "forecast", side_effect=AssertionError("Authoritative hidden forecast")):
            self.assertIsNone(forecast_attack(self.app.state, self.app.viewer_id, (40, 40),
                                               rules=self.app.rules).combat)
        for value in (self.app.hint_lbl.cget("text"), self.app.gold_lbl.cget("text"),
                      self.app.status_lbl.cget("text"), panel.inspector_text.get(), panel.forecast_text.get()):
            self.assertNotIn("50000", value)
            self.assertNotIn("987654", value)
        before = self.app.gold, len(self.app.state.events)
        self.click(40, 40)
        self.assertIn("неизвестна", self.app.status_lbl.cget("text").lower())
        self.assertEqual((self.app.gold, len(self.app.state.events)), before)
        self.assertEqual(board.power[40][40], 50000)
        self.app.camera.zoom = game.MIN_ZOOM
        self.app.camera.clamp()
        self.app.request_render("view")
        self.root.update_idletasks()
        x, y = self.app.cell_to_screen(40, 40, center=True)
        self.assertEqual(self.app.renderer.overview_photo.get(int(x), int(y)), (0, 0, 0))

    def test_explored_hidden_power_change_does_not_update_projection_or_minimap(self):
        from strategy.intel import refresh_intel
        board = self.fog_fixture(radius=2)
        board.set_owner(10, 10, 1)
        board.set_power(10, 10, 3)
        board.set_owner(10, 12, 2)
        board.set_power(10, 12, 17)
        refresh_intel(self.app.state)
        self.app.camera.center_on(10, 12)
        self.app.draw()
        self.app.request_render("view")
        self.root.update_idletasks()
        self.assertEqual(self.app._view().power[10][12], 17)
        board.set_owner(10, 10, game.NEUTRAL)
        board.set_power(10, 10, 0)
        refresh_intel(self.app.state)
        self.app.draw()
        self.root.update_idletasks()
        view = self.app._view()
        self.assertIsNone(view.power[10][12])
        before = self.app.minimap_background_updates, self.app.renderer.tile_updates
        board.set_power(10, 12, 50000)
        refresh_intel(self.app.state)
        self.app.draw()
        self.root.update_idletasks()
        self.assertIs(self.app._view(), view)
        self.assertEqual((self.app.minimap_background_updates, self.app.renderer.tile_updates), before)
        self.app._set_hover((10, 12))
        self.app.panels.select_cell((10, 12))
        self.app.panels._ensure_window()
        self.app.panels.window.withdraw()
        self.app.panels._render_inspector()
        self.assertIn("нет сведений", self.app.panels.inspector_text.get())
        self.assertNotIn("50000", self.app.panels.inspector_text.get())
        self.assertNotIn("50000", self.app.hint_lbl.cget("text"))
        _, _, number = self.app.renderer.tiles[(10, 12)]
        self.assertEqual(self.app.canvas.itemcget(number, "text"), "")

    def test_hidden_events_stay_hidden_after_later_spy_reveal(self):
        from strategy.rules import ActionResult
        self.fog_fixture(radius=0)
        event = self.app.state.emit("attack", 2, (40, 40), {"power_before": 50000, "defender": 2})
        old_view = event.for_faction(1)
        self.assertEqual(old_view.kind, "hidden")
        status, collapsed = self.app.status_lbl.cget("text"), self.app._collapsed_events
        self.app._present_result(game.Action("recruit", 2, target=(40, 40)),
                                  ActionResult(True, "Секретный гарнизон 50000", [event]))
        self.assertEqual(self.app.status_lbl.cget("text"), status)
        self.assertEqual(self.app._collapsed_events, collapsed)
        self.assertEqual(self.app.float_texts, [])
        self.assertTrue(self.app.spy_at((40, 40)).ok)
        self.root.update_idletasks()
        self.assertEqual(self.app._view().power[40][40], 50000)
        self.assertIs(event.for_faction(1), old_view)
        self.assertEqual(event.for_faction(1).kind, "hidden")
        notices = self.app.panels.cache.notifications(self.app.state, 1)
        self.assertFalse(any(item.kind == "attack" for item in notices))

    def test_spy_ui_charges_once_and_expires_at_requesters_next_turn_with_three_factions(self):
        from strategy.intel import view_for
        board = self.fog_fixture(radius=0, count=3)
        self.app.camera.center_on(40, 40)
        self.app.request_render("view")
        self.root.update_idletasks()
        before = self.app.state.factions[1].gold
        self.assertTrue(self.app.choose_spy())
        self.click(40, 40)
        self.assertEqual(self.app.state.factions[1].gold, before - self.app.state.settings.spy_cost)
        self.assertEqual(len(view_for(self.app.state, 1).spies), 1)
        self.assertEqual(board.owner[40][40], 2)
        self.assertEqual(sum(event.kind == "spy" and event.actor == 1 for event in self.app.state.events), 1)
        path = self.app.save_dir / "active-spy.json"
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.assertTrue(self.load_and_wait(path))
        self.acknowledge_loaded_view()
        self.end_turn()
        self.assertEqual(self.app.actor, 2)
        self.assertEqual(view_for(self.app.state, 1).power[40][40], 50000)
        self.end_turn()
        self.assertEqual(self.app.actor, 3)
        self.assertEqual(view_for(self.app.state, 1).power[40][40], 50000)
        self.end_turn()
        self.assertEqual(self.app.actor, 1)
        self.assertEqual(view_for(self.app.state, 1).spies, ())
        self.assertIsNone(view_for(self.app.state, 1).power[40][40])
        self.assertEqual(self.app.state.factions[1].gold, before - 4 + 1)

    def test_blind_attack_confirmation_never_calls_authoritative_forecast(self):
        from strategy.intel import refresh_intel
        board = self.fog_fixture(radius=0)
        board.set_owner(10, 11, 1)
        board.set_power(10, 11, 7)
        board.set_owner(10, 12, 2)
        board.set_power(10, 12, 19)
        refresh_intel(self.app.state)
        self.assertTrue(self.app.spy_at((10, 12)).ok)
        self.end_turn()
        self.end_turn()
        self.assertIsNone(self.app._view().power[10][12])
        board.set_power(10, 12, 50000)
        refresh_intel(self.app.state)
        before_cancel = saves.dumps_game(self.app.state)
        forbidden = []
        real_forecast = self.app.rules.forecast
        def guarded_forecast(state, action):
            if (action.kind in {"attack", "shoot"} and action.target is not None
                    and not self.app._view().is_visible(action.target)):
                forbidden.append((action.kind, action.target))
                raise AssertionError("Authoritative forecast of a hidden target")
            return real_forecast(state, action)
        with patch.object(self.app.rules, "forecast", side_effect=guarded_forecast), \
                patch.object(game.messagebox, "askyesno", return_value=False) as confirm:
            self.assertIsNone(self.app.confirm_attack((10, 11), (10, 12)))
            message = confirm.call_args.args[1]
            self.assertIn("Нет сведений", message)
            self.assertNotIn("50000", message)
            self.assertNotIn("19", message)
            self.assertEqual(forbidden, [])
        self.assertEqual(saves.dumps_game(self.app.state), before_cancel)
        self.assertEqual(board.power[10][11], 7)
        with patch.object(game.messagebox, "askyesno", return_value=True):
            self.assertTrue(self.app.confirm_attack((10, 11), (10, 12)).ok)
        self.root.update_idletasks()
        self.app.panels._ensure_window()
        self.app.panels.window.withdraw()
        self.app.panels.select_cell((10, 12))
        self.app.panels._render_inspector()
        self.assertEqual(board.power[10][12], 49994)
        for value in (self.app.status_lbl.cget("text"), self.app.hint_lbl.cget("text"),
                      self.app.panels.inspector_text.get(), self.app.panels.forecast_text.get()):
            self.assertNotIn("50000", value)
            self.assertNotIn("49994", value)

    def test_tower_radius_is_projected_and_capture_removes_former_owners_vision(self):
        from strategy.intel import refresh_intel, view_for
        board = self.fog_fixture(radius=0, bot=True)
        board.set_owner(10, 10, 1)
        board.set_power(10, 10, 8)
        board.set_owner(10, 13, 2)
        board.set_power(10, 13, 50000)
        board.set_owner(10, 9, 2)
        board.set_power(10, 9, 20)
        refresh_intel(self.app.state)
        self.app.camera.center_on(10, 10)
        self.app.select_source((10, 10))
        self.assertTrue(self.app._apply_action(game.Action("build_tower", 1, target=(10, 10))).ok)
        self.app.request_render("view")
        self.root.update_idletasks()
        self.assertEqual(view_for(self.app.state, 1).power[10][13], 50000)
        radius = self.app.state.settings.tower_radius
        expected = [*self.app.cell_to_screen(10 - radius, 10 - radius),
                    *self.app.cell_to_screen(11 + radius, 11 + radius)]
        self.assertEqual(self.app.canvas.coords(self.app.renderer.vision_item), expected)
        # Switch through the shared turn rules, then stop before the first
        # natural bot callback. The attack below is the controlled fixture.
        self.assertTrue(self.app.rules.end_turn(self.app.state).ok)
        self.app._begin_actor()
        self.app._cancel_after("_ai_after")
        self.assertEqual(self.app.viewer_id, 1)
        self.assertTrue(self.app._apply_action(game.Action("attack", 2, source=(10, 9), target=(10, 10))).ok)
        self.root.update_idletasks()
        self.assertFalse(view_for(self.app.state, 1).is_visible((10, 13)))
        self.assertIsNone(view_for(self.app.state, 1).power[10][13])
        self.assertTrue(view_for(self.app.state, 2).is_visible((10, 13)))
        self.assertEqual(self.app.state.factions[1].gold, 0)
        self.assertEqual(self.app.canvas.itemcget(self.app.renderer.vision_item, "state"), "hidden")

    def test_camera_and_hover_do_not_recompute_visibility_or_projection(self):
        from strategy.intel import cache_stats
        self.fog_fixture()
        view = self.app._view()
        stats = dict(cache_stats(self.app.state))
        backgrounds = self.app.minimap_background_updates
        for index in range(12):
            self.app.camera.pan(19, 13)
            self.app._set_hover((30, 20 + index))
            self.app.request_render("view")
            self.root.update_idletasks()
        self.assertIs(self.app._view(), view)
        self.assertEqual(cache_stats(self.app.state), stats)
        self.assertEqual(self.app.minimap_background_updates, backgrounds)

    def test_load_discards_previous_revealed_map_and_secret_text_items(self):
        self.fog_fixture(radius=0)
        self.app.camera.center_on(40, 40)
        self.app.request_render("view")
        self.root.update_idletasks()
        path = self.app.save_dir / "before-scout.json"
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.assertTrue(self.app.spy_at((40, 40)).ok)
        self.root.update_idletasks()
        self.assertEqual(self.app._view().power[40][40], 50000)
        self.assertTrue(self.load_and_wait(path))
        self.assertIsNone(self.app._mini_photo)
        with self.assertRaises(RuntimeError):
            self.app._view()
        self.acknowledge_loaded_view()
        self.root.update_idletasks()
        self.assertIsNone(self.app._view().power[40][40])
        self.assertEqual(self.app._minimap_raster.rows[40][40], b"\0\0\0")
        for item in self.app.canvas.find_all():
            if self.app.canvas.type(item) == "text":
                self.assertNotEqual(self.app.canvas.itemcget(item, "text"), "50000")

    def war_fixture(self, *, fog=False):
        from strategy.intel import refresh_intel
        settings = game.GameSettings(map_size=64, seed="war-ui", mountain_density=0, mine_density=0,
                                      ruin_density=0, fog_enabled=fog, sound_enabled=False)
        self.app.reset_game(settings=settings,
                            factions=[game.Faction(1, "Первый", "human"), game.Faction(2, "Второй", "human")])
        board = self.app.board
        for owner, cell, power in ((1, (10, 10), 5), (2, (10, 11), 2), (2, (10, 12), 10)):
            board.set_owner(*cell, owner)
            board.set_power(*cell, power)
        refresh_intel(self.app.state)
        self.app.camera.center_on(10, 10)
        self.app.request_render("view", "world")
        self.root.update_idletasks()
        return board

    def test_start_district_spacing_validates_before_dismissing_or_replacing_live_game(self):
        self.click(0, 0)
        old, generation, selected = self.app.state, self.app._generation, self.app.selected
        rng = old.rng_ai.getstate()
        self.app.new_game_dialog()
        dialog = self.app._setup_dialog
        self.app._setup_vars["size"].set(64)
        self.app._setup_vars["count"].set(8)
        self.app._setup_vars["start_mode"].set("district")
        self.app._setup_vars["spacing"].set("100")
        frame = dialog.winfo_children()[0]
        start = frame.winfo_children()[-1].winfo_children()[0]
        with patch.object(game.messagebox, "showerror") as error:
            start.invoke()
            self.assertEqual(error.call_count, 1)
        self.assertIs(self.app.state, old)
        self.assertIs(self.app._setup_dialog, dialog)
        self.assertEqual(self.app._generation, generation)
        self.assertEqual(self.app.selected, selected)
        self.assertEqual(old.rng_ai.getstate(), rng)
        self.app._setup_vars["spacing"].set("1")
        for _, controller in self.app._setup_vars["slots"]:
            controller.set("Человек")
        self.root.update_idletasks()
        self.assertLessEqual(dialog.winfo_reqwidth(), self.root.winfo_screenwidth())
        self.assertLessEqual(dialog.winfo_reqheight() + 40, self.root.winfo_screenheight())
        start.invoke()
        self.assertIsNone(self.app._setup_dialog)
        self.assertEqual(self.app.state.settings.start_mode, "district")
        for faction in self.app.state.factions.values():
            self.assertEqual(self.app.board.count_cells(faction.id), 4)
            self.assertEqual(sum(self.app.board.power[r][c] for r, c in self.app.board.territories[faction.id]), 6)
        self.assertEqual(self.app.board.unit_type, "infantry")

    def test_known_ruin_reward_is_in_forecast_then_used_once_after_reload_and_recapture(self):
        from strategy.intel import refresh_intel
        board = self.war_fixture()
        cell = (10, 11)
        board.set_power(10, 12, 8)
        self.app.state.ruins[cell] = dict(kind="reinforcement", amount=2, center=None, radius=0, used=False)
        self.app.state.mark_object_changed(cell)
        refresh_intel(self.app.state)
        self.app.draw()
        self.root.update_idletasks()
        self.assertEqual(self.app._minimap_raster.rows[10][11], bytes.fromhex("a6e3a1"))
        with patch.object(game.messagebox, "askyesno", return_value=True) as confirm:
            self.assertTrue(self.app.confirm_attack((10, 10), cell).ok)
            text = confirm.call_args.args[1]
            self.assertIn("пехоты", text)
            self.assertIn("после награды: 4", text)
        self.assertEqual(board.power[10][11], 4)
        self.assertTrue(self.app.state.ruins[cell]["used"])
        self.assertEqual(sum(event.kind == "reward" for event in self.app.state.events), 1)
        self.app.panels._ensure_window()
        self.app.panels.window.withdraw()
        self.app.panels.select_cell(cell)
        self.app.panels._render_inspector()
        self.assertIn("награда получена", self.app.panels.inspector_text.get())
        path = self.app.save_dir / "used-ruin.json"
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.assertTrue(self.load_and_wait(path))
        self.acknowledge_loaded_view()
        self.end_turn()
        self.assertTrue(self.app.confirm_attack((10, 12), cell).ok)
        self.end_turn()
        for _ in range(4):
            self.assertTrue(self.app._apply_action(game.Action("recruit", 1, target=(10, 10))).ok)
        self.assertTrue(self.app.confirm_attack((10, 10), cell).ok)
        self.assertEqual(self.app.board.power[10][11], 1)
        self.assertEqual(sum(event.kind == "reward" for event in self.app.state.events), 1)
        self.assertTrue(self.app.state.ruins[cell]["used"])

    def test_pillage_selected_before_attack_persists_and_three_incomes_survive_owner_changes(self):
        from strategy.intel import refresh_intel
        from strategy.reports import economic_report
        board = self.war_fixture()
        board.set_power(10, 10, 8)
        board.terrain[10][11] = game.MINE
        board.rebuild_statistics()
        self.app.state.bind_economy()
        refresh_intel(self.app.state)
        self.app._attack_mode_var.set("pillage")
        self.app.select_source((10, 10))
        self.app.panels._ensure_window()
        self.app.panels.window.withdraw()
        self.app.panels.select_cell((10, 11))
        self.app.panels._render_inspector()
        self.assertIn("Режим: Грабёж", self.app.panels.forecast_text.get())
        self.assertIn("+5", self.app.panels.forecast_text.get())
        self.assertIn("3 начисления", self.app.panels.forecast_text.get())
        with patch.object(game.messagebox, "askyesno", return_value=True) as confirm:
            self.assertTrue(self.app.confirm_attack((10, 10), (10, 11)).ok)
            message = confirm.call_args.args[1]
            self.assertIn("Грабёж", message)
            self.assertIn("+5", message)
            self.assertIn("3 начисления", message)
        self.assertEqual(self.app.state.factions[1].gold, 11)
        self.assertEqual(self.app.state.pillage[(10, 11)], {"claimed": True, "remaining": 3})
        self.assertEqual(board.cell_income(10, 11), 0)
        report = economic_report(self.app.state, 1)
        self.assertEqual((report.next_income, report.lost_income), (2, 3))
        path = self.app.save_dir / "pillage.json"
        saved_camera = self.app._view_snapshot()
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.app._attack_mode_var.set("annex")
        self.assertTrue(self.load_and_wait(path))
        self.assertEqual(self.app._attack_mode_var.get(), "annex")
        self.acknowledge_loaded_view()
        self.assertEqual(self.app._attack_mode_var.get(), "pillage")
        self.assertEqual(self.app._view_snapshot(), saved_camera)
        self.end_turn()
        self.assertEqual(self.app._attack_mode_var.get(), "annex")
        opponent_gold = self.app.state.factions[2].gold
        self.assertTrue(self.app.confirm_attack((10, 12), (10, 11)).ok)
        self.assertEqual(self.app.state.factions[2].gold, opponent_gold)
        self.end_turn()
        for _ in range(5):
            self.assertTrue(self.app._apply_action(game.Action("recruit", 1, target=(10, 10))).ok)
        self.app._attack_mode_var.set("pillage")
        with patch.object(game.messagebox, "askyesno") as confirm:
            rejected = self.app.confirm_attack((10, 10), (10, 11))
            self.assertFalse(rejected.ok)
            confirm.assert_not_called()
        self.app._attack_mode_var.set("annex")
        self.assertTrue(self.app.confirm_attack((10, 10), (10, 11)).ok)
        self.assertEqual(self.app.state.pillage[(10, 11)]["remaining"], 3)
        for remaining in (2, 1, 0):
            self.end_turn()
            before = self.app.state.factions[1].gold
            self.end_turn()
            self.assertEqual(self.app.state.factions[1].gold - before, 2)
            self.assertEqual(self.app.state.pillage[(10, 11)]["remaining"], remaining)
        self.assertEqual(economic_report(self.app.state, 1).next_income, 5)
        self.end_turn()
        before = self.app.state.factions[1].gold
        self.end_turn()
        self.assertEqual(self.app.state.factions[1].gold - before, 5)
        self.assertTrue(self.app.state.pillage[(10, 11)]["claimed"])
        latest = self.app._autosaves.load_latest()
        self.assertIsNotNone(latest)
        self.assertEqual(latest.state.pillage[(10, 11)]["remaining"], 0)
        self.assertEqual(latest.state.factions[1].gold, self.app.state.factions[1].gold)

    def test_hidden_ruin_and_pillage_markers_never_read_live_unseen_changes(self):
        from strategy.intel import refresh_intel
        board = self.fog_fixture(radius=1)
        cell = (40, 40)
        self.app.state.ruins[cell] = dict(kind="gold", amount=5, center=None, radius=0, used=False)
        self.app.state.mark_object_changed(cell)
        self.app.state.set_pillage(cell, 3)
        refresh_intel(self.app.state)
        self.app.camera.center_on(*cell)
        self.app.request_render("view", "world")
        self.root.update_idletasks()
        self.assertNotIn(cell, self.app._view().objects)
        self.assertEqual(self.app._minimap_raster.rows[40][40], b"\0\0\0")
        self.assertTrue(self.app.spy_at(cell).ok)
        self.end_turn()
        self.end_turn()
        view = self.app._view()
        self.assertFalse(view.is_visible(cell))
        remembered = copy.deepcopy(dict(view.objects[cell]["pillage"]))
        self.app.state.set_pillage(cell, 0)
        self.app.state.ruins[cell]["used"] = True
        self.app.state.mark_object_changed(cell)
        refresh_intel(self.app.state)
        self.app.draw()
        self.root.update_idletasks()
        self.assertIs(self.app._view(), view)
        self.assertEqual(dict(view.objects[cell]["pillage"]), remembered)
        self.assertFalse(view.objects[cell]["ruin"]["used"])

    def test_hotseat_clears_all_private_surfaces_and_loads_handoff_to_integer_zero(self):
        from strategy.intel import refresh_intel
        cfg = game.GameSettings(map_size=64, seed="curtain-zero", ruin_density=0,
                                sound_enabled=False, display_speed="fast")
        factions = [game.Faction("a", "Первый", "human"), game.Faction(7, "Бот", "bot", gold=0),
                    game.Faction(0, "Ноль", "human"), game.Faction("0", "Строковый ноль", "human")]
        self.app.reset_game(settings=cfg, factions=factions)
        self.app.autosave_enabled = False
        self.app.state.factions["a"].gold = 98765
        start = self.app.state.factions["a"].start
        self.app.board.set_power(*start, 43210)
        refresh_intel(self.app.state)
        self.app.select_source(start)
        self.app.state.groups["a"] = {"секрет 98765": [start]}
        self.app.panels.show_inspector(start)
        self.app.panels.window.attributes("-alpha", 0)
        self.app.stats_panel.show("history")
        self.root.update_idletasks()
        self.assertIn("43210", self.app.stats_panel.history_info.get())
        self.app.end_turn()
        deadline = time.monotonic() + 4
        while not self.app.handoff_active and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertTrue(self.app.handoff_active)
        self.assertEqual(self.app.actor, 0)
        self.assertEqual(self.app.viewer_id, "a")
        self.assertEqual(self.app.gold_lbl.cget("text"), "")
        self.assertEqual(self.app.hint_lbl.cget("text"), "")
        self.assertEqual(self.app.panels.inspector_text.get(), "")
        self.assertEqual(self.app.panels.forecast_text.get(), "")
        self.assertEqual(self.app.selected_cells, set())
        self.assertIsNone(self.app.stats_panel.window)
        self.assertEqual(self.app.stats_panel.history_info.get(), "")
        self.assertEqual(self.app.renderer.raster.rows, [])
        self.assertIsNone(self.app.renderer.overview_photo)
        self.assertIsNone(self.app._mini_photo)
        self.assertEqual(self.app._minimap_raster.rows, [])
        self.assertTrue(all(self.app._root_menu.entrycget(index, "state") == "disabled"
                            for index in range(self.app._root_menu.index("end") + 1)))
        for item in self.app.canvas.find_all():
            if self.app.canvas.type(item) == "text":
                self.assertNotIn("43210", self.app.canvas.itemcget(item, "text"))
                self.assertNotIn("98765", self.app.canvas.itemcget(item, "text"))
        gold = self.app.state.factions[0].gold
        turn = self.app.state.turn_number
        rejected = self.app._apply_action(game.Action("recruit", 0, target=self.app.state.factions[0].start))
        self.assertFalse(rejected.ok)
        self.assertFalse(self.app.stats_panel.show("history"))
        self.app.panels.show_economy()
        self.assertEqual(self.app.panels.economy_text.get(), "")
        self.app.toggle_fullscreen()
        self.app.exit_fullscreen()
        self.assertTrue(self.app.handoff_active)
        path = self.app.save_dir / "handoff-zero.json"
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.app.ready_btn.invoke()
        self.root.update_idletasks()
        self.assertEqual(self.app.viewer_id, 0)
        self.assertEqual(self.app.state.factions[0].gold, gold)
        self.assertEqual(self.app.state.turn_number, turn)
        self.assertTrue(self.load_and_wait(path))
        self.assertTrue(self.app.handoff_active)
        self.assertEqual(self.app.viewer_id, "a")
        self.assertEqual(self.app.gold_lbl.cget("text"), "")
        self.app.ready_handoff()
        self.assertEqual(self.app.viewer_id, 0)
        self.assertEqual(self.app.state.factions[0].gold, gold)
        # Typed identities remain distinct in persisted presentation profiles.
        self.app._player_views[0] = {"camera": {"x": 4, "y": 5, "zoom": .8}, "layers": {}, "attack_mode": "annex"}
        self.app._player_views["0"] = {"camera": {"x": 14, "y": 15, "zoom": 1.2}, "layers": {}, "attack_mode": "pillage"}
        self.app.camera.x, self.app.camera.y, self.app.camera.zoom = 4, 5, .8
        self.app.end_turn()
        self.assertTrue(self.app.handoff_active)
        self.assertEqual(self.app.actor, "0")
        self.assertTrue(self.save_and_wait(self.app.save_dir / "typed-views.json"))
        self.assertTrue(self.load_and_wait(self.app.save_dir / "typed-views.json"))
        self.assertEqual(self.app._player_views[0]["camera"]["x"], 4)
        self.assertEqual(self.app._player_views["0"]["camera"]["x"], 14)

    def test_handoff_profile_validation_precedes_live_state_or_timer_changes(self):
        cfg = game.GameSettings(map_size=64, seed="invalid-views", ruin_density=0)
        self.app.reset_game(settings=cfg, factions=[game.Faction(0, "Ноль"), game.Faction("0", "Строка")])
        self.app.end_turn()
        path = self.app.save_dir / "handoff-valid.json"
        self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
        self.wait_autosave()
        loaded = saves.load_game(path)
        loaded.presentation["player_views"] = [{"viewer": 0, "profile": {
            "camera": {"x": 10 ** 400, "y": 1, "zoom": 1}, "layers": {}, "attack_mode": "annex"}}]
        old, generation, frame = self.app.state, self.app._generation, self.app._curtain_frame
        with patch.object(saves, "load_game", return_value=loaded):
            self.assertFalse(self.load_and_wait(path))
        self.assertIs(self.app.state, old)
        self.assertEqual(self.app._generation, generation)
        self.assertIs(self.app._curtain_frame, frame)
        self.assertTrue(self.app.handoff_active)

    def test_hotseat_skips_eliminated_human_and_single_human_never_needs_curtain(self):
        from strategy.intel import refresh_intel
        self.app.reset_game(64, factions=[game.Faction("a", "Первый"),
                                          game.Faction("gone", "Выбывший"), game.Faction(0, "Ноль")])
        self.app.autosave_enabled = False
        for cell in tuple(self.app.board.territories["gone"]):
            self.app.board.set_owner(*cell, game.NEUTRAL)
            self.app.board.set_power(*cell, 0)
        refresh_intel(self.app.state)
        self.app.end_turn()
        self.assertEqual(self.app.actor, 0)
        self.assertTrue(self.app.handoff_active)
        self.assertEqual(self.app._handoff_pending["target"], 0)
        self.app.ready_handoff()
        self.app.reset_game(64, factions=[game.Faction(1, "Вы"), game.Faction(2, "Бот", "bot", gold=0)])
        self.app.set_display_options(speed="fast", sound=False)
        self.app.end_turn()
        self.wait_ai_turn()
        self.assertFalse(self.app.handoff_active)
        self.assertEqual(self.app.viewer_id, 1)

    def test_scenario_chooser_goals_restart_and_return_to_real_main_defaults(self):
        for identifier in ("save_mine", "reinforce_route", "break_pass"):
            self.app.scenario_dialog()
            self.app._setup_dialog.attributes("-alpha", 0)
            self.app._scenario_choice.set(identifier)
            frame = self.app._setup_dialog.winfo_children()[0]
            frame.winfo_children()[-1].winfo_children()[0].invoke()
            self.root.update_idletasks()
            self.assertIsNone(self.app._setup_dialog)
            self.assertEqual(self.app.state.scenario["id"], identifier)
            self.assertEqual(self.app.viewer_id, 0)
            self.assertIn(self.app.state.scenario["goal"], self.app.scenario_goal_lbl.cget("text"))
            self.assertTrue(self.app.restart_lesson())
            self.assertEqual(self.app.state.scenario["status"], "running")
            self.assertEqual(self.app.state.scenario["completed_own_turns"], 0)
        self.app.new_game_dialog()
        self.assertEqual(self.app._setup_vars["size"].get(), 100)
        frame = self.app._setup_dialog.winfo_children()[0]
        frame.winfo_children()[-1].winfo_children()[0].invoke()
        self.assertEqual(self.app.state.scenario, {})
        self.assertTrue(self.app.state.settings.fog_enabled)
        self.assertEqual(self.app.state.settings.ruin_density, .01)
        self.assertEqual(self.app.state.settings.start_clear_radius, 2)
        self.assertEqual(self.app.board.size, 100)
        self.assertEqual(self.app.state.groups, {})

    def solve_lesson(self, identifier):
        self.assertTrue(self.app.start_lesson(identifier))
        self.app.autosave_enabled = False
        if identifier == "reinforce_route":
            self.app.issue_route((3, 1), (3, 3), 5)
            self.wait_orders()
        elif identifier == "save_mine":
            self.app.issue_route((3, 2), (3, 3), 5)
            self.assertTrue(self.app.confirm_attack((3, 3), (3, 4)).ok)
        else:
            self.app.issue_route((5, 4), (5, 5), 7)
            self.assertTrue(self.app.confirm_attack((5, 5), (5, 6)).ok)
            self.assertTrue(self.app.confirm_attack((5, 6), (5, 7)).ok)

    def test_all_three_lesson_solutions_end_with_two_sides_and_records_do_not_duplicate_on_reload(self):
        from strategy.records import RecordManager
        for identifier in ("save_mine", "reinforce_route", "break_pass"):
            self.solve_lesson(identifier)
            self.assertTrue(self.app.game_over)
            self.assertEqual(self.app.state.scenario["status"], "won")
            self.assertIsNone(self.app.state.winner)
            self.assertEqual(len(self.app.state.alive_ids), 2)
            self.assertIn("Урок пройден", self.app.stats_panel.results_text.get())
            path = self.app.save_dir / f"won-{identifier}.json"
            self.assertTrue(self.save_and_wait(path), self.app.save_status.get())
            count = len(RecordManager(self.app.records_path).load())
            self.assertTrue(self.load_and_wait(path))
            self.assertEqual(len(RecordManager(self.app.records_path).load()), count)
        records = RecordManager(self.app.records_path).load()
        self.assertEqual(len(records), 3)
        self.assertEqual({record["category"]["scenario_id"] for record in records},
                         {"save_mine", "reinforce_route", "break_pass"})

    def test_scenario_midroute_save_resumes_and_failure_restart_is_fresh(self):
        self.app.start_lesson("reinforce_route")
        self.app.issue_route((3, 1), (3, 3), 5)
        path = self.app.save_dir / "lesson-midroute.json"
        self.app.request_save(path)
        self.app._cancel_after("_orders_after")
        self.app._orders_tick(self.app._generation, self.app.state)
        self.app._cancel_after("_orders_after")
        self.wait_autosave()
        self.assertTrue(path.exists(), self.app.save_status.get())
        self.assertTrue(self.load_and_wait(path))
        self.wait_orders()
        self.assertEqual(self.app.state.scenario["status"], "won")
        self.assertEqual((self.app.board.power[3][1], self.app.board.power[3][2],
                          self.app.board.power[3][3]), (3, 4, 7))
        self.app.start_lesson("break_pass")
        old_id = self.app.state.stats["game_id"]
        self.app.confirm_attack((5, 5), (5, 6))
        self.assertEqual(self.app.state.scenario["status"], "lost")
        self.assertTrue(self.app.game_over)
        self.assertTrue(self.app.restart_lesson())
        self.assertNotEqual(self.app.state.stats["game_id"], old_id)
        self.assertEqual(self.app.board.power[5][5], 3)
        self.assertEqual(self.app.board.power[5][6], 5)
        self.assertEqual(self.app.state.scenario["status"], "running")

    def test_statistics_graph_uses_own_turns_and_unknown_legacy_losses_are_not_invented(self):
        from strategy.statistics import ensure_stats, history_for
        board = self.war_fixture(fog=True)
        self.app.state.factions[2].controller = "bot"
        self.app.state.factions[2].gold = 987654
        board.set_owner(40, 40, 2)
        board.set_power(40, 40, 50000)
        self.app.state.stats = {}
        ensure_stats(self.app.state, game_id="prepared-live-statistics")
        self.assertTrue(self.app.confirm_attack((10, 10), (10, 11)).ok)
        self.app.end_turn()
        self.wait_autosave()
        self.app._cancel_after("_ai_after")
        panel = self.app.stats_panel
        self.assertTrue(panel.show("history"))
        self.root.update_idletasks()
        self.assertTrue(all(frame["actor"] == 1 for frame in panel._frames))
        self.assertEqual(panel._frames[-1]["combat_losses"], 2)
        self.assertEqual(history_for(self.app.state, 1, 2), ())
        self.assertNotIn("50000", panel.history_info.get())
        self.assertNotIn("987654", panel.history_info.get())
        self.assertLessEqual(len(panel.chart.find_all()), 8)
        panel.metric.set("Потери с начала учёта")
        panel._draw_graph()
        self.assertLessEqual(len(panel.chart.find_all()), 8)
        self.app.state.stats = {}
        path = self.app.save_dir / "legacy-current-baseline.json"
        saves.save_game(path, self.app.state, self.app._presentation())
        self.assertTrue(self.load_and_wait(path))
        self.app._cancel_after("_ai_after")
        self.assertTrue(panel.show("history"))
        self.assertIn("неизвестны", panel.history_info.get())
        self.assertEqual(len(panel._frames), 1)
        self.assertIsNone(panel._frames[0]["combat_losses"])

    def test_record_table_pages_completed_games_and_filters_real_categories(self):
        from strategy.scenarios import build_scenario
        from strategy.orders import OrdersEngine
        from strategy.records import RecordManager
        manager = RecordManager(self.app.records_path)
        for _ in range(35):
            state = build_scenario("reinforce_route")
            engine = OrdersEngine(state)
            self.assertTrue(engine.queue_route(0, (3, 1), (3, 3), 5).ok)
            engine.drain()
            self.assertTrue(manager.record(state))
        state = build_scenario("save_mine")
        rules = game.Rules()
        self.assertTrue(rules.apply(state, game.Action("move", 0, (3, 2), (3, 3), 5)).ok)
        self.assertTrue(rules.apply(state, game.Action("attack", 0, (3, 3), (3, 4))).ok)
        self.assertTrue(manager.record(state))
        panel = self.app.stats_panel
        self.assertTrue(panel.show("records"))
        self.assertEqual(len(panel.records_tree.get_children()), 30)
        panel._change_page(1)
        self.assertEqual(len(panel.records_tree.get_children()), 6)
        category = next(name for name, category in panel._categories.items()
                        if category["scenario_id"] == "save_mine")
        panel.category.set(category)
        panel._filter_records()
        self.assertEqual(len(panel.records_tree.get_children()), 1)
        row = panel.records_tree.item(panel.records_tree.get_children()[0], "values")
        self.assertEqual(row[-1], "Вы")

    def test_async_autosave_freezes_persistent_state_and_defers_handoff_ready_and_settings(self):
        # Only capture freezes the live state. The detached writer must permit
        # Ready, display changes and real actions without changing its snapshot.
        cfg = game.GameSettings(map_size=64, seed="async-handoff", ruin_density=0, sound_enabled=False)
        self.app.reset_game(settings=cfg, factions=[game.Faction("a", "Первый"), game.Faction(0, "Ноль")])
        capture_release, started, release = threading.Event(), threading.Event(), threading.Event()
        snapshots, worker_names = [], []
        real_save = self.app._autosaves.save
        def delayed(state, presentation):
            worker_names.append(threading.current_thread().name)
            snapshots.append(saves.dumps_game(state, presentation))
            started.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release its writer")
            snapshots.append(saves.dumps_game(state, presentation))
            return real_save(state, presentation)
        try:
            with patch.object(self.app._autosaves, "save", side_effect=delayed), self.gate_capture(capture_release):
                self.app.end_turn()
                self.wait_until(lambda: self.app._io_capture_active, 2, "Capture did not begin")
                self.assertTrue(self.app.saving_active)
                self.assertTrue(self.app.handoff_active)
                gold, turn = self.app.state.factions[0].gold, self.app.state.turn_number
                self.app.ready_handoff()
                self.assertEqual(self.app.viewer_id, "a")
                self.app.set_display_options(speed="fast", sound=True)
                self.assertEqual(self.app.state.settings.display_speed, "normal")
                self.assertFalse(self.app._apply_action(game.Action("recruit", 0,
                                   target=self.app.state.factions[0].start)).ok)
                capture_release.set()
                self.wait_until(started.is_set, 2, "Detached writer did not begin")
                self.assertFalse(self.app.saving_active)
                self.assertEqual(self.app.viewer_id, 0)
                self.assertFalse(self.app.handoff_active)
                self.assertEqual(self.app.state.settings.display_speed, "fast")
                self.assertTrue(self.app.state.settings.sound_enabled)
                result = self.app._apply_action(game.Action("recruit", 0,
                                   target=self.app.state.factions[0].start))
                self.assertTrue(result.ok)
                self.assertEqual(self.app.state.factions[0].gold, gold - result.cost)
                self.assertEqual(self.app.state.turn_number, turn)
                release.set()
                self.wait_autosave()
        finally:
            capture_release.set()
            release.set()
        self.assertNotEqual(worker_names[0], threading.current_thread().name)
        self.assertEqual(snapshots[0], snapshots[1])
        saved = self.app._autosaves.load_latest()
        self.assertEqual(saved.state.factions[0].gold, gold)
        self.assertEqual(saved.state.turn_number, turn)
        self.assertEqual(saved.state.settings.display_speed, "normal")

    def test_async_old_generation_write_never_resumes_or_saves_replacement_game(self):
        path = self.app.save_dir / "human-checkpoint.json"
        self.assertTrue(self.save_and_wait(path))
        started, release = threading.Event(), threading.Event()
        real_save = self.app._autosaves.save
        manager = self.app._autosaves
        captured = []
        def delayed(state, presentation):
            captured.append(state)
            started.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release its writer")
            return real_save(state, presentation)
        try:
            with patch.object(manager, "save", side_effect=delayed):
                self.app.end_turn()
                self.wait_until(started.is_set, 2, "Detached writer did not begin")
                old = captured[0]
                self.assertIsNot(old, self.app.state)
                self.app.reset_game(64)
                self.assertTrue(self.load_and_wait(path))
                replacement = self.app.state
                self.assertIsNot(replacement, old)
                release.set()
                self.wait_autosave()
                self.pump(.06)
        finally:
            release.set()
        self.assertIs(self.app.state, replacement)
        self.assertEqual((self.app.actor, self.app.state.turn_number, self.app.gold), (1, 1, 6))
        saved = manager.load_latest()
        self.assertEqual(saved.state.turn_number, 2)
        self.assertEqual(saved.state.current_actor, 2)
        self.assertFalse(self.app.saving_active)
        self.assertIsNone(self.app._ai_after)

    def test_async_autosave_failure_preserves_previous_slot_and_playability(self):
        self.app.reset_game(64, factions=[game.Faction(1, "Первый"), game.Faction(2, "Второй")])
        manager = self.app._autosaves
        existing = manager.save(self.app.state, self.app._presentation())
        before = existing.read_bytes()
        with patch.object(manager, "save", side_effect=OSError("test background write failure")):
            self.app.end_turn()
            self.app.ready_handoff()
            self.wait_autosave()
        self.assertEqual(existing.read_bytes(), before)
        self.assertFalse(self.app.saving_active)
        self.assertFalse(self.app.handoff_active)
        self.assertEqual(self.app.viewer_id, 2)
        self.assertEqual(self.app.state.factions[2].gold, 7)
        self.assertTrue(self.app._apply_action(game.Action("recruit", 2,
                           target=self.app.state.factions[2].start)).ok)

    def test_async_autosave_keeps_camera_resize_hover_active_without_mutating_snapshot(self):
        cfg = game.GameSettings(map_size=64, seed="async-camera", ruin_density=0, sound_enabled=False)
        self.app.reset_game(settings=cfg, factions=[game.Faction(1, "Вы"), game.Faction(2, "Бот", "bot")])
        self.app.save_bookmark()
        started, release = threading.Event(), threading.Event()
        snapshots = []
        real_save = self.app._autosaves.save
        def delayed(state, presentation):
            snapshots.append(saves.dumps_game(state, presentation))
            started.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release its writer")
            snapshots.append(saves.dumps_game(state, presentation))
            return real_save(state, presentation)
        try:
            with patch.object(self.app._autosaves, "save", side_effect=delayed), \
                    patch.object(self.app, "_schedule_plan_step"), patch.object(self.app, "_schedule_ai_run"):
                self.app.end_turn()
                self.wait_until(started.is_set, 2, "Detached writer did not begin")
                self.assertFalse(self.app.saving_active)
                old_x = self.app.camera.x
                self.app.on_minimap_click(SimpleNamespace(x=110, y=110))
                self.app.on_wheel(SimpleNamespace(x=200, y=180, delta=-120))
                self.app._set_hover((20, 20))
                self.root.geometry("1000x700+40+40")
                self.pump(.04)
                self.assertGreater(self.app.camera.x, old_x)
                self.assertEqual(self.app.camera.width, self.app.canvas.winfo_width())
                gold, rng = self.app.ai_gold, self.app.state.rng_ai.getstate()
                result = self.app._apply_action(game.Action("recruit", 2,
                                           target=self.app.state.factions[2].start))
                self.assertTrue(result.ok)
                self.assertEqual(self.app.ai_gold, gold - result.cost)
                self.assertEqual(self.app.state.rng_ai.getstate(), rng)
                release.set()
                self.wait_autosave()
        finally:
            release.set()
        self.assertEqual(snapshots[0], snapshots[1])
        saved = self.app._autosaves.load_latest()
        self.assertEqual(saved.state.factions[2].gold, gold)

    def test_shutdown_cancels_even_unopened_start_dialog_and_legacy_entry_delegates(self):
        import runpy
        root = tk.Tk()
        root.withdraw()
        game_app = game.StrategyGame(root, prompt_new_game=True, maximize=False,
                                     save_dir=self.app.save_dir / "shutdown")
        self.assertTrue(root.tk.call("after", "info"))
        game_app.close()
        self.assertFalse(root.tk.call("after", "info"))
        with patch.object(game, "main") as main:
            runpy.run_path(str(Path(__file__).with_name("neiroset (1).py")), run_name="__main__")
            main.assert_called_once_with()

    def test_ai_planning_yields_to_event_loop_on_large_territory(self):
        board = self.plain_board(150)
        for r in range(150):
            for c in range(150):
                if (r, c) != (0, 0):
                    board.owner[r][c] = game.AI
                    board.power[r][c] = 1
        board.rebuild_statistics()
        markers = []
        self.end_turn()
        self.root.after(5, lambda: markers.append(self.app.ai_busy))
        self.pump(.08)
        self.assertEqual(markers, [True])
        self.assertTrue(self.app.ai_busy)
        self.app.reset_game()

    def test_ai_remains_responsive_and_pays_income(self):
        self.app.ai_gold = 24
        old_gold = self.app.gold
        markers, moved = [], []
        def marker():
            markers.append(time.monotonic())
            if self.app.ai_busy:
                self.root.after(10, marker)
        def move():
            self.app.camera.pan(150, 100)
            self.app.on_wheel(SimpleNamespace(x=200, y=200, delta=-120))
            moved.append(self.app.camera.x)
            self.app.on_left_click(self.event(0, 0))
        self.end_turn()
        self.root.after(5, marker)
        self.root.after(25, move)
        deadline = time.monotonic() + 8
        while self.app.ai_busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertFalse(self.app.ai_busy)
        self.assertEqual(self.app.turn, 2)
        self.assertEqual(self.app.gold, old_gold + self.app.board.calc_income(game.PLAYER))
        self.assertGreater(len(markers), 20)
        self.assertTrue(moved)
        self.assertGreater(moved[0], 0)
        self.assertIsNone(self.app.selected)
        gaps = [b - a for a, b in zip(markers, markers[1:])]
        self.assertLess(max(gaps), .5)
        print(f"\nAI turn with autosaves: maximum GUI heartbeat gap {max(gaps):.3f}s")

    def test_complete_ai_turn_all_sizes(self):
        for size in game.MAP_SIZES:
            with self.subTest(size=size):
                self.app.reset_game(size)
                self.end_turn()
                deadline = time.monotonic() + 4
                while self.app.ai_busy and time.monotonic() < deadline:
                    self.root.update()
                    time.sleep(.002)
                self.assertFalse(self.app.ai_busy)
                self.assertEqual(self.app.turn, 2)
                self.assertEqual(self.app.gold, 7)
                self.assertGreaterEqual(self.app.board.count_cells(game.AI), 1)

    def test_restart_cancels_ai_and_float_callbacks(self):
        self.app.add_float_text(0, 0, "+1")
        old_generation = self.app._generation
        self.end_turn()
        self.app.reset_game(150)
        self.app._run_ai_step(deque([("capture", (149, 148))]), old_generation)
        self.app._plan_ai_step(old_generation)
        self.pump(.28)
        self.assertEqual((self.app.turn, self.app.gold, self.app.ai_gold), (1, 6, 6))
        self.assertFalse(self.app.ai_busy)
        self.assertEqual(self.app.board.count_cells(game.AI), 1)
        self.assertEqual(self.app.float_texts, [])
        self.assertIsNone(self.app._ai_after)
        self.assertIsNone(self.app._float_after)


if __name__ == "__main__":
    unittest.main()
