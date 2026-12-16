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
CREVICE = -.1                             # walls of one cell whose outward directions have a smaller cosine than this face each other
CORNER = .3                               # the same for a cell with three walls
GAP = .20                                 # share of the body's length: gaps up to this wide count as closed (user, 2026-12-15: 18 to 20%)
PILLAR = .10                              # the same: thickest part between two gaps in line that still makes them a row
FLAT = 1.5                                # gap over depth up to which the wind passes over a gap as over a flat wall (our choice)
BRIDGED = 8.0                             # and from which it reaches the floor, so the gap is solved as open air: NASA, see PROGRAM_NOTES
SLIM = .03                                # front-facing area over length squared, up to which CELLS is enough: about a fighter
MOST_MORE = 4.0                           # times more cells than CELLS at most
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
/* Pressure coefficient and velocity over the wind's at each face, as _surface: s holds 16 cells and 16 weights a face, for the
   point near it and the one farther out; poor: bit 0 no air at the near one, bit 1 at the far one. */
typedef struct { int i[16]; float w[16]; } Probe;
__kernel void surface(__global const float *U, int N, __global const Probe *s, __global const uchar *poor, float mach, __global float *cp, __global float *v) {
    int f = get_global_id(0);
    float p[2] = {0, 0}, u[3] = {0, 0, 0};
    for (int k = 0; k < 16; k++) {
        float w = s[f].w[k];
        if (w == 0) continue;
        Q q = raw(U, N, s[f].i[k]);
        p[k / 8] += w * q.p;
        if (k < 8) { u[0] += w * q.u; u[1] += w * q.v; u[2] += w * q.w; }
    }
    int no = poor[f];
    float r = no & 2 ? p[0] : p[0] + clamp(.6f * (p[0] - p[1]), -.15f * p[0], .15f * p[0]);
    if (no & 1) r = no & 2 ? 1 / G : p[1];
    cp[f] = (r * G - 1) / (G / 2 * mach * mach);
    for (int k = 0; k < 3; k++) v[3 * f + k] = u[k] / mach;
}
/* sets bad where the air in a cell is no longer physical, as sane() */
__kernel void check(__global const float *U, int N, float fastest, float4 ends, __global int *bad) {
    int i = get_global_id(0);
    float r = U[i], a = U[N + i] / r, b = U[2 * N + i] / r, c = U[3 * N + i] / r, s = a * a + b * b + c * c;
    float p = (G - 1) * (U[4 * N + i] - .5f * r * s);
    if (!(r > ends.x && r < ends.y && p > ends.z / G && p < ends.w / G && s < fastest * fastest)) *bad = 1;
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


def _spread(work, *args):
    """[work(*a) for a in zip(*args)], each in a thread of its own: numpy lets the others run during its long loops."""
    from concurrent.futures import ThreadPoolExecutor
    args = list(zip(*args))
    with ThreadPoolExecutor(min(len(args), limits.max_workers())) as pool:
        return list(pool.map(lambda a: work(*a), args))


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
    (i, j, at, f), (a, b, at2, f2) = _spread(lambda side: _hits(V, F, c, axis, side), (1, -1))
    m = n[f].copy()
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
    closed: np.ndarray = None          # per cell: air in a gap treated as closed (_close); the model itself is not changed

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


def _weights(c, solid, X, at, n, y0, half, own=None, part=50_000):
    """The same, using only cells in the air on the point's side of the surface. The third result marks points without any."""
    if len(X) > part:                                            # spread over the cores
        cut = [slice(i, i + part) for i in range(0, len(X), part)]
        got = _spread(lambda k: _weights(c, solid, X[k], at[k], n[k], y0, half, None if own is None else own[k], part), cut)
        return tuple(np.concatenate(x) for x in zip(*got))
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


_WALLS = np.array([bin(k).count("1") for k in range(64)], np.uint8)                       # how many of the six sides have a wall
_PAIRS = np.array([sum((k >> 2 * a) & 3 == 3 for a in range(3)) for k in range(64)], np.uint8)   # along how many axes both sides have


def _sides(solid, found, dims, stride):
    """Bits for the sides of each cell that have a wall: 1 and 2 for x-, x+, 4 and 8 for y, 16 and 32 for z."""
    wall = np.zeros(len(solid), np.uint8)
    for axis, left, _, m, _ in found:
        right, way = left + stride[axis], m[:, axis]
        real = np.abs(way) > np.where(solid[left] | solid[right], 1e-6, .1)                     # as in make_box
        np.bitwise_or.at(wall, left[real & (way < 0)], np.uint8(2 << 2 * axis))
        np.bitwise_or.at(wall, right[real & (way >= 0)], np.uint8(1 << 2 * axis))
    s3, w3 = solid.reshape(dims[::-1]), wall.reshape(dims[::-1])
    for axis in range(3):
        a, w = np.moveaxis(s3, 2 - axis, 0), np.moveaxis(w3, 2 - axis, 0)
        w[:-1][a[1:]] |= np.uint8(2 << 2 * axis)
        w[1:][a[:-1]] |= np.uint8(1 << 2 * axis)
    return wall


def _rows(x, line, ahead, behind, pillar):
    """For cells that each have a wall ahead and one behind: the length along the body of the part beside their gap, where that
    gap is in a row: two or more in line with no more than pillar between them. inf for the others. The cells are in order
    along x within each line."""
    if not len(x):
        return np.zeros(0, np.float32)
    new = np.r_[True, (np.diff(line) != 0) | (np.diff(x) != 1) | (np.diff(behind) != 0)]
    run, at = np.cumsum(new) - 1, np.flatnonzero(new)
    part = behind[at][1:] - ahead[at][:-1]
    part = np.where((np.diff(line[at]) == 0) & (part <= pillar), part, np.inf)
    return np.minimum(np.r_[part, np.inf], np.r_[np.inf, part])[run].astype(np.float32)


def _open_part(shut, wall, edges, ahead, behind, wide, part):
    """The part of the closed gaps that the wind does dip into, so that they act as a flat wall or a row of undulations.
    Compared are a gap's width along the body and its depth from the mouth, sideways and in height. Up to FLAT times as
    wide as deep it is level with its mouth. Wider gaps get a smooth dip that reaches the floor at BRIDGED, and beyond that the
    gap is open air. A gap open on both sides, as between pillars joining two hulls, is as deep as half its thickness.
    Such a gap is never closed between a wing and a tail, or other parts longer along the body than they are thick (part: from
    _rows), nor as a single hole that is wider than it is thick (user, 2026-12-15).
    Behind a lone step the air slopes down to the floor in the same way. A hole that opens only fore or aft stays closed."""
    at = np.stack(np.nonzero(shut))                                # z, y, x of each cell
    front, back = ahead[shut], behind[shut]
    mid = ((edges[0][1:] + edges[0][:-1]) / 2 - edges[0][0])[at[2]]
    both = front - back <= wide
    gap = np.where(both, front - back, 2 * np.minimum(front - mid, mid - back))
    dip = np.where(both, np.sin(np.pi * np.clip((mid - back) / np.where(both, gap, 1), 0, 1)) ** 2, 1)
    opened, dims, part = np.zeros(len(gap), bool), shut.shape, part[shut]
    for axis in (1, 2):
        k, e = 2 - axis, edges[axis]
        order = np.lexsort((at[k], at[2], at[1 - k]))
        z, y, x = at[:, order]
        i, bits = at[k][order], wall[z, y, x]
        low, high = (bits & (1 << 2 * axis)) > 0, (bits & (2 << 2 * axis)) > 0
        new = np.r_[True, (np.diff(x) != 0) | (np.diff(at[1 - k][order]) != 0) | (np.diff(i) != 1) | high[:-1] | low[1:]]
        run, first = np.cumsum(new) - 1, np.flatnonzero(new)
        last = np.r_[first[1:], len(i)] - 1
        bottom, top = e[i[first]], e[i[last] + 1]
        mouth_low, mouth_high = ~low[first] & (i[first] > 0), ~high[last] & (i[last] < dims[k] - 1)      # the box's side is a mirror
        through = mouth_low & mouth_high
        deep = (top - bottom) / np.where(through, 2, 1)
        long = np.zeros(len(first))                               # the part beside the gap, or for a lone gap the gap itself
        np.maximum.at(long, run, np.where(np.isfinite(part[order]), part[order], gap[order]))
        plates = through & (long > top - bottom)
        m = (e[i] + e[i + 1]) / 2
        below = np.minimum(np.where(mouth_low[run], m - bottom[run], np.inf), np.where(mouth_high[run], top[run] - m, np.inf))
        g, deep = gap[order], deep[run]
        sunk = (g - FLAT * deep) / (BRIDGED - FLAT) * dip[order]
        opened[order] |= np.isfinite(below) & ((g > BRIDGED * deep) | (below < sunk) | plates[run])
    out = np.zeros(dims, bool)
    out[shut] = opened
    return out


def _pockets(solid, wall, edges, dims, size, blown):
    """Air in gaps treated as closed, whatever the size of the cells, for a body of this size (length):
    - walls within GAP / 2 (or facing each other across at most GAP) on four sides or more, one of them fore or aft;
    - rows of gaps along the body, as between closely spaced pillars on its side or between two hulls (_rows);
    - air sealed inside the body at any size.
    Wide, shallow gaps are closed only in part (_open_part). Air between tail fins, under a wing, between a wing and the
    tail or in a tube open at both ends has too few such walls and stays.
    blown: cells beside a wall that air is blown or drawn through; their pocket is a nozzle and stays too."""
    from scipy.ndimage import label
    reach = GAP / 2 * size
    w3, near = wall.reshape(dims[::-1]), np.zeros(dims[::-1], np.uint8)
    for axis in (2, 1, 0):                                         # x last: its distances are used below
        w, out, e = np.moveaxis(w3, 2 - axis, 0), np.moveaxis(near, 2 - axis, 0), edges[axis] - edges[axis][0]
        e = e.reshape(-1, 1, 1).astype(np.float32)
        mid = (e[1:] + e[:-1]) / 2
        ahead = np.minimum.accumulate(np.where(w & (2 << 2 * axis), e[1:], np.float32(np.inf))[::-1], 0)[::-1]
        behind = np.maximum.accumulate(np.where(w & (1 << 2 * axis), e[:-1], np.float32(-np.inf)), 0)
        narrow = ahead - behind <= 2 * reach                      # both walls count, also for a cell near one of them
        out[narrow | (ahead - mid <= reach)] |= np.uint8(2 << 2 * axis)
        out[narrow | (mid - behind <= reach)] |= np.uint8(1 << 2 * axis)
    s3 = solid.reshape(dims[::-1])
    shut = ~s3 & (_WALLS[near] >= 4) & ((near & 3) > 0)
    ahead, behind, narrow = (np.moveaxis(a, 0, 2) for a in (ahead, behind, narrow))
    z, y, x = np.nonzero(narrow & ~s3)
    part = np.full(s3.shape, np.inf, np.float32)
    part[z, y, x] = _rows(x, z * dims[1] + y, ahead[z, y, x], behind[z, y, x], PILLAR * size)
    shut |= np.isfinite(part)
    if shut.any():
        shut &= ~_open_part(shut, w3, edges, ahead, behind, 2 * reach, part)
    if len(blown):
        name, count = label(shut)
        keep = np.zeros(count + 1, bool)
        keep[name.reshape(-1)[blown]] = True
        keep[0] = False
        shut &= ~keep[name]
    name, count = label(~(s3 | shut))
    outer = np.zeros(count + 1, bool)
    for side in (name[0], name[-1], name[:, :, 0], name[:, :, -1]):                             # the tunnel's air reaches these
        outer[side.ravel()] = True
    sealed = ~outer
    sealed[0] = False
    if len(blown):
        sealed[name.reshape(-1)[blown]] = False
    return (shut | sealed[name]).reshape(-1)


def _close(solid, found, dims, stride, edges, size, blow):
    """The cells the wind cannot enter: those inside the body, and closed gaps. The model itself is not changed. Closed gaps are those
    small for the body and rows of them (_pockets), and those too small for these cells, which are shut in on four sides or more, or between two walls, as in a gap one cell wide. Real air in
    them turns in small eddies, and the stream passes over their mouths (user, 2026-12-15). Solved as cells, that air has no
    neighbours to move with, and their walls mirror each other's images, so density and pressure there grew until the whole
    run blew up. The Reclaimer, whose hull is full of gaps, failed so at every count from 2.5 to 32 million cells
    (2026-12-15). With the cells' size alone as the limit, finer cells only found more such gaps.
    Filling one can shut in the next, so the second rule is repeated until none is left."""
    wall = _sides(solid, found, dims, stride)
    blown = np.unique(np.concatenate([np.r_[left[b], left[b] + stride[axis]] for axis, left, _, _, f in found for b in [blow[f] != 0]]))
    solid = solid | _pockets(solid, wall, edges, dims, size, blown[~solid[blown]])
    while True:
        wall = _sides(solid, found, dims, stride)
        shut = ~solid & ((_WALLS[wall] >= 4) | (_PAIRS[wall] >= 1))
        if not shut.any():
            return solid
        solid |= shut


def make_box(body, cells, mach, half=False, slab=None, leave=None, firm=None):
    """The cells round a body. leave: cells to leave out, as if they were closed gaps; firm: cells
    whose walls are to stand square, so that nothing passes through them (both from _rescue)."""
    edges = lines(body, cells, mach, half, slab)
    c = tuple((e[1:] + e[:-1]) / 2 for e in edges)
    nx, ny, nz = dims = [len(a) for a in c]
    V, F = body.V, body.F
    _, n, _ = W.geometry(V, F)
    N, stride = nx * ny * nz, (1, nx, nx * ny)
    box = Box(edges, c, None, None, None, None, None, half, slab is not None)
    vote, found = np.zeros(N, np.int8), []
    walls = _spread(lambda axis: _walls(V, F, n, c, axis), range(3))
    for axis in range(3):
        u, v = [k for k in range(3) if k != axis]
        i, j, at, m, f = walls[axis]
        k = np.searchsorted(c[axis], at)                          # first middle beyond the crossing
        turn = np.zeros((dims[axis] + 1, dims[u] * dims[v]), np.int16)
        np.add.at(turn, (k, i + j * dims[u]), np.where(m[:, axis] < 0, 1, -1).astype(np.int16))
        inside = (np.cumsum(turn, 0)[:-1] > 0).reshape(dims[axis], dims[v], dims[u])
        vote += np.moveaxis(inside, (0, 1, 2), (2 - axis, 2 - v, 2 - u)).reshape(-1).astype(np.int8)
        ok = (k > 0) & (k < dims[axis])
        found.append((axis, (i * stride[u] + j * stride[v])[ok] + (k[ok] - 1) * stride[axis], at[ok], m[ok], f[ok]))
    inner = vote >= 2
    blow = np.zeros(len(F)) if getattr(body, "blow", None) is None else np.asarray(body.blow, float)
    solid = _close(inner, found, dims, stride, edges, np.ptp(V, axis=0).max(), blow)
    if leave is not None:
        solid[leave] = True
    box.closed = solid & ~inner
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
    box.idx, box.w, own = _weights(c, solid, image, p, m, body.centre[1], half, g.astype(np.int32))
    box.n = m.astype(np.float32)
    box.vn = np.where(fc >= 0, blow[np.maximum(fc, 0)] * mach, 0).astype(np.float32)
    jet = np.zeros((len(F), 3)) if getattr(body, "jet", None) is None else np.asarray(body.jet, float)
    box.vt = (np.where((fc >= 0)[:, None], jet[np.maximum(fc, 0)], 0) * mach).astype(np.float32)
    box.link = np.full(N, -1, np.int32)
    box.link[solid] = -2
    u, inv = np.unique(g, return_inverse=True)
    box.link[u] = np.arange(len(u))
    box.six = np.full((len(u), 6), -1, np.int32)
    box.six[inv, d] = np.arange(len(g))
    # In a crevice, where a cell has walls leaning toward each other, a slanted wall's image lets a little air through the side
    # of the cell, and with no way out it piles up until the run fails. Walls there stand square to the link, with the cell's own
    # air as their image, which lets exactly nothing through. Beside a closed gap the same goes for every wall whose image is
    # the cell's own air already. Nowhere else: smooth wings have such walls and cells with three walls too, and squaring
    # those took the ONERA M6 wing's lift from .26 to .07. Air blown out of a passage keeps its wall.
    has = box.six >= 0
    tight = np.zeros(len(u), bool)
    lean = np.where(has[..., None], box.n[np.maximum(box.six, 0)], 0)
    for a in range(5):
        for b in range(a + 1, 6):
            tight |= has[:, a] & has[:, b] & ((lean[:, a] * lean[:, b]).sum(1) < np.where(has.sum(1) >= 3, CORNER, CREVICE))
    beside = np.zeros(N, bool)
    if box.closed.any():
        from scipy.ndimage import binary_dilation
        beside = binary_dilation(box.closed.reshape(nz, ny, nx), np.ones((3, 3, 3), bool), iterations=2).reshape(-1)
    if firm is not None:
        tight |= np.isin(u, firm)
    k = np.flatnonzero((tight[inv] | (own & beside[g])) & (box.vn <= 0))
    square = np.zeros((len(k), 3), np.float32)
    square[np.arange(len(k)), d[k] // 2] = np.where(d[k] % 2, -1, 1)
    box.n[k] = square
    box.idx[k], box.w[k] = g[k, None], 0
    box.w[k, 0] = 1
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
        self._surface, self._check = cl.Kernel(prog, "surface"), cl.Kernel(prog, "check")
        self.bad = cl.Buffer(ctx, mf.READ_WRITE | mf.COPY_HOST_PTR, hostbuf=np.zeros(1, np.int32))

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

    def sane(self, mach):
        """As sane(), on the card, over every cell."""
        none, got = np.zeros(1, np.int32), np.empty(1, np.int32)
        self.cl.enqueue_copy(self.queue, self.bad, none)
        self._check(self.queue, (self.N,), None, self.U[0], np.int32(self.N), np.float32(max(10 * mach, 5.0)), np.array(ends(mach), np.float32), self.bad)
        self.cl.enqueue_copy(self.queue, got, self.bad)
        return not got[0]

    def watch(self, probe):
        """Send the points above the faces to the card once; surface() then reads them after each burst of steps."""
        mf = self.cl.mem_flags
        self.faces = len(probe[0][0])
        s = np.zeros(self.faces, np.dtype([("i", "16i4"), ("w", "16f4")]))
        s["i"], s["w"] = np.concatenate([x[0] for x in probe], 1), np.concatenate([x[1] for x in probe], 1)
        poor = (probe[0][2] * 1 + probe[1][2] * 2).astype(np.uint8)
        self.probe = [self.cl.Buffer(self.ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=x) for x in (s, poor)]
        self.out = [self.cl.Buffer(self.ctx, mf.READ_WRITE, 4 * k * self.faces) for k in (1, 3)]

    def surface(self, mach, speeds=True):
        """(pressure coefficient, velocity) at the watched faces, the velocity None unless asked for."""
        self._surface(self.queue, (self.faces,), None, self.U[0], np.int32(self.N), *self.probe, np.float32(mach), *self.out)
        cp, v = np.empty(self.faces, np.float32), np.empty((self.faces, 3), np.float32) if speeds else None
        self.cl.enqueue_copy(self.queue, cp, self.out[0])
        if speeds:
            self.cl.enqueue_copy(self.queue, v, self.out[1])
        return cp, v


UNSETTLED = "The airflow did not settle. Try more cells, or a smaller angle"
MOST_FORCE = 100.0                        # no body reaches a lift or drag coefficient near this; past it the run has blown up


def ends(mach):
    """(least and most density, least and most pressure) over the free stream's that air in a working run stays within. Below the
    speed of sound, air brought to rest has at most 1.6 times the density and 1.9 times the pressure, so a cell past these
    is spiralling; caught so early, it is one or a few cells (_rescue). Faster air meets shocks and near-empty wakes."""
    return (.05, 3.0, .02, 5.0) if mach < 1 else (1e-3, 1e3, 1e-3, 1e3)


def wrong(U, mach):
    """Per cell: whether its air is no longer physical: not finite, density or pressure outside ends(), or faster than ten
    times the free stream and five times the speed of sound (units: free-stream density and speed of sound). A run can blow
    up to huge but finite numbers (the user's Reclaimer, 2026-12-14: a lift coefficient near 1e21 was shown as a result),
    which a finite test alone lets through."""
    U = np.asarray(U, np.float64).reshape(5, -1)
    low, high, thin, thick = ends(mach)
    with np.errstate(all="ignore"):
        v = U[1:4] / U[0]
        s2 = (v ** 2).sum(0)
        p = (G - 1) * (U[4] - .5 * U[0] * s2) * G
        return ~(np.isfinite(U).all(0) & (U[0] > low) & (U[0] < high) & (p > thin) & (p < thick) & (s2 < max(10 * mach, 5.0) ** 2))


def sane(U, mach):
    """Whether the air in every cell is still physical."""
    return not wrong(U, mach).any()


MOST_LEFT_OUT = .002                      # share of the cells beside the body that may be left out before the run is given up
RESCUES = 12                              # ... and times it is tried on one grid
HEAL = 3                                  # cells round a spiralling one whose air is taken from healthy air as well


def _rescue(box, U, mach, gone, firm):
    """Save a run in which the air of a few cells beside the body spirals (user, 2026-12-15). The cells round them get the air
    of the nearest healthy ones. The first time, a cell's walls are made square, so that nothing passes through them: that
    changes nothing on a ball (34 cells across: drag the same within .001). Only a cell that spirals again is left out, and the
    wind passes over it: on the side of that ball one such cell is a bump that takes the drag from 0 to .16.
    gone, firm: the cells left out and squared before. Returns (gone, firm, air), or None where this cannot help: too many."""
    from scipy.ndimage import binary_dilation, distance_transform_edt
    dims = box.shape[::-1]
    air, wall = box.link != -2, box.link >= 0
    bad = wrong(U, mach) & air
    ill = np.flatnonzero(bad & wall)
    if not len(ill):                                             # they all lie off the wall: the wall cells beside them feed them
        ill = np.flatnonzero(binary_dilation(bad.reshape(dims), np.ones((3, 3, 3), bool)).reshape(-1) & wall)
    again = np.isin(ill, firm)
    gone, firm = np.union1d(gone, ill[again]).astype(np.int64), np.union1d(firm, ill[~again]).astype(np.int64)
    if not len(ill) or len(gone) > max(8, MOST_LEFT_OUT * wall.sum()) or len(firm) > max(40, 10 * MOST_LEFT_OUT * wall.sum()):
        return None
    ill = binary_dilation(bad.reshape(dims), np.ones((3, 3, 3), bool), iterations=HEAL)
    near = distance_transform_edt(ill | ~air.reshape(dims), return_distances=False, return_indices=True)
    source = np.ravel_multi_index(tuple(near), dims).reshape(-1)
    ill = ill.reshape(-1)
    U = np.array(U, np.float32)
    U[:, ill] = U[:, source[ill]]
    return gone, firm, U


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

    def sane(self, mach):
        return sane(self.U, mach)

    def watch(self, probe):
        self.probe = probe

    def surface(self, mach, speeds=True):
        return _surface(self.U, self.probe, mach)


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

    def _beside(self, X):
        """(share of air around each point, way out of the body there, size of the cell)."""
        X = np.array(X, float).reshape(-1, 3)
        flip = self.half & (X[:, 1] < self.y0)
        X[:, 1] = np.where(flip, 2 * self.y0 - X[:, 1], X[:, 1])
        idx, w = _around(self.box.c, X)
        air = self.box.link[idx] != -2
        at = self.box.middle(idx.ravel()).reshape(*idx.shape, 3)
        n = (np.where(air, 1.0, -1.0)[..., None] * (at - at.mean(1, keepdims=True))).sum(1)
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        n[:, 1] = np.where(flip, -n[:, 1], n[:, 1])
        return (w * air).sum(1), n, np.ptp(at, axis=1).min(1)

    def slide(self, P, h, parts=4):
        """Carry points a step of length h along the skin, for air whose straight step would end inside the body or a closed
        gap: in short parts, without the share of its motion into the wall, and lifted back into the air where the wall
        curves toward it. Returns (points, whether each got on)."""
        P, live = np.array(P, float).reshape(-1, 3), np.ones(len(P), bool)
        begin = P.copy()
        _, n, _ = self._beside(P)
        for _ in range(parts):
            v = self.at(P)[0]
            v = v - np.minimum((v * n).sum(1), 0)[:, None] * n
            s = np.linalg.norm(v, axis=1)
            live &= s > .01
            Q = P + h / parts * v / np.maximum(s, 1e-9)[:, None]
            for _ in range(6):
                share, out, cell = self._beside(Q)
                low = share < .5
                if not low.any():
                    break
                n = np.where((low & (np.linalg.norm(out, axis=1) > .5))[:, None], out, n)      # deep inside: the last way out known
                Q = np.where(low[:, None], Q + .5 * cell[:, None] * n, Q)
            live &= self._beside(Q)[0] >= .5
            P = np.where(live[:, None], Q, P)
        return P, live & (np.linalg.norm(P - begin, axis=1) > .1 * h)             # not back and forth on one spot


def symmetric(body):
    """Whether left and right are the same, judged by distances between the surface and its mirror image."""
    from scipy.spatial import cKDTree
    c, n, a = W.geometry(body.V, body.F)
    m = c * [1, -1, 1] + [0, 2 * body.centre[1], 0]
    d = cKDTree(c).query(m, k=min(8, len(c)), workers=limits.max_workers())[1]
    off = np.abs(((m[:, None] - c[d]) * n[d]).sum(-1)).min(1)
    return bool((off * a).sum() / a.sum() < 1e-3 * np.ptp(body.V, axis=0).max())


def front_area(body, n=600):
    """Area the body covers seen from straight ahead, m2, counted on n x n lines along x."""
    lo, hi = body.V.min(0), body.V.max(0)
    c = [None] + [lo[k] + (np.arange(n) + .5) * (hi[k] - lo[k]) / n for k in (1, 2)]
    i, j, _, _ = _hits(body.V, body.F, c, 0)
    return len(np.unique(i * n + j)) / n ** 2 * float((hi - lo)[1] * (hi - lo)[2])


def cells_for(body, detail, card=True, memory=None):
    """Number of cells for a body (user, 2026-12-15): more for one with a large front-facing area. The grid scales with the
    body, so a ship and its scale model are the same problem, and the area counts as a share of the length squared. At most
    MOST_MORE times as many and what fits on the card; on the processor, which is far slower, never more than usual.
    memory: bytes on the card, None to ask it."""
    if not card:
        return CELLS[detail] / SLOW
    more = float(np.clip(front_area(body) / np.ptp(body.V, axis=0).max() ** 2 / SLIM, 1, MOST_MORE))
    if memory is None:
        from . import gpu
        d = gpu.device()
        memory = d.global_mem_size if d is not None else 0
    fits = .8 * limits.VRAM_MAX_SHARE * memory / BYTES if memory else np.inf       # .8: the grid comes out a little over the number asked for
    return max(CELLS[detail], min(CELLS[detail] * more, fits))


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


_boxes = []                                # (body, what it was made with, box) of the last run: other angles use the same cells


def _box_of(body, *made):
    """make_box, or the same box again for another angle of the same body."""
    for b, was, box in list(_boxes):
        if b is body and was == made:
            return box
    _boxes[:] = [x for x in _boxes if x[0] is body and x[1][1:] == made[1:]][-2:]      # three grids of one body at most
    box = make_box(body, *made)
    _boxes.append((body, made, box))
    return box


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
            box = _box_of(body, want, mach, half, slab)
        except ValueError:                                       # only a starting guess is lost
            if k < len(levels) - 1:
                continue
            raise
        N = int(np.prod(box.shape))
        if old is not None and old[0].shape == box.shape and all(np.array_equal(a, b) for a, b in zip(old[0].c, box.c)):
            U = np.asarray(old[1], np.float32).copy()             # the same cells: start from that air as it is
        else:
            U = np.repeat(start[:, None], N, 1) if old is None else _carry(*old, box)

        def ready(box, U):
            """(solver, faces in gaps and where their pressure comes from, force of a pressure on each face) for these cells."""
            tool = (Card if card else Processor)(box, free, U)
            size = np.stack([np.interp(c[on, i], box.c[i], np.diff(box.edges[i])) for i in range(3)], 1)
            reach = (np.abs(n[on]) * size).sum(1)
            mouth = _mouths(box, c, n, on, reach, y0, half)
            tool.watch([_weights(box.c, box.link == -2, c[on] + s * reach[:, None] * n[on], c[on], n[on], y0, half) for s in (.6, 1.6)])
            into, near = (np.searchsorted(on, x) for x in mouth)
            pull = -(counted[on] / body.area)[:, None] * n[on] @ ax.T     # drag, side force and lift of a pressure coefficient of 1 on each face
            np.add.at(pull, near, pull[into])                            # a pocket has the pressure at its mouth
            pull[into] = 0
            return tool, mouth, pull
        tool, mouth, pull = ready(box, U)
        gone = firm = np.zeros(0, np.int64)                      # cells left out or made firm because their air spiralled
        rescues = 0
        final = k == len(levels) - 1
        each, history = 50, []
        recent = []                                              # the surface at the last checks, for the mean of unsteady air
        i, upto = -each, most[k]
        while i + each < upto:
            i += each
            if stop and stop():
                raise W.Stopped
            limits.breathe(stop)                       # slower while the computer is past 85% busy
            t = time.perf_counter()
            tool.run(each)
            t = time.perf_counter() - t
            if not card or N > 1e6:
                _speed[0 if card else 1] = .7 * _speed[0 if card else 1] + .3 * N * each * 3 / t
            if not tool.sane(mach):
                got = _rescue(box, tool.read(), mach, gone, firm) if rescues < RESCUES else None
                if got is None:
                    raise ValueError(UNSETTLED)
                gone, firm, U = got
                rescues += 1
                tool = None                                      # its card memory goes before the new one is made
                box = make_box(body, want, mach, half, slab, gone, firm)
                tool, mouth, pull = ready(box, U)
                history, recent = [], []
                upto = max(upto, i + each + most[k] // 2)        # time to settle again
                continue
            skin = tool.surface(mach, final)
            if final:
                recent = (recent + [skin])[-KEEP:]
            history.append(skin[0].astype(float) @ pull)
            if not np.isfinite(history[-1]).all() or np.abs(history[-1]).max() > MOST_FORCE:
                raise ValueError(UNSETTLED)
            checks += 1
            if progress:
                progress(min((work[:k].sum() + want * min(i + each, most[k])) / work.sum(), 1),
                         dict(level=k + 1, levels=len(levels), lift=float(history[-1][2]), drag=float(history[-1][0]), cells=N))
            last = np.array(history[-8:])[:, [0, 2]]
            if len(history) > (20 if k == len(levels) - 1 else 10) and np.ptp(last, axis=0).max() < (4e-4 if k == len(levels) - 1 else 1e-3) * max(1, abs(history[-1][2])):
                break
        U = tool.read()
        old = (box, U)

    def whole(cp_on, flow_on):
        """The same at every face, the pockets with the pressure at their mouths and still air."""
        cp, flow = np.zeros(len(c)), np.zeros((len(c), 3))
        cp[on], flow[on] = cp_on, flow_on
        cp[mouth[0]], flow[mouth[0]] = cp[mouth[1]], 0
        return cp, flow
    cp, flow = whole(*skin)
    note = list(x for x in body.note if "trailing" not in x)
    if len(gone):
        note.append(f"{len(gone)} of the cells beside the model were left out, because their air spiralled instead of settling. "
                    "The air passes over them, which can change the forces a little")
    if np.ptp(last, axis=0).max() > .01 * max(abs(history[-1][2]), .1):
        # unsteady air, such as the wake shed by a blunt body or a jet across the stream: report the mean over the last checks
        # only the later half of the last level counts, and only if it swings about a level rather than still drifting there
        recent = recent[-max(1, min(len(recent), len(history) // 2)):]
        h = np.array(history[-len(recent):])[:, [0, 2]]
        m = len(h) // 2
        drift = np.abs(h[m:].mean(0) - h[:m].mean(0)) if m else np.full(2, np.inf)
        if (drift <= .5 * np.ptp(h, axis=0) + 1e-12).all():
            cp, flow = whole(*(np.mean([r[i] for r in recent], axis=0, dtype=float) for i in (0, 1)))
            swing = np.ptp(h, axis=0) / 2
            note.append(f"The air never settled: it keeps moving, as in the wake shed by a blunt body or a jet across the stream. The forces are "
                        f"the mean over the last {len(recent) * each} steps; over them lift swung by ±{swing[1]:.3f} and drag by ±{swing[0]:.3f}")
        else:
            note.append("The air was still changing when the steps ran out: the forces are from the last step. Try Fine, or fewer cells")
    if len(mouth[0]) and a[mouth[0]].sum() > .001 * a.sum():
        note.append(f"Narrow gaps and rows of closely spaced parts hold still air, and the wind passes over them ({a[mouth[0]].sum() / a.sum():.0%} of the surface)")
    fr, _, _ = W.extra_drag(body, alpha, beta, mach, re, cp)
    fr[mouth[0]] = 0                                             # still air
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


def _mouths(box, c, n, on, reach, y0, half):
    """(faces inside closed gaps, the nearest face outside them for each): the still air in a pocket has the pressure of the
    stream passing its mouth."""
    from scipy.spatial import cKDTree
    X = c[on] + .6 * reach[:, None] * n[on]
    if half:
        X[:, 1] = y0 + np.abs(X[:, 1] - y0)
    i, j, k = (np.clip(np.searchsorted(box.edges[a], X[:, a]) - 1, 0, len(box.c[a]) - 1) for a in range(3))
    nx, ny, _ = box.shape
    into = box.closed[(k * ny + j) * nx + i]
    if not into.any() or into.all():
        return np.zeros(0, int), np.zeros(0, int)
    return on[into], on[~into][cKDTree(c[on[~into]]).query(c[on[into]], workers=limits.max_workers())[1]]


def _surface(U, probe, mach):
    """Pressure coefficient and velocity at each watched face, carried to the surface from two points above it."""
    got = [np.einsum("cik,ik->ci", primitive(U[:, idx.ravel()]).reshape(5, *idx.shape), w) for idx, w, _ in probe]
    (a, b), (pa, pb) = got, [x[2] for x in probe]
    p = np.where(pb, a[4], a[4] + np.clip(.6 * (a[4] - b[4]), -.15 * a[4], .15 * a[4]))
    p = np.where(pa, np.where(pb, 1 / G, b[4]), p)
    return (p * G - 1) / (G / 2 * mach ** 2), a[1:4].T / mach


def _both_sides(c, n, a, y0, cp, flow):
    """Copy the calculated side of a symmetric model to the other side."""
    from scipy.spatial import cKDTree
    right, flip = c[:, 1] >= y0, np.array([1, -1, 1])
    k, j = np.flatnonzero(~right), np.flatnonzero(right)
    if not len(k):
        return cp, flow
    s = 2 * np.sqrt(a[right].mean())
    near = j[cKDTree(np.c_[c[j], n[j] * s]).query(np.c_[c[k] * flip + [0, 2 * y0, 0], n[k] * flip * s], workers=limits.max_workers())[1]]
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
