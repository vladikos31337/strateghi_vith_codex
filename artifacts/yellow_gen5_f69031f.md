# GEN5: actual NEW factory, f69031f

18 samples:64/100/150 ×2/8 sides ×seeds202601/202602/202603. CURRENT rules2, district/close, actual default terrain/supply/upkeep settings. Frozen source remained unchanged. No Tk or player save I/O.

| Map | Sides | Median setup,ms | Min–max setup,ms | Median NEW factory,ms | Actual nearest foreign start-area distance |
|---|---|---|---|---|---|
|64×64|2|79.319|72.899–136.914|91.189|12–12|
|64×64|8|112.051|110.627–113.813|116.306|12–13|
|100×100|2|306.388|303.840–308.132|309.227|12–12|
|100×100|8|359.153|234.060–363.549|364.414|12–13|
|150×150|2|684.480|377.477–686.739|688.671|12–12|
|150×150|8|793.496|782.946–844.009|801.233|12–13|

Setup timing wraps the real BoardModel.setup once. NEW factory includes constructor and initial model/intel/statistics. Independent BFS/resource checks run afterward and have their own timing.
All18 trials passed: requested world dimensions, nonoverlapping4-cell starts, plain start-clear zones,2 nearby accessible mines per side, global mine density quota, symmetry, reachable mines/ruins and all passable terrain. Measured distances match the documented close bands.
This is a sampled generation benchmark on one machine; it is not FPS, a universal latency guarantee or a substitute for the earlier63-preset geometry matrix.
[Full metadata and per-trial results](yellow_gen5_f69031f.json)
