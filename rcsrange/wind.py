"""Quick airflow over a whole model: pressure, lift and drag in seconds, up to Mach 0.7.

Sources and doublets lie on the surface, and a sheet of doublets trails behind each sharp trailing edge (Morino's form of
the panel method; Hess and Smith 1967, Katz and Plotkin 2001). Thin air at speed is handled by stretching the model along
the wind (Goethert). Friction, blunt areas and leading-edge vortices are added by formula and kept apart in the result.

Body axes: x to the nose, y to the left, z up. Angle of attack raises the nose; sideslip is wind from the right.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from .const import Cancelled as Stopped

QUICK_MACH = .7
HYPER = 5.0                            # from here the quick method is modified Newtonian (Lees 1955), see newtonian()
TOP = 6.7                              # fastest wind offered
PANELS = {"Quick": 1200, "Normal": 2400, "Fine": 5000}
OWN_MOST = 8000                       # most panels on the model's own surface: dense matrices of this size fit in about 2 GB
G0, R, GAMMA = 9.80665, 287.053, 1.4


# ---------------------------------------------------------------- air

@dataclass(frozen=True)
class Air:
    t: float               # K
    p: float               # Pa
    rho: float
    a: float               # speed of sound, m/s
    mu: float              # viscosity, Pa s


def atmosphere(height=0.0, warmer=0.0):
    """The International Standard Atmosphere up to 32 km, at a height in m, optionally warmer by some degrees."""
    h = 6356766 * height / (6356766 + height)
    if not -500 <= h <= 32000:
        raise ValueError("The standard atmosphere here covers heights from -500 m to 32 km")
    t, p = 288.15, 101325.0
    for base, top, rate in ((0, 11000, -.0065), (11000, 20000, 0.0), (20000, 32000, .001)):
        d = min(h, top) - base
        p *= np.exp(-G0 * d / (R * t)) if rate == 0 else ((t + rate * d) / t) ** (-G0 / (R * rate))
        t += rate * d
        if h <= top:
            break
    t += warmer
    return Air(t, float(p), float(p / (R * t)), float(np.sqrt(GAMMA * R * t)), float(1.458e-6 * t ** 1.5 / (t + 110.4)))


def wind_vector(alpha, beta=0.0):
    """Direction the air moves in body axes."""
    a, b = np.radians(alpha), np.radians(beta)
    return np.array([-np.cos(a) * np.cos(b), np.sin(b), np.sin(a) * np.cos(b)])


def wind_axes(alpha, beta=0.0):
    """Rows: drag, side force (to the left) and lift directions in body axes."""
    a = np.radians(alpha)
    d = wind_vector(alpha, beta)
    up = np.array([np.sin(a), 0, np.cos(a)])
    return np.array([d, np.cross(d, up), up])


# ---------------------------------------------------------------- the mesh it works on

@dataclass
class Body:
    V: np.ndarray
    F: np.ndarray
    src: np.ndarray                    # per face: face of the model it came from
    tails: np.ndarray                  # (k, 4): node a, node b, face above, face below at each trailing edge
    noses: np.ndarray                  # (k, 2) nodes of sharp leading edges
    sweep: np.ndarray                  # sweep of each leading edge, degrees
    area: float                        # reference area, m2
    span: float
    chord: float                       # mean aerodynamic chord
    centre: np.ndarray                 # moment reference
    wet: float
    group: np.ndarray                  # per face: the panel it belongs to
    skin: tuple = ()                   # the model as it came, (V, F)
    base: float = 0.0                  # area of blunt tails, m2
    note: list = field(default_factory=list)
    rough: object = 0.0                # m, sand-grain height of the surface, one value or one per face
    wall: object = None                # K, skin temperature likewise; None = as warm as the air makes it
    air_t: float = 220.0               # K
    lid: object = None                 # per face: True where it closes an intake or exhaust that air passes through (ducts.py)
    blow: object = None                # per face: speed of the air out through it over the wind speed, negative into the body
    lid_cp: object = None              # per face: pressure coefficient at a lid, from the duct
    jet: object = None                 # per face: (3) speed of the air along an exhaust lid over the wind speed, so it leaves along its nozzle
    duct: tuple = ()                   # (force, moment) of the air in the passages, over (dynamic pressure x area [x chord])

    def sharp(self):
        """(share of the span whose leading edge is sharp and swept by more than 45 degrees, its mean sweep in radians, its middle)."""
        on = self.sweep > 45
        p, q = self.V[self.noses[on, 0]], self.V[self.noses[on, 1]]
        w = np.abs(p[:, 1] - q[:, 1])
        if w.sum() <= 0:
            return 0.0, 0.0, self.centre
        return float(min(w.sum() / self.span, 1)), float(np.radians((self.sweep[on] * w).sum() / w.sum())), ((p + q) / 2 * w[:, None]).sum(0) / w.sum()


def closed(V, F):
    """Why this mesh cannot be put in the wind, or None."""
    a, b = F.ravel(), F[:, [1, 2, 0]].ravel()
    _, n = np.unique(np.minimum(a, b) * (int(F.max(initial=0)) + 1) + np.maximum(a, b), return_counts=True)     # one number per edge: 10 times faster than pairs
    return None if (n % 2 == 0).all() else "The surface has holes in it. Repair it in the Model tab first"


def _corners(y, v, tol):
    """Places where a line bends by more than tol (Douglas and Peucker)."""
    keep, todo = {0, len(y) - 1}, [(0, len(y) - 1)]
    while todo:
        i, j = todo.pop()
        if j - i < 2:
            continue
        d = np.abs(v[i:j + 1] - np.interp(y[i:j + 1], y[[i, j]], v[[i, j]]))
        k = i + int(d.argmax())
        if d.max() > tol:
            keep.add(k)
            todo += [(i, k), (k, j)]
    return sorted(keep)


def _slice(T, y):
    """The cut through triangles at one place along the span, as pieces from (x, z) to (x, z)."""
    d = T[..., 1] - y
    T, d = T[(d.min(1) < 0) & (d.max(1) >= 0)], d[(d.min(1) < 0) & (d.max(1) >= 0)]
    if not len(T):
        return np.zeros((0, 2, 2))
    up = d >= 0
    lone = np.where(up.sum(1) == 1, up.argmax(1), (~up).argmax(1))                # the corner alone on its side
    i = np.arange(len(T))
    out = []
    for k in (1, 2):
        j = (lone + k) % 3
        w = d[i, lone] / (d[i, lone] - d[i, j])
        out.append((T[i, lone] + w[:, None] * (T[i, j] - T[i, lone]))[:, [0, 2]])
    return np.stack(out, 1)


def _cutter(T, at):
    """Function i -> _slice(T, at[i]) for places `at` in rising order, each cut looking only at the triangles that reach it. Looking
    at every triangle for every cut took 4 minutes in grid() for 3.75 million faces (2026-12-14)."""
    y = T[..., 1]
    first, end = np.searchsorted(at, y.min(1), "right"), np.searchsorted(at, y.max(1), "right")     # cuts with min < y <= max
    n = np.maximum(end - first, 0)
    tri = np.repeat(np.arange(len(T)), n)
    cut = np.arange(len(tri)) - np.repeat(np.cumsum(n) - n, n) + np.repeat(first, n)
    tri = tri[np.argsort(cut, kind="stable")]
    stop = np.cumsum(np.bincount(cut, minlength=len(at)))
    return lambda i: _slice(T[tri[stop[i - 1] if i else 0:stop[i]]], at[i])


def _heights(seg, x):
    """Highest and lowest point of a cut at each x, nan where there is none."""
    a, b = seg[:, 0], seg[:, 1]
    lo, hi = np.minimum(a[:, 0], b[:, 0]), np.maximum(a[:, 0], b[:, 0])
    on = (x[:, None] >= lo - 1e-12) & (x[:, None] <= hi + 1e-12)
    with np.errstate(divide="ignore", invalid="ignore"):
        w = np.clip(np.nan_to_num((x[:, None] - a[:, 0]) / (b[:, 0] - a[:, 0])), 0, 1)
    z = a[:, 1] + w * (b[:, 1] - a[:, 1])
    top, low = np.where(on, z, -np.inf).max(1), np.where(on, z, np.inf).min(1)
    return np.where(on.any(1), top, np.nan), np.where(on.any(1), low, np.nan)


def grid(V, F, want):
    """The outside of a model as rows of four-sided panels from nose to tail, in pairs above and below.

    Panels that do not match across a thin wing would give it lift it does not have. Anything between the top and the
    bottom, such as a duct, is closed over. Returns (V, F, panel of each face, tails, sharp leading edges, notes)."""
    T = V[F]
    lo, hi = V.min(0), V.max(0)
    b, y0 = hi[1] - lo[1], (hi[1] + lo[1]) / 2
    nc = max(8, int(round(np.sqrt(want / 4.2))))
    ns = max(6, int(round(want / 2 / nc / 2)) * 2)
    y = np.linspace(-1, 1, 601) * .9995 * b / 2 + y0
    ends = []
    cut = _cutter(T, y)
    for i in range(len(y)):
        c = cut(i)
        ends.append((c[..., 0].max(), c[..., 0].min()) if len(c) else (np.nan, np.nan))
    ends = np.array(ends)
    ok = np.isfinite(ends[:, 0])
    if ok.sum() < 5:
        raise ValueError("This model has no width to put in the wind")
    if not ok[ok.argmax():len(ok) - ok[::-1].argmax()].all():
        raise ValueError("The quick method needs one connected model. Join the parts, or use the detailed method")
    y, ends = y[ok], ends[ok]
    tol = .004 * max(b, np.ptp(ends))
    bends = {k for e in ends.T for k in _corners(y, e, tol)}
    half = np.allclose(ends, ends[::-1], atol=tol / 4)
    if half:
        bends |= {len(y) - 1 - k for k in bends} | {len(y) // 2}
    at = [min(bends)]
    for k in sorted(bends):                                      # bends closer than half a panel count once
        if y[k] - y[at[-1]] > .35 * b / ns:
            at.append(k)
    at[-1] = max(bends)
    Y = []
    for i, j in zip(at, at[1:]):
        n = max(1, int(round((y[j] - y[i]) / b * ns)))
        u = np.linspace(0, 1, n + 1)
        if i == at[0] or j == at[-1]:                            # closer together at the tips
            first, last = i == at[0], j == at[-1]
            u = (1 - np.cos(np.pi * u)) / 2 if first and last else np.sin(np.pi / 2 * u) if last else 1 - np.cos(np.pi / 2 * u)
        Y.append(y[i] + (y[j] - y[i]) * u[:-1])
    Y = np.r_[np.concatenate(Y), y[at[-1]]]
    u = (1 - np.cos(np.linspace(0, np.pi, nc + 1))) / 2
    note, rows, tail, gap, blunt = [], [], [], False, 0.0
    cut = _cutter(T, Y)
    for i, q in enumerate(Y):
        c = cut(i)
        f, r = c[..., 0].max(), c[..., 0].min()
        chord = max(f - r, 1e-9 * b)
        top, low = _heights(c, f - chord * u)
        bad = np.isnan(top)
        if bad.any():
            gap |= bool(bad[1:-1].any())
            good = np.flatnonzero(~bad)
            top, low = np.interp(u, u[good], top[good]), np.interp(u, u[good], low[good])
        t97 = np.subtract(*_heights(c, np.array([r + .03 * chord])))[0]
        end = top[-1] - low[-1]
        tail.append(np.nan_to_num(t97 - end) / (.03 * chord) < 1.2 and end < .12 * chord)
        blunt += (end / 2) * 1.0
        top[0] = low[0] = (top[0] + low[0]) / 2
        top[-1] = low[-1] = (top[-1] + low[-1]) / 2
        rows.append((f - chord * u, np.full(nc + 1, q), top, low, end))
    if gap:
        note.append("There is open space between parts of this model seen from above. The quick method fills it in")
    m, k = len(Y), nc + 1
    X, YY, top, low = (np.array([r[i] for r in rows]) for i in range(4))
    up = np.arange(m * k).reshape(m, k)
    dn = up.copy()
    dn[:, 1:-1] = m * k + np.arange(m * (k - 2)).reshape(m, k - 2)
    P = np.vstack([np.stack([X, YY, top], -1).reshape(-1, 3), np.stack([X, YY, low], -1)[:, 1:-1].reshape(-1, 3)])
    faces, group, tails, noses, n = [], [], [], [], 0

    def quad(a, b, c, d, flip):
        nonlocal n
        tri = [t for t in ((a, b, c), (a, c, d)) if len(set(t)) == 3]
        faces.extend([t[::-1] if flip else t for t in tri])
        group.extend([n] * len(tri))
        n += 1
        return len(faces) - len(tri)
    for i in range(m - 1):                                       # x falls along a row, y rises between rows
        for j in range(nc):
            a = quad(up[i, j], up[i, j + 1], up[i + 1, j + 1], up[i + 1, j], True)
            d = quad(dn[i, j], dn[i, j + 1], dn[i + 1, j + 1], dn[i + 1, j], False)
        if tail[i] and tail[i + 1]:
            tails.append((up[i, nc], up[i + 1, nc], a, d))
        noses.append((up[i, 0], up[i + 1, 0]))
    for i, flip in ((0, False), (m - 1, True)):                  # close the tips
        for j in range(nc):
            quad(up[i, j], up[i, j + 1], dn[i, j + 1], dn[i, j], flip)
    base = sum((rows[i][4] + rows[i + 1][4]) / 2 * (Y[i + 1] - Y[i]) for i in range(m - 1))
    faces, group = np.array(faces), np.array(group)
    ok = geometry(P, faces)[2] > 1e-12 * b * b
    new = np.cumsum(ok) - 1
    tails = [(p, q, new[a], new[d]) for p, q, a, d in tails if ok[a] and ok[d]]
    return P, faces[ok], np.unique(group[ok], return_inverse=True)[1], np.array(tails, np.int64).reshape(-1, 4), np.array(noses), float(base), note


TAIL_FOLD = -.3                         # own surface: faces folding sharper than this (cosine) shed a wake when the fold points back
FILLED = .03                           # the grid may add this share of the model's volume before its own surface is used instead


def _volume(V, F):
    T = V[F]
    return abs(np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])).sum()) / 6


def split_long(V, F, h, rounds=12):
    """Edges longer than h cut in half, the faces around them cut to match, until none is longer. The surface stays closed."""
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    for _ in range(rounds):
        e = np.sort(F[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 3, 2), axis=2)
        key = e[..., 0] * len(V) + e[..., 1]
        u, inv = np.unique(key, return_inverse=True)
        inv = inv.reshape(-1, 3)
        a, b = u // len(V), u % len(V)
        L = np.linalg.norm(V[a] - V[b], axis=1)
        cut = np.zeros(len(u), bool)
        cut[inv[np.arange(len(F)), L[inv].argmax(1)]] = L[inv].max(1) > h        # the longest edge of each face that is too long
        if not cut.any():
            break
        mid = np.full(len(u), -1)
        mid[cut] = len(V) + np.arange(cut.sum())
        V = np.vstack([V, (V[a[cut]] + V[b[cut]]) / 2])
        k, out = cut[inv].sum(1), [F[cut[inv].sum(1) == 0]]
        one = np.flatnonzero(k == 1)
        j = cut[inv[one]].argmax(1)                                 # edge j runs from corner j to corner j + 1
        p, q, r = (F[one, (j + s) % 3] for s in range(3))
        m = mid[inv[one, j]]
        out += [np.c_[p, m, r], np.c_[m, q, r]]
        two = np.flatnonzero(k == 2)                               # the corner between the two cut edges cut off, the rest
        u = (~cut[inv[two]]).argmax(1)                              # in two; u is the edge left whole
        c0, c1, c2 = (F[two, (u + 1 + i) % 3] for i in range(3))
        m0, m1 = mid[inv[two, (u + 1) % 3]], mid[inv[two, (u + 2) % 3]]
        out += [np.c_[m0, c1, m1], np.c_[c0, m0, m1], np.c_[c0, m1, c2]]
        three = np.flatnonzero(k == 3)
        m0, m1, m2 = (mid[inv[three, s]] for s in range(3))
        p, q, r = F[three].T
        out += [np.c_[p, m0, m2], np.c_[m0, q, m1], np.c_[m2, m1, r], np.c_[m0, m1, m2]]
        F = np.concatenate(out)
    return V, F


HUGE, HAIRS = 200_000, (1e-4, 3e-4, 1e-3)      # own surface: models of more faces are first simplified by these shares of their size


def own_surface(V, F, want):
    """The model's own surface as panels, made lighter to about `want` faces, for models that grid() would fill in: parts with
    open space between them, fins above a wing. Each face is one panel. Returns what grid() returns."""
    import manifold3d as mf
    from .simplify import weld
    size = float(np.linalg.norm(np.ptp(V, axis=0)))
    solid = mf.Manifold(mf.Mesh(vert_properties=np.asarray(V, np.float32), tri_verts=np.asarray(F, np.uint32)))
    if solid.status() != mf.Error.NoError:
        raise ValueError(f"The model's surface could not be read as a closed solid ({solid.status().name}). Repair it in the Model tab first")
    least = 1e-6
    for hair in HAIRS if len(F) > HUGE else ():                   # simplified in steps by a hair, far less than so few panels
        solid, least = solid.simplify(hair * size), hair          # need, and every try starts from that: from 3.75 million
        if solid.num_tri() <= HUGE:                               # faces each try took over 10 s, and there are some 20
            break
    area = float(geometry(np.asarray(V, float), np.asarray(F, np.int64))[2].sum())
    h = 1.5 * np.sqrt(4 * area / np.sqrt(3) / want)                 # panels of an even size, about `want` of them
    limit = int(1.5 * want)

    made = {}

    def light(tol):
        if tol not in made:
            made.clear()
            made[tol] = solid.simplify(tol * size) if tol > 0 else solid
        return made[tol]

    def panels(tol, h):
        m = light(tol).to_mesh()
        P, T = weld(np.asarray(m.vert_properties[:, :3], float), np.asarray(m.tri_verts, np.int64), 1e-9 * size)
        used, T = np.unique(T, return_inverse=True)
        return split_long(P[used], T.reshape(-1, 3), h)
    # Simplifying a straight wing leaves slivers as long as the span; cut to panel size they multiply. So the tolerance
    # is searched against the count after cutting: the smallest tolerance whose panels number no more than the limit.
    vol = _volume(V, F)

    def fits(T, P):                                               # few enough panels, and still the model's shape
        return 0 < len(T) <= limit and abs(_volume(P, T) / vol - 1) < .1
    top = .05
    while True:                                                   # the coarsest tolerance that keeps the shape
        P, T = panels(top, h)
        if len(T) and abs(_volume(P, T) / vol - 1) < .1:
            break
        top /= 2
        if top < 1e-6:
            raise RuntimeError("The quick method could not simplify this model's surface without losing its shape")
    while len(T) > limit and h <= size:                           # even the coarsest outline is too many: larger panels
        h *= 1.25
        P, T = panels(top, h)
    if len(T) > limit:                                            # many small separate parts (struts, wheels, rivets) each
        if len(T) > OWN_MOST:                                     # keep a few panels of their own however large the panels
                                                                  # are: take more than asked, up to what the panel
            raise RuntimeError(f"The quick method cannot cut this model into fewer than {len(T)} panels, more than the "
                               f"{OWN_MOST} it can solve. Simplify the model in the Model tab, or join its small parts")
        limit = len(T)                                            # matrices can hold (the Reclaimer and Cessna, 2026-12-14)
    lo, hi = least, top
    while hi / lo > 1.15:
        mid = np.sqrt(lo * hi)
        if light(mid).num_tri() > limit:                          # cutting only adds to them
            lo = mid
            continue
        Pm, Tm = panels(mid, h)
        if fits(Tm, Pm):
            hi, P, T = mid, Pm, Tm
        else:
            lo = mid
    if (np.cross(P[T[:, 0]], P[T[:, 1]]) * P[T[:, 2]]).sum() < 0:
        T = T[:, ::-1]
    _, n, a = geometry(P, T)
    ok = a > 1e-12 * size * size
    T, n = T[ok], n[ok]
    E = edges_of(P, T)
    fold = (n[E[:, 2]] * n[E[:, 3]]).sum(1) < TAIL_FOLD           # faces that meet at a wedge sharper than about 70 degrees
    s = n[E[:, 2]] + n[E[:, 3]]
    s /= np.maximum(np.linalg.norm(s, axis=1), 1e-12)[:, None]
    back = np.array([-1.0, 0, 0])
    tails = []
    for a_, b_, f, g in E[fold & (s[:, 0] < -.3)]:                 # trailing edges, swept ones too: the wedge points back.
        w = np.cross(P[b_] - P[a_], back)                         # the wake leaves them, facing the face above
        tails.append((a_, b_, f, g) if n[f] @ w >= n[g] @ w else (a_, b_, g, f))
    noses = E[fold & (s[:, 0] > .3)][:, :2]
    note = [f"There is open space between parts of this model. The quick method used the model's own surface ({len(T)} panels) "
            "rather than filling the space in. It is less exact on thin wings than the usual grid"]
    return P, T, np.arange(len(T)), np.array(tails, np.int64).reshape(-1, 4), noses.reshape(-1, 2), 0.0, note


def edges_of(V, F):
    """(node a, node b, face left of a->b, face right) for every edge shared by two faces."""
    E = F[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    f = np.repeat(np.arange(len(F)), 3)
    s = np.sort(E, axis=1)
    order = np.lexsort((s[:, 1], s[:, 0]))
    s, E, f = s[order], E[order], f[order]
    k = np.flatnonzero((s[1:] == s[:-1]).all(1))
    return np.c_[E[k], f[k], f[k + 1]]


def nearest_face(V, F, X, n):
    """The face of the model under each point, facing the same way."""
    from scipy.spatial import cKDTree
    c, m, a = geometry(V, F)
    P = V[F]
    w = np.array([[4, 1, 1], [1, 4, 1], [1, 1, 4], [2, 2, 2], [6, 0, 0], [0, 6, 0], [0, 0, 6]]) / 6
    big, of = np.arange(len(F)), np.arange(len(F))
    if len(F) > HUGE:                                             # faces too small to matter get their middle only
        big = np.flatnonzero(np.ptp(P, axis=1).max(1) > .002 * np.ptp(V, axis=0).max())
        of = np.r_[np.tile(big, len(w)), np.setdiff1d(of, big)]
    else:
        of = np.tile(of, len(w))
    S = np.concatenate([np.einsum("kj,fjd->kfd", w, P[big]).reshape(-1, 3), c[of[len(w) * len(big):]]])
    k = min(24, len(S))
    d, i = cKDTree(S).query(X, k=k)
    d, f = d.reshape(len(X), -1), of[i].reshape(len(X), -1)
    return f[np.arange(len(X)), np.argmin(d * (1.02 - (m[f] * n[:, None]).sum(-1)), axis=1)]


def geometry(V, F):
    P = V[F]
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    a = np.linalg.norm(n, axis=1)
    return P.mean(1), n / np.maximum(a, 1e-300)[:, None], a / 2


def wingless(V, F):
    """The area seen from the front (m²) of a model without wings (`model.heading`: a vehicle or no clear kind), and not a
    lone wing, whose span is over twice its length, else
    None: its coefficients then use the area seen from above, as for aircraft (ROADMAP 0.2: shapes that are not deltas)."""
    from .model import heading
    kind = heading(V, F).kind
    size = np.ptp(V, axis=0)
    if kind not in ("vehicle", "none") or size[1] > 2 * size[0]:     # a wing on its own keeps its plan
        return None
    _, n, a = geometry(V, F)
    return float(.5 * np.abs(n[:, 0]) @ a) or None


def reference(V, F):
    """(area seen from above, span, mean aerodynamic chord, moment reference), from the outline seen from above."""
    lo, hi = V.min(0), V.max(0)
    b = hi[1] - lo[1]
    y = lo[1] + b * (np.arange(200) + .5) / 200
    front, back = np.full(200, -np.inf), np.full(200, np.inf)
    for i in range(3):
        for s in range(0, len(F), 500_000):                         # in parts, to keep memory down
            A, B = V[F[s:s + 500_000, i]], V[F[s:s + 500_000, (i + 1) % 3]]
            first = np.searchsorted(y, np.minimum(A[:, 1], B[:, 1]), "left")       # the lines each edge reaches, and only those
            n = np.where(A[:, 1] == B[:, 1], 0, np.searchsorted(y, np.maximum(A[:, 1], B[:, 1]), "right") - first)
            e = np.repeat(np.arange(len(A)), n)
            k = np.arange(len(e)) - np.repeat(np.cumsum(n) - n, n) + first[e]
            w = (y[k] - A[e, 1]) / (B[e, 1] - A[e, 1])
            x = A[e, 0] + w * (B[e, 0] - A[e, 0])
            np.maximum.at(front, k, x)
            np.minimum.at(back, k, x)
    c = np.maximum(np.where(np.isfinite(front), front - back, 0), 0)
    s = c.sum() * b / 200
    if s <= 0:
        raise ValueError("The model has no area seen from above")
    mac = (c ** 2).sum() * b / 200 / s
    x = ((np.where(c > 0, front, 0) - .25 * c) * c).sum() / c.sum()
    return float(s), float(b), float(mac), np.array([x, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2])


OWN_TAIL = .1                           # ... and this share where the panels are the model's own faces: shorter runs there are the rims
                                      # of a fin's blunt rear edge, struts and fairings, whose wakes a few centimetres apart
                                      # cancelled at strengths of +-590 (a wing: 1 to 3) on the Cessna 172 (user, 2026-12-14)
SHORTEST_TAIL = .02                   # a run of trailing edge must span at least this share of the model's span to shed a wake


LEAST_EFFICIENCY = .3                   # span efficiency below which the wake's drag due to lift is not believed
WAKE_STEADIER = .75                   # on a model's own faces the lift is the wake's while the skin's is within this share of it
WAKE_TRUSTED = .5                     # the wake's drag is used while skin and wake lift agree within this share


def oswald(aspect, sweep=0.0):
    """Oswald's span efficiency from the aspect ratio and the leading-edge sweep (radians): Raymer, Aircraft Design: A
    Conceptual Approach, the estimates for straight and swept wings (eq. 12.48 and 12.49 in the 5th ed.; page to be
    checked against the book). Straight below 30 degrees of sweep, swept above, as Raymer gives them."""
    a = max(float(aspect), .5)
    e = 1.78 * (1 - .045 * a ** .68) - .64 if sweep < np.radians(30) else 4.61 * (1 - .045 * a ** .68) * np.cos(sweep) ** .15 - 3.1
    return float(np.clip(e, .3, 1.0))


def real_tails(P, tails, span, least=SHORTEST_TAIL):
    """Trailing edges that shed a wake: connected runs whose extent across the stream (in y and z) is at least
    SHORTEST_TAIL of the span. On a detailed model the sharp backward wedges also include tiny fragments (steps, fairing
    ends, antennas). Nothing spans them, so the solution gives them huge circulation, and their own end vortices then
    dominate the drag due to lift: on the Cessna 172 two strips 1.6 mm long gave a drag coefficient near 12,000
    (2026-12-14). Wakes shed only from real trailing edges, as in panel codes generally."""
    tails = np.asarray(tails, np.int64).reshape(-1, 4)
    if not len(tails):
        return tails
    lab = tail_runs(tails)
    keep = np.zeros(len(tails), bool)
    for j in np.unique(lab):
        run = lab == j
        X = P[tails[run, :2].ravel()][:, 1:]
        keep[run] = float(np.ptp(X, axis=0).max()) >= least * span
    return tails[keep]


def tail_runs(tails):
    """The number of the connected run each trailing edge belongs to."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    nodes, ends = np.unique(tails[:, :2], return_inverse=True)
    ends = ends.reshape(-1, 2)
    k = len(tails)
    link = coo_matrix((np.ones(2 * k), (np.r_[np.arange(k), np.arange(k)], ends.ravel(order="F") + k)),
                         shape=(k + len(nodes), k + len(nodes)))
    return connected_components(link, directed=False)[1][:k]


