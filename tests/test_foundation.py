"""Headless foundation tests: python -m unittest discover -s tests -p test_foundation.py -v."""

import dataclasses
from pathlib import Path
import random
import subprocess
import sys
import unittest

from strategy.events import EventView, GameEvent
from strategy.model import BoardModel, Faction, GameState
from strategy.settings import AI, MINE, MOUNTAIN, NEUTRAL, PLAYER, GameSettings


class SettingsTests(unittest.TestCase):
    def test_defaults_are_original_rules_and_frozen(self):
        settings = GameSettings()
        self.assertEqual((settings.map_size, settings.capture_cost, settings.recruit_cost), (100, 3, 2))
        self.assertEqual((settings.initial_gold, settings.initial_power, settings.min_garrison), (6, 3, 1))
        self.assertEqual((settings.plain_income, settings.mine_income), (1, 3))
        self.assertEqual((settings.tower_cost, settings.tower_radius), (6, 3))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            settings.capture_cost = 0

    def test_rejects_invalid_values_and_types(self):
        cases = [
            {"map_size": 0}, {"map_size": True}, {"map_size": 513},
            {"map_size": 64.0}, {"capture_cost": 0}, {"recruit_cost": -1},
            {"initial_power": 0}, {"initial_gold": -1}, {"plain_income": -1},
            {"min_garrison": 2}, {"mountain_density": float("nan")},
            {"mine_density": float("inf")}, {"mine_density": -.2},
            {"mountain_density": .6, "mine_density": .5},
            {"tower_radius": 0}, {"tower_cost": False}, {"spy_cost": 0},
            {"rules_version": 0}, {"generator_version": 0}, {"save_version": 0},
            {"seed": object()}, {"ai_difficulty": "omnipotent"},
            {"ai_difficulty": []}, {"ai_personality": {}}, {"display_speed": []},
            {"ai_personality": "unknown"}, {"sound_enabled": "yes"},
            {"display_speed": "instant"}, {"ai_work_budget": 0},
        ]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                GameSettings(**kwargs)

    def test_headless_imports_do_not_load_tk(self):
        project = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys; from strategy.model import GameState; "
             "from strategy.events import GameEvent; "
             "assert 'tkinter' not in sys.modules"],
            cwd=project, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


