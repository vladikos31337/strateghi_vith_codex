"""World and turn state. This module deliberately has no GUI dependencies."""

from __future__ import annotations

import random
import secrets
import copy
import uuid
from collections import deque
from dataclasses import dataclass, replace
from collections.abc import Mapping

from .events import EventView, GameEvent
from .placement import measure_start_distances, placement_distance_band, starting_positions
from .settings import (
    AI, BRIDGE, BUILDING_TYPES, FOREST, GENERATOR_VERSION, MINE, MOUNTAIN, NEUTRAL,
    PLAIN, PLAYER, SWAMP, TERRAIN_TYPES, WATER, GameSettings, terrain_is_passable,
)

FactionId = str | int
Cell = tuple[int, int]
STATE_EXTENSION_FIELDS = {
    "orders": list, "groups": dict, "rallies": dict, "bookmarks": dict,
    "intel": dict, "ruins": dict, "pillage": dict, "stats": dict, "ai_memory": dict,
    "scenario": dict,
    "buildings": dict, "capitals": dict, "world_turns": dict,
    "recruit_usage": dict, "readiness_turns": dict, "xp_tokens": dict,
    "turn_phases": dict, "logistics": dict, "logistics_next_ids": dict, "last_recruits": dict,
}
SAFE_PHASES = frozenset({"human", "bot", "handoff", "orders", "finished"})


def _validate_id(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)) or value == "":
        raise ValueError("ID стороны должен быть непустой строкой или целым числом.")


@dataclass
class Faction:
    id: FactionId
    name: str
    controller: str = "human"
    gold: int = 6
    difficulty: str = "normal"
    personality: str = "balanced"
    start: Cell | None = None

    def __post_init__(self):
        _validate_id(self.id)
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("У стороны должно быть имя.")
        if not isinstance(self.controller, str) or self.controller not in {"human", "bot"}:
            raise ValueError("Контроллер стороны: human или bot.")
        if isinstance(self.gold, bool) or not isinstance(self.gold, int) or self.gold < 0:
            raise ValueError("Деньги стороны должны быть неотрицательным целым числом.")
        if not isinstance(self.difficulty, str) or self.difficulty not in {"easy", "normal", "hard", "novice", "tactician"}:
            raise ValueError("Неизвестная сложность ИИ.")
        if not isinstance(self.personality, str) or self.personality not in {"balanced", "aggressor", "economist", "defender"}:
            raise ValueError("Неизвестный характер ИИ.")
        if self.start is not None:
            if len(self.start) != 2 or any(isinstance(v, bool) or not isinstance(v, int) for v in self.start):
                raise ValueError("Старт должен быть парой целых координат.")
            self.start = tuple(self.start)


