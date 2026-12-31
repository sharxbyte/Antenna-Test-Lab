"""Antennas as wires, feed points, loads and lines, and the templates that size themselves for a frequency.

x is forward (the way a beam points), y is sideways, z is up. Lengths are metres.
"""
from __future__ import annotations

import math
import re
from copy import deepcopy
from dataclasses import dataclass, field

import numpy as np

from . import params as P
from .const import C0

IN = .0254
ALU = "Aluminium 6061-T6"


@dataclass
class Wire:
    a: tuple
    b: tuple
    r: float                                 # radius, m
    name: str = "Wire"
    material: str = "Copper"
    segs: int = 0                            # 0: chosen by the solver
    taper: tuple = ()                        # ((length, radius), ...) of one half from the centre out; empty: one size
    coat: tuple = ()                         # (thickness in m, permittivity) of insulation or paint; empty: bare
    one_side: bool = False                   # half of an element, held at a: its taper runs from a to b, not from the middle out
    inset: float = 0.0                       # one_side: how far a is from the element's centre (the centre piece's half)

    def length(self):
        return float(np.linalg.norm(np.subtract(self.b, self.a)))


@dataclass
class Feed:
    wire: int
    at: float = .5                           # along the wire, 0 to 1
    amps: float = 1.0                        # share of the current when there are several feeds
    phase: float = 0.0                       # degrees


@dataclass
class Load:
    wire: int
    at: float = .5
    r: float = 0.0                           # ohm
    l: float = 0.0                           # henry
    c: float = 0.0                           # farad, 0: none
    parallel: bool = False


@dataclass
class Line:
    """A transmission line between places on two wires."""
    a: int
    b: int
    z0: float
    length: float = 0.0                      # electrical length, m; 0: the straight distance
    crossed: bool = False
    at_a: float = .5
    at_b: float = .5


@dataclass
class Model:
    wires: list = field(default_factory=list)
    feeds: list = field(default_factory=list)
    loads: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    boom: list = field(default_factory=list)       # [(a, b, radius)]: holds the elements; not part of the electrical model

    def extent(self):
        p = np.array([q for w in self.wires for q in (w.a, w.b)], float)
        return p.min(0), p.max(0)


@dataclass
class Template:
    title: str
    about: str
    params: list                             # (name, label, formula, tip)
    build: object
    ground: str = "free"                     # what it stands over at first
    z0: float = 50.0
    tune: str = ""                           # the parameter that sets its resonance
    height: str = "0.5 * wavelength"


TEMPLATES: dict[str, Template] = {}
WIRE_R = ("radius", "Wire radius", "1 mm", "Half the thickness of the wire or tube")


def template(key, title, about, *prm, **kw):
    def add(fn):
        TEMPLATES[key] = Template(title, about, list(prm), fn, **kw)
        return fn
    return add


def _poly(points, r, name="Wire", closed=False, **kw):
    pts = [tuple(map(float, p)) for p in points]
    ends = zip(pts, pts[1:] + (pts[:1] if closed else []))
    return [Wire(a, b, r, f"{name} {i + 1}", **kw) for i, (a, b) in enumerate(ends)]


@template("dipole", "Half-wave dipole", "A straight wire fed in the middle. The reference most antennas are compared with.",
          ("length", "Length", "0.478 * wavelength", "End to end"), WIRE_R, tune="length", z0=73)
def _dipole(p):
    h = p["length"] / 2
    return Model([Wire((0, -h, 0), (0, h, 0), p["radius"], "Dipole")], [Feed(0)])


@template("inverted_v", "Inverted V", "A dipole held up in the middle with its ends lower: one support is enough.",
          ("length", "Total wire length", "0.48 * wavelength", "Both legs together"), ("droop", "Droop", "35", "Degrees each leg falls below level"), WIRE_R, tune="length")
def _vee(p):
    h, a, g = p["length"] / 2, math.radians(p["droop"]), p["length"] / 60
    y, z = h * math.cos(a), -h * math.sin(a)
    r = p["radius"]
    return Model([Wire((0, -g, 0), (0, g, 0), r, "Feed", segs=3), Wire((0, g, 0), (0, y, z), r, "Right leg"), Wire((0, -g, 0), (0, -y, z), r, "Left leg")], [Feed(0)])


@template("ocf", "Off-centre fed dipole", "Fed about a third of the way along, so one wire works on several bands through a 4:1 or 6:1 transformer.",
          ("length", "Length", "0.478 * wavelength", "End to end"), ("offset", "Feed place", "0.33", "Share of the length from one end, 0.05 to 0.5"), WIRE_R, tune="length", z0=200)
def _ocf(p):
    h = p["length"] / 2
    return Model([Wire((0, -h, 0), (0, h, 0), p["radius"], "Wire", segs=61)], [Feed(0, min(max(p["offset"], .02), .98))])


@template("efhw", "End-fed half wave", "A half wave fed close to one end through a step-up transformer, with a short counterpoise.",
          ("length", "Length", "0.475 * wavelength", "The radiating wire"), ("counterpoise", "Counterpoise", "0.05 * wavelength", "The short wire on the other side of the feed"),
          ("slope", "Slope", "0", "Degrees the far end lies above the feed"), WIRE_R, tune="length", z0=2450)
def _efhw(p):
    a = math.radians(p["slope"])
    d = np.array([0, math.cos(a), math.sin(a)])
    L, c = p["length"], p["counterpoise"]
    if not 0 < c < L:
        raise ValueError("The counterpoise must be longer than zero and shorter than the wire")
    return Model([Wire(tuple(-c * d), tuple(L * d), p["radius"], "Wire", segs=81)], [Feed(0, c / (L + c))])


@template("vertical", "Quarter-wave vertical over ground", "A mast fed at its base against the ground. Low radiation angle, equal in all directions.",
          ("length", "Height of the radiator", "0.236 * wavelength", "From the base up"), ("radius", "Radius", "10 mm", "Half the thickness of the mast"),
          tune="length", z0=50, ground="perfect", height="0")
