"""Wind on an antenna and its mast: drag, bending, the speed at which a tube yields, turning force and humming.

Each tube is a beam held at its middle (an element) or its foot (the mast), with drag spread along it. Metres, newtons, m/s.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from .const import data_dir

MPH = .44704
G = 9.80665
DRAG = 1.2                                   # of a long round bar across the wind, below the drag crisis (Re about 1e3 to 2e5)
STROUHAL = .2                                # shedding frequency x diameter / speed, over the same range
SCALE = [("Calm", 0), ("Light air", .3), ("Light breeze", 1.6), ("Gentle breeze", 3.4), ("Moderate breeze", 5.5), ("Fresh breeze", 8.0), ("Strong breeze", 10.8),
         ("Near gale", 13.9), ("Gale", 17.2), ("Strong gale", 20.8), ("Storm", 24.5), ("Violent storm", 28.5), ("Hurricane force", 32.7)]       # Beaufort 0 to 12, m/s at 10 m
HURRICANE = [(74, 1), (96, 2), (111, 3), (130, 4), (157, 5)]                    # mph sustained, US National Hurricane Center
PRESETS = [("Breeze, 10 mph", 10), ("Strong breeze, 25 mph", 25), ("Gale, 40 mph", 40), ("Storm, 60 mph", 60), ("Category 1, 75 mph", 75), ("Category 2, 100 mph", 100),
           ("Category 3, 115 mph", 115), ("Category 4, 135 mph", 135), ("Category 5, 160 mph", 160)]


@dataclass
class Metal:
    """What a tube is made of. yields: Pa; stiff: Pa; heavy: kg/m3."""
    name: str
    yields: float
    stiff: float
    heavy: float
    source: str = ""
    radio: str = ""                          # its name in the radio materials, empty when not known


@lru_cache(maxsize=1)
def structural():
    """{name: Metal} of everything parts can be made of (data/materials/structural.csv). For plastics and wood, yields is the
    strength at which they break."""
    with open(data_dir() / "materials/structural.csv", encoding="utf-8-sig", newline="") as f:
        return {r["name"]: Metal(r["name"], float(r["strength_mpa"]) * 1e6, float(r["stiffness_gpa"]) * 1e9, float(r["density_kg_m3"]), f"{r['source']} ({r['status']})", r["radio_material"]) for r in csv.DictReader(f)}


class _Metals(dict):
    """Also answers to the wire solver's names, which do not say how hard a metal is."""
    ALIAS = {"Copper": "Copper, soft", "Aluminium": "Aluminium 6061-T6", "Steel": "Steel, ordinary"}

    def get(self, k, other=None):
        return super().get(k) or super().get(self.ALIAS.get(k)) or other

    def __missing__(self, k):
        if k in self.ALIAS:
            return super().__getitem__(self.ALIAS[k])
        raise KeyError(k)


METALS = _Metals(structural())
ICE, SNOW = 917.0, 400.0                     # kg/m3: clear ice; wet snow stuck to a wire is put at 300 to 600 in ISO 12494, entered from memory
WINTER = [("None", 0.0, 0.0), ("Light ice, 1/4 in", .25 * .0254, 0.0), ("Ice, 1/2 in", .5 * .0254, 0.0), ("Heavy ice, 1 in", .0254, 0.0), ("Ice storm, 2 in", .0508, 0.0),
          ("Wet snow sleeve, 1 in", 0.0, .0254), ("Wet snow sleeve, 2 in", 0.0, .0508), ("1/2 in ice under 1 in of snow", .5 * .0254, .0254)]


