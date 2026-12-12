"""Air through intakes, gas through outlets, ejectors, and the lift that jets lose near the ground.

Flow at the choked limit from total pressure and temperature (NASA Glenn, compressible mass flow rate). Added fuel is left
out. Ejectors: momentum and mass balance of a straight mixing duct without density differences, the incompressible case of
Alperin and Wu 1983, reduced by a typed efficiency. Ground: Kuhn and others 1991, NASA TM-102261 (one jet) and TM-102268 (two).
"""
from __future__ import annotations

import numpy as np

from . import openings
from .wind import GAMMA, R, atmosphere

HOT = 1.33                              # ratio of specific heats of turbine exhaust, the usual engineering value
JET = dict(ratio=2.0, temp=900.0, cold=0.0, cold_ratio=1.8, cold_temp=350.0, ejector=0.0, mixing=.85, tilt=0.0, aim=0.0)
RECOVERY = .97                          # share of total pressure kept at the lip and grid. An assumption


def flow_per_area(p, t, mach=1.0, g=GAMMA):
    """Mass flow in kg/s per m2 from total pressure, total temperature and Mach number."""
    return p / np.sqrt(t) * np.sqrt(g / R) * mach * (1 + (g - 1) / 2 * mach ** 2) ** (-(g + 1) / (2 * (g - 1)))


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def shock_recovery(mach, g=GAMMA):
#     """Share of total pressure left behind a normal shock."""
#     if mach <= 1:
#         return 1.0
#     m = mach ** 2
#     return float(((g + 1) * m / ((g - 1) * m + 2)) ** (g / (g - 1)) * ((g + 1) / (2 * g * m - (g - 1))) ** (1 / (g - 1)))


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def total(air, mach, g=GAMMA):
#     k = 1 + (g - 1) / 2 * mach ** 2
#     return air.p * k ** (g / (g - 1)), air.t * k


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def jet_of(f):
#     return {**JET, **f.get("jet", {})}


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def every(m):
#     """All intakes and outlets: the ones cut into the model, then the faces marked as such."""
#     return [f for f in m.features if f["kind"] != "Window"] + openings.marked(m)


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def intakes(m, air, mach):
#     """One row per intake: name, open area, share of pressure kept, and the most air it can pass in kg/s."""
#     p, t = total(air, mach)
#     out = []
#     for f in every(m):
#         if f["kind"] == "Intake":
#             n = 2 if m.mirror and f["both"] else 1
#             keep = f.get("recovery", RECOVERY) * shock_recovery(mach)
#             a = n * openings.flow_area(f)
#             out.append(dict(name=f["name"], area=a, keep=keep, flow=a * float(flow_per_area(p * keep, t))))
#     return out


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def nozzle(area, p0, pt, tt, g=GAMMA):
#     """(mass flow, speed, pressure, Mach number) at the end of a narrowing outlet."""
#     r = pt / p0
#     if r <= 1:
#         return 0.0, 0.0, p0, 0.0
#     m = min(np.sqrt(2 / (g - 1) * (r ** ((g - 1) / g) - 1)), 1.0)
#     k = 1 + (g - 1) / 2 * m * m
#     t = tt / k
#     return float(area * flow_per_area(pt, tt, m, g)), float(m * np.sqrt(g * R * t)), float(pt / k ** (g / (g - 1))), float(m)


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def ejector(area):
#     """(gain in thrust without losses, outside air drawn in per unit of jet) for a mixing duct `area` times the jet's."""
#     if area <= 1:
#         return 1.0, 0.0
#     from scipy.optimize import brentq
#     n = area - 1                                                # outside air's share of the duct, in jet areas

