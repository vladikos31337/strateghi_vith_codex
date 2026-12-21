"""Независимые позиции для ИИ: решения, границы работы и принятие снимков."""

import random
import unittest
from dataclasses import asdict, replace

from strategy.ai import (
    AIPlan, RouteCommand, accept_plan, advance_pending, clear_pending, execute_command,
    iter_ai_plan, pending_commands, plan_ai_actions,
)
from strategy.events import freeze
from strategy.model import BoardModel, Faction, GameState
from strategy.orders import OrdersEngine
from strategy.persistence import dumps_game, loads_game
from strategy.reports import economic_report
from strategy.rules import Action, Rules
from strategy.settings import GameSettings, MINE


ACTOR = "bot"


def fixture(size=12, *, gold=12, difficulty="tactician", personality="balanced",
            owned=None, enemies=None, mines=(), seed=17, work_budget=50000,
            display_speed="normal", plain_income=1, mine_income=3):
    settings = GameSettings(map_size=size, seed="fixed-ai-world", initial_gold=gold,
                            ai_work_budget=work_budget, display_speed=display_speed,
                            sound_enabled=display_speed == "normal",
                            plain_income=plain_income, mine_income=mine_income, fog_enabled=False)
    board = BoardModel(settings=settings, faction_ids=(0, ACTOR))
    owned = {(3, 3): 3} if owned is None else owned
    enemies = {(size - 1, size - 1): 3} if enemies is None else enemies
    for who, cells in ((ACTOR, owned), (0, enemies)):
        for cell, power in cells.items():
            board.set_owner(*cell, who)
            board.set_power(*cell, power)
    for r, c in mines:
        board.terrain[r][c] = MINE
    board.rebuild_statistics()
    factions = [Faction(0, "Человек", "human", gold=7),
                Faction(ACTOR, "ИИ", "bot", gold=gold,
                        difficulty=difficulty, personality=personality)]
    return GameState(board, factions=factions, current_index=1,
                     rng_ai=random.Random(seed))


def canonical(state, *, include_display=False):
    settings = asdict(state.settings)
    if not include_display:
        settings.pop("display_speed")
        settings.pop("sound_enabled")
    return (
        settings, tuple(map(tuple, state.board.owner)), tuple(map(tuple, state.board.power)),
        tuple(map(tuple, state.board.terrain)), frozenset(state.board.towers),
        tuple((who, faction.gold, faction.controller, faction.difficulty, faction.personality)
              for who, faction in state.factions.items()),
        state.current_actor, state.round_number, state.turn_number, state.revision,
        state.phase, tuple(state.events), state.board.rng.getstate(), state.rng_ai.getstate(),
        freeze(state.ai_memory), freeze(state.orders), freeze(state.rallies),
        tuple((who, frozenset(cells)) for who, cells in state.board.territories.items()),
        tuple(state.board.income.items()), state.board.world_revision,
        frozenset(state.board.dirty_cells) if include_display else None,
    )


def collect(state, *, check_each_yield=False):
    before = canonical(state, include_display=True) if check_each_yield else None
    generator = iter_ai_plan(state)
    yields = 0
    for _ in range(state.settings.ai_work_budget + 100):
        try:
            item = next(generator)
        except StopIteration as result:
            return result.value, yields
        if item is not None:
            raise AssertionError("AI generator yielded something other than control")
        yields += 1
        if check_each_yield and canonical(state, include_display=True) != before:
            raise AssertionError("Planner changed live state while yielding")
    raise AssertionError("Planner did not terminate within its work budget")


def run_remaining(state, case):
    commands = []
    engine = OrdersEngine(state)
    while pending_commands(state):
        if state.winner is not None:
            clear_pending(state)
            break
        command = pending_commands(state)[0]
        result = execute_command(state, command)
        case.assertTrue(result.ok, (command, result.reason))
        commands.append(command)
        advance_pending(state)
        # Курсор продвигается сразу, маршрут затем завершается фиксированным N.
        for _ in range(state.board.size * state.board.size + 1):
            if not engine.active:
                break
            results = engine.step()
            case.assertTrue(all(result.ok for result in results),
                            [(result.ok, result.reason) for result in results])
        else:
            case.fail("AI route did not terminate")
    case.assertFalse(engine.active)
    return commands