class BoardModel:
    def __init__(self, size: int | None = None, *, mountain_density=None,
                 mine_density=None, rng=None, faction_ids=(PLAYER, AI),
                 settings: GameSettings | None = None):
        settings = settings or GameSettings()
        values = {}
        if size is not None:
            values["map_size"] = size
        if mountain_density is not None:
            values["mountain_density"] = mountain_density
        if mine_density is not None:
            values["mine_density"] = mine_density
        self.settings = replace(settings, **values) if values else settings
        self.size = self.settings.map_size
        self.mountain_density = self.settings.mountain_density
        self.mine_density = self.settings.mine_density
        self.faction_ids = tuple(faction_ids)
        for faction_id in self.faction_ids:
            _validate_id(faction_id)
        if not 2 <= len(self.faction_ids) <= 8 or len(set(self.faction_ids)) != len(self.faction_ids):
            raise ValueError("Нужно от 2 до 8 разных сторон.")
        self.rng = rng if rng is not None else random.Random(self.settings.seed)
        n = self.size
        self.owner = [[NEUTRAL] * n for _ in range(n)]
        self.power = [[0] * n for _ in range(n)]
        self.terrain = [[PLAIN] * n for _ in range(n)]
        self.territories = {who: set() for who in self.faction_ids}
        self.income = {who: 0 for who in self.faction_ids}
        self.dirty_cells: set[Cell] = set()
        self.towers: set[Cell] = set()
        self.starts = self._default_starts()
        self.world_revision = 0
        self._intel_epoch = 0
        self._intel_deltas = []
        self.repaired_mountains = 0
        self.balanced_resources = False
        self.resource_guarantees: dict[FactionId, tuple[Cell, ...]] = {}
        self.generated_ruins = {}
        self.start_cells = self._allocate_districts(self.starts)
        self._pillage = {}
        self._ruins = {}
        self._buildings, self._capitals = {}, {}
        self._supplied, self._cell_incomes, self._income_articles = {}, {}, {}
        self._supply_dirty, self._economy_dirty = set(self.faction_ids), set(self.faction_ids)
        self._supply_rebuilds = 0
        self._economy_bound = False
        self._economy_versions, self._economy_knowledge, self._previous_cell_incomes = {}, {}, {}
        self.armies, self.next_lot_ids = {}, dict.fromkeys(self.faction_ids, 1)
        self._lot_index = {}
        self._troop_totals = dict.fromkeys(self.faction_ids, 0)
        self._owned_path_versions = dict.fromkeys(self.faction_ids, 0)

    unit_type = property(lambda self: self.settings.unit_type)
    infantry = property(lambda self: self.power)
    buildings = property(lambda self: self._buildings)

    def army_at(self, cell):
        from .armies import army_at
        return army_at(self, cell)

    def total_troops(self, actor):
        return self._troop_totals.get(actor, 0)

    def is_passable(self, cell):
        return self.in_bounds(cell) and terrain_is_passable(self.terrain[cell[0]][cell[1]])

    def set_terrain(self, r, c, kind):
        if not self.in_bounds((r, c)) or type(kind) is not int or kind not in TERRAIN_TYPES:
            raise ValueError("Некорректная местность.")
        if kind in {MOUNTAIN, WATER} and self.owner[r][c] is not NEUTRAL:
            raise ValueError("Занятый сектор нельзя сделать непроходимым.")
        old = self.terrain[r][c]
        if old != kind:
            self.terrain[r][c] = kind
            self._intel_deltas.append(("terrain", (r, c), old, kind))
            self.dirty_cells.add((r, c))
            self.world_revision += 1
            from .economy import invalidate
            invalidate(self, connectivity=(old in {MOUNTAIN, WATER}) != (kind in {MOUNTAIN, WATER}))
            if (old in {MOUNTAIN, WATER}) != (kind in {MOUNTAIN, WATER}):
                owner = self.owner[r][c]
                if owner in self._owned_path_versions:
                    self._owned_path_versions[owner] += 1

    def _district(self, origin):
        desired = self.settings.district_size if self.settings.start_mode == "district" else 1
        radius = self.settings.start_clear_radius
        seen, queue, cells = {origin}, deque([origin]), []
        while queue and len(cells) < desired:
            cell = queue.popleft()
            cells.append(cell)
            for dr, dc in ((-1, 0), (0, -1), (1, 0), (0, 1)):
                nxt = cell[0] + dr, cell[1] + dc
                if (self.in_bounds(nxt) and nxt not in seen
                        and max(abs(nxt[0] - origin[0]), abs(nxt[1] - origin[1])) <= radius):
                    seen.add(nxt)
                    queue.append(nxt)
        if len(cells) != desired:
            raise ValueError("Свободного места для стартового района недостаточно.")
        return tuple(cells)

    def _allocate_districts(self, positions):
        desired = self.settings.district_size if self.settings.start_mode == "district" else 1
        regions = {who: [cell] for who, cell in positions.items()}
        occupied = set(positions.values())
        pending = {who: deque([cell]) for who, cell in positions.items()}
        radius = self.settings.start_clear_radius
        for _ in range(desired - 1):
            for who, origin in positions.items():
                found = None
                while pending[who] and found is None:
                    cell = pending[who][0]
                    options = []
                    for dr, dc in ((-1, 0), (0, -1), (1, 0), (0, 1)):
                        nxt = cell[0] + dr, cell[1] + dc
                        if (self.in_bounds(nxt) and nxt not in occupied
                                and max(abs(nxt[0] - origin[0]), abs(nxt[1] - origin[1])) <= radius):
                            options.append(nxt)
                    if options:
                        found = options[0]
                    else:
                        pending[who].popleft()
                if found is None:
                    raise ValueError("Стартовые районы не помещаются без пересечений.")
                occupied.add(found)
                regions[who].append(found)
                pending[who].append(found)
        return {who: tuple(cells) for who, cells in regions.items()}

    def _default_starts(self):
        n = self.size
        if self.settings.placement_mode != "legacy":
            return starting_positions(n, self.faction_ids, self.settings.placement_mode,
                                      self.settings.start_clear_radius)
        if len(self.faction_ids) == 2:
            cells = [(0, 0), (n - 1, n - 1)]
        else:
            perimeter = ([(0, c) for c in range(n)]
                         + [(r, n - 1) for r in range(1, n)]
                         + [(n - 1, c) for c in range(n - 2, -1, -1)]
                         + [(r, 0) for r in range(n - 2, 0, -1)])
            cells = [perimeter[index * len(perimeter) // len(self.faction_ids)]
                     for index in range(len(self.faction_ids))]
        return dict(zip(self.faction_ids, cells))

    def in_bounds(self, cell) -> bool:
        return (isinstance(cell, (tuple, list)) and len(cell) == 2
                and all(isinstance(v, int) and not isinstance(v, bool) for v in cell)
                and 0 <= cell[0] < self.size and 0 <= cell[1] < self.size)

    def setup(self, starts: Mapping | None = None):
        # Generation is transactional even when a caller reuses a board.
        previous, rng_state = self.__dict__.copy(), self.rng.getstate()
        try:
            self._setup_in_place(starts)
        except Exception:
            self.__dict__.clear()
            self.__dict__.update(previous)
            self.rng.setstate(rng_state)
            raise

    def _setup_in_place(self, starts: Mapping | None = None):
        if self.settings.generator_version != GENERATOR_VERSION:
            raise ValueError("Неподдерживаемая версия генератора мира.")
        n = self.size
        positions = self._default_starts() if starts is None else dict(starts)
        if set(positions) != set(self.faction_ids):
            raise ValueError("Для каждой стороны должна быть одна стартовая позиция.")
        if any(not self.in_bounds(pos) for pos in positions.values()):
            raise ValueError("Старт находится за пределами карты.")
        positions = {who: tuple(positions[who]) for who in self.faction_ids}
        if len(set(positions.values())) != len(positions):
            raise ValueError("Стартовые позиции сторон пересекаются.")
        cells = list(positions.values())
        for index, (r, c) in enumerate(cells):
            for rr, cc in cells[index + 1:]:
                if abs(rr - r) + abs(cc - c) < self.settings.min_start_distance:
                    raise ValueError("Стартовые позиции не соблюдают минимальное расстояние.")
        districts = self._allocate_districts(positions)
        all_cells = [cell for district in districts.values() for cell in district]
        if len(set(all_cells)) != len(all_cells):
            raise ValueError("Стартовые районы пересекаются.")
        self.starts = positions
        self.start_cells = districts
        self.owner = [[NEUTRAL] * n for _ in range(n)]
        self.power = [[0] * n for _ in range(n)]
        self.terrain = [[PLAIN] * n for _ in range(n)]
        self.towers = set()
        self._pillage = {}
        self.dirty_cells = set()
        self._intel_deltas = []
        self._buildings, self._capitals = {}, {}
        self._supplied, self._cell_incomes, self._income_articles = {}, {}, {}
        self._supply_dirty, self._economy_dirty = set(self.faction_ids), set(self.faction_ids)
        self._economy_versions, self._economy_knowledge, self._previous_cell_incomes = {}, {}, {}
        self._economy_bound = False
        self.armies, self.next_lot_ids = {}, dict.fromkeys(self.faction_ids, 1)
        self._lot_index = {}
        self._troop_totals = dict.fromkeys(self.faction_ids, 0)
        self._owned_path_versions = dict.fromkeys(self.faction_ids, 0)
        radius = self.settings.start_clear_radius
        protected = set()
        for r, c in self.starts.values():
            protected.update((nr, nc) for nr in range(max(0, r - radius), min(n, r + radius + 1))
                             for nc in range(max(0, c - radius), min(n, c + radius + 1)))
        self._generate_rivers(protected)
        pairs = []
        for r in range(n):
            for c in range(n):
                mirror = (n - 1 - r, n - 1 - c)
                if ((r, c) not in protected and mirror not in protected and (r, c) < mirror
                        and self.terrain[r][c] == PLAIN and self.terrain[mirror[0]][mirror[1]] == PLAIN):
                    pairs.append(((r, c), mirror))
        self.rng.shuffle(pairs)
        mine_pairs = min(len(pairs), round(n * n * self.mine_density / 2))
        mountain_pairs = min(len(pairs) - mine_pairs, round(n * n * self.mountain_density / 2))
        reserved, resource_zone = self._reserve_start_resources(protected, pairs, mine_pairs)
        additional = [pair for pair in pairs if pair not in reserved
                      and not any(cell in resource_zone for cell in pair)]
        if len(additional) < mine_pairs - len(reserved):
            # Extreme custom densities may leave no room outside the start zones.
            # Preserve the requested world quota, without random retries.
            reserved, resource_zone = set(), set()
            self.balanced_resources = False
            self.resource_guarantees = {}
            additional = pairs
        mines = reserved | set(additional[:mine_pairs - len(reserved)])
        mountains = [pair for pair in pairs if pair not in mines][:mountain_pairs]
        for terrain, groups in ((MINE, mines), (MOUNTAIN, mountains)):
            for pair in groups:
                for r, c in pair:
                    self.terrain[r][c] = terrain
        self._generate_soft_terrain(protected)
        self._repair_connectivity()
        if self.settings.placement_mode != "legacy":
            self._repair_start_routes()
            if starts is None:
                band = placement_distance_band(n, len(self.faction_ids), self.settings.placement_mode,
                                               self.settings.start_mode, radius)
                if any(not band["min"] <= distance <= band["max"]
                       for distance in measure_start_distances(self).values()):
                    raise ValueError("Выбранная дистанция стартов не помещается на карте.")
        for who, district in districts.items():
            for r, c in district:
                self.owner[r][c] = who
                self.power[r][c] = self.settings.initial_power if (r, c) == self.starts[who] else self.settings.min_garrison
        self._generate_ruins(protected)
        self._ruins = self.generated_ruins
        self.rebuild_statistics()
        self.dirty_cells.clear()
        self.world_revision += 1

    def _generate_rivers(self, protected):
        if self.settings.rules_version < 2 or not self.settings.river_density:
            return
        n = self.size
        target = round(n * n * self.settings.river_density / 2)
        columns = list(range(2, n // 2))
        self.rng.shuffle(columns)
        used = 0
        for column in columns:
            rows = []
            for r in range(n):
                cell, mirror = (r, column), (n - 1 - r, n - 1 - column)
                if cell in protected or mirror in protected:
                    continue
                if used >= target:
                    break
                for rr, cc in (cell, mirror):
                    self.terrain[rr][cc] = WATER
                rows.append(r)
                used += 1
            # Explicit visible fords scale with the number of participating sides.
            crossing_count = min(len(rows), max(2, len(self.faction_ids) // 2))
            for index in range(crossing_count):
                row = rows[(index + 1) * len(rows) // (crossing_count + 1)]
                for rr, cc in ((row, column), (n - 1 - row, n - 1 - column)):
                    self.terrain[rr][cc] = BRIDGE
            if used >= target:
                break

    def _generate_soft_terrain(self, protected):
        if self.settings.rules_version < 2:
            return
        pairs = []
        n = self.size
        for r in range(n):
            for c in range(n):
                cell, mirror = (r, c), (n - 1 - r, n - 1 - c)
                if (cell < mirror and cell not in protected and mirror not in protected
                        and self.terrain[r][c] == PLAIN and self.terrain[mirror[0]][mirror[1]] == PLAIN):
                    pairs.append((cell, mirror))
        self.rng.shuffle(pairs)
        offset = 0
        for kind, density in ((FOREST, self.settings.forest_density), (SWAMP, self.settings.swamp_density)):
            count = min(len(pairs) - offset, round(n * n * density / 2))
            for pair in pairs[offset:offset + count]:
                for r, c in pair:
                    self.terrain[r][c] = kind
            offset += count

    def _generate_ruins(self, protected):
        if self.settings.ruin_density == 0:
            self.generated_ruins = {}
            return
        n = self.size
        pairs = []
        centers = [(r, c) for r in range(n) for c in range(n) if self.is_passable((r, c))]
        for r in range(n):
            for c in range(n):
                cell, mirror = (r, c), (n - 1 - r, n - 1 - c)
                if (cell >= mirror or cell in protected or mirror in protected
                        or self.owner[r][c] is not NEUTRAL or self.owner[mirror[0]][mirror[1]] is not NEUTRAL
                        or self.terrain[r][c] != PLAIN or self.terrain[mirror[0]][mirror[1]] != PLAIN):
                    continue
                if any(min(abs(r - sr) + abs(c - sc),
                           abs(mirror[0] - sr) + abs(mirror[1] - sc)) <= self.settings.resource_radius
                       for sr, sc in self.starts.values()):
                    continue
                pairs.append((cell, mirror))
        count = min(len(pairs), round(n * n * self.settings.ruin_density / 2))
        self.generated_ruins = {}
        for cell, mirror in self.rng.sample(pairs, count):
            kind = self.rng.choice(("gold", "reinforcement", "intel"))
            amount = self.settings.ruin_gold if kind == "gold" else self.settings.ruin_reinforcements
            center, radius = None, 0
            if kind == "intel":
                radius, amount = self.settings.ruin_intel_radius, 0
                minimum = self.settings.base_vision_radius + radius
                for _ in range(8):
                    candidate = self.rng.choice(centers)
                    if max(abs(candidate[0] - cell[0]), abs(candidate[1] - cell[1])) > minimum:
                        center = candidate
                        break
                if center is None:
                    candidate = max(centers, key=lambda pos: max(abs(pos[0] - cell[0]), abs(pos[1] - cell[1])))
                    if max(abs(candidate[0] - cell[0]), abs(candidate[1] - cell[1])) > minimum:
                        center = candidate
                    else:
                        kind, amount, radius = "gold", self.settings.ruin_gold, 0
            self.generated_ruins[cell] = dict(kind=kind, amount=amount, center=center, radius=radius, used=False)
            reflected = (n - 1 - center[0], n - 1 - center[1]) if center is not None else None
            self.generated_ruins[mirror] = dict(kind=kind, amount=amount, center=reflected, radius=radius, used=False)

    def _reserve_start_resources(self, protected, pairs, mine_pairs):
        """Give each sufficiently spaced start the same two short mine routes.

        For normal maps the nearest mines are at clear_radius+1 steps, with
        no extra mines inside resource_radius. Reservation is symmetric and
        consumes the ordinary area*density quota, rather than adding objects.
        Tiny fixtures or deliberately scarce resources retain plain generation.
        """
        n = self.size
        radius, count = self.settings.resource_radius, self.settings.start_mine_count
        self.balanced_resources = False
        self.resource_guarantees = {}
        if self.settings.placement_mode != "legacy":
            return self._reserve_placed_resources(protected, pairs, mine_pairs)
        anchors = sorted(set(self.starts.values())
                         | {(n - 1 - r, n - 1 - c) for r, c in self.starts.values()})
        if not count or len(anchors) * count > mine_pairs * 2:
            return set(), set()
        if any(abs(r - rr) + abs(c - cc) <= 2 * radius
               for index, (r, c) in enumerate(anchors) for rr, cc in anchors[index + 1:]):
            return set(), set()
        allowed, reserved, selected = set(pairs), set(), set()
        distance = self.settings.start_clear_radius + 1
        for r, c in anchors:
            existing = sum(abs(rr - r) + abs(cc - c) <= radius for rr, cc in selected)
            for dr, dc in ((-distance, 0), (0, -distance), (0, distance), (distance, 0)):
                if existing >= count:
                    break
                cell = (r + dr, c + dc)
                mirror = (n - 1 - cell[0], n - 1 - cell[1])
                pair = tuple(sorted((cell, mirror)))
                if (cell in selected or not self.in_bounds(cell) or cell in protected
                        or mirror in protected or pair not in allowed):
                    continue
                reserved.add(pair)
                selected.update(pair)
                existing += 1
            if existing != count:
                return set(), set()
        if len(reserved) > mine_pairs:
            return set(), set()
        resource_zone = set()
        for r, c in anchors:
            resource_zone.update(
                (rr, cc) for rr in range(max(0, r - radius), min(n, r + radius + 1))
                for cc in range(max(0, c - radius), min(n, c + radius + 1))
                if abs(rr - r) + abs(cc - c) <= radius)
        self.balanced_resources = True
        self.resource_guarantees = {
            who: tuple(sorted(cell for cell in selected
                              if abs(cell[0] - r) + abs(cell[1] - c) <= radius))
            for who, (r, c) in self.starts.items()}
        return reserved, resource_zone

    def _reserve_placed_resources(self, protected, pairs, mine_pairs):
        """A bounded exact quota search, retaining central terrain symmetry.

        Odd player counts need not have mirror-paired starts. Mine pairs may
        therefore serve one or two real start zones; virtual mirror starts do
        not receive an independent quota.
        """
        radius, count = self.settings.resource_radius, self.settings.start_mine_count
        starts = tuple(self.starts.values())
        if not count or not self.mine_density or mine_pairs * 2 < len(starts) * count:
            return set(), set()
        zones = []
        for r, c in starts:
            zones.append({(rr, cc)
                          for rr in range(max(0, r - radius), min(self.size, r + radius + 1))
                          for cc in range(max(0, c - radius), min(self.size, c + radius + 1))
                          if abs(rr - r) + abs(cc - c) <= radius})
        candidates = []
        for pair in pairs:
            adds = tuple(sum(cell in zone for cell in pair) for zone in zones)
            if not any(adds):
                continue
            distances = [abs(cell[0] - starts[i][0]) + abs(cell[1] - starts[i][1])
                         for i, zone in enumerate(zones) for cell in pair if cell in zone]
            candidates.append((pair, adds, max(distances), sum(distances)))
        candidates.sort(key=lambda item: (-sum(item[1]), item[2], item[3], item[0]))
        by_start = [[item for item in candidates if item[1][i]] for i in range(len(starts))]
        visits = 0

        def find(totals, selected):
            nonlocal visits
            visits += 1
            if visits > 4096 or len(selected) > mine_pairs:
                return None
            missing = [i for i, amount in enumerate(totals) if amount < count]
            if not missing:
                return selected
            feasible = {}
            for i in missing:
                feasible[i] = [item for item in by_start[i]
                               if item[0] not in selected
                               and all(total + add <= count for total, add in zip(totals, item[1]))]
            i = min(missing, key=lambda actor: len(feasible[actor]))
            for pair, adds, _, _ in feasible[i]:
                answer = find(tuple(total + add for total, add in zip(totals, adds)), selected | {pair})
                if answer is not None:
                    return answer
            return None

        reserved = find((0,) * len(starts), set())
        if reserved is None:
            raise ValueError("Не удалось разместить одинаковые стартовые ресурсы в выбранной конфигурации.")
        selected = {cell for pair in reserved for cell in pair}
        self.balanced_resources = True
        self.resource_guarantees = {who: tuple(sorted(selected & zone))
                                    for who, zone in zip(self.faction_ids, zones)}
        return reserved, set().union(*zones)

    def _repair_start_routes(self):
        """At most eight short, symmetric corridors plus resource approaches."""
        def open_path(source, target):
            r, c = source
            points = [source]
            while r != target[0]:
                r += 1 if r < target[0] else -1
                points.append((r, c))
            while c != target[1]:
                c += 1 if c < target[1] else -1
                points.append((r, c))
            for r, c in points:
                for rr, cc in ((r, c), (self.size - 1 - r, self.size - 1 - c)):
                    if self.terrain[rr][cc] == WATER:
                        self.terrain[rr][cc] = BRIDGE
                    elif self.terrain[rr][cc] == MOUNTAIN:
                        self.terrain[rr][cc] = PLAIN
                        self.repaired_mountains += 1

        for who, region in self.start_cells.items():
            candidates = [(abs(a[0] - b[0]) + abs(a[1] - b[1]), a, b)
                          for other, foreign in self.start_cells.items() if other != who
                          for a in region for b in foreign]
            _, source, target = min(candidates)
            open_path(source, target)
            for mine in self.resource_guarantees.get(who, ()):
                open_path(self.starts[who], mine)

    def reachable(self, start: Cell | None = None) -> set[Cell]:
        start = next(iter(self.starts.values())) if start is None else tuple(start)
        if not self.is_passable(start):
            return set()
        reached, queue = {start}, deque([start])
        while queue:
            r, c = queue.popleft()
            for cell in self.neighbors(r, c):
                if cell not in reached:
                    reached.add(cell)
                    queue.append(cell)
        return reached

    def _repair_connectivity(self):
        """One generation plus bounded 0–1 BFS; removal remains symmetric."""
        n = self.size
        reached = self.reachable()
        self.repaired_mountains = 0
        if len(reached) == sum(t not in {MOUNTAIN, WATER} for row in self.terrain for t in row):
            return
        total = n * n
        distances, parents = [total + 1] * total, [-1] * total
        sr, sc = next(iter(self.starts.values()))
        origin = sr * n + sc
        distances[origin] = 0
        queue = deque([origin])
        while queue:
            index = queue.popleft()
            r, c = divmod(index, n)
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = r + dr, c + dc
                if not (0 <= nr < n and 0 <= nc < n):
                    continue
                nxt = nr * n + nc
                cost = int(not self.is_passable((nr, nc)))
                distance = distances[index] + cost
                if distance < distances[nxt]:
                    distances[nxt], parents[nxt] = distance, index
                    if cost:
                        queue.append(nxt)
                    else:
                        queue.appendleft(nxt)
        traced = {r * n + c for r, c in reached}
        for r in range(n):
            for c in range(n):
                if not self.is_passable((r, c)):
                    continue
                index = r * n + c
                while index not in traced and index != -1:
                    traced.add(index)
                    rr, cc = divmod(index, n)
                    if not self.is_passable((rr, cc)):
                        for mr, mc in ((rr, cc), (n - 1 - rr, n - 1 - cc)):
                            if self.terrain[mr][mc] == WATER:
                                self.terrain[mr][mc] = BRIDGE
                            elif self.terrain[mr][mc] == MOUNTAIN:
                                self.terrain[mr][mc] = PLAIN
                                self.repaired_mountains += 1
                    index = parents[index]

    def base_cell_income(self, r, c):
        terrain = self.terrain[r][c]
        if terrain in {MOUNTAIN, WATER}:
            return 0
        if terrain == FOREST:
            return self.settings.forest_income
        if terrain == SWAMP:
            return self.settings.swamp_income
        return self.settings.mine_income if terrain == MINE else self.settings.plain_income

    def cell_income(self, r, c):
        if not self._economy_bound:
            return 0 if self._pillage.get((r, c), {}).get("remaining", 0) > 0 else self.base_cell_income(r, c)
        from .economy import refresh
        refresh(self)
        owner = self.owner[r][c]
        if owner in self._cell_incomes:
            return self._cell_incomes[owner].get((r, c), 0)
        if self.settings.supply_enabled:
            return 0
        return 0 if self._pillage.get((r, c), {}).get("remaining", 0) > 0 else self.base_cell_income(r, c)

    def rebuild_statistics(self, *, refresh_economy=True):
        self._intel_epoch += 1
        self.territories = {who: set() for who in self.faction_ids}
        self.income = {who: 0 for who in self.faction_ids}
        for r in range(self.size):
            for c in range(self.size):
                who = self.owner[r][c]
                if who is NEUTRAL:
                    continue
                if who not in self.territories:
                    raise ValueError(f"В карте неизвестная сторона: {who!r}")
                self.territories[who].add((r, c))
                self.income[who] += self.base_cell_income(r, c)
        from .armies import migrate_scalar_armies
        migrate_scalar_armies(self)
        self._troop_totals = {actor: sum(self.power[r][c] for r, c in cells)
                              for actor, cells in self.territories.items()}
        from .economy import invalidate, refresh
        invalidate(self, connectivity=True)
        if refresh_economy:
            refresh(self)

    def set_owner(self, r, c, who):
        if not self.in_bounds((r, c)):
            raise ValueError("Клетка находится за пределами карты.")
        if who is not NEUTRAL and (isinstance(who, bool) or who not in self.territories):
            raise ValueError("Неизвестный владелец клетки.")
        old = self.owner[r][c]
        if old == who:
            return
        income = self.cell_income(r, c)
        if old in self.territories:
            self.territories[old].discard((r, c))
            self.income[old] -= income
        if who in self.territories:
            self.territories[who].add((r, c))
            self.income[who] += income
        from .armies import count_troops
        troops = count_troops(self.armies.get((r, c), ()))
        if old in self._troop_totals:
            self._troop_totals[old] -= troops
        if who in self._troop_totals:
            self._troop_totals[who] += troops
        for actor in (old, who):
            if actor in self._owned_path_versions:
                self._owned_path_versions[actor] += 1
        self.owner[r][c] = who
        from .armies import legacy_set_power
        legacy_set_power(self, (r, c), self.power[r][c])
        from .economy import invalidate
        invalidate(self, (old, who), connectivity=True)
        self._intel_deltas.append(("owner", (r, c), old, who))
        self.dirty_cells.add((r, c))
        self.world_revision += 1

    def set_power(self, r, c, power):
        if not self.in_bounds((r, c)) or isinstance(power, bool) or not isinstance(power, int) or power < 0:
            raise ValueError("Некорректная клетка или численность армии.")
        old = self.power[r][c]
        self.power[r][c] = power
        from .armies import legacy_set_power
        legacy_set_power(self, (r, c), power)
        if old != power:
            self._intel_deltas.append(("power", (r, c), old, power))
        self.dirty_cells.add((r, c))

    def neighbors(self, r, c):
        return [(r + dr, c + dc) for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1))
                if self.is_passable((r + dr, c + dc))]

    def has_adjacent_owner(self, r, c, who):
        return any(self.owner[nr][nc] == who for nr, nc in self.neighbors(r, c))

    def best_attacker(self, r, c, who):
        candidates = [(nr, nc) for nr, nc in self.neighbors(r, c)
                      if self.owner[nr][nc] == who and self.power[nr][nc] > 1]
        return max(candidates, key=lambda p: self.power[p[0]][p[1]]) if candidates else None

    def calc_income(self, who):
        from .economy import refresh
        refresh(self)
        return self.income.get(who, 0)

    def supply_base_income(self, who):
        from .economy import refresh
        refresh(self)
        return self._income_articles.get(who, {}).get("supplied_base_income", 0)

    def count_cells(self, who):
        return len(self.territories.get(who, ()))


class GameState:
    def __init__(self, board: BoardModel, settings: GameSettings | None = None,
                 factions=None, turn_order=None, current_index=0, round_number=1,
                 turn_number=1, revision=0, events=None, rng_ai=None, phase=None, *, defer_economy=False):
        self.board = board
        self.settings = settings or board.settings
        if self.settings != board.settings:
            raise ValueError("Настройки состояния и карты должны совпадать.")
        if factions is None:
            factions = [Faction(who, f"Сторона {index + 1}", "human" if index == 0 else "bot",
                                self.settings.initial_gold, self.settings.ai_difficulty,
                                self.settings.ai_personality, board.starts.get(who))
                        for index, who in enumerate(board.faction_ids)]
        if isinstance(factions, Mapping):
            self.factions = dict(factions)
            if any(not isinstance(value, Faction) or key != value.id for key, value in self.factions.items()):
                raise ValueError("Ключ стороны должен совпадать с Faction.id.")
        else:
            items = list(factions)
            if any(not isinstance(faction, Faction) for faction in items):
                raise ValueError("Стороны должны быть экземплярами Faction.")
            self.factions = {faction.id: faction for faction in items}
            if len(items) != len(self.factions):
                raise ValueError("ID сторон повторяются.")
        if set(self.factions) != set(board.faction_ids):
            raise ValueError("Стороны состояния и карты должны совпадать.")
        self.turn_order = list(board.faction_ids if turn_order is None else turn_order)
        if len(self.turn_order) != len(self.factions) or set(self.turn_order) != set(self.factions):
            raise ValueError("Очередь ходов должна содержать каждую сторону ровно один раз.")
        if isinstance(current_index, bool) or not isinstance(current_index, int) or not 0 <= current_index < len(self.turn_order):
            raise ValueError("Текущий индекс хода находится вне очереди.")
        for value in (round_number, turn_number):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError("Номер раунда и хода должен быть положительным целым.")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
            raise ValueError("Ревизия должна быть неотрицательным целым.")
        self.current_index = current_index
        self.round_number, self.turn_number, self.revision = round_number, turn_number, revision
        self.events = list(events or ())
        if any(not isinstance(event, GameEvent) for event in self.events):
            raise ValueError("Журнал должен содержать GameEvent.")
        self.rng_ai = rng_ai if rng_ai is not None else random.Random(self.settings.seed)
        for who, faction in self.factions.items():
            if faction.start is None:
                faction.start = board.starts.get(who)
        self.phase = self.current_faction.controller if phase is None else phase
        if not isinstance(self.phase, str) or self.phase not in SAFE_PHASES:
            raise ValueError("Неподдерживаемая фаза игры.")
        for name, factory in STATE_EXTENSION_FIELDS.items():
            setattr(self, name, factory())
        self.readiness_turns[self.current_actor] = self.turn_number
        self.logistics_next_ids = dict.fromkeys(self.factions, 1)
        self._logistics_versions = dict.fromkeys(self.factions, 0)
        self._hire_versions = dict.fromkeys(self.factions, 0)
        from .turns import initialize_turn_baseline
        initialize_turn_baseline(self)
        self.ruins = copy.deepcopy(board.generated_ruins)
        if not defer_economy:
            self.bind_economy()

    def bind_economy(self):
        self.board._pillage = self.pillage
        self.board._ruins = self.ruins
        self.board._buildings = self.buildings
        if not self.buildings and self.board.towers:
            self.buildings.update((cell, "tower") for cell in self.board.towers)
        self.board.towers = {cell for cell, kind in self.buildings.items() if kind == "tower"}
        for actor in self.factions:
            self.capitals.setdefault(actor, self.board.starts.get(actor) if self.settings.supply_enabled else None)
        self.board._capitals = self.capitals
        self.board._economy_bound = True
        from .economy import invalidate
        invalidate(self.board, connectivity=True)
        self.refresh_economy()

    def refresh_economy(self):
        from .economy import refresh
        refresh(self.board)

    def mark_private_changed(self, actor, facet="hire"):
        _validate_id(actor)
        if actor not in self.factions or facet not in {"hire", "logistics"}:
            raise ValueError("Неизвестный раздел частных данных.")
        versions = self._logistics_versions if facet == "logistics" else self._hire_versions
        versions[actor] += 1

    def supplied_cells(self, actor):
        _validate_id(actor)
        if actor not in self.factions:
            raise ValueError("Неизвестная сторона снабжения.")
        self.refresh_economy()
        return self.board._supplied.get(actor, frozenset())

    def income_breakdown(self, actor):
        _validate_id(actor)
        if actor not in self.factions:
            raise ValueError("Неизвестная сторона экономики.")
        self.refresh_economy()
        return dict(self.board._income_articles[actor])

    def preview_building_income(self, actor, cell, kind):
        from .economy import preview_building_income
        return preview_building_income(self, actor, cell, kind)

    def set_building(self, cell, kind):
        cell = tuple(cell)
        if not self.board.is_passable(cell) or self.board.owner[cell[0]][cell[1]] is NEUTRAL:
            raise ValueError("Здание должно находиться в занятом проходимом секторе.")
        if kind is not None and (not isinstance(kind, str) or kind not in BUILDING_TYPES):
            raise ValueError("Неизвестное здание.")
        if self.settings.rules_version == 1 and kind not in {None, "tower"}:
            raise ValueError("В этих правилах здание не поддерживается.")
        if kind is None:
            self.buildings.pop(cell, None)
        else:
            self.buildings[cell] = kind
        if kind == "tower":
            self.board.towers.add(cell)
        else:
            self.board.towers.discard(cell)
        from .economy import invalidate
        invalidate(self.board, (self.board.owner[cell[0]][cell[1]],))
        self.mark_object_changed(cell)

    def begin_world_turn(self, actor):
        _validate_id(actor)
        if actor not in self.factions:
            raise ValueError("Неизвестная сторона начала хода.")
        result = {"losses": 0, "cells": (), "turn": self.turn_number}
        if self.world_turns.get(actor) == self.turn_number:
            return result
        self.world_turns[actor] = self.turn_number
        self.refresh_economy()
        changed = []
        if self.settings.isolation_attrition and self.settings.supply_enabled:
            for r, c in sorted(self.board.territories[actor] - self.supplied_cells(actor)):
                if self.board.power[r][c] > self.settings.min_garrison:
                    self.board.set_power(r, c, self.board.power[r][c] - 1)
                    changed.append((r, c))
        if changed:
            self.touch()
        result.update(losses=len(changed), cells=tuple(changed))
        return result

    def mark_object_changed(self, cell):
        cell = tuple(cell)
        if not self.board.in_bounds(cell):
            raise ValueError("Объект находится вне карты.")
        self.board._intel_deltas.append(("objects", cell, None, None))
        self.board.dirty_cells.add(cell)
        self.board.world_revision += 1
        self.touch()

    def set_pillage(self, cell, remaining, claimed=True):
        cell = tuple(cell)
        if (not self.board.in_bounds(cell) or type(remaining) is not int
                or not 0 <= remaining <= self.settings.pillage_turns or claimed is not True):
            raise ValueError("Некорректное состояние разграбления.")
        r, c = cell
        if not self.board.is_passable((r, c)):
            raise ValueError("Непроходимый сектор нельзя разграбить.")
        self.pillage[cell] = {"claimed": True, "remaining": remaining}
        self.board._pillage = self.pillage
        owner = self.board.owner[r][c]
        from .economy import invalidate
        invalidate(self.board, (owner,))
        self.refresh_economy()
        self.mark_object_changed(cell)

    def tick_pillage(self, actor):
        changes = []
        for cell, record in tuple(self.pillage.items()):
            if record["remaining"] > 0 and self.board.owner[cell[0]][cell[1]] == actor:
                before = record["remaining"]
                self.set_pillage(cell, before - 1)
                changes.append({"cell": cell, "before": before, "after": before - 1})
        return changes

    def validate_war(self):
        for cell, record in self.ruins.items():
            if (not self.board.is_passable(cell)
                    or not isinstance(record, dict)
                    or set(record) != {"kind", "amount", "center", "radius", "used"}
                    or record["kind"] not in {"gold", "reinforcement", "intel"}
                    or type(record["amount"]) is not int or not isinstance(record["used"], bool)
                    or type(record["radius"]) is not int):
                raise ValueError("Некорректные руины.")
            if record["kind"] == "intel":
                if (record["amount"] != 0 or record["radius"] != self.settings.ruin_intel_radius
                        or not self.board.in_bounds(record["center"])
                        or max(abs(record["center"][0] - cell[0]), abs(record["center"][1] - cell[1]))
                        <= self.settings.base_vision_radius + record["radius"]):
                    raise ValueError("Некорректная удалённая награда разведки.")
            else:
                expected = self.settings.ruin_gold if record["kind"] == "gold" else self.settings.ruin_reinforcements
                if record["amount"] != expected or record["center"] is not None or record["radius"] != 0:
                    raise ValueError("Некорректная фиксированная награда руин.")
        for cell, record in self.pillage.items():
            if (not self.board.is_passable(cell)
                    or not isinstance(record, dict) or set(record) != {"claimed", "remaining"}
                    or record["claimed"] is not True or type(record["remaining"]) is not int
                    or not 0 <= record["remaining"] <= self.settings.pillage_turns):
                raise ValueError("Некорректное сохранённое разграбление.")

    def validate_world(self):
        if any(cell in self.buildings and self.buildings[cell] != "tower" for cell in self.board.towers):
            raise ValueError("В секторе конфликтуют башня и другое здание.")
        if any(kind == "tower" and cell not in self.board.towers for cell, kind in self.buildings.items()):
            raise ValueError("Данные башни не согласованы с картой.")
        for cell, kind in self.buildings.items():
            if (not self.board.is_passable(cell) or self.board.owner[cell[0]][cell[1]] is NEUTRAL
                    or not isinstance(kind, str) or kind not in BUILDING_TYPES
                    or self.settings.rules_version == 1 and kind != "tower"):
                raise ValueError("Некорректное здание.")
        if self.capitals and set(self.capitals) != set(self.factions):
            raise ValueError("Список столиц не совпадает со сторонами.")
        if self.settings.supply_enabled and not self.capitals:
            raise ValueError("Не сохранены текущие столицы.")
        for actor, cell in self.capitals.items():
            _validate_id(actor)
            if actor not in self.factions or (cell is not None and (
                    not self.board.is_passable(cell) or self.board.owner[cell[0]][cell[1]] != actor)):
                raise ValueError("Некорректная текущая столица.")
            if self.settings.supply_enabled and bool(self.board.territories[actor]) != (cell is not None):
                raise ValueError("Столица не согласована с живой стороной.")
        for actor, token in self.world_turns.items():
            _validate_id(actor)
            if actor not in self.factions or type(token) is not int or not 1 <= token <= self.turn_number:
                raise ValueError("Некорректная фаза снабжения/истощения.")

    @classmethod
    def new_game(cls, settings=None, factions=None, *, seed=None):
        settings = settings or GameSettings()
        if seed is not None:
            settings = replace(settings, seed=seed)
        if settings.seed is None:
            settings = replace(settings, seed=secrets.randbits(64))
        if factions is None:
            factions = [Faction(PLAYER, "Вы", "human", settings.initial_gold,
                                settings.ai_difficulty, settings.ai_personality),
                        Faction(AI, "Противник", "bot", settings.initial_gold,
                                settings.ai_difficulty, settings.ai_personality)]
        items = list(factions.values()) if isinstance(factions, Mapping) else list(factions)
        if any(not isinstance(faction, Faction) for faction in items):
            raise ValueError("Стороны должны быть экземплярами Faction.")
        world_rng = random.Random(settings.seed)
        ai_rng = random.Random(f"AI:{type(settings.seed).__name__}:{settings.seed}"
                               if settings.seed is not None else None)
        board = BoardModel(settings=settings, faction_ids=tuple(f.id for f in items), rng=world_rng)
        starts = {f.id: f.start for f in items}
        if any(pos is not None for pos in starts.values()) and not all(pos is not None for pos in starts.values()):
            raise ValueError("Нужно задать старты всех сторон или выбрать автоматическую расстановку.")
        board.setup(starts if all(pos is not None for pos in starts.values()) else None)
        state = cls(board, settings, items, rng_ai=ai_rng)
        from .intel import ensure_intel
        ensure_intel(state)
        from .statistics import ensure_stats
        ensure_stats(state, game_id="g-" + uuid.uuid4().hex)
        return state

    @property
    def current_actor(self):
        return self.turn_order[self.current_index]

    current_faction_id = property(lambda self: self.current_actor)
    current_player_id = property(lambda self: self.current_actor)
    current_faction = property(lambda self: self.factions[self.current_actor])
    current_player = property(lambda self: self.current_faction)
    players = property(lambda self: self.factions)
    history = property(lambda self: self.events)
    turn = property(lambda self: self.turn_number)
    alive_ids = property(lambda self: tuple(who for who in self.turn_order if self.board.count_cells(who) > 0))
    alive_factions = property(lambda self: tuple(self.factions[who] for who in self.alive_ids))

    @property
    def winner(self):
        alive = self.alive_ids
        return alive[0] if len(alive) == 1 else None

    def advance_turn(self):
        if len(self.alive_ids) <= 1:
            return self.winner
        old = self.current_index
        for step in range(1, len(self.turn_order) + 1):
            index = (old + step) % len(self.turn_order)
            who = self.turn_order[index]
            if self.board.count_cells(who):
                self.round_number += (old + step) // len(self.turn_order)
                self.current_index = index
                self.turn_number += 1
                self.phase = self.factions[who].controller
                return who
        return None

    def touch(self):
        self.revision += 1
        return self.revision

    def validate_extensions(self):
        self.validate_war()
        self.validate_world()
        from .armies import validate_army_extensions
        validate_army_extensions(self)
        from .turns import validate_turn_extensions
        validate_turn_extensions(self)
        self.bind_economy()
        from .orders import validate_order_extensions
        validate_order_extensions(self)
        from .ai import validate_ai_memory
        validate_ai_memory(self)
        from .intel import validate_intel
        validate_intel(self)
        from .statistics import validate_statistics
        validate_statistics(self)
        if self.scenario:
            from .scenarios import validate_scenario
            validate_scenario(self)
        if self.phase == "finished" and self.winner is None and self.scenario.get("status") not in {"won", "lost"}:
            raise ValueError("Завершённая партия должна иметь победителя или терминальный учебный итог.")

    def emit(self, kind, actor=None, cell=None, payload=None):
        from .intel import event_views
        if type(actor) in (str, int) and actor in self.factions:
            if kind.startswith("logistics_"):
                self.mark_private_changed(actor, "logistics")
            elif kind in {"recruit", "recruit_undo", "undo_recruit", "hire_undo", "refund"}:
                self.mark_private_changed(actor, "hire")
        views = event_views(self, kind, actor, cell, payload or {},
                            getattr(self, "_knowledge_context", None))
        event = GameEvent(kind, actor, cell, payload or {}, views)
        self.events.append(event)
        self.touch()
        return event
