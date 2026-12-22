"""Actual Tk integration; no user saves, and every writer is cleaned up."""
import tempfile
import os
import time
import tkinter as tk
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from strategy.main_menu import GameApplication
from strategy.model import GameState
from strategy.settings import GameSettings
from strategy.persistence import LoadedGame, load_game, save_game
from strategy.rules import Action


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1", "Explicit Tk GUI run required")
class OptimizedIOGUI(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.errors = []
        self.root.report_callback_exception = lambda kind, value, tb: self.errors.append(value)
        self.app = GameApplication(self.root, save_dir=self.directory / "saves", maximize=False,
                                   records_path=self.directory / "records.json")
        state = GameState.new_game(GameSettings(map_size=12, seed=17, mountain_density=0,
                                                mine_density=0, ruin_density=0))
        self.assertTrue(self.app.install_candidate(LoadedGame(state, {}), source="new"))
        self.game = self.app.session
        self.game.autosave_enabled = False
        self.root.update()

    def pump(self, predicate, timeout=5):
        deadline = time.perf_counter() + timeout
        while not predicate():
            if time.perf_counter() >= deadline:
                self.fail("Actual Tk did not reach expected I/O boundary")
            self.root.update()
            time.sleep(.001)
        self.root.update()

    def tearDown(self):
        try:
            if self.root.winfo_exists():
                self.app.close()
                deadline = time.perf_counter() + 5
                while time.perf_counter() < deadline:
                    try:
                        if not self.root.winfo_exists():
                            break
                        self.root.update()
                    except tk.TclError:
                        break
                    time.sleep(.001)
        except tk.TclError:
            pass
        self.temporary.cleanup()
        self.assertFalse(self.errors, self.errors)

    def test_manual_snapshot_releases_gameplay_before_writer_finishes(self):
        entered, release = Event(), Event()
        target = self.directory / "manual.json"
        actor = self.game.actor
        cell = self.game.state.factions[actor].start
        original_gold = self.game.state.factions[actor].gold
        original_power = self.game.board.power[cell[0]][cell[1]]
        def held_write(path, state, presentation):
            entered.set()
            if not release.wait(5):
                raise AssertionError("GUI test did not release its own writer")
            return save_game(path, state, presentation)
        try:
            with patch("strategy.io_ui_adapter.save_game", side_effect=held_write):
                self.assertTrue(self.game.request_save(target))
                self.pump(entered.is_set)
                self.assertFalse(self.game.saving_active)
                self.assertFalse(target.exists())
                result = self.game._apply_action(Action("recruit", actor, target=cell))
                self.assertTrue(result.ok, result.reason)
                release.set()
                self.pump(target.exists)
                saved = load_game(target).state
                self.assertEqual(saved.factions[actor].gold, original_gold)
                self.assertEqual(saved.board.power[cell[0]][cell[1]], original_power)
                self.assertEqual(self.game.board.power[cell[0]][cell[1]], original_power + 1)
        finally:
            release.set()

    def test_old_save_completion_cannot_replace_newer_load_status(self):
        entered, release = Event(), Event()
        target = self.directory / "manual.json"
        def held_write(path, state, presentation):
            entered.set()
            if not release.wait(5):
                raise AssertionError("GUI test did not release its writer")
            return save_game(path, state, presentation)
        try:
            with patch("strategy.io_ui_adapter.save_game", side_effect=held_write):
                self.assertTrue(self.game.request_save(target))
                self.pump(entered.is_set)
                # Another operation owns the foreground indicator. Its real
                # coordinator lifetime is used, not a string-only fake flag.
                load_entered, load_release = Event(), Event()
                def operation():
                    load_entered.set()
                    load_release.wait(5)
                    return None
                self.app._background(operation, lambda result: None)
                self.pump(load_entered.is_set)
                self.app.status.set("Проверка выбранного сохранения…")
                release.set()
                self.pump(target.exists)
                self.pump(lambda: not self.app._io_coordinator.jobs)
                self.assertEqual(self.app.status.get(), "Проверка выбранного сохранения…")
                self.assertIn("завершено", self.app._io_outcome_status.get())
                load_release.set()
        finally:
            release.set()
            if 'load_release' in locals():
                load_release.set()

    def test_explicit_pause_during_capture_discards_only_after_detachment(self):
        from strategy.io_snapshot import iter_capture_for_save
        entered, release = Event(), Event()
        def held_capture(state):
            entered.set()
            while not release.is_set():
                yield None
            return (yield from iter_capture_for_save(state))
        state = self.game.state
        actor = state.current_actor
        state.factions[actor].controller = "bot"
        self.game._begin_actor()
        self.game._cancel_after("_ai_after")
        self.game._plan_ai_step(self.game._generation)
        self.game._cancel_after("_ai_after")
        planner = self.game._planner
        self.assertIsNotNone(planner)
        remaining = state.ai_memory[actor]["turn_context"]["remaining"]
        rng = state.rng_ai.getstate()
        target = self.directory / "pause-during-capture.json"
        try:
            with patch("strategy.io_coordinator.iter_capture_for_save", side_effect=held_capture):
                self.assertTrue(self.game.request_save(target))
                self.pump(entered.is_set)
                self.app.show_pause()
                self.assertIs(self.game._planner, planner)
                release.set()
                self.pump(lambda: not self.app._io_coordinator.jobs)
                self.assertIsNone(self.game._planner)
                self.assertEqual(state.ai_memory[actor]["turn_context"]["status"], "paused")
                self.assertEqual(state.ai_memory[actor]["turn_context"]["remaining"], remaining)
                self.assertEqual(state.rng_ai.getstate(), rng)
                saved = load_game(target).state
                self.assertEqual(saved.ai_memory[actor]["turn_context"]["remaining"], remaining)
        finally:
            release.set()

    def test_hotseat_purges_auxiliary_save_text_and_old_viewer_paths(self):
        entered, release = Event(), Event()
        target = self.directory / "private-player-one-file.json"
        self.game.state.factions[2].controller = "human"
        def held_write(path, state, presentation):
            entered.set()
            if not release.wait(5):
                raise AssertionError("Privacy test did not release its writer")
            return save_game(path, state, presentation)
        try:
            with patch("strategy.io_ui_adapter.save_game", side_effect=held_write):
                self.assertTrue(self.game.request_save(target))
                self.pump(entered.is_set)
                self.app._io_outcome_status.set(target.name)
                self.game.save_result_status.set(target.name)
                self.game.end_turn()
                self.assertTrue(self.game.handoff_active)
                self.assertEqual(self.app._io_outcome_status.get(), "")
                self.assertEqual(self.game.save_result_status.get(), "")
                self.app.show_pause()
                self.app.resume()
                self.game.ready_handoff()
                self.assertEqual(self.game.viewer_id, 2)
                release.set()
                self.pump(lambda: not self.app._io_coordinator.jobs)
                self.assertTrue(target.exists(), self.app._io_outcome_status.get())
                self.assertNotIn(target.name, self.app.status.get())
                self.assertNotIn(target.name, self.app._io_outcome_status.get())
                self.assertNotIn(target.name, self.game.save_status.get())
                self.assertNotIn(target.name, self.game.save_result_status.get())
                self.assertEqual((self.game.actor, self.game.state.turn_number), (2, 2))
        finally:
            release.set()

    def test_standalone_hotseat_old_writer_error_is_generic_for_new_viewer(self):
        entered, release = Event(), Event()
        secret = "private-player-one-folder"
        self.game.application = None  # The supported direct StrategyGame path.
        self.game.state.factions[2].controller = "human"
        def held_failure(path, state, presentation):
            entered.set()
            if not release.wait(5):
                raise AssertionError("Standalone privacy test did not release its writer")
            raise OSError(secret)
        try:
            with patch("strategy.io_ui_adapter.save_game", side_effect=held_failure):
                self.assertTrue(self.game.request_save(self.directory / "standalone.json"))
                self.pump(entered.is_set)
                self.game.end_turn()
                self.assertTrue(self.game.handoff_active)
                self.game.ready_handoff()
                self.assertEqual(self.game.viewer_id, 2)
                release.set()
                self.pump(lambda: not self.root._io_coordinator.jobs)
                self.assertNotIn(secret, self.game.save_status.get())
                self.assertNotIn(secret, self.game.save_result_status.get())
                self.assertIn("не удалось", self.game.save_result_status.get())
        finally:
            release.set()


if __name__ == "__main__":
    unittest.main()
