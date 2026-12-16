"""Whole wind tunnel runs for the window: a model or a wing section in, plain numbers and arrays out, so they save with the project.

The airflow uses the model's body before windows, ports and intakes are cut. Air passes through intakes and exhausts as
through an empty duct (ducts.py); engines are not simulated. Openings from deleted faces are sealed for calculations.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import replace

import re

import numpy as np

from . import limits, procs
from . import ducts, flight, flow, hot, openings, section, thrust
from . import wind as W
from .const import C0
from .materials import library

KNOT = flight.KNOT
# typical speed (Mach) and height (m) for each kind of flight, inside the ranges of data/aircraft/speeds.csv
SPEEDS = {"Approach": (.23, 0.0), "Cruise": (.85, 10700.0), "Engagement": (1.2, 9000.0), "Cruise without afterburner": (1.6, 12200.0),
          "Top speed": (2.0, 12200.0)}
CURVE = 4.0       # degrees to each side of the chosen angle in a detailed curve: three runs give its slope and its bend


def curve_angles(alpha):
    """The angles of a detailed curve, the chosen one first (user, 2026-12-14: five runs were too many)."""
    return [alpha, alpha - CURVE, alpha + CURVE]


ENVELOPE = (.15, .2, .3, .45, .6, .7)


def outside(m):
    """The surface the air sees, with its passages closed over by lids (see ducts.outside)."""
    return ducts.outside(m)[:2]


SMOOTH = dict(smooth=False, crease=30.0, passes=10)      # the Wind Tunnel's defaults: off, real edges at 30 degrees, as model.CREASE
_smoothed_cache = {}


def smoothed(V, F, crease=30.0, passes=10, lam=.5, mu=-.53):
    """(V, info): a faceted surface, such as an STL made for printing, rounded off for the airflow. Real edges are kept.

    Taubin's lambda|mu smoothing (G. Taubin, "A signal processing approach to fair surface design", SIGGRAPH 1995): each pass moves
    every node a share lam toward the average of its neighbours, then back by mu, so the body does not shrink as it would under
    plain averaging. An edge where faces meet at more than `crease` degrees is a real edge, such as a trailing edge or a wing tip:
    a node on one such edge line moves only along it, where the line runs on within 60 degrees of straight. A node where real edges
    meet, bend or end stays put, and so does a pointed tip: a node where the surface turns by more than `crease` in all (its angle
    deficit, 2 pi less the corner angles of its faces), such as the point of a nose cone. The faces and their
    order are kept, so layer stacks still match face by face. Nodes are only moved, so a coarse mesh stays coarse.
    info: largest node move in m, volume change as a share, and the largest kink between facets (degrees) before and after."""
    import scipy.sparse as sp
    V0, F = np.asarray(V, float), np.asarray(F, np.int64)
    e = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    face = np.tile(np.arange(len(F)), 3)
    edges, inv, count = np.unique(e, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    if (count != 2).any():
        raise ValueError("Smoothing needs a closed surface, where every edge joins two faces")
    order = np.argsort(inv, kind="stable")
    pair = face[order].reshape(-1, 2)                   # the two faces of each edge

    def unit(d):
        return d / np.maximum(np.linalg.norm(d, axis=-1), 1e-300)[..., None]

    def normals(X):
        n = np.cross(X[F[:, 1]] - X[F[:, 0]], X[F[:, 2]] - X[F[:, 0]])
        return n / np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]

    def kinks(X, on):
        n = normals(X)
        c = np.clip((n[pair[:, 0]] * n[pair[:, 1]]).sum(1), -1, 1)
        return float(np.degrees(np.arccos(c[on])).max()) if on.any() else 0.0

    n0 = normals(V0)
    real = (n0[pair[:, 0]] * n0[pair[:, 1]]).sum(1) < np.cos(np.radians(crease))
    N = len(V0)
    adj = lambda E: sp.coo_matrix((np.ones(2 * len(E)), (np.r_[E[:, 0], E[:, 1]], np.r_[E[:, 1], E[:, 0]])), (N, N)).tocsr()
    A, R = adj(edges), adj(edges[real])
    on_edge = np.asarray(R.sum(1)).ravel()
    P = V0[F]
    corner = np.stack([np.arccos(np.clip((unit(P[:, (k + 1) % 3] - P[:, k]) * unit(P[:, (k + 2) % 3] - P[:, k])).sum(1), -1, 1)) for k in range(3)], 1)
    tip = np.abs(2 * np.pi - np.bincount(F.ravel(), corner.ravel(), N)) > np.radians(crease)
    line = (on_edge == 2) & ~tip                        # on one real edge line: moves along it where the line runs on
    at = np.nonzero(line)[0]
    a, b = R.indices[R.indptr[at]], R.indices[R.indptr[at] + 1]
    line[at] = (unit(V0[a] - V0[at]) * unit(V0[b] - V0[at])).sum(1) < -.5
    free = (on_edge == 0) & ~tip
    W = sp.diags(free.astype(float)) @ A + sp.diags(line.astype(float)) @ R
    deg = np.asarray(W.sum(1)).ravel()
    moving = deg > 0
    X = V0.copy()
    for _ in range(int(passes)):
        for k in (lam, mu):
            L = np.zeros_like(X)
            L[moving] = (W @ X)[moving] / deg[moving, None] - X[moving]
            X += k * L
    vol = lambda Y: float(np.einsum("ij,ij->i", Y[F[:, 0]], np.cross(Y[F[:, 1]], Y[F[:, 2]])).sum() / 6)
    soft = ~real
    return X, dict(moved=float(np.linalg.norm(X - V0, axis=1).max()), volume=vol(X) / vol(V0) - 1,
                   kink_before=kinks(V0, soft), kink_after=kinks(X, soft), crease=float(crease), passes=int(passes))


def surface(m, o, base=None):
    """(V, F, note): the surface the airflow uses with the Wind Tunnel's settings o, smoothed when o asks for it.
    base: (V, F) of outside(m), when already made."""
    V, F = base or outside(m)
    if not o.get("smooth"):
        return V, F, None
    k = (hashlib.sha1(np.ascontiguousarray(V).tobytes() + np.ascontiguousarray(F).tobytes()).hexdigest(), float(o["crease"]), int(o["passes"]))
    if k not in _smoothed_cache:
        if len(_smoothed_cache) > 4:
            _smoothed_cache.pop(next(iter(_smoothed_cache)))
        _smoothed_cache[k] = smoothed(V, F, o["crease"], o["passes"])
    X, info = _smoothed_cache[k]
    size = max(np.ptp(V, axis=0).max(), 1e-12)
    note = (f"The airflow used a smoothed copy of the surface ({info['passes']} passes, edges sharper than {info['crease']:g}° kept): nodes moved up to "
            f"{1000 * info['moved']:.3g} mm ({100 * info['moved'] / size:.2g}% of the length), the largest kink between facets went from "
            f"{info['kink_before']:.1f}° to {info['kink_after']:.1f}°, and the volume changed by {100 * info['volume']:+.2f}%")
    if info["moved"] > .01 * size:
        note += (". That is more than 1% of the length, so this mesh is too coarse to smooth safely: refine it in the Model tab, "
                 "use fewer passes, or turn smoothing off")
    if info["kink_after"] > info["kink_before"] + .5:
        note += (". The facets got rougher, not smoother: bumps steeper than the edge angle are kept as edges. "
                 "Raise the edge angle, or turn smoothing off")
    return X, F, note


def whole(V, F, pieces=20000):
    """The real surface as it is, in small faces, for the detailed method."""
    b = W.prepare(V, F, 400)
    V, F = b.skin
    size = np.ptp(V, axis=0).max()
    limit = max(1.6 * np.sqrt(W.geometry(V, F)[2].sum() / pieces * 2.3), size / 400)
    src = np.arange(len(F))
    for _ in range(40):                                          # each long face is halved on its own; only pressures are read here
        P = V[F]
        L = np.linalg.norm(np.roll(P, -1, 1) - P, axis=2)
        on = (L.max(1) > limit)
        if not on.any() or len(F) > 12 * pieces:
            break
        i, k = np.flatnonzero(on), L[on].argmax(1)
        p, q, r = F[i, k], F[i, (k + 1) % 3], F[i, (k + 2) % 3]
        mid = len(V) + np.arange(len(i))
        V = np.vstack([V, (V[p] + V[q]) / 2])
        F = np.concatenate([F[~on], np.c_[p, mid, r], np.c_[mid, q, r]])
        src = np.concatenate([src[~on], src[i], src[i]])
    tips, noses = np.unique(b.noses, return_inverse=True)         # the sharp leading edges keep their own points
    noses = noses.reshape(-1, 2) + len(V)
    V = np.vstack([V, b.V[tips.astype(int)]])
    return replace(b, V=V, F=F, noses=noses, src=src, group=np.arange(len(F)), tails=np.zeros((0, 4), int), note=[], base=0.0)


def fine_mesh(m, b):
    """The model as imported, for drawing the result on: (V, F, split). Only faces longer than about two panels are halved
    (the shape stays exactly the same: a flat face in two flat halves), so the pressure, worked out on the solver's panels,
    shows across a big flat face and not as one colour. Faces that are already small are never touched."""
    V, F = np.asarray(m.V, float), np.asarray(m.F, np.int64)
    if not len(F):
        return V, F, False
    area = float(W.geometry(b.V, b.F)[2].mean())
    limit = 2.3 * np.sqrt(area)                                      # about 1.5 times the edge of a panel
    most = len(F) + 12 * len(b.F)
    split = False
    for _ in range(40):
        P = V[F]
        L = np.linalg.norm(np.roll(P, -1, 1) - P, axis=2)
        on = L.max(1) > limit
        if not on.any() or len(F) > most:
            break
        split = True
        i, k = np.flatnonzero(on), L[on].argmax(1)
        p, q, r = F[i, k], F[i, (k + 1) % 3], F[i, (k + 2) % 3]
        mid = len(V) + np.arange(len(i))
        V = np.vstack([V, (V[p] + V[q]) / 2])
        F = np.concatenate([F[~on], np.c_[p, mid, r], np.c_[mid, q, r]])
    return V, F, split


def face_map(V, F, b):
    """For each face of (V, F), the solver panel of b nearest to it on the same side, or -1 where none is near (a part left out
    of the wind). The pressure is worked out on the panels but shown on these faces."""
    from scipy.spatial import cKDTree
    if not len(F):
        return np.zeros(0, np.int32)
    cm, nm, _ = W.geometry(V, F)
    if (np.cross(V[F[:, 0]], V[F[:, 1]]) * V[F[:, 2]]).sum() < 0:        # outward, as W.prepare makes the panels
        nm = -nm
    cb, nb, ab = W.geometry(b.V, b.F)
    k = min(4, len(cb))
    d, j = cKDTree(cb).query(cm, k=k)
    d, j = d.reshape(len(cm), k), j.reshape(len(cm), k)
    pick = (nb[j] * nm[:, None, :]).sum(2).argmax(1)                  # of the nearest few, the one facing the same way
    rows = np.arange(len(cm))
    near = d[rows, pick] <= 3 * np.sqrt(float(ab.sum()) / len(cb)) + 1e-9 * max(float(np.ptp(V, axis=0).max()), 1.0)
    return np.where(near, j[rows, pick], -1).astype(np.int32)


def through(b, pas, air, mach, quick=False, rule="speed"):
    """(body, notes): the body with air blown through the lids of its passages and the force of the air inside them.
    rule: how the duct treats the air, see ducts.py."""
    if not pas.mouths:
        return b, []
    s = ducts.solve(pas, air, mach, b.area, b.centre, b.chord, rule)
    notes = ducts.notes(pas, s)
    if not pas.open:
        return b, notes
    lid0, _, cp0, jet0 = ducts.per_face(pas, s, len(b.skin[1]))
    code = pas.code(len(b.skin[1]))[b.src]
    _, n, a = W.geometry(b.V, b.F)
    blow, missing = np.zeros(len(b.F)), []
    for i, (x, r) in enumerate(zip(pas.mouths, s.per_mouth)):
        on = code == i
        if a[on].sum() <= 0:
            missing.append(x.name)
            continue
        blow[on] = r["blow"] * x.lid / a[on].sum()          # the same flow, over the faces that stand for the lid
    if missing:
        blow[:] = 0
        notes.append("The quick method's panels do not reach " + ", ".join(missing) + ", so air is not blown through the passages there; "
                     "the force of the air inside them is still counted. The detailed method shows their effect on the air nearby")
    k = dict(lid=lid0[b.src], blow=blow, jet=jet0[b.src] * (blow != 0)[:, None], lid_cp=cp0[b.src], duct=(s.force, s.moment))
    if quick:                                                # a jet fills that much of a blunt tail
        k["base"] = max(b.base - sum(x.area * max(-x.n[0], 0) for x in pas.mouths if x.out), 0.0)
    return replace(b, **k), notes


def method_for(mach, wish):
    """(method, why the wish cannot be followed or None)."""
    if mach > W.TOP + 1e-9:
        raise ValueError(f"The wind tunnel stops at Mach {W.TOP:g}")
    if W.QUICK_MACH + 1e-9 < mach < W.HYPER and wish == "Quick":
        return "Detailed", (f"From Mach 0.7 to {W.HYPER:g} only the detailed method is offered. Air speeds up over the body and passes the speed of sound, "
                            "and the shock waves that follow cannot be shown by the quick method")
    if mach <= 0 and wish == "Detailed":
        return "Quick", "With no wind there is no airflow to calculate"
    if mach < flow.LOW and wish == "Detailed":
        return "Detailed", (f"Below Mach {flow.LOW:g} (about 3.4 m/s at sea level) the detailed method calculates the airflow at Mach {flow.LOW:g}: "
                            "slower than that, its pressure differences near the rounding of the numbers it uses. The air is incompressible at both "
                            "speeds, so the pressure coefficients, lift and drag are the same. Friction is for the speed chosen")
    return wish, None


def _plain(r):
    out = dict(alpha=r.alpha, beta=r.beta, mach=r.mach, lift=r.lift, drag=r.drag, side=r.side, pitch=r.pitch, roll=r.roll, yaw=r.yaw,
               vortex=r.vortex, parts=dict(r.parts), force=r.force.tolist(), moment=r.moment.tolist(), method=r.method)
    return out


def d_q(air, mach):
    """Dynamic pressure, Pa."""
    return .5 * air.rho * (mach * air.a) ** 2


def dressed(m, body, mach, height, warmer=0.0, mats=None):
    """The body with the surface finish and skin temperatures of its layers, for the friction."""
    return hot.dress(body, m, mats or library(), mach, W.atmosphere(height, warmer))


def _fine_layer(b, r, f, folder, o, mach, stop):
    """PyFR next to the craft on top of the OpenCL solution (fine.run): its forces and skin pressure replace the coarse
    ones for the chosen angle. Without WSL set up, the OpenCL result stands, and the note says what is missing."""
    from . import fine, solvers, wslpyfr
    try:
        st = wslpyfr.status()
    except (OSError, subprocess.TimeoutExpired) as e:
        return r, f"Fine: WSL could not be asked about the solver next to the craft, so the OpenCL result is shown. {e}"
    if not st.ready:
        return r, "Fine: the solver next to the craft (PyFR in WSL) is not set up, so the OpenCL result is shown. " + "; ".join(st.problems)
    try:
        x = fine.run(b, r, f, folder, o["alpha"], o["beta"], max(mach, flow.LOW), status=st, stop=stop)
    except fine.LayerFailed as e:                                 # the OpenCL result stands, and the note says why
        return r, f"Fine: the layer next to the craft could not be meshed, so the OpenCL result is shown. {e}"
    except solvers.Failed as e:                                   # a finished run is not thrown away for its last refinement
        return r, f"Fine: the solver next to the craft failed, so the OpenCL result is shown. {e}"
    ax = W.wind_axes(o["alpha"], o["beta"])
    r = replace(r, cp=x.cp.astype(r.cp.dtype), force=x.force, lift=x.lift, drag=x.drag, side=float(ax[1] @ x.force),
                pitch=float(-x.moment[1]), method="Detailed + PyFR")
    return r, (f"Fine: PyFR solved the air touching the craft ({x.cells:,} cells, on {x.backend.upper()}), inside the OpenCL solution "
               f"for the rest of the tunnel. Its forces include no friction. Lift moved by {x.sway:.0%} over its last {fine.LAST} steps, "
               "and is their mean. Pressure at a round nose reads high where the skin is faceted")


def airflow_file(name, o):
    """Where a detailed run keeps its air and surface data (flow.save_npz), in the program's own folder."""
    from .const import user_dir
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:60] or "model"
    folder = user_dir() / "airflow"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{safe}_M{o['mach']:g}_a{o['alpha']:g}_b{o['beta']:g}_{o['detail']}.npz"


