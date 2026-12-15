"""Friction, heat of fast flight, growth, failures, and the echo of a warm model."""
from dataclasses import replace

import numpy as np
import pytest

from rcsrange import flight, hot, report, tunnel
from rcsrange import wind as W
from rcsrange.materials import AIR, PEC, Material, library
from rcsrange.model import new_shape
from rcsrange.project import Project
from rcsrange.rcs import Body, scatter
from rcsrange.section import naca
from rcsrange.simulate import run
from rcsrange.stack import Layer, Stack
from tests.aircraft import wing

LIB = library()
INCONEL = "Nickel alloy Inconel 718"
ALUMINA = "Alumina 99.5%"


def stuff(name, **k):
    """A made-up material: expansion, modulus and so on are the same at every temperature."""
    plain = {x: k.pop(x) for x in ("density", "heat_k", "heat_c", "emissivity") if x in k}
    return Material(name, [(1e10, 3.0, .01, 1.0, 0.0)], custom=True, thermal={a: [(None, b)] for a, b in k.items()}, **plain)


def box(stack, skin=INCONEL, thick=2e-3):
    m = new_shape(1, "Box")
    return replace(m, stacks=[stack], air=dict(skin=skin, skin_thick=thick))


# ---------------------------------------------------------------- friction

def test_friction_against_speed_roughness_and_warmth():
    low = W.skin(1e7, 0)
    assert low == pytest.approx(.455 / 7 ** 2.58)
    for mach, share in ((1, .916), (2, .744), (3, .583)):        # 1 / (1 + 0.144 M^2)^0.65, for a wall that takes no heat
        assert W.skin(1e7, mach) / low == pytest.approx(share, rel=.015)
    assert W.skin(1e7, 2, wall=250) > W.skin(1e7, 2) > W.skin(1e7, 2, wall=500)
    assert W.skin(1e9, 0, 1e-4) == pytest.approx((1.89 + 1.62 * 4) ** -2.5)      # fully rough: speed no longer matters
    assert W.skin(1e6, 0, 1e-7) == W.skin(1e6, 0)                                # too fine to feel
    f = hot.finishes()
    assert f["Polished metal"] < f["Bare sheet metal"] < f["Smooth paint"] < f["Camouflage paint"] < f["Sprayed paint"] == pytest.approx(3.05e-5, rel=.01)


def test_finish_changes_drag_and_friction_takes_lift():
    V, F = wing(naca("0012"), 3, 1)
    m = replace(new_shape(1, "Box"), V=V, F=F, face_stack=None, face_dir=None, opens=None, recipe=None, cad=None, locked=None)
    m.__post_init__()
    o = dict(mach=.5, alpha=4.0, beta=0.0, height=0.0, warmer=0.0, method="Quick", detail="Quick", curve=False)
    a, b = (tunnel.run(replace(m, stacks=[Stack(rough=hot.finishes()[k])]), o) for k in ("Polished metal", "Sprayed paint"))
    assert b["parts"]["friction"] > 1.15 * a["parts"]["friction"]
    assert a["friction"][0]["cf"][0] > a["friction"][0]["cf"][-1] and any("Friction takes away" in n for n in a["notes"])
    q = W.Quick(W.prepare(V, F, 1500), .2)
    share = q.run(4, re=3e6).lift / q.run(4, re=np.inf).lift
    assert .93 < share < .98 and q.run(4, re=3e5).lift < q.run(4, re=3e7).lift


# ---------------------------------------------------------------- heat

def test_skin_settles_where_heat_balances():
    air = W.atmosphere(11000)
    flat, nose = hot.Place(2.0, 0.0), hot.Place(2.0, 1.0)
    assert hot.settled(2, air, nose, 0) + 273.15 == pytest.approx(air.t * 1.8)                  # total temperature
    assert hot.settled(2, air, flat, 0) + 273.15 == pytest.approx(air.t * (1 + .8 * .71 ** (1 / 3)))
    cool = hot.settled(3, W.atmosphere(25000), flat, 0, .9)
    a = W.atmosphere(25000)
    t = cool + 273.15
    assert cool < hot.settled(3, a, flat, 0) - 20
    assert hot.transfer(3, a, flat, 0, t) * (hot.recovered(3, a) - t) == pytest.approx(.9 * hot.SIGMA * (t ** 4 - a.t ** 4), rel=1e-3)


