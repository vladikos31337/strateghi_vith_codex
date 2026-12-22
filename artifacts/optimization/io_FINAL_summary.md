# I/O result: repeated operations and the final closed-preparation correction

Same authored QA fixture:150×150, eight sides, full past intel, mixed armies,
buildings, logistics; seed `yellow-rich-io-v1`. Current actor is human; no AI turn
runs during I/O. Windows11/Python3.12.10/Tcl-Tk8.6.15, window1100×760, actual Tk.
Only temporary game/records files. Setup, full proof hashing and report writing
are outside the operation timers. Cold means a new process, not flushed OS cache.

The immutable054d6378 export matches the625-test source. Its complete18-operation
run passed **all functional checks** but failed the unchanged0.5s maximum Tk
interval for two warm loads, .598/.589s. That raw failure remains intact.
Trace attribution showed consecutive worker GC0/1/2 scans after the decoder guard
ended, during closed candidate preparation; main install/draw happened later.

One production file, `io_loading.py`, now extends the existing nested/thread-safe
acyclic-allocation scope over that preparation. No validator, byte/depth/event
limit, model rule, GC threshold, forced collection or sampling window changed.
Original enabled/disabled GC state is restored on exceptions and cancellation.
Six focused unit/service checks and five actual Tk checks passed. Three fresh
cold and three warm loads were then repeated with the same held oracles and
tail sampling. Source component fingerprints are recorded in every raw report.

Final code: `77f1f2e81510bd269dfcbb113107e9ac87f9f4d3`, frozen export
`.local/optimization_final_77f1f2e81510`. The complete627-test run passed in447.187s,
with unchanged source during execution. `FINAL_TESTED_EXPORT_GC.json` records
the tested export and the single `io_loading.py` difference from054d6378.

## Measured operations

Seconds median[min,max], N=3 per row. Warm initial samples are excluded.

| Operation | Temperature | BEFORE | AFTER |
| --- | --- | ---: | ---: |
| Manual save | cold |16.897[16.588,17.733]|10.500[10.353,10.546]|
| Manual save | warm |17.003[16.787,17.200]|10.314[10.304,10.363]|
| Autosave | cold |18.348[18.033,18.867]|10.477[10.452,10.478]|
| Autosave | warm |18.393[17.553,18.877]|10.420[10.333,10.445]|
| Load, install and first draw | cold |11.453[11.369,12.178]|6.777[6.706,6.784]|
| Load, install and first draw | warm |11.978[11.342,11.996]|6.494[6.398,6.690]|

The12 AFTER save samples use054d6378's unchanged writer/capture/renderer. The six
AFTER load samples use054d6378 plus **only** the closed-preparation GC scope.
Those loader bytes are identical to the final77f1f2e code; every writer, rule,
renderer and orders file is byte-identical to054d6378. This is explicit component
verification, not a claim that one all-pass18 run used the final publication
SHA. The failed054 run is not replaced or hidden.

Every selected file and loaded model passes complete state/RNG/camera/geometry
comparison. Completion means the real atomic write and ticket acknowledgement,
or validated state installation, resume and real first draw, not job submission.
Callbacks and shutdown errors are zero.

## Responsiveness and gameplay freeze

| AFTER operation | Temperature | Operation-only p95 / intervals N | Max Tk interval |
| --- | --- | ---: | ---: |
| Manual save | cold |.0925 /1387|.2615|
| Manual save | warm |.0853 /1378|.2554|
| Autosave | cold |.0795 /1391|.2606|
| Autosave | warm |.0792 /1381|.2878|
| Revised load | cold |.1565 /265|.2991|
| Revised load | warm |.1417 /281|.3031|

All six revised loads pass the0.5s maximum criterion, including the unchanged
prelude/tail sampling. The0.1s p95 aspiration is met by saves in this fixture and
**not met by loading**. Three operation durations are not a reliable duration p95.

Game mutations are blocked only during coherent detachment: median2.929/3.087s
for cold/warm manual saves and2.939/3.055s for autosaves. Previously the whole
16.9–18.4s write blocked mutations. The1.529–1.711s active capture execution is
distinct from elapsed freeze, which also includes scheduling and Tk drawing.
The window remains responsive between copy chunks. Saved traits/XP/readiness,
queues, budget and RNG remain independent of continued live play.

## Memory and scope

Fresh bare-menu processes contain zero GameState/Board objects, zero callbacks
and strategy workers, four Tk images, and sessionNone. RSS36.327→36.446MB;
private commit21.869→22.184MB. These startup samples compare a6954e5 and054d6378;
the later GC change is lazy, load-only code and is not imported while this bare
menu is open. All actually executed startup files remain byte-identical in
77f1f2e. There is no startup memory-gain claim.

The separate weakref lifecycle comparison holds no original/before model and
already showed old states zero naturally and after diagnostic GC, stable six
images/zero callbacks and one loader thread across three cycles. Its detached
expected oracle and allocator history are included in RSS, not bare-app memory.
See [lifecycle comparison](io_lifecycle_comparison.md).

## Evidence

- [BEFORE18](io_representative_BEFORE150.json).
- [054 complete18, including the two raw timing failures](io_representative_FINAL150_054d6378.json).
- [Revised cold loads](io_loadcold_gc_scope_experiment_v1.json),
  [revised warm loads](io_loadwarm_gc_scope_experiment_v1.json).
- [Machine component comparison](io_FINAL_comparison_components.json).
- [Bare BEFORE](startup_BARE_BEFORE_a6954e5.json), [bare054](startup_BARE_FINAL_054d6378.json).

Manual device/DPI/audio/multi-monitor/other-OS checks are unperformed. The final
combined627-test run passed; Root reports the publication receipt separately.
