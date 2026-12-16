"""Multiple bounces on the graphics card, through OpenCL so that AMD, Intel and NVIDIA cards all work.

Gives the same sum as rcs._bounce_field, in single precision. Positions are relative to the body and path
lengths to its centre, which keeps the phase error far below a degree.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from .stack import flat_response, sound_response

LEAF, ANGLES = 4, 1024
NOWHERE = 1e18                  # m: where empty boxes of the ray tracer's tree are put

BATCH_BYTES = 256 << 20            # card memory one launch over many receivers writes before it is read back

SOURCE = """
#define LEAF 4
typedef struct { float3 re, im; } cvec;
float2 cmul(float2 a, float2 b) { return (float2)(a.x * b.x - a.y * b.y, a.x * b.y + a.y * b.x); }

// distance along a ray at which it enters a box, or INFINITY when it misses it or enters beyond tb
float enter(float3 o, float3 inv, float3 lo, float3 hi, float tb)
{
    float3 a = (lo - o) * inv, b = (hi - o) * inv, mn = fmin(a, b), mx = fmax(a, b);
    float t0 = fmax(fmax(mn.x, mn.y), fmax(mn.z, 0.0f)), t1 = fmin(fmin(mx.x, mx.y), fmin(mx.z, tb));
    return t0 <= t1 * 1.00001f ? t0 : INFINITY;
}

// nearest face hit, or -1. Boxes form a complete binary tree: the children of i are 2i + 1 and 2i + 2. The nearer child is
// followed first, and boxes entered beyond the nearest hit so far are passed over.
int trace(float3 o, float3 d, __global const float4 *lo, __global const float4 *hi, __global const float4 *tri,
          __global const int *id, int first_leaf, int any)
{
    int stack[40], top = 0, best = -1, i = 0;
    float from[40], tb = INFINITY;
    float3 inv = 1.0f / select(d, (float3)(1e-20f), fabs(d) < 1e-20f);
    if (enter(o, inv, lo[0].xyz, hi[0].xyz, tb) == INFINITY) return -1;
    while (1) {
        if (i < first_leaf) {
            int l = 2 * i + 1, r = l + 1;
            float a = enter(o, inv, lo[l].xyz, hi[l].xyz, tb), b = enter(o, inv, lo[r].xyz, hi[r].xyz, tb);
            if (b < a) { int q = l; l = r; r = q; float z = a; a = b; b = z; }
            if (b < INFINITY) { from[top] = b; stack[top++] = r; }
            if (a < INFINITY) { i = l; continue; }
        } else for (int q = (i - first_leaf) * LEAF; q < (i - first_leaf + 1) * LEAF; q++) {
            if (id[q] < 0) continue;
            float3 p0 = tri[3 * q].xyz, e1 = tri[3 * q + 1].xyz, e2 = tri[3 * q + 2].xyz;
            float3 h = cross(d, e2);
            float det = dot(e1, h);
            if (det == 0.0f) continue;
            float f = 1.0f / det;
            float3 s = o - p0;
            float u = f * dot(s, h);
            float3 g = cross(s, e1);
            float v = f * dot(d, g), t = f * dot(e2, g);
            if (u >= 0 && v >= 0 && u + v <= 1 && t > 0 && t < tb) {
                tb = t;
                best = id[q];
                if (any) return best;
            }
        }
        do {
            if (!top) return best;
            i = stack[--top];
        } while (from[top] > tb * 1.00001f);
    }
}

// skin check (skin.py): whether two triangles cross, by the interval method (Moller 1997); touching within tol and
// lying in one plane are not counted
void span(float p0, float p1, float p2, float d0, float d1, float d2, float *lo, float *hi)
{
    float p[3] = { p0, p1, p2 }, d[3] = { d0, d1, d2 };
    *lo = INFINITY; *hi = -INFINITY;
    for (int u = 0; u < 3; u++) {
        int v = (u + 1) % 3;
        if (d[u] * d[v] < 0) {
            float t = p[u] + (p[v] - p[u]) * d[u] / (d[u] - d[v]);
            *lo = fmin(*lo, t); *hi = fmax(*hi, t);
        }
        if (d[u] == 0) { *lo = fmin(*lo, p[u]); *hi = fmax(*hi, p[u]); }
    }
}

