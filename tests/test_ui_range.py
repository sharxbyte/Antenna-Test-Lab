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
    assert opened == [[0, 0, 1224], [47.5, -122.3, 800]]
    assert win.settings.value("terrain/fetch_lat") == 47.5
    assert win.settings.value("terrain/fetch_lon") == -122.3
    assert win.settings.value("terrain/fetch_width_km") == 800
    assert starts == [(47.5, -122.3, 800_000), (47.5, -122.3, 800_000)]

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
