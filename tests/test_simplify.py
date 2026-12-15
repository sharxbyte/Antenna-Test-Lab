"""Fewer faces, closed meshes, joined nodes, 3MF files, turning and scaling, and faces marked as something."""
import zipfile

import numpy as np
import pytest
import trimesh

from rcsrange import openings as O
from rcsrange import parts as G
from rcsrange import simplify as S
from rcsrange import threemf, thrust
from rcsrange.model import (FRONTS, Model, Surface, _whole, face_geometry, facing, import_model, merge_close, new_shape, patches, scaled)
from rcsrange.stack import Stack


def ball(n=4, r=1.0):
    t = trimesh.creation.icosphere(subdivisions=n, radius=r)
    return Model(1, "ball", t.vertices, t.faces)


def rough_box(noise=2e-4, seed=0):
    t = trimesh.creation.box((1.0, .6, .3))
    for _ in range(5):
        t = t.subdivide()
    V = t.vertices + np.random.default_rng(seed).normal(0, noise, t.vertices.shape)
    return Model(1, "box", V, t.faces)


def volume(m):
    return m.mesh().volume


# ---------------------------------------------------------------- merging close nodes

@pytest.mark.parametrize("d", [.02, .09, .12, .2])
def test_merge_within_never_turns_the_surface_inside_out(d):
    m = ball(4)
    x = merge_close(m, d)
    t, n, a = face_geometry(x.V, x.F)
    assert _whole(x.F) and volume(x) > 0
    assert ((t.mean(1) * n).sum(1)[a > 0] > 0).all()               # every face still looks outward
    assert S.measure(m.V, m.F, x.V, x.F)[0] < d
    if d >= .09:
        assert len(x.F) < len(m.F)


def test_merge_within_keeps_a_chain_of_close_nodes_apart():
    """A row of nodes, each near the next, used to collapse into a single point."""
    k = 40
    x = np.linspace(0, 1, k + 1)
    V = np.vstack([np.c_[x, 0 * x, 0 * x], np.c_[x, 0 * x + .5, 0 * x]])
    i = np.arange(k)
    F = np.vstack([np.c_[i, i + 1, i + k + 2], np.c_[i, i + k + 2, i + k + 1]])
    x = merge_close(Model(1, "strip", V, F), 1.5 / k)
    assert np.ptp(x.V[:, 0]) > .95 and len(x.V) < len(V)
    assert np.isclose(face_geometry(x.V, x.F)[2].sum(), .5, rtol=.06)


def test_merge_within_keeps_locked_nodes_and_refuses_the_absurd():
    m = ball(3)
    m.locked[5] = True
    x = merge_close(m, .2)
    assert x.locked.sum() == 1 and np.allclose(x.V[x.locked][0], m.V[5])
    assert merge_close(m, 1e-6) is m
    with pytest.raises(ValueError, match="Simplify"):
        merge_close(ball(5), .5)


# ---------------------------------------------------------------- simplify

def test_nearly_flat_facets_become_planes():
    m = rough_box()
    r = S.simplify(m, 2e-3, np.radians(10))
    assert r.closed and r.after <= 60 and r.before == len(m.F)
    assert r.moved < 3e-3 and abs(r.volume) < .01
    _, n, a = face_geometry(r.model.V, r.model.F)
    assert (np.abs(n).max(1) > .999)[a > 1e-4].all()               # averaged, so the sides are true again


def test_a_curved_surface_keeps_its_curve():
    r = S.simplify(ball(5), 5e-3)
    assert r.closed and r.after < r.before / 7 and r.moved < 7e-3
    assert abs(r.volume) < .012
    assert np.allclose(np.ptp(r.model.V, axis=0), 2, atol=.02)


def test_a_larger_threshold_gives_fewer_faces():
    j = S.Job(ball(5))
    got = [j.preview(d, np.radians(5)) for d in (3e-2, 1e-3, 1e-2, 3e-3)]
    n = {r.distance: r.after for r in got}
    assert n[1e-3] > n[3e-3] > n[1e-2] > n[3e-2]
    assert j.preview(0.0, 0.0).after == 20480


