"""Flat fill: a layer whose top is level, its typed thickness above the highest point of the relief below (ROADMAP §3)."""
from dataclasses import replace

import numpy as np
import pytest

from rcsrange.const import C0
from rcsrange.materials import Material, library
from rcsrange.model import new_shape
from rcsrange.project import Project
from rcsrange.stack import Layer, Stack, flat_response
from rcsrange.tile import interfaces, tile_table

F = 10e9
LAM = C0 / F


def pyramids(mat="L", t=4e-3):
    return Layer(mat, t, pattern="pyramids", depth=3e-3, repeats=1)


def lossy():
    return dict(library(), L=Material("L", [(F, 3, .05, 1, 0)], custom=True))


def test_flat_top_and_least_thickness():
    s = Stack(tile=.5 * LAM, layers=[pyramids(), Layer("L", 2e-3, flat=True)])
    z = interfaces(s)[0]
    assert np.ptp(z[2]) == pytest.approx(0, abs=1e-15)
    assert (z[2] - z[1]).min() == pytest.approx(2e-3, rel=1e-9)
    assert (z[2] - z[1]).max() == pytest.approx(2e-3 + np.ptp(z[1]), rel=1e-9)


def test_same_material_echo_equals_plain_layer():
    mats = lossy()
    s = Stack(tile=.5 * LAM, layers=[pyramids(), Layer("L", 2e-3, flat=True)])
    top = interfaces(s)[0][-1].max()
    t = tile_table(s, F, mats)
    plain = flat_response(Stack(layers=[Layer("L", top)]), F, t.theta[:20], mats)["r"]
    assert np.abs(t.r[0, :, :20] - plain).max() < .01


def test_flat_fill_is_saved(tmp_path):
    p = Project()
    s = Stack("Filled", tile=.02, layers=[pyramids("Nylon"), Layer("Nylon", 1e-3, flat=True)])
    p.models.append(replace(new_shape(1, "Box"), stacks=[s]))
    f = tmp_path / "x.rcsproj"
    p.save(f)
    q = Project.load(f)
    assert [l.flat for l in q.models[0].stacks[0].layers] == [False, True]
