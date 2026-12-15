"""The Test Range tab's controls for weather, water, spin, receivers and signal."""
import numpy as np
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox

from rcsrange.ui.widgets import Choice, Number
from rcsrange.terrain import HeightMap

from tests.test_ui import app, spin, wait, win  # noqa: F401


def field(panel, name, kind=Number):
    """The control beside a label."""
    for w in panel.findChildren(QLabel):
        if w.text() == name:
            f = w.parentWidget().layout()
            x = f.itemAt(f.getWidgetPosition(w)[0], f.ItemRole.FieldRole).widget()
            return x if isinstance(x, kind) else x.findChildren(kind)
    raise AssertionError(f"no field {name}: " + ", ".join(w.text() for w in panel.findChildren(QLabel)))


def has(panel, name):
    return any(w.text() == name for w in panel.findChildren(QLabel))


def tick(panel, start):
    from PySide6.QtWidgets import QCheckBox
    c = next(c for c in panel.findChildren(QCheckBox) if c.text().startswith(start))
    c.setChecked(not c.isChecked())
    spin(.1)


def choose(box, value):
    box.setCurrentIndex(next(i for i in range(box.count()) if box.itemData(i) == value))
    spin(.1)


def test_spin_receiver_and_signal(win):                                    # noqa: F811
    r, p = win.range_tab, win.p
    rx = p.add_item("receiver", 0, 0)
    o = next(i for i in p.items if i.kind == "object")
    r.tabs.set(1)
    r.select(o.id)
    spin()
    choose(field(r.obj_panel, "Spin", Choice), "roll")
    assert p.item(o.id).spin == dict(axis="roll", rpm=10.0)
    r.select(rx.id)
    spin()
    field(r.obj_panel, "Noise").setValue(4)
    choose(field(r.obj_panel, "Polarization", Choice), "H")
    assert p.item(rx.id).noise == 4 and p.item(rx.id).rx_pol == "H"
    p.sim["samples"] = 31
    r.tabs.set(2)
    r.run()
    wait(win)
    assert r.signal.isHidden()
    r.signal_b.setChecked(True)
    spin(.2)
    assert r.signal.isVisible() and len(r.signal.x) == 31
    assert "Doppler spread from spin" in r.readout.text()
    r.signal.scrubbed.emit(60.0)
    assert r.t == 60 and r.signal.mark == 60


def test_terrain_fetch_settings_and_save_before_replace(win, monkeypatch):  # noqa: F811
    opened, starts = [], []

    def accept(dialog):
        fields = dialog.findChildren(Number)
        opened.append([field.value() for field in fields])
        if len(opened) == 1:
            for field, value in zip(fields, (47.5, -122.3, 800)):
                field.setValue(value)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept)
    r = win.range_tab
    monkeypatch.setattr(r, "start_terrain_download", lambda args: starts.append(args))
    r.fetch()
    r.fetch()
    assert opened == [[0, 0, 1224], [47.5, -122.3, 1224]]          # the whole grid unless Smaller area is ticked
    assert win.settings.value("terrain/fetch_lat") == 47.5
    assert win.settings.value("terrain/fetch_lon") == -122.3
    assert starts == [(47.5, -122.3, 1_224_000), (47.5, -122.3, 1_224_000)]

    old = HeightMap(np.ones((2, 2)), 1, 1, -1, -1)
    new = HeightMap(np.full((2, 2), 2), 1, 1, -1, -1)
    r.p.site.map = old
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Save)
    monkeypatch.setattr(win, "save", lambda: False)
    assert not r.install_map(new) and r.p.site.map is old
    monkeypatch.setattr(win, "save", lambda: True)
    assert r.install_map(new) and r.p.site.map is new


def test_terrain_download_runs_during_another_calculation(win, monkeypatch):  # noqa: F811
    from rcsrange.ui import range_tab

    r = win.range_tab
    other_job = object()
    win.job = other_job
    height_map = HeightMap(np.ones((2, 2)), 1, 1, -1, -1)
    monkeypatch.setattr(range_tab, "fetch_map", lambda *a, **k: height_map)
    r.start_terrain_download((0, 0, 5000))
    try:
        for _ in range(50):
            spin(.02)
            if r.terrain_job is None:
                break
        assert r.terrain_job is None and r.p.site.map is height_map and win.job is other_job
    finally:
        win.job = None


def test_placing_range_objects_keeps_the_selected_type(win):  # noqa: F811
    r = win.range_tab
    r.tabs.set(1)
    before = sum(item.kind == "radar" for item in win.p.items)
    r.start_add("radar")
    r.place_new([0, 0, 0])
    assert r.adding == "radar"
    r.place_new([100, 0, 0])
    assert r.adding == "radar" and sum(item.kind == "radar" for item in win.p.items) == before + 2
    r.start_add("receiver")
    assert r.adding == "receiver"
    r.escape()
    assert r.adding is None


