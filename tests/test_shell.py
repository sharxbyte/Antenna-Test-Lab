"""See-through shells with parts inside, both glues, and powder absorbers in both binders."""
import csv
from dataclasses import replace

import numpy as np
import pytest

from rcsrange import hot, rcs as R
from rcsrange.const import C0, data_dir
from rcsrange.materials import AIR, PEC, library
from rcsrange.model import Model, enclosed, new_shape, pieces, put_inside
from rcsrange.openings import outside
from rcsrange.project import Project
from rcsrange.rcs import Body, dbsm, direction, scatter
from rcsrange.stack import Layer, Stack, flat_response, preset_stacks

F = 10e9
BOARD = preset_stacks()["Cardboard shell, see-through (4 mm corrugated)"]
CARD = Stack("Cardboard", AIR, BOARD)


def block(x, y, z, stack=None, mid=1):
    return replace(new_shape(mid, "Box", length=x, width=y, height=z), stacks=[stack or Stack("Bare")]).edited()


def filled(shell=CARD, inner=None):
    return put_inside(block(.6, .5, .4, shell), inner or block(.2, .15, .1))


def test_parts_are_kept_apart():
    m = filled()
    assert len(np.unique(pieces(m))) == 2 and m.mesh().is_watertight
    assert [s.name for s in m.stacks] == ["Cardboard", "Bare"] and set(m.face_stack[enclosed(m)]) == {1}
    assert not enclosed(block(1, 1, 1)).any()
    b = outside(m)                                              # the wind meets the shell only
    assert len(b.F) == 12 and set(hot.places(m)) == {0} and not enclosed(b).any()


@pytest.mark.parametrize("d", [(0, 0), (31, 12), (90, 5)])
def test_metal_inside_cardboard_echoes_less_the_loss(d):
    """What the part inside adds is its own echo, less the loss of one sheet each way."""
    d, opt = direction(*d)[None], dict(edges=True, bounces=False)
    shell, inner = block(.6, .5, .4, CARD), block(.2, .15, .1)
    both, alone, bare = [scatter(Body.of(m), F, d, **opt) for m in (filled(), shell, inner)]
    n = np.abs(d[0])                                            # each side of the box in view, by the area of the inner part it covers
    a = n * [.15 * .1, .2 * .1, .2 * .15]
    lo, hi = [f(flat_response(CARD, F, np.arccos(np.minimum(n[n > 1e-6], 1)))["T"].mean(0)) for f in (np.min, np.max)]
    share = np.abs((both.field - alone.field) / bare.field)[0]
    assert lo - .01 <= share <= hi + .01 and share > .9, a
    assert any("see-through shell" in w for w in both.warnings) and not any("see-through shell" in w for w in alone.warnings)


def test_opaque_shells_still_hide_what_is_inside():
    d = direction([0, 20, 47, 90], [0, 10, 3, 5])
    for s in (Stack("Metal"), Stack("Foil", AIR, [Layer(PEC, 1e-4), *BOARD]), Stack("Backed", PEC, BOARD)):
        a, b = [scatter(Body.of(m), F, d, bounces=False).field for m in (filled(s), block(.6, .5, .4, s))]
        assert np.allclose(a, b, atol=1e-9)
    thin = Stack("Aluminium sheet", AIR, [Layer("Aluminium", 1e-3)])
    if "Aluminium" in library():
        a, b = [scatter(Body.of(m), F, d, bounces=False).field for m in (filled(thin), block(.6, .5, .4, thin))]
        assert np.allclose(a, b, atol=1e-9)


def test_a_part_outside_the_shell_is_counted_once():
    """A motor beside a cardboard wing: where nothing covers it, the shell takes nothing away and adds nothing."""
    m = block(.2, .15, .1)
    far = replace(m, V=m.V + [0, 2.0, 0])
    x = put_inside(block(.6, .5, .4, CARD), far)
    d = direction([0, 30], [0, 10])
    got = scatter(Body.of(x), F, d, bounces=False).field
    want = sum(scatter(Body.of(q), F, d, bounces=False).field for q in (block(.6, .5, .4, CARD), far))
    assert np.allclose(got, want, rtol=1e-6)


def test_two_sheets_take_twice_the_loss():
    shell = put_inside(block(.9, .8, .7, CARD), block(.6, .5, .4, replace(CARD, name="Second")))
    d = direction(0, 0)[None]
    one, two = filled(), put_inside(shell, block(.2, .15, .1))
    gain = [np.abs(scatter(Body.of(a), F, d, bounces=False).field - scatter(Body.of(b), F, d, bounces=False).field)[0]
            for a, b in ((one, block(.6, .5, .4, CARD)), (two, shell))]
    T = flat_response(CARD, F, 0.0)["T"].mean()
    assert gain[1] / gain[0] == pytest.approx(T, rel=1e-3)


