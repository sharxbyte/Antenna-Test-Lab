"""How strong a signal arrives over real ground: coverage, the power and height a path needs, and the best place to stand.

Path loss is free space, plus diffraction over the terrain (ITU-R P.526-16, 4.5.2, the "complete method"), plus the loss a
low antenna has over flat ground, plus gases and rain. It describes ground-level radio above about 30 MHz. Below that it
gives the ground wave only roughly, and the waves that come back from the ionosphere are not in it.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import air, obstacles
from .const import C0, EARTH_R_EFF, Cancelled
from .materials import library

AE = EARTH_R_EFF / 1000                      # km
# ITU-R P.372-18, Table 1: noise figure = c - d log10(MHz), 0.3 to 250 MHz
NOISE = {"City": (76.8, 27.7), "Residential": (72.5, 27.7), "Rural": (67.2, 27.7), "Quiet rural": (53.6, 28.6)}
GALAXY = (52.0, 23.0)


@dataclass
class Receiver:
    """What listens. Every number is the user's to change."""
    name: str = "Handheld"
    height: float = 1.5                      # m above the ground
    gain: float = 0.0                        # dBi, with its feed line taken off
    width: float = 12_500.0                  # Hz
    figure: float = 6.0                      # dB, the receiver's own noise
    need: float = 10.0                       # dB the signal must stand above the noise
    area: str = "Residential"


# Starting points for planning, not measurements of any radio: read the real numbers from its data sheet
MODES = {"Narrow FM voice": (12_500, 12.0), "Wide FM voice": (25_000, 12.0), "SSB voice": (2_700, 10.0), "CW": (500, 5.0), "FT8": (2_500, -20.0),
         "Digital voice (DMR, P25)": (12_500, 12.0), "LoRa, SF12 at 125 kHz": (125_000, -20.0), "LoRa, SF7 at 125 kHz": (125_000, -7.5),
         "FM broadcast, mono": (200_000, 20.0), "Wi-Fi, slowest rate, 20 MHz": (20e6, 4.0), "Wi-Fi, fast, 20 MHz": (20e6, 25.0), "LTE, cell edge, 10 MHz": (9e6, -5.0)}


def noise_dbm(f, rx):
    """Noise at the receiver, from outside and its own, in dBm. The outside part is only known from 0.3 to 250 MHz; above
    that the city line is carried on as long as it stays above zero, which is an estimate."""
    mhz = f / 1e6
    c, d = NOISE[rx.area]
    fa = max(c - d * np.log10(mhz), GALAXY[0] - GALAXY[1] * np.log10(mhz))
    total = 10 ** (fa / 10) + 10 ** (rx.figure / 10) - 1
    return float(-173.98 + 10 * np.log10(max(total, 1e-3)) + 10 * np.log10(rx.width))


def free_space(f, d):
    return 20 * np.log10(4 * np.pi * np.maximum(d, 1e-3) * f / C0)


# ------------------------------------------------------------ diffraction, ITU-R P.526-16. Distances in km, heights in m

def _J(v):
    return 6.9 + 20 * np.log10(np.sqrt((v - .1) ** 2 + 1) + v - .1) if v > -.78 else 0.0


def _bullington(d, h, hts, hrs, lam):
    """4.5.1, eqs. 49 to 57. d: profile distances from 0, h: heights, hts and hrs: antenna heights above sea level."""
    D, di, hi = d[-1], d[1:-1], h[1:-1]
    if not len(di):
        return 0.0
    C = 1 / AE
    up = hi + 500 * C * di * (D - di)
    st, s = ((up - hts) / di).max(), (hrs - hts) / D
    if st < s:
        v = ((up - (hts * (D - di) + hrs * di) / D) * np.sqrt(.002 * D / (lam * di * (D - di)))).max()
    else:
        sr = ((up - hrs) / (D - di)).max()
        b = (hrs - hts + sr * D) / (st + sr)
        b = min(max(b, 1e-6), D - 1e-6)
        v = (hts + st * b - (hts * (D - b) + hrs * b) / D) * np.sqrt(.002 * D / (lam * b * (D - b)))
    L = _J(float(v))
    return L + (1 - np.exp(-L / 6)) * (10 + .02 * D)


