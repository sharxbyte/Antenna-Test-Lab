"""The project: everything in the test range, and the file it is saved in.

A project file is a zip. project.json holds settings, and arrays/ holds only what cannot
be rebuilt from settings: imported or edited shapes, sculpted tiles and imported maps.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import cad, defence, gpu, openings
from .const import C0, DEFAULT_RADAR_HZ, DEFAULT_SONAR_HZ, data_dir
from .grid import Grid
from .materials import AIR, PEC, RENAMED, Material, films, library
from .model import Model, _pieces, _resolid, enclosed, make_shape, new_shape
from .ocean import speed_at
from .physics import SEAWATER_DENSITY
from .stack import Layer, Stack
from .terrain import HeightMap, Site

FORMAT = 2                                   # 2: solids are saved as solids, and symmetry


@lru_cache(maxsize=1)
def presets():
    out = []
    with open(data_dir() / "sensors/presets.csv", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            lo, hi, lim = float(r["f_min_khz"]) * 1e3, float(r["f_max_khz"]) * 1e3, float(r["limit_range_m"])
            out.append(dict(name=r["preset"], kind=r["mode"], f_min=lo, f_max=hi, limit=lim,
                            published=float(r["published_range_m"]) if r["published_range_m"] else lim,
                            meaning=r["range_meaning"], ref=float(r["target_m2"] or 1), source=r["source_url"], confidence=r["confidence"],
                            pol={"circular": "CS", "vertical": "V", "horizontal": "H"}.get((r.get("polarization") or "").strip().lower())))
    return out


def preset(name):
    return next((p for p in presets() if p["name"] == name), None)


GROUNDED = ("radar", "receiver", "defence")       # stand on a level base on land, or float on water

@dataclass
class Item:
    """Anything placed on the range: object, radar, sonar, receiver or defence."""
    id: int
    name: str
    kind: str
    pos: list = field(default_factory=lambda: [0.0, 0.0, 0.0])      # east, north, up from sea level, m
    heading: float = 0.0                    # degrees clockwise from north
    pitch: float = 0.0
    roll: float = 0.0
    path: dict = field(default_factory=lambda: dict(kind="still", speed=0.0, course=0.0, climb=0.0, points=[]))
    model: int | None = None
    preset: str | None = None
    freq: float = DEFAULT_RADAR_HZ
    pol: str = "V"
    beam_az: float = 3.0                    # degrees
    beam_el: float = 20.0
    aim: str = "rotate"                     # track, fixed, rotate
    bearing: float = 0.0
    elevation: float = 0.0
    rpm: float = 12.0
    limit: float = 10_000.0                 # m
    sens: dict = field(default_factory=lambda: dict(mode="range", range_m=10_000.0, ref=1.0))
    listens: list = field(default_factory=list)                      # receiver: emitter ids, empty = all
    noise: float = 0.0                      # receiver: noise above the emitter's own receiver, dB
    rx_pol: str = "same"                    # receiver: same, V, H
    spin: dict = field(default_factory=lambda: dict(axis="none", rpm=0.0))      # none, yaw, pitch, roll
    system: str | None = None               # air defence that answers an alert, see defence.py
    reach: float | None = None              # its range in m, when typed
    rounds: int | None = None               # its ready shots, when typed
    planes: dict | None = None              # air strip: {plane: how many}. None: a few of its system
    mission: str | None = None              # object: the flight its height and speed were taken from
    side: str = "player"                    # object: "player" or "defender" (battle.py)
    targets: list = field(default_factory=list)         # object: ids of range items to strike, in order (battle.py)
    missiles: int | None = None             # object: missiles carried, None: the table's figure for its weapon
    weapon: str | None = None               # object: the system whose missile it fires (defence.systems), None: none

    def emitter(self):
        return self.kind in ("radar", "sonar")

    def spinning(self):
        return self.spin["axis"] != "none" and self.spin["rpm"] != 0

    def moving(self):
        if self.path["kind"] == "constant":
            return bool(self.path["speed"] or self.path["climb"] or self.spinning())
        if self.path["kind"] == "waypoints":
            return bool(self.path["points"] or self.spinning())
        return self.spinning()

    def spin_axis(self):
        """The spin as a vector in body axes, rad/s."""
        w = np.array({"yaw": [0, 0, -1.0], "pitch": [0, -1.0, 0], "roll": [1.0, 0, 0]}.get(self.spin["axis"], [0, 0, 0]))
        return w * self.spin["rpm"] * 2 * np.pi / 60

    def position(self, t):
        """Positions (n, 3) at times t in seconds."""
        t = np.atleast_1d(np.asarray(t, float))
        p0, pa = np.asarray(self.pos, float), self.path
        if pa["kind"] == "constant":
            c = np.radians(pa["course"])
            v = np.array([np.sin(c), np.cos(c), 0]) * pa["speed"] + [0, 0, pa["climb"]]
            return p0 + t[:, None] * v
        if pa["kind"] == "waypoints" and pa.get("track"):
            from .route import follow
            return follow(pa, t)
        if pa["kind"] == "waypoints" and pa["points"]:
            P = np.vstack([p0, np.asarray([q[:3] for q in pa["points"]], float)])
            d = np.linalg.norm(np.diff(P, axis=0), axis=1)
            s = np.maximum([q[3] for q in pa["points"]], 1e-6)
            T = np.r_[0, np.cumsum(d / s)]
            T = T + np.arange(len(T)) * 1e-9
            X = np.stack([np.interp(t, T, P[:, i]) for i in range(3)], 1)
            after = t > T[-1]
            if after.any():
                v = (P[-1] - P[-2]) / max(T[-1] - T[-2], 1e-9)
                X[after] = P[-1] + (t[after] - T[-1])[:, None] * v
            return X
        return np.broadcast_to(p0, (len(t), 3)).copy()

    def headings(self, t):
        """Heading at times t: along the path when moving, plus the item's own heading."""
        t = np.atleast_1d(np.asarray(t, float))
        if self.path["kind"] == "still":
            return np.full(len(t), self.heading)
        a, b = self.position(t), self.position(t + .05)
        d = b - a
        move = np.hypot(d[:, 0], d[:, 1]) > 1e-9
        h = np.degrees(np.arctan2(d[:, 0], d[:, 1]))
        if not move.all():                      # keep the last heading once stopped
            i = np.maximum.accumulate(np.where(move, np.arange(len(t)), -1))
            first = h[move][0] if move.any() else 0.0
            h = np.where(i >= 0, h[np.maximum(i, 0)], first)
        return h + self.heading

    def rotations(self, t):
        """Matrices (n, 3, 3) taking body axes (nose, left, up) to the range."""
        h, p, r = np.radians(self.headings(t)), np.radians(self.pitch), np.radians(self.roll)
        a = np.pi / 2 - h
        ca, sa, o, i = np.cos(a), np.sin(a), np.zeros_like(a), np.ones_like(a)
        Z = np.stack([np.stack([ca, -sa, o], -1), np.stack([sa, ca, o], -1), np.stack([o, o, i], -1)], -2)
        Y = np.array([[np.cos(p), 0, -np.sin(p)], [0, 1, 0], [np.sin(p), 0, np.cos(p)]])
        X = np.array([[1, 0, 0], [0, np.cos(r), -np.sin(r)], [0, np.sin(r), np.cos(r)]])
        R = Z @ Y @ X
        if self.spinning():
            from scipy.spatial.transform import Rotation
            R = R @ Rotation.from_rotvec(np.atleast_1d(np.asarray(t, float))[:, None] * self.spin_axis()).as_matrix()
        return R


