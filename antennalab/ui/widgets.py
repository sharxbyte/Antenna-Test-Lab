"""Shared controls: forms, switches, tabs and background jobs."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from . import theme


def documents(name=""):
    """Where a file dialog starts: the user's Documents folder (with a suggested file name), never the folder the
    program runs from, so saved files are not left inside the installed program. ANTENNALAB_DOCUMENTS overrides it
    (the tests use this so they never write into the real Documents folder)."""
    import os
    from pathlib import Path

    from PySide6.QtCore import QStandardPaths
    base = Path(os.environ.get("ANTENNALAB_DOCUMENTS")
                or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home())
    return str(base / name) if name else str(base)


PROJECTS = "Antenna Projects"


def projects(name=""):
    """Where projects are kept unless the user picks another place with Save as: an "Antenna Projects" folder inside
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
        """A new, empty column. The old one is deleted only once the window is back in its event loop: the panel is often built
        again from a signal of one of its own boxes, and QScrollArea.setWidget would delete that box while it is still sending."""
        old = self.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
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
        from ..const import Cancelled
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
