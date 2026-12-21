# YELLOW UI/session integration contract — stage 1 review

Status: reviewed against `YELLOW_SPEC.md` on 2026-12-21. This document describes
required integration and proposed interfaces, not implemented menu/pause features.
Production UI/AI sources are unchanged during this review. Root gates stages 2/3;
the model owner finalizes AI/persistence domain APIs before their UI use.
Baseline line references below refer to the pre-YELLOW `ea18e62` sources.

## Existing implementation and risks

| Surface | Current hook | Required change / property to preserve |
| --- | --- | --- |
| Startup | `ui.py:61`, `:112`, `:114` | Constructor creates a placeholder state, resets to a real game, then prompts. Replace this with a menu shell that has no hidden party or active bots. |
| New-game configuration | `ui.py:346` | Settings are assembled from widget variables; every slot may be human. Introduce a validated draft outside Tk and the specified Players/Map/Rules tabs. Limit only NEW configurations to one or two humans. |
| Transactional generation | `ui.py:1449` | Candidate is generated before old state/timers are replaced. Preserve this guarantee for generation, load and scenario transitions. |
| Accepted AI queue | `ui.py:2064`, `:2169` | The exhausted queue immediately finishes the side turn. After meaningful actions/new knowledge, evaluate another decision pass within the SAME side turn. |
| Planning budget | `ui.py:2054`; `ai.py:535` | Every planner call receives a fresh full budget. A persisted side-turn ledger must cover ALL passes, rejected plans and snapshots. |
| Stale-plan checks | `ui.py:2044`, `:2146` | Keep state identity, generation, actor/turn, revision and serial guards. Revision alone cannot mean new intelligence: cursor/log/stat changes also increment it. |
| Fixed-N routes | `ui.py:1129`, `:2169` | Cursor advances after issuing a route; orders drain before the next accepted command. Preserve exact N and the remaining command cursor across pause/load. |
| Manual AI save | `ui.py:1216`, `:1241` | Save currently waits for the entire bot turn. A paused boundary must be saveable without finishing a stopped queue. |
| Background save | `ui.py:1258`, `:1277` | Single-worker frozen state, main-thread-only Tk, captured state/generation/serial checks already exist. Completion must consult session resume intent instead of always calling `_begin_actor`. |
| Load | `ui.py:1364` | Validation precedes replacement, but human-phase files currently draw immediately unless already saved as handoff. ANY loaded multi-human human phase needs Ready before its first private frame. |
| Hotseat | `ui.py:758`, `:813` | Keep canonical incoming actor/income; clear private pixels, PhotoImages, HUD, panels, graphs, menus, groups and forecasts before changing the viewer. Ready never advances or pays. |
| End turn | `ui.py:2122` | Only shared Rules end-turn advances actor and grants beginning-of-turn effects. Planner/menu/pause/load/resume must not do so. |
| Shutdown | `ui.py:2237` | Cancel only owned callbacks, join owned writer, close owned windows; never touch another user's running game. |

## Stage 2: old-rules AI integration

The first change uses the saved OLD ruleset, without YELLOW economy/combat or
placement changes. Required repro A/B/C and threat counterexample remain exact
as specified in `YELLOW_SPEC.md`. Campaign comparisons use the same old-rule
initial states and seeds before enabling new mechanics.

### Persisted side-turn context

Identity is `(typed actor ID, turn_number)`, not a queue ID. One context survives
all snapshots, plans, route waits, pause/save/load, accepted empty queues and
rejected stale plans. Proposed domain responsibilities, with final names owned
by `strategy.ai`:

- Ensure/migrate the current context idempotently; never advance the turn or grant
  income. Keep total/remaining deterministic work, spent work, pass count,
  attempted objective signatures, useful-progress signature and stop reason.
- Charge the same remaining work allowance across every pass, including rejected
  work. No new snapshot, acceptance, rejection or load refills it.
- Decide `pending`, `wait_orders`, `plan` or `finish` from the authorized view,
  current queue/orders and context. UI must not duplicate tactical heuristics.
- Accept a plan atomically with its matching context: commit RNG/memory/queue once;
  reject stale state without committing its provisional RNG. Work already spent
  remains spent. Accepted work cannot be charged twice after resume.
- A finite no-progress/repeated-goal rule complements the deterministic work cap.
  A budget is a computation limit, never an AP/order limit for human or bot moves.

