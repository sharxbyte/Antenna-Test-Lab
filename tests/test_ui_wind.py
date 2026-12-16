"""The Wind Tunnel tab, and the parts of a path it marks on the Test Range."""
import numpy as np
import pytest
from PySide6.QtWidgets import QCheckBox, QFileDialog, QLabel, QPushButton

from rcsrange import section
from rcsrange.project import Project
from rcsrange.ui.report_tab import Table
from rcsrange.ui.widgets import Choice
from tests.aircraft import jet
from tests.test_ui import app, spin, wait, win  # noqa: F401
from tests.test_ui_range import choose, field, tick  # noqa: F401


@pytest.fixture
def wind(win):  # noqa: F811
    win.replace_project(Project(models=[jet()]))
    win.show_tab(2)
    t = win.wind_tab
    t.opt.update(mach=.3, detail="Quick")
    t.build()
    spin(.1)
    measured(t)
    return t


def measured(t, limit=60):
    """Wait for the tab's measurement of the model, which runs away from the window."""
    import time
    spin(.2)                                                     # the tab is built on the next pass of the event loop
    end = time.time() + limit
    while t._measuring is not None and time.time() < end:
        spin(.05)
    assert t._measuring is None
    spin(.05)


def words(w):
    spin(.05)                                                    # new labels appear on the next pass of the event loop
    return " | ".join(x.text() for x in w.findChildren(QLabel) if x.isVisibleTo(w))


def test_quick_run_shows_saves_and_goes_out_of_date(wind, win, tmp_path, monkeypatch):  # noqa: F811
    wind.go.click()
    wait(win)
    r, fresh = wind.result("wind", wind.wind_key())
    assert fresh and r["lift"] > 0 and "w_air" in wind.view.actors and "w_force" in wind.view.actors
    assert "Lift" in words(wind.out) and "quick method" in words(wind.out) and "Estimated stall" in words(wind.out)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "a.csv"), ""))
    wind.export()
    assert "alpha_deg,lift,drag,pitch" in (tmp_path / "a.csv").read_text(encoding="utf-8")
    wind.keep()
    wind.keep()
    assert any(t.rowCount() == 2 and t.columnCount() == 7 for t in wind.out.findChildren(Table))
    win.collect_view()
    win.p.save(tmp_path / "p.rcsproj")
    wind.put("alpha")(9.0)
    spin(.1)
    assert "Out of date" in words(wind.out) and wind.key_text.text().startswith("Out of date")   # old pressures stay, marked old
    win.dirty = False
    win.open(tmp_path / "p.rcsproj")
    assert win.tabs.index() == 2 and win.wind_tab.result("wind", win.wind_tab.wind_key())[1]


def test_only_the_detailed_method_above_mach_07(wind):
    assert "Detailed (shock waves)" in [c.itemText(i) for c in wind.top.findChildren(Choice) for i in range(c.count())]
    wind.put("mach")(.85)
    spin(.1)
    spin(.05)                                                    # new controls appear on the next pass of the event loop
    kinds = [c.itemText(i) for c in wind.top.findChildren(Choice) if c.isVisibleTo(wind.top) for i in range(c.count())]
    assert "Quick (seconds)" not in kinds and "Detailed (shock waves)" in kinds
    assert "shock waves that follow" in words(wind.top) and "million cells" in words(wind.top) and "GB" in words(wind.top)


def test_detailed_run_can_be_stopped_and_shows_shocks(wind, win):  # noqa: F811
    wind.opt.update(mach=1.6, height=12000.0, curve=False)
    wind.build()
    spin(.1)
    wind.go.click()
    spin(.5)
    win.stop()
    wait(win)
    assert win.msg.text() == "Stopped" and wind.result("wind", wind.wind_key())[0] is None
    wind.run()
    wait(win)
    r, fresh = wind.result("wind", wind.wind_key())
    assert fresh and r["method"] == "Detailed" and len(r["shocks"]) and "w_shock" in wind.view.actors


def test_wind_tab_hides_thrust_and_control_surface_panels(wind):
    panel = words(wind.panel)
    assert "Flight" not in panel and "Thrust" not in panel and "Pressure ratio" not in panel
    assert "Control surfaces" not in panel and "Calculate flight" not in panel
    assert not any(k.startswith(("w_jet", "w_hinge", "w_turned")) for k in wind.view.actors)


