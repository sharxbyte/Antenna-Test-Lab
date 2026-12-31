"""What every tab shares: background work, formula boxes, the polar plot, and drawing an antenna."""
from __future__ import annotations

import re

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QLineEdit, QSplitter, QVBoxLayout, QWidget

from .. import params as P
from . import plots, theme
from .widgets import Job, Number, Panel, remember


class Runner(QObject):
    """One job at a time for a tab. A new one stops the old one; its result is never shown."""

    def __init__(self, app):
        super().__init__(app)
        self.app, self.job, self.waiting = app, None, None

    def start(self, fn, done, what, failed=None):
        """fn(progress, stop) runs in the background; done(result) in the window."""
        if self.job is not None:
            self.job.stopped, self.waiting = True, (fn, done, what, failed)
            return
        j = self.job = Job(fn)
        box = {}
        j.finished_ok.connect(lambda r: box.update(ok=r))
        j.failed.connect(lambda t: box.update(bad=t))
        j.progressed.connect(lambda x: self.app.progress(self, x, what))
        j.finished.connect(lambda: self._over(j, box, done, failed, what))
        self.app.progress(self, 0.0, what)
        j.start()

    def _over(self, j, box, done, failed, what):
        self.job = None
        j.deleteLater()
        nxt, self.waiting = self.waiting, None
        if nxt:
            self.start(*nxt)
            return
        self.app.progress(self, None, what)
        if "ok" in box and not j.stopped:
            done(box["ok"])
            return
        if box.get("bad"):
            self.app.say(box["bad"], True)
        elif j.stopped:
            self.app.say("Stopped")
        if failed:
            failed(box.get("bad") or "")

    def stop(self):
        self.waiting = None
        if self.job is not None:
            self.job.stopped = True

    def busy(self):
        return self.job is not None

    def wait(self):
        self.stop()
        if self.job is not None:
            self.job.wait(20_000)


def resizable(table, settings, key, widths=None):
    """Columns the user can drag wider or narrower, that keep their widths between sessions. The last one fills the rest."""
    from PySide6.QtWidgets import QHeaderView
    h = table.horizontalHeader()
    h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    h.setStretchLastSection(True)
    h.setMinimumSectionSize(36)
    old = settings.value(key)
    if old:
        try:
            for i, x in enumerate(str(old).split(",")[:table.columnCount()]):
                table.setColumnWidth(i, max(36, int(x)))
        except ValueError:
            settings.remove(key)                           # written by something else: start again from the usual widths
    else:
        for i in range(table.columnCount()):
            table.setColumnWidth(i, (widths or {}).get(i, 110))
    h.sectionResized.connect(lambda *_: settings.setValue(key, ",".join(str(table.columnWidth(i)) for i in range(table.columnCount()))))


class Later(QTimer):
    """Calls a function once, a moment after the last of several changes."""

    def __init__(self, parent, fn, ms=250):
        super().__init__(parent)
        self.setSingleShot(True)
        self.setInterval(ms)
        self.timeout.connect(fn)


class Formula(QLineEdit):
    """A length or number typed as a formula. The answer shows in the tip; a wrong formula turns red, is said in the status bar
    (through `complain`, set by the window) and is not used. A bare number in a length box takes the unit the box showed."""
    complain = None
    BARE = re.compile(r"\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s*")
    ENDS = re.compile(r"(?:\d|\.)\s*(" + P._WORDS + r")\s*$", re.IGNORECASE)

    def __init__(self, text, fn, known=None, tip="", length=True, unit="m", blank=""):
        """blank: what an empty box means, shown greyed in it; empty: an empty box is wrong."""
        super().__init__(str(text))
        self.fn, self.known, self.tip, self.length, self.unit, self.last = fn, known or (lambda: {}), tip, length, unit, str(text)
        self.blank = blank
        self.setPlaceholderText(blank)
        self.setMinimumWidth(80)
        self.editingFinished.connect(self._done)
        self.show_value()

    def value(self):
        """The number, or None for an empty box that may be empty."""
        if self.blank and not self.text().strip():
            return None
        return P.evaluate(self.text(), self.known())

    def show_value(self):
        try:
            v = self.value()
            t = self.blank if v is None else P.show(v, self.unit) if self.length else f"{v:.6g}"
            self.setStyleSheet("")
        except ValueError as e:
            t = str(e)
            self.setStyleSheet(f"border-color: {theme.c('error')};")
        self.setToolTip((f"{self.tip}\n= {t}\nFormulas may use f (MHz), wavelength, the names here, and units: mm, cm, m, in, ft, 8' 9\"."
                         + (f"\nA bare number means {self.bare_unit()}" if self.length else "")).strip())

    def bare_unit(self):
        """The unit a bare number typed here means: the one the box showed, else the window's."""
        m = self.ENDS.search(self.last)
        return m[1] if m else ("ft" if self.unit == "ft" else "m")

    def _done(self):
        t = self.text().strip()
        if self.length and self.BARE.fullmatch(t) and float(t) != 0:
            t = f"{t} {self.bare_unit()}"
            self.setText(t)
        if t == self.last:
            return
        self.show_value()
        try:
            self.value()
        except ValueError as e:
            self.refuse(str(e))
            return
        why = self.fn(t)                               # fn may refuse a good formula with a reason, such as a tube longer than its element
        if isinstance(why, str):
            self.refuse(why)
            return
        self.last = t

    def refuse(self, why):
        """Mark the box wrong and say why; the old value stays in use."""
        self.setStyleSheet(f"border-color: {theme.c('error')};")
        self.setToolTip(f"{self.tip}\nNot used: {why}".strip())
        if Formula.complain:
            Formula.complain(f"Not used: {why}")


