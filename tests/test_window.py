"""Every tab opens, works something out, and takes the changes a user makes."""
import sys

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from antennalab.check import spin
from antennalab.project import example
from antennalab.ui.window import Window


@pytest.fixture
def win(tmp_path, monkeypatch):
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication([])
    faults = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: faults.append(a[1]))
    w = Window(example(), QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat))
    w.quiet = True
    w.show()
    spin(app, w)
    yield app, w
    spin(app, w)
    w.close()
    if faults:
        raise faults[0]


def test_tabs_undo_and_units(win):
    app, w = win
    for i in range(len(w.pages)):
        w.tabs.set(i)
        spin(app, w)
    w._units()
    w._theme()
    w.tabs.set(0)
    n = len(w.p.designs)
    w.pages[0].refresh()
    w.p.design.power = 55.0
    w.changed()
    w.undo()
    assert w.p.design.power != 55.0 and len(w.p.designs) == n
    w.redo()
    assert w.p.design.power == 55.0


def test_cad_to_antenna(win):
    app, w = win
    w.tabs.set(1)
    p, n = w.pages[1], len(w.p.designs)
    p._new_sketch()
    s = p.sk
    k = s.line(s.point(0, -500), s.point(0, 500))
    s.rule("length", [("i", k)], "1 m")
    p._edited(True)
    p._wires(True)
    assert len(w.p.designs) == n + 1 and w.stack.currentIndex() == 0
    spin(app, w)
    w.tabs.set(1)
    p._new_sketch()
    p.sk.rectangle(-60, 600, 60, 700)
    p._add("extrude")
    spin(app, w)
    assert p.shape is not None
    for x in list(p.canvas.s.items):
        p.canvas.sel = [("i", 0)]
        p._buttons()


def test_station_edits(win):
    app, w = win
    w.tabs.set(5)
    p = w.pages[5]
    n = len(w.p.wiring.blocks)
    for k in ("tuner", "battery"):
        p._add(k)
        spin(app, w)
    assert len(w.p.wiring.blocks) == n + 2
    p._remove(n)
    p.diagram.sel = ("link", 0)
    p.refresh()
    spin(app, w)
    assert p.rows


def test_own_wires(win):
    app, w = win
    w.tabs.set(0)
    p = w.pages[0]
    p._own()
    spin(app, w)
    n = len(w.p.design.rows)
    p._add_wire()
    spin(app, w)
    assert len(w.p.design.rows) == n + 1 and len(p.model.wires) == n + 1, w.status.text()