def _vertical(p):
    return Model([Wire((0, 0, 0), (0, 0, p["length"]), p["radius"], "Radiator", ALU, segs=21)], [Feed(0, 0.0)])


@template("ground_plane", "Ground plane", "A quarter-wave radiator over radial wires that slope down. Easy to build for VHF and UHF.",
          ("length", "Radiator", "0.236 * wavelength", "Height of the upright wire"), ("radials", "Radial length", "0.25 * wavelength", "Each radial"),
          ("count", "Number of radials", "4", "2 to 64"), ("droop", "Droop", "45", "Degrees the radials fall; more droop raises the impedance"), WIRE_R,
          tune="length", height="1 * wavelength")
def _gp(p):
    n, a, R = int(min(max(round(p["count"]), 2), 64)), math.radians(p["droop"]), p["radials"]
    w = [Wire((0, 0, 0), (0, 0, p["length"]), p["radius"], "Radiator", segs=15)]
    for i in range(n):
        t = 2 * math.pi * i / n
        w.append(Wire((0, 0, 0), (R * math.cos(a) * math.cos(t), R * math.cos(a) * math.sin(t), -R * math.sin(a)), p["radius"], f"Radial {i + 1}", segs=15))
    return Model(w, [Feed(0, 0.0)])


@template("jpole", "J-pole", "A half wave fed at its end through a quarter-wave stub. Needs no radials.",
          ("long", "Long side", "0.754 * wavelength", "The whole upright"), ("stub", "Stub", "0.235 * wavelength", "The short side"),
          ("gap", "Gap", "0.02 * wavelength", "Between the two sides"), ("tap", "Feed height", "0.018 * wavelength", "Above the joined end: sets the impedance"),
          ("radius", "Radius", "3 mm", "Half the thickness of the tube"), tune="long", height="1 * wavelength")
def _jpole(p):
    g, t, r = p["gap"], p["tap"], p["radius"]
    m = Model([Wire((0, 0, 0), (0, g, 0), r, "Bottom"), Wire((0, 0, 0), (0, 0, t), r, "Stub below the feed"), Wire((0, 0, t), (0, 0, p["stub"]), r, "Stub"),
                  Wire((0, g, 0), (0, g, t), r, "Long side below the feed"), Wire((0, g, t), (0, g, p["long"]), r, "Long side"),
                  Wire((0, 0, t), (0, g, t), r, "Feed")], [Feed(5)])
    for w in m.wires:                                                          # close parallel wires need pieces of one size
        w.segs = max(1, round(w.length() / (g / 3)))
    m.wires[5].segs = 3
    return m


def _yagi_rows(n):
    d = (.442, .437, .433, .429)
    return [("reflector", "Reflector", "0.495 * wavelength", "Behind the driven element, a little longer"),
            ("driven", "Driven element", "0.473 * wavelength", "The one that is fed")] + [
        (f"director{i}", f"Director {i}" if n > 3 else "Director", f"{d[min(i, 4) - 1]} * wavelength", "In front, a little shorter") for i in range(1, n - 1)]


def _yagi(p):
    n = 2 + sum(k.startswith("director") for k in p)
    L = [p["reflector"], p["driven"]] + [p[f"director{i}"] for i in range(1, n - 1)]
    x = [0.0, p["back"]] + [p["back"] + p["spacing"] * i for i in range(1, n - 1)]
    names = ["Reflector", "Driven element"] + [f"Director {i}" for i in range(1, n - 1)]
    return Model([Wire((X, -l / 2, 0), (X, l / 2, 0), p["radius"], m, ALU) for X, l, m in zip(x, L, names)], [Feed(1)], boom=[((0, 0, 0), (x[-1], 0, 0), .016)])


for _n in (3, 5):
    template(f"yagi{_n}", f"Yagi, {_n} elements", "A beam: one driven element, with longer and shorter ones that steer the wave forward.", *_yagi_rows(_n),
             ("back", "Reflector spacing", "0.2 * wavelength", "Reflector to driven element"), ("spacing", "Director spacing", "0.2 * wavelength", "Between the elements in front"),
             ("radius", "Element radius", "0.0005 * wavelength", "Half the thickness of the tube"), tune="driven", z0=50, height="1 * wavelength")(_yagi)


def _dims(p):
    """L. B. Cebik's fit for a Moxon rectangle matched to 50 ohm, from the wire's thickness. Entered from memory: its
    impedance has been checked with the wire solver, the numbers not against the article."""
    lam = p["wavelength"]
    d = math.log10(2 * p["radius"] / lam)
    return [lam * v for v in (-.0008571428571 * d * d - .009571428571 * d + .3398571429, -.002142857143 * d * d - .02035714286 * d + .008,
                              .001809523381 * d * d + .01780952381 * d + .05164285714, .001 * d + .07178571429)]


@template("moxon", "Moxon rectangle", "A two-element beam with folded ends: small, and quiet to the rear. Fed directly with 50 ohm.",
          ("scale", "Size", "1", "Stretches the whole antenna to move its frequency"), WIRE_R, tune="scale", height="1 * wavelength")
def _moxon(p):
    A, B, C, D = [v * p["scale"] for v in _dims(p)]
    h, r, E = A / 2, p["radius"], B + C + D
    return Model([Wire((0, -h, 0), (0, h, 0), r, "Reflector"), Wire((0, h, 0), (D, h, 0), r, "Reflector tail, left"), Wire((0, -h, 0), (D, -h, 0), r, "Reflector tail, right"),
                  Wire((E, -h, 0), (E, h, 0), r, "Driven element"), Wire((E, h, 0), (C + D, h, 0), r, "Driven tail, left"),
                  Wire((E, -h, 0), (C + D, -h, 0), r, "Driven tail, right")], [Feed(3)])


