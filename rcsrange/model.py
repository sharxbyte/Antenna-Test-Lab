"""Shapes: making, importing, morphing, merging, and laying tiles over them.

Arrays inside a Model are never changed in place. Every edit makes new arrays, so undo
can keep old versions cheaply.
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
import trimesh

from . import cad
from .stack import Stack

UNITS = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048}
CREASE = np.radians(30)            # sharper than this is an edge, not a curve


@dataclass
class Model:
    id: int
    name: str
    V: np.ndarray
    F: np.ndarray
    locked: np.ndarray = None      # per node
    face_stack: np.ndarray = None  # per face, index into stacks
    face_dir: np.ndarray = None    # per face, tile direction in radians
    stacks: list = field(default_factory=lambda: [Stack()])
    recipe: dict | None = None     # set while the shape is an unedited basic shape
    first: tuple | None = None     # (V, F) as first made or imported
    cad: dict | None = None        # dict(data, scale, shift, turn) while the model is a solid; V and F are then only pieces of it
    part: np.ndarray | None = None       # solids, per face: number of the real face
    wire: np.ndarray | None = None       # solids: (node, node, number of the real edge)
    corners: np.ndarray | None = None    # solids: nodes that are real corners
    mirror: tuple | None = None    # (nx, ny, nz, d) while symmetry is on: the plane n . x = d
    features: list = field(default_factory=list)      # windows, ports and intakes, see openings.py
    bare: object = None            # the Model before its openings were cut, while it has any
    opens: np.ndarray | None = None      # per face: 16 x opening + 8 if on the mirrored side + role, or -1 for the body
    air: dict | None = None        # mass, centre of gravity and control surfaces for the wind tunnel, see flight.py
    tags: np.ndarray | None = None      # per face: (group, mark), indices into the two lists below, or -1. See parts.py
    groups: list = field(default_factory=list)        # dict(name, parent): groups of faces, each perhaps inside another
    marks: list = field(default_factory=list)         # dict(name, part, ...): what some faces are, over the stack they keep
    printed: float | None = None   # how many times the model as imported was enlarged to its real size (a print at 1:printed)

    def __post_init__(self):
        self.V, self.F = np.asarray(self.V, float), np.asarray(self.F, np.int64)
        if self.V.ndim != 2 or self.V.shape[1] != 3:   # the same array stays the same, so that figures kept for a shape stay valid
            self.V = self.V.reshape(-1, 3)
        if self.F.ndim != 2 or self.F.shape[1] != 3:
            self.F = self.F.reshape(-1, 3)
        if self.locked is None or len(self.locked) != len(self.V):
            self.locked = np.zeros(len(self.V), bool)
        if self.face_stack is None or len(self.face_stack) != len(self.F):
            self.face_stack = np.zeros(len(self.F), np.int64)
        if self.face_dir is None or len(self.face_dir) != len(self.F):
            self.face_dir = np.zeros(len(self.F))
        if self.opens is None or len(self.opens) != len(self.F):
            self.opens = np.full(len(self.F), -1)
        if self.tags is None or len(self.tags) != len(self.F):
            self.tags = np.full((len(self.F), 2), -1)
        if self.first is None:
            self.first = (self.V, self.F)

    def size(self):
        return float(np.linalg.norm(np.ptp(self.V, axis=0))) if len(self.V) else 0.0

    def mesh(self):
        return trimesh.Trimesh(self.V, self.F, process=False)

    def of(self, src):
        """What faces made from old ones take over from them. src: the old face of each new one."""
        return dict(face_stack=self.face_stack[src], face_dir=self.face_dir[src], tags=self.tags[src])

    def kinds(self):
        """A number per face, the same for faces with one stack, group and mark."""
        return np.unique(np.c_[self.face_stack, self.tags], axis=0, return_inverse=True)[1].reshape(-1)

    def edited(self, **k):
        """Changed into a mesh: whatever the solid knew no longer holds."""
        return replace(self, **{"recipe": None, "cad": None, "part": None, "wire": None, "corners": None, "features": [], "bare": None, "opens": None, **k})


# ---------------------------------------------------------------- basic shapes

def _grid_plate(a, b, n=1):
    x, y = np.linspace(-a / 2, a / 2, n + 1), np.linspace(-b / 2, b / 2, n + 1)
    X, Y = np.meshgrid(x, y, indexing="ij")
    V = np.stack([X.ravel(), Y.ravel(), np.zeros(X.size)], 1)
    i = np.arange(n * (n + 1)).reshape(n, n + 1)[:, :-1].ravel()
    j = i + n + 1
    return V, np.concatenate([np.stack([i, j, j + 1], 1), np.stack([i, j + 1, i + 1], 1)])


def polygon_prism(sides, radius, height):
    """Regular polygon lying in the x-y plane; height 0 gives a flat plate."""
    a = 2 * np.pi * np.arange(sides) / sides
    ring = np.stack([radius * np.cos(a), radius * np.sin(a), np.zeros(sides)], 1)
    i, j = np.arange(sides), (np.arange(sides) + 1) % sides
    if height <= 0:
        V = np.vstack([ring, [[0, 0, 0]]])
        return V, np.stack([i, j, np.full(sides, sides)], 1)
    lo, hi = ring - [0, 0, height / 2], ring + [0, 0, height / 2]
    V = np.vstack([lo, hi, [[0, 0, -height / 2], [0, 0, height / 2]]])
    n = sides
    return V, np.concatenate([np.stack([i, j, j + n], 1), np.stack([i, j + n, i + n], 1),
                              np.stack([j, i, np.full(n, 2 * n)], 1),
                              np.stack([i + n, j + n, np.full(n, 2 * n + 1)], 1)])


def almond(length=0.25237, nu=120, nv=60):
    """NASA almond, from the published formulas in Woo et al. 1993 (length 9.936 inches)."""
    d = length
    t = np.concatenate([np.linspace(-0.41667, 0, nu // 2, endpoint=False), np.linspace(0, 0.58333, nu - nu // 2 + 1)])
    # points bunched toward both tips
    t = np.concatenate([-0.41667 * np.cos(np.linspace(0, np.pi / 2, nu // 2, endpoint=False)),
                        0.58333 * np.sin(np.linspace(0, np.pi / 2, nu - nu // 2 + 1))])
    psi = np.linspace(-np.pi, np.pi, nv, endpoint=False)
    V = []
    for a in t[1:-1]:
        if a < 0:
            s = np.sqrt(max(0, 1 - (a / 0.41667) ** 2))
            y, z = 0.193333 * s, 0.064444 * s
        else:
            s = np.sqrt(max(0, 1 - (a / 2.08335) ** 2)) - 0.96
            y, z = 4.83345 * s, 1.61115 * s
        V.append(np.stack([np.full(nv, a), y * np.cos(psi), z * np.sin(psi)], 1))
    m = len(V)
    V = np.vstack(V + [[[t[0], 0, 0]], [[t[-1], 0, 0]]]) * d
    F, j = [], np.arange(nv)
    k = (j + 1) % nv
    for r in range(m - 1):
        a, b = r * nv, (r + 1) * nv
        F += [np.stack([a + j, a + k, b + k], 1)[:, ::-1], np.stack([a + j, b + k, b + j], 1)[:, ::-1]]
    F += [np.stack([np.full(nv, m * nv), k, j], 1)[:, ::-1], np.stack([np.full(nv, m * nv + 1), (m - 1) * nv + j, (m - 1) * nv + k], 1)[:, ::-1]]
    V = V - [V[:, 0].mean() * 0, 0, 0]
    return _outward(V, np.concatenate(F))


def _outward(V, F):
    m = trimesh.Trimesh(V, F, process=False)
    trimesh.repair.fix_normals(m, multibody=True)
    return np.asarray(m.vertices), np.asarray(m.faces)


SHAPES = {                                      # name: {parameter: default}, sizes in metres
    "Flat plate": dict(length=0.3, width=0.3),
    "Regular polygon": dict(sides=6, radius=0.2, height=0.0),
    "Box": dict(length=0.4, width=0.3, height=0.2),
    "Cylinder": dict(radius=0.1, height=0.4),
    "Cone": dict(radius=0.1, height=0.4),
    "Sphere": dict(radius=0.2),
    "Two-sided corner": dict(side=0.2),
    "Three-sided corner": dict(side=0.2),
    "NASA almond": dict(length=0.25237),
    "Faceted aircraft": dict(length=15.0),
}


def make_shape(kind, **p):
    p = {**SHAPES[kind], **p}
    if kind == "Flat plate":
        return _grid_plate(p["length"], p["width"], 4)
    if kind == "Regular polygon":
        return polygon_prism(max(3, int(p["sides"])), p["radius"], p["height"])
    if kind == "Box":
        m = trimesh.creation.box((p["length"], p["width"], p["height"]))
    elif kind == "Cylinder":
        return polygon_prism(96, p["radius"], p["height"])
    elif kind == "Cone":
        m = trimesh.creation.cone(p["radius"], p["height"], sections=96)
        m.apply_translation([0, 0, -p["height"] / 2])
    elif kind == "Sphere":
        m = trimesh.creation.icosphere(subdivisions=4, radius=p["radius"])
    elif kind in ("Two-sided corner", "Three-sided corner"):
        a = p["side"]
        q = [[[0, 0, 0], [a, 0, 0], [a, 0, a], [0, 0, a]], [[0, 0, 0], [0, 0, a], [0, a, a], [0, a, 0]]]
        if kind.startswith("Three"):
            q.append([[0, 0, 0], [0, a, 0], [a, a, 0], [a, 0, 0]])
        V = np.array(q, float).reshape(-1, 3)
        if kind.startswith("Two"):
            V[:, 2] -= a / 2
        F = np.concatenate([[[4 * i, 4 * i + 2, 4 * i + 1], [4 * i, 4 * i + 3, 4 * i + 2]] for i in range(len(q))])
        m = trimesh.Trimesh(V, F, process=False)
        m.merge_vertices()
        return np.asarray(m.vertices), np.asarray(m.faces)
    elif kind == "NASA almond":
        return almond(p["length"])
    else:                                       # a simple faceted shape made up for demonstrations
        s = p["length"] / 15
        V = np.array([[8, 0, 0], [0, 0, 1.2], [-7, 0, .3], [0, 0, -.7], [-1, 1.5, 0], [-1, -1.5, 0],
                      [-5, 5.5, 0], [-5, -5.5, 0], [-6.2, 5.5, 0], [-6.2, -5.5, 0], [-5.5, 1, 0], [-5.5, -1, 0]], float) * s
        m = trimesh.Trimesh(V, [[0, 1, 4], [0, 5, 1], [0, 4, 3], [0, 3, 5], [1, 2, 10], [1, 11, 2], [3, 10, 2], [3, 2, 11],
                                [1, 10, 4], [1, 5, 11], [3, 4, 10], [3, 11, 5], [4, 10, 6], [5, 7, 11]], process=False)
        hull = [trimesh.convex.convex_hull(V[[0, 1, 4, 5, 2, 3]]),
                trimesh.convex.convex_hull(np.vstack([V[[0]] * .45, V[[6, 8]], [[-4.5 * s, 0, 0]],
                                                      [[-1.5 * s, 1 * s, .12 * s]], [[-1.5 * s, 1 * s, -.12 * s]]])),
                trimesh.convex.convex_hull(np.vstack([V[[0]] * .45, V[[7, 9]], [[-4.5 * s, 0, 0]],
                                                      [[-1.5 * s, -1 * s, .12 * s]], [[-1.5 * s, -1 * s, -.12 * s]]]))]
        for side in (1, -1):
            f = np.array([[-5, .6, .2], [-7, .6, .2], [-6.6, 1.5, 1.9], [-7.3, 1.5, 1.9], [-6, .75, .2], [-6, .5, .2]]) * s
            hull.append(trimesh.convex.convex_hull(f * [1, side, 1]))
        m = trimesh.boolean.union(hull, engine="manifold")
    return np.asarray(m.vertices), np.asarray(m.faces)


def new_shape(mid, kind, **p):
    p = {**SHAPES[kind], **p}
    plane = (.5 ** .5, -.5 ** .5, 0.0, 0.0) if kind.endswith("corner") else (0.0, 1.0, 0.0, 0.0)
    recipe = dict(kind=kind, **p)
    if kind not in cad.SOLIDS:
        V, F = make_shape(kind, **p)
        return Model(mid, kind, V, F, recipe=recipe, mirror=plane)
    shape = cad.basic(kind, {k: v if k == "sides" else v * 1000 for k, v in p.items()})
    return Model(mid, kind, **_pieces(shape, .001, np.zeros(3), 96, 1 / 800), recipe=recipe, mirror=plane)


# ---------------------------------------------------------------- solids

def _pieces(shape, scale, shift, turn=74, sag=1 / 4000):
    """What a Model holds for a solid. turn: pieces in a full circle. sag: largest gap to a curved surface, as a share of the size."""
    data = cad.to_bytes(shape)
    shape = cad.from_bytes(data)                       # as it will be read from a saved project, so the pieces come out the same
    rough = cad.pieces(shape, 1e9, .5).V
    size = float(np.linalg.norm(np.ptp(rough, axis=0)))
    q = cad.pieces(shape, size * sag, 4 * np.pi / turn)        # this kernel makes twice the pieces that the angle asks for
    F, t = q.F, q.V[q.F]
    if cad.solids(shape) and np.einsum("ij,ij->", t[:, 0] - q.V[0], np.cross(t[:, 1] - q.V[0], t[:, 2] - q.V[0])) < 0:
        F = F[:, ::-1]
    return dict(V=(q.V - shift) * scale, F=F, part=q.part, wire=q.wire, corners=q.corners,
                cad=dict(data=data, scale=scale, shift=[float(x) for x in shift], turn=turn, sag=sag))


def solid_of(m: Model):
    """The CAD shape of a solid, in its own unit. Its place is (position - shift) x scale."""
    return cad.from_bytes(m.cad["data"])


def save_solid(m: Model, path):
    """Export as a STEP solid, in its place and at its real size."""
    k = m.cad["scale"] * 1000
    cad.write(cad.moved(solid_of(m), k, -np.asarray(m.cad["shift"]) * k), path)


def _resolid(m: Model, shape, **place):
    """The model with a new CAD shape. Stacks carry over by face, and locked corners must still be there."""
    from scipy.spatial import cKDTree
    c = {**m.cad, **place}
    q = _pieces(shape, c["scale"], np.asarray(c["shift"], float), c["turn"], c["sag"])
    tree, locked = cKDTree(q["V"]), np.zeros(len(q["V"]), bool)
    if m.locked.any():
        d, i = tree.query(m.V[m.locked])
        if (d > 1e-6 * m.size()).any():
            raise ValueError("That would move a locked node. Unlock it first")
        locked[i] = True
    kept = dict(face_stack=None, face_dir=None, tags=None)
    if m.face_stack.any() or m.face_dir.any() or (m.tags >= 0).any():
        kept = m.of(_parent_faces(m, q["V"], q["F"], q["part"]))
    return replace(m, recipe=None, locked=locked, **kept, **q)


def _parent_faces(m, V, F, part):
    """For every new triangle, an old one that its real face came from: near it, and facing the same way."""
    t, n, a = face_geometry(m.V, m.F)
    t2, n2, a2 = face_geometry(V, F)
    out = np.zeros(len(F), int)
    for p in np.unique(part):
        i = np.nonzero(part == p)[0]
        votes = {}
        for j in i[np.argsort(-a2[i])[:3]]:
            d = np.linalg.norm(trimesh.triangles.closest_point(t, np.tile(t2[j].mean(0), (len(t), 1))) - t2[j].mean(0), axis=1)
            k = int(np.argmin(d / max(m.size(), 1e-12) + .02 * (1 - n @ n2[j])))
            votes[k] = votes.get(k, 0) + a2[j]
        out[i] = max(votes, key=votes.get)
    return out


def finer(m: Model, turn):
    """The same solid, cut into more or fewer pieces for the calculation."""
    return _resolid(m, solid_of(m), turn=int(turn), sag=m.cad["sag"] * (m.cad["turn"] / turn) ** 2)


def solid_parts(m: Model, faces):
    """Numbers of the real faces that the given triangles cover, or an error if one is covered only in part."""
    faces = np.asarray(faces, int)
    p = np.unique(m.part[faces])
    if np.isin(m.part, p).sum() != len(np.unique(faces)):
        raise cad.NotSolid("Only whole faces of a solid can be changed")
    return p


def whole_parts(m: Model, faces):
    """All triangles of the real faces that these belong to. On a mesh, the same triangles."""
    return np.nonzero(np.isin(m.part, m.part[np.asarray(faces, int)]))[0] if m.cad else np.unique(np.asarray(faces, int))


def scaled(m: Model, k):
    """The model k times larger. It remembers how far it now is from its size as imported (`printed`)."""
    printed = (m.printed or 1.0) * k
    if not m.cad:
        return m.edited(V=m.V * k, mirror=m.mirror and (*m.mirror[:3], m.mirror[3] * k), air=_moved_air(m, lambda c: c * k), printed=printed)
    return replace(m, V=m.V * k, recipe=None, cad=dict(m.cad, scale=m.cad["scale"] * k), mirror=m.mirror and (*m.mirror[:3], m.mirror[3] * k),
                   air=_moved_air(m, lambda c: c * k), printed=printed)


PRINTED = 1.0            # m: an imported model whose largest side is under this may be a print, so its real size is asked


def real_scale(text, length):
    """How many times to enlarge a model `length` metres long, from what was typed: a real length in metres ("160",
    "160 m"), in other units ("45 ft", "9000 mm"), or a print scale ("1:1000", "1/72")."""
    t = text.strip().lower().replace(",", "")
    m = re.fullmatch(r"1\s*[:/]\s*([0-9.]+(?:e[0-9+-]+)?)", t)
    if m:
        k = float(m.group(1))
    else:
        m = re.fullmatch(r"([0-9.]+(?:e[0-9+-]+)?)\s*(m|mm|cm|km|ft|in)?", t)
        if not m:
            raise ValueError("Type the real length, such as 160 m, or the scale of the print, such as 1:1000")
        k = float(m.group(1)) * {None: 1, "m": 1, "mm": .001, "cm": .01, "km": 1000, "ft": .3048, "in": .0254}[m.group(2)] / length
    if not 0 < k < 1e9:
        raise ValueError("That size is not possible")
    return k


def scale_words(m: Model):
    """"printed at 1:N" for a model enlarged from its file, "" otherwise."""
    k = m.printed or 1.0
    if abs(k - 1) < 1e-6:
        return ""
    return f"printed at 1:{k:,.4g}" if k > 1 else f"file drawn at {1 / k:,.4g}:1"


def _moved_air(m, fn):
    """The flight settings with their centre of gravity moved along with the model."""
    return {**m.air, "cg": fn(np.asarray(m.air["cg"], float)).tolist()} if m.air and m.air.get("cg") is not None else m.air


FRONTS = {"Front": (1, 0, 0), "Back": (-1, 0, 0), "Left": (0, 1, 0), "Right": (0, -1, 0), "Top": (0, 0, 1), "Bottom": (0, 0, -1)}


def facing(front, up=None):
    """The turn that brings a direction to the nose (+x), and another as near as it can to the top (+z)."""
    x = np.asarray(front, float) / np.linalg.norm(front)
    if up is None:
        up = (0, 0, 1) if abs(x[2]) < .9 else (-np.sign(x[2]), 0, 0)            # a nose that pointed up tips forward
    z = np.asarray(up, float) - (np.asarray(up, float) @ x) * x
    if np.linalg.norm(z) < 1e-9:
        raise ValueError("The front and the top cannot be the same side")
    z /= np.linalg.norm(z)
    return np.stack([x, np.cross(z, x), z])


WING_THIN = .2           # a cut is a wing section when it is no thicker than this share of its chord
WING_END = .04           # the ends are compared this share of the chord in from each
WING_BLUNTER = 2.0       # ... and the leading edge is at least this many times thicker there than the trailing edge,
WING_NOSE = .4           # at least this share of the section's greatest thickness (NACA 0012: 0.54), a round nose,
WING_TAIL = .35          # while the trailing edge is at most this share (NACA 0012: 0.11; the Cessna 172 print
                         # model, with its flap hinge: 0.30 against a nose of 0.75). Plates bevelled alike at both
                         # ends (a test delta: 0.26 and 0.13) have no round nose, and are left to the pointed-end rule


def wing_front(V, F, along, side):
    """Which end of `along` the wings' leading edges face (+1 or -1), or None when there are no clear wing sections.

    A wing section has a round, blunt leading edge and a sharp trailing edge: 4% of the chord in, a NACA 0012 is about 5
    times thicker behind its leading edge than ahead of its trailing edge. Cuts across the outer wings (half to 85% of
    the half span) that are thin enough to be wings vote; the answer stands when three in four agree. The Cessna 172's
    pointed tail cone made the pointed-end rule turn it backwards (2026-12-14). Where the thickest point lies did not help
    there: that print model's wing is thickest near its flaps."""
    from .wind import _cutter, _heights
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    k = [along, side, 3 - along - side]                          # along, across, up
    W = V[:, k]
    T = W[F]
    lo, hi = W.min(0), W.max(0)
    c, half = (lo[1] + hi[1]) / 2, (hi[1] - lo[1]) / 2
    votes, f = [], np.linspace(.5, .85, 8)
    at = np.sort(np.r_[c - f * half, c + f * half])
    cut = _cutter(T, at)
    for i in range(len(at)):
        seg = cut(i)
        if not len(seg):
            continue
        x = np.linspace(seg[..., 0].min(), seg[..., 0].max(), 241)
        top, low = _heights(seg, x)
        have = np.isfinite(top)
        if not have.any():
            continue
        runs = np.split(np.arange(len(x)), np.flatnonzero(np.diff(have.astype(int))) + 1)
        run = max((r for r in runs if have[r[0]]), key=len)    # the longest piece: the wing, not a store or tailplane
        if len(run) < 20:
            continue
        xs, t = x[run], (top - low)[run]
        chord = xs[-1] - xs[0]
        if chord <= 0 or t.max() > WING_THIN * chord:
            continue
        near = max(1, int(round(WING_END * (len(run) - 1))))
        minus, plus = t[near], t[-1 - near]                     # thickness a little way in from each end
        blunt, sharp = max(minus, plus) / t.max(), min(minus, plus) / t.max()
        if blunt >= WING_NOSE and sharp <= WING_TAIL and blunt > WING_BLUNTER * sharp:
            votes.append(1 if plus > minus else -1)             # the round nose leads
    if len(votes) < 4:
        return None
    up = sum(v > 0 for v in votes) / len(votes)
    return 1 if up >= .75 else -1 if up <= .25 else None