@dataclass
class Setup:
    speed: float = 70 * MPH                  # m/s, steady, at the antenna
    direction: float = 0.0                   # degrees the wind blows towards, from x to y
    gust: float = 1.0                        # times the steady speed at its strongest
    density: float = 1.225                   # kg/m3 of air
    wall: float = .058 * .0254               # thickness of the element tubes, m
    metal: str = "Aluminium 6061-T6"
    mast: float = 6.0                        # m of free mast under the antenna, 0 for none
    mast_d: float = .048
    mast_wall: float = .003
    mast_metal: str = "Steel"
    boom_wall: float = .058 * .0254
    ice: float = 0.0                         # m of ice all round
    snow: float = 0.0                        # m of wet snow stuck on all round, over the ice
    snow_weight: float = 400.0               # kg/m3
    safety: float = 1.65                     # how many times the load a tube should carry before it yields


@dataclass
class Beam:
    name: str
    root: np.ndarray                         # where it is held
    way: np.ndarray                          # unit vector outwards
    secs: list                               # [(length, outside radius, wall)] from the root out
    metal: Metal
    solid: bool = False
    out: dict = field(default_factory=dict)


def section(r, t):
    """(area, second moment) of a tube; a wall as thick as the radius is a rod."""
    q = max(r - t, 0.0)
    return np.pi * (r * r - q * q), np.pi / 4 * (r ** 4 - q ** 4)


def crust(r, s):
    """(outside radius with ice and snow, their weight in kg/m)."""
    a = r + s.ice
    b = a + s.snow
    return b, np.pi * ((a ** 2 - r ** 2) * ICE + (b ** 2 - a ** 2) * s.snow_weight)


def names(speed):
    """Beaufort name of a wind in m/s, with the hurricane category it would have if it lasted."""
    n = next(a for a, b in reversed(SCALE) if speed >= b)
    c = next((k for v, k in reversed(HURRICANE) if speed / MPH >= v), None)
    return f"{n}, category {c}" if c else n


def bend(beam, s, speed=None, n=240):
    """Loads along a beam held at its root: adds to beam.out and returns it."""
    V = (s.speed * s.gust) if speed is None else speed
    a = np.radians(s.direction)
    wind = V * np.array([np.cos(a), np.sin(a), 0.0])
    L = sum(x[0] for x in beam.secs)
    x = (np.arange(n) + .5) * L / n
    dx = L / n
    ends = np.cumsum([q[0] for q in beam.secs])
    i = np.minimum(np.searchsorted(ends, x), len(beam.secs) - 1)
    r, t = np.array([beam.secs[k][1] for k in i]), np.array([beam.secs[k][2] for k in i])
    A, I = np.array([section(p, q) for p, q in zip(r, t)]).T
    u = np.asarray(beam.way, float)
    vn = wind - (wind @ u) * u                                                  # only the wind across a bar pushes it
    ro, ice = crust(r, s)
    q = .5 * s.density * DRAG * 2 * ro * np.linalg.norm(vn)
    drag = q[:, None] * vn                                                      # N/m
    heavy = (A * beam.metal.heavy + ice) * G
    weight = np.stack([0 * heavy, 0 * heavy, -heavy], 1)
    load = drag + weight

    def moment(w):
        """Bending moment vectors at each place, from everything further out."""
        F = np.cumsum((w * dx)[::-1], 0)[::-1] - w * dx / 2
        m = np.cumsum((F * dx)[::-1], 0)[::-1] - F * dx / 2
        return m - (m @ u)[:, None] * u
    M = moment(load)
    stress = np.linalg.norm(M, axis=1) * r / I
    k = M / (beam.metal.stiff * I)[:, None]
    slope = np.cumsum(k * dx, 0) - k * dx / 2
    y = np.cumsum(slope * dx, 0)
    still = moment(weight)
    ks = np.linalg.norm(still, axis=1) / (beam.metal.stiff * I)
    ys = np.cumsum((np.cumsum(ks * dx) - ks * dx / 2) * dx)
    flat = abs(u[2]) < .95
    if not flat:                                                                # an upright bar: the same bend under its weight laid sideways
        w = np.zeros((n, 3))
        w[:, 0] = heavy
        ks = np.linalg.norm(moment(w), axis=1) / (beam.metal.stiff * I)
        ys = np.cumsum((np.cumsum(ks * dx) - ks * dx / 2) * dx)
    hum = float(np.sqrt(G * (heavy * ys).sum() / max((heavy * ys ** 2).sum(), 1e-30)) / (2 * np.pi))       # Rayleigh, from the sag under weight
    d = 2 * ro[np.argmax(r)]
    beam.out = dict(x=x, stress=stress, bend=y, r=r, root_force=(drag * dx).sum(0), weight=float(heavy.sum() * dx), area=float((2 * ro * dx).sum()), worst=float(stress.max()),
                    at=float(x[np.argmax(stress)]), share=float(stress.max() / beam.metal.yields), tip=float(np.linalg.norm(y[-1])), length=float(L),
                    hum=hum, hum_speed=float(hum * 2 * ro[-1] / STROUHAL), root_moment=float(np.linalg.norm(M[0])), d=float(d), re=float(s.density * V * 2 * ro.max() / 1.81e-5))
    return beam.out


