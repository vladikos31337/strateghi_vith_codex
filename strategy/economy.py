"""Cached ownership-connected supply and shared effective income articles."""

from collections import deque
import copy

from .settings import BRIDGE, FOREST, MINE, PLAIN, SWAMP


def upkeep_quote(troops, owned_cells, eligible_base, gold, *, settings=None):
    values = (troops, owned_cells, eligible_base, gold)
    if any(type(value) is not int or value < 0 for value in values):
        raise ValueError("Параметры содержания должны быть неотрицательными целыми числами.")
    enabled = settings is None or settings.upkeep_enabled
    base = 10 if settings is None else settings.upkeep_base_free
    factor = 2 if settings is None else settings.upkeep_income_factor
    divisor = 5 if settings is None else settings.upkeep_divisor
    field, free = max(0, troops - owned_cells), base + factor * eligible_base
    cost = (max(0, field - free) + divisor - 1) // divisor if enabled else 0
    demobilize = max(0, field - free - divisor * gold) if enabled else 0
    final_troops = troops - demobilize
    final_field = max(0, final_troops - owned_cells)
    final_cost = (max(0, final_field - free) + divisor - 1) // divisor if enabled else 0
    return dict(enabled=enabled, troops=troops, owned_cells=owned_cells, field=field,
                eligible_base=eligible_base, free=free, cost=cost, gold_before=gold,
                balance_without_demob=gold - cost, deficit=max(0, cost - gold), demobilize=demobilize,
                final_troops=final_troops, final_field=final_field, final_cost=final_cost,
                gold_after=gold - final_cost)


def forecast_upkeep(state, actor, *, gold=None, eligible_base=None, troops_delta=0):
    if type(actor) not in (str, int) or actor not in state.factions or type(troops_delta) is not int:
        raise ValueError("Некорректная сторона или изменение армии для содержания.")
    board = _pure_current(state.board, actor)
    troops = board.total_troops(actor) + troops_delta
    return upkeep_quote(troops, board.count_cells(actor),
                        board._income_articles.get(actor, {}).get("supplied_base_income", 0) if eligible_base is None else eligible_base,
                        state.factions[actor].gold if gold is None else gold, settings=state.settings)


def income_quote(state, actor):
    if type(actor) not in (str, int) or actor not in state.factions:
        raise ValueError("Неизвестная сторона прогноза дохода.")
    board = _pure_current(state.board, actor)
    return dict(board._income_articles[actor])


def demobilization_plan(state, actor, count):
    """Pure compact loss ranges; all classes/reservations obey physical min1."""
    from .armies import army_at, casualty_key, compact
    if type(count) is not int or count < 0:
        raise ValueError("Некорректное число демобилизованных.")
    if not count:
        return ()
    candidates, capacity = [], {}
    for cell in state.board.territories[actor]:
        capacity[cell] = max(0, state.board.power[cell[0]][cell[1]] - state.settings.min_garrison)
        for item in army_at(state.board, cell):
            key = casualty_key(item)
            candidates.append(((key[0], key[1], cell, *key[2:]), cell, item))
    selected, remaining = {}, count
    for _, cell, item in sorted(candidates, key=lambda row: row[0]):
        take = min(remaining, item["count"], capacity[cell])
        if take:
            selected.setdefault(cell, []).append(dict(item, count=take))
            capacity[cell] -= take
            remaining -= take
        if not remaining:
            break
    if remaining:
        raise ValueError("Нельзя демобилизовать гарнизон1 или отсутствующих воинов.")
    return tuple(dict(cell=cell, troops=tuple(compact(groups))) for cell, groups in sorted(selected.items()))


def settle_upkeep(state, actor, *, eligible_base=None):
    from .turns import ensure_turn_phase, _native
    from .armies import mark_used, remove_troops, resolve_troops
    record = ensure_turn_phase(state, actor)
    previous = record["receipts"].get("upkeep")
    if previous is not None:
        return _native(previous)
    if "upkeep" in record["completed"]:
        gold = state.factions[actor].gold
        return dict(paid=0, gold_before=gold, gold_after=gold, demobilize=0, removed=(),
                    skipped=True, initial=record["initial"], legacy=record["legacy"])
    quote = forecast_upkeep(state, actor, eligible_base=eligible_base)
    removed = demobilization_plan(state, actor, quote["demobilize"])
    # Validate every range before the first physical/wallet mutation.
    for item in removed:
        resolve_troops(state.board, item["cell"], item["troops"])
    for item in removed:
        mark_used(state, item["troops"], "upkeep")
        remove_troops(state.board, item["cell"], item["troops"])
    final = forecast_upkeep(state, actor, eligible_base=quote["eligible_base"])
    paid = final["cost"]
    if paid > state.factions[actor].gold:
        raise ValueError("После демобилизации содержание остаётся неоплаченным.")
    state.factions[actor].gold -= paid
    receipt = dict(quote, paid=paid, actual_cost=paid, gold_after=state.factions[actor].gold,
                   final_cost=paid, final_troops=state.board.total_troops(actor), removed=removed,
                   turn_number=state.turn_number)
    record["receipts"]["upkeep"] = _native(receipt)
    if paid or removed:
        state.touch()
    return _native(receipt)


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
