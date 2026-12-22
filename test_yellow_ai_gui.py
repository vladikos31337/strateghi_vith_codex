"""Tk execution/visibility tests of supplied AI plans, separate from brain QA."""
import copy
import json
import os
import tempfile
import time
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from strategy.main_menu import GameApplication
from strategy.model import BoardModel, GameState, Faction
from strategy.settings import GameSettings
from strategy.ai import AIPlan, AISnapshot, RouteCommand
from strategy.armies import add_recruit, army_at, remove_troops
from strategy.rules import Action, Rules
from strategy.statistics import ensure_stats
from strategy.intel import refresh_intel
from strategy import persistence as saves
from strategy import ai as ai_module
from strategy import ui as ui_module


@unittest.skipUnless(os.environ.get("NEIROSET_GUI_TESTS") == "1", "Explicit Tk GUI run required")
class YellowAIExecutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = tk.Tk(); self.root.attributes("-alpha", 0)
        self.errors = []
        self.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.app = GameApplication(self.root, save_dir=self.tmp.name, maximize=False)
        self.sound = patch.object(ui_module, "play_sound")
        self.info = patch.object(ui_module.messagebox, "showinfo")
        self.sound.start(); self.info.start()

    def tearDown(self):
        self.app.close()
        deadline = time.monotonic() + 8
        while self.root.tk.call("after", "info") and time.monotonic() < deadline:
            self.root.update(); time.sleep(.002)
        self.sound.stop(); self.info.stop()
        self.assertFalse(self.root.tk.call("after", "info"))
        self.tmp.cleanup()
        self.assertEqual(self.errors, [])

    def until(self, condition, timeout=8):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            self.root.update(); time.sleep(.002)
        self.assertTrue(condition(), self.app.status.get())

    @staticmethod
    def initial_state():
        cfg = GameSettings(map_size=16, seed="scripted-ui-ai", mountain_density=0, mine_density=0,
                           ruin_density=0, forest_density=0, swamp_density=0, river_density=0,
                           fog_enabled=True, base_vision_radius=0, supply_enabled=False,
                           upkeep_enabled=False, sound_enabled=False)
        board = BoardModel(settings=cfg, faction_ids=(0, 2))
        board.starts = {0: (0, 0), 2: (10, 10)}
        board.start_cells = {who: (cell,) for who, cell in board.starts.items()}
        for owner, cells in ((0, {(0, 0): 3, (10, 12): 5}),
                             (2, {(10, 8): 1, (10, 9): 1, (10, 10): 1, (10, 11): 1})):
            for cell, power in cells.items():
                board.set_owner(*cell, owner); board.set_power(*cell, power)
        state = GameState(board, factions=[Faction(0, "Человек", gold=7, start=(0, 0)),
                                           Faction(2, "Бот", "bot", gold=543210, start=(10, 10))], current_index=1)
        state.set_building((10, 10), "tower")
        add_recruit(state, 2, (10, 10), "archer", 4, provenance=False)
        ensure_stats(state); refresh_intel(state)
        return state

    @staticmethod
    def commands():
        return (Action("build_barracks", 2, target=(10, 9)),
                Action("recruit", 2, target=(10, 9), options={"unit_type": "archer"}),
                Action("set_logistics", 2, source=(10, 9), target=(10, 10), options={"reserve": {"infantry": 1}}),
                RouteCommand(2, (10, 9), (10, 11), 1, path=((10, 9), (10, 10), (10, 11)), composition={"archer": 1}),
                Action("shoot", 2, source=(10, 10), target=(10, 12)),
                Action("build_market", 2, target=(10, 8)))

    @classmethod
    def natural_state(cls):
        state = cls.initial_state()
        state.factions[2].gold = 0
        archers = tuple(group for group in army_at(state.board, (10, 10)) if group["type"] == "archer")
        remove_troops(state.board, (10, 10), archers)
        add_recruit(state, 2, (10, 10), "artillery", 4, provenance=False)
        refresh_intel(state)
        return state

    def accept_script(self, state, *, speed="fast"):
        settings = replace(state.settings, display_speed=speed)
        state.settings = state.board.settings = settings
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": 0})))
        session = self.app.session; session.autosave_enabled = False
        controller = session._turn_controller()
        memory = copy.deepcopy(state.ai_memory.get(2, {}))
        memory["qa_private_bank_goal"] = {"marker": "BOT_PRIVATE_98765", "cost": 98765,
                                          "treasury": 543210, "cell": (10, 9), "purpose": "SECRET_PURCHASE"}
        snapshot = AISnapshot.from_state(state, 2)
        plan = AIPlan.from_snapshot(snapshot, self.commands(), memory=memory,
                                    work_done=state.settings.ai_work_budget, stop_reason="BOT_PRIVATE_98765")
        self.assertTrue(controller.accept(plan))
        # A supplied final plan consumed this turn's allowance. Its remaining
        # queue is tested; no unplanned strategic pass may alter the scenario.
        controller.context["spent"], controller.context["remaining"] = controller.context["initial"], 0
        return session

    @staticmethod
    def canonical(state):
        document = json.loads(saves.dumps_game(state))
        def strip(value):
            if isinstance(value, dict):
                return {key: strip(item) for key, item in value.items()
                        if key not in {"display_speed", "sound_enabled"}}
            if isinstance(value, list):
                return [strip(item) for item in value]
            return value
        return strip(document)

    def assert_private_interface(self):
        session = self.app.session
        content = " ".join(str(widget.cget("text")) for widget in
                           (session.status_lbl, session.hint_lbl, session.gold_lbl, session.score_lbl))
        content += " ".join(item["text"] for item in session.float_texts)
        content += session.finance_text.get() + session.undo_reason.get()
        content += session.panels.inspector_text.get() + session.panels.economy_text.get()
        content += " ".join(session.canvas.itemcget(item, "text") for item in session.canvas.find_all()
                            if session.canvas.type(item) == "text")
        for secret in ("BOT_PRIVATE_98765", "98765", "543210", "SECRET_PURCHASE"):
            self.assertNotIn(secret, content)
        self.assertEqual(session.viewer_id, 0)
        self.assertNotIn((10, 9), session._view().buildings)
        self.assertEqual(session._minimap_raster.rows[10][9], b"\0\0\0")

    def test_generic_new_bot_queue_is_private_and_normal_fast_physics_identical(self):
        baseline = saves.dumps_game(self.initial_state())
        completed = []
        for speed in ("normal", "fast"):
            state = saves.loads_game(baseline).state
            session = self.accept_script(state, speed=speed)
            with patch.object(ai_module, "iter_ai_plan", side_effect=AssertionError("Supplied queue must resume exactly")):
                self.app.resume()
                self.until(lambda: not session.ai_busy)
            self.assertEqual((state.current_actor, state.turn_number, state.factions[0].gold), (0, 2, 9))
            self.assertEqual(state.factions[2].gold, 543210 - 8 - 3 - 10)
            self.assertEqual((state.buildings[(10, 9)], state.buildings[(10, 8)]), ("barracks", "market"))
            self.assertEqual(state.board.power[10][12], 3)
            self.assertEqual(sum(event.kind == "recruit" and event.actor == 2 for event in state.events), 1)
            self.assertEqual(sum(event.kind == "shoot" and event.actor == 2 for event in state.events), 1)
            self.assertEqual(len(state.logistics[2]), 1)
            self.assert_private_interface()
            completed.append(self.canonical(state))
        self.assertEqual(completed[0], completed[1])

    def test_pause_midroute_save_restart_load_continues_new_commands_once(self):
        state = self.initial_state()
        session = self.accept_script(state)
        with patch.object(session, "_schedule_ai_run"):
            self.app.resume()
            for _ in range(4):
                session._run_ai_step(generation=session._generation)
        self.assertEqual(state.ai_memory[2]["pending_plan"]["cursor"], 4)
        session._cancel_after("_orders_after")
        session._orders_tick(session._generation, state)
        session._cancel_after("_orders_after")
        self.assertTrue(session.orders.active)
        self.app.show_pause()
        path = Path(self.tmp.name) / "bot-special-midroute.json"
        self.assertTrue(self.app.save_session(path))
        self.until(lambda: path.exists() and not self.app._io_coordinator.jobs)
        old_generation, old_token = session._generation, session._ai_turn_token
        replacement = self.initial_state(); replacement.current_index = 0; replacement.phase = "human"
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(replacement, {}), source="new"))
        session._run_ai_step(generation=old_generation, token=old_token)
        self.assertIs(session.state, replacement)
        self.app.load_path(path)
        self.until(lambda: session.state is not replacement)
        restored = session.state
        self.assertEqual(restored.ai_memory[2]["pending_plan"]["cursor"], 4)
        self.assertEqual(restored.ai_memory[2]["turn_context"]["remaining"], 0)
        timer = session._orders_after
        session._orders_tick(old_generation, state)
        self.assertEqual(session._orders_after, timer)
        with patch.object(ai_module, "iter_ai_plan", side_effect=AssertionError("Remaining accepted special commands must resume")):
            self.app.resume()
            self.until(lambda: not session.ai_busy)
        self.assertEqual(restored.factions[2].gold, 543210 - 8 - 3 - 10)
        self.assertEqual(sum(event.kind == "recruit" and event.actor == 2 for event in restored.events), 1)
        self.assertEqual(sum(event.kind == "shoot" and event.actor == 2 for event in restored.events), 1)
        self.assertEqual(restored.board.power[10][12], 3)
        self.assertEqual(restored.factions[0].gold, 9)
        self.assert_private_interface()

    def test_natural_shot_mixed_turn_normal_fast_have_identical_physics_and_rng(self):
        initial = self.natural_state()
        self.assertGreaterEqual(len({group["type"] for group in army_at(initial.board, (10, 10))}), 2)
        baseline = saves.dumps_game(initial)
        completed, kinds = [], []
        for speed in ("normal", "fast"):
            state = saves.loads_game(baseline).state
            settings = replace(state.settings, display_speed=speed)
            state.settings = state.board.settings = settings
            self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": 0})))
            game = self.app.session; game.autosave_enabled = False
            accepted = []
            real_accept = ai_module.accept_plan
            def accept(current, plan):
                result = real_accept(current, plan)
                if result:
                    accepted.extend(command.kind for command in plan.commands)
                return result
            with patch.object(ai_module, "accept_plan", side_effect=accept):
                self.app.resume()
                self.until(lambda: not game.ai_busy)
            self.assertIn("shoot", accepted, "The natural planner must use this legal useful ready artillery")
            self.assertIn("attack", accepted, "The real ranged advantage should be followed by a useful melee")
            self.assertTrue(any(event.kind == "shoot" and event.actor == 2 for event in state.events))
            self.assertEqual(state.board.owner[10][12], 2)
            self.assertEqual(sum(group["count"] for group in army_at(state.board, (10, 12))), state.board.power[10][12])
            self.assertEqual((state.current_actor, state.turn_number), (0, 2))
            self.assertEqual(sum(event.kind == "turn" and event.actor == 0 for event in state.events), 1)
            self.assert_private_interface()
            kinds.append(accepted)
            completed.append(self.canonical(state))
        self.assertEqual(kinds[0], kinds[1])
        self.assertEqual(completed[0], completed[1])
        print(f"\nNatural UI command sequence, both speeds: {kinds[0]}")

    def test_natural_accepted_queue_format_toggle_checkpoint_restart_resume(self):
        state = self.natural_state()
        self.assertTrue(self.app.install_candidate(saves.LoadedGame(state, {"viewer_id": 0})))
        game = self.app.session; game.autosave_enabled = False
        accepted, real_accept = [], ai_module.accept_plan
        def accept(current, plan):
            result = real_accept(current, plan)
            if result:
                accepted.append((game._planning_serial, tuple(plan.commands)))
            return result
        with patch.object(ai_module, "accept_plan", side_effect=accept), patch.object(game, "_schedule_ai_run"):
            self.app.resume()
            serial = game._planning_serial
            game.set_display_options(speed="fast", sound=False)
            self.until(lambda: bool(accepted))
        self.assertEqual(accepted[0][0], serial)
        self.assertTrue(accepted[0][1])
        self.assertEqual(state.ai_memory[2]["pending_plan"]["cursor"], 0)
        self.app.show_pause()
        path = Path(self.tmp.name) / "natural-accepted.json"
        self.assertTrue(self.app.save_session(path))
        remaining, rng = state.ai_memory[2]["turn_context"]["remaining"], state.rng_ai.getstate()
        self.app.resume(); self.until(lambda: not game.ai_busy)
        uninterrupted = self.canonical(state)
        old_generation, old_token, old_serial = game._generation, game._ai_turn_token, game._planning_serial
        replacement = self.initial_state(); replacement.current_index = 0; replacement.phase = "human"
        self.app.install_candidate(saves.LoadedGame(replacement, {}), source="new")
        game._plan_ai_step(old_generation, old_token, old_serial)
        self.assertIs(game.state, replacement)
        self.app.load_path(path)
        self.until(lambda: game.state is not replacement)
        self.assertEqual(game.state.ai_memory[2]["pending_plan"]["cursor"], 0)
        self.assertEqual(game.state.ai_memory[2]["turn_context"]["remaining"], remaining)
        self.assertEqual(game.state.rng_ai.getstate(), rng)
        self.app.resume(); self.until(lambda: not game.ai_busy)
        self.assertEqual(self.canonical(game.state), uninterrupted)
        self.assert_private_interface()