# ---------------------------------------------------------------- which way is the front (user, 2026-12-14)
# Wings and a delta shape: a jet, its point first. Wings with a tail: the tail is the back; a propeller and the round
# leading edges of the wing sections are at the front, and straight wings sit nearer the front. No wings: a vehicle, its
# more tapered end first. When these do not agree, or find nothing, a front is still chosen, and the import asks the user
# to keep it or choose another. The front the model is left with is the one the Wind Tunnel and the radar use.

BINS = 60                # the shape is profiled along its length in this many slices
WINGS = 2.0              # wings: the widest slice is at least this many times the body's usual width
DELTA_TIP = .35          # a delta: its point is narrower than this share of the span,
DELTA_BACK = .6          # ... the span is greatest in the back 40% of the length,
DELTA_DIP = .15          # ... on the way the width never falls back by more than this share of the span,
DELTA_WIDE = .4          # ... is at least this share of its length across,
DELTA_FULL = .3          # ... and averages at least this share of it (a triangle: 0.5)
TAIL = 1.6               # a tailplane: a second wide part near an end, this many times the body's width
FIN = 1.35               # a fin: a part near an end this many times taller than the body usually is
PROP = 1.2               # a propeller: the end slice this many times taller or wider than the body,
PROP_THIN = .7           # ... with the slices just behind it less than this share of its size
ROOF = .9                # a vehicle's roof: this share of its height above its lowest point
NOSE_TAPER = .08            # a vehicle's front is clear when one end tapers over this share of the length more than the other
FLAT = .6                # a winged craft's height is under this share of its other sides
MIRROR_OFF = .03         # alike both ways: on each level axis, fewer than this share of the surface has no image
SAME = .1                # mirrored both ways with level sides within this share: no front to choose (ball, cube)


class FrontUnsure(str):
    """An import note saying the front was a guess the user should check."""


@dataclass
class Heading:
    kind: str            # "none", "jet", "aircraft" or "vehicle"
    front: np.ndarray | None      # direction in the model's own axes; None only when every side is alike
    up: np.ndarray | None         # None: up stays as it came
    sure: bool


def _points(V, F, n=20000):
    """Points spread over the surface by area, and the corners, so large faces count as much as small ones."""
    T = V[F]
    a = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
    rng = np.random.default_rng(0)
    corners = V if len(V) <= n else V[rng.choice(len(V), n, replace=False)]
    if not len(F) or a.sum() <= 0:
        return corners
    i = rng.choice(len(F), n, p=a / a.sum())
    s, r = np.sqrt(rng.random(n))[:, None], rng.random(n)[:, None]
    return np.vstack([(1 - s) * T[i, 0] + s * (1 - r) * T[i, 1] + s * r * T[i, 2], corners])


def _profile(P, along, across):
    """Extent across `across` (an axis or a direction) in each slice along `along`, from its - end to its + end."""
    x = P[:, along]
    y = P[:, across] if np.isscalar(across) else P @ across
    k = np.minimum(((x - x.min()) / max(np.ptp(x), 1e-300) * BINS).astype(int), BINS - 1)
    lo, hi = np.full(BINS, np.inf), np.full(BINS, -np.inf)
    np.minimum.at(lo, k, y)
    np.maximum.at(hi, k, y)
    return np.where(hi >= lo, hi - lo, 0.0)


def mirror_off(P, sample=3000):
    """For each axis (0, 1, 2): the share of the points P, spread over a surface by area (_points), that have no image
    across the middle of their box. By area, not by corners: a car's four wheels have most of its corners."""
    from scipy.spatial import cKDTree
    P = np.asarray(P, float)
    lo, hi = P.min(0), P.max(0)
    c = (lo + hi) / 2
    tree = cKDTree(P)
    Q0 = P[np.random.default_rng(1).choice(len(P), min(sample, len(P)), replace=False)]
    far = 3 * float(np.median(tree.query(Q0, k=2)[0][:, 1])) + 2e-3 * float(np.linalg.norm(hi - lo))
    out = []
    for k in range(3):
        Q = Q0.copy()
        Q[:, k] = 2 * c[k] - Q[:, k]
        out.append(float(np.mean(tree.query(Q)[0] > far)))
    return np.array(out)


