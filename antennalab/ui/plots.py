"""Plots: lines against any axis, and heat maps. Both follow the mouse with the values."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from . import theme

DASH = {False: Qt.PenStyle.SolidLine, True: Qt.PenStyle.DashLine, "dot": Qt.PenStyle.DotLine}
LEFT, RIGHT, CENTER = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignCenter
MIDDLE = Qt.AlignmentFlag.AlignVCenter


def ticks(lo, hi, n=6):
    """Round numbers inside a span."""
    span = hi - lo
    if not np.isfinite(span) or span <= 0:
        return np.array([lo])
    raw = span / n
    p = 10.0 ** np.floor(np.log10(raw))
    step = next(s * p for s in (1, 2, 5, 10) if s * p >= raw * .999)
    return np.arange(np.ceil(lo / step - 1e-9), np.floor(hi / step + 1e-9) + 1) * step + 0.0      # + 0 turns -0 into 0


def short(v, span=None):
    """A number with only the digits that matter over a span."""
    if span:
        d = max(0, int(np.ceil(1.5 - np.log10(span))))
        s = f"{v:,.{min(d, 8)}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s
    return f"{v:.4g}"


class XYPlot(QWidget):
    """Lines against a common axis. Each series is (name, y, colour key, dash) or (..., x of its own), the last drawn as dots."""
    scrubbed = Signal(float)

    def __init__(self, height=280):
        super().__init__()
        self.setMinimumHeight(height)
        self.setMouseTracking(True)
        self.x, self.series, self.xlab, self.ylab, self.mouse = np.zeros(0), [], "", "", None
        self.mark, self.level, self.lo, self.hi, self.floor, self.scrubs, self.left = None, None, None, None, None, False, 58
        self.right, self.view, self.wheel = 14, None, None         # view: (first, last) shown of the axis, None for all; wheel: who takes the wheel

    def set(self, x, series, xlab, ylab, lo=None, hi=None, floor=None, level=None):
        """floor: the axis never reaches further than this below the top. level: (value, name) of a line across."""
        self.x, self.series, self.xlab, self.ylab = np.asarray(x, float), series, xlab, ylab
        self.lo, self.hi, self.floor, self.level = lo, hi, floor, level
        self.update()

    def span(self):
        y = np.concatenate([np.asarray(s[1], float).ravel() for s in self.series] + ([[self.level[0]]] if self.level else []))
        y = y[np.isfinite(y)]
        a, b = (float(y.min()), float(y.max())) if len(y) else (0.0, 1.0)
        if self.floor is not None:
            a = max(a, b - self.floor)
        pad = .06 * (b - a) or max(abs(b) * .05, 1e-9)
        return a - pad if self.lo is None else self.lo, b + pad if self.hi is None else self.hi

    def _box(self):
        return self.left, 30, self.width() - self.left - self.right, self.height() - 74

    def ends(self):
        return self.view or (float(self.x[0]), float(self.x[-1]))

    def wheelEvent(self, e):
        self.wheel(e) if self.wheel else e.ignore()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if len(self.x) < 2 or not self.series:
            return
        L, T, w, h = self._box()
        a, b = self.span()
        x0, x1 = self.ends()
        X = lambda v: L + (v - x0) / (x1 - x0) * w
        Y = lambda v: T + (b - np.clip(v, a, b)) / (b - a) * h
        at = L
        for s in self.series:                        # legend
            if len(self.series) < 2:
                break
            p.setPen(QPen(theme.q(s[2]), 2, DASH[s[3]]))
            if len(s) > 4:
                p.setBrush(theme.q(s[2]))
                p.drawEllipse(QPointF(at + 12, 12), 4, 4)
            else:
                p.drawLine(QPointF(at, 12), QPointF(at + 24, 12))
            p.setPen(theme.q("text"))
            p.drawText(QPointF(at + 30, 17), s[0])
            at += 46 + p.fontMetrics().horizontalAdvance(s[0])
        for g in ticks(a, b, max(2, int(h / 38))):
            p.setPen(QPen(theme.q("line"), 1))
            p.drawLine(QPointF(L, Y(g)), QPointF(L + w, Y(g)))
            p.setPen(theme.q("muted"))
            p.drawText(QRectF(0, Y(g) - 9, L - 6, 18), RIGHT | MIDDLE, short(g, b - a))
        for g in ticks(x0, x1, max(2, int(w / 90))):
            p.drawText(QRectF(X(g) - 45, T + h + 4, 90, 18), CENTER, short(g, x1 - x0))
        p.drawText(QRectF(L, T + h + 22, w, 18), CENTER, self.xlab)
        if len(self.series) < 2:
            p.drawText(QRectF(L, 2, w, 18), LEFT | MIDDLE, self.ylab)
        if self.level:
            p.setPen(QPen(theme.q("text"), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(L, Y(self.level[0])), QPointF(L + w, Y(self.level[0])))
            p.drawText(QRectF(L + 4, Y(self.level[0]) - 18, w - 8, 18), RIGHT | MIDDLE, self.level[1])
        if self.view:
            p.setClipRect(QRectF(L, T - 2, w, h + 4))
        for s in self.series:
            y = np.asarray(s[1], float)
            if len(s) > 4:                           # its own places along the axis: dots
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.q(s[2]))
                for u, v in zip(s[4], y):
                    if x0 <= u <= x1 and np.isfinite(v):
                        p.drawEllipse(QPointF(X(u), Y(v)), 4, 4)
                continue
            p.setPen(QPen(theme.q(s[2]), 2, DASH[s[3]]))
            ok = np.isfinite(y)
            cut = np.r_[0, np.nonzero(np.diff(ok))[0] + 1, len(y)]
            for i, j in zip(cut[:-1], cut[1:]):
                if ok[i]:
                    q = [QPointF(X(u), Y(v)) for u, v in zip(self.x[i:j], y[i:j])]
                    p.drawPolyline(QPolygonF(q)) if len(q) > 1 else p.drawPoint(q[0])
        p.setClipping(False)
        if self.mark is not None and (not self.view or x0 <= self.mark <= x1):
            p.setPen(QPen(theme.q("accent"), 2))
            p.drawLine(QPointF(X(np.clip(self.mark, x0, x1)), T), QPointF(X(np.clip(self.mark, x0, x1)), T + h))
        if self.mouse is not None and L <= self.mouse.x() <= L + w:
            i = int(np.argmin(np.abs(self.x - (x0 + (self.mouse.x() - L) / w * (x1 - x0)))))
            p.setPen(QPen(theme.q("muted"), 1))
            p.drawLine(QPointF(X(self.x[i]), T), QPointF(X(self.x[i]), T + h))
            rows = [(s[0], float(np.asarray(s[1])[i]), s[2]) for s in self.series if len(s) < 5 and np.isfinite(np.asarray(s[1], float)[i])]
            text = [f"{short(self.x[i], x1 - x0)} {self.xlab.split(', ')[-1] if ', ' in self.xlab else ''}".strip()] + [f"{short(v, b - a)}  {n}" for n, v, _ in rows]
            fm = p.fontMetrics()
            bw, bh = max(fm.horizontalAdvance(t) for t in text) + 30, 18 * len(text) + 8
            bx = X(self.x[i]) + 12 if X(self.x[i]) + bw + 16 < self.width() else X(self.x[i]) - bw - 12
            for n, v, k in rows:
                p.setPen(QPen(theme.q("panel"), 2))
                p.setBrush(theme.q(k))
                p.drawEllipse(QPointF(X(self.x[i]), Y(v)), 5, 5)
            p.setPen(QPen(theme.q("line"), 1))
            p.setBrush(theme.q("panel", 240))
            p.drawRoundedRect(QRectF(bx, T + 4, bw, bh), 4, 4)
            for j, t in enumerate(text):
                y = T + 8 + 18 * j
                if j:
                    p.setPen(QPen(theme.q(rows[j - 1][2]), 3))
                    p.drawLine(QPointF(bx + 8, y + 9), QPointF(bx + 18, y + 9))
                p.setPen(theme.q("text"))
                p.drawText(QRectF(bx + (23 if j else 8), y, bw, 18), LEFT | MIDDLE, t)

    def _scrub(self, e):
        L, _, w, _ = self._box()
        if self.scrubs and len(self.x) > 1 and e.buttons():
            a, b = self.ends()
            self.scrubbed.emit(float(a + np.clip((e.position().x() - L) / w, 0, 1) * (b - a)))

    def mousePressEvent(self, e):
        self._scrub(e)

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        self._scrub(e)
        self.update()

    def leaveEvent(self, e):
        self.mouse = None
        self.update()


class SmithChart(QWidget):
    """Reflection coefficient Γ = (Z − Z0)/(Z + Z0) on the standard Smith chart, one trace per series against frequency.
    Each series is (name, f in Hz, Z in Ω, Z0 in Ω, colour key, dash). The first series is the antenna now: its frequency
    `mark` gets a dot, and the mouse reads the nearest point of it. Right of centre is high resistance; above the axis, inductive."""
    R = (0.0, .2, .5, 1.0, 2.0, 5.0)
    X = (.2, .5, 1.0, 2.0, 5.0)

    def __init__(self, height=300):
        super().__init__()
        self.setMinimumHeight(height)
        self.setMouseTracking(True)
        self.series, self.mark, self.mouse = [], None, None

    def set(self, series, mark=None):
        self.series, self.mark = series, mark
        self.update()

    def _frame(self):
        r = (min(self.width(), self.height() - 40) - 20) / 2
        return self.width() / 2, 20 + r, max(r, 10)

    @staticmethod
    def gamma(z, z0):
        z = np.asarray(z, complex)
        return (z - z0) / (z + z0)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy, R = self._frame()
        P = lambda g: QPointF(cx + g.real * R, cy - g.imag * R)
        disc = QPainterPath()
        disc.addEllipse(QPointF(cx, cy), R, R)
        p.setPen(QPen(theme.q("line"), 1))
        p.setClipPath(disc)
        for r in self.R:                             # circles of constant resistance
            c, rad = r / (1 + r), 1 / (1 + r)
            p.drawEllipse(P(complex(c, 0)), rad * R, rad * R)
        for x in self.X:                             # arcs of constant reactance, above and below
            for s in (1, -1):
                p.drawEllipse(P(complex(1, s / x)), R / x, R / x)
        p.drawLine(QPointF(cx - R, cy), QPointF(cx + R, cy))
        p.setPen(QPen(theme.q("text"), 1, Qt.PenStyle.DashLine))      # SWR 2: |Γ| = 1/3
        p.drawEllipse(QPointF(cx, cy), R / 3, R / 3)
        p.setClipping(False)
        p.setPen(QPen(theme.q("muted"), 1))
        p.drawEllipse(QPointF(cx, cy), R, R)
        for r in self.R[1:]:
            g = self.gamma(r, 1.0)
            p.drawText(QRectF(P(complex(g, 0)).x() - 24, cy + 2, 24, 14), RIGHT, f"{r:g}")
        for x in self.X:
            for s in (1, -1):
                g = complex(self.gamma(complex(0, s * x), 1.0))
                q = P(g * 1.07)
                p.drawText(QRectF(q.x() - 20, q.y() - 7, 40, 14), CENTER, f"{s * x:+g}")
        p.setPen(theme.q("muted"))
        p.drawText(QRectF(0, cy + R + 4, self.width(), 16), CENTER, "Dashed circle: SWR 2. Numbers: R and X over Z0. Above the axis: inductive")
        at = 6
        for k, s in enumerate(self.series):
            name, f, z, z0, col, dash = s
            g = self.gamma(z, z0)
            if len(g) > 1:
                path = QPainterPath(P(g[0]))
                for v in g[1:]:
                    path.lineTo(P(v))
                p.setPen(QPen(theme.q(col), 2, DASH[dash]))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
                p.setBrush(theme.q(col))                # first frequency: a square, so the way of rising frequency can be read
                q0 = P(g[0])
                p.drawRect(QRectF(q0.x() - 3, q0.y() - 3, 6, 6))
            if len(self.series) > 1:
                p.setPen(QPen(theme.q(col), 2, DASH[dash]))
                p.drawLine(QPointF(at, 10), QPointF(at + 20, 10))
                p.setPen(theme.q("text"))
                p.drawText(QPointF(at + 24, 14), name)
                at += 34 + p.fontMetrics().horizontalAdvance(name)
        if not self.series:
            return
        name, f, z, z0, col, _ = self.series[0]
        g = self.gamma(z, z0)
        if self.mark is not None and len(f):
            i = int(np.argmin(np.abs(np.asarray(f) - self.mark)))
            p.setPen(QPen(theme.q("text"), 2))
            p.setBrush(theme.q("pick"))
            p.drawEllipse(P(g[i]), 5, 5)
        if self.mouse is not None and len(g):
            m = complex((self.mouse.x() - cx) / R, (cy - self.mouse.y()) / R)
            i = int(np.argmin(np.abs(g - m)))
            if abs(g[i] - m) < .15:
                a = abs(g[i])
                swr = (1 + a) / (1 - a) if a < 1 else np.inf
                t = f"{f[i] / 1e6:.6g} MHz   Z = {z[i].real:.1f} {'+' if z[i].imag >= 0 else '−'} j{abs(z[i].imag):.1f} Ω   SWR {swr:.2f}"
                p.setPen(QPen(theme.q("text"), 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(P(g[i]), 4, 4)
                p.drawText(QRectF(0, self.height() - 18, self.width(), 16), CENTER, t)

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        self.update()

    def leaveEvent(self, e):
        self.mouse = None
        self.update()


# one hue, from what recedes into the background to what stands out
RAMP = {"dark": ["#17222f", "#0f4a96", "#1b64be", "#338ced", "#84b9f3", "#e2effd"],
        "light": ["#eef5fd", "#b6d5f8", "#6aabf1", "#257de0", "#1757ac", "#0b2c5c"]}
POLES = {"dark": ("#14b8a6", "#4a525b", "#ec4899"), "light": ("#0d9488", "#c9cfd5", "#db2777")}    # airflow: teal, grey, pink
# every strength picture, weakest to strongest: black, dark blue, blue, green, yellow, orange, red, brown, purple, white
# (user, 2026-12-14). No colour here is in the airflow's scale above
STRENGTH = ["#000000", "#0a1650", "#1f5fe0", "#2fae3a", "#f2d422", "#f28a1c", "#d8261c", "#7a4a1e", "#8a2fc4", "#ffffff"]


def _mix(stops, t):
    c = np.array([[int(s[i:i + 2], 16) for i in (1, 3, 5)] for s in stops], float)
    t = np.clip(np.nan_to_num(np.asarray(t, float)), 0, 1) * (len(stops) - 1)
    i = np.minimum(t.astype(int), len(stops) - 2)
    return (c[i] + (c[i + 1] - c[i]) * (t - i)[..., None]).astype(np.uint8)


def shade(t):
    """Colours for values from 0 to 1."""
    return _mix(RAMP[theme.name()], t)


def two_sided(t):
    """Colours for values from -1 to 1, with grey at 0."""
    return _mix(POLES[theme.name()], (np.asarray(t, float) + 1) / 2)


class Scale(QWidget):
    """The colour scale that belongs to a coloured model."""

    def __init__(self):
        super().__init__()
        self.stops, self.texts = ["#000000", "#ffffff"], []
        self.setFixedHeight(40)

    def set(self, stops, texts):
        self.stops, self.texts = stops, texts
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        g = QLinearGradient(8, 0, self.width() - 8, 0)
        for i, s in enumerate(self.stops):
            g.setColorAt(i / (len(self.stops) - 1), theme.q(s))
        p.fillRect(QRectF(8, 4, self.width() - 16, 12), g)
        p.setPen(theme.q("text"))
        for i, t in enumerate(self.texts):
            al = LEFT if i == 0 else RIGHT if i == len(self.texts) - 1 else CENTER
            p.drawText(QRectF(8, 18, self.width() - 16, 20), al, t)


class HeatMap(QWidget):
    """Values on a grid, (columns, rows), as shades of one colour."""

    def __init__(self, height=340):
        super().__init__()
        self.setMinimumHeight(height)
        self.setMouseTracking(True)
        self.z, self.mouse = None, None

    def set(self, x, y, z, xlab, ylab, unit, depth=50.0, round_=False):
        """depth: how far below the largest value the scale reaches. round_: square cells, for direction cosines."""
        self.x, self.y, self.z, self.round = np.asarray(x, float), np.asarray(y, float), np.asarray(z, float), round_
        self.xlab, self.ylab, self.unit = xlab, ylab, unit
        v = self.z[np.isfinite(self.z)]
        self.hi = float(np.ceil(v.max() / 5) * 5) if len(v) else 0.0
        self.lo = max(self.hi - depth, float(np.floor(v.min() / 5) * 5) if len(v) else -1.0)
        if self.hi <= self.lo:
            self.hi = self.lo + 5
        self.update()

    def _box(self):
        w, h = self.width() - 64 - 96, self.height() - 60
        if self.round:
            w = h = min(w, h)
        return 64, 14, w, h

    def paintEvent(self, _):
        if self.z is None:
            return
        p = QPainter(self)
        L, T, w, h = self._box()
        rgb = shade((self.z - self.lo) / (self.hi - self.lo))
        a = np.dstack([rgb, np.where(np.isfinite(self.z), 255, 0).astype(np.uint8)]).transpose(1, 0, 2)[::-1]
        a = np.ascontiguousarray(a)
        p.drawImage(QRectF(L, T, w, h), QImage(a.data, a.shape[1], a.shape[0], 4 * a.shape[1], QImage.Format.Format_RGBA8888))
        dx, dy = (self.x[-1] - self.x[0]) / max(len(self.x) - 1, 1), (self.y[-1] - self.y[0]) / max(len(self.y) - 1, 1)
        x0, x1, y0, y1 = self.x[0] - dx / 2, self.x[-1] + dx / 2, self.y[0] - dy / 2, self.y[-1] + dy / 2
        p.setPen(theme.q("muted"))
        for g in ticks(x0, x1, max(2, int(w / 90))):
            p.drawText(QRectF(L + (g - x0) / (x1 - x0) * w - 45, T + h + 4, 90, 18), CENTER, short(g, x1 - x0))
        for g in ticks(y0, y1, max(2, int(h / 45))):
            p.drawText(QRectF(0, T + (y1 - g) / (y1 - y0) * h - 9, L - 6, 18), RIGHT | MIDDLE, short(g, y1 - y0))
        p.drawText(QRectF(L, T + h + 22, w, 18), CENTER, self.xlab)
        p.save()
        p.translate(10, T + h / 2)
        p.rotate(-90)
        p.drawText(QRectF(-h / 2, -8, h, 18), CENTER, self.ylab)
        p.restore()
        g = QLinearGradient(0, T + h, 0, T)
        for i, s in enumerate(RAMP[theme.name()]):
            g.setColorAt(i / 5, theme.q(s))
        bx = L + w + 20
        p.fillRect(QRectF(bx, T, 14, h), g)
        for v in ticks(self.lo, self.hi, 5):
            p.drawText(QRectF(bx + 20, T + (self.hi - v) / (self.hi - self.lo) * h - 9, 76, 18), LEFT | MIDDLE, f"{v:g}" + (f" {self.unit}" if v == ticks(self.lo, self.hi, 5)[-1] else ""))
        if self.mouse is not None:
            i, j = int((self.mouse.x() - L) / w * len(self.x) // 1), int((T + h - self.mouse.y()) / h * len(self.y) // 1)
            if 0 <= i < len(self.x) and 0 <= j < len(self.y) and np.isfinite(self.z[i, j]):
                cw, ch = w / len(self.x), h / len(self.y)
                p.setPen(QPen(theme.q("text"), 1.5))
                p.drawRect(QRectF(L + i * cw, T + h - (j + 1) * ch, cw, ch))
                t = f"{short(self.x[i], x1 - x0)}, {short(self.y[j], y1 - y0)}:  {self.z[i, j]:.1f} {self.unit}"
                bw = p.fontMetrics().horizontalAdvance(t) + 16
                at = QRectF(min(L + i * cw + cw + 6, self.width() - bw - 4), max(T + h - (j + 1) * ch - 26, 2), bw, 22)
                p.fillRect(at, theme.q("panel", 240))
                p.drawText(at, CENTER, t)

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        self.update()

    def leaveEvent(self, e):
        self.mouse = None
        self.update()
