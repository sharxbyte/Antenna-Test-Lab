# Antenna Test Lab

Design an antenna, test it in a virtual lab, put it on a real map to see how far it reaches, and check that it survives the wind. For anyone who works with wireless transmission. Work in progress: this is an early alpha.

These were programmed using Visual Studio Code, with the assistance of Claude Code.

How to use it: [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

## Run

**Without Python (Windows):** download `AntennaTestLab-<version>-setup.exe` from [Releases](https://github.com/sharxbyte/Antenna-Test-Lab/releases) and run it, or download `-windows.zip` to extract and run without installing.

**From source (Python 3.12 on Windows):**

```bash
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

## License

Licensed under the GNU General Public License v3.0 (GPL-3.0). See [LICENSE](LICENSE). Branched from [Open RCS and Aerodynamics SimLab](https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab).
