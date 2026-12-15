//! The detailed airflow method's steps on the processor, for computers without an OpenCL graphics card.
//!
//! A line-for-line copy of the OpenCL kernel `stage` in rcsrange/flow.py (SOURCE), so both give the same air: cells on a
//! cartesian grid, MUSCL faces with a van Albada limiter, HLLC fluxes with low-Mach correction, walls by mirrored ghost
//! points, and three Runge-Kutta stages per step. The cells are shared over every thread the program allows (rayon).

use rayon::prelude::*;

const G: f32 = 1.4;

#[derive(Clone, Copy)]
struct Q {
    r: f32,
    u: f32,
    v: f32,
    w: f32,
    p: f32,
}

pub struct Ghost {
    pub n: [f32; 4],
    pub i: [i32; 8],
    pub w: [f32; 8],
    pub t: [f32; 4],
}

pub struct Grid<'a> {
    pub nx: i32,
    pub ny: i32,
    pub nz: i32,
    pub lo: bool,
    pub hi: bool,
    pub free: [f32; 5],
    pub link: &'a [i32],
    pub six: &'a [i32],
    pub gh: &'a [Ghost],
    pub inv: &'a [f32],
}

#[inline]
fn raw(u: &[f32], n: usize, i: usize) -> Q {
    let r = u[i];
    let k = 1.0 / r;
    let (uu, vv, ww) = (u[n + i] * k, u[2 * n + i] * k, u[3 * n + i] * k);
    let p = ((G - 1.0) * (u[4 * n + i] - 0.5 * r * (uu * uu + vv * vv + ww * ww))).max(1e-5);
    Q { r, u: uu, v: vv, w: ww, p }
}

#[inline]
fn at(u: &[f32], b: &Grid, n: usize, x: i32, mut y: i32, z: i32) -> Q {
    let mut flip = false;
    if y < 0 && b.lo {
        y = -1 - y;
        flip = true;
    }
    if y >= b.ny && b.hi {
        y = 2 * b.ny - 1 - y;
        flip = true;
    }
    if x < 0 || y < 0 || z < 0 || x >= b.nx || y >= b.ny || z >= b.nz {
        let f = b.free;
        return Q { r: f[0], u: f[1], v: f[2], w: f[3], p: f[4] };
    }
    let mut q = raw(u, n, ((z * b.ny + y) * b.nx + x) as usize);
    if flip {
        q.v = -q.v;
    }
    q
}

#[inline]
fn mirror(u: &[f32], n: usize, g: &Ghost) -> Q {
    let mut q = Q { r: 0.0, u: 0.0, v: 0.0, w: 0.0, p: 0.0 };
    for k in 0..8 {
        if g.w[k] > 0.0 {
            let a = raw(u, n, g.i[k] as usize);
            let w = g.w[k];
            q.r += w * a.r;
            q.u += w * a.u;
            q.v += w * a.v;
            q.w += w * a.w;
            q.p += w * a.p;
        }
    }
    let un = q.u * g.n[0] + q.v * g.n[1] + q.w * g.n[2];
    if g.n[3] > 0.0 {
        q.u += 2.0 * (g.t[0] - (q.u - un * g.n[0]));
        q.v += 2.0 * (g.t[1] - (q.v - un * g.n[1]));
        q.w += 2.0 * (g.t[2] - (q.w - un * g.n[2]));
    }
    let s = 2.0 * (un - g.n[3]);
    q.u -= s * g.n[0];
    q.v -= s * g.n[1];
    q.w -= s * g.n[2];
    q
}

#[inline]
fn lim(a: f32, b: f32) -> f32 {
    if a * b > 0.0 {
        a * b * (a + b) / (a * a + b * b + 1e-20)
    } else {
        0.0
    }
}

#[inline]
fn face(a: Q, b: Q, c: Q, s: f32) -> Q {
    let s = s * 0.5;
    let q = Q {
        r: b.r + s * lim(b.r - a.r, c.r - b.r),
        p: b.p + s * lim(b.p - a.p, c.p - b.p),
        u: b.u + s * lim(b.u - a.u, c.u - b.u),
        v: b.v + s * lim(b.v - a.v, c.v - b.v),
        w: b.w + s * lim(b.w - a.w, c.w - b.w),
    };
    if q.r < 1e-3 || q.p < 1e-4 {
        b
    } else {
        q
    }
}