FIN_GAP = .05                         # pieces of a fin's trailing edge closer than this share of the span belong to one fin


def fin_tails(P, T, found, kept, span):
    """One whole trailing edge for each upright fin whose rear edge is broken into pieces too short to shed a wake, on a
    model's own faces (ROADMAP 0a). The pieces are the upright runs in `found` and the rims of upright blunt strips. From
    the lowest to the highest node of a fin's pieces, the shortest way along panel edges is taken, where an edge that is no
    piece counts three times: one line, since a wake from each rim of a blunt edge cancels the other at huge strengths.
    Fins that `kept` already has are left alone."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components, dijkstra
    from scipy.spatial import cKDTree
    from .model import blunt_edges
    _, n, _ = geometry(P, T)
    E = edges_of(P, T)
    d = np.abs(P[E[:, 1]] - P[E[:, 0]])
    upright = d[:, 2] > 2 * d[:, 1]
    key = lambda e: np.minimum(e[:, 0], e[:, 1]) * len(P) + np.maximum(e[:, 0], e[:, 1])
    strip = np.zeros(len(T), bool)
    for s in blunt_edges(P, T):
        if abs(s["a"][2]) > .7:
            strip[s["faces"]] = True
    piece = np.isin(key(E), key(found)) if len(found) else np.zeros(len(E), bool)
    piece |= strip[E[:, 2]] != strip[E[:, 3]]                     # the rims of a blunt strip
    at = np.flatnonzero(piece & upright)
    if not len(at):
        return kept
    mid = (P[E[at, 0]] + P[E[at, 1]]) / 2
    reach = FIN_GAP * span + d[at].max(1) / 2
    pairs = cKDTree(mid).query_pairs(2 * reach.max(), output_type="ndarray").reshape(-1, 2)
    pairs = pairs[np.linalg.norm(mid[pairs[:, 0]] - mid[pairs[:, 1]], axis=1) < reach[pairs[:, 0]] + reach[pairs[:, 1]] - FIN_GAP * span]
    lab = connected_components(sp.coo_matrix((np.ones(len(pairs)), pairs.T), (len(at), len(at))), directed=False)[1]
    long = np.linalg.norm(P[E[:, 1]] - P[E[:, 0]], axis=1) * np.where(piece, 1.0, 3.0) + 1e-12 * span
    back, add = np.array([-1.0, 0, 0]), []
    done = P[kept[:, :2]].mean(1) if len(kept) else np.zeros((0, 3))
    where = {int(k): i for i, k in enumerate(key(E))}
    for j in np.unique(lab):
        nodes = np.unique(E[at[lab == j], :2])
        X = P[nodes]
        lo, hi = nodes[np.argmin(X[:, 2])], nodes[np.argmax(X[:, 2])]
        tall = P[hi, 2] - P[lo, 2]
        if tall < OWN_TAIL * span or np.ptp(X[:, 1]) > .5 * tall:
            continue
        a, b = X.min(0) - FIN_GAP * span, X.max(0) + FIN_GAP * span
        if ((done > a) & (done < b)).all(1).any() and _upright_length(P, kept, a, b) > .5 * tall:
            continue
        near = ((P > a) & (P < b)).all(1)
        e = np.flatnonzero(near[E[:, 0]] & near[E[:, 1]])
        g = sp.csr_matrix((long[e], (E[e, 0], E[e, 1])), (len(P), len(P)))
        far, before = dijkstra(g, False, lo, return_predecessors=True)
        if not np.isfinite(far[hi]):
            continue
        v = hi
        while v != lo:
            u = before[v]
            a_, b_, f, h = E[where[int(min(u, v)) * len(P) + int(max(u, v))]]
            w = np.cross(P[b_] - P[a_], back)
            add.append((a_, b_, f, h) if n[f] @ w >= n[h] @ w else (a_, b_, h, f))
            v = u
    if not add:
        return kept
    add = np.array(add, np.int64)
    return np.r_[kept, add[~np.isin(key(add), key(kept))]] if len(kept) else add


def _upright_length(P, tails, a, b):
    """How much height the trailing edges inside a box cover."""
    p, q = P[tails[:, 0]], P[tails[:, 1]]
    on = (((p + q) / 2 > a) & ((p + q) / 2 < b)).all(1) & (np.abs(q - p)[:, 2] > 2 * np.abs(q - p)[:, 1])
    return float(np.abs(q - p)[on, 2].sum())


MARK_NEAR = .02                       # a panel edge within this share of the chord of a marked edge takes its mark


def marked_tails(P, T, tails, marks, mac):
    """Trailing edges with the user's marks (user, 2026-12-14, as VSPAERO and FlightStream allow): every panel edge along a
    segment marked "tail" sheds a wake as well, and none along one marked "not". marks: dict(tail=[[a, b], ...],
    not=[[a, b], ...]) of segments in the model's metres, so they stay valid when the panels are made again."""
    if not marks or not (marks.get("tail") or marks.get("not")):
        return tails
    E = edges_of(P, T)
    a, b = P[E[:, 0]], P[E[:, 1]]

    def along(segs, a, b):
        """Panel edges lying along any of the segments: both ends within MARK_NEAR chords of one."""
        segs = np.asarray(segs, float).reshape(-1, 2, 3)
        out = np.zeros(len(a), bool)
        tol = MARK_NEAR * mac
        for p, q in segs:
            d = q - p
            L = max(float(d @ d), 1e-300)

            def dist(x):
                t = np.clip((x - p) @ d / L, 0, 1)
                return np.linalg.norm(x - (p + t[:, None] * d), axis=1)
            e = b - a
            same = np.abs(e @ d) >= .9 * np.linalg.norm(e, axis=1) * np.sqrt(L)       # running along it, not across
            out |= (dist(a) < tol) & (dist(b) < tol) & same
        return out
    tails = np.asarray(tails, np.int64).reshape(-1, 4)
    if marks.get("not") and len(tails):
        tails = tails[~along(marks["not"], P[tails[:, 0]], P[tails[:, 1]])]
    if marks.get("tail"):
        _, n, _ = geometry(P, T)
        have = {tuple(sorted(x)) for x in tails[:, :2].tolist()}
        back = np.array([-1.0, 0, 0])
        add = []
        folded = (n[E[:, 2]] * n[E[:, 3]]).sum(1) < .5        # the surface turns by 60 degrees or more there: an edge
        for a_, b_, f, g in E[along(marks["tail"], a, b) & folded]:
            if tuple(sorted((int(a_), int(b_)))) in have:
                continue
            w = np.cross(P[b_] - P[a_], back)             # the face above first, as for the edges found
            add.append((a_, b_, f, g) if n[f] @ w >= n[g] @ w else (a_, b_, g, f))
        if add:
            tails = np.r_[tails, np.array(add, np.int64).reshape(-1, 4)]
    return tails


