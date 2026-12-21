"""NEW party policy is validated outside Tk; old loaded states remain intact."""

import copy
import unittest
from dataclasses import asdict, replace
from unittest.mock import patch

from strategy import settings
from strategy.configuration import (
    BotConfig, ConfigurationError, NewGameConfig, apply_all_bots, config_from_form,
    default_new_config, parse_count, parse_seed, prepare_new_game, validate_new_config,
)
from strategy.model import Faction, GameState
from strategy.persistence import dumps_game, loads_game
from strategy.rules import Rules


def bots(count):
    profiles = ("aggressor", "economist", "defender")
    return tuple(BotConfig(f"Bot{index}", "tactician" if index % 2 == 0 else "novice",
                           profiles[index % 3]) for index in range(count))


class NewPartyConfigurationTests(unittest.TestCase):
    def test_exact_four_requested_modes_prepare_real_correct_factions(self):
        for mode, names, count in (("single", ("Alice",), 1), ("single", ("Alice",), 7),
                                   ("hotseat", ("Alice", "Bob"), 0),
                                   ("hotseat", ("Alice", "Bob"), 6)):
            with self.subTest(mode=mode, bots=count):
                config = NewGameConfig(mode=mode, human_names=names, bots=bots(count),
                                       map_size=64, seed=123)
                state = prepare_new_game(config)
                actual = list(state.factions.values())
                self.assertEqual(sum(f.controller == "human" for f in actual), len(names))
                self.assertEqual(sum(f.controller == "bot" for f in actual), count)
                self.assertEqual(tuple(f.name for f in actual[:len(names)]), names)
                self.assertEqual([(f.difficulty, f.personality) for f in actual[len(names):]],
                                 [(bot.difficulty, bot.personality) for bot in config.bots])
                self.assertEqual(len(state.alive_ids), len(names) + count)
                self.assertEqual(state.board.size, 64)
                self.assertEqual(state.settings.placement_mode, "close")
                self.assertEqual(state.settings.generator_version, settings.GENERATOR_VERSION)
                # All selected human/bot slots really participate in the queue;
                # two complete cycles pay each incoming side exactly twice.
                order = tuple(f.id for f in actual)
                initial = {f.id: f.gold for f in actual}
                visited = []
                for _ in range(2 * len(order)):
                    visited.append(state.current_actor)
                    self.assertTrue(Rules().end_turn(state).ok)
                self.assertEqual(visited, list(order) * 2)
                self.assertEqual((state.current_actor, state.round_number, state.turn_number),
                                 (order[0], 3, 1 + 2 * len(order)))
                self.assertEqual({f.id: f.gold for f in actual},
                                 {f.id: initial[f.id] + 2 * state.board.calc_income(f.id) for f in actual})

    def test_invalid_human_modes_no_opponent_and_nine_sides_are_rejected(self):
        for values in (
            {"mode": "single", "human_names": (), "bots": bots(2)},
            {"mode": "single", "human_names": ("a", "b", "c"), "bots": bots(1)},
            {"mode": "hotseat", "human_names": ("a", "b", "c", "d"), "bots": ()},
            {"mode": "single", "human_names": ("a",), "bots": ()},
            {"mode": "single", "human_names": ("a",), "bots": bots(8)},
            {"mode": "hotseat", "human_names": ("a", "b"), "bots": bots(7)},
            {"mode": "hotseat", "human_names": ("a",), "bots": bots(1)},
            {"mode": "single", "human_names": ("a", "b"), "bots": bots(1)},
        ):
            with self.subTest(values=values), patch.object(GameState, "new_game") as create:
                with self.assertRaises(ConfigurationError):
                    prepare_new_game(values)
                create.assert_not_called()

    def test_raw_count_parser_rejects_text_bool_float_without_tk(self):
        for value in (None, "", " ", "2x", "2.0", "nan", True, False, 2.0, -1, 9, [], {}):
            with self.subTest(value=value), self.assertRaises(ConfigurationError):
                parse_count(value)
        self.assertEqual(parse_count(" 2 "), 2)
        self.assertEqual(parse_count(0), 0)
        for count in (None, "oops", True, 1.0, "0", "3", "4"):
            with self.subTest(humans=count), self.assertRaises(ConfigurationError):
                config_from_form(mode="single", human_count=count, human_names=("a",), bots=bots(1))
        with self.assertRaises(ConfigurationError):
            config_from_form(bot_count="7", bots=bots(1))
        with self.assertRaises(ConfigurationError):
            config_from_form(bot_count=None, bots=bots(1))

    def test_mode_switch_and_apply_all_cannot_bypass_validation_or_change_humans(self):
        original = NewGameConfig(mode="hotseat", human_names=("  Alice ", "Bob  "), bots=bots(6))
        changed = apply_all_bots(original, difficulty="novice", personality="defender")
        self.assertEqual(changed.human_names, ("Alice", "Bob"))
        self.assertEqual(changed.mode, "hotseat")
        self.assertEqual([bot.name for bot in changed.bots], [bot.name for bot in original.bots])
        self.assertTrue(all(bot.difficulty == "novice" and bot.personality == "defender" for bot in changed.bots))
        self.assertNotEqual(changed.bots, original.bots)
        with self.assertRaises(ConfigurationError):
            replace(original, mode="single")
        with self.assertRaises(ConfigurationError):
            apply_all_bots(original, personality="balanced")
        with self.assertRaises(ConfigurationError):
            apply_all_bots(NewGameConfig(mode="hotseat", human_names=("a", "b"), bots=()),
                           difficulty="invalid")
        broken = default_new_config()
        object.__setattr__(broken, "human_names", ("one", "two", "three"))
        with self.assertRaises(ConfigurationError):
            apply_all_bots(broken, difficulty="novice")
        with patch.object(GameState, "new_game") as create:
            with self.assertRaises(ConfigurationError):
                prepare_new_game(broken)
            create.assert_not_called()

    def test_fresh_defaults_no_hidden_generation_and_no_legacy_setting_inheritance(self):
        with patch.object(GameState, "new_game", side_effect=AssertionError("hidden party")):
            config = default_new_config()
            future = config.settings()
            actors = config.factions()
        self.assertEqual((config.mode, config.map_size, config.start_mode, config.placement_mode),
                         ("single", 100, "district", "close"))
        self.assertTrue(config.fog_enabled)
        self.assertEqual((config.forest_density, config.swamp_density, config.river_density), (.08, .04, .015))
        self.assertTrue(future.supply_enabled)
        self.assertFalse(future.isolation_attrition)
        self.assertEqual((config.bots[0].difficulty, config.bots[0].personality), ("tactician", "aggressor"))
        self.assertEqual(future.generator_version, settings.GENERATOR_VERSION)
        self.assertEqual(future.rules_version, getattr(settings, "CURRENT_RULES_VERSION", settings.RULES_VERSION))
        self.assertEqual((len(actors), sum(f.controller == "human" for f in actors)), (2, 1))
        old_settings = settings.GameSettings(map_size=64, seed="old-green", generator_version=3,
                                             rules_version=1, fog_enabled=False, start_mode="single")
        # A loaded settings object is not an implicit argument of the NEW factory.
        self.assertNotEqual((future.map_size, future.start_mode, future.placement_mode, future.fog_enabled),
                            (old_settings.map_size, old_settings.start_mode,
                             old_settings.placement_mode, old_settings.fog_enabled))

    def test_form_densities_and_typed_seed_are_domain_parsed_and_validated(self):
        parsed = config_from_form(human_count="1", bot_count="1", human_names=(" a ",), bots=bots(1),
                                  map_size="64", seed="123", mountain_density="0.1",
                                  mine_density="0.05", ruin_density="0")
        quoted = config_from_form(human_count="1", bot_count="1", human_names=("a",), bots=bots(1),
                                  map_size="64", seed='"123"')
        self.assertIs(type(parsed.seed), int)
        self.assertIs(type(quoted.seed), str)
        self.assertEqual((parsed.seed, quoted.seed), (123, "123"))
        self.assertEqual(parsed.human_names, ("a",))
        self.assertEqual((parsed.mountain_density, parsed.mine_density, parsed.ruin_density), (.1, .05, 0))
        self.assertIsNone(parse_seed(" "))
        self.assertEqual(parse_seed("world-name"), "world-name")
        for value in ("nan", "inf", "wrong", True, 10 ** 400):
            with self.subTest(value=value), self.assertRaises(ConfigurationError):
                config_from_form(mountain_density=value)
        for field in ("forest_density", "swamp_density", "river_density"):
            self.assertEqual(getattr(config_from_form(**{field: "0.03"}), field), .03)
            for value in ("nan", "-0.1", "1.1", False):
                with self.subTest(field=field, value=value), self.assertRaises(ConfigurationError):
                    config_from_form(**{field: value})
        with self.assertRaises(ConfigurationError):
            config_from_form(forest_density=".7", swamp_density=".4")
        with self.assertRaises(ConfigurationError):
            config_from_form(isolation_attrition="false")
        for value in (True, 123.0, [], {}):
            with self.subTest(seed=value), self.assertRaises(ConfigurationError):
                NewGameConfig(seed=value)

    def test_invalid_bot_traits_names_flags_and_unknown_settings_cannot_start(self):
        for values in ({"difficulty": "hard"}, {"difficulty": True}, {"personality": "balanced"},
                       {"personality": "wizard"}, {"name": "  "}):
            with self.subTest(values=values), self.assertRaises(ConfigurationError):
                BotConfig(**values)
        for values in ({"human_names": ""}, {"human_names": (" ",)}, {"bots": "2"},
                       {"map_size": True}, {"map_size": 100.0}, {"map_size": 8},
                       {"placement_mode": "legacy"}, {"fog_enabled": 1},
                       {"sound_enabled": "yes"}, {"unknown_future": 12}):
            with self.subTest(values=values), self.assertRaises(ConfigurationError):
                validate_new_config(values)

    def test_input_lists_and_config_do_not_mutate_during_generation_or_failure(self):
        names, raw_bots = ["  Alice  "], [{"name": "Scout", "difficulty": "novice", "personality": "economist"}]
        config = NewGameConfig(human_names=names, bots=raw_bots, map_size=64, seed=5)
        before = asdict(config)
        names[0] = "changed"
        raw_bots[0]["name"] = "changed"
        self.assertEqual(config.human_names, ("Alice",))
        self.assertEqual(config.bots[0].name, "Scout")
        with patch.object(GameState, "new_game", side_effect=ValueError("prepared generation failure")):
            with self.assertRaises(ValueError):
                config.prepare()
        self.assertEqual(asdict(config), before)
        state = config.prepare()
        self.assertEqual(asdict(config), before)
        self.assertEqual(state.settings.seed, 5)

    def test_loaded_four_humans_and_legacy_balanced_profiles_are_never_converted(self):
        state = GameState.new_game(
            settings.GameSettings(map_size=64, seed="legacy-four", placement_mode="legacy", start_mode="single"),
            factions=[Faction(0, "Zero"), Faction("0", "TextZero"), Faction(-7, "Seven"), Faction(8, "Eight")])
        before = [(f.id, f.name, f.controller, f.personality) for f in state.factions.values()]
        with patch("strategy.configuration.prepare_new_game", side_effect=AssertionError("load created new party")):
            loaded = loads_game(dumps_game(state)).state
        self.assertEqual([(f.id, f.name, f.controller, f.personality) for f in loaded.factions.values()], before)
        self.assertEqual(sum(f.controller == "human" for f in loaded.factions.values()), 4)
        self.assertTrue(all(f.personality == "balanced" for f in loaded.factions.values()))
        fresh = default_new_config()
        self.assertEqual((fresh.human_count, fresh.bot_count, fresh.bots[0].personality), (1, 1, "aggressor"))


if __name__ == "__main__":
    unittest.main()
