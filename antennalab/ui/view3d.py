"""A small 3D view on top of VTK. Objects are set by name and replaced by setting them again."""
from __future__ import annotations

import numpy as np
import vtkmodules.qt

vtkmodules.qt.PyQtImpl = "PySide6"
import vtkmodules.vtkRenderingFreeType  # noqa: E402,F401  (registers text rendering)
import vtkmodules.vtkRenderingOpenGL2  # noqa: E402,F401  (registers the OpenGL backend)
from PySide6.QtCore import QPointF, Qt, Signal  # noqa: E402
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor  # noqa: E402
from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray  # noqa: E402
from vtkmodules.vtkCommonCore import vtkPoints  # noqa: E402
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkImageData, vtkPolyData  # noqa: E402
from vtkmodules.vtkCommonMath import vtkMatrix4x4  # noqa: E402
from vtkmodules.vtkRenderingCore import (vtkActor, vtkActor2D, vtkBillboardTextActor3D, vtkCoordinate, vtkPointGaussianMapper, vtkPolyDataMapper,  # noqa: E402
                                         vtkPolyDataMapper2D, vtkRenderer, vtkTextActor, vtkTexture)

from . import theme  # noqa: E402

MOUSE = dict(turn="right", flip_wheel=False, turn_speed=1.0, zoom_speed=1.0)


def _cells(a):
    a = np.asarray(a, np.int64)
    c = vtkCellArray()
    k = np.empty((len(a), a.shape[1] + 1), np.int64)
    k[:, 0], k[:, 1:] = a.shape[1], a
    c.ImportLegacyFormat(numpy_to_vtkIdTypeArray(k.ravel(), deep=True))
    return c


def _poly(V):
    p, d = vtkPoints(), vtkPolyData()
    p.SetData(numpy_to_vtk(np.ascontiguousarray(V, float), deep=True))
    d.SetPoints(p)
    return d