def survival(beam, s, most=150.0):
    """The steady wind (m/s) at which the worst place just yields, or None above `most`."""
    from dataclasses import replace

    from scipy.optimize import brentq
    q = replace(s, gust=1.0)

    def f(v):
        return bend(beam, q, v)["share"] - 1
    if f(most) < 0:
        out = None
    elif f(0.0) >= 0:
        out = 0.0
    else:
        out = float(brentq(f, 0, most, xtol=1e-3))
    bend(beam, s)
    return out


THIN = .004                                  # m across: anything thinner is a wire that hangs from its supports, not a beam


def beams(model, s):
    """The tubes of an antenna as beams: both halves of every element, and the boom either side of its middle. An upright tube
    that starts at its feed, such as a vertical, is held at its foot."""
    out, metal = [], METALS.get(s.metal) or METALS["Aluminium 6061-T6"]
    feet = {f.wire: f.at for f in model.feeds}
    for k, w in enumerate(model.wires):
        if 2 * w.r < THIN:
            continue
        a, b = np.array(w.a, float), np.array(w.b, float)
        L, mid = np.linalg.norm(b - a), (a + b) / 2
        u = (b - a) / L
        if feet.get(k) == 0.0 or w.one_side:                           # held at its start: a vertical's foot, half of a split element
            secs = [(x, r, min(s.wall, r)) for x, r in w.taper] if w.taper else [(L, w.r, min(s.wall, w.r))]
            out.append(Beam(w.name, a, u, secs, METALS.get(w.material, metal)))
            continue
        for sign in (1, -1):
            secs = [(x, r, min(s.wall, r)) for x, r in w.taper] if w.taper else [(L / 2, w.r, min(s.wall, w.r))]
            out.append(Beam(w.name, mid, sign * u, secs, METALS.get(w.material, metal)))
    for a, b, r in model.boom:
        a, b = np.array(a, float), np.array(b, float)
        L, mid = np.linalg.norm(b - a), (a + b) / 2
        if L > 0:
            out += [Beam("Boom", mid, g * (b - a) / L, [(L / 2, r, min(s.boom_wall, r))], metal) for g in (1, -1)]
    return out