class Tab(QWidget):
    """A tab: a panel of controls on the left, a middle, and a panel of results on the right, with dividers that can be dragged."""
    title = ""

    def __init__(self, app):
        super().__init__()
        self.app, self.run = app, Runner(app)
        self.panel, self.side = Panel(), Panel()
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.middle = self.make_middle()
        for w in (self.panel, self.middle, self.side):
            self.split.addWidget(w)
        self.split.setSizes([330, 900, 380])
        self.split.setStretchFactor(1, 1)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.split)
        remember(self.split, app.settings, type(self).__name__)
        self.stale = True

    @property
    def p(self):
        return self.app.p

    def make_middle(self):
        return QWidget()

    def refresh(self):
        """Build the controls again from the project."""

    def shown(self):
        if self.stale:
            self.stale = False
            self.refresh()

    def changed(self):
        self.app.changed()

    def metres(self, value, fn, lo=-1e6, hi=1e6, tip="", digits=None):
        """A length box in the user's unit."""
        ft = self.app.unit == "ft"
        n = Number(value, "ft" if ft else "m", 1 / .3048 if ft else 1.0, lo, hi, 2 if digits is None else digits, .1, fn)
        if tip:
            n.setToolTip(tip)
        return n

    def length(self, m):
        return P.show(m, self.app.unit)

    def far(self, m):
        return f"{m / 1609.344:,.3g} mi" if self.app.unit == "ft" else f"{m / 1000:,.3g} km"


def set_list(panel, get, put, rows, name):
    """A chooser for one of several things, kept in step with the project."""
    from .widgets import Choice
    return panel.field(name, Choice([(t, i) for i, t in enumerate(rows)], get(), put))


# ------------------------------------------------------------ polar plot

class Polar(QWidget):
    """Gain round a circle in dB. Series: (name, angles in degrees, dB, colour key, dash)."""

    def __init__(self, title, up="", height=230):
        super().__init__()
        self.title, self.up, self.series, self.top, self.span, self.mouse = title, up, [], 0.0, 40.0, None
        self.setMinimumHeight(height)
        self.setMouseTracking(True)

    def set(self, series, top=None):
        self.series = series
        v = [np.max(s[2]) for s in series] or [0.0]
        self.top = float(np.ceil(max(v) / 2) * 2) if top is None else top
        self.update()

    def _box(self):
        r = min(self.width() - 60, self.height() - 50) / 2
        return self.width() / 2, 28 + (self.height() - 40) / 2, max(r, 10)

    def _at(self, deg, g):
        cx, cy, r = self._box()
        q = np.clip((np.asarray(g, float) - self.top + self.span) / self.span, 0, 1) * r
        a = np.radians(deg)
        return cx + q * np.cos(a), cy - q * np.sin(a)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy, r = self._box()
        p.setPen(theme.q("text"))
        p.drawText(QRectF(4, 0, self.width() - 8, 18), Qt.AlignmentFlag.AlignLeft, self.title)
        for k in range(1, 5):
            q = r * k / 4
            p.setPen(QPen(theme.q("line"), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), q, q)
            p.setPen(theme.q("muted"))
            p.drawText(QPointF(cx + 3, cy - q + 12), f"{self.top - self.span * (1 - k / 4):g}")
        for a in range(0, 360, 30):
            c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
            p.setPen(QPen(theme.q("line"), 1))
            p.drawLine(QPointF(cx, cy), QPointF(cx + r * c, cy - r * s))
            p.setPen(theme.q("muted"))
            p.drawText(QRectF(cx + (r + 14) * c - 16, cy - (r + 12) * s - 8, 32, 16), Qt.AlignmentFlag.AlignCenter, f"{a}°")
        x0 = 4
        for n, a, g, col, dash in self.series:
            x, y = self._at(a, g)
            p.setPen(QPen(theme.q(col), 2, plots.DASH[dash]))
            p.drawPolyline(QPolygonF([QPointF(u, v) for u, v in zip(x, y)]))
            if len(self.series) > 1:
                p.drawLine(QPointF(x0, self.height() - 8), QPointF(x0 + 20, self.height() - 8))
                p.setPen(theme.q("text"))
                p.drawText(QPointF(x0 + 25, self.height() - 4), n)
                x0 += 40 + p.fontMetrics().horizontalAdvance(n)
        if self.mouse is not None and self.series:
            a = np.degrees(np.arctan2(cy - self.mouse.y(), self.mouse.x() - cx)) % 360
            t = []
            for n, ang, g, col, _ in self.series:
                i = int(np.argmin(np.abs((np.asarray(ang) - a + 180) % 360 - 180)))
                x, y = self._at(ang[i], g[i])
                p.setPen(QPen(theme.q("panel"), 2))
                p.setBrush(theme.q(col))
                p.drawEllipse(QPointF(float(x), float(y)), 5, 5)
                t.append(f"{g[i]:.1f} dBi at {ang[i] % 360:g}°")
            p.setPen(theme.q("text"))
            p.drawText(QRectF(4, 0, self.width() - 8, 18), Qt.AlignmentFlag.AlignRight, "   ".join(t))

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        self.update()

    def leaveEvent(self, _):
        self.mouse = None
        self.update()


