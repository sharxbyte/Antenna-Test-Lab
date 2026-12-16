"""Wind on an antenna and its mast: drag, bending, the speed at which a tube yields, turning force and humming.

Each tube is a beam held at its middle (an element) or its foot (the mast), with drag spread along it. Metres, newtons, m/s.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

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


METALS = {m.name: m for m in [
    Metal("Aluminium 6061-T6", 241e6, 68.9e9, 2700, "35 ksi least yield, Aluminum Association table 12.1; stiffness and density are handbook values"),
    Metal("Aluminium 6063-T832", 269e6, 68.9e9, 2700, "about 39 ksi, maker's value, see docs/RESEARCH.md; stiffness and density are handbook values"),
    Metal("Copper", 69e6, 117e9, 8960, "soft copper: estimate, hard-drawn copper is several times stronger"),
    Metal("Steel", 240e6, 200e9, 7850, "ordinary structural steel: estimate, read your mast's data sheet")]}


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
    ro = r + s.ice
    q = .5 * s.density * DRAG * 2 * ro * np.linalg.norm(vn)
    drag = q[:, None] * vn                                                      # N/m
    ice = np.pi * (ro ** 2 - r ** 2) * 917                                      # kg/m3 of ice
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
        if feet.get(k) == 0.0:
            out.append(Beam(w.name, a, u, [(L, w.r, min(s.wall, w.r))], METALS.get(w.material, metal)))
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


def study(design, s):
    """Everything about one antenna in one wind."""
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
            vn, ro = wind - (wind @ u) * u, w.r + s.ice
            thin += .5 * s.density * DRAG * 2 * ro * L * np.linalg.norm(vn) * vn
            hang += (np.pi * w.r ** 2 * (METALS.get(w.material) or METALS["Copper"]).heavy + np.pi * (ro ** 2 - w.r ** 2) * 917) * L * G
            skin += 2 * ro * L
    force = force + thin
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
    if skin:
        out["notes"].append("Wires thinner than 4 mm hang from their supports: their drag and weight are counted, their pull on the supports is not")
    if max((b.out["re"] for b in B), default=0) > 2e5:
        out["notes"].append("The thickest tubes are past the speed where the drag of a smooth bar drops: the load shown is on the safe side")
    return out
