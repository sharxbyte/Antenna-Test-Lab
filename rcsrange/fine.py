"""Fine wind-tunnel runs: PyFR, in WSL, on a thin layer of air touching the craft (ROADMAP §15).

Our OpenCL solver works out the air over the whole tunnel first (flow.solve). This module then meshes only the air next to
the model, out to a box a fraction of its size away, with gmsh; gives each side of that box the state the OpenCL solution
has there; and runs PyFR's Euler solver on it, on the graphics card through HIP or CUDA, or on the processor as a last
resort. Units inside PyFR: density and wind speed 1, so the free pressure is 1 / (gamma Mach^2) and a pressure
coefficient is (p - p_free) / 0.5.
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import limits, simplify, solvers, wslpyfr
from . import wind as W

G = 1.4
SIDES = ("xlo", "xhi", "ylo", "yhi", "zlo", "zhi")
MOST = 600_000              # most tetrahedra in the layer: at order 2, ten points each, within a few GB of the card
BYTES_PER_CELL = 4_000      # gmsh's memory while meshing, per tetrahedron (measured: 1.1 kB, with margin)
ORDER = 1                   # order 2 blew up after seven steps on the test wing; order 1 is tested
NEAR = 1 / 60               # cell size at the skin, over the model's largest size
FAR = 1 / 8                 # cell size at the box, likewise
WORST = 1e-4                # least shape quality (gmsh gamma: 1 for a regular tetrahedron): below it a cell is flat
SKIN_TOLERANCES = (.003, .01, .02)   # how far the skin may move when thinned, over the finest cell size, in the order tried
CURVE = 8                   # cells round a full turn of a curved skin
LAST = 3                    # backward-Euler steps averaged for the forces
GROW = 10                   # most a cell's pseudo step may grow over the smallest cell's: 30 went to NaN on the test wing
PSEUDO_MOST = 2000          # pseudo-time iterations in each backward-Euler step at most: 200 left the test wing's lift 3 times too high


class MeshFailed(RuntimeError):
    """gmsh could not mesh the air round one version of the skin."""


class LayerFailed(RuntimeError):
    """No skin preparation gave gmsh a layer it could mesh; the message lists each attempt."""


@dataclass
class Layer:
    folder: Path
    lo: np.ndarray
    hi: np.ndarray
    cells: int
    smallest: float = 0.0     # least inner radius of any cell
    near: float = 0.0         # cell size at the skin
    states: dict = field(default_factory=dict)    # side: Side, in PyFR's units


def box_of(V, gap):
    lo, hi = V.min(0), V.max(0)
    pad = gap * float(np.ptp(V, axis=0).max())
    return lo - pad, hi + pad


def estimate_cells(V, F, lo, hi, near, far):
    """Tetrahedra a size field from near (at the skin) to far (at the box) will give, roughly: the skin's area at the
    finest size through the first few layers, and the rest of the box at the mean of the two sizes."""
    area = float(W.geometry(V, F)[2].sum())
    vol = float(np.prod(hi - lo))
    tet = lambda h: h ** 3 / (6 * np.sqrt(2))                     # noqa: E731  regular tetrahedron
    skin = area * 3 * near / tet(near)
    rest = vol / tet((near + far) / 2)
    return int(skin + rest)


def mesh_layer(V, F, folder: Path, gap=.25, near=NEAR, far=FAR, most=MOST) -> Layer:
    """The air between the model's skin and a box `gap` of its size away, as tetrahedra in gmsh's format, with the skin
    named "wall" and each side of the box named after SIDES. Sharp edges (faces meeting at more than 40 degrees) are kept
    sharp and smooth curves smooth, so faceted and printed meshes both work.

    The skin is first thinned to within a small part of the finest cell (SKIN_TOLERANCES): rows of tiny faces, such as
    those packed at a trailing edge, otherwise become needle triangles and then flat cells, and PyFR's step follows its
    smallest cell. The least thinning is tried first, as it keeps round noses round; the next only when gmsh fails or
    leaves a flat cell."""
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    folder.mkdir(parents=True, exist_ok=True)
    size = float(np.ptp(V, axis=0).max())
    lo, hi = box_of(V, gap)
    guess = estimate_cells(V, F, lo, hi, near * size, far * size)
    while guess > most:                                           # coarser, rather than run out of memory
        near, far = near * 1.15, far * 1.15
        guess = estimate_cells(V, F, lo, hi, near * size, far * size)
    limits.check_ram(guess * BYTES_PER_CELL)
    V, F = simplify.weld(V, F, 1e-9 * size)                      # seams between panels joined, or the thinning stops at them
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
    # First no face longer than a wall cell, cut so the skin stays closed: a wing's faces can run the whole span, and gmsh
    # then makes poor cells along them (the 3 m test wing: lift 0.26 against 0.249 in theory cut to one cell; 0.49 cut to
    # two cells, or not cut). The skin as it came is tried last, where gmsh cannot mesh any cut version.
    skins = [W.split_long(V, F, near * size, rounds=40), (V, F)]
    best, vol, why = None, simplify._volume(V, F), []
    for (V, F), k in ((skin, k) for skin in skins for k in SKIN_TOLERANCES):
        cut = "" if F is skins[-1][1] else ", cut to cells"
        Vs, Fs, _ = simplify.thin(V, F, distance=k * near * size)
        change = simplify._volume(Vs, Fs) / vol - 1
        if abs(change) > .01:
            why.append(f"thinned by {k:g} of a cell{cut}: volume changed {change:+.1%}")
            continue
        try:
            cells, worst, small = _tets_in_time(Vs, Fs, folder, lo, hi, size, gap, near, far, 120 + guess / 2000)
        except MeshFailed as e:
            why.append(f"thinned by {k:g} of a cell{cut}: {e}")
            continue
        if worst < WORST:
            why.append(f"thinned by {k:g} of a cell{cut}: a flat cell (quality {worst:.2g})")
            continue
        best = (cells, worst, small, k)
        break
    if best is None:
        raise LayerFailed("gmsh could not mesh the air round the model's skin. Repair the model's surface first. "
                           + "; ".join(why))
    cells, worst, small, _ = best
    if cells > 2 * most:
        raise RuntimeError(f"The layer came to {cells:,} cells, more than the {2 * most:,} the card can hold. Use a coarser layer")
    return Layer(folder, lo, hi, cells, smallest=small, near=near * size)


def _tets_child(q, *args):
    import traceback
    try:
        q.put(("ok", _tets(*args)))
    except MeshFailed as e:
        q.put(("failed", str(e)))
    except BaseException:                                         # noqa: BLE001  sent back whole and raised in the parent
        q.put(("error", traceback.format_exc()))


def _tets_in_time(V, F, folder, lo, hi, size, gap, near, far, seconds):
    """_tets in a child process, stopped after `seconds`: gmsh can loop for ever on some skins."""
    import multiprocessing as mp
    import queue
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    p = ctx.Process(target=_tets_child, args=(q, V, F, folder, lo, hi, size, gap, near, far), daemon=True)
    p.start()
    try:
        kind, got = q.get(timeout=seconds)
    except queue.Empty:
        p.terminate()
        p.join(10)
        raise MeshFailed(f"gmsh took longer than {seconds:.0f} s") from None
    p.join(10)
    if kind == "failed":
        raise MeshFailed(got)
    if kind == "error":
        raise RuntimeError("Meshing the fine layer failed:\n" + got)
    return got


def start_gmsh():
    """gmsh.initialize(), then PATH put back: on Windows gmsh rewrites the process's PATH shorter, with entries cut off
    part way (2,233 characters became 315 here), which Python's os.environ does not see, so programs started
    afterwards by name (cargo, git) were not found. Writing os.environ's copy back restores it."""
    import gmsh
    gmsh.initialize()
    if "PATH" in os.environ:
        os.environ["PATH"] = os.environ["PATH"]


