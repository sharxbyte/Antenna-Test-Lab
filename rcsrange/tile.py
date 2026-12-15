"""Relief on a repeating tile, and the reflection of a textured stack.

Interface rule: z_i = carried(z_(i-1)) + t_i + h_i, so layers always fit together.
Tiles up to RCWA_LIMIT wavelengths are solved with rigorous coupled-wave analysis.
"""
from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from functools import reduce
from math import gcd

import numpy as np

from .const import C0
from .materials import PEC, library
from .stack import Layer, Stack, _media, csqrt, flat_response, sound_response

N = 48                       # samples along a tile side
PATTERNS = ["flat", "pyramids", "cut-off pyramids", "honeycomb", "ribs", "waves", "bumps", "dimples", "random", "rough", "formula", "image"]
METHODS = {None: "Automatic", "waves": "Coupled-wave analysis", "local": "Local flat approximation"}


def relief_metal(period, one_way):
    """Permittivity that stands for metal relief. It absorbs nothing, and lets fields in by a small part of the pattern length.

    period is in wavelengths. Grooves that run one way allow a stronger value; for other shapes one that strong does not settle.
    """
    return complex(-1e5 if one_way else -np.clip((8 / period) ** 2, 1e3, 3e4))


RCWA_LIMIT = 2.5             # largest period, in wavelengths, solved exactly


_ALLOWED = dict(sin=np.sin, cos=np.cos, tan=np.tan, sqrt=np.sqrt, exp=np.exp, abs=np.abs, min=np.minimum, max=np.maximum,
                floor=np.floor, sign=np.sign, hypot=np.hypot, pi=np.pi)


def formula_heights(text, x, y):
    """Heights from a formula in x and y, scaled to run from 0 to 1. Only arithmetic and the names above are read."""
    ok = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Constant, ast.Load, ast.Add, ast.Sub, ast.Mult,
          ast.Div, ast.Pow, ast.Mod, ast.USub, ast.UAdd, ast.Compare, ast.Lt, ast.Gt, ast.LtE, ast.GtE)
    try:
        tree = ast.parse(text.replace("^", "**"), mode="eval")
    except SyntaxError as e:
        raise ValueError(f"The formula could not be read: {e.msg}") from e
    for q in ast.walk(tree):
        if (not isinstance(q, ok) or (isinstance(q, ast.Name) and q.id not in _ALLOWED and q.id not in "xy")
                or (isinstance(q, ast.Constant) and not isinstance(q.value, (int, float)))
                or (isinstance(q, ast.Call) and (q.keywords or not isinstance(q.func, ast.Name)))
                or (isinstance(q, ast.BinOp) and isinstance(q.op, ast.Pow)
                    and not (isinstance(q.right, (ast.Constant, ast.UnaryOp)) and len(ast.unparse(q.right)) < 6))):
            raise ValueError("A formula may use x, y, numbers, + - * / ^ and: " + ", ".join(_ALLOWED))
    try:
        with np.errstate(all="ignore"):
            h = eval(compile(tree, "formula", "eval"), {"__builtins__": {}}, {**_ALLOWED, "x": x, "y": y})
    except (TypeError, ValueError, ZeroDivisionError, OverflowError) as e:
        raise ValueError(f"The formula could not be worked out: {e}") from e
    h = np.broadcast_to(np.asarray(h, float), x.shape)
    if not np.isfinite(h).all():
        raise ValueError("The formula has no value somewhere on the tile")
    return (h - h.min()) / np.ptp(h) if np.ptp(h) > 1e-12 else np.zeros(x.shape)


def resample(s, n):
    """A tile's height map at n x n, interpolated with wrap-round, so the edges still meet their opposite edges."""
    m = s.shape[0]
    x = (np.arange(n) + .5) / n * m - .5
    i0 = np.floor(x).astype(int)
    t = x - i0
    a, b = i0 % m, (i0 + 1) % m
    rows = s[a] * (1 - t)[:, None] + s[b] * t[:, None]
    return rows[:, a] * (1 - t)[None] + rows[:, b] * t[None]


