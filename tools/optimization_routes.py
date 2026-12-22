"""Baseline-only C1000 / ordinary D / navigation / retained-memory diagnostics.

No production changes, user save paths, artificial AI replans or budget cuts.
Run each source in a fresh process. Output/checkpoints/profiles must be under
the working project's .local directory. Timing, cProfile and tracemalloc are
separate modes; a profile/trace report is never an uninstrumented timing claim.

Examples (run only in the allocated serial CPU window):
  python tools/optimization_routes.py --source-root .local/BASELINE --mode route-gui \
      --repeats 5 --output .local/optimization/C_routes.json
  python tools/optimization_routes.py --source-root .local/BASELINE --mode route-headless \
      --repeats 1 --profile .local/optimization/C.prof --output .local/optimization/C_profile.json
  python tools/optimization_routes.py --source-root .local/BASELINE --mode navigation \
      --size 150 --fixture rich --output .local/optimization/navigation.json
  python tools/optimization_routes.py --source-root .local/BASELINE --mode memory \
      --size 150 --fixture rich --tracemalloc --output .local/optimization/memory.json
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter, deque
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import gc
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter, sleep
from types import SimpleNamespace
import weakref

from optimization_common import (canonical, digest, environment, persistent_equal, persistent_fingerprint,
                                 process_memory, rng_fingerprint, summarize_seconds)

# These helpers do not import a strategy tree until load_game_api is called.
from yellow_ai_behavior import (atomic_report, campaign_state, load_game_api,
                                observe_turn_timing, source_manifest)


VERSION = 2
PROJECT = Path(__file__).resolve().parents[1]
LOCAL = PROJECT / ".local"
ROUTE_SOURCE, ROUTE_MIDDLE, ROUTE_TARGET = (10, 10), (10, 11), (10, 12)
ROUTE_COUNT = 1000
ROUTE_TIMEOUT_MS = 15000  # Identical to the existing actual-Tk regression.


def local_path(value):
    result = Path(value).resolve()
    if not result.is_relative_to(LOCAL.resolve()):
        raise ValueError(f"Benchmark files must stay under {LOCAL}")
    return result


def method_proof(path, names):
    if not path.exists():
        return {"path": str(path), "missing": True}
    text = path.read_text(encoding="utf-8-sig")
    found = {}
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
            found[node.name] = hashlib.sha256(ast.get_source_segment(text, node).encode("utf-8")).hexdigest()
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "method_source_sha256": found}


def runtime_counts(state):
    board = state.board
    index = getattr(state, "_order_runtime_index", None)
    # Attribute names are diagnostic, not authority or persisted state.
    intel = importlib.import_module("strategy.intel")
    return {"supply_rebuilds": getattr(board, "_supply_rebuilds", None),
            "intel": intel.cache_stats(state),
            "supply_dirty_sides": len(getattr(board, "_supply_dirty", ())),
            "economy_dirty_sides": len(getattr(board, "_economy_dirty", ())),
            "order_index": None if index is None else {
                "orders": len(getattr(index, "by_id", {})),
                "active_cells": len(getattr(index, "cells", {})),
                "coverage_keys": len(getattr(index, "coverage", {}))}}


def route_state(api, seed):
    """The official 1000-order position, with a fixed seed for repeated proofs.

    All existing terrain/start/controller/settings defaults are retained; only
    the test's explicit plain-map overrides and deterministic seed are set.
    The seed cannot affect the all-plain, zero-resource fixture geometry.
    """
    settings = api.settings.GameSettings(map_size=64, seed=seed, fog_enabled=False,
        start_mode="single", mountain_density=0, mine_density=0, ruin_density=0)
    factions = [api.model.Faction(1, "Вы", controller="human"),
                api.model.Faction(2, "ИИ", controller="bot")]
    state = api.model.GameState.new_game(settings, factions=factions)
    # Preserve the test's TWO setup steps as well as final scalar counts:
    # 8/4/2 creates physical lots, then 2001/1/1 appends/splits those lots.
    # Setting 2001/1/1 directly would be a different exact-reservation fixture.
    for cell, power in ((ROUTE_SOURCE, 8), (ROUTE_MIDDLE, 4), (ROUTE_TARGET, 2)):
        state.board.set_owner(*cell, 1)
        state.board.set_power(*cell, power)
    # Matches route_fixture's eventual render/knowledge boundary, outside timing.
    api.intel.refresh_intel(state)
    for cell, power in ((ROUTE_SOURCE, 2001), (ROUTE_MIDDLE, 1), (ROUTE_TARGET, 1)):
        state.board.set_power(*cell, power)
    api.intel.refresh_intel(state)
    return state


def ordinary_state(api, args):
    sample = SimpleNamespace(preset="yellow", work_budget=50000, factions=2,
                             seeds=[args.seed])
    return campaign_state(api, args.size, args.seed, sample)


def gui_fixture(api, args):
    if args.fixture == "rich":
        from yellow_fixtures import build_rich_yellow
        return build_rich_yellow(size=args.size, faction_count=8,
                                seed="yellow-rich-v1", full_memory=True)
    config = api.configuration.NewGameConfig(map_size=args.size, seed=args.seed,
                                             sound_enabled=False)
    return config.prepare(), {"kind": "fresh_current_new_party", "config": asdict(config)}


class CallProbe:
    """Bounded counters/times around existing calls; does not retain arguments."""
    def __init__(self):
        self.stats = {}
        self.restores = []

    def wrap(self, obj, name, label=None):
        original = getattr(obj, name)
        label = label or name
        values = self.stats.setdefault(label, {"calls": 0, "seconds": 0.0, "max_seconds": 0.0})
        def observed(*args, **kwargs):
            started = perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                elapsed = perf_counter() - started
                values["calls"] += 1
                values["seconds"] += elapsed
                values["max_seconds"] = max(values["max_seconds"], elapsed)
        setattr(obj, name, observed)
        self.restores.append((obj, name, original))

    def close(self):
        for obj, name, original in reversed(self.restores):
            setattr(obj, name, original)
        self.restores.clear()


class RenderProbe(CallProbe):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.photo = {"created": 0, "ppm_bytes": 0, "seconds": 0.0, "by_master": {}}
        self.canvas = Counter()
        self.start = scene_counts(app)
        for obj, names in ((app, ("_render", "_update_minimap_background", "_update_hint")),
                           (app.renderer, ("render_map", "render_overlays", "render_orders", "render_network")),
                           (app.renderer.raster, ("sync", "ppm")),
                           (app.board, ("rebuild_statistics",))):
            for name in names:
                self.wrap(obj, name, type(obj).__name__ + "." + name)
        import tkinter as tk
        original_photo = tk.PhotoImage
        stats = self.photo
        masters = {str(app.canvas): "main_canvas", str(app.minimap): "minimap"}
        class ObservedPhoto(original_photo):
            def __init__(self, *args, **kwargs):
                started = perf_counter()
                super().__init__(*args, **kwargs)
                stats["created"] += 1
                label = masters.get(str(kwargs.get("master")), "other")
                stats["by_master"][label] = stats["by_master"].get(label, 0) + 1
                data = kwargs.get("data", b"")
                stats["ppm_bytes"] += len(data) if isinstance(data, (bytes, str)) else 0
                stats["seconds"] += perf_counter() - started
        tk.PhotoImage = ObservedPhoto
        self.restores.append((tk, "PhotoImage", original_photo))
        for name in ("create_rectangle", "create_polygon", "create_text", "create_line", "create_image", "delete"):
            original = getattr(app.canvas, name)
            def observed_canvas(*args, _original=original, _name=name, **kwargs):
                self.canvas[_name] += 1
                return _original(*args, **kwargs)
            setattr(app.canvas, name, observed_canvas)
            self.restores.append((app.canvas, name, original))
        original_allocate = app.renderer._allocate_tiles
        def allocate(count):
            self.canvas["batch_allocated_tiles"] += count
            return original_allocate(count)
        app.renderer._allocate_tiles = allocate
        self.restores.append((app.renderer, "_allocate_tiles", original_allocate))

    def report(self):
        return {"calls": self.stats, "photoimage": self.photo,
                "python_canvas_calls": dict(self.canvas),
                "canvas_count_note": "Batch allocation counted as tiles (three Canvas objects each); direct Tcl itemconfigure/coords are not Python Canvas calls.",
                "before": self.start, "after": scene_counts(self.app)}


def scene_counts(app):
    renderer = app.renderer
    names = app.root.tk.splitlist(app.root.tk.call("image", "names"))
    photos = [name for name in names if app.root.tk.call("image", "type", name) == "photo"]
    return {"canvas_items": len(app.canvas.find_all()), "minimap_items": len(app.minimap.find_all()),
            "tk_images": len(names), "tk_photoimages": len(photos), "mode": renderer.mode,
            "tiles": len(renderer.tiles), "tile_pool": len(renderer.pool),
            "tile_updates": renderer.tile_updates, "raster_builds": renderer.raster.build_count,
            "raster_full_builds": getattr(renderer.raster, "full_build_count", renderer.raster.build_count),
            "raster_cell_updates": getattr(renderer.raster, "cell_updates", None),
            "overview_updates": renderer.overview_updates,
            "minimap_background_updates": app.minimap_background_updates,
            "minimap_raster_builds": app._minimap_raster.build_count,
            "minimap_full_builds": getattr(app._minimap_raster, "full_build_count", app._minimap_raster.build_count),
            "minimap_cell_updates": getattr(app._minimap_raster, "cell_updates", None),
            "order_lines": len(renderer.order_lines), "route_bounds": len(renderer._route_bounds),
            "network_lines": len(renderer.network_lines), "network_bounds": len(renderer._network_bounds),
            "logistics_path_pairs": len(app.panels.cache._logistics_paths),
            "runtime": runtime_counts(app.state)}


class Heartbeat:
    def __init__(self, root):
        self.root, self.samples, self.after = root, [], None
        self.started = self.finished = None

    def start(self):
        self.started = perf_counter()
        self.after = self.root.after(5, self._tick)

    def _tick(self):
        self.samples.append(perf_counter())
        self.after = self.root.after(5, self._tick)

    def stop(self):
        self.finished = perf_counter()
        if self.after is not None:
            self.root.after_cancel(self.after)
            self.after = None
        interior = [b-a for a, b in zip(self.samples, self.samples[1:])]
        all_points = [self.started, *self.samples, self.finished]
        return {"scheduled_ms": 5, "samples": len(self.samples),
                "interior_gaps": summarize_seconds(interior),
                "including_operation_boundaries": summarize_seconds(
                    [b-a for a, b in zip(all_points, all_points[1:])])}


@contextmanager
def tk_session(api, state):
    import tkinter as tk
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda *error: errors.append([str(part) for part in error])
    try:
        root.attributes("-alpha", 0.0)
    except tk.TclError:
        root.withdraw()
    ui = importlib.import_module("strategy.ui")
    with tempfile.TemporaryDirectory(prefix="strategy-optimization-") as temporary:
        app = ui.StrategyGame(root, prompt_new_game=False, maximize=False, initial_state=state,
            save_dir=temporary, records_path=Path(temporary) / "records.json", autosave=False)
        # Suppress only audio side effects, as in the original GUI regression.
        sound = ui.play_sound
        ui.play_sound = lambda *_: None
        root.geometry("1100x760+40+40")
        root.update()
        # A diagnostic context must not pin the initial model across reinstall
        # cycles and then misreport its own retained argument as a game leak.
        del state
        try:
            yield root, app, errors
        finally:
            ui.play_sound = sound
            app.close()
            try:
                remaining = root.tk.call("after", "info")
            except tk.TclError:
                remaining = ()
            errors.extend([["pending_after_shutdown", str(remaining)]] if remaining else [])


def queue_thousand(api, state, orders):
    started = perf_counter()
    for _ in range(ROUTE_COUNT):
        result = orders.queue_route(1, ROUTE_SOURCE, ROUTE_TARGET, 1)
        if not result.ok:
            raise RuntimeError(f"Official route construction failed: {result.reason}")
    elapsed = perf_counter() - started
    return {"seconds": elapsed, "orders": len(orders.active),
            "ids": [state.orders[0]["id"], state.orders[-1]["id"]],
            "path": state.orders[0]["path"], "amount": state.orders[0]["amount"]}


def route_outcome(state, total, before_rng, initial_turn):
    final = [state.board.power[r][c] for r, c in (ROUTE_SOURCE, ROUTE_MIDDLE, ROUTE_TARGET)]
    statuses = dict(Counter(order["status"] for order in state.orders))
    checks = {"final_1001_1_1001": final == [1001, 1, 1001],
              "troops_conserved": sum(map(sum, state.board.power)) == total,
              "all_thousand_done": statuses.get("done") == ROUTE_COUNT,
              "rng_unchanged": rng_fingerprint(state) == before_rng,
              "no_turn_advance": state.turn_number == initial_turn}
    return {"final": final, "status_counts": statuses, "checks": checks,
            "persistent_sha256": persistent_fingerprint(state)}


def route_headless(api, checkpoint):
    state = api.persistence.loads_game(checkpoint).state
    rules = api.rules.Rules(state.settings)
    orders = api.orders.OrdersEngine(state, rules)
    row = {"queue": queue_thousand(api, state, orders), "memory_before_execution": process_memory()}
    total, rng, turn = sum(map(sum, state.board.power)), rng_fingerprint(state), state.turn_number
    probes = CallProbe()
    probes.wrap(orders, "step")
    probes.wrap(orders, "reconcile")
    pending = deque()
    state.phase = "orders"
    started = perf_counter()
    batches = 0
    try:
        # Identical 32-ID FIFO slices and complete rounds to the Tk consumer,
        # without its wall-clock animation delays or redraws.
        while orders.active:
            batches += 1
            if batches > ROUTE_COUNT * 2:
                raise RuntimeError("Official fixed two-edge route exceeded its deterministic execution bound")
            if not pending:
                pending.extend(order["id"] for order in orders.active)
            chunk = [pending.popleft() for _ in range(min(32, len(pending)))]
            orders.step(order_ids=chunk)
        state.phase = "human"
        row["execution_seconds"] = perf_counter() - started
    finally:
        probes.close()
    row.update(calls=probes.stats, execution_batches=batches, memory_after_execution=process_memory(),
               outcome=route_outcome(state, total, rng, turn), runtime=runtime_counts(state))
    return row


def route_gui(api, root, app, errors):
    app.camera.center_on(11, 10)
    app.request_render("view", "world")
    root.update_idletasks()
    state, orders = app.state, app.orders
    row = {"queue": queue_thousand(api, state, orders), "memory_before_execution": process_memory()}
    total, rng, turn = sum(map(sum, state.board.power)), rng_fingerprint(state), state.turn_number
    probe, calls, pulse = RenderProbe(app), CallProbe(), Heartbeat(root)
    calls.wrap(orders, "step")
    calls.wrap(orders, "reconcile")
    timed_out = []
    def timeout():
        timed_out.append(True)
        app.cancel_orders()
    app._start_orders()
    app.draw()
    pulse.start()
    timeout_id = root.after(ROUTE_TIMEOUT_MS, timeout)
    started = perf_counter()
    try:
        while app._orders_busy and not timed_out:
            root.update()
            sleep(.002)  # Identical to the existing actual-Tk regression.
        row["execution_seconds"] = perf_counter() - started
        root.after_cancel(timeout_id)
        row["heartbeat"] = pulse.stop()
        row["render"] = probe.report()
    finally:
        calls.close()
        probe.close()
    row.update(timed_out=bool(timed_out), timeout_ms=ROUTE_TIMEOUT_MS, calls=calls.stats,
               memory_after_execution=process_memory(), errors=errors,
               outcome=route_outcome(state, total, rng, turn))
    old_gap = row["heartbeat"]["interior_gaps"]["max"]
    row["outcome"]["checks"].update(
        original_more_than_five_markers=row["heartbeat"]["samples"] > 5,
        original_max_heartbeat_below_point7=old_gap is not None and old_gap < .7,
        original_order_line_bound=len(app.renderer.order_lines) <= app.renderer.MAX_ORDER_LINES)
    return row


def navigation_pass(root, app, *, zoom, kind, steps, oracle=None, oracle_hash=None):
    cold_probe = RenderProbe(app)
    app.camera.zoom = zoom
    app.camera.center_on(app.board.size / 2, app.board.size / 2)
    app.request_render("view")
    cold = perf_counter()
    root.update_idletasks()
    cold = perf_counter() - cold
    cold_render = cold_probe.report()
    cold_probe.close()
    before = (oracle_hash if oracle_hash is not None else
              persistent_fingerprint(oracle if oracle is not None else app.state))
    pulse, probe = Heartbeat(root), RenderProbe(app)
    frame_times, actual_moves = [], 0
    pulse.start()
    started = perf_counter()
    try:
        for index in range(steps):
            frame = perf_counter()
            if kind == "pan":
                previous = app.camera.x, app.camera.y, app.camera.zoom
                # Return through all four directions; real camera pan/clamp.
                dx, dy = ((17, 0), (0, 13), (-17, 0), (0, -13))[(index // 12) % 4]
                app.camera.pan(dx, dy)
                actual_moves += previous != (app.camera.x, app.camera.y, app.camera.zoom)
                app.request_render("view")
            else:
                app.on_mouse_move(SimpleNamespace(
                    x=(index * 53 + 11) % max(1, app.camera.width),
                    y=(index * 37 + 7) % max(1, app.camera.height)))
            root.update()
            frame_times.append(perf_counter() - frame)
            sleep(.002)
        elapsed = perf_counter() - started
        heartbeat, rendered = pulse.stop(), probe.report()
    finally:
        probe.close()
    after_memory = process_memory()
    authority_unchanged = persistent_equal(oracle, app.state) if oracle is not None else None
    after = (before if authority_unchanged else persistent_fingerprint(app.state))
    if authority_unchanged is None:
        authority_unchanged = before == after
    return {"kind": kind, "zoom": zoom, "cold_first_flush_seconds": cold,
            "first_flush_render": cold_render,
            "sequence_seconds": elapsed, "frame_seconds": summarize_seconds(frame_times),
            "frame_seconds_samples": frame_times,
            "frames": steps, "actual_camera_changes": actual_moves,
            "heartbeat": heartbeat, "render": rendered, "memory_before_proof": after_memory,
            "authority_unchanged": authority_unchanged, "persistent_sha256": after,
            "proof": "Full typed ALL-persisted-field equality to a detached oracle; reuse its digest only when equal. Proof/capture are outside operation timers." if oracle is not None else "Full direct persistent fingerprints outside timers."}


def overview_zoom(app):
    # Keep both the overview renderer and actual camera travel on small maps.
    # This display-only, recorded scale is fixed for the viewport/world size.
    base_cell_size = app.camera.cell_size / app.camera.zoom
    return min(.30, max(.10, 1.25 * max(app.camera.width, app.camera.height)
                        / (app.board.size * base_cell_size)))


def world_changes(api, root, app):
    """Ten real same-turn buildings; isolate content invalidation from camera."""
    state, actor = app.state, app.actor
    cells = [cell for cell in sorted(state.board.territories[actor])
             if cell not in state.buildings and cell not in state.ruins
             and state.board.is_passable(cell)][:10]
    price = state.settings.tower_cost
    if len(cells) != 10 or state.factions[actor].gold < 10 * price:
        raise RuntimeError("The prepared rich fixture needs ten valid affordable building sites")
    app.camera.zoom = overview_zoom(app)
    app.camera.center_on(app.board.size / 2, app.board.size / 2)
    app.request_render("view", "world")
    root.update()
    before = persistent_fingerprint(state)
    rng, turn, gold = rng_fingerprint(state), state.turn_number, state.factions[actor].gold
    probe, pulse = RenderProbe(app), Heartbeat(root)
    probe.wrap(app._minimap_raster, "sync", "MinimapRaster.sync")
    durations, failures = [], []
    pulse.start()
    started = perf_counter()
    try:
        for cell in cells:
            begin = perf_counter()
            result = app._apply_action(api.rules.Action("build_tower", actor, target=cell))
            root.update()
            durations.append(perf_counter() - begin)
            if not result.ok:
                failures.append({"cell": cell, "reason": result.reason})
        elapsed, heartbeat, rendered = perf_counter() - started, pulse.stop(), probe.report()
    finally:
        probe.close()
    return {"sequence_seconds": elapsed, "action_plus_draw_seconds": summarize_seconds(durations),
            "action_plus_draw_samples": durations, "cells": cells, "price_each": price,
            "heartbeat": heartbeat, "render": rendered, "failures": failures,
            "all_actions_applied": not failures and all(state.buildings.get(cell) == "tower" for cell in cells),
            "money_exact": state.factions[actor].gold == gold - 10 * price,
            "rng_unchanged": rng_fingerprint(state) == rng, "turn_unchanged": state.turn_number == turn,
            "initial_persistent_sha256": before, "persistent_sha256": persistent_fingerprint(state),
            "scope": "Actual shared Rules construction and resulting full frames. Ten different own bare cells, same checkpoint/ordered actions before-after. Setup/proof excluded; world content intentionally changes."}


def ordinary(api, checkpoint, args):
    state = api.persistence.loads_game(checkpoint).state
    rows = []
    for transition in range(args.own_turns * 2):
        if state.winner is not None:
            break
        actor, turn = state.current_actor, state.turn_number
        event_cursor = len(state.events)
        wallets_before = {who: state.factions[who].gold for who in state.turn_order}
        started = perf_counter()
        generator = api.ai_turn.iter_ai_turn(state, end_turn=True)
        slices = []
        # Observer safety bound only: never lowers production's 50k work ledger
        # or changes candidate order/acceptance. Exhaustion is a failed report.
        with observe_turn_timing(api, state, actor, started) as planning, \
                actual_action_timing(api, state, actor, started) as actual:
            for _ in range(state.settings.ai_work_budget * 3 + state.board.size ** 2 + 1000):
                sliced = perf_counter()
                try:
                    next(generator)
                except StopIteration as result:
                    slices.append(perf_counter() - sliced)
                    outcome = result.value
                    break
                slices.append(perf_counter() - sliced)
            else:
                raise RuntimeError("Production own-turn iterator exceeded the existing campaign observer bound")
        elapsed = perf_counter() - started
        if outcome.work_spent + outcome.remaining_work != state.settings.ai_work_budget:
            raise RuntimeError("Production own-turn work ledger changed its budget meaning")
        if outcome.failures:
            raise RuntimeError(f"Production rejected its own commands: {outcome.failures}")
        expected_end = state.winner is None
        if expected_end and (not outcome.end_turn_committed or state.turn_number != turn + 1):
            raise RuntimeError("Normal own turn did not end exactly once")
        rows.append({"transition": transition + 1, "actor": actor, "turn": turn,
            "whole_turn_seconds": elapsed, "slice_seconds": summarize_seconds(slices),
            "first_plan_accepted_seconds": planning["first_plan_accepted_seconds"],
            "first_planned_command_seconds": planning["first_planned_command_seconds"],
            "first_actual_rules_action": actual,
            "work_spent": outcome.work_spent, "remaining_work": outcome.remaining_work,
            "passes": outcome.passes, "stop_reason": outcome.stop_reason,
            "commands_sha256": digest(outcome.commands), "commands": canonical(outcome.commands),
            "command_count": len(outcome.commands),
            "actual_events": dict(Counter(event.kind for event in state.events[event_cursor:])),
            "wallets": [{"actor": who, "before": wallets_before[who],
                          "after": state.factions[who].gold} for who in state.turn_order],
            "end_turn_committed": outcome.end_turn_committed,
            "memory_before_proof": process_memory(),
            "persistent_sha256": persistent_fingerprint(state), "rng_sha256": rng_fingerprint(state)})
    return {"transitions": rows, "persistent_sha256": persistent_fingerprint(state),
            "rng_sha256": rng_fingerprint(state)}


@contextmanager
def actual_action_timing(api, state, actor, started):
    """Only observes a successful real Rules call, never a planning simulation."""
    original = api.rules.Rules.apply
    result = {"seconds": None, "kind": None}
    def observed(rules, current, action=None):
        applied = original(rules, current, action)
        if (current is state and action is not None and action.actor == actor
                and applied.ok and action.kind != "end_turn" and result["seconds"] is None):
            result.update(seconds=perf_counter() - started, kind=action.kind)
        return applied
    api.rules.Rules.apply = observed
    try:
        yield result
    finally:
        api.rules.Rules.apply = original


def memory_session(api, checkpoint, args):
    import tracemalloc
    old_states, rows = [], []
    with tk_session(api, api.persistence.loads_game(checkpoint).state) as (root, app, errors):
        before = persistent_fingerprint(app.state)
        if args.tracemalloc:
            tracemalloc.start(10)
            baseline = tracemalloc.take_snapshot()
        for cycle in range(args.memory_cycles):
            old_states.append(weakref.ref(app.state))
            if not app._install_loaded(api.persistence.loads_game(checkpoint), require_ready=False,
                                       presentation_mode="running"):
                raise RuntimeError("Memory-cycle candidate failed actual installation")
            root.update()
            # Same fixed workload each cycle, no gameplay or random mutations.
            for zoom in (.75, overview_zoom(app)):
                app.camera.zoom = zoom
                app.camera.center_on(app.board.size / 2, app.board.size / 2)
                app.request_render("view")
                root.update()
                for step in range(24):
                    app.camera.pan(11 if step < 12 else -11, 7 if step < 12 else -7)
                    app.request_render("view")
                    app.on_mouse_move(SimpleNamespace(x=step * 29 % app.camera.width,
                                                      y=step * 17 % app.camera.height))
                    root.update()
            row = {"cycle": cycle + 1, "memory_before_gc": process_memory(),
                   "scene": scene_counts(app), "old_states_alive_before_gc": sum(ref() is not None for ref in old_states)}
            if args.tracemalloc:
                row["python_traced_current_peak_bytes"] = list(tracemalloc.get_traced_memory())
                tracemalloc.reset_peak()
            started = perf_counter()
            gc.collect()  # Explicitly outside any responsiveness/timing claim.
            row.update(gc_seconds=perf_counter() - started, memory_after_gc=process_memory(),
                       old_states_alive_after_gc=sum(ref() is not None for ref in old_states))
            rows.append(row)
        result = {"cycles": rows, "errors": errors, "tracemalloc": args.tracemalloc}
        if args.tracemalloc:
            final = tracemalloc.take_snapshot()
            result["python_allocation_diff_top20"] = [str(item) for item in final.compare_to(baseline, "lineno")[:20]]
            tracemalloc.stop()
        result["authority_unchanged"] = persistent_fingerprint(app.state) == before
        return result


def load_api(source):
    api = load_game_api(source, "domain", "yellow")
    api.persistence = importlib.import_module("strategy.persistence")
    for module in (api.persistence,):
        if source not in Path(module.__file__).resolve().parents:
            raise RuntimeError(f"Imported outside the selected source: {module.__file__}")
    return api


def invariant_report(report):
    """Functional proof only; reports latency honestly without a new threshold."""
    mode, rows = report["mode"], report["rows"]
    checks, fingerprints = [], []
    for row in rows:
        if mode == "route-headless":
            checks.extend(row["outcome"]["checks"].values())
            fingerprints.append(row["outcome"]["persistent_sha256"])
        elif mode == "route-gui":
            for key in ("new_session_after_initial_paint", "retained_session_after_checkpoint_install"):
                result = row[key]
                checks.extend(result["outcome"]["checks"].values())
                checks.extend((not result["timed_out"], not result["errors"]))
                fingerprints.append(result["outcome"]["persistent_sha256"])
        elif mode == "navigation":
            checks.append(not row["errors"])
            for result in row["navigation"]:
                checks.append(result["authority_unchanged"])
                if result["kind"] == "hover":
                    before, after = result["render"]["before"], result["render"]["after"]
                    checks.extend((before["raster_builds"] == after["raster_builds"],
                                   before["minimap_background_updates"] == after["minimap_background_updates"],
                                   result["render"]["photoimage"]["created"] == 0))
        elif mode == "ordinary":
            fingerprints.append(row["persistent_sha256"])
        elif mode == "worldchange":
            checks.extend((not row["errors"], row["all_actions_applied"], row["money_exact"],
                           row["rng_unchanged"], row["turn_unchanged"]))
            fingerprints.append(row["persistent_sha256"])
        elif mode == "memory":
            checks.extend((not row["errors"], row["authority_unchanged"]))
            cycles = row["cycles"]
            checks.extend(cycle["old_states_alive_after_gc"] == 0 for cycle in cycles)
            if len(cycles) >= 3:
                # The same position, viewport and pan sequence must stop
                # allocating persistent scene objects after warm-up.
                previous, latest = cycles[-2]["scene"], cycles[-1]["scene"]
                checks.extend(previous[key] == latest[key] for key in (
                    "canvas_items", "minimap_items", "tk_images", "tk_photoimages"))
    return {"functional_checks": len(checks), "all_functional_checks": all(checks),
            "final_fingerprints": fingerprints,
            "repeated_logical_outcomes_equal": len(set(fingerprints)) <= 1,
            "no_new_latency_threshold": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--mode", choices=("route-headless", "route-gui", "ordinary", "navigation", "worldchange", "memory"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seed", type=int, default=101)
    parser.add_argument("--size", type=int, choices=(64, 100, 150), default=100)
    parser.add_argument("--fixture", choices=("fresh", "rich"), default="fresh")
    parser.add_argument("--checkpoint", type=Path,
                        help="Reuse the exact .local baseline fixture for AFTER; keeps IDs/stats/RNG unchanged.")
    parser.add_argument("--own-turns", type=int, default=3)
    parser.add_argument("--navigation-steps", type=int, default=600)
    parser.add_argument("--memory-cycles", type=int, default=10)
    parser.add_argument("--tracemalloc", action="store_true")
    parser.add_argument("--profile", type=Path)
    args = parser.parse_args(argv)
    args.output = local_path(args.output)
    if args.output.exists() or args.output.with_suffix(".fixture.json").exists():
        parser.error("Preserve baseline reports/checkpoints: choose a fresh output name.")
    if min(args.repeats, args.own_turns, args.navigation_steps, args.memory_cycles) < 1:
        parser.error("Repeat/turn/step/cycle counts must be positive.")
    if args.tracemalloc and args.mode != "memory":
        parser.error("Run tracemalloc in its own memory process, separate from timings.")
    if args.profile and (args.mode not in {"route-headless", "ordinary"} or args.repeats != 1):
        parser.error("cProfile requires one separate headless repetition.")
    if args.profile:
        args.profile = local_path(args.profile)
        if args.profile.exists() or args.profile.with_suffix(".txt").exists():
            parser.error("Preserve previous profile files: choose a fresh profile path.")
    source = args.source_root.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {"version": VERSION, "status": "running", "created_utc": datetime.now(timezone.utc).isoformat(),
              "mode": args.mode, "arguments": {key: str(value) if isinstance(value, Path) else value for key, value in vars(args).items()},
              "instrumented_profile": bool(args.profile), "tracemalloc": args.tracemalloc,
              "environment": environment(), "source_before": source_manifest(source),
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "common_sha256": hashlib.sha256(Path(__file__).with_name("optimization_common.py").read_bytes()).hexdigest(),
              "reference_test": method_proof(PROJECT / "test_neiroset_gui.py", {
                  "setUp", "plain_board", "route_fixture", "test_thousand_orders_yield_to_gui_and_conserve_troops"}),
              "definitions": {
                  "new_session": "Fresh Tk/renderer; initial installation/paint and checkpoint loading are excluded.",
                  "retained_session": "Same Tk/renderer/pools retained; same checkpoint reinstalled and initial paint excluded.",
                  "model_cache": "Each sample is freshly loaded; decoder-created caches are not falsely called uninitialized.",
                  "os_peak": "Lifetime process peaks include setup/proofs; before/after-operation samples are separate.",
                  "profile": "cProfile wraps a separate diagnostic repetition, including observer/setup/proof cost; use named domain frames for CPU attribution.",
                  "navigation": "Detail .75 and a recorded overview scale with world travel; camera/hover never change gameplay.",
              }, "rows": []}
    api = load_api(source)
    supplied_checkpoint = None
    if args.checkpoint is not None:
        args.checkpoint = local_path(args.checkpoint)
        supplied_checkpoint = args.checkpoint.read_text(encoding="utf-8")
        state = api.persistence.loads_game(supplied_checkpoint).state
        metadata = {"fixture": "provided_baseline_checkpoint", "path": str(args.checkpoint),
                    "file_sha256": hashlib.sha256(args.checkpoint.read_bytes()).hexdigest()}
    elif args.mode.startswith("route-"):
        state, metadata = route_state(api, args.seed), {"fixture": "official_1000_routes",
            "position": {"source": [10, 10, 2001], "middle": [10, 11, 1], "target": [10, 12, 1]},
            "route_count": 1000, "amount": 1, "path_edges": 2, "consumer_chunk": 32,
            "deterministic_seed_note": "Fixed seed only; original all-plain geometry/settings/actions retained."}
    elif args.mode == "ordinary":
        state, metadata = ordinary_state(api, args), {"fixture": "fresh_yellow_two_bots", "max_own_turns_per_side": args.own_turns}
    else:
        state, metadata = gui_fixture(api, args)
    report["fixture"] = metadata
    report["settings"] = asdict(state.settings)
    report["factions"] = [asdict(state.factions[actor]) for actor in state.turn_order]
    report["fixture_fingerprint_before_checkpoint"] = persistent_fingerprint(state)
    # Setup/checkpoint encoding and decoding are deliberately outside timings.
    checkpoint = supplied_checkpoint if supplied_checkpoint is not None else api.persistence.dumps_game(state)
    report["fixture_fingerprint_after_checkpoint"] = persistent_fingerprint(state)
    if report["fixture_fingerprint_before_checkpoint"] != report["fixture_fingerprint_after_checkpoint"]:
        raise RuntimeError("Setup checkpoint encoding mutated the authoritative fixture")
    checkpoint_path = args.output.with_suffix(".fixture.json")
    checkpoint_path.write_text(checkpoint, encoding="utf-8")
    report["checkpoint"] = {"path": str(checkpoint_path), "bytes": len(checkpoint.encode("utf-8")),
                            "sha256": hashlib.sha256(checkpoint.encode("utf-8")).hexdigest()}
    del state
    atomic_report(args.output, report)
    profiler = None
    if args.profile:
        import cProfile
        profiler = cProfile.Profile()
        profiler.enable()
    try:
        for repeat in range(args.repeats if args.mode != "memory" else 1):
            if args.mode == "route-headless":
                row = route_headless(api, checkpoint)
            elif args.mode == "ordinary":
                row = ordinary(api, checkpoint, args)
            elif args.mode == "memory":
                row = memory_session(api, checkpoint, args)
            else:
                with tk_session(api, api.persistence.loads_game(checkpoint).state) as (root, app, errors):
                    report["environment"] = environment(root)
                    if args.mode == "route-gui":
                        cold = route_gui(api, root, app, errors)
                        if not app._install_loaded(api.persistence.loads_game(checkpoint), require_ready=False,
                                                   presentation_mode="running"):
                            raise RuntimeError("Warm route fixture failed actual installation")
                        root.update()
                        row = {"new_session_after_initial_paint": cold,
                               "retained_session_after_checkpoint_install": route_gui(api, root, app, errors)}
                    elif args.mode == "worldchange":
                        row = {**world_changes(api, root, app), "errors": errors}
                    else:
                        oracle = api.persistence.snapshot_for_save(app.state)
                        oracle_hash = persistent_fingerprint(oracle)
                        row = {"navigation": [navigation_pass(root, app, zoom=zoom, kind=kind,
                                    steps=args.navigation_steps, oracle=oracle, oracle_hash=oracle_hash)
                                 for zoom in (.75, overview_zoom(app)) for kind in ("pan", "hover")], "errors": errors}
            report["rows"].append({"repeat": repeat + 1, **row})
            atomic_report(args.output, report)
            print(f"{args.mode}: repeat {repeat+1} checkpointed", flush=True)
        report["status"] = "completed"
    except BaseException as error:
        report["status"] = "interrupted" if isinstance(error, KeyboardInterrupt) else "error"
        report["error"] = {"type": type(error).__name__, "message": str(error)}
        raise
    finally:
        if profiler is not None:
            import pstats
            profile_path = local_path(args.profile)
            profile_path.parent.mkdir(parents=True, exist_ok=True)
            profiler.disable()
            profiler.dump_stats(str(profile_path))
            with profile_path.with_suffix(".txt").open("w", encoding="utf-8") as output:
                pstats.Stats(profiler, stream=output).strip_dirs().sort_stats("cumulative").print_stats(70)
        report["source_after"] = source_manifest(source)
        report["source_unchanged"] = report["source_before"] == report["source_after"]
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        report["final_process_memory"] = process_memory()
        report["invariants"] = invariant_report(report)
        if report["status"] == "completed" and not (
                report["invariants"]["all_functional_checks"]
                and report["invariants"]["repeated_logical_outcomes_equal"]
                and report["source_unchanged"]):
            report["status"] = "completed_with_failed_invariants"
        if args.mode == "route-headless":
            report["summary"] = {"queue_seconds": summarize_seconds([row["queue"]["seconds"] for row in report["rows"]]),
                                 "execution_seconds": summarize_seconds([row["execution_seconds"] for row in report["rows"]])}
        elif args.mode == "route-gui":
            report["summary"] = {key: {
                "queue_seconds": summarize_seconds([row[key]["queue"]["seconds"] for row in report["rows"]]),
                "execution_seconds": summarize_seconds([row[key]["execution_seconds"] for row in report["rows"]])}
                for key in ("new_session_after_initial_paint", "retained_session_after_checkpoint_install")}
        elif args.mode == "ordinary":
            report["summary"] = {"six_transition_seconds": summarize_seconds([
                sum(turn["whole_turn_seconds"] for turn in row["transitions"]) for row in report["rows"]]),
                "transitions_per_repetition": [len(row["transitions"]) for row in report["rows"]]}
        elif args.mode == "navigation":
            report["summary"] = {kind + "_" + mode: {"sequence_seconds": summarize_seconds([
                result["sequence_seconds"] for row in report["rows"]
                for result in row["navigation"] if result["kind"] == kind
                and result["render"]["after"]["mode"] == mode]),
                "frame_seconds": summarize_seconds([sample for row in report["rows"]
                for result in row["navigation"] if result["kind"] == kind
                and result["render"]["after"]["mode"] == mode
                for sample in result["frame_seconds_samples"]])}
                for kind in ("pan", "hover") for mode in ("detail", "overview")}
        atomic_report(args.output, report)
    if not report["source_unchanged"]:
        raise RuntimeError("Source changed during benchmark; report is not a frozen baseline")
    if not (report["invariants"]["all_functional_checks"]
            and report["invariants"]["repeated_logical_outcomes_equal"]):
        raise RuntimeError("Baseline functional/repetition checks failed; detailed report preserved")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
