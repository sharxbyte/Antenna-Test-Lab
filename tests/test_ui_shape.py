"""Choosing with the mouse, the live preview of fewer faces, sketches, the front and the size, and marking faces."""
import numpy as np
import pytest
import trimesh
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QInputDialog, QLabel, QMenu, QPushButton, QSlider

from rcsrange import parts as G
from rcsrange.model import Model, face_geometry, find_symmetry, new_shape, replace
from rcsrange.project import Project
from rcsrange.ui.widgets import Choice
from tests.test_ui import app, pixel, spin, wait, win  # noqa: F401
from tests.test_ui_range import choose, field

L, R, M = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


@pytest.fixture(autouse=True)
def plain_sketch(monkeypatch):
    """A sketch button first asks what is being sketched: answer with the plain patch."""
    from rcsrange.ui.openings_panel import Openings
    plain = next(k for k, v in Openings.WHAT.items() if v == Openings.PATCH)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: (plain, True))


def open_model(win, m):                                                    # noqa: F811
    p = Project()
    m.id = p.new_id()
    p.models.append(m)
    win.replace_project(p)
    win.show_tab(1)
    spin(.2)
    return win.model_tab


@pytest.fixture
def ball(win):                                                             # noqa: F811
    t = trimesh.creation.icosphere(5, .5)
    return open_model(win, Model(1, "Ball", t.vertices, t.faces))


@pytest.fixture
def box(win):                                                              # noqa: F811
    return open_model(win, new_shape(1, "Box", length=.4, width=.3, height=.2).edited(mirror=None))


def pull(view, button, pts, mods=Qt.KeyboardModifier.NoModifier):
    QTest.mousePress(view, button, mods, pts[0])
    for p in pts[1:]:
        QTest.mouseMove(view, p)
        spin(.01)
    QTest.mouseRelease(view, button, mods, pts[-1])
    spin(.1)


def ring(c, r=60, n=24):
    return [c + QPoint(round(r * np.cos(a)), round(r * np.sin(a))) for a in np.linspace(0, 2 * np.pi, n)]


def press(tab, text, panel=None):
    next(b for b in (panel or tab.shape_panel).findChildren(QPushButton) if b.text() == text).click()
    spin(.2)


def import_panel(tab):
    """Front and size live on the Import tab only."""
    tab.tabs.set(3)
    spin(.1)
    return tab.import_panel


def settle(win, tab):                                                      # noqa: F811
    wait(win)
    for _ in range(600):
        if tab.tools.work is None and not tab.tools.timer.isActive():
            break
        spin(.05)
    spin(.1)
    assert tab.tools.work is None