def _tets(V, F, folder, lo, hi, size, gap, near, far):
    """gmsh's tetrahedra for one skin, written to folder/layer.msh: (cells, worst gamma, smallest inner radius)."""
    import gmsh
    import trimesh
    skin = folder / "skin.stl"
    trimesh.Trimesh(V, F, process=False).export(skin)
    start_gmsh()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)            # several threads give a different mesh each run, and the
                                                                  # test wing's lift then ranged 0.21 to 0.26
        gmsh.model.add("layer")
        gmsh.merge(str(skin))
        gmsh.model.mesh.classifySurfaces(np.radians(40), True, True, np.pi)
        gmsh.model.mesh.createGeometry()
        wall = [t for _, t in gmsh.model.getEntities(2)]
        geo = gmsh.model.geo
        x = [(lo[0], hi[0]), (lo[1], hi[1]), (lo[2], hi[2])]
        P = {(i, j, k): geo.addPoint(x[0][i], x[1][j], x[2][k]) for i in (0, 1) for j in (0, 1) for k in (0, 1)}

        def face(c):                                              # four corners in order round the face
            a = [geo.addLine(c[i], c[(i + 1) % 4]) for i in range(4)]
            return geo.addPlaneSurface([geo.addCurveLoop(a)])
        # each line is made twice where two faces meet; geo.removeAllDuplicates joins them
        sides = {
            "xlo": face([P[0, 0, 0], P[0, 1, 0], P[0, 1, 1], P[0, 0, 1]]), "xhi": face([P[1, 0, 0], P[1, 0, 1], P[1, 1, 1], P[1, 1, 0]]),
            "ylo": face([P[0, 0, 0], P[0, 0, 1], P[1, 0, 1], P[1, 0, 0]]), "yhi": face([P[0, 1, 0], P[1, 1, 0], P[1, 1, 1], P[0, 1, 1]]),
            "zlo": face([P[0, 0, 0], P[1, 0, 0], P[1, 1, 0], P[0, 1, 0]]), "zhi": face([P[0, 0, 1], P[0, 1, 1], P[1, 1, 1], P[1, 0, 1]]),
        }
        geo.removeAllDuplicates()
        outer = geo.addSurfaceLoop(list(sides.values()))
        inner = geo.addSurfaceLoop(wall)
        vol = geo.addVolume([outer, inner])
        geo.synchronize()
        gmsh.model.addPhysicalGroup(2, wall, name="wall")
        for k, s in sides.items():
            gmsh.model.addPhysicalGroup(2, [s], name=k)
        gmsh.model.addPhysicalGroup(3, [vol], name="fluid")
        fd = gmsh.model.mesh.field
        d = fd.add("Distance")
        fd.setNumbers(d, "SurfacesList", wall)
        th = fd.add("Threshold")
        fd.setNumber(th, "InField", d)
        fd.setNumber(th, "SizeMin", near * size)
        fd.setNumber(th, "SizeMax", far * size)
        fd.setNumber(th, "DistMin", .5 * near * size)
        fd.setNumber(th, "DistMax", gap * size)
        fd.setAsBackgroundMesh(th)
        for k in ("Mesh.MeshSizeExtendFromBoundary", "Mesh.MeshSizeFromPoints"):
            gmsh.option.setNumber(k, 0)
        # round edges (a wing's nose) get CURVE cells round a full turn, down to a tenth of the cell at the skin: a nose
        # several times smaller than the cell became a row of corners, and the air rang at them
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", CURVE)
        gmsh.option.setNumber("Mesh.MeshSizeMin", near * size / 10)
        gmsh.option.setNumber("Mesh.Optimize", 1)
        gmsh.option.setNumber("Mesh.OptimizeNetgen", 1)
        gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)          # PyFR 3.1 misreads 4.1 blocks that hold no nodes
        try:
            gmsh.model.mesh.generate(3)
        except Exception as e:                                    # noqa: BLE001  gmsh raises only plain Exception
            raise MeshFailed(str(e)) from e
        _, tags, _ = gmsh.model.mesh.getElements(3)
        cells = int(sum(len(t) for t in tags))
        worst = float(gmsh.model.mesh.getElementQualities(tags[0], "gamma").min())
        small = float(gmsh.model.mesh.getElementQualities(tags[0], "innerRadius").min())
        gmsh.write(str(folder / "layer.msh"))
    finally:
        gmsh.finalize()
    return cells, worst, small


