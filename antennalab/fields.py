"""Electric and magnetic fields round antennas, with walls, from the currents the wire solver found.

E and H are each summed from the currents, never one from the other, so they are right close to an antenna too. Values are
complex peak vectors with e^{+jwt}. Walls are rectangles: each one weakens what passes it (shielding.respond), lets waves
round its edges and through its openings (Fresnel's integrals), and throws one reflection back. Walls do not change the
current in the antenna; notes() says when that is wrong because a wall stands too close.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from . import shielding
from .const import C0, ETA0, Cancelled

ANGLES = np.linspace(0, 89.5, 60)            # wall answers are worked out at these and read between them
CHUNK = 60_000                               # source and point pairs times 1 at a time


@dataclass
class Source:
    """Short pieces of current."""
    pos: np.ndarray                          # (n, 3)
    dl: np.ndarray                           # complex I dl vectors (n, 3), A m
    freq: float
    name: str = "Antenna"
    size: float = 0.0                        # longest piece, m

    @staticmethod
    def of(result, place=(0, 0, 0), turn=0.0, amps=1.0, phase=0.0, split=3, name="Antenna"):
        """From a solved antenna, stood at a place and turned about the upright axis. amps scales the current."""
        n, h = len(result.pos), result.size
        I = result.amps * amps * np.exp(1j * np.radians(phase))
        pos, dl = [], []
        # the current runs smoothly along a wire: read it between the middles of the pieces, so that close points see no steps
        same = np.zeros(n, bool)
        if n > 1:
            same[1:] = result.wire[1:] == result.wire[:-1]
        prev, nxt = np.where(same, np.roll(I, 1), I), np.where(np.roll(same, -1), np.roll(I, -1), I)
        for k in range(split):
            u = (k + .5) / split - .5
            pos.append(result.pos + result.way * (h * u)[:, None])
            i = I + np.where(u < 0, (I - prev) * u, (nxt - I) * u)
            dl.append(result.way * (i * h / split)[:, None])
        a = np.radians(turn)
        R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        return Source(np.concatenate(pos) @ R.T + np.asarray(place, float), np.concatenate(dl) @ R.T, result.freq, name, float(h.max()) / split)

    def mirrored(self, c, n):
        """The image in a plane through c with unit normal n."""
        M = np.eye(3) - 2 * np.outer(n, n)
        return Source((self.pos - c) @ M.T + c, self.dl @ M.T, self.freq, self.name, self.size)


@dataclass
class Wall:
    """An upright or level rectangle. a and b are the ends of its foot (m); height runs up. level: a slab at height `base`,
    with a and b as opposite corners."""
    a: tuple
    b: tuple
    height: float = 2.5
    base: float = 0.0
    kind: shielding.WallType = field(default_factory=lambda: shielding.PRESETS[0])
    openings: list = field(default_factory=list)      # [along from a, above the foot, width, height]
    level: bool = False
    name: str = "Wall"
    on: bool = True

    def frame(self):
        """(corner, unit u, unit v, unit normal, width, height)."""
        if self.level:
            x0, x1 = sorted((self.a[0], self.b[0]))
            y0, y1 = sorted((self.a[1], self.b[1]))
            return np.array([x0, y0, self.base]), np.array([1., 0, 0]), np.array([0, 1., 0]), np.array([0, 0, 1.]), x1 - x0, y1 - y0
        p, q = np.array([*self.a[:2], self.base], float), np.array([*self.b[:2], self.base], float)
        L = np.linalg.norm(q - p)
        if L < 1e-6:
            raise ValueError(f"{self.name} has no length")
        u = (q - p) / L
        return p, u, np.array([0, 0, 1.]), np.array([u[1], -u[0], 0]), float(L), float(self.height)

    def to_dict(self):
        return {**self.__dict__, "kind": self.kind.to_dict(), "a": list(self.a), "b": list(self.b), "openings": [list(x) for x in self.openings]}

    @staticmethod
    def from_dict(d):
        d = dict(d)
        d["kind"] = shielding.WallType.from_dict(d["kind"])
        return Wall(**{k: v for k, v in d.items() if k in Wall.__dataclass_fields__})


def box(size, kind, centre=(0, 0), base=0.0, floor=True):
    """Walls, roof and floor of a closed box: (length, width, height)."""
    L, W, H = size
    x, y = centre
    c = [(x - L / 2, y - W / 2), (x + L / 2, y - W / 2), (x + L / 2, y + W / 2), (x - L / 2, y + W / 2)]
    out = [Wall(c[i], c[(i + 1) % 4], H, base, kind, name=f"Side {i + 1}") for i in range(4)]
    out.append(Wall(c[0], c[2], 0, base + H, kind, level=True, name="Roof"))
    if floor:
        out.append(Wall(c[0], c[2], 0, base, kind, level=True, name="Floor"))
    return out


class _Screen:
    """A wall made ready for one frequency."""

    def __init__(self, wall, f):
        self.p, self.u, self.v, self.n, self.w, self.h = wall.frame()
        self.f, self.lam = f, C0 / f
        self.rects = [(0.0, self.w, 0.0, self.h, 1.0)] + [(x, x + w, z, z + h, -1.0) for x, z, w, h in wall.openings]
        q, self.notes = shielding.respond(wall.kind, f, ANGLES)
        d, k = wall.kind.thickness(), 2 * np.pi * f / C0
        fix = np.exp(1j * k * d * np.cos(np.radians(ANGLES)))                   # straight-line travel already counts the wall's own thickness
        self.t = {p: q[p][1] * fix for p in q}
        self.r = {p: q[p][0] for p in q}

    def read(self, table, cosine):
        a = np.degrees(np.arccos(np.clip(np.abs(cosine), 0, 1)))
        return np.interp(a, ANGLES, table.real) + 1j * np.interp(a, ANGLES, table.imag)

    def cross(self, S, P):
        """For every source and point: whether the line meets the wall's plane between them, where (u, v), and how far each lies."""
        ds, dp = (S - self.p) @ self.n, (P - self.p) @ self.n
        apart = np.sign(ds)[:, None] * np.sign(dp)[None, :] < 0
        s = np.abs(ds)[:, None] / np.maximum(np.abs(ds)[:, None] + np.abs(dp)[None, :], 1e-30)
        us, up = (S - self.p) @ self.u, (P - self.p) @ self.u
        vs, vp = (S - self.p) @ self.v, (P - self.p) @ self.v
        return apart, us[:, None] + (up[None, :] - us[:, None]) * s, vs[:, None] + (vp[None, :] - vs[:, None]) * s, s

    def share(self, x, y, s, R):
        """Share of the wave at the point that comes through the wall's solid part: 1 far inside its edges, 0 far outside."""
        from scipy.special import fresnel
        k = np.sqrt(2 / (self.lam * np.maximum(R * s * (1 - s), 1e-9 * self.lam)))

        def part(a, b, q):
            S1, C1 = fresnel((b - q) * k)
            S0, C0_ = fresnel((a - q) * k)
            return ((C1 - C0_) - 1j * (S1 - S0)) / (1 - 1j)
        return sum(g * part(a, b, x) * part(c, d, y) for a, b, c, d, g in self.rects)

    def hit(self, x, y):
        """1 where a line meets solid wall, 0 where it passes beside it or through an opening."""
        return sum(g * ((x >= a) & (x <= b) & (y >= c) & (y <= d)) for a, b, c, d, g in self.rects)


