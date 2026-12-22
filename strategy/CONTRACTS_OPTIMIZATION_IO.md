# I/O optimization contract

Status: integration candidate implemented, 2026-12-22. Four focused model/service
tests and five actual Tk integration tests pass. The fourteen existing menu
tests pass; all 84 legacy GUI cases have passed (83 in the full run, one actual
availability bug fixed and its original case retested). Large AFTER single-case
checks pass, including source mutation during detached writing and cohort traits.
Final repeated performance, lifecycle and the combined full suite remain pending;
this is not a claim that every engineering target has passed.

Backend: `persistence.py`. Cooperative capture: `io_snapshot.py`. Bounded FIFO
writer: `io_coordinator.py`; session bridge: `io_ui_adapter.py`; bounded reader:
`io_loading.py`. `ui.py` and `main_menu.py` use these services. The launch command
and saved rules/balance are unchanged.

## Existing invariants

- All GUI paths converge on the same eventual service: Ctrl+S/O, game File
  menu, Pause, Main Continue, autosave, catalog and standalone StrategyGame.
- Preserve every saved field, typed IDs, coordinates, cohorts/lot IDs/XP,
  readiness, reservations, AI queue/cursor/whole-turn budget, frozen event
  views, full intel, economy, statistics, turn-prefix tokens and both RNGs.
- Saving and loading do not grant income, reset budget or repeat phases.
- Validation, format/version limits, duplicate-key checks and atomic replace
  remain mandatory. No unvalidated or merely "trusted" state shortcut.
- No Tk calls in workers; no live mutable model is read by a resumed writer.
- Candidate loading is transactional. A rejected candidate leaves the old
  paused session available; loaded hotseat human views remain behind Ready.

## Capture interface

`iter_capture_for_save(state, *, budget_seconds=.006)` yields plain progress and
returns a detached authoritative GameState DTO. Its transient runtime indices
are prepared with `finalize_snapshot(dto)` in the writer, after detachment and
before validation/serialization. Neither worker receives a live source model.

Capture runs on the main thread at an agreed action boundary. Persistent
mutators, AI and route execution are gated only while capture is incomplete.
Tk, camera, resize and read-only views continue between bounded capture chunks.
There is no asynchronous deepcopy of a concurrently changing live state.

Automatic I/O suspends callbacks between planning yields and retains the same
live PlanningPass for resumption after capture. It does not call pause/discard
merely to save, since repeating a charged search prefix would change work and
potential decisions. The already charged active ledger is valid in a snapshot;
its remaining budget and accepted command cursor persist.
No action, phase, payment, RNG draw or visibility recomputation is performed
merely to obtain a snapshot. Fully immutable settings and event objects may be
shared. Every mutable nested object is owned by the snapshot after completion.

The current synchronous `snapshot_for_save` remains a non-GUI API and an
equivalence oracle. Incremental capture must match its complete semantics on
the rich CURRENT fixture and hostile/nested cases, not only plain boards.

Explicit user Pause retains its existing charged-pass policy. Loading a saved
unfinished pure generator cannot reconstruct unsaved local Python search/RNG
state: it uses the existing remaining-budget continuation policy. Exact equality
to an uninterrupted unfinished search is not promised; accepted command queues
and cursors remain exact. No snapshot-only fake ledger/authority phase is added.

## Service and ticket lifecycle

One application-level service owns one ordered writer, including across new
sessions. Direct StrategyGame construction gets an adapter using the same
service; tests and legacy consumers must not silently retain a synchronous
GUI save path.

Each accepted ticket has an ID, kind, path, session identity, generation,
revision, actor/turn, capture token and state:

`accepted -> capturing -> queued -> writing -> written | failed | cancelled`

Only `written`, after successful atomic replace, is reported as success.
An accepted manual ticket always obtains a visible final outcome. Reset, load,
new game and close cannot silently drop it or retarget it to another world.
Cancellation messages must be visible in the current app surface, not only in
a label hidden behind the menu or old session.

The queue is bounded. Capacity is checked before accepting/capturing another
request; full capacity uses explicit asynchronous backpressure or a visible
rejection before acceptance. Accepted manual tickets are not coalesced away.
All completed-turn autosaves preserve the existing semantics: no hidden
coalescing or dropped turn snapshots. A bounded full queue may delay the next
data boundary while Tk remains responsive.

The current capacity is two jobs, including the active writer. GUI
`request_save(path)` returns whether a ticket was accepted, not whether disk
writing has finished. `SaveCoordinator.jobs` contains all unfinished jobs;
its ticket states are the completion protocol. `saving_active` gates capture,
capacity backpressure and close, not detached background writing. `close` drains
accepted jobs responsively before destroying Tk.