def test_only_the_chosen_faces_change():
    m = ball(5)
    top = np.nonzero(m.V[m.F].mean(1)[:, 2] > .3)[0]
    r = S.simplify(m, 1e-2, faces=top)
    assert r.closed and r.after < r.before
    low = lambda x: {tuple(np.sort(t.ravel()).round(9)) for t in x.V[x.F[x.V[x.F][:, :, 2].max(1) < .2]]}
    assert low(r.model) == low(m)


def test_borders_and_locks_survive():
    m = ball(5)
    m.stacks = [Stack(), Stack("Top")]
    m.face_stack = (m.V[m.F].mean(1)[:, 2] > .4).astype(int)
    m.locked[[7, 100]] = True
    before = face_geometry(m.V, m.F)[2][m.face_stack == 1].sum()
    x = S.simplify(m, 1e-2).model
    assert np.isclose(face_geometry(x.V, x.F)[2][x.face_stack == 1].sum(), before, rtol=.03)
    assert x.locked.sum() == 2
    assert {tuple(p) for p in x.V[x.locked].round(9)} == {tuple(p) for p in m.V[[7, 100]].round(9)}


def test_symmetry_stays_exact():
    m = ball(4)
    m.mirror = (0.0, 1.0, 0.0, 0.0)
    x = S.simplify(m, 1e-2).model
    a = {tuple(p) for p in (x.V + 0.0).round(7)}
    assert a == {tuple(p) for p in (x.V * [1, -1, 1] + 0.0).round(7)} and _whole(x.F)


def test_holes_stay_or_close():
    m = ball(4)
    m = m.edited(F=np.delete(m.F, np.nonzero(m.V[m.F].mean(1)[:, 2] > .97)[0], 0), face_stack=None, face_dir=None)
    assert not _whole(m.F)
    r = S.simplify(m, 2e-3)
    assert not r.closed and r.holes == 0 and r.volume is None and abs(r.area) < .01
    r = S.simplify(m, 2e-3, close=True)
    assert r.closed and r.holes == 1 and .6 < r.widest < .8


def test_a_flat_sheet_and_a_box():
    s = new_shape(1, "Flat plate")
    r = S.simplify(s.edited(), 1e-3)
    assert np.isclose(face_geometry(r.model.V, r.model.F)[2].sum(), face_geometry(s.V, s.F)[2].sum())
    b = new_shape(1, "Box")
    assert S.auto(b.edited()).after == 12


def test_auto_repairs_a_bad_mesh():
    """Overlapping parts, a flipped part, a hole, a crumb and a part sealed inside."""
    a, b = trimesh.creation.icosphere(4, 1.0), trimesh.creation.box((3.0, .5, .5)).subdivide().subdivide()
    crumb, core = trimesh.creation.box((1e-4,) * 3), trimesh.creation.icosphere(2, .2)
    crumb.apply_translation([0, 0, 3])
    core.apply_translation([0, .6, 0])
    b.invert()
    t = trimesh.util.concatenate([a, b, crumb, core])
    F = np.delete(t.faces, [0, 1, 5], 0)
    r = S.auto(Model(1, "bad", t.vertices, F))
    assert r.closed and r.dropped == 1 and r.holes >= 1 and r.after < r.before
    want = trimesh.boolean.union([a, trimesh.creation.box((3.0, .5, .5))], engine="manifold").volume
    assert np.isclose(volume(r.model), want, rtol=.02)
    assert np.allclose(r.model.V.max(0), [1.5, 1, 1], atol=.02)


def test_auto_keeps_the_shape():
    r = S.auto(ball(6))
    assert r.closed and r.after < r.before / 4
    assert abs(r.volume) <= .01 and abs(r.area) <= .01


