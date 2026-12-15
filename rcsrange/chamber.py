"""Where the radar's power goes in the virtual test chamber: the field across the room, and what the model's layers take in.

Chamber frame: the model's centre at the origin, the emitter on +x at distance r_tx, z up. The model is turned on its
turntable by `angle`, so the direction d in the chamber is Rz(angle) d in the model's own axes, and the emitter is
direction(angle, 0) as the Small Scale Range tab uses.

FIELD MAP: power density at points on a level plane through the model's centre, over the density of the emitter's wave
where the model stands. The wave from the emitter spreads as 1/distance^2. The model's echo toward each point is its
bistatic echo area sigma there, spreading as sigma / (4 pi r^2) (the radar equation; Knott, Shaeffer and Tuley, Radar
Cross Section, 2nd ed., section 2.2). The two are added as powers, without their phase, so the fringes where they
meet are not shown. Where the model blocks the straight line from the emitter, only the echo is counted: there the
shadow-forming forward lobe of physical optics cancels the wave, which this sum cannot show, so those points are marked.
The walls are taken as perfect absorbers.

ABSORBED: the power falling on each lit face, area x cos(incidence), split by the flat response of its layers at that
angle (stack.flat_response), with the emitter's field split into its TE and TM parts on that face, into reflected, absorbed
and passed through. Faces are taken one by one, as in physical optics;
bounces between faces and the power that passes through and meets the far wall are not followed.
"""
from __future__ import annotations

import numpy as np

from . import limits, rcs
from .const import C0
from .model import Model, face_geometry
from .rcs import Body, _pol_vectors, direction, scatter
from .stack import flat_response


MANY = 16                              # directions the graphics card adds up at a time


def _turn(angle):
    a = np.radians(angle)
    return np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1.0]])


def _toward_many(body, stacks, f, dt, drs, pol, bounces, tick, stop):
    """(sigma, warnings) of the echo of one distant emitter toward every direction drs, the graphics card adding up every
    direction in shared launches, or None where the card cannot do it all: then scatter() works direction by direction.
    Faces, bounces and edges are the ones scatter() adds."""
    from .gpu import device
    from .simulate import Cancelled
    use = list(np.unique(body.model.face_stack))
    if device() is None or pol in rcs.CIRCULAR or body.model.features or any(stacks[i].textured() for i in use) or rcs.has_hidden(body, stacks):
        return None

    def check():
        if stop and stop():
            raise Cancelled()
        limits.breathe(stop)                       # slower while the computer is past 85% busy
    first = rcs.scatter(body, f, dt, drs[:1], pol=pol, stacks=stacks, edges=False, bounces=False)     # for its notes
    warn, k, far = list(first.warnings), 2 * np.pi * f / C0, np.full(len(drs), np.inf)
    card = rcs.tracer(body, stacks, {}, use, f, None, None)
    tick(.1)
    out = np.zeros(len(drs), complex)
    for s in range(0, len(drs), MANY):             # in parts, so it can be stopped
        check()
        out[s:s + MANY] += card.faces_many(k, dt, drs[s:s + MANY], np.inf, far[s:s + MANY], pol, pol, None)
        if bounces and not body.convex:
            x, w = card.bounces_many(k, dt, drs[s:s + MANY], np.inf, far[s:s + MANY], pol, pol, None, 12 * rcs.MAX_RAYS)
            out[s:s + MANY] += x
            warn += w
        tick(.1 + .6 * min(1, (s + MANY) / len(drs)))
    if len(body.edges["a"]):                       # shared over the processor's threads, as in glow.Scene
        from concurrent.futures import ThreadPoolExecutor
        check()
        body.scene()                               # made once, before the threads share it
        notes = [[] for _ in drs]

        def one(j):
            if stop and stop():
                return 0j
            return rcs._edge_field(body, stacks, f, k, dt, drs[j], np.inf, np.inf, 1.0, pol, pol, None, None, notes[j]).sum()
        with ThreadPoolExecutor(max(1, min(8, limits.max_workers()))) as ex:      # each holds a copy of every edge
            for j, v in enumerate(ex.map(one, range(len(drs)))):
                out[j] += v
                tick(.7 + .3 * (j + 1) / len(drs))
        check()
        warn += [w for x in notes for w in x]
    return 4 * np.pi * np.abs(out) ** 2, warn


