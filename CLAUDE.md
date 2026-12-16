# Antenna Test Lab

Desktop program to design antennas, test them in a virtual lab, find their range on a real map, and check them in the wind. Code is in `antennalab/` (engine) and `antennalab/ui/` (window). `main.py` starts it, `pytest` tests it, `main.py check` tries every part, and `build.py` compiles it.

## Look things up locally first

Grep `docs/`, `data/` and `ROADMAP.md` before searching the web. Search online only if the answer is not there, then save what you find, with its source, so it is not looked up twice.

| Need | Look in |
|---|---|
| What is unfinished, missing data, and checks still to do | `ROADMAP.md` |
| Window controls not built yet, and rules for new ones | `UI.md` |
| List of every data table | `data/INDEX.md` |
| US rules, methods, software licences, suppliers | `docs/RESEARCH.md` |
| How the program is used | `docs/USER_GUIDE.md` |
| Equations and conventions | The text at the top of each module |

## Rules

- Everything in the program serves antenna testing or broadcast. Nothing about aircraft, weapons or radar targets comes back from the program this was branched from.
- `ROADMAP.md` and `UI.md` list unfinished work only. Remove an item once it works and is tested.
- Never invent a material value. Mark it missing, or estimated with the method stated.
- Every value needs a source and a location in that source (page, table or figure). Check table values against the page image.
- Time dependence is e^{+jwt}; phasors are peak values; power is half Re(V I*). Angles: theta from straight up, phi from x.
- nec2++ solves one model at a time: call `nec.solve`, which holds the lock.
- Supplier keys never go in a project file or this repository.
- Articles in `Antenna designs to test/` are copyrighted: they stay local.
- Run tests, checks and built programs through `quiet.py` (`python quiet.py -m pytest`), so no window takes the foreground.
- Follow the System Resource Guardrails in `AGENTS.md`. `quiet.py` and `.claude/run_tests.py` apply them through `.claude/guardrails.py`.
