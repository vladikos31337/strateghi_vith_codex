"""Пехота, одноразовые руины и разграбление: общие правила и отчёты."""

import unittest
from unittest.mock import patch

from strategy.events import freeze
from strategy.intel import EXPLORED, VISIBLE, ensure_intel, refresh_intel, view_for
from strategy.model import BoardModel, Faction, GameState
from strategy.persistence import dumps_game, loads_game
from strategy.reports import economic_report, forecast_attack, inspector_report, owned_overview
from strategy.rules import Action, Rules, calculate_combat
from strategy.settings import GameSettings, INFANTRY, MINE


TARGET = (0, 1)


def position(*, enemy_target=False, mine=False, fog=False, count=2):
    settings = GameSettings(map_size=32, seed="war-fixture", initial_gold=40,
                            ruin_density=0, fog_enabled=fog, base_vision_radius=0)
    ids = (0, "red", -7, "green", 23, "gold", 101, "violet")[:count]
    board = BoardModel(settings=settings, faction_ids=ids)
    for who, cell, power in ((0, (0, 0), 8), ("red", (31, 31), 3)):
        board.set_owner(*cell, who)
        board.set_power(*cell, power)
    for index, who in enumerate(ids[2:], start=2):
        board.set_owner(31, index * 4, who)
        board.set_power(31, index * 4, 3)
    if enemy_target:
        board.set_owner(*TARGET, "red")
        board.set_power(*TARGET, 3)
    if mine:
        board.terrain[TARGET[0]][TARGET[1]] = MINE
        board.rebuild_statistics()
    state = GameState(board, factions=[Faction(0, "Вы", gold=40)] +
                      [Faction(who, str(who), "bot", gold=40) for who in ids[1:]])
    ensure_intel(state)
    return state


def ruin(state, kind, cell=TARGET):
    record = {
        "kind": kind, "amount": state.settings.ruin_gold if kind == "gold" else
        state.settings.ruin_reinforcements if kind == "reinforcement" else 0,
        "center": (20, 20) if kind == "intel" else None,
        "radius": state.settings.ruin_intel_radius if kind == "intel" else 0,
        "used": False,
    }
    state.ruins[cell] = record
    state.mark_object_changed(cell)
    refresh_intel(state)
    return record


def incoming_opportunity(state, actor=0):
    rules = Rules()
    for _ in range(len(state.turn_order) + 1):
        result = rules.end_turn(state)
        assert result.ok, result.reason
        if state.current_actor == actor:
            return result
    raise AssertionError("Turn queue did not return to owner")


def gold_events(result):
    return [(event.kind, event.payload.get("gold_before"), event.payload.get("gold_after"))
            for event in result.events if "gold_before" in event.payload]


