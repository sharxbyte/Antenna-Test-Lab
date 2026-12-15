"""A turntable radar view for whole models and isolated material tiles."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QHBoxLayout, QSplitter, QVBoxLayout, QWidget

from .. import chamber, openings, stealth
from ..materials import PEC
from ..model import Model
from ..rcs import Body, direction, scatter
from ..simulate import Cancelled
from ..stack import Stack, flat_response
from . import markers, theme
from .plots import ColourKey, StealthScale, XYPlot
from .view3d import View3D
from .widgets import Choice, Number, Panel, button, check, label, remember, row

TEST_VOLUME_SIDE = 1.0
HEAT = ("s5", "s4", "s3", "s2", "s1")            # lowest fifth first, for the scan ring and the chamber map


POLS = [("Vertical", "V"), ("Horizontal", "H"), ("Circular, same sense (air traffic)", "CS"), ("Circular, opposite sense", "CO")]


TURN_STEP = 10.0                           # degrees between the turntable animation's stored previews


def echo_rgb(share):
    """Colours for each face's echo on the radar map, in dB: the strongest face white, 40 dB below it black."""
    from .plots import radar_colours, radar_db
    return radar_colours(radar_db(share)[0])


def absorbed_rgb(share):
    """Colours for each face's share of the power absorbed: green for none, red for all, blue where a face has no layer."""
    t = np.clip(np.nan_to_num(share, nan=0.0), 0, 1)
    return np.c_[255 * t, 200 * (1 - t) * (~np.isnan(share)) + 40, 60 + 120 * np.isnan(share)].astype(np.uint8)


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb)


class RadarTestTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.model_id = None
        self.fitted_for = None             # the model the present scale was fitted (or restored) for
        self.mode, self.stack_i = "layers", 0
        from ..project import presets
        first = next(p for p in presets() if p["kind"] == "radar")      # the default radar: the ARSR-4 (user, 2026-12-14)
        self.frequency, self.angle, self.pol = (first["f_min"] + first["f_max"]) / 2, 0.0, first.get("pol") or "V"
        self.bounces = False
        self.chamber_width, self.chamber_depth, self.chamber_height = 20.0, 20.0, 20.0
        self.model_scale = 1.0
        self.pedestal_height, self.pedestal_radius = 0.0, .12
        self.result = None                 # (angle, rcs result) of the last preview
        self.last = None                   # (words of the last preview, of the last scan) shown as out of date after a change
        self.full = None                   # (angle, sigma of the full-size model) of the last preview
        self.sweep = None                  # dict of the last turntable scan
        self.field = None                  # chamber.field_map for the settings it was made with
        self.taken = None                  # (angle, chamber.absorbed) after a preview
        self.colour = "echo"
        self.framed = None
        self.material_note = None
        self.scale_note = None
        self.preview_timer = QTimer(self, singleShot=True, interval=350)
        self.preview_timer.timeout.connect(self.preview)
        self.turns = None                  # dict(key, frames) of the turntable animation: one preview every TURN_STEP degrees
        self.turn_i = 0
        self.turn_timer = QTimer(self, interval=150)
        self.turn_timer.timeout.connect(self.next_turn)
        self.view = View3D()
        self.key = ColourKey()
        self.key.set([])
        self.plot = XYPlot(180)
        self.panel = Panel()
        self.panel.setMinimumWidth(340)
        self._room_cube = None
        self._room_edges = None
        self.view.moved.connect(self.draw_chamber)

        # what the tests found, under the view: three columns across the whole width (ROADMAP 0.4)
        self.echo_now = label("", wrap=True)
        self.scan_out = label("", "muted")
        self.stealth_title = label("How stealthy is this model?")
        self.stealth_scale = StealthScale()
        self.verdict = label("")
        self.stealth_note = label("", "muted")
        self.map_out = label("", "muted")
        self.material_note = label("", "muted")
        self.out = QWidget()
        oh = QHBoxLayout(self.out)
        oh.setContentsMargins(0, 0, 0, 0)
        oh.setSpacing(0)
        for title, ws in (("Results", (self.echo_now, self.scan_out)),
                          ("Stealth", (self.stealth_title, self.stealth_scale, self.verdict, self.stealth_note)),
                          ("Chamber and materials", (self.map_out, self.material_note))):
            col = Panel()
            col.head(title)
            col.add(*ws)
            col.setMinimumWidth(220)
            oh.addWidget(col, 1)

        shown = QWidget()
        sv = QVBoxLayout(shown)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(0)
        sv.addWidget(self.view, 1)
        sv.addWidget(self.key)
        below = remember(QSplitter(Qt.Orientation.Horizontal), win.settings, "radar_out")
        below.addWidget(self.plot)
        below.addWidget(self.out)
        below.setStretchFactor(0, 1)
        below.setStretchFactor(1, 3)
        self.plot.hide()                   # the scan plot takes room only once there is a scan
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(shown)
        right.addWidget(below)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 2)
        right.setSizes([560, 300])
        remember(right, win.settings, "radar_view")
        sp = QSplitter()
        sp.addWidget(self.panel)
        sp.addWidget(right)
        sp.setStretchFactor(1, 1)
        sp.setSizes([380, 1060])
        remember(sp, win.settings, "radar")
        self.splitters = (sp, right, below)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(sp)
        self.build_controls()

    def make_controls(self):
        self.model_pick = Choice([], fn=self.select_model)
        self.mode_pick = Choice([("Whole model, with layers", "layers"), ("Whole model, geometry only", "geometry"), ("One material tile", "tile")],
                                self.mode, self.change_mode)
        self.stack_pick = Choice([], fn=self.select_stack)
        self.frequency_w = Number(self.frequency, "GHz", 1e-9, .001, 1000, 4, fn=lambda v: self.set_value("frequency", v))
        self.angle_w = Number(self.angle, "°", 1, -180, 180, 1, fn=lambda v: self.set_value("angle", v))
        self.pol_pick = Choice(POLS, self.pol, lambda v: self.set_value("pol", v))
        self.bounces_w = check("Include multiple bounces", self.bounces, lambda v: self.set_value("bounces", v))
        self.chamber_width_w = Number(self.chamber_width, "m", 1, 1, 100, 2, fn=lambda v: self.set_value("chamber_width", v))
        self.chamber_depth_w = Number(self.chamber_depth, "m", 1, 1, 100, 2, fn=lambda v: self.set_value("chamber_depth", v))
        self.chamber_height_w = Number(self.chamber_height, "m", 1, 1, 100, 2, fn=lambda v: self.set_value("chamber_height", v))
        self.model_scale_w = Number(self.model_scale, "×", 1, .001, 100, 3, fn=lambda v: self.set_value("model_scale", v))
        self.pedestal_height_w = Number(self.pedestal_height, "m", 1, -1, 1, 2, fn=lambda v: self.set_value("pedestal_height", v))
        self.colour_pick = Choice([("Share of the echo", "echo"), ("Power absorbed by the layers", "absorbed")], self.colour, self.set_colour)
        self.pedestal_radius_w = Number(self.pedestal_radius, "m", 1, .01, 10, 2, fn=lambda v: self.set_value("pedestal_radius", v))

    def selected_model(self):
        return next((m for m in self.win.p.models if m.id == self.model_id), None)

    def set_value(self, key, value):
        setattr(self, key, value)
        self.invalidate()
        if (model := self.selected_model()) is not None:
            self.material_note.setText(self.material_summary(model))
        self.update_scale_note()
        self.draw()
        self.preview_timer.start()

    def invalidate(self):
        self.stop_turning()
        self.turns = None
        if self.result is not None or self.sweep is not None:     # shown, marked out of date, until the new figures come
            self.last = (self.echo_now.text() if self.result is not None else self.last[0] if self.last else "",
                         self.scan_out.text() if self.sweep is not None else self.last[1] if self.last else "")
        self.result = None
        self.full = None
        self.sweep = None
        self.field = None
        self.taken = None
        self.plot.set(np.zeros(0), [], "", "")
        self.plot.hide()

    def calculation_key(self):
        return (id(self.selected_model()), self.mode, self.stack_i, self.frequency, self.angle, self.pol, self.bounces,
                self.chamber_width, self.chamber_depth, self.chamber_height, self.model_scale,
                self.pedestal_height, self.pedestal_radius)

    def fit_scale(self, model):
        """The scale that makes the model's largest side the side of the test volume."""
        return max(.001, min(TEST_VOLUME_SIDE / max(float(np.ptp(model.V, axis=0).max()), 1e-9), 100.0))

    def fit_model(self):
        model = self.selected_model()
        if model is None or self.mode == "tile":
            return
        self.model_scale = self.fit_scale(model)
        self.fitted_for = model.id
        self.model_scale_w.set(self.model_scale)
        self.invalidate()
        self.update_scale_note()
        self.draw()
        self.preview_timer.start()

    def update_scale_note(self):
        model = self.selected_model()
        if self.scale_note is None or model is None:
            return
        side = float(np.ptp(model.V, axis=0).max())
        fitted = abs(self.model_scale - self.fit_scale(model)) <= 1e-9 * self.model_scale
        self.scale_note.setText((f"Fitted to the {TEST_VOLUME_SIDE:g} m test volume: × {self.model_scale:.3g}. " if fitted else
                                 f"Scale × {self.model_scale:.3g}: not fitted to the test volume. ")
                                + f"The largest side, {side:.3g} m, is shown at {side * self.model_scale:.3g} m.")

    def select_model(self, mid):
        self.model_id = mid
        self.stack_i = 0
        self.invalidate()
        self.last = None                   # another model or test: the old figures are not about it
        self.build_controls()
        self.fit_model()
        self.draw()
        self.preview_timer.start()

    def change_mode(self, mode):
        self.mode = mode
        self.invalidate()
        self.last = None                   # another model or test: the old figures are not about it
        self.build_controls()
        self.draw()
        self.preview_timer.start()

    def select_stack(self, value):
        self.stack_i = int(value or 0)
        self.invalidate()
        if (model := self.selected_model()) is not None:
            self.material_note.setText(self.material_summary(model))
        self.draw()
        self.preview_timer.start()

    def build_controls(self):
        self.scale_note = None
        self.panel.reset()
        self.make_controls()
        models = self.win.p.models
        if self.model_id not in [m.id for m in models]:
            self.model_id = models[0].id if models else None
        model = self.selected_model()
        if model is not None and self.fitted_for != model.id:     # any model new to this tab, even one picked for you, is fitted
            self.model_scale = self.fit_scale(model)
            self.fitted_for = model.id
            self.invalidate()
        self.stack_i = min(max(self.stack_i, 0), max(len(model.stacks) - 1, 0)) if model else 0
        self.model_pick.fill([(m.name, m.id) for m in models] or [("No model yet", None)], self.model_id)
        self.mode_pick.fill([("Whole model, with layers", "layers"), ("Whole model, geometry only", "geometry"), ("One material tile", "tile")],
                            self.mode)
        for w, v in ((self.frequency_w, self.frequency), (self.angle_w, self.angle), (self.chamber_width_w, self.chamber_width),
                     (self.chamber_depth_w, self.chamber_depth), (self.chamber_height_w, self.chamber_height),
                     (self.model_scale_w, self.model_scale), (self.pedestal_height_w, self.pedestal_height),
                     (self.pedestal_radius_w, self.pedestal_radius)):
            w.set(v)
        self.pol_pick.fill(POLS, self.pol)
        self.bounces_w.blockSignals(True)
        self.bounces_w.setChecked(self.bounces)
        self.bounces_w.blockSignals(False)

        self.panel.head("Model")
        self.panel.field("Model", self.model_pick)
        self.panel.field("Test", self.mode_pick)
        if model is None:
            self.material_note.setText("")
            self.panel.add(label("Add or import a model to begin.", "muted"))
            return
        if self.mode == "tile":
            self.stack_pick.fill([(f"{i + 1}: {s.name}", i) for i, s in enumerate(model.stacks)], self.stack_i)
            self.panel.field("Material stack", self.stack_pick)
            self.panel.add(label("The selected stack is tested on a single square tile. Its physical size is the stack tile size, or 100 mm if unset.",
                                 "muted"))
        else:
            self.panel.field("Model scale", self.model_scale_w)
            self.panel.add(row(button("Fit model to 1 m test volume", self.fit_model)))
            self.scale_note = self.panel.add(label("", "muted"))
            self.update_scale_note()

        self.panel.head("Radar")
        from ..project import presets
        radars = [p for p in presets() if p["kind"] == "radar"]
        now = next((p["name"] for p in radars if p["f_min"] <= self.frequency <= p["f_max"] and (p.get("pol") or self.pol) == self.pol), None)

        def use(name):
            p = next(q for q in radars if q["name"] == name)
            self.frequency, self.pol = (p["f_min"] + p["f_max"]) / 2, p.get("pol") or self.pol
            self.frequency_w.set(self.frequency)
            self.pol_pick.fill(POLS, self.pol)
            self.set_value("frequency", self.frequency)
        self.panel.field("Radar type", Choice([("Set by hand", None)] + [(p["name"], p["name"]) for p in radars], now,
                                              lambda n: n and use(n))).setToolTip(
            "A published radar: its middle frequency and, where published, its polarisation")
        self.panel.field("Frequency", self.frequency_w)
        self.panel.field("Polarization", self.pol_pick)
        self.panel.add(self.bounces_w)

        self.panel.head("Chamber")
        self.panel.field("Width", self.chamber_width_w)
        self.panel.field("Depth", self.chamber_depth_w)
        self.panel.field("Height", self.chamber_height_w)
        self.panel.field("Pedestal vertical offset", self.pedestal_height_w)
        self.panel.field("Pedestal radius", self.pedestal_radius_w)
        self.panel.add(label("The chamber defaults to 20 m on each side (8,000 m³). Whole models fit inside a centred 1 m × 1 m × 1 m volume; "
                             "the invisible pedestal offset moves the model vertically. Isolated tiles keep their own physical tile size.", "muted"))

        self.panel.head("Run")
        self.panel.field("Turntable angle", self.angle_w)
        if self.mode != "geometry":
            self.panel.field("Colour the model by", self.colour_pick)
        self.panel.add(row(button("Preview this angle", self.preview), button("Scan turntable", self.scan)))
        self.turn_b = button("Turn the model", self.toggle_turning, checkable=True)
        self.turn_b.setChecked(self.turn_timer.isActive())
        self.turn_b.setToolTip(f"The turntable turns through 360°: the faces' colours and the reflection in the room follow it. "
                               f"A preview every {TURN_STEP:g}° is worked out once, then played without more calculation")
        self.panel.add(row(button("Map the chamber", self.map_chamber), self.turn_b))
        self.panel.add(label("The map shows the power across the room on a level plane through the model, at this angle: the radar's wave and "
                             "the model's echo, added without their phase. Grey points lie in the model's shadow, where only the echo is counted.", "muted"))
        self.material_note.setText(self.material_summary(model))

    def analysis_model(self, scale=1.0):
        """The model the radar sees, with the stacks to use: at full size unless a scale is given. The radar method works
        face by face, so a full-size run costs the same as a small one; every echo is the full-size echo, and the chamber
        only draws the model at its scale (user rule, 2026-12-14).

        A tile stands upright facing +x, so the radar at 0° meets it face on and the turntable sweeps its incidence angle.
        A whole model is scaled with its openings. A monostatic echo does not depend on where the model stands, so it is
        not moved; centring and the pedestal only change what is drawn (shown_vertices)."""
        model = self.selected_model()
        if model is None:
            raise ValueError("Choose a model first")
        if self.mode == "tile":
            stack = model.stacks[self.stack_i]
            h = (stack.tile or .1) / 2
            vertices = np.array([[0, -h, -h], [0, h, -h], [0, h, h], [0, -h, h]], float)
            return Model(model.id, f"{stack.name} tile", vertices, np.array([[0, 1, 2], [0, 2, 3]]),
                         face_stack=np.zeros(2, int), stacks=[stack]), [stack]
        k = self.model_scale if scale is None else scale
        scaled = model if k == 1 else openings.scaled(model, k)
        stacks = [Stack(s.name, base=PEC) for s in scaled.stacks] if self.mode == "geometry" else scaled.stacks
        return scaled, stacks

    def shown_vertices(self):
        """(V, F) as drawn in chamber metres: centred in the test volume, raised by the pedestal, and turned so that the
        direction the radar looks from, direction(angle, 0), points at the radar on +x."""
        model = self.selected_model()
        if self.mode == "tile":
            tile, _ = self.analysis_model()
            V, F = tile.V.copy(), tile.F
        else:
            V = (model.V - (model.V.min(0) + model.V.max(0)) / 2) * self.model_scale
            V[:, 2] += self.pedestal_height
            F = model.F
        a = -np.radians(self.angle)
        rot = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        return V @ rot.T, F

    def set_colour(self, value):
        self.colour = value
        self.draw()

    def material_summary(self, model):
        if self.mode == "geometry":
            return "Geometry-only test: layer transmission and absorption are not included."
        if self.taken and self.taken[0] == self.angle:
            a = self.taken[1]
            return (f"Of the power falling on the model at {self.angle:g}°: {100 * a['reflected']:.3g}% reflected, {100 * a['absorbed']:.3g}% absorbed "
                    f"and {100 * a['through']:.3g}% passed into it, face by face with the flat response of each stack. "
                    "Bounces between faces and what passes through are not followed.")
        stacks = [model.stacks[self.stack_i]] if self.mode == "tile" else model.stacks
        values = []
        for stack in stacks:
            try:
                response = flat_response(stack, self.frequency, np.array([0.0]))
                trans = float(np.mean(response["T"]))
                absorp = float(np.mean(response["A"]))
                values.append(f"{stack.name}: flat normal-incidence transmission {100 * trans:.2g}%, absorption {100 * absorp:.2g}%")
            except (KeyError, ValueError) as e:
                values.append(f"{stack.name}: material response failed ({e})")
        return "; ".join(values) if values else "No material stacks."

    def whole(self):
        """True when a whole model is tested, so a full-size echo means something."""
        return self.mode != "tile"

    def preview(self):
        self.preview_timer.stop()
        if self.selected_model() is None:
            return
        model, stacks = self.analysis_model()
        angle, f, pol, bounces = self.angle, self.frequency, self.pol, self.bounces
        key = self.calculation_key()
        layers = self.mode != "geometry"
        card = self.win.p.use_gpu()                    # the graphics card first; the processor without one

        k = self.model_scale if self.whole() else 1.0
        room = (self.chamber_width / k, self.chamber_depth / k, self.chamber_height / k)

        def run(progress, stop):
            if stop():
                raise Cancelled()
            r = scatter(Body.of(model), f, direction(angle, 0), pol=pol, stacks=stacks, edges=True, bounces=bounces, gpu=card)
            taken = chamber.absorbed(model, stacks, f, angle, pol) if layers else None
            progress(.3)
            # every preview lights the room with the model's reflection: a coarse map, 6 degrees apart (ROADMAP 0.4)
            m = chamber.field_map(model, stacks, f, angle, room, pol=pol, n=25, step=6.0, bounces=bounces,
                                  progress=lambda x: progress(.3 + .7 * x), stop=stop, gpu=card)
            return r, taken, float(r.sigma[0]), {**m, "x": m["x"] * k, "y": m["y"] * k, "coarse": True}

        self.win.start(run, lambda result: self.accept_if_current(key, self.accept_preview, *result, angle),
                       "Calculating radar preview")

    def scan(self):
        self.preview_timer.stop()
        if self.selected_model() is None:
            self.win.message("Add or import a model first", "warn")
            return
        model, stacks = self.analysis_model()
        angles, f, pol, bounces = np.linspace(-180, 180, 73), self.frequency, self.pol, self.bounces
        key = self.calculation_key()

        card = self.win.p.use_gpu()                    # the graphics card first; the processor without one

        def run(progress, stop):
            # every angle in one call: the body, its tables and the card's ray tracer are set up once, not 73 times
            def tick(x):
                if stop():
                    raise Cancelled()
                progress(x)
            r = scatter(Body.of(model), f, direction(angles, 0), pol=pol, stacks=stacks, edges=True, bounces=bounces, gpu=card,
                        progress=tick)
            sigma = np.asarray(r.sigma, float)
            diffuse = np.asarray(r.diffuse, float) if r.diffuse is not None else np.zeros(len(angles))
            progress(1.0)
            return dict(angles=angles, sigma=sigma, edges=np.asarray(r.edge_only, float), diffuse=diffuse, full=sigma)

        self.win.start(run, lambda result: self.accept_if_current(key, self.accept_scan, result),
                       "Scanning radar turntable")

    # ------------------------------------------------------------ turntable animation
    def turn_key(self):
        """The settings a turntable animation was made for: every setting but the angle shown."""
        k = self.calculation_key()
        return k[:4] + k[5:]

    def toggle_turning(self):
        if self.turn_timer.isActive():
            self.stop_turning()
            return
        if self.selected_model() is None:
            self.win.message("Add or import a model first", "warn")
            self.stop_turning()
            return
        if self.turns is not None and self.turns["key"] == self.turn_key():
            self.start_turning()
            return
        self.preview_timer.stop()
        model, stacks = self.analysis_model()
        f, pol, bounces, layers = self.frequency, self.pol, self.bounces, self.mode != "geometry"
        k = self.model_scale if self.whole() else 1.0
        room = (self.chamber_width / k, self.chamber_depth / k, self.chamber_height / k)
        angles = np.arange(-180, 180, TURN_STEP)
        key, card = self.turn_key(), self.win.p.use_gpu()

        def run(progress, stop):
            body, frames = Body.of(model), []
            for i, a in enumerate(angles):
                if stop():
                    raise Cancelled()
                r = scatter(body, f, direction(a, 0), pol=pol, stacks=stacks, edges=True, bounces=bounces, gpu=card)
                taken = chamber.absorbed(model, stacks, f, a, pol) if layers else None
                m = chamber.field_map(model, stacks, f, a, room, pol=pol, n=17, step=10.0, bounces=bounces, gpu=card)
                frames.append((float(a), r, taken, float(r.sigma[0]), {**m, "x": m["x"] * k, "y": m["y"] * k, "coarse": True}))
                progress((i + 1) / len(angles))
            return frames

        def done(frames):
            if self.turn_key() != key:
                self.win.message("Turntable discarded because test settings changed during calculation", "warn")
                return
            self.turns = dict(key=key, frames=frames)
            self.turn_i = int(np.argmin(np.abs(angles - self.angle)))
            self.start_turning()
        self.win.start(run, done, f"Turning the model: a preview every {TURN_STEP:g}°")

    def start_turning(self):
        self.turn_timer.start()
        if getattr(self, "turn_b", None) is not None:
            try:
                self.turn_b.setChecked(True)
            except RuntimeError:
                pass

    def stop_turning(self):
        self.turn_timer.stop()
        if getattr(self, "turn_b", None) is not None:
            try:
                self.turn_b.setChecked(False)
            except RuntimeError:                          # the panel was rebuilt
                pass

    def next_turn(self):
        """One step of the animation: the stored preview for the next angle, shown as a preview of that angle."""
        if not self.turns or self.turns["key"] != self.turn_key():
            self.stop_turning()
            return
        frames = self.turns["frames"]
        self.turn_i = (self.turn_i + 1) % len(frames)
        a, r, taken, full, field = frames[self.turn_i]
        self.angle = a
        self.angle_w.set(a)
        self.result, self.full = (a, r), (a, full)
        self.taken = (a, taken) if taken else None
        if self.field is None or self.field.get("coarse"):
            self.field = field
        self.turns["key"] = self.turn_key()                 # the angle is not part of the key, so it stays current
        self.draw()

    def accept_if_current(self, key, fn, *args):
        if self.calculation_key() != key:
            self.win.message("Radar result discarded because test settings changed during calculation", "warn")
            return
        fn(*args)

    def map_chamber(self):
        self.preview_timer.stop()
        if self.selected_model() is None:
            self.win.message("Add or import a model first", "warn")
            return
        model, stacks = self.analysis_model()
        k = self.model_scale if self.whole() else 1.0     # the room at full size round the full-size model, drawn back at k
        room = (self.chamber_width / k, self.chamber_depth / k, self.chamber_height / k)
        angle, f, pol, bounces = self.angle, self.frequency, self.pol, self.bounces
        key = self.calculation_key()
        card = self.win.p.use_gpu()

        def run(progress, stop):
            m = chamber.field_map(model, stacks, f, angle, room, pol=pol, bounces=bounces, progress=progress, stop=stop, gpu=card)
            return {**m, "x": m["x"] * k, "y": m["y"] * k}
        self.win.start(run, lambda result: self.accept_if_current(key, self.accept_map, result), "Mapping the radar chamber")

    def accept_map(self, field):
        self.field = field
        self.draw()
        self.win.message("Chamber mapped")

    def accept_preview(self, result, taken, full, field, angle):
        if self.field is None or self.field.get("coarse"):    # a full map pressed for is kept until settings change
            self.field = field
        self.result = (angle, result)
        self.full = (angle, full)
        self.taken = (angle, taken) if taken else None
        if (model := self.selected_model()) is not None:
            self.material_note.setText(self.material_summary(model))
        self.draw()
        self.win.message(f"RCS {stealth.db(result.sigma[0]):.1f} dBsm at {angle:g}°")

    def accept_scan(self, result):
        self.sweep = result
        self.plot.show()
        db = stealth.db
        self.plot.set(result["angles"], [("RCS", db(result["sigma"]), "s1", False),
                                         ("Edge diffraction", db(result["edges"]), "s2", True),
                                         ("Diffuse scattering", db(result["diffuse"]), "s3", True)],
                      "Turntable angle, degrees", "RCS, dBsm")
        self.draw()

    # ------------------------------------------------------------ what is shown
    def sweep_bins(self):
        db = stealth.db(self.sweep["sigma"])
        lo, hi = float(db.min()), float(db.max())
        return np.clip(((db - lo) / max(hi - lo, 1e-9) * 5).astype(int), 0, 4), lo, hi

    def draw(self):
        self.view.remove("r_")
        model = self.selected_model()
        if model is None:
            self.view.corner_text("tl", "No model selected")
            self.key.set([])
            self.show_outputs()
            self.view.redraw()
            return
        v, F = self.shown_vertices()
        room = np.array([self.chamber_width, self.chamber_depth, self.chamber_height])
        room_max = max(float(room.max()), 1e-12)
        view_scale = .68 / room_max
        v *= view_scale
        room_half = .5 * room * view_scale
        wx, dy, hz = room_half
        cube = np.array([[-wx, -dy, -hz], [wx, -dy, -hz], [wx, dy, -hz], [-wx, dy, -hz],
                         [-wx, -dy, hz], [wx, -dy, hz], [wx, dy, hz], [-wx, dy, hz]])
        edges = np.array([[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4],
                          [0, 4], [1, 5], [2, 6], [3, 7]])
        self._room_cube, self._room_edges = cube, edges
        self.draw_chamber()
        test_half = .5 * TEST_VOLUME_SIDE * view_scale
        test_cube = np.array([[-test_half, -test_half, -test_half], [test_half, -test_half, -test_half],
                              [test_half, test_half, -test_half], [-test_half, test_half, -test_half],
                              [-test_half, -test_half, test_half], [test_half, -test_half, test_half],
                              [test_half, test_half, test_half], [-test_half, test_half, test_half]])
        key = []
        if self.mode != "tile":
            self.view.lines("r_test_volume", test_cube, edges, "muted", .7, .35)
        if self.colour == "absorbed" and self.mode != "geometry" and self.taken and self.taken[0] == self.angle:
            self.view.mesh("r_model", v, F, rgb=absorbed_rgb(self.taken[1]["per_face"]), opacity=.96)
            key.append(("Model: share of the power falling on each face that its layers absorb",
                        [(_hex(absorbed_rgb(np.array([0.0]))[0]), "None absorbed"), (_hex(absorbed_rgb(np.array([.5]))[0]), "Half"),
                         (_hex(absorbed_rgb(np.array([1.0]))[0]), "All absorbed"), (_hex(absorbed_rgb(np.array([np.nan]))[0]), "No layer on the face")]))
        elif self.result and self.result[0] == self.angle and self.result[1].face_share is not None \
                and len(self.result[1].face_share) == len(F):
            share = self.result[1].face_share
            self.view.mesh("r_model", v, F, rgb=echo_rgb(share), opacity=.96)
            from .plots import radar_colours
            ends = radar_colours(np.array([0.0, .5, 1.0]))
            key.append(("Model: each face's echo at this angle, in dB below the strongest face",
                        [(_hex(ends[0]), "40 dB below or less"), (_hex(ends[1]), "20 dB below"),
                         (_hex(ends[2]), f"Strongest ({100 * float(share.max()):.2g}% of the echo)")]))
        else:
            self.view.mesh("r_model", v, F, "mesh", opacity=.96)
            key.append(("Model", [("mesh", "Not coloured: preview an angle to colour it by its echo")]))
        turntable_radius = self.pedestal_radius * view_scale
        circle = np.c_[turntable_radius * np.cos(np.linspace(0, 2 * np.pi, 96)),
                       turntable_radius * np.sin(np.linspace(0, 2 * np.pi, 96)),
                       np.full(96, -.5 * TEST_VOLUME_SIDE * view_scale)]
        self.view.lines("r_turntable", circle, np.c_[np.arange(95), np.arange(1, 96)], "muted", 2, .8)
        self.draw_radar(wx, view_scale)
        key.append(("Chamber", [("accent", "Radar dish, facing the model"), ("s2", "Radar beam"),
                                ("muted", "1 m test volume and turntable" if self.mode != "tile" else "Turntable")]))
        self.view.corner_text("tl", f"{self.chamber_width:g} × {self.chamber_depth:g} × {self.chamber_height:g} m virtual chamber")
        self.view.corner_text("br", f"{self.frequency / 1e9:g} GHz · {self.angle:g}° · {self.mode}")
        if self.sweep is not None:
            angles = self.sweep["angles"]
            bins, lo, hi = self.sweep_bins()
            pts = np.c_[.9 * wx * np.cos(np.radians(angles)), .9 * dy * np.sin(np.radians(angles)), np.zeros(len(angles))]
            for i, name in enumerate(HEAT):
                self.view.points(f"r_heat{i}", pts[bins == i], name, 9)
            step = (hi - lo) / 5
            key.append(("Ring: echo of the scan at each turntable angle, in fifths of its span, dBsm",
                        [(name, f"{lo + i * step:.1f} to {lo + (i + 1) * step:.1f}") for i, name in enumerate(HEAT)]))
        if self.field is not None:
            key.append(self.draw_room_light(self.field, view_scale, wx, dy, hz))
        self.key.set(key)
        self.show_outputs()
        framed = (model.id, self.mode)
        if self.framed != framed:                                        # the model and the radar, not the whole room
            self.view.look([.46 * wx, 0, 0], max(1.6 * wx, 4 * test_half), -38, 24)
            self.framed = framed
        self.view.redraw()

    def draw_radar(self, wx, view_scale):
        """The radar: a level dish on a box against the +x wall, facing the model, with its beam and a label."""
        size = min(1.5 * view_scale, .1 * wx)                             # 1.5 m across, smaller in a small room
        V, F = markers.dish()
        V = V * size * np.array([-1, -1, 1]) + [.92 * wx, 0, 0]          # turned to face -x, the rim's centre at the wall
        self.view.mesh("r_radar", V, F, "accent", opacity=1)
        self.view.lines("r_beam", [[.92 * wx - .22 * size, 0, 0], [.72 * wx, 0, 0]], [[0, 1]], "s2", 2, .75)
        self.view.label("r_radar_label", [.92 * wx, 0, .6 * size],
                        f"Radar · {self.frequency / 1e9:g} GHz · {dict((v, k.lower()) for k, v in POLS)[self.pol]}", "text", 12)

    def show_outputs(self):
        """Fill the strip under the view with what the last preview, scan and map found."""
        model = self.selected_model()
        db = stealth.db
        if model is None:
            for w in (self.echo_now, self.scan_out, self.verdict, self.stealth_note, self.map_out):
                w.setText("")
            self.stealth_scale.set([])
            return
        where = "the tile" if self.mode == "tile" else "the model at full size"
        if self.result and self.result[0] == self.angle:
            r = self.result[1]
            s = float(r.sigma[0])
            self.echo_now.setText(f"Echo at {self.angle:g}°: {db(s):.1f} dBsm ({s:.3g} m²), for {where}. "
                                  f"Edge diffraction {db(r.edge_only[0]):.1f} dBsm.")
        elif self.last and self.last[0]:
            self.echo_now.setText("Out of date, until the new preview: " + self.last[0])
        else:
            self.echo_now.setText("Preview an angle to see its echo.")
        if self.sweep is not None:
            a, s = self.sweep["angles"], db(self.sweep["sigma"])
            lin = np.mean(self.sweep["sigma"])
            self.scan_out.setText(f"Scan of {where}: highest {s.max():.1f} dBsm at {a[np.argmax(s)]:g}°, "
                                  f"mean {db(lin):.1f} dBsm, lowest {s.min():.1f} dBsm at {a[np.argmin(s)]:g}°.")
        elif self.last and self.last[1]:
            self.scan_out.setText("Out of date: scan again for these settings. " + self.last[1])
        else:
            self.scan_out.setText("Scan the turntable for the echo at every angle.")
        if self.field is not None:
            echo = np.nanmax(self.field["scattered"])
            self.map_out.setText(f"Chamber map: the model's echo is at most {echo:.1f} dB of the radar's wave at the model; "
                                 f"{int(self.field['shadow'].sum())} points lie in its shadow.")
        else:
            self.map_out.setText("")
        self.show_stealth(model)

    def show_stealth(self, model):
        db = stealth.db
        if not self.whole():
            self.stealth_title.setText("How stealthy is this model?")
            self.stealth_scale.hide()
            self.verdict.setText("")
            self.stealth_note.setText("The stealth scale is for whole models. Choose a whole-model test to compare with aircraft.")
            return
        self.stealth_scale.show()
        side = float(np.ptp(model.V, axis=0).max())
        now = self.full[1] if self.full and self.full[0] == self.angle else None
        span = (float(db(self.sweep["full"]).min()), float(db(self.sweep["full"]).max())) if self.sweep is not None else None
        self.stealth_scale.set(stealth.levels(), None if now is None else float(db(now)), span,
                               "▲ this angle    ▬ range of the scan")
        if now is None:
            self.verdict.setText("Preview an angle to place the model on the scale.")
        else:
            ball = stealth.metal_ball(side)
            self.verdict.setText(f"At {self.angle:g}°: {db(now):.1f} dBsm at full size. {stealth.verdict(now)} "
                                 f"A metal ball as wide as the model ({side:.3g} m) gives {db(ball):.1f} dBsm, "
                                 f"{abs(db(now) - db(ball)):.1f} dB {'less' if now < ball else 'more'}.")
        if self.sweep is not None:
            worst = float(self.sweep["full"].max())
            self.verdict.setText(self.verdict.text() + f"\nWorst angle of the scan: {db(worst):.1f} dBsm. {stealth.verdict(worst)}")
        limit = next(x[1] for x in stealth.levels() if x[3] == "limit")
        self.stealth_note.setText(
            f"Effective stealth here means an echo at full size of {limit:g} dBsm or less, the program's default limit and the "
            f"middle of the reported figures for stealth aircraft (press estimates, mostly nose-on). Other marks are typical echoes for a "
            f"centimetre wave radar. Sources: data/aircraft/echo_thresholds.csv. "
            + (f"Every echo is calculated for the full-size model ({side:.3g} m) at {self.frequency / 1e9:g} GHz; the chamber "
               f"only draws it at × {self.model_scale:.3g}, in a room enlarged to match." if self.model_scale != 1 else
               "The model is tested at full size.") + self.printed_words())

    def printed_words(self):
        from ..model import scale_words
        m = self.selected_model()
        w = scale_words(m) if m is not None else ""
        return f" Its file is {w}: the echo is for the real size." if w.startswith("printed") else ""

    def draw_room_light(self, f, view_scale, wx, dy, hz):
        """The model's reflection on the level plane, the floor and the four walls, on the radar colour map: the bistatic
        echo toward each point (sigma toward its bearing, over 4 pi r^2), in dB below the strongest point. Walls use the
        echo in the level plane at each point's bearing: the scan is level, so heights are approximate. Returns the key."""
        from .plots import RADAR, radar_colours
        k = self.model_scale if self.whole() else 1.0
        level = f["scattered"]
        walls = []
        nu, nz = 41, 15
        W, D, H = self.chamber_width, self.chamber_depth, self.chamber_height
        z = np.linspace(-H / 2, H / 2, nz)
        for a0, a1, fixed, axis in ((-W / 2, W / 2, -D / 2, 0), (-W / 2, W / 2, D / 2, 0), (-D / 2, D / 2, -W / 2, 1), (-D / 2, D / 2, W / 2, 1)):
            u = np.linspace(a0, a1, nu)
            U, Z = np.meshgrid(u, z, indexing="ij")
            P = np.c_[U.ravel(), np.full(U.size, fixed), Z.ravel()] if axis == 0 else np.c_[np.full(U.size, fixed), U.ravel(), Z.ravel()]
            r = np.linalg.norm(P, axis=1) / k
            sig = np.interp(np.degrees(np.arctan2(P[:, 1], P[:, 0])), f["sigma_az"], f["sigma"])
            walls.append((P, 10 * np.log10(np.maximum(sig / (4 * np.pi * np.maximum(r, 1e-9) ** 2), 1e-30)).reshape(nu, nz)))
        hi = max(float(np.nanmax(level)), max(float(w[1].max()) for w in walls))
        t = lambda lv: np.clip((np.nan_to_num(lv, nan=-1e9) - (hi - 40)) / 40, 0, 1)

        def grid(n, m):
            i = np.arange(n * m).reshape(n, m)
            a, b, c, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
            return np.concatenate([np.c_[a, b, c], np.c_[a, c, d]])
        fx, fy = np.meshgrid(f["x"], f["y"], indexing="ij")
        n = len(f["x"])
        V = np.c_[fx.ravel(), fy.ravel(), np.full(fx.size, self.pedestal_height)] * view_scale
        rgb = radar_colours(t(level.ravel()))
        shade = (np.array(theme.rgb("hidden")) * 255).astype(np.uint8)
        rgb[f["shadow"].ravel() | ~np.isfinite(level.ravel())] = shade
        self.view.mesh("r_field", V, grid(n, n), rgb=rgb, opacity=.8, light=False, smooth=True)
        floor = V.copy()
        floor[:, 2] = -hz
        self.view.mesh("r_floor", floor, grid(n, n), rgb=rgb, opacity=.9, light=False, smooth=True)
        for j, (P, lv) in enumerate(walls):
            self.view.mesh(f"r_wall{j}", P * view_scale, grid(nu, nz), rgb=radar_colours(t(lv.ravel())), opacity=.55, light=False, smooth=True)
        stops = len(RADAR) - 1
        return ("The model's reflection on the level plane, floor and walls, dB below the strongest point" + (" (preview, 6° apart)" if f.get("coarse") else ""),
                [(_hex(radar_colours(np.array([(i + .5) / stops]))[0]), f"{-40 + 40 * i / stops:.0f} to {-40 + 40 * (i + 1) / stops:.0f} dB")
                 for i in range(stops)] + [(_hex(shade), "In the model's shadow")])

    def draw_chamber(self, *_):
        if self._room_cube is None or self._room_edges is None:
            return
        direction = self.view.eye() - self.view.focus()
        direction /= max(float(np.linalg.norm(direction)), 1e-12)
        visible = self.chamber_visible_edges(direction)
        if len(visible):
            self.view.lines("r_room", self._room_cube, self._room_edges[visible], "grid", .7, .45)
        else:
            self.view.remove("r_room")

    def chamber_visible_edges(self, direction):
        direction = np.asarray(direction, float)
        faces = (
            (np.array([-1, 0, 0]), {3, 7, 8, 11}),
            (np.array([1, 0, 0]), {1, 5, 9, 10}),
            (np.array([0, -1, 0]), {0, 4, 8, 9}),
            (np.array([0, 1, 0]), {2, 6, 10, 11}),
            (np.array([0, 0, -1]), {0, 1, 2, 3}),
            (np.array([0, 0, 1]), {4, 5, 6, 7}),
        )
        hidden_edges = set()
        for normal, indices in faces:
            if float(normal @ direction) > 0:
                hidden_edges.update(indices)
        visible_edges = set(range(12)) - hidden_edges
        return np.asarray(sorted(visible_edges), int)

    def refresh(self):
        self.build_controls()
        self.draw()

    def get_state(self):
        return dict(model=self.model_id, mode=self.mode, stack=self.stack_i, frequency=self.frequency, angle=self.angle, pol=self.pol,
                    bounces=self.bounces, chamber_width=self.chamber_width, chamber_depth=self.chamber_depth,
                    chamber_height=self.chamber_height, model_scale=self.model_scale,
                    pedestal_height=self.pedestal_height, pedestal_radius=self.pedestal_radius)

    def set_state(self, state):
        self.preview_timer.stop()
        self.model_id = state.get("model")
        self.fitted_for = self.model_id if "model_scale" in state else None      # a saved scale is kept; otherwise the model is fitted
        self.mode = state.get("mode", self.mode)
        if self.mode not in ("layers", "geometry", "tile"):
            self.mode = "layers"
        self.stack_i = int(state.get("stack", self.stack_i))
        self.frequency = float(np.clip(state.get("frequency", self.frequency), 1e6, 1e12))
        self.angle = float(np.clip(state.get("angle", self.angle), -180, 180))
        self.pol = state.get("pol", self.pol)
        if self.pol not in dict((v, k) for k, v in POLS):
            self.pol = "V"
        self.bounces = bool(state.get("bounces", self.bounces))
        self.chamber_width = float(np.clip(state.get("chamber_width", self.chamber_width), 1, 100))
        self.chamber_depth = float(np.clip(state.get("chamber_depth", self.chamber_depth), 1, 100))
        self.chamber_height = float(np.clip(state.get("chamber_height", self.chamber_height), 1, 100))
        self.model_scale = float(np.clip(state.get("model_scale", self.model_scale), .001, 100))
        self.pedestal_height = float(np.clip(state.get("pedestal_height", self.pedestal_height), -1, 1))
        self.pedestal_radius = float(np.clip(state.get("pedestal_radius", self.pedestal_radius), .01, 10))
        self.invalidate()
        self.framed = None
        self.build_controls()

    def home(self):
        self.framed = None
        self.draw()

    def frame(self):
        self.home()

    def delete(self):
        return

    def escape(self):
        self.preview_timer.stop()
        self.stop_turning()
        if self.win.job:
            self.win.stop()
