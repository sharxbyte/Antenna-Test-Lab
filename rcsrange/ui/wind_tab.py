"""Wind Tunnel tab: airflow over a wing section or the whole model, and radar echoes from sharp edges."""
from __future__ import annotations

import json
import shutil
import time
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QHeaderView, QLineEdit, QSlider, QSplitter, QVBoxLayout, QWidget

from .. import airview, ducts, flight, flow, gpu, hot, native, openings, section, surfaces, thrust, tunnel
from .. import wind as W
from ..parts import left_note
from ..rcs import dbsm
from . import keys, theme
from .plots import POLES, Scale, XYPlot, two_sided
from .report_tab import Table
from .view3d import View3D
from .widgets import Choice, Job, Number, Panel, button, check, documents, label, remember, row

# PARKED: powered, gliding and hover flight need engine thrust and control surfaces, which are out of scope (static aircraft).
# FLIGHTS = {"aerodynamics": "Aerodynamics only", "powered": "Powered flight", "gliding": "Gliding", "hover": "Hover and vertical take-off"}
BINS = (-60.0, -45.0, -30.0)              # dBsm; the line of an edge grows thicker at each
WIDTH = (1.5, 3.5, 5.5, 8.0)
DRAG = {"lift": "From lift", "friction": "Friction (formula)", "blunt": "Blunt areas (least certain)", "pressure": "From pressure, with shocks and lift",
        "duct": "Air through intakes and exhausts"}


RECALL = 12                                        # recent runs kept in memory


MIST = .0055                  # size of the puffs the air is drawn with, as a share of the model's length
WISP = 7                      # puffs in each wisp that drifts along a path
TIP, BELLY = .08, 1.6         # size of the air at the ends of a stream and in the middle of it, against the puff size MIST
AIR_BASE = 30                 # slider value of the airflow opacity that looks as it did before the slider existed


def taper(u):
    """Size factor along a stream, u from 0 at its start to 1 at its end: from a point, widening to the middle and back to a
    point. The sine to a power a little over 1 keeps the tips slim for longer, so they end gradually pointed."""
    return TIP + (BELLY - TIP) * np.sin(np.pi * np.clip(np.asarray(u, float), 0, 1)) ** 1.25


def line_fraction(lines):
    """How far along its own line each point of lines["points"] lies, 0 to 1."""
    counts = np.asarray(lines["count"], int)
    first = np.repeat(np.cumsum(counts) - counts, counts)
    return (np.arange(counts.sum()) - first) / np.maximum(np.repeat(counts, counts) - 1, 1)


