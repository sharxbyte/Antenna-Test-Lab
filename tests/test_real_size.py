"""Real size of a printed model (user, 2026-12-14): the Reclaimer's file is 158 mm long, the ship 158 m. A model under a
metre long is asked for its real size on import; it is enlarged to it, and remembers its print scale."""
import numpy as np
import pytest
import trimesh
from PySide6.QtWidgets import QInputDialog, QLabel, QMessageBox

from rcsrange import model as M
from rcsrange.project import Project
from tests.test_ui import app, spin, win  # noqa: F401


def test_what_may_be_typed():
    assert M.real_scale("160", .16) == pytest.approx(1000)
    assert M.real_scale("160 m", .16) == pytest.approx(1000)
    assert M.real_scale("9,000 mm", .009) == pytest.approx(1000)
    assert M.real_scale("45 ft", .3048) == pytest.approx(45)
    assert M.real_scale("1:72", .2) == 72
    assert M.real_scale(" 1/1000 ", .2) == 1000
    for bad in ("", "big", "-3 m", "1:0", "3 parsecs"):
        with pytest.raises(ValueError):
            M.real_scale(bad, .2)


def test_scale_is_kept_through_resizing_and_saving(tmp_path):
    b = trimesh.creation.box((.158, .1, .05))
    m = M.Model(1, "Reclaimer", b.vertices, b.faces)
    assert M.scale_words(m) == ""
    big = M.scaled(M.scaled(m, 500), 2)
    assert big.printed == pytest.approx(1000) and M.scale_words(big) == "printed at 1:1,000"
    assert M.scale_words(M.scaled(m, .5)) == "file drawn at 2:1"
    p = Project(models=[big])
    p.save(tmp_path / "p.rcsproj")
    assert Project.load(tmp_path / "p.rcsproj").models[0].printed == pytest.approx(1000)


def test_an_import_under_a_metre_asks_for_its_real_size(win, tmp_path, monkeypatch):  # noqa: F811
    b = trimesh.creation.box((.158, .1, .05))
    b.export(tmp_path / "ship.stl")
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("m", True))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes if a[1] == "Real size" else QMessageBox.StandardButton.Ok)
    typed = iter(["huge", "158 m"])                                     # a wrong answer is asked again
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (next(typed), True))
    win.model_tab.import_file(str(tmp_path / "ship.stl"))
    spin()
    m = win.model_tab.m
    assert np.ptp(m.V, axis=0).max() == pytest.approx(158)
    assert m.printed == pytest.approx(1000)
    win.model_tab.refresh()
    spin()
    assert any("printed at 1:1,000" in x.text() for x in win.model_tab.findChildren(QLabel))


def test_a_model_kept_at_its_file_size_is_not_changed(win, tmp_path, monkeypatch):  # noqa: F811
    b = trimesh.creation.box((.158, .1, .05))
    b.export(tmp_path / "toy.stl")
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("m", True))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    win.model_tab.import_file(str(tmp_path / "toy.stl"))
    spin()
    assert np.ptp(win.model_tab.m.V, axis=0).max() == pytest.approx(.158) and win.model_tab.m.printed is None
