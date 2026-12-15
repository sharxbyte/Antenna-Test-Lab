"""Radar Profile tab: how well the layers work, and why."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QHeaderView, QSlider, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from .. import report
from ..parts import left_note
from ..const import C0, DEFAULT_RADAR_HZ
from ..project import Item, preset, presets
from ..rcs import dbsm
from .plots import Scale
from .radar_tab import POLS
from .studies import Studies
from . import keys
from .view3d import View3D
from .widgets import AnglePlot, Choice, Number, Panel, button, check, documents, label, remember, row

TYPE, BY_HAND = "type:", "by hand"          # "Seen by": a published type by name, or a radar typed in; a number is one on the range


class Table(QTableWidget):
    def __init__(self, head, rows, wide=0):
        super().__init__(len(rows), len(head))
        self.setHorizontalHeaderLabels(head)
        self.verticalHeader().hide()
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for i, r in enumerate(rows):
            for j, x in enumerate(r):
                w = QTableWidgetItem(x)
                if j > wide:
                    w.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.setItem(i, j, w)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(wide, QHeaderView.ResizeMode.Stretch)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(38 + 30 * max(1, len(rows)))
        for i in range(len(rows)):
            self.setRowHeight(i, 30)


class ReportTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.opt = dict(model=None, seen=None, sector="All round", elevation=0.0, round=False, seen_freq=DEFAULT_RADAR_HZ, seen_pol="V",
                        **Studies.OPT)
        self.studies, self.paint, self.seen_model = Studies(self), None, None
        self.top = QWidget(objectName="panel")
        self.tl = QVBoxLayout(self.top)
        self.tl.setContentsMargins(14, 8, 14, 8)
        self.panel = Panel()
        self.view = View3D()
        self.side = QWidget(objectName="panel")
        self.side_title, self.side_old, self.side_scale = label("", "head", wrap=False), label("", "warn", wrap=False), Scale()
        sv = QVBoxLayout(self.side)
        sv.setContentsMargins(8, 6, 8, 6)
        sv.addWidget(row(button("Close", self.close_side), self.side_title, self.side_old, stretch=True))
        self.see = QSlider(Qt.Orientation.Horizontal)
        self.see.setRange(0, 95)
        self.see.setMinimumWidth(90)
        self.see.setToolTip("How see-through the echo surface is")
        self.see.valueChanged.connect(self.set_see)
        self.full = button("Fill", self.flip_full, "Use the whole tab for this graph")
        looks = (("Front", (0, 0)), ("Back", (180, 0)), ("Left", (90, 0)), ("Right", (-90, 0)), ("Top", (-90, 89)), ("Bottom", (-90, -89)))
        self.pattern_b = check("3D pattern", True, self.set_pattern,
                               "On: the echo in every direction as a surface round the model. Off: only its cut across your line of sight, "
                               "as a line round the model, redrawn as the view turns")
        self.tools = row(*(button(n, lambda a=a: self.look_from(*a), f"Look from the {n.lower()}: the cut of the pattern is the classic polar plot")
                           for n, a in looks),
                         self.pattern_b, label("See-through", wrap=False), self.see, self.full, stretch=True)
        sv.addWidget(self.tools)
        sv.addWidget(self.view, 1)
        sv.addWidget(keys.Hints(lambda: keys.hint("Read an echo: point at the pattern or a face")))
        self.view.setToolTip("Hover over the pattern to read it. dBsm: the echo compared with a 1 m² flat plate facing the radar; "
                             "every 10 dB is ten times stronger. A radar sees a target 16 times stronger at twice the range")
        self.cut_timer = QTimer(self, singleShot=True, interval=120)
        self.cut_timer.timeout.connect(lambda: (self.studies.draw_cut(), self.view.redraw()))
        self.view.moved.connect(lambda: None if self.studies.o["pattern3d"] else self.cut_timer.start())
        self.view.hovered.connect(lambda at: (self.studies.point(at), self.view.redraw()) if self.paint == "all" else None)
        sv.addWidget(self.side_scale)
        self.side.setMinimumWidth(380)
        self.side.hide()
        sp = self.split = QSplitter()
        sp.addWidget(self.panel)
        sp.addWidget(self.side)
        sp.setStretchFactor(0, 3)
        sp.setStretchFactor(1, 2)
        remember(sp, win.settings, "report")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.top)
        lay.addWidget(sp, 1)

    @property
    def p(self):
        return self.win.p

    def get_state(self):
        return dict(self.opt, scroll=self.panel.verticalScrollBar().value())

    def set_state(self, s):
        self.opt.update({k: s[k] for k in self.opt if k in s})
        self.paint = None

    def escape(self):
        pass

    def show_tools(self, on, big):
        self.tools.setVisible(on)
        self.see.blockSignals(True)
        self.see.setValue(int(self.opt["see"]))
        self.see.blockSignals(False)
        self.pattern_b.blockSignals(True)
        self.pattern_b.setChecked(bool(self.opt["pattern3d"]))
        self.pattern_b.blockSignals(False)
        self.full.setText("Show all" if big else "Fill")

    def set_pattern(self, on):
        self.opt["pattern3d"] = bool(on)
        QTimer.singleShot(0, self.studies.paint)

    def set_see(self, v):
        self.opt["see"] = v
        a = self.view.actors.get("p_echo")
        if a:
            a.GetProperty().SetOpacity(1 - v / 100)
            self.view.redraw()

    def flip_full(self):
        self.opt["fill"] = None if self.opt["fill"] == "3d" else "3d"
        QTimer.singleShot(0, self.studies.paint)

    def look_from(self, az, el):
        self.view.look(self.view.focus(), self.view.distance(), az, el)

    def close_side(self):
        self.paint = None
        if self.opt["fill"] == "3d":
            self.opt["fill"] = None
        self.panel.show()
        self.side.hide()

    def later(self):
        QTimer.singleShot(0, self.show_result)        # the control that asked for it is still running

    home = frame = delete = escape

    def refresh(self):
        p = self.p
        if p.model(self.opt["model"]) is None:
            self.opt["model"] = p.models[0].id if p.models else None
        em = p.emitters()
        if self.seen() is None:
            self.opt["seen"] = em[0].id if em else BY_HAND
        while self.tl.count():
            self.tl.takeAt(0).widget().deleteLater()

        def put(k):
            def f(v):
                self.opt[k] = v
                if k == "model":                       # what is left out of the radar belongs to the model
                    QTimer.singleShot(0, self.refresh)
                else:
                    self.show_result()
            return f

        def pick(v):
            self.opt["seen"] = v
            QTimer.singleShot(0, self.refresh)         # the frequency and polarization boxes come and go with "Set by hand"
        types = sorted(presets(), key=lambda q: q["kind"] != "radar")
        seen = ([(f"{e.name}, on the range ({self.band(e.freq, e.kind == 'sonar')})", e.id) for e in em]
                + [(f"{q['kind'].capitalize()}: {q['name']}, {self.band((q['f_min'] + q['f_max']) / 2, q['kind'] == 'sonar')}", TYPE + q["name"])
                   for q in types] + [("Radar set by hand", BY_HAND)])
        hand = []
        if self.opt["seen"] == BY_HAND:
            hand = [Number(self.opt["seen_freq"], "GHz", 1e-9, .001, 1000, 4, fn=put("seen_freq")), Choice(POLS, self.opt["seen_pol"], put("seen_pol"))]
        self.go = button("Calculate", self.run, primary=True)
        self.go.setEnabled(bool(p.models))
        w = row(label("Model", wrap=False), Choice([(m.name, m.id) for m in p.models] or [("No model yet", None)], self.opt["model"], put("model")),
                label("Seen by", wrap=False), Choice(seen, self.opt["seen"], pick), *hand,
                label("From", wrap=False), Choice(list(report.SECTORS), self.opt["sector"], put("sector")),
                label("Elevation", wrap=False), Number(self.opt["elevation"], "°", 1, -89, 89, 1, fn=put("elevation")), self.go, stretch=True)
        for c in w.findChildren(Choice):
            c.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToContents)
        self.tl.addWidget(w)
        note = left_note(p.model(self.opt["model"]), "radar")
        self.tl.addWidget(row(label("Calculation", wrap=False), *self.win.calc_checks("edges", "bounces", "gpu"),
                              *([label(note, "muted", wrap=False)] if note else []), stretch=True))
        self.show_result()

    def seen(self):
        """The radar or sonar the model is seen by: one on the range, a published type, or one set by hand. None if it is gone."""
        s = self.opt["seen"]
        if s == BY_HAND:
            return Item(-1, "Radar set by hand", "radar", freq=self.opt["seen_freq"], pol=self.opt["seen_pol"])
        if isinstance(s, str) and s.startswith(TYPE):
            q = preset(s[len(TYPE):])
            return q and Item(-1, q["name"], q["kind"], preset=q["name"], freq=(q["f_min"] + q["f_max"]) / 2, pol=q["pol"] or "V")
        return self.p.item(s)

    def follow(self, r):
        """Set this tab to what a 3D RCS pattern (pattern.py) was worked out for, so that it shows here too."""
        o, kind = self.opt, "sonar" if r["sonar"] else "radar"
        o["model"], o["view"] = r["model_id"], "all"
        same = lambda f, k, pol: k == kind and np.isclose(f, r["freq"], rtol=1e-8, atol=0) and (r["sonar"] or (pol or "V") == r["pol"])
        e = self.seen()
        if not (e and same(e.freq, e.kind, e.pol)):
            o["seen"] = next((i.id for i in self.p.emitters() if same(i.freq, i.kind, i.pol)), None)
            if o["seen"] is None:
                o["seen"] = next((TYPE + q["name"] for q in presets() if same((q["f_min"] + q["f_max"]) / 2, q["kind"], q["pol"])), BY_HAND)
            if o["seen"] == BY_HAND and not r["sonar"]:
                o["seen_freq"], o["seen_pol"] = float(r["freq"]), r["pol"]
        self.paint = "all"

    @staticmethod
    def band(f, sonar):
        return f"{f / 1e3:.4g} kHz" if sonar else f"{f / 1e9:.4g} GHz"

    def key(self):
        o = self.opt
        return f"{self.p.fingerprint()}|{o['model']}|{self.seen_key()}|{o['sector']}|{o['elevation']}"

    def seen_key(self):
        o = self.opt
        return f"{o['seen']} {o['seen_freq']:g} {o['seen_pol']}" if o["seen"] == BY_HAND else str(o["seen"])

    def density(self):
        """W/m2 arriving at the model from the chosen radar, or None when its power is not known."""
        e = self.p.item(self.opt["seen"])              # only one on the range has a power and a distance
        obj = next((i for i in self.p.items if i.kind == "object" and i.model == self.opt["model"]), None)
        if e and e.kind == "radar" and e.sens["mode"] == "power" and obj:
            r = max(np.linalg.norm(np.subtract(e.pos, obj.pos)), 1.0)
            return e.sens["power_w"] * 10 ** (e.sens["gain_db"] / 10) / (4 * np.pi * r ** 2)
        return None

    def run(self):
        q, o, key = self.p.snapshot(), dict(self.opt), self.key()
        e = self.seen()
        dens = self.density()

        def fn(prog, stop):
            return report.make(q, o["model"], e.freq if e else DEFAULT_RADAR_HZ, bool(e) and e.kind == "sonar", e.pol if e else "V",
                               o["sector"], o["elevation"], dens, prog, stop)

        def done(r):
            self.p.results["report"] = dict(key=key, data=r)
            self.win.dirty = True
            self.show_result()
            self.win.message("Report finished")
        self.win.start(fn, done, "Calculating the report")

    def show_result(self):
        P, at = self.panel, self.panel.verticalScrollBar().value()
        P.reset()
        self.panel.show()
        res = self.p.results.get("report")
        if self.p.model(self.opt["model"]) is None:
            P.add(label("Make or import a shape in the Model tab first.", "muted"))
            self.side.hide()
            return
        if res:
            self.show_report(P, res)
        else:
            P.add(label("Press Calculate to see how the model looks to the chosen sensor, and what each layer does.", "muted"))
        self.studies.build(P)
        self.studies.measured(P, res["data"] if res else None)
        if res:
            P.add(row(button("Export page…", lambda: self.export("html")), button("Export CSV…", lambda: self.export("csv")), stretch=True))
        self.studies.paint()
        QTimer.singleShot(0, lambda: P.verticalScrollBar().setValue(at))      # stay where the reader was

    def show_report(self, P, res):
        r, sonar = res["data"], res["data"]["sonar"]
        unit = "dB" if sonar else "dBsm"
        lv = (lambda x: dbsm(np.asarray(x) / (4 * np.pi))) if sonar else (lambda x: dbsm(np.asarray(x)))
        if res["key"] != self.key():
            P.add(label("Out of date: the design or the choices above have changed. Press Calculate again.", "warn"))
        what = "target strength" if sonar else "RCS"
        P.add(label(f"{r['model']}, {self.band(r['freq'], sonar)}, {r['sector'].lower()}, elevation {r['elevation']:g}°", "muted"))
        less = 100 * (1 - r["mean"] / r["bare_mean"]) if r["bare_mean"] else 0
        cards = [("Average " + what, f"{float(lv(r['mean'])):+.1f} {unit}", "" if sonar else f"{r['mean']:.3g} m²"),
                 ("Largest " + what, f"{float(lv(r['peak'])):+.1f} {unit}", "" if sonar else f"{r['peak']:.3g} m²"),
                 ("Without layers", f"{float(lv(r['bare_mean'])):+.1f} {unit}", "" if sonar else f"{r['bare_mean']:.3g} m²"),
                 ("Total mitigation", f"{r['total_db']:.1f} dB", f"{less:.1f}% less echo" if less >= 0 else f"{-less:.1f}% more echo")]
        cs = []
        for a, b, c in cards:
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 4, 24, 4)
            v.setSpacing(0)
            for t, k in ((a, "muted"), (b, "big"), (c or " ", "muted")):
                v.addWidget(label(t, k, wrap=False))
            cs.append(w)
        P.add(row(*cs, stretch=True))
        head = ("Target strength" if sonar else "RCS") + " against angle"
        tog = button("Round" if not self.opt["round"] else "Graph", None, "Switch between a graph and a round plot")
        hold = self.p.results.get("compare")
        keep = button("Keep for comparison", self.keep, "Show this design beside later ones")
        P.add(row(label(head, "head", wrap=False), tog, keep, *([button("Stop comparing", self.drop)] if hold else []), stretch=True))
        plot = AnglePlot()
        ser = [("Without layers", lv(r["bare"]), "muted", True), ("With layers", lv(r["sigma"]), "accent", False)]
        if hold and hold["sonar"] == sonar and len(hold["az"]) == len(r["az"]) and hold["sector"] == r["sector"]:
            ser.append((f"Kept: {hold['model']} (average {float(lv(hold['mean'])):+.1f} {unit})", lv(hold["sigma"]), "weak", False))
        full = r["sector"] == "All round"
        tog.setEnabled(full)
        plot.round = self.opt["round"] and full
        plot.set(r["az"], ser, unit)

        def flip():
            self.opt["round"] = not self.opt["round"]
            plot.set_round(self.opt["round"])
            tog.setText("Graph" if self.opt["round"] else "Round")
        tog.clicked.connect(flip)
        plot.setFixedHeight(340)
        P.add(plot)

        P.head("Where the mitigation comes from")
        if r["rows"]:
            rows = []
            for x in r["rows"]:
                mp = x["material_percent"]
                rows.append([(f"{x['layer']}. " if x["layer"] else "") + x["name"] + (f"  ({x['stack']})" if len({y['stack'] for y in r['rows']}) > 1 else ""),
                             f"{x['db']:+.1f} dB" + (f" ± {x['error']:.1f}" if x["error"] else ""),
                             "" if x["percent"] is None else f"{x['percent']:.0f}%",
                             f"{x['material_db']:+.1f} dB" + ("" if mp is None else f" ({mp:.0f}%)"),
                             f"{x['geometry_db']:+.1f} dB" + ("" if mp is None else f" ({100 - round(mp)}%)"),
                             "" if x["removed_db"] is None else f"{x['removed_db']:+.1f} dB"])
            P.add(Table(["Layer", "Share", "Of total", "From material", "From geometry", "If removed"], rows))
            P.add(label("Shares add up to the total. The “if removed” figures do not, because layers affect each other. "
                        "A negative share makes the echo stronger.", "muted"))
        else:
            P.add(label("This model has no layers, so there is nothing to share out.", "muted"))
        if r["reshape_db"] is not None:
            P.add(label(f"Body shape: reshaping changed the bare-metal echo by {-r['reshape_db']:+.1f} dB. This is separate from the layers."))
        if r["heat"]:
            P.head("Absorbed power and heating")
            rows = [[f"{x['stack']}: {x['name']}", f"{100 * x['absorbed']:.1f}%", f"{x['rise']:.3g} K" if "rise" in x else "",
                     *((f"{x['infrared'][k]:+.3g} W/m²" if "infrared" in x else "Emissivity missing") if "rise" in x else "" for k in report.BANDS)]
                    for x in r["heat"]]
            P.add(Table(["Layer", "Absorbed, straight on", "Steady warming", *("Extra infrared, " + k for k in report.BANDS)], rows))
            P.add(label((f"The radar delivers {r['density']:.3g} W/m² at the object." if r["density"] else "Warming is for 1 W/m² arriving, because the radar's power is not known.")
                        + " It assumes 10 W/m²K of cooling, and relief is taken as level.", "muted"))
            self.studies.heat(P, r)
        if r.get("fast"):
            P.head("Fast flight")
            P.add(Table(["Layers", "Height", "Speeds it lasts at"], [[x["stack"], f"{x['height']:.0f} m", x["verdict"]] for x in r["fast"]]))
            each = [[x["stack"], f"{x['height']:.0f} m", g["glue"], g["verdict"]] for x in r["fast"] for g in x.get("glues") or []]
            if each:
                P.add(Table(["Layers", "Height", "Held by", "Speeds it lasts at"], each))
            more = dict.fromkeys([f for x in r["fast"] for f in x["failures"]] + [f"{x['stack']}: missing values: {x['missing']}" for x in r["fast"] if x["missing"]]
                                 + [f"{x['stack']}: {n}" for x in r["fast"] for n in x["notes"]])
            P.add(label("\n".join("• " + x + "." for x in more), "muted"))
        P.head("Methods, warnings and assumptions")
        ps = preset(self.seen().preset) if self.seen() else None
        notes = r["methods"] + r["warnings"] + ([f"Sensor type: {ps['confidence']}"] if ps else [])
        P.add(label("\n".join("• " + x for x in notes), "muted"))

    def keep(self):
        r = self.p.results["report"]["data"]
        self.p.results["compare"] = dict(r)
        self.win.dirty = True
        self.show_result()

    def drop(self):
        self.p.results.pop("compare", None)
        self.show_result()

    def export(self, kind):
        r = self.p.results["report"]["data"]
        f, _ = QFileDialog.getSaveFileName(self, "Export report", documents(f"{r['model']} report.{kind}"), f"{kind.upper()} (*.{kind})")
        if f:
            try:
                (report.to_html if kind == "html" else report.to_csv)(r, f)
                self.win.message("Saved " + f)
            except OSError as e:
                self.win.message(f"The report could not be saved: {e}", "error")


__all__ = ["ReportTab", "C0"]
