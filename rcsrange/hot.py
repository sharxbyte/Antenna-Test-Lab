"""Heat of fast flight: how warm the skin gets, how far it grows, when a layer fails, and what that does to the echo.

Air that is slowed by the skin warms it. Heat then soaks through the layers and the body's skin, one-dimensional, and the
layers grow. They are bonded, so all share one growth in the plane, and layers that want to grow differently are stretched
or squeezed. Models are drawn at ROOM degrees, and are free of stress there. Temperatures in degrees C, unless named kelvin.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np

from . import ducts, flight, openings
from . import wind as W
from .const import data_dir
from .heat import STILL_AIR
from .materials import AIR, PEC
from .model import enclosed
from .stack import Stack

ROOM, ZERO = 20.0, 273.15
SIGMA, CP = 5.670374e-8, 1005.0           # W/m2K4, J/kgK
PRANDTL = .71
SLICES = 5                                # per layer
TOP_MACH = 4.0                            # the sweep for the highest speed stops here; air changes its nature further up
SKIN_THICK = 2e-3                         # m, until another is typed
GROUPS = 12                               # most temperatures an echo is calculated at
SMALL = 15.0                              # K, warming below this leaves the echo as it is
KINDS = {"limit": "is hotter than its highest working temperature", "soften": "softens", "melt": "melts", "yield": "is bent out of shape for good",
         "fracture": "cracks", "peel": "peels off", "glue": "comes loose because its glue gets too hot", "cold": "may come loose because its glue gets too cold"}
NAMES = {"limit": "a highest temperature", "expansion": "expansion", "modulus": "stiffness", "strength": "strength"}


# ---------------------------------------------------------------- surface finish

@lru_cache(maxsize=1)
def finishes():
    """name -> height in m of the sand grains that would slow the air as much."""
    with open(data_dir() / "aircraft/finishes.csv", encoding="utf-8-sig", newline="") as f:
        return {r["finish"]: float(r["sand_grain_in"]) * .0254 for r in csv.DictReader(f)}


def finish(stack):
    """Grain size of the coating alone. With none set, the stack's own: bare sheet metal with no layers on it, smooth
    paint over layers (user, 2026-12-14: "Own roughness" by default)."""
    if stack.rough is not None:
        return stack.rough
    return finishes()["Smooth paint" if stack.layers else "Bare sheet metal"]


def relief(stack):
    """Grain size that slows the air as much as the pattern on the outside of the stack (Flack, Schultz and Barros 2020, Fig. 8)."""
    if not stack.textured():
        return 0.0
    z = 0.0
    for l in stack.layers:                                       # a random surface is known by its RMS height only
        if l.rough():
            z = np.hypot(0.0 if l.flat else l.carry * z, l.depth)
        elif not l.sheet_ohm:
            z = 0.0 if l.flat else l.carry * z
    from .tile import interfaces
    out = interfaces(stack, 64)[0][-1]
    out = out - out.mean()
    own = float(np.sqrt((out ** 2).mean()))
    skew = float((out ** 3).mean() / own ** 3) if own > 1e-9 else 0.0
    rms = float(own if not z else z)
    if rms < 1e-9:
        return 0.0
    if z or abs(skew) < .05:
        return 2.11 * rms
    return 2.48 * rms * (1 + skew) ** 2.24 if skew > 0 else 2.73 * rms * (2 + max(skew, -1.9)) ** -.45


def grain(stack):
    """Size of the sand grains that slow the air as much as the coating and the pattern together."""
    return float(np.hypot(finish(stack), relief(stack)))


@lru_cache(maxsize=1)
def scale():
    """Everyday examples of roughness, smooth to rough: (example, smallest grain, largest grain in m, whether it is a guess)."""
    with open(data_dir() / "aircraft/roughness_scale.csv", encoding="utf-8-sig", newline="") as f:
        return [(r["example"], float(r["grain_low_um"]) * 1e-6, float(r["grain_high_um"]) * 1e-6, r["status"] == "guess") for r in csv.DictReader(f)]


def like(size):
    """The everyday example nearest to a grain size in m."""
    if size <= 0:
        return "Perfectly smooth"
    return min(scale(), key=lambda s: max(np.log(s[1] / size), np.log(size / s[2]), 0) + 1e-3 * abs(np.log(size / np.sqrt(s[1] * s[2]))))[0]


RA = 6.45                                 # grain size over the average roughness Ra, see docs/DATA_NOTES.md


def grade(size):
    """Industrial roughness grade, N1 (Ra 0.025 micrometres) to N12 (Ra 50), of a grain size in m. Each doubles the one before."""
    ra = size / RA * 1e6
    n = int(np.ceil(np.log2(max(ra, 1e-9) / .025) - .25)) + 1
    return f"N{max(n, 1)}" if n <= 12 else "rougher than N12"


@dataclass(frozen=True)
class Glue:
    name: str
    low: float                            # degrees C it may be used at
    high: float
    energy: float                         # J/m2
    kind: str = ""


@lru_cache(maxsize=1)
def glues():
    with open(data_dir() / "materials/adhesives.csv", encoding="utf-8-sig", newline="") as f:
        return [Glue(r["adhesive"], float(r["from_c"]), float(r["to_c"]), float(r["energy_j_m2"]), r["kind"]) for r in csv.DictReader(f)]


def glue(low, high):
    """The best glue for a range of temperatures: the first in the table that bears it, or the hottest one if none does."""
    return next((g for g in glues() if g.low <= low and high <= g.high), max(glues(), key=lambda g: g.high))


def held_by(stack, low, high):
    """The glue of a stack: its own, the one chosen by name, or the best for the temperatures."""
    if stack.bond:
        return Glue("Own glue", -np.inf, np.inf, stack.bond)
    return next((g for g in glues() if g.name == stack.glue), None) or glue(low, high)


def with_each_glue(m, number, mats, height=0.0, warmer=0.0, place=None):
    """[(glue, its Limits)] for a stack held by each glue of the table in turn."""
    s = m.stacks[number]
    return [(g, limits(replace(m, stacks=[*m.stacks[:number], replace(s, bond=None, glue=g.name), *m.stacks[number + 1:]]), number, mats, height, warmer, place))
            for g in glues()]


def friction(rough, length, mach, air, celsius):
    """Mean friction coefficient of a surface of that length, with the skin at the given temperatures in degrees C."""
    return W.skin(W.reynolds(air, mach, length), mach, rough / length, np.asarray(celsius, float) + ZERO, air.t)


# ---------------------------------------------------------------- heat from the air

@dataclass
class Place:
    """Where a stack sits on the body: distance behind the nose in m, and how squarely it meets the wind (0 to 1)."""
    back: float
    facing: float


def places(m):
    """{stack number: (its hottest place, its average place, share of the area)}. The model is taken to fly nose first.

    Stacks that are only on parts inside a closed shell are left out: no wind reaches them."""
    c, n, a = W.geometry(m.V, m.F)
    if (c * n).sum(1) @ a < 0:
        n = -n
    front, long = m.V[:, 0].max(), max(np.ptp(m.V[:, 0]), 1e-6)
    outer, within = m.opens < 0, enclosed(m)
    out = {}
    for i in np.unique(m.face_stack[~within]):
        on = (m.face_stack == i) & ~within
        on = on & outer if (on & outer).any() else on
        w = a[on] / max(a[on].sum(), 1e-300)
        back, to = np.maximum(front - c[on, 0], .01 * long), np.clip(n[on, 0], 0, 1)
        o, p = np.argsort(back), np.argsort(to)
        near = back[o][np.searchsorted(np.cumsum(w[o]), .05)]
        face = to[p][min(np.searchsorted(np.cumsum(w[p]), .95), len(p) - 1)]
        out[int(i)] = Place(float(near), float(face)), Place(float(back @ w), float(to @ w)), float(a[on].sum() / a.sum())
    return out


def recovered(mach, air, facing=0.0):
    """Temperature in K at which the air stops warming the skin."""
    r = W.RECOVERY + (1 - W.RECOVERY) * max(facing, 0) ** 2
    return air.t * (1 + r * (W.GAMMA - 1) / 2 * mach ** 2)


def transfer(mach, air, place, rough, wall):
    """Heat passed between air and skin, W/m2K, from friction (Reynolds and Colburn). wall in K."""
    v = mach * air.a
    cf = W.skin(air.rho * v * place.back / air.mu, mach, rough / place.back, wall, air.t, local=True)
    return float(.5 * cf * PRANDTL ** (-2 / 3) * air.rho * v * CP)


def settled(mach, air, place, rough, emissivity=None):
    """Temperature in degrees C the skin reaches in long flight, when heat from the air and radiation to the sky balance."""
    top = recovered(mach, air, place.facing)
    if not emissivity:
        return top - ZERO
    lo, hi = min(air.t, top) * .7, top
    for _ in range(50):
        t = (lo + hi) / 2
        gain = transfer(mach, air, place, rough, t) * (top - t) - emissivity * SIGMA * (t ** 4 - air.t ** 4)
        lo, hi = (t, hi) if gain > 0 else (lo, t)
    return (lo + hi) / 2 - ZERO


# ---------------------------------------------------------------- what the wall is made of

@dataclass
class Ply:
    """One bonded layer of the wall. at: its number in the stack, or -1 for the body's own skin."""
    material: object
    thick: float
    at: int


