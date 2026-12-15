"""Radar Profile reference shapes (ROADMAP 0.4), at the default radar's frequency (ARSR-4, L-band) and at 10 GHz.
Physical-optics formulas: sphere pi r^2, flat plate broadside 4 pi A^2 / lambda^2 (a cube face is that plate).
Knott, Shaeffer and Tuley, Radar Cross Section, 2nd ed., 2004, Table 5.1 (page to confirm)."""
import numpy as np
import pytest
import trimesh

from rcsrange import sphere as S
from rcsrange.const import C0
from rcsrange.model import Model, new_shape
from rcsrange.project import Project, presets
from rcsrange.rcs import Body, dbsm, scatter

ARSR = next(p for p in presets() if p["kind"] == "radar")
FREQS = [(ARSR["f_min"] + ARSR["f_max"]) / 2, 10e9]


@pytest.mark.parametrize("f, r", [(FREQS[0], .6), (FREQS[1], .2)])            # ka 16 and 42: past the resonance region
def test_the_sphere_pattern_is_a_sphere(f, r):
    t = trimesh.creation.icosphere(5, radius=r)
    p = Project()
    p.models.append(Model(p.new_id(), "ball", np.asarray(t.vertices), np.asarray(t.faces)))
    res = S.all_directions(p, p.models[0].id, f, points=600)
    v = S.level(res, res["sigma"]) - dbsm(np.pi * r * r)
    assert np.abs(v).max() < .5


@pytest.mark.parametrize("f", FREQS)
@pytest.mark.parametrize("kind, side", [("Box", .5), ("Flat plate", 1.0)])
def test_broadside_peaks_match_the_formula(f, kind, side):
    m = new_shape(1, kind, **(dict(length=side, width=side, height=side) if kind == "Box" else dict(length=side, width=side)))
    look = [[1.0, 0, 0]] if kind == "Box" else [[0, 0, 1.0]]
    s = scatter(Body.of(m), f, np.array(look), pol="V").sigma[0]
    assert dbsm(s) == pytest.approx(dbsm(4 * np.pi * side ** 4 / (C0 / f) ** 2), abs=.5)
