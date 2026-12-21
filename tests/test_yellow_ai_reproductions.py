"""Exact old-rules A/B/C fixtures, immutable baseline report and AFTER targets.

The two active-AI assertions intentionally expose baseline defects until stage2.
This module never opens Tk, touches real saves, or changes the application code.
"""
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import random
import sys
import unittest

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from strategy import ai
from strategy.intel import VISIBLE, view_for
from strategy.model import BoardModel, Faction, GameState
from strategy.orders import OrdersEngine
from strategy.rules import Action, Rules
from strategy.settings import GameSettings

BASELINE_COMMIT = "ea18e62bb70f779c3797fa72aa93dbd663c56dc3"


def build_position(size, gold, profile, own, enemies, *, fog=False, pillage_loot=0):
    settings = GameSettings(
        map_size=size, seed=17, initial_gold=gold, mountain_density=0,
        mine_density=0, ruin_density=0, fog_enabled=fog, base_vision_radius=2,
        ai_work_budget=50000, pillage_loot=pillage_loot, rules_version=1,
        supply_enabled=False, isolation_attrition=False,
        forest_density=0, swamp_density=0, river_density=0)
    board = BoardModel(settings=settings, faction_ids=("bot", "enemy"))
    board.starts = {"bot": next(iter(own)), "enemy": next(iter(enemies))}
    for actor, cells in (("bot", own), ("enemy", enemies)):
        for cell, power in cells.items():
            board.set_owner(*cell, actor)
            board.set_power(*cell, power)
    state = GameState(
        board, factions=[Faction("bot", "Bot", "bot", gold, "tactician", profile),
                         Faction("enemy", "Enemy", "bot", 0, "tactician", "balanced")],
        rng_ai=random.Random(17))
    view_for(state, "bot")
    return state


def repro_a(profile="balanced"):
    return build_position(16, 7, profile, {(0, 0): 3}, {(15, 15): 3})


def repro_b():
    return build_position(32, 90, "economist", {(3, 3): 3}, {(31, 31): 3}, fog=True)


def repro_c():
    return build_position(12, 0, "aggressor", {(3, 1): 3, (3, 2): 3, (3, 3): 3},
                          {(3, 4): 5, (11, 11): 3})


def outcome(state):
    view = view_for(state, "bot")
    return {
        "territories": state.board.count_cells("bot"), "gold": state.factions["bot"].gold,
        "troops": sum(state.board.power[r][c] for r, c in state.board.territories["bot"]),
        "garrisons": [[r, c, state.board.power[r][c]] for r, c in sorted(state.board.territories["bot"])],
        "visible_cells": sum(status == VISIBLE for row in view.visibility for status in row),
        "turn_number": state.turn_number, "round_number": state.round_number,
        "phase": state.phase, "winner": state.winner,
    }


def execute_accepted_batch(state, plan):
    if not ai.accept_plan(state, plan):
        raise AssertionError("Current plan was rejected.")
    failures = []
    for command in ai.pending_commands(state):
        result = ai.execute_command(state, command)
        ai.advance_pending(state)
        if not result.ok:
            failures.append(result.reason)
        for step in OrdersEngine(state).drain():
            if not step.ok:
                failures.append(step.reason)
    return failures


def batch_report(state):
    before = outcome(state)
    plan = ai.plan_ai_actions(state)
    failures = execute_accepted_batch(state, plan)
    return {
        "before": before, "work": plan.work_done,
        "commands": [ai.command_to_dict(command) for command in plan.commands],
        "command_kinds": dict(Counter(command.kind for command in plan.commands)),
        "failures": failures, "after": outcome(state),
    }


