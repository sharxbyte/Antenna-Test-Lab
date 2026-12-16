"""Scattering from a model: physical optics, edge waves and multiple bounces.

Directions point from the body toward the emitter (to_tx) and the receiver (to_rx).
Distances may be infinite (flat wavefronts). Time convention e^{+jwt}.
"""
from __future__ import annotations

import pickle
from dataclasses import dataclass, field, replace

import numpy as np

from . import limits, openings, presets
from .const import C0
from .materials import AIR, PEC
from .model import CREASE, Model, _adjacency, areas, face_geometry, pieces, tile_map
from .stack import Stack, flat_response, sound_response
from .tile import tile_table

MAX_RAYS = 160_000
MOST_LOOKS = None                     # looks on the card at once: as many as limits.share_out finds room for (each holds arrays the size of the model)
BOUNCES, DUCT_BOUNCES = 5, 40         # most hits followed, in general and where there are ducts
WIDEST = 150.0                        # degrees between emitter and receiver up to which edge waves are used


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-300)


def direction(az_deg, el_deg):
    """Unit vector; azimuth from the nose (+x) toward the left wing (+y), elevation up."""
    a, e = np.radians(az_deg), np.radians(el_deg)
    return np.stack(np.broadcast_arrays(np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)), -1)


def triangle_phase(th):
    """Average of e^{j phase} over triangles whose phase is linear, given corner phases (n, 3)."""
    m = th.mean(1, keepdims=True)
    x = np.sort(th - m, axis=1)
    a, b, c = x.T
    spread = c - a
    out = np.empty(len(th), complex)
    s = spread < 0.6
    if s.any():                                   # power series, exact enough for small spreads
        A, B, C = a[s], b[s], c[s]
        h1, h2, h3 = np.zeros((3, s.sum()))
        hs, e1, e2, e3 = [np.ones(s.sum())], A + B + C, A * B + B * C + C * A, A * B * C
        tot, fac = np.full(s.sum(), .5, complex), 2.0
        for n in range(1, 9):
            h = e1 * hs[-1] - (e2 * hs[-2] if n > 1 else 0) + (e3 * hs[-3] if n > 2 else 0)
            hs.append(h)
            fac *= n + 2
            tot += (1j ** n) * h / fac
        out[s] = 2 * tot
    s = ~s
    if s.any():
        A, B, C = a[s], b[s], c[s]

        def dd(p, q):                              # first divided difference of e^{jx}
            return 1j * np.exp(.5j * (p + q)) * np.sinc((q - p) / (2 * np.pi))
        out[s] = -2 * (dd(B, C) - dd(A, B)) / (C - A)
    return out * np.exp(1j * m[:, 0])


@dataclass
class Body:
    """A model prepared for calculation."""
    model: Model
    t: np.ndarray
    n: np.ndarray
    area: np.ndarray
    open: bool
    convex: bool
    size: float
    edges: dict
    tiles: object
    facet_error: float
    tightest: float                   # smallest radius of a curved part, m
    _scene: object = None
    _frames: object = None
    _patch: object = None
    _behind: object = None
    _inside: object = None
    kept: dict = None                 # {} keeps the graphics card's ray tracer between calls (see tracer); None makes a new one each time

    @staticmethod
    def of(m: Model):
        t, n, a = face_geometry(m.V, m.F)
        mesh = m.mesh()
        open_ = not mesh.is_watertight
        flat = np.ptp(n @ n[np.argmax(a)]) < 1e-9 and np.ptp((t.reshape(-1, 3) - t[0, 0]) @ n[np.argmax(a)]) < 1e-9 * max(m.size(), 1e-9)
        convex = bool(flat or (not open_ and mesh.is_convex))
        tex = any(s.textured() for s in m.stacks)
        pair, edge, rim, rimf = _adjacency(m)
        cosang = np.clip((n[pair[:, 0]] * n[pair[:, 1]]).sum(1), -1, 1)
        ang = np.arccos(cosang)
        # how far flat facets cut inside the curve they stand for
        w = np.sqrt(np.minimum(a[pair[:, 0]], a[pair[:, 1]]))
        soft = (ang > 1e-3) & (ang < CREASE)
        # a few gentle creases are a deliberate faceted shape, not a rough copy of a curve
        err = float(np.max(w[soft] * ang[soft] / 8)) if soft.sum() > 60 else 0.0
        tight = np.inf
        if soft.sum() > 60:                       # width of the facets across each soft edge, over the turn between them
            L = np.linalg.norm(m.V[edge[soft, 0]] - m.V[edge[soft, 1]], axis=1)
            tight = float(np.percentile((a[pair[soft, 0]] + a[pair[soft, 1]]) / np.maximum(L, 1e-300) / ang[soft], 2))
        return Body(m, t, n, a, open_, convex, m.size(), _edges(m, n, pair, edge, rim, rimf, ang),
                    tile_map(m) if tex else None, err, tight)

    def hull(self):
        """The outermost points, which move fastest when the model turns."""
        from scipy.spatial import ConvexHull, QhullError
        try:
            return self.model.V[ConvexHull(self.model.V).vertices]
        except QhullError:                          # a flat sheet
            return self.model.V

    def behind(self):
        """For every intake with a grid: the body with the open duct instead, its duct faces, the grid, and the two axes."""
        if self._behind is None:
            self._behind = [(Body.of(m), *rest) for m, *rest in openings.behind(self.model)] if self.model.features else []
        return self._behind

    def inside(self, clear):
        """Parts without a see-through face, for radar that passes the see-through ones. clear: which stacks are see-through.

        (faces of those parts, this body with only they reflecting, the same without the see-through faces, those faces alone and
        their stacks), or None where there are no such parts."""
        if self._inside is None or self._inside[0] != clear:
            m, out = self.model, None
            # windows cut as openings have their own setting for what is behind them
            thin = np.asarray(clear, bool)[m.face_stack] & (m.opens < 0)
            if thin.any() and not thin.all():
                lab = pieces(m)
                own = ~np.isin(lab, np.unique(lab[thin]))
                if own.any():
                    dark = [*m.stacks, Stack("Nothing", fixed_db=-400.0)]
                    fs = np.where(own, m.face_stack, len(dark) - 1)
                    k = ~thin
                    bare = lambda on, f: Body.of(m.edited(F=m.F[on], face_stack=f[on], face_dir=m.face_dir[on], stacks=dark))
                    out = own, replace(self, model=replace(m, stacks=dark, face_stack=fs)), bare(k, fs), bare(thin, m.face_stack)
            self._inside = clear, out
        return self._inside[1]

    def most_bounces(self):
        return DUCT_BOUNCES if any(f["kind"] != "Window" and openings.duct_depth(f) for f in self.model.features) else BOUNCES

    def frames(self):
        """Directions of the tile's two sides on every face."""
        if self._frames is None:
            uv, t = self.tiles.uv, self.t
            e1, e2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
            a1, a2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
            det = a1[:, 0] * a2[:, 1] - a1[:, 1] * a2[:, 0]
            det = np.where(np.abs(det) < 1e-300, 1e-300, det)
            self._frames = ((e1 * a2[:, 1:2] - e2 * a1[:, 1:2]) / det[:, None], (e2 * a1[:, 0:1] - e1 * a2[:, 0:1]) / det[:, None])
        return self._frames

    def patch(self):
        """Width, depth and height of the smooth area each face belongs to."""
        if self._patch is None:
            lab = areas(self.model)
            lo, hi = np.full((lab.max() + 1, 3), np.inf), np.full((lab.max() + 1, 3), -np.inf)
            np.minimum.at(lo, lab, self.t.min(1))
            np.maximum.at(hi, lab, self.t.max(1))
            self._patch = (hi - lo)[lab]
        return self._patch

    def scene(self):
        if self._scene is None:
            from embreex import rtcore_scene
            from embreex.mesh_construction import TriangleMesh
            s = rtcore_scene.EmbreeScene()
            TriangleMesh(s, self.t.astype(np.float32))
            self._scene = s
        return self._scene

    def hit(self, o, d):
        """First face hit by each ray, or -1."""
        if len(o) == 0:
            return np.zeros(0, int)
        return np.asarray(self.scene().run(o.astype(np.float32), np.ascontiguousarray(np.broadcast_to(d, o.shape)).astype(np.float32)), int)


