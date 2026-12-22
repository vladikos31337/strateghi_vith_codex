"""Bounded background reads: one running task and one replaceable pending task."""
from __future__ import annotations

from concurrent.futures import CancelledError, ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event

from .persistence import _acyclic_serialization


@dataclass
class ReadTask:
    operation: object
    done: object
    failed: object
    serial: int
    cancelled: Event
    future: object = None


class LoadCoordinator:
    def __init__(self, root):
        self.root = root
        self.executor = None
        self.active = self.pending = None
        self.after = None
        self.serial = 0
        self.closed = False

    def submit(self, operation, done, failed):
        self.cancel()
        if self.closed:
            return False
        self.pending = ReadTask(operation, done, failed, self.serial, Event())
        self._schedule()
        return True

    def cancel(self):
        self.serial += 1
        self.pending = None
        if self.active is not None:
            self.active.cancelled.set()
            self.active.done = self.active.failed = None
        # A running task is allowed to finish a backend safe stage. Never add
        # another WorkItem to an executor's unbounded internal work queue.

    def _schedule(self):
        if self.after is None and not self.closed:
            self.after = self.root.after(10, self._tick)

    def _tick(self):
        self.after = None
        if self.closed:
            return
        if self.active is not None and self.active.future.done():
            task, self.active = self.active, None
            future, task.future = task.future, None
            valid = task.serial == self.serial and not task.cancelled.is_set()
            try:
                value = future.result()
            except Exception as error:
                if valid and not isinstance(error, CancelledError) and task.failed is not None:
                    task.failed(error)
            else:
                if valid and task.done is not None:
                    task.done(value)
            task.operation = task.done = task.failed = None
            del future
        if self.active is None and self.pending is not None:
            task, self.pending = self.pending, None
            if self.executor is None:
                self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="strategy-load")
            task.future = self.executor.submit(task.operation, task.cancelled)
            self.active = task
        if self.active is not None or self.pending is not None:
            self._schedule()

    def close(self):
        self.cancel()
        self.closed = True
        if self.after is not None:
            self.root.after_cancel(self.after)
            self.after = None
        if self.executor is not None:
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = None
        # The worker owns its closed candidate; no completion accesses Tk.
        self.active = None


def prepare_candidate(loaded, cancelled=None):
    """Prepare only a closed candidate; Tk and live-session state stay untouched."""
    # The repeated-load trace showed adjacent generation0/1/2 heap scans while
    # constructing this acyclic authorized view, after decode's guard ended.
    # Extend that same nested/thread-safe scope through closed preparation;
    # this neither changes GC thresholds nor invokes a forced collection.
    with _acyclic_serialization():
        return _prepare_candidate(loaded, cancelled)


def _prepare_candidate(loaded, cancelled=None):
    if cancelled is not None and cancelled.is_set():
        raise CancelledError()
    from .ui import StrategyGame
    from .intel import view_for
    StrategyGame.prepare_loaded_candidate(loaded)
    state = loaded.state
    humans = [f.id for f in state.factions.values() if f.controller == "human"]
    viewer = loaded.presentation.get("viewer_id", humans[0] if humans else state.current_actor)
    if len(humans) >= 2 and state.current_faction.controller == "human":
        viewer = state.current_actor
    if type(viewer) not in (str, int) or viewer not in state.factions or humans and viewer not in humans:
        viewer = humans[0] if humans else state.current_actor
    # This is the same lawful view built during first paint, prepared off Tk.
    # A loaded hotseat human still has to pass the main-thread Ready gate.
    view_for(state, viewer)
    if cancelled is not None and cancelled.is_set():
        raise CancelledError()
    return loaded


def load_candidate(path, cancelled):
    from . import persistence
    if cancelled.is_set():
        raise CancelledError()
    return prepare_candidate(persistence.load_game(path, cancelled=cancelled.is_set), cancelled)
