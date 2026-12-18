# Stage 5 AI API

The planner never changes the live state, live RNG, live memory or GUI.

- AISnapshot.from_state(state, actor=None) creates a read-only planning view.
  Settings/faction difficulty/personality, own economy, tuples of currently
  supplied board information and existing memory are copied. The stage6 view
  constructor will supply only permitted knowledge through this same interface.
- iter_ai_plan(state, actor=None, rules=None, rng=None) yields None in deterministic
  work batches and RETURNS AIPlan through StopIteration.value.
- plan_ai_actions(state, ...) is the synchronous equivalent, returning AIPlan.
- Legacy BoardModel + ai_gold inputs still return old action tuples.
- AIPlan fields: actor, base_revision, commands, rng_after, memory, work_done.
  Aliases: revision, actions, memory_after, work_units.
- commands contains Action or RouteCommand. RouteCommand has kind="route",
  actor, source, target, amount (fixed positive integer).
- accept_plan(state, plan) -> bool; alias commit_plan.
  It rejects stale actor/revision/settings before committing anything.
  On success it commits RNG once, memory, and a pending queue and touches revision.
  UI additionally checks its captured generation and state object identity.
  Display speed/sound changes do not invalidate gameplay snapshots.

Persistent queue and execution:

- pending_commands(state, actor=None) -> tuple of remaining decoded commands.
  Alias restore_pending_plan. Empty tuple means no pending queue.
- advance_pending(state, actor=None) advances cursor exactly once and touches.
- clear_pending(state, actor=None) discards the remaining queue.
- has_pending_plan distinguishes an accepted empty/completed queue from a turn
  that has never been planned; old turn stamps return false.
- command_to_dict / command_from_dict encode plain data only.
- execute_command(state, command, rules=None) dispatches Action through Rules.apply
  or a fixed-N RouteCommand through OrdersEngine.queue_route.

state.ai_memory[actor]["pending_plan"] stores commands(list[dict]),cursor(int),
accepted_revision and status. Remaining commands are NOT reconstructed from the
live map. Advance cursor immediately after attempting each command, INCLUDING a
route issue. Then wait for active routes/rallies to finish before executing the
next command. A loaded active route drains first, then the pending cursor resumes.
This prevents duplicate issuing after a save between route steps.
Known pending/front fields are semantically validated before a save/load commits:
typed IDs, command whitelist/coordinates/amount/options/path, cursor/status,
accepted revision, turn stamps, and front identity/anchor/target/since_turn/kind.
Unknown future memory fields remain plain stored data and are not executed.

State snapshots and accepted queues do not contain callbacks or Tk objects.
End turn only after no pending commands and no active own orders.

Persistent memory also contains fronts, objectives, reserve_sites and last_routes.
Fronts/objectives are refreshed when their territory/target meaning changes;
unchanged fronts retain identities across turns. Rules validates every action
and performs all combat math. Routes use OrdersEngine and reserve fixed N.
No reverse route within one plan, no extraction of mandatory/defensive garrisons.

Finite work:

settings.ai_work_budget bounds deterministic planning work. The generator yields
at most every128 work units. Scanning owned cells, candidate evaluations and
route search consume work; it never uses elapsed time as a decision cutoff.
Gold decreases on purchases, captured/attacked targets and route sources are
deduplicated, and a work-budget/no-legal-action condition terminates the plan.
There is no human order/turn limit.

Difficulty and personality are independent. novice/easy uses legal random
variation. normal/tactician/hard prioritizes mines, favorable attacks, threatened
important positions and reserve concentration. aggressor/economist/defender
change attack/expansion/defense weights without granting resources or bonuses.
