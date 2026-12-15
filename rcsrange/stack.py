"""Layer stacks and their reflection.

Layers are listed from the body outward. All reflection coefficients here are for
the *tangential* electric field, so a perfect conductor gives -1 for both TE and TM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

import numpy as np

from .const import C0, ETA0
from .materials import AIR, PEC, Material, films, library


@dataclass
class Layer:
    material: str = AIR
    thickness: float = 1e-3               # m, average
    carry: float = 1.0                    # 1 = relief below shows through, 0 = levels off
    pattern: str = "flat"
    depth: float = 0.0                    # m, peak to valley
    repeats: int = 1
    sculpt: np.ndarray | None = None      # extra relief drawn by the user, m
    sheet_ohm: float | None = None        # resistive sheet instead of a slab, ohm per square
    sheet_react: float = 0.0
    image: np.ndarray | None = None       # 0..1 heights for the "image" pattern
    formula: str = "sin(2*pi*x)*sin(2*pi*y)"     # for the "formula" pattern; x and y run from 0 to 1
    offset: tuple = (0.0, 0.0)            # shift of the pattern, as a share of the tile
    corr: float = 5e-3                    # m, distance over which a "rough" surface stays alike
    top: float = .3                       # share of the pattern length: flat top of cut-off pyramids, or honeycomb wall at the top
    foot: float = .3                      # honeycomb wall at the bottom
    hole: float = 0.0                     # m, radius of round holes sealed inside the layer (sonar)
    hole_gap: float = 0.0                 # m, distance between the centres of those holes
    even: bool = False                    # thickness measured square to the surface below, not straight up
    flat: bool = False                    # flat fill: top level at the highest point below + thickness
    material_on: bool = True              # switched off only when sharing out mitigation
    geometry_on: bool = True

    def textured(self):
        return self.geometry_on and not self.sheet_ohm and (
            (self.pattern != "flat" and self.depth > 0) or (self.sculpt is not None and np.ptp(self.sculpt) > 0))

    def rough(self):
        """A random surface that never repeats. depth is its RMS height."""
        return self.textured() and self.pattern == "rough"

    def label(self):
        return f"{self.material if self.material in films() else 'Resistive sheet'}, {self.sheet_ohm:g} ohm" if self.sheet_ohm else self.material


PARTS = ("Body", "Window", "Intake", "Exhaust", "Control surface", "Intake cover")
LEFT_OUT = {"wind": "Left out of wind", "radar": "Left out of radar", "both": "Left out of wind and radar"}      # marks too, see parts.leave_out
MARKED = PARTS[4:]                     # these keep the stack they are on, so they follow the body until they get another, see parts.py


@dataclass
class Stack:
    name: str = "Bare metal"
    base: str = PEC
    layers: list[Layer] = field(default_factory=list)
    tile: float | None = None             # m
    direction: float | None = None        # degrees, None = automatic
    fade: bool = True
    method: str | None = None             # how relief is calculated: None = automatic, "waves" or "local"
    fixed_db: float | None = None         # echo set by hand, in dB against flat metal; the layers are then ignored
    grid: object = None                   # an intake grid (grid.Grid) instead of layers
    preset: str | None = None             # published pattern this was made from, see presets.py
    preset_scale: float = 1.0
    rough: float | None = None            # m, height of the sand grains that would slow the air as much; None = smooth paint
    bond: float | None = None             # J/m2, energy that peels the layers off the body, for a glue of one's own
    glue: str | None = None               # name of a glue in adhesives.csv; None = the best of them for the temperatures
    part: str = "Body"                    # what its faces are: one of PARTS
    jet: dict | None = None               # engine settings of an exhaust, see thrust.JET
    recovery: float | None = None         # share of pressure an intake keeps

    def textured(self):
        return not self.special() and any(l.textured() for l in self.layers)

    def sides(self):
        """The tile's two sides, m. Honeycomb needs one that is longer by the square root of 3."""
        t = self.tile or 0.0
        return t, t * (3 ** .5 if any(l.textured() and l.pattern == "honeycomb" for l in self.layers) else 1.0)

    def special(self):
        """True where the reflection does not come from the layers."""
        return self.fixed_db is not None or self.grid is not None

    def thickness(self):
        return sum(l.thickness for l in self.layers if not l.sheet_ohm)

    def variant(self, on: dict):
        """Copy with features switched: on[(layer index, 'material' | 'geometry')] = bool."""
        ls = [replace(l, material_on=on.get((i, "material"), True), geometry_on=on.get((i, "geometry"), True))
              for i, l in enumerate(self.layers)]
        return replace(self, layers=ls)