@dataclass
class Project:
    site: Site = field(default_factory=Site)
    items: list[Item] = field(default_factory=list)
    models: list[Model] = field(default_factory=list)
    materials: dict[str, Material] = field(default_factory=dict)
    calc: dict = field(default_factory=lambda: dict(edges=True, bounces=True, gpu=True, heat=True))
    sim: dict = field(default_factory=lambda: dict(duration=120.0, samples=181, auto=True))      # auto: the length follows the mission
    view: dict = field(default_factory=dict)
    results: dict = field(default_factory=dict)        # "sim" and "report", with the scene's fingerprint
    next_id: int = 1

    # ------------------------------------------------------------ looking things up
    def new_id(self):
        self.next_id += 1
        return self.next_id - 1

    def item(self, i):
        return next((x for x in self.items if x.id == i), None)

    def model(self, i):
        return next((m for m in self.models if m.id == i), None)

    def flown(self, i):
        """A model as the radar and the sonar see it: without the faces left out of the radar (parts.leave_out)."""
        from .parts import without
        m = self.model(i)
        return None if m is None else without(m, "radar")
        # PARKED: moving control surfaces is out of scope (static aircraft); with surfaces.moved restored this turned them for the radar.
        # from . import surfaces
        # m = self.model(i)
        # return surfaces.moved(m) if m is not None and surfaces.turned(m) else m

    def mission_time(self):
        """Seconds of flight the mission takes: to the last waypoint of every object, and for one on a constant course until it
        has left every radar's and sonar's range. None when nothing on the range decides it."""
        out = []
        for o in self.items:
            if o.kind != "object" or not o.moving():
                continue
            pa = o.path
            if pa["kind"] == "waypoints" and pa["points"]:
                if pa.get("track"):
                    out.append(float(pa["track"][-1][3]))
                else:
                    P = np.vstack([o.pos, [q[:3] for q in pa["points"]]])
                    out.append(float((np.linalg.norm(np.diff(P, axis=0), axis=1) / np.maximum([q[3] for q in pa["points"]], 1e-6)).sum()))
            elif pa["kind"] == "constant" and (pa["speed"] or pa["climb"]):
                t = np.arange(0.0, 36_001.0, 5.0)
                X = o.position(t)
                near = np.any([np.linalg.norm(X - e.position(t), axis=1) <= e.limit for e in self.emitters()] or [np.zeros(len(t), bool)], axis=0)
                if near.any() and not near[-1]:
                    out.append(float(t[np.flatnonzero(near)[-1] + 1]))
        return float(np.clip(np.ceil(max(out)), 1, 36_000)) if out else None

    def fit_time(self):
        """Make the run as long as the mission, unless a length was typed."""
        if self.sim.get("auto") and (t := self.mission_time()) is not None and t != self.sim["duration"]:
            self.sim = dict(self.sim, duration=t)

    def refresh_routes(self):
        """Make every route's track again, for the ground as it is now (route.py)."""
        from .route import refresh
        for it in self.items:
            refresh(it, lambda x, y: float(self.site.surface(x, y)))

    def mats(self):
        return {**library(), **self.materials}

    def emitters(self):
        return [i for i in self.items if i.emitter()]

    def wavelength(self, it: Item):
        return (self.sound_speed() if it.kind == "sonar" else C0) / it.freq

    def use_gpu(self):
        return bool(self.calc.get("gpu", True)) and gpu.device() is not None

    def sound_speed(self, depth=0.0):
        return float(speed_at(self.site, depth))

    def extent(self):
        """Half-width of the grid in metres: it holds every ring, every item and the whole of every path."""
        lim = [i.limit + float(np.abs(i.pos[:2]).max()) for i in self.emitters()]      # so that the whole ring lies on it
        lim += [defence.reach_of(i)[0] + float(np.abs(i.pos[:2]).max()) for i in self.items
                if i.kind in ("receiver", "defence") and (r := defence.reach_of(i))[0] is not None and not (r[1] and r[1].jet)]   # jets fly in from far beyond it
        reach = max(lim) if lim else max(p["limit"] for p in presets() if p["kind"] == "radar")
        far = max([float(np.abs(i.pos[:2]).max()) for i in self.items] + [0.0])
        t = np.linspace(0, self.sim["duration"], 400)              # the whole path, so the grid grows to hold it
        flown = max([float(np.abs(i.position(t)[:, :2]).max()) for i in self.items if i.moving()] + [0.0])
        return max(reach, far, flown)

    def wavelengths(self, kind=None):
        w = [self.wavelength(i) for i in self.emitters() if kind in (None, i.kind)]
        if w:
            return w
        return [self.sound_speed() / DEFAULT_SONAR_HZ] if kind == "sonar" else [C0 / DEFAULT_RADAR_HZ]

    # ------------------------------------------------------------ adding things
    def add_item(self, kind, x=0.0, y=0.0, preset_name=None, model=None, name=None):
        strip = kind == "airstrip"                 # an air strip is a defence whose weapons are jets
        kind = "defence" if strip else kind
        n = 1 + sum(i.kind == kind for i in self.items)
        label = dict(object="Object", radar="Radar", sonar="Sonar", receiver="Receiver", defence="Defence")[kind]
        ground = self.site.footing(x, y) if kind in GROUNDED else float(self.site.surface(x, y))
        z = ground + dict(object=100.0, radar=15.0, sonar=0.0, receiver=15.0, defence=2.0)[kind]
        it = Item(self.new_id(), name or f"{label} {n}", kind, [float(x), float(y), z], model=model)
        if kind == "object":
            it.path = {**it.path, "kind": "constant"}
        if kind == "sonar":
            it.pos[2] = -min(5.0, self.site.depth / 2)
            it.freq, it.aim = DEFAULT_SONAR_HZ, "track"
        if kind in ("receiver", "defence"):
            it.aim = "track"
        if kind != "object" and kind != "sonar":
            it.system = defence.first("shoulder") if kind == "defence" else defence.RADAR_SYSTEM
        if strip:
            it.system, it.name = defence.first("air"), name or f"Air strip {n}"
        if it.emitter():
            ps = [p for p in presets() if p["kind"] == kind]
            apply_preset(it, preset_name or (ps[0] if kind == "radar" else ps[3])["name"])     # radar: the ARSR-4 (user, 2026-12-14)
        self.items.append(it)
        return it

    # ------------------------------------------------------------ copies, fingerprints, files
    def snapshot(self):
        """Cheap copy for undo: arrays are shared because they are never changed in place."""
        return replace(self, site=replace(self.site, strokes=list(self.site.strokes), layers=[list(q) for q in self.site.layers],
                                                cover_strokes=list(self.site.cover_strokes), cover_import=list(self.site.cover_import),
                                                weather_zones=list(self.site.weather_zones),
                                                weather=dict(self.site.weather)),
                       items=[replace(i, pos=list(i.pos), path=json.loads(json.dumps(i.path)), sens=dict(i.sens),
                                      listens=list(i.listens), spin=dict(i.spin)) for i in self.items],
                       models=[replace(m, stacks=[replace(s, layers=[replace(l) for l in s.layers]) for s in m.stacks])
                               for m in self.models],
                       materials=dict(self.materials), calc=dict(self.calc), sim=dict(self.sim),
                       view=json.loads(json.dumps(self.view)), results=dict(self.results))

    def fingerprint(self):
        """Changes whenever anything that affects the results changes."""
        meta, arrays = self._pack(for_hash=True)
        h = hashlib.sha1(json.dumps(meta, sort_keys=True).encode())
        for k in sorted(arrays):
            h.update(k.encode() + np.ascontiguousarray(arrays[k]).tobytes())
        return h.hexdigest()

    def _pack(self, for_hash=False):
        from .parts import left_out
        arrays = {}

        def put(key, a):
            arrays[key] = a
            return key
        site = {k: v for k, v in asdict(replace(self.site, map=None, cover_grid=None)).items() if k not in ("map", "cover_grid")}
        g = self.site.cover_grid
        if g is not None:
            site["cover_grid"] = dict(k=put("cover", g.k), dx=g.dx, dy=g.dy, x0=g.x0, y0=g.y0, credit=g.credit, tiles=list(g.tiles), total=g.total)
        m = self.site.map
        if m is not None:
            site["map"] = dict(q=put("map", m.q), low=m.low, step=m.step, dx=m.dx, dy=m.dy, x0=m.x0, y0=m.y0,
                               name=m.name, credit=m.credit, lat=m.lat, lon=m.lon)
        models = []
        for o in self.models:
            k = f"model{o.id}"
            features, air = openings.painted(o) if o.features else [], o.air
            if o.features:                                 # saved as the body and the list of what is cut into it
                o = openings.body_of(o)
            d = dict(id=o.id, name=o.name, recipe=o.recipe, mirror=list(o.mirror) if o.mirror else None)
            if for_hash and (away := left_out(o, "radar")).any():
                d["left_out"] = put(k + "_left_out", away)
            if features:
                d["features"] = [{a: b for a, b in f.items() if a not in ("jet", "recovery")} for f in features] if for_hash else features
            if air and for_hash:                           # mass and controls do not change an echo, but what decides the skin's warmth does
                air = {a: b for a, b in air.items() if a in ("skin", "skin_thick", "warmer") and b and (a == "warmer" or air.get("skin"))}
            if air:
                d["air"] = air
            if o.recipe is None and not o.cad:
                d["V"], d["F"] = put(k + "_V", o.V), put(k + "_F", o.F)
            if o.first[0] is not o.V and not for_hash:
                d["V0"], d["F0"] = put(k + "_V0", o.first[0]), put(k + "_F0", o.first[1])
            if o.cad:                                      # the pieces of a solid are made again on loading
                d["turn"] = [o.cad["turn"], o.cad["sag"]]
                if o.recipe is None:
                    d["cad"] = dict(scale=o.cad["scale"], shift=list(o.cad["shift"]), data=put(k + "_cad", np.frombuffer(o.cad["data"], np.uint8)))
                one = np.unique(o.part, return_index=True)[1]
                if o.locked.any():
                    d["lock_at"] = put(k + "_lock_at", o.V[o.locked])
                if o.face_stack.any():
                    d["part_stack"] = put(k + "_part_stack", o.face_stack[one])
                if o.face_dir.any():
                    d["part_dir"] = put(k + "_part_dir", o.face_dir[one])
                if (o.tags >= 0).any() and not for_hash:
                    d["part_tags"] = put(k + "_part_tags", o.tags[one])
            else:
                if o.locked.any():
                    d["locked"] = put(k + "_locked", o.locked)
                if o.face_stack.any():
                    d["face_stack"] = put(k + "_stack", o.face_stack)
                if o.face_dir.any():
                    d["face_dir"] = put(k + "_dir", o.face_dir)
                if (o.tags >= 0).any() and not for_hash:
                    d["tags"] = put(k + "_tags", o.tags)
            if not for_hash and (o.groups or o.marks):
                d["groups"], d["marks"] = o.groups, o.marks
            if not for_hash and o.printed:
                d["printed"] = o.printed
            d["stacks"] = []
            for i, s in enumerate(o.stacks):
                q = _pack_stack(s, lambda n, j, a: put(f"{k}_{n}_{i}_{j}", a), for_hash)
                d["stacks"].append(q)
            models.append(d)
        meta = dict(format=FORMAT, site=site, models=models, items=[asdict(i) for i in self.items],
                    materials=[m.to_dict() for m in self.materials.values()], calc=self.calc, sim=self.sim)
        if not for_hash:
            res = {}
            for name, r in self.results.items():
                res[name] = _split(r, name, arrays)
            meta.update(view=self.view, next_id=self.next_id, results=res)
        return meta, arrays

    def save(self, path):
        _write(Path(path), "project.json", *self._pack())

    @staticmethod
    def load(path):
        try:
            meta, A = _read(path, "project.json")
            if meta.get("format", 0) > FORMAT:
                raise ValueError("This project was saved by a newer version of the program")
        except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as e:
            raise ValueError(f"{Path(path).name} is not a readable project file") from e
        s = dict(meta["site"])
        mp = s.pop("map", None)
        cg = s.pop("cover_grid", None)
        site = Site(**s)
        if cg:
            from .ground import CoverMap
            site.cover_grid = CoverMap(np.asarray(A[cg["k"]]), cg["dx"], cg["dy"], cg["x0"], cg["y0"], cg["credit"], tuple(cg.get("tiles", ())), cg.get("total", 0))
        if mp:
            site.map = HeightMap(mp["low"] + A[mp["q"]] * mp["step"], mp["dx"], mp["dy"], mp["x0"], mp["y0"], mp["name"], mp["credit"],
                                 mp.get("lat"), mp.get("lon"))
            site.map.q, site.map.low, site.map.step = A[mp["q"]], mp["low"], mp["step"]
            site.map.z = mp["low"] + site.map.q * mp["step"]
        own = {m["name"] for m in meta["materials"]}
        now = lambda k: RENAMED.get(k, k) if k not in own else k             # library names that have changed since
        models = []
        for d in meta["models"]:
            if d.get("air") and d["air"].get("skin"):
                d["air"]["skin"] = now(d["air"]["skin"])
            get = lambda k: A[d[k]] if d.get(k) else None
            stacks = []
            for q in d["stacks"]:
                stacks.append(_load_stack(q, A, now))
            body = replace(_load_model(d, get, stacks, A), groups=d.get("groups", []), marks=d.get("marks", []), printed=d.get("printed"))
            models.append(replace(openings.build(body, d.get("features")), air=d.get("air")))
        res = {k: _join(v, A) for k, v in meta.get("results", {}).items()}
        mats = {m["name"]: Material.from_dict(m) for m in meta["materials"]}
        return Project(site, [Item(**_item_keys(i)) for i in meta["items"]], models, mats, meta["calc"], meta["sim"],
                       meta.get("view", {}), res, meta["next_id"])