class BoardFoundationTests(unittest.TestCase):
    def test_2_to_8_factions_all_sizes_clear_starts_and_connected(self):
        ids = (0, "red", -12, 72, "forest", "north", 100, "last")
        for size in (8, 64, 100, 150):
            for count in range(2, 9):
                with self.subTest(size=size, factions=count):
                    clear_radius = 0 if size == 8 and count > 2 else 2
                    settings = GameSettings(map_size=size, start_clear_radius=clear_radius)
                    board = BoardModel(settings=settings, faction_ids=ids[:count], rng=random.Random(44))
                    board.setup()
                    passable = {(r, c) for r in range(size) for c in range(size)
                                if board.terrain[r][c] != MOUNTAIN}
                    self.assertEqual(board.reachable(), passable)
                    self.assertEqual(len(set(board.starts.values())), count)
                    self.assertEqual(set(board.territories), set(ids[:count]))
                    for who, (r, c) in board.starts.items():
                        self.assertEqual(board.owner[r][c], who)
                        self.assertEqual(board.power[r][c], 3)
                        self.assertEqual(board.count_cells(who), 1)
                        self.assertEqual(board.calc_income(who), 1)
                        for nr in range(max(0, r - clear_radius), min(size, r + clear_radius + 1)):
                            for nc in range(max(0, c - clear_radius), min(size, c + clear_radius + 1)):
                                self.assertEqual(board.terrain[nr][nc], 0)
                    for r in range(size):
                        for c in range(size):
                            self.assertEqual(board.terrain[r][c], board.terrain[size - 1 - r][size - 1 - c])

    def test_two_faction_generation_preserves_start_and_density_invariants(self):
        board = BoardModel(64, rng=random.Random(12))
        board.setup()
        self.assertEqual(board.starts, {PLAYER: (0, 0), AI: (63, 63)})
        self.assertEqual(sum(row.count(MINE) for row in board.terrain), 256)
        self.assertEqual(sum(row.count(MOUNTAIN) for row in board.terrain) + board.repaired_mountains, 384)
        self.assertEqual(board.neighbors(0, 0), [(1, 0), (0, 1)])

    def test_custom_income_cache_arbitrary_owners_and_losses(self):
        settings = GameSettings(map_size=12, plain_income=2, mine_income=7)
        board = BoardModel(settings=settings, faction_ids=(0, "enemy"))
        board.terrain[3][3] = MINE
        board.set_owner(3, 3, 0)
        self.assertEqual(board.calc_income(0), 7)
        self.assertEqual(board.count_cells(0), 1)
        board.set_owner(3, 4, 0)
        board.set_owner(3, 3, "enemy")
        self.assertEqual((board.calc_income(0), board.calc_income("enemy")), (2, 7))
        board.set_owner(3, 4, NEUTRAL)
        self.assertEqual((board.calc_income(0), board.count_cells(0)), (0, 0))
        board.rebuild_statistics()
        self.assertEqual((board.calc_income("enemy"), board.count_cells("enemy")), (7, 1))

    def test_cache_reads_do_not_scan_world(self):
        board = BoardModel(8, faction_ids=(0, "blue"))
        board.setup()
        class NoRead:
            def __iter__(self):
                raise AssertionError("Full world scan")
            def __getitem__(self, _key):
                raise AssertionError("World read")
        board.owner = board.terrain = NoRead()
        self.assertEqual(board.count_cells(0), 1)
        self.assertEqual(board.calc_income("blue"), 1)

    def test_towers_reset_and_valid_mutations(self):
        board = BoardModel(8, faction_ids=(0, "red"))
        board.setup()
        board.towers.add((0, 0))
        board.set_owner(0, 0, "red")
        self.assertIn((0, 0), board.towers)
        board.setup()
        self.assertFalse(board.towers)
        for operation in (lambda: board.set_owner(-1, 0, 0),
                          lambda: board.set_owner(1, 1, "unknown"),
                          lambda: board.set_power(1, 1, -1),
                          lambda: board.set_power(1, 1, True)):
            with self.assertRaises(ValueError):
                operation()
        for ids in ((1,), (1, 1), (False, 1), (1, None), tuple(range(9))):
            with self.assertRaises(ValueError):
                BoardModel(8, faction_ids=ids)

    def test_dense_multifaction_repair_is_bounded_and_connects_all_mines(self):
        board = BoardModel(64, mountain_density=.8, mine_density=.15,
                           faction_ids=(0, "one", 2, "three", 4, "five", 6, "seven"),
                           rng=random.Random(71))
        board.setup()
        self.assertGreater(board.repaired_mountains, 0)
        reached = board.reachable()
        self.assertTrue(set(board.starts.values()) <= reached)
        self.assertTrue({(r, c) for r in range(64) for c in range(64)
                         if board.terrain[r][c] == MINE} <= reached)


