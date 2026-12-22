# Actual load lifecycle: identical finite BEFORE/AFTER scenarios

This supplements the normal I/O benchmark, whose identity oracle intentionally
keeps the previous live state. Here no original/before/LoadedGame reference is
retained: old models are observed only through weakrefs and numeric IDs. The
expected complete model is an independent detached snapshot. Both runs use
150×150/eight sides, `yellow-rich-io-v1`, full historical memory and the same
three real new-party → asynchronous load cycles, window1100×760, three seconds
of natural idle per cycle. Fresh-party generation/install is timed separately.

BEFORE uses immutable `a6954e5`; AFTER uses the optimized integration source
identified by the file fingerprints in its raw result. The later renderer
optimization and final repeated N18 run are separate. No user save/record paths.

| Metric | BEFORE | AFTER |
| --- | ---: | ---: |
| Load + first real draw, median [min,max], s | 9.433 [9.249,9.563] | 6.322 [6.280,6.396] |
| Main candidate install per cycle, s | .715/.715/.718 | .033/.035/.030 |
| Maximum Tk interval, s | .891 | .391 |
| Operation-only heartbeat p95, s / N | .469 /240 | .141 /273 |
| Whole sampling-window heartbeat p95, s / N | .125 /1198 | .096 /1263 |
| Old models alive after natural idle, per cycle | 0/0/0 | 0/0/0 |
| Old models alive after separate diagnostic GC | 0 | 0 |
| Tk images, per cycle | 6/6/6 | 6/6/6 |
| Pending callbacks after heartbeat stopped | 0/0/0 | 0/0/0 |
| Loader thread IDs used across all three cycles | one,12196 | one,6080 |
| Shutdown callbacks/errors | 0/0 | 0/0 |

Every loaded persistent field and both RNG states match the expected model in
both runs. BEFORE exit1 is the unchanged0.5s maximum-interval failure, with
functional success; AFTER passes that criterion. The0.1s aspiration is **not
reached during the operations**: the separately labeled whole-window p95 also
contains natural idle and must not hide this. N=3 durations are reported as
median/range, not a statistically reliable operation-duration p95.

RSS after natural idle (bytes): BEFORE636960768/644567040/647270400;
AFTER635813888/638713856/637960192. Private commit:
BEFORE622850048/630972416/633815040; AFTER621682688/624762880/624082944.
These include the detached expected oracle, Tk and allocator history. The AFTER
range is about3MB across three finite cycles; this does not prove a global memory
limit or a long-session leak in BEFORE. Both already release the old models
naturally. Explicit diagnostic GC collected0 objects, took .119/.110s and is
outside operation/heartbeat timings, not a production GC change.

[BEFORE raw](io_lifecycle_BEFORE150_mixed_v1.json),
[AFTER raw](io_lifecycle_AFTER150_mixed_v1.json),
[machine comparison](io_lifecycle_comparison.json).

Reproduce with `tools/optimization_io_lifecycle.py --source <isolated-source>
--size 150 --sides 8 --cycles 3 --new-between --idle-seconds 3 --output <new.json>`.
Timing/RSS runs are distinct from Python allocation tracing. Physical mouse,
touchpad, DPI, audio, multiple monitors and other operating systems are untested.
