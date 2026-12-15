"""Air through intake and exhaust passages, for the Wind Tunnel. No engine: the passages are an empty duct.

Every intake feeds one shared duct and every exhaust or thrust port lets it out, as in a flow-through nacelle in a wind
tunnel. Two rules, as the user asked (2026-12-12):
  "speed"     (Wind Tunnel runs) the air enters and leaves at the aircraft's speed and the free stream's pressure, so the
              duct takes nothing from the air: the mass flow is what the intakes catch, density x speed x open area.
  "lossless"  (static aerodynamics, the Stability panel) the duct keeps all of the air's total pressure, with no shock in
              front of the intakes, and the air leaves at the free stream's pressure, so it leaves at the aircraft's
              speed. The flow is the least of what the exits pass, what the intakes pass when choked below Mach 1, and
              above Mach 1 what the intakes catch. Compressible flow tables: NASA Glenn, "Mass flow choking".
With no wind no air passes.

The mouths stay closed faces of the surface (lids). The airflow methods blow air through them at the speed found here
(a transpiration condition), so the air nearby feels the passages; where in and out differ in area, the speed blown
through the exit lids is set so that what goes in comes out. The force of the air inside is added from the momentum
balance of the duct: on each lid, the pressure there and the momentum that crosses it,
-(p - p_free + mass flow x speed / lid area) x lid area x outward direction.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import openings
from .parts import left_out, without
from .model import enclosed
from .thrust import flow_per_area
from .wind import GAMMA, R

OUT_KINDS = ("Thrust port", "Exhaust")


@dataclass
class Mouth:
    name: str
    out: bool                          # True: air leaves the body here
    faces: np.ndarray                  # faces of the outside surface that close it over (the lid)
    area: float                        # open area the air passes, m2
    lid: float                         # area of the lid, m2
    centre: np.ndarray
    n: np.ndarray                      # the way the air goes through it, outward: the opening's axis
    normal: np.ndarray = None          # outward direction of the lid itself; None: the same as n

    def __post_init__(self):
        if self.normal is None:
            self.normal = np.asarray(self.n, float)

    def across(self):
        """The share of the flow direction that crosses the lid, at least 0.2 so a grazing nozzle stays finite."""
        return max(float(np.asarray(self.n) @ self.normal), .2)


@dataclass
class Passages:
    mouths: list
    note: list = field(default_factory=list)

    def code(self, count):
        """Per face of the surface: index of its mouth, or -1."""
        out = np.full(count, -1)
        for i, m in enumerate(self.mouths):
            out[m.faces] = i
        return out

    @property
    def open(self):
        """Whether air can pass at all: at least one way in and one way out."""
        return any(m.out for m in self.mouths) and any(not m.out for m in self.mouths)


# ---------------------------------------------------------------- which faces are mouths

def _patches(V, F, on):
    from .model import Model, pieces
    ids = np.flatnonzero(on)
    if not len(ids):
        return []
    lab = pieces(Model(0, "", V, F[ids]))
    return [ids[lab == p] for p in np.unique(lab)]


_cache = {}


def body(m):
    """(model, Passages): the body the air sees, as openings.outside gives it, with the lid of every passage drawn onto it
    as faces of its own, and which faces close each passage. Kept for the last few models, as it is asked for more than once."""
    import hashlib
    import json
    key = hashlib.sha1(np.ascontiguousarray(m.V).tobytes() + np.ascontiguousarray(m.F).tobytes() + np.ascontiguousarray(m.face_stack).tobytes()
                       + np.ascontiguousarray(m.tags).tobytes() + json.dumps([m.features, m.marks, [s.part for s in m.stacks]], default=str).encode()).hexdigest()
    if key not in _cache:
        if len(_cache) > 4:
            _cache.pop(next(iter(_cache)))
        _cache[key] = _body(m)
    return _cache[key]


def _body(m):
    from dataclasses import replace
    from .wind import geometry
    b = openings.body_of(m) if m.features else m
    cut, note = [], []
    if (n := int(left_out(b, "wind").sum())):
        b = without(b, "wind")
        note.append(f"{n:,} faces are left out of the airflow, as marked in the Model tab")
    b = replace(b, opens=np.full(len(b.F), -1))
    for i, f in enumerate(m.features):
        if f["kind"] == "Window":
            continue
        for k, g in enumerate((f, openings.mirrored(m, f))):
            if g is None:
                continue
            put = openings.apply if b.cad else openings._drape
            try:
                x = put(b, {**g, "kind": "Window"}, 16 * len(cut)) if b.cad else put(b, g, 16 * len(cut))
            except ValueError as e:
                note.append(f"{g['name']}: its mouth could not be drawn on the body for the airflow ({e}), so it is closed over")
                continue
            if b.mesh().is_watertight and not x.mesh().is_watertight:
                note.append(f"{g['name']}: its mouth could not be drawn cleanly on the body for the airflow, so it is closed over")
                continue
            b = x
            cut.append((len(cut), g, k))
    c, n, a = geometry(b.V, b.F)
    mouths = []
    for code, g, k in cut:
        on = np.flatnonzero((b.opens >= 0) & (b.opens // 16 == code) & (a > 0))
        if len(on):
            mouths.append(Mouth(g["name"] + (" (mirrored)" if k else ""), g["kind"] in OUT_KINDS, on, openings.open_area(g), float(a[on].sum()),
                                np.average(c[on], axis=0, weights=a[on]), openings.axis(g), _unit((n[on] * a[on, None]).sum(0))))
    free = openings.unmarked(b)
    rows = [(s.name, s.part == "Exhaust", (b.face_stack == i) & free)
            for i, s in enumerate(b.stacks) if s.part in ("Intake", "Exhaust")]
    rows += [(k["name"], False, b.tags[:, 1] == i) for i, k in enumerate(b.marks) if k["part"] == "Intake cover"]
    for name, out, on in rows:
        parts = _patches(b.V, b.F, on)
        for k, ids in enumerate(parts):
            w = n[ids] * a[ids, None]
            size = float(np.linalg.norm(w.sum(0)))
            if size <= 0:
                continue
            mouths.append(Mouth(name + (f", part {k + 1}" if len(parts) > 1 else ""), out, ids, size, float(a[ids].sum()),
                                np.average(c[ids], axis=0, weights=a[ids]), w.sum(0) / size))
    e = enclosed(b)
    if e.any():
        new = np.cumsum(~e) - 1
        for x in mouths:
            x.faces = new[x.faces[~e[x.faces]]]
        mouths = [x for x in mouths if len(x.faces)]
        b = b.edited(F=b.F[~e], **b.of(~e))
    return b, Passages(mouths, note)


def _unit(v):
    return v / max(np.linalg.norm(v), 1e-300)


def outside(m):
    """(V, F, Passages) of body(m)."""
    b, p = body(m)
    return b.V, b.F, p


# ---------------------------------------------------------------- the air in the duct

def _mach_for(flux, p0, t0, fast=False, g=GAMMA):
    """Mach number that passes this mass flow per area at these total conditions: below 1, or above it with fast."""
    from scipy.optimize import brentq
    top = flow_per_area(p0, t0, 1.0, g)
    if flux >= top:
        return 1.0
    if flux <= 0:
        return 0.0
    if fast:
        return float(brentq(lambda M: flow_per_area(p0, t0, M, g) - flux, 1.0, 50.0, xtol=1e-10))
    return float(brentq(lambda M: flow_per_area(p0, t0, M, g) - flux, 0.0, 1.0, xtol=1e-10))


@dataclass
class State:
    flow: float                        # kg/s through the whole duct
    limit: str                         # what sets it
    per_mouth: list                    # dict(cp, push, blow, mach, flow) for each mouth, in wind units
    force: np.ndarray                  # force of the passages over (dynamic pressure x reference area), body axes
    moment: np.ndarray                 # its moment about the centre, over (dynamic pressure x area x chord)
    rule: str = "speed"


def solve(p: Passages, air, mach, area, centre, chord, rule="speed"):
    """The air in the duct at a flight speed. area, centre, chord: the reference of the result. rule: "speed" or "lossless"."""
    if rule not in ("speed", "lossless"):
        raise ValueError(f"Unknown duct rule {rule}")
    g, M = GAMMA, float(mach)
    ins, outs = [x for x in p.mouths if not x.out], [x for x in p.mouths if x.out]
    rows = [dict(cp=0.0, push=0.0, blow=0.0, mach=0.0, flow=0.0) for _ in p.mouths]
    if not (ins and outs) or M <= 0:
        return State(0.0, "closed" if not (ins and outs) else "still air", rows, np.zeros(3), np.zeros(3), rule)
    k = 1 + (g - 1) / 2 * M ** 2
    p0, t0 = air.p * k ** (g / (g - 1)), air.t * k
    speed = M * air.a
    q = .5 * air.rho * speed ** 2
    a_in, a_out = sum(x.area for x in ins), sum(x.area for x in outs)
    catch = air.rho * speed * a_in
    if rule == "speed":
        limit, mdot = "intakes, at the aircraft's speed", catch
    else:
        limits = {"exits": air.rho * speed * a_out}
        if M < 1:
            limits["intakes choked"] = a_in * float(flow_per_area(p0, t0, 1.0))
        else:
            limits["air caught by the intakes"] = catch
        limit = min(limits, key=limits.get)
        mdot = limits[limit]
    F, Mo = np.zeros(3), np.zeros(3)
    for i, x in enumerate(p.mouths):
        share = mdot * x.area / (a_out if x.out else a_in)
        if rule == "speed" or x.out:                 # at the free stream's speed and pressure
            Mx, px, rho, v = M, air.p, air.rho, speed
        else:
            Mx = _mach_for(share / x.area, p0, t0, M >= 1)
            k = 1 + (g - 1) / 2 * Mx ** 2
            px, T = p0 / k ** (g / (g - 1)), t0 / k
            rho, v = px / (R * T), Mx * np.sqrt(g * R * T)
        cp = (px - air.p) / q
        push = share * v / (q * x.lid)
        rows[i] = dict(cp=float(cp), push=float(push), blow=float((1 if x.out else -1) * share / (rho * x.lid * speed)), mach=float(Mx), flow=float(share))
        f = -(cp * x.normal + push * x.n) * x.lid / area             # pressure on the lid, momentum along the flow
        F += f
        Mo += np.cross(x.centre - np.asarray(centre, float), f) / chord
    return State(float(mdot), limit, rows, F, Mo, rule)


def per_face(p: Passages, s: State, count):
    """(lid, blow, cp, jet) per face of the surface: which faces are lids, the outward air speed through them over the wind
    speed, the pressure coefficient there, and for exhausts the air's speed along the lid (wind units, body axes), so it
    leaves along its nozzle's axis rather than straight out of the face."""
    lid, blow, cp, jet = np.zeros(count, bool), np.zeros(count), np.zeros(count), np.zeros((count, 3))
    for x, r in zip(p.mouths, s.per_mouth):
        lid[x.faces], blow[x.faces], cp[x.faces] = True, r["blow"], r["cp"]
        if x.out:
            jet[x.faces] = r["blow"] / x.across() * (np.asarray(x.n) - (np.asarray(x.n) @ x.normal) * x.normal)
    return lid, blow, cp, jet


