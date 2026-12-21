"""Stage4 interactions through actual Rules, economy, FactionView and JSON load."""

from fractions import Fraction
from collections import deque
import unittest

from strategy.configuration import BotConfig, NewGameConfig, prepare_new_game
from strategy.intel import UNKNOWN, VISIBLE, view_for
from strategy.model import BoardModel, Faction, GameState
from strategy.persistence import dumps_game, loads_game
from strategy.orders import OrdersEngine, find_route
from strategy.reports import economic_report, forecast_attack, inspector_report
from strategy.rules import Action, Rules, calculate_combat
from strategy.settings import BRIDGE, FOREST, MINE, MOUNTAIN, SWAMP, WATER, CURRENT_RULES_VERSION, GENERATOR_VERSION, GameSettings


def position(*, owned=(), enemy=(), rule=2, gold=100, attrition=False, fog=False,
             own_start=(1, 1), enemy_start=(10, 10), recruit_cost=2):
    settings = GameSettings(map_size=12, seed="yellow-rules", rules_version=rule,
                            mountain_density=0, mine_density=0, ruin_density=0,
                            forest_density=0, swamp_density=0, river_density=0,
                            supply_enabled=rule >= 2, isolation_attrition=attrition,
                            fog_enabled=fog, base_vision_radius=0, recruit_cost=recruit_cost)
    board = BoardModel(settings=settings, faction_ids=(0, "red"))
    board.starts = {0: own_start, "red": enemy_start}
    board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
    for who, cells in ((0, [(own_start, 8), *owned]), ("red", [(enemy_start, 8), *enemy])):
        for (row, col), power in cells:
            board.set_owner(row, col, who)
            board.set_power(row, col, power)
    return GameState(board, factions=[Faction(0, "Zero", gold=gold), Faction("red", "Red", "bot", gold)])


def terrain(state, cell, kind):
    state.board.set_terrain(*cell, kind)
    state.refresh_economy()


def independent_reached(board, origin, actor=None):
    reached, queue = {origin}, deque([origin])
    while queue:
        row, col = queue.popleft()
        for nr, nc in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1)):
            cell = nr, nc
            if (0 <= nr < board.size and 0 <= nc < board.size and cell not in reached
                    and board.terrain[nr][nc] not in {MOUNTAIN, WATER}
                    and (actor is None or board.owner[nr][nc] == actor)):
                reached.add(cell)
                queue.append(cell)
    return reached


