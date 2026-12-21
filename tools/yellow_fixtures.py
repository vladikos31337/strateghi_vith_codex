"""Prepared late-shaped YELLOW QA worlds, never a user campaign/tournament mode.

No Tk or player save I/O. Imports game modules lazily so a source-selecting
diagnostic can import this helper after selecting its immutable strategy package.
"""

from collections import Counter, deque
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def build_rich_yellow(*, size=150, faction_count=8, seed="yellow-rich-v1", full_memory=True):
    """Return (validated GameState, plain metadata) from current NEW defaults."""
    from strategy.configuration import BotConfig, NewGameConfig, prepare_new_game
    from strategy.armies import add_recruit, army_at, evolve_segments, remove_troops, replace_traits
    from strategy.intel import refresh_intel, view_for
    from strategy.orders import OrdersEngine
    from strategy.settings import MINE, NEUTRAL
    from strategy.statistics import ensure_stats
    from strategy.turns import initialize_turn_baseline

    if type(faction_count) is not int or not 2 <= faction_count <= 8:
        raise ValueError("QA fixture needs2–8 sides.")
    config = NewGameConfig(map_size=size, seed=seed, bots=tuple(
        BotConfig(f"QA Bot{i+1}") for i in range(faction_count - 1)))
    state = prepare_new_game(config)
    board = state.board
    actual_seed = state.settings.seed
    terrain_sha = _sha(board.terrain)
    rng_before = board.rng.getstate(), state.rng_ai.getstate()
    ids = tuple(state.turn_order)
    # Multi-source BFS assigns only actual passable terrain; every new cell
    # touches its own region, preserving a path to the original starting base.
    owners, queue = {}, deque()
    for actor in ids:
        for cell in board.start_cells[actor]:
            owners[cell] = actor
            queue.append(cell)
    while queue:
        cell = queue.popleft()
        for nxt in board.neighbors(*cell):
            if nxt not in owners:
                owners[nxt] = owners[cell]
                queue.append(nxt)
    if len(owners) != sum(board.is_passable((r, c)) for r in range(size) for c in range(size)):
        raise AssertionError("Generated passable terrain has an unassigned isolated region")
    salt = int(_sha([type(actual_seed).__name__, actual_seed])[:8], 16)
    for row in range(size):
        for col in range(size):
            actor = owners.get((row, col), NEUTRAL)
            board.owner[row][col] = actor
            board.power[row][col] = 0 if actor is NEUTRAL else 1 + (row * 17 + col * 31 + salt) % 4
    board.rebuild_statistics()  # Explicit scalar-import boundary, allocates compact infantry lots once.
    state.capitals = {actor: board.starts[actor] for actor in ids}
    for ruin in state.ruins.values():
        ruin["used"] = True  # Authored previously claimed objects; no rewards are replayed.
    state.bind_economy()

    fronts, stack_sites = {}, {}
    for actor in ids:
        cells = board.territories[actor]
        front = [cell for cell in cells if any(board.owner[r][c] not in (NEUTRAL, actor)
                                              for r, c in board.neighbors(*cell))]
        front.sort(key=lambda cell: ((cell[0] * 101 + cell[1] * 43 + salt) % 997, cell))
        fronts[actor] = front
        chosen = front[:6] or [board.starts[actor]]
        stack_sites[actor] = chosen
        for index, cell in enumerate(chosen):
            remove_troops(board, cell, army_at(board, cell))
            for kind, count, xp, shot, charge in (
                ("infantry", 120 + index * 3, index % 4, False, False),
                ("cavalry", 60, 3, False, bool(index % 2)),
                ("archer", 80, 3, bool((index + 1) % 2), False),
                ("artillery", 40, 2, bool(index % 2), False)):
                born = add_recruit(state, actor, cell, kind, count, provenance=False)
                evolved = evolve_segments(born, xp_delta=xp, shot_used=shot, charge_used=charge)
                replace_traits(board, cell, born, evolved)

        rear = board.starts[actor]
        if rear not in chosen:
            remove_troops(board, rear, army_at(board, rear))
            for kind, count, xp, shot in (("infantry", 20, 0, False), ("cavalry", 8, 1, False),
                                          ("archer", 8, 2, True), ("artillery", 4, 3, False)):
                born = add_recruit(state, actor, rear, kind, count, provenance=False)
                replace_traits(board, rear, born, evolve_segments(born, xp_delta=xp, shot_used=shot))

        used = set()
        owned = sorted(cells)
        # All four real building kinds occupy distinct current owned sites.
        sites = {
            "fort": chosen[0],
            "barracks": chosen[1] if len(chosen) > 1 else board.starts[actor],
            "tower": board.starts[actor],
        }
        for kind in ("fort", "barracks", "tower", "market"):
            preferred = sites.get(kind)
            if preferred in used or preferred is None:
                candidates = [cell for cell in owned if cell not in used]
                if kind == "market":
                    preferred = max(candidates, key=lambda cell: (
                        sum(board.base_cell_income(*nxt) for nxt in [cell, *board.neighbors(*cell)]
                            if board.owner[nxt[0]][nxt[1]] == actor), tuple(-value for value in cell)))
                else:
                    preferred = candidates[0]
            state.set_building(preferred, kind)
            used.add(preferred)
        mine = next((cell for cell in sorted(cells) if board.terrain[cell[0]][cell[1]] == MINE), owned[-1])
        state.set_pillage(mine, 1 + (ids.index(actor) % 3), claimed=True)
        state.factions[actor].gold = 600 + 25 * sum(board.terrain[r][c] == MINE for r, c in cells)

    # A mature-shaped authored checkpoint has no invented earlier cash ledger.
    state.turn_number, state.round_number = 10 * len(ids) + 1, 11
    state.turn_phases = {}
    initialize_turn_baseline(state, legacy=True)  # Current turn already prepared; no load-time salary.
    state.stats = {}
    state.events = []
    original_actor, original_phase = state.current_index, state.phase
    for index, actor in enumerate(ids):
        state.current_index, state.phase = index, state.factions[actor].controller
        target = stack_sites[actor][0]
        source = board.starts[actor]
        if source == target:
            source = next(cell for cell in sorted(board.territories[actor]) if cell != target)
        result = OrdersEngine(state).set_logistics(actor, source, target,
                                                   {"infantry": 2, "cavalry": 1})
        if not result.ok:
            raise AssertionError(result.reason)
    state.current_index, state.phase = original_actor, original_phase
    state.stats = {}
    ensure_stats(state, loaded=True)
    state.stats["game_id"] = "qa-yellow-" + _sha([size, faction_count, type(actual_seed).__name__, actual_seed])[:24]

    if full_memory:
        # Fixture-authoring reconnaissance period: use the real intel projection
        # to create large historical terrain/owner/object memory, then restore
        # current fog. Current foreign armies are projected ONLY where visible.
        actual = state.settings
        state.settings = board.settings = replace(actual, fog_enabled=False)
        refresh_intel(state)
        for actor in ids:
            view_for(state, actor)
        state.settings = board.settings = actual
        refresh_intel(state)
    state.refresh_economy()
    for actor in ids:
        if state.supplied_cells(actor) != frozenset(board.territories[actor]):
            raise AssertionError("Prepared region is disconnected from its actual capital")
    if (board.rng.getstate(), state.rng_ai.getstate()) != rng_before:
        raise AssertionError("QA preparation consumed world/AI decision RNG")
    state.validate_extensions()
    metadata = describe_rich_yellow(state)
    metadata.update(fixture="prepared-rich-yellow-v1", seed_type=type(actual_seed).__name__, seed=actual_seed,
                    fixture_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    full_memory=full_memory, generated_terrain_sha256=terrain_sha,
                    history="Authored QA position, not an observed campaign; prior reconnaissance stores static memory only.")
    return state, metadata