@dataclass
class Failure:
    stack: str
    layer: str
    kind: str
    celsius: float
    speed: float                          # m/s
    mach: float
    height: float
    time: float | None = None             # s of flight, None for steady flight
    detail: str = ""

    def text(self):
        when = "" if self.time is None else " in the cold or heat at the very start," if self.time <= 0 else f" after {self.time:.1f} s of flight,"
        return (f"{self.stack}: {self.layer} {KINDS[self.kind]}{when} at {self.celsius:.0f} °C, {self.speed:.0f} m/s (Mach {self.mach:.2f})"
                + (f". {self.detail}" if self.detail else ""))


def wall(m, stack: Stack, mats):
    """Plies from the inside out, and notes on what is left out."""
    s, out, note = flight.settings(m), [], []
    body = s["skin"] or (stack.base if stack.base not in (PEC, AIR) else None)
    if body in mats:
        out.append(Ply(mats[body], s["skin_thick"] or SKIN_THICK, -1))
    elif stack.base != AIR:
        note.append("Choose what the body's skin is made of. Until then, only the layers are checked, not how they fit the body")
    if stack.special():
        note.append(f"{stack.name}: its layers are not used, so only the body's skin is checked")
        return out, note
    for i, l in enumerate(stack.layers):
        if l.sheet_ohm:
            note.append(f"{stack.name}: the resistive sheet itself is not checked")
        elif l.material in mats and l.thickness > 0 and l.material != PEC:
            out.append(Ply(STILL_AIR if l.material == AIR else mats[l.material], l.thickness, i))
    return out, note


