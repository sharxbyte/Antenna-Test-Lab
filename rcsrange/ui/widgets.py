"""Shared controls: forms, plots, the detection strips and the tile editor."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QBrush, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..simulate import STATES
from ..tile import brush
from . import theme


def documents(name=""):
    """Where a file dialog starts: the user's Documents folder (with a suggested file name), never the folder the
    program runs from, so saved files are not left inside the installed program."""
    from pathlib import Path

    from PySide6.QtCore import QStandardPaths
    base = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home())
    return str(base / name) if name else str(base)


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
    c.toggled.connect(fn)
    return c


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
    """A row of text tabs."""
    changed = Signal(int)

    def __init__(self, names):
        super().__init__()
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
            h.addWidget(b)
            self.buttons.append(b)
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
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn, self.stopped = fn, False

    def run(self):
        from ..simulate import Cancelled
        try:
            out = self.fn(self.progressed.emit, lambda: self.stopped)
        except Cancelled:
            self.failed.emit("")
        except Exception as e:                       # shown in the bottom bar; the window keeps working
            self.failed.emit(f"{type(e).__name__}: {e}" if not isinstance(e, (ValueError, OSError)) else str(e))
        else:
            self.finished_ok.emit(out)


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
    c = theme.q(theme.STATE_KEYS[s])
    if s == 1:
        p.fillRect(r.adjusted(0, 0, 0, 0), theme.q(theme.STATE_KEYS[1], 60))
        p.setPen(QPen(c, 2))
        p.drawLine(r.topLeft() + QPointF(0, 1), r.topRight() + QPointF(0, 1))
        p.drawLine(r.bottomLeft() - QPointF(0, 1), r.bottomRight() - QPointF(0, 1))
        return
    p.fillRect(r, theme.q(theme.STATE_KEYS[s], 40 if s != 0 else 255))
    p.fillRect(r, QBrush(c, PATTERN[s]))


class Strips(QWidget):
    """One row per emitter, receiver and object, with its state along the time axis."""
    picked = Signal(int)
    scrubbed = Signal(float)
    H, NAME = 24, 210

    def __init__(self):
        super().__init__()
        self.rows, self.t, self.now, self.sel, self.stale = [], np.array([0, 1.]), 0.0, 0, False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.set([], np.array([0, 1.]))

    def set(self, rows, t):
        """rows: [(name, states)]"""
        self.rows, self.t = rows, np.asarray(t)
        self.sel = min(self.sel, max(0, len(rows) - 1))
        self.setFixedHeight(max(1, len(rows)) * self.H + 4)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not self.rows:
            p.setPen(theme.q("muted"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, "Press Run to see who detects what.")
            return
        w = self.width() - self.NAME - 8
        p.setOpacity(.35 if self.stale else 1)
        for i, (n, s) in enumerate(self.rows):
            y = i * self.H + 2
            if i == self.sel:
                p.fillRect(QRectF(0, y, self.width(), self.H), theme.q("hover"))
            p.setPen(theme.q("text"))
            p.drawText(QRectF(6, y, self.NAME - 10, self.H), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(n, Qt.TextElideMode.ElideRight, self.NAME - 14))
            cut = np.r_[0, np.nonzero(np.diff(s))[0] + 1, len(s)]
            for a, b in zip(cut[:-1], cut[1:]):
                r = QRectF(self.NAME + w * a / len(s), y + 4, w * (b - a) / len(s), self.H - 8)
                state_rect(p, r, int(s[a]))
        p.setOpacity(1)
        x = self.NAME + w * min(1, self.now / max(self.t[-1], 1e-9))
        p.setPen(QPen(theme.q("accent"), 2))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))

    def mousePressEvent(self, e):
        i = int((e.position().y() - 2) // self.H)
        if 0 <= i < len(self.rows):
            self.sel = i
            self.picked.emit(i)
            self.update()
        self._scrub(e)

    def mouseMoveEvent(self, e):
        if e.buttons():
            self._scrub(e)
        i = int((e.position().y() - 2) // self.H)
        if 0 <= i < len(self.rows) and e.position().x() > self.NAME:
            s = self.rows[i][1]
            k = int(np.clip((e.position().x() - self.NAME) / max(self.width() - self.NAME - 8, 1) * len(s), 0, len(s) - 1))
            self.setToolTip(STATES[int(s[k])])
        else:
            self.setToolTip("")

    def _scrub(self, e):
        if e.position().x() >= self.NAME and self.rows:
            f = (e.position().x() - self.NAME) / max(self.width() - self.NAME - 8, 1)
            self.scrubbed.emit(float(np.clip(f, 0, 1) * self.t[-1]))


# ---------------------------------------------------------------- tile editor

def height_image(h, color=None):
    """Shaded picture of a height map, (n, n, 3) uint8, first axis to the right."""
    gx = np.roll(h, -1, 0) - np.roll(h, 1, 0)
    gy = np.roll(h, -1, 1) - np.roll(h, 1, 1)
    s = max(np.abs(gx).max(), np.abs(gy).max(), 1e-12)
    flat = np.ptp(h) < 1e-12
    v = np.full(h.shape, .6) if flat else .28 + .5 * (h - h.min()) / np.ptp(h) + .14 * (-gx - gy) / s
    base = np.array(theme.rgb(color or "mesh"))
    return (np.clip(v[..., None] * (.35 + .9 * base), 0, 1) * 255).astype(np.uint8)


class TileCanvas(QWidget):
    """Top view of the tile, with its neighbours dimmed. Drag to sculpt."""
    started = Signal()
    previewed = Signal(object)
    sculpted = Signal(object)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(230)
        self.setMouseTracking(True)
        self.h, self.relief = np.zeros((48, 48)), np.zeros((48, 48))
        self.mode, self.radius, self.amount, self.at = "raise", .15, 1e-4, None
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set(self, sculpt, relief):
        """sculpt: the part being drawn. relief: pattern without it."""
        self.h = np.zeros((48, 48)) if sculpt is None else np.array(sculpt, float)
        self.relief = relief
        self.update()

    def _box(self):
        s = min(self.width(), self.height()) * .8
        return QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s)

    def paintEvent(self, _):
        p = QPainter(self)
        a = np.ascontiguousarray(height_image(self.relief + self.h)[:, ::-1].transpose(1, 0, 2))
        im = QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QImage.Format.Format_RGB888)
        b = self._box()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                p.setOpacity(1 if i == j == 0 else .35)
                p.drawImage(b.translated(i * b.width(), j * b.height()), im)
        p.setOpacity(1)
        p.setPen(QPen(theme.q("accent"), 1.5))
        p.drawRect(b)
        if self.at is not None:
            r = self.radius * b.width()
            p.setPen(QPen(theme.q("text"), 1))
            p.drawEllipse(self.at, r, r)

    def _stroke(self, e):
        b = self._box()
        u, v = (e.position().x() - b.left()) / b.width() % 1, (b.bottom() - e.position().y()) / b.height() % 1
        self.h = brush(self.h + self.relief, u, v, self.radius, self.amount, self.mode) - self.relief
        self.update()
        self.previewed.emit(self.h.copy())

    def mousePressEvent(self, e):
        self.started.emit()
        self._stroke(e)

    def mouseMoveEvent(self, e):
        self.at = e.position()
        if e.buttons():
            self._stroke(e)
        self.update()

    def mouseReleaseEvent(self, e):
        self.sculpted.emit(self.h.copy())

    def leaveEvent(self, e):
        self.at = None
        self.update()
