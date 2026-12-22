# Fixed-N route reconciliation optimization

The original state.orders history, command count, event ordering, physical
identities and all shared Rules remain unchanged. No movement/action limit or
new army type was introduced. The same saved C fixture is used before and after.

The existing reservation index already proves non-overlapping physical ranges.
Reconciliation now certifies all disjoint reserved ranges once per occupied army
using that index's merged coverage. It also checks each packet's OWN amount,
alive owner and mandatory garrison. Any failed certificate takes the original
sequential history-order path, preserving stopped IDs, reasons and events.
The public index rebuild remains, so controlled raw dictionary edits are seen.

Four new behavioral cases cover swapped per-packet amounts despite equal total,
a warmed index with a missing exact range, valid loaded nonmonotonic IDs90/3
and crossing routes, and remove/reinsert after a partial move. Broader orders,
armies, logistics, rules, Green integration, model, camera and generation checks
passed104/104 without skips in81.402s. [Raw test output](orders_aggregate_tests_20261222.txt).

Real Tk, original1000 routes N1 over two edges, three new sessions and three
reinstalled/retained sessions. Setup, initial paint, checkpoint I/O and proof
hashing remain outside execution. The original15s/.7s regression bounds remain.

| Execution | BEFORE median [min,max], seconds | AFTER median [min,max], seconds |
| --- | ---: | ---: |
| New session |9.384866 [9.315059,9.694504]|5.257673 [5.158615,5.276668]|
| Retained session |9.394684 [9.067465,9.857023]|5.207955 [5.200000,5.230549]|

Measured throughput improvement is1.79×/1.80×. Reconciliation time over64 calls
fell from3.458–3.725s to0.234–0.248s. There are still64 batches; the packet
sequence and amount were not reduced to obtain these numbers.

All60 actual-Tk functional checks passed. All six full persistent fingerprints
equal the BEFORE value`8cbc815daa0495da450c93513faf3d4b28b95931059dcaa2ac0bedc3b0660bde`,
including events, money, RNG, readiness, queues and exact troops. Final garrisons
are1001/1/1001. The input checkpoint was reused, not regenerated with a new UUID.

Per-operation heartbeat p95 values are0.0878–0.0900s, N71–72 intervals each;
the maximum gap across all six is0.134723s (BEFORE0.263880s). These descriptive
interval percentiles are not a p95 of three operation durations. No FPS is claimed.

[AFTER machine data](C_routes_AFTER_aggregate.json), [BEFORE machine data](C_routes_BASELINE.json).
The AFTER report records the full source/runner hashes; root publication commits
are recorded by the main optimization report.

```powershell
python tools/optimization_routes.py --source-root . --mode route-gui --checkpoint .local/optimization/C_routes_BASELINE.fixture.json --repeats 3 --seed 101 --output .local/optimization/C_routes_AFTER_aggregate.json
```

Navigation, world-raster and long-session memory measurements are separate;
this optimization makes no unmeasured rendering or memory-speed claim.
