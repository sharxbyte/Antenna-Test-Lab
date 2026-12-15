"""The 3D RCS pattern is worked out once for every tab, and its file opens in either tab of another project."""
import numpy as np
import pytest
from PySide6.QtWidgets import QFileDialog

from rcsrange import pattern, sphere
from rcsrange.model import new_shape
from rcsrange.project import Project
from rcsrange.stack import Layer, Stack
from tests.test_ui import app, spin, wait, win  # noqa: F401


def project():
    p = Project()
    m = new_shape(p.new_id(), "Box")
    m.stacks = [Stack("Own name", layers=[Layer(next(iter(p.mats())), 2e-3)])]
    p.models.append(m)
    return p


@pytest.fixture
def counted(monkeypatch):
    runs, real = [], sphere.all_directions
    monkeypatch.setattr(sphere, "all_directions", lambda *a, **k: (runs.append(1), real(*a, **{**k, "points": 700}))[1])
    return runs


def test_worked_out_once_for_both_tabs(win, counted):                      # noqa: F811
    win.replace_project(project())
    win.show_tab(4)
    t, r = win.radar_tab, win.report_tab
    t.set_value("frequency", 3.21e9)
    t.preview_timer.stop()
    t.scan()
    wait(win, 300)
    win.show_tab(3)
    spin(.3)
    data, fresh = r.studies.result("all")
    assert fresh and data is t.profile and len(counted) == 1 and r.seen().freq == 3.21e9 and "p_echo" in r.view.actors
    r.opt["fineness"] = "Quick"
    r.studies.run("all")
    assert win.job is None and len(counted) == 1

    r.opt.update(seen="by hand", seen_freq=4e9, seen_pol="H")              # the other way round
    r.refresh()
    assert not r.studies.result("all")[1]
    r.studies.run("all")
    wait(win, 300)
    win.show_tab(4)
    t.preview_timer.stop()
    assert len(counted) == 2 and t.frequency == 4e9 and t.pol == "H" and t.ball_on() and "r_ball" in t.view.actors
    assert t.sweep["sigma"].max() == pytest.approx(t.profile["top"].max())
    t.scan()
    assert win.job is None and len(counted) == 2
    win.flip_calc("edges")                                                 # a shared setting: the old pattern is not passed off as new
    t.preview_timer.stop()
    assert t.profile is None and t.stored() is None


@pytest.mark.parametrize("tab", (3, 4))
def test_file_opens_in_either_tab_of_another_project(win, counted, monkeypatch, tmp_path, tab):     # noqa: F811
    win.replace_project(project())
    win.show_tab(4)
    win.radar_tab.preview_timer.stop()
    win.radar_tab.scan()
    wait(win, 300)
    f = str(tmp_path / "box.rcsecho")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (f, ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (f, ""))
    win.radar_tab.export()
    was = win.radar_tab.profile

    win.replace_project(project())                                         # the same model: not added twice
    win.show_tab(tab)
    win.import_echo()
    assert len(win.p.models) == 1
    q = Project()
    q.models.append(new_shape(q.new_id(), "Sphere"))
    q.calc["bounces"] = False
    win.replace_project(q)
    win.show_tab(tab)
    win.import_echo()
    spin(.3)
    win.radar_tab.preview_timer.stop()
    assert len(win.p.models) == 2 and win.p.models[1].stacks[0].name == "Own name" and win.p.calc["bounces"] and len(counted) == 1
    r, fresh = win.report_tab.studies.result("all")
    assert fresh and np.array_equal(r["sigma"], was["sigma"]) and win.tabs.index() == tab
    win.show_tab(4)
    win.radar_tab.preview_timer.stop()
    assert win.radar_tab.ball_on() and win.radar_tab.model_id == win.p.models[1].id


def test_key_follows_only_what_the_echo_depends_on():
    p = project()
    k = lambda: pattern.key(p, p.models[0].id, 3e9)
    a = k()
    p.site.kind, p.models[0].name, p.models[0].stacks[0].name = "mixed", "Other", "Another"
    assert k() == a
    p.models[0].stacks[0].layers[0].thickness *= 2
    assert k() != a