def test_stability_uses_the_estimate_until_one_is_typed(wind, win):  # noqa: F811
    wind.change("cg")(None)                            # the test jet comes with a typed centre
    spin(.1)
    panel = words(wind.panel)
    assert "Stability" in panel and "wings and fins hollow" in panel
    assert any(b.text() == "Calculate stability" for b in wind.panel.findChildren(QPushButton))
    assert {"w_cg", "w_cg_drop", "w_cg_plane", "w_cg_text"} <= set(wind.view.actors)
    wind.change("cg", make=lambda v: {"cg": v})([.1, 0, 0])
    spin(.1)
    assert "User-adjusted centre of gravity" in words(wind.panel)
    next(b for b in wind.panel.findChildren(QPushButton) if b.text() == "Use the estimate").click()
    spin(.1)
    assert wind.m.air["cg"] is None and "wings and fins hollow" in words(wind.panel)
    wind.run_flight()
    wait(win)
    r, fresh = wind.result("wind_flight", wind.fly_key())
    assert fresh and r["kind"] == "aerodynamics" and "static stability" not in words(wind.out)


def test_edges_have_their_own_key(wind):
    wind.put("edges")(True)
    spin(.1)
    assert any(k.startswith("w_edge") for k in wind.view.actors) and "dBsm" in wind.key_text.text()
    wind.put("freq", False)(3e9)
    spin(.1)
    assert "3 GHz" in wind.key_text.text()


def test_view_menu_plays_translucent_cached_airflow(wind, win, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QMenu

    assert wind.opt["animate"]                                  # on by default (user, 2026-12-14)
    wind.set_animation(False)
    wind.prepare_animation(dict(points=np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]]), count=np.array([3])))
    wind._lift_path = np.array([0, 0, 0]), np.array([0, 0, 1])
    monkeypatch.setattr(wind, "build", lambda: pytest.fail("animation reran the simulation"))
    drawn, puffs = {}, {}
    monkeypatch.setattr(wind.view, "cloud", lambda name, V, size, opacity: puffs.update(name=name, V=V, size=size, opacity=opacity))
    monkeypatch.setattr(wind.view, "lines", lambda name, points, segs, color, width, opacity, front=False:
                        drawn.update(name=name, points=points, segs=segs, opacity=opacity))
    monkeypatch.setattr(wind.view, "redraw", lambda: None)
    menu = QMenu()
    win.fill_view(menu)
    next(a for a in menu.actions() if a.text() == "Animate wind tunnel").trigger()
    assert wind.opt["animate"] and wind.animation_timer.isActive()
    wind.animation_frame()
    assert drawn["name"] == "w_air_pulses" and drawn["opacity"] == .55
    assert drawn["points"].shape == (2, 3) and drawn["segs"].shape == (1, 2)                      # the lift arrow's
    V = puffs["V"]                                               # soft wisps, on the path itself
    assert puffs["name"] == "w_air_wisps" and len(V) == len(puffs["size"]) == 14 and np.ptp(puffs["opacity"]) > .1
    assert (V[:, 1:] == 0).all() and V[:, 0].min() >= 0 and V[:, 0].max() <= 2
    wind.set_animation(False)


def test_wing_sections(wind, win, tmp_path, monkeypatch):  # noqa: F811
    wind.put("what")("section")
    spin(.1)
    assert not wind.side.isVisibleTo(wind)
    wind.run_section()                                           # cut through the model
    wait(win)
    assert "Radius of the leading edge" in words(wind.out)
    wind.opt.update(source="naca", code="abcd")
    wind.build()
    wind.run_section()
    assert win.msg.text() and not win.job
    f = tmp_path / "s.dat"
    f.write_text("\n".join(f"{x:.6f} {y:.6f}" for x, y in section.naca("2412")))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(f), ""))
    wind.opt["source"] = "file"
    wind.open_section()
    wind.run_section()
    wait(win)
    r, fresh = wind.result("wind_section", wind.section_key())
    assert fresh and np.interp(0, r["polar"]["alpha"], r["polar"]["cl"]) > .15


def test_range_does_not_mark_paths_as_unflyable_from_wind_tunnel(wind, win):  # noqa: F811
    it = win.p.add_item("object", 0, 0, model=1)
    it.pos[2], it.path = 500.0, dict(it.path, kind="waypoints", points=[[2000, 0, 500, 5.0]])
    win.p.results["envelopes"] = {"1": dict(key="legacy", hover=False)}
    win.show_tab(0)
    r = win.range_tab
    r.sel = it.id
    r.tabs.set(1)
    r.refresh()
    spin(.1)
    assert "cannot fly this path" not in words(r) and "not checked" not in words(r)