class InfantryAndRuinsTests(unittest.TestCase):
    def test_infantry_is_explicit_and_uses_original_battle_without_bonuses(self):
        state = position()
        self.assertEqual(state.settings.unit_type, INFANTRY)
        self.assertEqual(state.board.unit_type, INFANTRY)
        self.assertIs(state.board.infantry, state.board.power)
        battle = calculate_combat(4, 3)
        self.assertEqual(battle.unit_type, INFANTRY)
        self.assertFalse(battle.captured)
        self.assertEqual((battle.source_remaining, battle.target_remaining), (1, 1))
        with self.assertRaises(ValueError):
            GameSettings(unit_type="cavalry")

    def test_first_capture_all_three_fixed_rewards_preview_and_economic_sum(self):
        for kind in ("gold", "reinforcement", "intel"):
            with self.subTest(kind=kind):
                state, rules = position(fog=True), Rules()
                record = ruin(state, kind)
                before_rng = state.board.rng.getstate(), state.rng_ai.getstate()
                before = (freeze(state.ruins), state.factions[0].gold,
                          state.board.power[0][:], state.revision, len(state.events))
                preview = rules.forecast(state, Action("capture", 0, target=TARGET))
                self.assertEqual((freeze(state.ruins), state.factions[0].gold,
                                  state.board.power[0][:], state.revision, len(state.events)), before)
                self.assertEqual(preview.reward_preview["kind"], kind)
                expected_power = 3 if kind == "reinforcement" else 1
                self.assertEqual(preview.final_target_power, expected_power)
                result = rules.apply(state, Action("capture", 0, target=TARGET))
                self.assertTrue(result.ok, result.reason)
                self.assertTrue(record["used"])
                self.assertEqual(state.board.power[0][1], expected_power)
                self.assertEqual(result.final_target_power, expected_power)
                rewards = [event for event in result.events if event.kind == "reward"]
                self.assertEqual(len(rewards), 1)
                self.assertEqual(rewards[0].payload["reward_kind"], kind)
                expected_gold = 42 if kind == "gold" else 37
                self.assertEqual(state.factions[0].gold, expected_gold)
                self.assertEqual(gold_events(result)[0], ("capture", 40, 37))
                if kind == "gold":
                    self.assertEqual(gold_events(result), [("capture", 40, 37), ("reward", 37, 42)])
                if kind == "intel":
                    self.assertEqual(view_for(state, 0).cell(20, 20).status, VISIBLE)
                    self.assertTrue(state.intel[0]["spies"])
                    self.assertEqual(state.intel[0]["spies"][0]["origin"], TARGET)
                report = economic_report(state, 0)
                self.assertEqual((report.spent_total, report.rewards_received, report.adjustments),
                                 (3, 5 if kind == "gold" else 0, 0))
                self.assertEqual(report.accounted_balance, state.factions[0].gold)
                self.assertEqual((state.board.rng.getstate(), state.rng_ai.getstate()), before_rng)

    def test_intel_ruin_is_marked_used_before_grant_and_expires_after_reload(self):
        state, rules = position(fog=True), Rules()
        record = ruin(state, "intel")
        from strategy.intel import grant_ruin_intel
        def verify_before_grant(current, actor, cell):
            self.assertTrue(current.ruins[cell]["used"])
            return grant_ruin_intel(current, actor, cell)
        with patch("strategy.intel.grant_ruin_intel", side_effect=verify_before_grant):
            self.assertTrue(rules.apply(state, Action("capture", 0, target=TARGET)).ok)
        self.assertTrue(record["used"])
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(view_for(restored, 0).cell(20, 20).status, VISIBLE)
        wallet = restored.factions[0].gold
        income = restored.board.calc_income(0)
        incoming_opportunity(restored)
        self.assertEqual(restored.factions[0].gold, wallet + income)
        self.assertEqual(view_for(restored, 0).cell(20, 20).status, EXPLORED)
        self.assertIsNone(view_for(restored, 0).cell(20, 20).power)
        self.assertFalse(restored.intel[0]["spies"])

    def test_intel_reward_does_not_consume_new_base_sight_before_spotted_events(self):
        state = position(fog=True)
        from dataclasses import replace
        state.settings = replace(state.settings, base_vision_radius=2)
        state.board.settings = state.settings
        state.board.set_owner(0, 3, "red")
        state.board.set_power(0, 3, 3)
        state.touch()
        ruin(state, "intel")
        self.assertFalse(view_for(state, 0).is_visible((0, 3)))
        result = Rules().apply(state, Action("capture", 0, target=TARGET))
        self.assertTrue(result.ok)
        self.assertTrue(view_for(state, 0).is_visible((0, 3)))
        spotted = [event for event in result.events if event.kind == "enemy_spotted"
                   and event.actor == 0 and event.cell == (0, 3)]
        self.assertEqual(len(spotted), 1)

    def test_reload_and_recapture_do_not_repeat_any_ruin_reward(self):
        for kind in ("gold", "reinforcement", "intel"):
            with self.subTest(kind=kind):
                state, rules = position(), Rules()
                ruin(state, kind)
                self.assertTrue(rules.apply(state, Action("capture", 0, target=TARGET)).ok)
                state = loads_game(dumps_game(state)).state
                state.board.set_owner(1, 1, "red")
                state.board.set_power(1, 1, 10)
                state.touch()
                refresh_intel(state)
                self.assertTrue(rules.end_turn(state).ok)
                enemy = rules.apply(state, Action("attack", "red", (1, 1), TARGET, amount=5))
                self.assertTrue(enemy.ok)
                self.assertTrue(enemy.combat.captured)
                self.assertFalse(any(event.kind == "reward" for event in enemy.events))
                self.assertTrue(rules.end_turn(state).ok)
                before = state.factions[0].gold
                recaptured = rules.apply(state, Action("attack", 0, (0, 0), TARGET))
                self.assertTrue(recaptured.ok)
                self.assertTrue(recaptured.combat.captured)
                self.assertFalse(any(event.kind == "reward" for event in recaptured.events))
                self.assertEqual(state.factions[0].gold, before)
                self.assertEqual(state.board.power[0][1], recaptured.combat.target_remaining)
                self.assertTrue(state.ruins[TARGET]["used"])
                self.assertIsNone(recaptured.reward_preview)

    def test_partial_attack_forecast_distinguishes_battle_and_final_infantry_reward(self):
        state, rules = position(enemy_target=True), Rules()
        ruin(state, "reinforcement")
        preview = forecast_attack(state, 0, TARGET, source=(0, 0), amount=5,
                                  options={"pillage": True}, rules=rules)
        self.assertTrue(preview.ok)
        self.assertEqual((preview.combat.source_remaining, preview.combat.target_remaining), (3, 2))
        self.assertEqual(preview.final_target_power, 4)
        self.assertIn("+2", preview.reward_note)
        result = rules.apply(state, Action("attack", 0, (0, 0), TARGET, amount=5, options={"pillage": True}))
        self.assertTrue(result.ok)
        self.assertEqual(result.combat, preview.combat)
        self.assertEqual((state.board.power[0][0], state.board.power[0][1]), (3, 4))
        self.assertEqual(state.factions[0].gold, 45)
        self.assertEqual(economic_report(state, 0).adjustments, 0)

    def test_gold_ruin_plus_pillage_logs_disjoint_money_deltas(self):
        state, rules = position(enemy_target=True), Rules()
        ruin(state, "gold")
        result = rules.apply(state, Action("attack", 0, (0, 0), TARGET, amount=5, options={"pillage": True}))
        self.assertTrue(result.ok)
        self.assertEqual(gold_events(result), [("attack", 40, 40), ("reward", 40, 45), ("reward", 45, 50)])
        self.assertEqual([event.payload["reward_kind"] for event in result.events if event.kind == "reward"],
                         ["gold", "pillage"])
        report = economic_report(state, 0)
        self.assertEqual((report.gold, report.rewards_received, report.spent_total, report.adjustments),
                         (50, 10, 0, 0))
        self.assertEqual(report.accounted_balance, 50)


