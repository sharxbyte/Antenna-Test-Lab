"""Parts of the Model tab that work on the whole shape: fewer faces with a live preview, which side is the front, and the size."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QSlider

from .. import simplify as S
from ..const import C0
from ..model import FRONTS, face_geometry, facing, scale_words
from ..openings import scaled, through, turned
from .widgets import Job, Number, button, check, label, row

LOW, HIGH = -5.0, -1.5              # ends of the slider: powers of ten of the model's size


class Simplify:
    """Belongs to the Model tab. job: the model made ready. result: what the view shows instead of the model."""

    def __init__(self, tab):
        self.tab = tab
        self.job = self.result = self.work = None
        self.of, self.faces = None, None
        self.distance, self.angle = 0.0, np.radians(5)
        self.close, self.flat, self.old = True, True, False
        self.again = False
        self.timer = QTimer(singleShot=True, interval=150)
        self.timer.timeout.connect(self.run)

    def active(self):
        """Whether a preview belongs to the model on show. One made for an earlier state is dropped."""
        if self.job is not None and (self.tab.m is None or self.of is not self.tab.m):
            self.cancel()
        return self.job is not None

    def shown(self):
        return self.result.model if self.active() and self.result is not None and not self.old else None

    # ------------------------------------------------------------ starting and ending
    def begin(self, auto=False):
        tab, m = self.tab, self.tab.m
        faces = sorted(tab.faces) if tab.faces and not auto and len(tab.faces) < len(m.F) else None
        got = []
        try:
            through(m, lambda b, n, f, e: (got.append((b, f)), b)[1], faces=faces)
        except ValueError as e:
            tab.win.message(str(e), "error")
            return
        b, faces = got[0]
        self.cancel()
        close = self.close and faces is None

        def ready(r):
            job, result = r
            if tab.m is not m:
                self.leave(job)
                return
            self.job, self.result, self.of, self.faces, self.old = job, result, m, faces, False
            tab.win.message("This is a preview. Nothing changes until you press Use this")
            if result is not None:
                self.distance = result.distance
                self.close = True
            else:
                self.distance = self.distance or 1e-3 * m.size()
                self.run()
            tab.refresh()

        def go(progress, stop):
            try:
                if len(b.F) >= S.LARGE:
                    j = S.Far(b, faces, close, auto, progress, stop)
                    return j, j.best
                if auto:
                    inner = len(b.stacks) > 1 and len(np.unique(b.face_stack)) > 1
                    j = S.Job(b, None, True, not inner, lambda x: progress(.5 * x), stop)
                    return j, S.auto(b, j, progress, stop)
                return S.Job(b, faces, close, False, progress, stop), None
            except S.Stopped:
                from ..simulate import Cancelled
                raise Cancelled
        tab.win.start(go, ready, "Looking for the lightest mesh that keeps the shape" if auto else "Getting the mesh ready")

    def cancel(self):
        self.timer.stop()
        if self.work is not None:
            self.work.stopped = True
        self.leave(self.job)
        self.job = self.result = self.of = self.faces = None

    @staticmethod
    def leave(job):
        """End the helper process of a large model's job."""
        if isinstance(job, S.Far):
            job.close()

    def apply(self):
        r, m = self.result, self.of
        if r is None or not r.keeps or self.work is not None:
            return
        self.cancel()
        if m.bare is not None and r.model is not None:
            self.tab.do("Simplify", lambda x: through(x, lambda b, *_: r.model))
        else:
            self.tab.do("Simplify", lambda x: r.model)
        self.tab.refresh()

    def stop(self):
        self.cancel()
        self.tab.later()

    def wait(self):
        """Before the window closes."""
        self.cancel()
        if self.work is not None:
            self.work.wait()

    # ------------------------------------------------------------ the live preview
    def change(self, **k):
        for n, v in k.items():
            setattr(self, n, v)
        self.timer.start()

    def run(self):
        if self.job is None:
            return
        if self.work is not None:                      # the newest setting wins
            self.work.stopped, self.again = True, True
            return
        j, d, a, flat = self.job, self.distance, self.angle, self.flat

        def go(progress, stop):
            j.stop = stop
            try:
                return j, j.preview(d, a, flat)
            except S.Stopped:
                return None
        w = self.work = Job(go)

        def end(r=None, error=None):
            w.wait()
            self.work, again, self.again = None, self.again, False
            if error:
                self.tab.win.message(error, "error")
            if r is not None and r[0] is self.job:
                self.result = r[1]
                self.tell()
                self.tab.draw()
            if again:
                self.run()
        w.finished_ok.connect(lambda r: end(r))
        w.failed.connect(lambda e: end(None, e))
        w.start()
        self.tell()

    def words(self):
        r = self.result
        if r is None:
            return "Working…"
        mm = lambda x: f"{x * 1000:,.0f} mm" if x >= 1 else f"{x * 1000:.3g} mm"
        out = [f"<b>{r.before:,} → {r.after:,} faces</b>" + (" (working…)" if self.work is not None else "")]
        out.append(f"99% of the surface stays within {mm(r.most)}, and all of it within {mm(r.moved)}.")
        share = lambda x: f"{100 * x:+.2f}%" if abs(x) >= 5e-5 else "unchanged"
        out.append(f"Surface area {share(r.area)}" + (f", volume {share(r.volume)}." if r.volume is not None else "."))
        if r.holes:
            out.append(f"{r.holes:,} hole{'s' if r.holes > 1 else ''} closed, the widest {mm(r.widest)} across.")
        if r.dropped:
            out.append(f"{r.dropped:,} loose bit{'s' if r.dropped > 1 else ''} removed.")
        out.append("The mesh is watertight." if r.closed else "The mesh has open edges.")
        if r.crossing:
            out.append(f"<b>{r.crossing:,} faces now cross others</b>: try a smaller distance.")
        if r.flipped:
            out.append(f"<b>{r.flipped:,} faces are turned round</b>: try a smaller distance.")
        if r.asked and r.keeps:
            out.append(f"At {mm(r.asked)} the surface would break or lose its shape, so {mm(r.distance)} is used.")
        if not r.keeps:
            out.append("<b>No distance tried keeps the surface whole and the volume within "
                       f"{100 * S.KEEP_SHAPE:.0f}%</b>, so this cannot be used. Try a smaller distance or Close holes.")
        f = self.tab.freq()
        if r.most > C0 / f / 16:
            out.append(f"At {f / 1e9:.4g} GHz, changes above {mm(C0 / f / 16)} (1/16 of a wave) can alter the echo.")
        return "<br>".join(out)

    def tell(self):
        try:
            self.text.setText(self.words())
            self.use.setEnabled(self.result is not None and self.result.keeps and self.work is None)
        except (AttributeError, RuntimeError):         # the panel was built again
            pass

    def build(self, P):
        tab, m = self.tab, self.tab.m
        if m.cad:                                      # a solid has no facets to merge
            return
        P.head("Fewer faces")
        if not self.active():
            some = tab.faces and len(tab.faces) < len(m.F)
            P.add(row(button("Auto", lambda: self.begin(True), "Finds the lightest closed mesh that keeps the shape: close holes, join parts that overlap, and merge facets. "
                                                               "You see the result before it is used"),
                      button("Merge similar facets…" if some else "Simplify by threshold…", self.begin,
                             ("Only the chosen faces. " if some else "") + "Facets that nearly match become one flat or curved surface. The view follows the threshold")))
            return
        size = self.of.size()
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(0, 1000)
        d = Number(self.distance, "mm", 1000, 0, 1e9, 4)
        at = lambda v: int(round(1000 * (np.log10(max(v / size, 1e-9)) - LOW) / (HIGH - LOW)))
        s.setValue(at(self.distance))

        def slid(v):
            self.change(distance=size * 10 ** (LOW + (HIGH - LOW) * v / 1000))
            d.set(self.distance)

        def typed(v):
            self.change(distance=v)
            s.blockSignals(True)
            s.setValue(at(v))
            s.blockSignals(False)
        s.valueChanged.connect(slid)
        d.valueChanged.connect(lambda v: typed(v / 1000))
        P.add(label("Only the chosen faces change." if self.job.partial else "The whole model changes.", "muted"))
        P.field("Threshold", d).setToolTip("How far a surface may move when facets merge")
        P.add(s)
        P.add(check("Average nearly flat areas into planes", self.flat, lambda on: (self.change(flat=on), tab.later())))
        if self.flat:
            P.field("Within", Number(self.angle, "°", float(np.degrees(1)), .1, 45, 1, 1, lambda v: self.change(angle=v))).setToolTip(
                "Facets whose directions differ by less than this can become one plane. Surfaces that curve more keep their curve")
        if not self.job.partial and not self.job.cleaned:
            P.add(check("Close holes", self.close, lambda on: (setattr(self, "close", on), self.begin()), "Makes the mesh watertight"))
        P.add(check("Show the model as it was", self.old, lambda on: (setattr(self, "old", on), tab.draw())))
        self.text = label(self.words(), "muted")
        P.add(self.text)
        self.use = button("Use this", self.apply, primary=True)
        P.add(row(self.use, button("Cancel", self.stop)))
        self.tell()


