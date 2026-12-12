"""Groups of faces, what faces are, one flat face from many, and the true middle of a model."""
from dataclasses import replace

import numpy as np
import pytest
import trimesh

from rcsrange import openings as O
from rcsrange import parts as G
from rcsrange import simplify as S
from rcsrange import thrust
from rcsrange.model import (Model, _whole, both_faces, delete_faces, face_geometry, find_symmetry, mirror_half, morph, new_shape,
                            refine, split_at_mirror, tidy)
from rcsrange.project import Project
from rcsrange.stack import Layer, Stack


def craft():
    """The faceted aircraft as a mesh, with its halves joined at the middle."""
    return refine(new_shape(1, "Faceted aircraft").edited(), 1.5)


def ball(n=3):
    t = trimesh.creation.icosphere(subdivisions=n, radius=1.0)
    return Model(1, "ball", t.vertices, t.faces)


def boxes(*parts, at=0.0):
    """Boxes joined into one closed mesh: (size, centre) each, the whole moved sideways."""
    t = trimesh.boolean.union([trimesh.creation.box(s, trimesh.transformations.translation_matrix(c)) for s, c in parts], engine="manifold")
    return Model(1, "m", np.asarray(t.vertices) + [0, at, 0], t.faces)


def vol(m):
    return m.mesh().volume


def where(m, fn):
    return np.nonzero(fn(m.V[m.F].mean(1)))[0]


# ---------------------------------------------------------------- groups

def test_groups_nest_and_single_faces_move():
    m = ball()
    c = m.V[m.F].mean(1)
    a, b, top = np.nonzero(c[:, 0] > .6)[0], np.nonzero(c[:, 0] < -.6)[0], np.nonzero(c[:, 2] > .8)[0]
    m = G.group(G.group(m, a, "A"), b, "B")
    m = G.group(m, np.r_[a, b], "AB")                                      # two groups in one above them
    assert [(g["name"], g["parent"]) for g in m.groups] == [("A", 2), ("B", 2), ("AB", -1)]
    assert set(np.nonzero(G.members(m, 2))[0]) == {*a, *b}
    m = G.group(m, np.r_[a, b, top], "All")                                # a third level, with loose faces of its own
    assert G.chain(m, 0) == [0, 2, 3] and G.members(m, 3).sum() == len({*a, *b, *top})
    m = G.group(m, a[:4], "Tip")                                           # part of a group becomes a group inside it
    assert G.chain(m, 4) == [4, 0, 2, 3] and set(np.nonzero(G.members(m, 0))[0]) == set(a)
    with pytest.raises(ValueError, match="already"):
        G.group(m, a)
    m = G.ungroup(m, 2)
    assert [g["name"] for g in m.groups] == ["A", "B", "All", "Tip"] and G.chain(m, 3) == [3, 0, 2]
    m = G.group(m, np.arange(len(m.F))[~G.members(m, 2)], "Rest")
    assert G.members(m, 4).sum() + G.members(m, 2).sum() == len(m.F)


def test_a_nest_gets_a_type_and_parts_of_it_another():
    m = ball()
    c = m.V[m.F].mean(1)
    a, b = np.nonzero(c[:, 0] > .6)[0], np.nonzero(c[:, 0] < -.6)[0]
    m = G.group(G.group(G.group(m, a), b), np.r_[a, b])
    m = G.mark(m, np.nonzero(G.members(m, 2))[0], "Window")
    assert (G.part_of(m)[np.r_[a, b]] == "Window").all() and (G.part_of(m) == "Body").sum() == len(m.F) - len(a) - len(b)
    m = G.mark(m, np.nonzero(G.members(m, 0))[0], "Intake")
    m = G.mark(m, b[:3], "Control surface")
    p = G.part_of(m)
    assert (p[a] == "Intake").all() and (p[b[:3]] == "Control surface").all() and (p[b[3:]] == "Window").all() and len(m.groups) == 3
    m = G.mark(m, np.arange(len(m.F)), "Body")
    assert (G.part_of(m) == "Body").all() and not m.marks and len(m.stacks) == 1 and len(m.groups) == 3