def test_route_legs_are_chosen_in_the_panel_and_bent_on_the_map(win):     # noqa: F811
    r, p = win.range_tab, win.p
    o = next(i for i in p.items if i.kind == "object")
    o.path = dict(kind="waypoints", speed=0.0, course=0.0, climb=0.0, points=[[o.pos[0] + 2000, o.pos[1], 500.0, 100.0],
                                                                         [o.pos[0] + 2000, o.pos[1] + 2000, 500.0, 100.0]])
    r.tabs.set(1)
    r.select(o.id)
    spin()
    choose(field(r.obj_panel, "Leg to it", Choice)[0], "spline")        # the first leg's shape; the panel is made again
    choose(field(r.obj_panel, "Leg to it", Choice)[1], "terrain")
    assert [g["shape"] for g in o.path["legs"]] == ["spline", "line"] and o.path["legs"][0]["mode"] == "terrain"
    assert "track" in o.path and has(r.obj_panel, "Drag the round handles on the map to bend a spline leg, or the waypoints to move them.")
    marks = r.route_marks(o)
    assert [m[0] for m in marks] == ["point", "h1", "h2", "point"]
    assert any(k == f"path{o.id}knobs" for k in r.view.actors)
    before = np.array(o.path["track"])
    what, i, at = marks[2]
    xy, _ = r.view.project(np.array([at + [300.0, 0, 0]]))
    from PySide6.QtCore import QPointF
    r.drag_mark(o, what, i, at, QPointF(*xy[0]))                       # bend the leg by dragging its second handle
    p.refresh_routes()
    assert o.path["legs"][0]["h2"] is not None and not np.allclose(np.array(o.path["track"])[:, :2].mean(0), before[:, :2].mean(0))


def test_land_sensors_stand_on_level_bases_and_float_at_sea(win):         # noqa: F811
    r, p = win.range_tab, win.p
    from rcsrange.terrain import Site
    old = p.site
    p.site = Site(kind="mixed", coast=0.0, slope=np.tan(np.radians(30)), land_height=2000.0, depth=100.0)
    land, sea = p.add_item("radar", 300.0, 0.0), p.add_item("receiver", -300.0, 0.0)
    r.changed(True)
    spin(.3)
    v = r.view
    from vtkmodules.util.numpy_support import vtk_to_numpy
    V = vtk_to_numpy(v.actors[f"itembase{land.id}"].GetMapper().GetInput().GetPoints().GetData())
    n = (len(V) - 1) // 2
    assert np.ptp(V[n:, 2]) < 1e-3 and V[n:, 2].max() >= V[:n, 2].max() - 1e-3       # level top over a sloping foot
    assert f"itembase{sea.id}" not in v.actors
    r.tabs.set(1)
    r.select(land.id)
    spin()
    assert has(r.obj_panel, "Height above its base")
    assert abs(field(r.obj_panel, "Height above its base").value() - 15) < 1e-6
    p.items.remove(land)
    p.items.remove(sea)
    p.site = old
    r.changed(True)


