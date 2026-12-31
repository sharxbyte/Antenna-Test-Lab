"""The user's list of 2026-12-31 (0.0.5): the three crashes driven through real key presses and drop-downs, sizes that follow
the band, half lengths, resizable columns, maps that stay, the start screen, one antenna for every tab, PDF and CAD export,
wires chosen in the picture, insulation, coils and baluns, EMT conduit, and memory that does not grow."""
import math
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFormLayout

from antennalab import coils, export, nec
from antennalab import params as P
from antennalab.antennas import Design
from antennalab.check import spin
from antennalab.project import HOME_MAP, SESSION, Project, example, fresh, load_map, save_map
from antennalab.terrain import HeightMap
from antennalab.ui.window import Window


@pytest.fixture
def win(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTENNALAB_USER", str(tmp_path / "user"))
    monkeypatch.setenv("ANTENNALAB_DOCUMENTS", str(tmp_path / "docs"))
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


def field(panel, name):
    """The box in the row of a panel whose label is `name`."""
    for f in panel.widget().findChildren(QFormLayout):
        for r in range(f.rowCount()):
            lab = f.itemAt(r, QFormLayout.ItemRole.LabelRole)
            if lab and lab.widget() and lab.widget().text() == name:
                return f.itemAt(r, QFormLayout.ItemRole.FieldRole).widget()
    raise LookupError(name)


def a_map():
    y, x = np.mgrid[0:60, 0:60]
    return HeightMap(1500 + 3 * x + 2 * y, 30.0, 30.0, -900.0, -900.0, "Test hills", "made up for the test", 39.5, -105.5)


# ---------------------------------------------------------------- the crashes, through real signals

def test_wind_mast_length_by_keyboard(win):
    """Before the fix the 6th edit crashed (access violation): the panel was rebuilt, deleting the box that was sending."""
    app, w = win
    w.tabs.set(4)
    spin(app, w)
    for k in range(12):
        box = field(w.pages[4].panel, "Free length")
        box.setFocus()
        box.selectAll()
        QTest.keyClicks(box, str(3 + k))
        QTest.keyClick(box, Qt.Key.Key_Return)
        spin(app, w)
        assert abs(w.p.wind.mast - (3 + k)) < 1e-6


def test_band_drop_down_with_a_map(win):
    app, w = win
    w.p.site.map = a_map()
    w.tabs.set(3)
    spin(app, w)
    w.tabs.set(0)
    spin(app, w)
    for name in ("Amateur: 20 m", "Amateur: 60 m", "Amateur: 40 m", "Amateur: 10 m"):
        box = field(w.pages[0].panel, "Band")
        i = next(i for i in range(box.count()) if box.itemText(i).startswith(name + " (") and box.itemData(i))
        want = box.itemData(i)
        box.setCurrentIndex(i)
        spin(app, w)
        assert w.p.design.freq == pytest.approx(want)
        w.tabs.set(3)
        spin(app, w)
        w.tabs.set(0)
        spin(app, w)


def test_lab_imported_own_wires_switched_on(win, tmp_path, monkeypatch):
    app, w = win
    f = tmp_path / "own.nec"
    f.write_text(nec.to_nec(Design.new("dipole", 146e6).to_own()), encoding="ascii")
    from PySide6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(f), ""))
    w.tabs.set(0)
    w.pages[0]._import()
    spin(app, w)
    n = len(w.p.designs) - 1
    w.tabs.set(2)
    spin(app, w)
    lab = w.pages[2]
    assert w.p.lab["sources"][0]["on"]
    from antennalab.ui.widgets import Choice
    for target in (0, n, 2, n):
        box = next(c for c in lab.panel.widget().findChildren(Choice) if c.count() == len(w.p.designs))
        box.setCurrentIndex(target)
        spin(app, w)
        assert w.p.current == target and w.p.lab["sources"][0]["design"] == target


# ---------------------------------------------------------------- sizes

