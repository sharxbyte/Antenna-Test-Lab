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

## 0.0.2 (2026-12-19)

- Everything of the user's list is built and tested except what ROADMAP.md section 0 still lists (QRZ login, checks of values written from memory, more bands, live measurement, area drawing, lawyer review, house interference later).
- Judgment calls made overnight without the user: `docs/DECISIONS.md` (23 of them). Go over them with the user.
- Tests for the new work: `tests/test_new_parts.py`. `main.py check` has a new `extras` step that proves a build carries the new data and tzdata.
- The CAD stays on OCCT and planegcs in Python (no Rust container): decision 1.
- `antenna notes.txt` is the user's own list: left out of git on purpose.
- Results 2026-12-19: full suite 55 passed; `main.py check` ok in every step (solver, solids, lab, links, rest, extras, window).
