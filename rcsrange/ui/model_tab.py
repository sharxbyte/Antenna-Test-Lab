"""Model tab: the shape, and the layers that cover it."""
from __future__ import annotations

import time
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QIcon, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout, QInputDialog, QLineEdit,
                               QListWidget, QMessageBox, QSizePolicy, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import cad, design, flight, hot, loadtime, looks, openings, parts, presets, sparam, surfaces
from ..const import C0
from ..materials import AIR, PEC, THERMAL, films, import_table
from ..model import (IMPORT_TYPES, KNOWN_UNIT, PRINTED, SHAPES, UNITS, Model, real_scale, scale_words, Surface, areas, both_faces, both_moves, both_nodes, patches, edge_chain, face_geometry,
                     find_symmetry, finer, import_apart, import_model, join_parts, merge_close, mirror_half, morph, new_shape, put_inside, refine, repair,
                     round_edges, sharp_edges, solid_of, split_at_mirror, tidy, tile_map, whole_parts, FRONTS, FrontUnsure, facing)
from ..openings import body_of, build as cut_openings, painted, scaled, through, turned
from ..project import load_skin, save_skin, under_water
from ..rcs import Body, best_direction, dbsm, direction, scatter
from ..stack import LEFT_OUT, Layer, Stack, flat_response, preset_stacks, rozanov_thickness
from ..tile import METHODS, N, PATTERNS, formula_heights, interfaces, pattern_heights, raw_heights, shared_tile, suggest_tile
from . import keys, shape_tools, theme
from .choosing import SHAPES as OUTLINES, Choosing
from .openings_panel import Openings
from .dialogs import DesignDialog, DesignResults, MaterialDialog, PresetDialog, StackPlots, TouchstoneDialog
from .view3d import View3D
from .widgets import Brush, Choice, Number, Panel, Tabs, TileCanvas, button, check, documents, free_name, height_image, label, projects, remember, row

NAMES = {"cut-off pyramids": "Pyramids, cut off", "random": "Random, repeating", "rough": "Rough surface"}
SHORT = {"cut-off pyramids": "Cut-off", "image": "Image…"}                   # under the pictures of the patterns
SKIN, SKINS = "Stealth skin presets (*.rcsskin)", "Stealth Skins"         # the files, and their folder among the projects
PART_COLOURS = {"Window": ("s1", "blue"), "Intake": ("s3", "green"), "Exhaust": ("s2", "orange"), "Control surface": ("s4", "purple"), "Intake cover": ("s5", "yellow")}
LOOKS = direction(np.arange(0, 360, 15.0) + .7, 0)       # for the quick figure while dragging


THERMAL_WORDS = {n: (words, unit) for n, words, unit in THERMAL.values() if n not in ("density", "emissivity", "conductivity_ratio", "permittivity_ratio")}


