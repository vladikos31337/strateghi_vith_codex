# Stage 1 contracts

Coordinates are always (row, column). Faction IDs are arbitrary str | int
(including 0); None is neutral. PLAYER=1, AI=2, PLAIN=0, MINE=1, MOUNTAIN=2.

## Settings and factions

GameSettings is a validated dataclass in strategy.settings:
map_size=100, capture_cost=3, recruit_cost=2, plain_income=1,
mine_income=3, initial_gold=6, initial_power=3,
mountain_density=6/64, mine_density=4/64, start_clear_radius=2,
seed=None, rules_version=1, generator_version=1 (world_version alias), save_version=1.
min_garrison=1 is fixed to preserve the original rule. Tower settings:
tower_cost=6, tower_radius=3 (tower_vision_radius alias), base_vision_radius=2,
spy_cost=4, spy_radius=1. BoardModel.towers is a set of cell coordinates.
UI map choices are MAP_SIZES=(64,100,150). Small maps remain usable for
headless tests. Settings contain no Tk imports.

Faction is a mutable dataclass in strategy.model with id, name,
controller="human", gold=6, difficulty="normal", personality="balanced",
start=None. Controller values: human / bot. Start is (r,c) or None.

## Board

BoardModel(size=100, *, mountain_density=..., mine_density=..., rng=None,
faction_ids=(1,2), settings=None).
Properties: size, owner, power, terrain, territories:dict[id,set[cell]],
income:dict[id,int], dirty_cells, world_revision,
starts:dict[id,cell], faction_ids.
setup(starts=None) generates world and starting garrisons. Default two-side
generation retains opposite corners and central terrain symmetry.
neighbors(r,c), has_adjacent_owner(r,c,id), best_attacker(r,c,id),
set_owner(r,c,id_or_None), set_power(r,c,value), calc_income(id),
count_cells(id), rebuild_statistics(), reachable(start=None) remain available.
Write ownership/power through mutators. Terrain changes require statistics/cache
invalidation (dynamic terrain is a later stage).

## State and events

GameState(board, settings=None, factions=None, turn_order=None,
current_index=0, round_number=1, turn_number=1, revision=0, events=None,
rng_ai=None).
Factions is a dict keyed by ID (constructor also accepts a sequence of Faction).
Default factions are human1 / bot2.
Read aliases: players -> factions, current_actor -> id,
current_faction_id -> id, current_player_id -> id,
current_faction -> Faction, current_player -> Faction,
alive_ids -> tuple[id,...], alive_factions -> tuple[Faction,...],
winner -> id | None, history -> events, turn -> turn_number.
advance_turn() skips eliminated factions and advances turn/round counters;
it DOES NOT grant income. Rules grants income to the incoming actor.
touch() increments state revision.
emit(kind, actor=None, cell=None, payload=None) appends and returns GameEvent.
GameState.new_game(settings=None, factions=None, *, seed=None) generates a
new board, populates faction starts, and separates world/AI random streams.
Stage2: a missing seed resolves to a saved 64-bit integer in state.settings.seed.
The current generator_version is 2. Generation rejects unsupported versions.
Settings additionally expose min_start_distance=1, start_mine_count=2,
resource_radius=6. On default production maps every side has two reachable
mines at clear_radius+1 steps, with no other mine within resource_radius steps.
The area quota is preserved. Tiny/scarce/extreme-density test configurations may
disable that local guarantee; board.balanced_resources reports this, and
board.resource_guarantees maps faction IDs to reserved mine coordinates.
Start clear areas may not overlap; invalid automatic/custom spacing is rejected
before the world arrays are changed.

GameEvent(kind, actor, cell, payload, views) and EventView are frozen;
all nested payload containers are copied/frozen. Views is keyed by faction ID
and stores that faction's immutable event-time view. Stage1 is full visibility.
event.for_faction(id) returns that stored view, never recomputes from live board.
GameState.emit increments revision once; Rules should not append its event twice.

## Rules module (owned separately)

Action(kind, actor, source=None, target=None, amount=None, options=...);
ActionResult(ok, reason, events, combat=None);
Rules(settings=None).validate(state,action) / forecast(state,action) /
apply(state,action). end_turn(state) is an optional convenience wrapper.
Rules uses state.current_actor, state.factions[id].gold,
state.alive_ids, state.advance_turn() and state.emit(...).
