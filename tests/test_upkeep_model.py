"""Independent physical upkeep/phase/save witnesses, without Tk or real files."""

import copy
import random
import unittest
from unittest.mock import patch

from strategy.ai import AISnapshot
from strategy.ai_turn import AITurn, meaningful_signature
from strategy.armies import army_at, identity_refs
from strategy.economy import forecast_upkeep, income_quote, upkeep_quote
from strategy.intel import add_spy, view_for
from strategy.model import BoardModel, Faction, GameState
from strategy.orders import OrdersEngine
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.rules import Action, Rules
from strategy.settings import GameSettings, MINE
from strategy.statistics import ensure_stats
from strategy.turns import pending_turn_phases


def economy_game(*, enabled=True, market=False, legacy=False, current=1, bot=False, fog=True):
    settings = GameSettings(map_size=12, seed=17, mountain_density=0, mine_density=0,
                            ruin_density=0, base_vision_radius=0, fog_enabled=fog,
                            supply_enabled=not legacy, upkeep_enabled=enabled and not legacy,
                            rules_version=1 if legacy else 2)
    b = BoardModel(settings=settings, faction_ids=(0, "red"))
    b.starts = {0: (3, 1), "red": (10, 10)}
    b.start_cells = {who: (cell,) for who, cell in b.starts.items()}
    for column in range(1, 11):
        b.set_owner(3, column, 0)
        b.set_power(3, column, 20)
        if column <= 5:
            b.set_terrain(3, column, MINE)
    b.set_owner(10, 10, "red")
    b.set_power(10, 10, 1)
    b.rebuild_statistics()
    s = GameState(b, factions=[Faction(0, "Zero", "bot" if bot else "human", gold=0),
                              Faction("red", "Red", "bot", gold=0)],
                  current_index=current, rng_ai=random.Random(17))
    ensure_stats(s, game_id="upkeep-model-witness")
    if market:
        for column in (2, 5, 8, 10):
            s.set_building((3, column), "market")
    return s


def authority(s):
    data = copy.deepcopy({"armies": s.board.armies, "power": s.board.power,
                          "gold": {actor: player.gold for actor, player in s.factions.items()},
                          "turn": s.turn_number, "round": s.round_number, "actor": s.current_actor,
                          "phases": s.turn_phases, "stats": s.stats, "pillage": s.pillage,
                          "logistics": s.logistics, "orders": s.orders,
                          "totals": s.board._troop_totals, "next_ids": s.board.next_lot_ids,
                          "readiness": s.readiness_turns})
    return data, tuple(s.events), s.rng_ai.getstate(), s.board.rng.getstate()