def prepare(V, F, want=2400, centre=None, marks=None):
    """The model made ready for the wind. marks: trailing edges marked by hand (`marked_tails`)."""
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    why = closed(V, F)
    if why:
        raise ValueError(why)
    if (np.cross(V[F[:, 0]], V[F[:, 1]]) * V[F[:, 2]]).sum() < 0:
        F = F[:, ::-1]
    s, b, mac, ref = reference(V, F)
    frontal = wingless(V, F)
    try:
        Q, T, group, tails, front, base, note = grid(V, F, want)
        own = _volume(Q, T) > (1 + FILLED) * _volume(V, F)       # the grid closed over open space between parts
    except ValueError as e:
        if "one connected model" not in str(e):
            raise
        own = True
    if own:
        # the model's own faces line up less well than the grid's strips, so twice the panels for the same accuracy
        # (two wings 0.6 chord apart: 1,700 panels gave 0.27, 3,500 gave 0.42, 7,100 gave 0.44); capped for memory
        Q, T, group, tails, front, base, note = own_surface(V, F, min(2 * want, OWN_MOST))
    found, tails = tails, real_tails(Q, tails, b, OWN_TAIL if own else SHORTEST_TAIL)
    if own:
        tails = fin_tails(Q, T, np.asarray(found, np.int64).reshape(-1, 4), tails, b)
    tails = marked_tails(Q, T, tails, marks, mac)
    c, n, a = geometry(Q, T)
    # leading edges: sharp where the faces of the model itself meet at less than 60 degrees there
    E = edges_of(V, F)
    m = geometry(V, F)[1]
    fold = E[(m[E[:, 2]] * m[E[:, 3]]).sum(1) < -.5]
    p, q = V[fold[:, 0]], V[fold[:, 1]]
    L = np.linalg.norm(q - p, axis=1)
    w = np.linspace(0, 1, 60)[None, :, None]
    line = (p[:, None] * (1 - w) + q[:, None] * w).reshape(-1, 3)
    mid = (Q[front[:, 0]] + Q[front[:, 1]]) / 2
    if len(line):
        from scipy.spatial import cKDTree
        sharp = cKDTree(line).query(mid)[0] < .01 * mac + np.repeat(L, 1).max() / 60
    else:
        sharp = np.zeros(len(mid), bool)
    d = Q[front[:, 1]] - Q[front[:, 0]]
    lean = np.degrees(np.arctan2(np.abs(d[:, 0]), np.abs(d[:, 1])))
    body = Body(Q, T, nearest_face(V, F, c, n), tails, front[sharp], lean[sharp], s, b, mac,
                ref if centre is None else np.asarray(centre, float), float(geometry(V, F)[2].sum()), group, (V, F), base, note)
    if frontal:
        body = replace(body, area=frontal)
        note.append(f"A body without wings: its coefficients use the area seen from the front, {frontal:.3g} m², "
                    "as published figures for cars, balls and bodies of revolution do")
    up = np.abs(m[:, 1]) > .8
    side, seen = geometry(V, F)[2][up] @ np.abs(m[up, 1]), a @ np.abs(n[:, 1])
    if side > 1.25 * seen + .02 * s:
        note.append("Upright fins or side walls are partly left out by the quick method. Use the detailed method for sideslip")
    if not len(tails):
        note.append("No sharp trailing edge was found, so this method gives no lift. Use the detailed method")
    return body