def study(design, s, extra=None):
    """Everything about one antenna in one wind. extra: (force in N, weight in N) of the parts that hold it, from housing."""
    m = design.model()
    B = beams(m, s)
    for b in B:
        bend(b, s)
        b.out["yields_at"] = survival(b, s)
    force = sum((b.out["root_force"] for b in B), np.zeros(3))
    thin, hang, skin = np.zeros(3), 0.0, 0.0
    a = np.radians(s.direction)
    wind = s.speed * s.gust * np.array([np.cos(a), np.sin(a), 0.0])
    for w in m.wires:                                                           # wires only add their drag and weight
        if 2 * w.r < THIN:
            L, u = w.length(), np.subtract(w.b, w.a) / w.length()
            vn, (ro, ice) = wind - (wind @ u) * u, crust(w.r, s)
            thin += .5 * s.density * DRAG * 2 * ro * L * np.linalg.norm(vn) * vn
            hang += (np.pi * w.r ** 2 * (METALS.get(w.material) or METALS["Copper"]).heavy + ice) * L * G
            skin += 2 * ro * L
    force = force + thin
    if extra is not None:
        force, hang = force + extra[0], hang + extra[1]
    lo, hi = m.extent()
    c = (lo + hi) / 2
    if m.boom:
        c = (np.array(m.boom[0][0]) + np.array(m.boom[0][1])) / 2
    # the turning force on a rotator: drag on each part, at its own distance from the mast
    turn = 0.0
    for b in B:
        o = b.out
        f = o["root_force"]
        p = b.root + b.way * o["length"] / 2 - c
        turn += p[0] * f[1] - p[1] * f[0]
    out = dict(beams=B, force=force, push=float(np.linalg.norm(force)), weight=float(sum(b.out["weight"] for b in B) + hang), torque=float(abs(turn)), centre=c,
               area=float(sum(b.out["area"] for b in B) + skin), setup=s, model=m)
    for b in B:
        b.out["rated_at"] = None if b.out["yields_at"] is None else b.out["yields_at"] / np.sqrt(max(s.safety, 1.0))
    out["element_at"] = min(((b.out["yields_at"], b.name) for b in B if b.out["yields_at"] is not None), default=None)
    if s.ice or s.snow:
        out["notes_ice"] = f"{s.ice * 1000:.0f} mm of ice and {s.snow * 1000:.0f} mm of snow are counted all round every tube and wire, in the same wind"
    if s.mast > 0:
        k = METALS[s.mast_metal]
        mb = Beam("Mast", np.array([c[0], c[1], lo[2] - s.mast]), np.array([0, 0, 1.]), [(s.mast, s.mast_d / 2, min(s.mast_wall, s.mast_d / 2))], k)
        own = bend(mb, s)
        M = own["root_moment"] + out["push"] * s.mast
        _, I = section(s.mast_d / 2, min(s.mast_wall, s.mast_d / 2))
        stress = M * s.mast_d / 2 / I
        tip = out["push"] * s.mast ** 3 / (3 * k.stiff * I) + own["tip"]
        v = s.speed * s.gust
        out["mast"] = dict(beam=mb, moment=float(M), stress=float(stress), share=float(stress / k.yields), tip=float(tip),
                           yields_at=float(v / np.sqrt(stress / k.yields)) if stress > 0 and v > 0 else None)
    out["notes"] = [f"Round bars with a drag coefficient of {DRAG}, held stiffly at the boom. Clamps, coax and insulators are left out."]
    if "notes_ice" in out:
        out["notes"].append(out.pop("notes_ice") + ". Storms with the thickest ice seldom bring the strongest wind: try both")
    if skin:
        out["notes"].append("Wires thinner than 4 mm hang from their supports: their drag and weight are counted, their pull on the supports is not")
    if max((b.out["re"] for b in B), default=0) > 2e5:
        out["notes"].append("The thickest tubes are past the speed where the drag of a smooth bar drops: the load shown is on the safe side")
    return out


# ------------------------------------------------------------ the parts drawn in CAD

ENDS = {"low": "Its lower or rear end", "high": "Its upper or front end", "middle": "Its middle"}


