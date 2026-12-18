"""Detached save snapshots remain consistent while the live model advances."""
from concurrent.futures import ThreadPoolExecutor
import copy
from pathlib import Path
import tempfile
import unittest

from strategy.ai import accept_plan, advance_pending, plan_ai_actions
from strategy.intel import view_for
from strategy.model import Faction, GameState
from strategy.orders import OrdersEngine
from strategy.persistence import (
    dumps_game, load_game, save_game, snapshot_for_save, snapshot_presentation,
)
from strategy.rules import Action, Rules
from strategy.settings import GameSettings


class SaveSnapshotTests(unittest.TestCase):
    def fixture(self):
        state = GameState.new_game(
            GameSettings(map_size=12, seed="snapshot", initial_gold=60,
                         mountain_density=0, mine_density=0, fog_enabled=True),
            [Faction(0, "One", gold=60), Faction("0", "Two", "bot", 60)])
        rules = Rules()
        for _ in range(3):
            self.assertTrue(rules.apply(state, Action("recruit", 0, target=(0, 0))))
        self.assertTrue(rules.apply(state, Action("capture", 0, target=(0, 1))))
        self.assertTrue(rules.apply(state, Action("spy", 0, target=(11, 11))))
        engine = OrdersEngine(state)
        engine.save_group(0, "Alpha", [(0, 0), (0, 1)])
        engine.set_rally(0, (0, 0), (0, 1))
        state.set_pillage((0, 0), 2)
        state.bookmarks[0] = {"user": {"x": .5, "y": .7, "zoom": .73}}
        view_for(state, 0)
        accept_plan(state, plan_ai_actions(state))
        return state

    def test_capture_is_read_only_for_live_state_rng_and_frozen_events(self):
        state = self.fixture()
        before = dumps_game(state)
        world_rng, ai_rng = state.board.rng.getstate(), state.rng_ai.getstate()
        detached = snapshot_for_save(state)
        self.assertEqual(dumps_game(state), before)
        self.assertEqual(dumps_game(detached), before)
        self.assertEqual(state.board.rng.getstate(), world_rng)
        self.assertEqual(state.rng_ai.getstate(), ai_rng)
        self.assertIsNot(detached.board, state.board)
        self.assertIsNot(detached.board.owner[0], state.board.owner[0])
        self.assertIsNot(detached.rng_ai, state.rng_ai)
        self.assertIs(detached.events[0], state.events[0])
        self.assertFalse(hasattr(detached, "_intel_runtime"))
        self.assertIs(detached.board._pillage, detached.pillage)
        self.assertIsNot(detached.board._pillage, state.pillage)

    def test_mutating_live_after_capture_does_not_change_background_saved_model(self):
        state = self.fixture()
        expected = dumps_game(state)
        detached = snapshot_for_save(state)
        state.factions[0].gold += 500
        state.board.set_power(0, 0, 999)
        state.intel[0]["cells"][(0, 0)]["objects"]["note"] = {"values": [1, 2]}
        state.bookmarks[0]["user"]["x"] = 10
        state.groups[0]["Alpha"].append((2, 2))
        state.stats["history"][0][0]["troops"] += 500
        advance_pending(state)
        state.rng_ai.random()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(save_game, path, detached)
                state.factions[0].gold += 100
                future.result(timeout=10)
            self.assertEqual(dumps_game(load_game(path).state), expected)

    def test_nested_objects_spies_orders_presentation_and_context_are_detached(self):
        state = self.fixture()
        state.root = object()  # A non-model runtime attribute must not be copied.
        engine = OrdersEngine(state)
        engine.issue(0, (0, 0), (0, 1), 1)
        presentation = {"camera": {"x": 0, "y": 0, "zoom": 1},
                        "player_views": [{"viewer": 0, "camera": {"x": 1, "y": 2, "zoom": .5}}]}
        detached, metadata = snapshot_for_save(state), snapshot_presentation(presentation)
        self.assertFalse(hasattr(detached, "root"))
        state.orders[-1]["index"] += 1
        state.intel[0]["spies"][0]["expires_on"] += 10
        presentation["player_views"][0]["camera"]["x"] = 999
        self.assertEqual(detached.orders[-1]["index"], 0)
        self.assertNotEqual(detached.intel[0]["spies"], state.intel[0]["spies"])
        self.assertEqual(metadata["player_views"][0]["camera"]["x"], 1)


if __name__ == "__main__":
    unittest.main()
