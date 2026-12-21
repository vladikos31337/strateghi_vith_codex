"""Real turn finances, one-use undo dependencies and initial-snapshot logistics."""

import copy
import json
import unittest
from unittest.mock import patch

from test_yellow_combat import A, battle, set_army
from strategy.armies import army_at, composition, identity_refs
from strategy.orders import OrdersEngine, prepare_logistics, issue_prepared_logistics, reserved_at
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.intel import UNKNOWN, view_for
from strategy.reports import economic_report, inspector_report, ReportCache
from strategy.rules import Action, Rules
from strategy.settings import MINE
from strategy.turns import PHASES
from test_persistence_stream import classic_pack


def route_position(*, fog=False):
    state = battle(own=[((3, 4), 4), ((3, 5), 2)], target=(10, 10), fog=fog)
    set_army(state, A, ("infantry", 8, 0, False, False))
    return state


def incoming_zero(state, *, phases=None):
    state.current_index, state.phase = 1, "bot"  # Prepared outgoing opponent; incoming effects use real Rules.
    result = Rules().end_turn(state, max_begin_phases=phases)
    assert result.ok, result.reason
    return result


class HireUndoTests(unittest.TestCase):
    def test_receipt_cannot_be_retargeted_to_an_old_veteran_or_earlier_unused_hire(self):
        for earlier_hire in (False, True):
            with self.subTest(earlier_hire=earlier_hire):
                state = route_position()
                set_army(state, A, ("infantry", 4, 3, False, False))
                old = identity_refs(army_at(state.board, A))
                if earlier_hire:
                    self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
                    old = state.last_recruits[0]["troops"]
                self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
                document = json.loads(dumps_game(state))
                wrong = copy.deepcopy(state.last_recruits)
                ref = dict(old[0], count=1)
                wrong[0]["troops"] = (ref,)
                document["extensions"]["last_recruits"] = classic_pack(wrong)
                with self.assertRaises(SaveError):
                    loads_game(json.dumps(document))

    def test_hired_guard_enabling_old_flank_support_blocks_refund_without_passive_xp(self):
        state = battle(own=[((2, 4), 1), ((4, 4), 2)], target=(3, 4))
        set_army(state, (2, 4), ("infantry", 1, 0, False, False))
        self.assertTrue(Rules().apply(state, Action("recruit", 0, target=(2, 4))).ok)
        used = Rules().apply(state, Action("attack", 0, A, (3, 4), 10))
        self.assertEqual(used.combat.flank_percent, 25)
        self.assertFalse(Rules().apply(state, Action("undo_recruit", 0)).ok)
        self.assertTrue(any("dependent_garrison" in reasons for reasons in state.recruit_usage.values()))
        self.assertTrue(all(group["xp"] == 0 for group in army_at(state.board, (2, 4))))

    def test_exact_paid_refund_after_later_barracks_and_failure_separate_ledger(self):
        state = route_position()
        set_army(state, A, ("infantry", 4, 3, False, False), ("archer", 4, 1, True, False))
        old = tuple(dict(group) for group in army_at(state.board, A))
        self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
        self.assertTrue(Rules().apply(state, Action("build_barracks", 0, target=A)).ok)
        self.assertFalse(Rules().apply(state, Action("recruit", 0, target=A, options={"unit_type": "wizard"})).ok)
        before = copy.deepcopy((state.board.armies, state.last_recruits, state.recruit_usage))
        preview = Rules().forecast(state, Action("undo_recruit", 0))
        self.assertEqual(preview.refund, 2)
        self.assertEqual((state.board.armies, state.last_recruits, state.recruit_usage), before)
        self.assertEqual(inspector_report(state, 0, (0, 0)).actions["undo_recruit"].refund, 2)
        self.assertTrue(Rules().apply(state, Action("undo_recruit", 0)).ok)
        self.assertEqual(army_at(state.board, A), old)
        self.assertEqual(state.factions[0].gold, 92)
        report = economic_report(state, 0)
        self.assertEqual((report.spent_total, report.refunds_received, report.net_spent, report.rewards_received,
                          report.adjustments, report.accounted_balance), (10, 2, 8, 0, 0, 92))
        self.assertFalse(Rules().apply(state, Action("undo_recruit", 0)).ok)

    def test_save_reload_preserves_unused_receipt_and_refund_once_without_callbacks(self):
        state = route_position()
        self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
        text = dumps_game(state)
        with patch.object(Rules, "apply", side_effect=AssertionError("reader replayed action")), \
             patch.object(Rules, "resume_begin_turn", side_effect=AssertionError("reader resumed phase")):
            loaded = loads_game(text).state
        self.assertEqual(loaded.factions[0].gold, 98)
        self.assertTrue(Rules().apply(loaded, Action("undo_recruit", 0)).ok)
        twice = loads_game(dumps_game(loaded)).state
        self.assertEqual(twice.factions[0].gold, 100)
        self.assertFalse(Rules().apply(twice, Action("undo_recruit", 0)).ok)
        self.assertEqual(twice.factions[0].gold, 100)

    def test_moving_old_guard_then_returning_still_uses_unmoved_fresh_hire(self):
        state = route_position()
        set_army(state, A, ("infantry", 1, 0, False, False))
        old = identity_refs(army_at(state.board, A))
        self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
        self.assertTrue(Rules().apply(state, Action("move", 0, A, (3, 4), 1, {"selection": old})).ok)
        self.assertTrue(Rules().apply(state, Action("move", 0, (3, 4), A, 1, {"selection": old})).ok)
        self.assertEqual(state.board.power[3][3], 2)
        self.assertEqual(Rules().validate(state, Action("undo_recruit", 0)).code, "recruit_used")
        self.assertIn("dependent_garrison", next(iter(state.recruit_usage.values())))

    def test_cancelled_reservation_and_rally_never_restore_undo(self):
        for fresh_selected in (False, True):
            with self.subTest(fresh_selected=fresh_selected):
                state = route_position()
                set_army(state, A, ("infantry", 1, 0, False, False))
                old = identity_refs(army_at(state.board, A))
                self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
                refs = state.last_recruits[0]["troops"] if fresh_selected else old
                engine = OrdersEngine(state)
                order = engine.queue_route(0, A, (3, 4), 1, selection=refs).order
                self.assertTrue(engine.cancel(order["id"]).ok)
                self.assertFalse(Rules().apply(state, Action("undo_recruit", 0)).ok)
        state = route_position()
        self.assertTrue(OrdersEngine(state).set_rally(0, A, (3, 5)).ok)
        self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
        self.assertFalse(Rules().apply(state, Action("undo_recruit", 0)).ok)

    def test_end_turn_clears_undo_usage_and_provenance_preserving_physical_traits(self):
        state = route_position()
        self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
        before = [(g["lot_id"], g["offset"], g["count"], g["type"], g["xp"], g["shot_used"], g["charge_used"])
                  for g in army_at(state.board, A)]
        self.assertTrue(Rules().end_turn(state).ok)
        self.assertNotIn(0, state.last_recruits)
        self.assertTrue(all(g["recruit_id"] is None for g in army_at(state.board, A)))
        self.assertEqual([(g["lot_id"], g["offset"], g["count"], g["type"], g["xp"], g["shot_used"], g["charge_used"])
                          for g in army_at(state.board, A)], before)