def _media(stack: Stack, f: float, mats=None):
    """[(eps, mu, thickness, sheet admittance on its outer face)] from the body outward, and warnings."""
    lib = mats or library()
    out, warn = [], []
    for l in stack.layers:
        if l.sheet_ohm:
            y = ETA0 / (l.sheet_ohm + 1j * l.sheet_react) if l.material_on else 0.0
            out.append((1 + 0j, 1 + 0j, 0.0, y))
            continue
        if not l.material_on or l.material == AIR:
            out.append((1 + 0j, 1 + 0j, l.thickness, 0.0))
            continue
        m: Material = lib[l.material]
        if m.is_pec:
            out.append((None, None, l.thickness, 0.0))
            continue
        e, u, w = m.props(f)
        warn += w
        out.append((e, u, l.thickness, 0.0))
    return out, warn


def csqrt(z):
    """Square root with a non-positive imaginary part, i.e. a wave that decays."""
    q = np.sqrt(np.asarray(z, dtype=complex))
    return np.where(q.imag > 0, -q, q)


def _admittance(eps, mu, s2, pol):
    q = csqrt(eps * mu - s2)
    q = np.where(np.abs(q) < 1e-9, 1e-9, q)
    return (q / mu if pol == 0 else eps / q), q


def _nz(x):
    return np.where(np.abs(x) < 1e-12, 1e-12, x)


def flat_response(stack: Stack, f: float, theta, mats=None, thickness=None):
    """Exact response of a flat stack.

    theta: angles from the normal, any shape. thickness: optional list of arrays that
    override the layer thicknesses (used for gentle relief).
    Returns dict with r (2, ...) tangential reflection for TE and TM, R, T, A,
    absorbed (layers, 2, ...), warnings.
    """
    theta = np.asarray(theta, float)
    if stack.special():
        return _special(stack, f, theta)
    med, warn = _media(stack, f, mats)
    s2, k0 = np.sin(theta) ** 2, 2 * np.pi * f / C0
    first = 0                                   # anything inside a metal layer is hidden
    for i, m in enumerate(med):
        if m[0] is None:
            first = i + 1
    metal = first > 0 or stack.base == PEC
    med_v = med[first:]
    thick = [m[2] for m in med_v] if thickness is None else list(thickness)[first:]
    shape = np.broadcast_shapes(theta.shape, *[np.shape(t) for t in thick])
    r_all = np.zeros((2,) + shape, complex)
    T = np.zeros((2,) + shape)
    absorbed = np.zeros((len(med), 2) + shape)
    eb = mb = 1 + 0j
    if not metal and stack.base != AIR:
        eb, mb, w = (mats or library())[stack.base].props(f)
        warn += w
    for p in (0, 1):
        ys, qs = [], []
        for e, u, _, _ in med_v:
            y, q = _admittance(e, u, s2, p)
            ys.append(y)
            qs.append(q)
        y_air, _ = _admittance(1 + 0j, 1 + 0j, s2, p)
        y_base, _ = _admittance(eb, mb, s2, p)
        # upward pass: admittance seen looking down, just above each layer and its sheet
        below = None if metal else y_base
        rho, look = [], []
        for i, (_, _, _, sh) in enumerate(med_v):
            if below is None:
                r = -np.ones(shape, complex)
            else:
                r = np.broadcast_to((ys[i] - below) / (ys[i] + below), shape)
            rho.append(r)
            rt = r * np.exp(-2j * k0 * qs[i] * thick[i])
            below = ys[i] * (1 - rt) / _nz(1 + rt) + sh
            look.append(below)
        r = -np.ones(shape, complex) if below is None else (y_air - below) / (y_air + below)
        r_all[p] = r
        # downward pass: power crossing each surface
        inc = np.maximum(y_air.real, 1e-12)
        e_tan = np.broadcast_to(1 + r, shape)
        for i in range(len(med_v) - 1, -1, -1):
            top = np.abs(e_tan) ** 2 * look[i].real
            d = k0 * qs[i] * thick[i]
            amp = e_tan / _nz(1 + rho[i] * np.exp(-2j * d)) * np.exp(-1j * d)
            e_bot = amp * (1 + rho[i])
            bot = np.real(e_bot * np.conj(amp * (1 - rho[i]) * ys[i]))
            absorbed[first + i, p] = (top - bot) / inc
            e_tan = e_bot
        if not metal:
            T[p] = np.abs(e_tan) ** 2 * y_base.real / inc
    R = np.abs(r_all) ** 2
    return dict(r=r_all, R=R, T=T, A=1 - R - T, absorbed=absorbed, warnings=warn)