# ---------------------------------------------------------------- panels

def _influence(V, F, X, group, source=True, block=400):
    """Potential at X, over 4 pi, from panels of unit doublet and unit source strength. group: the panel of each face."""
    import scipy.sparse as sp
    P = V[F]
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    n /= np.linalg.norm(n, axis=1)[:, None]
    e = np.roll(P, -1, 1) - P
    L = np.linalg.norm(e, axis=2)
    out = np.cross(e, n[:, None]) / np.maximum(L, 1e-300)[..., None]          # in the face, away from it
    join = sp.csr_matrix((np.ones(len(F)), (np.arange(len(F)), group)))
    D, S = np.empty((len(X), join.shape[1])), np.empty((len(X), join.shape[1])) if source else None
    for s in range(0, len(X), block):
        r = P[None] - X[s:s + block, None, None]
        R = np.sqrt((r ** 2).sum(-1))
        a, b, c = r[:, :, 0], r[:, :, 1], r[:, :, 2]
        top = (a * np.cross(b, c)).sum(-1)
        low = R.prod(-1) + (a * b).sum(-1) * R[..., 2] + (b * c).sum(-1) * R[..., 0] + (a * c).sum(-1) * R[..., 1]
        om = 2 * np.arctan2(top, low)                            # solid angle, positive seen from inside
        D[s:s + block] = om @ join
        if source:
            R2 = np.roll(R, -1, 2)
            Q = np.log((R + R2 + L) / np.maximum(R + R2 - L, 1e-300))
            S[s:s + block] = (((r * out[None]).sum(-1) * Q).sum(-1) - (a * n[None]).sum(-1) * om) @ join
    return D / (4 * np.pi), S / (4 * np.pi) if source else None


def turned(n, axis, deg):
    a, k = np.atleast_1d(np.radians(deg))[:, None], np.asarray(axis, float) / np.linalg.norm(axis)
    return n * np.cos(a) + np.cross(k, n) * np.sin(a) + np.outer(n @ k, k) * (1 - np.cos(a))


@dataclass
class Control:
    """A movable piece of a trailing edge: the last part of the chord between two places along the span (shares of half the span)."""
    name: str = "Flap"
    inner: float = .5
    outer: float = .9
    chord: float = .25
    angle: float = 0.0                 # degrees, trailing edge down
    opposite: bool = False             # the other side moves the other way
    limit: float = 25.0
    trim: bool = True                  # may be used to hold the nose
    pieces: tuple = ()                 # for faces marked on the model: its moving pieces (surfaces.Panel), in place of the shares


