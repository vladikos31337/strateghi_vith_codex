# Incremental raster content, unchanged camera

The existing visible-tile pool, batched Canvas updates, overview image and
minimap viewport mechanism remain. Camera/zoom geometry, coordinate rounding,
event order and gameplay state/RNG are unchanged. Steady navigation already
met the measured100ms heartbeat target; no pan/zoom rewrite was introduced.

The measured bottleneck was content invalidation: ten real legal tower builds
on a150×150/eight-side checkpoint triggered twenty full22500-cell raster scans.
Those scans occupied1.192s of1.756s action+draw time, despite only ten new
buildings. Rendering had not changed any rules or world data.

`WorldRaster` now compares actual old/new immutable `FactionView` inputs:
owner/terrain/visibility rows, power rows for the threats layer, known objects,
buildings, towers and supplied-set differences when that layer is enabled.
Equal shared rows or equal row values are skipped cheaply. Multiple intermediate
projections may have been consumed by a panel; the newest `dirty_cells` alone
is deliberately not treated as sufficient evidence.

Viewer/epoch/layer/size/palette changes require a full refresh. Raw mutable
`BoardModel` inputs also require a full refresh: an old live-board reference
cannot stand in for a snapshot of its arrays. The implementation never writes
to a view/model or consults hidden authoritative enemy data.

`build_count` remains the number of accepted content updates for compatibility;
`full_build_count` and `cell_updates` separately describe work. Ten local builds
now keep each raster's full count at1 and update22500→22510 pixels, instead of
scanning another225000 pixels per raster. Viewport PPM/PhotoImage behavior stays
the established implementation.

Four new real-data tests compare both full rows and fractional-camera PPM bytes
to a fresh full raster, covering skipped projections, raw in-place board changes,
viewer/layer/world-epoch privacy, supply reconnection and known threat changes.
The related41-test render/Fog/tower suite passed with real Tk enabled and no skips.

Measured ten-building action+draw median0.174706→0.066186s (2.64×); maximum
heartbeat0.158402→0.049661s. This short content diagnostic has31 intervals;
its p95 is descriptive. All ten actions, prices, final world/RNG/turn state and
full persistent hash`63c98567fe82178f243ef03bb023971c05e47b7a3120e6f797b20a38061f6d43`
match. Main+mini raster sync time fell1.192280→0.026562s. These are measurements
of one ordered diagnostic sequence, not a general FPS claim.

Steady BEFORE/AFTER navigation used the exact same saved checkpoint, four
sequences of600 frames/events, and a detached full typed oracle. All authority
checks passed. Hover created no images and rebuilt no raster/statistics/supply.
Operation heartbeat counts range309–1201 BEFORE and341–1201 AFTER. Actual source
hashes are recorded; LF normalization/publication later changes byte hashes
without changing the tested Python AST. Machine data and commands are in
`artifacts/optimization/RENDER_AFTER.md`.
