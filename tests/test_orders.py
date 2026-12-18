"""Fixed-N routes and reservation conservation, including persisted crossings."""

import copy
import unittest
from unittest.mock import patch

from strategy.model import GameState
from strategy.orders import OrdersEngine, current_cell, find_route, reserved_at
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.rules import Action, Rules
from strategy.settings import AI, PLAYER, NEUTRAL, GameSettings

A, B, C, D = (2, 1), (2, 2), (2, 3), (3, 2)


class OrdersTests(unittest.TestCase):
    def setUp(self):
        self.state = GameState.new_game(GameSettings(map_size=8, seed="orders",
                                                    mountain_density=0, mine_density=0))
        for cell, power in ((A, 8), (B, 4), (C, 2), (D, 7)):
            self.state.board.set_owner(*cell, PLAYER)
            self.state.board.set_power(*cell, power)
        self.engine = OrdersEngine(self.state)
        self.rules = Rules()

    def powers(self):
        return tuple(self.state.board.power[r][c] for r, c in (A, B, C, D))

    def total(self):
        return sum(sum(row) for row in self.state.board.power)

    def test_fixed_five_keeps_intermediate_garrison(self):
        before = self.total()
        issued = self.engine.issue(PLAYER, A, C, 5)
        self.assertTrue(issued.ok)
        self.assertEqual(self.powers(), (8, 4, 2, 7))
        self.assertEqual(reserved_at(self.state, PLAYER, A), 5)
        self.engine.step()
        self.assertEqual(self.powers(), (3, 9, 2, 7))
        self.assertEqual(reserved_at(self.state, PLAYER, A), 0)
        self.assertEqual(reserved_at(self.state, PLAYER, B), 5)
        self.engine.step()
        self.assertEqual(self.powers(), (3, 4, 7, 7))
        self.assertEqual(issued.order["status"], "done")
        self.assertFalse(self.engine.active)
        self.assertEqual(self.total(), before)
        self.assertEqual(self.state.events[-1].kind, "order_done")

    def test_crossing_group_reserves_all_sources_before_moving(self):
        before = self.total()
        result = self.engine.batch_group(PLAYER, [A, D], C, 5)
        self.assertEqual(len(result.successful), 2)
        self.assertEqual(self.powers(), (8, 4, 2, 7))
        self.assertEqual(self.engine.available(PLAYER, A), 2)
        self.assertEqual(self.engine.available(PLAYER, D), 1)
        self.engine.step()
        self.assertEqual(self.powers(), (3, 14, 2, 2))
        self.assertEqual(reserved_at(self.state, PLAYER, B), 10)
        self.engine.step()
        self.assertEqual(self.powers(), (3, 4, 12, 2))
        self.assertEqual(self.total(), before)

    def test_opposite_routes_preserve_both_reserves_and_base_garrisons(self):
        self.assertTrue(self.engine.issue(PLAYER, A, C, 5))
        self.assertTrue(self.engine.issue(PLAYER, C, A, 1))
        before = self.total()
        self.engine.drain()
        self.assertEqual(self.powers()[:3], (4, 4, 6))
        self.assertEqual(self.total(), before)

    def test_group_duplicate_source_and_partial_failures_do_not_double_send(self):
        group = self.engine.batch_group(PLAYER, [A, A, (5, 5), D], C, 5)
        self.assertEqual(len(group.successful), 2)
        self.assertEqual(len(group.failed), 2)
        self.assertEqual(group.results[1].code, "duplicate_source")
        self.assertEqual(reserved_at(self.state, PLAYER, A), 5)
        self.assertFalse(self.engine.issue(PLAYER, A, C, 3))
        self.engine.drain()
        self.assertEqual(self.powers(), (3, 4, 12, 2))

    def test_direct_move_attack_and_forged_order_id_cannot_steal(self):
        order = self.engine.issue(PLAYER, A, C, 5).order
        self.assertFalse(self.rules.apply(self.state, Action("move", PLAYER, A, B, 3)))
        self.state.board.set_owner(1, 1, AI)
        self.state.board.set_power(1, 1, 1)
        self.assertFalse(self.rules.apply(self.state, Action("attack", PLAYER, A, (1, 1), 3)))
        self.assertFalse(self.rules.apply(self.state, Action("attack", PLAYER, A, (1, 1), 5,
                                                            {"order_id": order["id"]})))
        self.assertFalse(self.rules.apply(self.state, Action("move", PLAYER, A, B, 6,
                                                            {"order_id": order["id"]})))
        self.assertTrue(self.rules.apply(self.state, Action("move", PLAYER, A, B, 2)))
        self.assertEqual(self.state.board.power[A[0]][A[1]], 6)
        self.engine.drain()
        self.assertEqual(self.powers()[:3], (1, 6, 7))

    def test_authorized_direct_step_advances_cursor_so_cannot_repeat(self):
        order = self.engine.issue(PLAYER, A, C, 5).order
        action = Action("move", PLAYER, A, B, 5, {"order_id": order["id"]})
        self.assertTrue(self.rules.apply(self.state, action))
        self.assertEqual(current_cell(order), B)
        self.assertFalse(self.rules.apply(self.state, action))
        self.engine.step()
        self.assertEqual(self.powers()[:3], (3, 4, 7))

    def test_cancel_releases_current_reserve_without_moving_troops(self):
        order = self.engine.issue(PLAYER, A, C, 5).order
        self.engine.step()
        before = self.powers()
        self.assertTrue(self.engine.cancel(order["id"]))
        self.assertEqual(self.powers(), before)
        self.assertEqual(reserved_at(self.state, PLAYER, B), 0)
        self.assertEqual(self.engine.available(PLAYER, B), 8)
        self.assertFalse(self.engine.active)

    def test_blocked_future_cell_stops_at_last_reached_cell(self):
        order = self.engine.issue(PLAYER, A, C, 5).order
        self.engine.step()
        self.state.board.set_owner(*C, AI)
        before = self.total()
        self.engine.step()
        self.assertEqual(order["status"], "stopped")
        self.assertEqual(current_cell(order), B)
        self.assertEqual(self.powers()[:3], (3, 9, 2))
        self.assertEqual(self.total(), before)
        self.assertEqual(reserved_at(self.state, PLAYER, B), 0)
        self.assertEqual(self.state.events[-1].kind, "order_stopped")

    def test_combat_casualties_release_impossible_fixed_amount(self):
        order = self.engine.issue(PLAYER, A, C, 5).order
        self.engine.step()
        self.state.board.set_owner(*D, AI)
        self.state.current_index = 1
        result = self.rules.apply(self.state, Action("attack", AI, D, B))
        self.assertTrue(result)
        self.assertEqual(self.state.board.power[B[0]][B[1]], 3)
        self.assertEqual(order["status"], "stopped")
        self.assertEqual(reserved_at(self.state, PLAYER, B), 0)

    def test_eliminated_faction_orders_stop_without_moving(self):
        order = self.engine.issue(PLAYER, A, C, 5).order
        for r, c in tuple(self.state.board.territories[PLAYER]):
            self.state.board.set_owner(r, c, AI)
        before = self.total()
        self.engine.reconcile()
        self.assertEqual(order["status"], "stopped")
        self.assertEqual(self.total(), before)

    def test_no_route_or_wrong_actor_cannot_reserve(self):
        self.state.board.set_owner(*B, NEUTRAL)
        self.state.board.set_power(*B, 0)
        self.state.board.set_owner(*D, NEUTRAL)
        self.state.board.set_power(*D, 0)
        self.assertIsNone(find_route(self.state, PLAYER, A, C))
        self.assertFalse(self.engine.issue(PLAYER, A, C, 1))
        self.assertFalse(self.engine.issue(AI, (7, 7), C, 1))
        self.assertEqual(self.state.orders, [])

    def test_one_partial_all_direct_transfer_conserves_troops(self):
        for amount, expected in ((1, (7, 5)), (3, (5, 7)), (None, (1, 11))):
            with self.subTest(amount=amount):
                self.state.board.set_power(*A, 8)
                self.state.board.set_power(*B, 4)
                before = self.total()
                self.assertTrue(self.rules.apply(self.state, Action("move", PLAYER, A, B, amount)))
                self.assertEqual(self.powers()[:2], expected)
                self.assertEqual(self.total(), before)

    def test_end_turn_waits_for_pending_orders(self):
        self.engine.issue(PLAYER, A, C, 5)
        self.assertEqual(self.rules.end_turn(self.state).code, "orders_pending")
        self.engine.drain()
        self.assertTrue(self.rules.end_turn(self.state))

    def test_saved_group_has_partial_failures_after_ownership_changes(self):
        self.assertTrue(self.engine.save_group(PLAYER, "Main", [A, D]))
        self.state.board.set_owner(*D, AI)
        result = self.engine.issue_group(PLAYER, "Main", C, 5)
        self.assertEqual((len(result.successful), len(result.failed)), (1, 1))
        self.engine.drain()
        self.assertEqual(self.powers()[:3], (3, 4, 7))
        self.assertTrue(self.engine.delete_group(PLAYER, "Main"))

    def test_rally_only_sends_new_recruits_and_keeps_old_garrison(self):
        self.assertTrue(self.engine.set_rally(PLAYER, A, C))
        before, gold = self.total(), self.state.factions[PLAYER].gold
        self.assertTrue(self.rules.apply(self.state, Action("recruit", PLAYER, target=A)))
        self.assertTrue(self.rules.apply(self.state, Action("recruit", PLAYER, target=A)))
        self.assertEqual([order["amount"] for order in self.engine.active], [1, 1])
        self.assertEqual(self.state.factions[PLAYER].gold, gold - 4)
        self.engine.drain()
        self.assertEqual(self.powers()[:3], (8, 4, 4))
        self.assertEqual(self.total(), before + 2)

    def test_blocked_rally_retains_recruit_and_emits_notification(self):
        self.engine.set_rally(PLAYER, A, C)
        self.state.board.set_owner(*C, AI)
        result = self.rules.apply(self.state, Action("recruit", PLAYER, target=A))
        self.assertTrue(result)
        self.assertEqual(self.state.board.power[A[0]][A[1]], 9)
        self.assertFalse(self.engine.active)
        self.assertIn("order_stopped", [event.kind for event in result.events])

    def test_rally_change_cancel_and_midroute_save_load(self):
        self.engine.set_rally(PLAYER, A, C)
        self.rules.apply(self.state, Action("recruit", PLAYER, target=A))
        self.engine.step()
        loaded = loads_game(dumps_game(self.state)).state
        engine = OrdersEngine(loaded)
        self.assertEqual(reserved_at(loaded, PLAYER, B), 1)
        self.assertEqual(loaded.rallies, self.state.rallies)
        engine.drain()
        self.assertEqual(loaded.board.power[A[0]][A[1]], 8)
        self.assertEqual(loaded.board.power[B[0]][B[1]], 4)
        self.assertEqual(loaded.board.power[C[0]][C[1]], 3)
        self.assertTrue(engine.set_rally(PLAYER, A, B))
        self.assertTrue(engine.cancel_rally(PLAYER, A))
        before = len(loaded.orders)
        self.rules.apply(loaded, Action("recruit", PLAYER, target=A))
        self.assertEqual(len(loaded.orders), before)

    def test_crossing_routes_resume_after_save_without_duplicate_send(self):
        self.engine.batch_group(PLAYER, [A, D], C, 5)
        self.engine.step()
        loaded = loads_game(dumps_game(self.state)).state
        before = sum(sum(row) for row in loaded.board.power)
        engine = OrdersEngine(loaded)
        self.assertEqual(reserved_at(loaded, PLAYER, B), 10)
        engine.drain()
        self.assertEqual(tuple(loaded.board.power[r][c] for r, c in (A, B, C, D)), (3, 4, 12, 2))
        self.assertEqual(sum(sum(row) for row in loaded.board.power), before)

    def test_routes_have_no_gameplay_order_or_turn_limit(self):
        before = self.total()
        turn, gold = self.state.turn_number, self.state.factions[PLAYER].gold
        for _ in range(50):
            self.assertTrue(self.engine.issue(PLAYER, A, B, 1))
            self.engine.drain()
            self.assertTrue(self.engine.issue(PLAYER, B, A, 1))
            self.engine.drain()
        self.assertEqual(self.total(), before)
        self.assertEqual((self.state.turn_number, self.state.factions[PLAYER].gold), (turn, gold))

    def test_invalid_loaded_reservations_cursors_paths_and_groups_are_rejected(self):
        order = self.engine.issue(PLAYER, A, C, 5).order
        original = copy.deepcopy(order)
        for change in ({"amount": True}, {"id": True}, {"actor": "unknown"},
                       {"index": 2}, {"index": -1}, {"path": [A, C]},
                       {"status": "teleport"}, {"source": B}):
            with self.subTest(change=change):
                order.clear()
                order.update(copy.deepcopy(original))
                order.update(change)
                with self.assertRaises((SaveError, ValueError)):
                    dumps_game(self.state)
        order.clear()
        order.update(original)
        self.state.orders.append(copy.deepcopy(order))
        with self.assertRaises(SaveError):
            dumps_game(self.state)
        self.state.orders.pop()
        self.state.rallies = {PLAYER: {A: A}}
        with self.assertRaises(SaveError):
            dumps_game(self.state)
        self.state.rallies.clear()
        self.state.groups = {PLAYER: {"bad": [(99, 99)]}}
        with self.assertRaises(SaveError):
            dumps_game(self.state)

    def test_lost_sources_history_groups_and_rallies_roundtrip_without_becoming_unsavable(self):
        self.engine.save_group(PLAYER, "Main", [A, D])
        self.engine.set_rally(PLAYER, A, C)
        done = self.engine.issue(PLAYER, A, C, 5).order
        self.engine.drain()
        self.assertEqual(done["status"], "done")
        self.state.board.set_owner(*A, AI)
        loaded = loads_game(dumps_game(self.state)).state
        engine = OrdersEngine(loaded)
        self.assertTrue(engine.cancel_rally(PLAYER, A))
        group = engine.issue_group(PLAYER, "Main", B, 3)
        self.assertEqual((len(group.successful), len(group.failed)), (1, 1))
        self.assertEqual(loaded.orders[0]["status"], "done")
        engine.drain()
        self.assertEqual(loaded.board.power[D[0]][D[1]], 4)

    def test_stale_current_army_after_combat_loads_then_stops_without_creation(self):
        self.engine.issue(PLAYER, A, C, 5)
        self.engine.step()
        self.state.board.set_power(*B, 3)
        loaded = loads_game(dumps_game(self.state)).state
        before = sum(sum(row) for row in loaded.board.power)
        engine = OrdersEngine(loaded)
        engine.step()
        self.assertEqual(loaded.orders[0]["status"], "stopped")
        self.assertEqual(loaded.board.power[B[0]][B[1]], 3)
        self.assertEqual(sum(sum(row) for row in loaded.board.power), before)
        self.assertEqual(reserved_at(loaded, PLAYER, B), 0)

    def test_blocked_future_path_and_lost_current_cell_roundtrip_then_stop(self):
        for lost_cell in (B, C):
            with self.subTest(lost_cell=lost_cell):
                self.setUp()
                self.engine.issue(PLAYER, A, C, 5)
                self.engine.step()
                self.state.board.set_owner(*lost_cell, AI)
                loaded = loads_game(dumps_game(self.state)).state
                before = sum(sum(row) for row in loaded.board.power)
                OrdersEngine(loaded).step()
                self.assertEqual(loaded.orders[0]["status"], "stopped")
                self.assertEqual(sum(sum(row) for row in loaded.board.power), before)

    def test_chunked_and_unchunked_rounds_have_identical_crossing_results(self):
        self.engine.batch_group(PLAYER, [A, D], C, 5)
        reference = loads_game(dumps_game(self.state)).state
        whole = OrdersEngine(reference)
        whole.drain()
        before = self.total()
        while self.engine.active:
            ids = [order["id"] for order in self.engine.active]
            for identifier in ids:
                self.engine.step(order_ids=[identifier])
        self.assertEqual(self.state.board.power, reference.board.power)
        self.assertEqual(self.total(), before)
        self.assertEqual([order["status"] for order in self.state.orders], ["done", "done"])

    def test_midchunk_save_load_restores_reserves_before_remaining_sources_step(self):
        self.engine.batch_group(PLAYER, [A, D], C, 5)
        first, second = [order["id"] for order in self.engine.active]
        self.engine.step(order_ids=[first])
        self.assertEqual(self.powers(), (3, 9, 2, 7))
        loaded = loads_game(dumps_game(self.state)).state
        engine = OrdersEngine(loaded)
        self.assertEqual(reserved_at(loaded, PLAYER, B), 5)
        self.assertEqual(reserved_at(loaded, PLAYER, D), 5)
        before = sum(sum(row) for row in loaded.board.power)
        engine.step(order_ids=[second])
        self.assertEqual(loaded.board.power[B[0]][B[1]], 14)
        engine.drain()
        self.assertEqual(tuple(loaded.board.power[r][c] for r, c in (A, B, C, D)), (3, 4, 12, 2))
        self.assertEqual(sum(sum(row) for row in loaded.board.power), before)

    def test_batch_reconciles_once_and_ignores_old_or_blocked_ids(self):
        self.engine.batch_group(PLAYER, [A, D], C, 5)
        first, second = [order["id"] for order in self.engine.active]
        with patch.object(self.engine, "reconcile", wraps=self.engine.reconcile) as reconciler:
            self.engine.step(order_ids=[first, second])
            self.assertEqual(reconciler.call_count, 1)
        self.engine.cancel(first)
        self.state.board.set_owner(*C, AI)
        self.engine.step(order_ids=[first, second, 99999])
        self.assertEqual([order["status"] for order in self.state.orders], ["cancelled", "stopped"])
        before = self.powers()
        self.assertEqual(self.engine.step(order_ids=[first, second, 99999]), [])
        self.assertEqual(self.powers(), before)

    def test_prepared_path_uses_shared_validation_without_repeating_bfs(self):
        with patch("strategy.orders.find_route", side_effect=AssertionError("repeated BFS")):
            self.assertTrue(self.engine.issue(PLAYER, A, C, 5, path=[A, B, C]))
        self.engine.drain()
        self.assertEqual(self.powers()[:3], (3, 4, 7))

    def test_prepared_path_rejects_teleport_wrong_source_and_stale_ownership(self):
        for path in ([A, C], [B, C], [A, B, A, B, C], [A, (99, 99), C]):
            with self.subTest(path=path):
                self.assertFalse(self.engine.issue(PLAYER, A, C, 5, path=path))
        self.state.board.set_owner(*B, AI)
        self.assertFalse(self.engine.issue(PLAYER, A, C, 5, path=[A, B, C]))
        self.assertEqual(self.state.orders, [])


if __name__ == "__main__":
    unittest.main()
