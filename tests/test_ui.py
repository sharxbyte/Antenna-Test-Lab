"""Drives the real window with mouse events. Needs a desktop with OpenGL."""
import os
import time
from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from rcsrange.project import Project, demo
from rcsrange.simulate import DETECTED
from rcsrange.ui import theme
from rcsrange.ui.window import Window

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture(scope="module")
def app():
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    yield QApplication.instance() or QApplication([])


def spin(s=.15):
    end = time.time() + s
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(.005)


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(os.environ, "RCSRANGE_USER", str(tmp_path))
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: errors.append(a))
    # no test may wait for a person: solids become meshes when asked, and an import is left as it is
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    w = Window(demo(), settings=QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat))
    w.show()
    spin()
    yield w
    spin()
    w.dirty = False
    w.close()
    spin(.05)
    assert not errors, errors


def wait(w, limit=120):
    end = time.time() + limit
    while w.job and time.time() < end:
        spin(.05)
    assert w.job is None


def drag(view, a, b, steps=6):
    QTest.mousePress(view, LEFT, pos=a)
    for i in range(1, steps + 1):
        QTest.mouseMove(view, a + (b - a) * i / steps)
        spin(.02)
    QTest.mouseRelease(view, LEFT, pos=b)
    spin()


def pixel(view, P):
    xy, ok = view.project(np.atleast_2d(np.asarray(P, float)))
    assert ok[0]
    return QPoint(round(xy[0, 0]), round(xy[0, 1]))


def test_starts_dark_and_switches(win):
    assert theme.name() == "dark"
    win.flip_theme()
    assert theme.name() == "light" and win.settings.value("theme") == "light"


def test_simulate_play_and_stale(win):
    r = win.range_tab
    r.tabs.set(2)
    r.run()
    wait(win)
    s = np.asarray(r.result()["rows"][0]["state"])
    assert (s == DETECTED).any() and not r.stale()
    r.set_time(60)
    r.toggle_play()
    spin(.5)
    assert r.playing and r.t > 60.5
    r.toggle_play()
    n = len(win.p.items)
    r.delete()                                            # locked here
    assert len(win.p.items) == n
    win.p.items[0].pos[0] += 500
    r.update_strips()
    assert r.stale() and r.notes.text().startswith("Out of date")


def test_select_drag_lock_a_node(win):
    win.show_tab(1)
    spin()
    m = win.model_tab
    m.set_mode("Node")
    i = int(np.argmax(m.m.V[:, 0]))
    QTest.mouseClick(m.view, LEFT, pos=pixel(m.view, m.m.V[i]))
    spin()
    assert m.nodes == {i}
    V = m.m.V.copy()
    a = pixel(m.view, V[i])
    drag(m.view, a, a + QPoint(40, 10))
    moved = np.linalg.norm(m.m.V - V, axis=1)
    assert moved[i] > .05 and np.count_nonzero(moved > 1e-9) == 1
    m.toggle_lock()
    assert m.m.locked[i]
    V = m.m.V.copy()
    a = pixel(m.view, V[i])
    drag(m.view, a, a + QPoint(40, 10))
    assert np.array_equal(m.m.V, V)


def test_edited_model_is_used_on_the_range(win):
    win.show_tab(1)
    m = win.model_tab
    key = win.p.fingerprint()
    m.do("Scale", lambda x: x.edited(V=x.V * 2))
    assert win.p.fingerprint() != key
    win.show_tab(0)
    it = next(i for i in win.p.items if i.kind == "object")
    from vtkmodules.util.numpy_support import vtk_to_numpy
    P = vtk_to_numpy(win.range_tab.view.actors[f"item{it.id}"].GetMapper().GetInput().GetPoints().GetData())
    assert np.ptp(P[:, 0]) == pytest.approx(np.ptp(win.p.model(it.model).V[:, 0]), rel=1e-5)


def test_layers_tile_and_report(win):
    win.show_tab(1)
    m = win.model_tab
    m.tabs.set(1)
    spin()
    m.add_layer(tile=.012)
    m.put_layer("x", True, pattern="pyramids", depth=1e-3)
    spin()
    m.add_layer()
    spin()
    assert len(m.s.layers) == 2
    # the layer under the mouse is the one that opens
    s = m.sandwich
    j, V, _ = s.slabs[-1]
    top = V[:33 * 33].mean(0)
    p = pixel(s, top)
    assert s.at(QPointF(p)) == j == 1
    s.on_hover(QPointF(p))
    for _ in range(4):                                    # a still mouse must not make it flicker
        s.on_hover(QPointF(p))
        assert s.hot == 1
    m.layer_i, m.detail = 1, 0                            # a new layer over a textured one starts level; it may follow the texture
    m.refresh()
    spin()
    from PySide6.QtWidgets import QCheckBox
    assert m.s.layers[1].flat
    box = next(b for b in m.findChildren(QCheckBox) if b.text() == "Follow the texture below" and b.isVisible())
    assert not box.isChecked()
    from rcsrange.tile import interfaces
    assert np.ptp(interfaces(m.s)[0][-1]) < 1e-12
    m.layer_i, m.detail = 0, 1
    m.refresh()
    spin()
    win.show_tab(3)
    win.report_tab.run()
    wait(win, 300)
    r = win.p.results["report"]["data"]
    assert sum(x["db"] for x in r["rows"]) == pytest.approx(r["total_db"], abs=1e-6)
    win.report_tab.keep()


def test_basic_shape_and_faces(win, monkeypatch):
    win.show_tab(1)
    m = win.model_tab
    monkeypatch.setattr(QDialog, "exec", lambda self: 1)
    m.new_dialog()
    spin()
    assert len(win.p.models) == 2
    m.set_mode("Area")
    f = len(m.m.F)
    QTest.mouseClick(m.view, LEFT, pos=pixel(m.view, (m.m.V.min(0) + m.m.V.max(0)) / 2))
    spin()
    assert m.m.cad and len(m.faces) == f                                # one click takes the whole real face
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(1) or QMessageBox.StandardButton.Ok)
    m.to_mesh()
    assert asked and not m.m.cad
    m.put(replace(m.m, mirror=None))
    m.tabs.set(0)                                                    # a new shape opens on Import & symmetry
    m.set_mode("Face")
    m.faces = {0}
    m.refresh()
    m.delete()
    assert len(m.m.F) == f - 1


def test_save_and_resume(win, tmp_path):
    win.show_tab(1)
    win.model_tab.tabs.set(1)
    win.range_tab.sel = win.p.items[0].id
    f = tmp_path / "a.rcsproj"
    assert win.write(f) and not win.dirty
    cam = win.model_tab.view.camera_state()
    win.replace_project(Project())
    assert not win.p.items
    win.open(f)
    spin()
    assert win.tabs.index() == 1 and win.model_tab.tabs.index() == 1
    assert win.range_tab.sel == win.p.items[0].id
    assert np.allclose(np.ravel(list(win.model_tab.view.camera_state())), np.ravel(list(cam)))


def test_empty_project(app, win):
    win.replace_project(Project())
    for i in range(len(win.pages)):
        win.show_tab(i)
        spin(.05)
        for j in range(3 if i == 0 else 2 if i == 1 else 0):
            win.pages[i].tabs.set(j)
            spin(.05)


def test_donate_opens_paypal(win, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    win.donate_b.click()
    assert opened == ["https://paypal.me/sharxbyte"]