class YellowBuildingAndCombatTests(unittest.TestCase):
    def test_exact_legacy_partial_tie_and_new_additive_defense(self):
        cases = ((6, 4, 5, True, 1, 1, 4, 4),
                 (6, 5, 5, False, 1, 1, 5, 4),
                 (11, 4, 6, True, 5, 2, 4, 4),
                 (8, 9, 3, False, 5, 6, 3, 3))
        for attacker, defender, amount, won, source, target, lost_a, lost_d in cases:
            with self.subTest(attacker=attacker, defender=defender, amount=amount):
                result = calculate_combat(attacker, defender, amount)
                self.assertEqual((result.captured, result.source_remaining, result.target_remaining,
                                  result.attacker_losses, result.defender_losses),
                                 (won, source, target, lost_a, lost_d))
                self.assertIsNone(result.effective_defense)
        # Combined bonus is 50%, not 25% applied twice and not damage mitigation.
        combined = calculate_combat(9, 4, 6, defense_multiplier=Fraction(3, 2))
        self.assertEqual((combined.defense_power, combined.captured, combined.target_remaining), (6, False, 1))
        victory = calculate_combat(9, 4, 7, defense_multiplier=Fraction(3, 2))
        self.assertEqual((victory.defense_power, victory.captured, victory.target_remaining), (6, True, 1))
        rounded = calculate_combat(6, 1, 2, defense_multiplier=Fraction(5, 4))
        self.assertEqual((rounded.defense_power, rounded.captured, rounded.target_remaining), (2, False, 1))

    def test_shared_forest_fort_forecast_actual_and_captured_building(self):
        for amount, won, target_power in ((6, False, 1), (7, True, 1)):
            with self.subTest(amount=amount):
                state = position(own_start=(4, 3), enemy=[((4, 4), 4)])
                terrain(state, (4, 4), FOREST)
                state.set_building((4, 4), "fort")
                before_gold = state.factions[0].gold
                preview = forecast_attack(state, 0, (4, 4), source=(4, 3), amount=amount)
                self.assertTrue(preview.ok)
                self.assertEqual(preview.combat.defense_power, 6)
                self.assertEqual(set(preview.combat.defense_notes), {"Лес +25%", "Форт +25%"})
                actual = Rules().apply(state, Action("attack", 0, (4, 3), (4, 4), amount))
                self.assertEqual(actual.combat, preview.combat)
                self.assertEqual((actual.combat.captured, state.board.power[4][4]), (won, target_power))
                self.assertEqual(state.buildings[(4, 4)], "fort")
                self.assertEqual(state.factions[0].gold, before_gold)
                self.assertEqual(state.board.owner[4][4], 0 if won else "red")

    def test_swamp_cost_only_neutral_capture_and_actual_ledger(self):
        state = position(owned=[((1, 2), 3)], enemy=[((2, 2), 1)])
        terrain(state, (2, 1), SWAMP)
        terrain(state, (1, 2), SWAMP)
        terrain(state, (2, 2), SWAMP)
        rules = Rules()
        capture = Action("capture", 0, target=(2, 1))
        state.factions[0].gold = 5
        rejected = rules.apply(state, capture)
        self.assertEqual((rejected.ok, rejected.cost, len(state.events), state.factions[0].gold), (False, 6, 0, 5))
        self.assertEqual(inspector_report(state, 0, (2, 1)).actions["capture"].cost, 6)
        state.factions[0].gold = 100
        self.assertEqual(rules.validate(state, capture).cost, 6)
        self.assertEqual(inspector_report(state, 0, (2, 1)).actions["capture"].cost, 6)
        self.assertTrue(rules.apply(state, capture).ok)
        wallet = state.factions[0].gold
        moved = rules.apply(state, Action("move", 0, (1, 1), (1, 2), 1))
        self.assertEqual((moved.ok, moved.cost, state.factions[0].gold), (True, 0, wallet))
        attacked = rules.apply(state, Action("attack", 0, (1, 2), (2, 2), 2))
        self.assertEqual((attacked.ok, attacked.cost, state.factions[0].gold), (True, 0, wallet))
        self.assertTrue(attacked.combat.captured)
        report = economic_report(state, 0)
        self.assertEqual((report.expenses, report.spent_total, report.adjustments), ({"capture": 6}, 6, 0))

    def test_one_slot_all_buildings_prices_repeat_and_rule_one_gate(self):
        prices = {"tower": 6, "fort": 8, "barracks": 8, "market": 10}
        for building, price in prices.items():
            with self.subTest(building=building):
                state = position()
                result = Rules().apply(state, Action("build_" + building, 0, target=(1, 1)))
                self.assertEqual((result.ok, result.cost, state.factions[0].gold), (True, price, 100 - price))
                self.assertEqual(state.buildings[(1, 1)], building)
                count, revision = len(state.events), state.revision
                for other in prices:
                    rejected = Rules().apply(state, Action("build_" + other, 0, target=(1, 1)))
                    self.assertFalse(rejected.ok)
                    self.assertEqual(rejected.code, "already_built")
                self.assertEqual((state.factions[0].gold, len(state.events), state.revision),
                                 (100 - price, count, revision))
                self.assertEqual(economic_report(state, 0).spent_total, price)
        legacy = position(rule=1)
        self.assertFalse(Rules().apply(legacy, Action("build_fort", 0, target=(1, 1))).ok)
        self.assertTrue(Rules().apply(legacy, Action("build_tower", 0, target=(1, 1))).ok)
        self.assertNotIn("build_fort", inspector_report(legacy, 0, (1, 1)).actions)
        self.assertEqual(legacy.factions[0].gold, 94)

    def test_barracks_local_discount_minimum_and_used_ruin_policy(self):
        for price in (1, 2):
            with self.subTest(base_price=price):
                state = position(owned=[((1, 2), 1)], recruit_cost=price)
                state.ruins[(1, 1)] = {"kind": "gold", "amount": 5, "center": None, "radius": 0, "used": False}
                state.mark_object_changed((1, 1))
                build = Action("build_barracks", 0, target=(1, 1))
                self.assertEqual(Rules().apply(state, build).code, "unexplored_ruin")
                self.assertEqual(state.factions[0].gold, 100)
                state.ruins[(1, 1)]["used"] = True
                state.mark_object_changed((1, 1))
                self.assertTrue(Rules().apply(state, build).ok)
                own = Rules().apply(state, Action("recruit", 0, target=(1, 1)))
                normal = Rules().apply(state, Action("recruit", 0, target=(1, 2)))
                self.assertEqual((own.cost, normal.cost), (max(1, price - 1), price))
                self.assertEqual(state.factions[0].gold, 100 - 8 - own.cost - normal.cost)
                self.assertFalse(any(event.kind == "reward" for event in state.events))
                self.assertEqual(economic_report(state, 0).adjustments, 0)


