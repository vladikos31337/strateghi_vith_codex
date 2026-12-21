# OLD baseline: ea18e62bb70f779c3797fa72aa93dbd663c56dc3

Source: immutable export .local/yellow_baseline_ea18; every imported strategy
module was checked against that source root. The JSON contains file hashes and
confirms source_unchanged=true. No user save was read or written, no GUI/timers
or animation RNG were involved.

## Reproductions

yellow_reproductions_ea18.json records actual shared Rules and route execution.

| Position | Old observation |
|---|---|
| A16/plain/gold7/balanced | 1 capture + 2 recruits, area2, gold0 |
| A/aggressor | Same1 capture +2 recruits |
| A/defender | Same1 capture +2 recruits |
| A/economist | 2 captures, area3, gold1 |
| B32/fogR2/gold90/economist | One old snapshot:24 captures, area25, gold18 |
| B, manual fresh snapshot WITHOUT end turn | 6 more legal captures; total30, area31, gold0 |
| B, full-vision counterfactual | One snapshot spends on30 captures immediately |
| C12/gold0/aggressor/three own stacks3 | Empty AI plan, fieldarmy6 remains |

C has a separate manual feasibility witness, NOT credited as AI improvement:
move2 from(3,1)to(3,2), move4 to(3,3), then attack with6 against5. All real
Rules actions succeed, source garrisons stay1, the enemy sector is captured.

## Generated-map sample

Five fixed seeds101,202,303,404,505 for BOTH64 and100; two symmetric bots,
tactician/balanced, initial gold6 and infantry3, single opposite-corner starts.
Source defaults retained: mountains6/64, mines4/64, ruins.01, fogTrue.
Old capture3/recruit2/plainincome1/mineincome3; deterministic workbudget50000.
Displayfast/soundFalse are presentation settings only.

The old production controller performs one accepted snapshot, drains commands/
fixed-N routes, clears completed pending metadata, calls end_turn exactly once.
Horizon:20 completed own turns per side. Per-side table below uses that side's
AFTER-ACTIONS turn20 metrics; it avoids confusing the next side's already-paid
incoming income at the final handoff with spending during its completed turn.
All per-turn snapshots and actual stop reasons remain in the JSON.

| Size | Seed | Areas1/2 | Mines1/2 | Effectiveincome1/2 | Gold1/2 | Fieldarmy1/2 |
|---|---|---|---|---|---|---|
|64|101|167/163|16/19|199/201|0/0|147/104|
|64|202|220/125|23/22|266/169|0/2|190/194|
|64|303|143/112|17/15|177/142|2/0|172/175|
|64|404|166/88|10/9|186/106|1/0|132/135|
|64|505|216/128|22/18|260/164|1/0|252/159|
|100|101|154/82|13/11|180/104|0/0|128/141|
|100|202|159/74|15/10|189/94|1/0|184/120|
|100|303|142/107|11/14|164/135|0/0|120/137|
|100|404|145/95|10/13|165/121|1/0|123/122|
|100|505|191/93|14/7|219/107|1/2|120/100|

Fieldarmy means total warriors above one mandatory garrison per owned cell;
this is an observation, not an added game rule.

10/10 cases completed;400 own-turn rows and400 end_turn calls,0 rejected
commands, wallet accounting exact for400/400. No work-budget cutoff was reached.
Logical simulation horizon, not elapsed time, ended every case.
Measured wall time42.46s; sum of case loops41.02s. These are harness timings,
not FPS and not limits used to decide actions.

64: mean area152.8(range88..220), mines17.1, effectiveincome187, fieldarmy166.
100: mean area124.2(range74..191), mines11.8, effectiveincome147.8, fieldarmy129.5.

All400 turns produced0 attacks and no orthogonal territorial front contact.
One side observed an enemy only at globalturn40 in64/seed101; observation is
kept separate from actual adjacent-front contact and first battle.
There was one no-action turn per case and1–2 total no-expansion/attack turns.

The sample does NOT show that the old bot never develops: later expansion
accelerates. It does show no warfare within this opposite-corner20-turn horizon.
This placement effect must be separated from the proven guard/replan/reserve
problems in A/B/C. FIXED must use the SAME worlds/settings/seeds before any
YELLOW prices, new terrain or close placement can be credited with improvement.
