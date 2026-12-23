"""The wire solver: method of moments by nec2++ (PyNEC), and what the rest of the program asks of it.

Fields and currents are peak values with e^{+jwt}; powers are averages, P = Re(V I*) / 2.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from .const import C0, EPS0, ETA0, Cancelled
from .materials import library

MOST = 4000                                  # segments: memory and time grow with the square and the cube
PER_WAVE = 40                                # segments in a wavelength of wire


# ------------------------------------------------------------ elements of stepped tube

def _zc(h, a):
    """Characteristic impedance of a tube of radius a in an element of half length h, as the open line model takes it."""
    return 120 * (np.log(2 * h / a) - 1)


def _gamma(secs, f, zr):
    """Reflection coefficient, against zr ohm, of an open-ended stepped line, secs from the centre out: (length, radius) in m;
    f in MHz. The same line as a reactance X = zr (1 + G) / (1 - G) / j, but |G| = 1 and it stays finite where X has a pole
    (each half a whole half wave long), so a fit through it does not break there."""
    k = 2 * np.pi * f * 1e6 / C0
    h = sum(s for s, _ in secs)
    z = [_zc(h, a) for _, a in secs]
    G = 1 + 0j                                           # the open tip, against the tip tube's impedance
    for i in range(len(secs) - 1, -1, -1):
        G *= np.exp(-2j * k * secs[i][0])                # along the section
        z2 = z[i - 1] if i else zr                       # into the next tube in, or the reference at the centre
        p = (z[i] - z2) / (z[i] + z2)
        G = (p + G) / (1 + p * G)
    return G


@lru_cache(maxsize=512)
def uniform(secs, f):
    """(half length, radius) of the plain tube that behaves like a stepped one near f (MHz): the same reactance 2% below
    and 2% above, matched as reflection angles so it holds through a reactance pole. The wire solver itself gives wrong
    answers where the thickness jumps."""
    from scipy.optimize import fsolve
    h = sum(s for s, _ in secs)
    radii = [a for _, a in secs]
    if len(set(radii)) == 1:
        return h, secs[0][1]
    r = np.exp(sum(s * np.log(a) for s, a in secs) / h)
    zr, d = _zc(h, r), .02 * f
    want = [_gamma(secs, g, zr) for g in (f - d, f + d)]

    def miss(q):
        return np.array([np.angle(_gamma(((q[0] * h, np.exp(q[1])),), g, zr) / w) for g, w in zip((f - d, f + d), want)])
    with np.errstate(all="ignore"):
        s, _, ok, _ = fsolve(miss, [1.0, np.log(r)], full_output=True)
        left = np.abs(miss(s)).max()
    a = float(np.exp(s[1]))
    # Near some lengths (halves about 0.35 or 1 wave long) the two reactances hardly depend on the radius: the fit may not
    # converge, or lands on a radius outside the tubes' own, flipping between roots from one frequency to the next (0.6 mm
    # and 35 mm for tubes of 6.4 to 9.5 mm; once 1e300 m). A plain stand-in is taken to lie between the thinnest and the
    # thickest tube. Otherwise it keeps the tubes' mean radius (weighted by length, on a log scale) and only its length is
    # found, from the reactance at f alone.
    if ok == 1 and left < 1e-6 and .8 < s[0] < 1.2 and min(radii) <= a <= max(radii):
        return float(s[0] * h), a
    at_f = _gamma(secs, f, zr)

    def miss1(q):
        return np.array([np.angle(_gamma(((q[0] * h, r),), f, zr) / at_f)])
    with np.errstate(all="ignore"):
        s, _, ok, _ = fsolve(miss1, [1.0], full_output=True)
        left = abs(miss1(s)[0])
    if ok == 1 and left < 1e-6 and .8 < s[0] < 1.2:
        return float(s[0] * h), float(r)
    raise ValueError(f"The stepped tube could not be turned into a plain one at {f:.6g} MHz")


def coated(r, coat):
    """(radius, henry per metre) of the bare wire that behaves like one with insulation: a = r (b / r)^(1 - 1/eps) and
    L = mu0 / 2 pi (1 - 1/eps) ln(b / r). The usual stand-in for wire solvers without insulation; good for thin coats."""
    t, eps = coat
    q = (1 - 1 / eps) * np.log((r + t) / r)
    return float(r * np.exp(q)), float(2e-7 * q)


def _ends(w, mhz):
    """(end, end, radius) the solver uses for a wire."""
    a, b, r = np.array(w.a, float), np.array(w.b, float), w.r
    if w.taper:
        u = (b - a) / np.linalg.norm(b - a)
        if w.one_side:
            # half of an element, held at a, which is `inset` out from the element's centre (on a centre piece of the first
            # step's radius). Its plain stand-in is the one of a symmetric element of such halves, worked out from the centre,
            # and starts at a. Estimate: in tests a split but straight element moved the impedance by up to 4 %.
            secs = (((w.inset, w.taper[0][1]),) if w.inset > 0 else ()) + tuple(w.taper)
            h, r = uniform(tuple((float(s), float(q)) for s, q in secs), mhz)
            b = a + u * (h - w.inset)
        else:
            h, r = uniform(tuple((float(s), float(q)) for s, q in w.taper), mhz)
            mid = (a + b) / 2
            a, b = mid - u * h, mid + u * h
    return a, b, coated(float(r), w.coat)[0] if w.coat else float(r)


# ------------------------------------------------------------ results

@dataclass
class Result:
    freq: float
    z: np.ndarray                            # impedance at each feed, ohm
    z0: float
    power: float                             # W into the antenna
    pos: np.ndarray                          # segment centres (n, 3)
    way: np.ndarray                          # unit vectors along them
    size: np.ndarray                         # their lengths
    wire: np.ndarray                         # the wire each belongs to
    amps: np.ndarray                         # complex peak current
    ground: str = "free"
    theta: np.ndarray | None = None          # degrees from the zenith
    phi: np.ndarray | None = None            # degrees from x towards y
    gain: np.ndarray | None = None           # dBi (theta, phi)
    gain_v: np.ndarray | None = None
    gain_h: np.ndarray | None = None
    efficiency: float | None = None          # share of the power that is radiated (over real ground: that reaches the sky)
    notes: list = field(default_factory=list)

    @property
    def swr(self):
        return float(swr(self.z[0], self.z0))


def swr(z, z0=50.0):
    g = np.abs((np.asarray(z) - z0) / (np.asarray(z) + z0))
    return (1 + g) / np.maximum(1 - g, 1e-9)


def segments(w, lam, middle=False):
    if w.segs:
        return w.segs
    n = max(1, min(int(np.ceil(w.length() / lam * PER_WAVE)), int(w.length() / (2.5 * w.r))))
    if middle or w.taper:
        n = max(n, 21 if w.length() > .1 * lam else 3) | 1
        while n > 3 and w.length() / n < 2 * w.r:
            n -= 2
    return n


def _grid(m, lam):
    mid = {x.wire for x in m.feeds + m.loads if x.at == .5} | {i for x in m.lines for i in (x.a, x.b)}
    n = [segments(w, lam, i in mid) for i, w in enumerate(m.wires)]
    if sum(n) > MOST:
        raise ValueError(f"This model needs {sum(n):,} segments, and the most is {MOST:,}: use fewer or shorter wires, or a lower frequency")
    return n


def _seg(n, at):
    return min(int(at * n), n - 1) + 1


def _on_ground(m, lam):
    return any(abs(q[2]) < 1e-6 * lam for w in m.wires for q in (w.a, w.b))


class _Run:
    """One model at one frequency. The context must stay referenced while its results are read."""

    def __init__(self, m, f, ground="free", earth=None):
        import PyNEC
        self.m, self.f, lam = m, f, C0 / f
        self.n = _grid(m, lam)
        self.notes = []
        self.c = c = PyNEC.nec_context()
        g = c.get_geometry()
        touch = ground != "free" and _on_ground(m, lam)
        self.ends = [_ends(w, f / 1e6) for w in m.wires]
        for i, ((a, b, r), n) in enumerate(zip(self.ends, self.n)):
            if touch:                                                          # an end on the ground must lie exactly on it
                for q in (a, b):
                    if abs(q[2]) < 1e-6 * lam:
                        q[2] = 0.0
            g.wire(i + 1, n, *map(float, a), *map(float, b), r, 1, 1)
        c.geometry_complete(1 if touch else -1 if ground != "free" else 0)
        for i, w in enumerate(m.wires):
            mat = library().get(w.material)
            if mat is None or mat.sigma is None:
                raise ValueError(f"{w.name}: {w.material} is not a metal with a known conductivity")
            if not mat.is_pec:
                c.ld_card(5, i + 1, 0, 0, float(mat.sigma), 0, 0)
            if w.coat:
                c.ld_card(2, i + 1, 0, 0, 0.0, coated(w.r, w.coat)[1], 0.0)
        for x in m.loads:
            s = _seg(self.n[x.wire], x.at)
            c.ld_card(1 if x.parallel else 0, x.wire + 1, s, s, float(x.r), float(x.l), float(x.c))
        if ground == "free":
            c.gn_card(-1, 0, 0, 0, 0, 0, 0, 0)
        elif ground == "perfect":
            c.gn_card(1, 0, 0, 0, 0, 0, 0, 0)
        else:
            eps, _, _ = library()[earth].props(f)
            c.gn_card(2, 0, float(eps.real), float(-eps.imag * 2 * np.pi * f * EPS0), 0, 0, 0, 0)
            if f < 1e9:
                self.notes.append("The ground's values are ITU ones for 1 GHz and up, with the conductivity held below that: an estimate at this frequency")

    def drive(self, volts):
        c, m = self.c, self.m
        for x, v in zip(m.feeds, volts):
            c.ex_card(0, x.wire + 1, _seg(self.n[x.wire], x.at), 0, float(v.real), float(v.imag), 0, 0, 0, 0)
        for x in m.lines:
            s = [_seg(self.n[i], at) for i, at in ((x.a, x.at_a), (x.b, x.at_b))]
            p = [self.ends[i][0] + (self.ends[i][1] - self.ends[i][0]) * (k - .5) / self.n[i] for i, k in zip((x.a, x.b), s)]
            c.tl_card(x.a + 1, s[0], x.b + 1, s[1], float(-x.z0 if x.crossed else x.z0), float(x.length or np.linalg.norm(p[1] - p[0])), 0, 0, 0, 0)
        c.fr_card(0, 1, self.f / 1e6, 0)

    def read(self):
        ip = self.c.get_input_parameters(0)
        return np.array(ip.get_voltage(), complex), np.array(ip.get_current(), complex)

    def places(self):
        pos, way, size, wire = [], [], [], []
        for i, ((a, b, _), n) in enumerate(zip(self.ends, self.n)):
            L = np.linalg.norm(b - a)
            pos.append(a + (b - a) * ((np.arange(n) + .5) / n)[:, None])
            way.append(np.tile((b - a) / L, (n, 1)))
            size.append(np.full(n, L / n))
            wire.append(np.full(n, i))
        return [np.concatenate(x) for x in (pos, way, size, wire)]


def _volts(m, f, ground, earth):
    """Voltages that give the wanted currents when there are several feeds, from one run for each."""
    k = len(m.feeds)
    if k == 1:
        return np.array([1 + 0j])
    Y = np.empty((k, k), complex)
    for j in range(k):
        r = _Run(m, f, ground, earth)
        r.drive(np.where(np.arange(k) == j, 1.0, 1e-12).astype(complex))
        r.c.xq_card(0)
        Y[:, j] = r.read()[1]
    return np.linalg.solve(Y, np.array([x.amps * np.exp(1j * np.radians(x.phase)) for x in m.feeds]))


_ONE = threading.Lock()                      # nec2++ is given one model at a time


def solve(*a, **k):
    """_solve, one at a time."""
    with _ONE:
        try:
            return _solve(*a, **k)
        except RuntimeError as e:
            raise ValueError("The solver cannot take these wires: look for wires that cross, lie on each other, or are very short") from e


def _solve(m, f, ground="free", earth=None, power=100.0, z0=50.0, step=0):
    """Currents and impedances at f (Hz), and with step (degrees) the gain in every direction."""
    base = ground == "real" and _on_ground(m, C0 / f)
    real, ground = ground, "perfect" if base else ground
    v = _volts(m, f, ground, earth)
    run = _Run(m, f, ground, earth)
    run.drive(v)
    nt = np_ = 0
    if step:
        nt, np_ = int(round((180 if ground == "free" else 90) / step)) + 1, int(round(360 / step)) + 1
        run.c.rp_card(0, nt, np_, 0, 5, 0, 0, 0.0, 0.0, float(step), float(step), 0, 0)
    else:
        run.c.xq_card(0)
    V, I = run.read()
    P = float(.5 * (V * I.conj()).real.sum())
    if not np.isfinite(P) or P <= 0:
        raise ValueError("The solver found no radiated power: check the feed point and the wires")
    sc = run.c.get_structure_currents(0)
    pos, way, size, wire = run.places()
    cur = np.array(sc.get_current(), complex)[:len(pos)] * np.sqrt(power / P)
    out = Result(f, V / np.where(I == 0, 1e-300, I), z0, power, pos, way, size, wire, cur, real, notes=run.notes)
    if base:
        out.notes.append("A wire ends on the ground: its currents are those over perfect ground, and only the waves thrown off the ground are real. "
                         "Add the loss of your ground rod or radials as a load at the base")
    if step:
        rp = run.c.get_radiation_pattern(0)
        out.theta, out.phi = np.arange(nt) * float(step), np.arange(np_) * float(step)
        out.gain, out.gain_v, out.gain_h = [np.maximum(np.array(q(), float).reshape(nt, np_), -99.0)
                                            for q in (rp.get_gain, rp.get_gain_vert, rp.get_gain_horiz)]
        if base:
            out.gain_v, out.gain_h = far(out, library()[earth].props(f)[0])
            out.gain = 10 * np.log10(10 ** (out.gain_v / 10) + 10 ** (out.gain_h / 10))
        # the share radiated is the mean of the gain over the sphere, or over the sky alone above ground
        s = np.sin(np.radians(out.theta))
        w = np.ones(nt)
        w[[0, -1]] = .5
        out.efficiency = float(((10 ** (out.gain[:, :-1] / 10)).mean(1) * s * w).sum() * np.radians(step) / 2)
        if out.efficiency > 1.005:                                            # more power out than in: the solver's own error at junctions
            x = 10 * np.log10(out.efficiency)
            for g in (out.gain, out.gain_v, out.gain_h):
                g -= x
            out.notes.append(f"The solver's powers did not balance ({out.efficiency:.0%} radiated), so the gain was lowered by {x:.2f} dB")
            out.efficiency = 1.0
    return out


def far(r, eps):
    """(vertical, horizontal) gain in dBi over level ground of permittivity eps, from the currents and their reflection (Fresnel)."""
    k = 2 * np.pi * r.freq / C0
    th, ph = np.radians(r.theta), np.radians(r.phi)
    out = np.empty((2, len(th), len(ph)))
    dl = r.way * (r.amps * r.size)[:, None]
    for i, t in enumerate(th):
        s, c = np.sin(t), np.cos(t)
        q = np.sqrt(eps - s * s + 0j)
        q = -q if q.imag > 0 else q
        rv, rh = (eps * c - q) / (eps * c + q), (c - q) / (c + q)
        u = np.stack([s * np.cos(ph), s * np.sin(ph), np.full(len(ph), c)], 1)
        tv = np.stack([c * np.cos(ph), c * np.sin(ph), np.full(len(ph), -s)], 1)
        hv = np.stack([-np.sin(ph), np.cos(ph), 0 * ph], 1)
        up, down = np.exp(1j * k * (u @ r.pos.T)), np.exp(1j * k * ((u * [1, 1, -1]) @ r.pos.T))
        mir = np.array([-1, -1, 1])                                            # image currents over a perfect mirror
        ev = (up * (tv @ dl.T)).sum(1) + rv * (down * (tv @ (dl * mir).T)).sum(1)
        eh = (up * (hv @ dl.T)).sum(1) - rh * (down * (hv @ (dl * mir).T)).sum(1)
        out[:, i] = np.abs(ev) ** 2, np.abs(eh) ** 2
    out *= (ETA0 * k / (4 * np.pi)) ** 2 / (2 * ETA0) * 4 * np.pi / r.power
    return 10 * np.log10(np.maximum(out, 1e-10))


# ------------------------------------------------------------ what people ask of it

def of(design, step=5, freq=None):
    """A design solved as it stands."""
    return solve(design.model(), freq or design.freq, design.ground, design.earth, design.power, design.z0, step)


def sweep(design, freqs, progress=None, stop=None):
    """Impedance of the first feed at each frequency. The antenna keeps the size it has at its own frequency."""
    m, out = design.model(), []
    for i, f in enumerate(freqs):
        if stop and stop():
            raise Cancelled
        out.append(solve(m, f, design.ground, design.earth, 1.0, design.z0).z[0])
        if progress:
            progress((i + 1) / len(freqs))
    return np.array(out)


def band(freqs, s, most=2.0):
    """(lowest, highest) frequency round the best match where the SWR stays under `most`, or None."""
    i = int(np.argmin(s))
    if s[i] > most:
        return None
    a = b = i
    while a > 0 and s[a - 1] <= most:
        a -= 1
    while b < len(s) - 1 and s[b + 1] <= most:
        b += 1

    def edge(j, k):
        return freqs[j] + (freqs[k] - freqs[j]) * (most - s[j]) / (s[k] - s[j])
    return (edge(a, a - 1) if a > 0 else freqs[a]), (edge(b, b + 1) if b < len(s) - 1 else freqs[b])


def facts(r):
    """The numbers people quote from a pattern. Angles in degrees."""
    i, j = np.unravel_index(int(np.argmax(r.gain)), r.gain.shape)
    g, step, n = r.gain, r.phi[1] - r.phi[0], len(r.phi) - 1
    if r.ground == "free" and g[len(r.theta) // 2].max() > g[i, j] - .05:
        i = len(r.theta) // 2                                                  # level with the horizon, if it is as strong there
        j = int(np.argmax(g[i]))
    cut = g[i, :-1]
    J = j % n
    out = dict(gain=float(g[i, j]), theta=float(r.theta[i]), phi=float(r.phi[j] % 360), elevation=float(90 - r.theta[i]),
               front_back=float(cut[J] - cut[(J + n // 2) % n]), front_rear=float(cut[J] - max(cut[(J + k) % n] for k in range(n // 4, n - n // 4 + 1))),
               width_az=_width(np.roll(cut, -J), step, True))
    if r.ground == "free":
        up = np.concatenate([g[:, J], g[-2:0:-1, (J + n // 2) % n]])                  # right round, through zenith and nadir
        out["width_el"] = _width(np.roll(up, -i), step, True)
    else:
        up = np.concatenate([g[:, J][::-1], g[1:, (J + n // 2) % n]])                  # horizon to horizon
        out["width_el"] = _width(up, step, False, len(r.theta) - 1 - i)
    return out


def _width(v, step, loop, at=0):
    """Degrees between the points 3 dB below v[at], or None where it never falls that far."""
    top, n = v[at], len(v)

    def side(d):
        for k in range(1, n if loop else (n - at if d > 0 else at + 1)):
            a, b = v[(at + d * (k - 1)) % n], v[(at + d * k) % n]
            if b < top - 3:
                return (k - 1) + (a - (top - 3)) / (a - b)
        return None
    p, q = side(1), side(-1)
    if p is None or q is None or (p + q) * step >= 360:
        return None
    return float((p + q) * step)


def tune(design, name, goal="resonance", progress=None, stop=None):
    """Change one value until the antenna resonates ("resonance") or its SWR is lowest ("swr"). Returns the design and what was found."""
    from copy import deepcopy

    from scipy.optimize import brentq, minimize_scalar
    start = design.values()[name]
    if not start and name == "capacitor":
        start = design.model().loads[0].c * 1e12
    if not start:
        raise ValueError("The value to tune is zero: give it a starting size")
    d, count = deepcopy(design), [0]

    def z(k):
        if stop and stop():
            raise Cancelled
        count[0] += 1
        if progress:
            progress(min(.95, count[0] / 30))
        d.params[name] = f"{start * k:.9g}"
        return solve(d.model(), d.freq, d.ground, d.earth, 1.0, d.z0).z[0]
    span = np.linspace(.8, 1.25, 19)
    if goal == "resonance":
        x = [z(k).imag for k in span]
        hits = [i for i in range(len(span) - 1) if x[i] * x[i + 1] < 0 and (x[i + 1] > x[i] or name == "capacitor")]
        if not hits:
            raise ValueError("No resonance was found within 20% of the present size")
        i = min(hits, key=lambda i: abs(span[i] - 1))
        k = brentq(lambda q: z(q).imag, span[i], span[i + 1], xtol=1e-7)
    else:
        s = [float(swr(z(k), d.z0)) for k in span]
        i = int(np.argmin(s))
        k = minimize_scalar(lambda q: float(swr(z(q), d.z0)), bounds=(span[max(i - 1, 0)], span[min(i + 1, len(span) - 1)]), method="bounded", options=dict(xatol=1e-6)).x
    found = z(k)
    return d, dict(value=float(start * k), z=complex(found), swr=float(swr(found, d.z0)))


# ------------------------------------------------------------ NEC files

def to_nec(design):
    """The design as a NEC-2 card deck. Stepped tubes are written as the plain tubes that stand in for them."""
    m, f = design.model(), design.freq
    lam, n = C0 / f, _grid(m, C0 / f)
    out = [f"CM {design.name}, written by Antenna Test Lab", "CE"]
    for i, (w, k) in enumerate(zip(m.wires, n)):
        a, b, r = _ends(w, f / 1e6)
        out.append(f"GW {i + 1} {k} " + " ".join(f"{q:.6g}" for q in (*a, *b, r)))
    out.append(f"GE {0 if design.ground == 'free' else 1 if _on_ground(m, lam) else -1}")
    for i, w in enumerate(m.wires):
        if not library()[w.material].is_pec:
            out.append(f"LD 5 {i + 1} 0 0 {library()[w.material].sigma:.6g}")
        if w.coat:
            out.append(f"LD 2 {i + 1} 0 0 0 {coated(w.r, w.coat)[1]:.6g} 0")
    for x in m.loads:
        s = _seg(n[x.wire], x.at)
        out.append(f"LD {1 if x.parallel else 0} {x.wire + 1} {s} {s} {x.r:.6g} {x.l:.6g} {x.c:.6g}")
    if design.ground == "perfect":
        out.append("GN 1")
    elif design.ground == "real":
        e = library()[design.earth].props(f)[0]
        out.append(f"GN 2 0 0 0 {e.real:.6g} {-e.imag * 2 * np.pi * f * EPS0:.6g}")
    for x, v in zip(m.feeds, _volts(m, f, design.ground, design.earth)):
        out.append(f"EX 0 {x.wire + 1} {_seg(n[x.wire], x.at)} 0 {v.real:.6g} {v.imag:.6g}")
    for x in m.lines:
        out.append(f"TL {x.a + 1} {_seg(n[x.a], x.at_a)} {x.b + 1} {_seg(n[x.b], x.at_b)} {-x.z0 if x.crossed else x.z0:.6g} {x.length:.6g} 0 0 0 0")
    out += [f"FR 0 1 0 0 {f / 1e6:.6g} 0", f"RP 0 {37 if design.ground == 'free' else 19} 73 1000 0 0 5 5", "EN", ""]
    return "\n".join(out)


def from_nec(text, name="Imported antenna"):
    """(design, notes) from a NEC-2 card deck. What is not read is named in the notes."""
    from .antennas import Design
    d = Design(name, "own", height="0")
    tags, ends, notes, scale, skipped = [], [], [], 1.0, set()

    def num(t):
        try:
            return float(t.upper().replace("D", "E"))
        except ValueError:
            raise ValueError(f'"{t}" in the file is not a number') from None

    def where(tag, seg):
        """(wire, place) of a segment. Tag 0 counts through the whole model."""
        for i, (t, n) in enumerate(tags):
            if tag in (0, t):
                if seg <= n:
                    return i, (seg - .5) / n
                seg -= n
        raise ValueError("A card in the file names a wire or segment that does not exist")
    for line in text.splitlines():
        p = line.replace(",", " ").split()
        if not p:
            continue
        k, v = p[0].upper()[:2], p[1:]
        if k in ("CM", "CE"):
            continue
        if k == "EN":
            break
        if len(p[0]) > 2:
            v = [p[0][2:]] + v
        if k in ("GM", "GR", "GX", "GA", "GC", "GH", "SP", "SM", "NT"):
            raise ValueError(f"The file holds {k} cards, which are not read yet. Save it with every wire written out")
        if k not in ("GW", "LD", "EX", "TL", "GN", "FR", "GS"):
            if k not in ("GE", "RP", "XQ", "EK", "NE", "NH", "PT", "PL", "KH", "GD", "CP", "PQ"):
                skipped.add(k)
            continue
        x = [num(t) for t in v] + [0.0] * 12
        if k == "GW":
            if not x[8]:
                raise ValueError("The file holds tapered wires (GC cards), which are not read yet")
            tags.append((int(x[0]), int(x[1])))
            ends.append(x[2:9])
        elif k == "GS":
            scale = x[2] if len(v) > 2 else x[0]
        elif k == "EX":
            if int(x[0]) not in (0, 5):
                raise ValueError("The file is excited by a distant wave, not by a feed point")
            i, at = where(int(x[1]), int(x[2]))
            V = complex(x[4], x[5]) or 1
            d.feeds.append([i, at, abs(V), float(np.degrees(np.angle(V)))])
        elif k == "TL":
            (a, pa), (b, pb) = where(int(x[0]), int(x[1])), where(int(x[2]), int(x[3]))
            if any(x[6:10]):
                notes.append("Loads at the ends of a transmission line were left out")
            if abs(pa - .5) > .02 or abs(pb - .5) > .02:
                notes.append("A line that does not join the middles of its wires was moved there")
            d.lines.append([a, b, f"{abs(x[4]):.6g}", f"{x[5]:.6g}", x[4] < 0])
        elif k == "LD":
            t = int(x[0])
            if t in (0, 1) and int(x[2]):
                i, at = where(int(x[1]), int(x[2]))
                d.loads.append([i, at, f"{x[4]:.6g}", f"{x[5] * 1e6:.6g}", f"{x[6] * 1e12:.6g}", t == 1])
            elif t == 5:
                notes.append("Wire conductivity in the file was replaced by copper: choose the material in the wire table")
            else:
                skipped.add("LD of another kind")
        elif k == "GN":
            d.ground = {-1: "free", 1: "perfect"}.get(int(x[0]), "real")
            if d.ground == "real":
                notes.append(f"The file's ground (permittivity {x[4]:.3g}, conductivity {x[5]:.3g} S/m) was replaced by medium dry ground")
        elif x[4]:
            d.freq = x[4] * 1e6
    d.rows = [[f"Wire {i + 1}", *(f"{q * scale:.6g}" for q in e), "Copper"] for i, e in enumerate(ends)]
    if len(d.feeds) > 1:
        notes.append("The file sets voltages at several feeds; this program sets currents. Check their shares")
    if skipped:
        notes.append("Not read: " + ", ".join(sorted(skipped)))
    d.model()
    return d, sorted(set(notes))
