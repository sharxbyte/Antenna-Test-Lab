"""Sculpting tools, undo kept to its tab, and stealth skin presets (ROADMAP, Requests for 0.1.6.5)."""
from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

from rcsrange.materials import Material
from rcsrange.project import load_skin, save_skin
from rcsrange.stack import Layer, Stack
from rcsrange.tile import footprint, interfaces
from tests.test_ui import app, spin, win  # noqa: F401
from tests.test_ui_edges import layers  # noqa: F401

L = Qt.MouseButton.LeftButton


def test_brush_shapes_and_edges():
    at = [[.5, .5]]
    hard, soft = (footprint(48, at, .25, square=True, hard=h) for h in (True, False))
    assert set(np.unique(hard)) == {0, 1} and hard.mean() == pytest.approx(.25, abs=.03)            # half by half
    assert len(np.unique(soft)) > 4 and soft.max() == 1
    assert footprint(48, at, .25, hard=True).mean() == pytest.approx(np.pi / 16, abs=.02)
    line = footprint(48, np.linspace([.1, .5], [.9, .5], 99), .05, hard=True)
    assert line[10:38, 24].all() and not line[:, 5].any()
    assert footprint(48, [[0, 0]], .1, hard=True)[-1, -1] == 1                                       # wraps round


@pytest.fixture
def map_(layers):  # noqa: F811
    layers.detail = 1
    layers.refresh()
    spin(.2)
    return layers.canvas


def on(c, u, v):
    b = c._box()
    return QPoint(round(b.left() + u * b.width()), round(b.bottom() - v * b.height()))


def stroke(c, *at):
    QTest.mousePress(c, L, pos=on(c, *at[0]))
    for q in at[1:]:
        QTest.mouseMove(c, on(c, *q))
    QTest.mouseRelease(c, L, pos=on(c, *at[-1]))


def test_one_stroke_changes_a_place_once_and_leaves_the_rest(layers, map_):  # noqa: F811
    c, before = map_, interfaces(layers.s)[0][-1]
    c.brush.amount, c.brush.hard = 2e-4, True
    stroke(c, (.3, .5), (.7, .5), (.3, .5), (.7, .5), (.3, .5))
    top = interfaces(layers.s)[0][-1]
    assert (top - before).max() == pytest.approx(2e-4, rel=.01)
    assert abs((top - before)[:, 2]).max() < 1e-9                             # what was not touched stays where it was
    stroke(c, (.3, .5), (.7, .5))
    assert (interfaces(layers.s)[0][-1] - before).max() == pytest.approx(4e-4, rel=.01)


def test_a_line_between_two_points_that_snap(layers, map_):  # noqa: F811
    o = map_.brush
    o.line, o.hard, o.square, o.grid, o.snap, o.radius = True, True, True, 4, True, .05
    QTest.mouseClick(map_, L, pos=on(map_, .27, .48))
    assert map_.first == pytest.approx([.25, .5]) and layers.s.layers[0].sculpt is None
    QTest.mouseClick(map_, L, pos=on(map_, .73, .52))
    h = layers.s.layers[0].sculpt
    assert map_.first is None and (h[13:35, 24] > 0).all() and h[:, 15].max() == 0


def test_tools_stay_set_and_the_preview_marks_the_brush(layers, map_):  # noqa: F811
    o = map_.brush
    o.grid, o.snap, o.square = 8, True, True
    for i in (0, 2, 3, 1):
        layers.tabs.set(i)
        spin(.05)
    assert layers.canvas is not map_ and layers.canvas.brush is o and o.snap and o.grid == 8
    at = QPointF(on(layers.canvas, .5, .5))                                    # sent straight: a hidden desktop has no hovering mouse
    none = Qt.MouseButton.NoButton
    layers.canvas.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, at, at, none, none, Qt.KeyboardModifier.NoModifier))
    assert "lbrush" in layers.sandwich.actors
    layers.canvas.pointed.emit(None)
    assert "lbrush" not in layers.sandwich.actors
    s = layers.get_state()
    layers.tool = type(o)()
    layers.set_state(s)
    assert layers.tool == o


def test_undo_stays_in_its_tab(win, layers, map_):  # noqa: F811
    layers.apply_tile_sculpt()                                                 # the layer itself, done in Layers
    layers.tabs.set(2)
    was = layers.m.mirror
    win.begin("Symmetry")
    layers.put(replace(layers.m, mirror=None if was else (0.0, 1.0, 0.0, 0.0)))
    now = layers.m.mirror
    layers.tabs.set(1)
    spin(.1)
    stroke(layers.canvas, (.5, .5))
    assert layers.s.layers[0].sculpt is not None
    win.undo()
    assert layers.s.layers[0].sculpt is None
    win.undo()                                                                 # nothing left here: symmetry is not touched
    assert layers.m.mirror == now and "Symmetry" in win.msg.text()
    layers.tabs.set(2)
    win.undo()
    assert layers.m.mirror == was


def test_skin_preset_keeps_layers_sculpting_and_own_materials(win, layers, tmp_path):  # noqa: F811
    own = Material("My foam", [(1e9, 2.0, .1, 1.0, 0.0)], custom=True, status="custom", source="test")
    s = Stack("Skin", tile=.02, layers=[Layer("My foam", 3e-3, pattern="pyramids", depth=1e-3, sculpt=np.random.rand(48, 48) * 1e-4)])
    f = tmp_path / "Skin.rcsskin"
    save_skin(f, s, {"My foam": own})
    back, mats = load_skin(f)
    assert replace(back, layers=[]) == replace(s, layers=[]) and np.array_equal(back.layers[0].sculpt, s.layers[0].sculpt)
    assert replace(back.layers[0], sculpt=None) == replace(s.layers[0], sculpt=None) and mats["My foam"].to_dict() == own.to_dict()
    layers.apply_tile_sculpt()
    layers.add_skin(f)
    assert layers.s.name == "Skin" and "My foam" in win.p.materials
    (tmp_path / "bad.rcsskin").write_bytes(b"no")
    layers.add_skin(tmp_path / "bad.rcsskin")
    assert "not a readable" in win.msg.text()


def test_choosing_faces_keeps_the_stack_and_never_asks(win, layers, monkeypatch):  # noqa: F811
    """The user added the bullet-resistant glass, and every click on a face asked whether to apply the stack."""
    from PySide6.QtWidgets import QInputDialog, QMessageBox, QPushButton
    layers.discard_tile_sculpt()
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: (next(t for t in a[3] if t.startswith("Bullet")), True))
    layers.new_stack()
    i, asked = layers.stack_i, []
    layers.layer_i = 0
    layers.put_layer("Change thickness", True, thickness=7e-3)                 # a change that waits for Apply
    layers.layer_i = None
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or QMessageBox.StandardButton.Cancel)
    layers.put(replace(layers.m, mirror=None))
    layers.set_mode("Face")
    for f in (0, 1, 2):
        layers.choose(layers.faces | {f})
        spin(.05)
    assert not asked and layers.stack_i == i and layers.faces == {0, 1, 2}
    next(b for b in layers.layer_panel.findChildren(QPushButton) if b.text().startswith("Apply to selection")).click()
    spin(.1)
    assert not asked and (layers.m.face_stack[:3] == i).all() and (layers.m.face_stack[3:] != i).all()
    assert layers.m.stacks[i].layers[0].thickness == 7e-3
