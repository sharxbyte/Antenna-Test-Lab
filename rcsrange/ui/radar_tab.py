"""A turntable radar view for whole models and isolated material tiles."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from .. import chamber, openings
from ..materials import PEC
from ..model import Model
from ..rcs import Body, direction, scatter
from ..simulate import Cancelled
from ..stack import Stack, flat_response
from .plots import XYPlot
from .view3d import View3D
from .widgets import Choice, Number, Panel, button, check, label, row

TEST_VOLUME_SIDE = 1.0


class RadarTestTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.model_id = None
        self.mode, self.stack_i = "layers", 0
        self.frequency, self.angle, self.pol = 10e9, 0.0, "V"
        self.bounces = False
        self.chamber_width, self.chamber_depth, self.chamber_height = 20.0, 20.0, 20.0
        self.model_scale = 1.0
        self.pedestal_height, self.pedestal_radius = 0.0, .12
        self.result = None
        self.field = None                  # chamber.field_map for the settings it was made with
        self.taken = None                  # (angle, chamber.absorbed) after a preview
        self.colour = "echo"
        self.framed = None
        self.preview_timer = QTimer(self, singleShot=True, interval=350)
        self.preview_timer.timeout.connect(self.preview)
        self.view = View3D()
        self.plot = XYPlot(210)
        self.panel = Panel()
        self._room_cube = None
        self._room_edges = None
        self.view.moved.connect(self.draw_chamber)

        left = QWidget()
        l = QVBoxLayout(left)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(self.panel)
        l.addStretch(1)
        right = QWidget()
        r = QVBoxLayout(right)
        r.setContentsMargins(0, 0, 0, 0)
        r.addWidget(self.view, 1)
        r.addWidget(self.plot)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(left)
        layout.addWidget(right, 1)
        self.build_controls()

    def make_controls(self):
        self.model_pick = Choice([], fn=self.select_model)
        self.mode_pick = Choice([("Whole model, with layers", "layers"), ("Whole model, geometry only", "geometry"), ("One material tile", "tile")],
                                self.mode, self.change_mode)
        self.stack_pick = Choice([], fn=self.select_stack)
        self.frequency_w = Number(self.frequency, "GHz", 1e-9, .001, 1000, 4, fn=lambda v: self.set_value("frequency", v))
        self.angle_w = Number(self.angle, "°", 1, -180, 180, 1, fn=lambda v: self.set_value("angle", v))
        self.pol_pick = Choice([("Vertical", "V"), ("Horizontal", "H")], self.pol, lambda v: self.set_value("pol", v))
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
        if self.material_note is not None and (model := self.selected_model()) is not None:
            self.material_note.setText(self.material_summary(model))
        self.draw()
        self.preview_timer.start()

    def invalidate(self):
        self.result = None
        self.field = None
        self.taken = None
        self.plot.set(np.zeros(0), [], "", "")

    def calculation_key(self):
        return (id(self.selected_model()), self.mode, self.stack_i, self.frequency, self.angle, self.pol, self.bounces,
                self.chamber_width, self.chamber_depth, self.chamber_height, self.model_scale,
                self.pedestal_height, self.pedestal_radius)

    def fit_model(self):
        model = self.selected_model()
        if model is None or self.mode == "tile":
            return
        span = np.ptp(model.V, axis=0)
        model_scale = min(TEST_VOLUME_SIDE / max(float(axis_span), 1e-9) for axis_span in span)
        self.model_scale = max(.001, min(model_scale, 100.0))
        self.invalidate()
        self.draw()
        self.preview_timer.start()

    def select_model(self, mid):
        self.model_id = mid
        self.stack_i = 0
        self.fit_model()
        self.invalidate()
        self.build_controls()
        self.draw()
        self.preview_timer.start()

    def change_mode(self, mode):
        self.mode = mode
        self.invalidate()
        self.build_controls()
        self.draw()
        self.preview_timer.start()

    def select_stack(self, value):
        self.stack_i = int(value or 0)
        self.invalidate()
        if self.material_note is not None and (model := self.selected_model()) is not None:
            self.material_note.setText(self.material_summary(model))
        self.draw()
        self.preview_timer.start()

    def build_controls(self):
        self.material_note = None
        self.panel.reset()
        self.make_controls()
        models = self.win.p.models
        if self.model_id not in [m.id for m in models]:
            self.model_id = models[0].id if models else None
        self.stack_i = min(max(self.stack_i, 0), max(len(self.selected_model().stacks) - 1, 0)) if self.selected_model() else 0
        self.model_pick.fill([(m.name, m.id) for m in self.win.p.models] or [("No model yet", None)], self.model_id)
        self.mode_pick.fill([("Whole model, with layers", "layers"), ("Whole model, geometry only", "geometry"), ("One material tile", "tile")],
                            self.mode)
        self.frequency_w.set(self.frequency)
        self.angle_w.set(self.angle)
        self.chamber_width_w.set(self.chamber_width)
        self.chamber_depth_w.set(self.chamber_depth)
        self.chamber_height_w.set(self.chamber_height)
        self.model_scale_w.set(self.model_scale)
        self.pedestal_height_w.set(self.pedestal_height)
        self.pedestal_radius_w.set(self.pedestal_radius)
        self.pol_pick.fill([("Vertical", "V"), ("Horizontal", "H")], self.pol)
        self.bounces_w.blockSignals(True)
        self.bounces_w.setChecked(self.bounces)
        self.bounces_w.blockSignals(False)
        self.panel.head("Radar test chamber")
        self.panel.field("Model", self.model_pick)
        self.panel.field("Test", self.mode_pick)
        model = self.selected_model()
        if model is None:
            self.material_note = None
            self.panel.add(label("Add or import a model to begin.", "muted"))
            return
        if self.mode == "tile":
            self.stack_pick.fill([(f"{i + 1}: {s.name}", i) for i, s in enumerate(model.stacks)], self.stack_i)
            self.panel.field("Material stack", self.stack_pick)
            self.panel.add(label("The selected stack is tested on a single square tile. Its physical size is the stack tile size, or 100 mm if unset.",
                                 "muted"))
        self.panel.field("Frequency", self.frequency_w)
        self.panel.field("Polarization", self.pol_pick)
        self.panel.field("Turntable angle", self.angle_w)
        self.panel.add(self.bounces_w)
        self.panel.head("Physical chamber")
        self.panel.field("Width", self.chamber_width_w)
        self.panel.field("Depth", self.chamber_depth_w)
        self.panel.field("Height", self.chamber_height_w)
        self.panel.field("Model scale", self.model_scale_w)
        self.panel.field("Pedestal vertical offset", self.pedestal_height_w)
        self.panel.field("Pedestal radius", self.pedestal_radius_w)
        self.panel.add(row(button("Fit model to 1 m test volume", self.fit_model)))
        self.panel.add(label("The chamber defaults to 20 m on each side (8,000 m³). Whole models fit inside a centred 1 m × 1 m × 1 m volume; the invisible pedestal offset moves the model vertically. Isolated tiles keep their own physical tile size.", "muted"))
        self.panel.add(row(button("Preview this angle", self.preview), button("Scan turntable", self.scan)))
        self.panel.add(row(button("Map the chamber", self.map_chamber)))
        self.panel.add(label("The map shows the power across the room on a level plane through the model, at this angle: the emitter's wave and "
                             "the model's echo, added without their phase. Grey points lie in the model's shadow, where only the echo is counted.", "muted"))
        self.panel.head("Material response")
        if self.mode != "geometry":
            self.panel.field("Colour the model by", self.colour_pick)
        self.material_note = self.panel.add(label(self.material_summary(model), "muted"))

    def analysis_model(self):
        """The model the radar sees, with the stacks to use.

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
        scaled = model if self.model_scale == 1 else openings.scaled(model, self.model_scale)
        stacks = [Stack(s.name, base=PEC) for s in scaled.stacks] if self.mode == "geometry" else scaled.stacks
        return scaled, stacks

    def shown_vertices(self):
        """(V, F) as drawn in chamber metres: centred in the test volume, raised by the pedestal, and turned so that the
        direction the radar looks from, direction(angle, 0), points at the emitter on +x."""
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

    def preview(self):
        self.preview_timer.stop()
        if self.selected_model() is None:
            return
        model, stacks = self.analysis_model()
        angle, f, pol, bounces = self.angle, self.frequency, self.pol, self.bounces
        key = self.calculation_key()

        layers = self.mode != "geometry"

        def run(progress, stop):
            if stop():
                raise Cancelled()
            body = Body.of(model)
            r = scatter(body, f, direction(angle, 0), pol=pol, stacks=stacks, edges=True, bounces=bounces, gpu=False)
            return r, chamber.absorbed(model, stacks, f, angle, pol) if layers else None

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

        def run(progress, stop):
            body = Body.of(model)
            sigma, edges, diffuse = [], [], []
            for i, angle in enumerate(angles):
                if stop():
                    raise Cancelled()
                result = scatter(body, f, direction(angle, 0), pol=pol, stacks=stacks, edges=True, bounces=bounces, gpu=False)
                sigma.append(float(result.sigma[0]))
                edges.append(float(result.edge_only[0]))
                diffuse.append(float(result.diffuse[0]) if result.diffuse is not None else 0.0)
                progress((i + 1) / len(angles))
            return angles, np.asarray(sigma), np.asarray(edges), np.asarray(diffuse), result

        self.win.start(run, lambda result: self.accept_if_current(key, self.accept_scan, result),
                       "Scanning radar turntable")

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
        room = (self.chamber_width, self.chamber_depth, self.chamber_height)
        angle, f, pol, bounces = self.angle, self.frequency, self.pol, self.bounces
        key = self.calculation_key()
        self.win.start(lambda progress, stop: chamber.field_map(model, stacks, f, angle, room, pol=pol, bounces=bounces, progress=progress, stop=stop),
                       lambda result: self.accept_if_current(key, self.accept_map, result), "Mapping the radar chamber")

    def accept_map(self, field):
        self.field = field
        self.draw()
        echo = np.nanmax(field["scattered"])
        self.win.message(f"Chamber mapped: the model's echo is at most {echo:.1f} dB of the emitter's wave at the model, "
                         f"{int(field['shadow'].sum())} points lie in its shadow")

    def accept_preview(self, result, taken, angle):
        self.result = (angle, result)
        self.taken = (angle, taken) if taken else None
        if self.material_note is not None and (model := self.selected_model()) is not None:
            self.material_note.setText(self.material_summary(model))
        self.draw()
        db = 10 * np.log10(max(float(result.sigma[0]), 1e-12))
        edge = 10 * np.log10(max(float(result.edge_only[0]), 1e-12))
        self.win.message(f"RCS {db:.1f} dBsm; edge diffraction {edge:.1f} dBsm")

    def accept_scan(self, result):
        self.result = result
        angles, sigma, edges, diffuse, _ = result
        self.plot.set(angles, [("RCS", 10 * np.log10(np.maximum(sigma, 1e-12)), "s1", False),
                               ("Edge diffraction", 10 * np.log10(np.maximum(edges, 1e-12)), "s2", True),
                               ("Diffuse scattering", 10 * np.log10(np.maximum(diffuse, 1e-12)), "s3", True)],
                      "Turntable angle, degrees", "RCS, dBsm")
        self.draw()

    def draw(self):
        self.view.remove("r_")
        model = self.selected_model()
        if model is None:
            self.view.corner_text("tl", "No model selected")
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
        self.view.lines("r_test_volume", test_cube, edges, "muted", .7, .35)
        if self.colour == "absorbed" and self.mode != "geometry" and self.taken and self.taken[0] == self.angle:
            share = self.taken[1]["per_face"]
            t = np.clip(np.nan_to_num(share, nan=0.0), 0, 1)                 # 0 = nothing absorbed, 1 = all of it
            rgb = np.c_[255 * t, 200 * (1 - t) * (~np.isnan(share)) + 40, 60 + 120 * np.isnan(share)].astype(np.uint8)
            self.view.mesh("r_model", v, F, rgb=rgb, opacity=.96)
        elif self.result and len(self.result) == 2 and self.result[0] == self.angle:
            r = self.result[1]
            share = r.face_share
            rgb = None
            if share is not None and len(share) == len(F):
                t = np.clip((share - share.min()) / max(np.ptp(share), 1e-12), 0, 1)
                rgb = np.c_[255 * t, 80 * (1 - t), 255 * (1 - t)].astype(np.uint8)
            self.view.mesh("r_model", v, F, rgb=rgb, opacity=.96)
        else:
            self.view.mesh("r_model", v, F, "mesh", opacity=.96)
        turntable_radius = self.pedestal_radius * view_scale
        circle = np.c_[turntable_radius * np.cos(np.linspace(0, 2 * np.pi, 96)),
                       turntable_radius * np.sin(np.linspace(0, 2 * np.pi, 96)),
                       np.full(96, -.5 * TEST_VOLUME_SIDE * view_scale)]
        self.view.lines("r_turntable", circle, np.c_[np.arange(95), np.arange(1, 96)], "muted", 2, .8)
        heat_colors = ("s5", "s4", "s3", "s2", "s1")
        sensor_color = "s2"
        if self.result and len(self.result) != 2:
            angles, sigma = self.result[0], self.result[1]
            db = 10 * np.log10(np.maximum(sigma, 1e-12))
            lo, hi = db.min(), db.max()
            bins = np.clip(((db - lo) / max(hi - lo, 1e-9) * 4).astype(int), 0, 4)
            sensor_color = heat_colors[bins[np.argmin(np.abs(angles - self.angle))]]
        sensor = [wx * .92, 0, 0]
        self.view.points("r_emitter", [sensor], sensor_color, 12)
        self.view.lines("r_beam", [sensor, [wx * .72, 0, 0]], [[0, 1]], "s2", 2, .75)
        self.view.corner_text("tl",
                              f"{self.chamber_width:g} × {self.chamber_depth:g} × {self.chamber_height:g} m virtual chamber")
        self.view.corner_text("br", f"{self.frequency / 1e9:g} GHz · {self.angle:g}° · {self.mode}")
        if self.result and not (len(self.result) == 2):
            angles, sigma = self.result[0], self.result[1]
            db = 10 * np.log10(np.maximum(sigma, 1e-12))
            hi, lo = db.max(), db.min()
            heat_radius_x, heat_radius_y = .9 * wx, .9 * dy
            pts = np.c_[heat_radius_x * np.cos(np.radians(angles)),
                        heat_radius_y * np.sin(np.radians(angles)), np.zeros(len(angles))]
            bins = np.clip(((db - lo) / max(hi - lo, 1e-9) * 4).astype(int), 0, 4)
            for i, key in enumerate(heat_colors):
                self.view.points(f"r_heat{i}", pts[bins == i], key, 9)
        if self.field is not None:
            fx, fy = np.meshgrid(self.field["x"], self.field["y"], indexing="ij")
            level, shadow = self.field["level"].ravel(), self.field["shadow"].ravel()
            pts = np.c_[fx.ravel(), fy.ravel(), np.full(fx.size, self.pedestal_height)] * view_scale
            ok = np.isfinite(level)
            hi = np.nanmax(level)
            bins = np.clip((np.nan_to_num(level - (hi - 40), nan=0.0) / 40 * 5).astype(int), 0, 4)   # the top 40 dB in five steps
            for i, name in enumerate(("s5", "s4", "s3", "s2", "s1")):
                self.view.points(f"r_field{i}", pts[ok & ~shadow & (bins == i)], name, 6)
            self.view.points("r_field_shadow", pts[ok & shadow], "muted", 6)
        key = (model.id, self.mode)
        if self.framed != key:
            self.view.look([0, 0, 0], 1.65, -38, 24)
            self.framed = key
        self.view.redraw()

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
        self.mode = state.get("mode", self.mode)
        if self.mode not in ("layers", "geometry", "tile"):
            self.mode = "layers"
        self.stack_i = int(state.get("stack", self.stack_i))
        self.frequency = float(np.clip(state.get("frequency", self.frequency), 1e6, 1e12))
        self.angle = float(np.clip(state.get("angle", self.angle), -180, 180))
        self.pol = state.get("pol", self.pol)
        if self.pol not in ("V", "H"):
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
        if self.win.job:
            self.win.stop()
