"""Windows, thrust ports and intakes.

A model with openings keeps the shape it had before them (bare) and a list of openings (features). The shape with the
openings is made again from those two after every change, so an opening can be edited or removed at any time.

An opening is drawn as an outline on a plane that touches the surface at a point (at), with the outward direction n.
It is carried onto the surface along its own axis, so it may cross several faces.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import trimesh

from . import cad
from .grid import Grid
from .materials import AIR, PEC
from .model import Model, Surface, _parent_faces, _pieces, both_faces, enclosed, face_geometry, pieces, refine, reflect, solid_of, whole_parts
from .model import scaled as scaled_body, turned as turned_body
from .stack import LEFT_OUT, Layer, Stack

ROLES = ("window", "rim", "walls", "back", "grid")
WINDOW, RIM, WALL, BACK, GRID = range(5)
KINDS = ("Window", "Thrust port", "Intake")
OUTLINES = ("Rectangle", "Circle", "Polygon", "Free curve")
ENGINE_DB = -15.0                  # engine face against flat metal, see docs/PROGRAM_NOTES.md
DEEP = 4.0                         # depth of an intake in widths, when none is typed
FINE = 8                           # pieces across a duct
MINE = "That belongs to an opening. Change the opening in its own settings"


def unit(v):
    v = np.asarray(v, float)
    return v / max(np.linalg.norm(v), 1e-300)


def new_feature(kind, at, n, outline="Rectangle", wide=.1, high=.06, **k):
    f = dict(kind=kind, name=kind, outline=outline, wide=float(wide), high=float(high), points=[], turn=0.0, at=[float(x) for x in at],
             n=[float(x) for x in unit(n)], both=True, behind="Metal", rim=0.0, depth=0.0, tilt=0.0, aim=0.0, s_shape=False,
             covered=False, inset=0.0, grid=Grid().to_dict(), engine_db=ENGINE_DB, stacks={})
    if kind == "Thrust port":
        f.update(rim=.1 * min(wide, high), depth=float(min(wide, high)))
    return {**f, **k}


# ---------------------------------------------------------------- outline and direction

def frame(f):
    """(at, u, v, n): the outline's plane, with u to the right. The frame of a mirrored copy is left-handed."""
    n = unit(f["n"])
    ref = np.array([1.0, 0, 0]) if abs(n[0]) < .9 else np.array([0, 1.0, 0])
    u = unit(ref - n * (ref @ n))
    v = np.cross(n, u)
    c, s = np.cos(np.radians(f["turn"])), np.sin(np.radians(f["turn"]))
    u, v, at, p = c * u + s * v, c * v - s * u, np.asarray(f["at"], float), f.get("plane")
    return (reflect(p, at), reflect(p, u, True), reflect(p, v, True), reflect(p, n, True)) if p else (at, u, v, n)


def axis(f):
    """Direction the opening points to: straight out, or tilted toward a direction in the outline's plane."""
    _, u, v, n = frame(f)
    t, a = np.radians(f["tilt"]), np.radians(f["aim"])
    return unit(np.cos(t) * n + np.sin(t) * (np.cos(a) * u + np.sin(a) * v))


def area(P):
    x, y = np.asarray(P).T
    return float((x * np.roll(y, -1) - y * np.roll(x, -1)).sum() / 2)


def ring(f, grow=0.0, count=64):
    """The outline as points in its plane, counter-clockwise, optionally widened by a margin."""
    from manifold3d import CrossSection, JoinType
    kind = f["outline"]
    if kind == "Circle":
        t = 2 * np.pi * np.arange(count) / count
        return np.stack([np.cos(t), np.sin(t)], 1) * (f["wide"] / 2 + grow)
    a, b = f["wide"] / 2, f["high"] / 2
    P = np.array([[-a, -b], [a, -b], [a, b], [-a, b]]) if kind == "Rectangle" else np.asarray(f["points"], float).reshape(-1, 2)
    if len(P) < 3:
        raise ValueError("An outline needs at least three points")
    if kind == "Free curve":
        from scipy.interpolate import CubicSpline
        Q = np.vstack([P, P[:1]])
        s = np.r_[0, np.cumsum(np.sqrt(np.linalg.norm(np.diff(Q, axis=0), axis=1)))]
        if (np.diff(s) <= 0).any():
            raise ValueError("Two points of the outline are in the same place")
        P = CubicSpline(s, Q, bc_type="periodic")(np.linspace(0, s[-1], count, endpoint=False))
    P = P[::-1] if area(P) < 0 else P
    big = float(np.ptp(P, axis=0).max())
    c = CrossSection([P / big]) if big > 0 else None
    if c is None or c.is_empty() or len(c.decompose()) != 1 or abs(c.area() - area(P) / big ** 2) > 1e-5:
        raise ValueError("The outline has no area, or crosses itself")
    return np.asarray(max(c.offset(grow / big, JoinType.Miter).to_polygons(), key=len)) * big if grow else P


