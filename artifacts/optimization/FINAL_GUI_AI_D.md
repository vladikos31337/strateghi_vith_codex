# Final real-Tk AI and early-party verification

Game source: immutable final77f1f2e81510bd269dfcbb113107e9ac87f9f4d3.
Baseline: immutablea6954e5. The same saved64×64/seed202 checkpoint before
global turn39 is used. Actual StrategyGame callbacks run with autosave OFF,
initially paused; the next actor is paused before its scheduler starts.
Sound is off and both compared sessions use fast display. Only those two
presentation settings are normalized in the detached headless oracle.

| Actual Tk operation, seconds | OLD fast (one observation) | FINAL fast median [min,max], N3 |
| --- | ---: | ---: |
| First plan accepted |73.233640|36.264413 [36.183648,36.551006]|
| First actual new-plan action (shoot) |73.248738|36.279502 [36.199204,36.566145]|
| Full own turn |74.250907|37.280083 [37.176198,37.538579]|

The initial previously queued route already moves around0.019s in OLD;
that is recorded separately and is not substituted for waiting on a new plan.
All55 commands, complete typed command/result/cursor traces, initial/final
world fields, both RNGs, work50000/remaining0/work_limit and headless oracle
comparisons agree. No callback errors, rejected commands or callbacks after close.

OLD heartbeat p950.254814s/max0.422530s/N1404. FINAL interval p95 values
are0.109613/0.109692/0.107924s; maxima0.252398/0.258965/0.252280s;
N1375/1372/1374. Maximum-gap target0.5s passes. The aspiration p95≤0.1s
is **not reached** for this heavy AI position. No FPS is claimed.

### Instrument comparison correction

The original FINAL raw report exits1 solely because an in-memory canonical
mapping's implementation pair carriers are tuples, while JSON reads those
carriers as lists. Explicit GAME tuple/list type tags were always preserved.
Both complete persisted typed traces and their plan/execution hashes are equal.
The outside-timer comparison now converts those transport carriers to JSON
native structure. It does not normalize or drop any game field or raise a limit.
The original failed flags/file and timings were **not rewritten**.

[Correction and complete verification receipt](A_GUI_FINAL_corrected_verification.json)
records raw/tool hashes before/after, every recomputed trace/hash/RNG/ledger
check and the tuple/list plus numeric/string-ID distinction checks.
[OLD raw](A_GUI_OLD_fast_FINAL.json), [original FINAL raw](A_GUI_FINAL_fast.json).

### Early-party D

The original100×100/seed101 checkpoint runs six real own-turn transitions,
three repetitions. BEFORE sum-of-six median0.463079s [0.435424,0.508507];
FINAL0.334343s [0.330090,0.341557]. This is a sum of six turns, not a single turn.
All18 transitions match commands, command/event counts, wallets, work/remainder,
pass/stop/end-turn data, every persistent-state checkpoint and both RNGs.
Final full hash remains815ad8f0056267a5a76207747c1275864d3741cd885906b838f7134794c1fcfb.
[D raw](D_FINAL.json), [all18 semantic comparisons](D_FINAL_equivalence.json).
