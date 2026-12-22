# Separate Python-allocation lifecycle pair

This is explicitly64×64/eight sides, the CURRENT rich QA fixture, three repeated
load and detail/overview pan/hover cycles, tracemalloc stack depth10. The FINAL
run reuses the exact OLD saved checkpoint (matching SHA), on immutable code
77f1f2e81510bd269dfcbb113107e9ac87f9f4d3. No player saves or records were accessed.

Both runs pass all9 functional lifecycle checks. Previous GameState weakrefs are
zero after each explicit diagnostic GC; Tcl images remain6 at every cycle and
the final scene object counts plateau. Model/RNG-authoritative state is unchanged.
Explicit GC is outside responsiveness claims. This is separate from the actual
150×150/eight-side asynchronous I/O RSS/lifecycle pair owned by the I/O report.

| Source/cycle | Python traced current, bytes | Traced peak, bytes | RSS after diagnostic GC, bytes |
| --- | ---: | ---: | ---: |
| OLD1 |29,017,330|79,394,074|305,455,104|
| OLD2 |29,567,717|107,969,790|322,039,808|
| OLD3 |29,587,311|107,991,641|316,981,248|
| FINAL1 |28,712,117|79,278,778|302,100,480|
| FINAL2 |29,560,192|107,875,219|321,904,640|
| FINAL3 |29,586,752|108,011,126|318,423,040|

Traced-current/peak samples are taken at cycle end before the explicit GC;
the weakref and OS RSS values above refer to its subsequent diagnostic GC.
Both sources show essentially the same29.6MB traced-current plateau. This
does **not** establish a material Python memory reduction. No unbounded growth
or old-model retention was observed in this finite sample. RSS includes the
tracer, input checkpoint, current state, Tcl/image buffers and allocator retention;
it is not equivalent to tracemalloc and is not normal bare-game RAM.

The tracer makes these runs several minutes long. That duration is instrumentation
overhead and is not reported as game load speed, frame time or FPS. Source/data
hashes, top allocation differences and detailed scene counts remain in the raw
reports. No GC thresholds, game limits, history or intelligence data were changed.

[OLD raw](PYTRACE_OLD64_FINAL.json), [FINAL raw](PYTRACE_FINAL64.json),
[paired scope/check/summary receipt](PYTRACE_FINAL_pair.json).

```powershell
python -u tools/optimization_routes.py --source-root .local/optimization_baseline_a6954e5 --mode memory --size 64 --fixture rich --memory-cycles 3 --tracemalloc --repeats 1 --output .local/optimization/PYTRACE_OLD64_FINAL.json
python -u tools/optimization_routes.py --source-root .local/optimization_final_77f1f2e81510 --mode memory --size 64 --fixture rich --checkpoint .local/optimization/PYTRACE_OLD64_FINAL.fixture.json --memory-cycles 3 --tracemalloc --repeats 1 --output .local/optimization/PYTRACE_FINAL64.json
```
