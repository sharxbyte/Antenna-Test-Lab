"""Less common paths through the window: dialogs, bad files and awkward undo."""
import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog

from rcsrange.materials import PEC
from rcsrange.stack import preset_stacks
from tests.test_ui import app, spin, wait, win  # noqa: F401


@pytest.fixture
def layers(win):  # noqa: F811
    win.show_tab(1)
    m = win.model_tab
    m.tabs.set(1)
    m.add_layer(tile=.012)
    spin(.05)
    return m


def pattern(panel, text):
    from PySide6.QtWidgets import QToolButton
    next(b for b in panel.findChildren(QToolButton) if b.text() == text).click()


def test_bad_files_give_a_message(win, tmp_path, monkeypatch):  # noqa: F811
    for n in ("a.rcsproj", "a.stl", "a.3mf", "a.tif", "a.hgt", "a.asc", "a.png", "a.csv"):
        (tmp_path / n).write_bytes(b"this is not a real file")
    win.open(tmp_path / "a.rcsproj")
    assert win.msg.text() and win.p.items
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("m", True))
    n = len(win.p.models)
    for f in ("a.stl", "a.3mf"):
        win.message("")
        win.model_tab.import_file(str(tmp_path / f))
        assert win.msg.text() and len(win.p.models) == n
    for f in ("a.tif", "a.hgt", "a.asc", "a.png"):
        win.message("")
        monkeypatch.setattr(QDialog, "exec", lambda self: 1)
        win.range_tab.load_map(str(tmp_path / f))
        assert win.msg.text() and win.p.site.map is None, f


def test_every_stack_preset_and_kind(layers, win, monkeypatch):  # noqa: F811
    for t in preset_stacks():
        monkeypatch.setattr(QInputDialog, "getItem", lambda *a, t=t, **k: (t, True))
        layers.new_stack()
        for i in range(len(layers.s.layers)):
            layers.layer_i = i
            for d in range(3):
                layers.detail = d
                layers.refresh()
                spin(.02)
    layers.layer_i, layers.detail = 0, 0
    layers.put_layer("x", True, sheet_ohm=377.0, thickness=0.0)
    spin(.05)
    layers.put_layer("x", True, sheet_ohm=None, thickness=1e-3, material=PEC)
    spin(.05)
    while layers.s.layers:
        layers.layer_i = 0
        layers.drop_layer()
    assert layers.layer_i is None


def test_image_pattern_sculpt_and_directions(layers, win, tmp_path, monkeypatch):  # noqa: F811
    from rcsrange.ui.widgets import TileCanvas
    im = QImage(32, 20, QImage.Format.Format_Grayscale8)
    im.fill(0)
    for x in range(16):
        for y in range(20):
            im.setPixel(x, y, 255)
    f = tmp_path / "h.png"
    assert im.save(str(f))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(f), ""))
    layers.layer_i, layers.detail = 0, 1
    layers.refresh()
    pattern(layers.layer_panel, "Image…")
    spin()
    assert layers.s.layers[0].pattern == "image" and layers.s.textured()
    t = layers.layer_panel.findChildren(TileCanvas)[-1]
    sculpt = np.full((48, 48), 1e-4)
    t.sculpted.emit(sculpt)
    on_model = lambda: next(iter(l.sculpt for l in layers.m.stacks[layers.stack_i].layers), None)
    assert on_model() is None                                   # waits for Apply
    assert np.array_equal(layers.preview_stack().layers[0].sculpt, sculpt)
    assert layers.has_pending_tile_sculpt() and layers.apply_tile_sculpt()
    assert np.array_equal(on_model(), sculpt)
    layers.stage_tile_sculpt(np.full((48, 48), 2e-4))
    layers.discard_tile_sculpt()
    assert not layers.has_pending_tile_sculpt() and np.array_equal(on_model(), sculpt)
    saved = np.full((48, 48), 3e-4)
    layers.stage_tile_sculpt(saved)
    assert win.write(tmp_path / "tile-preview.rcsproj")
    assert np.array_equal(layers.s.layers[0].sculpt, saved)
    layers.align()
    wait(win, 300)
    assert not win.msg.text().startswith(("Type", "Value", "Key"))


def test_exports(win, tmp_path, monkeypatch):  # noqa: F811
    win.show_tab(3)
    win.report_tab.run()
    wait(win, 300)
    win.report_tab.keep()
    win.report_tab.opt["round"] = True
    win.report_tab.show_result()
    spin(.05)
    for k in ("html", "csv"):
        f = tmp_path / f"r.{k}"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, f=f, **kw: (str(f), ""))
        win.report_tab.export(k)
        assert f.stat().st_size > 500
    f = tmp_path / "m.stl"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(f), ""))
    win.model_tab.refresh()
    win.export_model()
    assert f.exists()
    win.report_tab.drop()


def test_menus_open(win):  # noqa: F811
    from PySide6.QtWidgets import QMenu
    for fill in (win.fill_file, win.fill_edit, win.fill_view, win.fill_options):
        m = QMenu()
        fill(m)
        assert m.actions()


def test_tab_order_toggles_and_options(win):  # noqa: F811
    from rcsrange.ui import keys, theme
    names = [win.tabs.layout().itemAt(i).widget().text() for i in range(5)]
    assert names == ["Model", "Wind Tunnel", "Small Scale Range", "Radar Profile", "Large Test Range"]
    win.shortcuts["tab3"].activated.emit()
    assert win.page() is win.radar_tab
    was = win.p.calc["bounces"]
    win.flip_calc("bounces")
    assert win.p.calc["bounces"] is not was and win.dirty and "*" in win.windowTitle()
    win.theme_b.click()
    assert theme.name() == "light" and not win.theme_b.isChecked()

    d = keys.Options(win)
    d.edits["frame"].setKeySequence("Home")
    d.accept()
    assert "Home is used for both" in d.wrong.text() and keys.key("frame") == "F"
    d.edits["frame"].setKeySequence("G")
    d.turn.setCurrentIndex(1)
    d.accept()
    assert win.shortcuts["frame"].key().toString() == "G" and keys.key("frame") == "G"
    lines = [h.line.text() for h in win.findChildren(keys.Hints)]
    assert len(lines) == 6 and all("Revolve: middle" in x and "Pan: right drag" in x for x in lines)
    d.original()
    d.accept()
    assert keys.key("frame") == "F" and keys.mouse == keys.MOUSE


def test_save_goes_to_rcs_projects(win, tmp_path, monkeypatch):  # noqa: F811
    """A project never saved goes to Documents\\RCS Projects without a dialog and never replaces another project;
    Save as opens the dialog there."""
    import os
    from pathlib import Path
    monkeypatch.setitem(os.environ, "RCSRANGE_DOCUMENTS", str(tmp_path / "docs"))
    folder = tmp_path / "docs" / "RCS Projects"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: pytest.fail("Save must not ask where"))
    win.path = None
    assert win.save()
    assert win.path == folder / "Test range.rcsproj" and win.path.exists()
    win.path = None
    assert win.save()
    assert win.path == folder / "Test range 2.rcsproj"
    seen = []

    def ask(_w, _t, start, _f):
        seen.append(start)
        return "", ""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", ask)
    win.path = None
    assert not win.save_as()
    assert Path(seen[0]).parent == folder