@template("quad", "Cubical quad, 2 elements", "Two square loops, one wave round each. Quiet, with a low angle for its height.",
          ("driven", "Driven loop, all round", "1.02 * wavelength", "The whole length of wire"), ("reflector", "Reflector, all round", "1.07 * wavelength", "A little longer"),
          ("spacing", "Spacing", "0.17 * wavelength", "Between the loops"), WIRE_R, tune="driven", z0=100, height="1 * wavelength")
def _quad(p):
    w = []
    for x, L, n in ((p["spacing"], p["driven"], "Driven loop"), (0, p["reflector"], "Reflector")):
        s = L / 8
        w += _poly([(x, -s, -s), (x, s, -s), (x, s, s), (x, -s, s)], p["radius"], n, True)
    return Model(w, [Feed(0)])


@template("delta", "Delta loop", "A full-wave triangle of wire, point up, fed in the middle of the bottom.",
          ("length", "Length, all round", "1.03 * wavelength", "The whole length of wire"), WIRE_R, tune="length", z0=100)
def _delta(p):
    s = p["length"] / 3
    return Model(_poly([(0, -s / 2, 0), (0, s / 2, 0), (0, 0, s * math.sqrt(3) / 2)], p["radius"], "Side", True), [Feed(0)])


@template("folded", "Folded dipole", "Two wires joined at the ends: four times a dipole's impedance and a wider band.",
          ("length", "Length", "0.465 * wavelength", "End to end"), ("gap", "Gap", "0.015 * wavelength", "Between the two wires"), WIRE_R, tune="length", z0=300)
def _folded(p):
    h, g = p["length"] / 2, p["gap"]
    w = _poly([(0, -h, 0), (0, h, 0), (0, h, g), (0, -h, g)], p["radius"], "Side", True)
    w[1].segs = w[3].segs = 1
    return Model(w, [Feed(0)])


def loop_capacitor(R, r, f):
    """First guess at the capacitor (F) that tunes a round loop: from its inductance, and how much its size raises that."""
    w = 2 * np.pi * f
    L = 4e-7 * np.pi * R * (np.log(8 * R / r) - 2)
    x = w * L * (1 + .35 * (w * R / C0) ** 2)
    return 1 / (w * x)


@template("loop", "Small transmitting loop", "A loop under a tenth of a wave across, tuned with a capacitor. Small, narrow band, high voltage at the capacitor. Feed it through a small coupling loop or a gamma match.",
          ("diameter", "Diameter", "0.07 * wavelength", "Across the loop"), ("radius", "Tube radius", "11 mm", "Thick copper keeps the loss low"),
          ("capacitor", "Tuning capacitor, pF", "0", "0: a first guess from the loop's size. Tune finds the exact value"), tune="capacitor", z0=50, height="0.1 * wavelength")
