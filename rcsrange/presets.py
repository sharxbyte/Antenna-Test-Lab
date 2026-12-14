"""Ready-made stacks: published absorber patterns, and corrugated cardboard worked out from its paper and flutes.

The figures of a published pattern come from data/textures/presets.csv. A stack made from one remembers it, so the
program can say when the pattern was changed, scaled, or used outside the range it was tested in.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from .materials import AIR, PEC, _rows
from .stack import Layer, Stack

IRON, FOAM = "Carbonyl iron in silicone rubber, 60% iron by mass", "Carbon-loaded foam (chamber absorber)"
RUBBER = "Tile rubber (Yang 2024)"
PAPER = "Cardboard, flat"
PAPER_THICK = .24e-3             # m. Worked out: a C-flute board of this paper has the measured density, 139 of 696 kg/m3


def _pyramid(r, k, material, base, top=0.0):
    h, p = float(r["height_mm"]) * k, float(r["period_mm"]) * k
    s = top / p
    mean = h * (1 + s + s * s) / 3
    return Stack(r["preset"], PEC, [Layer(material, (base + mean) / (1 if base else .979), pattern="cut-off pyramids" if top else "pyramids", depth=h, top=s)], tile=p)


def _honeycomb(r, k, top, foot, period):
    h, s, b = float(r["height_mm"]) * k, top / period, foot / period
    l = Layer(IRON, h, pattern="honeycomb", depth=h, top=s, foot=b)
    from .tile import raw_heights
    share = float(raw_heights(l, 240).mean())
    return Stack(r["preset"], PEC, [replace(l, thickness=h * share / .979)], tile=period * k)


# name in the table: (how to make it at scale k in metres per mm, tested from and to in Hz, what differs from the publication)
MAKE = {
    "Iron-filled pyramids": (lambda r, k: _pyramid(r, k, IRON, 0.0), 2.12e9, 18e9,
                             "Similar material: silicone rubber instead of polyurethane, without the 1% carbon. The base under the pyramids is not published and is left out",
                             "Not matched here: this program gives -10 dB or better only from about 6 GHz up, and -36 dB at best"),
    "Straight honeycomb walls": (lambda r, k: _honeycomb(r, k, 2, 2, 8), 2e9, 18e9, "Similar material: silicone rubber instead of polyurethane, without the 1% carbon",
                                 "Not matched here: this program gives -8 dB at best"),
    "Tapered honeycomb walls": (lambda r, k: _honeycomb(r, k, 1, 3, 8), 2e9, 18e9,
                                "Similar material: silicone rubber instead of polyurethane, without the 1% carbon. The period is not published; 8 mm is taken from the straight walls",
                                "Not matched here: this program gives -10 dB at best"),
    "Chamber pyramids, 12 inch": (lambda r, k: _pyramid(r, k, FOAM, float(r["base_mm"]) * k), 6e9, 18e9, "",
                                  "This program gives -46 dB on average. The published figure may be the limit of the test range, not of the foam"),
    "Plain tile, full size": (lambda r, k: Stack(r["preset"], PEC, [Layer(RUBBER, float(r["base_mm"]) * k)]), 200.0, 20e3,
                              "Published on 8 mm of steel with air behind. Here it lies on a hard body",
                              "Not compared: the paper gives curves only"),
}


def patterns():
    """[dict] of the published patterns the program can make, with what is known about each."""
    out = []
    for r in _rows("textures/presets.csv"):
        if r["preset"] in MAKE:
            _, lo, hi, differs, match = MAKE[r["preset"]]
            out.append(dict(name=r["preset"], kind=r["kind"], lo=lo, hi=hi, result=r["result"], evidence=r["evidence"],
                            source=f'{r["source"]}, {r["location"]}', differs=differs, match=match, note=r["note"]))
    return out


def about(name):
    return next((p for p in patterns() if p["name"] == name), None)


def make(name, scale=1.0):
    """The stack of a published pattern. scale makes everything larger, for lower frequencies."""
    r = next(x for x in _rows("textures/presets.csv") if x["preset"] == name)
    return replace(MAKE[name][0](r, scale * 1e-3), preset=name, preset_scale=float(scale))


def notes(s: Stack, f):
    """What to say about a stack made from a published pattern, at frequency f."""
    p = about(s.preset) if s.preset else None
    if p is None:
        return []
    out, orig = [], make(s.preset, s.preset_scale)
    if (s.layers, s.tile, s.base) != (orig.layers, orig.tile, orig.base) and not _alike(s, orig):
        return [f"{s.name}: changed from the published pattern “{p['name']}”, so its tested result no longer applies"]
    if s.preset_scale != 1:
        out.append(f"{s.name}: scaled {s.preset_scale:.3g} times from the published pattern, so it is not tested at this size")
    if not p["lo"] * .999 <= f * s.preset_scale <= p["hi"] * 1.001:
        unit, k = ("GHz", 1e9) if p["kind"] == "radar" else ("kHz", 1e3)
        out.append(f"{s.name}: outside the range it was tested in, {p['lo'] / s.preset_scale / k:.3g} to {p['hi'] / s.preset_scale / k:.3g} {unit}")
    if p["differs"]:
        out.append(f"{s.name}: {p['differs']}")
    return out


def _alike(a, b):
    """Whether two stacks have the same layers, whatever their names and bodies are."""
    key = lambda s: [(l.material, round(l.thickness, 9), l.pattern, round(l.depth, 9), l.repeats, round(l.top, 6), round(l.foot, 6), l.sheet_ohm,
                      l.carry, l.even, l.flat, l.sculpt is None) for l in s.layers]
    return key(a) == key(b) and abs((a.tile or 0) - (b.tile or 0)) < 1e-9


# ---------------------------------------------------------------- cardboard

def flutes():
    """{letter: (height, pitch) in m} of the common flutes."""
    return {r["flute"]: (float(r["height_mm"]) / 1e3, float(r["pitch_mm"]) / 1e3) for r in _rows("materials/cardboard_flutes.csv")}


def _wall(height, paper, shift=0.0):
    """One fluted sheet between two level ones, as layers: air, wavy paper, air. height: room between the level sheets."""
    wave = height - 1.02 * paper
    if wave <= 0:
        raise ValueError("The board is too thin for its paper and flutes")
    low = wave / 2 * 1.03
    return [Layer(AIR, low, pattern="formula", depth=wave * .97, formula="cos(2*pi*x)", offset=(shift, 0.0)),
            Layer(PAPER, paper, even=True),
            Layer(AIR, height - low - paper, carry=0.0)]


def cardboard(kind, thickness, flute="C", paper=PAPER_THICK):
    """Layers of a board, and the tile they need. The flutes run along the tile's second side and fill the thickness.

    kind: flat, corrugated, or double corrugated (a C and a B flute, which share the height as 3.6 to 2.5).
    """
    if kind == "flat":
        return [Layer(PAPER, thickness)], None
    size = flutes()
    sheet = Layer(PAPER, paper)
    if kind == "corrugated":
        return [sheet, *_wall(thickness - 2 * paper, paper), replace(sheet)], size[flute][1]
    c, b = size["C"], size["B"]
    room = thickness - 3 * paper
    hc = room * c[0] / (c[0] + b[0])
    # one shared pitch, with the paper of the B flute thinned by what its stretched wave would otherwise lose or gain
    long = lambda h, p: float(np.mean(np.hypot(1, np.pi * h / p * np.sin(np.linspace(0, 2 * np.pi, 400, endpoint=False)))))
    thin = paper * long(room - hc, b[1]) / long(room - hc, c[1])
    return [sheet, *_wall(hc, paper), replace(sheet), *_wall(room - hc, thin, .25), replace(sheet)], c[1]


def put_board(s: Stack, i, kind, thickness, flute="C", largest=1.0):
    """Stack s with layer i replaced by a board. The tile becomes one that the flutes and all other patterns fit."""
    from .tile import shared_tile
    new, pitch = cardboard(kind, thickness, flute)
    ls = list(s.layers)
    if pitch is None:
        return replace(s, layers=ls[:i] + new + ls[i + 1:])
    others = [k for k, l in enumerate(ls) if k != i and l.textured() and not l.rough()]
    got = shared_tile([pitch] + [s.tile / max(1, ls[k].repeats) for k in others], max(largest, pitch, s.tile or 0)) if others else (pitch, [1])
    if got is None:
        raise ValueError("No tile fits both the flutes and the other patterns in this stack")
    for k, r in zip(others, got[1][1:]):
        ls[k] = replace(ls[k], repeats=int(r))
    new = [replace(l, repeats=int(got[1][0])) if l.pattern != "flat" else l for l in new]
    return replace(s, layers=ls[:i] + new + ls[i + 1:], tile=got[0])


def natural_thickness(kind, flute="C", paper=PAPER_THICK):
    """Usual thickness of a board."""
    s = flutes()
    return s[flute][0] + 2 * paper if kind == "corrugated" else s["C"][0] + s["B"][0] + 3 * paper if kind.startswith("double") else 1e-3