def run(m, o, progress=None, stop=None, gpu=True, mats=None):
    """Airflow over a model. o: mach, alpha, beta, height, warmer, method, detail, curve (True for a range of angles)."""
    air = W.atmosphere(o["height"], o.get("warmer", 0.0))
    method, why = method_for(o["mach"], o["method"])
    V0, F0, pas = ducts.outside(m)
    V, F, smooth_note = surface(m, o, (V0, F0))
    shut = not o.get("through", True) and bool(pas.mouths)
    if shut:
        pas = ducts.Passages([])
    mach = o["mach"]
    tick = progress or (lambda x: None)
    angles = [o["alpha"]]
    if method == "Quick" and mach >= W.HYPER:                    # modified Newtonian on the real surface
        b = dressed(m, whole(V, F, {"Quick": 4000, "Normal": 12000, "Fine": 30000}[o["detail"]]), mach, o["height"], o.get("warmer", 0.0), mats)
        b, duct_notes = through(b, pas, air, mach)
        re = max(W.reynolds(air, mach, b.chord), 1e4)
        main = W.newtonian(b, o["alpha"], o["beta"], mach, re)
        rows = [W.newtonian(b, a, o["beta"], mach, re) for a in flight.ALPHAS] if o["curve"] else []
        tick(.9)
        air_lines, jumps = surface_lines(b, main.flow), np.zeros((0, 3))
    elif method == "Quick":
        b = dressed(m, W.prepare(V, F, W.PANELS[o["detail"]], marks=(m.air or {}).get("edges")), mach, o["height"], o.get("warmer", 0.0), mats)
        b, duct_notes = through(b, pas, air, mach, quick=True)
        re = max(W.reynolds(air, max(mach, .01), b.chord), 1e4)
        q = W.Quick(b, mach, None, stop)
        tick(.4)
        main = q.run(o["alpha"], o["beta"], re=re)
        rows = []
        if o["curve"]:
            for i, a in enumerate(flight.ALPHAS):
                if stop and stop():
                    raise W.Stopped
                limits.breathe(stop)                       # slower while the computer is past 85% busy
                rows.append(q.run(a, o["beta"], re=re))
                tick(.4 + .5 * (i + 1) / len(flight.ALPHAS))
        air_lines = _joined(field_lines(b, W.QuickField(q, o["alpha"], o["beta"]), o["alpha"], o["beta"]), surface_lines(b, main.flow, 35))
        jumps = np.zeros((0, 3))
    else:
        b = whole(V, F)
        b = dressed(m, b, mach, o["height"], o.get("warmer", 0.0), mats)
        b, duct_notes = through(b, pas, air, mach)
        re = max(W.reynolds(air, mach, b.chord), 1e4)
        rows = []
        solve_at = max(mach, flow.LOW)                            # slower air: the same pressure coefficients as at the lowest Mach number
        if o["curve"]:                                           # one angle at a time, each from the air of the nearest one done
            angles = curve_angles(o["alpha"])
        done, extra_notes = [], []
        cells = flow.cells_for(b, o["detail"], gpu)
        for i, a in enumerate(angles):
            warm = min(done, key=lambda d: abs(d[0] - a))[1] if done else o.get("warm")      # another speed's air, at first
            r, f = flow.solve(b, a, solve_at, o["beta"], o["detail"], re, lambda x, _: tick((i + x) / len(angles) * .97), stop, cells=cells, card=gpu,
                              warm=warm)
            done.append((a, r.state))
            r.mach = mach
            rows.append(r)
            if i == 0:
                main, air_lines, jumps = r, field_lines(b, f, o["alpha"], o["beta"]), shocks(f, b)
                volume = airflow_file(m.name, o)
                if o["detail"] == "Fine" and o.get("fine_layer", True):
                    r, fine_note = _fine_layer(b, r, f, volume.with_suffix(""), o, mach, stop)
                    extra_notes.append(fine_note)
                flow.save_npz(volume, b, r, f)
        rows = sorted(rows, key=lambda r: r.alpha) if o["curve"] else []
    for r in [main] + rows:                                       # never show a result that has blown up (user's Reclaimer, 2026-12-14)
        worst = max(abs(float(r.lift)), abs(float(r.drag)))
        if not np.isfinite(worst) or worst > flow.MOST_FORCE:
            raise ValueError(f"The {method.lower()} method failed on this shape at {r.alpha:g}° (a force coefficient of {worst:.3g}, "
                             "which no real body reaches), so no result is shown. Check the surface in the Model tab, or try the other method")
    tick(1.0)
    top, how = flight.stall_angle(b, mach, o["height"])
    notes = list(dict.fromkeys(([why] if why else []) + ([smooth_note] if smooth_note else []) + main.note + [n for r in rows for n in r.note]))
    if method == "Detailed":
        notes.append("The detailed method counts friction as drag only, so its lift is a few percent too high")
    notes += duct_notes + W.gas_notes(air, mach) + (extra_notes if method == "Detailed" else [])
    if shut:
        notes.append("The passages are closed over for this run, as asked")
    if o["alpha"] > top:
        notes.append(f"This angle is past the estimated stall at {top:.0f}°, so the lift shown is too high")
    d = _plain(main)
    if method == "Detailed":
        d["volume_file"] = str(volume)
        if o.get("keep_state") and done:                          # to start the next speed from (not saved)
            d["_state"] = (*done[0][1], solve_at)
    d["friction"] = hot.friction_table(m, b, mats or library(), max(mach, .01), air)
    d.update(model=m.name, height=o["height"], speed=mach * air.a, q=float(d_q(air, mach)), re=float(re), area=b.area, span=b.span,
             chord=b.chord, centre=b.centre.tolist(), V=b.V.astype(np.float32), F=b.F.astype(np.int32), cp=main.cp.astype(np.float32),
             lines=air_lines, shocks=jumps.astype(np.float32), notes=notes, stall=top, stall_how=how, tails=b.V[b.tails[:, :2]].astype(np.float32),
             curve=dict(alpha=[r.alpha for r in rows], lift=[r.lift for r in rows], drag=[r.drag for r in rows], pitch=[r.pitch for r in rows]),
             )
    Vd, Fd, split = fine_mesh(m, b)                            # the model as imported, to draw the result on in full detail
    d["face_of"] = face_map(Vd, Fd, b)                         # each of its faces -> the solver panel nearest it
    if split:                                                  # only where big faces were halved is a mesh of its own kept
        d["draw_V"], d["draw_F"] = Vd.astype(np.float32), Fd.astype(np.int32)
    return d


