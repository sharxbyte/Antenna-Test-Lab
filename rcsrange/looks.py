"""What a material looks like and what it is, in plain words (user, 2026-12-15).

The words about what a material is and what it is used for are general knowledge, in data/materials/descriptions.csv. How it
treats radar, heat and water is worked out here from the program's own tables, so the words cannot disagree with them, and a
missing value is named as missing. The pictures are made by the program: approximate, for the eye only, and used in no calculation.
"""
import csv
import re
import zlib
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .const import C0, data_dir


@dataclass(frozen=True)
class Look:
    picture: str
    colour: str
    second: str
    what: str
    feel: str
    uses: str


@lru_cache(maxsize=1)
def _rows():
    with open(data_dir() / "materials" / "descriptions.csv", encoding="utf-8", newline="") as f:
        return [(re.compile(r["match"]), Look(*(r[k] for k in ("picture", "colour", "second", "what", "feel", "uses")))) for r in csv.DictReader(f)]


def look(name):
    """The first row that matches a material's name, or None, as for the user's own materials."""
    return next((x for m, x in _rows() if m.search(name)), None)


# ---------------------------------------------------------------- words

WATER = {"waterproof": "Water does not harm it", "absorbs some water": "It soaks up a little water", "must stay dry": "It must be kept dry",
         "depends on product": "How well it stands water depends on the product"}


def radar_words(m, f):
    """How a thick piece treats a radar wave that meets it squarely, at f Hz."""
    if m.is_pec:
        return "Radar bounces straight off it"
    if m.name == "Air":
        return "Radar passes through it freely"
    try:
        e, u, warn = m.props(f)
    except ValueError:
        return "No radar values are known for it"
    z = np.sqrt(u / e)
    back = abs((z - 1) / (z + 1)) ** 2
    if back > .9:
        return "Radar bounces off it almost as off a mirror"
    n = np.sqrt(e * u)
    half = np.log(2) / (4 * np.pi * f / C0 * max(abs(n.imag), 1e-12))          # depth at which half the power is left, m
    out = f"At {f / 1e9:.3g} GHz its surface reflects about {100 * back:.0f}% of a radar wave"
    if any("missing" in w for w in warn):
        return out + ". How much it soaks up is not known"
    if half > 10:
        return out + ", and the rest passes through almost untouched"
    depth = f"{1000 * half:.2g} mm" if half < .01 else f"{100 * half:.2g} cm" if half < 1 else f"{half:.2g} m"
    return out + f", and it soaks up half of what enters every {depth}"


def weight_words(m):
    if not m.density:
        return "Its weight is not in the tables"
    k = m.density / 1000
    return "It weighs about as much as water" if .95 <= k <= 1.05 else f"It weighs about {k:.2g} times as much as water"


def heat_words(m):
    k = m.hot("heat_k")
    if k is None:
        return "How well it carries heat is not in the tables"
    return ("It holds heat back well" if k < .1 else "It carries heat poorly, like wood or plastic" if k < .5 else "It carries heat moderately, like brick or glass" if k < 5
            else "It carries heat well" if k < 100 else "It carries heat very well")


def describe(m, f):
    """[(heading, text)] about a material, for a radar of f Hz."""
    x = look(m.name)
    out = [("What it is", x.what + "."), ("How it behaves", x.feel + ".")] if x else [("What it is", "Your own material.")]
    wet = WATER.get(m.water)
    out += [("Toward radar", radar_words(m, f) + ".")]
    if m.name != "Air" and not m.is_pec:
        out += [("Weight, heat and water", ". ".join([weight_words(m), heat_words(m)] + ([wet] if wet else ["Whether water harms it is not in the tables"])) + ".")]
    return out + ([("Common uses", x.uses + ".")] if x else [])


# ---------------------------------------------------------------- pictures

def _rgb(c):
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], float) / 255


def _noise(r, n, fx, fy=None, power=1.0):
    """Smooth noise from 0 to 1 that repeats at the edges; fx, fy: how many features fit across and down."""
    fy = fx if fy is None else fy
    kx, ky = np.meshgrid(np.fft.fftfreq(n) * n, np.fft.fftfreq(n) * n)
    s = np.fft.fft2(r.standard_normal((n, n))) * np.exp(-((kx / fx) ** 2 + (ky / fy) ** 2) * power)
    s[0, 0] = 0
    h = np.fft.ifft2(s).real
    return np.clip(.5 + h / (4 * h.std() + 1e-12), 0, 1)


def _cells(r, n, count):
    """Which of `count` random points lies nearest, and how close the second nearest is, repeating at the edges."""
    P = r.random((count, 2)) * n
    y, x = np.mgrid[:n, :n]
    d = np.abs(np.stack([x, y], -1)[:, :, None] - P)
    d = np.sqrt((np.minimum(d, n - d) ** 2).sum(-1))
    s = np.sort(d, -1)
    return d.argmin(-1), s[..., 1] - s[..., 0]


