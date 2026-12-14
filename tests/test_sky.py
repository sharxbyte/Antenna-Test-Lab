"""Weather over the large map, for the eye (rcsrange/sky.py, ROADMAP §15): zones, wind, the kernel against numpy, and speed."""
import time

import numpy as np
import pytest

from rcsrange import sky
from rcsrange.terrain import Site

from tests.test_ui import app, spin, wait, win  # noqa: F401


def _site(**weather):
    s = Site(kind="land")
    s.weather = {**s.weather, **weather}
    s.wind, s.wind_dir = 10.0, 270.0                              # from the west: blowing east
    return s


def test_zones_set_rain_and_cloud_where_they_lie():
    s = _site(rain=0.0)
    s.weather_zones = [["zone", {"rain": 20.0, "cloud_cover": 60.0}, [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]],
                       ["zone", {"rain": 0.0}, [[500, 500], [1000, 500], [1000, 1000], [500, 1000]]]]
    rain, cover = sky.local(s, np.array([100.0, 700.0, -100.0]), np.array([100.0, 700.0, -100.0]))
    assert rain.tolist() == [20.0, 0.0, 0.0]
    assert cover.tolist() == [.6, .6, 0.0]                         # the second zone leaves cloud alone
    assert sky.any_weather(s) and not sky.any_weather(_site())


def test_the_kernel_moves_the_weather_as_numpy_does_and_with_the_wind():
    assert sky.available(), "an OpenCL graphics card is needed on this PC"
    s = _site(rain=5.0, cloud="Stratus", cloud_cover=50.0)
    centre, half = (0.0, 0.0), 2000.0
    g = sky.grids(s, centre, half)
    assert (g[3][0] > 9).all() and abs(g[3][1]).max() < .5        # east, at 10 m, over flat open land
    sk = sky.Sky(s)
    first = sk.frame(centre, half, 0.0)
    p = {"rain": sky.seeds(sky.RAIN_MOST, centre, half, 7, 0, sk.top),
         "cloud": sky.seeds(sky.PUFFS, centre, half, 11, sk.base, sk.base + .3 * (sk.cloud_top - sk.base))}
    speed = sky.speed_for(s, half)
    for _ in range(5):
        got = sk.frame(centre, half, .05)
        for k, rain in (("rain", 1), ("cloud", 0)):
            p[k], out = sky.step_numpy(p[k], sk.grid, centre, half, .05, speed, sk.top / sky.FALL, sk.top, rain)
            assert np.allclose(got[k][0], out[:, :3], atol=1e-2 * half / 1000 + 1e-3)
            assert (got[k][1] == (out[:, 3] > .5)).all()
    # puffs moved east by the wind (wrapping round the square aside), not north
    dx = got["cloud"][0][:, 0] - first["cloud"][0][:, 0]
    dx = (dx + half) % (2 * half) - half
    assert np.median(dx) == pytest.approx(speed * g[3][0].mean() * .25, rel=.05)
    assert abs(got["cloud"][0][:, 1] - first["cloud"][0][:, 1]).max() < 1
    assert got["rain"][1].mean() == pytest.approx(np.clip(60 * np.sqrt(5), 60, 700) / 700, abs=.08)
    assert got["cloud"][1].mean() == pytest.approx(.5, abs=.2)


def test_rain_shows_only_in_its_zone():
    s = _site(rain=0.0)
    s.weather_zones = [["zone", {"rain": 50.0}, [[0, -2000], [2000, -2000], [2000, 2000], [0, 2000]]]]
    got = sky.Sky(s).frame((0.0, 0.0), 2000.0, .1)
    P, shown = got["rain"]
    cell = 4000 / (sky.GRID - 1)
    assert shown.any() and (P[shown, 0] >= -2 * cell).all()          # east half only, give or take the grid's smoothing
    assert not got["cloud"][1].any()


def test_a_frame_does_not_hold_up_the_window():
    s = _site(rain=30.0, cloud="Cumulus", cloud_cover=80.0)
    sk = sky.Sky(s)
    sk.frame((0.0, 0.0), 5000.0, 0.0)                              # the grids are built once per camera move
    t = time.perf_counter()
    for _ in range(50):
        sk.frame((0.0, 0.0), 5000.0, 1 / 15)
    assert (time.perf_counter() - t) / 50 < .005


def test_range_draws_moving_weather_and_zones(win):                        # noqa: F811
    r, p = win.range_tab, win.p
    r.tabs.set(0)
    p.site.weather = {**p.site.weather, "rain": 0.0, "temp": 15.0}
    r.build_site()
    r.pick_tool("zone")
    assert r.brush == "zone"
    r.zone_rain, r.zone_cover = 25.0, 0.0
    p.site.weather_zones = [["zone", r.zone_weather(), [[-5e4, -5e4], [5e4, -5e4], [5e4, 5e4], [-5e4, 5e4]]]]
    r.anim = True
    r.draw_weather()
    assert "wxrain" in r.view.actors and r.sky is not None
    before = r.view.actors["wxrain"].GetMapper().GetInput().GetPoints().GetPoint(0)
    r.idle_s += .2
    r.draw_weather()
    after = r.view.actors["wxrain"].GetMapper().GetInput().GetPoints().GetPoint(0)
    assert before != after
    r.remove_zone()
    assert p.site.weather_zones == []
    r.anim = False
    r.draw_weather()
    assert "wxrain" not in r.view.actors and r.sky is None
    r.escape()