def control_faces(body, k):
    """[(faces, share of each that moves, hinge, degrees with the trailing edge down)]"""
    if k.pieces:
        out = []
        for p in k.pieces:
            b = (np.array([[i, j, 4 - i - j] for i in range(5) for j in range(5 - i)]) * .94 + .08) / 4.24        # places spread over a face
            share = p.holds(np.einsum("kj,fjd->fkd", b, body.V[body.F])).mean(1)
            f = np.flatnonzero(share)
            out.append((f, share[f], p.hinge, -k.angle if k.opposite and p.side < 0 else k.angle))
        return out
    c, _, _ = geometry(body.V, body.F)
    if not len(body.tails):
        return []
    mid = body.V[body.tails[:, :2]].mean(1)
    y0 = body.centre[1]
    y = np.abs(c[:, 1] - y0) / (body.span / 2)
    tail = mid[np.argmin(np.abs(c[:, None, 1] - mid[None, :, 1]) + 1e-3 * np.abs(c[:, None, 2] - mid[None, :, 2]), axis=1)]
    local = _chords(body, c[:, 1])
    f = np.flatnonzero((y >= k.inner) & (y <= k.outer) & (c[:, 0] < tail[:, 0] + k.chord * local))
    other = k.opposite & (c[f, 1] < y0)
    return [(q, np.ones(len(q)), np.array([0, 1.0, 0]), d) for q, d in ((f[~other], k.angle), (f[other], -k.angle)) if len(q)]


def _chords(body, y):
    """Chord seen from above at places along the span."""
    g = np.linspace(body.V[:, 1].min(), body.V[:, 1].max(), 41)
    c = np.zeros(40)
    P = body.V[body.F]
    lo, hi = P[..., 1].min(1), P[..., 1].max(1)
    for i in range(40):
        on = (hi >= g[i]) & (lo <= g[i + 1])
        if on.any():
            c[i] = np.ptp(P[on][..., 0])
    return np.interp(y, (g[1:] + g[:-1]) / 2, c)


@dataclass
class Result:
    alpha: float
    beta: float
    mach: float
    cp: np.ndarray                     # per face of the body
    flow: np.ndarray                   # air velocity at each face over the wind speed
    force: np.ndarray                  # total force over (dynamic pressure x area), body axes
    moment: np.ndarray                 # about the body's centre, over (dynamic pressure x area x chord), body axes
    parts: dict                        # drag by cause
    lift: float
    drag: float
    side: float
    pitch: float                       # positive nose up, over the chord
    roll: float                        # positive right wing down, over the span
    yaw: float                         # positive nose right, over the span
    vortex: float = 0.0
    method: str = "Quick"
    note: list = field(default_factory=list)
    hinge: dict = field(default_factory=dict)      # turning force at the hinges of each marked control surface, over dynamic pressure, m3


def finish(body, alpha, beta, mach, cp, flow, F, M, parts, vortex=0.0, method="Quick", note=()):
    ax = wind_axes(alpha, beta)
    d, s, l = ax @ F
    return Result(alpha, beta, mach, cp, flow, F, M, parts, float(l), float(d), float(s), float(-M[1]), float(M[0] * body.chord / body.span),
                  float(-M[2] * body.chord / body.span), vortex, method, list(note))


def isentropic(v2, mach):
    """Pressure coefficient from the local speed squared over the wind's."""
    if mach < .01:
        return 1 - v2
    g = GAMMA
    t = np.maximum(1 + (g - 1) / 2 * mach ** 2 * (1 - v2), .02)
    return 2 / (g * mach ** 2) * (t ** (g / (g - 1)) - 1)


RECOVERY = .71 ** (1 / 3)             # share of the speed's warmth that turbulent air gives a wall


def skin(re, mach=0.0, rough=0.0, wall=None, air_t=220.0, local=False):
    """Friction coefficient of turbulent air over a flat plate, mean over its length, or at its end with local.

    Prandtl and Schlichting for smooth walls and the fully rough formula for grains of height rough (over the length); the
    larger governs. Both are read at Eckert's reference temperature. wall: its temperature in K; None is a wall that has
    warmed until it takes no more heat. air_t: air temperature in K.
    """
    gain = RECOVERY * (GAMMA - 1) / 2 * np.asarray(mach, float) ** 2
    ratio = 1 + gain if wall is None else np.asarray(wall, float) / air_t
    t = np.maximum(.5 * (ratio + 1) + .22 * gain, .3)                              # reference temperature over air temperature
    thick = t ** 1.5 * (air_t + 110.4) / (t * air_t + 110.4)                       # viscosity there over that of the air
    re = np.maximum(np.asarray(re, float) / (t * thick), 1e4)
    grain = np.log10(1 / np.clip(rough, 1e-12, 1e-2))
    if local:
        smooth, coarse = (2 * np.log10(re) - .65) ** -2.3, (2.87 + 1.58 * grain) ** -2.5
    else:
        smooth, coarse = .455 / np.log10(re) ** 2.58, (1.89 + 1.62 * grain) ** -2.5
    return np.maximum(smooth, coarse) / t


BASE = -.2                             # pressure behind blunt areas below the speed of sound. An estimate
STEEP = .5                             # faces turned more than 30 degrees away from the wind are taken as separated


def extra_drag(body, alpha, beta, mach, re, cp):
    """Friction and blunt-area drag by formula, as two forces over (dynamic pressure x area), and the pressure they leave."""
    c, n, a = geometry(body.V, body.F)
    d = wind_vector(alpha, beta)
    t = d - n * (n @ d)[:, None]
    speed = np.clip(1 - cp, 0, 3)
    gone = n @ d > STEEP
    if body.lid is not None:                                      # a lid is an opening, with no skin
        gone = gone & ~body.lid
        speed = np.where(body.lid, 0, speed)
    f = (skin(re, mach, np.asarray(body.rough) / body.chord, body.wall, body.air_t) * np.where(gone, 0, speed) * a / body.area)[:, None] * t
    low = BASE if mach < 1 else max(-1 / (GAMMA / 2 * mach ** 2) * .6, BASE)
    less = np.where(gone, np.minimum(low - cp, 0), 0)
    b = -(less * a / body.area)[:, None] * n
    return f, b, np.where(gone, np.minimum(cp, low), cp)


def lift_kept(body, re, mach):
    """Share of the attached lift left once friction is counted, and a sentence that says so."""
    from . import section
    none = "Lift lost to friction is not counted: "
    if not np.isfinite(re):
        return 1.0, none + "the air was given no friction"
    if not len(body.tails):
        return 1.0, none + "the model has no sharp trailing edge"
    if body.sharp()[0] > .7:
        return 1.0, none + "vortices over sharp, swept edges carry much of the lift here"
    try:
        P, chord, _ = section.cut(*body.skin, body.centre[1] + .25 * body.span)
        small = section._zero(P) + np.array([1.5, 2.0, 2.5])       # further up, pressure and friction do not always settle
        k = float(np.median([r["cl"] / r["cl_smooth"] for r in section.analyse(P, small, max(re * chord / body.chord, 2e5), min(mach, .6), True)]))
    except (ValueError, ZeroDivisionError, np.linalg.LinAlgError):
        return 1.0, none + "no wing section could be cut from the model"
    if not .6 < k <= 1.02:
        return 1.0, none + "the wing section could not be calculated with friction"
    long = body.span ** 2 / body.area
    k = min(k, 1.0)
    k = k * (1 + 2 / long) / (1 + 2 * k / long)                   # a short wing feels a weaker section less (lifting line)
    return float(k), f"Friction takes away {100 * (1 - k):.0f}% of the lift, from the wing section at a quarter of the span"


def wake_strips(body, fn):
    """The wake as strips running straight back: one from each trailing edge, and one across the body wherever the wake
    of a wing ends at the body and the wake of another wing starts on its far side (a wing through a fuselage). Without
    that bridge each wing root sheds a vortex of the whole wing's strength along the body, which pulls the skin beside it
    down to impossible pressures and halves the lift. Returns (the two front corners of each strip (s, 2, 3), strip strength per jump at each
    trailing edge (s, k), the corners again as the wake meets far behind (s, 2, 3)), each strip facing (b - a) x back."""
    t = body.tails
    k = len(t)
    if not k:
        return np.zeros((0, 2, 3)), np.zeros((0, 0)), np.zeros((0, 2, 3))
    back = np.array([-1.0, 0, 0])
    V = body.V
    d = V[t[:, 1]] - V[t[:, 0]]
    s = np.sign((np.cross(d, back) * fn[t[:, 2]]).sum(1))      # the jump is taken towards the face above
    s[s == 0] = 1
    strips, rows = list(V[t[:, :2]]), [np.eye(k)[i] * s[i] for i in range(k)]
    flat = list(strips)                                           # far behind, where the wake has joined up
    out = np.stack([d, -d], 1) / np.maximum(np.linalg.norm(d, axis=1), 1e-300)[:, None, None]   # from each end along its edge
    # Runs are traced through thin edges only: a wing's trailing edge is a wedge of 30 degrees or less. Duller folds that
    # also pass as trailing edges, where a wing meets the body, would otherwise join a wing root to the body.
    thin = (fn[t[:, 2]] * fn[t[:, 3]]).sum(1) < -.85
    ends = []                                                     # (tail, end, node) where a run of trailing edges stops
    for i in np.flatnonzero(thin):
        for e in (0, 1):
            v = t[i, e]
            if ((t[thin, :2] == v).sum() == 1):
                ends.append((int(i), e, int(v)))
    pairs = []
    for x, (i, e, u) in enumerate(ends):
        for j, f, v in ends[x + 1:]:
            g = V[v] - V[u]
            L = np.linalg.norm(g)
            # a bridge goes across, from the end of one run to the end of another that lies beyond it
            if i != j and u != v and abs(g[1]) > .9 * L and out[i, e] @ g < 0 and out[j, f] @ g > 0:
                pairs.append((L, i, u, j, v))
    if pairs:
        c, _, a = geometry(V, body.F)
        reach = 2 * np.sqrt(np.median(a))                         # about two panels' width
    used = set()
    for _, i, u, j, v in sorted(pairs):
        if u in used or v in used:
            continue
        X = V[u] + np.linspace(0, 1, 11)[1:-1, None] * (V[v] - V[u])
        near = np.sqrt(((X[:, None] - c[None]) ** 2).sum(-1).min(1)) < reach
        D, _ = _influence(V, body.F, X, np.zeros(len(body.F), np.int64), False)
        if not (near | (np.abs(D[:, 0]) > .5)).all():             # the gap is open air, not the body
            continue
        used |= {u, v}
        n = np.cross(V[v] - V[u], back)
        row = np.zeros(k)
        for m in (i, j):                                          # half of each wing's jump, turned to face this strip
            row[m] += .5 * s[m] * (1 if n @ np.cross(d[m], back) >= 0 else -1)
        # The bridge runs just under the body rather than through it: a sheet along the skin, or crossing it where the belly
        # rises behind, makes the panels it passes meet a jump in the air's potential between neighbours. Lower than that
        # is worse, because the step down from each wing's wake is itself a pair of vortices beside the body: with the
        # bridge 0.003, 0.08, 0.3 and 0.9 m under the belly of testplane.stl, the lift from the skin was 82, 79, 72 and
        # 59% of the lift from the wake.
        lo, hi = sorted((V[u, 1], V[v, 1]))
        under = (c[:, 1] > lo) & (c[:, 1] < hi) & (c[:, 0] < max(V[u, 0], V[v, 0]))
        z = min(V[u, 2], V[v, 2], V[body.F[under]][..., 2].min() if under.any() else np.inf) - .01 * reach
        strips.append(np.array([[V[u, 0], V[u, 1], z], [V[v, 0], V[v, 1], z]]))
        flat.append(V[[u, v]])
        rows.append(row)
    return np.array(strips).reshape(-1, 2, 3), np.array(rows), np.array(flat).reshape(-1, 2, 3)


