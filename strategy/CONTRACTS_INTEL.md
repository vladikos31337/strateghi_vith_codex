# Stage 6 knowledge and event context

Module strategy.intel is headless. UNKNOWN=0, EXPLORED=1, VISIBLE=2,
UNKNOWN_TERRAIN=-1. Vision uses a Chebyshev square; base radius2, tower radius3,
spy radius1 gives a3x3 area. Own cells are always visible.

Public API:
- view_for(state, viewer_id) -> cached read-only FactionView.
- ensure_intel(state) initializes missing faction records and current vision.
- refresh_intel(state, *, emit_spotted=False) applies world deltas, no UI calls.
  Alias refresh_visibility. Power-only changes do not rebuild geometry.
- begin_action(state, action=None) -> KnowledgeContext; alias begin_context.
  Captures immutable before-visible sets. Set state._knowledge_context to this
  for all events in one transaction. Rules clears it in finally.
- refresh_after_action(state, context=None, *, emit_spotted=True) refreshes and
  may append actor-private enemy_spotted events for newly observed enemies.
- begin_turn(state, actor) expires that faction's spies BEFORE new visibility,
  increments its turns_started counter once per global turn token, refreshes.
- add_spy(state,actor,target) registers a paid-by-Rules area and returns its record.
  Spy expires at begin of requester's next turn, not after another actor acts.
- validate_intel(state) rejects malformed known intel fields before save/load.

Rules transaction order:
1 begin_action(state,action), set state._knowledge_context.
2 mutate authoritative model/pay costs; incoming turn: begin_turn before income.
3 refresh_after_action(...); then emit primary/result/order/turn events.
4 collect state.events[journal_start:] for ActionResult, clear context in finally.
Never call begin_turn from UI begin/load; never pay costs from intel helpers.
PlanningState has _planning_only=True; intel hooks are no-ops there so unknown
masked cells never become invented knowledge during simulation.

GameState.emit filters event views via intel.event_views(state,kind,actor,cell,
payload,context). It never recomputes an old GameEvent view after discovery.
Private orders/rallies/spy/reward/turn economy are actor-only. Public turn actor
may be known, but treasury/income remain private. Attack participants always get
authorized event locations; third parties need before/after visibility. Source
coordinates/power are included only if that source was visible. Foreign treasury
fields are always removed; hidden army fields stay absent. Observers never get
an event's raw globally stored payload. Hidden events have an empty sanitized
view with actor=None/cell=None (stored immutably).

FactionView fields:
viewer_id, size, faction_ids, visibility, owner, terrain, power, towers, starts,
world_revision/revision (viewer-only content token), world_id/epoch (stable opaque
runtime identity, never an authoritative-state reference), dirty_cells (frozenset),
territories (OWN cells only), income (OWN income only), spies (OWN areas only).
All arrays are tuples. Unknown terrain=-1 and owner=None. Explored owner/terrain/
tower are LAST OBSERVED memory. Power=None outside current visibility, including
explored enemies. Starts contains own original start plus enemy starts that have
actually been observed; faction IDs/palette/public alive IDs reveal no locations.
Methods: in_bounds(cell), neighbors(r,c) (known passable), count_cells(who) and
calc_income(who) (own only), cell(r,c) -> CellView with status/status_name,
owner/terrain/power/income/tower. .is_visible(cell) convenience.
Arrays are refreshed from deltas, view_for/camera/hover do not recalculate geometry.
Runtime geometry/projection caches live outside persisted state.intel.

state.intel[actor] plain persisted record:
cells:dict[(r,c), {terrain,owner,tower,objects:dict}],
spies:list[{center:(r,c),radius:int,expires_on:int}],
turns_started:int,last_begin_turn:int|None,revision:int,world_revision:int,
known_starts:dict[faction_id,cell].
No hidden/current enemy power is persisted in memory.
Unknown future object-memory keys are plain data; no ruins/pillage mechanic yet.
Base/tower sight contributions update incrementally on ownership/tower changes;
epoch resets/load perform one bounded rebuild, never one rebuild per hover.
Observed world dirtiness is consumed once and is separate from pending projection
dirtiness; requesting one side's view never increments unviewed sides' revisions.
Use (view.world_id,view.viewer_id,view.world_revision) for color/minimap caching,
not id(view), because power-only updates return a fresh immutable projection.

settings.fog_enabled defaults True; False exists for explicit legacy/fullvision
fixtures. settings.base_vision_radius/tower_radius/spy_radius remain centralized.
AISnapshot.from_state reads FactionView, own treasury/controller settings,
own orders/rallies and memory plus public alive IDs. Unknown cells are blocked
in the planning board, hidden enemy strength is never read, and partial views
cannot manufacture victory because no enemy cell is currently known.