def field_map(model: Model, stacks, f, angle, room, r_tx=None, pol="V", n=41, step=3.0, bounces=False, progress=None, stop=None, gpu=False, body=None):
    """dict(x, y, level, scattered, shadow, sigma_az, sigma, warnings) on an n x n grid over the floor plan of the room.

    room: (width along x, depth along y, height). level: dB over the emitter's density at the model. scattered: the
    model's echo alone, in the same units. sigma: bistatic echo area (m2) toward each azimuth in sigma_az (chamber frame).
    Points inside the model, or nearer than one model size to its centre, are NaN. body: Body.of(model), when already made."""
    w, d, _ = (float(x) for x in room)
    r_tx = .46 * w if r_tx is None else float(r_tx)
    body = body or Body.of(model)
    R = _turn(angle)
    az = np.arange(-180.0, 180.0 + 1e-9, step)
    to_rx = direction(az, 0) @ R.T                                   # chamber directions in the model's own axes
    to_tx = np.broadcast_to(direction(angle, 0), to_rx.shape)
    tick = progress or (lambda x: None)
    sigma = np.empty(len(az))
    warn = []
    many = _toward_many(body, stacks, f, to_tx[0], to_rx, pol, bounces, lambda x: tick(.9 * x), stop) if gpu else None
    if many is not None:
        sigma, warn = many
    for s in range(0, len(az) if many is None else 0, 15):           # in parts, so it can be stopped
        if stop and stop():
            from .simulate import Cancelled
            raise Cancelled()
        limits.breathe(stop)                       # slower while the computer is past 85% busy
        r = scatter(body, f, to_tx[s:s + 15], to_rx[s:s + 15], pol=pol, stacks=stacks, edges=True, bounces=bounces, gpu=gpu)
        sigma[s:s + 15] = r.sigma
        warn += r.warnings
        tick(.9 * min(1, (s + 15) / len(az)))
    x, y = np.linspace(-w / 2, w / 2, n), np.linspace(-d / 2, d / 2, n)
    X, Y = np.meshgrid(x, y, indexing="ij")
    P = np.c_[X.ravel(), Y.ravel(), np.zeros(X.size)]
    r = np.linalg.norm(P, axis=1)
    near = r < max(model.size() / 2, 1e-6)
    a = np.degrees(np.arctan2(P[:, 1], P[:, 0]))
    sig = np.interp(a, az, sigma)
    scattered = sig / (4 * np.pi * np.maximum(r, 1e-9) ** 2)
    emitter = np.array([r_tx, 0, 0])
    to = P - emitter
    dist = np.linalg.norm(to, axis=1)
    incident = (r_tx / np.maximum(dist, 1e-9)) ** 2
    mid = (model.V.min(0) + model.V.max(0)) / 2
    # the rays are turned into the model's own axes, so the body's own ray tracer serves: none is built for each angle
    start, way = emitter @ R + mid, (to / np.maximum(dist, 1e-12)[:, None]) @ R
    hit = body.hit(np.repeat(start[None], len(P), 0), way)
    blocked = np.zeros(len(P), bool)
    on = np.flatnonzero(hit >= 0)
    if len(on):
        along = ((body.t[hit[on]].mean(1) - start) * way[on]).sum(1)
        blocked[on] = along < dist[on]                               # the model lies between the emitter and the point
    total = np.where(blocked, 0, incident) + scattered
    db = lambda v: np.where(near, np.nan, 10 * np.log10(np.maximum(v, 1e-30)))
    tick(1.0)
    return dict(x=x, y=y, level=db(total).reshape(n, n), scattered=db(scattered).reshape(n, n), shadow=(blocked & ~near).reshape(n, n),
                sigma_az=az, sigma=sigma, r_tx=r_tx, warnings=list(dict.fromkeys(warn)))


def absorbed(model: Model, stacks, f, angle, pol="V"):
    """dict(reflected, absorbed, through, lit, per_face) for the emitter's wave: shares of the power falling on the model.
    per_face: absorbed share of what falls on each face, NaN where the face is not lit."""
    d = direction(angle, 0)                                          # toward the emitter, model axes
    t, nrm, area = face_geometry(model.V, model.F)
    c = nrm @ d
    lit = c > 1e-6
    fs = model.face_stack
    share = np.full(len(model.F), np.nan)
    power = area * np.clip(c, 0, None)
    out = dict(reflected=0.0, absorbed=0.0, through=0.0)
    s_ = np.cross(nrm, d)                                            # square to the plane of incidence of each face
    big = np.linalg.norm(s_, axis=1)
    if pol in ("CS", "CO"):                                          # circular: half the power in each linear part
        te = np.full(len(model.F), .5)
    else:
        e = _pol_vectors(d, pol)                                     # the emitter's electric field
        te = np.where(big > 1e-9, (s_ @ e / np.maximum(big, 1e-300)) ** 2, .5)   # share of the power that is TE there
    for i in np.unique(fs[lit]):
        on = lit & (fs == i)
        th = np.arccos(np.clip(c[on], -1, 1))
        r = flat_response(stacks[i], f, th)
        R, A, T = (te[on] * np.asarray(r[x])[0] + (1 - te[on]) * np.asarray(r[x])[1] for x in ("R", "A", "T"))
        share[on] = A
        for name, v in (("reflected", R), ("absorbed", A), ("through", T)):
            out[name] += float((v * power[on]).sum())
    total = power.sum()
    if total <= 0:
        raise ValueError("No face of the model faces the emitter")
    return {**{k: v / total for k, v in out.items()}, "lit": float(total), "per_face": share}