@dataclass
class Side:
    """The OpenCL state over one side of the box, as quadratics in the side's two coordinates, scaled to -1..1:
    c0 + c1 s + c2 t + c3 s^2 + c4 s t + c5 t^2 for each of rho, u, v, w, p (rows of coef)."""
    axes: tuple
    mid: tuple
    half: tuple
    coef: np.ndarray

    def _terms(self, s, t):
        s, t = np.asarray(s, float), np.asarray(t, float)
        return np.stack([np.ones_like(s), s, t, s * s, s * t, t * t], -1)

    def at(self, X):
        """(rho, u, v, w, p) at points X (n, 3) on the side."""
        X = np.atleast_2d(X)
        s = (X[:, self.axes[0]] - self.mid[0]) / self.half[0]
        t = (X[:, self.axes[1]] - self.mid[1]) / self.half[1]
        return self._terms(s, t) @ self.coef.T

    def expressions(self):
        """The five quadratics as PyFR expressions in x, y and z."""
        name = "xyz"
        s = f"(({name[self.axes[0]]} - {self.mid[0]!r})/{self.half[0]!r})"
        t = f"(({name[self.axes[1]]} - {self.mid[1]!r})/{self.half[1]!r})"
        terms = ("1", s, t, f"{s}*{s}", f"{s}*{t}", f"{t}*{t}")
        return [" + ".join(f"{c:.9g}*{k}" for c, k in zip(row, terms)) for row in self.coef]


