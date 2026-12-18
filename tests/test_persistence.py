"""Независимые проверки структурированных сохранений без GUI."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from strategy.events import EventView, GameEvent, freeze
from strategy.model import BoardModel, Faction, GameState
from strategy.orders import OrdersEngine, current_cell, reserved_at
from strategy.intel import add_spy, refresh_intel, view_for
from strategy.rules import Action, Rules
from strategy.settings import GameSettings, MAP_SIZES, NEUTRAL
from strategy.persistence import (
    AutoSaveManager, SaveError, dumps_game, loads_game, save_game, load_game,
)


IDS = (0, "0", -7)


def make_position(size=8, ids=(0, "0")):
    settings = GameSettings(map_size=size, seed=f"save-{size}", initial_gold=30)
    factions = [Faction(who, f"Side {who!r}", "human" if index == 0 else "bot",
                        gold=30, difficulty="tactician", personality="defender")
                for index, who in enumerate(ids)]
    state = GameState.new_game(settings, factions=factions)
    rules = Rules()
    for action in (Action("capture", ids[0], target=(0, 1)),
                   Action("recruit", ids[0], target=(0, 0)),
                   Action("build_tower", ids[0], target=(0, 0))):
        result = rules.apply(state, action)
        assert result.ok, result.reason
    rules.end_turn(state)
    state.rng_ai.gauss(0, 1)  # Сохраняется и gaussian cache, не только целые RNG.
    state.board.rng.random()
    state.events.append(GameEvent(
        "attack", actor=ids[0], cell=(0, 1),
        payload={"nested": {"by_faction": {ids[0]: [1, 2], ids[1]: [3, 4]}},
                 "secret": 41},
        views={who: EventView(
            "attack", actor=ids[0] if index == 0 else None,
            cell=(0, 1) if index == 0 else None,
            payload={"secret": 41} if index == 0 else {"known": True})
            for index, who in enumerate(ids)},
    ))
    state.touch()
    return state


def snapshot(state):
    return (
        state.settings, tuple(map(tuple, state.board.owner)),
        tuple(map(tuple, state.board.power)), tuple(map(tuple, state.board.terrain)),
        frozenset(state.board.towers), tuple(state.board.starts.items()),
        tuple((who, faction.name, faction.controller, faction.gold,
               faction.difficulty, faction.personality, faction.start)
              for who, faction in state.factions.items()),
        tuple(state.turn_order), state.current_index, state.round_number,
        state.turn_number, state.revision, state.phase, tuple(state.events),
        state.rng_ai.getstate(), state.board.rng.getstate(),
        tuple((name, freeze(getattr(state, name))) for name in
              ("orders", "groups", "rallies", "bookmarks", "intel",
               "ruins", "pillage", "stats", "ai_memory")),
    )


class SaveRoundTripTests(unittest.TestCase):
    def test_all_sizes_mixed_ids_world_queue_settings_and_frozen_views_roundtrip(self):
        for size in MAP_SIZES:
            with self.subTest(size=size):
                state = make_position(size, IDS)
                state.round_number, state.turn_number = 4, 11
                state.phase = "bot"
                presentation = {"camera": {"x": 4.31, "y": 17.73, "zoom": .42,
                                            "width": 1280, "height": 720}}
                before = snapshot(state)
                text = dumps_game(state, presentation)
                self.assertIsInstance(text, str)
                document = json.loads(text)
                self.assertIsInstance(document, dict)
                self.assertEqual(document["format"], "tk-strategy-save")
                self.assertEqual(document["save_version"], state.settings.save_version)
                self.assertEqual(snapshot(state), before)
                loaded = loads_game(text)
                self.assertIsNot(loaded.state, state)
                self.assertEqual(snapshot(loaded.state), before)
                self.assertEqual(loaded.presentation, presentation)
                self.assertEqual(loaded.camera, presentation["camera"])
                self.assertEqual(loaded.phase, "bot")
                self.assertEqual(tuple(loaded.state.factions), IDS)
                self.assertIn(0, loaded.state.factions)
                self.assertIn("0", loaded.state.factions)
                event = loaded.state.events[-1]
                self.assertEqual(event.for_faction(0).payload, {"secret": 41})
                self.assertEqual(event.for_faction("0").payload, {"known": True})
                self.assertIsNone(event.for_faction("0").actor)
                self.assertIsNone(event.for_faction("0").cell)
                self.assertEqual(event.payload["nested"]["by_faction"][0], (1, 2))
                self.assertEqual(event.payload["nested"]["by_faction"]["0"], (3, 4))
                loaded.state.board.set_power(0, 1, 77)
                self.assertEqual(event.for_faction(0).payload["secret"], 41)
                with self.assertRaises(TypeError):
                    event.for_faction(0).payload["secret"] = 99
                loaded.presentation["camera"]["x"] = 999
                self.assertEqual(presentation["camera"]["x"], 4.31)

    def test_queue_phase_and_extension_containers_are_data_not_executed(self):
        state = make_position(64, IDS)
        state.current_index = 0
        state.phase = "orders"
        state.board.set_owner(0, 2, 0)
        for cell, power in (((0, 0), 8), ((0, 1), 4), ((0, 2), 2)):
            state.board.set_power(*cell, power)
        engine = OrdersEngine(state)
        issued = engine.issue(0, (0, 0), (0, 2), 5)
        self.assertTrue(issued)
        engine.step()
        self.assertEqual(current_cell(issued.order), (0, 1))
        self.assertEqual(reserved_at(state, 0, (0, 1)), 5)
        state.groups = {0: {"alpha": {(0, 0), (0, 1)}}, "0": {"beta": [(63, 63)]}}
        state.rallies = {0: {(0, 0): (0, 2)}}
        state.bookmarks = {"base": (0, 0), "camera": (1.3, 2.7)}
        add_spy(state, 0, (60, 60))
        refresh_intel(state)
        view_for(state, 0)
        self.assertIn((60, 60), state.intel[0]["cells"])
        self.assertTrue(state.intel[0]["spies"])
        self.assertIn("0", state.intel)
        claimed_ruin = next(iter(state.ruins))
        state.ruins[claimed_ruin]["used"] = True
        state.mark_object_changed(claimed_ruin)
        state.set_pillage((0, 0), 2)
        self.assertIn(0, state.stats["history"])
        self.assertIn("0", state.stats["history"])
        state.stats["extension_note"] = {"typed_keys": {0: "integer-id", "0": "string-id"}}
        state.ai_memory = {"0": {"goal": (7, 7)}}
        before = snapshot(state)
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(snapshot(restored), before)
        self.assertEqual(restored.phase, "orders")
        # Загрузка только восстанавливает очередь: числа войск не изменились.
        self.assertEqual(restored.board.power[0][0], state.board.power[0][0])
        self.assertIsNot(restored.groups, state.groups)
        self.assertEqual(restored.orders[0]["index"], 1)
        self.assertTrue(restored.ruins[claimed_ruin]["used"])
        self.assertEqual(restored.pillage[(0, 0)], {"claimed": True, "remaining": 2})
        self.assertEqual(restored.board.cell_income(0, 0), 0)
        self.assertEqual(reserved_at(restored, 0, (0, 1)), 5)
        OrdersEngine(restored).drain()
        self.assertEqual(restored.board.power[0][:3], [3, 4, 7])
        self.assertEqual(state.board.power[0][:3], [3, 9, 2])

    def test_rng_continuations_are_identical_after_load(self):
        state = make_position()
        loaded = loads_game(dumps_game(state)).state
        self.assertEqual([state.rng_ai.random() for _ in range(100)],
                         [loaded.rng_ai.random() for _ in range(100)])
        self.assertEqual([state.rng_ai.gauss(0, 1) for _ in range(5)],
                         [loaded.rng_ai.gauss(0, 1) for _ in range(5)])
        self.assertEqual([state.board.rng.getrandbits(64) for _ in range(20)],
                         [loaded.board.rng.getrandbits(64) for _ in range(20)])

    def test_forecast_and_combat_are_identical_before_and_after_load(self):
        state = make_position()
        rules = Rules()
        # Текущий второй игрок: источник рядом с армией первого.
        actor = state.current_actor
        state.board.set_owner(1, 1, actor)
        state.board.set_power(1, 1, 8)
        action = Action("attack", actor, source=(1, 1), target=(0, 1), amount=5)
        before = rules.forecast(state, action)
        self.assertTrue(before.ok, before.reason)
        restored = loads_game(dumps_game(state)).state
        after = rules.forecast(restored, action)
        self.assertEqual(after.combat, before.combat)
        first_result, second_result = rules.apply(state, action), rules.apply(restored, action)
        self.assertEqual(first_result.combat, second_result.combat)
        self.assertEqual(first_result.events, second_result.events)
        self.assertEqual(snapshot(restored), snapshot(state))

    def test_load_does_not_repeat_income_or_journal_and_next_turn_pays_once(self):
        state = make_position()
        before = snapshot(state)
        text = dumps_game(state)
        with patch.object(GameState, "advance_turn", side_effect=AssertionError("load advanced turn")), \
             patch.object(GameState, "emit", side_effect=AssertionError("load emitted new history")), \
             patch.object(Rules, "apply", side_effect=AssertionError("load replayed an action")):
            restored = loads_game(text).state
        self.assertEqual(snapshot(restored), before)
        rules = Rules()
        current = restored.current_actor
        next_actor = restored.turn_order[(restored.current_index + 1) % len(restored.turn_order)]
        gold_before = restored.factions[next_actor].gold
        income = restored.board.calc_income(next_actor)
        events_before = len(restored.events)
        result = rules.end_turn(restored)
        self.assertTrue(result.ok)
        self.assertNotEqual(restored.current_actor, current)
        self.assertEqual(restored.factions[next_actor].gold, gold_before + income)
        self.assertEqual(len(restored.events), events_before + 1)
        second_restore = loads_game(dumps_game(restored)).state
        self.assertEqual(snapshot(second_restore), snapshot(restored))

    def test_file_roundtrip_never_reuses_live_objects(self):
        state = make_position()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "game.json"
            self.assertEqual(save_game(path, state), path)
            restored = load_game(path).state
            self.assertEqual(snapshot(restored), snapshot(state))
            self.assertIsNot(restored.factions[0], state.factions[0])
            self.assertIsNot(restored.board.power, state.board.power)
            restored.factions[0].gold += 500
            self.assertNotEqual(restored.factions[0].gold, state.factions[0].gold)

    def test_completed_victory_loads_as_finished_without_new_reward_or_income(self):
        state = GameState.new_game(GameSettings(map_size=8, seed="finished-save"))
        actor, enemy = state.turn_order
        for r, c in tuple(state.board.territories[enemy]):
            state.board.set_owner(r, c, NEUTRAL)
            state.board.set_power(r, c, 0)
        state.board.set_owner(0, 1, enemy)
        state.board.set_power(0, 1, 1)
        state.board.set_power(0, 0, 9)
        result = Rules().apply(state, Action("attack", actor, (0, 0), (0, 1)))
        self.assertEqual(result.winner, actor)
        self.assertEqual(state.phase, "finished")
        restored = loads_game(dumps_game(state)).state
        self.assertEqual(restored.winner, actor)
        self.assertEqual(restored.phase, "finished")
        self.assertEqual(snapshot(restored), snapshot(state))
        before = snapshot(restored)
        self.assertFalse(Rules().end_turn(restored).ok)
        self.assertEqual(snapshot(restored), before)


class AtomicAndAutosaveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.state = make_position()

    def tearDown(self):
        self.temp.cleanup()

    def test_failed_replace_preserves_existing_save_and_cleans_temporary_file(self):
        path = self.directory / "manual.json"
        save_game(path, self.state)
        old_bytes = path.read_bytes()
        self.state.factions[0].gold += 9
        with patch("strategy.persistence.os.replace", side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                save_game(path, self.state)
        self.assertEqual(path.read_bytes(), old_bytes)
        self.assertNotEqual(load_game(path).state.factions[0].gold, self.state.factions[0].gold)
        self.assertEqual(set(self.directory.iterdir()), {path})

    def test_invalid_live_state_and_callback_cannot_replace_good_save(self):
        path = self.directory / "manual.json"
        save_game(path, self.state)
        old_bytes = path.read_bytes()
        with self.assertRaises(SaveError):
            save_game(path, self.state, {"callback": lambda: None})
        self.assertEqual(path.read_bytes(), old_bytes)
        self.state.board.set_power(0, 0, 0)
        with self.assertRaises(SaveError):
            save_game(path, self.state)
        self.assertEqual(path.read_bytes(), old_bytes)

    def test_three_autosave_slots_rotate_and_latest_selection_ignores_file_mtime(self):
        manager = AutoSaveManager(self.directory)
        self.assertEqual(len(manager.paths), 3)
        saved = []
        rules = Rules()
        for _ in range(5):
            rules.end_turn(self.state)
            saved.append((manager.save(self.state), snapshot(self.state)))
        self.assertEqual(len(set(path for path, state in saved)), 3)
        files = list(self.directory.glob("autosave-*.json"))
        self.assertEqual(set(files), set(manager.paths))
        latest = manager.load_latest()
        self.assertIsNotNone(latest)
        self.assertEqual(snapshot(latest.state), saved[-1][1])
        # Уцелели именно последние3 позиции; timestamps не участвуют.
        retained = sorted(load_game(path).state.turn_number for path in manager.paths)
        self.assertEqual(retained, sorted(state[10] for path, state in saved[-3:]))
        for path in manager.paths:
            import os
            os.utime(path, (1000, 1000))
        self.assertEqual(snapshot(manager.load_latest().state), saved[-1][1])

    def test_corrupt_newest_autosave_falls_back_to_last_valid_and_all_corrupt_returns_none(self):
        manager = AutoSaveManager(self.directory)
        saved = []
        for _ in range(3):
            Rules().end_turn(self.state)
            saved.append((manager.save(self.state), snapshot(self.state)))
        saved[-1][0].write_text('{"truncated":', encoding="utf-8")
        restored = manager.load_latest()
        self.assertEqual(snapshot(restored.state), saved[-2][1])
        saved[-2][0].write_text("not JSON", encoding="utf-8")
        self.assertEqual(snapshot(manager.load_latest().state), saved[-3][1])
        saved[-3][0].write_text("[]", encoding="utf-8")
        self.assertIsNone(manager.load_latest())

    def test_failed_autosave_keeps_all_old_slots_and_existing_latest(self):
        manager = AutoSaveManager(self.directory)
        for _ in range(3):
            manager.save(self.state)
            Rules().end_turn(self.state)
        old = {path: path.read_bytes() for path in manager.paths}
        latest_before = snapshot(manager.load_latest().state)
        with patch("strategy.persistence.os.replace", side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                manager.save(self.state)
        self.assertEqual({path: path.read_bytes() for path in manager.paths}, old)
        self.assertEqual(snapshot(manager.load_latest().state), latest_before)
        self.assertEqual(set(self.directory.iterdir()), set(manager.paths))

    def test_autosave_paths_stay_inside_directory_and_invalid_prefix_is_rejected(self):
        manager = AutoSaveManager(self.directory)
        self.assertIsNone(manager.load_latest())
        self.assertTrue(all(path.resolve().parent == self.directory.resolve() for path in manager.paths))
        for prefix in ("../escape", "..\\escape", "/absolute", "a/b"):
            with self.assertRaises((SaveError, ValueError)):
                AutoSaveManager(self.directory, prefix=prefix)


class InvalidSaveTests(unittest.TestCase):
    def setUp(self):
        self.state = make_position()
        self.text = dumps_game(self.state)

    def assert_rejected(self, text):
        before = snapshot(self.state)
        with self.assertRaises(SaveError):
            loads_game(text)
        self.assertEqual(snapshot(self.state), before)

    def test_non_json_truncated_missing_and_wrong_root_documents_are_rejected(self):
        for text in ("", "not JSON", "{", self.text[:len(self.text) // 2],
                     "[]", "null", "42", "NaN", '{"format":"tk-strategy-save","save_version":1}'):
            with self.subTest(text=text[:40]):
                self.assert_rejected(text)

    def test_unknown_format_and_save_version_are_explicitly_rejected(self):
        for field, value in (("format", "other-game"), ("save_version", 999),
                             ("save_version", True), ("save_version", "1")):
            document = json.loads(self.text)
            document[field] = value
            with self.subTest(field=field, value=value):
                self.assert_rejected(json.dumps(document))

    def test_incompatible_rules_and_generator_versions_are_not_silently_upgraded(self):
        for field in ("rules_version", "generator_version", "save_version"):
            document = json.loads(self.text)
            document["settings"][field] = 999
            with self.subTest(field=field):
                self.assert_rejected(json.dumps(document))

    def test_invalid_owners_garrisons_terrain_and_dimensions_are_rejected(self):
        cases = [
            ("owner", 0, 0, "missing faction"),
            ("owner", 0, 0, False),
            ("power", 0, 0, 0),
            ("power", 0, 0, -1),
            ("power", 0, 0, True),
            ("power", 0, 0, 1.5),
            ("power", 0, 2, 1),  # Нейтральная клетка не имеет армии.
            ("terrain", 0, 0, 2),  # Гора не может иметь владельца/гарнизон.
            ("terrain", 0, 2, 99),
        ]
        for field, r, c, value in cases:
            with self.subTest(field=field, cell=(r, c), value=value):
                document = json.loads(self.text)
                document["board"][field][r][c] = value
                self.assert_rejected(json.dumps(document))
        for field in ("owner", "power", "terrain"):
            document = json.loads(self.text)
            document["board"][field].pop()
            self.assert_rejected(json.dumps(document))

    def test_invalid_queue_counters_phase_factions_and_towers_are_rejected(self):
        for field, value in (("current_index", 99), ("round_number", 0),
                             ("turn_number", 0), ("phase", "callback executing"),
                             ("turn_order", [0, 0])):
            document = json.loads(self.text)
            document["state"][field] = value
            with self.subTest(state_field=field):
                self.assert_rejected(json.dumps(document))
        document = json.loads(self.text)
        document["factions"][0]["gold"] = -1
        self.assert_rejected(json.dumps(document))
        document = json.loads(self.text)
        document["factions"][0]["controller"] = "run python"
        self.assert_rejected(json.dumps(document))
        document = json.loads(self.text)
        document["board"]["towers"] = [[0, 0], [0, 0]]
        self.assert_rejected(json.dumps(document))
        document = json.loads(self.text)
        document["board"]["towers"] = [[0, 2]]
        self.assert_rejected(json.dumps(document))

    def test_eliminated_current_actor_is_rejected_instead_of_loading_a_stuck_turn(self):
        state = make_position(64, IDS)
        document = json.loads(dumps_game(state))
        current = state.current_actor
        for r in range(state.board.size):
            for c in range(state.board.size):
                if document["board"]["owner"][r][c] == current:
                    document["board"]["owner"][r][c] = None
                    document["board"]["power"][r][c] = 0
        with self.assertRaises(SaveError):
            loads_game(json.dumps(document))

    def test_rng_strings_cannot_execute_code_and_bad_rng_indices_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "executed.txt"
            malicious = f"__import__('pathlib').Path({str(marker)!r}).write_text('executed')"
            for stream in ("world", "ai"):
                document = json.loads(self.text)
                document["rng"][stream] = malicious
                self.assert_rejected(json.dumps(document))
                self.assertFalse(marker.exists())
            for rng_value in ([3, [0] * 624, None], [3, [0] * 624 + [625], None],
                              [3, [-1] + [0] * 624, None], [3, [0] * 625, True]):
                document = json.loads(self.text)
                document["rng"]["ai"] = rng_value
                self.assert_rejected(json.dumps(document))

    def test_unknown_tags_and_duplicate_json_keys_are_rejected(self):
        document = json.loads(self.text)
        document["extensions"]["bookmarks"] = {"type": "pickle", "items": []}
        self.assert_rejected(json.dumps(document))
        duplicate = self.text[:-1] + ',"save_version":1}'
        self.assert_rejected(duplicate)

    def test_callbacks_and_nonfinite_data_are_rejected_before_serialization(self):
        for invalid in (lambda: None, object(), float("nan"), float("inf"), float("-inf")):
            with self.subTest(type=type(invalid).__name__):
                with self.assertRaises(SaveError):
                    dumps_game(self.state, {"bad": invalid})

    def test_unreasonably_deep_extension_data_is_rejected(self):
        nested = {}
        for _ in range(40):
            nested = {"next": nested}
        self.state.bookmarks = nested
        with self.assertRaises(SaveError):
            dumps_game(self.state)


if __name__ == "__main__":
    unittest.main()