def test_empty_project(win):  # noqa: F811
    win.replace_project(Project())
    win.show_tab(2)
    spin(.1)
    assert "Make or import a shape" in words(win.wind_tab) and not win.wind_tab.go.isEnabled()


def test_smoothing_is_a_wind_tunnel_setting_with_its_own_results(wind):
    key = wind.wind_key()
    assert "Keep edges sharper than" not in words(wind.panel)
    next(c for c in wind.panel.findChildren(QCheckBox) if c.text() == "Smooth facets for the airflow").click()
    spin(.1)
    measured(wind)                                               # smoothing changes the surface, which is measured again
    assert wind.opt["smooth"] and "Keep edges sharper than" in words(wind.panel) and wind.wind_key() != key
    smoothed = wind.wind_key()
    wind.put("crease")(45.0)
    spin(.1)
    assert wind.wind_key() != smoothed
    state = wind.get_state()
    wind.set_state({})
    assert not wind.opt["smooth"]
    wind.set_state(state)
    assert wind.opt["smooth"] and wind.opt["crease"] == 45.0


def test_air_through_passages_is_a_setting_with_its_own_results(wind):
    key = wind.wind_key()
    box = next(c for c in wind.panel.findChildren(QCheckBox) if c.text() == "Air passes through intakes and exhausts")
    assert box.isChecked() and wind.opt["through"]
    box.click()
    spin(.1)
    assert not wind.opt["through"] and wind.wind_key() != key
    state = wind.get_state()
    wind.set_state({})
    assert wind.opt["through"]
    wind.set_state(state)
    assert not wind.opt["through"]


def test_fine_detail_says_what_the_fine_solver_needs(wind, win, monkeypatch):  # noqa: F811
    """At Fine detail the window says whether PyFR in WSL is ready, offers to set it up when only that is missing, and
    names what the user must install otherwise."""
    from rcsrange import wslpyfr
    calls = []
    missing = wslpyfr.Status("Ubuntu-24.04", "/home/u", "3.12", "", "hip", "Card", ["PyFR 3.1 is not set up in Ubuntu-24.04 yet"])
    monkeypatch.setattr(wslpyfr, "status", lambda *a, **k: missing)
    monkeypatch.setattr(wslpyfr, "setup", lambda *a, **k: calls.append(a) or missing)
    wind.opt.update(mach=.8, method="Detailed", detail="Fine")
    wind._cost.pop("fine", None)
    wind.build()
    assert "not set up" in words(wind) and any(b.text() == "Set up the fine solver" for b in wind.findChildren(QPushButton))
    next(b for b in wind.findChildren(QPushButton) if b.text() == "Set up the fine solver").click()
    wait(win)
    assert calls and calls[0][0] == "Ubuntu-24.04"
    driver = wslpyfr.Status("Ubuntu-24.04", "/home/u", "3.12", "", None, "", ["Inside WSL there is no graphics card driver and no "
                                                                               "C compiler, so PyFR cannot run. Install ROCm for WSL"])
    monkeypatch.setattr(wslpyfr, "status", lambda *a, **k: driver)
    wind._cost.pop("fine", None)
    wind.build()
    assert "Install ROCm for WSL" in words(wind)
    assert not any(b.text() == "Set up the fine solver" for b in wind.findChildren(QPushButton) if b.isVisibleTo(wind))
    ready = wslpyfr.Status("Ubuntu-24.04", "/home/u", "3.12", "3.1", "hip", "AMD Radeon RX 7900 XTX")
    monkeypatch.setattr(wslpyfr, "status", lambda *a, **k: ready)
    wind._cost.pop("fine", None)
    wind.build()
    assert "PyFR solves the air touching the model in WSL on the AMD Radeon RX 7900 XTX" in words(wind)


def test_airflow_export_copies_the_detailed_runs_file(wind, win, tmp_path, monkeypatch):  # noqa: F811
    src = tmp_path / "air.npz"
    src.write_bytes(b"npz")
    monkeypatch.setattr(wind, "result", lambda *a, **k: ({"volume_file": str(src)}, True))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "out.npz"), ""))
    wind.export_volume()
    assert (tmp_path / "out.npz").read_bytes() == b"npz"
    monkeypatch.setattr(wind, "result", lambda *a, **k: ({}, True))
    wind.export_volume()
    assert "detailed runs only" in win.msg.text()


