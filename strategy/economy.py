"""Cached ownership-connected supply and shared effective income articles."""

from collections import deque
import copy

from .settings import BRIDGE, FOREST, MINE, PLAIN, SWAMP


def _pure_current(board, actor):
    if actor not in board._supply_dirty and actor not in board._economy_dirty:
        return board
    detached = copy.copy(board)
    for field in ("_supplied", "_cell_incomes", "_income_articles", "_capitals", "income",
                  "_economy_versions", "_economy_knowledge", "_previous_cell_incomes"):
        setattr(detached, field, dict(getattr(board, field)))
    detached._supply_dirty = set(board._supply_dirty)
    detached._economy_dirty = set(board._economy_dirty)
    refresh(detached)
    return detached


def preview_building_income(state_or_board, actor, cell, kind):
    """Pure local market preview using the same cached supply/base articles."""
    board = getattr(state_or_board, "board", state_or_board)
    if (type(actor) not in (str, int) or actor not in board.faction_ids
            or not board.in_bounds(cell) or board.owner[cell[0]][cell[1]] != actor):
        raise ValueError("Некорректная сторона или сектор прогноза дохода.")
    current = _pure_current(board, actor)
    cell = tuple(cell)
    supplied = current._supplied.get(actor, frozenset())
    receivers = []
    for target in sorted({cell, *current.neighbors(*cell)}):
        if current.owner[target[0]][target[1]] != actor:
            continue
        before = current._cell_incomes[actor].get(target, 0)
        base = current.base_cell_income(*target)
        eligible = (kind == "market" and cell in supplied and target in supplied
                    and current._pillage.get(target, {}).get("remaining", 0) == 0)
        delta = base if eligible and before == base else 0
        receivers.append(dict(cell=target, before=before, after=before + delta,
                              delta=delta, eligible=eligible))
    before = current.income.get(actor, 0)
    delta = sum(item["delta"] for item in receivers)
    return dict(before=before, after=before + delta, delta=delta, receivers=receivers)


def invalidate(board, actors=None, *, connectivity=False):
    actors = set(board.faction_ids if actors is None else actors) & set(board.faction_ids)
    board._economy_dirty.update(actors)
    if connectivity:
        board._supply_dirty.update(actors)


def _component(board, origin, owned):
    reached, queue = {origin}, deque([origin])
    while queue:
        r, c = queue.popleft()
        for nxt in board.neighbors(r, c):
            if nxt in owned and nxt not in reached:
                reached.add(nxt)
                queue.append(nxt)
    return reached


def refresh(board):
    for actor in tuple(board._supply_dirty):
        owned = {cell for cell in board.territories[actor] if board.is_passable(cell)}
        if not board.settings.supply_enabled:
            supplied = owned
        else:
            capital = board._capitals.get(actor)
            if capital not in owned:
                components, remaining = [], set(owned)
                while remaining:
                    component = _component(board, min(remaining), owned)
                    remaining.difference_update(component)
                    components.append(component)
                if components:
                    chosen = min(components, key=lambda group: (
                        -len(group), -sum(board.base_cell_income(*cell) for cell in group), min(group)))
                    capital = min(chosen, key=lambda cell: (-board.base_cell_income(*cell), cell))
                else:
                    capital = None
                board._capitals[actor] = capital
            supplied = _component(board, capital, owned) if capital is not None else set()
        board._supplied[actor] = frozenset(supplied)
        board._supply_rebuilds += 1
        board._economy_dirty.add(actor)
    board._supply_dirty.clear()
    for actor in tuple(board._economy_dirty):
        supplied = board._supplied.get(actor, frozenset())
        market_reach = set()
        for cell, kind in board._buildings.items():
            if kind == "market" and cell in supplied and board.owner[cell[0]][cell[1]] == actor:
                market_reach.add(cell)
                market_reach.update(board.neighbors(*cell))
        articles = dict(land=0, mine=0, forest=0, swamp=0, base_income=0,
                        supply_lost=0, pillage_lost=0, market_bonus=0,
                        supplied_base_income=0, total=0)
        values = {}
        for cell in board.territories[actor]:
            r, c = cell
            base = board.base_cell_income(r, c)
            category = {MINE: "mine", FOREST: "forest", SWAMP: "swamp"}.get(board.terrain[r][c], "land")
            articles[category] += base
            articles["base_income"] += base
            value = base
            if cell not in supplied:
                articles["supply_lost"] += base
                value = 0
            elif board._pillage.get(cell, {}).get("remaining", 0) > 0:
                articles["pillage_lost"] += base
                value = 0
            else:
                articles["supplied_base_income"] += base
                if cell in market_reach:
                    articles["market_bonus"] += base
                    value += base
            values[cell] = value
            articles["total"] += value
        board._cell_incomes[actor] = values
        knowledge = (board._capitals.get(actor), supplied)
        if (board._economy_knowledge.get(actor) != knowledge
                or board._previous_cell_incomes.get(actor) != values):
            board._economy_versions[actor] = board._economy_versions.get(actor, 0) + 1
        board._economy_knowledge[actor] = knowledge
        board._previous_cell_incomes[actor] = values
        board._income_articles[actor] = articles
        board.income[actor] = articles["total"]
    board._economy_dirty.clear()