def pattern_heights(l: Layer, n=N):
    """Relief of one layer in metres, with zero average."""
    if not l.geometry_on:
        return np.zeros((n, n))
    h = raw_heights(l, n) * l.depth
    if l.sculpt is not None:
        s = np.asarray(l.sculpt, float)
        if s.shape != (n, n):
            s = resample(s, n)
        h = h + s
    return h - h.mean()


def _honeycomb(x, y, top, foot):
    """Walls of six-sided cells on a tile that is 1 wide and sqrt(3) long, from 1 on the wall to 0 in the opening."""
    y = y * np.sqrt(3)
    c = np.array([(i + .5 * (j % 2), j * np.sqrt(3) / 2) for i in range(-1, 3) for j in range(-1, 4)])
    d = (x[..., None] - c[:, 0]) ** 2 + (y[..., None] - c[:, 1]) ** 2
    near = d.argmin(-1)
    apart = np.linalg.norm(c[:, None] - c[None], axis=-1)[near]
    edge = np.where(apart > 1e-9, (d - d.min(-1, keepdims=True)) / np.maximum(2 * apart, 1e-9), np.inf).min(-1)     # distance to the middle of the wall
    a, b = top / 2, max(foot, top) / 2
    return np.clip((b - edge) / max(b - a, 1e-9), 0, 1) if b > a + 1e-9 else (edge <= a).astype(float)


def raw_heights(l: Layer, n=N):
    """Shape of one layer's pattern, from 0 to 1."""
    r = max(1, int(l.repeats))
    u = (np.arange(n) + 0.5) / n
    x, y = np.meshgrid((u * r - l.offset[0] * r) % 1, (u * r - l.offset[1] * r) % 1, indexing="ij")
    k = l.pattern
    if k == "pyramids":
        h = 1 - 2 * np.maximum(np.abs(x - .5), np.abs(y - .5))
    elif k == "cut-off pyramids":
        h = np.minimum(1, (1 - 2 * np.maximum(np.abs(x - .5), np.abs(y - .5))) / max(1 - l.top, 1e-6))
    elif k == "honeycomb":
        h = _honeycomb(x, y, l.top, l.foot)
    elif k == "ribs":
        h = (np.abs(x - .5) < .25).astype(float)
    elif k == "waves":
        h = .5 + .25 * (np.cos(2 * np.pi * x) + np.cos(2 * np.pi * y))
    elif k in ("bumps", "dimples"):
        h = np.sqrt(np.maximum(0, 1 - ((x - .5) ** 2 + (y - .5) ** 2) / .42 ** 2))
        h = h if k == "bumps" else -h
    elif k == "random":
        g = np.random.default_rng(7)
        h = np.zeros((n, n))
        for a in range(0, 4):
            for b in range(-3, 4):
                if (a, b) != (0, 0):
                    h += g.normal() / np.hypot(a, b) * np.cos(2 * np.pi * (a * x + b * y) + g.uniform(0, 6.28))
        h = (h - h.min()) / np.ptp(h)
    elif k == "formula":
        h = formula_heights(l.formula, x, y)
    elif k == "image" and l.image is not None:
        im = np.asarray(l.image, float)
        h = im[(x * im.shape[0]).astype(int) % im.shape[0], (y * im.shape[1]).astype(int) % im.shape[1]]
    else:
        h = np.zeros((n, n))
    return h


_COATS = {}


