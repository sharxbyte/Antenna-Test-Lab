"""Pictures drawn from the detailed method's airflow file (flow.save_npz, ROADMAP §15): contours of Mach number on a plane
through the model, and the surfaces of shock waves.

Shock surfaces use the shock function of Lovely and Haimes (1999), "Shock detection from computational fluid dynamics
results", AIAA paper 99-3285: f = (u . grad p) / (a |grad p|), the Mach number of the air across the pressure gradient. A
shock is where f passes 1 going down along the flow, with the pressure rising sharply (here by at least GRAD of the free
pressure across one cell).
In the file's units the free air has density 1 and speed of sound 1, so the wind speed is the free Mach number M, the free
pressure is 1 / gamma and the pressure is (1 + gamma M^2 cp / 2) / gamma.
"""
from __future__ import annotations

import numpy as np

G = 1.4
GRAD = .02                  # least rise of pressure across one cell, over the free pressure, that can be a shock


def _grid(d, **fields):
    import pyvista as pv
    g = pv.RectilinearGrid(np.asarray(d["x"], float), np.asarray(d["y"], float), np.asarray(d["z"], float))
    for k, v in fields.items():
        g.point_data[k] = np.asarray(v, float).ravel()               # (nz, ny, nx) in C order: x fastest, as VTK keeps points
    return g


def _outside(d, P):
    """Whether points lie in air rather than inside the model, by the nearest cell."""
    idx = [np.clip(np.searchsorted(np.asarray(d[a], float), P[:, k]), 0, len(d[a]) - 1) for k, a in enumerate("xyz")]
    return ~np.asarray(d["inside"], bool)[idx[2], idx[1], idx[0]]


def pressure(d):
    """Pressure over the free air's density x the free speed of sound squared."""
    M = float(d["mach_free"])
    return (1 + G * M ** 2 * np.asarray(d["cp"], float) / 2) / G


def contours(d, axis=1, at=None, field="mach", levels=12):
    """Contour lines of a field (mach or cp) on the plane where coordinate `axis` equals `at` (the middle of the box, or
    the mirror plane of a half box): (V, segs, values), lines in air only."""
    names = "xyz"
    c = np.asarray(d[names[axis]], float)
    if at is None:
        at = float(d["y0"]) if axis == 1 and bool(d["half"]) else float((c[0] + c[-1]) / 2)
    at = float(np.clip(at, c[0], c[-1]))
    if bool(d["half"]) and axis == 1:
        at = float(np.clip(at, c[0], c[-1] - 1e-6 * (c[-1] - c[0])))
    v = np.asarray(d[field], float)
    v = np.where(np.asarray(d["inside"], bool), np.nan, v)
    g = _grid(d, f=np.nan_to_num(v, nan=float(np.nanmedian(v))))
    normal = np.eye(3)[axis]
    origin = np.array([(d["x"][0] + d["x"][-1]) / 2, (d["y"][0] + d["y"][-1]) / 2, (d["z"][0] + d["z"][-1]) / 2], float)
    origin[axis] = at
    s = g.slice(normal=normal, origin=origin)
    lo, hi = np.nanquantile(v, [.01, .99])
    if not np.isfinite(lo) or hi <= lo:
        return np.zeros((0, 3)), np.zeros((0, 2), int), np.zeros(0)
    lines = s.contour(np.linspace(lo, hi, levels + 2)[1:-1], scalars="f")
    if lines.n_points == 0:
        return np.zeros((0, 3)), np.zeros((0, 2), int), np.zeros(0)
    V = np.asarray(lines.points, float)
    segs = np.asarray(lines.lines).reshape(-1, 3)[:, 1:] if lines.n_lines else np.zeros((0, 2), int)
    keep = _outside(d, V)
    segs = segs[keep[segs].all(1)]
    return V, segs, np.asarray(lines.point_data["f"], float)


def shock_function(d):
    """Lovely and Haimes' f on the cells, and where a shock may stand: (f, strong). strong: the pressure rises by GRAD or
    more across a cell, f falls along the flow (air slows through a shock), and the cell is in air."""
    x, y, z = (np.asarray(d[a], float) for a in "xyz")
    p = pressure(d)
    rho = np.maximum(np.asarray(d["density"], float), 1e-9)
    gz, gy, gx = np.gradient(p, z, y, x)
    M = float(d["mach_free"])
    u = np.asarray(d["velocity"], float) * M                       # stored over the wind speed
    a = np.sqrt(np.maximum(G * p / rho, 1e-12))
    mag = np.sqrt(gx ** 2 + gy ** 2 + gz ** 2)
    f = (u[0] * gx + u[1] * gy + u[2] * gz) / (a * np.maximum(mag, 1e-30))
    fz, fy, fx = np.gradient(f, z, y, x)
    h = np.minimum.reduce(np.meshgrid(np.gradient(z), np.gradient(y), np.gradient(x), indexing="ij"))
    strong = (mag * h > GRAD / G) & (u[0] * fx + u[1] * fy + u[2] * fz < 0) & ~np.asarray(d["inside"], bool)
    return f, strong


