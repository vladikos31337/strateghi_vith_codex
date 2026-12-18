"""Persisted AI queue validation and partial snapshot isolation."""

import copy
from dataclasses import FrozenInstanceError, replace
import unittest

from strategy.ai import (
    AISnapshot, accept_plan, advance_pending, clear_pending, execute_command,
    has_pending_plan, pending_commands, plan_ai_actions,
)
from strategy.model import GameState
from strategy.model import BoardModel, Faction
from strategy.orders import OrdersEngine
from strategy.rules import Rules
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.settings import AI, NEUTRAL, PLAYER, GameSettings


class AIQueueValidationTests(unittest.TestCase):
    def test_neutral_front_garrisons_do_not_trade_the_same_two_troops_every_turn(self):
        settings = GameSettings(map_size=8, seed="no-pingpong", fog_enabled=False,
                                mountain_density=0, mine_density=0, ruin_density=0,
                                initial_gold=0, plain_income=0, mine_income=0)
        board = BoardModel(settings=settings, faction_ids=(0, 1))
        for actor, cell, power in ((0, (3, 3), 3), (0, (3, 4), 1), (1, (7, 7), 3)):
            board.set_owner(*cell, actor)
            board.set_power(*cell, power)
        state = GameState(board, factions=[Faction(0, "One", "bot", 0), Faction(1, "Two", "bot", 0)])
        routes = []
        for _ in range(4):
            plan = plan_ai_actions(state)
            self.assertTrue(accept_plan(state, plan))
            for command in pending_commands(state):
                if command.kind == "route":
                    routes.append((command.source, command.target))
                self.assertTrue(execute_command(state, command))
                advance_pending(state)
                OrdersEngine(state).drain()
            clear_pending(state)
            self.assertTrue(Rules().end_turn(state))
            self.assertTrue(Rules().end_turn(state))
        self.assertEqual(routes, [])
        self.assertEqual((board.power[3][3], board.power[3][4]), (3, 1))

    def state(self):
        state = GameState.new_game(GameSettings(map_size=8, seed="queue",
                                               mountain_density=0, mine_density=0))
        state.current_index = 1
        state.phase = "bot"
        return state

    def test_snapshot_is_deeply_read_only_and_live_changes_do_not_change_it(self):
        state = self.state()
        snapshot = AISnapshot.from_state(state)
        with self.assertRaises(FrozenInstanceError):
            snapshot.gold = 99
        with self.assertRaises(TypeError):
            snapshot.owner[0][0] = AI
        with self.assertRaises(TypeError):
            snapshot.starts[AI] = (1, 1)
        old = snapshot.power[7][7]
        state.board.set_power(7, 7, 1000)
        self.assertEqual(snapshot.power[7][7], old)

    def test_unknown_enemy_locations_do_not_invent_victory_in_partial_view(self):
        state = self.state()
        snapshot = AISnapshot.from_state(state)
        owner, power = [list(row) for row in snapshot.owner], [list(row) for row in snapshot.power]
        for r in range(8):
            for c in range(8):
                if owner[r][c] == PLAYER:
                    owner[r][c], power[r][c] = NEUTRAL, 0
        partial = replace(snapshot, owner=tuple(map(tuple, owner)), power=tuple(map(tuple, power)),
                          complete_information=False)
        self.assertEqual(partial.public_alive_ids, (PLAYER, AI))
        plan = plan_ai_actions(partial)
        self.assertTrue(any(command.kind == "capture" for command in plan.commands))

    def test_pending_cursor_roundtrip_continues_without_duplicate_purchase(self):
        state = self.state()
        plan = plan_ai_actions(state)
        self.assertTrue(accept_plan(state, plan))
        first = pending_commands(state)[0]
        self.assertTrue(execute_command(state, first))
        advance_pending(state)
        gold, cursor = state.current_faction.gold, state.ai_memory[AI]["pending_plan"]["cursor"]
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(loaded.current_faction.gold, gold)
        self.assertEqual(loaded.ai_memory[AI]["pending_plan"]["cursor"], cursor)
        self.assertEqual(pending_commands(loaded), pending_commands(state))
        for command in pending_commands(loaded):
            self.assertTrue(execute_command(loaded, command))
            advance_pending(loaded)
        self.assertFalse(pending_commands(loaded))

    def test_empty_accepted_queue_is_distinct_from_never_planned_and_expires_next_turn(self):
        state = self.state()
        self.assertFalse(has_pending_plan(state))
        plan = replace(plan_ai_actions(state), commands=())
        self.assertTrue(accept_plan(state, plan))
        self.assertTrue(has_pending_plan(state))
        self.assertEqual(pending_commands(state), ())
        state.turn_number += 1
        self.assertFalse(has_pending_plan(state))
        clear_pending(state)
        self.assertNotIn("pending_plan", state.ai_memory[AI])

    def test_malformed_pending_queue_is_rejected_before_it_can_replace_live_game(self):
        state = self.state()
        accept_plan(state, plan_ai_actions(state))
        original = copy.deepcopy(state.ai_memory[AI]["pending_plan"])
        cases = [
            {"commands": "x"}, {"cursor": "bad"}, {"cursor": -1}, {"cursor": 999},
            {"actor": PLAYER}, {"actor": True}, {"turn_number": True},
            {"turn_number": state.turn_number + 1}, {"accepted_revision": -1},
            {"accepted_revision": state.revision + 1}, {"status": "executing_arbitrary_code"},
            {"commands": [dict(kind="end_turn", actor=AI, target=None, source=None, amount=None, options={})]},
            {"commands": [dict(kind="capture", actor=PLAYER, target=(1, 1), source=None, amount=None, options={})]},
            {"commands": [dict(kind="capture", actor=AI, target=(99, 99), source=None, amount=None, options={})]},
            {"commands": [dict(kind="move", actor=AI, target=(1, 1), source=(1, 2), amount=True, options={})]},
            {"commands": [dict(kind="move", actor=AI, target=(1, 1), source=(1, 2), amount=1, options=[])]},
        ]
        for change in cases:
            with self.subTest(change=change):
                state.ai_memory[AI]["pending_plan"] = copy.deepcopy(original)
                state.ai_memory[AI]["pending_plan"].update(change)
                with self.assertRaises(SaveError):
                    dumps_game(state)
        state.ai_memory[AI]["pending_plan"] = original
        self.assertIsNotNone(loads_game(dumps_game(state)).state)

    def test_front_fields_used_by_planning_are_validated_but_future_generic_memory_survives(self):
        state = self.state()
        for front in ({"id": "bad", "anchor": (1, 1), "target": (1, 2), "since_turn": 1, "kind": "attack"},
                      {"id": 1, "anchor": "x", "target": (1, 2), "since_turn": 1, "kind": "attack"},
                      {"id": 1, "anchor": (1, 1), "target": (1, 2), "since_turn": -1, "kind": "attack"}):
            state.ai_memory[AI] = {"fronts": [front]}
            with self.assertRaises(SaveError):
                dumps_game(state)
        state.ai_memory[AI] = {"future_goal": {"arbitrary": [(1, 2)]}}
        self.assertEqual(loads_game(dumps_game(state)).state.ai_memory, state.ai_memory)


if __name__ == "__main__":
    unittest.main()
