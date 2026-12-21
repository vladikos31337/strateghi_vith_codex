# Stage 8 prepared scenarios

strategy.scenarios is headless and never schedules a callback.

- scenario_catalog() -> tuple of independent plain metadata dicts: id, title,
  description, goal, map_size, max_own_turns, human_id, seed, focus, parameters.
- build_scenario(id) -> new GameState; IDs: save_mine, reinforce_route, break_pass.
- restart_scenario(state_or_id) -> fresh deterministic initial state.
- scenario_status(state) -> independent metadata dict or None. Adds
  turns_left and own_turn (1-based). NEVER evaluates, advances or pays anything.
- evaluate_scenario(state, *, completed_actor=None, completed_turn=None) ->
  status dict or None. No-op in _planning_only clones and ordinary games.
- validate_scenario(state) -> None or ValueError. Structural validation only;
  call when saving/loading, NEVER evaluate or replay actions on load.

Rules hook: after each successful authoritative action and route completion call
evaluate_scenario(state). For end_turn, remember outgoing actor/global turn BEFORE
advance, then call evaluate_scenario AFTER advance/income with
completed_actor=outgoing_id, completed_turn=outgoing_global_turn.
The completed global token is counted at most once. Only the human's completed
turns count; intermediate bot turns never count. Goal is checked before deadline,
so no mandatory waiting3turns. Terminal evaluation is idempotent.

state.scenario is an explicit persisted dict, empty in the main unlimited mode.
It contains catalog fields above plus version=1, status=running|won|lost,
message, completed_own_turns, last_completed_turn(None|int), start_turn_number=1.
On won/lost the helper sets state.phase="finished" and emits one scenario event;
it never changes main-game faction ownership or GameState.winner.
UI MUST check scenario status before normal last-faction victory and stop timers
on either won or lost. Restart uses this module, not a random main-game reset.

save_mine: size8, limit4 own turns. Keep mine(3,3), capture enemy threat(3,4).
Human reserve(3,2)=8, mine=2, enemy threat=4. Transfer5 then attack is a
first-turn solution. If mine is lost, the lesson is lost immediately.

reinforce_route: size8, limit3. A(3,1)=8, B(3,2)=4, C(3,3)=2.
Complete ONE fixed-N5 order A->B->C AND hold exact3/4/7 garrisons.
Buying5 at C or direct arbitrary ownership is not sufficient. Losing a critical
cell or reducing total human infantry below14 loses the lesson.

break_pass: size12, limit5. Mountain wall column6, only gap(5,6).
Human(5,4)=8 and(5,5)=3, enemy gate(5,6)=5 and beyond(5,7)=2.
Transfer7 to staging, attack gate then beyond: two actual successful attacks.
Goal requires both sectors owned and a captured attack event at beyond.
Losing either original critical sector loses immediately. A failed gate attack
with actual infantry casualties also loses critical forces and ends this lesson;
the original ordinary combat math still resolves the attack.

All bots use ordinary shared snapshot AI/Rules, no scripted mutation/cheats.
Prepared settings explicitly disable fog and random ruins for clarity. Terrain,
money, infantry, recruitment, movement, routes and combat are the existing ones.
Fresh basic lessons explicitly pin rules1 and classical capture/recruit costs3/2
(plain1/mine3 income); forest/swamp/river, supply, attrition
and upkeep are disabled. They teach the published infantry/fixed-N solution,
including a real funded legacy snapshot bot turn. The ordinary NEW factory stays
on CURRENT YELLOW rules. Loading preserves saved settings; it never reinterprets
an existing lesson checkpoint under another ruleset.