float cut(float x, float tol) { return fabs(x) < tol ? 0.0f : x; }

int tri_cross(float3 a0, float3 a1, float3 a2, float3 b0, float3 b1, float3 b2, float tol)
{
    float3 n1 = cross(a1 - a0, a2 - a0), n2 = cross(b1 - b0, b2 - b0);
    float l1 = length(n1), l2 = length(n2);
    if (l1 == 0 || l2 == 0) return 0;
    n1 /= l1; n2 /= l2;
    float da0 = cut(dot(a0 - b0, n2), tol), da1 = cut(dot(a1 - b0, n2), tol), da2 = cut(dot(a2 - b0, n2), tol);
    float db0 = cut(dot(b0 - a0, n1), tol), db1 = cut(dot(b1 - a0, n1), tol), db2 = cut(dot(b2 - a0, n1), tol);
    if (!((da0 > 0 || da1 > 0 || da2 > 0) && (da0 < 0 || da1 < 0 || da2 < 0))) return 0;
    if (!((db0 > 0 || db1 > 0 || db2 > 0) && (db0 < 0 || db1 < 0 || db2 < 0))) return 0;
    float3 D = fabs(cross(n1, n2));
    int ax = D.x >= D.y && D.x >= D.z ? 0 : D.y >= D.z ? 1 : 2;
    float alo, ahi, blo, bhi;
    #define AT(v) (ax == 0 ? (v).x : ax == 1 ? (v).y : (v).z)
    span(AT(a0), AT(a1), AT(a2), da0, da1, da2, &alo, &ahi);
    span(AT(b0), AT(b1), AT(b2), db0, db1, db2, &blo, &bhi);
    #undef AT
    return alo < bhi - tol && blo < ahi - tol;
}

// 1 for each face that crosses another face sharing no corner with it. P: corners, F: corner numbers
__kernel void crossing(__global const float4 *lo, __global const float4 *hi, __global const int *id, int first_leaf,
                       __global const float4 *P, __global const int4 *F, __global int *out, float tol)
{
    int f = get_global_id(0);
    float3 a0 = P[3 * f].xyz, a1 = P[3 * f + 1].xyz, a2 = P[3 * f + 2].xyz;
    float3 blo = fmin(fmin(a0, a1), a2) - tol, bhi = fmax(fmax(a0, a1), a2) + tol;
    int4 fa = F[f];
    int stack[64], top = 0;
    stack[top++] = 0;
    out[f] = 0;
    while (top) {
        int i = stack[--top];
        if (any(lo[i].xyz > bhi) || any(hi[i].xyz < blo)) continue;
        if (i < first_leaf) {
            stack[top++] = 2 * i + 1;
            stack[top++] = 2 * i + 2;
            continue;
        }
        for (int q = (i - first_leaf) * LEAF; q < (i - first_leaf + 1) * LEAF; q++) {
            int g = id[q];
            if (g < 0 || g == f) continue;
            int4 fb = F[g];
            if (fb.x == fa.x || fb.x == fa.y || fb.x == fa.z || fb.y == fa.x || fb.y == fa.y || fb.y == fa.z ||
                fb.z == fa.x || fb.z == fa.y || fb.z == fa.z) continue;
            if (tri_cross(a0, a1, a2, P[3 * g].xyz, P[3 * g + 1].xyz, P[3 * g + 2].xyz, tol)) { out[f] = 1; return; }
        }
    }
}

float sinc1(float x) { return fabs(x) < 1e-3f ? 1.0f : sin(x) / x; }

float2 look(__global const float2 *tab, int at, float th)
{
    float x = clamp(th * (2.0f / M_PI_F) * (ANGLES - 1), 0.0f, ANGLES - 1.001f);
    int i = (int)x;
    return mix(tab[at + i], tab[at + i + 1], x - i);
}

// boxes, faces, their order; normal and tile weight; a corner and the stack; tile directions; size; reflection tables
#define SHAPE __global const float4 *lo, __global const float4 *hi, __global const float4 *tri, __global const int *id, \
              __global const float4 *N, __global const float4 *C, __global const float4 *DU, __global const float4 *DV, \
              __global const float4 *PT, __global const float2 *tab
#define SAME lo, hi, tri, id, N, C, DU, DV, PT, tab

