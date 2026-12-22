"""Bounded, ordered saves with explicit tickets and main-thread capture."""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
import weakref

from .persistence import snapshot_presentation
from .io_snapshot import iter_capture_for_save, finalize_snapshot


TERMINAL = frozenset({"written", "failed", "cancelled"})


@dataclass
class Ticket:
    id: int
    kind: str
    path: Path | None
    generation: int
    client_ref: object
    status: str = "accepted"
    revision: int | None = None
    actor: object = None
    turn: int | None = None
    result: Path | None = None
    error: str = ""
    begin_actor_after_capture: bool = False
    viewer: object = None


@dataclass
class Job:
    ticket: Ticket
    writer: object
    iterator: object = None
    presentation: dict | None = None
    snapshot: object = None
    future: object = None


class SaveCoordinator:
    def __init__(self, root, *, capacity=2, notify=None):
        if capacity < 1:
            raise ValueError("Capacity must be positive")
        self.root, self.capacity = root, capacity
        self.notify = notify or (lambda ticket: None)
        self.jobs = deque()
        self.active = self.capture = None
        self.executor = None
        self.after = None
        self.serial = 0
        self.closing = False
        self.on_drained = None

    def has_capacity(self):
        return not self.closing and len(self.jobs) < self.capacity

    def request(self, client, writer, *, kind="manual", path=None,
                begin_actor_after_capture=False):
        if not self.has_capacity():
            client.io_rejected("Очередь сохранений занята; запрос не принят.")
            return None
        self.serial += 1
        ticket = Ticket(self.serial, kind, Path(path) if path is not None else None,
                        client.generation, weakref.ref(client),
                        begin_actor_after_capture=begin_actor_after_capture,
                        viewer=client.notification_viewer() if hasattr(client, "notification_viewer") else None)
        self.jobs.append(Job(ticket, writer))
        self.notify(ticket)
        self._schedule()
        return ticket

    def _client(self, ticket):
        client = ticket.client_ref()
        return client if client is not None and client.generation == ticket.generation else None

    def _schedule(self, delay=1):
        if self.after is None:
            self.after = self.root.after(delay, self._tick)

    def _finish(self, job, status, *, result=None, error="", resume=False):
        ticket = job.ticket
        ticket.status, ticket.result, ticket.error = status, result, error
        if job.iterator is not None:
            job.iterator.close()
            job.iterator = None
        job.snapshot, job.presentation = None, None
        if self.capture is job:
            self.capture = None
            client = self._client(ticket)
            if client is not None:
                client.io_capture_end(ticket, resume=resume)
        if job in self.jobs:
            self.jobs.remove(job)
        # This is an app-surface callback with ticket metadata only. It must
        # publish cancellation/failure even if the old session no longer exists.
        self.notify(ticket)

    def _tick(self):
        self.after = None
        if self.active is not None and self.active.future.done():
            job, self.active = self.active, None
            future, job.future = job.future, None
            try:
                result = Path(future.result())
            except Exception as error:
                self._finish(job, "failed", error=str(error))
            else:
                self._finish(job, "written", result=result)
            del future
        if self.capture is None:
            for job in tuple(self.jobs):
                if job.ticket.status != "accepted":
                    continue
                client = self._client(job.ticket)
                if client is None:
                    self._finish(job, "cancelled", error="Партия изменилась до создания снимка.")
                    continue
                if not client.io_capture_is_safe():
                    break
                ticket = job.ticket
                ticket.revision, ticket.actor, ticket.turn = client.state_revision()
                ticket.status, self.capture = "capturing", job
                try:
                    client.io_capture_begin(ticket)
                    # The iterator owns the live reference only until capture
                    # finishes; ticket/UI completion never holds this state.
                    job.iterator = iter_capture_for_save(client.source_state())
                    job.presentation = snapshot_presentation(client.presentation())
                except Exception as error:
                    self._finish(job, "failed", error=str(error), resume=True)
                    break
                self.notify(ticket)
                break
        if self.capture is not None:
            job = self.capture
            client = self._client(job.ticket)
            if client is None:
                self._finish(job, "cancelled", error="Партия изменилась во время создания снимка.")
            else:
                try:
                    next(job.iterator)
                except StopIteration as done:
                    job.snapshot, job.iterator = done.value, None
                    job.ticket.status = "queued"
                    self.capture = None
                    client.io_capture_end(job.ticket, resume=not self.closing)
                    self.notify(job.ticket)
                except Exception as error:
                    self._finish(job, "failed", error=str(error), resume=True)
        if self.active is None:
            for job in self.jobs:
                if job.ticket.status == "capturing" or job.ticket.status == "accepted":
                    break  # Preserve acceptance/write order.
                if job.ticket.status == "queued":
                    if self.executor is None:
                        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="strategy-save")
                    snapshot, job.snapshot = job.snapshot, None
                    presentation, job.presentation = job.presentation, None
                    job.ticket.status = "writing"
                    job.future = self.executor.submit(self._write, job.writer, snapshot, presentation)
                    self.active = job
                    self.notify(job.ticket)
                    break
        if self.closing and self.active is None and not self.jobs:
            if self.executor is not None:
                self.executor.shutdown(wait=False, cancel_futures=True)
                self.executor = None
            if self.on_drained is not None:
                done, self.on_drained = self.on_drained, None
                done()
            return
        if self.jobs or self.active is not None:
            self._schedule(1 if self.capture is not None else 10)

    @staticmethod
    def _write(writer, snapshot, presentation):
        # No client/session/root or original state is passed to the worker.
        return writer(finalize_snapshot(snapshot), presentation)

    def cancel_client(self, client, reason="Отложенное сохранение отменено при смене партии."):
        for job in tuple(self.jobs):
            if job.ticket.client_ref() is client and job is not self.active:
                self._finish(job, "cancelled", error=reason, resume=False)
        # A running write owns an independent snapshot and finishes in FIFO
        # order. Its final app-level outcome may not resume or touch old widgets.

    def cancel_ticket(self, ticket, reason):
        for job in tuple(self.jobs):
            if job.ticket is ticket and job is not self.active:
                self._finish(job, "cancelled", error=reason, resume=False)
                return True
        return False

    def request_close(self, on_drained):
        """Drain accepted saves without blocking Tk or silently dropping them."""
        self.closing, self.on_drained = True, on_drained
        if not self.jobs and self.active is None:
            if self.after is not None:
                self.root.after_cancel(self.after)
                self.after = None
            if self.executor is not None:
                self.executor.shutdown(wait=False, cancel_futures=True)
                self.executor = None
            self.on_drained = None
            on_drained()
        else:
            self._schedule()