def _edges(m, n, pair, edge, rim, rimf, ang):
    """Sharp outward edges and free rims, each with the frame of its first face."""
    out = {k: [] for k in ("a", "b", "n1", "u1", "wedge", "f1", "f2")}

    def inplane(f, e):
        t = unit(m.V[e[:, 1]] - m.V[e[:, 0]])
        c = m.V[m.F[f]].mean(1) - m.V[e[:, 0]]
        return unit(c - t * (c * t).sum(1, keepdims=True))
    if len(pair):
        u1 = inplane(pair[:, 0], edge)
        convex = (n[pair[:, 1]] * u1).sum(1) < 0
        s = (ang > CREASE) & convex
        out["a"].append(m.V[edge[s, 0]]); out["b"].append(m.V[edge[s, 1]])
        out["n1"].append(n[pair[s, 0]]); out["u1"].append(u1[s]); out["wedge"].append(np.pi + ang[s])
        out["f1"].append(pair[s, 0]); out["f2"].append(pair[s, 1])
    if len(rim):
        out["a"].append(m.V[rim[:, 0]]); out["b"].append(m.V[rim[:, 1]])
        out["n1"].append(n[rimf]); out["u1"].append(inplane(rimf, rim))
        out["wedge"].append(np.full(len(rim), 2 * np.pi)); out["f1"].append(rimf); out["f2"].append(rimf)
    return {k: (np.concatenate(v) if v else np.zeros((0, 3) if k in ("a", "b", "n1", "u1") else 0)) for k, v in out.items()}


def ufimtsev(phi, alpha, parts=False, phi0=None):
    """Edge-wave functions (f1, g1) of a conducting wedge: the exact edge wave minus the PO part.

    phi is the receiver's angle from the first face and phi0 the emitter's; without phi0 they are the same.
    f is for an electric field along the edge (or a soft surface in water), g for a magnetic field (or a hard one).
    """
    n = alpha / np.pi
    phi0 = phi if phi0 is None else phi0

    def ev(p, p0):
        q, c = np.sin(np.pi / n) / n, np.cos(np.pi / n)
        a, b = 1 / (c - np.cos((p - p0) / n)), 1 / (c - np.cos((p + p0) / n))
        f0, g0 = 0, 0
        for x, y in ((p, p0), (alpha - p, alpha - p0)):   # each face that is lit, and seen by the receiver
            on, s = (x < np.pi) & (y < np.pi), np.cos(x) + np.cos(y)
            f0 = f0 + np.where(on, np.sin(y) / s, 0)
            g0 = g0 + np.where(on, np.sin(x) / s, 0)
        return q * (a - b), q * (a + b), f0, g0
    d = 2e-4                                      # step over the points where both parts are infinite
    f, g, f0, g0 = [(x + y) / 2 for x, y in zip(ev(phi - d, phi0 - d), ev(phi + d, phi0 + d))]
    return (f, g, f0) if parts else (f - f0, g + g0)


def _pol_vectors(d, pol):
    h = np.cross([0, 0, 1.0], d)
    h = np.array([0, 1.0, 0]) if np.linalg.norm(h) < 1e-9 else unit(h)
    return h if pol == "H" else np.cross(d, h)


@dataclass
class Result:
    sigma: np.ndarray                 # m2
    field: np.ndarray                 # complex amplitude; sigma = 4 pi |field|^2
    edge_only: np.ndarray             # m2, edges by themselves
    methods: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    face_share: np.ndarray | None = None   # last look: signed share of the field per face
    edge_share: np.ndarray | None = None   # last look: the same per sharp edge, in the order of Body.edges
    diffuse: np.ndarray | None = None      # m2, scattered by rough surfaces without phase; part of sigma


CIRCULAR = {"CS": "circular, same sense", "CO": "circular, opposite sense"}


def circular(run, sense):
    """A circular-polarisation Result from the four linear ones (run(pol, pol_rx) -> Result), H and V as _pol_vectors
    gives them. Same sense S = (HH - VV + i(HV + VH)) / 2, opposite O = (HH + VV) / 2 (backscatter alignment; Mott,
    Remote Sensing with Polarimetric Radar, 2007, ch. 2): one bounce (a sphere, a plate face-on) comes back in the
    opposite sense, two bounces (a corner of two plates) in the same. Rough surfaces' power without phase is split
    evenly."""
    hh, hv, vh, vv = (run(a, b) for a, b in (("H", "H"), ("H", "V"), ("V", "H"), ("V", "V")))
    fld = (hh.field - vv.field + 1j * (hv.field + vh.field)) / 2 if sense == "CS" else (hh.field + vv.field) / 2
    edge = (hh.edge_only + vv.edge_only) / 2          # edges alone, without their phase: the mean of the two linear ones
    loose = None if hh.diffuse is None else (hh.diffuse + vv.diffuse) / 4
    sigma = 4 * np.pi * np.abs(fld) ** 2 + (0 if loose is None else loose)
    share = None
    if hh.face_share is not None and vv.face_share is not None:
        share = (hh.face_share + vv.face_share) / 2
    return Result(sigma, fld, edge, sorted(set(hh.methods) | {"Circular polarisation from the four linear returns"}),
                  sorted(set(hh.warnings) | set(vv.warnings)), share, None, loose)