def width(f):
    """The smaller side of the outline."""
    return float(np.ptp(ring(f), axis=0).min())


def duct_depth(f):
    return f["depth"] or DEEP * width(f) * (f["kind"] == "Intake")


def open_area(f):
    """Area between the bars, square to the duct, m2, for one opening. A mirrored pair has twice this."""
    a = area(ring(f)) * abs(float(axis(f) @ frame(f)[3]))
    return a * Grid(**f["grid"]).open_share() if f["kind"] == "Intake" and f["covered"] else a


def inside(P, Q):
    """Which points lie inside a closed outline."""
    a, b = P, np.roll(P, -1, 0)
    x, y = Q[:, :1], Q[:, 1:]
    over = (a[:, 1] > y) != (b[:, 1] > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        left = x < (b[:, 0] - a[:, 0]) * (y - a[:, 1]) / (b[:, 1] - a[:, 1]) + a[:, 0]
    return (over & left).sum(1) % 2 == 1


def lift(f, P, along=0.0):
    """Points of the outline in space, moved along the opening's axis."""
    at, u, v, _ = frame(f)
    return at + P[:, :1] * u + P[:, 1:] * v + np.reshape(along, (-1, 1)) * axis(f)


def flat(f, X):
    """(position in the outline's plane, height above it) of points, seen along the opening's axis."""
    at, u, v, n = frame(f)
    a = axis(f)
    h = (X - at) @ n / (a @ n)
    Q = X - at - h[..., None] * a
    return np.stack([Q @ u, Q @ v], -1), h


def sink(f, X, d, s=1.0):
    """Points of the mouth moved down the duct, to a plane square to it at a share s of its depth d."""
    at, u, v, _ = frame(f)
    a = axis(f)
    X = X - ((X - at) @ a + d * s)[:, None] * a
    if f["s_shape"]:                                   # ends one width to the side, so the engine face is out of sight
        side = unit(v - a * (v @ a))
        X = X + s * s * (3 - 2 * s) * float(np.ptp(ring(f) @ [u @ side, v @ side])) * side
    return X


# ---------------------------------------------------------------- cutting one opening

def _plain_body(m):
    return Surface(m)


def _reach(m, f, P, code):
    """(lowest, highest place of the surface under an outline, highest place of the far side, thin sheet?)."""
    b, a, size = _plain_body(m), axis(f), m.size()
    c = P.mean(0)
    Q = np.vstack([c + (P - c) * s for s in (.999, .7, .4)] + [c + ((P + np.roll(P, -1, 0)) / 2 - c) * .999, c[None]])
    Q = Q[inside(P, Q)]
    start = .75 * float(np.ptp(P, axis=0).max()) + 1e-3 * size
    o = lift(f, Q, start)
    hit = b.hit(o, -a)
    if (hit < 0).any():
        raise ValueError(f"The outline of “{f['name']}” hangs over the edge of the model")
    cosi = b.n[hit] @ a
    if (m.opens[hit] >= 0).any() and (m.opens[hit][m.opens[hit] >= 0] // 8 != code // 8).any():
        raise ValueError(f"“{f['name']}” overlaps another opening. One on the centre line must lie exactly on it and point straight along it, or have symmetry turned off")
    if (np.abs(cosi) < .1).any() or (not b.open and (cosi < 0).any()):
        raise ValueError(f"The surface under “{f['name']}” turns away too far. Turn the opening, or make it smaller")
    d = ((o - b.t[hit, 0]) * b.n[hit]).sum(1) / cosi
    top, p = start - d, o - a * d[:, None]
    back = b.hit(p - a * 1e-5 * size, -a)
    deep = np.full(len(Q), np.inf)
    w = back >= 0
    deep[w] = ((p[w] - b.t[back[w], 0]) * b.n[back[w]]).sum(1) / (b.n[back[w]] @ a)
    floor = float((top - deep).max()) if not b.open else -np.inf
    if top.min() <= floor:
        raise ValueError(f"The outline of “{f['name']}” is too large for the thin or curved part it is on")
    return float(top.min()), float(top.max()), floor, b.open


def apply(m: Model, f, code):
    """Cut one opening into a model. code + role is written to the faces it makes."""
    P = ring(f)
    lo, hi, floor, sheet = _reach(m, f, P, code)
    covered = f["kind"] == "Intake" and f["covered"]
    d = 0.0 if f["kind"] == "Window" else f["inset"] if covered else duct_depth(f)
    if d and sheet:
        raise ValueError("A port or a duct needs a closed shape, with room behind its surface")
    if f["kind"] == "Thrust port" and f["rim"] > 0:
        R = ring(f, f["rim"])
        m = _stamp(m, f, R, *_reach(m, f, R, code)[:3], code + RIM)
    role = WINDOW if f["kind"] == "Window" else GRID if covered else BACK
    if not (d and m.cad):                              # a duct in a solid is cut without drawing its outline first
        m = _stamp(m, f, P, lo, hi, floor, code + role)
    return _dig(m, f, P, lo, hi, d, code, role) if d else m


def _stamp(m, f, P, lo, hi, floor, code):
    """Draw an outline onto the surface, so that what is inside it becomes faces of its own."""
    size = m.size()
    top, low = hi + .02 * size, lo - (min(.25 * size, (lo - floor) / 2))
    if m.cad:
        shape = solid_of(m)
        m = _remake(m, cad.imprint(shape, cad.prism(_outline(m, f, P, top), (low - top) * axis(f) / m.cad["scale"])))
    else:
        m = _split(m, f, P, low, top)
    t, n, a = face_geometry(m.V, m.F)
    q, h = flat(f, t.mean(1))
    on = inside(P, q) & (h > low) & (h < top) & (np.abs(n @ axis(f)) > 1e-3) & ((n @ axis(f) > 0) | (not np.isfinite(floor)))
    if m.cad:
        on = _most(m, on)
    if not on.any():
        raise ValueError(f"The outline of “{f['name']}” misses the surface")
    if ((m.opens[on] >= 0) & (m.opens[on] // 8 != code // 8)).any():
        raise ValueError(f"“{f['name']}” overlaps another opening. One on the centre line must lie exactly on it and point straight along it, or have symmetry turned off")
    return replace(m, opens=np.where(on, code, m.opens))


def _most(m, on):
    """The real faces of a solid that are mostly covered by the chosen triangles."""
    _, _, a = face_geometry(m.V, m.F)
    n = int(m.part.max()) + 1
    return (np.bincount(m.part, a * on, n) > .5 * np.bincount(m.part, a, n))[m.part]


def _outline(m, f, P, along):
    """The outline as a CAD face, with true circles and curves."""
    X = lift(f, P, along) / m.cad["scale"] + m.cad["shift"]
    if f["outline"] == "Circle":
        return cad.disc(X.mean(0), frame(f)[3], float(np.linalg.norm(X[0] - X.mean(0))))
    return cad.curve_face(X) if f["outline"] == "Free curve" else cad.polygon([X])


def _remake(m, shape):
    """The solid with a new shape. Stacks, tile directions and openings stay with the faces they were on."""
    from scipy.spatial import cKDTree
    c = m.cad
    q = _pieces(shape, c["scale"], np.asarray(c["shift"], float), c["turn"], c["sag"])
    i, locked = _parent_faces(m, q["V"], q["F"], q["part"]), np.zeros(len(q["V"]), bool)
    if m.locked.any():
        d, j = cKDTree(q["V"]).query(m.V[m.locked])
        locked[j[d < 1e-6 * m.size()]] = True
    return replace(m, recipe=None, locked=locked, opens=m.opens[i], **m.of(i), **q)


def _split(m, f, P, lo, hi):
    """Cut the triangles of a mesh along an outline."""
    from manifold3d import CrossSection, triangulate
    from scipy.spatial import cKDTree
    t, n, _ = face_geometry(m.V, m.F)
    q, h = flat(f, t.reshape(-1, 3))
    q, h = q.reshape(-1, 3, 2), h.reshape(-1, 3)
    facing = n @ axis(f)
    near = (q.max(1) > P.min(0)).all(1) & (q.min(1) < P.max(0)).all(1) & (h.max(1) > lo) & (h.min(1) < hi) & (np.abs(facing) > 1e-3)
    big = float(np.ptp(P, axis=0).max())
    tool, V, F, src = CrossSection([P / big]), [m.V], [], []
    count, keep = len(m.V), np.ones(len(m.F), bool)
    for i in np.nonzero(near)[0]:
        c = CrossSection([(q[i] if area(q[i]) > 0 else q[i][::-1]) / big])
        pieces = [x for x in (c ^ tool, c - tool) if x.area() > 1e-12]
        if len(pieces) < 2:
            continue
        keep[i] = False
        A = np.linalg.solve(np.c_[q[i], np.ones(3)], t[i])     # the triangle in space, from the outline's plane
        for x in pieces:
            polys = [np.asarray(r) for r in x.to_polygons()]
            T, Q = np.asarray(triangulate(polys, 1e-9)), np.vstack(polys) * big
            X = np.c_[Q, np.ones(len(Q))] @ A
            c3 = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
            T = T[:, ::-1] if c3.sum(0) @ n[i] < 0 else T
            V.append(X)
            F.append(T + count)
            src.append(np.full(len(T), i))
            count += len(X)
    if not F:
        return m
    V, F, src = np.vstack(V), np.vstack([m.F[keep], *F]), np.concatenate([np.nonzero(keep)[0], *src])
    pair = cKDTree(V).query_pairs(2e-6 * big, output_type="ndarray")
    if len(pair):                                      # one node where several triangles made the same point; old nodes win
        import scipy.sparse as sp
        lab = sp.csgraph.connected_components(sp.coo_matrix((np.ones(len(pair)), pair.T), (len(V), len(V))), directed=False)[1]
        first = np.full(lab.max() + 1, len(V))
        np.minimum.at(first, lab, np.arange(len(V)))
        F = first[lab][F]
    F, src = _unzip(V, F, src, 4e-6 * big)
    return _renew(m, V, F, m.opens[src], src)


def _unzip(V, F, src, tol):
    """Split triangles at nodes that lie on their edges, so that no gap is left beside a neighbour."""
    from scipy.spatial import cKDTree
    for _ in range(20):
        ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])
        F, src = F[ok].copy(), src[ok]
        e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
        k = len(V) + 1
        lone = np.nonzero(~np.isin(e[:, 1] * k + e[:, 0], e[:, 0] * k + e[:, 1]))[0].tolist()
        pts = np.unique(e[lone]) if lone else []
        split, tree = {}, cKDTree(V[pts]) if lone else None
        for i in lone:
            p, q = V[e[i, 0]], V[e[i, 1]]
            L = np.linalg.norm(q - p)
            for j in tree.query_ball_point((p + q) / 2, L / 2):
                s = (V[pts[j]] - p) @ (q - p) / L ** 2
                if pts[j] not in e[i] and np.linalg.norm(V[pts[j]] - p - s * (q - p)) < tol:
                    split.setdefault(i % len(F), (i // len(F), pts[j]))
                    break
        if not split:
            break
        more = []
        for i, (k, x) in split.items():
            a, b, c = F[i, k], F[i, (k + 1) % 3], F[i, (k + 2) % 3]
            F[i] = a, x, c
            more.append([x, b, c])
        F, src = np.vstack([F, more]), np.r_[src, src[list(split)]]
    return F, src


def _renew(m, V, F, opens, src):
    """A mesh with new triangles, each made from an old one."""
    used = np.unique(F)
    idx, lock = np.full(len(V), -1), np.zeros(len(V), bool)
    idx[used] = np.arange(len(used))
    lock[:len(m.locked)] = m.locked
    return replace(m, V=V[used], F=idx[F], locked=lock[used], opens=opens, recipe=None, **m.of(src))


def _dig(m, f, P, lo, hi, d, code, role):
    """Push what lies inside the outline down to a flat end, leaving walls."""
    a, at = axis(f), frame(f)[0]
    if lo <= -d * (1 + 1e-9) or (sink(f, lift(f, P, lo), d) @ a > lift(f, P, lo) @ a).any():
        raise ValueError(f"“{f['name']}” must be deeper than the surface slopes or curves there")
    _check_room(m, f, P, d)
    step = width(f) / FINE
    if m.cad:
        k, shift, shape, top = m.cad["scale"], np.asarray(m.cad["shift"], float), solid_of(m), hi + .02 * m.size()
        if f["s_shape"]:
            rings = [lift(f, P, top)] + [sink(f, lift(f, P), d, s) for s in np.linspace(0, 1, 13)[1:]]
            tool = cad.loft([x / k + shift for x in rings], f["outline"] in ("Circle", "Free curve"))
        else:
            long = top + d + 4 * float(np.ptp(P))
            tool = cad.above(cad.prism(_outline(m, f, P, top), -long * a / k), (at - a * d) / k + shift, a, 8 * (m.size() + long) / k)
        new = cad.cut(shape, [tool], False)
        if len(cad.solids(new)) != len(cad.solids(shape)):
            raise ValueError(f"“{f['name']}” would cut the model in two")
        old, m = m, _remake(m, new)
        t, n, _ = face_geometry(m.V, m.F)
        fresh = _most(m, _off_surface(old, t.mean(1)))
        end = _most(m, fresh & (n @ a > .999) & (np.abs((t.mean(1) - at) @ a + d) < 1e-5 * m.size()))
        m = replace(m, opens=np.where(end, code + role, np.where(fresh, code + WALL, m.opens)))
        return refine(m, step, np.nonzero(fresh)[0])
    on = m.opens == code + role
    F = m.F[on]
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    have = set(map(tuple, e.tolist()))
    edge = np.array([x for x in e.tolist() if (x[1], x[0]) not in have])
    nodes, body = np.unique(edge), np.nonzero(~on)[0]
    V, tri, src, opens, count = [m.V], [m.F[~on]], [body], [m.opens[~on]], len(m.V)
    above_ = np.arange(len(m.V))
    for s in np.linspace(0, 1, max(8 * f["s_shape"], int(np.ceil(d / step))) + 1)[1:]:
        here = np.full(len(m.V), -1)
        here[nodes] = count + np.arange(len(nodes))
        V.append(sink(f, m.V[nodes], d, s))
        count += len(nodes)
        i, j = edge.T
        tri.append(np.vstack([np.stack([above_[i], above_[j], here[j]], 1), np.stack([above_[i], here[j], here[i]], 1)]))
        src.append(np.full(2 * len(edge), np.nonzero(on)[0][0]))
        opens.append(np.full(2 * len(edge), code + WALL))
        above_ = here
    inner = np.setdiff1d(np.unique(F), nodes)
    here[inner] = count + np.arange(len(inner))
    V.append(sink(f, m.V[inner], d))
    m = _renew(m, np.vstack(V), np.vstack([*tri, here[F]]), np.concatenate([*opens, np.full(len(F), code + role)]), np.concatenate([*src, np.nonzero(on)[0]]))
    return refine(m, step, np.arange(len(body), len(m.F)))


def _check_room(m, f, P, d):
    """The duct must stay inside the body."""
    b, Q = _plain_body(m), np.vstack([P, (P + np.roll(P, -1, 0)) / 2, P.mean(0)[None]])
    for s in np.linspace(0, 1, 21)[8:]:                # near the mouth the surface itself may curve away
        if not _in_body(b, sink(f, lift(f, Q), d, s)).all():
            raise ValueError(f"“{f['name']}” does not fit in the body. Make it shallower, or change its direction")


def _in_body(b, X):
    d = unit([.267, .534, .802])
    n, o, left = np.zeros(len(X), int), X.copy(), np.arange(len(X))
    for _ in range(60):
        h = b.hit(o[left], d)
        left, h = left[h >= 0], h[h >= 0]
        if not len(left):
            break
        n[left] += np.where(b.n[h] @ d > 0, 1, -1)
        o[left] += (((b.t[h, 0] - o[left]) * b.n[h]).sum(1) / (b.n[h] @ d) + 1e-6 * b.size)[:, None] * d
    return n > 0


def _off_surface(m, P):
    """Which points do not lie on the surface of a solid."""
    from scipy.spatial import cKDTree
    T = m.V[m.F]
    c = T.mean(1)
    tol = (1e-6 if cad.loops(solid_of(m)) is not None else 3 * m.cad["sag"]) * m.size()
    tree, r = cKDTree(c), np.linalg.norm(T - c[:, None], axis=2).max()
    out = np.ones(len(P), bool)
    for i, p in enumerate(P):
        near = tree.query_ball_point(p, r + tol)
        if near:
            out[i] = np.linalg.norm(trimesh.triangles.closest_point(T[near], np.tile(p, (len(near), 1))) - p, axis=1).min() > tol
    return out


# ---------------------------------------------------------------- the whole list

def mirrored(m, f):
    """The same opening on the other side, or None where it is its own image."""
    if not f["both"] or m.mirror is None:
        return None
    at, _, _, n = frame(f)
    p = np.asarray(m.mirror[:3])
    if abs(at @ p - m.mirror[3]) < 1e-3 * width(f) and abs(n @ p) < 1e-3 and abs(axis(f) @ p) < 1e-3:
        return None
    return {**f, "plane": tuple(m.mirror)}


def default_stacks(f, aircraft=False):
    """The stacks an opening needs, as it starts with them. A window on an aircraft starts as clear acrylic, the cabin
    window material of airliners and light aircraft (user, 2026-12-14); elsewhere as window glass. Both 5 mm thick, as
    before: not a figure from a source, so set the real thickness. Fighters' laminated polycarbonate waits for its values
    (ROADMAP 0.1)."""
    name = f["name"]
    if f["kind"] == "Window":
        pane = Layer("PMMA (acrylic)", 5e-3) if aircraft else Layer("Window glass (annealed, 2.22 mm)", 5e-3)
        return {"window": Stack(f"{name}: {'acrylic' if aircraft else 'glass'}", PEC if f["behind"] == "Metal" else AIR, [pane])}
    if f["kind"] == "Thrust port":
        return {k: Stack(f"{name}: {k}") for k in ("rim", "walls", "back")}
    out = {"walls": Stack(f"{name}: duct walls"), "back": Stack(f"{name}: engine face", fixed_db=f["engine_db"])}
    if f["covered"]:
        out["grid"] = Stack(f"{name}: grid", AIR, grid=Grid(**f["grid"]))
    return out


def build(bare: Model, features):
    """A model without openings, with these cut into it."""
    if not features:
        return bare
    names = [f["name"] for f in features]
    if len(set(names)) < len(names):
        raise ValueError("Two openings have the same name")
    out, stacks, done = bare, list(bare.stacks), []
    for i, f in enumerate(features):
        out = apply(out, f, 16 * i)
        g = mirrored(bare, f)
        if g is not None:
            out = apply(out, g, 16 * i + 8)
    if bare.mesh().is_watertight and not out.mesh().is_watertight:
        raise ValueError("The openings could not be cut cleanly. Move them a little, or turn the solid into a mesh first")
    fs = out.face_stack.copy()
    craft = []                                         # found once, only when a new window needs it

    def aircraft():
        if not craft:
            from .model import heading
            craft.append(heading(bare.V, bare.F).kind in ("jet", "aircraft"))
        return craft[0]
    for i, f in enumerate(features):
        use = dict(f.get("stacks") or {})
        new = f["kind"] == "Window" and (use.get("window") is None or use["window"] >= len(stacks))
        for role, s in default_stacks(f, new and aircraft()).items():
            j = use.get(role)
            if j is None or j >= len(stacks):
                stacks.append(s)
                j = use[role] = len(stacks) - 1
            elif s.special():
                stacks[j] = replace(stacks[j], fixed_db=s.fixed_db, grid=s.grid)
            elif f["kind"] == "Window":
                stacks[j] = replace(stacks[j], base=s.base)
            fs[(out.opens // 16 == i) & (out.opens % 8 == ROLES.index(role)) & (out.opens >= 0)] = j
        done.append({**f, "stacks": use})
    return replace(out, face_stack=fs, stacks=stacks, features=done, bare=bare, tags=np.where(out.opens[:, None] >= 0, -1, out.tags))


def body_of(m: Model):
    """The model without its openings, with the stacks, tile directions and locks its body has now."""
    from scipy.spatial import cKDTree
    b = m.bare
    if b is None:
        return m
    i = nearest(m, b, m.opens < 0)
    if b.cad:                                          # one stack per real face
        kind = m.kinds()
        for p in np.unique(b.part):
            on = np.nonzero(b.part == p)[0]
            i[on] = i[on][kind[i[on]] == np.bincount(kind[i[on]]).argmax()][0]
    locked = np.zeros(len(b.V), bool)
    if m.locked.any():
        d, j = cKDTree(b.V).query(m.V[m.locked])
        locked[j[d < 1e-6 * m.size()]] = True
    return replace(b, **m.of(i), locked=locked, stacks=list(m.stacks), groups=m.groups, marks=m.marks, mirror=m.mirror, name=m.name, air=m.air,
                   printed=m.printed)


def outside(m: Model):
    """The body as the wind meets it: without its openings, and without parts that sit inside a closed shell."""
    b = body_of(m) if m.features else m
    e = enclosed(b)
    return b.edited(F=b.F[~e], **b.of(~e)) if e.any() else b


def painted(m: Model):
    """The list of openings, with the stacks their faces have now."""
    out = []
    for i, f in enumerate(m.features):
        use = dict(f["stacks"])
        for r, role in enumerate(ROLES):
            on = (m.opens >= 0) & (m.opens // 16 == i) & (m.opens % 8 == r)
            if on.any():
                use[role] = int(np.bincount(m.face_stack[on]).argmax())
        out.append({**f, "stacks": use})
    return out


def set_openings(m: Model, features):
    """The model with a new list of openings."""
    return build(body_of(m), features)


def nearest(a: Model, b: Model, on=None):
    """For every face of b, the nearest face of a that faces the same way."""
    from scipy.spatial import cKDTree
    ids, size = np.arange(len(a.F)) if on is None else np.nonzero(on)[0], max(a.size(), 1e-12)
    t, n, _ = face_geometry(a.V, a.F[ids])
    t2, n2, _ = face_geometry(b.V, b.F)
    c, c2 = t.mean(1), t2.mean(1)
    cloud = np.concatenate([c, *(c * .2 + t[:, i] * .8 for i in range(3))])
    near = cKDTree(np.c_[cloud / size, np.tile(n, (4, 1)) * .3]).query(np.c_[c2 / size, n2 * .3], k=min(12, len(cloud)))[1].reshape(len(b.F), -1) % len(ids)
    P = np.repeat(c2, near.shape[1], 0)
    d = np.linalg.norm(trimesh.triangles.closest_point(t[near.ravel()], P) - P, axis=1).reshape(near.shape) / size
    d = d + .3 * (1 - np.einsum("ijk,ik->ij", n[near], n2))
    return ids[near[np.arange(len(near)), d.argmin(1)]]


def through(m: Model, edit, nodes=None, faces=None, edges=None):
    """Make an edit on the body, then cut the openings again. The selection is in the numbers of the model with openings."""
    if m.bare is None:
        return edit(m, nodes, faces, edges)
    from scipy.spatial import cKDTree
    b = body_of(m)

    def at(i):
        d, j = cKDTree(b.V).query(m.V[np.asarray(i, int)])
        if (d > 1e-6 * m.size()).any():
            raise ValueError(MINE)
        return j
    nodes = None if nodes is None else at(nodes)
    edges = None if edges is None else at(np.asarray(edges, int).ravel()).reshape(-1, 2)
    if faces is not None and len(faces):
        f = np.asarray(faces, int)
        if (m.opens[f] >= 0).any():
            raise ValueError(MINE)
        faces = whole_parts(b, np.unique(nearest(b, Model(0, "", m.V, m.F[f]))))
    new = edit(b, nodes, faces, edges)
    return m if new is b else build(new, painted(m))


def scaled(m: Model, k):
    """The model and its openings, larger or smaller."""
    if m.bare is None:
        return scaled_body(m, k)
    fs = [{**f, "at": [x * k for x in f["at"]], "points": [[x * k, y * k] for x, y in f["points"]],
           **{n: f[n] * k for n in ("wide", "high", "rim", "depth", "inset")}} for f in painted(m)]
    return build(scaled_body(body_of(m), k), fs)


def turned(m: Model, R):
    """The model and its openings, turned so that another side is the front."""
    R = np.asarray(R, float)
    if m.bare is None:
        return turned_body(m, R)
    fs = []
    for f in painted(m):
        g = {**f, "at": (R @ f["at"]).tolist(), "n": (R @ f["n"]).tolist()}
        _, u, v, _ = frame(g)
        w = R @ frame(f)[1]                            # where the outline's width direction went
        fs.append({**g, "turn": float((f["turn"] + np.degrees(np.arctan2(w @ v, w @ u)) + 180) % 360 - 180)})
    return build(turned_body(body_of(m), R), fs)


# ---------------------------------------------------------------- faces that were said to be something, see parts.py

def unmarked(m: Model):
    """Faces that are what their stack says. Being left out of the wind or the radar does not change what a face is."""
    return np.array([k["part"] in LEFT_OUT.values() for k in m.marks] + [True])[m.tags[:, 1]]


def marked(m: Model):
    """The marked intakes and exhausts as openings: one for every patch of faces that hang together.

    Intake covers count as intakes alongside any other intake."""
    out, free = [], unmarked(m)
    rows = [(s.part, s.name, (m.face_stack == i) & free, ("stack", i), s) for i, s in enumerate(m.stacks) if s.part in ("Intake", "Exhaust")]
    rows += [("Intake", k["name"], m.tags[:, 1] == i, ("mark", i), k) for i, k in enumerate(m.marks) if k["part"] == "Intake cover"]
    for part, name, on, at, s in rows:
        get = s.get if isinstance(s, dict) else lambda k, s=s: getattr(s, k)
        F = m.F[on]
        if not len(F):
            continue
        lab = pieces(Model(0, "", m.V, F))
        ids = np.unique(lab)
        for k, p in enumerate(ids if len(ids) <= 50 else []):
            t = m.V[F[lab == p]]
            w = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]) / 2
            size, a = float(np.linalg.norm(w.sum(0))), np.linalg.norm(w, axis=1)
            if size <= 0:
                continue
            n = w.sum(0) / size
            kind = part if part in ("Intake", "Exhaust") else "Thrust port"
            out.append({**new_feature(kind, np.average(t.mean(1), axis=0, weights=a), n, "Circle", 2 * np.sqrt(size / np.pi)),
                        "name": name + (f", part {k + 1}" if len(ids) > 1 else ""), "both": False, "area": size, "at_list": at, "of": name,
                        **({"jet": get("jet")} if get("jet") else {}), **({"recovery": get("recovery")} if get("recovery") is not None else {})})
    return out


def flow_area(f):
    """Open area of a cut or a marked opening, m2."""
    return f["area"] if "area" in f else open_area(f)


def _drape(m, f, code):
    """Draw an outline onto a mesh as if it were cloth: every face under it that can be seen from outside, small steps and all."""
    P, b, a, size = ring(f), Surface(m), axis(f), m.size()
    lo, hi = P.min(0), P.max(0)
    g = np.stack(np.meshgrid(*(np.linspace(lo[i], hi[i], 27)[1:-1] for i in (0, 1))), -1).reshape(-1, 2)
    Q = np.vstack([P.mean(0) + (P - P.mean(0)) * .99, g])
    Q = Q[inside(P, Q)]
    wide = float((hi - lo).max())
    start = .75 * wide + 1e-3 * size
    hit = b.hit(lift(f, Q, start), -a)
    if not (hit >= 0).any():
        raise ValueError("The outline misses the surface")
    o, h = lift(f, Q, start)[hit >= 0], hit[hit >= 0]
    top = start - ((o - b.t[h, 0]) * b.n[h]).sum(1) / (b.n[h] @ a)
    mid = float(np.median(top))
    top = top[np.abs(top - mid) < wide]                # rays past the rim of the model reach things far behind
    room = .02 * wide + 1e-5 * size
    low, high = float(top.min()) - room, float(top.max()) + room
    m = _split(m, f, P, low, high)
    t, n, _ = face_geometry(m.V, m.F)
    q, h = flat(f, t.mean(1))
    on = inside(P, q) & (h > low) & (h < high) & ((n @ a > -.2) | b.open)
    if not on.any():
        raise ValueError("The outline misses the surface")
    return replace(m, opens=np.where(on, code, m.opens))


def imprint(m: Model, f):
    """(model, faces): an outline drawn onto the surface, so that what is inside it becomes faces of its own."""
    f, got = {**f, "kind": "Window"}, []

    def draw(b, *_):
        x, put = b, apply if b.cad else _drape
        for c, g in ((0, f), (8, mirrored(b, f))):
            x = x if g is None else put(x, g, c)
        if b.mesh().is_watertight and not x.mesh().is_watertight:
            raise ValueError("The outline could not be drawn cleanly. Move its points a little")
        got.append((x, x.opens >= 0))
        return replace(x, opens=np.full(len(x.F), -1))
    new = through(m, draw)
    x, on = got[0]
    if m.bare is not None:                             # the openings were cut again, so the faces have new numbers
        on = on[nearest(x, new)] & (new.opens < 0)
    return new, np.nonzero(on)[0]


def behind(m: Model):
    """[(the model with an open duct where a grid is, which faces are that duct, the number of the grid's stack, its two axes)] for every covered intake."""
    out = []
    for i, f in enumerate(m.features):
        if f["kind"] == "Intake" and f["covered"]:
            fs = painted(m)
            x = build(body_of(m), [{**g, "covered": False} if j == i else g for j, g in enumerate(fs)])
            out.append((x, (x.opens >= 0) & (x.opens // 16 == i), fs[i]["stacks"]["grid"], axis(f), axis(mirrored(m, f) or f)))
    return out


def notes(m: Model):
    """Assumptions the openings add to a result."""
    out = [f"{s.name}: faces marked as an intake echo {-s.fixed_db:g} dB less than flat metal, as an engine face does" for i, s in enumerate(m.stacks)
           if s.part == "Intake" and s.fixed_db is not None and ((m.face_stack == i) & unmarked(m)).any()]
    for f in m.features:
        n = f["name"]
        if f["kind"] == "Window" and f["behind"] == "Open":
            out.append(f"{n}: radar that passes through is not followed further, so the inside of the body adds no echo")
        if f["kind"] != "Intake":
            continue
        d = duct_depth(f)
        out.append(f"{n}: the duct is {d:.3g} m deep" + (f", {DEEP:g} times its width, because no depth is typed" if not f["depth"] else ""))
        out.append(f"{n}: the engine face reflects {-f['engine_db']:g} dB less than flat metal"
                   + (". That figure is one measurement at 8.9 GHz" if f["engine_db"] == ENGINE_DB else ""))
        if f["s_shape"]:
            out.append(f"{n}: the S shape is assumed to end one width to the side of the mouth")
        if d > 3 * width(f):
            out.append(f"{n}: ray methods lose accuracy in ducts deeper than about 3 widths")
        if not f["covered"]:
            out.append(f"{n} has no grid, so it reflects strongly")
    return out