#     # jet speed 1 at the pressure around. In the duct the pressure is lower by half the square of the outside air's speed u
#     def left(u):
#         v = np.sqrt(1 + u * u)
#         w = (v + n * u) / area                                  # speed after mixing
#         return -u * u / 2 * area + v * v + n * u * u - area * w * w
#     u = brentq(left, 0, 2) if left(0.0) * left(2.0) < 0 else 0.0
#     v = np.sqrt(1 + u * u)
#     w = (v + n * u) / area
#     return float(area * w * w / v), float(n * u / v)


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def ports(m, air, mach):
#     """One row per controllable thruster or residual exhaust outlet at full flow."""
#     v0 = mach * air.a
#     out = []
#     for i, f in enumerate(every(m)):
#         if f["kind"] not in ("Thrust port", "Exhaust"):
#             continue
#         j = jet_of(f)
#         s = float(np.clip(j["cold"], 0, .95))
#         ratio = (1 - s) * j["ratio"] + s * j["cold_ratio"]       # streams mixed before the outlet, weighed by mass
#         tt = (1 - s) * j["temp"] + s * j["cold_temp"]
#         g = (1 - s) * HOT + s * GAMMA if tt > 500 else GAMMA
#         a = openings.flow_area(f)
#         flow, speed, p, me = nozzle(a, air.p, ratio * air.p, tt, g)
#         push = flow * speed + (p - air.p) * a
#         gain, drawn = ejector(j["ejector"])
#         drawn *= np.sqrt(tt / air.t)                            # thinner hot gas moves more outside air per kilogram
#         gain = 1 + j["mixing"] * (gain - 1)
#         for g_ in [f] + ([openings.mirrored(m, f)] if m.mirror and f["both"] else []):
#             q = {**g_, "tilt": j["tilt"], "aim": j["aim"]} if j["tilt"] else g_
#             d = -openings.axis(q)                               # the push is opposite to the gas
#             at = np.asarray(openings.frame(g_)[0], float)
#             out.append(dict(feature=i, source=f.get("at_list", ("feature", i)), kind=f["kind"], controllable=f["kind"] == "Thrust port",
#                             name=f["name"], at=at, dir=d, area=a, flow=flow, speed=speed, mach=me, gross=push * gain, gain=gain,
#                             drag=(flow + drawn * flow * j["mixing"]) * v0, ratio=ratio, temp=tt, d=2 * np.sqrt(a / np.pi)))
#     return out


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def tailward(f, tilt):
#     """The aim, in degrees, that turns the gas of a port most nearly toward the tail at this tilt."""
#     a = np.arange(0.0, 360.0, 5.0)
#     return float(a[np.argmin([openings.axis({**f, "tilt": tilt, "aim": x})[0] for x in a])])


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def balance(m, height=0.0, mach=0.0, warmer=0.0):
#     """Route intake flow through controllable thrusters first, then residual exhaust outlets."""
#     air = atmosphere(height, warmer)
#     rows, ins = ports(m, air, mach), intakes(m, air, mach)
#     thrusters = [r for r in rows if r["controllable"]]
#     exhausts = [r for r in rows if not r["controllable"]]
#     need, have = sum(r["flow"] for r in thrusters), sum(r["flow"] for r in ins)
#     share = min(1.0, have / need) if ins and need > 0 else 1.0 if thrusters else 0.0
#     supply = have if ins else need if thrusters else 0.0
#     for r in thrusters:
#         r["share"] = share
#         r["flow_used"] = r["flow"] * share
#         r["thrust"] = r["gross"] * share
#         r["ram"] = r["drag"] * share
#     routed = sum(r["flow_used"] for r in thrusters)
#     residual = max(0.0, supply - routed)
#     exhaust_capacity = sum(r["flow"] for r in exhausts)
#     exhaust_share = min(1.0, residual / exhaust_capacity) if exhaust_capacity > 0 else 0.0
#     for r in exhausts:
#         r["share"] = exhaust_share
#         r["flow_used"] = r["flow"] * exhaust_share
#         r["thrust"] = r["gross"] * exhaust_share
#         r["ram"] = r["drag"] * exhaust_share
#     exhausted = sum(r["flow_used"] for r in exhausts)
#     unrouted = max(0.0, residual - exhausted)
#     if not rows:
#         limit = "There is no exhaust. Mark its faces, or add a thrust port, in the Model tab"
#     elif not ins and thrusters:
#         limit, have = "There is no intake, so the thrusters are taken as fully supplied", np.inf
#     elif not ins:
#         limit = "There is no intake to supply the residual exhaust"
#     elif have < need:
#         limit = f"The intakes are the limit. They pass {have:.3g} kg/s and the thrusters could pass {need:.3g} kg/s"
#     elif unrouted > 1e-12:
#         if exhausts:
#             limit = f"The residual exhaust outlets are the limit. They pass {exhausted:.3g} kg/s and {unrouted:.3g} kg/s has no outlet"
#         else:
#             limit = f"The outlets are the limit. The thrusters pass {need:.3g} kg/s and {residual:.3g} kg/s has no residual exhaust outlet"
#     elif exhausts and residual > 0:
#         limit = f"The thrusters use {routed:.3g} kg/s and residual exhaust carries {exhausted:.3g} kg/s"
#     elif thrusters:
#         limit = f"The outlets are the limit. They pass {need:.3g} kg/s and the intakes could supply {have:.3g} kg/s"
#     else:
#         limit = f"Residual exhaust carries {exhausted:.3g} kg/s"
#     F = sum((r["thrust"] * r["dir"] for r in rows), np.zeros(3))
#     return dict(rows=rows, intakes=ins, share=share, limit=limit, need=need, have=have, residual=residual, unrouted=unrouted,
#                 force=F, gross=sum(r["thrust"] for r in rows), ram=sum(r["ram"] for r in rows), air=air, mach=mach)