def _delta_point(w):
    """+1 or -1, the end a delta's point is at, or None when the plan is not a delta."""
    span, n = w.max(), len(w)
    e = max(1, n // 10)
    u = w if w[:e].mean() < w[-e:].mean() else w[::-1]          # read from the narrow end
    top = int(np.argmax(u))
    if u[:e].mean() > DELTA_TIP * span or top < DELTA_BACK * (n - 1):
        return None
    if (np.maximum.accumulate(u[:top + 1]) - u[:top + 1]).max() > DELTA_DIP * span:
        return None
    if u[:top + 1].mean() < DELTA_FULL * span:        # a thin body that only widens at the wing is no delta
        return None
    return -1 if u is w else 1


def _tail_end(w, h):
    """+1 or -1, the end with a tailplane or a fin, or None when neither end or both have one."""
    n, span = len(w), w.max()
    body, tall = np.median(w[w > 0]), np.median(h[h > 0])
    a = b = int(np.argmax(w))
    while a > 0 and w[a - 1] >= .6 * span:
        a -= 1
    while b < n - 1 and w[b + 1] >= .6 * span:
        b += 1
    zone, ends = int(.3 * n), []
    for sign, idx in ((-1, np.arange(0, min(zone, a))), (1, np.arange(max(n - zone, b + 1), n))):
        if not len(idx):
            continue
        p = idx[np.argmax(w[idx])]
        gap = w[p:a] if sign < 0 else w[b + 1:p + 1]
        plane = w[p] > max(TAIL * body, .2 * span) and len(gap) > 1 and gap.min() < .8 * w[p]
        fin = h[idx].max() > FIN * tall
        if plane or fin:
            ends.append(sign)
    return ends[0] if len(ends) == 1 else None


def _propeller_end(w, h):
    """+1 or -1, the end with a propeller disc standing out of a narrower nose, or None."""
    body, tall = np.median(w[w > 0]), np.median(h[h > 0])
    ends = []
    e = max(1, round(.05 * len(w)))                   # the disc lies in the last 5% of the length, the nose behind it
    for sign, disc, behind in ((-1, slice(0, e), slice(e, 2 * e)), (1, slice(-e, None), slice(-2 * e, -e))):
        d = max(h[disc].max(), w[disc].max())
        if d > PROP * max(body, tall) and max(h[behind].max(), w[behind].max()) < PROP_THIN * d:
            ends.append(sign)
    return ends[0] if len(ends) == 1 else None


def _axis(k, sign=1.0):
    d = np.zeros(3)
    d[k] = float(sign)
    return d


def heading(V, F):
    """Which way an imported shape faces, by the user's rules (2026-12-14): see the note above BINS."""
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    side = np.ptp(V, axis=0)
    P = _points(V, F)
    off = mirror_off(P)
    up = int(np.argmin(side)) if side.min() < FLAT * np.sort(side)[1] else 2     # a flat craft lies across its thinnest side
    level = [k for k in range(3) if k != up]
    if all(off[k] < MIRROR_OFF for k in level):       # alike front to back and side to side
        if abs(side[level[0]] - side[level[1]]) <= SAME * side[level].max():
            return Heading("none", None, None, True)
        return Heading("none", _axis(max(level, key=lambda k: side[k])), None, True)

    # wings: a slice far wider than the body, across the axis the craft is most nearly mirrored over (real models are
    # not exact: testplane's halves differ over 16% of its surface). Read across both, the better mirror first; a wing
    # section or a delta point found across one decides between them
    reads = []
    for across in sorted(level, key=lambda k: off[k]):
        along = level[0] if across == level[1] else level[1]
        w, h = _profile(P, along, across), _profile(P, along, up)
        body = np.median(w[w > 0]) if (w > 0).any() else 0.0
        reads.append([w.max() / max(body, 1e-300), along, across, w, h, _delta_point(w), None])
    winged = any(r[0] >= WINGS or r[5] is not None for r in reads)
    pick = reads[0]
    for r in reads if winged else ():                  # wing_front reads the whole mesh (3.9 s of the Enyaq's 4.2 s): only
        r[6] = wing_front(V, F, r[1], r[2])            # when wings are possible, and only as far as needed
        if r[5] is not None or r[6] is not None:
            pick = r
            break
    ratio, along, across, w, h, delta, wf = pick
    if w.max() < DELTA_WIDE * side[along]:            # a blade's point is no delta: a delta is wide for its length
        delta = None
    if (ratio >= WINGS or delta is not None) and side[up] < FLAT * side[level].min():
        tail = _tail_end(w, h)
        prop = _propeller_end(w, h)
        votes = [v for v in (None if tail is None else -tail, delta, wf, prop) if v is not None]
        if votes:
            s = sum(votes)
            front = int(np.sign(s)) if s else votes[0]
            sure = all(v == votes[0] for v in votes)
        else:                                          # straight wings sit nearer the front
            a = np.flatnonzero(w >= .6 * w.max())
            front, sure = (1 if a.mean() > (len(w) - 1) / 2 else -1), False
        return Heading("jet" if delta is not None else "aircraft", _axis(along, front), None if up == 2 else _axis(up), sure)

    # no wings: a vehicle. Wheels say which way is down; the more tapered end is the front
    down = _wheels_down(V, F)
    u = _axis(2) if down is None else -down
    lv = [k for k in range(3) if abs(u[k]) < .5]
    along = max(lv, key=lambda k: side[k])
    x, z = P[:, along], P @ u                            # the roof line: the top of each slice. Its width is no guide
    k = np.minimum(((x - x.min()) / max(np.ptp(x), 1e-300) * BINS).astype(int), BINS - 1)    # (a car's door mirrors)
    top = np.full(BINS, -np.inf)
    np.maximum.at(top, k, z)
    full = np.flatnonzero(top >= z.min() + ROOF * np.ptp(z))
    minus, plus = full.min(), BINS - 1 - full.max()    # slices from each end to the roof: the bonnet end is longer
    sure = abs(plus - minus) >= NOSE_TAPER * BINS
    front = 1 if plus > minus or not sure else -1
    return Heading("vehicle", _axis(along, front), None if down is None else u, sure)


WHEELS_LOW = .02         # wheels: faces within this share of the height of the lowest plane touch the ground
WHEELS_APART = .5        # ... in at least three patches spread over this share of the length and of the width


def _wheels_down(V, F):
    """For a ground vehicle: the axis direction pointing down from it (its wheels stand on a plane across it), else None."""
    from scipy.sparse.csgraph import connected_components
    from scipy.sparse import coo_matrix
    for axis in range(3):
        for sign in (-1, 1):
            h = sign * V[:, axis]                       # distance along "down": the ground is where it is largest
            near = h >= h.max() - WHEELS_LOW * np.ptp(V[:, axis])
            on = near[F].all(1)
            if on.sum() < 3:
                continue
            E = F[on][:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
            n = len(V)
            _, lab = connected_components(coo_matrix((np.ones(len(E)), (E[:, 0], E[:, 1])), shape=(n, n)), directed=False)
            used = np.unique(F[on])
            other = [k for k in range(3) if k != axis]
            patches = []
            for g in np.unique(lab[used]):
                P = V[used[lab[used] == g]][:, other]
                patches.append(P.mean(0))
            patches = np.array(patches)
            span = np.ptp(V[:, other], axis=0)
            if len(patches) >= 3 and (np.ptp(patches, axis=0) >= WHEELS_APART * span).all():
                d = np.zeros(3)
                d[axis] = sign
                return d
    return None


def turned(m: Model, R):
    """The model turned about the middle of its place. R: rows are the new axes in the old ones."""
    R = np.asarray(R, float)
    turn = lambda V: V @ R.T
    more = dict(V=turn(m.V), recipe=None, face_dir=None, mirror=m.mirror and (*turn(np.asarray(m.mirror[:3], float)).round(12).tolist(), m.mirror[3]),
                first=(turn(m.first[0]), m.first[1]), air=_moved_air(m, turn))
    if not m.cad:
        return m.edited(**more)
    shift = turn(np.asarray(m.cad["shift"], float))
    return replace(m, **more, cad=dict(m.cad, data=cad.to_bytes(cad.turned(solid_of(m), R)), shift=shift.tolist()))


def _move_solid(m, nodes, delta):
    """Move nodes of a solid and keep it one, or raise NotSolid. delta: one row per node."""
    k, shift = m.cad["scale"], np.asarray(m.cad["shift"])
    same = np.ptp(delta, axis=0).max() <= 1e-12 * max(m.size(), 1e-12)
    if len(np.unique(nodes)) == len(m.V) and same:
        return replace(m, V=m.V + delta[0], recipe=None, cad=dict(m.cad, shift=(shift - delta[0] / k).tolist()))
    from scipy.spatial import cKDTree
    shape = solid_of(m)
    rings = cad.loops(shape)
    size = m.size() / k
    if rings is not None:
        tree, out = cKDTree((m.V[nodes] / k) + shift), []
        for face in rings:
            new = []
            for r in face:
                d, i = tree.query(r)
                new.append(r + np.where((d < 1e-6 * size)[:, None], delta[i] / k, 0))
            P = np.vstack(new)
            P = P - P.mean(0)
            if len(P) > 3 and np.abs(P @ np.linalg.svd(P)[2][2]).max() > 1e-7 * size:
                break
            out.append(new)
        else:
            new = cad.sew([cad.polygon(r) for r in out])
            if bool(cad.solids(new)) == bool(cad.solids(shape)) and (not cad.solids(new) or cad.volume(new) > 1e-9 * size ** 3):
                return _resolid(m, new)
    if same:                                           # an end of a round bar, for one
        inside = np.ones(int(m.part.max()) + 1, bool)
        inside[m.part[~np.isin(m.F, nodes).all(1)]] = False
        fs, d = cad.faces(shape), delta[0] / k
        flat = [(i, cad.plane(fs[i])) for i in np.nonzero(inside)[0]]
        if flat and cad.solids(shape) and all(p is not None and np.linalg.norm(np.cross(p[1], d)) < 1e-6 * np.linalg.norm(d) for _, p in flat):
            new = cad.pushed(shape, [i for i, _ in flat], d)
            _, n, a = face_geometry(m.V, m.F)
            want = sum((a * (m.part == i))[:, None] * n for i, _ in flat).sum(0) @ d / k ** 2
            if len(cad.faces(new)) == len(fs) and abs(cad.volume(new) - cad.volume(shape) - want) < .01 * abs(want):
                return _resolid(m, new)
    raise cad.NotSolid("The faces beside it would not stay flat")


# ---------------------------------------------------------------- symmetry

def reflect(plane, P, vector=False):
    """Mirror image of points, or of vectors."""
    n, P = np.asarray(plane[:3]), np.asarray(P, float)
    return P - 2 * (P @ n - (0 if vector else plane[3]))[..., None] * n


def _side(m, P):
    """1 or -1: the side of the mirror plane where most of some points are. Points on the plane count as 1."""
    x = np.asarray(P).reshape(-1, 3) @ np.asarray(m.mirror[:3]) - m.mirror[3]
    return -1 if x.mean() < -1e-6 * m.size() else 1


def mirror_nodes(m: Model, nodes):
    """The nodes opposite the given ones, and -1 where there is none."""
    from scipy.spatial import cKDTree
    d, i = cKDTree(m.V).query(reflect(m.mirror, m.V[np.asarray(nodes, int)]))
    return np.where(d < 2e-5 * m.size(), i, -1)


def mirror_faces(m: Model, faces):
    """The faces opposite the given ones. On an uneven mesh, the nearest ones."""
    from scipy.spatial import cKDTree
    faces = np.asarray(faces, int)
    t, _, a = face_geometry(m.V, m.F)
    c = t.mean(1)
    if m.cad:
        n = int(m.part.max()) + 1
        A = np.maximum(np.bincount(m.part, a, n), 1e-300)
        C = np.stack([np.bincount(m.part, a * c[:, i], n) for i in range(3)], 1) / A[:, None]
        p = np.unique(m.part[faces])
        size = np.sqrt(A) / max(m.size(), 1e-12)       # two faces can share a centre, but then differ in area
        d, i = cKDTree(np.c_[C / m.size(), size]).query(np.c_[reflect(m.mirror, C[p]) / m.size(), size[p]])
        if (d > 1e-3).any():
            raise cad.NotSolid("The two halves differ there")
        return np.nonzero(np.isin(m.part, i))[0]
    tree = cKDTree(c)
    to = tree.query(reflect(m.mirror, c[faces]))[1]
    back = np.nonzero(np.isin(tree.query(reflect(m.mirror, c))[1], faces))[0]
    return np.union1d(to, back[np.isin(back, to)])


def both_faces(m: Model, faces):
    """Faces on both sides while symmetry is on."""
    faces = whole_parts(m, faces)
    if m.mirror is None or not len(faces):
        return faces
    try:
        return np.union1d(faces, mirror_faces(m, faces))
    except cad.NotSolid:
        return faces


def both_moves(m: Model, nodes, delta):
    """Nodes to move on both sides while symmetry is on, and how far. Nodes on the plane stay on it."""
    nodes, delta = np.asarray(nodes, int), np.broadcast_to(np.asarray(delta, float), (len(nodes), 3))
    if m.mirror is None or not len(nodes):
        return nodes, delta
    twin, n = mirror_nodes(m, nodes), np.asarray(m.mirror[:3])
    h, here = m.V[nodes] @ n - m.mirror[3], _side(m, m.V[nodes])
    d = np.where((np.abs(h) < 1e-6 * m.size())[:, None], delta - (delta @ n)[:, None] * n,
                 np.where((np.sign(h) == here)[:, None], delta, reflect(m.mirror, delta, True)))
    other = ~np.isin(twin, nodes) & (twin >= 0)
    return np.r_[nodes, twin[other]], np.vstack([d, reflect(m.mirror, d, True)[other]])


def both_nodes(m: Model, nodes):
    nodes = np.unique(np.asarray(nodes, int))
    if m.mirror is None or not len(nodes):
        return nodes
    t = mirror_nodes(m, nodes)
    return np.union1d(nodes, t[t >= 0])


def mirror_half(m: Model, side=1):
    """Keep one side of the mirror plane (1: the side its normal points to) and make the other its exact image."""
    if m.mirror is None:
        raise ValueError("Turn symmetry on first")
    n, d = np.asarray(m.mirror[:3]) * side, m.mirror[3] * side
    if m.cad:
        k, shift = m.cad["scale"], np.asarray(m.cad["shift"])
        return _resolid(replace(m, locked=m.locked & (m.V @ n >= d - 1e-6 * m.size())),
                        cad.mirror_half(solid_of(m), n * d / k + shift, n, 4 * m.size() / k))
    h = m.V @ n - d
    h = np.where(np.abs(h) < 1e-6 * m.size(), 0, h)
    V, F, src, lock, h = _cut_at(m, h)
    keep = (h[F] > 0).any(1)
    F, src = F[keep], src[keep]
    if not len(F):
        raise ValueError("There is nothing on that side of the mirror plane")
    V = np.where((h == 0)[:, None], V - ((V @ n - d)[:, None] * n), V)
    flip = np.where(h == 0, np.arange(len(V)), np.arange(len(V)) + len(V))
    out = _compact(m, np.vstack([V, reflect((*n, d), V)]), np.vstack([F, flip[F][:, ::-1]]), np.tile(src, 2), np.r_[lock, lock])
    return replace(out, face_dir=np.r_[m.face_dir[src], -m.face_dir[src]])


def _cut_at(m, h):
    """(V, F, old face of each, locked, h) with every face that crosses a plane cut along it. h: height of each node over the plane.

    The surface keeps its exact shape and volume, because both pieces of a cut face stay."""
    F = m.F
    over = (h[F] > 0).any(1) & (h[F] < 0).any(1)
    tri, src, V, cut = [F[~over]], [np.nonzero(~over)[0]], [m.V], {}

    def at(a, b):                                      # the node where an edge meets the plane
        key = (min(a, b), max(a, b))
        if key not in cut:
            a, b = key
            cut[key] = len(m.V) + len(cut)
            V.append((m.V[a] + (m.V[b] - m.V[a]) * h[a] / (h[a] - h[b]))[None])
        return cut[key]
    new = []
    for i in np.nonzero(over)[0]:
        for side in (1, -1):
            ring = []
            for j in range(3):
                a, b = int(F[i, j]), int(F[i, (j + 1) % 3])
                if side * h[a] >= 0:
                    ring.append(a)
                if h[a] * h[b] < 0:
                    ring.append(at(a, b))
            new += [((ring[0], ring[j], ring[j + 1]), i) for j in range(1, len(ring) - 1)]
    if new:
        tri.append(np.array([x for x, _ in new]))
        src.append(np.array([i for _, i in new]))
    return np.concatenate(V), np.concatenate(tri), np.concatenate(src), np.r_[m.locked, np.zeros(len(cut), bool)], np.r_[h, np.zeros(len(cut))]


def split_at_mirror(m: Model):
    """The same surface with the faces that cross the mirror plane cut along it, so that each lies on one side. Solids do not need it."""
    if m.cad or m.mirror is None:
        return m
    h = m.V @ np.asarray(m.mirror[:3]) - m.mirror[3]
    h = np.where(np.abs(h) < 1e-6 * m.size(), 0, h)
    if not ((h[m.F] > 0).any(1) & (h[m.F] < 0).any(1)).any():
        return m
    V, F, src, lock, _ = _cut_at(m, h)
    return _compact(m, V, F, src, lock)


def _twin(m, edit, at):
    """Make an edit on one side, then copy that side to the other."""
    new = edit(replace(m, mirror=None))
    return mirror_half(replace(new, mirror=m.mirror), _side(m, at))


def find_symmetry(m: Model, points=1500):
    """(plane, unevenness) of the most likely mirror plane. 0.03 means the halves differ by 3% of their width.

    Measured as the largest of two figures, over half the width: how far reflected points lie from the surface, and how
    far the outlines of the two halves differ.

    The plane is the middle of the body. It is looked for at the centre of area, halfway between the two sides, at rows of
    nodes, such as a spine, and halfway between two such rows, such as the edges of a flat back. The place where most of the
    surface finds its own image wins, so neither one long wing nor a row of nodes beside the middle pulls it aside.
    """
    from scipy.optimize import minimize_scalar
    from scipy.spatial import cKDTree
    t, n, a = face_geometry(m.V, m.F)
    mid = np.average(t.mean(1), axis=0, weights=np.maximum(a, 1e-300))
    q = t.reshape(-1, 3) - mid
    w = np.linalg.eigh(np.einsum("i,ij,ik->jk", np.repeat(a, 3), q, q))[1].T
    tri = t
    try:
        fine = refine(m, m.size() / 40)
        tri = fine.V[fine.F]
    except ValueError:                                 # already very fine
        pass
    c = tri.mean(1)
    tree, area = cKDTree(c), np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    pick = np.searchsorted(np.cumsum(area) / area.sum(), (np.arange(points) + .5) / points)
    P, best = np.vstack([c[np.minimum(pick, len(c) - 1)], m.V[np.linspace(0, len(m.V) - 1, min(len(m.V), 500)).astype(int)]]), []
    axes = [np.array([0, 1.0, 0]), np.array([1.0, 0, 0]), np.array([0, 0, 1.0])]
    E = np.unique(np.sort(np.concatenate([m.F[:, [0, 1]], m.F[:, [1, 2]], m.F[:, [2, 0]]]), 1), axis=0)

    def off(v, d):
        """How far the images of the points lie from the surface."""
        Q = reflect((*v, d), P)
        k = tree.query(Q, k=min(12, len(c)))[1].reshape(len(P), -1)
        hit = trimesh.triangles.closest_point(tri[k].reshape(-1, 3, 3), np.repeat(Q, k.shape[1], 0))
        return np.linalg.norm(hit - np.repeat(Q, k.shape[1], 0), axis=1).reshape(len(P), -1).min(1)

    def most(r):                                       # what most of the surface does, whatever one wing or one mast does
        return float(np.sort(r)[:int(.8 * len(r))].mean())
    for v in axes + [x for x in w if max(abs(x @ y) for y in axes) < .9999]:
        x = m.V @ v
        half = np.ptp(x) / 2
        if half < 1e-3 * m.size():                     # a flat sheet lies in this plane
            continue
        near = np.round(x[np.abs(x - v @ mid) < .25 * half] / (1e-4 * half)).astype(np.int64)
        lines, count = np.unique(near, return_counts=True)
        rows = []
        for k in lines[np.argsort(-count, kind="stable")[:4]]:
            on = np.abs(x - k * 1e-4 * half) < 2e-4 * half
            s = np.linalg.svd(m.V[on] - m.V[on].mean(0), compute_uv=False) if on.sum() > 2 else [0]
            if s[0] >= .3 * m.size() / 2 and len(s) > 1 and s[1] >= .01 * m.size():
                rows.append(float(np.median(x[on])))
        both = [(p + q) / 2 for i, p in enumerate(rows) for q in rows[:i] if abs(p - q) > 4e-4 * half]
        trial = [(d, most(off(v, d)) / half, s) for d, s in [(d, True) for d in rows] + [(d, False) for d in (*both, (x.min() + x.max()) / 2, v @ mid)]]
        low = min(s for _, s, _ in trial)
        d, s, row = next(z for z in trial if z[1] <= low * 1.05 + 1e-4)      # a row of nodes first, where it does as well
        if not row and s > 1e-4:                       # nothing marks the middle: look for it between
            o = minimize_scalar(lambda z: most(off(v, z)), bounds=(d - .05 * half, d + .05 * half), method="bounded", options=dict(xatol=1e-4 * half, maxiter=25))
            d, s = (float(o.x), o.fun / half) if o.fun / half < .9 * s else (d, s)
        h = x[E] - d
        over = h[:, 0] * h[:, 1] < 0                   # where edges cross the plane, both halves reach it
        at = m.V[E[over, 0]] + (h[over, 0] / (h[over, 0] - h[over, 1]))[:, None] * (m.V[E[over, 1]] - m.V[E[over, 0]])
        up, low = np.vstack([m.V[x > d - 2e-4 * half], at]), reflect((*v, d), np.vstack([m.V[x < d + 2e-4 * half], at]))
        if not len(up) or not len(low):
            continue
        u = max(np.percentile(off(v, d), 99.5), np.abs(up.max(0) - low.max(0)).max(), np.abs(up.min(0) - low.min(0)).max()) / half
        best.append((float(u), (*map(float, v), float(d)), s, row))
    if not best:
        return None, 1.0
    low = min(b[0] for b in best)
    if low > .005:                                     # a slanted plane can halve a craft better than its own spine does
        best = [b for b in best if b[3] and b[0] <= min(3 * low, .2)] or best
        low = min(b[0] for b in best)
    if low > .05:                                      # no plane fits everything: the one that fits most of the body
        low = min(b[2] for b in best)
        return next((p, u) for u, p, s, _ in best if s <= low + .002)
    return next((p, u) for u, p, _, _ in best if u <= low + .002)      # left and right first, where several fit


# ---------------------------------------------------------------- import, export, repair

IMPORT_TYPES = (".stl", ".obj", ".ply", ".glb", ".gltf", ".3mf", ".off") + cad.CAD_TYPES
KNOWN_UNIT = (".step", ".stp", ".iges", ".igs", ".3mf")          # these files say which unit they use


def copies(F):
    """Faces that repeat an earlier face exactly: the same three nodes in the same turning order. Two faces on the same
    nodes but turning opposite ways lie back to back, as where two parts touch; both belong to a surface and are kept."""
    F = np.asarray(F, np.int64)
    if not len(F):
        return np.zeros(0, bool)
    k = np.argmin(F, axis=1)                                       # each face read from its smallest node, order kept
    R = np.take_along_axis(F, (k[:, None] + np.arange(3)) % 3, axis=1)
    _, first = np.unique(R, axis=0, return_index=True)
    out = np.ones(len(F), bool)
    out[first] = False
    return out


def mend_slivers(V, F, rel=1e-9, passes=50):
    """Merge faces with no area (three nodes in a line) into their neighbours: (V, F, number merged, number left).

    An exporter leaves such slivers where two edges meet unevenly. Their edges hold the neighbouring faces together, so
    they are never deleted on their own (user, 2026-12-14). Instead the face across the sliver's long edge is split at
    the sliver's middle node and the sliver goes: its two short edges are then met by the two halves, in the right
    direction, and the surface stays closed. A sliver with no single face across its long edge, or whose neighbour is
    itself a sliver, is left as it is. Only slivers and the faces that share an edge with one change, so the passes run
    on those alone (the Enyaq's 1.46 million faces took 26.8 s when every pass went over all of them)."""
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    size = float(np.ptp(V, axis=0).max()) if len(V) else 1.0
    n_nodes, done = max(len(V), 1), 0
    flat = _no_area(V, F, rel * size)                    # kept up to date with F: only changed faces are measured again
    for _ in range(ROUNDS):                              # a mend can leave a sliver beside faces outside the set: again
        if not flat.any():
            break
        E = np.sort(np.stack([F, np.roll(F, -1, axis=1)], 2), axis=2).reshape(-1, 2)
        keys, edge = np.unique(E[:, 0] * n_nodes + E[:, 1], return_inverse=True)
        edge = edge.reshape(-1, 3)
        hot = np.zeros(len(keys), bool)
        hot[edge[flat].ravel()] = True
        near = hot[edge].any(1)                          # slivers and every face beside one
        S, more = _mend(V, F[near], rel * size, n_nodes, passes, keys)
        F, flat = np.r_[F[~near], S], np.r_[flat[~near], _no_area(V, S, rel * size)]
        done += more
        if not more:
            break
    F, more, left = _collapse_left(V, F, rel * size, n_nodes, flat)
    return V, F, done + more, left


def _sound(F, n_nodes, nodes=None):
    """Every edge has exactly two faces, running opposite ways (closed and consistently wound), and no face is repeated.
    nodes: check only the edges at these nodes (the faces on both sides of such an edge hold the node too)."""
    if nodes is not None:
        mark = np.zeros(n_nodes, bool)
        mark[nodes] = True
        F = F[mark[F].any(1)]
    d = (F * n_nodes + np.roll(F, -1, axis=1)).ravel()
    r = (np.roll(F, -1, axis=1) * n_nodes + F).ravel()
    if nodes is not None:
        at = mark[F]
        on = (at | np.roll(at, -1, axis=1)).ravel()
        d_all, d, r = d, d[on], r[on]
    else:
        d_all = d
    if len(np.unique(d_all)) != len(d_all):
        return False
    return bool(np.isin(r, d_all).all()) and len(np.unique(np.sort(F, axis=1), axis=0)) == len(F)


def _collapse_left(V, F, tol, n_nodes, flat):
    """The slivers mend_slivers could not split (back to back with another, or with no single face across): each one's
    middle node is moved onto the nearer end of its long edge, which removes it. The shape moves by at most the short
    edge, which lies along the long one. Kept only where the surface stays closed and consistently wound: all at once if
    that holds, else in halves, down to one sliver at a time (the Enyaq kept 111 before, 2026-12-14). flat: the slivers, per
    face. (faces, number removed, number left)."""
    flat = np.flatnonzero(flat)
    if not len(flat):
        return F, 0, 0
    P = V[F[flat]]
    L = np.linalg.norm(P - np.roll(P, -1, axis=1), axis=2)
    long = np.argmax(L, axis=1)
    a, b, c = F[flat, long], F[flat, (long + 1) % 3], F[flat, (long + 2) % 3]
    near_a = np.linalg.norm(V[c] - V[a], axis=1) <= np.linalg.norm(V[c] - V[b], axis=1)
    to, other = np.where(near_a, a, b), np.where(near_a, b, a)

    def collapse(F, cs, ts):
        m = np.arange(n_nodes)
        m[cs] = ts
        m = m[m]                                       # chains: a node moved onto one that also moves
        hit = (m[F] != F).any(1)                       # only the faces at a moved node change
        G = m[F[hit]]
        keep = (G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 2] != G[:, 0])
        return np.r_[F[~hit], G[keep]]
    mark = np.zeros(n_nodes, bool)
    mark[np.r_[a, b, c]] = True
    here = mark[F].any(1)                              # every face a collapse or its check can reach: worked on alone
    rest, F = F[~here], F[here]
    done, todo = 0, [(np.arange(len(flat)), to)]
    while todo:
        part, goal = todo.pop()
        cs, ts = c[part], goal[part]
        _, first = np.unique(cs, return_index=True)    # a node moves once
        cs, ts = cs[first], ts[first]
        G = collapse(F, cs, ts)
        near = np.unique(np.r_[cs, ts])
        if _sound(F, n_nodes, near) and _sound(G, n_nodes, near):    # sound there before, and still after
            F, done = G, done + len(part)
        elif len(part) > 1:
            todo += [(part[: len(part) // 2], goal), (part[len(part) // 2:], goal)]
        elif goal is to:                               # one sliver on its own: onto the far end instead
            todo.append((part, other))
    return np.r_[rest, F], done, int(_no_area(V, F, tol).sum())        # slivers lie only among the faces worked on


ROUNDS = 6               # mend_slivers: times the set of slivers and their neighbours is taken again


def _no_area(V, F, tol):
    """Faces whose height over their longest edge is at most tol, and which are not a single point."""
    P = V[F]
    longest = np.linalg.norm(P - np.roll(P, -1, axis=1), axis=2).max(1)
    height = np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) / np.maximum(longest, 1e-300)
    return (height <= tol) & (longest > 0)


def _mend(V, F, tol, n_nodes, passes, keys):
    """The passes of mend_slivers over a set of faces: (faces, number merged). keys: every edge of the whole surface
    (smaller node x n_nodes + larger). A mend adds the edge from the sliver's middle node to the far corner of its
    neighbour; where that edge is there already, the mend would put four faces on one edge and open the surface
    (the Enyaq, 2026-12-14), so that sliver is left."""
    done = 0
    added = np.zeros(0, np.int64)
    for _ in range(passes):
        P = V[F]
        e = np.stack([P[:, 1] - P[:, 0], P[:, 2] - P[:, 1], P[:, 0] - P[:, 2]], 1)          # edge k runs from corner k to k+1
        L = np.linalg.norm(e, axis=2)
        long = np.argmax(L, axis=1)
        idx = np.arange(len(F))
        height = np.linalg.norm(np.cross(e[:, 0], -e[:, 2]), axis=1) / np.maximum(L[idx, long], 1e-300)
        flat = (height <= tol) & (L.max(1) > 0)
        thin = np.flatnonzero(flat)
        if not len(thin):
            break
        a, b, c = F[idx, long], F[idx, (long + 1) % 3], F[idx, (long + 2) % 3]      # long edge a -> b, third node c
        key = (F * n_nodes + np.roll(F, -1, axis=1)).ravel()                     # every directed edge, as one number
        order = np.argsort(key, kind="stable")
        want = b[thin] * n_nodes + a[thin]                                       # the face across runs b -> a
        at = np.searchsorted(key[order], want)
        at = np.minimum(at, len(key) - 1)
        hit = key[order][at] == want
        single = hit & ((at + 1 >= len(key)) | (key[order][np.minimum(at + 1, len(key) - 1)] != want))
        n = np.where(single, order[at] // 3, -1)
        ok = (n >= 0)
        ok[ok] &= ~flat[n[ok]]                                                   # a neighbour that is itself a sliver waits
        s, n = thin[ok], n[ok]
        taken = np.zeros(len(F), int)
        np.add.at(taken, np.r_[s, n], 1)
        free = (taken[s] == 1) & (taken[n] == 1)
        s, n = s[free], n[free]
        if not len(s):
            break
        k = np.argmax((F[n] == b[s][:, None]) & (np.roll(F[n], -1, axis=1) == a[s][:, None]), axis=1)
        d = F[n, (k + 2) % 3]
        cd = np.minimum(c[s], d) * n_nodes + np.maximum(c[s], d)
        at = np.minimum(np.searchsorted(keys, cd), len(keys) - 1)       # keys come sorted from np.unique
        fresh = (keys[at] != cd) & ~np.isin(cd, added) & (c[s] != d)
        _, first = np.unique(cd, return_index=True)            # two mends making the same edge: the first only
        once = np.zeros(len(cd), bool)
        once[first] = True
        ok = fresh & once
        s, n, d, cd = s[ok], n[ok], d[ok], cd[ok]
        if not len(s):
            break
        added = np.r_[added, cd]
        new = np.r_[np.c_[b[s], c[s], d], np.c_[c[s], a[s], d]]
        mask = np.ones(len(F), bool)
        mask[s] = mask[n] = False
        F = np.r_[F[mask], new]
        done += len(s)
    return F, done


BLUNT_BACK = .7          # a face looks backwards when its normal is within about 45 degrees of straight back
BLUNT_LONG = 6.0         # a blunt trailing edge is a strip of such faces at least this many times longer than it is thick
BLUNT_THIN = .03         # ... and no thicker than this share of the model's largest side
TAPER = 6.0              # the taper runs forward this many base thicknesses: a trailing-edge angle near 10 degrees


def blunt_edges(V, F):
    """Blunt trailing edges, as models made for printing have: strips of faces that look backwards (-x), long and thin
    across the stream. Returns one dict per strip: faces, centre c, long axis a, thin axis s (both across the stream),
    thickness and length."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    area = np.linalg.norm(n, axis=1)
    back = np.flatnonzero((n[:, 0] < -BLUNT_BACK * area) & (area > 0))
    if not len(back):
        return []
    E = np.sort(F[back][:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    f = np.repeat(np.arange(len(back)), 3)
    key = E[:, 0] * (len(V) + 1) + E[:, 1]
    o = np.argsort(key, kind="stable")
    same = np.flatnonzero(key[o][1:] == key[o][:-1])
    link = coo_matrix((np.ones(len(same)), (f[o][same], f[o][same + 1])), shape=(len(back), len(back)))
    _, lab = connected_components(link, directed=False)
    size = float(np.ptp(V, axis=0).max())
    out = []
    for j in np.unique(lab):
        faces = back[lab == j]
        P = V[np.unique(F[faces])][:, 1:]                       # across the stream: y and z
        if len(P) < 3:
            continue
        c = P.mean(0)
        w, U = np.linalg.eigh(np.cov((P - c).T))
        a, s = U[:, 1], U[:, 0]
        length, thick = np.ptp((P - c) @ a), np.ptp((P - c) @ s)
        if thick > 0 and length >= BLUNT_LONG * thick and thick <= BLUNT_THIN * size:
            out.append(dict(faces=faces, c=np.r_[0.0, c], a=np.r_[0.0, a], s=np.r_[0.0, s], thickness=float(thick), length=float(length)))
    return out


AHEAD, SLIM = 10.0, 5.0      # a wing: so many thicknesses of its edge ahead of it, the solid is at most this many thick
WING_LONG = .02              # ... and the edge is at least this share of the model's largest side long


def wing_edges(V, F, edges=None):
    """Those of `blunt_edges` with a wing or fin ahead of them. Looked through across the edge at five places along it, AHEAD
    thicknesses forward, a wing is thin there; a strut or a fairing has ended already, and a step in a fuselage is thick."""
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    edges = blunt_edges(V, F) if edges is None else edges
    size = float(np.ptp(V, axis=0).max())
    edges = [e for e in edges if e["length"] >= WING_LONG * size]
    if not edges:
        return []
    low, high, out = V[F].min(1), V[F].max(1), []
    for e in edges:
        P, t = V[np.unique(F[e["faces"]])], e["thickness"]
        a, b = P.min(0) - SLIM * t, P.max(0) + [(AHEAD + SLIM) * t, SLIM * t, SLIM * t]
        G = F[((low <= b) & (high >= a)).all(1)]                  # the faces that can matter
        u, h = (P - e["c"]) @ e["a"], (P - e["c"]) @ e["s"]
        o = np.argsort(u)
        near = V[G] - e["c"]
        Gu, Gh = near @ e["a"], near @ e["s"]
        thin = 0
        for q in u.min() + np.ptp(u) * np.array([.1, .3, .5, .7, .9]):
            x, mid = np.interp(q, u[o], P[o, 0]) + AHEAD * t, np.interp(q, u[o], h[o])
            du, dx = Gu - q, V[G, 0] - x
            f = np.flatnonzero((du.min(1) <= 0) & (du.max(1) >= 0) & (dx.min(1) <= 0) & (dx.max(1) >= 0))
            du, dx = du[f], dx[f]
            w = np.stack([du[:, 1] * dx[:, 2] - du[:, 2] * dx[:, 1], du[:, 2] * dx[:, 0] - du[:, 0] * dx[:, 2],
                          du[:, 0] * dx[:, 1] - du[:, 1] * dx[:, 0]], 1)
            s = w.sum(1)
            on = (s != 0) & ((w * np.sign(s)[:, None]) >= 0).all(1)
            z = (w[on] * Gh[f[on]]).sum(1) / s[on] - mid       # where the line passes through the surface
            over, under = z[z >= 0], z[z < 0]
            thin += len(over) > 0 and len(under) > 0 and over.min() - under.max() <= SLIM * t
        if thin >= 3:
            out.append(e)
    return out


def sharpen_edges(V, F, edges=None, taper=TAPER):
    """Blunt trailing edges made sharp, as on the real wing: over `taper` base thicknesses ahead of each edge the wing thins
    towards its middle line, down to nothing at the edge, and the base's upper and lower lips are joined. The rest of the
    surface does not move. Returns (V, F, number of edges sharpened, notes). The surface stays closed when the lips' nodes
    pair up across the base, as in models exported from CAD; nodes that do not are merged where they can be."""
    from scipy.spatial import cKDTree
    V, F = np.asarray(V, float).copy(), np.asarray(F, np.int64)
    edges = wing_edges(V, F) if edges is None else edges
    notes, done = [], 0
    size = float(np.ptp(V, axis=0).max())
    for e in edges:
        nodes = np.unique(F[e["faces"]])
        B = V[nodes]
        u = (B - e["c"]) @ e["a"]                                # along the edge
        o = np.argsort(u)
        u, xe, mid = u[o], B[o, 0], ((B - e["c"]) @ e["s"])[o]
        t = e["thickness"]
        reach = taper * t
        x_at = lambda q: np.interp(q, u, xe)                    # the edge's x, and its middle line, along the edge
        m_at = lambda q: np.interp(q, u, mid)
        q = (V - e["c"]) @ e["a"]
        d = V[:, 0] - x_at(q)                                     # how far ahead of the edge
        h = (V - e["c"]) @ e["s"] - m_at(q)                      # how far from the middle line
        near = (q >= u[0] - 1e-9 * size) & (q <= u[-1] + 1e-9 * size) & (d > -t) & (d < reach) & (np.abs(h) < 3 * t)
        near[nodes] = True
        k = np.clip(d[near] / reach, 0, 1)                       # 0 at the edge, 1 where the taper starts
        V[near] -= ((1 - k) * h[near])[:, None] * e["s"]
        V[nodes, 0] = x_at(q[nodes])                             # the base's nodes onto one line
        done += 1
    if not done:
        return V, F, 0, ["No blunt trailing edges were found"]
    tree = cKDTree(V)                                            # join the lips: nodes now in the same place
    pairs = tree.query_pairs(1e-7 * size, output_type="ndarray")
    if len(pairs):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        _, lab = connected_components(coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(V), len(V))), directed=False)
        first = np.full(lab.max() + 1, -1)
        first[lab[::-1]] = np.arange(len(V))[::-1]
        F = first[lab][F]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]
    keep = np.ones(len(F), bool)                                 # a face and its back-to-back twin both go: they enclose nothing
    s_ = np.sort(F, axis=1)
    _, inv, cnt = np.unique(s_, axis=0, return_inverse=True, return_counts=True)
    keep &= cnt[inv.ravel()] == 1
    F = F[keep]
    V, F, merged, left = mend_slivers(V, F)
    used, F = np.unique(F, return_inverse=True)
    V, F = V[used], F.reshape(-1, 3)
    notes.append(f"Sharpened {done} blunt trailing edge{'s' if done > 1 else ''}, each tapered over {taper:g} times its thickness")
    if left:
        notes.append(f"{left} faces with no area were left where the lips did not pair up")
    return V, F, done, notes


def import_model(mid, path, unit="m", progress=lambda x, stage=None: None):
    """Returns (model, warnings). progress(share, stage) names each stage as it begins. A mesh is thinned on the way in
    only when getting it ready would take longer than loadtime.LIMIT on this computer, and only as far as that needs."""
    from . import loadtime, simplify
    path = Path(path)
    if path.suffix.lower() in cad.CAD_TYPES:
        progress(0, "Reading")
        return _import_cad(mid, path, .001 if path.suffix.lower() in KNOWN_UNIT else UNITS[unit])
    warn = []
    progress(0, "Reading")
    if path.suffix.lower() == ".3mf":
        from . import threemf
        m = trimesh.Trimesh(*threemf.read(path, lambda x: progress(.4 * x)), process=False)
        unit = "m"
    else:
        m = trimesh.load(path, force="mesh")
    if not isinstance(m, trimesh.Trimesh) or len(m.faces) == 0:
        raise ValueError(f"{path.name} holds no surface that can be read")
    n0, most = len(m.faces), loadtime.most_faces()
    if loadtime.estimate(n0) > loadtime.LIMIT:
        progress(.4, f"Simplifying {n0:,} faces to about {most:,}, so it loads within {loadtime.LIMIT:.0f} s")
        V, F, d = simplify.thin(np.asarray(m.vertices, float), np.asarray(m.faces, np.int64), most)
        m = trimesh.Trimesh(V, F, process=False)
        warn.append(f"The file has {n0:,} faces, which would take about {loadtime.estimate(n0):.0f} s to get ready. They were reduced "
                    f"to {len(F):,}, and no surface moved by more than about {d * UNITS[unit] * 1000:.2g} mm")
    progress(.5, "Joining")
    m.merge_vertices(merge_tex=True, merge_norm=True)
    progress(.55, "Repairing")
    F = np.asarray(m.faces, np.int64)
    keep = ~copies(F) & (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])
    n_copies, n_points = int(copies(F).sum()), int(((F[:, 0] == F[:, 1]) | (F[:, 1] == F[:, 2]) | (F[:, 2] == F[:, 0])).sum())
    V, F, n_slivers, n_left = mend_slivers(np.asarray(m.vertices, float), F[keep])
    m = trimesh.Trimesh(V, F, process=False)
    m.remove_unreferenced_vertices()
    progress(.7, "Checking the surface")
    if n_copies:
        warn.append(f"Removed {n_copies:,} faces that were exact copies of others")
    if n_points:                                                  # a corner repeated: no real edges, so nothing hangs on them
        warn.append(f"Removed {n_points:,} faces whose corners repeat the same point")
    if n_slivers:
        warn.append(f"Merged {n_slivers:,} faces with no area into their neighbours, so the surface stays closed")
    if n_left:
        warn.append(f"Left {n_left:,} faces with no area that could not be merged cleanly")
    if not m.is_winding_consistent:
        warn.append("Some faces pointed the wrong way and were turned round")
    if not m.is_watertight:
        warn.append("The shape has holes or open edges, so it is treated as thin sheets. Auto, under Simplify, can close them")
    trimesh.repair.fix_normals(m, multibody=True)
    V = np.asarray(m.vertices) * UNITS[unit]
    c = (V.min(0) + V.max(0)) / 2
    out = Model(mid, path.stem, V - c, np.asarray(m.faces))
    progress(.75, "Finding the front")
    h = heading(out.V, out.F)
    said = {"jet": "a jet, its point first", "aircraft": "an aircraft, its tail at the back",
            "vehicle": "a vehicle, its more tapered end first"}
    moved = (h.front is not None and h.front[0] < .5) or (h.up is not None and h.up[2] < .99)
    if moved:
        out = turned(out, facing(h.front if h.front is not None else (1, 0, 0), h.up))
    if h.kind != "none":
        if h.sure:
            if moved:
                warn.append(f"Turned to face forward as {said[h.kind]}. If that is wrong, choose another front under Front and size")
        else:
            warn.append(FrontUnsure(f"Front not certain: guessed as {said[h.kind]}. The arrow shows it; keep it or choose another"))
    return out, warn


def _import_child(q, mid, path, unit):
    from .procs import SAYS
    try:
        m, warn = import_model(mid, path, unit, lambda x, stage=None: q.put((SAYS, x, stage)))
        q.put((SAYS, .8, "Looking for symmetry"))
        q.put(("ok", m, warn, find_symmetry(m)))
    except MemoryError:
        q.put(("error", "it needs more memory than this computer has"))
    except Exception as e:                                        # damaged files fail in many ways: the window says how
        q.put(("error", str(e)))


def import_apart(mid, path, unit="m", progress=lambda x, stage=None: None, stop=lambda: False):
    """(model, warnings, find_symmetry) from a helper process. The library that thins a mesh lets no other thread of its
    process run meanwhile (measured 2026-12-15: 5 ticks of 900), so in the program itself it froze the window."""
    from . import procs
    got = procs.apart(_import_child, (mid, str(path), unit), stop=stop, progress=progress)
    if got[0] == "error":
        raise ValueError(got[1])
    return got[1:]


def _import_cad(mid, path, scale):
    shape = cad.read(path)
    V = cad.pieces(shape, 1e9, .2).V
    m = Model(mid, path.stem, **_pieces(shape, scale, (V.min(0) + V.max(0)) / 2))
    return m, [] if m.mesh().is_watertight else ["The shape has holes or open edges, so it is treated as thin sheets"]


def repair(m: Model):
    if m.cad and m.mesh().is_watertight:
        return m
    t = trimesh.Trimesh(m.V, m.F, process=True)
    t.update_faces(t.unique_faces() & t.nondegenerate_faces())
    trimesh.repair.fill_holes(t)
    trimesh.repair.fix_normals(t, multibody=True)
    t.remove_unreferenced_vertices()
    return _carry(m, t)


def _carry(m: Model, t: trimesh.Trimesh):
    """New mesh, keeping locks and stacks from the nearest old nodes and faces."""
    from scipy.spatial import cKDTree
    V, F = np.asarray(t.vertices, float), np.asarray(t.faces)
    d, i = cKDTree(m.V).query(V)
    locked = m.locked[i] & (d < 1e-6 * max(m.size(), 1e-9))
    _, k = cKDTree(m.V[m.F].mean(1)).query(V[F].mean(1))
    return m.edited(V=V, F=F, locked=locked, **m.of(k))


# ---------------------------------------------------------------- editing

def morph(m: Model, nodes, delta, reach=0.0, rigid=False):
    """Move nodes by delta. Nodes within reach follow; locked nodes never move.

    They follow along the smoothest bend, or with rigid by turning small parts without stretching them.
    """
    nodes = np.asarray(nodes, int)
    delta = np.broadcast_to(np.asarray(delta, float), (len(nodes), 3))
    if m.mirror is not None and len(nodes):
        if (mirror_nodes(m, nodes) < 0).any():
            return _twin(m, lambda x: morph(x, nodes, delta, reach, rigid), m.V[nodes])
        nodes, delta = both_moves(m, nodes, delta)
    free = ~m.locked[nodes]
    nodes, delta = nodes[free], delta[free]
    if len(nodes) == 0:
        return m
    if m.cad and reach <= 0:
        try:
            return _move_solid(m, nodes, delta)
        except cad.NotSolid:
            pass
    V = m.V.copy()
    if reach <= 0:
        V[nodes] += delta
        return m.edited(V=V)
    from scipy.spatial import cKDTree
    d, _ = cKDTree(m.V[nodes]).query(m.V)
    free = (d < reach) & ~m.locked
    free[nodes] = False
    known = np.ones(len(V), bool)
    known[free] = False
    move = np.zeros_like(V)
    move[nodes] = delta
    if free.any():
        # smoothest displacement (biharmonic) between the moved, locked and distant nodes
        e = np.concatenate([m.F[:, [0, 1]], m.F[:, [1, 2]], m.F[:, [2, 0]]])
        e = np.unique(np.sort(e, 1), axis=0)
        w = 1 / np.maximum(np.linalg.norm(m.V[e[:, 0]] - m.V[e[:, 1]], axis=1), 1e-12)
        n = len(V)
        A = sp.coo_matrix((np.r_[w, w], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), (n, n)).tocsr()
        deg = np.asarray(A.sum(1)).ravel()
        L = sp.diags(1 / np.maximum(deg, 1e-12)) @ (sp.diags(deg) - A)
        K = (L.T @ L + 1e-9 * sp.identity(n)).tocsr()
        rhs = -K[free][:, known] @ move[known]
        move[free] = np.asarray(spl.spsolve(K[free][:, free].tocsc(), rhs)).reshape(-1, 3)
        if rigid:
            move = _as_rigid(m, move, free)
    if m.mirror is not None:                           # the triangles of the two halves may run differently
        twin = mirror_nodes(m, np.arange(len(V)))
        move = np.where((twin >= 0)[:, None], (move + reflect(m.mirror, move[twin], True)) / 2, move)
    move[m.locked] = 0
    return m.edited(V=V + move)


def _as_rigid(m, move, free, rounds=12):
    """As-rigid-as-possible shape (Sorkine and Alexa 2007): turn each node's surroundings, then fit the free nodes."""
    V, n = m.V, len(m.V)
    t = V[m.F]
    i, j, w = [], [], []
    for a in range(3):                                 # cotangent weights, kept positive
        p, q, r = t[:, a], t[:, (a + 1) % 3], t[:, (a + 2) % 3]
        u, v = p - r, q - r
        c = np.clip((u * v).sum(1) / np.maximum(np.linalg.norm(np.cross(u, v), axis=1), 1e-30), .02, 50) / 2
        i += [m.F[:, a], m.F[:, (a + 1) % 3]]
        j += [m.F[:, (a + 1) % 3], m.F[:, a]]
        w += [c, c]
    i, j, w = map(np.concatenate, (i, j, w))
    A = sp.coo_matrix((w, (i, j)), (n, n)).tocsr()
    L = sp.diags(np.asarray(A.sum(1)).ravel()) - A
    solve = spl.factorized(L[free][:, free].tocsc())
    P, e = V + move, V[i] - V[j]
    known = ~free
    for _ in range(rounds):
        S = np.zeros((n, 3, 3))
        np.add.at(S, i, w[:, None, None] * e[:, :, None] * (P[i] - P[j])[:, None, :])
        U, _, Vt = np.linalg.svd(S)
        d = np.sign(np.linalg.det(np.einsum("nji,nkj->nik", Vt, U)))
        Vt = Vt.copy()
        Vt[:, 2] *= d[:, None]
        R = np.einsum("nji,nkj->nik", Vt, U)
        b = np.zeros((n, 3))
        np.add.at(b, i, w[:, None] / 2 * np.einsum("nij,nj->ni", R[i] + R[j], e))
        rhs = b[free] - L[free][:, known] @ P[known]
        P[free] = np.stack([solve(rhs[:, a]) for a in range(3)], 1)
    return P - V


def merge_close(m: Model, distance, nodes=None):
    """Join nodes in groups no wider than a distance. Locked nodes keep their place.

    A group is put back where joining it would turn a face over, or tear a closed shape open. So the surface stays whole
    and the right way out, however large the distance is.
    """
    from scipy.spatial import cKDTree
    pick = np.arange(len(m.V)) if nodes is None or not len(nodes) else both_nodes(m, nodes)
    if len(pick) < 2 or distance <= 0:
        return m
    some = pick[:: max(1, len(pick) // 2000)]
    near = cKDTree(m.V[pick])
    if near.query_ball_point(m.V[some], distance, return_length=True).mean() > 400:
        raise ValueError("That distance would join hundreds of nodes into one. Use a shorter distance, or Simplify, which keeps the shape")
    C, R, W, hold = m.V[pick].copy(), np.zeros(len(pick)), np.ones(len(pick)), m.locked[pick].copy()      # centre, radius and size of each group
    lead, live = np.arange(len(pick)), np.arange(len(pick))
    for _ in range(60):                                # the nearest groups join first, as long as the result is narrow enough
        tree = cKDTree(C[live])
        d, j = tree.query(C[live], k=min(8, len(live)), distance_upper_bound=distance * (1 + 1e-9))
        if len(live) < 2:
            break
        i = np.repeat(np.arange(len(live)), d.shape[1])
        d, j = d.ravel(), j.ravel()
        ok = np.isfinite(d) & (i != j)
        i, j, d = live[i[ok]], live[j[ok]], d[ok]
        ok = (d + R[i] + R[j] <= distance * (1 + 1e-9)) & ~(hold[i] & hold[j] & (d > 0))
        i, j, d = i[ok], j[ok], d[ok]
        if not len(i):
            break
        o = np.lexsort((np.maximum(i, j), np.minimum(i, j), d))
        best = np.full(len(C), len(o))
        pair = np.minimum(i, j) * len(C) + np.maximum(i, j)
        _, first = np.unique(pair[o], return_index=True)
        o = o[np.sort(first)]
        rank = np.arange(len(o))
        np.minimum.at(best, i[o], rank)
        np.minimum.at(best, j[o], rank)
        o = o[(best[i[o]] == rank) & (best[j[o]] == rank)]
        a, b = np.minimum(i[o], j[o]), np.maximum(i[o], j[o])
        a, b = np.where(hold[b], b, a), np.where(hold[b], a, b)
        new = np.where(hold[a][:, None], C[a], (C[a] * W[a][:, None] + C[b] * W[b][:, None]) / (W[a] + W[b])[:, None])
        R[a] = np.maximum(np.linalg.norm(new - C[a], axis=1) + R[a], np.linalg.norm(new - C[b], axis=1) + R[b])
        C[a], W[a] = new, W[a] + W[b]
        lead[b] = a
        live = np.setdiff1d(live, b, assume_unique=True)
    while (lead[lead] != lead).any():
        lead = lead[lead]
    if (lead == np.arange(len(lead))).all():
        return m
    to = np.arange(len(m.V))
    to[pick] = pick[lead]
    group = np.full(len(m.V), -1)
    group[pick] = lead
    group[np.isin(group, np.nonzero(np.bincount(lead, minlength=len(pick)) < 2)[0])] = -1
    _, n0, a0 = face_geometry(m.V, m.F)
    whole = _whole(m.F)
    at = m.V.copy()
    at[pick] = C
    for _ in range(40):
        V = np.where((to == np.arange(len(to)))[:, None] & (group >= 0)[:, None], at, m.V)
        F = to[m.F]
        ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])
        _, n1, a1 = face_geometry(V, F)
        bad = np.unique(m.F[ok & (a0 > 0) & ((n0 * n1).sum(1) < .2)])
        if whole:                                      # faces that came to lie back to back go together, then nothing may be open
            s, c = np.unique(np.sort(F[ok], 1), axis=0, return_inverse=True, return_counts=True)[1:]
            ok[np.nonzero(ok)[0][c[s.reshape(-1)] == 2]] = False
            e = np.sort(np.concatenate([F[ok][:, [0, 1]], F[ok][:, [1, 2]], F[ok][:, [2, 0]]]), 1)
            k, c = np.unique(e, axis=0, return_counts=True)
            bad = np.union1d(bad, np.nonzero(np.isin(to, k[c != 2]))[0])
        undo = np.unique(group[bad])
        undo = undo[undo >= 0]
        if not len(undo):
            if not ok.any():
                raise ValueError("That distance is larger than the whole shape")
            if whole and not _whole(F[ok]):
                break
            return _compact(m, V, F[ok], np.nonzero(ok)[0], m.locked)
        back = np.isin(group, undo)
        to[back], group[back] = np.nonzero(back)[0], -1
    raise ValueError("Nodes cannot be joined at that distance without damaging the surface. Use Simplify, which keeps the shape")


def _whole(F):
    """Whether every edge lies between two faces that run along it in opposite directions."""
    n = int(F.max()) + 1 if len(F) else 0
    a, b = F.ravel(), np.roll(F, -1, 1).ravel()
    k, r = np.sort(a * n + b), np.sort(b * n + a)
    return bool(len(F)) and not (k[1:] == k[:-1]).any() and np.array_equal(k, r)


def merge_nodes(m: Model, nodes):
    """Join the chosen nodes into one, at a locked node if there is one, else at their centre."""
    nodes = np.unique(np.asarray(nodes, int))
    if len(nodes) < 2:
        return m
    if m.mirror is not None:
        return _twin(m, lambda x: merge_nodes(x, nodes), m.V[nodes])
    lock = nodes[m.locked[nodes]]
    V = m.V.copy()
    keep = lock[0] if len(lock) else nodes[0]
    if not len(lock):
        V[keep] = m.V[nodes].mean(0)
    F = np.where(np.isin(m.F, nodes), keep, m.F)
    ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])
    return _compact(m, V, F[ok], np.nonzero(ok)[0], m.locked)


def _compact(m, V, F, src, locked):
    """A mesh with these faces, each made from the old one that src names, and only the nodes they use."""
    used = np.unique(F)
    idx = np.full(len(V), -1)
    idx[used] = np.arange(len(used))
    return m.edited(V=V[used], F=idx[F], locked=locked[used], **m.of(src))


def delete_faces(m: Model, faces):
    if m.mirror is not None:
        faces = both_faces(m, faces)
    if m.cad:
        m = m.edited()
    ok = np.ones(len(m.F), bool)
    removed = np.unique(np.asarray(faces, int))
    ok[removed] = False
    if not ok.any():
        raise ValueError("A model needs at least one face")
    if not len(removed):
        return m
    pair, _, _, rimf = _adjacency(m)
    selected = np.zeros(len(m.F), bool)
    selected[removed] = True
    linked = pair[selected[pair].all(1)]
    graph = sp.coo_matrix((np.ones(2 * len(linked)), (np.r_[linked[:, 0], linked[:, 1]], np.r_[linked[:, 1], linked[:, 0]])),
                          (len(m.F), len(m.F)))
    labels = sp.csgraph.connected_components(graph, directed=False)[1]
    from scipy.spatial import cKDTree
    from .parts import _filled

    caps, sources = [], []
    for component in np.unique(labels[removed]):
        faces_in_patch = removed[labels[removed] == component]
        borders = np.isin(pair, faces_in_patch).sum(1) == 1
        if not borders.any() or np.isin(faces_in_patch, rimf).any():
            continue                                   # a whole closed part, or a patch on an open sheet's rim: no hole to close
        patch = m.F[faces_in_patch]
        tri = m.V[patch]
        normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        normal = normals.sum(0)
        length = np.linalg.norm(normal)
        if length < 1e-9 * np.linalg.norm(normals, axis=1).sum():
            raise ValueError("The deleted area cannot be capped with its existing boundary")
        try:
            cap = _filled(m.V, patch, normal / length)
        except ValueError as e:
            raise ValueError("The deleted area cannot be capped with its existing boundary") from e
        if cap is patch:
            raise ValueError("The deleted area cannot be capped with its existing boundary")
        nearest = cKDTree(tri.mean(1)).query(m.V[cap].mean(1))[1]
        caps.append(cap)
        sources.append(faces_in_patch[nearest])
    F = np.vstack([m.F[ok], *caps]) if caps else m.F[ok]
    src = np.concatenate([np.nonzero(ok)[0], *sources]) if sources else np.nonzero(ok)[0]
    return _compact(m, m.V, F, src, m.locked)


def extrude(m: Model, faces, distance):
    """Push faces out along their average normal, adding side walls."""
    faces = np.asarray(faces, int)
    t = m.V[m.F[faces]]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]).sum(0)
    n = n / max(np.linalg.norm(n), 1e-15)
    if m.cad:
        try:
            p = solid_parts(m, faces)
            shape = cad.pushed(solid_of(m), p, n * distance / m.cad["scale"])
            free = replace(m, locked=np.zeros(len(m.V), bool)) if not m.locked.any() else m
            new = _resolid(free, shape)
            if m.mirror is not None:                   # push the opposite faces too, unless these are their own image
                q = mirror_faces(m, faces)
                if not np.array_equal(np.unique(q), np.unique(faces)):
                    c = reflect(m.mirror, t.mean(1))
                    i = _faces_at(new, c, reflect(m.mirror, n, True))
                    new = extrude(replace(new, mirror=None), whole_parts(new, i), distance)
            return replace(new, mirror=m.mirror)
        except cad.NotSolid:
            m = m.edited()
    if m.mirror is not None:
        return _twin(m, lambda x: extrude(x, faces, distance), t.mean(1))
    f = m.F[faces]
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    s = {tuple(x) for x in e}
    rim = np.array([x for x in s if (x[1], x[0]) not in s])
    used = np.unique(f)
    new = np.full(len(m.V), -1)
    new[used] = len(m.V) + np.arange(len(used))
    V = np.vstack([m.V, m.V[used] + n * distance])
    F = m.F.copy()
    closed = m.mesh().is_watertight
    F[faces] = new[f]
    side = np.concatenate([np.stack([rim[:, 0], rim[:, 1], new[rim[:, 1]]], 1),
                           np.stack([rim[:, 0], new[rim[:, 1]], new[rim[:, 0]]], 1)])
    parts = [F, side]
    extra = len(side)
    if not closed:                                # a sheet becomes a solid: keep its underside
        parts.append(f[:, ::-1])
        extra += len(f)
    F = np.concatenate(parts)
    return _compact(m, V, F, np.r_[np.arange(len(m.F)), np.full(extra, faces[0])], np.r_[m.locked, np.zeros(len(used), bool)])


