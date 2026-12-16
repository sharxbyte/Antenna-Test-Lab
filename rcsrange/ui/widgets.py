"""Shared controls: forms, plots, the detection strips and the tile editor."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QBrush, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..simulate import STATES
from ..tile import footprint, height_at, sculpted, snap
from . import theme


def documents(name=""):
    """Where a file dialog starts: the user's Documents folder (with a suggested file name), never the folder the
    program runs from, so saved files are not left inside the installed program. RCSRANGE_DOCUMENTS overrides it
    (the tests use this so they never write into the real Documents folder)."""
    import os
    from pathlib import Path

    from PySide6.QtCore import QStandardPaths
    base = Path(os.environ.get("RCSRANGE_DOCUMENTS")
                or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home())
    return str(base / name) if name else str(base)


PROJECTS = "RCS Projects"


def projects(name=""):
    """Where projects are kept unless the user picks another place with Save as: an "RCS Projects" folder inside
    the Documents folder Windows reports for this user. The folder is made if it is missing."""
    from pathlib import Path
    base = Path(documents()) / PROJECTS
    base.mkdir(parents=True, exist_ok=True)
    return str(base / name) if name else str(base)


def free_name(folder, stem, suffix):
    """The first of "stem.suffix", "stem 2.suffix", ... that does not exist in folder, so a save never replaces
    another project."""
    from pathlib import Path
    folder, n = Path(folder), 1
    while (p := folder / (f"{stem}{suffix}" if n == 1 else f"{stem} {n}{suffix}")).exists():
        n += 1
    return p


def remember(splitter, settings, name):
    """Give a divider the sizes it had last time, and keep them when it is dragged. Children stay at least 40 px."""
    key = f"split/{name}"
    saved = settings.value(key)
    if saved:
        sizes = [int(v) for v in (saved if isinstance(saved, (list, tuple)) else str(saved).split(","))]
        if len(sizes) == splitter.count() and min(sizes) >= 40:
            splitter.setSizes(sizes)
    splitter.setChildrenCollapsible(False)
    splitter.splitterMoved.connect(lambda *_: settings.setValue(key, ",".join(str(v) for v in splitter.sizes())))
    return splitter


def label(text, kind=None, wrap=True):
    w = QLabel(text)
    w.setWordWrap(wrap)
    if kind:
        w.setObjectName(kind)
    return w


def button(text, fn=None, tip=None, primary=False, checkable=False):
    b = QPushButton(text)
    if primary:
        b.setObjectName("primary")
    if tip:
        b.setToolTip(tip)
    b.setCheckable(checkable)
    if fn:
        b.clicked.connect(lambda *_: fn())
    return b


def row(*ws, stretch=False):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    for x in ws:
        h.addWidget(x)
    if stretch:
        h.addStretch(1)
    return w


class Number(QDoubleSpinBox):
    """A number with a unit. scale turns the stored SI value into the shown one."""

    def __init__(self, value, unit="", scale=1.0, lo=-1e9, hi=1e9, digits=2, step=1.0, fn=None):
        super().__init__()
        self.k = scale
        self.setDecimals(digits)
        self.setRange(lo, hi)
        self.setSingleStep(step)
        self.setKeyboardTracking(False)
        self.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        if unit:
            self.setSuffix(f" {unit}")
        self.setMinimumWidth(70)
        self.set(value)
        if fn:
            self.valueChanged.connect(lambda v: fn(v / self.k))

    def set(self, v):
        self.blockSignals(True)
        self.setValue(v * self.k)
        self.blockSignals(False)

    def wheelEvent(self, e):                # scrolling the panel must not change values
        e.ignore()

    def textFromValue(self, v):
        s = f"{v:,.{self.decimals()}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s

    def valueFromText(self, t):
        try:
            return float(t.replace(self.suffix(), "").replace(",", "").strip())
        except ValueError:
            return self.value()


class Choice(QComboBox):
    def __init__(self, options, value=None, fn=None):
        """options: list of texts, or of (text, value)."""
        super().__init__()
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.fill(options, value)
        if fn:
            self.currentIndexChanged.connect(lambda *_: fn(self.value()))

    def fill(self, options, value=None):
        self.blockSignals(True)
        self.clear()
        for o in options:
            t, v = o if isinstance(o, tuple) else (o, o)
            self.addItem(t, v)
        i = next((i for i in range(self.count()) if self.itemData(i) == value), 0)
        self.setCurrentIndex(i)
        self.blockSignals(False)

    def value(self):
        return self.currentData()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(theme.q("muted"), 1.6))
        x, y = self.width() - 13, self.height() / 2
        p.drawPolyline(QPolygonF([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)]))

    def wheelEvent(self, e):
        e.ignore()


def check(text, value, fn, tip=None):
    c = QCheckBox(text)
    c.setChecked(value)
    if tip:
        c.setToolTip(tip)
    if fn:
        c.toggled.connect(fn)
    return c


class Switch(QCheckBox):
    """A sliding switch between two words. On is the right one."""

    def __init__(self, names, tip=None):
        super().__init__()
        self.names = names
        self.setToolTip(tip or "")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def widths(self):
        return [self.fontMetrics().horizontalAdvance(n) + 4 for n in self.names]

    def sizeHint(self):
        return QSize(sum(self.widths()) + 54, max(26, self.fontMetrics().height() + 8))

    minimumSizeHint = sizeHint

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        a, b = self.widths()
        on, h = self.isChecked(), self.height()
        for text, x, w, lit in ((self.names[0], 0, a, not on), (self.names[1], a + 54, b, on)):
            p.setPen(theme.q("text" if lit else "muted"))
            p.drawText(QRectF(x, 0, w, h), Qt.AlignmentFlag.AlignCenter, text)
        track = QRectF(a + 9, h / 2 - 9, 36, 18)
        p.setPen(QPen(theme.q("accent" if self.hasFocus() else "muted"), 1))
        p.setBrush(theme.q("hover"))
        p.drawRoundedRect(track, 9, 9)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.q("accent"))
        p.drawEllipse(QPointF(track.right() - 9 if on else track.left() + 9, h / 2), 6.5, 6.5)


class Panel(QScrollArea):
    """A scrolling column of controls that can be cleared and built again."""

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.reset()

    def reset(self):
        w = QWidget()
        w.setObjectName("panel")
        self.box = QVBoxLayout(w)
        self.box.setContentsMargins(12, 8, 12, 12)
        self.box.setSpacing(6)
        self.box.addStretch(1)
        self.setWidget(w)
        self._form = None

    def add(self, *ws):
        self._form = None
        for w in ws:
            self.box.insertWidget(self.box.count() - 1, w)      # above the stretch
        return ws[0]

    def head(self, t):
        return self.add(label(t, "head"))

    def field(self, name, w):
        if self._form is None:
            f = QWidget()
            self._form = QFormLayout(f)
            self._form.setContentsMargins(0, 0, 0, 0)
            self._form.setSpacing(6)
            self._form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            self._form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            self.box.insertWidget(self.box.count() - 1, f)
        self._form.addRow(name, w)
        return w


class Tabs(QWidget):
    """A row of text tabs. order: the numbers of the tabs from left to right, if not as they are listed."""
    changed = Signal(int)

    def __init__(self, names, order=None):
        super().__init__()
        self.order = list(order or range(len(names)))
        h = QHBoxLayout(self)
        h.setContentsMargins(4, 0, 4, 0)
        h.setSpacing(0)
        self.group = QButtonGroup(self)
        self.buttons = []
        for i, n in enumerate(names):
            b = QPushButton(n)
            b.setObjectName("tab")
            b.setCheckable(True)
            self.group.addButton(b, i)
            self.buttons.append(b)
        for i in self.order:
            h.addWidget(self.buttons[i])
        h.addStretch(1)
        self.buttons[0].setChecked(True)
        self.group.idClicked.connect(self.changed)

    def set(self, i):
        self.buttons[i].setChecked(True)
        self.changed.emit(i)

    def index(self):
        return self.group.checkedId()


def vline():
    f = QFrame()
    f.setFrameShape(QFrame.Shape.VLine)
    return f


class Job(QThread):
    """Runs one calculation away from the window."""
    progressed = Signal(float)
    staged = Signal(str)                         # the name of the stage the work has reached, for the status line
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn, self.stopped = fn, False

    def run(self):
        from ..simulate import Cancelled
        try:
            out = self.fn(self.tick, lambda: self.stopped)
        except Cancelled:
            self.failed.emit("")
        except Exception as e:                       # shown in the bottom bar; the window keeps working
            self.failed.emit(f"{type(e).__name__}: {e}" if not isinstance(e, (ValueError, OSError)) else str(e))
        else:
            self.finished_ok.emit(out)

    def tick(self, x, stage=None):
        """progress(share done) or progress(share done, name of the stage now begun)."""
        self.progressed.emit(x)
        if stage:
            self.staged.emit(stage)


# ---------------------------------------------------------------- plots

class AnglePlot(QWidget):
    """Level against azimuth, as a graph or round a circle. Follows the mouse with the values."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(280)
        self.setMouseTracking(True)
        self.az, self.series, self.unit, self.round, self.mouse = np.zeros(0), [], "dBsm", False, None

    def set(self, az, series, unit):
        """series: [(name, values in dB, colour key, dashed)]"""
        self.az, self.series, self.unit = np.asarray(az), series, unit
        self.update()

    def set_round(self, on):
        self.round = on
        self.update()

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        self.update()

    def leaveEvent(self, e):
        self.mouse = None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not len(self.az):
            return
        y = np.concatenate([s[1] for s in self.series])
        top = np.ceil((y.max() + .01) / 10) * 10
        lo = np.clip(np.floor(y.min() / 10) * 10, top - 70, top - 20)
        W, H = self.width(), self.height()
        x = 12
        for n, v, k, dash in self.series:            # legend
            p.setPen(QPen(theme.q(k), 2, Qt.PenStyle.DashLine if dash else Qt.PenStyle.SolidLine))
            p.drawLine(x, 12, x + 24, 12)
            p.setPen(theme.q("text"))
            p.drawText(x + 30, 17, n)
            x += 46 + p.fontMetrics().horizontalAdvance(n)
        if self.round:
            R, cx, cy = min(W, H - 30) / 2 - 22, W / 2, (H + 24) / 2
            at = lambda a, v: QPointF(cx - np.sin(np.radians(a)) * R * (max(v, lo) - lo) / (top - lo),
                                      cy - np.cos(np.radians(a)) * R * (max(v, lo) - lo) / (top - lo))
            for g in np.arange(lo + 10, top + 1, 10):
                r = R * (g - lo) / (top - lo)
                p.setPen(QPen(theme.q("line"), 1))
                p.drawEllipse(QPointF(cx, cy), r, r)
                p.setPen(theme.q("muted"))
                p.drawText(QPointF(cx + 3, cy - r + 12), f"{g:.0f}")
            for a, t in ((0, "Nose"), (90, "Left"), (180, "Tail"), (270, "Right")):
                q = QPointF(cx - np.sin(np.radians(a)) * (R + 12), cy - np.cos(np.radians(a)) * (R + 12))
                p.drawText(QRectF(q.x() - 30, q.y() - 9, 60, 18), Qt.AlignmentFlag.AlignCenter, t)
        else:
            L, T, w, h = 46, 28, W - 60, H - 54
            at = lambda a, v: QPointF(L + (a - self.az[0]) / (self.az[-1] - self.az[0]) * w, T + (top - max(v, lo)) / (top - lo) * h)
            for g in np.arange(lo, top + 1, 10):
                yy = at(self.az[0], g).y()
                p.setPen(QPen(theme.q("line"), 1))
                p.drawLine(QPointF(L, yy), QPointF(L + w, yy))
                p.setPen(theme.q("muted"))
                p.drawText(QRectF(0, yy - 9, L - 6, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{g:.0f}")
            span = self.az[-1] - self.az[0]
            step = 45 if span > 200 else 10
            for a in np.arange(np.ceil(self.az[0] / step) * step, self.az[-1] + 1, step):
                p.drawText(QRectF(at(a, lo).x() - 25, T + h + 4, 50, 18), Qt.AlignmentFlag.AlignCenter, f"{a:.0f}°")
        for n, v, k, dash in self.series:
            p.setPen(QPen(theme.q(k), 2, Qt.PenStyle.DashLine if dash else Qt.PenStyle.SolidLine))
            p.drawPolyline(QPolygonF([at(a, b) for a, b in zip(self.az, v)]))
        if self.mouse is not None:
            if self.round:
                a = np.degrees(np.arctan2(-(self.mouse.x() - cx), -(self.mouse.y() - cy)))
                i = int(np.argmin(np.abs((self.az - a + 180) % 360 - 180)))
            else:
                a = self.az[0] + (self.mouse.x() - L) / w * (self.az[-1] - self.az[0])
                i = int(np.argmin(np.abs(self.az - a)))
            txt = f"{self.az[i]:.0f}°   " + "   ".join(f"{n}: {v[i]:.1f} {self.unit}" for n, v, _, _ in self.series)
            p.setPen(Qt.PenStyle.NoPen)
            for n, v, k, _ in self.series:
                p.setBrush(theme.q(k))
                p.drawEllipse(at(self.az[i], v[i]), 4, 4)
            p.setPen(theme.q("text"))
            p.drawText(QRectF(0, 4, W - 12, 18), Qt.AlignmentFlag.AlignRight, txt)


# ---------------------------------------------------------------- detection strips

PATTERN = [Qt.BrushStyle.SolidPattern, Qt.BrushStyle.NoBrush, Qt.BrushStyle.BDiagPattern, Qt.BrushStyle.Dense6Pattern, None]


def state_rect(p, r, s):
    """Each state has its own pattern as well as its colour."""
    if s == 4:
        p.setPen(QPen(theme.q("muted"), 1))
        p.drawLine(QPointF(r.left() + 1, r.center().y()), QPointF(r.right() - 1, r.center().y()))
        return
    if s == 5:
        p.setPen(QPen(theme.q("muted"), 1, Qt.PenStyle.DotLine))
        p.drawLine(QPointF(r.left() + 1, r.center().y()), QPointF(r.right() - 1, r.center().y()))
        return
    c = theme.q(theme.STATE_KEYS[s])
    if s == 1:
        p.fillRect(r.adjusted(0, 0, 0, 0), theme.q(theme.STATE_KEYS[1], 60))
        p.setPen(QPen(c, 2))
        p.drawLine(r.topLeft() + QPointF(0, 1), r.topRight() + QPointF(0, 1))
        p.drawLine(r.bottomLeft() - QPointF(0, 1), r.bottomRight() - QPointF(0, 1))
        return
    p.fillRect(r, theme.q(theme.STATE_KEYS[s], 40 if s != 0 else 255))
    p.fillRect(r, QBrush(c, PATTERN[s]))


MARKS = dict(enter=("Enters a ring", "accent"), leave=("Leaves a ring", "accent"), detected=("Detected", "seen"),
             lost=("Lost", "hidden"), spike=("Spike: a glint over the detection level", "error"),
             launch=("Marker sent", "launch"), hit=("Aircraft hit", "hit"), shutdown=("Aircraft shut down", "shutdown"),
             cleared=("Objective cleared", "cleared"), objective=("Objective tagged", "objective"))


def mark_shape(p, kind, c, r=6):
    """Each kind of timeline marker has its own shape, so colour is never the only clue."""
    x, y = c.x(), c.y()
    if kind in ("enter", "leave"):                    # a triangle pointing in, or out
        d = 1 if kind == "enter" else -1
        p.drawPolygon(QPolygonF([QPointF(x - d * r, y - r), QPointF(x + d * r, y), QPointF(x - d * r, y + r)]))
    elif kind == "spike":                             # a diamond
        p.drawPolygon(QPolygonF([QPointF(x, y - r - 1), QPointF(x + r, y), QPointF(x, y + r + 1), QPointF(x - r, y)]))
    elif kind == "launch":                            # a triangle pointing up
        p.drawPolygon(QPolygonF([QPointF(x - r, y + r), QPointF(x + r, y + r), QPointF(x, y - r - 1)]))
    elif kind == "shutdown":                          # a cross in a square: the aircraft is out
        p.drawRect(QRectF(x - r, y - r, 2 * r, 2 * r))
        p.drawLine(QPointF(x - r, y - r), QPointF(x + r, y + r))
        p.drawLine(QPointF(x - r, y + r), QPointF(x + r, y - r))
    elif kind == "hit":                               # a triangle pointing down: the marker lands
        p.drawPolygon(QPolygonF([QPointF(x - r, y - r), QPointF(x + r, y - r), QPointF(x, y + r + 1)]))
    elif kind == "cleared":                           # a plus: the objective is dealt with
        p.drawLine(QPointF(x - r, y), QPointF(x + r, y))
        p.drawLine(QPointF(x, y - r), QPointF(x, y + r))
    elif kind == "objective":                         # a pentagon: a tag on an objective, never a diamond or a cross
        p.drawPolygon(QPolygonF([QPointF(x + r * np.sin(a), y - r * np.cos(a)) for a in np.arange(5) * 2 * np.pi / 5]))
    else:                                             # detected: a filled ring; lost: an empty one
        p.drawEllipse(c, r - 1, r - 1)


class Timeline(QWidget):
    """Time of flight: a ruler with a handle to drag, the markers of what happened, and one strip per emitter, receiver and
    object with its state. Behind the last calculated step the strips show the kept results; ahead they are hatched,
    "not calculated yet". Clicking a marker jumps to it. The wheel zooms round the pointer, and with Shift, or sideways,
    moves along. Dragging with Shift held marks a section to play over and over, from A to B."""
    picked = Signal(int)
    scrubbed = Signal(float)
    zoomed = Signal()                            # the part of the mission shown has changed
    looped = Signal()                            # a section was marked, or the mark removed, with the mouse
    H, NAME, RULER, MARKS = 24, 210, 18, 24

    def __init__(self):
        super().__init__()
        self.rows, self.t, self.now, self.sel, self.stale = [], np.array([0, 1.]), 0.0, 0, False
        self.done, self.events, self.span, self.view = None, [], 1.0, (0.0, 1.0)     # view: first and last second shown
        self.loop, self.looping, self.slow, self._from = None, False, [], None     # loop: (A, B) s; slow: the parts played slowly
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.set([], np.array([0, 1.]))

    @property
    def top(self):
        return self.RULER + self.MARKS

    def set(self, rows, t, done=None, events=(), span=None):
        """rows: [(name, states)]; done: samples calculated (all when None); events: from simulate.events; span: the length of the run, s."""
        self.rows, self.t, self.done, self.events = rows, np.asarray(t), done, list(events)
        old, self.span = self.span, float(span if span is not None else (self.t[-1] if len(self.t) else 1.0)) or 1.0
        if self.span != old:                         # another mission length: all of it
            self.show_part(0, self.span)
            if self.loop:
                self.mark(*self.loop)
        self.sel = min(self.sel, max(0, len(rows) - 1))
        self.setFixedHeight(self.top + max(1, len(rows)) * self.H + 4)
        self.update()

    def x_of(self, t):
        """Where a time is drawn; outside the strips when the part shown leaves it out."""
        a, b = self.view
        return self.NAME + (self.width() - self.NAME - 8) * (t - a) / (b - a)

    def t_of(self, x):
        a, b = self.view
        return float(a + np.clip((x - self.NAME) / max(self.width() - self.NAME - 8, 1), 0, 1) * (b - a))

    @property
    def whole(self):
        return self.view == (0.0, self.span)

    def least(self):
        """The shortest part that can be shown: three steps of the calculation."""
        return min(self.span, 3 * self.span / (len(self.t) - 1 if self.rows and len(self.t) > 1 else 200))

    def show_part(self, a, b):
        """Show the mission from a to b, kept within it."""
        long = float(np.clip(b - a, self.least(), self.span))
        a = float(np.clip(a, 0, self.span - long))
        view = (0.0, self.span) if long >= self.span * (1 - 1e-9) else (a, a + long)
        if view != self.view:
            self.view = view
            self.zoomed.emit()
            self.update()

    def zoom(self, factor, t):
        """Show `factor` times less of the mission, with time t staying where it is on the screen."""
        a, b = self.view
        long = float(np.clip((b - a) / factor, self.least(), self.span))
        a = t - (t - a) / (b - a) * long
        self.show_part(a, a + long)

    def mark(self, a, b):
        """Mark the section from a to b for the loop, or none when too little of it is within the mission."""
        a, b = (float(np.clip(x, 0, self.span)) for x in sorted((a, b)))
        self.loop = (a, b) if b - a >= self.span * 1e-5 else None
        self.looping = self.looping and self.loop is not None
        self.update()

    def go(self, t, playing=False):
        """Move the handle, and the part shown with it: ahead of the handle while playing, else only to keep it in sight."""
        self.now = t
        a, b = self.view
        if self.looping and a <= self.loop[0] and self.loop[1] <= b:
            playing = False                          # the whole loop is in sight: it stays still
        if t < a or t > b or (playing and t > a + .8 * (b - a)):
            start = t - (.8 if playing and a <= t <= b else .2) * (b - a)
            self.show_part(start, start + b - a)
        self.update()

    def wheelEvent(self, e):
        from .keys import mouse
        d, (a, b) = e.angleDelta(), self.view
        if d.x() or e.modifiers() & Qt.KeyboardModifier.ShiftModifier:      # Windows turns Alt+wheel into a sideways wheel
            by = -(d.x() or d.y()) / 120 * .1 * (b - a)
            self.show_part(a + by, b + by)
        elif d.y():
            self.zoom(1.25 ** (d.y() / 120 * (-1 if mouse["flip_wheel"] else 1)), self.t_of(e.position().x()))
        e.accept()

    def edge(self, k, n):
        """Where step k of n begins on the strips: halfway from the step before."""
        if k <= 0 or k >= n or len(self.t) != n:
            return self.x_of(self.span * min(max(k / max(n, 1), 0), 1))
        return self.x_of((self.t[k - 1] + self.t[k]) / 2)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width() - self.NAME - 8
        # ruler
        p.setPen(theme.q("muted"))
        p.drawText(QRectF(6, 0, self.NAME - 10, self.RULER), Qt.AlignmentFlag.AlignVCenter, "Time of flight")
        first, last = self.view
        step = next((s for s in (.01, .02, .05, .1, .2, .5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200, 1800, 3600) if (last - first) / s <= max(w / 70, 1)), 7200)
        strips = QRectF(self.NAME, 0, self.width() - self.NAME, self.height())
        p.setClipRect(strips)
        for k in range(int(np.ceil(first / step - 1e-9)), int(last / step + 1e-9) + 1):
            x, s = self.x_of(k * step), round(k * step, 2)
            p.drawLine(QPointF(x, self.RULER - 4), QPointF(x, self.RULER))
            p.drawText(QRectF(x + 2, 0, 66, self.RULER - 2), Qt.AlignmentFlag.AlignVCenter,
                       f"{int(s) // 60:d}:{int(s) % 60:02d}" + (f"{s % 1:.2f}"[1:] if step < 1 else ""))
        for a, b in self.slow:                       # where the playback slows down for the action
            p.fillRect(QRectF(self.x_of(a), self.RULER - 1, self.x_of(b) - self.x_of(a), 3), theme.q("error"))
        if self.loop:
            x0, x1 = map(self.x_of, self.loop)
            p.fillRect(QRectF(x0, 0, x1 - x0, self.height()), theme.q("accent", 50 if self.looping else 20))
            p.setPen(QPen(theme.q("accent"), 1, Qt.PenStyle.SolidLine if self.looping else Qt.PenStyle.DashLine))
            for x, n, side in ((x0, "A", 3), (x1, "B", -13)):
                p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
                p.drawText(QRectF(x + side, self.RULER, 12, self.MARKS), Qt.AlignmentFlag.AlignCenter, n)
            p.setPen(theme.q("muted"))
        p.setClipping(False)
        # markers
        y = self.RULER + self.MARKS / 2
        p.drawText(QRectF(6, self.RULER, self.NAME - 10, self.MARKS), Qt.AlignmentFlag.AlignVCenter, "Events" if self.events else "")
        for ev in self.events:
            if not first <= ev["t"] <= last:
                continue
            col = theme.q(MARKS[ev["kind"]][1])
            p.setPen(QPen(col, 2))
            p.setBrush(col if ev["kind"] not in ("lost", "shutdown", "cleared") else Qt.BrushStyle.NoBrush)
            mark_shape(p, ev["kind"], QPointF(self.x_of(ev["t"]), y))
        p.setBrush(Qt.BrushStyle.NoBrush)
        top = self.top
        if not self.rows:
            p.setPen(theme.q("muted"))
            p.drawText(QRectF(0, top, self.width(), self.H), Qt.AlignmentFlag.AlignVCenter, "Press Run, or Fly step by step, to see who detects what.")
        p.setOpacity(.35 if self.stale else 1)
        for i, (n, s) in enumerate(self.rows):
            y0 = top + i * self.H + 2
            if i == self.sel:
                p.fillRect(QRectF(0, y0, self.width(), self.H), theme.q("hover"))
            p.setPen(theme.q("text"))
            p.drawText(QRectF(6, y0, self.NAME - 10, self.H), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(n, Qt.TextElideMode.ElideRight, self.NAME - 14))
            m = len(s) if self.done is None else min(self.done, len(s))
            cut = np.r_[0, np.nonzero(np.diff(s[:m]))[0] + 1, m] if m else np.array([0])
            for a, b in zip(cut[:-1], cut[1:]):
                x0, x1 = max(self.edge(a, len(s)), self.NAME), min(self.edge(b, len(s)), self.NAME + w)
                if x1 > x0:
                    state_rect(p, QRectF(x0, y0 + 4, x1 - x0, self.H - 8), int(s[a]))
        p.setOpacity(1)
        if self.rows and self.done is not None and self.done < len(self.t):
            x0 = max(self.edge(self.done, len(self.t)), self.NAME)
            if x0 < self.NAME + w:
                r = QRectF(x0, top, self.NAME + w - x0, len(self.rows) * self.H + 4)
                p.fillRect(r, QBrush(theme.q("muted", 90), Qt.BrushStyle.BDiagPattern))
                p.setPen(theme.q("muted"))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "not calculated yet")
        # handle
        if not first <= self.now <= last:
            return
        x = self.x_of(self.now)
        p.setPen(QPen(theme.q("accent"), 2))
        p.drawLine(QPointF(x, self.RULER), QPointF(x, self.height()))
        p.setBrush(theme.q("accent"))
        p.drawPolygon(QPolygonF([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, self.RULER - 2)]))

    def event_at(self, pos):
        """The marker under a point, if any."""
        if not (self.RULER <= pos.y() < self.top) or not self.events:
            return None
        a, b = self.view
        d = [abs(self.x_of(ev["t"]) - pos.x()) if a <= ev["t"] <= b else np.inf for ev in self.events]
        k = int(np.argmin(d))
        return self.events[k] if d[k] <= 7 else None

    def mouseReleaseEvent(self, e):
        if self._from is not None:
            if abs(e.position().x() - self.x_of(self._from)) < 4:             # a click takes the mark away
                self.loop, self.looping = None, False
            self._from = None
            self.update()
            self.looped.emit()

    def mousePressEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier and e.position().x() >= self.NAME:
            self._from = self.t_of(e.position().x())
            return
        ev = self.event_at(e.position())
        if ev is not None:
            self.scrubbed.emit(float(ev["t"]))
            return
        i = int((e.position().y() - self.top - 2) // self.H)
        if 0 <= i < len(self.rows) and e.position().y() >= self.top:
            self.sel = i
            self.picked.emit(i)
            self.update()
        self._scrub(e)

    def mouseMoveEvent(self, e):
        if self._from is not None:
            self.mark(self._from, self.t_of(e.position().x()))
            return
        if e.buttons():
            self._scrub(e)
            return
        ev = self.event_at(e.position())
        if ev is not None:
            near = [v for v in self.events if abs(self.x_of(v["t"]) - self.x_of(ev["t"])) <= 7]
            self.setToolTip("<br>".join(f"<b>{v['t']:.1f} s</b> {MARKS[v['kind']][0]}: {v['text']}" for v in near[:8]))
            return
        i = int((e.position().y() - self.top - 2) // self.H)
        if 0 <= i < len(self.rows) and e.position().x() > self.NAME and e.position().y() >= self.top:
            s = self.rows[i][1]
            k = int(np.argmin(np.abs(self.t - self.t_of(e.position().x())))) if len(self.t) == len(s) else 0
            self.setToolTip("Not calculated yet" if self.done is not None and k >= self.done else STATES[int(s[k])])
        else:
            self.setToolTip("Drag to move through time. Wheel: zoom. Shift+wheel: move along. Shift+drag: mark a section to loop" if e.position().y() < self.RULER else "")

    def _scrub(self, e):
        if e.position().x() >= self.NAME:
            self.scrubbed.emit(self.t_of(e.position().x()))


# ---------------------------------------------------------------- tile editor

def height_image(h, color=None, span=None):
    """Shaded picture of a height map, (n, n, 3) uint8, first axis to the right. span: the height difference, in the
    map's own unit, from dark to bright, with 0 in the middle; None: whatever the map has."""
    gx = np.roll(h, -1, 0) - np.roll(h, 1, 0)
    gy = np.roll(h, -1, 1) - np.roll(h, 1, 1)
    if span:
        v = .55 + .5 * h / span + np.clip(.5 * (-gx - gy) / span, -.2, .2)
    elif np.ptp(h) < 1e-12:
        v = np.full(h.shape, .6)
    else:
        v = .28 + .5 * (h - h.min()) / np.ptp(h) + .14 * (-gx - gy) / max(np.abs(gx).max(), np.abs(gy).max(), 1e-12)
    base = np.array(theme.rgb(color or "mesh"))
    return (np.clip(v[..., None] * (.35 + .9 * base), 0, 1) * 255).astype(np.uint8)


@dataclass
class Brush:
    """The sculpting tool. It belongs to the Model tab, so it stays as set when the panel is built again."""
    mode: str = "raise"
    square: bool = False
    hard: bool = False
    line: bool = False                   # straight lines between two points, instead of freehand
    radius: float = .15                  # half the width, as a share of the tile
    amount: float | None = None          # m for each stroke; None: a quarter of the layer
    grid: int = 0                        # divisions, 0: none
    snap: bool = False


class TileCanvas(QWidget):
    """Top view of the tile, with its neighbours dimmed. Drag to sculpt: one press to release is one stroke, which
    changes a place once however often it passes. With the line tool, two clicks or one drag draw a straight stroke."""
    started = Signal()
    previewed = Signal(object)
    sculpted = Signal(object)
    pointed = Signal(object)                 # where the brush is, (u, v) in tile sides, or None

    def __init__(self, brush=None, thickness=1e-3):
        super().__init__()
        self.setMinimumHeight(230)
        self.setMouseTracking(True)
        self.h, self.relief = np.zeros((48, 48)), np.zeros((48, 48))
        self.brush, self.thickness = brush or Brush(), thickness
        self.at = self.first = None          # the mouse, and the first point of a line
        self.level, self.fresh, self.last = 0.0, False, None     # height to flatten to, a line just begun, the last place
        self.ends = []                       # ends of the lines drawn so far, which the next can snap to
        self.before = self.cover = None      # while a stroke is drawn: the heights before it, and what it has covered
        self.setCursor(Qt.CursorShape.CrossCursor)

    def amount(self):
        return self.thickness / 4 if self.brush.amount is None else self.brush.amount

    def set(self, sculpt, relief):
        """sculpt: the part being drawn. relief: pattern without it."""
        self.h = np.zeros((48, 48)) if sculpt is None else np.array(sculpt, float)
        self.relief = relief
        self.update()

    def resizeEvent(self, e):                          # square: as tall as the panel is wide
        if self.height() != self.width():
            self.setFixedHeight(max(230, self.width()))
        super().resizeEvent(e)

    def _box(self):
        s = min(self.width(), self.height()) * .8
        return QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s)

    def paintEvent(self, _):
        p = QPainter(self)
        h = self.relief + self.h
        a = np.ascontiguousarray(height_image(h, span=max(2 * self.thickness, 2 * np.abs(h).max()))[:, ::-1].transpose(1, 0, 2))
        im = QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QImage.Format.Format_RGB888)
        b = self._box()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                p.setOpacity(1 if i == j == 0 else .35)
                p.drawImage(b.translated(i * b.width(), j * b.height()), im)
        p.setOpacity(1)
        if self.brush.grid:
            p.setPen(QPen(theme.q("muted"), .7, Qt.PenStyle.DotLine))
            for k in range(1, self.brush.grid):
                x, y = b.left() + k * b.width() / self.brush.grid, b.top() + k * b.height() / self.brush.grid
                p.drawLine(QPointF(x, b.top()), QPointF(x, b.bottom()))
                p.drawLine(QPointF(b.left(), y), QPointF(b.right(), y))
        p.setPen(QPen(theme.q("accent"), 1.5))
        p.drawRect(b)
        if self.at is None:
            return
        to = lambda q: QPointF(b.left() + q[0] * b.width(), b.bottom() - q[1] * b.height())
        at, r = self._snapped(self._uv(self.at)), self.brush.radius * b.width()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(theme.q("text"), 1, Qt.PenStyle.SolidLine if self.brush.hard else Qt.PenStyle.DashLine))
        p.setClipRect(b)                                # the rim wraps round the edges, as the brush does
        for q in [at] + ([self.first] if self.first is not None else []):
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    c = to(q) + QPointF(i * b.width(), j * b.height())
                    if self.brush.square:
                        p.drawRect(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r))
                    else:
                        p.drawEllipse(c, r, r)
        p.setClipping(False)
        if self.first is not None:
            p.setPen(QPen(theme.q("accent"), 2))
            p.drawLine(to(self.first), to(at))
        p.setPen(theme.q("text"))
        p.drawText(QRectF(b.left(), b.bottom() + 2, b.width(), 20), Qt.AlignmentFlag.AlignLeft,
                   f"Under the brush: {height_at(h, *at) * 1000:+.3g} mm from the layer's own level")

    # ------------------------------------------------------------ places
    def _uv(self, at):
        """A widget position in tile sides from the lower left corner. Below 0 and above 1 are the neighbours."""
        b = self._box()
        return np.array([(at.x() - b.left()) / b.width(), (b.bottom() - at.y()) / b.height()])

    def _snapped(self, q):
        if not self.brush.snap:
            return q
        if self.brush.line and self.ends:
            d = [np.linalg.norm(q - e) for e in self.ends]
            if min(d) * self._box().width() < 9:
                return self.ends[int(np.argmin(d))]
        return snap(q, self.brush.grid)

    # ------------------------------------------------------------ strokes
    def _begin(self):
        self.started.emit()
        self.before, self.cover = self.h + self.relief, np.zeros(self.h.shape)

    def _along(self, a, b):
        """The stroke goes on from a to b."""
        n = self.h.shape[0]
        P = np.linspace(a, b, int(2 * n * np.linalg.norm(b - a)) + 2)
        if not self.brush.line:
            P = np.unique(np.array([self._snapped(q) for q in P]), axis=0)
        self.cover = np.maximum(self.cover, footprint(n, P, self.brush.radius, self.brush.square, self.brush.hard))
        self.h = sculpted(self.before, self.cover, self.amount(), self.brush.mode, self.level) - self.relief
        self.update()

    def _end(self):
        self.before = self.cover = None
        self.sculpted.emit(self.h.copy())

    def _line_to(self, q):
        a, self.first = self.first, None
        self._begin()
        self.level = height_at(self.before, *a)
        self._along(a, q)
        self.ends = [*self.ends, a, q][-40:]
        self._end()

    def drop_line(self):
        """Forget the first point of a line. True if there was one."""
        had, self.first = self.first is not None, None
        self.update()
        return had

    def whole(self, level):
        """The whole tile brought to one height (m): 0 flattens it."""
        self.started.emit()
        self.h = np.full_like(self.h, level) - self.relief
        self.update()
        self.sculpted.emit(self.h.copy())

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            self.drop_line()
            return
        self.at = e.position()
        q = self._uv(self.at)
        if self.brush.line:
            if self.first is None:
                self.first, self.fresh = self._snapped(q), True
            else:
                self.fresh = False
            self.update()
            return
        self._begin()
        self.level = height_at(self.before, *self._snapped(q))
        self.last = q
        self._along(q, q)
        self.previewed.emit(self.h.copy())

    def mouseMoveEvent(self, e):
        self.at = e.position()
        q = self._uv(self.at)
        self.pointed.emit(tuple(self._snapped(q)))
        if self.before is not None:
            self._along(self.last, q)
            self.last = q
            self.previewed.emit(self.h.copy())
        self.update()

    def mouseReleaseEvent(self, e):
        if self.before is not None:
            self._end()
        elif self.brush.line and self.first is not None and e.button() == Qt.MouseButton.LeftButton:
            q = self._snapped(self._uv(e.position()))
            if not self.fresh or np.linalg.norm(q - self.first) * self._box().width() > 6:   # a second click, or a drag
                self._line_to(q)

    def leaveEvent(self, e):
        self.at = None
        self.pointed.emit(None)
        self.update()