def test_control_surfaces_and_covers_follow_the_body():
    m = ball()
    c = m.V[m.F].mean(1)
    fin, cover, win = np.nonzero(c[:, 0] > .7)[0], np.nonzero(c[:, 0] < -.7)[0], np.nonzero(c[:, 2] > .8)[0]
    m = G.mark(G.mark(G.mark(m, win, "Window"), fin, "Control surface"), cover, "Intake cover")
    coat = Stack("Coat", layers=[Layer("Nylon", 1e-3)])
    m = replace(m, stacks=[coat, *m.stacks[1:]])                           # new layers on the body are on them as well
    assert m.stacks[m.face_stack[fin[0]]] is coat and m.stacks[m.face_stack[cover[0]]] is coat
    m = replace(m, stacks=[*m.stacks, Stack("Own")])
    fs = m.face_stack.copy()
    fs[fin] = len(m.stacks) - 1
    m = replace(m, face_stack=fs)                                          # layers of its own
    assert (G.part_of(m)[fin] == "Control surface").all()
    x = G.mark(m, fin, "Body")                                             # taken away: the body's again
    assert (x.face_stack[fin] == 0).all() and (G.part_of(x)[fin] == "Body").all()
    y = G.mark(m, win, "Control surface")                                  # a window loses its glass
    assert (y.face_stack[win] == 0).all() and [k["part"] for k in y.marks] == ["Control surface", "Intake cover", "Control surface"]
    z = G.mark(m, np.r_[win, fin], "Control surface")                      # chosen together with one that is there
    assert len(z.marks) == 2
    rows = G.kinds(z)
    assert rows[-1][0] == "Body" and sum(len(r[2]) for r in rows) == len(m.F)


def test_any_face_can_be_any_kind_in_any_order():
    rng, m = np.random.default_rng(1), craft()
    m = replace(m, mirror=(0.0, 1.0, 0.0, 0.0))
    from rcsrange.stack import PARTS
    for k in range(60):
        f = rng.choice(len(m.F), rng.integers(1, len(m.F) if k % 7 == 0 else 12), replace=False)
        if k % 3 == 0:
            try:
                m = G.group(m, f)
            except ValueError as e:
                assert "already" in str(e)
        else:
            part = PARTS[rng.integers(len(PARTS))]
            m = G.mark(m, f, part)
            assert (G.part_of(m)[both_faces(m, f)] == part).all()
        assert m.face_stack.max() < len(m.stacks) and m.tags[:, 0].max() < len(m.groups) and m.tags[:, 1].max() < len(m.marks)
        assert all(g["parent"] < len(m.groups) and len(G.chain(m, i)) for i, g in enumerate(m.groups))
        assert sum(len(r[2]) for r in G.kinds(m)) == len(m.F)


def test_a_returned_patch_takes_the_body_beside_it():
    m = ball()
    c = m.V[m.F].mean(1)
    m = replace(m, stacks=[Stack("Top"), Stack("Tail")], face_stack=(c[:, 0] < -.3).astype(int))
    f = np.nonzero(c[:, 0] < -.9)[0]
    x = G.mark(G.mark(m, f, "Intake"), f, "Body")
    assert np.array_equal(x.face_stack, m.face_stack)


def test_a_cover_is_an_intake_alongside_other_intakes():
    m = new_shape(1, "Box").edited()
    _, n, _ = face_geometry(m.V, m.F)
    front, back, top = (np.nonzero(n @ np.array(d) > .9)[0] for d in ([1, 0, 0], [-1, 0, 0], [0, 0, 1]))
    m = G.mark(G.mark(m, front, "Intake cover"), back, "Exhaust")
    assert [f["kind"] for f in O.marked(m)] == ["Exhaust", "Intake"]
    m = G.mark(m, top, "Intake")
    assert {f["name"] for f in O.marked(m)} == {"Intake", "Intake cover", "Exhaust"}


