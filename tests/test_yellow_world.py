"""GEN5 world, supply, version and private projection regressions."""

import copy
import json
import unittest
from collections import Counter, deque
from dataclasses import replace
from unittest.mock import patch

from strategy.ai import AISnapshot
from strategy.intel import cache_stats, view_for
from strategy.model import BoardModel, Faction, GameState, placement_distance_band
from strategy.orders import find_route
from strategy.persistence import SaveError, dumps_game, loads_game, snapshot_for_save
from strategy.settings import BRIDGE, FOREST, MINE, MOUNTAIN, SWAMP, WATER, GameSettings


def bfs(board, sources):
    result, queue = {cell: 0 for cell in sources}, deque(sources)
    while queue:
        r, c = queue.popleft()
        for nr, nc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
            if (0 <= nr < board.size and 0 <= nc < board.size
                    and board.terrain[nr][nc] not in {MOUNTAIN, WATER} and (nr, nc) not in result):
                result[nr, nc] = result[r, c] + 1
                queue.append((nr, nc))
    return result


def position(*, attrition=False, fog=True, size=12, ids=(0, "enemy")):
    settings = GameSettings(map_size=size, seed=17, supply_enabled=True,
                            isolation_attrition=attrition, fog_enabled=fog,
                            base_vision_radius=0, ruin_density=0)
    b = BoardModel(settings=settings, faction_ids=ids)
    b.starts = {who: (1, 1) if i == 0 else (size - 1, size - i) for i, who in enumerate(ids)}
    b.start_cells = {who: (cell,) for who, cell in b.starts.items()}
    for who, cell in b.starts.items():
        b.set_owner(*cell, who)
        b.set_power(*cell, 3)
    b.rebuild_statistics()
    return GameState(b, factions=[Faction(who, str(who), "human" if i == 0 else "bot")
                                 for i, who in enumerate(ids)])


