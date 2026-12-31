"""Antenna Lab: antennas, walls and cages in a room, and the electric and magnetic fields they make there."""
from __future__ import annotations

import json
from collections import OrderedDict
from copy import deepcopy

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QInputDialog, QSlider

from .. import bands, cloud, fields, nec, results, shielding
from ..const import C0
from ..materials import library
from ..project import _plain
from . import common, plots, theme
from .common import Later, Tab
from .plots import Scale, XYPlot
from .view3d import View3D
from .widgets import Choice, Number, button, check, documents, label, row

PLANES = ["Level", "Upright, along x", "Upright, along y"]
LAYERS = (("E", "Electric field", "V/m"), ("H", "Magnetic field", "A/m"), ("S", "Power flow", "W/m²"), ("gain", "Reinforced or cancelled", "dB"))
HUES = dict(E=["#0b2a4a", "#1b64be", "#338ced", "#9ed0ff", "#ffffff"], H=["#3a1503", "#a5400c", "#e76624", "#ffb877", "#ffffff"], S=["#032b22", "#007a60", "#00a888", "#7fe3cc", "#ffffff"])
SPAN = 50.0                                                # dB from the strongest colour to the weakest


def kinds():
    """Every wall type: the lab's own, the house parts (floors, ceilings, roofs, siding) and fences of obstacles.py, and the shields."""
    from .. import obstacles
    return obstacles.walls() + shielding.shields()[0]


KEEP = 8                                               # solved antennas kept, so switching back is quick