def baseline_report():
    result = {
        "baseline_commit": BASELINE_COMMIT, "rules": "saved GREEN rules; no new YELLOW mechanics",
        "rng_seed": 17, "prices": {"capture": 3, "recruit": 2}, "cases": {},
        "core_sha256": hashlib.sha256(Path(ai.__file__).read_bytes()).hexdigest(),
    }
    result["cases"]["A"] = {profile: batch_report(repro_a(profile))
                              for profile in ("balanced", "aggressor", "defender", "economist")}
    state = repro_b()
    result["cases"]["B"] = {"first_batch": batch_report(state),
                            "second_fresh_snapshot_without_end_turn": batch_report(state)}
    state = repro_c()
    result["cases"]["C"] = {"batch": batch_report(state)}
    engine = OrdersEngine(state)
    for source in ((3, 1), (3, 2)):
        issued = engine.issue("bot", source, (3, 3), 2)
        if not issued.ok:
            raise AssertionError(issued.reason)
        engine.drain()
    battle = Rules().apply(state, Action("attack", "bot", source=(3, 3), target=(3, 4)))
    result["cases"]["C"]["legal_shared_rules_witness"] = {
        "route_amounts": [2, 2], "ok": battle.ok, "captured": battle.combat.captured,
        "attack_committed": battle.combat.committed, "after": outcome(state)}
    result["reasons"] = {
        "A": "Unthreatened plain frontier desired3 makes recruitment outrank expansion for three profiles.",
        "B": "Planning copy masks unknown cells; execution reveals more, but old UI finishes accepted queue without replanning.",
        "C": "Every neutral frontier is treated as mandatory guard3; all three infantry stacks have zero AI donor surplus.",
    }
    return result


def write_baseline(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Never overwrite the old observations after an AI fix.
    report = baseline_report()
    with path.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)


class ActiveOldRulesTargets(unittest.TestCase):
    def test_exact_reproductions_pin_saved_green_rules_and_disabled_yellow_systems(self):
        for state in (repro_a(), repro_b(), repro_c()):
            self.assertEqual(state.settings.rules_version, 1)
            self.assertFalse(state.settings.supply_enabled)
            self.assertFalse(state.settings.isolation_attrition)
            self.assertFalse(getattr(state.settings, "upkeep_enabled", False))
            self.assertEqual((state.settings.forest_density, state.settings.swamp_density,
                              state.settings.river_density, state.settings.ruin_density), (0, 0, 0, 0))

    def test_A_balanced_and_aggressor_choose_two_safe_captures_before_unthreatened_recruits(self):
        for profile in ("balanced", "aggressor"):
            with self.subTest(profile=profile):
                state = repro_a(profile)
                plan = ai.plan_ai_actions(state)
                self.assertEqual(execute_accepted_batch(state, plan), [])
                self.assertGreaterEqual(state.board.count_cells("bot"), 3)
                purchases = [command.kind for command in plan.commands if command.kind in {"capture", "recruit"}]
                self.assertEqual(purchases[:2], ["capture", "capture"])

    def test_B_fresh_knowledge_reveals_real_same_turn_progress_without_extra_income(self):
        # This first establishes the stale-snapshot diagnosis independently of
        # the production whole-turn driver, whose continuation API is stage2.
        state = repro_b()
        first = ai.plan_ai_actions(state)
        self.assertEqual(execute_accepted_batch(state, first), [])
        before = outcome(state)
        second = ai.plan_ai_actions(ai.AISnapshot.from_state(state))
        self.assertEqual(execute_accepted_batch(state, second), [])
        self.assertEqual(state.turn_number, 1)
        self.assertEqual(state.round_number, 1)
        self.assertGreater(state.board.count_cells("bot"), before["territories"])
        self.assertLess(state.factions["bot"].gold, before["gold"])
        self.assertEqual(len([event for event in state.events if event.kind == "turn"]), 0)

    def test_C_aggressor_concentrates_existing_infantry_then_captures_known_enemy(self):
        state = repro_c()
        plan = ai.plan_ai_actions(state)
        self.assertEqual(execute_accepted_batch(state, plan), [])
        self.assertEqual(state.board.owner[3][4], "bot")
        self.assertEqual(state.factions["bot"].gold, 0)
        self.assertTrue(all(state.board.power[r][c] >= 1 for r, c in state.board.territories["bot"]))

    def test_C_default_green_pillage_reward_is_real_income_not_free_planner_money(self):
        state = build_position(12, 0, "aggressor", {(3, 1): 3, (3, 2): 3, (3, 3): 3},
                               {(3, 4): 5, (11, 11): 3}, pillage_loot=5)
        plan = ai.plan_ai_actions(state)
        self.assertEqual(execute_accepted_batch(state, plan), [])
        self.assertEqual(state.board.owner[3][4], "bot")
        rewards = [event for event in state.events if event.kind == "reward"
                   and event.payload.get("reward_kind") == "pillage"]
        self.assertEqual(len(rewards), 1)
        self.assertEqual(rewards[0].payload["gold_after"] - rewards[0].payload["gold_before"], 5)
        self.assertFalse(any(command.kind == "recruit" for command in plan.commands))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.archive:
        write_baseline(args.archive)
    else:
        print(json.dumps(baseline_report(), ensure_ascii=False, indent=2))