def test_thin_wall_warms_exponentially_and_thick_ones_slower():
    x = stuff("X", density=8000, heat_k=400, heat_c=400)
    air, t = W.atmosphere(0), np.linspace(0, 400, 401)
    place = hot.Place(1.0, 0.0)
    p = [hot.Ply(x, 2e-3, -1)]
    T, lack = hot._soak(p, t, np.full(401, 1.0), [air] * 401, place, 0)
    top = hot.recovered(1.0, air) - 273.15
    h = hot.transfer(1.0, air, place, 0, .5 * (air.t + top + 273.15))
    want = top + (air.t - 273.15 - top) * np.exp(-h * t / (2e-3 * 8000 * 400))
    assert not lack and T[:, 0].mean(1) == pytest.approx(want, abs=1.5)
    thick, _ = hot._soak([hot.Ply(x, 2e-2, -1)], t, np.full(401, 1.0), [air] * 401, place, 0)
    assert thick[40].mean() < T[40].mean() - 10
    T, lack = hot._soak([hot.Ply(stuff("Y", density=8000), 2e-3, -1)], t, np.full(401, 1.0), [air] * 401, place, 0)
    assert lack == ["Y"] and T[1].mean() == pytest.approx(top, abs=.1)            # the worst case where heat values are missing


# ---------------------------------------------------------------- growth and failure

def test_growth_and_stress_of_two_layers():
    """A thin coat on a thick body follows it: stress E / (1 - v) x difference in growth."""
    body, coat = stuff("B", expansion=20, modulus=200, poisson=.3), stuff("C", expansion=5, modulus=70, poisson=.2)
    p = [hot.Ply(body, 1.0, -1), hot.Ply(coat, 1e-5, 0)]
    e, s, _ = hot.growth(p, [220.0, 220.0])
    assert e == pytest.approx(20e-6 * 200, rel=1e-4) and s[1][0] == pytest.approx(70e9 / .8 * 15e-6 * 200, rel=1e-4)
    e, s, _ = hot.growth([replace(p[0], thick=1e-3), replace(p[1], thick=1e-3)], [220.0, 120.0])
    assert s[0].mean() * 1e-3 + s[1].mean() * 1e-3 == pytest.approx(0, abs=1) and 5e-4 < e < 4e-3


def test_each_kind_of_failure():
    body = stuff("B", expansion=20, modulus=200, poisson=.3, limit=1500, **{"yield": 5000})
    coat = dict(expansion=5, modulus=70, poisson=.2, limit=1500)
    st = Stack("S", bond=1e9)
    pull = 70e3 / .8 * 15e-6 * 200                              # MPa at 220 degrees

    def kinds(x, stack=st, T=220.0, thick=1e-5):
        return {k for _, k, _, _ in hot.failures([hot.Ply(body, 1.0, -1), hot.Ply(x, thick, 0)], stack, [T, T])}
    assert kinds(stuff("C", strength=pull * 1.02, **coat)) == set() and kinds(stuff("C", strength=pull * .98, **coat)) == {"fracture"}
    assert kinds(stuff("C", strength=pull * .5, **coat), T=-100.0) == set()       # squeezed, not pulled
    assert kinds(stuff("C", **coat, **{"yield": pull * .98})) == {"yield"}
    assert kinds(stuff("C", strength=1e4, **{**coat, "limit": 200})) == {"limit"}
    assert kinds(stuff("C", strength=1e4, melt=210, soften=150, **coat)) == {"melt"}
    stored = (pull * 1e6) ** 2 / (70e9 / .8) * 1e-5
    assert kinds(stuff("C", strength=1e4, **coat), Stack(bond=stored * 1.02)) == set() and kinds(stuff("C", strength=1e4, **coat), Stack(bond=stored * .98)) == {"peel"}
    cold = hot.failures([hot.Ply(body, 1.0, -1), hot.Ply(stuff("C", strength=1e4, **coat), 1e-5, 0)], Stack(bond=1e-3), [-40.0, -40.0])
    assert cold[0][1] == "peel"                                 # cold air at height is enough for a weak bond
    rubber = stuff("R", expansion=300, elongation=1, limit=1500)
    assert kinds(rubber, T=-100.0) == {"fracture"} and kinds(rubber) == set()     # shrinks more than the body in the cold


