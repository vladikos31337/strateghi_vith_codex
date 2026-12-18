"""Башни, шпионаж, знания и снимки событий через общие правила."""

import unittest
from unittest.mock import patch

from strategy.intel import (
    EXPLORED, UNKNOWN, UNKNOWN_TERRAIN, VISIBLE, begin_turn, ensure_intel,
    refresh_intel, view_for,
)
from strategy.model import BoardModel, Faction, GameState
from strategy.persistence import dumps_game, loads_game
from strategy.reports import economic_report, forecast_attack
from strategy.rules import Action, Rules
from strategy.settings import GameSettings, MINE, MOUNTAIN, NEUTRAL


IDS = (0, "red", -7, "green", 23, "gold", 101, "violet")


def position(count=2, *, base_radius=0, size=32, gold=40):
    settings = GameSettings(map_size=size, seed="intel-fixture", initial_gold=gold,
                            fog_enabled=True, base_vision_radius=base_radius,
                            tower_radius=3, spy_radius=1, spy_cost=4, tower_cost=6)
    board = BoardModel(settings=settings, faction_ids=IDS[:count])
    for index, who in enumerate(IDS[:count]):
        cell = (0, 0) if index == 0 else (size - 1, index * 4)
        board.set_owner(*cell, who)
        board.set_power(*cell, 4)
    factions = [Faction(who, f"Side {who}", "human" if index == 0 else "bot", gold=gold)
                for index, who in enumerate(IDS[:count])]
    state = GameState(board, factions=factions)
    ensure_intel(state)
    return state


def primary(result, kind):
    return next(event for event in result.events if event.kind == kind)


def add_enemy(state, cell=(10, 10), power=7, terrain=MINE):
    state.board.terrain[cell[0]][cell[1]] = terrain
    state.board.set_owner(*cell, "red")
    state.board.set_power(*cell, power)
    state.board.rebuild_statistics()
    state.board.world_revision += 1
    state.touch()
    refresh_intel(state)


class TowerRulesTests(unittest.TestCase):
    def test_build_price_visibility_radius_and_repeated_build_never_recharges(self):
        state, rules = position(base_radius=2), Rules()
        self.assertEqual(view_for(state, 0).cell(3, 3).status, UNKNOWN)
        before_gold = state.factions[0].gold
        result = rules.apply(state, Action("build_tower", 0, target=(0, 0)))
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(state.factions[0].gold, before_gold - 6)
        self.assertEqual(state.board.towers, {(0, 0)})
        self.assertTrue(view_for(state, 0).is_visible((3, 3)))
        self.assertFalse(view_for(state, 0).is_visible((4, 4)))
        self.assertEqual(primary(result, "build").for_faction(0).payload["cost"], 6)
        gold, revision, events = state.factions[0].gold, state.revision, len(state.events)
        duplicate = rules.apply(state, Action("build_tower", 0, target=(0, 0)))
        self.assertFalse(duplicate.ok)
        self.assertEqual(duplicate.code, "already_built")
        self.assertEqual((state.factions[0].gold, state.revision, len(state.events)),
                         (gold, revision, events))

    def test_tower_on_owned_mine_keeps_income_and_rejects_neutral_or_mountain(self):
        state, rules = position(), Rules()
        state.board.terrain[0][0] = MINE
        state.board.rebuild_statistics()
        state.board.world_revision += 1
        refresh_intel(state)
        before = state.board.calc_income(0)
        self.assertTrue(rules.apply(state, Action("build_tower", 0, target=(0, 0))).ok)
        self.assertEqual(state.board.calc_income(0), before)
        gold = state.factions[0].gold
        self.assertFalse(rules.apply(state, Action("build_tower", 0, target=(0, 1))).ok)
        state.board.terrain[0][1] = MOUNTAIN
        self.assertFalse(rules.apply(state, Action("build_tower", 0, target=(0, 1))).ok)
        self.assertEqual(state.factions[0].gold, gold)

    def test_captured_tower_transfers_sight_and_loser_keeps_only_terrain_memory(self):
        state, rules = position(), Rules()
        state.board.set_owner(4, 4, 0)
        state.board.set_power(4, 4, 3)
        state.board.set_owner(4, 5, "red")
        state.board.set_power(4, 5, 10)
        state.board.terrain[7][7] = MINE
        state.board.rebuild_statistics()
        state.board.world_revision += 1
        state.touch()
        refresh_intel(state)
        self.assertTrue(rules.apply(state, Action("build_tower", 0, target=(4, 4))).ok)
        self.assertEqual(view_for(state, 0).cell(7, 7).status, VISIBLE)
        self.assertFalse(view_for(state, "red").is_visible((7, 7)))
        self.assertTrue(rules.end_turn(state).ok)
        captured = rules.apply(state, Action("attack", "red", source=(4, 5), target=(4, 4)))
        self.assertTrue(captured.ok, captured.reason)
        self.assertTrue(captured.combat.captured)
        self.assertEqual(state.board.owner[4][4], "red")
        self.assertIn((4, 4), state.board.towers)
        lost = view_for(state, 0).cell(7, 7)
        self.assertEqual((lost.status, lost.terrain, lost.power), (EXPLORED, MINE, None))
        self.assertTrue(view_for(state, "red").is_visible((7, 7)))
        self.assertEqual(state.board.calc_income(0), state.settings.plain_income)


