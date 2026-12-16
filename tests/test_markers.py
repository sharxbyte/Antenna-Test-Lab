import numpy as np
import pytest

from rcsrange import defence
from rcsrange.ui import markers


@pytest.mark.parametrize("shape", list(markers.SHAPES))
def test_markers_are_small_and_stand_on_the_ground(shape):
    V, F = markers.mesh(shape)
    assert len(F) < 800 and F.min() >= 0 and F.max() < len(V) and np.isfinite(V).all()
    lo, hi = V.min(0), V.max(0)
    if shape in ("airstrip", "plane"):                          # a strip lies flat, and a plane is drawn one unit long
        assert lo[2] >= 0 and np.abs(V[:, :2]).max() < 2.6
        return
    assert .5 < hi[2] - min(lo[2], 0) < 1.3 and np.abs(V[:, :2]).max() < .7
    assert volume(V, F) > 0                              # faces wound outward, so the shading is right


def volume(V, F):
    T = V[F]
    return np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() / 6


def test_parts_are_closed_and_wound_outward():
    assert volume(*markers.box([1, 2, 3], [.2, .4, .6], 30, 40)) == pytest.approx(.048)
    V, F = markers.tube([0, 0, 0], [1, 1, 1], .1, 64)
    assert volume(V, F) == pytest.approx(np.pi * .01 * np.sqrt(3), rel=.01)
    for shape in ("buoy", "antenna", "sonar"):
        assert volume(*markers.mesh(shape)) > 0


def test_each_weapon_gets_its_own_shape():
    S = defence.systems()
    assert markers.shape_for("radar") == "radar" and markers.shape_for("receiver") == "antenna" and markers.shape_for("sonar") == "sonar"
    assert markers.shape_for("defence", S["Patriarch (PAC-2 GEM)"]) == "sam" and markers.shape_for("defence", S["Singer"]) == "sam"
    assert markers.shape_for("defence", S["FalafelX and C-RAM (gun)"]) == "cannon" and markers.shape_for("defence", S["ZSU-23-4 Shilka"]) == "cannon"
    assert markers.shape_for("defence", S["OceanRam (Block 2 missile)"]) == "sam"
    assert all(markers.shape_for("defence", s) == "flak" for s in S.values() if s.kind == "flak") and defence.first("flak") in S
