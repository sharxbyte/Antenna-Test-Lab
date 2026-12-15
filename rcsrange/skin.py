"""Checks of a closed surface ("skin") before it is used: faces that cross other faces, faces turned the wrong way, and
faces with no area. Simplify must not leave any of them (Reclaimer item in ROADMAP section 0.2: crumpled shards made
the detailed method diverge), and a run can say which faces are bad before it starts.

Crossings: faces near each other are found with a grid of cells about twice the usual edge long; each pair that shares
no corner is tested with the interval method of Moller, "A fast triangle-triangle intersection test", Journal of
Graphics Tools 2(2), 1997, pages 25-30 (the planes' line of crossing, and the two triangles' stretches along it).
"""
import numpy as np

SPAN = 4                 # a face whose box spans more cells than this along an axis is tested against all faces near it
EPS = 1e-12              # share of the model's size taken as touching, not crossing


def _cells(lo, hi, h):
    """(face, cell key) for every cell each face's box touches, for faces spanning at most SPAN cells per axis."""
    a, b = np.floor(lo / h).astype(np.int64), np.floor(hi / h).astype(np.int64)
    n = b - a + 1
    small = (n <= SPAN).all(1)
    f, out = [], []
    idx = np.flatnonzero(small)
    for dx in range(SPAN):
        for dy in range(SPAN):
            for dz in range(SPAN):
                d = np.array([dx, dy, dz])
                ok = idx[(d < n[idx]).all(1)]
                if not len(ok):
                    continue
                c = a[ok] + d
                f.append(ok)
                out.append((c[:, 0] * 73856093) ^ (c[:, 1] * 19349663) ^ (c[:, 2] * 83492791))
    if not f:
        return np.zeros(0, np.int64), np.zeros(0, np.int64), np.flatnonzero(~small)
    return np.concatenate(f), np.concatenate(out), np.flatnonzero(~small)


def _pairs_in_cells(face, key):
    """Every pair of faces that share a cell key, once."""
    o = np.lexsort((face, key))
    face, key = face[o], key[o]
    pairs = []
    d = 1
    while True:
        same = key[d:] == key[:-d]
        if not same.any():
            break
        pairs.append(np.c_[face[:-d][same], face[d:][same]])
        d += 1
    if not pairs:
        return np.zeros((0, 2), np.int64)
    P = np.sort(np.concatenate(pairs), 1)
    P = P[P[:, 0] != P[:, 1]]
    return np.unique(P, axis=0)


def near_pairs(V, F):
    """Pairs of faces whose boxes overlap and that share no corner."""
    T = V[F]
    lo, hi = T.min(1), T.max(1)
    edge = np.linalg.norm(T - np.roll(T, -1, axis=1), axis=2).max(1)
    h = 2 * float(np.median(edge)) if len(F) else 1.0
    face, key, big = _cells(lo, hi, h)
    P = _pairs_in_cells(face, key)
    if len(big):                                       # large faces: against every face whose box meets theirs
        from scipy.spatial import cKDTree
        c = (lo + hi) / 2
        r = np.linalg.norm(hi - lo, axis=1) / 2
        tree = cKDTree(c)
        extra = []
        for i in big:
            j = np.asarray(tree.query_ball_point(c[i], r[i] + r.max()), np.int64)
            extra.append(np.c_[np.full(len(j), i), j])
        P = np.unique(np.sort(np.concatenate([P, *extra]), 1), axis=0)
        P = P[P[:, 0] != P[:, 1]]
    if not len(P):
        return P
    a, b = P[:, 0], P[:, 1]
    meet = (lo[a] <= hi[b]).all(1) & (lo[b] <= hi[a]).all(1)
    P = P[meet]
    share = (F[P[:, 0]][:, :, None] == F[P[:, 1]][:, None, :]).any((1, 2))
    return P[~share]


def _interval(p, d):
    """Where triangles cross the line of the two planes: p their corners projected on the line (n, 3), d the corners'
    signed distances from the other plane. Each edge whose ends lie on opposite sides gives a point, and so does each
    corner lying on the plane. Returns the two ends."""
    lo, hi = np.full(len(p), np.inf), np.full(len(p), -np.inf)
    for u, v in ((0, 1), (1, 2), (2, 0)):
        cut = d[:, u] * d[:, v] < 0
        t = p[:, u] + (p[:, v] - p[:, u]) * d[:, u] / np.where(cut, d[:, u] - d[:, v], 1)
        lo, hi = np.where(cut, np.minimum(lo, t), lo), np.where(cut, np.maximum(hi, t), hi)
    for u in range(3):
        on = d[:, u] == 0
        lo, hi = np.where(on, np.minimum(lo, p[:, u]), lo), np.where(on, np.maximum(hi, p[:, u]), hi)
    return lo, hi


