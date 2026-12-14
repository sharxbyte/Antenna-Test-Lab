"""Rough wind and air temperature over the range, from one wind at 10 m: seconds, not the wind tunnel's minutes.

Quick: the wind grows with height by the log law over each place's roughness, and speeds up over crests and slows in
valleys and lees by Taylor and Lee's guidelines (1984, Climatological Bulletin 18(2), eq. 10 p. 8 and eq. 14 p. 20).
Detailed: the quick wind changed as little as possible so that no air is created or lost (mass-consistent, as WindNinja
does), one sparse Poisson solve on a block grid over the terrain.
Temperature falls with height at the standard lapse rate of the ICAO atmosphere, 6.5 K per km."""
from __future__ import annotations

import numpy as np

KARMAN = 0.4
REF_Z0 = 0.03                   # m, the 10 m wind is taken as measured over open terrain (WMO-No. 8)
BLEND = 60.0                    # m, height at which the wind no longer feels the local roughness: an assumption
LAPSE = 0.0065                  # K/m, ICAO standard atmosphere below 11 km
SHAPES = dict(ridge=(2.0, 3.0), hill=(1.6, 4.0), escarpment=(0.8, 2.5))     # (B, A): dS_max = B h/L, dS(z) = dS_max exp(-A z/L)
MOST = 1.2                      # the guidelines' upper bound of speed-up
STEEPEST = 0.5                  # h/L beyond which the guidelines are not meant to be used

NOTES = ["Wind: log law over each ground type's roughness, meeting the open-terrain wind 60 m up (an assumed blending height)",
         "Wind: speed-up over crests and slowing in valleys and lees by Taylor and Lee (1984); elsewhere applied to each place's "
         "height above the ground upwind, an extension of the guidelines",
         "Air temperature: the standard lapse rate of 6.5 K per km from the site's temperature at the range's centre"]


def toward(direction):
    """Unit vector the wind blows toward, from the direction it comes from (degrees clockwise from north)."""
    d = np.radians(direction)
    return -np.array([np.sin(d), np.cos(d)])


def profile(speed10, dz, z0):
    """Wind speed at dz above the ground over roughness z0, for a 10 m wind over open terrain."""
    dz, z0 = np.maximum(np.asarray(dz, float), 1e-3), np.asarray(z0, float)
    top = speed10 * np.log(BLEND / REF_Z0) / np.log(10 / REF_Z0)
    low = top * np.log(np.maximum(dz, z0 * 1.01) / z0) / np.log(BLEND / z0)
    return np.where(dz < BLEND, low, speed10 * np.log(dz / REF_Z0) / np.log(10 / REF_Z0))


def _reach(prof, s, level, rising):
    """Distance along s to the first sample at or below (rising=False) or at or above (True) level; inf if none."""
    hit = prof >= level[:, None] if rising else prof <= level[:, None]
    k = np.argmax(hit, 1)
    return np.where(hit.any(1), s[k], np.inf)


def speed_up(site, x, y, direction, radius):
    """Fractional speed-up dS at the surface, the length scale L and the shape at each point (x, y flat arrays)."""
    x, y = np.ravel(x), np.ravel(y)
    a = -toward(direction)                                     # upwind
    c = np.array([-a[1], a[0]])                                # across the wind
    s = np.linspace(radius / 80, radius, 80)
    z = site.surface(x, y)
    up = site.surface(x[:, None] + a[0] * s, y[:, None] + a[1] * s)
    down = site.surface(x[:, None] - a[0] * s, y[:, None] - a[1] * s)
    side = [site.surface(x[:, None] + q * c[0] * s, y[:, None] + q * c[1] * s) for q in (1, -1)]
    lo, hi = up.min(1), up.max(1)
    crest = z >= hi
    h = np.where(crest, z - lo, z - hi)                         # above the ground upwind, or below the highest point upwind
    L = np.where(crest, _reach(up, s, z - h / 2, False), _reach(up, s, z - h / 2, True))
    L = np.where(np.isfinite(L) & (np.abs(h) > 1e-6), L, np.inf)
    across = np.minimum(*[_reach(q, s, z - h / 2, False) for q in side])
    behind = np.array([(dw[s <= 3 * l] >= zz - hh / 2).all() if np.isfinite(l) else False for dw, l, zz, hh in zip(down, L, z, h)])
    shape = np.where(~crest, "ridge", np.where(behind, "escarpment", np.where(across >= 3 * L, "ridge", "hill")))
    B = np.array([SHAPES[k][0] for k in shape])
    slope = np.where(np.isfinite(L), h / L, 0.0)
    steep = np.abs(slope) > STEEPEST
    ds = np.clip(B * np.clip(slope, -STEEPEST, STEEPEST), -.9, MOST)
    return ds, L, shape, steep


