"""The sun and what it does to the bands: its height, sunrise and sunset, live solar data, and rough band conditions."""
from __future__ import annotations

import datetime as dt
import json
import math
import urllib.request

BASE = "https://services.swpc.noaa.gov/"
CREDIT = "NOAA Space Weather Prediction Center"
UTC = dt.timezone.utc


def position(lat, lon, when):
    """(height of the sun above the horizon, its compass bearing) in degrees. when: an aware time. Low-precision formulas of
    the Astronomical Almanac, good to about 0.01 degrees until 2050; air bending the light is left out."""
    n = (when - dt.datetime(2000, 1, 1, 12, tzinfo=UTC)).total_seconds() / 86400
    L, g = (280.460 + .9856474 * n) % 360, math.radians((357.528 + .9856003 * n) % 360)
    lam = math.radians(L + 1.915 * math.sin(g) + .020 * math.sin(2 * g))
    eps = math.radians(23.439 - 4e-7 * n)
    ra, dec = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam)), math.asin(math.sin(eps) * math.sin(lam))
    gmst = (18.697374558 + 24.06570982441908 * n) % 24
    h = math.radians(gmst * 15 + lon) - ra
    p = math.radians(lat)
    el = math.asin(math.sin(p) * math.sin(dec) + math.cos(p) * math.cos(dec) * math.cos(h))
    az = math.atan2(-math.sin(h), math.tan(dec) * math.cos(p) - math.sin(p) * math.cos(h))
    return math.degrees(el), math.degrees(az) % 360


def crossings(lat, lon, day, height=-.833):
    """(sunrise, sunset) in UTC over the 24 hours from local noon to noon round `day`, each None when the sun does not cross."""
    noon = dt.datetime(day.year, day.month, day.day, 12, tzinfo=UTC) - dt.timedelta(hours=lon / 15)

    def find(a, b):
        fa, fb = [position(lat, lon, t)[0] - height for t in (a, b)]
        if fa * fb > 0:
            return None
        for _ in range(40):
            m = a + (b - a) / 2
            if (position(lat, lon, m)[0] - height) * fa > 0:
                a = m
            else:
                b = m
        return a
    half = dt.timedelta(hours=12)
    return find(noon - half, noon), find(noon, noon + half)


def twilight(lat, lon, when, width=6.0):
    """Whether the grey line passes over a place: the sun within `width` degrees of the horizon."""
    return abs(position(lat, lon, when)[0]) <= width


# ------------------------------------------------------------ live data

