"""Parametric CAD: sketches with constraints and dimensions, and a list of features that build a solid from them.

Sketch positions are millimetres; every dimension is a formula (params.py) that may use the antenna's own values. The
constraints are solved by planegcs, FreeCAD's solver, and the solids are OpenCascade ones (cad.py), in millimetres.
"""
from __future__ import annotations

import base64
from copy import deepcopy
from dataclasses import dataclass, field

import numpy as np

from . import cad
from . import params as P

PLANES = {"Top": ((1, 0, 0), (0, 1, 0)), "Front": ((0, 1, 0), (0, 0, 1)), "Side": ((1, 0, 0), (0, 0, 1))}
# kind: (words, what must be chosen, whether it has a value). p point, l line, c circle or arc
RULES = {
    "together": ("Points together", ("pp",), False), "level": ("Horizontal", ("l", "pp"), False), "upright": ("Vertical", ("l", "pp"), False),
    "parallel": ("Parallel", ("ll",), False), "square": ("Perpendicular", ("ll",), False), "equal": ("Equal", ("ll", "cc"), False),
    "touch": ("Tangent", ("lc", "cc"), False), "centred": ("Same centre", ("cc",), False), "mirror": ("Mirrored across a line", ("ppl",), False), "on": ("Point on line or curve", ("pl", "pc"), False), "middle": ("Point in the middle", ("pl",), False),
    "fixed": ("Fixed in place", ("p",), False), "length": ("Distance", ("l", "pp", "pl"), True), "across": ("Distance sideways", ("pp", "l"), True),
    "up": ("Distance up", ("pp", "l"), True), "radius": ("Radius", ("c",), True), "across_all": ("Diameter", ("c",), True), "angle": ("Angle", ("ll",), True)}


