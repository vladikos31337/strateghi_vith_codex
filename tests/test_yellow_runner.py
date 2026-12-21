"""Diagnostic presets/metrics are explicit and cannot silently mix rulesets."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from strategy import ai, ai_turn, configuration, intel, model, rules, settings
from strategy.orders import prepare_logistics
from strategy.rules import Action, Rules
from test_yellow_combat import A, battle, set_army
from test_yellow_ai_strategy import tactical
from tools import yellow_ai_behavior as runner
from tools.yellow_fixtures import build_rich_yellow


API = SimpleNamespace(ai=ai, ai_turn=ai_turn, configuration=configuration, intel=intel, model=model, rules=rules, settings=settings)


class DiagnosticPresetTests(unittest.TestCase):
    def test_passive_timing_delegates_preserve_world_rng_commands_and_restore_methods(self):
        direct, observed = tactical(gold=6, fog=True), tactical(gold=6, fog=True)
        runner.ContactTracker(API, direct)
        tracker = runner.ContactTracker(API, observed)
        original = ai_turn.AITurn.accept
        expected = ai_turn.run_ai_turn(direct, end_turn=True)
        measured = runner.execute_domain_turn(API, observed, tracker)
        self.assertIs(ai_turn.AITurn.accept, original)
        self.assertEqual(runner.full_game_signature(direct), runner.full_game_signature(observed))
        self.assertEqual((measured["work"], measured["attempted_commands"]),
                         (expected.work_spent, len(expected.commands)))
        self.assertIsNotNone(measured["first_plan_accepted_seconds"])
        self.assertLessEqual(measured["first_plan_accepted_seconds"], measured["first_planned_command_seconds"])
        self.assertLessEqual(measured["first_planned_command_seconds"], measured["whole_turn_seconds"])
        self.assertLessEqual(measured["max_generator_slice_seconds"], measured["whole_turn_seconds"])

    def test_explicit_legacy_ignores_current_default_rule_two_and_yellow_uses_fresh_factory(self):
        args = SimpleNamespace(preset="legacy", factions=2, seeds=list(runner.DEFAULT_SEEDS), work_budget=12345)
        old = runner.campaign_state(API, 64, 101, args)
        self.assertEqual((old.settings.rules_version, old.settings.start_mode, old.settings.placement_mode), (1, "single", "legacy"))
        self.assertEqual((old.settings.capture_cost, old.settings.recruit_cost, old.settings.plain_income, old.settings.mine_income), (3, 2, 1, 3))
        self.assertFalse(old.settings.supply_enabled or old.settings.upkeep_enabled)
        self.assertEqual((old.settings.forest_density, old.settings.swamp_density, old.settings.river_density), (0, 0, 0))
        self.assertTrue(all(faction.personality == "balanced" for faction in old.factions.values()))
        args.preset = "yellow"
        modern = runner.campaign_state(API, 64, 101, args)
        fresh = configuration.NewGameConfig(map_size=64, seed=101, display_speed="fast", sound_enabled=False).settings()
        self.assertEqual((modern.settings.rules_version, modern.settings.start_mode, modern.settings.placement_mode),
                         (fresh.rules_version, "district", "close"))
        self.assertTrue(modern.settings.supply_enabled and modern.settings.upkeep_enabled)
        self.assertEqual(modern.settings.ai_work_budget, 12345)
        self.assertEqual([faction.personality for faction in modern.factions.values()], ["aggressor", "economist"])
        self.assertTrue(all(faction.controller == "bot" for faction in modern.factions.values()))

    def test_actual_refund_and_shot_metrics_and_event_turn_survive_transition(self):
        state = battle(target=(3, 5))
        set_army(state, A, ("infantry", 1, 0, False, False), ("artillery", 2, 0, False, False))
        tracker = runner.ContactTracker(API, state)
        start = len(state.events)
        self.assertTrue(Rules().apply(state, Action("recruit", 0, target=A)).ok)
        self.assertTrue(Rules().apply(state, Action("undo_recruit", 0)).ok)
        self.assertTrue(Rules().apply(state, Action("shoot", 0, A, (3, 5))).ok)
        self.assertTrue(Rules().end_turn(state).ok)
        events = state.events[start:]
        result = runner.summarize_events(events, 0)
        self.assertEqual((result["gold_spent_actions"], result["gold_refunds"], result["gold_rewards"]), (2, 2, 0))
        self.assertEqual((result["shots"], result["damaging_shots"]), (1, 1))
        tracker.consume(state, events, "after_transition")
        self.assertEqual((tracker.battle["kind"], tracker.battle["global_turn"], tracker.battle["current_actor"]), ("shoot", 1, 0))
        self.assertEqual(tracker.effective_battle, tracker.battle)

    def test_changed_yellow_rules_are_never_accepted_as_exact_old_fixed_causal_pairs(self):
        with TemporaryDirectory() as folder:
            old, new, output = (Path(folder) / name for name in ("old.json", "yellow.json", "pair.json"))
            old.write_text(json.dumps({"preset": "legacy"}), encoding="utf-8")
            new.write_text(json.dumps({"preset": "yellow"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                runner.compare_reports(old, new, output)
            self.assertFalse(output.exists())


class SharedRichFixtureTests(unittest.TestCase):
    def test_small_rich_world_is_deterministic_connected_and_contains_actual_dispatch(self):
        first, meta = build_rich_yellow(size=64, faction_count=2, seed="qa-repeat", full_memory=False)
        second, other = build_rich_yellow(size=64, faction_count=2, seed="qa-repeat", full_memory=False)
        self.assertEqual((meta["world_sha256"], meta["world_rng_sha256"], meta["ai_rng_sha256"]),
                         (other["world_sha256"], other["world_rng_sha256"], other["ai_rng_sha256"]))
        self.assertEqual((first.turn_number, first.round_number), (21, 11))
        self.assertTrue(first.settings.fog_enabled and first.settings.supply_enabled and first.settings.upkeep_enabled)
        self.assertFalse(first.stats["history_complete"])
        for actor in first.turn_order:
            self.assertEqual(first.supplied_cells(actor), frozenset(first.board.territories[actor]))
            self.assertEqual(meta["factions"][first.turn_order.index(actor)]["buildings"],
                             {"fort": 1, "barracks": 1, "tower": 1, "market": 1})
        prepared = prepare_logistics(first, first.current_actor)
        self.assertTrue(any(entry["amount"] > 0 for entry in prepared["entries"]))
        for r in range(first.board.size):
            for c in range(first.board.size):
                if not first.board.is_passable((r, c)):
                    self.assertIsNone(first.board.owner[r][c])
                    self.assertEqual(first.board.power[r][c], 0)
        self.assertTrue(all(record["used"] for record in first.ruins.values()))
        self.assertEqual(first.board.armies, second.board.armies)


if __name__ == "__main__":
    unittest.main()