def _guides(st, f, lam, mats):
    """True for a coat thick enough to hold a surface wave and too clear to absorb it."""
    if sum(l.thickness for l in st.layers if l.material != AIR and not l.sheet_ohm) < .02 * lam:
        return False
    return np.abs(flat_response(st, f, np.zeros(1), mats)["r"]).min() ** 2 > .5


def scatter(body: Body, f: float, to_tx, to_rx=None, r_tx=np.inf, r_rx=np.inf, pol="V", water=None, mats=None,
            edges=True, bounces=True, stacks: list[Stack] | None = None, progress=None, max_rays=MAX_RAYS,
            pol_rx=None, gpu=False, ducts=True) -> Result:
    """RCS for a list of looks. water = (density, sound speed) selects sonar. pol_rx: the receiver's, if different.
    pol "CS" or "CO": circular, received in the same sense as sent (an air-traffic radar's rain-rejecting mode) or the
    opposite sense, built from the four linear returns (circular())."""
    if pol in CIRCULAR or pol_rx in CIRCULAR:
        if water:
            raise ValueError("Sound has no polarization: choose V or H for sonar")
        run = lambda a, b: scatter(body, f, to_tx, to_rx, r_tx, r_rx, a, water, mats, edges, bounces, stacks, progress, max_rays, b, gpu, ducts)
        return circular(run, pol_rx if pol_rx in CIRCULAR else pol)
    pol_rx = pol_rx or pol
    to_tx = np.atleast_2d(np.asarray(to_tx, float))
    to_rx = to_tx if to_rx is None else np.atleast_2d(np.asarray(to_rx, float))
    nl = len(to_tx)
    r_tx, r_rx = np.broadcast_to(r_tx, nl), np.broadcast_to(r_rx, nl)
    lam = (water[1] if water else C0) / f
    k = 2 * np.pi / lam
    stacks = stacks or body.model.stacks
    fs = body.model.face_stack
    use = [i for i in np.unique(fs)]
    warn, methods = [], ["Physical optics" if not water else "Kirchhoff approximation"]
    tables = {}
    for i in use:
        if stacks[i].textured():
            tables[i] = tile_table(stacks[i], f, mats, water)
            warn += tables[i].warnings
            methods.append(f"{stacks[i].name}: {tables[i].method}")
        warn += presets.notes(stacks[i], f)
    if body.size < 2 * lam:
        warn.append(f"The model is under two wavelengths across ({body.size / lam:.1f}), so these methods are unreliable")
    if body.facet_error > lam / 16:
        warn.append("The mesh is too coarse for its curves at this frequency. Use Finer mesh or a smoother model")
    if lam / 60 < body.tightest < lam:
        warn.append(f"Some curves have a radius near {body.tightest * 1000:.2g} mm, less than a wavelength. They are neither sharp edges "
                    "nor gentle curves, so their echo is approximate")
    field_, edge_f, loose = np.zeros(nl, complex), np.zeros(nl, complex), np.zeros(nl)
    far = 2 * body.size ** 2 / lam
    near_used = bool((np.minimum(r_tx, r_rx) < 4 * far).any())
    if near_used:
        methods.append("Curved wavefronts at close range")
    if edges and len(body.edges["a"]):
        methods.append("Ufimtsev edge waves")
        if water:
            warn.append("Sonar: edge waves are exact only for ideally hard or soft surfaces, so they are approximate here")
        elif any(stacks[i].layers or stacks[i].base != "Perfect conductor" for i in use):
            warn.append("Edge waves on coated edges are approximate")
    if not water and any(_guides(stacks[i], f, lam, mats) for i in use):
        warn.append("Layers that absorb little can carry a wave along the surface, which is left out. On a coated ball it changed the echo "
                    "by up to 5 dB at single frequencies")
    do_sbr, max_rays0 = bounces and not body.convex, max_rays
    share = e_share = card = None
    lobed = do_sbr and any(len(t.orders) for t in tables.values())
    if lobed:
        methods.append("Side lobes of patterns followed in bounces, once per path, on the processor")
    elif do_sbr and gpu:
        from .gpu import device
        if device() is None:
            warn.append("No graphics card with OpenCL was found, so the processor was used")
        else:
            card = tracer(body, stacks, tables, use, f, water, mats)
            max_rays *= 12
            methods.append("Multiple bounces calculated on " + device().name)
    do_edges = edges and len(body.edges["a"]) > 0
    reach = lambda x: x if x <= 4 * far else np.inf
    if card and not body.convex:
        body.scene()                                             # made once, before several threads ask for it

    def look(card, j):
        if card and not tables and j < nl - 1:                   # the last look needs the share of every face, patterns their side lobes
            part = np.array([card.faces(k, to_tx[j], to_rx[j], reach(r_tx[j]), reach(r_rx[j]), pol, pol_rx, water)])
        else:
            part, loose[j] = _look(body, stacks, tables, use, f, k, to_tx[j], to_rx[j], r_tx[j], r_rx[j], far, pol, pol_rx, water, mats, warn)
        e = np.zeros(0, complex)
        if do_edges:
            e = _edge_field(body, stacks, f, k, to_tx[j], to_rx[j], r_tx[j], r_rx[j], far, pol, pol_rx, water, mats, warn)
        b = 0j
        if do_sbr:
            b, w = (card.field if card else _bounce_field)(body, stacks, tables, f, k, to_tx[j], to_rx[j], r_tx[j], r_rx[j], far,
                                                               pol, pol_rx, water, mats, max_rays)
            warn.extend(w)
        field_[j], edge_f[j] = part.sum() + e.sum() + b, e.sum()
        return part, e
    if card and nl > 3:                                          # several looks at once, as many as the computer has room for
        part, e = limits.share_out(look, nl, card.twin, most=MOST_LOOKS, progress=progress, name="looks")[-1]
    else:
        for j in range(nl):
            if progress and j % 4 == 0:
                progress(j / nl)
            part, e = look(card, j)
    tot = field_[-1] if nl else 0
    if abs(tot) > 0:                                  # shares of the last look, which add up to 1 with the bounces
        share, e_share = [(x * np.conj(tot)).real / abs(tot) ** 2 for x in (part, e)]
    if do_sbr:
        methods.append("Multiple bounces")
    warn += openings.notes(body.model)
    if ducts and not water:
        x, y = past_covers(body, f, to_tx, to_rx, r_tx, r_rx, pol, pol_rx, mats, edges, bounces, stacks, gpu, warn, max_rays0)
        field_, loose = field_ + x, loose + y
    if progress:
        progress(1.0)
    return Result(4 * np.pi * np.abs(field_) ** 2 + loose, field_, 4 * np.pi * np.abs(edge_f) ** 2,
                  sorted(set(methods)), sorted(set(warn)), share, e_share, loose)