# ---------------------------------------------------------------- near the ground

# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def plan(V, F, n=400):
#     """The model's shadow from above as a grid of points: (points, area of each)."""
#     from .flow import _hits
#     lo, hi = V.min(0), V.max(0)
#     h = np.sqrt((hi[0] - lo[0]) * (hi[1] - lo[1]) / n ** 2 * 4) or 1e-9
#     c = (np.arange(lo[0] + h / 2, hi[0], h), np.arange(lo[1] + h / 2, hi[1], h), np.zeros(1))
#     i, j, _, _ = _hits(V, F, c, 2)
#     k = np.unique(i * len(c[1]) + j)
#     return np.c_[c[0][k // len(c[1])], c[1][k % len(c[1])]], h * h


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def mean_diameter(P, cell, at):
#     """Angular mean diameter of the shadow about a jet (Wyatt): twice the mean distance to the rim over all directions."""
#     r = np.hypot(*(P - at).T)
#     a = ((np.arctan2(*(P - at).T[::-1]) + np.pi) / (2 * np.pi) * 72).astype(int) % 72
#     far = np.zeros(72)
#     np.maximum.at(far, a, r + np.sqrt(cell) / 2)
#     return float(2 * far.mean())


# PARKED: engine thrust is out of scope (static aircraft); kept for reimplementation.
# def ground_loss(m, rows, height):
#     """Change of lift over thrust at a height of the jets above the ground, with the two-jet method where it applies.
#     Returns (change, note). Negative is a loss."""
#     down = [r for r in rows if r["dir"][2] > .7 and r["thrust"] > 0]
#     if not down:
#         return 0.0, None
#     P, cell = plan(m.V, m.F)
#     S, A = len(P) * cell, sum(r["area"] for r in down)
#     de = 2 * np.sqrt(A / np.pi)
#     npr = np.mean([r["ratio"] for r in down])
#     rim = sum(np.pi * r["d"] for r in down)
#     free = -1e-4 * np.sqrt(S / A) * (rim / de) ** 1.58 * npr ** -.5
#     h = max(height, .5 * de)
#     w = np.array([r["thrust"] for r in down])
#     if len(down) == 2 and w.min() > .7 * w.max():
#         a, b = (np.asarray(r["at"][:2]) for r in down)
#         e = np.linalg.norm(a - b) / 2
#         d = down[0]["d"]
#         if e > .75 * d:
#             u, mid = (a - b) / (2 * e), (a + b) / 2
#             x = (P - mid) @ u                                   # along the line between the jets
#             up = e / (e + h)
#             x0 = .8 * (S / A) ** -.21 * np.sqrt(h / e) * e
#             dS = (np.abs(x) < x0).sum() * cell
#             top = (8 * up ** 3.3 if up > .4 else 95 * up ** 6) * (e / d) ** -2 * (S / A) ** -.25
#             lift = .5 * dS / (2 * A) * top
#             loss = 0.0
#             for s in (1, -1):
#                 S1 = (s * x > 0).sum() * cell
#                 Ss = max((s * x > e).sum() * cell, .02 * S1)
#                 Sv = max(S1 - Ss - dS / 2, .02 * S1)
#                 low = -.71 * (e / d) ** -2 * (S1 / A) ** .25 * up ** 3.5
#                 k = .1 * (Sv / Ss) ** .55 * (e / d) ** 2 * npr ** -.12 * (h / de) ** (1.3 * (Sv / Ss) ** -.25 - 1)
#                 loss += k * low * max(S1 - dS / 2, 0) / (2 * A)
#             return float(np.clip(free + lift + loss, -1, .5)), "Two-jet method of NASA TM-102268, with the gain where the jets meet and rise"
#     D = np.mean([mean_diameter(P, cell, np.asarray(r["at"][:2])) for r in down])
#     x = h / max(D - de, .05 * D)
#     near = -.015 * x ** -2.1
#     note = "One-jet formula quoted in NASA TM-102261. The report finds that such formulas often show too little loss"
#     if len(down) > 1:
#         note += ". Lift gained where jets meet is left out, because the method for it covers two equal jets only"
#     return float(np.clip(free + near, -1, 0)), note
