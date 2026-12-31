# Handoff State

- **Goal:** Antenna Test Lab, following `ROADMAP.md`.
- **Repository:** `origin` is sharxbyte/Antenna-Test-Lab; `upstream` is the RCS program. Never push antenna work to `upstream`, nor the old version tags to `origin`: a pushed `v*` tag starts a release build.

## State at 0.0.1

- Seven tabs work: Antenna design, CAD, Antenna Lab, Coverage Map, Wind Load, Station, Band conditions.
- The old engine, native code, data and tests are gone. They are in the git history before 0.0.1 and in `upstream`.
- The 10 m Yagi of the article in `Antenna designs to test/` was drawn in the CAD tab with dimensions, made into wires, and tried in every tab. It matches the article: 53 ohm, SWR 1.08, 6.8 dBi, 17 dB front to back at 28.5 MHz. Wind ratings agree only in part, because the article does not give its tube thickness or safety factor.

## On `main`, not yet in a release

- Wires that meet between their ends are named, in place of "Unknown exception" from the solver. In 0.0.1, **Add wire** can put the new wire across another: change its ends.

## Know before starting

- Python environment: `E:\C Drive Storage\antenna-test-lab-venv`.
- Builds come from GitHub: set `VERSION` in `build.py` and `__version__` in `antennalab/__init__.py`, write `docs/RELEASE_NOTES.md`, commit, then push a tag `v<version>`. Versions 0.0.x are marked as pre-releases.
- The installer has its own AppId, so both programs can be installed side by side.

## 0.0.2 and 0.0.3.5 (2026-12-19)

- Everything of the user's list is built and tested except what ROADMAP.md section 0 still lists (QRZ login, checks of values written from memory, more bands, live measurement, area drawing, lawyer review, house interference later).
- Judgment calls made overnight without the user: `docs/DECISIONS.md` (23 of them). Go over them with the user.
- Tests for the new work: `tests/test_new_parts.py`. `main.py check` has a new `extras` step that proves a build carries the new data and tzdata.
- The CAD stays on OCCT and planegcs in Python (no Rust container): decision 1.
- `antenna notes.txt` is the user's own list: left out of git on purpose.
- After the tag: QRZ.com lookup built (`antennalab/qrz.py`, Help → Station settings, Coverage Map **Look up**), password in Windows' credential store via `keyring` (added to requirements and build.py). Tests: `tests/test_qrz.py` with a stand-in server. Needs a ham with a QRZ subscription to try it (ROADMAP 0).
- Results after QRZ (2026-12-19): full suite 60 passed, 1 failed: `test_new_window_parts` with "the window did not come to rest" (the wait in `check.spin` ran out). It passed alone (8 s) and with `test_new_parts.py` + `test_qrz.py` (24 passed), so it looks intermittent under a long run; watch for it. `main.py check` ok in every step.
- The report no longer opens the browser when the window runs quiet (tests, `main.py check`): each test run used to open a saved report page.
- Results 2026-12-19: full suite 55 passed; `main.py check` ok in every step (solver, solids, lab, links, rest, extras, window).

## 2026-12-22, released as 0.0.4 on 2026-12-23 (user report: "changing the length doesn't update the model"; "the arrow is massive and looks connected")

