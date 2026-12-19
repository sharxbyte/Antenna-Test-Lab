"""CAD solids, through OpenCascade. A solid is the model itself; its triangles are only a copy for drawing and calculation.

Lengths here are in the shape's own unit, which is millimetres for everything the program makes.
"""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

class NotSolid(ValueError):
    """The edit cannot be made on a solid, only on a mesh."""


CAD_TYPES = (".step", ".stp", ".iges", ".igs", ".brep", ".brp")


# ---------------------------------------------------------------- files

def read(path):
    """The shape in a file, in millimetres for STEP and IGES, and in the file's own unit for BREP."""
    path = Path(path)
    if path.suffix.lower() in (".brep", ".brp"):
        return from_bytes(path.read_bytes())
    from OCP.IFSelect import IFSelect_RetDone
    if path.suffix.lower() in (".step", ".stp"):
        from OCP.STEPControl import STEPControl_Reader as Reader
    else:
        from OCP.IGESControl import IGESControl_Reader as Reader
    r = Reader()
    if r.ReadFile(str(path)) != IFSelect_RetDone:
        raise ValueError(f"{path.name} is not a readable CAD file")
    r.TransferRoots()
    s = r.OneShape()
    if s is None or s.IsNull():
        raise ValueError(f"{path.name} holds no shape")
    return s


def write(shape, path):
    """Save as STEP, in millimetres."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_StepModelType, STEPControl_Writer
    w = STEPControl_Writer()
    w.Transfer(shape, STEPControl_StepModelType.STEPControl_AsIs)
    if w.Write(str(path)) != IFSelect_RetDone:
        raise ValueError("The solid could not be saved")


def to_bytes(shape):
    from OCP.BRepTools import BRepTools
    BRepTools.Clean_s(shape)                           # the triangles are not part of the model
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "s.brep"
        BRepTools.Write_s(shape, str(f))
        return f.read_bytes()


@lru_cache(maxsize=32)
def from_bytes(data):
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "s.brep"
        f.write_bytes(data)
        s = TopoDS_Shape()
        if not BRepTools.Read_s(s, str(f), BRep_Builder()) or s.IsNull():
            raise ValueError("The CAD shape could not be read")
    return s


# ---------------------------------------------------------------- looking inside

def _map(shape, kind):
    from OCP.TopExp import TopExp
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as Map
    m = Map()
    TopExp.MapShapes_s(shape, kind, m)
    return m


def _each(shape, kind):
    m = _map(shape, kind)
    return [m.FindKey(i) for i in range(1, m.Extent() + 1)]


def faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    return [TopoDS.Face(f) for f in _each(shape, TopAbs_FACE)]


def volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return g.Mass()


def extent(shape):
    """Exact size along x, y and z."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    b.SetGap(0.0)
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    p, q = b.CornerMin(), b.CornerMax()
    return np.array([q.X() - p.X(), q.Y() - p.Y(), q.Z() - p.Z()])


def low_corner(shape):
    """The least x, y and z it reaches."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    b.SetGap(0.0)
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    p = b.CornerMin()
    return np.array([p.X(), p.Y(), p.Z()])


def plane(face):
    """(point, outward normal) of a flat face, or None."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED
    s = BRepAdaptor_Surface(face)
    if s.GetType() != GeomAbs_Plane:
        return None
    p = s.Plane()
    a, o = p.Axis().Direction(), p.Location()
    n = np.array([a.X(), a.Y(), a.Z()]) * (1 if p.Direct() else -1)
    return np.array([o.X(), o.Y(), o.Z()]), -n if face.Orientation() == TopAbs_REVERSED else n


@dataclass
class Pieces:
    """Triangles of a shape, and which of its real faces, edges and corners they belong to."""
    V: np.ndarray
    F: np.ndarray
    part: np.ndarray         # per triangle: number of the real face
    wire: np.ndarray         # (n, 3): two nodes and the number of the real edge
    corners: np.ndarray      # nodes that are real corners


