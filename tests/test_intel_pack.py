"""Private tests for codec allocation reduction; not discovered before GO."""
from dataclasses import replace
from types import MappingProxyType
from unittest.mock import patch
import unittest

from strategy import persistence as saves
from strategy.intel import refresh_intel
from test_optimization_persistence import position


def generic_intel(value, _board_size, canonical):
    return saves._pack(value, _canonical=canonical)


class IntelPackEquivalence(unittest.TestCase):
    def full_memory(self):
        state = position()
        state.settings = state.board.settings = replace(state.settings, fog_enabled=False)
        refresh_intel(state)
        return state

    def test_interned_wire_equals_generic_with_reordered_maps_and_opaque_fields(self):
        state = self.full_memory()
        for actor, original in list(state.intel.items()):
            entry = dict(reversed(list(original.items())))
            cells = {}
            for cell, record in reversed(list(entry["cells"].items())):
                cells[cell] = dict(reversed(list(record.items())))
            entry["cells"] = cells
            state.intel[actor] = entry
        record = next(iter(state.intel[0]["cells"].values()))
        record["tower"] = True
        record["objects"]["legacy_extension"] = {0: "int", "0": "text", "path": (1, 2),
                                                  "flags": frozenset((3, 4))}
        with patch.object(saves, "_pack_intel", generic_intel):
            expected = saves.dumps_game(state)
        self.assertEqual(saves.dumps_game(state), expected)
        self.assertEqual(saves.loads_game(expected).state.intel, state.intel)
        with patch.object(saves, "_pack_intel", generic_intel):
            self.assertEqual(saves.dumps_game(state), expected)

    def test_nested_noncanonical_objects_keep_generic_codec_acceptance(self):
        state = self.full_memory()
        record = next(iter(state.intel[0]["cells"].values()))
        record["objects"] = MappingProxyType({"legacy_extension": {"center": (1, 2)}})
        with patch.object(saves, "_pack_intel", generic_intel):
            expected = saves.dumps_game(state)
        actual = saves.dumps_game(state)
        self.assertEqual(actual, expected)
        loaded = saves.loads_game(actual).state
        self.assertIs(type(next(iter(loaded.intel[0]["cells"].values()))["objects"]), dict)
        self.assertIsInstance(record["objects"], MappingProxyType)

    def test_specialized_records_never_skip_finite_depth_or_type_checks(self):
        def nonfinite(record):
            record["objects"]["opaque"] = float("nan")
        def callback(record):
            record["objects"]["opaque"] = lambda: None
        def too_deep(record):
            value = None
            for _ in range(35):
                value = [value]
            record["objects"]["opaque"] = value
        def bad_scalar(record):
            record["terrain"] = True
        for mutate in (nonfinite, callback, too_deep, bad_scalar):
            with self.subTest(mutation=mutate.__name__):
                state = self.full_memory()
                record = next(iter(state.intel[0]["cells"].values()))
                mutate(record)
                for generic in (False, True):
                    with patch.object(saves, "_pack_intel", generic_intel) if generic else patch.object(saves, "_pack_intel", saves._pack_intel):
                        with self.assertRaises(saves.SaveError):
                            saves.dumps_game(state)