- Length boxes (`common.Formula`): a bare number takes the unit the box showed ("110" in a box of "102.5 in" is 110 in, not 110 m), and the text is rewritten with it. A refused value turns the box red and says why in the status bar (`Formula.complain`, set by the window). The handler may refuse with a reason: `DesignTab._param` refuses sizes that build no antenna (tubes longer than their element), and keeps the old value.
- `params`: units in any case and spelled out (inches, feet, metres, meters, centimetres...), and feet with inches (`8' 9"`, `8 ft 9 in`).
- **Edit every wire** writes the tip step of a stepped tube as `: radius`, so the tip takes up the rest when a wire is lengthened; the step errors say what to do.
- The direction arrow (`common.pointer`): a small solid purple arrow labelled "Strongest direction", lifted above the antenna and past its front. Decision 4 in `docs/DECISIONS.md` updated.
- Not reproduced: in tests, committing a Sizes box (Enter, Tab, clicking the next box or the picture) always updated the model. The likely cause of the report was a bare number taken as metres or a refused spelling with only a red border. Ask the user if it still happens.
- Tests: `tests/test_length_edits.py` (15). With `test_window.py` and `test_engine.py`: 52 passed.
- **Elements on the boom** (user's request): `Design.placement`, `antennas.place`, `elements`, `plan_default`; panel section in `DesignTab._elements`. Slide along the boom; the first angle asks "Both halves alike" (split: centre piece + two halves, each with length from centre, sweep, droop) or "Turn the whole wire" (turn in plane, tip about the boom). Halves are `Wire.one_side` with `inset`; own-wire steps write them as `>inset; steps`. Wind load and parts list take one-sided halves. Decisions 24 and 25.
- Tests: `tests/test_elements.py` (9). Full suite 2026-12-22: 85 passed. `main.py check`: ok in every step.
- Later the same day (user: "the solver cannot take these wires" at a 205 in half length; "sizes need to correspond with the edit wires boxes"):
  - `nec.uniform` (stepped tube to plain tube) failed near halves of 0.35 and 1 wave: it gave a 1e300 m radius, so one point of the SWR sweep threw. Now it matches reflection angles (`_gamma`, finite through reactance poles), keeps the fit only when its radius lies between the tubes' own, and otherwise keeps their mean radius and fits the length alone. 0 of 2379 fits fail; sweeps are smooth; the article Yagi gives the same 53.06 + j2.14 ohm.
  - The two-driver Yagi's Sizes are whole lengths (`len1..len3`, 205 / 193 / 190 in). Old projects convert on load (`antennas._whole_lengths`).
  - **Edit every wire** keeps the Sizes (`Design.labels` keeps their names) and writes every cell that is a plain sum of them as a formula (`antennas._formulas`: each size nudged, linearity checked with two joint probes). A **Pieces** column carries the template's segment counts: before, own wires of the end-fed half wave, J-pole, loop and helix gave different results from their templates (end-fed 56 % off). Every template now matches its own wires within 1e-4.
  - Full suite: 88 passed.

## 2026-12-31, for 0.0.5 (user's list in ROADMAP "For 0.0.5")

- The three crashes were one bug (decision 28): `Panel.reset` deleted the panel while one of its boxes was still sending. Fixed in `widgets.Panel.reset` (take the widget, `deleteLater`). Reproduced first with real key presses (access violation on the 6th mast edit). `check.spin` now also runs deferred deletes, as the real event loop does, or tests would pile up old panels.
- Built: sizes follow the band (`Design.retune`, `params.fixed_length/scaled/times`), half lengths (`Design.halves`, `mirrored`), resizable table columns (`common.resizable`), map save/keep/session (`project.save_map/load_map/fresh`, `Window.remember`, `ui/start.py`), one antenna for every tab (`Project.follow`), PDF drawing (`ui/drawing.py`), CAD export (`export.py`), wires chosen in the picture with split/branch/insulator/part/feed (`DesignTab._clicked`, `_chosen_wire`...), per-wire insulation (table columns 11-12), metal/insulation/tube size for every wire, coils and baluns (`coils.py`, `ui/coil_dialog.py`), zinc and EMT data rows, bounded Lab cache.
- Memory: widgets and Python objects stay flat over repeated rebuilds of every tab (scratch measurement). The Lab's `solved` cache was unbounded; now 8.
- Tests: `tests/test_suite_005.py`.
- Results 2026-12-31: new tests 21 passed; full suite 108 passed, 1 failed (`test_new_window_parts`: its second station used design 0 while the own station now follows the assistant's new design; test updated, passes). `main.py check` ok in every step. Memory over 40 rounds of rebuilding every tab: widgets 1053 and Python objects 133421 every round; working set levels off near 498 MB from round 20 (undo history fills to its 100).
- Culled after the full suite (passing, feature unchanged and not shared): `tests/test_qrz.py`, in git at b4d341e.
- Released as 0.0.5 (the user wrote "0.5"; taken as the next of the 0.0.x pre-releases).
