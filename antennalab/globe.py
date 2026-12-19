"""The whole Earth at low resolution: a sphere of radius 6371 km, coastlines from Natural Earth (1:110 million, public domain),
rings at a ground distance round a place and great circles along a bearing. Units: km."""
from __future__ import annotations

import csv
from functools import lru_cache

import numpy as np

from .const import data_dir

R = 6371.0


def xyz(lat, lon, r=R):
    a, b = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    return np.stack([r * np.cos(a) * np.cos(b), r * np.cos(a) * np.sin(b), r * np.sin(a)], -1)


@lru_cache(maxsize=1)
def coast():
    """[(n, 2) array of lat, lon] for each coastline."""
    out = {}
    with open(data_dir() / "world" / "coastline_110m.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out.setdefault(int(r["line"]), []).append((float(r["lat"]), float(r["lon"])))
    return [np.array(v) for v in out.values()]


def along(lat, lon, bearing, km):
    """Places `km` (array) away along a great circle leaving at `bearing` degrees from north."""
    p, l, b = np.radians(lat), np.radians(lon), np.radians(bearing)
    d = np.asarray(km, float) / R
    q = np.arcsin(np.sin(p) * np.cos(d) + np.cos(p) * np.sin(d) * np.cos(b))
    m = l + np.arctan2(np.sin(b) * np.sin(d) * np.cos(p), np.cos(d) - np.sin(p) * np.sin(q))
    return np.degrees(q), (np.degrees(m) + 180) % 360 - 180


def ring(lat, lon, km, n=120):
    """(lat, lon) arrays of the circle `km` away from a place on the ground."""
    b = np.linspace(0, 360, n + 1)
    return along(lat, lon, b, np.full(len(b), km))


def sphere(n=36):
    """(points, triangles) of a sphere of radius R, n bands of latitude."""
    t, f = np.linspace(-90, 90, n + 1), np.linspace(-180, 180, 2 * n + 1)
    T, F = np.meshgrid(t, f, indexing="ij")
    V = xyz(T, F).reshape(-1, 3)
    m = 2 * n + 1
    i = (np.arange(n)[:, None] * m + np.arange(m - 1)).ravel()
    return V, np.concatenate([np.c_[i, i + 1, i + m + 1], np.c_[i, i + m + 1, i + m]])
