"""Faces left out of the wind, the radar or both (parts.leave_out), and the window's way to do it."""
from dataclasses import replace

import numpy as np
import pytest
import trimesh

from rcsrange import ducts, parts as G
from rcsrange.model import Model
from rcsrange.project import Project
from tests.test_ui import app, spin, win  # noqa: F401


def mesh(*boxes):
    m = trimesh.util.concatenate([trimesh.creation.box(extents=e, transform=trimesh.transformations.translation_matrix(c)) for e, c in boxes])
    return Model(1, "craft", np.asarray(m.vertices, float), np.asarray(m.faces, int))


def legged():
    """A box with a leg grown out of its underside, as one closed skin."""
    m = trimesh.boolean.union([trimesh.creation.box(extents=(4, 2, 1)),
                               trimesh.creation.box(extents=(.4, .4, 2), transform=trimesh.transformations.translation_matrix((0, 0, -1)))], engine="manifold")
    m = Model(1, "craft", np.asarray(m.vertices, float), np.asarray(m.faces, int))
    return m, np.nonzero(m.V[m.F][:, :, 2].min(1) < -1)[0]


def test_each_side_loses_only_what_is_left_out_of_it():
    m, leg = legged()
    for what, wind, radar in (("wind", True, False), ("radar", False, True), ("both", True, True)):
        x = G.leave_out(m, leg, what)
        p = Project(models=[x])
        for V, F, gone in ((*ducts.outside(x)[:2], wind), (p.flown(1).V, p.flown(1).F, radar)):
            t = trimesh.Trimesh(V, F)
            assert t.is_watertight
            assert t.volume == pytest.approx(8.0 if gone else 8 + .16 * 1.5, rel=1e-6)
        assert len(x.F) == len(m.F)                    # the model itself keeps them
        assert (p.fingerprint() != Project(models=[m]).fingerprint()) == radar
    back = G.leave_out(x, leg, None)
    assert not back.marks and G.without(back, "radar") is back


def test_loose_part_and_crooked_hole():
    m = mesh(((4, 2, 1), (0, 0, 0)), ((.2, 3, .2), (3, 0, 0)))
    prop = np.nonzero(m.V[m.F][:, :, 0].min(1) > 2.5)[0]
    assert len(G.without(G.leave_out(m, prop, "radar"), "radar").F) == 12
    ball = trimesh.creation.icosphere(subdivisions=3)
    m = Model(1, "ball", np.asarray(ball.vertices, float), np.asarray(ball.faces, int))
    band = np.nonzero(np.abs(m.V[m.F].mean(1)[:, 0]) < .3)[0]     # its two rims cancel out, so no one flat cap fits
    x = G.without(G.leave_out(m, band, "radar"), "radar")
    assert x.mesh().is_watertight
    with pytest.raises(ValueError, match="whole model"):
        G.leave_out(m, np.arange(len(m.F)), "both")


def test_in_the_window(win, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QInputDialog
    m, leg = legged()
    tab = win.model_tab
    tab.add_model(replace(m, id=win.p.new_id(), mirror=(0.0, 1.0, 0.0, 0.0)), "Add")
    win.show_tab(1)
    tab.tabs.set(0)
    tab.choose(set(map(int, leg)))
    spin(.05)
    tab.op.leave[2].click()
    spin(.1)
    assert G.left_out(tab.m, "wind")[leg].all() and G.left_out(tab.m, "radar")[leg].all()
    for i in (2, 3, 4):
        win.show_tab(i)
        spin(.1)
    assert len(win.radar_tab.selected_model().F) < len(tab.m.F)
    assert win.write(tmp_path / "a.rcsproj")
    win.open(tmp_path / "a.rcsproj")
    assert G.left_out(tab.m, "wind").sum() == len(leg)

    # a sketch: asks what it is, and its group has both sides
    win.show_tab(1)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("Window", True))
    tab.op.ask("Rectangle")
    spin(.05)
    assert tab.op.what == "Window"
    up = np.array([0.0, 0, 1])
    tab.op.sketch, tab.op.normals = [np.array([.5, .3, .5]), np.array([1.0, .7, .5])], [up, up]
    tab.op.finish()
    spin(.1)
    g = G.members(tab.m, len(tab.m.groups) - 1)
    y = tab.m.V[tab.m.F[g]].mean(1)[:, 1]
    assert tab.m.groups[-1]["name"] == "Window" and (y > 0).any() and (y < 0).any()
    assert set(np.nonzero(g)[0]) == tab.faces and (G.part_of(tab.m)[g] == "Window").all()
