# Finite final AI comparison — prepared, not executed

Run only after the remaining implementation stages and full functional checks
have passed, using the final frozen Git export supplied by Root. This plan is
not a claim that final timings or profiles have already been collected.

The fixed input is `.local/optimization/late64_202/before_global_39.json`, not a
regenerated world or a player save. The baseline export remains the original
`a6954e5bd1fd8aaacbdb075a79b7427006df57cd`. Both inputs must have full Git-SHA
markers; the exact file-tree, checkpoint, reference and helper hashes are stored.

```powershell
# Inspect the finite job plan; no child or game is executed:
python tools/optimization_ai_pairs.py --final .local/FINAL_GIT_EXPORT --output artifacts/optimization/A_FINAL_PAIRS.json

# Only in the assigned exclusive CPU window:
python tools/optimization_ai_pairs.py --final .local/FINAL_GIT_EXPORT --output artifacts/optimization/A_FINAL_PAIRS.json --run

# Continue interrupted work without overwriting raw attempts:
python tools/optimization_ai_pairs.py --final .local/FINAL_GIT_EXPORT --output artifacts/optimization/A_FINAL_PAIRS.json --run --resume
```

Exactly ten child processes execute sixteen complete checkpoint reloads:

1. Three cold pairs, each old source then final source, six fresh interpreters.
2. One old-source process and one final-source process, each with an initial
   run plus three repeats. Every iteration reloads the same checkpoint and a
   fresh model; the initial iteration is excluded from the warm summary.
3. One clean old-source profile and one clean final-source profile, separately
   from all timing samples. Profiles have no OS polling thread, have unique
   report-based filenames and refuse overwrites.

Thus twelve unprofiled samples enter the main comparison: three cold and three
warm per source. Two unprofiled initial runs are retained but excluded; two
profiled turns are retained as diagnostics, never mixed into operation timings.
Cold means a new process, not an OS-cache flush. Warm refers to the same process,
not reusing a mutated world's second turn. Cache-correctness warm/disabled/evicted
cases remain separate functional tests.

Every turn must match the complete golden command/RNG/memory/outcome/work-yield
trace and the ten initial/final persistent/RNG/command/cursor/work/stop hashes of
the existing exact checkpoint report. No work/attention/front/donor/action limits
are reduced and no wall-clock cutoff controls decisions.

Report first plan, first actual action **after accepting the new plan**, complete
own turn, process CPU time, preparation components and maximum headless slice.
The preexisting automatic-route action remains a separate auxiliary timestamp.
The checkpoint already has the starting actor's complete prefix: observed prefix
work at end belongs to the **incoming actor**, and is labelled accordingly.
Headless slices are not Tk heartbeat or FPS measurements.

Background Python PID CPU/RSS and free physical RAM are captured around each
child process, without command lines or secrets; a warm child's interval covers
all four turns and their load/proof work. Coordinator wall time includes
setup/proofs/report I/O and is explicitly separate from child turn timing.

The master atomically records each job and child report. Resume requires the
same frozen inputs/helpers, rechecks completed children, recovers a child finished
before interruption and preserves every failed/incomplete attempt. It never
silently overwrites files. Duration summaries use median/range/N; p95 from three
operation durations is descriptive rather than a reliable tail estimate.

Preparation checks actually run: both helpers compile, CLI help works, seven
small metadata/proof/summary sanity checks pass without loading a game or running
a turn. No final benchmark or new profile has been run by preparing this file.