# ---------------------------------------------------------------- drawing the air

def _pack(rows, speeds=None):
    """Lines of different length as one array of points and their lengths, with the air's speed at each point as a
    share of the free stream's (speed), so the drawn air can move as fast as the air does."""
    keep = [i for i, r in enumerate(rows) if len(r) > 2]
    pts = [np.asarray(rows[i], np.float32) for i in keep]
    sp = [np.asarray(speeds[i], np.float32) for i in keep] if speeds is not None else [np.ones(len(r), np.float32) for r in pts]
    return dict(points=np.concatenate(pts) if pts else np.zeros((0, 3), np.float32), count=[len(r) for r in pts],
                speed=np.concatenate(sp) if sp else np.zeros(0, np.float32))


def _joined(*packs):
    """Packed lines put together."""
    return dict(points=np.concatenate([p["points"] for p in packs]), count=[c for p in packs for c in p["count"]],
                speed=np.concatenate([p.get("speed", np.ones(len(p["points"]), np.float32)) for p in packs]))


def surface_lines(b, speed, n=70, steps=160):
    """Paths of the air along the surface."""
    from scipy.spatial import cKDTree
    c, nn, a = W.geometry(b.V, b.F)
    size = float(np.ptp(b.V, axis=0).max())
    tree = cKDTree(c)
    front = c[:, 0] > np.quantile(c[:, 0], .35)
    rng = np.random.default_rng(1)
    start = rng.choice(len(c), min(n, int(front.sum())), replace=False, p=np.where(front, a, 0) / a[front].sum())
    P, f, h, wide = c[start].copy(), start, size / 120, np.sqrt(a)
    rows, live = [[p] for p in P], np.ones(len(P), bool)
    fast = [[float(np.linalg.norm(speed[k]))] for k in f]
    for _ in range(steps):
        v = speed[f]
        s = np.linalg.norm(v, axis=1)
        live &= s > .05
        if not live.any():
            break
        Q = P + h * v / np.maximum(s, 1e-9)[:, None]
        d, near = tree.query(Q, k=8)
        turn = (nn[near] * nn[f][:, None]).sum(-1) < .2           # not through to the other side of a thin wing
        near = near[np.arange(len(Q)), np.where(turn, np.inf, d).argmin(1)]
        gone = turn.all(1) | (np.where(turn, np.inf, d).min(1) > np.maximum(h, wide[near]))
        live &= ~gone
        Q -= ((Q - c[near]) * nn[near]).sum(1)[:, None] * nn[near]
        for i in np.flatnonzero(live):
            rows[i].append(Q[i] + size / 500 * nn[near[i]])
            fast[i].append(float(np.linalg.norm(speed[near[i]])))
        P, f = np.where(live[:, None], Q, P), np.where(live, near, f)
    return _pack(rows, fast)