def even_coat(z, t, tile):
    """Surface at distance t from a repeating relief z, measured square to it: where a ball rolled over z reaches."""
    key = (z.tobytes(), z.shape, float(t), float(tile))
    if key in _COATS:
        return _COATS[key]
    n, k = len(z), 1
    while t * n * k / tile < 6 and k < 8:              # a thin coat needs finer steps than the tile's own samples
        k *= 2
    i = np.arange(n * k) / k
    a, w = i.astype(int) % n, i % 1
    f = z[a] * (1 - w)[:, None] + z[(a + 1) % n] * w[:, None]
    f = f[:, a] * (1 - w) + f[:, (a + 1) % n] * w
    px = tile / (n * k)
    m = min(int(t / px), n * k // 2)
    out = f + t
    for p in range(-m, m + 1):
        for q in range(-m, m + 1):
            s = t * t - (p * p + q * q) * px * px
            if s > 0:
                out = np.maximum(out, np.roll(f, (p, q), (0, 1)) + np.sqrt(s))
    if len(_COATS) > 60:
        _COATS.clear()
    out = _COATS[key] = out[::k, ::k]
    return out


def shared_tile(lengths, largest, tol=.01, most=12):
    """(tile, repeats for each) so that patterns of different lengths all fit, or None if no size up to largest does."""
    base = max(lengths)
    for k in range(1, most + 1):
        tile = base * k
        if tile > largest * (1 + 1e-9):
            return None
        r = [round(tile / x) for x in lengths]
        if all(1 <= q <= most and abs(tile / q - x) <= tol * x for q, x in zip(r, lengths)):
            return tile, r
    return None


def interfaces(stack: Stack, n=N):
    """Heights of every interface, body first, and warnings where a layer had to be thickened."""
    z, out, warn = np.zeros((n, n)), [np.zeros((n, n))], []
    for i, l in enumerate(stack.layers):
        if l.sheet_ohm:
            out.append(z)
            continue
        t = l.thickness
        if l.flat:                                     # fills the relief below; thinnest, at t, over its highest point
            top = np.full_like(z, z.max() + t) + pattern_heights(l, n)
        else:
            under = l.carry * z + (1 - l.carry) * z.mean()
            top = (even_coat(under, t, stack.tile) if l.even and stack.tile and np.ptp(under) > 0 else under + t) + pattern_heights(l, n)
        low = top - z < 0.02 * t
        if low.any():
            warn.append(f"Layer {i + 1} ({l.label()}) is too thin for its relief over "
                        f"{100 * low.mean():.0f}% of the tile, so it was thickened there")
            top = np.maximum(top, z + 0.02 * t)
        out.append(top)
        z = top
    return out, warn


@dataclass
class TileTable:
    """Reflection of a tile against angle."""
    theta: np.ndarray
    az: np.ndarray
    r: np.ndarray           # [az, pol, theta] mirror-direction reflection, phase at the mean surface
    orders: list            # side-lobe orders (m, n)
    lobes: np.ndarray       # [order, az, pol, theta] amplitude along the arriving polarization, TE and TM
    period: np.ndarray      # both sides, m
    method: str
    warnings: list
    scattered: np.ndarray   # [az, pol, theta] reflected power in all directions
    rough: dict | None = None   # for random relief: share [pol, theta] of power scattered without phase, spread g, distance corr

    def diffuse(self, theta, q):
        """Share of power (TE, TM) scattered at random, times its spread over q = the change in sideways wave number."""
        v = np.stack([np.interp(theta, self.theta, self.rough["share"][p]) for p in (0, 1)])
        g, L = np.maximum(np.interp(theta, self.theta, self.rough["g"]), 1e-9), self.rough["corr"]
        s, term = 0, np.exp(-g)
        for m in range(1, int(20 + 3 * g.max(initial=0)) + 1):
            term = term * g / m
            s = s + term * np.pi * L ** 2 / m * np.exp(-(q * L) ** 2 / (4 * m))
        return v * s / -np.expm1(-g)

    def _mix(self, v, theta, az):
        c2 = np.cos(az) ** 2
        w = [np.interp(theta, self.theta, v[a].real) + 1j * np.interp(theta, self.theta, v[a].imag) for a in (0, 1)]
        return w[0] * c2 + w[1] * (1 - c2)

    def lookup(self, theta, az):
        """Reflection for TE and TM at each (theta, az); az is relative to the tile's x axis."""
        return np.stack([self._mix(self.r[:, p], theta, az) for p in (0, 1)])

    def lobe(self, k, theta, az):
        """Amplitude of one side lobe for TE and TM, like lookup."""
        return np.stack([self._mix(self.lobes[k][:, p], theta, az) for p in (0, 1)])


def _conv(cell, grid):
    F = np.fft.fft2(cell) / cell.size
    d = grid[:, None, :] - grid[None, :, :]
    return F[d[..., 0] % cell.shape[0], d[..., 1] % cell.shape[1]]


def _conv_li(cell, grid, axis):
    """The same for the field component across the steps along one axis (Li 1997): inverse rule along it, direct rule along the other."""
    a = cell if axis == 0 else cell.T
    mine, other = grid[:, axis], grid[:, 1 - axis]
    h = np.unique(mine)
    F = np.fft.fft(1 / a, axis=0) / len(a)
    T = np.linalg.inv(F[(h[:, None] - h[None, :]) % len(a)].transpose(2, 0, 1))          # one matrix per row of the cell
    G = np.fft.fft(T, axis=0) / len(T)
    i = mine - h[0]
    return G[(other[:, None] - other[None, :]) % len(T), i[:, None], i[None, :]]


def rcwa(slices, base, period, f, theta, az, mx, my):
    """Reflection of a periodic structure. period: the tile's side, or both sides.

    slices: from the body outward, [(eps cell or scalar, mu cell or scalar, height, sheet admittance)].
    base: None for metal, else (eps, mu).
    Returns (orders, tangential E of each order for TE and TM input, kz, kx, ky, index of order 0).
    """
    lam, k0 = C0 / f, 2 * np.pi * f / C0
    grid = np.array([(a, b) for a in range(-mx, mx + 1) for b in range(-my, my + 1)])
    nh = len(grid)
    I = np.eye(nh)
    px, py = np.broadcast_to(period, 2)
    s = max(np.sin(theta), 1e-6)
    kx = s * np.cos(az) + grid[:, 0] * lam / px
    ky = s * np.sin(az) + grid[:, 1] * lam / py
    Kx, Ky = np.diag(kx).astype(complex), np.diag(ky).astype(complex)

    def homog(e, u):
        q = csqrt(e * u - kx ** 2 - ky ** 2)
        q = np.where(np.abs(q) < 1e-7, 1e-7, q)
        Q = np.block([[-Kx @ Ky / u, Kx @ Kx / u - e * I], [e * I - Ky @ Ky / u, Ky @ Kx / u]])
        qq = np.concatenate([q, q])
        return np.eye(2 * nh, dtype=complex), Q / qq, qq

    def modes(e, u):
        if np.ndim(e) == 0 and np.ndim(u) == 0:
            return homog(e, u)
        (Ei, Ex, Ey), (Ui, Ux, Uy) = [(np.linalg.inv(_conv(c, grid)), _conv_li(c, grid, 0), _conv_li(c, grid, 1)) if np.ndim(c)
                                      else (I / c, c * I, c * I) for c in (e, u)]
        P = np.block([[Kx @ Ei @ Ky, Uy - Kx @ Ei @ Kx], [Ky @ Ei @ Ky - Ux, -Ky @ Ei @ Kx]])
        Q = np.block([[-Kx @ Ui @ Ky, Kx @ Ui @ Kx - Ey], [Ex - Ky @ Ui @ Ky, Ky @ Ui @ Kx]])
        w2, W = np.linalg.eig(P @ Q)
        q = csqrt(w2)
        q = np.where(np.abs(q) < 1e-7, 1e-7, q)
        return W, Q @ W / q, q

    eye = np.eye(2 * nh, dtype=complex)
    Y = None if base is None else homog(*base)[1]
    for e, u, h, sheet in slices:
        W, V, q = modes(e, u)
        rho = -eye if Y is None else np.linalg.solve(V + Y @ W, V - Y @ W)
        X = np.exp(-1j * q * k0 * h)
        rt = X[:, None] * rho * X[None, :]
        Y = np.linalg.solve((W @ (eye + rt)).T, (V @ (eye - rt)).T).T
        if sheet:                                  # sheet current: H above = H below + sheet x E
            Y = Y + np.block([[0 * I, -sheet * I], [sheet * I, 0 * I]])
    V = homog(1 + 0j, 1 + 0j)[1]
    rho = -eye if Y is None else np.linalg.solve(V + Y, V - Y)
    i0 = int(np.nonzero((grid == 0).all(1))[0][0])
    out = []
    for vec in ((-np.sin(az), np.cos(az)), (np.cos(az), np.sin(az))):
        a = np.zeros(2 * nh, complex)
        a[i0], a[nh + i0] = vec
        b = rho @ a
        out.append(np.stack([b[:nh], b[nh:]], 1))
    q = csqrt(1 - kx ** 2 - ky ** 2 + 0j)
    return grid, np.array(out), q, kx, ky, i0


def _slice_stack(stack, f, mats, n_slices=14):
    """Cut the stack into level slices. Returns slices, base, repeats, lift of top above its mean, warnings, media, z."""
    med, warn = _media(stack, f, mats)
    z, w2 = interfaces(stack)
    warn = warn + w2
    live = [l for l in stack.layers if l.textured()]
    g = 1 if any(l.sculpt is not None for l in live) else reduce(gcd, [max(1, int(l.repeats)) for l in live] or [1])
    if N % g:
        g = 1
    c = N // g
    z = [a[:c, :c] for a in z]
    side = (stack.tile or C0 / f / 2) / g
    metal = [i for i, m in enumerate(med) if m[0] is None]
    if metal:
        i = metal[-1] + 1
        med, z, base = med[i:], z[i:], None
        if np.ptp(z[0]) > 0:                           # the metal above its own lowest point becomes a patterned layer
            one_way = all(np.ptp(a, axis=1).max() == 0 for a in z)
            stand_in = relief_metal(side * f / C0, one_way)
            med, z = [(stand_in, 1 + 0j, 1.0, 0.0), *med], [np.full_like(z[0], z[0].min()), *z]
    else:
        base = None if stack.base == PEC else (mats or library())[stack.base].props(f)[:2]
    skin = float(np.clip(C0 / f / 50, side / 32, side / 16))     # a resistive sheet over relief becomes a thin coat that conducts as much
    for i, m in enumerate(med):
        if m[3] and np.ptp(z[i + 1]) > 0:
            y = m[3]
            over = even_coat(z[i + 1], skin, side)
            med[i] = (1 - 1j * y * C0 / (2 * np.pi * f * skin), 1 + 0j, skin, 0.0)
            z = z[:i + 1] + [np.maximum(a, over) for a in z[i + 1:]]
            warn.append(f"A resistive sheet over relief is calculated as a coat {skin * 1000:.2g} mm thick, with an error of up to about 0.15 of the arriving wave")
    zmax, z0 = max(a.max() for a in z), z[0].max()
    edges = sorted({round(float(v), 12) for a in z for v in (a.min(), a.max(), a.mean())})
    step = max((zmax - z0) / n_slices, 1e-9)
    cuts = [edges[0]]
    for a, b in zip(edges[:-1], edges[1:]):
        rough = any(np.ptp(s) > 0 and s.min() < b - 1e-12 and s.max() > a + 1e-12 for s in z)
        k = int(np.ceil((b - a) / step)) if rough else 1
        cuts += list(np.linspace(a, b, k + 1)[1:])
    slices = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        if b - a < 1e-11:
            continue
        mid = (a + b) / 2
        e, u = np.ones((c, c), complex), np.ones((c, c), complex)
        for i, m in enumerate(med):
            if m[2] > 0:
                sel = (z[i] <= mid) & (mid < z[i + 1])
                e[sel], u[sel] = m[0], m[1]
        e = complex(e[0, 0]) if (e == e[0, 0]).all() else e
        u = complex(u[0, 0]) if (u == u[0, 0]).all() else u
        sh = 0.0
        for i, m in enumerate(med):
            if m[3] and abs(z[i + 1].mean() - b) < 1e-10:
                sh = sh + m[3]
        slices.append((e, u, b - a, sh))
    return slices, base, g, zmax - z[-1].mean(), warn, med, z


_CACHE: dict[str, TileTable] = {}


def _key(stack, f, mats, extra):
    h = hashlib.sha1(repr((f, stack.base, stack.tile, stack.method, extra)).encode())
    lib = mats or library()
    for l in stack.layers:
        m = lib.get(l.material)
        h.update(repr((l.material, l.thickness, l.carry, l.pattern, l.depth, l.repeats, l.sheet_ohm, l.sheet_react,
                       l.material_on, l.geometry_on, l.formula, l.offset, l.corr, l.even, l.top, l.foot, l.hole, l.hole_gap, l.flat,
                       m and (m.points, m.fits, m.density, m.sound_speed, m.sound_loss, m.shear_speed, m.shear_loss))).encode())
        for a in (l.sculpt, l.image):
            h.update(b"-" if a is None else np.asarray(a, np.float32).tobytes())
    return h.hexdigest()


def _rough_table(stack, f, mats, water, theta, az, lam):
    """Random relief that never repeats: the steady part of the reflection, and the power scattered without phase.

    Each place is treated as a flat stack of its own local thickness, which needs gentle slopes.
    """
    k0, warn = 2 * np.pi / lam, []
    rough = [i for i, l in enumerate(stack.layers) if l.rough()]
    if any(l.textured() and not l.rough() for l in stack.layers):
        warn.append("Repeating patterns are taken as level in a stack that also has a random rough surface")
    for i in rough:
        l = stack.layers[i]
        if l.depth / l.corr > .25:
            warn.append(f"{l.label()}: the rough surface is steep for this method, so its scattering is approximate")
        if l.depth > .4 * l.thickness:
            warn.append(f"{l.label()}: the rough surface is deep for the layer's thickness, so some places were thickened")
    if any(l.flat for l in stack.layers):
        warn.append("A flat fill over random relief takes its highest point as 3 RMS heights above the mean")
    if len(rough) == 1:
        x, w = np.polynomial.hermite_e.hermegauss(21)
        x, w = x[:, None], w / w.sum()
    else:                                              # evenly scattered sample of independent heights
        from scipy.special import ndtri
        a = (np.arange(1, 1025)[:, None] * np.sqrt([2, 3, 5, 7, 11, 13, 17, 19][:len(rough)])) % 1
        x, w = ndtri(np.clip(a, 1e-4, 1 - 1e-4)), np.full(len(a), 1 / len(a))
    z, zm, th, rms = np.zeros(len(x)), 0.0, [], np.zeros(len(rough))
    for i, l in enumerate(stack.layers):
        t = 0.0 if l.sheet_ohm else l.thickness
        own = np.zeros(len(rough))
        if i in rough:
            own[rough.index(i)] = l.depth
        if l.flat and not l.sheet_ohm:                 # highest point of random relief taken as 3 RMS above its mean
            high = zm + 3 * float(np.sqrt(rms @ rms))
            top = np.maximum(high + t + x @ own, z + .02 * t)
            rms = own
            th.append(top - z)
            z, zm = top, high + t
            continue
        if not l.sheet_ohm:
            rms = rms * l.carry + own
        top = z if l.sheet_ohm else np.maximum(zm + l.carry * (z - zm) + t + x @ own, z + .02 * t)
        th.append(top - z)
        z, zm = top, zm + t
    F = np.zeros((2, len(theta), len(x)), complex)
    for j, q in enumerate(theta):
        if water:
            r, w2 = sound_response(stack, f, np.full(len(x), q), *water, mats=mats, thickness=th)
        else:
            o = flat_response(stack, f, np.full(len(x), q), mats, thickness=th)
            r, w2 = o["r"], o["warnings"]
        F[:, j] = r * np.exp(2j * k0 * np.cos(q) * (z - zm))
    steady, power = (F * w).sum(-1), (np.abs(F) ** 2 * w).sum(-1)
    corr = np.average([stack.layers[i].corr for i in rough], weights=[stack.layers[i].depth for i in rough])
    extra = dict(share=np.maximum(power - np.abs(steady) ** 2, 0), corr=float(corr),
                 g=(2 * k0 * np.cos(theta)) ** 2 * max(float(rms @ rms), 1e-30))
    return TileTable(theta, az, np.stack([steady, steady]), [], np.zeros((0, 2, 2, len(theta)), complex), np.full(2, stack.tile or lam / 2),
                     "Random rough surface", sorted(set(warn + w2)), np.stack([power, power]), extra)


def tile_table(stack: Stack, f: float, mats=None, water=None) -> TileTable:
    """Reflection table for a textured stack. water = (density, sound speed) selects sonar."""
    key = _key(stack, f, mats, water)
    if key in _CACHE:
        return _CACHE[key]
    lam = (water[1] if water else C0) / f
    theta = np.radians([0, 10, 20, 30, 40, 50, 60, 70, 80, 88])
    az = np.array([0.0, np.pi / 2])
    k0 = 2 * np.pi / lam
    tile = np.array(stack.sides()) if stack.tile else np.full(2, lam / 2)
    if any(l.rough() for l in stack.layers):
        _CACHE[key] = _rough_table(stack, f, mats, water, theta, az, lam)
        return _CACHE[key]
    r = np.zeros((2, 2, len(theta)), complex)
    scat = np.zeros((2, 2, len(theta)))
    if not water:
        slices, base, g, lift, warn, med, z = _slice_stack(stack, f, mats)
        period = tile / g
    if water or stack.method == "local" or (stack.method != "waves" and period.max() > RCWA_LIMIT * lam):
        method = "Local flat approximation (gentle relief only)"
        deep = max([l.depth for l in stack.layers if l.textured()] + [0.0])      # steps in height must stay small against the wave
        z, warn = interfaces(stack, N * int(np.clip(np.ceil(deep / lam * 32 / N), 1, 6)))
        if not water and stack.method == "local":
            warn = warn + ["The local flat approximation was chosen by hand. It suits patterns much larger than a wavelength"]
        elif not water:
            warn = warn + ["The pattern repeats too slowly for the exact solver; a local flat approximation was used"]
        th = [b - a for a, b in zip(z, z[1:])]
        d = z[-1] - z[-1].mean()
        fields = np.zeros((2, len(theta)) + d.shape, complex)
        for j, t in enumerate(theta):
            if water:
                rr, w = sound_response(stack, f, np.full(d.shape, t), *water, mats=mats, thickness=th)
            else:
                o = flat_response(stack, f, np.full(d.shape, t), mats, thickness=th)
                rr, w = o["r"], o["warnings"]
            fields[:, j] = rr * np.exp(2j * k0 * np.cos(t) * d)
        warn = warn + w
        period = tile
        F = np.fft.fft2(fields, axes=(-2, -1)) / d.size
        r[:] = F[:, :, 0, 0][None]
        scat[:] = (np.abs(F) ** 2).sum((-2, -1))[None]
        # a field varying as e^{-jG.r} with G = (m, n) is numpy's Fourier index (-m, -n)
        orders = [(m, n) for m in range(-3, 4) for n in range(-3, 4)
                  if (m, n) != (0, 0) and np.hypot(m / period[0], n / period[1]) * lam < 2]
        lobes = np.zeros((len(orders), 2, 2, len(theta)), complex)
        for k, (m, n) in enumerate(orders):
            lobes[k] = F[:, :, -m, -n][None]
    else:
        method = "Coupled-wave analysis"
        if period.max() > RCWA_LIMIT * lam:
            warn = warn + ["Coupled-wave analysis was chosen by hand for a pattern too long for it, so it is approximate"]
        one_d = all(np.ptp(a, axis=1).max() == 0 for a in z)
        solid = [m for m in med if m[0].real > -900 and m[2] > 1e-12]
        nmax = max([min(abs(np.sqrt(m[0] * m[1])), 8) for m in solid] + [1.0])
        mx, my = (int(min(4, max(2, np.ceil(p * nmax / lam) + 1))) for p in period)
        if len(solid) < len(med):                      # fields at metal corners need more waves
            mx, my = max(mx, 4), max(my, 4)
            warn = warn + ["Relief on metal is approximate: about 0.1 of the reflected wave's strength and phase in tests, and more where the relief is a quarter wavelength deep"]
        if one_d:
            mx, my = mx + 4, 0
        orders = [(m, n) for m in range(-mx, mx + 1) for n in range(-my, my + 1)
                  if (m, n) != (0, 0) and np.hypot(m / period[0], n / period[1]) * lam < 2]
        lobes = np.zeros((len(orders), 2, 2, len(theta)), complex)
        for a, ph in enumerate(az):
            basis = np.array([(-np.sin(ph), np.cos(ph)), (np.cos(ph), np.sin(ph))])
            for j, t in enumerate(theta):
                grid, out, q, kx, ky, i0 = rcwa(slices, base, period, f, t, ph, mx, my)
                shift = np.exp(1j * k0 * (q + q[i0]) * lift)      # move the phase reference to the mean surface
                for p in (0, 1):
                    r[a, p, j] = (out[p][i0] @ basis[p]) * shift[i0]
                    ex, ey = out[p].T
                    ez = (kx * ex + ky * ey) / np.where(np.abs(q) < 1e-9, 1e-9, q)
                    pw = (np.abs(ex) ** 2 + np.abs(ey) ** 2 + np.abs(ez) ** 2) * q.real
                    scat[a, p, j] = pw.sum() * (1 / np.cos(t) if p == 0 else np.cos(t))
                    for k, o in enumerate(orders):
                        i = int(np.nonzero((grid == o).all(1))[0][0])
                        if q[i].real > 1e-6:
                            lobes[k, a, p, j] = (out[p][i] @ basis[p]) * shift[i]
    if method.startswith("Coupled"):                   # a lobe ends inside a step of the table: hold its strength up to there
        live = np.abs(lobes) > 0
        for j, q in [(j, q) for j in range(len(theta)) for q in (j - 1, j + 1) if 0 <= q < len(theta)]:
            lobes[..., j] = np.where(~live[..., j] & live[..., q], lobes[..., q], lobes[..., j])
    tab = TileTable(theta, az, r, orders, lobes, period, method, sorted(set(warn)), scat)
    if len(_CACHE) > 400:
        _CACHE.clear()
    _CACHE[key] = tab
    return tab


def suggest_tile(wavelengths):
    """(default, largest) tile size from the wavelengths in the test range."""
    return min(wavelengths) / 2, max(wavelengths)


def snap(u, grid):
    """A place on the tile moved to the nearest line of a grid with this many divisions; 0: no grid. 1 is the far edge."""
    return u if not grid else np.round(np.asarray(u, float) * grid) / grid


def height_at(h, cx, cy):
    """The height of a map at a point (0..1), from the cell under it."""
    n = h.shape[0]
    return float(h[int(cx * n) % n, int(cy * n) % n])


def footprint(n, path, radius, square=False, hard=False):
    """How strongly a brush led along path, (k, 2) in tile sides, covers each cell of an n x n map: 0 to 1.

    A cell takes the strongest cover any place on the path gives it, so going over it again adds nothing. The brush
    wraps round the tile's edges. radius: half the width. hard: full strength up to the rim, else fading toward it.
    """
    u, P = (np.arange(n) + .5) / n, np.asarray(path, float).reshape(-1, 2)
    r = max(radius, (.5 if square else .71) / n)       # never so small that it misses every cell
    x, y = (np.abs(u[:, None] - P[:, i]) % 1 for i in (0, 1))
    x, y = np.minimum(x, 1 - x)[:, None] / r, np.minimum(y, 1 - y)[None] / r
    d = (np.maximum(x, y) if square else np.hypot(x, y)).min(-1)
    if hard:
        return (d <= 1 + 1e-9).astype(float)
    if square:
        t = np.clip(2 * (1 - d), 0, 1)                 # level over the inner half, then down to the rim
        return t * t * (3 - 2 * t)
    w = np.exp(-2.5 * d ** 2)
    w[w < .05] = 0
    return w


def sculpted(h, w, amount, mode, level=0.0):
    """Heights h after one stroke that covers them by w (see footprint). "flatten" brings them to level."""
    if mode == "raise":
        return h + w * amount
    if mode == "lower":
        return h - w * amount
    if mode == "smooth":
        m = h
        for _ in range(4):
            m = sum(np.roll(m, (a, b), (0, 1)) for a in (-1, 0, 1) for b in (-1, 0, 1)) / 9
        return h + w * (m - h)
    return h + w * (level - h)
