"""Starts, fixed world rewards, infantry and suppression cache invariants."""
import copy
from dataclasses import replace
import json
import random
import unittest
from collections import deque

from strategy.ai import AISnapshot, plan_ai_actions
from strategy.intel import add_spy, refresh_intel, view_for
from strategy.model import BoardModel, Faction, GameState
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.settings import GENERATOR_VERSION, INFANTRY, MINE, MOUNTAIN, NEUTRAL, GameSettings


def state_for(size=64, count=2, **changes):
    settings = GameSettings(map_size=size, seed="war-generation", **changes)
    return GameState.new_game(settings, [Faction(index, str(index)) for index in range(count)])


class WarGenerationTests(unittest.TestCase):
    def test_all_production_sizes_modes_and_faction_counts_have_exclusive_connected_starts(self):
        for size in (64, 100, 150):
            for mode in ("single", "district"):
                for count in range(2, 9):
                    with self.subTest(size=size, mode=mode, count=count):
                        state = state_for(size, count, start_mode=mode)
                        board = state.board
                        expected = 4 if mode == "district" else 1
                        all_owned = set()
                        for actor, district in board.start_cells.items():
                            self.assertEqual(len(district), expected)
                            self.assertFalse(all_owned & set(district))
                            all_owned.update(district)
                            self.assertEqual(board.count_cells(actor), expected)
                            self.assertEqual(board.calc_income(actor), expected)
                            self.assertEqual(board.power[board.starts[actor][0]][board.starts[actor][1]], 3)
                            self.assertEqual(sum(board.power[r][c] for r, c in district), 3 + expected - 1)
                            reached, queue = {district[0]}, deque([district[0]])
                            while queue:
                                cell = queue.popleft()
                                for nxt in board.neighbors(*cell):
                                    if nxt in district and nxt not in reached:
                                        reached.add(nxt)
                                        queue.append(nxt)
                            self.assertEqual(reached, set(district))
                        passable = sum(terrain != MOUNTAIN for row in board.terrain for terrain in row)
                        self.assertEqual(len(board.reachable()), passable)
                        self.assertTrue(set(state.ruins) <= board.reachable())
                        self.assertTrue(all(board.owner[r][c] is NEUTRAL for r, c in state.ruins))
                        self.assertTrue(board.balanced_resources)
                        for actor in state.factions:
                            self.assertEqual(len(board.resource_guarantees[actor]), 2)

    def test_small_single_world_allows_overlapping_neutral_clear_buffers(self):
        for count in range(2, 9):
            state = state_for(8, count, start_mode="single")
            self.assertEqual(sum(state.board.count_cells(actor) for actor in state.factions), count)
            self.assertEqual(len(state.board.starts), count)

    def test_invalid_spacing_and_district_setup_leave_existing_board_arrays_untouched(self):
        board = BoardModel(settings=GameSettings(map_size=12, start_mode="district", min_start_distance=6))
        board.setup()
        arrays = board.owner, board.power, board.terrain
        before = tuple(map(tuple, board.owner)), copy.deepcopy(board.generated_ruins)
        with self.assertRaises(ValueError):
            board.setup({1: (0, 0), 2: (0, 1)})
        self.assertIs(board.owner, arrays[0])
        self.assertIs(board.power, arrays[1])
        self.assertIs(board.terrain, arrays[2])
        self.assertEqual((tuple(map(tuple, board.owner)), board.generated_ruins), before)
        with self.assertRaises(ValueError):
            GameSettings(map_size=8, start_mode="district", start_clear_radius=0, district_size=4)

    def test_ruins_are_seeded_fixed_symmetric_remote_and_outside_start_buffers(self):
        state = state_for(64, 8, start_mode="district")
        repeated = state_for(64, 8, start_mode="district")
        self.assertEqual(state.ruins, repeated.ruins)
        self.assertEqual(state.board.owner, repeated.board.owner)
        self.assertEqual(state.board.rng.getstate(), repeated.board.rng.getstate())
        self.assertLessEqual(abs(len(state.ruins) - 64 * 64 * state.settings.ruin_density), 2)
        self.assertTrue(state.ruins)
        kinds = set()
        for cell, reward in state.ruins.items():
            kinds.add(reward["kind"])
            mirror = 63 - cell[0], 63 - cell[1]
            opposite = state.ruins[mirror]
            self.assertEqual((reward["kind"], reward["amount"], reward["used"]),
                             (opposite["kind"], opposite["amount"], opposite["used"]))
            self.assertFalse(reward["used"])
            self.assertTrue(all(max(abs(cell[0] - r), abs(cell[1] - c)) > state.settings.start_clear_radius
                                for r, c in state.board.starts.values()))
            if reward["kind"] == "intel":
                self.assertGreater(max(abs(reward["center"][0] - cell[0]),
                                       abs(reward["center"][1] - cell[1])),
                                   state.settings.base_vision_radius + reward["radius"])
                self.assertEqual(opposite["center"], (63 - reward["center"][0], 63 - reward["center"][1]))
        self.assertEqual(kinds, {"gold", "reinforcement", "intel"})

    def test_single_unit_type_is_explicit_and_saved_without_changing_power_semantics(self):
        state = state_for(12, start_mode="district")
        self.assertEqual(state.settings.unit_type, INFANTRY)
        self.assertEqual(state.board.unit_type, INFANTRY)
        self.assertIs(state.board.infantry, state.board.power)
        self.assertEqual(view_for(state, 0).unit_type, INFANTRY)
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(loaded.settings.unit_type, INFANTRY)
        self.assertEqual(loaded.board.power, state.board.power)
        with self.assertRaises(ValueError):
            GameSettings(unit_type="cavalry")

    def test_loaded_generator_two_world_is_not_regenerated_or_relabelled(self):
        state = state_for(12, ruin_density=0)
        data = json.loads(dumps_game(state))
        data["settings"]["generator_version"] = 2
        for key in ("unit_type", "start_mode", "district_size", "ruin_density", "ruin_gold",
                    "ruin_reinforcements", "ruin_intel_radius", "pillage_loot", "pillage_turns"):
            data["settings"].pop(key, None)
        loaded = loads_game(json.dumps(data)).state
        self.assertEqual(loaded.settings.generator_version, 2)
        self.assertEqual(loaded.board.owner, state.board.owner)
        self.assertEqual(loaded.ruins, {})
        self.assertEqual(loaded.pillage, {})
        self.assertEqual(loads_game(dumps_game(loaded)).state.settings.generator_version, 2)
        new = GameState.new_game(replace(loaded.settings, generator_version=GENERATOR_VERSION))
        self.assertEqual(new.settings.generator_version, GENERATOR_VERSION)