# PARKED: tests for parked code (static aircraft scope); restore with the code they test.
# def test_a_cover_is_an_intake_alongside_other_intakes_with_thrust():
#     m = new_shape(1, "Box").edited()
#     _, n, _ = face_geometry(m.V, m.F)
#     front, back, top = (np.nonzero(n @ np.array(d) > .9)[0] for d in ([1, 0, 0], [-1, 0, 0], [0, 0, 1]))
#     m = G.mark(G.mark(m, front, "Intake cover"), back, "Exhaust")
#     result = thrust.balance(m)
#     assert [f["kind"] for f in O.marked(m)] == ["Exhaust", "Intake"]
#     assert result["rows"][0]["kind"] == "Exhaust" and result["rows"][0]["flow_used"] == pytest.approx(sum(x["flow"] for x in result["intakes"]))
#     assert result["force"][0] > 0
#     m = G.mark(m, top, "Intake")
#     marked = O.marked(m)
#     assert {f["name"] for f in marked} == {"Intake", "Intake cover", "Exhaust"}
#     assert len(thrust.balance(m)["intakes"]) == 2


# PARKED: tests for parked code (static aircraft scope); restore with the code they test.
# def test_thruster_flow_leaves_the_remainder_for_residual_exhaust():
#     m = new_shape(1, "Box").edited()
#     _, n, _ = face_geometry(m.V, m.F)
#     intake, exhaust = (np.nonzero(n @ np.array(d) > .9)[0] for d in ([1, 0, 0], [-1, 0, 0]))
#     m = G.mark(G.mark(m, intake, "Intake"), exhaust, "Exhaust")
#     port = O.new_feature("Thrust port", [0, 0, 0], [1, 0, 0], "Circle", .03, both=False)
#     result = thrust.balance(replace(m, features=[port]))
#     thruster = next(x for x in result["rows"] if x["kind"] == "Thrust port")
#     outlet = next(x for x in result["rows"] if x["kind"] == "Exhaust")
#     assert thruster["controllable"] and not outlet["controllable"]
#     assert thruster["flow_used"] > 0 and outlet["flow_used"] > 0
#     assert sum(x["flow_used"] for x in result["rows"]) == pytest.approx(sum(x["flow"] for x in result["intakes"]))
#     assert result["unrouted"] == pytest.approx(0)


def test_delete_faces_caps_the_hole_with_the_minimum_triangles():
    m = new_shape(1, "Box").edited()
    _, normals, _ = face_geometry(m.V, m.F)
    faces = np.nonzero(normals[:, 0] > .9)[0]
    assert len(faces) == 2
    result = delete_faces(m, faces)
    assert _whole(result.F) and len(result.F) == len(m.F)


@pytest.mark.parametrize("solid", [True, False])
def test_groups_and_marks_survive_edits_openings_and_saving(tmp_path, solid):
    m = new_shape(1, "Box")
    m = m if solid else m.edited()
    _, n, _ = face_geometry(m.V, m.F)
    front, side = np.nonzero(n[:, 0] > .9)[0], np.nonzero(n[:, 1] > .9)[0]
    m = G.group(G.group(G.mark(m, front, "Control surface"), front, "Nose"), np.r_[front, side], "Both")
    m = O.set_openings(m, [O.new_feature("Window", [0, 0, m.V[:, 2].max()], [0, 0, 1], "Circle", .05, .05)])
    m = O.through(m, lambda b, *_: refine(b, .05) if not b.cad else morph(b, np.arange(len(b.V)), [.1, 0, 0]))
    p = Project()
    p.models.append(m)
    p.save(tmp_path / "a.rcs")
    q = Project.load(tmp_path / "a.rcs").models[0]
    area = lambda x, on: face_geometry(x.V, x.F[on])[2].sum()
    for x in (m, q, O.scaled(q, 1.0)):
        assert bool(x.cad) == solid and [g["name"] for g in x.groups] == ["Nose", "Both"] and x.groups[0]["parent"] == 1
        assert np.isclose(area(x, G.part_of(x) == "Control surface"), .06) and np.isclose(area(x, G.members(x, 1)), .06 + 2 * .08)