def tracer(body, stacks, tables, use, f, water, mats):
    """The graphics card's ray tracer for this body, stacks and frequency. With body.kept a dict, the last one made is used
    again while nothing it was made from has changed: making it took 10 s for a model of 3.75 million faces (2026-12-14)."""
    from .gpu import Tracer
    if body.kept is None:
        return Tracer(body, stacks, tables, use, f, water, mats)
    key = (f, water, id(mats), pickle.dumps((list(stacks), [int(i) for i in use])))
    had = body.kept.get("tracer")
    if had is None or had[0] != key or had[1].body is not body:      # a copy of the body may share the dict, not the faces
        body.kept.pop("tracer", None)                                # its card memory goes before the new one is made
        body.kept["tracer"] = had = key, Tracer(body, stacks, tables, use, f, water, mats)
    return had[1]


def see_through(st: Stack):
    """Whether a stack is a thin sheet with nothing behind it that could let radar through: cardboard, foam board, glass or bare fabric."""
    return st.base == AIR and not st.special() and any(l.thickness > 0 for l in st.layers) and not any(l.material == PEC for l in st.layers)


def has_hidden(body, stacks=None):
    """Whether some of the echo comes from behind a cover: a grid over an intake, or a see-through shell."""
    clear = [see_through(s) for s in stacks or body.model.stacks]
    return any(f["kind"] == "Intake" and f["covered"] for f in body.model.features) or (any(clear) and body.inside(clear) is not None)


def past_covers(body, f, to_tx, to_rx, r_tx, r_rx, pol, pol_rx, mats, edges, bounces, stacks, gpu, warn, max_rays=MAX_RAYS):
    """(field, RCS without phase) of everything behind intake grids and see-through shells."""
    tot, loose = np.zeros(len(to_tx), complex), np.zeros(len(to_tx))
    if body.model.features:
        tot = tot + _past_grids(body, f, to_tx, to_rx, r_tx, r_rx, pol, pol_rx, mats, edges, bounces, stacks, gpu, warn)
    clear = [see_through(s) for s in stacks]
    if any(clear) and body.inside(clear) is not None:
        a, b = _past_sheets(body, clear, f, to_tx, to_rx, r_tx, r_rx, pol, pol_rx, mats, edges, bounces, stacks, gpu, warn, max_rays)
        tot, loose = tot + a, loose + b
    return tot, loose


def _through_sheets(sheets, own, body, d, f, stacks, mats, cache):
    """Share of the field left after the sheets between the inner parts and direction d, over the part of them that faces it."""
    ci = body.n[own] @ d
    i = np.nonzero(own)[0][np.abs(ci) > 1e-3 if body.open else ci > 1e-3]
    if not len(i):
        return 0.0
    w = body.area[i] * np.abs(body.n[i] @ d)
    if len(i) > 3000:
        pick = np.argsort(-w)[:3000]
        i, w = i[pick], w[pick]
    o, left, met = body.t[i].mean(1), np.ones(len(i)), np.zeros(len(i), bool)
    on, eps = np.arange(len(i)), 1e-5 * body.size
    o = o + d * eps
    for _ in range(40):
        h = sheets.hit(o[on], d)
        on, h = on[h >= 0], h[h >= 0]
        if not len(on):
            break
        met[on] = True
        c = sheets.n[h] @ d
        for s in np.unique(sheets.model.face_stack[h]):
            if s not in cache:                         # the two polarizations together, at every whole degree
                cache[s] = np.sqrt(flat_response(stacks[s], f, np.radians(np.arange(90)), mats)["T"].mean(0))
            q = sheets.model.face_stack[h] == s
            left[on[q]] *= np.interp(np.degrees(np.arccos(np.minimum(np.abs(c[q]), 1))), np.arange(90), cache[s])
        c = np.where(np.abs(c) < 1e-9, 1e-9, c)
        o[on] += (((sheets.t[h, 0] - o[on]) * sheets.n[h]).sum(1) / c + eps)[:, None] * d
    # parts in plain view are in the main result already
    return float(left[met] @ w[met] / w[met].sum()) if met.any() else 1.0


def _past_sheets(body, clear, f, to_tx, to_rx, r_tx, r_rx, pol, pol_rx, mats, edges, bounces, stacks, gpu, warn, max_rays):
    """Echo of parts behind see-through sheets: what they add once the sheets are gone, less what the sheets keep on both ways."""
    own, shut, bare, sheets = body.inside(clear)
    tot, loose, cache = np.zeros(len(to_tx), complex), np.zeros(len(to_tx)), {}
    loss = np.array([_through_sheets(sheets, own, body, a, f, stacks, mats, cache) * _through_sheets(sheets, own, body, b, f, stacks, mats, cache)
                     for a, b in zip(to_tx, to_rx)])
    seen = np.nonzero(loss > 1e-3)[0]
    if not len(seen):
        return tot, loose
    warn.append("Radar passes the see-through shell and echoes from the parts inside. The delay in the sheets, their far walls, and what "
                "bounces between shell and parts are left out")
    dark = [*stacks, shut.model.stacks[-1]]
    k = dict(pol=pol, mats=mats, edges=edges, bounces=bounces, pol_rx=pol_rx, gpu=gpu, ducts=False, stacks=dark, max_rays=max_rays)
    x, y = [scatter(z, f, to_tx[seen], to_rx[seen], r_tx[seen], r_rx[seen], **k) for z in (bare, shut)]
    tot[seen] = loss[seen] * (x.field - y.field)
    loose[seen] = loss[seen] ** 2 * np.maximum(x.diffuse - y.diffuse, 0)
    return tot, loose


def _past_grids(body, f, to_tx, to_rx, r_tx, r_rx, pol, pol_rx, mats, edges, bounces, stacks, gpu, warn):
    """Echo of the ducts behind intake grids: what the open duct adds, less the share lost on both ways through the grid."""
    tot = np.zeros(len(to_tx), complex)
    for b, inner, cover, a1, a2 in body.behind():
        t = []
        for d in (to_tx, to_rx):
            c = np.abs(np.stack([d @ a1, d @ a2])).max(0)
            t.append(np.sqrt(flat_response(stacks[cover], f, np.arccos(np.minimum(c, 1)), mats)["T"].mean(0)))
        loss = t[0] * t[1]
        seen = np.nonzero(loss > 1e-3)[0]
        if not len(seen):
            continue
        warn.append("Radar that passes an intake grid is followed through the duct once, without what bounces between grid and engine")
        black = [*stacks, Stack("Nothing", fixed_db=-400.0)]
        b, dark = replace(b, model=replace(b.model, stacks=black)), replace(b.model, stacks=black, face_stack=np.where(inner, len(black) - 1, b.model.face_stack))
        k = dict(pol=pol, mats=mats, edges=edges, bounces=bounces, pol_rx=pol_rx, gpu=gpu, ducts=False)
        x, y = [scatter(z, f, to_tx[seen], to_rx[seen], r_tx[seen], r_rx[seen], **k).field for z in (b, replace(b, model=dark))]
        tot[seen] += loss[seen] * (x - y)
    return tot