class YellowWorldTests(unittest.TestCase):
    matrix_measurements = []

    def test_gen5_all_sizes_counts_presets_real_water_routes_and_equal_resources(self):
        measured = []
        for size in (64, 100, 150):
            for count in range(2, 9):
                previous = None
                for preset in ("close", "normal", "far"):
                    with self.subTest(size=size, count=count, preset=preset):
                        cfg = GameSettings(map_size=size, seed="GEN5-paths", placement_mode=preset,
                                           start_mode="district", forest_density=.08,
                                           swamp_density=.04, river_density=.015, supply_enabled=True)
                        b = BoardModel(settings=cfg, faction_ids=tuple(range(count)))
                        b.setup()
                        histogram = Counter(t for row in b.terrain for t in row)
                        self.assertGreater(histogram[WATER], 0)
                        self.assertGreater(histogram[BRIDGE], 0)
                        self.assertEqual(histogram[FOREST], round(size * size * .08 / 2) * 2)
                        self.assertEqual(histogram[SWAMP], round(size * size * .04 / 2) * 2)
                        self.assertTrue(b.balanced_resources)
                        band = placement_distance_band(size, count, preset)
                        distances = []
                        for who, cells in b.start_cells.items():
                            paths = bfs(b, cells)
                            foreign = [cell for other, region in b.start_cells.items() if other != who for cell in region]
                            nearest = min(paths[cell] for cell in foreign)
                            self.assertLessEqual(band["min"], nearest)
                            self.assertLessEqual(nearest, band["max"])
                            distances.append(nearest)
                            sr, sc = b.starts[who]
                            base_paths = bfs(b, [b.starts[who]])
                            mines = {cell for cell, length in base_paths.items()
                                     if length <= cfg.resource_radius and b.terrain[cell[0]][cell[1]] == MINE}
                            self.assertEqual(mines, set(b.resource_guarantees[who]))
                            self.assertEqual(len(mines), 2)
                            self.assertEqual(len(paths), size * size - histogram[MOUNTAIN] - histogram[WATER])
                            for r in range(sr - 2, sr + 3):
                                for c in range(sc - 2, sc + 3):
                                    self.assertEqual(b.terrain[r][c], 0)
                        if previous is not None:
                            self.assertLess(previous, min(distances))
                        previous = max(distances)
                        for r in range(size):
                            for c in range(size):
                                self.assertEqual(b.terrain[r][c], b.terrain[size - 1 - r][size - 1 - c])
                        measured.append(dict(size=size, factions=count, preset=preset,
                                             minimum=min(distances), maximum=max(distances),
                                             water=histogram[WATER], crossings=histogram[BRIDGE]))
        type(self).matrix_measurements = measured

    def test_water_and_bridge_use_the_same_route_and_supply_gate(self):
        s = position()
        b = s.board
        for cell in ((1, 2), (1, 3), (2, 1)):
            b.set_owner(*cell, 0)
            b.set_power(*cell, 2)
        b.set_terrain(1, 2, BRIDGE)
        self.assertEqual(find_route(s, 0, (1, 1), (1, 3)), [(1, 1), (1, 2), (1, 3)])
        self.assertIn((1, 3), s.supplied_cells(0))
        b.set_owner(1, 2, None)
        b.set_power(1, 2, 0)
        b.set_terrain(1, 2, WATER)
        self.assertFalse(b.is_passable((1, 2)))
        self.assertNotIn((1, 2), b.neighbors(1, 1))
        self.assertIsNone(find_route(s, 0, (1, 1), (1, 3)))
        self.assertNotIn((1, 3), s.supplied_cells(0))
        self.assertEqual(b.cell_income(1, 3), 0)

    def test_power_and_idle_views_do_not_rebuild_economic_or_vision_geometry(self):
        s = position(ids=(0, "a", "b", "c", "d", "e", "f", "g"))
        view_for(s, 0)
        before = copy.deepcopy(s.intel)
        geometry, economic = cache_stats(s), s.board._supply_rebuilds
        for _ in range(100):
            view_for(s, 0)
        self.assertEqual(s.intel, before)
        self.assertEqual(cache_stats(s), geometry)
        self.assertEqual(s.board._supply_rebuilds, economic)
        s.board.set_power(1, 1, 9)
        self.assertEqual(view_for(s, 0).power[1][1], 9)
        self.assertEqual(s.board._supply_rebuilds, economic)

    def test_attrition_roundtrip_is_once_and_private_and_default_is_off(self):
        s = position(attrition=True)
        s.board.set_owner(5, 5, 0)
        s.board.set_power(5, 5, 4)
        self.assertEqual(s.begin_world_turn(0)["losses"], 1)
        self.assertEqual(s.board.power[5][5], 3)
        event = s.emit("attrition", 0, None, {"cells": ((5, 5),), "losses": 1})
        self.assertEqual(event.for_faction("enemy").kind, "hidden")
        clone = loads_game(dumps_game(s)).state
        self.assertEqual(clone.begin_world_turn(0)["losses"], 0)
        self.assertEqual(clone.board.power[5][5], 3)
        clone.turn_number += 2
        self.assertEqual(clone.begin_world_turn(0)["losses"], 1)
        off = position()
        off.board.set_owner(5, 5, 0)
        off.board.set_power(5, 5, 4)
        self.assertEqual(off.begin_world_turn(0)["losses"], 0)
        self.assertEqual(off.board.power[5][5], 4)

    def test_hidden_building_and_foreign_capital_supply_never_enter_view_or_snapshot(self):
        s = position()
        enemy = s.board.starts["enemy"]
        before = AISnapshot.from_state(s, 0)
        s.set_building(enemy, "fort")
        after = AISnapshot.from_state(s, 0)
        self.assertEqual(before.buildings, after.buildings)
        self.assertNotIn(enemy, after.buildings)
        self.assertEqual(after.capital, (1, 1))
        self.assertEqual(after.supplied, frozenset({(1, 1)}))
        self.assertIsNone(view_for(s, 0).cell(*enemy).supplied)
        self.assertIsNone(view_for(s, 0).cell(*enemy).capital)

    def test_legacy_format_without_new_fields_keeps_saved_disabled_systems_and_tower(self):
        cfg = GameSettings(map_size=12, seed=2, rules_version=1, generator_version=2, save_version=1,
                           fog_enabled=False, ruin_density=0)
        b = BoardModel(settings=cfg)
        for who, cell in b.starts.items():
            b.set_owner(*cell, who)
            b.set_power(*cell, 3)
        b.towers.add((0, 0))
        b.rebuild_statistics()
        s = GameState(b)
        document = json.loads(dumps_game(s))
        document["save_version"] = 1
        for key in ("forest_density", "swamp_density", "river_density", "forest_income", "swamp_income",
                    "forest_defense_bonus", "fort_defense_bonus", "fort_cost", "barracks_cost", "market_cost",
                    "swamp_capture_multiplier", "supply_enabled", "isolation_attrition", "placement_mode"):
            document["settings"].pop(key)
        for key in ("buildings", "capitals", "world_turns"):
            document["extensions"].pop(key)
        with patch.object(BoardModel, "setup", side_effect=AssertionError("regeneration")):
            loaded = loads_game(json.dumps(document)).state
        self.assertEqual((loaded.settings.rules_version, loaded.settings.generator_version), (1, 2))
        self.assertFalse(loaded.settings.supply_enabled)
        self.assertFalse(loaded.settings.isolation_attrition)
        self.assertEqual(loaded.buildings[(0, 0)], "tower")
        self.assertEqual(loaded.board.terrain, b.terrain)
        self.assertEqual(loaded.turn_number, 1)

    def test_invalid_building_capital_and_phase_token_cannot_be_saved(self):
        for corrupt in (lambda s: s.buildings.update({(1, 1): "castle"}),
                        lambda s: (s.set_building((1, 1), "fort"), s.board.towers.add((1, 1))),
                        lambda s: s.capitals.update({0: (11, 11)}),
                        lambda s: s.world_turns.update({0: s.turn_number + 1})):
            s = position()
            corrupt(s)
            with self.assertRaises(SaveError):
                dumps_game(s)

    def test_detached_snapshot_preserves_world_fields_and_ignores_live_mutation(self):
        s = position()
        s.set_building((1, 1), "market")
        s.begin_world_turn(0)
        old_rng = s.rng_ai.getstate()
        clone = snapshot_for_save(s)
        old_gold = clone.factions[0].gold
        s.set_building((1, 1), "fort")
        s.factions[0].gold += 90
        s.board.set_power(1, 1, 20)
        loaded = loads_game(dumps_game(clone)).state
        self.assertEqual(loaded.buildings[(1, 1)], "market")
        self.assertEqual(loaded.board.power[1][1], 3)
        self.assertEqual(loaded.factions[0].gold, old_gold)
        self.assertEqual(loaded.world_turns, clone.world_turns)
        self.assertEqual(loaded.rng_ai.getstate(), old_rng)

    def test_market_preview_is_pure_even_with_dirty_caches_and_matches_actual(self):
        s = position()
        b = s.board
        for cell, terrain in (((1, 2), MINE), ((2, 1), FOREST), ((2, 2), 0)):
            b.set_owner(*cell, 0)
            b.set_power(*cell, 1)
            b.set_terrain(*cell, terrain)
        before = copy.deepcopy(b.__dict__)
        rng_before, events_before, gold_before = s.rng_ai.getstate(), list(s.events), s.factions[0].gold
        preview = s.preview_building_income(0, (1, 1), "market")
        self.assertEqual(preview["delta"], 4)
        self.assertEqual(preview["before"], 5)
        self.assertEqual(preview["after"], 9)
        for key, value in before.items():
            if key != "rng":
                self.assertEqual(b.__dict__[key], value, key)
        self.assertEqual(b.rng.getstate(), before["rng"].getstate())
        self.assertEqual((s.rng_ai.getstate(), s.events, s.factions[0].gold),
                         (rng_before, events_before, gold_before))
        s.set_building((1, 1), "market")
        self.assertEqual(b.calc_income(0), preview["after"])
        s.set_pillage((1, 1), 3)
        self.assertEqual(s.preview_building_income(0, (1, 2), "market")["delta"], 1)


if __name__ == "__main__":
    unittest.main()