def pieces(shape, error, angle=.17):
    """error: how far triangles may lie from curved surfaces. angle: largest turn between them, radians."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cone
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED, TopAbs_VERTEX
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    BRepTools.Clean_s(shape)
    BRepMesh_IncrementalMesh(shape, error, False, angle, True)
    emap = _map(shape, TopAbs_EDGE)
    V, F, part, wire, n, done, ends, tips = [], [], [], [], 0, set(), {}, []
    xyz = lambda v: (lambda p: [p.X(), p.Y(), p.Z()])(BRep_Tool.Pnt_s(TopoDS.Vertex(v)))
    for k, f in enumerate(faces(shape)):
        loc = TopLoc_Location()
        t = BRep_Tool.Triangulation_s(f, loc)
        if t is None:
            continue
        tr = loc.Transformation()
        P = [t.Node(i).Transformed(tr) for i in range(1, t.NbNodes() + 1)]
        V.append([[p.X(), p.Y(), p.Z()] for p in P])
        q = np.array([t.Triangle(i).Get() for i in range(1, t.NbTriangles() + 1)]).reshape(-1, 3) - 1
        F.append((q[:, ::-1] if f.Orientation() == TopAbs_REVERSED else q) + n)
        part.append(np.full(len(q), k))
        cone = BRepAdaptor_Surface(f).GetType() == GeomAbs_Cone
        for e in _each(f, TopAbs_EDGE):
            i, e = emap.FindIndex(e), TopoDS.Edge(e)
            if BRep_Tool.Degenerated_s(e):             # a point, such as the tip of a cone or the pole of a ball
                if cone:
                    tips += [xyz(v) for v in _each(e, TopAbs_VERTEX)]
                continue
            if i in done or BRep_Tool.IsClosed_s(e, f):     # drawn already, or only the seam of a round face
                continue
            g = BRep_Tool.PolygonOnTriangulation_s(e, t, loc)
            if g is None:
                continue
            done.add(i)
            s = np.array([g.Node(j) for j in range(1, g.NbNodes() + 1)]) - 1 + n
            wire.append(np.stack([s[:-1], s[1:], np.full(len(s) - 1, i)], 1))
            for v in _each(e, TopAbs_VERTEX):
                ends.setdefault(tuple(xyz(v)), set()).add(i)
        n += len(P)
    if not F or not sum(map(len, F)):
        raise ValueError("The CAD file holds no surface")
    V = np.concatenate([np.array(v) for v in V])
    tips += [p for p, es in ends.items() if len(es) > 1]
    return _join(V, np.concatenate(F), np.concatenate(part), np.concatenate(wire) if wire else np.zeros((0, 3), int), np.array(tips).reshape(-1, 3))


def _join(V, F, part, wire, tips):
    """Join nodes where faces meet."""
    import scipy.sparse as sp
    from scipy.spatial import cKDTree
    tol = 1e-6 * float(np.linalg.norm(np.ptp(V, axis=0)))
    tree = cKDTree(V)
    pair = tree.query_pairs(tol, output_type="ndarray")
    g = sp.coo_matrix((np.ones(len(pair)), (pair[:, 0], pair[:, 1])), (len(V), len(V)))
    lab = sp.csgraph.connected_components(g, directed=False)[1]
    F = lab[F]
    ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])
    F, part = F[ok], part[ok]
    U = np.zeros((lab.max() + 1, 3))
    U[lab[::-1]] = V[::-1]
    c = lab[tree.query(tips)[1]] if len(tips) else np.zeros(0, int)
    used = np.unique(F)
    idx = np.full(len(U), -1)
    idx[used] = np.arange(len(used))
    w = np.c_[idx[lab[wire[:, :2]]], wire[:, 2]] if len(wire) else wire
    w = w[(w[:, :2] >= 0).all(1) & (w[:, 0] != w[:, 1])]
    c = np.unique(idx[c])
    return Pieces(U[used], idx[F], part, w, c[c >= 0])


def loops(shape):
    """[(outline, hole, ...)] per face as corner positions, if every face is flat with straight edges, else None."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.TopAbs import TopAbs_REVERSED, TopAbs_WIRE
    from OCP.TopoDS import TopoDS
    out = []
    for f in faces(shape):
        if plane(f) is None:
            return None
        rings, outer = [], BRepTools.OuterWire_s(f)
        for w in _each(f, TopAbs_WIRE):
            x, ring = BRepTools_WireExplorer(TopoDS.Wire(w), f), []
            while x.More():
                if BRepAdaptor_Curve(x.Current()).GetType() != GeomAbs_Line:
                    return None
                p = BRep_Tool.Pnt_s(x.CurrentVertex())
                ring.append([p.X(), p.Y(), p.Z()])
                x.Next()
            rings.insert(0 if w.IsSame(outer) else len(rings), np.array(ring))
        out.append([r[::-1] for r in rings] if f.Orientation() == TopAbs_REVERSED else rings)
    return out