class SuppressionAndObjectKnowledgeTests(unittest.TestCase):
    def test_legacy_board_ai_preview_does_not_unbind_live_suppression_or_ruin_flags(self):
        state = state_for(12, ruin_density=0, mountain_density=0, mine_density=0)
        state.board.set_owner(11, 10, 1)
        state.board.set_power(11, 10, 2)
        state.set_pillage((11, 11), 3)
        income, pillage, ruins = state.board.calc_income(1), copy.deepcopy(state.pillage), copy.deepcopy(state.ruins)
        plan_ai_actions(state.board, 6, actor=1, rng=random.Random(44))
        self.assertIs(state.board._pillage, state.pillage)
        self.assertIs(state.board._ruins, state.ruins)
        self.assertEqual(state.board.calc_income(1), income)
        self.assertEqual((state.pillage, state.ruins), (pillage, ruins))

    def test_known_remote_mine_and_ruin_direct_allowed_intermediate_capture(self):
        for kind in ("mine", "ruin"):
            with self.subTest(kind=kind):
                state = state_for(12, ruin_density=0, mountain_density=0, mine_density=0)
                state.factions[0].gold = 3
                state.board.set_owner(6, 6, 0)
                state.board.set_power(6, 6, 3)
                target = (6, 10)
                if kind == "mine":
                    state.board.terrain[6][10] = MINE
                    state.board.rebuild_statistics()
                else:
                    state.ruins[target] = dict(kind="gold", amount=state.settings.ruin_gold,
                                              center=None, radius=0, used=False)
                    state.mark_object_changed(target)
                add_spy(state, 0, target)
                view_for(state, 0)
                plan = plan_ai_actions(state)
                self.assertTrue(plan.commands)
                self.assertEqual((plan.commands[0].kind, plan.commands[0].target), ("capture", (6, 7)))
                self.assertIn(target, [tuple(goal["target"]) for goal in plan.memory["objectives"]])

    def test_hidden_object_changes_leave_ai_choices_and_rng_identical(self):
        state = state_for(12, ruin_density=0, mountain_density=0, mine_density=0,
                          base_vision_radius=1)
        state.board.set_owner(4, 4, 0)
        state.board.set_power(4, 4, 3)
        state.board.set_owner(4, 5, 1)
        state.board.set_power(4, 5, 3)
        state.ruins[(4, 5)] = dict(kind="gold", amount=state.settings.ruin_gold,
                                  center=None, radius=0, used=False)
        state.mark_object_changed((4, 5))
        state.set_pillage((4, 5), 3)
        view_for(state, 0)
        state.board.set_owner(4, 4, NEUTRAL)
        state.board.set_power(4, 4, 0)
        view_for(state, 0)
        altered = loads_game(dumps_game(state)).state
        altered.ruins[(4, 5)]["used"] = True
        altered.mark_object_changed((4, 5))
        altered.tick_pillage(1)
        one, two = plan_ai_actions(state), plan_ai_actions(altered)
        self.assertEqual((one.commands, one.rng_after, one.memory, one.work_done),
                         (two.commands, two.rng_after, two.memory, two.work_done))

    def test_suppression_cache_follows_owner_changes_and_remaining_zero_restores_income(self):
        state = state_for(12, ruin_density=0, mountain_density=0, mine_density=0)
        cell = (4, 4)
        state.board.terrain[4][4] = MINE
        state.board.set_owner(*cell, 0)
        state.board.set_power(*cell, 3)
        self.assertEqual(state.board.calc_income(0), 4)
        gold, events = state.factions[0].gold, len(state.events)
        state.set_pillage(cell, 3)
        self.assertEqual(state.board.calc_income(0), 1)
        self.assertEqual(state.board.base_cell_income(*cell), 3)
        state.board.set_owner(*cell, 1)
        self.assertEqual((state.board.calc_income(0), state.board.calc_income(1)), (1, 1))
        self.assertEqual(state.tick_pillage(0), [])
        self.assertEqual(state.pillage[cell]["remaining"], 3)
        state.tick_pillage(1)
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(loaded.pillage[cell]["remaining"], 2)
        self.assertEqual(loaded.board.calc_income(1), 1)
        loaded.board.set_owner(*cell, 0)
        loaded.tick_pillage(0)
        self.assertEqual(loaded.board.calc_income(0), 1)
        loaded.tick_pillage(0)
        self.assertEqual(loaded.board.calc_income(0), 4)
        self.assertEqual(loaded.pillage[cell], {"claimed": True, "remaining": 0})
        self.assertEqual(state.factions[0].gold, gold)
        self.assertEqual(len(state.events), events)

    def test_hidden_live_ruin_and_pillage_changes_do_not_update_last_observed_objects(self):
        state = state_for(12, ruin_density=0, mountain_density=0, mine_density=0, base_vision_radius=1)
        own, enemy = (4, 4), (4, 5)
        for cell, actor in ((own, 0), (enemy, 1)):
            state.board.set_owner(*cell, actor)
            state.board.set_power(*cell, 3)
        state.ruins[enemy] = dict(kind="gold", amount=state.settings.ruin_gold, center=None, radius=0, used=False)
        state.mark_object_changed(enemy)
        state.set_pillage(enemy, 3)
        first = view_for(state, 0)
        self.assertFalse(first.ruins[enemy]["used"])
        self.assertEqual(first.pillage[enemy]["remaining"], 3)
        state.board.set_owner(*own, NEUTRAL)
        state.board.set_power(*own, 0)
        before = view_for(state, 0)
        state.ruins[enemy]["used"] = True
        state.mark_object_changed(enemy)
        for _ in range(3):
            state.tick_pillage(1)
        after = view_for(state, 0)
        self.assertEqual(after.world_revision, before.world_revision)
        self.assertFalse(after.ruins[enemy]["used"])
        self.assertEqual(after.pillage[enemy]["remaining"], 3)
        self.assertNotIn("claimed_by", after.pillage[enemy])
        add_spy(state, 0, enemy)
        revealed = view_for(state, 0)
        self.assertTrue(revealed.ruins[enemy]["used"])
        self.assertEqual(revealed.pillage[enemy]["remaining"], 0)

    def test_bad_ruins_and_pillage_records_are_rejected_on_save(self):
        state = state_for(12, ruin_density=0, mountain_density=0, mine_density=0)
        for record in ({"used": True, "reward": 5},
                       dict(kind="gold", amount=999, center=None, radius=0, used=False),
                       dict(kind="intel", amount=0, center=(1, 1), radius=1, used=False)):
            state.ruins = {(1, 1): record}
            with self.assertRaises(SaveError):
                dumps_game(state)
        state.ruins = {}
        for record in ({"expires": 13}, {"claimed": True, "remaining": 4},
                       {"claimed": False, "remaining": 3},
                       {"claimed": True, "remaining": True},
                       {"claimed": True, "remaining": 0, "claimed_by": 1}):
            state.pillage = {(1, 1): record}
            with self.assertRaises(SaveError):
                dumps_game(state)


if __name__ == "__main__":
    unittest.main()
