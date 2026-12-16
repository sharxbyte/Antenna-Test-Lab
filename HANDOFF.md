# Handoff State

- **Active Goal:** Finish `ROADMAP.md` section 0 (what is left from the 0.1.7.5 requests).

## Done (uncommitted)
- `rcsrange/crash.py` (drop physics), `rcsrange/battle.py` (time-ordered pass, outcome, summary, route fitting), `simulate.fit/_battle/_silence`.
- New `Item` fields: side, objectives, tagger. Controls: range tab, Objects, "Tag game". Timeline markers, key, readout, map drawing.
- `defence.py` loaders tolerate the stripped CSV columns (game defaults, marked as estimates).
- `tests/test_battle.py` (8 pass). `tests/` is otherwise deleted in the working tree on purpose (user): do not restore it.
- `python quiet.py main.py check` passes.

- Jets: `Chase` aircraft in `battle.resolve`, built from air strips in `simulate._battle`; strip answers rebuilt in `_strip_answers`. Ring states: Detected yellow, Hit orange, Shut down red (`defence.STATES`, `range_tab.RING`, theme keys seen/hit/shutdown).
- Marker count control added (Item.markers). 10 tests pass in tests/test_battle.py.

## Next
- Roadmap items listed in ROADMAP.md section 0; then commit, build and release (no full pytest possible while tests/ is deleted: ask).