def outer_states(fld, lo, hi, mach, n=9):
    """The state on each side of the box, in PyFR's units, fitted to n x n points of the OpenCL solution on it: {side: Side}.
    Quadratics keep the lean of the air round a lifting model, which one average per side lost."""
    out = {}
    for k, side in enumerate(SIDES):
        axis, top = divmod(k, 2)
        u, v = [a for a in range(3) if a != axis]
        s, t = np.meshgrid(np.linspace(lo[u], hi[u], n), np.linspace(lo[v], hi[v], n))
        X = np.zeros((n * n, 3))
        X[:, axis] = hi[axis] if top else lo[axis]
        X[:, u], X[:, v] = s.ravel(), t.ravel()
        vel, cp, rho, ok = fld.at(X)
        if ok.sum() < 12:
            raise ValueError(f"The OpenCL solution does not cover the {side} side of the fine layer")
        Y = np.c_[rho, vel, 1 / (G * mach ** 2) + np.asarray(cp) / 2][ok]
        sd = Side((u, v), (float((lo[u] + hi[u]) / 2), float((lo[v] + hi[v]) / 2)),
                  (float((hi[u] - lo[u]) / 2), float((hi[v] - lo[v]) / 2)), np.zeros((5, 6)))
        A = sd._terms((X[ok, u] - sd.mid[0]) / sd.half[0], (X[ok, v] - sd.mid[1]) / sd.half[1])
        sd.coef = np.linalg.lstsq(A, Y, rcond=None)[0].T
        out[side] = sd
    return out