class StateAndEventTests(unittest.TestCase):
    def state(self, ids=(0, "red", 99, "last")):
        settings = GameSettings(map_size=12, seed="turn-tests")
        factions = [Faction(who, f"Side {index}", "human" if index == 0 else "bot")
                    for index, who in enumerate(ids)]
        return GameState.new_game(settings, factions)

    def remove(self, state, who, captor=0):
        for r, c in tuple(state.board.territories[who]):
            state.board.set_owner(r, c, captor)

    def test_mid_round_elimination_skips_dead_and_wraps_original_order(self):
        state = self.state()
        self.remove(state, "red")
        self.assertEqual(state.alive_ids, (0, 99, "last"))
        self.assertEqual(state.advance_turn(), 99)
        self.assertEqual((state.round_number, state.turn_number), (1, 2))
        self.assertEqual(state.advance_turn(), "last")
        self.remove(state, "last")
        self.assertEqual(state.advance_turn(), 0)
        self.assertEqual((state.round_number, state.turn_number), (2, 4))
        self.assertEqual(state.advance_turn(), 99)
        self.assertEqual((state.round_number, state.turn_number), (2, 5))

    def test_dead_first_and_last_slots_still_advance_round(self):
        state = self.state()
        self.remove(state, 0, captor="red")
        self.remove(state, "last", captor="red")
        state.current_index = 1
        self.assertEqual(state.advance_turn(), 99)
        self.assertEqual(state.round_number, 1)
        self.assertEqual(state.advance_turn(), "red")
        self.assertEqual(state.round_number, 2)

    def test_last_faction_id_zero_is_winner_and_turn_does_not_progress(self):
        state = self.state()
        for who in ("red", 99, "last"):
            self.remove(state, who)
        self.assertEqual(state.winner, 0)
        self.assertEqual(state.advance_turn(), 0)
        self.assertEqual((state.turn_number, state.round_number), (1, 1))
        self.assertEqual(state.current_player_id, state.current_actor)
        self.assertIs(state.current_player, state.factions[0])

    def test_income_is_not_paid_by_queue_rotation(self):
        state = self.state()
        before = {who: faction.gold for who, faction in state.factions.items()}
        for _ in range(12):
            state.advance_turn()
        self.assertEqual({who: faction.gold for who, faction in state.factions.items()}, before)

    def test_frozen_views_are_separate_and_never_derive_from_future_world(self):
        state = self.state((0, "red"))
        original = {"before": {"owner": 0, "power": 8}, "targets": [(1, 2), (3, 4)]}
        event = state.emit("attack", 0, (1, 2), original)
        self.assertEqual(state.events, [event])
        self.assertEqual(state.revision, 1)
        self.assertIsNot(event.for_faction(0), event.for_faction("red"))
        self.assertEqual(event.for_faction("red").kind, "hidden")
        self.assertEqual(dict(event.for_faction("red").payload), {})
        original["before"]["power"] = 900
        original["targets"].append((5, 6))
        state.board.set_power(1, 2, 700)
        self.assertEqual(event.for_faction(0).payload["before"]["power"], 8)
        self.assertEqual(len(event.payload["targets"]), 2)
        with self.assertRaises(TypeError):
            event.payload["before"]["power"] = 42
        with self.assertRaises(TypeError):
            event.views[0] = event.for_faction("red")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            event.for_faction(0).cell = (9, 9)
        self.assertIsNone(event.for_faction("unrelated"))

    def test_settings_versions_rng_streams_and_seed_are_owned_by_state(self):
        one, two = self.state(), self.state()
        self.assertEqual(one.board.owner, two.board.owner)
        self.assertEqual(one.board.terrain, two.board.terrain)
        self.assertEqual(one.rng_ai.getstate(), two.rng_ai.getstate())
        old_ai = one.rng_ai.getstate()
        one.board.rng.random()
        self.assertEqual(one.rng_ai.getstate(), old_ai)
        self.assertIs(one.settings, one.board.settings)
        from strategy.settings import RULES_VERSION, SAVE_VERSION
        self.assertEqual(one.settings.rules_version, RULES_VERSION)
        self.assertEqual(one.settings.world_version, one.settings.generator_version)
        self.assertEqual(one.settings.save_version, SAVE_VERSION)

    def test_invalid_factions_or_queue_are_rejected(self):
        board = BoardModel(8)
        board.setup()
        for kwargs in ({"turn_order": [1, 1]}, {"turn_order": [1]},
                       {"current_index": -1}, {"current_index": True},
                       {"round_number": 0}, {"turn_number": 0},
                       {"factions": [Faction(1, "one"), Faction(1, "duplicate")]},
                       {"factions": [object(), object()]},
                       {"factions": {1: Faction(2, "mismatch"), 2: Faction(1, "mismatch")}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                GameState(board, **kwargs)

    def test_partial_explicit_starts_are_rejected_instead_of_silently_discarded(self):
        factions = [Faction(0, "One", start=(1, 1)), Faction("red", "Two")]
        with self.assertRaises(ValueError):
            GameState.new_game(GameSettings(map_size=12), factions)


if __name__ == "__main__":
    unittest.main()
