# Radar Cross Section Test Program

A Python program for radar cross section (RCS), sensor detection, and high-speed thermal/aerodynamic simulation. Work in progress. Now with a tower-defense style mode.

These were programmed using Visual Studio Code, with the assistance of Claude Code, Copilot, and locally hosted agents.

## What it does
 --Import your own models or someone else's. 
 --test the aerodynamics using PyFR fluid simulation
![Star Citizen Aegis Reclaimer in wind tunnel](https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab/blob/main/zgu15s0%20-%20Imgur.png?raw=true)
 
 --scan with 2500, 5000, or 10000 simulated radar directions at various frequencies to test the Radar Cross Section from all directions.
 ![Radar Cross Section](https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab/blob/main/YJCxIkl%20-%20Imgur.png)
 --sketch features like ducts for engines, windows, edit wing profiles, simplify the model faces, and adjust symmetry.
 --design and export your own stealth (or non-stealth) surface coating, with textures, layer thickness, lots of exotic and weird materials and binding agents. see how they affect your radar signature.
 ![Skin customizer](https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab/blob/main/emE13AH%20-%20Imgur.jpg)
 --Import terrain and map data from coordinates, place defense systems and radar, plot a course for your aircraft, and test whether they can complete a mission and escape unharmed.
![Map and terrain import](https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab/blob/main/TQz9XQz%20-%20Imgur.png)
 --open source, run from the source code or download the compiled installer.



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
