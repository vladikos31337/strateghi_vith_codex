"""Bounded YELLOW decisions over an authorized, detached physical simulation."""
from __future__ import annotations

import math
import heapq
from collections import deque
from fractions import Fraction

from .ai import (AIPlan, RouteCommand, _front_memory, _goal_bonus, _path, _thaw,
                 _strategic_goals, execute_command)
from .ai_cache import planning_cache
from .armies import (SelectionError, army_at, compact, composition, count_troops,
                     identity_refs, select_troops, selection_key, iterate_with_normalization)
from .economy import forecast_upkeep, income_quote
from .orders import OrdersEngine
from .rules import Action, Rules, calculate_mixed_combat, calculate_ranged_combat, line_of_fire
from .settings import ARCHER, ARTILLERY, BRIDGE, CAVALRY, FOREST, INFANTRY, MINE, NEUTRAL, UNIT_TYPES


WEIGHTS = {
    "balanced": dict(expand=65, mine=180, attack=180, defend=220, shoot=150, market=42, supply=220),
    "aggressor": dict(expand=50, mine=120, attack=300, defend=150, shoot=180, market=24, supply=160),
    "economist": dict(expand=80, mine=300, attack=130, defend=180, shoot=150, market=48, supply=340),
    "defender": dict(expand=50, mine=170, attack=140, defend=360, shoot=190, market=36, supply=300),
}


def _pick(groups, amount, *, settings=None, fort=False):
    def key(item):
        weight = Fraction(1, 2) if item["type"] in {ARCHER, ARTILLERY} else Fraction(1)
        if settings is not None:
            if item["xp"] >= settings.veteran_xp:
                weight *= 1 + Fraction(str(settings.veteran_bonus))
            if item["type"] == CAVALRY:
                weight *= (1 - Fraction(str(settings.cavalry_fort_penalty)) if fort else
                           1 + Fraction(str(settings.cavalry_charge_bonus)) if not item["charge_used"] else 1)
        return (-weight, *selection_key(item))
    result = []
    for item in sorted(groups, key=key):
        take = min(amount, item["count"])
        if take:
            result.append(dict(item, count=take))
            amount -= take
        if not amount:
            break
    return tuple(compact(result))


def _trait_estimate(groups, actor):
    """Equivalent strengths, compact identities ONLY for hypothetical booleans.

    Actual actions/forecasts continue to use original physical identity ranges.
    All traits that affect the shared formula remain separate.
    """
    totals = {}
    for item in groups:
        key = (item["type"], item["xp"], item["shot_used"], item["charge_used"])
        totals[key] = totals.get(key, 0) + item["count"]
    result, offset = [], 0
    for (unit, xp, shot, charge), count in sorted(totals.items()):
        result.append(dict(lot_id=(actor, 1), offset=offset, count=count, type=unit,
                           xp=xp, shot_used=shot, charge_used=charge, recruit_id=None))
        offset += count
    return tuple(result)


def _asset(state, cell):
    board = state.board
    return (3 if board.terrain[cell[0]][cell[1]] == MINE else 1) + (
        2 if cell == state.capitals.get(state.current_actor) else 0) + (
        2 if cell in state.buildings else 0)


def _near_enemies(board, actor, cell, radius=3):
    r, c = cell
    return [(rr, cc) for rr in range(max(0, r - radius), min(board.size, r + radius + 1))
            for cc in range(max(0, c - radius), min(board.size, c + radius + 1))
            if abs(rr - r) + abs(cc - c) <= radius
            and board.owner[rr][cc] not in {NEUTRAL, actor}]


def _saved_purchase_bonus(snapshot, action):
    saved = snapshot.memory.get("bank_goal")
    if not isinstance(saved, dict) and not hasattr(saved, "get") or not saved or not isinstance(action, Action):
        return 0
    kind = {"expand": "capture", "reinforce": "recruit"}.get(saved.get("kind"), saved.get("kind"))
    if (kind == action.kind and tuple(saved.get("target", ())) == action.target
            and (kind != "recruit" or saved.get("unit_type", INFANTRY) == action.options.get("unit_type", INFANTRY))):
        return 20
    return 0


def _guard(state, actor, cell, ignore=None):
    """Only detached, authorized planning states may reuse local results."""
    cache = planning_cache(state)
    if cache is None:
        return _guard_uncached(state, actor, cell, ignore)
    return cache.guard(state, actor, cell, ignore, _guard_uncached)


