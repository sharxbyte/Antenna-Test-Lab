"""Fast flight in the window: finish, body skin and bond, failures on the path, and friction in the Wind Tunnel."""
from dataclasses import replace

from PySide6.QtWidgets import QLabel

from rcsrange import hot
from rcsrange.materials import library
from rcsrange.project import Project
from rcsrange.stack import Layer, Stack
from rcsrange.ui.dialogs import MaterialDialog
from rcsrange.ui.widgets import Choice
from tests.test_hot import INCONEL, box
from tests.test_ui import app, spin, wait, win  # noqa: F401
from tests.test_ui_range import choose, field, has


def words(w):
    spin(.05)
    return " | ".join(x.text() for x in w.findChildren(QLabel) if x.isVisibleTo(w))


def scene(win, stack, skin=None, speed=900.0):  # noqa: F811
    p = Project()
    m = replace(box(stack, skin), id=p.new_id())
    if skin is None:
        m = replace(m, air=None)
    p.models.append(m)
    o = p.add_item("object", model=m.id)
    o.pos, o.path = [-20000.0, 5000.0, 8000.0], dict(kind="constant", speed=speed, course=90.0, climb=0.0, points=[])
    p.add_item("radar")
    p.sim = dict(duration=60.0, samples=8)
    win.replace_project(p)
    return o


def test_layers_tab_says_what_a_stack_bears(win):  # noqa: F811
    scene(win, Stack("Coat", layers=[Layer("PTFE", 2e-3)], tile=.01))
    win.show_tab(1)
    t = win.model_tab
    t.tabs.set(1)
    spin(.1)
    panel = t.layer_panel
    assert "(default)" in field(panel, "Body's skin", Choice).currentText() and has(panel, "Thickness of the skin")   # aluminium alloy
    choose(field(panel, "Body's skin", Choice), INCONEL)
    assert t.m.air["skin"] == INCONEL and has(panel, "Thickness of the skin") and "Holds up to Mach" in words(panel)
    epoxy, silicone = (g.name for g in hot.glues())
    said = words(panel).split("With each glue:")[1]
    assert epoxy in said and silicone in said and not has(panel, "Energy to peel a layer")
    choose(field(panel, "Surface finish", Choice), "Sprayed paint")
    assert t.s.rough == hot.finishes()["Sprayed paint"]
    choose(field(panel, "Surface finish", Choice), "own")
    field(panel, "Size of the grains").setValue(12.0)
    spin(.1)
    assert abs(t.s.rough - 12e-6) < 1e-9
    choose(field(panel, "Glue", Choice), silicone)
    assert t.s.glue == silicone and "With each glue" in words(panel)
    choose(field(panel, "Glue", Choice), "own")
    assert t.s.glue is None and t.s.bond == 12000                # starts from the glue that was chosen
    field(panel, "Energy to peel a layer").setValue(50.0)
    spin(.1)
    assert t.s.bond == 50.0 and "With each glue" not in words(panel)
    for _ in range(10):
        if t.s.rough is None and t.s.bond is None:
            break
        win.undo()
    assert t.s.rough is None and t.s.bond is None


def test_range_marks_where_a_layer_fails(win):  # noqa: F811
    o = scene(win, Stack("Coat", layers=[Layer("PTFE", 2e-3)]), INCONEL)
    win.show_tab(0)
    r = win.range_tab
    r.tabs.set(1)
    r.select(o.id)
    spin(.1)
    r.draw_items()
    assert f"path{o.id}hot" in r.view.actors and f"path{o.id}fail0" in r.view.actors
    said = words(r)
    assert "s of flight" in said and "°C" in said and "Mach" in said and "Heat in fast flight" in said
    r.tabs.set(2)
    r.run()
    wait(win)
    r.set_time(60.0)
    assert "Hottest skin" in r.readout.text() and "Failed:" in r.readout.text()
    win.p.calc["heat"] = False
    r.draw_items()
    assert f"path{o.id}hot" not in r.view.actors


def test_slow_objects_get_no_heat_notes(win):  # noqa: F811
    o = scene(win, Stack("Coat", layers=[Layer("PTFE", 2e-3)]), speed=60.0)
    assert win.range_tab.heat_check(o) == ([], [])


def test_wind_tunnel_shows_friction(win):  # noqa: F811
    scene(win, Stack("Coat", layers=[Layer("PTFE", 2e-3)]), INCONEL)
    win.show_tab(2)
    w = win.wind_tab
    w.opt.update(mach=.3, detail="Quick")
    w.build()
    w.go.click()
    wait(win)
    assert "Friction of the surface" in words(w.out) and "stays solid" in words(w.out)
    key = w.wind_key()
    m = win.p.models[0]
    win.p.models[0] = replace(m, stacks=[replace(m.stacks[0], rough=1e-4)])
    assert w.wind_key() != key


def test_new_material_keeps_its_temperature_table(app):  # noqa: F811
    old = library()[INCONEL]
    d = MaterialDialog(None, old, 1e10)
    d.name.setText("Mine")
    d.h["limit"].setValue(700)
    x = d.material()
    assert x.hot("limit") == 700 and x.thermal["modulus"] == old.thermal["modulus"] and x.hot("expansion", 600) == old.hot("expansion", 600)
    d.h["modulus"].setValue(150)
    assert d.material().hot("modulus", 600) == 150 and d.material().hot("strength", 600) == old.hot("strength", 600)