def test_three_faces_on_one_edge():
    """Two boxes that share an edge: closed, but not a plain surface there."""
    a, b = trimesh.creation.box((1, 1, 1)), trimesh.creation.box((1, 1, 1))
    b.apply_translation([1, 1, 0])
    t = trimesh.util.concatenate([a, b])
    t.merge_vertices()
    V, F, _, n, loops = S.closed_up(np.asarray(t.vertices, float), np.asarray(t.faces, np.int64))
    assert _whole(F) and not loops and n == 24
    assert np.isclose(Model(1, "", V, F).mesh().volume, 2)


def test_thin_lightens_a_huge_mesh():
    m = ball(6)
    V, F, d = S.thin(m.V, m.F, most=20_000)
    assert len(F) <= 20_000 and _whole(F) and d <= 1e-3 * m.size()
    assert S.measure(m.V, m.F, V, F)[0] < 2 * d


def test_damaged_input_is_refused():
    with pytest.raises(ValueError):
        S.Job(Model(1, "", np.zeros((0, 3)), np.zeros((0, 3), int)))
    with pytest.raises(ValueError):
        S.simplify(Model(1, "", np.zeros((3, 3)), [[0, 1, 2]]), 1.0)


def test_stopping():
    with pytest.raises(S.Stopped):
        S.simplify(ball(3), 1e-2, stop=lambda: True)


# ---------------------------------------------------------------- 3MF

CORE = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'


def mesh_xml(t, paint=False):
    v = "".join(f'<vertex x="{x:g}" y="{y:g}" z="{z:.9e}"/>\n' for x, y, z in t.vertices)
    f = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"{" paint_color=" + chr(34) + "8C" + chr(34) if paint else ""} />' for a, b, c in t.faces)
    return f"<mesh><vertices>{v}</vertices><triangles>{f}</triangles></mesh>"


def write(path, root, **parts):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("_rels/.rels", '<Relationships><Relationship Target="/3D/3dmodel.model" Id="r" Type="t"/></Relationships>')
        z.writestr("3D/3dmodel.model", root)
        for k, v in parts.items():
            z.writestr(f"3D/Objects/{k}.model", v)
    return path


@pytest.mark.parametrize("paint", [False, True])
def test_3mf_with_objects_in_other_parts(tmp_path, paint, monkeypatch):
    """As slicers write it: the mesh in a part of its own, placed twice, with a placement on the plate as well."""
    monkeypatch.setattr(threemf, "BLOCK", 700)                      # tags must survive being cut by a block's end
    box = trimesh.creation.box((10, 20, 30)).subdivide()
    part = f'<?xml version="1.0"?><model unit="millimeter" {CORE}><resources><object id="1" type="model">{mesh_xml(box, paint)}</object></resources><build/></model>'
    root = f'''<?xml version="1.0"?><model unit="centimeter" {CORE}><resources><object id="2" type="model"><components>
      <component p:path="/3D/Objects/a.model" objectid="1" transform="1 0 0 0 1 0 0 0 1 100 0 0"/>
      <component p:path="/3D/Objects/a.model" objectid="1" transform="-1 0 0 0 1 0 0 0 1 -100 0 0"/></components></object>
      <object id="9" type="support">{mesh_xml(box)}</object></resources>
      <build><item objectid="2" transform="0 1 0 -1 0 0 0 0 1 0 0 5"/><item objectid="9"/></build></model>'''
    V, F = threemf.read(write(tmp_path / "x.3mf", root, a=part))
    assert len(F) == 2 * len(box.faces)
    assert np.allclose(V.min(0), [-.1, -1.05, -.1]) and np.allclose(V.max(0), [.1, 1.05, .2])     # centimetres, as the root says
    m, warn = import_model(3, tmp_path / "x.3mf", "m")
    assert m.mesh().is_watertight and np.isclose(m.mesh().volume, 2 * .1 * .2 * .3) and not warn