def config(layer: Layer, mach, alpha, beta, backend, order=ORDER, area=1.0, centre=(0, 0, 0), near=None):
    """PyFR's settings: Euler, free stream at the start, each side of the box held at its OpenCL state.

    Steady air by dual time stepping: a few large backward-Euler steps, each solved by pseudo-time iterations in which every
    cell takes its own step (local-pi). Thin cells at sharp trailing edges then no longer slow the whole run."""
    U = W.wind_vector(alpha, beta)
    p = 1 / (G * mach ** 2)
    span = float(np.ptp(layer.hi - layer.lo))
    lines = ["[backend]", "precision = double", "rank-allocator = linear"]
    if backend == "openmp":
        lines += ["[backend-openmp]", "cc = gcc"]
    lines += ["[constants]", f"gamma = {G}",
              "[solver]", "system = euler", f"order = {order}"]
    if mach > .8:
        lines[-1:] += ["shock-capturing = entropy-filter"]
        lines += ["[solver-entropy-filter]", "d-min = 1e-6", "p-min = 1e-6", "e-tol = 1e-6", "niters = 2"]
    dt = float(f"{span / 2:.3g}")                                 # backward Euler: large steps, eight of them, four passes of the air;
    tend = 8 * dt                                                # written exactly, as PyFR needs the output time a whole number of steps
    h = near if near is not None else (layer.near or span / 60)
    r = layer.smallest or h / 5                                   # a regular tetrahedron's inner radius is a fifth of its edge
    wave = (1 + 1 / mach) * (order + 1) ** 2
    dtau = .3 * 2 * r / wave                                      # safe in the smallest cell; local-pi lets the rest grow
    lines += ["[solver-time-integrator]", "formulation = dual", "scheme = backward-euler", "pseudo-scheme = rk45", "controller = none",
              "pseudo-controller = local-pi", "tstart = 0.0", f"tend = {tend!r}", f"dt = {dt!r}", f"pseudo-dt = {dtau:.6g}",
              "pseudo-niters-min = 5", f"pseudo-niters-max = {PSEUDO_MOST}", "pseudo-resid-norm = l2", "pseudo-resid-tol = 1e-5", "atol = 1e-6",
              f"pseudo-dt-max-mult = {GROW}",
              "[solver-interfaces]", "riemann-solver = rusanov",
              "[solver-interfaces-tri]", "flux-pts = williams-shunn",
              "[solver-elements-tet]", "soln-pts = shunn-ham",
              "[soln-ics]", "rho = 1.0", f"u = {U[0]:.9g}", f"v = {U[1]:.9g}", f"w = {U[2]:.9g}", f"p = {p:.9g}",
              "[soln-bcs-wall]", "type = slp-adia-wall"]
    for side, sd in layer.states.items():
        lines += [f"[soln-bcs-{side}]", "type = char-riem-inv",
                  *(f"{k} = {e}" for k, e in zip(("rho", "u", "v", "w", "p"), sd.expressions()))]
    lines += ["[soln-plugin-writer]", f"dt-out = {tend!r}", "basedir = .", "basename = out",
              "[soln-plugin-fluidforce-wall]", "nsteps = 1", f"quad-deg = {2 * order + 2}", "file = forces.csv", "header = true",
              f"morigin = ({centre[0]:.9g}, {centre[1]:.9g}, {centre[2]:.9g})"]
    (layer.folder / "layer.ini").write_text("\n".join(lines) + "\n", encoding="utf-8")


@dataclass
class Fine:
    force: np.ndarray            # over (dynamic pressure x area), model axes
    moment: np.ndarray           # about the centre, over (dynamic pressure x area x chord)
    lift: float
    drag: float
    cp: np.ndarray               # per face of the model
    cells: int
    backend: str
    folder: Path
    sway: float = 0.0            # how far lift moved over the last steps, over the lift