def field_lines(b, f, alpha, beta, n=9, steps=420):
    """Paths of the air past the model, started ahead of it."""
    lo, hi = b.V.min(0), b.V.max(0)
    size = float((hi - lo).max())
    u = W.wind_vector(alpha, beta)
    y = np.linspace(lo[1], hi[1], 2 * n + 1) * .98 + .02 * b.centre[1]
    T = b.V[b.F]
    P = []
    for q in y:                                                  # just above and below the leading edge of each slice
        cut = W._slice(T, q)
        if len(cut):
            at = cut.reshape(-1, 2)[cut.reshape(-1, 2)[:, 0].argmax()]
            P += [[at[0], q, at[1]] + np.array([0, 0, k * size]) for k in (-.04, -.008, .008, .04)]
    P = np.array(P) - u * .25 * size
    h, rows, live = size / 110, [[p] for p in P], np.ones(len(P), bool)
    fast = [[1.0] for _ in P]
    for _ in range(steps):
        v, _, _, ok = f.at(P)
        s = np.linalg.norm(v, axis=1)
        half, _, _, ok2 = f.at(P + h / 2 * v / np.maximum(s, 1e-6)[:, None])
        s2 = np.linalg.norm(half, axis=1)
        live &= P[:, 0] > lo[0] - .8 * size
        Q = P + h * half / np.maximum(s2, 1e-6)[:, None]
        free = ok & ok2 & (s2 > .03)
        if hasattr(f, "slide"):                                  # a step into the body goes along its skin instead of ending there
            free &= f.at(Q)[3]
            k = np.flatnonzero(live & ~free)
            if len(k):
                Q[k], free[k] = f.slide(P[k], h)
                s2[k] = np.linalg.norm(f.at(Q[k])[0], axis=1)
        live &= free
        if not live.any():
            break
        P = np.where(live[:, None], Q, P)
        for i in np.flatnonzero(live):
            rows[i].append(P[i].copy())
            fast[i].append(float(s2[i]))
    return _pack(rows, fast)


