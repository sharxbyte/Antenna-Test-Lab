"""Control surfaces: faces marked as one in the Model tab, their hinges, and the shape with them turned.

The model itself never changes. The quick airflow turns only the directions of the faces. The detailed airflow and the radar
calculation use moved(), a copy whose surfaces are cut out along the hinge, turned about it and joined again.

The front edge of the marked faces is the hinge. It runs through the middle of the thickness there. A surface reaches through
the whole thickness of the wing, also when only its upper faces are marked.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from .model import Model, _adjacency, face_geometry

PART = "Control surface"
SETTINGS = dict(angle=0.0, limit=25.0, opposite=False, trim=True)
STATIONS = 24


@dataclass(frozen=True)
class Panel:
    """One moving piece. Places in it are (along the span, forward, through the thickness) from the point at."""
    at: np.ndarray                     # on the hinge, in the middle of it
    axes: np.ndarray                   # rows: along the span (toward +y, or up), forward, through the thickness
    hinge: np.ndarray                  # unit direction of the hinge
    lean: float                        # how far forward the hinge runs per distance along the span
    ends: tuple                        # along the span
    chord: float                       # mean distance from the hinge to the trailing edge
    low: float                         # through the thickness
    high: float
    side: int                          # 1 left of the middle, -1 right
    edge: bool                         # whether it ends at a trailing edge

    def holds(self, P):
        """Which points lie in it."""
        s, u, w = np.moveaxis((np.asarray(P) - self.at) @ self.axes.T, -1, 0)
        return (s >= self.ends[0]) & (s <= self.ends[1]) & (u <= self.lean * s) & (w >= self.low) & (w <= self.high) & (u > -1.6 * self.chord + self.lean * s)

    def line(self):
        """The two ends of the hinge."""
        k = self.axes[0] @ self.hinge
        return np.array([self.at + self.hinge * e / k for e in self.ends])

    def turn(self, deg):
        """Rotation matrix for an angle with the trailing edge down (or to the left on an upright fin)."""
        a, k = -np.radians(deg), self.hinge
        K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        return np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K


_kept = []


def panels(m: Model, i):
    """The moving pieces of mark number i. Kept while the surface and the marks stay the same."""
    for V, F, tags, mirror, k, out in _kept:
        if V is m.V and F is m.F and tags is m.tags and mirror == m.mirror and k == i:
            return out
    out = _panels(m, i)
    _kept.append((m.V, m.F, m.tags, m.mirror, i, out))
    del _kept[:-24]
    return out


def _panels(m, i):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    f = np.nonzero((m.tags[:, 1] == i) & (m.opens < 0))[0]
    if not len(f):
        return []
    t, n, a = face_geometry(m.V, m.F[f])
    plane = m.mirror or (0.0, 1.0, 0.0, float((m.V[:, 1].min() + m.V[:, 1].max()) / 2))
    q, d = np.asarray(plane[:3]), plane[3]
    if abs(q[1]) < .99:                                # only a left and a right side move apart
        q, d = np.array([0, 1.0, 0]), float((m.V[:, 1].min() + m.V[:, 1].max()) / 2)
    side = np.where(t.mean(1) @ q * np.sign(q[1]) >= d * np.sign(q[1]), 1, -1)
    at = np.full(len(m.F), -1)
    at[f] = np.arange(len(f))
    p = at[_adjacency(m)[0]]
    p = p[(p >= 0).all(1) & (side[p[:, 0]] == side[p[:, 1]])]
    lab = connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), (len(f),) * 2), directed=False)[1]
    bits = []                                          # (faces, thickness direction)
    for k in range(lab.max() + 1):
        on = lab == k
        if a[on].sum() > 1e-9 * m.size() ** 2:
            bits.append((np.nonzero(on)[0], np.linalg.eigh(np.einsum("i,ij,ik->jk", a[on], n[on], n[on]))[1][:, 2]))
    groups = []                                        # the upper and the lower side of one surface belong together
    for j, w in sorted(bits, key=lambda b: -a[b[0]].sum()):
        for g in groups:
            if side[j[0]] == side[g[0][0]] and abs(w @ g[1]) > .8 and _over(t[j], t[g[0]], g[1]):
                g[0] = np.r_[g[0], j]
                break
        else:
            groups.append([j, w])
    T = m.V[m.F]
    return [x for x in (_panel(T, t[j], w, int(side[j[0]]), m.size()) for j, w in groups) if x is not None]


def _frame(w):
    """Rows: along the span, forward, through the thickness."""
    u = np.array([1.0, 0, 0]) - w[0] * w
    if np.linalg.norm(u) < .3:                         # faces that look straight ahead have no trailing edge
        return None
    u = u / np.linalg.norm(u)
    s = np.cross(u, w)
    s = s * np.sign(s[1] if abs(s[1]) > .2 else s[2])
    return np.array([s, u, np.cross(s, u)])


def _over(a, b, w):
    A = _frame(w)
    if A is None:
        return False
    p, q = a.reshape(-1, 3) @ A.T, b.reshape(-1, 3) @ A.T
    lo, hi = np.maximum(p.min(0), q.min(0)), np.minimum(p.max(0), q.max(0))
    small = np.minimum(np.ptp(p, axis=0), np.ptp(q, axis=0))
    return (hi - lo > .3 * small)[:2].all() and -(hi - lo)[2] < max(np.ptp(q, axis=0)[1], 1e-12)


def _reach(T, s):
    """The foremost and rearmost place of triangles (n, 3, 2) at places along the span."""
    front, back = np.full(len(s), -np.inf), np.full(len(s), np.inf)
    for i in range(3):
        p, q = T[:, i], T[:, (i + 1) % 3]
        for k, x in enumerate(s):
            on = ((p[:, 0] - x) * (q[:, 0] - x) <= 0) & (p[:, 0] != q[:, 0])
            if on.any():
                u = p[on, 1] + (x - p[on, 0]) / (q[on, 0] - p[on, 0]) * (q[on, 1] - p[on, 1])
                front[k], back[k] = max(front[k], u.max()), min(back[k], u.min())
    return front, back


def _through(T, s, u):
    """Heights at which a line through the thickness at (s, u) crosses triangles (n, 3, 3)."""
    near = (T[..., 0].min(1) <= s) & (T[..., 0].max(1) >= s) & (T[..., 1].min(1) <= u) & (T[..., 1].max(1) >= u)
    P = T[near]
    if not len(P):
        return np.zeros(0)
    a, b, c = P[:, 0], P[:, 1], P[:, 2]
    cr = lambda p, q: (p[:, 0] - s) * (q[:, 1] - u) - (p[:, 1] - u) * (q[:, 0] - s)
    w = np.stack([cr(b, c), cr(c, a), cr(a, b)], 1)
    total = w.sum(1)
    ok = (total != 0) & ((w >= 0).all(1) | (w <= 0).all(1))
    return np.unique(np.round((w[ok] * P[ok][..., 2]).sum(1) / total[ok], 12))


def _panel(T, t, w, side, size):
    A = _frame(w)
    if A is None:
        return None
    P, Q = t @ A.T, T @ A.T
    s0, s1 = P[..., 0].min(), P[..., 0].max()
    s = s0 + (s1 - s0) * (np.arange(STATIONS) + .5) / STATIONS * (1 - 2e-6) + 1e-6 * (s1 - s0)
    front, back = _reach(P[..., :2], s)
    ok = np.isfinite(front) & np.isfinite(back) & (front > back)
    mid = ok & (np.abs(s - (s0 + s1) / 2) < .42 * (s1 - s0))
    mid = mid if mid.sum() >= 3 else ok
    if mid.sum() < 2 or s1 - s0 < 1e-6 * size:
        return None
    lean, off = np.polyfit(s[mid], front[mid], 1)
    chord = float((lean * s[mid] + off - back[mid]).mean())
    if chord < 1e-6 * size:
        return None
    level = float(np.average(P.mean(1)[:, 2]))
    rows, behind = [], []
    for k in np.nonzero(mid)[0]:
        for share in (.04, .35, .7):
            z = _through(Q, s[k], lean * s[k] + off - share * chord)
            if len(z) < 2:
                continue
            j = int(np.argmin(np.abs(z - _height(P, s[k], lean * s[k] + off - share * chord, level))))
            j = max(j - 1, 0) if j % 2 else j          # crossings come in pairs: into the wing and out of it
            rows.append((s[k], share, z[j], z[min(j + 1, len(z) - 1)]))
        z = _through(Q, s[k], back[k] - .04 * chord)
        behind.append(bool(len(z)) and np.abs(z - level).min() < .5 * chord)
    if not rows:
        return None
    R = np.array(rows)
    hinge = R[R[:, 1] == .04] if (R[:, 1] == .04).sum() > 1 else R
    tilt, rise = np.polyfit(hinge[:, 0], (hinge[:, 2] + hinge[:, 3]) / 2, 1) if np.ptp(hinge[:, 0]) > 0 else (0.0, level)
    c = (s0 + s1) / 2
    o = np.array([c, lean * c + off, tilt * c + rise])
    h = np.array([1.0, lean, tilt])
    pad = .05 * chord
    return Panel(o @ A, A, h / np.linalg.norm(h) @ A, float(lean), (float(s0 - c), float(s1 - c)), chord, float(min(R[:, 2].min(), P[..., 2].min()) - pad - o[2]),
                 float(max(R[:, 3].max(), P[..., 2].max()) + pad - o[2]), side, not np.mean(behind) > .5)


def _height(P, s, u, level):
    z = _through(P, s, u)
    return float(z[0]) if len(z) else level


# ---------------------------------------------------------------- for the calculations

def marked(m: Model):
    """[(number of the mark, its settings with the name, its moving pieces)]"""
    return [(i, {**SETTINGS, **k}, panels(m, i)) for i, k in enumerate(m.marks) if k["part"] == PART]


# PARKED: moving control surfaces is out of scope (static aircraft); old marks are kept as data. Kept for reimplementation.
# def angle_of(k, panel):
#     """Degrees for one piece, trailing edge down."""
#     return -k["angle"] if k["opposite"] and panel.side < 0 else k["angle"]


# PARKED: moving control surfaces is out of scope (static aircraft); old marks are kept as data. Kept for reimplementation.
# def turned(m: Model):
#     """Whether any marked surface is at an angle."""
#     return any(k["part"] == PART and k.get("angle") for k in m.marks)


# PARKED: moving control surfaces is out of scope (static aircraft); old marks are kept as data. Kept for reimplementation.
# def problems(m: Model):
#     """What is wrong with the marked surfaces, in words."""
#     out = []
#     for _, k, ps in marked(m):
#         if not ps:
#             out.append(f"No hinge was found for “{k['name']}”. Mark faces at a trailing edge")
#         elif not all(p.edge for p in ps):
#             out.append(f"“{k['name']}” does not reach a trailing edge, so the part behind it stays where it is")
#     return out


# PARKED: moving control surfaces is out of scope (static aircraft); old marks are kept as data. Kept for reimplementation.
# def moved(m: Model):
#     """A copy with every marked surface at its angle: cut out along its hinge and its two ends, turned and joined again.

