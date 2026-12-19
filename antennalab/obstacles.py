"""Fences, walls, buildings, power lines, towers and tanks on the map: what they take from a path, what their metal does to an
antenna close by, and the dangers of standing near them.

A thing is a plain dict: kind (key of KINDS), name, points [[x, y], ...] in map metres, height (m), width (m, of things with one
point), wall (name of a wall type, None for metal that nothing passes), source. Sizes in KINDS are typical starting values
chosen by this program, not measurements: measure your own.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from functools import lru_cache

import numpy as np

from . import shielding
from .const import C0
from .shielding import WallType

FT = .3048
MOST_DB = 60.0                               # past this, other ways round always carry more
WALLS = [
    WallType("Chain-link fence", [["mesh", "Stainless steel 304", .00185, .05]]),
    WallType("Steel bars, 100 mm apart", [["mesh", "Stainless steel 304", .008, .1]]),
    WallType("Barbed wire, 300 mm apart", [["mesh", "Stainless steel 304", .00125, .3]]),
    WallType("Cinder block, 200 mm, hollow", [["layer", "Concrete (ITU)", .035], ["layer", "Air", .13], ["layer", "Concrete (ITU)", .035]]),
    WallType("Cinder block with rebar", [["layer", "Concrete (ITU)", .035], ["mesh", "Stainless steel 304", .006, .4], ["layer", "Concrete (ITU)", .13], ["layer", "Concrete (ITU)", .035]]),
    WallType("Wood fence, 20 mm", [["layer", "Wood (ITU)", .02]]),
    WallType("Wood siding on studs, insulated", [["layer", "Wood (ITU)", .012], ["layer", "Wood (ITU)", .012], ["layer", "Air", .14], ["layer", "Plasterboard (ITU)", .0125]]),
    WallType("Brick veneer on studs", [["layer", "Brick (ITU)", .09], ["layer", "Air", .025], ["layer", "Wood (ITU)", .012], ["layer", "Air", .14], ["layer", "Plasterboard (ITU)", .0125]]),
    WallType("Metal siding on studs", [["layer", "Aluminium", 5e-4], ["layer", "Air", .14], ["layer", "Plasterboard (ITU)", .0125]]),
    WallType("Stucco on wire lath", [["layer", "Concrete (ITU)", .022], ["mesh", "Stainless steel 304", .0006, .0375], ["layer", "Wood (ITU)", .012], ["layer", "Air", .14], ["layer", "Plasterboard (ITU)", .0125]]),
    WallType("Wood floor on joists", [["layer", "Wood (ITU)", .02], ["layer", "Air", .24], ["layer", "Plasterboard (ITU)", .0125]]),
    WallType("Ceiling, plasterboard", [["layer", "Plasterboard (ITU)", .0125]]),
    WallType("Concrete slab, 100 mm", [["layer", "Concrete (ITU)", .1]]),
    WallType("Roof, shingles on wood", [["layer", "Wood (ITU)", .012], ["layer", "Wood (ITU)", .006]]),
    WallType("Roof, clay tiles on wood", [["layer", "Brick (ITU)", .013], ["layer", "Air", .03], ["layer", "Wood (ITU)", .012]]),
    WallType("Roof, concrete tiles on wood", [["layer", "Concrete (ITU)", .013], ["layer", "Air", .03], ["layer", "Wood (ITU)", .012]]),
    WallType("Roof, sheet metal", [["layer", "Aluminium", 5e-4], ["layer", "Wood (ITU)", .012]]),
]

# kind: (words, "line" drawn by dragging or "spot" put down with one click, height, width, wall, metal the solver can use)
KINDS = {
    "chainlink": ("Chain-link fence", "line", 6 * FT, 0, "Chain-link fence", "posts"),
    "bars": ("Steel bar fence", "line", 6 * FT, 0, "Steel bars, 100 mm apart", "posts"),
    "barbed": ("Barbed wire fence", "line", 4.5 * FT, 0, "Barbed wire, 300 mm apart", "posts"),
    "block": ("Cinder block wall", "line", 6 * FT, 0, "Cinder block, 200 mm, hollow", ""),
    "rebar": ("Cinder block wall with rebar", "line", 6 * FT, 0, "Cinder block with rebar", "posts"),
    "wood": ("Wood fence", "line", 6 * FT, 0, "Wood fence, 20 mm", ""),
    "brick": ("Brick wall", "line", 6 * FT, 0, "Brick, 110 mm", ""),
    "concrete": ("Reinforced concrete wall", "line", 8 * FT, 0, "Reinforced concrete, 200 mm", ""),
    "siding": ("Metal wall or siding", "line", 10 * FT, 0, None, "rails"),
    "powerline": ("Power line, street", "line", 9.0, 0, "", "line"),
    "highvoltage": ("Power line, high voltage", "line", 25.0, 0, "", "line"),
    "house": ("House", "spot", 6.0, 10.0, "Wood siding on studs, insulated", ""),
    "metalshed": ("Metal building", "spot", 5.0, 12.0, None, "box"),
    "watertower": ("Water tower", "spot", 40.0, 12.0, None, "box"),
    "tank": ("Metal tank or silo", "spot", 12.0, 8.0, None, "box"),
    "tower": ("Lattice tower or mast", "spot", 30.0, 1.0, None, "pole"),
    "pylon": ("Power pylon", "spot", 30.0, 6.0, None, "pole"),
    "pole": ("Utility pole, wood", "spot", 10.0, .3, "Wood panel, 20 mm", ""),
    "lamp": ("Metal light pole or flagpole", "spot", 9.0, .15, None, "pole"),
    "building": ("Building outline", "area", 6.0, 0, "Wood siding on studs, insulated", ""),
}
LIVE = {"powerline": 3.0, "highvoltage": 6.0, "pylon": 6.0}     # m to keep clear of, for anything that could ever touch: at least the 10 ft US work rules ask for low lines


def make(kind, points, **kw):
    t, _, h, w, wall, _ = KINDS[kind]
    return {**dict(kind=kind, name=t, points=[[float(a), float(b)] for a, b in points], height=h, width=w, wall=wall, source="drawn"), **kw}


def walls():
    return shielding.PRESETS + WALLS


@lru_cache(maxsize=2048)
def wall_loss(name, f):
    """(dB lost square on, note or "") of a wall type by name. None: solid metal. "": nothing there, such as thin wires overhead."""
    if name is None:
        return MOST_DB, ""
    if name == "":
        return 0.0, ""
    k = next((w for w in walls() if w.name == name), None)
    if k is None:
        raise ValueError(f'There is no wall type called "{name}"')
    layers, note = [], ""
    for x in k.layers:
        if x[0] == "mesh" and x[3] > .4 * C0 / f:
            note = f"{name}: its wires stand too far apart to act as a screen at this frequency, so they are left out"
            continue
        layers.append(x)
    return (min(shielding.budget(WallType(name, layers), f)[0]["loss_db"], MOST_DB) if layers else 0.0), note


def _edge(v):
    """Knife-edge loss in dB, ITU-R P.526 eq. 31."""
    v = np.asarray(v, float)
    return np.where(v > -.78, 6.9 + 20 * np.log10(np.sqrt((v - .1) ** 2 + 1) + v - .1), 0.0)


def ray(things, site, o, angle, d, za, zb, f):
    """dB each thing takes from paths that leave o = (x, y) at `angle` and end at the distances d (n,). za: height of the near
    antenna above sea level; zb (n,): of the far ends. The wave goes through, over the top and round both ends, whose powers are
    added. Returns (n,)."""
    d, zb = np.atleast_1d(np.asarray(d, float)), np.broadcast_to(np.asarray(zb, float), np.shape(np.atleast_1d(d)))
    out = np.zeros(len(d))
    if not things:
        return out
    lam, u = C0 / f, np.array([np.cos(angle), np.sin(angle)])
    n = np.array([-u[1], u[0]])
    for t in things:
        P = np.asarray(t["points"], float).reshape(-1, 2) - np.asarray(o, float)
        if len(P) == 1:
            w = max(t["width"], .05) / 2
            P = np.array([P[0] - n * w, P[0] + n * w])
        elif t["kind"] == "building" and (P[0] != P[-1]).any():
            P = np.r_[P, P[:1]]
        s, q = P @ u, P @ n
        i = np.flatnonzero(q[:-1] * q[1:] < 0)
        if not len(i):
            continue
        at = s[i] - q[i] * (s[i + 1] - s[i]) / (q[i + 1] - q[i])
        L = wall_loss(t["wall"], f)[0]
        left, right = q.max(), -q.min()
        for a in at[at > .05]:
            m = d > a + .05
            if not m.any() or not L:
                continue
            D, b = d[m], d[m] - a
            k = np.sqrt(2 * D / (lam * a * b))
            top = float(site.height(*(np.asarray(o) + u * a))) + t["height"] - (za + (zb[m] - za) * a / D)
            p = 10 ** (-L / 10) + sum(10 ** (-_edge(h * k) / 10) for h in (top, left, right))
            out[m] -= 10 * np.log10(np.minimum(p, 1.0))
    return np.minimum(out, MOST_DB)


# ------------------------------------------------------------ close to the antenna

def gap(t, x, y):
    """Distance on the ground from a place to a thing."""
    P = np.asarray(t["points"], float).reshape(-1, 2)
    if len(P) == 1:
        return max(float(np.hypot(*(P[0] - (x, y)))) - t["width"] / 2, 0.0)
    if t["kind"] == "building":
        P = np.r_[P, P[:1]]
    a, v = P[:-1], P[1:] - P[:-1]
    s = np.clip((((x, y) - a) * v).sum(1) / np.maximum((v * v).sum(1), 1e-12), 0, 1)
    return float(np.linalg.norm(a + s[:, None] * v - (x, y), axis=1).min())


def cautions(things, x, y, height, reach, f):
    """What to know about things near an antenna at (x, y), `height` up, that reaches `reach` metres sideways."""
    out, lam = [], C0 / f
    for t in sorted(things, key=lambda t: gap(t, x, y)):
        d = gap(t, x, y)
        need = LIVE.get(t["kind"])
        if need:
            fall = height + reach + need
            if d < fall:
                out.append(f"DANGER: {t['name']} is {d:.0f} m away. The mast and antenna could fall or swing onto it: keep at least {fall:.0f} m (their full length plus {need:g} m), and never work near it")
        if KINDS[t["kind"]][5] and d < lam:
            out.append(f"{t['name']}: metal {d:.1f} m away, closer than one wave ({lam:.3g} m). It can bend the pattern and shift the tuning: solve it with the antenna to see how much")
    return out


def wires(t, foot=0.0, f=None):
    """Its metal as straight wires [(a, b, radius)] for the wire solver, relative to the map; foot: height of the lowest ends.
    Posts and rails stand for a fence, the cables for a line, the outline for a box. Filled metal becomes a coarse frame."""
    how, P, h = KINDS[t["kind"]][5], np.asarray(t["points"], float).reshape(-1, 2), t["height"]
    out = []
    if how in ("posts", "rails"):
        for a, b in zip(P[:-1], P[1:]):
            L = np.linalg.norm(b - a)
            n = int(np.clip(round(L / 3.05), 1, 12))                          # posts about 10 ft apart
            q = [a + (b - a) * k / n for k in range(n + 1)]
            for k, p in enumerate(q):
                out.append(((*p, foot), (*p, h), .03))
                if k:
                    out.append(((*q[k - 1], h), (*p, h), .02))
                    if how == "rails":
                        out.append(((*q[k - 1], foot), (*p, foot), .02))
    elif how == "line":
        for a, b in zip(P[:-1], P[1:]):
            out.append(((*a, h), (*b, h), .006))
    elif how == "pole":
        out.append(((*P[0], foot), (*P[0], h), max(t["width"] / 2 * .5, .03)))
    elif how == "box":
        w = t["width"] / 2
        c = [P[0] + np.array(s) * w for s in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        for k in range(4):
            a, b = c[k], c[(k + 1) % 4]
            out += [((*a, foot), (*a, h), .05), ((*a, h), (*b, h), .05), ((*a, foot), (*b, foot), .05)]
    return [(tuple(map(float, a)), tuple(map(float, b)), r) for a, b, r in out]


def beside(design, things, x, y, height, turn=0.0, reach=None):
    """(Model of the antenna with the metal round it, names of what was put in). The antenna stands at (x, y) on the map, `height`
    above the ground. Only metal within `reach` (1.5 waves unless given, at most 60 m) counts."""
    from .antennas import Wire
    lam = C0 / design.freq
    reach = reach or min(1.5 * lam, 60.0)
    m, used = design.model(), []
    free = design.ground == "free"
    own = 0.0 if not free else height
    a = np.radians(-turn)
    R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    lo, hi = m.extent()
    for t in things:
        if not KINDS[t["kind"]][5] or gap(t, x, y) > reach:
            continue
        add = []
        for p, q, r in wires(t, .01 * lam if not free else 0.0):
            p, q = np.array(p), np.array(q)
            for k in (p, q):
                k[:2] = R @ (k[:2] - (x, y))
                k[2] -= own
            L = np.linalg.norm(q - p)
            far = 3 * reach                                                   # a line that runs for miles is cut a few reaches away
            if L > 2 * far:
                s = np.clip(-(p @ (q - p)) / L ** 2, 0, 1)
                c = p + (q - p) * s
                w = (q - p) / L
                p, q = c - w * min(far, s * L), c + w * min(far, (1 - s) * L)
                L = np.linalg.norm(q - p)
            n = max(1, int(np.ceil(L / lam * 12)))
            add.append(Wire(tuple(p.tolist()), tuple(q.tolist()), min(r, L / n / 2.5), t["name"], "Stainless steel 304", n))
        for w in add:
            mid = (np.array(w.a) + w.b) / 2
            if (mid > lo - 2 * w.r).all() and (mid < hi + 2 * w.r).all() and np.linalg.norm(hi - lo) > 0 and w.length() < np.linalg.norm(hi - lo):
                raise ValueError(f"{t['name']} stands inside the antenna: move one of them")
        m.wires += add
        used.append(t["name"])
    return m, used


# ------------------------------------------------------------ from OpenStreetMap

CREDIT = "Structures (c) OpenStreetMap contributors, ODbL 1.0"


def query(s, w, n, e):
    b = f"({s:.6f},{w:.6f},{n:.6f},{e:.6f})"
    return ("[out:json][timeout:60];("
            f"way[power~'^(line|minor_line)$']{b};node[power~'^(tower|pole)$']{b};"
            f"nwr[man_made~'^(water_tower|tower|mast|communications_tower|silo|storage_tank|chimney|flagpole)$']{b};"
            f"way[barrier~'^(fence|wall|city_wall|guard_rail)$']{b};way[building]{b};"
            ");out geom;")


def _metres(text):
    try:
        t = str(text).lower().replace("m", "").strip()
        return float(t) if "'" not in t and "ft" not in t else float(t.replace("ft", "").split("'")[0]) * FT
    except ValueError:
        return None


def read_osm(d, site):
    """Things from an Overpass answer. Heights come from the map where someone wrote them, else from KINDS."""
    out = []

    def xy(q):
        x, y = site.xy(np.array([p["lat"] for p in q], float), np.array([p["lon"] for p in q], float))
        return np.round(np.c_[x, y], 2).tolist()
    fence = {"chain_link": "chainlink", "wire": "barbed", "barbed_wire": "barbed", "metal": "bars", "metal_bars": "bars", "railing": "bars", "wood": "wood", "wood_fence": "wood"}
    wall = {"brick": "Brick veneer on studs", "concrete": "Reinforced concrete, 200 mm", "metal": "Metal siding on studs", "glass": "Double glazing", "cement_block": "Cinder block, 200 mm, hollow"}
    for e in d.get("elements", []):
        g = e.get("tags", {})
        pts = xy([e]) if e["type"] == "node" else xy(e["geometry"]) if e.get("geometry") else xy([dict(lat=(e["bounds"]["minlat"] + e["bounds"]["maxlat"]) / 2, lon=(e["bounds"]["minlon"] + e["bounds"]["maxlon"]) / 2)]) if e.get("bounds") else None
        if not pts:
            continue
        mm, power, kw = g.get("man_made"), g.get("power"), {}
        if power in ("line", "minor_line"):
            kind = "highvoltage" if power == "line" else "powerline"
        elif power:
            kind = "pylon" if power == "tower" else "pole"
        elif mm:
            kind = {"water_tower": "watertower", "silo": "tank", "storage_tank": "tank", "chimney": "tank", "flagpole": "lamp"}.get(mm, "tower")
        elif g.get("barrier") in ("wall", "city_wall"):
            kind = "brick" if "brick" in g.get("wall", "") + g.get("material", "") else "block"
        elif g.get("barrier"):
            kind = fence.get(g.get("fence_type", ""), "bars" if g["barrier"] == "guard_rail" else "chainlink")
        else:
            kind = "building"
            n = _metres(g.get("building:levels"))
            if n:
                kw["height"] = 3.0 * n + 1.0
            kw["wall"] = wall.get(g.get("building:material"), None if g.get("building") in ("industrial", "warehouse", "hangar") and "building:material" not in g else KINDS[kind][4])
        if KINDS[kind][1] == "spot" and len(pts) > 1:
            q = np.array(pts)
            kw["width"] = float(max(np.ptp(q, axis=0).max(), 1.0))
            pts = [((q.min(0) + q.max(0)) / 2).tolist()]
        h = _metres(g.get("height"))
        if h:
            kw["height"] = h
        if KINDS[kind][1] != "spot" and len(pts) < 2:
            continue
        out.append(make(kind, pts, source="osm", known=bool(h or "building:levels" in g), **({"name": g["name"]} if g.get("name") else {}), **kw))
    return out


def fetch(site, x, y, half, opener=urllib.request.urlopen):
    """Structures within a square round a place on the map, from OpenStreetMap."""
    from .landcover import OVERPASS
    if site.where() is None:
        raise ValueError("The map has no position: fetch the land, or type its latitude and longitude")
    if half > 3000:
        raise ValueError("Structures are read up to 3 km each way: choose a smaller square")
    (s, w), (n, e) = site.latlon(x - half, y - half), site.latlon(x + half, y + half)
    body = urllib.parse.urlencode(dict(data=query(s, w, n, e))).encode()
    with opener(urllib.request.Request(OVERPASS, data=body, headers={"User-Agent": "map-client/1.0"}), timeout=90) as r:
        t = r.read().decode("utf-8", "replace")
    try:
        return read_osm(json.loads(t), site)
    except json.JSONDecodeError:
        raise ValueError("The OpenStreetMap server is out of order or too busy just now. Try again later, or draw the structures yourself") from None