def _loop(p):
    n, R = 24, p["diameter"] / 2
    t = np.arange(n) * 2 * np.pi / n - np.pi / 2
    w = _poly(np.c_[0 * t, R * np.cos(t), R + R * np.sin(t)], p["radius"], "Loop", True)
    for x in w:
        x.segs = 1
    c = p["capacitor"] * 1e-12 if p["capacitor"] > 0 else loop_capacitor(R, p["radius"], C0 / p["wavelength"])
    return Model(w, [Feed(0)], [Load(n // 2, .5, 0, 0, c)])


@template("helix", "Axial helix", "A coil that fires along its axis with circular polarisation. For satellites and links.",
          ("circumference", "Turn length", "1.05 * wavelength", "Round one turn"), ("pitch", "Pitch", "0.22 * wavelength", "Between turns"),
          ("turns", "Turns", "6", "More turns, more gain"), ("radius", "Wire radius", "0.003 * wavelength", "Half the thickness of the wire"), z0=140, height="1 * wavelength")
def _helix(p):
    per, n = 16, int(round(min(max(p["turns"], 1), 30) * 16))
    R, lam, r = p["circumference"] / (2 * np.pi), p["wavelength"], p["radius"]
    t, lift = np.arange(n + 1) * 2 * np.pi / per, .04 * lam
    pts = np.c_[lift + p["pitch"] * t / (2 * np.pi), R * np.cos(t), R * np.sin(t)]
    coil = _poly(pts, r, "Coil")
    for x in coil:
        x.segs = 1
    # the reflector is a screen of spokes and two rings; a short wire joins its hub to the coil and holds the feed
    hub, S, k = (0.0, float(R), 0.0), .5 * lam, 12
    ang = np.arange(k) * 2 * np.pi / k
    mid, rim = [[(0.0, float(R + q * math.cos(a)), float(q * math.sin(a))) for a in ang] for q in (S / 2, S)]
    s = [Wire(hub, tuple(map(float, pts[0])), r, "Feed", segs=1)]
    s += [Wire(hub, m, r, "Reflector spoke", segs=5) for m in mid] + [Wire(m, q, r, "Reflector spoke", segs=5) for m, q in zip(mid, rim)]
    for ring in (mid, rim):
        s += [Wire(ring[i], ring[(i + 1) % k], r, "Reflector ring", segs=3) for i in range(k)]
    return Model(s + coil, [Feed(0)])


@template("lpda", "Log-periodic", "Many dipoles on a crossed line. Less gain than a Yagi of its size, over a wide band.",
          ("ratio", "Width of the band", "2", "Highest frequency divided by the lowest. The design frequency is the lowest"), ("tau", "Tau", "0.9", "How slowly the elements shrink, 0.8 to 0.97"),
          ("sigma", "Sigma", "0.15", "Relative spacing, 0.05 to 0.2"), ("line", "Line impedance, ohm", "100", "Of the crossed line between the elements"),
          ("radius", "Element radius", "0.0005 * wavelength", "Half the thickness of the tube"), z0=75, height="1 * wavelength")
def _lpda(p):
    tau, sig, lam = min(max(p["tau"], .7), .98), p["sigma"], p["wavelength"]
    L, x, rows = .5 * lam, 0.0, []
    while L > .5 * lam / max(p["ratio"], 1) * .72 and len(rows) < 30:
        rows.append((x, L))
        x += 2 * sig * L
        L *= tau
    w = [Wire((X, -l / 2, 0), (X, l / 2, 0), p["radius"], f"Element {i + 1}", ALU) for i, (X, l) in enumerate(rows)]
    n = len(w)
    return Model(w, [Feed(n - 1)], lines=[Line(i, i + 1, p["line"], crossed=True) for i in range(n - 1)], boom=[((0, 0, 0), (rows[-1][0], 0, 0), .016)])


@template("phased", "Two phased verticals", "Two verticals with a phase shift between them: a beam that turns by switching.",
          ("length", "Height of each", "0.236 * wavelength", "From the base up"), ("spacing", "Spacing", "0.25 * wavelength", "Between the two"),
          ("phase", "Phase of the front one", "-90", "Degrees. With a quarter wave of spacing, -90 fires forward"), ("radius", "Radius", "10 mm", "Half the thickness of the mast"),
          ground="perfect", height="0", tune="length")
def _phased(p):
    return Model([Wire((x, 0, 0), (x, 0, p["length"]), p["radius"], n, ALU, segs=15) for x, n in ((0, "Rear"), (p["spacing"], "Front"))],
                 [Feed(0, 0.0), Feed(1, 0.0, 1.0, p["phase"])])


@template("flattop", "Two driven dipoles, phased (W8JK type)",
          "Two dipoles side by side, both fed, with the phase between them set here. Fed 180° apart at close spacing it is the W8JK "
          "flat-top beam of John Kraus: two-way, end-fire, along the line joining them, with more gain than one dipole. About 135° "
          "at an eighth of a wave gives a one-way beam, the idea behind the HB9CV and ZL-special. Close spacing lowers the feed "
          "resistance and the bandwidth, and raises the loss: watch the SWR and the current.",
          ("length", "Length of each", "0.47 * wavelength", "End to end"), ("spacing", "Spacing", "0.125 * wavelength", "Between the two"),
          ("phase", "Phase of the front one", "180", "Degrees. 180: two-way (W8JK); about 135 with 1/8 wave spacing: one way"), WIRE_R,
          tune="length", height="1 * wavelength")
def _flattop(p):
    h = p["length"] / 2
    return Model([Wire((x, -h, 0), (x, h, 0), p["radius"], n) for x, n in ((0, "Rear"), (p["spacing"], "Front"))],
                 [Feed(0, .5), Feed(1, .5, 1.0, p["phase"])])


@template("phased_yagi", "Yagi with two driven elements (10 m)",
          "A short, light beam: the two rear elements are joined by a crossed line, so both are driven and the match to 50 ohm is direct. After L. B. Cebik.",
          ("len1", "Rear driver, length", "205 in", "End to end"), ("len2", "Front driver, length", "193 in", "End to end. This one is fed"),
          ("len3", "Director, length", "190 in", "End to end"),
          ("x2", "Rear driver to front driver", "25 in", "Along the boom"), ("x3", "Rear driver to director", "64 in", "Along the boom"),
          ("r1", "Centre tube radius", "0.375 in", "Half its thickness"), ("r2", "Middle tube radius", "0.3125 in", "Half its thickness"), ("r3", "Tip tube radius", "0.25 in", "Half its thickness"),
          ("s1", "Centre tube, each side", "24 in", "From the boom out"), ("s2", "Middle tube, part that shows", "18 in", "Outside the centre tube"),
          ("line", "Phasing line, ohm", "250", "Two wires, crossed once"), z0=50, height="1 * wavelength")
def _phased_yagi(p):
    w = []
    for x, h, n in ((0.0, p["len1"] / 2, "Rear driver"), (p["x2"], p["len2"] / 2, "Front driver"), (p["x3"], p["len3"] / 2, "Director")):
        tip = h - p["s1"] - p["s2"]
        if tip <= 0:
            raise ValueError(f"{n}: the centre and middle tubes are longer than the element")
        w.append(Wire((x, -h, 0), (x, h, 0), p["r1"], n, ALU, taper=((p["s1"], p["r1"]), (p["s2"], p["r2"]), (tip, p["r3"]))))
    return Model(w, [Feed(1)], lines=[Line(0, 1, p["line"], crossed=True)], boom=[((-3 * IN, 0, 0), (p["x3"] + 5 * IN, 0, 0), .625 * IN)])


GROUNDS = {"free": "None (free space)", "perfect": "Perfect ground", "real": "Real ground"}
EARTHS = ["Medium dry ground (ITU)", "Wet ground (ITU)", "Very dry ground (ITU)"]


@dataclass
class Design:
    """One antenna as the user sees it: a template or own wires, with its formulas, frequency and power."""
    name: str = "Antenna"
    kind: str = "dipole"                              # key of TEMPLATES, or "own"
    freq: float = 14.2e6
    params: dict = field(default_factory=dict)        # name -> formula
    rows: list = field(default_factory=list)          # own wires: [name, x1, y1, z1, x2, y2, z2, radius, material, steps, pieces, insulation, its thickness], as formulas
    feeds: list = field(default_factory=list)         # own feeds: [wire number, place, share, phase]
    loads: list = field(default_factory=list)         # [wire number, place, ohm, uH, pF, parallel]; also on a template
    lines: list = field(default_factory=list)         # own lines: [wire a, wire b, ohm, length, crossed]
    ground: str = "free"
    earth: str = EARTHS[0]
    height: str = "0"                                 # of the antenna's own zero above the ground
    power: float = 100.0                              # W at the antenna
    z0: float = 50.0                                  # what the SWR is measured against
    turn: float = 0.0                                 # degrees about the upright axis
    tilt: float = 0.0                                 # degrees about its own forward axis; 90 makes a level beam upright
    metal: str = ""                                   # one metal for every wire and tube; empty: as each wire says
    coating: str = ""                                 # insulation or paint on every wire, by its name in the materials; empty: bare
    coat: str = "0.5 mm"                              # its thickness
    purpose: dict = field(default_factory=dict)       # what the design assistant was asked for
    placement: dict = field(default_factory=dict)     # elements across a boom, by name: moved, turned or split (see `place`)
    labels: dict = field(default_factory=dict)        # own wires made from a template: its sizes' {name: [label, tip]}
    follow: bool = True                               # fixed lengths are scaled when the frequency changes (see `retune`)
    halves: bool = False                              # element lengths are shown and typed as one half, from the centre

    @staticmethod
    def new(kind, freq=14.2e6, name=None):
        t = TEMPLATES[kind]
        return Design(name or t.title, kind, freq, {k: v for k, _, v, _ in t.params}, ground=t.ground, height=t.height, z0=float(t.z0))

    def values(self):
        return P.resolve(self.params, self.freq)

    def load_wires(self):
        """The wires that loads are numbered by: the template's or the table's, before elements are moved on the boom."""
        v = self.values()
        return (self._own(v) if self.kind == "own" else TEMPLATES[self.kind].build(v)).wires

    def size_label(self, k):
        """(label, tip) of a size."""
        if self.kind != "own":
            return next(((a, t) for n, a, _, t in TEMPLATES[self.kind].params if n == k), (k, "Your own value"))
        return tuple(self.labels.get(k, (k, "Your own value")))

    def follows(self, k):
        """Whether a size is scaled with the wavelength: lengths are, the thickness of tubes and wires is not."""
        a, _ = self.size_label(k)
        return not any(w in a.lower() for w in ("radius", "thick", "diameter of the tube", "coat"))

    def mirrored(self, k):
        """Whether a size is a whole element, end to end, that can be typed as one half of it."""
        a, t = self.size_label(k)
        return "end to end" in t.lower() or "both legs" in t.lower() or k in ("reflector", "driven") or bool(re.fullmatch(r"director\d+", k))

    def retune(self, freq):
        """Move to another frequency. Sizes in wavelengths follow by themselves; with `follow`, fixed lengths ("205 in") are
        scaled by the ratio of wavelengths too, and so are plain numbers in an own-wire table, so the antenna keeps its shape in
        wavelengths. Radii and tube thickness stay: the hardware does not change. Returns the names of what was scaled."""
        k, done = self.freq / freq, []
        if self.follow and abs(k - 1) > 1e-12:
            for n, v in list(self.params.items()):
                if self.follows(n) and P.fixed_length(v):
                    self.params[n] = P.scaled(v, k)
                    done.append(n)
            bare = re.compile(r"\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s*")
            for r in self.rows:
                for j in range(1, 7):
                    t = str(r[j])
                    if bare.fullmatch(t):
                        r[j] = f"{float(t) * k:.6g}"
                    elif P.fixed_length(t):
                        r[j] = P.scaled(t, k)
                    else:
                        continue
                    done.append(f"{r[0]} ends")
            for x in self.lines:
                if P.fixed_length(str(x[3])):
                    x[3] = P.scaled(str(x[3]), k)
            for q in self.placement.values():
                for side in ("left", "right"):
                    h = q.get(side) or {}
                    if P.fixed_length(str(h.get("length", ""))):
                        h["length"] = P.scaled(h["length"], k)
                if P.fixed_length(str(q.get("slide", ""))):
                    q["slide"] = P.scaled(q["slide"], k)
        self.freq = freq
        return list(dict.fromkeys(done))

    def model(self, placed=True):
        """The wires, turned; placed: also lifted to its height when it stands over ground."""
        m = self._built()
        for w in m.wires:
            w.material = self.metal or w.material
        if self.coating:
            v = self.values()
            t, eps = P.evaluate(self.coat, v), coating_eps(self.coating, self.freq)
            if t < 0:
                raise ValueError("The coating cannot be thinner than nothing")
            for w in m.wires:
                w.coat = (t, eps) if t else ()
        check(m)
        R = rotation(self.turn, self.tilt)
        z = P.evaluate(self.height, self.values()) if placed and self.ground != "free" else 0.0

        def put(q):
            return tuple(float(u) for u in R @ np.asarray(q, float) + (0, 0, z))
        for w in m.wires:
            w.a, w.b = put(w.a), put(w.b)
        m.boom = [(put(a), put(b), r) for a, b, r in m.boom]
        if placed and self.ground != "free" and (low := m.extent()[0][2]) < -1e-6:
            raise ValueError(f"Part of the antenna is {-low:.3g} m under the ground: raise it")
        return m

    def _built(self, v=None):
        """The wires with their loads and placement, as the template or the table gives them: not yet turned or lifted.
        v: the sizes' values, if not the design's own."""
        v = self.values() if v is None else v
        m = self._own(v) if self.kind == "own" else TEMPLATES[self.kind].build(v)
        m.loads = m.loads + [Load(int(w), float(at), P.evaluate(r, v), P.evaluate(l, v) * 1e-6, P.evaluate(c, v) * 1e-12, bool(par)) for w, at, r, l, c, par in self.loads]
        if self.placement and self.kind != "own":
            m = place(m, self.placement, lambda t: P.evaluate(t, v), C0 / self.freq)
        return m

    def _own(self, v):
        def e(t):
            return P.evaluate(t, v)
        w = []
        for r in self.rows:
            x = Wire(tuple(e(t) for t in r[1:4]), tuple(e(t) for t in r[4:7]), e(r[7]), r[0], r[8])
            x.taper = stepped(r[9], x, e) if len(r) > 9 and r[9].strip() else ()
            if len(r) > 10 and str(r[10]).strip():                     # pieces the solver cuts it into; empty: its own choice
                x.segs = int(round(e(str(r[10]))))
                if x.segs < 1:
                    raise ValueError(f"{x.name}: it needs at least one piece")
            if len(r) > 11 and str(r[11]).strip():                     # this wire's own insulation, and its thickness
                t = e(str(r[12])) if len(r) > 12 and str(r[12]).strip() else 0.0
                if t < 0:
                    raise ValueError(f"{x.name}: the insulation cannot be thinner than nothing")
                if t == 0:
                    raise ValueError(f"{x.name}: give the thickness of its {r[11]} insulation")
                x.coat = (t, coating_eps(str(r[11]), self.freq))
            w.append(x)
        return Model(w, [Feed(int(a), float(b), float(c), float(d)) for a, b, c, d in self.feeds],
                     lines=[Line(int(a), int(b), e(z), e(L), bool(x)) for a, b, z, L, x in self.lines])

    def to_own(self):
        """The same antenna as own wires: from here every wire can be changed. The sizes stay, and every place, radius, step
        and line that is a plain sum of them is written as that formula ("-len1 / 2", "x2", "s1"), so changing a size still
        moves the wires. What is not (angles, fitted curves) is written as its number."""
        v = self.values()
        m = self._built(v)
        text = _formulas(m, lambda q: self._built(q), v, list(self.params))
        d = deepcopy(self)
        d.kind, d.placement = "own", {}
        if self.kind != "own":
            d.labels = {k: [a, t] for k, a, _, t in TEMPLATES[self.kind].params}
        i = iter(text)
        rows = []
        for w in m.wires:
            ends, r, inset = [next(i) for _ in range(6)], next(i), next(i)
            steps = [(next(i), next(i)) for _ in w.taper]
            # the tip step is written without its length, so it takes up the rest of the half when the wire is made longer
            # or shorter; ">" marks half of an element, whose steps run from its start, not from its middle (see `stepped`)
            s = "; ".join(f"{a if k < len(steps) - 1 else ''}: {b}" for k, (a, b) in enumerate(steps))
            rows.append([w.name, *ends, r, w.material, f">{inset}; {s}" if w.one_side and w.taper else s, str(w.segs) if w.segs else ""])
        d.rows = rows
        d.feeds = [[f.wire, f.at, f.amps, f.phase] for f in m.feeds]
        d.loads = [[x.wire, x.at, f"{x.r:.6g}", f"{x.l * 1e6:.6g}", f"{x.c * 1e12:.6g}", x.parallel] for x in m.loads]   # the template's and the user's
        d.lines = [[x.a, x.b, next(i), next(i), x.crossed] for x in m.lines]
        return d

    def to_dict(self):
        return deepcopy(self.__dict__)

    @staticmethod
    def from_dict(d):
        x = Design(**{k: deepcopy(v) for k, v in d.items() if k in Design.__dataclass_fields__})
        if x.kind != "own" and x.kind not in TEMPLATES:
            raise ValueError(f'This program has no antenna template called "{x.kind}"')
        if x.kind == "phased_yagi":
            _whole_lengths(x.params)
        return x


def _slots(m):
    """The numbers of a model that own wires write as formulas, in order, with whether each is a length: per wire its two ends,
    radius, inset and steps (length, radius); per line its impedance and length."""
    out = []
    for w in m.wires:
        out += [(float(q), True) for q in (*w.a, *w.b)] + [(float(w.r), True), (float(w.inset), True)]
        out += [(float(q), True) for s in w.taper for q in s]
    for x in m.lines:
        out += [(float(x.z0), False), (float(x.length), True)]
    return out


def _shape(m):
    return [(w.name, len(w.taper), w.one_side) for w in m.wires], len(m.lines)


def _term(c, k, first):
    a = abs(c)
    t = k if a == 1 else f"{k} / {round(1 / a):g}" if a < 1 and abs(1 / a - round(1 / a)) < 1e-9 else f"{a:.9g} * {k}"
    return ("-" if c < 0 else "") + t if first else (" - " if c < 0 else " + ") + t


def _formulas(m, build, v, names):
    """Each slot of m (see _slots) as text: a formula of the sizes `names` where it is a plain sum of them, else its number.
    build(values) makes the model again from other values. A slot counts as a plain sum when nudging each size moves it by a
    fixed amount, and nudging them all at once, twice, moves it by the sum of those amounts."""
    base = _slots(m)
    b = np.array([x for x, _ in base])
    slope, step = {}, {}
    for k in names:
        if k not in v:
            continue
        step[k] = max(abs(v[k]) * 1e-3, 1e-6)
        try:
            q = build(dict(v, **{k: v[k] + step[k]}))
        except ValueError:
            continue
        if _shape(q) == _shape(m):
            slope[k] = (np.array([x for x, _ in _slots(q)]) - b) / step[k]
    plain = np.ones(len(b), bool)
    for n, kk in ((3, 1), (-2, -1)):                                   # two probes, every size nudged at once
        move = {k: n * step[k] * (kk if j % 2 else 1) for j, k in enumerate(slope)}
        try:
            q = build(dict(v, **{k: v[k] + move[k] for k in move}))
        except ValueError:
            return [f"{x:.6g}" for x in b]
        if _shape(q) != _shape(m):
            return [f"{x:.6g}" for x in b]
        guess = b + sum((slope[k] * move[k] for k in move), np.zeros(len(b)))
        plain &= np.abs(np.array([x for x, _ in _slots(q)]) - guess) <= 1e-9 * (1 + np.abs(b))
    out = []
    for i, (x, length) in enumerate(base):
        terms = []
        for k in slope:
            c = slope[k][i]
            c8 = round(c * 8) / 8
            c = c8 if abs(c - c8) < 1e-7 else c                       # halves, quarters and eighths come out exact
            if c != 0:
                terms.append((c, k))
        if not plain[i] or not terms:
            out.append(f"{x:.6g}")
            continue
        rest = x - sum(c * v[k] for c, k in terms)
        t = "".join(_term(c, k, j == 0) for j, (c, k) in enumerate(terms))
        if abs(rest) > 1e-9 * (1 + abs(x)):
            t += f" {'-' if rest < 0 else '+'} {abs(rest):.9g}" + (" m" if length else "")
        try:
            ok = abs(P.evaluate(t, v) - x) <= 1e-7 * (1 + abs(x))
        except ValueError:
            ok = False
        out.append(t if ok else f"{x:.6g}")
    return out


def _whole_lengths(params):
    """Projects of 0.0.3.5 and before gave the two-driver Yagi's elements as half lengths (half1..half3). Now they are whole
    lengths (len1..len3): doubled, and other formulas that named a half length get (lenN / 2)."""
    for i in (1, 2, 3):
        old, new = f"half{i}", f"len{i}"
        if old not in params or new in params:
            continue
        t = params.pop(old)
        m = re.fullmatch(r"\s*((?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*?)\s*", t)
        params[new] = f"{2 * float(m[1]):g} {m[2]}".strip() if m and not P.names_in(t) else f"2 * ({t})"
        for k, v in params.items():
            if k != new:
                params[k] = re.sub(rf"\b{old}\b", f"({new} / 2)", v)


def stepped(text, w, e):
    """The steps of a stepped tube, written from the middle outwards as "length: radius; length: radius; : radius". The last
    length may be left out: it is what remains of the half. Starting with ">", the steps run from the wire's start to its end:
    half of an element, held at its start (sets w.one_side). Then a first item without a colon is how far its start is from the
    element's centre (w.inset), as in ">0.12; 0.48: 9.5 mm; : 6.35 mm"."""
    text = text.strip()
    w.one_side = text.startswith(">")
    parts = [x for x in text.lstrip(">").split(";") if x.strip()]
    if w.one_side and parts and ":" not in parts[0]:
        w.inset = e(parts.pop(0))
        if w.inset < 0:
            raise ValueError(f"{w.name}: its start cannot be less than nothing from the centre")
    out, half = [], w.length() / (1 if w.one_side else 2)
    for i, part in enumerate(parts):
        a, _, b = part.partition(":")
        if not b.strip():
            raise ValueError(f'{w.name}: write each step as "length: radius"')
        out.append((e(a) if a.strip() else half - sum(q for q, _ in out), e(b)))
    if min(min(q) for q in out) <= 0:
        raise ValueError(f"{w.name}: its inner steps are longer than half its length ({half:.5g} m). Shorten them, or make the wire longer")
    if abs(sum(q for q, _ in out) - half) > 1e-4 * half:
        raise ValueError(f"{w.name}: its steps do not add up to half its length ({half:.5g} m). "
                         "Leave the last step's length out (\": radius\") and it takes up the rest")
    return tuple(out)


def coating_eps(name, f):
    from .materials import library
    m = library().get(name)
    if m is None or m.sigma is not None:
        raise ValueError(f"{name} is not an insulator")
    return float(m.props(f)[0].real)


def rotation(turn, tilt=0.0):
    a, b = math.radians(turn), math.radians(tilt)
    T = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    return np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]]) @ T


