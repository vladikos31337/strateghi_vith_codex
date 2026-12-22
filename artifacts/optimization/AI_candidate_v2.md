# AI candidate v2: scoped normalization, exact behavior retained

This continues [the verified v1](AI_candidate_v1.md); neither rules/balance nor
work budgets, fronts, attention, donors, ordinary actions or RNG changed.

The v1 diagnostic profile still showed184449 compact normalization calls.
Its quoted38.993s cumulative duration has the interleaved polling-thread caveat
described in [PROFILE_BINARY_NOTE.json](PROFILE_BINARY_NOTE.json). It is not a
clean caller graph or an operation-speed result.

The new pure-value memo retains complete typed physical cohorts, including lot
IDs/offsets/count/type/XP/shot/charge/recruit origin. The original strict
normalizer handles every miss and all noncanonical containers or extra fields.
Cached outputs are immutable rows; hits reconstruct independent mutable dicts
and lists, so caller changes cannot poison future results.

Storage is bounded by both1024 entries and8192 retained input+output cohorts.
Larger entries bypass storage and are computed normally. These are cache limits,
not limits on the game, army size, actions, map or save format.

Each authorized planning state owns its memo. A ContextVar activates it only
while advancing **one** YELLOW generator step, and resets before every yield
back to Tk, including exceptions and close. Live UI calls and workers therefore
keep the original uncached path. Actor/knowledge/settings reset clears old data.
No manager is held across `yield from` into the event loop.

## First measured exact turn

Same late64/202 checkpoint and golden trace:

| First unprofiled sample | First plan | First real action of plan | Whole own turn |
| --- | ---: | ---: | ---: |
| V1 |34.613s|34.626s|34.732s|
| V2 |30.095s|30.107s|30.244s|

V2's first sample is about13% faster than v1's first sample. The earlier
December21 baseline was79.449s for the whole turn; paired repeated cold/warm
measurements under the current environment are still pending. These single
samples are not the final speed-up estimate. No FPS is claimed.

All authoritative initial/final persistent hashes, AI/world RNG, command data,
per-command outcomes, cursor/work-yield hashes, spent/remaining and stop reason
match the original exactly. Same55 commands,1664 work checkpoints,50000 spent,
0 remaining, `work_limit`. Maximum headless generator slice0.252s is **not**
a real-Tk heartbeat measurement.

## Verification actually run

122/122 combined AI, physical armies, queue validation and mixed-combat tests
pass in13.156s, with GUI enabled and **zero** failures/errors/skips. This includes
22 dependency/normalization tests. Whole plans match cold, prewarmed, disabled
and heavily evicted caches at work limits9,120 and50000, including every work
yield, command, memory and RNG. Disabled mode also uses the original uncached
army reader. Invalid typed aliases, extra fields, overlaps, independent output
mutation, both cache bounds and context cleanup are covered.

Data: [turn timing](A_after_candidate_2.json),
[complete equality proof](AI_candidate_v2_equivalence.json),
[combined tests](AI_focused_tests_v2.json), [raw log](AI_focused_tests_v2.txt).
The isolated input source is `.local/optimization_ai_candidate_v2`; its exact
file hashes are recorded. No player saves are read or published.

Pending: paired final measurements, clean single-thread profiles, real-Tk
exact-A timing, memory/lifecycle and the final full-project suite.
