"""Physical identity, pure selectors, private projections and save regressions."""

import copy
import json
import unittest

from strategy.armies import (
    SelectionError, add_recruit, apply_losses, army_at, composition, count_troops, evolve_segments,
    identity_refs, mark_used, remove_troops, replace_traits, resolve_troops,
    reset_readiness, select_troops, split_losses, transfer_troops, validate_armies,
)
from strategy.ai import AISnapshot, AIPlan, RouteCommand, accept_plan, command_to_dict, plan_ai_actions
from strategy.ai_turn import meaningful_signature
from strategy.intel import action_view, view_for
from strategy.model import BoardModel, Faction, GameState
from strategy.persistence import SaveError, dumps_game, loads_game, snapshot_for_save
from strategy.rules import Action
from strategy.settings import GameSettings


def game(*, fog=False, rules=2):
    b = BoardModel(settings=GameSettings(map_size=12, seed=17, rules_version=rules,
                   fog_enabled=fog, ruin_density=0), faction_ids=(0, "red"))
    b.starts = {0: (1, 1), "red": (10, 10)}
    b.start_cells = {who: (cell,) for who, cell in b.starts.items()}
    for who, cell in b.starts.items():
        b.set_owner(*cell, who)
        b.set_power(*cell, 3)
    b.rebuild_statistics()
    return GameState(b, factions=[Faction(0, "Human"), Faction("red", "Bot", "bot")])


def physical(state):
    b = state.board
    return (copy.deepcopy(b.armies), dict(b.next_lot_ids), copy.deepcopy(b.power),
            state.revision, list(state.events), state.rng_ai.getstate(), b.rng.getstate(),
            copy.deepcopy(state.recruit_usage), copy.deepcopy(state.readiness_turns))


