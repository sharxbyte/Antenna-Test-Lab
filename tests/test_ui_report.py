"""The Test Results tab's further views: sweeps, parts, heat, infrared and measured results."""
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
