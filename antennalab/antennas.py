"""Antennas as wires, feed points, loads and lines, and the templates that size themselves for a frequency.

x is forward (the way a beam points), y is sideways, z is up. Lengths are metres.
"""
from __future__ import annotations

import math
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
          ("half1", "Rear driver, half length", "102.5 in", "Centre to tip"), ("half2", "Front driver, half length", "96.5 in", "Centre to tip. This one is fed"),
          ("half3", "Director, half length", "95 in", "Centre to tip"),
          ("x2", "Rear driver to front driver", "25 in", "Along the boom"), ("x3", "Rear driver to director", "64 in", "Along the boom"),
          ("r1", "Centre tube radius", "0.375 in", "Half its thickness"), ("r2", "Middle tube radius", "0.3125 in", "Half its thickness"), ("r3", "Tip tube radius", "0.25 in", "Half its thickness"),
          ("s1", "Centre tube, each side", "24 in", "From the boom out"), ("s2", "Middle tube, part that shows", "18 in", "Outside the centre tube"),
          ("line", "Phasing line, ohm", "250", "Two wires, crossed once"), z0=50, height="1 * wavelength")
def _phased_yagi(p):
    w = []
    for x, h, n in ((0.0, p["half1"], "Rear driver"), (p["x2"], p["half2"], "Front driver"), (p["x3"], p["half3"], "Director")):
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
    rows: list = field(default_factory=list)          # own wires: [name, x1, y1, z1, x2, y2, z2, radius, material, steps], as formulas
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

    @staticmethod
    def new(kind, freq=14.2e6, name=None):
        t = TEMPLATES[kind]
        return Design(name or t.title, kind, freq, {k: v for k, _, v, _ in t.params}, ground=t.ground, height=t.height, z0=float(t.z0))

    def values(self):
        return P.resolve(self.params, self.freq)

    def model(self, placed=True):
        """The wires, turned; placed: also lifted to its height when it stands over ground."""
        v = self.values()
        m = self._own(v) if self.kind == "own" else TEMPLATES[self.kind].build(v)
        m.loads = m.loads + [Load(int(w), float(at), P.evaluate(r, v), P.evaluate(l, v) * 1e-6, P.evaluate(c, v) * 1e-12, bool(par)) for w, at, r, l, c, par in self.loads]
        for w in m.wires:
            w.material = self.metal or w.material
        if self.coating:
            t, eps = P.evaluate(self.coat, v), coating_eps(self.coating, self.freq)
            if t < 0:
                raise ValueError("The coating cannot be thinner than nothing")
            for w in m.wires:
                w.coat = (t, eps) if t else ()
        check(m)
        R = rotation(self.turn, self.tilt)
        z = P.evaluate(self.height, v) if placed and self.ground != "free" else 0.0

        def put(q):
            return tuple(float(u) for u in R @ np.asarray(q, float) + (0, 0, z))
        for w in m.wires:
            w.a, w.b = put(w.a), put(w.b)
        m.boom = [(put(a), put(b), r) for a, b, r in m.boom]
        if placed and self.ground != "free" and (low := m.extent()[0][2]) < -1e-6:
            raise ValueError(f"Part of the antenna is {-low:.3g} m under the ground: raise it")
        return m

    def _own(self, v):
        def e(t):
            return P.evaluate(t, v)
        w = []
        for r in self.rows:
            x = Wire(tuple(e(t) for t in r[1:4]), tuple(e(t) for t in r[4:7]), e(r[7]), r[0], r[8])
            x.taper = stepped(r[9], x, e) if len(r) > 9 and r[9].strip() else ()
            w.append(x)
        return Model(w, [Feed(int(a), float(b), float(c), float(d)) for a, b, c, d in self.feeds],
                     lines=[Line(int(a), int(b), e(z), e(L), bool(x)) for a, b, z, L, x in self.lines])

    def to_own(self):
        """The same antenna as own wires, with its present numbers: from here every wire can be changed."""
        m = TEMPLATES[self.kind].build(self.values())
        d = deepcopy(self)

        def g(x):
            return f"{x:.6g}"
        d.kind, d.params = "own", {}
        d.rows = [[w.name, *map(g, w.a), *map(g, w.b), g(w.r), w.material, "; ".join(f"{g(a)}: {g(b)}" for a, b in w.taper)] for w in m.wires]
        d.feeds = [[f.wire, f.at, f.amps, f.phase] for f in m.feeds]
        d.loads = [[x.wire, x.at, g(x.r), g(x.l * 1e6), g(x.c * 1e12), x.parallel] for x in m.loads] + d.loads
        d.lines = [[x.a, x.b, g(x.z0), g(x.length), x.crossed] for x in m.lines]
        return d

    def to_dict(self):
        return deepcopy(self.__dict__)

    @staticmethod
    def from_dict(d):
        x = Design(**{k: deepcopy(v) for k, v in d.items() if k in Design.__dataclass_fields__})
        if x.kind != "own" and x.kind not in TEMPLATES:
            raise ValueError(f'This program has no antenna template called "{x.kind}"')
        return x


def stepped(text, w, e):
    """The steps of a stepped tube, written from the middle outwards as "length: radius; length: radius; : radius". The last
    length may be left out: it is what remains of the half."""
    out, half = [], w.length() / 2
    for i, part in enumerate(x for x in text.split(";") if x.strip()):
        a, _, b = part.partition(":")
        if not b.strip():
            raise ValueError(f'{w.name}: write each step as "length: radius"')
        out.append((e(a) if a.strip() else half - sum(q for q, _ in out), e(b)))
    if abs(sum(q for q, _ in out) - half) > 1e-4 * half or min(min(q) for q in out) <= 0:
        raise ValueError(f"{w.name}: its steps do not add up to half its length ({half:.5g} m)")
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