LOOSE = 1.02                            # weight of a folded panel against its neighbours' mean: above 1, so a patch of them alone settles at 0


class Quick:
    """The panel method for one body at one speed. Angles and controls can then be changed cheaply."""

    def __init__(self, body: Body, mach=0.0, progress=None, stop=None):
        from scipy.linalg import lu_factor
        if mach > QUICK_MACH + 1e-9:
            raise ValueError("The quick method stops at Mach 0.7, because it cannot show shock waves. Use the detailed method")
        self.body, self.mach, self.beta = body, float(mach), float(np.sqrt(1 - mach ** 2))
        self._kept = {}
        self.fc, self.fn, self.fa = geometry(body.V, body.F)
        self.group = g = body.group                               # faces are drawn; panels, one or two faces each, are solved
        m = int(g.max()) + 1
        self.a = np.bincount(g, self.fa, m)
        self.c = np.stack([np.bincount(g, self.fc[:, k] * self.fa, m) for k in range(3)], 1) / self.a[:, None]
        self.n = np.stack([np.bincount(g, self.fn[:, k] * self.fa, m) for k in range(3)], 1)
        self.n /= np.maximum(np.linalg.norm(self.n, axis=1), 1e-300)[:, None]
        self.tails = np.c_[body.tails[:, :2], g[body.tails[:, 2:]].reshape(-1, 2)]
        self.blow = np.zeros(m) if body.blow is None else np.bincount(g, np.asarray(body.blow) * self.fa, m) / self.a
        squeeze = np.array([1 / self.beta, 1, 1])
        V = body.V * squeeze
        X = self.c * squeeze - 1e-6 * np.sqrt(self.a)[:, None] * self.n          # just inside
        self.k = np.sqrt((self.n ** 2 * [self.beta ** 2, 1, 1]).sum(1))
        A, self.S = _influence(V, body.F, X, g)
        np.fill_diagonal(A, .5)                                   # a slightly twisted panel can leave its middle outside
        self.own = m == len(body.F)                               # panels from own_surface: one face each
        self.folded = self._folded(A, X, squeeze) if self.own else np.zeros(m, bool)               # the grid never folds
        if self.folded.any():
            A[self.folded] = self._beside()[self.folded]
        if stop and stop():
            raise Stopped
        self.strips, self.mix, self.far = wake_strips(body, self.fn)
        if len(body.tails):
            self.W = self._wake(X, squeeze)
            np.add.at(A.T, self.tails[:, 2], self.W.T)
            np.add.at(A.T, self.tails[:, 3], -self.W.T)
        self.lu = lu_factor(A, check_finite=False)
        self._fit()
        if progress:
            progress(1.0)

    def _wake(self, X, squeeze):
        """What a unit jump at each trailing edge adds to the potential at X, through its strip of wake."""
        p, q = self.strips[:, 0] * squeeze, self.strips[:, 1] * squeeze
        back = np.array([-60 * max(self.body.chord, self.body.span), 0, 0])
        k = len(p)
        i = np.arange(k)
        T = np.concatenate([np.c_[i, i + k, i + 3 * k], np.c_[i, i + 3 * k, i + 2 * k]])
        W = _influence(np.concatenate([p, q, p + back, q + back]), T, X, np.tile(i, 2), False)[0] @ self.mix
        W[self.folded] = 0
        return W

    def _folded(self, A, X, squeeze):
        """Panels with no clear inside behind them: where a model made lighter folds over itself or two sheets lie on each other.
        The panels of a closed surface add up to 1 at a point inside it, and to 0 or 2 at such a place, where the condition the
        method solves means nothing. On the Cessna 172 these were 118 of 7,076 panels, 0.65% of its skin; they left the equations
        close to unsolvable, and lift fell as the nose went up (user, 2026-12-14)."""
        from scipy.spatial import cKDTree
        out = np.abs(A.sum(1) - 1) > .2
        c, size = self.c * squeeze, np.sqrt(self.a)
        d, j = cKDTree(c).query(c, k=min(6, len(c)))               # a sheet with no thickness: a panel facing the other way on it
        flat = (np.abs(np.einsum("ikx,ix->ik", c[j] - c[:, None], self.n)) < .002 * size[:, None]) & (d < .5 * size[:, None])
        return out | (flat & (np.einsum("ikx,ix->ik", self.n[j], self.n) < -.9)).any(1)

    def _beside(self):
        """Rows that set a folded panel's potential to the mean of the panels beside it, those facing its way where there are any."""
        m, E = len(self.a), self.group[edges_of(self.body.V, self.body.F)[:, 2:]]
        N = np.zeros((m, m))
        np.fill_diagonal(N, LOOSE)
        E = np.r_[E, E[:, ::-1]]
        E = E[self.folded[E[:, 0]] & (E[:, 0] != E[:, 1])]
        same = (self.n[E[:, 0]] * self.n[E[:, 1]]).sum(1) > 0
        some = np.bincount(E[:, 0], same, m) > 0
        E = E[same | ~some[E[:, 0]]]
        N[E[:, 0], E[:, 1]] = -1 / np.bincount(E[:, 0], minlength=m)[E[:, 0]]
        return N

    def _fit(self):
        """Weights that turn the potential of neighbouring panels into the speed along each one."""
        import scipy.sparse as sp
        m, E = len(self.a), edges_of(self.body.V, self.body.F)
        E = self.group[E[:, 2:]]
        E = E[(E[:, 0] != E[:, 1]) & ((self.n[E[:, 0]] * self.n[E[:, 1]]).sum(1) > np.cos(np.radians(50)))]
        N = sp.csr_matrix((np.ones(2 * len(E)), (np.r_[E[:, 0], E[:, 1]], np.r_[E[:, 1], E[:, 0]])), (m, m))
        N = ((N + N @ N) > 0).tocsr()
        rows, cols, vals = [], [], []
        for i in range(m):
            j = N.indices[N.indptr[i]:N.indptr[i + 1]]
            j = j[(j != i) & (self.n[j] @ self.n[i] > .3)]
            if len(j) < 2:
                continue
            r = self.c[j] - self.c[i]
            d = np.linalg.norm(r, axis=1)
            t = r - np.outer(r @ self.n[i], self.n[i])
            t *= (d / np.maximum(np.linalg.norm(t, axis=1), 1e-12))[:, None]      # laid flat, keeping its length
            u = np.cross(self.n[i], [1, 0, 0] if abs(self.n[i][0]) < .8 else [0, 1, 0])
            u /= np.linalg.norm(u)
            B = np.stack([u, np.cross(self.n[i], u)])
            w = 1 / np.maximum(d, 1e-12)
            rows.append(np.repeat(i, len(j)))
            cols.append(j)
            vals.append(B.T @ np.linalg.pinv((t @ B.T) * w[:, None], rcond=.05) * w)
        r, c, v = np.concatenate(rows), np.concatenate(cols), np.concatenate(vals, 1)
        self.grad = [sp.csr_matrix((v[k], (r, c)), (m, m)) for k in range(3)]
        self.grad = [g - sp.diags(np.asarray(g.sum(1)).ravel()) for g in self.grad]

    def potential(self, U, controls=()):
        """(potential added by the body on each panel, its jump at each trailing edge)."""
        from scipy.linalg import lu_solve
        n, t = self.n, self.tails
        if any(k.angle for k in controls):
            n = n.copy()
            for k in controls:
                for f, share, hinge, deg in control_faces(self.body, k):
                    part = np.bincount(self.group[f], share * self.fa[f], len(self.a)) / self.a
                    q = np.flatnonzero(part)                      # trailing edge down turns about the axis that points left
                    n[q] = turned(n[q], hinge, -deg * part[q])
        rhs = self.S @ ((n @ U - self.blow) / self.k)          # air blown through a lid: a source there
        rhs[self.folded] = 0
        if not len(t):
            return lu_solve(self.lu, rhs, check_finite=False), np.zeros(0)
        step = (self.c[t[:, 2]] - self.c[t[:, 3]]) @ U
        phi = lu_solve(self.lu, rhs - self.W @ step, check_finite=False)
        return phi, phi[t[:, 2]] - phi[t[:, 3]] + step

    def along(self, U, phi):
        """Air velocity along each panel."""
        v = U + np.stack([g @ phi for g in self.grad], 1)
        return v - self.n * (v * self.n).sum(1)[:, None]

    def run(self, alpha, beta=0.0, controls=(), re=1e7, vortex=True):
        b, U = self.body, wind_vector(alpha, beta)
        phi, gam = self.potential(U, controls)
        v = self.along(U, phi)
        v2 = (v ** 2).sum(1) + self.blow ** 2
        cp = isentropic(v2, self.mach)
        cp, v, note = cp[self.group], v[self.group], list(b.note)
        low = (2 / (GAMMA + 1) * (1 + (GAMMA - 1) / 2 * self.mach ** 2)) ** (GAMMA / (GAMMA - 1))
        if self.mach > .05:
            fast = cp < 2 / (GAMMA * self.mach ** 2) * (low - 1)
            if self.fa[fast].sum() > .005 * self.fa.sum():
                note.append("Air over part of the surface passes the speed of sound. Shock waves are likely there, so use the detailed method")
        f, blunt, cp2 = extra_drag(b, alpha, beta, self.mach, re, cp)
        shut = np.zeros(len(cp), bool) if b.lid is None else np.asarray(b.lid)
        pressure = -(np.where(shut, 0, cp) * self.fa / b.area)[:, None] * self.fn    # the force on a lid comes from the duct
        ax = wind_axes(alpha, beta)
        keep, why = self.kept(re)                                 # friction thickens the air near the skin, and some lift is lost
        pressure = pressure - ((1 - keep) * pressure @ ax[2])[:, None] * ax[2]
        P = pressure.sum(0)
        induced = self._wake_drag(gam) * keep ** 2
        g = self.mix @ gam                                        # the lift the wake carries, by Kutta-Joukowski
        wl = 2 * (g * (self.far[:, 1, 1] - self.far[:, 0, 1])).sum() / b.area if len(g) else 0.0
        lift = P @ ax[2]
        share = lift / (keep * wl) if abs(wl) > 1e-3 and lift * wl > 0 else np.inf     # both before friction takes its share
        if self.own and .1 < abs(share - 1) <= WAKE_STEADIER:
            # on a model's own faces the speed along the skin is rough, while the circulation behind the wings settles: the
            # Cessna's wake lift kept within 10% from 3,500 to 7,100 panels, while its skin gave a third to two thirds of it
            pressure = pressure + ((1 / share - 1) * pressure @ ax[2])[:, None] * ax[2]
            P, lift = pressure.sum(0), lift / share
            note.append(f"The pressure on this model's own faces adds up to {100 * share:.0f}% of the lift its wake carries. The wake is "
                        "the steadier of the two on uneven faces, so the lift is taken from it")
            share = 1.0
        long = b.span ** 2 / b.area
        fair = (lift * keep) ** 2 / (np.pi * long)                # the drag due to lift of a perfect (elliptic) wing
        if abs(share - 1) <= WAKE_TRUSTED and abs(lift) > .05 and induced * share ** 2 > fair / LEAST_EFFICIENCY:
            # a span efficiency under 0.3 belongs to no real wing: wake strips at struts and fairings close together
            # took huge opposite strengths (the Cessna 172 turned the right way round: drag 1,640 at 4 degrees, 2026-12-14)
            induced = fair / oswald(long, b.sharp()[1])
            note.append(f"The wake gave a drag due to lift {induced * share ** 2 / fair:.0f} times that of a perfect wing, which no "
                        "real wing has (parts close together, such as struts and fairings, confuse the wake). The drag due to lift "
                        f"is estimated from the lift, the aspect ratio ({long:.2g}) and Oswald's efficiency (Raymer's estimate) instead")
        elif abs(share - 1) <= WAKE_TRUSTED:
            induced *= share ** 2                                 # drag due to lift goes with the lift reported, from the skin
            if abs(share - 1) > .1:
                note.append(f"The lift from the pressure on the skin is {100 * share:.0f}% of the lift the wake carries, so the "
                            "model's shape near a wing root is not well caught by the quick method. The drag due to lift follows "
                            "the lift from the skin")
        else:                                                     # the wake misses much of the lift: drag due to lift by formula
            induced = (lift * keep) ** 2 / (np.pi * long * oswald(long, b.sharp()[1]))
            note.append(("The wake carries " + (f"only {100 / share:.0f}% of" if np.isfinite(share) and share > 0 else "none of")
                         + " the lift found on the skin, so the trailing edges were not all found (a blunt trailing edge, as on "
                         "models made for printing, is not yet followed). The drag due to lift is estimated from the lift, the "
                         f"aspect ratio ({long:.2g}) and Oswald's efficiency (Raymer's estimate) instead"))
        note.append(why)
        dside, dturn = self._sideways(alpha, beta, controls, pressure, g, keep) if self.own and self._even() else (np.zeros(3), np.zeros(3))
        tail = -BASE * b.base / b.area * ax[0]                    # the flat end of a blunt tail, closed over by the grid
        F = P + (induced - P @ ax[0]) * ax[0] + f.sum(0) + blunt.sum(0) + tail          # drag from the wake is steadier than from pressure
        r = self.fc - b.centre
        M = np.cross(r, pressure + f + blunt).sum(0) / b.chord + dturn
        F = F + dside
        parts = dict(lift=float(induced), friction=float(f.sum(0) @ ax[0]), blunt=float((blunt.sum(0) + tail) @ ax[0]), shock=0.0)
        if b.duct:
            F, M = F + b.duct[0], M + b.duct[1]
            parts["duct"] = float(b.duct[0] @ ax[0])
            cp2 = np.where(shut, b.lid_cp, cp2)
        extra = 0.0
        if vortex:
            extra, dF, dM = self._vortex(alpha, beta, controls, P @ ax[2], induced)
            F, M = F + dF, M + dM
            parts["lift"] += float(dF @ ax[0])
        out = finish(b, alpha, beta, self.mach, cp2, v, F, M, parts, extra, "Quick", note)
        out.hinge = {k.name: self._hinge(k, pressure) for k in controls if k.pieces}
        return out

    def _even(self):
        """Whether the model's left and right are mirror images: its nodes, mirrored, all but a few lie on its skin's nodes."""
        if not hasattr(self, "_same"):
            from scipy.spatial import cKDTree
            V, F = self.body.skin
            c, _, a = geometry(V, F)
            some = np.searchsorted(np.cumsum(a) / a.sum(), (np.arange(4000) + .5) / 4000).clip(0, len(c) - 1)     # even over the skin
            P = c[some]
            Q = P * [1, -1, 1] + [0, V[:, 1].min() + V[:, 1].max(), 0]
            near = np.sqrt(a.sum() / len(P))                        # the spacing of those points
            self._same = float(np.mean(cKDTree(P).query(Q)[0] < 1.5 * near)) > .98
        return self._same

    def _sideways(self, alpha, beta, controls, pressure, g, keep):
        """What to add to the force and moment of a model solved on its own faces, left and right alike, so that sideslip comes
        out right. Flying straight, such a model has no side force, roll or yaw, so what the uneven faces give then is
        taken off. The skin shows next to none of a fin's side force (Cessna 172 at 5 degrees: -.002 of .024), while the wake
        its trailing edge sheds carries it, hardly changing with the panels: so that force is the wake's, at the fin."""
        b = self.body
        U = wind_vector(alpha)
        key = round(float(alpha), 6), round(float(keep), 6)
        if not hasattr(self, "_straight"):
            self._straight = {}
        if key not in self._straight:
            phi, gam = self.potential(U)
            cp = isentropic((self.along(U, phi) ** 2).sum(1) + self.blow ** 2, self.mach)[self.group]
            cp = cp if b.lid is None else np.where(b.lid, 0, cp)
            p = -(cp * self.fa / b.area)[:, None] * self.fn
            self._straight[key] = p.sum(0)[1], np.cross(self.fc - b.centre, p).sum(0) / b.chord, self.mix @ gam
        y0, m0, g0 = self._straight[key]
        force, turn = np.array([0, -y0, 0.0]), -m0 * [1, 0, 1]
        if not len(g):
            return force, turn
        d = self.far[:, 1] - self.far[:, 0]
        up = np.abs(d[:, 2]) > 2 * np.abs(d[:, 1])
        fin = -2 * keep * (g - g0) * d[:, 2] / b.area * up
        if not up.any() or not np.abs(fin).sum():
            return force, turn
        at = self._fin_quarters(up)
        missing = fin.sum() - (pressure.sum(0)[1] - y0)          # the skin already has the rest
        where = (np.abs(fin)[:, None] * at).sum(0) / np.abs(fin).sum()
        add = np.array([0, missing, 0.0])
        return force + add, turn + np.cross(where - b.centre, add) / b.chord

    def _fin_quarters(self, up):
        """The quarter-chord point of a fin ahead of each upright strip of wake, where its side force acts."""
        if not hasattr(self, "_quarters"):
            at = self.strips.mean(1)
            on = np.abs(self.fn[:, 1]) > .7
            c = self.fc[on]
            for i in np.flatnonzero(up):
                tall = max(abs(self.strips[i, 1, 2] - self.strips[i, 0, 2]), np.sqrt(np.median(self.fa)))
                x = np.sort(c[(np.abs(c[:, 2] - at[i, 2]) < tall) & (np.abs(c[:, 1] - at[i, 1]) < FIN_GAP * self.body.span) & (c[:, 0] > at[i, 0]), 0])
                if len(x):                                       # forward from the edge until the fin's sides stop
                    gap = np.flatnonzero(np.diff(np.r_[at[i, 0], x]) > 4 * tall)
                    front = x[gap[0] - 1] if len(gap) and gap[0] else at[i, 0] if len(gap) else x[-1]
                    # low on a fin the fuselage's sides go on forward: no chord is taken longer than the fin is high
                    same = up & (np.abs(self.strips.mean(1)[:, 1] - at[i, 1]) < FIN_GAP * self.body.span)
                    front = min(front, at[i, 0] + np.ptp(self.strips[same][..., 2]))
                    at[i, 0] += .75 * (front - at[i, 0])
            self._quarters = at
        return self._quarters

    def _hinge(self, k, pressure):
        """Turning force of the air about the hinges of a marked surface, over dynamic pressure, in m3. Positive lowers the trailing edge."""
        total = 0.0
        for (f, share, hinge, _), p in zip(control_faces(self.body, k), k.pieces):
            total -= (np.cross(self.fc[f] - p.at, pressure[f] * share[:, None]) @ hinge).sum() * self.body.area
        return float(total)

    def kept(self, re):
        """(share of the lift that is left with friction, how it was found). From the wing section at a quarter of the span."""
        key = round(float(np.log10(re)), 2)
        if key not in self._kept:
            self._kept[key] = lift_kept(self.body, re, self.mach)
        return self._kept[key]

    def _wake_drag(self, gam):
        """Drag left in the wake far behind (Trefftz plane), over (dynamic pressure x area)."""
        b = self.body
        if not len(gam):
            return 0.0
        gam = self.mix @ gam
        p, q = self.far[:, 0, 1:], self.far[:, 1, 1:]     # an edge run the other way has its jump the other way too
        m = (p + q) / 2
        t = q - p
        nn = np.stack([-t[:, 1], t[:, 0]], 1)                     # strip length times its normal
        w = np.zeros_like(m)
        for e, s in ((p, 1.0), (q, -1.0)):
            r = m[:, None] - e[None]
            w += s * (gam[None, :, None] * np.stack([-r[..., 1], r[..., 0]], -1) / np.maximum((r ** 2).sum(-1), 1e-18)[..., None]).sum(1)
        return float((gam * (w * nn).sum(1)).sum() / (2 * np.pi) / b.area)

    def constants(self):
        """(Kp, Ki): lift slope per radian, and drag due to lift over lift squared."""
        if not hasattr(self, "_k"):
            L, D = [], []
            for a in (0.0, 3.0):
                phi, gam = self.potential(wind_vector(a))
                P = -(isentropic((self.along(wind_vector(a), phi) ** 2).sum(1), self.mach) * self.a / self.body.area) @ self.n
                L.append(P @ wind_axes(a)[2])
                D.append(gam)
            kp = (L[1] - L[0]) / np.radians(3)
            ki = self._wake_drag(D[1] - D[0]) / max((L[1] - L[0]) ** 2, 1e-12)
            self._k = float(kp), float(ki), float(-L[0] / kp) if kp else 0.0
        return self._k

    def _vortex(self, alpha, beta, controls, lift, induced):
        """Lift of vortices over sharp, swept leading edges by the suction analogy (Polhamus 1966, equations 5 to 15)."""
        s, sweep, at = self.body.sharp()
        if not s:
            return 0.0, np.zeros(3), np.zeros(3)
        b = self.body
        kp, ki, a0 = self.constants()
        a = np.radians(alpha) - a0
        kv = max(kp - kp ** 2 * ki, 0) / np.cos(sweep)
        pot = kp * np.sin(a) * np.cos(a) ** 2
        vor = kv * np.cos(a) * np.sin(a) * abs(np.sin(a))
        ax = wind_axes(alpha, beta)
        attached = kp * np.sin(a) * np.cos(a)
        dl = s * (pot - attached + vor)
        want = s * (pot + vor) * np.tan(a)                        # without suction the force is square to the wing
        dF = dl * ax[2] + (want - s * induced) * ax[0]
        arm = at - b.centre
        return float(s * vor), dF, np.cross(arm, s * vor * ax[2]) / b.chord


