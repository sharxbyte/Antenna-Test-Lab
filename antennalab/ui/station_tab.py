"""Station: the wiring from the power source to the antenna, what it loses, what to tune, and what to buy."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import QFileDialog, QHeaderView, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from .. import nec, station
from . import theme
from .common import Later, Tab
from .widgets import Choice, Number, button, documents, label, remember, row

W, H = 130, 58
WIRES = dict(rf=("s1", "Radio frequency"), dc=("s2", "Power"), earth=("s3", "Ground"))
WORDS = {"volts": ("Voltage", "V"), "ah": ("Capacity", "Ah"), "amps": ("Current", "A"), "watts": ("Power", "W"), "idle_amps": ("Draws at rest", "A"), "efficiency": ("Efficiency", ""),
         "duty": ("Share of time sending", ""), "gain_db": ("Gain", "dB"), "loss_db": ("Loss", "dB"), "most_swr": ("Highest SWR it matches", ""), "metres": ("Length", ""), "ratio": ("Impedance ratio", ":1")}


class Diagram(QWidget):
    """Blocks that can be dragged, and the wires between them."""
    chosen, moved = Signal(object), Signal()
    joined = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(240)
        self.setMouseTracking(True)
        self.w, self.sel, self.text, self.grab, self.joining, self.at, self.bad = None, None, {}, None, None, None, set()
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def fit(self):
        """(scale, shift) that shows every block."""
        if not self.w or not self.w.blocks:
            return 1.0, QPointF(20, 20)
        x = [b.x for b in self.w.blocks]
        y = [b.y for b in self.w.blocks]
        w, h = max(x) - min(x) + W, max(y) - min(y) + H
        k = min((self.width() - 40) / w, (self.height() - 60) / h, 1.5)
        return k, QPointF((self.width() - w * k) / 2 - min(x) * k, (self.height() - h * k) / 2 - min(y) * k)

    def _view(self):
        return self.grab[3] if self.grab else self.fit()

    def _box(self, b, v):
        k, o = v
        return QRectF(b.x * k + o.x(), b.y * k + o.y(), W * k, H * k)

    def _hit(self, p):
        v = self._view()
        for i in range(len(self.w.blocks) - 1, -1, -1):
            if self._box(self.w.blocks[i], v).contains(p):
                return "block", i
        for i, (a, b, *_) in enumerate(self.w.links):
            p0, p1 = [self._box(self.w.blocks[j], v).center() for j in (a, b)]
            d = np.array([p1.x() - p0.x(), p1.y() - p0.y()])
            t = np.clip(((p.x() - p0.x()) * d[0] + (p.y() - p0.y()) * d[1]) / max(d @ d, 1e-9), 0, 1)
            if np.hypot(p.x() - p0.x() - t * d[0], p.y() - p0.y() - t * d[1]) < 7:
                return "link", i
        return None

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), theme.q("field"))
        if not self.w:
            return
        v = self._view()
        f = p.font()
        f.setPointSizeF(max(6.5, 9.5 * min(v[0], 1.15)))
        p.setFont(f)
        for i, (a, b, kind, m, awg) in enumerate(self.w.links):
            p0, p1 = [self._box(self.w.blocks[j], v).center() for j in (a, b)]
            on = self.sel == ("link", i)
            p.setPen(QPen(theme.q("pick" if on else WIRES[kind][0]), 4 if on else 2.5, Qt.PenStyle.DashLine if kind == "earth" else Qt.PenStyle.SolidLine))
            p.drawLine(p0, p1)
        if self.joining is not None and self.at is not None:
            p.setPen(QPen(theme.q("pick"), 2, Qt.PenStyle.DotLine))
            p.drawLine(self._box(self.w.blocks[self.joining], v).center(), self.at)
        for i, b in enumerate(self.w.blocks):
            r = self._box(b, v)
            on = self.sel == ("block", i)
            p.setPen(QPen(theme.q("pick" if on else "error" if i in self.bad else "muted"), 3 if on or i in self.bad else 1.4))
            p.setBrush(theme.q("panel"))
            p.drawRoundedRect(r, 6, 6)
            p.setPen(theme.q("text"))
            t = b.name or station.KINDS[b.kind][0]
            extra = self.text.get(i, "")
            p.drawText(r.adjusted(4, 2, -4, -2 if not extra else -r.height() * .42), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, t)
            if extra:
                p.setPen(theme.q("muted"))
                p.drawText(r.adjusted(2, r.height() * .58, -2, -2), Qt.AlignmentFlag.AlignCenter, extra)
        x = 12.0
        for k, (c, n) in WIRES.items():
            p.setPen(QPen(theme.q(c), 3, Qt.PenStyle.DashLine if k == "earth" else Qt.PenStyle.SolidLine))
            p.drawLine(QPointF(x, self.height() - 12), QPointF(x + 22, self.height() - 12))
            p.setPen(theme.q("muted"))
            p.drawText(QPointF(x + 28, self.height() - 8), n)
            x += 50 + p.fontMetrics().horizontalAdvance(n)

    def mousePressEvent(self, e):
        h = self._hit(e.position())
        if self.joining is not None:
            if h and h[0] == "block":
                a, self.joining = self.joining, None
                self.joined.emit(a, h[1])
            else:
                self.joining = None
                self.update()
            return
        self.sel = h
        if h and h[0] == "block":
            b = self.w.blocks[h[1]]
            self.grab = (h[1], e.position(), (b.x, b.y), self.fit())
        self.chosen.emit(h)
        self.update()

    def mouseMoveEvent(self, e):
        self.at = e.position()
        if self.grab:
            i, p, (x, y), v = self.grab
            b = self.w.blocks[i]
            b.x, b.y = round((x + (self.at.x() - p.x()) / v[0]) / 10) * 10, round((y + (self.at.y() - p.y()) / v[0]) / 10) * 10
        if self.grab or self.joining is not None:
            self.update()

    def mouseReleaseEvent(self, _):
        if self.grab:
            i, _, was, _ = self.grab
            self.grab = None
            if (self.w.blocks[i].x, self.w.blocks[i].y) != was:
                self.moved.emit()
            self.update()


class StationTab(Tab):
    title = "Station"

    def make_middle(self):
        self.diagram = Diagram()
        self.diagram.chosen.connect(self._choose)
        self.diagram.moved.connect(self.changed)
        self.diagram.joined.connect(self._join)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Item", "Size", "Number", "Total length", "Note", "Find it"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        s = QSplitter(Qt.Orientation.Vertical)
        s.addWidget(self.diagram)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        self.supplier = Choice(list(station.SUPPLIERS), self.app.settings.value("supplier", "McMaster-Carr"), lambda n: self.app.settings.setValue("supplier", n))
        v.addWidget(row(label("Parts list", "head", False), button("Save as CSV", self._save, "Every part, with search links for each supplier"), label("Search at", None, False), self.supplier,
                        label("Opens the shop's own search page in your browser. Prices and stock are not read", "muted", False), stretch=True))
        v.addWidget(self.table)
        s.addWidget(w)
        s.setSizes([420, 320])
        remember(s, self.app.settings, "station_parts")
        return s

    def __init__(self, app):
        super().__init__(app)
        self.z = None
        self.later = Later(self, self.solve, 120)
        self.info, self.warn, self.dc, self.tuning = label(""), label("", "warn"), label(""), label("")
        for x in (self.info, self.dc, self.tuning):
            x.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        s = self.side
        s.head("Power on its way to the antenna")
        s.add(self.info, self.warn)
        s.head("Supply")
        s.add(self.dc)
        s.head("Tuner settings")
        s.add(self.tuning)
        s.head("Coil winder")
        self.uh, self.across, self.wire = [Number(v, u, 1, .001, 1e5, 3, st, lambda _: self._coil()) for v, u, st in ((2.0, "µH", .1), (40.0, "mm", 1), (1.6, "mm", .1))]
        s.field("Inductance", self.uh)
        s.field("Width of the coil", self.across)
        s.field("Wire thickness", self.wire)
        self.coil = label("")
        s.add(self.coil)
        self._coil()

    def refresh(self):
        p, w = self.panel, self.p.wiring
        self.diagram.w = w
        p.reset()
        p.field("Antenna", Choice([(d.name, i) for i, d in enumerate(self.p.designs)], self.p.current, lambda i: (setattr(self.p, "current", i), self.changed(), self.later.start())))
        p.head("Diagram")
        add = Choice([("Add a part...", None)] + [(v[0], k) for k, v in station.KINDS.items()], None, self._add)
        p.add(add)
        p.add(button("Start again from the usual station", self._standard))
        s = self.diagram.sel
        if s and s[0] == "block" and s[1] < len(w.blocks):
            b = w.blocks[s[1]]
            p.head(b.name or station.KINDS[b.kind][0])
            for k, v in station.KINDS[b.kind][1].items():
                if k == "cable":
                    c = Choice(list(station.cables()), b.get(k), lambda x: self._value(b, "cable", x))
                    q = station.cables()[b.get(k)]
                    c.setToolTip(f"{q['source']} ({q['status']})")
                    p.field("Cable", c)
                elif k == "metres":
                    p.field("Length", self.metres(b.get(k), lambda x: self._value(b, "metres", x), 0, 1e5))
                else:
                    t, u = WORDS[k]
                    p.field(t, Number(b.get(k), u, 1, 0, 1e7, 3, 1, lambda x, k=k: self._value(b, k, x)))
            p.add(row(button("Join to...", lambda: self._start_join(s[1]), "Then click the part to wire it to"), button("Remove", lambda: self._remove(s[1])), stretch=True))
        elif s and s[0] == "link" and s[1] < len(w.links):
            x = w.links[s[1]]
            p.head("Wire: " + WIRES[x[2]][1].lower())
            if x[2] != "rf":
                p.field("Length", self.metres(x[3], lambda v: self._wire(x, 3, v), 0, 1e4))
                p.field("Size", Choice([(f"{g} AWG", g) for g in (22, 20, 18, 16, 14, 12, 10, 8, 6, 4, 2)], int(x[4]), lambda v: self._wire(x, 4, v)))
            p.add(button("Remove this wire", lambda: (w.links.pop(s[1]), self._pick(None))))
        else:
            p.add(label("Click a part or a wire in the diagram to change it. Drag parts to move them", "muted"))
        self.diagram.update()
        self.later.start()

    # ------------------------------------------------------------ changes
    def _edited(self):
        self.changed()
        self.later.start()

    def _choose(self, _):
        self.refresh()

    def _pick(self, s):
        self.diagram.sel = s
        self.changed()
        self.refresh()

    def _value(self, b, k, v):
        b.values[k] = v
        self._edited()

    def _wire(self, x, k, v):
        x[k] = v
        self._edited()

    def _add(self, kind):
        if not kind:
            return
        w = self.p.wiring
        w.blocks.append(station.Block(kind, 340.0 + 20 * (len(w.blocks) % 5), 130.0 + 20 * (len(w.blocks) % 5)))
        self._pick(("block", len(w.blocks) - 1))

    def _remove(self, i):
        self.p.wiring.remove(i)
        self._pick(None)

    def _start_join(self, i):
        self.diagram.joining = i
        self.app.say("Click the part to wire it to")

    def _join(self, a, b):
        try:
            self.p.wiring.join(a, b)
        except ValueError as e:
            self.app.say(str(e), True)
            return
        self.app.say("Joined")
        self._pick(("link", len(self.p.wiring.links) - 1))

    def _standard(self):
        self.p.wiring = station.Wiring.standard()
        self._pick(None)

    # ------------------------------------------------------------ the answers
    def solve(self):
        from copy import deepcopy
        d = deepcopy(self.p.design)
        d.power = 100.0
        self.run.start(lambda p, s: (nec.of(d), d), self._done, "Solving the antenna", lambda t: t and self.warn.setText(t))

    def _done(self, out):
        r, d = out
        z, gain = complex(r.z[0]), float(r.gain.max())
        w = self.p.wiring
        q = station.run(w, d.freq, z, gain)
        t = []
        for s in q["steps"]:
            t.append(f"{s['name']}: {s['watts']:.4g} W" + (f", loses {s['loss']:.2f} dB" if s["loss"] > .005 else ""))
        self.diagram.text = {s["block"]: f"{s['watts']:.4g} W" for s in q["steps"]}
        if "antenna_watts" in q:
            t.append(f"\nAt the antenna ({z.real:.0f} {'+' if z.imag >= 0 else '−'} j{abs(z.imag):.0f} Ω, {gain:.1f} dBi): {q['eirp']:.4g} W EIRP, {q['erp']:.4g} W ERP")
            t.append(f"SWR at the radio {q['swr_radio']:.2f}" + (f", at the antenna {q['line']['swr_load']:.2f}. The line loses {q['line']['matched']:.2f} dB when matched, {q['line']['total']:.2f} dB as it is" if "line" in q else ""))
        self.info.setText("\n".join(t))
        self.warn.setText("\n".join(q["problems"] + q["notes"]))
        self.diagram.bad = {i for i, b in enumerate(w.blocks) if any((b.name or station.KINDS[b.kind][0]).lower() in x.lower() for x in q["problems"])}
        self.dc.setText("\n".join(f"{x['name']}: {x['peak']:.1f} A while sending, {x['mean']:.1f} A on average at {x['volts']:g} V. The leads lose {x['drop']:.2f} V. Fuse: {x['fuse']:g} A" if x["fuse"] else
                                  f"{x['name']}: {x['peak']:.1f} A, more than common fuses take" for x in q.get("dc", [])) + (f"\nThe battery lasts about {q['hours']:.1f} hours" if "hours" in q else "") or "No power source is joined")
        k = q.get("tuner")
        if k is None:
            self.tuning.setText("There is no tuner in the diagram. Add one between the radio and the antenna to see its settings")
        else:
            p = next((s["watts"] for s in q["steps"] if w.blocks[s["block"]].kind == "tuner"), 100)
            self.tuning.setText("\n\n".join(f"{i + 1}. {x['text']}" for i, x in enumerate(k)) + f"\n\nThese turn what the tuner sees into 50 Ω at {d.freq / 1e6:.6g} MHz, at {p:.3g} W" if k else "Nothing to tune: it sees 50 Ω")
        self._parts()
        self.diagram.update()

    def _parts(self):
        try:
            self.rows = station.parts(self.p.design, self.p.wiring, unit=self.app.unit, wall=self.p.wind.wall)
        except ValueError as e:
            self.app.say(str(e), True)
            return
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            for j, x in enumerate((r["item"], r["size"], str(r["number"]), self.length(r["length"]) if r["length"] else "", r["note"])):
                self.table.setItem(i, j, QTableWidgetItem(x))
            self.table.setCellWidget(i, 5, button("Search", lambda r=r: self._search(r), r["search"]))

    def _search(self, r):
        QDesktopServices.openUrl(QUrl(station.search_link(self.supplier.value(), r["search"])))

    def _save(self):
        f, _ = QFileDialog.getSaveFileName(self, "Save the parts list", documents(self.p.design.name + " parts.csv"), "CSV (*.csv)")
        if f:
            self.app.guard(lambda: station.save_parts(self.rows, f, self.app.unit), f"Saved {f}")

    def _coil(self):
        n, L = station.coil(self.uh.value() * 1e-6, self.across.value() / 1000, self.wire.value() / 1000)
        self.coil.setText(f"{n:.1f} turns over {L * 1000:.0f} mm, one wire's width apart" + ("" if L > .4 * self.across.value() / 1000 else ". Short for its width: expect a few percent of error"))
