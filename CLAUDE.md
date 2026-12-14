# Radar Cross Section Test Program

Desktop program combining a layered-material calculator, a 3D shape editor and a radar/sonar scattering viewer. Code is in `rcsrange/` (engine) and `rcsrange/ui/` (window). `main.py` starts it, `pytest` tests it, `main.py check` tries every part, and `build.py` compiles it.

## Look things up locally first

Grep `docs/`, `data/` and `ROADMAP.md` before searching the web. Search online only if the answer is not there, then save what you find, with its source, so it is not looked up twice.

| Need | Look in |
|---|---|
| What is unfinished, missing data, and checks still to do | `ROADMAP.md` |
| Window controls not built yet, and rules for new ones | `UI.md` |
| List of every data table | `data/INDEX.md` |
| How the program works: equations, conventions, decisions | `docs/PROGRAM_NOTES.md` |
| What the tables contain, units, known data problems | `docs/DATA_NOTES.md` |
| Where to search, and searches that already failed | `docs/REFERENCES.md` |
| Material values | `data/materials/*.csv` |
| Radar and sonar types, range limits | `data/sensors/presets.csv` |
| Seawater test values | `data/seawater/reference_values.csv` |
| Where terrain may come from, and licenses | `data/terrain/sources.csv` |
| Papers, by topic or author | `docs/SOURCES.md`, `data/sources/citations.csv` |

Example: `grep -i "oak" -r data docs`

## Rules

- `ROADMAP.md` and `UI.md` list unfinished work only. Remove an item once it works and is tested.
- Never invent a material value. Mark it missing, or estimated with the method stated.
- Every value needs a source and a location in that source (page, table or figure).
- Check table values against the page image. Text extracted from PDFs scrambles columns.
- Do not copy code from Open RCS: it has no license. See `docs/PROGRAM_NOTES.md`.
- Run tests, checks and built programs through `quiet.py` (`python quiet.py -m pytest`), so no window takes the foreground.
- Our own GPU code is OpenCL, one code path for AMD and NVIDIA. CUDA or HIP only inside outside solvers (PyFR), chosen by the backend detector. See ROADMAP.md section 15.
- Follow the System Resource Guardrails in `AGENTS.md` for every test, check, build and GPU run. `quiet.py` and `.claude/run_tests.py` apply them through `.claude/guardrails.py`; pass them to subagents.