def _guard_uncached(state, actor, cell, ignore=None):
    board, settings = state.board, state.settings
    defenders = army_at(board, cell)
    own = count_troops(defenders)
    if not own:
        return 1
    required, forces = 1, []
    for enemy in board.neighbors(*cell):
        er, ec = enemy
        if enemy == ignore or board.owner[er][ec] in {NEUTRAL, actor} or board.power[er][ec] <= 1:
            continue
        groups = army_at(board, enemy)
        # A visible enemy receives its public own-turn reset before replying.
        groups = [dict(item, shot_used=False, charge_used=False) for item in groups]
        attackers = _pick(groups, board.power[er][ec] - 1, settings=settings,
                          fort=state.buildings.get(cell) == "fort")
        support = tuple((nxt, ()) for nxt in board.neighbors(*cell)
                        if board.owner[nxt[0]][nxt[1]] == board.owner[er][ec]
                        and board.power[nxt[0]][nxt[1]] > 1)
        forecast = calculate_mixed_combat(settings, board.power[er][ec], attackers, defenders,
                                         terrain=board.terrain[cell[0]][cell[1]], building=state.buildings.get(cell), support=support)
        forces.append((board.power[er][ec], attackers, support))
        per_warrior = Fraction(forecast.raw_defense_numerator, forecast.raw_defense_denominator) / own
        needed = math.ceil(Fraction(forecast.attack_power, 1) / per_warrior) if per_warrior else own + 1
        required = max(required, needed + (1 if _asset(state, cell) >= 3 and forecast.attack_power > 1 else 0))
    effective_types = {(item["type"] in {ARCHER, ARTILLERY}, item["xp"] >= settings.veteran_xp) for item in defenders}
    if forces and required < own and len(effective_types) > 1:
        # Default send order moves the best units. Certify the actual weakest
        # suffix left at home, rather than assuming the whole army's average.
        def holds(count):
            kept, left = [], count
            for item in sorted(defenders, key=selection_key, reverse=True):
                take = min(left, item["count"])
                if take:
                    kept.append(dict(item, count=take))
                    left -= take
                if not left:
                    break
            return all(not calculate_mixed_combat(settings, total, attack, kept,
                terrain=board.terrain[cell[0]][cell[1]], building=state.buildings.get(cell), support=support).captured
                for total, attack, support in forces)
        low, high = required, own
        while low < high:
            middle = (low + high) // 2
            if holds(middle):
                high = middle
            else:
                low = middle + 1
        required = low
    if forces:
        ranged_loss = 0
        for enemy in _near_enemies(board, actor, cell, max(settings.archer_range, settings.artillery_range)):
            if enemy == ignore:
                continue
            distance = abs(enemy[0] - cell[0]) + abs(enemy[1] - cell[1])
            shooters = [dict(item, shot_used=False, charge_used=False) for item in army_at(board, enemy)
                        if item["type"] in {ARCHER, ARTILLERY} and distance <= getattr(settings, item["type"] + "_range")]
            if not shooters:
                continue
            _, known, reason = line_of_fire(state, actor, enemy, cell)
            if known and not reason:
                ranged_loss += calculate_ranged_combat(settings, board.power[enemy[0]][enemy[1]], shooters,
                    defenders, terrain=board.terrain[cell[0]][cell[1]], building=state.buildings.get(cell)).damage
        required += min(max(0, own - 1), ranged_loss)
    return required


def _attack(state, rules, actor, source, target):
    cache = planning_cache(state)
    if cache is not None:
        return cache.attack(state, rules, actor, source, target, _attack_uncached)
    return _attack_uncached(state, rules, actor, source, target)


def _attack_uncached(state, rules, actor, source, target):
    try:
        free = select_troops(state, actor, source, leave_garrison=False)
        amount = count_troops(free) - _guard(state, actor, source, target)
        if amount <= 0:
            return None, None
        selected = _pick(free, amount, settings=state.settings, fort=state.buildings.get(target) == "fort")
        action = Action("attack", actor, source=source, target=target, amount=amount,
                        options={"selection": identity_refs(selected)})
        forecast = rules.forecast(state, action)
        return action, forecast if forecast.ok else None
    except SelectionError:
        return None, None


def _spawn(state, actor, unit):
    return dict(lot_id=(actor, state.board.next_lot_ids[actor]), offset=0, count=1,
                type=unit, xp=0, shot_used=False, charge_used=False, recruit_id=None)


def _supply_components(state, actor, budget):
    supplied = state.supplied_cells(actor)
    remaining = set(state.board.territories[actor])
    membership, values, steps = {}, {}, 0
    for origin in sorted(remaining):
        if origin not in remaining or budget.exhausted:
            continue
        reached, pending = {origin}, deque([origin])
        value = 0
        while pending:
            cell = pending.popleft()
            membership[cell] = origin
            if state.pillage.get(cell, {}).get("remaining", 0) == 0:
                value += state.board.base_cell_income(*cell)
            for nxt in state.board.neighbors(*cell):
                if nxt in remaining and nxt not in reached:
                    reached.add(nxt)
                    pending.append(nxt)
            steps += 1
            if steps % 32 == 0:
                if not budget.take():
                    return supplied, membership, values
                if budget.yield_now:
                    yield
        remaining.difference_update(reached)
        values[origin] = value if not (reached & supplied) else 0
    return supplied, membership, values


def _supply_gain(state, target, components):
    supplied, membership, values = components
    neighbors = state.board.neighbors(*target)
    if not any(cell in supplied for cell in neighbors):
        return 0
    return sum(values.get(key, 0) for key in {membership[cell] for cell in neighbors if cell in membership})