def run_plan(state, plan, case):
    world_rng = state.board.rng.getstate()
    case.assertTrue(accept_plan(state, plan))
    commands = run_remaining(state, case)
    case.assertEqual(state.board.rng.getstate(), world_rng)
    return commands


class SnapshotAndAcceptanceTests(unittest.TestCase):
    def test_planning_never_mutates_live_world_rng_memory_or_human_reports(self):
        state = fixture(size=32, gold=60,
                        owned={(r, c): 2 for r in range(8, 24) for c in range(8, 24)},
                        enemies={(0, 0): 3}, mines=((7, 10), (24, 20)))
        before = canonical(state, include_display=True)
        global_rng = random.getstate()
        human = economic_report(state, 0)
        plan, yields = collect(state, check_each_yield=True)
        self.assertIsInstance(plan, AIPlan)
        self.assertGreater(yields, 0)
        self.assertEqual(canonical(state, include_display=True), before)
        self.assertEqual(random.getstate(), global_rng)
        self.assertEqual(economic_report(state, 0), human)
        self.assertEqual(human.gold, 7)
        self.assertLessEqual(plan.work_units, state.settings.ai_work_budget)

    def test_accept_commits_rng_once_and_stale_revision_actor_and_settings_are_rejected(self):
        state = fixture(difficulty="novice")
        plan = plan_ai_actions(state)
        before_rng = state.rng_ai.getstate()
        state.touch()
        before = canonical(state, include_display=True)
        self.assertFalse(accept_plan(state, plan))
        self.assertEqual(canonical(state, include_display=True), before)
        self.assertEqual(state.rng_ai.getstate(), before_rng)
        plan = plan_ai_actions(state)
        state.current_index = 0  # Даже без revision несовпадение actor обнаруживается.
        self.assertFalse(accept_plan(state, plan))
        state.current_index = 1
        state.settings = replace(state.settings, ai_work_budget=state.settings.ai_work_budget + 1)
        state.board.settings = state.settings
        self.assertFalse(accept_plan(state, plan))
        plan = plan_ai_actions(state)
        self.assertTrue(accept_plan(state, plan))
        self.assertEqual(state.rng_ai.getstate(), plan.rng_after)
        after = canonical(state, include_display=True)
        self.assertFalse(accept_plan(state, plan))
        self.assertEqual(canonical(state, include_display=True), after)

    def test_display_preferences_do_not_make_a_valid_gameplay_snapshot_stale(self):
        state = fixture(difficulty="novice")
        plan = plan_ai_actions(state)
        state.settings = replace(state.settings, display_speed="fast", sound_enabled=False)
        state.board.settings = state.settings
        self.assertTrue(accept_plan(state, plan))
        self.assertTrue(pending_commands(state))

    def test_saved_pending_cursor_resumes_without_reissuing_completed_purchase(self):
        state = fixture(gold=18, mines=((3, 4),))
        plan = plan_ai_actions(state)
        self.assertGreaterEqual(len(plan.commands), 2)
        self.assertTrue(accept_plan(state, plan))
        first = pending_commands(state)[0]
        result = execute_command(state, first)
        self.assertTrue(result.ok)
        advance_pending(state)
        OrdersEngine(state).drain()
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(pending_commands(restored), pending_commands(state))
        self.assertEqual(restored.rng_ai.getstate(), state.rng_ai.getstate())
        run_remaining(state, self)
        run_remaining(restored, self)
        self.assertEqual(canonical(restored), canonical(state))