// reflection (TE, TM) of face f at angle th; side: the arriving direction along the surface
void mirror(float2 *r, int f, float th, float3 side, SHAPE)
{
    int at = (int)C[f].w * 6 * ANGLES;
    float w = N[f].w;
    for (int q = 0; q < 2; q++) r[q] = look(tab, at + (4 + q) * ANGLES, th);
    if (w <= 0) return;
    float x = dot(side, DU[f].xyz), y = dot(side, DV[f].xyz), m = x * x + y * y;
    float c2 = m > 0 ? x * x / m : 1.0f;
    for (int q = 0; q < 2; q++)
        r[q] = mix(r[q], mix(look(tab, at + (2 + q) * ANGLES, th), look(tab, at + q * ANGLES, th), c2), w);
}

float2 chase(float3 o, float3 d, float path, float tube, SHAPE,
             int first_leaf, int open, int water, float k, float eps, float3 e0, float3 er, float3 dr, float rt, float rr, int most)
{
    int last = -1;
    float2 sum = 0;
    cvec E = { e0 - d * dot(d, e0), (float3)(0) };
    if (water) E.re = (float3)(1, 0, 0);
    for (int b = 1; b <= most; b++) {
        int f = trace(o, d, lo, hi, tri, id, first_leaf, 0);
        if (f < 0 || f == last) break;
        float3 n = N[f].xyz;
        float c = dot(d, n);
        if (!open && c >= -1e-6f) break;
        if (c > 0) n = -n;
        c = fmax(fabs(c), 1e-6f);
        float s = dot(C[f].xyz - o, n) / -c;
        float3 p = o + d * s;
        path += s;
        float2 r[2];
        mirror(r, f, acos(fmin(c, 1.0f)), d + n * c, SAME);
        float3 te = cross(d, n);
        if (length(te) < 1e-6f) te = cross(n, (float3)(.36f, .48f, .8f));
        te = normalize(te);
        float3 tm = cross(d, te);
        float2 ae = (float2)(dot(E.re, te), dot(E.im, te)), am = (float2)(dot(E.re, tm), dot(E.im, tm));
        if (b > 1) {
            float3 v = dr;
            float ph = k * dot(p, dr), gain = 1;
            if (isfinite(rr)) {
                float3 x = rr * dr - p;
                float far = length(x);
                v = x / far;
                ph = -k * (dot(p, p) - 2 * rr * dot(p, dr)) / (far + rr);
                gain = rr / far;
            }
            if (dot(n, v) > 1e-6f && s > M_PI_F / (8 * k) && trace(p + n * eps, v, lo, hi, tri, id, first_leaf, 1) < 0) {
                float2 cur;
                if (water) cur = cmul(r[0], E.re.x * (float2)(1, 0) + E.im.x * (float2)(0, 1)) * (c + dot(n, v));
                else {
                    float3 exs = cross(er, v);
                    float m1 = -dot(cross(n, te), exs), j1 = -dot(cross(n, cross(d, te)), er);
                    float m2 = -dot(cross(n, tm), exs), j2 = -dot(cross(n, cross(d, tm)), er);
                    float2 one = (float2)(1, 0);
                    cur = cmul(ae, m1 * (one + r[0]) + j1 * (one - r[0])) + cmul(am, m2 * (one + r[1]) + j2 * (one - r[1]));
                }
                float a = ph - k * path, z = gain * tube * (isfinite(rt) ? path + rt : 1.0f) / c * k / (4 * M_PI_F);
                float h = isfinite(rt) ? sqrt(tube / rt) * (path + rt) : sqrt(tube);
                float3 a1 = d + n * c;
                a1 = normalize(length(a1) < 1e-6f ? cross(n, (float3)(.36f, .48f, .8f)) : a1);
                float lng = fmin(h / c, dot(fabs(a1), PT[f].xyz) + h);
                z *= c / h * lng * sinc1(k * lng * dot(v - d, a1) / 2) * sinc1(k * h * dot(v - d, cross(n, a1)) / 2);
                sum += z * cmul((float2)(-sin(a), cos(a)), cur);
            }
        }
        float3 dn = normalize(d + 2 * c * n);
        if (water) {
            float2 x = cmul(r[0], (float2)(E.re.x, E.im.x));
            E.re.x = x.x;
            E.im.x = x.y;
            if (dot(x, x) < 1e-6f) break;
        } else {
            float2 x = cmul(r[0], ae), y = cmul(r[1], am);
            float3 q = cross(dn, te);
            E.re = x.x * te - y.x * q;
            E.im = x.y * te - y.y * q;
            if (dot(E.re, E.re) + dot(E.im, E.im) < 1e-6f) break;
        }
        o = p + n * eps;
        d = dn;
        path += eps * dot(n, d);
        last = f;
    }
    return sum;
}