# ---------------------------------------------------------------- making

def _pnt(p):
    from OCP.gp import gp_Pnt
    return gp_Pnt(*map(float, p))


def _vec(p):
    from OCP.gp import gp_Vec
    return gp_Vec(*map(float, p))


def polygon(rings):
    """A flat face from its outline and holes."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.TopoDS import TopoDS

    def wire(r):
        m = BRepBuilderAPI_MakePolygon()
        for p in r:
            m.Add(_pnt(p))
        m.Close()
        return m.Wire()
    mk = BRepBuilderAPI_MakeFace(wire(rings[0]), True)
    if not mk.IsDone():
        raise NotSolid("A face of the solid would no longer be flat")
    for r in rings[1:]:
        w = wire(r)
        mk.Add(w)
    f = mk.Face()
    if len(rings) > 1:
        from OCP.ShapeFix import ShapeFix_Face
        x = ShapeFix_Face(f)
        x.FixOrientation()
        f = x.Face()
    return TopoDS.Face(f)


def sew(fs, tol=1e-5):
    """Faces joined along their shared edges: a solid if they close, else a sheet."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
    from OCP.BRepLib import BRepLib
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopoDS import TopoDS
    if len(fs) == 1:
        return fs[0]
    s = BRepBuilderAPI_Sewing(tol)
    for f in fs:
        s.Add(f)
    s.Perform()
    out = s.SewedShape()
    shells = [TopoDS.Shell(x) for x in _each(out, TopAbs_SHELL)]
    if len(shells) == 1 and shells[0].Closed():
        solid = BRepBuilderAPI_MakeSolid(shells[0]).Solid()
        BRepLib.OrientClosedSolid_s(solid)
        return solid
    return out


def basic(kind, p):
    """One of the program's basic shapes, sizes in mm."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Ax2, gp_Dir
    up = lambda z: gp_Ax2(_pnt([0, 0, z]), gp_Dir(0, 0, 1))
    if kind == "Flat plate":
        a, b = p["length"] / 2, p["width"] / 2
        return polygon([[[-a, -b, 0], [a, -b, 0], [a, b, 0], [-a, b, 0]]])
    if kind == "Regular polygon":
        n = max(3, int(p["sides"]))
        t = 2 * np.pi * np.arange(n) / n
        ring = np.stack([p["radius"] * np.cos(t), p["radius"] * np.sin(t), np.full(n, -p["height"] / 2)], 1)
        f = polygon([ring])
        return prism(f, [0, 0, p["height"]]) if p["height"] > 0 else f
    if kind == "Box":
        q = np.array([p["length"], p["width"], p["height"]], float)
        return BRepPrimAPI_MakeBox(_pnt(-q / 2), *q.tolist()).Shape()
    if kind == "Cylinder":
        return BRepPrimAPI_MakeCylinder(up(-p["height"] / 2), p["radius"], p["height"]).Shape()
    if kind == "Cone":
        return BRepPrimAPI_MakeCone(up(-p["height"] / 2), p["radius"], 0.0, p["height"]).Shape()
    if kind == "Sphere":
        return BRepPrimAPI_MakeSphere(p["radius"]).Shape()
    a = p["side"]
    q = [[[0, 0, 0], [a, 0, 0], [a, 0, a], [0, 0, a]][::-1], [[0, 0, 0], [0, 0, a], [0, a, a], [0, a, 0]][::-1]]
    if kind.startswith("Three"):
        q.append([[0, 0, 0], [0, a, 0], [a, a, 0], [a, 0, 0]][::-1])
    q = np.array(q, float)
    if kind.startswith("Two"):
        q[..., 2] -= a / 2
    return sew([polygon([r]) for r in q])


def imprint(shape, tool):
    """The same shape, with the outline of a solid tool drawn on its surface as edges."""
    good = lambda s: bool(solids(s)) and abs(volume(s) - volume(shape)) < 2e-3 * volume(shape)     # only a rough check: free curves are integrated coarsely
    if solids(shape):
        try:
            new = _split(shape, tool)
            if good(new):
                return new
        except ValueError:
            pass
    out = []
    for f in faces(shape):
        part = faces(common(f, tool))
        out += faces(cut(f, [tool], False)) + part if part else [f]
    new = sew(out)
    if solids(shape) and not good(new):
        raise ValueError("The outline could not be drawn on the solid")
    return new


def _split(shape, tool):
    from OCP.BRep import BRep_Builder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.BRepLib import BRepLib
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS_Shell
    parts = _bool(BRepAlgoAPI_Splitter, [shape], [tool])
    if len(solids(parts)) == len(solids(shape)):
        return shape
    count, sides = _map(parts, TopAbs_FACE), {}
    for s in solids(parts):
        for f in _each(s, TopAbs_FACE):
            sides.setdefault(count.FindIndex(f), []).append(f)
    b, shell = BRep_Builder(), TopoDS_Shell()
    b.MakeShell(shell)
    for f in sides.values():                           # faces with a part on both sides lie inside the body
        if len(f) == 1:
            b.Add(shell, f[0])
    solid = BRepBuilderAPI_MakeSolid(shell).Solid()
    BRepLib.OrientClosedSolid_s(solid)
    return solid


def disc(at, n, radius):
    """A round flat face."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir
    c = gp_Circ(gp_Ax2(_pnt(at), gp_Dir(*map(float, n))), float(radius))
    return BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(c).Edge()).Wire(), True).Face()