def _pairs(S, dl, P, k):
    """(E, H, unit vectors, distances) from every piece (m) at every point (n), before any wall. Arrays (m, n, 3)."""
    d = P[None] - S[:, None]
    R = np.sqrt((d ** 2).sum(-1))
    R = np.maximum(R, 1e-9)
    u = d / R[..., None]
    g = np.exp(-1j * k * R) / (4 * np.pi * R)
    x = 1 / (1j * k * R)
    j = dl[:, None, :]
    ju = (j * u).sum(-1)[..., None]
    H = (1j * k * g * (1 + x))[..., None] * np.cross(np.broadcast_to(j, d.shape), u)
    a, b = 1 + x + x * x, 1 + 3 * x + 3 * x * x
    E = (-1j * k * ETA0 * g)[..., None] * (a[..., None] * j - b[..., None] * ju * u)
    return E, H, u, R


def _split(F, u, n):
    """The part of a field across the plane of incidence (along u x n), as vectors."""
    e = np.cross(u, np.broadcast_to(n, u.shape))
    L = np.linalg.norm(e, axis=-1, keepdims=True)
    e = np.where(L > 1e-9, e / np.maximum(L, 1e-30), 0)
    return (F * e).sum(-1)[..., None] * e


def _block(src, P, screens, image=None):
    """(E, H) at points P from one source. image: (screen that mirrors it) when src is its reflection."""
    k = 2 * np.pi * src.freq / C0
    E, H, u, R = _pairs(src.pos, src.dl, P, k)
    if image is not None:
        # a reflected wave: only on the side the real source is on, weighed by the wall's own reflection
        sc = image
        ap, x, y, s = sc.cross(src.pos, P)
        w = np.where(ap, sc.share(x, y, s, R), 0)
        c = u @ sc.n
        rE, rM = w * sc.read(sc.r["TE"], c), w * sc.read(sc.r["TM"], c)
        Ee, Hh = _split(E, u, sc.n), _split(H, u, sc.n)
        # TE carries E across and H in the plane; TM the other way round. The image is a plain mirror picture, so r = -1 turns it into that of a metal sheet
        E, H = rE[..., None] * Ee + rM[..., None] * (E - Ee), rM[..., None] * Hh + rE[..., None] * (H - Hh)
        real = src.pos - 2 * ((src.pos - sc.p) @ sc.n)[:, None] * sc.n
        Q = src.pos[:, None] + (P[None] - src.pos[:, None]) * s[..., None]                    # where it bounces
        for o in screens:
            if o is sc:
                continue
            f = np.ones(R.shape, complex)
            for a, b in ((np.broadcast_to(real[:, None], Q.shape), Q), (Q, np.broadcast_to(P[None], Q.shape))):
                da, db = (a - o.p) @ o.n, (b - o.p) @ o.n
                t = np.abs(da) / np.maximum(np.abs(da) + np.abs(db), 1e-30)
                q = a + (b - a) * t[..., None] - o.p
                way = (b - a) / np.maximum(np.linalg.norm(b - a, axis=-1, keepdims=True), 1e-30)
                solid = np.where(da * db < 0, o.hit(q @ o.u, q @ o.v), 0)
                cc = way @ o.n
                f = f * (1 - solid * (1 - (o.read(o.t["TE"], cc) + o.read(o.t["TM"], cc)) / 2))
            E, H = E * f[..., None], H * f[..., None]
        return E.sum(0), H.sum(0)
    for sc in screens:
        ap, x, y, s = sc.cross(src.pos, P)
        if not ap.any():
            continue
        w = np.where(ap, sc.share(x, y, s, R), 0)
        c = u @ sc.n
        tE, tM = 1 - w * (1 - sc.read(sc.t["TE"], c)), 1 - w * (1 - sc.read(sc.t["TM"], c))
        Ee, Hh = _split(E, u, sc.n), _split(H, u, sc.n)
        E = tE[..., None] * Ee + tM[..., None] * (E - Ee)
        H = tM[..., None] * Hh + tE[..., None] * (H - Hh)
    return E.sum(0), H.sum(0)