def lacking(plies, stack):
    """{material: [what its tables lack]}, for everything that makes a check impossible."""
    out = {}
    solid = [p for p in plies if p.material.name != AIR]
    for p in solid:
        has = p.material.thermal
        if p.at < 0:                                             # the aircraft itself is taken to hold. Only its growth matters
            if "expansion" not in has:
                out[p.material.name] = [NAMES["expansion"]]
            continue
        lack = [] if any(k in has for k in ("limit", "soften", "melt")) else ["limit"]
        if len(solid) > 1:
            lack += [k for k in ("expansion", "modulus") if k not in has]
            lack += [] if any(k in has for k in ("yield", "strength", "elongation")) else ["strength"]
        if lack:
            out[p.material.name] = [NAMES[k] for k in lack]
    return out


# ---------------------------------------------------------------- growth, stress and failure

def growth(plies, T):
    """(growth of the whole wall in the plane, share; stress of each ply in Pa or None). T: temperature of each ply, or (ply, slice)."""
    T = np.asarray(T, float).reshape(len(plies), -1)
    top = bottom = 0.0
    free, stiff = [], []
    for p, t in zip(plies, T):
        x = p.material
        a = None if "expansion" not in x.thermal else np.array([x.hot("expansion", v) * 1e-6 * (v - ROOM) for v in t])
        E = None if "modulus" not in x.thermal else np.array([x.hot("modulus", v) * 1e9 / (1 - (x.hot("poisson", v) or .3)) for v in t])
        free.append(a)
        stiff.append(E)
        if a is not None and E is not None:
            top += (E * a).mean() * p.thick
            bottom += E.mean() * p.thick
    led = plies[0].at == -1 and free[0] is not None              # a body whose stiffness is not known decides the growth alone
    e0 = float(free[0].mean()) if led and stiff[0] is None else top / bottom if bottom else float(free[0].mean()) if led else 0.0
    stress = [None if a is None or E is None else E * (e0 - a) for a, E in zip(free, stiff)]
    strain = [None if a is None else e0 - a for a in free]
    return float(e0), stress, strain


