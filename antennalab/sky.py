"""Paths by the sky, roughly: when a band opens at the middle of a path, and where a wave sent up at an angle comes down.

Rules of thumb on top of sun.highest, for one reflecting layer. Not a forecast: ITU-R P.533 is on the roadmap.
"""
from __future__ import annotations

import math

import numpy as np

from . import sun

R, LAYER = 6371.0, 300.0                     # km: the Earth, and a usual height of the F2 layer
LONG = 3.0                                   # a long hop returns about three times the frequency straight up does, for a layer this high


def middle(a, b):
    """(lat, lon) halfway along the great circle between two places."""
    (p, l), (q, m) = [[math.radians(v) for v in x] for x in (a, b)]
    x, y = math.cos(q) * math.cos(m - l), math.cos(q) * math.sin(m - l)
    return math.degrees(math.atan2(math.sin(p) + math.sin(q), math.hypot(math.cos(p) + x, y))), (math.degrees(l + math.atan2(y, math.cos(p) + x)) + 180) % 360 - 180


def distance(a, b):
    """km between two places on the globe."""
    (p, l), (q, m) = [[math.radians(v) for v in x] for x in (a, b)]
    return 2 * R * math.asin(math.sqrt(math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin((m - l) / 2) ** 2))


def hop(elevation, h=LAYER):
    """km along the ground that one hop covers when it leaves `elevation` degrees above the horizon."""
    e = np.radians(elevation)
    return 2 * R * (np.arccos(np.clip(R * np.cos(e) / (R + h), -1, 1)) - e)


def angle(km, h=LAYER):
    """Elevation in degrees that brings one hop down `km` away. Below 0: one hop cannot reach."""
    t = km / (2 * R)
    return math.degrees(math.atan2((R + h) * math.cos(t) - R, (R + h) * math.sin(t)))


def returned(f_mhz, straight, elevation, h=LAYER):
    """Whether a wave at this angle comes back: the secant law for a thin layer. straight: the highest frequency returned straight up."""
    s = R * math.cos(math.radians(elevation)) / (R + h)                        # sine of the angle at the layer
    return f_mhz <= straight / math.sqrt(1 - s * s)


def zones(f, lat, lon, when, flux, k=2.0):
    """What the sky does with a frequency (Hz) sent from a place: dict(open, near, far, score, why). near, far: km of ground
    that one hop can reach; near is the skip distance."""
    m = f / 1e6
    el = sun.position(lat, lon, when)[0]
    if not 1.5 <= m <= 54:
        return dict(open=False, why="The sky does not return this frequency" if m > 54 else "The table of sky waves starts at 1.5 MHz", score=0, near=None, far=None, sun=el)
    top = sun.highest(flux, el)
    score, why = [(s, w) for _, s, w in sun.conditions(flux, k, el, 0, [("", m, m)])][0]
    good = [e for e in np.arange(0, 91.0) if returned(m, top / LONG, e)]
    far = float(hop(3.0))
    if not good or score == 0:
        return dict(open=False, why=why, score=0, near=None, far=far, sun=el, top=top)
    return dict(open=True, why=why, score=score, near=float(hop(max(good))) if max(good) < 89.5 else 0.0, far=far, sun=el, top=top)


def path(f, a, b, when, flux, k=2.0):
    """One path by the sky: dict(km, hops, elevation, open, score, why, middle)."""
    km = distance(a, b)
    n = max(1, math.ceil(km / hop(3.0)))
    e = angle(km / n)
    mid = middle(a, b)
    z = zones(f, *mid, when, flux, k)
    ok = z["open"] and returned(f / 1e6, z["top"] / LONG, max(e, 0))
    return dict(km=km, hops=n, elevation=e, open=ok, score=z["score"] if ok else 0, why=z["why"] if ok or not z["open"] else "too steep: the waves go through the layer (the place lies in the skip zone)", middle=mid)