class YellowSupplyAndEconomyRulesTests(unittest.TestCase):
    def test_water_bridge_is_shared_by_capture_orders_and_supply(self):
        state = position(own_start=(4, 2), owned=[((4, 4), 1), ((4, 5), 1)])
        for row in range(state.board.size):
            terrain(state, (row, 3), WATER)
        terrain(state, (4, 5), MINE)
        self.assertIsNone(find_route(state, 0, (4, 2), (4, 5)))
        self.assertFalse(Rules().apply(state, Action("capture", 0, target=(4, 3))).ok)
        self.assertEqual(state.supplied_cells(0), frozenset({(4, 2)}))
        self.assertEqual(set(state.supplied_cells(0)), independent_reached(state.board, (4, 2), 0))
        terrain(state, (4, 3), BRIDGE)
        self.assertTrue(Rules().apply(state, Action("capture", 0, target=(4, 3))).ok)
        self.assertEqual(set(state.supplied_cells(0)), independent_reached(state.board, (4, 2), 0))
        self.assertEqual(state.board.calc_income(0), 6)
        self.assertEqual(find_route(state, 0, (4, 2), (4, 5)), [(4, 2), (4, 3), (4, 4), (4, 5)])
        engine = OrdersEngine(state)
        self.assertTrue(engine.queue_route(0, (4, 2), (4, 5), 5).ok)
        self.assertTrue(all(result.ok for result in engine.drain()))
        self.assertEqual(state.board.power[4][2:6], [3, 1, 1, 6])
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(restored.board.calc_income(0), 6)
        self.assertEqual(restored.supplied_cells(0), state.supplied_cells(0))
        self.assertTrue(all(restored.board.terrain[row][3] == WATER for row in range(12) if row != 4))

    def test_market_overlap_pillage_source_forest_and_isolation(self):
        cells = [((4, 4), 1), ((4, 5), 1), ((4, 6), 1), ((5, 4), 1), ((5, 5), 1),
                 ((5, 6), 1), ((9, 1), 1), ((9, 2), 1)]
        state = position(own_start=(4, 3), owned=cells)
        terrain(state, (5, 4), FOREST)
        rules = Rules()
        for cell in ((4, 4), (4, 5)):
            before = (state.revision, state.board.world_revision, state.factions[0].gold,
                      len(state.events), dict(state.buildings), state.rng_ai.getstate())
            action = Action("build_market", 0, target=cell)
            preview = rules.forecast(state, action)
            self.assertTrue(preview.ok)
            self.assertEqual(preview.income_preview,
                             inspector_report(state, 0, cell).actions["build_market"].income_preview)
            self.assertEqual((state.revision, state.board.world_revision, state.factions[0].gold,
                              len(state.events), dict(state.buildings), state.rng_ai.getstate()), before)
            self.assertTrue(rules.apply(state, Action("build_market", 0, target=cell)).ok)
            self.assertEqual(state.board.calc_income(0), preview.income_preview["after"])
        self.assertEqual(state.factions[0].gold, 80)  # No income granted by either build.
        self.assertEqual([state.board.cell_income(4, c) for c in (3, 4, 5, 6)], [2, 2, 2, 2])
        self.assertEqual(state.board.cell_income(5, 4), 0)
        self.assertEqual(state.board.cell_income(5, 5), 2)
        self.assertEqual(state.board.cell_income(5, 6), 1)
        state.set_pillage((4, 4), 2)
        self.assertEqual(state.board.cell_income(4, 4), 0)
        self.assertEqual(state.board.cell_income(4, 3), 2)  # Source pillage does not remove neighboring bonus.
        state.set_pillage((4, 5), 1)
        self.assertEqual(state.board.cell_income(4, 5), 0)
        state.set_building((9, 2), "market")
        self.assertEqual((state.board.cell_income(9, 1), state.board.cell_income(9, 2)), (0, 0))

    def test_report_articles_income_tick_and_reload_no_repeat(self):
        state = position(owned=[((1, 2), 1), ((1, 3), 1), ((1, 4), 1), ((9, 1), 1), ((9, 2), 3)])
        terrain(state, (1, 2), MINE)
        terrain(state, (1, 3), FOREST)
        terrain(state, (1, 4), SWAMP)
        terrain(state, (9, 2), MINE)
        self.assertTrue(Rules().apply(state, Action("build_market", 0, target=(1, 1))).ok)
        state.set_pillage((1, 2), 1)
        report = economic_report(state, 0)
        self.assertEqual((report.land_income, report.mine_income, report.forest_income, report.swamp_income), (2, 6, 0, 1))
        self.assertEqual((report.base_income, report.supply_lost, report.pillage_lost, report.market_bonus), (9, 4, 3, 1))
        self.assertEqual((report.lost_income, report.next_income, report.adjustments), (7, 3, 0))
        rules = Rules()
        self.assertTrue(rules.end_turn(state).ok)
        self.assertTrue(rules.end_turn(state).ok)
        paid = next(event for event in reversed(state.events) if event.kind == "turn")
        self.assertEqual((paid.payload["income"], paid.payload["income_breakdown"]["total"]), (3, 3))
        self.assertEqual(state.pillage[(1, 2)]["remaining"], 0)
        self.assertEqual(economic_report(state, 0).next_income, 9)  # Mine3 plus market3 recover next time.
        self.assertEqual((state.factions[0].gold, economic_report(state, 0).income_received), (93, 3))
        restored = loads_game(dumps_game(state)).state
        self.assertEqual((restored.factions[0].gold, len(restored.events), restored.board.power),
                         (state.factions[0].gold, len(state.events), state.board.power))
        self.assertEqual(economic_report(restored, 0), economic_report(state, 0))

    def test_capital_loss_relocates_to_largest_component_actual_income(self):
        state = position(owned=[((1, 2), 1), ((1, 3), 1), ((6, 5), 1), ((6, 6), 1),
                                ((6, 7), 1), ((7, 6), 1)], enemy=[((0, 1), 20)])
        terrain(state, (1, 3), MINE)
        terrain(state, (6, 6), MINE)
        self.assertEqual(state.capitals[0], (1, 1))
        self.assertTrue(Rules().end_turn(state).ok)
        self.assertTrue(Rules().apply(state, Action("attack", "red", (0, 1), (1, 1), 10)).combat.captured)
        self.assertEqual(state.capitals[0], (6, 6))
        self.assertEqual(state.supplied_cells(0), frozenset({(6, 5), (6, 6), (6, 7), (7, 6)}))
        self.assertEqual(state.board.calc_income(0), 6)
        self.assertEqual(state.board.starts[0], (1, 1))

    def test_optional_attrition_begin_token_is_saved_private_and_not_repeated(self):
        state = position(owned=[((8, 1), 5)], attrition=True, fog=True)
        self.assertEqual(state.board.power[8][1], 5)
        rules = Rules()
        self.assertTrue(rules.end_turn(state).ok)
        self.assertTrue(rules.end_turn(state).ok)
        self.assertEqual(state.board.power[8][1], 4)
        event = next(event for event in state.events if event.kind == "attrition" and event.actor == 0)
        self.assertEqual(event.for_faction(0).payload["losses"], 1)
        self.assertEqual(event.for_faction("red").kind, "hidden")
        restored = loads_game(dumps_game(state)).state
        before = (restored.factions[0].gold, len(restored.events), restored.board.power[8][1])
        self.assertEqual(restored.begin_world_turn(0)["losses"], 0)
        self.assertEqual((restored.factions[0].gold, len(restored.events), restored.board.power[8][1]), before)
        self.assertTrue(rules.end_turn(restored).ok)
        self.assertTrue(rules.end_turn(restored).ok)
        self.assertEqual(restored.board.power[8][1], 3)

    def test_known_building_does_not_reveal_enemy_supply_or_capital(self):
        state = position(enemy=[((7, 7), 9)], fog=True)
        terrain(state, (7, 7), FOREST)
        state.set_building((7, 7), "fort")
        hidden = inspector_report(state, 0, (7, 7))
        self.assertEqual(view_for(state, 0).cell(7, 7).status, UNKNOWN)
        self.assertEqual((hidden.building, hidden.supplied, hidden.capital, hidden.power), (None, None, None, None))
        self.assertTrue(Rules().apply(state, Action("spy", 0, target=(7, 7))).ok)
        known = inspector_report(state, 0, (7, 7))
        self.assertEqual(view_for(state, 0).cell(7, 7).status, VISIBLE)
        self.assertEqual((known.building, known.supplied, known.capital), ("fort", None, None))
        self.assertEqual(known.defense_notes, ("Лес +25%", "Форт +25%"))
        self.assertEqual(known.defense_percent, 50)
        self.assertIsNone(known.income)
        own = inspector_report(state, 0, (1, 1))
        self.assertEqual((own.supplied, own.capital), (True, True))
        terrain(state, (1, 2), WATER)
        self.assertFalse(Rules().apply(state, Action("capture", 0, target=(1, 2))).ok)