#     The turned piece meets the wing at its ends with a step, and leaves a wedge open at the hinge on one side. New faces take
#     the layers of the faces beside them."""
#     from manifold3d import Manifold, Mesh64

#     if m.features and turned(m):                       # openings are cut again afterwards
#         from .openings import body_of, build, painted
#         return build(moved(body_of(m)), painted(m))
#     use = [(p, angle_of(k, p)) for _, k, ps in marked(m) if k["angle"] for p in ps]
#     if not use:
#         return m
#     if not m.mesh().is_watertight:
#         raise ValueError("Control surfaces can only be turned on a closed shape. Use Repair in the Model tab, or set their angles to 0")
#     solid = lambda V, F: Manifold(Mesh64(np.asarray(V, np.float64), np.asarray(F, np.uint64)))
#     whole = solid(m.V, m.F)
#     rest, flaps = whole, []
#     for p, deg in use:
#         s, back = np.array(p.ends), 1.6 * p.chord
#         q = np.array([[x, p.lean * x - b, z] for x in s for b in (0, back) for z in (p.low, p.high)]) @ p.axes + p.at
#         box = Manifold.hull_points(q)
#         piece = whole ^ box
#         if piece.is_empty():
#             continue
#         rest = rest - box
#         R = p.turn(deg)
#         flaps.append(piece.transform(np.c_[R, p.at - R @ p.at]))
#     out = rest
#     for x in flaps:
#         out = out + x
#     got = out.to_mesh64()
#     V, F = np.asarray(got.vert_properties)[:, :3], np.asarray(got.tri_verts, np.int64)
#     c, n, _ = face_geometry(V, F)
#     c = c.mean(1)
#     back_c, back_n = c.copy(), n.copy()
#     for p, deg in use:                                 # where each face was before the turn
#         R = p.turn(deg)
#         x = (c - p.at) @ R + p.at
#         on = p.holds(x + 1e-9 * m.size() * (p.at - x))
#         back_c[on], back_n[on] = x[on], n[on] @ R
#     src = _source(m, back_c, back_n)
#     return m.edited(V=V, F=F, mirror=m.mirror if _even(use, m) else None, **m.of(src))


