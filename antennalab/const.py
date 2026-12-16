import os
import sys
from pathlib import Path

C0 = 299_792_458.0
MU0 = 1.25663706212e-6
ETA0 = 376.730313668
EPS0 = 8.8541878128e-12
KB = 1.380649e-23
T0 = 290.0
SIGMA_SB = 5.670374419e-8
EARTH_R = 6_371_000.0
EARTH_R_EFF = EARTH_R * 4.0 / 3.0   # normal refraction



def data_dir() -> Path:
    """Folder holding the CSV tables, both in source form and when compiled."""
    here = Path(__file__).resolve().parent
    for p in (os.environ.get("ANTENNALAB_DATA"), here.parent / "data", here / "data",
              Path(sys.argv[0]).resolve().parent / "data"):
        if p and (Path(p) / "materials").is_dir():
            return Path(p)
    raise FileNotFoundError("The data folder with the material tables was not found")


def user_dir() -> Path:
    base = os.environ.get("ANTENNALAB_USER") or os.path.join(
        os.environ.get("LOCALAPPDATA") or str(Path.home()), "AntennaTestLab")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


class Cancelled(Exception):
    """The user pressed Stop."""
