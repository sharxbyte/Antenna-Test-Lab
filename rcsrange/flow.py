"""Detailed airflow over a whole model, Mach 0.01 to 6.7, with shock waves and leading-edge vortices.

Compressible finite volumes on a stretched box of cells: HLLC fluxes (Toro 1994), second order with van Albada's limiter,
three-stage local time steps, and Thornber's change to the fluxes for slow air. The surface lies between cells. Each link
between two cell middles that crosses it sees a mirror image of the air on its own side, so plates thinner than a cell
work. Air has no friction here; friction is added by the formulas of the quick method.

The same scheme is written twice: for the graphics card (OpenCL) and, much slower, for the processor.
Speeds are over the speed of sound of the free air, densities over its density.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from . import limits
from . import wind as W

LOW, HIGH = .01, W.TOP              # below Mach 0.01 dynamic pressure nears the rounding of 32-bit numbers
# Even cells need these counts: the ONERA M6 wing at Mach 0.84 (test_wind) gave lift 0.247, 0.242, 0.258 and 0.260 at
# 0.3, 0.8, 1.5 and 2.5 million cells against 0.27 measured; 2.5 million takes about 7 s on a Radeon RX 7900 XTX.
# More than 8 million bought nothing (measured 2026-12-14 on the same wing): lift .260, .272, .276, .271 and .277 at 2.5, 4, 6, 8
# and 12 million, with pressure errors above of .136, .115, .089, .078 and .097, in 8, 15, 22, 34 and 65 s.
CELLS = {"Quick": 2.5e6, "Normal": 4e6, "Fine": 8e6}
# Grading inside the box round the model: spacing grows from the finest at its ends (nose, tail, tips) to this many times
# that in the middle, along x, y and z. Off (1): on the swept test wing at 1.5 million cells, 2.5 and 2.0 gave lift 0.223,
# 1.6 and 1.4 gave 0.243, and even cells 0.254 (quick method 0.279), as the middle of the box holds the leading edge of
# the middle of the span. Cells grow only outside the box, toward the tunnel walls.
GRADE = (1.0, 1.0, 1.0)
STEPS = {"Quick": 2500, "Normal": 3000, "Fine": 4000}
SLOW = 10                                 # times fewer cells without a graphics card, which is about 100 times faster (2026-12-14)
G = 1.4
STAGES = (.1918, .4929, 1.0)
CFL = .8
BYTES = 72                                # per cell, with working copies
KEEP = 16                                 # checks of 50 steps averaged when the air does not settle

SOURCE = r"""
#define G 1.4f
typedef struct { float r, u, v, w, p; } Q;
typedef struct { float n[4]; int i[8]; float w[8]; float t[4]; } Ghost;   /* n[3]: speed of the air out through the wall; t: its speed along it */
typedef struct { int nx, ny, nz, lo, hi; float r, u, v, w, p; } Box;

