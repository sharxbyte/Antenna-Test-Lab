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


# one hue, from what recedes into the background to what stands out
RAMP = {"dark": ["#17222f", "#0f4a96", "#1b64be", "#338ced", "#84b9f3", "#e2effd"],
        "light": ["#eef5fd", "#b6d5f8", "#6aabf1", "#257de0", "#1757ac", "#0b2c5c"]}
POLES = {"dark": ("#14b8a6", "#4a525b", "#ec4899"), "light": ("#0d9488", "#c9cfd5", "#db2777")}    # airflow: teal, grey, pink
# every radar picture, weakest to strongest: black, dark blue, blue, green, yellow, orange, red, brown, purple, white
# (user, 2026-12-14). No colour here is in the airflow's scale above
RADAR = ["#000000", "#0a1650", "#1f5fe0", "#2fae3a", "#f2d422", "#f28a1c", "#d8261c", "#7a4a1e", "#8a2fc4", "#ffffff"]


def _mix(stops, t):
    c = np.array([[int(s[i:i + 2], 16) for i in (1, 3, 5)] for s in stops], float)
    t = np.clip(np.nan_to_num(np.asarray(t, float)), 0, 1) * (len(stops) - 1)
    i = np.minimum(t.astype(int), len(stops) - 2)
    return (c[i] + (c[i + 1] - c[i]) * (t - i)[..., None]).astype(np.uint8)


def shade(t):
    """Colours for values from 0 to 1."""
    return _mix(RAMP[theme.name()], t)


def radar_colours(t):
    """Radar colours for values from 0 (weakest) to 1 (strongest)."""
    return _mix(RADAR, t)


def radar_db(x, span=40.0):
    """0..1 on the radar map for echoes (power, linear): the strongest at 1, `span` dB below it at 0. (t, top in dB)."""
    d = 10 * np.log10(np.maximum(np.asarray(x, float), 1e-300))
    top = float(np.nanmax(d)) if np.isfinite(d).any() else 0.0
    return np.clip((d - (top - span)) / span, 0, 1), top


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


