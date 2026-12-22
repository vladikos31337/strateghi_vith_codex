"""Tk session adapter for detached writes; stale completion owns no new session."""
from __future__ import annotations

import weakref
import tkinter as tk
from pathlib import Path

from .io_coordinator import SaveCoordinator
from .persistence import save_game


class SessionIOAdapter:
    def __init__(self, game):
        self.game_ref = weakref.ref(game)

    @property
    def generation(self):
        game = self.game_ref()
        return game._generation if game is not None else -1

    def source_state(self):
        return self.game_ref().state

    def notification_viewer(self):
        return self.game_ref().viewer_id

    def state_revision(self):
        game = self.game_ref()
        return game.state.revision, game.actor, game.state.turn_number

    def presentation(self):
        return self.game_ref()._presentation()

    def io_rejected(self, reason):
        game = self.game_ref()
        if game is not None:
            game.save_result_status.set(reason if not game.handoff_active else "")
            if game.application is not None:
                game.application._io_outcome_status.set(reason)

    def io_capture_is_safe(self):
        game = self.game_ref()
        if game is not None and getattr(game, "_io_closing", False):
            return not game._applying_action
        return bool(game is not None and not game._applying_action and not game._io_dialog
                    and game._setup_dialog is None and not getattr(game, "_io_capture_active", False))

    def io_capture_begin(self, ticket):
        game = self.game_ref()
        game._io_capture_active = True
        # Preserve the actual iterator and all serials/tokens/charged work.
        # Calling _discard_planner/.pause here would change automatic-save AI.
        game._cancel_after("_ai_after")
        game._cancel_after("_orders_after")
        game.end_turn_btn.config(state=tk.DISABLED)
        if not game.handoff_active:
            game.save_status.set("Создание снимка… Камера и масштаб доступны.")

    def io_capture_end(self, ticket, *, resume):
        game = self.game_ref()
        if game is None:
            return
        game._io_capture_active = False
        pending, game._pending_display_options = game._pending_display_options, {}
        if pending:
            game.set_display_options(speed=pending.get("display_speed"), sound=pending.get("sound_enabled"))
        if game.paused and game._planner is not None:
            # An explicit user Pause during capture had to wait until the
            # coherent copy was detached. Apply that existing pause policy
            # once now; an ordinary Save never discards the live planner.
            planner, game._planner = game._planner, None
            planner.pause()
        if not resume or game.paused or game.game_over or getattr(game, "_io_closing", False):
            return
        if game._handoff_ready_requested and game.handoff_active:
            game._handoff_ready_requested = False
            game.ready_handoff()
            return
        if ticket.begin_actor_after_capture:
            # Only the completed-turn caller requests this once. A later write
            # completion never starts or advances an actor.
            game._begin_actor()
            return
        if game.handoff_active:
            return
        if game.orders.active:
            game._start_orders()
        elif game.ai_busy:
            if game._planner is not None:
                game._schedule_plan_step()  # SAME suspended PlanningPass.
            else:
                game._resume_bot()
        else:
            game.end_turn_btn.config(state=tk.NORMAL)


def visible_ticket_outcome(application, ticket):
    """App callback uses metadata only, never retains or revives an old model."""
    client = ticket.client_ref()
    session = application.session
    current = (client is not None and client.game_ref() is session
               and session is not None and session._generation == ticket.generation)
    private_current = current and ticket.viewer == session.viewer_id and not session.handoff_active
    if ticket.status == "written":
        text = f"Сохранено: {ticket.result.name}" if private_current else "Сохранение завершено."
    elif ticket.status == "failed":
        text = "Не удалось сохранить: " + ticket.error if private_current else "Не удалось сохранить."
    elif ticket.status == "cancelled":
        text = ticket.error if private_current else "Сохранение отменено."
    elif ticket.status == "capturing":
        text = "Создание снимка…"
    else:
        text = "Сохранение в очереди…" if ticket.status in {"accepted", "queued"} else "Запись сохранения…"
    if current:
        service = getattr(application, "_io_coordinator", None)
        active = getattr(service, "active", None)
        if ticket.status == "writing" and active is not None:
            session._save_future = active.future
            session._io_observed_ticket = ticket.id
        elif ticket.status in {"written", "failed", "cancelled"} and getattr(session, "_io_observed_ticket", None) == ticket.id:
            session._save_future = None
        if ticket.status == "written":
            session._continue_available = True
            session.file_menu.entryconfigure(2, state=tk.NORMAL)
    terminal = ticket.status in {"written", "failed", "cancelled"}
    foreground = getattr(application, "_io_foreground_ticket", 0)
    if not terminal and current and ticket.id >= foreground:
        application._io_foreground_ticket = foreground = ticket.id
    loader = getattr(application, "_load_service", None)
    loading = loader is not None and (loader.active is not None or loader.pending is not None)
    # Old completion has its own visible notification, never ownership of the
    # current load/capture indicator. Keep metadata only, bounded by the UI.
    if terminal:
        result = {"written": "завершено", "failed": "не удалось", "cancelled": "отменено"}[ticket.status]
        application._io_outcome_status.set(f"Сохранение #{ticket.id}: {result}.")
    owns_status = current and ticket.id == foreground and not loading
    if owns_status:
        application.status.set(text)
    if owns_status and not session.handoff_active:
        session.save_status.set(text)


