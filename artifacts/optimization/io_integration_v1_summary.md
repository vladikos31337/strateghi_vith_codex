# I/O integration: focused checks and entry-path smoke

2026-12-22. This is the first integrated candidate, before the final large-map
AFTER measurements. No 150×150 responsiveness or memory claim follows from it.

Production uses cooperative `io_snapshot` capture, one bounded ordered writer
per application, bounded reading, and a session adapter. After detachment the
writer receives no live mutable model. Capture parks and resumes the same live
PlanningPass; write completion never starts a replacement actor. Accepted jobs
drain before close without blocking Tk. Old completion has a separate visible
outcome and does not own another load/capture indicator.

Backend and rendering settings are separate from game rules. Every selected
file is fully validated before installation. Catalog metadata does not authorize
installing a state. The original synchronous snapshot helper remains an oracle.

## Focused functional checks

- Four model/service tests pass (0.135 s): complete snapshot/original oracle,
  nested isolation, actual source mutation during a held detached write, finite
  capacity, FIFO order and draining every accepted request on close.
- Two real Tk integration tests pass: recruit while the writer is held after
  capture; the file keeps the former gold/troop count. An older save completion
  cannot overwrite an active load's progress and remains visibly acknowledged.
- The combined two new and fourteen existing menu tests pass, 16/16 in 14.826 s.
  Existing checks still cover income, AI remaining budget/accepted cursor,
  fixed-N routes, old four-human saves, Ready before private rendering, corrupt
  load fallback, pause/cancel and fullscreen. Async tests await the actual
  writer/reader service, not an obsolete synchronous callback or timer field.

## All twelve entry paths: 64×64 / two sides

One measured same-process sample after a separate initial sample per path.
Real Tk, window 1100×760, actual canonical rich fixture, only temporary saves.
Timings include final write acknowledgement or validated candidate installation
and first real draw, not just queue submission. Threshold remains max gap 0.5 s.

| Path | Full operation, s | Max Tk gap, s |
| --- | ---: | ---: |
| Ctrl+S | 1.387 | 0.138 |
| File save | 1.382 | 0.142 |
| Pause save | 1.271 | 0.141 |
| Autosave | 1.368 | 0.185 |
| App load_path | 1.016 | 0.094 |
| File load | 1.080 | 0.157 |
| Ctrl+O | 1.038 | 0.111 |
| Main Continue | 1.162 | 0.190 |
| Catalog | 0.131 | 0.075 |
| Legacy load | 1.084 | 0.140 |
| Legacy Continue | 1.028 | 0.110 |
| Unchanged sync snapshot oracle | 0.116 | 0.120 |

All twelve functional and responsiveness checks pass; callback/shutdown errors
zero. The small manual-save total remains approximately its old duration, while
the whole operation no longer runs inside one Tk callback. There is only one
measured sample here, not a robust operation-time percentile or large-map proof.

[Raw machine results](io_entrypoints_AFTER_smoke64_v1.json). Compare the historical
[BEFORE entry smoke](io_entrypoints_BEFORE_smoke64.json). Rich 150×150 AFTER,
separate old-state-release lifecycle, memory and full-suite regressions remain
pending. Physical mouse/touchpad/DPI/audio/other platforms are not checked.
