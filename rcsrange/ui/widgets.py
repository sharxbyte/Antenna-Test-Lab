"""Shared controls: forms, plots, the detection strips and the tile editor."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QBrush, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..simulate import STATES
from ..tile import brush, height_at, snap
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
    c = theme.q(theme.STATE_KEYS[s])
    if s == 1:
        p.fillRect(r.adjusted(0, 0, 0, 0), theme.q(theme.STATE_KEYS[1], 60))
        p.setPen(QPen(c, 2))
        p.drawLine(r.topLeft() + QPointF(0, 1), r.topRight() + QPointF(0, 1))
        p.drawLine(r.bottomLeft() - QPointF(0, 1), r.bottomRight() - QPointF(0, 1))
        return
    p.fillRect(r, theme.q(theme.STATE_KEYS[s], 40 if s != 0 else 255))
    p.fillRect(r, QBrush(c, PATTERN[s]))


MARKS = dict(enter=("Enters a ring", "accent"), leave=("Leaves a ring", "accent"), detected=("Detected", "detected"),
             lost=("Lost", "weak"), spike=("Spike: a glint over the detection level", "error"))


def mark_shape(p, kind, c, r=6):
    """Each kind of timeline marker has its own shape, so colour is never the only clue."""
    x, y = c.x(), c.y()
    if kind in ("enter", "leave"):                    # a triangle pointing in, or out
        d = 1 if kind == "enter" else -1
        p.drawPolygon(QPolygonF([QPointF(x - d * r, y - r), QPointF(x + d * r, y), QPointF(x - d * r, y + r)]))
    elif kind == "spike":                             # a diamond
        p.drawPolygon(QPolygonF([QPointF(x, y - r - 1), QPointF(x + r, y), QPointF(x, y + r + 1), QPointF(x - r, y)]))
    else:                                             # detected: a filled ring; lost: an empty one
        p.drawEllipse(c, r - 1, r - 1)


class Timeline(QWidget):
    """Time of flight: a ruler with a handle to drag, the markers of what happened, and one strip per emitter, receiver and
    object with its state. Behind the last calculated step the strips show the kept results; ahead they are hatched,
    "not calculated yet". Clicking a marker jumps to it."""
    picked = Signal(int)
    scrubbed = Signal(float)
    H, NAME, RULER, MARKS = 24, 210, 18, 24

    def __init__(self):
        super().__init__()
        self.rows, self.t, self.now, self.sel, self.stale = [], np.array([0, 1.]), 0.0, 0, False
        self.done, self.events, self.span = None, [], 1.0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.set([], np.array([0, 1.]))

    @property
    def top(self):
        return self.RULER + self.MARKS

    def set(self, rows, t, done=None, events=(), span=None):
        """rows: [(name, states)]; done: samples calculated (all when None); events: from simulate.events; span: the length of the run, s."""
        self.rows, self.t, self.done, self.events = rows, np.asarray(t), done, list(events)
        self.span = float(span if span is not None else (self.t[-1] if len(self.t) else 1.0)) or 1.0
        self.sel = min(self.sel, max(0, len(rows) - 1))
        self.setFixedHeight(self.top + max(1, len(rows)) * self.H + 4)
        self.update()

    def x_of(self, t):
        return self.NAME + (self.width() - self.NAME - 8) * min(max(t / max(self.span, 1e-9), 0), 1)

    def t_of(self, x):
        return float(np.clip((x - self.NAME) / max(self.width() - self.NAME - 8, 1), 0, 1) * self.span)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width() - self.NAME - 8
        # ruler
        p.setPen(theme.q("muted"))
        p.drawText(QRectF(6, 0, self.NAME - 10, self.RULER), Qt.AlignmentFlag.AlignVCenter, "Time of flight")
        step = next((s for s in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200, 1800, 3600) if self.span / s <= max(w / 70, 1)), 7200)
        for k in range(int(self.span // step) + 1):
            x = self.x_of(k * step)
            p.drawLine(QPointF(x, self.RULER - 4), QPointF(x, self.RULER))
            p.drawText(QRectF(x + 2, 0, 60, self.RULER - 2), Qt.AlignmentFlag.AlignVCenter, f"{int(k * step) // 60:d}:{int(k * step) % 60:02d}")
        # markers
        y = self.RULER + self.MARKS / 2
        p.drawText(QRectF(6, self.RULER, self.NAME - 10, self.MARKS), Qt.AlignmentFlag.AlignVCenter, "Events" if self.events else "")
        for ev in self.events:
            col = theme.q(MARKS[ev["kind"]][1])
            p.setPen(QPen(col, 2))
            p.setBrush(col if ev["kind"] != "lost" else Qt.BrushStyle.NoBrush)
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
                state_rect(p, QRectF(self.NAME + w * a / len(s), y0 + 4, w * (b - a) / len(s), self.H - 8), int(s[a]))
        p.setOpacity(1)
        if self.rows and self.done is not None and self.done < len(self.t):
            x0 = self.NAME + w * self.done / len(self.t)
            r = QRectF(x0, top, self.NAME + w - x0, len(self.rows) * self.H + 4)
            p.fillRect(r, QBrush(theme.q("muted", 90), Qt.BrushStyle.BDiagPattern))
            p.setPen(theme.q("muted"))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "not calculated yet")
        # handle
        x = self.x_of(self.now)
        p.setPen(QPen(theme.q("accent"), 2))
        p.drawLine(QPointF(x, self.RULER), QPointF(x, self.height()))
        p.setBrush(theme.q("accent"))
        p.drawPolygon(QPolygonF([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, self.RULER - 2)]))

    def event_at(self, pos):
        """The marker under a point, if any."""
        if not (self.RULER <= pos.y() < self.top) or not self.events:
            return None
        d = [abs(self.x_of(ev["t"]) - pos.x()) for ev in self.events]
        k = int(np.argmin(d))
        return self.events[k] if d[k] <= 7 else None

    def mousePressEvent(self, e):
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
            k = int(np.clip((e.position().x() - self.NAME) / max(self.width() - self.NAME - 8, 1) * len(s), 0, len(s) - 1))
            self.setToolTip("Not calculated yet" if self.done is not None and k >= self.done else STATES[int(s[k])])
        else:
            self.setToolTip("Drag to move through time" if e.position().y() < self.RULER else "")

    def _scrub(self, e):
        if e.position().x() >= self.NAME:
            self.scrubbed.emit(self.t_of(e.position().x()))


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
        self.setMinimumHeight(230)
        self.setMouseTracking(True)
        self.h, self.relief = np.zeros((48, 48)), np.zeros((48, 48))
        self.mode, self.radius, self.amount, self.at = "raise", .15, 1e-4, None
        self.grid, self.snap, self.level = 0, False, None     # grid divisions (0: none), snap the brush to it
        self.setCursor(Qt.CursorShape.CrossCursor)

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
        a = np.ascontiguousarray(height_image(self.relief + self.h)[:, ::-1].transpose(1, 0, 2))
        im = QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QImage.Format.Format_RGB888)
        b = self._box()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                p.setOpacity(1 if i == j == 0 else .35)
                p.drawImage(b.translated(i * b.width(), j * b.height()), im)
        p.setOpacity(1)
        if self.grid:
            p.setPen(QPen(theme.q("muted"), .7, Qt.PenStyle.DotLine))
            for k in range(1, self.grid):
                x, y = b.left() + k * b.width() / self.grid, b.top() + k * b.height() / self.grid
                p.drawLine(QPointF(x, b.top()), QPointF(x, b.bottom()))
                p.drawLine(QPointF(b.left(), y), QPointF(b.right(), y))
        p.setPen(QPen(theme.q("accent"), 1.5))
        p.drawRect(b)
        if self.at is not None:
            u, v = self._uv(self.at)
            c = QPointF(b.left() + u * b.width(), b.bottom() - v * b.height())
            r = self.radius * b.width()
            p.setPen(QPen(theme.q("text"), 1))
            p.setClipRect(b)                            # the ring wraps round the edges, as the brush does
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    p.drawEllipse(c + QPointF(i * b.width(), j * b.height()), r, r)
            p.setClipping(False)

    def _uv(self, at):
        b = self._box()
        u, v = (at.x() - b.left()) / b.width() % 1, (b.bottom() - at.y()) / b.height() % 1
        if self.snap:
            u, v = snap(u, self.grid), snap(v, self.grid)
        return u, v

    def _stroke(self, e):
        u, v = self._uv(e.position())
        self.h = brush(self.h + self.relief, u, v, self.radius, self.amount, self.mode, self.level) - self.relief
        self.update()
        self.previewed.emit(self.h.copy())

    def whole(self, level):
        """The whole tile brought to one height (m): 0 flattens it."""
        self.h = np.full_like(self.h, level) - self.relief
        self.update()
        self.sculpted.emit(self.h.copy())

    def mousePressEvent(self, e):
        self.started.emit()
        u, v = self._uv(e.position())
        self.level = height_at(self.h + self.relief, u, v) if self.mode == "flatten" else None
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
