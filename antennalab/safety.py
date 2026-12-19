"""How far people should stay from a transmitting antenna, from the fields themselves, near and far.

Limits are 47 CFR 1.1310 (data/rules). There is no limit in that rule, nor in ICNIRP's 2020 guidelines, for people with metal in
the body or with powered implants: ICNIRP says they are outside its scope. The extra margins for them are this program's own
caution, can be changed, and are never advice: a doctor and the maker of the device must decide.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import bands, cloud
from .const import ETA0

# Share of the time a transmission is at full power, on average over the limit's 6 or 30 minutes while sending without a break.
# Values of FCC OET Bulletin 65, Supplement B, entered from memory: check them (ROADMAP.md, 1)
DUTY = {"FM voice, data, or a steady carrier": 1.0, "Digital modes (FT8, RTTY)": 1.0, "SSB voice": .2, "SSB voice with compression": .5, "Morse code by hand": .4, "AM broadcast": 1.0, "Wi-Fi, busy": 1.0}
# Distances pacemaker makers have printed for hand-held and mobile radios: (up to W, m). Medtronic patient brochure, read in a
# search extract 2026-12: 6 in to 3 W, 12 in to 5 W, 24 in for 15 to 30 W
DEVICE = [(3.0, .1524), (5.0, .3048), (30.0, .6096)]

GROUPS = [
    ("work", "People trained to work near antennas", "The US limit for controlled places: people who know about the fields and can leave"),
    ("public", "Everyone else", "The US limit for the general public"),
    ("metal", "People with metal in the body", "Rods, pins, plates, screws, joints, braces, crowns, fillings, piercings. Metal can gather a field and heat what touches it. No authority gives a limit: this is the public limit with an extra margin chosen by this program"),
    ("device", "People with a pacemaker or other powered implant", "Pacemakers, defibrillators, nerve stimulators, insulin pumps, hearing implants. The field can disturb them at once, so full power is counted, not an average. An extra margin chosen by this program. Ask the doctor and the maker before going near"),
]
WARNING = ("Pacemakers, defibrillators, pumps and nerve stimulators can be disturbed by radio fields, and rods, pins, screws, fillings and crowns can gather them. "
           "Ask your doctor and the device's maker. The distances below are cautious estimates, not medical advice.")


@dataclass
class Setup:
    duty: str = "FM voice, data, or a steady carrier"
    sending: float = 1.0                     # share of the time spent sending
    metal: float = 5.0                       # times below the public limit, in power
    device: float = 10.0
    height: float = 2.0                      # m, the lowest part of an antenna in free space above the ground people stand on
    ground: bool = True                      # count the wave thrown back by the ground


def device_floor(watts):
    """The distance pacemaker makers print for a radio of this power, carried on above 30 W with the square root of the power."""
    return next((d for w, d in DEVICE if watts <= w), DEVICE[-1][1] * np.sqrt(max(watts, 30) / 30))


def study(result, power, grounded, s=None, step=15, progress=None, stop=None):
    """result: the solved antenna, at any power. Returns dict(groups={key: dict(keep, floor, shell)}, notes, freq, power):
    keep: least distance in m from every part of the antenna, None where the rule has no limit, 0 when its surface is below it;
    floor: distance on the ground from the mast's foot where a standing person (up to 2 m) is under the limit, 0: everywhere;
    shell: (theta, phi, radius) of the boundary from the antenna's middle, for drawing."""
    s = s or Setup()
    f, notes = result.freq, []
    lo, hi = result.pos.min(0), result.pos.max(0)
    lift = 0.0 if grounded else s.height - lo[2]
    src = cloud.source(result, grounded, lift, mirror=s.ground and not grounded)
    src.dl = src.dl * np.sqrt(1 / result.power)                                # for one watt
    mid = (lo + hi) / 2 + (0, 0, lift)
    size = float(np.linalg.norm(hi - lo))
    avg = DUTY[s.duty] * s.sending
    out = dict(groups={}, notes=notes, freq=f, power=power, average=power * avg, setup=s, centre=mid)
    if bands.exposure(f) is None:
        notes.append("The US exposure rule has no limits at this frequency, so no distances can be given")
        return out
    weights = dict(work=("occupational", power * avg), public=("general", power * avg), metal=("general", power * avg * s.metal), device=("general", power * s.device))
    # far enough out for the weakest limit in question, by the far-field rule
    q = bands.exposure(f, "general")
    top = 10 ** (float(np.max(result.gain)) / 10) if result.gain is not None else 3.0
    far = size + 1.5 * np.sqrt(max(w for _, w in weights.values()) * top * 4 / (4 * np.pi * max(q[2], 1e-9)))
    r = np.geomspace(max(size * .02, .01), far, 56)
    t, p, u = cloud.directions(step)
    P = (mid + u[..., None, :] * r[:, None]).reshape(-1, 3)
    # people on the ground: rings round the foot at four heights
    ring = np.arange(0, 360, 10)
    c, n = np.cos(np.radians(ring)), np.sin(np.radians(ring))
    G = np.array([[mid[0] + a * x, mid[1] + b * x, z] for z in (.1, .8, 1.4, 2.0) for x in r for a, b in zip(c, n)])
    from .fields import parts
    Q = np.concatenate([P, G])
    _, E, H = parts(src, Q, progress=progress, stop=stop)[0]
    e, h = np.sqrt((abs(E) ** 2).sum(1) / 2), np.sqrt((abs(H) ** 2).sum(1) / 2)
    flow = np.maximum(e * e / ETA0, h * h * ETA0)
    under = Q[:, 2] < 0
    wires = result.pos + (0, 0, lift)
    half = result.size / 2
    a, way = wires - result.way * half[:, None], result.way * (2 * half)[:, None]
    L2 = np.maximum((way * way).sum(1), 1e-18)
    near = np.empty(len(Q))
    for i in range(0, len(Q), 4000):
        d = Q[i:i + 4000, None] - a[None]
        k = np.clip((d * way[None]).sum(-1) / L2, 0, 1)
        near[i:i + 4000] = np.linalg.norm(d - k[..., None] * way[None], axis=-1).min(1)
    base = {w: bands.exposure_share(f, e, h, flow, w) for w in ("general", "occupational")}
    for key, (who, w) in weights.items():
        over = (base[who] * w >= 1) & ~under
        X = over[:len(P)].reshape(len(t), len(p), len(r))
        last = np.where(X.any(-1), X.shape[-1] - 1 - np.argmax(X[..., ::-1], -1), -1)
        edge = np.where(last >= 0, r[np.minimum(last + 1, len(r) - 1)], 0.0)
        keep = float(near[over].max() * (r[1] / r[0])) if over.any() else 0.0
        Y = over[len(P):].reshape(4, len(r), len(ring)).any((0, 2))
        floor = float(r[min(np.flatnonzero(Y)[-1] + 1, len(r) - 1)]) if Y.any() else 0.0
        if key == "device":
            keep = max(keep, device_floor(power))
        out["groups"][key] = dict(keep=keep, floor=floor, shell=(t, p, edge))
    notes.append(f"Average power while people are exposed: {power * avg:.4g} W of {power:.4g} W ({s.duty}, sending {s.sending:.0%} of the time)")
    notes.append("The ground is taken as a perfect mirror, which puts the distances on the safe side" if s.ground or grounded else "Waves thrown back by the ground are left out")
    notes.append("Touching a transmitting antenna or its feed wires can burn at any power shown here")
    return out