class SpyRulesTests(unittest.TestCase):
    def test_spy_cost_three_by_three_any_center_and_private_event(self):
        state, rules = position(), Rules()
        add_enemy(state)
        self.assertEqual(view_for(state, 0).cell(10, 10).status, UNKNOWN)
        result = rules.apply(state, Action("spy", 0, target=(10, 10)))
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(state.factions[0].gold, 36)
        view = view_for(state, 0)
        for r in range(9, 12):
            for c in range(9, 12):
                self.assertEqual(view.cell(r, c).status, VISIBLE)
        self.assertEqual(view.cell(8, 10).status, UNKNOWN)
        self.assertEqual(view.cell(10, 12).status, UNKNOWN)
        self.assertEqual(view.cell(10, 10).power, 7)
        event = primary(result, "spy")
        self.assertEqual(event.for_faction(0).payload["cost"], 4)
        self.assertEqual(event.for_faction(0).payload["radius"], 1)
        hidden = event.for_faction("red")
        self.assertIsNone(hidden.actor)
        self.assertIsNone(hidden.cell)
        self.assertNotIn("gold_after", hidden.payload)
        self.assertNotIn("radius", hidden.payload)
        state.board.terrain[5][5] = MOUNTAIN
        state.board.world_revision += 1
        self.assertTrue(rules.apply(state, Action("spy", 0, target=(5, 5))).ok)
        self.assertEqual(state.factions[0].gold, 32)
        self.assertEqual(view_for(state, 0).cell(5, 5).terrain, MOUNTAIN)

    def test_spy_rejects_bad_center_parameters_and_insufficient_gold_atomically(self):
        state, rules = position(gold=3), Rules()
        before = (state.factions[0].gold, state.revision, len(state.events), repr(state.intel))
        for action in (Action("spy", 0, target=(10, 10)),
                       Action("spy", 0, target=(-1, 0)),
                       Action("spy", 0, target=(32, 0)),
                       Action("spy", 0, target=(True, 1)),
                       Action("spy", 0, target=(5, 5), amount=1),
                       Action("spy", 0, source=(0, 0), target=(5, 5)),
                       Action("spy", "red", target=(5, 5))):
            with self.subTest(action=action), patch(
                    "strategy.intel.begin_action", side_effect=AssertionError("invalid action began transaction")):
                self.assertFalse(rules.apply(state, action).ok)
                self.assertEqual((state.factions[0].gold, state.revision, len(state.events), repr(state.intel)), before)

    def test_spies_expire_at_begin_of_requesters_next_turn_with_two_three_or_eight_sides(self):
        for count in (2, 3, 8):
            with self.subTest(count=count):
                state, rules = position(count), Rules()
                old_started = state.intel[0]["turns_started"]
                result = rules.apply(state, Action("spy", 0, target=(10, 10)))
                self.assertTrue(result.ok)
                self.assertEqual(state.intel[0]["spies"][0]["expires_on"], old_started + 1)
                for step in range(1, count + 1):
                    self.assertTrue(rules.end_turn(state).ok)
                    if state.current_actor == 0:
                        self.assertEqual(step, count)
                        self.assertFalse(state.intel[0]["spies"])
                        self.assertFalse(view_for(state, 0).is_visible((10, 10)))
                    else:
                        self.assertTrue(state.intel[0]["spies"])
                        self.assertTrue(view_for(state, 0).is_visible((10, 10)))
                self.assertEqual(state.intel[0]["turns_started"], old_started + 1)
                started = state.intel[0]["turns_started"]
                begin_turn(state, 0)  # Повторный hook того же token ничего не ускоряет.
                self.assertEqual(state.intel[0]["turns_started"], started)
                self.assertEqual(state.factions[0].gold, 37)

    def test_expiry_with_eliminated_slot_and_save_load_does_not_repeat_income(self):
        state, rules = position(8), Rules()
        self.assertTrue(rules.apply(state, Action("spy", 0, target=(10, 10))).ok)
        for r, c in tuple(state.board.territories[-7]):
            state.board.set_owner(r, c, NEUTRAL)
            state.board.set_power(r, c, 0)
        state.touch()
        refresh_intel(state)
        self.assertTrue(rules.end_turn(state).ok)
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(restored.factions[0].gold, 36)
        self.assertTrue(view_for(restored, 0).is_visible((10, 10)))
        for current in (state, restored):
            for _ in range(8):
                if current.current_actor == 0:
                    break
                self.assertTrue(rules.end_turn(current).ok)
            self.assertEqual(current.current_actor, 0)
            self.assertFalse(current.intel[0]["spies"])
            self.assertEqual(current.factions[0].gold, 37)
        self.assertEqual(restored.turn_number, state.turn_number)
        self.assertEqual(restored.round_number, state.round_number)
        self.assertEqual(restored.events, state.events)