// rays given one by one: start and path; direction and weight
__kernel void bounce(__global const float4 *O, __global const float4 *D, SHAPE, __global float2 *out,
                     int first_leaf, int open, int water, float k, float eps, float3 e0, float3 er, float3 dr, float rt, float rr, int most)
{
    int g = get_global_id(0);
    out[g] = chase(O[g].xyz, D[g].xyz, O[g].w, D[g].w, SAME, first_leaf, open, water, k, eps, e0, er, dr, rt, rr, most);
}

// an even grid of rays from direction dt, parallel or spreading from an emitter at distance rt
float2 shower_one(int g, float3 dt, float3 u, float3 v, float2 from, float2 step, int ny, float up, SHAPE,
                  int first_leaf, int open, int water, float k, float eps, float3 e0, float3 er, float3 dr, float rt, float rr, int most)
{
    float3 q = (from.x + (g / ny + .5f) * step.x) * u + (from.y + (g % ny + .5f) * step.y) * v, d = -dt;
    float path = -up, tube = step.x * step.y, back = up;
    if (isfinite(rt)) {                                // written so that the long distance itself cancels
        float q2 = dot(q, q), s = sqrt(rt * rt + q2), c = rt / s;
        d = (q - rt * dt) / s;
        back = up / c;
        path = (rt * q2 / (s * s * (1 + c)) - up) / c;
        tube *= (rt / s) * (rt / s) / s;
    }
    return chase(q - d * back, d, path, tube, SAME, first_leaf, open, water, k, eps, e0, er, dr, rt, rr, most);
}

__kernel void shower(float3 dt, float3 u, float3 v, float2 from, float2 step, int ny, float up, SHAPE, __global float2 *out,
                     int first_leaf, int open, int water, float k, float eps, float3 e0, float3 er, float3 dr, float rt, float rr, int most)
{
    int g = get_global_id(0);
    out[g] = shower_one(g, dt, u, v, from, step, ny, up, SAME, first_leaf, open, water, k, eps, e0, er, dr, rt, rr, most);
}

// the same rays toward many receivers at once: R holds each receiver's direction and distance, ER its polarisation
__kernel void shower_many(float3 dt, float3 u, float3 v, float2 from, float2 step, int ny, float up, SHAPE, __global float2 *out,
                          int first_leaf, int open, int water, float k, float eps, float3 e0, __global const float4 *R,
                          __global const float4 *ER, float rt, int most)
{
    int g = get_global_id(0), s = get_global_id(1);
    float4 r = R[s];
    out[s * get_global_size(0) + g] = shower_one(g, dt, u, v, from, step, ny, up, SAME, first_leaf, open, water, k, eps, e0,
                                                 ER[s].xyz, r.xyz, rt, r.w, most);
}

float2 segment(float a, float b)                       // average of e^{jx} from a to b
{
    float m = (a + b) / 2, s = sinc1((a - b) / 2);
    return s * (float2)(cos(m), sin(m));
}

float2 triangle(float3 t)                              // average of e^{jx} over a face whose corners have x = t
{
    float m = (t.x + t.y + t.z) / 3;
    float3 d = t - m;
    float2 at = (float2)(cos(m), sin(m));
    float a, b, c;
    float3 w = fabs(d - d.yzx);                        // put the two corners furthest apart first
    if (w.x >= w.y && w.x >= w.z) { a = d.x; b = d.y; c = d.z; }
    else if (w.y >= w.z) { a = d.y; b = d.z; c = d.x; }
    else { a = d.z; b = d.x; c = d.y; }
    if (fabs(a - b) < .7f) {
        float p2 = dot(d, d), p3 = dot(d * d, d);
        return cmul(at, (float2)(1 - p2 / 24 + p2 * p2 / 1440, -p3 / 180));
    }
    float2 x = 2 * (segment(a, c) - segment(b, c)) / (a - b);
    return cmul(at, (float2)(x.y, -x.x));              // divided by j
}