def _path(p, d, r, far, k):
    """Phase of the path to a distant or near point, its direction at p, and spreading relative to the centre."""
    if r > 4 * far:
        return k * (p @ d), np.broadcast_to(d, p.shape), 1.0
    v = r * d - p
    s = np.linalg.norm(v, axis=-1)
    return -k * (s - r), v / s[..., None], r / s


def _facet_reflection(body, stacks, tables, use, f, idx, th, kt, flipped, water, mats, warn):
    """Mirror reflection (TE, TM) for faces idx, and side lobes to add."""
    fs = body.model.face_stack[idx]
    r = np.zeros((2, len(idx)), complex)
    lobes = []
    for i in use:
        s = np.nonzero(fs == i)[0]
        if len(s) == 0:
            continue
        st = stacks[i]
        if water:
            flat, w = sound_response(st if not st.textured() else st.variant({(q, "geometry"): False for q in range(len(st.layers))}),
                                     f, th[s], *water, mats=mats)
            flat = np.stack([flat, flat])
        else:
            o = flat_response(st, f, th[s], mats)
            flat, w = o["r"], o["warnings"]
        warn += [x for x in w if x not in warn]
        if i not in tables:
            r[:, s] = flat
            continue
        tab, g = tables[i], idx[s]
        uv = body.tiles.uv[g]
        du, dv = body.frames()
        az = np.arctan2((kt[s] * dv[g]).sum(1), (kt[s] * du[g]).sum(1))
        w_ = body.tiles.weight[g]
        r[:, s] = tab.lookup(th[s], az) * w_ + flat * (1 - w_)
        for q, (m, n) in enumerate(tab.orders):
            amp = tab.lobe(q, th[s], az) * w_
            if np.abs(amp).max(initial=0) > 1e-3:
                # the table holds one quadrant of approach directions; the others mirror the orders
                mn = np.stack([m * np.where(np.cos(az) < 0, -1, 1), n * np.where(np.sin(az) < 0, -1, 1)], 1)
                lobes.append((s, amp, -2 * np.pi * np.einsum("ijk,ik->ij", uv, mn / tab.period)))
    return r, lobes


def _look(body, stacks, tables, use, f, k, dt, dr, rt, rr, far, pol, pol_rx, water, mats, warn):
    """Direct reflection: the field of every face, and the RCS that rough surfaces add without phase."""
    n, t, c = body.n, body.t, body.t.mean(1)
    _, kt_, _ = _path(c, dt, rt, far, k)
    _, kr_, _ = _path(c, dr, rr, far, k)
    ci, cs = (n * kt_).sum(1), (n * kr_).sum(1)
    if body.open:
        sgn = np.where(ci >= 0, 1.0, -1.0)
        ci, cs = ci * sgn, cs * sgn
    else:
        sgn = np.ones(len(n))
    out = np.zeros(len(n), complex)
    idx = np.nonzero((ci > 1e-6) & (cs > 1e-6) & (body.area > 0))[0]
    if len(idx) and not body.convex:
        o = c[idx] + n[idx] * (sgn[idx] * 1e-5 * max(body.size, 1e-6))[:, None]
        ok = body.hit(o, kt_[idx]) < 0
        if dr is not dt and not np.allclose(dr, dt):
            ok &= body.hit(o, kr_[idx]) < 0
        idx = idx[ok]
    if len(idx) == 0:
        return out, 0.0
    nn = n[idx] * sgn[idx, None]
    pt, _, at = _path(t[idx].reshape(-1, 3), dt, rt, far, k)
    pr, _, ar = _path(t[idx].reshape(-1, 3), dr, rr, far, k)
    phase = (pt + pr).reshape(-1, 3)
    amp = 1.0 if np.isscalar(at) and np.isscalar(ar) else np.broadcast_to(at * ar, len(pt)).reshape(-1, 3).mean(1)
    ki, s = -kt_[idx], kr_[idx]
    th = np.arccos(np.clip(ci[idx], -1, 1))
    ktan = ki - nn * (ki * nn).sum(1, keepdims=True)
    r, lobes = _facet_reflection(body, stacks, tables, use, f, idx, th, ktan, sgn[idx] < 0, water, mats, warn)
    A = body.area[idx] * amp
    te_part = .5
    if water:
        def currents(rp):
            return .5 * rp[0] * (ci[idx] + cs[idx])
        g = 1j * k / (2 * np.pi)
    else:
        e0, er = _pol_vectors(dt, pol), _pol_vectors(dr, pol_rx)
        E = e0 - ki * (ki @ e0)[:, None] if rt <= 4 * far else np.broadcast_to(e0, ki.shape)
        te = np.cross(ki, nn)
        bad = np.linalg.norm(te, axis=1) < 1e-7    # straight on: any tangent will do
        if bad.any():
            alt = np.cross(nn[bad], [1.0, 0, 0])
            z = np.linalg.norm(alt, axis=1) < 1e-3
            alt[z] = np.cross(nn[bad][z], [0, 1.0, 0])
            te[bad] = alt
        te = unit(te)
        tm = np.cross(ki, te)
        ate, atm = (E * te).sum(1), (E * tm).sum(1)
        te_part = ate ** 2
        # tangential parts of each polarization, E and eta H
        parts = [(ate[:, None] * te, ate[:, None] * np.cross(ki, te)), (atm[:, None] * tm, atm[:, None] * np.cross(ki, tm))]
        # reaction with the receiver: e_r . (s x M - J), J = n x H, M = -n x E
        exs = np.cross(er, s)                      # e_r . (s x M) = M . (e_r x s)
        mm = [-(np.cross(nn, e) * exs).sum(1) for e, h in parts]
        jj = [-(np.cross(nn, h) * er).sum(1) for e, h in parts]

        def currents(rp, incident=True):
            i = 1.0 if incident else 0.0
            return sum(mm[p] * (i + rp[p]) + jj[p] * (i - rp[p]) for p in (0, 1))
        g = 1j * k / (4 * np.pi)
    part = g * A * currents(r) * triangle_phase(phase)
    for sel, am, dph in lobes:
        rr2 = np.zeros((2, len(idx)), complex)
        rr2[:, sel] = am
        cur = currents(rr2) if water else currents(rr2, False)
        ph = phase.copy()
        ph[sel] += dph
        x = np.zeros(len(idx), complex)
        x[sel] = (g * A * cur)[sel] * triangle_phase(ph[sel])
        part = part + x
    out[idx] = part
    return out, _loose(body, tables, idx, th, te_part, k, ktan + s - nn * (s * nn).sum(1, keepdims=True), (ci[idx] + cs[idx]) / 2, amp,
                       water or pol == pol_rx)