def shock_surfaces(d):
    """Shock waves as a surface: (V, F), empty when there are none. A half box is mirrored to the full model."""
    f, strong = shock_function(d)
    if not (strong & (f > 1)).any():
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    surf = _grid(d, f=f).contour([1.0], scalars="f").triangulate()
    if surf.n_points == 0:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    V = np.asarray(surf.points, float)
    F = np.asarray(surf.faces).reshape(-1, 4)[:, 1:]
    c = V[F].mean(1)
    idx = [np.clip(np.searchsorted(np.asarray(d[a], float), c[:, k]), 0, len(d[a]) - 1) for k, a in enumerate("xyz")]
    near = [np.clip(np.round(np.interp(c[:, k], np.asarray(d[a], float), np.arange(len(d[a])))).astype(int), 0, len(d[a]) - 1)
            for k, a in enumerate("xyz")]
    keep = strong[near[2], near[1], near[0]] | strong[idx[2], idx[1], idx[0]]
    F = F[keep]
    if not len(F):
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    used, F = np.unique(F, return_inverse=True)
    V, F = V[used], F.reshape(-1, 3)
    if bool(d["half"]):
        W = V.copy()
        W[:, 1] = 2 * float(d["y0"]) - W[:, 1]
        V, F = np.r_[V, W], np.r_[F, F[:, ::-1] + len(V)]
    return V, F


def surface_loads(V, F, cp, alpha, beta):
    """Lift and drag from the pressure on each face, per unit area, over the dynamic pressure: (lift, drag). Positive
    lift pushes up along the wind axes; positive drag holds the model back, negative pulls it forward. Friction is not in
    them: it acts along the skin and is listed apart."""
    from . import wind as W
    _, n, _ = W.geometry(np.asarray(V, float), np.asarray(F, np.int64))
    ax = W.wind_axes(alpha, beta)
    push = -np.asarray(cp, float)[:, None] * n                      # the air's push on each face, per area, over q
    return push @ ax[2], push @ ax[0]


def span_loading(V, F, cp, alpha, beta, bins=40):
    """Lift along the span, from the pressure on the faces: (y at the middle of each strip, lift per metre of span over
    the dynamic pressure). Strips where it is negative push the model down."""
    from . import wind as W
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    c, _, area = W.geometry(V, F)
    lift, _ = surface_loads(V, F, cp, alpha, beta)
    lo, hi = float(V[:, 1].min()), float(V[:, 1].max())
    edges = np.linspace(lo, hi, bins + 1)
    k = np.clip(np.searchsorted(edges, c[:, 1]) - 1, 0, bins - 1)
    per = np.bincount(k, lift * area, bins) / np.diff(edges)
    return (edges[:-1] + edges[1:]) / 2, per


QLEVEL = 4.0                # vortices are drawn where Q is above this, over (wind speed / model size)^2


def vortex_strength(d):
    """Hunt, Wray and Moin's Q = (|rotation|^2 - |strain|^2) / 2 on the cells, in units of (wind speed / metre)^2; 0 in and
    next to the model, where the grid's wall cells give false shear."""
    x, y, z = (np.asarray(d[a], float) for a in "xyz")
    u = np.asarray(d["velocity"], float)
    J = np.empty((3, 3) + u.shape[1:])
    for i in range(3):
        gz, gy, gx = np.gradient(u[i], z, y, x)
        J[i] = gx, gy, gz
    S = (J + J.transpose(1, 0, *range(2, J.ndim))) / 2
    O = (J - J.transpose(1, 0, *range(2, J.ndim))) / 2
    Q = ((O ** 2).sum((0, 1)) - (S ** 2).sum((0, 1))) / 2
    inside = np.asarray(d["inside"], bool)
    near = inside.copy()
    for ax in range(3):                                             # two cells round the model
        for s in (-2, -1, 1, 2):
            near |= np.roll(inside, s, axis=ax)
    return np.where(near, 0.0, Q)


def vortices(d, size):
    """Vortex cores as surfaces of Q = QLEVEL (wind speed / size)^2: (V, F), empty when there are none."""
    Q = vortex_strength(d)
    level = QLEVEL / size ** 2
    if not (Q > level).any():
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    surf = _grid(d, q=Q).contour([level], scalars="q").triangulate()
    if surf.n_points == 0:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    V = np.asarray(surf.points, float)
    F = np.asarray(surf.faces).reshape(-1, 4)[:, 1:]
    if bool(d["half"]):
        W = V.copy()
        W[:, 1] = 2 * float(d["y0"]) - W[:, 1]
        V, F = np.r_[V, W], np.r_[F, F[:, ::-1] + len(V)]
    return V, F
