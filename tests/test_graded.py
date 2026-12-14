"""Graded cells and one angle at a time in the detailed wind-tunnel method (ROADMAP §15)."""
import numpy as np
import pytest

from rcsrange import flow, section, tunnel
from tests.aircraft import wing


def test_graded_edges_are_fine_at_the_ends_and_fewer():
    e = flow._graded(0.0, 1.0, .01, 2.5)
    d = np.diff(e)
    assert d[0] == pytest.approx(.01, rel=.05) and d[-1] == pytest.approx(.01, rel=.05)
    assert d[len(d) // 2] == pytest.approx(.025, rel=.05)
    assert np.all(np.diff(d[: len(d) // 2]) >= -1e-12)                   # growing smoothly toward the middle
    assert len(e) < .6 * len(flow._graded(0.0, 1.0, .01, 1.0))
    h = np.diff(flow._graded(0.0, 1.0, .01, 2.0, half=True))
    assert h[-1] == pytest.approx(.01, rel=.05) and h[0] > 1.8 * h[-1]   # half: fine at the tip, coarse at the middle plane


def test_grading_is_off_as_measured():
    """Grading inside the box was measured worse than even cells on the swept wing (PROGRAM_NOTES, DETAILED, CELL SIZES)."""
    assert flow.GRADE == (1.0, 1.0, 1.0)
    V, F = wing(section.naca("0012"), 3, 1)
    b = tunnel.whole(V, F)
    n = {k: flow.cost(b, .6, k, card=True)["cells"] for k in flow.CELLS}
    assert n["Quick"] < n["Normal"] < n["Fine"]


def test_next_angle_starts_from_the_air_of_the_last():
    V, F = wing(section.naca("0012"), 1.1963, .8059, .562, 30)
    b = tunnel.whole(V, F)
    first = flow.solve(b, 4, .6, detail="Quick", re=3e6)[0]
    cold = flow.solve(b, 6, .6, detail="Quick", re=3e6)[0]
    warm = flow.solve(b, 6, .6, detail="Quick", re=3e6, warm=first.state)[0]
    assert warm.lift == pytest.approx(cold.lift, rel=.01)
    assert warm.checks <= 1.1 * cold.checks                              # the old air, turned with the wind, is no worse a start


def test_air_and_skin_are_saved_in_one_file(tmp_path):
    V, F = wing(section.naca("0012"), 3, 1)
    b = tunnel.whole(V, F)
    r, f = flow.solve(b, 4, .6, detail="Quick", re=3e6)
    flow.save_npz(tmp_path / "air.npz", b, r, f)
    d = flow.load_npz(tmp_path / "air.npz")
    nz, ny, nx = d["density"].shape
    assert (len(d["x"]), len(d["y"]), len(d["z"])) == (nx, ny, nz) and d["velocity"].shape == (3, nz, ny, nx)
    assert d["inside"].any() and not d["inside"].all()
    far = d["mach"][~d["inside"]]
    assert np.median(far) == pytest.approx(.6, rel=.05)                  # most of the box is free stream
    assert len(d["surface_cp"]) == len(d["surface_faces"]) == len(b.F)
    assert float(d["lift"]) == pytest.approx(r.lift)
    np.savez(tmp_path / "other.npz", a=1)
    with pytest.raises(ValueError):
        flow.load_npz(tmp_path / "other.npz")
