"""Test Range tab: the site, what is placed on it, and the simulation."""
from __future__ import annotations

import json
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QProgressBar, QPushButton, QScrollBar, QSplitter, QToolTip, QStackedWidget, QVBoxLayout, QWidget)

from .. import air, battle, defence, pattern, route, simulate, sky
from . import director, effects, markers
from ..const import C0
from ..model import face_geometry
from ..materials import library
from ..ocean import noise_in_beam, speed_at
from ..project import GROUNDED, apply_preset, presets
from ..rcs import dbsm
from ..terrain import BASE, MAP_TYPES, MAX_FETCH_WIDTH_M, fetch_map, read_map
from .. import hot
from . import keys, theme
from .glow_panel import Glow
from .plots import XYPlot
from .view3d import View3D
from .widgets import Choice, Job, Number, Panel, Tabs, Timeline, button, check, documents, label, remember, row

GRID = [1, 10, 100, 1000, 10_000, 100_000]
RING = ["accent", "hidden", "seen", "detected", "hit", "detected", "kill"]        # colours of defence.STATES: blue, grey, yellow, green, orange, green, red
RING_TEXT = ["the aircraft has not come within detection range", "within detection range, but not detected within reach of a weapon",
             "detected within reach of a weapon, and a shot can meet it", "it has left, and was never detected within reach of a weapon",
             "the shot has met it: orange until it reaches the surface", "detected within reach, but it left before any shot could meet it",
             "it has reached the surface after being hit"]
KEY_STRIKE = [("▲", "Missile fired", "launch"), ("▼", "Aircraft hit", "hit"), ("☒", "Aircraft killed", "kill"),
               ("⬟", "Target struck", "target"), ("+", "Target already destroyed", "destroyed")]    # same symbols as the timeline markers
RANK = [0, 2, 4, 1, 5, 3, 6]                                                  # how serious each of defence.STATES is
COVER_RGB = {"grass": (.45, .68, .32), "crops": (.78, .74, .36), "shrub": (.52, .58, .30), "forest": (.16, .40, .20),
             "rock": (.55, .52, .50), "sand": (.86, .78, .55), "snow and ice": (.93, .95, .98), "town": (.62, .55, .55),
             "wetland": (.36, .55, .50), "water": (.25, .48, .78)}


