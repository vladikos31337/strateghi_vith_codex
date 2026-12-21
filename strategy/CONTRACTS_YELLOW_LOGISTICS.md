# Stage 6 turn finances and permanent logistics

Backend implements this contract. The UI gate and full-party balance runs are
separate checks; initial coefficients do not claim measured party balance.

Ownership: model agent owns settings/economy/upkeep/turn-phase data helpers and
fresh AI context initialization. Rules agent owns exact hire undo receipts,
permanent directive actions, orders preparation/dispatch and action wrappers.
UI owns keys, previews and scheduling. Existing physical selectors remain shared.

Central settings (native JSON numbers): upkeep_enabled (legacy/raw false, NEW
rules2 true), upkeep_base_free10, upkeep_income_factor2, upkeep_divisor5.
Permanent logistics is free and does not create movement/action limits.

economy.upkeep_quote(troops,owned_cells,eligible_base,gold) is pure numeric:
Field=max(0,troops−owned_cells), Free=10+2*eligible_base,
cost=ceil(max(0,Field−Free)/5). If gold cannot cover cost,
demobilize=max(0,Field−Free−5*gold), then recompute final cost and pay it.
No negative wallet or unpaid infinite army. All classes count as warriors.
Eligible BASE is supplied+not-pillaged income BEFORE markets and BEFORE the
incoming pillage tick. Rules captures the same BASE article used for cash income;
remaining1→0 cannot retroactively enlarge the allowance for that zero-income turn.

Public model helpers:
- forecast_upkeep(state,actor,*,gold=None,eligible_base=None,troops_delta=0):
  pure numeric quote/current exact loss preview, no wallet/identity/RNG mutation.
- settle_upkeep(state,actor,*,eligible_base=None): current-turn token protected,
  removes exact stable excess warriors above physical min1, recomputes and pays,
  returns a plain receipt with before/after gold/cost/count and exact removed refs.
  Deficit ordering: XP ascending, fixed class, coordinates, typed lot, offset;
  minimum1 per cell. Existing reservations give NO upkeep/attrition immunity;
  reconcile damaged exact routes after losses, never replace lost identities.
- initialize_fresh_ai_context(state,actor): only real NEW incoming own-turn,
  once per global token, BEFORE permanent route dispatch. If the current token's
  context already exists, preserve every spent/remaining work unit and queue.

state.turn_phases[actor] stores a validated plain current/last token record:
version1, actor, turn_number, completed (ordered prefix), receipts, dispatch data.
Phase order: world(attrition/supply), income, upkeep, reconcile, readiness,
ai_budget, dispatch_prepared, dispatch_issued, complete.
Income receipt keeps pre-tick BASE/actual cash articles; upkeep uses that BASE.
Each completed phase records its receipt/token before the following phase.
Default Rules.end_turn may finish this short pipeline ATOMICALLY; nine separate
Tk callbacks are not required. Route movement stays asynchronous as before.
Controlled checkpoint tests may stop at a prefix. Resume never repeats a paid
or reset phase; the low-level loader itself never executes phases.
If an incomplete prefix is loaded, explicit resume completes remaining phases
on the detached candidate/closed scene BEFORE installing any private scene or
hotseat Ready screen. Ready merely reveals its already prepared viewer and
never calls resume, pays money, advances authority or creates new route orders.
Initial turn retains starting gold without an extra income payment. Ready is
presentation only and never advances authority, pays income or changes queues.

CRITICAL: a fresh permanent route must not trigger the legacy budget-unknown0
fallback. Initialize the fresh AI context before creating any dispatch orders;
resume old accepted queues retains the conservative legacy policy until a REAL
next incoming own-turn. Metadata/log/revision alone never refills the work budget.

Permanent data: state.logistics[actor][source] ->
{id:actor_local_monotonic_int,target:Cell,reserve:{type:count},enabled:bool,...}.
One directive per source. state.logistics_next_ids[actor] never reuses IDs after
deletion. Snapshot carries only own directives/own counter. Active directed
source→target cycles are rejected with bounded graph traversal. Lost endpoints
are historical valid saved data; dispatch reports a reason, does not delete them.
The actor may cancel its own old directive even after losing its source.

Rules/Orders proposed APIs (final names owned by that agent): set/cancel directive,
prepare_logistics(state,actor), issue_prepared_logistics(state,actor).