ITEM_RENAMED = {"objectives": "targets", "markers": "missiles", "tagger": "weapon"}      # saved by the build that used the old words


def _item_keys(d):
    """A saved item with its renamed fields under their current names."""
    return {ITEM_RENAMED.get(k, k): v for k, v in d.items()}


def _pack_stack(s, put, for_hash=False):
    """One stack as plain values. put(name, layer number, array) keeps an array and returns its key."""
    q = dict(name=s.name, base=s.base, tile=s.tile, direction=s.direction, fade=s.fade, method=s.method, layers=[])
    if s.fixed_db is not None:
        q["fixed_db"] = s.fixed_db
    if s.preset:
        q["preset"], q["preset_scale"] = s.preset, s.preset_scale
    for n in ("rough", "bond", "glue", *(() if for_hash else ("jet", "recovery"))):
        if getattr(s, n) is not None:
            q[n] = getattr(s, n)
    if s.part != "Body" and not for_hash:
        q["part"] = s.part
    if s.grid is not None:
        q["grid"] = s.grid.to_dict()
    for j, l in enumerate(s.layers):
        y = dict(material=l.material, thickness=l.thickness, carry=l.carry, pattern=l.pattern, depth=l.depth,
                 repeats=l.repeats, sheet_ohm=l.sheet_ohm, sheet_react=l.sheet_react, formula=l.formula,
                 offset=list(l.offset), corr=l.corr, even=l.even, flat=l.flat, top=l.top, foot=l.foot, hole=l.hole, hole_gap=l.hole_gap)
        for n in ("sculpt", "image"):
            a = getattr(l, n)
            if a is not None:
                y[n] = put(n, j, a)
        q["layers"].append(y)
    return q