def _first_term(D, h1, h2, f, ae, eps, sig, pol):
    """3.1.1: loss against free space in dB, first term of the residue series."""
    K = .36 * (ae * f) ** (-1 / 3) * ((eps - 1) ** 2 + (18000 * sig / f) ** 2) ** -.25
    if pol == "V":
        K *= np.sqrt(eps ** 2 + (18000 * sig / f) ** 2)
    b = (1 + 1.6 * K ** 2 + .67 * K ** 4) / (1 + 4.5 * K ** 2 + 1.53 * K ** 4)
    X = 2.188 * b * f ** (1 / 3) * ae ** (-2 / 3) * D
    F = 11 + 10 * np.log10(X) - 17.6 * X if X >= 1.6 else -20 * np.log10(X) - 5.6488 * X ** 1.425

    def G(h):
        B = b * 9.575e-3 * b * f ** (2 / 3) * ae ** (-1 / 3) * h
        g = 17.6 * np.sqrt(B - 1.1) - 5 * np.log10(B - 1.1) - 8 if B > 2 else 20 * np.log10(B + .1 * B ** 3) if B > 0 else -np.inf
        return max(g, 2 + 20 * np.log10(K))
    return -(F + G(h1) + G(h2))


def _sphere(D, h1, h2, f, eps, sig, pol):
    """3.2, eqs. 21 to 25: diffraction over a smooth Earth at any distance."""
    h1, h2 = max(h1, 0.0), max(h2, 0.0)
    lam = C0 / (f * 1e6)
    if D >= np.sqrt(2 * AE) * (np.sqrt(h1 * .001) + np.sqrt(h2 * .001)):
        return max(0.0, _first_term(D, h1, h2, f, AE, eps, sig, pol))
    a = AE * 1000                                                              # self-consistent, m
    d = D * 1000
    c, m = (h1 - h2) / (h1 + h2), d * d / (4 * a * (h1 + h2))
    b = 2 * np.sqrt((m + 1) / (3 * m)) * np.cos(np.pi / 3 + np.arccos(np.clip(3 * c / 2 * np.sqrt(3 * m / (m + 1) ** 3), -1, 1)) / 3)
    d1 = d / 2 * (1 + b)
    d2 = d - d1
    h = ((h1 - d1 * d1 / (2 * a)) * d2 + (h2 - d2 * d2 / (2 * a)) * d1) / d
    need = .552 * np.sqrt(max(d1 * d2, 0) * lam / d)
    if need <= 0 or h > need:
        return 0.0
    A = _first_term(D, h1, h2, f, .5 * (D / (np.sqrt(h1 * .001) + np.sqrt(h2 * .001))) ** 2, eps, sig, pol)
    return 0.0 if A < 0 else (1 - h / need) * A


def diffraction(d, h, tx, rx, f, eps=15.0, sig=.005, pol="V"):
    """4.5.2, eqs. 58 to 66: loss in dB beyond free space. d (m) from 0, ground heights h, antennas at heights tx and rx, all
    above sea level; f in Hz."""
    d, f = np.asarray(d, float) / 1000, f / 1e6
    h = np.asarray(h, float)
    D, lam = d[-1], C0 / (f * 1e6)
    if D <= 0 or len(d) < 3:
        return 0.0
    La = _bullington(d, h, tx, rx, lam)
    a, b = d[1:], d[:-1]
    v1 = ((a - b) * (h[1:] + h[:-1])).sum()
    v2 = ((a - b) * (h[1:] * (2 * a + b) + h[:-1] * (a + 2 * b))).sum()
    s, r = (2 * v1 * D - v2) / D ** 2, (v2 - v1 * D) / D ** 2
    di = d[1:-1]
    ho = h[1:-1] - (tx * (D - di) + rx * di) / D
    top = ho.max()
    if top > 0:
        at, ar = (ho / di).max(), (ho / (D - di)).max()
        s, r = s - top * at / (at + ar), r - top * ar / (at + ar)
    t1, t2 = tx - min(s, h[0]), rx - min(r, h[-1])
    Ls = _bullington(d, np.zeros(len(d)), t1, t2, lam)
    return float(La + max(_sphere(D, t1, t2, f, eps, sig, pol) - Ls, 0.0))


# ------------------------------------------------------------ one path