def test_fly_step_by_step_with_timeline(win):                             # noqa: F811
    from rcsrange import simulate
    r, p = win.range_tab, win.p
    p.sim["samples"] = 9
    r.tabs.set(2)
    spin()
    r.fly()
    wait(win)
    assert r.stepper is not None and r.playing
    r.toggle_play()
    res = r.result()
    assert res["done"] < 5 and r.strips.done == res["done"]          # steps come as the clock reaches them, not all at once
    end = r.stepper.t[4]
    while r.stepper.done < 5:                               # the clock asks for each step as it gets there
        r.step_to(end)
        wait(win)
    res = r.result()
    assert res["done"] >= 5 and np.isfinite(np.asarray(res["rows"][0]["sigma"])[:5]).any()
    r.set_time(end)
    spin()
    assert r._flown is not None and len(r._flown[0]) == 5
    full = simulate.run(p.snapshot())
    for a, b in zip(full["rows"], res["rows"]):
        assert np.array_equal(np.asarray(a["state"])[:5], np.asarray(b["state"])[:5])
    ev = r.strips.events
    assert all(e["t"] <= r.stepper.t[res["done"] - 1] for e in ev)
    if ev:                                                    # clicking a marker jumps to its moment
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        x = r.strips.x_of(ev[0]["t"])
        QTest.mouseClick(r.strips, Qt.MouseButton.LeftButton, pos=QPoint(round(x), r.strips.RULER + r.strips.MARKS // 2))
        assert abs(r.t - ev[0]["t"]) < 1e-6
    p.calc["bounces"] = not p.calc["bounces"]                 # a change to the scene clears it
    r.build_sim()
    assert r.stepper is None and r.result() is None
    p.calc["bounces"] = not p.calc["bounces"]


def test_ground_types_rivers_weather_and_wind(win, monkeypatch):           # noqa: F811
    from PySide6.QtCore import QPoint, QPointF, Qt
    from rcsrange import ground, weather
    r, p = win.range_tab, win.p
    r.tabs.set(0)
    spin()
    r.view.look([0, 0, 0], 4000, -60, 60)
    spin()
    # lasso: drag round an area on the ground
    r.pick_tool("area")
    r.cover_type = "forest"
    c = r.view.project(np.array([[0.0, 0, float(p.site.surface(0, 0))]]))[0][0]
    ring = [QPointF(c[0] + 80 * np.cos(a), c[1] + 80 * np.sin(a)) for a in np.linspace(0, 2 * np.pi, 16)]
    r.mouse("press", ring[0], Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    for q in ring[1:]:
        r.mouse("move", q, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    r.mouse("release", ring[-1], Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    spin()
    assert len(p.site.cover_strokes) == 1 and ground.names()[int(p.site.cover(0, 0))] == "forest"
    assert "covermarks" in r.view.actors
    win.undo()
    spin()
    p = win.p
    assert not p.site.cover_strokes
    # river: click its course, then finish
    r.pick_tool("river")
    for dx in (-120, 0, 120):
        r.mouse("press", QPointF(c[0] + dx, c[1]), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    r.finish_river()
    spin()
    rv = [k for k in p.site.strokes if k[0] == "river"]
    assert len(rv) == 1 and rv[0][2] == r.river_width
    mid = np.mean(rv[0][1], 0)
    assert ground.names()[int(p.site.cover(*mid))] == "water"
    # weather: the button stays off until the range has a position; the stand-in service fills it
    p.site.lat, p.site.lon = 47.0, 8.0
    monkeypatch.setattr(weather, "fetch", lambda *a, **k: dict(values=dict(temp=-3.0, humidity=80.0, wind=11.0, wind_dir=180.0),
                                                                time="now UTC", notes=[weather.CREDIT]))
    r.build_site()
    r.get_weather()
    wait(win)
    assert p.site.weather["temp"] == -3.0 and (p.site.wind, p.site.wind_dir) == (11.0, 180.0)
    # wind layer
    r.wind_show = "wind"
    r.draw_wind()
    assert "windarrows" in r.view.actors and r.wind_field["u"].shape == (32, 32)
    assert abs(r.wind_field["v"]).max() > 0 and (r.wind_field["v"] > 0).mean() > .9       # from the south: blowing north
    r.wind_show = None
    r.draw_wind()
    p.site.strokes = [k for k in p.site.strokes if k[0] != "river"]
    p.site.lat = p.site.lon = None
    r.build_site()


def test_fetch_ground_types_keeps_hand_edits(win, monkeypatch):           # noqa: F811
    from rcsrange import ground, landcover
    r, p = win.range_tab, win.p
    r.tabs.set(0)
    p.site.lat, p.site.lon = 47.0, 8.0
    p.site.cover_strokes = [["area", "rock", [[-50, -50], [50, -50], [50, 50], [-50, 50]]]]
    r.build_site()
    grid = ground.CoverMap(np.full((5, 5), ground.index("crops"), np.uint8), 1000, 1000, -2000, -2000, "test")
    monkeypatch.setattr(landcover, "worldcover", lambda *a, **k: grid)
    monkeypatch.setattr(landcover, "osm", lambda *a, **k: ([["area", "water", [[500, 500], [900, 500], [900, 900], [500, 900]], "osm"]],
                                                         [([[-1500, 1500], [1500, 1500]], 30.0, "river")]))
    r.fetch_cover()
    wait(win)
    p = win.p
    names = ground.names()
    assert names[int(p.site.cover(0, 0))] == "rock" and names[int(p.site.cover(-1000, -1000))] == "crops"
    assert names[int(p.site.cover(700, 700))] == "water" and names[int(p.site.cover(0, 1500))] == "water"
    assert sum(k[0] == "river" for k in p.site.strokes) == 1
    p.site.cover_strokes, p.site.cover_import, p.site.cover_grid = [], [], None
    p.site.strokes = [k for k in p.site.strokes if k[0] != "river"]
    p.site.lat = p.site.lon = None
    r.build_site()
