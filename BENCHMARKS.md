# Final backend measurements

Python: 3.12.10 (tags/v3.12.10:0cc8128, Apr  8 2025, 12:21:36) [MSC v.1943 64 bit (AMD64)]
OS: Windows-11-10.0.22631-SP0
CPU: Intel(R) Core(TM) i5-3330 CPU @ 3.00GHz (4 logical processors)
Tcl: 8.6.15; Tk: 8.6.15

Measured sequentially without GUI focus, graphic delays or other test processes.
AI includes planning, one accepted RNG commit, every shared-rule action/route, and end turn.
Save includes validation, cooperative chunked encoding, flush/fsync and atomic replacement;
load includes full validation. The encoder yields to preserve GUI responsiveness.
Synthetic setup is reported separately. Full past memory covers all cells for all eight factions;
current enemy powers remain hidden outside each faction's actual sight.

| Map | Generation min/median/max ms | AI plan/full-turn ms | Work / yields / commands | Save MiB | Atomic save / load ms |
|---|---:|---:|---:|---:|---:|
| 64×64 | 28.951/29.344/29.79 | 2084.36/2849.771 | 50000/1882/125 | 7.78 | 3501.753/1703.025 |
| 100×100 | 98.533/98.818/100.046 | 1822.13/2242.256 | 50000/1126/68 | 13.13 | 6043.708/2835.365 |
| 150×150 | 222.008/225.455/226.77 | 1578.768/1650.829 | 50000/390/49 | 26.36 | 12147.188/5896.434 |

All listed world/faction/queue/RNG/event/frozen-view/knowledge/object/statistics fields
roundtripped exactly. Troop and wallet accounting passed after each measured AI turn.
These are backend timings, not FPS or a guarantee for other hardware.
Actual window behavior, physical wheel/MMB, DPI and other window managers need manual checks.

Warm150×150 autosave with three validated existing slots: 12212.313ms, 0 full rereads, sequence4, exact state roundtrip.

Generation samples are retained from the earlier isolated pass of unchanged generator code;
AI turns and all save/load/autosave timings were measured again after the final encoder fix.