def test_sizes_follow_the_band():
    d = Design.new("phased_yagi", 28.5e6)
    done = d.retune(14.25e6)
    assert {"len1", "len2", "len3", "x2", "s1"} <= set(done) and "r1" not in done
    assert P.evaluate(d.params["len1"]) == pytest.approx(2 * 205 * .0254, rel=1e-5) and d.params["r1"] == "0.375 in"
    d.model()
    d.follow = False
    assert d.retune(28.5e6) == [] and d.freq == 28.5e6
    o = Design.new("dipole", 14.2e6)
    assert o.retune(7.1e6) == [] and o.params["length"] == "0.478 * wavelength"     # wavelengths follow by themselves
    own = Design.new("phased_yagi", 28.5e6).to_own()
    own.rows.append(["Extra", "1", "0", "0", "1", "2", "0", "1 mm", "Copper", "", ""])
    own.retune(14.25e6)
    assert own.rows[-1][5] == "4" and own.rows[0][2] == "-len1 / 2"


def test_formula_helpers():
    assert P.fixed_length("205 in") == "in" and P.fixed_length("0.5 * wavelength") is None and P.fixed_length("35") is None
    assert P.scaled("8' 9\"", .5) == "4.375 ft"
    assert P.times("205 in", .5) == "102.5 in" and P.times("0.478 * wavelength", .5) == "0.239 * wavelength"
    assert P.times("len1 - gap", 2) == "2 * (len1 - gap)"


def test_half_lengths_mirror(win):
    app, w = win
    w.tabs.set(0)
    p = w.pages[0]
    p._set("halves", True, True)
    spin(app, w)
    box = field(p.panel, "Rear driver, length, one half")
    assert P.evaluate(box.text()) == pytest.approx(102.5 * .0254)
    box.setText("100")                                   # a bare number takes the box's unit
    box.editingFinished.emit()
    spin(app, w)
    assert P.evaluate(w.p.design.params["len1"]) == pytest.approx(200 * .0254, rel=1e-6)
    assert p.model.wires[0].length() == pytest.approx(200 * .0254, rel=1e-6)


def test_columns_keep_their_widths(win):
    app, w = win
    w.tabs.set(0)
    p = w.pages[0]
    p._own()
    spin(app, w)
    p.table.setColumnWidth(1, 211)
    assert "211" in str(w.settings.value("design_columns")).split(",")[1]


# ---------------------------------------------------------------- maps, sessions, the start screen

def test_map_kept_and_session(win, tmp_path):
    app, w = win
    from antennalab.const import user_dir
    w.p.site.map = a_map()
    save_map(w.p.site, tmp_path / "m.antmap")
    s = Project().site
    load_map(s, tmp_path / "m.antmap")
    assert s.map.z.shape == (60, 60) and s.map.lat == 39.5 and s.map.name == "Test hills"
    w.tabs.set(3)
    spin(app, w)
    w.pages[3]._keep_map()
    p, note = fresh()
    assert not note and p.site.map is not None and (user_dir() / HOME_MAP).exists()
    w.pages[3]._forget_map()
    assert fresh()[0].site.map is None
    w.quiet = False
    w.remember()                                         # a project never saved: a copy with its map in the user's folder
    w.quiet = True
    f = Path(w.settings.value("last_project"))
    assert f.name == SESSION and w.p.path is None and Project.load(f).site.map is not None
    named = tmp_path / "named.antproj"
    w.p.save(named)
    w.quiet = False
    w.remember()
    w.quiet = True
    assert w.settings.value("last_project") == str(named)


def test_start_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTENNALAB_USER", str(tmp_path / "user"))
    QApplication.instance() or QApplication([])
    from antennalab.ui.start import Start, last_session
    st = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    assert last_session(st) is None
    s = Start(st)
    s._demo()
    assert len(s.project.designs) == 3
    s = Start(st)
    s.style.setCurrentIndex(next(i for i in range(s.style.count()) if s.style.itemData(i) == "own"))
    s._make()
    assert s.project.design.kind == "own" and not s.project.design.rows
    p = example()
    p.save(tmp_path / "a.antproj")
    st.setValue("last_project", str(tmp_path / "a.antproj"))
    assert last_session(st)[1].endswith(": a")
    s = Start(st)
    s._open(str(tmp_path / "a.antproj"))
    assert s.project.path == str(tmp_path / "a.antproj")


