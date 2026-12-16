"""The echo in every direction: coarse first, then finer where it is strong. Also the two rings around the model, and the limit."""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from . import limits, rcs
from .const import C0
from .materials import _rows
from .model import areas
from .rcs import direction, unit
from .stack import gather
from .sweep import _setup, _ticker

LOBE = 14.0                                    # degrees from the tip of a full-strength lobe of the drawn pattern to its foot
FINENESS = {"Quick": 2500, "Normal": 5000, "Fine": 10_000}        # directions the whole pattern is worked out in (user, 2026-12-15)


def thresholds():
    """[dict] of the published levels the default limits come from, and the two defaults."""
    return _rows("aircraft/echo_thresholds.csv")


def default_limit(sonar):
    """Level in dB above which a direction fails, unless the user types another."""
    r = next(r for r in thresholds() if r["target"] == ("Default for sonar" if sonar else "Default for radar"))
    return float(r["level_db"]), r["note"]


def ball(level):
    """Even directions over the sphere, with the axes among them."""
    g = (1 + 5 ** .5) / 2
    P = unit(np.array([(0, a, b * g) for a in (-1, 1) for b in (-1, 1)] + [(a, b * g, 0) for a in (-1, 1) for b in (-1, 1)]
                      + [(b * g, 0, a) for a in (-1, 1) for b in (-1, 1)]))
    for _ in range(level):
        P = np.concatenate([P, _middles(P, web(P))])
    return P


def level_for(wide, points):
    """Subdivision level of the starting ball: the smallest whose direction spacing is no wider than the narrowest lobe (so a
    bigger ship, or a higher frequency, starts finer), but with no more than a third of `points` directions."""
    n = lambda k: 10 * 4 ** k + 2
    k = 2
    while k < 6 and np.sqrt(4 * np.pi / n(k)) > wide:
        k += 1
    while k > 2 and n(k) > points // 3:
        k -= 1
    return k


def sample(P, T, s, D):
    """Value at the directions D, read from the worked-out directions P (triangles T, values s) by linear interpolation
    inside the triangle each D falls in."""
    from scipy.spatial import cKDTree
    D = np.atleast_2d(D)
    flat = T.ravel()
    tri_of, first = np.argsort(flat, kind="stable") // 3, np.concatenate([[0], np.cumsum(np.bincount(flat, minlength=len(P)))])
    out = np.empty(len(D))
    for k, (u, v) in enumerate(zip(D, cKDTree(P).query(D)[1])):
        near = tri_of[first[v]:first[v + 1]]
        a = np.einsum("i,cij->cj", u, np.linalg.inv(P[T[near]]))      # u = a . (the triangle's corners)
        j = int(np.argmax(a.min(1)))
        w = np.maximum(a[j], 0)
        out[k] = w @ s[T[near[j]]] / max(w.sum(), 1e-300)
    return out


def web(P):
    """Triangles that join directions into a closed surface, wound outward."""
    from scipy.spatial import ConvexHull
    T = ConvexHull(P).simplices
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    flip = (np.cross(b - a, c - a) * a).sum(1) < 0
    T[flip] = T[flip][:, [0, 2, 1]]
    return T


def _pairs(T):
    return np.unique(np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), 1), axis=0)


def _middles(P, T):
    e = _pairs(T)
    return unit(P[e[:, 0]] + P[e[:, 1]])


def weights(P, T):
    """Share of all directions that each one stands for. They add up to 1."""
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    solid = 2 * np.arctan2(np.abs((a * np.cross(b, c)).sum(1)), 1 + (a * b).sum(1) + (b * c).sum(1) + (c * a).sum(1))
    return np.bincount(T.ravel(), np.repeat(solid / 3, 3), minlength=len(P)) / (4 * np.pi)