def _loose(body, tables, idx, th, te_part, k, side, c, amp, same_pol):
    """RCS of the power that random rough surfaces scatter in all directions (Kirchhoff method)."""
    tot = 0.0
    if not same_pol:                                  # this method gives no rough-surface echo in the crossed polarization
        return tot
    fs = body.model.face_stack[idx]
    for i, tab in tables.items():
        s = fs == i
        if tab.rough is None or not s.any():
            continue
        v = tab.diffuse(th[s], k * np.linalg.norm(side[s], axis=1))
        w = np.broadcast_to(te_part, th.shape)[s]
        a2 = np.broadcast_to(amp, th.shape)[s] ** 2
        tot += float((4 * np.pi * (k * c[s] / (2 * np.pi)) ** 2 * (v[0] * w + v[1] * (1 - w)) * body.area[idx][s] * a2
                      * body.tiles.weight[idx][s]).sum())
    return tot


def _edge_field(body, stacks, f, k, dt, dr, rt, rr, far, pol, pol_rx, water, mats, warn):
    """Fringe (non-PO) field of every sharp edge, for any emitter and receiver directions short of forward scatter."""
    E = body.edges
    out = np.zeros(len(E["a"]), complex)
    if float(dt @ dr) < np.cos(np.radians(WIDEST)):
        w = f"Edge waves are left out when emitter and receiver are over {WIDEST:.0f}° apart, where the shadow field dominates"
        if w not in warn:
            warn.append(w)
        return out
    mid = (E["a"] + E["b"]) / 2
    pt, d1, at = _path(mid, dt, rt, far, k)
    pr, d2, ar = _path(mid, dr, rr, far, k)
    v = E["b"] - E["a"]
    L = np.linalg.norm(v, axis=1)
    t = v / L[:, None]
    ang = lambda d: np.arctan2((d * E["n1"]).sum(1), (d * E["u1"]).sum(1)) % (2 * np.pi)
    p1, p2 = ang(d1), ang(d2)
    ok = np.ones(len(L), bool)
    for d, p in ((d1, p1), (d2, p2)):                 # outside the wedge, and not looking along the edge
        ok &= (p > 1e-3) & (p < E["wedge"] - 1e-3) & (1 - (d * t).sum(1) ** 2 > .03)
    ok &= np.abs(p1 - p2) < np.radians(WIDEST)
    same = np.allclose(dt, dr) and rt == rr
    if not body.convex and ok.any():
        n2 = body.n[E["f2"]]
        up = unit(E["n1"] + n2 * np.where(E["f1"] == E["f2"], 0, 1)[:, None] - 1e-3 * E["u1"])
        for d in (d1,) if same else (d1, d2):
            i = np.nonzero(ok)[0]
            ok[i] = body.hit(mid[i] + up[i] * 1e-4 * body.size, d[i]) < 0
    if not ok.any():
        return out
    p1, p2, t, d1, d2, L = p1[ok], p2[ok], t[ok], d1[ok], d2[ok], L[ok]
    f1, g1 = ufimtsev(p2, E["wedge"][ok], phi0=p1)
    fs = body.model.face_stack
    ends = fs[E["f1"][ok]], fs[E["f2"][ok]]
    if water:                                          # between the ideal soft (-1) and hard (+1) surface
        r0 = np.array([complex(sound_response(s.variant({(q, "geometry"): False for q in range(len(s.layers))}), f, 0.0, *water, mats=mats)[0])
                       for s in stacks])
        r = (r0[ends[0]] + r0[ends[1]]) / 2
        amp = (1 - r) / 2 * f1 + (1 + r) / 2 * g1
    else:
        e0, er = _pol_vectors(dt, pol), _pol_vectors(dr, pol_rx)
        b1, b2 = [unit(t - d * (d * t).sum(1, keepdims=True)) for d in (d1, d2)]
        # the obliquity factors of the equivalent edge current and of its radiation cancel
        amp = f1 * (b1 @ e0) * (b2 @ er) - g1 * (np.cross(d1, b1) @ e0) * (np.cross(d2, b2) @ er)
        # coated edges: scale by how strongly the neighbouring faces reflect, compared with metal
        q = np.array([0 if s.base == PEC and not s.layers and not s.special() else 1 for s in stacks])
        if q[np.unique(fs)].any():
            rf = np.array([-flat_response(s, f, 0.0, mats)["r"].mean() for s in stacks])
            amp = amp * (rf[ends[0]] + rf[ends[1]]) / 2
    along = k * L * ((d1 + d2) * t).sum(1) / (2 * np.pi)
    sp, g = np.broadcast_to(pt + pr, len(mid))[ok], np.broadcast_to(at * ar, len(mid))[ok]
    out[ok] = amp * L / (2 * np.pi) * np.sinc(along) * np.exp(1j * sp) * g
    return out


def ray_frame(P, k, dt, max_rays):
    """Grid of rays square to dt that covers the points P: (two directions, lowest and highest along them, counts, warnings)."""
    lam, warn = 2 * np.pi / k, []
    u = unit(np.cross(dt, [0, 0, 1.0]) if abs(dt[2]) < .9 else np.cross(dt, [1.0, 0, 0]))
    # turned, so that rows of rays do not run along level or upright edges and all hit or all miss a narrow gap
    u = u * np.cos(.5537) + np.cross(dt, u) * np.sin(.5537)
    v = np.cross(dt, u)
    lo = np.array([(P @ u).min(), (P @ v).min()])
    hi = np.array([(P @ u).max(), (P @ v).max()])
    h = max(lam / 8, np.sqrt(np.prod(hi - lo) / max_rays))
    if h > lam / 3:
        warn.append("Multiple bounces used fewer rays than needed, so their strength is approximate")
    nx, ny = np.maximum(np.ceil((hi - lo) / h), 1).astype(int)
    return u, v, lo, hi, int(nx), int(ny), warn


def ray_grid(body, k, dt, rt, far, max_rays):
    """Rays from the emitter that cover the body: (start, direction, path so far, field, weight per squared distance, warnings).

    A distant emitter gives parallel rays, a close one rays that spread from its position.
    """
    P, near = body.model.V, rt <= 4 * far
    S = rt * dt if near else None
    if near:                                          # where lines of sight to the nodes cross a plane through the centre
        away = np.maximum(rt - P @ dt, 1e-3 * rt)
        P = S + (P - S) * (rt / away)[:, None]
    u, v, lo, hi, nx, ny, warn = ray_frame(P, k, dt, max_rays)
    X, Y = np.meshgrid(lo[0] + (np.arange(nx) + .5) * (hi[0] - lo[0]) / nx, lo[1] + (np.arange(ny) + .5) * (hi[1] - lo[1]) / ny, indexing="ij")
    dA = np.prod(hi - lo) / nx / ny
    R = (body.model.V @ dt).max() + .1 * body.size
    Q = X.ravel()[:, None] * u + Y.ravel()[:, None] * v
    if not near:
        o = Q + R * dt
        return o, np.broadcast_to(-dt, o.shape).copy(), np.full(len(o), -R), np.full(len(o), dA), warn
    d = Q - S
    s = np.linalg.norm(d, axis=1)
    d = d / s[:, None]
    t0 = np.maximum(rt - R, 0) / -(d @ dt)
    # solid angle of each ray times the emitter's distance; a hit at distance s then stands for s times this
    return S + d * t0[:, None], d, t0 - rt, dA * rt / s ** 3 * rt, warn