class PillageRulesTests(unittest.TestCase):
    def test_annex_default_does_not_create_loot_or_suppression(self):
        state = position(enemy_target=True, mine=True)
        result = Rules().apply(state, Action("attack", 0, (0, 0), TARGET, amount=5))
        self.assertTrue(result.ok)
        self.assertFalse(state.pillage)
        self.assertEqual(state.factions[0].gold, 40)
        self.assertEqual(state.board.calc_income(0), 4)
        self.assertFalse(any(event.kind == "reward" for event in result.events))

    def test_failed_or_invalid_pillage_never_gives_loot_or_marks_objects(self):
        state, rules = position(enemy_target=True), Rules()
        ruin(state, "gold")
        state.board.set_power(0, 1, 9)
        state.touch()
        failed = rules.apply(state, Action("attack", 0, (0, 0), TARGET, amount=3, options={"pillage": True}))
        self.assertTrue(failed.ok)
        self.assertFalse(failed.combat.captured)
        self.assertIsNone(failed.pillage_preview)
        self.assertFalse(state.pillage)
        self.assertFalse(state.ruins[TARGET]["used"])
        self.assertEqual(state.factions[0].gold, 40)
        self.assertFalse(any(event.kind == "reward" for event in failed.events))
        for action in (Action("capture", 0, target=(1, 0), options={"pillage": True}),
                       Action("attack", 0, (0, 0), TARGET, options={"pillage": 1}),
                       Action("attack", 0, (0, 0), TARGET, options={"pillage": "yes"})):
            before = (state.factions[0].gold, state.board.power[0][:], state.revision)
            self.assertFalse(rules.apply(state, action).ok)
            self.assertEqual((state.factions[0].gold, state.board.power[0][:], state.revision), before)

    def test_exact_three_income_opportunities_then_restored_fourth_income_and_ledger(self):
        state, rules = position(enemy_target=True, mine=True), Rules()
        result = rules.apply(state, Action("attack", 0, (0, 0), TARGET, amount=5, options={"pillage": True}))
        self.assertTrue(result.ok)
        self.assertEqual(state.pillage[TARGET], {"claimed": True, "remaining": 3})
        report = economic_report(state, 0)
        self.assertEqual((report.gold, report.land_income, report.mine_income, report.lost_income,
                          report.next_income), (45, 1, 3, 3, 1))
        for remaining, expected_gold in ((2, 46), (1, 47), (0, 48)):
            turn = incoming_opportunity(state)
            self.assertEqual(state.factions[0].gold, expected_gold)
            self.assertEqual(state.pillage[TARGET]["remaining"], remaining)
            event = next(event for event in turn.events if event.kind == "turn")
            self.assertEqual(event.payload["income"], 1)
            self.assertEqual(economic_report(state, 0).accounted_balance, expected_gold)
            self.assertEqual(economic_report(state, 0).adjustments, 0)
        self.assertEqual(state.board.calc_income(0), 4)
        self.assertEqual(economic_report(state, 0).next_income, 4)
        self.assertEqual(economic_report(state, 0).lost_income, 0)
        incoming_opportunity(state)
        self.assertEqual(state.factions[0].gold, 52)
        self.assertEqual(state.pillage[TARGET], {"claimed": True, "remaining": 0})

    def test_income_clock_counts_owner_opportunities_not_individual_other_side_turns(self):
        for count in (3, 8):
            with self.subTest(factions=count):
                state, rules = position(enemy_target=True, mine=True, count=count), Rules()
                self.assertTrue(rules.apply(state, Action("attack", 0, (0, 0), TARGET,
                                                         options={"pillage": True})).ok)
                for opportunity in range(1, 4):
                    remaining_before = 4 - opportunity
                    for step in range(1, count + 1):
                        self.assertTrue(rules.end_turn(state).ok)
                        expected = remaining_before - 1 if state.current_actor == 0 else remaining_before
                        self.assertEqual(state.pillage[TARGET]["remaining"], expected)
                        if state.current_actor == 0:
                            self.assertEqual(step, count)
                    self.assertEqual(state.factions[0].gold, 45 + opportunity)
                self.assertEqual(state.board.calc_income(0), 4)
                incoming_opportunity(state)
                self.assertEqual(state.factions[0].gold, 52)

    def test_owner_change_preserves_remaining_and_old_claim_blocks_second_loot(self):
        state, rules = position(enemy_target=True, mine=True), Rules()
        self.assertTrue(rules.apply(state, Action("attack", 0, (0, 0), TARGET, amount=5,
                                                 options={"pillage": True})).ok)
        incoming_opportunity(state)
        self.assertEqual(state.pillage[TARGET]["remaining"], 2)
        state.board.set_owner(1, 1, "red")
        state.board.set_power(1, 1, 10)
        state.touch()
        self.assertTrue(rules.end_turn(state).ok)
        repeat = rules.apply(state, Action("attack", "red", (1, 1), TARGET, amount=5,
                                           options={"pillage": True}))
        self.assertEqual(repeat.code, "already_pillaged")
        annex = rules.apply(state, Action("attack", "red", (1, 1), TARGET, amount=5))
        self.assertTrue(annex.ok)
        self.assertTrue(annex.combat.captured)
        self.assertEqual(state.pillage[TARGET]["remaining"], 2)
        self.assertEqual(state.board.cell_income(*TARGET), 0)
        self.assertFalse(any(event.kind == "reward" for event in annex.events))
        state = loads_game(dumps_game(state)).state
        self.assertEqual(state.pillage[TARGET], {"claimed": True, "remaining": 2})
        self.assertTrue(rules.end_turn(state).ok)
        self.assertEqual(state.pillage[TARGET]["remaining"], 2)
        # Следующая возможность нового владельца: было2, стало1, доход всё ещё0.
        self.assertTrue(rules.end_turn(state).ok)
        self.assertEqual(state.pillage[TARGET]["remaining"], 1)
        self.assertEqual(state.board.cell_income(*TARGET), 0)
        incoming_opportunity(state, "red")
        self.assertEqual(state.pillage[TARGET], {"claimed": True, "remaining": 0})
        self.assertEqual(state.board.cell_income(*TARGET), 3)
        before = state.factions["red"].gold
        state.board.set_owner(0, 1, 0)
        state.board.set_power(0, 1, 1)
        state.touch()
        forever = rules.apply(state, Action("attack", "red", (1, 1), TARGET,
                                             options={"pillage": True}))
        self.assertEqual(forever.code, "already_pillaged")
        self.assertEqual(state.factions["red"].gold, before)

    def test_reload_mid_suppression_keeps_income_clock_and_never_reissues_loot(self):
        state, rules = position(enemy_target=True, mine=True), Rules()
        self.assertTrue(rules.apply(state, Action("attack", 0, (0, 0), TARGET,
                                                 options={"pillage": True})).ok)
        incoming_opportunity(state)
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(economic_report(loaded, 0), economic_report(state, 0))
        for _ in range(3):
            incoming_opportunity(state)
            incoming_opportunity(loaded)
        self.assertEqual(loaded.pillage, state.pillage)
        self.assertEqual([f.gold for f in loaded.factions.values()], [f.gold for f in state.factions.values()])
        self.assertEqual(loaded.events, state.events)
        rewards = [event for event in loaded.events if event.kind == "reward"
                   and event.payload.get("reward_kind") == "pillage"]
        self.assertEqual(len(rewards), 1)