def grid(site, half, n, centre=(0.0, 0.0)):
    gx, gy = np.linspace(-half, half, n) + centre[0], np.linspace(-half, half, n) + centre[1]
    X, Y = np.meshgrid(gx, gy)
    return (gx, gy), X, Y


def quick(site, speed10, direction, half, n=48, height=10.0, centre=(0.0, 0.0)):
    """Wind at `height` above the ground over a square of side 2 half round centre, n by n points. Returns a dict of arrays."""
    g, X, Y = grid(site, half, n, centre)
    ds, L, shape, steep = speed_up(site, X, Y, direction, min(half, 5000.0))
    A = np.array([SHAPES[k][1] for k in shape])
    decay = np.where(np.isfinite(L), np.exp(-A * height / np.where(np.isfinite(L), L, 1.0)), 0.0)
    z0 = site.z0(X, Y).ravel()
    base = profile(speed10, height, z0)
    sp = base * (1 + ds * decay)
    t = toward(direction)
    zg = site.surface(X, Y)
    notes = list(NOTES) + (["Wind: some slopes are steeper than the guidelines allow (h/L over 0.5); their speed-up is capped"]
                           if steep.any() else [])
    return dict(x=g[0], y=g[1], ground=zg, speed=sp.reshape(X.shape), u=(sp * t[0]).reshape(X.shape), v=(sp * t[1]).reshape(X.shape),
                speed_up=(ds * decay).reshape(X.shape), shape=shape.reshape(X.shape), height=height,
                temp=temperature(site, zg + height), notes=notes, method="quick")


def temperature(site, z):
    """Air temperature at heights z above sea level, from the site's temperature 2 m over the range's centre."""
    ref = float(site.surface(0.0, 0.0)) + 2.0
    return site.weather.get("temp", 15.0) - LAPSE * (np.asarray(z, float) - ref)


