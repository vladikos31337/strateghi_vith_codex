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
| 64×64 | 31.308/31.308/31.308 | 1985.447/2721.254 | 50000/1862/126 | 7.75 | 1982.553/1842.46 |

All listed world/faction/queue/RNG/event/frozen-view/knowledge/object/statistics fields
roundtripped exactly. Troop and wallet accounting passed after each measured AI turn.
These are backend timings, not FPS or a guarantee for other hardware.
Actual window behavior, physical wheel/MMB, DPI and other window managers need manual checks.
