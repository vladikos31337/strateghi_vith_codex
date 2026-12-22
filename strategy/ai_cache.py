"""Local, bounded dependency caches for authorized detached AI simulations.

This cache never charges logical work or consumes RNG. Live states bypass it;
planning snapshots own their monotonic mutation logs and immutable knowledge.
"""
from .armies import CompactMemo

class PlanningCache:
    def __init__(self):
        self.board = self.settings = self.knowledge = self.deltas = None
        self.cursor = 0
        self.last = None
        self.model_epoch = None
        self.actor = self.capital = None
        self.radius = 0
        self.version = 0
        self.centers, self.guards, self.packets, self.source_lists = {}, {}, {}, {}
        self.attacks = {}
        self.normalizer = CompactMemo()

    def sync(self, state):
        board, settings = state.board, state.settings
        deltas = board._intel_deltas
        source = getattr(state, "_knowledge_source", None)
        actor = state.current_actor
        capital = state.capitals.get(actor)
        reset = (self.board is not board or self.settings is not settings
                 or self.knowledge is not source or self.deltas is not deltas
                 or self.model_epoch != board._intel_epoch or self.actor != actor
                 or len(deltas) < self.cursor
                 or self.cursor and deltas[self.cursor - 1] is not self.last)
        if reset:
            # Board/Snapshot have no State backreferences; do not retain State.
            self.board, self.settings, self.knowledge, self.deltas = board, settings, source, deltas
            self.model_epoch, self.actor, self.capital = board._intel_epoch, actor, capital
            self.radius = max(settings.archer_range, settings.artillery_range, 2)
            self.centers.clear()
            self.guards.clear()
            self.packets.clear()
            self.source_lists.clear()
            self.attacks.clear()
            self.normalizer.clear()
            self.version += 1
            self.cursor = len(deltas)
            self.last = deltas[-1] if deltas else None
            return self
        changed = {tuple(entry[1]) for entry in deltas[self.cursor:]}
        if changed:
            affected = set()
            n, radius = board.size, self.radius
            for r, c in changed:
                for rr in range(max(0, r - radius), min(n, r + radius + 1)):
                    for cc in range(max(0, c - radius), min(n, c + radius + 1)):
                        affected.add((rr, cc))
            for cell in affected:
                self.centers[cell] = self.centers.get(cell, 0) + 1
            self.version += 1
        if capital != self.capital:
            for cell in (self.capital, capital):
                if cell is not None:
                    self.centers[cell] = self.centers.get(cell, 0) + 1
            self.capital = capital
            self.version += 1
        self.cursor = len(deltas)
        self.last = deltas[-1] if deltas else None
        return self

    def guard(self, state, actor, cell, ignore, calculate):
        self.sync(state)
        key, epoch = (actor, cell, ignore), self.centers.get(cell, 0)
        cached = self.guards.get(key)
        if cached is None or cached[0] != epoch:
            cached = (epoch, calculate(state, actor, cell, ignore))
            self.guards[key] = cached
        return cached[1]

    def donor_packet(self, state, actor, cell, calculate):
        # Reservations may change without any army delta. Identity ranges, not
        # history length/order IDs/readiness snapshots, determine availability.
        from .orders import reserved_troops
        self.sync(state)
        reservation = tuple((tuple(item["lot_id"]), item["offset"], item["count"], item["type"])
                            for item in reserved_troops(state, actor, cell))
        key = (actor, cell)
        token = self.centers.get(cell, 0), reservation
        cached = self.packets.get(key)
        if cached is None or cached[0] != token:
            cached = token, calculate(state, actor, cell)
            self.packets[key] = cached
        return cached[1]

    @staticmethod
    def reservations(state, actor, cell):
        from .orders import reserved_troops
        return tuple((tuple(item["lot_id"]), item["offset"], item["count"], item["type"])
                     for item in reserved_troops(state, actor, cell))

    def attack(self, state, rules, actor, source, target, calculate):
        """Reuse a read-only forecast, never the execution of its action.

        Source's conservative guard radius includes the adjacent target, its
        supporters and line intermediates. Support reservations can change with
        no army delta, and therefore have their own exact identity token.
        """
        self.sync(state)
        support = tuple((cell, self.reservations(state, actor, cell))
                        for cell in state.board.neighbors(*target)
                        if state.board.owner[cell[0]][cell[1]] == actor)
        key = actor, source, target, rules
        from .turns import pending_turn_phases
        token = (self.centers.get(source, 0), state.phase, state.current_actor,
                 state.turn_number, pending_turn_phases(state), id(rules.settings),
                 tuple(state.alive_ids), support)
        cached = self.attacks.get(key)
        if cached is None or cached[0] != token:
            cached = token, calculate(state, rules, actor, source, target)
            self.attacks[key] = cached
        return cached[1]

    def top_sources(self, state, actor, donors):
        self.sync(state)
        token = self.version, frozenset(donors)
        cached = self.source_lists.get(actor)
        if cached is None or cached[0] != token:
            ordered = sorted(donors, key=lambda cell: (-state.board.power[cell[0]][cell[1]], cell))[:32]
            cached = token, ordered
            self.source_lists[actor] = cached
        return cached[1]


def planning_cache(state):
    if getattr(state, "_planning_only", False) is not True:
        return None
    cache = state.__dict__.get("_ai_dependency_cache")
    if cache is None:
        cache = state._ai_dependency_cache = PlanningCache()
    return cache.sync(state)
