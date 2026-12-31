"""The parts added for 0.0.2: locator, time zone, novelty, phased pair, clouds, exposure study, report, exchange files, barriers, sky."""
import datetime as dt

import numpy as np
import pytest

from antennalab import clock, cloud, fields, grid, legal, nec, novelty, obstacles, report, results, safety, sky, touchstone
from antennalab.antennas import TEMPLATES, Design


def test_locator_round_trip():
    # The worked example of the IARU locator: Munich, 48.146 N 11.608 E, lies in JN58td
    assert grid.locator(48.146, 11.608) == "JN58td"
    assert grid.locator(-34.91, -56.21, 2) == "GF15"
    lat, lon = grid.centre("JN58td")
    assert grid.locator(lat, lon) == "JN58td"
    assert grid.locator(89.9999, 179.9999, 1) == "RR"
    with pytest.raises(ValueError):
        grid.centre("ZZ99")


def test_clock_zones():
    assert any(k == "America/Denver" for _, k in clock.choices())
    t = dt.datetime(2026, 7, 1, 12, tzinfo=dt.timezone.utc)
    assert clock.local(t, "America/Denver").hour == 6
    assert "UTC-6" in clock.name("America/Denver", t)
    assert clock.zone("No/Such_Zone") is None


def test_novelty_is_labelled_and_sane():
    assert "joke" in novelty.NOTE.lower() and "165" in novelty.NOTE
    s = novelty.oven_seconds(1.5, 1000)
    assert 300 < s < 1500                                  # minutes, not hours, for a small bird
    t, w = novelty.open_air_seconds(1.5, 100, 2.15, 10)
    assert t > 1e5 and w < 1                               # a far antenna never cooks it
    assert novelty.words(7200).endswith("hours")


def test_w8jk_pair_beams_end_fire():
    d = Design.new("flattop", 14.2e6)
    assert "W8JK" in TEMPLATES["flattop"].title
    r = nec.of(d)
    q = nec.facts(r)
    assert q["gain"] > 3.0                                 # more than one dipole's 2.15 dBi
    assert abs(((q["phi"] + 90) % 180) - 90) < 15          # along the line joining them (x), either way


def test_clouds_give_a_dipoles_directivity():
    d = Design.new("dipole", 146e6)
    r = nec.of(d)
    src = fields.Source.of(r, (0, 0, 0.0), split=2)
    lo, hi = d.model().extent()
    shells = cloud.three(src, (0, 0, 0), float(np.linalg.norm(hi - lo)), step=10)
    assert [s.name for s in shells] == list(cloud.REGIONS)
    assert shells[0].radius < shells[1].radius < shells[2].radius
    D = cloud.directivity(shells[2])
    assert 1.8 < D.max() < 2.5                             # a half-wave dipole: 2.15 dBi
    assert shells[0].level("E").max() == 0.0


def test_exposure_study_has_wider_envelopes_for_implants():
    d = Design.new("ground_plane", 146e6)
    d.power = 50
    r = nec.of(d)
    ex = safety.study(r, 50, False, step=30)
    g = ex["groups"]
    assert g["metal"]["keep"] >= g["public"]["keep"] >= g["work"]["keep"]
    assert g["device"]["keep"] >= max(g["metal"]["keep"], safety.device_floor(50))


def test_report_holds_worksheet_but_no_certificate_claim():
    d = Design.new("dipole", 28.5e6)
    d.power = 100
    page = report.build(d, {"m_swr": "1.3 at 28.5 MHz", "a_who": "Tester"}, "ft", "N0CALL", safety.Setup(), None, None)
    assert "self-audit" in page.lower() and "not a certificate" in page
    assert "1.3 at 28.5 MHz" in page and "N0CALL" in page
    assert "Cut list" in page and "Pacemakers" in page
    assert "certified" not in page.lower() and "fcc approved" not in page.lower()


def test_legal_text():
    assert legal.VERSION >= 1
    t = legal.text()
    for w in ("reference", "warranty", "hold", "law"):
        assert w in t.lower()


def test_touchstone_and_results_round_trip(tmp_path):
    f = np.linspace(14e6, 14.35e6, 5)
    z = 50 + 1j * np.linspace(-20, 20, 5)
    touchstone.write(tmp_path / "a.s1p", f, z)
    f2, z2, z0 = touchstone.read(tmp_path / "a.s1p")
    assert np.allclose(f2, f) and np.allclose(z2, z, atol=1e-4) and z0 == 50
    r = nec.of(Design.new("dipole", 14.2e6))
    results.save(tmp_path / "x.antresult", name="dipole", pattern=r)
    back = results.load(tmp_path / "x.antresult")
    assert back["name"] == "dipole" and np.allclose(back["pattern"].gain, r.gain)


