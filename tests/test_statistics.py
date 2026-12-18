"""Real completed-turn statistics, combat losses and atomic result records."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from strategy.model import BoardModel, Faction, GameState
from strategy.orders import OrdersEngine
from strategy.persistence import SaveError, dumps_game, loads_game
from strategy.records import RecordError, RecordManager
from strategy.rules import Action, Rules
from strategy.settings import GameSettings, MINE
from strategy.statistics import (
    current_stats, ended_results, ensure_stats, finalize_game, history_for,
    record_combat, record_completed_turn, result_category,
)


def new_state(*, humans=1, mode="single"):
    settings = GameSettings(map_size=8, seed="statistics", mountain_density=0,
                            mine_density=0, ruin_density=0, fog_enabled=True, start_mode=mode)
    return GameState.new_game(settings, [Faction(0, "One", "human", 30),
                                         Faction("0", "Two", "human" if humans == 2 else "bot",
                                                 30, "tactician", "aggressor")])


def completed_state():
    state = new_state()
    state.board.set_owner(0, 1, "0")
    state.board.set_power(0, 1, 2)
    for r, c in tuple(state.board.territories["0"]):
        if (r, c) != (0, 1):
            state.board.set_owner(r, c, 0)
    state.board.set_power(0, 0, 8)
    result = Rules().apply(state, Action("attack", 0, source=(0, 0), target=(0, 1)))
    assert result.ok
    return state


class StatisticsTests(unittest.TestCase):
    def test_initial_snapshots_are_real_and_new_games_have_distinct_saved_ids_without_rng_changes(self):
        for mode, territories, troops in (("single", 1, 3), ("district", 4, 6)):
            state = new_state(mode=mode)
            for actor in (0, "0"):
                history = history_for(state, actor)
                self.assertEqual(len(history), 1)
                self.assertEqual((history[0]["territories"], history[0]["income"], history[0]["troops"]),
                                 (territories, territories, troops))
                self.assertEqual(history[0]["combat_losses"], 0)
            repeated = new_state(mode=mode)
            self.assertNotEqual(state.stats["game_id"], repeated.stats["game_id"])
            self.assertEqual(state.rng_ai.getstate(), repeated.rng_ai.getstate())
            self.assertEqual(state.board.rng.getstate(), repeated.board.rng.getstate())
            self.assertEqual(loads_game(dumps_game(state)).state.stats, state.stats)

    def test_completed_turn_snapshot_is_outgoing_and_not_duplicated_by_reload(self):
        state = new_state()
        rules = Rules()
        rules.apply(state, Action("capture", 0, target=(0, 1)))
        rules.apply(state, Action("recruit", 0, target=(0, 0)))
        self.assertTrue(rules.end_turn(state))
        frame = history_for(state, 0)[-1]
        self.assertEqual((frame["kind"], frame["turn"], frame["actor"]), ("turn", 1, 0))
        self.assertEqual((frame["territories"], frame["income"], frame["troops"]), (2, 2, 5))
        self.assertEqual(state.current_actor, "0")
        before = copy.deepcopy(state.stats)
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(loaded.stats, before)
        self.assertTrue(rules.end_turn(loaded))
        self.assertEqual(len(history_for(loaded, 0)), 2)
        self.assertEqual(len(history_for(loaded, "0")), 2)
        self.assertEqual(history_for(loaded, "0")[-1]["turn"], 2)

    def test_record_completed_turn_same_global_token_is_idempotent(self):
        state = new_state()
        self.assertTrue(record_completed_turn(state))
        self.assertFalse(record_completed_turn(state))
        self.assertEqual(len(history_for(state, 0)), 2)

    def test_tied_attack_counts_actual_losses_and_keeps_defender_minimum_one(self):
        state = new_state()
        state.board.set_owner(0, 1, "0")
        state.board.set_power(0, 1, 3)
        state.board.set_power(0, 0, 4)
        result = Rules().apply(state, Action("attack", 0, source=(0, 0), target=(0, 1)))
        self.assertTrue(result)
        self.assertFalse(result.combat.captured)
        self.assertEqual((state.stats["losses"][0], state.stats["losses"]["0"]), (3, 2))
        self.assertEqual((state.board.power[0][0], state.board.power[0][1]), (1, 1))
        token = state.stats["last_combat_event"]
        self.assertFalse(record_combat(state, 0, "0", result.combat, event_token=token))
        self.assertEqual(state.stats["losses"], {0: 3, "0": 2})

    def test_ruin_reinforcements_recruits_and_routes_are_not_combat_losses(self):
        state = new_state()
        state.ruins[(0, 1)] = dict(kind="reinforcement", amount=state.settings.ruin_reinforcements,
                                  center=None, radius=0, used=False)
        state.mark_object_changed((0, 1))
        rules = Rules()
        self.assertTrue(rules.apply(state, Action("capture", 0, target=(0, 1))))
        self.assertTrue(rules.apply(state, Action("recruit", 0, target=(0, 0))))
        engine = OrdersEngine(state)
        self.assertTrue(engine.issue(0, (0, 0), (0, 1), 2))
        engine.drain()
        self.assertEqual(state.stats["losses"], {0: 0, "0": 0})
        self.assertEqual(current_stats(state, 0)["troops"], 7)

    def test_live_foreign_history_is_hidden_and_current_income_is_effective(self):
        state = new_state()
        state.board.terrain[0][0] = MINE
        state.board.rebuild_statistics()
        state.set_pillage((0, 0), 3)
        self.assertEqual(current_stats(state, 0)["income"], 0)
        self.assertEqual(history_for(state, 0, "0"), ())
        self.assertEqual(history_for(state, "unknown"), ())
        self.assertIsNone(ended_results(state))
        with self.assertRaises(TypeError):
            history_for(state, 0)[0]["troops"] = 999

    def test_invalid_viewer_types_cannot_alias_private_integer_faction_zero(self):
        state = new_state()
        from strategy.intel import view_for
        for value in (False, True, 0.0, [], {}):
            with self.subTest(value=value):
                self.assertEqual(history_for(state, value), ())
                self.assertEqual(history_for(state, 0, value), ())
                with self.assertRaises(ValueError):
                    current_stats(state, value)
                with self.assertRaises(ValueError):
                    view_for(state, value)

    def test_main_winner_zero_finalizes_real_all_faction_frames_only_once(self):
        state = completed_state()
        self.assertEqual(state.winner, 0)
        self.assertEqual(state.phase, "finished")
        first = finalize_game(state)
        frames = {actor: len(history) for actor, history in state.stats["history"].items()}
        second = finalize_game(state)
        self.assertEqual(first, second)
        self.assertEqual({actor: len(history) for actor, history in state.stats["history"].items()}, frames)
        self.assertEqual(first["winner"], 0)
        self.assertEqual(first["results"][0]["kind"], "end")
        self.assertEqual(first["results"][1]["territories"], 0)
        self.assertTrue(history_for(state, 0, "0"))
        self.assertIn("0", ended_results(state)["history"])
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual(loaded.stats, state.stats)

    def test_old_saves_have_one_current_baseline_and_unknown_past_losses(self):
        state = new_state()
        Rules().end_turn(state)
        document = json.loads(dumps_game(state))
        document["extensions"]["stats"] = {"type": "map", "items": []}
        one = loads_game(json.dumps(document)).state
        two = loads_game(json.dumps(document)).state
        self.assertFalse(one.stats["history_complete"])
        self.assertEqual(one.stats["game_id"], two.stats["game_id"])
        for actor in state.factions:
            history = history_for(one, actor)
            self.assertEqual(len(history), 1)
            self.assertEqual((history[0]["kind"], history[0]["turn"]), ("loaded", state.turn_number))
            self.assertIsNone(history[0]["combat_losses"])
            self.assertEqual(history[0]["troops"], current_stats(state, actor)["troops"])
        resaved = loads_game(dumps_game(one)).state
        self.assertEqual(resaved.stats, one.stats)

    def test_finished_and_handoff_phases_block_rules_without_mutation(self):
        state = new_state(humans=2)
        for phase in ("handoff", "finished"):
            state.phase = phase
            gold, power, events = state.current_faction.gold, state.board.power[0][0], len(state.events)
            result = Rules().apply(state, Action("recruit", 0, target=(0, 0)))
            self.assertFalse(result)
            self.assertEqual((state.current_faction.gold, state.board.power[0][0], len(state.events)),
                             (gold, power, events))

    def test_categories_separate_size_start_mode_hotseat_and_difficulty(self):
        single, hotseat, district = new_state(), new_state(humans=2), new_state(mode="district")
        self.assertEqual(result_category(single)["mode"], "conquest")
        self.assertEqual(result_category(hotseat)["mode"], "hotseat")
        self.assertEqual(result_category(single)["difficulties"], ["tactician"])
        self.assertNotEqual(result_category(single), result_category(district))
        altered = new_state()
        altered.factions["0"].difficulty = "novice"
        self.assertNotEqual(result_category(single), result_category(altered))

    def test_corrupt_statistics_are_rejected_before_loading(self):
        state = new_state()
        before = copy.deepcopy(state.stats)
        for change in ({"schema_version": 99}, {"last_completed_turn": 999}, {"recorded": True},
                       {"history_complete": False}, {"losses": {0: -1, "0": 0}}):
            state.stats = {**copy.deepcopy(before), **change}
            with self.subTest(change=change), self.assertRaises(SaveError):
                dumps_game(state)
        state.stats = copy.deepcopy(before)
        state.stats["history"][0][0]["troops"] = -1
        with self.assertRaises(SaveError):
            dumps_game(state)


class RecordTests(unittest.TestCase):
    def test_scenario_results_with_same_size_are_separated_by_lesson_id(self):
        from strategy.scenarios import build_scenario
        route = build_scenario("reinforce_route")
        actor = route.scenario["human_id"]
        engine = OrdersEngine(route)
        self.assertTrue(engine.issue(actor, (3, 1), (3, 3), 5))
        engine.drain()
        self.assertEqual(route.scenario["status"], "won")
        mine = build_scenario("save_mine")
        actor = mine.scenario["human_id"]
        self.assertTrue(Rules().apply(mine, Action("move", actor, source=(3, 2), target=(3, 3), amount=5)))
        self.assertTrue(Rules().apply(mine, Action("attack", actor, source=(3, 3), target=(3, 4))))
        self.assertEqual(mine.scenario["status"], "won")
        self.assertIsNone(route.winner)
        self.assertIsNone(mine.winner)
        with tempfile.TemporaryDirectory() as directory:
            manager = RecordManager(Path(directory) / "records.json")
            self.assertTrue(manager.record(route))
            self.assertTrue(manager.record(mine))
            self.assertEqual(len(manager.list_records({"scenario_id": "reinforce_route"})), 1)
            self.assertEqual(len(manager.list_records({"scenario_id": "save_mine"})), 1)
            self.assertEqual(len(manager.list_records({"mode": "scenario"})), 2)

    def test_atomic_records_once_per_game_across_loaded_checkpoint_and_full_category_filter(self):
        state = completed_state()
        checkpoint = dumps_game(state)
        with tempfile.TemporaryDirectory() as directory:
            manager = RecordManager(Path(directory) / "records.json")
            self.assertTrue(manager.record(state))
            self.assertFalse(manager.record(state))
            replay = loads_game(checkpoint).state
            self.assertFalse(manager.record(replay))
            self.assertTrue(replay.stats["recorded"])
            self.assertEqual(len(manager.load()), 1)
            self.assertEqual(len(manager.list_records(result_category(state))), 1)
            self.assertEqual(manager.load()[0]["winner"], 0)

    def test_failed_replace_preserves_records_and_does_not_mark_new_result_recorded(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = RecordManager(Path(directory) / "records.json")
            first = completed_state()
            manager.record(first)
            before = manager.path.read_bytes()
            second = completed_state()
            with patch("strategy.persistence.os.replace", side_effect=OSError("disk failure")):
                with self.assertRaises(OSError):
                    manager.record(second)
            self.assertFalse(second.stats["recorded"])
            self.assertEqual(manager.path.read_bytes(), before)
            self.assertEqual(list(manager.path.parent.glob("*.tmp")), [])
            self.assertTrue(manager.record(second))
            self.assertEqual(len(manager.load()), 2)

    def test_corrupt_or_duplicate_records_are_rejected_and_never_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "records.json"
            manager = RecordManager(path)
            for text in ('{"format":"x","format":"y"}', '{"format":NaN}', "{truncated"):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(RecordError):
                    manager.load()
                before = path.read_bytes()
                with self.assertRaises(RecordError):
                    manager.record(completed_state())
                self.assertEqual(path.read_bytes(), before)

    def test_running_party_cannot_create_record_or_reveal_ended_results(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "records.json"
            manager = RecordManager(path)
            self.assertFalse(manager.record(new_state()))
            self.assertFalse(path.exists())
            self.assertEqual(manager.load(), ())


if __name__ == "__main__":
    unittest.main()