class Echo:
    """Echo of one body straight back to distant emitters. Uses the graphics card for faces and bounces where it can."""

    def __init__(self, p, body, f, pol, water, tick=None, stop=None):
        self.p, self.body, self.f, self.pol, self.water, self.stop = p, body, f, pol, water, stop
        self.kw = dict(pol=pol, water=water, mats=p.mats(), edges=p.calc["edges"], bounces=p.calc["bounces"], gpu=p.use_gpu())
        m = body.model
        first = rcs.scatter(body, f, direction(0, 0), max_rays=20_000, **self.kw)       # for its notes, and to fill the tables
        self.notes, self.methods = set(first.warnings), first.methods
        self.card = None
        use = list(np.unique(m.face_stack))
        tables = {i: rcs.tile_table(m.stacks[i], f, p.mats(), water) for i in use if m.stacks[i].textured()}
        if p.use_gpu() and pol not in rcs.CIRCULAR and not any(len(t.orders) or t.rough is not None for t in tables.values()):
            from . import gpu
            if gpu.device() is not None:
                self.card = gpu.Tracer(body, m.stacks, tables, use, f, water, p.mats())
                self.methods = sorted({*self.methods, "All directions calculated on " + gpu.name()})

    def _halt(self):
        """Ends the look at once when Stop was pressed: each thread would otherwise finish its whole direction first."""
        if self.stop and self.stop():
            from .const import Cancelled
            raise Cancelled

    def __call__(self, d, tick=None):
        d = np.atleast_2d(d)
        b, m = self.body, self.body.model
        if self.card is None:
            r = rcs.scatter(b, self.f, d, max_rays=20_000, progress=tick, **self.kw)
            self.notes |= set(r.warnings)
            return r.sigma
        k, w, out = 2 * np.pi * self.f / (self.water[1] if self.water else C0), [], np.zeros(len(d), complex)
        do_edges = self.kw["edges"] and len(b.edges["a"]) > 0
        if do_edges and not b.convex:
            b.scene()                                            # made once, before several threads ask for it

        def look(card, j):
            u = d[j]
            self._halt()
            x = card.faces(k, u, u, np.inf, np.inf, self.pol, self.pol, self.water)
            self._halt()
            if do_edges:
                x += rcs._edge_field(b, m.stacks, self.f, k, u, u, np.inf, np.inf, 1.0, self.pol, self.pol, self.water, self.kw["mats"], w).sum()
            self._halt()
            if self.kw["bounces"] and not b.convex:
                y, more = card.bounces(k, u, u, np.inf, np.inf, self.pol, self.pol, self.water, 240_000)
                w.extend(more)
                x += y
            return x
        out[:] = limits.share_out(look, len(d), self.card.twin, most=rcs.MOST_LOOKS, progress=tick, stop=self.stop, name="directions")
        more = 0.0
        if not self.water:
            r = np.full(len(d), np.inf)
            x, more = rcs.past_covers(b, self.f, d, d, r, r, self.pol, self.pol, self.kw["mats"], self.kw["edges"], self.kw["bounces"], m.stacks, True, w, 20_000)
            out += x
        self.notes |= set(w)
        return 4 * np.pi * np.abs(out) ** 2 + more


def _seeds(body):
    """Directions square to the larger flat areas, where their echo peaks."""
    lab = areas(body.model)
    n = np.stack([np.bincount(lab, body.n[:, i] * body.area) for i in range(3)], 1)
    a = np.bincount(lab, body.area)
    flat = (np.linalg.norm(n, axis=1) > .9999 * a) & (a > .002 * a.sum())
    s = unit(n[flat])[np.argsort(-a[flat])][:200]
    return np.concatenate([s, -s]) if body.open else s


def _apart(new, old, least):
    """Those of the new directions that are at least this far, in radians, from the old ones and from each other."""
    from scipy.spatial import cKDTree
    if not len(new):
        return new
    new = new[cKDTree(old).query(new)[0] > least]
    keep = np.ones(len(new), bool)
    for i, j in sorted(cKDTree(new).query_pairs(least)) if len(new) else []:
        if keep[i]:
            keep[j] = False
    return new[keep]