class QuickField:
    """The air around the model from the quick method's panels, for drawing paths of the air ahead of, past and behind it.

    Each face of a panel carries the panel's source and doublet strength, spread over three points (the three-point rule
    for triangles, exact for quadratic variation), each softened over its share of the face so a path that passes close is
    not thrown off; each strip of the wake is a ring of vortex lines. That is the panel solution itself away from the skin,
    and a smoothed version of it within about a face's width."""

    def __init__(self, q: Quick, alpha, beta=0.0):
        U = wind_vector(alpha, beta)
        phi, gam = q.potential(U)
        self.mach, self.U, self.sq = q.mach, U, np.array([1 / q.beta, 1, 1])
        b = q.body
        Vs = b.V * self.sq                                        # in the squeezed space the panels were solved in
        _, n, fa = geometry(Vs, b.F)
        T = Vs[b.F]
        w = np.full((3, 3), 1 / 6) + np.eye(3) / 2 if QUAD == 3 else np.full((1, 3), 1 / 3)
        self.c = np.einsum("qk,fkd->fqd", w, T).reshape(-1, 3)
        a = np.repeat(fa / len(w), len(w))
        g = np.repeat(q.group, len(w))
        self.an = np.repeat(n, len(w), axis=0) * a[:, None] / (4 * np.pi)
        self.mu, self.sig = phi[g], ((q.n @ U - q.blow) / q.k)[g]
        self.a4 = a / (4 * np.pi)
        self.core2 = .25 * a
        if len(b.tails):
            p, r = q.strips[:, 0] * self.sq, q.strips[:, 1] * self.sq
            back = np.array([-60 * max(b.chord, b.span), 0, 0])
            ring = np.stack([p, r, r + back, p + back], 1)
            self.A, self.B = ring.reshape(-1, 3), np.roll(ring, -1, 1).reshape(-1, 3)
            self.gam = np.repeat(q.mix @ gam, 4)
        else:
            self.A = self.B = np.zeros((0, 3))
            self.gam = np.zeros(0)
        self.wcore2 = (.02 * b.chord) ** 2

    def at(self, X, block=64, card=None):
        """(velocity over the wind speed, pressure coefficient, density over the wind's, whether the point is outside the model).
        card: sum on the graphics card (fieldcl); None uses it where there is one."""
        from . import fieldcl
        X = np.asarray(X, float).reshape(-1, 3) * self.sq
        if card is None:
            card = fieldcl.available()
        if card:
            if not hasattr(self, "_sums"):
                self._sums = fieldcl.Sums(self.c, self.an, self.mu, self.sig * self.a4, np.broadcast_to(self.core2, len(self.c)))
            grad, inside = self._sums(X)
        else:
            grad, inside = self._numpy(X, block)
        grad = -grad                                              # the sums give minus the panels' disturbance: checked against
        if len(self.gam):                                         # the exact flow past a sphere (tests/test_fieldcl.py)
            grad += self._rings(X)
        v = self.U + grad * self.sq
        return v, isentropic((v ** 2).sum(1), self.mach), np.ones(len(X)), np.abs(inside) < .5

    def _numpy(self, X, block):
        grad, inside = np.zeros_like(X), np.zeros(len(X))
        for s in range(0, len(X), block):
            r = X[s:s + block, None] - self.c[None]
            R2 = (r ** 2).sum(-1) + self.core2
            R3 = R2 ** 1.5
            nr = (r * self.an).sum(-1)
            d = self.an / R3[..., None] - 3 * (nr / (R2 * R3))[..., None] * r     # gradient of a(n.r)/(4 pi R^3)
            grad[s:s + block] = -(self.mu[None, :, None] * d).sum(1) + ((self.sig * self.a4)[None, :, None] * r / R3[..., None]).sum(1)
            inside[s:s + block] = -(nr / R3).sum(1)
        return grad, inside

    def _rings(self, X):
        r1, r2 = X[:, None] - self.A[None], X[:, None] - self.B[None]
        r0 = self.B - self.A
        cr = np.cross(r1, r2)
        l1, l2 = np.linalg.norm(r1, axis=-1), np.linalg.norm(r2, axis=-1)
        k = ((r0[None] * (r1 / np.maximum(l1, 1e-12)[..., None] - r2 / np.maximum(l2, 1e-12)[..., None])).sum(-1)
             / ((cr ** 2).sum(-1) + self.wcore2 * (r0 ** 2).sum(-1)))
        return WAKE_SIGN * (self.gam[None, :, None] * k[..., None] * cr).sum(1) / (4 * np.pi)