def test_lighter_and_even_meshes_keep_the_borders():
    m = G.mark(ball(4), where(ball(4), lambda c: c[:, 2] > .8), "Control surface")
    a = face_geometry(m.V, m.F)[2][m.tags[:, 1] == 0].sum()
    for x in (S.simplify(m, .01).model, tidy(m, .2)):
        assert len(x.F) < len(m.F) and np.isclose(face_geometry(x.V, x.F)[2][x.tags[:, 1] == 0].sum(), a, rtol=.02)


# ---------------------------------------------------------------- one flat face

def test_faces_become_one_flat_face_and_the_mesh_stays_closed():
    m = ball(4)
    f = where(m, lambda c: c[:, 2] > .9)
    m = G.mark(G.group(m, f, "Cap"), f, "Control surface")
    x, tri, moved = G.merge(m, f)
    on = G.found(x, tri)
    _, n, a = face_geometry(x.V, x.F[on])
    assert _whole(x.F) and len(x.F) < len(m.F) and 0 < moved < .07 and np.ptp(n, axis=0).max() < 1e-9 and np.isclose(a.sum(), np.pi * (1 - .81), rtol=.05)
    assert set(on) == set(np.nonzero(G.members(x, 0))[0]) == set(np.nonzero(x.tags[:, 1] == 0)[0])
    assert abs(vol(x) / vol(m) - 1) < .002


def test_drawn_seam_divides_adjacent_faces_into_two_flat_sections():
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
    m = Model(1, "Square", V, np.array([[0, 1, 2], [0, 2, 3]]))
    edge = G.seam_edges(m, [0, 1], V[:, :2], [[0, 0], [1, 1]], .01)
    assert edge.tolist() == [[0, 2]]
    out, triangles, moved = G.divide_and_flatten(m, [0, 1], edge)
    assert len(triangles) == 2 and moved == pytest.approx(0)
    assert len(out.F) == 2 and np.allclose(face_geometry(out.V, out.F)[1], [0, 0, 1])


def test_seam_blend_follows_a_round_fillet_between_the_two_sections():
    """An L-shaped strip folded at x = z = 0. At a 90 degree turn the fillet's radius equals the blend width, its centre is at
    (w, y, w), and nodes at least w from the fold stay where they were."""
    prof = [(x, 0.0) for x in np.linspace(1, 0, 11)] + [(0.0, z) for z in np.linspace(.1, 1, 10)]
    V = np.array([[x, y, z] for x, z in prof for y in (0.0, 1.0)])
    F = np.array([f for i in range(len(prof) - 1) for f in ([2 * i, 2 * i + 2, 2 * i + 1], [2 * i + 1, 2 * i + 2, 2 * i + 3])])
    m = Model(1, "Fold", V, F)
    corner = 2 * 10                                    # the profile point at (0, 0)
    seam = np.array([[corner, corner + 1]])
    w = .3
    out, tri, moved = G.divide_and_flatten(m, np.arange(len(F)), seam, blend=w)
    assert len(out.F) == len(F) and len(tri) == len(F)
    near = np.minimum(V[:, 0], V[:, 2]) < 1e-12
    near &= np.maximum(V[:, 0], V[:, 2]) < w - 1e-9
    r = np.linalg.norm(out.V[near][:, [0, 2]] - [w, w], axis=1)
    assert r == pytest.approx(w)
    assert np.allclose(out.V[~near], V[~near])
    assert out.V[corner, [0, 2]] == pytest.approx([w * (1 - 1 / np.sqrt(2))] * 2)
    assert moved == pytest.approx(np.sqrt(2) * w * (1 - 1 / np.sqrt(2)))
    _, _, still = G.divide_and_flatten(m, np.arange(len(F)), seam)
    assert still == pytest.approx(0, abs=1e-12)        # without a blend the fold stays a sharp crease
    with pytest.raises(ValueError, match="greater than zero"):
        G.divide_and_flatten(m, np.arange(len(F)), seam, blend=0)


