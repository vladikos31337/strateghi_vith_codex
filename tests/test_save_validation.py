"""Persistence input limits and refusal before touching a valid old save."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from strategy.model import GameState
from strategy.settings import GameSettings
from strategy import persistence as storage


class SaveBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.state = GameState.new_game(GameSettings(map_size=8, seed="safe-input"))
        self.text = storage.dumps_game(self.state)

    def test_writer_and_reader_share_size_cap_and_failed_save_preserves_old_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "game.json"
            storage.save_game(path, self.state)
            before = path.read_bytes()
            with patch.object(storage, "MAX_BYTES", len(before) - 1):
                with self.assertRaises(storage.SaveError):
                    storage.loads_game(before)
                with self.assertRaises(storage.SaveError):
                    storage.save_game(path, self.state)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_event_cap_rejects_before_replacing_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "game.json"
            storage.save_game(path, self.state)
            before = path.read_bytes()
            self.state.emit("turn", self.state.current_actor, payload={"turn": 1})
            with patch.object(storage, "MAX_EVENTS", 0):
                with self.assertRaises(storage.SaveError):
                    storage.save_game(path, self.state)
            self.assertEqual(path.read_bytes(), before)

    def test_objects_and_callbacks_are_never_serialized(self):
        self.state.orders = [{"callback": lambda: None}]
        with self.assertRaises(storage.SaveError):
            storage.dumps_game(self.state)
        self.state.orders = []
        with self.assertRaises(storage.SaveError):
            storage.dumps_game(self.state, {"callback": lambda: None})

    def test_duplicate_keys_bad_encoding_and_fractional_version_are_rejected(self):
        for value in ('{"format":"one","format":"two"}', b"\xff\xfe", "\ud800", self.text[:30]):
            with self.subTest(value=repr(value)[:50]), self.assertRaises(storage.SaveError):
                storage.loads_game(value)
        for field in ("save_version",):
            document = json.loads(self.text)
            document[field] = 1.0
            with self.assertRaises(storage.SaveError):
                storage.loads_game(json.dumps(document))
        document = json.loads(self.text)
        document["rng"]["ai"][0] = 3.0
        with self.assertRaises(storage.SaveError):
            storage.loads_game(json.dumps(document))

    def test_unknown_extensions_and_deep_tagged_data_are_rejected(self):
        document = json.loads(self.text)
        document["extensions"]["unimplemented_magic"] = {"type": "map", "items": []}
        with self.assertRaises(storage.SaveError):
            storage.loads_game(json.dumps(document))
        document = json.loads(self.text)
        value = 0
        for _ in range(35):
            value = {"type": "list", "items": [value]}
        document["extensions"]["orders"] = value
        with self.assertRaises(storage.SaveError):
            storage.loads_game(json.dumps(document))

    def test_invalid_load_cannot_mutate_an_existing_state_or_run_a_turn(self):
        before = (self.state.turn_number, self.state.round_number, self.state.revision,
                  self.state.current_actor, self.state.factions[1].gold,
                  self.state.rng_ai.getstate(), tuple(map(tuple, self.state.board.owner)))
        document = json.loads(self.text)
        document["state"]["phase"] = "run_callback"
        with self.assertRaises(storage.SaveError):
            storage.loads_game(json.dumps(document))
        after = (self.state.turn_number, self.state.round_number, self.state.revision,
                 self.state.current_actor, self.state.factions[1].gold,
                 self.state.rng_ai.getstate(), tuple(map(tuple, self.state.board.owner)))
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
