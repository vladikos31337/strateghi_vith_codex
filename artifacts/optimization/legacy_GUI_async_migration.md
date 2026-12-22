# Legacy real-Tk I/O regression migration

All84 original test names and their order remain unchanged in
`test_neiroset_gui.py`. No test is deleted or skipped; existing callback/operation
timeouts and performance criteria are retained.

Ordinary save/load roundtrips now wait for actual written tickets and candidate
installation. Deliberate async tests keep using raw GUI handlers. The four old
whole-writer freeze assertions now check a cooperative capture barrier first,
then actual game activity during a blocked detached write: bot exploration,
human recruitment, Ready, display changes, camera/resize/hover and bookmarks.
Their complete serialized snapshot remains unchanged while the live world moves.
Old-generation writes cannot resume or save the replacement party. Mid-planner
manual saving retains the same live iterator, RNG and charged budget.

The full84-case real-Tk run took137.881s:83 passed, one failed, zero errors/skips.
The failure exposed a real product bug: standalone successful writes/Continue
did not enable the File/Continue entry. It was fixed with generation-safe UI
updates while keeping the private top-level menu blocked until Ready.
That complete failing case was rerun and passed in3.845s, with no errors/skips.
The strict menu assertion was retained. Both failure and retest are preserved;
this is not labelled a single clean84/84 run. The final project-wide GUI run is
still required after all optimization stages.

[Full raw run](legacy_GUI_async_run1.txt),
[full machine result](legacy_GUI_async_run1.json),
[retest raw](legacy_GUI_async_ring_retest1.txt),
[retest machine result](legacy_GUI_async_ring_retest1.json).
