"""Knowledge privacy, event-time redaction and incremental-cache invariants."""
import copy
from dataclasses import replace
import unittest

from strategy.ai import AISnapshot, plan_ai_actions
from strategy.intel import (
    EXPLORED, UNKNOWN, UNKNOWN_TERRAIN, VISIBLE, add_spy, begin_action, begin_turn,
    cache_stats, refresh_after_action, refresh_intel, view_for,
)
from strategy.model import Faction, GameState
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.rules import Action, Rules
from strategy.settings import AI, MINE, NEUTRAL, PLAYER, GameSettings


class IntelTests(unittest.TestCase):
    def state(self, *, size=12, radius=2, count=2):
        settings = GameSettings(map_size=size, seed="intel", mountain_density=0,
                                mine_density=0, base_vision_radius=radius)
        factions = [Faction(index, str(index), "bot" if index else "human", 30)
                    for index in range(count)]
        return GameState.new_game(settings, factions)

    def place(self, state, owner, cell, power):
        state.board.set_owner(*cell, owner)
        state.board.set_power(*cell, power)

    def test_unknown_explored_visible_remembers_terrain_owner_tower_but_never_army(self):
        state = self.state(radius=1)
        self.place(state, 0, (4, 4), 5)
        self.place(state, 1, (4, 5), 13)
        state.board.terrain[4][5] = MINE
        state.board.towers.add((4, 5))
        refresh_intel(state)
        visible = view_for(state, 0)
        self.assertEqual(visible.cell(4, 5).status, VISIBLE)
        self.assertEqual(visible.power[4][5], 13)
        state.board.set_owner(4, 4, NEUTRAL)
        state.board.set_power(4, 4, 0)
        refresh_intel(state)
        explored = view_for(state, 0)
        self.assertEqual(explored.visibility[4][5], EXPLORED)
        self.assertEqual((explored.owner[4][5], explored.terrain[4][5]), (1, MINE))
        self.assertIn((4, 5), explored.towers)
        self.assertIsNone(explored.power[4][5])
        self.place(state, 1, (4, 5), 999)
        self.assertEqual(view_for(state, 0).revision, explored.revision)
        self.assertEqual(view_for(state, 0).power[4][5], None)
        self.assertEqual(view_for(state, 0).terrain[8][8], UNKNOWN_TERRAIN)
        self.assertEqual(view_for(state, 0).visibility[8][8], UNKNOWN)

    def test_hidden_enemy_power_changes_cannot_change_ai_snapshot_plan_or_rng(self):
        first = self.state(size=32)
        first.current_index = 0
        second = loads_game(dumps_game(first)).state
        second.board.set_power(31, 31, 900000)
        one, two = AISnapshot.from_state(first), AISnapshot.from_state(second)
        self.assertEqual((one.owner, one.terrain, one.power, one.starts),
                         (two.owner, two.terrain, two.power, two.starts))
        left, right = plan_ai_actions(one), plan_ai_actions(two)
        self.assertEqual((left.commands, left.rng_after, left.memory, left.work_done),
                         (right.commands, right.rng_after, right.memory, right.work_done))
        self.assertEqual(first.rng_ai.getstate(), second.rng_ai.getstate())

    def test_visible_enemy_power_change_is_observed_but_other_viewer_stays_unchanged(self):
        state = self.state(radius=1)
        self.place(state, 1, (0, 1), 4)
        before = view_for(state, 0)
        state.board.set_power(0, 1, 25)
        after = view_for(state, 0)
        self.assertEqual(after.power[0][1], 25)
        self.assertGreater(after.revision, before.revision)
        self.assertEqual(after.world_revision, before.world_revision)

    def test_own_cells_always_visible_even_zero_base_radius(self):
        state = self.state(radius=0)
        self.place(state, 0, (6, 6), 7)
        view = view_for(state, 0)
        self.assertEqual(view.visibility[6][6], VISIBLE)
        self.assertEqual(view.visibility[6][7], UNKNOWN)
        self.assertEqual(view.power[6][6], 7)

    def test_foreign_starts_and_foreign_economy_are_absent_until_observed(self):
        state = self.state()
        view = view_for(state, 0)
        self.assertEqual(dict(view.starts), {0: (0, 0)})
        self.assertEqual(set(view.territories), {0})
        self.assertEqual(set(view.income), {0})
        self.assertEqual(view.count_cells(1), 0)
        self.assertEqual(view.calc_income(1), 0)
        self.assertIsNone(view.cell(11, 11).income)
        add_spy(state, 0, (11, 11))
        refresh_intel(state)
        self.assertEqual(view_for(state, 0).starts[1], (11, 11))

    def test_frozen_hidden_event_never_reveals_old_attack_after_later_spy(self):
        state = self.state()
        state.current_index = 1
        self.place(state, 1, (10, 11), 9)
        event = state.emit("recruit", 1, (10, 11),
                           {"source": (11, 11), "target": (10, 11),
                            "power_before": 8, "power_after": 9, "cost": 2, "gold_after": 999})
        hidden = event.for_faction(0)
        self.assertEqual((hidden.kind, hidden.actor, hidden.cell, dict(hidden.payload)),
                         ("hidden", None, None, {}))
        add_spy(state, 0, (10, 11))
        refresh_intel(state)
        self.assertEqual(view_for(state, 0).power[10][11], 9)
        self.assertIs(event.for_faction(0), hidden)
        self.assertEqual(dict(hidden.payload), {})

    def test_participant_and_bystander_redaction_strips_foreign_treasury_nested_fields(self):
        state = self.state(radius=1)
        self.place(state, 0, (4, 4), 10)
        self.place(state, 1, (4, 5), 3)
        refresh_intel(state)
        state._knowledge_context = begin_action(state)
        event = state.emit("attack", 0, (4, 5),
                           {"source": (4, 4), "target": (4, 5), "owner_before": 1,
                            "defender": 1, "power_before": 3, "gold_before": 100,
                            "gold_after": 100, "cost": 0, "nested": {"opponent_gold": 999}})
        enemy_view = event.for_faction(1)
        self.assertEqual(enemy_view.payload["power_before"], 3)
        self.assertNotIn("gold_before", enemy_view.payload)
        self.assertNotIn("gold_after", enemy_view.payload)
        self.assertNotIn("cost", enemy_view.payload)
        self.assertNotIn("nested", enemy_view.payload)
        self.assertEqual(event.for_faction(0).payload["gold_before"], 100)

    def test_blind_failed_attack_does_not_reveal_defender_strength_even_to_attacker(self):
        state = self.state(radius=0)
        self.place(state, 0, (4, 4), 4)
        self.place(state, 1, (4, 5), 99)
        state.board.terrain[4][5] = MINE
        result = Rules().apply(state, Action("attack", 0, source=(4, 4), target=(4, 5)))
        self.assertTrue(result)
        view = next(event.for_faction(0) for event in result.events if event.kind == "attack")
        for field in ("power_before", "power_after", "defender_losses", "owner_before", "defender", "terrain"):
            self.assertNotIn(field, view.payload)
        self.assertEqual(view.payload["source_before"], 4)
        self.assertEqual(view.payload["amount"], 3)

    def test_private_orders_and_spy_are_not_exposed_even_in_foreign_visible_area(self):
        state = self.state(radius=2)
        self.place(state, 1, (0, 1), 5)
        for kind in ("order_issued", "rally_changed", "spy", "reward"):
            event = state.emit(kind, 1, (0, 1), {"path": [(0, 1), (0, 2)], "gold_after": 88})
            self.assertEqual(event.for_faction(0).kind, "hidden")

    def test_defender_losing_last_local_sight_does_not_get_current_hidden_source_power(self):
        state = self.state(radius=1)
        self.place(state, 0, (4, 4), 1)
        self.place(state, 1, (4, 5), 9)
        refresh_intel(state)
        self.assertTrue(view_for(state, 0).is_visible((4, 5)))
        state.current_index = 1
        result = Rules().apply(state, Action("attack", 1, source=(4, 5), target=(4, 4)))
        event = next(event for event in result.events if event.kind == "attack")
        observed = event.for_faction(0)
        self.assertEqual(observed.payload["source_before"], 9)
        self.assertNotIn("source_after", observed.payload)
        self.assertNotIn("power_after", observed.payload)
        self.assertNotIn("attacker_losses", observed.payload)
        self.assertIsNone(view_for(state, 0).power[4][5])

    def test_power_hover_and_pan_do_not_repeat_geometry_or_mutate_unviewed_factions(self):
        state = self.state(size=64, count=8)
        before_view = view_for(state, 0)
        before, stats = copy.deepcopy(state.intel), cache_stats(state)
        for _ in range(100):
            self.assertIs(view_for(state, 0), before_view)
        self.assertEqual(state.intel, before)
        self.assertEqual(cache_stats(state), stats)
        hidden = state.board.starts[7]
        state.board.set_power(*hidden, 777)
        view_for(state, 0)
        before, stats = copy.deepcopy(state.intel), cache_stats(state)
        for _ in range(100):
            view_for(state, 0)
        self.assertEqual(state.intel, before)
        self.assertEqual(cache_stats(state), stats)
        state.board.set_power(0, 0, 10)
        after = view_for(state, 0)
        self.assertEqual(cache_stats(state)["geometry_updates"], stats["geometry_updates"])
        self.assertEqual(after.world_id, before_view.world_id)
        self.assertEqual(after.world_revision, before_view.world_revision)

    def test_single_capture_updates_coverage_incrementally_not_a_full_world_rebuild(self):
        state = self.state(size=64, count=8)
        before = cache_stats(state)
        self.place(state, 0, (0, 1), 1)
        refresh_intel(state)
        after = cache_stats(state)
        self.assertEqual(after["geometry_rebuilds"], before["geometry_rebuilds"])
        self.assertEqual(after["geometry_updates"], before["geometry_updates"] + 1)

    def test_intel_and_spy_roundtrip_are_plain_data_without_current_enemy_power(self):
        state = self.state()
        add_spy(state, 0, (11, 11))
        refresh_intel(state)
        before = copy.deepcopy(state.intel)
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(loaded.intel, before)
        self.assertEqual(view_for(loaded, 0).power, view_for(state, 0).power)
        for record in loaded.intel[0]["cells"].values():
            self.assertNotIn("power", record)
        for bad in ({"spies": [{"center": (99, 99), "radius": 1, "expires_on": 1}]},
                    {"spies": [{"center": (1, 1), "radius": True, "expires_on": 1}]},
                    {"spies": [{"center": (1, 1), "radius": 1, "expires_on": 0}]},
                    {"spies": [{"center": (1, 1), "radius": 1, "expires_on": 999999}]},
                    {"spies": [{"center": (1, 1), "radius": 20, "expires_on": 1}]}):
            state.intel[0] = {**copy.deepcopy(before[0]), **bad}
            with self.assertRaises(SaveError):
                dumps_game(state)

    def test_spy_expires_only_at_requester_next_begin_in_multifaction_order(self):
        state = self.state(size=32, count=3)
        add_spy(state, 0, (20, 20))
        refresh_intel(state)
        self.assertTrue(view_for(state, 0).is_visible((20, 20)))
        for actor in (1, 2):
            state.turn_number += 1
            begin_turn(state, actor)
            self.assertTrue(view_for(state, 0).is_visible((20, 20)))
        state.turn_number += 1
        begin_turn(state, 0)
        self.assertFalse(view_for(state, 0).is_visible((20, 20)))
        self.assertEqual(view_for(state, 0).visibility[20][20], EXPLORED)
        before = copy.deepcopy(state.intel)
        begin_turn(state, 0)
        self.assertEqual(state.intel, before)


if __name__ == "__main__":
    unittest.main()