class WindTab(QWidget):
    OPT = dict(what="model", model=None, method="Quick", detail="Normal", mach=.23, unit="Mach", alpha=4.0, beta=0.0, height=0.0, warmer=0.0, curve=True,
               flight="aerodynamics", ground=5.0, lines=True, shocks=True, contours=False, vortices=False, colour="pressure", edges=False, arrows=True, animate=True, freq=10e9, pol="V", seen=45.0, air_opacity=AIR_BASE,
               source="cut", at=.25, code="0012", chord=1.0, smach=.2, through=True, speeds="", diff=None, **tunnel.SMOOTH)

    def __init__(self, win):
        super().__init__()
        self.win, self.opt, self.outline, self.framed, self.kept = win, dict(self.OPT), None, None, None
        self._cost, self._echo = {}, {}
        self._measuring = None                         # (key, Job) measuring a model away from the window
        self._retired = set()                          # measurements no longer wanted, still running
        self._shapes = {}                              # id(model) -> (model, shape key), found by measuring
        self._passages = {}                            # shape key -> ducts.Passages
        self.recall = {}                               # (name, key) -> result of recent runs, so going back to earlier settings shows them at once
        self._flow_paths, self._lift_path = [], None
        self._animation_started, self._mist = 0.0, MIST          # _mist: size of a puff of drawn air, m
        self.animation_timer = QTimer(self, interval=80)
        self.animation_timer.timeout.connect(self.animation_frame)
        self.win.tabs.changed.connect(self.tab_changed)
        self.top = QWidget(objectName="panel")
        self.tl = QVBoxLayout(self.top)
        self.tl.setContentsMargins(14, 8, 14, 8)
        self.panel, self.out, self.view, self.scale, self.key_text = Panel(), Panel(), View3D(), Scale(), label("", "muted")
        self.side = QWidget(objectName="panel")
        sv = QVBoxLayout(self.side)
        sv.setContentsMargins(8, 6, 8, 6)
        sv.addWidget(self.view, 1)
        sv.addWidget(keys.Hints(keys.hint))
        sv.addWidget(self.scale)
        sv.addWidget(self.key_text)
        sp = QSplitter()
        for w, s in ((self.panel, 0), (self.side, 3), (self.out, 2)):
            sp.addWidget(w)
            sp.setStretchFactor(sp.count() - 1, s)
        self.panel.setMinimumWidth(310)
        self.out.setMinimumWidth(400)
        sp.setSizes([330, 620, 460])
        remember(sp, win.settings, "wind")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.top)
        lay.addWidget(sp, 1)

    # ------------------------------------------------------------ what it works on
    @property
    def p(self):
        return self.win.p

    @property
    def m(self):
        return self.p.model(self.opt["model"])

    def get_state(self):
        return dict(self.opt)

    def set_state(self, s):
        self.opt = {**self.OPT, **{k: v for k, v in s.items() if k in self.OPT}}
        self.opt["flight"] = "aerodynamics"            # older projects may have saved a parked kind of flight
        self.framed = None
        self._flow_paths, self._lift_path = [], None
        self.view.remove("w_air_pulses", "w_air_wisps")
        self.sync_animation()

    def set_animation(self, on):
        self.opt["animate"] = bool(on)
        self.sync_animation()
        if not self.opt["animate"]:
            self.view.remove("w_air_pulses", "w_air_wisps")
        self.view.redraw()

    def toggle_animation(self):
        self.set_animation(not self.opt["animate"])

    def set_view_option(self, key):
        self.opt[key] = not self.opt[key]
        self.show_result()

    def tab_changed(self, index):
        if index != 2:
            self.animation_timer.stop()
            self.view.remove("w_air_pulses", "w_air_wisps")
        else:
            self.sync_animation()

    def air_k(self):
        """How much denser than before the airflow is drawn, from the opacity slider."""
        return float(self.opt["air_opacity"]) / AIR_BASE

    def set_air_opacity(self, v):
        """The slider: only the air is drawn again, not the model and its colours."""
        self.opt["air_opacity"] = v
        air = getattr(self, "_streams", None)
        if air is not None and self.opt["lines"] and "w_air" in self.view.actors:
            self.view.cloud("w_air", air[0], air[1], min(.07 * self.air_k(), 1.0))
            self.view.redraw()

    def sync_animation(self):
        on = self.opt["animate"] and self.win.tabs.index() == 2 and bool(self._flow_paths or self._lift_path is not None)
        if on and not self.animation_timer.isActive():
            self._animation_started = time.monotonic()
            self.animation_timer.start()
        elif not on:
            self.animation_timer.stop()

    def prepare_animation(self, lines):
        """Each line timed by the air's own speed along it, so the dashes move fast where the air is fast."""
        points = np.asarray(lines["points"], float)
        counts = np.asarray(lines["count"], int)
        speed = np.asarray(lines.get("speed", np.ones(len(points))), float)
        paths, start = [], 0
        for count in counts:
            line, v = points[start:start + count], speed[start:start + count]
            start += count
            if len(line) < 2:
                continue
            step = np.linalg.norm(np.diff(line, axis=0), axis=1) / np.maximum(.5 * (v[1:] + v[:-1]), .05)
            when = np.r_[0.0, np.cumsum(step)]
            if when[-1] > 0:
                paths.append((line, when))
        stride = max(1, int(np.ceil(len(paths) / 200)))
        self._flow_paths = paths[::stride]

    def animation_frame(self):
        if not self.opt["animate"] or self.win.tabs.index() != 2:
            self.animation_timer.stop()
            return
        phase = ((time.monotonic() - self._animation_started) / 3.2) % 1.0
        vertices = []
        if self._flow_paths:
            lines, distances = zip(*self._flow_paths)
            total = np.array([d[-1] for d in distances])
            dash = total * .08                        # in time along each line
            shift = np.arange(len(lines)) * .61803398875
            start = ((phase + np.array([0, .5])[None] + shift[:, None]) % 1.0) * (total - dash)[:, None]
            at = (start[..., None] + dash[:, None, None] * np.linspace(0, 1, WISP)).reshape(len(lines), -1)      # two wisps per line
            puffs = native.along(list(lines), list(distances), at).reshape(-1, 3)
            swell = np.tile(np.sin(np.pi * (np.arange(WISP) + .5) / WISP), len(puffs) // WISP)        # thin at both ends
            along = np.clip(at / total[:, None], 0, 1).reshape(-1)       # how far along its stream each puff is
            self.view.cloud("w_air_wisps", puffs, self._mist * (1 + .9 * swell) * taper(along), np.clip((.05 + .2 * swell) * self.air_k(), 0, 1))
        if self._lift_path is not None:
            a, b = self._lift_path
            start = phase * .8
            vertices.extend((a + (b - a) * start, a + (b - a) * min(1.0, start + .2)))
        self.view.remove("w_air_pulses")
        if vertices:
            segs = np.arange(len(vertices)).reshape(-1, 2)
            self.view.lines("w_air_pulses", np.asarray(vertices), segs, "text", 2.2, .55, front="near")
        self.view.redraw()

    def escape(self):
        pass

    delete = escape

    def frame(self):
        self.framed = None
        self.draw()

    home = frame

    def put(self, k, rebuild=True):
        def f(v):
            self.opt[k] = v
            QTimer.singleShot(0, self.build if rebuild else self.show_result)
        return f

    def shape_key(self):
        """The shape's key, or None while the model is still being measured (see body)."""
        k = self._shapes.get(id(self.m))
        if k is not None and k[0] is self.m:
            return k[1]
        if self.m is not None and len(self.m.F) < tunnel.IN_PROCESS:   # quick to find for a small model
            self._shapes[id(self.m)] = (self.m, tunnel.shape_key(self.m))
            return self._shapes[id(self.m)][1]
        self.body()
        return None

    def measuring(self):
        return self.m is not None and self.shape_key() is None

    def key(self, *names):
        m, o = self.m, self.opt
        air = m.air
        if "flight" in names and air:                  # the aerodynamic analysis does not use the mass
            air = {k: v for k, v in air.items() if k != "mass"}
        elif air:                                      # nor does the airflow use the mass or the centre of gravity: a
            air = {k: v for k, v in air.items() if k not in ("mass", "cg")}     # change of them keeps its result
        return json.dumps([self.shape_key(), air, hot.key(m), None, {k: o[k] for k in ("mach", "height", "warmer", "through", *self.smooth_names(), *names)}], sort_keys=True, default=str)

    def wind_key(self):
        return self.key("alpha", "beta", "method", "detail", "curve")

    def speeds_key(self):
        """The settings of a run at several speeds: every setting of one run but the speed."""
        k = json.loads(self.wind_key())
        k[4].pop("mach", None)
        return json.dumps(k, sort_keys=True, default=str)

    def speeds(self):
        """The speeds to run, as Mach numbers: the one set, and any others typed under "Several speeds"."""
        out = {round(float(self.opt["mach"]), 4)}
        for t in str(self.opt["speeds"]).replace(";", ",").split(","):
            t = t.strip()
            if t:
                v = float(t)                           # a typing error is caught where it is typed
                if not 0 < v <= flow.HIGH:
                    raise ValueError(f"Mach {v:g} is outside 0 to {flow.HIGH:g}")
                out.add(round(v, 4))
        return sorted(out)

    def speed_runs(self):
        """{Mach: result} of the last run at several speeds, if it was made with the settings shown now."""
        r = self.p.results.get("wind_speeds")
        if not r or r["key"] != self.speeds_key() or self.measuring():
            return {}
        return {float(a): x for a, x in zip(r["data"]["machs"], r["data"]["runs"])}

    def fly_key(self):
        return self.key("flight", "alpha")

    def result(self, name, key):
        if self.measuring():
            return None, False
        r = self.p.results.get(name)
        if r and r["key"] != key and (name, key) in self.recall:
            self.p.results[name] = r = dict(key=key, data=self.recall[(name, key)])
        if name == "wind" and (not r or r["key"] != key):         # one of the speeds of a run at several: shown at once
            got = self.speed_runs().get(round(float(self.opt["mach"]), 4))
            if got is not None:
                self.p.results[name] = r = dict(key=key, data=got)
        return (r["data"], r["key"] == key) if r else (None, False)

    def change(self, name, **k):
        """Change the flight settings of the model as one step that can be undone."""
        def f(v):
            self.win.begin(f"Change {name}", f"{self.opt['model']}{name}")
            i = self.p.models.index(self.m)
            self.p.models[i] = replace(self.m, air={**(self.m.air or {}), **k.get("make", lambda x: {name: x})(v)})
            self.win.touch()
            QTimer.singleShot(0, self.build)
        return f

    # PARKED: engine thrust, powered/gliding/hover flight, moving control surfaces and flight envelopes are out of scope (static aircraft); kept for reimplementation.
    # def feature(self, i, k, jet=True):
    #     """Change a setting of a cut opening (i: its number), or of marked faces (i: "stack" or "mark", and its number)."""
    #     def f(v):
    #         self.win.begin("Change thrust", f"{self.opt['model']}port{i}{k}")
    #         m, j = self.m, self.p.models.index(self.m)
    #         if isinstance(i, tuple):
    #             at = i[1]
    #             if i[0] == "mark":                     # an intake cover
    #                 self.p.models[j] = replace(m, marks=[{**x, k: v} if n == at else x for n, x in enumerate(m.marks)])
    #             else:
    #                 s = m.stacks[at]
    #                 new = replace(s, jet={**thrust.JET, **(s.jet or {}), k: v}) if jet else replace(s, recovery=v)
    #                 self.p.models[j] = replace(m, stacks=[new if n == at else x for n, x in enumerate(m.stacks)])
    #             self.win.touch()
    #             QTimer.singleShot(0, self.build)
    #             return
    #         q = dict(m.features[i])
    #         q.update({"jet": {**thrust.jet_of(q), k: v}} if jet else {k: v})
    #         self.p.models[j] = replace(m, features=[q if n == i else x for n, x in enumerate(m.features)])
    #         self.win.touch()
    #         QTimer.singleShot(0, self.build)
    #     return f

    # ------------------------------------------------------------ controls
    def refresh(self):
        if self.m is None:
            self.opt["model"] = self.p.models[0].id if self.p.models else None
        self.build()

    def build(self):
        o, p = self.opt, self.p
        while self.tl.count():
            w = self.tl.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        ws = [label("Test", wrap=False), Choice([("Whole model", "model"), ("Wing section", "section")], o["what"], self.put("what"))]
        if p.models:
            ws += [label("Model", wrap=False), Choice([(m.name, m.id) for m in p.models], o["model"], self.put("model"))]
        if o["what"] == "model":
            real, why = tunnel.method_for(o["mach"], o["method"])
            names = {"Quick": "Quick (seconds)", "Detailed": "Detailed (shock waves)"}
            only = [real] if why else list(names)
            ws += [label("Airflow", wrap=False), Choice([(names[k], k) for k in only], real, self.put("method")),
                   label("Fineness", wrap=False), Choice(list(W.PANELS), o["detail"], self.put("detail"))]
        self.go = button("Calculate", self.run if o["what"] == "model" else self.run_section, primary=True)
        self.go.setEnabled(o["what"] == "section" or (self.m is not None and not self.measuring()))
        ws += [self.go, *self.win.calc_checks("gpu")]
        w = row(*ws, stretch=True)
        for c in w.findChildren(Choice):
            c.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToContents)
        self.tl.addWidget(w)
        if o["what"] == "model" and self.m is not None:
            if why:
                self.tl.addWidget(label(why + ".", "muted"))
            if note := left_note(self.m, "wind"):
                self.tl.addWidget(label(note, "muted"))
            if real == "Detailed":
                self.tl.addWidget(label(self.expected(), "muted"))
                if o["detail"] == "Fine":
                    self.tl.addWidget(self.fine_row())
        P, at = self.panel, self.panel.verticalScrollBar().value()
        P.reset()
        self.side.setVisible(o["what"] == "model")
        if o["what"] == "section":
            self.section_controls(P)
        elif self.m is None:
            P.add(label("Make or import a shape in the Model tab first.", "muted"))
        else:
            self.air_controls(P)
            self.surface_controls(P)
            self.stability_controls(P)
            self.view_controls(P)
        QTimer.singleShot(0, lambda: P.verticalScrollBar().setValue(at))
        self.show_result()

    def fine_row(self):
        """Where the solver next to the craft (PyFR in WSL) stands, with a button to set it up when only that is missing."""
        from .. import wslpyfr
        if "fine" not in self._cost:
            self._cost["fine"] = wslpyfr.status()
        st = self._cost["fine"]
        if st.ready:
            return label(f"Fine: PyFR solves the air touching the model in WSL on the {st.card}. " + st.note, "muted")
        can = st.distro and st.python and not any("driver" in p or "no Linux" in p for p in st.problems)
        parts = [label("Fine: the solver next to the craft is not ready. " + "; ".join(st.problems) + ".", "muted")]
        if can:
            parts.append(button("Set up the fine solver", self.setup_fine, "Makes a Python environment for PyFR inside WSL from the wheels "
                                                                          "the program came with. Takes a minute or two"))
        return row(*parts, stretch=True)

    def setup_fine(self):
        from .. import wslpyfr
        from ..const import user_dir
        st = self._cost["fine"]

        def done(_):
            self._cost.pop("fine", None)
            self.build()
        self.win.start(lambda prog, stop: wslpyfr.setup(st.distro, user_dir() / "fine-setup", prog, stop), done, "Setting up the fine solver")

    def expected(self):
        """Time and memory a detailed run will take."""
        o, card = self.opt, self.p.use_gpu()
        k = (self.shape_key(), *(o[n] for n in self.smooth_names()), round(o["mach"], 2) < 1.15, o["detail"], o["beta"] == 0, card)
        if k not in self._cost:
            b = self.body()
            if b is None:
                return "Measuring the model to estimate the time…"
            if isinstance(b, str):
                return b
            try:
                self._cost[k] = flow.cost(b, o["mach"], o["detail"], o["beta"], flow.cells_for(b, o["detail"], card), card)
            except ValueError as e:
                return str(e)
        c = self._cost[k]
        n = len(tunnel.curve_angles(o["alpha"])) if o["curve"] else 1
        s = c["seconds"] * n
        t = f"{s:.0f} seconds" if s < 90 else f"{s / 60:.0f} minutes" if s < 5400 else f"{s / 3600:.1f} hours"
        on = f"on the {gpu.name()}" if card else "on the processor, because the graphics card is off or missing. Cells are larger to make up for that"
        return f"Up to {t}{f' for {n} angles' if n > 1 else ''} with {c['cells'] / 1e6:.2g} million cells and {c['memory'] / 1e9:.2g} GB, {on}."

    def air_controls(self, P):
        o = self.opt
        P.head("Air")
        a = self.air()
        now = next((n for n, v in tunnel.SPEEDS.items() if abs(v[0] - o["mach"]) < 1e-6 and v[1] == o["height"]), None)

        def preset(n):
            if n:
                o["mach"], o["height"] = tunnel.SPEEDS[n]
                QTimer.singleShot(0, self.build)
        P.field("Typical speed", Choice([("Own values", None)] + [(f"{n} (Mach {v[0]:g})", n) for n, v in tunnel.SPEEDS.items()], now, preset))
        P.field("Speed in", Choice(["Mach", "knots"], o["unit"], self.put("unit")))
        k = 1.0 if o["unit"] == "Mach" else a.a / tunnel.KNOT
        P.field("Speed", Number(o["mach"], "" if k == 1 else "kn", k, 0, flow.HIGH * k, 3 if k == 1 else 0, .05 * k, self.put("mach")))
        more = QLineEdit(str(o["speeds"]))
        more.setPlaceholderText("for example 0.3, 0.6, 0.9")
        more.setToolTip("Other Mach numbers to run with the same settings, in one go. Each is kept, and the speed shown "
                        "can then be switched without calculating again")

        def typed():
            old = o["speeds"]
            o["speeds"] = more.text()
            try:
                self.speeds()
            except ValueError as e:
                o["speeds"] = old
                self.win.message(f"Several speeds: {e}" if "Mach" in str(e) else "Several speeds: type Mach numbers with commas between them", "warn")
                more.setText(str(old))
                return
            QTimer.singleShot(0, self.build)
        more.editingFinished.connect(typed)
        P.field("Several speeds (Mach)", more)
        P.field("Height", Number(o["height"], "m", 1, -400, 30000, 0, 500, self.put("height")))
        P.field("Warmer than standard", Number(o["warmer"], "°C", 1, -60, 60, 0, fn=self.put("warmer")))
        P.field("Angle of attack", Number(o["alpha"], "°", 1, -20, 35, 1, fn=self.put("alpha")))
        P.field("Sideslip", Number(o["beta"], "°", 1, -30, 30, 1, fn=self.put("beta")))
        P.add(check("Curves against angle of attack", o["curve"], self.put("curve"), "Show how the airflow changes with angle of attack. The detailed method runs three angles for it: the chosen one, and 4° to each side"))

    def air(self):
        return W.atmosphere(self.opt["height"], self.opt["warmer"])

    def volume_cg(self):
        """The centre of gravity estimated from hollow wings and fins and a fuselage (flight.estimated_cg). Kept per shape."""
        return self._cost.get(("cg", self.shape_key()))

    def stability_controls(self, P):
        """The centre of gravity and the button for the aerodynamic stability about it. No mass, engine or thrust."""
        m = self.m
        s = flight.settings(m)
        P.head("Stability")
        b = self.body()
        if b is None:
            P.add(label("Measuring the model…", "muted"))
            return
        if isinstance(b, str):
            P.add(label(b, "warn"))
            return
        user_cg = s["cg"] is not None
        volume_cg = None if user_cg else self.volume_cg()
        cg = np.asarray(s["cg"], float) if user_cg else volume_cg
        if cg is None:
            cg = b.centre

        def move(i):
            return self.change(f"cg{i}", make=lambda v: {"cg": [v if j == i else x for j, x in enumerate(cg)]})
        P.field("Centre of gravity, from the nose", Number(b.V[:, 0].max() - cg[0], "m", 1, -1e4, 1e4, 3, .01, lambda v: move(0)(b.V[:, 0].max() - v)))
        P.field("Centre of gravity, up", Number(cg[2], "m", 1, -1e4, 1e4, 3, .01, move(2)))
        if user_cg:
            P.add(label("User-adjusted centre of gravity.", "muted"))
            P.add(button("Use the estimate", lambda: self.change("cg")(None), "Hollow wings and fins, and a fuselage weighted as in metal aircraft"))
        elif volume_cg is not None:
            P.add(label("Estimated: wings and fins hollow (skin and ribs), the fuselage's weight centred at 43.5% of its length, as in "
                        "metal aircraft. Engines, landing gear, fuel and load are left out. Editing a value sets your own centre.", "muted"))
        else:
            P.add(label("No centre of gravity could be estimated for this model. Enter one.", "warn"))
        P.add(button("Calculate stability", self.run_flight, "Lift, drag and pitching moment at this angle, and the static margin"))

    def show_stability(self, P):
        r, fresh = self.result("wind_flight", self.fly_key())
        P.head("Stability")
        if r is None or r.get("kind") != "aerodynamics":
            P.add(label("Press Calculate stability to see the static stability about the centre of gravity.", "muted"))
            return
        if not fresh:
            P.add(label("Out of date: the model or the settings have changed. Press Calculate stability again.", "warn"))
        self.cards(P, [("Lift coefficient", f"{r['lift']:.3f}", ""), ("Drag coefficient", f"{r['drag']:.4f}", ""), ("Nose-up moment", f"{r['pitch']:.4f}", "coefficient")])
        s = r["stable"]
        P.add(label(f"The centre of gravity is {abs(100 * s):.0f}% of the chord {'ahead of' if s >= 0 else 'behind'} the point where lift acts, so the model is "
                    f"{'stable' if s > 0.02 else 'close to neutral' if s > -.02 else 'unstable and needs a computer to fly it'}. Airframe forces only; mass and engine thrust are not included.", "muted"))
        self.notes(P, r["notes"])

    # PARKED: engine thrust, powered/gliding/hover flight, moving control surfaces and flight envelopes are out of scope (static aircraft); kept for reimplementation.
    # def flight_controls(self, P):
    #     o, m = self.opt, self.m
    #     s = flight.settings(m)
    #     P.head("Flight")
    #     P.field("Kind", Choice([(v, k) for k, v in FLIGHTS.items()], o["flight"], self.put("flight")))
    #     if o["flight"] != "aerodynamics":
    #         P.field("Mass", Number(s["mass"], "kg", 1, 0, 1e6, 3, fn=self.change("mass")))
    #     b = self.body()
    #     if isinstance(b, str):
    #         P.add(label(b, "warn"))
    #         return
    #     user_cg = s["cg"] is not None
    #     volume_cg = None if user_cg else flight.volume_centre(m)
    #     cg = np.asarray(s["cg"], float) if user_cg else volume_cg
    #     if cg is None:
    #         cg = b.centre

    #     def move(i):
    #         return self.change(f"cg{i}", make=lambda v: {"cg": [v if j == i else x for j, x in enumerate(cg)]})
    #     P.field("Centre of gravity, from the nose", Number(b.V[:, 0].max() - cg[0], "m", 1, -1e4, 1e4, 3, .01, lambda v: move(0)(b.V[:, 0].max() - v)))
    #     P.field("Centre of gravity, up", Number(cg[2], "m", 1, -1e4, 1e4, 3, .01, move(2)))
    #     if user_cg:
    #         P.add(label("User-adjusted centre of gravity.", "muted"))
    #     elif volume_cg is not None:
    #         P.add(label("Default assumes uniform density by volume. Editing a value sets a user-adjusted centre.", "muted"))
    #     else:
    #         P.add(label("Cannot estimate a volume centre from this mesh. The displayed aerodynamic reference is a placeholder; enter a centre manually.", "warn"))
    #     if o["flight"] == "hover":
    #         P.field("Height above the ground", Number(o["ground"], "m", 1, 0, 1e4, 2, .5, self.put("ground")))
    #     else:
    #         self.control_list(P, s)
    #     if o["flight"] == "aerodynamics":
    #         P.add(button("Calculate flight", self.run_flight))
    #         return
    #     ports, done = [(i, f) for i, f in enumerate(m.features) if f["kind"] != "Window"], set()
    #     for f in openings.marked(m):                   # patches of one thing share their settings
    #         if f["at_list"] not in done:
    #             done.add(f["at_list"])
    #             ports.append((f["at_list"], {**f, "name": f["of"]}))
    #     if o["flight"] != "gliding":
    #         P.head("Thrust")
    #         if not any(f["kind"] in ("Thrust port", "Exhaust") for _, f in ports):
    #             P.add(label("This model has no thrust outlet. In the Model tab, mark exhaust faces or cut a thrust port.", "muted"))
    #         elif any(f["kind"] == "Intake" for _, f in ports):
    #             P.add(label("The model has an intake and an exhaust, so it is taken to have an engine. Its settings start from usual values.", "muted"))
    #         for i, f in ports:
    #             if f["kind"] == "Intake":
    #                 P.add(label(f["name"], wrap=False))
    #             else:
    #                 role = "Residual exhaust" if f["kind"] == "Exhaust" else "Thruster"
    #                 P.add(label(f"{f['name']} — {role}", wrap=False))
    #             if f["kind"] == "Intake":
    #                 P.field("Pressure kept", Number(f.get("recovery", thrust.RECOVERY), "%", 100, 20, 100, 1, fn=self.feature(i, "recovery", False)))
    #                 continue
    #             j = thrust.jet_of(f)
    #             P.field("Pressure ratio", Number(j["ratio"], "", 1, 1, 60, 2, .1, self.feature(i, "ratio")))
    #             P.field("Temperature", Number(j["temp"], "K", 1, 200, 2500, 0, 50, self.feature(i, "temp")))
    #             P.field("Bypass air", Number(j["cold"], "%", 100, 0, 95, 0, 5, self.feature(i, "cold")))
    #             if j["cold"]:
    #                 P.field("Bypass pressure ratio", Number(j["cold_ratio"], "", 1, 1, 10, 2, .1, self.feature(i, "cold_ratio")))
    #                 P.field("Bypass temperature", Number(j["cold_temp"], "K", 1, 200, 1200, 0, 10, self.feature(i, "cold_temp")))
    #             P.field("Turn the exhaust" if f["kind"] == "Exhaust" else "Turn the jet",
    #                     Number(j["tilt"], "° from the port", 1, 0, 90, 1, 5, self.feature(i, "tilt")))
    #             if j["tilt"]:
    #                 P.field("Toward", Number(j["aim"], "° around the opening", 1, -360, 360, 0, 15, self.feature(i, "aim")))
    #                 P.add(button("Turn toward the tail", lambda i=i, f=f, j=j: self.feature(i, "aim")(thrust.tailward(f, j["tilt"]))))
    #             P.add(check("Ejector draws in outside air", j["ejector"] > 1, lambda on, i=i: self.feature(i, "ejector")(8.0 if on else 0.0)))
    #             if j["ejector"] > 1:
    #                 P.field("Mixing duct area", Number(j["ejector"], "× the jet", 1, 1.1, 100, 1, 1, self.feature(i, "ejector")))
    #                 P.field("Mixing efficiency", Number(j["mixing"], "%", 100, 0, 100, 0, 5, self.feature(i, "mixing")))
    #     P.add(button("Calculate flight", self.run_flight))

    # PARKED: engine thrust, powered/gliding/hover flight, moving control surfaces and flight envelopes are out of scope (static aircraft); kept for reimplementation.
    # def control_list(self, P, s):
    #     ks = [{n: v for n, v in asdict(k).items() if n != "pieces"} for k in s["controls"] if not k.pieces]
    #     for i, k, ps in surfaces.marked(self.m):
    #         put = lambda n, i=i: self.feature(("mark", i), n, False)
    #         upright = ps and all(abs(p.hinge[2]) > .8 for p in ps)
    #         if not ks and i == next(j for j, *_ in surfaces.marked(self.m)):
    #             P.head("Control surfaces")
    #         P.add(label(k["name"], wrap=False))
    #         if not ps:
    #             continue
    #         P.field("Angle, trailing edge to the left" if upright else "Angle, trailing edge down", Number(k["angle"], "°", 1, -k["limit"], k["limit"], 1, fn=put("angle")))
    #         P.field("Largest angle", Number(k["limit"], "°", 1, 1, 60, 0, fn=put("limit")))
    #         if len({p.side for p in ps}) > 1:
    #             P.add(check("The two sides move opposite ways", k["opposite"], put("opposite")))
    #         if not k["opposite"] and not upright:
    #             P.add(check("Used to hold the nose", k["trim"], put("trim")))
    #     for x in surfaces.problems(self.m):
    #         P.add(label(x + ".", "warn"))
    #     if surfaces.turned(self.m):
    #         P.add(label("The radar sees the surfaces at these angles too, in the Test Range and Radar Profile tabs. The model itself stays as it is.", "muted"))
    #     if not ks:
    #         if not surfaces.marked(self.m):
    #             P.head("Control surfaces")
    #             P.add(label("To add one, choose its faces at a trailing edge in the Model tab and mark them as a control surface. Their front edge becomes the hinge.", "muted"))
    #         return

    #     def put(i, k):
    #         return self.change(f"control{i}{k}", make=lambda v: {"controls": [{**c, k: v} if n == i else c for n, c in enumerate(ks)]})
    #     P.head("Control surfaces")
    #     P.add(label("Set by shares of the span, as in older projects. New ones are marked on the model, in the Model tab.", "muted"))
    #     for i, c in enumerate(ks):
    #         P.field("Name", self.text(c["name"], put(i, "name")))
    #         P.field("Angle, trailing edge down", Number(c["angle"], "°", 1, -60, 60, 1, fn=put(i, "angle")))
    #         P.field("From the middle to the tip", row(Number(c["inner"], "%", 100, 0, 99, 0, fn=put(i, "inner")), Number(c["outer"], "%", 100, 1, 100, 0, fn=put(i, "outer"))))
    #         P.field("Share of the chord", Number(c["chord"], "%", 100, 2, 60, 0, fn=put(i, "chord")))
    #         P.field("Travel", Number(c["limit"], "°", 1, 1, 60, 0, fn=put(i, "limit")))
    #         P.add(check("The two sides move opposite ways", c["opposite"], put(i, "opposite")))
    #         if not c["opposite"]:
    #             P.add(check("Used to hold the nose", c["trim"], put(i, "trim")))
    #         P.add(button("Remove", lambda i=i: self.change("controls")([c for n, c in enumerate(ks) if n != i])))

    @staticmethod
    def text(value, fn):
        w = QLineEdit(value)
        w.editingFinished.connect(lambda: fn(w.text()) if w.text() != value else None)
        return w

    def smooth_names(self):
        """The smoothing settings that change a result: none while smoothing is off."""
        return ("smooth", "crease", "passes") if self.opt["smooth"] else ("smooth",)

    def surface_controls(self, P):
        """A smoothed copy of a faceted mesh for the airflow only. The model itself and its radar echo are unchanged."""
        o = self.opt
        P.head("Surface")
        P.add(check("Smooth facets for the airflow", o["smooth"], self.put("smooth"),
                    "Rounds off the flat facets of a mesh made for printing, for the airflow only. The model and its echo stay as they are"))
        if o["smooth"]:
            P.field("Keep edges sharper than", Number(o["crease"], "°", 1, 5, 89, 0, 5, self.put("crease")))
            P.field("Passes", Number(o["passes"], "", 1, 1, 200, 0, 5, self.put("passes")))
            P.add(label("Nodes are moved, not added, so a very coarse mesh stays coarse. Refine it in the Model tab first. "
                        "How far the surface moved is listed with the results.", "muted"))
        passages = self._passages.get(self.shape_key()) if not self.measuring() else None
        if passages is None and not self.measuring():
            try:
                passages = ducts.outside(self.m)[2]
            except ValueError:
                passages = ducts.Passages([])
            self._passages[self.shape_key()] = passages
        if passages is not None and passages.mouths:
            P.add(check("Air passes through intakes and exhausts", o["through"], self.put("through"),
                        "On: air flows in and out of the passages at the aircraft's speed, as with the engines running, so you can see "
                        "how that changes the air over the model. Off: the passages are closed over. No engine thrust is calculated"))
            if not passages.open:
                P.add(label("The model needs both an intake and an exhaust or thrust port for air to pass through.", "muted"))

    def view_controls(self, P):
        o = self.opt
        P.head("Shown on the model")
        P.field("Colour", Choice([("Pressure", "pressure"), ("Lift", "lift"), ("Forward force and drag", "drag")], o["colour"],
                                 self.put("colour", False)))
        P.add(check("Airflow", o["lines"], self.put("lines", False)))
        if o["lines"]:
            P.add(check("Animate the airflow", o["animate"], self.set_animation, "Wisps drift along the paths at the air's own speed"))
            see = QSlider(Qt.Orientation.Horizontal)
            see.setRange(0, 100)
            see.setValue(int(o["air_opacity"]))
            see.setToolTip("How thick the air is drawn. Further right shows it more strongly, to the left it fades away")
            see.valueChanged.connect(self.set_air_opacity)
            P.field("Airflow opacity", see)
        if tunnel.method_for(o["mach"], o["method"])[0] == "Detailed":
            P.add(check("Shock waves", o["shocks"], self.put("shocks", False),
                        "Drawn as surfaces where the detailed run kept its airflow data, else as dots"))
            P.add(check("Mach number on the middle plane", o["contours"], self.put("contours", False),
                        "Lines of equal Mach number on the plane through the middle of the model, from the detailed run's airflow data"))
            P.add(check("Vortices", o["vortices"], self.put("vortices", False),
                        "Where the air spins faster than it is sheared (Q-criterion), from the detailed run's airflow data"))
        P.add(check("Forces, lift and centre of gravity", o["arrows"], self.put("arrows", False)))
        P.add(check("Radar echo of sharp edges", o["edges"], self.put("edges")))
        if o["edges"]:
            P.field("Frequency", Number(o["freq"], "GHz", 1e-9, .03, 300, 3, 1, self.put("freq", False)))
            P.field("Polarization", Choice([("Vertical", "V"), ("Horizontal", "H")], o["pol"], self.put("pol", False)))
            P.field("Seen from the nose, within", Number(o["seen"], "° to each side", 1, 0, 180, 0, 5, self.put("seen", False)))

    def body(self):
        """The model ready for the quick method, the reason why not, or None while it is still being measured.

        Measuring a large model takes seconds to minutes (29 s for a Cessna of 190,000 faces), so it runs away from the window
        and the tab is built again when it is done; before, picking a second craft froze the window meanwhile (2026-12-14)."""
        m = self.m
        smooth = tuple(self.opt[n] for n in self.smooth_names())
        known = self._shapes.get(id(m))
        if known is not None and known[0] is m and self._cost.get("body", (None,))[0] == (known[1], *smooth):
            return self._cost["body"][1]
        k = (id(m), *smooth)
        if self._measuring is None or self._measuring[0] != k or self._measuring[2] is not m:
            o = dict(self.opt)
            j = Job(lambda progress, stop: tunnel.measure_apart(m, o, stop))

            def done(r):
                if self._measuring and self._measuring[1] is j:
                    self._measuring = None
                self._shapes[id(m)] = (m, r["shape"])
                self._cost["body"] = ((r["shape"], *smooth), r["body"])
                self._cost[("cg", r["shape"])] = r["cg"]
                self._passages[r["shape"]] = r["passages"]
                self.build()

            def failed(e):
                if self._measuring and self._measuring[1] is j:
                    self._measuring = None
                self.win.message(e or "Measuring the model was stopped", "error" if e else None)
            j.finished_ok.connect(done)
            j.failed.connect(failed)
            old, self._measuring = self._measuring, (k, j, m)
            if old is not None:                        # an earlier model's measurement is no longer wanted
                old[1].stopped = True
                old[1].finished_ok.disconnect()
                old[1].failed.disconnect()
                self._retired.add(old[1])              # kept until its thread ends: Qt must not lose a running thread
                old[1].finished.connect(lambda x=old[1]: self._retired.discard(x))
            j.start()
        return None

    # ------------------------------------------------------------ running
    def store(self, name, key, text):
        def done(r):
            self.p.results[name] = dict(key=key, data=r)
            self.recall.pop((name, key), None)
            self.recall[(name, key)] = r
            while len(self.recall) > RECALL:
                self.recall.pop(next(iter(self.recall)))
            self.win.dirty = True
            self.build()
            self.win.message(text)
        return done

    def run(self):
        m, o, card, mats = self.m, dict(self.opt), self.p.use_gpu(), self.p.mats()
        machs = self.speeds()
        if len(machs) == 1:
            self.win.start(lambda prog, stop: tunnel.run(m, o, prog, stop, card, mats), self.store("wind", self.wind_key(), "Airflow finished"), "Calculating the airflow")
            return
        key, one = self.speeds_key(), self.store("wind", self.wind_key(), f"Airflow finished at {len(machs)} speeds")

        def work(prog, stop):
            runs, warm = [], None
            for i, a in enumerate(machs):                # slowest first, each detailed run from the air of the one before
                r = tunnel.run(m, dict(o, mach=a, warm=warm, keep_state=True), lambda x, i=i: prog((i + x) / len(machs)), stop, card, mats)
                warm = r.pop("_state", None)
                runs.append(r)
            return runs

        def done(runs):
            self.p.results["wind_speeds"] = dict(key=key, data=dict(machs=machs, runs=runs))
            one(runs[machs.index(round(float(o["mach"]), 4))])
        self.win.start(work, done, f"Calculating the airflow at {len(machs)} speeds")

    def run_flight(self):
        m, o, mats = self.m, dict(self.opt), self.p.mats()
        r, fresh = self.result("wind", self.wind_key())
        curve = r["curve"] if fresh and r["method"] in ("Detailed", "Newtonian") else None
        self.win.start(lambda prog, stop: tunnel.fly(m, o, "aerodynamics", curve, prog, stop, mats), self.store("wind_flight", self.fly_key(), "Stability finished"),
                       "Calculating the stability")

    # PARKED: engine thrust, powered/gliding/hover flight, moving control surfaces and flight envelopes are out of scope (static aircraft); kept for reimplementation.
    # def run_envelope(self):
    #     m, h, k, mats = self.m, self.opt["height"], str(self.opt["model"]), self.p.mats()
    #     key = tunnel.envelope_key(m)

    #     def done(r):
    #         self.p.results["envelopes"] = {**self.p.results.get("envelopes", {}), k: dict(key=key, **r)}
    #         self.win.dirty = True
    #         self.build()
    #         self.win.message("The Test Range now marks paths that this model cannot fly")
    #     self.win.start(lambda prog, stop: tunnel.envelope(m, h, prog, stop, mats=mats), done, "Calculating what it can fly")

    # ------------------------------------------------------------ results
    def show_result(self):
        P, at = self.out, self.out.verticalScrollBar().value()
        P.reset()
        if self.opt["what"] == "section":
            self.show_section(P)
        elif self.m is not None:
            self.show_wind(P)
            self.show_stability(P)
            self.show_kept(P)
            self.draw()
        else:
            self.view.remove("w_")
            self.view.redraw()
        QTimer.singleShot(0, lambda: P.verticalScrollBar().setValue(at))

    @staticmethod
    def cards(P, rows):
        cs = []
        for a, b, c in rows:
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 4, 18, 4)
            v.setSpacing(0)
            for t, k in ((a, "muted"), (b, "big"), (c or " ", "muted")):
                v.addWidget(label(t, k, wrap=False))
            cs.append(w)
        P.add(row(*cs, stretch=True))

    def printed_words(self):
        """" The file is printed at 1:N; these are the real craft's sizes." for a model enlarged from a print, else ""."""
        from ..model import scale_words
        m = self.m
        w = scale_words(m) if m is not None else ""
        return f" The file is {w}; these are the real craft's sizes." if w.startswith("printed") else ""

    def show_wind(self, P):
        r, fresh = self.result("wind", self.wind_key())
        P.head("Airflow")
        if r is None:
            P.add(label("Press Calculate to put the model in the wind.", "muted"))
            return
        if not fresh:
            P.add(label("Out of date: the model or the settings have changed. Press Calculate again.", "warn"))
        P.add(label(f"{r['model']}, {r['method'].lower()} method, Mach {r['mach']:.3g} ({r['speed']:.0f} m/s, {r['speed'] / tunnel.KNOT:.0f} kn) at {r['height']:.0f} m, angle of attack {r['alpha']:g}°"
                    + (f", sideslip {r['beta']:g}°" if r["beta"] else ""), "muted"))
        runs = self.speed_runs()
        if len(runs) > 1:
            o = self.opt
            others = [(f"Mach {a:g}", a) for a in runs if abs(a - o["mach"]) > 1e-9]

            def show(a):
                o["mach"] = a
                if o["diff"] is not None and abs(o["diff"] - a) < 1e-9:
                    o["diff"] = None
                QTimer.singleShot(0, self.build)
            P.add(row(label("Speed shown", wrap=False), Choice([(f"Mach {a:g}", a) for a in runs], round(float(o["mach"]), 4), show),
                      label("Colour the difference from", wrap=False),
                      Choice([("None", None)] + others, o["diff"], self.put("diff", False)), stretch=True))
        n = r["q"] * r["area"]
        self.cards(P, [("Lift", self.force(r["lift"] * n), f"coefficient {r['lift']:.3f}"), ("Drag", self.force(r["drag"] * n), f"coefficient {r['drag']:.4f}"),
                       ("Lift over drag", f"{r['lift'] / max(r['drag'], 1e-9):.1f}", "")])
        rows = [[DRAG[k], self.force(v * n), f"{v:.4f}"] for k, v in r["parts"].items() if k in DRAG and (v or k == "friction")]
        rows += [["Nose-up moment", f"{r['pitch'] * n * r['chord']:.3g} N·m", f"{r['pitch']:.4f}"]]
        if r["beta"]:
            rows += [["Side force, to the left", self.force(r["side"] * n), f"{r['side']:.4f}"], ["Rolling moment, right side down", f"{r['roll'] * n * r['span']:.3g} N·m", f"{r['roll']:.4f}"],
                     ["Turning moment, nose right", f"{r['yaw'] * n * r['span']:.3g} N·m", f"{r['yaw']:.4f}"]]
        if r["vortex"]:
            rows += [["Lift from edge vortices, included above", self.force(r["vortex"] * n), f"{r['vortex']:.3f}"]]
        for k, v in (r.get("hinge") or {}).items():
            rows += [[f"Air on the hinge of {k}", f"{abs(v):.3g} N·m, pushing it {'down' if v > 0 else 'up'}", ""]]
        P.add(Table(["Part", "Amount", "Coefficient"], rows))
        P.add(label(f"Area seen from above {r['area']:.4g} m², span {r['span']:.4g} m, mean chord {r['chord']:.4g} m, Reynolds number {r['re']:.3g}. Moments are about a quarter of the mean chord." + self.printed_words(), "muted"))
        c = r["curve"]
        if len(c["alpha"]) > 2:
            a = np.asarray(c["alpha"], float)
            for y, name in (("lift", "Lift coefficient"), ("drag", "Drag coefficient"), ("pitch", "Nose-up moment coefficient")):
                g = XYPlot(190)
                g.set(a, [(name, np.asarray(c[y], float), "s1", False)], "Angle of attack, degrees", name)
                P.add(g)
        y, per = airview.span_loading(r["V"], r["F"], r["cp"], r["alpha"], r["beta"])
        if np.ptp(y) > 0:
            g = XYPlot(190)
            g.set(y, [("Lift per metre of span", per * r["q"], "s1", False)], "Across the span, m (left is positive)", "Lift, N/m")
            P.add(label("Lift along the span, from the pressure only." + (" Parts below zero push the model down." if (per < 0).any() else ""),
                        "muted"))
            P.add(g)
        self.friction(P, r.get("friction") or [])
        P.add(label(f"Estimated stall at {r['stall']:.0f}°. {r['stall_how']}.", "muted"))
        self.notes(P, r["notes"])
        P.add(row(button("Keep for comparison", self.keep, "Show this design beside later ones"), button("Export CSV…", self.export),
                  button("Export airflow data…", self.export_volume, "The air around the model and on its skin, from the detailed method, as one NPZ file (numpy)"),
                  stretch=True))

    @staticmethod
    def friction(P, rows):
        """Friction of each layer stack, and how it changes as the skin warms."""
        if not rows:
            return
        names = {round(v, 9): k for k, v in hot.finishes().items()}
        P.add(label("Friction of the surface", "head"))
        P.add(Table(["Layers", "Finish", "Skin", "Friction"],
                    [[x["name"], names.get(round(x["grain"], 9), f"{x['grain'] * 1e6:.3g} µm grains"), f"{x['now']:.0f} °C", f"{x['cf_now']:.5f}"] for x in rows]))
        for x in rows[:3]:
            g = XYPlot(170)
            g.set(np.asarray(x["celsius"], float), [(x["name"], np.asarray(x["cf"], float), "s1", False)], "Skin temperature, °C", "Friction coefficient")
            P.add(g)
            P.add(label((f"{x['material']} stays solid and in use up to {x['solid_to']:.0f} °C." if x["solid_to"] is not None
                         else f"The highest temperature of {x['material'] or 'the body (not chosen in the Model tab)'} is not known, so the curve stops at a round figure.")
                        + " Warm air near the skin is thinner, so friction falls as the skin warms.", "muted"))

    @staticmethod
    def force(x):
        return flight.newtons(x)

    @staticmethod
    def notes(P, rows):
        if rows:
            P.add(label("\n".join("• " + n + ("" if n.endswith(".") else ".") for n in rows), "muted"))

    # PARKED: engine thrust, powered/gliding/hover flight, moving control surfaces and flight envelopes are out of scope (static aircraft); kept for reimplementation.
    # def show_flight(self, P):
    #     r, fresh = self.result("wind_flight", self.fly_key())
    #     P.head("Flight")
    #     env = self.p.results.get("envelopes", {}).get(str(self.opt["model"]))
    #     if r is None:
    #         P.add(label("Press Calculate flight to see aerodynamic stability." if self.opt["flight"] == "aerodynamics" else "Type the mass, then press Calculate flight.", "muted"))
    #         return
    #     if not fresh:
    #         P.add(label("Out of date: the model or the settings have changed. Press Calculate flight again.", "warn"))
    #     if r["kind"] == "gliding":
    #         if not r["ratio"]:
    #             P.add(label("This model makes no lift, so it cannot glide.", "warn"))
    #         else:
    #             self.cards(P, [("Best glide", f"{r['ratio']:.1f} : 1", f"at {r['ratio_speed']:.1f} m/s"), ("Least sink", f"{r['sink']:.2f} m/s", f"at {r['sink_speed']:.1f} m/s"), ("Stall speed", f"{r['stall']:.1f} m/s", f"{r['stall'] / tunnel.KNOT:.0f} kn")])
    #     elif r["kind"] == "aerodynamics":
    #         self.cards(P, [("Lift coefficient", f"{r['lift']:.3f}", ""), ("Drag coefficient", f"{r['drag']:.4f}", ""), ("Nose-up moment", f"{r['pitch']:.4f}", "coefficient")])
    #         P.add(label("Airframe forces and stability only; mass and engine thrust are not included.", "muted"))
    #     elif r["kind"] == "powered":
    #         l = r["level"]
    #         P.add(label("It can fly level at this speed." if l["ok"] else f"It cannot fly level at this speed. {l['why']}.", None if l["ok"] else "warn"))
    #         if l["ok"]:
    #             self.cards(P, [("Angle of attack", f"{l['alpha']:.1f}°", f"controls {l['control']:+.1f}°"), ("Thrust needed", self.force(l["thrust"]), f"of {self.force(l['available'])}" if np.isfinite(l["available"]) else "no port set"),
    #                            ("Tightest turn", f"{r['turn']['load']:.1f} g", f"{r['turn']['rate']:.1f}°/s")])
    #             if r["climb"]:
    #                 P.add(label(f"Steepest climb {r['climb']['angle']:.0f}°, gaining {r['climb']['rate']:.0f} m/s.", "muted"))
    #     else:
    #         P.add(label(r["why"] + ".", None if r["ok"] else "warn"))
    #         self.cards(P, [("Lift", self.force(r["lift"]), f"{100 * r['change']:+.1f}% from the ground"), ("Weight", self.force(r["weight"]), "")])
    #         if r["shares"]:
    #             P.add(Table(["Outlet", "Share of full thrust to hold level"], [[
    #                 f"{x['name']}{' (residual exhaust)' if x.get('kind') == 'Exhaust' else ''}{' (other side)' if i and r['rows'][i - 1]['feature'] == x['feature'] else ''}",
    #                 f"{100 * s:.0f}%"] for i, (x, s) in enumerate(zip(r["rows"], r["shares"]))]))
    #         if r["how"]:
    #             g = XYPlot(190)
    #             g.set(r["ground"], [("Lift at full thrust", np.array(r["ground_lift"]) / r["weight"], "s1", False)], "Height above the ground, m", "Lift over weight", level=(1.0, "weight"))
    #             P.add(g)
    #             P.add(label(r["how"] + ".", "muted"))
    #         c = r["change_over"]
    #         if c:
    #             P.add(label("From hover to flight on the wings", "head"))
    #             P.add(label("There is enough thrust all the way." if c["ok"] else "Thrust falls short on the way.", None if c["ok"] else "warn"))
    #             g = XYPlot(190)
    #             g.set(c["speed"], [("Thrust needed", np.array(c["need"]), "s1", False)], "Speed, m/s", "Thrust, N", level=(c["have"], "available"))
    #             P.add(g)
    #     if r["kind"] not in ("gliding", "aerodynamics"):
    #         P.add(label(r["limit"] + ".", "muted"))
    #         if r["rows"]:
    #             P.add(Table(["Outlet", "Thrust", "Gas speed", "Mass flow"], [[
    #                 f"{x['name']}{' (residual exhaust)' if x.get('kind') == 'Exhaust' else ''}", self.force(x["thrust"]),
    #                 f"{x['speed']:.0f} m/s", f"{x.get('flow_used', x['flow'] * r['share']):.3g} kg/s"] for x in r["rows"]]))
    #     if "stable" in r:
    #         s = r["stable"]
    #         P.add(label(f"The centre of gravity is {abs(100 * s):.0f}% of the chord {'ahead of' if s >= 0 else 'behind'} the point where lift acts, so the model is {'stable' if s > 0.02 else 'close to neutral' if s > -.02 else 'unstable and needs a computer to fly it'}.", "muted"))
    #     self.notes(P, r["notes"])
    #     if r["kind"] in ("powered", "gliding"):
    #         P.add(button("Mark paths it cannot fly on the Test Range", self.run_envelope, "Calculates level flight, climb and turns at six speeds up to Mach 0.7"))
    #         if env and env["key"] != tunnel.envelope_key(self.m):
    #             P.add(label("The marks on the Test Range are out of date.", "warn"))

    # ------------------------------------------------------------ keeping designs side by side
    def echo(self):
        """Edges of the model, the echo of each in dBsm, and all together, for the settings chosen."""
        o = self.opt
        k = (self.shape_key(), o["freq"], o["pol"], o["seen"])
        if self._echo.get("key") != k:
            az = np.arange(-o["seen"], o["seen"] + .1, 1.0)
            b, m = self.m.bare or self.m, self.m
            e, s, whole = tunnel.edge_echoes(replace(b, stacks=m.stacks), o["freq"], o["pol"], az, 0.0, self.p.mats())
            self._echo = dict(key=k, ends=e, level=dbsm(np.maximum(s, 1e-12)), whole=float(dbsm(max(whole, 1e-12))))
        return self._echo

    def keep(self):
        r, _ = self.result("wind", self.wind_key())
        c = r["curve"]
        best = max((l / d for l, d in zip(c["lift"], c["drag"]) if d > 0), default=r["lift"] / max(r["drag"], 1e-9))
        self.p.results.setdefault("wind_kept", []).append(dict(name=r["model"], mach=r["mach"], alpha=r["alpha"], lift=r["lift"], drag=r["drag"], best=best, method=r["method"], echo=self.echo()["whole"], freq=self.opt["freq"]))
        self.win.dirty = True
        self.show_result()

    def show_kept(self, P):
        rows = self.p.results.get("wind_kept")
        if not rows:
            return
        P.head("Kept designs")
        t = Table(["Design", "Mach", "Angle", "Lift", "Drag", "Best lift over drag", "Edge echo"],
                  [[f"{x['name']} ({x['method'].lower()})", f"{x['mach']:.2f}", f"{x['alpha']:g}°", f"{x['lift']:.3f}", f"{x['drag']:.4f}", f"{x['best']:.1f}", f"{x['echo']:.0f} dBsm, {x['freq'] / 1e9:g} GHz"] for x in rows])
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        P.add(t)
        P.add(label("Edge echo: the largest of all sharp edges together, seen from around the nose, without faces and bounces.", "muted"))

        def clear():
            self.p.results.pop("wind_kept", None)
            self.show_result()
        P.add(row(button("Clear", clear), stretch=True))

    def export(self):
        f, _ = QFileDialog.getSaveFileName(self, "Export", documents(f"{self.m.name} airflow.csv"), "Tables (*.csv)")
        if not f:
            return
        r, _ = self.result("wind", self.wind_key())
        rows = ["quantity,value", *(f"{k},{r[k]}" for k in ("model", "method", "mach", "height", "alpha", "beta", "area", "span", "chord", "re", "lift", "drag", "side", "pitch", "roll", "yaw"))]
        rows += ["", "alpha_deg,lift,drag,pitch", *(",".join(f"{v:.6g}" for v in x) for x in zip(*(r["curve"][k] for k in ("alpha", "lift", "drag", "pitch"))))]
        with open(f, "w", encoding="utf-8") as h:
            h.write("\n".join(rows) + "\n")
        self.win.message(f"Saved {f}")

    def colour_model(self, r, kind):
        """The model coloured by pressure, by the lift on each part, or by the forward force and drag on each part."""
        base = self.speed_runs().get(self.opt["diff"]) if self.opt["diff"] is not None else None
        if base is not None and len(base["cp"]) == len(r["cp"]) and kind == "pressure":
            val = np.asarray(r["cp"], float) - np.asarray(base["cp"], float)
            words = (f"less than at Mach {self.opt['diff']:g}", f"more than at Mach {self.opt['diff']:g}")
        elif kind == "pressure":
            val, words = np.asarray(r["cp"], float), ("suction", "pressure")
        else:
            lift, drag = airview.surface_loads(r["V"], r["F"], r["cp"], r["alpha"], r["beta"])
            val, words = (lift, ("pushes down", "lifts")) if kind == "lift" else (-drag, ("holds back", "pulls forward"))
        lo, hi = (float(np.quantile(val, q)) for q in (.05, .98))
        lo, hi = float(np.clip(lo, -3, -.02)), float(np.clip(hi, .02, 3))
        t = np.where(val < 0, -val / lo, val / hi)
        V, F, own = r["V"], r["F"], self.m
        fo = r.get("face_of")
        mine = ((r["draw_V"], r["draw_F"]) if "draw_F" in r else (own.V, own.F)) if fo is not None else None
        if mine is not None and len(mine[1]) == len(fo):       # the model as imported, each face coloured from its nearest panel
            fo = np.asarray(fo, np.int64)
            t, (V, F) = np.where(fo >= 0, t[np.maximum(fo, 0)], 0.0), mine
        self.view.mesh("w_model", V, F, rgb=two_sided(np.clip(t, -1, 1)))
        self.scale.set(list(POLES[theme.name()]), [f"{lo:.2g} or lower, {words[0]}", "0", f"{words[1]}, {hi:.2g} or higher"])

    def airflow(self, r):
        """The detailed run's airflow file (flow.load_npz), kept while it is shown, or None."""
        path = r.get("volume_file") if r else None
        if not path or not Path(path).exists():
            return None
        if getattr(self, "_air", (None,))[0] != path:
            self._air = (path, flow.load_npz(path))
        return self._air[1]

    def export_volume(self):
        r, _ = self.result("wind", self.wind_key())
        src = Path(r.get("volume_file") or "")
        if not r.get("volume_file") or not src.exists():
            self.win.message("Airflow data are kept for detailed runs only, until the program's folder is cleared. Run the detailed method first")
            return
        f, _ = QFileDialog.getSaveFileName(self, "Export airflow data", documents(f"{self.m.name} airflow.npz"), "NumPy data (*.npz)")
        if not f:
            return
        shutil.copyfile(src, f)
        self.win.message(f"Saved {f}")

    # ------------------------------------------------------------ 3D
    def draw(self):
        v, o = self.view, self.opt
        v.remove("w_")
        self._flow_paths, self._lift_path = [], None
        r, fresh = self.result("wind", self.wind_key())     # an older run stays drawn, marked out of date: never a blank
        m = self.m
        if r and not fresh and r.get("model") != m.name:    # ... but only one of this model
            r = None
        size = m.size() or 1.0
        if r:
            self.colour_model(r, o["colour"])
            shock_words = (" Grey sheets: shock waves." if self.airflow(r) is not None else " Dots: shock waves.") if o["shocks"] and len(r["shocks"]) else ""
            what = {"pressure": "pressure coefficient", "lift": "lift on each part, per area", "drag": "forward force and drag on each part, per area"}
            self.key_text.setText(("" if fresh else "Out of date: the last run, for other settings. Calculate again for these. ")
                                  + f"Colour: {what[o['colour']]}." + shock_words
                                  + (" Lines across the air: Mach number, middle plane." if o["contours"] and self.airflow(r) is not None else ""))
            if o["lines"] and len(r["lines"]["points"]):
                self._mist = MIST * float(np.ptp(r["V"], axis=0).max())
                self._streams = (np.asarray(r["lines"]["points"], float), self._mist * taper(line_fraction(r["lines"])))
                v.cloud("w_air", self._streams[0], self._streams[1], min(.07 * self.air_k(), 1.0))
                self.prepare_animation(r["lines"])
            air = self.airflow(r)
            if o["shocks"] and air is not None:
                S = airview.shock_surfaces(air)
                if len(S[1]):
                    v.mesh("w_shock", *S, "weak", opacity=.35, light=False)
            elif o["shocks"] and len(r["shocks"]):
                v.points("w_shock", r["shocks"], "weak", 2, False)
            if o["vortices"] and air is not None:
                Vx, Fx = airview.vortices(air, size)
                if len(Fx):
                    v.mesh("w_vortex", Vx, Fx, "s3", opacity=.45, light=True)
            if o["contours"] and air is not None:
                C, segs, _ = airview.contours(air)
                if len(segs):
                    v.lines("w_contour", C, segs, "accent", 1.0, .8)
            if o["arrows"]:
                F = np.asarray(r["force"])
                at = np.asarray(r["centre"], float)
                big = max(np.linalg.norm(F), 1e-9)
                self.arrow("w_force", at, F / big * .45 * size, "s3", f"Air {self.force(big * r['q'] * r['area'])}")
                cl = float(r["lift"])                      # along the lift direction of the wind axes, not body z
                if abs(cl) > 1e-9:
                    d = W.wind_axes(r["alpha"], r["beta"])[2] * np.sign(cl) * .3 * size * min(1.0, abs(cl) / big)
                    self.arrow("w_lift", at, d, "accent", f"Lift {self.force(abs(cl) * r['q'] * r['area'])}")
                    self._lift_path = at.copy(), (at + d).copy()
        else:
            v.mesh("w_model", m.V, m.F)
            self.scale.set([theme.c("mesh"), theme.c("mesh")], [])
        if o["arrows"]:
            cg = flight.settings(m)["cg"]
            cg = cg if cg is not None else self.volume_cg()
            if cg is not None:
                cg = np.asarray(cg, float)
                lo, hi = m.V.min(0), m.V.max(0)
                top = np.array([cg[0], cg[1], hi[2] + .18 * size])          # the label above the model, a line down to the centre
                v.points("w_cg", cg[None], "accent", 12)
                v.lines("w_cg_drop", np.array([top, [cg[0], cg[1], lo[2] - .05 * size]]), np.array([[0, 1]]), "accent", 1.5, .9, front="near")
                y0, y1, z0, z1 = lo[1] - .05 * size, hi[1] + .05 * size, lo[2] - .05 * size, hi[2] + .05 * size
                v.mesh("w_cg_plane", np.array([[cg[0], y0, z0], [cg[0], y1, z0], [cg[0], y1, z1], [cg[0], y0, z1]]), np.array([[0, 1, 2], [0, 2, 3]]),
                       "accent", opacity=.12, light=False)                 # the station of the centre of gravity, across the span
                v.label("w_cg_text", top, "Centre of gravity")
        if not r:
            self.key_text.setText("No airflow for these settings yet.")
        self.scale.setVisible(r is not None)
        if o["edges"]:
            e = self.echo()
            k = np.digitize(e["level"], BINS)
            for i, w in enumerate(WIDTH):
                on = k == i
                if on.any():
                    v.lines(f"w_edge{i}", e["ends"][on].reshape(-1, 3), np.arange(2 * on.sum()).reshape(-1, 2), "muted" if i == 0 else "detected", w, 1, front="near")
            self.key_text.setText(self.key_text.text() + f" Edges: radar echo at {o['freq'] / 1e9:g} GHz. Grey and thin: under {BINS[0]:.0f} dBsm. Green, thicker at {BINS[0]:.0f}, {BINS[1]:.0f} and {BINS[2]:.0f} dBsm. All together {e['whole']:.0f} dBsm.")
        if self.framed != m.id:
            self.framed = m.id
            v.look((m.V.min(0) + m.V.max(0)) / 2, 2.2 * size, 35, 25)
        self.sync_animation()
        v.redraw()

    # PARKED: control surfaces stay static, so hinges and turned surfaces are not drawn; kept for reimplementation.
    # def draw_surfaces(self, m):
    #     """The hinges of marked control surfaces, and those in use at their angle, with the angle beside them."""
    #     v = self.view
    #     ks = surfaces.marked(m)
    #     for i, k, ps in ks:
    #         for j, p in enumerate(ps):
    #             v.lines(f"w_hinge{i}_{j}", p.line(), [[0, 1]], "s4", 4, front=True)
    #             if k["angle"]:
    #                 v.label(f"w_hinge{i}_{j}_t", p.line().mean(0), f"{k['name']} {surfaces.angle_of(k, p):+g}°", "text", 12)
    #     if surfaces.turned(m):
    #         try:
    #             x = surfaces.moved(m)
    #         except ValueError as e:
    #             self.win.message(str(e), "warn")
    #             return
    #         on = np.isin(x.tags[:, 1], [i for i, k, _ in ks if k["angle"]])
    #         v.mesh("w_turned", x.V, x.F[on], "s4", opacity=.75, over=True)

    # PARKED: thrust arrows and the typed centre of gravity, drawn in draw() when o["arrows"]; engine thrust is out of scope.
    # if o["arrows"]:
    #     s = flight.settings(m)
    #     if s["cg"] is not None:
    #         v.points("w_cg", np.array([s["cg"]], float), "accent", 12)
    #         v.label("w_cg_text", s["cg"], "Centre of gravity")
    #     if o["flight"] != "gliding":
    #         try:
    #             j = thrust.balance(m, o["height"], o["mach"] if o["flight"] == "powered" else 0.0, o["warmer"])
    #         except ValueError:
    #             j = dict(rows=[])
    #         top = max((x["thrust"] for x in j["rows"]), default=0) or 1
    #         for i, x in enumerate(j["rows"]):
    #             self.arrow(f"w_jet{i}", x["at"], x["dir"] * .3 * size * x["thrust"] / top, "s2", f"Thrust {self.force(x['thrust'])}")

    def arrow(self, name, at, d, color, text):
        at, d = np.asarray(at, float), np.asarray(d, float)
        n = np.linalg.norm(d)
        if n <= 0:
            return
        u = d / n
        s = np.cross(u, [0, 1, 0] if abs(u[1]) < .8 else [0, 0, 1])
        s /= np.linalg.norm(s)
        P = np.array([at, at + d, at + d - .15 * n * u + .06 * n * s, at + d - .15 * n * u - .06 * n * s])
        self.view.lines(name, P, np.array([[0, 1], [1, 2], [1, 3]]), color, 3, 1, front=True)
        self.view.label(name + "_text", at + d, text, color)

    # ------------------------------------------------------------ wing sections
    def section_controls(self, P):
        o = self.opt
        P.head("Wing section")
        P.field("From", Choice([("Cut through the model", "cut"), ("Standard NACA section", "naca"), ("File", "file")], o["source"], self.put("source")))
        if o["source"] == "cut":
            P.field("Place along the span", Number(o["at"], "% from the middle to the left tip", 100, 0, 99, 0, 5, self.put("at", False)))
        elif o["source"] == "naca":
            P.field("Number", self.text(o["code"], self.put("code")))
        else:
            P.add(button("Open section file…", self.open_section, "Two columns of x and y, as published by section libraries"))
            P.add(label("No file opened yet." if self.outline is None else f"{len(self.outline)} points read.", "muted"))
        if o["source"] != "cut":
            P.field("Chord", Number(o["chord"], "m", 1, .001, 100, 3, .1, self.put("chord")))
        P.head("Air")
        P.field("Speed", Number(o["smach"], "Mach", 1, .01, .65, 3, .05, self.put("smach", False)))
        P.field("Height", Number(o["height"], "m", 1, -400, 30000, 0, 500, self.put("height", False)))
        P.head("Edge echo")
        P.field("Frequency", Number(o["freq"], "GHz", 1e-9, .03, 300, 3, 1, self.put("freq", False)))
        P.field("Polarization", Choice([("Vertical", "V"), ("Horizontal", "H")], o["pol"], self.put("pol", False)))
        P.add(label("Sections cover lift, drag, moment and stall up to Mach 0.65, without shock waves.", "muted"))

    def open_section(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open a wing section", documents(), "Sections (*.dat *.txt *.csv);;All files (*)")
        if f:
            try:
                self.outline = section.read(f)
            except (ValueError, OSError) as e:
                self.win.message(str(e), "error")
            self.build()

    def get_section(self):
        """(outline, chord, name) as chosen."""
        o = self.opt
        if o["source"] == "naca":
            return section.naca(o["code"]), o["chord"], f"NACA {o['code']}"
        if o["source"] == "file":
            if self.outline is None:
                raise ValueError("Open a section file first")
            return self.outline, o["chord"], "Section from a file"
        if self.m is None:
            raise ValueError("Make or import a shape in the Model tab first")
        V, F = tunnel.outside(self.m)
        y = (V[:, 1].min() + V[:, 1].max()) / 2
        P, c, n = section.cut(V, F, y + (o["at"] + 1e-4) * np.ptp(V[:, 1]) / 2)
        return P, c, f"{self.m.name} at {100 * o['at']:.0f}% of the half span"

    def section_key(self):
        o = self.opt
        return json.dumps([self.shape_key() if o["source"] == "cut" and self.m else None, None if self.outline is None or o["source"] != "file" else float(np.abs(self.outline).sum())]
                          + [o[k] for k in ("source", "at", "code", "chord", "smach", "height", "freq", "pol")])

    def run_section(self):
        o = dict(self.opt)
        try:
            P, c, name = self.get_section()
        except ValueError as e:
            self.win.message(str(e), "error")
            return
        re = max(W.reynolds(W.atmosphere(o["height"]), o["smach"], c), 2e4)

        def fn(prog, stop):
            d = section.polar(P, re, o["smach"], -6, 20, 1)
            prog(.3)
            s = tunnel.nose_study(P, c, o["freq"], o["pol"], re, o["smach"], progress=lambda x: prog(.3 + .7 * x), stop=stop)
            return dict(polar=d, study=s, outline=P, chord=c, name=name, re=re, mach=o["smach"])
        self.win.start(fn, self.store("wind_section", self.section_key(), "Wing section finished"), "Calculating the wing section")

    def show_section(self, P):
        try:
            Q, c, name = self.get_section()
        except ValueError as e:
            P.add(label(str(e) + ".", "warn"))
            return
        n = int(np.argmin(Q[:, 0]))
        g = XYPlot(200)
        x = np.linspace(0, 1, 200)
        g.set(x, [("Upper side", np.interp(x, Q[n:, 0], Q[n:, 1]), "s1", False), ("Lower side", np.interp(x, Q[:n + 1, 0][::-1], Q[:n + 1, 1][::-1]), "s2", False)], "Share of the chord", name, -.25, .25)
        P.add(g)
        r, fresh = self.result("wind_section", self.section_key())
        if r is None:
            P.add(label("Press Calculate for lift, drag and stall.", "muted"))
            return
        if not fresh:
            P.add(label("Out of date: the section or the settings have changed. Press Calculate again.", "warn"))
        d, s = r["polar"], r["study"]
        st = d["stall"]
        self.cards(P, [("Stall", f"{st[0]:.0f}°" if st else "past 20°", f"lift coefficient {st[1]:.2f}" if st else ""), ("Best lift over drag", f"{d['best'][1]:.0f}", f"at {d['best'][0]:.0f}°"), ("Least drag", f"{float(np.min(d['cd'])):.4f}", "coefficient")])
        a = np.asarray(d["alpha"])
        for k, t in (("cl", "Lift coefficient"), ("cd", "Drag coefficient"), ("cm", "Nose-up moment coefficient")):
            g = XYPlot(190)
            g.set(a, [(t, np.asarray(d[k]), "s1", False)], "Angle of attack, degrees", t)
            P.add(g)
        P.add(label(f"{r['name']}, Mach {r['mach']:.3g}, Reynolds number {r['re']:.3g}, chord {r['chord']:.4g} m. The curves past the stall are rough.", "muted"))
        self.notes(P, d["notes"])
        P.head("Radius of the leading edge: lift against echo")
        rad = 1e3 * np.asarray(s["radius"]) * s["chord"]
        g = XYPlot(200)
        g.set(rad, [("Highest lift coefficient", np.asarray(s["top"]), "s1", False)], "Radius of the leading edge, mm", "Highest lift")
        P.add(g)
        g = XYPlot(200)
        g.set(rad, [("Echo per metre of edge", 10 * np.log10(np.maximum(s["echo"], 1e-9)), "s2", False)], "Radius of the leading edge, mm", "dBsm for 1 m, seen square-on")
        P.add(g)
        P.add(label(f"This section has a radius of {1e3 * s['now'] * s['chord']:.3g} mm. The echo is the larger of a sharp edge's and a round one's, so it is least certain where the radius is near a sixth of the wavelength ({1e3 * 3e8 / s['freq'] / 6.28:.2g} mm).", "muted"))