def crossing(A, B, tol):
    """For pairs of triangles A[i], B[i] (n, 3, 3): whether they cross. Touching within tol, and lying in one plane, are
    not counted."""
    n2 = np.cross(B[:, 1] - B[:, 0], B[:, 2] - B[:, 0])
    n1 = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0])
    n1 /= np.maximum(np.linalg.norm(n1, axis=1, keepdims=True), 1e-300)
    n2 /= np.maximum(np.linalg.norm(n2, axis=1, keepdims=True), 1e-300)
    dA = np.einsum("nkj,nj->nk", A - B[:, :1], n2)
    dB = np.einsum("nkj,nj->nk", B - A[:, :1], n1)
    dA[np.abs(dA) < tol] = 0
    dB[np.abs(dB) < tol] = 0
    sides = lambda d: ((d > 0).any(1) & (d < 0).any(1))   # noqa: E731  corners on both sides of the other plane
    ok = sides(dA) & sides(dB)
    out = np.zeros(len(A), bool)
    if not ok.any():
        return out
    A, B, dA, dB, n1, n2 = A[ok], B[ok], dA[ok], dB[ok], n1[ok], n2[ok]
    D = np.cross(n1, n2)
    ax = np.argmax(np.abs(D), axis=1)
    pA, pB = np.take_along_axis(A, ax[:, None, None].repeat(3, 1), 2)[..., 0], np.take_along_axis(B, ax[:, None, None].repeat(3, 1), 2)[..., 0]
    a0, a1 = _interval(pA, dA)
    b0, b1 = _interval(pB, dB)
    out[np.flatnonzero(ok)] = (a0 < b1 - tol) & (b0 < a1 - tol)
    return out


CARD_TOL = 1e-6          # share of the model's size taken as touching on the card, which works in single precision


def crossings(V, F, card=None):
    """Faces that cross another face of the same surface, without sharing a corner with it. On the graphics card when
    there is one (each face walks the tracer's box tree, gpu.py `crossing`); on the processor otherwise."""
    from . import gpu
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    if not len(F):
        return np.zeros(0, np.int64)
    if gpu.device() is not None if card is None else card:
        return _on_card(V, F)
    return _on_processor(V, F)


def _on_card(V, F):
    import pyopencl as cl
    from . import gpu
    ctx, prog = gpu._program()
    queue = cl.CommandQueue(ctx)
    V = V - (V.min(0) + V.max(0)) / 2                  # single precision is kindest near the middle
    t = V[F]
    lo, hi, _, ids, first = gpu._tree(t)
    flags = cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR
    put = lambda a: cl.Buffer(ctx, flags, hostbuf=np.ascontiguousarray(a))   # noqa: E731
    out = cl.Buffer(ctx, cl.mem_flags.WRITE_ONLY, 4 * len(F))
    four = np.zeros((len(F), 4), np.int32)
    four[:, :3] = F
    tol = CARD_TOL * float(np.ptp(V, axis=0).max())
    cl.Kernel(prog, "crossing")(queue, (len(F),), None, put(gpu._four(lo)), put(gpu._four(hi)), put(np.asarray(ids, np.int32)), np.int32(first),
                  put(gpu._four(t.reshape(-1, 3))), put(four), out, np.float32(tol))
    hit = np.empty(len(F), np.int32)
    cl.enqueue_copy(queue, hit, out)
    return np.flatnonzero(hit)


def _on_processor(V, F):
    P = near_pairs(V, F)
    if not len(P):
        return np.zeros(0, np.int64)
    size = float(np.ptp(V, axis=0).max())
    hit = np.zeros(len(P), bool)
    for s in range(0, len(P), 1_000_000):
        hit[s:s + 1_000_000] = crossing(V[F[P[s:s + 1_000_000, 0]]], V[F[P[s:s + 1_000_000, 1]]], EPS * size)
    return np.unique(P[hit])


def flipped(V, F, V0, F0, limit=-.5):
    """Faces of a new surface (V, F) that point against the nearest face of the old one (V0, F0)."""
    from scipy.spatial import cKDTree
    c, c0 = V[F].mean(1), V0[F0].mean(1)
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    n0 = np.cross(V0[F0[:, 1]] - V0[F0[:, 0]], V0[F0[:, 2]] - V0[F0[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    n0 /= np.maximum(np.linalg.norm(n0, axis=1, keepdims=True), 1e-300)
    _, i = cKDTree(c0).query(c)
    return np.flatnonzero((n * n0[i]).sum(1) < limit)