@dataclass
class Sketch:
    """points: [[x, y]], the first is the origin. items: [kind, a, b, c, construction]: line (from, to), circle (centre, -, radius),
    arc (centre, from, to), turning left, and spline (first, last, [every point in order]). on: the face of a solid it lies on, as
    dict(part, step, face, o, n, u, v), or None for one of the three planes. rules: [kind, [("p" or "i", number), ...], formula]."""
    name: str = "Sketch"
    plane: str = "Top"
    offset: str = "0"
    points: list = field(default_factory=lambda: [[0.0, 0.0]])
    items: list = field(default_factory=list)
    rules: list = field(default_factory=list)
    on: dict | None = None

    # ------------------------------------------------------------ drawing
    def point(self, x, y, near=1e-9):
        for i, p in enumerate(self.points):
            if abs(p[0] - x) <= near and abs(p[1] - y) <= near:
                return i
        self.points.append([float(x), float(y)])
        return len(self.points) - 1

    def line(self, a, b, construction=False):
        if a == b:
            raise ValueError("A line needs two different points")
        self.items.append(["line", a, b, None, construction])
        return len(self.items) - 1

    def circle(self, c, r, construction=False):
        self.items.append(["circle", c, None, float(r), construction])
        return len(self.items) - 1

    def arc(self, c, a, b, construction=False):
        self.items.append(["arc", c, a, b, construction])
        return len(self.items) - 1

    def rectangle(self, x0, y0, x1, y1):
        """Four lines that stay a rectangle."""
        p = [self.point(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        n = [self.line(p[i], p[(i + 1) % 4]) for i in range(4)]
        self.rules += [["level", [["i", n[0]]], ""], ["upright", [["i", n[1]]], ""], ["level", [["i", n[2]]], ""], ["upright", [["i", n[3]]], ""]]
        return n

    def polygon(self, cx, cy, x, y, sides):
        """A regular polygon with one corner at (x, y), held by a construction circle and equal sides."""
        n, c = int(sides), self.point(cx, cy)
        if not 3 <= n <= 60:
            raise ValueError("A polygon has 3 to 60 sides")
        R, t = float(np.hypot(x - cx, y - cy)), np.arctan2(y - cy, x - cx)
        ring = self.circle(c, R, True)
        p = [self.point(cx + R * np.cos(t + 2 * np.pi * k / n), cy + R * np.sin(t + 2 * np.pi * k / n)) for k in range(n)]
        L = [self.line(p[k], p[(k + 1) % n]) for k in range(n)]
        self.rules += [["on", [["p", q], ["i", ring]], ""] for q in p] + [["equal", [["i", L[0]], ["i", k]], ""] for k in L[1:]]
        return L

    def slot(self, x0, y0, x1, y1, r):
        """Two round ends joined by straight sides; the two centres are the given places."""
        u = np.subtract((x1, y1), (x0, y0)).astype(float)
        if not np.hypot(*u) > 1e-9 or not r > 0:
            raise ValueError("A slot needs two different centres and a width")
        u /= np.hypot(*u)
        n = np.array([-u[1], u[0]]) * r
        a, b = np.array([x0, y0], float), np.array([x1, y1], float)
        ca, cb, a1, a2, b1, b2 = [self.point(*q) for q in (a, b, a + n, a - n, b - n, b + n)]
        arcs = self.arc(ca, a1, a2), self.arc(cb, b1, b2)
        sides = self.line(a2, b1), self.line(b2, a1)
        self.rules += [["touch", [["i", L], ["i", k]], ""] for L in sides for k in arcs] + [["equal", [["i", arcs[0]], ["i", arcs[1]]], ""]]
        return [*arcs, *sides]

    def arc3(self, a, b, m, construction=False):
        """An arc from a to b through m."""
        (x1, y1), (x2, y2), (x3, y3) = a, m, b
        d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
        if abs(d) < 1e-9 * max(abs(x1 - x3) + abs(y1 - y3), 1e-9):
            raise ValueError("The three points lie on a line")
        q = [x * x + y * y for x, y in (a, m, b)]
        c = (q[0] * (y2 - y3) + q[1] * (y3 - y1) + q[2] * (y1 - y2)) / d, (q[0] * (x3 - x2) + q[1] * (x1 - x3) + q[2] * (x2 - x1)) / d
        left = (x3 - x1) * (y2 - y1) - (y3 - y1) * (x2 - x1) < 0                # m lies to the right of a to b: the arc turns left
        ia, ib = self.point(*a), self.point(*b)
        return self.arc(self.point(*c), *((ia, ib) if left else (ib, ia)), construction)

    def spline(self, ids, construction=False):
        if len(ids) < 3:
            raise ValueError("A spline needs at least three points")
        self.items.append(["spline", ids[0], ids[-1], list(ids), construction])
        return len(self.items) - 1

    def fillet(self, i, j, r):
        """Round the corner where two lines meet."""
        A, B = self.items[i], self.items[j]
        shared = {A[1], A[2]} & {B[1], B[2]} if A[0] == B[0] == "line" else set()
        if len(shared) != 1:
            raise ValueError("Choose two lines that meet at a corner")
        k = shared.pop()
        p = np.array(self.points[k])
        u, v = [(lambda w: w / np.hypot(*w))(np.array(self.points[it[1] if it[2] == k else it[2]]) - p) for it in (A, B)]
        half = np.arccos(np.clip(u @ v, -1, 1)) / 2
        if not .01 < half < np.pi / 2 - .01:
            raise ValueError("These lines run straight on: there is no corner to round")
        t = r / np.tan(half)
        room = min(np.hypot(*(np.array(self.points[it[1]]) - self.points[it[2]])) for it in (A, B))
        if not 0 < t < room:
            raise ValueError("The radius is too large for these lines")
        c = p + (u + v) / np.hypot(*(u + v)) * r / np.sin(half)
        a, b = self.point(*(p + u * t)), self.point(*(p + v * t))
        for it, q in ((A, a), (B, b)):
            it[1 if it[1] == k else 2] = q
        turn = (p + u * t - c)[0] * (p + v * t - c)[1] - (p + u * t - c)[1] * (p + v * t - c)[0]
        n = self.arc(self.point(*c), *((a, b) if turn > 0 else (b, a)))
        self.rules = [x for x in self.rules if not (["p", k] in x[1] and k)]
        self.rules += [["touch", [["i", i], ["i", n]], ""], ["touch", [["i", j], ["i", n]], ""], ["radius", [["i", n]], f"{r:.6g} mm"]]
        if k and not any(k in self.ends(q) for q in range(len(self.items))):
            self.remove([("p", k)])
        return n

    def mirror(self, refs, line):
        """Mirrored copies of items, held symmetric to the line."""
        if self.items[line][0] != "line":
            raise ValueError("Choose a line to mirror across")
        a, b = [np.array(self.points[k]) for k in self.items[line][1:3]]
        u, made = (b - a) / np.hypot(*(b - a)), {}

        def other(k):
            if k not in made:
                q = np.array(self.points[k]) - a
                w = a + 2 * u * (q @ u) - q
                if np.hypot(*(w - self.points[k])) < 1e-9:
                    made[k] = k
                else:
                    self.points.append(w.tolist())
                    made[k] = len(self.points) - 1
                    self.rules.append(["mirror", [["p", k], ["p", made[k]], ["i", line]], ""])
            return made[k]
        for i in [i for t, i in refs if t == "i" and i != line]:
            k, p, q, r, con = self.items[i]
            if k == "circle":
                n = self.circle(other(p), r, con)
                self.rules.append(["equal", [["i", i], ["i", n]], ""])
            elif k == "arc":
                self.items.append(["arc", other(p), other(r), other(q), con])
            elif k == "spline":
                self.spline([other(x) for x in r], con)
            else:
                self.line(other(p), other(q), con)

    def rule(self, kind, refs, value=""):
        k = self.kinds(refs)
        if k not in RULES[kind][1]:
            raise ValueError(f"{RULES[kind][0]} needs another choice of points and lines")
        self.rules.append([kind, [list(r) for r in self.order(refs)], str(value)])
        return len(self.rules) - 1

    def kinds(self, refs):
        return "".join(sorted(("p" if t == "p" else {"line": "l", "spline": "s"}.get(self.items[i][0], "c") for t, i in refs), key="plcs".index))

    def order(self, refs):
        return sorted(refs, key=lambda r: "plcs".index(self.kinds([r])))

    def allowed(self, refs):
        """The rules that fit a choice of points and lines."""
        return [k for k, v in RULES.items() if refs and self.kinds(refs) in v[1]]

    def remove(self, refs):
        """Delete points and items, whatever needs them, and their rules."""
        dead_p = {i for t, i in refs if t == "p" and i}
        dead_i = {i for t, i in refs if t == "i"} | {i for i, it in enumerate(self.items) if dead_p & self.ends(i)}
        kept = set().union(*[self.ends(i) for i in range(len(self.items)) if i not in dead_i]) if self.items else set()
        loose = set().union(*[self.ends(i) for i in dead_i]) if dead_i else set()
        dead_p |= {p for p in loose - kept if p}
        pm, im = {}, {}
        for i in range(len(self.points)):
            if i not in dead_p:
                pm[i] = len(pm)
        for i in range(len(self.items)):
            if i not in dead_i:
                im[i] = len(im)
        self.points = [p for i, p in enumerate(self.points) if i in pm]
        self.items = [[it[0], pm[it[1]], *([pm[x] for x in v] if isinstance(v, list) else pm[v] if it[0] != "circle" and isinstance(v, int) else v for v in it[2:4]), it[4]]
                      for i, it in enumerate(self.items) if i in im]
        self.rules = [[k, [[t, (pm if t == "p" else im)[i]] for t, i in r], v] for k, r, v in self.rules if all(i in (pm if t == "p" else im) for t, i in r)]

    def ends(self, i):
        """The points an item stands on."""
        k, a, b, c, _ = self.items[i]
        return {a, b} if k == "line" else {a} if k == "circle" else set(c) if k == "spline" else {a, b, c}

    # ------------------------------------------------------------ solving
    def solve(self, known=None):
        """Move the points until every rule holds. Returns dict(free, wrong: [rule numbers that conflict], extra: [that repeat others])."""
        import planegcs as G
        s = G.Sketch()
        pts = [s.add_fixed_point(0.0, 0.0)] + [s.add_point(*p) for p in self.points[1:]]
        its, rad = [], {}
        for i, (k, a, b, c, _) in enumerate(self.items):
            if k == "line":
                its.append(s.add_line(pts[a], pts[b]))
            elif k == "circle":
                rad[i] = s.add_param(c)
                its.append(s.add_circle(pts[a], rad[i]))
            elif k == "spline":                                                # only its points are held; the curve follows them
                its.append(None)
            else:
                o, p, q = [np.array(self.points[j]) for j in (a, b, c)]
                t0, t1 = [np.arctan2(*(x - o)[::-1]) for x in (p, q)]
                t1 = t1 if t1 > t0 else t1 + 2 * np.pi
                its.append(s.add_arc_cse(pts[a], pts[b], pts[c], float(np.hypot(*(p - o))), float(t0), float(t1)))
        tags, problems = {}, []

        def keep(n, *t):
            for x in t:
                for y in (x if isinstance(x, tuple) else (x,)):
                    tags[int(y)] = n
        for n, (kind, refs, value) in enumerate(self.rules):
            r = [(pts if t == "p" else its)[i] for t, i in refs]
            which = self.kinds(refs)
            v = None
            if RULES[kind][2]:
                v = P.evaluate(value, known)
                v = v if kind == "angle" else v * 1000
                if kind in ("length", "radius", "across_all") and v <= 0:
                    raise ValueError(f"{RULES[kind][0]}: {value} is not more than zero")
            q = [self.points[i] for i in (self.items[refs[0][1]][1:3] if which == "l" else [i for t, i in refs if t == "p"])] if kind in ("across", "up") else None
            ends = [pts[i] for i in self.items[refs[0][1]][1:3]] if which == "l" else r
            keep(n, *{
                "together": lambda: [s.coincident(*r)],
                "level": lambda: [s.horizontal(r[0]) if which == "l" else s.horizontal_points(*r)],
                "upright": lambda: [s.vertical(r[0]) if which == "l" else s.vertical_points(*r)],
                "parallel": lambda: [s.parallel(*r)], "square": lambda: [s.perpendicular(*r)],
                "equal": lambda: [s.equal_length(*r) if which == "ll" else self._same(s, refs, r)],
                "touch": lambda: [self._touch(s, refs, r, pts)],
                "on": lambda: [s.point_on_line(*r) if which == "pl" else s.point_on_circle(*r) if self.items[refs[1][1]][0] == "circle" else s.point_on_arc(*r)],
                "middle": lambda: [s.symmetric_point(*[pts[i] for i in self.items[refs[1][1]][1:3]], r[0])],
                "fixed": lambda: [s.fix_point(r[0], *self.points[refs[0][1]])],
                "length": lambda: [s.set_p2l_distance(*r, v) if which == "pl" else s.set_p2p_distance(*ends, v)],
                "across": lambda: [self._apart(s, ends, 0, v if q[1][0] >= q[0][0] else -v)],
                "up": lambda: [self._apart(s, ends, 1, v if q[1][1] >= q[0][1] else -v)],
                "radius": lambda: [s.set_circle_radius(r[0], v) if self.items[refs[0][1]][0] == "circle" else s.set_arc_radius(r[0], v)],
                "across_all": lambda: [s.set_circle_radius(r[0], v / 2) if self.items[refs[0][1]][0] == "circle" else s.set_arc_radius(r[0], v / 2)],
                "centred": lambda: [s.coincident(*[pts[self.items[i][1]] for _, i in refs])],
                "mirror": lambda: [s.symmetric_line(*r)],
                "angle": lambda: [s.set_l2l_angle(*r, np.radians(self._angle(refs, v)))],
            }[kind]())
        st = s.solve()
        d = s.diagnose()
        wrong = sorted({tags[int(t)] for t in d.conflicting if int(t) in tags})
        extra = sorted({tags[int(t)] for t in list(d.redundant) + list(d.partially_redundant) if int(t) in tags} - set(wrong))
        good = st in (G.SolveStatus.Success, G.SolveStatus.Converged)
        if good and not wrong:
            for i, p in enumerate(pts):
                self.points[i] = [float(x) for x in _xy(s.get_point(p))]
            self.points[0] = [0.0, 0.0]
            for i in rad:
                self.items[i][3] = float(abs(s.get_param(rad[i])))
        elif not wrong:
            problems.append("The dimensions cannot all be met from this drawing: check the last one entered")
        return dict(free=int(d.dof), wrong=wrong, extra=extra, problems=problems, ok=good and not wrong)

    def _angle(self, refs, v):
        """The signed turn from the first line to the second nearest to the one drawn, for an angle of v degrees."""
        a, b = [np.subtract(self.points[self.items[i][2]], self.points[self.items[i][1]]) for _, i in refs]
        now = np.degrees(np.arctan2(a[0] * b[1] - a[1] * b[0], a @ b))
        return min((v, -v, 180 - v, v - 180), key=lambda x: abs((x - now + 180) % 360 - 180))

    def _same(self, s, refs, r):
        k = [self.items[i][0] for _, i in refs]
        return s.equal_radius_cc(*r) if k == ["circle"] * 2 else s.equal_radius_aa(*r) if k == ["arc"] * 2 else s.equal_radius_ca(*(r if k[0] == "circle" else r[::-1]))

    def _touch(self, s, refs, r, pts):
        k = [self.items[i][0] for _, i in refs]
        tips = [set(self.items[i][1:3] if t == "line" else self.items[i][2:4] if t == "arc" else ()) for (_, i), t in zip(refs, k)]
        if (joint := tips[0] & tips[1]) and "spline" not in k:
            # they meet end to end: at a joint the usual rule says nothing the joint does not say already, so hold the radius square to
            # the line, or both middles in line with the joint
            e, c = pts[joint.pop()], [pts[self.items[i][1]] for (_, i), t in zip(refs, k) if t == "arc"]
            return s.perpendicular(r[0], s.add_line(c[0], e)) if len(c) == 1 else s.point_on_line(c[1], s.add_line(c[0], e))
        if k[0] == "line":
            return s.tangent_line_circle(*r) if k[1] == "circle" else s.tangent_line_arc(*r)
        return s.tangent_circle_circle(*r) if k == ["circle"] * 2 else s.tangent_arc_arc(*r) if k == ["arc"] * 2 else s.tangent_circle_arc(*(r if k[0] == "circle" else r[::-1]))

    @staticmethod
    def _apart(s, ends, axis, v):
        a, b = [s.get_point_param_ids(p)[axis] for p in ends]
        return s.difference(a, b, s.add_fixed_param(v))

    # ------------------------------------------------------------ where it lies
    def frame(self, known=None):
        if self.on:
            o, u, v, n = [np.array(self.on[k], float) for k in "ouvn"]
            return o + n * P.evaluate(self.offset, known) * 1000, u, v, n
        u, v = [np.array(x, float) for x in PLANES[self.plane]]
        n = np.cross(u, v)
        return n * P.evaluate(self.offset, known) * 1000, u, v, n

    def to_space(self, q, known=None):
        """Sketch positions (n, 2) in space, mm."""
        o, u, v, _ = self.frame(known)
        q = np.atleast_2d(q)
        return o + q[:, :1] * u + q[:, 1:2] * v

    def curve(self, i, n=48):
        """Points along an item, for drawing (m, 2)."""
        k, a, b, c, _ = self.items[i]
        if k == "line":
            return np.array([self.points[a], self.points[b]])
        if k == "spline":
            from scipy.interpolate import CubicSpline
            q = np.array([self.points[j] for j in c])
            t = np.r_[0, np.cumsum(np.maximum(np.linalg.norm(np.diff(q, axis=0), axis=1), 1e-9))]
            return CubicSpline(t, q, bc_type="periodic" if a == b else "not-a-knot" if len(c) > 3 else "natural")(np.unique(np.r_[np.linspace(0, t[-1], n), t]))
        o = np.array(self.points[a])
        if k == "circle":
            t = np.linspace(0, 2 * np.pi, n + 1)
            return o + c * np.c_[np.cos(t), np.sin(t)]
        p, q = [np.array(self.points[j]) - o for j in (b, c)]
        t0, t1 = np.arctan2(p[1], p[0]), np.arctan2(q[1], q[0])
        t1 = t1 if t1 > t0 + 1e-12 else t1 + 2 * np.pi
        t = np.linspace(t0, t1, max(3, int(n * (t1 - t0) / (2 * np.pi)) + 2))
        return o + np.hypot(*p) * np.c_[np.cos(t), np.sin(t)]

    def rings(self):
        """Closed outlines: lists of (item, forwards). Raises when a line is left over or meets more than one other."""
        out, left = [], [i for i, it in enumerate(self.items) if not it[4]]
        out += [[(i, True)] for i in left if self.items[i][0] == "circle"]
        left = [i for i in left if self.items[i][0] != "circle"]

        def tips(i):
            it = self.items[i]
            return (it[1], it[2]) if it[0] in ("line", "spline") else (it[2], it[3])

        def same(a, b):
            return a == b or np.hypot(*np.subtract(self.points[a], self.points[b])) < 1e-6
        while left:
            i = left.pop(0)
            ring, (start, at) = [(i, True)], tips(i)
            while not same(at, start):
                nxt = [(j, same(tips(j)[0], at)) for j in left if same(tips(j)[0], at) or same(tips(j)[1], at)]
                if len(nxt) != 1:
                    raise ValueError("The outline is open: an end does not meet another line" if not nxt else "More than two lines meet at one point, so the outline is not clear")
                j, f = nxt[0]
                left.remove(j)
                ring.append((j, f))
                at = tips(j)[1] if f else tips(j)[0]
            out.append(ring)
        if not out:
            raise ValueError(f"{self.name} has no closed outline")
        return out

    def faces(self, known=None):
        """Flat faces of the closed outlines; an outline inside another is a hole."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
        from OCP.GC import GC_MakeArcOfCircle
        from OCP.gp import gp_Ax2, gp_Circ, gp_Dir
        from OCP.TopoDS import TopoDS
        _, _, _, n = self.frame(known)
        rings = self.rings()
        loops = [np.concatenate([self.curve(i)[:: 1 if f else -1][:-1] for i, f in r]) for r in rings]

        def wire(r):
            m = BRepBuilderAPI_MakeWire()
            for i, _ in r:
                k, a, b, c, _ = self.items[i]
                if k == "line":
                    e = BRepBuilderAPI_MakeEdge(*[cad._pnt(x) for x in self.to_space([self.points[a], self.points[b]], known)]).Edge()
                elif k == "circle":
                    e = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(cad._pnt(self.to_space(self.points[a], known)[0]), gp_Dir(*map(float, n))), c)).Edge()
                elif k == "spline":
                    e = cad.curve_edge(self.to_space(self.curve(i), known), a == b)
                else:
                    q = self.curve(i, 4)
                    e = BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(*[cad._pnt(x) for x in self.to_space([q[0], q[len(q) // 2], q[-1]], known)]).Value()).Edge()
                m.Add(e)
            if not m.IsDone():
                raise ValueError(f"The outline of {self.name} could not be joined up")
            return m.Wire()
        inside = [[j for j in range(len(loops)) if j != i and _holds(loops[j], loops[i][0])] for i in range(len(loops))]
        out = []
        for i, r in enumerate(rings):
            if len(inside[i]) % 2:
                continue
            mk = BRepBuilderAPI_MakeFace(wire(r), True)
            if not mk.IsDone():
                raise ValueError(f"The outline of {self.name} crosses itself")
            holes = [j for j in range(len(rings)) if len(inside[j]) == len(inside[i]) + 1 and i in inside[j]]
            for j in holes:
                mk.Add(wire(rings[j]))
            f = mk.Face()
            if holes:
                from OCP.ShapeFix import ShapeFix_Face
                x = ShapeFix_Face(f)
                x.FixOrientation()
                f = x.Face()
            out.append(TopoDS.Face(f))
        return out

    def wire(self, known=None):
        """Its lines joined end to end in space, as a path to sweep along. They must form one open or closed chain."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire
        left = [i for i, it in enumerate(self.items) if not it[4]]
        if not left:
            raise ValueError(f"{self.name} has no lines")
        m = BRepBuilderAPI_MakeWire()
        tips = {i: self.curve(i)[[0, -1]] for i in left}
        first = next((i for i in left if any(all(np.hypot(*(p - q)) > 1e-6 for j in left if j != i for q in tips[j]) for p in tips[i])), left[0])
        order, at = [first], None
        left.remove(first)
        ends = list(tips[first])
        at = ends[1] if all(np.hypot(*(ends[0] - q)) > 1e-6 for j in left for q in tips[j]) else ends[0]
        while left:
            j = next((j for j in left if min(np.hypot(*(at - q)) for q in tips[j]) < 1e-6), None)
            if j is None:
                raise ValueError(f"The path in {self.name} is broken: its lines must join end to end")
            at = tips[j][1] if np.hypot(*(at - tips[j][0])) < 1e-6 else tips[j][0]
            order.append(j)
            left.remove(j)
        for i in order:
            q = self.to_space(self.curve(i), known)
            m.Add(cad.straight(q[0], q[-1]) if self.items[i][0] == "line" else cad.curve_edge(q, False))
        if not m.IsDone():
            raise ValueError(f"The path in {self.name} could not be joined up")
        return m.Wire()

    def to_dict(self):
        return deepcopy(self.__dict__)

    @staticmethod
    def from_dict(d):
        return Sketch(**deepcopy(d))


def _xy(p):
    return (p.x, p.y) if hasattr(p, "x") else tuple(p)


def _holds(loop, p):
    x, y = loop[:, 0], loop[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cross = (y > p[1]) != (y1 > p[1])
    with np.errstate(divide="ignore", invalid="ignore"):
        at = x + (p[1] - y) / (y1 - y) * (x1 - x)
    return bool((cross & (p[0] < at)).sum() % 2)


# ------------------------------------------------------------ features

OPS = {"add": "Join", "cut": "Cut away", "common": "Keep what both share"}
FEATURES = {
    "extrude": ("Extrude a sketch", dict(sketch=0, end="distance", distance="10 mm", both=False, op="add")),
    "hole": ("Holes at a sketch's points", dict(sketch=0, diameter="6 mm", end="through", distance="10 mm")),
    "revolve": ("Turn a sketch round an axis", dict(sketch=0, axis="Across", angle="360", op="add")),
    "tube": ("Round tube along a sketch", dict(sketch=0, radius="5 mm", wall="0", op="add")),
    "sweep": ("Sweep a sketch along another", dict(sketch=0, path=0, op="add")),
    "loft": ("Blend between two sketches", dict(sketch=0, other=0, op="add")),
    "box": ("Box", dict(length="100 mm", width="50 mm", height="10 mm", x="0", y="0", z="0", op="add")),
    "cylinder": ("Cylinder", dict(radius="10 mm", height="100 mm", x="0", y="0", z="0", op="add")),
    "round": ("Round edges", dict(radius="1 mm", edges=[])),
    "chamfer": ("Bevel edges", dict(radius="1 mm", edges=[])),
    "shell": ("Hollow it out", dict(wall="2 mm", faces=[])),
    "mirror": ("Mirror and join", dict(plane="Side")),
    "row": ("Copies in a row", dict(dx="50 mm", dy="0", dz="0", count="3")),
    "ring": ("Copies in a circle", dict(count="4")),
    "combine": ("Combine with another part", dict(tool=0, op="add", keep=False)),
    "solid": ("Imported part", dict(data="", name="", op="add")),
}
CHANGE = ("round", "chamfer", "shell", "mirror", "row", "ring", "combine", "hole")      # steps that need a solid to work on
ENDINGS = {"distance": "This far", "through": "Through everything"}


def new_part(name="Part 1"):
    """What a part is made of, what covers it, and how it is held: for the picture, its weight and its strength."""
    return dict(name=name, material="", coating="", coat="0.1 mm", held="low", carries=False, on=True)


@dataclass
class Body:
    """Sketches and the features that use them, in order: each feature is dict(kind, on, name, part, ...), and works on the solid of
    its own part. parts: what each is made of."""
    sketches: list = field(default_factory=list)
    features: list = field(default_factory=list)
    parts: list = field(default_factory=lambda: [new_part()])

    def add(self, kind, **kw):
        self.features.append({"kind": kind, "on": True, "name": FEATURES[kind][0], "part": 0, **deepcopy(FEATURES[kind][1]), **kw})
        return self.features[-1]

    def build(self, known=None):
        """(everything as one shape in mm or None, [(feature number, what went wrong)])."""
        S, bad = self.solids(known)
        S = [x["shape"] for x in S]
        return (None if not S else S[0] if len(S) == 1 else cad.together(S)), bad

    def solids(self, known=None, stop_at=None):
        """([dict(part number, its entry in parts, shape)], problems). A feature that fails is skipped and named. stop_at: only the
        steps before this one."""
        shape, bad = {}, []
        for k, s in enumerate(self.sketches):
            r = s.solve(known)
            if not r["ok"]:
                bad.append((-1 - k, f"{s.name}: " + (r["problems"] or ["dimensions or rules contradict each other"])[0]))
        for i, f in enumerate(self.features[:stop_at]):
            if f["on"]:
                k = min(f.get("part", 0), len(self.parts) - 1)
                try:
                    if f["kind"] == "combine":
                        self._combine(shape, k, f)
                    else:
                        shape[k] = self._step(shape.get(k), f, known)
                except (ValueError, RuntimeError, IndexError) as e:
                    bad.append((i, f"{f['name']}: {e}"))
            self._follow(i, shape, bad)
        return [dict(self.parts[k], part=k, shape=x) for k, x in sorted(shape.items()) if x is not None and self.parts[k].get("on", True)], bad

    def _combine(self, shape, k, f):
        t = f["tool"]
        if t == k:
            raise ValueError("choose another part to combine with")
        if shape.get(k) is None or shape.get(t) is None:
            raise ValueError("both parts must have a solid before this step")
        a, b = shape[k], shape[t]
        shape[k] = cad.fuse([a, b]) if f["op"] == "add" else cad.cut(a, [b]) if f["op"] == "cut" else cad.common(a, b)
        if not len(cad.faces(shape[k])):
            raise ValueError("nothing would be left")
        if not f["keep"]:
            shape[t] = None

    def _follow(self, i, shape, bad):
        """Move the sketches that lie on a face made by step i to where that face is now."""
        for s in self.sketches:
            q = s.on
            if not q or q["step"] != i:
                continue
            x = shape.get(q["part"])
            fs = cad.faces(x) if x is not None else []
            p = cad.plane(fs[q["face"]]) if q["face"] < len(fs) else None
            if p is None or p[1] @ np.array(q["n"]) < .999:
                # the face has another number now: take the one that faces the same way and lies nearest
                c = [(abs(float((o - q["o"]) @ n)), o) for o, n in (z for z in map(cad.plane, fs) if z is not None) if n @ np.array(q["n"]) > .999]
                if not c:
                    bad.append((i, f"{s.name}: the face it was drawn on is gone"))
                    continue
                o = min(c, key=lambda z: z[0])[1]
            else:
                o = p[0]
            n = np.array(q["n"], float)
            q["o"] = (np.array(q["o"], float) + n * float((o - q["o"]) @ n)).tolist()

    def sketch_on(self, part, face, step, shape, name=None):
        """A new sketch on a flat face of a part's solid."""
        f = cad.faces(shape)[face]
        p = cad.plane(f)
        if p is None:
            raise ValueError("Choose a flat face: a sketch cannot lie on a curved one")
        n = p[1] / np.linalg.norm(p[1])
        u = np.cross([0, 0, 1.0], n) if abs(n[2]) < .9 else np.array([1.0, 0, 0])
        u = u - n * (u @ n)
        u /= np.linalg.norm(u)
        s = Sketch(name or f"Sketch {len(self.sketches) + 1}", on=dict(part=part, step=step, face=face, o=(n * float(p[0] @ n)).tolist(), n=n.tolist(), u=u.tolist(), v=np.cross(n, u).tolist()))
        self.sketches.append(s)
        return s

    def _step(self, shape, f, known):
        def mm(k):
            return P.evaluate(f[k], known) * 1000

        def num(k):
            return P.evaluate(f[k], known)
        kind = f["kind"]
        if kind in CHANGE and shape is None:
            raise ValueError("there is no solid yet")
        if "sketch" in f:
            s = self.sketches[f["sketch"]]
            _, u, v, n = s.frame(known)

        def length():
            """The distance to go, or far past everything; both ways when it goes through."""
            if f.get("end") == "through":
                if shape is None:
                    raise ValueError("there is no solid to go through")
                return 4 * float(np.linalg.norm(cad.extent(shape))) + 4 * float(np.abs(cad.low_corner(shape)).max()) + 10, True
            d = mm("distance")
            if abs(d) < 1e-6:
                raise ValueError("the distance is zero")
            return d, f.get("both", False)
        if kind == "extrude":
            d, both = length()
            new = [cad.prism(x, n * d) for x in s.faces(known)]
            if both:
                new = [cad.moved(x, shift=tuple(-n * d / 2)) for x in new]
        elif kind == "hole":
            from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
            from OCP.gp import gp_Ax2, gp_Dir
            r, (d, both) = mm("diameter") / 2, length()
            used = set().union(*[s.ends(i) for i in range(len(s.items))]) if s.items else set()
            at = [i for i in range(1, len(s.points)) if i not in used] + [it[1] for it in s.items if it[0] == "circle"]
            if not at:
                raise ValueError(f"{s.name} has no loose points: put one where each hole should go")
            if r <= 0:
                raise ValueError("the diameter must be more than zero")
            w = [x + (n * abs(d) / 2 if both else 0) for x in s.to_space([s.points[i] for i in at], known)]
            return cad.cut(shape, [BRepPrimAPI_MakeCylinder(gp_Ax2(cad._pnt(x), gp_Dir(*map(float, -n))), r, abs(d)).Shape() for x in w])
        elif kind == "revolve":
            new = [_revolve(x, s.to_space([0, 0], known)[0], u if f["axis"] == "Across" else v, num("angle")) for x in s.faces(known)]
        elif kind == "tube":
            new = tubes(s, mm("radius"), mm("wall"), known)
        elif kind == "sweep":
            if f["path"] == f["sketch"]:
                raise ValueError("choose another sketch for the path")
            new = [cad.sweep(x, self.sketches[f["path"]].wire(known)) for x in s.faces(known)]
        elif kind == "loft":
            if f["other"] == f["sketch"]:
                raise ValueError("choose two different sketches")
            a, b = s.faces(known), self.sketches[f["other"]].faces(known)
            if len(a) != 1 or len(b) != 1:
                raise ValueError("each sketch must hold one outline")
            new = [cad.blend(a[0], b[0])]
        elif kind == "box":
            q = np.array([mm(k) for k in ("length", "width", "height")])
            if (q <= 0).any():
                raise ValueError("every side must be more than zero")
            new = [cad.moved(cad.basic("Box", dict(length=q[0], width=q[1], height=q[2])), shift=(mm("x"), mm("y"), mm("z")))]
        elif kind == "cylinder":
            r, h = mm("radius"), mm("height")
            if r <= 0 or h <= 0:
                raise ValueError("its sizes must be more than zero")
            new = [cad.moved(cad.basic("Cylinder", dict(radius=r, height=h)), shift=(mm("x"), mm("y"), mm("z")))]
        elif kind == "solid":
            new = [cad.from_bytes(base64.b64decode(f["data"]))]
        elif kind in ("round", "chamfer"):
            return cad.ease(shape, np.array(f.get("edges") or [], float).reshape(-1, 3), mm("radius"), kind == "round")
        elif kind == "shell":
            return cad.hollow(shape, np.array(f.get("faces") or [], float).reshape(-1, 3), mm("wall"))
        elif kind == "mirror":
            n = np.cross(*[np.array(x, float) for x in PLANES[f["plane"]]])
            return cad.fuse([shape, cad.mirrored(shape, (0, 0, 0), n)])
        else:
            c = int(round(num("count")))
            if not 1 <= c <= 200:
                raise ValueError("the number of copies must lie between 1 and 200")
            if c == 1:
                return shape
            if kind == "row":
                return cad.fuse([cad.moved(shape, shift=tuple(j * mm(k) for k in ("dx", "dy", "dz"))) for j in range(c)])
            t = np.arange(c) * 2 * np.pi / c
            return cad.fuse([cad.turned(shape, np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])) for a in t])
        if f["op"] == "add":
            return cad.fuse(([shape] if shape is not None else []) + new) if shape is not None or len(new) > 1 else new[0]
        if shape is None:
            raise ValueError("there is no solid yet to cut")
        out = cad.cut(shape, new) if f["op"] == "cut" else cad.common(shape, cad.fuse(new) if len(new) > 1 else new[0])
        if not len(cad.faces(out)):
            raise ValueError("nothing would be left of the solid")
        return out

    def to_dict(self):
        return dict(sketches=[s.to_dict() for s in self.sketches], features=deepcopy(self.features), parts=deepcopy(self.parts))

    @staticmethod
    def from_dict(d):
        F = [{**deepcopy(FEATURES[f["kind"]][1]), "part": 0, **deepcopy(f)} for f in d.get("features", [])]
        return Body([Sketch.from_dict(s) for s in d.get("sketches", [])], F, [{**new_part(), **p} for p in d.get("parts", [])] or [new_part()])


def _revolve(face, at, way, degrees):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir
    ax = gp_Ax1(cad._pnt(at), gp_Dir(*map(float, way)))
    if not 0 < abs(degrees) <= 360:
        raise ValueError("the angle must lie between 0 and 360 degrees")
    m = BRepPrimAPI_MakeRevol(face, ax) if abs(degrees) == 360 else BRepPrimAPI_MakeRevol(face, ax, float(np.radians(degrees)))
    return cad._done(m, "the sketch crosses the axis it is turned round")


def paths(s, known=None, bend=12):
    """Straight pieces of a sketch's lines in space, mm: [(start, end, item)]. Arcs and circles become `bend` pieces a turn at least."""
    out = []
    for i, it in enumerate(s.items):
        if it[4]:
            continue
        q = s.to_space(s.curve(i, max(bend, 24)), known)
        out += [(q[j], q[j + 1], i) for j in range(len(q) - 1)]
    if not out:
        raise ValueError(f"{s.name} has no lines")
    return out


def tubes(s, r, wall, known=None):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir
    if r <= 0:
        raise ValueError("the radius must be more than zero")

    def rod(q):
        return [BRepPrimAPI_MakeCylinder(gp_Ax2(cad._pnt(a), gp_Dir(*map(float, b - a))), float(q), float(np.linalg.norm(b - a))).Shape() for a, b, _ in paths(s, known)]
    out = rod(r)
    if 0 < wall < r:
        out = [cad.cut(a, [b]) for a, b in zip(out, rod(r - wall))]
    return out


def to_wires(s, design, radius, material="Copper", known=None):
    """Add a sketch's lines to a design as wires for the solver, each split where another ends on it. Positions are written in
    metres. Returns the numbers of the new wires."""
    segs = [(a / 1000, b / 1000, i) for a, b, i in paths(s, known, 24)]
    tips = [p for a, b, _ in segs for p in (a, b)]
    out = []
    for a, b, i in segs:
        L = np.linalg.norm(b - a)
        u = (b - a) / L
        cuts = {0.0, float(L)}
        for p in tips:
            t = float((p - a) @ u)
            if 1e-6 < t < L - 1e-6 and np.linalg.norm(a + u * t - p) < 1e-6:
                cuts.add(round(t, 9))
        c = sorted(cuts)
        for t0, t1 in zip(c, c[1:]):
            p, q = a + u * t0, a + u * t1
            design.rows.append([f"{s.name} {i + 1}", *(f"{round(float(x), 9) + 0.0:.9g}" for x in (*p, *q)), str(radius), material])
            out.append(len(design.rows) - 1)
    return out


def mesh(shape):
    """(V in metres, F, edge lines) of a shape."""
    size = float(np.linalg.norm(cad.extent(shape)))
    q = cad.pieces(shape, max(size * 2e-4, 1e-4), .35)
    return q.V / 1000, q.F, q.wire[:, :2].astype(int)


def imported(path):
    """A solid from a STEP, IGES or BREP file as a feature's data."""
    return base64.b64encode(cad.to_bytes(cad.read(path))).decode()


def save_stl(shape, path):
    """Triangles in millimetres, as a binary STL."""
    V, F, _ = mesh(shape)
    V = V * 1000
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]
    d = np.zeros(len(F), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    d["n"], d["v"] = n, V[F]
    with open(path, "wb") as f:
        f.write(b"Antenna Test Lab, millimetres".ljust(80, b" ") + np.uint32(len(F)).tobytes() + d.tobytes())
