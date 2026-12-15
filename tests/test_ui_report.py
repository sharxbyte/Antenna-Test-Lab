"""The Radar Profile tab's further views: sweeps, parts, heat, infrared and measured results."""
import pytest
from PySide6.QtWidgets import QLabel

from rcsrange.materials import Material
from rcsrange.model import new_shape
from rcsrange.project import Project
from rcsrange.stack import Layer, Stack
from rcsrange.ui.plots import HeatMap, XYPlot
from tests.test_ui import app, spin, wait, win  # noqa: F401


@pytest.fixture
def rep(win):                                                              # noqa: F811
    p = Project()
    p.calc["bounces"] = False
    p.materials["Rubber"] = Material("Rubber", [(10e9, 7, .05, 1.6, .9)], custom=True, density=3000.0, heat_k=.4, heat_c=1000.0, emissivity=.9)
    m = new_shape(p.new_id(), "Box")
    m.stacks = [Stack("Coat", layers=[Layer("Rubber", 2e-3)])]
    p.models.append(m)
    win.replace_project(p)
    win.show_tab(3)
    spin()
    t = win.report_tab
    t.opt["steps"] = 5
    return t


def text(t):
    return " ".join(w.text() for w in t.panel.findChildren(QLabel))


def test_every_view_calculates_and_goes_stale(rep):
    t = rep
    for v, kind in (("freq", HeatMap), ("two", XYPlot), ("map", HeatMap), ("parts", None)):
        t.opt["view"] = v
        t.show_result()
        assert "study_" + v not in t.p.results
        t.studies.go.click()
        wait(t.win)
        spin(.2)
        r, fresh = t.studies.result(v)
        assert r is not None and fresh and (kind is None or t.panel.findChildren(kind)) and "Out of date" not in text(t)
        assert t.side.isVisible() == (v == "parts")
    assert "p_body" in t.view.actors and any(k.startswith("p_lab") for k in t.view.actors)
    t.opt["tx_az"] = 30.0
    t.show_result()
    assert "Out of date" in text(t) and t.side_old.text()
    t.close_side()
    assert not t.side.isVisible()


def test_the_echo_pattern_in_3d_and_its_cut_across_the_line_of_sight(rep):
    t = rep
    t.opt["fineness"] = "Quick"
    t.studies.run("all")
    wait(t.win)
    assert t.paint == "all" and "p_echo" in t.view.actors and "p_radar" in t.view.actors
    t.pattern_b.setChecked(False)                          # the 3D surface hidden: its cut is drawn round the model
    spin(.1)
    assert "p_echo" not in t.view.actors and "p_cut" in t.view.actors
    before = t.view.actors["p_cut"].GetMapper().GetInput().GetPoints().GetPoint(0)
    t.look_from(-90, 89)                                  # from above: the cut follows the view
    spin(.3)
    after = t.view.actors["p_cut"].GetMapper().GetInput().GetPoints().GetPoint(0)
    assert before != after
    import time
    end = time.time() + 30
    while t.studies._faces_job.isRunning() and time.time() < end:     # the faces coloured by their echo toward the viewer
        spin(.05)
    spin(.1)
    body = t.view.actors["p_body"].GetMapper().GetInput()
    assert body.GetCellData().GetScalars() is not None or body.GetPointData().GetScalars() is not None
    from PySide6.QtCore import QPointF
    got = t.studies.point(QPointF(t.view.width() / 2, t.view.height() / 2))     # over the model: the face and its share
    assert got is not None and 0 <= got[1] <= 1


def test_seen_by_offers_every_published_radar_and_sonar(rep):
    from rcsrange.project import presets
    from rcsrange.ui.report_tab import BY_HAND, TYPE
    t = rep
    for q in presets():
        t.opt["seen"] = TYPE + q["name"]
        assert t.studies.sensor()[:2] == ((q["f_min"] + q["f_max"]) / 2, q["kind"] == "sonar")
    t.opt.update(seen=BY_HAND, seen_freq=3e9, seen_pol="H")
    t.refresh()
    assert t.opt["seen"] == BY_HAND and t.studies.sensor() == (3e9, False, "H")
