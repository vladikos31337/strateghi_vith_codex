"""Содержательные проверки общих правил без импорта/создания интерфейса."""

import unittest

from strategy.model import BoardModel, Faction, GameState
from strategy.rules import Action, Rules, calculate_combat
from strategy.settings import GameSettings, MINE, MOUNTAIN, NEUTRAL


def make_state(ids=("human", "bot"), *, current_index=0, settings=None):
    settings = settings or GameSettings(map_size=8, fog_enabled=False)
    board = BoardModel(settings.map_size, faction_ids=ids, settings=settings)
    factions = {who: Faction(who, str(who), controller="human" if i == 0 else "bot",
                             gold=settings.initial_gold)
                for i, who in enumerate(ids)}
    for index, who in enumerate(ids):
        board.set_owner(index, 0, who)
        board.set_power(index, 0, settings.initial_power)
    return GameState(board, settings=settings, factions=factions, turn_order=list(ids),
                     current_index=current_index, turn_number=current_index + 1)


def snapshot(state):
    return (
        tuple(map(tuple, state.board.owner)), tuple(map(tuple, state.board.power)),
        tuple(map(tuple, state.board.terrain)), frozenset(state.board.towers),
        tuple((who, state.factions[who].gold) for who in state.turn_order),
        state.current_actor, state.round_number, state.turn_number, state.revision,
        tuple(id(event) for event in state.events),
    )


def place_only(state, who, cell, power):
    for r, c in tuple(state.board.territories[who]):
        state.board.set_owner(r, c, NEUTRAL)
        state.board.set_power(r, c, 0)
    state.board.set_owner(*cell, who)
    state.board.set_power(*cell, power)


