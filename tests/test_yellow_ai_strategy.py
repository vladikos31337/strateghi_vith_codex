"""Independent actual production AITurn positions for current YELLOW choices."""

import copy
import random
import unittest
from dataclasses import replace

from strategy.ai import plan_ai_actions
from strategy.ai_turn import run_ai_turn
from strategy.armies import add_recruit, army_at, evolve_segments, remove_troops, replace_traits
from strategy.economy import invalidate
from strategy.intel import action_view
from strategy.model import BoardModel, Faction, GameState
from strategy.rules import Action, Rules
from strategy.settings import BRIDGE, MINE, MOUNTAIN, PLAIN, WATER, GameSettings


BOT, ENEMY = 0, "red"


def tactical(*, owned=None, enemies=None, gold=0, personality="aggressor", fog=False,
             terrain=None, passable=None, buildings=None, difficulty="tactician", seed=17,
             enemy_gold=0, **settings_overrides):
    settings = GameSettings(map_size=16, seed="ai7-positions", mountain_density=0, mine_density=0,
        ruin_density=0, forest_density=0, swamp_density=0, river_density=0, supply_enabled=True,
        upkeep_enabled=True, pillage_loot=0, fog_enabled=fog, base_vision_radius=2,
        ai_work_budget=50000, sound_enabled=False, **settings_overrides)
    owned = {(3, 3): 3} if owned is None else owned
    enemies = {(14, 14): 3} if enemies is None else enemies
    board = BoardModel(settings=settings, faction_ids=(BOT, ENEMY))
    if passable is not None:
        board.terrain = [[MOUNTAIN] * board.size for _ in range(board.size)]
        for r, c in set(passable) | set(owned) | set(enemies):
            board.terrain[r][c] = PLAIN
    for cell, kind in (terrain or {}).items():
        board.terrain[cell[0]][cell[1]] = kind
    board.starts = {BOT: next(iter(owned)), ENEMY: next(iter(enemies))}
    board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
    for who, cells in ((BOT, owned), (ENEMY, enemies)):
        for cell, power in cells.items():
            board.set_owner(*cell, who)
            board.set_power(*cell, power)
    board.rebuild_statistics()
    state = GameState(board, factions=[Faction(BOT, "Bot", "bot", gold, difficulty, personality),
                                      Faction(ENEMY, "Opponent", "bot", enemy_gold, "tactician", "defender")],
                      rng_ai=random.Random(seed))
    for cell, kind in (buildings or {}).items():
        state.set_building(cell, kind)
    return state


def set_groups(state, cell, *groups):
    remove_troops(state.board, cell, army_at(state.board, cell))
    for kind, count, xp, shot, charge in groups:
        born = add_recruit(state, state.board.owner[cell[0]][cell[1]], cell, kind, count, provenance=False)
        replace_traits(state.board, cell, born, evolve_segments(born, xp_delta=xp, shot_used=shot, charge_used=charge))


def act(state, test):
    start = len(state.events)
    result = run_ai_turn(state, end_turn=True)
    test.assertEqual(result.work_spent + result.remaining_work, state.settings.ai_work_budget)
    test.assertFalse(result.failures, result.failures)
    test.assertTrue(result.end_turn_committed or state.phase == "finished")
    test.assertTrue(all(state.board.power[r][c] >= 1 for r, c in state.board.territories[BOT]))
    return result, [event for event in state.events[start:] if event.actor == BOT]