class UpkeepModelTests(unittest.TestCase):
    def test_numeric_quotes_and_invalid_penalty(self):
        quote = upkeep_quote(200, 10, 20, 20)
        self.assertEqual((quote["field"], quote["free"], quote["cost"], quote["demobilize"],
                          quote["final_troops"], quote["final_cost"], quote["gold_after"]),
                         (190, 50, 28, 40, 160, 20, 0))
        rich = upkeep_quote(200, 10, 20, 40)
        self.assertEqual((rich["demobilize"], rich["final_cost"], rich["gold_after"]), (0, 28, 12))
        with self.assertRaises(ValueError):
            GameSettings(cavalry_fort_penalty=2)

    def test_real_income_then_deficit_keeps_every_garrison_and_combat_stats(self):
        s = economy_game()
        self.assertTrue(Rules().end_turn(s).ok)
        self.assertEqual((s.current_actor, s.factions[0].gold, s.board.total_troops(0)), (0, 0, 160))
        receipt = s.turn_phases[0]["receipts"]
        self.assertEqual((receipt["income"]["income"], receipt["income"]["eligible_base"]), (20, 20))
        self.assertEqual((receipt["upkeep"]["free"], receipt["upkeep"]["demobilize"], receipt["upkeep"]["paid"]), (50, 40, 20))
        self.assertTrue(all(s.board.power[r][c] >= 1 for r, c in s.board.territories[0]))
        self.assertEqual(s.stats["losses"][0], 0)

    def test_market_doubles_cash_without_doubling_free_army_allowance(self):
        s = economy_game(market=True)
        self.assertEqual((income_quote(s, 0)["total"], income_quote(s, 0)["supplied_base_income"]), (40, 20))
        Rules().end_turn(s)
        receipt = s.turn_phases[0]["receipts"]["upkeep"]
        self.assertEqual((receipt["free"], receipt["demobilize"], receipt["paid"], s.factions[0].gold,
                          s.board.total_troops(0)), (50, 0, 28, 12, 200))

    def test_last_pillage_opportunity_does_not_restore_free_allowance_early(self):
        s = economy_game()
        for cell in s.board.territories[0]:
            s.set_pillage(cell, 1)
        Rules().end_turn(s)
        receipts = s.turn_phases[0]["receipts"]
        self.assertEqual((receipts["income"]["income"], receipts["income"]["eligible_base"]), (0, 0))
        self.assertEqual((receipts["upkeep"]["free"], receipts["upkeep"]["demobilize"],
                          receipts["upkeep"]["paid"], s.board.total_troops(0)), (10, 180, 0, 20))
        self.assertEqual(s.board.calc_income(0), 20)
        self.assertTrue(all(record["remaining"] == 0 and record["claimed"] for record in s.pillage.values()))

    def test_legacy_free_economy_and_first_new_turn_never_receive_extra_salary(self):
        old = economy_game(legacy=True)
        Rules().end_turn(old)
        self.assertEqual((old.board.total_troops(0), old.factions[0].gold), (200, 20))
        new = GameState.new_game(GameSettings(map_size=12, seed=4, upkeep_enabled=True))
        before = authority(new)
        self.assertTrue(Rules().resume_begin_turn(new).ok)
        self.assertEqual(authority(new), before)

    def test_every_prefix_load_is_inert_and_remaining_resume_is_exact_once(self):
        full = economy_game()
        Rules().end_turn(full)
        expected = authority(full)
        for prefix in range(10):
            with self.subTest(prefix=prefix):
                s = economy_game()
                self.assertTrue(Rules().end_turn(s, max_begin_phases=prefix).ok)
                before = authority(s)
                loaded = loads_game(dumps_game(s)).state
                self.assertEqual(authority(loaded), before)
                self.assertTrue(Rules().resume_begin_turn(loaded).ok)
                self.assertFalse(pending_turn_phases(loaded))
                self.assertEqual(authority(loaded), expected)
                completed = authority(loaded)
                Rules().resume_begin_turn(loaded)
                self.assertEqual(authority(loaded), completed)

    def test_fresh_logistics_orders_keep_full_ai_budget_and_resume_never_tops_up(self):
        s = economy_game(enabled=False, current=0, bot=True)
        engine = OrdersEngine(s)
        self.assertTrue(engine.set_logistics(0, (3, 10), (3, 9), {"infantry": 5}).ok)
        Rules().end_turn(s)
        Rules().end_turn(s)
        self.assertTrue(OrdersEngine(s).active)
        controller = AITurn(s)
        self.assertEqual((controller.context["initial"], controller.context["remaining"],
                          controller.context["legacy_budget_unknown"]), (50000, 50000, False))
        self.assertEqual(controller.next_decision(), "orders")
        OrdersEngine(s).drain()
        self.assertEqual(controller.next_decision(), "plan")
        planning = controller.start_planning()
        next(planning)
        planning.pause()
        remaining = controller.context["remaining"]
        before = authority(s)
        loaded = loads_game(dumps_game(s)).state
        Rules().resume_begin_turn(loaded)
        self.assertEqual(authority(loaded), before)
        self.assertEqual(AITurn(loaded).context["remaining"], remaining)
        self.assertLess(remaining, 50000)

    def test_private_routes_receipts_and_hire_provenance_never_project_to_foreign_view(self):
        s = economy_game(enabled=False, current=0, fog=False)
        s.factions[0].gold = 10
        self.assertTrue(Rules().apply(s, Action("recruit", 0, target=(3, 1))).ok)
        self.assertTrue(OrdersEngine(s).set_logistics(0, (3, 10), (3, 9), {"infantry": 1}).ok)
        own, foreign = view_for(s, 0), view_for(s, "red")
        self.assertTrue(own.logistics)
        self.assertIsNotNone(own.last_recruit)
        self.assertFalse(foreign.logistics)
        self.assertIsNone(foreign.last_recruit)
        self.assertTrue(all(item["recruit_id"] is None for item in foreign.armies[(3, 1)]))
        self.assertEqual(foreign.upkeep["troops"], 1)
        self.assertEqual(s.events[-1].for_faction("red").kind, "hidden")
        before = meaningful_signature(s, 0)
        s.logistics[0][(3, 10)]["id"] += 1
        s.logistics_next_ids[0] += 1
        s.mark_private_changed(0, "logistics")
        self.assertEqual(meaningful_signature(s, 0), before)

    def test_broken_phase_receipt_and_forged_initial_prefix_are_rejected(self):
        for corruption in ("missing", "initial", "legacy"):
            s = economy_game()
            Rules().end_turn(s, max_begin_phases=1)
            record = s.turn_phases[0]
            if corruption == "missing":
                record["receipts"].pop("world")
            else:
                record[corruption] = True
            with self.assertRaises(SaveError):
                dumps_game(s)

    def test_late_generation_failure_restores_old_total_cache_identity(self):
        b = BoardModel(settings=GameSettings(map_size=12, seed=6, ruin_density=0))
        b.setup()
        totals, armies, rng = b._troop_totals, b.armies, b.rng.getstate()
        saved = copy.deepcopy((totals, armies, b.owner, b.power, b.terrain))
        real = b.rebuild_statistics
        def late_failure(*args, **kwargs):
            real(*args, **kwargs)
            raise ValueError("after real births")
        with patch.object(b, "rebuild_statistics", side_effect=late_failure):
            with self.assertRaisesRegex(ValueError, "after real births"):
                b.setup()
        self.assertIs(b._troop_totals, totals)
        self.assertIs(b.armies, armies)
        self.assertEqual((totals, armies, b.owner, b.power, b.terrain), saved)
        self.assertEqual(b.rng.getstate(), rng)


if __name__ == "__main__":
    unittest.main()