def test_highest_speed_of_a_stack():
    m = box(Stack("Tiles", layers=[Layer(ALUMINA, 1e-3)], bond=1e6))
    x = hot.limits(m, 0, LIB, 11000)
    text, ok = hot.verdict(x)
    assert ok is False and x.first and "Holds" in text
    edge = x.ranges[-1][1]
    air = W.atmosphere(11000)
    place = hot.places(m)[0][0]
    plies, _ = hot.wall(m, m.stacks[0], LIB)
    fails = lambda v: hot.failures(plies, m.stacks[0], [hot.settled(v, air, place, hot.grain(m.stacks[0]))] * 2)
    assert not fails(edge - .01) and fails(edge + .01)
    f = x.first[0]
    assert f.mach == pytest.approx(edge, abs=.01) and f.speed == pytest.approx(f.mach * air.a) and f"{f.celsius:.0f} °C" in f.text()


def test_missing_values_are_never_called_safe():
    for s, skin in ((Stack("W", layers=[Layer("White oak", 1e-3)] if "White oak" in LIB else [Layer("Epoxy resin (EX-1522)", 1e-3)]), INCONEL), (Stack("Bare"), None)):
        x = hot.limits(box(s, skin), 0, LIB, 0)
        assert (x.lacking or x.notes) and hot.verdict(x)[1] is not True
    assert hot.verdict(hot.limits(box(Stack("Bare"), None), 0, LIB, 0))[1] is None


def test_failures_along_a_path_have_time_speed_and_temperature():
    p = Project()
    m = replace(box(Stack("Coat", layers=[Layer("PTFE", 1e-3)])), id=1)
    p.models.append(m)
    it = p.add_item("object", model=1)
    it.pos = [0.0, 0.0, 9000.0]
    it.path = dict(kind="waypoints", speed=0, course=0, climb=0, points=[[0, 20000, 9000, 200], [0, 220000, 9000, 1000]])
    fails, notes = hot.problems(it, m, LIB, 300.0)
    assert fails and all(0 < f.time <= 300 and np.isfinite([f.speed, f.celsius, f.mach]).all() for f in fails)
    worst = next(f for f in fails if f.kind in ("limit", "melt", "soften"))
    assert worst.time > 100 and worst.speed == pytest.approx(1000, rel=.01) and worst.celsius > 250         # after the slow leg, and not at once
    assert "s of flight" in worst.text() and not any("Missing" in n for n in notes)
    it.path["kind"] = "still"
    assert hot.problems(it, m, LIB, 300.0) == ([], [])


# ---------------------------------------------------------------- the echo

def test_warm_plate_echoes_more():
    """Straight on, a flat metal plate echoes with its area squared: the fourth power of its growth."""
    m = replace(new_shape(1, "Flat plate"), air=dict(skin=INCONEL, skin_thick=2e-3))
    s = hot.along(m, LIB, [0, 2000.0], [900.0, 900.0], [5000.0, 5000.0])
    warm, mats = hot.warm_model(m, s, 1, LIB)
    e = np.ptp(warm.V[:, 0]) / np.ptp(m.V[:, 0]) - 1
    T = float(s[0].mean[1, 0])
    assert e == pytest.approx(LIB[INCONEL].hot("expansion", T) * 1e-6 * (T - 20), rel=1e-6) and e > 2e-3
    look = lambda x: scatter(Body.of(x), 1e10, np.array([[0, 0, 1.0]]), mats=mats, edges=False, bounces=False).sigma[0]
    assert look(warm) / look(m) == pytest.approx((1 + e) ** 4, rel=1e-3)


