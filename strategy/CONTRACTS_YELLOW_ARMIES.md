# Stage 5 proposal: compact exact warriors (no production implementation yet)

Model owns authoritative board.armies[cell] -> list of plain compact segments:
{lot_id:(origin_actor,local_sequence),offset:int,count:int,type:str,xp:int,
 shot_used:bool,charge_used:bool,recruit_id:tuple|None}.
Types infantry/cavalry/archer/artillery. XP is bounded at3 (veteran threshold3).
Segments represent half-open identity ranges [offset,offset+count); no per-warrior
objects. Split retains lot_id+offset; merge only contiguous segments of the SAME
lot, identical type/XP/flags/provenance, with no change to physical identities.
Never merge unrelated lots just to make a smaller list.

board.next_lot_ids[actor] is actor-local and persisted. There is NO global army
birth counter. Snapshot receives only its own allocator; hidden enemy hires
cannot change its future IDs, command selections or RNG. Visible enemy segment
IDs are opaque tie-break identities, not scoring values. Simulation and accepted
live commands allocate own lots in exactly the same order.

board.power remains the compatible cached sum(count). Legacy set_power and
scalar-fixture rebuild_statistics convert/adjust infantry explicitly. Modern
Rules never writes combat/recruit/movement outcomes through scalar replacement.

Proposed pure helpers in strategy.armies (also Board wrappers):
- army_at(board,cell) -> immutable tuple of frozen segment records.
  Reads/selectors/previews NEVER lazily migrate scalar armies or allocate IDs.
  Legacy migration happens only in set_power/rebuild_statistics/loader; a modern
  cache mismatch fails validation and cannot be repaired by a forecast.
- select_troops(state,actor,cell,amount=None,composition=None,
                exclude_order_id=None,leave_garrison=True,allowed_types=None,
                require_shot_ready=False) -> exact segments or SelectionError.
  composition maps type to counts. Amount is total cap and must agree when both
  are supplied. Selection excludes OTHER reservations and leaves physical min1.
  Ranged selection sets leave_garrison=False: a lone archer may fire without
  leaving its sector, while other orders' reserved warriors remain excluded.
  allowed_types and require_shot_ready constrain both automatic and explicit
  selections; rejected types/spent shots never silently substitute warriors.
- remove_troops(board,cell,segments) / add_troops(board,cell,segments).
  Exact identity/type/count checked before mutation; transactional failure.
- resolve_troops(board,cell,identity_refs) -> CURRENT exact segments, PURE.
  Saved/selected packets do not override current XP/readiness. Resolution splits
  at identity-range boundaries without allocating new lots or mutating armies.
- transfer_troops(board,source,target,segments), preserving every trait/identity.
- add_recruit(state,actor,cell,unit_type,count=1) -> exact newborn segments with
  fresh local lot/provenance. Capture/start births use the same local allocator.
- apply_losses(board,cell,count,participants=None) -> actual lost segments;
  deterministic key (XP ascending, infantry/cavalry/archer/artillery,lot,offset).
  Lot comparison uses a typed actor key (int vs str plus normalized value), so
  mixed-origin IDs never attempt to compare an integer directly with a string.
- split_losses(segments,count) -> (survivors,lost), PURE, using that same
  typed casualty ordering. Forecast uses it without cloning the whole state;
  apply removes precisely its lost identity ranges.
- evolve_segments(segments,xp_delta=0,shot_used=None,charge_used=None) is a pure
  trait transformation preserving all IDs/counts; actual Rules commits those
  exact transformed survivors through checked model helpers.
- grant_combat_xp(state,survivor_segments,combat_token) grants at most once to
  actual survivors, only if either side suffered actual casualties.
- reset_readiness(state,actor) once per incoming own-turn token; movement,
  split/merge, save/load, cancelled preview never resets flags.

Selection references exact identity ranges. Action.options may carry composition
or prepared selection; forecast/apply validate the same ranges/free reservations.
Default selection order is deterministic, and the same class/XP/readiness mix
is used for modifiers and actual losses. Combat formula stays in shared Rules.

Orders preserve fixed N AND exact selected segments. New order.troops reserves
those physical identities at path[index]. Moving carries their CURRENT XP/flags
without refreshing readiness. If a reserved identity was lost, pause/stop with
reason and release remaining reservation: NEVER replace it with a neighboring
lot. Cancellation only releases; no troops are teleported/deleted/refunded.
Saved active reservations must be disjoint; after a valid direct battle the
engine gracefully stops damaged reservations at the next safe step.
XP upgrades and readiness resets preserve identities and MUST NOT stop an order.
Order identity references enforce lot/type/count/range; old packet XP/flags are
observations only. Each real step resolves current traits from the army before
moving. Ranged casualties reconcile damaged reservations just like melee.

Recruit provenance remains distinct for later one-use undo. Used-by-movement,
combat, shot, support, reservation or rally marks the exact hire provenance
ineligible. No undo gameplay is implemented in stage5; metadata is ready for6.

FactionView.armies contains OWN and currently VISIBLE enemy armies only.
Unseen/explored cells have no current groups, XP, readiness or private allocator.
Object memory never persists an enemy army. An army-only trait update emits
an army delta: projection revision changes, terrain/ownership raster need not.
AISnapshot consumes only this projection and its own next_lot_id.
FactionView.status(cell) and AISnapshot.status(cell) return UNKNOWN/EXPLORED/VISIBLE.
intel.action_view(state,actor) supplies the frozen snapshot on a planning clone,
and the authorized FactionView on a real state. Ranged/line-of-sight helpers
check intermediate knowledge status BEFORE consulting its permitted terrain;
UNKNOWN never probes the authoritative hidden mountain grid.
Event trait/composition/XP/readiness payloads are actor-private by default.
Ranged defender sees only authorized own and pre/post-visible information, using
attack-like visibility redaction. Later vision never expands old event views.

Meaningful AI signature aggregates own per-cell counts by(type,XP,shot,charge),
active reserved compositions, permitted buildings and useful directives. It
excludes lot/provenance IDs, completed-order history and log/revision/cursors,
so replacing metadata cannot masquerade as physical progress. Stage6 adds
actual logistics directives to the same signature when those exist.

Save includes armies, per-actor allocators, readiness-turn tokens, provenance
and exact reservations. Reader validates types/ranges/traits, cached power sum,
nonoverlapping physical identities and reservations, no future allocator IDs.
Older missing army data migrates existing scalar counts to infantry XP0 and
unused readiness without replaying combat, income or random generation.
Detached snapshots copy mutable segment lists/maps, retaining no live links.