def flat_ground(f, d, h1, h2, eps, pol="V"):
    """dB lost against free space because the wave off level ground nearly cancels the direct one near grazing. Heights are never
    taken lower than Bullington's least effective height, which lets a wave hug the ground (K. Bullington, "Radio propagation at
    frequencies above 30 megacycles", 1947; formula entered from memory). Ripples closer in are left out."""
    z = np.sqrt(eps - 1 + 0j) / (eps if pol == "V" else 1)
    h0 = C0 / f / (2 * np.pi * abs(z))
    a, b = np.hypot(h1, h0), np.hypot(h2, h0)
    x = 2 * np.pi * a * b / (C0 / f * np.maximum(d, 1.0))
    return np.where(x < .5, -20 * np.log10(2 * np.minimum(x, .5)), 0.0)


def _ground(site, x, y, f):
    """(complex permittivity, conductivity) at a point."""
    eps = complex(air._surface_eps(site, f, float(x), float(y))[0])
    return eps, -eps.imag * 2 * np.pi * f * 8.8541878128e-12


def loss(site, a, b, f, pol="V", profile=None):
    """dB between two places. a, b: (x, y, height above the ground). Returns {part: dB} with "total"."""
    d, g = profile if profile is not None else line(site, a, b)
    ha, hb = g[0] + a[2], g[-1] + b[2]
    D = float(max(np.hypot(d[-1], ha - hb), 1.0))
    eps, sig = _ground(site, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, f)
    out = dict(free=float(free_space(f, D)))
    out["terrain"] = diffraction(d, g, ha, hb, f, eps.real, sig, pol) if d[-1] > 1 else 0.0
    near = float(flat_ground(f, D, a[2], b[2], eps, pol))
    out["ground"] = max(0.0, near - out["terrain"])                            # both describe the same cancelling near grazing: the larger counts
    gas, wet = air.path_loss(f, ha, hb, D, site.weather, pol if pol in "HV" else "V") if f >= 1e9 else (0.0, 0.0)
    out["air"] = float(gas) + float(wet)
    out["barriers"] = float(obstacles.ray(site.things, site, a[:2], np.arctan2(b[1] - a[1], b[0] - a[0]), d[-1:], ha, hb, f)[0]) if site.things and d[-1] > .2 else 0.0
    out["total"] = sum(out.values())
    return out


def line(site, a, b, n=None):
    """(distances, ground with its trees and buildings) from a to b. The two antennas stand in a clearing."""
    D = float(np.hypot(b[0] - a[0], b[1] - a[1]))
    n = n or int(np.clip(D / 60, 24, 400))
    return radial(site, a, np.arctan2(b[1] - a[1], b[0] - a[0]), np.linspace(0, D, n), True)


def radial(site, a, angle, d, clear=False):
    """Ground along a straight line at the distances d."""
    from .ground import CLEARING
    x, y = a[0] + np.cos(angle) * d, a[1] + np.sin(angle) * d
    g = site.surface(x, y)
    if site.cover_strokes or site.cover_import or site.cover_grid is not None:
        c = np.where(d > CLEARING, site.cover_height(x, y), 0.0)
        if clear:
            c = np.where(d < d[-1] - CLEARING, c, 0.0)
        g = g + c
    return d, g


# ------------------------------------------------------------ the transmitting station

@dataclass
class Transmitter:
    """A station ready to use: where it stands, what it feeds its antenna, and how that antenna throws it."""
    x: float
    y: float
    height: float
    freq: float
    power: float                             # W into the antenna
    pattern: object = None                   # nec.Result with a pattern, worked out in free space; None: the same gain everywhere
    gain: float = 2.15                       # dBi, used without a pattern
    turn: float = 0.0                        # degrees the pattern is turned, from x towards y
    pol: str = "V"
    name: str = "Station"
    line: float = 0.0                        # dB its feed line takes from what it receives

    def towards(self, az, el):
        """dBi towards azimuths and elevations in radians."""
        if self.pattern is None:
            return self.gain + 0 * np.asarray(az, float)
        return read_gain(self.pattern, 90 - np.degrees(el), np.degrees(az) - self.turn)

    def eirp(self, az, el):
        """dBm towards azimuths and elevations in radians."""
        return 10 * np.log10(max(self.power, 1e-12) * 1000) + self.towards(az, el)


