"""Blunt trailing edges (models made for printing) found and tapered sharp, and the front of a winged model found from
its wing sections (the Cessna 172 came in backwards, 2026-12-14)."""
import numpy as np
import trimesh

from rcsrange import model as M
from rcsrange import section
from tests.aircraft import wing
from tests.test_ui import app, spin, win  # noqa: F401


def _blunt_wing(cut=.9):
    """A NACA 0012 wing with the last tenth of its chord cut off square, as a printed wing's trailing edge."""
    P = section.naca("0012")[:-1]
    P = P[P[:, 0] <= cut]
    return wing(np.vstack([P, P[:1]]), 3, 1)


def test_a_blunt_trailing_edge_is_found_and_tapered_closed():
    V, F = _blunt_wing()
    e = M.blunt_edges(V, F)
    assert len(e) == 1 and abs(e[0]["length"] - 6) < .1
    assert abs(e[0]["thickness"] - .0306) < .005                     # NACA 0012 at 90% chord: 2.9% of the chord thick
    V2, F2, n, notes = M.sharpen_edges(V, F)
    t = trimesh.Trimesh(V2, F2, process=False)
    assert n == 1 and t.is_watertight
    assert not M.blunt_edges(V2, F2)                                  # no base left
    tail = V2[V2[:, 0] < -.89]                                        # the trailing edge's own nodes meet on one line
    assert np.ptp(tail[:, 2]) < 1e-6
    keep = V2[:, 0] > -.6                                             # the front 60% of the chord does not move
    assert np.allclose(np.sort(V2[keep], axis=0), np.sort(V[V[:, 0] > -.6], axis=0))


def test_only_edges_with_a_wing_ahead_are_offered():
    V, F = _blunt_wing()
    assert len(M.wing_edges(V, F)) == 1
    strut = trimesh.creation.box((.1, 3, .03))                        # blunt at the back, but a strut
    body = trimesh.creation.box((2, 3, 1))
    flat = trimesh.creation.box((1, 3, .03), trimesh.transformations.translation_matrix((-1.3, 0, 0)))
    for x, n in ((strut, 0), (body, 0), (flat, 1)):
        assert len(M.wing_edges(x.vertices, x.faces)) == n
    assert len(M.blunt_edges(strut.vertices, strut.faces)) == 1


def test_sharp_wings_are_left_alone():
    V, F = wing(section.naca("0012"), 3, 1)
    assert not M.blunt_edges(V, F)


def test_the_blunter_end_of_a_wing_section_is_the_front():
    V, F = wing(section.naca("2412"), 3, 1, taper=.5)                  # nose at +x
    assert M.wing_front(V, F, 0, 1) == 1
    assert M.wing_front(V * [-1, 1, 1], F[:, ::-1], 0, 1) == -1
    box = trimesh.creation.box((4, 2, 1.5))                          # a car-like block has no wing sections
    assert M.wing_front(box.vertices, box.faces, 0, 1) is None


def test_the_model_tab_lists_the_edges_and_sharpens_the_ticked_ones(win, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QDialog
    from rcsrange.project import Project
    V, F = _blunt_wing()
    p = Project()
    p.models.append(M.Model(p.new_id(), "wing", V, F))
    win.replace_project(p)
    win.show_tab(1)
    spin()
    tab = win.model_tab
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    tab.sharpen()
    m = tab.m
    assert len(m.F) != len(F) and not M.blunt_edges(m.V, m.F)                 # sharp now, as one undo step
    win.undo()
    assert len(tab.m.F) == len(F)
