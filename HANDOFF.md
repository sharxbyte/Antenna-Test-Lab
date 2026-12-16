# Handoff State

- **Active goal:** turn this copy of Open RCS and Aerodynamics SimLab into Antenna Test Lab, following `ROADMAP.md` in section order.
- **Repository:** `origin` is sharxbyte/Antenna-Test-Lab; `upstream` is the RCS program. Do not push antenna work to `upstream`.

## Done

- Branched from RCS `main` at cf5b507, without the old version tags (a pushed `v*` tag starts a release build).
- `ROADMAP.md` and `UI.md` rewritten for the antenna goals. No program code has changed yet.
- Test suite before any change: 13 passed. The tests in `tests/test_battle.py` go when the strike game goes (section 2).

## Next

- `ROADMAP.md` section 1, starting with the new identity. Do not install a build before that: it would replace the installed RCS program.

## Know before starting

- There is no `.venv` in this folder, and drive M: had about 1.5 GB free on 2026-12-16.
- `docs/` holds only `docs.7z`; the notes `CLAUDE.md` points to are inside it.