def read_gain(r, theta, phi):
    """dBi at any angles in degrees, between the solved directions."""
    theta, phi = np.broadcast_arrays(np.asarray(theta, float), np.mod(np.asarray(phi, float), 360))
    step = r.theta[1] - r.theta[0]
    i, j = np.clip(theta / step, 0, len(r.theta) - 1.000001), phi / step
    a, b = i.astype(int), np.minimum(j.astype(int), len(r.phi) - 2)
    u, v = i - a, j - b
    g = 10 ** (r.gain / 10)
    return 10 * np.log10(g[a, b] * (1 - u) * (1 - v) + g[a + 1, b] * u * (1 - v) + g[a, b + 1] * (1 - u) * v + g[a + 1, b + 1] * u * v)


def polarisation(r):
    """"V" or "H": which the antenna sends more strongly towards the horizon where it is strongest."""
    i = int(np.argmin(abs(r.theta - 90)))
    j = int(np.argmax(r.gain[i]))
    return "V" if r.gain_v[i, j] >= r.gain_h[i, j] else "H"


def receive(site, tx, rx, b):
    """The whole budget of one path, to a point b = (x, y)."""
    a, q = (tx.x, tx.y, tx.height), (b[0], b[1], rx.height)
    pr = line(site, a, q)
    L = loss(site, a, q, tx.freq, tx.pol, pr)
    D = float(pr[0][-1])
    el = np.arctan2(pr[1][-1] + rx.height - pr[1][0] - tx.height, max(D, 1.0))
    e = float(tx.eirp(np.arctan2(b[1] - a[1], b[0] - a[0]), el))
    noise = noise_dbm(tx.freq, rx)
    dbm = e - L["total"] + rx.gain
    return dict(eirp=e, loss=L, dbm=dbm, noise=noise, margin=dbm - noise - rx.need, distance=D, profile=pr, power=float(tx.power * 10 ** (-(dbm - noise - rx.need) / 10)))


def coverage(site, tx, rx, reach, rays=120, rings=80, progress=None, stop=None):
    """Margin in dB over what the receiver needs, on rings round the station: dict(az, d, dbm (rays, rings), margin, ...)."""
    az = np.arange(rays) * 2 * np.pi / rays
    d = reach * np.linspace(0, 1, rings + 1)[1:] ** 1.3                        # closer rings near the station
    out, f = np.empty((rays, rings)), tx.freq
    bent = np.zeros((rays, rings))                                             # dB lost by diffraction over hills and the curve, where it, not the ground's reflection, decides
    from .ground import CLEARING
    near = [t for t in site.things if obstacles.gap(t, tx.x, tx.y) < reach]
    for i, t in enumerate(az):
        if stop and stop():
            raise Cancelled
        n = int(np.clip(reach / 60, 60, 360))
        s = np.linspace(0, reach, n)
        _, g = radial(site, (tx.x, tx.y), t, s)
        x, y = tx.x + np.cos(t) * d, tx.y + np.sin(t) * d
        bare = site.surface(x, y)
        eps, sig = _ground(site, tx.x + np.cos(t) * reach / 2, tx.y + np.sin(t) * reach / 2, f)
        ha = g[0] + tx.height
        for j, D in enumerate(d):
            m = s < D - (CLEARING if D > 2 * CLEARING else 0)
            ds, h = np.r_[s[m], D], np.r_[g[m], bare[j]]
            hb = bare[j] + rx.height
            R = np.hypot(D, ha - hb)
            T = diffraction(ds, h, ha, hb, f, eps.real, sig, tx.pol) if len(ds) > 2 else 0.0
            flat = float(flat_ground(f, R, tx.height, rx.height, eps, tx.pol))
            out[i, j] = free_space(f, R) + max(T, flat)
            bent[i, j] = T if T > flat else 0.0
        if f >= 1e9:
            gas, wet = air.path_loss(f, np.full(rings, ha), bare + rx.height, d, site.weather, tx.pol if tx.pol in "HV" else "V")
            out[i] += gas + wet
        if near:
            out[i] += obstacles.ray(near, site, (tx.x, tx.y), t, d, ha, bare + rx.height, f)
        out[i] = tx.eirp(np.full(rings, t), np.arctan2(bare + rx.height - ha, d)) - out[i] + rx.gain
        if progress:
            progress((i + 1) / rays)
    noise = noise_dbm(f, rx)
    margin = out - noise - rx.need
    ring = np.diff(np.r_[0, d] ** 2) * np.pi / rays
    return dict(az=az, d=d, dbm=out, margin=margin, diffraction=bent, noise=noise, area=float(((margin >= 0) * ring).sum()), whole=float(np.pi * reach ** 2),
                farthest=float((d * (margin >= 0)).max()), reach=reach, at=(tx.x, tx.y), height=rx.height)