class YellowStrategicBehaviorTests(unittest.TestCase):
    def test_barracks_buys_two_new_archers_then_real_range_two_shot_without_preloaded_specialists(self):
        state = tactical(owned={(3, 3): 1}, gold=6,
            enemies={(15, 15): 3, (3, 5): 8}, terrain={(3, 4): WATER},
            passable={(3, 3), (3, 5), (15, 15)}, buildings={(3, 3): "barracks"})
        self.assertTrue(all(group["type"] == "infantry" for group in army_at(state.board, (3, 3))))
        _, events = act(state, self)
        recruits = [event for event in events if event.kind == "recruit" and event.payload.get("unit_type") == "archer"]
        self.assertGreaterEqual(len(recruits), 2)
        self.assertEqual([event.payload["cost"] for event in recruits[:2]], [3, 3])
        self.assertTrue(any(event.kind == "shoot" and event.cell == (3, 5) and event.payload["damage"] >= 1 for event in events))

    def test_barracks_buys_new_artillery_then_shoots_fort_across_known_water_range_three(self):
        state = tactical(owned={(3, 3): 1}, gold=7,
            enemies={(15, 15): 3, (3, 6): 8}, terrain={(3, 4): WATER, (3, 5): WATER},
            passable={(3, 3), (3, 6), (15, 15)},
            buildings={(3, 3): "barracks", (3, 6): "fort"})
        _, events = act(state, self)
        recruits = [event for event in events if event.kind == "recruit" and event.payload.get("unit_type") == "artillery"]
        self.assertTrue(recruits)
        self.assertEqual(recruits[0].payload["cost"], 7)
        self.assertTrue(any(event.kind == "shoot" and event.cell == (3, 6) and event.payload["damage"] >= 1 for event in events))

    def test_defense_against_ready_cavalry_uses_fort_or_better_viable_shared_counter(self):
        state = tactical(owned={(3, 3): 4}, gold=8, personality="defender",
            enemies={(15, 15): 3, (3, 4): 5}, passable={(3, 3), (3, 4), (15, 15)})
        set_groups(state, (3, 4), ("infantry", 1, 0, False, False), ("cavalry", 4, 0, False, False))
        _, events = act(state, self)
        self.assertEqual(state.board.owner[3][3], BOT)
        if state.board.owner[3][4] == ENEMY:
            counter = Rules().forecast(state, Action("attack", ENEMY, (3, 4), (3, 3)))
            self.assertTrue(counter.ok)
            self.assertFalse(counter.combat.captured)
            if any(event.kind == "build" and event.payload.get("building") == "fort" for event in events):
                self.assertIn("Форт +25%", counter.combat.defense_notes)
        else:
            self.assertEqual(state.board.owner[3][4], BOT)

    def test_rear_barracks_creates_persistent_lane_hires_rear_and_delivers_without_unneeded_bank_spend(self):
        rear, middle, front, target = (3, 1), (3, 2), (3, 3), (3, 4)
        state = tactical(owned={rear: 2, middle: 1, front: 2}, gold=10,
            enemies={(15, 15): 3, target: 5}, passable={rear, middle, front, target, (15, 15)},
            buildings={rear: "barracks"})
        _, events = act(state, self)
        directive = state.logistics.get(BOT, {}).get(rear)
        self.assertIsNotNone(directive)
        self.assertEqual(tuple(directive["target"]), front)
        self.assertTrue(any(event.kind == "recruit" and event.cell == rear for event in events))
        self.assertTrue(any(event.kind == "move" and event.cell == front for event in events))
        self.assertEqual(state.board.owner[front[0]][front[1]], BOT)
        if state.board.owner[target[0]][target[1]] == ENEMY:
            counter = Rules().forecast(state, Action("attack", ENEMY, target, front))
            self.assertTrue(counter.ok)
            self.assertFalse(counter.combat.captured)
        else:
            self.assertEqual(state.board.owner[target[0]][target[1]], BOT)
        self.assertGreater(state.factions[BOT].gold, 0)

    def test_same_own_turn_continues_beyond_initially_revealed_corridor_without_income_refill(self):
        state = tactical(gold=30, personality="economist", fog=True,
                         passable={(3, col) for col in range(3, 11)} | {(14, 14)})
        initial = action_view(state, BOT)
        _, events = act(state, self)
        captures = [event for event in events if event.kind == "capture"]
        self.assertTrue(any(initial.status(event.cell) == 0 for event in captures))
        self.assertTrue(any(event.cell[1] >= 6 for event in captures))
        self.assertFalse(any(event.kind == "turn" for event in events))
        paid = sum(event.payload.get("cost", 0) for event in events)
        self.assertEqual(state.factions[BOT].gold, 30 - paid)

    def test_novice_ends_boxed_no_action_turn_and_uses_legal_safe_expansion_when_available(self):
        boxed = tactical(owned={(3, 3): 1}, difficulty="novice", fog=True,
                          passable={(3, 3), (14, 14)})
        result, events = act(boxed, self)
        self.assertFalse(result.commands)
        self.assertFalse(any(event.kind in {"capture", "recruit", "attack", "shoot", "move"} for event in events))
        open_world = tactical(gold=6, difficulty="novice", fog=True)
        _, events = act(open_world, self)
        self.assertTrue(any(event.kind == "capture" for event in events))

    def test_stable_rear_concentration_does_not_reverse_pingpong_on_later_own_turns(self):
        state = tactical(owned={(3, 3): 8, (3, 4): 2}, enemies={(14, 14): 3, (3, 5): 40},
                         enemy_gold=100, plain_income=0, mine_income=0)
        moves = []
        for _ in range(4):
            _, events = act(state, self)
            moves.extend((tuple(event.payload["source"]), tuple(event.cell)) for event in events if event.kind == "move")
            self.assertTrue(Rules().end_turn(state).ok)
        self.assertIn(((3, 3), (3, 4)), moves)
        self.assertNotIn(((3, 4), (3, 3)), moves)
        self.assertEqual(state.board.total_troops(BOT), 10)

    def test_weak_enemy_mine_is_captured_by_favorable_shared_combat(self):
        state = tactical(enemies={(14, 14): 3, (3, 4): 1}, terrain={(3, 4): MINE},
                         passable={(3, 3), (3, 4), (14, 14)})
        _, events = act(state, self)
        self.assertEqual(state.board.owner[3][4], BOT)
        self.assertTrue(any(event.kind == "attack" and event.cell == (3, 4) and event.payload["captured"] for event in events))

    def test_hopeless_fort_attack_is_avoided_while_safe_mine_expansion_is_used(self):
        state = tactical(owned={(0, 0): 3, (3, 3): 3}, gold=3,
            enemies={(14, 14): 3, (3, 4): 20}, terrain={(0, 1): MINE},
            passable={(0, 0), (0, 1), (3, 3), (3, 4), (14, 14)}, buildings={(3, 4): "fort"})
        _, events = act(state, self)
        self.assertEqual(state.board.owner[0][1], BOT)
        self.assertFalse(any(event.kind == "attack" and event.cell == (3, 4) for event in events))

    def test_ready_visible_shot_precedes_and_enables_fort_melee_capture(self):
        state = tactical(owned={(3, 3): 6, (2, 4): 4},
            enemies={(14, 14): 3, (3, 4): 4}, passable={(3, 3), (2, 4), (3, 4), (14, 14)},
            buildings={(3, 4): "fort"})
        set_groups(state, (2, 4), ("archer", 4, 0, False, False))
        _, events = act(state, self)
        combats = [event for event in events if event.kind in {"shoot", "attack"}]
        self.assertTrue(combats)
        self.assertEqual(combats[0].kind, "shoot")
        self.assertEqual(state.board.owner[3][4], BOT)
        self.assertTrue(any(event.kind == "attack" and event.payload["captured"] for event in combats))

    def test_economist_buys_real_positive_market_and_never_zero_marginal_overlap_or_isolation(self):
        cross = {(4, 4): 1, (3, 4): 1, (5, 4): 1, (4, 3): 1, (4, 5): 1}
        for mode in ("positive", "overlap", "isolated"):
            with self.subTest(mode=mode):
                owned = cross if mode != "isolated" else {(0, 0): 1, **cross}
                state = tactical(owned=owned, gold=12, personality="economist",
                                 passable=set(owned) | {(14, 14)},
                                 buildings={(4, 4): "market"} if mode == "overlap" else {})
                _, events = act(state, self)
                markets = [event for event in events if event.kind == "build" and event.payload.get("building") == "market"]
                if mode == "positive":
                    self.assertEqual([event.cell for event in markets], [(4, 4)])
                    self.assertEqual(state.board.calc_income(BOT), 10)
                else:
                    self.assertFalse(markets)

    def test_known_neutral_bridge_restores_three_own_mines_before_plain_side_capture(self):
        owned = {(3, 3): 3, (3, 4): 1, (3, 6): 1, (3, 7): 1, (2, 7): 1}
        state = tactical(owned=owned, gold=3, personality="economist",
            terrain={(3, 5): BRIDGE, (3, 6): MINE, (3, 7): MINE, (2, 7): MINE},
            passable=set(owned) | {(3, 5), (2, 4), (14, 14)})
        self.assertEqual(state.board.calc_income(BOT), 2)
        _, events = act(state, self)
        self.assertEqual([event.cell for event in events if event.kind == "capture"], [(3, 5)])
        self.assertEqual(state.board.calc_income(BOT), 12)
        self.assertTrue({(3, 6), (3, 7), (2, 7)} <= state.supplied_cells(BOT))

    def test_defender_moves_real_rear_reserve_to_valuable_threat_or_countercaptures(self):
        state = tactical(owned={(3, 3): 3, (3, 4): 1, (3, 2): 10}, personality="defender",
            enemies={(14, 14): 3, (3, 5): 8}, terrain={(3, 4): MINE},
            passable={(3, 3), (3, 4), (3, 2), (3, 5), (14, 14)})
        _, events = act(state, self)
        self.assertEqual(state.board.owner[3][4], BOT)
        self.assertTrue(state.board.owner[3][5] == BOT or state.board.power[3][4] >= 7)
        self.assertTrue(any(event.kind == "move" for event in events))

    def test_upkeep_pressure_does_not_buy_recruits_that_increase_immediate_deficit(self):
        state = tactical(owned={(3, 3): 100}, gold=6)
        _, events = act(state, self)
        self.assertFalse(any(event.kind == "recruit" for event in events))
        self.assertGreaterEqual(state.factions[BOT].gold, 0)

    def test_three_profiles_do_not_idle_three_safe_expansion_own_turns(self):
        for profile in ("aggressor", "economist", "defender"):
            with self.subTest(profile=profile):
                state = tactical(gold=6, personality=profile, fog=True)
                progress = []
                for _ in range(3):
                    area = len(state.board.territories[BOT])
                    act(state, self)
                    progress.append(len(state.board.territories[BOT]) > area)
                    self.assertTrue(Rules().end_turn(state).ok)  # Deliberately passive legal opponent.
                self.assertTrue(all(progress), progress)

    def test_hidden_enemy_xp_capital_supply_and_births_do_not_change_plan_or_rng(self):
        from strategy.persistence import dumps_game, loads_game
        state = tactical(gold=6, fog=True, enemies={(14, 14): 3, (12, 12): 3})
        other = loads_game(dumps_game(state)).state
        set_groups(other, (12, 12), ("artillery", 20, 3, True, True))
        for _ in range(20):
            add_recruit(other, ENEMY, (12, 12), "cavalry", 1, provenance=False)
        other.capitals[ENEMY] = (12, 12)
        invalidate(other.board, (ENEMY,), connectivity=True)
        one, two = action_view(state, BOT), action_view(other, BOT)
        self.assertEqual((one.owner, one.power, one.terrain, one.armies, one.supplied),
                         (two.owner, two.power, two.terrain, two.armies, two.supplied))
        before = state.rng_ai.getstate(), copy.deepcopy(state.board.armies)
        first, second = plan_ai_actions(state), plan_ai_actions(other)
        self.assertEqual((first.commands, first.rng_after, first.work_units),
                         (second.commands, second.rng_after, second.work_units))
        self.assertEqual((state.rng_ai.getstate(), state.board.armies), before)

    def test_normal_and_fast_domain_execution_have_identical_physical_economy_and_rng(self):
        from tools.yellow_ai_behavior import full_game_signature
        slow = tactical(gold=6, personality="economist", fog=True)
        fast = tactical(gold=6, personality="economist", fog=True)
        fast.settings = fast.board.settings = replace(fast.settings, display_speed="fast", sound_enabled=True)
        result_a, _ = act(slow, self)
        result_b, _ = act(fast, self)
        self.assertEqual(full_game_signature(slow), full_game_signature(fast))
        self.assertEqual((result_a.work_spent, result_a.commands), (result_b.work_spent, result_b.commands))


if __name__ == "__main__":
    unittest.main()
