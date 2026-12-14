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


def test_air_round_a_sphere_matches_the_exact_flow():
    """The air drawn round a body is the panel solution itself: past a sphere it is the textbook potential flow. A sign
    error here once drew the disturbance reversed, so lines ran into the nose and upstream (user's Reclaimer, 2026-12-14)."""
    R = .5
    V, F = trimesh.creation.icosphere(4, R).vertices, trimesh.creation.icosphere(4, R).faces
    q = W.Quick(W.prepare(np.asarray(V), np.asarray(F), 2400), .1)
    q.run(0.0, 0.0)
    f = W.QuickField(q, 0.0)
    d = np.random.default_rng(0).normal(size=(200, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    for k in (1.5, 3.0):
        r = d * k * R
        rr = np.linalg.norm(r, axis=1)
        U = f.U
        exact = U * (1 + R ** 3 / (2 * rr ** 3))[:, None] - 1.5 * R ** 3 * (r @ U)[:, None] * r / rr[:, None] ** 5
        for card in (False, True):
            err = np.linalg.norm(f.at(r, card=card)[0] - exact, axis=1) / np.linalg.norm(exact, axis=1)
            assert np.median(err) < .01


def test_air_moves_down_behind_a_lifting_wing_and_up_ahead_of_it():
    V, F = wing(section.naca("0012"), 3, 1)
    q = W.Quick(W.prepare(V, F, 1200), .3)
    assert q.run(6.0, 0.0).lift > .2
    f = W.QuickField(q, 6.0)
    lo, hi = V.min(0), V.max(0)
    y = np.linspace(.2, .8, 5) * (hi[1] - lo[1]) + lo[1]
    behind = np.c_[np.full(5, lo[0] - 1.0), y, np.zeros(5)]
    ahead = np.c_[np.full(5, hi[0] + .5), y, np.zeros(5)]
    assert (f.at(behind, card=False)[0][:, 2] - f.U[2]).mean() < -.01
    assert (f.at(ahead, card=False)[0][:, 2] - f.U[2]).mean() > 0