// phase, direction and spreading from a point toward a place at distance r along d, like rcs._path
float way(float3 p, float3 d, float r, float k, float3 *v, float *gain)
{
    *v = d; *gain = 1;
    if (!isfinite(r)) return k * dot(p, d);
    float3 x = r * d - p;
    float far = length(x);
    *v = x / far; *gain = r / far;
    return -k * (dot(p, p) - 2 * r * dot(p, d)) / (far + r);
}

// direct reflection of every face. T: corners, with the area
float2 direct_one(int f, float3 dt, float3 dr, float rt, float rr, float3 e0, float3 er, SHAPE, __global const float4 *T,
                  int first_leaf, int open, int water, int shade, int apart, float k, float eps)
{
    float3 n = N[f].xyz, p[3] = { T[3 * f].xyz, T[3 * f + 1].xyz, T[3 * f + 2].xyz }, m = (p[0] + p[1] + p[2]) / 3, a, b, v;
    float area = T[3 * f].w, g, h;
    way(m, dt, rt, k, &a, &g);
    way(m, dr, rr, k, &b, &g);
    float c = dot(n, a), s = dot(n, b);
    if (open && c < 0) { n = -n; c = -c; s = -s; }
    if (c <= 1e-6f || s <= 1e-6f || area <= 0) return 0;
    if (shade && trace(m + n * eps, a, lo, hi, tri, id, first_leaf, 1) >= 0) return 0;
    if (shade && apart && trace(m + n * eps, b, lo, hi, tri, id, first_leaf, 1) >= 0) return 0;
    float ph[3], amp = 0;
    for (int i = 0; i < 3; i++) {
        ph[i] = way(p[i], dt, rt, k, &v, &g) + way(p[i], dr, rr, k, &v, &h);
        amp += g * h / 3;
    }
    float2 r[2], cur, one = (float2)(1, 0);
    mirror(r, f, acos(fmin(c, 1.0f)), -a + n * c, SAME);
    if (water) cur = (c + s) * r[0];
    else {
        float3 te = cross(-a, n), E = e0 - a * dot(a, e0);
        if (length(te) < 1e-6f) te = cross(n, (float3)(.36f, .48f, .8f));
        te = normalize(te);
        float3 tm = cross(-a, te), exs = cross(er, b);
        float m1 = -dot(cross(n, te), exs), j1 = -dot(cross(n, cross(-a, te)), er);
        float m2 = -dot(cross(n, tm), exs), j2 = -dot(cross(n, cross(-a, tm)), er);
        cur = dot(E, te) * (m1 * (one + r[0]) + j1 * (one - r[0])) + dot(E, tm) * (m2 * (one + r[1]) + j2 * (one - r[1]));
    }
    float2 x = cmul(cur, triangle((float3)(ph[0], ph[1], ph[2]))) * (k * area * amp / (4 * M_PI_F));
    return (float2)(-x.y, x.x);
}

__kernel void direct(float3 dt, float3 dr, float rt, float rr, float3 e0, float3 er, SHAPE, __global const float4 *T, __global float2 *out,
                     int first_leaf, int open, int water, int shade, int apart, float k, float eps)
{
    int f = get_global_id(0);
    out[f] = direct_one(f, dt, dr, rt, rr, e0, er, SAME, T, first_leaf, open, water, shade, apart, k, eps);
}