def parts(src, P, walls=(), bounces=True, progress=None, stop=None, workers=None):
    """[(name, E, H)]: the direct wave from a source at points (n, 3), then one for each wall that reflects it."""
    from .limits import max_workers
    P = np.asarray(P, float).reshape(-1, 3)
    walls = [w for w in walls if w.on]
    screens = [_Screen(w, src.freq) for w in walls]
    jobs = [("Direct", src, None)]
    if bounces:
        jobs += [(w.name, src.mirrored(s.p, s.n), s) for w, s in zip(walls, screens)]
    step = max(1, CHUNK // len(src.pos))
    cuts = [(j, i) for j in range(len(jobs)) for i in range(0, len(P), step)]
    out = [(n, np.zeros((len(P), 3), complex), np.zeros((len(P), 3), complex)) for n, _, _ in jobs]
    done = [0]

    def one(a):
        if stop and stop():
            raise Cancelled
        j, i = a
        e, h = _block(jobs[j][1], P[i:i + step], screens, jobs[j][2])
        out[j][1][i:i + step], out[j][2][i:i + step] = e, h
        done[0] += 1
        if progress:
            progress(done[0] / len(cuts))
    with ThreadPoolExecutor(workers or min(8, max_workers())) as pool:
        list(pool.map(one, cuts))
    return out


@dataclass
class Field:
    """Fields at points, put together from every source and reflection."""
    E: np.ndarray                            # peak complex vectors of the sources that share the first one's frequency
    H: np.ndarray
    e: np.ndarray                            # V/m, RMS over every source
    h: np.ndarray                            # A/m, RMS
    s: np.ndarray                            # W/m2, average power flow (n, 3)
    gain: np.ndarray                         # dB: power in the waves together against the same waves added as powers
    mixed: bool = False                      # whether some sources have other frequencies, so that powers were added
    groups: list = field(default_factory=list)      # [(freq, e, h)] RMS of each frequency


def total(contributions):
    """contributions: [(freq, E, H)]. Waves of one frequency add with their phases; different frequencies add as powers."""
    freqs = []
    for f, _, _ in contributions:
        if f not in freqs:
            freqs.append(f)
    e2 = h2 = alone = 0
    S, groups, first = 0, [], None
    for f in freqs:
        E = sum(e for g, e, _ in contributions if g == f)
        H = sum(h for g, _, h in contributions if g == f)
        a, b = (np.abs(E) ** 2).sum(-1) / 2, (np.abs(H) ** 2).sum(-1) / 2
        e2, h2 = e2 + a, h2 + b
        S = S + .5 * np.cross(E, H.conj()).real
        groups.append((f, np.sqrt(a), np.sqrt(b)))
        first = first or (E, H)
    for _, e, _ in contributions:
        alone = alone + (np.abs(e) ** 2).sum(-1) / 2
    g = 10 * np.log10(np.maximum(e2, 1e-30) / np.maximum(alone, 1e-30))
    return Field(*first, np.sqrt(e2), np.sqrt(h2), S, g, len(freqs) > 1, groups)


def notes(sources, walls, points=None):
    """What the reader must know about where these answers do not hold."""
    out = []
    for s in sources:
        lam = C0 / s.freq
        for w in walls:
            if not w.on:
                continue
            sc = w.frame()
            q = s.pos - sc[0]
            x, y, z = q @ sc[1], q @ sc[2], q @ sc[3]
            d = np.sqrt(np.maximum(np.maximum(-x, x - sc[4]), 0) ** 2 + np.maximum(np.maximum(-y, y - sc[5]), 0) ** 2 + z ** 2).min()
            if d < lam / 6:
                out.append(f"{w.name} stands {d:.3g} m from {s.name}, closer than a sixth of a wave ({lam / 6:.3g} m). It would detune the antenna, "
                           "and its shielding there differs from the flat-wave values used: treat the fields as rough")
            elif min(sc[4], sc[5]) < lam / 2:
                out.append(f"{w.name} is smaller than half a wave across ({lam / 2:.3g} m): waves going round it are only roughly right")
    return list(dict.fromkeys(out))


def limits_for(f_hz, who="general"):
    """(E V/m, H A/m, S W/m2) exposure limits at a frequency, with None where the rule gives none."""
    from . import bands
    return bands.exposure(f_hz, who)


def cage(model, size, spacing, r, centre=(0, 0, 0), material="Copper", openings=()):
    """A box of real wires round a model, for the wire solver: every crossing joined. Exact where walls in fields are not."""
    from .antennas import Wire
    n = [max(1, int(round(s / spacing))) for s in size]
    ax = [np.linspace(-s / 2, s / 2, k + 1) + c for s, k, c in zip(size, n, centre)]
    seen = set()
    for a in range(3):                                                          # each face: the grid on it
        b, c = [i for i in range(3) if i != a]
        for side in (0, n[a]):
            for i in range(n[b] + 1):
                for j in range(n[c] + 1):
                    for d, (di, dj) in ((b, (1, 0)), (c, (0, 1))):
                        if i + di <= n[b] and j + dj <= n[c]:
                            p, q = [0] * 3, [0] * 3
                            p[a], p[b], p[c], q[a], q[b], q[c] = side, i, j, side, i + di, j + dj
                            seen.add((tuple(p), tuple(q)))
    for p, q in sorted(seen):
        A, B = [tuple(float(ax[i][t[i]]) for i in range(3)) for t in (p, q)]
        model.wires.append(Wire(A, B, r, "Cage", material, segs=1))
    return model