class ModelTab(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.mid = None
        self.mode = "Face"
        self.nodes, self.faces, self.edges = set(), set(), set()
        self.show_plane = None
        self.reach = 0.0
        self.rigid = self.even_mesh = self.live = False
        self.quick = None
        self.stack_i, self.layer_i = 0, None
        self._tile_sculpt_drafts = {}
        self.tile_apply_b = self.tile_discard_b = self.tile_clear_b = None
        self.tool, self.canvas = Brush(), None          # the sculpting tool, as the user set it, and the map it draws on
        self.detail = 0
        self.fast_height = 11000.0
        self.drag = None
        self.seam_pending = None
        self.seam_tolerance, self.seam_smooth = 8.0, False
        self.seam_round, self.seam_blend = False, None          # round fillet across the seam, and its width in m (None: 5% of the model)
        self._known, self._base = {}, None
        self.behind = False
        self.hot_at = None
        self.framed = None
        self.op = Openings(self)
        self.tools = shape_tools.Simplify(self)

        self.view = View3D()
        self.view.grab_mouse = self.mouse
        self.view.clicked.connect(self.on_click)
        self.view.lined.connect(self.on_line)
        self.view.hovered.connect(self.on_hover)
        self.view.left_drag = lambda: "turn" if self.m is None or self.tools.active() else "line" if self.op.sketch is not None or self.seam_pending is not None else "box"
        self.sel = Choosing(self)
        self.pick = Choice([], fn=self.open)
        self.modes = {m: button(m, lambda m=m: self.set_mode(m), checkable=True) for m in ("Node", "Edge", "Face", "Area")}
        self.modes["Edge"].setToolTip("A whole sharp edge, up to its corners")
        self.modes["Area"].setToolTip("A smooth patch, up to the next sharp edge")
        self.crease = None
        self.crease_w = Number(30, "°", 1, .5, 90, 1, 1, lambda v: self.set_crease(np.radians(v)))
        self.crease_w.setToolTip("An area ends at edges sharper than this. It is set from the model until you type a value. Shift+click chooses an area")
        self.behind_b = button("Through", self.flip_behind, "The outline also takes what is hidden behind the surface", checkable=True)
        self.outline_w = Choice(list(OUTLINES), fn=self.set_outline)
        self.outline_w.setToolTip("What a drag with the left button draws. The outline can be moved and resized until you press Enter")
        self.confirm_b = button("Confirm", self.sel.confirm, "Keeps the selection and takes the outline away (Enter). Esc goes back to what was chosen before", primary=True)
        self.confirm_b.hide()
        bar = row(label("Model", wrap=False), self.pick, label("Select", wrap=False), *self.modes.values(),
                  button("All", self.select_all), button("None", self.select_none), label("Area up to", wrap=False), self.crease_w,
                  label("Drag", wrap=False), self.outline_w, self.behind_b, self.confirm_b, stretch=True)
        bar.layout().setContentsMargins(10, 6, 10, 6)
        bar.setObjectName("panel")
        self.pick.setMinimumWidth(180)

        self.tabs = Tabs(["Manipulate", "Layers", "Symmetry", "Import"])
        self.tabs.changed.connect(self.on_tab)
        self.shape_panel = Panel()
        self.symmetry_panel, self.import_panel = Panel(), Panel()
        self.sandwich = Sandwich()
        self.sandwich.setMinimumHeight(230)
        self.sandwich.picked.connect(self.pick_layer)
        self.layer_top, self.layer_panel = Panel(), Panel()
        self.layer_top.setFixedHeight(96)
        self.section = Section()
        self.section.picked.connect(self.pick_layer)
        self.two = QStackedWidget()
        self.two.addWidget(self.sandwich)
        self.two.addWidget(self.section)
        self.cut = False
        layers = QWidget(objectName="panel")
        lv = QVBoxLayout(layers)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        lv.addWidget(self.layer_top)
        lv.addWidget(self.two, 4)
        lv.addWidget(keys.Hints(lambda: keys.hint("Select a layer: click")))
        lv.addWidget(self.layer_panel, 5)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.shape_panel)
        self.stack.addWidget(layers)
        self.stack.addWidget(self.symmetry_panel)
        self.stack.addWidget(self.import_panel)
        side = QWidget(objectName="panel")
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(0)
        sv.addWidget(self.tabs)
        sv.addWidget(self.stack, 1)
        side.setMinimumWidth(350)
        side.setMaximumWidth(900)
        left = QWidget()
        l2 = QVBoxLayout(left)
        l2.setContentsMargins(0, 0, 0, 0)
        l2.setSpacing(0)
        l2.addWidget(bar)
        l2.addWidget(self.view, 1)
        l2.addWidget(keys.Hints(lambda: keys.hint("Select: click (Ctrl adds, Shift takes the area)", "Select many: left drag, then Enter",
                                                  "Move: drag a selected node", "Menu: right-click", left="select")))
        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(side)
        sp.setStretchFactor(0, 1)
        sp.setSizes([980, 380])
        remember(sp, win.settings, "model")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(sp)

    @property
    def p(self):
        return self.win.p

    @property
    def m(self):
        return self.p.model(self.mid)

    # ------------------------------------------------------------ state
    def get_state(self):
        return dict(side=self.tabs.index(), model=self.mid, mode=self.mode, nodes=sorted(map(int, self.nodes)), reach=self.reach,
                    faces=sorted(map(int, self.faces)), edges=sorted([int(a), int(b)] for a, b in self.edges),
                    outline=self.view.shape, rigid=self.rigid, even=self.even_mesh, live=self.live, cut=self.cut, stack=self.stack_i, layer=self.layer_i, detail=self.detail, brush=asdict(self.tool),
                    camera=self.view.camera_state() if self.framed else None)

    def set_state(self, s):
        self.sel.drop()
        self.mid, self.mode = s.get("model"), s.get("mode", "Face")
        self.set_outline(s.get("outline", OUTLINES[0]))
        self.nodes, self.faces = set(s.get("nodes", [])), set(s.get("faces", []))
        self.edges = {tuple(e) for e in s.get("edges", [])}
        self.rigid, self.even_mesh, self.live, self.cut = (s.get(k, False) for k in ("rigid", "even", "live", "cut"))
        self.two.setCurrentIndex(int(self.cut))
        self.stack_i, self.layer_i = s.get("stack", 0), s.get("layer")
        self.detail, self.reach = s.get("detail", 0), s.get("reach", 0.0)
        if s.get("brush"):
            self.tool = Brush(**s["brush"])
        self.framed = None
        if s.get("camera"):
            self.view.set_camera(s["camera"])
            self.framed = self.mid
        self.tabs.set(s.get("side", 0))

    def refresh(self):
        self.view.restyle()
        if self.m is None and self.p.models:
            self.mid = self.p.models[0].id
        self.pick.fill([(m.name, m.id) for m in self.p.models] or [("No model yet", None)], self.mid)
        m = self.m
        if m is not None:
            self.nodes = {i for i in self.nodes if i < len(m.V)}
            self.faces = {i for i in self.faces if i < len(m.F)}
            self.edges = {e for e in self.edges if max(e) < len(m.V)}
            self.stack_i = min(self.stack_i, len(m.stacks) - 1)
            n = len(self.preview_stack().layers)
            if self.layer_i is not None and self.layer_i >= n:
                self.layer_i = n - 1 if n else None
            self.view.min_dist, self.view.max_dist = m.size() * .01, m.size() * 60
            if self.framed != self.mid:
                self.home()
        for k, b in self.modes.items():
            b.setChecked(k == self.mode)
        self.build()
        self.draw()

    def build(self):
        (self.build_shape, self.build_layers, self.build_symmetry, self.build_import)[self.tabs.index()]()

    def later(self):
        QTimer.singleShot(0, self.refresh)

    def on_tab(self, i):
        if i != 0:
            self.seam_pending = None
        self.stack.setCurrentIndex(i)
        if i == 1 and self.mode in ("Node", "Edge"):
            self.set_mode("Area")
        self.build()
        self.draw()

    def open(self, mid):
        if mid != self.mid and self.m is not None and not self.settle_draft():
            return
        if mid != self.mid:
            self.seam_pending = None
            self.sel.drop()
            self.mid, self.quick, self.crease = mid, None, None
            self.nodes, self.faces, self.edges = set(), set(), set()
            self.stack_i, self.layer_i, self.op.sel, self.op.sketch = 0, None, None, None
            self.later()

    def home(self):
        if self.m is not None:
            self.framed = self.mid
            self.view.look((self.m.V.min(0) + self.m.V.max(0)) / 2, self.m.size() * 2.1, -50, 28)

    def frame(self):
        m, s = self.m, self.picked_nodes()
        if m is not None and len(s):
            P = m.V[s]
            self.view.look_at(P.mean(0), max(np.linalg.norm(np.ptp(P, axis=0)) * 2.5, m.size() * .25))
        else:
            self.home()

    # ------------------------------------------------------------ undo inside this tab
    def activity(self):
        """What the open side tab is for. Symmetry set in Import is the same setting, so the two share their undo."""
        return ("Manipulate", "Layers", "Symmetry and Import", "Symmetry and Import")[self.tabs.index()]

    def own_steps(self, back=True):
        """Whether the open sketch or stack draft has a step of its own to take."""
        k = "past" if back else "future"
        if self.tabs.index() == 0 and self.op.sketch is not None:
            return bool(getattr(self.op, k))
        d = self._tile_sculpt_drafts.get((self.mid, self.stack_i)) if self.tabs.index() == 1 else None
        return bool(d and d[k])

    def own_step(self, back=True):
        """Undo or redo in the open sketch or stack draft. False: the step is the project's."""
        if self.tabs.index() == 0 and self.op.sketch is not None:
            return self.op.step(back)
        return self.tabs.index() == 1 and (back and self.drop_line() or self.draft_undo(back))

    def drop_line(self):
        """Forget a line begun on the sculpting map. True if there was one."""
        return self.canvas is not None and self.canvas.drop_line()

    def escape(self):
        if self.tabs.index() == 1 and self.drop_line():
            return
        if self.seam_pending is not None:
            self.seam_pending = None
            self.win.message("Seam drawing cancelled")
            self.build_shape()
        if self.op.sketch is not None:
            self.op.finish(False)
        if self.tools.active():
            self.tools.stop()
        if self.sel.before is not None:
            self.sel.cancel()
        else:
            self.select_none()

    def set_outline(self, k):
        self.view.shape = k if k in OUTLINES else OUTLINES[0]
        self.outline_w.fill(list(OUTLINES), self.view.shape)

    def flip_behind(self):
        self.behind = not self.behind
        self.behind_b.setChecked(self.behind)

    def known(self, name, fn):
        """A figure of the model on show that takes time to find, kept until its surface changes."""
        m, k = self.m, self._known
        if k.get("V") is not m.V or k.get("F") is not m.F or k.get("stack") is not m.face_stack or k.get("tags") is not m.tags:
            same = k.get("V") is m.V and k.get("F") is m.F
            k = self._known = dict({n: v for n, v in k.items() if n in ("surface", "closed", "sharp")} if same else {}, V=m.V, F=m.F, stack=m.face_stack, tags=m.tags)
        if name not in k:
            k[name] = fn(m)
        return k[name]

    # ------------------------------------------------------------ choosing nodes and faces
    def set_mode(self, k):
        self.seam_pending = None
        self.mode = k
        for n, b in self.modes.items():
            b.setChecked(n == k)
        self.select_none()

    def select_all(self):
        if self.m is not None:
            if self.mode == "Node":
                self.nodes = set(map(int, self.shown_nodes()))
            elif self.mode == "Edge":
                self.edges = {tuple(sorted(e)) for e in self.shown_edges().tolist()}
            else:
                self.faces = set(range(len(self.m.F)))
            self.selection_changed()

    def select_none(self):
        self.sel.drop()
        self.nodes, self.faces, self.edges = set(), set(), set()
        self.selection_changed()

    def selection_changed(self):
        # The stack on show stays while faces are chosen for it; "Show that stack" under Covering goes to theirs.
        QTimer.singleShot(0, self.build)
        self.draw()

    def picked_nodes(self):
        if self.m is None:
            return np.zeros(0, int)
        if self.mode == "Node":
            return np.array(sorted(self.nodes), int)
        if self.mode == "Edge":
            return np.unique(np.array(sorted(self.edges), int).reshape(-1, 2))
        return np.unique(self.m.F[sorted(self.faces)]) if self.faces else np.zeros(0, int)

    def shown_nodes(self):
        """Nodes that can be chosen: the real corners of a solid, or every node of a mesh."""
        return self.m.corners if self.m.cad else np.arange(len(self.m.V))

    def shown_edges(self):
        return self.m.wire[:, :2] if self.m.cad else self.known("sharp", sharp_edges)

    def patch(self):
        """Which smooth area every face belongs to, for choosing whole areas."""
        if self.crease is None:
            lab, k = self.known("patches", patches)
        else:
            k = self.crease
            lab = self.known(f"areas {k:.6f}", lambda m: areas(m, k))
        self.crease_w.set(np.degrees(k))
        return lab

    def set_crease(self, k):
        self.crease = k
        self.win.message(f"An area now ends at edges sharper than {np.degrees(k):.3g}°")

    def get_body(self):
        return self.known("surface", Surface)

    def node_at(self, pt):
        m, ids = self.m, self.shown_nodes()
        if not len(ids):
            return None
        if not m.cad:                                  # on a fine mesh: a corner of the face under the mouse
            f = self.face_at(pt)
            if f is not None:
                xy, _ = self.view.project(m.V[m.F[f]])
                d = np.hypot(xy[:, 0] - pt.x(), xy[:, 1] - pt.y())
                if d.min() < 14:
                    return int(m.F[f, np.argmin(d)])
        V = m.V[ids]
        xy, ok = self.view.project(V)
        d = np.where(ok, np.hypot(xy[:, 0] - pt.x(), xy[:, 1] - pt.y()), 1e9)
        c = np.argsort(d)[:12]
        c = c[d[c] < 14]
        if not len(c):
            return None
        eye = self.view.eye()
        r = np.linalg.norm(V[c] - eye, axis=1)
        return int(ids[c[np.argmin(r + d[c] * m.size() * 1e-3)]])    # the nearest to the eye wins

    def face_at(self, pt):
        o, d = self.view.ray(pt)
        h = int(self.get_body().hit(o[None], d[None])[0])
        return h if h >= 0 else None

    def edge_at(self, pt):
        """Node pairs of the sharp edge nearest to a widget position, up to its corners."""
        m = self.m
        e = self.shown_edges()
        if not len(e):
            return set()
        xy, ok = self.view.project(m.V)
        p = np.array([pt.x(), pt.y()])
        a, b = xy[e[:, 0]], xy[e[:, 1]]
        s = np.clip(((p - a) * (b - a)).sum(1) / np.maximum(((b - a) ** 2).sum(1), 1e-9), 0, 1)
        d = np.where(ok[e].all(1), np.linalg.norm(a + s[:, None] * (b - a) - p, axis=1), 1e9)
        c = np.argsort(d)[:12]
        c = c[d[c] < 10]
        if not len(c):
            return set()
        at = m.V[e[c, 0]] + s[c, None] * (m.V[e[c, 1]] - m.V[e[c, 0]])
        i = c[np.argmin(np.linalg.norm(at - self.view.eye(), axis=1) + d[c] * m.size() * 1e-3)]
        return {tuple(sorted(x)) for x in edge_chain(m, e[i]).tolist()}

    def seen(self, P):
        """Which points lie on the near side of the surface, and not behind another part of it."""
        s, size = self.get_body(), self.m.size()
        eye = np.broadcast_to(self.view.eye(), P.shape)
        d = P - eye
        r = np.linalg.norm(d, axis=1)
        d = d / r[:, None]
        h = s.hit(eye.copy(), d)
        n = s.n[h]
        with np.errstate(divide="ignore", invalid="ignore"):
            far = ((s.t[h, 0] - eye) * n).sum(1) / (d * n).sum(1)
        return (h < 0) | ~np.isfinite(far) | (far > r - 1e-3 * size)

    def within(self, loop):
        """What lies in an outline on the view: nodes, edges or faces, as the mode says."""
        m = self.m

        def held(P):
            xy, ok = self.view.project(P)
            ok &= (xy >= loop.min(0)).all(1) & (xy <= loop.max(0)).all(1)
            i = np.nonzero(ok)[0]
            hit = [openings.inside(loop, xy[i[k:k + 50_000]]) for k in range(0, len(i), 50_000)]
            return i[np.concatenate(hit)] if hit else i
        if self.mode == "Node":
            ids = self.shown_nodes()
            i = ids[held(m.V[ids])]
            return set(map(int, i if self.behind or not len(i) else i[self.seen(m.V[i])]))
        if self.mode == "Edge":
            e = self.shown_edges()
            i = held(m.V[e].mean(1)) if len(e) else np.zeros(0, int)
            i = i if self.behind or not len(i) else i[self.seen(m.V[e[i]].mean(1))]
            return {tuple(sorted(x)) for x in e[i].tolist()} if len(i) else set()
        s = self.get_body()
        c = s.t.mean(1)
        i = held(c)
        if not self.behind and len(i):
            front = ((c[i] - self.view.eye()) * s.n[i]).sum(1) < 0 if not s.open else np.ones(len(i), bool)
            i = i[front]
            i = i[self.seen(c[i])] if len(i) else i
        if len(i) and self.mode == "Area":
            lab = self.patch()
            i = np.nonzero(np.isin(lab, np.unique(lab[i])))[0]
        return set(whole_parts(m, i).tolist()) if len(i) else set()

    def choose(self, new, final=True):
        """final: False while an outline is still being pulled, so that only the view follows."""
        if self.mode == "Node":
            self.nodes = new
        elif self.mode == "Edge":
            self.edges = new
        else:
            self.faces = new
        self.selection_changed() if final else self.draw()

    def on_hover(self, pt):
        """Show which node or face a click would take."""
        m = self.m
        if m is None or self.tabs.index() or self.tools.active() or self.op.sketch is not None or self.mode not in ("Node", "Face") or len(m.F) > 2_000_000:
            at = None
        else:
            at = self.node_at(pt) if self.mode == "Node" else self.face_at(pt)
        if (self.mode, at) == self.hot_at:
            return
        self.hot_at = (self.mode, at)
        self.view.remove("h_")
        if at is not None and self.mode == "Node":
            self.view.points("h_node", m.V[[at]], "text", 12, round_=False)
        elif at is not None:
            f = m.F[whole_parts(m, [at])]
            self.view.mesh("h_face", m.V, f, "text", opacity=.35, light=False, over=True)
        self.view.redraw()

    def on_click(self, pt, mods):
        m = self.m
        if m is None or self.tools.active():
            return
        if self.op.sketch is not None:
            self.op.click(self.face_at(pt), pt)
            return
        self.sel.drop()
        area = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        more = area or bool(mods & Qt.KeyboardModifier.ControlModifier)
        if self.mode == "Node":
            i = self.node_at(pt)
            new, cur = ({i} if i is not None else set()), self.nodes
        elif self.mode == "Edge":
            new, cur = self.edge_at(pt), self.edges
        else:
            f = self.face_at(pt)
            self.op.sel = None
            self.op.click(f, pt)
            new, cur = (set() if f is None else set(map(int, whole_parts(m, [f])))), self.faces
            if f is not None and (self.mode == "Area" or area):
                lab = self.patch()
                new = set(map(int, np.nonzero(lab == lab[f])[0]))
        if more:
            new = cur - new if new and new <= cur else cur | new
        self.choose(new)

    def on_line(self, line):
        if self.seam_pending is not None:
            self.seam_drawn(line)
        elif self.op.sketch is not None:
            self.op.drawn(line)

    def start_seam(self):
        if self.m is None or len(self.faces) < 2:
            self.win.message("Select at least two adjacent faces before drawing a seam", "warn")
            return
        if self.m.mirror is not None:
            self.win.message("Turn symmetry off before drawing a dividing seam", "warn")
            return
        blend = (self.seam_blend or .05 * self.m.size()) if self.seam_round else None
        self.seam_pending = (np.array(sorted(self.faces), int), self.seam_tolerance, self.seam_smooth, blend)
        self.sel.drop()
        self.view.drop_box()
        self.win.message("Draw a seam from one edge of the selected area to another. Esc cancels.")

    def seam_drawn(self, line):
        faces, tolerance, smooth, blend = self.seam_pending
        self.seam_pending = None
        line = np.asarray(line, float)
        if smooth and len(line) > 2:
            for _ in range(2):
                line[1:-1] = (line[:-2] + 2 * line[1:-1] + line[2:]) / 4
        try:
            projected, _ = self.view.project(self.m.V)
            seam = parts.seam_edges(self.m, faces, projected, line, tolerance)
            before, result = self.m, []

            def divide(model, *_):
                new, triangles, moved = parts.divide_and_flatten(model, faces, seam, blend)
                result.append((triangles, moved))
                return new

            self.edit("Divide and flatten faces", divide, faces=faces)
            if self.m is not before and result:
                self.faces = set(map(int, parts.found(self.m, result[0][0])))
                self.selection_changed()
                how = "with a rounded seam" if blend else "with a sharp crease"
                self.win.message(f"Flattened two sections {how}; nodes moved by up to {result[0][1] * 1000:.3g} mm")
        except (ValueError, RuntimeError, ImportError) as e:
            self.win.message(str(e), "error")
        finally:
            self.build_shape()

    def mouse(self, kind, pt, buttons, mods):
        """Drag a point of the open sketch, or a selected node to bend the surface."""
        if self.op.sketch is not None:
            return self.m is not None and self.tabs.index() == 0 and not self.tools.active() and self.op.mouse(kind, pt, buttons, mods)
        if self.m is None or self.tabs.index() != 0 or self.mode != "Node" or self.tools.active():
            return False
        if kind == "press" and buttons & Qt.MouseButton.LeftButton and not mods:
            i = self.node_at(pt)
            if i is None or i not in self.nodes:
                return False
            if self.m.locked[i]:
                self.win.message("That node is locked", "warn")
                return True
            self.drag = dict(m=self.m, at=self.m.V[i], p0=pt, done=False, next=0.0, sel=self.picked_nodes(), whole=None)
            if self.m.features:                        # bend the body alone, and cut the openings again at the end
                from scipy.spatial import cKDTree
                b = body_of(self.m)
                d, j = cKDTree(b.V).query(self.m.V[self.drag["sel"]])
                if (d > 1e-6 * self.m.size()).any():
                    self.drag = None
                    self.win.message("That node belongs to an opening. Change the opening in its own settings", "warn")
                    return True
                self.drag.update(whole=self.m, m=b, sel=j)
            return True
        if self.drag and kind == "move":
            g = self.drag
            d = self.view.plane_move(g["p0"], pt, g["at"])
            new = morph(g["m"], g["sel"], d, self.reach, self.rigid)
            if not g["done"]:
                if g["m"].cad and not new.cad:
                    self.drag = None                   # the question takes the mouse, so the drag ends here
                    QTimer.singleShot(0, lambda: self.to_mesh(g["sel"]))
                    return True
                self.win.begin("Move nodes")
                g["done"] = True
            if g["m"].cad and not new.cad:             # past the point where its faces stay flat
                return True
            self.put(new)
            i, d = both_moves(g["m"], g["sel"], d)
            self.follow((g["m"].V[i] + d)[:len(g["sel"])])
            if self.live:
                self.quick_rcs(g)
            self.draw()
            return True
        if self.drag and kind == "release":
            g, self.drag = self.drag, None
            if g["done"] and self.even_mesh and not self.m.cad:
                self.put(self.keep_even(g["m"], self.m))
            if g["done"] and g["whole"] is not None:
                at = self.m.V[sorted(self.nodes)]
                try:
                    self.put(cut_openings(self.m, painted(g["whole"])))
                    self.follow(at)
                except ValueError as e:
                    self.put(g["whole"])
                    self.win.message(f"The node was put back: {e}", "error")
                    g["done"] = False
            if g["done"] and self.live:
                self.full_rcs()
            self.later()
            return True
        return False

    def follow(self, at):
        """Keep the moved nodes selected, whatever their new numbers are."""
        from scipy.spatial import cKDTree
        if self.mode == "Node" and (self.m.cad or self.m.features):
            d, i = cKDTree(self.m.V).query(at)
            self.nodes = set(map(int, i[d < 1e-5 * self.m.size()]))

    def to_mesh(self, nodes=()):
        """Turn a solid into a mesh, after asking."""
        m = self.m
        if m is not None and m.cad and self.may_lose_solid():
            at = m.V[np.asarray(nodes, int)]
            self.win.begin("Turn into a mesh")
            self.put(through(m, lambda b, *_: b.edited()))
            self.refresh()
            self.win.message("The model is a mesh now." + (" Drag the node again" if len(at) else ""))

    def may_lose_solid(self):
        b = QMessageBox.StandardButton
        return QMessageBox.question(self, "Turn the solid into a mesh?",
                                    "This edit cannot be made on a solid. The model would become a mesh of triangles: its faces would show their triangles, "
                                    "and later rounding would no longer be exact. Undo brings the solid back.", b.Ok | b.Cancel, b.Cancel) == b.Ok

    def keep_even(self, old, new):
        """Remesh after a move, to about the edge length the model had. Selected nodes stay selected."""
        from scipy.spatial import cKDTree
        t = old.V[old.F]
        edge = max(float(np.linalg.norm(t - np.roll(t, 1, 1), axis=2).mean()), old.size() / 300)
        sel = self.picked_nodes() if self.mode == "Node" else np.zeros(0, int)
        hold = new.locked.copy()
        hold[sel] = True
        out = tidy(replace(new, locked=hold), edge)
        if len(out.V) == len(new.V) and np.array_equal(out.F, new.F):
            return new
        at = cKDTree(out.V)
        lock = np.zeros(len(out.V), bool)
        if new.locked.any():
            lock[at.query(new.V[new.locked])[1]] = True
        self.nodes = set(map(int, at.query(new.V[sel])[1])) if len(sel) else set()
        self.faces, self.edges = set(), set()
        return replace(out, locked=lock)

    # ------------------------------------------------------------ RCS while dragging
    def quick_rcs(self, g):
        """Average over 24 directions, without bounces or relief, as often as the computer manages."""
        if time.monotonic() < g["next"]:
            return
        t0, m = time.monotonic(), self.m
        flat = [replace(s, layers=[replace(l, pattern="flat", sculpt=None) for l in s.layers]) for s in m.stacks]
        s = scatter(Body.of(replace(m, stacks=flat)), self.freq(), LOOKS, mats=self.p.mats(), bounces=False, edges=self.p.calc["edges"]).sigma.mean()
        g["next"] = time.monotonic() + 1.5 * (time.monotonic() - t0)
        self.quick = f"Quick RCS: {float(dbsm(s)):+.1f} dBsm average at {self.freq() / 1e9:.4g} GHz, seen level, no bounces"

    def full_rcs(self):
        if self.win.job:
            return
        q, mid, f = self.p.snapshot(), self.mid, self.freq()
        from ..sweep import over_frequency

        def done(r):
            if self.mid == mid:
                self.quick = f"RCS: {float(dbsm(r['sigma'].mean())):+.1f} dBsm average at {f / 1e9:.4g} GHz, seen level, full calculation"
                self.draw()
            self.win.message("RCS updated")
        self.win.start(lambda prog, stop: over_frequency(q, mid, [f], np.arange(0, 360, 3.0), progress=prog, stop=stop), done, "Calculating the RCS")

    # ------------------------------------------------------------ changing the model
    def mark_edges(self, kind):
        """Mark the selected edges as trailing edges ("tail"), as never trailing edges ("not"), or clear every mark (None).
        Kept in the model's airflow data as segments in metres (`wind.marked_tails`), one undo step."""
        m = self.m
        if m is None:
            return
        marks = dict((m.air or {}).get("edges") or {})
        if kind is None:
            marks = {}
        else:
            segs = [[m.V[a].tolist(), m.V[b].tolist()] for a, b in sorted(self.edges)]
            other = "not" if kind == "tail" else "tail"
            gone = {tuple(map(tuple, s)) for s in segs} | {tuple(map(tuple, s[::-1])) for s in segs}
            marks[other] = [s for s in marks.get(other, []) if tuple(map(tuple, s)) not in gone]
            marks[kind] = [s for s in marks.get(kind, []) if tuple(map(tuple, s)) not in gone] + segs
        self.win.begin({"tail": "Mark trailing edges", "not": "Mark edges as not trailing", None: "Clear edge marks"}[kind])
        self.put(replace(m, air={**(m.air or {}), "edges": marks}))
        n = len(marks.get("tail", [])), len(marks.get("not", []))
        self.win.message(f"{n[0]} edge pieces marked as trailing edges, {n[1]} as not" if any(n) else "Edge marks cleared")
        self.draw()

    def put(self, new):
        i = next(i for i, x in enumerate(self.p.models) if x.id == new.id)
        self.p.models[i] = new
        self.win.touch()

    def do(self, name, fn, clear=True):
        """Run one edit, with undo and a plain message if it cannot be done."""
        if self.m is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            new = fn(self.m)
        except (ValueError, RuntimeError, ImportError) as e:
            self.win.message(str(e), "error")
            return
        finally:
            QApplication.restoreOverrideCursor()
        if new is self.m:
            self.win.message("Nothing to change")
            return
        if self.m.cad and not new.cad and not self.may_lose_solid():
            self.win.message("Nothing was changed")
            return
        self.sel.drop()                                # whoever acts on a selection is content with it
        self.win.begin(name)
        self.put(new)
        self.quick = None
        if clear:
            self.nodes, self.faces, self.edges = set(), set(), set()
        self.win.message(name)
        self.refresh()

    def edit(self, name, fn, clear=True, nodes=None, faces=None, edges=None):
        """An edit of the body: fn(body, nodes, faces, edges). Openings are cut again afterwards."""
        self.do(name, lambda x: through(x, fn, nodes, faces, edges), clear)

    def add_model(self, model, name, another=False):
        """A new model, shown here. It replaces the craft in every tab and on the Test Range, unless another is True:
        then it is added beside it, and the other tabs keep theirs (ROADMAP 0.2)."""
        self.sel.drop()
        self.op.sel = self.op.sketch = None
        self.tabs.set(3)                               # its name, front, size and symmetry; undone there too
        self.win.begin(name)
        old = self.mid
        self.p.models.append(model)
        self.mid, self.nodes, self.faces, self.edges, self.stack_i, self.layer_i = model.id, set(), set(), set(), 0, None
        w = self.win                                   # a new craft replaces the old one in every tab (user, 2026-12-14)
        if not another:
            w.wind_tab.opt["model"] = w.report_tab.opt["model"] = w.radar_tab.model_id = model.id
            for it in self.p.items:                    # ... and on the Test Range, where objects flew the old one
                if it.kind == "object" and old is not None and it.model == old:
                    it.model = model.id
        self.win.touch()
        self.refresh()

    def import_another(self):
        """Import a model as a second craft: the first stays in every tab and on the Test Range."""
        self.import_file(another=True)

    def import_file(self, path=None, another=False):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Import model", documents(), "Models (" + " ".join("*" + e for e in IMPORT_TYPES) + ")")
        if not path:
            return
        unit = "mm"
        if Path(path).suffix.lower() not in KNOWN_UNIT:
            unit, ok = QInputDialog.getItem(self, "Units", "Which unit does this file use?", list(UNITS), 2, False)
            if not ok:
                return
        mid = self.p.new_id()

        begun, large = [time.monotonic(), None], Path(path).stat().st_size > 5e6

        def read(progress=lambda x, stage=None: None, stop=lambda: False):
            from ..simulate import Cancelled

            def tick(x, stage=None):
                if stage and stage.startswith("Joining"):           # reading is over: the rest grows with the faces
                    begun[1] = time.monotonic()
                progress(x, stage)
                if stop():
                    raise Cancelled
            try:
                if large:                                # in a helper process, so the window stays usable
                    return import_apart(mid, path, unit, tick, stop)
                m, w = import_model(mid, path, unit, tick)
            except Cancelled:
                raise
            except MemoryError:
                raise ValueError("The model could not be read: it needs more memory than this computer has")
            except Exception as e:                      # damaged files fail in many ways
                raise ValueError(f"The model could not be read: {e}")
            tick(.8, "Looking for symmetry")
            return m, w, find_symmetry(m)

        def done(r):
            m, w, sym = r
            if self.p.model(m.id) is not None:          # another model took the number meanwhile
                m = replace(m, id=self.p.new_id())
            self.add_model(m, "Import " + m.name, another)
            QApplication.processEvents()                # drawn: the load's time is known
            if begun[1] is not None:
                loadtime.record(len(m.F), time.monotonic() - begun[1])
            self.ask_symmetry(sym)
            unsure = next((x for x in w if isinstance(x, FrontUnsure)), None)
            if unsure is not None:
                self.ask_front(unsure)
                w = [x for x in w if x is not unsure]
            s = np.ptp(self.m.V, axis=0) * 1000
            if sym[0] is not None and sym[1] <= .05 and abs(sym[0][0]) > .99:
                w = [*w, "Its front and back halves match. On an aircraft those are the left and right sides, so check the front under Shape"]
            self.win.message(". ".join(w) if w else f"Imported {m.name}: {len(m.F):,} faces, {s[0]:,.4g} × {s[1]:,.4g} × {s[2]:,.4g} mm. "
                             "Its front and size can be set under Shape", "warn" if w else None)
            self.ask_real_size()
        if large:                                       # large files are read while the window stays usable
            self.win.start(read, done, f"Reading {Path(path).name}")
            return
        try:
            r = read()
        except ValueError as e:
            self.win.message(str(e), "error")
            return
        done(r)

    def ask_real_size(self):
        """After an import: a model under a metre long may be a print or a scale model, so ask for its real size (the
        Reclaimer's file is 158 mm long; the ship is 158 m)."""
        m = self.m
        side = float(np.ptp(m.V, axis=0).max()) if m is not None else 0.0
        if m is None or not 0 < side < PRINTED:
            return
        if QMessageBox.question(self, "Real size", f"{m.name} is {side * 1000:,.4g} mm long. Is it a print or a scale model of "
                                "something larger? Radar echoes and airflow depend on the real size.",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        while True:
            text, ok = QInputDialog.getText(self, "Real size", "Real length (such as 160 m or 45 ft), or the scale of the print (such as 1:1000):")
            if not ok:
                return
            try:
                k = real_scale(text, side)
                break
            except ValueError as e:
                self.win.message(str(e), "error")
        self.do("Real size", lambda x: scaled(x, k), False)
        self.home()
        self.win.message(f"{m.name} is now {side * k:,.4g} m long, {scale_words(self.m)}")

    def ask_front(self, note):
        """After an import whose front was a guess: keep the arrow's front or choose another. The front the model keeps is
        the one the Wind Tunnel and the radar use."""
        self.home()
        self.draw()
        q = QMessageBox(self)
        q.setWindowTitle("Which way is the front?")
        q.setText(str(note) + ".")
        q.setInformativeText("The arrow in the view points to the front. Which side is the front?")
        keep = q.addButton("Where the arrow points", QMessageBox.ButtonRole.AcceptRole)
        sides = {q.addButton(k, QMessageBox.ButtonRole.ActionRole): k for k in ("Back", "Left", "Right", "Top", "Bottom")}
        q.setDefaultButton(keep)
        q.exec()
        k = sides.get(q.clickedButton())
        if k is not None:
            self.do("Choose the front", lambda x: turned(x, facing(FRONTS[k])))
            self.home()

    def ask_symmetry(self, found=None):
        """After an import: when the halves nearly match, ask whether they were meant to."""
        plane, u = found or find_symmetry(self.m)
        if plane is None or u > .05:
            return
        way = "left and right" if abs(plane[1]) > .99 else "front and back" if abs(plane[0]) > .99 else "top and bottom" if abs(plane[2]) > .99 else "two"
        a, b = ("left", "right") if abs(plane[1]) > .99 else ("front", "back") if abs(plane[0]) > .99 else ("top", "bottom") if abs(plane[2]) > .99 else ("first", "second")
        flip = 1 if max(plane[:3], key=abs) > 0 else -1
        self.show_plane = plane
        self.draw()
        q = QMessageBox(self)
        q.setWindowTitle("Symmetry")
        q.setText("Was this meant to be symmetrical?")
        q.setInformativeText(f"Its {way} halves differ by {100 * u:.2g}% of half its width. The view shows the plane between them.")
        bs = [q.addButton(t, QMessageBox.ButtonRole.AcceptRole) for t in (f"Mirror the {a} half", f"Mirror the {b} half")]
        q.addButton("Leave it as it is", QMessageBox.ButtonRole.RejectRole)
        q.exec()
        self.show_plane = None
        if q.clickedButton() in bs:
            side = flip if q.clickedButton() is bs[0] else -flip
            self.mirror_to(side, plane)
        self.draw()

    def mirror_to(self, side, plane=None):
        """Copy one half to the other, and say what that did to the volume."""
        old = self.m
        self.edit("Make symmetrical", lambda x, *_: mirror_half(x if plane is None else replace(x, mirror=plane), side))
        a, b = old.mesh(), self.m.mesh()
        if self.m is not old and a.is_watertight and b.is_watertight:
            d = b.volume / a.volume - 1
            self.win.message("The halves match. " + (f"The volume changed by {100 * d:+.2g}%, because the halves differed" if abs(d) > 1e-5 else "The volume stayed the same"))

    def new_dialog(self):
        d = QDialog(self)
        d.setWindowTitle("New shape")
        v = QVBoxLayout(d)
        kind = Choice(list(SHAPES))
        v.addWidget(kind)
        holder = QWidget()
        v.addWidget(holder)
        lay = QFormLayout(holder)
        vals = {}

        def fill(*_):
            while lay.rowCount():
                lay.removeRow(0)
            vals.clear()
            for k, x in SHAPES[kind.value()].items():
                w = Number(x, "", 1, 3, 200, 0) if k == "sides" else Number(x, "m", 1, 0 if k == "height" and kind.value() == "Regular polygon" else 1e-4, 1000, 4)
                lay.addRow(k.capitalize(), w)
                vals[k] = w
        kind.currentIndexChanged.connect(fill)
        fill()
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        b.accepted.connect(d.accept)
        b.rejected.connect(d.reject)
        v.addWidget(b)
        if d.exec():
            k = kind.value()
            m = new_shape(self.p.new_id(), k, **{n: w.value() for n, w in vals.items()})
            same = sum(x.name.startswith(k) for x in self.p.models)
            m.name = k + (f" {same + 1}" if same else "")
            self.add_model(m, "Add " + k)

    # ------------------------------------------------------------ Manipulate
    def build_shape(self):
        P, m = self.shape_panel, self.m
        P.reset()
        if m is None:
            P.add(label("Import a model or make a basic shape in the Import tab.", "muted"))
            return
        s = cad.extent(solid_of(m)) * m.cad["scale"] if m.cad else np.ptp(m.V, axis=0)
        closed = self.known("closed", lambda x: x.mesh().is_watertight)
        n = lambda k, one, many: f"{k:,} {one if k == 1 else many}"
        what = f"Solid with {n(len(np.unique(m.part)), 'face', 'faces')}, {n(len(np.unique(m.wire[:, 2])), 'edge', 'edges')} and " \
               f"{n(len(m.corners), 'corner', 'corners')}." if m.cad else f"Mesh with {len(m.V):,} nodes and {len(m.F):,} faces."
        P.add(label(f"{s[0]:.4g} × {s[1]:.4g} × {s[2]:.4g} m. {what}" + ("" if closed else " Open sheet or has holes."), "muted"))
        if self.tools.active():                        # nothing else can change while a preview is open
            self.tools.build(P)
            return
        sel = self.picked_nodes()
        lock = int(m.locked[sel].sum()) if len(sel) else 0
        if m.cad:
            ids = {tuple(sorted(x[:2])): x[2] for x in m.wire.tolist()}
            what = {"Node": n(len(sel), "corner", "corners"), "Edge": n(len({ids.get(e) for e in self.edges}), "edge", "edges")}.get(
                self.mode, n(len(np.unique(m.part[sorted(self.faces)])) if self.faces else 0, "face", "faces"))
        else:
            what = {"Node": n(len(sel), "node", "nodes"), "Edge": n(len(self.edges), "edge piece", "edge pieces")}.get(self.mode, n(len(self.faces), "face", "faces"))
        P.head(f"Selected: {what}" + (f", {lock:,} locked" if lock else ""))
        if len(sel):
            d = [Number(0, "mm", 1000, digits=3) for _ in range(3)]
            P.field("Move x, y, z", row(*d))
            k = m.size()
            P.field("Reach", Number(self.reach, "mm", 1000, 0, k * 1000, 2, fn=lambda v: setattr(self, "reach", v))).setToolTip(
                "How far the bend spreads from the moved nodes. 0 moves only the selected ones")

            def move():
                v = [x.value() / 1000 for x in d]

                def go(x, s, *_):
                    y = morph(x, s, v, self.reach, self.rigid)
                    return self.keep_even(x, y) if self.even_mesh and not y.cad else y
                i, w = both_moves(m, sel, v)
                at = (m.V[i] + w)[:len(sel)]
                self.edit("Move nodes", go, bool(m.cad or m.features) and self.mode != "Node", sel)
                self.follow(at)
                self.draw()

            P.add(check("Bend without stretching", self.rigid, lambda on: setattr(self, "rigid", on),
                        "Parts within reach turn as a whole and keep their lengths, as far as they can"))
            P.add(row(button("Move", move), button("Lock", lambda: self.lock_nodes(True), keys.key("lock")), button("Unlock", lambda: self.lock_nodes(False), keys.key("lock"))))
            if not m.cad:
                mg = button("Merge nodes", self.sel.merge_nodes, "Join the selected nodes into one")
                mg.setEnabled(len(sel) > 1)
                P.add(mg)
            if self.mode == "Edge" and self.edges:
                tip = ("The quick airflow method sheds its wake from sharp trailing edges it finds. A print model's blunt "
                       "edge is not found: mark it here. Edges marked “not” never shed one. Kept with the model")
                P.add(row(button("Mark as trailing edge", lambda: self.mark_edges("tail"), tip),
                          button("Not a trailing edge", lambda: self.mark_edges("not"), tip),
                          *([button("Clear edge marks", lambda: self.mark_edges(None))] if (m.air or {}).get("edges") else [])))
            if closed and self.mode in ("Node", "Edge"):
                rr = Number(m.size() * .02, "mm", 1000, 1e-3, 1e6, 3)
                P.add(row(button("Round edge" if self.mode == "Edge" else "Round corner",
                                 lambda: self.sel.round(rr.value() / 1000),
                                 "Gives only the selection this radius. Inside edges are filled"), rr))
            if self.faces:
                self.sel.kind_field(P)
                h = Number(m.size() * .1, "mm", 1000, -1e6, 1e6, 3)
                P.field("Distance", h)
                P.add(row(button("Merge faces", self.sel.merge, "Merge the selected faces into their average plane", primary=True),
                          button("Extrude", lambda: self.sel.extrude(h.value() / 1000)),
                          button("Delete faces", self.delete)))
                seam_tolerance = Number(self.seam_tolerance, "px", 1, 1, 80, 0,
                                        fn=lambda value: setattr(self, "seam_tolerance", value))
                smooth_seam = check("Smooth path", self.seam_smooth, lambda on: setattr(self, "seam_smooth", on),
                                    "Smooth the hand-drawn line before matching it to nearby mesh edges")
                P.add(row(button("Draw dividing seam", self.start_seam,
                                 "Draw from one edge of the selected area to another. The nearby shared edges divide it into two flat sections"),
                          seam_tolerance, smooth_seam))

                def round_seam(on):
                    self.seam_round = on
                    QTimer.singleShot(0, self.build_shape)
                P.add(check("Round the seam", self.seam_round, round_seam,
                            "Join the two flat sections with a round fillet instead of a sharp crease. The faces are kept, "
                            "so the curve is only as fine as the mesh near the seam"))
                if self.seam_round:
                    P.field("Blend width", Number(self.seam_blend or .05 * m.size(), "mm", 1000, 1e-3, 1e9, 3,
                                                  fn=lambda v: setattr(self, "seam_blend", v)))
        else:
            P.add(label("Click in the view, or drag an outline with the left button and press Enter. Ctrl+click adds one, and Shift+click adds its whole smooth area. "
                        "Right-click for what can be done with the selection. Drag a selected node to bend the surface.", "muted"))
        self.sel.build(P)
        self.tools.build(P)
        self.op.build(P)
        P.head("Whole model")
        others = [x for x in self.p.models if x.id != m.id]
        P.add(button("Join overlapping parts", lambda: self.edit("Join parts", lambda x, *_: join_parts(x))))
        if others:
            o = Choice([(x.name, x.id) for x in others])

            def join():
                oid = o.value()
                self.edit("Join with model", lambda x, *_: join_parts(x, [body_of(self.p.model(oid))]))

            def inside():
                oid = o.value()
                self.edit("Put inside", lambda x, *_: put_inside(x, body_of(self.p.model(oid))))
            P.add(row(button("Join with", join, "One solid, with the inside gone"),
                      button("Put inside", inside, "Keeps the other model as a separate part with its own layers, where it stands. Radar reaches it through a see-through "
                             "shell, such as cardboard with nothing behind it. A solid becomes a mesh"), o))
        r = Number(m.size() * .02, "mm", 1000, 1e-3, 1e6, 3)
        P.add(row(button("Round edges", lambda: self.edit("Round edges", lambda x, *_: round_edges(x, r.value() / 1000)),
                         "Rounds every outward edge of a closed solid"), r))
        sc = Number(100, "%", 1, .01, 1e5, 2)
        P.add(row(button("Scale", lambda: shape_tools.resize(self, m, sc.value() / 100)), sc))
        if m.cad:
            tn = Number(m.cad["turn"], "per circle", 1, 8, 2000, 0)
            P.add(row(button("Pieces", lambda: self.edit("Change pieces", lambda x, *_: finer(x, tn.value())),
                             "Curved faces are calculated as small flat pieces. More pieces suit higher frequencies. The solid stays the same"), tn))
            P.add(button("Turn into a mesh", self.to_mesh, "For editing single triangles. A mesh cannot be rounded exactly"))
        else:
            ed = Number(m.size() / 12, "mm", 1000, 1e-3, 1e6, 3)
            P.add(row(button("Finer mesh", lambda: self.edit("Finer mesh", lambda x, *_: refine(x, ed.value() / 1000)),
                             "Split faces until no edge is longer than this. The shape stays the same"), ed))
            near = Number(m.size() * 1e-3, "mm", 1000, 1e-4, 1e6, 4)
            P.add(row(button("Merge within", lambda: self.edit("Merge close nodes", lambda x, s, *_: merge_close(x, near.value() / 1000, s), nodes=sel),
                             "Joins nodes in groups no wider than this: the selected ones, or all if none is selected. The surface stays whole and the right way out"), near))
            P.add(check("Keep the mesh even after moves", self.even_mesh, lambda on: setattr(self, "even_mesh", on),
                        "Splits stretched faces and joins crowded ones. Sharp edges and locked nodes stay"))
        P.add(check("Show the RCS while dragging", self.live, lambda on: (setattr(self, "live", on), setattr(self, "quick", None), self.draw()),
                    "A quick figure while you drag, then a full calculation"))
        if closed and not m.cad:
            P.add(button("Sharpen trailing edges…", self.sharpen,
                         "Finds blunt trailing edges, as models made for printing have, and thins the wing to a sharp edge "
                         "over the last part of its chord. Shows the edges found first, so any can be left out"))
        fix = [] if m.cad and closed else [button("Repair", lambda: self.edit("Repair", lambda x, *_: repair(x)), "Close holes and turn faces the right way")]
        P.add(row(*fix, button("Remove model", self.remove_model)))
        self.lock_toggle = (lambda: None) if not len(sel) else (lambda: self.lock_nodes(lock < len(sel)))

    def sharpen(self):
        """Blunt trailing edges found (`model.blunt_edges`), shown on the model and listed with a tick each; the ticked ones
        are sharpened (`model.sharpen_edges`) as one undo step (ROADMAP 0.2: user, 2026-12-14)."""
        from PySide6.QtWidgets import QListWidgetItem
        from ..model import sharpen_edges, wing_edges
        m = self.m
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            found = wing_edges(m.V, m.F)
        finally:
            QApplication.restoreOverrideCursor()
        if not found:
            self.win.message("No blunt trailing edge was found: the trailing edges are sharp already")
            return
        faces = np.concatenate([e["faces"] for e in found])
        self.view.mesh("x_blunt", m.V, m.F[faces], "pick", opacity=1, over=True)
        self.view.redraw()
        d = QDialog(self)
        d.setWindowTitle("Sharpen trailing edges")
        lay = QVBoxLayout(d)
        lay.addWidget(label(f"{len(found)} blunt edges found, shown on the model. Untick any that is not a wing's trailing edge "
                            "(a strut, a fairing, a fin's base).", wrap=True))
        lst = QListWidget()
        for i, e in enumerate(found):
            it = QListWidgetItem(f"Edge {i + 1}: {1000 * e['length']:.4g} mm long, {1000 * e['thickness']:.3g} mm thick, "
                                 f"{1000 * e['c'][1]:+.4g} mm across, {1000 * e['c'][2]:+.4g} mm up")
            it.setCheckState(Qt.CheckState.Checked)
            lst.addItem(it)
        lay.addWidget(lst)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        ok = d.exec() == QDialog.DialogCode.Accepted
        self.view.remove("x_blunt")
        keep = [e for i, e in enumerate(found) if lst.item(i).checkState() == Qt.CheckState.Checked]
        if not ok or not keep:
            self.draw()
            return
        notes = []

        def go(x, *_):
            V, F, n, w = sharpen_edges(x.V, x.F, keep)
            notes.extend(w)
            notes.insert(0, f"Sharpened {n} trailing edge{'' if n == 1 else 's'}")
            return replace(x, V=V, F=F)                 # per-face and per-node lists that no longer fit start again
        self.edit("Sharpen trailing edges", go)
        if notes:
            self.win.message(". ".join(notes))

    def symmetry(self, P):
        """The mirror plane: on or off, where it is, and making one half match the other."""
        m = self.m
        mid = (m.V.min(0) + m.V.max(0)) / 2

        def put(plane):
            try:
                new = through(self.m, lambda b, *_: split_at_mirror(replace(b, mirror=plane)))
            except ValueError as e:
                self.win.message(str(e), "error")
                self.later()
                return
            self.win.begin("Symmetry", "plane" if plane and m.mirror else None)
            self.put(new)
            self.later()

        def switch(on):
            find() if on else put(None)

        def find():
            p, u = find_symmetry(m)
            if p is None:
                self.win.message("No mirror plane was found", "warn")
                self.later()
                return
            put(p)
            self.win.message(f"The halves differ by up to {100 * u:.2g}% of half the width" + (
                ". Copy one half to make them match, or every edit may move the other side a little" if u > 1e-4 else ", so they match"), "warn" if u > .05 else None)
        P.head("Symmetry")
        P.add(check("Symmetrical: edit both sides together", m.mirror is not None, switch, "An edit on one side of the plane is made on the other side too"))
        if m.mirror is None:
            return
        ways = {"Left and right": (0.0, 1.0, 0.0), "Front and back": (1.0, 0.0, 0.0), "Top and bottom": (0.0, 0.0, 1.0)}
        now = next((k for k, v in ways.items() if np.allclose(v, m.mirror[:3])), None)
        P.field("Mirror plane", Choice([(k, k) for k in ways] + ([] if now else [("Slanted", None)]), now,
                                       lambda k: put((*ways[k], float(mid @ ways[k]))) if k else None))
        P.add(button("Find the middle", find, "Looks for the plane that most of the surface mirrors across. Faces that cross it are cut there, which keeps the shape and the volume"))
        P.field("Plane at", Number(m.mirror[3], "mm", 1000, -1e7, 1e7, 3, fn=lambda v: put((*m.mirror[:3], v))))
        a, b = {"Left and right": ("left", "right"), "Front and back": ("front", "back"), "Top and bottom": ("top", "bottom")}.get(now, ("first", "second"))
        P.add(row(*(button(f"Copy {k} half", lambda q=q: self.mirror_to(q),
                           f"Make the other half an exact mirror image of the {k} one") for k, q in ((a, 1), (b, -1)))))

    def build_symmetry(self):
        P = self.symmetry_panel
        P.reset()
        if self.m is None:
            P.add(label("Import a model or make a basic shape in the Import tab.", "muted"))
            return
        self.symmetry(P)

    def build_import(self):
        P, m = self.import_panel, self.m
        P.reset()
        P.head("Start from")
        P.add(row(button("Import object/craft…", self.import_file, "CAD solids: STEP, IGES or BREP. Meshes: STL, OBJ, PLY, 3MF, glTF or OFF"),
                  button("Basic shape…", self.new_dialog)))
        if m is None:
            P.add(label("Import a file or make a basic shape to begin.", "muted"))
            return
        name = QLineEdit(m.name)
        name.editingFinished.connect(lambda: name.text() and name.text() != self.m.name and self.do("Rename", lambda x: replace(x, name=name.text()), False))
        P.field("Name", name)
        P.add(label(f"{m.size():.4g} m overall size. Set the front and dimensions for this model here.", "muted"))
        shape_tools.front_and_size(self, P)
        self.symmetry(P)

    def lock_nodes(self, on):
        sel = self.picked_nodes()

        def f(x):
            a = x.locked.copy()
            a[np.intersect1d(both_nodes(x, sel), x.corners) if x.cad else both_nodes(x, sel)] = on
            return replace(x, locked=a)
        self.do("Lock nodes" if on else "Unlock nodes", f, False)

    def toggle_lock(self):
        if self.tabs.index() == 0 and self.m is not None and len(self.picked_nodes()):
            self.lock_toggle()

    def delete(self):
        if self.tabs.index() == 0 and self.faces:
            self.sel.delete()

    def remove_model(self):
        if self.has_pending_tile_sculpt(mid=self.mid):
            self.win.message("Apply or discard the staged tile edits before removing this model", "warn")
            return
        used = [i.name for i in self.p.items if i.model == self.mid]
        if used:
            self.win.message("This model is on the test range as " + ", ".join(used) + ". Remove it there first", "warn")
            return
        self.win.begin("Remove model")
        self.p.models.remove(self.m)
        self.mid = None
        self.win.touch()
        self.refresh()

    # ------------------------------------------------------------ Layers
    @property
    def s(self):
        """The stack being edited: its draft while one is open (user, 2026-12-14: every change waits for Apply)."""
        d = self._tile_sculpt_drafts.get((self.mid, self.stack_i))
        return d["now"] if d else self.m.stacks[self.stack_i]

    def freq(self, kind="radar"):
        e = [i for i in self.p.emitters() if i.kind == kind]
        return e[0].freq if e else 10e9 if kind == "radar" else 50e3

    def put_stack(self, new, name, key=None, step=True):
        """A change to the stack goes into its draft, as one undo step of the draft's own; the model keeps its stack
        until Apply stack to model."""
        if self.m is None:
            return
        d = self.draft(step)
        if new is d["now"]:
            return
        d["now"] = new
        self.draft_changed()

    def draft(self, step=True):
        """The open draft of the current stack, made when there is none. step: the change about to come is an undo step."""
        key = self.mid, self.stack_i
        d = self._tile_sculpt_drafts.get(key)
        if d is None:
            base = self.m.stacks[self.stack_i]
            d = self._tile_sculpt_drafts[key] = dict(base=base, now=base, past=[], future=[])
        if step:
            d["past"].append(d["now"])
            del d["past"][:-200]
            d["future"].clear()
        return d

    def draft_mark(self):
        """A brush stroke begins: everything it does, press to release, is one undo step."""
        if self.m is not None and self.layer_i is not None:
            self.draft(True)

    def draft_changed(self):
        self.quick = None
        self.show_stack()
        pending = self.has_pending_tile_sculpt(self.mid, self.stack_i)
        drawn = self.layer_i is not None and self.layer_i < len(self.s.layers) and self.s.layers[self.layer_i].sculpt is not None
        for b, on in ((self.tile_apply_b, pending), (self.tile_discard_b, pending), (self.tile_clear_b, drawn)):
            try:
                if b is not None:
                    b.setEnabled(on)
            except RuntimeError:                        # the panel was rebuilt
                pass

    def draft_undo(self, back=True):
        """Ctrl+Z (or Ctrl+Y with back False) inside the open draft. False when the draft has no step to take."""
        d = self._tile_sculpt_drafts.get((self.mid, self.stack_i)) if self.m is not None else None
        a, b = ("past", "future") if back else ("future", "past")
        if not d or not d[a]:
            return False
        d[b].append(d["now"])
        d["now"] = d[a].pop()
        if self.layer_i is not None and self.layer_i >= len(d["now"].layers):
            self.layer_i = len(d["now"].layers) - 1 if d["now"].layers else None
        self.draft_changed()
        self.later()
        return True

    def settle_draft(self):
        """Before leaving a stack with a draft open: Apply, Discard or Cancel. True when it may be left."""
        if not self.has_pending_tile_sculpt(self.mid, self.stack_i):
            return True
        b = QMessageBox.StandardButton
        a = QMessageBox.question(self, "Stack not applied", f"Apply the changes to “{self.s.name}” to the model?", b.Apply | b.Discard | b.Cancel)
        if a == b.Apply:
            return self.apply_tile_sculpt()
        if a == b.Discard:
            self.discard_tile_sculpt(refresh=False)
            return True
        return False

    def put_layer(self, name, rebuild=False, **k):
        ls = list(self.s.layers)
        ls[self.layer_i] = replace(ls[self.layer_i], **k)
        self.put_stack(replace(self.s, layers=ls), name, f"layer{self.mid}{self.stack_i}{self.layer_i}{sorted(k)}")
        if rebuild:
            self.later()
        else:
            self.show_stack()
            self.draw()

    def show_stack(self):
        none = self.m is None
        stack = None if none else self.preview_stack()
        for w in (self.sandwich, self.section):
            w.set(stack, None if none else self.layer_i)

    def preview_stack(self, mid=None, stack_i=None):
        mid, stack_i = (self.mid, self.stack_i) if mid is None else (mid, stack_i)
        m = self.p.model(mid)
        if m is None or stack_i >= len(m.stacks):
            return None
        d = self._tile_sculpt_drafts.get((mid, stack_i))
        return d["now"] if d else m.stacks[stack_i]

    def has_pending_tile_sculpt(self, mid=None, stack_i=None):
        """A draft that differs from the model's stack (for one stack, one model, or any)."""
        keys = [k for k, d in self._tile_sculpt_drafts.items() if d["now"] is not d["base"]]
        if mid is None and stack_i is None:
            return bool(keys)
        mid = self.mid if mid is None else mid
        return any(k[0] == mid and (stack_i is None or k[1] == stack_i) for k in keys)

    def stage_tile_sculpt(self, sculpt, step=False):
        """The sculpt of the chosen layer, into the draft. Brush moves join the step begun at the press (draft_mark).

        A layer's thickness is its average, so it changes with what is added or taken away: the rest of the skin stays
        where it was, instead of sinking as one place is raised."""
        if self.m is None or self.layer_i is None:
            return
        value = None if sculpt is None else np.asarray(sculpt, float).copy()
        ls = list(self.s.layers)
        l, mean = ls[self.layer_i], lambda a: 0.0 if a is None else float(np.mean(a))
        ls[self.layer_i] = replace(l, sculpt=value, thickness=max(l.thickness + mean(value) - mean(l.sculpt), 1e-6))
        self.put_stack(replace(self.s, layers=ls), "Sculpt", step=step)

    def apply_tile_sculpt(self, all_stacks=False):
        """Apply stack to model: the drafts become the model's stacks, as one step in the project's history."""
        keys = list(self._tile_sculpt_drafts) if all_stacks else [(self.mid, self.stack_i)]
        keys = [k for k in keys if k in self._tile_sculpt_drafts and self._tile_sculpt_drafts[k]["now"] is not self._tile_sculpt_drafts[k]["base"]]
        if not keys:
            for k in list(self._tile_sculpt_drafts) if all_stacks else [(self.mid, self.stack_i)]:
                self._tile_sculpt_drafts.pop(k, None)
            return True
        updated = {}
        for mid, stack_i in keys:
            model = updated.get(mid, self.p.model(mid))
            if model is None or stack_i >= len(model.stacks):
                self.win.message("A stack draft no longer matches a stack of the model", "error")
                return False
            stacks = list(model.stacks)
            stacks[stack_i] = self._tile_sculpt_drafts[(mid, stack_i)]["now"]
            updated[mid] = replace(model, stacks=stacks)
        self.win.begin("Apply stack to model")
        self.p.models = [updated.get(model.id, model) for model in self.p.models]
        for key in keys:
            self._tile_sculpt_drafts.pop(key, None)
        self.win.touch()
        self.quick = None
        self.refresh()
        self.win.message("Applied the stack to the model")
        return True

    def discard_tile_sculpt(self, all_stacks=False, refresh=True):
        keys = list(self._tile_sculpt_drafts) if all_stacks else [(self.mid, self.stack_i)]
        for key in keys:
            self._tile_sculpt_drafts.pop(key, None)
        if refresh and keys:
            if self.layer_i is not None and self.m is not None and self.layer_i >= len(self.s.layers):
                self.layer_i = None
            self.quick = None
            self.show_stack()
            self.later()

    def flip_cut(self):
        self.cut = not self.cut
        self.two.setCurrentIndex(int(self.cut))

    def build_layers(self):
        T, P, m = self.layer_top, self.layer_panel, self.m
        self.canvas = None
        self.point_brush(None)
        T.reset()
        P.reset()
        if m is None:
            P.add(label("Make or import a shape first.", "muted"))
            self.show_stack()
            return

        def choose(i):
            if i != self.stack_i and not self.settle_draft():
                QTimer.singleShot(0, self.build)
                return
            self.stack_i, self.layer_i = i, None
            self.later()
        T.add(row(label("Stack", wrap=False), Choice([(s.name, i) for i, s in enumerate(m.stacks)], self.stack_i, choose),
                  button("New…", self.new_stack, "An empty stack, a copy, a published pattern, or one of your stealth skins"), button("Rename", self.rename_stack),
                  export := button("Export…", self.export_skin, "Save this stack as a stealth skin preset. New… then offers it in every project")))
        export.setEnabled(bool(self.s.layers) and not self.s.special())
        self.show_stack()
        if self.s.special() and self.s.part != "Body":
            P.add(label(f"The faces of “{self.s.name}” are marked as an intake. They echo like an engine face, in place of layers.", "muted"))
            P.field("Engine face", Number(self.s.fixed_db, "dB", 1, -100, 0, 1, fn=lambda v: self.put_stack(replace(self.s, fixed_db=v), "Change engine face", "engine"))).setToolTip(
                "How strongly it reflects, against a flat metal plate of the same area. −15 dB is an assumption")
            P.add(button("Use layers instead", lambda: (self.put_stack(replace(self.s, fixed_db=None), "Use layers"), self.later())))
            return
        if self.s.special():
            P.add(label(f"The echo of “{self.s.name}” comes from the settings of its opening. Change them in the Shape tab, under Windows, ports and intakes.", "muted"))
            return
        bs = [button("+ Add", self.add_layer, "Add a layer on the outside"), button("Copy", self.copy_layer),
              button("↑", lambda: self.shift_layer(1), "Move outward"), button("↓", lambda: self.shift_layer(-1), "Move inward"),
              button("✕", self.drop_layer, "Remove the layer")]
        for b in bs[1:]:
            b.setEnabled(self.layer_i is not None)
        self.cut_b = button("Cut", self.flip_cut, "Show the stack cut open, with thin places marked", checkable=True)
        self.cut_b.setChecked(self.cut)
        T.add(row(*bs, self.cut_b))
        if self.layer_i is not None:
            t = Tabs(["Details", "Tile", "Covering"])
            t.buttons[self.detail].setChecked(True)

            def sw(i):
                self.detail = i
                QTimer.singleShot(0, self.build)
            t.changed.connect(sw)
            P.add(t)
            (self.layer_details, self.layer_tile, self.covering)[self.detail](P)
        else:
            P.add(label("Click a layer above to see its details." if self.s.layers else "This stack has no layers yet.", "muted"))
            P.add(row(button("Search for a design…", self.find_design, "Find layers that reflect least, within limits you set"),
                      *([button("Plots…", self.plots, "Reflected, transmitted and absorbed power")] if self.s.layers else [])))
            self.preset_notes(P)
            self.fast_flight(P)
            self.covering(P)

    def preset_notes(self, P):
        p = presets.about(self.s.preset) if self.s.preset else None
        if p:
            water = p["kind"] == "sonar"
            P.add(label(f"Made from “{p['name']}”. {p['result']} ({p['evidence']}). {p['match']}. Source: {p['source']}", "muted"))
            for w in presets.notes(self.s, self.freq("sonar" if water else "radar")):
                P.add(label(w, "warn"))

    def use_preset(self):
        d = PresetDialog(self, bool(under_water(self.p, self.mid)))
        if d.exec():
            self.add_stack(d.stack())

    def plots(self):
        self.plot_window = StackPlots(self, self.p, self.s, self.freq())
        self.plot_window.show()

    def find_design(self):
        d = DesignDialog(self, self.p, self.s, self.freq(), under_water(self.p, self.mid))
        if not d.exec():
            return
        o, mats, mid = d.options(), self.p.mats(), self.mid

        def done(r):
            found, notes = r

            def use(b):
                if self.mid != mid:
                    self.mid = mid
                self.win.begin("Add design")
                s = replace(b["stack"], name=f"Design, {b['level']:.0f} dB", tile=self.s.tile or C0 / o["f2"] / 2)
                self.put(replace(self.m, stacks=[*self.m.stacks, s]))
                self.stack_i, self.layer_i = len(self.m.stacks) - 1, None
                self.refresh()
                self.win.message("The design is a new stack. Use Apply to put it on the surface")
            self.win.message(f"Best design: {found[0]['level']:.1f} dB")
            self.found = DesignResults(self, found, notes, use)
            self.found.show()
        self.win.start(lambda prog, stop: design.search(mats=mats, progress=prog, stop=stop, **o), done, "Searching for a design")

    def new_stack(self):
        more, other = "Published pattern…", "Stealth skin from a file…"
        skins = {f"Stealth skin: {f.stem}": f for f in sorted(Path(projects(SKINS)).glob("*.rcsskin"))}
        opts = ["Empty", f"Copy of {self.s.name}", more, *skins, other] + list(preset_stacks())
        t, ok = QInputDialog.getItem(self, "New stack", "Start from", opts, 0, False)
        if not ok:
            return
        if t == more:
            self.use_preset()
            return
        if t == other or t in skins:
            f = skins.get(t) or QFileDialog.getOpenFileName(self, "Stealth skin", projects(SKINS), SKIN)[0]
            if f:
                self.add_skin(f)
            return
        if t == "Empty":
            s = Stack(f"Stack {len(self.m.stacks) + 1}")
        elif t == opts[1]:
            s = replace(self.s, name=t)
        else:
            s = Stack(t, AIR if "glass" in t.lower() or "see-through" in t.lower() else PEC, preset_stacks()[t])
        self.add_stack(s)

    def export_skin(self):
        """The stack as shown, draft included, as a stealth skin preset."""
        name = "".join(c for c in self.s.name if c not in '<>:"/\\|?*').strip() or "Skin"
        f, _ = QFileDialog.getSaveFileName(self, "Export as a stealth skin preset", str(free_name(projects(SKINS), name, ".rcsskin")), SKIN)
        if f:
            f = Path(f).with_suffix(".rcsskin")
            try:
                save_skin(f, replace(self.s, name=f.stem), self.p.materials)
            except (ValueError, OSError) as e:
                self.win.message(f"The skin could not be saved: {e}", "error")
                return
            self.win.message(f"Saved {f}. New… in Layers offers it")

    def add_skin(self, f):
        try:
            s, own = load_skin(f)
        except (ValueError, OSError) as e:
            self.win.message(str(e), "error")
            return
        for k in list(own):                            # a material of the same name here may be another one
            if k in self.p.mats() and self.p.mats()[k].to_dict() != own[k].to_dict():
                new = f"{k} ({s.name})"
                own[new] = replace(own.pop(k), name=new)
                s = replace(s, base=new if s.base == k else s.base, layers=[replace(l, material=new) if l.material == k else l for l in s.layers])
        self.add_stack(s, own)

    def add_stack(self, s, materials=None):
        if not self.settle_draft():
            return
        self.win.begin("New stack")
        self.p.materials.update(materials or {})
        self.put(replace(self.m, stacks=[*self.m.stacks, s]))
        self.stack_i, self.layer_i = len(self.m.stacks) - 1, None
        self.refresh()
        self.win.message("The new stack is not on the model yet. Use Apply to put it on the surface")

    def rename_stack(self):
        t, ok = QInputDialog.getText(self, "Rename stack", "Name", text=self.s.name)
        if ok and t.strip():
            self.put_stack(replace(self.s, name=t.strip()), "Rename stack")
            self.refresh()

    def pick_layer(self, i):
        self.layer_i = i
        QTimer.singleShot(0, self.build)

    def ask_tile(self):
        """Tile size for the first layer, suggested from the range's wavelengths."""
        d = QDialog(self)
        d.setWindowTitle("Tile size")
        lay = QFormLayout(d)
        lay.addRow(label("Every layer in this stack uses the same square tile. The suggestion is half the shortest "
                         "wavelength, so the pattern does not send extra echoes back."))
        kinds = [k for k in ("radar", "sonar") if any(e.kind == k for e in self.p.emitters())]
        opts = [("Radar", "radar"), ("Sonar", "sonar"), ("Both", None)]
        c = Choice(opts, kinds[0] if len(kinds) == 1 else None if kinds else "radar")
        n = Number(0, "mm", 1000, 1e-4, 1e6, 3)
        note = label("", "muted")

        def fill(*_):
            lam = self.p.wavelengths(c.value()) if c.value() or kinds else self.p.wavelengths("radar") + self.p.wavelengths("sonar")
            best, top = suggest_tile(lam)
            n.setMaximum(top * 1000)
            n.set(best)
            src = "the emitters on the test range" if any(e.kind == c.value() or c.value() is None for e in self.p.emitters()) else "10 GHz radar and 50 kHz sonar, as nothing is placed yet"
            note.setText(f"Largest allowed: {top * 1000:.4g} mm, the longest wavelength. Based on {src}.")
        c.currentIndexChanged.connect(fill)
        fill()
        lay.addRow("For", c)
        lay.addRow("Tile side", n)
        lay.addRow(note)
        b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        b.accepted.connect(d.accept)
        b.rejected.connect(d.reject)
        lay.addRow(b)
        return n.value() / 1000 if d.exec() else None

    def add_layer(self, tile=None):
        s = self.s
        if not s.tile:
            tile = tile or self.ask_tile()
            if not tile:
                return
            s = replace(s, tile=tile, name="Coating" if s.name == "Bare metal" else s.name)
        mat = "Nylon"
        new = Layer(mat, round(s.tile / 8, 6), flat=True)       # starts level unless it is to follow the texture below
        self.layer_i = len(s.layers)
        self.put_stack(replace(s, layers=[*s.layers, new]), "Add layer")
        self.detail = 0
        self.refresh()

    def copy_layer(self):
        ls = list(self.s.layers)
        ls.insert(self.layer_i + 1, replace(ls[self.layer_i]))
        self.layer_i += 1
        self.put_stack(replace(self.s, layers=ls), "Copy layer")
        self.refresh()

    def shift_layer(self, d):
        ls, i = list(self.s.layers), self.layer_i
        if 0 <= i + d < len(ls):
            ls[i], ls[i + d] = ls[i + d], ls[i]
            self.layer_i += d
            self.put_stack(replace(self.s, layers=ls), "Reorder layers")
            self.refresh()

    def drop_layer(self):
        ls = list(self.s.layers)
        ls.pop(self.layer_i)
        self.layer_i = min(self.layer_i, len(ls) - 1) if ls else None
        self.put_stack(replace(self.s, layers=ls), "Remove layer")
        self.refresh()

    def layer_details(self, P):
        l, lib, f = self.s.layers[self.layer_i], self.p.mats(), self.freq()
        sheet = l.sheet_ohm is not None
        P.field("Kind", Choice([("Solid layer", False), ("Thin resistive sheet", True)], sheet,
                               lambda v: self.put_layer("Change layer", True, sheet_ohm=377.0 if v else None, thickness=0.0 if v else 1e-3,
                                                        material="Nylon" if l.material in films() else l.material)))

        def film(k, i=0):
            self.put_layer("Change material", True, material=k, thickness=0.0, sheet_ohm=films()[k][i]["ohm"], sheet_react=0.0, pattern="flat", sculpt=None)
        if sheet:
            made = films().get(l.material)
            P.field("Film", with_pictures(Choice([("Own resistance", None)] + [(k, k) for k in films()], l.material if made else None,
                                                 lambda k: film(k) if k else self.put_layer("Change sheet", True, material=AIR))))
            if made:
                now = next((i for i, x in enumerate(made) if abs(x["ohm"] - l.sheet_ohm) < 1e-6), None)
                P.field("Measured film", Choice([(f"{x['ohm']:g} Ω, {x['nm']:g} nm", i) for i, x in enumerate(made)] + ([] if now is not None else [("Own resistance", None)]),
                                                now, lambda i: film(l.material, i) if i is not None else None))
                P.add(about(l.material, None, f))
                P.add(label(f"{made[now]['made']}. Source: {made[now]['source']} ({made[now]['status']}). " if now is not None else "Typed by you. ", "muted"))
                P.add(label("Films differ with how they were made, and a film conducts worse than solid gold. No figure for an aircraft canopy was found. "
                            "If you know the resistance of yours, type it below.", "muted"))
            P.field("Resistance", Number(l.sheet_ohm, "Ω per square", 1, .01, 1e6, 2, fn=lambda v: self.put_layer("Change sheet", sheet_ohm=v)))
            P.field("Reactance", Number(l.sheet_react, "Ω per square", 1, -1e6, 1e6, 2, fn=lambda v: self.put_layer("Change sheet", sheet_react=v)))
            P.add(label("A sheet is far thinner than the wavelength, such as resistive film or graphene. It has no relief of its own.", "muted"))
            return
        names = sorted([k for k in lib if k != PEC] + [k for k in films() if k not in lib]) + [PEC]
        wet = under_water(self.p, self.mid)
        outside = self.layer_i == max((i for i, x in enumerate(self.s.layers) if not x.sheet_ohm), default=-1)
        if wet and outside:
            names = [k for k in names if k in films() or lib[k].water == "waterproof" or k == l.material]
        P.field("Material", with_pictures(Choice(names, l.material, lambda v: film(v) if v in films() else self.put_layer("Change material", True, material=v))))
        P.add(about(l.material, lib[l.material], f))
        if wet and outside:
            P.add(label(f"{wet} is under water, so only waterproof materials are offered for this outer layer.", "muted"))
        below = any(x.textured() for x in self.s.layers[:self.layer_i])
        if below:
            P.add(check("Follow the texture below", not l.flat and l.carry >= .5,
                        lambda on: self.put_layer("Follow the texture below", True, flat=not on, carry=1.0),
                        "On: the relief of the layers below shows through this layer. Off: this layer fills it and has a level top, "
                        "its thickness above their highest point. Its own pattern and sculpting sit on top either way"))
        P.field("Thickness over the highest point" if l.flat else "Thickness",
                Number(l.thickness, "mm", 1000, 1e-5, 1e5, 4, fn=lambda v: self.put_layer("Change thickness", True, thickness=v)))
        if l.flat:
            from ..tile import interfaces
            z = interfaces(self.s)[0]
            P.add(label(f"Thickest in the valleys: {(z[self.layer_i + 1] - z[self.layer_i]).max() * 1000:.4g} mm. "
                        "The layer's own pattern, if any, sits on the flat top.", "muted"))
        if l.carry and below and not l.flat:
            P.field("Measured", Choice([("Straight up", False), ("Square to the surface", True)], l.even,
                                       lambda v: self.put_layer("Change thickness", even=v))).setToolTip(
                "Square to the surface suits an even coat, such as paint or plating, over steep relief")
        m = lib[l.material]
        lines = []
        if not m.is_pec:
            e, u, w = m.props(f)
            lines.append(f"At {f / 1e9:.4g} GHz: permittivity {e.real:.4g}, loss tangent "
                         + ("<b>missing</b>" if any("missing" in x for x in w) else f"{-e.imag / e.real:.3g}"))
            if u != 1:
                lines.append(f"Permeability {u.real:.3g}, magnetic loss {-u.imag:.3g}")
            n = abs(np.sqrt(e * u))
            lines.append(f"Wavelength inside: {C0 / f / n * 1000:.3g} mm")
        lines.append(f"Status: {m.status}. Source: {m.source or 'none'}")
        if m.density:
            lines.append(f"Density: {m.density:,.0f} kg/m³")
        if self.p.site.has_water():
            lines.append(f"Water: {m.water}")
            lines.append(f"Sound: {m.sound_speed:,.0f} m/s" if m.has_sound() else "Sound data: <b>missing</b>, so sonar leaves this layer out")
            if m.has_sound():
                lines.append(f"Shear waves: {m.shear_speed:,.0f} m/s" if m.shear_speed else "Shear wave speed: <b>missing</b>, so it is treated as a fluid")
            lines.append(f"Crushes at {m.crush_pa / 1e6:.3g} MPa, about {m.crush_pa / 1025 / 9.81:,.0f} m deep" if m.crush_pa else "Crush pressure: <b>missing</b>")
        if m.thermal:
            show = [f"{THERMAL_WORDS[k][0].lower()} {m.hot(k):.4g} {THERMAL_WORDS[k][1]}".strip() for k in THERMAL_WORDS if k in m.thermal]
            lines.append("At 20 °C: " + ", ".join(show))
            reach = max((t for v in m.thermal.values() for t, _ in v if t is not None), default=None)
            if reach and reach > 50:
                lines.append(f"Values by temperature reach {reach:.0f} °C")
        if not m.has_heat() and not m.is_pec and m.name != AIR:
            lines.append("Heat values: <b>missing</b>, so the Radar Profile tab cannot show temperature through this stack")
        P.add(label("<br>".join(lines), "muted"))
        for x in ([] if m.is_pec else m.props(f)[2]):
            P.add(label(x, "warn"))
        P.add(row(button("New material…", self.material_dialog), button("Import…", self.material_table, "CSV: GHz, ε′, ε″ and optionally μ′, μ″. Touchstone: the S-parameters of a slab")))
        if self.p.site.has_water() and m.has_sound() and not m.is_pec:
            P.head("Holes sealed inside, for sonar")
            P.field("Hole radius", Number(l.hole, "mm", 1000, 0, 1e3, 3, fn=lambda v: self.put_layer("Change holes", True, hole=v)))
            P.field("Between centres", Number(l.hole_gap, "mm", 1000, 0, 1e4, 3, fn=lambda v: self.put_layer("Change holes", True, hole_gap=v)))
            P.add(label("Round, gas-filled holes halfway down the layer, in a square pattern. Radius 0 means none. They need the material's shear wave speed.", "muted"))
        P.head("Whole stack")
        P.add(row(button("Plots…", self.plots, "Reflected, transmitted and absorbed power"),
                  button("Search for a design…", self.find_design, "Find layers that reflect least, within limits you set")))
        o = flat_response(self.s, f, 0.0, lib)
        R = float(o["R"].mean())
        txt = f"Straight on at {f / 1e9:.4g} GHz, with relief taken as level: reflects {100 * R:.1f}% ({10 * np.log10(max(R, 1e-12)):.1f} dB)"
        a = float(o["absorbed"][self.layer_i].mean())
        P.add(label(txt + f". This layer absorbs {100 * a:.1f}%.", "muted"))
        if self.s.base == PEC and all((lib[x.material].props(f)[1] == 1) for x in self.s.layers if x.material != PEC):
            t = rozanov_thickness(.8 * f, 1.25 * f, 20)
            P.add(label(f"For reference: no non-magnetic absorber on metal can hold −20 dB from {.8 * f / 1e9:.3g} to "
                        f"{1.25 * f / 1e9:.3g} GHz if it is thinner than {t * 1000:.2g} mm.", "muted"))
        self.fast_flight(P)

    def fast_flight(self, P):
        """Finish, body skin and bond, and the speeds this stack lasts at."""
        s, m, lib = self.s, self.m, self.p.mats()
        if under_water(self.p, self.mid):
            return
        air = flight.settings(m)

        def put_air(k):
            def f(v):
                self.win.begin("Change body", f"{self.mid}{k}")
                self.put(replace(self.m, air={**(self.m.air or {}), k: v}))
                QTimer.singleShot(0, self.build)
            return f
        P.head("Fast flight")
        if s.base == PEC:
            solid = sorted(k for k, x in lib.items() if x.thermal and not x.is_pec and k != AIR)
            metals = [k for k in solid if lib[k].fits and not lib[k].points and "(ITU)" not in k]
            P.field("Body's skin", Choice([(k + (" (default)" if k == flight.DEFAULT_SKIN else ""), k) for k in metals + [k for k in solid if k not in metals]], air["skin"], put_air("skin"))).setToolTip(
                "What the whole body is made of under its layers. It decides how far the body grows as it warms. "
                "The body itself is taken to be built for its speed, so only its layers are checked for failure")
            if air["skin"]:
                P.field("Thickness of the skin", Number(air["skin_thick"], "mm", 1000, .01, 1000, 3, fn=put_air("skin_thick")))
        F = hot.finishes()
        known = next((k for k, v in F.items() if s.rough is not None and abs(v - s.rough) < 1e-6 * v), None)
        now = "assumed" if s.rough is None else known or "own"

        def finish(k):
            self.put_stack(replace(self.s, rough=None if k == "assumed" else hot.finish(self.s) * 1.0001 if k == "own" else F[k]), "Change finish")
            QTimer.singleShot(0, self.build)

        def finish_as(v):
            self.put_stack(replace(self.s, rough=v), "Change finish")
            QTimer.singleShot(0, self.build)
        P.field("Surface finish", Choice([("Own roughness (default)", "assumed")] + [(k, k) for k in F] + [("Set by hand", "own")], now, finish)).setToolTip(
            "Rough surfaces drag more air along and warm faster")
        if now == "own":
            kinds = hot.scale()
            mid = lambda x: float(np.sqrt(x[1] * x[2]))
            um = lambda v: f"{v * 1e6:,.3g}"
            P.field("Feels like", Choice([(f"{x[0]}: {um(x[1])} to {um(x[2])} µm" + (" (guess)" if x[3] else ""), x[0]) for x in kinds], hot.like(s.rough),
                                         lambda k: finish_as(next(mid(x) for x in kinds if x[0] == k)))).setToolTip("Everyday surfaces, from fine to coarse, with the size of their grains")
            P.field("Size of the grains", Number(s.rough, "µm", 1e6, 0, 5000, 2, fn=finish_as)).setToolTip(
                "Sand grains that slow the air as much. About 6.5 times the average roughness Ra, or 5.3 times the RMS roughness")
        coat, bumps, both = hot.finish(s), hot.relief(s), hot.grain(s)
        say = lambda v: f"like {hot.like(v)[0].lower() + hot.like(v)[1:]}, average roughness (Ra) {v / hot.RA * 1e6:.2g} µm, grade {hot.grade(v)}"
        P.add(label(f"The surface is {say(both)}." if bumps < .2 * coat else
                    f"With its pattern, the surface slows the air {say(both)}. The finish alone is {say(coat)}.", "muted"))
        if s.layers:
            def bond(v, name=None):
                self.put_stack(replace(self.s, bond=v or None, glue=name), "Change bond", "bond")
                QTimer.singleShot(0, self.build)

            def pick(k):
                bond(hot.held_by(self.s, hot.ROOM, hot.ROOM).energy if k == "own" else None, None if k in ("own", "best") else k)
            G = hot.glues()
            P.field("Glue", Choice([("Best for the temperature", "best")] + [(g.name, g.name) for g in G] + [("Own", "own")],
                                   "own" if s.bond is not None else s.glue if s.glue in {g.name for g in G} else "best", pick)).setToolTip(
                "Best for the temperature takes the first glue that bears the temperatures of the flight. The glue does not change the echo")
            if s.bond is not None:
                P.field("Energy to peel a layer", Number(s.bond, "J/m²", 1, .1, 1e6, 1, fn=bond)).setToolTip("From a peel or fracture test of the glue")
            else:
                P.add(label("\n".join(f"• {g.name}: {g.kind[0].lower() + g.kind[1:]}. From {g.low:.0f} to {g.high:.0f} °C, {g.energy:,.0f} J/m² to peel." for g in G), "muted"))

        def height(v):
            self.fast_height = v
            QTimer.singleShot(0, self.build)
        P.field("Checked at a height of", Number(self.fast_height, "m", 1, 0, 30000, 0, 1000, height))
        use = m.face_stack == self.stack_i
        if use.any() and self.stack_i not in hot.places(m):
            P.add(label("This stack is on a part inside a closed shell, where no wind heats it.", "muted"))
            return
        place = None if use.any() else hot.Place(.1 * max(m.size(), .01), 0.0)
        try:
            x = hot.limits(m, self.stack_i, lib, self.fast_height, air["warmer"], place)
            each = hot.with_each_glue(m, self.stack_i, lib, self.fast_height, air["warmer"], place) if s.layers and s.bond is None and not s.special() else []
        except ValueError as e:
            P.add(label(str(e), "warn"))
            return
        text, ok = hot.verdict(x)
        P.add(label(text + ".", None if ok else "warn"))
        for f in x.first:
            P.add(label(f.text() + ".", "warn"))
        if each:
            P.add(label("With each glue:\n" + "\n".join(f"• {g.name}: {(v := hot.verdict(y)[0])[0].lower() + v[1:]}." for g, y in each), "muted"))
        if x.lacking:
            P.add(label("Missing values: " + "; ".join(f"{a}: {', '.join(b)}" for a, b in x.lacking.items()) + ".", "warn"))
        rows = list(dict.fromkeys(x.notes)) + ["Steady flight, nose first, at the hottest place this stack covers" if use.any() else "This stack is not on the model yet, so a place near the nose is assumed",
                                               "Paths on the Test Range are checked second by second"]
        P.add(label("\n".join("• " + n + "." for n in rows), "muted"))

    def material_dialog(self):
        d = MaterialDialog(self, self.p.mats()[self.s.layers[self.layer_i].material], self.freq())
        if d.exec() and d.material():
            self.add_material(d.material())

    def material_table(self, f=None):
        if not f:
            f, _ = QFileDialog.getOpenFileName(self, "Import material", documents(), "Material tables (*.csv *.s2p *.ts)")
        if not f:
            return
        f = Path(f)
        try:
            if f.suffix.lower() != ".csv":
                got = sparam.read_touchstone(f)
                if got[1].shape[1] < 2:
                    raise ValueError("both S11 and S21 are needed, so the file must hold two ports")
                d = TouchstoneDialog(self, f, got)
                if d.exec() and d.out:
                    self.add_material(d.out)
                    if d.warnings:
                        self.win.message(". ".join(d.warnings), "warn")
                return
            n, ok = QInputDialog.getText(self, "Material name", "Name")
            if ok and n.strip():
                self.add_material(import_table(str(f), n.strip()))
        except (ValueError, OSError, ZeroDivisionError) as e:
            self.win.message(f"The table could not be read: {e}", "error")

    def add_material(self, m):
        if m.name in self.p.mats() and m.name not in self.p.materials:
            m.name += " (custom)"
        self.win.begin("Add material")
        self.p.materials[m.name] = m
        ls = list(self.s.layers)
        ls[self.layer_i] = replace(ls[self.layer_i], material=m.name, sheet_ohm=None)
        self.put_stack(replace(self.s, layers=ls), "Add material", "same")
        self.later()

    def layer_tile(self, P):
        l = self.preview_stack().layers[self.layer_i]
        if l.sheet_ohm is not None:
            P.add(label("A thin sheet has no relief of its own.", "muted"))
            return
        if l.material == PEC:
            P.add(label("Relief on metal is calculated, with an error of about a tenth of the reflected wave in tests.", "muted"))
        top = max(self.p.wavelengths())

        def size(v):
            self.put_stack(replace(self.s, tile=v), "Change tile size", "tile")
            self.later()
        t = P.field("Tile side", Number(self.s.tile or top / 2, "mm", 1000, 1e-4, max(top, self.s.tile or 0) * 1000, 4, fn=size))
        t.setToolTip("Shared by every layer in this stack. The limit is the longest wavelength on the test range")

        def pat(v):
            if v == "image":
                f, _ = QFileDialog.getOpenFileName(self, "Height image", documents(), "Images (*.png *.jpg *.bmp *.tif)")
                if not f:
                    self.later()
                    return
                from ..terrain import _read_image
                try:
                    im = _read_image(f)
                except ValueError as e:
                    self.win.message(str(e), "error")
                    return
                i = (np.arange(N * 2) * im.shape[1] // (N * 2)), (np.arange(N * 2) * im.shape[0] // (N * 2))
                im = im[::-1].T[np.ix_(*i)]
                im = ((im - im.min()) / max(np.ptp(im), 1e-9)).astype(np.float32).astype(float)
                self.put_layer("Change pattern", True, pattern=v, image=im, depth=l.depth or l.thickness / 2)
            else:
                self.put_layer("Change pattern", True, pattern=v, depth=0.0 if v == "flat" else l.depth or l.thickness / 2)
        P.head("Preset patterns")
        P.add(gallery(l, pat))
        if l.pattern == "rough":
            P.field("RMS height", Number(l.depth, "mm", 1000, 0, 1e4, 4, fn=lambda v: self.put_layer("Change roughness", True, depth=v)))
            P.field("Correlation length", Number(l.corr, "mm", 1000, 1e-4, 1e5, 4, fn=lambda v: self.put_layer("Change roughness", True, corr=v))).setToolTip(
                "Distance along the surface over which the height stays similar")
            P.add(label("A random surface that never repeats. Its scattered power is added without phase.", "muted"))
        elif l.pattern != "flat":
            if l.pattern == "formula":
                tx = QLineEdit(l.formula)
                tx.setToolTip("x and y run from 0 to 1 across one repeat. Use + - * / ^, sin, cos, sqrt, exp, abs, min, max and pi. "
                              "Heights are scaled to the depth")

                def formula():
                    if self.layer_i is not None and tx.text() != self.s.layers[self.layer_i].formula:
                        try:
                            formula_heights(tx.text(), *np.meshgrid(np.linspace(0, .99, 9), np.linspace(0, .99, 9)))
                        except ValueError as e:
                            self.win.message(str(e), "error")
                            return
                        self.win.message("")
                        self.put_layer("Change formula", True, formula=tx.text())
                tx.editingFinished.connect(formula)
                P.field("Height", tx)
            if l.pattern in ("cut-off pyramids", "honeycomb"):
                comb = l.pattern == "honeycomb"
                P.field("Wall at the top" if comb else "Flat top", Number(l.top, "% of pattern length", 100, 0, 95, 2,
                                                                          fn=lambda v: self.put_layer("Change pattern", True, top=v)))
                if comb:
                    P.field("Wall at the bottom", Number(l.foot, "% of pattern length", 100, 0, 95, 2,
                                                         fn=lambda v: self.put_layer("Change pattern", True, foot=v)))
                    P.add(label("Six-sided cells. The tile is 1.73 times longer along its second side.", "muted"))
            P.field("Depth", Number(l.depth, "mm", 1000, 0, 1e5, 4, fn=lambda v: self.put_layer("Change depth", True, depth=v)))
            P.field("Repeats per tile", Number(l.repeats, "", 1, 1, 12, 0, fn=lambda v: self.put_layer("Change repeats", True, repeats=int(v))))
            if self.s.tile:
                P.field("Pattern length", Number(self.s.tile / max(1, l.repeats), "mm", 1000, 1e-4, 1e6, 4, fn=self.set_length)).setToolTip(
                    "The tile and the repeats of every layer are chosen so that all patterns fit")

            def shift(i):
                def f(v):
                    q = list(self.s.layers[self.layer_i].offset)
                    q[i] = v
                    self.put_layer("Shift pattern", True, offset=tuple(q))
                return f
            P.field("Shift", row(*(Number(l.offset[i], "%", 100, 0, 100, 1, fn=shift(i)) for i in (0, 1)))).setToolTip("Along the tile's two sides")
        if self.s.textured():
            def method(v):
                self.put_stack(replace(self.s, method=v), "Change method")
                self.later()
            P.field("Method", Choice([(n, k) for k, n in METHODS.items()], self.s.method, method)).setToolTip(
                "How relief is calculated for the whole stack. Automatic suits nearly every case")
        P.head("Sculpt")
        o = self.tool
        c = self.canvas = TileCanvas(o, l.thickness)
        c.set(l.sculpt, pattern_heights(replace(l, sculpt=None)))

        def choose(k, names, tips=None):
            """Buttons of which one is down, for the setting k of the tool."""
            bs = {}

            def pick(v):
                setattr(o, k, v)
                for n, b in bs.items():
                    b.setChecked(n == v)
                c.drop_line()
            for v, t in names.items():
                bs[v] = button(t, lambda v=v: pick(v), (tips or {}).get(v), checkable=True)
                bs[v].setChecked(getattr(o, k) == v)
            return bs.values()
        P.add(row(*choose("mode", {k: k.capitalize() for k in ("raise", "lower", "smooth", "flatten")},
                          {"flatten": "Levels what the brush covers to the height under the cursor where you pressed"})))
        P.add(row(*choose("square", {False: "Round", True: "Square"}),
                  *choose("hard", {False: "Soft edge", True: "Hard edge"}, {False: "Fades out toward the rim", True: "Full strength up to the rim"})))
        P.add(row(*choose("line", {False: "Freehand", True: "Straight line"},
                          {True: "Click two points, or drag from one to the other. With Snap on, they jump to the grid or to the end of an earlier line"})))
        P.add(c)
        c.started.connect(self.draft_mark)
        c.previewed.connect(self.stage_tile_sculpt)
        c.sculpted.connect(self.stage_tile_sculpt)
        c.pointed.connect(self.point_brush)
        pending = self.has_pending_tile_sculpt(self.mid, self.stack_i)
        self.tile_apply_b = button("Apply stack to model", lambda: self.apply_tile_sculpt(), primary=True)
        self.tile_discard_b = button("Discard changes", lambda: self.discard_tile_sculpt(), "Every change to this stack since it was last applied")
        self.tile_apply_b.setEnabled(pending)
        self.tile_discard_b.setEnabled(pending)
        P.add(row(self.tile_apply_b, self.tile_discard_b))
        P.field("Brush size", Number(o.radius, "% of tile", 100, 1, 100, 0, fn=lambda v: setattr(o, "radius", v)))
        P.field("Strength", Number(c.amount(), "mm per stroke", 1000, 1e-5, 1e4, 4, fn=lambda v: setattr(o, "amount", v))).setToolTip(
            "How far one stroke raises or lowers. Passing over a place again before you let go adds nothing")

        def grid(v):
            o.grid = int(v)
            c.update()
        P.field("Grid", row(Choice([("None", 0)] + [(str(k), k) for k in (2, 4, 8, 16, 32)], o.grid, grid),
                            check("Snap", o.snap, lambda on: setattr(o, "snap", on), "The brush's centre jumps to the nearest crossing of the grid")))
        fill = Number(0.0, "mm", 1000, -1e4, 1e4, 4)
        P.add(row(button("Flatten tile", lambda: c.whole(0.0), "The whole tile level, with no relief"),
                  button("Fill to height", lambda: c.whole(fill.value() / 1000), "The whole tile level, this far above the unsculpted layer"), fill))
        self.tile_clear_b = button("Clear sculpting", lambda: (self.stage_tile_sculpt(None, True), self.later()))
        self.tile_clear_b.setEnabled(l.sculpt is not None)
        P.add(self.tile_clear_b)
        for w in interfaces(self.s)[1]:
            P.add(label(w, "warn"))

    def point_brush(self, at):
        """Mark the place of the brush on the layer preview. at: (u, v) in tile sides, or None."""
        mark = None if at is None else (*at, self.tool.radius, self.tool.square)
        for w in (self.sandwich, self.section):
            w.point(mark)

    def set_length(self, v):
        """Give this layer's pattern its own length, and find a tile that all the patterns fit."""
        s = self.s
        ids = [i for i, l in enumerate(s.layers) if l.textured() and not l.rough()]
        want = [v if i == self.layer_i else s.tile / max(1, s.layers[i].repeats) for i in ids]
        got = shared_tile(want, max(max(self.p.wavelengths()), s.tile)) if ids else None
        if got is None:
            self.win.message("No tile up to the longest wavelength fits all the patterns at that length", "warn")
        else:
            ls = list(s.layers)
            for i, r in zip(ids, got[1]):
                ls[i] = replace(ls[i], repeats=int(r))
            self.put_stack(replace(s, tile=got[0], layers=ls), "Change pattern length", "length")
            self.win.message(f"The tile is now {got[0] * 1000:.4g} mm")
        self.later()

    def covering(self, P):
        m, s = self.m, self.s
        P.head("Covering the model")
        on = m.face_stack == self.stack_i
        n, every = (len(np.unique(m.part[on])), len(np.unique(m.part))) if m.cad else (int(on.sum()), len(m.F))
        P.add(label(f"This stack covers {n:,} of {every:,} faces.", "muted"))

        k = (len(np.unique(m.part[sorted(self.faces)])) if self.faces else 0) if m.cad else len(self.faces)
        a = button(f"Apply to selection ({k:,} face{'' if k == 1 else 's'})", lambda: self.put_on(sorted(self.faces), self.stack_i))
        a.setEnabled(bool(self.faces))
        P.add(a)
        if self.faces:
            on = np.bincount(m.face_stack[sorted(self.faces)], minlength=len(m.stacks))
            i = int(on.argmax())
            if i != self.stack_i:
                def show():
                    if self.settle_draft():
                        self.stack_i, self.layer_i = i, None
                        self.later()
                P.add(row(label(f"The chosen faces {'mostly ' if (on > 0).sum() > 1 else ''}have “{m.stacks[i].name}” now.", "muted"),
                          button("Show that stack", show, "Open the stack that is on these faces, instead of putting this one on them")))
        if s.part == "Body" and not s.special():
            P.add(button("Apply to whole body", lambda: self.put_on(parts.body_faces(m), self.stack_i),
                         "Windows, intakes and exhausts keep theirs, and so do control surfaces and covers that were given their own"))
        mats = [PEC, AIR] + sorted(k for k in self.p.mats() if k not in (PEC, AIR))
        P.field("Body behind it", Choice([("Metal", PEC), ("Nothing: thin sheet", AIR)] + [(k, k) for k in mats[2:]], s.base,
                                         lambda v: (self.put_stack(replace(self.s, base=v), "Change body"), self.later())))
        if s.base != PEC:
            P.add(label("Waves that pass through the surface are not followed further.", "muted"))
        if s.textured():
            P.field("Pattern direction", Choice([("Automatic", None)] + [(f"{a}°", float(a)) for a in range(0, 180, 15)], s.direction,
                                                lambda v: (self.put_stack(replace(self.s, direction=v), "Change direction"), self.align())))
            P.add(check("Fade relief at sharp edges and seams", s.fade,
                        lambda v: (self.put_stack(replace(self.s, fade=v), "Change fading"), self.later())))
            P.add(button("Find best directions", self.align, "Try several directions on each area and keep the lowest average RCS"))

    def put_on(self, faces, i):
        """Give faces a stack. A stack for windows or engines also says what the faces are."""
        if i == self.stack_i and not self.apply_tile_sculpt():       # as shown here, with the changes not yet applied
            return
        faces = both_faces(self.m, faces)
        self.win.begin("Apply stack")
        self.put(parts.lay(self.m, faces, i))
        self.later()

    def align(self):
        q = self.p.snapshot()
        m, f, mats = q.model(self.mid), self.freq(), q.mats()

        def done(d):
            if self.p.model(m.id) is None or len(self.p.model(m.id).F) != len(d):
                return
            self.win.begin("Pattern direction", "align")
            self.put(replace(self.p.model(m.id), face_dir=d))
            self.win.message("Pattern directions updated")
            if self.mid == m.id:
                self.refresh()
        self.win.start(lambda prog, stop: best_direction(m, Body.of(m), f, mats=mats, progress=prog), done, "Trying pattern directions")

    # ------------------------------------------------------------ drawing
    def draw(self):
        v, m = self.view, self.m
        self.sel.check()
        v.remove("n_", "e_sel", "e_plane", "s_", "x_", "h_", "m_plane", "l_")
        self.hot_at = None
        if m is None:
            v.remove("m_", "e_")
            self._base = None
            v.corner_text("tl", "No model yet")
            v.corner_text("br", "")
            v.corner_text("bl", "")
            v.redraw()
            return
        trial = self.tools.shown()
        if self.tools.active():
            m = trial or m
        layers = self.tabs.index() == 1
        v.corner_text("tl", (self.quick or "") if not layers else "")
        tex = [i for i in np.unique(m.face_stack) if m.stacks[i].textured()] if layers else []
        base = (m.V, m.F, m.face_stack, m.face_dir, m.tags, [k["part"] for k in m.marks], layers, theme.name(), [(s.part, s.tile, s.direction) for s in m.stacks], bool(self.faces) and bool(tex), trial is not None)
        if tex or self._base is None or any(a is not b for a, b in zip(base[:5], self._base[:5])) or base[5:] != self._base[5:]:
            self.draw_base(m, layers, tex, trial is not None)
            self._base = base
        if self.tools.active():                        # nothing can be chosen while a preview is open
            v.corner_text("br", "Preview" if trial is not None else "The model as it was")
            v.redraw()
            return
        if tex and len(self.seams):
            v.lines("s_seam", m.V, self.seams, "weak", 2, front=True)
            v.corner_text("tl", "Yellow lines: seams where the pattern fades out")
        if self.faces:
            self.draw_faces()
        note = [f"Selected: {len(self.faces):,} face{'' if len(self.faces) == 1 else 's'}"] if self.faces and not m.cad else []
        if not layers:
            self.draw_plane()
            self.draw_names()
            ids = self.shown_nodes()
            if self.mode == "Node" and 0 < len(ids) < 60_000:
                v.points("n_all", m.V[ids], "muted", 8 if m.cad else 5)
            if self.mode == "Edge":
                e = self.shown_edges()
                if len(e):
                    v.lines("x_sharp", m.V, e, "text", 2, .7, front="near" if m.cad else True)
                for k, colour in (("tail", "accent"), ("not", "error")):    # marks for the airflow's wake
                    segs = np.asarray(((m.air or {}).get("edges") or {}).get(k, []), float).reshape(-1, 3)
                    if len(segs):
                        v.lines(f"x_mark{k}", segs, np.arange(len(segs)).reshape(-1, 2), colour, 4, front=True)
                if self.edges:
                    e = np.array(sorted(self.edges))
                    v.lines("x_rim", m.V, e, "text", 8, front=True)
                    v.lines("e_sel", m.V, e, "pick", 5, front=True)
                    note = [f"Selected: {len(e):,} edge pieces"] if not m.cad else note
            if self.nodes:                             # a ring and a dot, so that they show on any colour
                p = m.V[sorted(self.nodes)]
                v.points("n_ring", p, "text", 17, round_=False)
                v.points("n_sel", p, "pick", 12, round_=False)
                note = [f"Selected: {len(p):,} node{'' if len(p) == 1 else 's'}"]
            if m.locked.any():
                v.points("n_lock", m.V[m.locked], "weak", 9, round_=False)
                note.append("Yellow nodes are locked")
        v.corner_text("br", ". ".join(note), "text" if note else "muted")
        self.op.draw()
        v.redraw()

    def draw_base(self, m, layers, tex, trial):
        """The surface itself. It is made again only when it changed, because a fine mesh takes a moment."""
        v = self.view
        v.remove("m_", "e_")
        t, n, a = face_geometry(m.V, m.F)
        if layers:
            col = np.array([theme.rgb(theme.SERIES[i % len(theme.SERIES)]) for i in range(len(m.stacks))])[m.face_stack]
        else:
            plain = np.array(theme.rgb("mesh"))
            col, part = np.tile(plain, (len(m.F), 1)), parts.part_of(m)
            for k, (key, _) in PART_COLOURS.items():
                col[part == k] = .45 * plain + .55 * np.array(theme.rgb(key))
            col[np.isin(part, list(LEFT_OUT.values()))] = .2 * plain + .8 * np.array(theme.rgb("sky"))
        if m.cad:                                      # no triangles show: shade round faces smoothly
            n = round_normals(m, n, a)
            col = np.repeat(col, 3, 0)
        sh = .55 + .28 * n[:, 2] + .16 * n[:, 0] - .1 * n[:, 1]
        rgb = (np.clip(col * (.2 + .95 * sh[:, None]), 0, 1) * 255).astype(np.uint8)
        if m.cad:
            v.mesh("m_body", t.reshape(-1, 3), np.arange(3 * len(t)).reshape(-1, 3), rgb=rgb, light=False)
            n = n.reshape(-1, 3, 3)[:, 0]
        else:
            v.mesh("m_body", m.V, m.F, rgb=rgb, light=False)
        self.seams = []
        if tex:
            tm = tile_map(m)
            for i in tex:
                f = np.nonzero(m.face_stack == i)[0]
                st = m.stacks[i]
                h = interfaces(st)[0][-1]
                im = height_image(h, theme.SERIES[i % len(theme.SERIES)]).transpose(1, 0, 2)
                off = n[f][:, None] * m.size() * 2e-4
                v.mesh(f"m_tex{i}", (t[f] + off).reshape(-1, 3), np.arange(len(f) * 3).reshape(-1, 3), uv=(tm.uv[f] / st.sides()).reshape(-1, 2),
                       image=im, color="#ffffff", light=False, opacity=.8 if self.faces else 1)
            self.seams = tm.seams
        if m.cad:
            if len(m.wire):
                v.lines("e_back", m.V, m.wire[:, :2], "edge", 1, .18, front=True)
                v.lines("e_all", m.V, m.wire[:, :2], "edge", 2, .95, front="near")
        elif len(m.F) < (200_000 if trial else 40_000):
            e = np.unique(np.sort(np.concatenate([m.F[:, [0, 1]], m.F[:, [1, 2]], m.F[:, [2, 0]]]), 1), axis=0)
            v.lines("e_all", m.V, e, "edge", 1, .55 if not layers else .25, front="near" if trial or len(m.F) > 3000 else True)

    def draw_faces(self):
        """Chosen faces in a colour nothing else has, with a line round them. Very small ones also get a dot."""
        v, m = self.view, self.m
        f = np.array(sorted(self.faces))
        F = m.F[f]
        v.mesh("x_sel", m.V, F, "pick", opacity=.6, light=False, over=True)
        e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
        _, i, c = np.unique(np.sort(e, 1), axis=0, return_index=True, return_counts=True)
        twin = self.sel.twin(f)
        if len(twin):
            v.mesh("x_twin", m.V, m.F[twin], "pick", opacity=.25, light=False, over=True)
        if (c == 1).any():
            v.lines("x_edge", m.V, e[i[c == 1]], "pick", 3, front="near")
        if len(f) <= 200 and not m.cad:
            at = m.V[F]
            v.points("x_dot", at[np.ptp(at, axis=1).max(1) < .02 * m.size()].mean(1), "pick", 8, round_=False)

    def draw_names(self):
        """The front, the two sides of the mirror plane, and what faces are marked as."""
        v, m = self.view, self.m
        lo, hi = m.V.min(0), m.V.max(0)
        c, s = (lo + hi) / 2, m.size()
        a, b = np.array([hi[0] + .04 * s, c[1], c[2]]), np.array([hi[0] + .2 * s, c[1], c[2]])
        tip = [b + [-.05 * s, y * .02 * s, z * .02 * s] for y, z in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        v.lines("l_front", np.array([a, b, *tip]), [[0, 1]] + [[1, k] for k in range(2, 6)], "accent", 3)
        v.label("l_front_t", b, "Front", "accent", 15)
        p = self.show_plane or m.mirror
        if p is not None:
            q = np.asarray(p[:3])
            k = int(np.argmax(np.abs(q)))
            one, two = (("Front half", "Back half"), ("Left", "Right"), ("Top", "Bottom"))[k] if abs(q[k]) > .99 else ("First side", "Second side")
            if q[k] < 0:
                one, two = two, one
            mid, reach = c - q * (c @ q - p[3]), .3 * float(np.ptp(m.V @ q)) + .03 * s
            up = [0, 0, .55 * (hi[2] - lo[2])] if k != 2 else [.4 * (hi[0] - lo[0]), 0, 0]
            for i, (name, way) in enumerate(((one, 1), (two, -1))):
                at = mid + way * reach * q + up
                v.lines(f"l_side{i}", np.array([mid + up, at]), [[0, 1]], "accent", 2)
                v.label(f"l_side{i}_t", at, name, "text", 15)
        names = {}
        for i, _, ps in surfaces.marked(m):
            for j, p in enumerate(ps):
                v.lines(f"l_hinge{i}_{j}", p.line(), [[0, 1]], "s4", 4, front=True)
        for i, (part, name, on, _) in enumerate(parts.kinds(m)[:-1]):
            names[part] = 1
            v.label(f"l_mark{i}", m.V[m.F[on]].mean((0, 1)), name, "text", 12)
        v.corner_text("bl", ", ".join(f"{n}: {w}" for n, (_, w) in PART_COLOURS.items() if n in names))

    def draw_plane(self):
        """The mirror plane, a little larger than the model."""
        m, p = self.m, self.show_plane or self.m.mirror
        if p is None or (self.tabs.index() == 1 and not self.show_plane):
            return
        n = np.asarray(p[:3])
        x = np.cross(n, [0, 0, 1.0]) if abs(n[2]) < .9 else np.array([1.0, 0, 0])
        x /= np.linalg.norm(x)
        y, c = np.cross(n, x), (m.V.min(0) + m.V.max(0)) / 2
        c = c - n * (c @ n - p[3])
        a, b = (.58 * max(np.ptp(m.V @ u), .25 * m.size()) for u in (x, y))
        q = np.array([c + i * a * x + j * b * y for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
        self.view.mesh("m_plane", q, [[0, 1, 2], [0, 2, 3]], "accent", opacity=.13, light=False)
        self.view.lines("e_plane", q, [[0, 1], [1, 2], [2, 3], [3, 0]], "accent", 1, .6)


def round_normals(m, n, a):
    """A normal for every corner of every triangle, (3 F, 3), the same for neighbours on one real face."""
    key = m.part[:, None] * len(m.V) + m.F
    _, at = np.unique(key, return_inverse=True)
    at = at.reshape(-1)
    s = np.zeros((at.max() + 1, 3))
    np.add.at(s, at, np.repeat(n * a[:, None], 3, 0))
    return (s / np.maximum(np.linalg.norm(s, axis=1, keepdims=True), 1e-300))[at]


def pattern_icon(k, l):
    """Picture of a pattern, lit from the side."""
    n = 64
    x = replace(l, pattern=k, depth=1.0, repeats=2 if k in ("bumps", "dimples", "pyramids", "cut-off pyramids", "ribs", "waves") else 1,
                offset=(0.0, 0.0), sheet_ohm=None, geometry_on=True)
    if k == "rough":
        h = np.random.default_rng(3).normal(size=(n, n))
        for _ in range(3):
            h = sum(np.roll(h, (a, b), (0, 1)) for a in (-1, 0, 1) for b in (-1, 0, 1)) / 9
    elif k == "image" and l.image is None:
        u = np.linspace(-1, 1, n)
        h = (np.hypot(*np.meshgrid(u, u + .35, indexing="ij")) < .5) * 1.0 + (np.abs(u)[:, None] < .25 + .5 * (u < 0)[None]) * .5
    else:
        h = raw_heights(x, n)
    a = np.ascontiguousarray(height_image(h)[:, ::-1].transpose(1, 0, 2))
    return QIcon(QPixmap.fromImage(QImage(a.tobytes(), n, n, 3 * n, QImage.Format.Format_RGB888)))


def material_pixmap(name, n=128):
    a = looks.picture(name, n)
    return QPixmap.fromImage(QImage(a.tobytes(), n, n, 3 * n, QImage.Format.Format_RGB888))


def with_pictures(c):
    """A list of materials with each one's picture before its name."""
    c.setIconSize(QSize(18, 18))
    for i in range(c.count()):
        if c.itemData(i):
            c.setItemIcon(i, QIcon(material_pixmap(c.itemData(i), 64)))
    return c


def about(name, m, f):
    """Picture of a material and what it is, in plain words. m: None for a film, which has no bulk values."""
    w = QWidget()
    g = QGridLayout(w)
    g.setContentsMargins(0, 2, 0, 2)
    g.setHorizontalSpacing(10)
    pic = label("")
    pic.setPixmap(material_pixmap(name).scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    pic.setToolTip("Roughly what it looks like. Made by the program, for the eye only")
    x = looks.look(name)
    said = looks.describe(m, f) if m is not None else [("What it is", x.what + "."), ("How it behaves", x.feel + "."), ("Common uses", x.uses + ".")] if x else []
    g.addWidget(pic, 0, 0, Qt.AlignmentFlag.AlignTop)
    g.addWidget(label("<br>".join(f"<b>{h}</b>: {t}" for h, t in said[:2])), 0, 1, Qt.AlignmentFlag.AlignTop)
    g.addWidget(label("<br>".join(f"<b>{h}</b>: {t}" for h, t in said[2:])), 1, 0, 1, 2)
    g.addWidget(label("The picture is approximate and changes no result.", "muted"), 2, 0, 1, 2)
    g.setColumnStretch(1, 1)
    return w


def gallery(l, pick):
    """The built-in patterns as pictures, the layer's own one down. pick(name) is called with the one clicked."""
    w = QWidget()
    g = QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    g.setSpacing(4)
    for i, k in enumerate(PATTERNS):
        b = QToolButton()
        b.setText(SHORT.get(k, k.capitalize()))
        b.setToolTip(NAMES.get(k, k.capitalize()))
        b.setIcon(pattern_icon(k, l))
        b.setIconSize(QSize(40, 40))
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        b.setStyleSheet("padding: 3px;")
        b.setCheckable(True)
        b.setChecked(k == l.pattern)
        b.clicked.connect(lambda *_, k=k, b=b: (b.setChecked(k == l.pattern), pick(k)))
        g.addWidget(b, i // 4, i % 4)
    return w


class Sandwich(View3D):
    """The stack as isometric tiles. The layer under the mouse separates from the rest."""
    from PySide6.QtCore import Signal as _S
    picked = _S(object)

    def __init__(self):
        super().__init__()
        self.camera.ParallelProjectionOn()
        self.st, self.sel, self.hot, self.slabs, self.closed = None, None, None, [], []
        self.mark = self.top = None                      # the brush (u, v, radius, square), and the surface it is on
        self.hovered.connect(self.on_hover)
        self.clicked.connect(lambda p, m: self.picked.emit(self.at(p)))
        self.min_dist, self.max_dist = .2, 5
        self.camera.SetPosition(3, -3, 2.45)
        self.camera.SetFocalPoint(0, 0, 0)
        self.camera.SetParallelScale(.95)

    def set(self, stack, sel):
        self.st, self.sel = stack, sel
        self.build()

    def leaveEvent(self, e):
        if self.hot is not None:
            self.hot = None
            self.build()

    def build(self):
        self.restyle()
        self.remove("l", "t")
        self.slabs, self.closed, self.top = [], [], None
        st = self.st
        if st is None:
            self.redraw()
            return
        z = interfaces(st)[0]
        tile = st.tile or 1.0
        k = 1 / tile                                      # the tile is drawn 1 wide, and heights to the same scale
        high = np.ceil(4 * z[-1].max() * k) / 4 if st.tile else 0.0      # in steps, so the view holds still under the brush
        k = k if st.tile else .62 / max(z[-1].max(), 1e-9)
        n = len(z[0])
        i = np.linspace(0, n - 1, 33).round().astype(int)
        u = i / (n - 1) - .5
        X, Y = np.meshgrid(u, u, indexing="ij")
        show = self.hot if self.hot is not None else self.sel
        items = [(-1, np.full_like(X, -.16), np.zeros_like(X))]
        for j, l in enumerate(st.layers):
            items.append((j, z[j][np.ix_(i, i)] * k, z[j + 1][np.ix_(i, i)] * k if l.sheet_ohm is None else z[j][np.ix_(i, i)] * k + .012))
        lift = 0.0
        out = []
        for j, lo, hi in items:
            if show is not None and (j == show or j == show + 1) and j > -1:
                lift += .34
            elif j > -1:
                lift += .035
            out.append((j, lo + lift, hi + lift))
        mid = (out[0][1].min() + out[-1][2].max()) / 2
        for m, (j, lo, hi) in enumerate(out):
            shut = items[m][1] + .035 * m, items[m][2] + .035 * m
            self.closed.append((j, *_slab(X, Y, shut[0] - .3, shut[1] - .3)[:2]))
            lo, hi = lo - mid, hi - mid
            c = np.array(theme.rgb("hidden" if j < 0 else theme.SERIES[(j + 1) % len(theme.SERIES)]))
            V, F, sh = _slab(X, Y, lo, hi)
            if show is not None and j != show:
                c = c * .55 + np.array(theme.rgb("sky")) * .45
            self.mesh(f"l{j}", V, F, rgb=(np.clip(c * sh[:, None], 0, 1) * 255).astype(np.uint8), light=False)
            self.slabs.append((j, V, F))
            if j == show and j >= 0:
                self.top = hi
                r = np.concatenate([np.arange(33), np.arange(33) * 33 + 32, 32 * 33 + np.arange(32, -1, -1), np.arange(32, -1, -1) * 33])
                self.lines("lrim", V[r], np.c_[np.arange(len(r) - 1), np.arange(1, len(r))], "accent", 2, front=True)
        self.camera.SetParallelScale(1.25 * (.35 + .433 * (max(high, .25 if st.tile else .62) + .84 + .035 * len(st.layers))))    # the same whether open or shut
        name = "" if show is None else "Body" if show < 0 else f"{show + 1}. {st.layers[show].label()}" + (
            "" if st.layers[show].sheet_ohm else f", {st.layers[show].thickness * 1000:.3g} mm")
        self.corner_text("tl", name, "text", 13)
        self.corner_text("br", f"Tile {tile * 1000:.4g} mm. Heights to scale" if st.tile and st.layers else "", size=11)
        self.corner_text("bl", f"Total {st.thickness() * 1000:.4g} mm" if st.layers else "Body only", size=11)
        self.draw_mark()
        self.redraw()

    def point(self, mark):
        """Where the brush is on the sculpting map: (u, v, radius, square), or None."""
        if mark != self.mark:
            self.mark = mark
            self.draw_mark()
            self.redraw()

    def draw_mark(self):
        """The brush's rim and centre on the chosen layer. It wraps round the tile's edges, as the brush does."""
        self.remove("lbrush")
        if self.mark is None or self.top is None:
            return
        u, v, r, square = self.mark
        t = np.linspace(0, 2 * np.pi, 97)
        c, s = np.cos(t), np.sin(t)
        if square:
            c, s = np.array([c, s]) / np.maximum(np.abs(c), np.abs(s))
        P = np.c_[np.r_[u, u + r * c], np.r_[v, v + r * s]]
        Q, n = P % 1, len(self.top) - 1
        i = np.round(Q * n).astype(int)
        V = np.c_[Q - .5, self.top[i[:, 0], i[:, 1]] + .004]
        e = np.c_[np.arange(1, 97), np.arange(2, 98)]
        e = e[(np.floor(P[e[:, 0]]) == np.floor(P[e[:, 1]])).all(1)]          # not across the tile where it wraps
        if len(e):
            self.lines("lbrush", V, e, "weak", 2.5, front=True)
        self.points("lbrushc", V[:1], "weak", 8)

    def at(self, p, slabs=None):
        """Layer under a widget position."""
        o, d = self.ray(p)
        best = (1e18, None)
        for j, V, F in self.slabs if slabs is None else slabs:
            t = V[F]
            e1, e2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
            h = np.cross(d, e2)
            a = (e1 * h).sum(1)
            a = np.where(np.abs(a) < 1e-12, 1e-12, a)
            s = o - t[:, 0]
            u = (s * h).sum(1) / a
            q = np.cross(s, e1)
            v = (q @ d) / a
            w = (e2 * q).sum(1) / a
            ok = (u >= 0) & (v >= 0) & (u + v <= 1) & (w > 0)
            if ok.any() and w[ok].min() < best[0]:
                best = (w[ok].min(), j)
        return best[1] if best[1] is not None and best[1] >= 0 else None

    def on_hover(self, p):
        h = self.at(p)
        if h != self.hot and self.hot is not None and self.at(p, self.closed) == self.hot:
            return                                  # it opened and moved away from under a still mouse
        if h != self.hot:
            self.hot = h
            self.build()


class Section(QWidget):
    """The stack cut open along the tile. Places where a layer had to be thickened are hatched and named."""
    from PySide6.QtCore import Signal as _S
    picked = _S(object)

    def __init__(self):
        super().__init__()
        self.st, self.sel, self.row, self.mark = None, None, 0, None
        self.setMinimumHeight(230)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set(self, stack, sel):
        self.st, self.sel = stack, sel
        if stack is not None:
            self.z = interfaces(stack)[0]
            self.thin = [np.zeros(self.z[0].shape, bool) if l.sheet_ohm else self.z[i + 1] - self.z[i] < .021 * l.thickness
                         for i, l in enumerate(stack.layers)]
            n = sum(t.sum(0) / max(t.sum(0).max(), 1) for t in self.thin) if self.thin else np.zeros(1)
            self.row = int(np.argmax(n)) if np.max(n) > 0 else len(self.z[0]) // 2     # cut through the worst place
        self.update()

    def point(self, mark):
        """Where the brush is: the cut goes through it, with a line at its place."""
        self.mark = mark
        self.update()

    def _row(self):
        n = len(self.z[0])
        return self.row if self.mark is None else int(self.mark[1] * n) % n

    def _scale(self):
        """(width drawn, px for each m of height, y of the body's surface, how many times heights are enlarged).

        To scale. Only a stack too thin to see is enlarged, by a round number that follows its average thickness, so
        the picture does not stretch as the relief grows."""
        w, h, top = self.width() - 24, max(self.height() - 130, 20), max(float(self.z[-1].max()), 1e-9)
        if not self.st.tile:
            return w, h / top, self.height() - 56, None
        k, thick = w / self.st.tile, max(self.st.thickness(), 1e-9)
        s = next((s for s in (a * 10 ** b for b in range(7) for a in (1, 2, 5)) if thick * k * s >= 30), 1)
        fit = min(1.0, h / (top * k * s))
        return w * fit, k * s * fit, self.height() - 56, s

    def paintEvent(self, _):
        if self.st is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, k, base, large = self._scale()
        j, n, bad, full = self._row(), len(self.z[0]), [], self.width() - 24
        x = 12 + np.linspace(0, w, n)
        line = lambda a: [QPointF(u, base - v * k) for u, v in zip(x, a[:, j])]
        p.fillRect(QRectF(12, base, w, 22), theme.q("hidden"))
        for i, l in enumerate(self.st.layers):
            c = theme.q(theme.SERIES[(i + 1) % len(theme.SERIES)])
            lo, hi = line(self.z[i]), line(self.z[i + 1])
            if l.sheet_ohm:
                p.setPen(QPen(c, 4 if i == self.sel else 2.5))
                p.drawPolyline(QPolygonF(hi))
                continue
            p.setPen(QPen(theme.q("accent"), 2.5) if i == self.sel else QPen(theme.q("panel"), 1))
            p.setBrush(c)
            p.drawPolygon(QPolygonF(lo + hi[::-1]))
            if self.thin[i].any():
                bad.append(f"{i + 1}. {l.label()}")
        for i, t in enumerate(self.thin):              # on top, so later layers do not hide the marks
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(theme.q("error"), Qt.BrushStyle.BDiagPattern))
            for a in np.nonzero(t[:, j])[0]:
                p.drawRect(QRectF(x[a] - w / n / 2, base - self.z[i + 1][a, j] * k - 9, w / n + 1, 18))
        if self.mark is not None:
            u = 12 + self.mark[0] % 1 * w
            r = self.mark[2] * w
            y = base - self.z[-1][:, j].max() * k - 10
            p.setPen(QPen(theme.q("weak"), 2))
            p.drawLine(QPointF(u, y), QPointF(u, base))
            p.drawLine(QPointF(max(u - r, 12), y), QPointF(min(u + r, 12 + w), y))
        s = self.sel
        p.setPen(theme.q("text"))
        left = Qt.AlignmentFlag.AlignLeft
        p.drawText(QRectF(12, 6, full, 18), left, "Cut through the tile" if s is None or s >= len(self.st.layers) else f"{s + 1}. {self.st.layers[s].label()}")
        if bad:
            p.setPen(theme.q("error"))
            p.drawText(QRectF(12, 24, full, 18), left, "Hatched: too thin, so thickened. " + ", ".join(bad))
        p.setPen(theme.q("window"))
        p.drawText(QRectF(16, base + 2, w, 18), left, "Body")
        p.setPen(theme.q("muted"))
        if self.st.layers and self.st.tile:
            p.drawText(QRectF(12, base + 28, full, 18), left, f"Tile {self.st.tile * 1000:.4g} mm wide. Heights are drawn "
                       + (f"{large:,} times larger" if large > 1 else "to scale"))

    def mousePressEvent(self, e):
        if self.st is None:
            return
        w, k, base, _ = self._scale()
        n = len(self.z[0])
        a = int(np.clip((e.position().x() - 12) / w * n, 0, n - 1))
        h = (base - e.position().y()) / k
        hit = [i for i in range(len(self.st.layers)) if self.z[i][a, self._row()] <= h <= self.z[i + 1][a, self._row()]]
        self.picked.emit(hit[0] if hit else None)


def _slab(X, Y, lo, hi):
    """Closed block between two height maps, with simple shading per face."""
    n = X.shape[0]
    V = np.concatenate([np.c_[X.ravel(), Y.ravel(), hi.ravel()], np.c_[X.ravel(), Y.ravel(), lo.ravel()]])
    i = np.arange(n * n).reshape(n, n)
    a, b, c, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
    top = np.concatenate([np.c_[a, b, c], np.c_[a, c, d]])
    F = [top, top[:, ::-1] + n * n]
    for r in (i[:, 0], i[-1, :], i[::-1, -1], i[0, ::-1]):
        F += [np.c_[r[:-1], r[:-1] + n * n, r[1:] + n * n], np.c_[r[:-1], r[1:] + n * n, r[1:]]]
    F = np.concatenate(F)
    _, nn, _ = face_geometry(V, F)
    sh = .78 + .22 * nn[:, 0] - .12 * nn[:, 1]
    k = len(top)
    sh[:k] = .86 - .45 * nn[:k, 0] - .45 * nn[:k, 1]         # side light, so relief shows on the top face
    return V, F, np.clip(sh, .2, 1.15)


__all__ = ["ModelTab", "QMessageBox", "QListWidget"]