def failures(plies, stack, T, held=None):
    """[(ply, kind, temperature, detail)] for the layers of a wall at these temperatures. held: the glue, that of the stack by default.

    The body's own skin is never reported: the aircraft is taken to be built for its speed.
    """
    T = np.asarray(T, float).reshape(len(plies), -1)
    e0, stress, strain = growth(plies, T)
    out, energy = [], 0.0
    for i, (p, t, s, e) in enumerate(zip(plies, T, stress, strain)):
        x, hot = p.material, float(t.max())
        if x.name == AIR or p.at < 0:
            continue
        for kind in ("melt", "soften", "limit"):                  # the worst of the three says enough
            top = x.hot(kind) if kind in x.thermal else None
            if top is not None and hot > top:
                out.append((i, kind, hot, f"It holds to {top:.0f} °C"))
                break
        if len(plies) < 2:
            continue
        if s is not None:
            j = int(np.abs(s).argmax())
            lim = x.hot("yield", t[j]) if "yield" in x.thermal else None
            if lim and abs(s[j]) > lim * 1e6:
                out.append((i, "yield", float(t[j]), f"Uneven growth loads it with {abs(s[j]) / 1e6:.3g} MPa, and it yields at {lim:.3g} MPa"))
            j = int(s.argmax())
            lim = x.hot("strength", t[j]) if "strength" in x.thermal else None
            if lim and s[j] > lim * 1e6:
                out.append((i, "fracture", float(t[j]), f"Uneven growth pulls on it with {s[j] / 1e6:.3g} MPa, and it breaks at {lim:.3g} MPa"))
            E = np.array([x.hot("modulus", v) * 1e9 / (1 - (x.hot("poisson", v) or .3)) for v in t])
            energy += float((s ** 2 / E).mean() * p.thick)
        if e is not None and "elongation" in x.thermal and (s is None or "strength" not in x.thermal):
            j = int(e.argmax())
            lim = x.hot("elongation", t[j])
            if e[j] * 100 > lim:
                out.append((i, "fracture", float(t[j]), f"Uneven growth stretches it by {e[j] * 100:.2g}%, and it breaks at {lim:.2g}%"))
    i = next((k for k, p in enumerate(plies) if p.at >= 0), None)
    if i is None:
        return out
    warm = float(T[i].max())
    cold = float(T[i].min())
    held = held or held_by(stack, min(ROOM, cold), max(ROOM, warm))
    if warm > held.high:
        out.append((i, "glue", warm, f"{held.name} holds to {held.high:.0f} °C" + (", the hottest of the glues known here" if held.high == max(g.high for g in glues()) else "")))
    if cold < held.low:
        out.append((i, "cold", cold, f"{held.name} is rated down to {held.low:.0f} °C"))
    if energy > held.energy:
        out.append((i, "peel", warm, f"The layers store {energy:.3g} J/m² of stress, and the glue holds {held.energy:.4g} J/m²"))
    return out


