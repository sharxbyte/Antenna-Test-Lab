"""Everything in one .antproj file: antennas, sketches, the lab, the map, the wind, the station and the sun."""
from __future__ import annotations

import io
import json
import zipfile
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import __version__
from .antennas import Design
from .fields import Wall
from .links import Receiver
from .sketch import Body
from .station import Wiring
from .terrain import HeightMap, Site
from .windload import Setup

SUFFIX = ".antproj"
FORMAT = 1
MAP_SUFFIX = ".antmap"
HOME_MAP = "home map" + MAP_SUFFIX                    # in the user's folder: the map new projects start with
SESSION = "last session" + SUFFIX                     # in the user's folder: an unnamed project as it was when the program closed
MAP_FIELDS = ("dx", "dy", "x0", "y0", "name", "credit", "lat", "lon", "step", "low")


def lab():
    """sources: [dict(design, on, x, y, z, turn, power, phase)]; probes: [[x, y, z]]; view: the plane the fields are shown on."""
    return dict(sources=[dict(design=0, on=True, x=0.0, y=0.0, z=1.5, turn=0.0, power=10.0, phase=0.0)], probes=[[2.0, 0.0, 1.5]], bounces=True,
                view=dict(plane="Level", at=1.5, size=6.0, detail=70), show=dict(E=True, H=False, S=False, wave=False, gain=False), opacity=dict(E=.85, H=.6, S=.6, gain=.8))


def station():
    # others: more stations, each dict(name, x, y, height, design, power, loss, turn); bearings: fox-hunt [x, y, degrees from north]
    return dict(x=0.0, y=0.0, height=10.0, design=0, power=50.0, loss=1.0, turn=0.0, reach=10_000.0, spots=[], mode="Narrow FM voice", others=[], bearings=[])


@dataclass
class Project:
    designs: list = field(default_factory=lambda: [Design.new("dipole")])
    current: int = 0
    body: Body = field(default_factory=Body)
    lab: dict = field(default_factory=lab)
    walls: list = field(default_factory=list)
    site: Site = field(default_factory=Site)
    station: dict = field(default_factory=station)
    receiver: Receiver = field(default_factory=Receiver)
    wind: Setup = field(default_factory=Setup)
    wiring: Wiring = field(default_factory=Wiring.standard)
    sun: dict = field(default_factory=lambda: dict(flux=120.0, k=2.0, radio=0, live=None))
    checks: dict = field(default_factory=dict)        # the user's own measurements and sign-off for the report, as typed
    path: str | None = None

    @property
    def design(self):
        return self.designs[min(self.current, len(self.designs) - 1)]

    def follow(self):
        """One antenna for every tab: the lab's first antenna and the map's own station are the chosen design. Added antennas
        and other stations keep their own choice."""
        self.current = max(0, min(self.current, len(self.designs) - 1))
        if self.lab["sources"]:
            self.lab["sources"][0]["design"] = self.current
        self.station["design"] = self.current
        for s in self.lab["sources"][1:] + self.station["others"]:
            s["design"] = max(0, min(s.get("design", 0), len(self.designs) - 1))
        return self

    # ------------------------------------------------------------ plain data
    def to_dict(self):
        """Everything but the map's grids."""
        s = {k: deepcopy(v) for k, v in self.site.__dict__.items() if k not in ("map", "cover_grid")}
        return dict(format=FORMAT, program=__version__, designs=[d.to_dict() for d in self.designs], current=self.current, body=self.body.to_dict(), lab=deepcopy(self.lab),
                    walls=[w.to_dict() for w in self.walls], site=s, station=deepcopy(self.station), receiver=dict(self.receiver.__dict__), wind=dict(self.wind.__dict__),
                    wiring=self.wiring.to_dict(), sun=deepcopy(self.sun), checks=deepcopy(self.checks))

    def take(self, d):
        """Replace everything but the map's grids with what to_dict gave."""
        if d.get("format", 0) > FORMAT:
            raise ValueError("This project was made by a newer version of the program")

        def known(cls, x):
            return cls(**{k: deepcopy(v) for k, v in x.items() if k in cls.__dataclass_fields__})
        designs = [Design.from_dict(x) for x in d["designs"]]
        if not designs:
            raise ValueError("The project holds no antenna")
        grids = self.site.map, self.site.cover_grid
        self.designs, self.current = designs, int(d["current"])
        self.body, self.lab = Body.from_dict(d["body"]), {**lab(), **deepcopy(d["lab"])}
        self.walls = [Wall.from_dict(x) for x in d["walls"]]
        self.site = known(Site, d["site"])
        self.site.map, self.site.cover_grid = grids
        self.station, self.receiver, self.wind = {**station(), **deepcopy(d["station"])}, known(Receiver, d["receiver"]), known(Setup, d["wind"])
        self.wiring, self.sun = Wiring.from_dict(d["wiring"]), deepcopy(d["sun"])
        self.checks = deepcopy(d.get("checks", {}))
        return self.follow()

    # ------------------------------------------------------------ files
    def save(self, path, copy=False):
        """copy: a copy kept elsewhere (the last session); the project keeps its own file name."""
        from .ground import CoverMap
        path = Path(path)
        tmp = path.with_suffix(".part")
        grids, about = {}, {}
        for name, g in (("map", self.site.map), ("cover", self.site.cover_grid)):
            if g is None:
                continue
            keep = dict(g.__dict__)
            if name == "map":
                grids["map_q"] = keep["q"]
                about["map"] = {k: keep[k] for k in MAP_FIELDS}
            else:
                assert isinstance(g, CoverMap)
                grids["cover_k"] = keep["k"]
                about["cover"] = {k: (list(v) if isinstance(v, tuple) else v) for k, v in keep.items() if k != "k"}
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("project.json", json.dumps({**self.to_dict(), "grids": about}, indent=1, default=_plain))
            if grids:
                b = io.BytesIO()
                np.savez_compressed(b, **grids)
                z.writestr("grids.npz", b.getvalue())
        tmp.replace(path)
        if not copy:
            self.path = str(path)

    @staticmethod
    def load(path):
        from .ground import CoverMap
        try:
            with zipfile.ZipFile(path) as z:
                d = json.loads(z.read("project.json"))
                g = np.load(io.BytesIO(z.read("grids.npz")), allow_pickle=False) if "grids.npz" in z.namelist() else {}
        except (zipfile.BadZipFile, KeyError, json.JSONDecodeError):
            raise ValueError(f"{Path(path).name} is not an Antenna Test Lab project") from None
        p = Project().take(d)
        a = d.get("grids", {})
        if "map" in a:
            p.site.map = _height_map(a["map"], g["map_q"])
        if "cover" in a:
            c = {k: (tuple(v) if k == "tiles" else v) for k, v in a["cover"].items()}
            p.site.cover_grid = CoverMap(g["cover_k"], **c)
        p.path = str(path)
        return p