def test_barriers_cost_signal():
    fence = obstacles.wall_loss("Cinder block with rebar", 146e6)[0]
    assert 0 < fence <= obstacles.MOST_DB
    assert obstacles.wall_loss("", 146e6)[0] == 0
    t = obstacles.make("rebar", [[0, -50], [0, 50]])
    assert t["wall"] == "Cinder block with rebar" and t["kind"] == "rebar"


def test_sky_hops():
    assert sky.distance((0, 0), (0, 1)) == pytest.approx(111.2, rel=.01)
    assert 2000 < sky.hop(3.0) < 4500                     # one F-layer hop at a low angle
    assert sky.angle(100) > 60                             # near vertical incidence for short paths (NVIS)


def test_fox_hunt_crossing():
    from antennalab import foxhunt
    fox = (300.0, 400.0)
    obs = [(0.0, 0.0), (600.0, 0.0), (0.0, 800.0)]
    c = foxhunt.crossing([(x, y, foxhunt.bearing_to((x, y), fox)) for x, y in obs])
    assert c["ahead"] and abs(c["x"] - 300) < 1e-6 and abs(c["y"] - 400) < 1e-6 and c["spread"] < 1e-6
    assert foxhunt.crossing([(0, 0, 10), (5, 0, 10)]) is None
    behind = foxhunt.crossing([(0, 0, 45), (100, 0, 315 - 180)])
    assert behind is None or not behind["ahead"]


# ------------------------------------------------------------ the window
from tests.test_window import win  # noqa: E402,F401  (the same window fixture)


def test_new_window_parts(win, tmp_path, monkeypatch):
    from antennalab.check import spin
    from antennalab.ui import help as h
    from antennalab.ui.report_dialog import ReportDialog
    app, w = win
    monkeypatch.setenv("ANTENNALAB_DOCUMENTS", str(tmp_path))
    t = w.pages[0]
    w.tabs.set(0)
    spin(app, w)
    assert t.smith.series and t.smith.series[0][0] == "Now"
    t._span(10)
    t._assist_toggle()
    t._purpose("local")
    t._suggest()
    spin(app, w)
    assert t.offers and t.offers[0]["gain"] is not None
    n = len(w.p.designs)
    k = next(o for o in t.offers if o.get("gain") is not None)
    t._make(k["kind"], k["height"])
    spin(app, w)
    assert len(w.p.designs) == n + 1
    # lab clouds
    w.tabs.set(2)
    spin(app, w)
    lab = w.pages[2]
    lab._clouds()
    spin(app, w)
    assert lab.cl["shells"] and "Far field" in lab.cloud_text.text()
    for what in ("E", "H", "S", "A"):
        lab.cl["what"] = what
        lab.draw_clouds()
    # map: other station, barrier, bearings, links
    w.tabs.set(3)
    spin(app, w)
    m = w.pages[3]
    m._tool("other")
    # the own station follows the chosen antenna (one antenna for every tab), now the assistant's: the other one uses it too
    m.p.station["others"].append(dict(name="Station 2", x=2000.0, y=0.0, height=10.0, design=w.p.current, power=5.0, loss=1.0, turn=0.0))
    m.p.site.things.append(__import__("antennalab").obstacles.make("rebar", [[1000, -100], [1000, 100]]))
    m.p.station["bearings"] += [[0.0, 0.0, 45.0], [1000.0, 0.0, 315.0]]
    m.refresh()
    assert "crossing" in m.fox_text.text()
    m._links()
    spin(app, w)
    assert "→" in m.links_text.text()
    # help and report
    h.Directory(w).close()
    h.Settings(w, w.settings).close()
    h.Chicken(w, "ft").close()
    w.tabs.set(0)
    r = ReportDialog(w)
    r.boxes["m_swr"].setText("1.2")
    r._make()
    spin(app, w)
    assert w.p.checks["m_swr"] == "1.2"
    assert list((tmp_path / "Antenna Projects" / "Reports").glob("*.html"))


