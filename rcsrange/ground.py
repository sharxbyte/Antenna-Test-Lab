"""Ground types over the range: what the ground is made of, how rough it is for the wind, and what stands on it.

One layer holds them all: an imported grid (land cover), then imported areas, then the areas drawn by hand, then rivers.
Later ones lie on top, so a new import never erases a hand edit. Values are in data/terrain/ground_types.csv with sources."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .const import data_dir

UNSET = 255                                  # in a grid: no ground type known there
OPEN_Z0 = 0.03                               # m, the standard open terrain of wind measurement, where no type is set (WMO-No. 8)
CLEARING = 30.0                              # m around a sensor kept clear of trees and buildings: it is not hidden by its own cover


@dataclass(frozen=True)
class GroundType:
    name: str
    z0: float                                # roughness length, m
    radar: str                               # radar ground material, or "water"
    cover: float                             # height that blocks sight, m (forest and town)
    cover_method: str
    worldcover: tuple                        # ESA WorldCover classes that become this type


@lru_cache(maxsize=None)
def types():
    with open(data_dir() / "terrain/ground_types.csv", encoding="utf-8-sig", newline="") as f:
        return [GroundType(r["type"], float(r["z0_m"]), r["radar_ground"], float(r["cover_m"] or 0), r["cover_method"],
                           tuple(int(v) for v in r["worldcover"].split(";") if v)) for r in csv.DictReader(f)]


def names():
    return [t.name for t in types()]


def index(name):
    return names().index(name)


WATER = "water"


@dataclass
class CoverMap:
    """A grid of ground-type indices (UNSET where unknown). Row 0 is the southern edge, as in terrain.HeightMap."""
    k: np.ndarray
    dx: float
    dy: float
    x0: float
    y0: float
    credit: str = ""
    tiles: tuple = ()          # WorldCover squares already read, including open-sea ones that have no file (names, see landcover)
    total: int = 0             # squares the grid needs altogether; 0 where it is not known (a grid from an older build)

    def sample(self, x, y):
        ny, nx = self.k.shape
        j = np.round((np.asarray(x, float) - self.x0) / self.dx).astype(int)
        i = np.round((np.asarray(y, float) - self.y0) / self.dy).astype(int)
        inside = (i >= 0) & (i < ny) & (j >= 0) & (j < nx)
        out = np.full(np.shape(inside), UNSET, np.int64)
        out[inside] = self.k[i[inside], j[inside]]
        return out


def inside(x, y, poly):
    """Whether points (x, y) lie inside a closed outline [[x, y], ...] (even-odd rule)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    P = np.asarray(poly, float)
    out = np.zeros(np.broadcast(x, y).shape, bool)
    if len(P) < 3:
        return out
    lo, hi = P.min(0), P.max(0)
    box = (x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1])
    if not box.any():
        return out
    xs, ys = np.broadcast_to(x, out.shape)[box], np.broadcast_to(y, out.shape)[box]
    hit = np.zeros(len(xs), bool)
    for (ax, ay), (bx, by) in zip(P, np.roll(P, -1, 0)):
        cross = (ay > ys) != (by > ys)
        with np.errstate(divide="ignore", invalid="ignore"):
            at = ax + (ys - ay) * (bx - ax) / (by - ay)
        hit ^= cross & (xs < at)
    out[box] = hit
    return out


def to_line(x, y, pts):
    """Distance from points (x, y) to a polyline [[x, y], ...]."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    P = np.asarray(pts, float)[:, :2]
    d = np.full(np.broadcast(x, y).shape, np.inf)
    for a, b in zip(P[:-1], P[1:]):
        v = b - a
        L = max(float(v @ v), 1e-12)
        s = np.clip(((x - a[0]) * v[0] + (y - a[1]) * v[1]) / L, 0, 1)
        d = np.minimum(d, np.hypot(x - a[0] - s * v[0], y - a[1] - s * v[1]))
    return d


def river_heights(h, x, y, stroke):
    """Cut a river channel into heights h: flat at its bed across its width, with banks a quarter of the width wide."""
    _, pts, width, bed = stroke[:4]
    d = to_line(x, y, pts)
    bank = width / 4
    cut = np.where(d <= width / 2, bed, bed + (d - width / 2) / bank * (h - bed))
    return np.where(d < width / 2 + bank, np.minimum(h, cut), h)


def scatter_points(site, kinds=("forest", "rock"), most=300, seed=7):
    """A few hundred places for low-poly trees and rocks in the forest and rock areas, the same each time.
    Returns [(type name, x, y)]."""
    areas = [s for s in site.cover_import + site.cover_strokes if s[1] in kinds and len(s[2]) >= 3]
    if site.cover_grid is not None:
        g = site.cover_grid
        ny, nx = g.k.shape
        areas.append(("grid", None, [[g.x0, g.y0], [g.x0 + g.dx * (nx - 1), g.y0], [g.x0 + g.dx * (nx - 1), g.y0 + g.dy * (ny - 1)],
                                     [g.x0, g.y0 + g.dy * (ny - 1)]]))
    if not areas:
        return []
    boxes = np.array([[*np.min(a[2], 0), *np.max(a[2], 0)] for a in areas], float)
    size = np.maximum(boxes[:, 2] - boxes[:, 0], 0) * np.maximum(boxes[:, 3] - boxes[:, 1], 0)
    rng = np.random.default_rng(seed)
    out, tries = [], 0
    while len(out) < most and tries < 20 * most:
        tries += 200
        b = boxes[rng.choice(len(boxes), 200, p=size / size.sum())] if size.sum() > 0 else boxes[np.zeros(200, int)]
        u = rng.random((200, 2))
        x, y = b[:, 0] + u[:, 0] * (b[:, 2] - b[:, 0]), b[:, 1] + u[:, 1] * (b[:, 3] - b[:, 1])
        k = site.cover(x, y)
        n = np.array(names() + ["unset"])[np.where(k == UNSET, len(names()), k)]
        for name, a, c in zip(n, x, y):
            if name in kinds and len(out) < most:
                out.append((str(name), float(a), float(c)))
    return out