def test_empty_own_antenna_opens(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTENNALAB_USER", str(tmp_path / "user"))
    app = QApplication.instance() or QApplication([])
    faults = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: faults.append(a[1]))
    w = Window(fresh(Design("Own wires", "own", 14.2e6))[0], QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat))
    w.quiet = True
    w.show()
    for i in range(len(w.pages)):
        w.tabs.set(i)
        spin(app, w)
    w.tabs.set(0)
    w.pages[0]._add_wire()
    spin(app, w)
    w.close()
    assert not faults and len(w.p.design.rows) == 1


# ---------------------------------------------------------------- one antenna for every tab

def test_one_antenna_everywhere(win):
    app, w = win
    w.tabs.set(0)
    w.pages[0]._choose(2)
    spin(app, w)
    assert w.p.lab["sources"][0]["design"] == 2 and w.p.station["design"] == 2
    w.tabs.set(3)
    spin(app, w)
    w.pages[3]._st("design", 1, True)
    spin(app, w)
    assert w.p.current == 1 and w.p.lab["sources"][0]["design"] == 1
    w.tabs.set(4)
    spin(app, w)
    w.pages[4]._choose(0)
    w.tabs.set(2)
    spin(app, w)
    assert w.p.lab["sources"][0]["design"] == 0 and w.p.station["design"] == 0


# ---------------------------------------------------------------- export

def test_cad_export(tmp_path):
    d = Design.new("phased_yagi", 28.5e6)
    t = export.tubes(d)
    halves = [x for x in t if x.name.startswith("Rear driver")]
    assert sum(np.linalg.norm(x.b - x.a) for x in halves) == pytest.approx(205 * .0254)
    for fn, ext in ((export.write_step, "step"), (export.write_stl, "stl"), (export.write_dxf, "dxf")):
        fn(d, tmp_path / f"a.{ext}")
        assert (tmp_path / f"a.{ext}").stat().st_size > 1000
    assert "LINE" in (tmp_path / "a.dxf").read_text() and "ALUMINIUM_6061_T6" in (tmp_path / "a.dxf").read_text()
    split = Design.new("yagi3", 28.5e6)
    split.placement = {"Reflector": {"mode": "halves", "left": {"length": "", "sweep": "20", "droop": "10"}, "right": {}}}
    assert any("half" in x.name for x in export.tubes(split))


def test_pdf_drawing(tmp_path):
    QApplication.instance() or QApplication([])
    from antennalab.ui import drawing
    d = Design.new("phased_yagi", 28.5e6)
    out = drawing.solve(d)
    drawing.write(d, tmp_path / "d.pdf", out, "ft", "N0CALL")
    b = (tmp_path / "d.pdf").read_bytes()
    assert b.startswith(b"%PDF") and b.count(b"/Type /Page") >= 2


# ---------------------------------------------------------------- wires in the picture

def test_split_branch_insulator_feed(win, monkeypatch):
    app, w = win
    w.p.designs.append(Design.new("dipole", 14.2e6).to_own())
    w.tabs.set(0)
    p = w.pages[0]
    p._choose(len(w.p.designs) - 1)
    spin(app, w)
    d = w.p.design
    L = p.model.wires[0].length()
    p._split_wire(0, .25)
    spin(app, w)
    assert len(d.rows) == 2 and d.feeds[0][0] == 1 and d.feeds[0][1] == pytest.approx(1 / 3)
    assert sum(x.length() for x in p.model.wires) == pytest.approx(L)
    p._branch(0, .5)
    spin(app, w)
    assert len(d.rows) == 4 and p.model is not None and len(p.model.wires) == 4, w.status.text()
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getDouble", lambda *a, **k: (1.5, True))
    p._insulator(2, .5)
    p._load_here(1, .5)
    p._feed_here(3, .5)
    spin(app, w)
    assert d.loads[0][4] == "1.5" and len(d.loads) == 2 and len(d.feeds) == 2
    assert len(p.model.loads) == 2, w.status.text()
    p.chosen, p.at = 0, .5
    p.refresh()
    p._mark()
    spin(app, w)