def _load_stack(q, A, now=lambda k: k):
    """A stack from _pack_stack's values and the arrays A. now: the present name of a material."""
    ls = []
    for y in q["layers"]:
        y = dict(y)
        for n in ("sculpt", "image"):
            if n in y:
                y[n] = A[y[n]]
        y["material"], y["offset"] = now(y["material"]), tuple(y.get("offset", (0.0, 0.0)))
        ls.append(Layer(**y))
    return Stack(q["name"], now(q["base"]), ls, q["tile"], q["direction"], q["fade"], q.get("method"), q.get("fixed_db"),
                 Grid(**q["grid"]) if q.get("grid") else None, q.get("preset"), q.get("preset_scale", 1.0), q.get("rough"), q.get("bond"), q.get("glue"),
                 q.get("part", "Body"), q.get("jet"), q.get("recovery"))


SKIN_FORMAT = 1


def save_skin(path, s, materials):
    """A stack as a stealth skin preset: its layers, patterns, sculpting, and the materials in it that are the user's own."""
    if s.special():
        raise ValueError("This stack has no layers of its own: its echo comes from its opening")
    arrays, path = {}, Path(path)

    def put(n, j, a):
        arrays[f"{n}_{j}"] = a
        return f"{n}_{j}"
    q = _pack_stack(replace(s, part="Body", jet=None, recovery=None), put)
    used = {s.base, *(l.material for l in s.layers)}
    meta = dict(skin=SKIN_FORMAT, stack=q, materials=[m.to_dict() for k, m in materials.items() if k in used])
    _write(path, "skin.json", meta, arrays)