def curve_wire(P):
    """A smooth closed curve through points."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.collections import HArray1_gp_Pnt
    from OCP.GeomAPI import GeomAPI_Interpolate
    a = HArray1_gp_Pnt(1, len(P))
    for i, p in enumerate(P):
        a.SetValue(i + 1, _pnt(p))
    c = GeomAPI_Interpolate(a, True, 1e-7)
    c.Perform()
    return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(c.Curve()).Edge()).Wire()


def curve_edge(P, closed=False):
    """A smooth edge through points. closed: the last is the first again, and it joins without a corner."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.collections import HArray1_gp_Pnt
    from OCP.GeomAPI import GeomAPI_Interpolate
    P = np.asarray(P)[:-1] if closed else np.asarray(P)
    a = HArray1_gp_Pnt(1, len(P))
    for i, p in enumerate(P):
        a.SetValue(i + 1, _pnt(p))
    c = GeomAPI_Interpolate(a, bool(closed), 1e-7)
    c.Perform()
    return BRepBuilderAPI_MakeEdge(c.Curve()).Edge()


def straight(a, b):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    return BRepBuilderAPI_MakeEdge(_pnt(a), _pnt(b)).Edge()


def sweep(face, wire):
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe
    return _done(BRepOffsetAPI_MakePipe(wire, face), "the sketch cannot be swept along this path: try gentler bends")


def blend(a, b):
    """A solid between the outlines of two flat faces."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.BRepTools import BRepTools
    m = BRepOffsetAPI_ThruSections(True, False, 1e-6)
    for f in (a, b):
        m.AddWire(BRepTools.OuterWire_s(f))
    return _done(m, "the two outlines cannot be blended")


def together(shapes):
    """Several solids in one shape, each still its own."""
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def ease(shape, points, size, rounded):
    """Round or bevel the edges that pass through the given points (mm), or every edge when there are none."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    if size <= 0:
        raise ValueError("the size must be more than zero")
    es = [e for e in (TopoDS.Edge(x) for x in _each(shape, TopAbs_EDGE)) if not BRep_Tool.Degenerated_s(e)]
    if len(points):
        lines = [_edge_points(e) for e in es]
        pick = set()
        for p in points:
            d = []
            for P in lines:
                ab = np.diff(P, axis=0)
                s = np.clip(((p - P[:-1]) * ab).sum(1) / np.maximum((ab ** 2).sum(1), 1e-30), 0, 1)
                d.append(np.linalg.norm(P[:-1] + s[:, None] * ab - p, axis=1).min())
            pick.add(int(np.argmin(d)))
        es = [es[i] for i in pick]
    mk = (BRepFilletAPI_MakeFillet if rounded else BRepFilletAPI_MakeChamfer)(shape)
    for e in es:
        mk.Add(float(size), e)
    return _done(mk, "the size is too large for these edges")


