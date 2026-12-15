"""Skin checks: faces that cross, faces turned round (ROADMAP 0.2, the Reclaimer item, parts b and c)."""
import numpy as np
import pytest
import trimesh

from rcsrange import skin


def test_two_triangles():
    T = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    through = np.array([[.2, .2, -1], [.3, .2, 1], [.2, .3, 1]], float)      # pierces T
    beside = through + [2, 0, 0]
    touching = np.array([[.2, .2, 0], [.3, .2, 1], [.2, .3, 1]], float)     # a corner on T, nothing through it
    edge_on = np.array([[.5, -1, 0], [.5, 2, 0], [.5, .5, 1]], float)       # lies across T's plane along a line, from above
    got = skin.crossing(np.array([T] * 4), np.array([through, beside, touching, edge_on]), 1e-12)
    assert got.tolist() == [True, False, False, False]
    # the symmetric case: one corner on the other's plane, the others on either side
    cross = np.array([[.2, .2, 0], [.6, .2, 1], [.2, .6, -1]], float)
    assert skin.crossing(np.array([T]), np.array([cross]), 1e-12).tolist() == [True]


@pytest.mark.parametrize("card", [False, True])
def test_a_clean_ball_has_no_crossings_and_two_balls_through_each_other_do(card):
    a = trimesh.creation.icosphere(4)
    assert len(skin.crossings(a.vertices, a.faces, card)) == 0
    b = a.copy()
    b.apply_translation([1.2, 0, 0])
    V = np.r_[a.vertices, b.vertices]
    F = np.r_[a.faces, b.faces + len(a.vertices)]
    bad = skin.crossings(V, F, card)
    assert len(bad) > 50
    assert np.array_equal(bad, skin.crossings(V, F, not card))           # the card and the processor find the same faces
    c = V[F[bad]].mean(1)
    assert np.abs(c[:, 0] - .6).max() < .25                                 # all along the circle where they meet


@pytest.mark.parametrize("card", [False, True])
def test_a_fold_pushed_through_the_far_side_is_found(card):
    a = trimesh.creation.icosphere(3)
    V = np.array(a.vertices)
    top = V[:, 2] > .9
    V[top, 2] -= 1.9                                                       # the cap pushed down through the bottom
    assert len(skin.crossings(V, a.faces, card)) > 0


def test_faces_turned_round_are_found():
    a = trimesh.creation.icosphere(3)
    F = np.array(a.faces)
    turn = np.array([5, 77, 300])
    F[turn] = F[turn][:, ::-1]
    assert skin.flipped(a.vertices, F, a.vertices, a.faces).tolist() == turn.tolist()
