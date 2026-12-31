"""Design a coil or balun, see its inductance and reactance, save it as a STEP or STL part, put it in the CAD tab, or put it on a
wire of the antenna as a load."""
from __future__ import annotations

import base64
import json

from PySide6.QtWidgets import QDialog, QFileDialog, QFormLayout, QHBoxLayout, QPushButton, QVBoxLayout

from .. import cad, coils, sketch
from .widgets import Choice, Number, documents, label


class CoilDialog(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent or app)
        self.app = app
        self.setWindowTitle("Coil or balun")
        self.setMinimumWidth(520)
        try:
            self.c = coils.Coil.from_dict(json.loads(app.settings.value("coil", "") or "{}"))
        except (ValueError, TypeError):
            self.c = coils.Coil()
        v = QVBoxLayout(self)
        v.addWidget(label("Wind a coil, a coax choke or a ferrite-ring choke or transformer. Values are estimates: measure the wound part.", "muted"))
        self.form = QFormLayout()
        v.addLayout(self.form)
        self.text = label("")
        self.warn = label("", "warn")
        v.addWidget(self.text)
        v.addWidget(self.warn)
        d = app.p.design
        try:
            wires = [(w.name, i) for i, w in enumerate(d.load_wires())]
        except ValueError:
            wires = []
        h = QHBoxLayout()
        self.wire = Choice(wires or [("No wires", None)], 0)
        self.at = Number(.5, "", 1, 0, 1, 3, .05)
        self.at.setToolTip("Place along the wire, 0 to 1")
        put = QPushButton(f"Put it on a wire of {d.name}")
        put.setToolTip("As a coil in series at that place (Antenna design, Coils, capacitors and resistors)")
        put.clicked.connect(self._put)
        put.setEnabled(bool(wires))
        for w in (self.wire, self.at, put):
            h.addWidget(w)
        v.addLayout(h)
        h = QHBoxLayout()
        for t, fn, tip in (("Save STEP", lambda: self._save("step"), "Millimetres"), ("Save STL", lambda: self._save("stl"), "Millimetres, for 3D printing a former"),
                           ("Add to the CAD tab", self._to_cad, "As a part, with the antenna's other mounts")):
            b = QPushButton(t)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            h.addWidget(b)
        v.addLayout(h)
        self._fields()

    def _fields(self):
        f, c = self.form, self.c
        while f.rowCount():
            f.removeRow(0)
        unit = self.app.unit
        mm = "in" if unit == "ft" else "mm"
        k = 1 / .0254 if unit == "ft" else 1000
        f.addRow("Kind", Choice([(t, n) for n, t in coils.KINDS.items()], c.kind, lambda x: self._set("kind", x, True)))
        f.addRow("Turns", Number(c.turns, "", 1, .5, 1000, 1, 1, lambda x: self._set("turns", x)))
        if c.kind == "ring":
            f.addRow("Ring outside", Number(c.diameter, mm, k, .001, 1e4, 3, .1, lambda x: self._set("diameter", x)))
            f.addRow("Ring inside", Number(c.inside, mm, k, .001, 1e4, 3, .1, lambda x: self._set("inside", x)))
            f.addRow("Ring thickness", Number(c.height, mm, k, .001, 1e4, 3, .1, lambda x: self._set("height", x)))
            al = Number(c.al, "nH/turn²", 1, 0, 1e6, 1, 10, lambda x: self._set("al", x))
            al.setToolTip("From the maker's sheet for this core and mix. The program has no ferrite data yet")
            f.addRow("AL of the core", al)
            f.addRow("Impedance ratio", Choice([("1:1, a choke", 1.0), ("4:1", 4.0), ("9:1", 9.0), ("16:1", 16.0), ("49:1, end-fed", 49.0)], c.ratio, lambda x: self._set("ratio", x)))
        else:
            f.addRow("Form diameter", Number(c.diameter, mm, k, .001, 1e4, 3, .1, lambda x: self._set("diameter", x)))
            f.addRow("Winding length", Number(c.length, mm, k, 0, 1e5, 3, .5, lambda x: self._set("length", x)))
        f.addRow("Coax outside" if c.kind == "coax" else "Wire outside", Number(c.wire, mm, k, .01, 100, 3, .1, lambda x: self._set("wire", x)))
        self._show()

    def _set(self, k, v, again=False):
        setattr(self.c, k, v)
        self.app.settings.setValue("coil", json.dumps(self.c.to_dict()))
        self._fields() if again else self._show()

    def _show(self):
        try:
            self.text.setText("\n".join(self.c.facts(self.app.p.design.freq)))
            self.warn.setText("Winding length 0: close wound, turns touching" if self.c.kind != "ring" and self.c.length == 0 else "")
        except ValueError as e:
            self.text.setText("")
            self.warn.setText(str(e))

    def _shape(self):
        try:
            return self.c.shape()
        except ValueError as e:
            self.warn.setText(str(e))
            return None

    def _save(self, kind):
        f, _ = QFileDialog.getSaveFileName(self, "Save the coil", documents(f"coil.{kind}"), f"{kind.upper()} (*.{kind})")
        if not f:
            return
        s = self._shape()
        if s is not None:
            self.app.guard(lambda: cad.write(s, f) if kind == "step" else sketch.save_stl(s, f), f"Saved {f}")

    def _to_cad(self):
        s = self._shape()
        if s is None:
            return
        b = self.app.p.body
        b.add("solid", data=base64.b64encode(cad.to_bytes(s)).decode())["name"] = coils.KINDS[self.c.kind]
        self.app.changed()
        self.app.say(f"{coils.KINDS[self.c.kind]} is a step of the solid in the CAD tab")
        cadtab = next(t for t in self.app.pages if t.title == "CAD")
        cadtab.feat, cadtab.fit, cadtab.stale = len(b.features) - 1, True, True

    def _put(self):
        try:
            L = self.c.henry()
        except ValueError as e:
            self.warn.setText(str(e))
            return
        d = self.app.p.design
        d.loads.append([int(self.wire.value()), float(self.at.value()), "0", f"{L * 1e6:.6g}", "0", False])
        self.app.changed()
        page = self.app.pages[0]
        page.stale = True
        if self.app.stack.currentWidget() is page:
            page.refresh()
        self.app.say(f"A {L * 1e6:.4g} µH coil is on {self.wire.currentText()} of {d.name}, at {self.at.value():.3g} along it. It is listed under Coils, capacitors and resistors")