def test_warm_layers_thicken_and_change_their_permittivity():
    m = box(Stack("Tiles", layers=[Layer(ALUMINA, 3e-3)], tile=.01))
    s = hot.along(m, LIB, [0, 3000.0], [950.0, 950.0], [8000.0, 8000.0])
    w, mats = hot.warm_model(m, s, 1, LIB)
    l = w.stacks[0].layers[0]
    assert l.material != ALUMINA and mats[l.material].props(1e10)[0].real > LIB[ALUMINA].props(1e10)[0].real
    assert 1 < l.thickness / 3e-3 < 1.01 and w.stacks[0].tile > .01
    assert hot.groups(m, hot.along(m, LIB, [0, 50.0], [50.0, 50.0], [0.0, 0.0]), .03) is None      # slow flight leaves the echo alone


def test_simulation_uses_the_warm_echo_and_lists_failures(tmp_path):
    p = Project()
    p.models.append(replace(box(Stack("Coat", layers=[Layer("PTFE", 2e-3)], rough=1e-5, bond=1000.0)), id=1))
    it = p.add_item("object", model=1)
    it.pos, it.path = [-20000.0, 5000.0, 8000.0], dict(kind="constant", speed=900.0, course=90.0, climb=0.0, points=[])
    p.add_item("radar")
    p.sim = dict(duration=60.0, samples=12)
    a = run(p)
    h = a["heat"][0]
    assert h["object"] == it.id and h["hottest"][-1] > 200 and h["failures"] and not any("undamaged" in w for w in a["warnings"])
    key = p.fingerprint()
    p.calc["heat"] = False
    b = run(p)
    assert not b["heat"] and not np.allclose(a["rows"][0]["sigma"], b["rows"][0]["sigma"], rtol=1e-3)
    p.calc["heat"] = True
    assert p.fingerprint() == key
    p.results["sim"] = dict(key=key, data=a)
    p.save(tmp_path / "x.rcs")
    q = Project.load(tmp_path / "x.rcs")
    s = q.models[0].stacks[0]
    assert (s.rough, s.bond, q.models[0].air["skin"]) == (1e-5, 1000.0, INCONEL) and q.fingerprint() == key
    assert q.results["sim"]["data"]["heat"][0]["failures"][0]["time"] > 0
    for m in (replace(p.models[0], air=dict(skin="Aluminium", skin_thick=2e-3)), replace(p.models[0], stacks=[replace(s, rough=2e-5)])):
        q.models = [m]
        assert q.fingerprint() != key


# ---------------------------------------------------------------- tables and the report

def test_temperature_table():
    x = LIB[INCONEL]
    assert x.hot("modulus", 600) < x.hot("modulus", 20) and x.hot("expansion", 600) > x.hot("expansion", 100) and x.known_to("modulus", 600)
    assert LIB["PTFE"].hot("nothing") is None and x.hot("limit") is None
    for m in LIB.values():
        for what, rows in m.thermal.items():
            assert what in m.thermal_source and all(np.isfinite(v) for _, v in rows), m.name
            assert all((t or 0) <= m.hot("melt") for t, _ in rows) if "melt" in m.thermal else True, (m.name, what)     # solid only
    c = Material.from_dict({**stuff("Z", expansion=7).to_dict()})
    assert c.hot("expansion", 400) == 7


def test_report_says_how_fast_it_may_fly(tmp_path):
    p = Project()
    p.models.append(box(Stack("Tiles", layers=[Layer(ALUMINA, 1e-3)], tile=.01)))
    r = report.make(p, 1, 1e10)
    assert [x["height"] for x in r["fast"]] == [0.0, 11000.0] and not any(x["missing"] for x in r["fast"])
    report.to_html(r, tmp_path / "r.html")
    report.to_csv(r, tmp_path / "r.csv")
    assert "Fast flight" in (tmp_path / "r.html").read_text("utf-8") and "first_failures" in (tmp_path / "r.csv").read_text("utf-8-sig")


def test_the_skin_is_aluminium_alloy_sheet_by_default():
    s = flight.settings(new_shape(1, "Box"))                # user, 2026-12-14: aluminium alloy, labelled "(default)"
    assert s["skin"] == flight.DEFAULT_SKIN == "Aluminium alloy 7039" and s["skin_thick"] == 2e-3
    plies, notes = hot.wall(new_shape(1, "Box"), Stack(), LIB)
    assert plies and AIR != PEC
