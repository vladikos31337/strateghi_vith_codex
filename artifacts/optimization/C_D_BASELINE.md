# CURRENT C/D baseline before optimization

Source: `a6954e5bd1fd8aaacbdb075a79b7427006df57cd`; both source manifests unchanged.

These are new CURRENT measurements. Historical YELLOW timings are not substituted. No production code, rules, AI work limit, search/candidate order or RNG was changed.

## C: official 1000 exact fixed-N routes

Two setup stages are retained: 8/4/2 creates the original physical lots, then 2001/1/1. There are 1000 packets of N=1 over A(10,10) -> B(10,11) -> C(10,12), two edges, production chunks of32. The all-plain test has a fixed seed101 for reproducibility. Three fresh Tk sessions each run once, reinstall the same checkpoint and run again.

| Session | Queue construction median [min,max], seconds | Execution median [min,max], seconds |
|---|---:|---:|
| New session after initial paint | 1.083632 [1.024587, 1.122657] | 9.384866 [9.315059, 9.694504] |
| Retained session after checkpoint install | 1.141883 [0.992351, 1.248993] | 9.394684 [9.067465, 9.857023] |

Setup/checkpoint encode+decode, initial painting and full proof hashing are excluded from execution time. These labels describe session/renderer reuse, not an assertion that the OS file cache was cold. Lightweight call timers/counters are present; cProfile and tracemalloc are absent. The existing15s completion and.7s heartbeat regression thresholds were retained.

All60 functional checks pass; all6 final full persistent fingerprints equal `8cbc815daa0495da450c93513faf3d4b28b95931059dcaa2ac0bedc3b0660bde`. Every result is1001/1/1001; total troops, RNG and turn are conserved. No shutdown callback errors.

| Run | Heartbeat gaps N | p95 gap, seconds | Max gap, seconds |
|---|---:|---:|---:|
| 1 | 68 | 0.197888 | 0.249134 |
| 2 | 68 | 0.185446 | 0.233927 |
| 3 | 67 | 0.183391 | 0.210884 |
| 4 | 69 | 0.172258 | 0.182037 |
| 5 | 69 | 0.184778 | 0.202965 |
| 6 | 68 | 0.206732 | 0.263880 |

p95 uses nearest-rank within each operation, with the displayed N; three operations are not advertised as a reliable operation-time p95. The.1s responsiveness target has not been reached for these route series. Maximum measured gap is0.263880s.

Attribution from passive counters (nested durations are not additive): each operation executes64 step batches and64 reconciliations. Reconciliation totals3.458215–3.725185s, within5.318457–5.813571s of domain step time. Renderer totals approximately.67s; route drawing approximately.30s. Execution creates no PhotoImage, rebuilds no color raster/minimap background/supply, and calls rebuild_statistics zero times. New sessions allocate256 bounded route-line objects once; retained sessions reuse them.

RSS/private commit and lifetime peaks are in the JSON. They include setup/proofs and the diagnostic interpreter lifecycle; increasing process RSS across these sessions is not, on its own, evidence of a production leak. Uninstrumented long-session lifecycle/tracemalloc diagnostics are separate and have not yet run.

## D: ordinary CURRENT early party

Fresh NEW settings, size100, seed101, two real production bots (aggressor/economist),3own turns per side. The same saved initial checkpoint, physical IDs, Stats.game_id and both RNG states are restored per repetition. Every command uses production iter_ai_turn(end_turn=True); no harness replans or extra budget.

Six-transition time median 0.463079s, range [0.435424, 0.508507]s, N=3. All18 normal transitions end exactly once. Every repetition issues capture counts2/3/2/3/4/4; work spent126/153/160/205/282/305, each plus its unchanged remainder equals50000. Commands/stop reasons/work and each non-timing state/RNG checkpoint are reproducible.

Across18 own turns: max first plan 0.094617s; first actual successful Rules action 0.095378s; whole own turn 0.147070s; generator slice 0.035230s.

All3 final persistent fingerprints equal `815ad8f0056267a5a76207747c1275864d3741cd885906b838f7134794c1fcfb`; final AI/world RNG fingerprint `20cf30e19d9e31008bc081b725d36617579679b427830eb72a00be9ed9f0665f`.

## Reproduction and data

[C machine report](C_routes_BASELINE.json), [D machine report](D_early_BASELINE.json). Both include source/runner/common hashes, full settings, environment and timed/proof boundaries. Hardware reference: [starting environment](starting_environment.json).

Commands from project root:

```powershell
python tools/optimization_routes.py --source-root .local/optimization_baseline_a6954e5 --mode route-gui --repeats 3 --seed 101 --output .local/optimization/C_routes_BASELINE.json
python tools/optimization_routes.py --source-root .local/optimization_baseline_a6954e5 --mode ordinary --size 100 --seed 101 --own-turns 3 --repeats 3 --output .local/optimization/D_early_BASELINE.json
```

Initial checkpoints remain private and excluded from Git: `.local/optimization/C_routes_BASELINE.fixture.json` and `.local/optimization/D_early_BASELINE.fixture.json`. AFTER must use the corresponding `--checkpoint` file with a new output name. Source trees are isolated immutable exports. File pickers, player saves and user records were never accessed.

Navigation/overview PhotoImage profiling, standalone cProfile and separate long-session RSS/tracemalloc checks are pending their serial CPU windows. No optimization or memory improvement is claimed by this baseline.
