"""Wind Load: what a wind up to hurricane force does to the antenna, its boom and its mast."""
from __future__ import annotations

from copy import deepcopy

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QSlider, QTableWidget, QTableWidgetItem

from .. import windload as W
from . import common, plots
from .common import Later, Tab
from .plots import Scale, XYPlot
from .view3d import View3D
from .widgets import Choice, Number, label

STRESS = ["#3a7bd5", "#2fae3a", "#f2d422", "#f28a1c", "#d8261c"]


class WindTab(Tab):
    title = "Wind Load"

    def make_middle(self):
        self.view = View3D()
        return self.view

    def __init__(self, app):
        super().__init__(app)
        self.out, self.fit, self.grow = None, True, 1.0
        self.later = Later(self, self.solve, 120)
        self.info, self.warn = label(""), label("", "warn")
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Part", "Load", "Yields at", "Advised limit", "Tip bends"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setMinimumHeight(230)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.scale, self.plot = Scale(), XYPlot(220)
        self.scale.set(STRESS, ["No load", "Half", "Yields"])
        s = self.side
        s.head("Result")
        s.add(self.info, self.warn)
        s.add(self.table)
        s.add(label("Share of the stress at which the metal yields (bends for good)", "muted"), self.scale)
        s.head("Against wind speed")
        s.add(self.plot)

    def speed(self, v):
        return f"{v / W.MPH:.0f} mph" if self.app.unit == "ft" else f"{v:.0f} m/s ({v / W.MPH:.0f} mph)"

    def refresh(self):
        p, w = self.panel, self.p.wind
        p.reset()
        p.field("Antenna", Choice([(d.name, i) for i, d in enumerate(self.p.designs)], self.p.current, self._choose))
        p.head("Wind")
        p.field("Wind", Choice([("Own speed", None)] + [(n, v) for n, v in W.PRESETS], next((v for _, v in W.PRESETS if abs(v * W.MPH - w.speed) < .01), None), lambda v: v and self._set("speed", v * W.MPH, True)))
        self.now = label("")
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(0, 200)
        s.setValue(int(round(w.speed / W.MPH)))
        s.setToolTip("0 to 200 mph. A category 5 hurricane starts at 157 mph")
        s.valueChanged.connect(lambda v: self._set("speed", v * W.MPH))
        p.field("Steady speed", s)
        p.add(self.now)
        p.field("Gusts", Number(w.gust, "×", 1, 1, 3, 2, .1, lambda v: self._set("gust", v)))
        p.field("Blows towards", Number(w.direction, "°", 1, -360, 360, 0, 15, lambda v: self._set("direction", v)))
        now = next((n for n, a, b in W.WINTER if abs(a - w.ice) < 1e-6 and abs(b - w.snow) < 1e-6), None)
        p.field("Ice and snow", Choice([("Own values", None)] + [(n, n) for n, _, _ in W.WINTER], now, self._winter))
        p.field("Ice all round", Number(w.ice, "mm", 1000, 0, 100, 1, 1, lambda v: self._set("ice", v)))
        p.field("Wet snow over it", Number(w.snow, "mm", 1000, 0, 200, 1, 1, lambda v: self._set("snow", v)))
        p.head("Elements and boom")
        names = list(W.METALS)
        p.field("Metal", Choice(names, w.metal, lambda v: self._set("metal", v)))
        for k, t in (("wall", "Tube thickness"), ("boom_wall", "Boom tube thickness")):
            n = Number(getattr(w, k), "mm", 1000, .05, 50, 3, .1, lambda v, k=k: self._set(k, v))
            n.setToolTip("Of the tube's metal. 0.058 in (1.473 mm) is the usual size for tubes that slide into each other")
            p.field(t, n)
        n = Number(w.safety, "×", 1, 1, 10, 2, .05, lambda v: self._set("safety", v))
        n.setToolTip("How many times the load the tubes must carry before they yield. It sets the advised limit")
        p.field("Safety factor", n)
        p.head("Mast")
        p.field("Free length", self.metres(w.mast, lambda v: self._set("mast", v), 0, 100, "From the last support to the antenna. 0: no mast"))
        if w.mast > 0:
            p.field("Metal", Choice(names, w.mast_metal, lambda v: self._set("mast_metal", v)))
            p.field("Thickness across", Number(w.mast_d, "mm", 1000, 5, 1000, 1, 1, lambda v: self._set("mast_d", v)))
            p.field("Tube thickness", Number(w.mast_wall, "mm", 1000, .3, 100, 2, .5, lambda v: self._set("mast_wall", v)))
        p.head("Picture")
        p.field("Bending drawn", Choice([("As it is", 1.0), ("3 times", 3.0), ("10 times", 10.0)], self.grow, lambda v: (setattr(self, "grow", v), self.draw())))
        self.later.start()

    def _choose(self, i):
        self.p.current, self.fit = i, True
        self.changed()
        self.later.start()

    def _set(self, k, v, rebuild=False):
        setattr(self.p.wind, k, v)
        self.changed()
        self.refresh() if rebuild or k == "mast" else self.later.start()

    def _winter(self, n):
        if n is None:
            return
        _, a, b = next(x for x in W.WINTER if x[0] == n)
        self.p.wind.ice, self.p.wind.snow = a, b
        self.changed()
        self.refresh()

    def solve(self):
        d, s = deepcopy(self.p.design), deepcopy(self.p.wind)
        body, known = deepcopy(self.p.body), self.p.design.values()
        self.now.setText(f"{self.speed(s.speed)}: {W.names(s.speed)}")

        def work(progress, stop):
            q = W.study(d, s)
            v = np.linspace(0, 200, 41) * W.MPH
            B = {}
            for b in q["beams"]:
                y = [W.bend(b, s, x * s.gust)["share"] for x in v]
                keep = B.get(b.name)
                B[b.name] = y if keep is None else np.maximum(keep, y)
                yields, rated = None, None
                W.bend(b, s)
            q2 = W.study(d, s)
            held = []
            if body.features:
                parts, _ = body.solids(known)
                load = np.asarray(q2["force"], float) - np.array([0, 0, q2["weight"]])
                held = W.housing(parts, s, load)
            q2["held"] = held
            return q, v, B, q2
        self.run.start(work, self._done, "Working out the wind load", lambda t: t and self.warn.setText(t))

    def _done(self, out):
        _, v, B, q = out
        self.out, s = q, q["setup"]
        imp = self.app.unit == "ft"
        N = (lambda x: f"{x / 4.448222:.0f} lbf") if imp else (lambda x: f"{x:.0f} N")
        kg = (lambda x: f"{x / W.G / .45359237:.1f} lb") if imp else (lambda x: f"{x / W.G:.1f} kg")
        Nm = (lambda x: f"{x / 1.355818:.0f} lbf ft") if imp else (lambda x: f"{x:.0f} N m")
        t = [f"The wind pushes with {N(q['push'])} on {q['area'] * (10.7639 if imp else 1):.2f} {'ft²' if imp else 'm²'} of tube", f"Weight{' with ice and snow' if s.ice or s.snow else ''}: {kg(q['weight'])}", f"Turning force on the rotator: {Nm(q['torque'])}"]
        bad = []
        for h in q.get("held", []):
            if h["share"] is None:
                t.append(f"CAD part {h['name']}: " + "; ".join(h["notes"]))
                continue
            t.append(f"CAD part {h['name']} ({h['material']}): {h['share']:.0%} of its yield, weighs {kg(h['weight'])}" + (" with ice and snow" if s.ice or s.snow else ""))
            if h["share"] >= 1:
                bad.append(f"CAD part {h['name']} yields in this wind")
        if "mast" in q:
            m = q["mast"]
            t.append(f"Mast: {Nm(m['moment'])} at its foot, {m['share']:.0%} of what it can take, top moves {self.length(m['tip'])}")
            if m["share"] >= 1:
                bad.append("The mast yields in this wind: use a thicker one, or guy it higher up")
        rows = {}
        for b in q["beams"]:
            o = b.out
            k = rows.setdefault(b.name, dict(share=0, at=None, rated=None, tip=0, hum=o["hum_speed"]))
            k["share"], k["tip"] = max(k["share"], o["share"]), max(k["tip"], o["tip"])
            if o["yields_at"] is not None:
                k["at"], k["rated"] = min(k["at"] or 1e9, o["yields_at"]), min(k["rated"] or 1e9, o["rated_at"])
        self.table.setRowCount(len(rows))
        for i, (n, r) in enumerate(rows.items()):
            for j, x in enumerate((n, f"{r['share']:.0%}", self.speed(r["at"]) if r["at"] is not None else "Above 335 mph", self.speed(r["rated"]) if r["rated"] is not None else "-", self.length(r["tip"]))):
                self.table.setItem(i, j, QTableWidgetItem(x))
            if r["share"] >= 1:
                bad.append(f"{n} yields in this wind")
        hum = [f"{n} ({r['hum']:.1f} m/s)" for n, r in rows.items() if .3 < r["hum"] < 7]
        if hum:
            q["notes"].append("A light steady wind may make these hum: " + ", ".join(hum) + ". A rope inside the tube stops it")
        self.info.setText("\n".join(t))
        self.warn.setText("\n".join(bad + q["notes"]))
        top = sorted(B.items(), key=lambda kv: -max(kv[1]))[:4]
        k = 1 if imp else W.MPH
        self.plot.set(v / W.MPH * k, [(n, np.minimum(np.array(y) * 100, 200), f"s{i + 1}", False) for i, (n, y) in enumerate(top)], "Wind, mph" if imp else "Wind, m/s", "% of yield", 0, 150, level=(100, "Yields"))
        self.plot.mark = s.speed / W.MPH * k
        self.draw()

    def draw(self):
        if self.out is None:
            return
        v, q = self.view, self.out
        s = q["setup"]
        v.remove("beam", "rest", "wind", "mast")
        size = 0.0
        B = list(q["beams"]) + ([q["mast"]["beam"]] if "mast" in q else [])
        shift = np.zeros(3)
        if "mast" in q:
            f = q["force"] / max(q["push"], 1e-9)
            shift = f * q["mast"]["tip"] * self.grow
        for i, b in enumerate(B):
            o = b.out
            mast = b.name == "Mast"
            x = o["x"]
            bend = o["bend"] * self.grow if not mast else (x / x[-1])[:, None] ** 2 * shift
            P = b.root + b.way * x[:, None] + bend + (0 if mast else shift)
            P = np.concatenate([[b.root + (0 if mast else shift)], P])
            share = np.full(len(P) - 1, q["mast"]["share"]) * (1 - x / x[-1]) if mast else o["stress"] / b.metal.yields
            n = np.arange(len(P) - 1)
            v.lines(f"beam{i}", P, np.c_[n, n + 1], "mesh", 5 if mast else 4, front="near", rgb=plots._mix(STRESS, np.clip(share, 0, 1)))
            v.lines(f"rest{i}", np.array([b.root, b.root + b.way * o["length"]]), [[0, 1]], "muted", 1, .5)
            size = max(size, float(np.abs(P - q["centre"]).max()))
        if s.speed > 0:
            a = np.radians(s.direction)
            u, w = np.array([np.cos(a), np.sin(a), 0]), np.array([-np.sin(a), np.cos(a), 0])
            g = np.linspace(-1, 1, 5) * size * .9
            P = np.array([q["centre"] - u * size * 1.5 + w * y + np.array([0, 0, z]) for y in g for z in (-size * .25, size * .25)])
            common.arrows(v, "wind", P, np.tile(u * size * .6 * min(1.0, .15 + s.speed / 70), (len(P), 1)), "s1", 2, .8)
        v.corner_text("tl", f"{self.speed(s.speed)}, {W.names(s.speed)}" + (f", gusts to {self.speed(s.speed * s.gust)}" if s.gust > 1 else ""))
        v.corner_text("bl", "Thin lines: at rest" + (f". Bending drawn {self.grow:g} times" if self.grow > 1 else ""))
        if self.fit:
            v.look(q["centre"], size * 4)
            self.fit = False
        v.redraw()