def picture(name, n=128):
    """(n, n, 3) uint8: an approximate picture of a material, always the same for the same name."""
    k = look(name) or Look("plain", "#9aa3ad", "#858e98", "", "", "")
    return _draw(k.picture, k.colour, k.second, zlib.crc32(name.encode()), n).copy()


@lru_cache(maxsize=256)
def _draw(kind, first, second, seed, n):
    r = np.random.default_rng(seed)
    a, b = _rgb(first), _rgb(second)
    y, x = np.mgrid[:n, :n] / n
    fine, light, t = r.random((n, n)), np.ones((n, n)), np.zeros((n, n))       # t: share of the second colour
    wave = lambda v, k: .5 + .5 * np.sin(2 * np.pi * k * v)                     # noqa: E731
    if kind == "wood":
        bend = _noise(r, n, 2, 2)
        t = .65 * wave(y + .22 * bend, 7) ** 2 + .35 * _noise(r, n, 2, 40)
        light = 1 - .25 * (_noise(r, n, 3, 60) > .8)
    elif kind == "marble":
        t = np.clip(1 - 9 * np.abs(_noise(r, n, 4) - .5), 0, 1) ** 2 * .8 + .15 * _noise(r, n, 3)
    elif kind == "speckle":
        c, _ = _cells(r, n, 260)
        t = r.random(260)[c] ** 2
        light = .85 + .3 * fine
    elif kind == "ground":
        t = .7 * _noise(r, n, 7) + .3 * _noise(r, n, 30)
        light = .85 + .25 * fine
    elif kind == "concrete":
        t = .6 * _noise(r, n, 5) + .2 * _noise(r, n, 30)
        light = 1 - .35 * (_noise(r, n, 26) > .88) + .06 * (fine - .5)
    elif kind == "brick":
        row = np.floor(y * 6)
        u, v = (x * 3 + .5 * (row % 2)) % 1, y * 6 % 1
        one = (np.floor(x * 3 + .5 * (row % 2)) % 3 + 3 * row).astype(int)
        t = ((u < .05) | (v < .1)).astype(float)
        light = np.where(t > 0, 1, (.85 + .3 * r.random(18))[one]) * (.93 + .14 * fine)
    elif kind == "tile":
        u, v = x * 2 % 1, y * 2 % 1
        t = ((u < .04) | (v < .04)).astype(float)
        light = np.where(t > 0, 1, .94 + .12 * _noise(r, n, 6) + .1 * (1 - u) * (1 - v))
    elif kind == "metal":
        t = .35 + .45 * wave(x * .5 + y * .5, 1) + .25 * (_noise(r, n, 2, 60) - .5)
    elif kind == "glass":
        t = np.clip(np.exp(-((x + y - .7) / .07) ** 2) + .6 * np.exp(-((x + y - 1.0) / .03) ** 2), 0, 1)
        light = 1 - .08 * y
    elif kind == "weave":
        i, j = np.floor(x * 16), np.floor(y * 16)
        over = (i + j) % 2
        t = over * .6 + .2 * fine
        light = .78 + .3 * np.where(over > 0, np.sin(np.pi * (y * 16 % 1)), np.sin(np.pi * (x * 16 % 1)))
    elif kind == "fibre":
        t = .8 * _noise(r, n, 1, 64)
        light = .85 + .3 * _noise(r, n, 2, 20)
    elif kind == "honeycomb":
        u, v = x * 8, y * 8
        near = [np.hypot(u - i - .5 * (j % 2), v - j) for j in range(-1, 10) for i in range(-1, 10)]
        s = np.sort(np.array(near), 0)
        wall = s[1] - s[0] < .16
        t = np.where(wall, 0, .75 + .25 * np.clip(s[0] * 1.6, 0, 1))
    elif kind == "foam":
        _, gap = _cells(r, n, 180)
        t = np.clip(1 - gap / 5, 0, 1) * .8
        light = .85 + .3 * _noise(r, n, 18)
    elif kind == "flecks":
        t = .5 * _noise(r, n, 10)
        light = 1 + 1.6 * (fine > .965) + .2 * (fine - .5)
    elif kind == "chips":
        c, gap = _cells(r, n, 150)
        t = r.random(150)[c] * .9
        light = 1 - .2 * (gap < 1.2)
    elif kind == "carpet":
        t = .5 * _noise(r, n, 40) + .4 * fine
        light = .85 + .25 * wave(y, 24)
    elif kind == "corrugated":
        t = .9 * (1 - wave(x, 10))
        light = .95 + .08 * fine
    elif kind == "paper":
        t = .5 * _noise(r, n, 24, 8) + .3 * fine
    elif kind == "ceramic":
        t = .5 * _noise(r, n, 3)
        light = 1 + .03 * (fine - .5)
    elif kind == "air":
        t = _noise(r, n, 2, 3)
    elif kind == "plain":
        t = .5 * _noise(r, n, 2) + .12 * fine
    else:
        raise ValueError(f"No picture is called {kind}")
    c = a + (b - a) * np.clip(t, 0, 1)[..., None]
    return (np.clip(c * light[..., None], 0, 1) * 255).astype(np.uint8)