def nearest_face(shape, point):
    """Number of the face a point (mm) lies on or closest to."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    v = BRepBuilderAPI_MakeVertex(_pnt(point)).Vertex()
    return int(np.argmin([BRepExtrema_DistShapeShape(v, f).Value() for f in faces(shape)]))


def hollow(shape, points, wall):
    """A solid made into a skin `wall` thick, open at the faces nearest to the points."""
    from OCP.BRepOffset import BRepOffset_Skin
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    from OCP.collections import List_TopoDS_Shape as List
    from OCP.GeomAbs import GeomAbs_Arc
    if wall <= 0:
        raise ValueError("the wall must be thicker than zero")
    if not len(points):
        raise ValueError("choose at least one face to open: click it in the picture, then Open this face")
    fs, L = faces(shape), List()
    for i in {nearest_face(shape, p) for p in points}:
        L.Append(fs[i])
    m = BRepOffsetAPI_MakeThickSolid()
    try:
        m.MakeThickSolidByJoin(shape, L, -float(wall), 1e-3, BRepOffset_Skin, False, False, GeomAbs_Arc)
    except Exception as e:                             # the CAD kernel raises its own types
        raise ValueError("the wall is too thick for this solid") from e
    return _done(m, "the wall is too thick for this solid")


def curve_face(P):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    return BRepBuilderAPI_MakeFace(curve_wire(P), True).Face()


def loft(rings, smooth):
    """A closed solid through outlines that have the same number of points."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    mk = BRepOffsetAPI_ThruSections(True, False, 1e-6)
    for r in rings:
        if smooth:
            w = curve_wire(r)
        else:
            p = BRepBuilderAPI_MakePolygon()
            for x in r:
                p.Add(_pnt(x))
            p.Close()
            w = p.Wire()
        mk.AddWire(w)
    return _done(mk, "The duct could not be shaped")


def above(shape, point, normal, reach):
    """What lies on the side of a plane that its normal points to."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2, gp_Dir
    ax = gp_Ax2(_pnt(point), gp_Dir(*map(float, normal)))
    x, y = ax.XDirection(), ax.YDirection()
    o = np.asarray(point, float) - reach * np.array([x.X() + y.X(), x.Y() + y.Y(), x.Z() + y.Z()])
    return common(shape, BRepPrimAPI_MakeBox(gp_Ax2(_pnt(o), ax.Direction(), x), 2 * reach, 2 * reach, 2 * reach).Shape())


SOLIDS = ("Flat plate", "Regular polygon", "Box", "Cylinder", "Cone", "Sphere", "Two-sided corner", "Three-sided corner")


def prism(face, vec):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    return BRepPrimAPI_MakePrism(face, _vec(vec)).Shape()


# ---------------------------------------------------------------- changing

def _done(mk, text):
    try:
        mk.Build()
        ok = mk.IsDone() and not mk.Shape().IsNull()
    except Exception as e:                             # the CAD kernel raises its own types
        raise ValueError(text) from e
    if not ok:
        raise ValueError(text)
    return mk.Shape()


def _bool(kind, a, b):
    from OCP.collections import List_TopoDS_Shape as List
    mk, A, B = kind(), List(), List()
    for x in a:
        A.Append(x)
    for x in b:
        B.Append(x)
    mk.SetArguments(A)
    mk.SetTools(B)
    mk.SetRunParallel(True)
    return _done(mk, "The solids could not be combined")


def unify(shape):
    """Remove the borders left between pieces of one and the same surface."""
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    u = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
    u.Build()
    out = _plain(u.Shape())
    return out if _same(shape, out) else _plain(shape)


def _same(a, b):
    """Whether two shapes cover the same space, and the second can be cut into triangles."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    def size(s):
        g, v = GProp_GProps(), volume(s) if solids(s) else 0.0
        BRepGProp.SurfaceProperties_s(s, g)
        return g.Mass(), v
    (r, v), (s, w) = size(a), size(b)
    if abs(r - s) > 1e-4 * r or abs(v - w) > 1e-4 * abs(v):
        return False
    try:
        q = pieces(b, np.sqrt(r) / 100, .2)
    except ValueError:
        return False
    t = q.V[q.F]
    return abs(np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2 - r) < .03 * r


def _plain(shape):
    """A compound that holds one thing is that thing."""
    from OCP.TopAbs import TopAbs_COMPOUND
    from OCP.TopoDS import TopoDS_Iterator
    while shape.ShapeType() == TopAbs_COMPOUND:
        i, kids = TopoDS_Iterator(shape), []
        while i.More():
            kids.append(i.Value())
            i.Next()
        if len(kids) != 1:
            break
        shape = kids[0]
    return shape