# ------------------------------------------------------------ elements across a boom, placed by their centre
#
# An element is a straight wire across the boom (along y), centred on it, as the beam templates build them. By default it stays
# so. Its plan (Design.placement[name]) may slide it along the boom and:
#   mode "whole":  turn it about its centre: "turn" degrees in its plane (+: its left end forward; left is +y, seen looking the
#                  way the beam points) and "tilt" degrees about the boom (+: its left end up);
#   mode "halves": split it into a short centre piece on the boom and two halves, each with its own "length" from the centre
#                  (empty: the template's), "sweep" (+: tip forward) and "droop" (+: tip down), in degrees.
# The centre piece, 0.9 of a solver segment (0.9 λ/40), stands for the clamp on the boom: the feed and the phasing lines of
# the element sit on it. A stepped tube's halves start where the centre piece ends: their first step is shorter by that much,
# and the solver's plain stand-in for them is still worked out from the centre (nec._ends).

def plan_default():
    half = dict(length="", sweep="0", droop="0")
    return dict(mode="", slide="0", turn="0", tilt="0", left=dict(half), right=dict(half))


def elements(m):
    """Indices of the straight elements centred across the boom, or [] when there is no boom."""
    if not m.boom:
        return []
    out = []
    for k, w in enumerate(m.wires):
        a, b = np.asarray(w.a, float), np.asarray(w.b, float)
        L = np.linalg.norm(b - a)
        if L > 0 and abs(a[0] - b[0]) < 1e-9 * L and abs(a[2] - b[2]) < 1e-9 * L and abs(a[1] + b[1]) < 1e-6 * L:
            out.append(k)
    return out


