"""Behavioral regressions for aggregate exact-packet reconciliation.

Real model/rules/orders and strict save reader; no fake armies or index stubs.
All tests use real model/rules/orders, physical packets and strict save reader.
"""
import unittest

from strategy.model import Faction, GameState
from strategy.orders import OrdersEngine
from strategy.persistence import dumps_game, loads_game
from strategy.settings import GameSettings


class AggregateOrderBehavior(unittest.TestCase):
    def fixture(self):
        state = GameState.new_game(GameSettings(map_size=8, seed=17, fog_enabled=False,
            mountain_density=0, mine_density=0, ruin_density=0),
            factions=[Faction(0, "Own"), Faction("enemy", "Enemy", "bot")])
        for cell, count in (((3, 1), 8), ((3, 2), 4), ((3, 3), 2)):
            state.board.set_owner(*cell, 0)
            state.board.set_power(*cell, count)
        return state, OrdersEngine(state)

    def test_per_packet_amounts_not_replaced_by_aggregate_sum(self):
        state, engine = self.fixture()
        first = engine.queue_route(0, (3, 1), (3, 3), 2).order
        second = engine.queue_route(0, (3, 1), (3, 3), 1).order
        self.assertEqual(engine.reconcile(), [])
        first["amount"], second["amount"] = 1, 2  # Total stays3, individual packets are wrong.
        cursor = len(state.events)
        stopped = engine.reconcile()
        self.assertEqual([item.order["id"] for item in stopped], [first["id"], second["id"]])
        self.assertEqual([event.kind for event in state.events[cursor:]], ["order_stopped", "order_stopped"])
        self.assertEqual(state.board.power[3][1], 8)

    def test_warmed_index_raw_missing_range_stops_without_substitution(self):
        state, engine = self.fixture()
        first = engine.queue_route(0, (3, 1), (3, 3), 1).order
        second = engine.queue_route(0, (3, 1), (3, 3), 1).order
        self.assertEqual(engine.reconcile(), [])
        first["troops"][0]["offset"] = 10000
        stopped = engine.reconcile()
        self.assertEqual([item.order["id"] for item in stopped], [first["id"]])
        self.assertEqual(first["status"], "stopped")
        self.assertEqual(second["status"], "active")
        self.assertIn("конкретные", first["reason"])
        self.assertEqual(state.board.power[3][1], 8)

    def crossing_loaded(self):
        state, engine = self.fixture()
        first = engine.queue_route(0, (3, 1), (3, 3), 2).order
        second = engine.queue_route(0, (3, 3), (3, 1), 1).order
        first["id"], second["id"] = 90, 3
        state = loads_game(dumps_game(state)).state  # Real valid load, not an index stub.
        self.assertEqual([order["id"] for order in state.orders], [90, 3])
        return state, OrdersEngine(state)

    def test_loaded_nonmonotonic_ids_keep_original_event_order(self):
        state, engine = self.crossing_loaded()
        cursor = len(state.events)
        engine.step(order_ids=(3, 90))
        moves = [event for event in state.events[cursor:] if event.kind == "move"]
        self.assertEqual([tuple(event.payload["source"]) for event in moves], [(3, 1), (3, 3)])
        self.assertEqual([event.payload["amount"] for event in moves], [2, 1])
        engine.step(order_ids=(3, 90))
        done = [event.payload["order_id"] for event in state.events[cursor:] if event.kind == "order_done"]
        self.assertEqual(done, [90, 3])
        self.assertEqual([state.board.power[3][c] for c in (1, 2, 3)], [7, 4, 3])

    def test_move_remove_reinsert_does_not_change_crossing_order(self):
        state, engine = self.crossing_loaded()
        engine.step(order_id=90)  # Its active position is now removed/re-added at B.
        cursor = len(state.events)
        engine.step(order_ids=(3, 90))
        moves = [event for event in state.events[cursor:] if event.kind == "move"]
        self.assertEqual([tuple(event.payload["source"]) for event in moves], [(3, 2), (3, 3)])
        self.assertEqual([event.payload["amount"] for event in moves], [2, 1])
        engine.step()
        self.assertEqual([state.board.power[3][c] for c in (1, 2, 3)], [7, 4, 3])


# Existing meaningful suites remain mandatory: exact C checkpoint/Tk, lost
# physical cohorts, overlaps, min1, XP/readiness, battle/upkeep, groups/rally,
# logistics initial snapshots, phase save/load, old readers and frozen views.