def test_merging_works_on_both_sides_and_across_the_middle():
    b = ball(4)
    m = replace(b, V=b.V + [0, .3, 0], mirror=(0.0, 1.0, 0.0, .3))
    for pick in (lambda c: c[:, 1] > 1.2, lambda c: c[:, 2] > .9):
        x, tri, _ = G.merge(m, where(m, pick))
        assert _whole(x.F) and find_symmetry(x)[1] < 1e-6 and len(G.found(x, tri)) and np.isclose(vol(x), vol(m), rtol=.005)


def test_what_cannot_be_one_face_is_refused():
    m = ball(2)
    with pytest.raises(ValueError, match="too many ways"):
        G.merge(m, np.arange(len(m.F)))
    f = where(m, lambda c: c[:, 2] > .7)
    with pytest.raises(ValueError, match="locked"):
        G.merge(replace(m, locked=np.ones(len(m.V), bool)), f)


def test_merging_on_rough_and_solid_shapes():
    t = trimesh.creation.box((1.0, .6, .3))
    for _ in range(4):
        t = t.subdivide()
    m = Model(1, "b", t.vertices + np.random.default_rng(0).normal(0, 2e-3, t.vertices.shape), t.faces)
    x, tri, _ = G.merge(m, np.nonzero(face_geometry(m.V, m.F)[1][:, 2] > .9)[0])
    assert _whole(x.F) and np.isclose(face_geometry(x.V, x.F[G.found(x, tri)])[2].sum(), .6, rtol=.02)
    s = new_shape(1, "Cylinder").edited()
    side = np.nonzero((face_geometry(s.V, s.F)[1][:, 0] > .9))[0]
    y, _, _ = G.merge(replace(s, mirror=None), side)
    assert y.cad is None and _whole(y.F) and np.isclose(vol(y), vol(s), rtol=.01)


# ---------------------------------------------------------------- the middle

@pytest.mark.parametrize("at", [0.0, .37])
def test_a_flat_centre_section_is_not_cut_away(at):
    """Rows of nodes run along both edges of the flat back, and none along the middle."""
    m = boxes(((4, .6, .5), (0, 0, 0)), ((1, 4, .1), (0, 0, 0)), ((.6, .1, .8), (-1.6, .9, .3)), ((.6, .1, .8), (-1.6, -.9, .3)), at=at)
    V = vol(m)
    plane, u = find_symmetry(m)
    assert np.allclose(plane, (0, 1, 0, at), atol=1e-6) and u < 1e-3
    for side in (1, -1):
        x = mirror_half(replace(m, mirror=plane), side)
        assert _whole(x.F) and np.isclose(vol(x), V, rtol=1e-9) and np.allclose(np.ptp(x.V, axis=0), np.ptp(m.V, axis=0))


def test_one_long_wing_does_not_pull_the_middle_aside():
    m = boxes(((4, .6, .5), (0, 0, 0)), ((1, 2, .1), (0, 1, 0)), ((1, 2.6, .1), (0, -1.3, 0)), ((.4, .1, .8), (-1.7, 0, .4)))
    plane, u = find_symmetry(m)
    assert np.allclose(plane, (0, 1, 0, 0), atol=1e-3) and u > .05


def test_faces_across_the_middle_are_cut_there_without_changing_the_shape():
    m = boxes(((4, .6, .5), (0, 0, 0)), ((1, 4, .1), (.1, 0, 0)), at=.2)
    x = split_at_mirror(replace(m, mirror=(0.0, 1.0, 0.0, .2)))
    h = x.V[x.F][..., 1] - .2
    assert len(x.F) > len(m.F) and _whole(x.F) and np.isclose(vol(x), vol(m), rtol=1e-12) and not ((h > 1e-9).any(1) & (h < -1e-9).any(1)).any()
    assert split_at_mirror(x) is x
