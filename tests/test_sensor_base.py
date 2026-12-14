"""Sensor models and the level square base under land sensors (ROADMAP §5)."""
import numpy as np
import pytest

from rcsrange.project import Project
from rcsrange.terrain import BASE, Site
from rcsrange.ui import markers


def slope30(x, y):
    return np.tan(np.radians(30)) * np.asarray(x, float) + 0 * np.asarray(y, float)


def test_base_stands_level_on_30_degree_slope():
    V, F, top = markers.footing(slope30, 100.0, -20.0, 4.0)
    n = (len(V) - 1) // 2
    ground, upper = V[:n], V[n:2 * n]
    assert np.allclose(ground[:, 2], slope30(ground[:, 0], ground[:, 1]))          # its sides start on the ground
    assert np.ptp(upper[:, 2]) == 0 and V[-1, 2] == top                            # a full level square on top
    assert top == pytest.approx(slope30(102.0, 0))                                   # level with the highest ground under it
    assert np.ptp(upper[:, 0]) == pytest.approx(4) and np.ptp(upper[:, 1]) == pytest.approx(4)
    assert F.max() < len(V) and len(F) == 3 * 4 * 8


def test_sensor_height_is_from_its_base():
    p = Project()
    p.site = Site(kind="mixed", coast=0.0, slope=np.tan(np.radians(30)), land_height=1000.0, depth=100.0)
    r = p.add_item("radar", 200.0, 0.0)
    assert r.pos[2] == pytest.approx(p.site.base_top(200.0, 0.0) + 15) and p.site.base_top(200.0, 0.0) == pytest.approx(
        np.tan(np.radians(30)) * (200 + BASE / 2))
    w = p.add_item("receiver", -500.0, 0.0)                                         # at sea it floats, measured from the surface
    assert w.pos[2] == pytest.approx(15)


def test_models_follow_land_and_water():
    assert (markers.shape_for("radar"), markers.shape_for("radar", water=True)) == ("radar", "boat_radar")
    assert (markers.shape_for("receiver"), markers.shape_for("receiver", water=True)) == ("antenna", "buoy")
    assert markers.shape_for("sonar", water=True) == "sonar"
    for k in ("radar", "boat_radar", "antenna", "buoy"):
        V, F = markers.mesh(k)
        assert len(F) < 2000 and F.max() < len(V) and 0.4 < np.ptp(V[:, 2]) < 1.6
