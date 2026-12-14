"""The centre of gravity estimated from hollow wings and fins and a weighted fuselage (ROADMAP §9)."""
import numpy as np
import trimesh

from rcsrange import flight
from rcsrange import model as M
from rcsrange import section
from tests.aircraft import wing


def _model(V, F):
    return M.Model(1, "m", np.asarray(V, float), np.asarray(F, np.int64))


def _tube(length=10.0, radius=.8):
    t = trimesh.creation.cylinder(radius, length, sections=24)
    t.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))      # along x
    return np.asarray(t.vertices), np.asarray(t.faces)


def test_a_fuselage_has_its_weight_forward_of_its_middle():
    V, F = _tube()
    m = _model(V, F)
    c, kg, body = flight.mass_parts(m)
    assert body.all()
    assert np.isclose(kg.sum(), flight.FUSELAGE_KG_M2 * m.mesh().area)
    cg = flight.estimated_cg(m)
    nose, tail = c[:, 0].max(), c[:, 0].min()
    assert np.isclose(cg[0], nose - flight.FUSELAGE_CG * (nose - tail))
    assert cg[0] > flight.volume_centre(m)[0] + .5                        # uniform density put it in the middle
    assert abs(cg[1]) < 1e-9 and abs(cg[2]) < 1e-9


def test_a_wing_is_a_hollow_skin():
    V, F = wing(section.naca("0012"), 4, 2, taper=.4)
    m = _model(V, F)
    c, kg, body = flight.mass_parts(m)
    assert not body.any()
    a = m.mesh().area_faces
    assert np.isclose(kg.sum(), a.sum() * flight.WING_KG_M2 / 2, rtol=1e-3)      # a few corner faces at the tip may read as fin
    cg = flight.estimated_cg(m)
    assert np.allclose(cg, (a[:, None] * c).sum(0) / a.sum(), atol=1e-3)
    assert abs(cg[1]) < 1e-6


def test_aircraft_mixes_its_parts_and_fins_are_lighter():
    fV, fF = _tube(12, 1.5)
    wV, wF = wing(section.naca("0012"), 6, 2)
    wV = wV + [-3, 0, 0]                                                    # the wing's nose at x = -3, behind the middle
    pV = np.array([[0, -.01, 0], [1.5, -.01, 0], [1.5, .01, 0], [0, .01, 0], [0, -.01, 2], [1.5, -.01, 2], [1.5, .01, 2], [0, .01, 2.]])
    plate = trimesh.convex.convex_hull(pV)
    pV, pF = np.asarray(plate.vertices) + [-6, 0, 1.5], np.asarray(plate.faces)          # an upright fin on the tail
    V = np.vstack([fV, wV, pV])
    F = np.vstack([fF, wF + len(fV), pF + len(fV) + len(wV)])
    m = _model(V, F)
    c, kg, body = flight.mass_parts(m)
    a = m.mesh().area_faces
    fin = np.arange(len(F)) >= len(fF) + len(wF)
    side = fin & (np.abs(m.mesh().face_normals[:, 2]) < .3)
    assert body[:len(fF)].all() and not body[len(fF):].any()
    assert np.allclose(kg[side], a[side] * flight.TAIL_KG_M2 / 2)
    cg = flight.estimated_cg(m)
    tube = flight.estimated_cg(_model(fV, fF))
    assert cg[0] < tube[0]                                                  # the wing and fin behind pull it back


def test_open_meshes_get_an_estimate_too():
    V, F = wing(section.naca("0012"), 3, 1)
    open_ = _model(V, F[:-10])
    assert not open_.mesh().is_watertight
    assert flight.volume_centre(open_) is None
    assert flight.estimated_cg(open_) is not None
