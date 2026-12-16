"""What air, rain and the ground do to a radio signal on its way."""
from __future__ import annotations

import csv
from functools import lru_cache

import numpy as np

from .const import C0, EARTH_R_EFF, data_dir
from .materials import library

GROUNDS = ["Very dry ground (ITU)", "Medium dry ground (ITU)", "Wet ground (ITU)", "Concrete (ITU)"]
SIGHT = 23_000.0                      # m, how far one can see on a clear day
HAZE_TOP = 1200.0                     # m, height over which haze thins to a third
CEILING = 62.5                        # %, cover from which a cloud layer blocks the view. Aviation counts five eighths as a ceiling
# 58% at 15 C is the 7.5 g/m3 used by the ITU. fog: how far one can see in it, 0 for none
CLEAR = dict(temp=15.0, humidity=58.0, rain=0.0, rain_top=3000.0, fog=0.0, fog_top=200.0, cloud=None, cloud_base=500.0, cloud_top=1200.0,
             cloud_water=.28, cloud_cover=100.0)


@lru_cache(maxsize=None)
def _table(name):
    with open(data_dir() / f"air/{name}.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))[1:]


@lru_cache(maxsize=None)
def _lines(name):
    return np.array(_table(name), float).T


def vapour_density(temp_c, humidity):
    """g/m3 from relative humidity in percent (Magnus form, as in ITU-R P.453)."""
    e = humidity / 100 * 6.1121 * np.exp(17.502 * temp_c / (temp_c + 240.97))
    return 216.7 * e / (temp_c + 273.15)


def gas_loss(f, temp_c=15.0, total_hpa=1013.25, vapour=7.5):
    """Loss in dB/km in clear air (ITU-R P.676-13, Annex 1, eqs. 1 to 9)."""
    f, T = f / 1e9, temp_c + 273.15
    th, e = 300 / T, vapour * T / 216.7
    p = total_hpa - e

    def shape(f0, w, d):
        return f / f0 * ((w - d * (f0 - f)) / ((f0 - f) ** 2 + w ** 2) + (w - d * (f0 + f)) / ((f0 + f) ** 2 + w ** 2))
    f0, a1, a2, a3, a4, a5, a6 = _lines("oxygen_lines")
    w = np.sqrt((a3 * 1e-4 * (p * th ** (.8 - a4) + 1.1 * e * th)) ** 2 + 2.25e-6)
    n = (a1 * 1e-7 * p * th ** 3 * np.exp(a2 * (1 - th)) * shape(f0, w, (a5 + a6 * th) * 1e-4 * (p + e) * th ** .8)).sum()
    d = 5.6e-4 * (p + e) * th ** .8
    n += f * p * th ** 2 * (6.14e-5 / (d * (1 + (f / d) ** 2)) + 1.4e-12 * p * th ** 1.5 / (1 + 1.9e-5 * f ** 1.5))
    f0, b1, b2, b3, b4, b5, b6 = _lines("water_vapour_lines")
    w = b3 * 1e-4 * (p * th ** b4 + b5 * e * th ** b6)
    w = .535 * w + np.sqrt(.217 * w ** 2 + 2.1316e-12 * f0 ** 2 / th)
    n += (b1 * .1 * e * th ** 3.5 * np.exp(b2 * (1 - th)) * shape(f0, w, 0)).sum()
    return float(.1820 * f * n)


def rain_coefficients(f, pol):
    """(k, alpha) for 1 to 1000 GHz (ITU-R P.838-3, eqs. 2 and 3). Circular polarisation ("CS", "CO"): eqs. 4 and 5
    with a tilt of 45 degrees, k = (kH + kV) / 2 and alpha = (kH aH + kV aV) / 2k."""
    if pol in ("CS", "CO"):
        (kh, ah), (kv, av) = rain_coefficients(f, "H"), rain_coefficients(f, "V")
        k = (kh + kv) / 2
        return k, (kh * ah + kv * av) / (2 * k)
    out, x = [], np.log10(f / 1e9)
    for name in ("k" + pol, "a" + pol):
        r = [q for q in _table("rain_coefficients") if q[0] == name]
        a, b, c = np.array([q[2:5] for q in r], float).T
        v = (a * np.exp(-((x - b) / c) ** 2)).sum() + float(r[0][5]) * x + float(r[0][6])
        out.append(10 ** v if name[0] == "k" else v)
    return float(out[0]), float(out[1])


def rain_loss(f, rate, pol="V"):
    """dB/km for rain in mm/h. Below 1 GHz rain is ignored."""
    if rate <= 0 or f < 1e9:
        return 0.0
    k, a = rain_coefficients(f, pol)
    return k * rate ** a


@lru_cache(maxsize=1)
def clouds():
    """{kind of cloud: its usual base, top (m), water (g/m3), cover (%) and drop size (m)}."""
    return {r[0]: dict(cloud_base=float(r[1]), cloud_top=float(r[2]), cloud_water=float(r[3]), cloud_cover=float(r[4]), drops=float(r[5]) * 1e-6)
            for r in _table("clouds")}


def droplet_loss(f, temp_c=0.0):
    """dB/km for each g/m3 of water in fog or cloud (ITU-R P.840-9, eqs. 2 to 10), up to 200 GHz."""
    f, t = f / 1e9, 300 / (temp_c + 273.15) - 1
    e0, e2 = 77.66 + 103.3 * t, 3.52
    e1 = .0671 * e0
    fp = 20.20 - 146 * t + 316 * t ** 2
    fs = 39.8 * fp
    im = f * (e0 - e1) / (fp * (1 + (f / fp) ** 2)) + f * (e1 - e2) / (fs * (1 + (f / fs) ** 2))
    re = (e0 - e1) / (1 + (f / fp) ** 2) + (e1 - e2) / (1 + (f / fs) ** 2) + e2
    return float(.819 * f / (im * (1 + ((2 + re) / im) ** 2)))


def fog_water(sight):
    """g/m3 in fog one can see `sight` m through, on the line between the two fogs given in ITU-R P.840-9, p. 2."""
    return 0.0 if sight <= 0 else .5 * (50 / sight) ** (np.log(10) / np.log(6))


def _shares(z1, z2, low, high):
    """Share of a straight path between two heights that lies between low and high."""
    a, b = np.minimum(z1, z2), np.maximum(z1, z2)
    flat = b - a < 1e-6
    return np.where(flat, (a >= low) & (a <= high), np.clip(np.minimum(b, high) - np.maximum(a, low), 0, None) / np.where(flat, 1, b - a))


def light_loss(wave, z1, z2, length, weather=None):
    """How far light of one wavelength is dimmed along a path, as a power of e (Kruse's rule for haze, as changed by Kim for fog).

    Cloud that covers less than CEILING is taken to leave gaps to see through.
    """
    w = {**CLEAR, **(weather or {})}

    def per_m(sight):
        v = sight / 1000
        q = 1.6 if v > 50 else 1.3 if v > 6 else .16 * v + .34 if v > 1 else v - .5 if v > .5 else 0.0
        return 3.912 / sight * (wave / .55e-6) ** -q
    a, b = sorted((max(z1, 0.0), max(z2, 0.0)))
    thin = np.exp(-a / HAZE_TOP) if b - a < 1 else HAZE_TOP / (b - a) * (np.exp(-a / HAZE_TOP) - np.exp(-b / HAZE_TOP))
    out = per_m(SIGHT) * length * thin
    if w["fog"]:
        out += per_m(w["fog"]) * length * float(_shares(a, b, 0.0, w["fog_top"]))
    if w["cloud"] and w["cloud_cover"] >= CEILING:
        drops = clouds().get(w["cloud"], dict(drops=1e-5))["drops"]
        out += 1.5 * w["cloud_water"] * 1e-6 / drops * length * float(_shares(a, b, w["cloud_base"], w["cloud_top"]))
    return float(out)


def path_loss(f, z1, z2, length, weather=CLEAR, pol="V"):
    """(clear-air loss, loss in rain, fog and cloud) in dB along straight paths between heights z1 and z2 in metres.

    Air follows the standard atmosphere and water vapour halves every 1.4 km (a scale height of 2 km).
    """
    z1, z2, length = np.broadcast_arrays(*[np.asarray(x, float) for x in (z1, z2, length)])
    w = {**CLEAR, **(weather or {})}
    h = np.linspace(0, max(float(np.max(z1, initial=0)), float(np.max(z2, initial=0)), 1.0), 24)
    v0 = vapour_density(w["temp"], w["humidity"])
    g = np.array([gas_loss(f, w["temp"] - .0065 * min(x, 11_000), 1013.25 * max(1 - 2.25577e-5 * min(x, 20_000), .05) ** 5.2559,
                           v0 * np.exp(-x / 2000)) for x in h])
    s = np.linspace(0, 1, 25)
    z = np.maximum(z1[..., None] + (z2 - z1)[..., None] * s, 0)
    gas = np.interp(z, h, g).mean(-1) * length / 1000
    wet = (z <= w["rain_top"]).mean(-1)
    lost = rain_loss(f, w["rain"], pol) * wet * length / 1000
    if w["fog"]:
        lost = lost + droplet_loss(f, w["temp"]) * fog_water(w["fog"]) * _shares(np.maximum(z1, 0), np.maximum(z2, 0), 0.0, w["fog_top"]) * length / 1000
    if w["cloud"] and clouds().get(w["cloud"], dict(drops=0))["drops"] < 2e-5:             # ice hardly absorbs radio waves
        cold = max(w["temp"] - .0065 * (w["cloud_base"] + w["cloud_top"]) / 2, -20.0)
        lost = lost + (droplet_loss(f, cold) * w["cloud_water"] * w["cloud_cover"] / 100
                       * _shares(z1, z2, w["cloud_base"], w["cloud_top"]) * length / 1000)
    return gas, lost


def sea_permittivity(f, t=10.0, s=35.0):
    """ITU-R P.527-6, eqs. 8 to 27. Loss is negative imaginary."""
    f = f / 1e9
    th = 300 / (t + 273.15) - 1
    es = 77.66 + 103.3 * th
    e1, ei = .0671 * es, 3.52 - 7.52 * th
    f1 = 20.20 - 146.4 * th + 316 * th ** 2
    f2 = 39.8 * f1
    ess = es * np.exp(-3.33330e-3 * s + 4.74868e-6 * s ** 2)
    f1s = f1 * (1 + s * (2.3232e-3 - 7.9208e-5 * t + 3.6764e-6 * t ** 2 + 3.5594e-7 * t ** 3 + 8.9795e-9 * t ** 4))
    e1s = e1 * np.exp(-6.28908e-3 * s + 1.76032e-4 * s ** 2 - 9.22144e-5 * t * s)
    f2s = f2 * (1 + s * (-1.99723e-2 + 1.81176e-4 * t))
    eis = ei * (1 + s * (-2.04265e-3 + 1.57883e-4 * t))
    s35 = 2.903602 + 8.607e-2 * t + 4.738817e-4 * t ** 2 - 2.991e-6 * t ** 3 + 4.3047e-9 * t ** 4
    r15 = s * (37.5109 + 5.45216 * s + 1.4409e-2 * s ** 2) / (1004.75 + 182.283 * s + s ** 2)
    a0 = (6.9431 + 3.2841 * s - 9.9486e-2 * s ** 2) / (84.850 + 69.024 * s + s ** 2)
    a1 = 49.843 - .2276 * s + .198e-2 * s ** 2
    sig = s35 * r15 * (1 + a0 * (t - 15) / (a1 + t))
    a, b = 1 + (f / f1s) ** 2, 1 + (f / f2s) ** 2
    return ((ess - e1s) / a + (e1s - eis) / b + eis
            - 1j * (f / f1s * (ess - e1s) / a + f / f2s * (e1s - eis) / b + 18 * sig / f))


def fresnel(eps, grazing, pol):
    """Reflection of level ground at a grazing angle. Close to -1 for both polarizations near zero."""
    s = np.sin(grazing)
    q = np.sqrt(eps - np.cos(grazing) ** 2 + 0j)
    q = np.where(q.imag > 0, -q, q)
    h, v = (s - q) / (s + q), (eps * s - q) / (eps * s + q)
    if pol in ("CS", "CO"):                          # circular: the mean of the two (the part that keeps its sense
        return (h + v) / 2                           # on the transmitter's own channel); approximate
    return h if pol == "H" else v


def _surface_eps(site, f, x, y):
    """(permittivity, RMS roughness) of the ground or water at a point."""
    sea = bool(site.is_water(x, y))
    kind = None if sea else site.ground_type(x, y)
    if kind is not None and kind.material == "water":                  # a lake or river: fresh water
        return sea_permittivity(f, site.water_temp, 0.0), site.waves / 4
    if sea:
        return sea_permittivity(f, site.water_temp, site.salinity), site.waves / 4
    return library()[kind.material if kind else site.ground].props(f)[0], site.rough


def multipath(site, a, b, dist, ground, f, pol="V", pattern=None):
    """Field at b relative to free space, with every bounce off the terrain between a and b: (factor, bounces).

    dist and ground are site.profile(a, b). In the plane through a and b, with the Earth's bulge added to the heights,
    a bounce is wherever one stretch of the profile mirrors a toward b, both legs clear of the ground. Each takes the
    reflection of the ground type there (Fresnel), lowered by its roughness and by how far the terrain within its first
    Fresnel zone strays from a flat slope (Rayleigh: exp(-2 (k s sin g)^2), with s the two added in quadrature), and by
    the spreading of a curved Earth. On level ground this is the single bounce of ground_factor.
    """
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = np.asarray(dist, float)
    D = float(d[-1])
    if D < 1 or not site.reflect:
        return 1.0, 0
    bulge = d * (D - d) / (2 * EARTH_R_EFF)
    h = np.asarray(ground, float) + bulge
    lam, k = C0 / f, 2 * np.pi * f / C0
    A, B = np.array([0.0, a[2]]), np.array([D, b[2]])
    P0, P1 = np.c_[d[:-1], h[:-1]], np.c_[d[1:], h[1:]]
    t = P1 - P0
    t /= np.linalg.norm(t, axis=1)[:, None]
    nrm = np.c_[-t[:, 1], t[:, 0]]                                  # up from each stretch
    # mirror b in each stretch's line and meet the line from a to that image
    Bm = B - 2 * ((B - P0) * nrm).sum(1)[:, None] * nrm
    sa, sb = ((A - P0) * nrm).sum(1), ((Bm - P0) * nrm).sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        w = sa / (sa - sb)
    P = A + w[:, None] * (Bm - A)
    along = ((P - P0) * t).sum(1) / np.linalg.norm(P1 - P0, axis=1)
    hits = np.nonzero((sa > 0) & (w > 0) & (w < 1) & (along >= 0) & (along < 1))[0]
    total, n, last = 0j, 0, -np.inf
    for i in hits:
        p = P[i]
        d1, d2 = float(p[0]), D - float(p[0])
        if d1 <= 0 or d2 <= 0:
            continue
        clear = True
        for q, e in ((A, p), (p, B)):                               # both legs above the ground, a little short of the bounce
            m = (d > min(q[0], e[0]) + 1e-6 * D) & (d < max(q[0], e[0]) - 1e-6 * D)
            line = q[1] + (e[1] - q[1]) * (d[m] - q[0]) / (e[0] - q[0])
            if np.any(h[m] > line + .05 * np.sqrt(lam * min(d1, d2))):
                clear = False
                break
        if not clear:
            continue
        u = (p - A) / np.linalg.norm(p - A)
        g = float(np.arcsin(np.clip(-(u * nrm[i]).sum(), -1, 1)))     # grazing angle on that stretch
        if g <= 0:
            continue
        zone = np.sqrt(lam * d1 * d2 / D) / np.sin(g)               # half the first Fresnel zone's length along the ground
        if p[0] - last < zone:                                      # the same bounce found on the next stretch
            continue
        last = p[0]
        near = np.abs(d - p[0]) <= max(zone, d[1] - d[0])
        z = np.asarray(ground, float)[near]
        stray = float(np.std(z - np.polyval(np.polyfit(d[near], z, 1), d[near]))) if near.sum() > 2 else 0.0
        x, y = a[:2] + (b - a)[:2] * p[0] / D
        eps, rough = _surface_eps(site, f, x, y)
        s = np.hypot(rough, stray)
        r = complex(fresnel(eps, g, pol)) * np.exp(-2 * (k * s * np.sin(g)) ** 2)
        r /= np.sqrt(1 + 2 * d1 * d2 / (EARTH_R_EFF * D * np.sin(g)))
        if pattern is not None:
            dz = p[1] - a[2]
            ang = np.arctan2(dz, d1)
            r *= pattern(np.r_[(b - a)[:2] / D * np.cos(ang), np.sin(ang)])
        extra = np.linalg.norm(p - A) + np.linalg.norm(B - p) - np.linalg.norm(B - A)
        total += r * np.exp(-1j * k * extra)
        n += 1
    return abs(1 + total), n


def ground_factor(site, a, b, f, pol="V", pattern=None):
    """Field at b relative to free space, with one bounce off the ground or sea between a and b.

    pattern(direction unit vector) gives the antenna's field toward the bounce, relative to the straight
    path. The surface is taken as level where the bounce happens, on an Earth with normal refraction.
    """
    a, b = np.asarray(a, float), np.asarray(b, float)
    D = float(np.hypot(*(b - a)[:2]))
    if D < 1 or not site.reflect:
        return 1.0
    d1 = D / 2
    for _ in range(30):                               # the bounce divides the path as the two heights do
        p = a[:2] + (b - a)[:2] * d1 / D
        z = float(site.surface(*p))
        h1, h2 = a[2] - z - d1 ** 2 / (2 * EARTH_R_EFF), b[2] - z - (D - d1) ** 2 / (2 * EARTH_R_EFF)
        if h1 <= 0 or h2 <= 0:
            return 1.0                                # below the local horizon: ridge loss handles it
        new = D * h1 / (h1 + h2)
        if abs(new - d1) < 1e-6 * D:
            break
        d1 = .5 * (d1 + new)
    g, k = np.arctan2(h1 + h2, D), 2 * np.pi * f / C0
    sea = bool(site.is_water(*p))
    kind = None if sea else site.ground_type(*p)
    if kind is not None and kind.material == "water":                  # a lake or river: fresh water
        eps = sea_permittivity(f, site.water_temp, 0.0)
    else:
        eps = sea_permittivity(f, site.water_temp, site.salinity) if sea else library()[kind.material if kind else site.ground].props(f)[0]
    rough = site.waves / 4 if sea else site.rough     # significant wave height is four times the RMS height
    r = complex(fresnel(eps, g, pol)) * np.exp(-2 * (k * rough * np.sin(g)) ** 2)
    r /= np.sqrt(1 + 2 * d1 * (D - d1) / (EARTH_R_EFF * D * np.sin(g)))
    extra = np.hypot(D, h1 + h2) - np.hypot(D, h1 - h2)
    if pattern is not None:
        v = np.r_[(b - a)[:2] / D * np.cos(g), -np.sin(g)]
        r *= pattern(v)
    return abs(1 + r * np.exp(-1j * k * extra))
