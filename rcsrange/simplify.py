"""Fewer faces with the same shape: facets that nearly match become one plane, curved surfaces get as many as they need, and holes close.

The mesh is first made into closed surfaces, whatever state it is in: faces are paired across every edge, and each hole gets a
lid. The manifold library then removes nodes while every surface stays within a distance of where it was. Lids are taken off
again unless the holes are to be closed. See docs/PROGRAM_NOTES.md.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import scipy.sparse as sp

from .model import Model, face_geometry, mirror_half

DEBRIS = .002                      # parts smaller than this share of the model are dropped by the automatic mode
STEPS = (1e-5, 3e-5, 1e-4, 2e-4, 3e-4, 5e-4, 7e-4, 1e-3, 1.5e-3, 2e-3, 3e-3)     # distances the automatic mode tries, as shares of the model's size
KEEP_AREA, KEEP_VOLUME = .005, .005       # what the automatic mode may change
KEEP_SHAPE = .02                  # what a chosen distance may change the volume by; past it the distance is eased
EASE = 4                          # halvings of the distance tried before a result that breaks the surface is shown
MANY = 1_500_000                   # faces `thin` keeps when not told otherwise (imports ask loadtime.most_faces)
THIN_STEPS = (1e-5, 2e-5, 5e-5, 1e-4, 2e-4, 5e-4, 1e-3)    # distances `thin` tries, as shares of the model's size
NARROW = 3                         # tries between the last two steps at most, so a thinned mesh keeps close to the faces allowed
CLOSE = .7                         # ... which is close enough from this share of them


class Stopped(Exception):
    pass


@dataclass
class Result:
    model: Model
    before: int                    # faces
    after: int
    moved: float                   # m, the farthest that a sampled point of the old surface lies from the new one
    most: float                    # m, what 99% of those points stay within
    volume: float | None           # change as a share; None when the old shape was open
    area: float                    # change as a share
    closed: bool
    holes: int = 0                 # closed by this
    widest: float = 0.0            # m, across the largest of them
    dropped: int = 0               # loose bits removed
    distance: float = 0.0
    flat: int = 0                  # flat areas that were averaged
    crossing: int = 0              # faces that cross another face (skin.crossings): a valid skin has none
    flipped: int = 0               # faces turned against the old surface (skin.flipped)
    asked: float = 0.0             # m, the distance asked for, when a smaller one had to be used
    keeps: bool = True             # watertight if it was, nothing crossing or turned, volume within KEEP_SHAPE

    @property
    def valid(self):
        return self.closed and not self.crossing and not self.flipped

    def words(self):
        return f"{self.before:,} → {self.after:,} faces"


# ---------------------------------------------------------------- any mesh as closed surfaces

def _unique_faces(V, F):
    """Faces without the empty ones, without repeats, and without pairs that lie back to back on the same three nodes."""
    ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])
    s = np.sort(F, 1)
    n = len(V) + 1
    key = np.empty(len(F), [("a", np.int64), ("b", np.int64)])
    key["a"], key["b"] = s[:, 0] * n + s[:, 1], s[:, 2]
    _, at, inv, count = np.unique(key, return_index=True, return_inverse=True, return_counts=True)
    if (count > 1).any():
        turn = np.where((np.argmin(F, 1) + 1) % 3 == 0, F[:, 0], np.where((np.argmin(F, 1) + 1) % 3 == 1, F[:, 1], F[:, 2]))
        way = np.where(turn == s[:, 1], 1, -1)
        net = np.bincount(inv.reshape(-1), way, len(at))
        rank = np.zeros(len(F), bool)
        rank[at] = True
        first = np.zeros(len(F), bool)                 # the first face that points the way the sum of them does
        want = np.sign(net)[inv.reshape(-1)]
        i = np.nonzero((way == want) & (want != 0))[0]
        _, j = np.unique(inv.reshape(-1)[i], return_index=True)
        first[i[j]] = True
        ok &= np.where(count[inv.reshape(-1)] > 1, first, True)
    return np.nonzero(ok)[0]


def closed_up(V, F, lasting=True):
    """(V, F, node each new one came from or -1, number of real faces, [(nodes of each lid's rim)]).

    Every edge ends up between exactly two faces that run along it in opposite directions. Where more meet, neighbours by
    angle belong together, and nodes are doubled so that surfaces which only touch come apart. Lids that will not last are
    cones, so that a flat sheet and its lid still have room between them.
    """
    n = len(F)
    a, b = F.T.reshape(-1), np.roll(F, -1, 1).T.reshape(-1)               # edge i + k n runs from corner k of face i
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    o = np.argsort(lo * (len(V) + 1) + hi, kind="stable")
    key = (lo * (len(V) + 1) + hi)[o]
    start = np.nonzero(np.r_[True, key[1:] != key[:-1]])[0]
    count = np.diff(np.r_[start, len(key)])
    mate = np.full(3 * n, -1)
    s = start[count == 2]
    p, q = o[s], o[s + 1]
    ok = a[p] == b[q]
    mate[p[ok]], mate[q[ok]] = q[ok], p[ok]
    for s, c in zip(start[count > 2], count[count > 2]):
        h = o[s:s + c]
        e0, e1 = V[lo[h[0]]], V[hi[h[0]]]
        ax = (e1 - e0) / max(np.linalg.norm(e1 - e0), 1e-300)
        w = V[F[h % n, (h // n + 2) % 3]] - e0
        w = w - (w @ ax)[:, None] * ax
        u = w[0] / max(np.linalg.norm(w[0]), 1e-300)
        ang = np.arctan2(w @ np.cross(ax, u), w @ u)
        h = h[np.argsort(ang, kind="stable")]
        up = a[h] == lo[h]
        free = list(range(len(h)))                                        # inside lies between a face and the next one round
        while True:
            k = next((i for i in range(len(free)) if len(free) > 1 and not up[free[i]] and up[free[(i + 1) % len(free)]]), None)
            if k is None:
                break
            i, j = free[k], free[(k + 1) % len(free)]
            mate[h[i]], mate[h[j]] = h[j], h[i]
            free = [x for x in free if x not in (i, j)]
    # corners round a node that are joined through paired edges share one new node
    i = np.nonzero(mate >= 0)[0]
    j = mate[i]
    head, tail = i, (i + n) % (3 * n)
    g = sp.coo_matrix((np.ones(len(i), bool), (head, (j + n) % (3 * n))), (3 * n, 3 * n))
    k, lab = sp.csgraph.connected_components(g, directed=False)
    src = np.empty(k, np.int64)
    src[lab] = a
    F2, V2 = lab.reshape(3, n).T, V[src]
    r = np.nonzero(mate < 0)[0]
    if not len(r):
        return V2, F2, src, n, []
    frm, to = lab[r], lab[(r + n) % (3 * n)]
    nxt = dict(zip(frm.tolist(), to.tolist()))
    loops, lids, extra = [], [], []
    while nxt:
        s, t = nxt.popitem()
        loop = [s]
        while t != s and t in nxt:
            loop.append(t)
            t = nxt.pop(t)
        loops.append(np.array(loop))
    top = len(V2)
    for q in loops:
        tri = _lid(V2[q]) if lasting else None
        if tri is None:
            P = V2[q]
            up = np.cross(P - P.mean(0), np.roll(P, -1, 0) - P.mean(0)).sum(0)
            size = np.linalg.norm(up)
            extra.append(P.mean(0) - (0 if lasting or size <= 0 else .5 * size ** -.5) * up)
            lids.append(np.stack([np.roll(q, -1), q, np.full(len(q), top + len(extra) - 1)], 1))
        else:
            lids.append(q[tri])
    if extra:
        V2, src = np.vstack([V2, extra]), np.r_[src, np.full(len(extra), -1)]
    return V2, np.vstack([F2, *lids]), src, n, loops


def _lid(P):
    """Triangles that fill a rim, as places in it, or None when they need a node in the middle."""
    n = len(P)
    if n == 3:
        return np.array([[2, 1, 0]])
    if n < 3:
        return None
    from manifold3d import triangulate
    nor = np.cross(P, np.roll(P, -1, 0)).sum(0)
    size = np.linalg.norm(nor)
    if size < 1e-12 * np.ptp(P, axis=0).max() ** 2:
        return None
    nor = -nor / size
    x = np.cross(nor, np.eye(3)[np.argmin(np.abs(nor))])
    x /= np.linalg.norm(x)
    q = (P - P.mean(0))[::-1] / np.ptp(P, axis=0).max()
    flat = np.stack([q @ x, q @ np.cross(nor, x)], 1)
    try:
        t = np.asarray(triangulate([flat]), int).reshape(-1, 3)
    except Exception:                                  # a rim that crosses itself
        return None
    t = n - 1 - t
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    want = {((i + 1) % n, i) for i in range(n)}
    have = [tuple(x) for x in e.tolist()]
    edge = [x for x in have if (x[1], x[0]) not in set(have)] if len(have) < 4000 else None
    return t if len(t) == n - 2 and edge is not None and set(edge) == want else None


def _solid(V, F, ids):
    """Manifold of closed surfaces. Borders between faces with different ids stay where they are."""
    from manifold3d import Manifold, ManifoldError, Mesh64
    o = np.argsort(ids, kind="stable")
    i = ids[o]
    at = np.nonzero(np.r_[True, i[1:] != i[:-1]])[0]
    first = Manifold.reserve_ids(len(at))
    try:
        m = Manifold(Mesh64(np.ascontiguousarray(V, float), np.ascontiguousarray(F[o], np.uint64),
                            run_index=np.r_[at, len(o)].astype(np.uint64) * 3, run_original_id=(first + np.arange(len(at))).astype(np.uint32)))
    except ManifoldError:
        raise ValueError("This mesh is too damaged to simplify") from None
    return m, {first + k: int(x) for k, x in enumerate(i[at])}


def _mesh_of(x, names):
    g = x.to_mesh64()
    V, F = np.asarray(g.vert_properties)[:, :3], np.asarray(g.tri_verts).astype(np.int64)
    n = np.diff(np.asarray(g.run_index).astype(np.int64)) // 3
    ids = np.repeat([names.get(int(i), 0) for i in np.asarray(g.run_original_id)], n).astype(np.int64)
    return V, F, ids


# ---------------------------------------------------------------- nearly flat areas

def flat_areas(V, F, angle, distance, ids=None, stop=lambda: False):
    """Groups of neighbouring faces that lie within an angle and a distance of one plane: (group per face or -1, point, normal of each).

    Groups grow from the largest faces outward, and the plane is the average of the faces taken so far.
    """
    t, n, a = face_geometry(V, F)
    m = len(F)
    e = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
    f = np.tile(np.arange(m), 3)
    o = np.lexsort((e[:, 1], e[:, 0]))
    same = np.nonzero((e[o][1:] == e[o][:-1]).all(1))[0]
    i, j = f[o[same]], f[o[same + 1]]
    ok = (n[i] * n[j]).sum(1) > np.cos(2 * angle)
    if ids is not None:
        ok &= ids[i] == ids[j]
    i, j = i[ok], j[ok]
    g = sp.csr_matrix((np.ones(2 * len(i), bool), (np.r_[i, j], np.r_[j, i])), (m, m))
    ptr, adj = g.indptr.tolist(), g.indices.tolist()
    out, pts, nors, cos = [-1] * m, [], [], float(np.cos(angle))
    N, A, T = n.tolist(), a.tolist(), t.reshape(m, 9).tolist()
    C = t.mean(1).tolist()
    for count, s in enumerate(np.argsort(-a).tolist()):
        if count % 2000 == 0 and stop():
            raise Stopped
        if out[s] >= 0 or A[s] <= 0:
            continue
        k = len(pts)
        nx, ny, nz = N[s]
        w = A[s]
        sx, sy, sz, cx, cy, cz = nx * w, ny * w, nz * w, C[s][0] * w, C[s][1] * w, C[s][2] * w
        px, py, pz = C[s]
        out[s], todo, got, seen = k, [s], [s], {s}
        while todo:
            x = todo.pop()
            for q in adj[ptr[x]:ptr[x + 1]]:
                if out[q] >= 0 or q in seen:
                    continue
                seen.add(q)
                u, v, r = N[q]
                if u * nx + v * ny + r * nz < cos:
                    continue
                d = T[q]
                h = px * nx + py * ny + pz * nz
                if max(abs(d[0] * nx + d[1] * ny + d[2] * nz - h), abs(d[3] * nx + d[4] * ny + d[5] * nz - h), abs(d[6] * nx + d[7] * ny + d[8] * nz - h)) > distance:
                    continue
                out[q] = k
                got.append(q)
                todo.append(q)
                z = A[q]
                w += z
                sx, sy, sz = sx + u * z, sy + v * z, sz + r * z
                cx, cy, cz = cx + C[q][0] * z, cy + C[q][1] * z, cz + C[q][2] * z
                l = (sx * sx + sy * sy + sz * sz) ** .5 or 1.0
                nx, ny, nz, px, py, pz = sx / l, sy / l, sz / l, cx / w, cy / w, cz / w
        pts.append((px, py, pz))
        nors.append((nx, ny, nz))
    return np.array(out), np.array(pts).reshape(-1, 3), np.array(nors).reshape(-1, 3)


def flatten(V, F, angle, distance, ids=None, hold=None, stop=lambda: False):
    """Move the nodes of every nearly flat area onto its average plane. Nodes between areas go to where the planes meet.
    Returns (V, number of areas with more than one face)."""
    lab, pt, nor = flat_areas(V, F, angle, distance, ids, stop)
    size = np.bincount(lab[lab >= 0], minlength=len(pt))
    real = size > 1
    c = np.unique(np.c_[F.T.reshape(-1), np.tile(lab, 3)], axis=0)
    c = c[(c[:, 1] >= 0)]
    c = c[real[c[:, 1]]]
    N = nor[c[:, 1]]
    h = (pt[c[:, 1]] * N).sum(1) - (V[c[:, 0]] * N).sum(1)
    # the shortest move onto all planes, with planes that nearly agree averaged and not extended to a far meeting point
    M, r = np.zeros((len(V), 3, 3)), np.zeros((len(V), 3))
    np.add.at(M, c[:, 0], N[:, :, None] * N[:, None, :])
    np.add.at(r, c[:, 0], N * h[:, None])
    on = np.unique(c[:, 0])
    w, Q = np.linalg.eigh(M[on])
    y = np.einsum("nji,nj->ni", Q, r[on])
    y = np.where(w > .02 * np.maximum(w[:, -1:], 1e-12), y / np.maximum(w, 1e-12), 0)
    move = np.einsum("nij,nj->ni", Q, y)
    far = np.linalg.norm(move, axis=1)
    move[far > 2 * distance] = 0
    if hold is not None:
        move[hold[on]] = 0
    out = V.copy()
    out[on] += move
    n0, n1 = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), None
    for _ in range(12):                                # a face that would turn over keeps its nodes
        n1 = np.cross(out[F[:, 1]] - out[F[:, 0]], out[F[:, 2]] - out[F[:, 0]])
        bad = ((n0 * n1).sum(1) < .2 * np.linalg.norm(n0, axis=1) * np.linalg.norm(n1, axis=1)) & (np.linalg.norm(n0, axis=1) > 0)
        back = np.unique(F[bad])
        back = back[(out[back] != V[back]).any(1)]
        if not len(back):
            break
        out[back] = V[back]
    return out, int(real.sum())


# ---------------------------------------------------------------- the whole job

def measure(V, F, V2, F2, count=6000):
    """How far points spread over one surface lie from another, both ways, m: (the farthest, what 99% of them stay within)."""
    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
    from vtkmodules.vtkCommonCore import reference, vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData, vtkStaticCellLocator

    def poly(X, T):
        p, c, d = vtkPoints(), vtkCellArray(), vtkPolyData()
        p.SetData(numpy_to_vtk(np.ascontiguousarray(X, float), deep=True))
        c.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.c_[np.full(len(T), 3), T].astype(np.int64).ravel(), deep=True))
        d.SetPoints(p)
        d.SetPolys(c)
        return d
    out = []
    for (A, G), (B, H) in (((V, F), (V2, F2)), ((V2, F2), (V, F))):
        loc = vtkStaticCellLocator()
        loc.SetDataSet(poly(B, H))
        loc.BuildLocator()
        t, _, a = face_geometry(A, G)
        at = np.minimum(np.searchsorted(np.cumsum(a) / a.sum(), (np.arange(count) + .5) / count), len(G) - 1)
        P, x, c, s, d = np.vstack([t[at].mean(1), t[at, 0]]), [0.0] * 3, reference(0), reference(0), reference(0.0)
        for p in P.tolist():
            loc.FindClosestPoint(p, x, c, s, d)
            out.append(d.get())
    return float(max(out)) ** .5, float(np.quantile(out, .99)) ** .5


def _volume(V, F):
    t = V[F] - V.mean(0)
    return float(np.einsum("ij,ij->", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6)


def _parts(F, n):
    """Number of the separate piece each face belongs to."""
    g = sp.coo_matrix((np.ones(2 * len(F), bool), (F[:, [0, 1]].ravel(), F[:, [1, 2]].ravel())), (n, n))
    return np.unique(sp.csgraph.connected_components(g, directed=False)[1][F[:, 0]], return_inverse=True)[1].reshape(-1)


class Job:
    """One model made ready once, so that many distances can be tried on it quickly."""

    def __init__(self, m: Model, faces=None, close=False, clean=False, progress=lambda x: None, stop=lambda: False):
        if not len(m.F) or m.size() <= 0:
            raise ValueError("The model has no faces with any area")
        self.m, self.progress, self.stop = m, progress, stop
        self.size = m.size()
        V, F = m.V, m.F
        self.src = _unique_faces(V, F)
        self.rest = np.zeros(0, np.int64)
        if faces is not None and len(faces) and len(faces) < len(F):
            on = np.zeros(len(F), bool)
            on[np.asarray(faces, int)] = True
            self.rest, self.src = self.src[~on[self.src]], self.src[on[self.src]]
            close = clean = False
            if not len(self.src):
                raise ValueError("The chosen faces have no area")
        self.partial, self.close, self.cleaned, self.dropped = bool(len(self.rest)), close, clean, 0
        progress(.1)
        F = F[self.src]
        hold = m.locked.copy()
        if self.partial:                               # the rim of the chosen faces must still meet the others
            hold[np.intersect1d(F, m.F[self.rest])] = True
        V, F, at, n, loops = closed_up(V, F, close)
        self.check()
        progress(.4)
        kind = m.kinds()                               # borders between stacks, groups and marks stay where they are
        self.first = np.unique(kind, return_index=True)[1]
        ids = np.r_[kind[self.src], np.full(len(F) - n, -1)]
        self.hold = np.where(at >= 0, hold[at], False)
        self.holes, self.widest = (len(loops), max((float(np.linalg.norm(np.ptp(V[q], axis=0))) for q in loops), default=0.0)) if close else (0, 0.0)
        if close and not clean:
            ids = self.lid_ids(F, ids, n)
        if clean:
            V, F, ids = self.clean(V, F, ids, n)
        self.was_open = bool(loops)
        self.need_closed = _closed(m.F) if self.partial else close or not loops
        self.V, self.F, self.ids = V, F, ids
        if self.hold.any():                            # a node where three or more ids meet is never removed
            near = np.nonzero(self.hold[F].any(1))[0]
            self.ids = ids.copy()
            self.ids[near] = -10 - np.arange(len(near))
            self.back = {-10 - k: int(x) for k, x in enumerate(ids[near])}
        else:
            self.back = {}
        real = self.real(ids)
        self.area0 = float(face_geometry(V, F[real])[2].sum())
        self.vol0 = _volume(V, F) if close or not loops else None
        self.solid, self.names = _solid(V, F, self.ids)
        self.light = {}
        if self.solid.is_empty():
            raise ValueError("This mesh is too damaged to simplify")
        progress(.6)

    def check(self):
        if self.stop():
            raise Stopped

    def real(self, ids):
        return np.ones(len(ids), bool) if self.close else ids != -1

    def lid_ids(self, F, ids, n):
        """Lids that stay take the stack of the face beside them."""
        if n == len(F):
            return ids
        out, at = ids.copy(), np.zeros(int(F.max()) + 1, np.int64)
        at[F[:n].ravel()] = np.repeat(ids[:n], 3)
        out[n:] = at[F[n:]].max(1)
        return out

    def clean(self, V, F, ids, n):
        """Closed solids only: bits too small to matter go, parts that overlap become one, and what is sealed inside goes."""
        from manifold3d import Manifold, OpType
        ids = self.lid_ids(F, ids, n)
        lab = _parts(F, len(V))
        k = lab.max() + 1
        t, _, a = face_geometry(V, F)
        lo, hi = np.full((k, 3), np.inf), np.full((k, 3), -np.inf)
        np.minimum.at(lo, lab, t.min(1))
        np.maximum.at(hi, lab, t.max(1))
        span, vol = np.linalg.norm(hi - lo, axis=1), np.bincount(lab, np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6, k)
        area = np.bincount(lab, a, k)
        good = (span > DEBRIS * self.size) & (np.abs(vol) > 1e-6 * area * span)
        if not good.any():
            raise ValueError("No part of this mesh encloses a space, so it cannot be made watertight")
        self.dropped = int((~good).sum())
        solids, names = [], {}
        for i in np.nonzero(good)[0]:
            self.check()
            on = lab == i
            used, f = np.unique(F[on], return_inverse=True)
            f = f.reshape(-1, 3)
            x, nm = _solid(V[used], f if vol[i] > 0 else f[:, ::-1], ids[on])
            names.update(nm)
            if not x.is_empty():
                solids.append(x)
        whole = solids[0] if len(solids) == 1 else Manifold.batch_boolean(solids, OpType.Add)
        self.check()
        bits = whole.decompose()
        if len(bits) > 1:                              # cavities come out as pieces that are inside out
            whole = Manifold.batch_boolean([b for b in bits if b.volume() > 0], OpType.Add)
        V, F, ids = _mesh_of(whole, names)
        self.hold = np.zeros(len(V), bool)
        return V, F, ids

    def run(self, distance, angle=0.0, flat=True):
        """Result at one distance (m) and angle (radians)."""
        self.check()
        x = self.lighter(distance, distance)
        self.check()
        names, areas = self.names, 0
        V, F, ids = _mesh_of(x, names)
        if flat and angle > 0 and distance > 0:
            true = np.where(ids <= -10, 0, ids)
            V2, areas = flatten(V, F, angle, .5 * distance, true, self.holding(V), self.stop)
            y, nm = _solid(V2, F, ids)
            if not y.is_empty():
                y = y.simplify(.5 * distance)
                V, F, ids = _mesh_of(y, nm)
        self.check()
        if self.back:
            ids = np.array([self.back.get(i, i) for i in ids.tolist()], np.int64)
        real = self.real(ids)
        r = self.finish(V, F[real], ids[real])
        area = float(face_geometry(r.V, r.F)[2].sum()) if not self.partial else float(face_geometry(V, F[real])[2].sum())
        closed = _closed(r.F)
        v = _volume(V, F) / self.vol0 - 1 if self.vol0 else None
        return Result(r, len(self.m.F), len(r.F), 0.0, 0.0, v, area / max(self.area0, 1e-300) - 1, closed, self.holes, self.widest, self.dropped, distance, areas)

    def lighter(self, distance, use):
        """The solid simplified by a distance, from a copy that is already a little lighter. Each copy is made once."""
        if distance <= 0:
            return self.solid
        k = int(np.floor(np.log(distance / 6 / (1e-5 * self.size)) / np.log(4)))
        if k < 0:
            return self.solid.simplify(use)
        d = 1e-5 * self.size * 4.0 ** k
        if k not in self.light:
            self.light[k] = self.solid.simplify(d)
            self.check()
        return self.light[k].simplify(use - d)

    def holding(self, V):
        if not self.hold.any():
            return None
        from scipy.spatial import cKDTree
        return cKDTree(self.V[self.hold]).query(V, distance_upper_bound=1e-9 * self.size)[0] < 1e-9 * self.size

    def finish(self, V, F, ids):
        """The new model, with the faces that were left alone put back and the same places joined again."""
        from scipy.spatial import cKDTree
        m = self.m
        src = self.first[np.maximum(ids, 0)]
        if self.partial:
            F, src, V = np.vstack([F, m.F[self.rest] + len(V)]), np.r_[src, self.rest], np.vstack([V, m.V])
            V, F = weld(V, F, 1e-9 * self.size)
        used, f = np.unique(F, return_inverse=True)
        V, F = V[used], f.reshape(-1, 3)
        locked = np.zeros(len(V), bool)
        if m.locked.any():
            d, i = cKDTree(V).query(m.V[m.locked])
            locked[i[d < 1e-9 * self.size]] = True
        return m.edited(V=V, F=F, locked=locked, **{**m.of(src), "face_dir": None})

    def preview(self, distance, angle, flat=True):
        """The result at a distance. One that would break the surface (open, crossing or turned faces) or change the
        volume by more than KEEP_SHAPE is not offered: the plane averaging is left out, then the distance halved."""
        tries = [(distance, angle, flat)] + [(distance / 2 ** k, 0.0, False) for k in range(EASE + 1) if k or (flat and angle > 0)]
        for d, a, f in tries:
            r = self.run(d, a, f)
            r = self.measured(r if self.partial else _mirrored(self.m, r))
            r.keeps = self.keeps(r)
            if r.keeps:
                break
        if d < distance:
            r.asked = distance
        return r

    def keeps(self, r):
        return ((r.closed or not self.need_closed) and not r.crossing and not r.flipped
                and (r.volume is None or abs(r.volume) <= KEEP_SHAPE))

    def measured(self, r: Result):
        from . import skin
        if self.partial:
            V0, F0 = self.m.V, self.m.F
        else:                                          # the surface as it was once holes were closed and loose bits gone
            V0, F0 = self.V, self.F[self.real(self.ids)]
        r.moved, r.most = measure(V0, F0, r.model.V, r.model.F)
        if getattr(self, "crossing0", None) is None:   # crossings the surface had before: only new ones count
            self.crossing0 = len(skin.crossings(V0, F0))
        r.crossing = max(0, len(skin.crossings(r.model.V, r.model.F)) - self.crossing0)
        r.flipped = len(skin.flipped(r.model.V, r.model.F, V0, F0))
        return r


def weld(V, F, d):
    """Join nodes in the same place."""
    _, i, inv = np.unique(np.round(V / d).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    return V[i], inv.reshape(-1)[F]


def _closed(F):
    """Every edge lies between two faces that run along it in opposite directions."""
    n = int(F.max()) + 1 if len(F) else 0
    a, b = F.ravel(), np.roll(F, -1, 1).ravel()
    k, r = np.sort(a * n + b), np.sort(b * n + a)
    return bool(len(F)) and not (k[1:] == k[:-1]).any() and np.array_equal(k, r)


def simplify(m, distance, angle=np.radians(5), faces=None, close=False, flat=True, progress=lambda x: None, stop=lambda: False):
    """Fewer faces, with no surface moved by more than about a distance."""
    return Job(m, faces, close, False, progress, stop).preview(distance, angle, flat)


def _mirrored(m, r):
    """While symmetry is on, both sides stay exact images."""
    if m.mirror is not None and r.after < r.before:
        try:
            x = mirror_half(r.model, 1)
        except (ValueError, RuntimeError):
            return r
        r.model, r.after, r.closed = x, len(x.F), _closed(x.F)
    return r


def auto(m, job=None, progress=lambda x: None, stop=lambda: False):
    """Closed and as light as possible while area and volume stay within half a percent: the largest distance that does."""
    inner = len(m.stacks) > 1 and len(np.unique(m.face_stack)) > 1
    j = job or Job(m, None, True, not inner, lambda x: progress(.5 * x), stop)
    vol, area = j.solid.volume(), j.solid.surface_area()

    def fits(k):
        x = j.lighter(k * j.size, k * j.size)
        return abs(x.surface_area() / area - 1) <= KEEP_AREA and abs(x.volume() / vol - 1) <= KEEP_VOLUME
    lo, hi = -1, len(STEPS)
    while hi - lo > 1:
        j.check()
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if fits(STEPS[mid]) else (lo, mid)
        progress(.5 + .3 * (1 - (hi - lo) / len(STEPS)))
    best, low, high = None, -1, lo + 1             # the largest of those distances whose result is sound: that one first, since
    i = lo                                         # it mostly is, then by halves (one by one the Reclaimer took 200 s)
    while low < i < high:
        r = j.measured(_mirrored(m, j.run(STEPS[i] * j.size, np.radians(8))))
        if r.most <= 1.5 * r.distance and abs(r.area) <= 2 * KEEP_AREA and r.valid:
            best, low = r, i
        else:
            high = i
        progress(.8 + .2 * (1 - (high - low) / (lo + 2)))
        i = (low + high) // 2
    return best or j.measured(_mirrored(m, j.run(0.0, flat=False)))


# ---------------------------------------------------------------- large models, in a helper process

LARGE = 100_000                    # faces from which the window has the work done in a helper: starting one takes 1 to 2 s


def _far_child(asks, q, halt, m, faces, close, best):
    """Makes the Job ready, answers once, then answers every (distance, angle, flat) asked for."""
    from .procs import SAYS
    say, stop = lambda x: q.put((SAYS, x)), halt.is_set

    def answer(fn):
        try:
            q.put(("ok", fn()))
        except Stopped:
            q.put(("stopped", None))
        except MemoryError:
            q.put(("error", "This needs more memory than the computer has"))
        except Exception as e:                                    # raised again in the program, which shows it
            q.put(("error", str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}"))
    j = []

    def ready():
        if best:
            inner = len(m.stacks) > 1 and len(np.unique(m.face_stack)) > 1
            j.append(Job(m, None, True, not inner, lambda x: say(.5 * x), stop))
            r = auto(m, j[0], say, stop)
        else:
            j.append(Job(m, faces, close, False, say, stop))
            r = None
        return j[0].partial, j[0].cleaned, r
    answer(ready)
    while j:
        d, a, flat = asks.get()
        answer(lambda: j[0].preview(d, a, flat))


class Far:
    """A Job kept in a helper process: the library that merges faces lets nothing else in its process run meanwhile, so a
    large model froze the window (2026-12-15)."""

    def __init__(self, m, faces=None, close=False, best=False, progress=lambda x: None, stop=lambda: False):
        from .procs import Helper
        self.stop, self.closed = stop, False
        self.helper = Helper(_far_child, (m, faces, close, best))
        try:
            self.partial, self.cleaned, self.best = self._take(self.helper.answer(stop, progress))
        except BaseException:
            self.close()
            raise

    def _take(self, got):
        kind, what = got
        if kind == "stopped":
            raise Stopped
        if kind == "error":
            raise ValueError(what)
        return what

    def preview(self, distance, angle, flat=True):
        from .procs import Died
        if self.closed:
            raise Stopped
        try:
            return self._take(self.helper.ask((distance, angle, flat), lambda: self.stop()))
        except (Died, OSError, ValueError):
            if self.closed:                                       # the preview was left while this was under way
                raise Stopped from None
            raise

    def close(self):
        self.closed = True
        self.helper.close()


def thin(V, F, most=MANY, progress=lambda x: None, distance=None):
    """A huge mesh made lighter on the way in: (V, F, distance used). Surfaces move by no more than that distance.
    With `distance` given, faces are merged up to that distance whatever their number."""
    size = float(np.linalg.norm(np.ptp(V, axis=0)))
    i = _unique_faces(V, F)
    V2, F2, _, n, _ = closed_up(V, F[i], False)
    ids = np.r_[np.zeros(n, int), np.full(len(F2) - n, -1)]
    x, names = _solid(V2, F2, ids)
    made = [(0.0, x)]                              # solids already made lighter, by growing distance

    def lighter(k):
        """By a distance of k sizes, starting from a solid made lighter by a quarter of that at most: from the whole mesh each
        time, the Reclaimer's 5.9 million faces took 101 s. From a closer one, only the small rest of the distance would
        count, and narrowing down would change nothing (a ball of 81,920 faces kept 11,294 of 20,000 allowed)."""
        d, s = max((m for m in made if m[0] <= k / 4), key=lambda m: m[0])
        return s.simplify((k - d) * size)
    fine, many = 0.0, 0                            # the largest distance found that still leaves too many faces, and how many
    for k in (distance / size,) if distance else THIN_STEPS:
        y = lighter(k)
        if y.num_tri() <= most:
            break
        if not distance:
            fine, many = k, y.num_tri()
            made.append((k, y))
    if not distance and fine:                      # the steps are 2 to 2.5 times apart: go no further than needed. The count
        for _ in range(NARROW):                    # falls about as a power of the distance: aim between the two found
            if y.num_tri() >= CLOSE * most:
                break
            part = np.log(many / ((1 + CLOSE) / 2 * most)) / np.log(many / max(y.num_tri(), 1))
            mid = fine * (k / fine) ** np.clip(part, .1, .9)
            z = lighter(mid)
            if z.num_tri() <= most:
                k, y = mid, z
            else:
                fine, many = mid, z.num_tri()
    V, F, ids = _mesh_of(y, names)
    F = F[ids != -1]
    V, F = weld(V, F, 1e-9 * size)
    used, f = np.unique(F, return_inverse=True)
    return V[used], f.reshape(-1, 3), k * size
