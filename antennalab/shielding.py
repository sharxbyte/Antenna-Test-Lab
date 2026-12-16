"""What passes through walls, foil and mesh: layers solved exactly for a flat wave, wire mesh by its sheet impedance.

e^{+jwt}. Reflection and transmission are of the electric field along the wall, for TE (E level with the wall, across the
plane the wave arrives in) and TM. A perfect conductor has r = -1 for both.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from .const import C0, EPS0, ETA0, MU0, data_dir
from .materials import library


@dataclass
class WallType:
    """Layers from the side nearest the antenna: ["layer", material, thickness m] or ["mesh", material, wire radius m, spacing m]."""
    name: str = "Wall"
    layers: list = field(default_factory=list)

    def thickness(self):
        return sum(x[2] for x in self.layers if x[0] == "layer")

    def to_dict(self):
        return dict(name=self.name, layers=[list(x) for x in self.layers])

    @staticmethod
    def from_dict(d):
        return WallType(d["name"], [list(x) for x in d["layers"]])


PRESETS = [
    WallType("Plasterboard stud wall", [["layer", "Plasterboard (ITU)", .0125], ["layer", "Air", .09], ["layer", "Plasterboard (ITU)", .0125]]),
    WallType("Foil-faced stud wall", [["layer", "Plasterboard (ITU)", .0125], ["layer", "Air", .09], ["layer", "Aluminium", 1.6e-5], ["layer", "Plasterboard (ITU)", .0125]]),
    WallType("Wood panel, 20 mm", [["layer", "Wood (ITU)", .02]]),
    WallType("Single glass, 4 mm", [["layer", "Glass (ITU)", .004]]),
    WallType("Double glazing", [["layer", "Glass (ITU)", .004], ["layer", "Air", .016], ["layer", "Glass (ITU)", .004]]),
    WallType("Brick, 110 mm", [["layer", "Brick (ITU)", .11]]),
    WallType("Cavity brick", [["layer", "Brick (ITU)", .11], ["layer", "Air", .05], ["layer", "Brick (ITU)", .11]]),
    WallType("Concrete, 150 mm", [["layer", "Concrete (ITU)", .15]]),
    WallType("Reinforced concrete, 200 mm", [["layer", "Concrete (ITU)", .05], ["mesh", "Stainless steel 304", .006, .15], ["layer", "Concrete (ITU)", .15]]),
    WallType("Metal sheet, 0.5 mm", [["layer", "Aluminium", 5e-4]]),
]


@lru_cache(maxsize=1)
def shields():
    """Foils and meshes ready to use, as wall types."""
    with open(data_dir() / "materials/shields.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    out = [WallType(r["name"], [["layer", r["material"], float(r["wire_mm"]) / 1000] if r["kind"] == "foil" else
                                ["mesh", r["material"], float(r["wire_mm"]) / 2000, float(r["spacing_mm"]) / 1000]]) for r in rows]
    return out, {r["name"]: r["note"] for r in rows}


def mesh_impedance(f, r, a, sigma, sin2):
    """(TE, TM) sheet impedance in ohm of a square mesh with bonded crossings: wires of radius r, spacing a.

    K. F. Casey, "Electromagnetic shielding behavior of wire-mesh screens" (1988), as given in the ACES Journal paper in
    docs/RESEARCH.md: Z1 = Zw a + jwL, Z2 = Z1 - (jwL / 2) sin^2, L = mu0 a / 2 pi ln(1 / (1 - e^(-2 pi r / a))).
    The wire's own impedance includes the skin effect. Good while the spacing is well under half a wavelength.
    """
    w = 2 * np.pi * f
    L = MU0 * a / (2 * np.pi) * -np.log(1 - np.exp(-2 * np.pi * r / a))
    z1 = wire_impedance(f, r, sigma) * a + 1j * w * L
    return z1, z1 - .5j * w * L * sin2


def wire_impedance(f, r, sigma):
    """Ohm per metre of a round wire, with the skin effect (Bessel functions)."""
    from scipy.special import ive
    g = np.sqrt(2j * np.pi * f * MU0 * sigma)
    x = g * r
    return g / (2 * np.pi * r * sigma) * ive(0, x) / ive(1, x)


def respond(wall, f, angle=0.0):
    """{"TE": (r, t), "TM": (r, t)} for a flat wave at `angle` degrees from square on; t includes the delay through the wall's
    thickness. Angle may be an array. Also the notes, as a list."""
    th = np.radians(np.asarray(angle, float))
    s2, c = np.sin(th) ** 2, np.cos(th)
    k0, w, notes, out = 2 * np.pi * f / C0, 2 * np.pi * f, [], {}
    for pol in ("TE", "TM"):
        z0 = ETA0 / c if pol == "TE" else ETA0 * c
        # waves are carried from the far side to the near one as an admittance and a transmitted share, which never overflows
        Y, t = 1 / z0 + 0j, np.ones(np.shape(th), complex)
        for x in reversed(wall.layers):
            if x[0] == "mesh":
                _, name, r, a = x
                s = library()[name].sigma
                if s is None:
                    raise ValueError(f"A mesh of {name} cannot be worked out: it is not a metal")
                if a > .4 * C0 / f:
                    raise ValueError(f"{wall.name}: the mesh openings ({a * 1000:.4g} mm) are not small against the wavelength ({C0 / f * 1000:.4g} mm), so this method does not hold")
                if 2 * r >= a:
                    raise ValueError(f"{wall.name}: the mesh wires are thicker than their spacing")
                z = mesh_impedance(f, r, a, s, s2)[pol == "TM"]
                Y = Y + 1 / z
                continue
            _, name, d = x
            m = library()[name]
            if m.is_pec:
                Y, t = np.full(np.shape(th), 1e12 + 0j), np.zeros(np.shape(th), complex)
                continue
            eps, mu, warn = m.props(f)
            notes += [n for n in warn if n not in notes]
            kz = np.sqrt(eps * mu - s2 + 0j) * k0
            kz = np.where(kz.imag > 0, -kz, kz)
            zl = w * MU0 * mu / kz if pol == "TE" else kz / (w * EPS0 * eps)
            e1 = np.exp(-1j * kz * d)
            g = (1 / zl - Y) / (1 / zl + Y)                                    # reflection at the far face of this layer
            Y = (1 - g * e1 ** 2) / (1 + g * e1 ** 2) / zl
            t = t * (1 + g) * e1 / (1 + g * e1 ** 2)
        r = (1 / z0 - Y) / (1 / z0 + Y)
        out[pol] = r, t * (1 + r)
    return out, notes


def db(x):
    return 20 * np.log10(np.maximum(np.abs(x), 1e-15))


def budget(wall, f, angle=0.0):
    """Shares of the power passed, thrown back and absorbed, the mean of both polarisations, and the notes."""
    q, notes = respond(wall, f, angle)
    R = sum(abs(q[p][0]) ** 2 for p in q) / 2
    T = sum(abs(q[p][1]) ** 2 for p in q) / 2
    return dict(passed=float(T), back=float(R), absorbed=float(max(0.0, 1 - R - T)), loss_db=float(-10 * np.log10(max(T, 1e-30)))), notes


def skin_depth(f, sigma):
    return float(1 / np.sqrt(np.pi * f * MU0 * sigma))


def near_shielding(wall, f, distance):
    """(electric, magnetic) shielding in dB for a small source close to a large screen, by Schelkunoff's impedance idea:
    the wave arrives with Z = 377 / (k r) (electric source) or 377 k r (magnetic) instead of 377 ohm. An estimate: it
    shows why foil stops nearby magnetic fields far less than it stops distant waves."""
    kr = 2 * np.pi * f / C0 * distance
    out = []
    for z in (ETA0 / min(kr, 1), ETA0 * min(kr, 1)):
        Y, t = 1 / z + 0j, 1 + 0j
        for x in reversed(wall.layers):
            if x[0] == "mesh":
                Y = Y + 1 / mesh_impedance(f, x[2], x[3], library()[x[1]].sigma, 0)[0]
                continue
            m = library()[x[1]]
            if m.is_pec:
                return float("inf"), float("inf")
            eps, mu, _ = m.props(f)
            g = 1j * 2 * np.pi * f / C0 * np.sqrt(eps * mu + 0j)
            g = g if g.real >= 0 else -g
            zl = ETA0 * np.sqrt(mu / eps + 0j) if m.sigma else z                # through air and insulation the source's own impedance stays
            e1 = np.exp(-g * x[2])
            r = (1 / zl - Y) / (1 / zl + Y)
            Y = (1 - r * e1 ** 2) / (1 + r * e1 ** 2) / zl
            t = t * (1 + r) * e1 / (1 + r * e1 ** 2)
        out.append(float(-db(t * 2 / (1 + Y * z))))
    return tuple(out)
