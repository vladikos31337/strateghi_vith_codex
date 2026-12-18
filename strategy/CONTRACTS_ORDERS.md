# Stage 4 orders and reservations

Module strategy.orders is headless. Coordinates always (row,column).
OrdersEngine(state, rules=None) holds no timers and is disposable on load/reset.

- engine.active -> tuple of active order dicts for the CURRENT actor.
- engine.queue_route(actor, source, target, amount=None) -> OrderResult.
- Optional keyword path=prepared_path validates every own/adjacent segment,
  endpoints, minimum garrison and reserves, without repeating BFS. Invalid or
  stale prepared paths fail safely; the engine does not reroute synchronously.
- engine.issue is an alias for queue_route.
- engine.step(order_id=None) -> list[ActionResult/OrderResult], one step for each
  current actor order (or the selected order only), in issue order.
- engine.step(order_ids=iterable) restricts that batch to the given order IDs;
  it reconciles once for the batch, preserves issue order, and ignores old IDs.
  UI may snapshot a round's active IDs and yield between chunks of32. This is
  scheduling only; it imposes no command/turn limit. Both ID options together
  are invalid. Saving between chunks preserves every current position/reserve.
- engine.drain(max_steps=None) -> list of results; bounded by remaining path cells.
- engine.cancel(order_id, actor=None) -> OrderResult.
- engine.batch_group(actor, sources, target, amount=None) -> GroupResult.
- engine.save_group(actor, name, sources), delete_group(actor,name).
- engine.issue_group(actor, name, target, amount=None) -> GroupResult.
- engine.set_rally(actor, source, target) / cancel_rally(actor,source) -> OrderResult.
- engine.available(actor,cell) -> unreserved power minus minimum garrison.
- find_route(state,actor,source,target) -> list[cell] or None.
- reserved_at(state,actor,cell,exclude_order_id=None) -> int.

OrderResult: ok,reason,code,order(dict or None),events(list); bool(result)==ok.
GroupResult.results contains an OrderResult per provided source, including
duplicate-source failures. .successful/.failed are lists of corresponding results.
All successful sources are reserved before batch_group returns; no route step
occurs while the batch is being built. Partial failures do not undo successes.

Every active order reserves its fixed amount at path[index], never at the
original source after moving. Direct moves/attacks exclude ALL reservations.
Only a move with options={"order_id":id}, matching that order's exact actor,
source,next target and fixed amount, may use its own reservation. Rules.apply
atomically advances the order index after that move, so callers cannot bypass
reservation updates. Other orders' reserves and base garrison stay behind.
Completion/cancel/block releases the reservation without moving any troops.

Persisted state.orders is a list of plain dicts:
id(int),actor,source,target,amount(int),path(list[tuple]),index(int),
status(active/done/cancelled/stopped),reason(str).
Done/cancelled/stopped orders remain data for the overview/history.
Blocked/cancelled groups stop at the current cell. Events:
order_issued/order_done/order_stopped/order_cancelled, plus ordinary move events.

state.groups[actor][name] -> list[cell].
state.rallies[actor][source] -> target.
Rally change/cancel requires the current actor and owned endpoints. A successful
ordinary recruit automatically queues exactly its NEWLY RECRUITED ONE troop
along the current own-cell BFS route. Existing garrison is never added.
If route is blocked, the new troop remains at recruitment cell and an
order_stopped notification is emitted. UI should start its order timer after a
recruit result, if engine.active is nonempty.

Rules end_turn rejects while the current actor has active orders. The engine
stops orders whose actor was eliminated or whose current/next cell is no longer
owned. Each step validates again through Rules; unrelated side turns leave an
order paused. Save/load restores paths/index and therefore reservations exactly.