def _cut(taper, g):
    """A taper from the centre out, without its first g metres."""
    out, left = [], g
    for s, r in taper:
        if left >= s:
            left -= s
            continue
        out.append((s - left, r))
        left = 0.0
    return tuple(out)


def place(m, plan, e, lam):
    """The model with its boom's elements moved, turned or split as `plan` ({element name: plan_default()-like}) says; feeds,
    loads and lines follow the wire they were on. e evaluates a formula; lam is the wavelength in m."""
    from .nec import PER_WAVE
    els, wires, at = set(elements(m)), [], {}
    for k, w in enumerate(m.wires):
        p = plan.get(w.name)
        if k not in els or not p:
            at[k] = lambda t, i=len(wires): (i, t)
            wires.append(w)
            continue
        a, b = np.asarray(w.a, float), np.asarray(w.b, float)
        h = float(np.linalg.norm(b - a)) / 2
        c = (a + b) / 2 + (e(p.get("slide") or "0"), 0.0, 0.0)
        if p.get("mode") != "halves":
            t, s = math.radians(e(p.get("turn") or "0")), math.radians(e(p.get("tilt") or "0"))
            d = np.array([math.sin(t), math.cos(t) * math.cos(s), math.cos(t) * math.sin(s)])
            wires.append(Wire(tuple(c - h * d), tuple(c + h * d), w.r, w.name, w.material, w.segs, w.taper, w.coat))
            at[k] = lambda t, i=len(wires) - 1: (i, t)
            continue
        r0 = w.taper[0][1] if w.taper else w.r
        g = min(.45 * lam / PER_WAVE, .25 * h)                   # 0.9 of a segment: one for certain, not one or two by rounding
        i0 = len(wires)
        wires.append(Wire(tuple(c - (0, g, 0)), tuple(c + (0, g, 0)), r0, f"{w.name}, centre", w.material, coat=w.coat))
        L = {}
        for side, sign in (("left", 1.0), ("right", -1.0)):
            q = p.get(side) or {}
            L[side] = n = e(q["length"]) if str(q.get("length", "")).strip() else h
            if n <= g * 1.01:
                raise ValueError(f"{w.name}, {side} half: {n:.3g} m from the centre is no longer than the centre piece that holds it on the boom ({g:.3g} m)")
            sw, dr = math.radians(e(q.get("sweep") or "0")), math.radians(e(q.get("droop") or "0"))
            d = np.array([math.sin(sw) * math.cos(dr), sign * math.cos(sw) * math.cos(dr), -math.sin(dr)])
            start = c + (0, sign * g, 0)
            taper = ()
            if w.taper:
                inner = w.taper[:-1]
                tip = n - sum(s for s, _ in inner)
                if tip <= 0:
                    raise ValueError(f"{w.name}, {side} half: its inner tubes are longer than its {n:.3g} m from the centre")
                taper = _cut(inner + ((tip, w.taper[-1][1]),), g)
            wires.append(Wire(tuple(start), tuple(start + (n - g) * d), w.taper[-1][1] if w.taper else w.r, f"{w.name}, {side} half",
                              w.material, taper=taper, coat=w.coat, one_side=True, inset=g))

        def where(t, i0=i0, h=h, g=g, L=L):
            s = (t - .5) * 2 * h                                      # from the centre, + towards the left end
            if abs(s) <= g:
                return i0, (s + g) / (2 * g)
            side = "left" if s > 0 else "right"
            n = L[side]
            return i0 + (1 if side == "left" else 2), float(np.clip((abs(s) * n / h - g) / (n - g), 0, 1))
        at[k] = where
    feeds = []
    for f in m.feeds:
        i, t = at[f.wire](f.at)
        feeds.append(Feed(i, t, f.amps, f.phase))
    loads = []
    for x in m.loads:
        i, t = at[x.wire](x.at)
        loads.append(Load(i, t, x.r, x.l, x.c, x.parallel))
    lines = []
    for x in m.lines:
        (i, ta), (j, tb) = at[x.a](x.at_a), at[x.b](x.at_b)
        lines.append(Line(i, j, x.z0, x.length, x.crossed, ta, tb))
    boom = m.boom
    if any((plan.get(m.wires[k].name) or {}).get("slide") not in (None, "", "0") for k in els):
        xs = [x for w in wires for x in (w.a[0], w.b[0])]                # the boom reaches every element
        (a, b, r), = boom[:1] or [((0, 0, 0), (0, 0, 0), .016)]
        boom = [((min(a[0], min(xs)), a[1], a[2]), (max(b[0], max(xs)), b[1], b[2]), r)] + list(boom[1:])
    return Model(wires, feeds, loads, lines, boom)