def cuts(r, facts):
    """(azimuth angles, gain) through the strongest height, and (elevation angles, gain) through the strongest bearing."""
    i = int(np.argmin(abs(r.theta - facts["theta"])))
    n = len(r.phi) - 1
    j = int(round(facts["phi"] / (r.phi[1] - r.phi[0]))) % n
    az = r.phi, r.gain[i]
    front, back = r.gain[:, j], r.gain[:, (j + n // 2) % n]
    el = np.r_[90 - r.theta, 90 + r.theta[::-1]], np.r_[front, back[::-1]]
    order = np.argsort(el[0] % 360, kind="stable") if r.ground == "free" else np.argsort(el[0], kind="stable")
    ang = (el[0] % 360 if r.ground == "free" else el[0])[order]
    g = el[1][order]
    if r.ground == "free":
        ang, g = np.r_[ang, ang[0] + 360], np.r_[g, g[0]]
    return az, (ang, g)


# ------------------------------------------------------------ in three dimensions

def antenna(view, name, model, result=None, place=(0, 0, 0), turn=0.0, scale=1.0, width=3):
    """Draw an antenna's wires, shaded by current where it is known, with its feed and its boom."""
    a = np.radians(turn)
    R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]) * scale
    place = np.asarray(place, float)
    view.remove(name)
    if result is not None and len(result.pos):
        h = result.way * result.size[:, None] / 2
        V = np.concatenate([result.pos - h, result.pos + h]) @ R.T + place
        n = len(result.pos)
        I = np.abs(result.amps)
        view.lines(f"{name}_wires", V, np.c_[np.arange(n), np.arange(n) + n], "mesh", width, front="near",
                   rgb=plots._mix([theme.c("muted"), theme.c("s1"), theme.c("s5"), theme.c("s2")], I / max(I.max(), 1e-30)))
    else:
        V = np.array([q for w in model.wires for q in (w.a, w.b)], float) @ R.T + place
        view.lines(f"{name}_wires", V, np.arange(len(V)).reshape(-1, 2), "mesh", width, front="near")
    if model.boom:
        V = np.array([q for a_, b_, _ in model.boom for q in (a_, b_)], float) @ R.T + place
        view.lines(f"{name}_boom", V, np.arange(len(V)).reshape(-1, 2), "muted", width)
    F = [np.add(model.wires[x.wire].a, np.subtract(model.wires[x.wire].b, model.wires[x.wire].a) * x.at) for x in model.feeds]
    view.points(f"{name}_feed", np.array(F) @ R.T + place, "pick", 9)
    L = [np.add(model.wires[x.wire].a, np.subtract(model.wires[x.wire].b, model.wires[x.wire].a) * x.at) for x in model.loads]
    if L:
        view.points(f"{name}_load", np.array(L) @ R.T + place, "s5", 8)
    for k, x in enumerate(model.lines):
        e = [np.add(model.wires[i].a, np.subtract(model.wires[i].b, model.wires[i].a) * at) for i, at in ((x.a, x.at_a), (x.b, x.at_b))]
        view.lines(f"{name}_line{k}", np.array(e) @ R.T + place, [[0, 1]], "s3", 2)