def notes(p: Passages, s: State):
    if not p.mouths:
        return []
    if not p.open:
        have = "intakes" if any(not x.out for x in p.mouths) else "exhausts"
        return [f"The model has {have} but no way for the air to {'leave' if have == 'intakes' else 'enter'}, so its passages are closed over for the airflow"]
    if s.flow <= 0:
        return ["With no wind, no air passes through the intakes and exhausts"]
    how = ("enters and leaves at the aircraft's speed and the free stream's pressure, losing nothing" if s.rule == "speed"
           else "keeps all of its total pressure and leaves at the free stream's pressure")
    out = [f"Air passes through the intakes and exhausts as through an empty duct, with no engine: it {how}. {s.flow:.3g} kg/s, set by the {s.limit}"]
    a_in = sum(x.area for x in p.mouths if not x.out)
    a_out = sum(x.area for x in p.mouths if x.out)
    if s.rule == "speed" and abs(a_out / a_in - 1) > .1:
        out.append(f"The exhausts' open area is {a_out / a_in:.2g} times the intakes'. The force counts the air leaving at the aircraft's speed; "
                   "the airflow blows it out of the exhaust faces at the speed that keeps what goes in equal to what comes out")
    for x, r in zip(p.mouths, s.per_mouth):
        out.append(f"{x.name}: air {'leaves' if x.out else 'enters'} at Mach {r['mach']:.2f} through {x.area:.3g} m² open")
    return out