def shocks(f, body, most=5000):
    """Places where the air crosses a shock: it meets a steep rise in pressure faster than sound, measured along that rise."""
    nx, ny, nz = f.box.shape
    q = f.q.reshape(5, nz, ny, nx)
    if f.mach < .5:
        return np.zeros((0, 3))
    p, c = q[4], f.box.c
    g = [np.gradient(p, c[a], axis=2 - a) if len(c[a]) > 1 else np.zeros_like(p) for a in range(3)]
    size = np.sqrt(sum(x * x for x in g))
    wide = [np.diff(e) for e in f.box.edges]
    step = sum(np.abs(g[a]) / np.maximum(size, 1e-12) * wide[a].reshape([-1 if k == 2 - a else 1 for k in range(3)]) for a in range(3))
    along = sum(q[1 + a] * g[a] for a in range(3)) / np.maximum(size, 1e-12)
    inside = f.box.link.reshape(nz, ny, nx) == -2
    beside = f.box.link.reshape(nz, ny, nx) >= 0
    on = (along / np.sqrt(1.4 * p / q[0]) > 1) & (size * step / p > .06) & ~inside & ~beside
    k = np.flatnonzero(on)
    lo, hi, far = body.V.min(0), body.V.max(0), .3 * np.ptp(body.V, axis=0).max()
    P = f.box.middle(k)
    k = k[((P > lo - far) & (P < hi + far)).all(1)]              # further out they only hide the model
    if len(k) > most:
        k = np.random.default_rng(0).choice(k, most, replace=False)
    P = f.box.middle(k)
    if f.half and len(P):
        P = np.concatenate([P, P * [1, -1, 1] + [0, 2 * f.y0, 0]])
    return P