class YellowCurrentWorldChecks(unittest.TestCase):
    def test_three_production_sizes_water_aware_bfs_resources_and_start_areas(self):
        for size, count in ((64, 2), (100, 5), (150, 8)):
            with self.subTest(size=size, count=count):
                state = prepare_new_game(NewGameConfig(map_size=size, seed="yellow-water-123",
                                           bots=tuple(BotConfig(f"Bot{i}") for i in range(count - 1))))
                board = state.board
                reached = independent_reached(board, next(iter(board.starts.values())))
                kinds = {kind for row in board.terrain for kind in row}
                self.assertTrue({FOREST, SWAMP, WATER, BRIDGE} <= kinds)
                self.assertEqual((board.size, len(board.terrain), len(board.terrain[0])), (size, size, size))
                self.assertTrue(set().union(*(set(cells) for cells in board.start_cells.values())) <= reached)
                mines = {(r, c) for r in range(size) for c in range(size) if board.terrain[r][c] == MINE}
                self.assertTrue(mines <= reached)
                self.assertTrue(set(state.ruins) <= reached)
                self.assertLessEqual(abs(len(mines) - size * size * state.settings.mine_density), 2)
                self.assertTrue(board.balanced_resources)
                self.assertTrue(all(len(cells) == 2 for cells in board.resource_guarantees.values()))
                for actor, cells in board.start_cells.items():
                    self.assertEqual(set(state.supplied_cells(actor)), independent_reached(board, board.starts[actor], actor))
                    self.assertEqual(set(cells), set(state.supplied_cells(actor)))

    def test_load_legacy_rule_one_does_not_inherit_into_new_factory(self):
        old = position(rule=1, fog=False)
        encoded = dumps_game(old)
        restored = loads_game(encoded).state
        before = (restored.settings, restored.board.terrain, restored.board.owner,
                  restored.factions[0].gold, len(restored.events), restored.rng_ai.getstate())
        self.assertEqual(restored.settings.rules_version, 1)
        self.assertFalse(restored.settings.supply_enabled)
        current = prepare_new_game(NewGameConfig(map_size=64, seed=restored.settings.seed))
        self.assertEqual((current.settings.rules_version, current.settings.generator_version),
                         (CURRENT_RULES_VERSION, GENERATOR_VERSION))
        self.assertTrue(current.settings.supply_enabled)
        self.assertTrue(current.settings.fog_enabled)
        self.assertGreater(current.settings.forest_density, 0)
        self.assertGreater(current.settings.river_density, 0)
        self.assertEqual((restored.settings, restored.board.terrain, restored.board.owner,
                          restored.factions[0].gold, len(restored.events), restored.rng_ai.getstate()), before)


if __name__ == "__main__":
    unittest.main()