class DecisionTests(unittest.TestCase):
    def test_novice_legal_random_decisions_and_no_action_position_terminate(self):
        signatures = set()
        for seed in range(10):
            state = fixture(gold=3, difficulty="novice", seed=seed, owned={(3, 3): 1})
            plan, _ = collect(state)
            self.assertTrue(plan.commands)
            signatures.add(tuple((command.kind, command.target) for command in plan.commands))
            run_plan(state, plan, self)
        self.assertGreater(len(signatures), 1)
        stuck = fixture(gold=0, difficulty="novice", owned={(3, 3): 1})
        plan, yields = collect(stuck)
        self.assertEqual(tuple(plan.commands), ())
        self.assertLess(yields, 100)
        self.assertTrue(accept_plan(stuck, plan))
        self.assertFalse(pending_commands(stuck))
        self.assertTrue(Rules().end_turn(stuck).ok)

    def test_tactician_prefers_available_mine_over_plain_expansion(self):
        state = fixture(gold=3, owned={(3, 3): 1}, mines=((3, 4),))
        plan = plan_ai_actions(state)
        self.assertTrue(plan.commands)
        first = plan.commands[0]
        self.assertEqual((first.kind, first.target), ("capture", (3, 4)))
        run_plan(state, plan, self)
        self.assertEqual(state.board.owner[3][4], ACTOR)
        self.assertEqual(state.factions[ACTOR].gold, 0)

    def test_tactician_attacks_favorable_target_and_avoids_losing_attack_without_budget(self):
        state = fixture(gold=0, owned={(3, 3): 8},
                        enemies={(3, 4): 2, (11, 11): 3}, personality="aggressor")
        plan = plan_ai_actions(state)
        self.assertTrue(any(command.kind == "attack" and command.target == (3, 4)
                            for command in plan.commands))
        for command in plan.commands:
            if command.kind == "attack":
                result = Rules().forecast(state, command)
                self.assertTrue(result.ok)
                self.assertTrue(result.combat.captured)
        run_plan(state, plan, self)
        self.assertEqual(state.board.owner[3][4], ACTOR)
        losing = fixture(gold=0, owned={(3, 3): 2},
                         enemies={(3, 4): 20, (11, 11): 3})
        losing_plan = plan_ai_actions(losing)
        self.assertFalse(any(command.kind == "attack" for command in losing_plan.commands))

    def test_defender_reinforces_threatened_important_cell(self):
        state = fixture(gold=24, personality="defender", owned={(3, 3): 1},
                        enemies={(3, 4): 12, (11, 11): 3}, mines=((3, 3),))
        plan = plan_ai_actions(state)
        self.assertTrue(plan.commands)
        self.assertTrue(any(command.kind == "recruit" and command.target == (3, 3) for command in plan.commands))
        # A local barracks may pay back before reinforcement. Assess the real
        # defended asset/counterattack and exact common forecasts, not a fixed
        # first command that predates discounts and mixed cavalry charge.
        self.assertTrue(accept_plan(state, plan))
        forecasts = []
        while pending_commands(state):
            command = pending_commands(state)[0]
            preview = Rules().forecast(state, command) if command.kind == "attack" else None
            applied = execute_command(state, command)
            self.assertTrue(applied.ok, (command, applied.reason))
            if preview is not None:
                self.assertTrue(preview.combat.captured)
                self.assertEqual(applied.combat, preview.combat)
                forecasts.append(preview.combat)
            advance_pending(state)
            self.assertTrue(all(result.ok for result in OrdersEngine(state).drain()))
        self.assertEqual(state.board.owner[3][3], ACTOR)
        self.assertTrue(state.board.owner[3][4] == ACTOR or state.board.power[3][3] >= 11)
        self.assertTrue(all(state.board.power[r][c] >= 1 for r, c in state.board.territories[ACTOR]))
        self.assertTrue(forecasts or state.board.power[3][3] >= 11)
        report = economic_report(state, ACTOR)
        self.assertEqual((report.accounted_balance, report.adjustments), (state.factions[ACTOR].gold, 0))
        self.assertLessEqual(report.spent_total, 24)

    def test_reserve_concentrates_forward_and_does_not_pingpong_back_next_turns(self):
        state = fixture(gold=0, owned={(3, 3): 8, (3, 4): 2},
                        enemies={(3, 5): 40, (11, 11): 3},
                        plain_income=0, mine_income=0)
        transfers = []
        for _ in range(4):
            plan = plan_ai_actions(state)
            commands = run_plan(state, plan, self)
            transfers.extend((command.source, command.target) for command in commands
                             if command.kind in {"route", "move"})
            self.assertTrue(Rules().end_turn(state).ok)
            self.assertTrue(Rules().end_turn(state).ok)
        self.assertIn(((3, 3), (3, 4)), transfers)
        self.assertNotIn(((3, 4), (3, 3)), transfers)
        self.assertEqual(state.board.power[3][3] + state.board.power[3][4], 10)
        self.assertGreater(state.board.power[3][4], 2)

    def test_same_difficulty_personalities_change_first_priorities(self):
        observed = {}
        for personality in ("aggressor", "economist", "defender"):
            state = fixture(gold=8, difficulty="tactician", personality=personality,
                            owned={(3, 3): 7, (4, 3): 1, (5, 3): 1},
                            enemies={(3, 4): 2, (5, 4): 12, (11, 11): 3},
                            mines=((2, 3), (5, 3)))
            plan = plan_ai_actions(state)
            self.assertTrue(plan.commands)
            observed[personality] = (plan.commands[0].kind, plan.commands[0].target)
            run_plan(state, plan, self)
        self.assertEqual(observed["aggressor"], ("attack", (3, 4)))
        self.assertEqual(observed["economist"], ("capture", (2, 3)))
        self.assertIn(observed["defender"], (("recruit", (5, 3)), ("route", (5, 3))))

    def test_several_fronts_have_persistent_identities_without_territory_changes(self):
        owned = {(r, c): 1 for r in range(10, 22) for c in range(10, 22)}
        owned[(15, 15)] = 12
        state = fixture(size=32, gold=0, owned=owned,
                        enemies={(11, 9): 100, (20, 9): 100, (11, 22): 100,
                                 (20, 22): 100, (31, 31): 3},
                        plain_income=0, mine_income=0)
        plan = plan_ai_actions(state)
        run_plan(state, plan, self)
        first = state.ai_memory[ACTOR]["fronts"]
        self.assertGreaterEqual(len(first), 2)
        keys = set(first) if isinstance(first, dict) else {front["id"] for front in first}
        self.assertTrue(Rules().end_turn(state).ok)
        self.assertTrue(Rules().end_turn(state).ok)
        second = plan_ai_actions(state)
        self.assertTrue(accept_plan(state, second))
        refreshed = state.ai_memory[ACTOR]["fronts"]
        refreshed_keys = set(refreshed) if isinstance(refreshed, dict) else {front["id"] for front in refreshed}
        self.assertEqual(keys, refreshed_keys)

    def test_retained_objective_changes_real_first_progress_and_owned_goal_is_refreshed(self):
        progressed = []
        initial_rng = []
        for target in ((2, 3), (3, 4)):
            state = fixture(gold=3, owned={(3, 3): 3}, personality="balanced", seed=17)
            state.ai_memory[ACTOR] = {
                "fronts": [{"id": 11, "anchor": (3, 3), "target": target,
                            "since_turn": 1, "kind": "expand"}],
                "objectives": [{"front_id": 11, "target": target, "kind": "expand"}],
                "reserve_sites": [], "last_routes": [], "refreshed_turn": 1,
            }
            initial_rng.append(state.rng_ai.getstate())
            plan = plan_ai_actions(state)
            self.assertTrue(plan.commands)
            self.assertEqual((plan.commands[0].kind, plan.commands[0].target), ("capture", target))
            commands = run_plan(state, plan, self)
            self.assertTrue(commands)
            self.assertEqual(state.board.owner[target[0]][target[1]], ACTOR)
            progressed.append(commands[0].target)
        self.assertEqual(initial_rng[0], initial_rng[1])
        self.assertNotEqual(progressed[0], progressed[1])
        state = fixture(gold=3, owned={(3, 3): 3, (2, 3): 3}, personality="balanced", seed=17)
        state.ai_memory[ACTOR] = {
            "fronts": [{"id": 11, "anchor": (3, 3), "target": (2, 3),
                        "since_turn": 1, "kind": "expand"}],
            "objectives": [{"front_id": 11, "target": (2, 3), "kind": "expand"}],
            "reserve_sites": [], "last_routes": [], "refreshed_turn": 1,
        }
        refreshed = plan_ai_actions(state)
        self.assertTrue(refreshed.commands)
        self.assertNotEqual(refreshed.commands[0].target, (2, 3))
        self.assertTrue(all(tuple(goal["target"]) != (2, 3)
                            for goal in refreshed.memory["objectives"]))

    def test_rich_expansion_has_no_fixed_eighteen_purchase_ceiling_or_duplicate_captures(self):
        owned = {(r, c): 1 for r in range(8, 16) for c in range(8, 16)}
        state = fixture(size=32, gold=240, owned=owned, enemies={(31, 31): 3},
                        personality="economist", work_budget=100000)
        plan = plan_ai_actions(state)
        purchases = [command for command in plan.commands if command.kind in {"capture", "recruit"}]
        self.assertGreater(len(purchases), 18)
        captures = [command.target for command in purchases if command.kind == "capture"]
        self.assertEqual(len(captures), len(set(captures)))
        run_plan(state, plan, self)
        self.assertLess(state.factions[ACTOR].gold, 240 - 18 * 2)


