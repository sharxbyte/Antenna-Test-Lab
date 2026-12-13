# Radar Cross Section Test Program

A Python program for radar cross section (RCS) testing. Work in progress.

These were programmed using Visual Studio Code, with the assistance of Claude Code.

## What it does

- Place objects, radar, sonar and receivers on a land, sea or mixed range, and play back who detects what. Download real terrain up to 1,224 km across while other work runs.
- Add air defences, fly documented missions past them in rain, fog or cloud, and see in coloured rings when the aircraft is detected within their reach. Shots leave after the published reaction time and fly at the published speed, so an aircraft detected too late escapes. Sensors, defences, shots and the weather are animated.
- Import a CAD solid or mesh (STEP, IGES, STL, OBJ, 3MF and others), or build a shape. Round its edges, bend it, and cover it with textured layers of real materials.
- Make a heavy mesh light and watertight, by itself or with a threshold and a live preview, while its shape stays the same.
- Sketch on the surface, put faces into groups, and mark them as a window, an intake, an exhaust or an intake cover.
- Merge, extrude or delete faces; deleted areas are closed with the fewest triangles. Draw a seam to divide faces into two flat sections, with a sharp crease or a round fillet between them. Selections stay on the model while the view turns.
- See how much each layer reduces the echo, and how much comes from its material or its geometry.
- See the echo against angle and frequency, where on the model it comes from, and how warm the layers get.
- See the echo in every direction as a 3D graph, with the directions above a limit marked, and as a heat map on the ground or seabed.
- Test see-through shells, such as a cardboard drone, with or without parts inside.
- Cut windows and intake/exhaust openings into a model, with or without a grid over the intake.
- Sculpt a layer's tile in a live preview and apply the whole stack to the model only when you choose.
- Test a model, its bare geometry, or a single material tile on a turntable in a virtual radar chamber. Map the power of the radar and of the echo across the room, see where the model's shadow falls, and colour the model by how much of the wave its layers absorb. Each model is fitted to the 1 m test volume, and its full-size echo is placed on a scale of published echoes, from insects to cargo aircraft, that shows what counts as effective stealth.
- Search for layers that reflect least, start from published absorber patterns, and compare measured data with the calculation.
- Put a wing section or a whole model, aircraft, car or any other shape, in a wind tunnel from still air up to Mach 6.7. See lift, drag, pressure and shock waves, with the airflow lines animated, and the static stability about a centre of gravity taken from the model's volume or typed. A faceted mesh made for printing can be smoothed for the airflow only. Aircraft geometry stays static; the program does not calculate engine thrust.
- Move an object through the Test Range at a set course, speed and climb, or along a route of line and spline legs with draggable handles. Each leg has its own speed and holds its height above sea level, above the start, or as a clearance over the ground. After the last waypoint it carries on along the route's last direction.
- See how fast flight warms and stretches the skin, when a layer melts, bends, cracks or peels, and how the echo changes with it.

The [user guide](docs/USER_GUIDE.md) explains each part. Results are estimates from high-frequency methods. Methods, missing data and assumptions are listed beside them. [ROADMAP.md](ROADMAP.md) lists what is not finished.

## Run

**Without Python:** download `RCSTestRange-<version>-setup.exe` from [Releases](https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab/releases) and run it. A newer setup replaces the installed version in the same folder; projects you saved are kept. The `-windows.zip` holds the same program to unzip and run without installing.

**From source**, with Python 3.12 on Windows:

```
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

Optional, and used by default once built: the compiled drawing module in `native/` (Rust). With [Rust](https://rustup.rs) installed,

```
.venv\Scripts\python -m pip install maturin
.venv\Scripts\python -m maturin develop --release -m native/Cargo.toml
```

Without it the same shapes are built with numpy. **View > Compiled drawing (Rust)** switches between the two.

**File > Open example** loads a small made-up range. Saved projects also run without the window:

```
python main.py simulate project.rcsproj --out results.csv
python main.py report project.rcsproj --out report.html
```

## Test and build

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python quiet.py -m pytest
.venv\Scripts\python build.py
```

`quiet.py` runs the tests on a hidden desktop, so their windows stay out of the way.

The build needs the Visual Studio C++ Build Tools and Rust. It puts the program in `dist\RCSTestRange`. Releases are built on GitHub: pushing a tag `v<version>` that matches `VERSION` in `build.py` runs [.github/workflows/release.yml](.github/workflows/release.yml), which builds, self-checks, makes the installer and zips, and publishes them.

## License

Licensed under the GNU General Public License v3.0 (GPL-3.0). See [LICENSE](LICENSE).
