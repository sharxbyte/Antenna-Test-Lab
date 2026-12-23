"""Antenna design: templates, sizes as formulas, own wires, ground, tuning, and the pattern and SWR they give."""
from __future__ import annotations

from copy import deepcopy

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFileDialog, QHeaderView, QInputDialog, QLineEdit, QMenu, QMessageBox, QSlider, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from .. import bands, nec, station, wizard
from .. import params as P
from ..const import C0
from ..antennas import EARTHS, GROUNDS, TEMPLATES, Design, elements, plan_default
from ..materials import library
from . import common
from .common import Formula, Later, Polar, Tab
from .plots import SmithChart, XYPlot
from .view3d import View3D
from .widgets import Choice, Number, button, check, documents, label, remember, row

GROUPS = [("Wires", ["dipole", "inverted_v", "ocf", "efhw", "folded", "delta"]), ("Verticals", ["vertical", "ground_plane", "jpole", "phased"]),
          ("Beams", ["yagi3", "yagi5", "moxon", "quad", "lpda", "phased_yagi", "flattop"]), ("Loops and coils", ["loop", "helix"])]
WIRE_HEAD = ["Name", "X start", "Y start", "Z start", "X end", "Y end", "Z end", "Radius", "Material", "Steps", "Pieces"]


def metals():
    return [n for n, m in library().items() if m.sigma]


