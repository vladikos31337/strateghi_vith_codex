"""Actual mixed-army rules witnesses, exact orders, readiness, XP and knowledge."""

import copy
import os
import unittest

from strategy.armies import (add_recruit, army_at, composition, evolve_segments, identity_refs,
                             remove_troops, replace_traits, select_troops)
from strategy.intel import UNKNOWN, view_for
from strategy.model import BoardModel, Faction, GameState
from strategy.orders import OrdersEngine, reserved_at
from strategy.persistence import dumps_game, loads_game
from strategy.reports import forecast_attack, forecast_shot, inspector_report, shot_targets
from strategy.rules import Action, Rules, calculate_combat
from strategy.settings import FOREST, MOUNTAIN, GameSettings


A, TARGET = (3, 3), (3, 4)


def battle(*, own=(), target=TARGET, fog=False, rule=2, spy_radius=0, **settings_overrides):
    settings = GameSettings(map_size=12, seed="mixed-combat", rules_version=rule,
                            mountain_density=0, mine_density=0, ruin_density=0,
                            fog_enabled=fog, base_vision_radius=0, spy_radius=spy_radius, **settings_overrides)
    board = BoardModel(settings=settings, faction_ids=(0, "red"))
    board.starts = {0: A, "red": (11, 11)}
    board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
    for who, cells in ((0, [(A, 12), *own]), ("red", [(target, 6), ((11, 11), 1)])):
        for cell, power in cells:
            board.set_owner(*cell, who)
            board.set_power(*cell, power)
    return GameState(board, factions=[Faction(0, "Zero", gold=100), Faction("red", "Red", "bot", 100)])


def set_army(state, cell, *groups):
    remove_troops(state.board, cell, army_at(state.board, cell))
    result = []
    for kind, count, xp, shot, charge in groups:
        born = add_recruit(state, state.board.owner[cell[0]][cell[1]], cell, kind, count, provenance=False)
        evolved = evolve_segments(born, xp_delta=xp, shot_used=shot, charge_used=charge)
        replace_traits(state.board, cell, born, evolved)
        result.extend(evolved)
    return tuple(result)


def traits(state, cell):
    return [(g["type"], g["count"], g["xp"], g["shot_used"], g["charge_used"]) for g in army_at(state.board, cell)]


