# Optimized persistence backend

Implemented on top of rules2 / generator5 / save2. Save versions1 and2 and
the previous supported rules/generator versions still read through the same
domain decoder. No map, economy, AI budget or combat rule changes are made.
The limits remain64MiB,100000 events, tagged data depth32 and presentation depth16.

## Encoding and preflight

`dumps_game`, `save_game` and `AutoSaveManager.save` keep their existing public
parameters/results. Encoding uses the C JSON encoder for physical record
subtrees, with Python framing at large map/sequence boundaries and periodic
real GIL handoffs. The compact UTF-8 bytes of the old core fields are unchanged;
numeric/string IDs, tuple/list/set/frozenset tags and frozen event views remain.

Final batching groups128 adjacent intel cell records with the known bounded
building/ruin/pillage object schema. Unknown preserved legacy object sections
use the previous cooperative Python iterator instead of a potentially large C
call. Long faction names are shortened only in catalog hints, with an ellipsis;
the actual saved faction name and its supported length are unchanged.

An optional small root `metadata` header precedes the large world. Older readers
already ignore unknown root fields, so no save/rules version is silently
upgraded. The independent classic-wire regression removes only this one textual
header before comparing all original core bytes. Metadata has its own assertions.

The writer still calls `_decode_document` before touching a target. Every base
and domain validation remains: grids, IDs, settings, starts, ownership/power,
armies/identities/receipts, factions/phase/turns, both RNGs, events/event-time
views, orders, groups, rally/logistics, world, intel, statistics and scenarios.

One codec roundtrip is redundant for canonical built-in intelligence data:
`unpack(pack(value))` has the same typed structure as `value`. During the full
packing pass the writer records whether that equivalence applies. Only then
the NEW temporary preflight GameState may read the original intel subtree.
`validate_intel` still walks and validates every record. It is read-only; the
temporary state/board owns all economy binding/normalization and derived caches.
Noncanonical MappingProxy/container subclasses take the original full unpacking
path. Load paths never pass borrowed data. This is not a trusted-state flag or
an omission of schema checks. Full packing still checks unsupported types,
finite values, keys and depth. The public synchronous writer never mutates its
source model or warms its live caches.

The GUI must first detach a consistent snapshot; this preflight reuse does not
permit a worker to read an independently changing live game.

## Reading and cancellation

`loads_game(text, *, cancelled=None)` and `load_game(path, *, cancelled=None)`
accept an optional zero-argument predicate. If it returns true at a safe
read/parse/decode boundary, `concurrent.futures.CancelledError` propagates.
No live model or Tk object is modified. A successful load still completely
validates its newly reconstructed candidate before returning.

The existing nested, thread-safe acyclic JSON GC guard now also surrounds
parsing/validation and disposal of the temporary packed document. Baseline
profiling measured worker generation2 scans over one second. The previous
global GC setting is restored on success, malformed input and cancellation;
thresholds are not changed and no forced GUI collection is introduced.

## Catalog and autosave selection

`save_metadata(path, *, cancelled=None)` returns display hints:
`map_size`, `factions` (`id/name/controller`), `faction_count`, `human_count`,
`bot_count`, `turn_number`, `round_number`, `rules_version`, `generator_version`,
`save_version`, `autosave_sequence`, `path`, UTC `date`, `mtime_ns`,
`metadata_only=True`.

The new header normally requires a bounded16KiB read. Legacy/reordered JSON
without that header is parsed without restoring a GameState. A maximum64-entry
stat-keyed cache stores only small copied hints. A catalog hint is never proof
that the full game is valid; selected files always use `load_game`.

`AutoSaveManager.load_latest(*, cancelled=None)` recognizes only the exact
first-field sequence prefix written by the established autosave writer. It
ranks known prefixes and fully validates the newest candidate, falling back
past corrupt newer files. Unknown/reordered prefixes are fully loaded to find
their real sequence. A detected file-replacement race falls back to the original
full-ring method. It never uses an unchecked header as successful validation.

Cold rotation keeps the original `_valid` checks for all prior slots, so a
corrupt slot is preferred over overwriting a good older slot and the next
sequence is based on actual validated history. Warm validated-stat cache reuse
remains. Atomic temporary-file/flush/fsync/replace and previous-file preservation
on errors are unchanged. GUI worker ordering and bounded tasks are handled by
the separate I/O coordinator.

## Evidence

The first related model-only run passed50/50 tests, including malformed inputs,
atomic replacement, all supported sizes, RNG/turn invariants, old versions,
snapshot detachment and the new borrow/fallback/metadata/cancellation checks.
`artifacts/optimization/backend_tests_20261222.txt` records that run. It is not
a substitute for final full-system/Tk checks or complete I/O performance results.

Separate same-document diagnosis (`artifacts/optimization/codec_20261222.json`)
measured three calls per encoder: Python encoder median9.682s, record C fragments
4.080s, whole-document C0.907s. All nine outputs have identical UTF-8 bytes.
Whole-document C blocks Tk for0.914s; record fragments keep the maximum gap0.025s.
These are encoder-only measurements with a real empty Tk window. The final
batch measurement below follows this first diagnosis; end-to-end rich game I/O
measurements remain separate.

Final batch diagnosis (`artifacts/optimization/codec_batch_20261222.json`) reuses
the exact same wire SHA and byte count: median2.912s, range2.912–2.945s, maximum
Tk gap0.044s over three encodes. This is3.32 times faster than the original
9.682s encoder median. All emitted bytes still match. Related backend checks
now pass52/52, including opaque legacy objects and long valid faction names:
`artifacts/optimization/backend_batch_tests_20261222.txt`. These isolated encoder
numbers are not claimed as the whole game's save/load speedup.

## Final canonical packing and constructor preparation

Canonical intel packing preserves original dictionary/item order while reusing
per-document packed coordinate keys, a maximum64 typed scalar pairs, and only
the packed empty-object template. Every cell gets its own packed record/items
container. No live mutable record/container is interned; caches do not cross
games. Noncanonical/opaque/deep data still uses the generic packer at the exact
old semantic depths (entry1, cells2, record/key3, objects4). Finite/type/depth
checks and full domain validation are retained.

The temporary decoder constructor uses the existing `defer_economy=True` option:
its first default economy binding was discarded immediately when saved
extensions replaced those defaults. The final validated binding remains.
`tools/optimization_decoder_check.py` loads the actual historical a6954e5
persistence module under a strategy alias and compared17 legacy/capital/spy/
real incoming-turn-prefix cases; acceptance and all persistent fields matched.
The relative model/domain APIs are shared current code, explicitly stated in
the machine report. Related backend checks now pass55/55 (no skips):
`artifacts/optimization/backend_fastpack_tests_20261222.txt`.

Final ONE150×150/eight-side manual-save smoke: total10.072s; gameplay mutation
barrier2.809s; actual capture CPU1.508s/225 slices; worker finalize0.478s;
preflight2.402s; encoder3.022s; pack/other1.109s; disk0.183s. Operation heartbeat
p950.077s/max0.212s/N465. Full world/file/RNG/camera proof passed; callbacks0.
These are a single smoke, not a series median. Source/phase/memory receipt:
`artifacts/optimization/backend_final_smoke_receipt.json`; full trace:
`artifacts/optimization/io_fastpack_manual_AFTER150_v3.json`.
