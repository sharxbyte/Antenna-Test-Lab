"""Air through intake and exhaust passages in the Wind Tunnel: an empty, unpowered duct."""
import numpy as np
import pytest

from rcsrange import ducts, flow, tunnel
from rcsrange import wind as W
from rcsrange.model import Model, polygon_prism
from rcsrange.stack import Stack
from tests.aircraft import jet

O = dict(mach=.3, alpha=4.0, beta=0.0, height=0.0, warmer=0.0, method="Quick", detail="Quick", curve=False)
SEA = W.atmosphere(0)


def tube(a_in=.2, a_out=.2):
    """A straight duct along x: in at the nose, out at the tail."""
    return ducts.Passages([ducts.Mouth("In", False, np.array([0]), a_in, a_in, np.array([1.0, 0, 0]), np.array([1.0, 0, 0])),
                           ducts.Mouth("Out", True, np.array([1]), a_out, a_out, np.array([-1.0, 0, 0]), np.array([-1.0, 0, 0]))])


@pytest.mark.parametrize("rule", ["speed", "lossless"])
@pytest.mark.parametrize("mach", [.3, 2.0, 6.7])
def test_straight_duct_passes_the_air_at_its_speed_and_takes_nothing(rule, mach):
    """Equal mouths: in and out at the aircraft's speed and the free pressure, so the duct adds no drag."""
    s = ducts.solve(tube(), SEA, mach, 10.0, np.zeros(3), 1.0, rule)
    assert [r["blow"] for r in s.per_mouth] == pytest.approx([-1, 1], rel=1e-6)
    assert [r["cp"] for r in s.per_mouth] == pytest.approx([0, 0], abs=1e-6)
    assert [r["mach"] for r in s.per_mouth] == pytest.approx([mach, mach], rel=1e-6)
    assert np.allclose(s.force, 0, atol=1e-9) and np.allclose(s.moment, 0, atol=1e-9)
    assert s.flow == pytest.approx(SEA.rho * mach * SEA.a * .2, rel=1e-6)


def test_no_wind_no_air_through_the_ducts():
    for rule in ("speed", "lossless"):
        s = ducts.solve(tube(), SEA, 0.0, 10.0, np.zeros(3), 1.0, rule)
        assert s.flow == 0 and not s.force.any() and all(r["blow"] == 0 for r in s.per_mouth)
        assert ducts.notes(tube(), s) == ["With no wind, no air passes through the intakes and exhausts"]


def test_unequal_mouths_keep_what_goes_in_equal_to_what_comes_out():
    p = tube(.2, .4)
    s = ducts.solve(p, SEA, .3, 10.0, np.zeros(3), 1.0, "speed")
    assert s.per_mouth[1]["blow"] * .4 == pytest.approx(-s.per_mouth[0]["blow"] * .2)
    assert s.per_mouth[0]["push"] == pytest.approx(s.per_mouth[1]["push"] * 2)        # the same air, at the same speed, on twice the lid
    assert any("0.4 times" not in n and "times the intakes'" in n for n in ducts.notes(p, s))


def test_lossless_duct_is_limited_by_its_narrowest_part():
    """Static aerodynamics: total pressure is kept, so a narrow exit slows the air at the intake, which then sees more pressure."""
    s = ducts.solve(tube(.2, .1), SEA, .5, 10.0, np.zeros(3), 1.0, "lossless")
    assert s.limit == "exits" and s.flow == pytest.approx(SEA.rho * .5 * SEA.a * .1, rel=1e-9)
    assert s.per_mouth[0]["mach"] < .5 and s.per_mouth[0]["cp"] > 0 and s.per_mouth[1]["mach"] == pytest.approx(.5)
    air = W.atmosphere(10000)
    fast = ducts.solve(tube(.2, 1.0), air, 2.0, 10.0, np.zeros(3), 1.0, "lossless")
    assert fast.limit == "air caught by the intakes" and fast.per_mouth[0]["mach"] == pytest.approx(2.0, rel=1e-6)
    choke = ducts.solve(tube(.05, 1.0), SEA, .9, 10.0, np.zeros(3), 1.0, "lossless")
    assert choke.limit in ("intakes choked", "exits")


def test_no_way_out_keeps_the_passages_closed():
    p = ducts.Passages(tube().mouths[:1])
    s = ducts.solve(p, SEA, .3, 10.0, np.zeros(3), 1.0)
    assert not p.open and s.flow == 0 and not s.force.any()
    assert "no way for the air to leave" in ducts.notes(p, s)[0]