def load_skin(path):
    """(stack, {name: material}) from a stealth skin preset."""
    try:
        meta, A = _read(path, "skin.json")
        if meta["skin"] > SKIN_FORMAT:
            raise ValueError("This skin was saved by a newer version of the program")
        mats = {m["name"]: Material.from_dict(m) for m in meta["materials"]}
        s = _load_stack(meta["stack"], A, lambda k: k if k in mats else RENAMED.get(k, k))
    except (zipfile.BadZipFile, KeyError, TypeError, json.JSONDecodeError) as e:
        raise ValueError(f"{Path(path).name} is not a readable stealth skin") from e
    lost = [k for k in [s.base, *(l.material for l in s.layers)] if k not in mats and k not in library() and k not in films()]
    if lost:
        raise ValueError(f"The skin uses a material this program does not have: {lost[0]}")
    return s, mats


def _write(path, name, meta, arrays):
    """Write to a temporary file first, so a failed save never damages the old one."""
    tmp = path.with_suffix(path.suffix + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_LZMA) as z:
        z.writestr(name, json.dumps(meta))
        for k, a in arrays.items():
            a, kind = _compact(np.asarray(a))
            b = io.BytesIO()
            np.save(b, a, allow_pickle=False)
            z.writestr(f"arrays/{k}.{kind}.npy", b.getvalue())
    tmp.replace(path)