class RingPlot(QWidget):
    """Level round the model in one plane, with the model's outline in the middle and a limit drawn as a ring."""
    HOLE = .3                                          # share of the radius kept for the outline

    def __init__(self, height=330):
        super().__init__()
        self.setMinimumSize(260, height)
        self.setMouseTracking(True)
        self.ang, self.v, self.unit, self.names, self.shape = np.zeros(0), np.zeros(0), "dBsm", ("",) * 4, None
        self.lo, self.top, self.limit, self.start, self.turn, self.mouse = -60.0, 0.0, None, 90.0, 1, None

    def set(self, ang, v, unit, names, shape, lo, top, limit, start, turn):
        """names: at 0, 90, 180 and 270 degrees. shape: (n, 3, 2) triangles, across and up the screen, at most 1 from the centre.

        start: where 0 degrees points on the screen, counter-clockwise from the right. turn: 1 counter-clockwise, -1 clockwise.
        """
        self.ang, self.v, self.unit, self.names, self.shape = np.asarray(ang), np.asarray(v), unit, names, shape
        self.lo, self.top, self.limit, self.start, self.turn = lo, top, limit, start, turn
        self.update()

    def over(self):
        return self.v > self.limit

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        self.update()

    def leaveEvent(self, e):
        self.mouse = None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not len(self.ang):
            return
        W, H = self.width(), self.height()
        R, cx, cy = min(W, H - 18) / 2 - 24, W / 2, H / 2 + 9
        rad = lambda v: R * (self.HOLE + (1 - self.HOLE) * np.clip((v - self.lo) / (self.top - self.lo), 0, 1))
        screen = np.radians(self.start + self.turn * self.ang)

        def at(i, r):
            return QPointF(cx + r * np.cos(screen[i]), cy - r * np.sin(screen[i]))
        if self.shape is not None:
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.WindingFill)
            k = R * self.HOLE * .86
            turned = np.linalg.det(self.shape[:, 1:] - self.shape[:, :1]) < 0      # all wound one way, so that overlaps add up
            for t, back in zip(self.shape, turned):
                t = t[::-1] if back else t
                path.addPolygon(QPolygonF([QPointF(cx + k * x, cy - k * y) for x, y in t] + [QPointF(cx + k * t[0][0], cy - k * t[0][1])]))
            p.fillPath(path, theme.q("mesh"))
        for g in ticks(self.lo, self.top, 5):
            p.setPen(QPen(theme.q("line"), 1))
            p.drawEllipse(QPointF(cx, cy), rad(g), rad(g))
            p.setPen(theme.q("muted"))
            p.drawText(QPointF(cx + 3, cy - rad(g) + 12), f"{g:.0f}")
        p.setPen(theme.q("muted"))
        for a, t in zip((0, 90, 180, 270), self.names):
            x = np.radians(self.start + self.turn * a)
            p.drawText(QRectF(cx + (R + 13) * np.cos(x) - 32, cy - (R + 13) * np.sin(x) - 9, 64, 18), CENTER, t)
        n, over = len(self.v), self.over() if self.limit is not None else np.zeros(len(self.v), bool)
        ring = QPolygonF([at(i % n, rad(self.v[i % n])) for i in range(n + 1)])
        if self.limit is not None and self.lo < self.limit < self.top:
            r = rad(self.limit)
            for a, b in self._runs(over):              # what is over the limit, hatched between the ring and the curve
                q = [at(i % n, rad(self.v[i % n])) for i in range(a, b)] + [at(i % n, r) for i in range(b - 1, a - 1, -1)]
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(theme.q("error"), Qt.BrushStyle.BDiagPattern))
                p.drawPolygon(QPolygonF(q))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(theme.q("error"), 2, Qt.PenStyle.DashLine))
            p.drawEllipse(QPointF(cx, cy), r, r)
            p.drawText(QPointF(cx + 3, cy + r - 4), f"Limit {self.limit:g}")
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(theme.q("s1"), 1.6))
        p.drawPolyline(ring)
        for a, b in self._runs(over):
            p.setPen(QPen(theme.q("error"), 3))
            p.drawPolyline(QPolygonF([at(i % n, rad(self.v[i % n])) for i in range(a, b)] or [QPointF()]))
        if self.mouse is not None:
            a = np.degrees(np.arctan2(cy - self.mouse.y(), self.mouse.x() - cx))
            i = int(np.argmin(np.abs((np.degrees(screen) - a + 180) % 360 - 180)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.q("text"))
            p.drawEllipse(at(i, rad(self.v[i])), 4, 4)
            p.setPen(theme.q("text"))
            p.drawText(QRectF(0, 0, W, 18), CENTER, f"{self.ang[i]:.4g}°   {self.v[i]:.1f} {self.unit}" + ("   over the limit" if over[i] else ""))

    @staticmethod
    def _runs(on):
        """[start, stop) of every unbroken run, where one that passes the end carries on past n."""
        n = len(on)
        if not on.any():
            return []
        if on.all():
            return [(0, n + 1)]
        s = int(np.nonzero(~on)[0][0])
        d = np.diff(np.r_[0, np.roll(on, -s).astype(int), 0])
        return [(int(a) + s, int(b) + s) for a, b in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0])]


