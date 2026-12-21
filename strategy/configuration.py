"""Validated NEW-party drafts; loading old GameState never passes through here."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field, fields, replace
from collections.abc import Mapping

from . import settings as defaults
from .model import Faction, GameState


class ConfigurationError(ValueError):
    pass


DIFFICULTIES = frozenset({"novice", "tactician"})
PERSONALITIES = frozenset({"aggressor", "economist", "defender"})
MODES = frozenset({"single", "hotseat"})
PLACEMENTS = frozenset({"close", "normal", "far"})


def _name(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"Укажите имя: {label}.")
    return value.strip()


def parse_count(value, *, minimum=0, maximum=8, label="Количество"):
    """Raw text parsing is domain validation, never int(bool)/int(float)."""
    if type(value) is int:
        result = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        try:
            result = int(value.strip())
        except ValueError as error:
            raise ConfigurationError(f"{label}: слишком длинное число.") from error
    else:
        raise ConfigurationError(f"{label}: нужно целое число.")
    if not minimum <= result <= maximum:
        raise ConfigurationError(f"{label}: допустимо от {minimum} до {maximum}.")
    return result


def parse_seed(text):
    if text is None:
        return None
    if type(text) is int:
        return text
    if not isinstance(text, str):
        raise ConfigurationError("Seed должен быть числом или строкой.")
    value = text.strip()
    if not value:
        return None
    if value.startswith('"'):
        try:
            decoded = json.loads(value)
        except (ValueError, json.JSONDecodeError) as error:
            raise ConfigurationError("Проверьте кавычки в строке seed.") from error
        if not isinstance(decoded, str):
            raise ConfigurationError("В кавычках должна находиться строка seed.")
        return decoded
    if re.fullmatch(r"[+-]?[0-9]+", value):
        try:
            return int(value)
        except ValueError as error:
            raise ConfigurationError("Числовой seed слишком длинный.") from error
    return value


@dataclass(frozen=True)
class BotConfig:
    name: str = "ИИ"
    difficulty: str = "tactician"
    personality: str = "aggressor"

    def __post_init__(self):
        object.__setattr__(self, "name", _name(self.name, "ИИ"))
        self.validate()

    def validate(self):
        _name(self.name, "ИИ")
        if not isinstance(self.difficulty, str) or self.difficulty not in DIFFICULTIES:
            raise ConfigurationError("Сложность ИИ: novice или tactician.")
        if not isinstance(self.personality, str) or self.personality not in PERSONALITIES:
            raise ConfigurationError("Характер ИИ: aggressor, economist или defender.")
        return self

    @classmethod
    def from_mapping(cls, value):
        if not isinstance(value, Mapping) or set(value) - {item.name for item in fields(cls)}:
            raise ConfigurationError("Некорректные поля настройки ИИ.")
        try:
            return cls(**dict(value))
        except TypeError as error:
            raise ConfigurationError("Некорректная настройка ИИ.") from error


@dataclass(frozen=True)
class NewGameConfig:
    mode: str = "single"
    human_names: tuple[str, ...] = ("Вы",)
    bots: tuple[BotConfig, ...] = field(default_factory=lambda: (BotConfig(),))
    map_size: int = 100
    seed: int | str | None = None
    start_mode: str = "district"
    placement_mode: str = "close"
    mountain_density: float = defaults.MOUNTAIN_DENSITY
    mine_density: float = defaults.MINE_DENSITY
    ruin_density: float = .01
    forest_density: float = .08
    swamp_density: float = .04
    river_density: float = .015
    isolation_attrition: bool = False
    fog_enabled: bool = True
    display_speed: str = "normal"
    sound_enabled: bool = True

    def __post_init__(self):
        if not isinstance(self.human_names, (tuple, list)) or not isinstance(self.bots, (tuple, list)):
            raise ConfigurationError("Имена людей и настройки ИИ должны быть списками.")
        object.__setattr__(self, "human_names", tuple(_name(value, "игрок") for value in self.human_names))
        object.__setattr__(self, "bots", tuple(
            BotConfig.from_mapping(value) if isinstance(value, Mapping) else value for value in self.bots))
        self.validate()

    @property
    def human_count(self):
        return len(self.human_names)

    @property
    def bot_count(self):
        return len(self.bots)

    @property
    def total_count(self):
        return self.human_count + self.bot_count

    def validate(self):
        if not isinstance(self.mode, str) or self.mode not in MODES:
            raise ConfigurationError("Выберите single или hotseat.")
        expected = 1 if self.mode == "single" else 2
        if self.human_count != expected:
            raise ConfigurationError(f"В выбранном режиме нужно ровно {expected} человека.")
        for value in self.human_names:
            _name(value, "игрок")
        if any(not isinstance(bot, BotConfig) for bot in self.bots):
            raise ConfigurationError("Каждый ИИ должен иметь отдельные имя, сложность и характер.")
        for bot in self.bots:
            bot.validate()
        if not 2 <= self.total_count <= 8 or self.bot_count > 8 - expected:
            raise ConfigurationError("Нужны 2–8 сторон: один человек и 1–7 ИИ либо два человека и 0–6 ИИ.")
        if type(self.map_size) is not int or self.map_size not in defaults.MAP_SIZES:
            raise ConfigurationError("Размер новой карты: 64, 100 или 150.")
        if self.seed is not None and (isinstance(self.seed, bool) or not isinstance(self.seed, (str, int))):
            raise ConfigurationError("Seed должен быть числом или строкой.")
        if not isinstance(self.start_mode, str) or self.start_mode not in {"single", "district"}:
            raise ConfigurationError("Старт: одна клетка или район.")
        if not isinstance(self.placement_mode, str) or self.placement_mode not in PLACEMENTS:
            raise ConfigurationError("Размещение: close, normal или far.")
        for key in ("mountain_density", "mine_density", "ruin_density", "forest_density", "swamp_density", "river_density"):
            value = getattr(self, key)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not 0 <= value <= 1 or not math.isfinite(value)):
                raise ConfigurationError("Плотности объектов должны находиться в пределах 0–1.")
        if sum((self.mountain_density, self.mine_density, self.forest_density, self.swamp_density, self.river_density)) > 1:
            raise ConfigurationError("Суммарная плотность рельефа превышает 1.")
        if (type(self.fog_enabled) is not bool or type(self.sound_enabled) is not bool
                or type(self.isolation_attrition) is not bool):
            raise ConfigurationError("Флаги обзора и звука должны быть логическими.")
        if not isinstance(self.display_speed, str) or self.display_speed not in {"normal", "accelerated", "fast"}:
            raise ConfigurationError("Неизвестная скорость отображения.")
        return self

    def settings(self):
        self.validate()
        current_rules = getattr(defaults, "CURRENT_RULES_VERSION", defaults.RULES_VERSION)
        current_generator = getattr(defaults, "CURRENT_GENERATOR_VERSION", defaults.GENERATOR_VERSION)
        try:
            return defaults.GameSettings(
                map_size=self.map_size, seed=self.seed, start_mode=self.start_mode,
                placement_mode=self.placement_mode,
                mountain_density=self.mountain_density, mine_density=self.mine_density,
                ruin_density=self.ruin_density, fog_enabled=self.fog_enabled,
                forest_density=self.forest_density, swamp_density=self.swamp_density,
                river_density=self.river_density, supply_enabled=True,
                upkeep_enabled=True,
                isolation_attrition=self.isolation_attrition,
                display_speed=self.display_speed, sound_enabled=self.sound_enabled,
                ai_difficulty="tactician", ai_personality="aggressor",
                rules_version=current_rules, generator_version=current_generator)
        except (TypeError, ValueError) as error:
            raise ConfigurationError(f"Некорректные настройки новой партии: {error}") from error

    def factions(self):
        settings = self.settings()
        result = [Faction(index + 1, name, "human", settings.initial_gold)
                  for index, name in enumerate(self.human_names)]
        result.extend(Faction(self.human_count + index + 1, bot.name, "bot", settings.initial_gold,
                              bot.difficulty, bot.personality) for index, bot in enumerate(self.bots))
        return tuple(result)

    def prepare(self):
        self.validate()
        return GameState.new_game(self.settings(), factions=self.factions())

    @classmethod
    def from_mapping(cls, value):
        if not isinstance(value, Mapping) or set(value) - {item.name for item in fields(cls)}:
            raise ConfigurationError("Некорректные поля конфигурации новой партии.")
        try:
            return cls(**dict(value))
        except TypeError as error:
            raise ConfigurationError("Некорректная конфигурация новой партии.") from error

    @classmethod
    def from_form(cls, **values):
        values = dict(values)
        has_human_count, has_bot_count = "human_count" in values, "bot_count" in values
        human_count = values.pop("human_count", None)
        bot_count = values.pop("bot_count", None)
        if has_human_count:
            count = parse_count(human_count, minimum=1, maximum=2, label="Число людей")
            names = values.get("human_names", ("Вы",))
            if not isinstance(names, (list, tuple)) or count != len(names):
                raise ConfigurationError("Количество людей не совпадает с активными именами.")
        if has_bot_count:
            count = parse_count(bot_count, label="Число ИИ")
            bots = values.get("bots", (BotConfig(),))
            if not isinstance(bots, (list, tuple)) or count != len(bots):
                raise ConfigurationError("Количество ИИ не совпадает с активными настройками.")
        if "map_size" in values:
            values["map_size"] = parse_count(values["map_size"], minimum=64, maximum=150, label="Размер карты")
        if "seed" in values:
            values["seed"] = parse_seed(values["seed"])
        for key in ("mountain_density", "mine_density", "ruin_density", "forest_density", "swamp_density", "river_density"):
            value = values.get(key)
            if isinstance(value, str):
                try:
                    values[key] = float(value.strip())
                except ValueError as error:
                    raise ConfigurationError("Проверьте числовые плотности.") from error
        return cls.from_mapping(values)


def default_new_config():
    return NewGameConfig()


def config_from_form(**values):
    return NewGameConfig.from_form(**values)


def validate_new_config(value):
    config = value if isinstance(value, NewGameConfig) else NewGameConfig.from_mapping(value)
    return config.validate()


def prepare_new_game(value):
    return validate_new_config(value).prepare()


def apply_all_bots(config, difficulty=None, personality=None):
    config = validate_new_config(config)
    changes = {key: value for key, value in (("difficulty", difficulty), ("personality", personality))
               if value is not None}
    # Validate selected traits even when a two-human draft has no active bots.
    if changes:
        replace(BotConfig(), **changes)
    return replace(config, bots=tuple(replace(bot, **changes) for bot in config.bots))
