"""Fox hunting: bearings taken at several places, and where they cross.

A bearing is (x, y, degrees clockwise from north), on the map's flat ground: x east, y north, metres. Each bearing is a ray.
The best place is the point with the least sum of squared distances to the rays' lines (least squares, closed form), kept
only if it lies in front of every observer. Over a few km the map's flat-Earth view is good; for longer bearings, great
circles would be needed.
"""
from __future__ import annotations

import numpy as np


def way(bearing):
    """Unit vector (east, north) of a bearing in degrees from north."""
    b = np.radians(bearing)
    return np.array([np.sin(b), np.cos(b)])


def crossing(bearings):
    """dict(x, y, spread, ahead, why) for two or more bearings. spread: RMS distance from the point to the lines, m, a
    measure of how well they agree. ahead: whether the point is in front of every observer. None if they are all parallel."""
    if len(bearings) < 2:
        return None
    A, b = np.zeros((2, 2)), np.zeros(2)
    lines = []
    for x, y, br in bearings:
        u = way(br)
        n = np.eye(2) - np.outer(u, u)                     # projects onto the line's normal
        A += n
        b += n @ np.array([x, y], float)
        lines.append((np.array([x, y], float), u, n))
    if abs(np.linalg.det(A)) < 1e-6 * max(np.trace(A) ** 2, 1e-30):
        return None
    p = np.linalg.solve(A, b)
    d = [float(np.linalg.norm(n @ (p - o))) for o, u, n in lines]
    ahead = all(float((p - o) @ u) > 0 for o, u, n in lines)
    why = "" if ahead else "The lines cross behind at least one observer: one bearing may point the wrong way, or be a reflection"
    return dict(x=float(p[0]), y=float(p[1]), spread=float(np.sqrt(np.mean(np.square(d)))), ahead=ahead, why=why)


def bearing_to(a, b):
    """Degrees clockwise from north from point a to point b."""
    return float(np.degrees(np.arctan2(b[0] - a[0], b[1] - a[1])) % 360)