class KnowledgeAndHistoryTests(unittest.TestCase):
    def test_unknown_explored_visible_and_hidden_power_is_never_kept_in_memory(self):
        state, rules = position(), Rules()
        add_enemy(state)
        unknown = view_for(state, 0).cell(10, 10)
        self.assertEqual((unknown.status, unknown.terrain, unknown.power), (UNKNOWN, UNKNOWN_TERRAIN, None))
        self.assertTrue(rules.apply(state, Action("spy", 0, target=(10, 10))).ok)
        self.assertEqual(view_for(state, 0).cell(10, 10).power, 7)
        self.assertTrue(rules.end_turn(state).ok)
        self.assertTrue(rules.end_turn(state).ok)
        memory = view_for(state, 0).cell(10, 10)
        self.assertEqual((memory.status, memory.terrain, memory.owner, memory.power),
                         (EXPLORED, MINE, "red", None))
        self.assertNotIn("power", state.intel[0]["cells"][(10, 10)])
        self.assertNotIn("power", loads_game(dumps_game(state)).state.intel[0]["cells"][(10, 10)])

    def test_enemy_spotted_once_and_old_hidden_history_does_not_upgrade_after_reveal(self):
        state, rules = position(), Rules()
        add_enemy(state)
        self.assertTrue(rules.end_turn(state).ok)
        secret = rules.apply(state, Action("recruit", "red", target=(10, 10)))
        self.assertTrue(secret.ok)
        event = primary(secret, "recruit")
        old_view = event.for_faction(0)
        self.assertIsNone(old_view.cell)
        self.assertNotIn("power_after", old_view.payload)
        self.assertNotIn("gold_after", old_view.payload)
        self.assertTrue(rules.end_turn(state).ok)
        reveal = rules.apply(state, Action("spy", 0, target=(10, 10)))
        spotted = [item for item in reveal.events if item.kind == "enemy_spotted"]
        self.assertEqual(len(spotted), 1)
        self.assertEqual(view_for(state, 0).cell(10, 10).power, 8)
        old_count = len([item for item in state.events if item.kind == "enemy_spotted"])
        for _ in range(3):
            refresh_intel(state, emit_spotted=True)
        self.assertEqual(len([item for item in state.events if item.kind == "enemy_spotted"]), old_count)
        self.assertEqual(event.for_faction(0), old_view)
        loaded = loads_game(dumps_game(state)).state
        reloaded_event = next(item for item in loaded.events if item.kind == "recruit")
        self.assertEqual(reloaded_event.for_faction(0), old_view)

    def test_visible_enemy_history_never_exposes_foreign_wallet(self):
        state, rules = position(base_radius=2), Rules()
        add_enemy(state, (0, 1), power=4, terrain=0)
        self.assertTrue(rules.end_turn(state).ok)
        state.factions["red"].gold = 987654
        result = rules.apply(state, Action("recruit", "red", target=(0, 1)))
        self.assertTrue(result.ok)
        view = primary(result, "recruit").for_faction(0)
        self.assertNotIn("gold_before", view.payload)
        self.assertNotIn("gold_after", view.payload)
        self.assertNotIn("987654", repr(view))
        self.assertEqual(economic_report(state, 0).gold, 40)

    def test_authorized_forecast_hides_defender_until_observed_but_backend_combat_is_exact(self):
        state, rules = position(), Rules()
        state.board.set_owner(3, 3, 0)
        state.board.set_power(3, 3, 8)
        add_enemy(state, (3, 4), power=7, terrain=0)
        self.assertFalse(view_for(state, 0).is_visible((3, 4)))
        backend = rules.forecast(state, Action("attack", 0, (3, 3), (3, 4)))
        self.assertTrue(backend.ok)
        self.assertEqual(backend.combat.defender_before, 7)
        hidden = forecast_attack(state, 0, (3, 4), source=(3, 3), rules=rules)
        self.assertIsNone(hidden.combat)
        self.assertTrue(rules.apply(state, Action("spy", 0, target=(3, 4))).ok)
        observed = forecast_attack(state, 0, (3, 4), source=(3, 3), rules=rules)
        self.assertTrue(observed.ok)
        self.assertEqual(observed.combat, backend.combat)
        applied = rules.apply(state, Action("attack", 0, (3, 3), (3, 4)))
        self.assertEqual(applied.combat, observed.combat)

    def test_blind_failed_attack_event_never_reveals_exact_hidden_defender_army(self):
        state, rules = position(), Rules()
        state.board.set_owner(3, 3, 0)
        state.board.set_power(3, 3, 4)
        add_enemy(state, (3, 4), power=9, terrain=0)
        self.assertFalse(view_for(state, 0).is_visible((3, 4)))
        result = rules.apply(state, Action("attack", 0, (3, 3), (3, 4)))
        self.assertTrue(result.ok)
        self.assertFalse(result.combat.captured)
        self.assertEqual((result.combat.defender_before, result.combat.target_remaining), (9, 6))
        event = primary(result, "attack")
        allowed = event.for_faction(0)
        self.assertEqual(allowed.cell, (3, 4))
        self.assertIsNone(allowed.payload.get("power_before"))
        self.assertIsNone(allowed.payload.get("power_after"))
        self.assertIsNone(allowed.payload.get("defender_power"))
        self.assertEqual(allowed.payload.get("source_before"), 4)
        self.assertEqual(allowed.payload.get("source_after"), 1)
        self.assertFalse(view_for(state, 0).is_visible((3, 4)))
        self.assertTrue(rules.apply(state, Action("spy", 0, target=(3, 4))).ok)
        self.assertEqual(view_for(state, 0).cell(3, 4).power, 6)
        self.assertEqual(event.for_faction(0), allowed)

    def test_transaction_context_is_cleared_even_if_event_emitter_raises(self):
        state = position()
        with patch.object(state, "emit", side_effect=RuntimeError("test event failure")):
            with self.assertRaises(RuntimeError):
                Rules().apply(state, Action("capture", 0, target=(0, 1)))
        self.assertIsNone(getattr(state, "_knowledge_context", None))


if __name__ == "__main__":
    unittest.main()
