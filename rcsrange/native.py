"""Geometry the window rebuilds on every animation frame: turned parts (markers, balls, clouds), points along lines,
and terrain heights under many brush strokes.

The compiled Rust module `rcsrange_native` (source in native/) does the work when it is installed and switched on, which
is the default. Otherwise the numpy versions below run. Both give the same meshes; tests/test_native.py checks that.
"""
from __future__ import annotations

import numpy as np

try:
    import rcsrange_native as _rust
except ImportError:                       # not built: `python -m maturin develop --release -m native/Cargo.toml`
    _rust = None

_on = True


def available() -> bool:
    """True when the compiled module is installed."""
    return _rust is not None


def use(on: bool):
    """Switch the compiled module on or off. Off, or when it is missing, numpy is used."""
    global _on
    _on = bool(on)


def active() -> bool:
    return _on and _rust is not None


def _frame(axis):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    u = np.cross(a, [0, 0, 1.0] if abs(a[2]) < .9 else [1.0, 0, 0])
    u /= np.linalg.norm(u)
    return u, np.cross(a, u), a


def _turned(prof, axis, n):
    """Vertices of a profile turned about an axis through the origin, profile-major."""
    u, w, a = _frame(axis)
    t = 2 * np.pi * np.arange(n) / n
    ring = np.cos(t)[:, None] * u + np.sin(t)[:, None] * w
    return (prof[:, :1, None] * ring[None] + prof[:, 1:, None] * a[None, None]).reshape(-1, 3)


def _bands(rows, n):
    """Faces of one turned part: per band, the first triangles of every side, then the second."""
    i = np.arange(n)
    j = (i + 1) % n
    k = np.arange(rows - 1)[:, None] * n
    a = np.stack([k + i, k + j, k + n + j], -1)
    b = np.stack([k + i, k + n + j, k + n + i], -1)
    return np.concatenate([a, b], 1).reshape(-1, 3).astype(np.int64)


def _profile(prof, n):
    prof = np.ascontiguousarray(prof, float)
    if prof.ndim != 2 or prof.shape[1] != 2 or len(prof) < 2:
        raise ValueError("a profile needs at least two (radius, height) rows")
    if n < 3:
        raise ValueError("a turned part needs at least 3 sides")
    return prof


def lathe(prof, base, axis, n):
    """Turn a profile of (radius, height) rows about an axis from base, with n sides: (V, F)."""
    prof = _profile(prof, n)
    base, axis = np.asarray(base, float).reshape(3), np.asarray(axis, float).reshape(3)
    if active():
        return _rust.lathe(prof, base, axis, int(n))
    return _turned(prof, axis, n) + base, _bands(len(prof), n)


def lathes(prof, bases, scales, axis, n):
    """Many copies of one turned profile, copy k scaled by scales[k] and moved to bases[k], as one (V, F)."""
    prof = _profile(prof, n)
    bases = np.ascontiguousarray(bases, float).reshape(-1, 3)
    scales = np.ascontiguousarray(scales, float).reshape(-1)
    axis = np.asarray(axis, float).reshape(3)
    if len(bases) != len(scales):
        raise ValueError("one base (x, y, z) is needed per scale")
    if active():
        return _rust.lathes(prof, bases, scales, axis, int(n))
    one, F = _turned(prof, axis, n), _bands(len(prof), n)
    V = bases[:, None] + scales[:, None, None] * one[None]
    return V.reshape(-1, 3), (F[None] + (np.arange(len(scales)) * len(one))[:, None, None]).reshape(-1, 3)


def along(lines, distances, at):
    """Points at distances at[k] (one row per line, same count each) along polyline k, as numpy.interp per coordinate.

    lines: list of (m_k, 3) points; distances: list of (m_k,) running distances, not decreasing. Returns (lines, j, 3).
    """
    at = np.ascontiguousarray(at, float).reshape(len(lines), -1)
    if not lines:
        return np.zeros((0, at.shape[1], 3))
    if active():
        starts = np.r_[0, np.cumsum([len(d) for d in distances])].astype(np.int64)
        return _rust.along(np.ascontiguousarray(np.concatenate(lines), float), np.ascontiguousarray(np.concatenate(distances), float),
                           starts, at)
    return np.stack([np.stack([np.interp(a, d, p[:, c]) for c in range(3)], -1) for p, d, a in zip(lines, distances, at)])


OPS = {"raise": 0.0, "flatten": 1.0, "smooth": 2.0}


def strokes(x, y, h, strokes_):
    """Heights h at points (x, y) after terrain brush strokes [op, x, y, radius, value or plane], applied in order.

    Compiled when active, otherwise None: the caller then runs its own numpy loop (terrain.Site.height)."""
    if not active() or not strokes_:
        return None
    rows = np.array([[OPS[op], sx, sy, r] + ([v, 0, 0, 0] if op != "smooth" else [0, *v]) for op, sx, sy, r, v in strokes_], float)
    shape = np.shape(h)
    out = _rust.strokes(np.ascontiguousarray(x, float).ravel(), np.ascontiguousarray(y, float).ravel(),
                        np.ascontiguousarray(h, float).ravel(), rows)
    return out.reshape(shape)
