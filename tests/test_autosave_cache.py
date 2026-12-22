"""Warm autosave metadata reuse does not skip changed-file validation."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from strategy.model import GameState
from strategy.settings import GameSettings
from strategy import persistence as saves


class AutosaveCacheTests(unittest.TestCase):
    def state(self):
        return GameState.new_game(GameSettings(map_size=8, seed="slot-cache", ruin_density=0))

    def test_warm_unchanged_slots_are_not_reloaded_but_load_latest_still_validates(self):
        state = self.state()
        with tempfile.TemporaryDirectory() as directory:
            manager = saves.AutoSaveManager(directory)
            for _ in range(3):
                manager.save(state)
            with patch.object(saves, "load_game", side_effect=AssertionError("warm reload")):
                manager.save(state)
            with patch.object(saves, "load_game", wraps=saves.load_game) as loader:
                newest = manager.load_latest()
                # Rank lightweight first-field hints, then completely validate
                # the selected newest slot. Corrupt-newest fallback is tested
                # below; unchanged older worlds need not be reconstructed.
                self.assertEqual(loader.call_count, 1)
            self.assertEqual(newest.autosave_sequence, 4)

    def test_stat_changed_corrupt_slot_is_validated_reused_and_latest_fallback_remains(self):
        state = self.state()
        with tempfile.TemporaryDirectory() as directory:
            manager = saves.AutoSaveManager(directory)
            paths = [manager.save(state) for _ in range(3)]
            paths[-1].write_text("{broken", encoding="utf-8")
            with patch.object(saves, "load_game", wraps=saves.load_game) as loader:
                replaced = manager.save(state)
                self.assertEqual(loader.call_count, 1)
            self.assertEqual(replaced, paths[-1])
            self.assertEqual(manager.load_latest().autosave_sequence, 4)
            replaced.write_text("{broken-again", encoding="utf-8")
            latest = manager.load_latest()
            self.assertEqual(latest.autosave_sequence, 2)
            self.assertIn(replaced, manager.skipped_paths)

    def test_failed_replace_does_not_cache_unwritten_sequence_or_lose_old_slot(self):
        state = self.state()
        with tempfile.TemporaryDirectory() as directory:
            manager = saves.AutoSaveManager(directory)
            for _ in range(3):
                manager.save(state)
            cache, old = copy.deepcopy(manager._slot_cache), {path: path.read_bytes() for path in manager.paths}
            with patch.object(saves.os, "replace", side_effect=OSError("disk failure")):
                with self.assertRaises(OSError):
                    manager.save(state)
            self.assertEqual(manager._slot_cache, cache)
            self.assertEqual({path: path.read_bytes() for path in manager.paths}, old)
            manager.save(state)
            self.assertEqual(manager.load_latest().autosave_sequence, 4)

    def test_sequence_prefix_is_valid_unique_json_and_final_cap_includes_metadata(self):
        state = self.state()
        with tempfile.TemporaryDirectory() as directory:
            manager = saves.AutoSaveManager(directory)
            plain = saves.dumps_game(state)
            with patch.object(saves, "MAX_BYTES", len(plain.encode("utf-8"))):
                with self.assertRaises(saves.SaveError):
                    manager.save(state)
            self.assertFalse(any(path.exists() for path in manager.paths))
            path = manager.save(state)
            loaded = saves.load_game(path)
            self.assertEqual(loaded.autosave_sequence, 1)
            self.assertEqual(loaded.state.board.power, state.board.power)
            self.assertTrue(path.read_text(encoding="utf-8").startswith('{"autosave_sequence":1,'))


if __name__ == "__main__":
    unittest.main()
