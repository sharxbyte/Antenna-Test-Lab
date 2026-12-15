"""Heat map of the reflected signal: the same figures as receivers in the simulation, shadows, water and the window."""
import numpy as np
import pytest
from PySide6.QtWidgets import QLabel

from rcsrange import glow, simulate
from rcsrange.project import Project, demo
from rcsrange.ui.widgets import Choice
from tests.test_ui import app, spin, wait, win  # noqa: F401
from tests.test_ui_range import choose, field, tick


def still(p):
    for i in p.items:
        i.path["kind"] = "still"
    p.calc["bounces"] = False
    p.sim["samples"] = 2
    return p


def against_receivers(p, r, spots, tol):
    """Put a receiver on each spot, run the simulation, and compare its margin with the map."""
    e = p.emitters()[0]
    for i, j in spots:
        rx = p.add_item("receiver", r["x"][i], r["y"][j])
        rx.pos = [float(r["x"][i]), float(r["y"][j]), float(r["z"][i, j])]
        rx.aim = "track"
        row = next(x for x in simulate.run(p)["rows"] if x["receiver"] == rx.id)
        p.items.remove(rx)
        got, want = r["level"][0][i, j], row["margin"][0]
        if np.isfinite(got):
            assert got == pytest.approx(want, abs=tol), (i, j)
        else:
            assert row["state"][0] != simulate.DETECTED
    assert e


def test_radar_map_equals_receivers():
    p = still(demo())
    p.site.strokes = [["raise", 4000, -2000, 2500, 1500]]
    r = glow.make(p, p.emitters()[0].id, [0.0], "Quick")
    L = r["level"][0]
    n = len(L)
    against_receivers(p, r, [(2, 3), (n // 2, n // 2), (n - 3, 4), (20, 25), (9, 28)], .3)
    lit = np.isfinite(L)
    assert lit.any() and (~lit).any()                  # the hill throws a shadow
    flat = still(demo())
    assert np.isfinite(glow.make(flat, flat.emitters()[0].id, [0.0], "Quick")["level"]).sum() > lit.sum()
    # nothing beyond the radar's own limit
    p.emitters()[0].limit = 1.0
    assert not np.isfinite(glow.Scene(p, p.emitters()[0], 8).levels(p.items[1], 0.0, np.array([[2000.0, 5000.0, 2.0]]))).any()


def sea():
    p = Project()
    p.site.kind, p.site.depth = "sea", 200.0
    from rcsrange.model import new_shape
    p.models.append(new_shape(p.new_id(), "Sphere", radius=3.0))
    s = p.add_item("sonar", 0, 0)
    s.pos, s.limit, s.freq, s.aim = [0.0, 0.0, -40.0], 20_000.0, 2000.0, "track"
    o = p.add_item("object", 800, 0, model=p.models[0].id)
    o.pos = [800.0, 0.0, -100.0]
    return still(p)


@pytest.mark.parametrize("where", ["surface", "seabed", "slice"])
def test_sonar_map_equals_receivers(where):
    p = sea()
    r = glow.make(p, p.emitters()[0].id, [0.0], "Quick", where, 60.0)
    z = {"surface": -1, "seabed": -199, "slice": -60}[where]
    assert r["sonar"] and np.allclose(r["z"], z)
    against_receivers(p, r, [(3, 3), (16, 20), (28, 8)], .3)


def test_bent_paths_on_the_map():
    p = sea()
    p.site.rays = True
    r = glow.make(p, p.emitters()[0].id, [0.0], "Quick", "slice", 60.0)
    e = p.emitters()[0]
    X, Y = np.meshgrid(r["x"], r["y"], indexing="ij")
    reach = np.hypot(X - e.pos[0], Y - e.pos[1]) < .4 * e.limit      # the map covers the whole grid; spots within reach are lit
    assert np.isfinite(r["level"][0][reach]).all()
    against_receivers(p, r, [(3, 3), (16, 20), (28, 8)], 5)        # fans between bearings and distances are joined by lines


def test_land_is_left_out_for_sonar():
    p = sea()
    p.site.kind, p.site.coast, p.site.slope = "mixed", 300.0, .1
    p.items[1].pos = [-600.0, 0.0, -40.0]
    r = glow.make(p, p.emitters()[0].id, [0.0], "Quick")
    X = np.broadcast_to(r["x"][:, None], r["z"].shape)
    assert np.isnan(r["level"][0][X > 320]).all() and np.isfinite(r["level"][0][X < 200]).any()


def test_map_in_the_window(win):                                           # noqa: F811
    t, p = win.range_tab, win.p
    p.calc["bounces"] = False
    p.add_item("object", 5000, 2000, model=p.models[0].id)
    t.tabs.set(2)
    tick(t.sim_panel, "Show a heat map")
    t.glow.o.update(detail="Quick", count=3)
    t.glow.run()
    wait(win)
    spin(.2)
    assert "glow" in t.view.actors and len(t.glow.result()[0]["t"]) == 3
    assert t.glow.shown == 0 and t.glow.on_item(p.items[1].id) is not None
    t.set_time(p.sim["duration"])
    assert t.glow.shown == 2
    choose(field(t.sim_panel, "Show", Choice), True)
    assert t.glow.shown is None
    n = t.view.actors["glow"].GetMapper().GetInput().GetNumberOfCells()
    tick(t.sim_panel, "Only where")
    assert t.view.actors["glow"].GetMapper().GetInput().GetNumberOfCells() < n
    p.items[0].freq *= 1.1
    win.touch()
    t.draw()
    t.build()
    assert "glow" not in t.view.actors and any("Out of date" in w.text() for w in t.sim_panel.findChildren(QLabel))
    t.tabs.set(1)
    assert "glow" not in t.view.actors


def test_the_map_covers_the_whole_grid_and_adds_every_radar():
    p = still(demo())
    a = p.emitters()[0]
    b = p.add_item("radar", -3000, 2000)
    b.freq, b.limit, b.aim = a.freq, a.limit, "track"
    one, two = (glow.make(p, e.id, [0.0], "Quick") for e in (a, b))
    both = glow.make(p, "radars", [0.0], "Quick")
    half = p.extent()
    assert both["x"][0] == pytest.approx(-half) and both["x"][-1] == pytest.approx(half)     # the whole grid
    assert np.diff(both["x"]).min() < .5 * np.diff(both["x"]).max()                          # finer round radars and objects
    with np.errstate(divide="ignore"):
        want = 10 * np.log10(10 ** (one["level"][0] / 10) + 10 ** (two["level"][0] / 10))
    lit = np.isfinite(want)
    assert lit.any() and np.allclose(both["level"][0][lit], want[lit], atol=.01)
