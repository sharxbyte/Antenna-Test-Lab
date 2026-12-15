"""What made large and print models slow or wrong (user, 2026-12-14): the Reclaimer of 3.75 million faces, the Cessna 172."""
import numpy as np

from rcsrange import chamber, gpu, section
from rcsrange import wind as W
from rcsrange.rcs import Body, direction, scatter
from tests.aircraft import jet, wing


def test_empty_boxes_of_the_ray_tree_are_out_of_reach():
    """With infinite sides every ray entered every one of them: 6 s a direction on the Reclaimer, now 0.1 s."""
    lo, hi, _, ids, _ = gpu._tree(Body.of(jet()).t)
    assert (ids < 0).any() and np.isfinite(lo).all() and np.isfinite(hi).all()
    assert (lo[-1] if ids[-1] < 0 else np.full(3, 1e18)).min() > 1e17


def test_the_room_map_equals_one_direction_at_a_time():
    m = jet()
    body = Body.of(m)
    body.kept = {}
    r = chamber.field_map(m, m.stacks, 3e9, 20.0, (100, 100, 100), n=9, step=40.0, bounces=True, gpu=True, body=body)
    one = [scatter(body, 3e9, direction(20.0, 0), direction(20.0 + a, 0), stacks=m.stacks, gpu=True).sigma[0] for a in r["sigma_az"]]
    assert np.allclose(r["sigma"], one, rtol=.02, atol=1e-3 * max(one))


def test_cuts_equal_the_slice_of_every_triangle():
    V, F = wing(section.naca("0012"), 3, 1)
    at = np.linspace(-1.4, 1.4, 9)
    cut = W._cutter(V[F], at)
    for i, y in enumerate(at):
        assert np.array_equal(cut(i), W._slice(V[F], y))


def test_a_folded_patch_does_not_spoil_the_lift():
    """Where the Cessna's lighter surface folded over itself, the equations were near unsolvable and lift fell with angle."""
    V, F = wing(section.naca("0012"), 3, 1)
    V2, F2 = np.vstack([V, V + [0, 0, .6]]), np.vstack([F, F + len(V)])
    b = W.prepare(V2, F2, 1200)
    sheet = np.array([[-.4, .2, .3], [-.5, .2, .3], [-.4, .3, .3]])       # two faces back to back, with no inside
    n = len(b.V)
    from dataclasses import replace
    k = len(b.F)
    bad = replace(b, V=np.vstack([b.V, sheet]), F=np.vstack([b.F, [[n, n + 1, n + 2], [n, n + 2, n + 1]]]), src=np.r_[b.src, 0, 0],
                  group=np.arange(k + 2))
    q = W.Quick(bad, .2)
    assert q.folded[-2:].all()
    got = [q.run(a, re=np.inf).lift for a in (0, 4, 8)]
    want = [W.Quick(b, .2).run(a, re=np.inf).lift for a in (0, 4, 8)]
    assert got[0] < got[1] < got[2] and np.allclose(got, want, atol=.03)
