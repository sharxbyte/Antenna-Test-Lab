"""The fine solver: PyFR in WSL on a layer of air next to the craft, with the OpenCL solution outside it (ROADMAP §15)."""
import os

import numpy as np
import pytest

from rcsrange import fine, flow, section, tunnel
from tests.aircraft import wing


class Even:
    """An OpenCL field of free stream everywhere."""

    def __init__(self, U, mach):
        self.U, self.mach = np.asarray(U, float), mach

    def at(self, X):
        n = len(X)
        return np.tile(self.U, (n, 1)), np.zeros(n), np.ones(n), np.ones(n, bool)


def test_gmsh_leaves_the_path_programs_are_found_by():
    import ctypes
    import gmsh
    fine.start_gmsh()
    try:
        b = ctypes.create_unicode_buffer(1 << 16)
        ctypes.windll.kernel32.GetEnvironmentVariableW("PATH", b, 1 << 16)
        assert b.value == os.environ["PATH"]
    finally:
        gmsh.finalize()


def test_layer_mesh_names_the_skin_and_each_side(tmp_path):
    import gmsh
    V, F = wing(section.naca("0012"), 1.5, 1)
    layer = fine.mesh_layer(V, F, tmp_path, gap=.2, near=1 / 12, far=1 / 4)
    assert 1000 < layer.cells < fine.MOST
    fine.start_gmsh()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.open(str(tmp_path / "layer.msh"))
        names = {gmsh.model.getPhysicalName(d, t) for d, t in gmsh.model.getPhysicalGroups()}
    finally:
        gmsh.finalize()
    assert names == {"wall", "fluid", *fine.SIDES}
    est = fine.estimate_cells(V, F, layer.lo, layer.hi, np.ptp(V, axis=0).max() / 12, np.ptp(V, axis=0).max() / 4)
    assert est / 4 < layer.cells < est * 4


def test_too_many_cells_are_coarsened_before_meshing(tmp_path):
    V, F = wing(section.naca("0012"), 1.5, 1)
    layer = fine.mesh_layer(V, F, tmp_path, gap=.2, near=1 / 200, far=1 / 20, most=20_000)
    assert layer.cells < 40_000


def test_outer_sides_take_the_coarse_solution():
    U = np.array([.99, 0, .14])
    s = fine.outer_states(Even(U, .5), np.zeros(3), np.ones(3), .5)
    assert set(s) == set(fine.SIDES)
    for sd in s.values():
        X = np.random.default_rng(1).random((5, 3))
        rho, u, v, w, p = sd.at(X).T
        assert rho == pytest.approx(1) and np.c_[u, v, w] == pytest.approx(np.tile(U, (5, 1))) and p == pytest.approx(1 / (1.4 * .25))
        assert len(sd.expressions()) == 5 and all("x" in e or "y" in e or "z" in e for e in sd.expressions())


def test_outer_sides_keep_the_lean_of_the_air():
    """A field whose upwash changes along x and y is reproduced on each side, so the lift's pattern reaches the layer."""
    class Lean(Even):
        def at(self, X):
            vel, cp, rho, ok = super().at(X)
            vel = vel.copy()
            vel[:, 2] = .1 + .05 * X[:, 0] - .02 * X[:, 1] ** 2
            return vel, cp, rho, ok
    s = fine.outer_states(Lean(np.array([1.0, 0, 0]), .5), -np.ones(3), np.ones(3), .5)
    X = np.array([[.3, -.4, 1.0], [-.7, .2, 1.0]])
    assert s["zhi"].at(X)[:, 3] == pytest.approx(.1 + .05 * X[:, 0] - .02 * X[:, 1] ** 2, abs=1e-9)
    x, y, z = X[0]                                                         # the expression PyFR gets says the same
    assert eval(s["zhi"].expressions()[3], {"x": x, "y": y, "z": z}) == pytest.approx(.1 + .05 * x - .02 * y * y, abs=1e-7)


def test_fine_layer_runs_on_this_pc_and_agrees_with_the_coarse_solver(tmp_path):
    """Mach 0.5 at 4 degrees on a NACA 0012 wing of aspect ratio 3: PyFR next to the wing, OpenCL outside. Lift within 15% of
    the lift slope of Helmbold's formula with the Prandtl-Glauert factor, as in DATCOM section 4.1.3.2 (Finck 1978):
    2 pi A / (2 + sqrt(A^2 beta^2 + 4)) per radian, 0.249 here."""
    V, F = wing(section.naca("0012"), 1.5, 1)
    b = tunnel.whole(V, F)
    r, fld = flow.solve(b, 4, .5, detail="Quick", re=3e6)
    f = fine.run(b, r, fld, tmp_path, 4, 0, .5, gap=.25, near=1 / 25, far=1 / 6, order=1)
    assert f.backend in ("hip", "cuda", "openmp") and f.cells > 1000
    A, beta = 3.0, np.sqrt(1 - .5 ** 2)
    assert f.lift == pytest.approx(2 * np.pi * A / (2 + np.sqrt(A ** 2 * beta ** 2 + 4)) * np.radians(4), rel=.15)
    assert len(f.cp) == len(b.F) and np.isfinite(f.cp).all()
    assert abs(f.drag) < .05 and f.sway < .25                              # no friction: little drag; the air nearly settled
    assert f.cp.max() > .9                                                 # the stagnation point at the nose. It reads 1.7 there, not
                                                                           # 1.06: faceted nose, order 1 (ROADMAP §15, still open)


def test_a_layer_gmsh_cannot_mesh_leaves_the_opencl_result_with_a_note(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from rcsrange import wslpyfr

    def fails(*a, **k):
        raise fine.LayerFailed("gmsh could not mesh the air round the model's skin. thinned by 0.003 of a cell: overlapping facets")
    monkeypatch.setattr(wslpyfr, "status", lambda: SimpleNamespace(ready=True, problems=[]))
    monkeypatch.setattr(fine, "run", fails)
    r = SimpleNamespace(lift=.3)
    out, note = tunnel._fine_layer(None, r, None, tmp_path, dict(alpha=4, beta=0), .3, None)
    assert out is r and "could not be meshed" in note and "overlapping facets" in note