class DesignTab(Tab):
    title = "Antenna design"

    def make_middle(self):
        self.view = View3D()
        self.table = QTableWidget(0, len(WIRE_HEAD))
        self.table.setHorizontalHeaderLabels(WIRE_HEAD)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setToolTip("Every place and size may be a formula of the sizes on the left: change a size and the wires that use it move.\n"
                              "Steps: a tube that gets thinner, from the middle outwards, as length: radius; length: radius; : radius\n"
                              "Pieces: how many segments the solver cuts the wire into; empty: its own choice")
        self.table.cellChanged.connect(self._cell)
        s = QSplitter(Qt.Orientation.Vertical)
        s.addWidget(self.view)
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(4, 4, 4, 4)
        v.addWidget(row(label("Wires", "head", False), button("Add wire", self._add_wire), button("Copy wire", self._copy_wire, "Copy the chosen wire"),
                        button("Delete wire", self._delete_wire, "Delete the chosen wires, with their feeds, loads and lines"), stretch=True))
        v.addWidget(self.table)
        s.addWidget(box)
        s.setSizes([700, 220])
        remember(s, self.app.settings, "design_wires")
        self.wire_box = box
        return s

    def __init__(self, app):
        super().__init__(app)
        self.result = self.facts = self.model = self.swept = None
        self.keep = []                                     # results to compare with: (name, Result, facts, sweep)
        self.show_pattern, self.opacity, self.fit, self.span = True, .45, True, 30.0
        self.later = Later(self, self.solve)
        self.filling = False
        self.element = None                                # the boom element whose placement is shown
        self.numbers = label("", wrap=True)
        self.numbers.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.az, self.el = Polar("Seen from above, dBi"), Polar("Seen from the side, dBi")
        self.swr, self.ohm = XYPlot(200), XYPlot(200)
        self.smith = SmithChart(300)
        self.smith.setToolTip("Smith chart of the feed point over the swept frequencies, against the chosen Z0. "
                              "Dashed traces: results kept for comparison. Square: lowest frequency; pink dot: design frequency")
        self.match = label("", "muted")
        self.notes = label("", "warn")
        self.side.head("Result")
        self.side.add(self.numbers, self.notes, self.az, self.el)
        self.side.head("Match against frequency")
        self.side.add(self.swr, self.ohm)
        self.side.head("Smith chart")
        self.side.add(self.smith)
        self.side.head("Matching parts")
        self.side.add(self.match)

    # ------------------------------------------------------------ controls
    def refresh(self):
        p, d = self.panel, self.p.design
        p.reset()
        p.add(row(Choice([(x.name, i) for i, x in enumerate(self.p.designs)], self.p.current, self._choose), button("New", self._new, "Start another antenna from a template"),
                  button("Hide assistant" if getattr(self, "assist", False) else "Assistant", self._assist_toggle, "Say what the antenna is for: it suggests a style, works out the sizes and the height"),
                  button("⋯", self._more, "Rename, copy, delete, import and export")))
        if getattr(self, "assist", False):
            self._assistant(p)
        about = TEMPLATES[d.kind].about if d.kind != "own" else (
            "Your own wires. Edit them in the table under the picture." + (" Table cells that name a size, such as len1 / 2, follow it when it changes." if d.params else ""))
        p.add(label(about, "muted"))
        p.head("Frequency and power")
        f = Number(d.freq, "MHz", 1e-6, .003, 300_000, 6, .05, lambda v: self._set("freq", v))
        f.setToolTip("The frequency the antenna is made for. Sizes written with wavelength follow it")
        p.field("Frequency", f)
        p.field("Band", self._band())
        p.field("Power", Number(d.power, "W", 1, 0, 2e6, 3, 10, lambda v: self._set("power", max(v, 1e-9))))
        p.head("Sizes")
        info = {k: (a, t) for k, a, _, t in TEMPLATES[d.kind].params} if d.kind != "own" else {k: tuple(x) for k, x in d.labels.items()}
        for k, v in d.params.items():
            a, t = info.get(k, (k, "Your own value"))
            plain = not any(u in v for u in ("wavelength", "in", "mm", "cm", " m", "ft"))
            p.field(a, Formula(v, lambda s, k=k: self._param(k, s), self._known, f"{t}\nName in formulas: {k}", not plain, self.app.unit))
        p.add(row(button("Add a value", self._add_value, "A named number or length that formulas can use"), *([button("Remove a value", self._drop_value)] if d.kind == "own" and d.params else []), stretch=True))
        if d.kind != "own":
            self._elements(p, d)
            p.add(button("Edit every wire", self._own, "Turn this antenna into own wires with its present sizes. Wires, feeds, loads and lines can then be changed one by one"))
        else:
            self._parts(p, d)
        p.head("Where it stands")
        p.field("Ground", Choice([(v, k) for k, v in GROUNDS.items()], d.ground, lambda v: self._set("ground", v, True)))
        if d.ground == "real":
            p.field("Kind of ground", Choice([(e.replace(" (ITU)", ""), e) for e in EARTHS], d.earth, lambda v: self._set("earth", v)))
        if d.ground != "free":
            p.field("Height", Formula(d.height, lambda v: self._set("height", v), self._known, "Of the antenna's own zero above the ground", True, self.app.unit))
        p.field("Turned", Number(d.turn, "°", 1, -360, 360, 1, 5, lambda v: self._set("turn", v)))
        p.field("Tipped over", Number(d.tilt, "°", 1, -180, 180, 1, 15, lambda v: self._set("tilt", v)))
        p.head("Tuning")
        names = list(d.params)
        if names:
            w = Choice([(info.get(k, (k, ""))[0], k) for k in names], TEMPLATES[d.kind].tune if d.kind != "own" else names[0])
            w.setToolTip("The value that may change")
            p.field("Change", w)
            p.add(row(button("Make it resonate", lambda: self._tune(w.value(), "resonance"), "Find the size at which the reactance is zero"),
                      button("Lowest SWR", lambda: self._tune(w.value(), "swr"), "Find the size with the best match to the resistance below"), stretch=True))
        p.field("SWR against", Number(d.z0, "Ω", 1, 1, 10_000, 1, 5, lambda v: self._set("z0", v)))
        p.head("Picture")
        p.add(check("Show the pattern", self.show_pattern, self._pattern_on, "The gain in every direction, as a surface round the antenna"))
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(5, 100)
        s.setValue(int(self.opacity * 100))
        s.valueChanged.connect(self._opacity)
        p.field("Solidness", s)
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(3, 60)
        s.setValue(int(self.span))
        s.setToolTip("How many dB below the strongest direction the surface reaches. Fewer dB stretch the lobes, so the way it points stands out")
        s.valueChanged.connect(self._span)
        self.span_text = label(f"{self.span:.0f} dB shown", "muted")
        p.field("Lobe scale", row(s, self.span_text))
        p.add(row(button("Keep to compare", self._hold, "Keep these curves while you change the antenna"), *([button("Forget", self._forget, "Remove the kept curves")] if self.keep else []), stretch=True))
        self._fill_table()
        self.later.start()

    def _parts(self, p, d):
        """Feeds, loads and lines of own wires."""
        n = [(r[0], i) for i, r in enumerate(d.rows)]

        def put(rows, i, k, v):
            rows[i][k] = v
            self._edited()

        def drop(rows, i):
            rows.pop(i)
            self._edited(True)
        p.head("Feed points")
        for i, f in enumerate(d.feeds):
            p.field("On wire", Choice(n, f[0], lambda v, i=i: put(d.feeds, i, 0, v)))
            p.field("Place along it", Number(f[1], "", 1, 0, 1, 3, .05, lambda v, i=i: put(d.feeds, i, 1, v)))
            if len(d.feeds) > 1:
                p.field("Share of current", Number(f[2], "", 1, 0, 100, 3, .1, lambda v, i=i: put(d.feeds, i, 2, v)))
                p.field("Phase", Number(f[3], "°", 1, -360, 360, 1, 5, lambda v, i=i: put(d.feeds, i, 3, v)))
                p.add(button("Remove this feed", lambda i=i: drop(d.feeds, i)))
        if d.rows:
            p.add(button("Add a feed point", lambda: (d.feeds.append([0, .5, 1.0, 0.0]), self._edited(True))))
        p.head("Coils, capacitors and resistors")
        for i, x in enumerate(d.loads):
            p.field("On wire", Choice(n, x[0], lambda v, i=i: put(d.loads, i, 0, v)))
            p.field("Place along it", Number(x[1], "", 1, 0, 1, 3, .05, lambda v, i=i: put(d.loads, i, 1, v)))
            for k, t in ((2, "Ohm"), (3, "Microhenry"), (4, "Picofarad")):
                p.field(t, Formula(x[k], lambda v, i=i, k=k: put(d.loads, i, k, v), self._known, "0 for none", False))
            p.add(check("Side by side (a trap)", bool(x[5]), lambda v, i=i: put(d.loads, i, 5, v), "Off: one after the other"), button("Remove this part", lambda i=i: drop(d.loads, i)))
        if d.rows:
            p.add(button("Add a part", lambda: (d.loads.append([0, .5, "0", "1", "0", False]), self._edited(True))))
        if len(d.rows) > 1 or d.lines:
            p.head("Lines between wires")
            for i, x in enumerate(d.lines):
                p.field("From", Choice(n, x[0], lambda v, i=i: put(d.lines, i, 0, v)))
                p.field("To", Choice(n, x[1], lambda v, i=i: put(d.lines, i, 1, v)))
                p.field("Ohm", Formula(x[2], lambda v, i=i: put(d.lines, i, 2, v), self._known, "Impedance of the line", False))
                p.field("Length", Formula(x[3], lambda v, i=i: put(d.lines, i, 3, v), self._known, "0: the straight distance. Divide a real length by the velocity factor", True, self.app.unit))
                p.add(check("Crossed", bool(x[4]), lambda v, i=i: put(d.lines, i, 4, v), "The two conductors swap sides once"), button("Remove this line", lambda i=i: drop(d.lines, i)))
            if len(d.rows) > 1:
                p.add(button("Add a line", lambda: (d.lines.append([0, 1, "250", "0", False]), self._edited(True))))

    # ------------------------------------------------------------ elements on the boom
    def _elements(self, p, d):
        """Each element across the boom, centred on it unless moved: slid, turned or tipped whole, or split into two halves."""
        try:
            m = TEMPLATES[d.kind].build(d.values())
        except ValueError:
            return
        names = [m.wires[k].name for k in elements(m)]
        if not names:
            return
        p.head("Elements on the boom")
        if self.element not in names:
            self.element = names[0]
        n = self.element
        q = self._plan(n)
        p.field("Element", Choice([(x + (" (moved)" if x in d.placement else ""), x) for x in names], n, self._pick_element))
        p.field("Slide along the boom", Formula(q["slide"], lambda v: self._place(n, None, "slide", v), self._known,
                                                "+: forward, from where the sizes put it", True, self.app.unit))
        if q["mode"] != "halves":
            p.field("Turned, °", Formula(q["turn"], lambda v: self._angle(n, "turn", v), self._known,
                                         "In its own plane, about its centre. +: its left end forward (left, looking the way the beam points)", False))
            p.field("Tipped, °", Formula(q["tilt"], lambda v: self._angle(n, "tilt", v), self._known, "About the boom, at its centre. +: its left end up", False))
            p.add(row(button("Split into two halves", lambda: self._split(n), "A short centre piece on the boom and two halves, each with its own length and angles"),
                      *([button("Straighten", lambda: self._join(n), "Back to straight and centred")] if n in d.placement else []), stretch=True))
            return
        for side, title in (("left", "Left half"), ("right", "Right half")):
            h = q[side]
            p.field(f"{title}, from centre", Formula(h["length"], lambda v, s=side: self._place(n, s, "length", v), self._known,
                                                     "Out to its tip. Empty: the half length in Sizes", True, self.app.unit, blank="as in Sizes"))
            p.field(f"{title}, swept, °", Formula(h["sweep"], lambda v, s=side: self._place(n, s, "sweep", v), self._known, "+: tip forward, -: tip back", False))
            p.field(f"{title}, droop, °", Formula(h["droop"], lambda v, s=side: self._place(n, s, "droop", v), self._known, "+: tip down, -: tip up", False))
        p.add(row(button("Join into one straight wire", lambda: self._join(n), "Back to one straight element, centred on the boom"), stretch=True))

    def _plan(self, n):
        q = plan_default()
        for k, v in (self.p.design.placement.get(n) or {}).items():
            q[k] = dict(q[k], **v) if isinstance(v, dict) else v
        return q

    def _keep_plan(self, n, q):
        """Store the plan, or drop it when it leaves the element straight and centred."""
        d = self.p.design
        if q == plan_default() or (q["mode"] != "halves" and {k: q[k] for k in ("slide", "turn", "tilt")} == dict(slide="0", turn="0", tilt="0")):
            d.placement.pop(n, None)
        else:
            d.placement[n] = q

    def _pick_element(self, n):
        self.element = n
        self.refresh()

    def _try_plan(self, n, q, rebuild=False):
        """Use the plan if the antenna can be built with it, else give the reason (the box shows it)."""
        d = self.p.design
        old = deepcopy(d.placement)
        self._keep_plan(n, q)
        try:
            d.model()
        except ValueError as e:
            d.placement = old
            return str(e)
        self._edited(rebuild)
        return None

    def _place(self, n, side, k, v):
        q = self._plan(n)
        (q[side] if side else q)[k] = v
        return self._try_plan(n, q)

    def _angle(self, n, k, v):
        """A whole element's angle. The first time, ask whether it turns whole or both halves change alike."""
        q = self._plan(n)
        try:
            new = P.evaluate(v, self._known())
        except ValueError as e:
            return str(e)
        if q["mode"] == "" and new != 0:
            how = self._ask_how(n)
            if how is None:
                QTimer.singleShot(0, self.refresh)                     # put the box back as it was
                return None
            if how == "halves":
                q["mode"] = "halves"
                if k == "turn":
                    q["left"]["sweep"] = q["right"]["sweep"] = v
                else:                                                  # both ends up by the angle: tips up, that is droop of minus it
                    q["left"]["droop"] = q["right"]["droop"] = f"{-new:g}" if Formula.BARE.fullmatch(v) else f"-({v})"
                return self._try_plan(n, q, True)
            q["mode"] = "whole"
        q[k] = v
        return self._try_plan(n, q, q["mode"] == "whole" and n not in self.p.design.placement)

    def _ask_how(self, n):
        """'halves', 'whole' or None (cancelled)."""
        b = QMessageBox(QMessageBox.Icon.Question, "Change the angle", f"{n}: should both halves change alike, or the whole wire turn on its centre?\n\n"
                        "Both halves alike splits it into two halves on a short centre piece. Each half then has its own length and angles from the centre.", parent=self)
        halves = b.addButton("Both halves alike", QMessageBox.ButtonRole.AcceptRole)
        whole = b.addButton("Turn the whole wire", QMessageBox.ButtonRole.AcceptRole)
        b.addButton(QMessageBox.StandardButton.Cancel)
        b.exec()
        return "halves" if b.clickedButton() is halves else "whole" if b.clickedButton() is whole else None

    def _split(self, n):
        q = self._plan(n)
        q["mode"] = "halves"
        why = self._try_plan(n, q, True)
        if why:
            self.app.say(why, True)

    def _join(self, n):
        q = plan_default()
        q["slide"] = self._plan(n)["slide"]
        why = self._try_plan(n, q, True)
        if why:
            self.app.say(why, True)

    def _band(self):
        here = bands.at(self.p.design.freq)
        rows = [("None chosen" if not here else bands.title(here[0]), None)]
        for s in bands.services():
            rows += [(bands.title(b), (b["low"] + b["high"]) / 2) for b in bands.table() if b["service"] == s]
        w = Choice(rows, None, lambda v: v and self._set("freq", v, True))
        lim = "\n".join(f"{b['service']} {b['name']}: {b['limit']} ({b['source']})" for b in here[:4])
        w.setToolTip("US bands, read December 2026. Choosing one sets its middle.\n" + lim)
        return w

    def _known(self):
        return self.p.design.values()

    # ------------------------------------------------------------ changes
    def _edited(self, rebuild=False):
        self.changed()
        if rebuild:
            self.refresh()
        else:
            self.later.start()

    def _set(self, k, v, rebuild=False):
        setattr(self.p.design, k, v)
        self._edited(rebuild or k == "freq")

    def _param(self, k, text):
        d = self.p.design
        old = d.params[k]
        d.params[k] = text
        try:
            d.values()
        except ValueError as e:
            d.params[k] = old
            return str(e)
        try:
            d.model()                                      # sizes that fit no antenna, such as tubes longer than their element
        except ValueError as e:
            d.params[k] = old
            try:
                d.model()
            except ValueError:                             # it was already wrong: take the change, which may be the cure
                d.params[k] = text
                self._edited()
                return None
            return str(e)
        self._edited()

    def _add_value(self):
        n, ok = QInputDialog.getText(self, "Add a value", "Name (letters, digits and _):")
        n = n.strip()
        if not ok:
            return
        if not n.isidentifier() or n in self.p.design.values():
            self.app.say("The name must be new, and made of letters, digits and _", True)
            return
        self.p.design.params[n] = "1 m"
        self._edited(True)

    def _drop_value(self):
        d = self.p.design
        n, ok = QInputDialog.getItem(self, "Remove a value", "Value:", list(d.params), 0, False)
        if ok:
            old = d.params.pop(n)
            try:
                d.model()
            except ValueError as e:
                d.params[n] = old
                self.app.say(f"{n} is still in use: {e}", True)
            self._edited(True)

    def _choose(self, i):
        self.p.current, self.fit = i, True
        self._edited(True)

    def _new(self):
        m = QMenu(self)
        for g, ks in GROUPS:
            s = m.addMenu(g)
            for k in ks:
                a = s.addAction(TEMPLATES[k].title, lambda k=k: self._start(k))
                a.setToolTip(TEMPLATES[k].about)
            s.setToolTipsVisible(True)
        m.addAction("Own wires", lambda: self._start("own"))
        m.exec(self.cursor().pos())

    # ------------------------------------------------------------ the assistant
    def _assist_toggle(self):
        self.assist = not getattr(self, "assist", False)
        self.refresh()

    def _assistant(self, p):
        w = self.wish = getattr(self, "wish", None) or wizard.Wish.of("local")
        p.head("Assistant: what is it for?")
        p.field("Purpose", Choice([(v[0], k) for k, v in wizard.PURPOSES.items()], w.purpose, self._purpose))
        styles = [("Suggest styles for me", "")] + [(TEMPLATES[k].title, k) for _, ks in GROUPS for k in ks]
        p.field("Style", Choice(styles, w.style, lambda v: self._wish("style", v)))
        p.field("Frequency", Number(w.freq, "MHz", 1e-6, .003, 300_000, 6, .05, lambda v: self._wish("freq", v)))
        p.field("Power", Number(w.power, "W", 1, 1e-3, 2e6, 3, 10, lambda v: self._wish("power", v)))
        ft = self.app.unit == "ft"
        r = Number(w.range, "mi" if ft else "km", 1 / 1609.344 if ft else .001, 0, 40000, 2, 1, lambda v: self._wish("range", v))
        r.setToolTip("How far it must reach; 0: no goal. Above 30 MHz it is checked over level ground; below, the sky decides, see Band conditions")
        p.field("Must reach", r)
        p.field("Room sideways", self.metres(w.wide, lambda v: self._wish("wide", v), 0, 1e4, "Widest it may be; 0: no limit"))
        p.field("Highest allowed", self.metres(w.top, lambda v: self._wish("top", v), 0, 1e4, "Tallest point allowed, such as a rule or a roof; 0: no limit"))
        p.add(button("Suggest" if not w.style else "Work out the sizes", self._suggest, "Solves each style with the wire solver: a few seconds", True))
        for o in getattr(self, "offers", [])[:6]:
            if o.get("gain") is None:
                p.add(label(f"{o['title']}: " + "; ".join(o["notes"]), "muted"))
                continue
            h = o["height"]
            t = (f"{o['title']}: {o['gain']:.1f} dBi, SWR {o['swr']:.1f}, {self.length(o['wide'])} wide, {self.length(o['deep'])} deep, {self.length(o['tall'])} tall. "
                 f"Height: ideal {self.length(h['ideal'])}" + (f", best within your limit {self.length(h['best'])}" if h["limited"] else "") + ". " + h["why"]
                 + (". " + "; ".join(o["notes"]) if o["notes"] else "") + ("" if o["fits"] else ". DOES NOT FIT"))
            p.add(label(t, None if o["fits"] else "warn"), button(f"Make this {o['title']}", lambda k=o["kind"], h=h: self._make(k, h), "Adds it as a new antenna, sized and tuned"))

    def _purpose(self, k):
        self.wish = wizard.Wish.of(k, power=self.wish.power, wide=self.wish.wide, top=self.wish.top, style=self.wish.style)
        self.offers = []
        self.refresh()

    def _wish(self, k, v):
        setattr(self.wish, k, v)
        self.offers = []
        if k == "style":
            self.refresh()

    def _suggest(self):
        w = deepcopy(self.wish)

        def done(x):
            self.offers = x
            self.refresh()
        self.run.start(lambda pr, st: wizard.suggest(w, pr, st), done, "Trying the styles")

    def _make(self, kind, h):
        w = deepcopy(self.wish)

        def done(x):
            d, said = x
            if d.ground != "free" and h["best"]:
                d.height = f"{h['best']:.4g} m"
            self.p.designs.append(d)
            self._choose(len(self.p.designs) - 1)
            self.app.say(f"{d.name}: " + ("; ".join(said) or "made from the template") + f". Height {self.length(h['best'])}: {h['why']}")
        self.run.start(lambda pr, st: wizard.build(w, kind, pr, st), done, "Sizing and tuning")

    def _start(self, kind):
        f = 28.5e6 if kind == "phased_yagi" else self.p.design.freq
        d = Design.new(kind, f) if kind != "own" else Design("Own wires", "own", f, rows=[["Wire 1", "0", "-0.239 * wavelength", "0", "0", "0.239 * wavelength", "0", "1 mm", "Copper", ""]], feeds=[[0, .5, 1.0, 0.0]])
        d.power = self.p.design.power
        self.p.designs.append(d)
        self._choose(len(self.p.designs) - 1)

    def _more(self):
        m = QMenu(self)
        m.addAction("Rename", self._rename)
        m.addAction("Copy", self._copy)
        a = m.addAction("Delete", self._delete)
        a.setEnabled(len(self.p.designs) > 1)
        m.addSeparator()
        m.addAction("Import a NEC file", self._import)
        m.addAction("Export a NEC file", self._export)
        m.addAction("Save the pattern as CSV", self._save_pattern).setEnabled(self.result is not None)
        m.exec(self.cursor().pos())

    def _rename(self):
        n, ok = QInputDialog.getText(self, "Rename", "Name:", QLineEdit.EchoMode.Normal, self.p.design.name)
        if ok and n.strip():
            self.p.design.name = n.strip()
            self._edited(True)

    def _copy(self):
        d = deepcopy(self.p.design)
        d.name += " copy"
        self.p.designs.append(d)
        self._choose(len(self.p.designs) - 1)

    def _delete(self):
        i = self.p.current
        self.p.designs.pop(i)
        for s in [*self.p.lab["sources"], self.p.station]:
            s["design"] = max(0, s["design"] - (s["design"] >= i))
        self._choose(max(0, i - 1))

    def _own(self):
        self.p.designs[self.p.current] = self.p.design.to_own()
        self._edited(True)

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import a NEC file", documents(), "NEC files (*.nec *.inp *.txt)")
        if not path:
            return
        from pathlib import Path
        try:
            d, notes = nec.from_nec(Path(path).read_text(encoding="latin-1"), Path(path).stem)
        except (ValueError, OSError) as e:
            self.app.say(str(e), True)
            return
        self.p.designs.append(d)
        self._choose(len(self.p.designs) - 1)
        self.app.say(". ".join(notes) or f"{d.name} was read")

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export a NEC file", documents(self.p.design.name + ".nec"), "NEC files (*.nec)")
        if path:
            self.app.guard(lambda: open(path, "w", encoding="ascii", errors="replace").write(nec.to_nec(self.p.design)), f"Saved {path}")

    def _save_pattern(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save the pattern", documents(self.p.design.name + " pattern.csv"), "CSV (*.csv)")
        if path:
            r = self.result
            T, F = np.meshgrid(90 - r.theta, r.phi, indexing="ij")
            self.app.guard(lambda: np.savetxt(path, np.c_[T.ravel(), F.ravel(), r.gain.ravel(), r.gain_v.ravel(), r.gain_h.ravel()], "%.6g", ",", header="elevation_deg,azimuth_deg,gain_dbi,vertical_dbi,horizontal_dbi", comments=""), f"Saved {path}")

    # ------------------------------------------------------------ the wire table
    def _fill_table(self):
        d, t = self.p.design, self.table
        self.wire_box.setVisible(d.kind == "own")
        if d.kind != "own":
            return
        self.filling = True
        t.setRowCount(len(d.rows))
        for i, r in enumerate(d.rows):
            r += [""] * (len(WIRE_HEAD) - len(r))
            for j, v in enumerate(r):
                if j == 8:
                    t.setCellWidget(i, j, Choice(metals(), v, lambda m, i=i: self._cell_set(i, 8, m)))
                else:
                    t.setItem(i, j, QTableWidgetItem(str(v)))
        self.filling = False

    def _cell(self, i, j):
        if not self.filling and self.table.item(i, j) is not None:
            self._cell_set(i, j, self.table.item(i, j).text())

    def _cell_set(self, i, j, v):
        self.p.design.rows[i][j] = v
        self.changed()
        self.later.start()

    def _add_wire(self):
        d = self.p.design
        try:
            x = max(max(w.a[0], w.b[0]) for w in d._own(d.values()).wires)            # clear of the others, in front of them
        except ValueError:
            x = 0.0
        x = f"{x + .05 * C0 / d.freq:.4g}"
        half = f"{.2 * C0 / d.freq:.4g}"
        d.rows.append([f"Wire {len(d.rows) + 1}", x, "-" + half, "0", x, half, "0", "1 mm", "Copper", ""])
        self._edited(True)

    def _copy_wire(self):
        i = self.table.currentRow()
        if i >= 0:
            self.p.design.rows.append(list(self.p.design.rows[i]))
            self._edited(True)

    def _delete_wire(self):
        d = self.p.design
        for i in sorted({x.row() for x in self.table.selectedIndexes()}, reverse=True):
            d.rows.pop(i)
            for rows in (d.feeds, d.loads):
                rows[:] = [[x[0] - (x[0] > i), *x[1:]] for x in rows if x[0] != i]
            d.lines[:] = [[x[0] - (x[0] > i), x[1] - (x[1] > i), *x[2:]] for x in d.lines if i not in x[:2]]
        self._edited(True)

    # ------------------------------------------------------------ solving
    def solve(self):
        d = deepcopy(self.p.design)

        def work(progress, stop):
            m = d.model()
            r = nec.of(d)
            progress(.2)
            f = d.freq * np.linspace(.94, 1.06, 61)
            z = nec.sweep(d, f, lambda x: progress(.2 + .8 * x), stop)
            return d, m, r, f, z
        self.run.start(work, self._solved, "Solving the antenna", self._failed)

    def _failed(self, text):
        if text:
            self.notes.setText(text + ". The pictures show the last antenna that could be solved")

    def _solved(self, out):
        d, self.model, self.result, f, z = out
        r = self.result
        self.facts = q = nec.facts(r)
        self.swept = f, z, d.z0
        s = nec.swr(z, d.z0)
        b = nec.band(f, s)
        self.app.results[d.name] = r
        w = [f"Gain {q['gain']:.2f} dBi ({q['gain'] - 2.15:.2f} dBd), strongest {q['elevation']:.0f}° above the horizon" if r.ground != "free" or q["elevation"] else f"Gain {q['gain']:.2f} dBi ({q['gain'] - 2.15:.2f} dBd)",
             f"Impedance {r.z[0].real:.1f} {'+' if r.z[0].imag >= 0 else '−'} j{abs(r.z[0].imag):.1f} Ω, SWR {r.swr:.2f} against {d.z0:g} Ω"]
        if len(r.z) > 1:
            w[1] += "\nOther feeds: " + ", ".join(f"{x.real:.1f} {'+' if x.imag >= 0 else '−'} j{abs(x.imag):.1f} Ω" for x in r.z[1:])
        if q["front_back"] > .5:
            w.append(f"Front to back {q['front_back']:.1f} dB, front to rear {q['front_rear']:.1f} dB")
        w.append("Beam " + ", ".join(f"{v:.0f}° {t}" for v, t in ((q["width_az"], "wide"), (q["width_el"], "high")) if v) if q["width_az"] or q["width_el"] else "No beam: it sends nearly alike in all directions of its strongest cut")
        w.append(f"SWR below 2 from {b[0] / 1e6:.4g} to {b[1] / 1e6:.4g} MHz ({(b[1] - b[0]) / 1e3:,.0f} kHz)" + (", or wider" if b[0] <= f[0] or b[1] >= f[-1] else "") if b else "SWR stays above 2 within 6% of this frequency")
        w.append(f"{r.efficiency:.0%} of the power is radiated" + (" into the sky; the rest warms the ground and the wires" if r.ground == "real" else ""))
        w.append(f"{d.power:g} W into it is {d.power * 10 ** (q['gain'] / 10):.4g} W EIRP, {d.power * 10 ** ((q['gain'] - 2.15) / 10):.4g} W ERP")
        e = bands.exempt_distance(d.freq, d.power * 10 ** ((q["gain"] - 2.15) / 10))
        if e:
            w.append(f"Beyond {self.length(e[0])}, US rules ask for no exposure study of a fixed station of this ERP ({e[1].split(',')[0]})")
        self.numbers.setText("\n".join(w))
        notes = list(r.notes)
        lim = bands.amateur_power(d.freq)
        if lim:
            have = d.power if lim[1] != "radiated" else d.power * 10 ** ((q["gain"] - (0 if "EIRP" in lim[2] else 2.15)) / 10)
            if have > lim[0]:
                notes.append(f"More than the amateur limit of {lim[0]:g} {lim[2]}")
        self.notes.setText("\n".join(notes))
        self.draw()
        self._plots(d)
        self._matching(d)

    def _plots(self, d):
        az, el = common.cuts(self.result, self.facts)
        A, E = [(d.name, *az, "s1", False)], [(d.name, *el, "s1", False)]
        f, z, z0 = self.swept
        mhz = f / 1e6
        S = [("SWR now", np.minimum(nec.swr(z, z0), 10), "s1", False)]
        for k, (n, r, q, (f2, z2, r0)) in enumerate(self.keep[-3:]):
            a, e = common.cuts(r, q)
            c = ("s2", "s3", "s4")[k]
            A.append((n, *a, c, True))
            E.append((n, *e, c, True))
            S.append((n, np.interp(mhz, f2 / 1e6, np.minimum(nec.swr(z2, r0), 10), np.nan, np.nan), c, True))
        top = float(np.ceil(max(np.max(x[2]) for x in A + E) / 2) * 2)
        self.az.set(A, top)
        self.el.set(E, top)
        self.swr.set(mhz, S, "Frequency, MHz", "SWR", 1, min(10, max(3, float(np.nanmax(S[0][1])))), level=(2, "SWR 2"))
        self.swr.mark = self.ohm.mark = d.freq / 1e6
        self.ohm.set(mhz, [("Resistance", z.real, "s1", False), ("Reactance", z.imag, "s2", True)], "Frequency, MHz", "Ω", level=(0, ""))
        sm = [("Now", f, z, z0, "s1", False)]
        for k, (n, r, q, (f2, z2, r0)) in enumerate(self.keep[-3:]):
            sm.append((n, f2, z2, z0, ("s2", "s3", "s4")[k], True))       # kept results, against today's Z0, so they compare
        self.smith.set(sm, d.freq)

    def _matching(self, d):
        z = complex(self.result.z[0])
        if self.result.swr < 1.1:
            self.match.setText(f"None needed: the SWR against {d.z0:g} Ω is {self.result.swr:.2f}")
            return
        out = []
        if abs(z) > 3 * 50 or abs(z) < 50 / 3:
            n, s = station.transformer(z, 50.0)
            if n > 1:
                out.append(f"To 50 Ω: a {n:g}:1 transformer leaves an SWR of {s:.1f}")
        for k in station.l_networks(z, 50.0, d.freq)[:4]:
            t = station.stresses(k, z, d.freq, d.power)
            out.append(f"To 50 Ω: {k['text']}. At {d.power:g} W: {max(t['series_volts'], t['shunt_volts']):,.0f} V peak, {max(t['series_amps'], t['shunt_amps']):.1f} A")
        self.match.setText("\n\n".join(out))

    # ------------------------------------------------------------ the picture
    def draw(self):
        if self.model is None:
            return
        v, m, r = self.view, self.model, self.result
        lo, hi = m.extent()
        mid, size = (lo + hi) / 2, float(np.linalg.norm(hi - lo))
        common.antenna(v, "ant", m, r)
        v.remove("grid", "ground")
        if r.ground != "free":
            common.grid(v, max(size * 2, hi[2] * 1.5))
        if self.show_pattern:
            common.pattern(v, "pattern", r, mid if r.ground == "free" else (mid[0], mid[1], 0), max(size, 1e-3) * (.75 if r.ground == "free" else 1.0), self.opacity, self.span)
        else:
            v.remove("pattern")
        q = self.facts
        a, t = np.radians(q["phi"]), np.radians(q["theta"])
        u = np.array([np.sin(t) * np.cos(a), np.sin(t) * np.sin(a), np.cos(t)])
        base = mid if r.ground == "free" else np.array([mid[0], mid[1], 0])
        # A solid arrow in a colour no part of the antenna has, lifted clear of the wires and past their front, so it never
        # lines up with the boom or an element and is never read as part of the antenna
        ends = np.array([q for w in m.wires for q in (w.a, w.b)], float)
        up = np.array([0, 0, 1.0]) - u * u[2]
        if np.linalg.norm(up) < .3:                        # pointing up or down: lift it sideways
            up = np.array([1.0, 0, 0]) - u * u[0]
        up /= np.linalg.norm(up)
        s = max(size, 1e-3)
        start = base + u * (max(float(np.max((ends - base) @ u)), 0.0) + s * .15) + up * (max(float(np.max((ends - base) @ up)), 0.0) + s * .35)
        common.pointer(v, "strongest", start, u * s * .22, "s4")
        v.label("strongest_text", start + u * s * .22, "Strongest direction", "s4", 11)
        v.corner_text("tl", f"{self.p.design.name}   {q['gain']:.1f} dBi")
        v.corner_text("bl", "Wire colour: current, from grey (none) to orange (most). Pink dot: feed point. Purple arrow: strongest direction")
        if self.fit:
            v.look(base, size * 3.2)
            self.fit = False
        v.redraw()

    def _pattern_on(self, on):
        self.show_pattern = on
        self.draw()

    def _span(self, x):
        self.span = float(x)
        self.span_text.setText(f"{x} dB shown")
        self.draw()

    def _opacity(self, x):
        self.opacity = x / 100
        a = self.view.actors.get("pattern")
        if a is not None:
            a.GetProperty().SetOpacity(self.opacity)
            self.view.redraw()

    def _hold(self):
        if self.result is not None:
            self.keep.append((f"Kept {len(self.keep) + 1}", self.result, self.facts, self.swept))
            self.refresh()

    def _forget(self):
        self.keep = []
        self.refresh()

    def _tune(self, name, goal):
        d = deepcopy(self.p.design)

        def done(out):
            new, q = out
            self.p.designs[self.p.current] = new
            self.app.say(f"{name} is now {q['value']:.6g}: {q['z'].real:.1f} {'+' if q['z'].imag >= 0 else '−'} j{abs(q['z'].imag):.1f} Ω, SWR {q['swr']:.2f}")
            self._edited(True)
        self.run.start(lambda p, s: nec.tune(d, name, goal, p, s), done, "Tuning")