def fuse(shapes):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    return unify(_bool(BRepAlgoAPI_Fuse, shapes[:1], shapes[1:]))


def cut(a, tools, tidy=True):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    out = _bool(BRepAlgoAPI_Cut, [a], tools)
    return unify(out) if tidy else _plain(out)


def common(a, b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    return _plain(_bool(BRepAlgoAPI_Common, [a], [b]))


def solids(shape):
    from OCP.TopAbs import TopAbs_SOLID
    return _each(shape, TopAbs_SOLID)


def moved(shape, scale=1.0, shift=(0, 0, 0)):
    """Scaled about the origin, then shifted."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    a, b = gp_Trsf(), gp_Trsf()
    a.SetScale(_pnt([0, 0, 0]), float(scale))
    b.SetTranslation(_vec(shift))
    return BRepBuilderAPI_Transform(shape, b.Multiplied(a), True).Shape()


def turned(shape, R):
    """Turned about the origin by a 3 x 3 rotation."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetValues(*(float(x) for r in np.asarray(R) for x in (*r, 0)))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def mirrored(shape, point, normal):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax2, gp_Dir, gp_Trsf
    t = gp_Trsf()
    t.SetMirror(gp_Ax2(_pnt(point), gp_Dir(*map(float, normal))))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def mirror_half(shape, point, normal, reach):
    """Keep the side the normal points to, and add its mirror image."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2, gp_Dir
    ax = gp_Ax2(_pnt(point), gp_Dir(*map(float, normal)))
    x, y = ax.XDirection(), ax.YDirection()
    o = np.asarray(point, float) - reach * np.array([x.X() + y.X(), x.Y() + y.Y(), x.Z() + y.Z()])
    room = BRepPrimAPI_MakeBox(gp_Ax2(_pnt(o), ax.Direction(), x), 2 * reach, 2 * reach, 2 * reach).Shape()
    half = common(shape, room)
    if not len(faces(half)):
        raise ValueError("There is nothing on that side of the mirror plane")
    if solids(shape):
        return fuse([half, mirrored(half, point, normal)])
    return unify(sew(faces(half) + faces(mirrored(half, point, normal))))


def round_edges(shape, points, radius, tol):
    """Round the edges that pass through the given points with an exact radius."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    mk, used = BRepFilletAPI_MakeFillet(shape), 0
    for e in _each(shape, TopAbs_EDGE):
        e = TopoDS.Edge(e)
        if BRep_Tool.Degenerated_s(e):
            continue
        P = _edge_points(e)
        a, b = P[:-1], P[1:]
        ab = b - a
        s = np.clip(((points[:, None] - a) * ab).sum(-1) / np.maximum((ab ** 2).sum(-1), 1e-30), 0, 1)
        if (np.linalg.norm(points[:, None] - a - s[..., None] * ab, axis=-1).min(1) < tol).any():
            mk.Add(radius, e)
            used += 1
    if not used:
        raise ValueError("The selected edges were not found on the CAD shape")
    return _done(mk, "The radius does not fit these edges")


def _edge_points(edge, n=24):
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    c = BRepAdaptor_Curve(edge)
    out = [c.Value(x) for x in np.linspace(c.FirstParameter(), c.LastParameter(), n)]
    return np.array([[p.X(), p.Y(), p.Z()] for p in out])


def pushed(shape, parts, vec):
    """Flat faces carried along a vector: outward adds material, inward takes it away. A sheet gets thickness."""
    fs = faces(shape)
    out = [(fs[i], plane(fs[i])) for i in parts]
    if any(p is None for _, p in out):
        raise NotSolid("Only flat faces of a solid can be extruded")
    if not solids(shape):
        if len(fs) != len(out):
            raise NotSolid("Extrude the whole sheet at once")
        return unify(fuse([prism(f, vec) for f, _ in out]) if len(out) > 1 else prism(out[0][0], vec))
    add = [prism(f, vec) for f, p in out if np.dot(p[1], vec) > 0]
    less = [prism(f, vec) for f, p in out if np.dot(p[1], vec) < 0]
    if add:
        shape = fuse([shape, *add])
    if less:
        shape = cut(shape, less)
    if not len(faces(shape)):
        raise ValueError("That would remove the whole solid")
    return shape


def without(shape, parts):
    """The shape with some of its faces removed, which leaves a sheet."""
    keep = [f for i, f in enumerate(faces(shape)) if i not in set(parts)]
    return _plain(sew(keep))