def _get(name, opener):
    q = urllib.request.Request(BASE + name, headers={"User-Agent": "weather-client/1.0"})
    with opener(q, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def fetch(opener=urllib.request.urlopen):
    """Solar flux, K index, X-rays and NOAA's storm scales now: dict(flux, k, xray, xray_class, radio, storm, notes, time, failed)."""
    out, failed = dict(time=dt.datetime.now(UTC).isoformat(timespec="minutes"), credit=CREDIT), []

    def take(name, read):
        try:
            read(json.loads(_get(name, opener)))
        except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
            failed.append(f"{name}: {type(e).__name__}")

    def flux(d):
        rows = [r for r in d if r.get("flux")]
        out["flux"] = float(max(rows, key=lambda r: r["time_tag"])["flux"])

    def k(d):
        rows = [dict(zip(d[0], r)) for r in d[1:]] if isinstance(d[0], list) else d
        seen = [r for r in rows if str(r.get("observed", "")).lower() == "observed"]
        out["k"] = float((seen or rows)[-1]["kp"])
        ahead = [float(r["kp"]) for r in rows if str(r.get("observed", "")).lower() == "predicted"]
        if ahead:
            out["k_ahead"] = max(ahead[:8])

    def xray(d):
        rows = [r for r in d if r.get("energy") == "0.1-0.8nm" and r.get("flux")]
        v = float(max(rows, key=lambda r: r["time_tag"])["flux"])
        out["xray"], out["xray_class"] = v, flare(v)

    def scales(d):
        n = d["0"]
        out["radio"], out["particles"], out["storm"] = [int(n[k].get("Scale") or 0) for k in ("R", "S", "G")]
    take("json/f107_cm_flux.json", flux)
    take("products/noaa-planetary-k-index-forecast.json", k)
    take("json/goes/primary/xrays-6-hour.json", xray)
    take("products/noaa-scales.json", scales)
    out["failed"] = failed
    if len(failed) == 4:
        raise ValueError("No solar data could be fetched. Type the values yourself, or try again later")
    return out


def flare(w):
    """The class of an X-ray flux in W/m2, such as M1.2."""
    for c, v in (("X", 1e-4), ("M", 1e-5), ("C", 1e-6), ("B", 1e-7)):
        if w >= v:
            return f"{c}{w / v:.1f}"
    return f"A{w / 1e-8:.1f}"


# ------------------------------------------------------------ rules of thumb

HF = [("160 m", 1.8, 2.0), ("80 m", 3.5, 4.0), ("60 m", 5.33, 5.41), ("40 m", 7.0, 7.3), ("30 m", 10.1, 10.15), ("20 m", 14.0, 14.35), ("17 m", 18.068, 18.168),
      ("15 m", 21.0, 21.45), ("12 m", 24.89, 24.99), ("10 m", 28.0, 29.7)]
WORDS = ["Closed", "Poor", "Fair", "Good"]


def highest(flux, el):
    """A rough highest usable frequency in MHz for a long hop. NOT a forecast: a straight line from quiet to busy sun, chosen by
    this program so that 20 m opens by day at any flux and 10 m from a flux of about 130, falling to half by night."""
    top = 17 + 13 * min(max((flux - 65) / 85, 0), 1.6)
    day = 1 / (1 + math.exp(-(el + 2) / 5))
    return top * (.5 + .5 * day)


def conditions(flux, k, el, radio=0, bands=HF):
    """[(band, 0 to 3, reason)] for waves bounced off the ionosphere, where the sun stands `el` degrees high. Rules of thumb."""
    out, top = [], highest(flux, el)
    sunk = 10 * max(math.sin(math.radians(max(el, 0))), 0) ** .75                 # daytime absorption near the ground side, strongest on low bands
    for name, lo, hi in bands:
        f, s, why = (lo + hi) / 2, 3, []
        if f > top * 1.15:
            s, why = 0, ["above the highest frequency the sky returns"]
        elif f > top:
            s, why = 1, ["close to the highest frequency the sky returns"]
        eaten = sunk * (7 / f) ** 2
        if eaten > 12:
            s = min(s, 0)
            why.append("absorbed by day")
        elif eaten > 5:
            s = min(s, 1)
            why.append("partly absorbed by day")
        elif eaten > 2:
            s = min(s, 2)
            why.append("a little absorbed by day")
        if k >= 5:
            s = max(0, s - (2 if f > 10 else 1))
            why.append("disturbed by a magnetic storm")
        elif k >= 4:
            s = max(0, s - 1)
            why.append("the magnetic field is unsettled")
        if radio >= 1 and el > 0:
            hit = {1: 10, 2: 15, 3: 25, 4: 30, 5: 35}[min(radio, 5)]
            if f < hit:
                s = 0 if radio >= 2 or f < 7 else min(s, 1)
                why.append("a solar flare is absorbing it on the sunlit side")
        out.append((name, s, "; ".join(why) or "nothing in its way"))
    return out


def day_plan(lat, lon, day, flux, k, bands=HF, start=None):
    """For each hour of a day, the sun's height and each band's score: (hours, heights, {band: [0 to 3]}).
    The day is the UTC one holding `day`, or 24 hours from `start` (an aware time: local midnight, for a day in a time zone)."""
    hours, el = list(range(24)), []
    out = {b[0]: [] for b in bands}
    t0 = start or dt.datetime(day.year, day.month, day.day, tzinfo=UTC)
    for h in hours:
        e = position(lat, lon, t0 + dt.timedelta(hours=h, minutes=30))[0]
        el.append(e)
        for name, s, _ in conditions(flux, k, e, 0, bands):
            out[name].append(s)
    return hours, el, out