def _faces_at(m, P, n):
    """The face under each point, among those that face along n."""
    t, fn, _ = face_geometry(m.V, m.F)
    i = np.nonzero(fn @ n > .999)[0]
    if not len(i):
        raise cad.NotSolid("The two halves differ there")
    near = [np.linalg.norm(trimesh.triangles.closest_point(t[i], np.tile(p, (len(i), 1))) - p, axis=1) for p in P]
    if max(x.min() for x in near) > 1e-5 * m.size():
        raise cad.NotSolid("The two halves differ there")
    return np.array([i[np.argmin(x)] for x in near])


def refine(m: Model, max_edge, faces=None):
    """Split triangles until no edge is longer than max_edge. The shape does not change.

    With faces, only the edges of those are split. That is meant for calculation, so a solid stays a solid.
    """
    V, F, lk, wire = m.V, m.F, m.locked, m.wire
    src = np.arange(len(F))
    todo = np.ones(len(F), bool) if faces is None else np.isin(src, faces)
    for _ in range(24):
        e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
        es, inv = np.unique(np.sort(e, 1), axis=0, return_inverse=True)
        inv = inv.ravel()
        long_ = np.linalg.norm(V[es[:, 0]] - V[es[:, 1]], axis=1) > max_edge
        long_ &= np.bincount(inv, np.tile(todo, 3), len(es)) > 0
        if not long_.any():
            break
        if len(F) > 400_000:
            raise ValueError("That would make more than 400,000 faces. Choose a longer edge")
        mid = np.full(len(es), -1)
        mid[long_] = len(V) + np.arange(long_.sum())
        V = np.vstack([V, V[es[long_]].mean(1)])
        lk = np.r_[lk, np.zeros(long_.sum(), bool)]
        if faces is not None and m.cad and len(wire):
            at = {tuple(x): y for x, y in zip(es[long_].tolist(), mid[long_].tolist())}
            wire = np.array([r for p, q, n in wire.tolist() for x in [at.get((min(p, q), max(p, q)))]
                             for r in ([[p, q, n]] if x is None else [[p, x, n], [x, q, n]])])
        a = mid[inv].reshape(3, -1).T              # midpoints on edges 01, 12, 20
        out, old = [], []
        cnt = (a >= 0).sum(1)
        ids = np.arange(len(F))

        def add(sel, *cols):
            out.append(np.stack(cols, 1))
            old.append(ids[sel])
        s = cnt == 0
        add(s, *F[s].T)
        s = cnt == 3
        (p, q, r), (x, y, z) = F[s].T, a[s].T
        for tri in ((p, x, z), (x, q, y), (z, y, r), (x, y, z)):
            add(s, *tri)
        for k in range(3):                         # rotate so the split edge is 01
            s = (cnt == 1) & (a[:, k] >= 0)
            p, q, r, x = F[s, k], F[s, (k + 1) % 3], F[s, (k + 2) % 3], a[s, k]
            add(s, p, x, r)
            add(s, x, q, r)
            s = (cnt == 2) & (a[:, k] < 0)          # edges 12 and 20 are split
            p, q, r = F[s, k], F[s, (k + 1) % 3], F[s, (k + 2) % 3]
            y, z = a[s, (k + 1) % 3], a[s, (k + 2) % 3]
            add(s, z, y, r)
            add(s, p, q, y)
            add(s, p, y, z)
        F, i = np.concatenate(out), np.concatenate(old)
        src, todo = src[i], todo[i]
    same = dict(V=V, F=F, locked=lk, **m.of(src))
    if faces is None:
        return m.edited(**same)
    return replace(m, opens=m.opens[src], wire=wire, part=m.part[src] if m.cad else None, **same)