class MixedActualCombatTests(unittest.TestCase):
    def test_cold_rules_and_authorized_forecasts_do_not_mutate_knowledge_or_allocators(self):
        state = battle(target=(3, 5))
        set_army(state, A, ("infantry", 1, 0, False, False), ("archer", 4, 0, False, False))
        before = copy.deepcopy((state.intel, state.board.armies, state.board.next_lot_ids,
                                state.recruit_usage, state.revision, state.readiness_turns))
        wallet, rng = state.factions[0].gold, state.rng_ai.getstate()
        shot = forecast_shot(state, 0, (3, 5), source=A)
        self.assertTrue(shot.ok, shot.reason)
        self.assertEqual(copy.deepcopy((state.intel, state.board.armies, state.board.next_lot_ids,
                                       state.recruit_usage, state.revision, state.readiness_turns)), before)
        self.assertEqual((state.factions[0].gold, state.rng_ai.getstate()), (wallet, rng))
        self.assertFalse(state.events)
        melee = battle()
        before_intel = copy.deepcopy(melee.intel)
        self.assertTrue(Rules().forecast(melee, Action("attack", 0, A, TARGET, 2)).ok)
        self.assertEqual(melee.intel, before_intel)

    def test_partial_auto_melee_selects_strength_not_expensive_half_strength_class(self):
        state = battle()
        set_army(state, A, ("infantry", 3, 0, False, False), ("artillery", 3, 0, False, False))
        preview = Rules().forecast(state, Action("attack", 0, A, TARGET, 2))
        self.assertEqual(composition(preview.selection), {"infantry": 2})
        self.assertEqual(preview.combat.attack_power, 2)

    def test_blind_attack_checks_only_owned_composition_and_returns_honest_commitment(self):
        state = battle(fog=True)
        set_army(state, A, ("infantry", 5, 0, False, False))
        self.assertTrue(Rules().apply(state, Action("spy", 0, target=TARGET)).ok)
        self.assertTrue(Rules().end_turn(state).ok)
        self.assertTrue(Rules().end_turn(state).ok)
        denied = forecast_attack(state, 0, TARGET, source=A, amount=3, composition={"cavalry": 3})
        self.assertFalse(denied.ok)
        self.assertFalse(inspector_report(state, 0, TARGET, source=A, amount=3,
                                         composition={"cavalry": 3}).actions["attack"].ok)
        allowed = forecast_attack(state, 0, TARGET, source=A, amount=3, composition={"infantry": 3})
        self.assertEqual((allowed.ok, allowed.amount, allowed.source_remaining, allowed.combat), (True, 3, 2, None))
        set_army(state, TARGET, ("artillery", 100, 3, True, True))
        changed = forecast_attack(state, 0, TARGET, source=A, amount=3, composition={"infantry": 3})
        self.assertEqual((changed.ok, changed.amount, changed.source_remaining, changed.combat, changed.reason),
                         (allowed.ok, allowed.amount, allowed.source_remaining, None, allowed.reason))

    def test_three_archers_melee_single_rounding_and_raw_strength_loss(self):
        state = battle()
        set_army(state, A, ("infantry", 1, 0, False, False), ("archer", 3, 0, False, False))
        set_army(state, TARGET, ("infantry", 1, 0, False, False))
        action = Action("attack", 0, A, TARGET, 3, {"composition": {"archer": 3}})
        before = copy.deepcopy((state.board.armies, state.board.next_lot_ids, state.recruit_usage))
        prediction = Rules().forecast(state, action)
        self.assertEqual(copy.deepcopy((state.board.armies, state.board.next_lot_ids, state.recruit_usage)), before)
        self.assertEqual((prediction.combat.attack_power, prediction.combat.attacker_losses,
                          prediction.combat.target_remaining, prediction.combat.unit_type), (2, 2, 1, "archer"))
        actual = Rules().apply(state, action)
        self.assertEqual(actual.combat, prediction.combat)
        self.assertEqual(traits(state, TARGET), [("archer", 1, 1, False, False)])
        self.assertEqual(traits(state, A), [("infantry", 1, 0, False, False)])

    def test_veteran_flank_forest_fort_witness_actual_and_passive_support_no_xp(self):
        north, south = (2, 4), (4, 4)
        state = battle(own=[(north, 2), (south, 2)])
        set_army(state, A, ("infantry", 1, 0, False, False), ("infantry", 10, 3, False, False))
        set_army(state, TARGET, ("infantry", 6, 3, False, False))
        for cell in (north, south):
            set_army(state, cell, ("infantry", 1, 0, False, False), ("infantry", 1, 2, False, False))
        state.board.set_terrain(*TARGET, FOREST)
        state.set_building(TARGET, "fort")
        prediction = forecast_attack(state, 0, TARGET, source=A, amount=10)
        self.assertEqual((prediction.combat.attack_power, prediction.combat.defense_power,
                          prediction.combat.attacker_losses, prediction.combat.target_remaining), (14, 10, 7, 3))
        self.assertEqual(prediction.combat.flank_percent, 25)
        self.assertEqual({cell for cell in prediction.combat.support_cells}, {A, north, south})
        self.assertTrue(Rules().apply(state, Action("attack", 0, A, TARGET, 10)).ok)
        self.assertEqual(traits(state, TARGET), [("infantry", 3, 3, False, False)])
        for cell in (north, south):
            self.assertEqual(sorted(g["xp"] for g in army_at(state.board, cell)), [0, 2])
        self.assertEqual(state.buildings[TARGET], "fort")

    def test_reserved_or_garrison_only_support_does_not_create_flank(self):
        north, south, route_target = (2, 4), (4, 4), (2, 5)
        state = battle(own=[(north, 2), (south, 1), (route_target, 1)])
        set_army(state, A, ("infantry", 8, 0, False, False))
        self.assertTrue(OrdersEngine(state).queue_route(0, north, route_target, 1).ok)
        preview = Rules().forecast(state, Action("attack", 0, A, TARGET, 5))
        self.assertEqual((preview.combat.flank_percent, preview.combat.support), (0, ()))

    def test_each_flank_direction_marks_exactly_one_hire_used_without_passive_xp(self):
        north, south = (2, 4), (4, 4)
        state = battle(own=[(north, 1), (south, 1)])
        set_army(state, A, ("infantry", 1, 0, False, False), ("infantry", 10, 3, False, False))
        set_army(state, TARGET, ("infantry", 6, 3, False, False))
        for cell in (north, south):
            self.assertTrue(Rules().apply(state, Action("build_barracks", 0, target=cell)).ok)
            for _ in range(2):
                self.assertTrue(Rules().apply(state, Action("recruit", 0, target=cell,
                                                          options={"unit_type": "cavalry"})).ok)
        state.board.set_terrain(*TARGET, FOREST)
        state.set_building(TARGET, "fort")
        result = Rules().apply(state, Action("attack", 0, A, TARGET, 10))
        self.assertEqual(result.combat.flank_percent, 25)
        for cell in (north, south):
            hires = [group for group in army_at(state.board, cell) if group["recruit_id"] is not None]
            self.assertEqual(sum("support" in state.recruit_usage.get(tuple(group["recruit_id"]), ())
                                 for group in hires), 1)
            self.assertTrue(all(group["xp"] == 0 for group in hires))

    def test_cavalry_charge_consumes_only_eligible_melee_and_flags_move(self):
        for fort, count in ((False, 4), (True, 1)):
            with self.subTest(fort=fort):
                state = battle(own=[((4, 4), 1)])
                set_army(state, A, ("infantry", 1, 0, False, False), ("cavalry", 4, 0, False, False))
                set_army(state, TARGET, ("infantry", count, 0, False, False))
                if fort:
                    state.set_building(TARGET, "fort")
                preview = Rules().forecast(state, Action("attack", 0, A, TARGET, 4, {"composition": {"cavalry": 4}}))
                self.assertTrue(preview.combat.captured)
                self.assertTrue(Rules().apply(state, Action("attack", 0, A, TARGET, 4,
                                                           {"composition": {"cavalry": 4}})).ok)
                self.assertTrue(all(g["charge_used"] is not fort for g in army_at(state.board, TARGET)))
                # Move all movable survivors without restoring charge/XP.
                if state.board.power[TARGET[0]][TARGET[1]] > 1:
                    moved = Rules().apply(state, Action("move", 0, TARGET, (4, 4), 1))
                    self.assertTrue(moved.ok)
                    cavalry = [g for g in army_at(state.board, (4, 4)) if g["type"] == "cavalry"]
                    self.assertTrue(all(g["charge_used"] is not fort and g["xp"] == 1 for g in cavalry))

    def test_ranged_mixed_sum_once_ignores_fort_for_artillery_and_preserves_flags(self):
        state = battle(target=(3, 5))
        set_army(state, A, ("infantry", 1, 0, False, False), ("archer", 1, 0, False, False),
                 ("artillery", 1, 0, False, False))
        set_army(state, (3, 5), ("infantry", 3, 0, False, False))
        state.board.set_terrain(3, 5, FOREST)
        state.set_building((3, 5), "fort")
        before = copy.deepcopy((state.board.armies, state.board.next_lot_ids, state.recruit_usage, state.revision))
        preview = forecast_shot(state, 0, (3, 5), source=A)
        self.assertEqual((preview.ranged.damage, preview.ranged.target_remaining), (1, 2))
        self.assertEqual(copy.deepcopy((state.board.armies, state.board.next_lot_ids, state.recruit_usage, state.revision)), before)
        self.assertTrue(Rules().apply(state, Action("shoot", 0, A, (3, 5))).ok)
        self.assertEqual(state.board.owner[3][5], "red")
        self.assertEqual(traits(state, (3, 5)), [("infantry", 2, 1, False, False)])
        shooters = [g for g in army_at(state.board, A) if g["type"] != "infantry"]
        self.assertTrue(all(g["shot_used"] and g["xp"] == 1 for g in shooters))
        self.assertEqual(state.stats["losses"]["red"], 1)

    def test_single_garrison_shooter_spends_once_zero_casualties_do_not_farm_xp(self):
        state = battle(target=(3, 5))
        set_army(state, A, ("archer", 1, 0, False, False))
        set_army(state, (3, 5), ("infantry", 2, 0, False, False))
        action = Action("shoot", 0, A, (3, 5))
        result = Rules().apply(state, action)
        self.assertTrue(result.ok, result.reason)
        self.assertEqual((result.ranged.damage, state.board.power[3][3]), (0, 1))
        self.assertEqual(traits(state, A), [("archer", 1, 0, True, False)])
        self.assertFalse(Rules().apply(state, action).ok)
        self.assertTrue(Rules().end_turn(state).ok)
        self.assertTrue(Rules().end_turn(state).ok)
        self.assertEqual(traits(state, A), [("archer", 1, 0, False, False)])
        self.assertTrue(Rules().apply(state, action).ok)
        self.assertEqual(traits(state, (3, 5)), [("infantry", 2, 0, False, False)])

    def test_known_corner_mountains_block_and_unknown_hidden_changes_do_not_probe(self):
        for mountain in ((3, 4), (4, 3)):
            with self.subTest(known_mountain=mountain):
                state = battle(target=(4, 4))
                set_army(state, A, ("archer", 4, 0, False, False))
                state.board.set_terrain(*mountain, MOUNTAIN)
                self.assertIn("Горы", forecast_shot(state, 0, (4, 4), source=A).reason)
        state = battle(target=(4, 4), fog=True)
        set_army(state, A, ("archer", 4, 0, False, False))
        self.assertTrue(Rules().apply(state, Action("spy", 0, target=(4, 4))).ok)
        self.assertEqual(view_for(state, 0).status((3, 4)), UNKNOWN)
        first = forecast_shot(state, 0, (4, 4), source=A)
        state.board.set_terrain(3, 4, MOUNTAIN)
        second = forecast_shot(state, 0, (4, 4), source=A)
        self.assertEqual((first.reason, first.code, first.ranged), (second.reason, second.code, second.ranged))
        self.assertIn("Нет данных", first.reason)
        self.assertIsNone(first.ranged)
        # Hidden TARGET must be rejected before terrain/ownership, as well.
        hidden = battle(target=(3, 5), fog=True)
        set_army(hidden, A, ("artillery", 1, 0, False, False))
        hidden.board.set_owner(3, 5, None)
        hidden.board.set_power(3, 5, 0)
        action = Action("shoot", 0, A, (3, 5))
        plain = Rules().validate(hidden, action)
        hidden.board.set_terrain(3, 5, MOUNTAIN)
        mountain = Rules().validate(hidden, action)
        self.assertEqual((plain.code, plain.reason), (mountain.code, mountain.reason))
        self.assertEqual(plain.code, "no_intel")

    def test_noninfantry_prices_require_local_barracks_and_legacy_unchanged(self):
        state = battle(own=[((4, 3), 1)])
        for kind in ("cavalry", "archer", "artillery"):
            self.assertEqual(Rules().apply(state, Action("recruit", 0, target=A,
                                            options={"unit_type": kind})).code, "barracks_required")
        self.assertTrue(Rules().apply(state, Action("build_barracks", 0, target=A)).ok)
        for kind, cost in (("infantry", 1), ("cavalry", 3), ("archer", 3), ("artillery", 7)):
            result = Rules().apply(state, Action("recruit", 0, target=A, options={"unit_type": kind}))
            self.assertEqual((result.ok, result.cost), (True, cost))
            self.assertEqual(inspector_report(state, 0, A, recruit_type=kind).actions["recruit"].cost, cost)
        legacy = battle(rule=1)
        self.assertFalse(Rules().apply(legacy, Action("recruit", 0, target=A,
                                                     options={"unit_type": "archer"})).ok)
        prediction = Rules().forecast(legacy, Action("attack", 0, A, TARGET, 7))
        pure = calculate_combat(12, 6, 7)
        self.assertEqual((prediction.combat.captured, prediction.combat.target_remaining,
                          prediction.combat.attacker_losses), (pure.captured, pure.target_remaining, pure.attacker_losses))

    def test_saved_custom_range_damage_and_notes_use_actual_settings(self):
        state = battle(target=(3, 7), archer_range=4, artillery_range=2,
                       archer_damage=.75, veteran_bonus=.2)
        set_army(state, A, ("archer", 2, 3, False, False))
        restored = loads_game(dumps_game(state)).state
        preview = forecast_shot(restored, 0, (3, 7), source=A)
        self.assertTrue(preview.ok, preview.reason)
        self.assertIn((3, 7), shot_targets(restored, 0, A))
        self.assertEqual(preview.ranged.damage, 1)
        text = " ".join(preview.ranged.notes)
        self.assertIn("0.75", text)
        self.assertIn("дальность 4", text)
        self.assertIn("20%", text)


