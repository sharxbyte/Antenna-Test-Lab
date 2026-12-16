# Radar Cross Section Test Program

A Python program for radar cross section (RCS), sensor detection, and high-speed thermal/aerodynamic simulation. Work in progress.

These were programmed using Visual Studio Code, with the assistance of Claude Code, Copilot, and locally hosted agents.

## What it does

IT's a game. it's only a game.

## Run

**Without Python (Windows):** Download `RCSTestRange-<version>-setup.exe` from [Releases](https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab/releases) and run it (upgrading preserves saved projects), or download `-windows.zip` to extract and run without installing.

**From source (Python 3.12 on Windows):**

```bash
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

**Headless CLI mode:** Load a built-in sample range via **File > Open example**, or run saved projects directly from the terminal without opening the window:

```bash
python main.py simulate project.rcsproj --out results.csv
python main.py report project.rcsproj --out report.html
```

## License

Licensed under the GNU General Public License v3.0 (GPL-3.0). See [LICENSE](LICENSE).