def join_parts(m: Model, others=()):
    """Join overlapping closed parts (and other models) into one solid."""
    if m.cad and all(o.cad for o in others):
        k, s = m.cad["scale"], np.asarray(m.cad["shift"])
        bits = [x for o in (m, *others) for x in cad.solids(cad.moved(solid_of(o), o.cad["scale"] / k, s - np.asarray(o.cad["shift"]) * o.cad["scale"] / k))]
        if any(not cad.solids(solid_of(o)) for o in (m, *others)):
            raise ValueError("Only closed shapes can be joined. Try Repair first")
        return m if len(bits) < 2 else _resolid(m, cad.fuse(bits))
    parts = []
    for o in (m, *others):
        for p in o.mesh().split(only_watertight=False):
            if not p.is_watertight:
                raise ValueError("Only closed shapes can be joined. Try Repair first")
            if p.volume < 0:
                p.invert()
            parts.append(p)
    if len(parts) < 2:
        return m
    t = trimesh.boolean.union(parts, engine="manifold")
    big = replace(m, V=np.vstack([m.V] + [o.V for o in others]),
                  F=np.vstack([m.F] + [o.F + sum(len(q.V) for q in (m, *others)[:i + 1]) for i, o in enumerate(others)]),
                  locked=np.concatenate([m.locked] + [o.locked for o in others]),
                  face_stack=np.concatenate([m.face_stack] + [np.zeros(len(o.F), int) for o in others]),
                  face_dir=np.concatenate([m.face_dir] + [o.face_dir for o in others]), tags=np.vstack([m.tags] + [np.full((len(o.F), 2), -1) for o in others]))
    return _carry(big, t)