def front_and_size(tab, P):
    """Which side is the front, and how large the model is."""
    m = tab.m
    P.head("Front and size")
    P.add(label("The arrow in the view shows the front. Make another side the front:", "muted"))

    def turn(front, up=None):
        tab.do("Choose the front", lambda x: turned(x, facing(front, up)))
        tab.home()
    P.add(row(*(button(k, lambda k=k: turn(FRONTS[k])) for k in ("Back", "Left", "Right"))),
          row(*(button(k, lambda k=k: turn(FRONTS[k])) for k in ("Top", "Bottom")), button("Roll 90°", lambda: turn((1, 0, 0), (0, 1, 0)), "Turns the model about its length")))
    if tab.faces:
        def chosen():
            _, n, a = face_geometry(m.V, m.F[sorted(tab.faces)])
            w = (n * a[:, None]).sum(0)
            if np.linalg.norm(w) < 1e-3 * a.sum():
                tab.win.message("Those faces point every way, so they give no direction", "warn")
            else:
                turn(w)
        P.add(button("The chosen faces point forward", chosen, "Turns the model so that the faces you chose look straight ahead"))
    s = np.ptp(m.V, axis=0)
    for i, k in enumerate(("Length", "Width", "Height")):
        if s[i] > 1e-9 * m.size():
            P.field(k, Number(s[i], "mm", 1000, 1e-3, 1e9, 3, fn=lambda v, i=i: QTimer.singleShot(0, lambda: resize(tab, m, v / s[i])))).setToolTip(
                "Type the real size. The whole model grows or shrinks with it")
    if scale_words(m):
        P.add(label(f"The file is {scale_words(m)}: these are the sizes of the real thing", "muted"))


def resize(tab, m, k):
    if tab.m is m and k > 0 and abs(k - 1) > 1e-9:
        tab.do("Scale", lambda x: scaled(x, k), False)
        tab.home()