class ExactMixedOrderTests(unittest.TestCase):
    def test_existing_order_id_cannot_authorize_different_free_physical_selection(self):
        state = battle(own=[((3, 4), 4)], target=(10, 10))
        set_army(state, A, ("infantry", 1, 0, False, False), ("cavalry", 5, 3, False, False),
                 ("archer", 5, 0, False, False))
        engine = OrdersEngine(state)
        issued = engine.queue_route(0, A, (3, 4), 3, composition={"cavalry": 3})
        other = select_troops(state, 0, A, 3, {"archer": 3})
        before = copy.deepcopy(state.board.armies)
        forged = Rules().apply(state, Action("move", 0, A, (3, 4), 3,
                            {"order_id": issued.order["id"], "selection": other}))
        self.assertEqual((forged.ok, forged.code), (False, "invalid_order"))
        self.assertEqual(state.board.armies, before)
        self.assertEqual(reserved_at(state, 0, A), 3)
        self.assertTrue(all(result.ok for result in engine.drain()))
        self.assertEqual(composition(army_at(state.board, (3, 4))), {"infantry": 4, "cavalry": 3})

    def test_loaded_order_and_group_list_coordinates_are_canonical_without_live_mutation(self):
        state = battle(own=[((3, 4), 4)], target=(10, 10))
        engine = OrdersEngine(state)
        order = engine.queue_route(0, A, (3, 4), 2).order
        self.assertTrue(engine.save_group(0, "front", [A, (3, 4)]).ok)
        order["source"], order["target"] = list(A), [3, 4]
        order["path"] = [list(cell) for cell in order["path"]]
        for ref in order["troops"]:
            ref["lot_id"] = list(ref["lot_id"])
        state.groups[0]["front"] = [list(A), [3, 4]]
        state.groups[0]["tuple-front"] = (list(A), [3, 4])
        before = copy.deepcopy((state.orders, state.groups))
        physical = copy.deepcopy((state.board.armies, state.board.next_lot_ids))
        wallet, rng, count, turn = state.factions[0].gold, state.rng_ai.getstate(), len(state.events), state.turn_number
        state.validate_extensions()  # A validator must never normalize the live session.
        encoded = dumps_game(state)
        self.assertEqual((state.orders, state.groups), before)
        restored = loads_game(encoded).state
        loaded = restored.orders[0]
        self.assertTrue(all(type(loaded[key]) is tuple for key in ("source", "target")))
        self.assertTrue(all(type(cell) is tuple for cell in loaded["path"]))
        self.assertTrue(all(type(ref["lot_id"]) is tuple for ref in loaded["troops"]))
        self.assertIs(type(restored.groups[0]["tuple-front"]), tuple)
        selected = set(restored.groups[0]["front"])
        self.assertIn(loaded["source"], selected)
        self.assertIn(loaded["path"][loaded["index"]], selected)
        self.assertEqual((restored.board.armies, restored.board.next_lot_ids), physical)
        self.assertEqual((restored.factions[0].gold, restored.rng_ai.getstate(), len(restored.events), restored.turn_number),
                         (wallet, rng, count, turn))
        self.assertTrue(all(result.ok for result in OrdersEngine(restored).drain()))
        self.assertEqual((restored.board.power[3][3], restored.board.power[3][4]), (10, 6))

    @unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1", "requires explicit Tk GUI tests")
    def test_actual_renderer_accepts_loaded_list_coordinate_aliases_and_group_selection(self):
        import tkinter as tk
        from strategy.camera import Camera
        from strategy.rendering import MapRenderer
        state = battle(own=[((3, 4), 4)], target=(10, 10))
        order = OrdersEngine(state).queue_route(0, A, (3, 4), 2).order
        order["source"], order["target"], order["path"] = list(A), [3, 4], [list(A), [3, 4]]
        state.groups[0] = {"front": [list(A), [3, 4]]}
        restored = loads_game(dumps_game(state)).state
        root = tk.Tk()
        root.withdraw()
        try:
            canvas = tk.Canvas(root, width=800, height=600)
            renderer = MapRenderer(canvas)
            renderer.render_orders(Camera(12, 800, 600), restored.orders,
                                   selected_cells=restored.groups[0]["front"])
            root.update_idletasks()
            self.assertTrue(canvas.find_all())
        finally:
            root.destroy()

    def test_fixed_five_partial_save_then_current_xp_readiness_resolves(self):
        b, c = (3, 4), (3, 5)
        state = battle(own=[(b, 4), (c, 2)], target=(10, 10))
        set_army(state, A, ("infantry", 1, 0, False, False), ("archer", 7, 2, True, False))
        engine = OrdersEngine(state)
        order = engine.queue_route(0, A, c, 5, composition={"archer": 5}).order
        self.assertTrue(all(result.ok for result in engine.step(order["id"])))
        self.assertEqual([state.board.power[3][i] for i in (3, 4, 5)], [3, 9, 2])
        reserved = [g for g in army_at(state.board, b) if g["type"] == "archer"]
        replace_traits(state.board, b, reserved, evolve_segments(reserved, xp_delta=1))
        state.current_index, state.phase = 1, "bot"  # Prepared opposing turn with an intact route reservation.
        self.assertTrue(Rules().end_turn(state).ok)  # Actual next own beginning resets readiness once.
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(reserved_at(restored, 0, b), 5)
        self.assertTrue(all(result.ok for result in OrdersEngine(restored).drain()))
        self.assertEqual([restored.board.power[3][i] for i in (3, 4, 5)], [3, 4, 7])
        arrived = [g for g in army_at(restored.board, c) if g["type"] == "archer"]
        self.assertEqual([(g["count"], g["xp"], g["shot_used"]) for g in arrived], [(5, 3, False)])

    def test_ranged_losses_stop_missing_reserved_id_even_when_numeric_army_suffices(self):
        destination = (4, 3)
        state = battle(own=[(destination, 1)], target=(3, 5))
        set_army(state, A, ("infantry", 5, 0, False, False), ("infantry", 7, 3, False, False))
        set_army(state, (3, 5), ("artillery", 2, 0, False, False))
        rookies = [g for g in army_at(state.board, A) if g["xp"] == 0]
        order = OrdersEngine(state).queue_route(0, A, destination, 5, selection=identity_refs(rookies)).order
        state.current_index, state.phase = 1, "bot"  # Prepared opposing-turn position; no fake battle.
        result = Rules().apply(state, Action("shoot", "red", (3, 5), A))
        self.assertTrue(result.ok, result.reason)
        self.assertGreater(state.board.power[3][3], 6)
        self.assertEqual(order["status"], "stopped")
        self.assertEqual(reserved_at(state, 0, A), 0)
        self.assertEqual(state.board.power[destination[0]][destination[1]], 1)

    def test_rally_sends_only_new_actual_type_and_rookie_not_veterans(self):
        b, c = (3, 4), (3, 5)
        state = battle(own=[(b, 4), (c, 2)], target=(10, 10))
        set_army(state, A, ("infantry", 10, 3, False, False))
        engine = OrdersEngine(state)
        self.assertTrue(engine.set_rally(0, A, c).ok)
        self.assertTrue(Rules().apply(state, Action("build_barracks", 0, target=A)).ok)
        recruited = Rules().apply(state, Action("recruit", 0, target=A, options={"unit_type": "cavalry"}))
        self.assertEqual(recruited.cost, 3)
        self.assertTrue(all(result.ok for result in engine.drain()))
        self.assertEqual(traits(state, A), [("infantry", 10, 3, False, False)])
        arrived = [g for g in army_at(state.board, c) if g["type"] == "cavalry"]
        self.assertEqual([(g["count"], g["xp"], g["charge_used"]) for g in arrived], [(1, 0, False)])
        self.assertEqual(state.board.power[3][4], 4)


if __name__ == "__main__":
    unittest.main()
