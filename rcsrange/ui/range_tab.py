"""Test Range tab: the site, what is placed on it, and the simulation."""
from __future__ import annotations

import json

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QProgressBar, QSlider, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from .. import air, defence, route, simulate
from . import effects, markers
from ..const import C0
from ..model import face_geometry
from ..materials import library
from ..ocean import noise_in_beam, speed_at
from ..project import apply_preset, presets
from ..rcs import dbsm
from ..terrain import MAP_TYPES, MAX_FETCH_WIDTH_M, fetch_map, read_map
from .. import hot
from . import theme
from .glow_panel import Glow
from .plots import XYPlot
from .view3d import View3D
from .widgets import Choice, Job, Number, Panel, Strips, Tabs, button, check, documents, label, remember, row

GRID = [1, 10, 100, 1000, 10_000, 100_000]
RING = ["accent", "weak", "error", "detected", "error", "detected"]        # colours of defence.STATES
RING_TEXT = ["the aircraft has not come within detection range", "within detection range, but not detected within reach of a weapon",
             "detected within reach of a weapon, and a shot can meet it", "it has left, and was never detected within reach of a weapon",
             "the shot has met it", "detected within reach, but it left before any shot could meet it"]
RANK = [0, 2, 4, 1, 5, 3]                                                  # how serious each of defence.STATES is
FOGS = [("None", 0.0), ("Light: 1 km of sight", 1000.0), ("Medium: 300 m of sight", 300.0), ("Thick: 50 m of sight", 50.0)]


def dist_text(m):
    return f"{m / 1000:,.4g} km" if abs(m) >= 1000 else f"{m:,.4g} m"


def _disc(n=24):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.stack([np.cos(a), np.sin(a)], 1)


class RangeTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.sel = None
        self.adding = None
        self.brush = None
        self.t = 0.0
        self.playing = False
        self.drag = None
        self.framed = False
        self.shown = []
        self._hot = {}                                 # object -> (what it was worked out for, failures and notes, the model)
        self.terrain_job = None
        self.anim = True                               # sensors turn and listen, and the weather moves, outside the Simulate tab too
        self.idle_s = 0.0
        self._size = {}                                # item -> size its marker is drawn at

        self.view = View3D()
        self.glow = Glow(self)
        self.view.min_dist = .5
        self.view.max_dist = 3e6
        self.view.grab_mouse = self.mouse
        self.view.clicked.connect(self.on_click)
        self.view.asked.connect(self.ask)
        self.view.moved.connect(self.on_camera)
        self.ground_timer = QTimer(self, singleShot=True, interval=120)
        self.ground_timer.timeout.connect(lambda: (self.draw_ground(), self.draw_weather(), self.view.redraw()))

        self.tabs = Tabs(["Site", "Objects", "Simulate"])
        self.tabs.changed.connect(self.on_tab)
        self.site_panel, self.obj_panel, self.sim_panel = Panel(), Panel(), Panel()
        self.stack = QStackedWidget()
        for w in (self.site_panel, self.obj_panel, self.sim_panel):
            self.stack.addWidget(w)
        side = QWidget(objectName="panel")
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(0)
        sv.addWidget(self.tabs)
        sv.addWidget(self.stack, 1)
        side.setMinimumWidth(330)
        side.setMaximumWidth(900)

        self.play_b = button("▶ Play", self.toggle_play, "Play or pause (Space)")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.valueChanged.connect(lambda v: self.set_time(v / 1000 * self.p.sim["duration"], from_slider=True))
        self.clock = label("", wrap=False)
        self.speed = Choice([("×1", 1), ("×5", 5), ("×10", 10), ("×30", 30)], 5)
        self.strips = Strips()
        self.strips.scrubbed.connect(self.set_time)
        self.strips.picked.connect(lambda *_: (self.update_readout(), self.update_signal(), self.draw_signals()))
        self.timeline = QWidget(objectName="panel")
        tv = QVBoxLayout(self.timeline)
        tv.setContentsMargins(10, 6, 10, 6)
        bar = row(self.play_b, button("⏮ Start", lambda: self.set_time(0)), self.slider, self.clock, self.speed)
        bar.layout().setStretch(2, 1)
        tv.addWidget(bar)
        tv.addWidget(self.strips)
        self.signal = XYPlot(150)
        self.signal.left = Strips.NAME
        self.signal.scrubs = True
        self.signal.setFixedHeight(170)
        self.signal.scrubbed.connect(self.set_time)
        self.signal_b = check("Show the signal against time", False, lambda on: (self.signal.setVisible(on), self.update_signal()))
        self.signal.hide()
        tv.addWidget(self.signal_b)
        tv.addWidget(self.signal)
        self.timeline.hide()
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self.tick)
        self.idle = QTimer(self, interval=66)
        self.idle.timeout.connect(self.idle_tick)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        lv.addWidget(self.view, 1)
        lv.addWidget(self.timeline)
        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(side)
        sp.setStretchFactor(0, 1)
        sp.setSizes([1000, 360])
        remember(sp, win.settings, "range")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(sp)
        self.terrain_job_panel = QWidget(objectName="panel")
        terrain_lay = QHBoxLayout(self.terrain_job_panel)
        self.terrain_status = label("")
        self.terrain_progress = QProgressBar()
        self.terrain_progress.setRange(0, 1000)
        self.terrain_progress.setFixedWidth(220)
        self.terrain_progress.setTextVisible(False)
        self.terrain_stop = button("Stop terrain download", self.stop_terrain_fetch)
        terrain_lay.addWidget(self.terrain_status, 1)
        terrain_lay.addWidget(self.terrain_progress)
        terrain_lay.addWidget(self.terrain_stop)
        lay.addWidget(self.terrain_job_panel)
        self.terrain_job_panel.hide()
        self.terrain_progress.hide()
        self.terrain_stop.hide()

    @property
    def p(self):
        return self.win.p

    # ------------------------------------------------------------ state
    def get_state(self):
        return dict(side=self.tabs.index(), sel=self.sel, t=self.t, camera=self.view.camera_state(), speed=self.speed.value(),
                    row=self.strips.sel, signal=self.signal_b.isChecked(), glow=dict(self.glow.o), anim=self.anim)

    def set_state(self, s):
        self.playing = False
        self.sel, self.t = s.get("sel"), s.get("t", 0.0)
        self.framed = bool(s.get("camera"))
        if self.framed:
            self.view.set_camera(s["camera"])
        self.strips.sel = s.get("row", 0)
        self.signal_b.setChecked(s.get("signal", False))
        self.glow.o = {**Glow.OPT, **s.get("glow", {})}
        self.anim = s.get("anim", True)
        self.tabs.set(s.get("side", 1))

    def refresh(self):
        """Rebuild everything from the project."""
        self.view.restyle()
        if not self.framed:
            self.home()
        if self.sel and not self.p.item(self.sel):
            self.sel = None
        self.build()
        self.draw()
        self.keep_moving()

    def build(self):
        (self.build_site, self.build_objects, self.build_sim)[self.tabs.index()]()

    def on_tab(self, i):
        self.stack.setCurrentIndex(i)
        self.adding = self.brush = None
        self.timeline.setVisible(i == 2)
        if i != 2:
            self.playing = False
            self.timer.stop()
        self.build()
        self.draw()
        self.keep_moving()

    def home(self):
        self.framed = True
        its = [i.pos for i in self.p.items]
        if its:
            P = np.array(its)
            c, r = (P.min(0) + P.max(0)) / 2, max(np.linalg.norm(np.ptp(P, axis=0)), 200.0)
            self.view.look(c, r * 1.7, -60, 35)
        else:
            self.view.look([0, 0, 0], self.p.extent() * 2.6, -60, 40)

    def frame(self):
        it = self.p.item(self.sel)
        if it:
            m = self.p.model(it.model)
            self.view.look_at(it.position(self.t)[0], max(4 * m.size(), 4) if m else 60.0)

    def escape(self):
        self.adding = self.brush = None
        self.build()
        self.win.message("")

    def delete(self):
        it = self.p.item(self.sel)
        if it and self.tabs.index() == 1:
            self.win.begin("Remove " + it.name)
            self.p.items.remove(it)
            for r in self.p.items:
                r.listens = [k for k in r.listens if k != it.id]
            self.sel = None
            self.win.touch()
            self.refresh()

    # ------------------------------------------------------------ Site
    def build_site(self):
        P, s = self.site_panel, self.p.site
        P.reset()
        P.head("Range")

        def put(attr, rebuild=False):
            def f(v):
                self.win.begin("Change site", "site" + attr)
                setattr(self.p.site, attr, v)
                self.win.touch()
                if rebuild:
                    self.build_site()
                self.draw()
            return f
        P.field("Type", Choice([("Land", "land"), ("Sea", "sea"), ("Mixed: land and sea", "mixed")], s.kind, put("kind", True)))
        P.add(label("The air above is part of every range.", "muted"))
        if s.kind == "mixed":
            P.field("Shoreline, east", Number(s.coast, "km", 1e-3, digits=3, fn=put("coast")))
            P.field("Slope", Number(s.slope, "m per m", 1, .0001, 2, 4, fn=put("slope")))
            P.field("Land height", Number(s.land_height, "m", 1, 0, 9000, 1, fn=put("land_height")))
        if s.has_water():
            P.head("Water")
            P.field("Depth", Number(s.depth, "m", 1, 1, 1000, 1, fn=put("depth")))
            if not s.layers:
                P.field("Temperature", Number(s.water_temp, "°C", 1, 2, 30, 1, fn=put("water_temp")))
                P.field("Salinity", Number(s.salinity, "g/kg", 1, 25, 40, 1, fn=put("salinity")))
            P.add(check("Water changes with depth", bool(s.layers), lambda on: put("layers", True)(
                [[0.0, s.water_temp, s.salinity], [float(s.depth), max(2.0, s.water_temp - 4), s.salinity]] if on else [])))
            if s.layers:
                self.depth_table(P, s, put)
            P.add(label(f"Sound speed at the surface: {self.p.sound_speed():.0f} m/s", "muted"))
            P.add(check("Follow bent sound paths and echoes", s.rays, put("rays", True),
                        "Sound bends with temperature and depth, and returns from the surface and seabed. Slower. Without it, sound travels in straight lines"))
            if s.rays:
                P.field("Lost at each seabed echo", Number(s.bed_loss, "dB", 1, 0, 60, 1, fn=put("bed_loss")))
                P.add(label("This loss is your assumption. Sand returns more sound than mud.", "muted"))
            P.head("Sea surface and noise")
            P.field("Wind", Number(s.wind, "m/s", 1, 0, 40, 1, fn=put("wind")))
            P.field("Distant shipping", Choice([("None", 0.0), ("Light", .25), ("Medium", .5), ("Heavy", 1.0)], s.shipping, put("shipping")))
            P.add(label("Used for sonars whose noise is set to come from the sea.", "muted"))
        P.head("Weather")

        def sky(k, rebuild=False):
            def f(v):
                self.win.begin("Change weather", "weather" + k)
                self.p.site.weather = {**self.p.site.weather, **(v if isinstance(v, dict) else {k: v})}
                self.win.touch()
                if rebuild:
                    QTimer.singleShot(0, self.build_site)
            return f
        w = {**air.CLEAR, **s.weather}
        P.field("Air temperature", Number(w["temp"], "°C", 1, -60, 55, 1, fn=sky("temp")))
        P.field("Humidity", Number(w["humidity"], "%", 1, 0, 100, 0, fn=sky("humidity")))
        P.field("Rain", Number(w["rain"], "mm per hour", 1, 0, 200, 1, fn=sky("rain", True)))
        if w["rain"]:
            P.field("Rain falls from", Number(w["rain_top"], "m", 1, 0, 10_000, 0, fn=sky("rain_top")))
        own = w["fog"] not in [v for _, v in FOGS]
        P.field("Fog", Choice(FOGS + [("Own distance", "own")], "own" if own else w["fog"], lambda v: sky("fog", True)(500.0 if v == "own" else v)))
        if w["fog"]:
            if own:
                P.field("One can see", Number(w["fog"], "m", 1, 10, 10_000, 0, fn=sky("fog", True)))
            P.field("Fog reaches up to", Number(w["fog_top"], "m", 1, 1, 5000, 0, fn=sky("fog_top")))
        C = air.clouds()
        P.field("Clouds", Choice([("None", None)] + [(k, k) for k in C], w["cloud"],
                                 lambda k: sky("cloud", True)({"cloud": k, **{a: b for a, b in C[k].items() if a != "drops"}} if k else {"cloud": None})))
        if w["cloud"]:
            P.field("Clouds from", Number(w["cloud_base"], "m", 1, 0, 20_000, 0, fn=sky("cloud_base")))
            P.field("Clouds up to", Number(w["cloud_top"], "m", 1, 0, 20_000, 0, fn=sky("cloud_top")))
            P.field("Water in the cloud", Number(w["cloud_water"], "g/m³", 1, 0, 5, 3, fn=sky("cloud_water")))
            P.field("Sky covered", Number(w["cloud_cover"], "%", 1, 0, 100, 0, fn=sky("cloud_cover", True)))
        if w["fog"] or w["cloud"]:
            gaps = w["cloud"] and w["cloud_cover"] < air.CEILING
            P.add(label("Radar loses a little in fog and cloud, more at higher frequencies. Weapons that need to see the aircraft lose far more."
                        + (f" Below {air.CEILING:g}% cover, they are taken to see through the gaps." if gaps else ""), "muted"))
        P.head("Radar reflection")
        P.add(check("Add bounces off the ground" + (" and sea" if s.has_water() else ""), s.reflect, put("reflect", True),
                    "The bounce can strengthen the signal or cancel it"))
        if s.reflect:
            if s.kind != "sea":
                lib = library()
                P.field("Ground", Choice([(n, n) for n in sorted(lib) if n.endswith("(ITU)")], s.ground, put("ground")))
                P.field("Roughness", Number(s.rough, "m RMS", 1, 0, 100, 3, fn=put("rough")))
            if s.has_water():
                P.field("Wave height", Number(s.waves, "m", 1, 0, 20, 2, fn=put("waves")))
        P.head("Terrain map")
        if s.map:
            w, h = s.map.size()
            P.add(label(f"{s.map.name}: {dist_text(w)} by {dist_text(h)}, {s.map.z.min():.0f} to {s.map.z.max():.0f} m", "muted"))
            P.add(button("Remove map", lambda: self.set_map(None)))
        P.add(row(button("Import map…", self.import_map, "GeoTIFF, SRTM HGT, ESRI ASCII or a height image"),
                  button("Fetch by position…", self.fetch, "Download open elevation data for a latitude and longitude")))
        P.head("Shape the ground" if s.kind == "land" else "Shape the ground and seabed")
        bs = {}
        for k, n in (("raise", "Raise"), ("lower", "Lower"), ("flatten", "Flatten"), ("smooth", "Smooth")):
            b = button(n, lambda k=k: self.pick_brush(k, bs), checkable=True)
            b.setChecked(self.brush == k)
            bs[k] = b
        P.add(row(*bs.values()))
        if not hasattr(self, "brush_size"):
            self.brush_size, self.brush_height = 2000.0, 50.0
        P.field("Brush radius", Number(self.brush_size, "m", 1, 1, 200_000, 0, fn=lambda v: setattr(self, "brush_size", v)))
        P.field("Strength", Number(self.brush_height, "m", 1, .1, 2000, 1, fn=lambda v: setattr(self, "brush_height", v)))
        P.add(label("Choose a brush, then drag on the ground. Press Esc to put it down.", "muted"))
        if s.strokes:
            P.add(button("Clear all brush strokes", lambda: put("strokes", True)([])))

    def depth_table(self, P, s, put):
        """Depth, temperature and salinity, one row each."""
        def edit(i, j):
            def f(v):
                q = [list(x) for x in self.p.site.layers]
                q[i][j] = v
                put("layers", True)(sorted(q))
            return f
        for i, (d, t, g) in enumerate(s.layers):
            P.field(f"At {d:g} m", row(Number(d, "m", 1, 0, 11_000, 0, fn=edit(i, 0)), Number(t, "°C", 1, 2, 30, 1, fn=edit(i, 1)),
                                       Number(g, "g/kg", 1, 25, 40, 1, fn=edit(i, 2))))

        def more():
            d, t, g = self.p.site.layers[-1]
            put("layers", True)(self.p.site.layers + [[d + 50.0, t, g]])
        less = button("Remove last", lambda: put("layers", True)(self.p.site.layers[:-1]))
        less.setEnabled(len(s.layers) > 2)
        P.add(row(button("+ Depth", more), less))
        z = np.linspace(0, max(s.depth, s.layers[-1][0], 1), 80)
        q = XYPlot(150)
        q.setFixedHeight(180)
        q.set(z, [("Sound speed", speed_at(s, z), "s1", False)], "Depth, m", "Sound speed, m/s")
        P.add(q)

    def pick_brush(self, k, bs):
        self.brush = None if self.brush == k else k
        for n, b in bs.items():
            b.setChecked(n == self.brush)

    def set_map(self, m):
        self.win.begin("Change terrain map")
        self.p.site.map = m
        self.win.touch()
        if m is not None:
            self.view.look([0, 0, float(self.p.site.height(0, 0))], max(m.size()) * 1.5, -60, 35)
        self.build_site()
        self.draw()

    def install_map(self, m):
        if self.p.site.map is not None:
            b = QMessageBox.StandardButton
            a = QMessageBox.question(self, "Replace terrain map?",
                                     "Save the current project with its terrain map before replacing it?",
                                     b.Save | b.Discard | b.Cancel)
            if a == b.Cancel or (a == b.Save and not self.win.save()):
                return False
        self.set_map(m)
        return True

    def start_terrain_download(self, args):
        if self.terrain_job is not None:
            self.terrain_status.setText("A terrain download is already running")
            self.terrain_job_panel.show()
            return
        owner = self.p
        job = self.terrain_job = Job(lambda progress, stop: fetch_map(*args, progress=progress, stop=stop))
        self.terrain_status.setText("Downloading terrain…")
        self.terrain_job_panel.show()
        self.terrain_progress.setValue(0)
        self.terrain_progress.show()
        self.terrain_stop.show()
        job.progressed.connect(lambda x: self.terrain_progress.setValue(int(1000 * x)))

        def finish():
            if self.terrain_job is not job:
                return False
            self.terrain_job = None
            self.terrain_progress.hide()
            self.terrain_stop.hide()
            return True

        def done(m):
            if not finish() or job.stopped:
                return
            if self.win.p is not owner:
                self.terrain_status.setText("The project changed; the downloaded map was not applied.")
                return
            if self.install_map(m):
                self.terrain_job_panel.hide()
            else:
                self.terrain_status.setText("The existing terrain map was kept.")

        def failed(error):
            if finish():
                self.terrain_status.setText("Terrain download stopped" if job.stopped else f"Terrain download failed: {error}")

        job.finished_ok.connect(done)
        job.failed.connect(failed)
        job.start()

    def stop_terrain_fetch(self):
        if self.terrain_job is not None:
            self.terrain_job.stopped = True
            self.terrain_status.setText("Stopping terrain download…")

    def stop_terrain_before_leaving(self):
        job = self.terrain_job
        if job is None:
            return True
        self.stop_terrain_fetch()
        if not job.wait(10_000):
            return False
        if self.terrain_job is job:
            self.terrain_job = None
            self.terrain_job_panel.hide()
            self.terrain_progress.hide()
            self.terrain_stop.hide()
        return True

    def import_map(self):
        f, _ = QFileDialog.getOpenFileName(self, "Import map", documents(), "Maps (" + " ".join("*" + e for e in MAP_TYPES) + ")")
        if f:
            self.load_map(f)

    def load_map(self, f):
        try:
            self.install_map(read_map(f))
        except LookupError:
            d = QDialog(self)
            d.setWindowTitle("Size of the map")
            lay = QFormLayout(d)
            lay.addRow(label("This file does not say how big it is."))
            w, lo, hi = Number(10_000, "m", 1, 1, 1e6, 0), Number(0, "m", 1, -11000, 9000, 1), Number(500, "m", 1, -11000, 9000, 1)
            lay.addRow("Width on the ground", w)
            lay.addRow("Lowest point", lo)
            lay.addRow("Highest point", hi)
            b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            b.accepted.connect(d.accept)
            b.rejected.connect(d.reject)
            lay.addRow(b)
            if d.exec():
                try:
                    self.install_map(read_map(f, w.value(), lo.value(), hi.value()))
                except (ValueError, OSError) as e:
                    self.win.message(str(e), "error")
        except Exception as e:                         # damaged files fail in many ways
            self.win.message(f"The map could not be read: {e}", "error")

    def fetch(self):
        d = QDialog(self)
        d.setWindowTitle("Fetch terrain")
        lay = QFormLayout(d)
        lay.addRow(label("This downloads Copernicus elevation data from Amazon's open data store. Only the names of the "
                         "one-degree map squares are sent. Heights include buildings and trees. The default width covers "
                         "the full 612 km radius of the range grid; a large download may take a while."))
        settings = self.win.settings
        la = Number(float(settings.value("terrain/fetch_lat", 0)), "°", 1, -85, 85, 5)
        lo = Number(float(settings.value("terrain/fetch_lon", 0)), "°", 1, -180, 180, 5)
        sz = Number(float(settings.value("terrain/fetch_width_km", MAX_FETCH_WIDTH_M / 1000)), "km", 1, 1,
                    MAX_FETCH_WIDTH_M / 1000, 1)
        lay.addRow("Latitude (north is positive)", la)
        lay.addRow("Longitude (east is positive)", lo)
        lay.addRow("Width", sz)
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        b.addButton("Download", QDialogButtonBox.ButtonRole.AcceptRole)
        b.accepted.connect(d.accept)
        b.rejected.connect(d.reject)
        lay.addRow(b)
        if d.exec():
            a = la.value(), lo.value(), sz.value() * 1000
            settings.setValue("terrain/fetch_lat", a[0])
            settings.setValue("terrain/fetch_lon", a[1])
            settings.setValue("terrain/fetch_width_km", a[2] / 1000)
            self.start_terrain_download(a)

    # ------------------------------------------------------------ Objects
    def build_objects(self):
        P, p = self.obj_panel, self.p
        P.reset()
        water = p.site.has_water()
        P.add(row(button("+ Object", lambda: self.start_add("object")), button("+ Radar", lambda: self.start_add("radar"))))
        s = button("+ Sonar", lambda: self.start_add("sonar"))
        s.setVisible(water)
        P.add(row(s, button("+ Receiver", lambda: self.start_add("receiver"), "Listens from a different place than the radar or sonar"),
                  button("+ Defence", lambda: self.start_add("defence"), "Missiles, a turret or a laser, alerted by the radars on the range")))
        if self.adding:
            P.add(label(f"Click on the grid to place the {self.adding}. Esc cancels.", "warn"))
        lw = QListWidget()
        lw.setFixedHeight(min(190, 34 + 30 * max(2, len(p.items))))
        for it in p.items:
            w = QListWidgetItem(it.name)
            w.setData(Qt.ItemDataRole.UserRole, it.id)
            lw.addItem(w)
            if it.id == self.sel:
                lw.setCurrentItem(w)
        lw.itemSelectionChanged.connect(lambda: self.select(lw.currentItem().data(Qt.ItemDataRole.UserRole) if lw.currentItem() else None))
        P.add(lw)
        it = p.item(self.sel)
        if it is None:
            P.add(label("Nothing is selected. Click an item in the list or on the grid." if p.items
                        else "The range is empty. Add an object and a radar to begin.", "muted"))
            return

        def put(attr, rebuild=False):
            def f(v):
                self.win.begin("Change " + it.name, f"{it.id}{attr}")
                setattr(p.item(it.id), attr, v)
                self.changed(rebuild)
            return f

        def pos(i):
            def f(v):
                self.win.begin("Move " + it.name, f"{it.id}pos{i}")
                q = p.item(it.id)
                q.pos[i] = v
                self.keep_inside(q)
                self.changed()
            return f

        def path(k, rebuild=False):
            def f(v):
                self.win.begin("Change path", f"{it.id}path{k}")
                p.item(it.id).path[k] = v
                self.changed(rebuild)
            return f
        name = QLineEdit(it.name)
        name.editingFinished.connect(lambda: name.text() and name.text() != it.name and put("name", True)(name.text()))
        P.field("Name", name)
        if it.kind == "object":
            P.field("Model", Choice([(m.name, m.id) for m in p.models], it.model, put("model", True)))
            P.add(row(button("Edit model", lambda: self.win.edit_model(it.model), "Open this shape in the Model tab"),
                      button("Zoom to it", self.frame, "F")))
        else:
            P.add(button("Zoom to it", self.frame, "F"))
        if it.kind == "object":
            self.mission_fields(P, it)
        P.head("Position")
        P.field("East", Number(it.pos[0], "m", 1, digits=2, fn=pos(0)))
        P.field("North", Number(it.pos[1], "m", 1, digits=2, fn=pos(1)))
        P.field("Height above sea", Number(it.pos[2], "m", 1, -11000, 100_000, 2, fn=pos(2)))
        g = float(p.site.height(it.pos[0], it.pos[1]))
        P.add(label(f"The ground here is at {g:.1f} m." if not (water and g < 0) else f"The water here is {-g:.0f} m deep.", "muted"))
        if it.kind == "object":
            P.field("Heading", Number(it.heading, "°", 1, -360, 360, 1, fn=put("heading")))
            P.field("Pitch", Number(it.pitch, "°", 1, -90, 90, 1, fn=put("pitch")))
            P.field("Roll", Number(it.roll, "°", 1, -180, 180, 1, fn=put("roll")))

            def spin(k, rebuild=False):
                def f(v):
                    self.win.begin("Change spin", f"{it.id}spin{k}")
                    q = p.item(it.id)
                    q.spin = {**q.spin, k: v, **({"rpm": 10.0} if k == "axis" and not q.spin["rpm"] else {})}
                    self.changed(rebuild)
                return f
            P.field("Spin", Choice([("None", "none"), ("Flat turn", "yaw"), ("Roll", "roll"), ("Tumble", "pitch")], it.spin["axis"], spin("axis", True)))
            if it.spin["axis"] != "none":
                P.field("Turns per minute", Number(it.spin["rpm"], "", 1, -100_000, 100_000, 2, fn=spin("rpm")))
        P.head("Path")
        k = it.path["kind"]
        P.field("Movement", Choice([("Still", "still"), ("Constant speed", "constant"), ("Waypoints", "waypoints")], k, path("kind", True)))
        if k == "constant":
            P.field("Speed", Number(it.path["speed"], "m/s", 1, 0, 20_000, 2, fn=path("speed")))
            P.field("Course", Number(it.path["course"], "° from north", 1, -360, 360, 1, fn=path("course")))
            P.field("Climb", Number(it.path["climb"], "m/s", 1, -5000, 5000, 2, fn=path("climb")))
        elif k == "waypoints":
            self.waypoints(P, it)
        fails, notes = self.heat_check(it)
        for f in fails:
            P.add(label(f.text() + ".", "warn"))
        if notes:
            P.add(label("Heat in fast flight: " + ". ".join(notes) + ".", "muted"))
        if it.kind not in ("object", "defence"):
            self.sensor_fields(P, it, put)
        if it.kind in ("defence", "radar") or (it.kind == "receiver" and any(e.kind == "radar" for e in p.emitters())):
            self.answer_fields(P, it, put)
        P.add(button("Remove from range", self.delete, "Delete"))

    def mission_fields(self, P, it):
        """Height and speed of a documented flight."""
        M = defence.missions()
        here = next((k for k, v in M.items() if any(f["aircraft"] == it.mission for f in v)), None)
        P.head("Mission")

        def fly(name):
            self.win.begin("Change mission")
            q = self.p.item(it.id)
            q.mission = name
            f = next((f for v in M.values() for f in v if f["aircraft"] == name), None)
            if f:
                low = float(self.p.site.surface(q.pos[0], q.pos[1])) if f["height"] < 1000 else 0.0       # low flights follow the ground
                q.pos[2] = low + f["height"]
                if q.path["kind"] == "waypoints" and q.path["points"]:
                    q.path["points"] = [[a, b, (float(self.p.site.surface(a, b)) if f["height"] < 1000 else 0.0) + f["height"], f["speed"]] for a, b, *_ in q.path["points"]]
                else:
                    if q.path["kind"] != "constant":
                        q.path["course"], q.heading = q.heading, 0.0
                    q.path = {**q.path, "kind": "constant", "speed": f["speed"], "climb": 0.0}
            self.changed(True)
        P.field("Kind", Choice([("None", None)] + [(k, k) for k in M], here, lambda k: fly(M[k][0]["aircraft"] if k else None)))
        if here:
            P.field("Flown like", Choice([(f"{f['aircraft']}, {f['country']}", f["aircraft"]) for f in M[here]], it.mission, fly))
            f = next(f for f in M[here] if f["aircraft"] == it.mission)
            P.add(label(f"{f['aircraft']}: {f['height']:,.0f} m{' above the ground' if f['height'] < 1000 else ''} at {f['speed']:.0f} m/s. "
                        + (f"The {' and '.join(f['guess'])} {'are guesses' if len(f['guess']) > 1 else 'is a guess'}." if f["guess"] else "Both are published.")
                        + " It flies in no-contact mode: it sends nothing, and its bomb bays stay closed.", "muted"))

    def answer_fields(self, P, it, put):
        """The weapon that answers an alert, and how far it reaches."""
        S, gun = defence.systems(), it.kind == "defence"
        P.head("Weapon" if gun else "Answered by")
        s = S.get(it.system)
        if gun:
            P.field("Class", Choice([(n, k) for k, n in defence.CLASSES.items()], s.kind if s else None, lambda k: put("system", True)(defence.first(k))))
            names = [(f"{x.name}, {x.country}", x.name) for x in S.values() if s is None or x.kind == s.kind]
        else:
            names = [("Nothing", None)] + [(f"{x.name}, {x.country}", x.name) for x in S.values()]
        P.field("System", Choice(names, it.system, put("system", True)))
        R, s = defence.reach_of(it)
        if s is None:
            return
        P.field("Range from", Choice([("The system's figure", False), ("Typed value", True)], it.reach is not None, lambda v: put("reach", True)(s.reach if v else None)))
        if it.reach is not None:
            P.field("Range", Number(it.reach, "km", 1e-3, .01, 1000, 2, fn=put("reach", True)))
        else:
            P.add(label(f"{s.text()}: {R / 1000:g} km." if s.guess else s.text() + ".", "warn" if s.guess else "muted"))
        P.field("Ready shots from", Choice([("The system's figure", False), ("Typed value", True)], it.rounds is not None,
                                           lambda v: put("rounds", True)((s.ready or 1) if v else None)))
        if it.rounds is not None:
            P.field("Ready shots", Number(it.rounds, "", 1, 0, 100_000, 0, fn=lambda v: put("rounds")(int(v))))
        guess = lambda k: " (educated guess)" if k in s.estimated else ""
        P.add(label(". ".join([
            f"Reacts in {s.reaction:g} s{guess('reaction')}" if s.reaction is not None else "Reaction time not known: taken as instant",
            "Its shot arrives at once" if s.guidance == "laser" else f"Its shot flies at {s.flies:,.0f} m/s{guess('speed')}" if s.flies else "Shot speed not known: taken as instant",
            "No ammunition count known: it never runs out" if it.rounds is None and s.ready is None else
            f"{it.rounds if it.rounds is not None else s.ready} shots ready{'' if it.rounds is not None else guess('ready')}"
            + (f", {s.between:g} s apart{guess('between')}" if s.between else ""),
            f"A shot that arrives destroys the aircraft {100 * s.kill:.0f}% of the time" if s.kill is not None else "Every shot that arrives destroys the aircraft"])
            + "." + (" Aimed by hand." if s.manual else ""), "muted"))
        o = self.ring_object()
        more = [defence.GUIDES[s.guidance]]
        if s.ceiling is not None:
            more.append(f"It reaches up to {s.ceiling / 1000:g} km high")
        if o is not None:
            h = o.position(self.now())[0, 2]
            r = self.reach_now(it, h)
            more.append(f"In this weather it can answer {o.name}, at {h:,.0f} m, from {dist_text(r)} away" if r else f"It cannot reach {o.name}, at {h:,.0f} m")
        P.add(label(". ".join(more) + ".", "muted"))

    def ring_object(self):
        """The object the response rings are drawn for: the one in the chosen strip, or selected, or the first."""
        x = self.current()[0] if self.tabs.index() == 2 else None
        o = self.p.item(x["object"]) if x else self.p.item(self.sel)
        return o if o is not None and o.kind == "object" else next((o for o in self.p.items if o.kind == "object"), None)

    def alert_limit(self, it):
        """Furthest distance in m at which a radar can give this item an alert, measured from the item. None for a defence."""
        if it.kind == "radar":
            return it.limit
        if it.kind == "receiver":
            return max((e.limit for e in self.p.emitters() if e.kind == "radar" and (not it.listens or e.id in it.listens)), default=None)

    def reach_now(self, it, height):
        return defence.ring(it, self.p.site.weather, height, float(self.p.site.surface(it.pos[0], it.pos[1])), self.alert_limit(it))

    def ring_states(self):
        """{item: state number} now, the most serious over all objects. Empty without up-to-date results."""
        r = self.result()
        if self.tabs.index() != 2 or not r or self.stale():
            return {}
        i, out = int(np.argmin(np.abs(np.asarray(r["t"]) - self.t))), {}
        for a in r.get("answers", []):
            k = int(a["state"][i])
            out[a["item"]] = max(k, out.get(a["item"], k), key=RANK.__getitem__)
        return out

    # PARKED: flight envelopes need engine thrust and trim, which are out of scope; kept for reimplementation. Called from build_objects (warnings under the path) and draw (red path parts), as below.
    # def flight_check(self, it):
    #     """(parts of the path that the Wind Tunnel figures say it cannot fly, whether those figures are out of date)."""
    #     m = self.p.model(it.model) if it.kind == "object" and it.path["kind"] != "still" else None
    #     env = self.p.results.get("envelopes", {}).get(str(it.model)) if m else None
    #     if not env:
    #         return [], False
    #     if env["key"] != tunnel.envelope_key(m):
    #         return [], True
    #     return flight.path_problems(it, env, self.p.sim["duration"], env["hover"]), False
    # In draw(), after the path line:
    # for k, (a, b, why) in enumerate(self.flight_check(it)[0]):
    #     Q = it.position(np.linspace(a, max(b, a + 1e-3), 60))
    #     v.lines(f"path{it.id}bad{k}", Q, np.c_[np.arange(59), np.arange(1, 60)], "error", 5, 1)
    #     v.label(f"path{it.id}why{k}", Q[30], f"Cannot fly this: {why}", "error")
    # In build_objects(), after the path fields:
    # bad, old = self.flight_check(it)
    # for a, b, why in bad:
    #     P.add(label(f"From {a:.0f} to {b:.0f} s it cannot fly this path: {why}.", "warn"))
    # if old:
    #     P.add(label("The shape or its flight settings changed since the Wind Tunnel checked what it can fly, so this path is not checked.", "warn"))

    def heat_check(self, it):
        """(layer failures along the path, what could not be checked). Kept until the path, the model or a material changes."""
        m = self.p.model(it.model) if it.kind == "object" else None
        if m is None or not hot.flies(it) or not self.p.calc.get("heat", True):
            return [], []
        key = (json.dumps([it.pos, it.path, self.p.sim["duration"]]), id(m), tuple(map(id, self.p.materials.values())))
        if self._hot.get(it.id, (None,))[0] != key:
            X = it.position(np.linspace(0, self.p.sim["duration"], 60))
            wet = self.p.site.has_water() and (X[:, 2] < 0).all()
            self._hot[it.id] = (key, ([], []) if wet else hot.problems(it, m, self.p.mats(), self.p.sim["duration"]), m)
        fails, notes = self._hot[it.id][1]
        fast = hot.path_speed(it, np.linspace(0, self.p.sim["duration"], 60)).max() > 150
        return fails, notes if fast or fails else []               # slower air warms the skin by less than about 11 degrees

    HEIGHTS = [("Above sea level", "sea"), ("Above the start", "relative"), ("Above the ground", "terrain")]

    def waypoints(self, P, it):
        def edit(i, j):
            def f(v):
                self.win.begin("Change waypoint", f"{it.id}w{i}{j}")
                self.p.item(it.id).path["points"][i][j] = v
                self.changed()
            return f

        def leg(i, k, rebuild=True):
            def f(v):
                self.win.begin("Change leg", f"{it.id}l{i}{k}")
                q = self.p.item(it.id)
                q.path["legs"] = route.legs_of(q.path)
                q.path["legs"][i][k] = v
                if k == "shape" and v == "line":
                    q.path["legs"][i].update(h1=None, h2=None)
                self.changed(rebuild)
            return f
        legs = route.legs_of(it.path)
        for i, (w, g) in enumerate(zip(it.path["points"], legs)):
            P.field(f"{i + 1}. East, north", row(Number(w[0], "m", digits=0, fn=edit(i, 0)), Number(w[1], "m", digits=0, fn=edit(i, 1))))
            P.field("Height, speed", row(Number(w[2], "m", digits=0, fn=edit(i, 2)), Number(w[3], "m/s", lo=.01, digits=1, fn=edit(i, 3))))
            P.field("Leg to it", row(Choice([("Line", "line"), ("Spline", "spline")], g["shape"], leg(i, "shape")),
                                     Choice(self.HEIGHTS, g["mode"], leg(i, "mode"))))
            if g["shape"] == "spline" and (g["h1"] is not None or g["h2"] is not None):
                P.add(button("Smooth handles", lambda i=i: (leg(i, "h1", False)(None), leg(i, "h2")(None)),
                             "Place this leg's handles so the route runs on smoothly"))
        if any(g["shape"] == "spline" for g in legs):
            P.add(label("Drag the round handles on the map to bend a spline leg, or the waypoints to move them.", "muted"))
        if it.path["points"]:
            P.add(label("Height means what the leg's choice says: above sea level, above where the route starts, or a clearance "
                        "held over the ground. After the last waypoint the route goes on straight along its last direction.", "muted"))

        def drop():
            self.win.begin("Remove waypoint")
            q = self.p.item(it.id)
            q.path["points"].pop()
            if q.path.get("legs"):
                q.path["legs"] = q.path["legs"][:len(q.path["points"])]
            self.changed(True)
        b = button("Remove last", drop)
        b.setEnabled(bool(it.path["points"]))
        P.add(row(button("+ Waypoint", lambda: self.start_add("waypoint"), "Then click on the grid"), b))

    def sensor_fields(self, P, it, put):
        p = self.p
        if it.emitter():
            sonar = it.kind == "sonar"
            P.head("Radar" if not sonar else "Sonar")
            k, u = (1e-3, "kHz") if sonar else (1e-9, "GHz")

            def use(n):
                self.win.begin("Change type")
                q = p.item(it.id)
                if n:
                    apply_preset(q, n)
                else:
                    q.preset = None
                self.keep_inside(q)
                self.changed(True)
            P.field("Type", Choice([(x["name"], x["name"]) for x in presets() if x["kind"] == it.kind] + [("Custom", None)], it.preset, use))
            known = next((x for x in presets() if x["name"] == it.preset), None)
            if known:
                P.add(label(f"Range shown: {known['meaning'][0].lower() + known['meaning'][1:]}.", "muted"))

            def freq(v):
                self.win.begin("Change frequency", f"{it.id}f")
                p.item(it.id).freq = v
                self.changed(True)
            P.field("Frequency", Number(it.freq, u, k, .01 if sonar else .05, 2000 if sonar else 300, 4, fn=freq))
            w = p.wavelength(it)
            P.add(label(f"Wavelength: {w * 1000:.4g} mm", "muted"))
            lim = next((x["limit"] for x in presets() if x["name"] == it.preset), 1e6)
            P.field("Range limit", Number(it.limit, "km", 1e-3, .01, lim / 1000, 3, fn=put("limit", True)))
            if not sonar:
                P.field("Polarization", Choice([("Vertical", "V"), ("Horizontal", "H")], it.pol, put("pol")))
        else:
            P.head("Listens to")
            for e in p.emitters():
                def on(v, e=e):
                    self.win.begin("Change receiver")
                    q = p.item(it.id)
                    cur = set(q.listens or [x.id for x in p.emitters()])
                    cur = cur | {e.id} if v else cur - {e.id}
                    q.listens = sorted(cur) or [-1]
                    self.changed()
                P.add(check(e.name, not it.listens or e.id in it.listens, on))
            P.head("Receiver")
            P.field("Noise", Number(it.noise, "dB", 1, -60, 100, 1, fn=put("noise"))).setToolTip(
                "How much noisier this receiver is than the one built into the radar or sonar. Below 0 it is quieter")
            P.add(label("Noise is compared with the sender's own receiver.", "muted"))
            if any(e.kind == "radar" for e in p.emitters()):
                P.field("Polarization", Choice([("Same as the radar", "same"), ("Vertical", "V"), ("Horizontal", "H")], it.rx_pol, put("rx_pol")))
        P.head("Beam")
        P.field("Pointing", Choice([("Follows the object", "track"), ("Fixed", "fixed"), ("Rotating", "rotate")], it.aim, put("aim", True)))
        if it.aim == "fixed":
            P.field("Bearing", Number(it.bearing, "° from north", 1, -360, 360, 1, fn=put("bearing")))
        if it.aim != "track":
            P.field("Elevation", Number(it.elevation, "°", 1, -90, 90, 1, fn=put("elevation")))
        if it.aim == "rotate":
            P.field("Turns per minute", Number(it.rpm, "", 1, .1, 600, 1, fn=put("rpm")))
        P.field("Width", Number(it.beam_az, "°", 1, .05, 360, 2, fn=put("beam_az")))
        P.field("Height", Number(it.beam_el, "°", 1, .05, 180, 2, fn=put("beam_el")))
        if it.emitter():
            self.sens_fields(P, it)

    def sens_fields(self, P, it):
        sonar, S = it.kind == "sonar", it.sens
        P.head("Sensitivity")

        def mode(m):
            self.win.begin("Change sensitivity")
            q = self.p.item(it.id)
            if m == "range":
                q.sens = dict(mode="range", range_m=q.limit / 1.1, ref=1.0)
            elif sonar:
                q.sens = dict(mode="power", source_db=210.0, noise_db=60.0)
            else:
                q.sens = dict(mode="power", power_w=25e3, gain_db=30.0, bandwidth_hz=1e6, noise_fig_db=5.0, loss_db=6.0, pulses=1)
            self.changed(True)
        P.field("From", Choice([("Published range", "range"), ("Typed values", "power")], S["mode"], mode))

        def put(k):
            def f(v):
                self.win.begin("Change sensitivity", f"{it.id}s{k}")
                self.p.item(it.id).sens[k] = v
                self.changed()
            return f
        if S["mode"] == "range":
            P.field("Just detects", Number(S["ref"], "dB target" if sonar else "m² target", 1, -100 if sonar else 1e-6, 1e6, 4, fn=put("ref")))
            P.field("At", Number(S["range_m"], "km", 1e-3, .001, 1000, 3, fn=put("range_m")))
            P.add(label("This is an assumption. Published ranges rarely state the target they apply to.", "muted"))
        elif sonar:
            P.field("Source level", Number(S["source_db"], "dB", 1, 0, 260, 1, fn=put("source_db")))
            P.field("Noise", Choice([("Typed value", False), ("From the sea", True)], bool(S.get("sea_noise")),
                                    lambda v: (put("sea_noise")(v), QTimer.singleShot(0, self.build))))
            if S.get("sea_noise"):
                P.field("Bandwidth", Number(S.get("bandwidth_hz", 100.0), "Hz", 1, .01, 1e6, 2,
                                            fn=lambda v: (put("bandwidth_hz")(v), QTimer.singleShot(0, self.build))))
                n = noise_in_beam(it.freq, S.get("bandwidth_hz", 100.0), it.beam_az, it.beam_el, self.p.site.wind, self.p.site.shipping)
                P.add(label(f"{n:.0f} dB in the beam, from the wind and shipping on the Site tab. The ship's own noise is not included.", "muted"))
            else:
                P.field("Noise in the beam", Number(S["noise_db"], "dB", 1, -50, 200, 1, fn=put("noise_db")))
        else:
            P.field("Peak power", Number(S["power_w"], "kW", 1e-3, 1e-6, 1e5, 4, fn=put("power_w")))
            P.field("Antenna gain", Number(S["gain_db"], "dB", 1, 0, 70, 1, fn=put("gain_db")))
            P.field("Bandwidth", Number(S["bandwidth_hz"], "MHz", 1e-6, 1e-5, 1e4, 4, fn=put("bandwidth_hz")))
            P.field("Noise figure", Number(S["noise_fig_db"], "dB", 1, 0, 40, 1, fn=put("noise_fig_db")))
            P.field("Losses", Number(S["loss_db"], "dB", 1, 0, 60, 1, fn=put("loss_db")))
            P.field("Pulses added", Number(S["pulses"], "", 1, 1, 10000, 0, fn=put("pulses")))
            P.add(label("These are starting values, not figures for a real system.", "muted"))

    def changed(self, rebuild=False):
        self.p.refresh_routes()
        self.win.touch()
        if rebuild:
            QTimer.singleShot(0, self.build)          # the control that sent the change is still running
        self.draw()

    def keep_inside(self, it):
        e = self.p.extent()
        if it.emitter() or max(abs(it.pos[0]), abs(it.pos[1])) <= e:
            return
        it.pos[0], it.pos[1] = float(np.clip(it.pos[0], -e, e)), float(np.clip(it.pos[1], -e, e))
        self.win.message("Kept inside the grid, which ends at the longest range limit in use")

    def start_add(self, kind):
        if kind == "object" and not self.p.models:
            self.win.message("There is no model yet. Make or import one in the Model tab first", "warn")
            self.win.show_tab(1)
            return
        self.adding = kind
        self.win.message("Click on the grid")
        if kind != "waypoint":
            self.build_objects()

    def select(self, i):
        if i != self.sel:
            self.sel = i
            QTimer.singleShot(0, self.build)
            self.draw_items()
            self.view.redraw()

    # ------------------------------------------------------------ Simulate
    def build_sim(self):
        P, p = self.sim_panel, self.p
        P.reset()

        def put(k, conv=float):
            def f(v):
                self.win.begin("Change simulation", "sim" + k)
                p.sim[k] = conv(v)
                self.win.touch()
                self.update_strips()
            return f
        self.run_b = P.add(button("Run", self.run, "Calculate the whole path", primary=True))
        P.field("Length", Number(p.sim["duration"], "s", 1, 1, 36000, 1, fn=put("duration")))
        P.field("Steps", Number(p.sim["samples"], "", 1, 2, 2000, 0, fn=put("samples", int)))
        P.head("Now")
        self.readout = P.add(label("", wrap=True))
        P.head("Key")
        self.key = P.add(_Key())
        if any(i.kind in ("radar", "defence") for i in p.items):
            P.add(label("Dashed ring: the furthest a radar can detect. Solid ring: where a weapon can answer.<br>"
                        + "<br>".join(f"<span style='color:{theme.c(RING[k])}'>●</span> <b>{s}</b>: {RING_TEXT[k]}" for k, s in enumerate(defence.STATES))))
        self.glow.build(P)
        P.head("Assumptions and warnings")
        self.notes = P.add(label("", "muted"))
        P.add(label("Objects and terrain are locked while this tab is open.", "muted"))
        self.update_strips()

    def result(self):
        r = self.p.results.get("sim")
        return r["data"] if r else None

    def stale(self):
        r = self.p.results.get("sim")
        return bool(r) and r["key"] != self.p.fingerprint()

    def run(self):
        q = self.p.snapshot()
        key = q.fingerprint()

        def done(r):
            self.p.results["sim"] = dict(key=key, data=r)
            self.win.dirty = True
            self.update_strips()
            self.draw()
            self.win.message("Simulation finished")
        self.win.start(lambda prog, stop: simulate.run(q, prog, stop), done, "Simulating")

    def update_strips(self):
        r = self.result()
        rows, self.shown = [], []            # results whose items still exist, in the order of the strips
        if r:
            for x in r["rows"]:
                n = [self.p.item(x[k]) for k in ("emitter", "receiver", "object")]
                if None in n:
                    continue
                e, c, o = n
                self.shown.append(x)
                rows.append((f"{e.name}" + (f" → {c.name}" if c is not e else "") + f": {o.name}", np.asarray(x["state"])))
        self.strips.sel = min(self.strips.sel, max(0, len(rows) - 1))
        self.strips.stale = self.stale()
        self.strips.set(rows, np.asarray(r["t"]) if r else np.array([0, 1.]))
        if self.tabs.index() == 2 and hasattr(self, "notes"):
            w = list(r["warnings"]) if r else []
            if self.strips.stale:
                w.insert(0, "Out of date: the scene has changed. Press Run again.")
            self.notes.setText("\n\n".join(w) or "None")
        self.update_signal()
        self.set_time(min(self.t, self.p.sim["duration"]))

    def update_signal(self):
        """The chosen strip's signal over the whole run, above or below what can be detected."""
        x, _ = self.current()
        self.signal_b.setVisible(x is not None)
        if x is not None and len(x["margin"]) > 1:
            self.signal.setVisible(self.signal_b.isChecked())
            self.signal.set(np.asarray(self.result()["t"]), [("Signal", x["margin"], "s1", False)], "Time, s",
                            "Signal above the detection level, dB", floor=90, level=(0.0, "Just detected"))
            self.signal.setToolTip("Drag to move through time")
        else:
            self.signal.hide()

    def current(self):
        """(row, sample index) for the chosen strip, if the results are usable."""
        r = self.result()
        if not r or self.strips.sel >= len(self.shown):
            return None, 0
        return self.shown[self.strips.sel], int(np.argmin(np.abs(np.asarray(r["t"]) - self.t)))

    def update_readout(self):
        if self.tabs.index() != 2 or not hasattr(self, "readout"):
            return
        x, i = self.current()
        if x is None:
            self.readout.setText("No results yet.")
            return
        s = int(x["state"][i])
        self.key.set(s)
        lines = [f"<b>{self.strips.rows[self.strips.sel][0]}</b>", f"<b>{simulate.STATES[s]}</b>"]
        if s != simulate.NO_PATH:
            v = x["sigma"][i]
            lv = f"Target strength: {dbsm(v / 4 / np.pi):.1f} dB" if x["sonar"] else f"RCS: {dbsm(v):.1f} dBsm ({v:.3g} m²)"
            lines += [f"Distance: {dist_text(x['rt'][i])}", lv, f"Margin: {x['margin'][i]:+.1f} dB",
                      f"Chance of detection: {100 * x['chance'][i]:.0f}%", f"Doppler shift: {x['doppler'][i]:+,.1f} Hz",
                      *([f"Doppler spread from spin: ±{x['spread'][i]:,.1f} Hz"] if "spread" in x else []),
                      f"Echo delay: {x['delay'][i]:.3g} s" if x["sonar"] else f"Echo delay: {x['delay'][i] * 1e6:.4g} µs"]
        for a in self.result().get("answers", []):
            it = self.p.item(a["item"])
            if a["object"] == x["object"] and it is not None and (it.kind == "defence" or it.id == x["receiver"]):
                when = "no alert" if a["alert"] is None else f"alert at {a['alert']:.0f} s, " + (
                    "never within reach" if a["reached"] is None else f"within reach at {a['reached']:.0f} s") + (
                    "" if a["reached"] is None else f", no shot: {a['why']}" if a.get("hit") is None
                    else f", fired at {a['launch']:.1f} s, met at {a['hit']:.1f} s" + (
                        f", {len(a['shots'])} shots" if len(a.get("shots", [])) > 1 else "") + f", {100 * a.get('chance', 1):.0f}% chance destroyed")
                lines.append(f"{it.name}, {it.system or 'typed range'}: {when}" if it.kind == "defence" else f"Answered by {it.system or 'typed range'}: {when}")
        h = next((h for h in self.result().get("heat", []) if h["object"] == x["object"]), None)
        if h is not None and np.isfinite(h["hottest"][i]):
            lines.append(f"Hottest skin: {h['hottest'][i]:.0f} °C")
            lines += [f"<b>Failed:</b> {f['layer']} {hot.KINDS[f['kind']]}, after {f['time']:.0f} s" for f in h["failures"] if f["time"] <= self.t]
        self.readout.setText("<br>".join(lines))

    def toggle_play(self):
        if self.tabs.index() != 2:
            return
        self.playing = not self.playing
        if self.playing and self.t >= self.p.sim["duration"]:
            self.t = 0
        self.play_b.setText("⏸ Pause" if self.playing else "▶ Play")
        self.timer.start() if self.playing else self.timer.stop()

    def tick(self):
        t = self.t + .033 * self.speed.value()
        if t >= self.p.sim["duration"]:
            t = self.p.sim["duration"]
            self.toggle_play()
        self.set_time(t)

    def set_time(self, t, from_slider=False):
        d = self.p.sim["duration"]
        self.t = float(np.clip(t, 0, d))
        if not from_slider:
            self.slider.blockSignals(True)
            self.slider.setValue(int(self.t / d * 1000))
            self.slider.blockSignals(False)
        f = lambda s: f"{int(s) // 60:02d}:{int(s) % 60:02d}"
        self.clock.setText(f"{f(self.t)} / {f(d)}")
        self.strips.now = self.t
        self.strips.update()
        self.signal.mark = self.t
        self.signal.update()
        self.update_readout()
        self.glow.follow()
        self.place_items()
        self.draw_signals()
        self.draw_weather()
        self.view.redraw()

    # ------------------------------------------------------------ animation
    def anim_time(self):
        """Time that drives the animations: the range time in the Simulate tab, a running clock elsewhere."""
        return self.t if self.tabs.index() == 2 else self.idle_s

    def keep_moving(self):
        """Run the idle clock while this tab shows Site or Objects, and something on the range moves."""
        moves = any(i.kind in ("radar", "receiver", "sonar", "defence") for i in self.p.items) or self.p.site.weather.get("rain") \
            or self.p.site.weather.get("cloud")
        if self.anim and moves and self.tabs.index() != 2 and self.isVisible():
            self.idle.start()
        else:
            self.idle.stop()

    def idle_tick(self):
        if not self.isVisible() or self.tabs.index() == 2 or not self.anim:
            self.idle.stop()
            return
        self.idle_s += self.idle.interval() / 1000
        self.place_items()
        self.draw_effects()
        self.draw_weather()
        self.view.redraw()

    def toggle_animation(self):
        self.anim = not self.anim
        self.keep_moving()
        self.draw()

    def aim_of(self, e, rows=()):
        """(bearing, elevation) in degrees of an emitter's beam now."""
        t, up = self.anim_time(), e.elevation
        if e.aim == "rotate":
            return (e.bearing + e.rpm * 6 * t) % 360, up
        if e.aim == "fixed":
            return e.bearing + (e.headings(self.now())[0] - e.heading if e.path["kind"] != "still" else 0), up
        o = next((self.p.item(x["object"]) for x, _ in rows), None) or next((o for o in self.p.items if o.kind == "object"), None)
        if o is None:
            return e.bearing, up
        d = o.position(self.now())[0] - e.position(self.now())[0]
        return effects.bearing(d), float(np.degrees(np.arctan2(d[2], np.hypot(d[0], d[1]))))

    def facing(self, it):
        """Bearing a marker faces: a radar along its beam, a defence at what it has detected, or sweeping while it waits."""
        if it.kind == "radar":
            return self.aim_of(it)[0]
        if it.kind != "defence":
            return it.heading
        t, r = self.now(), self.result()
        if r and not self.stale():
            for a in r.get("answers", []):
                if a["item"] == it.id and a["reached"] is not None and t >= a["reached"] and (a.get("hit") is None or t < a["hit"] + effects.BURST):
                    o = self.p.item(a["object"])
                    if o is not None:
                        aim = a["at"] if a.get("at") is not None and t >= (a.get("launch") or 0) else o.position(t)[0]
                        return effects.bearing(np.asarray(aim) - it.position(t)[0])
        return it.heading + (25 * np.sin(2 * np.pi * self.anim_time() / 8) if self.anim else 0)

    def draw_effects(self):
        """Listening rings, sonar pings, shots in flight and bursts."""
        v, t, now = self.view, self.anim_time(), self.now()
        v.remove("fx")
        hearing = set()
        r = self.result() if self.tabs.index() == 2 and not self.stale() else None
        if r:
            i = int(np.argmin(np.abs(np.asarray(r["t"]) - now)))
            hearing = {x["receiver"] for x in r["rows"] if int(x["state"][i]) == simulate.DETECTED}
        if self.anim or self.tabs.index() == 2:
            for it in self.p.items:
                if it.kind not in ("receiver", "sonar") or it.id not in self._size:
                    continue
                s, P = self._size[it.id], it.position(now)[0]
                sonar = it.kind == "sonar"
                for k, f in enumerate(effects.rings(t, effects.SONAR_PING if sonar else effects.PING)):
                    V, S = effects.circle(P + [0, 0, .5 * s], s * (.6 + (4 if sonar else 2.4) * f))
                    col = "outside" if sonar else "detected" if it.id in hearing else "muted"
                    v.lines(f"fxring{it.id}_{k}", V, S, col, 2, .8 * (1 - f))
        if not r:
            return
        for a in r.get("answers", []):
            it = self.p.item(a["item"])
            if it is None or a.get("hit") is None:
                continue
            k, s = f"{it.id}_{a['object']}", defence.reach_of(it)[1]
            laser = s is not None and s.guidance == "laser"
            for j, x in enumerate(a.get("shots") or [a]):
                q = f"{k}_{j}"
                if laser and x["hit"] <= now < x["hit"] + effects.BEAM:
                    v.lines(f"fxbeam{q}", np.array([it.position(now)[0], x["at"]]), [[0, 1]], "error", 3, 1, front=True)
                go = effects.shot(x, now, it.position(x["launch"])[0])
                if go is not None and not laser:
                    v.lines(f"fxtrail{q}", np.array([go[1], go[0]]), [[0, 1]], "weak", 2, .5, front=True)
                    v.mesh(f"fxshot{q}", *effects.ball(go[0], effects.SHOT_DOT * self.px_at(go[0])), "weak", light=False)
                f = effects.burst(x, now)
                if f is not None:
                    at = np.asarray(x["at"], float)
                    v.mesh(f"fxburst{q}", *effects.ball(at, (8 + 30 * f) * self.px_at(at)), "weak" if f < .4 else "error", opacity=1 - .8 * f)

    def px_at(self, P):
        """Metres per screen point at a place."""
        v = self.view
        return float(np.linalg.norm(np.asarray(P) - v.eye()) * np.tan(np.radians(v.camera.GetViewAngle() / 2)) * 2 / max(v.height(), 1))

    def draw_weather(self):
        """Rain or snow, fog and cloud around where the camera looks."""
        v = self.view
        v.remove("wx")
        w = {**air.CLEAR, **self.p.site.weather}
        c = v.focus()
        half = float(np.clip(.8 * v.distance(), 100.0, 60_000.0))
        ground = lambda x, y: self.p.site.surface(x, y)
        drops = effects.falling(w, c, half, ground, self.anim_time())
        if drops:
            kind, V, S = drops
            if kind == "rain":
                v.lines("wxrain", V, S, "outside", 1, .55)
            else:
                v.points("wxsnow", V, "text", 3)
        for j, (V, F, op) in enumerate(effects.fog(w, c, half, ground)):
            v.mesh(f"wxfog{j}", V, F, "hidden", opacity=op, light=False)
        cl = effects.clouds(w, c, half, self.anim_time())
        if cl:
            v.mesh("wxcloud", *cl, "text", opacity=.35 + .3 * w["cloud_cover"] / 100, smooth=True)

    # ------------------------------------------------------------ mouse
    def ground_at(self, pt):
        """Where the ray through a widget position meets the ground or sea surface."""
        o, d = self.view.ray(pt)
        site, reach = self.p.site, 4 * self.p.extent() + self.view.distance() * 4
        s = np.r_[0, np.geomspace(max(self.view.distance() * .001, 1e-3), reach, 700)]
        for _ in range(3):
            q = o + s[:, None] * d
            below = q[:, 2] <= site.surface(q[:, 0], q[:, 1])
            if not below.any():
                return None
            i = int(np.argmax(below))
            if i == 0:
                return None
            s = np.linspace(s[i - 1], s[i], 60)
        return q[i]

    def on_click(self, pt, mods):
        if self.tabs.index() == 2 or self.adding:
            return
        i = self.item_at(pt)
        if self.tabs.index() == 0:
            return
        self.select(i)

    def ask(self, pt):
        if not self.brush and not self.adding:
            self.menu().popup(self.view.mapToGlobal(pt.toPoint()))

    def menu(self):
        """What can be done with the chosen item. Only what applies is in it."""
        M, it = QMenu(self), self.p.item(self.sel)
        later = lambda fn: lambda *_: QTimer.singleShot(0, fn)
        if it and self.tabs.index() == 1:
            M.addAction(f"Selected: {it.name}").setEnabled(False)
            M.addAction("Zoom to it\tF", later(self.frame))
            if self.p.model(it.model):
                M.addAction("Open its model", later(lambda: (self.win.model_tab.open(it.model), self.win.show_tab(1))))
            M.addAction("Choose nothing", later(lambda: self.select(None)))
            M.addSeparator()
            M.addAction("Remove it\tDel", later(self.delete))
            M.addSeparator()
        M.addAction("Show the whole range\tHome", later(self.home))
        return M

    def item_at(self, pt):
        if not self.p.items:
            return None
        P = np.array([i.position(self.now())[0] for i in self.p.items])
        xy, ok = self.view.project(P)
        d = np.where(ok, np.hypot(xy[:, 0] - pt.x(), xy[:, 1] - pt.y()), 1e9)
        k = int(np.argmin(d))
        return self.p.items[k].id if d[k] < 26 else None

    def mouse(self, kind, pt, buttons, mods):
        tab = self.tabs.index()
        left = bool(buttons & Qt.MouseButton.LeftButton)
        if tab == 0 and self.brush:
            if kind in ("press", "move") and left:
                g = self.ground_at(pt)
                if g is not None:
                    s = self.p.site
                    if kind == "press":
                        self.win.begin("Shape terrain")
                        self.last_dab = None
                    if self.last_dab is None or np.hypot(*(g[:2] - self.last_dab)) > self.brush_size * .35:
                        self.last_dab = g[:2]
                        s.strokes = s.stroke(self.brush, float(g[0]), float(g[1]), self.brush_size, self.brush_height)
                        self.win.touch()
                        self.draw_ground()
                        self.draw_items()
                        self.view.redraw()
                return True
            if kind == "release":
                self.build_site()
                return True
            if kind == "hover":
                self.draw_brush(pt)
                return True
            return False
        if tab != 1:
            return False
        if self.adding:
            if kind == "press" and left:
                g = self.ground_at(pt)
                if g is None:
                    self.win.message("Click on the ground or the sea", "warn")
                else:
                    self.place_new(g)
                return True
            return kind in ("move", "release")
        if kind == "press" and left and not mods & Qt.KeyboardModifier.ShiftModifier and (mk := self.mark_at(pt)):
            self.drag = ("mark", *mk, False)
            return True
        if self.drag and self.drag[0] == "mark":
            _, what, i, at, started = self.drag
            it = self.p.item(self.sel)
            if kind == "move":
                if not started:
                    self.win.begin("Move a waypoint" if what == "point" else "Bend a spline leg")
                    self.drag = ("mark", what, i, at, True)
                self.drag_mark(it, what, i, at, pt)
                self.p.refresh_routes()
                self.win.touch()
                self.draw_items()
                self.view.redraw()
                return True
            if kind == "release":
                self.drag = None
                self.build_objects()
                self.draw()
                return True
        if kind == "press" and left and not mods & Qt.KeyboardModifier.ShiftModifier:
            i = self.item_at(pt)
            if i is not None and i == self.sel:
                self.drag = (i, False)
                return True
            return False
        if self.drag and kind == "move":
            it = self.p.item(self.drag[0])
            if not self.drag[1]:
                self.win.begin("Move " + it.name)
                self.drag = (it.id, True)
            at = np.array(it.pos)
            o0, d0 = self.view.ray(self.view._last)
            o1, d1 = self.view.ray(pt)
            if min(abs(d0[2]), abs(d1[2])) > 1e-4:          # slide level, at the item's own height
                a = o0 + d0 * (at[2] - o0[2]) / d0[2]
                b = o1 + d1 * (at[2] - o1[2]) / d1[2]
                if np.hypot(*(b - a)[:2]) < 2 * self.p.extent():
                    off = it.pos[2] - float(self.p.site.surface(it.pos[0], it.pos[1]))
                    it.pos[0] += float((b - a)[0])
                    it.pos[1] += float((b - a)[1])
                    self.keep_inside(it)
                    if it.kind in ("radar", "receiver", "defence"):   # these stay on the ground
                        it.pos[2] = float(self.p.site.surface(it.pos[0], it.pos[1])) + off
            self.win.touch()
            self.draw_items()
            self.view.redraw()
            return True
        if self.drag and kind == "release":
            self.drag = None
            self.build_objects()
            self.draw()
            return True
        return False

    def place_new(self, g):
        e = self.p.extent()
        if max(abs(g[0]), abs(g[1])) > e:
            self.win.message(f"That is outside the grid, which reaches {dist_text(e)} from the centre", "warn")
            return
        kind = self.adding
        if kind == "waypoint":
            it = self.p.item(self.sel)
            self.win.begin("Add waypoint")
            last = it.path["points"][-1] if it.path["points"] else [*it.pos, 50.0]
            if it.path.get("legs"):                            # the new leg holds its height the way the last one did
                it.path["legs"] = route.legs_of(it.path) + [route.leg(mode=route.legs_of(it.path)[-1]["mode"] if it.path["points"] else "sea")]
            it.path["points"].append([float(g[0]), float(g[1]), float(last[2]), float(last[3])])
        else:
            if kind == "sonar" and not self.p.site.is_water(g[0], g[1]):
                self.win.message("Sonar needs water. Click on the sea", "warn")
                self.adding = kind
                return
            self.win.begin("Add " + kind)
            it = self.p.add_item(kind, g[0], g[1], model=self.p.models[-1].id if kind == "object" else None)
            self.sel = it.id
        self.win.message("")
        self.changed(True)

    # ------------------------------------------------------------ drawing
    def now(self):
        return self.t if self.tabs.index() == 2 else 0.0

    def on_camera(self):
        self.glow.place()
        self.place_items()
        self.ground_timer.start()

    def draw(self):
        self.draw_ground(False)
        self.glow.draw()
        self.draw_items()
        self.draw_signals()
        self.draw_weather()
        self.view.redraw()

    def _axis(self, c, e, fine):
        """Sample positions that are dense near the view's centre and reach the grid's edge."""
        u = np.linspace(-1, 1, 141)
        k = np.arcsinh(2 * e / fine)
        x = c + np.sinh(u * k) * fine
        return np.unique(np.r_[-e, np.clip(x, -e, e), e])

    def draw_ground(self, redraw=True):
        v, site, e = self.view, self.p.site, self.p.extent()
        f = np.clip(v.focus()[:2], -e, e)
        near = max(v.distance(), 1.0)
        x, y = self._axis(f[0], e, near / 12), self._axis(f[1], e, near / 12)
        X, Y = np.meshgrid(x, y, indexing="ij")
        Z = site.height(X, Y)
        n, m = X.shape
        i = np.arange(n * m).reshape(n, m)
        a, b, c, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
        F = np.concatenate([np.c_[a, b, c], np.c_[a, c, d]])
        V = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
        h = Z.ravel()
        land, high, bed = (np.array(theme.rgb(k)) for k in ("land", "high", "seabed"))
        t = np.clip(h / max(float(h.max()), 400.0), 0, 1)[:, None]
        col = land * (1 - t) + high * t
        if site.has_water():
            dp = np.clip(-h / max(site.depth, 1), 0, 1)[:, None]
            col = np.where(h[:, None] < 0, bed * (1 - .35 * dp), col)
        gx, gy = np.gradient(Z, x, axis=0), np.gradient(Z, y, axis=1)
        sh = np.clip(1 + .9 * (-gx + gy) / np.sqrt(1 + gx ** 2 + gy ** 2), .45, 1.5).ravel()[:, None]
        v.mesh("ground", V, F, rgb=(np.clip(col * sh, 0, 1) * 255).astype(np.uint8), smooth=True, light=False)
        if site.has_water():
            s = 1 if v.eye()[2] > 0 else -1
            q = np.array([[-e, -e, 0], [e, -e, 0], [e, e, 0], [-e, e, 0.]])
            v.mesh("sea", q, [[0, 1, 2], [0, 2, 3]][::s], "sea", opacity=.45, light=False)
        else:
            v.remove("sea")
        # grid lines, following the ground
        step = next((g for g in GRID if g >= near / 14), GRID[-1])
        half = 12
        cx, cy = np.round(f / step) * step
        s = np.linspace(-half, half, 97) * step
        P, S, k = [], [], 0
        for j in range(-half, half + 1):
            for ln in (np.c_[cx + s, np.full(97, cy + j * step)], np.c_[np.full(97, cx + j * step), cy + s]):
                if abs(ln[0, 1] if ln[0, 1] == ln[1, 1] else ln[0, 0]) > e:
                    continue
                ln = np.clip(ln, -e, e)
                P.append(np.c_[ln, site.surface(ln[:, 0], ln[:, 1])])
                S.append(np.c_[np.arange(96), np.arange(1, 97)] + k)
                k += 97
        rim = np.linspace(-e, e, 120)
        for ln in (np.c_[rim, np.full(120, -e)], np.c_[rim, np.full(120, e)], np.c_[np.full(120, -e), rim], np.c_[np.full(120, e), rim]):
            P.append(np.c_[ln, site.surface(ln[:, 0], ln[:, 1])])
            S.append(np.c_[np.arange(119), np.arange(1, 120)] + k)
            k += 120
        v.lines("grid", np.concatenate(P), np.concatenate(S), "grid", 1, .8, front=True)
        v.corner_text("br", f"Grid squares: {dist_text(step)}   Grid edge: {dist_text(e)} from the centre")
        v.corner_text("bl", site.map.credit if site.map else "", size=9)
        if redraw:
            v.redraw()

    def draw_brush(self, pt):
        g = self.ground_at(pt)
        self.view.remove("brush")
        if g is not None:
            c = _disc(48) * self.brush_size + g[:2]
            P = np.c_[c, self.p.site.surface(c[:, 0], c[:, 1])]
            i = np.arange(48)
            self.view.lines("brush", P, np.c_[i, (i + 1) % 48], "accent", 2, front=True)
        self.view.redraw()

    def draw_items(self):
        v = self.view
        v.remove("item", "label", "path")
        for it in self.p.items:
            col = "accent" if it.id == self.sel and self.tabs.index() == 1 else "mesh"
            m = self.p.model(it.model) if it.kind == "object" else None
            if m is not None:
                _, n, _ = face_geometry(m.V, m.F)
                sh = (.55 + .35 * np.clip(n[:, 2], -1, 1) + .1 * n[:, 0])[:, None]
                rgb = (np.clip(np.array(theme.rgb(col)) * (.4 + sh * .7), 0, 1) * 255).astype(np.uint8)
                v.mesh(f"item{it.id}", m.V, m.F, rgb=rgb, light=False)
            else:
                V, F = markers.mesh(markers.shape_for(it.kind, defence.systems().get(it.system) if it.kind == "defence" else None))
                v.mesh(f"item{it.id}", V, F, col if col == "accent" else {"radar": "weak", "sonar": "outside", "defence": "error"}.get(it.kind, "detected"))
            if it.path["kind"] != "still" and it.moving():
                t = np.linspace(0, self.p.sim["duration"], 200)
                P = it.position(t)
                v.lines(f"path{it.id}", P, np.c_[np.arange(199), np.arange(1, 200)], "accent", 2, .8)
                if it.id == self.sel and it.path["kind"] == "waypoints" and it.path["points"]:
                    self.draw_handles(it)
                fails = self.heat_check(it)[0]
                if fails:
                    end = self.p.sim["duration"]
                    Q = it.position(np.linspace(fails[0].time, max(end, fails[0].time + 1e-3), 60))
                    v.lines(f"path{it.id}hot", Q, np.c_[np.arange(59), np.arange(1, 60)], "error", 5, 1)
                    spots = {}
                    for f in fails:                                # failures at one moment share a label
                        spots.setdefault(round(f.time, 1), []).append(f)
                    for k, fs in enumerate(list(spots.values())[:4]):
                        at = it.position(fs[0].time)
                        v.points(f"path{it.id}fail{k}", at, "error", 14)
                        v.label(f"path{it.id}hot{k}", at[0], f"{fs[0].time:.0f} s: {fs[0].layer} {hot.KINDS[fs[0].kind]}, {fs[0].celsius:.0f} °C at {fs[0].speed:.0f} m/s"
                                + (f", and {len(fs) - 1} more" if len(fs) > 1 else ""), "error")
        self.place_items()

    def route_marks(self, it):
        """[(what, leg, place)] of the selected route: each waypoint ("point") and the handles of its spline legs ("h1", "h2")."""
        out, legs = [], route.legs_of(it.path)
        track = np.asarray(it.path.get("track") or [], float)
        start = np.asarray(it.pos, float)
        ends = [start] + [np.asarray(q[:3], float) for q in it.path["points"]]
        a = start
        for i, ((c1, c2), g) in enumerate(zip(route.handles(it.path, start), legs)):
            b = ends[i + 1].copy()
            if len(track):                                     # draw at the height the route really has there
                b[2] = track[np.argmin(np.hypot(track[:, 0] - b[0], track[:, 1] - b[1])), 2]
            out.append(("point", i, b))
            if g["shape"] == "spline":
                out += [("h1", i, np.r_[c1, a[2]]), ("h2", i, np.r_[c2, b[2]])]
            a = b
        return out

    def draw_handles(self, it):
        v, marks = self.view, self.route_marks(it)
        pts = {k: [m[2] for m in marks if m[0] == k] for k in ("point", "h1", "h2")}
        if pts["point"]:
            v.points(f"path{it.id}points", np.array(pts["point"]), "accent", 11)
        knobs = pts["h1"] + pts["h2"]
        if knobs:
            v.points(f"path{it.id}knobs", np.array(knobs), "s2", 10)
            ends = {("point", m[1]): m[2] for m in marks if m[0] == "point"}
            seg = []
            for what, i, at in marks:
                if what == "h1":
                    seg += [ends[("point", i - 1)] if i else np.asarray(it.pos, float), at]
                elif what == "h2":
                    seg += [ends[("point", i)], at]
            S = np.array(seg)
            v.lines(f"path{it.id}arms", S, np.arange(len(S)).reshape(-1, 2), "s2", 1, .8)

    def mark_at(self, pt):
        """The waypoint or handle of the selected route under the pointer: (what, leg) or None."""
        it = self.p.item(self.sel) if self.sel is not None else None
        if it is None or it.path["kind"] != "waypoints" or not it.path["points"]:
            return None
        marks = self.route_marks(it)
        xy, ok = self.view.project(np.array([m[2] for m in marks]))
        d = np.where(ok, np.hypot(xy[:, 0] - pt.x(), xy[:, 1] - pt.y()), 1e9)
        k = int(np.argmin(d))
        return (marks[k][0], marks[k][1], marks[k][2]) if d[k] < 14 else None

    def drag_mark(self, it, what, i, at, pt):
        """Slide a waypoint or handle level, at its own height, to where the pointer is."""
        o, d = self.view.ray(pt)
        if abs(d[2]) < 1e-4:
            return
        g = o + d * (at[2] - o[2]) / d[2]
        if what == "point":
            it.path["points"][i][0], it.path["points"][i][1] = float(g[0]), float(g[1])
            return
        it.path["legs"] = route.legs_of(it.path)
        anchor = np.asarray(it.pos if i == 0 else it.path["points"][i - 1], float)[:2] if what == "h1" else np.asarray(it.path["points"][i][:2], float)
        it.path["legs"][i][what] = [float(g[0] - anchor[0]), float(g[1] - anchor[1])]

    def place_items(self):
        """Move markers to the current time and keep them large enough to see."""
        v, t, big = self.view, self.now(), []
        rings = self.ring_states()
        eye, per = v.eye(), np.tan(np.radians(v.camera.GetViewAngle() / 2)) * 2 / max(v.height(), 1)
        for it in self.p.items:
            if f"item{it.id}" not in v.actors:
                continue
            P = it.position(t)[0]
            px = np.linalg.norm(P - eye) * per                  # metres per screen point at the item
            m = self.p.model(it.model) if it.kind == "object" else None
            if m is not None:
                s = max(1.0, 46 * px / max(m.size(), 1e-9))
                v.place(f"item{it.id}", it.rotations(t)[0], P, s)
                if s > 1.01:
                    big.append(it.name)
            else:
                s = 34 * px
                self._size[it.id] = s
                v.place(f"item{it.id}", effects.turn(self.facing(it)), P, s)
                big.append(it.name)
            lit = self.glow.on_item(it.id)
            v.label(f"label{it.id}", P, it.name + ("" if lit is None else f" (reflection {lit:+.0f} dB)")
                    + (f": {defence.STATES[rings[it.id]]}" if it.id in rings else ""))
        v.corner_text("tl", "Markers are drawn larger than life" if big else "")

    def draw_rings(self):
        """Dashed: the furthest a radar can detect. Solid: where the weapon behind it can answer, in the colour of its state."""
        if self.tabs.index() == 0:
            return
        o, now = self.ring_object(), self.ring_states()
        for it in self.p.items:
            if it.kind not in ("radar", "receiver", "defence"):
                continue
            P, far = it.position(self.now())[0], self.alert_limit(it)

            def ring(name, r, col, dashed, wide):
                a = np.linspace(0, 2 * np.pi, 181)
                x, y = P[0] + r * np.cos(a), P[1] + r * np.sin(a)
                i = np.arange(0, 180, 2) if dashed else np.arange(180)
                self.view.lines(f"ring{name}{it.id}", np.c_[x, y, self.p.site.surface(x, y)], np.c_[i, i + 1], col, wide, .6, front=True)
            if far:
                ring("far", far, "accent", True, 2)
            R = defence.reach_of(it)[0]
            if R is None or (it.kind == "receiver" and far is None):
                continue
            near = self.reach_now(it, o.position(self.now())[0, 2]) if o else min(R, far or R)
            if near > 0:                                        # just inside the outer ring where they are the same
                ring("near", min(near, .985 * far) if far else near, RING[now.get(it.id, 0)], False, 4)

    def draw_signals(self):
        v = self.view
        v.remove("beam", "link", "flash", "ring")
        self.draw_rings()
        self.draw_effects()
        if self.tabs.index() != 2:
            return
        t = self.now()
        r, stale = self.result(), self.stale()
        seen = {}
        if r and not stale:
            i = int(np.argmin(np.abs(np.asarray(r["t"]) - t)))
            for x in r["rows"]:
                seen.setdefault(x["emitter"], []).append((x, int(x["state"][i])))
        for e in self.p.emitters():
            P = e.position(t)[0]
            rows = seen.get(e.id, [])
            if e.aim == "track" and not rows and not any(o.kind == "object" for o in self.p.items):
                continue
            b, up = self.aim_of(e, rows)
            w = max(e.beam_az, 1.5)
            L = min(e.limit, max([2 * v.distance()] + [1.3 * float(x["rt"][i]) for x, s in rows] if rows else [2 * v.distance()]))
            a = np.radians(b + np.linspace(-w / 2, w / 2, 18))
            flat, z = L * np.cos(np.radians(up)), P[2] + L * np.sin(np.radians(up))
            Q = np.vstack([P, np.c_[P[0] + flat * np.sin(a), P[1] + flat * np.cos(a), np.full(18, z)]])
            v.mesh(f"beam{e.id}", Q, np.c_[np.zeros(17, int), np.arange(1, 18), np.arange(2, 19)], "accent", opacity=.16, light=False)
            for x, s in rows:
                o, c = self.p.item(x["object"]), self.p.item(x["receiver"])
                if o is None or c is None or s in (simulate.NO_PATH, simulate.OUTSIDE):
                    continue
                X, R = o.position(t)[0], c.position(t)[0]
                k = f"{e.id}_{c.id}_{o.id}"
                col = theme.STATE_KEYS[s]
                if x.get("legs"):                               # bent sound paths, as calculated
                    for j, leg in enumerate(x["legs"]):
                        Q = np.asarray(leg[i], float)
                        if np.abs(Q).sum():
                            v.lines(f"link{k}{j}", Q, np.c_[np.arange(len(Q) - 1), np.arange(1, len(Q))], col, 3 if s == 0 else 1.5, 1 if s == 0 else .7)
                else:
                    v.lines("link" + k, np.array([P, X, R]), [[0, 1], [1, 2]], col, 3 if s == 0 else 1, 1 if s == 0 else .6)
                if s == simulate.DETECTED:
                    age = 0.0
                    if e.aim == "rotate":                       # flash as the beam sweeps past, then fade
                        d = X - P
                        age = ((b - np.degrees(np.arctan2(d[0], d[1]))) % 360) / 360
                    v.points("flash" + k, X[None], "detected", 34 - 20 * min(1, age * 2)).GetProperty().SetOpacity(.75 - .55 * min(1, age * 2))


class _Key(QWidget):
    """What each strip colour and pattern means, with the current state marked."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(5 * 22 + 4)
        self.s = None

    def set(self, s):
        self.s = s
        self.update()

    def paintEvent(self, _):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter

        from .widgets import state_rect
        text = ["Detected", "Too weak: in view, but below the threshold", "Hidden by terrain or the horizon",
                "Outside the beam", "No path between air and water"]
        p = QPainter(self)
        for i, n in enumerate(text):
            y = i * 22 + 2
            if i == self.s:
                p.fillRect(QRectF(0, y, self.width(), 22), theme.q("hover"))
            state_rect(p, QRectF(4, y + 5, 34, 12), i)
            p.setPen(theme.q("text"))
            p.drawText(QRectF(48, y, self.width() - 50, 22), Qt.AlignmentFlag.AlignVCenter, n)


__all__ = ["RangeTab", "dist_text", "C0", "QMessageBox"]
