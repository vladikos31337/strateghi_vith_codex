# Stage 8 statistics and records

strategy.statistics is headless; all data is persisted under state.stats.

- ensure_stats(state, *, loaded=False, game_id=None) initializes only if absent.
  NewGame passes a fresh game_id. Old saves get a deterministic legacy ID and
  one CURRENT baseline, marked history_complete=False; no invented past frames.
- record_completed_turn(state, actor=None) captures the actual outgoing faction
  BEFORE advance_turn. Duplicate global-turn tokens do nothing.
- record_combat(state, attacker, defender, combat, *, event_token) adds ACTUAL
  attacker_losses and defender_losses once, not recruits/ruin reinforcements.
- history_for(state, viewer_id, faction_id=None) -> tuple of frozen own frames.
  Foreign live history returns empty, regardless of remembered enemy terrain.
- current_stats(state, viewer_id) -> frozen own current totals.
- finalize_game(state) -> frozen summary or None; idempotent. Only actual main
  victory or terminal scenario is final. A terminal scenario may leave2 sides.
- ended_results(state) -> frozen all-faction summary/history, ONLY after final.
- validate_statistics(state) validates known persisted statistics.

Frames: kind(initial/loaded/turn/end),actor,turn,round,territories,income,troops,
combat_losses (int or None when past is unknown), losses_since_origin,
turn_losses. Effective income uses board cache, troops are infantry counts.
Initial and final frames cover every faction; each completed actor turn adds
that actor's frame. UI graphs use own history while live, all results after end.
No AP, points, upkeep, turn limit or victory condition is introduced.

state.stats stores schema_version1,game_id,history_complete,origin,history
(dict[id,list[frame]]),losses(dict[id,int]),last_combat_event,
last_completed_turn,final(summary|None),recorded(bool).
Additional future statistics fields are not executed.

Record categories include map_size,start_mode,mode(conquest/hotseat/scenario),
factions count, bot difficulties and scenario_id when present. Human count>=2
means hotseat. Scenario records remain separated by scenario ID.

strategy.records:
- RecordManager(path).record(state) -> bool (True only a newly written result).
  Alias record_game. It finalizes if truly ended, writes atomically, and marks
  recorded only after successful write or finding the same saved game_id.
- manager.load() -> tuple of frozen summaries; missing file gives empty tuple.
- manager.list_records(category=None) -> filtered frozen summaries.
- RecordError(ValueError) means corrupt/incompatible record data.
  OSError is allowed on filesystem failure; old records remain unchanged.
- Each game_id is recorded at most once. A loaded checkpoint with recorded=False
  does not duplicate a result already present on disk.

Records use ordinary versioned JSON, no pickle/import/eval and no GUI state.

Scenario integration (owned by scenarios agent):
state.scenario is an explicit persisted dict, default empty.
Rules rejects phase finished and handoff for further game mutations.
After a successful action/route step or end_turn, call evaluate_scenario;
end_turn passes completed_actor/turn token so deadlines advance once.
When terminal, phase=finished and finalize_game records the final real frame.
Main state.winner remains last surviving faction and is not changed for tutorials.
