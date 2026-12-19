"""Who may transmit where, and how strong a field people may stand in. From the tables in data/bands and data/rules.

The tables are US rules read in December 2026. They are advice: nothing here says that a station is legal.
"""
from __future__ import annotations

import csv
from functools import lru_cache

import numpy as np

from .const import C0, data_dir


def _rows(rel):
    with open(data_dir() / rel, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _order(b):
    return b["low"], b["high"], b["service"]


@lru_cache(maxsize=1)
def table():
    """Every band: dict(service, name, low, high, limit, source)."""
    out, ham = [], {}
    for r in _rows("bands/amateur_us.csv"):
        if not r["f_high_hz"]:                                                   # "above 275 GHz": no upper end, and past what this program covers
            continue
        lo, hi = float(r["f_low_hz"]), float(r["f_high_hz"])
        b = ham.setdefault(r["band"], dict(service="Amateur", name=r["band"], low=lo, high=hi, limit="1,500 W PEP at most; less in some parts, see the source",
                                           source="47 CFR 97.301, 97.313"))
        b["low"], b["high"] = min(b["low"], lo), max(b["high"], hi)
    out += ham.values()
    for r in _rows("bands/services_us.csv"):
        out.append(dict(service=r["service"], name=r["part"], low=float(r["f_low_hz"]), high=float(r["f_high_hz"]), limit=r["limit_summary"], source=r["source"]))
    return sorted(out, key=_order)


def span(low, high=None):
    """A range of frequencies with its unit, such as "14 to 14.35 MHz"."""
    top = high or low
    k, u = (1e9, "GHz") if top >= 1e9 else (1e6, "MHz") if top >= 1e6 else (1e3, "kHz")
    return f"{low / k:.6g} to {high / k:.6g} {u}" if high and high != low else f"{top / k:.6g} {u}"


def title(b, service=True):
    """A band's name with its range: "Amateur: 20 m (14 to 14.35 MHz)"."""
    return (f"{b['service']}: " if service and b["name"] else "") + f"{b['name'] or b['service']} ({span(b['low'], b['high'])})"


def services():
    s = sorted({b["service"] for b in table()})
    return ["Amateur"] + [x for x in s if x != "Amateur"]


def at(f):
    """Bands that hold a frequency, the widest first: a whole band before the segments inside it (2 m before its satellite part)."""
    return sorted((b for b in table() if b["low"] <= f <= b["high"]), key=lambda b: (b["low"] - b["high"], _order(b)))


def amateur_power(f):
    """(watts, where it is measured, note) of the lowest amateur limit that can apply at f, or None."""
    if not any(b["service"] == "Amateur" for b in at(f)):
        return None
    best = None
    for r in _rows("bands/amateur_us_power.csv"):
        if not r["f_low_hz"] and r["band"] != "all bands unless listed" or r["f_low_hz"] and not float(r["f_low_hz"]) <= f <= float(r["f_high_hz"]):
            continue
        w = float(r["limit"])
        if r["applies_to"].split(";")[0] == "any" and (best is None or w < best[0]):
            best = w, r["measured_at"], f'{r["unit"]}, 47 CFR {r["section"]}'
    return best


def exposure(f, who="general"):
    """(E V/m, H A/m, S W/m2, minutes of averaging, source) for "general" or "occupational"; None where the rule gives no value."""
    mhz = f / 1e6
    for r in _rows("rules/rf_exposure_us.csv"):
        if r["exposure"] == who and float(r["f_low_mhz"]) <= mhz <= float(r["f_high_mhz"]):
            def v(a, b):
                return float(r[a]) * mhz ** float(r[b]) if r[a] else None
            return v("e_v_m_coeff", "e_power_of_f"), v("h_a_m_coeff", "h_power_of_f"), v("s_mw_cm2_coeff", "s_power_of_f") * 10, float(r["averaging_min"]), r["source"]
    return None


def exposure_share(f, e, h, s, who="general"):
    """The larger share of the limit, from RMS E (V/m), H (A/m) and power flow (W/m2). 1 is the limit. None outside the rule."""
    q = exposure(f, who)
    if q is None:
        return None
    if q[0]:
        return np.maximum((np.asarray(e) / q[0]) ** 2, (np.asarray(h) / q[1]) ** 2)
    return np.asarray(s) / q[2]


def exempt_distance(f, erp_w):
    """(distance in m beyond which a fixed station of this ERP needs no exposure study, source), from 47 CFR 1.1307(b)(3)(i)(C).
    Never less than a wavelength / 2 pi, below which that rule does not hold."""
    mhz = f / 1e6
    for r in _rows("rules/rf_exemption_us.csv"):
        if float(r["f_low_mhz"]) <= mhz <= float(r["f_high_mhz"]):
            k = float(r["erp_w_coeff_times_r2"]) * mhz ** float(r["power_of_f"])
            return max(float(np.sqrt(erp_w / k)), C0 / f / (2 * np.pi)), r["source"]
    return None
