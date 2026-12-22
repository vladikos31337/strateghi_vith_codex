# CURRENT B: I/O baseline before optimization

Source: immutable `a6954e5bd1fd8aaacbdb075a79b7427006df57cd` export.
Fixture: authored CURRENT150×8, full past intel, mixed/experienced/spent armies,
buildings, supply and permanent networks; seed `yellow-rich-io-v1`; human
current actor, no running AI. This is QA, not an observed campaign.

Environment: Python3.12.10 / Tcl-Tk8.6.15 / Win32 / Windows11 build22631,
4 logical CPUs, screen1680×1050, Tk scaling1.331835, window1100×760.
All game save/records paths were TemporaryDirectory; no user saves were inputs.

## Real operation repeats

Three cold fresh-process samples and three warm samples after an untimed warmup
for each path. OS cache was not flushed; GUI draw was warmed before timing.
All18 measured operations passed full model/file/RNG/camera/geometry checks;
initial/final canonical persistent fingerprints matched in every worker.
Overall exit1 preserves measured responsiveness failures, not functional errors.

| Path | Temperature | Seconds median [min,max] | Max Tk gap | Operation p95 / intervals |
|---|---|---:|---:|---:|
| File manual save | cold |16.897 [16.588,17.733]|17.712|17.712 /8|
| File manual save | warm |17.003 [16.787,17.200]|17.185|17.185 /8|
| Autosave, initially empty ring | cold |18.348 [18.033,18.867]|0.365|0.110 /1299|
| Autosave, initially empty ring | warm |18.393 [17.553,18.877]|0.381|0.111 /1297|
| App load_path, including install/reveal | cold |11.453 [11.369,12.178]|1.146|0.501 /297|
| App load_path, including install/reveal | warm |11.978 [11.342,11.996]|1.346|0.475 /378|

Nearest-rank p95 is reported with sample counts. Manual callbacks block almost
the entire operation, leaving only8 operation-overlapping intervals across
three samples; their p95 is not a robust latency distribution. The separately
recorded 603/604 prelude/operation/tail intervals do not conceal that blocking
gap. Background p95 slightly exceeds the0.1s aspiration; load fails max0.5s.
Gameplay remains frozen for the whole current live-state autosave write.

[Raw18-sample data](io_representative_BEFORE150.json).

## Attribution, not assumptions

First manual cold sample16.897s:

- Serialize total16.702s; full reconstruction/preflight4.328s.
- Cooperative Python JSON encode10.406s.
- Document packing/other exclusive remainder1.968s, including size checks and
  any release work outside the nested validator timer.
- Atomic disk write0.182s (write0.112s, fsync0.068s). Disk is not the main cost.
- JSON size30,791,355B. Other presentations vary slightly in byte length.

First load cold sample12.178s:

- File read0.034s; JSON parse4.573s; full validation5.796s.
- Worker generation2 GC:8 collections, maximum1.097s, correlated with the
 1.146s heartbeat gap. This is direct GC timing, not a C-parser-only guess.
- Main existing-session install0.909s / candidate-install total0.968s.
- Remaining turn phases0.000011s on this already prepared checkpoint.
- Largest actual frame draw0.395s; largest map draw0.081s.

The original/before state is intentionally retained by the proof harness.
Therefore old-live-state release latency is **not** included faithfully in this
load series. A separate weakref/id lifecycle profile is required before
attributing costs to model release or designing retirement/GC changes.

## Capture and memory

Separate existing synchronous helper probe on the same150×8:
capture1.388s / total1.414s / max Tk gap1.397s,202 heartbeat intervals.
Snapshot/source/RNG exact; generation2 GC3 collections, maximum0.148s.
It is substantially shorter than encoding, but still unsuitable as one GUI
callback. [Raw capture probe](io_capture_BEFORE150.json).

The repeated benchmark retains a private expected snapshot for strict typed
structural comparisons outside timers. Its capture takes1.259–1.590s and adds
resident diagnostic memory. Initial/final complete fingerprints take roughly7s
outside operation timing; redundant unchanged-source rehashes were removed.
Selected files still undergo the full reader validation and complete comparison.

Observed pre-operation RSS spans264,318,976–883,003,392B; maximum OS process
lifetime peak978,366,464B (~933MiB). These include setup, proof oracle, retained
original/before states and allocator effects. They are **not bare-app or isolated
operation allocation peaks**. RSS/PrivateBytes are separate from tracemalloc;
an allocation-profile run has not yet been claimed as completed.

## Entry-path smoke and cleanup

All12 small64×2 entry/probe paths passed functional checks: snapshot, Ctrl+S,
File save, Pause save, autosave, app load_path, File load, Ctrl+O, Main Continue,
catalog, standalone load and standalone Continue. Five responsiveness failures
(three manual saves and two synchronous standalone load paths) remain raw.
File/Ctrl+O loads paid for the three catalog restores before the selected file.
[Smoke data](io_entrypoints_BEFORE_smoke64.json).

All owned Tk callbacks and processes closed; shutdown callbacks0 and callback
exceptions0. No production I/O optimization is claimed by this baseline.
Private draft modules are unconnected and compile-only; encoder-fragment and
old-state-lifecycle diagnostics are pending their separate CPU window.