def need_height(site, tx, rx, b, most=60.0, progress=None, stop=None):
    """(heights, margins, lowest height that works or None) for one path."""
    from dataclasses import replace
    h = np.unique(np.round(np.geomspace(2, max(most, 3), 30), 1))
    m = []
    for i, x in enumerate(h):
        if stop and stop():
            raise Cancelled
        m.append(receive(site, replace(tx, height=float(x)), rx, b)["margin"])
        if progress:
            progress((i + 1) / len(h))
    m = np.array(m)
    ok = np.nonzero(m >= 0)[0]
    return h, m, (float(h[ok[0]]) if len(ok) else None)


def best_place(site, tx, rx, reach, spots=None, search=None, tries=49, progress=None, stop=None):
    """Try the station at many places within `search` metres of where it stands. spots: [(x, y)] that must be reached, scored
    by the worst of them; without any, by the area covered within `reach`. Returns places sorted best first: (score, x, y, ground)."""
    from dataclasses import replace
    k = int(np.sqrt(tries))
    g = np.linspace(-1, 1, k) * (search or reach / 2)
    out = []
    for i, (dx, dy) in enumerate((a, b) for a in g for b in g):
        if stop and stop():
            raise Cancelled
        t = replace(tx, x=tx.x + dx, y=tx.y + dy)
        if not bool(site.is_water(t.x, t.y)):
            if spots:
                score = min(receive(site, t, rx, p)["margin"] for p in spots)
            else:
                score = coverage(site, t, rx, reach, 24, 16)["area"] / 1e6
            out.append((float(score), float(t.x), float(t.y), float(site.surface(t.x, t.y))))
        if progress:
            progress((i + 1) / (k * k))
    if not out:
        raise ValueError("Every place tried is under water")
    return sorted(out, reverse=True)


def between(site, stations, rx):
    """Every pair of stations, both ways. stations: Transmitters; a station receives with its own antenna, its own feed line and
    the receiver's bandwidth, noise and need. Returns [dict(a, b, distance, loss, ways: [(from, to, dbm, margin, gain sent, gain
    received)], why)]; why says when a pair cannot hear each other at all."""
    out = []
    for i, a in enumerate(stations):
        for j in range(i + 1, len(stations)):
            b = stations[j]
            q = dict(a=i, b=j, distance=float(np.hypot(b.x - a.x, b.y - a.y)), ways=[], why="")
            out.append(q)
            if q["distance"] < 1:
                q["why"] = "They stand at the same place"
                continue
            if abs(a.freq - b.freq) > max(rx.width, 1e-4 * a.freq):
                q["why"] = f"Their antennas are for different frequencies ({a.freq / 1e6:.6g} and {b.freq / 1e6:.6g} MHz)"
                continue
            A, B = (a.x, a.y, a.height), (b.x, b.y, b.height)
            d, g = line(site, A, B)
            L = loss(site, A, B, a.freq, a.pol, (d, g))
            az, el = np.arctan2(b.y - a.y, b.x - a.x), np.arctan2(g[-1] + b.height - g[0] - a.height, max(d[-1], 1.0))
            ga, gb = float(a.towards(az, el)), float(b.towards(az + np.pi, -el))
            cross = 20.0 if a.pol != b.pol else 0.0
            noise = noise_dbm(a.freq, rx)
            q.update(loss=L, gains=(ga, gb), cross=cross, profile=(d, g))
            for s, r, gs, gr in ((a, b, ga, gb), (b, a, gb, ga)):
                dbm = 10 * np.log10(max(s.power, 1e-12) * 1000) + gs + gr - L["total"] - cross - r.line
                q["ways"].append(dict(sender=s.name, hearer=r.name, dbm=float(dbm), margin=float(dbm - noise - rx.need)))
    return out


def known_grounds():
    return [g for g in air.GROUNDS if g in library()]