def _special(stack, f, theta):
    """A reflection that was typed in, or that of an intake grid. What passes the grid is counted as T."""
    if stack.fixed_db is not None:
        r = np.full((2,) + theta.shape, -10 ** (stack.fixed_db / 20), complex)
        t, warn = np.zeros_like(r), []
    else:
        from .grid import notes, response
        (r, t), warn = response(stack.grid, f, theta), notes(stack.grid, f)
    R, T = np.abs(r) ** 2, np.abs(t) ** 2
    return dict(r=r, R=R, T=T, A=1 - R - T, absorbed=np.zeros((len(stack.layers), 2) + theta.shape), warnings=warn)


def _solid(m, s, w):
    """Wave amplitudes of an elastic solid: velocity and stress of its up- and down-going waves.

    Columns are the compression and the shear wave. Rows are along and out of the surface.
    Returns (Mu, Md, Nu, Nd, vertical slownesses), each matrix shaped (..., 2, 2).
    """
    cp, cs = _lossy(m.sound_speed, m.sound_loss), _lossy(m.shear_speed, m.shear_loss)
    mu = m.density * cs ** 2
    lam = m.density * cp ** 2 - 2 * mu
    qp, qs = csqrt(1 / cp ** 2 - s ** 2), csqrt(1 / cs ** 2 - s ** 2)
    s = s + 0j

    def mats(q1, q2, v1, v2):
        M = np.stack([np.stack([v1[0], v2[0]], -1), np.stack([v1[1], v2[1]], -1)], -2)
        rows = [[-mu * (q * v[0] + s * v[1]) for q, v in ((q1, v1), (q2, v2))],
                [-((lam + 2 * mu) * q * v[1] + lam * s * v[0]) for q, v in ((q1, v1), (q2, v2))]]
        return M, np.stack([np.stack(r, -1) for r in rows], -2)
    Mu, Nu = mats(qp, qs, (s * cp, qp * cp), (qs * cs, -s * cs))
    Md, Nd = mats(-qp, -qs, (s * cp, -qp * cp), (qs * cs, s * cs))
    return Mu, Md, Nu, Nd, np.stack([qp, qs], -1)


def _holes(m, a, gap, f):
    """Admittance of a square row of round holes in an elastic solid, per area: volume taken in per second and pascal.

    Each hole rings at sqrt(4 G / rho) / a, with G the shear modulus. The moving mass is less where holes are close, by the
    lattice sum 3.900 a / gap. What they send out as sound follows from the layers on both sides (see Leroy et al. 2009).
    """
    w = 2 * np.pi * f
    G = m.density * _lossy(m.shear_speed, m.shear_loss) ** 2
    return 1j * w * 4 * np.pi * a * a / gap ** 2 / (4 * G / a - m.density * a * w * w * (1 - 3.900 * a / gap))