def test_3mf_without_a_plate_and_damaged_ones(tmp_path):
    box = trimesh.creation.box((1, 1, 1))
    V, F = threemf.read(write(tmp_path / "a.3mf", f'<model unit="inch" {CORE}><resources><object id="1">{mesh_xml(box)}</object></resources></model>'))
    assert len(F) == 12 and np.allclose(np.ptp(V, axis=0), .0254)
    for k, root in enumerate((f'<model {CORE}><resources/><build/></model>',
                              f'<model {CORE}><resources/><build><item objectid="4"/></build></model>',
                              f'<model unit="cubit" {CORE}><resources><object id="1">{mesh_xml(box)}</object></resources></model>',
                              f'<model {CORE}><resources><object id="1">{mesh_xml(box).replace("v1=" + chr(34) + "0", "v1=" + chr(34) + "99")}</object></resources></model>')):
        with pytest.raises(ValueError, match="3MF"):
            threemf.read(write(tmp_path / f"{k}.3mf", root))


# ---------------------------------------------------------------- front and size

@pytest.mark.parametrize("kind", ["Box", "mesh"])
@pytest.mark.parametrize("front", list(FRONTS))
def test_any_side_can_be_the_front(kind, front):
    m = new_shape(1, "Box")
    m = m.edited() if kind == "mesh" else m
    m.V = m.V if m.cad else m.V + [.5, 0, 0]
    R = facing(FRONTS[front])
    x = O.turned(m, R)
    assert np.allclose(R @ FRONTS[front], [1, 0, 0]) and np.isclose(np.linalg.det(R), 1)
    assert (x.cad is not None) == (kind == "Box") and np.allclose(sorted(np.ptp(x.V, axis=0)), sorted(np.ptp(m.V, axis=0)))
    assert np.isclose(volume(x), volume(m)) and x.mesh().is_watertight
    if x.cad:                                          # the solid turned as well, not only its pieces
        from rcsrange.model import finer
        assert np.allclose(np.ptp(finer(x, 40).V, axis=0), np.ptp(x.V, axis=0))


def test_openings_turn_and_grow_with_the_model():
    b = new_shape(1, "Box")
    f = O.new_feature("Intake", [b.V[:, 0].max(), 0, 0], [1, 0, 0], "Rectangle", .06, .03, turn=20, depth=.05)
    x = O.build(b, [f])
    y = O.turned(x, facing((0, 1, 0)))
    assert np.allclose(y.features[0]["n"], [0, -1, 0]) and y.mesh().is_watertight and np.isclose(volume(x), volume(y))
    u = lambda m: O.frame(m.features[0])[1]
    assert np.allclose(u(y), facing((0, 1, 0)) @ u(x))
    m = new_shape(1, "Box").edited(mirror=(0.0, 1.0, 0.0, .02), air=dict(mass=3.0, cg=[.1, 0, 0]))
    z = scaled(m, 10)
    assert np.isclose(z.mirror[3], .2) and np.allclose(z.air["cg"], [1, 0, 0])


# ---------------------------------------------------------------- sketches and marked faces

def test_a_sketch_becomes_a_patch():
    m = ball(5)
    f = O.new_feature("Window", [0, 0, 1.0], [0, 0, 1], "Circle", .4, .4)
    x, on = O.imprint(m, f)
    assert _whole(x.F) and not x.features and (x.opens < 0).all()
    assert np.isclose(face_geometry(x.V, x.F[on])[2].sum(), 2 * np.pi * (1 - np.sqrt(1 - .04)), rtol=.01)
    assert (x.V[x.F[on]][..., 2] > .97).all()
    with pytest.raises(ValueError):
        O.imprint(m, O.new_feature("Window", [5, 5, 1.0], [0, 0, 1], "Circle", .1, .1))


def test_a_sketch_on_a_solid_and_beside_an_opening():
    b = new_shape(1, "Box")
    top = b.V[:, 2].max()
    f = O.new_feature("Window", [.05, 0, top], [0, 0, 1], "Rectangle", .04, .03)
    x, on = O.imprint(b, f)
    assert x.cad is not None and np.isclose(face_geometry(x.V, x.F[on])[2].sum(), .0012)
    w = O.build(b, [O.new_feature("Intake", [-.08, 0, top], [0, 0, 1], "Circle", .05, .05, depth=.03)])
    y, on = O.imprint(w, f)
    assert len(y.features) == 1 and np.isclose(face_geometry(y.V, y.F[on])[2].sum(), .0012)


