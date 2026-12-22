"""Small wire-contract guards for the chunked encoder/GC performance change."""

import copy
import gc
import json
import tempfile
import unittest
import weakref
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from strategy.events import EventView, GameEvent
from strategy.intel import ensure_intel
from strategy.model import BoardModel, Faction, GameState, STATE_EXTENSION_FIELDS
from strategy.persistence import AutoSaveManager, SaveError, dumps_game, loads_game, save_game
from strategy.settings import GameSettings, SAVE_VERSION
from strategy.statistics import ensure_stats


def small_position():
    settings = GameSettings(map_size=8, seed="small-stream-contract", ruin_density=0,
                            fog_enabled=False, start_clear_radius=0)
    board = BoardModel(settings=settings, faction_ids=(0, "0", -7))
    for who, cell in ((0, (0, 0)), ("0", (7, 7)), (-7, (7, 0))):
        board.set_owner(*cell, who)
        board.set_power(*cell, 3)
    board.starts = {0: (0, 0), "0": (7, 7), -7: (7, 0)}
    state = GameState(board, factions=[Faction(0, "Ёлки"), Faction("0", "雪", "bot"),
                                       Faction(-7, "Mixed", "bot")])
    raw = {"text": "Кавычки \" и слеш \\ и строка\n\t雪",
           "mixed": {0: "number", "0": "string", (1, 2): [None, True, False, 2.25]},
           "tuple": (1, 2), "set": {3, 4}, "fset": frozenset({5, 6})}
    state.events.append(GameEvent(
        "reward", 0, (0, 0), raw,
        {0: EventView("reward", 0, (0, 0), raw), "0": EventView("hidden"), -7: EventView("hidden")}))
    raw["mixed"][0] = "MUTATED OUTSIDE SNAPSHOT"
    state.bookmarks = {0: {"user": {"x": .25, "y": .75, "zoom": .75}}}
    state.ai_memory = {0: {"future_payload": {0: "integer", "0": "text", (1, 2): [None, False]},
                           "tuple": (2, 3), "set": {4, 5}, "fset": frozenset({6, 7})}}
    state.touch()
    ensure_intel(state)
    ensure_stats(state, game_id="small-stream-contract-game")
    return state


def classic_pack(value):
    """Original v1 wire tags, independent of production stream helper."""
    if isinstance(value, Mapping):
        return {"type": "map", "items": [[classic_pack(k), classic_pack(v)] for k, v in value.items()]}
    if isinstance(value, (list, tuple, set, frozenset)):
        kind = ("tuple" if isinstance(value, tuple) else "frozenset" if isinstance(value, frozenset)
                else "set" if isinstance(value, set) else "list")
        return {"type": kind, "items": [classic_pack(item) for item in value]}
    return value


def classic_document(state, presentation):
    board = state.board
    return {
        "format": "tk-strategy-save", "save_version": SAVE_VERSION,
        "settings": asdict(state.settings),
        "board": {
            "size": board.size, "faction_ids": list(board.faction_ids),
            "owner": board.owner, "power": board.power, "terrain": board.terrain,
            "armies": classic_pack(board.armies), "next_lot_ids": classic_pack(board.next_lot_ids),
            "starts": [{"faction": who, "cell": cell} for who, cell in board.starts.items()],
            "towers": sorted(board.towers), "world_revision": board.world_revision,
            "repaired_mountains": board.repaired_mountains,
            "balanced_resources": board.balanced_resources,
            "resource_guarantees": classic_pack(board.resource_guarantees),
        },
        "factions": [asdict(state.factions[who]) for who in board.faction_ids],
        "state": {"turn_order": state.turn_order, "current_index": state.current_index,
                  "round_number": state.round_number, "turn_number": state.turn_number,
                  "revision": state.revision, "phase": state.phase},
        "rng": {"world": board.rng.getstate(), "ai": state.rng_ai.getstate()},
        "events": [{
            "kind": event.kind, "actor": event.actor, "cell": event.cell,
            "payload": classic_pack(event.payload),
            "views": [{"faction": who, "kind": view.kind, "actor": view.actor,
                       "cell": view.cell, "payload": classic_pack(view.payload)}
                      for who, view in event.views.items()],
        } for event in state.events],
        "extensions": {name: classic_pack(getattr(state, name, factory()))
                       for name, factory in STATE_EXTENSION_FIELDS.items()},
        "presentation": copy.deepcopy(presentation),
    }