def test_separate_emitter_bounces_and_graphics_card():
    m, d, e = filled(inner=block(.2, .15, .1)), direction([10, 35], [5, 8]), direction([40, 60], [5, 2])
    a = scatter(Body.of(m), F, d, e)
    b = scatter(Body.of(m), F, e, d)
    assert np.allclose(dbsm(a.sigma), dbsm(b.sigma), atol=3)    # the path works both ways
    assert np.allclose(dbsm(scatter(Body.of(m), F, d, e, gpu=True).sigma), dbsm(a.sigma), atol=1.5)


def test_every_direction_agrees_with_single_looks():
    from rcsrange.sphere import Echo
    p = Project()
    p.models.append(filled())
    b, d = Body.of(p.models[0]), direction([5, 40], [3, 20])
    assert np.allclose(dbsm(Echo(p, b, F, "V", None)(d)), dbsm(scatter(b, F, d, mats=p.mats(), gpu=p.use_gpu()).sigma), atol=1.5)
    assert R.has_hidden(b) and not R.has_hidden(Body.of(block(1, 1, 1)))


# ------------------------------------------------------------------------------ glue

def test_each_glue_can_be_chosen(tmp_path):
    epoxy, silicone = hot.glues()
    assert (epoxy.name, epoxy.high) == ("Supreme 10HT epoxy", 204) and (silicone.name, silicone.high) == ("DOWSIL 93-076 silicone", 260)
    m = replace(block(1, .5, .3, Stack("Coat", layers=[Layer("PTFE", 1e-3)])), air=dict(skin="Aluminium"))
    plies, _ = hot.wall(m, m.stacks[0], library())
    kinds = lambda T, **k: {x for _, x, _, _ in hot.failures(plies, replace(m.stacks[0], **k), [T] * len(plies))} & {"glue", "cold"}
    assert kinds(230, glue=epoxy.name) == {"glue"} and kinds(230, glue=silicone.name) == set() == kinds(230)
    assert kinds(-80, glue=silicone.name) == {"cold"} and kinds(-80, glue=epoxy.name) == set() == kinds(-80)
    each = hot.with_each_glue(m, 0, library())
    assert [g.name for g, _ in each] == [epoxy.name, silicone.name] and each[0][1].ranges[-1][1] <= each[1][1].ranges[-1][1]
    p = Project()
    p.models.append(replace(m, stacks=[replace(m.stacks[0], glue=silicone.name)]))
    key = p.fingerprint()
    p.save(tmp_path / "a.rcs")
    q = Project.load(tmp_path / "a.rcs")
    assert q.models[0].stacks[0].glue == silicone.name and q.fingerprint() == key
    q.models[0].stacks[0] = replace(q.models[0].stacks[0], glue=None)
    assert q.fingerprint() != key


# ------------------------------------------------------------------------------ binders

def test_every_powder_absorber_comes_in_both_binders():
    lib = library()
    iron = [n for n in lib if n.startswith("Carbonyl iron")]
    oxide = [n for n in lib if n.startswith("Black iron oxide")]
    for names in (iron, oxide):
        assert sum("silicone" in n for n in names) == sum("epoxy" in n.split(",")[0] for n in names) == len(names) / 2
    made = [n for n in iron + oxide if lib[n].status == "estimated"]
    assert len(made) == 5 and all("Estimated here" in lib[n].source and lib[n].water != "not rated" and "limit" in lib[n].thermal for n in made)


def test_the_binder_swap_follows_its_rule():
    """Lichtenecker's law at the same share of powder by volume: the powder's own value cancels, and the magnetism stays."""
    lib = library()
    share = lambda powder, rho, rest, rho2: powder / rho / (powder / rho + rest / rho2)
    plain, resin, filled_resin = 2.6 - .05j, 3 - .051j, 5.22 - .10j
    for new, old, ratio, v in [(f"Carbonyl iron in epoxy, as much iron as the {k}% rubber", f"Carbonyl iron in silicone rubber, {k}% iron by mass", resin / plain,
                                share(k, 7.8, 100 - k, 1.28)) for k in (50, 60, 70)] + \
            [(f"Black iron oxide powder in silicone rubber, as much powder as the {k}% epoxy", f"Black iron oxide powder in epoxy, {k}% powder to epoxy by mass",
              plain / filled_resin, share(k, 5.17, 100, 2.2)) for k in (27, 60)]:
        for f in (7e9, 10e9, 18e9):
            (e, u, _), (e0, u0, _) = lib[new].props(f), lib[old].props(f)
            assert u == u0 and e == pytest.approx(e0 * ratio ** (1 - v), rel=2e-3)
