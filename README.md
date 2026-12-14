# Radar Cross Section Test Program

A Python program for radar cross section (RCS), sensor detection, and high-speed thermal/aerodynamic simulation. Work in progress.

These were programmed using Visual Studio Code, with the assistance of Claude Code, Copilot, and locally hosted agents.

## What it does

- **Range & Scenarios:** Place objects, radar, sonar, receivers, and air defenses on a land, sea, or mixed range, and play back who detects what. Download real terrain using coordinates, modify existing terrain, or sculpt your own from scratch, and simulate animated rain, fog, or clouds.
- **3D Shapes & Materials:** Import CAD solids or meshes (STEP, IGES, STL, OBJ, 3MF, and others) or build shapes from scratch. Round edges, bend geometry, simplify or smooth meshes, merge similar faces by threshold, and apply layered materials or sculpted radar tiles to test deflection, absorption, and aerodynamics.
- **Virtual Radar Chamber:** Test a full model, bare geometry, or a single material tile on a virtual turntable. Map radar power and echo strength across the room, view radar shadows, and color the model by wave absorption. Models are scaled to a 1 m test volume and benchmarked against a full-size echo scale—from insects to cargo aircraft—to show what counts as effective stealth.
- **Flight Paths & Thermal Effects:** Move objects through the range on a fixed heading, speed, and climb, or along multi-leg line and spline routes with draggable handles and per-leg speed and altitude rules (above sea level, start height, or ground clearance). Track aerodynamic heating and skin expansion during high-speed flight to see when layers melt, bend, crack, or peel, and how the radar echo changes as they fail.

Results are estimates based on high-frequency methods, with calculation methods, missing data, and assumptions listed alongside the output. See the [User Guide](docs/USER_GUIDE.md) for feature details and [ROADMAP.md](ROADMAP.md) for unfinished work.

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