// every face toward many receivers at once: R as for shower_many; ER.w is 1 where a receiver is apart from the emitter
__kernel void direct_many(float3 dt, float rt, float3 e0, __global const float4 *R, __global const float4 *ER, SHAPE,
                          __global const float4 *T, __global float2 *out, int first_leaf, int open, int water, int shade, float k, float eps)
{
    int f = get_global_id(0), s = get_global_id(1);
    float4 r = R[s], er = ER[s];
    out[s * get_global_size(0) + f] = direct_one(f, dt, r.xyz, rt, r.w, e0, er.xyz, SAME, T, first_leaf, open, water, shade,
                                                 er.w > .5f, k, eps);
}
"""


@lru_cache(maxsize=1)
def device():
    """The OpenCL graphics card with the most compute units, or None."""
    try:
        import pyopencl as cl
        found = [d for p in cl.get_platforms() for d in p.get_devices(cl.device_type.GPU)]
    except Exception:                                  # no driver, or a broken one
        return None
    return max(found, key=lambda d: d.max_compute_units) if found else None


def name():
    """The card's name as its maker sells it, where the driver gives one."""
    d = device()
    try:
        return (d.board_name_amd or d.name).strip()
    except Exception:                                  # only AMD's driver knows this question
        return d.name.strip()


@lru_cache(maxsize=1)
def _program():
    import pyopencl as cl
    ctx = cl.Context([device()])
    return ctx, cl.Program(ctx, SOURCE).build(options=[f"-DANGLES={ANGLES}"])