def middle(tab):
    return QPoint(tab.view.width() // 2, tab.view.height() // 2)


def test_mouse_buttons(ball):
    v, c = ball.view, middle(ball)
    f, d = v.focus(), v.eye() - v.focus()
    pull(v, M, [c, c + QPoint(20, 0), c + QPoint(60, 0)])
    assert np.linalg.norm(v.focus() - f) > 0 and np.allclose(v.eye() - v.focus(), d)          # moved, not turned
    f = v.focus()
    pull(v, R, [c, c + QPoint(20, 0), c + QPoint(60, 0)])
    assert np.allclose(v.focus(), f) and not np.allclose(v.eye() - v.focus(), d) and not ball.nodes
    far = v.distance()

    def wheel(y):
        QApplication.sendEvent(v, QWheelEvent(QPointF(c), QPointF(c), QPoint(), QPoint(0, y), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                              Qt.ScrollPhase.NoScrollPhase, False))
    wheel(120)
    assert v.distance() < far
    wheel(-120)
    assert np.isclose(v.distance(), far)


def quiet_menu(monkeypatch):
    """Menus are built but not shown, because an open menu takes the mouse."""
    shown = []
    monkeypatch.setattr(QMenu, "popup", lambda self, *a: shown.append(self))
    return shown


def items(menu):
    return {a.text().split("\t")[0]: a for a in menu.actions() if a.text()}


def test_left_click_chooses_and_right_click_asks(ball, monkeypatch):
    v, c, shown = ball.view, middle(ball), quiet_menu(monkeypatch)
    assert ball.mode == "Face"
    QTest.mouseClick(v, R, pos=c)
    spin(.05)
    assert not ball.faces and len(shown) == 1 and "Delete faces" not in items(shown[0]) and "Choose everything" in items(shown[0])
    QTest.mouseClick(v, L, pos=c)
    spin(.05)
    f = set(ball.faces)
    QTest.mouseClick(v, R, pos=c + QPoint(40, 0))
    spin(.05)
    assert len(f) == 1 and ball.faces == f and {"Delete faces", "Group", "These faces are"} <= set(items(shown[1]))
    kinds = items(items(shown[1])["These faces are"].menu())
    assert "Control surface" not in kinds                  # legacy marks stay static and are not offered for new faces
    kinds["Intake cover"].trigger()
    spin(.1)
    assert G.part_of(ball.m)[sorted(f)].tolist() == ["Intake cover"] and ball.faces == f
    ball.set_mode("Node")
    QTest.mouseClick(v, L, pos=c)
    spin(.05)
    assert len(ball.nodes) == 1 and "n_sel" in v.actors and "n_ring" in v.actors
    i = next(iter(ball.nodes))
    assert (ball.m.V[i] @ (v.eye() - v.focus())) > 0                       # on the near side


def test_ctrl_adds_and_shift_takes_the_area(box):
    box.set_mode("Face")
    v = box.view
    top = [i for i, f in enumerate(box.m.F) if (box.m.V[f][:, 2] > .09).all()]
    at = [pixel(v, box.m.V[box.m.F[i]].mean(0)) for i in top]
    QTest.mouseClick(v, L, pos=at[0])
    spin(.05)
    assert box.faces == {top[0]}
    QTest.mouseClick(v, L, CTRL, at[1])
    spin(.05)
    assert box.faces == set(top) and "x_sel" in v.actors and "x_edge" in v.actors
    QTest.mouseClick(v, L, CTRL, at[1])
    spin(.05)
    assert box.faces == {top[0]}
    box.select_none()
    QTest.mouseClick(v, L, SHIFT, at[0])
    spin(.05)
    assert box.faces == set(top)


def test_lasso_takes_what_can_be_seen(ball):
    v, c = ball.view, middle(ball)
    out = v.eye() - v.focus()
    ball.set_outline("Lasso")
    e = v.eye()
    pull(v, L, ring(c))
    assert np.allclose(v.eye(), e) and "box_line" in v.actors             # the view held still
    near = set(ball.faces)
    C = ball.m.V[ball.m.F].mean(1)
    assert len(near) > 50 and (C[sorted(near)] @ out > 0).all()
    ball.flip_behind()
    ball.sel.confirm()
    pull(v, L, ring(c))
    assert near < ball.faces and (C[sorted(ball.faces - near)] @ out < 0).any()
    ball.flip_behind()
    pull(v, L, ring(c + QPoint(90, 0), 25), CTRL)
    assert len(ball.faces) > len(near)                                     # added to what was chosen
    ball.set_mode("Node")
    pull(v, L, ring(c))
    assert len(ball.nodes) > 20 and (ball.m.V[sorted(ball.nodes)] @ out > 0).all()


def test_lasso_chooses_edges(box):
    box.set_mode("Edge")
    box.set_outline("Lasso")
    c = middle(box)
    pull(box.view, L, ring(c, min(c.x(), c.y()) - 5))
    assert len(box.edges) == 9                                             # nine of a box's twelve edges face the eye
    box.flip_behind()
    box.sel.confirm()
    pull(box.view, L, ring(c, min(c.x(), c.y()) - 5))
    assert len(box.edges) == 12


def test_the_box_can_be_changed_until_enter(ball):
    v, c = ball.view, middle(ball)
    C = ball.m.V[ball.m.F].mean(1)

    def inside(a, b):
        xy, _ = v.project(C)
        return set(np.nonzero((xy > [a.x(), a.y()]).all(1) & (xy < [b.x(), b.y()]).all(1) & (C @ (v.eye() - v.focus()) > 0))[0])
    QTest.mouseClick(v, L, pos=c + QPoint(90, 90))
    spin(.05)
    before = set(ball.faces)
    a, b = c - QPoint(60, 40), c + QPoint(60, 40)
    pull(v, L, [a, c, b])
    first = set(ball.faces)
    assert first and first == inside(a, b) and "box_grip" in v.actors and ball.confirm_b.isVisible()
    pull(v, L, [b, b + QPoint(10, 10), b + QPoint(40, 20)])                # a corner handle
    assert ball.faces == inside(a, b + QPoint(40, 20)) > first
    d = QPoint(-30, 10)
    pull(v, L, [c, c + QPoint(-10, 0), c + d])                             # the inside moves it
    assert ball.faces == inside(a + d, b + QPoint(40, 20) + d)
    kept = set(ball.faces)
    v.set_camera([*(v.focus() + [0, 0, v.distance()] + np.array([1e-3, 0, 0])), *v.focus()])
    spin(.3)
    assert ball.faces == kept and v.box is None and "box_line" not in v.actors   # turning the view keeps the chosen faces
    ball.escape()
    assert before and not ball.faces                                       # with no box left, Esc chooses nothing
    pull(v, L, [a, c, b])
    got = set(ball.faces)
    QTest.keyClick(v, Qt.Key.Key_Return)
    spin(.1)
    assert ball.faces == got and v.box is None and not ball.confirm_b.isVisible()
    ball.set_outline("Oval")
    pull(v, L, [a, c, b])
    xy, _ = v.project(C[sorted(ball.faces)])
    assert 0 < len(ball.faces) < len(got) and ((((xy - [c.x(), c.y()]) / [60, 40]) ** 2).sum(1) < 1.01).all()


def test_groups_types_and_merging_in_the_panel(ball, monkeypatch):
    v, c = ball.view, middle(ball)
    for k in (-70, 70):
        pull(v, L, [c + QPoint(k - 25, -25), c + QPoint(k, 0), c + QPoint(k + 25, 25)])
        press(ball, "Group")
    one, two = (np.nonzero(G.members(ball.m, g))[0] for g in (0, 1))
    ball.sel.choose_faces(np.r_[one, two])
    spin(.1)
    press(ball, "Group")
    assert [g["parent"] for g in ball.m.groups] == [2, 2, -1]
    ball.sel.mark("Control surface")
    spin(.1)
    tree = ball.sel.tree
    tree.clearSelection()
    tree.topLevelItem(0).child(0).setSelected(True)
    tree.chosen.emit()
    spin(.1)
    assert ball.faces == set(one)
    press(ball, "Make it body")
    assert set(G.part_of(ball.m)[one]) == {"Body"} and set(G.part_of(ball.m)[two]) == {"Control surface"}
    assert "purple" in v.corner["bl"].GetInput()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Left", True))
    press(ball, "Rename…")
    assert ball.m.groups[0]["name"] == "Left"
    press(ball, "Merge faces")
    n = face_geometry(ball.m.V, ball.m.F[sorted(ball.faces)])[1]
    assert ball.faces and np.ptp(n, axis=0).max() < 1e-9 and ball.m.mesh().is_watertight and set(np.nonzero(G.members(ball.m, 0))[0]) == ball.faces


def test_symmetry_is_found_shown_and_kept(box):
    press_check = next(x for x in import_panel(box).findChildren(QCheckBox) if x.text().startswith("Symmetrical"))
    press_check.click()
    spin(.2)
    m = box.m
    assert np.allclose(np.abs(m.mirror), (0, 1, 0, 0), atol=1e-9) and m.mesh().is_watertight and np.isclose(m.mesh().volume, .024)
    side = np.nonzero(face_geometry(m.V, m.F)[1][:, 1] > .9)[0]
    box.sel.choose_faces(side)
    spin(.1)
    assert "x_twin" in box.view.actors
    box.sel.mark("Window")
    assert (G.part_of(box.m) == "Window").sum() == 2 * len(side)
    box.sel.extrude(.05)
    assert np.allclose(np.ptp(box.m.V, axis=0), (.4, .4, .2)) and find_symmetry(box.m)[1] < 1e-9
    v = box.m.mesh().volume
    press(box, "Copy left half", import_panel(box))
    assert np.isclose(box.m.mesh().volume, v) and "stayed the same" in box.win.msg.text()


def test_layers_on_the_body_leave_the_windows(box):
    n = face_geometry(box.m.V, box.m.F)[1]
    top, side = np.nonzero(n[:, 2] > .9)[0], np.nonzero(n[:, 1] > .9)[0]
    box.do("Mark", lambda m: G.mark(G.mark(m, top, "Window"), side, "Control surface"))
    box.do("Stack", lambda m: replace(m, stacks=[*m.stacks, replace(m.stacks[0], name="Coat")]))
    i = len(box.m.stacks) - 1
    box.put_on(G.body_faces(box.m), i)
    spin(.1)
    assert (box.m.face_stack[side] == i).all() and (G.part_of(box.m)[top] == "Window").all() and (box.m.face_stack == i).sum() == len(box.m.F) - len(top)


def test_choosing_does_not_build_the_surface_again(ball):
    body = ball.view.actors["m_body"]
    ball.select_all()
    assert ball.view.actors["m_body"] is body
    ball.do("Scale", lambda x: x.edited(V=x.V * 2))
    assert ball.view.actors["m_body"] is not body


def test_live_preview_and_apply(win, ball):                                # noqa: F811
    m = ball.m
    press(ball, "Simplify by threshold…")
    settle(win, ball)
    assert ball.tools.active() and ball.m is m
    first = ball.tools.result.after
    s = ball.shape_panel.findChildren(QSlider)[0]
    for x in (600, 700, 800):                                              # several changes while one is being worked out
        s.setValue(x)
        spin(.02)
    settle(win, ball)
    r = ball.tools.result
    assert r.after < first < len(m.F) and ball.m is m
    assert np.isclose(r.distance, ball.tools.distance) and f"{r.after:,}" in ball.tools.text.text()
    assert ball.view.actors["m_body"].GetMapper().GetInput().GetNumberOfCells() == r.after     # the view shows it
    QTest.mouseClick(ball.view, R, pos=middle(ball))
    assert not ball.nodes                                                  # nothing can be chosen meanwhile
    press(ball, "Use this")
    assert len(ball.m.F) == r.after and not ball.tools.active()
    win.undo()
    assert len(ball.m.F) == len(m.F)


def test_preview_can_be_left(win, ball):                                   # noqa: F811
    m = ball.m
    for leave in (ball.escape, lambda: press(ball, "Cancel")):
        press(ball, "Simplify by threshold…")
        settle(win, ball)
        leave()
        spin(.2)
        assert not ball.tools.active() and ball.m is m and ball.view.actors["m_body"].GetMapper().GetInput().GetNumberOfCells() == len(m.F)


def test_a_large_model_is_simplified_in_a_helper_process(win, ball, monkeypatch):                # noqa: F811
    from rcsrange import procs, simplify
    monkeypatch.setattr(simplify, "LARGE", 0)
    n = len(procs.running())
    test_live_preview_and_apply(win, ball)
    test_auto_shows_a_closed_mesh_first(win, ball)
    press(ball, "Simplify by threshold…")
    settle(win, ball)
    assert isinstance(ball.tools.job, simplify.Far) and len(procs.running()) == n + 1
    ball.tools.change(distance=.01)
    spin(.2)
    press(ball, "Cancel")                                                  # while the helper is at work
    settle(win, ball)
    assert len(procs.running()) == n


def test_auto_shows_a_closed_mesh_first(win, ball):                        # noqa: F811
    ball.do("Cut", lambda x: x.edited(F=x.F[12:], face_stack=None, face_dir=None))
    press(ball, "Auto")
    settle(win, ball)
    r = ball.tools.result
    assert r.closed and r.holes and "watertight" in ball.tools.words() and not ball.m.mesh().is_watertight
    press(ball, "Use this")
    assert ball.m.mesh().is_watertight and len(ball.m.F) == r.after


def test_merge_similar_facets_of_the_chosen_faces(win, ball):              # noqa: F811
    ball.set_mode("Face")
    up = np.nonzero(ball.m.V[ball.m.F].mean(1)[:, 2] > .1)[0]
    ball.faces = set(up.tolist())
    ball.selection_changed()
    spin(.1)
    press(ball, "Merge similar facets…")
    settle(win, ball)
    assert ball.tools.job.partial and ball.tools.result.after < len(ball.m.F)
    press(ball, "Use this")
    assert ball.m.mesh().is_watertight
    assert (ball.m.V[ball.m.F][:, :, 2].max(1) < 0).sum() > 8000            # the rest is as fine as it was


def test_front_and_size(win, box):                                         # noqa: F811
    assert "l_front" in box.view.actors
    press(box, "Left", import_panel(box))
    assert np.allclose(np.ptp(box.m.V, axis=0), [.3, .4, .2])
    field(box.import_panel, "Length").setValue(13000)
    spin(.2)
    assert np.allclose(np.ptp(box.m.V, axis=0), [13, 13 * 4 / 3, 13 * 2 / 3])
    win.undo()
    win.undo()
    assert np.allclose(np.ptp(box.m.V, axis=0), [.4, .3, .2])


def test_mirror_plane_names_its_sides(box):
    for n, names in (((0.0, 1.0, 0.0, 0.0), ("Left", "Right")), ((1.0, 0.0, 0.0, 0.0), ("Front half", "Back half"))):
        box.do("Symmetry", lambda x: replace(x, mirror=n))
        a = [box.view.actors[f"l_side{i}_t"] for i in (0, 1)]
        assert tuple(x.GetInput() for x in a) == names
        k = int(np.argmax(n[:3]))
        assert a[0].GetPosition()[k] > a[1].GetPosition()[k]


def test_sketch_then_mark(win, ball):                                      # noqa: F811
    c = middle(ball)
    press(ball, "Circle")
    QTest.mouseClick(ball.view, L, pos=c)
    QTest.mouseClick(ball.view, L, pos=c + QPoint(40, 0))
    press(ball, "Finish")
    assert ball.mode == "Face" and ball.faces and ball.op.sketch is None and ball.m.mesh().is_watertight
    chosen = set(ball.faces)
    choose(field(ball.shape_panel, "These faces are", Choice), "Intake")
    spin(.2)
    assert ball.m.stacks[-1].part == "Intake" and set(np.nonzero(ball.m.face_stack == len(ball.m.stacks) - 1)[0]) == chosen
    assert "green" in ball.view.corner["bl"].GetInput()


def test_draw_freely_on_the_surface(ball):
    press(ball, "Polygon")
    c, n = middle(ball), len(ball.m.F)
    pull(ball.view, L, ring(c, 50))
    assert len(ball.op.sketch) >= 8
    press(ball, "Finish")
    assert len(ball.m.F) > n and ball.faces and ball.m.mesh().is_watertight
    press(ball, "Polygon")
    QTest.mouseClick(ball.view, L, pos=c)
    press(ball, "Finish")                                                  # too few points: nothing changes
    assert ball.op.sketch is None


def test_sketch_points_undo_one_by_one_and_can_be_dragged(win, ball):         # noqa: F811
    s, c, n = ball.op, middle(ball), len(ball.m.F)
    press(ball, "Polygon")
    at = [c + QPoint(*q) for q in ((-40, 30), (40, 30), (0, -40))]
    for p in at:
        QTest.mouseClick(ball.view, L, pos=p)
    assert len(s.sketch) == 3
    old = [np.array(q) for q in s.sketch]
    pull(ball.view, L, [at[2] + QPoint(0, -2 * i) for i in range(8)])       # on a point: moves it
    assert len(s.sketch) == 3 and not np.allclose(s.sketch[2], old[2]) and np.allclose(s.sketch[:2], old[:2])
    pull(ball.view, L, [c + QPoint(-60 + i, -10 + 3 * i) for i in range(0, 14)])   # elsewhere: adds, and replaces nothing
    assert len(s.sketch) > 3 and np.allclose(s.sketch[:2], old[:2])
    win.undo()
    assert len(s.sketch) == 3
    win.undo()
    assert np.allclose(s.sketch, old)
    win.undo()
    assert len(s.sketch) == 2
    win.redo()
    assert len(s.sketch) == 3
    press(ball, "Finish")
    assert s.sketch is None and len(ball.m.F) > n
    win.undo()                                                              # the cut goes, the sketch is open again
    spin(.1)
    assert len(ball.m.F) == n and len(s.sketch) == 3
    win.redo()
    assert s.sketch is None and len(ball.m.F) > n


def test_marked_intake_and_exhaust_stay_openings_without_thrust(win, box):  # noqa: F811
    """Engine operation and thrust are out of scope: marked faces are openings, and the Wind Tunnel shows no thrust panel."""
    from rcsrange import openings
    _, n, _ = face_geometry(box.m.V, box.m.F)
    box.do("Mark", lambda x: G.mark(G.mark(x, np.nonzero(n[:, 0] > .9)[0], "Intake"), np.nonzero(n[:, 0] < -.9)[0], "Exhaust"))
    assert sorted(f["kind"] for f in openings.marked(win.p.models[0])) == ["Exhaust", "Intake"]
    win.show_tab(2)
    spin(.2)
    texts = " ".join(x.text() for x in win.wind_tab.panel.findChildren(QLabel))
    assert "engine" not in texts and "Thrust" not in texts


def test_hover_shows_what_a_click_would_take(ball):
    v, c = ball.view, middle(ball)

    def hover(p):
        none = Qt.MouseButton.NoButton
        QApplication.sendEvent(v, QMouseEvent(QEvent.Type.MouseMove, QPointF(p), QPointF(p), none, none, Qt.KeyboardModifier.NoModifier))
    ball.set_mode("Node")
    hover(c)
    assert "h_node" in v.actors
    ball.set_mode("Face")
    hover(c + QPoint(5, 5))
    assert "h_face" in v.actors and "h_node" not in v.actors


def test_solids_have_no_facets_to_merge(win):                              # noqa: F811
    tab = open_model(win, new_shape(1, "Box"))
    assert not [b for b in tab.shape_panel.findChildren(QPushButton) if b.text() == "Auto"]


def test_large_files_are_read_in_the_background(win, ball, tmp_path):      # noqa: F811
    t = trimesh.creation.icosphere(7, 500)
    t.export(tmp_path / "big.stl")
    from PySide6.QtWidgets import QInputDialog
    old, QInputDialog.getItem = QInputDialog.getItem, staticmethod(lambda *a, **k: ("mm", True))
    try:
        ball.import_file(str(tmp_path / "big.stl"))
    finally:
        QInputDialog.getItem = old
    assert win.job is not None
    wait(win)
    spin(.2)
    assert ball.m.name == "big" and len(ball.m.F) == len(t.faces) and np.allclose(np.ptp(ball.m.V, axis=0), 1, atol=1e-3)
