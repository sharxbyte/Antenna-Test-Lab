"""Whether the model can fly: level flight, climb, turns, gliding, hover, and the change from hover to flight on the wings.

A table of forces against angle comes from the airflow (wind.py or flow.py). Everything here is steady flight: forces and
the pitching moment about the centre of gravity add up to zero. Distances in m, masses in kg, body axes as in wind.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from . import section, surfaces, thrust
from . import wind as W

G0 = W.G0
KNOT = 1852 / 3600
ALPHAS = np.array([-4.0, 0.0, 4.0, 8.0, 12.0, 16.0, 20.0, 25.0])
DEFAULT_SKIN = "Aluminium alloy 7039"      # the body's sheet when none is chosen (user, 2026-12-14: aluminium alloy sheet)
SETTINGS = dict(mass=0.0, cg=None, controls=[], height=0.0, warmer=0.0, skin=DEFAULT_SKIN, skin_thick=.002)      # skin: what the body is made of, and how thick in m


def settings(m):
    """The flight settings of a model."""
    s = {**SETTINGS, **(m.air or {})}
    s["controls"] = [k if isinstance(k, W.Control) else W.Control(**k) for k in s["controls"]] + [
        W.Control(name=k["name"], angle=k["angle"], opposite=k["opposite"], limit=k["limit"], trim=k["trim"] and not k["opposite"], pieces=tuple(ps))
        for _, k, ps in surfaces.marked(m) if ps]
    return s


def volume_centre(m):
    """Centre of mass for uniform-density material, or None when the mesh is not a solid."""
    mesh = m.mesh()
    if not mesh.is_watertight:
        return None
    mesh.fix_normals(multibody=True)
    if not np.isfinite(mesh.volume) or mesh.volume <= 0:
        return None
    centre = np.asarray(mesh.center_mass, float)
    return centre if np.isfinite(centre).all() else None


# Structure mass of a metal transport aircraft, kg per m2: Scholz, Aircraft Design lecture 10 "Mass and Centre of Gravity",
# Table 10.2 p. 10-8, from Raymer 1989 (transport column). Wings and tails per m2 of exposed planform, the fuselage per m2 wetted.
WING_KG_M2, TAIL_KG_M2, FUSELAGE_KG_M2 = 49.0, 27.0, 24.0
FUSELAGE_CG = .435                     # of the fuselage length from its nose: 0.42 to 0.45 for jets with engines under the
                                       # wings, Scholz Fig. 10.8 p. 10-19 (Marckwardt 1998, from Torenbeek 1988); the middle is used
THICK = .06                            # a part thicker than this share of the model's length or span is fuselage, not wing or fin


def mass_parts(m, pick=None):
    """A rough split of the model into hollow wings and fins and a fuselage, by the thickness under each face.

    pick: which faces, or all of them. Returns (face centres, face masses in kg, fuselage faces). Wings and tails are skins with ribs: each face carries half
    the figure for exposed planform, as a wing has two skins. The thickness under a face is the shortest of: straight in,
    and two pairs of rays tilted 35 degrees, a pair counting only when both its rays are short (the far skin is near on
    both sides; a corner, such as the rim of a fuselage's end, is near on one side only). A thin part is a fin, at the
    tail figure, when it runs across sideways: the face's normal minus the far skin's normal, which points through the
    part even at a rounded leading edge, is nearly level. Otherwise it is a wing."""
    mesh = m.mesh()
    c, n, a = mesh.triangles_center, mesh.face_normals, mesh.area_faces
    normals = n
    if pick is not None:
        c, n, a = c[pick], n[pick], a[pick]
    start = c - n * 1e-6 * max(m.size(), 1e-9)
    u = np.cross(n, np.where(np.abs(n[:, :1]) < .9, [[1.0, 0, 0]], [[0, 0, 1.0]]))
    u /= np.linalg.norm(u, axis=1)[:, None]
    w = np.cross(n, u)
    k, s_ = np.cos(np.radians(35)), np.sin(np.radians(35))
    rays = (-n, -k * n + s_ * u, -k * n - s_ * u, -k * n + s_ * w, -k * n - s_ * w)
    far = np.full((5, len(c)), np.inf)
    other = np.zeros((5, len(c)), np.int64)
    for i, d in enumerate(rays):
        hit, ray, tri = mesh.ray.intersects_location(start, d, multiple_hits=False)
        far[i, ray] = np.linalg.norm(hit - start[ray], axis=1)
        other[i, ray] = tri
    ways = np.stack([far[0], np.maximum(far[1], far[2]), np.maximum(far[3], far[4])])
    pick = ways.argmin(0)
    deep = ways[pick, np.arange(len(c))]
    deep[~np.isfinite(deep)] = 0.0
    lo, hi = m.V.min(0), m.V.max(0)
    body = deep > THICK * max(hi[0] - lo[0], hi[1] - lo[1])
    first = np.array([0, 1, 3])[pick]                                       # a pair's two rays see the same far skin
    way = n - normals[other[first, np.arange(len(c))]]
    way /= np.maximum(np.linalg.norm(way, axis=1), 1e-12)[:, None]
    fin = ~body & (np.abs(way[:, 2]) < .3)
    kg = a * np.where(body, FUSELAGE_KG_M2, np.where(fin, TAIL_KG_M2, WING_KG_M2) / 2)
    return c, kg, body


SAMPLED = 100_000                      # points on the skin the centre of gravity of a model of more faces is estimated from


def estimated_cg(m):
    """Centre of gravity of the empty structure, estimated from its parts, or None for a model with no faces.

    Wings and fins are hollow, at their skin's own centre. The fuselage's mass sits at FUSELAGE_CG of its length behind its
    nose, at the height and side of its skin's centre. Engines, landing gear, systems, fuel and load are left out."""
    if not len(m.F):
        return None
    if len(m.F) > SAMPLED:                             # five rays from every face took minutes: an even spread of points over the skin
        a = m.mesh().area_faces                        # finds the same centre, each standing for the same share of it
        pick = np.searchsorted(np.cumsum(a), (np.arange(SAMPLED) + .5) / SAMPLED * a.sum()).clip(0, len(a) - 1)
        c, kg, body = mass_parts(m, pick)
        kg = kg / np.maximum(a[pick], 1e-300) * a.sum() / SAMPLED
    else:
        c, kg, body = mass_parts(m)
    total = kg.sum()
    if total <= 0:
        return None
    at = (kg[:, None] * c).sum(0) / total
    if body.any():
        nose, tail = c[body, 0].max(), c[body, 0].min()
        fus = (kg[body, None] * c[body]).sum(0) / kg[body].sum()
        fus[0] = nose - FUSELAGE_CG * (nose - tail)
        thin = ~body
        at = (kg[body].sum() * fus + (kg[thin, None] * c[thin]).sum(0)) / total
    return at if np.isfinite(at).all() else None


def centre_of_gravity(m, cg):
    """Use a typed centre of gravity, or estimate one from the model's parts."""
    if cg is not None:
        return np.asarray(cg, float)
    centre = estimated_cg(m)
    if centre is None:
        raise ValueError("No centre of gravity could be estimated for this model. Enter one manually")
    return centre


@dataclass
class Table:
    """Forces against angle of attack at one Mach number, and what one degree of the trimming controls adds."""
    mach: float
    alpha: np.ndarray
    lift: np.ndarray
    drag: np.ndarray
    pitch: np.ndarray                  # about the body's moment centre
    dlift: np.ndarray
    ddrag: np.ndarray                  # per degree squared
    dpitch: np.ndarray
    limit: float                       # travel of the controls, degrees
    top: float                         # highest angle used, degrees
    area: float
    chord: float
    centre: np.ndarray
    method: str = "Quick"
    note: list = field(default_factory=list)

    def at(self, a, d=0.0):
        f = [np.interp(a, self.alpha, y) for y in (self.lift, self.dlift, self.drag, self.ddrag, self.pitch, self.dpitch)]
        return f[0] + d * f[1], f[2] + d * d * f[3], f[4] + d * f[5]


def stall_angle(body, mach, height=0.0):
    """(highest useful angle in degrees, how it was found). Wings that stall use the section at a quarter of the span;
    wings with sharp, swept edges keep lifting on their vortices, and 25 degrees is the limit the data checked here reach."""
    q = body.sharp()[0]
    if q > .7:
        return 25.0, "Vortices keep the air attached on sharp, swept edges. The limit of 25 degrees is as far as this was compared with measurements"
    try:
        P, _, _ = section.cut(*body.skin, body.centre[1] + .25 * body.span)
        re = max(W.reynolds(W.atmosphere(height), max(mach, .1), body.chord), 1e5)
        d = section.polar(P, re, min(mach, .6), 0, 20, 2)
        top = d["stall"][0] if d["stall"] else 20.0
        lift2 = float(np.interp(top, d["alpha"], d["cl"]))
        slope = 2 * np.pi * body.span ** 2 / body.area / (2 + np.sqrt(4 + (body.span ** 2 / body.area) ** 2))
        return float(np.clip(.9 * np.degrees(lift2 / slope), 6, 25)), "Stall is estimated from the wing section at a quarter of the span, with a tenth taken off for the ends"
    except (ValueError, np.linalg.LinAlgError):
        return 14.0, "No wing section could be cut from this model, so 14 degrees is taken as the stall angle. That is a guess"


def table(body, mach, controls=(), height=0.0, progress=None, stop=None, alphas=ALPHAS):
    """Forces against angle with the quick method."""
    q = W.Quick(body, mach)
    re = max(W.reynolds(W.atmosphere(height), max(mach, .01), body.chord), 1e4)
    moving = any(k.trim for k in controls)
    top, how = stall_angle(body, mach, height)
    base, more, less = [], [], []
    for i, a in enumerate(alphas):
        if stop and stop():
            raise W.Stopped
        base.append(q.run(a, 0, controls, re))
        if moving:
            for to, d in ((more, 5), (less, -5)):
                to.append(q.run(a, 0, [replace(k, angle=k.angle + d) if k.trim else k for k in controls], re))
        if progress:
            progress((i + 1) / len(alphas))
    g = lambda R, n: np.array([getattr(r, n) for r in R])
    z = np.zeros(len(alphas))
    L, D, M = (g(base, n) for n in ("lift", "drag", "pitch"))
    dl, dm = ((g(more, n) - g(less, n)) / 10 if moving else z for n in ("lift", "pitch"))
    dd = np.maximum((g(more, "drag") + g(less, "drag") - 2 * D) / 50, 0) if moving else z
    return Table(mach, np.asarray(alphas, float), L, D, M, dl, dd, dm, min([k.limit for k in controls if k.trim], default=0.0), top,
                 body.area, body.chord, body.centre, "Quick", [*dict.fromkeys(n for r in base for n in r.note), how])


# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# @dataclass
# class Trim:
#     ok: bool
#     why: str
#     alpha: float = 0.0
#     control: float = 0.0
#     thrust: float = 0.0                # needed, N
#     available: float = 0.0
#     lift: float = 0.0
#     drag: float = 0.0
#     load: float = 1.0


def newtons(x):
    """A force in N or kN."""
    return f"{x / 1e3:,.1f} kN" if abs(x) >= 1e4 else f"{x:,.1f} N" if abs(x) >= 10 else f"{x:.3g} N"


# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# def _forces(t, a, d, q):
#     L, D, M = t.at(a, d)
#     return L * q * t.area, D * q * t.area, M * q * t.area * t.chord


# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# def trim(t: Table, mass, cg, air, jets=None, climb=0.0, load=1.0):
#     """Angle, control setting and thrust for steady flight at the table's speed. climb in degrees; load is lift over weight in a turn."""
#     v = t.mach * air.a
#     q = .5 * air.rho * v * v
#     cg = np.asarray(t.centre if cg is None else cg, float)
#     w = mass * G0
#     d0 = np.array([1.0, 0, 0])                                   # push along the nose until the ports say otherwise
#     arm, have = np.zeros(3), np.inf
#     if jets and jets["rows"]:
#         f = jets["force"]
#         size = np.linalg.norm(f)
#         have = size
#         if size > 0:
#             d0 = f / size
#             arm = sum(np.cross(r["at"] - cg, r["thrust"] * r["dir"]) for r in jets["rows"]) / size
#             if d0[0] < .05:
#                 return Trim(False, "The thrust ports do not push the model forward. Turn the jets toward the tail", available=have)
#             if abs(d0[1]) > .02:
#                 return Trim(False, "The thrust ports push the model to one side. Turn the jets, or make the ports a pair", available=have)
#     ram = jets["ram"] if jets else 0.0
#     lead = np.cross(t.centre - cg, np.eye(3))                    # moments of unit forces at the aerodynamic reference

#     def solve(a):
#         """(push along the thrust line, control, force left over across the path) at one angle."""
#         ax = W.wind_axes(a)
#         dlt, T = 0.0, 0.0
#         for _ in range(12):
#             L, D, M = _forces(t, a, dlt, q)
#             along = -(d0 @ ax[0])
#             T = (D + w * np.sin(np.radians(climb))) / max(along, .05)
#             if jets:
#                 T += ram * min(T / max(have, 1e-9), 1) / max(along, .05)
#             F = L * ax[2] + D * ax[0]
#             m = M - (F @ lead)[1] - T * arm[1]                    # nose up about the centre of gravity
#             slope = np.interp(a, t.alpha, t.dpitch) * q * t.area * t.chord
#             if slope == 0:
#                 break
#             new = float(np.clip(dlt - m / slope, -t.limit, t.limit))
#             if abs(new - dlt) < 1e-4:
#                 dlt = new
#                 break
#             dlt = new
#         L, D, M = _forces(t, a, dlt, q)
#         F = L * ax[2] + D * ax[0]
#         m = M - (F @ lead)[1] - T * arm[1]
#         return T, dlt, L + T * (d0 @ ax[2]) - load * w * np.cos(np.radians(climb)), m, L, D
#     grid = np.linspace(max(t.alpha[0], -4), t.top, 60)
#     left = np.array([solve(a)[2] for a in grid])
#     k = np.flatnonzero((left[:-1] < 0) & (left[1:] >= 0))
#     if not len(k):
#         if left[0] >= 0:
#             return Trim(False, "There is more lift than weight even at a nose-down angle of 4 degrees")
#         L = max(solve(a)[4] for a in grid)
#         return Trim(False, f"Too slow: the most lift here carries {100 * L / (load * w):.0f}% of the weight", grid[-1], 0, 0, have, L)
#     a0, a1 = grid[k[0]], grid[k[0] + 1]
#     for _ in range(40):
#         a = (a0 + a1) / 2
#         a0, a1 = (a, a1) if solve(a)[2] < 0 else (a0, a)
#     T, d, _, m, L, D = solve(a)
#     out = Trim(True, "", float(a), float(d), float(T), float(have), float(L), float(D), load)
#     if abs(m) > 2e-3 * w * t.chord:
#         out.ok = False
#         way = "up" if m > 0 else "down"
#         out.why = f"The nose turns {way}: " + (f"the controls are at their limit of {t.limit:.0f}°" if t.limit else "there is no control to hold it") \
#                   + ". Move the centre of gravity " + ("forward" if m > 0 else "back")
#     elif T > have * 1.0005:
#         out.ok, out.why = False, f"It needs {newtons(T)} of thrust and has {newtons(have)}"
#     return out


def margin(t: Table, cg=None):
    """Distance from the centre of gravity back to the point where lift changes act, in chords. Positive is stable."""
    cg = np.asarray(t.centre if cg is None else cg, float)
    on = t.alpha <= min(t.top, 8)
    a = np.polyfit(t.lift[on], t.pitch[on], 1)[0]
    return float(-a + (cg[0] - t.centre[0]) / t.chord)


# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# def powered(t: Table, mass, cg, air, jets):
#     """Level flight, the steepest climb and the tightest level turn at the table's speed."""
#     level = trim(t, mass, cg, air, jets)
#     out = dict(level=level, climb=None, turn=None)
#     if not level.ok:
#         return out

#     def most(make, lo, hi):
#         if make(hi).ok:
#             return hi
#         for _ in range(24):
#             x = (lo + hi) / 2
#             lo, hi = (x, hi) if make(x).ok else (lo, x)
#         return lo
#     v = t.mach * air.a
#     if jets and jets["rows"]:
#         c = most(lambda x: trim(t, mass, cg, air, jets, climb=x), 0.0, 85.0)
#         out["climb"] = dict(angle=c, rate=v * np.sin(np.radians(c)))
#     n = most(lambda x: trim(t, mass, cg, air, jets, load=x), 1.0, 12.0)
#     out["turn"] = dict(load=n, rate=float(np.degrees(G0 * np.sqrt(max(n * n - 1, 0)) / v)), radius=float(v * v / (G0 * np.sqrt(n * n - 1))) if n > 1.001 else np.inf)
#     return out


# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# def gliding(t: Table, mass, cg, air):
#     """Best glide, least sink and stall speed without thrust. The table's speed only sets the corrections for thin air."""
#     cg = np.asarray(t.centre if cg is None else cg, float)
#     a = np.linspace(0, t.top, 80)
#     L, D, hold = [], [], []
#     for x in a:
#         d = 0.0
#         for _ in range(8):
#             l, c, m = t.at(x, d)
#             F = l * W.wind_axes(x)[2] + c * W.wind_axes(x)[0]
#             m = m - np.cross(t.centre - cg, F)[1] / t.chord
#             s = np.interp(x, t.alpha, t.dpitch)
#             if not s:
#                 break
#             d = float(np.clip(d - m / s, -t.limit, t.limit))
#         l, c, _ = t.at(x, d)
#         L.append(l)
#         D.append(c)
#         hold.append(abs(m) < 5e-3)
#     L, D, hold = np.array(L), np.array(D), np.array(hold)
#     w = mass * G0
#     ok = L > .02
#     out = dict(alpha=a, lift=L, drag=D, held=bool(hold[ok].any()) if ok.any() else False)
#     if not ok.any():
#         return {**out, "ratio": 0.0}
#     r = np.where(ok, L / np.maximum(D, 1e-9), 0)
#     v = np.sqrt(2 * w / (air.rho * t.area * np.sqrt(np.maximum(L, 1e-3) ** 2 + D ** 2)))
#     sink = np.where(ok, v * D / np.sqrt(L ** 2 + D ** 2), np.inf)
#     k, s = int(r.argmax()), int(sink.argmin())
#     out.update(ratio=float(r[k]), ratio_speed=float(v[k]), ratio_alpha=float(a[k]), sink=float(sink[s]), sink_speed=float(v[s]),
#                stall=float(np.sqrt(2 * w / (air.rho * t.area * L.max()))), top=float(L.max()))
#     return out


# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# def hover(m, mass, cg, centre, jets, height):
#     """Whether the ports lift the weight and hold it level at a height of the model's lowest point above the ground."""
#     w = mass * G0
#     cg = np.asarray(centre if cg is None else cg, float)
#     rows = jets["rows"]
#     up = sum(r["thrust"] * r["dir"][2] for r in rows)
#     side = np.linalg.norm(sum((r["thrust"] * r["dir"][:2] for r in rows), np.zeros(2)))
#     low = min((r["at"][2] for r in rows if r["dir"][2] > .7), default=0.0) - m.V[:, 2].min()
#     change, how = thrust.ground_loss(m, rows, height + max(low, 0))
#     M = sum((np.cross(r["at"] - cg, r["thrust"] * r["dir"]) for r in rows), np.zeros(3))
#     out = dict(lift=up * (1 + change), free=up, weight=w, change=change, how=how, moment=M, side=side, share=None)
#     # the share of full thrust each port would need to carry the weight without turning the body
#     if rows and up > 0:
#         from scipy.optimize import lsq_linear
#         s = max(np.ptp(m.V, axis=0).max(), 1e-6)
#         A = np.array([[r["thrust"] * r["dir"][2] * (1 + change), *(np.cross(r["at"] - cg, r["thrust"] * r["dir"]) / s)] for r in rows]).T / w
#         movable = np.array([r.get("controllable", True) for r in rows])
#         fixed = ~movable
#         target = np.array([1.0, 0, 0, 0]) - A[:, fixed].sum(1)
#         x = np.ones(len(rows))
#         if movable.any():
#             x[movable] = lsq_linear(A[:, movable], target, (0, 1)).x
#             left = A[:, movable] @ x[movable] - target
#         else:
#             left = -target
#         out["share"], out["left"] = x, left
#     out["ok"] = bool(out["share"] is not None and np.abs(out["left"]).max() < .01)
#     if not rows or up <= 0:
#         out["why"] = "No port pushes the model up. Turn a port downward"
#     elif out["lift"] < w:
#         out["why"] = f"The thrust lifts {100 * out['lift'] / w:.0f}% of the weight"
#     elif not out["ok"]:
#         out["why"] = "The ports cannot lift the weight and hold it level at once, whatever their shares. Move the centre of gravity or a port"
#     else:
#         out["why"] = f"It can hover, using {100 * float(np.dot(x, [r['thrust'] for r in rows]) / sum(r['thrust'] for r in rows)):.0f}% of the thrust"
#     return out


# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# def transition(t: Table, mass, air, jets, speeds=None):
#     """Thrust needed from hover up to flight on the wings, with the ports free to turn. Forces only, not moments."""
#     w, have = mass * G0, jets["gross"]
#     stall = np.sqrt(2 * w / (air.rho * t.area * max(t.at(t.top)[0], 1e-3)))
#     v = np.linspace(0, 1.3 * stall, 27) if speeds is None else np.asarray(speeds, float)
#     need, angle, alpha = [], [], []
#     for x in v:
#         q = .5 * air.rho * x * x * t.area
#         best = None
#         for a in np.linspace(0, t.top, 26):
#             L, D, _ = t.at(a)
#             up, fwd = w - L * q, D * q + jets["ram"] * (x / max(jets["mach"] * air.a, 1e-9) if jets["mach"] else 0)
#             if up < 0:                                           # more lift than weight is not steady flight
#                 continue
#             T = np.hypot(up, fwd)
#             if best is None or T < best[0]:
#                 best = (T, np.degrees(np.arctan2(up, fwd)) - a, a)
#         best = best or (np.nan, np.nan, np.nan)
#         need.append(best[0])
#         angle.append(best[1])
#         alpha.append(best[2])
#     need = np.array(need)
#     ok = bool(np.nanmax(need) <= have)
#     return dict(speed=v, need=need, angle=np.array(angle), alpha=np.array(alpha), have=have, ok=ok, stall=float(stall))


# ---------------------------------------------------------------- paths on the test range

# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# def envelope(tables, mass, cg, jets_at, height, warmer=0.0):
#     """What the model can do at each calculated speed, kept with the project for the test range."""
#     air = W.atmosphere(height, warmer)
#     rows = []
#     for t in tables:
#         p = powered(t, mass, cg, air, jets_at(t.mach))
#         rows.append(dict(speed=t.mach * air.a, level=p["level"].ok, why=p["level"].why, climb=p["climb"]["angle"] if p["climb"] else 0.0,
#                          load=p["turn"]["load"] if p["turn"] else 0.0))
#     return dict(height=float(height), rows=rows)


# PARKED: trim, powered, gliding and hover flight, and path checks need mass, control surfaces and engine thrust, which are out of scope (static aircraft); kept for reimplementation.
# def path_problems(item, env, duration=None, hover_ok=False):
#     """Parts of an object's path it cannot fly: a list of (start, end, reason) in seconds."""
#     if not env or not env["rows"] or item.path["kind"] == "still":
#         return []
#     rows = sorted(env["rows"], key=lambda r: r["speed"])
#     V = np.array([r["speed"] for r in rows])
#     if item.path["kind"] == "waypoints":
#         P = np.vstack([item.pos, [p[:3] for p in item.path["points"]]]).astype(float)
#         s = np.array([p[3] for p in item.path["points"]], float)
#         d = np.linalg.norm(np.diff(P, axis=0), axis=1)
#         T = np.r_[0, np.cumsum(d / np.maximum(s, 1e-6))]
#         up = np.degrees(np.arcsin(np.clip(np.diff(P[:, 2]) / np.maximum(d, 1e-9), -1, 1)))
#         legs = list(zip(T[:-1], T[1:], s, up))
#     else:
#         p = item.path
#         v = float(np.hypot(p["speed"], p["climb"]))
#         legs = [(0.0, float(duration or 0.0), v, float(np.degrees(np.arctan2(p["climb"], max(p["speed"], 1e-9)))))]
#     out = []
#     for a, b, v, climb in legs:
#         if v < .5:
#             why = None if hover_ok else "it cannot hover"
#         elif v > V[-1] * 1.02:
#             why = f"faster than the {V[-1]:.0f} m/s it was tested at"
#         else:
#             k = int(np.clip(np.searchsorted(V, v), 0, len(V) - 1))
#             near = rows[k] if k == 0 or abs(V[k] - v) < abs(V[k - 1] - v) else rows[k - 1]
#             if v < V[0] * .98 and not hover_ok:
#                 why = f"slower than the {V[0]:.0f} m/s it was tested at"
#             elif not near["level"]:
#                 why = near["why"][0].lower() + near["why"][1:]
#             elif climb > near["climb"] + .05:
#                 why = f"it climbs at {climb:.0f}° and can do {near['climb']:.0f}° at this speed"
#             else:
#                 why = None
#         if why:
#             out.append((float(a), float(b), why))
#     return out