class SharedRulesTests(unittest.TestCase):
    def setUp(self):
        self.state = make_state()
        self.rules = Rules()
        self.actor, self.enemy = self.state.turn_order

    def test_capture_cost_garrison_income_and_single_event(self):
        self.state.board.terrain[0][1] = MINE
        self.state.board.rebuild_statistics()
        self.state.board.world_revision += 1
        result = self.rules.apply(self.state, Action("capture", self.actor, target=(0, 1)))
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(self.state.factions[self.actor].gold, 3)
        self.assertEqual(self.state.board.owner[0][1], self.actor)
        self.assertEqual(self.state.board.power[0][1], 1)
        self.assertEqual(self.state.board.power[0][0], 3)
        self.assertEqual(self.state.board.calc_income(self.actor), 4)
        self.assertEqual(result.cost, 3)
        self.assertEqual([event.kind for event in result.events if event.kind != "enemy_spotted"], ["capture"])
        self.assertEqual(len(result.events), len({id(event) for event in result.events}))
        self.assertEqual(self.state.events, result.events)
        repeated = self.rules.apply(self.state, Action("capture", self.actor, target=(0, 1)))
        self.assertFalse(repeated.ok)
        self.assertEqual(self.state.factions[self.actor].gold, 3)
        self.assertEqual(len(self.state.events), len(result.events))

    def test_invalid_capture_never_mutates_any_state(self):
        self.state.board.terrain[1][1] = MOUNTAIN
        actions = [
            Action("capture", self.actor, target=(7, 7)),
            Action("capture", self.actor, target=(0, 0)),
            Action("capture", self.actor, target=(1, 1)),
            Action("capture", self.actor, target=(-1, 0)),
            Action("capture", self.actor, target=(0, 8)),
            Action("capture", self.actor, target=(0, 1), amount=True),
        ]
        for action in actions:
            with self.subTest(action=action):
                before = snapshot(self.state)
                result = self.rules.apply(self.state, action)
                self.assertFalse(result.ok)
                self.assertEqual(result.events, [])
                self.assertEqual(snapshot(self.state), before)
        self.state.factions[self.actor].gold = 2
        before = snapshot(self.state)
        result = self.rules.apply(self.state, Action("capture", self.actor, target=(0, 1)))
        self.assertEqual(result.code, "insufficient_gold")
        self.assertEqual(snapshot(self.state), before)

    def test_recruit_once_costs_two_and_adds_one_without_implicit_selection(self):
        action = Action("recruit", self.actor, target=(0, 0))
        before = snapshot(self.state)
        for _ in range(10):
            self.assertTrue(self.rules.validate(self.state, action).ok)
            self.assertTrue(self.rules.forecast(self.state, action).ok)
        self.assertEqual(snapshot(self.state), before)
        result = self.rules.apply(self.state, action)
        self.assertEqual(self.state.factions[self.actor].gold, 4)
        self.assertEqual(self.state.board.power[0][0], 4)
        self.assertEqual(len(result.events), 1)
        self.assertEqual(len(self.state.events), 1)
        self.assertIs(self.state.events[0], result.events[0])

    def test_ordinary_recruit_has_no_order_limit(self):
        for _ in range(3):
            self.assertTrue(self.rules.apply(
                self.state, Action("recruit", self.actor, target=(0, 0))).ok)
        self.assertEqual(self.state.board.power[0][0], 6)
        self.assertEqual(self.state.factions[self.actor].gold, 0)
        before = snapshot(self.state)
        self.assertFalse(self.rules.apply(
            self.state, Action("recruit", self.actor, target=(0, 0))).ok)
        self.assertEqual(snapshot(self.state), before)

    def test_recruit_rejects_enemy_and_unsupported_counts(self):
        for action in (
            Action("recruit", self.actor, target=(1, 0)),
            Action("recruit", self.actor, target=(0, 1)),
            Action("recruit", self.actor, target=(0, 0), amount=2),
            Action("recruit", self.actor, target=(0, 0), amount=True),
        ):
            before = snapshot(self.state)
            self.assertFalse(self.rules.apply(self.state, action).ok)
            self.assertEqual(snapshot(self.state), before)

    def test_default_transfer_leaves_one_and_conserves_troops(self):
        board = self.state.board
        board.set_owner(0, 1, self.actor)
        board.set_power(0, 1, 4)
        result = self.rules.apply(self.state, Action("move", self.actor, (0, 0), (0, 1)))
        self.assertTrue(result.ok, result.reason)
        self.assertEqual((board.power[0][0], board.power[0][1]), (1, 6))
        self.assertEqual(self.state.factions[self.actor].gold, 6)
        self.assertEqual(result.amount, 2)

    def test_partial_transfer_uses_fixed_amount_and_conserves_troops(self):
        board = self.state.board
        board.set_power(0, 0, 8)
        for cell, power in (((0, 1), 4), ((0, 2), 2)):
            board.set_owner(*cell, self.actor)
            board.set_power(*cell, power)
        for source, target in (((0, 0), (0, 1)), ((0, 1), (0, 2))):
            result = self.rules.apply(self.state, Action("move", self.actor, source, target, amount=5))
            self.assertTrue(result.ok, result.reason)
        self.assertEqual(board.power[0][:3], [3, 4, 7])
        self.assertEqual(sum(board.power[0][:3]), 14)

    def test_transfer_validates_owner_adjacency_and_minimum(self):
        board = self.state.board
        board.set_owner(0, 1, self.actor)
        board.set_power(0, 1, 1)
        for action in (
            Action("move", self.actor, (0, 0), (1, 0)),
            Action("move", self.actor, (0, 0), (0, 2)),
            Action("move", self.actor, (0, 1), (0, 0)),
            *(Action("move", self.actor, (0, 0), (0, 1), amount=count)
              for count in (0, -1, 3, True, 1.5, "1")),
        ):
            before = snapshot(self.state)
            self.assertFalse(self.rules.apply(self.state, action).ok)
            self.assertEqual(snapshot(self.state), before)

    def test_combat_win_tie_loss_forecast_matches_application(self):
        for source_power, defender_power, amount, expected in (
            (8, 3, None, (1, 4, True, 3, 3)),
            (4, 3, None, (1, 1, False, 3, 2)),
            (3, 5, None, (1, 3, False, 2, 2)),
            (8, 3, 4, (4, 1, True, 3, 3)),
            (8, 10, 2, (6, 8, False, 2, 2)),
            (3, 0, None, (1, 2, True, 0, 0)),
        ):
            with self.subTest(source_power=source_power, defender_power=defender_power, amount=amount):
                state = make_state()
                state.board.set_power(0, 0, source_power)
                state.board.set_owner(0, 1, self.enemy)
                state.board.set_power(0, 1, defender_power)
                action = Action("attack", self.actor, (0, 0), (0, 1), amount=amount)
                before = snapshot(state)
                prediction = self.rules.forecast(state, action)
                self.assertTrue(prediction.ok, prediction.reason)
                self.assertEqual(snapshot(state), before)
                applied = self.rules.apply(state, action)
                self.assertEqual(applied.combat, prediction.combat)
                combat = applied.combat
                self.assertEqual(
                    (state.board.power[0][0], state.board.power[0][1], combat.captured,
                     combat.attacker_losses, combat.defender_losses), expected)
                self.assertEqual(state.board.owner[0][1],
                                 self.actor if combat.captured else self.enemy)
                before_total = source_power + defender_power
                after_total = state.board.power[0][0] + state.board.power[0][1]
                self.assertEqual(before_total - after_total,
                                 combat.attacker_losses + combat.defender_losses)
                self.assertEqual(state.factions[self.actor].gold, 6)
                self.assertEqual([event.kind for event in applied.events if event.kind != "enemy_spotted"], ["attack"])

    def test_attacker_auto_selection_uses_strongest_adjacent(self):
        board = self.state.board
        for cell, power in (((2, 1), 5), ((1, 2), 8)):
            board.set_owner(*cell, self.actor)
            board.set_power(*cell, power)
        board.set_owner(2, 2, self.enemy)
        board.set_power(2, 2, 3)
        result = self.rules.apply(self.state, Action("attack", self.actor, target=(2, 2)))
        self.assertTrue(result.ok)
        self.assertEqual(result.source, (1, 2))
        self.assertEqual(board.power[2][1], 5)
        self.assertEqual((board.power[1][2], board.power[2][2]), (1, 4))

    def test_explicit_attacker_is_respected_even_when_weaker(self):
        board = self.state.board
        for cell, power in (((2, 1), 3), ((1, 2), 8)):
            board.set_owner(*cell, self.actor)
            board.set_power(*cell, power)
        board.set_owner(2, 2, self.enemy)
        board.set_power(2, 2, 3)
        result = self.rules.apply(self.state, Action("attack", self.actor, (2, 1), (2, 2)))
        self.assertTrue(result.ok)
        self.assertFalse(result.combat.captured)
        self.assertEqual(board.power[1][2], 8)
        self.assertEqual(board.power[2][2], 1)

    def test_attack_rejects_neutral_self_distant_and_excess_amount(self):
        for action in (
            Action("attack", self.actor, (0, 0), (0, 1)),
            Action("attack", self.actor, (0, 0), (0, 0)),
            Action("attack", self.actor, (0, 0), (7, 7)),
            Action("attack", self.actor, (0, 0), (1, 0), amount=3),
            Action("attack", self.actor, target=(7, 7)),
        ):
            before = snapshot(self.state)
            self.assertFalse(self.rules.apply(self.state, action).ok)
            self.assertEqual(snapshot(self.state), before)

    def test_tower_cost_is_charged_once_and_capture_keeps_building(self):
        settings = GameSettings(map_size=8, tower_cost=4)
        state = make_state(settings=settings)
        action = Action("build_tower", self.actor, target=(0, 0))
        result = self.rules.apply(state, action)
        self.assertTrue(result.ok)
        self.assertEqual(state.board.towers, {(0, 0)})
        self.assertEqual(state.factions[self.actor].gold, 2)
        self.assertEqual(state.board.calc_income(self.actor), 1)
        self.assertEqual([event.kind for event in result.events], ["build"])
        before = snapshot(state)
        repeated = self.rules.apply(state, action)
        self.assertEqual(repeated.code, "already_built")
        self.assertEqual(snapshot(state), before)
        self.rules.end_turn(state)
        state.board.set_power(1, 0, 10)
        captured = self.rules.apply(state, Action("attack", self.enemy, (1, 0), (0, 0)))
        self.assertTrue(captured.ok)
        self.assertEqual(state.board.owner[0][0], self.enemy)
        self.assertIn((0, 0), state.board.towers)

    def test_tower_rejects_enemy_and_missing_money_without_mutation(self):
        for target in ((1, 0), (0, 1)):
            before = snapshot(self.state)
            self.assertFalse(self.rules.apply(
                self.state, Action("build_tower", self.actor, target=target)).ok)
            self.assertEqual(snapshot(self.state), before)
        self.state.factions[self.actor].gold = self.state.settings.tower_cost - 1
        before = snapshot(self.state)
        result = self.rules.apply(self.state, Action("build_tower", self.actor, target=(0, 0)))
        self.assertEqual(result.code, "insufficient_gold")
        self.assertEqual(snapshot(self.state), before)

    def test_event_snapshot_does_not_change_with_later_world_changes(self):
        result = self.rules.apply(self.state, Action("recruit", self.actor, target=(0, 0)))
        event = result.events[0]
        view = event.for_faction(self.enemy)
        self.assertEqual(view.payload["power_after"], 4)
        self.state.board.set_power(0, 0, 99)
        self.assertEqual(event.for_faction(self.enemy).payload["power_after"], 4)
        with self.assertRaises(TypeError):
            view.payload["power_after"] = 99

    def test_wrong_actor_unknown_actions_and_bad_coordinates_are_atomic(self):
        for action in (
            Action("recruit", self.enemy, target=(1, 0)),
            Action("recruit", "missing", target=(0, 0)),
            Action("recruit", True, target=(0, 0)),
            Action("fake", self.actor, target=(0, 0)),
            Action("recruit", self.actor, target=(0, True)),
            Action("recruit", self.actor, target=("0", 0)),
            Action("recruit", self.actor, target=None),
            Action("recruit", self.actor, target=(0, 0), options="bad"),
        ):
            with self.subTest(action=action):
                before = snapshot(self.state)
                self.assertFalse(self.rules.apply(self.state, action).ok)
                self.assertEqual(snapshot(self.state), before)

    def test_numeric_zero_is_a_valid_actor_and_list_coordinates_are_normalized(self):
        state = make_state((0, "red"))
        result = self.rules.apply(state, Action("capture", 0, target=[0, 1]))
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(state.board.owner[0][1], 0)
        self.assertEqual(state.board.power[0][1], 1)

    def test_bad_action_shapes_are_rejected_instead_of_raising(self):
        for action in (
            None, {"kind": "capture", "actor": self.actor, "target": (0, 1)},
            Action(None, self.actor, target=(0, 1)),
            Action("capture", [], target=(0, 1)),
            Action("capture", self.actor, target=(0, 1, 2)),
            Action("move", self.actor, source=([], 0), target=(0, 1)),
        ):
            before = snapshot(self.state)
            self.assertFalse(self.rules.apply(self.state, action).ok)
            self.assertEqual(snapshot(self.state), before)

    def test_custom_prices_and_mismatched_rules_use_state_configuration(self):
        settings = GameSettings(map_size=8, capture_cost=5, recruit_cost=4, tower_cost=9)
        state = make_state(settings=settings)
        before = snapshot(state)
        mismatched = Rules(GameSettings(map_size=8))
        self.assertEqual(mismatched.apply(
            state, Action("capture", self.actor, target=(0, 1))).code, "settings_mismatch")
        self.assertEqual(snapshot(state), before)
        result = self.rules.apply(state, Action("capture", self.actor, target=(0, 1)))
        self.assertTrue(result.ok)
        self.assertEqual(result.cost, 5)
        self.assertEqual(state.factions[self.actor].gold, 1)
        self.assertFalse(self.rules.apply(
            state, Action("recruit", self.actor, target=(0, 0))).ok)

    def test_baseline_ai_uses_same_rules_without_duplicate_capture_orders(self):
        from strategy.ai import (
            accept_plan, advance_pending, clear_pending, execute_command, pending_commands, plan_ai_actions,
        )
        from strategy.orders import OrdersEngine
        state = make_state((0, "bot"), current_index=1)
        state.factions["bot"].gold = 100
        before = snapshot(state)
        plan = plan_ai_actions(state)
        self.assertEqual(snapshot(state), before)
        self.assertTrue(plan.commands)
        self.assertTrue(all(command.actor == "bot" for command in plan.commands))
        captured_cells = [command.target for command in plan.commands if command.kind == "capture"]
        self.assertEqual(len(captured_cells), len(set(captured_cells)))
        self.assertTrue(accept_plan(state, plan))
        engine = OrdersEngine(state, self.rules)
        spent = 0
        while pending_commands(state):
            if state.winner is not None:
                clear_pending(state)
                break
            command = pending_commands(state)[0]
            result = execute_command(state, command, self.rules)
            self.assertTrue(result.ok, (command, result.reason))
            spent += getattr(result, "cost", 0)
            advance_pending(state)
            step_results = engine.drain()
            self.assertTrue(all(step.ok for step in step_results),
                            [(step.ok, step.reason) for step in step_results])
        self.assertFalse(engine.active)
        self.assertEqual(state.factions["bot"].gold, 100 - spent)
        self.assertGreater(state.board.count_cells("bot"), 1)