def crossing(wires):
    """Two wires that touch anywhere but end to end, or None."""
    A, B = np.array([w.a for w in wires], float), np.array([w.b for w in wires], float)
    r = np.array([w.r for w in wires])
    for i in range(len(wires) - 1):
        a, u = A[i], B[i] - A[i]
        c, v = A[i + 1:], B[i + 1:] - A[i + 1:]
        near = np.maximum(r[i], r[i + 1:])
        uu, vv, uv, w0 = u @ u, (v * v).sum(1), v @ u, a - c
        d = uu * vv - uv ** 2
        flat = d < 1e-9 * uu * vv                                         # parallel: try both ends of the first wire
        for s0 in (np.where(flat, 0.0, np.clip((uv * (w0 * v).sum(1) - vv * (w0 @ u)) / np.where(flat, 1.0, d), 0, 1)), np.ones(len(c))):
            t = np.clip(((w0 + s0[:, None] * u) * v).sum(1) / vv, 0, 1)
            s = np.clip(((c + t[:, None] * v - a) @ u) / uu, 0, 1)
            gap = np.linalg.norm(a + s[:, None] * u - c - t[:, None] * v, axis=1)
            end = np.minimum(np.linalg.norm(u) * np.minimum(s, 1 - s), np.inf) <= near          # at an end of the first
            end2 = np.sqrt(vv) * np.minimum(t, 1 - t) <= near
            bad = np.flatnonzero((gap < near) & ~(end & end2))
            if len(bad):
                return wires[i], wires[i + 1 + bad[0]]
    return None


def check(m):
    """Refuse a model the solver cannot take, in words."""
    if not m.wires:
        raise ValueError("The antenna has no wires yet")
    for w in m.wires:
        L = w.length()
        if not L > 0:
            raise ValueError(f"{w.name} has no length")
        if not w.r > 0:
            raise ValueError(f"{w.name} has no thickness")
        if L < 2 * w.r:
            raise ValueError(f"{w.name} is shorter than it is thick: a wire model cannot show it")
    meet = crossing(m.wires)
    if meet:
        a, b = meet
        raise ValueError(f"{a.name} and {b.name} meet between their ends. Wires join only at their ends: split the one that is met, or move it away")
    if not m.feeds:
        raise ValueError("The antenna has no feed point")
    for x in m.feeds + m.loads:
        if not 0 <= x.wire < len(m.wires):
            raise ValueError("A feed or load is on a wire that does not exist")
        if not 0 <= x.at <= 1:
            raise ValueError("A place along a wire must lie between 0 and 1")
    for x in m.lines:
        if not (0 <= x.a < len(m.wires) and 0 <= x.b < len(m.wires)) or x.a == x.b:
            raise ValueError("A line must join two different wires")