def _hex(c):
    return "#" + "".join(f"{int(255 * x):02x}" for x in c)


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
        self._bases = {}                               # item -> (footprint key, top) of its drawn base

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

        self.play_b = button("▶ Play", self.toggle_play, "Play or pause")
        self.clock = label("", wrap=False)
        self.rate, self.ticked = 5.0, None             # mission seconds for each second of playback; when the last frame was
        self.run_w = Number(24.0, "s", 1, .5, 360_000, 1, fn=lambda v: self.set_rate(self.p.sim["duration"] / max(v, 1e-3)))
        self.run_w.setToolTip("Run time: how long the whole mission takes to play, without slowing down for the action. It only changes the playback: nothing is calculated again")
        self.rate_l = label("", "muted", wrap=False)
        self.stepper = None                            # a step-by-step run, calculated as the aircraft flies
        self.strips = Timeline()
        self.strips.scrubbed.connect(self.set_time)
        self.strips.picked.connect(lambda *_: (self.update_readout(), self.update_signal(), self.draw_signals()))
        self.timeline = QWidget(objectName="panel")
        tv = QVBoxLayout(self.timeline)
        tv.setContentsMargins(10, 6, 10, 6)
        self.step_note = label("", "muted", wrap=False)
        bar = row(self.play_b, button("⏮ Start", lambda: self.set_time(0)), self.clock,
                  label("Run time", wrap=False), self.run_w, button("− Slower", lambda: self.set_rate(self.rate / 2), "Play at half the speed"),
                  button("+ Faster", lambda: self.set_rate(self.rate * 2), "Play at twice the speed"), self.rate_l, self.step_note)
        bar.layout().addStretch(1)
        self.whole_b = button("Whole mission", lambda: self.strips.show_part(0, self.strips.span),
                              "Show the whole mission on the timeline again. Wheel over the timeline: zoom. Shift+wheel: move along")
        bar.layout().addWidget(self.whole_b)
        self.along = QScrollBar(Qt.Orientation.Horizontal)         # moves along the mission while zoomed in
        self.along.valueChanged.connect(lambda v: self.strips.show_part(v / 1000, v / 1000 + self.strips.view[1] - self.strips.view[0]))
        self.strips.zoomed.connect(self.timeline_zoomed)
        self.loop_b = button("⟲ Loop", lambda: self.set_loop(self.loop_b.isChecked()),
                             "Play the marked section over and over. Shift+drag on the timeline marks one; with none marked, the part shown is taken", checkable=True)
        self.slow_b = check("Slow down for the action", True, lambda on: self.show_slow(),
                            "Around every shot, hit, interception and escape the playback drops to the speed beside this, and then speeds up again. "
                            "A red line under the ruler shows where. A playback that is already slower stays as it is")
        self.slow_w = Number(1.0, "×", 1, .05, 100, 2, .25, fn=lambda v: self.show_slow())
        self.slow_w.setToolTip("Playback speed for the action. 1 is real time, 0.25 a quarter of it")
        self.action_l = label("", "muted", wrap=False)
        self.zoom_b = check("Zoom to it", True, lambda on: self.show_slow(),
                            "The camera flies to each action and back, with an isometric view across the line of approach. Actions at the same time are shown "
                            "one after another: time goes back for the next one. Move the view yourself to take over until the next action")
        self.queue, self.flying = director.Queue(), director.Camera(self.view)
        more = row(self.loop_b, button("A", lambda: self.mark_end(0), "The loop starts at the handle"), button("B", lambda: self.mark_end(1), "The loop ends at the handle"),
                   self.slow_b, self.slow_w, self.zoom_b, self.action_l, stretch=True)
        self.strips.looped.connect(lambda: self.set_loop(self.strips.loop is not None))
        tv.addWidget(bar)
        tv.addWidget(more)
        tv.addWidget(self.strips)
        tv.addWidget(self.along)
        self.signal = XYPlot(150)
        self.signal.left, self.signal.right, self.signal.wheel = Timeline.NAME, 8, self.strips.wheelEvent     # one time scale for both
        self.signal.scrubs = True
        self.signal.setFixedHeight(170)
        self.signal.scrubbed.connect(self.set_time)
        self.signal_b = check("Show the signal against time", False, lambda on: (self.signal.setVisible(on), self.update_signal()))
        self.signal.hide()
        self.timeline_zoomed()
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
        lv.addWidget(keys.Hints(lambda: keys.hint("Select: click (Objects)", "Move: drag the selected object", "Menu: right-click")))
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
        self.terrain_job_panel = QWidget()           # a slim bar the window puts in its bottom strip
        terrain_lay = QHBoxLayout(self.terrain_job_panel)
        terrain_lay.setContentsMargins(0, 0, 0, 0)
        terrain_lay.setSpacing(4)
        self.terrain_status = label("", "muted", wrap=False)
        self.terrain_progress = QProgressBar()
        self.terrain_progress.setRange(0, 1000)
        self.terrain_progress.setFixedSize(120, 8)
        self.terrain_progress.setTextVisible(False)
        self.terrain_stop = button("✕", self.stop_terrain_fetch, "Stop the terrain download")
        self.terrain_stop.setFixedWidth(26)
        terrain_lay.addWidget(self.terrain_status)
        terrain_lay.addWidget(self.terrain_progress)
        terrain_lay.addWidget(self.terrain_stop)
        self.terrain_job_panel.hide()
        self.terrain_progress.hide()
        self.terrain_stop.hide()

    @property
    def p(self):
        return self.win.p

    # ------------------------------------------------------------ state
    def get_state(self):
        return dict(side=self.tabs.index(), sel=self.sel, t=self.t, camera=self.view.camera_state(), speed=self.rate,
                    row=self.strips.sel, signal=self.signal_b.isChecked(), glow=dict(self.glow.o), anim=self.anim,
                    loop=self.strips.loop, looping=self.strips.looping, slow=self.slow_b.isChecked(), slow_speed=self.slow_w.value(), zoom=self.zoom_b.isChecked())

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
        self.rate = float(s.get("speed") or 5.0)
        self.strips.loop = tuple(s["loop"]) if s.get("loop") else None
        self.strips.looping = bool(s.get("looping")) and self.strips.loop is not None
        self.loop_b.setChecked(self.strips.looping)
        self.slow_b.setChecked(s.get("slow", True))
        self.slow_w.set(s.get("slow_speed", 1.0))
        self.flying.home = None
        self.zoom_b.setChecked(s.get("zoom", True))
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
        self.drawing = []
        self.view.remove("drawing")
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

    def copy_item(self):
        """Ctrl+C: the chosen item, kept to paste."""
        it = self.p.item(self.sel)
        if it and self.tabs.index() == 1:
            import copy
            self.clip = copy.deepcopy(it)
            self.win.message(f"Copied {it.name}")

    def paste_item(self):
        """Ctrl+V: a copy of the copied item, 50 m east of it, with its own name."""
        src = getattr(self, "clip", None)
        if src is None:
            return
        import copy
        it = copy.deepcopy(src)
        it.id = self.p.new_id()
        names = {i.name for i in self.p.items}
        n = 2
        while f"{src.name} {n}" in names:
            n += 1
        it.name = f"{src.name} {n}"
        it.pos = [it.pos[0] + 50.0, it.pos[1], it.pos[2]]
        self.win.begin("Paste " + it.name)
        self.p.items.append(it)
        self.keep_inside(it)
        self.sel = it.id
        self.win.touch()
        self.refresh()

    def duplicate_item(self):
        """Ctrl+D: copy and paste in one."""
        if self.p.item(self.sel) and self.tabs.index() == 1:
            self.copy_item()
            self.paste_item()

    def change_type(self, kind):
        """The chosen item made another kind: its name, place, heading and path stay; the rest starts as that kind does."""
        it = self.p.item(self.sel)
        if it is None or it.kind == kind:
            return
        self.win.begin(f"Make {it.name} a {kind}")
        new = self.p.add_item(kind, it.pos[0], it.pos[1], name=it.name, model=it.model if kind == "object" else None)
        self.p.items.remove(new)
        new.id, new.heading, new.path = it.id, it.heading, json.loads(json.dumps(it.path))
        if kind != "sonar":
            new.pos = list(it.pos)
        self.p.items[self.p.items.index(it)] = new
        if not new.emitter():
            for r in self.p.items:
                r.listens = [k for k in r.listens if k != it.id]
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
            P.head("Sea noise")
            P.add(label(f"The sea's noise follows the wind, {s.wind:g} m/s, set under Wind.", "muted"))
            P.field("Distant shipping", Choice([("None", 0.0), ("Light", .25), ("Medium", .5), ("Heavy", 1.0)], s.shipping, put("shipping")))
            P.add(label("Used for sonars whose noise is set to come from the sea.", "muted"))
        P.head("Weather")
        self.weather_tools(P, s)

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
        self.zone_tools(P, s)
        if w["fog"] or w["cloud"]:
            gaps = w["cloud"] and w["cloud_cover"] < air.CEILING
            P.add(label("Radar loses a little in fog and cloud, more at higher frequencies. Weapons that need to see the aircraft lose far more."
                        + (f" Below {air.CEILING:g}% cover, they are taken to see through the gaps." if gaps else ""), "muted"))
        self.wind_tools(P, s, put)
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

        def heights(k):
            self.win.settings.setValue("range/heights", k)
            self.draw_ground()
        P.field("Heights drawn", Number(self.heights(), "times", 1, 1, 50, 1, fn=heights)).setToolTip(
            "Draws hills and valleys taller so they can be seen on a wide map. Only the picture changes; every "
            "calculation uses the true heights")
        P.add(check("Contour lines", self.win.settings.value("range/contours", "true") == "true",
                    lambda on: (self.win.settings.setValue("range/contours", "true" if on else "false"), self.draw_ground())))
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
        if any(k[0] != "river" for k in s.strokes):
            P.add(button("Clear all brush strokes", lambda: put("strokes", True)([k for k in s.strokes if k[0] == "river"])))
        self.ground_tools(P, s, put)

    # ------------------------------------------------------------ ground types, rivers, weather and wind (ROADMAP §14)
    def pick_tool(self, k):
        self.brush = None if self.brush == k else k
        self.drawing = []
        self.view.remove("drawing")
        self.build_site()

    def ground_tools(self, P, s, put):
        from .. import ground
        P.head("Where")
        if s.map is not None and s.map.lat is not None:
            P.add(label(f"The map's centre is at {s.map.lat:.4f}°, {s.map.lon:.4f}°.", "muted"))
        else:
            def at(k):
                def f(v):
                    self.win.begin("Change position", "site" + k)
                    q = self.p.site
                    q.lat, q.lon = (q.lat or 0.0), (q.lon or 0.0)
                    setattr(q, k, float(v))
                    self.win.touch()
                    QTimer.singleShot(0, self.build_site)
                return f
            P.field("Latitude", Number(s.lat or 0.0, "°", 1, -90, 90, 5, fn=at("lat")))
            P.field("Longitude", Number(s.lon or 0.0, "°", 1, -180, 180, 5, fn=at("lon")))
            P.add(label("Not set yet: type the position of the range's centre." if s.where() is None
                        else "Typed by you. A map that says where it lies sets this itself.", "muted"))
        P.head("Ground types")
        tools = row(button("Draw an area", lambda: self.pick_tool("area"), checkable=True),
                    button("Draw a river", lambda: self.pick_tool("river"), checkable=True))
        for b, k in zip(tools.findChildren(QPushButton), ("area", "river")):
            b.setChecked(self.brush == k)
        P.add(tools)
        if not hasattr(self, "cover_type"):
            self.cover_type, self.river_width, self.river_depth, self.drawing = "forest", 30.0, 3.0, []
        P.field("Type", Choice(ground.names(), self.cover_type, lambda v: setattr(self, "cover_type", v)))
        P.add(label(" ".join(f"<span style='color:{_hex(COVER_RGB[n])}'>■</span> {n}" for n in ground.names()), wrap=True))
        if self.brush == "area":
            P.add(label("Drag round the area on the ground. It is filled with the type above when you let go. Esc puts the tool down.", "warn"))
        P.field("River width", Number(self.river_width, "m", 1, 1, 5000, 0, fn=lambda v: setattr(self, "river_width", v)))
        P.field("River depth", Number(self.river_depth, "m", 1, .1, 200, 1, fn=lambda v: setattr(self, "river_depth", v))).setToolTip(
            "Below the lowest ground along its course")
        if self.brush == "river":
            P.add(label("Click along the river's course, then press Finish. Esc drops it.", "warn"))
            P.add(button("Finish the river", self.finish_river, primary=True))
        areas, rivers = len(s.cover_strokes), sum(k[0] == "river" for k in s.strokes)
        if areas or rivers:
            P.add(label(f"Drawn: {areas} area{'s' * (areas != 1)}, {rivers} river{'s' * (rivers != 1)}. Undo removes them too.", "muted"))
            last = [i for i, k in enumerate(s.strokes) if k[0] == "river"]
            bs = ([button("Remove last area", lambda: put("cover_strokes", True)(s.cover_strokes[:-1]))] if areas else []) + (
                [button("Remove last river", lambda: put("strokes", True)(s.strokes[:last[-1]] + s.strokes[last[-1] + 1:]))] if rivers else [])
            P.add(row(*bs))
        g = s.cover_grid
        rest = g is not None and g.total > len(g.tiles)
        imp = P.add(button(f"Fetch the rest of the ground types ({len(g.tiles)} of {g.total} squares read)" if rest else "Fetch ground types and water", self.fetch_cover,
                           "Land cover from ESA WorldCover, and rivers, lakes, woods and buildings from OpenStreetMap, for the range's position. "
                           "It reads one 3-degree square at a time, nearest the centre first, and keeps what it has read if you press Stop"))
        imp.setEnabled(s.where() is not None)
        P.add(label("Sends the names of 3-degree map squares to ESA's open data store, and a box 25 km across round each group of objects "
                    "to the OpenStreetMap Overpass server, only when you press it. Rivers get the depth above." if s.where() is not None
                    else "Set the position under Where, or fetch a map, to fetch ground types.", "muted"))
        osm_rivers = [i for i, k in enumerate(s.strokes) if k[0] == "river" and len(k) > 4 and k[4] == "osm"]
        if s.cover_import or s.cover_grid is not None or osm_rivers:
            if s.cover_grid is not None:
                g = s.cover_grid
                side = dist_text(g.k.shape[1] * g.dx), dist_text(g.k.shape[0] * g.dy)
                m = s.map.size() if s.map is not None else None
                small = m is not None and (g.k.shape[1] * g.dx < .98 * m[0] or g.k.shape[0] * g.dy < .98 * m[1])
                P.add(label(f"Ground types cover {side[0]} by {side[1]}" + (f" of the {dist_text(m[0])} map. Press Fetch ground types again to cover all of it."
                                                                            if small and not g.total else "."), "warn" if small and not g.total else "muted"))
                if g.total > len(g.tiles):
                    P.add(label(f"{len(g.tiles)} of the {g.total} map squares are read so far. The rest is drawn without ground types until you fetch it.", "warn"))
            P.add(button("Remove imported ground types", self.remove_cover,
                         "Takes away the ground types, areas and rivers that were fetched. What you drew stays"))
            P.add(label("Imported ground types lie under the ones you draw, so a new import keeps your edits. "
                        + (s.cover_grid.credit + ". " if s.cover_grid is not None else "") + ("© OpenStreetMap contributors." if s.cover_import else ""), "muted"))
        P.add(label("Forest and town hide what is behind them up to their height (10 m, estimated from their roughness). "
                    "Where no type is set, radar bounces use the ground under Radar reflection, and the wind open grassland.", "muted"))

    def fetch_cover(self):
        from .. import landcover
        q, owner, depth = self.p.snapshot().site, self.p, self.river_depth
        m = self.p.site.map                            # the whole map, or the whole grid of the range without one
        half = max(self.p.extent(), (m.size()[0] / 2 if m is not None else 0.0))
        places = [i.pos[:2] for i in self.p.items]
        osm_done = bool(q.cover_import) or any(k[0] == "river" and len(k) > 4 and k[4] == "osm" for k in q.strokes)
        failed = {}

        def work(prog, stop):
            return landcover.whole_cover(q, half, places, progress=prog, stop=stop, have=q.cover_grid, osm_wanted=not osm_done, failed=failed)

        def done(r):
            if self.win.p is not owner:
                return
            self.win.begin("Fetch ground types")
            landcover.install(self.p.site, *r, depth=depth)
            self.win.touch()
            self.build_site()
            self.draw()
            g = self.p.site.cover_grid
            left = g.total - len(g.tiles)
            words = [f"Ground types: {len(g.tiles)} of {g.total} map squares read over {dist_text(2 * half)}"]
            if r[1] is not None:
                words.append(f"{len(r[1])} areas and {len(r[2])} rivers from OpenStreetMap round the objects (boxes {dist_text(landcover.OSM_MOST)} across)")
            if failed:
                words.append("not read: " + "; ".join(f"{k} ({v})" for k, v in sorted(failed.items())))
            if left:
                words.append("press Fetch again to read the rest, nearest the centre first")
            self.win.message(". ".join(words) + ". " + landcover.OSM_CREDIT, "warn" if failed else None)
        self.win.start(work, done, "Fetching ground types")

    def remove_cover(self):
        """Take away what Fetch ground types brought (the WorldCover grid, the OpenStreetMap areas and rivers). Hand-drawn ones stay."""
        site = self.p.site
        self.win.begin("Remove imported ground types")
        site.cover_grid, site.cover_import = None, []
        site.strokes = [k for k in site.strokes if not (k[0] == "river" and len(k) > 4 and k[4] == "osm")]
        self.win.touch()
        self.build_site()
        self.draw()
        self.win.message("Imported ground types removed. What you drew was kept")

    def finish_river(self):
        pts, self.drawing = [list(map(float, q)) for q in self.drawing], []
        self.view.remove("drawing")
        if len(pts) < 2:
            self.win.message("A river needs two points or more", "warn")
            return
        P = np.asarray(pts)
        t = np.linspace(0, 1, 400)
        seg = np.concatenate([a + (b - a) * t[:, None] for a, b in zip(P[:-1], P[1:])])
        bed = float(self.p.site.height(seg[:, 0], seg[:, 1]).min()) - self.river_depth
        self.win.begin("Draw a river")
        self.p.site.strokes = self.p.site.strokes + [["river", pts, float(self.river_width), bed, "hand"]]
        self.win.touch()
        self.brush = None
        self.build_site()
        self.draw()

    def draw_tool(self, kind, pt, left):
        """The area lasso and the river tool."""
        g = self.ground_at(pt)
        if self.brush in ("area", "zone"):
            if kind == "press" and left and g is not None:
                self.drawing = [g[:2]]
            elif kind == "move" and left and self.drawing and g is not None:
                if np.hypot(*(g[:2] - self.drawing[-1])) > self.view.distance() / 300:
                    self.drawing.append(g[:2])
            elif kind == "release" and self.drawing:
                pts, self.drawing = self.drawing, []
                if len(pts) >= 3 and self.brush == "zone":
                    self.win.begin("Draw a weather zone")
                    s = self.p.site
                    s.weather_zones = s.weather_zones + [["zone", self.zone_weather(), [list(map(float, q)) for q in pts]]]
                    self.win.touch()
                    self.build_site()
                    self.draw()
                elif len(pts) >= 3:
                    self.win.begin("Draw ground type")
                    s = self.p.site
                    s.cover_strokes = s.cover_strokes + [["area", self.cover_type, [list(map(float, q)) for q in pts]]]
                    self.win.touch()
                    self.build_site()
                    self.draw()
            elif kind == "hover":
                return True
        else:
            if kind == "press" and left and g is not None:
                self.drawing.append(g[:2])
            elif kind != "hover" or g is None or not self.drawing:
                return kind in ("press", "move", "release")
        P = list(self.drawing) + ([g[:2]] if self.brush == "river" and kind == "hover" and g is not None else [])
        self.view.remove("drawing")
        if len(P) >= 2:
            P = np.asarray(P, float)
            Q = np.c_[P, self.p.site.surface(P[:, 0], P[:, 1]) + 2]
            n = len(Q)
            segs = np.c_[np.arange(n - 1), np.arange(1, n)]
            if self.brush in ("area", "zone"):
                segs = np.r_[segs, [[n - 1, 0]]]
            self.view.lines("drawing", Q, segs, "accent", 3, front=True)
        self.view.redraw()
        return True

    def zone_weather(self):
        return {"rain": float(self.zone_rain), "cloud_cover": float(self.zone_cover)}

    def zone_tools(self, P, s):
        """Weather zones: areas drawn on the map with their own rain and cloud, for the moving weather only."""
        if not hasattr(self, "zone_rain"):
            self.zone_rain, self.zone_cover = 10.0, 100.0
        b = P.add(button("Draw a weather zone", lambda: self.pick_tool("zone"), checkable=True))
        b.setChecked(self.brush == "zone")
        P.field("Rain in the zone", Number(self.zone_rain, "mm per hour", 1, 0, 200, 1, fn=lambda v: setattr(self, "zone_rain", v)))
        P.field("Sky covered in the zone", Number(self.zone_cover, "%", 1, 0, 100, 0, fn=lambda v: setattr(self, "zone_cover", v)))
        if self.brush == "zone":
            P.add(label("Drag round the area on the ground. Its rain and cloud are set from the two values above when you let go. "
                        "Esc puts the tool down.", "warn"))
        if s.weather_zones:
            n = len(s.weather_zones)
            P.add(label(f"Drawn: {n} weather zone{'s' * (n != 1)}. Later zones lie over earlier ones.", "muted"))
            P.add(button("Remove last zone", lambda: self.remove_zone()))
        P.add(label("Zones change only the moving weather on the map, which needs a graphics card. Radar and weapon losses use "
                    "the weather above." if sky.available() else
                    "No graphics card was found, so the weather on the map stands still and zones are not shown.", "muted"))

    def remove_zone(self):
        self.win.begin("Remove a weather zone")
        self.p.site.weather_zones = self.p.site.weather_zones[:-1]
        self.win.touch()
        self.build_site()
        self.draw()

    def weather_tools(self, P, s):
        if not hasattr(self, "weather_when"):
            self.weather_when, self.weather_hours, self.weather_day, self.weather_hour = "now", 6, "2025-07-01", 12
        w = Choice([("Now", "now"), ("Forecast", "forecast"), ("A past date", "past")], self.weather_when,
                   lambda v: (setattr(self, "weather_when", v), QTimer.singleShot(0, self.build_site)))
        P.field("Weather for", w)
        if self.weather_when == "forecast":
            P.field("Hours from now", Number(self.weather_hours, "h", 1, 0, 383, 0, fn=lambda v: setattr(self, "weather_hours", int(v))))
        elif self.weather_when == "past":
            day = QLineEdit(self.weather_day)
            day.setPlaceholderText("YYYY-MM-DD")
            day.editingFinished.connect(lambda: setattr(self, "weather_day", day.text().strip()))
            P.field("Date", day)
            P.field("Hour (UTC)", Number(self.weather_hour, "h", 1, 0, 23, 0, fn=lambda v: setattr(self, "weather_hour", int(v))))
        b = P.add(button("Get the weather here", self.get_weather,
                         "Fills the weather and the wind from Open-Meteo for the range's position"))
        b.setEnabled(s.where() is not None)
        P.add(label("This sends the range's latitude and longitude to Open-Meteo (open-meteo.com), only when you press it. "
                    "Free for non-commercial use; data CC BY 4.0." if s.where() is not None
                    else "Set the range's position under Where, or fetch a map, to get its weather.", "muted"))

    def get_weather(self):
        from .. import weather
        where = self.p.site.where()
        if where is None:
            return
        when, h, day, hour = self.weather_when, self.weather_hours, self.weather_day, self.weather_hour
        owner = self.p

        def done(got):
            if self.win.p is not owner:
                return
            self.win.begin("Get the weather")
            weather.apply(self.p.site, got)
            self.win.touch()
            self.wind_field = None
            self.build_site()
            self.draw()
            self.win.message(f"Weather for {got['time']}. " + " ".join(got["notes"][1:]))
        self.win.start(lambda prog, stop: weather.fetch(*where, when, h, day, hour), done, "Getting the weather")

    def wind_tools(self, P, s, put):
        P.head("Wind")
        P.field("Speed at 10 m", Number(s.wind, "m/s", 1, 0, 60, 1, fn=lambda v: (put("wind")(v), self.drop_wind())))
        P.field("From", Number(s.wind_dir, "°", 1, 0, 360, 0, fn=lambda v: (put("wind_dir")(v), self.drop_wind()))).setToolTip(
            "Direction the wind comes from, clockwise from north")
        if not hasattr(self, "wind_show"):
            self.wind_show, self.wind_method, self.wind_field = None, "quick", None
        P.field("Show over the ground", Choice([("Nothing", None), ("Wind at 10 m", "wind"), ("Air temperature at 10 m", "temp")], self.wind_show,
                                               lambda v: (setattr(self, "wind_show", v), self.draw_wind(), self.view.redraw())))
        P.field("Method", Choice([("Quick: hill rule", "quick"), ("Detailed: no air made or lost", "detailed")], self.wind_method,
                                 lambda v: (setattr(self, "wind_method", v), self.drop_wind())))
        P.add(label("Quick: the wind grows with height over each ground type and speeds up over crests by Taylor and Lee's guidelines. "
                    "Detailed: that wind changed as little as possible so that no air is made or lost. Rough: seconds, not the wind tunnel.", "muted"))
        f = getattr(self, "wind_field", None)
        if f is not None:
            P.add(label("<br>".join(f["notes"]), "muted"))

    def drop_wind(self):
        self.wind_field = None
        self.draw_wind()
        self.view.redraw()

    def draw_wind(self):
        """Arrows of the wind 10 m above the ground and a colour layer of its speed or of the air temperature."""
        from .. import rangewind
        v = self.view
        v.remove("wind")
        if not getattr(self, "wind_show", None) or self.tabs.index() != 0:
            v.corner_text("tr", "")
            return
        site, e = self.p.site, self.p.extent()
        half = float(min(e, max(v.distance() * .6, 500.0)))
        c = tuple(np.clip(v.focus()[:2], -e + half, e - half)) if e > half else (0.0, 0.0)
        key = (round(half, -1), round(c[0], -1), round(c[1], -1), site.wind, site.wind_dir, self.wind_method,
               hash(repr((site.strokes, site.cover_strokes, site.cover_import, site.kind, site.coast, site.weather.get("temp")))), id(site.map), id(site.cover_grid))
        if self.wind_field is None or self.wind_field.get("key") != key:
            if self.wind_method == "detailed":
                f = rangewind.detailed(site, site.wind, site.wind_dir, half, 32, centre=c)
            else:
                f = rangewind.quick(site, site.wind, site.wind_dir, half, 32, centre=c)
            self.wind_field = dict(f, key=key)
        f = self.wind_field
        X, Y = np.meshgrid(f["x"], f["y"])
        Z = f["ground"] + 10
        from .plots import shade
        if self.wind_show == "wind":
            val, lo, hi = f["speed"], 0.0, max(float(f["speed"].max()), 1e-6)
        else:
            val, lo, hi = f["temp"], float(f["temp"].min()), float(f["temp"].max()) + 1e-6
        n = X.shape[0]
        i = np.arange(n * n).reshape(n, n)
        a, b, cc, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
        V = np.c_[X.ravel(), Y.ravel(), f["ground"].ravel() + 1]
        v.mesh("windlayer", V, np.r_[np.c_[a, b, cc], np.c_[a, cc, d]], rgb=shade((val.ravel() - lo) / (hi - lo)), opacity=.55, light=False, over=True)
        step = f["x"][1] - f["x"][0]
        sp = np.maximum(f["speed"], 1e-9)
        L = .8 * step * f["speed"] / max(float(sp.max()), 1e-9)
        u, w = f["u"] / sp, f["v"] / sp
        tip = np.c_[X.ravel() + u.ravel() * L.ravel(), Y.ravel() + w.ravel() * L.ravel(), Z.ravel()]
        tail = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
        side = np.c_[-w.ravel(), u.ravel(), 0 * u.ravel()] * (.25 * L.ravel())[:, None]
        back = tip - np.c_[u.ravel(), w.ravel(), 0 * u.ravel()] * (.3 * L.ravel())[:, None]
        m = len(tail)
        P = np.r_[tail, tip, back + side, back - side]
        k = np.arange(m)
        v.lines("windarrows", P, np.r_[np.c_[k, k + m], np.c_[k + m, k + 2 * m], np.c_[k + m, k + 3 * m]], "text", 1.5, front=True)
        what = (f"Wind at 10 m, {self.wind_method}: {float(f['speed'].min()):.1f} to {float(f['speed'].max()):.1f} m/s" if self.wind_show == "wind"
                else f"Air temperature at 10 m: {lo:.1f} to {hi:.1f} °C") + ", from the faintest colour (lowest) to the strongest (highest)"
        v.corner_text("tr", what)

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
        job.staged.connect(lambda t: self.terrain_status.setText(f"Downloading terrain: {t.lower()}"))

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
                if getattr(self, "cover_after_map", False):
                    self.cover_after_map = False
                    if not hasattr(self, "river_depth"):
                        self.river_depth = 3.0
                    QTimer.singleShot(0, self.fetch_cover)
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
        mp = self.p.site.map                          # the map fetched last for this project, else the last typed position
        here = (mp.lat, mp.lon) if mp is not None and getattr(mp, "lat", None) is not None else \
            (float(settings.value("terrain/fetch_lat", 0)), float(settings.value("terrain/fetch_lon", 0)))
        la = Number(here[0], "°", 1, -85, 85, 5)
        lo = Number(here[1], "°", 1, -180, 180, 5)
        sz = Number(MAX_FETCH_WIDTH_M / 1000, "km", 1, 1, MAX_FETCH_WIDTH_M / 1000, 1)
        lay.addRow("Latitude (north is positive)", la)
        lay.addRow("Longitude (east is positive)", lo)
        small = QCheckBox("Smaller area")
        small.setToolTip("Fetch less than the whole grid, 1,224 km across")
        lay.addRow(small)
        lay.addRow("Width", sz)
        sz.setVisible(False)
        lay.labelForField(sz).setVisible(False)
        small.toggled.connect(lambda on: (sz.setVisible(on), lay.labelForField(sz).setVisible(on)))
        cov = check("Also fetch ground types and water (ESA WorldCover and OpenStreetMap)",
                    settings.value("terrain/fetch_cover", "false") == "true", lambda _: None,
                    "Sends the map square names, and a box 25 km across round each group of objects, to those services")
        lay.addRow(cov)
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        b.addButton("Download", QDialogButtonBox.ButtonRole.AcceptRole)
        b.accepted.connect(d.accept)
        b.rejected.connect(d.reject)
        lay.addRow(b)
        if d.exec():
            a = la.value(), lo.value(), (sz.value() if small.isChecked() else MAX_FETCH_WIDTH_M / 1000) * 1000
            settings.setValue("terrain/fetch_lat", a[0])
            settings.setValue("terrain/fetch_lon", a[1])
            settings.setValue("terrain/fetch_cover", "true" if cov.isChecked() else "false")
            self.cover_after_map = cov.isChecked()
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
                  button("+ Defence", lambda: self.start_add("defence"), "Missiles, a turret or a laser, alerted by the radars on the range"),
                  button("+ Air strip", lambda: self.start_add("airstrip"), "Interceptor jets that take off when a radar detects an aircraft")))
        if self.adding:
            P.add(label(f"Click on the grid to place the {'air strip' if self.adding == 'airstrip' else self.adding}. Esc cancels.", "warn"))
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
        kinds = [("Object", "object"), ("Radar", "radar")] + ([("Sonar", "sonar")] if water or it.kind == "sonar" else []) + \
            [("Receiver", "receiver"), ("Defence", "defence")]
        P.field("Type", Choice(kinds, it.kind, lambda k: QTimer.singleShot(0, lambda: self.change_type(k)))).setToolTip(
            "Make it another kind of item. Its name, place and path stay")
        P.add(row(button("Copy", self.copy_item, "Ctrl+C"), button("Paste", self.paste_item, "Ctrl+V"),
                  button("Duplicate", self.duplicate_item, "Ctrl+D")))
        if it.kind == "object":
            P.field("Model", Choice([(m.name, m.id) for m in p.models], it.model, put("model", True)))
            P.add(row(button("Edit model", lambda: self.win.edit_model(it.model), "Open this shape in the Model tab"),
                      button("Zoom to object", self.frame, "F")))
        else:
            P.add(button("Zoom to object", self.frame, "F"))
        if it.kind == "object":
            self.mission_fields(P, it)
            self.strike_fields(P, it)
        P.head("Position")
        P.field("East", Number(it.pos[0], "m", 1, digits=2, fn=pos(0)))
        P.field("North", Number(it.pos[1], "m", 1, digits=2, fn=pos(1)))
        g = float(p.site.height(it.pos[0], it.pos[1]))
        if it.kind in GROUNDED:                                # measured from the top of its base, or from the sea
            foot = p.site.footing(it.pos[0], it.pos[1])
            P.field("Height above the sea" if bool(p.site.is_water(it.pos[0], it.pos[1])) else "Height above its base",
                    Number(it.pos[2] - foot, "m", 1, 0, 100_000, 2, fn=lambda v: pos(2)(foot + v)))
            if not p.site.is_water(it.pos[0], it.pos[1]):
                P.add(label(f"It stands on a level base {BASE:g} m square whose top is at {foot:.1f} m, the highest ground under it.", "muted"))
        else:
            P.field("Height above sea", Number(it.pos[2], "m", 1, -11000, 100_000, 2, fn=pos(2)))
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

    def strike_fields(self, P, it):
        """Side, the missile an aircraft carries, and its targets in order (battle.py)."""
        P.head("Strike game")

        def edit(fn):
            self.win.begin("Change strike settings")
            fn(self.p.item(it.id))
            self.changed(True)

        def move(k, d):
            def f(q):
                q.targets[k], q.targets[k + d] = q.targets[k + d], q.targets[k]
            edit(f)
        P.field("Side", Choice([("Player", "player"), ("Defender", "defender")], it.side, lambda v: edit(lambda q: setattr(q, "side", v)))).setToolTip(
            "Aircraft of different sides fire missiles at one another when they detect each other inside missile range")
        names = [("None", None)] + [(f"{x.name}, {x.country}", x.name) for x in defence.systems().values()]
        P.field("Weapon", Choice(names, it.weapon, lambda v: edit(lambda q: setattr(q, "weapon", v)))).setToolTip(
            "The missile this aircraft fires to kill an aircraft or strike a target. Its range, speed and count come from the table; estimates are listed under Assumptions")
        if it.weapon:
            m = battle.missile_for(it.weapon)
            P.add(label(f"{m.name}: {m.range / 1000:g} km, {m.speed:.0f} m/s, {m.count} carried" + (f". Estimated: {', '.join(m.estimated)}." if m.estimated else "."), "muted"))
        if it.weapon:
            P.field("Missiles carried", Number(float(it.missiles if it.missiles is not None else battle.missile_for(it.weapon).count), "", 1, digits=0,
                                              fn=lambda v: edit(lambda q: setattr(q, "missiles", max(0, int(v)))))).setToolTip(
                "How many missiles this aircraft can fire. Each launch uses one. Zero: it only flies")
        P.add(label("Targets, in order of operations", "muted"))
        here = [x for x in (self.p.item(i) for i in it.targets)]
        for k, x in enumerate(here):
            if x is None:
                continue
            P.add(row(label(f"{k + 1}. {x.name}"),
                      button("Up", lambda k=k: k and move(k, -1), "Strike this one earlier"),
                      button("Down", lambda k=k: k < len(here) - 1 and move(k, 1), "Strike this one later"),
                      button("Remove", lambda k=k: edit(lambda q: q.targets.pop(k)), "Take it off the list")))
        other = [x for x in self.p.items if x.id != it.id and x.id not in it.targets and x.kind != "object"]
        if other:
            P.field("Add target", Choice([("Choose...", None)] + [(x.name, x.id) for x in other], None,
                                            lambda v: v is not None and edit(lambda q: q.targets.append(v))))

    def answer_fields(self, P, it, put):
        """The weapon that answers an alert, and how far it reaches."""
        S, gun = defence.systems(), it.kind == "defence"
        P.head("Weapon" if gun else "Answered by")
        s = S.get(it.system)
        if gun:
            P.add(label(*self.alert_note(it)))
            P.field("Class", Choice([(n, k) for k, n in defence.CLASSES.items()], s.kind if s else None, lambda k: put("system", True)(defence.first(k))))
            names = [(f"{x.name}, {x.country}", x.name) for x in S.values() if s is None or x.kind == s.kind]
        else:
            names = [("Nothing", None)] + [(f"{x.name}, {x.country}", x.name) for x in S.values() if not x.jet]
        if gun and s is not None and s.jet:
            self.strip_fields(P, it, put)
            return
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

    def alert_note(self, it):
        """(which radar alerts a defence, the kind of label)."""
        radars = [e for e in self.p.emitters() if e.kind == "radar"]
        if not radars:
            return "There is no radar on the range to alert it.", "warn"
        t = np.array([self.now()])
        e = min(radars, key=lambda e: float(np.linalg.norm(e.position(t) - it.position(t))))
        d = float(np.linalg.norm(e.position(t) - it.position(t)))
        if d > e.limit:
            return (f"Not active: its closest radar, {e.name}, is {dist_text(d)} away and reaches {dist_text(e.limit)}. Place it within that range.", "warn")
        return f"Alerted by its closest radar, {e.name}, {dist_text(d)} away.", "muted"

    def strip_fields(self, P, it, put):
        """The planes that stand on an air strip, and how they answer."""
        have, S = defence.planes(it), defence.systems()
        P.add(label("Planes on the strip", wrap=False))
        for x in S.values():
            if x.jet:
                def count(v, n=x.name):
                    put("planes", True)({**defence.planes(it), n: int(v)})
                j = x.jet
                P.field(x.name, Number(have.get(x.name, 0), "", 1, 0, 99, 0, fn=count)).setToolTip(
                    f"{x.country}. Dashes at Mach {j.dash:g}, cruises at Mach {j.cruise:g}, reaches {j.radius / 1000:,.0f} km. Carries {j.missiles} {j.missile}, "
                    f"which reach {j.missile_range / 1000:g} km at Mach {j.missile_mach:g}" + (f". Educated guesses: {', '.join(x.estimated)}" if x.estimated else ""))
        there = [S[n] for n, k in have.items() if k > 0 and n in S]
        if not there:
            P.add(label("The strip has no planes, so it answers nothing.", "warn"))
            return
        one = there[0]
        P.add(label(f"Jets take off {one.reaction / 60:g} minutes after its closest radar detects an aircraft within their reach. Each jet takes one aircraft, and "
                    "an aircraft that is met counts as destroyed.", "muted"))
        far = [(km, (one.reaction + float(one.jet.time(km * 1000))) / 60) for km in (50, 200, 500)]
        P.add(label(f"{one.name}: " + ", ".join(f"{km} km away is met after {m:.0f} min" for km, m in far) + ".", "muted"))
        quick = [i for i in self.p.items if i.id != it.id and i.kind in ("radar", "receiver", "defence") and (q := defence.reach_of(i))[0] and not (q[1] and q[1].jet)]
        if quick:
            P.add(label(f"{quick[0].name} answers with {quick[0].system or 'a typed range'}, which is quicker than any jet. Set its answer to Nothing, or remove it, "
                        "to see the jets work alone.", "muted"))
        if self.p.sim["duration"] < one.reaction + 60:
            P.add(label(f"The run lasts {self.p.sim['duration']:g} s, so no jet gets there. Fly a longer path, or type a longer mission time under Simulate: 900 s or more.", "warn"))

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
                P.field("Polarization", Choice([("Vertical", "V"), ("Horizontal", "H"), ("Circular, same sense back", "CS"),
                                                ("Circular, opposite sense back", "CO")], it.pol, put("pol"))).setToolTip(
                    "Circular, same sense: what air-traffic radars receive to see through rain; a single bounce comes back in the other sense")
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
                P.field("Polarization", Choice([("Same as the radar", "same"), ("Vertical", "V"), ("Horizontal", "H"), ("Circular, same sense", "CS"),
                                                       ("Circular, opposite sense", "CO")], it.rx_pol, put("rx_pol")))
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
        self.fit_time()
        P, p = self.sim_panel, self.p
        P.reset()

        def put(k, conv=float):
            def f(v):
                self.win.begin("Change simulation", "sim" + k)
                p.sim[k] = conv(v)
                if k == "auto":
                    QTimer.singleShot(0, self.build_sim)
                self.win.touch()
                self.update_strips()
            return f
        self.run_b = P.add(row(button("Run", self.run, "Calculate the whole path", primary=True),
                               button("Fly step by step", self.fly, "Calculate only the present moment as the aircraft flies, and keep each step. "
                                      "Changing the path ahead keeps the part already flown")))
        self.sync_steps()
        auto = bool(p.sim.get("auto"))
        P.field("Mission time", Choice([("As long as the mission", True), ("Typed", False)], auto, put("auto", bool))).setToolTip(
            "The simulated time, second for second as the aircraft flies. How fast it plays is the run time, beside Play")
        if not auto:
            P.field("Length", Number(p.sim["duration"], "s", 1, 1, 36000, 1, fn=put("duration")))
        elif p.mission_time() is None:
            P.add(label(f"Nothing on the range says how long the mission is, so it runs for {p.sim['duration']:g} s. Draw a path that enters a radar's range, "
                        "or type a length.", "muted"))
        else:
            P.add(label(f"{p.sim['duration']:,.0f} s: to the last waypoint, or until an aircraft on a constant course has left every radar's range.", "muted"))
        P.field("Steps", Number(p.sim["samples"], "", 1, 2, 2000, 0, fn=put("samples", int))).setToolTip(
            f"How many moments of the mission are calculated: now one every {p.sim['duration'] / max(1, p.sim['samples'] - 1):.3g} s. "
            "Only those within a radar's or sonar's range cost time")
        self.build_echoes(P)
        P.head("Calculation")
        P.add(*self.win.calc_checks("edges", "bounces", "heat", "gpu"))
        P.head("Now")
        self.readout = P.add(label("", wrap=True))
        P.head("Key")
        self.key = P.add(_Key())
        if any(i.kind in ("radar", "defence") for i in p.items):
            P.add(label("Dashed ring: the furthest a radar can detect. Solid ring: where a weapon can answer.<br>"
                        + "<br>".join(f"<span style='color:{theme.c(RING[k])}'>●</span> <b>{s}</b>: {RING_TEXT[k]}" for k, s in enumerate(defence.STATES))))
        if any(i.kind == "object" and (i.targets or i.weapon) for i in p.items):
            P.add(label("<br>".join(f"<span style='color:{theme.c(c)}'>{g}</span> <b>{n}</b>" for g, n, c in KEY_STRIKE)))
        self.glow.build(P)
        P.head("Assumptions and warnings")
        self.notes = P.add(label("", "muted"))
        P.add(label("Objects and terrain are locked while this tab is open.", "muted"))
        self.update_strips()

    def build_echoes(self, P):
        """Where the run takes each radar's echo from: a pattern from another tab or a file, or its own calculation."""
        P.head("Radar cross section")
        objs = {i.model: i for i in self.p.items if i.kind == "object" and self.p.model(i.model)}
        for e in self.p.emitters():
            for mid in objs:
                got = pattern.find(self.p, mid, e.freq, e.kind == "sonar", e.pol)
                f = f"{e.freq / 1e3:.4g} kHz" if e.kind == "sonar" else f"{e.freq / 1e9:.4g} GHz"
                m = self.p.model(mid).name
                P.add(label(f"<b>{e.name}</b>, {f}: " + (f"uses the pattern of {m} already worked out, {len(got['data']['dirs']):,} directions." if got else
                                                         f"no pattern of {m} at this frequency and polarisation: the first run works it out, and Radar Profile and the Small Scale Range then show it too."), "muted"))
        P.add(row(button("Import pattern…", self.win.import_echo, "Use a 3D RCS pattern exported from the Small Scale Range or Radar Profile"),
                  button("Work out in Radar Profile", self.to_profile, "Open Radar Profile set to this radar and object. What it works out is used here, "
                         "for every run and path")))

    def to_profile(self):
        """Open Radar Profile on the first radar and object that have no pattern yet."""
        objs = list(dict.fromkeys(i.model for i in self.p.items if i.kind == "object" and self.p.model(i.model)))
        pairs = [(e, m) for e in self.p.emitters() for m in objs]
        if not pairs:
            self.win.message("Place a radar and an object first", "warn")
            return
        e, m = next(((e, m) for e, m in pairs if pattern.find(self.p, m, e.freq, e.kind == "sonar", e.pol) is None), pairs[0])
        self.win.report_tab.opt.update(model=m, seen=e.id, view="all")
        self.win.show_tab(3)

    def pattern_fits(self, e):
        """Whether an imported pattern serves a run here, in a sentence."""
        r = e["data"]
        if not any(i.kind == "object" and i.model == r["model_id"] for i in self.p.items):
            return "No object here flies this model yet: choose it for an object under Objects"
        if not any(pattern.find(self.p, r["model_id"], i.freq, i.kind == "sonar", i.pol) is e for i in self.p.emitters()):
            return (f"No radar here works at its frequency and polarisation ({r['freq'] / 1e9:.4g} GHz, {r['pol']}), so runs do not use it" if not r["sonar"]
                    else f"No sonar here works at its frequency ({r['freq'] / 1e3:.4g} kHz), so runs do not use it")
        return "Runs here use it"

    def fit_time(self):
        """The run's length follows the mission, except while a step-by-step run keeps its steps."""
        if self.stepper is None:
            self.p.fit_time()

    def set_loop(self, on):
        """Play only the marked section, over and over; with none marked, the part of the mission shown."""
        s = self.strips
        if on and s.loop is None:
            s.mark(*s.view)
        s.looping = on and s.loop is not None
        self.loop_b.setChecked(s.looping)
        s.update()

    def mark_end(self, k):
        """Put A (0) or B (1) at the handle; the other end stays, or is the mission's own when it lies on the wrong side."""
        s, d = self.strips, self.p.sim["duration"]
        a, b = s.loop or (0.0, d)
        a, b = (self.t, b if b > self.t else d) if k == 0 else (a if a < self.t else 0.0, self.t)
        s.mark(a, b)
        self.set_loop(s.loop is not None)

    def show_slow(self):
        """The parts of the mission round its actions, which play slowly and with the camera on them."""
        r, on, zoom = self.result(), self.slow_b.isChecked(), self.zoom_b.isChecked()
        self.zoom_b.setEnabled(on)
        some = simulate.actions(self.p, r, r.get("done")) if r and on and not self.stale() else []
        self.queue.set(director.parts(some, self.p.sim["duration"], zoom))
        self.strips.slow = [(x.a, x.b) for x in self.queue.parts]
        self.strips.update()
        if not (on and zoom):
            self.flying.back()
        self.show_rate()

    def advance(self, dt):
        """The mission time dt seconds of playback from now."""
        a, b = self.strips.loop if self.strips.looping else (0.0, self.p.sim["duration"])
        if self.queue.t != self.t:
            self.queue.seek(self.t)
        return self.queue.advance(dt, self.rate, min(self.slow_w.value(), self.rate), a, b)

    def set_rate(self, x):
        """Playback speed only: the results do not depend on it."""
        self.rate = float(np.clip(x, .05, 3600))
        self.show_rate()

    def show_rate(self):
        self.run_w.set(self.p.sim["duration"] / self.rate)
        self.rate_l.setText(f"× {self.rate:.3g}" + (" (real time)" if abs(self.rate - 1) < .005 else ""))
        q = self.queue
        part = q.now if q.t == self.t and q.now else next((x for x in q.parts if x.a <= self.t < x.b), None)
        self.action_l.setText(f"× {min(self.slow_w.value(), self.rate):.3g}: {part.nearest(self.t)['text']}" if part else "")

    def result(self):
        r = self.p.results.get("sim")
        return r["data"] if r else None

    def stale(self):
        r = self.p.results.get("sim")
        return bool(r) and r["key"] != self.p.fingerprint()

    def run(self):
        self.stepper = None
        self.fit_time()
        q = self.p.snapshot()
        key = q.fingerprint()

        def done(r):
            self.win.share_all(simulate.take_patterns(r))          # a pattern the run had to make is the project's, shown in the other tabs
            self.p.results["sim"] = dict(key=key, data=r)
            self.win.dirty = True
            self.update_strips()
            self.draw()
            self.win.message("Simulation finished")
        self.win.start(lambda prog, stop: simulate.run(q, prog, stop), done, "Simulating")

    # ------------------------------------------------------------ step by step
    def fly(self):
        """Start a step-by-step run from the beginning, and play it."""
        if self.win.job:
            self.win.message("Something is already being calculated. Wait for it, or press Stop", "warn")
            return
        self.stepper = None
        self.fit_time()
        q = self.p.snapshot()

        def done(s):
            self.stepper = s
            self.win.share_all(s.new)
            s.new = []
            self.keep_steps()
            self.set_time(0)
            if not self.playing:
                self.toggle_play()
        self.win.start(lambda prog, stop: simulate.Stepper(q), done, "Getting ready to fly")

    def keep_steps(self):
        s = self.stepper
        self.p.results["sim"] = dict(key=self.p.fingerprint(), data=s.result())
        self.win.dirty = True
        self.update_strips()
        self.draw_signals()
        self.view.redraw()

    def sync_steps(self):
        """After an edit: a changed path ahead keeps the flown part; any other change clears the step-by-step run."""
        s = self.stepper
        if s is None or self.p.results.get("sim", {}).get("key") == self.p.fingerprint():
            return
        try:
            s.replan(self.p)
        except ValueError:
            self.stepper = None
            self.p.results.pop("sim", None)
            self.win.message("The scene changed, so the step-by-step run was cleared")
            return
        self.p.results["sim"] = dict(key=self.p.fingerprint(), data=s.result())

    def step_to(self, t):
        """Calculate in the background up to time t. Returns the latest time already calculated."""
        s = self.stepper
        need = int(np.searchsorted(s.t, t, "right"))
        if need > s.done and not self.win.job:
            upto = min(need + 1, len(s.t))
            self.win.start(lambda prog, stop: (s.step(upto, prog, stop), s)[1], lambda _: self.keep_steps(), "Flying")
        return float(s.t[s.done - 1]) if s.done else 0.0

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
        done = r.get("done") if r else None
        ev = [e for e in simulate.events(self.p, r, done) if self.p.item(e["item"]) and self.p.item(e["object"])] if r and not self.strips.stale else []
        self.strips.set(rows, np.asarray(r["t"]) if r else np.array([0, 1.]), done, ev, self.p.sim["duration"])
        self.step_note.setText("" if done is None or done >= len(r["t"]) else
                               f"Step by step: {done} of {len(r['t'])} steps calculated" + (", waiting for the calculation" if self.win.job else ""))
        if self.tabs.index() == 2 and hasattr(self, "notes"):
            w = list(r["warnings"]) if r else []
            if r and r.get("battle"):
                w.insert(0, "Scenario result\n" + "\n".join(r["battle"]["summary"]))
            if self.strips.stale:
                w.insert(0, "Out of date: the scene has changed. Press Run again.")
            self.notes.setText("\n\n".join(w) or "None")
        self.update_signal()
        self.show_slow()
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
        if s == simulate.FAR:
            lines.append(f"Distance: {dist_text(x['rt'][i])}. Its echo is worked out only within the radar's range")
        elif s != simulate.NO_PATH:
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
                    else f", a {a['plane']} took off at {a['launch']:.0f} s, met it at {a['hit']:.0f} s and destroyed it" if a.get("plane")
                    else f", fired at {a['launch']:.1f} s, met at {a['hit']:.1f} s" + (
                        f", {len(a['shots'])} shots" if len(a.get("shots", [])) > 1 else "") + f", {100 * a.get('chance', 1):.0f}% chance destroyed")
                lines.append(f"{it.name}: {when}" if it.planes or a.get("plane") else f"{it.name}, {it.system or 'typed range'}: {when}" if it.kind == "defence" else f"Answered by {it.system or 'typed range'}: {when}")
        h = next((h for h in self.result().get("heat", []) if h["object"] == x["object"]), None)
        if h is not None and np.isfinite(h["hottest"][i]):
            lines.append(f"Hottest skin: {h['hottest'][i]:.0f} °C")
            lines += [f"<b>Failed:</b> {f['layer']} {hot.KINDS[f['kind']]}, after {f['time']:.0f} s" for f in h["failures"] if f["time"] <= self.t]
        self.readout.setText("<br>".join(lines))

    def toggle_play(self):
        if self.tabs.index() != 2:
            return
        self.playing = not self.playing
        if self.playing and self.strips.looping:
            a, b = self.strips.loop
            if not a <= self.t < b:
                self.t = a
        elif self.playing and self.t >= self.p.sim["duration"]:
            self.t = 0
        self.play_b.setText("⏸ Pause" if self.playing else "▶ Play")
        self.ticked = time.perf_counter()
        self.timer.start() if self.playing else self.timer.stop()

    def tick(self):
        now = time.perf_counter()
        dt = min(now - (self.ticked or now), .25)                  # by the clock, so the run time holds even when drawing is slow
        before, t = self.t, self.advance(dt)
        self.ticked = now
        if self.stepper is not None and self.result() is not None and self.result().get("done", 0) < len(self.stepper.t):
            got = min(t, max(self.step_to(t), before))         # the clock waits for the calculation
            if got < t:
                self.queue.hold(got)
                t = got
        if self.strips.looping and t >= self.strips.loop[1]:
            t = self.strips.loop[0]
        elif t >= self.p.sim["duration"]:
            t = self.p.sim["duration"]
            self.toggle_play()
            self.flying.back()
        elif self.zoom_b.isChecked() and self.flying.follow(self.p, self.queue.now, t, dt) and not self.ground_timer.isActive():
            self.ground_timer.start()                              # finer ground where the camera now is
        self.set_time(t)

    def timeline_zoomed(self):
        """The signal plot and the bar under the strips follow the part of the mission shown."""
        s = self.strips
        (a, b), whole = s.view, s.whole
        self.whole_b.setVisible(not whole)
        self.along.setVisible(not whole)
        self.along.blockSignals(True)                              # thousandths of a second
        self.along.setRange(0, round(1000 * (s.span - (b - a))))
        self.along.setPageStep(max(1, round(1000 * (b - a))))
        self.along.setSingleStep(max(1, round(100 * (b - a))))
        self.along.setValue(round(1000 * a))
        self.along.blockSignals(False)
        self.signal.view = s.view
        self.signal.update()

    def set_time(self, t):
        d = self.p.sim["duration"]
        self.t = float(np.clip(t, 0, d))
        f = lambda s: f"{int(s) // 60:02d}:{int(s) % 60:02d}"
        self.clock.setText(f"Mission {f(self.t)} / {f(d)}")
        self.show_rate()
        self.strips.go(self.t, self.timer.isActive())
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
        moves = any(i.kind in ("radar", "receiver", "sonar", "defence") for i in self.p.items) or sky.any_weather(self.p.site)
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
        s = defence.systems().get(it.system)
        if it.kind != "defence" or s is not None and s.jet:      # a landing strip stays where it lies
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
        self.draw_battle(r, now)
        if not r:
            return
        for a in r.get("answers", []):
            it = self.p.item(a["item"])
            if it is None or a.get("hit") is None or a.get("plane"):         # jets are drawn from the time-ordered pass (draw_battle)
                continue
            k, s = f"{it.id}_{a['object']}", defence.reach_of(it)[1]
            laser = s is not None and s.guidance == "laser"
            for j, x in enumerate(a.get("shots") or [a]):
                q = f"{k}_{j}"
                if laser and x["hit"] <= now < x["hit"] + effects.BEAM:
                    v.lines(f"fxbeam{q}", np.array([it.position(now)[0], x["at"]]), [[0, 1]], "error", 3, 1, front=True)
                go = effects.shot(x, now, it.position(x["launch"])[0])
                if go is not None and a.get("plane"):
                    v.lines(f"fxtrail{q}", np.array([go[1], go[0]]), [[0, 1]], "weak", 2, .5, front=True)
                    v.mesh(f"fxshot{q}", *markers.mesh("plane"), "weak")
                    v.place(f"fxshot{q}", effects.turn(effects.bearing(np.asarray(x["at"]) - go[1])), go[0], 30 * self.px_at(go[0]))
                elif go is not None and not laser:
                    v.lines(f"fxtrail{q}", np.array([go[1], go[0]]), [[0, 1]], "weak", 2, .5, front=True)
                    v.mesh(f"fxshot{q}", *effects.ball(go[0], effects.SHOT_DOT * self.px_at(go[0])), "weak", light=False)
                f = effects.burst(x, now)
                if f is not None:
                    at = np.asarray(x["at"], float)
                    v.mesh(f"fxburst{q}", *effects.ball(at, (8 + 30 * f) * self.px_at(at)), "weak" if f < .4 else "error", opacity=1 - .8 * f)

    def draw_battle(self, r, now):
        """Target numbers (in order of operations), and from the kill on: the crash of each aircraft and its wreck."""
        v = self.view
        for o in self.p.items:
            if o.kind != "object":
                continue
            for k, i in enumerate(o.targets):
                x = self.p.item(i)
                if x is not None:
                    v.label(f"fxorder{o.id}_{k}", np.asarray(x.position(now)[0], float) + [0, 0, 20], f"{k + 1}  {o.name}", "target")
        for k, f in ((r or {}).get("fitted") or {}).items():           # the route as adjusted to reach the targets, apart from the drawn one
            o = self.p.item(int(k))
            if o is not None and len(f["points"]):
                P = np.vstack([np.asarray(o.pos, float)] + [np.asarray(q[:3], float) for q in f["points"]])
                v.lines(f"fxfit{o.id}", P, np.c_[np.arange(len(P) - 1), np.arange(1, len(P))], "target", 2, .8, front=True)
        b = (r or {}).get("battle")
        if not b:
            return
        t = np.asarray(r["t"], float)
        get = lambda d, k: d[k] if k in d else d.get(str(k))
        names = b.get("names", {})
        nm = lambda k: get(names, k) or "?"
        end = int(np.searchsorted(t, now, "right"))
        for j in b.get("jets", []):                                   # responding aircraft, from take-off until they are killed
            born, X = get(b.get("born", {}), j["id"]), get(b["tracks"], j["id"])
            down = get(b["killed"], j["id"])
            if born is None or X is None or now < born:
                continue
            P = np.asarray(X, float)
            at = P[max(end - 1, 0)]
            v.mesh(f"fxjet{j['id']}", *markers.mesh("plane"), "launch" if down is None or now < down[0] else "kill")
            v.place(f"fxjet{j['id']}", effects.turn(effects.bearing(P[min(end, len(P) - 1)] - at) if end < len(P) and end > 1 else 0.0), at, 30 * self.px_at(at))
            k0 = int(np.searchsorted(t, born))
            if end - k0 >= 2:
                v.lines(f"fxjettrail{j['id']}", P[k0:end], np.c_[np.arange(end - k0 - 1), np.arange(1, end - k0)], "launch", 1.5, .6, front=True)
        for f in b.get("flights", []):                                 # missiles in the air
            if f["launch"] <= now <= f["arrive"] + 1e-9:
                u = (now - f["launch"]) / max(f["arrive"] - f["launch"], 1e-9)
                a_, b_ = np.asarray(f["from"], float), np.asarray(f["to"], float)
                P = a_ + u * (b_ - a_)
                k = f"{f['shooter']}_{f['target']}_{f['launch']:.1f}"
                v.lines(f"fxflight{k}", np.array([a_, P]), [[0, 1]], "launch", 2, .6, front=True)
                v.mesh(f"fxmark{k}", *effects.ball(P, effects.SHOT_DOT * self.px_at(P)), "launch", light=False)
        for m in b["crashes"]:
            if now < m["when"]:
                continue
            X = np.asarray(get(b["tracks"], m["object"]), float)
            n = end
            k0 = int(np.searchsorted(t, m["when"]))
            if n - k0 >= 2:
                v.lines(f"fxcrashpath{m['object']}", X[k0:n], np.c_[np.arange(n - k0 - 1), np.arange(1, n - k0)], "kill", 3, front=True)
            if now >= m["t"]:
                at = np.asarray(m["at"], float)
                v.points(f"fxcrash{m['object']}", at[None], "kill", 14)
                v.label(f"fxcrashtext{m['object']}", at + [0, 0, 15], f"{nm(m['object'])}, killed by {nm(m['by'])} at {battle.clock(m['when'])}", "kill")

    def px_at(self, P):
        """Metres per screen point at a place."""
        v = self.view
        return float(np.linalg.norm(np.asarray(P) - v.eye()) * np.tan(np.radians(v.camera.GetViewAngle() / 2)) * 2 / max(v.height(), 1))

    def draw_weather(self):
        """Rain or snow, fog and cloud around where the camera looks: carried by the wind on the graphics card when there
        is one and animation is on (sky.Sky), else standing still."""
        v = self.view
        v.remove("wx")
        site = self.p.site
        w = {**air.CLEAR, **site.weather}
        c = v.focus()
        whole = max(self.p.extent(), 100.0)                 # the whole grid of the range (ROADMAP 0.3)
        half = float(np.clip(.8 * v.distance(), 100.0, whole))   # rain and cloud round the view: thinner as it widens
        ground = lambda x, y: site.surface(x, y)
        moving = self.anim and sky.available() and sky.any_weather(site)
        if moving:
            self.draw_sky(w, c, half)
        else:
            self.sky = None
            self.draw_still_weather(w, c, half, ground)
        for j, (V, F, op) in enumerate(effects.fog(w, (0.0, 0.0), whole, ground, n=48)):     # fog over the whole grid
            v.mesh(f"wxfog{j}", V, F, "hidden", opacity=op, light=False)

    def draw_sky(self, w, c, half):
        """The moving weather: rebuilt when the weather, its zones, the wind or the ground change."""
        site, v, t = self.p.site, self.view, self.anim_time()
        key = repr((site.weather, site.weather_zones, site.wind, site.wind_dir, site.strokes, id(site.map), site.kind))
        if getattr(self, "sky", None) is None or self.sky_key != key:
            self.sky, self.sky_key, self.sky_t = sky.Sky(site), key, t
        dt = t - self.sky_t
        self.sky_t = t
        got = self.sky.frame(c[:2], half, dt if 0 <= dt <= 1 else 0.0)            # a jump of the clock moves nothing
        P, shown = got["rain"]
        if shown.any():
            P = P[shown]
            if w["temp"] <= 0:
                v.points("wxsnow", P, "text", 3)
            else:
                g = site.surface(P[:, 0], P[:, 1])
                v.lines("wxrain", *effects.streaks(P[:, 0], P[:, 1], P[:, 2], g, self.sky.top), "outside", 1, .55)
        P, shown = got["cloud"]
        if shown.any():
            P = P[shown]
            mesh = effects.puffs(P[:, 0], P[:, 1], P[:, 2], self.sky.base, self.sky.cloud_top, half)
            v.mesh("wxcloud", *mesh, "text", opacity=.35 + .3 * float(shown.mean()), smooth=True)

    def draw_still_weather(self, w, c, half, ground):
        v = self.view
        drops = effects.falling(w, c, half, ground, self.anim_time() if self.anim else 0.0)
        if drops:
            kind, V, S = drops
            if kind == "rain":
                v.lines("wxrain", V, S, "outside", 1, .55)
            else:
                v.points("wxsnow", V, "text", 3)
        cl = effects.clouds(w, c, half, self.anim_time() if self.anim else 0.0)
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
            M.addAction("Zoom to object\t" + keys.key("frame"), later(self.frame))
            if self.p.model(it.model):
                M.addAction("Open its model", later(lambda: (self.win.model_tab.open(it.model), self.win.show_tab(1))))
            M.addAction("Choose nothing", later(lambda: self.select(None)))
            M.addSeparator()
            M.addAction("Copy\t" + keys.key("copy"), later(self.copy_item))
            M.addAction("Duplicate\t" + keys.key("duplicate"), later(self.duplicate_item))
            M.addAction("Remove it\t" + keys.key("delete"), later(self.delete))
            M.addSeparator()
        M.addAction("Show the whole range\t" + keys.key("home"), later(self.home))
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
        if tab == 0 and self.brush in ("area", "river", "zone"):
            return self.draw_tool(kind, pt, left)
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
        if tab == 2 and kind == "hover":
            self.flown_tip(pt)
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
                    off = it.pos[2] - self.p.site.footing(it.pos[0], it.pos[1])
                    it.pos[0] += float((b - a)[0])
                    it.pos[1] += float((b - a)[1])
                    self.keep_inside(it)
                    if it.kind in GROUNDED:                          # these keep their height above their base, or the sea
                        it.pos[2] = self.p.site.footing(it.pos[0], it.pos[1]) + off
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
            self.win.begin("Add " + ("air strip" if kind == "airstrip" else kind))
            it = self.p.add_item(kind, g[0], g[1], model=self.p.models[-1].id if kind == "object" else None)
            self.sel = it.id
        self.win.message("")
        self.changed(True)

    # ------------------------------------------------------------ drawing
    def now(self):
        return self.t if self.tabs.index() == 2 else 0.0

    def on_camera(self):
        self.flying.taken()
        self.glow.place()
        self.place_items()
        self.ground_timer.start()

    def draw(self):
        self.draw_ground(False)
        self.draw_wind()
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

    def heights(self):
        """How many times taller heights are drawn on the range (1 to 50)."""
        try:
            return float(np.clip(float(self.win.settings.value("range/heights", 1.0)), 1, 50))
        except (TypeError, ValueError):
            return 1.0

    def draw_contours(self, x, y, Z):
        """Contour lines on the ground, at a round height step giving about a dozen lines over the visible relief."""
        lo, hi = float(Z.min()), float(Z.max())
        if self.win.settings.value("range/contours", "true") != "true" or hi - lo < 1:
            self.view.remove("contours")
            return
        import contourpy
        step = next(g for g in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000) if (hi - lo) / g <= 14)
        gen = contourpy.contour_generator(y, x, Z, line_type=contourpy.LineType.Separate)
        P, S, k = [], [], 0
        for level in np.arange(np.ceil(lo / step) * step, hi, step):
            for ln in gen.lines(level):
                if len(ln) < 2:
                    continue
                P.append(np.c_[ln[:, 1], ln[:, 0], np.full(len(ln), level + .002 * (hi - lo) + .1)])
                S.append(np.c_[np.arange(len(ln) - 1), np.arange(1, len(ln))] + k)
                k += len(ln)
        if P:
            self.view.lines("contours", np.concatenate(P), np.concatenate(S), "muted", 1, .6)
        else:
            self.view.remove("contours")
        return step

    def draw_ground(self, redraw=True):
        v, site, e = self.view, self.p.site, self.p.extent()
        v.set_heights(self.heights())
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
        typed = bool(site.cover_strokes or site.cover_import or site.cover_grid is not None or any(k[0] == "river" for k in site.strokes))
        if typed:                                          # ground types tint the ground; trees and rocks stand in forest and on rock
            from .. import ground
            k = site.cover(X, Y).ravel()
            tint = np.array([COVER_RGB[n] for n in ground.names()] + [(0, 0, 0)])[np.where(k == ground.UNSET, len(ground.names()), k)]
            on = (k != ground.UNSET)[:, None] & ~((h < 0)[:, None] & site.has_water())
            col = np.where(on, .3 * col + .7 * tint, col)
        gx, gy = np.gradient(Z * self.heights(), x, axis=0), np.gradient(Z * self.heights(), y, axis=1)     # shaded as drawn
        sh = np.clip(1 + .9 * (-gx + gy) / np.sqrt(1 + gx ** 2 + gy ** 2), .45, 1.5).ravel()[:, None]
        self.draw_cover_marks(typed)
        v.mesh("ground", V, F, rgb=(np.clip(col * sh, 0, 1) * 255).astype(np.uint8), smooth=True, light=False)
        contour = self.draw_contours(x, y, Z)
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
        k = self.heights()
        v.corner_text("br", f"Grid squares: {dist_text(step)}   Grid edge: {dist_text(e)} from the centre"
                      + (f"   Contours every {contour:g} m" if contour else "") + (f"   Heights drawn × {k:g}" if k > 1 else ""))
        v.corner_text("bl", site.map.credit if site.map else "", size=9)
        if redraw:
            v.redraw()

    def draw_cover_marks(self, typed):
        """A few hundred low-poly trees in forest areas and rocks on rock areas, as one mesh, at their real size."""
        site = self.p.site
        key = (repr(site.cover_strokes), repr(site.cover_import), id(site.cover_grid), len(site.strokes))
        if not typed:
            self.view.remove("covermarks")
            self._cover_key = None
            return
        if getattr(self, "_cover_key", None) == key and "covermarks" in self.view.actors:
            return
        from .. import ground
        pts = ground.scatter_points(site)
        self._cover_key = key
        self.view.remove("covermarks")
        if not pts:
            return
        forest = ground.types()[ground.index("forest")].cover
        tv, tf = markers.tree(forest)
        rv, rf = markers.rock(2.0)
        V, F, C, n = [], [], [], 0
        z = site.height(np.array([q[1] for q in pts]), np.array([q[2] for q in pts]))
        for (kind, x, y), g in zip(pts, z):
            a, b = (tv, tf) if kind == "forest" else (rv, rf)
            V.append(a + [x, y, g])
            F.append(b + n)
            C.append(np.tile([40, 95, 45] if kind == "forest" else [120, 115, 110], (len(b), 1)))
            n += len(a)
        self.view.mesh("covermarks", np.concatenate(V), np.concatenate(F), rgb=np.concatenate(C).astype(np.uint8))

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
        self.fit_time()
        v = self.view
        v.remove("item", "label", "path")
        self._bases = {}
        for it in self.p.items:
            col = "accent" if it.id == self.sel and self.tabs.index() == 1 else "mesh"
            m = self.p.model(it.model) if it.kind == "object" else None
            if m is not None:
                _, n, _ = face_geometry(m.V, m.F)
                sh = (.55 + .35 * np.clip(n[:, 2], -1, 1) + .1 * n[:, 0])[:, None]
                rgb = (np.clip(np.array(theme.rgb(col)) * (.4 + sh * .7), 0, 1) * 255).astype(np.uint8)
                v.mesh(f"item{it.id}", m.V, m.F, rgb=rgb, light=False)
            else:
                wet = bool(self.p.site.is_water(it.pos[0], it.pos[1]))
                shape = markers.shape_for(it.kind, defence.systems().get(it.system) if it.kind == "defence" else None, wet)
                c = col if col == "accent" else {"radar": "weak", "sonar": "outside", "defence": "error"}.get(it.kind, "detected")
                split = markers.turning(shape)
                if split is None:
                    V, F = markers.mesh(shape)
                    v.mesh(f"item{it.id}", V, F, c, rgb=markers.airstrip_rgb(theme.rgb(c)) if shape == "airstrip" else None)
                else:                                   # the base stays; only the head turns, round its pivot
                    v.mesh(f"item{it.id}", split[0], split[1], c)
                    v.mesh(f"itemhead{it.id}", split[2], split[3], c)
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

    def stand(self, it, P, s):
        """Draw the level base under a land sensor, as wide as its marker, and a mast up to the sensor. Returns where the marker stands."""
        strip = it.kind == "defence" and markers.shape_for(it.kind, defence.systems().get(it.system)) == "airstrip"
        side = max(BASE, (5.2 if strip else .9) * s)
        key = (round(P[0], 3), round(P[1], 3), round(side, 2 if side > 10 else 3))
        if self._bases.get(it.id, (None,))[0] != key:
            V, F, top = markers.footing(self.p.site.height, P[0], P[1], side)
            self.view.remove(f"itembase{it.id}")
            if not strip or np.ptp(V[:, 2]) > 0:       # level ground needs no foundation under the paving
                self.view.mesh(f"itembase{it.id}", V, F, "mesh")
            self._bases[it.id] = (key, top)
        top = self._bases[it.id][1]
        self.view.remove(f"itemmast{it.id}")
        if P[2] > top + .8 * s:                                 # the sensor is above the drawn marker: a mast reaches it
            self.view.lines(f"itemmast{it.id}", np.array([[P[0], P[1], top], [P[0], P[1], P[2] - .8 * s]]), np.array([[0, 1]]), "mesh", 3)
            return np.array([P[0], P[1], P[2] - .8 * s])
        return np.array([P[0], P[1], max(P[2] - .8 * s, top)])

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
                at = P
                if it.kind in GROUNDED:                         # on its base on land; a boat or buoy floats at the surface
                    at = np.array([P[0], P[1], 0.0]) if self.p.site.is_water(P[0], P[1]) else self.stand(it, P, s)
                shape = markers.shape_for(it.kind, defence.systems().get(it.system) if it.kind == "defence" else None,
                                          bool(self.p.site.is_water(it.pos[0], it.pos[1])))
                split = markers.turning(shape)
                if split is None:
                    v.place(f"item{it.id}", effects.turn(self.facing(it)), at, s)
                else:
                    base = effects.turn(it.heading)
                    v.place(f"item{it.id}", base, at, s)
                    v.place(f"itemhead{it.id}", effects.turn(self.facing(it)), at + s * (base @ split[4]), s)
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
            if near > 2 * self.p.extent():                      # jets reach far beyond the grid
                continue
            if near > 0:                                        # just inside the outer ring where they are the same
                ring("near", min(near, .985 * far) if far else near, RING[now.get(it.id, 0)], False, 4)

    def draw_flown(self):
        """The part of the path flown so far, coloured by the chosen strip's signal against the detection level."""
        v, self._flown = self.view, None
        v.remove("flown")
        x, _ = self.current()
        r = self.result()
        if self.tabs.index() != 2 or x is None or self.strips.stale:
            return
        o, t = self.p.item(x["object"]), np.asarray(r["t"])
        n = min(r.get("done") or len(t), int(np.searchsorted(t, self.t, "right")))
        if o is None or n < 2:
            return
        f = (r.get("flown") or {})
        f = f.get(o.id) or f.get(str(o.id))
        P = np.asarray(f["pos"], float)[:n] if f else o.position(t[:n])
        m = np.asarray(x["margin"], float)[:n]
        mid = np.nanmean(np.c_[m[:-1], m[1:]], 1) if np.isfinite(m).any() else np.full(n - 1, np.nan)
        from .plots import two_sided
        rgb = two_sided(np.where(np.isfinite(mid), np.clip(mid / 20, -1, 1), 0))
        v.lines("flown", P, np.c_[np.arange(n - 1), np.arange(1, n)], "accent", 6, front=True, rgb=rgb)
        self._flown = (P, t[:n], o.id)

    def flown_tip(self, pt):
        """Under the pointer on the flown path: the time, and the echo there toward each sensor."""
        if not getattr(self, "_flown", None):
            return
        P, t, oid = self._flown
        xy, ok = self.view.project(P)
        d = np.where(ok, np.hypot(xy[:, 0] - pt.x(), xy[:, 1] - pt.y()), 1e9)
        k = int(np.argmin(d))
        if d[k] > 10:
            QToolTip.hideText()
            return
        lines = [f"<b>{t[k]:.1f} s</b>"]
        for x in self.result()["rows"]:
            e, c = self.p.item(x["emitter"]), self.p.item(x["receiver"])
            if x["object"] != oid or None in (e, c):
                continue
            s, m = x["sigma"][k], x["margin"][k]
            echo = "not calculated" if x["state"][k] == simulate.FAR else "no path" if not np.isfinite(s) else (f"target strength {dbsm(s / 4 / np.pi):.1f} dB" if x["sonar"] else f"{dbsm(s):.1f} dBsm")
            lines.append(f"{e.name}" + (f" → {c.name}" if c is not e else "") + f": {echo}, " + (
                f"{m:+.1f} dB, " if np.isfinite(m) else "") + simulate.STATES[int(x["state"][k])].lower())
        QToolTip.showText(self.view.mapToGlobal(pt.toPoint()), "<br>".join(lines), self.view)

    def draw_signals(self):
        v = self.view
        v.remove("beam", "link", "flash", "ring")
        self.draw_flown()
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
                if o is None or c is None or s in (simulate.NO_PATH, simulate.OUTSIDE, simulate.FAR):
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
        self.setFixedHeight(6 * 22 + 4)
        self.s = None

    def set(self, s):
        self.s = s
        self.update()

    def paintEvent(self, _):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter

        from .widgets import state_rect
        text = ["Detected", "Too weak: in view, but below the threshold", "Hidden by terrain or the horizon",
                "Outside the beam", "No path between air and water",
                "Out of range: not calculated"]
        p = QPainter(self)
        for i, n in enumerate(text):
            y = i * 22 + 2
            if i == self.s:
                p.fillRect(QRectF(0, y, self.width(), 22), theme.q("hover"))
            state_rect(p, QRectF(4, y + 5, 34, 12), i)
            p.setPen(theme.q("text"))
            p.drawText(QRectF(48, y, self.width() - 50, 22), Qt.AlignmentFlag.AlignVCenter, n)


__all__ = ["RangeTab", "dist_text", "C0", "QMessageBox"]