class ArmyTests(unittest.TestCase):
    def test_select_and_loss_previews_are_pure_and_send_veterans_before_rookie_guard(self):
        s = game()
        b = s.board
        original = army_at(b, (1, 1))
        replace_traits(b, (1, 1), original, evolve_segments(original, xp_delta=3))
        add_recruit(s, 0, (1, 1), count=1)
        before = physical(s)
        selected = select_troops(s, 0, (1, 1))
        self.assertEqual(count_troops(selected), 3)
        self.assertTrue(all(item["xp"] == 3 for item in selected))
        survivors, lost = split_losses(army_at(b, (1, 1)), 1)
        self.assertEqual(lost[0]["xp"], 0)
        self.assertEqual(count_troops(survivors), 3)
        self.assertEqual(physical(s), before)
        with self.assertRaises(TypeError):
            army_at(b, (1, 1))[0]["count"] = 999

    def test_compact_million_troops_and_xp_merge_keep_exact_range_coverage(self):
        s = game()
        b = s.board
        remove_troops(b, (1, 1), army_at(b, (1, 1)))
        born = add_recruit(s, 0, (1, 1), count=1000000, provenance=False)
        self.assertEqual(len(b.armies[(1, 1)]), 1)
        item = dict(born[0])
        first = dict(item, count=4, xp=2)
        rest = dict(item, offset=4, count=item["count"] - 4, xp=3)
        replace_traits(b, (1, 1), born, (first, rest))
        before_counter = dict(b.next_lot_ids)
        current = army_at(b, (1, 1))
        replace_traits(b, (1, 1), current, evolve_segments(current, xp_delta=1))
        self.assertEqual(len(b.armies[(1, 1)]), 1)
        self.assertEqual(b.armies[(1, 1)][0]["count"], 1000000)
        self.assertEqual(b.armies[(1, 1)][0]["xp"], 3)
        self.assertEqual(b.next_lot_ids, before_counter)

    def test_shooting_uses_garrison_and_spent_flags_survive_split_move_and_reset_once(self):
        s = game()
        b = s.board
        b.set_owner(1, 2, 0)
        b.set_power(1, 2, 1)
        archers = add_recruit(s, 0, (1, 1), "archer", 3)
        chosen = select_troops(s, 0, (1, 1), 2, {"archer": 2}, leave_garrison=False)
        replace_traits(b, (1, 1), chosen, evolve_segments(chosen, shot_used=True, charge_used=True))
        current = resolve_troops(b, (1, 1), identity_refs(chosen))
        transfer_troops(b, (1, 1), (1, 2), current)
        self.assertEqual(composition(army_at(b, (1, 1)))["archer"], 1)
        self.assertTrue(all(item["shot_used"] for item in army_at(b, (1, 2)) if item["type"] == "archer"))
        self.assertFalse(reset_readiness(s, 0))
        s.turn_number += 2
        self.assertTrue(reset_readiness(s, 0))
        self.assertFalse(reset_readiness(s, 0))
        self.assertTrue(all(not item["shot_used"] and not item["charge_used"] for groups in b.armies.values()
                            for item in groups if item["lot_id"][0] == 0))
        remove_troops(b, (1, 2), army_at(b, (1, 2)))
        add_recruit(s, 0, (1, 2), "archer", 1)
        self.assertEqual(count_troops(select_troops(s, 0, (1, 2), leave_garrison=False,
                         allowed_types={"archer"}, require_shot_ready=True)), 1)
        with self.assertRaises(SelectionError):
            select_troops(s, 0, (1, 2), allowed_types={"archer"})

    def test_exact_reservations_follow_current_traits_and_never_substitute_lost_ids(self):
        s = game()
        b = s.board
        add_recruit(s, 0, (1, 1), "cavalry", 4)
        selected = select_troops(s, 0, (1, 1), 4, {"cavalry": 4})
        refs = identity_refs(selected)
        s.orders.append(dict(id=1, actor=0, source=(1, 1), target=(1, 2), amount=4,
                             path=[(1, 1), (1, 2)], index=0, status="active", reason="", troops=refs))
        free = select_troops(s, 0, (1, 1))
        self.assertEqual(composition(free), {"infantry": 2})
        with self.assertRaises(SelectionError):
            select_troops(s, 0, (1, 1), composition={"cavalry": 1})
        replace_traits(b, (1, 1), selected, evolve_segments(selected, xp_delta=3, charge_used=True))
        current = resolve_troops(b, (1, 1), refs)
        self.assertEqual(current[0]["xp"], 3)
        self.assertTrue(current[0]["charge_used"])
        removed = dict(current[0], count=1)
        remove_troops(b, (1, 1), (removed,))
        add_recruit(s, 0, (1, 1), "cavalry", 2)
        with self.assertRaises(SelectionError):
            resolve_troops(b, (1, 1), refs)
        self.assertEqual(composition(select_troops(s, 0, (1, 1), composition={"cavalry": 2})), {"cavalry": 2})

    def test_mixed_origin_types_sort_and_provenance_marking_are_deterministic(self):
        s = game()
        b = s.board
        enemy = remove_troops(b, (10, 10), army_at(b, (10, 10)))
        from strategy.armies import add_troops
        add_troops(b, (1, 1), enemy)
        add_recruit(s, "red", (10, 10), count=1)
        born = add_recruit(s, 0, (1, 1), "artillery", 2)
        before = physical(s)
        self.assertEqual(split_losses(army_at(b, (1, 1)), 4), split_losses(army_at(b, (1, 1)), 4))
        self.assertEqual(physical(s), before)
        mark_used(s, born, "support")
        self.assertEqual(s.recruit_usage[born[0]["recruit_id"]], {"support"})
        validate_armies(b)

    def test_hidden_hires_do_not_change_own_ids_plan_or_meaningful_signature(self):
        s = game(fog=True)
        first = AISnapshot.from_state(s, 0)
        before = plan_ai_actions(first)
        signature = meaningful_signature(s, 0)
        for _ in range(10):
            add_recruit(s, "red", (10, 10), "cavalry", 3)
        second = AISnapshot.from_state(s, 0)
        after = plan_ai_actions(second)
        self.assertEqual(first.next_lot_id, second.next_lot_id)
        self.assertNotIn((10, 10), second.armies)
        self.assertEqual(before.commands, after.commands)
        self.assertEqual(before.rng_after, after.rng_after)
        self.assertEqual(meaningful_signature(s, 0), signature)
        self.assertTrue(all("armies" not in cell and "army" not in cell for cell in s.intel[0]["cells"].values()))

    def test_visible_composition_and_readiness_change_signature_but_lot_ids_do_not(self):
        s = game(fog=True)
        b = s.board
        b.set_owner(2, 2, "red")
        b.set_power(2, 2, 3)
        initial = meaningful_signature(s, 0)
        enemy = army_at(b, (2, 2))
        replace_traits(b, (2, 2), enemy, evolve_segments(enemy, xp_delta=3, shot_used=True))
        self.assertNotEqual(meaningful_signature(s, 0), initial)
        used_shot = meaningful_signature(s, 0)
        current = army_at(b, (2, 2))
        replace_traits(b, (2, 2), current, evolve_segments(current, shot_used=False))
        same_traits = meaningful_signature(s, 0)
        self.assertNotEqual(same_traits, used_shot)
        remove_troops(b, (2, 2), army_at(b, (2, 2)))
        new_ids = add_recruit(s, "red", (2, 2), count=3, provenance=False)
        replace_traits(b, (2, 2), new_ids, evolve_segments(new_ids, xp_delta=3, shot_used=False))
        self.assertEqual(meaningful_signature(s, 0), same_traits)
        self.assertIn((2, 2), view_for(s, 0).armies)
        self.assertNotIn((10, 10), view_for(s, 0).armies)

    def test_full_save_and_detached_copy_preserve_armies_allocators_usage_and_pending_refs(self):
        s = game()
        b = s.board
        born = add_recruit(s, 0, (1, 1), "archer", 4)
        replace_traits(b, (1, 1), born, evolve_segments(born, xp_delta=3, shot_used=True))
        mark_used(s, born, "shoot")
        refs = identity_refs(born)
        command = Action("shoot", 0, source=(1, 1), target=(10, 10), amount=4,
                         options={"composition": {"archer": 4}, "selection": refs})
        s.ai_memory[0] = {"pending_plan": {"actor": 0, "turn_number": 1, "accepted_revision": 0,
                          "status": "pending", "commands": [command_to_dict(command)], "cursor": 0}}
        view_for(s, 0)
        wire = dumps_game(s)
        out = loads_game(wire).state
        self.assertEqual(out.board.armies, b.armies)
        self.assertEqual(out.board.next_lot_ids, b.next_lot_ids)
        self.assertEqual(out.readiness_turns, s.readiness_turns)
        self.assertEqual(out.recruit_usage, s.recruit_usage)
        self.assertEqual(out.ai_memory, s.ai_memory)
        detached = snapshot_for_save(s)
        add_recruit(s, 0, (1, 1), count=1)
        self.assertEqual(dumps_game(detached), wire)

    def test_loader_rejects_power_mismatch_overlaps_unknown_type_and_future_allocator(self):
        from strategy.persistence import _pack
        for corrupt in (lambda s: s.board.armies[(1, 1)][0].update(count=99),
                        lambda s: s.board.armies[(1, 1)][0].update(type="dragon"),
                        lambda s: s.board.next_lot_ids.update({0: 1}),
                        lambda s: s.board.armies[(1, 1)].append(dict(s.board.armies[(1, 1)][0]))):
            s = game()
            corrupt(s)
            with self.assertRaises(SaveError):
                dumps_game(s)

    def test_legacy_missing_armies_migrates_counts_once_without_replaying_turn(self):
        s = game(rules=1)
        document = json.loads(dumps_game(s))
        document["board"].pop("armies")
        document["board"].pop("next_lot_ids")
        for name in ("recruit_usage", "readiness_turns", "xp_tokens"):
            document["extensions"].pop(name)
        out = loads_game(json.dumps(document)).state
        self.assertEqual(out.board.power, s.board.power)
        self.assertEqual(out.turn_number, 1)
        self.assertEqual(out.rng_ai.getstate(), s.rng_ai.getstate())
        self.assertEqual(out.factions[0].gold, s.factions[0].gold)
        self.assertTrue(all(item["type"] == "infantry" and item["xp"] == 0
                            for groups in out.board.armies.values() for item in groups))
        self.assertEqual(loads_game(dumps_game(out)).state.board.armies, out.board.armies)

    def test_global_identity_overlap_rejected_even_when_each_cell_power_matches(self):
        s = game()
        s.board.set_owner(1, 2, 0)
        s.board.set_power(1, 2, 3)
        s.board.armies[(1, 2)] = copy.deepcopy(s.board.armies[(1, 1)])
        self.assertEqual(count_troops(s.board.armies[(1, 2)]), s.board.power[1][2])
        self.assertEqual(count_troops(s.board.armies[(1, 1)]), s.board.power[1][1])
        with self.assertRaisesRegex(SaveError, "пересекаются"):
            dumps_game(s)

    def test_frozen_explicit_selection_accepts_saves_and_executes_exactly(self):
        from strategy.ai import _gameplay_settings, pending_commands
        from strategy.rules import Rules
        s = game()
        b = s.board
        remove_troops(b, (1, 1), army_at(b, (1, 1)))
        add_recruit(s, 0, (1, 1), "archer", 3)
        b.set_owner(1, 2, "red")
        b.set_power(1, 2, 5)
        frozen = view_for(s, 0).armies[(1, 1)]
        action = Action("shoot", 0, source=(1, 1), target=(1, 2), amount=3,
                        options={"selection": frozen, "composition": {"archer": 3}})
        plan = AIPlan(0, s.revision, (action,), s.rng_ai.getstate(), {}, 1,
                      _gameplay_settings(s.settings), s.turn_number)
        self.assertTrue(accept_plan(s, plan))
        out = loads_game(dumps_game(s)).state
        restored = pending_commands(out)[0]
        self.assertEqual(identity_refs(restored.options["selection"]), identity_refs(frozen))
        self.assertTrue(Rules().apply(s, action).ok)
        self.assertTrue(Rules().apply(out, restored).ok)
        self.assertEqual(out.board.armies, b.armies)
        self.assertEqual(out.board.power, b.power)
        self.assertEqual(out.events, s.events)

    def test_cold_and_dirty_forecasts_and_ai_snapshot_do_not_mutate_knowledge(self):
        from strategy.rules import Rules
        for warm in (False, True):
            s = game(fog=True)
            b = s.board
            b.set_owner(1, 2, "red")
            b.set_power(1, 2, 2)
            if warm:
                view_for(s, 0)
                add_recruit(s, "red", (1, 2), count=2)
            before, knowledge = physical(s), copy.deepcopy(s.intel)
            deltas = copy.deepcopy(b._intel_deltas)
            dirty = (set(b._supply_dirty), set(b._economy_dirty))
            result = Rules().forecast(s, Action("attack", 0, target=(1, 2), amount=2))
            self.assertTrue(result.ok, result.reason)
            snapshot = AISnapshot.from_state(s, 0)
            self.assertTrue(snapshot.armies)
            self.assertEqual(physical(s), before)
            self.assertEqual(s.intel, knowledge)
            self.assertEqual(b._intel_deltas, deltas)
            self.assertEqual((b._supply_dirty, b._economy_dirty), dirty)
        self.assertFalse(Rules().forecast(s, Action("attack", 0, source=(1, 1), target=(1, 2),
                               amount=1, options={"selection": 42})).ok)

    def test_zero_losses_are_pure_noops_and_malformed_selection_is_rejected(self):
        s = game()
        before = physical(s)
        deltas = copy.deepcopy(s.board._intel_deltas)
        self.assertEqual(apply_losses(s.board, (1, 1), 0), ())
        self.assertEqual(apply_losses(s.board, (1, 1), 0, participants=()), ())
        self.assertEqual(physical(s), before)
        self.assertEqual(s.board._intel_deltas, deltas)
        with self.assertRaises(SelectionError):
            resolve_troops(s.board, (1, 1), 42)
        with self.assertRaises(SelectionError):
            select_troops(s, 0, (1, 1), selection=())


if __name__ == "__main__":
    unittest.main()
