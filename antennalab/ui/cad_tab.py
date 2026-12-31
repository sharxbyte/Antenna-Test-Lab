"""CAD: sketches with dimensions and rules, the solids built from them, and the wires they become for the solver."""
from __future__ import annotations

from copy import deepcopy

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit, QSplitter, QVBoxLayout, QWidget

import csv

from .. import cad, params, sketch, windload
from ..const import data_dir
from ..materials import library
from ..antennas import Design
from . import common, theme
from .common import Formula, Later, Tab
from .design_tab import metals
from .plots import ticks
from .view3d import View3D
from .widgets import Choice, Number, Tabs, button, check, documents, label, remember, row

TOOLS = [("Choose", "pick", "Click points and lines, then use the buttons under the drawing. Drag a point to move it"), ("Line", "line", "Click from point to point. Esc or right click ends"),
         ("Rectangle", "rect", "Click two corners"), ("Circle", "circle", "Click the middle, then the rim"), ("Arc", "arc", "Click the middle, the start, then the end; it turns left"),
         ("Polygon", "polygon", "Click the middle, then a corner. The number of sides is set under the sketch"), ("Slot", "slot", "Click the two centres, then a point on the rim"),
         ("Spline", "spline", "Click the points it passes through; right click or Enter ends it"), ("Point", "point", "Click to put a point")]