def _height_map(about, q):
    m = dict(about)
    z = m.pop("low") + np.asarray(q).astype(float) * m.pop("step")
    return HeightMap(z, **m)


def save_map(site, path):
    """The map of a site with what says where it is and what lies on it (land or sea, structures), as its own file."""
    m = site.map
    if m is None:
        raise ValueError("There is no map to keep")
    about = dict(map={k: m.__dict__[k] for k in MAP_FIELDS}, site={k: deepcopy(v) for k, v in site.__dict__.items() if k not in ("map", "cover_grid")})
    path = Path(path)
    tmp = path.with_suffix(".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("map.json", json.dumps(about, indent=1, default=_plain))
        b = io.BytesIO()
        np.savez_compressed(b, map_q=m.q)
        z.writestr("map.npz", b.getvalue())
    tmp.replace(path)


def load_map(site, path):
    """Put a map saved by save_map on a site, with its place, kind of land and structures."""
    try:
        with zipfile.ZipFile(path) as z:
            about = json.loads(z.read("map.json"))
            q = np.load(io.BytesIO(z.read("map.npz")), allow_pickle=False)["map_q"]
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError):
        raise ValueError(f"{Path(path).name} is not a map saved by this program") from None
    for k, v in about.get("site", {}).items():
        if k in Site.__dataclass_fields__ and k not in ("map", "cover_grid"):
            setattr(site, k, v)
    site.map, site.cover_grid = _height_map(about["map"], q), None
    return site


def fresh(design=None):
    """(project, note): a new project with one antenna (a dipole if none is given), on the map kept for new projects if there
    is one. note says what went wrong with the kept map, or is empty."""
    from .const import user_dir
    p = Project([design] if design is not None else [Design.new("dipole")])
    home = user_dir() / HOME_MAP
    if home.exists():
        try:
            load_map(p.site, home)
        except (ValueError, OSError) as e:
            return p, f"The map kept for new projects could not be read ({e}): this project starts without it"
    return p, ""


def _plain(x):
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, np.ndarray):
        return x.tolist()
    raise TypeError(f"{type(x).__name__} cannot be saved")


def example():
    """The 10 m Yagi with two driven elements, in a small lab with a wall, ready to try every tab."""
    from .shielding import PRESETS
    p = Project([Design.new("phased_yagi", 28.5e6, "10 m Yagi, heavy tubes"), Design.new("phased_yagi", 28.5e6, "10 m Yagi, medium tubes"), Design.new("ground_plane", 146e6, "2 m ground plane")])
    p.designs[1].params.update(len1="206 in", len2="194 in", len3="191 in", r1="0.3125 in", r2="0.25 in", r3="0.1875 in", s1="36 in", s2="33 in")
    p.lab["sources"] = [dict(design=0, on=True, x=0.0, y=0.0, z=1.5, turn=0.0, power=10.0, phase=0.0)]
    p.walls = [Wall((2.0, -2.5), (2.0, 2.5), 2.6, 0.0, PRESETS[7], name="Concrete wall")]
    p.lab["probes"] = [[1.0, 0.0, 1.5], [4.0, 0.0, 1.5]]
    p.station.update(design=0, power=100.0, height=12.0, reach=40_000.0, mode="SSB voice")
    p.receiver = Receiver("Mobile", 2.0, 0.0, 2700.0, 10.0, 10.0, "Rural")
    p.lab["view"]["size"] = 12.0                       # the 10 m Yagi is 5.2 m across
    return p.follow()