def test_mouths_are_drawn_on_the_body_the_air_sees():
    m = jet()
    V, F, p = ducts.outside(m)
    assert [(x.name, x.out) for x in p.mouths] == [("Intake", False), ("Thrust port", True)]
    for x, f in zip(p.mouths, m.features):
        assert x.lid == pytest.approx(f["wide"] * f["high"], rel=.02) and x.area == pytest.approx(f["wide"] * f["high"], rel=.02)
    assert W.closed(V, F) is None and np.array_equal(tunnel.outside(m)[1], F)
    lid = p.code(len(F)) >= 0
    assert lid.sum() == sum(len(x.faces) for x in p.mouths)


def test_quick_method_blows_through_the_passages_and_counts_their_force():
    m = jet()
    shut, open_ = tunnel.run(m, dict(O, through=False)), tunnel.run(m, O)
    assert "duct" in open_["parts"] and "duct" not in shut["parts"]
    assert any("as through an empty duct" in n for n in open_["notes"])
    assert any("closed over for this run" in n for n in shut["notes"])
    assert open_["lift"] < shut["lift"]                       # on this model both mouths face up: the air in and the jet out push down
    V, F, p = ducts.outside(m)
    b, _ = tunnel.through(W.prepare(V, F, W.PANELS["Quick"]), p, SEA, .3, quick=True)
    _, _, a = W.geometry(b.V, b.F)
    assert b.lid.any() and (b.blow < 0).any() and (b.blow > 0).any()
    assert abs((b.blow * a).sum()) < .02 * np.abs(b.blow * a).sum()            # what goes in comes out


def test_stability_uses_the_passages_too():
    m = jet()
    on, off = tunnel.fly(m, O), tunnel.fly(m, dict(O, through=False))
    assert on["lift"] != pytest.approx(off["lift"], rel=1e-3)
    assert any("as through an empty duct" in n for n in on["notes"])


def test_detailed_method_blows_through_the_passages():
    """On this jet the exhaust blows straight up into the passing air. A jet across a crossflow sheds vortices, and so does
    this thick delta with the passages closed: its lift swings by 2 to 5% however long it runs (9,000 steps at 4.6 million
    cells, 2026-12-15), so either run may say it is unsteady. The lift must still be clearly lower with the passages open,
    as the air in and the jet out both push down."""
    m = jet()
    o = dict(O, mach=.5, method="Detailed")
    V, F, p = ducts.outside(m)
    b, _ = tunnel.through(tunnel.whole(V, F), p, SEA, .5)
    box = flow.make_box(b, 2.5e6, .5)
    assert (box.vn > 0).any() and (box.vn < 0).any()
    assert np.abs(box.vn).max() == pytest.approx(.5 * np.abs(b.blow).max(), rel=1e-5)
    on, off = tunnel.run(m, o), tunnel.run(m, dict(o, through=False))
    assert off["lift"] == pytest.approx(.147, abs=.012)          # the mean of the long run, and its swing
    assert on["lift"] < off["lift"] - .02 and "duct" in on["parts"]


def nacelle():
    """A 2 m tube, 0.6 m across, along x: the front cap marked as an intake, the rear cap as an exhaust."""
    V, F = polygon_prism(48, .3, 2.0)
    V = V @ np.array([[0, 0, -1.0], [0, 1, 0], [1, 0, 0]]).T
    _, n, _ = W.geometry(V, F)
    fs = np.where(n[:, 0] > .99, 1, np.where(n[:, 0] < -.99, 2, 0))
    return Model(1, "Nacelle", V, F, face_stack=fs, stacks=[Stack("Skin"), Stack("In", part="Intake"), Stack("Out", part="Exhaust")])


def test_flow_through_nacelle_loses_its_blunt_ends():
    """The textbook wind-tunnel case. Closed, the tube has a blunt front and base: high drag, and a wake that never
    settles, reported as its mean. Open, with air through it at the wind's speed, only friction is left and the air settles."""
    m = nacelle()
    assert [(x.name, x.out) for x in ducts.outside(m)[2].mouths] == [("In", False), ("Out", True)]
    o = dict(O, mach=.5, alpha=2.0, method="Detailed")
    on, off = tunnel.run(m, o), tunnel.run(m, dict(o, through=False))
    assert on["drag"] < .1 * off["drag"] and on["parts"]["pressure"] < .2 * on["parts"]["friction"] + .002
    assert not any("never settled" in n for n in on["notes"])
    assert any("never settled" in n and "mean over the last 800 steps" in n for n in off["notes"])