def put_inside(m: Model, other: Model):
    """Both models in one, where they stand, as separate parts that keep their own stacks. The result is a mesh."""
    if len(other.V) == 0:
        return m
    return m.edited(V=np.vstack([m.V, other.V]), F=np.vstack([m.F, other.F + len(m.V)]), locked=np.concatenate([m.locked, other.locked]),
                    face_stack=np.concatenate([m.face_stack, other.face_stack + len(m.stacks)]), face_dir=np.concatenate([m.face_dir, other.face_dir]),
                    stacks=[*m.stacks, *other.stacks], marks=[*m.marks, *other.marks],
                    groups=[*m.groups, *({**g, "parent": -1 if g["parent"] < 0 else g["parent"] + len(m.groups)} for g in other.groups)],
                    tags=np.vstack([m.tags, np.where(other.tags < 0, -1, other.tags + [len(m.groups), len(m.marks)])]))


def pieces(m: Model):
    """Number of the separate part each face belongs to. Parts are separate when they share no node."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    i, j = m.F[:, [0, 1]].ravel(), m.F[:, [1, 2]].ravel()
    return connected_components(coo_matrix((np.ones(len(i)), (i, j)), (len(m.V),) * 2), directed=False)[1][m.F[:, 0]]


def enclosed(m: Model):
    """Which faces belong to a part that sits wholly inside another closed part, where no wind reaches."""
    lab, out = pieces(m), np.zeros(len(m.F), bool)
    if lab.max(initial=0) == 0:
        return out
    ids = np.unique(lab)
    if len(ids) > 200:                                 # loose triangles, not parts
        return out
    order = np.argsort(lab, kind="stable")             # each part's faces in one pass, not one pass per part
    P = {i: m.V[np.unique(m.F[f])] for i, f in zip(ids, np.split(order, np.flatnonzero(np.diff(lab[order])) + 1))}
    box, shells = {i: (P[i].min(0), P[i].max(0)) for i in ids}, {}
    for i in ids:
        for j in ids:
            if i == j or (box[i][0] < box[j][0]).any() or (box[i][1] > box[j][1]).any():
                continue
            if j not in shells:
                shells[j] = trimesh.Trimesh(m.V, m.F[lab == j], process=False)
            shell = shells[j]
            if shell.is_watertight and shell.contains(P[i][:: max(1, len(P[i]) // 200)]).all():
                out |= lab == i
                break
    return out


def tidy(m: Model, edge):
    """Even out a stretched mesh: split long edges, join nodes that crowd together, and turn badly placed edges.

    Sharp edges, rims, borders between stacks and locked nodes stay where they are.
    """
    m = refine(m, edge * 4 / 3)
    for _ in range(25):
        n0 = len(m.F)
        m = _flip(_shorten(m, edge * .45, edge * 4 / 3), edge * 4 / 3)
        if len(m.F) == n0:
            break
    return m


def _fixed_nodes(m, pair, e, rim, n):
    keep, kind = m.locked.copy(), m.kinds()
    hard = ((n[pair[:, 0]] * n[pair[:, 1]]).sum(1) < np.cos(np.radians(8))) | (kind[pair[:, 0]] != kind[pair[:, 1]])
    keep[e[hard].ravel()] = True
    keep[rim.ravel()] = True
    return keep


def _shorten(m, shortest, longest):
    """Collapse short edges onto one end, where the surface around them is level and no face turns over."""
    _, n, a = face_geometry(m.V, m.F)
    pair, e, rim, _ = _adjacency(m)
    keep = _fixed_nodes(m, pair, e, rim, n)
    L = np.linalg.norm(m.V[e[:, 0]] - m.V[e[:, 1]], axis=1)
    todo = np.nonzero((L < shortest) & ~(keep[e[:, 0]] & keep[e[:, 1]]))[0]
    if not len(todo):
        return m
    near, at = [[] for _ in m.V], np.arange(len(m.V))
    for f, t in enumerate(m.F):
        for v in t:
            near[v].append(f)
    busy = np.zeros(len(m.V), bool)
    for k in todo[np.argsort(L[todo])]:
        p, q = e[k]
        if keep[p]:
            p, q = q, p                                # p goes, q stays
        ring = np.unique(m.F[near[p]])
        if keep[p] or busy[ring].any() or busy[q]:
            continue
        if len(np.intersect1d(ring, np.unique(m.F[near[q]]))) != 4:      # would fold the surface onto itself
            continue
        f = np.array([x for x in near[p] if q not in m.F[x]])
        t = m.V[np.where(m.F[f] == p, q, m.F[f])]
        c = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        if ((c * n[f]).sum(1) <= .9 * np.linalg.norm(c, axis=1)).any() or np.linalg.norm(t - m.V[q], axis=2).max() > longest:
            continue
        at[p] = q
        busy[ring] = True
    F = at[m.F]
    ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])
    return _compact(m, m.V, F[ok], np.nonzero(ok)[0], m.locked)


def _flip(m, longest, rounds=6):
    """Turn the shared edge of two level faces when the other diagonal gives better triangles (Delaunay)."""
    F, kind = m.F.copy(), m.kinds()
    for _ in range(rounds):
        t, n, a = face_geometry(m.V, F)
        pair, e, _, _ = _adjacency(replace(m, F=F))
        f, g = pair.T
        c, d = (F[f].sum(1) - e.sum(1)), (F[g].sum(1) - e.sum(1))
        V = m.V

        def cosat(p):
            u, v = V[e[:, 0]] - V[p], V[e[:, 1]] - V[p]
            return (u * v).sum(1) / np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-300)
        wide = np.arccos(np.clip(cosat(c), -1, 1)) + np.arccos(np.clip(cosat(d), -1, 1)) > np.pi + 1e-3
        level = (n[f] * n[g]).sum(1) > np.cos(np.radians(3))
        s = np.nonzero(wide & level & (kind[f] == kind[g]) & (m.face_dir[f] == m.face_dir[g]) & (c != d)
                       & (np.linalg.norm(V[c] - V[d], axis=1) <= longest))[0]
        have = {tuple(x) for x in np.sort(e, 1)}
        used, done = np.zeros(len(F), bool), 0
        for k in s:
            x, y = f[k], g[k]
            if used[x] or used[y] or tuple(sorted((c[k], d[k]))) in have:
                continue
            i = list(F[x]).index(c[k])
            p, q = F[x][(i + 1) % 3], F[x][(i + 2) % 3]      # x is (p, q, c) and y holds (q, p, d)
            new = np.array([[p, d[k], c[k]], [d[k], q, c[k]]])
            nn = np.cross(V[new[:, 1]] - V[new[:, 0]], V[new[:, 2]] - V[new[:, 0]])
            if ((nn @ n[x]) <= 1e-9 * a[x]).any():
                continue
            F[[x, y]] = new
            used[[x, y]] = True
            done += 1
        if not done:
            break
    return m.edited(F=F) if (F != m.F).any() else m


def edge_chain(m: Model, at):
    """Node pairs of the whole sharp edge that passes through one sharp node pair, up to its corners."""
    if m.cad:
        w = np.sort(m.wire[:, :2], 1)
        i = np.nonzero((w == np.sort(np.asarray(at, int))).all(1))[0]
        return m.wire[m.wire[:, 2] == m.wire[i[0], 2], :2] if len(i) else np.zeros((0, 2), int)
    e = sharp_edges(m)
    key = {tuple(sorted(x)): i for i, x in enumerate(e.tolist())}
    start = key.get(tuple(sorted(int(x) for x in at)))
    if start is None:
        return np.zeros((0, 2), int)
    near = {}
    for i, (a, b) in enumerate(e.tolist()):
        near.setdefault(a, []).append(i)
        near.setdefault(b, []).append(i)
    out, todo = {start}, [start]
    while todo:
        i = todo.pop()
        for v in e[i]:
            for j in near[v]:
                if j in out or len(near[v]) != 2:
                    continue
                p, q = e[i].sum() - v, e[j].sum() - v
                a, b = m.V[v] - m.V[p], m.V[q] - m.V[v]
                if a @ b > np.cos(CREASE) * np.linalg.norm(a) * np.linalg.norm(b):
                    out.add(j)
                    todo.append(j)
    return e[sorted(out)]


def sharp_edges(m: Model):
    """Node pairs where two faces meet at more than the crease angle."""
    _, n, _ = face_geometry(m.V, m.F)
    pair, e, _, _ = _adjacency(m)
    return e[(n[pair[:, 0]] * n[pair[:, 1]]).sum(1) < np.cos(CREASE)]


def _prism(a, b, ends, section):
    """A closed bar: a cross-section carried along the line a-b, and cut at each end by a plane (point, normal)."""
    from manifold3d import Manifold, Mesh64
    z = (b - a) / np.linalg.norm(b - a)
    P = [section + (((p - section) @ n) / (z @ n))[:, None] * z for p, n in ends]
    k = len(section)
    i, j = np.arange(k), (np.arange(k) + 1) % k
    fan = np.stack([np.zeros(k - 2, int), np.arange(1, k - 1), np.arange(2, k)], 1)
    F = np.vstack([np.stack([i, j, j + k], 1), np.stack([i, j + k, i + k], 1), fan[:, ::-1], fan + k])
    V = np.vstack(P)
    t = V[F]
    if np.einsum("ij,ij->", t[:, 0], np.cross(t[:, 1], t[:, 2])) < 0:
        F = F[:, ::-1]
    return Manifold(Mesh64(np.ascontiguousarray(V), np.ascontiguousarray(F, np.uint64)))


def round_some(m: Model, edges, nodes, radius, segments=48):
    """Round chosen sharp edges (node pairs) and corners (nodes) of a closed solid.

    Outside edges lose material and inside edges gain it. CAD solids get an exact radius. On a mesh
    each edge is cut to a circle that touches both faces beside it, and corners take the shape a
    ball leaves. Everything else, locked nodes included, stays put.
    """
    edges, nodes = np.asarray(edges, int).reshape(-1, 2), np.asarray(nodes, int)
    if not len(edges) and not len(nodes):
        raise ValueError("Select an edge or a corner first")
    if m.cad and len(edges) and not len(nodes):
        mid = m.V[edges].mean(1)
        if m.mirror is not None:
            mid = np.vstack([mid, reflect(m.mirror, mid)])
        return _resolid(m, _rounded(m, mid, radius))
    if m.mirror is not None:
        return _twin(m, lambda x: round_some(x, edges, nodes, radius, segments), m.V[np.r_[edges.ravel(), nodes]])
    from manifold3d import Manifold, Mesh64, OpType
    t = m.mesh()
    if not t.is_watertight:
        raise ValueError("Only closed shapes can be rounded. Try Repair first")
    solid = Manifold(Mesh64(np.ascontiguousarray(m.V, np.float64), np.ascontiguousarray(m.F, np.uint64)))
    _, n, _ = face_geometry(m.V, m.F)
    pair, e, _, _ = _adjacency(m)
    turn = {tuple(sorted(k)): (float(np.arccos(np.clip(n[p] @ n[q], -1, 1))), p, q) for k, (p, q) in zip(e.tolist(), pair)}
    chosen = {tuple(sorted(k)) for k in edges.tolist()}
    at, sharp = {}, {}
    for k, (w, _, _) in turn.items():
        for v in k:
            if w > CREASE:
                sharp.setdefault(v, []).append(k)
            if k in chosen:
                at.setdefault(v, []).append(k)
    take, give, tri = [], [], m.V[m.F]
    for k in sorted(chosen):
        if k not in turn or turn[k][0] <= CREASE:
            raise ValueError("A selected edge is not sharp")
        w, p, q = turn[k]
        a, b = m.V[k[0]], m.V[k[1]]
        z = (b - a) / np.linalg.norm(b - a)
        other = m.V[m.F[q].sum() - sum(k)]
        out = 1 if n[p] @ (other - a) < 0 else -1      # 1: an outside edge, -1: an inside one
        c = a - out * radius * (n[p] + n[q]) / (1 + n[p] @ n[q])
        s = np.linspace(0, w, max(5, int(np.ceil(w / (2 * np.pi) * segments)) + 1))
        arc = c + out * radius * (np.sin(w - s)[:, None] * n[p] + np.sin(s)[:, None] * n[q]) / np.sin(w)
        touch = arc[[0, -1]] + (b - a) / 2
        if max(np.linalg.norm(trimesh.triangles.closest_point(tri, np.tile(x, (len(tri), 1))) - x, axis=1).min() for x in touch) > .05 * radius:
            raise ValueError("The radius is larger than the faces beside an edge")
        ends = []
        for v, x, side in ((k[0], a, -1), (k[1], b, 1)):
            near = [j for j in at[v] if j != k]
            if len(near) == 1:
                o = side * (m.V[sum(near[0]) - v] - x)
                o /= np.linalg.norm(o)
                if o @ z > np.cos(CREASE):             # the edge goes on: cut halfway through the bend
                    ends.append((x, z + o))
                    continue
            probe = x + 1e-3 * radius * (side * z - .3 * out * (n[p] + n[q]))
            run_on = bool(t.contains([probe])[0]) != (out > 0)
            ends.append((x + side * z * (2 * radius if run_on else 0), z))
        (take if out > 0 else give).append(_prism(a, b, ends, np.vstack([a + out * 1e-3 * radius * (n[p] + n[q]), arc])))
    balls = []
    for v in {*at, *nodes.tolist()}:
        lone = v in nodes and v not in at
        if lone and v not in sharp:
            raise ValueError("A selected node is not on a sharp corner")
        if lone or (len(at[v]) > 2 and len(at[v]) == len(sharp[v])):
            r = max(turn[k][0] for k in sharp[v])
            balls.append(Manifold.sphere(1.05 * radius * np.tan(min(r, np.radians(170)) / 2) * np.sqrt(2), 32).translate(m.V[v]))
    res = solid
    if balls:
        ball = Manifold.sphere(radius, segments)
        small = solid.minkowski_difference(ball)
        if small.is_empty():
            raise ValueError("The radius is too large for this shape")
        take.append((solid - small.minkowski_sum(ball)) ^ Manifold.batch_boolean(balls, OpType.Add))
    if give:
        res = Manifold.batch_boolean([res, *give], OpType.Add)
    if take:
        res = Manifold.batch_boolean([res, *take], OpType.Subtract)
    out = res.to_mesh64()
    V = np.asarray(out.vert_properties)[:, :3]
    if not len(V):
        raise ValueError("The radius is too large for this shape")
    if m.locked.any():
        from scipy.spatial import cKDTree
        if (cKDTree(V).query(m.V[m.locked])[0] > 1e-7 * m.size()).any():
            raise ValueError("That would move a locked node. Unlock it, or use a smaller radius")
    return _carry(m, trimesh.Trimesh(V, np.asarray(out.tri_verts).astype(np.int64), process=True))


def _rounded(m, at, radius):
    k = m.cad["scale"]
    return cad.round_edges(solid_of(m), at / k + m.cad["shift"], radius / k, m.size() / k / 1500)


def round_edges(m: Model, radius, segments=16):
    """Round every outward edge: exactly on a solid, else by shrinking by the radius and growing by a ball."""
    from manifold3d import Manifold, Mesh
    if m.cad and cad.solids(solid_of(m)) and not m.locked.any():
        _, n, _ = face_geometry(m.V, m.F)
        pair, e, _, _ = _adjacency(m)
        far = m.V[m.F[pair[:, 1]].sum(1) - e.sum(1)] - m.V[e[:, 0]]
        out = ((n[pair[:, 0]] * n[pair[:, 1]]).sum(1) < np.cos(CREASE)) & ((far * n[pair[:, 0]]).sum(1) < 0)
        if not out.any():
            return m
        try:
            return _resolid(m, _rounded(m, m.V[e[out]].mean(1), radius))
        except ValueError:                             # the edges crowd each other: the ball method may still work
            pass
    t = m.mesh()
    if not t.is_watertight:
        raise ValueError("Only closed shapes can be rounded. Try Repair first")
    if m.locked.any():
        raise ValueError("Rounding moves every edge, so unlock all nodes first")
    solid = Manifold(Mesh(np.asarray(m.V, np.float32), np.asarray(m.F, np.uint32)))
    ball = Manifold.sphere(radius, segments)
    small = solid.minkowski_difference(ball)
    if small.is_empty():
        raise ValueError("The radius is too large for this shape")
    out = small.minkowski_sum(ball).to_mesh()
    t = trimesh.Trimesh(np.asarray(out.vert_properties)[:, :3], np.asarray(out.tri_verts), process=True)
    return _carry(m, t)


# ---------------------------------------------------------------- surface areas and tiles

def face_geometry(V, F):
    t = V[F]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a = np.linalg.norm(n, axis=1)
    return t, n / np.maximum(a, 1e-300)[:, None], a / 2


class Surface:
    """A model's faces made ready for finding what a ray hits, and nothing else."""

    def __init__(self, m: Model):
        from embreex import rtcore_scene
        from embreex.mesh_construction import TriangleMesh
        self.V, self.F = m.V, m.F
        self.t, self.n, self.area = face_geometry(m.V, m.F)
        a, b, k = m.F.ravel(), np.roll(m.F, -1, 1).ravel(), len(m.V) + 1
        self.open, self.size = not np.array_equal(np.sort(a * k + b), np.sort(b * k + a)), m.size()
        self.scene = rtcore_scene.EmbreeScene()
        TriangleMesh(self.scene, self.t.astype(np.float32))

    def hit(self, o, d):
        """First face hit by each ray, or -1."""
        if len(o) == 0:
            return np.zeros(0, int)
        return np.asarray(self.scene.run(o.astype(np.float32), np.ascontiguousarray(np.broadcast_to(d, o.shape)).astype(np.float32)), int)