class UpkeepPhaseTests(unittest.TestCase):
    def test_paid_income_or_upkeep_receipt_before_completion_mark_never_replays_money_or_events(self):
        for phases in (2, 3):
            with self.subTest(boundary=phases):
                state = self.fixture()
                incoming_zero(state, phases=phases)
                record = state.turn_phases[0]
                record["completed"].pop()  # Controlled boundary: receipt committed, prefix mark not yet made.
                loaded = loads_game(dumps_game(state)).state
                self.assertTrue(Rules().resume_begin_turn(loaded).ok)
                self.assertEqual((loaded.factions[0].gold, loaded.board.total_troops(0)), (0, 160))
                self.assertEqual(sum(event.kind == "turn" and event.actor == 0 for event in loaded.events), 1)
                self.assertEqual(sum(event.kind == "upkeep" and event.actor == 0 for event in loaded.events), 1)
                report = economic_report(loaded, 0)
                self.assertEqual((report.income_received, report.expenses["upkeep"], report.adjustments), (20, 20, 0))

    def test_completed_prefix_missing_receipt_and_forged_initial_prefix_are_rejected(self):
        state = self.fixture()
        incoming_zero(state, phases=1)
        document = json.loads(dumps_game(state))
        for corruption in ("missing", "legacy", "initial"):
            with self.subTest(corruption=corruption):
                phases = copy.deepcopy(state.turn_phases)
                if corruption == "missing":
                    phases[0]["receipts"].pop("world")
                else:
                    phases[0][corruption] = True
                bad = copy.deepcopy(document)
                bad["extensions"]["turn_phases"] = classic_pack(phases)
                with self.assertRaises(SaveError):
                    loads_game(json.dumps(bad))

    def test_dirty_hire_forecast_preserves_live_capital_and_economy_caches(self):
        state = battle(own=[((3, 4), 4), ((3, 5), 2)], target=(10, 10),
                       supply_enabled=True, upkeep_enabled=True)
        state.board.set_owner(*A, "red")  # Invalidated capital remains pending until actual refresh.
        before = copy.deepcopy((state.capitals, state.board._supply_dirty, state.board._economy_dirty,
                                state.board._income_articles, state.board._economy_versions))
        self.assertTrue(Rules().forecast(state, Action("recruit", 0, target=(3, 4))).ok)
        self.assertEqual((state.capitals, state.board._supply_dirty, state.board._economy_dirty,
                          state.board._income_articles, state.board._economy_versions), before)

    def test_all_classes_count_as_warriors_and_human_bot_deficit_order_is_identical(self):
        outcomes = []
        from strategy.settings import FOREST
        for controller in ("human", "bot"):
            state = battle(target=(10, 10), upkeep_enabled=True)
            state.factions[0].controller = controller
            state.factions[0].gold = 0
            state.board.set_terrain(*A, FOREST)
            set_army(state, A, ("infantry", 1, 0, False, False), ("cavalry", 10, 0, False, True),
                     ("archer", 10, 0, True, False), ("artillery", 10, 3, True, False))
            incoming_zero(state)
            receipt = state.turn_phases[0]["receipts"]["upkeep"]
            self.assertEqual((receipt["field"], receipt["free"], receipt["demobilize"], receipt["paid"]), (30, 10, 20, 0))
            outcomes.append([(g["type"], g["count"], g["xp"], g["shot_used"], g["charge_used"])
                             for g in army_at(state.board, A)])
        self.assertEqual(outcomes, [[("archer", 1, 0, False, False), ("artillery", 10, 3, False, False)]] * 2)

    def fixture(self, *, pillaged=False, reserved=False):
        owned = [((3, col), 1) for col in range(1, 11) if col != 3]
        state = battle(own=owned, target=(10, 10), supply_enabled=True, upkeep_enabled=True)
        for col in range(1, 6):
            state.board.set_terrain(3, col, MINE)
        set_army(state, A, ("infantry", 191, 0, False, False))
        state.factions[0].gold = 0
        if pillaged:
            state.set_pillage((3, 1), 1)
        if reserved:
            self.assertTrue(OrdersEngine(state).queue_route(0, A, (3, 4), 5).ok)
        return state

    def test_actual_200_warriors_income20_free50_demob40_paid20_no_garrison_loss(self):
        state = self.fixture(reserved=True)
        incoming_zero(state)
        self.assertEqual((state.board.total_troops(0), state.factions[0].gold), (160, 0))
        self.assertTrue(all(state.board.power[r][c] >= 1 for r, c in state.board.territories[0]))
        self.assertEqual(state.orders[0]["status"], "stopped")
        receipt = state.turn_phases[0]["receipts"]["upkeep"]
        self.assertEqual((receipt["eligible_base"], receipt["free"], receipt["demobilize"], receipt["paid"]), (20, 50, 40, 20))
        report = economic_report(state, 0)
        self.assertEqual((report.income_received, report.expenses["upkeep"], report.accounted_balance, report.adjustments), (20, 20, 0, 0))
        self.assertEqual(state.stats["losses"][0], 0)  # Demobilization is not a combat statistic.

    def test_pre_tick_base_and_partial_phase_reload_resume_once(self):
        state = self.fixture(pillaged=True)
        incoming_zero(state, phases=2)
        self.assertEqual(state.turn_phases[0]["completed"], ["world", "income"])
        self.assertEqual((state.factions[0].gold, state.board.total_troops(0), state.pillage[(3, 1)]["remaining"]), (17, 200, 0))
        self.assertEqual(Rules().apply(state, Action("recruit", 0, target=A)).code, "turn_preparing")
        with patch.object(Rules, "resume_begin_turn", side_effect=AssertionError("reader ran phases")):
            loaded = loads_game(dumps_game(state)).state
        self.assertEqual((loaded.factions[0].gold, loaded.board.total_troops(0)), (17, 200))
        self.assertTrue(Rules().resume_begin_turn(loaded).ok)
        self.assertEqual((loaded.factions[0].gold, loaded.board.total_troops(0)), (0, 139))
        receipt = loaded.turn_phases[0]["receipts"]["upkeep"]
        self.assertEqual((receipt["eligible_base"], receipt["free"], receipt["paid"], receipt["demobilize"]), (17, 44, 17, 61))
        report = economic_report(loaded, 0)
        self.assertEqual((report.income_received, report.next_income, report.upkeep["cost"]), (17, 20, 16))
        before = (loaded.factions[0].gold, loaded.board.total_troops(0), len(loaded.events), loaded.rng_ai.getstate(), copy.deepcopy(loaded.ai_memory))
        Rules().resume_begin_turn(loaded)
        self.assertEqual((loaded.factions[0].gold, loaded.board.total_troops(0), len(loaded.events), loaded.rng_ai.getstate(), loaded.ai_memory), before)


