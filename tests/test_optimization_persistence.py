"""Private meaningful backend regressions; activate only with production GO."""
import copy
import gc
import json
import tempfile
import unittest
from concurrent.futures import CancelledError
from pathlib import Path
from types import MappingProxyType
from unittest.mock import patch

from strategy import persistence as saves
from strategy.events import GameEvent
from strategy.intel import refresh_intel
from strategy.model import Faction, GameState
from strategy.settings import GameSettings
from strategy.statistics import ensure_stats


def position():
    state = GameState.new_game(GameSettings(map_size=8, seed=17, fog_enabled=True,
        mountain_density=0, mine_density=0, ruin_density=0),
        factions=[Faction(0, "Own"), Faction("enemy", "Enemy", "bot")])
    refresh_intel(state)
    ensure_stats(state)
    return state


def full_preflight(state, presentation=None):
    """Use exactly the full strict reader instead of the borrowed codec view."""
    reader = saves._decode_document
    def strict(document, **_options):
        return reader(document)
    with patch.object(saves, "_decode_document", strict):
        return saves.dumps_game(state, presentation)


class PersistenceBackendOptimization(unittest.TestCase):
    def test_fragment_encoder_matches_standard_wire_on_nested_typed_documents(self):
        values = [None, True, 2.5, "Привет\n\"\\", {0: "int", "0": "str", None: False},
            {"type": [], "items": [1, 2]},
            {"format": "x", "extensions": {"intel": saves._pack({actor: {
                "cells": {(row, column): {"terrain": 0, "owner": actor, "tower": False, "objects": {}}
                          for row in range(20) for column in range(20)}} for actor in (0, "enemy")})}}]
        for value in values:
            with self.subTest(kind=type(value).__name__):
                expected = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                self.assertEqual(saves._encode_json(value), expected)

    def test_borrowed_intel_matches_full_preflight_and_never_mutates_live_data(self):
        state = position()
        before = full_preflight(state)
        board = state.board
        runtime = (board._supply_rebuilds, copy.deepcopy(board._cell_incomes),
                   tuple(board._intel_deltas), frozenset(board._supply_dirty))
        actual = saves.dumps_game(state)
        self.assertEqual(actual, before)
        self.assertEqual(full_preflight(state), before)
        self.assertEqual((board._supply_rebuilds, board._cell_incomes,
                         tuple(board._intel_deltas), frozenset(board._supply_dirty)), runtime)
        self.assertEqual(saves.dumps_game(saves.loads_game(actual).state), actual)

    def test_noncanonical_mapping_intel_keeps_the_strict_reader_fallback(self):
        state = position()
        state.intel[0] = MappingProxyType(state.intel[0])
        self.assertEqual(saves.dumps_game(state), full_preflight(state))
        loaded = saves.loads_game(saves.dumps_game(state)).state
        self.assertIs(type(loaded.intel[0]), dict)
        self.assertIsInstance(state.intel[0], MappingProxyType)

    def test_hostile_states_rejected_by_both_full_and_borrowed_preflight(self):
        def terrain(state):
            next(iter(state.intel[0]["cells"].values()))["terrain"] = 999
        def spy(state):
            state.intel[0]["spies"].append({"center": (0, 0), "radius": 1, "expires_on": 1000})
        def nan(state):
            state.bookmarks[0] = {"fake": float("nan")}
        def depth(state):
            value = None
            for _ in range(40):
                value = [value]
            state.bookmarks[0] = value
        def event(state):
            state.events.append(GameEvent("attack", "unknown", (0, 0), {}, {}))
        def army(state):
            state.board.armies[state.board.starts[0]][0]["count"] += 1
        def readiness(state):
            state.readiness_turns[0] = state.turn_number + 100
        for mutation in (terrain, spy, nan, depth, event, army, readiness):
            with self.subTest(mutation=mutation.__name__):
                state = position()
                mutation(state)
                for writer in (full_preflight, saves.dumps_game):
                    with self.assertRaises(saves.SaveError):
                        writer(state)

    def test_metadata_does_not_restore_a_world_and_selected_load_always_validates(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "state.json"
            saves.save_game(path, position())
            with patch.object(saves, "_decode_document", side_effect=AssertionError("catalog restored a game")):
                meta = saves.save_metadata(path)
            self.assertEqual((meta["map_size"], meta["human_count"], meta["bot_count"]), (8, 1, 1))
            self.assertEqual([item["id"] for item in meta["factions"]], [0, "enemy"])
            with patch.object(saves, "_decode_document", wraps=saves._decode_document) as decode:
                saves.load_game(path)
            self.assertEqual(decode.call_count, 1)

    def test_legacy_reordered_catalog_and_latest_keep_complete_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            manager = saves.AutoSaveManager(temporary)
            state = position()
            for gold in (7, 8, 9):
                state.factions[0].gold = gold
                manager.save(state)
            with patch.object(saves, "load_game", wraps=saves.load_game) as loader:
                latest = manager.load_latest()
            self.assertEqual(latest.autosave_sequence, 3)
            self.assertEqual(loader.call_count, 1)
            document = json.loads(latest.path.read_text(encoding="utf-8"))
            document.pop("metadata")
            latest.path.write_text(json.dumps(dict(reversed(list(document.items())))), encoding="utf-8")
            self.assertEqual(saves.save_metadata(latest.path)["turn_number"], state.turn_number)
            self.assertEqual(manager.load_latest().autosave_sequence, 3)
            # Keep a credible first-field sequence but break the chosen body.
            document["board"]["power"][0][0] = -1
            latest.path.write_text('{"autosave_sequence":3,' + json.dumps({
                key: value for key, value in document.items() if key != "autosave_sequence"})[1:], encoding="utf-8")
            restored = manager.load_latest()
            self.assertEqual(restored.autosave_sequence, 2)
            self.assertIn(latest.path, manager.skipped_paths)

    def test_load_gc_guard_and_cancellation_restore_global_settings(self):
        state = position()
        text = saves.dumps_game(state)
        original = gc.isenabled()
        try:
            gc.enable()
            parse = saves.json.loads
            def observed(*args, **kwargs):
                self.assertFalse(gc.isenabled())
                return parse(*args, **kwargs)
            with patch.object(saves.json, "loads", observed):
                saves.loads_game(text)
            self.assertTrue(gc.isenabled())
            with self.assertRaises(saves.SaveError):
                saves.loads_game("{")
            self.assertTrue(gc.isenabled())
            with self.assertRaises(CancelledError):
                saves.loads_game(text, cancelled=lambda: True)
            self.assertTrue(gc.isenabled())
            gc.disable()
            saves.loads_game(text)
            self.assertFalse(gc.isenabled())
        finally:
            gc.enable() if original else gc.disable()

    def test_opaque_legacy_intel_object_survives_fragment_fallback(self):
        state = position()
        cell = state.board.starts[0]
        legacy = {"blob": "Ж" * 65536, "future": [(0, "0"), {"flags": frozenset((1, 2))}]}
        state.intel[0]["cells"][cell]["objects"]["legacy_extension"] = legacy
        encoded = saves.dumps_game(state)
        self.assertEqual(encoded, full_preflight(state))
        loaded = saves.loads_game(encoded).state
        self.assertEqual(loaded.intel[0]["cells"][cell]["objects"]["legacy_extension"], legacy)
        self.assertEqual(state.intel[0]["cells"][cell]["objects"]["legacy_extension"], legacy)

    def test_long_legacy_name_is_shortened_only_in_catalog_hint(self):
        state = position()
        name = "Ж" * 1000
        state.factions[0].name = name
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "state.json"
            saves.save_game(path, state)
            meta = saves.save_metadata(path)
            self.assertEqual(len(meta["factions"][0]["name"]), 256)
            self.assertTrue(meta["factions"][0]["name"].endswith("…"))
            self.assertEqual(saves.load_game(path).state.factions[0].name, name)
            self.assertEqual(state.factions[0].name, name)