def short(plies, T):
    """Sentences on materials warmer than their tables reach."""
    out = []
    for p, t in zip(plies, np.asarray(T, float).reshape(len(plies), -1)):
        x = p.material
        for k in ("expansion", "modulus") if p.at < 0 else ("expansion", "modulus", "yield", "strength"):
            if k in x.thermal and len(x.thermal[k]) and x.thermal[k][-1][0] is not None and not x.known_to(k, t.max()):
                out.append(f"{x.name}: values of {NAMES.get(k, 'yield strength')} stop at {x.thermal[k][-1][0]:.0f} °C, and it reaches {t.max():.0f} °C")
    return out


# ---------------------------------------------------------------- steady flight: the highest speed a wall bears

@dataclass
class Limits:
    """What steady flight at one height does to a stack."""
    mach: np.ndarray
    celsius: np.ndarray                   # hottest place
    ranges: list                          # [(from Mach, to Mach)] without a failure
    first: list                           # failures just outside those ranges
    lacking: dict
    notes: list
    speed_of_sound: float

    def checked(self):
        return not self.lacking and not self.notes


def _outer(plies, i=-1):
    return plies[i].material.hot("emissivity") if plies else None


def limits(m, number, mats, height=0.0, warmer=0.0, place=None, top=TOP_MACH):
    """Speeds at which a stack of the model lasts in long, steady flight at one height, the whole wall at one temperature."""
    stack, air = m.stacks[number], W.atmosphere(height, warmer)
    plies, notes = wall(m, stack, mats)
    place = place or places(m)[number][0]
    shine = _outer(plies)

    def look(x):
        t = settled(x, air, place, grain(stack), shine)
        return t, failures(plies, stack, np.full(len(plies), t)) if plies else []
    grid = np.linspace(0, top, 81)
    grid[0] = .01
    seen = [look(x) for x in grid]
    bad = np.array([bool(f) for _, f in seen])
    ranges, first = [], []

    def edge(a, b):
        """The speed between a, which holds, and b, which does not."""
        for _ in range(18):
            c = (a + b) / 2
            a, b = (a, c) if look(c)[1] else (c, b)
        t, f = look(b)
        first.extend(Failure(stack.name, name(plies[i], stack), k, c, b * air.a, b, height, None, d) for i, k, c, d in f)
        return a
    i = 0
    while i < len(grid):
        if bad[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(grid) and not bad[j + 1]:
            j += 1
        ranges.append((float(edge(grid[i], grid[i - 1])) if i else 0.0, float(edge(grid[j], grid[j + 1])) if j + 1 < len(grid) else float(top)))
        i = j + 1
    if not ranges and plies:
        t, f = seen[0]
        first = [Failure(stack.name, name(plies[i], stack), k, c, grid[0] * air.a, grid[0], height, None, d) for i, k, c, d in f]
    upto = ranges[-1][1] if ranges else top
    for s in short(plies, np.full(len(plies), settled(upto, air, place, grain(stack), shine))) if plies else []:
        notes.append(s)
    return Limits(grid, np.array([t for t, _ in seen]), ranges, first, lacking(plies, stack), notes, air.a)


def name(ply, stack):
    return f"the body's skin ({ply.material.name})" if ply.at < 0 else f"layer {ply.at + 1} ({ply.material.name})"


def verdict(x: Limits, speed=lambda v: f"{v:.0f} m/s"):
    """(one sentence, True if it holds everywhere, False if it does not, None if that could not be fully checked)."""
    say = lambda a: f"Mach {a:.2f} ({speed(a * x.speed_of_sound)})"
    if x.ranges == [(0.0, float(x.mach[-1]))]:
        if x.checked():
            return f"Holds at every speed tried, up to {say(x.mach[-1])}", True
        return f"Nothing found to fail up to {say(x.mach[-1])}, but it could not be fully checked", None
    if not x.ranges:
        return "Fails at every speed at this height", False
    a, b = x.ranges[-1]
    text = f"Holds up to {say(b)}" if a == 0 else f"Holds from {say(a)} to {say(b)}"
    return text + ("" if x.checked() else ", as far as it could be checked"), False


# ---------------------------------------------------------------- a flight: heat soaking in

@dataclass
class Soak:
    """Temperatures of one stack along a flight."""
    t: np.ndarray
    hottest: np.ndarray                   # (time, ply), at the hottest place
    mean: np.ndarray                      # (time, ply), at the average place
    plies: list
    growth: np.ndarray                    # of the wall in its plane, at the average place
    failures: list
    notes: list
    share: float                          # of the body's area


def _soak(plies, t, machs, airs, place, rough):
    """(time, ply, slice) temperatures. The wall starts as warm as the air, and nothing warms it from behind."""
    from scipy.linalg import solve_banded
    lack = [p.material.name for p in plies if not p.material.has_heat()]
    shine = _outer(plies)
    if lack:                                                      # no way to know how slowly it warms, so the final temperature is taken at once
        x = np.array([settled(a, b, place, rough, shine) for a, b in zip(machs, airs)])
        return np.broadcast_to(x[:, None, None], (len(t), len(plies), SLICES)).copy(), lack
    d = np.repeat([p.thick / SLICES for p in plies], SLICES)
    T = np.full(len(d), airs[0].t - ZERO)
    out = [T]
    # steps fine enough for the heat going in at the start, at least one per output
    for i in range(1, len(t)):
        n = max(1, int(np.ceil((t[i] - t[i - 1]) / max(t[-1] / 600, 1e-3))))
        dt = (t[i] - t[i - 1]) / n
        mach, air = (machs[i] + machs[i - 1]) / 2, airs[i]
        k = np.repeat([[p.material.hot("heat_k", v) for v in T.reshape(len(plies), -1).mean(1)][j] for j, p in enumerate(plies)], SLICES)
        c = np.concatenate([np.full(SLICES, p.material.density * p.material.hot("heat_c", v)) for p, v in zip(plies, T.reshape(len(plies), -1).mean(1))]) * d
        g = 1 / (d[:-1] / 2 / k[:-1] + d[1:] / 2 / k[1:])
        for _ in range(n):
            face = T[-1] + ZERO
            h = transfer(mach, air, place, rough, face)
            hr = (shine or 0) * SIGMA * (face ** 2 + air.t ** 2) * (face + air.t)
            res = d[-1] / 2 / k[-1]
            U = 1 / (1 / max(h + hr, 1e-9) + res)
            to = (h * recovered(mach, air, place.facing) + hr * air.t) / max(h + hr, 1e-9) - ZERO
            A = np.zeros((3, len(d)))
            A[1] = c / dt
            A[1, :-1] += g
            A[1, 1:] += g
            A[1, -1] += U
            A[0, 1:], A[2, :-1] = -g, -g
            b = c / dt * T
            b[-1] += U * to
            T = solve_banded((1, 1), A, b)
        out.append(T)
    return np.array(out).reshape(len(t), len(plies), SLICES), []


def along(m, mats, t, speed, height, warmer=0.0, points=240):
    """{stack number: Soak} for a flight given as speeds and heights at times t. Nothing for a model that does not move through air."""
    t, speed, height = (np.asarray(x, float) for x in (t, speed, height))
    if len(t) < points and t[-1] > t[0]:
        fine = np.unique(np.r_[np.linspace(t[0], t[-1], points), t])
        speed, height = np.interp(fine, t, speed), np.interp(fine, t, height)
    else:
        fine = t
    high = np.clip(height, -400, 32000)
    airs = [W.atmosphere(h, warmer) for h in high]
    machs = np.array([v / a.a for v, a in zip(speed, airs)])
    out = {}
    for i, (hot, mean, share) in places(m).items():
        stack = m.stacks[i]
        plies, notes = wall(m, stack, mats)
        if not plies:
            out[i] = Soak(t, np.zeros((len(t), 0)), np.zeros((len(t), 0)), [], np.zeros(len(t)), [], notes, share)
            continue
        A, lack = _soak(plies, fine, machs, airs, hot, grain(stack))
        B, _ = _soak(plies, fine, machs, airs, mean, grain(stack))
        if lack:
            notes.append(f"{stack.name}: heat data is missing for {', '.join(sorted(set(lack)))}, so the wall is taken to warm at once")
        miss = lacking(plies, stack)
        if miss:
            notes.append(f"{stack.name}: not fully checked. Missing: " + "; ".join(f"{a}: {', '.join(b)}" for a, b in miss.items()))
        k = next((k for k, p in enumerate(plies) if p.at >= 0), None)
        held = None if k is None else held_by(stack, min(ROOM, float(A[:, k].min())), max(ROOM, float(A[:, k].max())))      # one glue for the whole flight
        fail, seen = [], set()
        for j in range(len(fine)):
            for p, kind, c, why in failures(plies, stack, A[j], held):
                if (p, kind) not in seen:
                    seen.add((p, kind))
                    fail.append(Failure(stack.name, name(plies[p], stack), kind, c, float(speed[j]), float(machs[j]), float(height[j]), float(fine[j]), why))
        notes += [f"{stack.name}: {s}" for s in short(plies, A.max(0))]
        keep = np.searchsorted(fine, t)
        e = np.array([growth(plies, B[j])[0] if plies[0].at == -1 else 0.0 for j in keep])
        out[i] = Soak(t, A[keep].max(2), B[keep].mean(2), plies, e, fail, notes, share)
    return out


def path_speed(item, t):
    """Speed through still air at times t, m/s."""
    t = np.asarray(t, float)
    v = (item.position(t + .01) - item.position(np.maximum(t - .01, 0))) / (t + .01 - np.maximum(t - .01, 0))[:, None]
    return np.linalg.norm(v, axis=1)


def flies(item):
    """Whether an object moves from place to place, and so is warmed by the air."""
    return item.kind == "object" and item.path["kind"] != "still"


# ---------------------------------------------------------------- the echo of a warm model

def _warm_material(x, celsius):
    c, e = (x.hot(k, celsius) if k in x.thermal else None for k in ("conductivity_ratio", "permittivity_ratio"))
    if c is None and e is None:
        return x
    e = e or 1.0
    return replace(x, name=f"{x.name} at {celsius:.0f} °C", points=[(p[0], p[1] * e, *p[2:]) for p in x.points],
                   fits=[(f[0] * e, f[1], f[2] * (c or 1.0), *f[3:]) for f in x.fits])


def warm_model(m, soaks, at, mats):
    """(the model as it is at one moment, the materials it needs). at: index into the times of the flight."""
    total = sum(s.share for s in soaks.values())
    e = sum(float(s.growth[at]) * s.share for s in soaks.values()) / max(total, 1e-9)
    stacks, more = list(m.stacks), {}
    for i, s in soaks.items():
        st, ls = stacks[i], list(stacks[i].layers)
        e0 = float(s.growth[at]) if s.plies and s.plies[0].at == -1 else None
        for p, t in zip(s.plies, s.mean[at]):
            if p.at < 0 or p.material.name == AIR:
                continue
            x, l = p.material, ls[p.at]
            new = _warm_material(x, t)
            more[new.name] = new
            if "expansion" in x.thermal:
                flat = x.hot("expansion", t) * 1e-6 * (t - ROOM)
                up = x.hot("expansion_through", t) * 1e-6 * (t - ROOM) if "expansion_through" in x.thermal else flat
                v = x.hot("poisson", t) or .3
                k = 1 + up + (2 * v / (1 - v) * (flat - e0) if e0 is not None else 0.0)
                l = replace(l, thickness=l.thickness * k, depth=l.depth * k, sculpt=None if l.sculpt is None else l.sculpt * k)
            ls[p.at] = replace(l, material=new.name)
        stacks[i] = replace(st, layers=ls, tile=None if st.tile is None else st.tile * (1 + (e0 or 0.0)))
    k = 1 + e
    if abs(e) > 1e-9:
        m = larger(m, k)
    return replace(m, stacks=stacks), {**mats, **more}


def larger(m, k):
    """The model grown evenly. Unlike openings.scaled, nothing is cut again, so every face keeps its number."""
    bare = None if m.bare is None else replace(m.bare, V=m.bare.V * k)
    fs = [{**f, "at": [x * k for x in f["at"]], "points": [[x * k, y * k] for x, y in f["points"]],
           **{n: f[n] * k for n in ("wide", "high", "rim", "depth", "inset")}} for f in m.features]
    return replace(m, V=m.V * k, bare=bare, features=fs, first=m.first)


def groups(m, soaks, wavelength):
    """(number of the group of each time, a time that stands for each group), or None where the model hardly warms."""
    use = [s for s in soaks.values() if s.plies]
    if not use or max(np.abs(s.mean - ROOM).max() for s in use) < SMALL:
        return None
    heat = sum(s.mean.mean(1) * s.share for s in use) / sum(s.share for s in use)
    size = sum(s.growth * s.share for s in use) / sum(s.share for s in use) * m.size()
    n = int(np.clip(max(np.ceil(np.ptp(heat) / 25), np.ceil(np.ptp(size) / (wavelength / 8))), 1, GROUPS))
    mark = heat / max(np.ptp(heat), 1e-9) if np.ptp(heat) > 1e-9 else np.zeros(len(heat))
    g = np.clip(((mark - mark.min()) * n).astype(int), 0, n - 1)
    at, g = np.unique(g, return_inverse=True)
    mid = [int(np.flatnonzero(g == i)[np.abs(heat[g == i] - np.median(heat[g == i])).argmin()]) for i in range(len(at))]
    return g, mid


# ---------------------------------------------------------------- the wind tunnel's use of it

def key(m):
    """Whatever of the layers changes the friction: finish, pattern, and what decides the skin's temperature."""
    return [[s.rough, round(float(relief(s)), 9), s.base, [(l.material, l.thickness) for l in s.layers if not l.sheet_ohm][-1:]] for s in m.stacks]


def friction_table(m, body, mats, mach, air):
    """For each stack the air touches: name, finish, the friction coefficient against skin temperature up to where the outermost
    material stops being solid, and the temperature it has here."""
    base = ducts.body(m)[0]                 # the surface the Wind Tunnel uses, mouths drawn on
    out = []
    for i in np.unique(base.face_stack):
        s = m.stacks[i]
        plies, _ = wall(m, s, mats)
        x = plies[-1].material if plies else None
        tops = [x.hot(k) for k in ("limit", "soften", "melt") if x is not None and k in x.thermal]
        on = base.face_stack[np.clip(body.src, 0, len(base.face_stack) - 1)] == i
        now = float(body.wall[on].mean() - ZERO) if on.any() else recovered(mach, air) - ZERO
        t = np.linspace(air.t - ZERO, min(tops) if tops and min(tops) > air.t - ZERO + 10 else max(now, 100.0) + 100, 40)
        out.append(dict(name=s.name, material=x.name if x else None, grain=float(grain(s)), solid_to=float(min(tops)) if tops else None, now=now,
                        celsius=t, cf=friction(grain(s), body.chord, mach, air, t), cf_now=float(friction(grain(s), body.chord, mach, air, now))))
    return out

def dress(body, m, mats, mach, air):
    """Give a wind-tunnel body the finish and the settled temperature of each stack it is covered with."""
    base = ducts.body(m)[0]                 # the surface the Wind Tunnel uses, mouths drawn on
    where, grains, walls = places(base), {}, {}
    for i, (_, mean, _) in where.items():
        grains[i] = grain(m.stacks[i])
        walls[i] = settled(max(mach, .01), air, mean, grains[i], _outer(wall(m, m.stacks[i], mats)[0])) + ZERO
    own = base.face_stack[np.clip(body.src, 0, len(base.face_stack) - 1)]
    body.rough = np.array([grains[int(i)] for i in own])
    body.wall = np.array([walls[int(i)] for i in own])
    body.air_t = air.t
    return body


def problems(item, m, mats, duration, samples=181):
    """(failures sorted by time, notes) along an object's path."""
    if not flies(item):
        return [], []
    t = np.linspace(0, max(duration, 1e-3), samples)
    X = item.position(t)
    s = along(m, mats, t, path_speed(item, t), X[:, 2], flight.settings(m)["warmer"])
    return sorted((f for x in s.values() for f in x.failures), key=lambda f: f.time), list(dict.fromkeys(n for x in s.values() for n in x.notes))
