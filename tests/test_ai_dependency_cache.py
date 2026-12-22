"""Dependency invalidation and gameplay/work equivalence of planning-only caches."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch


from strategy import ai_cache


def load_candidate():
    return ai_cache


def position():
    board = SimpleNamespace(size=64, _intel_deltas=[], _intel_epoch=1,
                            power=[[1] * 64 for _ in range(64)])
    return SimpleNamespace(board=board, settings=SimpleNamespace(archer_range=2, artillery_range=3),
                           _knowledge_source=object(), _planning_only=True,
                           current_actor=0, capitals={0: (2, 2)})


class CacheContracts(unittest.TestCase):
    def setUp(self):
        self.module = load_candidate()
        self.state = position()
        self.calls = 0

    def calculate(self, state, actor, cell, ignore):
        self.calls += 1
        return state.board.power[cell[0]][cell[1]], cell == state.capitals.get(actor)

    def guard(self, cell=(2, 2)):
        cache = self.module.planning_cache(self.state)
        return cache.guard(self.state, 0, cell, None, self.calculate)

    def test_unrelated_remote_change_reuses_but_local_physical_change_recomputes(self):
        first = self.guard()
        self.assertEqual(self.guard(), first)
        self.state.board.power[50][50] += 1
        self.state.board._intel_deltas.append(("army", (50, 50), None, None))
        self.assertEqual(self.guard(), first)
        self.assertEqual(self.calls, 1)
        self.state.board.power[2][2] += 1
        self.state.board._intel_deltas.append(("army", (2, 2), None, None))
        self.assertEqual(self.guard(), (2, True))
        self.assertEqual(self.calls, 2)

    def test_capital_changes_invalidate_both_centers_without_grid_delta(self):
        self.guard((2, 2))
        self.guard((5, 5))
        self.state.capitals[0] = (5, 5)
        self.assertEqual(self.guard((2, 2)), (1, False))
        self.assertEqual(self.guard((5, 5)), (1, True))
        self.assertEqual(self.calls, 4)

    def test_clear_refill_same_length_and_list_replacement_reset(self):
        log = self.state.board._intel_deltas
        log.append(("army", (2, 2), None, None))
        self.guard()
        log.clear()
        self.state.board.power[2][2] = 4
        # Model mutators construct new event tuples; avoid Python's reuse of
        # identical literal tuple constants in this synthetic unit fixture.
        log.append(tuple(["army", (2, 2), None, None]))
        self.assertEqual(self.guard(), (4, True))
        self.state.board._intel_deltas = []
        self.state.board.power[2][2] = 6
        self.assertEqual(self.guard(), (6, True))
        self.assertEqual(self.calls, 3)

    def test_source_settings_model_epoch_reset_and_live_bypass(self):
        self.guard()
        self.state._knowledge_source = object()
        self.guard()
        self.state.settings = SimpleNamespace(archer_range=2, artillery_range=3)
        self.guard()
        self.state.board._intel_epoch += 1
        self.guard()
        self.assertEqual(self.calls, 4)
        self.state._planning_only = False
        self.assertIsNone(self.module.planning_cache(self.state))

    def test_reservation_change_without_army_change_refreshes_exact_packet(self):
        refs = []
        calls = []
        def packet(state, actor, cell):
            calls.append(1)
            return tuple((item["lot_id"], item["offset"], item["count"]) for item in refs)
        with patch("strategy.orders.reserved_troops", side_effect=lambda *a, **k: tuple(refs)):
            cache = self.module.planning_cache(self.state)
            self.assertEqual(cache.donor_packet(self.state, 0, (2, 2), packet), ())
            self.assertEqual(cache.donor_packet(self.state, 0, (2, 2), packet), ())
            refs.append(dict(lot_id=(0, 7), offset=1, count=2, type="archer"))
            expected = (((0, 7), 1, 2),)
            self.assertEqual(cache.donor_packet(self.state, 0, (2, 2), packet), expected)
            refs.clear()
            self.assertEqual(cache.donor_packet(self.state, 0, (2, 2), packet), ())
            self.assertEqual(len(calls), 3)

    def test_guard_cache_overwrites_versions_instead_of_retaining_history(self):
        for value in range(25):
            self.state.board.power[2][2] = value
            self.state.board._intel_deltas.append(("army", (2, 2), None, None))
            self.assertEqual(self.guard(), (value, True))
        cache = self.module.planning_cache(self.state)
        self.assertEqual(len(cache.guards), 1)
        self.assertLessEqual(len(cache.centers), self.state.board.size ** 2)



from contextlib import ExitStack
from dataclasses import replace
import gc
import unittest
import weakref
from unittest.mock import patch

from strategy import ai, ai_yellow
from strategy.ai_cache import planning_cache
from strategy.ai_turn import AITurn, run_ai_turn
from strategy.armies import army_at, evolve_segments, replace_traits
from strategy.persistence import dumps_game, loads_game, snapshot_for_save
from strategy.settings import MOUNTAIN
from strategy.rules import Rules
from strategy.orders import OrdersEngine
from test_yellow_ai_strategy import BOT, ENEMY, tactical, set_groups


def mixed_position(fog=False):
    state = tactical(owned={(3, 1): 5, (3, 2): 2, (3, 3): 5}, gold=10,
        enemies={(3, 4): 5, (5, 3): 4, (14, 14): 3}, fog=fog,
        buildings={(3, 1): "barracks", (3, 4): "fort"})
    set_groups(state, (3, 3), ("infantry", 3, 2, False, False),
               ("archer", 2, 3, True, False))
    set_groups(state, (3, 4), ("infantry", 1, 0, False, False),
               ("cavalry", 4, 3, False, True))
    set_groups(state, (5, 3), ("artillery", 4, 0, True, False))
    return state


def collect_plan(snapshot, *, mode="cached", limit=50000, normalizer=None):
    original = ai._simulation_steps

    def prepared(snapshot, budget):
        state = yield from original(snapshot, budget)
        if state is not None and mode == "uncached":
            state.board._planning_only = False
        if state is not None and normalizer is not None:
            planning_cache(state).normalizer = normalizer
        if state is not None and mode == "warm":
            cache = planning_cache(state)
            for cell in sorted(state.board.territories[snapshot.actor]):
                ai_yellow._guard(state, snapshot.actor, cell)
                for target in state.board.neighbors(*cell):
                    ai_yellow._guard(state, snapshot.actor, cell, target)
                cache.donor_packet(state, snapshot.actor, cell, ai_yellow._donor_packet_uncached)
        return state

    with ExitStack() as stack:
        if mode == "uncached":
            stack.enter_context(patch.object(ai_yellow, "planning_cache", return_value=None))
        if mode in {"warm", "uncached"} or normalizer is not None:
            stack.enter_context(patch.object(ai, "_simulation_steps", prepared))
        progress = ai.PlannerProgress()
        iterator = ai.iter_ai_plan(snapshot, progress=progress, work_limit=limit)
        ledger = []
        while True:
            try:
                next(iterator)
                ledger.append(progress.work_done)
            except StopIteration as result:
                ledger.append(progress.work_done)
                return result.value, ledger


class CacheGameplayContracts(unittest.TestCase):
    def test_mixed_plan_cold_warm_and_uncached_match_commands_rng_memory_and_every_work_yield(self):
        snapshot = ai.AISnapshot.from_state(mixed_position())
        for limit in (9, 120, 50000):
            with self.subTest(limit=limit):
                expected = collect_plan(snapshot, mode="uncached", limit=limit)
                self.assertEqual(collect_plan(snapshot, limit=limit), expected)
                self.assertEqual(collect_plan(snapshot, mode="warm", limit=limit), expected)

    def test_real_guard_matches_shared_uncached_forecast_after_traits_building_and_los_changes(self):
        state = ai._simulation(ai.AISnapshot.from_state(mixed_position()))
        cell = (3, 3)

        def verify():
            self.assertEqual(ai_yellow._guard(state, BOT, cell),
                             ai_yellow._guard_uncached(state, BOT, cell))

        verify()
        groups = army_at(state.board, cell)
        replace_traits(state.board, cell, groups, evolve_segments(groups, xp_delta=1))
        verify()
        state.set_building(cell, "fort")
        verify()
        state.board.set_terrain(4, 3, MOUNTAIN)
        verify()
        groups = army_at(state.board, (3, 4))
        replace_traits(state.board, (3, 4), groups,
                       evolve_segments(groups, charge_used=False, shot_used=False))
        verify()

    def test_hidden_enemy_composition_xp_and_readiness_do_not_change_plan(self):
        state = mixed_position(fog=True)
        before = ai.AISnapshot.from_state(state)
        set_groups(state, (14, 14), ("artillery", 50, 3, False, True),
                   ("cavalry", 20, 2, True, False))
        after = ai.AISnapshot.from_state(state)
        self.assertEqual(collect_plan(before), collect_plan(after))

    def test_display_speed_changes_neither_commands_rng_nor_work(self):
        state = mixed_position()
        normal = ai.AISnapshot.from_state(state)
        state.settings = state.board.settings = replace(state.settings, display_speed="fast", sound_enabled=False)
        fast = ai.AISnapshot.from_state(state)
        self.assertEqual(collect_plan(normal), collect_plan(fast))

    def test_parked_planner_snapshot_keeps_same_live_iterator_and_budget(self):
        state = mixed_position()
        reference = snapshot_for_save(state)

        def run(position, save_at=None):
            controller = AITurn(position)
            generator = controller.start_planning()
            count, ledgers = 0, []
            while True:
                try:
                    next(generator)
                    count += 1
                    ledgers.append((controller.context["spent"], controller.context["remaining"]))
                    if count == save_at:
                        rng = position.rng_ai.getstate()
                        saved = loads_game(dumps_game(snapshot_for_save(position))).state
                        self.assertEqual(saved.ai_memory, position.ai_memory)
                        self.assertEqual(saved.rng_ai.getstate(), rng)
                        self.assertEqual(controller.context["remaining"], ledgers[-1][1])
                except StopIteration as result:
                    return result.value, ledgers

        self.assertEqual(run(state, save_at=8), run(reference))

    def test_load_discard_keeps_spent_work_and_replans_only_remaining(self):
        state = mixed_position()
        controller = AITurn(state)
        generator = controller.start_planning()
        for _ in range(8):
            next(generator)
        context = dict(controller.context)
        original_rng = state.rng_ai.getstate()
        saved = loads_game(dumps_game(snapshot_for_save(state))).state
        resumed = AITurn(saved)
        self.assertEqual(resumed.context, controller.context)
        self.assertEqual(saved.rng_ai.getstate(), original_rng)
        generator.discard("test checkpoint")
        self.assertEqual(controller.context["spent"], context["spent"])
        retry = resumed.start_planning()
        next(retry)
        self.assertLess(resumed.context["remaining"], context["remaining"])
        retry.discard("test complete")

    def test_attack_forecast_support_reservation_and_control_changes_invalidate(self):
        original = tactical(owned={(3, 3): 8, (2, 4): 2, (2, 5): 1, (4, 4): 2},
            enemies={(3, 4): 5, (14, 14): 3}, gold=0)
        state = ai._simulation(ai.AISnapshot.from_state(original))
        rules = Rules(state.settings)
        arguments = state, rules, BOT, (3, 3), (3, 4)
        with patch.object(ai_yellow, "_attack_uncached", wraps=ai_yellow._attack_uncached) as raw:
            first = ai_yellow._attack(*arguments)
            self.assertEqual(first[1].combat.flank_percent, 25)
            self.assertEqual(ai_yellow._attack(*arguments), first)
            self.assertEqual(raw.call_count, 1)
            self.assertTrue(OrdersEngine(state).queue_route(BOT, (2, 4), (2, 5), 1))
            second = ai_yellow._attack(*arguments)
            self.assertEqual(second[1].combat.flank_percent, 0)
            self.assertEqual(second, ai_yellow._attack_uncached(*arguments))
            state.phase = "handoff"
            self.assertIsNone(ai_yellow._attack(*arguments)[1])
            state.phase = "bot"
            state.turn_phases[BOT]["completed"] = []
            self.assertIsNone(ai_yellow._attack(*arguments)[1])

    def test_planning_army_read_cache_detects_direct_traits_and_noncanonical_records(self):
        state = ai._simulation(ai.AISnapshot.from_state(mixed_position()))
        cell = (3, 3)
        first = army_at(state.board, cell)
        self.assertIs(army_at(state.board, cell), first)
        with self.assertRaises(TypeError):
            first[0]["xp"] = 3
        state.board.armies[cell][0]["xp"] = 3
        self.assertEqual(army_at(state.board, cell)[0]["xp"], 3)
        state.board.armies[cell][0]["xp"] = False
        self.assertIs(army_at(state.board, cell)[0]["xp"], False)
        state.board.armies[cell][0]["extra"] = {"test": 1}
        self.assertEqual(army_at(state.board, cell)[0]["extra"]["test"], 1)
        state.board.armies[cell][0]["extra"]["test"] = 2
        self.assertEqual(army_at(state.board, cell)[0]["extra"]["test"], 2)

    def test_live_army_reads_keep_original_uncached_behavior(self):
        state = mixed_position()
        first, second = army_at(state.board, (3, 3)), army_at(state.board, (3, 3))
        self.assertEqual(first, second)
        self.assertIsNot(first, second)
        self.assertNotIn("_planning_army_reads", state.board.__dict__)

    def test_cache_does_not_keep_its_old_planning_state_alive(self):
        state = ai._simulation(ai.AISnapshot.from_state(mixed_position()))
        cache = planning_cache(state)
        ai_yellow._guard(state, BOT, (3, 3))
        reference = weakref.ref(state)
        del state
        gc.collect()
        self.assertIsNone(reference())
        self.assertTrue(cache.guards)


from types import MappingProxyType
from strategy import armies as compact_module
from strategy.armies import compact, _canonical_read_signature, SelectionError


def memo_cohort(actor=0, sequence=7, offset=0, **changes):
    return dict(lot_id=(actor, sequence), offset=offset, count=1, type="infantry",
                xp=0, shot_used=False, charge_used=False, recruit_id=None, **changes)


class CompactMemoContracts(unittest.TestCase):
    def setUp(self):
        self.memo = compact_module.CompactMemo(entries=4, cohorts=12)

    def normalize(self, groups):
        return self.memo.normalize(groups, compact, _canonical_read_signature)

    def test_entire_plan_with_warmed_or_tiny_evicted_memo_has_identical_work_and_rng(self):
        snapshot = ai.AISnapshot.from_state(mixed_position())
        for limit in (9, 120, 50000):
            with self.subTest(limit=limit):
                memo = compact_module.CompactMemo()
                cold = collect_plan(snapshot, limit=limit, normalizer=memo)
                self.assertEqual(collect_plan(snapshot, limit=limit, normalizer=memo), cold)
                tiny = compact_module.CompactMemo(entries=1, cohorts=2)
                self.assertEqual(collect_plan(snapshot, limit=limit, normalizer=tiny), cold)

    def test_return_mutations_do_not_change_cached_physical_cohorts(self):
        groups = [memo_cohort(), memo_cohort(offset=1)]
        expected = compact(groups)
        first = self.normalize(groups)
        first[0]["count"] = 999
        second = self.normalize(groups)
        self.assertEqual(second, expected)
        second.clear()
        self.assertEqual(self.normalize(groups), expected)
        self.assertEqual(self.memo.hits, 2)

    def test_typed_values_never_mask_errors_after_an_equal_python_value_was_warmed(self):
        original = [memo_cohort()]
        self.normalize(original)
        for field, value in (("count", True), ("xp", False), ("shot_used", 0),
                             ("charge_used", 0), ("lot_id", (False, 7)),
                             ("recruit_id", (False, 7))):
            groups = [dict(original[0], **{field: value})]
            with self.subTest(field=field), self.assertRaises(SelectionError) as direct:
                compact(groups)
            with self.assertRaises(type(direct.exception)) as cached:
                self.normalize(groups)
            self.assertEqual(str(cached.exception), str(direct.exception))
        self.assertEqual(self.normalize([memo_cohort(actor="0")]), compact([memo_cohort(actor="0")]))
        self.assertNotEqual(self.normalize([memo_cohort(actor="0")]), self.normalize(original))

    def test_fallbacks_and_invalid_ranges_keep_the_original_contract(self):
        frozen = [MappingProxyType(memo_cohort())]
        self.assertEqual(self.normalize(frozen), compact(frozen))
        for groups in ([dict(memo_cohort(), extra=1)], [memo_cohort(), memo_cohort()],
                       [dict(memo_cohort(), count=0)], [dict(memo_cohort(), type="unknown")]):
            with self.assertRaises(SelectionError) as direct:
                compact(groups)
            with self.assertRaises(type(direct.exception)) as cached:
                self.normalize(groups)
            self.assertEqual(str(cached.exception), str(direct.exception))

    def test_entry_and_cohort_limits_are_both_enforced_without_losing_units(self):
        for sequence in range(1, 50):
            groups = [memo_cohort(sequence=sequence), memo_cohort(sequence=sequence, offset=1)]
            self.assertEqual(self.normalize(groups), compact(groups))
            self.assertLessEqual(len(self.memo.values), 4)
            self.assertLessEqual(self.memo.retained_cohorts, 12)
        large = [memo_cohort(sequence=100 + index) for index in range(20)]
        self.assertEqual(self.normalize(large), compact(large))
        self.assertLessEqual(self.memo.retained_cohorts, 12)

    def test_scope_is_reset_before_every_yield_close_and_failure(self):
        seen = []
        def algorithm():
            try:
                seen.append(compact_module._PLANNING_NORMALIZER.get())
                yield 7
                seen.append(compact_module._PLANNING_NORMALIZER.get())
                raise ValueError("planned test failure")
            finally:
                seen.append("closed")
        iterator = compact_module.iterate_with_normalization(algorithm(), self.memo)
        self.assertEqual(next(iterator), 7)
        self.assertIsNone(compact_module._PLANNING_NORMALIZER.get())
        with self.assertRaisesRegex(ValueError, "planned test failure"):
            next(iterator)
        self.assertIsNone(compact_module._PLANNING_NORMALIZER.get())
        self.assertEqual(seen, [self.memo, self.memo, "closed"])
        iterator = compact_module.iterate_with_normalization(algorithm(), self.memo)
        next(iterator)
        iterator.close()
        self.assertIsNone(compact_module._PLANNING_NORMALIZER.get())


if __name__ == "__main__":
    unittest.main()
