# Stage 2 active AI on unchanged GREEN rules

Pure planning stays in strategy.ai:

- PlannerProgress is a mutable caller-owned meter with public work_done.
- iter_ai_plan(state_or_snapshot, ..., work_limit=None, progress=None) remains
  READ ONLY for live world/RNG/ai_memory on every yield.
- work_limit caps this pass at the remaining WHOLE-turn budget.
- AIPlan additionally exposes stop_reason and bank_goal (plain optional dict).
- accept_plan retains the authoritative live turn_context instead of replacing
  its charged counters with an earlier copy from the planning snapshot.

Actual control is strategy.ai_turn:

- AITurn(state, actor=None) attaches to one current actor/global turn token.
  Constructor initializes state.ai_memory[actor]["turn_context"] ONLY if that
  exact token does not exist. Recreating, resuming or replanning never resets it.
- ctl.context is the actual persisted plain ledger.
- ctl.next_decision() -> "plan" | "execute" | "orders" | "end" | "finished".
- ctl.start_planning() -> PlanningPass iterator. next(pass) yields None and
  charges the public progress delta in finally; StopIteration.value is AIPlan.
  Thus even completed rejected/stale or paused partial work is already charged.
- pass.work_done and pass.progress are public; no generator frame introspection.
- pass.discard(reason="stale") / pass.pause() closes that pass and charges any
  final delta; it does not commit RNG or finish/pay/skip the actor turn.
- ctl.accept(plan) -> bool; delegates current revision/settings check and exactly
  one RNG commit to ai.accept_plan, records the accepted snapshot signature.
- ctl.reject(reason="stale") marks diagnostics; budget stays spent.
- ctl.command_done(command,result) records the attempt, without applying it.
  UI applies ai.execute_command then ai.advance_pending IMMEDIATELY (also route
  issue), calls command_done, then waits for active routes before next command.
- ctl.finish(end_turn=True) -> AITurnResult. Requires no remaining queue/orders;
  clears completed pending metadata, closes ledger, calls Rules.end_turn ONCE.
  end_turn=False is useful for same-turn headless observations, never pays income.
- iter_ai_turn(state, ..., end_turn=True) is the same domain driver without GUI
  scheduling. It yields between planning batches, commands and route steps.
- run_ai_turn(state, ..., end_turn=True) consumes that iterator synchronously.

UI keeps generation/state-identity/phase guards. Before discarding a stale callback,
call pass.discard; charged metadata does NOT touch state.revision and therefore
cannot invalidate its own base_revision. Snapshot/accept/log/cursor metadata are
never treated as gameplay progress. Loading resumes the saved remaining budget,
queue and fixed-N route positions; in-flight Python iterators are not serialized.

Ledger fields include version,actor,turn_number,initial,remaining,spent,
passes_started,passes_finished,commands_attempted,progress_batches,status,
stop_reason,accepted_signature,accepted_commands,last_plan_signature,
last_plan_stop_reason,settled_signatures,end_committed.
The invariant is spent+remaining=initial. It is an AI computation budget, never
a human/game order limit. Work is charged even if a finished plan is not accepted.

Continuation uses an actual faction-view signature: permitted owner/terrain/
power/visibility/objects, own treasury/army and own route/rally state. It excludes
revision, logs, stats snapshots, cursor, turn ledger and animation state.
After a nonempty accepted batch changes meaningful state, a fresh legal snapshot
is allowed in the SAME own turn. An unchanged/empty batch ends with a concrete
no_useful_actions/save_goal/work_limit/no_progress/repeated_state reason.
Seen settled signatures and goal-directed reserves stop repeated state/direction
cycles; no arbitrary neutral-front garrison3 is used as a substitute.

Expected outcomes: A balanced/aggressor at gold7 perform two safe captures;
B fogR2/gold90 continues24+6 actual captures in one own turn; C gold0 gathers
existing infantry into the attack cell, then beats defender5 with strict old
combat and minimum1. Actual observed threats retain justified guards.