class LabTab(Tab):
    title = "Antenna Lab"

    def make_middle(self):
        self.view = View3D()
        self.view.grab_mouse = self._mouse
        self.view.clicked.connect(self._click)
        return self.view

    def __init__(self, app):
        super().__init__(app)
        self.solved = OrderedDict()                        # design as text -> (Model, Result): the last few only, or every edit would be kept
        self.parts, self.key, self.want, self.grid = {}, {}, None, None
        self.sel, self.drawing, self.start, self.fit, self.phase = 0, False, None, True, 0.0
        self.later = Later(self, self.solve, 300)
        self.clock = QTimer(self)
        self.clock.setInterval(60)
        self.clock.timeout.connect(self._tick)
        self.cl = dict(what="S", show=[True, True, True], span=30.0, step=10, shells=None, about="")
        self.cloud_text = label("", "muted")
        self.cloud_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.scales = {k: Scale() for k, _, _ in LAYERS}
        self.scale_names = {k: label(f"{n}, {u}", "muted") for k, n, u in LAYERS}
        self.info = label("")
        self.warn = label("", "warn")
        self.wall_text = label("", "muted")
        self.loss_f, self.loss_a, self.along = XYPlot(190), XYPlot(170), XYPlot(190)
        for x in (self.info, self.wall_text):
            x.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        s = self.side
        s.head("Probes")
        s.add(self.info, self.warn)
        s.head("Colours")
        for k, _, _ in LAYERS:
            s.add(self.scale_names[k], self.scales[k])
        s.head("Field clouds")
        s.add(self.cloud_text)
        s.head("Along the middle of the picture")
        s.add(self.along)
        s.head("Through the chosen wall")
        s.add(self.wall_text, self.loss_f, self.loss_a)

    # ------------------------------------------------------------ controls
    def refresh(self):
        p, lab = self.panel, self.p.lab
        p.reset()
        self.sel = min(self.sel, max(len(self.p.walls) - 1, 0))
        p.head("Antennas in the room")
        for i, s in enumerate(lab["sources"]):
            s["design"] = min(s["design"], len(self.p.designs) - 1)
            p.add(row(check("", s["on"], lambda v, s=s: self._put(s, "on", v), "Switch this antenna on or off" + (". It is the antenna chosen in every tab" if i == 0 else "")), Choice([(d.name, k) for k, d in enumerate(self.p.designs)], s["design"], lambda v, s=s: self._put(s, "design", v))))
            p.field("x, y", row(self.metres(s["x"], lambda v, s=s: self._put(s, "x", v)), self.metres(s["y"], lambda v, s=s: self._put(s, "y", v))))
            if self.p.designs[s["design"]].ground == "free":
                p.field("Height", self.metres(s["z"], lambda v, s=s: self._put(s, "z", v)))
            p.field("Turned", Number(s["turn"], "°", 1, -360, 360, 1, 5, lambda v, s=s: self._put(s, "turn", v)))
            w = Number(s["power"], "W", 1, 0, 2e6, 4, 1, lambda v, s=s: self._put(s, "power", v, False))
            w.setToolTip("Power into the antenna, after its feed line")
            p.field("Power", w)
            w = Number(s["phase"], "°", 1, -3600, 3600, 1, 15, lambda v, s=s: self._put(s, "phase", v, False))
            w.setToolTip("Shifts this antenna's wave against the others. A delay of one whole wave is 360°")
            p.field("Phase", w)
            if len(lab["sources"]) > 1:
                p.add(button("Remove this antenna", lambda i=i: self._drop(lab["sources"], i)))
        p.add(button("Add an antenna", self._add_source, "Antennas on one frequency add as waves; on different ones, as powers"))
        p.head("Walls")
        p.add(row(button("Draw a wall", self._draw_on, "Then drag on the floor. Esc stops", checkable=True), button("Add...", self._add_wall, "A wall in front, a room, or a closed box round the antenna"), stretch=True))
        self.draw_b = p.box.itemAt(p.box.count() - 2).widget().layout().itemAt(0).widget()
        self.draw_b.setChecked(self.drawing)
        p.add(check("Count waves bounced once off the walls", lab["bounces"], lambda v: self._put(lab, "bounces", v)))
        if self.p.walls:
            w = self.p.walls[self.sel]
            p.add(Choice([(f"{i + 1}. {x.name}" + ("" if x.on else " (off)"), i) for i, x in enumerate(self.p.walls)], self.sel, self._pick))
            p.add(check("This wall is there", w.on, lambda v: self._wall("on", v), "Switch off to see the room without it"))
            ks = kinds()
            own = None if w.kind.name in [k.name for k in ks] else w.kind.name
            p.field("Made of", Choice([(k.name, k.name) for k in ks] + ([(own, own)] if own else []), w.kind.name, self._kind))
            for i, x in enumerate(w.kind.layers):
                self._layer(p, w, i, x)
            p.add(row(button("Add a layer", lambda: self._layers(w, lambda L: L.append(["layer", "Plasterboard (ITU)", .0125]))), button("Add a mesh", lambda: self._layers(w, lambda L: L.append(["mesh", "Copper", .0005, .01]))), stretch=True))
            for k, t in (("a", "From" if not w.level else "Corner"), ("b", "To" if not w.level else "Other corner")):
                q = getattr(w, k)
                p.field(t, row(self.metres(q[0], lambda v, k=k: self._end(k, 0, v)), self.metres(q[1], lambda v, k=k: self._end(k, 1, v))))
            p.field("Foot" if not w.level else "Height", self.metres(w.base, lambda v: self._wall("base", v)))
            if not w.level:
                p.field("Height", self.metres(w.height, lambda v: self._wall("height", max(v, .01))))
                for i, o in enumerate(w.openings):
                    p.field(f"Opening {i + 1}: from start, up", row(self.metres(o[0], lambda v, i=i: self._open(i, 0, v)), self.metres(o[1], lambda v, i=i: self._open(i, 1, v))))
                    p.field("Width, height", row(self.metres(o[2], lambda v, i=i: self._open(i, 2, v)), self.metres(o[3], lambda v, i=i: self._open(i, 3, v))))
                    p.add(button("Close this opening", lambda i=i: self._drop(w.openings, i)))
                p.add(row(button("Door", lambda: self._hole(.9, 2.0, 0.0)), button("Window", lambda: self._hole(1.2, 1.2, .9)), button("Gap", lambda: self._hole(.1, w.height, 0.0)), stretch=True))
            p.add(row(button("Copy", self._copy_wall), button("Delete", lambda: self._drop(self.p.walls, self.sel)), button("Delete all", self._clear), stretch=True))
        p.head("Picture")
        v = lab["view"]
        p.field("Plane", Choice(PLANES, v["plane"], lambda x: (self._put(v, "plane", x), self.refresh())))
        p.field("At height" if v["plane"] == "Level" else "At y" if v["plane"] == PLANES[1] else "At x", self.metres(v["at"], lambda x: self._put(v, "at", x)))
        p.field("Size", self.metres(v["size"], lambda x: self._put(v, "size", max(x, .05)), .05))
        p.field("Detail", Choice([("Quick", 45), ("Normal", 70), ("Fine", 120)], v["detail"], lambda x: self._put(v, "detail", x)))
        for k, n, u in LAYERS:
            s = QSlider(Qt.Orientation.Horizontal)
            s.setRange(5, 100)
            s.setValue(int(100 * lab["opacity"][k]))
            s.setToolTip("How solid it is drawn")
            s.valueChanged.connect(lambda x, k=k: self._opacity(k, x / 100))
            s.sliderReleased.connect(self.changed)
            p.add(row(check(n, lab["show"][k], lambda x, k=k: self._show(k, x), {"gain": "Where waves on one frequency add up (blue) or cancel (orange), against the same waves added as powers"}.get(k)), s))
        p.add(check("Show the waves moving", lab["show"]["wave"], lambda x: self._show("wave", x), "The fields at one moment of the cycle, running through it"))
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(0, 360)
        s.valueChanged.connect(self._phase)
        p.field("Moment of the cycle", s)
        p.head("Probes")
        for i, q in enumerate(lab["probes"]):
            p.field(f"Probe {i + 1}", row(*[self.metres(q[j], lambda x, i=i, j=j: self._probe(i, j, x)) for j in range(3)], button("×", lambda i=i: self._drop(lab["probes"], i), "Remove this probe")))
        p.add(button("Add a probe", lambda: (lab["probes"].append([1.0, 1.0, 1.5]), self._edited(True)), "Or click on the picture"))
        p.head("Field clouds")
        c = self.cl
        p.add(label("The field all round the first antenna that is on, as a field strength meter carried round it would find it, "
                    "in the three regions: reactive near, intermediate and far. Walls are not in it.", "muted"))
        p.field("Show", Choice([("Power flowing out (transmitting)", "S"), ("Electric field, E", "E"), ("Magnetic field, H", "H"),
                                ("Power taken in (receiving)", "A")], c["what"], lambda x: (c.update(what=x), self.draw_clouds())))
        p.add(row(*[check(n.split(" (")[0].replace(" field", ""), c["show"][i], lambda x, i=i: (c["show"].__setitem__(i, x), self.draw_clouds())) for i, n in enumerate(cloud.REGIONS)]))
        p.field("Detail", Choice([("Quick, 15°", 15), ("Normal, 10°", 10), ("Fine, 5°", 5)], c["step"], lambda x: c.update(step=x)))
        q = QSlider(Qt.Orientation.Horizontal)
        q.setRange(3, 60)
        q.setValue(int(c["span"]))
        q.setToolTip("How many dB below the strongest direction each cloud reaches. Fewer dB stretch the lobes, so the way it points at a distance stands out")
        q.valueChanged.connect(lambda x: (c.update(span=float(x)), self.draw_clouds()))
        p.field("Lobe scale", q)
        p.add(row(button("Work out the clouds", self._clouds, "Fields over three spheres round the antenna; a few seconds", True),
                  *([button("Hide them", lambda: (c.update(shells=None), self.draw_clouds()))] if c["shells"] else []), stretch=True))
        p.add(row(*([button("Save for the map", self._save_results, "Pattern, clouds and the design, as an .antresult file the Coverage Map can use")] if c.get("pattern") is not None else []),
                  button("Open saved clouds", self._open_results, "Clouds saved from this lab, by this program on another computer"), stretch=True))
        if len([1 for w in self.p.walls if w.kind.layers and w.kind.layers[0][0] == "mesh"]) >= 5:
            p.add(button("Solve the cage wire by wire", self._cage, "Works out the first antenna inside a box of real wires of this mesh, with the wire solver. Slow for fine mesh"))
        self._through()
        self.later.start()
        self.draw_room()

    def _layer(self, p, w, i, x):
        names = [n for n, m in library().items() if m.sigma and not m.is_pec] if x[0] == "mesh" else list(library())

        def put(k, v):
            self._layers(w, lambda L: L[i].__setitem__(k, v), False)
        mm = [Number(x[2] if x[0] == "layer" else 2 * x[2], "mm", 1000, .0001, 1e5, 4, .5, lambda v: put(2, v if x[0] == "layer" else v / 2))]
        mm[0].setToolTip("Thickness" if x[0] == "layer" else "Thickness of the wires")
        if x[0] == "mesh":
            mm.append(Number(x[3], "mm", 1000, .01, 1e4, 3, .5, lambda v: put(3, v)))
            mm[1].setToolTip("From wire to wire")
        p.field(f"Layer {i + 1}" if x[0] == "layer" else f"Mesh {i + 1}", Choice(names, x[1], lambda v: put(1, v)))
        p.field("Thickness" if x[0] == "layer" else "Wire, spacing", row(*mm, button("×", lambda: self._layers(w, lambda L: L.pop(i)), "Remove this layer")))

    # ------------------------------------------------------------ changes
    def _edited(self, rebuild=False):
        self.changed()
        if rebuild:
            self.refresh()
        else:
            self.draw_room()
            self._through()
            self.later.start()

    def _put(self, d, k, v, again=True):
        d[k] = v
        if k == "design" and self.p.lab["sources"] and d is self.p.lab["sources"][0]:
            self.p.current, self.fit = v, True             # the first antenna is the one every tab shows
        if k == "design":
            self._edited(True)
        elif again:
            self._edited()
        else:                                              # power and phase only mix the answers again
            self.changed()
            self.mix()

    def _drop(self, rows, i):
        rows.pop(i)
        self._edited(True)

    def _add_source(self):
        self.p.lab["sources"].append({**deepcopy(self.p.lab["sources"][-1]), "y": self.p.lab["sources"][-1]["y"] + 1.0})
        self._edited(True)

    def _pick(self, i):
        self.sel = i
        self.refresh()

    def _wall(self, k, v):
        setattr(self.p.walls[self.sel], k, v)
        self._edited()

    def _kind(self, name):
        k = next((k for k in kinds() if k.name == name), None)
        if k:
            self.p.walls[self.sel].kind = deepcopy(k)
            self._edited(True)

    def _layers(self, w, fn, rebuild=True):
        k = deepcopy(w.kind)
        fn(k.layers)
        if not k.layers:
            return
        if not k.name.startswith("Own"):
            k.name = "Own: " + k.name
        w.kind = k
        self._edited(rebuild)

    def _end(self, k, j, v):
        q = list(getattr(self.p.walls[self.sel], k))
        q[j] = v
        self._wall(k, tuple(q))

    def _open(self, i, j, v):
        self.p.walls[self.sel].openings[i][j] = v
        self._edited()

    def _hole(self, w, h, z):
        W = self.p.walls[self.sel]
        L = float(np.hypot(*np.subtract(W.b[:2], W.a[:2])))
        W.openings.append([round(max(0, (L - w) / 2), 3), z, min(w, L), min(h, W.height)])
        self._edited(True)

    def _copy_wall(self):
        w = deepcopy(self.p.walls[self.sel])
        w.a, w.b = tuple(np.add(w.a[:2], (.5, 0)).tolist()), tuple(np.add(w.b[:2], (.5, 0)).tolist())
        self.p.walls.append(w)
        self.sel = len(self.p.walls) - 1
        self._edited(True)

    def _clear(self):
        self.p.walls.clear()
        self._edited(True)

    def _add_wall(self):
        what, ok = QInputDialog.getItem(self, "Add walls", "What:", ["One wall in front of the antenna", "A room round the antenna", "A closed box (Faraday cage) round the antenna"], 0, False)
        if not ok:
            return
        kind, ok = QInputDialog.getItem(self, "Add walls", "Made of:", [k.name for k in kinds()], len(shielding.PRESETS) + 2 if "box" in what else 0, False)
        if not ok:
            return
        k = next(deepcopy(x) for x in kinds() if x.name == kind)
        s = self.p.lab["sources"][0]
        lo, hi = self._size(s)
        x, y = s["x"], s["y"]
        if "One" in what:
            g = max(1.0, hi[0] + .5)
            self.p.walls.append(fields.Wall((x + g, y - 2.0), (x + g, y + 2.0), 2.5, 0.0, k, name=kind))
        else:
            box = "box" in what
            m = .3 if box else 1.5
            size = np.maximum(np.ceil((hi - lo + 2 * m) * 10) / 10, .4 if box else 2.5)
            z0 = max(0.0, s["z"] + lo[2] - m) if box and self.p.designs[s["design"]].ground == "free" else 0.0
            top = max(s["z"] + hi[2] + m - z0, .4) if box else max(2.5, s["z"] + hi[2] + .3)
            self.p.walls += fields.box((float(size[0]), float(size[1]), float(top)), k, (x + (lo[0] + hi[0]) / 2, y + (lo[1] + hi[1]) / 2), float(z0), box or False)
        self.sel = len(self.p.walls) - 1
        self._edited(True)

    def _size(self, s):
        try:
            return self.p.designs[s["design"]].model(False).extent()
        except ValueError:
            return np.array([-.5] * 3), np.array([.5] * 3)

    def _probe(self, i, j, v):
        self.p.lab["probes"][i][j] = v
        self._edited()

    def _show(self, k, v):
        self.p.lab["show"][k] = v
        self.changed()
        self.clock.start() if self.p.lab["show"]["wave"] and self.isVisible() else self.clock.stop()
        self.draw_fields()

    def _opacity(self, k, v):
        self.p.lab["opacity"][k] = v
        a = self.view.actors.get("field_" + k)
        if a is not None:
            a.GetProperty().SetOpacity(v)
            self.view.redraw()

    def _phase(self, v):
        self.phase = float(v)
        if self.p.lab["show"]["wave"]:
            self.clock.stop()
            self.draw_fields()

    def _tick(self):
        if not self.isVisible():
            return
        self.phase = (self.phase + 12) % 360
        self.draw_fields()

    def hideEvent(self, e):
        self.clock.stop()
        super().hideEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        if self.p.lab["show"]["wave"]:
            self.clock.start()

    # ------------------------------------------------------------ the mouse
    def _floor(self, pos):
        o, d = self.view.ray(pos)
        if abs(d[2]) < 1e-6:
            return None
        t = -o[2] / d[2]
        return None if t <= 0 else np.round((o + d * t)[:2], 2)

    def _draw_on(self):
        self.drawing = self.draw_b.isChecked()
        self.app.say("Drag on the floor to draw a wall" if self.drawing else "Ready")

    def _mouse(self, kind, pos, buttons, mods):
        if not self.drawing:
            return False
        q = self._floor(pos)
        if kind == "press" and buttons & Qt.MouseButton.LeftButton and q is not None:
            self.start = q
            return True
        if self.start is None:
            return False
        if kind == "move" and q is not None:
            self.view.lines("new_wall", np.array([[*self.start, 0], [*q, 0], [*q, 2.5], [*self.start, 2.5]]), [[0, 1], [1, 2], [2, 3], [3, 0]], "pick", 3, front=True)
            self.view.label("new_length", (*q, 0), self.length(float(np.hypot(*(q - self.start)))))
            self.view.redraw()
            return True
        if kind == "release":
            a, self.start = self.start, None
            self.view.remove("new_wall", "new_length")
            if q is not None and np.hypot(*(q - a)) > .05:
                k = self.p.walls[self.sel].kind if self.p.walls else shielding.PRESETS[0]
                self.p.walls.append(fields.Wall(tuple(a.tolist()), tuple(q.tolist()), 2.5, 0.0, deepcopy(k), name=f"Wall {len(self.p.walls) + 1}"))
                self.sel = len(self.p.walls) - 1
                self._edited(True)
            return True
        return False

    def _click(self, pos, mods):
        """A click puts a probe on the picture."""
        if self.drawing:
            return
        o, d = self.view.ray(pos)
        v = self.p.lab["view"]
        ax = {"Level": 2, PLANES[1]: 1, PLANES[2]: 0}[v["plane"]]
        if abs(d[ax]) < 1e-9 or (t := (v["at"] - o[ax]) / d[ax]) <= 0:
            return
        q = np.round(o + d * t, 2)
        if np.abs(np.delete(q - self._centre(), ax)).max() <= v["size"]:
            self.p.lab["probes"].append([float(x) for x in q])
            self._edited(True)

    # ------------------------------------------------------------ the work
    def _centre(self):
        on = [s for s in self.p.lab["sources"]] or [dict(x=0, y=0, z=1.5)]
        return np.array([np.mean([s["x"] for s in on]), np.mean([s["y"] for s in on]), on[0]["z"]], float)

    def _points(self):
        v = self.p.lab["view"]
        n, c, h = int(v["detail"]), self._centre(), v["size"]
        g = np.linspace(-h, h, n)
        a, b = np.meshgrid(g, g)
        if v["plane"] == "Level":
            P = np.c_[a.ravel() + c[0], b.ravel() + c[1], np.full(n * n, v["at"])]
        else:
            up = np.linspace(0, 2 * h, n) if c[2] < h else g + c[2]
            b = np.repeat(up[:, None], n, 1)
            P = np.c_[a.ravel() + c[0], np.full(n * n, v["at"]), b.ravel()] if v["plane"] == PLANES[1] else np.c_[np.full(n * n, v["at"]), a.ravel() + c[1], b.ravel()]
        return P, n

    def solve(self):
        """Only what changed is worked out again: each antenna's answer is kept for its place, the walls and the points."""
        lab = deepcopy(self.p.lab)
        designs, walls = deepcopy(self.p.designs), deepcopy(self.p.walls)
        P, n = self._points()
        Q = np.concatenate([P, np.array(lab["probes"], float).reshape(-1, 3)])
        keep, solved = dict(self.parts), self.solved

        def work(progress, stop):
            room = json.dumps([[w.to_dict() for w in walls if w.on], lab["bounces"], lab["view"], lab["probes"], self_centre], default=_plain)
            out, srcs = {}, []
            on = [i for i, s in enumerate(lab["sources"]) if s["on"]]
            for j, i in enumerate(on):
                s, d = lab["sources"][i], designs[lab["sources"][i]["design"]]
                d.power = 1.0
                t = json.dumps({k: v for k, v in d.to_dict().items() if k not in ("name", "power")}, default=_plain)
                if t not in solved:
                    m = d.model()
                    solved[t] = m, nec.solve(m, d.freq, d.ground, d.earth, 1.0, d.z0)
                    while len(solved) > KEEP:
                        solved.popitem(last=False)
                solved.move_to_end(t)
                m, r = solved[t]
                grounded = d.ground != "free"
                src = fields.Source.of(r, (s["x"], s["y"], 0.0 if grounded else s["z"]), s["turn"], split=2, name=d.name)
                if grounded:                               # the ground is a mirror: the image's current runs the other way along it
                    im = src.mirrored(np.zeros(3), np.array([0, 0, 1.0]))
                    src = fields.Source(np.r_[src.pos, im.pos], np.r_[src.dl, -im.dl], src.freq, src.name, src.size)
                srcs.append(src)
                key = t + room + json.dumps([s["x"], s["y"], s["z"], s["turn"]])
                out[i] = keep[i] if i in keep and keep[i][0] == key else (key, d.freq, [(nm, e.astype(np.complex64), h.astype(np.complex64)) for nm, e, h in fields.parts(
                    src, Q, walls, lab["bounces"], lambda x: progress((j + x) / len(on)), stop)], m, r)
                if grounded:
                    for _, e, h in out[i][2]:
                        e[Q[:, 2] < 0], h[Q[:, 2] < 0] = 0, 0
            notes = fields.notes(srcs, walls)
            for s in srcs:
                for w in walls:
                    if w.on:
                        _, nn = shielding.respond(w.kind, s.freq)
                        notes += [x for x in nn if x not in notes]
            return out, P, n, lab, notes
        self_centre = self._centre().tolist()
        self.run.start(work, self._solved, "Working out the fields", lambda t: t and self.warn.setText(t + ". The picture shows the last room that could be worked out"))

    def _solved(self, out):
        self.parts, self.grid, self.n, self.used, self.about = out
        self.mix()

    def mix(self):
        """Put the antennas together at their present power and phase: needs no new field calculation."""
        if self.grid is None or not self.parts:
            self.field = None
            self.view.remove("field_")
            self.draw_room()
            return
        C, names = [], []
        for i, (_, f, parts, _, _) in self.parts.items():
            if i >= len(self.p.lab["sources"]):
                continue
            s = self.p.lab["sources"][i]
            k = np.sqrt(max(s["power"], 0)) * np.exp(1j * np.radians(s["phase"]))
            C += [(f, e * k, h * k) for _, e, h in parts]
            names += [(i, n) for n, _, _ in parts]
        self.field = fields.total(C)
        self.freqs = sorted({f for f, _, _ in C})
        self.direct = fields.total([c for c, (_, n) in zip(C, names) if n == "Direct"])
        self._report()
        self.draw_fields()
        self.draw_room()

    def _report(self):
        F, N = self.field, self.n ** 2
        t = []
        for i, q in enumerate(self.used["probes"]):
            k = N + i
            e, h = F.e[k], F.h[k]
            s = float(np.linalg.norm(F.s[k]))
            t.append(f"Probe {i + 1}: E {e:.3g} V/m, H {h:.3g} A/m, {e / max(h, 1e-30):.0f} Ω\n  power flow {s:.3g} W/m², {'+' if F.gain[k] >= 0 else '−'}{abs(F.gain[k]):.1f} dB from waves meeting")
            share = [bands.exposure_share(f, a[k], b[k], s) for f, a, b in F.groups]
            if share and all(x is not None for x in share):
                t.append(f"  {float(sum(share)):.1%} of the US exposure limit for the public (continuous sending)")
        if len(self.used["probes"]) > 1:
            a, b = F.e[N], F.e[N + 1]
            t.append(f"Probe 2 against probe 1: {20 * np.log10(max(b, 1e-30) / max(a, 1e-30)):.1f} dB")
        self.info.setText("\n".join(t) or "Click on the picture to put a probe there")
        w = list(self.about)
        if F.mixed:
            w.append("The antennas use different frequencies, so their powers are added, not their waves")
        self.warn.setText("\n".join(w))
        n, m = self.n, self.n // 2
        E = F.e[:N].reshape(n, n)[m]
        ax = 1 if self.used["view"]["plane"] == PLANES[2] else 0
        x = self.grid.reshape(n, n, 3)[m, :, ax]
        ft = 1 / .3048 if self.app.unit == "ft" else 1
        H = F.h[:N].reshape(n, n)[m] * 376.73
        self.along.set(x * ft, [("E", 20 * np.log10(np.maximum(E, 1e-12)), "s1", False), ("H × 377 Ω", 20 * np.log10(np.maximum(H, 1e-12)), "s2", True)],
                       f"{'y' if ax else 'x'}, {'ft' if ft > 1 else 'm'}", "dB over 1 V/m", floor=70)

    def _cage(self):
        s = self.p.lab["sources"][0]
        d, W = deepcopy(self.p.designs[s["design"]]), [w for w in self.p.walls if w.kind.layers[0][0] == "mesh"]
        P = np.array([q for w in W for q in ((*w.a[:2], w.base), (*w.b[:2], w.base + (0 if w.level else w.height)))])
        lo, hi = P.min(0), P.max(0)
        _, mat, r, sp = W[0].kind.layers[0]
        far = np.array([[(lo[0] + hi[0]) / 2 + 10 * C0 / d.freq * np.cos(a), (lo[1] + hi[1]) / 2 + 10 * C0 / d.freq * np.sin(a), s["z"]] for a in np.arange(12) * np.pi / 6])

        def work(progress, stop):
            if d.ground != "free":
                raise ValueError("The cage can be solved only round an antenna in free space")
            m = d.model()
            bare = nec.solve(m, d.freq, power=1.0)
            c = fields.cage(deepcopy(m), hi - lo, sp, r, (lo + hi) / 2 - (s["x"], s["y"], s["z"]), mat)
            progress(.1)
            full = nec.solve(c, d.freq, power=1.0)
            at = far - (s["x"], s["y"], s["z"])
            e0, e1 = [np.linalg.norm(fields.parts(fields.Source.of(x), at)[0][1], axis=1) for x in (bare, full)]
            return bare, full, 20 * np.log10(np.sqrt((e0 ** 2).mean() / (e1 ** 2).mean()) * np.abs(full.amps).max() / np.abs(bare.amps).max())

        def done(q):
            b, f, drop = q
            self.warn.setText(f"Cage of {len(f.pos) - len(b.pos):,} wires: {drop:.1f} dB less field outside for the same current in the antenna. The antenna's impedance "
                              f"goes from {b.z[0].real:.1f} {b.z[0].imag:+.1f}j to {f.z[0].real:.3g} {f.z[0].imag:+.1f}j Ω")
        self.run.start(work, done, "Solving the cage")

    def _through(self):
        """Loss of the chosen wall against frequency and angle."""
        if not self.p.walls:
            self.wall_text.setText("There is no wall yet")
            for q in (self.loss_f, self.loss_a):
                q.hide()
            return
        w = self.p.walls[self.sel].kind
        f0 = self.p.designs[self.p.lab["sources"][0]["design"]].freq
        F = f0 * np.geomspace(.1, 10, 61)
        L = []
        for f in F:
            try:
                L.append(shielding.budget(w, f)[0]["loss_db"])
            except ValueError:
                L.append(np.nan)
        try:
            b, notes = shielding.budget(w, f0)
            text = f"{w.name} at {f0 / 1e6:.6g} MHz, square on: {min(b['loss_db'], 200):.1f} dB lost. {b['passed']:.1%} passes, {b['back']:.1%} bounces back, {b['absorbed']:.1%} is absorbed"
            if b["loss_db"] > 120:
                text += ". In a real room, seams, doors and cables leak far more than this"
            s = self.p.walls[self.sel]
            c, _, _, n, _, _ = s.frame()
            q = self.p.lab["sources"][0]
            far = max(abs(float((np.array([q["x"], q["y"], q["z"]]) - c) @ n)), .01)
            if far < C0 / f0 / 6 and any(x[0] == "mesh" or library()[x[1]].sigma for x in w.layers):
                e, h = shielding.near_shielding(w, f0, far)
                text += f". This close ({self.length(far)}) to a small source: about {min(e, 200):.0f} dB for its electric field and {min(h, 200):.0f} dB for its magnetic field"
            a = np.linspace(0, 85, 40)
            r, _ = shielding.respond(w, f0, a)
            self.loss_a.set(a, [(n, np.minimum(-shielding.db(r[k][1]), 200), c, dd) for n, k, c, dd in (("E along the wall", "TE", "s1", False), ("E towards the wall", "TM", "s2", True))], "Angle from square on, degrees", "dB lost")
            self.loss_a.show()
        except ValueError as e:
            text = str(e)
            self.loss_a.hide()
        self.wall_text.setText(text)
        x = np.log10(F / 1e6)
        self.loss_f.set(x, [("Loss", np.minimum(L, 200), "s1", False)], "Frequency, powers of ten of MHz", "dB lost, square on")
        self.loss_f.mark = float(np.log10(f0 / 1e6))
        self.loss_f.show()

    # ------------------------------------------------------------ the picture
    def draw_room(self):
        v = self.view
        v.remove("wall", "edge", "ant", "probe", "plabel")
        size = self.p.lab["view"]["size"]
        common.grid(v, size)
        for i, w in enumerate(self.p.walls):
            if not w.on:
                continue
            try:
                p, a, b, n, L, H = w.frame()
            except ValueError:
                continue
            xs = sorted({0.0, L, *(min(max(q, 0), L) for o in w.openings for q in (o[0], o[0] + o[2]))})
            zs = sorted({0.0, H, *(min(max(q, 0), H) for o in w.openings for q in (o[1], o[1] + o[3]))})
            V, F = [], []
            for x0, x1 in zip(xs, xs[1:]):
                for z0, z1 in zip(zs, zs[1:]):
                    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
                    if any(o[0] < cx < o[0] + o[2] and o[1] < cz < o[1] + o[3] for o in w.openings):
                        continue
                    k = len(V)
                    V += [p + a * x + b * z for x, z in ((x0, z0), (x1, z0), (x1, z1), (x0, z1))]
                    F += [[k, k + 1, k + 2], [k, k + 2, k + 3]]
            if not F:
                continue
            chosen = i == self.sel
            v.mesh(f"wall{i}", np.array(V), np.array(F), "pick" if chosen else "mesh", opacity=.16 if w.level else .28)
            c = np.array([p, p + a * L, p + a * L + b * H, p + b * H])
            v.lines(f"edge{i}", c, [[0, 1], [1, 2], [2, 3], [3, 0]], "pick" if chosen else "edge", 2)
        for i, s in enumerate(self.p.lab["sources"]):
            if not s["on"]:
                continue
            d = self.p.designs[min(s["design"], len(self.p.designs) - 1)]
            at = (s["x"], s["y"], 0.0 if d.ground != "free" else s["z"])
            try:
                common.antenna(v, f"ant{i}", d.model(), None, at, s["turn"])
            except ValueError as e:
                self.app.say(f"{d.name}: {e}", True)
        q = self.p.lab["probes"]
        if q:
            v.points("probe", np.array(q, float), "s5", 10)
            for i, x in enumerate(q):
                v.label(f"plabel{i}", x, str(i + 1))
        if self.fit:
            v.look((*self._centre()[:2], 1.0), size * 3.2, -60, 35)
            self.fit = False
        v.redraw()

    # ------------------------------------------------------------ field clouds
    def _clouds(self):
        lab = self.p.lab
        on = [x for x in lab["sources"] if x["on"]]
        if not on:
            self.app.say("Switch an antenna on first", True)
            return
        s, d = dict(on[0]), deepcopy(self.p.designs[on[0]["design"]])
        step = self.cl["step"]

        def work(progress, stop):
            power = d.power
            d.power = 1.0
            m = d.model()
            r = nec.solve(m, d.freq, d.ground, d.earth, 1.0, d.z0, 5)           # with its pattern, so the map can use it
            grounded = d.ground != "free"
            src = fields.Source.of(r, (s["x"], s["y"], 0.0 if grounded else s["z"]), s["turn"], split=2, name=d.name)
            if grounded:
                im = src.mirrored(np.zeros(3), np.array([0, 0, 1.0]))
                src = fields.Source(np.r_[src.pos, im.pos], np.r_[src.dl, -im.dl], src.freq, src.name, src.size)
            lo, hi = m.extent()
            size = float(np.linalg.norm(hi - lo)) or C0 / d.freq / 2
            centre = (s["x"], s["y"], 0.0 if grounded else s["z"])
            return cloud.three(src, centre, size, step, grounded, progress, stop), centre, size, power, d.freq, d.name, r.power, r, d.to_dict()
        self.run.start(work, self._clouds_done, "Working out the field clouds")

    def _clouds_done(self, out):
        shells, centre, size, power, f, name, fed, r, design = out
        self.cl.update(pattern=r, design=design, name=name)
        k = power / max(fed, 1e-30)                          # solved for 1 W in; fields grow with the square root of power
        D = cloud.directivity(shells[2])
        t = [f"{name} at {power:g} W, {f / 1e6:.6g} MHz. Strongest direction, per region:"]
        for sh in shells:
            e, h, w = sh.e.max() * k ** .5, sh.h.max() * k ** .5, max(sh.s.max(), 0) * k
            t.append(f"{sh.name}, {self.length(sh.radius)} out: E {e:.3g} V/m ({cloud.dbuv(e):.0f} dBµV/m), H {h:.3g} A/m, power flow {w:.3g} W/m²")
        t.append(f"Receiving: up to {float(cloud.aperture(D.max(), f).max()):.3g} m² taken from a passing wave (directivity {D.max():.1f} dBi; "
                 "losses not counted). By reciprocity it has the shape of the far-field pattern.")
        t.append("In the reactive near field, E and H are not in step and their shapes differ: there a meter for E and one for H disagree, "
                 "and neither gives the power. Clouds are drawn one inside the other, not to scale; the distances are above.")
        self.cl.update(shells=shells, centre=np.array(centre, float), size=size, D=D, about="\n".join(t))
        self.draw_clouds()

    def _save_results(self):
        c = self.cl
        f, _ = QFileDialog.getSaveFileName(self, "Save the results", documents(c["name"] + results.SUFFIX), f"Antenna results (*{results.SUFFIX})")
        if f:
            results.save(f, name=c["name"], pattern=c["pattern"], shells=c["shells"], design=c["design"])
            self.app.say(f"Saved {f}. In Coverage Map: Use a saved pattern")

    def _open_results(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open saved results", documents(), f"Antenna results (*{results.SUFFIX})")
        if not f:
            return
        try:
            q = results.load(f)
        except ValueError as e:
            self.app.say(str(e), True)
            return
        if not q.get("shells"):
            self.app.say("That file holds no clouds", True)
            return
        sh = [cloud.Shell(**x) for x in q["shells"]]
        D = cloud.directivity(sh[2])
        self.cl.update(shells=sh, centre=np.zeros(3), size=float(sh[0].radius), D=D, pattern=q.get("pattern"), design=q.get("design"), name=q.get("name", "Saved"),
                       about=f"{q.get('name', 'Saved')}, opened from {f}. " + "; ".join(f"{x.name}: {self.length(x.radius)} out, E up to {x.e.max():.3g} V/m" for x in sh))
        self.draw_clouds()

    def draw_clouds(self):
        v, c = self.view, self.cl
        v.remove("cloud_")
        self.cloud_text.setText(c["about"] if c["shells"] else "")
        if not c["shells"]:
            v.redraw()
            return
        hues = (HUES["H"], HUES["S"], HUES["E"])            # orange, green, blue: near, intermediate, far; each also has its own size
        for i, sh in enumerate(c["shells"]):
            if not c["show"][i] or c["what"] == "A" and i < 2:
                continue
            level = c["D"] - c["D"].max() if c["what"] == "A" else sh.level("S" if c["what"] == "A" else c["what"])
            common.lobes(v, f"cloud_{i}", level, sh.theta, sh.phi, c["centre"], c["size"] * (.6 + .5 * i), c["span"], .35 + .1 * i, hues[i])
        v.corner_text("tr", "Clouds: orange inside = reactive near, green = intermediate, blue outside = far" + (". Receiving: far field only" if c["what"] == "A" else ""))
        v.redraw()

    def draw_fields(self):
        v, show, op = self.view, self.p.lab["show"], self.p.lab["opacity"]
        v.remove("field_")
        for k, _, _ in LAYERS:
            self.scales[k].setVisible(False)
            self.scale_names[k].setVisible(False)
        if getattr(self, "field", None) is None or self.grid is None:
            v.redraw()
            return
        F, n, N = self.field, self.n, self.n ** 2
        i = (np.arange(n - 1)[:, None] * n + np.arange(n - 1)).ravel()
        tri = np.concatenate([np.c_[i, i + 1, i + n + 1], np.c_[i, i + n + 1, i + n]])
        ax = {"Level": 2, PLANES[1]: 1, PLANES[2]: 0}[self.used["view"]["plane"]]
        lift = np.eye(3)[ax] * self.used["view"]["size"] * .004
        order = 0
        for k, name, unit in LAYERS:
            if not show[k]:
                continue
            if k == "gain":
                x = np.clip(F.gain[:N] / 12, -1, 1)
                rgb = plots.two_sided(x)
                stops, text = plots.POLES[theme.name()], ["−12 dB", "0", "+12 dB"]
            elif show["wave"] and k in "EH":
                vec = (F.E if k == "E" else F.H)[:N]
                c = int(np.argmax((np.abs(vec) ** 2).clip(0, np.percentile(np.abs(vec) ** 2, 98)).sum(0)))
                y = (vec[:, c] * np.exp(1j * np.radians(self.phase))).real
                top = np.percentile(np.abs(vec[:, c]), 97) or 1e-30
                x = np.arcsinh(y / top * 10) / np.arcsinh(10)
                rgb = plots.two_sided(np.clip(x, -1, 1))
                stops, text = plots.POLES[theme.name()], [f"−{top:.3g}", f"{unit}, along {'xyz'[c]}", f"+{top:.3g}"]
            else:
                a = dict(E=F.e, H=F.h, S=np.linalg.norm(F.s, axis=1))[k][:N]
                g = (10 if k == "S" else 20) * np.log10(np.maximum(a, 1e-30))
                top = np.percentile(g, 99.7)
                x = np.clip((g - top + SPAN) / SPAN, 0, 1)
                rgb = plots._mix(HUES[k], x)
                stops = HUES[k]
                text = [f"{10 ** ((top - q) / (10 if k == 'S' else 20)):.2g}" for q in (SPAN, SPAN / 2, 0)]
            order += 1
            v.mesh("field_" + k, self.grid + lift * order, tri, rgb=rgb, opacity=op[k], smooth=True, light=False)
            self.scales[k].set(stops, text)
            self.scales[k].setVisible(True)
            self.scale_names[k].setVisible(True)
        if show["S"]:
            q = np.arange(0, N, max(1, n // 14) * n)[:, None] + np.arange(0, n, max(1, n // 14))
            q = q.ravel()
            s = F.s[q]
            L = np.linalg.norm(s, axis=1, keepdims=True)
            common.arrows(v, "field_way", self.grid[q] + lift * 5, s / np.maximum(L, 1e-30) * self.used["view"]["size"] / 12, "text", 1, .7)
        v.corner_text("bl", "Left click: put a probe. Right drag: turn. Wheel: zoom")
        v.corner_text("tl", f"{' and '.join(f'{f / 1e6:.6g} MHz' for f in self.freqs)}" + (f", moment {self.phase:.0f}° of the cycle" if show["wave"] else ""))
        v.redraw()