fn hllc(mut a: Q, mut b: Q, d: usize, f: &mut [f32; 5]) {
    let ca = (G * a.p / a.r).sqrt();
    let cb = (G * b.p / b.r).sqrt();
    let va = a.u * a.u + a.v * a.v + a.w * a.w;
    let vb = b.u * b.u + b.v * b.v + b.w * b.w;
    let z = 1f32.min((va.sqrt() / ca).max(vb.sqrt() / cb));
    let (m, e) = (0.5 * (a.u + b.u), 0.5 * z * (a.u - b.u));
    a.u = m + e;
    b.u = m - e;
    let (m, e) = (0.5 * (a.v + b.v), 0.5 * z * (a.v - b.v));
    a.v = m + e;
    b.v = m - e;
    let (m, e) = (0.5 * (a.w + b.w), 0.5 * z * (a.w - b.w));
    a.w = m + e;
    b.w = m - e;
    let va = a.u * a.u + a.v * a.v + a.w * a.w;
    let vb = b.u * b.u + b.v * b.v + b.w * b.w;
    let comp = |q: &Q| if d == 0 { q.u } else if d == 1 { q.v } else { q.w };
    let (ua, ub) = (comp(&a), comp(&b));
    let ea = a.p / (G - 1.0) + 0.5 * a.r * va;
    let eb = b.p / (G - 1.0) + 0.5 * b.r * vb;
    let (ra, rb) = (a.r.sqrt(), b.r.sqrt());
    let t = 1.0 / (ra + rb);
    let um = (ra * ua + rb * ub) * t;
    let h = (ra * (ea + a.p) / a.r + rb * (eb + b.p) / b.r) * t;
    let (ux, uy, uz) = ((ra * a.u + rb * b.u) * t, (ra * a.v + rb * b.v) * t, (ra * a.w + rb * b.w) * t);
    let cm = ((G - 1.0) * (h - 0.5 * (ux * ux + uy * uy + uz * uz))).max(1e-6).sqrt();
    let sa = (ua - ca).min(um - cm);
    let sb = (ub + cb).max(um + cm);
    let ss = (b.p - a.p + a.r * ua * (sa - ua) - b.r * ub * (sb - ub)) / (a.r * (sa - ua) - b.r * (sb - ub));
    let first = ss >= 0.0;
    let (q, un, e, s) = if first { (a, ua, ea, sa) } else { (b, ub, eb, sb) };
    let uu = [q.r, q.r * q.u, q.r * q.v, q.r * q.w, e];
    for k in 0..5 {
        f[k] = uu[k] * un;
    }
    f[1 + d] += q.p;
    f[4] += q.p * un;
    if (first && sa < 0.0) || (!first && sb > 0.0) {
        let c = q.r * (s - un) / (s - ss);
        let mut v = [c, c * q.u, c * q.v, c * q.w, c * (e / q.r + (ss - un) * (ss + q.p / (q.r * (s - un))))];
        v[1 + d] = c * ss;
        for k in 0..5 {
            f[k] += s * (v[k] - uu[k]);
        }
    }
}

