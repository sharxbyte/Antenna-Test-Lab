"""Circular polarisation from the four linear returns (ROADMAP 0.4, default ARSR-4 radar): a sphere comes back in the
opposite sense only, a two-plate corner in the same sense."""
import numpy as np

from rcsrange.model import new_shape, refine
from rcsrange.rcs import Body, scatter, unit
from rcsrange.stack import Stack
from tests.test_patterns import corner


def test_one_bounce_turns_the_sense_and_two_keep_it():
    ball = Body.of(refine(new_shape(1, "Sphere"), .01))
    d = unit(np.array([1.0, .3, .2]))
    same, opp = (scatter(ball, 10e9, d, pol=p, bounces=False).sigma[0] for p in ("CS", "CO"))
    lin = scatter(ball, 10e9, d, pol="V", bounces=False).sigma[0]
    assert same < .01 * opp and abs(opp / lin - 1) < .05
    c = corner([Stack(), Stack()])
    d = unit(np.array([1.0, 0, 1.0]))                               # straight into the corner, its fold along y
    same, opp = (scatter(c, 10e9, d, pol=p).sigma[0] for p in ("CS", "CO"))
    assert opp < .05 * same