class StealthScale(QWidget):
    """A dBsm axis with the published levels as labelled marks, and the model's echo marked on it.

    Labels are stacked in rows above the axis, each in the lowest row where it does not touch the one before."""
    LO, HI = -55.0, 25.0
    FILL = {"stealth": "detected", "typical": "muted", "limit": "error"}
    ROW = 15

    def __init__(self):
        super().__init__()
        self.levels, self.now, self.span, self.note = [], None, None, ""
        self.rows = 1
        self.setMinimumHeight(90)

    def set(self, levels, now=None, span=None, note=""):
        """levels: stealth.levels(). now: the echo now, dBsm. span: (lowest, highest) of a scan, dBsm."""
        self.levels, self.now, self.span, self.note = levels, now, span, note
        self.fit_height()
        self.update()

    def x(self, v):
        return 10 + (min(max(v, self.LO), self.HI) - self.LO) / (self.HI - self.LO) * (self.width() - 20)

    def placed(self):
        """[(level, text, x, row, left)], rows counted up from the axis. left: the text ends at the mark instead of starting there."""
        fm = self.fontMetrics()
        rows, out = [], []                            # rows: [[(start, end)]] taken in each row
        for lv in self.levels:
            name, lo, hi, kind = lv
            text = f"{name} {lo:g}" if kind == "limit" else name
            x, width = self.x(lo), fm.horizontalAdvance(text) + 8
            left = x + width > self.width() - 4
            span = (x - width, max(x, self.x(hi)) + 4) if left else (x, max(x + width, self.x(hi) + 4))
            r = next((i for i, taken in enumerate(rows) if all(span[1] <= a or span[0] >= b for a, b in taken)), len(rows))
            if r == len(rows):
                rows.append([])
            rows[r].append(span)
            out.append((lv, text, x, r, left))
        return out

    def fit_height(self):
        """Tall enough for the rows of labels at the present width."""
        self.setMinimumHeight(self.ROW * (max((x[3] for x in self.placed()), default=0) + 1) + 76)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit_height()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        placed = self.placed()
        rows = max((x[3] for x in placed), default=0) + 1
        axis = 8.0 + self.ROW * rows + 8
        for (name, lo, hi, kind), text, x, r, left in placed:
            y = axis - 8 - self.ROW * r
            colour = theme.q(self.FILL[kind], 200 if kind != "typical" else 150)
            if kind == "stealth":
                p.fillRect(QRectF(self.x(lo), axis - 8, max(self.x(hi) - self.x(lo), 3), 8), theme.q("detected", 150))
            p.setPen(QPen(colour, 2 if kind == "limit" else 1, Qt.PenStyle.DashLine if kind == "limit" else Qt.PenStyle.SolidLine))
            p.drawLine(QPointF(x, axis), QPointF(x, y))
            if hi > lo:
                p.drawLine(QPointF(x, y), QPointF(self.x(hi), y))
            p.setPen(theme.q("muted" if kind == "typical" else "text"))
            p.drawText(QRectF(x - 403, y - self.ROW + 2, 400, self.ROW), RIGHT | MIDDLE, text) if left else \
                p.drawText(QRectF(x + 3, y - self.ROW + 2, 400, self.ROW), LEFT | MIDDLE, text)
        p.setPen(QPen(theme.q("line"), 1))
        p.drawLine(QPointF(self.x(self.LO), axis), QPointF(self.x(self.HI), axis))
        if self.span is not None:
            a, b = self.x(self.span[0]), self.x(self.span[1])
            p.fillRect(QRectF(a, axis - 3, max(b - a, 2), 6), theme.q("s1", 160))
        if self.now is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.q("s1"))
            x = self.x(self.now)
            p.drawPolygon(QPolygonF([QPointF(x, axis + 1), QPointF(x - 6, axis + 11), QPointF(x + 6, axis + 11)]))
        p.setPen(theme.q("muted"))
        for t in ticks(self.LO, self.HI, 8):
            p.drawLine(QPointF(self.x(t), axis), QPointF(self.x(t), axis + 4))
            p.drawText(QRectF(self.x(t) - 30, axis + 12, 60, 14), CENTER, f"{t:g}")
        p.drawText(QRectF(10, axis + 26, self.width() - 20, 14), CENTER, "Echo at full size, dBsm")
        p.drawText(QRectF(10, axis + 41, self.width() - 20, 19), LEFT, self.note)


class ColourKey(QWidget):
    """What the colours in the 3D view mean: a title, then swatches with words, or a gradient with words under it."""

    def __init__(self):
        super().__init__()
        self.rows = []

    @staticmethod
    def lines(items):
        """The items in lines: a gradient has a line of its own, swatches go three to a line."""
        out = []
        for colour, words in items:
            if isinstance(colour, (list, tuple)):
                out.append([(colour, words)])
            elif out and len(out[-1]) < 3 and not isinstance(out[-1][0][0], (list, tuple)):
                out[-1].append((colour, words))
            else:
                out.append([(colour, words)])
        return out

    def set(self, rows):
        """rows: [(title, [(colour key or None, text) or ([colours, weakest first], [texts along the bar])])]."""
        self.rows = rows
        self.setFixedHeight(8 + 18 * sum(1 + sum(2 if isinstance(line[0][0], (list, tuple)) else 1 for line in self.lines(items))
                                         for _, items in rows) if rows else 0)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        y, full = 4.0, self.width() - 16
        w = full / 3
        for title, items in self.rows:
            p.setPen(theme.q("text"))
            p.drawText(QRectF(8, y - 1, full, 19), LEFT | MIDDLE, title)
            y += 18
            for line in self.lines(items):
                p.setPen(theme.q("muted"))
                if isinstance(line[0][0], (list, tuple)):
                    stops, words = line[0]
                    g = QLinearGradient(8, 0, 8 + full, 0)
                    for i, c in enumerate(stops):
                        g.setColorAt(i / (len(stops) - 1), theme.q(c))
                    p.fillRect(QRectF(8, y + 2, full, 13), g)
                    p.drawRect(QRectF(8, y + 2, full, 13))
                    for i, text in enumerate(words):
                        al = LEFT if i == 0 else RIGHT if i == len(words) - 1 else CENTER
                        p.drawText(QRectF(8, y + 17, full, 19), al | MIDDLE, text)
                    y += 36
                    continue
                for i, (colour, text) in enumerate(line):
                    if colour:
                        p.fillRect(QRectF(8 + w * i, y + 3, 12, 10), theme.q(colour))
                    p.drawText(QRectF(24 + w * i, y - 1, w - 18, 19), LEFT | MIDDLE, text)
                y += 18