def _adjacency(m: Model):
    """Pairs of faces sharing an edge, the edge's nodes, and edges with a single face."""
    e = np.concatenate([m.F[:, [0, 1]], m.F[:, [1, 2]], m.F[:, [2, 0]]])
    f = np.tile(np.arange(len(m.F)), 3)
    key = np.sort(e, 1)
    o = np.lexsort((key[:, 1], key[:, 0]))
    k, f = key[o], f[o]
    first = np.r_[True, (k[1:] != k[:-1]).any(1)]
    start = np.nonzero(first)[0]
    count = np.diff(np.r_[start, len(k)])
    s = start[count == 2]
    return np.stack([f[s], f[s + 1]], 1), k[s], k[start[count == 1]], f[start[count == 1]]


def areas(m: Model, crease=CREASE, kind=None):
    """Label faces by smooth area: no edge sharper than the crease inside, and one stack, or one of the kinds given per face."""
    kind = m.face_stack if kind is None else kind
    _, n, _ = face_geometry(m.V, m.F)
    pair, _, _, _ = _adjacency(m)
    ok = ((n[pair[:, 0]] * n[pair[:, 1]]).sum(1) > np.cos(crease)) & (kind[pair[:, 0]] == kind[pair[:, 1]])
    p = pair[ok]
    g = sp.coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), (len(m.F), len(m.F)))
    return sp.csgraph.connected_components(g, directed=False)[1]