def _goal_fields(snapshot, state, goals, components, budget):
    """Cooperatively search permitted terrain; no repeated river dead-end guess."""
    result, known_all = [], len(snapshot.known_cells) == snapshot.size ** 2
    size, infinity = snapshot.size, 10 ** 9
    costs = [None] * (size * size)
    for r, row in enumerate(snapshot.terrain):
        for c, kind in enumerate(row):
            if kind not in {-1, 2, 5}:
                costs[r * size + c] = (0 if snapshot.owner[r][c] == snapshot.actor else
                                      snapshot.settings.swamp_capture_multiplier if kind == 4 else 1)
        if r % 32 == 31:
            if not budget.take():
                return result
            if budget.yield_now:
                yield
    for goal in goals:
        target = goal["target"]
        origin = target[0] * size + target[1]
        values, pending, visited = [infinity] * (size * size), [(0, origin)], 0
        values[origin] = 0
        while pending:
            distance, index = heapq.heappop(pending)
            if distance != values[index]:
                continue
            r, c = divmod(index, size)
            neighbors = []
            if r: neighbors.append(index - size)
            if r + 1 < size: neighbors.append(index + size)
            if c: neighbors.append(index - 1)
            if c + 1 < size: neighbors.append(index + 1)
            next_distance = distance + costs[index]
            for nxt in neighbors:
                if costs[nxt] is not None and next_distance < values[nxt]:
                    values[nxt] = next_distance
                    heapq.heappush(pending, (next_distance, nxt))
            visited += 1
            if visited % 32 == 0:
                if not budget.take():
                    return result
                if budget.yield_now:
                    yield
        origins = components[0] if goal["kind"] == "restore" else state.board.territories[snapshot.actor]
        if known_all and not any(values[cell[0] * size + cell[1]] < infinity for cell in origins):
            continue
        distances = {divmod(index, size): value for index, value in enumerate(values) if value < infinity}
        goal["distances"] = distances
        result.append(goal)
    return result


def _memory(snapshot, state, frontier, targets, routes, goals):
    history = [item for item in _thaw(snapshot.memory).get("last_routes", [])
               if item["turn"] >= snapshot.turn_number - len(snapshot.faction_ids) * 2]
    history.extend(routes)
    memory = _front_memory(snapshot, state, frontier, targets, history, [g for g in goals if g["kind"] != "restore"])
    restores = [goal for goal in goals if goal["kind"] == "restore"
                and goal["target"] not in state.supplied_cells(snapshot.actor)]
    if restores:
        previous = _thaw(snapshot.memory).get("fronts", [])
        identifier = max([item["id"] for item in previous] + [item["id"] for item in memory["fronts"]] + [0]) + 1
        extra = []
        for goal in restores[:1]:
            old = next((item for item in previous if item["kind"] == "restore" and tuple(item["target"]) == goal["target"]), None)
            choices = frontier & state.supplied_cells(snapshot.actor) or state.supplied_cells(snapshot.actor)
            if choices:
                anchor = min(choices, key=lambda cell: (goal.get("distances", {}).get(cell, 10 ** 8), cell))
                extra.append(dict(id=old["id"] if old else identifier, anchor=anchor,
                                  target=goal["target"], since_turn=old["since_turn"] if old else snapshot.turn_number,
                                  kind="restore"))
        memory["fronts"] = [*extra, *memory["fronts"]][:snapshot.settings.ai_max_fronts]
        # A regular nearby front may have inherited the retained restore ID
        # through anchor matching. Preserve the still-active restore identity;
        # renumber only colliding regular fronts and rebuild their references.
        next_id = max([item["id"] for item in previous] + [item["id"] for item in memory["fronts"]] + [0]) + 1
        used = set()
        for item in memory["fronts"]:
            if item["id"] in used:
                item["id"] = next_id
                next_id += 1
            used.add(item["id"])
    memory["objectives"] = [dict(front_id=item["id"], target=item["target"], kind=item["kind"])
                            for item in memory["fronts"]]
    return memory


def _recruit_purpose(state, rules, actor, site, unit, weights, enemies, budget):
    """Concrete shared future combat/shot; no separate strength arithmetic."""
    born = _spawn(state, actor, unit)
    try:
        free = select_troops(state, actor, site, leave_garrison=False)
    except SelectionError:
        return 0
    score = 0
    for target in enemies:
        adjacent = target in state.board.neighbors(*site)
        if unit not in {ARCHER, ARTILLERY} and not adjacent:
            continue
        if not budget.take():
            break
        already_winning = False
        if adjacent:
            _, before = _attack(state, rules, actor, site, target)
            already_winning = before is not None and before.combat.captured
            amount = count_troops(free) + 1 - _guard(state, actor, site, target)
            if amount > 0:
                attackers = _pick([*free, born], amount, settings=state.settings,
                                  fort=state.buildings.get(target) == "fort")
                after = calculate_mixed_combat(state.settings, state.board.power[site[0]][site[1]] + 1,
                    attackers, army_at(state.board, target), terrain=state.board.terrain[target[0]][target[1]],
                    building=state.buildings.get(target), support=before.combat.support if before else ())
                if after.captured and (before is None or not before.combat.captured):
                    score = max(score, weights["attack"] + 120)
        if unit not in {ARCHER, ARTILLERY} or already_winning or state.board.power[target[0]][target[1]] <= 1:
            continue
        distance = abs(site[0] - target[0]) + abs(site[1] - target[1])
        if not 1 <= distance <= getattr(state.settings, unit + "_range"):
            continue
        line, known, reason = line_of_fire(state, actor, site, target)
        if reason or not known:
            continue
        ready = [item for item in free if item["type"] in {ARCHER, ARTILLERY} and not item["shot_used"]
                 and distance <= getattr(state.settings, item["type"] + "_range")]
        defenders = army_at(state.board, target)
        before_damage = calculate_ranged_combat(state.settings, state.board.power[site[0]][site[1]],
            ready, defenders, terrain=state.board.terrain[target[0]][target[1]], building=state.buildings.get(target)).damage
        price = max(1, getattr(state.settings, unit + "_cost") - 1)
        # Two/three rookie archers can be useful together although the first
        # alone rounds to zero. Evaluate that actual shared bundle, then buy1.
        for count in range(1, 5):
            if not budget.take():
                break
            hypothetical = dict(born, count=count)
            ranged = calculate_ranged_combat(state.settings, state.board.power[site[0]][site[1]] + count,
                [*ready, hypothetical], defenders, terrain=state.board.terrain[target[0]][target[1]],
                building=state.buildings.get(target))
            gain = ranged.damage - before_damage
            if gain > 0:
                funded = price * count <= state.factions[actor].gold
                future_income = income_quote(state, actor)["total"]
                if funded or future_income > 0:
                    value = weights["shoot"] * gain * 8 / (price * count) + 50
                    score = max(score, value if funded else value * .4)
                break
    return score