/// One stage for one cell: the new values of its five quantities.
fn cell(u0: &[f32], u: &[f32], b: &Grid, alpha: f32, i: usize) -> [f32; 5] {
    let n = (b.nx * b.ny * b.nz) as usize;
    let l = b.link[i];
    if l == -2 {
        return [u0[i], u0[n + i], u0[2 * n + i], u0[3 * n + i], u0[4 * n + i]];
    }
    let ii = i as i32;
    let x = ii % b.nx;
    let y = (ii / b.nx) % b.ny;
    let z = ii / (b.nx * b.ny);
    let q = raw(u, n, i);
    let c = (G * q.p / q.r).sqrt();
    let mut r = [0f32; 5];
    let mut f = [0f32; 5];
    let h = [b.inv[x as usize], b.inv[(b.nx + y) as usize], b.inv[(b.nx + b.ny + z) as usize]];
    let rate = (q.u.abs() + c) * h[0] + (q.v.abs() + c) * h[1] + (q.w.abs() + c) * h[2];
    for d in 0..3usize {
        let (ex, ey, ez) = ((d == 0) as i32, (d == 1) as i32, (d == 2) as i32);
        let gm = if l >= 0 { b.six[6 * l as usize + 2 * d] } else { -1 };
        let gp = if l >= 0 { b.six[6 * l as usize + 2 * d + 1] } else { -1 };
        let m = if gm >= 0 { mirror(u, n, &b.gh[gm as usize]) } else { at(u, b, n, x - ex, y - ey, z - ez) };
        let p = if gp >= 0 { mirror(u, n, &b.gh[gp as usize]) } else { at(u, b, n, x + ex, y + ey, z + ez) };
        let e = if gp >= 0 {
            face(q, p, p, -1.0)
        } else {
            let (xx, yy, zz) = (x + ex, y + ey, z + ez);
            let mut g = -1;
            if xx < b.nx && yy < b.ny && zz < b.nz {
                let j = b.link[((zz * b.ny + yy) * b.nx + xx) as usize];
                if j >= 0 {
                    g = b.six[6 * j as usize + 2 * d + 1];
                }
            }
            let far = if g >= 0 { mirror(u, n, &b.gh[g as usize]) } else { at(u, b, n, x + 2 * ex, y + 2 * ey, z + 2 * ez) };
            face(q, p, far, -1.0)
        };
        hllc(face(m, q, p, 1.0), e, d, &mut f);
        for k in 0..5 {
            r[k] -= f[k] * h[d];
        }
        let a = if gm >= 0 {
            face(m, m, q, 1.0)
        } else {
            let (xx, yy, zz) = (x - ex, y - ey, z - ez);
            let mut g = -1;
            if xx >= 0 && yy >= 0 && zz >= 0 {
                let j = b.link[((zz * b.ny + yy) * b.nx + xx) as usize];
                if j >= 0 {
                    g = b.six[6 * j as usize + 2 * d];
                }
            }
            let far = if g >= 0 { mirror(u, n, &b.gh[g as usize]) } else { at(u, b, n, x - 2 * ex, y - 2 * ey, z - 2 * ez) };
            face(far, m, q, 1.0)
        };
        hllc(a, face(m, q, p, -1.0), d, &mut f);
        for k in 0..5 {
            r[k] += f[k] * h[d];
        }
    }
    let dt = alpha / rate;
    let mut v = [0f32; 5];
    for k in 0..5 {
        v[k] = u0[k * n + i] + dt * r[k];
    }
    let ke = 0.5 * (v[1] * v[1] + v[2] * v[2] + v[3] * v[3]) / v[0];
    if !(v[0] > 0.02) || !((v[4] - ke) > 0.005) {
        for k in 0..5 {
            v[k] = u0[k * n + i];
        }
    }
    v
}

fn stage(u0: &[f32], u: &[f32], out: &mut [f32], b: &Grid, alpha: f32) {
    let n = (b.nx * b.ny * b.nz) as usize;
    let vals: Vec<[f32; 5]> = (0..n).into_par_iter().map(|i| cell(u0, u, b, alpha, i)).collect();
    let (o0, rest) = out.split_at_mut(n);
    let (o1, rest) = rest.split_at_mut(n);
    let (o2, rest) = rest.split_at_mut(n);
    let (o3, o4) = rest.split_at_mut(n);
    for (i, v) in vals.iter().enumerate() {
        o0[i] = v[0];
        o1[i] = v[1];
        o2[i] = v[2];
        o3[i] = v[3];
        o4[i] = v[4];
    }
}

/// `steps` steps of len(alphas) stages each, as flow.Card.run: returns the cells' values after them.
pub fn run(u: Vec<f32>, b: &Grid, alphas: &[f32], steps: usize) -> Vec<f32> {
    let mut a = u;
    let mut tmp = [vec![0f32; a.len()], vec![0f32; a.len()]];
    for _ in 0..steps {
        let mut src_is_a = true;
        for (k, &al) in alphas.iter().enumerate() {
            let (t0, t1) = tmp.split_at_mut(1);
            let (dst, other) = if k % 2 == 0 { (&mut t0[0], &t1[0]) } else { (&mut t1[0], &t0[0]) };
            let src: &[f32] = if src_is_a { &a } else { other };
            stage(&a, src, dst, b, al);
            src_is_a = false;
        }
        let last = (alphas.len() - 1) % 2;
        std::mem::swap(&mut a, &mut tmp[last]);
    }
    a
}