# ---------------------------------------------------------------- echo of edges

def edge_echoes(m, f, pol="V", azimuths=(0.0,), elevation=0.0, mats=None):
    """The strongest echo of each straight sharp edge over the given directions, in m2: (ends (n, 2, 3), echo area, all edges together)."""
    from .rcs import Body, _edge_field, direction
    body = Body.of(m)
    E = body.edges
    n = len(E["a"])
    if not n:
        return np.zeros((0, 2, 3)), np.zeros(0), 0.0
    k = 2 * np.pi * f / C0
    ends = np.stack([E["a"], E["b"]], 1)
    d = ends[:, 1] - ends[:, 0]
    d /= np.linalg.norm(d, axis=1)[:, None]
    # pieces of one straight edge echo as one
    key = np.round(ends / (1e-5 * body.size)).astype(np.int64)
    at, top = {}, np.arange(n)

    def root(i):
        while top[i] != i:
            top[i] = top[top[i]]
            i = top[i]
        return i
    for i in range(n):
        for e in (0, 1):
            for j in at.setdefault(tuple(key[i, e]), []):
                if abs(d[i] @ d[j]) > .9999:
                    top[root(i)] = root(j)
            at[tuple(key[i, e])].append(i)
    group = np.unique([root(i) for i in range(n)], return_inverse=True)[1]
    best, whole_ = np.zeros(group.max() + 1), 0.0
    for a in np.atleast_1d(azimuths):
        u = np.asarray(direction(float(a), elevation), float).reshape(3)
        x = _edge_field(body, m.stacks, f, k, u, u, np.inf, np.inf, True, pol, pol, None, mats, [])
        s = np.bincount(group, x.real, len(best)) + 1j * np.bincount(group, x.imag, len(best))
        best = np.maximum(best, 4 * np.pi * np.abs(s) ** 2)
        whole_ = max(whole_, 4 * np.pi * abs(x.sum()) ** 2)
    return ends, best[group], float(whole_)


