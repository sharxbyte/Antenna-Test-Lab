"""Radar bounces off the terrain on the range (air.multipath, ROADMAP §15): every slope that mirrors one end toward the other."""
import numpy as np
import pytest

from rcsrange import air
from rcsrange.terrain import Site


def _site(**kw):
    s = Site(kind="land", reflect=True, rough=0.0)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def _db(x):
    return 20 * np.log10(x)


@pytest.mark.parametrize("h1, h2, D", [(30, 100, 5000), (10, 500, 20_000), (50, 50, 2000), (200, 1000, 40_000)])
def test_level_ground_gives_the_single_bounce(h1, h2, D):
    s = _site()
    a, b = np.array([0.0, 0, h1]), np.array([D, 0, h2])
    d = np.linspace(0, D, 240)
    for f, pol in ((3e9, "V"), (1e9, "H")):
        got, n = air.multipath(s, a, b, d, np.zeros_like(d), f, pol)
        assert n == 1
        assert _db(got) == pytest.approx(_db(air.ground_factor(s, a, b, f, pol)), abs=.5)


def test_a_valley_gives_a_bounce_off_each_side():
    """Two slopes facing each other between the ends: two bounces, and a different total than level ground."""
    s = _site()
    D = 4000.0
    d = np.linspace(0, D, 400)
    g = 120 * np.abs(d - D / 2) / (D / 2)                           # V-shaped: 120 m at each end, 0 in the middle
    a, b = np.array([0.0, 0, 125]), np.array([D, 0, 125])
    got, n = air.multipath(s, a, b, d, g, 3e9)
    assert n >= 2
    level, _ = air.multipath(s, a, b, d, np.zeros_like(d), 3e9)
    assert got != pytest.approx(level, rel=1e-3)


def test_a_bounce_hidden_behind_a_hill_does_not_count():
    s = _site()
    D = 3000.0
    d = np.linspace(0, D, 300)
    g = np.where(np.abs(d - 600) < 40, 60.0, 0.0)                  # a wall near a, higher than the line to the bounce
    a, b = np.array([0.0, 0, 20]), np.array([D, 0, 80])
    _, n_open = air.multipath(s, a, b, d, np.zeros_like(d), 3e9)
    _, n = air.multipath(s, a, b, d, g, 3e9)
    assert n_open == 1 and n == 0


def test_bumpy_ground_reflects_less_than_a_smooth_slope():
    s = _site()
    D = 5000.0
    d = np.linspace(0, D, 1000)
    a, b = np.array([0.0, 0, 20]), np.array([D, 0, 20])
    smooth, _ = air.multipath(s, a, b, d, np.zeros_like(d), 10e9)
    bumpy, _ = air.multipath(s, a, b, d, .5 * np.sin(d / 7), 10e9)
    k = 2 * np.pi * 10e9 / 3e8
    assert abs(bumpy - 1) < abs(smooth - 1)                          # nearer free space
    assert abs(bumpy - 1) < np.exp(-2 * (k * .35 * np.sin(np.arctan(40 / D))) ** 2) + .05


def test_each_bounce_takes_its_own_ground_type():
    s = _site()
    D = 6000.0
    d = np.linspace(0, D, 240)
    a, b = np.array([0.0, 0, 30]), np.array([D, 0, 90])
    dry, _ = air.multipath(s, a, b, d, np.zeros_like(d), 3e9)
    s.cover_strokes = [["area", "water", [[1000, -500], [2500, -500], [2500, 500], [1000, 500]]]]   # under the bounce at 1500 m
    wet, _ = air.multipath(s, a, b, d, np.zeros_like(d), 3e9)
    assert wet != pytest.approx(dry, rel=1e-3)
    s.cover_strokes = [["area", "water", [[4000, -500], [5000, -500], [5000, 500], [4000, 500]]]]   # elsewhere: no change
    assert air.multipath(s, a, b, d, np.zeros_like(d), 3e9)[0] == pytest.approx(dry)