def _read(path, name):
    with zipfile.ZipFile(path) as z:
        meta, A = json.loads(z.read(name)), {}
        for n in z.namelist():
            if n.startswith("arrays/"):
                key, kind = n[7:-4].rsplit(".", 1)
                A[key] = _expand(np.load(io.BytesIO(z.read(n)), allow_pickle=False), kind)
    return meta, A


def _load_model(d, get, stacks, A):
    r = dict(d["recipe"]) if d["recipe"] else None
    c = d.get("cad")
    if "turn" in d or (r and r["kind"] not in cad.SOLIDS):
        if r:
            m = replace(new_shape(d["id"], r.pop("kind"), **r), name=d["name"])
            if "turn" in d and d["turn"][0] != m.cad["turn"]:
                m = replace(m, **_pieces(cad.from_bytes(m.cad["data"]), m.cad["scale"], np.zeros(3), *d["turn"]), locked=None, face_stack=None, face_dir=None)
        else:
            m = Model(d["id"], d["name"], **_pieces(cad.from_bytes(A[c["data"]].tobytes()), c["scale"], np.asarray(c["shift"]), *d["turn"]))
        part = lambda k: None if get(k) is None else get(k)[np.unique(m.part, return_inverse=True)[1]]
        lock = None
        if get("lock_at") is not None:
            from scipy.spatial import cKDTree
            lock = np.zeros(len(m.V), bool)
            lock[cKDTree(m.V).query(get("lock_at"))[1]] = True
        if m.cad:
            m = replace(m, locked=lock, face_stack=part("part_stack"), face_dir=part("part_dir"), tags=part("part_tags"))
        else:
            m = replace(m, locked=get("locked"), face_stack=get("face_stack"), face_dir=get("face_dir"), tags=get("tags"))
        first = (get("V0"), get("F0")) if d.get("V0") else (m.V, m.F)
        return replace(m, stacks=stacks, first=first, mirror=tuple(d["mirror"]) if d.get("mirror") else None)
    if r:
        V, F = make_shape(r.pop("kind"), **r)
    else:
        V, F = get("V"), get("F")
    first = (get("V0"), get("F0")) if d.get("V0") else (V, F)
    m = Model(d["id"], d["name"], V, F, get("locked"), get("face_stack"), get("face_dir"), stacks, None, first,
              mirror=tuple(d["mirror"]) if d.get("mirror") else None, tags=get("tags"))
    if not r and not c:
        return m
    # made before solids were kept as solids: give the solid the stacks of the mesh it was saved as
    try:
        if r:
            new = new_shape(d["id"], **d["recipe"])
            return replace(_resolid(replace(m, cad=new.cad), cad.from_bytes(new.cad["data"])), recipe=d["recipe"])
        m = replace(m, cad=dict(scale=c["scale"], shift=list(c["shift"]), turn=74, sag=1 / 4000, data=A[c["data"]].tobytes()))
        return _resolid(m, cad.from_bytes(m.cad["data"]))
    except ValueError:                                 # a lock on a node that the solid does not have
        return replace(m, cad=None)


