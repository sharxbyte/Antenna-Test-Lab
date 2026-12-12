"""Routes on the Test Range: line and spline legs, three ways of holding height, and the way on after the end."""
import numpy as np
import pytest

from rcsrange import route
from rcsrange.project import Item

HILLS = lambda x, y: 40 * np.sin(x / 300) + 20 * np.cos(y / 200)  # noqa: E731


def flyer(points, legs=None, pos=(0, 0, 100.0)):
    it = Item(1, "Flyer", "object", pos=list(pos))
    it.path = dict(kind="waypoints", speed=0.0, course=0.0, climb=0.0, points=[list(map(float, p)) for p in points], **({"legs": legs} if legs else {}))
    route.refresh(it, HILLS)
    return it


def test_old_waypoint_routes_fly_as_before():
    plain = flyer([[1000, 0, 200, 100], [1000, 1000, 200, 50]])
    lines = flyer([[1000, 0, 200, 100], [1000, 1000, 200, 50]], [route.leg(), route.leg()])
    assert "track" not in plain.path
    t = np.linspace(0, 80, 161)
    assert np.allclose(plain.position(t), lines.position(t), atol=1e-6)


def test_spline_route_is_continuous_in_place_and_heading():
    it = flyer([[1000, 0, 200, 100], [1000, 1000, 200, 100], [2000, 2000, 300, 100]],
               [route.leg(), route.leg("spline"), route.leg("spline")])
    t = np.linspace(0, 60, 6001)
    X = it.position(t)
    step = np.linalg.norm(np.diff(X, axis=0), axis=1)
    assert step.max() < 1.2 * 100 * (t[1] - t[0])                 # never jumps: no more than the speed allows
    h = np.unwrap(np.radians(it.headings(t[1010:])))               # the spline legs, just past the corner the line leaves
    smooth = np.abs(np.diff(h))
    assert smooth.max() < np.radians(2)                            # the heading turns gradually along and between spline legs
    end = it.path["track"][-1]
    assert end[:3] == pytest.approx([2000, 2000, 300], abs=1e-6)


def test_each_height_mode_follows_its_reference():
    sea = flyer([[2000, 0, 500, 100]], [route.leg(mode="sea")])
    rel = flyer([[2000, 0, 500, 100]], [route.leg(mode="relative")])
    ground = flyer([[2000, 0, 150, 100]], [route.leg(mode="terrain")], pos=(0, 0, HILLS(0, 0) + 150))
    assert sea.path["track"][-1][2] == pytest.approx(500)
    assert rel.path["track"][-1][2] == pytest.approx(600)          # 500 above a start at 100
    T = np.asarray(ground.path["track"])
    assert len(T) > 50 and np.allclose(T[:, 2] - HILLS(T[:, 0], T[:, 1]), 150, atol=1e-6)


def test_the_route_goes_on_along_its_last_tangent():
    it = flyer([[1000, 0, 100, 50], [2000, 1000, 100, 80]], [route.leg(), route.leg("spline", h2=[-300.0, 0.0])])
    end = it.path["track"][-1][3]
    after = it.position(np.array([end, end + 10]))
    assert after[1] - after[0] == pytest.approx([800, 0, 0], abs=1e-6)    # along the last handle, at the last speed, level
    climb = flyer([[1000, 0, 300, 50]], [route.leg()])
    v = np.asarray(climb.path["exit"])
    assert np.linalg.norm(v) == pytest.approx(50) and v[2] / v[0] == pytest.approx(200 / 1000)


def test_bad_leg_is_refused():
    it = Item(1, "Flyer", "object")
    it.path = dict(kind="waypoints", speed=0.0, course=0.0, climb=0.0, points=[[10.0, 0, 0, 5.0]], legs=[route.leg("curly")])
    with pytest.raises(ValueError, match="unknown shape"):
        route.refresh(it, HILLS)
