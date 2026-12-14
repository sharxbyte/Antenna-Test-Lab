"""Rough wind and air temperature over the range (ROADMAP §14 step 7)."""
import numpy as np
import pytest

from rcsrange import rangewind as W
from rcsrange.terrain import HeightMap, Site

H, SIG = 100.0, 600.0
L = SIG * np.sqrt(np.log(2))                     # upwind distance from the top to half its height


def ridge(axis=0):
    g = np.arange(-12000, 12001, 50.0)
    X, Y = np.meshgrid(g, g)
    r = X if axis == 0 else np.hypot(X, Y)
    return Site(kind="land", map=HeightMap(H * np.exp(-(r / SIG) ** 2), 50, 50, -12000, -12000))


def test_log_law_and_lapse_rate():
    assert W.profile(8.0, 10.0, W.REF_Z0) == pytest.approx(8.0)
    assert W.profile(8.0, 10.0, 1.0) < W.profile(8.0, 10.0, .03) < W.profile(8.0, 10.0, .0002)
    assert W.profile(8.0, W.BLEND, 1.0) == pytest.approx(W.profile(8.0, W.BLEND, .0002))
    s = Site()
    assert W.temperature(s, 1002.0) == pytest.approx(s.weather["temp"] - 6.5)


def test_quick_ridge_matches_the_guideline():
    r = W.quick(ridge(), 8.0, 270.0, 3000.0, n=61, height=10.0)
    j = i = 30                                                      # the crest, at x = 0
    assert r["shape"][j, i] == "ridge"
    want = 2 * H / L * np.exp(-3 * 10 / L)
    assert r["speed_up"][j, i] == pytest.approx(want, rel=.05)
    assert r["speed"][j, i] > r["speed"][j, 5]                     # faster on top than on the flat upwind
    assert r["u"][j, i] > 0 and abs(r["v"][j, i]) < 1e-9          # from the west, toward the east
    assert r["speed_up"][j, 40] < 0                                # slower in the lee


def test_hill_uses_its_own_rule():
    r = W.quick(ridge(1), 8.0, 270.0, 3000.0, n=61, height=10.0)
    assert r["shape"][30, 30] == "hill"
    assert r["speed_up"][30, 30] == pytest.approx(1.6 * H / L * np.exp(-4 * 10 / L), rel=.05)


def test_detailed_keeps_mass_and_the_ridge_speed_up():
    r = W.detailed(ridge(), 8.0, 270.0, 3000.0, n=41, height=10.0, layers=30)
    assert r["residual"] < 1e-4
    want = 2 * H / L * np.exp(-3 * 10 / L)
    assert r["speed_up"][20, 20] == pytest.approx(want, rel=.2)


def test_rough_ground_slows_the_wind():
    s = Site(kind="land")
    s.cover_strokes = [["area", "forest", [[-5000, -5000], [0, -5000], [0, 5000], [-5000, 5000]]]]
    r = W.quick(s, 8.0, 270.0, 3000.0, n=21)
    assert r["speed"][10, 2] < r["speed"][10, 18]