WAKE_SIGN = -1.0
QUAD = 3                              # points per face in QuickField: 3 (three-point rule) or 1 (middle)


def stagnation_cp(mach, g=GAMMA):
    """Pressure coefficient behind a normal shock at the nose (Rayleigh pitot formula; NACA 1135, eq. 100)."""
    m2 = mach ** 2
    ratio = ((g + 1) ** 2 * m2 / (4 * g * m2 - 2 * (g - 1))) ** (g / (g - 1)) * (1 - g + 2 * g * m2) / (g + 1)
    return (ratio - 1) / (g / 2 * m2)


def newtonian(body, alpha, beta, mach, re):
    """Quick airflow above Mach 5 by modified Newtonian theory (Lees 1955; Anderson, Hypersonic and High-Temperature Gas
    Dynamics, section 3.2): Cp = Cp_max sin^2 of the angle between the wind and each face it meets, Cp_max from the
    pitot pressure. Faces the wind does not meet have Cp = 0. Friction and blunt areas as in the quick method."""
    if mach < 1:
        raise ValueError("Newtonian theory is for air faster than sound")
    c, n, a = geometry(body.V, body.F)
    d = wind_vector(alpha, beta)
    hit = np.clip(-(n @ d), 0, None)
    cp = stagnation_cp(mach) * hit ** 2
    f, blunt, cp2 = extra_drag(body, alpha, beta, mach, re, cp)
    shut = np.zeros(len(cp), bool) if body.lid is None else np.asarray(body.lid, bool)
    pressure = -(np.where(shut, 0, cp) * a / body.area)[:, None] * n
    ax = wind_axes(alpha, beta)
    F = pressure.sum(0) + f.sum(0) + blunt.sum(0)
    M = np.cross(c - body.centre, pressure + f + blunt).sum(0) / body.chord
    parts = dict(lift=0.0, friction=float(f.sum(0) @ ax[0]), blunt=float(blunt.sum(0) @ ax[0]), pressure=float(pressure.sum(0) @ ax[0]))
    if body.duct:
        F, M = F + body.duct[0], M + body.duct[1]
        parts["duct"] = float(body.duct[0] @ ax[0])
        cp2 = np.where(shut, body.lid_cp, cp2)
    flow = d - n * (n @ d)[:, None]                               # the air slides along each face
    return finish(body, alpha, beta, mach, cp2, flow, F, M, parts, 0.0, "Newtonian",
                  ["Above Mach 5 the quick method uses modified Newtonian theory: pressure from the angle at which the air meets each "
                   "face, none on faces it does not meet. It suits blunt shapes and steep faces best, and reads low on slender ones"])


def gas_notes(air, mach):
    """What changes in the air itself as it is slowed at the nose (Anderson, Hypersonic and High-Temperature Gas Dynamics,
    chapter 9): the methods here take air as a perfect gas with a ratio of specific heats of 1.4."""
    t0 = air.t * (1 + (GAMMA - 1) / 2 * mach ** 2)
    out = []
    if t0 > 800:
        out.append(f"The air at the nose reaches about {t0:.0f} K. Above 800 K its molecules vibrate and its ratio of specific heats "
                   "falls below the 1.4 used here, so temperatures behind shocks read high and shocks sit a little too far out")
    if t0 > 2000:
        out.append("Above about 2,000 K oxygen begins to split apart, taking up heat. Pressures are less affected than temperatures, "
                   "typically by a few percent")
    if t0 > 4000:
        out.append("Above about 4,000 K nitrogen splits apart too, and the perfect-gas results are no longer reliable")
    return out


def reynolds(air: Air, mach, length):
    return air.rho * mach * air.a * length / air.mu


def sweep(body, alphas, mach, height=0.0, beta=0.0, controls=(), progress=None, stop=None, tool=None):
    """Results against angle of attack with the quick method."""
    q = tool or Quick(body, mach)
    re = max(reynolds(atmosphere(height), max(mach, .01), body.chord), 1e4)
    out = []
    for i, a in enumerate(alphas):
        if stop and stop():
            raise Stopped
        out.append(q.run(a, beta, controls, re))
        if progress:
            progress((i + 1) / len(alphas))
    return out