def slices(shape, n=16):
    """A solid (mm) cut across its longest direction: (unit vector, places along it (n,), areas, least second moments, widest
    distance from the middle, all in metres, and the middle of each cut)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Dir, gp_Pln
    from OCP.GProp import GProp_GProps

    from . import cad
    size, lo = cad.extent(shape), cad.low_corner(shape)
    ax = int(np.argmax(size))
    u = np.eye(3)[ax]
    big = float(size.max()) * 2
    x = (np.arange(n) + .5) / n * size[ax]
    A, I, C, M = [], [], [], []
    for q in x:
        p = lo + size / 2
        p[ax] = lo[ax] + q
        f = BRepBuilderAPI_MakeFace(gp_Pln(cad._pnt(p), gp_Dir(*u)), -big, big, -big, big).Face()
        cut = cad.common(f, shape)
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(cut, g)
        a = g.Mass()
        if a < 1e-9:
            A.append(0.0), I.append(0.0), C.append(0.0), M.append(p / 1000)
            continue
        e = cad.extent(cut)
        c = g.CentreOfMass()
        m = g.MatrixOfInertia()
        J = np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])         # about the centre: Jyy of a flat plate is the integral of z^2
        across = [i for i in range(3) if i != ax]
        I.append(min(np.linalg.eigvalsh(J[np.ix_(across, across)])) * 1e-12)
        A.append(a * 1e-6)
        C.append(max(e[across]) / 2000)
        M.append(np.array([c.X(), c.Y(), c.Z()]) / 1000)
    return u, x / 1000, np.array(A), np.array(I), np.array(C), np.array(M)


def housing(parts, s, load=None, n=16):
    """Stress in the solids drawn in CAD as beams held at one place. parts: [dict(name, shape, material, held, carries)]; load: force
    vector (N) of the antenna, wind and weight, carried at the free end by parts that say so. Returns a list of dict(name, share,
    stress, weight, push, area, yields_at, notes)."""
    a = np.radians(s.direction)
    out = []
    for p in parts:
        k = structural().get(p["material"])
        if k is None:
            out.append(dict(name=p["name"], share=None, notes=["Give it a material in CAD"], weight=0.0, push=np.zeros(3), area=0.0))
            continue
        u, x, A, I, C, M = slices(p["shape"], n)
        dx = x[1] - x[0]
        L = dx * n
        wind = s.speed * s.gust * np.array([np.cos(a), np.sin(a), 0.0])
        vn = wind - (wind @ u) * u
        coat = s.ice + s.snow
        there = A > 0
        wide = np.where(there, 2 * (C + coat), 0)
        round_ = np.where(there, np.pi * 2 * C, 0)
        f = .5 * s.density * 2.0 * wide[:, None] * np.linalg.norm(vn) * vn             # flat faces across the wind: drag coefficient 2
        own = (A * k.heavy + round_ * (s.ice * ICE + s.snow * s.snow_weight)) * G
        w = f - own[:, None] * np.array([0, 0, 1.0])
        held = p.get("held", "low")
        at = dict(low=0.0, high=L, middle=L / 2)[held]
        d = x - at
        Mb = np.zeros((n, 3))
        for i in range(n):
            out_ = (d >= d[i]) if d[i] >= 0 else (d <= d[i])
            arm = (d[out_] - d[i])[:, None] * u
            Mb[i] = np.cross(arm, w[out_] * dx).sum(0)
            if p.get("carries") and load is not None:
                tip = (L if d[i] >= 0 else 0.0) - at
                if held != "middle" or d[i] >= 0:
                    Mb[i] += np.cross((tip - d[i]) * u, load)
        Mb = Mb - (Mb @ u)[:, None] * u
        m = np.linalg.norm(Mb, axis=1)
        axial = abs(load @ u) if p.get("carries") and load is not None else 0.0
        stress = np.where(I > 0, m * C / np.maximum(I, 1e-30) + axial / np.maximum(A, 1e-12), 0.0)
        j = int(np.argmax(stress))
        share = float(stress[j] / k.yields)
        out.append(dict(name=p["name"], material=k.name, share=share, stress=float(stress[j]), at=float(x[j]), weight=float((own * dx).sum()), push=(f * dx).sum(0), area=float((wide * dx).sum()),
                        curve=stress, places=M, yields=k.yields, notes=[f"{k.source}"] + ([] if there.all() else ["It is not one piece along its length"])))
    return out
