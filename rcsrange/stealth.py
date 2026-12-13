"""What radar echo counts as stealthy: published levels to compare with, and the rules for reading a scaled model at full size.

Levels come from data/aircraft/echo_thresholds.csv. "Reported stealth aircraft" are press estimates, mostly nose-on; "typical"
rows are a reference list for a centimetre wave radar. None is a measurement of a model in this program."""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from .sphere import default_limit, thresholds


def db(sigma):
    return 10 * np.log10(np.maximum(sigma, 1e-12))


def full_size(sigma, scale, f):
    """A model shrunk by `scale` and lit at f has the echo of the full-size model at f × scale, times scale².

    Exact for bare metal, since only size ÷ wavelength matters. Not for layers: their thickness is not scaled with the model.
    Returns (sigma of the full-size model, frequency that it applies to)."""
    return np.asarray(sigma, float) / scale ** 2, f * scale


def range_share(sigma):
    """Detection range against this echo, as a share of the range against 1 m². The radar equation gives range ∝ σ^¼."""
    return np.asarray(sigma, float) ** .25


def metal_ball(size):
    """Echo, m², of a metal ball as wide as the model's largest side, in the optical region: π r²."""
    return np.pi * (size / 2) ** 2


@lru_cache(maxsize=1)
def levels():
    """[(name, low dB, high dB, kind)] to mark on the scale, lowest first. kind: 'stealth' (reported stealth aircraft),
    'typical' (other targets) or 'limit' (the program's default)."""
    out, stealth = [], []
    for r in thresholds():
        if r["kind"] != "radar":
            continue
        v = float(r["level_db"])
        if r["target"] == "Default for radar":
            out.append(("Default limit", v, v, "limit"))
        elif r["confidence"] == "typical":
            out.append((r["target"], v, float(r["level_high_db"] or v), "typical"))
        else:
            stealth.append(v)
    if stealth:
        out.append(("Reported stealth aircraft", min(stealth), max(stealth), "stealth"))
    return tuple(sorted(out, key=lambda x: x[1]))


def verdict(sigma):
    """One line on how stealthy an echo of sigma m² is, at full size."""
    limit, _ = default_limit(False)
    stealth = next(x for x in levels() if x[3] == "stealth")
    d = float(db(sigma))
    share = float(range_share(sigma))
    if d <= stealth[1]:
        word = "Effective stealth: at or below the lowest reported stealth-aircraft figures"
    elif d <= limit:
        word = f"Effective stealth: within the reported stealth-aircraft figures and under the {limit:g} dBsm limit"
    elif d <= stealth[2] + 10:
        word = f"Not stealthy: over the {limit:g} dBsm limit, between a stealth aircraft and a bird"
    else:
        near = min((x for x in levels() if x[3] == "typical"), key=lambda x: abs((x[1] + x[2]) / 2 - d))
        word = f"Not stealthy: over the {limit:g} dBsm limit, near the typical echo of: {near[0].lower()}"
    return f"{word}. A radar sees it at {100 * share:.3g}% of the range it sees 1 m² at."