class Canvas(QWidget):
    """A sketch, drawn flat. Millimetres."""
    changed, picked, asked = Signal(), Signal(), Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.s, self.sel, self.tool, self.got, self.at, self.sides = None, [], "pick", [], None, 6
        self.k, self.mid, self.state, self.drag, self.pan, self.unit = 2.0, np.zeros(2), None, None, None, "m"

    def set(self, s, fit=False):
        if s is not self.s or fit:
            self.sel, self.got = [], []
        self.s = s
        if fit and s is not None:
            self.fit()
        self.update()

    def fit(self):
        q = [self.s.curve(i) for i in range(len(self.s.items))] + [np.array(self.s.points)]
        q = np.concatenate(q)
        lo, hi = q.min(0), q.max(0)
        size = np.maximum(hi - lo, 20)
        self.mid = (lo + hi) / 2
        self.k = float(min((self.width() - 80) / size[0], (self.height() - 80) / size[1], 1e4))
        self.k = max(self.k, 1e-6)

    def to(self, q):
        q = np.atleast_2d(q)
        return np.c_[self.width() / 2 + (q[:, 0] - self.mid[0]) * self.k, self.height() / 2 - (q[:, 1] - self.mid[1]) * self.k]

    def back(self, p):
        return np.array([(p.x() - self.width() / 2) / self.k + self.mid[0], (self.height() / 2 - p.y()) / self.k + self.mid[1]])

    def near(self, p, points_only=False):
        """What lies under the mouse: ("p", i), ("i", i) or None."""
        if self.s is None:
            return None
        q = np.array([p.x(), p.y()])
        d = np.linalg.norm(self.to(self.s.points) - q, axis=1)
        if d.min() < 9:
            return "p", int(np.argmin(d))
        if points_only:
            return None
        best = (7.0, None)
        for i in range(len(self.s.items)):
            c = self.to(self.s.curve(i))
            a, b = c[:-1], c[1:]
            t = np.clip(((q - a) * (b - a)).sum(1) / np.maximum(((b - a) ** 2).sum(1), 1e-12), 0, 1)
            x = np.linalg.norm(a + (b - a) * t[:, None] - q, axis=1).min()
            if x < best[0]:
                best = x, ("i", i)
        return best[1]

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), theme.q("field"))
        if self.s is None:
            p.setPen(theme.q("muted"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Start a sketch with the button on the left")
            return
        a, b = self.back(QPointF(0, self.height())), self.back(QPointF(self.width(), 0))
        mm = 25.4 if self.unit == "ft" else 1.0
        p.setPen(QPen(theme.q("line"), 1))
        for ax in (0, 1):
            for g in ticks(a[ax] / mm, b[ax] / mm, 10):
                x = self.to([g * mm, 0] if ax == 0 else [0, g * mm])[0]
                p.setPen(QPen(theme.q("muted" if g == 0 else "line"), 1))
                p.drawLine(QPointF(x[0], 0), QPointF(x[0], self.height())) if ax == 0 else p.drawLine(QPointF(0, x[1]), QPointF(self.width(), x[1]))
                p.setPen(theme.q("muted"))
                p.drawText(QPointF(x[0] + 3, self.height() - 4) if ax == 0 else QPointF(3, x[1] - 3), f"{g:g}")
        done = self.state and self.state["ok"] and self.state["free"] == 0
        for i, it in enumerate(self.s.items):
            on = ("i", i) in self.sel
            p.setPen(QPen(theme.q("pick" if on else "muted" if it[4] else "detected" if done else "s1"), 3 if on else 2, Qt.PenStyle.DashLine if it[4] else Qt.PenStyle.SolidLine))
            p.drawPolyline(QPolygonF([QPointF(*x) for x in self.to(self.s.curve(i))]))
        for i, x in enumerate(self.to(self.s.points)):
            on = ("p", i) in self.sel
            p.setPen(QPen(theme.q("pick" if on else "text"), 2))
            p.setBrush(theme.q("pick" if on else "field"))
            p.drawEllipse(QPointF(*x), 5 if on or i == 0 else 3.5, 5 if on or i == 0 else 3.5)
        self._rules(p)
        if self.got and self.at is not None:
            p.setPen(QPen(theme.q("pick"), 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            g = [QPointF(*self.to(q)[0]) for q in self.got]
            if self.tool == "rect":
                p.drawRect(QRectF(g[0], self.at).normalized())
            elif self.tool == "circle" or self.tool == "arc" and len(g) == 1:
                r = np.hypot(g[0].x() - self.at.x(), g[0].y() - self.at.y())
                p.drawEllipse(g[0], r, r)
            elif self.tool == "spline":
                p.drawPolyline(QPolygonF(g + [self.at]))
            elif self.tool == "polygon":
                c, a = self.back(self.at), self.got[0]
                r, t0 = np.linalg.norm(c - a), np.arctan2(*(c - a)[::-1])
                pts = [QPointF(*self.to(a + r * np.array([np.cos(t0 + 2 * np.pi * k / self.sides), np.sin(t0 + 2 * np.pi * k / self.sides)]))[0]) for k in range(self.sides + 1)]
                p.drawPolyline(QPolygonF(pts))
            else:
                p.drawLine(g[-1] if self.tool == "line" else g[0], self.at)
            if self.tool in ("line", "circle", "arc"):
                p.setPen(theme.q("text"))
                d = np.linalg.norm(self.back(self.at) - self.got[-1 if self.tool == "line" else 0])
                p.drawText(self.at + QPointF(14, -8), params.show(d / 1000, self.unit))
        if self.state:
            t = "The rules contradict each other" if self.state["wrong"] else self.state["problems"][0] if self.state["problems"] else "Fully set" if self.state["free"] == 0 else f"{self.state['free']} way(s) still free to move"
            p.setPen(theme.q("error" if not self.state["ok"] else "detected" if self.state["free"] == 0 else "muted"))
            p.drawText(QPointF(40, 18), t)

    def _rules(self, p):
        """Dimensions and the marks of the other rules, beside what they hold."""
        seen = {}
        for n, (kind, refs, value) in enumerate(self.s.rules):
            q = np.mean([np.array(self.s.points[i]) if t == "p" else self.s.curve(i)[[0, -1]].mean(0) if self.s.items[i][0] == "line" else self.s.curve(i)[len(self.s.curve(i)) // 3] for t, i in refs], 0)
            x = self.to(q)[0]
            key = tuple((x // 24).tolist())
            seen[key] = seen.get(key, 0) + 1
            words = sketch.RULES[kind]
            t = value if words[2] else {"together": "●", "level": "—", "upright": "|", "parallel": "//", "square": "⊥", "equal": "=", "touch": "⌒", "on": "×", "middle": "M", "fixed": "■"}[kind]
            t = {"radius": "R ", "across": "↔ ", "up": "↕ ", "angle": "∠ "}.get(kind, "") + t
            bad = self.state and n in self.state["wrong"]
            p.setPen(theme.q("error" if bad else "text" if words[2] else "muted"))
            p.drawText(QPointF(x[0] + 8, x[1] - 6 - 15 * (seen[key] - 1)), t)

    # ------------------------------------------------------------ the mouse
    def _snap(self, p):
        """(position, number of the point there or None): onto points, then level or upright with the last one, then whole steps."""
        h = self.near(p, True)
        if h:
            return np.array(self.s.points[h[1]]), h[1]
        q = self.back(p)
        step = 10 ** np.floor(np.log10(12 / self.k))
        q = np.round(q / step) * step
        if self.got and self.tool == "line":
            d = np.abs(q - self.got[-1]) * self.k
            if d[0] < 8 or d[1] < 8:
                q[int(np.argmin(d))] = self.got[-1][int(np.argmin(d))]
        return q, None

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.MouseButton.MiddleButton or e.button() == Qt.MouseButton.RightButton and not self.got:
            self.pan = e.position(), self.mid.copy()
            return
        if self.s is None:
            return
        if e.button() == Qt.MouseButton.RightButton:
            self._end_spline()
            self.got = []
            self.update()
            return
        if self.tool == "pick":
            h = self.near(e.position())
            many = bool(e.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)) or len(self.sel) < 2 and h not in self.sel
            if h is None:
                self.sel = []
            elif h in self.sel:
                self.sel.remove(h)
            else:
                self.sel = (self.sel if many else []) + [h]
            if h and h[0] == "p" and h[1]:
                self.drag = [h[1], False]
            self.picked.emit()
            self.update()
            return
        q, i = self._snap(e.position())
        s, n = self.s, len(self.got) + 1

        def pt(q, i=None):
            return i if i is not None else s.point(*q, 1e-6)
        if self.tool == "point":
            pt(q, i)
            self.changed.emit()
        elif self.tool == "line":
            if self.got and np.linalg.norm(q - self.got[-1]) > 1e-9:
                a, b = pt(self.got[-1]), pt(q, i)
                k = s.line(a, b)
                d = np.abs(np.subtract(s.points[b], s.points[a]))
                if min(d) < 1e-9:
                    s.rules.append(["level" if d[1] < 1e-9 else "upright", [["i", k]], ""])
                self.got = [] if i is not None else [np.array(q)]
                self.changed.emit()
            elif not self.got:
                self.got = [np.array(q)]
        elif self.tool in ("rect", "circle"):
            self.got.append(np.array(q))
            if n == 2:
                a, b = self.got
                if self.tool == "rect" and np.abs(a - b).min() > 1e-9:
                    s.rectangle(*np.minimum(a, b), *np.maximum(a, b))
                elif self.tool == "circle" and np.linalg.norm(b - a) > 1e-9:
                    s.circle(pt(a), float(np.linalg.norm(b - a)))
                self.got = []
                self.changed.emit()
        elif self.tool == "polygon":
            self.got.append(np.array(q))
            if n == 2:
                c, a = self.got
                if np.linalg.norm(a - c) > 1e-9:
                    s.polygon(*c, *a, self.sides)
                self.got = []
                self.changed.emit()
        elif self.tool == "slot":
            self.got.append(np.array(q))
            if n == 3:
                a, b, m = self.got
                u = b - a
                L = np.linalg.norm(u)
                r = abs(u[0] * (m - a)[1] - u[1] * (m - a)[0]) / L if L > 1e-9 else 0.0
                if L > 1e-9 and r > 1e-9:
                    s.slot(*a, *b, float(r))
                self.got = []
                self.changed.emit()
        elif self.tool == "spline":
            self.got.append(np.array(q))
        elif self.tool == "arc":
            self.got.append(np.array(q))
            if n == 3:
                c, a, b = self.got
                r, u = np.linalg.norm(a - c), np.linalg.norm(b - c)
                if r > 1e-9 and u > 1e-9:
                    s.arc(pt(c), pt(a), pt(c + (b - c) / u * r))
                self.got = []
                self.changed.emit()
        self.update()

    def mouseMoveEvent(self, e):
        self.at = e.position()
        if self.pan:
            p, m = self.pan
            self.mid = m - np.array([self.at.x() - p.x(), p.y() - self.at.y()]) / self.k
        elif self.drag and e.buttons():
            self.s.points[self.drag[0]] = self.back(self.at).tolist()
            self.drag[1] = True
        elif self.got and self.s is not None:
            q, _ = self._snap(self.at)
            self.at = QPointF(*self.to(q)[0])
        self.update()

    def mouseReleaseEvent(self, _):
        self.pan = None
        if self.drag:
            moved = self.drag[1]
            self.drag = None
            if moved:
                self.changed.emit()

    def wheelEvent(self, e):
        q = self.back(e.position())
        k = 1.15 ** (e.angleDelta().y() / 120)
        self.k = float(np.clip(self.k * k, 1e-5, 1e5))
        self.mid += q - self.back(e.position())
        self.update()

    def _end_spline(self):
        if self.tool == "spline" and len(self.got) >= 3 and self.s is not None:
            self.s.spline([self.s.point(*q, 1e-6) for q in self.got])
            self.got = []
            self.changed.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.tool == "spline":
            self._end_spline()
            self.update()
        elif e.key() == Qt.Key.Key_Escape:
            self.got, self.sel = [], []
            self.picked.emit()
            self.update()
        elif e.key() == Qt.Key.Key_Delete and self.sel:
            self.asked.emit("delete")
        else:
            e.ignore()


class CadTab(Tab):
    title = "CAD"

    def make_middle(self):
        self.canvas, self.view = Canvas(), View3D()
        self.canvas.changed.connect(self._drawn)
        self.canvas.picked.connect(self._buttons)
        self.canvas.asked.connect(lambda _: self._delete())
        self.tools = Tabs([t[0] for t in TOOLS])
        for b, t in zip(self.tools.buttons, TOOLS):
            b.setToolTip(t[2])
        self.tools.changed.connect(self._tool)
        self.rule_box = QWidget()
        self.rule_lay = QVBoxLayout(self.rule_box)
        self.rule_lay.setContentsMargins(6, 2, 6, 6)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        for x in (self.tools, self.canvas, self.rule_box):
            v.addWidget(x, 1 if x is self.canvas else 0)
        self.view.clicked.connect(self._picked3d)
        s = QSplitter(Qt.Orientation.Vertical)
        s.addWidget(w)
        s.addWidget(self.view)
        s.setSizes([520, 380])
        remember(s, self.app.settings, "cad_views")
        return s

    def __init__(self, app):
        super().__init__(app)
        self.cur, self.feat, self.shape, self.fit, self.size = 0, 0, None, True, 1.0
        self.picking, self.mesh = None, None              # "sketch" or "shell" while waiting for a face to be clicked; the solid's triangles in m
        self.ghost = True                                  # the chosen antenna's wires drawn faintly, to see what must be held and kept clear
        self.later = Later(self, self.solve, 250)
        self.warn, self.about = label("", "warn"), label("", "muted")

    @property
    def body(self):
        return self.p.body

    @property
    def sk(self):
        return self.body.sketches[self.cur] if self.cur < len(self.body.sketches) else None

    def known(self):
        return self.p.design.values()

    # ------------------------------------------------------------ controls
    def refresh(self):
        p, b, d = self.panel, self.body, self.p.design
        self.cur, self.feat = max(0, min(self.cur, len(b.sketches) - 1)), max(0, min(self.feat, len(b.features) - 1))
        self.canvas.unit = self.app.unit
        p.reset()
        p.add(label(f"Dimensions may use the sizes of the chosen antenna, {d.name}: " + (", ".join(list(d.params)[:8]) or "none yet") + ", f and wavelength", "muted"))
        p.head("Sketches")
        p.add(row(button("New sketch", self._new_sketch), button("New sketch on a face", lambda: self._pick("sketch"), "Then click a flat face of the solid in the 3D picture"), stretch=True))
        s = self.sk
        if s:
            p.add(Choice([(x.name, i) for i, x in enumerate(b.sketches)], self.cur, lambda i: (setattr(self, "cur", i), self.refresh(), self.canvas.set(self.sk, True))))
            p.field("Lies on", Choice([(f"{k} ({'xyz'[int(np.argmax(u))]}{'xyz'[int(np.argmax(v))]})", k) for k, (u, v) in sketch.PLANES.items()], s.plane, lambda v: self._sk("plane", v)))
            p.field("Moved out by", Formula(s.offset, lambda v: self._sk("offset", v), self.known, "Away from the plane through the middle", True, self.app.unit))
            p.field("Polygon sides", Number(self.canvas.sides, "", 1, 3, 60, 0, 1, lambda v: setattr(self.canvas, "sides", int(v))))
            p.add(row(button("Rename", self._rename), button("Delete", self._drop_sketch), stretch=True))
            p.head("Wires from this sketch")
            self.radius = getattr(self, "radius", "1 mm")
            self.metal = getattr(self, "metal", "Copper")
            p.field("Wire radius", Formula(self.radius, lambda v: setattr(self, "radius", v), self.known, "Half the thickness", True, self.app.unit))
            p.field("Material", Choice(metals(), self.metal, lambda v: setattr(self, "metal", v)))
            p.add(button("Make a new antenna from it", lambda: self._wires(True), "Every line becomes a wire for the solver, with a feed point in the middle of the longest"))
            if d.kind == "own":
                p.add(button(f"Add to {d.name}", lambda: self._wires(False)))
        p.head("Solid")
        p.add(Choice([("Add a step...", None)] + [(v[0], k) for k, v in sketch.FEATURES.items() if k != "solid"], None, self._add), button("Import STEP, IGES or BREP", self._import))
        p.add(button("Design a coil or balun...", self._coil, "An air coil, a coax choke or a ferrite-ring choke or transformer: as a part here, a STEP or STL file, or a load on a wire"))
        for i, f in enumerate(b.features):
            p.add(row(check("", f["on"], lambda v, f=f: self._put(f, "on", v), "Switch this step off without losing it"), button(("▾ " if i == self.feat else "▸ ") + f"{i + 1}. {f['name']}", lambda i=i: (setattr(self, "feat", i), self.refresh())), stretch=True))
            if i == self.feat:
                self._feature(p, i, f)
        if b.features:
            p.add(row(button("Save STEP", lambda: self._save("step")), button("Save STL", lambda: self._save("stl"), "Triangles in millimetres, for 3D printing"), stretch=True))
        p.head("Parts: what holds the antenna")
        p.add(label("The antenna's own wires, feed lines and matching belong in Antenna design. Here: masts, booms, brackets, enclosures. "
                    "Each step above works on one part; each part has a material for its strength and weight, and a coating for the radio.", "muted"))
        mats = [("Choose a material", "")] + [(n, n) for n in windload.structural()] + [(f"Hardware store: {h['name']}", "hw:" + h["name"]) for h in hardware()]
        coats = [("No coating", "")] + [(n, n) for n in sorted(library())]
        for j, q in enumerate(b.parts):
            name = QLineEdit(q["name"])
            name.editingFinished.connect(lambda q=q, w=name: w.text().strip() and w.text().strip() != q["name"] and self._part(q, "name", w.text().strip()))
            p.field(f"Part {j + 1}", row(name,
                                         *([button("×", lambda j=j: self._drop_part(j), "Remove this part")] if len(b.parts) > 1 else [])))
            p.field("Made of", Choice(mats, q.get("preset") and "hw:" + q["preset"] or q["material"], lambda v, q=q: self._material(q, v)))
            if q.get("preset"):
                h = next((x for x in hardware() if x["name"] == q["preset"]), None)
                if h:
                    size = ", ".join(f"{t} {float(h[k]):g} mm" for k, t in (("outside_mm", "outside"), ("wall_mm", "wall"), ("width_mm", "width")) if h[k])
                    p.add(label(f"{h['material']}. {size}. {h['use']}. {h['status']}", "warn" if "estimated" in h["status"] else "muted"))
            p.field("Coating", row(Choice(coats, q["coating"], lambda v, q=q: self._part(q, "coating", v)),
                                   Formula(q["coat"], lambda v, q=q: self._part(q, "coat", v), self.known, "Thickness of the coating", True, self.app.unit)))
            p.field("Held", Choice([("At its lower end", "low"), ("At its upper end", "high"), ("At its middle", "middle")], q["held"], lambda v, q=q: self._part(q, "held", v)))
            p.add(check("It carries the antenna", q["carries"], lambda v, q=q: self._part(q, "carries", v), "Its free end bears the antenna's weight and wind: used by Wind Load"))
        p.add(button("Add a part", lambda: (b.parts.append(sketch.new_part(f"Part {len(b.parts) + 1}")), self._edited(True))))
        p.head("Picture")
        p.add(check(f"Show {d.name} as a ghost", self.ghost, lambda v: (setattr(self, "ghost", v), self.solve()),
                    "Its wires drawn faintly where the antenna sits, in its own coordinates, so mounts keep clear of them"))
        side = self.side
        side.reset()
        side.head("Problems")
        self.warn, self.about = label("", "warn"), label("", "muted")
        side.add(self.warn, self.about)
        side.head("Dimensions and rules")
        for n, (k, refs, v) in enumerate(s.rules if s else []):
            t = sketch.RULES[k][0] + " of " + ", ".join(("point " if q == "p" else {"line": "line ", "circle": "circle ", "arc": "arc "}[s.items[j][0]]) + str(j) for q, j in refs)
            x = button("×", lambda n=n: (s.rules.pop(n), self._edited(True)), "Remove")
            x.setMaximumWidth(30)
            if sketch.RULES[k][2]:
                side.field(t, row(Formula(v, lambda u, n=n: self._dim(n, u), self.known, "", k != "angle", self.app.unit), x))
            else:
                side.add(row(label(t, None, False), x, stretch=True))
        self.canvas.set(s, self.canvas.s is not s)
        self._buttons()
        self.later.start()

    def _feature(self, p, i, f):
        words = dict(sketch="Sketch", distance="Distance", both="Both ways", op="Then", axis="Axis", angle="Degrees", radius="Radius", wall="Tube thickness", length="Along x", width="Along y", height="Along z",
                     x="Middle x", y="Middle y", z="Middle z", plane="Across plane", dx="Step x", dy="Step y", dz="Step z", count="Copies")
        for k, v in f.items():
            if k not in words or f["kind"] == "solid" and k != "op":
                continue
            if k == "sketch":
                w = Choice([(s.name, j) for j, s in enumerate(self.body.sketches)] or [("No sketch yet", 0)], v, lambda x: self._put(f, "sketch", x))
            elif k == "op":
                w = Choice([(t, o) for o, t in sketch.OPS.items()], v, lambda x: self._put(f, "op", x))
            elif k == "axis":
                w = Choice([("Across the sketch", "Across"), ("Up the sketch", "Up")], v, lambda x: self._put(f, "axis", x))
            elif k == "plane":
                w = Choice(list(sketch.PLANES), v, lambda x: self._put(f, "plane", x))
            elif k == "both":
                w = check("", v, lambda x: self._put(f, "both", x))
            else:
                w = Formula(v, lambda x, k=k: self._put(f, k, x), self.known, "0: solid" if k == "wall" else "", k not in ("angle", "count"), self.app.unit)
            p.field(words[k], w)
        if len(self.body.parts) > 1:
            p.field("Part", Choice([(q["name"], j) for j, q in enumerate(self.body.parts)], f.get("part", 0), lambda x: self._put(f, "part", x)))
        if f["kind"] == "shell":
            p.add(row(label(f"{len(f['faces'])} face(s) left open", "muted", False), button("Open a face", lambda: self._pick("shell"), "Then click the face in the 3D picture"),
                      *([button("Close them all", lambda: self._put(f, "faces", []))] if f["faces"] else []), stretch=True))
        up, down = button("Earlier", lambda: self._swap(i, i - 1)), button("Later", lambda: self._swap(i, i + 1))
        up.setEnabled(i > 0)
        down.setEnabled(i < len(self.body.features) - 1)
        p.add(row(up, down, button("Delete", lambda: (self.body.features.pop(i), self._edited(True))), stretch=True))

    def _pick(self, what):
        if self.mesh is None:
            self.app.say("Build a solid first: the face is clicked on it", True)
            return
        self.picking = what
        self.app.say("Click a face of the solid in the 3D picture")

    def _hit(self, pos):
        """Where a click meets the solid, in mm, or None (Moller-Trumbore against every triangle)."""
        o, d = self.view.ray(pos)
        V, F = self.mesh
        a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        e1, e2 = b - a, c - a
        h = np.cross(d, e2)
        det = (e1 * h).sum(1)
        ok = np.abs(det) > 1e-15
        inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
        t_ = o - a
        u = (t_ * h).sum(1) * inv
        q = np.cross(t_, e1)
        v = (q @ d) * inv
        t = (e2 * q).sum(1) * inv
        good = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0)
        if not good.any():
            return None
        return (o + d * t[good].min()) * 1000

    def _picked3d(self, pos, mods):
        what, self.picking = self.picking, None
        if what is None or self.mesh is None:
            return
        hit = self._hit(pos)
        if hit is None:
            self.app.say("That click missed the solid", True)
            return
        if what == "shell":
            f = self.body.features[self.feat]
            f["faces"].append([float(x) for x in hit])
            self._edited(True)
            return
        parts, _ = self.body.solids(self.known())
        best = min(((self._gap(q["shape"], hit), q) for q in parts), key=lambda z: z[0], default=None)        # the part whose solid the click touched
        if best is None:
            return
        try:
            self.body.sketch_on(best[1]["part"], cad.nearest_face(best[1]["shape"], hit), len(self.body.features), best[1]["shape"])
        except ValueError as e:
            self.app.say(str(e), True)
            return
        self.cur = len(self.body.sketches) - 1
        self.canvas.k, self.canvas.mid = 1.0, np.zeros(2)
        self.tools.set(1)
        self._edited(True)
        self.app.say("Sketch on that face: draw on it above")

    @staticmethod
    def _gap(shape, point):
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.gp import gp_Pnt
        return BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, point))).Vertex(), shape).Value()

    def _part(self, q, k, v):
        q[k] = v
        self._edited(k == "carries")

    def _material(self, q, v):
        if v.startswith("hw:"):
            h = next(x for x in hardware() if x["name"] == v[3:])
            q["material"], q["preset"] = h["material"], h["name"]
        else:
            q["material"] = v
            q.pop("preset", None)
        self._edited(True)

    def _drop_part(self, j):
        b = self.body
        del b.parts[j]
        for f in b.features:
            f["part"] = 0 if f.get("part", 0) == j else f.get("part", 0) - (f.get("part", 0) > j)
        self._edited(True)

    def _buttons(self):
        """The rules that fit what is chosen, and nothing else."""
        while self.rule_lay.count():
            w = self.rule_lay.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        s, sel = self.sk, self.canvas.sel
        if not s or not sel:
            self.rule_lay.addWidget(label(next(t[2] for t in TOOLS if t[1] == self.canvas.tool), "muted"))
            return
        fit = s.allowed(sel)
        b = [button(sketch.RULES[k][0], lambda k=k: self._rule(k)) for k in fit]
        if any(t == "i" for t, _ in sel):
            b.append(button("Construction line", self._construct, "A guide: it does not become metal"))
        b.append(button("Delete", self._delete))
        for i in range(0, len(b), 7):
            self.rule_lay.addWidget(row(*b[i:i + 7], stretch=True))
        if not fit:
            self.rule_lay.addWidget(label("No rule fits this choice", "muted"))

    # ------------------------------------------------------------ changes
    def _edited(self, rebuild=False):
        s = self.sk
        if s:
            try:
                self.canvas.state = s.solve(self.known())
            except ValueError as e:
                self.canvas.state = dict(ok=False, free=-1, wrong=[], extra=[], problems=[str(e)])
        self.changed()
        self.canvas.update()
        self.refresh() if rebuild else self.later.start()

    def _drawn(self):
        self._edited(True)

    def _tool(self, i):
        self.canvas.tool, self.canvas.got, self.canvas.sel = TOOLS[i][1], [], []
        self._buttons()
        self.canvas.update()

    def _new_sketch(self):
        self.body.sketches.append(sketch.Sketch(f"Sketch {len(self.body.sketches) + 1}"))
        self.cur = len(self.body.sketches) - 1
        self._edited(True)
        self.canvas.k, self.canvas.mid = 1.0, np.zeros(2)
        self.tools.set(1)

    def _sk(self, k, v):
        setattr(self.sk, k, v)
        self._edited()

    def _rename(self):
        n, ok = QInputDialog.getText(self, "Rename", "Name:", text=self.sk.name)
        if ok and n.strip():
            self._sk("name", n.strip())
            self.refresh()

    def _drop_sketch(self):
        i = self.cur
        if any(f.get("sketch") == i for f in self.body.features):
            self.app.say("A step of the solid still uses this sketch", True)
            return
        self.body.sketches.pop(i)
        for f in self.body.features:
            if f.get("sketch", -1) > i:
                f["sketch"] -= 1
        self._edited(True)

    def _rule(self, k):
        s, sel = self.sk, list(self.canvas.sel)
        v = ""
        if sketch.RULES[k][2]:
            v, ok = QInputDialog.getText(self, sketch.RULES[k][0], "Value or formula:", text=self._now(k, sel))
            if not ok:
                return
            try:
                params.evaluate(v, self.known())
            except ValueError as e:
                self.app.say(str(e), True)
                return
        s.rule(k, sel, v)
        self.canvas.sel = []
        self._edited(True)
        if self.canvas.state["extra"]:
            self.app.say("This rule repeats what others already say")

    def _now(self, k, sel):
        """The present size of what is chosen, as a starting value."""
        s = self.sk
        sel = s.order(sel)
        if k == "angle":
            a, b = [np.subtract(*[s.points[j] for j in s.items[i][2:0:-1]]) for _, i in sel]
            return f"{np.degrees(np.arccos(np.clip(abs(a @ b) / np.linalg.norm(a) / np.linalg.norm(b), 0, 1))):.4g}"
        if k == "radius":
            it = s.items[sel[0][1]]
            d = it[3] if it[0] == "circle" else np.hypot(*np.subtract(s.points[it[1]], s.points[it[2]]))
        else:
            q = [s.points[j] for j in s.items[sel[0][1]][1:3]] if sel[0][0] == "i" else [s.points[sel[0][1]]]
            if len(sel) > 1:
                if sel[1][0] == "p":
                    q.append(s.points[sel[1][1]])
                else:
                    a, b = [np.array(s.points[j]) for j in s.items[sel[1][1]][1:3]]
                    u = (b - a) / np.linalg.norm(b - a)
                    q.append(a + u * ((np.array(q[0]) - a) @ u))
            d = np.subtract(q[1], q[0])
            d = np.hypot(*d) if k == "length" else abs(d[0 if k == "across" else 1])
        return f"{d / 25.4:.6g} in" if self.app.unit == "ft" else f"{d:.6g} mm"

    def _dim(self, n, v):
        s = self.sk
        old, pts = s.rules[n][2], deepcopy(s.points)
        s.rules[n][2] = v
        try:
            ok = s.solve(self.known())["ok"]
        except ValueError as e:
            ok = False
            self.app.say(str(e), True)
        if not ok:
            s.rules[n][2], s.points = old, pts
            self.app.say("The sketch cannot take this size with its other rules", True)
            self.refresh()
            return
        self._edited()

    def _construct(self):
        for t, i in self.canvas.sel:
            if t == "i":
                self.sk.items[i][4] = not self.sk.items[i][4]
        self._edited()

    def _delete(self):
        self.sk.remove(self.canvas.sel)
        self.canvas.sel = []
        self._edited(True)

    def _add(self, kind):
        if not kind:
            return
        if "sketch" in sketch.FEATURES[kind][1] and not self.sk:
            self.app.say("Draw a sketch first", True)
            return
        self.body.add(kind, **({"sketch": self.cur} if "sketch" in sketch.FEATURES[kind][1] else {}))
        self.feat, self.fit = len(self.body.features) - 1, True
        self._edited(True)

    def _put(self, f, k, v):
        f[k] = v
        self._edited()

    def _swap(self, i, j):
        b = self.body.features
        b[i], b[j] = b[j], b[i]
        self.feat = j
        self._edited(True)

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import a part", documents(), "CAD files (*.step *.stp *.iges *.igs *.brep *.brp)")
        if not path:
            return
        from pathlib import Path

        def done(data):
            self.body.add("solid", data=data)["name"] = Path(path).stem
            self.feat, self.fit = len(self.body.features) - 1, True
            self._edited(True)
        self.run.start(lambda p, s: sketch.imported(path), done, "Reading the file")

    def _coil(self):
        from .coil_dialog import CoilDialog
        CoilDialog(self.app).exec()
        self.refresh()

    def _wires(self, new):
        s = self.sk
        try:
            if new:
                d = Design(f"From {s.name}", "own", self.p.design.freq, dict(self.p.design.params), power=self.p.design.power)
            else:
                d = deepcopy(self.p.design)
            sketch.to_wires(s, d, self.radius, self.metal, self.known())
            if not d.feeds:
                L = [np.linalg.norm([float(r[4 + j]) - float(r[1 + j]) for j in range(3)]) for r in d.rows]
                d.feeds = [[int(np.argmax(L)), .5, 1.0, 0.0]]
            d.model()
        except ValueError as e:
            self.app.say(str(e), True)
            return
        if new:
            self.p.designs.append(d)
            self.p.current = len(self.p.designs) - 1
        else:
            self.p.designs[self.p.current] = d
        self.changed()
        self.app.pages[0].fit = True
        self.app.say(f"{len(d.rows)} wires are in {d.name}. Set the feed point and lines there")
        self.app.tabs.set(0)

    def _save(self, kind):
        if self.shape is None:
            self.app.say("There is no solid yet", True)
            return
        f, _ = QFileDialog.getSaveFileName(self, "Save the solid", documents(f"part.{kind}"), f"{kind.upper()} (*.{kind})")
        if f:
            self.app.guard(lambda: cad.write(self.shape, f) if kind == "step" else sketch.save_stl(self.shape, f), f"Saved {f}")

    # ------------------------------------------------------------ the solid
    def solve(self):
        s = self.sk
        try:
            known = self.known()
        except ValueError as e:
            self.warn.setText(str(e))
            return
        if s:
            try:
                self.canvas.state = s.solve(known)
            except ValueError as e:
                self.canvas.state = dict(ok=False, free=-1, wrong=[], extra=[], problems=[str(e)])
            self.canvas.update()
        b = deepcopy(self.body)

        def work(progress, stop):
            shape, bad = b.build(known)
            if shape is None:
                return None, bad, None, None
            return shape, bad, sketch.mesh(shape), (cad.volume(shape), cad.extent(shape))
        self.run.start(work, self._built, "Building the solid")

    def _built(self, out):
        self.shape, bad, m, about = out
        self.warn.setText("\n".join(t for _, t in bad))
        v = self.view
        v.remove("solid", "solid_edges", "sketch")
        size = .05
        for k, s in enumerate(self.body.sketches):
            try:
                q = sketch.paths(s, self.known(), 24)
            except ValueError:
                continue
            P = np.array([x for a, b, _ in q for x in (a, b)]) / 1000
            size = max(size, float(np.abs(P).max()))
            v.lines(f"sketch{k}", P, np.arange(len(P)).reshape(-1, 2), "s1", 3 if k == self.cur else 1.5, front="near")
        self.mesh = (np.asarray(m[0], float), np.asarray(m[1], int)) if m else None
        if m:
            v.mesh("solid", m[0], m[1], "mesh")
            v.lines("solid_edges", m[0], m[2], "edge", 1.5)
            size = max(size, float(np.abs(m[0]).max()))
            vol, ext = about
            self.about.setText(f"{' × '.join(self.length(float(x) / 1000) for x in ext)}, {vol / 1000:,.4g} cm³. In aluminium {vol * 2.7e-6:.3g} kg")
        else:
            self.about.setText("")
        v.remove("ghost")
        if self.ghost:
            try:
                m = self.p.design.model()
                P = np.array([q for w in m.wires for q in (w.a, w.b)], float)
                v.lines("ghost", P, np.arange(len(P)).reshape(-1, 2), "s2", 2, .35, front="near")
                size = max(size, float(np.abs(P).max()))
            except ValueError:
                pass                                     # an antenna that cannot be built shows its problem in Antenna design
        common.grid(v, size * 1.3)
        if self.fit or not .25 < size / self.size < 4:             # first time, or the part is of quite another size now
            v.look((0, 0, 0), size * 4)
            self.fit, self.size = False, size
        v.redraw()


def hardware():
    """Rows of data/materials/hardware_store.csv: hardware-store finds, each the material it is made of and its nominal size."""
    global _HW
    if _HW is None:
        with open(data_dir() / "materials" / "hardware_store.csv", encoding="utf-8", newline="") as f:
            _HW = list(csv.DictReader(f))
    return _HW


_HW = None
