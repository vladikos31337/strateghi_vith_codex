"""Explicit real-Tk checks for the menu, pause boundaries and private loading."""
import copy
import os
import random
import tempfile
import subprocess
import sys
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from strategy.main_menu import GameApplication
from strategy.configuration import NewGameConfig
from strategy.model import BoardModel, GameState, Faction
from strategy.settings import GameSettings
from strategy.statistics import ensure_stats
from strategy import persistence as saves
from strategy import ui as ui_module


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1", "Explicit Tk GUI run required")
class YellowMenuTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.errors = []
        self.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.app = GameApplication(self.root, save_dir=self.tmp.name, maximize=False)
        self.info = patch.object(ui_module.messagebox, "showinfo")
        self.sound = patch.object(ui_module, "play_sound")
        self.info.start()
        self.sound.start()
        self.root.update()

    def tearDown(self):
        self.app.close()
        deadline = time.monotonic() + 8
        while self.root.tk.call("after", "info") and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.info.stop()
        self.sound.stop()
        self.assertFalse(self.root.tk.call("after", "info"))
        self.tmp.cleanup()
        self.assertEqual(self.errors, [])

    def pump(self, seconds=.03):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)

    def until(self, condition, timeout=8):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.002)
        self.assertTrue(condition(), self.app.status.get())

    def saves_idle(self):
        service = getattr(self.app, "_io_coordinator", None)
        return service is None or not service.jobs

    def loads_idle(self):
        service = self.app._load_service
        return service is None or service.active is None and service.pending is None

    def game(self):
        cfg = NewGameConfig(map_size=64, seed="menu-tests", mountain_density=0,
                            mine_density=0, ruin_density=0, display_speed="fast", sound_enabled=False)
        state = cfg.prepare()
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {}), source="new"))
        self.app.session.autosave_enabled = False
        self.root.update()
        return self.app.session

    @staticmethod
    def bot_state():
        settings = GameSettings(map_size=32, seed="paused-bot", mountain_density=0, mine_density=0,
                                ruin_density=0, fog_enabled=True, pillage_loot=0,
                                rules_version=1, forest_density=0, swamp_density=0, river_density=0,
                                supply_enabled=False, upkeep_enabled=False, isolation_attrition=False,
                                display_speed="fast", sound_enabled=False)
        board = BoardModel(settings=settings, faction_ids=(0, "bot"))
        board.starts = {0: (31, 31), "bot": (3, 3)}
        board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
        for owner, cell in board.starts.items():
            board.set_owner(*cell, owner)
            board.set_power(*cell, 3)
        state = GameState(board, factions=[Faction(0, "Человек", gold=7, start=(31, 31)),
                                           Faction("bot", "ИИ", "bot", gold=90,
                                                   difficulty="tactician", personality="economist", start=(3, 3))],
                          current_index=1, rng_ai=random.Random(17))
        ensure_stats(state)
        return state

    def test_startup_and_tabbed_draft_create_no_hidden_world(self):
        self.assertIsNone(self.app.session)
        with patch.object(GameState, "new_game", side_effect=AssertionError("Hidden game")) as factory:
            self.app.new_game()
            editor = self.app.new_game_editor
            cfg = editor.collect()
            self.assertEqual((cfg.map_size, cfg.start_mode, cfg.placement_mode, cfg.mode),
                             (100, "district", "close", "single"))
            self.assertEqual((len(cfg.human_names), len(cfg.bots), cfg.bots[0].difficulty,
                              cfg.bots[0].personality, cfg.fog_enabled), (1, 1, "tactician", "aggressor", True))
            self.assertEqual(len(editor.notebook.tabs()), 3)
            self.assertEqual(editor.bot_slots[0][1].get(), "Тактик")
            self.assertEqual(editor.bot_slots[0][2].get(), "Агрессор")
            self.assertIn("Район / Близко", editor.summary.get())
            self.root.update()
            factory.assert_not_called()
        editor.cancel()
        self.assertIsNone(self.app.session)

    def test_default_main_runs_menu_only_loop_and_closes_cleanly(self):
        script = '''
import tempfile
from unittest.mock import patch
import strategy.ui as ui
import strategy.main_menu as menu
roots, applications, errors = [], [], []
real_root, real_application = ui.tk.Tk, menu.GameApplication
def root_factory():
    root = real_root()
    root.attributes('-alpha', 0)
    root.report_callback_exception = lambda *error: errors.append(error)
    roots.append(root)
    return root
with tempfile.TemporaryDirectory() as directory:
    def application(root):
        instance = real_application(root, save_dir=directory, maximize=False)
        applications.append(instance)
        def finish():
            assert instance.session is None
            instance.close()
        root.after(100, finish)
        return instance
    with patch.object(ui.tk, 'Tk', side_effect=root_factory), \\
         patch.object(menu, 'GameApplication', side_effect=application), \\
         patch.object(ui, 'StrategyGame', side_effect=AssertionError('Hidden session')), \\
         patch.object(ui, 'BoardModel', side_effect=AssertionError('Hidden board')):
        ui.main()
assert len(applications) == 1 and not errors
assert not roots[0].tk.call('after', 'info')
print('main loop menu only: OK')
'''
        result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).parent,
                                capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("main loop menu only: OK", result.stdout)

    def test_setup_modes_invalid_counts_apply_all_typed_seed_and_footer(self):
        self.app.new_game()
        editor = self.app.new_game_editor
        for mode, humans, bots in (("single", 1, 1), ("single", 1, 7), ("hotseat", 2, 0), ("hotseat", 2, 6)):
            editor.vars["mode"].set(mode)
            editor.vars["human_count"].set(str(humans))
            editor.vars["bot_count"].set(str(bots))
            cfg = editor.collect()
            self.assertEqual((len(cfg.human_names), len(cfg.bots)), (humans, bots))
        editor.all_difficulty.set("novice")
        editor.all_personality.set("economist")
        editor.apply_all()
        self.assertTrue(all(bot.difficulty == "novice" and bot.personality == "economist" for bot in editor.collect().bots))
        with patch.object(GameState, "new_game", side_effect=AssertionError("Invalid draft generated")) as factory:
            for mode, humans, bots in (("single", "0", "1"), ("hotseat", "3", "1"),
                                       ("hotseat", "4", "1"), ("single", "1", "0"),
                                       ("hotseat", "2", "7"), ("single", "bad", "1")):
                editor.vars["mode"].set(mode)
                editor.vars["human_count"].set(humans)
                editor.vars["bot_count"].set(bots)
                editor.start()
                editor.apply_all()
                self.assertTrue(editor.error.get())
                self.assertIsNone(self.app.session)
            factory.assert_not_called()
        editor.vars["mode"].set("single")
        editor.vars["human_count"].set("1")
        editor.vars["bot_count"].set("7")
        editor.vars["seed"].set("123")
        self.assertEqual(editor.collect().seed, 123)
        editor.vars["seed"].set('"123"')
        self.assertEqual(editor.collect().seed, "123")
        editor.window.geometry("860x560")
        self.root.update()
        for widget in (editor.start_button, editor.back_button):
            self.assertGreaterEqual(widget.winfo_rooty(), editor.window.winfo_rooty())
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(),
                                 editor.window.winfo_rooty() + editor.window.winfo_height() + 2)
        self.assertGreater(editor.notebook.winfo_height(), 100)
        editor.cancel()

    def test_cancel_and_failed_candidate_preserve_exact_paused_session(self):
        session = self.game()
        state, original = session.state, saves.dumps_game(session.state)
        self.app.new_game()
        editor = self.app.new_game_editor
        editor.cancel()
        self.assertIs(session.state, state)
        self.assertTrue(session.paused)
        self.assertEqual(saves.dumps_game(state), original)
        self.app.new_game()
        editor = self.app.new_game_editor
        with patch.object(NewGameConfig, "prepare", side_effect=ValueError("test impossible placement")):
            editor.start()
            self.until(lambda: not editor.busy)
        self.assertIn("test impossible placement", editor.error.get())
        self.assertTrue(editor.window.winfo_exists())
        self.assertIs(session.state, state)
        self.assertEqual(saves.dumps_game(state), original)
        editor.cancel()
        self.app.resume()
        self.assertFalse(session.paused)
        self.assertEqual(saves.dumps_game(state), original)

    def test_pause_accepted_bot_save_mainmenu_and_exact_queue_resume(self):
        state = self.bot_state()
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": 0})))
        session = self.app.session
        session.autosave_enabled = False
        with patch.object(session, "_schedule_ai_run"):
            self.app.resume()
            self.until(lambda: "pending_plan" in state.ai_memory.get("bot", {}))
        self.app.show_pause()
        self.assertTrue(session.ai_busy)
        self.assertEqual(state.ai_memory["bot"]["pending_plan"]["cursor"], 0)
        before, remaining = saves.dumps_game(state), state.ai_memory["bot"]["turn_context"]["remaining"]
        path = Path(self.tmp.name) / "paused-queue.json"
        self.assertTrue(self.app.save_session(path))
        self.until(lambda: path.exists() and self.saves_idle())
        self.pump(.06)
        self.assertEqual(saves.dumps_game(state), before)
        self.assertIsNone(session._ai_after)
        self.app.show_main()
        self.app.new_game()
        self.app.new_game_editor.cancel()
        self.assertIs(self.app.session.state, state)
        self.app.continue_game()
        self.until(lambda: not session.ai_busy)
        complete = saves.dumps_game(state)
        self.assertEqual((state.current_actor, state.turn_number, state.factions[0].gold), (0, 2, 8))
        self.app.load_path(path)
        self.until(lambda: session.state is not state)
        self.assertTrue(session.paused)
        self.assertEqual(session.state.ai_memory["bot"]["turn_context"]["remaining"], remaining)
        self.assertEqual(session.state.ai_memory["bot"]["pending_plan"]["cursor"], 0)
        self.app.resume()
        self.until(lambda: not session.ai_busy)
        self.assertEqual(saves.dumps_game(session.state), complete)

    def test_pause_route_checkpoint_preserves_fixed_n_and_no_income(self):
        session = self.game()
        who = session.actor
        for cell, power in (((10, 10), 8), ((10, 11), 4), ((10, 12), 2)):
            session.board.set_owner(*cell, who)
            session.board.set_power(*cell, power)
        gold, turn, rng = session.state.factions[who].gold, session.state.turn_number, session.state.rng_ai.getstate()
        self.assertTrue(session.issue_route((10, 10), (10, 12), 5).ok)
        session._cancel_after("_orders_after")
        session._orders_tick(session._generation, session.state)
        self.app.show_pause()
        self.assertEqual([session.board.power[10][c] for c in (10, 11, 12)], [3, 9, 2])
        path = Path(self.tmp.name) / "paused-route.json"
        self.assertTrue(self.app.save_session(path))
        self.until(lambda: path.exists() and self.saves_idle())
        self.pump(.05)
        self.assertEqual([session.board.power[10][c] for c in (10, 11, 12)], [3, 9, 2])
        self.app.resume()
        self.until(lambda: not session.orders.active)
        self.assertEqual([session.board.power[10][c] for c in (10, 11, 12)], [3, 4, 7])
        old = session.state
        self.app.load_path(path)
        self.until(lambda: session.state is not old)
        self.assertTrue(session.paused)
        self.assertEqual([session.board.power[10][c] for c in (10, 11, 12)], [3, 9, 2])
        self.app.resume()
        self.until(lambda: not session.orders.active)
        self.assertEqual([session.board.power[10][c] for c in (10, 11, 12)], [3, 4, 7])
        self.assertEqual((session.state.factions[who].gold, session.state.turn_number,
                          session.state.rng_ai.getstate()), (gold, turn, rng))

    def test_loaded_four_humans_ready_precedes_private_draw_and_changes_no_authority(self):
        settings = GameSettings(map_size=16, seed="old-hotseat", fog_enabled=False, ruin_density=0)
        ids = ("a", 0, "0", 7)
        board = BoardModel(settings=settings, faction_ids=ids)
        factions = []
        for index, who in enumerate(ids):
            cell = board.starts[who]
            board.set_owner(*cell, who)
            board.set_power(*cell, 3)
            factions.append(Faction(who, f"Человек {who}", gold=98765 if who == "a" else 40 + index, start=cell))
        state = GameState(board, factions=factions, current_index=1)
        ensure_stats(state)
        authority = (state.current_index, state.turn_number, state.rng_ai.getstate(),
                     {who: faction.gold for who, faction in state.factions.items()})
        render_patch = patch.object(ui_module.MapRenderer, "render_map", autospec=True,
                                    side_effect=ui_module.MapRenderer.render_map)
        render = render_patch.start()
        self.addCleanup(render_patch.stop)
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": "a"})))
        session = self.app.session
        self.assertTrue(session.handoff_active)
        self.assertEqual(state.phase, "human")
        render.assert_not_called()
        self.assertEqual(session.renderer.tiles, {})
        self.assertIsNone(session.renderer.overview_photo)
        self.assertIsNone(session._mini_photo)
        self.assertEqual(session.gold_lbl.cget("text"), "")
        self.assertEqual(len(state.factions), 4)
        self.assertTrue(all(f.controller == "human" for f in state.factions.values()))
        self.app.resume()
        self.pump()
        self.assertTrue(session.handoff_active)
        render.assert_not_called()
        self.assertEqual(session.renderer.tiles, {})
        session.ready_btn.invoke()
        self.root.update()
        self.assertEqual(session.viewer_id, 0)
        self.assertFalse(session.handoff_active)
        self.assertEqual(state.phase, "human")
        self.assertEqual((state.current_index, state.turn_number, state.rng_ai.getstate(),
                          {who: faction.gold for who, faction in state.factions.items()}), authority)
        render.assert_called()
        self.assertTrue(session.renderer.tiles)

    def test_autosave_completion_respects_pause_and_corrupt_load_keeps_session(self):
        session = self.game()
        session.autosave_enabled = True
        started, release = threading.Event(), threading.Event()
        real_save = session._autosaves.save
        def delayed(state, presentation):
            started.set()
            if not release.wait(5):
                raise TimeoutError("Test worker not released")
            return real_save(state, presentation)
        try:
            with patch.object(session._autosaves, "save", side_effect=delayed):
                session.end_turn()
                self.until(started.is_set, timeout=2)
                self.app.show_pause()
                unchanged = saves.dumps_game(session.state)
                release.set()
                self.until(self.saves_idle)
                self.assertTrue(session.paused)
                self.assertIsNone(session._ai_after)
                self.assertEqual(saves.dumps_game(session.state), unchanged)
        finally:
            release.set()
        state = session.state
        corrupt = Path(self.tmp.name) / "bad.json"
        corrupt.write_text("{broken", encoding="utf-8")
        self.app.load_path(corrupt)
        self.until(self.loads_idle)
        self.assertIs(session.state, state)
        self.assertTrue(session.paused)
        self.assertIn("отменена", self.app.status.get())

    def test_continue_falls_back_to_valid_save_and_catalog_has_real_metadata(self):
        state = self.bot_state()
        manager = saves.AutoSaveManager(self.tmp.name)
        valid = manager.save(state, {"viewer_id": 0})
        latest = manager.save(state, {"viewer_id": 0})
        latest.write_text("broken", encoding="utf-8")
        self.app.continue_game()
        self.until(lambda: self.app.session is not None)
        self.assertTrue(self.app.session.paused)
        self.assertIn("Повреждённое", self.app.status.get())
        self.app.load_catalog()
        self.until(self.loads_idle)
        def children(widget):
            for child in widget.winfo_children():
                yield child
                yield from children(child)
        tree = next(widget for widget in children(self.app._dialog) if widget.winfo_class() == "Treeview")
        rows = {tree.item(item, "text"): tree.item(item, "values") for item in tree.get_children()}
        self.assertEqual(rows[valid.name][1:], ("32×32", "1 чел. / 1 ИИ", "1"))
        self.assertEqual(rows[latest.name][1], "повреждено")
        self.app._close_dialog()

    def test_escape_focus_and_fullscreen_do_not_bypass_pause_or_ready(self):
        session = self.game()
        session.canvas.focus_force()
        self.root.update()
        session.canvas.event_generate("<F11>")
        self.root.update()
        self.assertTrue(session._fullscreen)
        session.canvas.event_generate("<Escape>")
        self.root.update()
        self.assertFalse(session._fullscreen)
        self.assertTrue(session.paused)
        self.app.resume()
        session._spy_target_mode = True
        session.canvas.event_generate("<Escape>")
        self.root.update()
        self.assertFalse(session._spy_target_mode)
        self.assertFalse(session.paused)
        session.canvas.event_generate("<Escape>")
        self.root.update()
        self.assertTrue(session.paused)
        self.assertTrue(self.app.frame.winfo_ismapped())
        self.app.resume()
        self.app.new_game()
        editor = self.app.new_game_editor
        before = (session.camera.x, session.camera.y, saves.dumps_game(session.state))
        entry = next(widget for widget in editor.players.winfo_children() if widget.winfo_class() == "TEntry")
        entry.focus_force()
        self.root.update()
        entry.event_generate("<KeyPress>", keycode=87)
        self.root.update()
        self.assertEqual((session.camera.x, session.camera.y, saves.dumps_game(session.state)), before)
        editor.window.event_generate("<Escape>")
        self.root.update()
        self.assertIsNone(self.app._dialog)
        self.assertTrue(session.paused)

    def test_all_four_new_modes_start_real_parties(self):
        for mode, humans, bots in (("single", 1, 1), ("single", 1, 7), ("hotseat", 2, 0), ("hotseat", 2, 6)):
            with self.subTest(mode=mode, humans=humans, bots=bots):
                previous = self.app.session.state if self.app.session is not None else None
                self.app.new_game()
                editor = self.app.new_game_editor
                for name, value in (("mode", mode), ("human_count", str(humans)), ("bot_count", str(bots)),
                                     ("map_size", 64), ("seed", f"start-{humans}-{bots}")):
                    editor.vars[name].set(value)
                editor.start_button.invoke()
                self.until(lambda: self.app.session is not None and self.app.session.state is not previous)
                state = self.app.session.state
                self.assertEqual((sum(f.controller == "human" for f in state.factions.values()),
                                  sum(f.controller == "bot" for f in state.factions.values())), (humans, bots))
                self.assertEqual((state.board.size, state.settings.start_mode, state.settings.placement_mode),
                                 (64, "district", "close"))
                self.assertFalse(self.app.session.paused)
                self.assertEqual(state.turn_number, 1)

    def test_pause_partial_planning_saves_spent_work_without_income_or_rng_commit(self):
        state = self.bot_state()
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": 0})))
        session = self.app.session
        session.autosave_enabled = False
        self.app.resume()
        rng = state.rng_ai.getstate()
        for _ in range(50):
            session._cancel_after("_ai_after")
            session._plan_ai_step(session._generation)
            if state.ai_memory["bot"]["turn_context"]["spent"]:
                break
        self.assertIsNotNone(session._planner)
        self.app.show_pause()
        context = state.ai_memory["bot"]["turn_context"]
        self.assertGreater(context["spent"], 0)
        self.assertEqual(context["spent"] + context["remaining"], context["initial"])
        self.assertEqual(context["status"], "paused")
        self.assertIsNone(session._planner)
        self.assertIsNone(session._ai_after)
        self.assertEqual(state.rng_ai.getstate(), rng)
        remaining = context["remaining"]
        path = Path(self.tmp.name) / "paused-planning.json"
        self.assertTrue(self.app.save_session(path))
        self.until(lambda: path.exists() and self.saves_idle())
        self.app.load_path(path)
        self.until(lambda: session.state is not state)
        self.assertEqual(session.state.ai_memory["bot"]["turn_context"]["remaining"], remaining)
        self.assertEqual((session.state.turn_number, session.state.factions["bot"].gold,
                          session.state.rng_ai.getstate()), (1, 90, rng))
        self.app.resume()
        self.until(lambda: not session.ai_busy)
        self.assertEqual((session.state.turn_number, session.state.factions[0].gold), (2, 8))
        self.assertEqual(session.state.board.count_cells("bot"), 31)
        self.assertLessEqual(session.state.ai_memory["bot"]["turn_context"]["remaining"], remaining)

    def test_cancelled_load_job_cannot_replace_or_resume_current_session(self):
        session = self.game()
        state = session.state
        candidate = self.bot_state()
        started, release = threading.Event(), threading.Event()
        def delayed(_path, **options):
            started.set()
            if not release.wait(5):
                raise TimeoutError("Test load worker not released")
            return saves.LoadedGame(candidate, {})
        try:
            with patch.object(saves, "load_game", side_effect=delayed):
                self.app.load_path(Path(self.tmp.name) / "delayed.json")
                self.until(started.is_set, timeout=2)
                self.app.new_game()
                self.app.new_game_editor.cancel()
                release.set()
                self.until(self.loads_idle)
                self.pump(.06)
        finally:
            release.set()
        self.assertIs(session.state, state)
        self.assertTrue(session.paused)
        self.assertIsNone(session._ai_after)
        self.assertEqual(session.state.turn_number, 1)

    def test_legacy_handoff_normalizes_before_ready_without_advancing(self):
        settings = GameSettings(map_size=8, seed="legacy-ui-phase", ruin_density=0)
        board = BoardModel(settings=settings, faction_ids=("a", 0))
        for who, cell in board.starts.items():
            board.set_owner(*cell, who)
            board.set_power(*cell, 3)
        state = GameState(board, factions=[Faction("a", "Первый", gold=5), Faction(0, "Ноль", gold=11)],
                          current_index=1)
        ensure_stats(state)
        state.phase = "handoff"
        authority = (state.current_index, state.turn_number, state.rng_ai.getstate(),
                     {who: faction.gold for who, faction in state.factions.items()})
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": "a"})))
        session = self.app.session
        self.assertEqual(state.phase, "human")
        self.app.resume()
        self.assertTrue(session.handoff_active)
        session.ready_handoff()
        self.assertEqual(state.phase, "human")
        self.assertEqual((state.current_index, state.turn_number, state.rng_ai.getstate(),
                          {who: faction.gold for who, faction in state.factions.items()}), authority)