def _side_lobes(body, tables, fs, hit, p, d, n, cosi, Et, k, water):
    """What patterned faces send into side directions: [(which rays, new direction, tangential field with its phase)].

    Et: arriving field along the surface (or the pressure), one row per ray.
    """
    out = []
    for i in np.unique(fs[hit]):
        tab = tables.get(i)
        if tab is None or not len(tab.orders):
            continue
        q = np.nonzero(fs[hit] == i)[0]
        g = hit[q]
        du, dv = (x[g] for x in body.frames())
        side = d[q] + n[q] * cosi[q, None]
        az, th, w = np.arctan2((side * dv).sum(1), (side * du).sum(1)), np.arccos(np.minimum(cosi[q], 1)), body.tiles.weight[g]
        uv0 = body.tiles.uv[g, 0]
        at = uv0 + np.stack([((p[q] - body.t[g, 0]) * x).sum(1) / np.maximum((x * x).sum(1), 1e-300) for x in (du, dv)], 1)
        sign = np.stack([np.where(np.cos(az) < 0, -1, 1), np.where(np.sin(az) < 0, -1, 1)], 1)
        ahead = unit(np.where(np.linalg.norm(side, axis=1, keepdims=True) < 1e-7, unit(du), side))
        for j, mn in enumerate(tab.orders):
            a = tab.lobe(j, th, az) * w
            G = 2 * np.pi * np.asarray(mn) * sign / tab.period            # change of the sideways wave number
            kt = side + (G[:, :1] * unit(du) + G[:, 1:] * unit(dv)) / k
            m2 = (kt ** 2).sum(1)
            ok = (np.abs(a).max(0) > .03) & (m2 < .98)
            if ok.any():
                s = q[ok]
                new = kt[ok] + n[s] * np.sqrt(1 - m2[ok])[:, None]
                b = a[:, ok] * np.exp(-1j * (G[ok] * at[ok]).sum(1))
                if water:
                    Eo = b[0][:, None] * Et[s]
                else:                                  # each polarization of the arriving field has its own strength
                    te = np.cross(n[s], ahead[ok])
                    Eo = (b[0] * (Et[s] * te).sum(1))[:, None] * te + (b[1] * (Et[s] * ahead[ok]).sum(1))[:, None] * ahead[ok]
                out.append((s, new, Eo))
    return out


def _bounce_field(body, stacks, tables, f, k, dt, dr, rt, rr, far, pol, pol_rx, water, mats, max_rays):
    """Second and later bounces, by shooting a grid of rays from the emitter."""
    o, d, path, tube, warn = ray_grid(body, k, dt, rt, far, max_rays)
    lobed = any(len(t.orders) for t in tables.values())
    stray = np.zeros(len(o), bool)                     # rays that left a pattern in a side direction, which happens once at most
    near = rt <= 4 * far
    e0, er = _pol_vectors(dt, pol), _pol_vectors(dr, pol_rx)
    E = np.ones((len(o), 1), complex) if water else (e0 - d * (d @ e0)[:, None]).astype(complex)
    fs, tot, eps = body.model.face_stack, 0j, 1e-5 * body.size
    last = np.full(len(o), -1)
    for b in range(1, body.most_bounces() + 1):
        hit = body.hit(o, d)
        ok = (hit >= 0) & (hit != last)
        if not ok.any():
            break
        o, d, E, path, tube, hit, stray = o[ok], d[ok], E[ok], path[ok], tube[ok], hit[ok], stray[ok]
        n = body.n[hit]
        cosi = (d * n).sum(1)
        if not body.open:
            keep = cosi < -1e-6
            o, d, E, path, tube, hit, stray, n, cosi = (x[keep] for x in (o, d, E, path, tube, hit, stray, n, cosi))
        if len(o) == 0:
            break
        n = n * -np.sign(cosi)[:, None]
        cosi = np.maximum(np.abs(cosi), 1e-6)
        s = ((body.t[hit, 0] - o) * n).sum(1) / -cosi
        p = o + d * s[:, None]
        path = path + s
        r = _bounce_reflection(body, stacks, tables, f, fs, hit, np.arccos(np.minimum(cosi, 1)), d + n * cosi[:, None], water, mats)
        if not water:
            te = np.cross(d, n)
            bad = np.linalg.norm(te, axis=1) < 1e-7
            te[bad] = np.cross(n[bad], [.36, .48, .8])
            te = unit(te)
            tm = np.cross(d, te)
            ate, atm = (E * te).sum(1), (E * tm).sum(1)
        if b > 1:
            pr, vr, ar = _path(p, dr, rr, far, k)
            seen = ((n * vr).sum(1) > 1e-6) & (s > np.pi / (8 * k))    # hops far below a wavelength, deep in a crease, mean nothing
            if seen.any():
                i = np.nonzero(seen)[0]
                seen[i] = body.hit(p[i] + n[i] * eps, vr[i]) < 0
            w = np.nonzero(seen)[0]
            if len(w):
                if water:
                    cur = r[0, w] * E[w, 0] * (cosi[w] + (n[w] * vr[w]).sum(1))     # k / 4 pi with the factor of a half
                else:
                    exs = np.cross(er, vr[w])
                    cur = 0
                    for q, (vec, a) in enumerate(((te, ate), (tm, atm))):
                        Et = a[w, None] * vec[w]
                        Ht = np.cross(d[w], Et)
                        cur = cur - (np.cross(n[w], Et) * exs).sum(1) * (1 + r[q, w]) - (np.cross(n[w], Ht) @ er) * (1 - r[q, w])
                dA = tube[w] * (path[w] + rt if near else 1)
                # the phase changes over the patch a ray lands on, above all when it lands at a shallow angle
                h = np.sqrt(tube[w] / rt) * (path[w] + rt) if near else np.sqrt(tube[w])
                side = d[w] + n[w] * cosi[w, None]
                a1 = unit(np.where(np.linalg.norm(side, axis=1, keepdims=True) < 1e-7, np.cross(n[w], [.36, .48, .8]), side))
                turn = vr[w] - d[w]
                long = np.minimum(h / cosi[w], (np.abs(a1) * body.patch()[hit[w]]).sum(1) + h)    # no longer than the surface it is on
                dA = (dA * cosi[w] / h * long * np.sinc(k * long * (turn * a1).sum(1) / (2 * np.pi))
                      * np.sinc(k * h * (turn * np.cross(n[w], a1)).sum(1) / (2 * np.pi)))
                tot += (1j * k / (4 * np.pi) * cur * dA / cosi[w] * np.exp(1j * (pr[w] - k * path[w])) * (ar if np.isscalar(ar) else ar[w])).sum()
        dn = d + 2 * cosi[:, None] * n
        lobes = []
        if lobed and b <= 2 and not stray.all():
            flat_ = E if water else E - n * (E * n).sum(1, keepdims=True)
            lobes = [x for x in _side_lobes(body, tables, fs, hit, p, d, n, cosi, flat_, k, water)]
            lobes = [tuple(y[~stray[x[0]]] for y in x) for x in lobes]
        more = []
        for s, new, Et in lobes:
            if b > 1:                                  # straight to the receiver, from the patch each ray landed on
                tot += _lobe_to_receiver(body, k, p[s], n[s], cosi[s], d[s], new, Et, path[s], tube[s], hit[s], dr, rr, far, er, water, rt, near, eps)
            En = Et if water else Et - n[s] * ((Et * new).sum(1) / (new * n[s]).sum(1))[:, None]
            more.append((p[s] + n[s] * eps, new, En, path[s] + eps * (n[s] * new).sum(1), tube[s] * (new * n[s]).sum(1) / cosi[s], hit[s]))
        E = E * r[0][:, None] if water else (r[0] * ate)[:, None] * te - (r[1] * atm)[:, None] * np.cross(dn, te)
        o, d, last = p + n * eps, unit(dn), hit
        path = path + (n * eps * d).sum(1)          # keep phase tied to the shifted start point
        if more:
            o, d, E, path, tube, last = (np.concatenate([x, *y]) for x, y in zip((o, d, E, path, tube, last), zip(*more)))
            stray = np.r_[stray, np.ones(len(o) - len(stray), bool)]
        alive = (np.abs(E) ** 2).sum(1) > 1e-6
        o, d, E, path, tube, last, stray = o[alive], d[alive], E[alive], path[alive], tube[alive], last[alive], stray[alive]
        if len(o) == 0:
            break
    return tot, warn