class WarKnowledgeReportsTests(unittest.TestCase):
    def test_inspector_uses_only_permitted_ruin_pillage_and_effective_own_income(self):
        state = position(enemy_target=True, mine=True, fog=True)
        ruin(state, "reinforcement")
        hidden = inspector_report(state, 0, TARGET, source=(0, 0))
        self.assertIsNone(hidden.ruin)
        self.assertIsNone(hidden.pillage)
        self.assertIsNone(forecast_attack(state, 0, TARGET, source=(0, 0)).combat)
        self.assertTrue(Rules().apply(state, Action("spy", 0, target=TARGET)).ok)
        seen = inspector_report(state, 0, TARGET, source=(0, 0))
        self.assertEqual(seen.ruin["kind"], "reinforcement")
        self.assertIn("+2", seen.reward_note)
        result = Rules().apply(state, Action("attack", 0, (0, 0), TARGET, amount=5,
                                             options={"pillage": True}))
        self.assertTrue(result.ok)
        own = inspector_report(state, 0, TARGET)
        self.assertTrue(own.ruin["used"])
        self.assertEqual(own.pillage, {"claimed": True, "remaining": 3})
        self.assertEqual(own.income, 0)
        self.assertEqual(own.potential_income, 3)
        row = next(row for row in owned_overview(state, 0).rows if row.cell == TARGET)
        self.assertEqual(row.income, 0)

    def test_hidden_ruin_used_state_and_private_reward_history_do_not_leak_after_capture(self):
        state, rules = position(fog=True), Rules()
        cell = (10, 10)
        ruin(state, "gold", cell)
        state.board.set_owner(10, 9, "red")
        state.board.set_power(10, 9, 3)
        state.touch()
        refresh_intel(state)
        self.assertTrue(rules.apply(state, Action("spy", 0, target=cell)).ok)
        incoming_opportunity(state)
        self.assertEqual(view_for(state, 0).cell(*cell).status, EXPLORED)
        self.assertTrue(rules.end_turn(state).ok)
        captured = rules.apply(state, Action("capture", "red", target=cell))
        self.assertTrue(captured.ok)
        reward = next(event for event in captured.events if event.kind == "reward")
        old_view = reward.for_faction(0)
        self.assertEqual(old_view.kind, "hidden")
        remembered = inspector_report(state, 0, cell)
        self.assertFalse(remembered.ruin["used"])
        self.assertIsNone(remembered.power)
        self.assertTrue(state.ruins[cell]["used"])
        self.assertTrue(rules.end_turn(state).ok)
        self.assertTrue(rules.apply(state, Action("spy", 0, target=cell)).ok)
        self.assertTrue(inspector_report(state, 0, cell).ruin["used"])
        self.assertEqual(reward.for_faction(0), old_view)
        self.assertNotIn("gold_after", old_view.payload)

    def test_hidden_pillage_ticks_keep_last_seen_remaining_without_claimant_identity(self):
        state, rules = position(fog=True), Rules()
        cell = (10, 10)
        state.board.set_owner(*cell, "red")
        state.board.set_power(*cell, 3)
        state.set_pillage(cell, 3)
        self.assertTrue(rules.apply(state, Action("spy", 0, target=cell)).ok)
        self.assertEqual(inspector_report(state, 0, cell).pillage["remaining"], 3)
        self.assertTrue(rules.end_turn(state).ok)  # red opportunity3→2, still visible.
        self.assertEqual(inspector_report(state, 0, cell).pillage["remaining"], 2)
        self.assertTrue(rules.end_turn(state).ok)  # requester spy expires.
        self.assertEqual(view_for(state, 0).cell(*cell).status, EXPLORED)
        self.assertTrue(rules.end_turn(state).ok)  # hidden red opportunity2→1.
        self.assertEqual(state.pillage[cell]["remaining"], 1)
        remembered = inspector_report(state, 0, cell).pillage
        self.assertEqual(remembered, {"claimed": True, "remaining": 2})
        self.assertEqual(set(remembered), {"claimed", "remaining"})


if __name__ == "__main__":
    unittest.main()
