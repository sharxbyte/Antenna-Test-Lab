"""A design as a PDF drawing: views with dimensions, a title block, the sizes, the cut list and the projected performance.

The performance is the program's own calculation (nec2++ for the wires as modelled): a projection, not a measurement.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
from PySide6.QtCore import QMarginsF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen, QPolygonF

from .. import __version__, export, legal, nec
from .. import params as P

INK, FAINT, ACCENT = QColor("#111111"), QColor("#888888"), QColor("#7a2fb8")


def solve(design, progress=None, stop=None):
    """What the drawing needs that takes time: (result, facts, frequencies, impedances)."""
    r = nec.of(design)
    if progress:
        progress(.2)
    f = design.freq * np.linspace(.94, 1.06, 41)
    z = nec.sweep(design, f, lambda x: progress and progress(.2 + .8 * x), stop)
    return r, nec.facts(r), f, z


def write(design, path, solved, unit="m", callsign=""):
    """Write the drawing. solved: what `solve` gave."""
    r, q, f, z = solved
    pdf = QPdfWriter(str(path))
    pdf.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.Letter), QPageLayout.Orientation.Landscape, QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter))
    pdf.setResolution(300)
    pdf.setTitle(f"{design.name}: drawing")
    pdf.setCreator(f"Antenna Test Lab {__version__}")
    p = QPainter(pdf)
    try:
        W, H = pdf.width(), pdf.height()
        mm = pdf.resolution() / 25.4
        d = _Draw(p, mm, unit)
        _page_views(d, design, W, H, r, q, callsign)
        pdf.newPage()
        _page_numbers(d, design, W, H, r, q, f, z)
    finally:
        p.end()


class _Draw:
    def __init__(self, p, mm, unit):
        self.p, self.mm, self.unit = p, mm, unit

    def font(self, size, bold=False):
        f = QFont("Arial")
        f.setPointSizeF(size)
        f.setBold(bold)
        self.p.setFont(f)

    def pen(self, c=INK, width=.25, dash=False):
        q = QPen(c, width * self.mm)
        if dash:
            q.setStyle(Qt.PenStyle.DashLine)
        self.p.setPen(q)

    def text(self, x, y, t, size=8, bold=False, align=Qt.AlignmentFlag.AlignLeft, w=None):
        self.font(size, bold)
        w = w or 200 * self.mm
        flags = align | Qt.AlignmentFlag.AlignTop
        x0 = x - w / 2 if align & Qt.AlignmentFlag.AlignHCenter else x - w if align & Qt.AlignmentFlag.AlignRight else x
        r = self.p.boundingRect(QRectF(x0, y, w, 2000 * self.mm), flags | Qt.TextFlag.TextWordWrap, t)
        self.p.drawText(r, flags | Qt.TextFlag.TextWordWrap, t)
        return r.bottom()

    def length(self, m):
        return P.show(m, self.unit)

    def table(self, x, y, w, rows, head=None, size=7, weights=None):
        """Rows of cells across a width, with lines between them; weights: how wide each column is against the others.
        Returns the bottom."""
        n = len((head or rows[0]) if rows or head else [1])
        wt = np.asarray(weights or [1] * n, float)
        edge = np.r_[0, np.cumsum(wt / wt.sum() * w)]
        h = size * .353 * 1.75 * self.mm                 # points to mm, with room between the lines
        for k, cells in enumerate(([head] if head else []) + rows):
            self.font(size, bool(head) and k == 0)
            for i, c in enumerate(cells):
                self.p.drawText(QRectF(x + edge[i] + self.mm, y, edge[i + 1] - edge[i] - 2 * self.mm, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(c))
            y += h
            self.pen(FAINT, .15)
            self.p.drawLine(QPointF(x, y), QPointF(x + w, y))
            self.pen()
        return y


def _frame(d, W, H, design, page, callsign=""):
    """Border and title block."""
    p, mm = d.p, d.mm
    d.pen(INK, .5)
    p.drawRect(QRectF(0, 0, W, H))
    tb = QRectF(W - 120 * mm, H - 28 * mm, 120 * mm, 28 * mm)
    p.drawRect(tb)
    d.text(tb.left() + 3 * mm, tb.top() + 2 * mm, design.name, 11, True, w=114 * mm)
    d.text(tb.left() + 3 * mm, tb.top() + 9 * mm, f"{design.freq / 1e6:.6g} MHz · {design.power:g} W · ground: {design.ground}" + (f" · {callsign}" if callsign else ""), 7, w=114 * mm)
    d.text(tb.left() + 3 * mm, tb.top() + 14 * mm, f"Antenna Test Lab {__version__} · {dt.date.today():%Y-%m-%d} · sheet {page} of 2 · lengths in {'inches and feet' if d.unit == 'ft' else 'metric units'}", 7, w=114 * mm)
    d.text(tb.left() + 3 * mm, tb.top() + 19 * mm, legal.SHORT, 5, w=114 * mm)


def _scale(boxes, rect):
    """Scale and offset that fit 2D points into a rectangle, the same scale both ways."""
    P_ = np.array([q for a, b, *_ in boxes for q in (a, b)], float)
    lo, hi = P_.min(0), P_.max(0)
    span = np.maximum(hi - lo, 1e-6)
    k = min(rect.width() / span[0], rect.height() / span[1])
    off = np.array([rect.center().x(), rect.center().y()]) - (lo + hi) / 2 * k * np.array([1, -1])
    return lambda v: QPointF(off[0] + v[0] * k, off[1] - v[1] * k), k


def _view(d, design, rect, view, title, dims=False):
    p, mm = d.p, d.mm
    d.text(rect.left(), rect.top() - 6 * mm, title, 9, True)
    pieces = export.outline(design, view)
    if not pieces:
        return
    inner = rect.adjusted(14 * mm, 10 * mm, -14 * mm, -10 * mm)
    at, k = _scale(pieces, inner)
    for a, b, r, _ in pieces:
        d.pen(INK, max(.35, min(2 * r * k / mm, 3)))
        p.drawLine(at(a), at(b))
    if not dims:
        return
    offs = {}
    low = min(min(a[1], b[1]) for a, b, *_ in pieces)      # spacings are drawn below the antenna
    for a, b, L, kind in export.dimensions(design):
        a, b = np.array(a, float), np.array(b, float)
        if kind == "spacing":
            a[1] = b[1] = low
        if L < 1e-4:
            continue
        u = (b - a) / max(np.linalg.norm(b - a), 1e-12)
        n = np.array([-u[1], u[0]])
        step = offs.get(kind, 0)                       # spacings alternate in two rows so their texts do not meet
        offs[kind] = step + 1
        gap = -5 * mm / k if kind == "length" else -(6 + 5 * (step % 2)) * mm / k
        pa, pb = a + n * gap, b + n * gap
        d.pen(ACCENT, .18)
        p.drawLine(at(a), at(pa))
        p.drawLine(at(b), at(pb))
        p.drawLine(at(pa), at(pb))
        for e, s in ((pa, 1), (pb, -1)):
            tip, back = at(e), at(e + s * u * 2.5 * mm / k)
            side = QPointF(-(back.y() - tip.y()) * .35, (back.x() - tip.x()) * .35)
            p.setBrush(ACCENT)
            p.drawPolygon(QPolygonF([tip, back + side, back - side]))
            p.setBrush(Qt.BrushStyle.NoBrush)
        mid = at((pa + pb) / 2)
        p.save()
        p.translate(mid)
        ang = np.degrees(np.arctan2(-(at(pb).y() - at(pa).y()), at(pb).x() - at(pa).x()))
        if ang > 90 or ang < -90:
            ang += 180
        p.rotate(-ang)
        d.font(6.5)
        d.pen(ACCENT)
        p.drawText(QRectF(-40 * mm, -4.2 * mm, 80 * mm, 4 * mm), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, d.length(L))
        p.restore()
    d.pen()


def _page_views(d, design, W, H, r, q, callsign):
    mm = d.mm
    _frame(d, W, H, design, 1, callsign)
    top = QRectF(10 * mm, 16 * mm, W * .62, H * .55)
    _view(d, design, top, "top", "Top view (x forward, y across), as modelled, with lengths and spacings", True)
    side = QRectF(10 * mm, top.bottom() + 16 * mm, W * .3, H - top.bottom() - 48 * mm)
    _view(d, design, side, "side", "Side view (x forward, z up)")
    front = QRectF(side.right() + 10 * mm, side.top(), W * .3, side.height())
    _view(d, design, front, "front", "Front view (y across, z up)")
    x0, y = W * .66, 16 * mm
    d.text(x0, y, "Projected performance", 10, True)
    y += 7 * mm
    rows = [("Feed point", f"{r.z[0].real:.1f} {'+' if r.z[0].imag >= 0 else '−'} j{abs(r.z[0].imag):.1f} Ω"), (f"SWR against {design.z0:g} Ω", f"{r.swr:.2f}"),
            ("Gain", f"{q['gain']:.2f} dBi ({q['gain'] - 2.15:.2f} dBd)"), ("Strongest", f"bearing {q['phi']:.0f}°, {q['elevation']:.0f}° up"),
            ("Front to back", f"{q['front_back']:.1f} dB"), ("Beam width", f"{q['width_az']:.0f}° across" if q["width_az"] else "all round"),
            ("Radiated", "not worked out" if r.efficiency is None else f"{r.efficiency:.0%} of the power"),
            ("EIRP", f"{design.power * 10 ** (q['gain'] / 10):.4g} W at {design.power:g} W in")]
    y = d.table(x0, y, W - x0 - 6 * mm, [list(x) for x in rows])
    y += 6 * mm
    d.text(x0, y, "Calculated by nec2++ for the wires as drawn, in "
                  + {"free": "free space", "perfect": "over perfect ground", "real": "over " + design.earth}.get(design.ground, design.ground)
                  + ". The real antenna differs with its mounting, feed line and surroundings: trim it to the measured SWR.", 7, w=W - x0 - 6 * mm)


def _page_numbers(d, design, W, H, r, q, f, z):
    mm, p = d.mm, d.p
    _frame(d, W, H, design, 2)
    x0, y = 10 * mm, 12 * mm
    d.text(x0, y, "Sizes", 10, True)
    y += 7 * mm
    vals = design.values()
    rows = []
    for k, v in design.params.items():
        a, _ = design.size_label(k)
        x = vals.get(k)
        shown = d.length(x) if P.fixed_length(v) or "wavelength" in v else f"{x:.6g}" if isinstance(x, (int, float)) else str(x)
        rows.append([a, shown, v])
    y = d.table(x0, y, W * .45, rows or [["No sizes", "", ""]], ["Size", "Value", "As written"])
    y += 6 * mm
    d.text(x0, y, "Cut list", 10, True)
    y += 7 * mm
    cut = {}
    for t in export.tubes(design, False):                # the left and right tubes of an element are one line, two pieces
        key = (t.name.replace(" left", "").replace(" right", ""), d.length(float(np.linalg.norm(t.b - t.a))), d.length(2 * t.r), t.material or "as chosen")
        cut[key] = cut.get(key, 0) + 1
    cut = [[n, k, L, D, m] for (n, L, D, m), k in cut.items()]
    most = int((H - y - 40 * mm) / (7 * .353 * 1.75 * mm)) - 1
    y = d.table(x0, y, W * .45, cut[:most], ["Piece", "How many", "Length showing", "Outside diameter", "Metal"], weights=[3.2, 1, 1.4, 1.5, 2])
    if len(cut) > most:
        d.text(x0, y + 2 * mm, f"... and {len(cut) - most} more pieces: export the CAD model or the report for all of them", 7)
    d.text(x0, H - 32 * mm, "Lengths are the parts that show: add the overlap inside the next tube, clamps, and what each bend takes.", 7, w=W * .45)
    # SWR against frequency
    g = QRectF(W * .52, 18 * mm, W * .44, H * .36)
    d.text(g.left(), g.top() - 7 * mm, "SWR against frequency", 10, True)
    s = np.minimum(nec.swr(z, design.z0), 10)
    _plot(d, g, f / 1e6, s, 1, max(3.0, float(min(10, s.max()))), "MHz", "SWR", design.freq / 1e6)
    # pattern cuts
    from .common import cuts
    az, el = cuts(r, q)
    size = min(W * .2, H * .36)
    for i, (title, (ang, gain)) in enumerate((("Seen from above, dBi", az), ("Seen from the side, dBi", el))):
        c = QPointF(W * .52 + size / 2 + i * (size + 14 * mm), g.bottom() + 22 * mm + size / 2)
        d.text(c.x() - size / 2, c.y() - size / 2 - 7 * mm, title, 9, True)
        _polar(d, c, size / 2, np.asarray(ang, float), np.asarray(gain, float))


def _plot(d, rect, x, y, lo, hi, xu, yu, mark=None):
    p, mm = d.p, d.mm
    d.pen(FAINT, .15)
    p.drawRect(rect)
    X = lambda v: rect.left() + (v - x[0]) / max(x[-1] - x[0], 1e-12) * rect.width()
    Y = lambda v: rect.bottom() - (min(max(v, lo), hi) - lo) / (hi - lo) * rect.height()
    d.font(6)
    for v in np.linspace(lo, hi, 5):
        p.drawLine(QPointF(rect.left(), Y(v)), QPointF(rect.right(), Y(v)))
        p.drawText(QRectF(rect.left() - 12 * mm, Y(v) - 2 * mm, 11 * mm, 4 * mm), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{v:.3g}")
    for v in np.linspace(x[0], x[-1], 5):
        p.drawText(QRectF(X(v) - 10 * mm, rect.bottom() + 1 * mm, 20 * mm, 4 * mm), Qt.AlignmentFlag.AlignHCenter, f"{v:.4g}")
    p.drawText(QRectF(rect.left(), rect.bottom() + 5 * mm, rect.width(), 4 * mm), Qt.AlignmentFlag.AlignHCenter, xu)
    if lo < 2 < hi:
        d.pen(FAINT, .2, True)
        p.drawLine(QPointF(rect.left(), Y(2)), QPointF(rect.right(), Y(2)))
    if mark is not None:
        d.pen(ACCENT, .2, True)
        p.drawLine(QPointF(X(mark), rect.top()), QPointF(X(mark), rect.bottom()))
    d.pen(INK, .45)
    p.drawPolyline(QPolygonF([QPointF(X(a), Y(b)) for a, b in zip(x, y)]))


def _polar(d, c, R, ang, gain, span=30.0):
    p = d.p
    top = float(np.ceil(np.nanmax(gain) / 2) * 2)
    d.pen(FAINT, .15)
    d.font(5.5)
    for k in range(4):
        rr = R * (1 - k / 3)
        p.drawEllipse(c, rr, rr)
        p.drawText(QRectF(c.x() + 1, c.y() - rr, 60 * d.mm, 3 * d.mm), Qt.AlignmentFlag.AlignLeft, f"{top - span * k / 3:.0f}")
    for a in range(0, 360, 30):
        t = np.radians(a)
        p.drawLine(c, QPointF(c.x() + R * np.sin(t), c.y() - R * np.cos(t)))
    rr = R * np.clip((gain - (top - span)) / span, 0, 1)
    t = np.radians(ang)
    d.pen(INK, .45)
    p.drawPolyline(QPolygonF([QPointF(c.x() + a * np.cos(b), c.y() - a * np.sin(b)) for a, b in zip(rr, t)]))