The replan signal must represent useful world information/action opportunities:
authorized frontier/visible opponents, own power/reservations, resources and
reachable objectives. `state.revision`, log length and queue cursor alone are not
progress. Viewer color revision alone is also insufficient for changed power or
gold. Domain signatures must contain no hidden enemy data.

### Scheduler boundary sequence

1. Revalidate generation + state identity + typed actor/turn + scheduler serial.
2. Obey session pause/curtain/IO gates before issuing another command.
3. If own routes are active, advance their bounded scheduler work; do not reissue
   the command that created them.
4. If accepted commands remain, execute the next through shared Rules/Orders,
   advance its cursor once even on a failed attempt, then return to the event loop.
5. At an exhausted-queue boundary ask the domain decision hook. If meaningful
   opportunities remain and work remains, obtain a fresh honest snapshot and plan.
6. Finish only on a terminal domain decision, no remaining accepted commands and
   no active own orders. Shared Rules performs end-turn exactly once.

The UI displays diagnostics from authorized domain summaries (`no useful action`,
`saving for objective`, `work limit`, etc.), without raw hidden action reasons.
Display speed/sound/window changes neither spend gameplay RNG nor change the
context/decisions. A rejected or abandoned generator never commits provisional RNG.

Old saves without a ledger require an explicit domain migration policy. Existing
accepted queue/cursor and active fixed-N routes resume before a new decision pass;
UI does not silently clear them or regenerate commands from the map.

## Stage 3: session/menu/pause integration

### Separate presentation/session lifecycle

Use a menu/session lifecycle separate from canonical `GameState.phase`: menu,
running, pause-requested, paused, modal and closing, plus a captured resume target
for IO. No placeholder `GameState` is needed for startup settings, controls or a
file chooser. A small application shell may create a `StrategyGame` session only
after candidate validation, or the runtime can support an explicit uninitialized
session; either approach must remove constructor assumptions that state exists.
There remains one Tk root/mainloop and no second AI/order timer loop.

Startup offers New/Load/Tutorial/Settings/Controls/Exit. Continue resumes the exact
paused in-memory session if present, otherwise a validated save. Main menu retains
the paused session; Back/Cancel and failed load/generation retain it too. Session
menus and UI info commands cannot bypass an active hotseat curtain.

Pause request stops the NEXT command at an agreed atomic boundary, not at the end
of a whole bot turn or route. An in-progress Rules operation is atomic. Bounded
route chunks can acknowledge pause after their finished steps; persisted order
indices, reservations and N describe that precise boundary. No timers run data
steps while paused. Camera/WM operations may continue if privacy permits.

Save while paused writes that boundary state/accepted cursor/ledger/orders without
resuming or advancing a turn. Save completion dispatches to the captured session
intent: remain paused/menu, show Ready, or resume a current running session. An old
generation's completion never resumes a replacement state. Existing single-worker
serialization and mutation-free IO protocol remain in force.

An active provisional planner needs an explicit domain policy before pause is
implemented: a parked generator is runtime-only and cannot be serialized. A
saved boundary must either include a domain checkpoint or restart a provisional
pass deterministically with already-spent work preserved, without duplicated RNG
or a budget refund. Merely discarding and starting with a full allowance is invalid.
UI can yield/park immediately while waiting for that policy; no unmeasured pause
latency or save-resume determinism claim is made by this review.

### Validated configuration outside widgets

The domain draft carries typed seed + generator/rules version, player profiles,
map/placement/start mode and working rule options. Widgets are editors only.
Validation handles invalid count text and mode switching before candidate creation.

- One human + 1..7 bots, or two humans + 0..6 bots; total 2..8. Reject zero humans,
  three/four humans in NEW setup, no opponents and totals above eight.
- Keep arbitrary typed faction IDs and load old four-or-more-human games as saved.
- Names, independent bot difficulty/personality, Apply All Bots and a readable
  summary share the same validation path. Tab switches do not bypass it.
- New defaults: map100, one human/one tactician bot, district, CLOSE, fog enabled,
  current YELLOW rules, optional isolation attrition disabled. Loading GREEN or a
  tutorial never changes these defaults to its saved/lesson ruleset or size8/12.
- Seed generation/copy preserves the specified typed integer/string distinction.
- Placement choices are implemented domain generation parameters with reported
  reachable orthogonal start-area distances; UI never promises contact/battle turns.
- Start/Back/summary stay visible; Players/Map/Rules content can scroll. Only working
  options appear. Candidate failure leaves the draft and old session available.

### Candidate install and privacy

