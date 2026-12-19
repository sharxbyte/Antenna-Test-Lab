"""The design assistant: from what an antenna is for to a style, its sizes, and how high to put it.

Sizes come from the templates and the wire solver. Which styles suit a purpose, and the height rules below 30 MHz, are the
usual textbook rules; heights above 30 MHz are found with links.py over level ground.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from . import links, nec
from .antennas import TEMPLATES, Design
from .const import C0, Cancelled
from .terrain import Site

# key: (words, usual frequency, way, styles from best to last, kind of signal, usual range in m)
PURPOSES = {
    "local": ("Talk with people all around, VHF and UHF", 146e6, "round", ["ground_plane", "jpole", "folded", "dipole", "vertical"], "Narrow FM voice", 20e3),
    "region": ("Short wave up to about 500 km, all around", 7.2e6, "up", ["dipole", "inverted_v", "delta", "ocf", "efhw", "folded", "loop"], "SSB voice", 400e3),
    "far": ("Short wave to far countries", 14.2e6, "low", ["yagi3", "phased_yagi", "moxon", "quad", "yagi5", "vertical", "phased", "dipole", "efhw", "inverted_v", "delta", "loop"], "SSB voice", 5000e3),
    "link": ("A link between two fixed places", 440e6, "one", ["yagi5", "yagi3", "moxon", "quad", "lpda", "helix"], "Narrow FM voice", 30e3),
    "cast": ("Broadcast or cover an area all around", 98e6, "round", ["folded", "ground_plane", "dipole", "vertical", "jpole"], "FM broadcast, mono", 30e3),
    "wifi": ("Wi-Fi or sensors all around, indoors or a yard", 2.44e9, "round", ["ground_plane", "dipole", "jpole", "folded"], "Wi-Fi, slowest rate, 20 MHz", 60.0),
    "wifilink": ("Wi-Fi or data to one distant place", 2.44e9, "one", ["helix", "yagi5", "quad", "lpda", "moxon"], "Wi-Fi, slowest rate, 20 MHz", 1500.0),
    "space": ("Satellites", 145.9e6, "sky", ["helix", "moxon", "yagi3", "quad"], "Narrow FM voice", 800e3),
    "listen": ("Listen on many frequencies", 100e6, "round", ["lpda", "folded", "dipole", "ground_plane"], "Narrow FM voice", 30e3),
}
GROUNDED = ("vertical", "phased")
LOW, HIGH = dict(loop=1.8e6, helix=100e6, lpda=10e6, yagi5=20e6, yagi3=13e6, quad=13e6, moxon=13e6, phased_yagi=24e6), dict(loop=30e6, phased_yagi=30e6)


@dataclass
class Wish:
    """What is wanted. Zero means no limit, or not given."""
    purpose: str = "local"
    freq: float = 146e6
    power: float = 50.0
    range: float = 0.0                       # m
    wide: float = 0.0                        # m, the most room sideways
    top: float = 0.0                         # m, the greatest height allowed
    style: str = ""                          # key of TEMPLATES when the user has chosen
    other: float = 2.0                       # m, height of the antenna at the other end
    other_gain: float = 0.0                  # dBi there

    @staticmethod
    def of(purpose, **kw):
        q = PURPOSES[purpose]
        return Wish(**{**dict(purpose=purpose, freq=q[1], range=q[5], other_gain=7.0 if q[2] == "one" else 0.0), **kw})

    def receiver(self):
        m = PURPOSES[self.purpose][4]
        return links.Receiver("Far end", self.other, self.other_gain, links.MODES[m][0], 6.0, links.MODES[m][1], "Residential")


def start(kind, w):
    d = Design.new(kind, w.freq)
    d.power, d.purpose = w.power, dict(w.__dict__)
    if kind not in GROUNDED:
        d.ground = "free"
    if PURPOSES[w.purpose][2] == "round" and kind in ("dipole", "folded"):
        d.tilt = 90.0                        # upright, so that it sends alike all round
    for k in ("radius",):                    # a wire of 1 mm is thick at microwaves: keep it slender
        if k in d.params and "wavelength" not in d.params[k] and d.values()[k] > 5e-3 * C0 / w.freq:
            d.params[k] = "0.003 * wavelength"
    return d


def reach(w, gain, height, ground="Medium dry ground (ITU)"):
    """dB to spare at the wanted range over level ground, from an antenna of this gain at this height."""
    s, rx = Site(ground=ground), w.receiver()
    tx = links.Transmitter(0, 0, max(height, .1), w.freq, w.power, gain=gain)
    return float(links.receive(s, tx, rx, (max(w.range, 1.0), 0.0))["margin"])


def heights(w, kind, gain):
    """dict(ideal, best, why, limited): metres to the middle of the antenna. ideal: with no limits; best: within the height allowed."""
    lam, way = C0 / w.freq, PURPOSES[w.purpose][2]
    if kind in GROUNDED:
        return dict(ideal=0.0, best=0.0, why="It stands on the ground: good radials matter more than height", limited=False)
    if way == "sky":
        ideal, why = lam, "It looks up, so it only needs to see over what stands round it"
    elif w.freq < 30e6:
        if way == "up":
            ideal, why = .2 * lam, "About a fifth of a wave up sends most of the power steeply upwards, where short hops need it"
        else:
            ideal, why = lam, f"One wave up puts the strongest lobe near {math.degrees(math.asin(.25)):.0f}° above the horizon, low enough for long hops. More still helps a little"
    else:
        H = np.unique(np.round(np.geomspace(1.5, 100, 34), 1))
        m = np.array([reach(w, gain, h) for h in H])
        ok = np.flatnonzero(m >= 0)
        good = np.flatnonzero(m >= 20)
        sight = max((w.range / 1000 / 4.12 - math.sqrt(max(w.other, 0))), 0) ** 2          # radio horizon with 4/3 Earth: km = 4.12 (sqrt h1 + sqrt h2)
        ideal = float(min(max(sight, H[good[0]] if len(good) else H[-1], 1.5), 100))
        why = "High enough to see the far end over the Earth's curve, with 20 dB in reserve for trees, walls and fading" if len(good) else "Even 100 m up leaves less than 20 dB in reserve at the wanted range: more gain or power helps more"
        why += f". On level open ground it just works from {H[ok[0]]:g} m up" if len(ok) else ". It does not work on level ground at any height up to 100 m"
    best = min(ideal, w.top) if w.top else ideal
    if w.top and best < ideal and w.freq < 30e6 and way != "up":
        why += f". At {best:.3g} m the strongest lobe lies near {math.degrees(math.asin(min(1.0, lam / 4 / max(best, 1e-6)))):.0f}°"
    return dict(ideal=float(ideal), best=float(best), why=why, limited=best < ideal - 1e-9)


def suggest(w, progress=None, stop=None):
    """Styles for a wish, best first: [dict(kind, title, gain, swr, ohm, wide, deep, tall, height, spare, fits, notes)]."""
    way, keys, out = PURPOSES[w.purpose][2], PURPOSES[w.purpose][3], []
    keys = [w.style] if w.style else keys
    for i, k in enumerate(keys):
        if stop and stop():
            raise Cancelled
        if not w.style and not LOW.get(k, 0) <= w.freq <= HIGH.get(k, 1e12):
            continue
        d = start(k, w)
        try:
            r = nec.of(d)
        except ValueError as e:
            if w.style:
                raise
            out.append(dict(kind=k, title=TEMPLATES[k].title, fits=False, rank=99, notes=[str(e)], gain=None))
            continue
        q, (lo, hi) = nec.facts(r), d.model(False).extent()
        size = hi - lo
        gain = q["gain"] if way != "round" else float(10 * np.log10((10 ** (r.gain[int(np.argmin(abs(r.theta - 90)))] / 10)).mean())) if r.ground == "free" else q["gain"] - 3
        h = heights(w, k, gain)
        notes, fits = [], True
        if w.wide and max(size[0], size[1]) > w.wide:
            fits = False
            notes.append(f"needs {max(size[0], size[1]):.3g} m of room sideways")
        if w.top and size[2] > w.top:
            fits = False
            notes.append(f"stands {size[2]:.3g} m tall")
        spare = None
        if w.range and w.freq >= 30e6 and way != "sky":
            spare = reach(w, gain, max(h["best"], .5 * size[2], .5))
            notes.append(f"{abs(spare):.0f} dB {'to spare' if spare >= 0 else 'too weak'} at the wanted range" + ("" if spare >= 0 else f": it would take {w.power * 10 ** (-spare / 10):,.3g} W"))
        s = float(nec.swr(r.z[0], 50))
        if s > 3:
            notes.append(f"needs matching: {abs(r.z[0]):.0f} Ω")
        out.append(dict(kind=k, title=TEMPLATES[k].title, gain=gain, swr=s, ohm=complex(r.z[0]), wide=float(size[1]), deep=float(size[0]), tall=float(size[2]), height=h, spare=spare,
                        fits=fits, notes=notes, rank=i + (20 if not fits else 0) + (10 if spare is not None and spare < 0 else 0)))
        if progress:
            progress((i + 1) / len(keys))
    if not out:
        raise ValueError("None of the styles suits this frequency. Choose a style yourself")
    return sorted(out, key=lambda x: x["rank"])


def build(w, kind, progress=None, stop=None):
    """(Design sized for the wish and tuned, words about it)."""
    d = start(kind, w)
    t, said = TEMPLATES[kind], []
    d.height = t.height if d.ground != "free" else "0"
    d.name = f"{t.title}, {w.freq / 1e6:.6g} MHz"
    if t.tune:
        try:
            z = nec.of(d, 0).z[0]
            goal = "swr" if abs(z - t.z0) < t.z0 and kind not in ("dipole", "inverted_v", "vertical", "loop", "folded", "delta") else "resonance"
            d, q = nec.tune(d, t.tune, goal, progress, stop)
            said.append(f"{dict((k, a) for k, a, _, _ in t.params)[t.tune]}: {q['value']:.5g}" + (" m" if t.tune not in ("scale", "capacitor") else "") + f", SWR {q['swr']:.2f} against {d.z0:g} Ω")
        except Cancelled:
            raise
        except ValueError as e:
            said.append(f"It could not be tuned by itself ({e}): use Tuning")
    return d, said


def range_of(w, gain, height):
    """The farthest distance (m) that still works over level ground, or None under 100 m."""
    good = None
    for x in np.geomspace(100, 1e6, 50):
        if reach(replace(w, range=float(x)), gain, height) >= 0:
            good = float(x)
    return good