def nose_echo(radius, wedge, f, pol="V", level=True):
    """Echo area per square metre of length of a straight leading edge seen square-on: sharp (radius 0) or rounded.

    Sharp: Ufimtsev's edge wave. Rounded: the broadside echo of a cylinder, 2 pi r / wavelength, from physical optics.
    Near a wavelength over 2 pi neither holds well; the larger of the two is returned there. wedge: angle of the metal, degrees.
    """
    from .rcs import ufimtsev
    out = np.radians(360 - wedge)
    f1, g1 = ufimtsev(np.array([out / 2]), np.array([out]), phi0=np.array([out / 2]))
    along = (pol == "H") == level                                # electric field along the edge
    sharp = float(np.abs(f1[0] if along else g1[0]) ** 2 / np.pi)
    return np.maximum(sharp, 2 * np.pi * np.asarray(radius, float) * f / C0)


def nose_study(P, chord, f, pol="V", re=6e6, mach=.2, radii=None, progress=None, stop=None):
    """Lift, drag and edge echo of one section against the radius of its leading edge."""
    r0 = section.nose_radius(P)
    radii = np.array([.002, .004, .007, .011, .016, .022, .03]) if radii is None else np.asarray(radii, float)
    n = int(np.argmin(P[:, 0]))
    up, lo = P[n:], P[:n + 1][::-1]
    rise = [np.degrees(np.arctan2(abs(np.interp(.1, s[:, 0], s[:, 1]) - np.interp(.02, s[:, 0], s[:, 1])), .08)) for s in (up, lo)]
    wedge = float(np.clip(sum(rise), 2, 120))
    top, drag, echo = [], [], []
    for i, r in enumerate(radii):
        if stop and stop():
            raise W.Stopped
        limits.breathe(stop)                       # slower while the computer is past 85% busy
        d = section.polar(section.with_nose(P, r), re, mach, 0, 20, 1)
        top.append(d["stall"][1] if d["stall"] else float(d["cl"].max()))
        drag.append(float(d["cd"].min()))
        echo.append(float(nose_echo(r * chord, wedge, f, pol)))
        if progress:
            progress((i + 1) / len(radii))
    return dict(radius=radii, top=np.array(top), drag=np.array(drag), echo=np.array(echo), now=r0, wedge=wedge, chord=chord, freq=f, pol=pol)


# ---------------------------------------------------------------- flight

def fly(m, o, kind="aerodynamics", curve=None, progress=None, stop=None, mats=None):
    """Aerodynamic forces at the chosen angle and the static stability about the centre of gravity. No mass, engine or thrust.

    The centre of gravity is the one typed, or the centre of the enclosed volume at uniform density. Legacy control-surface
    settings are ignored: the geometry stays static."""
    if kind != "aerodynamics":
        raise ValueError("Only the aerodynamic analysis is available. Powered, gliding and hover analysis is parked")
    s = flight.settings(m)
    cg = flight.centre_of_gravity(m, s["cg"])
    V0, F0, pas = ducts.outside(m)
    V, F, smooth_note = surface(m, o, (V0, F0))
    # PARKED: hover analysis; engine thrust is out of scope. Kept for reimplementation.
    # if kind == "hover":
    #     j = thrust.balance(m, o["height"], 0.0, o.get("warmer", 0.0))
    #     b = dressed(m, W.prepare(V, F, 600), .2, o["height"], o.get("warmer", 0.0), mats)
    #     h = flight.hover(m, s["mass"], cg, b.centre, j, o["ground"])
    #     low = [flight.hover(m, s["mass"], cg, b.centre, j, g) for g in np.linspace(.2, 6, 13) * b.chord]
    #     t = flight.table(b, min(.2, W.QUICK_MACH), s["controls"], o["height"], progress, stop)
    #     c = flight.transition(t, s["mass"], air, j) if j["rows"] else None
    #     return dict(kind=kind, limit=j["limit"], share=j["share"], rows=_rows(j), weight=h["weight"], lift=h["lift"], change=h["change"], how=h["how"], ok=h["ok"],
    #                 why=h["why"], shares=None if h["share"] is None else h["share"].tolist(), ground=(np.linspace(.2, 6, 13) * b.chord).tolist(),
    #                 ground_lift=[x["lift"] for x in low], change_over=c and {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in c.items()}, notes=[])
    mach, notes = o["mach"], [smooth_note] if smooth_note else []
    b = dressed(m, W.prepare(V, F, W.PANELS["Quick"]), min(mach, W.QUICK_MACH), o["height"], o.get("warmer", 0.0), mats)
    if o.get("through", True):
        b, more = through(b, pas, W.atmosphere(o["height"], o.get("warmer", 0.0)), min(mach, W.QUICK_MACH), quick=True, rule="lossless")
        notes += more
    t = flight.table(b, min(mach, W.QUICK_MACH), (), o["height"], progress, stop)
    if mach > W.QUICK_MACH:
        if not curve or len(curve["alpha"]) < 3:
            raise ValueError("Above Mach 0.7, first calculate the airflow with a curve against angle, with the detailed method, or the quick one from Mach 5")
        a = np.asarray(curve["alpha"], float)
        keep = {k: np.interp(a, t.alpha, getattr(t, k)) for k in ("dlift", "ddrag", "dpitch")}
        t = replace(t, mach=mach, alpha=a, lift=np.array(curve["lift"]), drag=np.array(curve["drag"]), pitch=np.array(curve["pitch"]), top=min(t.top, float(a[-1])),
                    method="Detailed", **keep)
    notes += t.note
    stable = flight.margin(t, cg)
    lift, drag, pitch = t.at(o["alpha"])
    return dict(kind=kind, notes=notes, stable=stable, lift=float(lift), drag=float(drag), pitch=float(pitch), cg=cg.tolist())
    # PARKED: gliding and powered flight; they need mass, trim by control surfaces and engine thrust. Kept for reimplementation.
    # air = W.atmosphere(o["height"], o.get("warmer", 0.0))
    # if kind == "gliding":
    #     g = flight.gliding(t, s["mass"], cg, air)
    #     if not g["held"]:
    #         notes.append("The controls cannot hold the nose at these angles, so the figures assume that something does")
    #     return dict(kind=kind, notes=notes, stable=stable, **{k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in g.items()})
    # j = thrust.balance(m, o["height"], mach, o.get("warmer", 0.0))
    # p = flight.powered(t, s["mass"], cg, air, j)
    # return dict(kind=kind, notes=notes, stable=stable, limit=j["limit"], share=j["share"], rows=_rows(j), intakes=j["intakes"], level=dict(p["level"].__dict__), climb=p["climb"], turn=p["turn"],
    #             ram=j["ram"], gross=j["gross"])