def patches(m: Model):
    """(areas, crease) for choosing by hand. Where rounded edges and panel lines would run nearly the whole surface together,
    the crease is made finer until they no longer do."""
    first, (_, _, a) = None, face_geometry(m.V, m.F)
    for k in (CREASE,) if m.cad else (CREASE, np.radians(15), np.radians(8)):
        lab = areas(m, k, m.kinds())
        first = (lab, k) if first is None else first
        if np.bincount(lab, a).max() < .6 * a.sum():
            return lab, k
    return first


@dataclass
class TileMap:
    uv: np.ndarray            # (faces, 3, 2) position on the tiled sheet, m
    weight: np.ndarray        # per face: 1 = full relief, 0 = faded to flat
    seams: np.ndarray         # (n, 2) node pairs where the pattern cannot meet
    areas: np.ndarray


def tile_map(m: Model) -> TileMap:
    """Unfold each smooth area triangle by triangle, so tiles are never stretched.

    Where the unfolding does not close up, the edge is recorded as a seam. Relief fades
    to flat within one tile of seams and sharp edges.
    """
    from scipy.spatial import cKDTree
    t, n, a = face_geometry(m.V, m.F)
    lab = areas(m)
    pair, edge, rim, _ = _adjacency(m)
    same = lab[pair[:, 0]] == lab[pair[:, 1]]
    nb = [[] for _ in m.F]
    for i in np.nonzero(same)[0]:
        x, y = pair[i]
        nb[x].append((y, i))
        nb[y].append((x, i))
    # each face in its own plane: node 0 at the origin, node 1 along +x
    ex = t[:, 1] - t[:, 0]
    lx = np.linalg.norm(ex, axis=1)
    ex = ex / np.maximum(lx, 1e-300)[:, None]
    ey = np.cross(n, ex)
    d = t[:, 2] - t[:, 0]
    loc = np.zeros((len(m.F), 3, 2))
    loc[:, 1, 0] = lx
    loc[:, 2] = np.stack([(d * ex).sum(1), (d * ey).sum(1)], 1)
    uv = np.zeros_like(loc)
    done = np.zeros(len(m.F), bool)
    for r in range(lab.max() + 1 if len(lab) else 0):
        fs = np.nonzero(lab == r)[0]
        c = np.average(t[fs].mean(1), axis=0, weights=np.maximum(a[fs], 1e-300))
        s = fs[np.argmin(((t[fs].mean(1) - c) ** 2).sum(1))]
        # line the sheet up with the body's own x axis where possible
        ref = np.array([1., 0, 0]) if abs(n[s, 0]) < .9 else np.array([0, 1., 0])
        ux = ref - n[s] * (ref @ n[s])
        ux /= np.linalg.norm(ux)
        uy = np.cross(n[s], ux)
        ang = m.face_dir[s]
        ux, uy = ux * np.cos(ang) + uy * np.sin(ang), uy * np.cos(ang) - ux * np.sin(ang)
        uv[s] = np.stack([(t[s] - c) @ ux, (t[s] - c) @ uy], 1)
        done[s] = True
        q = deque([s])
        while q:
            f = q.popleft()
            for g, i in nb[f]:
                if done[g]:
                    continue
                p0, p1 = edge[i]
                fa, ga = m.F[f], m.F[g]
                A0, A1 = uv[f][fa == p0][0], uv[f][fa == p1][0]
                B0, B1 = loc[g][ga == p0][0], loc[g][ga == p1][0]
                da, db = complex(*(A1 - A0)), complex(*(B1 - B0))
                rot = da / db
                rot /= abs(rot)
                z = (loc[g, :, 0] - B0[0] + 1j * (loc[g, :, 1] - B0[1])) * rot + complex(*A0)
                uv[g] = np.stack([z.real, z.imag], 1)
                done[g] = True
                q.append(g)
    tile = np.array([(s.tile or 0) if s.textured() else 0 for s in m.stacks])[m.face_stack]
    gap = np.zeros(len(pair))
    for i in np.nonzero(same & (tile[pair[:, 0]] > 0))[0]:
        x, y = pair[i]
        for p in edge[i]:
            gap[i] = max(gap[i], np.linalg.norm(uv[x][m.F[x] == p][0] - uv[y][m.F[y] == p][0]))
    seam = same & (gap > 0.1 * np.maximum(tile[pair[:, 0]], 1e-300)) & (tile[pair[:, 0]] > 0)
    lines = np.concatenate([edge[~same], rim, edge[seam]])
    weight = np.ones(len(m.F))
    fade = np.array([s.fade for s in m.stacks])[m.face_stack] & (tile > 0)
    if fade.any() and len(lines):
        # compare sample points on each face with points along every sharp edge and seam
        step = tile[fade].min() / 2
        L = np.linalg.norm(m.V[lines[:, 0]] - m.V[lines[:, 1]], axis=1)
        k = np.clip(np.ceil(L / step), 1, 400).astype(int) + 1
        pts = np.concatenate([m.V[x] + (m.V[y] - m.V[x]) * np.linspace(0, 1, j)[:, None] for (x, y), j in zip(lines, k)])
        g = np.array([(i, j, 9 - i - j) for i in range(10) for j in range(10 - i)], float) / 9
        g = g * .9 + .1 / 3
        idx = np.nonzero(fade)[0]
        dist, _ = cKDTree(pts).query((g @ t[idx]).reshape(-1, 3))
        weight[idx] = np.minimum(1, dist.reshape(len(idx), -1) / tile[idx, None]).mean(1)
    return TileMap(uv, weight, edge[seam], lab)