Concrete interfaces:
- Action("undo_recruit", actor), with no source/target/amount; Rules.forecast
  returns actual refund and exact newborn selection, Rules.apply removes it once.
- Action("set_logistics",actor,source,target,options={"reserve":{type:count}}).
  Counts are nonnegative integers; omitted types reserve0, global minimum1 remains.
- Action("pause_logistics",actor,source,options={"paused":bool}) and
  Action("cancel_logistics",actor,source). Cancellation/pause of one's historical
  directive remains available after losing the source; resuming requires a legal
  own path and no directed cycle.
- OrdersEngine.set_logistics(actor,source,target,reserve=None),
  pause_logistics(actor,source,paused=True), cancel_logistics(actor,source).
- prepare_logistics(state,actor) -> plain persisted preparation:
  turn, entries ordered by directive ID, source/target/path/fixed count/exact
  identity refs or blocked reason, cursor0. It moves/reserves nothing.
- issue_prepared_logistics(state,actor,prepared,limit=None) -> OrderResult list;
  creates common fixed exact orders, updates persisted cursor, never moves them.
  Repeated/resumed issuance skips already issued entries. Existing manual/group/
  rally queues share this same engine/reservation allocator.
- Rules.end_turn(state,max_begin_phases=None) advances once and prepares the
  incoming actor atomically by default. A phase limit is only a controlled
  checkpoint boundary. Rules.resume_begin_turn(state,max_phases=None) explicitly
  completes remaining phases without advancing, paying/resetting a completed
  phase, or repeating recorded financial events.

Preparation sorts by stable directive ID and snapshots ALL initial source armies
and physical free ranges BEFORE issuing ANY order or moving ANY warrior.
Reserve composition is honored by class; existing active exact reservations are
excluded, and physical minimum1 still remains. Selection uses the shared strong
deterministic selector. Reserve shortfalls never invent units. The whole initial
snapshot/fixed N/exact refs/issue cursor is persisted for an interrupted phase.
Issue reserves all successful sources before the first route step. Arrivals from
other routes are NEVER dispatched again within this phase; A→B→C sends only B's
initial free warriors, no ping-pong or duplicated dispatch after load.

Hire undo (Rules owner): latest successful hire receipt only, current actor/turn,
exact actual paid refund, class and exact newborn identity range. A later failed
action does not replace the receipt. Used-in-move/shoot/melee/support/reservation/
rally provenance blocks undo. View/camera/preview do not. Refund ledger uses a
separate economic event, not fake income. Remove exactly that newborn range once;
price changes later do not recalculate its historical paid amount.
DEPENDENT GARRISON: if a fresh hire provides the mandatory remaining free
minimum1 above other reservations, move/attack/reservation must mark that hire
dependent_garrison even when it is not among selected participants. Example:
oldInf1 + freshInf1, move OLD to B leaving fresh guard, return OLD, then undo is
still forbidden. Returning a warrior or cancelling a reservation never erases
the dependency. Preview never marks it. A support operation requiring free
surplus applies the same dependency rule to the guard that enabled support.
At outgoing end turn clear its receipt/obsolete usage and strip obsolete recruit
provenance while keeping lot/range/type/XP/readiness and all exact reservations.
Load preserves undo eligibility/refund-once metadata without replaying it.
The saved last-hire receipt contains actor/turn/cell/class/exact newborn refs,
actual paid amount and consumed status; failed later actions do not overwrite it.
Refunds have their own ledger article refunds_received; gross expenses remain
expenses, rewards_received is unchanged, and net_spent subtracts only refunds.

Default incoming preparation runs all small begin subphases atomically inside
the turn transition; route animation remains asynchronous afterward. Persisted
prefix receipts also support controlled partial checkpoints. A reader never
runs them. UI explicitly resumes any remaining partial prefix on the closed
candidate BEFORE installing/drawing a private scene or creating its hotseat
curtain. Ready itself never pays income, issues queues or changes authority phase.
Completed legacy/current saves retain zero load-time income/phase execution.

Events for income/upkeep/demobilization/private directives are actor-private.
Statistics combat losses exclude attrition/demobilization. New explicit fields
are strictly validated; missing legacy fields remain disabled with no invented
past payments. Current/next income/upkeep previews share the numeric helpers.