def coordinator_for(game):
    """One writer for the application's generations or a standalone Tk root."""
    owner = game.application if game.application is not None else game.root
    service = getattr(owner, "_io_coordinator", None)
    if service is None:
        if game.application is not None:
            application_ref = weakref.ref(game.application)
            def notify(ticket):
                application = application_ref()
                if application is not None:
                    visible_ticket_outcome(application, ticket)
        else:
            game_ref = weakref.ref(game)
            def notify(ticket):
                current = game_ref()
                if current is None:
                    return
                if ticket.status == "written":
                    text = "Сохранение завершено."
                    if current._generation == ticket.generation:
                        current._continue_available = True
                        current.file_menu.entryconfigure(2, state=tk.NORMAL)
                elif ticket.status in {"cancelled", "failed"}:
                    text = ticket.error
                else:
                    text = "Создание снимка…" if ticket.status == "capturing" else "Запись сохранения…"
                service = getattr(current.root, "_io_coordinator", None)
                active = getattr(service, "active", None)
                if ticket.status == "writing" and active is not None:
                    current._save_future = active.future
                    current._io_observed_ticket = ticket.id
                elif ticket.status in {"written", "failed", "cancelled"} and getattr(current, "_io_observed_ticket", None) == ticket.id:
                    current._save_future = None
                terminal = ticket.status in {"written", "failed", "cancelled"}
                private_current = (current._generation == ticket.generation
                                   and current.viewer_id == ticket.viewer and not current.handoff_active)
                if terminal and not private_current:
                    text = {"written": "Сохранение завершено.", "failed": "Не удалось сохранить.",
                            "cancelled": "Сохранение отменено."}[ticket.status]
                foreground = getattr(current, "_io_foreground_ticket", 0)
                if not terminal:
                    current._io_foreground_ticket = foreground = max(foreground, ticket.id)
                if terminal:
                    result = {"written": "завершено", "failed": "не удалось", "cancelled": "отменено"}[ticket.status]
                    current.save_result_status.set(f"Сохранение #{ticket.id}: {result}." if not current.handoff_active else "")
                if ticket.id == foreground and current._generation == ticket.generation:
                    current.save_status.set(text if not current.handoff_active else "")
        service = owner._io_coordinator = SaveCoordinator(game.root, notify=notify)
    if not hasattr(game, "_io_adapter"):
        game._io_adapter = SessionIOAdapter(game)
    return service


def request_manual_ticket(game, path):
    path = Path(path).expanduser()
    service = coordinator_for(game)
    # The writer closes only a plain path, never a game/session/bound UI method.
    def write(snapshot, presentation):
        return save_game(path, snapshot, presentation)
    return service.request(game._io_adapter, write, kind="manual", path=path)


def reserve_autosave_ticket_before_end_turn(game):
    """Call AFTER confirmation but BEFORE Rules.end_turn in the same Tk callback.

    A full queue must asynchronously hold that callback's data boundary and retry
    before advancing; it must not advance and then silently lose an autosave.
    The accepted capture is scheduled for a later Tk tick, after Rules completes.
    If Rules rejects the end turn, cancel_ticket with a visible outcome.
    """
    service = coordinator_for(game)
    return service.request(game._io_adapter, game._autosaves.save, kind="autosave",
                           begin_actor_after_capture=True)