# PARKED: moving control surfaces is out of scope (static aircraft); old marks are kept as data. Kept for reimplementation.
# def _even(use, m):
#     """Whether left and right still match."""
#     down = {p.side: 0.0 for p, _ in use}
#     for p, d in use:
#         down[p.side] += d
#     return m.mirror is not None and len(down) == 2 and abs(down[1] - down[-1]) < 1e-9


# PARKED: moving control surfaces is out of scope (static aircraft); old marks are kept as data. Kept for reimplementation.
# def _source(m, c, n):
#     """The face of a model nearest to each point, among those that look the same way."""
#     from scipy.spatial import cKDTree
#     import trimesh
#     t, n0, _ = face_geometry(m.V, m.F)
#     size = m.size()
#     cloud = np.concatenate([t.mean(1), *(t.mean(1) * .2 + t[:, i] * .8 for i in range(3))])
#     k = min(12, len(cloud))
#     near = cKDTree(np.c_[cloud / size, np.tile(n0, (4, 1)) * .3]).query(np.c_[c / size, n * .3], k=k)[1].reshape(len(c), k) % len(t)
#     P = np.repeat(c, k, 0)
#     d = np.linalg.norm(trimesh.triangles.closest_point(t[near.ravel()], P) - P, axis=1).reshape(near.shape) / size
#     d = d + .3 * (1 - np.einsum("ijk,ik->ij", n0[near], n))
#     return near[np.arange(len(near)), d.argmin(1)]