def apply_preset(it: Item, name):
    p = preset(name)
    if p is None:
        return
    it.preset, it.freq, it.limit = name, (p["f_min"] + p["f_max"]) / 2, p["limit"]
    if p.get("pol"):                                  # published polarisation; others keep theirs (shown as assumed)
        it.pol = p["pol"]
    it.sens = dict(mode="range", range_m=p["published"], ref=p["ref"])


def _compact(a):
    """Smallest exact form: float32 when it loses nothing, small integers, and differences along rows."""
    if a.dtype == np.float64 and (a.astype(np.float32).astype(np.float64) == a).all():
        return a.astype(np.float32), "f8"
    if a.dtype == np.int64 and a.size and a.min() >= 0 and a.max() < 2 ** 32:
        return a.astype(np.uint16 if a.max() < 65536 else np.uint32), "i8"
    if a.dtype == np.uint16 and a.ndim == 2:
        return np.diff(a, axis=1, prepend=np.uint16(0)).astype(np.uint16), "map"
    return a, "raw"


def _expand(a, kind):
    if kind == "f8":
        return a.astype(np.float64)
    if kind == "i8":
        return a.astype(np.int64)
    if kind == "map":
        return np.cumsum(a, axis=1, dtype=np.uint16)
    return a


def _split(o, key, arrays):
    """Replace arrays inside a nested result by references."""
    if isinstance(o, np.ndarray):
        arrays["res_" + key] = o
        return {"__array__": "res_" + key}
    if isinstance(o, dict):
        return {str(k): _split(v, f"{key}_{i}", arrays) for i, (k, v) in enumerate(o.items())}
    if isinstance(o, (list, tuple)):
        return [_split(v, f"{key}_{i}", arrays) for i, v in enumerate(o)]
    return o.item() if isinstance(o, np.generic) else o