Q raw(__global const float *U, int N, int i) {
    Q q; q.r = U[i]; float k = 1 / q.r;
    q.u = U[N + i] * k; q.v = U[2 * N + i] * k; q.w = U[3 * N + i] * k;
    q.p = max((G - 1) * (U[4 * N + i] - .5f * q.r * (q.u * q.u + q.v * q.v + q.w * q.w)), 1e-5f);
    return q;
}
Q at(__global const float *U, __constant Box *b, int N, int x, int y, int z) {
    int flip = 0;
    if (y < 0 && b->lo) { y = -1 - y; flip = 1; }
    if (y >= b->ny && b->hi) { y = 2 * b->ny - 1 - y; flip = 1; }
    if (x < 0 || y < 0 || z < 0 || x >= b->nx || y >= b->ny || z >= b->nz) { Q q = {b->r, b->u, b->v, b->w, b->p}; return q; }
    Q q = raw(U, N, (z * b->ny + y) * b->nx + x);
    if (flip) q.v = -q.v;
    return q;
}
Q mirror(__global const float *U, int N, __global const Ghost *g) {
    Q q = {0, 0, 0, 0, 0};
    for (int k = 0; k < 8; k++) if (g->w[k] > 0) {
        Q a = raw(U, N, g->i[k]); float w = g->w[k];
        q.r += w * a.r; q.u += w * a.u; q.v += w * a.v; q.w += w * a.w; q.p += w * a.p;
    }
    float un = q.u * g->n[0] + q.v * g->n[1] + q.w * g->n[2];
    if (g->n[3] > 0) {               /* air blown out along its nozzle: the wall's speed along it is the jet's */
        q.u += 2 * (g->t[0] - (q.u - un * g->n[0])); q.v += 2 * (g->t[1] - (q.v - un * g->n[1])); q.w += 2 * (g->t[2] - (q.w - un * g->n[2]));
    }
    float s = 2 * (un - g->n[3]);
    q.u -= s * g->n[0]; q.v -= s * g->n[1]; q.w -= s * g->n[2];
    return q;
}
float lim(float a, float b) { return a * b > 0 ? a * b * (a + b) / (a * a + b * b + 1e-20f) : 0; }
Q face(Q a, Q b, Q c, float s) {        /* value at the side of b toward c (s = 1) or toward a (s = -1) */
    Q q; s *= .5f;
    q.r = b.r + s * lim(b.r - a.r, c.r - b.r); q.p = b.p + s * lim(b.p - a.p, c.p - b.p);
    q.u = b.u + s * lim(b.u - a.u, c.u - b.u); q.v = b.v + s * lim(b.v - a.v, c.v - b.v); q.w = b.w + s * lim(b.w - a.w, c.w - b.w);
    if (q.r < 1e-3f || q.p < 1e-4f) return b;
    return q;
}
void hllc(Q a, Q b, int d, float *f) {
    float ca = sqrt(G * a.p / a.r), cb = sqrt(G * b.p / b.r);
    float va = a.u * a.u + a.v * a.v + a.w * a.w, vb = b.u * b.u + b.v * b.v + b.w * b.w;
    float z = min(1.f, max(sqrt(va) / ca, sqrt(vb) / cb));
    float m, e;
    m = .5f * (a.u + b.u); e = .5f * z * (a.u - b.u); a.u = m + e; b.u = m - e;
    m = .5f * (a.v + b.v); e = .5f * z * (a.v - b.v); a.v = m + e; b.v = m - e;
    m = .5f * (a.w + b.w); e = .5f * z * (a.w - b.w); a.w = m + e; b.w = m - e;
    va = a.u * a.u + a.v * a.v + a.w * a.w; vb = b.u * b.u + b.v * b.v + b.w * b.w;
    float ua = d == 0 ? a.u : d == 1 ? a.v : a.w, ub = d == 0 ? b.u : d == 1 ? b.v : b.w;
    float Ea = a.p / (G - 1) + .5f * a.r * va, Eb = b.p / (G - 1) + .5f * b.r * vb;
    float ra = sqrt(a.r), rb = sqrt(b.r), t = 1 / (ra + rb);
    float um = (ra * ua + rb * ub) * t;
    float H = (ra * (Ea + a.p) / a.r + rb * (Eb + b.p) / b.r) * t;
    float ux = (ra * a.u + rb * b.u) * t, uy = (ra * a.v + rb * b.v) * t, uz = (ra * a.w + rb * b.w) * t;
    float cm = sqrt(max((G - 1) * (H - .5f * (ux * ux + uy * uy + uz * uz)), 1e-6f));
    float sa = min(ua - ca, um - cm), sb = max(ub + cb, um + cm);
    float ss = (b.p - a.p + a.r * ua * (sa - ua) - b.r * ub * (sb - ub)) / (a.r * (sa - ua) - b.r * (sb - ub));
    Q q = ss >= 0 ? a : b; float un = ss >= 0 ? ua : ub, E = ss >= 0 ? Ea : Eb, s = ss >= 0 ? sa : sb;
    float U[5] = {q.r, q.r * q.u, q.r * q.v, q.r * q.w, E};
    for (int k = 0; k < 5; k++) f[k] = U[k] * un;
    f[1 + d] += q.p; f[4] += q.p * un;
    if ((ss >= 0 && sa < 0) || (ss < 0 && sb > 0)) {
        float c = q.r * (s - un) / (s - ss);
        float V[5] = {c, c * q.u, c * q.v, c * q.w, c * (E / q.r + (ss - un) * (ss + q.p / (q.r * (s - un))))};
        V[1 + d] = c * ss;
        for (int k = 0; k < 5; k++) f[k] += s * (V[k] - U[k]);
    }
}
__kernel void gather(__global const float *U, __global const int *idx, __global float *out, int N, int count) {
    int i = get_global_id(0), k = get_global_id(1);
    if (i < count && k < 5) out[k * count + i] = U[k * N + idx[i]];
}
__kernel void stage(__global const float *U0, __global const float *U, __global float *O, __global const int *link,
                    __global const int *six, __global const Ghost *gh, __global const float *inv, __constant Box *b, float alpha) {
    int x = get_global_id(0), y = get_global_id(1), z = get_global_id(2);
    int N = b->nx * b->ny * b->nz, i = (z * b->ny + y) * b->nx + x;
    int l = link[i];
    if (l == -2) { for (int k = 0; k < 5; k++) O[k * N + i] = U0[k * N + i]; return; }
    Q q = raw(U, N, i);
    float c = sqrt(G * q.p / q.r), R[5] = {0, 0, 0, 0, 0}, f[5];
    float h[3] = {inv[x], inv[b->nx + y], inv[b->nx + b->ny + z]};
    float rate = (fabs(q.u) + c) * h[0] + (fabs(q.v) + c) * h[1] + (fabs(q.w) + c) * h[2];
    for (int d = 0; d < 3; d++) {
        int ex = d == 0, ey = d == 1, ez = d == 2;
        int gm = l >= 0 ? six[6 * l + 2 * d] : -1, gp = l >= 0 ? six[6 * l + 2 * d + 1] : -1;
        Q m = gm >= 0 ? mirror(U, N, gh + gm) : at(U, b, N, x - ex, y - ey, z - ez);
        Q p = gp >= 0 ? mirror(U, N, gh + gp) : at(U, b, N, x + ex, y + ey, z + ez);
        Q a, e;
        if (gp >= 0) e = face(q, p, p, -1);
        else {
            int X = x + ex, Y = y + ey, Z = z + ez, g = -1;
            if (X < b->nx && Y < b->ny && Z < b->nz) { int j = link[(Z * b->ny + Y) * b->nx + X]; if (j >= 0) g = six[6 * j + 2 * d + 1]; }
            e = face(q, p, g >= 0 ? mirror(U, N, gh + g) : at(U, b, N, x + 2 * ex, y + 2 * ey, z + 2 * ez), -1);
        }
        hllc(face(m, q, p, 1), e, d, f);
        for (int k = 0; k < 5; k++) R[k] -= f[k] * h[d];
        if (gm >= 0) a = face(m, m, q, 1);
        else {
            int X = x - ex, Y = y - ey, Z = z - ez, g = -1;
            if (X >= 0 && Y >= 0 && Z >= 0) { int j = link[(Z * b->ny + Y) * b->nx + X]; if (j >= 0) g = six[6 * j + 2 * d]; }
            a = face(g >= 0 ? mirror(U, N, gh + g) : at(U, b, N, x - 2 * ex, y - 2 * ey, z - 2 * ez), m, q, 1);
        }
        hllc(a, face(m, q, p, -1), d, f);
        for (int k = 0; k < 5; k++) R[k] += f[k] * h[d];
    }
    float dt = alpha / rate;
    float V[5];
    for (int k = 0; k < 5; k++) V[k] = U0[k * N + i] + dt * R[k];
    float ke = .5f * (V[1] * V[1] + V[2] * V[2] + V[3] * V[3]) / V[0];
    if (!(V[0] > .02f) || !((V[4] - ke) > .005f)) for (int k = 0; k < 5; k++) V[k] = U0[k * N + i];
    for (int k = 0; k < 5; k++) O[k * N + i] = V[k];
}
"""


# ---------------------------------------------------------------- the box of cells

def _graded(lo, hi, h, ratio, half=False):
    """Edges from lo to hi: spacing h at both ends (at the end hi only, for half), growing smoothly to ratio * h in the middle."""
    if ratio <= 1:
        m = max(int(np.ceil((hi - lo) / h)), 2)
        return lo + h * np.arange(m + 1) if half else (lo + hi) / 2 + h * (np.arange(m + 1) - m / 2)
    t = np.linspace(0, 1, 4001)
    shape = 1 + (ratio - 1) * (np.sin(np.pi * t / 2) if half else np.sin(np.pi * t))     # spacing over h along the run
    if half:
        shape = shape[::-1]                                      # half: the model's middle plane is at lo, its tip at hi
    u = np.r_[0, np.cumsum((1 / shape[1:] + 1 / shape[:-1]) / 2) * (t[1] - t[0])]   # cells per h of length, integrated
    m = max(int(np.ceil(u[-1] * (hi - lo) / h)), 2)
    return lo + (hi - lo) * np.interp(np.linspace(0, u[-1], m + 1), u, t)


def _line(lo, hi, h, n, far, half=False, ratio=1.0):
    """Cell edges along one direction: spacing h from lo to hi (growing to ratio * h in the middle, for graded cells), then
    growing steps out to a distance far."""
    mid = _graded(lo, hi, h, ratio, half)
    if not n:
        return mid
    h = mid[1] - mid[0] if half else min(mid[1] - mid[0], mid[-1] - mid[-2])
    g = 1.05
    for _ in range(60):                                          # growth that reaches far in n steps
        r = h * g * (g ** n - 1) / (g - 1)
        g = max(1.0005, g * (far / r) ** (.7 / n))
    out = np.cumsum(h * g ** np.arange(1, n + 1))
    return np.r_[[] if half else mid[0] - out[::-1], mid, mid[-1] + out]


def lines(body, cells, mach, half, slab=None):
    """Cell edges in x, y and z, with about the wanted number of cells."""
    lo, hi = body.V.min(0), body.V.max(0)
    size = hi - lo
    big = float(max(size[0], size[1] if slab is None else 0, size[2]))
    far = big * (12 if mach < 1.15 else 3.5)
    pad = .12 * size[0]
    flat = size[2] < .35 * size[0]
    shape = np.array([1.0, 1.4, .5 if flat else 1.0])
    y0 = float(body.centre[1])

    def make(h):
        hs = h * shape
        hs[2] = min(hs[2], max(size[2] / 6, h / 5))
        n = int(np.clip(np.log(far / h) / np.log(1.16), 8, 60))
        X = _line(lo[0] - pad, hi[0] + pad, hs[0], n, far, ratio=GRADE[0])
        padz = max(.5 * size[2], .06 * size[0])
        Z = _line(lo[2] - padz, hi[2] + padz, hs[2], n + int(flat) * 4, far, ratio=GRADE[2])
        if slab is not None:
            Y = np.linspace(y0 - slab / 2, y0 + slab / 2, 3)
        elif half:
            Y = _line(y0, hi[1] + pad * .7, hs[1], n, far, True, ratio=GRADE[1])
        else:
            Y = _line(lo[1] - pad * .7, hi[1] + pad * .7, hs[1], n, far, ratio=GRADE[1])
        return X, Y, Z
    a, b = big / 4000, big
    for _ in range(40):
        h = np.sqrt(a * b)
        if np.prod([len(e) - 1.0 for e in make(h)]) > cells:
            a = h
        else:
            b = h
    return make(b)


def _hits(V, F, c, axis, side=1):
    """Where lines through the cell middles along one axis cross the surface: (line in each other axis, place, face)."""
    u, v = [k for k in range(3) if k != axis]
    P = V[F]
    A = P[..., [u, v]] + side * np.array([1.2345e-7, 2.3456e-7]) * max(np.ptp(V, axis=0).max(), 1e-12)   # so no line runs exactly along an edge
    lo, hi = A.min(1), A.max(1)
    i0, i1 = np.searchsorted(c[u], lo[:, 0]), np.searchsorted(c[u], hi[:, 0])
    j0, j1 = np.searchsorted(c[v], lo[:, 1]), np.searchsorted(c[v], hi[:, 1])
    nj = j1 - j0
    count = (i1 - i0) * nj
    out, order, start = [], np.flatnonzero(count), 0
    total = np.cumsum(count[order])

    def cr(p, r):
        return p[:, 0] * r[:, 1] - p[:, 1] * r[:, 0]
    while start < len(order):                                    # in parts, so big faces do not fill the memory
        stop = max(start + 1, int(np.searchsorted(total, (total[start - 1] if start else 0) + 4_000_000)))
        f = order[start:stop]
        start = stop
        t = np.repeat(f, count[f])
        k = np.arange(len(t)) - np.repeat(np.cumsum(count[f]) - count[f], count[f])
        i, j = i0[t] + k // nj[t], j0[t] + k % nj[t]
        q = np.stack([c[u][i], c[v][j]], 1)
        a, b, d = A[t, 0], A[t, 1], A[t, 2]
        w = np.stack([cr(b - q, d - q), cr(d - q, a - q), cr(a - q, b - q)], 1)
        s = w.sum(1)
        ok = (s != 0) & ((w >= 0).all(1) | (w <= 0).all(1))
        t, i, j, w = t[ok], i[ok], j[ok], w[ok] / s[ok, None]
        out.append((i, j, (P[t, :, axis] * w).sum(1), t))
    if not out:
        return tuple(np.zeros(0, int) for _ in range(4))
    return tuple(np.concatenate(x) for x in zip(*out))


def _walls(V, F, n, c, axis):
    """Crossings as in _hits, with the way the wall faces: the mean of both faces where a line meets an edge exactly."""
    i, j, at, f = _hits(V, F, c, axis)
    m = n[f].copy()
    a, b, at2, f2 = _hits(V, F, c, axis, -1)
    wide = len(c[[k for k in range(3) if k != axis][1]])
    p, q = i * wide + j, a * wide + b
    o, r = np.lexsort((at, p)), np.lexsort((at2, q))
    top = int(max(p.max(initial=0), q.max(initial=0))) + 1
    x, y = np.bincount(p, minlength=top), np.bincount(q, minlength=top)
    o, r = o[(x == y)[p[o]]], r[(x == y)[q[r]]]                  # lines that cross the same number of times both ways
    both = (np.abs(at[o] - at2[r]) < 1e-5 * np.ptp(V, axis=0).max()) & (n[f[o], axis] * n[f2[r], axis] > 0)
    mean = m[o[both]] + n[f2[r[both]]]
    m[o[both]] = mean / np.linalg.norm(mean, axis=1)[:, None]
    return i, j, at, m, f


@dataclass
class Box:
    edges: tuple                       # x, y, z
    c: tuple                           # middles
    link: np.ndarray                   # per cell: -1 free, -2 inside the body, or row in six
    six: np.ndarray                    # (k, 6): image on each side (x-, x+, y-, y+, z-, z+) or -1
    n: np.ndarray                      # images: surface direction, cells and weights
    idx: np.ndarray
    w: np.ndarray
    half: bool
    slab: bool
    vn: np.ndarray = None              # images: speed of the air out through the wall there, over the speed of sound
    vt: np.ndarray = None              # images: (3) speed of blown-out air along the wall, likewise

    @property
    def shape(self):
        return tuple(len(a) for a in self.c)                     # nx, ny, nz

    def middle(self, g):
        nx, ny, _ = self.shape
        return np.stack([self.c[0][g % nx], self.c[1][g // nx % ny], self.c[2][g // (nx * ny)]], -1)


def _around(c, X):
    """The eight cells around each point and their shares."""
    dims, ix, fr = [len(a) for a in c], [], []
    for a in range(3):
        i = np.clip(np.searchsorted(c[a], X[:, a]) - 1, 0, max(dims[a] - 2, 0))
        ix.append(i)
        fr.append(np.clip((X[:, a] - c[a][i]) / (c[a][i + 1] - c[a][i]), 0, 1) if dims[a] > 1 else np.zeros(len(X)))
    idx, w = np.zeros((len(X), 8), np.int32), np.zeros((len(X), 8))
    for k in range(8):
        s = [(k >> a) & 1 for a in range(3)]
        j = [np.minimum(ix[a] + s[a], dims[a] - 1) for a in range(3)]
        idx[:, k] = (j[2] * dims[1] + j[1]) * dims[0] + j[0]
        w[:, k] = np.prod([fr[a] if s[a] else 1 - fr[a] for a in range(3)], axis=0)
    return idx, w


def _weights(c, solid, X, at, n, y0, half, own=None):
    """The same, using only cells in the air on the point's side of the surface. The third result marks points without any."""
    if half:
        X = np.c_[X[:, 0], y0 + np.abs(X[:, 1] - y0), X[:, 2]]
    idx, w = _around(c, X)
    nx, ny = len(c[0]), len(c[1])
    q = np.stack([c[0][idx % nx], c[1][idx // nx % ny], c[2][idx // (nx * ny)]], -1)
    w = np.where(~solid[idx] & (((q - at[:, None]) * n[:, None]).sum(-1) > 0), w, 0)
    t = w.sum(1)
    poor = t < .05
    if own is not None:
        idx[poor], w[poor] = own[poor, None], 0
        w[poor, 0] = 1
        t = w.sum(1)
    return idx, (w / np.maximum(t, 1e-9)[:, None]).astype(np.float32), poor


def make_box(body, cells, mach, half=False, slab=None):
    edges = lines(body, cells, mach, half, slab)
    c = tuple((e[1:] + e[:-1]) / 2 for e in edges)
    nx, ny, nz = dims = [len(a) for a in c]
    V, F = body.V, body.F
    _, n, _ = W.geometry(V, F)
    N, stride = nx * ny * nz, (1, nx, nx * ny)
    box = Box(edges, c, None, None, None, None, None, half, slab is not None)
    vote, found = np.zeros(N, np.int8), []
    for axis in range(3):
        u, v = [k for k in range(3) if k != axis]
        i, j, at, m, f = _walls(V, F, n, c, axis)
        k = np.searchsorted(c[axis], at)                          # first middle beyond the crossing
        turn = np.zeros((dims[axis] + 1, dims[u] * dims[v]), np.int16)
        np.add.at(turn, (k, i + j * dims[u]), np.where(m[:, axis] < 0, 1, -1).astype(np.int16))
        inside = (np.cumsum(turn, 0)[:-1] > 0).reshape(dims[axis], dims[v], dims[u])
        vote += np.moveaxis(inside, (0, 1, 2), (2 - axis, 2 - v, 2 - u)).reshape(-1).astype(np.int8)
        ok = (k > 0) & (k < dims[axis])
        found.append((axis, (i * stride[u] + j * stride[v])[ok] + (k[ok] - 1) * stride[axis], at[ok], m[ok], f[ok]))
    solid = vote >= 2
    rows = []
    for axis, left, at, m, f in found:
        # a line that only skims a surface, with air on both sides, is not blocked by it
        real = np.abs(m[:, axis]) > np.where(solid[left] | solid[left + stride[axis]], 1e-6, .1)
        for way, me in ((1, left), (0, left + stride[axis])):     # way 1: the surface is on the far side of the cell
            keep = ~solid[me] & ((m[:, axis] < 0) == (way == 1)) & real
            p = box.middle(me[keep])
            p[:, axis] = at[keep]
            rows.append((me[keep], np.full(keep.sum(), 2 * axis + way), p, m[keep], f[keep]))
    g, d, p, m, fc = (np.concatenate(x) for x in zip(*rows))
    order = np.lexsort((np.abs(p - box.middle(g)).sum(1), d, g))  # the nearest crossing on each side counts
    g, d, p, m, fc = g[order], d[order], p[order], m[order], fc[order]
    first = np.r_[True, (np.diff(g) != 0) | (np.diff(d) != 0)][:len(g)]
    g, d, p, m, fc = g[first], d[first], p[first], m[first], fc[first]
    # an air cell next to an inner cell without a crossing between them (a grazed edge): a wall square to the link
    s3, more = solid.reshape(nz, ny, nx), []
    for axis in range(3):
        ax = 2 - axis
        z, y, x = np.nonzero(np.diff(s3, axis=ax))
        left = (z * ny + y) * nx + x
        me = np.where(solid[left], left + stride[axis], left)
        side = np.where(solid[left], 2 * axis, 2 * axis + 1)
        new = ~np.isin(me * 6 + side, g * 6 + d)
        if new.any():
            e = np.zeros((new.sum(), 3))
            e[:, axis] = np.where(solid[left[new]], 1, -1)
            more.append((me[new], side[new], (box.middle(left[new]) + box.middle(left[new] + stride[axis])) / 2, e, np.full(new.sum(), -1)))
    if more:
        g, d, p, m, fc = (np.concatenate([a, *b]) for a, b in zip((g, d, p, m, fc), zip(*more)))
    if not len(g):
        raise ValueError("The cells are too big to see this model. Choose more cells")
    beyond = box.middle(g)
    for a in range(3):
        on = d // 2 == a
        k, e = (g[on] // stride[a]) % dims[a] + np.where(d[on] % 2, 1, -1), c[a]
        beyond[on, a] = np.where(k < 0, 2 * e[0] - e[min(1, dims[a] - 1)], np.where(k >= dims[a], 2 * e[-1] - e[max(dims[a] - 2, 0)], e[np.clip(k, 0, dims[a] - 1)]))
    h = ((beyond - p) * m).sum(1)
    image = beyond - 2 * np.minimum(h, 0)[:, None] * m
    box.idx, box.w, _ = _weights(c, solid, image, p, m, body.centre[1], half, g.astype(np.int32))
    box.n = m.astype(np.float32)
    blow = np.zeros(len(F)) if getattr(body, "blow", None) is None else np.asarray(body.blow, float)
    box.vn = np.where(fc >= 0, blow[np.maximum(fc, 0)] * mach, 0).astype(np.float32)
    jet = np.zeros((len(F), 3)) if getattr(body, "jet", None) is None else np.asarray(body.jet, float)
    box.vt = (np.where((fc >= 0)[:, None], jet[np.maximum(fc, 0)], 0) * mach).astype(np.float32)
    box.link = np.full(N, -1, np.int32)
    box.link[solid] = -2
    u, inv = np.unique(g, return_inverse=True)
    box.link[u] = np.arange(len(u))
    box.six = np.full((len(u), 6), -1, np.int32)
    box.six[inv, d] = np.arange(len(g))
    return box


# ---------------------------------------------------------------- graphics card and processor

@lru_cache(maxsize=1)
def _program():
    import pyopencl as cl
    from . import gpu
    ctx = cl.Context([gpu.device()])
    return ctx, cl.Program(ctx, SOURCE).build(options=["-cl-mad-enable"])


class Card:
    def __init__(self, box, free, U):
        import pyopencl as cl
        self.cl, (ctx, prog) = cl, _program()
        self.ctx = ctx
        self.queue, self.shape, self.N = cl.CommandQueue(ctx), box.shape, int(np.prod(box.shape))
        mf = cl.mem_flags

        def ro(a):
            return cl.Buffer(ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=a)
        self.U = [cl.Buffer(ctx, mf.READ_WRITE, 20 * self.N) for _ in range(3)]
        cl.enqueue_copy(self.queue, self.U[0], np.ascontiguousarray(U, np.float32))
        gh = np.zeros(len(box.n), np.dtype([("n", "4f4"), ("i", "8i4"), ("w", "8f4"), ("t", "4f4")]))
        gh["n"][:, :3], gh["i"], gh["w"] = box.n, box.idx, box.w
        gh["n"][:, 3] = 0 if box.vn is None else box.vn
        if box.vt is not None:
            gh["t"][:, :3] = box.vt
        head = np.zeros(1, np.dtype([("d", "5i4"), ("f", "5f4")]))
        head["d"], head["f"] = (*box.shape, box.half or box.slab, box.slab), free
        inv = np.concatenate([1 / np.diff(e) for e in box.edges]).astype(np.float32)
        self.args = [ro(box.link), ro(box.six), ro(gh), ro(inv), ro(head)]
        self.kernel = cl.Kernel(prog, "stage")
        self.gather = cl.Kernel(prog, "gather")

    def run(self, steps):
        a, b, c = self.U
        for _ in range(steps):
            src = a
            for k, s in enumerate(STAGES):
                dst = (b, c)[k % 2]
                self.kernel(self.queue, self.shape, None, a, src, dst, *self.args, np.float32(CFL * s))
                src = dst
            a, b = b, a
        self.U = [a, b, c]
        self.queue.finish()

    def read(self):
        out = np.empty((5, self.N), np.float32)
        self.cl.enqueue_copy(self.queue, out, self.U[0])
        return out

    def read_at(self, indices):
        indices = np.ascontiguousarray(indices, dtype=np.int32)
        count = len(indices)
        if not count:
            return np.empty((5, 0), np.float32)
        if getattr(self, "_sample_indices", None) is not indices:
            mf = self.cl.mem_flags
            self._sample_indices = indices
            self._sample_index_buffer = self.cl.Buffer(self.ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=indices)
            self._sample_output_buffer = self.cl.Buffer(self.ctx, mf.WRITE_ONLY, 5 * count * np.dtype(np.float32).itemsize)
            self._sample_values = np.empty((5, count), np.float32)
        self.gather(self.queue, (count, 5), None, self.U[0], self._sample_index_buffer,
                    self._sample_output_buffer, np.int32(self.N), np.int32(count))
        self.cl.enqueue_copy(self.queue, self._sample_values, self._sample_output_buffer)
        return self._sample_values


UNSETTLED = "The airflow did not settle. Try more cells, or a smaller angle"
MOST_FORCE = 100.0                        # no body reaches a lift or drag coefficient near this; past it the run has blown up


def sane(U, mach):
    """Whether the air in the cells is still physical: finite, density and pressure positive and within a thousand times
    the free stream's, and no speed beyond ten times the free stream's or five times the speed of sound (units: free-stream
    density and speed of sound). A run can blow up to huge but finite numbers (the user's Reclaimer, 2026-12-14: a lift
    coefficient near 1e21 was shown as a result), which the finite test alone lets through."""
    U = np.asarray(U, np.float64).reshape(5, -1)
    if not np.isfinite(U).all():
        return False
    rho = U[0]
    if (rho <= 1e-3).any() or (rho >= 1e3).any():
        return False
    v = U[1:4] / rho
    s2 = (v ** 2).sum(0)
    p = (G - 1) * (U[4] - .5 * rho * s2)
    return bool((p > 1e-3 / G).all() and (p < 1e3 / G).all() and (s2 < max(10 * mach, 5.0) ** 2).all())


def primitive(U):
    """Density, velocity and pressure from what the cells hold."""
    v = U[1:4] / U[0]
    return np.concatenate([U[:1], v, np.maximum((G - 1) * (U[4] - .5 * U[0] * (v ** 2).sum(0)), 1e-5)[None]])


class Processor:
    """The same steps without a graphics card: the card's kernel compiled for the processor and spread over every thread
    the program allows (native/src/euler.rs), or numpy on one thread when the compiled module is missing."""

    def __init__(self, box, free, U):
        self.box, self.free, self.U = box, np.array(free, np.float32), np.asarray(U, np.float32).copy()
        self.inv = [(1 / np.diff(e)).astype(np.float32) for e in box.edges]
        from . import native
        self.compiled = native.available() and hasattr(native._rust, "euler_run")
        if self.compiled:
            m = len(box.n)
            n4 = np.zeros((m, 4), np.float32)
            n4[:, :3] = box.n
            n4[:, 3] = 0 if box.vn is None else box.vn
            t4 = np.zeros((m, 4), np.float32)
            if box.vt is not None:
                t4[:, :3] = box.vt
            self._args = (np.ascontiguousarray(box.link, np.int32), np.ascontiguousarray(box.six, np.int32).reshape(-1, 6),
                          n4, np.ascontiguousarray(box.idx, np.int32).reshape(m, 8), np.ascontiguousarray(box.w, np.float32).reshape(m, 8),
                          t4, np.concatenate(self.inv).astype(np.float32), np.array([*box.shape, bool(box.half or box.slab), bool(box.slab)], np.int32),
                          self.free.astype(np.float32), (CFL * np.array(STAGES)).astype(np.float32))

    def rhs(self, U):
        b = self.box
        nx, ny, nz = b.shape
        q = primitive(U)
        gh = np.einsum("cik,ik->ci", q[:, b.idx], b.w)
        un = (gh[1:4] * b.n.T).sum(0)
        if b.vn is not None and b.vt is not None:                 # blown out along its nozzle: the jet's speed along the wall
            out = b.vn > 0
            gh[1:4] += np.where(out, 2 * (b.vt.T - (gh[1:4] - un * b.n.T)), 0)
        gh[1:4] -= 2 * (un - (0 if b.vn is None else b.vn)) * b.n.T
        rows = np.flatnonzero(b.link >= 0)
        R, c, rate = np.zeros_like(q), np.sqrt(G * q[4] / q[0]), 0

        def put(base, g):
            return np.where(g >= 0, gh[:, np.maximum(g, 0)], base)
        for d in range(3):
            ax = 3 - d
            h = self.inv[d].reshape([-1 if k == ax else 1 for k in range(1, 4)])
            rate = rate + ((np.abs(q[1 + d]) + c).reshape(nz, ny, nx) * h).ravel()
            A = np.moveaxis(q.reshape(5, nz, ny, nx), ax, 1)      # (5, along, ...)
            pad = np.broadcast_to(self.free.reshape(5, 1, 1, 1), (5, 2, *A.shape[2:]))
            s = np.array([1, 1, -1, 1, 1], np.float32).reshape(5, 1, 1, 1)
            lo = A[:, [1, 0]] * s if d == 1 and (b.half or b.slab) else pad
            hi = A[:, [-1, -2]] * s if d == 1 and b.slab else pad
            E = np.concatenate([lo, A, hi], 1)
            am, a, p, pp = E[:, :-3], E[:, 1:-2], E[:, 2:-1], E[:, 3:]       # two cells on each side of every face
            gm, gp = np.full(nx * ny * nz, -1), np.full(nx * ny * nz, -1)
            gm[rows], gp[rows] = b.six[b.link[rows], 2 * d], b.six[b.link[rows], 2 * d + 1]
            gm, gp = (np.moveaxis(g.reshape(nz, ny, nx), ax - 1, 0) for g in (gm, gp))
            edge = np.full((1, *gm.shape[1:]), -1)
            lm, lp = np.concatenate([edge, gm]), np.concatenate([edge, gp])  # images of the cell before each face
            rm, rp = np.concatenate([gm, edge]), np.concatenate([gp, edge])  # and of the one after it
            am, pp = put(am, lm), put(pp, rp)
            p1, a1 = put(p, lp), put(a, rm)                       # what each side sees across the face
            L = self._hllc(self._side(am, a, p1, .5), np.where(lp >= 0, self._side(a, p1, p1, -.5), self._side(a, p1, pp, -.5)), d)
            same = (lp < 0) & (rm < 0)
            S = L if same.all() else np.where(same, L, self._hllc(
                np.where(rm >= 0, self._side(a1, a1, p, .5), self._side(am, a1, p, .5)), self._side(a1, p, pp, -.5), d))
            R += (np.moveaxis(S[:, :-1] - L[:, 1:], 1, ax) * h).reshape(5, -1)
        return R, rate

    @staticmethod
    def _side(a, b, c, s):
        x, y = b - a, c - b
        g = x * y
        q = b + s * np.where(g > 0, g * (x + y) / (x * x + y * y + 1e-20), 0)
        return np.where((q[0] < 1e-3) | (q[4] < 1e-4), b, q)

    @staticmethod
    def _hllc(a, b, d):
        a, b = a.copy(), b.copy()
        ca, cb = np.sqrt(G * a[4] / a[0]), np.sqrt(G * b[4] / b[0])
        z = np.minimum(1, np.maximum(np.sqrt((a[1:4] ** 2).sum(0)) / ca, np.sqrt((b[1:4] ** 2).sum(0)) / cb))
        m, e = .5 * (a[1:4] + b[1:4]), .5 * z * (a[1:4] - b[1:4])
        a[1:4], b[1:4] = m + e, m - e
        Ea, Eb = (x[4] / (G - 1) + .5 * x[0] * (x[1:4] ** 2).sum(0) for x in (a, b))
        ra, rb = np.sqrt(a[0]), np.sqrt(b[0])
        t, ua, ub = 1 / (ra + rb), a[1 + d], b[1 + d]
        um = (ra * ua + rb * ub) * t
        H = (ra * (Ea + a[4]) / a[0] + rb * (Eb + b[4]) / b[0]) * t
        v = (ra * a[1:4] + rb * b[1:4]) * t
        cm = np.sqrt(np.maximum((G - 1) * (H - .5 * (v ** 2).sum(0)), 1e-6))
        sa, sb = np.minimum(ua - ca, um - cm), np.maximum(ub + cb, um + cm)
        ss = (b[4] - a[4] + a[0] * ua * (sa - ua) - b[0] * ub * (sb - ub)) / (a[0] * (sa - ua) - b[0] * (sb - ub))
        first = ss >= 0
        q, un, E, s = np.where(first, a, b), np.where(first, ua, ub), np.where(first, Ea, Eb), np.where(first, sa, sb)
        U = np.concatenate([q[:1], q[0] * q[1:4], E[None]])
        f = U * un
        f[1 + d] += q[4]
        f[4] += q[4] * un
        k = q[0] * (s - un) / (s - ss)
        S = np.concatenate([k[None], k * q[1:4], (k * (E / q[0] + (ss - un) * (ss + q[4] / (q[0] * (s - un)))))[None]])
        S[1 + d] = k * ss
        return f + np.where(np.where(first, sa < 0, sb > 0), s * (S - U), 0)

    def run(self, steps):
        if self.compiled:
            from . import native
            a = self._args
            self.U = native._rust.euler_run(np.ascontiguousarray(self.U, np.float32), *a[:9], a[9], int(steps))
            return
        air = self.box.link != -2
        for _ in range(steps):
            U0 = U = self.U
            for s in STAGES:
                R, rate = self.rhs(U)
                N = U0 + np.where(air, CFL * s / rate * R, 0)
                bad = ~((N[0] > .02) & (N[4] - .5 * (N[1:4] ** 2).sum(0) / N[0] > .005))
                U = np.where(bad, U0, N).astype(np.float32)
            self.U = U

    def read(self):
        return self.U


# ---------------------------------------------------------------- a whole run

@dataclass
class Field:
    """Air around the model when a run ends, for drawing."""
    box: Box
    q: np.ndarray                      # (5, cells): density, velocity, pressure
    mach: float
    half: bool
    y0: float

    def at(self, X):
        """(velocity over the wind speed, pressure coefficient, density, whether the point is in the air) at points."""
        X = np.array(X, float).reshape(-1, 3)
        flip = self.half & (X[:, 1] < self.y0)
        X[:, 1] = np.where(flip, 2 * self.y0 - X[:, 1], X[:, 1])
        idx, w = _around(self.box.c, X)
        w = np.where(self.box.link[idx] == -2, 0, w)
        ok = w.sum(1) > .3
        w /= np.maximum(w.sum(1), 1e-12)[:, None]
        v = np.einsum("cik,ik->ci", self.q[:, idx], w)
        vel = v[1:4].T / self.mach
        vel[:, 1] = np.where(flip, -vel[:, 1], vel[:, 1])
        return vel, (v[4] * G - 1) / (G / 2 * self.mach ** 2), v[0], ok


def symmetric(body):
    """Whether left and right are the same, judged by distances between the surface and its mirror image."""
    from scipy.spatial import cKDTree
    c, n, a = W.geometry(body.V, body.F)
    m = c * [1, -1, 1] + [0, 2 * body.centre[1], 0]
    d = cKDTree(c).query(m, k=min(8, len(c)))[1]
    off = np.abs(((m[:, None] - c[d]) * n[d]).sum(-1)).min(1)
    return bool((off * a).sum() / a.sum() < 1e-3 * np.ptp(body.V, axis=0).max())


_speed = [3e9, 2.8e7]                      # cell stages a second on the card and the processor, corrected after each run
                                           # (measured 2026-12-14: RX 7900 XTX at 1 million cells; 24 threads, compiled)


def _most(detail, mach, levels=3):
    """Most steps on each grid. Lift builds up slowly at low speed, and the coarse grids are cheap."""
    k = STEPS[detail] * float(np.clip(.6 / mach, 1, 2))
    return [int(3 * k)] * (levels - 1) + [int(k)]


def cost(body, mach, detail="Normal", beta=0.0, cells=None, card=None):
    """dict(cells, memory in bytes, seconds, device) expected for a run."""
    from . import gpu
    half = beta == 0 and symmetric(body)
    n = float(np.prod([len(x) - 1 for x in lines(body, cells or CELLS[detail], mach, half)]))
    card = gpu.device() is not None if card is None else card
    return dict(cells=int(n), memory=int(n * BYTES), seconds=n * sum(a * b for a, b in zip(_most(detail, mach), (1 / 64, 1 / 8, 1))) * 3 / _speed[0 if card else 1],
                device=gpu.name() if card else None, half=half)


def solve(body, alpha, mach, beta=0.0, detail="Normal", re=1e7, progress=None, stop=None, cells=None, steps=None, slab=None, card=None,
          warm=None):
    """Run until lift and drag stop changing. Returns (Result, Field); Result.state is (box, air, wind axes) to start another
    angle from.
    warm: such a state. The first, coarsest cells then start from that air instead of the still wind; the finer ones from the
    coarser, as always. (Starting the finest cells straight from it took 50 checks where a cold start took 29 on them: the
    change of lift spreads slowly through fine cells.)"""
    from . import gpu
    if not LOW <= mach <= HIGH:
        raise ValueError(f"The detailed method covers Mach {LOW} to {HIGH}")
    card = gpu.device() is not None if card is None else card
    half = slab is None and beta == 0 and symmetric(body)
    y0, ax = float(body.centre[1]), W.wind_axes(alpha, beta)
    d = ax[0] * mach
    free = (1.0, *d, 1 / G)
    start = np.array([1, *d, 1 / G / (G - 1) + .5 * mach ** 2], np.float32)
    total = cells or CELLS[detail]
    levels = [x for x in (total / 64, total / 8) if x > 4e4] + [total]
    most = [steps] * len(levels) if steps else _most(detail, mach, len(levels))
    if not steps and body.blow is not None and np.any(body.blow):
        most[-1] *= 2                                            # air blown through the passages takes longer to settle; runs stop once settled
    work, history, checks = np.array(levels) * most, [], 0
    old = None
    if warm is not None:                                         # turn the old air with the wind, so the far field agrees at once
        box0, U0, ax0, *was = warm                               # was: the Mach number it was solved at, when another
        U0 = np.asarray(U0, np.float32).copy()
        U0[1:4] = (ax.T @ ax0).astype(np.float32) @ U0[1:4]
        if was and was[0] and abs(was[0] - mach) > 1e-9:         # another speed: the air sped up or slowed to this one,
            k = mach / was[0]                                    # at the same density and pressure
            rho = np.maximum(U0[0], 1e-6)
            ke = .5 * (U0[1:4] ** 2).sum(0) / rho
            U0[1:4] *= k
            U0[4] += ke * (k * k - 1)
        old = (box0, U0)
    c, n, a = W.geometry(body.V, body.F)
    if half:
        a = np.where(c[:, 1] >= y0, 2 * a, 0)
    on = np.flatnonzero(a > 0)
    shut = np.zeros(len(c), bool) if body.lid is None else np.asarray(body.lid, bool)
    counted = np.where(shut, 0, a)                               # the force on a lid comes from the duct
    for k, want in enumerate(levels):
        try:
            box = make_box(body, want, mach, half, slab)
        except ValueError:                                       # only a starting guess is lost
            if k < len(levels) - 1:
                continue
            raise
        N = int(np.prod(box.shape))
        if old is not None and old[0].shape == box.shape and all(np.array_equal(a, b) for a, b in zip(old[0].c, box.c)):
            U = np.asarray(old[1], np.float32).copy()             # the same cells: start from that air as it is
        else:
            U = np.repeat(start[:, None], N, 1) if old is None else _carry(*old, box)
        tool = (Card if card else Processor)(box, free, U)
        size = np.stack([np.interp(c[on, i], box.c[i], np.diff(box.edges[i])) for i in range(3)], 1)
        reach = (np.abs(n[on]) * size).sum(1)
        probe = [_weights(box.c, box.link == -2, c[on] + s * reach[:, None] * n[on], c[on], n[on], y0, half) for s in (.6, 1.6)]
        if card and N > 1e6:
            indices = np.concatenate([idx.ravel() for idx, _, _ in probe]).astype(np.int32, copy=False)
            sample_probe, start = [], 0
            for idx, w, valid in probe:
                count = idx.size
                sample_probe.append((np.arange(start, start + count).reshape(idx.shape), w, valid))
                start += count
        else:
            indices, sample_probe = None, probe
        each, history = 50, []
        recent = []                                              # the surface at the last checks, for the mean of unsteady air
        for i in range(0, most[k], each):
            if stop and stop():
                raise W.Stopped
            limits.breathe(stop)                       # slower while the computer is past 85% busy
            t = time.perf_counter()
            tool.run(each)
            t = time.perf_counter() - t
            full = not card or N <= 1e6 or i == 0 or (i // each) % 20 == 0 or i + each >= most[k]
            if full:
                U = tool.read()
                state, sample = U, probe
            else:
                state, sample = tool.read_at(indices), sample_probe
            if not card or N > 1e6:
                _speed[0 if card else 1] = .7 * _speed[0 if card else 1] + .3 * N * each * 3 / t
            if not sane(state, mach):
                raise ValueError(UNSETTLED)
            cp, flow = _surface(state, sample, on, len(c), mach)
            if k == len(levels) - 1:
                recent = (recent + [(cp, flow)])[-KEEP:]
            P = -(cp * counted / body.area) @ n
            history.append(ax @ P)
            if not np.isfinite(history[-1]).all() or np.abs(history[-1]).max() > MOST_FORCE:
                raise ValueError(UNSETTLED)
            checks += 1
            if progress:
                progress(min((work[:k].sum() + want * (i + each)) / work.sum(), 1),
                         dict(level=k + 1, levels=len(levels), lift=float(history[-1][2]), drag=float(history[-1][0]), cells=N))
            last = np.array(history[-8:])[:, [0, 2]]
            if len(history) > (20 if k == len(levels) - 1 else 10) and np.ptp(last, axis=0).max() < (4e-4 if k == len(levels) - 1 else 1e-3) * max(1, abs(history[-1][2])):
                break
        if card and N > 1e6 and not full:
            U = tool.read()
            if not sane(U, mach):
                raise ValueError(UNSETTLED)
        old = (box, U)
    note = list(x for x in body.note if "trailing" not in x)
    if np.ptp(last, axis=0).max() > .01 * max(abs(history[-1][2]), .1):
        # unsteady air, such as the wake shed by a blunt body or a jet across the stream: report the mean over the last checks
        # only the later half of the last level counts, and only if it swings about a level rather than still drifting there
        recent = recent[-max(1, min(len(recent), len(history) // 2)):]
        h = np.array(history[-len(recent):])[:, [0, 2]]
        m = len(h) // 2
        drift = np.abs(h[m:].mean(0) - h[:m].mean(0)) if m else np.full(2, np.inf)
        if (drift <= .5 * np.ptp(h, axis=0) + 1e-12).all():
            cp, flow = (np.mean([r[i] for r in recent], axis=0) for i in (0, 1))
            swing = np.ptp(h, axis=0) / 2
            note.append(f"The air never settled: it keeps moving, as in the wake shed by a blunt body or a jet across the stream. The forces are "
                        f"the mean over the last {len(recent) * each} steps; over them lift swung by ±{swing[1]:.3f} and drag by ±{swing[0]:.3f}")
        else:
            note.append("The air was still changing when the steps ran out: the forces are from the last step. Try Fine, or fewer cells")
    fr, _, _ = W.extra_drag(body, alpha, beta, mach, re, cp)
    fr *= (a / np.maximum(W.geometry(body.V, body.F)[2], 1e-300))[:, None]
    f = fr - (cp * counted / body.area)[:, None] * n             # the force on a lid comes from the duct
    F, M = f.sum(0), np.cross(c - body.centre, f).sum(0) / body.chord
    parts = dict(lift=0.0, friction=float(fr.sum(0) @ ax[0]), blunt=0.0, shock=0.0, pressure=float(ax[0] @ f.sum(0) - fr.sum(0) @ ax[0]))
    if half:
        F, M = F * [1, 0, 1], M * [0, 1, 0]
        cp, flow = _both_sides(c, n, a, y0, cp, flow)
    if body.duct:
        F, M = F + body.duct[0], M + body.duct[1]
        parts["duct"] = float(body.duct[0] @ ax[0])
        cp = np.where(shut, body.lid_cp, cp)
    r = W.finish(body, alpha, beta, mach, cp, flow, F, M, parts, 0.0, "Detailed", note)
    r.history = np.array(history)
    r.checks = checks                                            # checks of 50 steps on every level, weighted by nothing
    r.state = (box, U, ax)
    return r, Field(box, primitive(U).astype(np.float32), mach, half, y0)


def _carry(box, U, new):
    """Start finer cells from the air found with coarser ones."""
    A = U.reshape(5, *box.shape[::-1])
    for d, (a, b) in enumerate(zip(box.c, new.c)):
        if len(a) == 1:
            A = np.repeat(A, len(b), 3 - d)
            continue
        i = np.clip(np.searchsorted(a, b) - 1, 0, len(a) - 2)
        t = np.clip((b - a[i]) / (a[i + 1] - a[i]), 0, 1).reshape([-1 if k == 3 - d else 1 for k in range(4)])
        A = np.take(A, i, 3 - d) * (1 - t) + np.take(A, i + 1, 3 - d) * t
    return A.reshape(5, -1).astype(np.float32)


def _surface(U, probe, on, m, mach):
    """Pressure coefficient and velocity at each face, carried to the surface from two points above it."""
    got = [np.einsum("cik,ik->ci", primitive(U[:, idx.ravel()]).reshape(5, *idx.shape), w) for idx, w, _ in probe]
    (a, b), (pa, pb) = got, [x[2] for x in probe]
    p = np.where(pb, a[4], a[4] + np.clip(.6 * (a[4] - b[4]), -.15 * a[4], .15 * a[4]))
    p = np.where(pa, np.where(pb, 1 / G, b[4]), p)
    cp, flow = np.zeros(m), np.zeros((m, 3))
    cp[on] = (p * G - 1) / (G / 2 * mach ** 2)
    flow[on] = a[1:4].T / mach
    return cp, flow


def _both_sides(c, n, a, y0, cp, flow):
    """Copy the calculated side of a symmetric model to the other side."""
    from scipy.spatial import cKDTree
    right, flip = c[:, 1] >= y0, np.array([1, -1, 1])
    k, j = np.flatnonzero(~right), np.flatnonzero(right)
    if not len(k):
        return cp, flow
    s = 2 * np.sqrt(a[right].mean())
    near = j[cKDTree(np.c_[c[j], n[j] * s]).query(np.c_[c[k] * flip + [0, 2 * y0, 0], n[k] * flip * s])[1]]
    cp, flow = cp.copy(), flow.copy()
    cp[k], flow[k] = cp[near], flow[near] * flip
    return cp, flow


def save_npz(path, body, result, fld):
    """One compact file with the air around the model and on its skin, for drawing elsewhere (ROADMAP §15).

    Volume, on the cells' middles (x, y, z, each a 1-D array; values shaped (nz, ny, nx)): density over the wind's,
    velocity over the wind speed, pressure coefficient, Mach number, and whether each cell is inside the model. A half box
    (a model mirrored about y0) is stored as solved, with half=True. Surface, per face: the corners and faces, the pressure
    coefficient, the air velocity over the wind speed, face areas and outward normals. Forces: the totals over dynamic
    pressure and area, body axes, with lift, drag and pitch. The solver gives no turbulence, so none is stored."""
    box, q = fld.box, fld.q
    nx, ny, nz = box.shape
    rho, vel, p = q[0], q[1:4] / fld.mach, q[4]
    cp = (p * G - 1) / (G / 2 * fld.mach ** 2)
    a = np.sqrt(np.maximum(G * p / np.maximum(rho, 1e-12), 1e-12))
    mach = np.linalg.norm(q[1:4], axis=0) / a
    c, n, area = W.geometry(body.V, body.F)
    shaped = lambda v: np.asarray(v, np.float32).reshape(nz, ny, nx)     # noqa: E731
    np.savez_compressed(
        path, version=1, x=box.c[0], y=box.c[1], z=box.c[2], half=fld.half, y0=fld.y0, mach_free=fld.mach,
        density=shaped(rho), velocity=np.stack([shaped(v) for v in vel]), cp=shaped(cp), mach=shaped(mach),
        inside=(box.link == -2).reshape(nz, ny, nx),
        surface_points=body.V.astype(np.float32), surface_faces=body.F.astype(np.int32), surface_cp=np.asarray(result.cp, np.float32),
        surface_flow=np.asarray(result.flow, np.float32), surface_area=area.astype(np.float32), surface_normal=n.astype(np.float32),
        force=np.asarray(result.force, float), moment=np.asarray(result.moment, float),
        lift=result.lift, drag=result.drag, pitch=result.pitch, alpha=result.alpha, beta=result.beta)


def load_npz(path):
    """What save_npz wrote, as a dict of arrays."""
    with np.load(path) as f:
        out = {k: f[k] for k in f.files}
    if int(out.get("version", 0)) != 1:
        raise ValueError(f"{path} is not an airflow file this program wrote")
    return out
