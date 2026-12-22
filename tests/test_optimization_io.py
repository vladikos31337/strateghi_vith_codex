"""Capture isolation, bounded writer lifetime and discarded load jobs."""
import tempfile
import gc
from concurrent.futures import CancelledError, ThreadPoolExecutor
from unittest.mock import patch
import time
import unittest
from pathlib import Path
from threading import Event

from strategy.io_coordinator import SaveCoordinator
from strategy.io_snapshot import iter_capture_for_save, finalize_snapshot
from strategy.model import GameState
from strategy.settings import GameSettings
from strategy.persistence import dumps_game, load_game, save_game, snapshot_for_save


def small_state():
    return GameState.new_game(GameSettings(map_size=12, seed=17, mountain_density=0,
                                         mine_density=0, ruin_density=0))


def capture(state):
    iterator = iter_capture_for_save(state)
    while True:
        try:
            next(iterator)
        except StopIteration as done:
            return finalize_snapshot(done.value)


class Root:
    def __init__(self):
        self.pending = {}
        self.serial = 0

    def after(self, delay, callback):
        self.serial += 1
        self.pending[self.serial] = callback
        return self.serial

    def after_cancel(self, identifier):
        self.pending.pop(identifier, None)

    def until(self, condition, timeout=5):
        deadline = time.perf_counter() + timeout
        while not condition():
            if time.perf_counter() >= deadline:
                raise AssertionError("Coordinator did not reach expected boundary")
            callbacks, self.pending = self.pending, {}
            for callback in callbacks.values():
                callback()
            time.sleep(.001)


class Client:
    generation = 0

    def __init__(self):
        self.state = small_state()
        self.capturing = False
        self.rejections = []

    def io_rejected(self, reason):
        self.rejections.append(reason)

    def io_capture_is_safe(self):
        return not self.capturing

    def source_state(self):
        return self.state

    def state_revision(self):
        return self.state.revision, self.state.current_actor, self.state.turn_number

    def presentation(self):
        return {"camera": {"x": 1., "y": 2., "zoom": .5}}

    def io_capture_begin(self, ticket):
        self.capturing = True

    def io_capture_end(self, ticket, *, resume):
        self.capturing = False


class CaptureTests(unittest.TestCase):
    def test_complete_snapshot_matches_existing_oracle_without_mutating_source(self):
        state = small_state()
        before = dumps_game(state)
        detached = capture(state)
        self.assertEqual(dumps_game(detached), dumps_game(snapshot_for_save(state)))
        self.assertEqual(dumps_game(state), before)

    def test_all_nested_mutables_are_isolated_and_frozen_events_can_be_shared(self):
        state = small_state()
        actor = state.current_actor
        cell = state.factions[actor].start
        state.intel[actor]["cells"][cell]["objects"]["custom"] = {"list": [1, {"inner": [2]}]}
        detached = capture(state)
        expected = dumps_game(detached)
        state.intel[actor]["cells"][cell]["objects"]["custom"]["list"][1]["inner"].append(99)
        state.factions[actor].gold += 7
        state.rng_ai.random()
        state.bookmarks[actor] = {"user": {"x": 4., "y": 1., "zoom": .7}}
        self.assertEqual(dumps_game(detached), expected)
        self.assertNotEqual(dumps_game(state), expected)


class ClosedPreparationTests(unittest.TestCase):
    def test_gc_scope_restores_original_mode_after_error_and_cancel(self):
        from strategy.io_loading import prepare_candidate
        original = gc.isenabled()
        try:
            for enabled in (False, True):
                (gc.enable if enabled else gc.disable)()
                for error in (ValueError("candidate failure"), CancelledError()):
                    with patch("strategy.io_loading._prepare_candidate", side_effect=error):
                        with self.assertRaises(type(error)):
                            prepare_candidate(None)
                    self.assertEqual(gc.isenabled(), enabled)
        finally:
            (gc.enable if original else gc.disable)()

    def test_worker_prepares_closed_model_without_creating_tk_objects(self):
        from strategy.io_loading import prepare_candidate
        from strategy.persistence import LoadedGame
        import tkinter as tk
        state = small_state()
        before = dumps_game(state)
        with patch.object(tk.Tk, "__init__", side_effect=AssertionError("Worker Tk forbidden")):
            with patch.object(tk.Misc, "_register", side_effect=AssertionError("Worker Tcl callback forbidden")):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    loaded = pool.submit(prepare_candidate, LoadedGame(state, {})).result(timeout=5)
        self.assertIs(loaded.state, state)
        self.assertEqual(dumps_game(state), before)


class CoordinatorTests(unittest.TestCase):
    def test_detached_write_allows_live_mutations_and_preserves_accepted_snapshot(self):
        root, client = Root(), Client()
        entered, release = Event(), Event()
        outcomes = []
        service = SaveCoordinator(root, notify=lambda ticket: outcomes.append((ticket.id, ticket.status)))
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "save.json"
            def writer(snapshot, presentation):
                entered.set()
                if not release.wait(5):
                    raise AssertionError("Test writer was not released")
                return save_game(target, snapshot, presentation)
            ticket = service.request(client, writer, path=target)
            root.until(entered.is_set)
            self.assertFalse(client.capturing)
            expected = dumps_game(client.state)
            client.state.factions[client.state.current_actor].gold += 15
            client.state.rng_ai.random()
            release.set()
            root.until(lambda: ticket.status in {"written", "failed"})
            self.assertEqual(ticket.status, "written", ticket.error)
            self.assertEqual(dumps_game(load_game(target).state), expected)
            self.assertIn((ticket.id, "written"), outcomes)
            closed = []
            service.request_close(lambda: closed.append(True))
            root.until(lambda: closed)

    def test_capacity_is_bounded_and_close_drains_every_accepted_request_in_order(self):
        root, client = Root(), Client()
        writes = []
        service = SaveCoordinator(root, capacity=2)
        first = service.request(client, lambda state, presentation: writes.append(1) or Path("one.json"))
        second = service.request(client, lambda state, presentation: writes.append(2) or Path("two.json"))
        self.assertIsNone(service.request(client, lambda *_: Path("three.json")))
        self.assertTrue(client.rejections)
        closed = []
        service.request_close(lambda: closed.append(True))
        root.until(lambda: closed)
        self.assertEqual(writes, [1, 2])
        self.assertEqual((first.status, second.status), ("written", "written"))
        self.assertEqual(len(service.jobs), 0)
        self.assertFalse(root.pending)


if __name__ == "__main__":
    unittest.main()