def build_rich_yellow_state(**options):
    return build_rich_yellow(**options)[0]


def describe_rich_yellow(state):
    from strategy.settings import MINE
    board = state.board
    factions = []
    for actor in state.turn_order:
        cells = board.territories[actor]
        factions.append({"actor": actor, "controller": state.factions[actor].controller,
            "profile": state.factions[actor].personality, "area": len(cells),
            "mines": sum(board.terrain[r][c] == MINE for r, c in cells),
            "troops": board.total_troops(actor), "cohorts": sum(len(board.armies[cell]) for cell in cells),
            "income": board.calc_income(actor), "gold": state.factions[actor].gold,
            "supplied": len(state.supplied_cells(actor)), "capital": state.capitals[actor],
            "memory_cells": len(state.intel.get(actor, {}).get("cells", {})),
            "buildings": dict(Counter(kind for cell, kind in state.buildings.items() if cell in cells)),
            "directives": len(state.logistics.get(actor, {}))})
    document = {"owner": board.owner, "terrain": board.terrain, "power": board.power,
        "armies": sorted((list(cell), groups) for cell, groups in board.armies.items()),
        "buildings": sorted((list(cell), kind) for cell, kind in state.buildings.items()),
        "ruins": sorted((list(cell), value) for cell, value in state.ruins.items()),
        "pillage": sorted((list(cell), value) for cell, value in state.pillage.items()),
        "capitals": [(actor, state.capitals[actor]) for actor in state.turn_order],
        "gold": [(actor, state.factions[actor].gold) for actor in state.turn_order],
        "logistics": [(actor, sorted((list(cell), item) for cell, item in state.logistics.get(actor, {}).items()))
                      for actor in state.turn_order],
        "turn": state.turn_number, "round": state.round_number, "current_actor": state.current_actor}
    return {"settings": asdict(state.settings), "factions": factions,
            "world_sha256": _sha(document), "world_rng_sha256": _sha(board.rng.getstate()),
            "ai_rng_sha256": _sha(state.rng_ai.getstate())}