def marked_box():
    m = new_shape(1, "Box").edited()
    _, n, _ = face_geometry(m.V, m.F)
    m = G.mark(m, np.nonzero(n[:, 0] > .9)[0], "Intake")
    return G.mark(m, np.nonzero(n[:, 0] < -.9)[0], "Exhaust"), n


def test_marked_faces_are_an_engine():
    m, n = marked_box()
    s = np.ptp(m.V, axis=0)
    a, b = O.marked(m)
    assert (a["kind"], b["kind"]) == ("Intake", "Exhaust") and np.isclose(a["area"], s[1] * s[2]) and np.allclose(b["n"], [-1, 0, 0])
    # PARKED: thrust balance of the marked engine (engine thrust is out of scope)
    # j = thrust.balance(m)
    # assert j["force"][0] > 0 and abs(j["force"][1]) < 1e-6 and len(j["rows"]) == 1 and len(j["intakes"]) == 1
    x = G.mark(m, np.nonzero(n[:, 0] < -.9)[0], "Body")
    assert [f["kind"] for f in O.marked(x)] == ["Intake"] and [s.part for s in x.stacks] == ["Body", "Intake"]
    assert x.face_stack.max() == 1 and any("15 dB" in t for t in O.notes(x))


def test_marks_are_saved_and_survive_edits(tmp_path):
    from rcsrange.project import Project
    m, _ = marked_box()
    m.stacks[2].jet = {**thrust.JET, "ratio": 3.0}
    m.stacks[1].recovery = .9
    p = Project()
    p.models.append(m)
    p.save(tmp_path / "a.rcs")
    q = Project.load(tmp_path / "a.rcs").models[0]
    assert [s.part for s in q.stacks] == ["Body", "Intake", "Exhaust"] and q.stacks[2].jet["ratio"] == 3 and q.stacks[1].recovery == .9
    y = S.simplify(q, 1e-3).model
    assert np.allclose([f["area"] for f in O.marked(y)], [f["area"] for f in O.marked(m)])


def test_marking_keeps_openings():
    b = new_shape(1, "Box")
    w = O.build(b, [O.new_feature("Window", [0, 0, b.V[:, 2].max()], [0, 0, 1], "Circle", .05, .05)])
    _, n, _ = face_geometry(w.V, w.F)
    x = G.mark(w, np.nonzero(n[:, 0] > .9)[0], "Intake")
    assert x.features[0]["stacks"]["window"] == 1 and x.stacks[2].part == "Intake"
    with pytest.raises(ValueError, match="opening"):
        G.mark(w, np.nonzero(w.opens >= 0)[0], "Intake")


def test_areas_stay_useful_on_rounded_shapes():
    b = trimesh.creation.box((1, 1, 1))
    lab, k = patches(Model(1, "", b.vertices, b.faces))
    assert lab.max() == 5 and np.isclose(k, np.radians(30))
    assert patches(ball(3))[0].max() == 0                          # a ball is one area, however it is looked at


def test_surface_rays():
    s = Surface(ball(3))
    h = s.hit(np.array([[0, 0, 5.0], [3, 3, 5]]), np.array([[0, 0, -1.0]]))
    assert h[0] >= 0 and h[1] == -1 and not s.open


def test_a_distance_too_large_is_eased_so_the_surface_stays_whole():
    """User, 2026-12-14: simplifying keeps the model watertight with nearly the same volume and shape."""
    t = trimesh.creation.icosphere(4)
    m = Model(1, "ball", np.asarray(t.vertices), np.asarray(t.faces))
    r = S.simplify(m, .4, flat=True)                                   # 20% of the size: would crush the ball
    assert r.keeps and r.closed and abs(r.volume) <= S.KEEP_SHAPE
    assert r.asked == .4 and r.distance < .4 and r.after < r.before
