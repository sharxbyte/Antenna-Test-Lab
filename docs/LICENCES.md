# Licences of what the program uses (checked 2026-12-19)

Every part is free and open source, with no fee for any use, commercial use included. The licence texts are collected into the build by `build.py` from each package, with the ones a package leaves out kept in `third-party-licenses/`.

| Part | Licence | What it means for selling the program |
|---|---|---|
| PyNEC (nec2++) | GPL-3.0-only | The program as a whole must be GPL-3.0. It may be sold, but its source must go with it or be offered, and buyers may share it |
| PySide6, shiboken6 (Qt) | LGPL-3.0 (or GPL) | Used under the LGPL as separate libraries; users must be able to replace them |
| planegcs (FreeCAD's sketch solver) | LGPL-2.1-or-later | As above |
| cadquery-ocp (Open CASCADE) | Apache-2.0 wrapper; OCCT itself LGPL-2.1 with exception | Allowed; keep the notices |
| VTK | BSD-3-Clause | Allowed; keep the notice |
| NumPy | BSD-3-Clause and others listed in its wheel | Allowed; keep the notices |
| SciPy | BSD-3-Clause | Allowed; keep the notice |
| tifffile, imagecodecs | BSD-3-Clause | Allowed; keep the notices |
| tzdata | Apache-2.0 | Allowed; keep the notice |
| keyring, jaraco.classes, jaraco.functools, jaraco.context, more-itertools | MIT | Allowed; keep the notices |
| pywin32-ctypes | BSD-3-Clause | Allowed; keep the notice |

## Data

| Data | Terms |
|---|---|
| Natural Earth coastlines (`data/world/`) | Public domain; credited anyway |
| OpenStreetMap structures and land use, fetched when the user asks | ODbL 1.0: the credit "© OpenStreetMap contributors" is shown wherever they are used |
| QRZ.com callsign records, looked up with the user's own QRZ login | QRZ's terms of service for its XML data; read them before selling. The program keeps only call, grid and place in a project |
| Copernicus terrain, ESA WorldCover, NOAA SWPC, Open-Meteo | Fetched when the user asks; terms in `data/terrain/sources.csv` and `data/weather/sources.csv` |
| US rules (eCFR, FCC) | US government works, public domain |

## Things to settle before selling

- The program's own disclaimer (`antennalab/legal.py`) repeats the GPL's no-warranty terms and adds safety advice. The GPL allows no further restrictions, so the "hold harmless" wording is an understanding asked of the user, not a licence condition. Have a lawyer read it for the places it will be sold.
- Online services (Overpass, Open-Meteo, Copernicus, NOAA) have their own use limits; heavy commercial use may need their permission or a paid plan. The program fetches only when the user presses a button.