def _join(o, A):
    if isinstance(o, dict):
        return A[o["__array__"]] if "__array__" in o else {k: _join(v, A) for k, v in o.items()}
    return [_join(v, A) for v in o] if isinstance(o, list) else o


def under_water(p: Project, model_id):
    """Name of an object under water that has this model, or None."""
    return next((i.name for i in p.items if i.kind == "object" and i.model == model_id and p.site.has_water() and i.pos[2] < 0), None)


def leaks(p: Project, m: Model):
    """[(stack, outermost material, its water rating)] for every surface in contact with the water that is not rated waterproof."""
    out, lib = [], p.mats()
    for i in np.unique(m.face_stack[~enclosed(m)]):
        s = m.stacks[i]
        if s.special():                                # a typed echo or a metal grid, not a material
            continue
        top = next((l for l in reversed(s.layers) if not l.sheet_ohm and l.material != AIR), None)
        name = top.material if top else s.base
        r = lib[name].water if name in lib else "not rated"
        if name != AIR and r != "waterproof":
            out.append((s.name, name, r))
    return out


def need_waterproof(p: Project, *models):
    """Sonar is not calculated for a body that would soak: raise ValueError and say what to change."""
    for m in models:
        bad = leaks(p, m)
        if bad:
            raise ValueError(f"Sonar was not run, because the outside of {m.name} is not waterproof: "
                             + "; ".join(f"“{s}” ends in {n} ({r})" for s, n, r in bad) + ". Add a waterproof outer layer"
                             + (", or set “In water” for your own material" if any(n in p.materials for _, n, _ in bad) else ""))


def water_problems(p: Project):
    """Objects under water whose surface is not waterproof, or whose layers would be crushed."""
    out, lib = [], p.mats()
    for it in p.items:
        m = p.model(it.model) if it.kind == "object" else None
        if m is None or not p.site.has_water() or it.pos[2] >= 0:
            continue
        deep = SEAWATER_DENSITY * 9.81 * -it.pos[2]
        for i in np.unique(m.face_stack):
            s = m.stacks[i]
            for l in s.layers:
                c = None if l.sheet_ohm or l.material not in lib else lib[l.material].crush_pa
                if c and deep > c:
                    out.append(f"{it.name} is {-it.pos[2]:.0f} m deep, where the pressure is {deep / 1e6:.3g} MPa. "
                               f"{l.material} crushes at {c / 1e6:.3g} MPa")
        out += [f"{it.name} is under water, but the outside of “{s}” is {name} ({r}). Sonar will not run until it has a waterproof outer layer"
                for s, name, r in leaks(p, m)]
    return out


def demo():
    """A small ready-made range, used for a first look and in tests."""
    p = Project()
    m = new_shape(p.new_id(), "Faceted aircraft", length=8.0)
    p.models.append(m)
    p.items = []
    r = p.add_item("radar", -15_000, 0, presets()[1]["name"])
    r.sens["range_m"] = 60_000.0
    o = p.add_item("object", 2_000, 6_000, model=m.id, name="Aircraft")
    o.pos[2] = 700.0
    o.path = dict(kind="constant", speed=220.0, course=265.0, climb=0.0, points=[])
    return p


__all__ = ["Project", "Item", "Site", "Stack", "Layer", "presets", "preset", "apply_preset", "water_problems", "leaks", "need_waterproof", "under_water", "demo", "PEC"]