def _fort_value(state, actor, site, weights):
    current, improved = False, False
    own = army_at(state.board, site)
    best = 0
    for enemy in state.board.neighbors(*site):
        if state.board.owner[enemy[0]][enemy[1]] in {NEUTRAL, actor} or state.board.power[enemy[0]][enemy[1]] <= 1:
            continue
        attackers = _pick([dict(item, charge_used=False) for item in army_at(state.board, enemy)],
                          state.board.power[enemy[0]][enemy[1]] - 1, settings=state.settings)
        before = calculate_mixed_combat(state.settings, state.board.power[enemy[0]][enemy[1]],
            attackers, own, terrain=state.board.terrain[site[0]][site[1]], building=None)
        after = calculate_mixed_combat(state.settings, state.board.power[enemy[0]][enemy[1]],
            attackers, own, terrain=state.board.terrain[site[0]][site[1]], building="fort")
        if before.captured and not after.captured:
            best = max(best, weights["defend"] + 160)
        elif before.defender_losses > after.defender_losses:
            best = max(best, weights["defend"] * .6 + (before.defender_losses - after.defender_losses) * 12)
    return best


def _donor_packet_uncached(state, actor, source):
    try:
        free = select_troops(state, actor, source, leave_garrison=False)
    except SelectionError:
        return None
    amount = max(0, count_troops(free) - _guard(state, actor, source))
    return _pick(free, amount, settings=state.settings)


def _attainable(state, actor, site, gold, components, donors, *, target=None, hire_price=None):
    """Can current known reserves and this turn's affordable infantry do it?"""
    board = state.board
    member = components[1]
    cache = planning_cache(state)
    sources = (cache.top_sources(state, actor, donors) if cache is not None else
               sorted(donors, key=lambda cell: (-board.power[cell[0]][cell[1]], cell))[:32])
    entries = []
    for source in sources:
        selected = (cache.donor_packet(state, actor, source, _donor_packet_uncached)
                    if cache is not None else _donor_packet_uncached(state, actor, source))
        if selected is not None:
            entries.append((source, selected))
    groups = list(board.armies.get(site, ()))
    for source, selected in entries:
        if source != site and member.get(source) == member.get(site):
            groups.extend(selected)
    price = max(1, state.settings.recruit_cost - int(state.buildings.get(site) == "barracks")) if hire_price is None else hire_price
    affordable = gold // price
    if affordable:
        groups.append(dict(_spawn(state, actor, INFANTRY), count=affordable))
    groups = _trait_estimate(groups, actor)
    total = count_troops(groups)
    if target is not None:
        amount = total - _guard(state, actor, site, target)
        if amount <= 0:
            return False
        picked = _pick(groups, amount, settings=state.settings, fort=state.buildings.get(target) == "fort")
        result = calculate_mixed_combat(state.settings, total, picked, army_at(board, target),
                    terrain=board.terrain[target[0]][target[1]], building=state.buildings.get(target))
        return result.captured
    for enemy in board.neighbors(*site):
        if board.owner[enemy[0]][enemy[1]] in {NEUTRAL, actor} or board.power[enemy[0]][enemy[1]] <= 1:
            continue
        force = [dict(item, charge_used=False, shot_used=False) for item in army_at(board, enemy)]
        picked = _pick(force, board.power[enemy[0]][enemy[1]] - 1, settings=state.settings,
                       fort=state.buildings.get(site) == "fort")
        result = calculate_mixed_combat(state.settings, board.power[enemy[0]][enemy[1]], picked, groups,
                    terrain=board.terrain[site[0]][site[1]], building=state.buildings.get(site))
        if result.captured:
            return False
    return True


def plan_yellow(snapshot, state, budget, rng):
    cache = planning_cache(state)
    iterator = _plan_yellow_steps(snapshot, state, budget, rng)
    return (yield from iterate_with_normalization(iterator, cache.normalizer if cache else None))


