"""Front of an imported shape, by the user's rules (2026-12-14): a delta is a jet, point first; wings with a tail have
the tail at the back; no wings is a vehicle, its more tapered end first; anything unclear is imported with a guess
the user is asked to keep or change."""
import numpy as np
import trimesh

from rcsrange import model as M
from tests.aircraft import delta


def _join(*meshes):
    m = trimesh.util.concatenate(meshes)
    return np.asarray(m.vertices), np.asarray(m.faces)


def _box(size, at):
    return trimesh.creation.box(size, trimesh.transformations.translation_matrix(at))


def car(up_axis=2):
    """A plain car: body on four wheels, the bonnet (front, +x) lower than the boot, the cabin between."""
    parts = [_box((4.6, 1.8, .6), (0, 0, .65)), _box((2.2, 1.6, .55), (-.3, 0, 1.2)), _box((1.0, 1.8, .2), (-1.8, 0, 1.0))]
    for x in (-1.4, 1.4):
        for y in (-.8, .8):
            w = trimesh.creation.cylinder(.33, .22, sections=24)
            w.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0)))
            w.apply_translation((x, y, .33))
            parts.append(w)
    V, F = _join(*parts)
    if up_axis == 1:                                                    # stored lying on its side, y up, as the F-150's file is
        V = V @ trimesh.transformations.rotation_matrix(-np.pi / 2, (1, 0, 0))[:3, :3].T
    return V, F


def light_plane():
    """Straight wings forward, tailplane and fin at the back (-x), nose at +x."""
    return _join(_box((8, 1, 1.2), (0, 0, 0)), _box((1.5, 11, .15), (1.5, 0, .5)),
                 _box((1, 3.4, .1), (-3.5, 0, .3)), _box((1, .1, 1.4), (-3.5, 0, 1.2)))


def test_a_ball_has_no_front():
    t = trimesh.creation.icosphere(4)
    h = M.heading(t.vertices, t.faces)
    assert h.kind == "none" and h.front is None and h.sure


def test_a_delta_is_a_jet_point_first():
    V, F = delta(60, .1, 8)                                             # point at +x
    for s in (1, -1):
        h = M.heading(V * (s, 1, 1), F if s > 0 else F[:, ::-1])
        assert h.kind == "jet" and h.sure and np.allclose(h.front, (s, 0, 0))


def test_a_winged_craft_has_its_tail_at_the_back():
    V, F = light_plane()
    for s in (1, -1):
        h = M.heading(V * (s, 1, 1), F if s > 0 else F[:, ::-1])
        assert h.kind == "aircraft" and h.sure and np.allclose(h.front, (s, 0, 0))


def test_a_car_stands_on_its_wheels_with_the_tapered_end_first():
    for up_axis in (2, 1):
        h = M.heading(*car(up_axis))
        assert h.kind == "vehicle"
        assert np.allclose(h.front, (1, 0, 0))
        assert np.allclose(h.up, (0, 0, 1) if up_axis == 2 else (0, 1, 0))


def test_an_unclear_front_is_imported_with_a_guess_to_check(tmp_path):
    V, F = _join(_box((4, 1.8, 1.5), (0, 0, 0)), _box((1, .6, .3), (0, .5, .9)))    # no wings, both ends alike
    h = M.heading(V, F)
    assert h.front is not None and not h.sure
    trimesh.Trimesh(V, F).export(tmp_path / "block.stl")
    _, warn = M.import_model(1, tmp_path / "block.stl", "m")
    assert any(isinstance(w, M.FrontUnsure) for w in warn)


def test_an_import_on_its_side_is_stood_on_its_wheels(tmp_path):
    trimesh.Trimesh(*car(up_axis=1)).export(tmp_path / "car.stl")
    m, _ = M.import_model(1, tmp_path / "car.stl", "m")
    s = np.ptp(m.V, axis=0)
    assert s[2] < 2 and s[0] > 4                                        # long along x, low along z