class BoundedWorkAndDisplayTests(unittest.TestCase):
    def test_saturated_150_planning_yields_and_respects_deterministic_budget(self):
        owned, enemies = {}, {}
        for r in range(150):
            for c in range(150):
                (owned if c < 75 else enemies)[(r, c)] = 3 if c in (74, 75) else 1
        state = fixture(size=150, gold=100, owned=owned, enemies=enemies,
                        work_budget=50000, personality="aggressor")
        before = canonical(state)
        plan, yields = collect(state)
        self.assertLessEqual(plan.work_units, 50000)
        self.assertGreater(yields, 0)
        self.assertTrue(plan.commands, "Crowded AI must still make a useful decision")
        self.assertEqual(canonical(state), before)
        self.assertTrue(accept_plan(state, plan))

    def test_normal_accelerated_fast_produce_identical_actions_world_rng_and_economy(self):
        signatures = []
        command_lists = []
        for speed in ("normal", "accelerated", "fast"):
            state = fixture(size=16, gold=24, display_speed=speed,
                            owned={(6, 6): 6, (6, 5): 3}, enemies={(0, 0): 3},
                            mines=((6, 7), (7, 6)), seed=19)
            issued = []
            for _ in range(3):
                if state.winner is not None:
                    break
                plan = plan_ai_actions(state)
                issued.extend(run_plan(state, plan, self))
                if state.winner is not None:
                    break
                self.assertTrue(Rules().end_turn(state).ok)
                self.assertTrue(Rules().end_turn(state).ok)
            self.assertTrue(issued)
            self.assertTrue(any(command.kind in {"capture", "recruit", "attack"} for command in issued))
            signatures.append(canonical(state))
            command_lists.append(issued)
        self.assertEqual(command_lists[0], command_lists[1])
        self.assertEqual(command_lists[1], command_lists[2])
        self.assertEqual(signatures[0], signatures[1])
        self.assertEqual(signatures[1], signatures[2])


if __name__ == "__main__":
    unittest.main()
