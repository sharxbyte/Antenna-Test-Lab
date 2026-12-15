"""The Model tab's newer tools: single edges, even meshes, cross-section, design search and material values."""

from dataclasses import replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QPushButton

from rcsrange import openings as O
from rcsrange.model import new_shape
from rcsrange.project import Project
from rcsrange.ui.widgets import Choice, Number
from tests.test_ui import app, drag, pixel, spin, wait, win  # noqa: F401
from tests.test_ui_edges import pattern
from tests.test_ui_range import choose, field, has


@pytest.fixture
def tab(win):                                                              # noqa: F811
    p = Project()
    p.models.append(new_shape(p.new_id(), "Box", length=.4, width=.3, height=.2))
    win.replace_project(p)
    win.show_tab(1)
    spin()
    return win.model_tab


def press(panel, text):
    next(b for b in panel.findChildren(QPushButton) if b.text() == text).click()
    spin(.1)


@pytest.fixture
def coat(tab):
    tab.tabs.set(1)
    tab.add_layer(tile=.01)
    tab.add_layer()
    spin(.1)
    return tab


def test_tile_controls(coat):
    coat.layer_i, coat.detail = 0, 1
    coat.build()
    P = coat.layer_panel
    pattern(P, "Formula")
    spin(.1)
    t = field(P, "Height", QLineEdit)
    t.setText("import os")
    t.editingFinished.emit()
    assert coat.win.msg.text() and "import" not in coat.s.layers[0].formula
    t.setText("x*(1-x)")
    t.editingFinished.emit()
    spin(.1)
    assert coat.s.layers[0].formula == "x*(1-x)"
    from rcsrange.ui.widgets import Number
    field(P, "Shift", Number)[0].setValue(25)
    spin(.1)
    assert coat.s.layers[0].offset == (.25, 0.0)
    field(P, "Pattern length").setValue(5)
    spin(.1)
    assert coat.s.tile / coat.s.layers[0].repeats == pytest.approx(.005)
    choose(field(P, "Method", Choice), "local")
    assert coat.s.method == "local"
    pattern(P, "Rough")
    spin(.1)
    field(P, "Correlation length").setValue(7)
    spin(.1)
    assert coat.s.layers[0].corr == pytest.approx(.007) and not has(P, "Repeats per tile")
    coat.layer_i, coat.detail = 1, 0
    coat.build()
    assert coat.s.layers[1].flat                                # a new layer starts level
    from PySide6.QtWidgets import QCheckBox
    next(c for c in P.findChildren(QCheckBox) if c.text() == "Follow the texture below").setChecked(True)
    spin(.1)
    assert not coat.s.layers[1].flat
    choose(field(P, "Measured", Choice), True)
    assert coat.s.layers[1].even


def click(tab, P, mode):
    tab.set_mode(mode)
    spin(.05)
    tab.on_click(pixel(tab.view, P).toPointF(), Qt.KeyboardModifier.NoModifier)
    spin(.1)


def test_box_selection_stays_on_model_when_camera_moves(tab, monkeypatch):
    tab.set_mode("Face")
    monkeypatch.setattr(tab, "within", lambda loop: {0})
    tab.sel.start(Qt.KeyboardModifier.NoModifier)
    tab.view.box = dict(at=[0, 0, 20, 20], loop=[(0, 0), (1, 0), (1, 1), (0, 1)], free=None)
    tab.sel.boxed(tab.view.outline(), True)
    assert tab.faces == {0} and tab.view.box is not None
    tab.view.moved.emit()
    assert tab.faces == {0} and tab.view.box is None and tab.sel.before is None


def test_import_symmetry_and_manipulation_have_separate_tabs(tab):
    assert [b.text() for b in tab.tabs.buttons] == ["Manipulate", "Layers", "Symmetry", "Import"]
    assert not any(b.text().startswith("Import") for b in tab.shape_panel.findChildren(QPushButton))
    tab.tabs.set(2)
    spin(.1)
    both = lambda panel: any(c.text().startswith("Symmetrical: edit both sides together") for c in panel.findChildren(QCheckBox))
    assert both(tab.symmetry_panel) and not any(b.text().startswith("Import") for b in tab.symmetry_panel.findChildren(QPushButton))
    tab.tabs.set(3)
    spin(.1)
    assert any(b.text().startswith("Import") for b in tab.import_panel.findChildren(QPushButton)) and both(tab.import_panel)
    tab.tabs.set(0)
    tab.set_mode("Face")
    tab.choose({0})
    spin(.1)
    assert any(b.text() == "Merge faces" for b in tab.shape_panel.findChildren(QPushButton))


def test_control_surfaces_are_not_available_as_a_new_face_mark(tab):
    tab.set_mode("Face")
    tab.choose({0})
    menu = tab.sel.menu()
    kinds = next(a.menu() for a in menu.actions() if a.text() == "These faces are")
    names = [a.text() for a in kinds.actions()]
    assert "Intake" in names and "Exhaust" in names and "Control surface" not in names


