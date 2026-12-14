"""The quick method's air on the graphics card, and the wake carried across a body between two wing roots."""
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh

from rcsrange import fieldcl, section, tunnel
from rcsrange import wind as W
from tests.aircraft import wing


def test_card_sums_the_same_air_as_numpy():
    assert fieldcl.available()                                           # this machine has an OpenCL card: never skipped
    V, F = wing(section.naca("0012"), 3, 1)
    f = W.QuickField(W.Quick(W.prepare(V, F, 1200), .3), 5.0)
    X = np.random.default_rng(1).uniform(V.min(0) - .5, V.max(0) + .5, (300, 3))
    a, g = f.at(X, card=False), f.at(X, card=True)
    assert np.abs(a[0] - g[0]).max() < 1e-6 and (a[3] == g[3]).all()
    lines = tunnel.field_lines(W.prepare(V, F, 1200), f, 5.0, 0.0)
    assert len(lines["count"]) > 10 and min(lines["count"]) > 20                  # paths that run on past the wing


def test_wake_bridges_a_body_between_wing_roots_but_not_open_air():
    box = trimesh.creation.box((4, 2, 1)).subdivide().subdivide().subdivide()
    V = np.r_[box.vertices, [[0, -4, 0], [0, -1, 0], [0, 1, 0], [0, 4, 0]]]
    n = len(box.vertices)
    fn = np.r_[box.face_normals, [[0, 0, 1], [0, 0, -1]]]
    up, down = len(box.faces), len(box.faces) + 1
    tails = np.array([[n, n + 1, up, down], [n + 2, n + 3, up, down]])   # two wings, roots on the sides of the box, which runs on behind
    b = SimpleNamespace(V=V, F=np.asarray(box.faces), tails=tails)
    strips, mix, far = W.wake_strips(b, fn)
    assert len(strips) == 3                                              # one bridge, root to root; the tips stay apart
    assert far[2, :, 1] == pytest.approx([-1, 1]) and far[2, :, 2] == pytest.approx([0, 0])
    assert strips[2, 0, 2] < -.5                                         # the near wake passes under the body
    assert mix[2] == pytest.approx([.5, .5])                              # half of each root's jump