def detailed(site, speed10, direction, half, n=40, height=10.0, layers=24, centre=(0.0, 0.0)):
    """The quick wind made mass-consistent: u = u0 + grad(phi), with div u = 0, on a block grid that follows the terrain
    in steps. Open on the sides and the top, closed at the ground."""
    import scipy.sparse as sp
    from scipy.sparse.linalg import cg
    g, X, Y = grid(site, half, n, centre)
    d = g[0][1] - g[0][0]
    zg = site.surface(X, Y)
    lo, relief = float(zg.min()), float(np.ptp(zg))
    top = lo + max(3 * relief, 600.0)
    dz = (top - lo) / layers
    zc = lo + (np.arange(layers) + .5) * dz
    fluid = zc[None, None, :] > zg[:, :, None]                 # [j (y), i (x), k (z)]
    ds, L, shape, _ = speed_up(site, X, Y, direction, min(half, 5000.0))
    A = np.array([SHAPES[k][1] for k in shape]).reshape(X.shape)
    L, ds = L.reshape(X.shape), ds.reshape(X.shape)
    above = np.maximum(zc[None, None, :] - zg[:, :, None], .5)
    decay = np.where(np.isfinite(L)[..., None], np.exp(-A[..., None] * above / np.where(np.isfinite(L), L, 1.0)[..., None]), 0.0)
    s0 = profile(speed10, above, site.z0(X, Y)[..., None]) * (1 + ds[..., None] * decay) * fluid
    t = toward(direction)
    U, V = s0 * t[0], s0 * t[1]
    # face velocities: x faces [ny, nx+1, nz], y faces [ny+1, nx, nz], z faces [ny, nx, nz+1]
    fu = np.zeros((n, n + 1, layers))
    fu[:, 1:-1] = np.where(fluid[:, 1:] & fluid[:, :-1], (U[:, 1:] + U[:, :-1]) / 2, 0)
    fu[:, 0], fu[:, -1] = U[:, 0], U[:, -1]
    fv = np.zeros((n + 1, n, layers))
    fv[1:-1] = np.where(fluid[1:] & fluid[:-1], (V[1:] + V[:-1]) / 2, 0)
    fv[0], fv[-1] = V[0], V[-1]
    fw = np.zeros((n, n, layers + 1))
    div = (fu[:, 1:] - fu[:, :-1]) / d + (fv[1:] - fv[:-1]) / d + (fw[..., 1:] - fw[..., :-1]) / dz
    idx = -np.ones(fluid.shape, int)
    idx[fluid] = np.arange(fluid.sum())
    m = int(fluid.sum())
    rows, cols, vals = [], [], []
    diag = np.zeros(m)
    J, I, K = np.nonzero(fluid)
    me = idx[J, I, K]
    for dj, di, dk, h in ((0, 1, 0, d), (0, -1, 0, d), (1, 0, 0, d), (-1, 0, 0, d), (0, 0, 1, dz), (0, 0, -1, dz)):
        j2, i2, k2 = J + dj, I + di, K + dk
        out = (j2 < 0) | (j2 >= n) | (i2 < 0) | (i2 >= n) | (k2 >= layers)
        ground = (k2 < 0)
        inside = ~out & ~ground
        nb = np.full(len(J), -1)
        nb[inside] = idx[j2[inside], i2[inside], k2[inside]]
        open_ = out & ~ground
        diag -= np.where(open_ | (nb >= 0), 1 / h ** 2, 0)
        ok = nb >= 0
        rows.append(me[ok])
        cols.append(nb[ok])
        vals.append(np.full(ok.sum(), 1 / h ** 2))
    Lap = sp.csr_matrix((np.concatenate(vals + [diag]), (np.concatenate(rows + [me]), np.concatenate(cols + [me]))), shape=(m, m))
    b = -div[fluid]
    pre = sp.diags(1 / diag)
    phi_f, _ = cg(-Lap, -b, rtol=1e-8, maxiter=4000, M=-pre)
    phi = np.zeros(fluid.shape)
    phi[fluid] = phi_f
    # u = u0 + grad(phi): interior faces between fluid cells, and the open sides and top (phi = 0 outside)
    both = fluid[:, 1:] & fluid[:, :-1]
    fu[:, 1:-1] += np.where(both, (phi[:, 1:] - phi[:, :-1]) / d, 0)
    fu[:, 0] += np.where(fluid[:, 0], (phi[:, 0] - 0) / d, 0)
    fu[:, -1] += np.where(fluid[:, -1], (0 - phi[:, -1]) / d, 0)
    both = fluid[1:] & fluid[:-1]
    fv[1:-1] += np.where(both, (phi[1:] - phi[:-1]) / d, 0)
    fv[0] += np.where(fluid[0], phi[0] / d, 0)
    fv[-1] += np.where(fluid[-1], -phi[-1] / d, 0)
    both = fluid[..., 1:] & fluid[..., :-1]
    fw[..., 1:-1] += np.where(both, (phi[..., 1:] - phi[..., :-1]) / dz, 0)
    fw[..., -1] += np.where(fluid[..., -1], -phi[..., -1] / dz, 0)
    div2 = (fu[:, 1:] - fu[:, :-1]) / d + (fv[1:] - fv[:-1]) / d + (fw[..., 1:] - fw[..., :-1]) / dz
    Uc, Vc = (fu[:, 1:] + fu[:, :-1]) / 2, (fv[1:] + fv[:-1]) / 2
    # read the wind at `height` above the ground: the lowest fluid cell whose centre is at least that high
    want = zg + height
    k = np.clip(np.ceil((want - lo) / dz - .5).astype(int), 0, layers - 1)
    k = np.maximum(k, np.argmax(fluid, 2))
    jj, ii = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    u, v = Uc[jj, ii, k], Vc[jj, ii, k]
    q = quick(site, speed10, direction, half, n, height, centre)
    scale = np.where(s0[jj, ii, k] > 1e-9, q["speed"] / np.maximum(s0[jj, ii, k], 1e-9), 1.0)    # back to the asked height
    u, v = u * scale, v * scale
    spd = np.hypot(u, v)
    return dict(q, u=u, v=v, speed=spd, speed_up=spd / np.maximum(profile(speed10, height, site.z0(X, Y)), 1e-9) - 1,
                method="detailed", residual=float(np.abs(div2[fluid]).max() / max(np.abs(div[fluid]).max(), 1e-12)),
                notes=q["notes"] + [f"Wind (detailed): {layers} layers {dz:.0f} m deep over the ground in steps, open at the sides and top"])