def test_shock_sheets_and_mach_lines_from_the_airflow_file(wind, win, tmp_path, monkeypatch):  # noqa: F811
    from tests.test_airview import _normal_shock
    wind.go.click()
    wait(win)
    r, _ = wind.result("wind", wind.wind_key())
    path = tmp_path / "air.npz"
    np.savez(path, version=1, **_normal_shock())
    r = {**r, "volume_file": str(path), "shocks": np.zeros((1, 3))}
    monkeypatch.setattr(wind, "result", lambda *a, **k: (r, True))
    wind.opt.update(shocks=True, contours=True)
    wind.draw()
    assert "w_shock" in wind.view.actors and "w_contour" in wind.view.actors
    assert "Grey sheets: shock waves" in wind.key_text.text() and "Mach number, middle plane" in wind.key_text.text()
    wind.opt.update(contours=False)
    wind.draw()
    assert "w_contour" not in wind.view.actors


def test_colour_by_lift_or_drag_and_lift_along_the_span(wind, win):  # noqa: F811
    from rcsrange.ui.plots import XYPlot
    wind.go.click()
    wait(win)
    assert "Lift along the span" in words(wind.out) and wind.out.findChildren(XYPlot)
    before = wind.scale.texts
    wind.put("colour", False)("lift")
    spin(.1)
    assert "lifts" in wind.scale.texts[-1] and wind.scale.texts != before and "lift on each part" in wind.key_text.text()
    wind.put("colour", False)("drag")
    spin(.1)
    assert "pulls forward" in wind.scale.texts[-1] and "holds back" in wind.scale.texts[0]
    wind.put("colour", False)("pressure")
    spin(.1)
    assert "pressure" in wind.scale.texts[-1]


def test_a_new_craft_is_measured_away_from_the_window_and_shown_everywhere(wind, win, monkeypatch):  # noqa: F811
    """Picking a second craft froze the window for 29 s (a Cessna of 190,000 faces) while its panels were made on the
    window's thread; a new craft must also replace the old one in every tab (user, 2026-12-14)."""
    import threading
    from rcsrange import wind as W
    from tests.aircraft import jet as make
    threads, real = [], W.prepare
    monkeypatch.setattr(W, "prepare", lambda *a, **k: (threads.append(threading.current_thread()), real(*a, **k))[1])
    win.show_tab(1)
    from dataclasses import replace
    second = replace(make(hover=True), id=max(m.id for m in win.p.models) + 1, name="Second")   # another shape
    flies = win.p.add_item("object", 0, 0, model=win.model_tab.mid)     # an object on the range that flew the old craft
    win.model_tab.add_model(second, "Import Second")
    assert win.wind_tab.opt["model"] == win.report_tab.opt["model"] == win.radar_tab.model_id == second.id
    assert flies.model == second.id
    third = replace(make(), id=second.id + 1, name="Third")
    win.model_tab.add_model(third, "Import Third", another=True)                 # added beside it: the others keep theirs
    assert win.wind_tab.opt["model"] == win.radar_tab.model_id == second.id and flies.model == second.id
    win.show_tab(2)
    measured(wind)                                               # (a model this small is measured before a label can be read)
    assert threads and all(t is not threading.main_thread() for t in threads)
    assert "Stability" in words(wind.panel) and "Measuring" not in words(wind.panel)


def test_several_speeds_run_once_and_switch_without_calculating(wind, win):  # noqa: F811
    wind.opt.update(curve=False, speeds="0.5, 0.7")
    wind.build()
    spin(.1)
    wind.go.click()
    wait(win)
    runs = wind.speed_runs()
    assert sorted(runs) == [.3, .5, .7] and all(np.isfinite(r["lift"]) for r in runs.values())
    started = []
    win.start = lambda *a, **k: started.append(a)          # switching must not calculate again
    wind.opt["mach"] = .7
    r, fresh = wind.result("wind", wind.wind_key())
    assert fresh and r["mach"] == pytest.approx(.7) and r["lift"] != runs[.3]["lift"]
    wind.opt["diff"] = .3                                   # the change from Mach 0.3, coloured
    wind.draw()
    assert "more than at Mach 0.3" in " ".join(wind.scale.texts)
    assert not started
