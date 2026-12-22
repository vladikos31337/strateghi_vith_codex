# Final I/O measurements — execution gate

Historical execution plan: the eighteen operations below are now complete.
The two warm-load timing failures in054d6378 remain in the raw result; six loads
were rechecked after the isolated closed-preparation correction. Final code is
`77f1f2e81510bd269dfcbb113107e9ac87f9f4d3`,627 tests passed. See the
[final component summary](io_FINAL_summary.md) for precise source scope and limits.

Frozen source is now verified: `054d6378ce3777e79a438c0c22564b9c3f9592a1`,
`.local/optimization_final_054d6378ce37`, matching all tested Python files.
That source's combined functional run passed625/625 in447.253s. The command
below ran in the exclusive CPU window after the final AI paired measurements.

Existing tool and scenario remain unchanged: `yellow-rich-io-v1`, authored
150×150/eight sides/full historical intel, human current actor, no running AI.
Only temporary game/records files. The final source must contain all new I/O
modules, final backend fastpack/defer, orders and renderer changes.

```powershell
python -u tools/optimization_io.py --source .local/optimization_final_054d6378ce37 --routes manual-menu,autosave,load-path --size 150 --sides 8 --repeats 3 --temperatures cold,warm --output artifacts/optimization/io_representative_FINAL150_054d6378.json
```

This executes three fresh-process cold samples and three warm samples following
one separate initial sample for each path. Eighteen measured operations, three
additional initial operations. Manual and auto completion means the actual
atomic write and final ticket acknowledgement; load means full candidate
validation, installation, resume and real first draw. No submission-only timing.

Compare to `io_representative_BEFORE150.json`. Report per operation/temperature:
median/min/max/N, heartbeat max/p95/N for operation-only and full sampling window,
capture active execution versus elapsed gameplay freeze, worker finalization,
packing/preflight/encoding/write and load read/parse/validation/install/draw.
Keep the old 0.5 s max-gap criterion and the 0.1 s p95 aspiration distinct.
Trace instrumentation is lightweight; cProfile/tracemalloc remain separate.

All saved fields, RNG, camera/geometry, every selected file, callbacks and source
manifests are checked. Rich detachment proof including actual source recruitment,
source RNG advancement and private QA XP/shot/charge changes already passed the
v1/v2 single probes. Do not mix their 14 s totals with the final backend; v3 is
10.072 s as a single preliminary sample, not the final repeated median.

The normal benchmark deliberately retains original/before state for identity
proof. It does not measure old-live-state release faithfully. The separate
actual mixed lifecycle run `io_lifecycle_AFTER150_mixed_v1.json` removed these
strong references: old states zero naturally and after diagnostic GC, images six,
callbacks zero across three cycles. Loader work used one same thread ID 6080.
Its RSS includes a detached expected oracle and allocator history, not bare-app
memory. Lifecycle timings and any allocation-traced run must be labeled separately.

Root may request a matching BEFORE lifecycle against
`.local/optimization_baseline_a6954e5`; the helper already supports its old polling
interface without changing that source. No additional feature framework needed.