def _lobe_to_receiver(body, k, p, n, cosi, d, new, Et, path, tube, hit, dr, rr, far, er, water, rt, near, eps):
    """Field at the receiver from currents that a pattern's side lobe stands for, over the patches the rays landed on."""
    pr, vr, ar = _path(p, dr, rr, far, k)
    seen = (n * vr).sum(1) > 1e-6
    if seen.any():
        i = np.nonzero(seen)[0]
        seen[i] = body.hit(p[i] + n[i] * eps, vr[i]) < 0
    w = np.nonzero(seen)[0]
    if not len(w):
        return 0j
    p, n, cosi, d, new, Et, path, tube, hit, vr, pr = p[w], n[w], cosi[w], d[w], new[w], Et[w], path[w], tube[w], hit[w], vr[w], pr[w]
    cout = (n * new).sum(1)
    if water:
        cur = Et[:, 0] * (cout + (n * vr).sum(1))
    else:
        E = Et - n * ((Et * new).sum(1) / cout)[:, None]
        H = np.cross(new, E)
        cur = -(np.cross(n, E) * np.cross(er, vr)).sum(1) - np.cross(n, H) @ er
    h = np.sqrt(tube / rt) * (path + rt) if near else np.sqrt(tube)
    side = d + n * cosi[:, None]
    a1 = unit(np.where(np.linalg.norm(side, axis=1, keepdims=True) < 1e-7, np.cross(n, [.36, .48, .8]), side))
    turn, long = vr - new, np.minimum(h / cosi, (np.abs(a1) * body.patch()[hit]).sum(1) + h)
    spread = np.sinc(k * long * (turn * a1).sum(1) / (2 * np.pi)) * np.sinc(k * h * (turn * np.cross(n, a1)).sum(1) / (2 * np.pi))
    dA = tube * (path + rt if near else 1) * cosi / h * long * spread
    return (1j * k / (4 * np.pi) * cur * dA / cosi * np.exp(1j * (pr - k * path)) * (ar if np.isscalar(ar) else ar[w])).sum()


def _bounce_reflection(body, stacks, tables, f, fs, hit, th, side, water, mats):
    """Mirror reflection (TE, TM) where rays land, with relief included."""
    r = np.zeros((2, len(hit)), complex)
    for i in np.unique(fs[hit]):
        q = fs[hit] == i
        st = stacks[i]
        if i in tables:
            st = st.variant({(j, "geometry"): False for j in range(len(st.layers))})
        flat = sound_response(st, f, th[q], *water, mats=mats)[0][None] if water else flat_response(st, f, th[q], mats)["r"]
        if i in tables:
            (du, dv), g = body.frames(), hit[q]
            w = body.tiles.weight[g]
            az = np.arctan2((side[q] * dv[g]).sum(1), (side[q] * du[g]).sum(1))
            flat = tables[i].lookup(th[q], az) * w + flat * (1 - w)
        r[:, q] = flat
    return r


def dbsm(x):
    return 10 * np.log10(np.maximum(x, 1e-12))


def best_direction(model: Model, body: Body, f, pol="V", mats=None, candidates=(0, 15, 30, 45, 60, 75), progress=None):
    """Tile direction per face (radians) that gives each smooth area its lowest average RCS."""
    lab = areas(model)
    out = model.face_dir.copy()
    todo = [r for r in np.unique(lab) if model.stacks[model.face_stack[np.argmax(lab == r)]].textured()]
    az = np.arange(0, 360, 15)
    for i, r in enumerate(todo):
        if progress:
            progress(i / len(todo))
        fs = np.nonzero(lab == r)[0]
        s = model.stacks[model.face_stack[fs[0]]]
        if s.direction is not None:
            out[fs] = np.radians(s.direction)
            continue
        n = body.n[fs].mean(0)
        looks = np.concatenate([direction(az, 0), direction(az, 30), direction(az, -30)])
        looks = looks[looks @ n > .05]
        best = None
        for c in candidates:
            m = replace(model, F=model.F[fs], face_stack=model.face_stack[fs], face_dir=np.full(len(fs), np.radians(c)), features=[], bare=None,
                        first=model.first)
            v = scatter(Body.of(m), f, looks, pol=pol, mats=mats, edges=False, bounces=False).sigma.mean() if len(looks) else 0
            if best is None or v < best[0] * .98:
                best = (v, c)
        out[fs] = np.radians(best[1])
    return out