class StreamWireContractTests(unittest.TestCase):
    def test_exact_utf8_bytes_match_classic_v1_with_typed_keys_and_private_snapshots(self):
        state = small_position()
        presentation = {"camera": {"x": .25, "y": .75, "zoom": .75}, "viewer_id": "0"}
        expected = json.dumps(classic_document(state, presentation), ensure_ascii=False,
                              allow_nan=False, separators=(",", ":")).encode("utf-8")
        actual = dumps_game(state, presentation).encode("utf-8")
        # The optional catalog header is new. Remove only that exact textual
        # field, without parsing/re-encoding any legacy world/event bytes.
        text = actual.decode("utf-8")
        marker = '"metadata":'
        start = text.index(marker)
        metadata, end = json.JSONDecoder().raw_decode(text, start + len(marker))
        self.assertEqual(text[end], ",")
        self.assertEqual(metadata["map_size"], 8)
        self.assertEqual([(item["id"], item["name"], item["controller"])
                          for item in metadata["factions"]],
                         [(0, "Ёлки", "human"), ("0", "雪", "bot"), (-7, "Mixed", "bot")])
        self.assertEqual(metadata["turn_number"], state.turn_number)
        legacy_bytes = (text[:start] + text[end + 1:]).encode("utf-8")
        self.assertEqual(legacy_bytes, expected)
        loaded = loads_game(actual)
        self.assertEqual(tuple(loaded.state.factions), (0, "0", -7))
        self.assertEqual(loaded.state.ai_memory, state.ai_memory)
        self.assertEqual(loaded.state.events, state.events)
        self.assertEqual(loaded.state.events[0].payload["mixed"][0], "number")
        self.assertEqual(loaded.state.events[0].for_faction("0").kind, "hidden")
        self.assertEqual(dict(loaded.state.events[0].for_faction("0").payload), {})

    def test_legacy_generator_two_still_reads_without_regeneration_and_resaves_two(self):
        state = small_position()
        document = classic_document(state, {})
        document["save_version"] = 1
        document["settings"]["save_version"] = 1
        document["settings"]["rules_version"] = 1
        document["settings"]["generator_version"] = 2
        document["board"].pop("armies")
        document["board"].pop("next_lot_ids")
        for field in ("unit_type", "start_mode", "district_size", "ruin_density", "ruin_gold",
                      "ruin_reinforcements", "ruin_intel_radius", "pillage_loot", "pillage_turns"):
            document["settings"].pop(field, None)
        with patch.object(BoardModel, "setup", side_effect=AssertionError("decoder regenerated world")):
            loaded = loads_game(json.dumps(document, ensure_ascii=False)).state
        self.assertEqual(loaded.settings.generator_version, 2)
        self.assertEqual(loaded.board.power, state.board.power)
        self.assertEqual(loads_game(dumps_game(loaded)).state.settings.generator_version, 2)

    def test_invalid_live_state_and_late_unsupported_payload_never_replace_old_target(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.json"
            save_game(path, small_position())
            original = path.read_bytes()
            invalid = small_position()
            invalid.board.set_power(0, 0, 0)
            with patch("strategy.persistence.os.replace") as replace_file:
                with self.assertRaises(SaveError):
                    save_game(path, invalid)
                replace_file.assert_not_called()
            self.assertEqual(path.read_bytes(), original)
            late = small_position()
            late.ai_memory[0]["future_payload"]["unsupported"] = object()
            with self.assertRaises(SaveError):
                save_game(path, late)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(set(Path(directory).iterdir()), {path})

    def test_writer_still_uses_the_same_reader_preflight_before_replacement(self):
        import strategy.persistence as persistence
        actual_reader = persistence._decode_document
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.json"
            with patch("strategy.persistence._decode_document", wraps=actual_reader) as reader:
                save_game(path, small_position())
                self.assertEqual(reader.call_count, 1)
            original = path.read_bytes()
            invalid = small_position()
            invalid.board.set_power(0, 0, 0)
            with patch("strategy.persistence._decode_document", wraps=actual_reader) as reader, \
                 patch("strategy.persistence.os.replace") as replace_file:
                with self.assertRaises(SaveError):
                    save_game(path, invalid)
                self.assertEqual(reader.call_count, 1)
                replace_file.assert_not_called()
            self.assertEqual(path.read_bytes(), original)

    def test_limit_counts_utf8_bytes_and_fails_before_replace(self):
        state = small_position()
        encoded = dumps_game(state).encode("utf-8")
        self.assertGreater(len(encoded), len(encoded.decode("utf-8")))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.json"
            save_game(path, state)
            original = path.read_bytes()
            with patch("strategy.persistence.MAX_BYTES", len(encoded) - 1), \
                 patch("strategy.persistence.os.replace") as replace_file:
                with self.assertRaises(SaveError):
                    save_game(path, state)
                replace_file.assert_not_called()
            self.assertEqual(path.read_bytes(), original)

    def test_gc_enabled_state_is_restored_on_success_validation_and_replace_failure(self):
        initial = gc.isenabled()
        try:
            for enabled in (True, False):
                gc.enable() if enabled else gc.disable()
                state = small_position()
                dumps_game(state)
                self.assertEqual(gc.isenabled(), enabled)
                state.board.set_power(0, 0, 0)
                with self.assertRaises(SaveError):
                    dumps_game(state)
                self.assertEqual(gc.isenabled(), enabled)
                with tempfile.TemporaryDirectory() as directory:
                    with patch("strategy.persistence.os.replace", side_effect=OSError("test replace")):
                        with self.assertRaises(OSError):
                            save_game(Path(directory) / "fail.json", small_position())
                    self.assertEqual(gc.isenabled(), enabled)
        finally:
            gc.enable() if initial else gc.disable()

    def test_cold_autosave_validates_old_slots_without_retaining_three_loaded_worlds(self):
        state = small_position()
        with tempfile.TemporaryDirectory() as directory:
            warm = AutoSaveManager(directory)
            for _ in range(3):
                warm.save(state)
            cold = AutoSaveManager(directory)
            import strategy.persistence as persistence
            actual_load, actual_dumps = persistence.load_game, persistence.dumps_game
            observed = []
            def tracked_load(path):
                loaded = actual_load(path)
                observed.append(weakref.ref(loaded.state))
                return loaded
            def verify_before_new_encoding(current, presentation=None):
                self.assertEqual(len(observed), 3)  # Все старые прошли настоящий reader.
                self.assertTrue(all(reference() is None for reference in observed),
                                "Autosave kept decoded old worlds while encoding the new one")
                return actual_dumps(current, presentation)
            with patch("strategy.persistence.load_game", side_effect=tracked_load), \
                 patch("strategy.persistence.dumps_game", side_effect=verify_before_new_encoding):
                cold.save(state)


if __name__ == "__main__":
    unittest.main()