class TurnRulesTests(unittest.TestCase):
    def test_two_to_eight_factions_receive_income_at_turn_start_only(self):
        ids = ("alpha", 0, "north", 17, "south", -3, "west", 101)
        for count in range(2, 9):
            with self.subTest(count=count):
                state = make_state(ids[:count])
                rules = Rules()
                self.assertTrue(all(f.gold == 6 for f in state.factions.values()))
                for step in range(1, count + 1):
                    outgoing = state.current_actor
                    result = rules.end_turn(state)
                    self.assertTrue(result.ok)
                    incoming = ids[step % count]
                    self.assertEqual(state.current_actor, incoming)
                    self.assertEqual(state.factions[incoming].gold, 7)
                    self.assertEqual(state.turn_number, step + 1)
                    self.assertEqual(state.round_number, 2 if step == count else 1)
                    self.assertEqual(len(result.events), 1)
                    self.assertEqual(result.events[0].kind, "turn")
                    self.assertEqual(result.events[0].payload["previous"], outgoing)
                self.assertEqual(len(state.events), count)
                self.assertTrue(all(f.gold == 7 for f in state.factions.values()))

    def test_elimination_mid_round_skips_dead_without_resetting_round(self):
        state = make_state(("A", 7, "C", "D"))
        rules = Rules()
        place_only(state, 7, (0, 1), 1)
        state.board.set_power(0, 0, 10)
        result = rules.apply(state, Action("attack", "A", (0, 0), (0, 1)))
        self.assertTrue(result.ok)
        self.assertEqual(state.alive_ids, ("A", "C", "D"))
        self.assertEqual([event.kind for event in result.events if event.kind != "enemy_spotted"],
                         ["attack", "eliminated"])
        self.assertEqual(state.current_actor, "A")
        expected = (("C", 1, 2), ("D", 1, 3), ("A", 2, 4))
        for incoming, round_number, turn_number in expected:
            self.assertTrue(rules.end_turn(state).ok)
            self.assertEqual((state.current_actor, state.round_number, state.turn_number),
                             (incoming, round_number, turn_number))
        self.assertEqual(state.factions[7].gold, 6)
        self.assertEqual(state.factions["A"].gold, 8)

    def test_dead_last_slot_still_wraps_round_on_skip(self):
        state = make_state(("A", "B", "C", "D"), current_index=2)
        place_only(state, "D", (2, 1), 1)
        state.board.set_power(2, 0, 10)
        rules = Rules()
        self.assertTrue(rules.apply(state, Action("attack", "C", (2, 0), (2, 1))).ok)
        self.assertTrue(rules.end_turn(state).ok)
        self.assertEqual((state.current_actor, state.round_number, state.turn_number), ("A", 2, 4))

    def test_dead_first_slot_preserves_wrap_after_last_survivor(self):
        state = make_state(("A", "B", "C"), current_index=1)
        place_only(state, "A", (1, 1), 1)
        state.board.set_power(1, 0, 10)
        rules = Rules()
        self.assertTrue(rules.apply(state, Action("attack", "B", (1, 0), (1, 1))).ok)
        self.assertTrue(rules.end_turn(state).ok)
        self.assertEqual((state.current_actor, state.round_number), ("C", 1))
        self.assertTrue(rules.end_turn(state).ok)
        self.assertEqual((state.current_actor, state.round_number), ("B", 2))

    def test_last_surviving_faction_wins_and_further_actions_do_not_pay_income(self):
        state = make_state(("human", "enemy"))
        place_only(state, "enemy", (0, 1), 1)
        state.board.set_power(0, 0, 10)
        rules = Rules()
        result = rules.apply(state, Action("attack", "human", (0, 0), (0, 1)))
        self.assertTrue(result.ok)
        self.assertEqual(result.winner, "human")
        self.assertEqual(state.winner, "human")
        self.assertEqual(state.phase, "finished")
        self.assertEqual([event.kind for event in result.events if event.kind != "enemy_spotted"],
                         ["attack", "eliminated", "victory"])
        before = snapshot(state)
        for action in (Action("end_turn", "human"), Action("recruit", "human", target=(0, 0))):
            self.assertEqual(rules.apply(state, action).code, "game_over")
            self.assertEqual(snapshot(state), before)

    def test_elimination_and_victory_preserve_zero_faction_id(self):
        state = make_state(("human", 0, "C"))
        place_only(state, 0, (0, 1), 1)
        state.board.set_power(0, 0, 10)
        rules = Rules()
        eliminated = rules.apply(state, Action("attack", "human", (0, 0), (0, 1)))
        self.assertEqual(next(event for event in eliminated.events if event.kind == "eliminated").actor, 0)
        self.assertEqual(state.alive_ids, ("human", "C"))
        self.assertTrue(rules.end_turn(state).ok)
        self.assertEqual(state.current_actor, "C")
        winner_state = make_state((0, "enemy"))
        place_only(winner_state, "enemy", (0, 1), 1)
        winner_state.board.set_power(0, 0, 10)
        result = rules.apply(winner_state, Action("attack", 0, (0, 0), (0, 1)))
        self.assertEqual(result.winner, 0)
        self.assertEqual(winner_state.winner, 0)
        self.assertEqual(result.events[-1].actor, 0)


class CombatFunctionTests(unittest.TestCase):
    def test_impossible_amounts_and_invalid_types_are_rejected(self):
        for source, defender, amount in ((1, 3, None), (3, 3, 3), (3, 3, 0),
                                          (3, -1, None), (3, 1, True), (3.0, 1, None)):
            with self.subTest(source=source, defender=defender, amount=amount):
                with self.assertRaises(ValueError):
                    calculate_combat(source, defender, amount)


if __name__ == "__main__":
    unittest.main()
