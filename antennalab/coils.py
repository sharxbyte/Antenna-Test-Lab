"""Coils and baluns to wind: an air-wound coil, a choke wound of coax, and a choke or transformer on a ferrite ring. Their
inductance and reactance, and their shape as a solid for the CAD tab and for export.

Air coils: Wheeler's formula for a one-layer coil, L (uH) = r^2 n^2 / (9 r + 10 l) with r and l in inches (H. A. Wheeler,
"Simple inductance formulas for radio coils", Proc. IRE 16 (10), 1928, pp. 1398-1400); within about 1 % when the coil is
longer than 0.4 of its diameter. r is to the middle of the wire.

Ferrite rings: L = AL N^2, with AL in nH per turn squared from the maker's sheet for that core and mix. The program carries no
ferrite data yet (ROADMAP, Materials), so AL is typed, and the reactance is only the low-frequency one: a real ferrite choke's
impedance is mostly loss, and peaks and falls with frequency as its sheet shows.

Every coil also has capacitance between its turns, which the lumped values here leave out: near its self-resonance the coil
is nothing like an inductor. Measure the wound part.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .const import C0

IN = .0254
KINDS = {"air": "Air-wound coil", "coax": "Coax choke (current balun)", "ring": "Choke or transformer on a ferrite ring"}


@dataclass
class Coil:
    kind: str = "air"
    turns: float = 10.0
    diameter: float = .05         # m, of the form (air, coax) or the ring's outside (ring)
    length: float = 0.0           # m, of the winding; 0: close wound, one wire width per turn
    wire: float = .002            # m, outside of the wire or of the coax
    inside: float = .03           # ring: inside diameter, m
    height: float = .0125         # ring: thickness, m
    al: float = 0.0               # ring: nH per turn squared, from the maker's sheet
    ratio: float = 1.0            # ring: impedance ratio of a transformer balun (1, 4, 9 ...); 1: a choke

    def wound(self):
        """Length of the winding, m."""
        return self.length if self.length > 0 else self.turns * self.wire

    def henry(self):
        if self.kind == "ring":
            if self.al <= 0:
                raise ValueError("Type the AL of the core (nH per turn squared) from its maker's sheet: the program has no ferrite data yet")
            return self.al * 1e-9 * self.turns ** 2
        r = (self.diameter + self.wire) / 2 / IN                  # to the middle of the wire, wound on the form
        n, l = self.turns, self.wound() / IN
        if r <= 0 or n <= 0:
            raise ValueError("The coil needs turns and a diameter")
        return r * r * n * n / (9 * r + 10 * l) * 1e-6

    def wire_length(self):
        """Wire (or coax) needed for the winding, m, without leads."""
        if self.kind == "ring":
            per = 2 * ((self.diameter - self.inside) / 2 + self.height) + 2 * self.wire
            return self.turns * per
        return self.turns * math.hypot(math.pi * (self.diameter + self.wire), self.wound() / max(self.turns, 1e-9))

    def facts(self, f):
        """Lines of text about the coil at a frequency in Hz."""
        L = self.henry()
        x = 2 * math.pi * f * L
        out = [f"Inductance {L * 1e6:.4g} µH" if L >= 1e-7 else f"Inductance {L * 1e9:.4g} nH",
               f"Reactance {x:,.0f} Ω at {f / 1e6:.6g} MHz" + (" (low-frequency value from AL)" if self.kind == "ring" else ""),
               f"Wire for the winding: {self.wire_length():.3g} m, without leads"]
        if self.kind != "ring":
            ratio = self.wound() / max(self.diameter + self.wire, 1e-9)
            out.append(f"Winding {self.wound() * 1000:.0f} mm long, {ratio:.2f} times its diameter" + ("" if ratio >= .4 else ": shorter than 0.4 of it, where Wheeler's formula loses accuracy"))
            if self.wound() < self.turns * self.wire * .999:
                out.append("The turns do not fit in that length: they would overlap")
        if self.kind == "coax":
            out.append(f"As a current balun the coil's reactance, {x:,.0f} Ω, chokes current on the outside of the coax. "
                       "Common advice is several times the load's impedance; the turns' capacitance makes it resonate, so measure it")
        if self.kind == "ring" and self.ratio > 1:
            n = math.sqrt(self.ratio)
            out.append(f"As a {self.ratio:g}:1 transformer the turns are in the ratio {n:.3g}:1 (ideal transformer; losses and leakage not counted)")
        if self.wire_length() > .1 * C0 / f:
            out.append(f"The winding is {self.wire_length() / (C0 / f):.2f} of a wavelength of wire: long enough that it is no longer a lumped coil. "
                       "Rule of thumb, not a calculation")
        return out

    # ------------------------------------------------------------ the shape
    def path(self, per_turn=24):
        """Centre line of the winding, m: (n, 3)."""
        n = max(int(math.ceil(self.turns * per_turn)), 8)
        s = np.linspace(0, 1, n + 1)
        if self.kind == "ring":
            R = (self.diameter + self.inside) / 4                  # to the middle of the ring's section
            a, b = (self.diameter - self.inside) / 4 + self.wire / 2, self.height / 2 + self.wire / 2
            phi, th = 2 * math.pi * s * .92, 2 * math.pi * self.turns * s       # a gap is left between the first and last turn
            rr = R + a * np.cos(th)
            return np.stack([rr * np.cos(phi), rr * np.sin(phi), b * np.sin(th)], 1)
        r = (self.diameter + self.wire) / 2
        t = 2 * math.pi * self.turns * s
        return np.stack([r * np.cos(t), r * np.sin(t), self.wound() * s - self.wound() / 2], 1)

    def shape(self):
        """The coil (and the ring's core) as OpenCascade solids in millimetres."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

        from . import cad
        wr = self.wire * 500 * .97        # drawn 3 % thinner, so close-wound turns do not share a surface (no solid can be made of that)
        if self.kind != "ring":
            r, h = (self.diameter + self.wire) * 500, self.wound() * 1000
            return _helix(r, h / max(self.turns, 1e-9), self.turns, wr, -h / 2)
        P = self.path() * 1000
        start = P[1] - P[0]
        coil = cad.sweep(cad.disc(P[0], start / np.linalg.norm(start), wr), BRepBuilderAPI_MakeWire(cad.curve_edge(P)).Wire())
        h = self.height * 1000
        ax = gp_Ax2(gp_Pnt(0, 0, -h / 2), gp_Dir(0, 0, 1))
        outer = BRepPrimAPI_MakeCylinder(ax, self.diameter * 500, h).Shape()
        inner = BRepPrimAPI_MakeCylinder(ax, self.inside * 500, h).Shape()
        return cad.together([coil, cad.cut(outer, [inner])])

    def to_dict(self):
        return dict(self.__dict__)

    @staticmethod
    def from_dict(d):
        return Coil(**{k: v for k, v in (d or {}).items() if k in Coil.__dataclass_fields__})


def _helix(r, pitch, turns, wr, z0):
    """A wire of radius wr wound as an exact helix of radius r on the z axis, starting at height z0 (mm)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.BRepLib import BRepLib
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.Geom import Geom_CylindricalSurface
    from OCP.Geom2d import Geom2d_Line
    from OCP.gp import gp_Ax2, gp_Ax3, gp_Circ, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d
    if wr <= 0 or r <= wr or turns <= 0:
        raise ValueError("The coil needs turns, a wire, and a diameter larger than its wire")
    surf = Geom_CylindricalSurface(gp_Ax3(gp_Pnt(0, 0, z0), gp_Dir(0, 0, 1)), r)
    e = BRepBuilderAPI_MakeEdge(Geom2d_Line(gp_Pnt2d(0, 0), gp_Dir2d(2 * math.pi, pitch / r)), surf, 0, turns * math.hypot(2 * math.pi, pitch / r)).Edge()
    BRepLib.BuildCurves3d_s(e)
    t = np.array([0, 2 * math.pi * r, pitch])
    t /= np.linalg.norm(t)
    m = BRepOffsetAPI_MakePipeShell(BRepBuilderAPI_MakeWire(e).Wire())
    m.SetMode(True)                                     # Frenet frame: the profile turns with the helix
    m.Add(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(r, 0, z0), gp_Dir(*t)), wr)).Edge()).Wire())
    m.Build()
    if not m.IsDone():
        raise ValueError("The coil could not be drawn: try more pitch between turns")
    m.MakeSolid()
    return m.Shape()
