"""Real authorized-view pixel equivalence, including skipped projections."""
import unittest

from strategy.intel import view_for
from strategy.model import BoardModel, Faction, GameState
from strategy.persistence import dumps_game
from strategy.rendering import WorldRaster
from strategy.rules import Action, Rules
from strategy.settings import GameSettings


class IncrementalRasterTests(unittest.TestCase):
    def state(self, *, fog=False, supply=False):
        value = GameState.new_game(GameSettings(map_size=16, seed=17, fog_enabled=fog,
            mountain_density=0, mine_density=0, ruin_density=0, supply_enabled=supply),
            factions=[Faction(0, "Own"), Faction("enemy", "Enemy", "bot")])
        value.factions[0].gold = 100
        return value

    def equivalent(self, raster, view, **options):
        raster.sync(view, **options)
        fresh = WorldRaster()
        fresh.sync(view, **options)
        self.assertEqual(raster.rows, fresh.rows)
        self.assertEqual(raster.ppm(250, 180, .25, .75, 12.3), fresh.ppm(250, 180, .25, .75, 12.3))

    def test_local_objects_and_skipped_projections_match_a_full_raster(self):
        state = self.state()
        raster = WorldRaster()
        raster.sync(view_for(state, 0), viewer=0)
        self.assertTrue(Rules().apply(state, Action("capture", 0, target=(0, 1))).ok)
        view_for(state, 0)  # A panel consumed this projection before the map.
        self.assertTrue(Rules().apply(state, Action("build_tower", 0, target=(0, 1))).ok)
        view_for(state, 0)
        self.assertTrue(Rules().apply(state, Action("recruit", 0, target=(0, 0))).ok)
        latest = view_for(state, 0)
        self.assertNotIn((0, 1), latest.dirty_cells)
        before = dumps_game(state)
        self.equivalent(raster, latest, viewer=0)
        self.assertEqual(dumps_game(state), before)
        self.assertEqual(raster.full_build_count, 1)
        self.assertLess(raster.cell_updates, 16 * 16 * 2)

    def test_raw_mutable_board_never_uses_its_live_reference_as_old_snapshot(self):
        board = BoardModel(settings=GameSettings(map_size=8, seed=17), faction_ids=(0, "enemy"))
        board.set_owner(2, 2, 0)
        raster = WorldRaster()
        raster.sync(board)
        previous = raster.rows[2][2]
        board.set_owner(2, 2, "enemy")
        self.equivalent(raster, board)
        self.assertNotEqual(raster.rows[2][2], previous)
        self.assertEqual(raster.full_build_count, 2)

    def test_viewer_layers_and_world_epoch_cannot_reuse_private_colors(self):
        state = self.state(fog=True)
        raster = WorldRaster()
        self.equivalent(raster, view_for(state, 0), viewer=0)
        self.equivalent(raster, view_for(state, "enemy"), viewer="enemy")
        self.assertEqual(raster.full_build_count, 2)
        self.equivalent(raster, view_for(state, "enemy"), viewer="enemy", resources=False)
        self.assertEqual(raster.full_build_count, 3)
        another = self.state(fog=True)
        self.equivalent(raster, view_for(another, "enemy"), viewer="enemy", resources=False)
        self.assertEqual(raster.full_build_count, 4)

    def test_supply_connection_and_known_threat_use_actual_changed_values(self):
        state = self.state(supply=True)
        state.board.set_owner(0, 3, 0)
        state.board.set_power(0, 3, 2)
        state.bind_economy()
        raster = WorldRaster()
        raster.sync(view_for(state, 0), viewer=0, supply=True)
        isolated = raster.rows[0][3]
        for cell in ((0, 1), (0, 2)):
            self.assertTrue(Rules().apply(state, Action("capture", 0, target=cell)).ok)
            view_for(state, 0)
        self.equivalent(raster, view_for(state, 0), viewer=0, supply=True)
        self.assertNotEqual(raster.rows[0][3], isolated)
        self.assertEqual(raster.full_build_count, 1)
        enemy = state.board.starts["enemy"]
        state.board.set_power(*enemy, 1)
        self.equivalent(raster, view_for(state, 0), viewer=0, threats=True, power_revision=1)
        before = raster.rows[enemy[0]][enemy[1]]
        state.board.set_power(*enemy, 4)
        self.equivalent(raster, view_for(state, 0), viewer=0, threats=True, power_revision=2)
        self.assertNotEqual(raster.rows[enemy[0]][enemy[1]], before)