# PARKED: engine thrust and flight envelopes are out of scope (static aircraft); kept for reimplementation.
# def _rows(j):
#     return [{k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in r.items()} for r in j["rows"]]


def measure(m, o):
    """What the Wind Tunnel tab needs to know of a model before a run, made in one go so it can run in a helper process:
    a large model takes minutes (the Reclaimer, 982,002 faces: 11 s for its passages, 4 minutes for its panels), and a
    thread would still hold up the window, since Python runs one thread at a time (88 s at once, 2026-12-14).
    Returns dict(shape: shape_key, body: wind.Body or the reason there is none, cg: estimated centre of gravity or None,
    passages: ducts.Passages)."""
    try:
        passages = ducts.outside(m)[2]
    except ValueError:
        passages = ducts.Passages([])
    try:
        body = W.prepare(*surface(m, o)[:2], 400)
    except ValueError as e:
        body = str(e)
    return dict(shape=shape_key(m), body=body, cg=flight.estimated_cg(m), passages=passages)


IN_PROCESS = 50_000          # faces: smaller models are measured in a thread, as a helper process takes 2-3 s to start


def _measure_child(q, m, o):
    import traceback
    try:
        q.put(("ok", measure(m, o)))
    except BaseException:                                         # noqa: BLE001  sent back whole and raised in the parent
        q.put(("error", traceback.format_exc()))


def measure_apart(m, o, stop=lambda: False):
    """measure(m, o), in a helper process for a large model so the window is never held up; stop() ends it early."""
    if len(m.F) < IN_PROCESS:
        return measure(m, o)
    try:
        kind, got = procs.apart(_measure_child, (m, o), stop=stop)
    except procs.Died as e:
        raise RuntimeError(f"Measuring the model stopped ({e})") from None
    if kind == "error":
        raise RuntimeError("Measuring the model failed:\n" + got)
    return got


def shape_key(m):
    V, F = outside(m)
    h = hashlib.sha1(np.ascontiguousarray(V).tobytes() + np.ascontiguousarray(F).tobytes())
    return h.hexdigest()[:16]


# PARKED: engine thrust and flight envelopes are out of scope (static aircraft); kept for reimplementation.
# def jets_key(m):
#     return [[f["name"], f.get("jet"), f.get("recovery"), openings.flow_area(f), f["at"], f["n"]] for f in thrust.every(m)]


# PARKED: engine thrust and flight envelopes are out of scope (static aircraft); kept for reimplementation.
# def envelope_key(m):
#     """Changes when what the model can fly may have changed."""
#     return json.dumps([shape_key(m), m.air, jets_key(m), hot.key(m)], sort_keys=True, default=str)


# PARKED: engine thrust and flight envelopes are out of scope (static aircraft); kept for reimplementation.
# def envelope(m, height, progress=None, stop=None, machs=ENVELOPE, mats=None):
#     """What the model can fly at several speeds up to Mach 0.7, for the test range."""
#     s = flight.settings(m)
#     if s["mass"] <= 0:
#         raise ValueError("Type the mass first")
#     cg = flight.centre_of_gravity(m, s["cg"])
#     b = W.prepare(*outside(m), W.PANELS["Quick"])
#     tables = [flight.table(dressed(m, b, x, height, 0.0, mats), x, s["controls"], height, lambda q, i=i: progress and progress((i + q) / len(machs)), stop, (-4.0, 0.0, 4.0, 8.0, 14.0, 20.0, 25.0))
#               for i, x in enumerate(machs)]
#     e = flight.envelope(tables, s["mass"], cg, lambda x: thrust.balance(m, height, x), height)
#     e["hover"] = flight.hover(m, s["mass"], cg, b.centre, thrust.balance(m, height), 100 * b.chord)["ok"]
#     return e
