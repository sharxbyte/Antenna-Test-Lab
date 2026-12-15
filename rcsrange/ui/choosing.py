"""Choosing in the Model tab: the box round a selection, the menu of the right button, groups of faces, and what faces are."""
from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QInputDialog, QMenu, QTreeWidget, QTreeWidgetItem

from .. import parts as G
from ..model import delete_faces, extrude, merge_nodes, round_some
from ..stack import LEFT_OUT, PARTS
from . import keys
from .widgets import Choice, button, label, row

SHAPES = ("Rectangle", "Oval", "Lasso")
EDITABLE_PARTS = tuple(p for p in PARTS if p != "Control surface")
HELP = ("Window: starts as 5 mm of window glass, set in the Layers tab. Intakes and exhausts are physical openings for radar; they do not calculate thrust. "
        "The current airflow methods do not model flow through them. Existing control-surface marks remain static.")


class Choosing:
    """Belongs to the Model tab. before: what was chosen when the box was begun, or None without a box."""

    def __init__(self, tab):
        self.tab = tab
        self.before, self.add, self.live, self.next, self.of = None, False, False, 0.0, None
        self._twin = None
        v = tab.view
        v.started.connect(self.start)
        v.boxed.connect(self.boxed)
        v.confirmed.connect(self.confirm)
        v.asked.connect(self.ask)
        self.timer = QTimer(singleShot=True, interval=120)
        self.timer.timeout.connect(lambda: v.box is not None and self.boxed(v.outline(), True))
        v.moved.connect(self.camera_moved)

    def camera_moved(self):
        """Keep the last selection on the model instead of projecting its screen outline again."""
        if self.tab.view.box is not None:
            self.timer.stop()
            self.drop()

    # ------------------------------------------------------------ the box
    def start(self, mods):
        t = self.tab
        self.add = bool(mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        if self.before is None or self.add:            # adding to a box that is still open keeps what is in it
            self.before = set(t.nodes), set(t.faces), set(t.edges)
        self.of, self.next = t.m, 0.0
        t.op.sel = None
        t.confirm_b.show()

    def boxed(self, loop, final):
        t = self.tab
        if t.m is None or self.before is None or not final and time.monotonic() < self.next:
            return
        t0 = time.monotonic()
        new = t.within(loop)
        if self.add:
            new = new | self.before[("Node", "Face", "Edge").index(t.mode if t.mode != "Area" else "Face")]
        self.live = not final
        try:
            t.choose(new, final)
        finally:
            self.live = False
        self.next = time.monotonic() + 1.5 * (time.monotonic() - t0)

    def drop(self):
        """Take the box away. What is chosen stays."""
        self.before = self.of = None
        self.timer.stop()
        self.tab.view.drop_box()
        self.tab.confirm_b.hide()

    def check(self):
        """A box belongs to the surface it was drawn on."""
        m = self.tab.m
        if self.before is not None and (m is None or self.of.V is not m.V or self.of.F is not m.F):
            self.drop()

    def confirm(self):
        if self.before is not None:
            self.drop()
            self.tab.win.message(f"Selection confirmed: {self.words()}")

    def cancel(self):
        t, old = self.tab, self.before
        self.drop()
        t.nodes, t.faces, t.edges = old
        t.selection_changed()

    def words(self):
        t = self.tab
        n, w = (len(t.nodes), "node") if t.nodes else (len(t.edges), "edge piece") if t.edges else (len(t.faces), "face")
        if t.faces and t.m.cad:
            n = len(np.unique(t.m.part[sorted(t.faces)]))
        return f"{n:,} {w}{'' if n == 1 else 's'}" if n else "nothing"

    def twin(self, f):
        """The faces on the other side that an edit of some faces also changes."""
        m = self.tab.m
        if m.mirror is None or self.live:
            return f[:0]
        k = self._twin
        if k is None or k[0] is not m.V or k[1] is not m.F or k[2] != m.mirror or not np.array_equal(k[3], f):
            k = self._twin = m.V, m.F, m.mirror, f, np.setdiff1d(G.both_faces(m, f), f)
        return k[4]

    # ------------------------------------------------------------ changes
    def faces(self):
        return np.array(sorted(self.tab.faces), int)

    def choose_faces(self, faces):
        t = self.tab
        self.drop()
        if t.mode not in ("Face", "Area"):
            t.set_mode("Face")
        t.op.sel = None
        t.choose(set(map(int, faces)))

    def mark(self, part):
        f = self.faces()
        self.tab.do(f"Mark as {part.lower()}", lambda m: G.mark(m, f, part), False)

    def leave_out(self, what):
        """Leave the chosen faces out of the "wind", the "radar" or "both", or put them back with None."""
        f, before = self.faces(), self.tab.m
        self.tab.do("Put back" if what is None else LEFT_OUT[what].replace("Left", "Leave"), lambda m: G.leave_out(m, f, what), False)
        if self.tab.m is not before:
            self.tab.win.message("These faces count again in the wind and the radar" if what is None else
                                 f"{LEFT_OUT[what]}. They stay in the model, and the hole they leave is closed for the calculation")

    def group(self):
        f = self.faces()
        self.tab.do("Group faces", lambda m: G.group(m, f), False)

    def ungroup(self, g):
        self.tab.do("Ungroup", lambda m: G.ungroup(m, g), False)

    def rename(self, what, i, old):
        t, ok = QInputDialog.getText(self.tab, "Rename", "Name", text=old)
        if ok and t.strip() and t.strip() != old:
            self.tab.do("Rename", lambda m: G.rename(m, what, i, t.strip()), False)

    def merge(self):
        t, f, got, before = self.tab, self.faces(), [], self.tab.m

        def go(b, n, q, e):
            new, tri, moved = G.merge(b, q)
            got.append((tri, moved))
            return new
        t.edit("Merge into one flat face", go, faces=f)
        if t.m is not before:
            self.choose_faces(G.found(t.m, got[-1][0]))
            t.win.message(f"Merged into {'one flat face' if len(G.patches_of(t.m, self.faces())) and G.patches_of(t.m, self.faces()).max() == 0 else 'flat faces'}. "
                          f"Nodes moved by up to {got[-1][1] * 1000:.3g} mm")

    def extrude(self, h):
        self.tab.edit("Extrude", lambda m, n, q, _: extrude(m, q, h), faces=self.faces())

    def delete(self):
        self.tab.edit("Delete faces", lambda m, n, q, _: delete_faces(m, q), faces=self.faces())

    def merge_nodes(self):
        self.tab.edit("Merge nodes", lambda m, s, *_: merge_nodes(m, s), nodes=self.tab.picked_nodes())

    def round(self, r):
        t = self.tab
        e, c = np.array(sorted(t.edges), int).reshape(-1, 2), t.picked_nodes() if t.mode == "Node" else []
        t.edit("Round edges", lambda m, n, _, k: round_some(m, k, n, r), nodes=c, edges=e)

    def number(self, title, text, value, fn):
        v, ok = QInputDialog.getDouble(self.tab, title, text, value * 1000, -1e6, 1e6, 3)
        if ok:
            fn(v / 1000)

    # ------------------------------------------------------------ the menu
    def ask(self, pt):
        t = self.tab
        if t.m is None or t.tools.active():
            return
        self.menu().popup(t.view.mapToGlobal(pt.toPoint()))

    def menu(self):
        """What can be done with the selection. Only what applies is in it."""
        t, m = self.tab, self.tab.m
        M = self._menu = QMenu(t)
        later = lambda fn: lambda *_: QTimer.singleShot(0, fn)

        def put(menu, text, fn, on=None, enabled=True):
            a = menu.addAction(text, later(fn))
            a.setEnabled(enabled)
            if on is not None:
                a.setCheckable(True)
                a.setChecked(on)
            return a
        if t.op.sketch is not None:
            put(M, "Finish the outline", t.op.finish)
            put(M, "Cancel the outline", lambda: t.op.finish(False))
            return M
        some = bool(len(t.picked_nodes()))
        shape = t.tabs.index() == 0
        M.addAction(f"Selected: {self.words()}").setEnabled(False)
        if self.before is not None:
            put(M, "Confirm the selection\tEnter", self.confirm)
            put(M, "Undo this box\tEsc", self.cancel)
        M.addSeparator()
        if t.faces:
            f = self.faces()
            now = set(G.part_of(m)[f])
            k = M.addMenu("These faces are")
            for p in EDITABLE_PARTS:
                put(k, p, lambda p=p: self.mark(p), now == {p})
            k = M.addMenu("Leave out of")
            for what, text in (("wind", "The wind"), ("radar", "The radar and sonar"), ("both", "Both")):
                put(k, text, lambda what=what: self.leave_out(what), now == {LEFT_OUT[what]})
            put(k, "Nothing: put back", lambda: self.leave_out(None), enabled=bool(now & set(LEFT_OUT.values())))
            if len(m.stacks) > 1 or not shape:
                k = M.addMenu("Put on layers")
                for i, s in enumerate(m.stacks):
                    put(k, s.name, lambda i=i: t.put_on(f, i), bool((m.face_stack[f] == i).all()))
            M.addSeparator()
            put(M, "Group", self.group)
            held = sorted({int(g) for g in np.unique(m.tags[f, 0]) if g >= 0}, key=lambda g: m.groups[g]["name"])
            up = list(dict.fromkeys(x for g in held for x in G.chain(m, g)))
            if up:
                k = M.addMenu("Choose the whole group")
                for g in up:
                    put(k, m.groups[g]["name"], lambda g=g: self.choose_faces(np.nonzero(G.members(m, g))[0]))
                k = M.addMenu("Ungroup")
                for g in up:
                    put(k, m.groups[g]["name"], lambda g=g: self.ungroup(g))
            lab = t.patch()
            put(M, "Choose the whole smooth area", lambda: self.choose_faces(np.nonzero(np.isin(lab, np.unique(lab[f])))[0]))
            if shape:
                M.addSeparator()
                put(M, "Merge into one flat face", self.merge)
                put(M, "Extrude…", lambda: self.number("Extrude", "Distance in mm", m.size() * .1, self.extrude))
                put(M, "Delete faces\t" + keys.key("delete"), self.delete)
        if some and shape:
            s = t.picked_nodes()
            locked = int(m.locked[s].sum())
            if t.mode in ("Node", "Edge"):
                put(M, "Round edge…" if t.mode == "Edge" else "Round corner…", lambda: self.number("Round", "Radius in mm", m.size() * .02, self.round))
                if not m.cad and len(s) > 1:
                    put(M, "Merge nodes", self.merge_nodes)
            if locked < len(s):
                put(M, "Lock nodes\t" + keys.key("lock"), lambda: t.lock_nodes(True))
            if locked:
                put(M, "Unlock nodes", lambda: t.lock_nodes(False))
        M.addSeparator()
        if some:
            put(M, "Zoom to the selection\t" + keys.key("frame"), t.frame)
            put(M, "Choose nothing", t.select_none)
        else:
            put(M, "Show the whole model\t" + keys.key("home"), t.home)
        put(M, "Choose everything", t.select_all)
        M.addSeparator()
        k = M.addMenu("Choose")
        for x in t.modes:
            if shape or x in ("Face", "Area"):
                put(k, {"Node": "Nodes", "Edge": "Edges", "Face": "Faces", "Area": "Smooth areas"}[x], lambda x=x: t.set_mode(x), t.mode == x)
        k = M.addMenu("Drag draws")
        for x in SHAPES:
            put(k, x, lambda x=x: t.set_outline(x), t.view.shape == x)
        put(M, "Select through the surface", t.flip_behind, t.behind)
        return M

    # ------------------------------------------------------------ the panel
    def kind_field(self, P):
        m, f = self.tab.m, self.faces()
        now = set(G.part_of(m)[f])
        P.field("These faces are", Choice([(k, k) for k in EDITABLE_PARTS] + [(k, k) for k in now if len(now) == 1 and k not in EDITABLE_PARTS] + ([("Several kinds", None)] if len(now) > 1 else []), now.pop() if len(now) == 1 else None,
                                          lambda v: v and QTimer.singleShot(0, lambda: self.mark(v)))).setToolTip(HELP)

    def build(self, P):
        t, m = self.tab, self.tab.m
        f = self.faces()
        both = np.union1d(f, self.twin(f))             # a side and its mirror image count as one
        P.head("What faces are")
        rows = G.kinds(m)
        if len(rows) == 1:
            P.add(label("Everything is body. Choose faces and say what they are. The rest stays body.", "muted"))
        else:
            T = self.types = Rows(len(rows))
            pick = None
            for part, name, on, at in rows:
                n = len(np.unique(m.part[on])) if m.cad else len(on)
                i = QTreeWidgetItem([name if name.startswith(part) else f"{part}: {name}", f"{n:,}"])
                i.setData(0, Qt.ItemDataRole.UserRole, on)
                T.addTopLevelItem(i)
                if at[0] != "body" and len(f) and np.isin(on, both).all():
                    i.setSelected(True)
                    pick = (at, name) if pick is None else False
            T.chosen.connect(lambda: self.choose_faces(T.union()))
            P.add(T)
            if len(f) and (G.part_of(m)[f] != "Body").any():
                P.add(row(*([button("Rename…", lambda: self.rename(*pick[0], pick[1]))] if pick else []),
                          button("Make it body", lambda: self.mark("Body"), "Takes the type away. The faces get the layers of the body round them")))
        P.head("Groups")
        if not m.groups:
            P.add(label("Groups help to choose the same faces again, and can lie inside each other. They do not change the echo.", "muted"))
        else:
            T = self.tree = Rows(len(m.groups))
            items = {}
            has = {g: G.members(m, g) for g in range(len(m.groups))}
            for g in sorted(has, key=lambda g: len(G.chain(m, g))):
                n = len(np.unique(m.part[has[g]])) if m.cad else int(has[g].sum())
                i = items[g] = QTreeWidgetItem([m.groups[g]["name"], f"{n:,}"])
                i.setData(0, Qt.ItemDataRole.UserRole, np.nonzero(has[g])[0])
                up = m.groups[g]["parent"]
                items[up].addChild(i) if up >= 0 else T.addTopLevelItem(i)
            T.expandAll()
            on = np.zeros(len(m.F), bool)
            on[both] = True
            whole = [g for g in has if on[has[g]].all()]
            top = [g for g in whole if m.groups[g]["parent"] not in whole]
            for g in top:
                items[g].setSelected(True)
            T.chosen.connect(lambda: self.choose_faces(T.union()))
            P.add(T)
            if len(top) == 1:
                g = top[0]
                P.add(row(button("Rename…", lambda: self.rename("group", g, m.groups[g]["name"])),
                          button("Ungroup", lambda: self.ungroup(g), "What is in it moves up one level")))
        if len(f):
            P.add(button("Group", self.group, "Whole groups that are chosen go inside the new one"))


class Rows(QTreeWidget):
    """Names with a number beside them. Each row holds the faces it stands for. Ctrl+click takes several."""
    from PySide6.QtCore import Signal as _S
    chosen = _S()

    def __init__(self, n):
        super().__init__()
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setIndentation(16)
        self.setUniformRowHeights(True)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, self.header().ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, self.header().ResizeMode.ResizeToContents)
        self.setFixedHeight(min(max(n, 1), 8) * 26 + 8)
        self.itemClicked.connect(lambda *_: QTimer.singleShot(0, self.chosen.emit))

    def union(self):
        got = [i.data(0, Qt.ItemDataRole.UserRole) for i in self.selectedItems()]
        return np.unique(np.concatenate(got)) if got else np.zeros(0, int)


__all__ = ["Choosing", "QInputDialog", "QMenu", "SHAPES"]