def all_directions(p, model_id, f, sonar=False, pol="V", limit=None, points=10_000, progress=None, stop=None):
    """Echo area over the whole sphere, and along two rings read from it.

    One sphere of directions, started at a spacing that follows the ship's size in wavelengths and refined where the echo is
    strong, so the lobes grow from the sphere itself: no direction is worked out only for a ring. Returns dirs (n, 3), tris,
    sigma and share (of all directions, per direction), and the rings, interpolated from the sphere: top (from the nose over
    the left side) and side (from the nose upward), each against degrees.
    """
    m, body, water = _setup(p, model_id, sonar)
    lam = (water[1] if water else C0) / f
    wide = lam / (2 * max(body.size, 1e-9))            # width of the narrowest lobes, radians
    turns = int(np.clip(np.ceil(2 * np.pi / (wide / 2) / 4) * 4, 360, 1440))
    part = _ticker(progress, stop, points)
    done = [0]
    part(0)(0.0)
    echo = Echo(p, body, f, pol, water, stop=stop)

    def run(d):
        s = echo(d, lambda x: part(done[0])(x * len(d)))
        done[0] += len(d)
        return s
    ang = np.arange(turns) * 360 / turns
    a = np.radians(ang)
    ring = {"top": np.stack([np.cos(a), np.sin(a), 0 * a], 1), "side": np.stack([np.cos(a), 0 * a, np.sin(a)], 1)}
    P = ball(level_for(wide, points))
    P = np.concatenate([P, _apart(_seeds(body), P, wide / 4)])
    s = run(P)
    while len(P) < points:
        T = web(P)
        e = _pairs(T)
        long = np.linalg.norm(P[e[:, 0]] - P[e[:, 1]], axis=1)
        db = rcs.dbsm(np.maximum(s[e[:, 0]], s[e[:, 1]]) / (4 * np.pi if sonar else 1))
        top = db.max()
        bar = top - 30 if limit is None else min(top - 20, limit - 3)
        ok = long > wide / 2
        if not ok.any():
            break
        rank = np.where(db > bar, db - bar, -5.0) / 6 + np.log2(long)
        pick = np.nonzero(ok)[0]
        pick = pick[np.argsort(-rank[pick])][:min(points - len(P), max(300, len(P) // 2))]
        new = _apart(unit(P[e[pick, 0]] + P[e[pick, 1]]), P, 1e-6)
        if not len(new):
            break
        P, s = np.concatenate([P, new]), np.concatenate([s, run(new)])
    T = web(P)
    rings = {k: sample(P, T, s, d) for k, d in ring.items()}
    strong = np.isin(T, np.argsort(-s)[:max(20, len(s) // 50)]).any(1)
    fine = float(np.degrees(np.median(np.linalg.norm(P[T[strong]] - P[np.roll(T[strong], 1, 1)], axis=2))))
    warn = gather(echo.notes)
    jump = np.abs(np.diff(rcs.dbsm(s[T[strong]]), axis=1))
    if fine > 1.5 * np.degrees(wide) and np.median(jump) > 2:
        warn.append(f"Directions are {fine:.2g}° apart near strong echoes, but the narrowest spikes are about {np.degrees(wide):.2g}° wide. "
                    "Some can be missed or too low. Choose a finer setting")
    if progress:
        progress(1.0)
    return dict(model=m.name, freq=f, sonar=sonar, pol=pol, dirs=P, tris=T, sigma=s, share=weights(P, T), ring=ang, top=rings["top"],
                side=rings["side"], spacing=fine, lobe=float(np.degrees(wide)), methods=echo.methods, warnings=warn)


def level(r, s):
    """Echo area as RCS in dBsm, or as target strength in dB."""
    return rcs.dbsm(np.asarray(s) / (4 * np.pi if r["sonar"] else 1))


@lru_cache(maxsize=2)
def _even(size):
    """(directions, triangles, for each its neighbours' mean as a matrix) of an even ball."""
    import scipy.sparse as sp
    P = ball(size)
    T = web(P)
    e = _pairs(T)
    A = sp.coo_matrix((np.ones(2 * len(e)), (e.ravel(), e[:, ::-1].ravel())), (len(P),) * 2).tocsr()
    return P, T, sp.diags(1 / np.asarray(A.sum(1)).ravel()) @ A


def lobes(dirs, x, size=5):
    """The echo pattern as one smooth body with rounded lobes: (directions, triangles, strength, source).

    dirs, x: the directions worked out and their strengths from 0 to 1. Around each direction stands a round hump LOBE degrees
    wide from its tip to its foot, as high as its strength; the body is the outside of them all, smoothed a little. So a narrow
    strong echo keeps its height and gets a round shape, and weak ones beside it are covered. source: the direction whose hump
    stands at each place, whose own strength is the true one (user, 2026-12-15).
    """
    P, T, mean = _even(size)
    x, h, src = np.asarray(x, float), np.empty(len(P)), np.empty(len(P), int)
    for k in range(0, len(P), 1024):
        q = x - 2 * (1 - P[k:k + 1024] @ dirs.T) / np.radians(LOBE) ** 2
        src[k:k + 1024] = q.argmax(1)
        h[k:k + 1024] = q.max(1)
    h = np.clip(h, 0, 1)
    for _ in range(3):
        h = .5 * h + .5 * (mean @ h)
    return P, T, h, src


def angles(d):
    """(azimuth, elevation) in degrees."""
    d = np.atleast_2d(d)
    return np.degrees(np.arctan2(d[:, 1], d[:, 0])), np.degrees(np.arcsin(np.clip(d[:, 2], -1, 1)))


def failures(r, limit, most=8, apart=4.0):
    """Directions over the limit: dict(share of all directions, worst [(level, azimuth, elevation, index)], over (n,) bool)."""
    v = level(r, r["sigma"])
    over = v > limit
    e = _pairs(r["tris"])
    high = np.full(len(v), -np.inf)                    # strongest neighbour
    np.maximum.at(high, e[:, 0], v[e[:, 1]])
    np.maximum.at(high, e[:, 1], v[e[:, 0]])
    az, el = angles(r["dirs"])
    worst = []
    for i in [i for i in np.argsort(-v) if over[i] and v[i] >= high[i]]:
        if all(r["dirs"][i] @ r["dirs"][j] < np.cos(np.radians(apart)) for *_, j in worst):
            worst.append((float(v[i]), float(az[i]), float(el[i]), int(i)))
            if len(worst) == most:
                break
    return dict(share=float(r["share"][over].sum()), worst=worst, over=over)


def crossing(T, v, P, limit):
    """Line pieces (n, 2, 3) on triangles T along which the values v at points P cross a limit."""
    out = []
    for a, b, c in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):  # corner a alone on its side of the limit
        i, j, k = T[:, a], T[:, b], T[:, c]
        s = ((v[i] > limit) != (v[j] > limit)) & ((v[i] > limit) != (v[k] > limit))
        i, j, k = i[s], j[s], k[s]
        x, y = ((limit - v[i]) / (v[q] - v[i]) for q in (j, k))
        out.append(np.stack([P[i] + (P[j] - P[i]) * x[:, None], P[i] + (P[k] - P[i]) * y[:, None]], 1))
    return np.concatenate(out)


def contour(r, limit):
    """Pairs of directions along which the echo crosses the limit."""
    return unit(crossing(r["tris"], level(r, r["sigma"]), r["dirs"], limit))