class View3D(QVTKRenderWindowInteractor):
    """Right drag turns, middle drag moves, wheel up zooms in. A left click chooses, and a right click without a drag asks for a menu.

    left_drag() says what a left drag does: "turn" the view, draw a "box" that stays and can be changed until Enter or Esc, or draw a free "line".
    grab_mouse, if set, is called with (event name, position, buttons, modifiers) and may return True to take over the mouse, for placing,
    dragging and brushing.
    """
    moved = Signal()                     # camera changed
    clicked = Signal(QPointF, object)    # a left click that was not a drag
    asked = Signal(QPointF)              # a right click that was not a drag
    hovered = Signal(QPointF)
    lined = Signal(object)               # corners of a free line on the widget (n, 2)
    started = Signal(object)             # a new box begins, with the modifiers held
    boxed = Signal(object, bool)         # outline in the box (n, 2), and whether the mouse let go
    confirmed = Signal()                 # Enter, while there is a box

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ren = vtkRenderer()
        self.win = self.GetRenderWindow()
        self.win.SetMultiSamples(4)
        self.win.AddRenderer(self.ren)
        self.actors, self.corner = {}, {}
        self.grab_mouse = None
        self.min_dist, self.max_dist = 1e-4, 1e7
        self._last = self._press = None
        self._taken = self._drag = False
        self._does, self._mods = None, Qt.KeyboardModifier.NoModifier
        self.left_drag, self._loop = (lambda: "turn"), None
        self.shape, self.box, self._grip = "Rectangle", None, None
        self.setMouseTracking(True)
        self.setMinimumSize(120, 120)
        self.camera = self.ren.GetActiveCamera()
        self.camera.SetViewUp(0, 0, 1)
        self.restyle()

    def restyle(self):
        self.ren.SetBackground(*theme.rgb("sky"))
        self.ren.SetBackground2(*theme.rgb("sky_top"))
        self.ren.GradientBackgroundOn()

    # ------------------------------------------------------------ drawing
    def remove(self, *prefixes):
        for k in [k for k in self.actors if k.startswith(tuple(prefixes))]:
            self.ren.RemoveViewProp(self.actors.pop(k))

    def _put(self, name, actor):
        old = self.actors.pop(name, None)
        if old is not None:
            self.ren.RemoveViewProp(old)
        self.actors[name] = actor
        self.ren.AddViewProp(actor)
        return actor

    def mesh(self, name, V, F, color="mesh", rgb=None, opacity=1.0, uv=None, image=None, smooth=False, light=True, over=False):
        """over: lies on another mesh, and shows in front of it. rgb: (n, 3) uint8, per node or per face. uv and image show a repeating texture."""
        d = _poly(V)
        d.SetPolys(_cells(F))
        if rgb is not None:
            a = numpy_to_vtk(np.ascontiguousarray(rgb, np.uint8), deep=True)
            (d.GetPointData() if len(rgb) == len(V) and len(V) != len(F) else d.GetCellData()).SetScalars(a)
        if smooth and light:                           # rounded shading needs a direction for every point
            V, F = np.asarray(V, float), np.asarray(F, int)
            n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
            n = np.stack([np.bincount(F.ravel(), np.repeat(n[:, i], 3), len(V)) for i in range(3)], 1)
            n /= np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]
            d.GetPointData().SetNormals(numpy_to_vtk(n.astype(np.float32), deep=True))
        m = vtkPolyDataMapper()
        act = vtkActor()
        if uv is not None:
            d.GetPointData().SetTCoords(numpy_to_vtk(np.ascontiguousarray(uv, np.float32), deep=True))
            im = np.ascontiguousarray(image, np.uint8)
            g = vtkImageData()
            g.SetDimensions(im.shape[1], im.shape[0], 1)
            g.GetPointData().SetScalars(numpy_to_vtk(im.reshape(-1, 3), deep=True))
            t = vtkTexture()
            t.SetInputData(g)
            t.RepeatOn()
            t.InterpolateOn()
            t.MipmapOn()
            act.SetTexture(t)
        m.SetInputData(d)
        if over:
            m.SetResolveCoincidentTopologyToPolygonOffset()
            m.SetRelativeCoincidentTopologyPolygonOffsetParameters(-1, -2)
        act.SetMapper(m)
        p = act.GetProperty()
        p.SetColor(*theme.rgb(color))
        p.SetOpacity(opacity)
        p.SetAmbient(.35 if light else 1)
        p.SetDiffuse(.75 if light else 0)
        p.SetInterpolationToGouraud() if smooth else p.SetInterpolationToFlat()
        return self._put(name, act)

    def lines(self, name, V, segs, color="grid", width=1.0, opacity=1.0, front=False, rgb=None):
        """front: True draws over everything, "near" only over the surface the lines lie on. rgb: (segments, 3) uint8, a colour for each."""
        d = _poly(V)
        d.SetLines(_cells(segs))
        if rgb is not None:
            d.GetCellData().SetScalars(numpy_to_vtk(np.ascontiguousarray(rgb, np.uint8), deep=True))
        m = vtkPolyDataMapper()
        m.SetInputData(d)
        m.SetResolveCoincidentTopologyToPolygonOffset()
        if front:
            m.SetRelativeCoincidentTopologyLineOffsetParameters(*((-1, -4) if front == "near" else (0, -66000)))
        a = vtkActor()
        a.SetMapper(m)
        p = a.GetProperty()
        p.SetColor(*theme.rgb(color))
        p.SetLineWidth(width)
        p.SetOpacity(opacity)
        p.LightingOff()
        return self._put(name, a)

    def cloud(self, name, V, size, opacity, color="text"):
        """Soft round puffs at points, which run together into mist where they lie close. size: from the middle of a puff to
        where it has faded to 60%, in metres, one for all or one each; opacity at the middle (0 to 1), likewise."""
        V = np.asarray(V, float).reshape(-1, 3)
        d = _poly(V)
        d.SetVerts(_cells(np.arange(len(V))[:, None]))
        c = np.empty((len(V), 4), np.uint8)
        c[:, :3] = np.round(255 * np.asarray(theme.rgb(color)))
        c[:, 3] = np.round(255 * np.clip(np.broadcast_to(opacity, len(V)), 0, 1))
        d.GetPointData().SetScalars(numpy_to_vtk(c, deep=True))
        s = numpy_to_vtk(np.ascontiguousarray(np.broadcast_to(size, len(V)), np.float32), deep=True)
        s.SetName("size")
        d.GetPointData().AddArray(s)
        m = vtkPointGaussianMapper()
        m.SetInputData(d)
        m.SetScaleArray("size")
        m.SetScaleFactor(1.0)
        m.EmissiveOff()                                          # mist, not light: emissive puffs vanish on a pale sky
        a = vtkActor()
        a.SetMapper(m)
        a.ForceTranslucentOn()
        a.GetProperty().LightingOff()
        return self._put(name, a)

    def points(self, name, V, color="accent", size=8.0, round_=False):
        """Points drawn as squares of `size` pixels. round_ asks VTK to shade them as spheres; on some drivers (the RX 7900 XTX
        here, 2026-12-14) that draws nothing at all, which hid the chamber map and the scan ring, so it is off unless asked."""
        d = _poly(V)
        d.SetVerts(_cells(np.arange(len(V))[:, None]))
        m = vtkPolyDataMapper()
        m.SetInputData(d)
        m.SetResolveCoincidentTopologyToPolygonOffset()
        m.SetRelativeCoincidentTopologyPointOffsetParameter(-66000)
        a = vtkActor()
        a.SetMapper(m)
        p = a.GetProperty()
        p.SetColor(*theme.rgb(color))
        p.SetPointSize(size)
        p.SetRenderPointsAsSpheres(round_)
        p.LightingOff()
        return self._put(name, a)

    def px(self, size):
        """A text size in VTK's real pixels, from one in the window's own (which Qt scales with the screen's DPI), so the
        view's words grow with the rest of the window on a high-DPI monitor and change as it moves between monitors."""
        try:
            k = float(self.devicePixelRatioF())
        except RuntimeError:
            k = 1.0
        return max(1, int(round(size * k)))

    def label(self, name, pos, text, color="text", size=13):
        a = self.actors.get(name)
        if a is None:
            a = vtkBillboardTextActor3D()
            a.SetDisplayOffset(10, 10)
            self._put(name, a)
        a.SetInput(text)
        a.SetPosition(*map(float, pos))
        t = a.GetTextProperty()
        t.SetColor(*theme.rgb(color))
        t.SetFontSize(self.px(size))
        t.SetBold(True)
        return a

    def corner_text(self, where, text, color="muted", size=12):
        """where: tl, tr, bl or br."""
        a = self.corner.get(where)
        if a is None:
            a = self.corner[where] = vtkTextActor()
            a.GetPositionCoordinate().SetCoordinateSystemToNormalizedViewport()
            x, y = (.01 if where[1] == "l" else .99), (.98 if where[0] == "t" else .015)
            a.SetPosition(x, y)
            t = a.GetTextProperty()
            t.SetJustificationToLeft() if where[1] == "l" else t.SetJustificationToRight()
            t.SetVerticalJustificationToTop() if where[0] == "t" else t.SetVerticalJustificationToBottom()
            self.ren.AddViewProp(a)
        a.SetInput(text or " ")
        a.GetTextProperty().SetColor(*theme.rgb(color))
        a.GetTextProperty().SetFontSize(self.px(size))

    def place(self, name, R=None, pos=(0, 0, 0), scale=1.0):
        a = self.actors.get(name)
        if a is None:
            return
        M, T = vtkMatrix4x4(), np.eye(4)
        T[:3, :3] = (np.eye(3) if R is None else np.asarray(R)) * scale
        T[:3, 3] = pos
        M.DeepCopy(T.ravel())
        a.SetUserMatrix(M)

    # ------------------------------------------------------------ camera
    def set_heights(self, k):
        """Draw every height k times taller (the camera's model transform). The scene's own coordinates do not change:
        eye, focus, look and ray work in them; the camera works in the stretched space."""
        k = float(k)
        if k == getattr(self, "zk", 1.0):
            return
        f, e = self.focus(), self.eye()
        self.zk = k
        m = vtkMatrix4x4()
        m.SetElement(2, 2, k)
        self.camera.SetModelTransformMatrix(m)
        self.camera.SetFocalPoint(*map(float, self._s(f)))
        self.camera.SetPosition(*map(float, self._s(e)))
        self.redraw()

    def _s(self, P):
        """From the scene's coordinates to the stretched space the camera sees."""
        return np.asarray(P, float) * [1, 1, getattr(self, "zk", 1.0)]

    def _u(self, P):
        return np.asarray(P, float) / [1, 1, getattr(self, "zk", 1.0)]

    def eye(self):
        return self._u(self.camera.GetPosition())

    def focus(self):
        return self._u(self.camera.GetFocalPoint())

    def distance(self):
        return float(np.linalg.norm(np.array(self.camera.GetPosition()) - self.camera.GetFocalPoint()))

    def look(self, focus, dist, az=-50.0, el=30.0, draw=True):
        """draw=False: the caller draws the frame, and no one is told that the view moved."""
        a, e = np.radians([az, el])
        d = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
        focus = self._s(focus)
        self.camera.SetFocalPoint(*map(float, focus))
        self.camera.SetPosition(*map(float, np.asarray(focus) + d * dist))
        self.camera.SetViewUp(0, 0, 1)
        if self.camera.GetParallelProjection():
            self.camera.SetParallelScale(dist * .27)
        if not draw:
            return
        self.redraw()
        self.moved.emit()

    def look_at(self, focus, dist):
        """Same direction of view, new centre and distance."""
        d = np.array(self.camera.GetPosition()) - self.camera.GetFocalPoint()
        n = np.linalg.norm(d)
        d = d / n if n > 0 else np.array([.6, -.6, .5])
        self.look(focus, dist, np.degrees(np.arctan2(d[1], d[0])), np.degrees(np.arcsin(np.clip(d[2], -1, 1))))

    def camera_state(self):
        return [*self.camera.GetPosition(), *self.camera.GetFocalPoint()]

    def set_camera(self, s):
        self.camera.SetPosition(*s[:3])
        self.camera.SetFocalPoint(*s[3:6])
        self.camera.SetViewUp(0, 0, 1)
        self.moved.emit()

    def redraw(self):
        if not self.isVisible():
            return
        d = self.distance()
        self.ren.ResetCameraClippingRange()
        far = max(self.camera.GetClippingRange()[1], d * 3)
        self.camera.SetClippingRange(max(d * .01, far * 1e-6), far)
        self.win.Render()

    def showEvent(self, e):
        super().showEvent(e)
        self.redraw()

    # ------------------------------------------------------------ between screen and scene
    def ray(self, p):
        """(origin, unit direction) through a widget position, in the scene's coordinates. The exact inverse of project."""
        o, d = self._ray(p)
        d = self._u(d)
        return self._u(o), d / np.linalg.norm(d)

    def _ray(self, p):
        """The same ray in the stretched space the camera sees."""
        w, h = max(self.width(), 1), max(self.height(), 1)
        x, y = (2 * p.x() / w - 1) * w / h, 1 - 2 * p.y() / h
        f = np.array(self.camera.GetFocalPoint()) - self.camera.GetPosition()
        f /= np.linalg.norm(f)
        r = np.cross(f, self.camera.GetViewUp())
        r /= np.linalg.norm(r)
        u = np.cross(r, f)
        if self.camera.GetParallelProjection():
            k = self.camera.GetParallelScale()
            return np.array(self.camera.GetPosition()) + k * (x * r + y * u), f
        k = np.tan(np.radians(self.camera.GetViewAngle() / 2))
        d = f + k * (x * r + y * u)
        return np.array(self.camera.GetPosition()), d / np.linalg.norm(d)

    def project(self, P):
        """Widget positions (n, 2) and a mask of points in front of the camera."""
        P = np.atleast_2d(np.asarray(P, float))
        w, h = max(self.width(), 1), max(self.height(), 1)
        M = self.camera.GetCompositeProjectionTransformMatrix(w / h, -1, 1)
        A = np.array([[M.GetElement(i, j) for j in range(4)] for i in range(4)])
        q = np.c_[P, np.ones(len(P))] @ A.T
        ok = q[:, 3] > 0
        n = q[:, :2] / np.where(ok, q[:, 3], 1)[:, None]
        return np.stack([(n[:, 0] + 1) / 2 * w, (1 - n[:, 1]) / 2 * h], 1), ok

    def plane_move(self, p0, p1, at):
        """Movement in the scene, parallel to the screen through a point, between two mouse positions."""
        n = np.array(self.camera.GetFocalPoint()) - self.camera.GetPosition()
        n /= np.linalg.norm(n)
        at = self._s(at)

        def hit(p):
            o, d = self._ray(p)
            return o + d * (((at - o) @ n) / (d @ n))
        return self._u(hit(p1) - hit(p0))

    # ------------------------------------------------------------ the box round a selection
    HANDLES = ((0, 0), (.5, 0), (1, 0), (1, .5), (1, 1), (.5, 1), (0, 1), (0, .5))

    def outline(self):
        """The outline in the box, on the widget (n, 2)."""
        a, b = np.array(self.box["at"][:2]), np.array(self.box["at"][2:])
        return a + np.array(self.box["loop"]) * (b - a)

    def grip_at(self, p):
        """What a point on the widget holds: the number of a handle, "in" for the inside of the box, or None."""
        if self.box is None:
            return None
        x0, y0, x1, y1 = self.box["at"]
        d = [max(abs(p.x() - x0 - u * (x1 - x0)), abs(p.y() - y0 - w * (y1 - y0))) for u, w in self.HANDLES]
        if min(d) <= 9:
            return int(np.argmin(d))
        return "in" if x0 < p.x() < x1 and y0 < p.y() < y1 else None

    def drop_box(self):
        if self.box is not None:
            self.box = self._grip = None
            self.unsetCursor()
            self._show_outline()

    def _begin_box(self, p):
        loop = [(0, 0), (1, 0), (1, 1), (0, 1)]
        if self.shape == "Oval":
            t = np.linspace(0, 2 * np.pi, 72, endpoint=False)
            loop = np.c_[.5 + .5 * np.cos(t), .5 + .5 * np.sin(t)]
        self.box = dict(at=[p.x(), p.y()] * 2, loop=loop, free=[(p.x(), p.y())] if self.shape == "Lasso" else None)
        self._grip = "new"

    def _pull_box(self, p, dx, dy):
        b, g = self.box, self._grip
        if g == "new" and b["free"] is not None:
            b["free"].append((p.x(), p.y()))
            q = np.array(b["free"], float)
            lo, hi = q.min(0), np.maximum(q.max(0), q.min(0) + 1)
            b.update(at=[*lo, *hi], loop=(q - lo) / (hi - lo))
        elif g == "new":
            s = self._press
            b["at"] = [min(s.x(), p.x()), min(s.y(), p.y()), max(s.x(), p.x()), max(s.y(), p.y())]
        elif g == "in":
            b["at"] = [v + (dy if i % 2 else dx) for i, v in enumerate(b["at"])]
        else:
            u, w = self.HANDLES[g]
            x0, y0, x1, y1 = b["at"]
            if u != .5:
                x0, x1 = (min(x0 + dx, x1 - 4), x1) if u == 0 else (x0, max(x1 + dx, x0 + 4))
            if w != .5:
                y0, y1 = (min(y0 + dy, y1 - 4), y1) if w == 0 else (y0, max(y1 + dy, y0 + 4))
            b["at"] = [x0, y0, x1, y1]

    def _flat(self, name, P, segs, color, width):
        """Lines, or points where segs is None, drawn flat on the window."""
        P = np.asarray(P, float) / [max(self.width(), 1), max(self.height(), 1)]
        d = _poly(np.c_[P[:, 0], 1 - P[:, 1], np.zeros(len(P))])
        if segs is None:
            d.SetVerts(_cells(np.arange(len(P))[:, None]))
        else:
            d.SetLines(_cells(segs))
        m, c, a = vtkPolyDataMapper2D(), vtkCoordinate(), vtkActor2D()
        c.SetCoordinateSystemToNormalizedViewport()
        m.SetTransformCoordinate(c)
        m.SetInputData(d)
        a.SetMapper(m)
        a.GetProperty().SetColor(*theme.rgb(color))
        a.GetProperty().SetLineWidth(width)
        a.GetProperty().SetPointSize(width * self.devicePixelRatioF())
        self._put(name, a)

    def _show_outline(self):
        self.remove("box_")
        P = np.array(self._loop) if self._loop else self.outline() if self.box is not None else None
        if P is not None and len(P) > 1:
            i = np.arange(len(P))
            self._flat("box_line", P, np.c_[i, np.roll(i, -1)], "pick", 2)
            if self.box is not None and self._grip != "new":
                x0, y0, x1, y1 = self.box["at"]
                H = np.array([[x0 + u * (x1 - x0), y0 + w * (y1 - y0)] for u, w in self.HANDLES])
                if len(P) != 4:
                    self._flat("box_rim", H, np.c_[np.arange(8), np.roll(np.arange(8), -1)], "muted", 1)
                self._flat("box_back", H, None, "window", 12)
                self._flat("box_grip", H, None, "pick", 8)
        self.redraw()

    # ------------------------------------------------------------ mouse
    def _ask(self, kind, e):
        return bool(self.grab_mouse and self.grab_mouse(kind, e.position(), e.buttons(), e.modifiers()))

    def mousePressEvent(self, e):
        self.setFocus()
        self._press = self._last = e.position()
        self._drag, self._grip, self._does, self._mods = False, None, None, e.modifiers()
        self._taken = False
        if e.button() == Qt.MouseButton.LeftButton and self.box is not None and not e.modifiers() and (g := self.grip_at(e.position())) is not None:
            self._grip = g
            return
        self._taken = self._ask("press", e)

    def mouseMoveEvent(self, e):
        p = e.position()
        if self._last is None or not e.buttons():
            g = self.grip_at(p)
            if g is not None:
                way = Qt.CursorShape
                self.setCursor(way.SizeAllCursor if g == "in" else (way.SizeFDiagCursor, way.SizeVerCursor, way.SizeBDiagCursor, way.SizeHorCursor)[g % 4])
                return
            if self.box is not None:
                self.unsetCursor()
            if not self._ask("hover", e):
                self.hovered.emit(p)
            return
        dx, dy = p.x() - self._last.x(), p.y() - self._last.y()
        if self._press is not None and (p - self._press).manhattanLength() > 4:
            self._drag = True
        if self._taken:
            self._ask("move", e)
            self._last = p
            return
        if not self._drag:
            return
        self._last = p
        b, left = e.buttons(), bool(e.buttons() & Qt.MouseButton.LeftButton)
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if left:
            if self._does is None:
                self._does = "box" if self._grip is not None else self.left_drag()
                if self._does == "box" and self._grip is None:
                    self.started.emit(self._mods)
                    self._begin_box(self._press)
            if self._does == "box" and self.box is not None:
                self._pull_box(p, dx, dy)
                self._show_outline()
                self.boxed.emit(self.outline(), False)
            elif self._does == "line":
                self._loop = (self._loop or [(self._press.x(), self._press.y())]) + [(p.x(), p.y())]
                self._show_outline()
            if self._does != "turn":
                return
        turn, pan = (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton)[::1 if MOUSE["turn"] == "right" else -1]
        if b & pan or shift and left:
            m = self._s(self.plane_move(QPointF(0, 0), QPointF(dx, dy), self.focus()))
            self.camera.SetPosition(*(np.array(self.camera.GetPosition()) - m))
            self.camera.SetFocalPoint(*(np.array(self.camera.GetFocalPoint()) - m))
        elif b & turn or left:
            k = .35 * MOUSE["turn_speed"]
            d = np.array(self.camera.GetPosition()) - self.camera.GetFocalPoint()
            r = np.linalg.norm(d)
            az = np.arctan2(d[1], d[0]) - np.radians(dx * k)
            el = np.clip(np.arcsin(np.clip(d[2] / r, -1, 1)) + np.radians(dy * k), np.radians(-89), np.radians(89))
            d = r * np.array([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)])
            self.camera.SetPosition(*(np.array(self.camera.GetFocalPoint()) + d))
            self.camera.SetViewUp(0, 0, 1)
        self.redraw()
        self.moved.emit()

    def mouseReleaseEvent(self, e):
        still = self._press is not None and not self._drag
        loop, self._loop, grip, self._grip = self._loop, None, self._grip, None
        taken, self._taken = self._taken, False
        self._press = self._last = None
        if taken:
            self._ask("release", e)
        elif loop is not None:
            self._show_outline()
            if len(loop) > 2:
                self.lined.emit(np.array(loop, float))
        elif grip is not None and not still:
            self._show_outline()
            if self.box is not None:
                self.boxed.emit(self.outline(), True)
        elif still and e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(e.position(), e.modifiers())
        elif still and e.button() == Qt.MouseButton.RightButton:
            self.asked.emit(e.position())

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)

    def wheelEvent(self, e):
        self._zoom(.88 ** (e.angleDelta().y() / 120 * MOUSE["zoom_speed"] * (-1 if MOUSE["flip_wheel"] else 1)))
        self.redraw()
        self.moved.emit()

    def _zoom(self, k):
        if self.camera.GetParallelProjection():
            self.camera.SetParallelScale(np.clip(self.camera.GetParallelScale() * k, self.min_dist, self.max_dist))
            return
        f = np.array(self.camera.GetFocalPoint())
        d = np.array(self.camera.GetPosition()) - f
        r = np.linalg.norm(d)
        self.camera.SetPosition(*(f + d / r * np.clip(r * k, self.min_dist, self.max_dist)))

    # keys belong to the window's shortcuts, not to VTK, but for Enter while there is a box
    def keyPressEvent(self, e):
        if self.box is not None and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.confirmed.emit()
        else:
            e.ignore()

    def keyReleaseEvent(self, e):
        e.ignore()
