"""Flight routes on the Test Range: connected line and spline legs, each with its own speed and way of holding its height.

A route is the item's waypoints (east, north, height, speed) with one leg to each, from the item's starting place. A leg
(path["legs"], one dict per waypoint) has:
  shape   "line", or "spline": a cubic Bezier curve from the leg's start to its waypoint through two handles
  h1, h2  the handles as (east, north) offsets from the leg's start and from its waypoint; None places them so the
          curve runs on smoothly through its neighbours (Catmull-Rom tangents over three)
  mode    what the waypoint's height means:
          "sea"      height above sea level, reached in a straight climb along the leg
          "relative" height above the item's starting place, reached the same way
          "terrain"  clearance above the ground or the sea surface, held along the whole leg (it eases from the clearance
                     at the leg's start to this one)
The model only moves: its heading follows the route on the level, with no bank, pitch or engine. After the last waypoint
it goes on along the route's last tangent at the last speed, level unless the last leg climbs in "sea" or "relative"
mode. compile() turns all this into a track of timed points that Item.position follows; it needs the ground, so it is
made again whenever the route or the terrain changes.
"""
from __future__ import annotations

import numpy as np

SHAPES, MODES = ("line", "spline"), ("sea", "relative", "terrain")
STEP = 25.0                       # m between track points along a leg that follows the ground
MOST = 400                        # points on one leg at most


def leg(shape="line", mode="sea", h1=None, h2=None):
    return dict(shape=shape, mode=mode, h1=h1, h2=h2)


def legs_of(path):
    """One leg for each waypoint; legs missing in older projects are straight lines in height above sea."""
    have = list(path.get("legs") or [])
    return [{**leg(), **(have[i] if i < len(have) and have[i] else {})} for i in range(len(path["points"]))]


def handles(path, start):
    """(c1, c2) per leg: the two control points of each curve, in (east, north)."""
    P = np.vstack([np.asarray(start, float)[:2], np.asarray([q[:2] for q in path["points"]], float)])
    n = len(P) - 1
    tangent = np.zeros_like(P)
    for i in range(len(P)):                                       # Catmull-Rom: half the span between the neighbours
        a, b = P[max(i - 1, 0)], P[min(i + 1, n)]
        tangent[i] = (b - a) / (2 if 0 < i < n else 1)
    out = []
    for i, g in enumerate(legs_of(path)):
        a, b = P[i], P[i + 1]
        c1 = a + (np.asarray(g["h1"], float) if g["h1"] is not None else tangent[i] / 3)
        c2 = b + (np.asarray(g["h2"], float) if g["h2"] is not None else -tangent[i + 1] / 3)
        out.append((c1, c2))
    return out


def _curve(a, c1, c2, b, u):
    u = u[:, None]
    return (1 - u) ** 3 * a + 3 * (1 - u) ** 2 * u * c1 + 3 * (1 - u) * u ** 2 * c2 + u ** 3 * b


def compile(path, start, ground):
    """dict(track=[[east, north, height, time]...], exit=[velocity after the end]) for a route.

    start: the item's place (east, north, height). ground(x, y): the height of what lies under each point (the ground,
    or the sea surface), used by "terrain" legs and by "relative" legs only through the start."""
    start = np.asarray(start, float)
    pts = [np.asarray(q, float) for q in path["points"]]
    if not pts:
        return dict(track=[], exit=[0.0, 0.0, 0.0])
    cs = handles(path, start)
    rows, t, z0, here = [], 0.0, float(start[2]), start[:2]
    for i, (q, g) in enumerate(zip(pts, legs_of(path))):
        if g["shape"] not in SHAPES or g["mode"] not in MODES:
            raise ValueError(f"Leg {i + 1}: unknown shape or height mode")
        b = q[:2]
        if g["shape"] == "spline":
            u = np.linspace(0, 1, 200)
            dense = _curve(here, *cs[i], b, u)
            length = np.linalg.norm(np.diff(dense, axis=0), axis=1).sum()
        else:
            length = float(np.linalg.norm(b - here))
        n = int(np.clip(np.ceil(length / STEP), 1, MOST)) if g["mode"] == "terrain" else (48 if g["shape"] == "spline" else 1)
        if g["shape"] == "spline":                                # even steps along the curve, not in its parameter
            s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(dense, axis=0), axis=1))]
            xy = np.stack([np.interp(np.linspace(0, s[-1], n + 1), s, dense[:, k]) for k in (0, 1)], 1) if s[-1] > 0 else np.repeat(here[None], n + 1, 0)
        else:
            w = np.linspace(0, 1, n + 1)[:, None]
            xy = here * (1 - w) + b * w
        along = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
        w = along / along[-1] if along[-1] > 0 else np.linspace(0, 1, len(along))
        if g["mode"] == "terrain":
            floor = np.array([float(ground(x, y)) for x, y in xy])
            z = floor + (z0 - floor[0]) * (1 - w) + q[2] * w
        else:
            top = q[2] + (start[2] if g["mode"] == "relative" else 0.0)
            z = z0 + (top - z0) * w
        X = np.c_[xy, z]
        step = np.linalg.norm(np.diff(X, axis=0), axis=1)
        T = t + np.r_[0, np.cumsum(step / max(q[3], 1e-6))]
        rows += [list(r) for r in np.c_[X, T][(1 if rows else 0):]]
        t, z0, here = float(T[-1]), float(z[-1]), b
        last = (g, xy, z)
    g, xy, z = last
    i = len(pts) - 1
    d = (b - cs[i][1]) if g["shape"] == "spline" else (xy[-1] - xy[0])
    d = d / max(np.linalg.norm(d), 1e-12)
    flat = float(np.linalg.norm(xy[-1] - xy[0])) if g["shape"] == "line" else float(np.linalg.norm(np.diff(xy, axis=0), axis=1).sum())
    climb = (z[-1] - z[0]) / max(flat, 1e-9) if g["mode"] != "terrain" else 0.0
    v = np.r_[d, climb] / np.sqrt(1 + climb ** 2) * pts[-1][3]
    return dict(track=rows, exit=v.tolist())


def follow(path, t):
    """Places at times t along a compiled track, going on along its exit velocity afterwards."""
    T = np.asarray(path["track"], float)
    T[:, 3] += np.arange(len(T)) * 1e-9                           # a leg of no length takes no time
    X = np.stack([np.interp(t, T[:, 3], T[:, k]) for k in range(3)], 1)
    after = t > T[-1, 3]
    if after.any():
        X[after] = T[-1, :3] + (t[after] - T[-1, 3])[:, None] * np.asarray(path["exit"], float)
    return X


def refresh(item, ground):
    """Make an item's track again from its route. Routes without legs keep the straight waypoint legs of older projects."""
    pa = item.path
    if pa.get("kind") == "waypoints" and pa.get("legs") and pa["points"]:
        pa.update(compile(pa, item.pos, ground))
    else:
        pa.pop("track", None)
        pa.pop("exit", None)