def _tree(t):
    """Boxes of a complete binary tree over the faces, ordered along a space-filling curve."""
    c = t.mean(1)
    # 21 bits a side: with 10, the hundreds of faces of a large model that shared a cell stayed in file order
    q = ((c - c.min(0)) / max(float(np.ptp(c, axis=0).max()), 1e-12) * (2 ** 21 - 1)).astype(np.int64)
    for s, keep in ((32, 0x1F00000000FFFF), (16, 0x1F0000FF0000FF), (8, 0x100F00F00F00F00F), (4, 0x10C30C30C30C30C3), (2, 0x1249249249249249)):
        q = (q | (q << s)) & keep                      # two empty bits after every bit, for the other two axes
    order = np.argsort(q[:, 0] | (q[:, 1] << 1) | (q[:, 2] << 2), kind="stable")
    leaves = 1 << max(0, int(np.ceil(np.log2(max(1, -(-len(t) // LEAF))))))
    ids = np.full(leaves * LEAF, -1, np.int32)
    ids[:len(t)] = order
    pad = t[np.maximum(ids, 0)]
    lo, hi = pad.min(1), pad.max(1)
    lo[ids < 0], hi[ids < 0] = np.inf, -np.inf
    L, H = [lo.reshape(leaves, LEAF, 3).min(1)], [hi.reshape(leaves, LEAF, 3).max(1)]
    while len(L[0]) > 1:
        L.insert(0, L[0].reshape(-1, 2, 3).min(1))
        H.insert(0, H[0].reshape(-1, 2, 3).max(1))
    tri = np.stack([pad[:, 0], pad[:, 1] - pad[:, 0], pad[:, 2] - pad[:, 0]], 1).reshape(-1, 3)
    grow = 1e-6 * max(float(np.abs(t).max()), 1e-12)
    L, H = np.concatenate(L) - grow, np.concatenate(H) + grow
    # boxes that hold no face lie out of reach. With infinite sides, as they were, every ray entered every one of them:
    # 110,000 for a model of 3.75 million faces, six seconds a direction (2026-12-14)
    L[~np.isfinite(L)] = H[~np.isfinite(H)] = NOWHERE
    return L, H, tri, ids, leaves - 1


def _four(a, w=0.0):
    out = np.zeros((len(a), 4), np.float32)
    out[:, :3], out[:, 3] = a, w
    return out


def _vec(v):
    return np.array([*v, 0], np.float32)


class Tracer:
    """One body, frequency and set of stacks, ready on the card."""

    def __init__(self, body, stacks, tables, use, f, water, mats):
        import pyopencl as cl
        self.cl, (self.ctx, self.prog) = cl, _program()
        self.queue = cl.CommandQueue(self.ctx)
        self.kernel, self.shower, self.direct, self.shower_many, self.direct_many = (
            cl.Kernel(self.prog, x) for x in ("bounce", "shower", "direct", "shower_many", "direct_many"))
        self.body, self.hull, self.outs = body, body.hull(), {}
        lo, hi, tri, ids, self.first = _tree(body.t)
        fs = body.model.face_stack
        slot = {i: j for j, i in enumerate(use)}
        th = np.linspace(0, np.pi / 2, ANGLES)
        th[-1] = np.pi / 2 - 1e-6
        tab = np.zeros((len(use), 6, ANGLES), np.complex64)
        weight = np.zeros(len(fs))
        for i in use:
            st = stacks[i]
            if i in tables:
                st = st.variant({(j, "geometry"): False for j in range(len(st.layers))})
                for a in (0, 1):
                    tab[slot[i], 2 * a:2 * a + 2] = tables[i].lookup(th, a * np.pi / 2)
                weight[fs == i] = body.tiles.weight[fs == i]
            tab[slot[i], 4:] = sound_response(st, f, th, *water, mats=mats)[0] if water else flat_response(st, f, th, mats)["r"]
        du, dv = body.frames() if tables else (np.zeros_like(body.n),) * 2
        flags = cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR
        put = lambda a: cl.Buffer(self.ctx, flags, hostbuf=np.ascontiguousarray(a))
        self.put = put
        self.fixed = [put(x) for x in (_four(lo), _four(hi), _four(tri), ids, _four(body.n, weight),
                                       _four(body.t[:, 0], [slot[i] for i in fs]), _four(du), _four(dv), _four(body.patch()), tab)]
        corners = _four(body.t.reshape(-1, 3))
        corners[::3, 3] = body.area
        self.corners = put(corners)

    def twin(self):
        """The same body on the card with a queue, kernels and output of its own, for another thread. What it reads is shared."""
        import copy
        x = copy.copy(self)
        x.queue, x.outs = self.cl.CommandQueue(self.ctx), {}
        x.kernel, x.shower, x.direct, x.shower_many, x.direct_many = (
            self.cl.Kernel(self.prog, k) for k in ("bounce", "shower", "direct", "shower_many", "direct_many"))
        return x

    def _out(self, n):
        if n not in self.outs:
            if len(self.outs) > 8:
                self.outs.clear()
            self.outs[n] = self.cl.Buffer(self.ctx, self.cl.mem_flags.WRITE_ONLY, 8 * n)
        return self.outs[n]

    def _sum(self, n):
        x = np.empty(n, np.complex64)
        self.cl.enqueue_copy(self.queue, x, self.outs[n])
        return complex(x.astype(complex).sum())

    def bounces(self, k, dt, dr, rt, rr, pol, pol_rx, water, max_rays):
        """Second and later bounces. The card makes the rays itself. Distances are infinite where wavefronts are taken as flat."""
        from .rcs import _pol_vectors, ray_frame
        b, F, P = self.body, np.float32, self.hull
        up = (P @ dt).max() + .1 * b.size
        if np.isfinite(rt):                            # where lines of sight to the nodes cross a plane through the centre
            P = rt * dt + (P - rt * dt) * (rt / np.maximum(rt - P @ dt, 1e-3 * rt))[:, None]
        u, v, lo, hi, nx, ny, warn = ray_frame(P, k, dt, max_rays)
        step, n = (hi - lo) / (nx, ny), nx * ny
        self.shower(self.queue, (n,), None, _vec(dt), _vec(u), _vec(v), np.array(lo, F), np.array(step, F), np.int32(ny), F(up), *self.fixed,
                    self._out(n), np.int32(self.first), np.int32(b.open), np.int32(bool(water)), F(k), F(1e-5 * b.size),
                    _vec(_pol_vectors(dt, pol)), _vec(_pol_vectors(dr, pol_rx)), _vec(dr), F(rt), F(rr), np.int32(b.most_bounces()))
        return self._sum(n), warn

    def faces(self, k, dt, dr, rt, rr, pol, pol_rx, water):
        """Direct reflection, added up over the faces."""
        from .rcs import _pol_vectors
        b, n, F = self.body, len(self.body.area), np.float32
        self.direct(self.queue, (n,), None, _vec(dt), _vec(dr), F(rt), F(rr), _vec(_pol_vectors(dt, pol)), _vec(_pol_vectors(dr, pol_rx)), *self.fixed,
                    self.corners, self._out(n), np.int32(self.first), np.int32(b.open), np.int32(bool(water)), np.int32(not b.convex),
                    np.int32(not np.allclose(dt, dr)), F(k), F(1e-5 * b.size))
        return self._sum(n)

    def _receivers(self, dt, drs, rrs, pol_rx):
        """Each receiver's direction and distance (R), and its polarisation with 1 where it is apart from the emitter (ER)."""
        from .rcs import _pol_vectors
        drs = np.asarray(drs, float)
        R = _four(drs, rrs)
        ER = _four([_pol_vectors(d, pol_rx) for d in drs], [not np.allclose(dt, d) for d in drs])
        return R, ER

    def _many(self, launch, n, R, ER):
        """Run `launch(global size, R buffer, ER buffer, out)` over the receivers in batches that keep the output under
        BATCH_BYTES, and add up each receiver's share."""
        per = max(1, min(len(R), BATCH_BYTES // (8 * n)))
        sums = np.zeros(len(R), complex)
        for s in range(0, len(R), per):
            m = min(per, len(R) - s)
            out = self.cl.Buffer(self.ctx, self.cl.mem_flags.WRITE_ONLY, 8 * n * m)
            launch((n, m), self.put(R[s:s + m]), self.put(ER[s:s + m]), out)
            x = np.empty(n * m, np.complex64)
            self.cl.enqueue_copy(self.queue, x, out)
            sums[s:s + m] = x.reshape(m, n).astype(complex).sum(1)
        return sums

    def faces_many(self, k, dt, drs, rt, rrs, pol, pol_rx, water):
        """`faces` toward many receivers in one launch: drs their directions, rrs their distances (infinite where far)."""
        from .rcs import _pol_vectors
        b, n, F = self.body, len(self.body.area), np.float32
        R, ER = self._receivers(dt, drs, rrs, pol_rx)
        return self._many(lambda size, r, er, out: self.direct_many(
            self.queue, size, None, _vec(dt), F(rt), _vec(_pol_vectors(dt, pol)), r, er, *self.fixed, self.corners, out,
            np.int32(self.first), np.int32(b.open), np.int32(bool(water)), np.int32(not b.convex), F(k), F(1e-5 * b.size)), n, R, ER)

    def bounces_many(self, k, dt, drs, rt, rrs, pol, pol_rx, water, max_rays):
        """`bounces` toward many receivers in one launch: (sums, warnings)."""
        from .rcs import _pol_vectors, ray_frame
        b, F, P = self.body, np.float32, self.hull
        up = (P @ dt).max() + .1 * b.size
        if np.isfinite(rt):
            P = rt * dt + (P - rt * dt) * (rt / np.maximum(rt - P @ dt, 1e-3 * rt))[:, None]
        u, v, lo, hi, nx, ny, warn = ray_frame(P, k, dt, max_rays)
        step = (hi - lo) / (nx, ny)
        R, ER = self._receivers(dt, drs, rrs, pol_rx)
        return self._many(lambda size, r, er, out: self.shower_many(
            self.queue, size, None, _vec(dt), _vec(u), _vec(v), np.array(lo, F), np.array(step, F), np.int32(ny), F(up), *self.fixed,
            out, np.int32(self.first), np.int32(b.open), np.int32(bool(water)), F(k), F(1e-5 * b.size), _vec(_pol_vectors(dt, pol)),
            r, er, F(rt), np.int32(b.most_bounces())), nx * ny, R, ER), warn

    def field(self, body, stacks, tables, f, k, dt, dr, rt, rr, far, pol, pol_rx, water, mats, max_rays):
        from .rcs import _pol_vectors, ray_grid
        a, b = (x if x <= 4 * far else np.inf for x in (rt, rr))
        if a > 2 * body.size:
            return self.bounces(k, dt, dr, a, b, pol, pol_rx, water, max_rays)
        o, d, path, tube, warn = ray_grid(body, k, dt, rt, far, max_rays)
        out = self.cl.Buffer(self.ctx, self.cl.mem_flags.WRITE_ONLY, 8 * len(o))
        F = np.float32
        self.kernel(self.queue, (len(o),), None, self.put(_four(o, path)), self.put(_four(d, tube)), *self.fixed, out,
                    np.int32(self.first), np.int32(body.open), np.int32(bool(water)), F(k), F(1e-5 * body.size),
                    _vec(_pol_vectors(dt, pol)), _vec(_pol_vectors(dr, pol_rx)), _vec(dr),
                    F(a), F(b), np.int32(body.most_bounces()))
        x = np.empty(len(o), np.complex64)
        self.cl.enqueue_copy(self.queue, x, out)
        return complex(x.astype(complex).sum()), warn