Decode and validate domain data, all typed per-player camera profiles, finite
geometry/layers, AI cursor/ledger and phase/subphase tokens before state/timer swap.
After validation, cancel old-generation callbacks, clear private surfaces, install
the candidate, then decide Ready/resume. Do not draw the candidate before this gate.

Any loaded multi-human game whose current actor is human first shows Ready, even
when its saved phase was `human`. Canonical actor, current index, queues and paid
income remain exactly as loaded. Viewer changes only after Ready; camera profiles
keep typed IDs distinct (`0` and `"0"`). Paused/handoff save/load and fullscreen/menu
paths must preserve the same privacy purge of native menu items and auxiliary
windows as current `_show_handoff`.

Scenario chooser/restart uses the same candidate transaction and pause lifecycle.
Normal New Game from a lesson restores current main-game defaults, without lesson
metadata, plain terrain, old fog settings or an 8/12 map leaking into the form.

## Later YELLOW UI hooks, without early implementation

Shared authorized reports/forecasts must expose terrain, supply/capital, building,
composition/XP/readiness, upkeep, logistics and undo eligibility/costs. UI does not
reimplement formulas or read hidden authoritative enemy data. Future settings only
affect the candidate party. Old saved rulesets retain their own mechanics.

Keyboard precedence requires an explicit handler: modal dialog close, cancel
selection/preview mode, then game pause; fullscreen Esc precedence must be stated
in controls. Ctrl+Enter ends turn, Space alone never does; Ctrl+S/O and gameplay
Ctrl+Z are focus-aware. Text-widget Ctrl+Z edits text. Building-context 1/2/3 has a
visible hint and is inactive while typing. These additions preserve WASD/arrows,
cursor-centered wheel zoom, MMB/Space+LMB pan, minimap, F11, resize and physical
Russian-layout WASD handling.

## Validation and ownership gate

No GUI/heartbeat suite was run for this read-only stage. Existing useful regression
anchors are `test_neiroset_gui.py`: save/load no income605/732, pending AI route1239,
normal/fast invariance1125, hotseat privacy1795, precommit profile validation1875,
scenario return defaults1914, and frozen/stale background IO2061..2145.

Stage 2 requires A/B/C, real-threat and finite repeated-pass/cursor/budget tests,
same old-rules campaign seeds and UI heartbeat after the domain API is ready.
Stage 3 adds no-hidden-game startup, both setup modes and invalid modes, cancel/
failed-candidate retention, pause during AI/route, save paused/resume exact queue,
IO completion while paused/menu, load human-phase Ready before any private draw,
legacy 4+human load, one mainloop and cleanup of owned callbacks/windows/workers.
Later integration adds the specified YELLOW mechanics, save checkpoints and real
campaign use before claiming those IDs complete. Physical mouse/touchpad, other
OS/WM, DPI/multi-monitor and audio remain explicitly manual unless actually run.

UI owner: `ui.py`, `rendering.py`, `panels.py`, corresponding GUI tests.
Model/AI/persistence owners finalize their contracts; no competing implementation
is introduced here. No user save files, production source, Git state or thresholds
were changed by this review.

## Stage 2 implementation checkpoint

The domain interface is now finalized in `CONTRACTS_YELLOW_AI.md`:
`strategy.ai_turn.AITurn` owns decisions, charged `PlanningPass` instances and the
persistent turn context. UI calls `command_done` after execution/cursor advance,
and `finish(end_turn=True)` only for the bot end decision. Human end-turn remains
the existing shared Rules action. Exhausted queues return to the domain decision
hook; new legal information can therefore trigger a fresh same-turn snapshot.

UI discards/charges provisional passes before reset/load/close/save boundaries,
retains generation/state/typed actor/turn/serial guards, and blocks data callbacks
while the background writer owns frozen data. There remains one tracked AI timer;
freezing/resuming cancels prior data timers. No menu, pause control, YELLOW combat
or economy feature is implied by these hooks.

Targeted actual-Tk checks have covered B same-turn 30 captures, exact C with
`pillage_loot=0`, a separate legal-loot5 continuation, saved remaining work/cursor/
RNG and exact resumed final state, stale partial work without a refund/RNG commit,
normal/fast invariance, zero-action end once, winning cursor, fixed-N reload,
load without repeated income, hotseat IO and startup/shutdown. The 150x150 planning
check completed in 1.516s with a maximum measured heartbeat gap of 0.110s. These
are targeted stage-2 checks, not a claim that the full later YELLOW task is tested.