def _lossy(c, loss):
    """Complex wave speed from a loss in dB per wavelength."""
    return c / (1 - 1j * (loss or 0.0) / 54.575)


def _inv(A):
    d = _nz(A[..., 0, 0] * A[..., 1, 1] - A[..., 0, 1] * A[..., 1, 0])
    return np.stack([np.stack([A[..., 1, 1], -A[..., 0, 1]], -1), np.stack([-A[..., 1, 0], A[..., 0, 0]], -1)], -2) / d[..., None, None]


def sound_response(stack: Stack, f: float, theta, rho_w, c_w, mats=None, thickness=None):
    """Pressure reflection of layers in water.

    Materials with a shear wave speed are treated as elastic solids, the rest as fluids. Layers without
    density and sound speed are left out and reported, never guessed.
    """
    lib = mats or library()
    theta = np.asarray(theta, float)
    if stack.special():
        r = 10 ** (stack.fixed_db / 20) if stack.fixed_db is not None else 1.0
        return np.full(theta.shape, r, complex), [] if stack.grid is None else ["Sonar: an intake grid is treated as a closed, hard surface"]
    thick = [l.thickness for l in stack.layers] if thickness is None else thickness
    shape = np.broadcast_shapes(theta.shape, *[np.shape(t) for t in thick])
    s = np.broadcast_to(np.sin(theta) / c_w, shape)
    warn, w = [], 2 * np.pi * f

    def z_of(m):
        sz = csqrt((1 / _lossy(m.sound_speed, m.sound_loss)) ** 2 - s ** 2)
        return m.density / np.where(np.abs(sz) < 1e-12, 1e-12, sz), sz
    # What lies below is either "hard", a pressure/velocity ratio (fluid side), or a 2 x 2 stress/velocity matrix
    base = lib.get(stack.base)
    below = ("hard", None)
    if stack.base == AIR:
        below = ("fluid", np.zeros(shape, complex))
    elif base is not None and base.has_sound():
        if base.shear_speed:
            Mu, Md, Nu, Nd, _ = _solid(base, s, w)
            below = ("solid", Nd @ _inv(Md))
        else:
            below = ("fluid", z_of(base)[0])
    else:
        warn.append("Sonar: no sound data for the body, treated as ideally hard")

    def as_fluid(b):                                   # a fluid cannot push the solid sideways
        if b[0] != "solid":
            return b
        Z = b[1]
        return "fluid", Z[..., 1, 1] - Z[..., 1, 0] * Z[..., 0, 1] / _nz(Z[..., 0, 0])
    todo = []
    for l, t in zip(stack.layers, thick):              # a layer with sealed holes: half of it, the row of holes, the other half
        m = lib.get(l.material)
        if l.hole > 0 and l.material_on and not l.sheet_ohm and m is not None and m.has_sound():
            if not m.shear_speed:
                warn.append(f"Sonar: holes in {l.label()} need its shear wave speed, so they are left out")
            elif l.hole_gap <= 2 * l.hole or l.thickness <= 2 * l.hole:
                warn.append(f"Sonar: the holes in {l.label()} do not fit, so they are left out")
            else:
                if c_w / f < 5 * l.hole_gap:
                    warn.append(f"Sonar: the holes in {l.label()} are far apart for this frequency, so their effect is approximate")
                todo += [(l, np.asarray(t) / 2), (None, _holes(m, l.hole, l.hole_gap, f)), (l, np.asarray(t) / 2)]
                continue
        todo.append((l, t))
    for l, t in todo:
        if l is None:                                  # the holes take in volume: their admittance adds to what lies below
            if below[0] == "fluid":
                below = "fluid", 1 / (1 / _nz(below[1]) + t)
            else:
                Y = _inv(below[1])
                Y = np.stack([Y[..., 0, :], np.stack([Y[..., 1, 0], Y[..., 1, 1] + t], -1)], -2)
                below = "solid", _inv(Y)
            continue
        m = lib.get(l.material)
        if not l.material_on or l.sheet_ohm or l.material == AIR:
            continue
        if m is None or not m.has_sound():
            warn.append(f"Sonar: {l.label()} has no sound data, so this layer is left out")
            continue
        t = np.broadcast_to(t, shape)
        if m.shear_speed:
            Mu, Md, Nu, Nd, q = _solid(m, s, w)
            E = np.exp(-1j * w * q * t[..., None])
            if below[0] == "hard":
                rho = -_inv(Mu) @ Md
            else:
                Z = below[1]
                if below[0] == "fluid":
                    Z = np.zeros(shape + (2, 2), complex)
                    Z[..., 1, 1] = below[1]
                rho = -_inv(Nu - Z @ Mu) @ (Nd - Z @ Md)
            rt = E[..., :, None] * rho * E[..., None, :]
            below = "solid", (Nu @ rt + Nd) @ _inv(Mu @ rt + Md)
            continue
        z, sz = z_of(m)
        kind, zin = as_fluid(below)
        rho = np.ones(shape, complex) if kind == "hard" else (zin - z) / (zin + z)
        rt = rho * np.exp(-2j * w * sz * t)
        below = "fluid", z * (1 + rt) / _nz(1 - rt)
    z0 = rho_w * c_w / np.maximum(np.cos(theta), 1e-9)
    kind, zin = as_fluid(below)
    r = np.ones(shape, complex) if kind == "hard" else (zin - z0) / (zin + z0)
    return r, warn


