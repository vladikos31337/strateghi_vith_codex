# AI optimization: verified first candidate

Initial source: `a6954e5bd1fd8aaacbdb075a79b7427006df57cd`. Candidate v1 is
the same isolated export with `strategy/ai.py`, `ai_yellow.py`, `ai_cache.py`
and `armies.py` overlaid. Exact source-file hashes are in the machine reports.
No work limit, attention/front/donor count, candidate order or balance changed.

## Actual changes

- Planning-only guard caches invalidate local dependency regions instead of
  every guard after a remote army change. Capital asset relocation, model,
  settings and authorized snapshot changes are independent invalidations.
- Donor packets preserve exact physical references and the existing sorted
  top32 selection, with separate reservation tokens and current components.
- Repeated `_attack` forecasts used by the four recruitment alternatives reuse
  identical permitted inputs. Own support reservations, phase/current actor,
  turn preparation, alive sides and rules identity also invalidate the result.
  Execution still calls the shared Rules afresh.
- Planning boards reuse deeply immutable `army_at` results for complete typed
  cohort signatures. Direct XP/readiness edits are detected. Live boards and
  noncanonical/extra-field records use the original recursive-freeze path.

These are runtime caches, not saved state, and hold no GameState reference.
Logical work charges and RNG calls remain at their original call sites.

## Profile and first exact turn

The selected late64/202 profile completed all55 commands and50000 work units,
with the golden command/RNG/memory/outcome/work-yield trace exact.
252,096,586 function calls; profile wall time335.472s is **not a speed result**.
Unowned background Python activity was observed and was not interrupted.
Largest cumulative calls include `_attack`200.877s/12068, recruitment evaluation
170.786s/4867, mixed combat119.702s/18948, selection104.663s/32651,
compact94.412s/285483, army reads88.962s/83424 and guard63.472s/25880.
These nested times cannot be added.

The first unprofiled candidate turn takes34.732s: first plan34.613s and first
real action after accepting the plan34.626s. The December21 single baseline
was79.449s /79.295s /79.312s. These are **different-day single samples**;
paired repeated cold/warm measurements under the current environment remain
pending. They are not presented as the final speed-up estimate.

All authoritative initial/final persistent hashes, both RNGs, commands,
per-command outcomes, cursor/work-yield hashes, spent/remaining and stop reason
match exactly. The same55 commands and1664 work checkpoints consume50000, leave0,
and stop with `work_limit`.

## Verification actually run

The combined regression run has116 tests:115 pass, one existing GUI opt-in
test is skipped because the run did not enable GUI. That **exact skipped test**
was then run separately with `NEIROSET_GUI_TESTS=1` in real Tk and passed with
no skips. The suite includes16 new dependency/gameplay equivalence tests plus
existing activity A/B/C, advanced tactical behavior, armies, queue validation,
mixed combat, and turn-ledger checks. Total combined13.170s; single Tk0.420s.
No failing tests were removed and no thresholds were raised.

Cold/warm/disabled cache plans match command data, memory, RNG and every work
yield at limits9,120 and50000. Tests cover hidden enemy composition/XP/readiness,
speed settings, direct trait edits, fort/LOS changes, support reservations,
capital and mutation-log replacement, save parking the same live iterator,
unfinished-load remaining work, and releasing an old planning state.

Commands (from project root):

```powershell
python tools/optimization_ai.py --source-root .local/optimization_baseline_a6954e5 --mode profile --warmth cold --repeats 1 --save-final .local/optimization/late64_202/after_global39.json --output artifacts/optimization/A_before_profile.json
python tools/optimization_ai.py --source-root .local/optimization_ai_candidate_v1 --mode timing --warmth cold --repeats 1 --output artifacts/optimization/A_after_candidate_1.json
python -m unittest discover -s tests -p test_ai_dependency_cache.py -v
```

Raw data: [profile](A_before_profile.json), [candidate](A_after_candidate_1.json),
[complete equality checks](AI_candidate_v1_equivalence.json),
[combined tests](AI_focused_tests_v1.json), [raw log](AI_focused_tests_v1.txt),
[single real-Tk test](AI_focused_GUI_v1.json), [Tk raw log](AI_focused_GUI_v1.txt).
The checkpoints and binary cProfile file stay in ignored `.local`.

Instrumentation correction after the first candidate: the before/after profile
commands initially reused one binary filename, so the first binary was replaced;
its original JSON totals/top40/trace proof remain unchanged. The after binary is
preserved under a unique name. Both initial profiles also include interleaved
polling-thread events, so their caller graphs are unreliable and their nested
times are diagnostic quotations rather than a precise exclusive attribution.
See [the explicit machine note](PROFILE_BINARY_NOTE.json). Subsequent profiling
disables the polling thread, names binaries after each report and refuses any
overwrite. Unprofiled timing/memory sampling and all gameplay data are unchanged.

Further paired repetitions, real-Tk exact-A timing, broader memory/lifecycle,
full project tests and any additional measured optimization are pending.