def lobes(view, name, level, theta, phi, place, size, span=30.0, opacity=.45, stops=None, turn=0.0):
    """A strength in every direction as a surface: its distance from the middle shows `level` (dB, 0 at the strongest) down to
    `span` dB below it. A smaller span stretches the differences, so the lobes and the way it points stand out."""
    q = np.clip((np.asarray(level, float) + span) / span, 0, 1)
    t, f = np.radians(theta)[:, None], np.radians(np.asarray(phi, float) + turn)[None, :]
    V = (np.stack([np.sin(t) * np.cos(f), np.sin(t) * np.sin(f), np.cos(t) * np.ones_like(f)], -1) * q[..., None] * size).reshape(-1, 3) + np.asarray(place, float)
    m, n = q.shape
    i = (np.arange(m - 1)[:, None] * n + np.arange(n - 1)).ravel()
    F = np.concatenate([np.c_[i, i + n, i + n + 1], np.c_[i, i + n + 1, i + 1]])
    view.mesh(name, V, F, rgb=plots.shade(q.ravel()) if stops is None else plots._mix(stops, q.ravel()), opacity=opacity, smooth=True)


def pattern(view, name, r, place, size, opacity=.45, span=30.0, turn=0.0):
    """The gain in every direction as a surface: its distance from the middle is the gain, down to `span` dB below the strongest."""
    lobes(view, name, r.gain - r.gain.max(), r.theta, r.phi, place, size, span, opacity, turn=turn)


def grid(view, size, step=None, z=0.0, name="grid"):
    """A square of lines on the ground."""
    step = step or 10 ** np.floor(np.log10(max(size, 1e-6)))
    if size / step > 12:
        step *= 2
    n = int(np.ceil(size / step))
    x = np.arange(-n, n + 1) * step
    V, S = [], []
    for u in x:
        V += [[u, x[0], z], [u, x[-1], z], [x[0], u, z], [x[-1], u, z]]
    S = np.arange(len(V)).reshape(-1, 2)
    view.lines(name, np.array(V), S, "grid", 1, .35)
    return step


def arrows(view, name, P0, vec, color, width=2, opacity=1.0):
    """Arrows from points along vectors."""
    P0, vec = np.atleast_2d(P0).astype(float), np.atleast_2d(vec).astype(float)
    L = np.linalg.norm(vec, axis=1, keepdims=True)
    ok = L[:, 0] > 1e-9 * max(L.max(), 1e-30)
    P0, vec, L = P0[ok], vec[ok], L[ok]
    n = len(P0)
    if not n:
        view.remove(name)
        return
    u = vec / L
    side = np.cross(u, [0, 0, 1.0])
    s = np.linalg.norm(side, axis=1, keepdims=True)
    side = np.where(s > .05, side / np.maximum(s, 1e-9), [1.0, 0, 0])
    tip = P0 + vec
    V = np.concatenate([P0, tip, tip - vec * .28 + side * L * .12, tip - vec * .28 - side * L * .12])
    i = np.arange(n)
    view.lines(name, V, np.concatenate([np.c_[i, i + n], np.c_[i + n, i + 2 * n], np.c_[i + n, i + 3 * n]]), color, width, opacity, front="near")


def pointer(view, name, P0, vec, color, sides=12):
    """One solid arrow from P0 along vec: a round shaft and a cone, so it never reads as a wire or a line."""
    P0, vec = np.asarray(P0, float), np.asarray(vec, float)
    L = float(np.linalg.norm(vec))
    if L <= 0:
        view.remove(name)
        return
    u = vec / L
    a = np.cross(u, [0, 0, 1.0]) if abs(u[2]) < .9 else np.cross(u, [1.0, 0, 0])
    a /= np.linalg.norm(a)
    b = np.cross(u, a)
    t = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = np.cos(t)[:, None] * a + np.sin(t)[:, None] * b
    neck = P0 + vec * .65
    shaft, head = .035 * L, .11 * L
    V = np.concatenate([P0 + ring * shaft, neck + ring * shaft, neck + ring * head, [P0, neck, P0 + vec]])
    c0, cn, tip = 3 * sides, 3 * sides + 1, 3 * sides + 2
    F = []
    for k in range(sides):
        j = (k + 1) % sides
        F += [[k, j, sides + j], [k, sides + j, sides + k],          # shaft
              [c0, j, k],                                            # its back cap
              [cn, 2 * sides + k, 2 * sides + j],                     # the cone's base
              [2 * sides + k, tip, 2 * sides + j]]                    # the cone
    view.mesh(name, V, np.array(F), color, smooth=False)