def _plan_yellow_steps(snapshot, state, budget, rng):
    board, actor = state.board, snapshot.actor
    rules, engine = Rules(snapshot.settings), OrdersEngine(state)
    weights = WEIGHTS[snapshot.personality]
    owned, frontier, targets, market_scores, market_versions = [], set(), set(), {}, {}
    for owned_index, cell in enumerate(sorted(board.territories[actor])):
        # One modern world-scan unit covers a fixed four-cell chunk. Expensive
        # tactical candidates below remain charged separately across replans.
        if owned_index % 4 == 0 and not budget.take():
            break
        owned.append(cell)
        adjacent = board.neighbors(*cell)
        market_scores[cell] = board.base_cell_income(*cell) + sum(board.base_cell_income(*nxt)
                             for nxt in adjacent if board.owner[nxt[0]][nxt[1]] == actor)
        market_versions[cell] = 0
        if any(board.owner[r][c] != actor for r, c in adjacent):
            frontier.add(cell)
            targets.update(pos for pos in adjacent if board.owner[pos[0]][pos[1]] != actor)
        if owned_index % 4 == 3 and budget.yield_now:
            yield
    market_heap = [(-score, cell, 0) for cell, score in market_scores.items()]
    heapq.heapify(market_heap)
    goals = yield from _strategic_goals(snapshot, state, owned, budget)
    for cell in sorted(board.armies):
        if board.owner[cell[0]][cell[1]] not in {NEUTRAL, actor} and len(goals) < snapshot.settings.ai_max_fronts * 2:
            goals.append(dict(target=cell, kind="attack", retained=False))
    commands, routes, spent_targets = [], [], set()
    routed_sources, routed_targets, failed_sources = set(), set(), set()
    donor_sites = {cell for cell in owned if board.power[cell[0]][cell[1]] > 1}
    shooter_sites = {cell for cell in owned if any(item["type"] in {ARCHER, ARTILLERY}
                                                  for item in board.armies.get(cell, ()))}
    bank_candidates = []
    supply_key, components, prepared_goals = None, (frozenset(), {}, {}), False
    # This is a response-sized planning batch, not an action limit: AITurn
    # executes it and replans in the SAME own turn with the remaining ledger.
    large_perception = (len(owned) >= 512 or len(snapshot.known_cells) >= 4096
                        or len(snapshot.armies or {}) >= 2048)
    batch_limit = 8 if snapshot.size >= 64 and large_perception else None
    while (not budget.exhausted and len(state.alive_ids) > 1
           and (batch_limit is None or len(commands) < batch_limit)):
        candidates, needs = [], []
        bank_candidates = []
        gold = state.factions[actor].gold
        enemy_cells = [cell for cell in board.armies if board.owner[cell[0]][cell[1]] not in {NEUTRAL, actor}]
        key = board._owned_path_versions.get(actor, 0)
        if key != supply_key:
            components = yield from _supply_components(state, actor, budget)
            supply_key = key
        if not prepared_goals:
            for target, value in sorted(components[2].items(), key=lambda item: (-item[1], item[0])):
                if value > 0 and not any(goal["kind"] == "restore" and goal["target"] == target for goal in goals):
                    goals.insert(0, dict(target=target, kind="restore", retained=True))
                    break
            goals = yield from _goal_fields(snapshot, state, goals, components, budget)
            prepared_goals = True
        for target in sorted(targets):
            if not budget.take():
                break
            r, c = target
            if board.owner[r][c] == actor:
                continue
            if board.owner[r][c] is NEUTRAL:
                action = Action("capture", actor, target=target)
                preview = rules.forecast(state, action)
                base = weights["mine"] if board.terrain[r][c] == MINE else weights["expand"]
                if board.terrain[r][c] == FOREST:
                    base *= .4
                score = base * 3 / max(3, preview.cost)
                score += _goal_bonus(state, actor, target, goals)
                gain = _supply_gain(state, target, components)
                if gain:
                    score += weights["supply"] + gain * 24
                ruin = state.ruins.get(target)
                if ruin and not ruin["used"]:
                    score += 50 + (ruin["amount"] * 12 if ruin["kind"] != "intel" else 25)
                if preview.ok:
                    candidates.append((score, action))
                elif preview.code == "insufficient_gold":
                    bank_candidates.append((score, action, preview.cost))
            elif target not in spent_targets:
                for source in board.neighbors(*target):
                    if board.owner[source[0]][source[1]] != actor:
                        continue
                    action, preview = _attack(state, rules, actor, source, target)
                    if preview is not None and preview.combat.captured:
                        score = weights["attack"] + (65 if board.terrain[r][c] == MINE else 0)
                        score += _goal_bonus(state, actor, target, goals)
                        if board.terrain[r][c] == BRIDGE:
                            score += 45  # observed chokepoint, not secret enemy supply
                        if snapshot.personality == "aggressor" and not state.pillage.get(target, {}).get("claimed"):
                            action = Action(action.kind, actor, source=source, target=target, amount=action.amount,
                                            options={**action.options, "pillage": True})
                        candidates.append((score, action))
            if budget.yield_now:
                yield
        # Bounded strategic attention; scanning the owned world above is separate
        # from expensive per-site combat/economic forecasts.
        important = {cell for cell in owned if board.terrain[cell[0]][cell[1]] == MINE or cell in state.buildings}
        attention = snapshot.settings.ai_attention_sites
        military = sorted(frontier, key=lambda cell: (not bool(_near_enemies(board, actor, cell)),
                          -_goal_bonus(state, actor, cell, goals, site=True), -_asset(state, cell), cell))
        factories = sorted(cell for cell in important if state.buildings.get(cell) == "barracks")
        assets = sorted(important, key=lambda cell: (-_asset(state, cell), cell))
        sites = list(dict.fromkeys([*military[:attention // 2], *factories[:attention // 6],
                                   *assets[:attention // 6], *military]))[:attention]
        for site_index, site in enumerate(sites):
            if not budget.take():
                break
            if board.owner[site[0]][site[1]] != actor:
                continue
            power, guard = board.power[site[0]][site[1]], _guard(state, actor, site)
            deficit = max(0, guard - power)
            adjacent_enemies = [cell for cell in board.neighbors(*site)
                                if board.owner[cell[0]][cell[1]] not in {NEUTRAL, actor}]
            offensive = 0
            for target in adjacent_enemies:
                _, attack = _attack(state, rules, actor, site, target)
                if attack is None or not attack.combat.captured:
                    missing = (max(1, attack.combat.defense_power + 1 - attack.combat.attack_power)
                               if attack is not None else board.power[target[0]][target[1]] + 1)
                    offensive = max(offensive, missing)
            demand = max(deficit, offensive)
            near = _near_enemies(board, actor, site)
            need_score = weights["defend"] + _asset(state, site) * 8 if deficit else weights["attack"] * .6
            defend_now = not deficit or _attainable(state, actor, site, gold, components, donor_sites)
            attack_now = any(_attainable(state, actor, site, gold, components, donor_sites, target=target)
                             for target in adjacent_enemies) if offensive else False
            if demand:
                needs.append((need_score + _goal_bonus(state, actor, site, goals, site=True), site, demand))
            if demand or near:
                for unit in UNIT_TYPES:
                    if not budget.take():
                        break
                    action = Action("recruit", actor, target=site, options={"unit_type": unit})
                    preview = rules.forecast(state, action)
                    if not preview.ok and preview.code != "insufficient_gold":
                        continue
                    efficiency = (1 if unit in {INFANTRY, CAVALRY} else .5) * 2 / max(1, preview.cost)
                    score = need_score * efficiency if demand and (deficit and defend_now or offensive and attack_now) else 0
                    score = max(score, _recruit_purpose(state, rules, actor, site, unit, weights, near, budget))
                    if not preview.ok:
                        if preview.code == "insufficient_gold" and score > 0:
                            bank_candidates.append((score, action, preview.cost))
                        continue
                    if preview.upkeep_preview and preview.upkeep_preview["demobilize"]:
                        continue
                    if score > 0:
                        candidates.append((score, action))
                if site not in state.buildings and demand >= 9 and (defend_now or attack_now):
                    action = Action("build_barracks", actor, target=site)
                    preview = rules.forecast(state, action)
                    saving = demand * (state.settings.recruit_cost - max(1, state.settings.recruit_cost - 1)) - preview.cost
                    if preview.ok and saving > 0 and gold - preview.cost >= 2:
                        candidates.append((need_score * 1.15 + saving * 4, action))
            if site not in state.buildings and near:
                fort_score = _fort_value(state, actor, site, weights)
                if fort_score:
                    action = Action("build_fort", actor, target=site)
                    preview = rules.forecast(state, action)
                    if preview.ok:
                        candidates.append((fort_score, action))
                    elif preview.code == "insufficient_gold":
                        bank_candidates.append((fort_score, action, preview.cost))
                # Construct a real production site for a known legal firing lane.
                lanes = []
                for target in near:
                    line, known, reason = line_of_fire(state, actor, site, target)
                    if known and not reason and board.power[target[0]][target[1]] > 1:
                        lanes.append(target)
                if lanes and defend_now:
                    action = Action("build_barracks", actor, target=site)
                    preview = rules.forecast(state, action)
                    value = weights["shoot"] * .75 + (40 if any(state.buildings.get(target) == "fort" for target in lanes) else 0)
                    if preview.ok and gold - preview.cost >= min(max(1, state.settings.archer_cost - 1), max(1, state.settings.artillery_cost - 1)):
                        candidates.append((value, action))
                    elif preview.code == "insufficient_gold":
                        bank_candidates.append((value, action, preview.cost))
            if budget.yield_now or site_index % 4 == 3:
                yield
        # Rear barracks is a concrete discounted/advanced production site.
        # Its current-turn cohort is routed normally; the stable directive also
        # serves a later initial dispatch if a work-limited turn leaves surplus.
        for factory in factories[:max(2, attention // 6)]:
            if not budget.take() or budget.exhausted:
                break
            possible = [need for need in needs if need[1] != factory
                        and components[1].get(need[1]) == components[1].get(factory)]
            if not possible or _near_enemies(board, actor, factory, 1):
                continue
            previous = state.logistics.get(actor, {}).get(factory)
            retained = next((need for need in possible if previous and previous["enabled"]
                             and tuple(previous["target"]) == need[1]), None)
            value, recipient, amount_needed = retained or max(possible, key=lambda need: (
                need[0], -abs(factory[0] - need[1][0]) - abs(factory[1] - need[1][1]), need[1]))
            affordable_price = max(1, state.settings.recruit_cost - 1)
            threatened = _guard(state, actor, recipient) > board.power[recipient[0]][recipient[1]]
            defendable = not threatened or _attainable(state, actor, recipient, gold, components, donor_sites,
                                                       hire_price=affordable_price)
            breakable = any(_attainable(state, actor, recipient, gold, components, donor_sites,
                            target=target, hire_price=affordable_price)
                            for target in board.neighbors(*recipient)
                            if board.owner[target[0]][target[1]] not in {NEUTRAL, actor})
            if not defendable and not breakable:
                continue
            distance = abs(factory[0] - recipient[0]) + abs(factory[1] - recipient[1])
            reserve = {INFANTRY: max(1, _guard(state, actor, factory))}
            matches = (previous and previous["enabled"] and tuple(previous["target"]) == recipient
                       and previous["reserve"] == reserve)
            if not matches and (gold > 0 or income_quote(state, actor)["total"] > 0):
                action = Action("set_logistics", actor, source=factory, target=recipient,
                                options={"reserve": reserve, "enabled": True})
                if rules.forecast(state, action).ok:
                    candidates.append((value * 2.6, action))
            for unit in UNIT_TYPES:
                try:
                    available = select_troops(state, actor, factory, leave_garrison=False)
                    ready_surplus = count_troops(available) - _guard(state, actor, factory)
                except SelectionError:
                    ready_surplus = 0
                if ready_surplus >= amount_needed:
                    break  # deliver the funded packet instead of buying50 more
                if not budget.take():
                    break
                action = Action("recruit", actor, target=factory, options={"unit_type": unit})
                preview = rules.forecast(state, action)
                if not preview.ok and preview.code != "insufficient_gold":
                    continue
                purpose = _recruit_purpose(state, rules, actor, recipient, unit, weights,
                                           _near_enemies(board, actor, recipient), budget)
                efficient = value * (1 if unit in {INFANTRY, CAVALRY} else .5) * 2 / max(1, preview.cost)
                score = max(purpose, efficient / (1 + distance * .08))
                if preview.ok and not preview.upkeep_preview["demobilize"]:
                    candidates.append((score, action))
                elif preview.code == "insufficient_gold":
                    bank_candidates.append((score, action, preview.cost))
            yield
        # Current visible ranged opportunities use shared knowledge/LOS first.
        shooters = [cell for cell in shooter_sites if any(item["type"] in {ARCHER, ARTILLERY}
                                                and not item["shot_used"] for item in board.armies.get(cell, ()))]
        for source in shooters:
            for target in _near_enemies(board, actor, source, max(state.settings.archer_range, state.settings.artillery_range)):
                if not budget.take():
                    break
                if abs(source[0] - target[0]) + abs(source[1] - target[1]) > state.settings.artillery_range:
                    continue
                action = Action("shoot", actor, source=source, target=target)
                preview = rules.forecast(state, action)
                if preview.ok and preview.ranged.damage:
                    score = weights["shoot"] + preview.ranged.damage * 18
                    _, melee = _attack(state, rules, actor, source, target) if target in board.neighbors(*source) else (None, None)
                    if melee is not None:
                        after = calculate_mixed_combat(state.settings, board.power[source[0]][source[1]],
                            melee.combat.attacker_selection, preview.ranged.defender_survivors,
                            terrain=board.terrain[target[0]][target[1]], building=state.buildings.get(target),
                            support=melee.combat.support)
                        if after.captured and (not melee.combat.captured or after.attacker_losses < melee.combat.attacker_losses):
                            score = max(score, weights["attack"] + 80)
                    candidates.append((score, action))
                if budget.yield_now:
                    yield
            if budget.exhausted:
                break
        # Reinforcement directions share exactly the donor/recipient guard rule.
        for source in sorted(donor_sites, key=lambda cell: (-board.power[cell[0]][cell[1]], cell)):
            if not budget.take():
                break
            if source in failed_sources or source in routed_targets or not needs:
                continue
            try:
                free = select_troops(state, actor, source, leave_garrison=False)
            except SelectionError:
                continue
            surplus = count_troops(free) - _guard(state, actor, source)
            eligible = [need for need in needs if need[1] != source
                        and components[1].get(need[1]) == components[1].get(source)]
            if surplus > 0 and eligible:
                value, target, deficit = max(eligible, key=lambda need: (need[0],
                    -abs(source[0] - need[1][0]) - abs(source[1] - need[1][1]), need[1]))
                past = _thaw(snapshot.memory).get("last_routes", []) + routes
                reverse = any(tuple(item["source"]) == target and tuple(item["target"]) == source
                    and _guard(state, actor, target) <= item.get("source_guard", 0)
                    and board.power[target[0]][target[1]] >= item.get("source_after", 0) for item in past)
                if not reverse:
                    candidates.append((value + 10, (source, target, min(surplus, deficit))))
                    break
            if budget.yield_now:
                yield
        # Shared marginal market income, safe sites, no overlapping ×4 fantasy.
        if market_heap:
            market_sites, seen = [], set()
            for _ in range(max(16, attention * 2)):
                if not market_heap or len(market_sites) >= max(8, attention // 2):
                    break
                priority, site, version = heapq.heappop(market_heap)
                if site in seen or version != market_versions.get(site) or site in state.buildings:
                    continue
                seen.add(site)
                market_sites.append((priority, site, version))
            retained_markets = []
            for priority, site, version in market_sites:
                if not budget.take():
                    break
                if site in state.buildings or _near_enemies(board, actor, site, 2):
                    continue
                action = Action("build_market", actor, target=site)
                preview = rules.forecast(state, action)
                delta = preview.income_preview["delta"] if preview.income_preview else 0
                if preview.ok and delta > 0 and preview.cost <= delta * snapshot.settings.ai_market_payback_turns:
                    candidates.append((weights["market"] * delta * 3 / preview.cost, action))
                    retained_markets.append((priority, site, version))
                elif preview.code == "insufficient_gold" and delta > 0 and preview.cost <= delta * snapshot.settings.ai_market_payback_turns:
                    bank_candidates.append((weights["market"] * delta * 3 / preview.cost, action, preview.cost))
                    retained_markets.append((priority, site, version))
                if budget.yield_now:
                    yield
            for entry in retained_markets:
                heapq.heappush(market_heap, entry)
        if not candidates or budget.exhausted:
            break
        candidates = [(score + _saved_purchase_bonus(snapshot, command), command) for score, command in candidates]
        if snapshot.difficulty in {"novice", "easy"}:
            best = max(item[0] for item in candidates)
            chosen = rng.choice([item for item in candidates if item[0] >= best * .55])[1]
        else:
            chosen = max(((score + rng.random() * .001, command) for score, command in candidates), key=lambda item: item[0])[1]
        if isinstance(chosen, tuple):
            source, target, amount = chosen
            path = yield from _path(state, source, target, budget)
            routed_sources.add(source)
            if path is None:
                failed_sources.add(source)
                continue
            picked = select_troops(state, actor, source, amount)
            chosen = RouteCommand(actor, source, target, amount, path, selection=identity_refs(picked))
        if not budget.take():
            break
        result = execute_command(state, chosen, rules)
        if not result.ok:
            break
        commands.append(chosen)
        for cell in {chosen.target, chosen.source}:
            if cell is not None and board.owner[cell[0]][cell[1]] == actor:
                if board.power[cell[0]][cell[1]] > 1:
                    donor_sites.add(cell)
                else:
                    donor_sites.discard(cell)
                if any(item["type"] in {ARCHER, ARTILLERY} for item in board.armies.get(cell, ())):
                    shooter_sites.add(cell)
        if isinstance(chosen, RouteCommand):
            routed_targets.add(chosen.target)
            routes.append(dict(source=chosen.source, target=chosen.target, amount=chosen.amount, turn=snapshot.turn_number,
                               source_guard=_guard(state, actor, chosen.source),
                               source_after=board.power[chosen.source[0]][chosen.source[1]] - chosen.amount))
        elif chosen.kind in {"capture", "attack"}:
            spent_targets.add(chosen.target)
            cell = chosen.target
            if cell not in owned:
                owned.append(cell)
            frontier.add(cell)
            targets.update(pos for pos in board.neighbors(*cell) if board.owner[pos[0]][pos[1]] != actor)
            for rr in range(max(0, cell[0] - 2), min(board.size, cell[0] + 3)):
                for cc in range(max(0, cell[1] - 2), min(board.size, cell[1] + 3)):
                    at = (rr, cc)
                    if board.owner[rr][cc] == actor:
                        score = board.base_cell_income(rr, cc) + sum(board.base_cell_income(*nxt)
                                for nxt in board.neighbors(rr, cc) if board.owner[nxt[0]][nxt[1]] == actor)
                        market_scores[at] = score
                        market_versions[at] = market_versions.get(at, 0) + 1
                        heapq.heappush(market_heap, (-score, at, market_versions[at]))
        while engine.active and budget.take():
            engine.step()
            yield
        if isinstance(chosen, RouteCommand):
            for cell in (chosen.source, chosen.target):
                if board.power[cell[0]][cell[1]] > 1:
                    donor_sites.add(cell)
                else:
                    donor_sites.discard(cell)
                if any(item["type"] in {ARCHER, ARTILLERY} for item in board.armies.get(cell, ())):
                    shooter_sites.add(cell)
        if budget.yield_now:
            yield
    memory = _memory(snapshot, state, frontier, targets, routes, goals)
    memory.pop("bank_goal", None)
    batched = batch_limit is not None and len(commands) >= batch_limit
    stop, bank = ("work_limit" if budget.exhausted else "batch_ready" if batched else "no_useful_actions"), None
    articles = income_quote(state, actor)
    future = forecast_upkeep(state, actor, gold=state.factions[actor].gold + articles["total"],
                             eligible_base=articles["supplied_base_income"])
    if not budget.exhausted and not batched and future["gold_after"] > state.factions[actor].gold:
        affordable_later = [item for item in bank_candidates if item[2] > state.factions[actor].gold]
        if affordable_later:
            priority, purchase, cost = max(affordable_later, key=lambda item: item[0] + _saved_purchase_bonus(snapshot, item[1]))
            gain = future["gold_after"] - state.factions[actor].gold
            turns = math.ceil((cost - state.factions[actor].gold) / gain)
            if turns > snapshot.settings.ai_bank_horizon:
                return AIPlan.from_snapshot(snapshot, commands, rng_after=rng.getstate(), memory=memory,
                                            work_done=budget.done, stop_reason=stop)
            bank = dict(kind=purchase.kind, target=purchase.target, cost=cost,
                        have=state.factions[actor].gold, missing=cost - state.factions[actor].gold,
                        unit_type=purchase.options.get("unit_type", INFANTRY), priority=priority,
                        expected_net_income=gain, turns=turns)
            stop, memory["bank_goal"] = "save_goal", bank
    if bank is None:
        memory.pop("bank_goal", None)
    return AIPlan.from_snapshot(snapshot, commands, rng_after=rng.getstate(), memory=memory,
                                work_done=budget.done, stop_reason=stop, bank_goal=bank)