def test_cad_parts_ghost_and_held_load(win):
    from antennalab import sketch
    from antennalab.check import spin
    app, w = win
    w.tabs.set(1)
    c = w.pages[1]
    c._new_sketch()
    c.sk.circle(c.sk.point(0, 0), 20)
    c._add("extrude")
    f = c.body.features[-1]
    f["distance"] = "1000 mm"
    c._material(c.body.parts[0], "hw:EMT conduit, 1/2 in trade size")
    c._part(c.body.parts[0], "carries", True)
    spin(app, w)
    assert c.body.parts[0]["material"] == "EMT conduit, galvanised steel" and c.body.parts[0]["preset"].startswith("EMT")
    assert "ghost" in c.view.actors and c.shape is not None
    c.body.parts.append(sketch.new_part("Part 2"))
    c._drop_part(1)
    w.tabs.set(4)
    wt = w.pages[4]
    wt._winter("Wet snow sleeve, 1 in")
    spin(app, w)
    assert w.p.wind.snow > 0
    assert "CAD part" in wt.info.text()


def test_globe_parts():
    from antennalab import globe
    assert len(globe.coast()) > 100
    a, b = globe.along(0.0, 0.0, 90.0, [0.0, globe.R * np.pi / 2])
    assert abs(b[1] - 90) < 1e-6 and abs(a[1]) < 1e-6
    la, lo = globe.ring(40.0, -105.0, 1000.0)
    from antennalab import sky
    assert all(abs(sky.distance((40.0, -105.0), (x, y)) - 1000) < 5 for x, y in zip(la[::20], lo[::20]))


def test_map_world_diffraction_and_shared_results(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from antennalab.check import spin
    app, w = win
    # the lab saves its pattern and clouds; the map uses that pattern
    w.tabs.set(2)
    spin(app, w)
    lab = w.pages[2]
    lab._clouds()
    spin(app, w)
    f = str(tmp_path / "lab.antresult")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (f, ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (f, ""))
    lab._save_results()
    lab.cl["shells"] = None
    lab._open_results()
    assert lab.cl["shells"] and "opened from" in lab.cloud_text.text()
    w.tabs.set(3)
    spin(app, w)
    m = w.pages[3]
    m._use_pattern()
    assert w.p.station["pattern_file"] == f
    m.solve()
    spin(app, w)
    assert m.cover is not None and "diffraction" in m.cover, w.status.text()
    m.bent = True
    m.draw()
    g = str(tmp_path / "cover.antresult")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (g, ""))
    m._save_cover()
    from antennalab import results
    assert "coverage" in results.load(g)
    w.p.site.lat, w.p.site.lon = 40.0, -105.0
    m.p.station["bearings"] = [[0.0, 0.0, 45.0]]
    m._world(True)
    assert any(k.startswith("globe_c") for k in m.view.actors) and "globe_b0" in m.view.actors
    m._world(False)
    assert "land" in m.view.actors


def test_sketch_polygon_slot_spline_tools(win):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from antennalab.check import spin
    app, w = win
    w.tabs.set(1)
    c = w.pages[1]
    c._new_sketch()
    cv = c.canvas

    def click(x, y, b=Qt.MouseButton.LeftButton):
        q = QPointF(*cv.to((x, y))[0])
        cv.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, q, q, b, b, Qt.KeyboardModifier.NoModifier))
    n = len(c.sk.items)
    cv.tool, cv.sides = "polygon", 5
    click(0, 0)
    click(30, 0)
    assert len(c.sk.items) > n
    n = len(c.sk.items)
    cv.tool = "slot"
    click(100, 0)
    click(160, 0)
    click(130, 10)
    assert len(c.sk.items) > n
    cv.tool = "spline"
    for x, y in ((0, 100), (40, 140), (80, 100), (120, 150)):
        click(x, y)
    click(0, 0, Qt.MouseButton.RightButton)
    assert any(i[0] == "spline" for i in c.sk.items)
    spin(app, w)


def test_sketch_on_a_clicked_face(win):
    from antennalab.check import spin
    app, w = win
    w.tabs.set(1)
    c = w.pages[1]
    c._new_sketch()
    c.sk.rectangle(-50, -50, 50, 50)
    c._add("extrude")
    spin(app, w)
    assert c.mesh is not None
    v = c.view
    v.look((0, 0, 0.0), 1.0, -90, 89)                    # from straight above: the click lands on the top face
    v.redraw()
    app.processEvents()
    from PySide6.QtCore import QPointF
    mid = QPointF(v.width() / 2, v.height() / 2)
    hit = c._hit(mid)
    assert hit is not None
    n = len(c.body.sketches)
    c._pick("sketch")
    c._picked3d(mid, None)
    spin(app, w)
    assert len(c.body.sketches) == n + 1 and c.body.sketches[-1].on