def run(body, result, fld, folder: Path, alpha, beta, mach, status=None, progress=None, stop=None, gap=.25, near=NEAR, far=FAR,
        order=ORDER, most=MOST) -> Fine:
    """The fine layer next to the craft, after flow.solve has given (result, fld) for the whole tunnel."""
    status = status or wslpyfr.status()
    if not status.ready:
        raise RuntimeError("The fine solver is not set up: " + "; ".join(status.problems))
    folder = Path(folder)
    # the model's own skin, closed: the detailed method's faces (tunnel.whole) are halved one by one and leave open seams,
    # which the thinning then tears apart (testplane.stl: 2,941 pieces). Pressures are read back onto those faces.
    # Taken as it came, the test wing's faces span 1.5 m and gave lift 0.49 and nose cp 2.5; cut to cell size
    # before thinning (mesh_layer), the skin stays closed.
    V, F = body.skin if len(body.skin) else (body.V, body.F)
    layer = mesh_layer(V, F, folder, gap, near, far, most)
    layer.states = outer_states(fld, layer.lo, layer.hi, mach)
    config(layer, mach, alpha, beta, status.backend, order, centre=body.centre)

    def share(line):                                             # PyFR's progress bar: "  42.1% [====>   ] 0.12/0.29 ..."
        try:
            return float(line.split("%")[0].split()[-1]) / 100
        except (ValueError, IndexError):
            return None
    for old in [folder / "forces.csv", folder / "wall.vtu", *folder.glob("out*.pyfrs")]:
        old.unlink(missing_ok=True)                              # PyFR adds to an old forces file rather than starting again
    wslpyfr.job(status, folder, "import", "layer.msh", "layer.pyfrm", log_name="import.log").run(stop=stop)
    b = {"hip": "hip", "cuda": "cuda", "openmp": "openmp"}[status.backend]
    wslpyfr.job(status, folder, "-p", "run", "-b", b, "layer.pyfrm", "layer.ini", log_name="run.log", progress_of=share,
                ram=layer.cells * 2000, card_memory=layer.cells * 10 * 5 * 8 * 12).run(progress, stop)
    sol = sorted(folder.glob("out*.pyfrs"))
    if not sol:
        raise solvers.Failed("PyFR wrote no solution", "")
    wslpyfr.job(status, folder, "export", "boundary", "layer.pyfrm", sol[-1].name, "wall.vtu", "wall", log_name="export.log").run(stop=stop)
    return read(body, folder, layer.cells, status.backend, alpha, beta, mach)


def read(body, folder: Path, cells, backend, alpha, beta, mach) -> Fine:
    """Forces from PyFR's fluidforce file and the skin's pressure from the exported wall, onto the model's faces."""
    import pyvista as pv
    from scipy.spatial import cKDTree
    with open(folder / "forces.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise solvers.Failed("PyFR wrote no forces", "")
    tail = rows[-LAST:]                                           # the air still sways a little: the mean of the last steps
    f = np.array([[float(r[f"p{c}"]) for c in "xyz"] for r in tail])
    m = np.array([[float(r[f"mp{c}"]) for c in "xyz"] for r in tail]) if "mpx" in tail[-1] else np.zeros((len(tail), 3))
    if not np.isfinite(f).all():
        raise solvers.Failed("PyFR's solution blew up (forces are not numbers)", "")
    ax = W.wind_axes(alpha, beta)
    lifts = (2 * f / body.area) @ ax[2]
    force, moment = 2 * f.mean(0) / body.area, 2 * m.mean(0) / (body.area * body.chord)       # q = 0.5 in PyFR's units
    drag, _, lift = ax @ force
    sway = float(np.ptp(lifts) / max(abs(lift), 1e-9))
    wall = pv.read(folder / "wall.vtu")
    if "Pressure" not in wall.point_data:
        raise solvers.Failed("The exported wall has no pressure", ", ".join(wall.point_data.keys()))
    cp = (np.asarray(wall.point_data["Pressure"], float) - 1 / (G * mach ** 2)) / .5
    c = W.geometry(body.V, body.F)[0]
    _, i = cKDTree(np.asarray(wall.points)).query(c)
    return Fine(force, moment, float(lift), float(drag), cp[i], cells, backend, folder, sway)