The writer receives only detached snapshots and plain presentation data. Live
gameplay can resume after capture, while encoding and disk I/O continue. The
service serializes writes to preserve same-path ordering and slot sequences;
an old running writer cannot overwrite a later completed write.

UI completion is guarded by session identity, generation and ticket serial.
It may update the matching status but never blindly invoke `_begin_actor`.
The current resume intent decides whether paused/menu/Ready remains closed.
An obsolete completion releases snapshot/future references even when it may
not touch any widgets. Cancellation is cooperative at safe backend stages;
no GUI thread joins a minutes-long executor queue during close.

The current progress indicator belongs only to the current session's newest
ticket and never overrides a load indicator. Terminal outcomes also have a
separate visible status, so an old completion is acknowledged without taking
ownership of another operation's progress. These notifications hold metadata,
not an old GameState or traceback.

## Loading and metadata

A load ticket stores its Future, cancellation token and serial. Superseded
queued work is cancelled before a replacement is queued. Running old jobs
stop at cooperative backend checkpoints and cannot install into a new session.
Bounded load jobs must not retain arbitrarily many complete candidates.

Worker stages: file read, parse, complete validation, candidate construction,
remaining turn-prefix preparation. Remaining phases operate only on the
closed candidate. Main stages: current geometry/presentation validation,
private scene replacement and actual first draw. Ready only reveals this
prepared state; it does not pay, advance or issue another dispatch.

Catalog metadata is a small sanitized projection/cache. A metadata cache hit
never authorizes installing a candidate without complete selected-file
validation. Changed/corrupt files invalidate cached summaries. Newest-first
Continue preserves corrupt-latest fallback and sequence semantics; legacy
files with unknown sequence cannot be silently ignored to make lookup faster.

## Validators and backend optimization

The current serializer builds tagged data, reconstructs a second complete
GameState for preflight, then encodes. Avoiding reconstruction is permitted
only with shared validators covering the same fields, relationships and limits.
Negative differential tests must prove equivalent rejection of malformed live
data and loaded documents. A private validity flag is not a replacement.

Streaming output may avoid full strings/UTF-8 copies while retaining identical
JSON value semantics, size caps, temporary-file cleanup, fsync and atomic
replace. Input changes require measured parse/validation/GC attribution first.
The existing global-user-count/RLock GC guard is not blindly duplicated or
expanded; exact restore and overlap behavior remain tested.

## Baseline and acceptance test plan

Baseline tool: `tools/optimization_io.py`, explicit execution only. Fixture B is
CURRENT150x8, full past memory, human current actor/no running AI, exact seed
`yellow-rich-io-v1`. All save and records paths are TemporaryDirectory.

The harness separates capture, blocked gameplay, preflight validation,
serialization, read/parse/verify, write/fsync/replace, candidate preparation,
installation and actual first draw. Fresh-process cold and warmed repeats are
separate; OS cache is not claimed to be flushed. Timing and allocation-profile
runs are separate. RSS/PrivateBytes and Python allocations are distinct.
Heartbeat sampling includes max/p95/count and operation-only gaps; idle samples
must not disguise a full-duration manual callback block.

Required regression groups, in addition to the current complete suite:

1. All GUI and standalone entry paths use asynchronous tickets and real final
   file validation; focus/text-field shortcuts keep their current semantics.
2. After detached capture, legal gameplay and RNG advancement on a private
   source clone cannot change the saved snapshot. Test every nested field and
   full rich model, not only money/power.
3. AI planning/route boundaries preserve charged work, cursor, exact reserved
   packets, pending commands and single income/phase execution on resume.
4. Capacity/backpressure, ordered same-path writes, all three autoslots,
   generation changes, cancellation and write failures have explicit outcomes.
5. Candidate corruption/format caps/depth/NaN/duplicate keys/receipt and cohort
   provenance reject before replacing a target or current game.
6. Every partial turn prefix resumes once before private install; Ready and
   paused save do not advance authority. IDs 0/"0" and old4+human saves persist.
7. New/reset/load/close during capture/read/write leave no stale callbacks,
   resumed old actor, accumulated Futures, Tk images or retained old states.
8. Catalog caches are invalidated correctly; forged metadata cannot bypass
   full validation; corrupt newest falls back to the correct valid slot.
9. Worker Tk access is rejected. Frozen event/view privacy and the human viewer
   during bot turns remain unchanged across progress/status/error reporting.
10. Camera/detail/overview controls remain responsive during capture/write;
    renderer bounds and hover locality remain intact. Performance goals use
    unchanged thresholds and identical CURRENT positions before/after.