def test_insulation_per_wire():
    d = Design.new("dipole", 14.2e6).to_own()
    bare = nec.of(d)
    d.rows[0] += [""] * (13 - len(d.rows[0]))
    d.rows[0][11], d.rows[0][12] = "PVC", "1 mm"
    m = d.model()
    assert m.wires[0].coat and m.wires[0].coat[0] == pytest.approx(.001) and m.wires[0].coat[1] > 2
    assert nec.of(d).z[0].imag > bare.z[0].imag            # insulation makes it electrically longer
    d.rows[0][12] = ""
    with pytest.raises(ValueError, match="thickness"):
        d.model()


def test_design_metal_insulation_and_emt(win):
    app, w = win
    from antennalab.materials import library
    from antennalab.ui.design_tab import insulators, tube_sizes
    assert library()["Zinc"].sigma > 1e7 and "Cross-linked polystyrene (Rexolite)" in insulators()
    emt = [x for x in tube_sizes() if x[0].startswith("EMT")]
    assert len(emt) == 3 and all(x[2] == "Zinc" for x in emt)
    w.p.designs.append(Design.new("dipole", 14.2e6))
    w.tabs.set(0)
    p = w.pages[0]
    p._choose(len(w.p.designs) - 1)
    spin(app, w)
    p._tube(emt[0][0], ["radius"])
    spin(app, w)
    assert w.p.design.metal == "Zinc" and P.evaluate(w.p.design.params["radius"]) == pytest.approx(emt[0][1])
    assert p.model.wires[0].material == "Zinc"
    p._set("coating", "PTFE", True)
    spin(app, w)
    assert p.model.wires[0].coat


# ---------------------------------------------------------------- coils and baluns

def test_coil_values():
    c = coils.Coil("air", 10, 2 * .0254 - .001, 1 * .0254, .001)          # 1 in radius to the wire's middle, 1 in long
    assert c.henry() * 1e6 == pytest.approx(100 / 19, rel=1e-6)          # Wheeler: r^2 n^2 / (9 r + 10 l)
    r = coils.Coil("ring", 10, al=1000)
    assert r.henry() == pytest.approx(100e-6)
    with pytest.raises(ValueError, match="AL"):
        coils.Coil("ring", 10).henry()
    assert any("2:1" in t for t in coils.Coil("ring", 10, al=500, ratio=4).facts(14e6))


def test_coil_solids():
    from antennalab import cad
    for c in (coils.Coil("air", 6, .03, 0, .002), coils.Coil("coax", 4, .08, 0, .005), coils.Coil("ring", 6, .0614, 0, .0015, .0353, .0127, 1000)):
        v = cad.volume(c.shape())
        wire = math.pi * (c.wire * 500 * .97) ** 2 * c.wire_length() * 1000
        assert v > .8 * wire, c.kind


def test_coil_dialog(win, tmp_path, monkeypatch):
    app, w = win
    from antennalab.ui.coil_dialog import CoilDialog
    dlg = CoilDialog(w)
    dlg._set("turns", 5)
    n, k = len(w.p.design.loads), len(w.p.body.features)
    dlg._put()
    assert len(w.p.design.loads) == n + 1 and float(w.p.design.loads[-1][3]) > 0
    dlg._to_cad()
    assert len(w.p.body.features) == k + 1
    w.tabs.set(0)
    spin(app, w)
    w.tabs.set(1)
    spin(app, w)
    assert w.pages[1].shape is not None


# ---------------------------------------------------------------- memory

def test_rebuilds_do_not_grow(win):
    app, w = win
    counts = []
    for k in range(4):
        for i in (0, 2, 3, 4):
            w.tabs.set(i)
            w.pages[i].refresh()
            spin(app, w)
        counts.append(len(app.allWidgets()))
    assert counts[-1] <= counts[1] + 5, counts


def test_lab_cache_is_bounded(win):
    app, w = win
    from antennalab.ui.lab_tab import KEEP
    w.tabs.set(2)
    for k in range(KEEP + 3):
        w.p.designs[w.p.current].power = 10.0 + k
        w.p.design.params["len1"] = f"{205 + k} in"
        w.pages[2].solve()
        spin(app, w)
    assert len(w.pages[2].solved) <= KEEP