def absorbed_at_depth(stack: Stack, f: float, theta=0.0, mats=None, parts=40):
    """Absorbed power through the stack for 1 W/m2 arriving, averaged over polarization.

    Returns (edges of the slices from the body outward in m, W/m3 in each slice, layer of each slice, W/m2 per sheet).
    """
    ls, edges, src = [], [0.0], []
    for i, l in enumerate(stack.layers):
        n = 1 if l.sheet_ohm or l.thickness <= 0 else parts
        for _ in range(n):
            ls.append(replace(l, thickness=l.thickness / n))
            src.append(i)
    a = flat_response(replace(stack, layers=ls), f, float(theta), mats)["absorbed"].mean(1)
    cosi = np.cos(theta)                               # the surface catches less power at a slant
    dens, lay, sheets = [], [], {}
    for x, l, i in zip(a, ls, src):
        if l.sheet_ohm or l.thickness <= 0:
            sheets[i] = float(x * cosi)
            continue
        edges.append(edges[-1] + l.thickness)
        dens.append(float(x * cosi) / l.thickness)
        lay.append(i)
    return np.array(edges), np.array(dens), np.array(lay, int), sheets


def gather(warnings):
    """Warnings of a sweep, with one line per material instead of one per frequency."""
    return sorted({re.sub(r"no data near [\d.e+-]+ GHz", "no data for part of this sweep", w) for w in warnings})


def rozanov_thickness(f1, f2, level_db):
    """Smallest thickness of a non-magnetic, metal-backed absorber holding level_db over f1..f2."""
    return abs(level_db) * np.log(10) / 20 * (C0 / f1 - C0 / f2) / (2 * np.pi ** 2)


def preset_stacks():
    g, pvb = "Window glass (annealed, 2.22 mm)", "Polyvinyl butyral (PVB) interlayer"
    return {
        "Laminated glass": [Layer(g, 3e-3), Layer(pvb, 0.76e-3), Layer(g, 3e-3)],
        "Bullet-resistant glass (example build)": [Layer(g, 6e-3), Layer(pvb, 1.52e-3), Layer(g, 6e-3),
                                                   Layer(pvb, 1.52e-3), Layer(g, 6e-3)],
        "Cardboard shell, see-through (4 mm corrugated)": [Layer("Cardboard, corrugated", 4e-3)],
        "Salisbury screen (10 GHz)": [Layer(AIR, C0 / 10e9 / 4), Layer(AIR, 0.0, sheet_ohm=ETA0)],
    }