class PermanentLogisticsTests(unittest.TestCase):
    def test_false_or_float_actor_cannot_alias_zero_reservations_or_cancel_metadata(self):
        state = route_position()
        engine = OrdersEngine(state)
        order = engine.queue_route(0, A, (3, 5), 1).order
        self.assertTrue(engine.save_group(0, "front", [A]).ok)
        self.assertTrue(engine.set_rally(0, A, (3, 5)).ok)
        for invalid in (False, 0.0):
            self.assertEqual(reserved_at(state, invalid, A), 0)
            self.assertEqual(engine.available(invalid, A), 0)
            self.assertFalse(engine.cancel(order["id"], actor=invalid).ok)
            self.assertFalse(engine.delete_group(invalid, "front").ok)
            self.assertFalse(engine.cancel_rally(invalid, A).ok)
        self.assertEqual(order["status"], "active")
        self.assertEqual(reserved_at(state, 0, A), 1)

    def test_mixed_reserve_preserves_every_identity_trait_and_idle_middle_is_not_harvested(self):
        state = route_position()
        set_army(state, A, ("infantry", 4, 0, False, False), ("cavalry", 3, 3, False, True),
                 ("archer", 2, 1, True, False), ("artillery", 1, 1, True, False))
        def physical():
            return {(tuple(g["lot_id"]), g["offset"] + n): (g["type"], g["xp"], g["shot_used"], g["charge_used"])
                    for cell in state.board.territories[0] for g in army_at(state.board, cell) for n in range(g["count"])}
        before = physical()
        self.assertTrue(Rules().apply(state, Action("set_logistics", 0, A, (3, 4),
            options={"reserve": {"infantry": 2, "cavalry": 1, "archer": 1}})).ok)
        self.assertTrue(Rules().apply(state, Action("set_logistics", 0, (3, 4), (3, 5),
            options={"reserve": {"infantry": 4}})).ok)
        prepared = prepare_logistics(state, 0)
        self.assertEqual([entry["amount"] for entry in prepared["entries"]], [6, 0])
        issue_prepared_logistics(state, 0, prepared)
        self.assertTrue(all(result.ok for result in OrdersEngine(state).drain()))
        self.assertEqual([state.board.power[3][c] for c in (3, 4, 5)], [4, 10, 2])
        self.assertEqual(composition(army_at(state.board, A)), {"infantry": 2, "cavalry": 1, "archer": 1})
        self.assertEqual(physical(), before)

    def set_routes(self, state):
        self.assertTrue(Rules().apply(state, Action("set_logistics", 0, A, (3, 4), options={"reserve": {"infantry": 3}})).ok)
        self.assertTrue(Rules().apply(state, Action("set_logistics", 0, (3, 4), (3, 5), options={"reserve": {"infantry": 1}})).ok)

    def test_cross_routes_send_only_initial_free_warriors_and_next_turn_then_forwards_arrivals(self):
        state = route_position()
        self.set_routes(state)
        incoming_zero(state)
        self.assertEqual([state.board.power[3][c] for c in (3, 4, 5)], [8, 4, 2])
        self.assertEqual([order["amount"] for order in OrdersEngine(state).active], [5, 3])
        self.assertTrue(all(item.ok for item in OrdersEngine(state).drain()))
        self.assertEqual([state.board.power[3][c] for c in (3, 4, 5)], [3, 6, 5])
        self.assertTrue(Rules().end_turn(state).ok)
        self.assertTrue(Rules().end_turn(state).ok)
        self.assertTrue(all(item.ok for item in OrdersEngine(state).drain()))
        self.assertEqual([state.board.power[3][c] for c in (3, 4, 5)], [3, 1, 10])

    def test_initial_preparation_and_partially_issued_saved_cursor_never_duplicates(self):
        state = route_position()
        self.set_routes(state)
        before = copy.deepcopy((state.board.armies, state.logistics, state.orders, state.recruit_usage))
        prepare_logistics(state, 0)
        self.assertEqual((state.board.armies, state.logistics, state.orders, state.recruit_usage), before)
        incoming_zero(state, phases=7)
        prepared = state.turn_phases[0]["receipts"]["dispatch_prepared"]
        self.assertFalse(state.orders)
        issue_prepared_logistics(state, 0, prepared, limit=1)
        self.assertEqual((prepared["cursor"], len(state.orders)), (1, 1))
        loaded = loads_game(dumps_game(state)).state
        Rules().resume_begin_turn(loaded)
        self.assertEqual([order["amount"] for order in loaded.orders], [5, 3])
        self.assertEqual(loaded.turn_phases[0]["receipts"]["dispatch_issued"]["issued"], 2)
        self.assertEqual(loaded.turn_phases[0]["completed"], list(PHASES))
        self.assertTrue(all(item.ok for item in OrdersEngine(loaded).drain()))
        self.assertEqual([loaded.board.power[3][c] for c in (3, 4, 5)], [3, 6, 5])

    def test_cycle_pause_edit_delete_stable_ids_and_blocked_path_pause(self):
        state = route_position()
        rules = Rules()
        self.assertTrue(rules.apply(state, Action("set_logistics", 0, A, (3, 4))).ok)
        self.assertEqual(rules.apply(state, Action("set_logistics", 0, (3, 4), A)).code, "cycle")
        self.assertTrue(rules.apply(state, Action("pause_logistics", 0, A)).ok)
        self.assertTrue(rules.apply(state, Action("set_logistics", 0, (3, 4), A)).ok)
        self.assertEqual(rules.apply(state, Action("pause_logistics", 0, A, options={"paused": False})).code, "cycle")
        self.assertTrue(rules.apply(state, Action("cancel_logistics", 0, (3, 4))).ok)
        self.assertTrue(rules.apply(state, Action("set_logistics", 0, A, (3, 5), options={"reserve": {"infantry": 3}})).ok)
        state.board.set_owner(3, 4, "red")
        incoming_zero(state)
        self.assertFalse(state.logistics[0][A]["enabled"])
        self.assertTrue(state.logistics[0][A]["reason"])
        self.assertFalse(state.orders)
        state.board.set_owner(*A, "red")
        self.assertTrue(rules.apply(state, Action("cancel_logistics", 0, A)).ok)

    def test_network_paths_cache_ignores_army_changes_and_own_only_view(self):
        state = route_position(fog=True)
        self.set_routes(state)
        cache = ReportCache()
        cache.logistics(state, 0)
        with patch("strategy.orders.find_route", side_effect=AssertionError("army/view triggered BFS")):
            state.board.set_power(*A, 9)
            state.board.set_owner(9, 9, "red")
            state.board.set_power(9, 9, 1)
            self.assertEqual(view_for(state, 0).status((9, 9)), UNKNOWN)
            state.set_pillage((3, 4), 2)
            state.set_building((3, 4), "market")
            state.bookmarks[0] = {"camera": (1, 2, .5)}
            rows = cache.logistics(state, 0)
            self.assertTrue(Rules().apply(state, Action("pause_logistics", 0, A)).ok)
            self.assertTrue(Rules().apply(state, Action("set_logistics", 0, A, (3, 4),
                options={"reserve": {"infantry": 4}, "enabled": False})).ok)
            cache.logistics(state, 0)
        self.assertEqual(len(rows), 2)
        from strategy.orders import find_route
        self.assertTrue(Rules().apply(state, Action("capture", 0, target=(2, 3))).ok)
        with patch("strategy.orders.find_route", wraps=find_route) as calls:
            cache.logistics(state, 0)
            self.assertGreater(calls.call_count, 0)
        state.board.set_owner(3, 4, "red")
        with patch("strategy.orders.find_route", wraps=find_route) as calls:
            broken = cache.logistics(state, 0)
            self.assertGreater(calls.call_count, 0)
            self.assertTrue(all(not row["path"] for row in broken))
        self.assertEqual(cache.logistics(state, "red"), ())

    def test_legacy_rule_one_keeps_free_old_finances_and_new_factory_enables_upkeep(self):
        from strategy.configuration import NewGameConfig, prepare_new_game
        state = battle(own=[((3, 4), 1), ((3, 5), 1)], target=(10, 10), rule=1)
        set_army(state, A, ("infantry", 198, 0, False, False))
        state.factions[0].gold = 0
        incoming_zero(state)
        self.assertEqual((state.board.total_troops(0), state.factions[0].gold), (200, 3))
        self.assertFalse(any(event.kind == "upkeep" for event in state.events))
        self.assertFalse(Rules().apply(state, Action("set_logistics", 0, A, (3, 4))).ok)
        fresh = prepare_new_game(NewGameConfig(map_size=64, seed=123))
        self.assertTrue(fresh.settings.upkeep_enabled)
        self.assertEqual(fresh.factions[1].gold, 6)
        self.assertEqual(fresh.turn_phases[1]["completed"], list(PHASES))
        self.assertFalse(any(event.kind in {"turn", "upkeep"} for event in fresh.events))


if __name__ == "__main__":
    unittest.main()