def test_dividing_seam_uses_a_freehand_line_and_can_be_cancelled(tab):
    tab.do("Symmetry", lambda x: replace(x, mirror=None))       # a seam is refused while symmetry is on
    tab.set_mode("Face")
    tab.choose({0, 1})
    spin(.1)
    assert any(b.text() == "Draw dividing seam" for b in tab.shape_panel.findChildren(QPushButton))
    tab.start_seam()
    assert tab.seam_pending is not None and tab.view.left_drag() == "line" and tab.seam_pending[3] is None
    tab.escape()
    assert tab.seam_pending is None
    tab.choose({0, 1})
    spin(.1)
    next(c for c in tab.shape_panel.findChildren(QCheckBox) if c.text() == "Round the seam").click()
    spin(.1)
    assert tab.seam_round and field(tab.shape_panel, "Blend width") is not None
    tab.start_seam()
    assert tab.seam_pending[3] == pytest.approx(.05 * tab.m.size())
    tab.escape()


def test_openings_are_added_edited_and_drawn_on_the_model(tab):
    tab.set_mode("Face")
    tab.on_click(pixel(tab.view, [.2, 0, 0]).toPointF() if tab.face_at(pixel(tab.view, [.2, 0, 0]).toPointF()) is not None else None, Qt.KeyboardModifier.NoModifier)
    spin(.1)
    P = tab.shape_panel
    press(P, "Add")
    m = tab.m
    assert [f["name"] for f in m.features] == ["Window"] and m.cad and (m.opens >= 0).any() and tab.op.sel == 0
    area = O.open_area(m.features[0])
    field(P, "Width, height")[0].setValue(80)
    spin(.1)
    assert tab.m.features[0]["wide"] == pytest.approx(.08) and O.open_area(tab.m.features[0]) != area
    choose(field(P, "Outline", Choice), "Polygon")
    press(P, "Draw on the model")
    x = tab.m.features[0]["at"][0]
    for y, z in ((-.05, -.05), (.05, -.05), (0.0, .05)):
        tab.on_click(pixel(tab.view, [x, y, z]).toPointF(), Qt.KeyboardModifier.NoModifier)
    press(P, "Finish outline")
    assert len(tab.m.features[0]["points"]) == 3 and O.open_area(tab.m.features[0]) == pytest.approx(.005, rel=.05)
    # editing the body keeps the opening
    n = P.findChildren(QPushButton)
    next(b for b in n if b.text() == "Scale").parent().findChildren(Number)[0].setValue(200)
    press(P, "Scale")
    assert O.open_area(tab.m.features[0]) == pytest.approx(.02, rel=.05) and tab.m.cad
    press(P, "Remove")
    assert not tab.m.features and tab.m.mesh().is_watertight
    tab.win.undo()
    assert len(tab.m.features) == 1


def test_intake_settings_show_only_what_applies(tab):
    tab.set_mode("Face")
    tab.put(O.set_openings(tab.m, [O.new_feature("Intake", (.2, 0, 0), (1, 0, 0), wide=.08, high=.08, depth=.1)]))
    tab.op.sel = 0
    tab.refresh()
    P = tab.shape_panel
    says = lambda Q, t: any(t in w.text() for w in Q.findChildren(QLabel))
    assert has(P, "Duct depth") and not has(P, "Spacing") and not has(P, "Behind it") and says(P, "reflects strongly")
    next(c for c in P.findChildren(QCheckBox) if c.text() == "Covered with a grid").click()
    spin(.1)
    assert has(P, "Spacing") and not has(P, "At the front") and says(P, "Radar passes through above") and not says(P, "reflects strongly")
    choose(field(P, "Bars", Choice), True)
    assert has(P, "At the front") and tab.m.stacks[tab.m.features[0]["stacks"]["grid"]].grid.front_ohm == 1000
    # the engine face and the grid are set here, not in the Layers tab
    tab.tabs.set(1)
    tab.stack_i = tab.m.features[0]["stacks"]["grid"]
    tab.build()
    assert says(tab.layer_panel, "comes from the settings of its opening")


def test_a_part_put_inside_keeps_its_own_layers(tab, win):                 # noqa: F811
    motor = new_shape(win.p.new_id(), "Box", length=.1, width=.08, height=.05)
    win.p.models.append(motor)
    first = win.p.models[0].id
    tab.refresh()
    spin(.1)
    press(tab.shape_panel, "Put inside")
    m = win.p.model(first)
    assert len(m.stacks) == 2 and len(m.F) == 24 and m.cad is None and m.face_stack.max() == 1
    tab.tabs.set(1)
    spin(.1)
    tab.stack_i = 1
    tab.build()
    assert "inside a closed shell" in " ".join(x.text() for x in tab.layer_panel.findChildren(QLabel))
    win.undo()                                                             # done in Manipulate, so not undone from Layers
    assert win.p.model(first).cad is None
    tab.tabs.set(0)
    win.undo()
    assert win.p.model(first).cad is not None and len(win.p.model(first).stacks) == 1


def test_cardboard_shell_has_nothing_behind_it(tab, win, monkeypatch):     # noqa: F811
    from PySide6.QtWidgets import QInputDialog
    from rcsrange.materials import AIR
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: (next(x for x in a[3] if "see-through" in x), True))
    tab.new_stack()
    assert tab.s.base == AIR and tab.s.layers[0].material == "Cardboard, corrugated"
