"""Validated game configuration and presentation constants; no GUI imports."""

from __future__ import annotations

import math
from dataclasses import dataclass

MAP_SIZES = (64, 100, 150)
DEFAULT_MAP_SIZE = 100
CELL_SIZE = 68
MIN_ZOOM, MAX_ZOOM = 0.04, 2.0
DETAIL_CELL_SIZE = 24
MAX_DETAIL_CELLS = 2400
MOUNTAIN_DENSITY = 6 / 64
MINE_DENSITY = 4 / 64
START_CLEAR_RADIUS = 2
NEUTRAL, PLAYER, AI = None, 1, 2
PLAIN, MINE, MOUNTAIN = 0, 1, 2
COLORS = {NEUTRAL: "#313244", PLAYER: "#3b82f6", AI: "#ef4444"}
FACTION_COLORS = ("#3b82f6", "#ef4444", "#22c55e", "#c084fc",
                  "#fb923c", "#22d3ee", "#f472b6", "#a3e635")
MOUNTAIN_COLOR = "#181825"
BACKGROUND = "#11111b"
RULES_VERSION = SAVE_VERSION = 1
GENERATOR_VERSION = 4
SUPPORTED_GENERATOR_VERSIONS = (2, 3, 4)
INFANTRY = "infantry"
UNIT_TYPES = (INFANTRY,)


@dataclass(frozen=True)
class GameSettings:
    map_size: int = DEFAULT_MAP_SIZE
    capture_cost: int = 3
    recruit_cost: int = 2
    plain_income: int = 1
    mine_income: int = 3
    initial_gold: int = 6
    initial_power: int = 3
    unit_type: str = INFANTRY
    min_garrison: int = 1
    mountain_density: float = MOUNTAIN_DENSITY
    mine_density: float = MINE_DENSITY
    start_clear_radius: int = START_CLEAR_RADIUS
    min_start_distance: int = 1
    start_mode: str = "single"
    placement_mode: str = "legacy"
    district_size: int = 4
    start_mine_count: int = 2
    resource_radius: int = 6
    ruin_density: float = .01
    ruin_gold: int = 5
    ruin_reinforcements: int = 2
    ruin_intel_radius: int = 1
    pillage_loot: int = 5
    pillage_turns: int = 3
    tower_cost: int = 6
    tower_radius: int = 3
    base_vision_radius: int = 2
    fog_enabled: bool = True
    spy_cost: int = 4
    spy_radius: int = 1
    seed: int | str | None = None
    rules_version: int = RULES_VERSION
    generator_version: int = GENERATOR_VERSION
    save_version: int = SAVE_VERSION
    ai_difficulty: str = "normal"
    ai_personality: str = "balanced"
    ai_work_budget: int = 50000
    ai_max_fronts: int = 3
    display_speed: str = "normal"
    sound_enabled: bool = True

    def __post_init__(self):
        bounds = {
            "map_size": (4, 512), "capture_cost": (1, 1000000),
            "recruit_cost": (1, 1000000), "plain_income": (0, 1000000),
            "mine_income": (0, 1000000), "initial_gold": (0, 1000000000),
            "initial_power": (1, 1000000000), "start_clear_radius": (0, 10),
            "min_start_distance": (1, 1024), "start_mine_count": (0, 2),
            "resource_radius": (1, 64),
            "district_size": (1, 9), "ruin_gold": (1, 1000000),
            "ruin_reinforcements": (1, 1000000), "ruin_intel_radius": (1, 20),
            "pillage_loot": (0, 1000000), "pillage_turns": (1, 100),
            "min_garrison": (1, 1),
            "tower_cost": (1, 1000000), "tower_radius": (1, 20),
            "base_vision_radius": (0, 20), "spy_cost": (1, 1000000),
            "spy_radius": (0, 20), "rules_version": (1, 1000000),
            "generator_version": (1, 1000000), "save_version": (1, 1000000),
            "ai_work_budget": (1, 100000000),
            "ai_max_fronts": (1, 8),
        }
        for field, (low, high) in bounds.items():
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"{field} должен быть целым числом {low}..{high}.")
        for field in ("mountain_density", "mine_density", "ruin_density"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{field} должен быть конечной плотностью 0..1.")
        if self.mountain_density + self.mine_density > 1:
            raise ValueError("Суммарная плотность гор и шахт превышает 1.")
        if self.start_clear_radius >= self.map_size:
            raise ValueError("Свободный стартовый радиус не может превышать размер карты.")
        if self.min_start_distance > 2 * (self.map_size - 1):
            raise ValueError("Минимальное расстояние между стартами превышает размер карты.")
        if self.unit_type != INFANTRY:
            raise ValueError("Поддерживается только базовая пехота.")
        if not isinstance(self.start_mode, str) or self.start_mode not in {"single", "district"}:
            raise ValueError("Неизвестный тип стартовой территории.")
        if not isinstance(self.placement_mode, str) or self.placement_mode not in {"legacy", "close", "normal", "far"}:
            raise ValueError("Неизвестная дистанция стартов.")
        if self.start_mode == "district" and self.district_size > (self.start_clear_radius + 1) ** 2:
            raise ValueError("Стартовый район не помещается в свободную область около базы.")
        if self.start_mine_count and self.mine_density and self.resource_radius <= self.start_clear_radius:
            raise ValueError("Радиус доступных шахт должен превышать свободный стартовый радиус.")
        if self.seed is not None and (isinstance(self.seed, bool) or not isinstance(self.seed, (str, int))):
            raise ValueError("Seed должен быть целым числом, строкой или None.")
        if not isinstance(self.ai_difficulty, str) or self.ai_difficulty not in {"easy", "normal", "hard", "novice", "tactician"}:
            raise ValueError("Неизвестная сложность ИИ.")
        if not isinstance(self.ai_personality, str) or self.ai_personality not in {"balanced", "aggressor", "economist", "defender"}:
            raise ValueError("Неизвестный характер ИИ.")
        if not isinstance(self.display_speed, str) or self.display_speed not in {"normal", "accelerated", "fast"}:
            raise ValueError("Неизвестная скорость отображения.")
        if not isinstance(self.sound_enabled, bool):
            raise ValueError("sound_enabled должен быть bool.")
        if not isinstance(self.fog_enabled, bool):
            raise ValueError("fog_enabled должен быть bool.")

    @property
    def world_version(self):
        return self.generator_version

    @property
    def tower_vision_radius(self):
        return self.tower_radius
