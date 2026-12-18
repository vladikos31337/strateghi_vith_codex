# Final backend measurements

Python: 3.12.10 (tags/v3.12.10:0cc8128, Apr  8 2025, 12:21:36) [MSC v.1943 64 bit (AMD64)]
OS: Windows-11-10.0.22631-SP0
CPU: Intel(R) Core(TM) i5-3330 CPU @ 3.00GHz (4 logical processors)
Tcl: 8.6.15; Tk: 8.6.15

Measured sequentially without GUI focus, graphic delays or other test processes.
AI includes planning, one accepted RNG commit, every shared-rule action/route, and end turn.
Save includes validation, encoding, flush/fsync and atomic replacement; load includes full validation.
Synthetic setup is reported separately. Full past memory covers all cells for all eight factions;
current enemy powers remain hidden outside each faction's actual sight.

| Map | Generation min/median/max ms | AI plan/full-turn ms | Work / yields / commands | Save MiB | Atomic save / load ms |
|---|---:|---:|---:|---:|---:|
| 64×64 | 28.951/29.344/29.79 | 2025.366/2751.503 | 50000/1882/125 | 7.78 | 1958.633/1699.194 |
| 100×100 | 98.533/98.818/100.046 | 1733.269/2129.595 | 50000/1126/68 | 13.13 | 3369.247/2986.793 |
| 150×150 | 222.008/225.455/226.77 | 1558.071/1627.579 | 50000/390/49 | 26.36 | 7373.548/5934.396 |

All listed world/faction/queue/RNG/event/frozen-view/knowledge/object/statistics fields
roundtripped exactly. Troop and wallet accounting passed after each measured AI turn.
These are backend timings, not FPS or a guarantee for other hardware.
Actual window behavior, physical wheel/MMB, DPI and other window managers need manual checks.
