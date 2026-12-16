"""Airflow, thrust and flight against measurements, theory and worked examples."""
import csv

import numpy as np
import pytest
from scipy.optimize import brentq

from rcsrange import flight, flow, section, thrust, tunnel
from rcsrange import wind as W
from rcsrange.const import data_dir
from rcsrange.model import Model, new_shape
from rcsrange.project import Project
from rcsrange.simulate import Cancelled
from tests.aircraft import delta, jet, wedge, wing

SEA = W.atmosphere(0)
O = dict(mach=.3, alpha=4.0, beta=0.0, height=0.0, warmer=0.0, method="Quick", detail="Quick", curve=False)


def measured(name):
    with open(data_dir() / "aircraft" / "wind_checks" / name, encoding="utf-8") as f:
        return [{k: float(v) if v.replace(".", "").replace("-", "").replace("e", "").isdigit() else v for k, v in r.items()} for r in csv.DictReader(f)]


# ---------------------------------------------------------------- air and sections

def test_standard_air():
    """US Standard Atmosphere 1976 at sea level and 11 km (geometric height)."""
    assert (SEA.p, SEA.t) == pytest.approx((101325, 288.15)) and SEA.rho == pytest.approx(1.225, rel=1e-3) and SEA.a == pytest.approx(340.29, rel=1e-3)
    a = W.atmosphere(11000)
    assert a.t == pytest.approx(216.774, abs=.01) and a.p == pytest.approx(22700, rel=1e-3)
    assert W.atmosphere(0, 15).rho < SEA.rho


def test_naca_0012_matches_the_langley_tunnel():
    """Ladson, NASA TM 4074: lift to 11 percent up to 10 degrees, drag to 8 percent at 0, stall within 3 degrees."""
    P = section.naca("0012")
    r = section.polar(P, 6e6, .15, 0, 20, 1, tripped=True)
    rows = [x for x in measured("naca0012_ladson.csv") if 1 < x["alpha_deg"] < 11]
    assert len(rows) > 5
    for x in rows:
        assert np.interp(x["alpha_deg"], r["alpha"], r["cl"]) == pytest.approx(x["cl"], rel=.11, abs=.03)   # their wing gave -0.013 at 0 degrees
    assert r["cd"][0] == pytest.approx(.0081, rel=.08)
    assert abs(r["cl"][0]) < 1e-6 and 13 <= r["stall"][0] <= 18 and r["stall"][1] == pytest.approx(1.6, rel=.12)
    free = section.polar(P, 6e6, .15, 0, 2, 1)
    assert free["cd"][0] < .85 * r["cd"][0]                      # smooth flow at the nose has less friction


def test_section_files_and_cuts(tmp_path):
    P = section.naca("2412")
    f = tmp_path / "s.dat"
    f.write_text("NACA 2412\n" + "\n".join(f"{x:.6f} {y:.6f}" for x, y in P))
    assert section.read(f) == pytest.approx(section.normal(P), abs=.01)
    Q, chord, n = section.cut(*wing(section.naca("0012"), 3, 1.5), .4)
    assert chord == pytest.approx(1.5, rel=1e-3) and Q[:, 1].max() == pytest.approx(.06, abs=.002) and n == 1
    assert section.nose_radius(section.naca("0012")) == pytest.approx(.0158, rel=.15)        # 1.1019 t^2
    with pytest.raises(ValueError):
        section.naca("banana")


# ---------------------------------------------------------------- quick method

def test_quick_sphere_and_wing_follow_theory():
    m = new_shape(1, "Sphere")
    b = W.prepare(m.V, m.F, 2000)
    r = W.Quick(b, 0.0).run(0, re=1e6)
    assert np.linalg.norm(r.flow, axis=1).max() == pytest.approx(1.5, rel=.03)
    V, F = wing(section.naca("0012"), 3, 1)
    q = W.Quick(W.prepare(V, F, 2400), .05)
    lift = [q.run(a, re=np.inf).lift for a in (0, 4)]            # the theory has no friction
    slope = 2 * np.pi * 6 / (2 + np.sqrt(4 + 36))                # Helmbold's formula, aspect ratio 6
    assert abs(lift[0]) < 1e-3 and lift[1] / np.radians(4) == pytest.approx(slope, rel=.06)


def test_no_wind_no_force():
    """Even pressure on a closed body pushes it nowhere."""
    V, F = tunnel.outside(jet())
    _, n, a = W.geometry(V, F)
    assert np.abs(a @ n).max() < 1e-9 * a.sum()
    r = tunnel.run(jet(), dict(O, alpha=0.0, through=False))      # closed over: the jet's passages would push it down
    assert r["q"] > 0 and abs(r["lift"]) < 1e-3 and abs(r["side"]) < 1e-3
    still = tunnel.run(jet(), dict(O, mach=0.0))
    assert still["q"] == 0 and np.isfinite(still["lift"]) and still["parts"]["duct"] == 0
    assert "With no wind, no air passes through the intakes and exhausts" in still["notes"]


def test_delta_wing_matches_nasa():
    """65 degree delta at Mach 0.4, NASA TM-4645: the quick method within 0.08 at every angle."""
    V, F = delta()
    q = W.Quick(W.prepare(V, F, 2400), .4)
    for x in measured("delta65_normal_force.csv"):
        if x["alpha_deg"] < 25:
            assert q.run(x["alpha_deg"], re=6e6).force[2] == pytest.approx(x["cn"], abs=.085), x


def test_controls_sideslip_and_mirror():
    b = W.prepare(*wing(section.naca("0012"), 3, 1), 1500)
    q = W.Quick(b, .2)
    flap = W.Control("Flap", .1, .9, .25, 10.0)
    r0, r1 = q.run(2, re=3e6), q.run(2, 0, [flap], 3e6)
    assert r1.lift > r0.lift + .2 and r1.pitch < r0.pitch
    roll = q.run(2, 0, [W.Control("Aileron", .5, .9, .25, 10.0, True)], 3e6)
    assert abs(roll.roll) > .01 and roll.lift == pytest.approx(r0.lift, abs=.02)
    a, c = q.run(4, 8, re=3e6), q.run(4, -8, re=3e6)
    assert a.side == pytest.approx(-c.side, abs=2e-3) and a.lift == pytest.approx(c.lift, rel=.01) and a.roll == pytest.approx(-c.roll, abs=2e-3)


def test_a_fin_gives_side_force_when_its_rear_edge_is_broken():
    """A wing and, behind and above it, a fin: solved on their own faces. The pieces of the fin's trailing edge are joined
    into one; sideslip gives a side force near a lone fin's, and flying straight gives none (ROADMAP step 10)."""
    V, F = wing(section.naca("0012"), 3, 1)
    v, f = wing(section.naca("0012"), .6, .8, ny=16)
    fin = np.c_[v[:, 0] - 3, v[:, 2], v[:, 1] + 1.0]
    b = W.prepare(np.vstack([V, fin]), np.vstack([F, f[:, ::-1] + len(V)]), 1500)
    t = b.tails
    up = np.flatnonzero(np.abs(b.V[t[:, 1], 2] - b.V[t[:, 0], 2]) > 2 * np.abs(b.V[t[:, 1], 1] - b.V[t[:, 0], 1]))
    q = W.Quick(b, .2)
    assert q.own and len(up) > 3
    tall = lambda t: np.ptp(b.V[t[:, :2].ravel(), 2])
    flat = np.delete(t, up, 0)
    joined = W.fin_tails(b.V, b.F, np.delete(t, up[1::3], 0), flat, b.span)        # every third edge is missing
    assert tall(joined) > .95 * tall(t[up]) and np.isin(flat, joined).all()
    straight, a, c = q.run(0, 0), q.run(0, 5), q.run(0, -5)
    assert abs(straight.force[1]) < 1e-3 and abs(straight.moment[2]) < 1e-3
    lone = 2 * np.pi * np.radians(5) * .8 * 1.2 / b.area / (1 + 2 / 1.5 * 1.15)     # a fin of aspect ratio 1.5, lifting line
    assert a.force[1] == pytest.approx(lone, rel=.3) and a.force[1] == pytest.approx(-c.force[1], rel=.1)
    assert a.moment[2] * b.chord / a.force[1] == pytest.approx(-3.2 - b.centre[0], abs=.4)           # it acts at the fin


# ---------------------------------------------------------------- detailed method

def wedge_exact(mach, half):
    t = np.radians(half)
    b = brentq(lambda x: np.tan(t) - 2 / np.tan(x) * (mach ** 2 * np.sin(x) ** 2 - 1) / (mach ** 2 * (1.4 + np.cos(2 * x)) + 2), np.arcsin(1 / mach) + .01, 1.0)
    return np.degrees(b), 2 * 1.4 / 2.4 * ((mach * np.sin(b)) ** 2 - 1) / (.7 * mach ** 2)


@pytest.mark.parametrize("on_card", [False, True])
def test_wedge_shock_is_exact(on_card):
    """NACA 1135: shock angle 39.3 degrees and pressure coefficient 0.252 for a 10 degree wedge at Mach 2."""
    angle, cp = wedge_exact(2.0, 10)
    b = W.prepare(*wedge(), 800)
    r, f = flow.solve(b, 0, 2.0, cells=6e4 if on_card else 2e4, steps=1500 if on_card else 400, slab=.1, card=on_card)
    c, n, _ = W.geometry(b.V, b.F)
    on = (np.abs(n[:, 2]) > .5) & (c[:, 0] < -.2) & (c[:, 0] > -.9)
    assert r.cp[on].mean() == pytest.approx(cp, rel=.02)
    if on_card:
        z = np.linspace(.1, 1, 400)
        rho = f.at(np.c_[np.full(400, -.5), np.zeros(400), z])[2]
        k = np.flatnonzero(rho > (1 + rho[5:20].mean()) / 2).max()
        assert np.degrees(np.arctan2(z[k], .5)) == pytest.approx(angle, abs=1.0)


def test_detailed_is_symmetric_and_agrees_with_quick():
    """A grid line along a sharp trailing edge once gave an unswept wing false lift at 0 degrees."""
    V, F = wing(section.naca("0012"), 3, 1)
    b = tunnel.whole(V, F)
    assert abs(flow.solve(b, 0, .6, cells=1.5e6, re=3e6)[0].lift) < 2e-3
    V, F = wing(section.naca("0012"), 1.1963, .8059, .562, 30)
    fine = flow.solve(tunnel.whole(V, F), 4, .6, cells=4e6, re=3e6)[0]
    quick = W.Quick(W.prepare(V, F, 2400), .6).run(4, re=np.inf)        # neither takes lift away for friction
    assert fine.lift == pytest.approx(quick.lift, rel=.1)


def test_surface_read_on_the_card_matches_the_processor():
    """Pressure and velocity at every face and the check for unphysical air, on the card and in numpy."""
    body, mach = W.prepare(*delta(), 400), .6
    d = W.wind_axes(4, 0)[0] * mach
    start = np.array([1.0, *d, 1 / flow.G / (flow.G - 1) + .5 * mach ** 2], np.float32)
    box = flow.make_box(body, 4e5, mach)
    card = flow.Card(box, (1.0, *d, 1 / flow.G), np.repeat(start[:, None], int(np.prod(box.shape)), 1))
    card.run(200)
    c, n, _ = W.geometry(body.V, body.F)
    h = min(np.diff(e).min() for e in box.edges)
    probe = [flow._weights(box.c, box.link == -2, c + s * h * n, c, n, 0.0, False) for s in (.6, 1.6)]
    card.watch(probe)
    for got, want in zip(card.surface(mach), flow._surface(card.read(), probe, mach)):
        assert got == pytest.approx(want, abs=2e-4)
    assert np.ptp(card.surface(mach)[0]) > .1 and card.sane(mach)
    for row, value in ((0, np.nan), (4, -1.0), (1, 9.0)):
        U = card.read()
        U[row, 1234] = value
        assert not flow.sane(U, mach) and not flow.Card(box, (1.0, *d, 1 / flow.G), U).sane(mach)


def test_onera_m6():
    """AGARD AR-138, test 2308, with the smallest cells count offered: mean error of the pressure coefficient."""
    R = measured("onera_m6_section.csv")
    x, z = np.array([r["x"] for r in R]), np.array([r["z_upper"] for r in R])
    z = z - x * z[-1]
    V, F = wing(np.r_[np.c_[x[::-1], -z[::-1]], np.c_[x[1:], z[1:]]], 1.1963, .8059, .562, 30)
    b = W.prepare(V, F, 8000)
    r, _ = flow.solve(b, 3.06, .8395, detail="Quick", re=11.72e6)
    assert r.lift == pytest.approx(.27, abs=.02)
    c, n, _ = W.geometry(b.V, b.F)
    for side, most in (("upper", .2), ("lower", .1)):
        e = [(q["chord_share"], q["cp"]) for q in measured("onera_m6_pressure.csv") if q["span_share"] == .65 and q["side"] == side][2:-1]
        s = (np.abs(c[:, 1] / 1.1963 - .65) < .03) & ((n[:, 2] > 0) == (side == "upper"))
        y = np.abs(c[s, 1])
        at = (-c[s, 0] - y * np.tan(np.radians(30))) / (.8059 * (1 - .438 * y / 1.1963))
        k = np.argsort(at)
        assert np.abs(np.interp([q[0] for q in e], at[k], r.cp[s][k]) - [q[1] for q in e]).mean() < most, side


def test_choice_of_method_cost_and_stop():
    assert tunnel.method_for(.6, "Quick") == ("Quick", None)
    assert tunnel.method_for(.85, "Quick")[0] == "Detailed" and "0.7" in tunnel.method_for(.85, "Quick")[1]
    assert tunnel.method_for(.05, "Detailed") == ("Detailed", None)
    b = W.prepare(*delta(), 400)
    few, many = flow.cost(b, 1.6, "Quick"), flow.cost(b, 1.6, "Fine")
    assert 1.2e7 >= many["cells"] > 2 * few["cells"] and many["seconds"] > few["seconds"] > 0 and many["memory"] > few["memory"]
    with pytest.raises(Cancelled):
        tunnel.run(Model(1, "D", *delta()), dict(O, curve=True), stop=lambda: True)
    with pytest.raises(ValueError, match="Mach"):
        flow.solve(b, 0, 7.0)                                              # above the top of the tunnel, Mach 6.7
    V, F = delta()
    with pytest.raises(ValueError, match="holes"):
        W.prepare(V, F[1:], 400)


# ---------------------------------------------------------------- thrust

def test_choked_flow_matches_nasa_glenn():
    """The mass flow example of NASA Glenn: 0.59352 x 1.2^-3 = 0.3435 lb/s per square inch at 14.696 psi and 518.67 R."""
    got = thrust.flow_per_area(101325, 288.15) * 2.20462 * .0254 ** 2
    assert got == pytest.approx(.3435, rel=2e-3)
    assert thrust.flow_per_area(101325, 288.15, .5) < thrust.flow_per_area(101325, 288.15)


# PARKED: tests for parked code (static aircraft scope); restore with the code they test.
# def test_nozzle_and_ejector():
#     """A choked sonic outlet worked by hand, an outlet with no pressure, and the known doubling limit of an ejector."""
#     p0, pt, tt = 101325.0, 3 * 101325.0, 288.15
#     flow_, speed, p, me = thrust.nozzle(1.0, p0, pt, tt)
#     t = tt / 1.2
#     assert me == pytest.approx(1) and p == pytest.approx(pt / 1.2 ** 3.5, rel=1e-6) and speed == pytest.approx(np.sqrt(1.4 * 287.05 * t), rel=1e-3)
#     assert flow_ == pytest.approx(p / 287.05 / t * speed, rel=1e-3)
#     assert thrust.nozzle(1.0, p0, p0, tt)[0] == pytest.approx(0, abs=1e-6)
#     g = [thrust.ejector(a)[0] for a in (2, 10, 1000)]
#     assert 1 < g[0] < g[1] < g[2] < 2.0001 and g[2] > 1.9


# PARKED: tests for parked code (static aircraft scope); restore with the code they test.
# def test_intakes_limit_the_outlets():
#     m = jet()
#     j = thrust.balance(m, 0, .3)
#     assert "intakes are the limit" in j["limit"] and 0 < j["share"] < 1 and j["force"][0] > .9 * np.linalg.norm(j["force"])
#     m.features[0]["wide"] = 2.0
#     k = thrust.balance(m, 0, .3)
#     assert "outlets are the limit" in k["limit"] and k["gross"] > j["gross"]
#     assert thrust.tailward(m.features[1], 75) == 180
#     assert thrust.balance(Model(1, "D", *delta()))["rows"] == []
#     two = thrust.balance(m, 0, .3)["rows"][0]["flow"]
#     m.features[1]["jet"].update(cold=.5, cold_ratio=3.0)
#     assert thrust.balance(m, 0, .3)["rows"][0]["flow"] > two      # cooler gas is denser


# ---------------------------------------------------------------- flight

def fly(m, kind, **k):
    return tunnel.fly(m, dict(O, ground=5.0, **k), kind)


def test_uniform_density_centre_uses_enclosed_volume():
    V = np.array([[0, 0, 0], [6, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    F = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    m = Model(1, "Tetrahedron", V, F)
    assert flight.volume_centre(m) == pytest.approx([1.5, .25, .25])
    assert flight.centre_of_gravity(m, [2, 3, 4]) == pytest.approx([2, 3, 4])
    open_model = Model(2, "Open", V, F[:-1])
    assert flight.volume_centre(open_model) is None


def test_aerodynamics_only_needs_no_mass_or_thrust():
    m = jet()
    m.air.update(mass=0.0, cg=None)
    r = fly(m, "aerodynamics")
    assert r["kind"] == "aerodynamics" and r["lift"] > 0 and r["drag"] > 0 and np.isfinite(r["stable"])
    assert r["cg"] == pytest.approx(flight.estimated_cg(m))                  # the estimate from the parts, not typed
    m.air["cg"] = (np.asarray(r["cg"]) + [-.5, 0, 0]).tolist()                 # further back is less stable
    assert fly(m, "aerodynamics")["stable"] < r["stable"]
    for kind in ("powered", "gliding", "hover"):
        with pytest.raises(ValueError, match="parked"):
            fly(m, kind)


# PARKED: tests for parked code (static aircraft scope); restore with the code they test.
# def test_gliding_balances():
#     r = fly(jet(), "gliding")
#     assert r["ratio"] > 2 and r["held"] and r["stable"] > 0 and r["sink"] < r["ratio_speed"] and r["stall"] < r["sink_speed"] * 1.01
#     assert r["sink"] == pytest.approx(min(r["sink"], r["ratio_speed"] / np.hypot(1, r["ratio"])), rel=1e-6)
#     m = jet()
#     m.air["mass"] = 0.0
#     with pytest.raises(ValueError, match="mass"):
#         fly(m, "gliding")


# PARKED: tests for parked code (static aircraft scope); restore with the code they test.
# def test_powered_flight_and_its_reasons():
#     m = jet()
#     m.air["mass"] = 5000.0
#     r = fly(m, "powered")
#     l = r["level"]
#     assert l["ok"] and l["lift"] == pytest.approx(5000 * W.G0, rel=.1) and 0 < l["thrust"] < l["available"]
#     assert r["climb"]["angle"] > 0 and r["turn"]["load"] > 1
#     m.features[1]["jet"]["aim"] = 0
#     assert "tail" in fly(m, "powered")["level"]["why"]
#     m.features[1]["jet"]["aim"] = 180
#     m.air["cg"] = [-7.5, 0, 0]
#     r = fly(m, "powered")
#     assert "centre of gravity" in r["level"]["why"] and r["stable"] < 0
#     with pytest.raises(ValueError, match="detailed"):
#         tunnel.fly(m, dict(O, mach=1.2), "powered")


# PARKED: tests for parked code (static aircraft scope); restore with the code they test.
# def test_hover():
#     m = jet(True)
#     r = fly(m, "hover")
#     assert r["ok"] and len(r["shares"]) == 2 and max(r["shares"]) <= 1 and r["lift"] > r["weight"]
#     r = tunnel.fly(m, dict(O, ground=200.0), "hover")
#     x = [abs(a["at"][0] + 4.9) for a in r["rows"]]               # far from the ground each share times its arm balances about the centre of gravity
#     p = [s * a["thrust"] for s, a in zip(r["shares"], r["rows"])]
#     assert p[0] * x[0] == pytest.approx(p[1] * x[1], rel=.02)
#     assert r["change_over"]["need"][0] == pytest.approx(r["weight"], rel=.01)
#     m.air["mass"] = 50000.0
#     assert "% of the weight" in fly(m, "hover")["why"] and not fly(m, "hover")["ok"]
#     assert "no exhaust" in fly(Model(1, "D", *delta(), air=dict(mass=5.0)), "hover")["limit"]


# PARKED: tests for parked code (static aircraft scope); restore with the code they test.
# def test_paths_are_checked():
#     m = jet()
#     m.air["mass"] = 5000.0
#     e = tunnel.envelope(m, 0.0, machs=(.2, .3, .5))
#     assert any(r["level"] for r in e["rows"]) and not e["hover"]
#     good = next(r for r in e["rows"] if r["level"])
#     p = Project(models=[m])
#     it = p.add_item("object", 0, 0, model=1)
#     it.pos = [0.0, 0.0, 500.0]
#     v = good["speed"]
#     it.path = dict(it.path, kind="waypoints", points=[[2000, 0, 500, v], [4000, 0, 500, 1.0], [4100, 0, 3000, v], [9000, 0, 3000, 400.0]])
#     bad = flight.path_problems(it, e, hover_ok=False)
#     assert len(bad) == 3 and "slower" in bad[0][2] and "climbs" in bad[1][2] and "faster" in bad[2][2]
#     assert bad[0][0] == pytest.approx(2000 / v)
#     it.path["kind"] = "still"
#     assert flight.path_problems(it, e) == []


# ---------------------------------------------------------------- edges and the shape

def test_edge_echo_and_nose_radius():
    m = Model(1, "D", *delta())
    ends, s, every = tunnel.edge_echoes(m, 10e9, "H", np.arange(-40, 41, 1.0))
    assert len(ends) == len(s) and s.max() > 0 and every > 0
    lead = np.abs(np.diff(ends[:, :, 0], axis=1))[:, 0] > .1
    side = tunnel.edge_echoes(m, 10e9, "H", [65.0])[1]           # square to a leading edge swept 65 degrees
    assert side[lead].max() > 10 * tunnel.edge_echoes(m, 10e9, "H", [50.0])[1][lead].max()
    n = tunnel.nose_echo([0, .001, .01, .05], 10, 10e9, "H")
    assert (np.diff(n) >= 0).all() and n[3] == pytest.approx(2 * np.pi * .05 * 10e9 / 299792458, rel=1e-6)
    d = tunnel.nose_study(section.naca("0012"), 1.0, 10e9, radii=[.003, .015, .03])
    assert d["top"][2] > d["top"][0] and d["echo"][2] > d["echo"][0]


def test_results_and_settings_are_saved(tmp_path):
    m = jet()
    p = Project(models=[m])
    r = tunnel.run(m, dict(O, curve=True))
    p.results["wind"] = dict(key="k", data=r)
    before = p.fingerprint()
    p.save(tmp_path / "a.rcsproj")
    q = Project.load(tmp_path / "a.rcsproj")
    s = q.results["wind"]["data"]
    assert np.array_equal(s["cp"], r["cp"]) and s["curve"] == r["curve"] and s["notes"] == r["notes"]
    n = q.models[0]
    assert n.air == m.air and n.features[1]["jet"] == m.features[1]["jet"]
    n.air["mass"] = 9.0
    assert q.fingerprint() == before                             # mass does not change an echo


# ---------------------------------------------------------------- a smoothed surface for the airflow

def test_smoothing_rounds_facets_without_shrinking_and_keeps_real_edges():
    import trimesh
    s = trimesh.creation.icosphere(3)
    rng = np.random.default_rng(1)
    V = s.vertices * (1 + .005 * rng.standard_normal(len(s.vertices)))[:, None]         # a faceted ball, kinks up to 18 degrees
    X, info = tunnel.smoothed(V, s.faces, crease=30.0, passes=10)
    r0, r1 = np.linalg.norm(V, axis=1), np.linalg.norm(X, axis=1)
    assert r1.std() < .5 * r0.std() and info["kink_after"] < .5 * info["kink_before"]
    assert abs(info["volume"]) < .02 and info["moved"] < .03
    box = trimesh.creation.box((2, 1, .5))                                             # every edge is a real one
    X, info = tunnel.smoothed(box.vertices, box.faces)
    assert np.allclose(X, box.vertices) and info["moved"] == 0
    c = trimesh.creation.cylinder(.5, 2.0, sections=32)                                # rims are real edges: their nodes stay on the end planes
    X, _ = tunnel.smoothed(c.vertices, c.faces, passes=20)
    rim = np.abs(c.vertices[:, 2]) > .99
    assert np.allclose(X[rim, 2], c.vertices[rim, 2])
    with pytest.raises(ValueError, match="closed"):
        tunnel.smoothed(box.vertices, box.faces[1:])


def test_wind_tunnel_runs_on_the_smoothed_surface_and_says_so():
    """A finely made wing is barely changed, so its lift stays close; a coarse model is flagged as too coarse to smooth."""
    smooth = dict(O, smooth=True, crease=30.0, passes=10)
    m = Model(1, "Wing", *wing(section.naca("0012"), 1.5, 1.0, 1.0, 0.0, 30))
    raw, r = tunnel.run(m, O), tunnel.run(m, smooth)
    note = next(n for n in r["notes"] if "smoothed copy of the surface" in n)
    assert "too coarse" not in note and not any("smoothed" in n for n in raw["notes"])
    assert r["lift"] == pytest.approx(raw["lift"], rel=.05)
    assert any("smoothed copy" in n for n in tunnel.fly(m, smooth)["notes"])
    assert any("too coarse to smooth" in n for n in tunnel.run(jet(), smooth)["notes"])


# ---------------------------------------------------------------- rules by speed, 0 to Mach 6.7

def test_each_speed_uses_its_own_rules():
    assert tunnel.method_for(0.0, "Quick") == ("Quick", None)
    assert tunnel.method_for(0.0, "Detailed")[0] == "Quick"                     # no wind, nothing to solve
    assert tunnel.method_for(.05, "Detailed") == ("Detailed", None)              # road speeds are solved as they are
    slow, why = tunnel.method_for(.005, "Detailed")                              # walking pace: solved at Mach 0.01, the same coefficients
    assert slow == "Detailed" and "incompressible" in why
    assert tunnel.method_for(.9, "Quick")[0] == "Detailed"                      # transonic and supersonic: shocks
    assert tunnel.method_for(4.0, "Quick")[0] == "Detailed"
    assert tunnel.method_for(5.0, "Quick") == ("Quick", None)                   # hypersonic: Newtonian
    assert tunnel.method_for(6.7, "Detailed") == ("Detailed", None) and flow.HIGH == W.TOP == 6.7
    with pytest.raises(ValueError, match="6.7"):
        tunnel.method_for(7.0, "Detailed")


@pytest.mark.parametrize("mach", [5.0, 6.7])
def test_hypersonic_wedge_shock_is_exact(mach):
    """The oblique-shock relations (NACA 1135) still hold for a perfect gas at hypersonic speed."""
    _, cp = wedge_exact(mach, 10)
    b = W.prepare(*wedge(), 800)
    r, _ = flow.solve(b, 0, mach, cells=6e4, steps=1500, slab=.1, card=True)
    c, n, _ = W.geometry(b.V, b.F)
    on = (np.abs(n[:, 2]) > .5) & (c[:, 0] < -.2) & (c[:, 0] > -.9)
    assert r.cp[on].mean() == pytest.approx(cp, rel=.02)


def test_newtonian_pressure_and_hot_air():
    """Pitot pressure: Cp_max is 1.839 for a very fast perfect gas with gamma 1.4 (Anderson, Hypersonic and High-Temperature
    Gas Dynamics, section 3.3); a 10 degree wedge then reads Cp_max sin^2(10 degrees)."""
    assert W.stagnation_cp(1000.0) == pytest.approx(1.839, abs=1e-3)
    assert W.stagnation_cp(6.0) == pytest.approx(1.8, abs=.02)
    b = W.prepare(*wedge(), 800)
    r = W.newtonian(b, 0.0, 0.0, 6.0, 1e7)
    c, n, _ = W.geometry(b.V, b.F)
    on = (np.abs(n[:, 2]) > .5) & (c[:, 0] < -.2) & (c[:, 0] > -.9)
    assert r.cp[on].mean() == pytest.approx(W.stagnation_cp(6.0) * np.sin(np.radians(10)) ** 2, rel=.02) and r.method == "Newtonian"
    m = tunnel.run(jet(), dict(O, mach=6.0, height=15000.0))
    assert m["method"] == "Newtonian" and m["drag"] > 0 and any("Newtonian" in x for x in m["notes"])
    assert W.gas_notes(W.atmosphere(0), .9) == []
    assert len(W.gas_notes(W.atmosphere(15000), 6.7)) == 2 and len(W.gas_notes(W.atmosphere(0), 6.7)) == 2


def test_a_blown_up_detailed_run_is_caught_even_when_its_numbers_stay_finite():
    """The Reclaimer's and the Enyaq's detailed runs blew up to lift coefficients near 1e21-1e25, all finite, and were
    shown as results (2026-12-14). The check now looks at density, pressure and speed, not only at finiteness."""
    from rcsrange import flow
    mach = .3
    free = np.array([1.0, mach, 0, 0, 1 / flow.G / (flow.G - 1) + .5 * mach ** 2])
    U = np.repeat(free[:, None], 1000, 1)
    assert flow.sane(U, mach)
    for bad in ((0, 1e25), (0, -.5), (1, 1e6), (4, -1.0), (2, np.nan)):
        V = U.copy()
        V[bad[0], 17] = bad[1]
        assert not flow.sane(V, mach), bad


def test_a_large_model_is_measured_in_a_helper_process(monkeypatch):
    """Measuring a large model in a thread still held up the window for 88 s at a time (Python runs one thread at a time),
    so models over IN_PROCESS faces are measured in a helper process (2026-12-14)."""
    from tests.aircraft import jet
    m, o = jet(), dict(tunnel.SMOOTH)
    here = tunnel.measure(m, o)
    monkeypatch.setattr(tunnel, "IN_PROCESS", 0)
    apart = tunnel.measure_apart(m, o)
    assert apart["shape"] == here["shape"] == tunnel.shape_key(m)
    assert np.allclose(apart["body"].V, here["body"].V) and np.allclose(apart["cg"], here["cg"])
    assert len(apart["passages"].mouths) == len(here["passages"].mouths)


def test_the_processor_takes_the_same_steps_as_the_card():
    """Without a graphics card the detailed method runs the card's own kernel compiled for the processor, on every thread
    the program allows (native/src/euler.rs). The numpy steps it replaces took over 50 minutes on one core for a ball the
    card did in 26 s (2026-12-14). All three must give the same air."""
    from rcsrange import gpu, native
    from tests.aircraft import wing
    if not native.available():
        pytest.skip("the compiled module is not built")
    V, F = wing(section.naca("2412"), 1.5, 1)
    body = W.prepare(V, F, 600)
    mach, alpha = .4, 6.0
    box = flow.make_box(body, 120_000, mach, half=True)
    d = W.wind_axes(alpha, 0)[0] * mach
    free = (1.0, *d, 1 / flow.G)
    U0 = np.repeat(np.array([1, *d, 1 / flow.G / (flow.G - 1) + .5 * mach ** 2], np.float32)[:, None], int(np.prod(box.shape)), 1)
    compiled = flow.Processor(box, free, U0)
    assert compiled.compiled
    plain = flow.Processor(box, free, U0)
    plain.compiled = False
    for p in (compiled, plain):
        p.run(40)
    scale = np.abs(plain.U).max(1, keepdims=True)
    assert np.abs(compiled.U - plain.U).max() / scale.max() < 2e-4
    assert np.abs(compiled.U - U0).max() > 1e-3                         # the air did change
    if gpu.device() is not None:
        card = flow.Card(box, free, U0)
        card.run(40)
        assert np.abs(card.read() - compiled.U).max() / scale.max() < 2e-4


def test_a_body_without_wings_uses_its_area_seen_from_the_front():
    import trimesh
    from rcsrange import wind as W
    from tests.aircraft import jet
    car = trimesh.creation.box((4.0, 1.8, 1.4))
    b = W.prepare(car.vertices, car.faces, 600)
    assert b.area == pytest.approx(1.8 * 1.4, rel=.01) and any("seen from the front" in n for n in b.note)
    m = jet()
    assert W.wingless(m.V, m.F) is None                     # an aircraft keeps the area seen from above


def test_trailing_edges_marked_by_hand_shed_the_wake():
    """A wing whose trailing edge is marked "not" gives no lift; marked as a trailing edge again, the same lift as found."""
    V, F = wing(section.naca("0012"), 3, 1)
    found = W.prepare(V, F, 2400)
    te = found.V[found.tails[:, :2]]                         # the trailing edge found, as segments in metres
    lift = lambda b: W.Quick(b, .05).run(4, re=np.inf).lift
    base = lift(found)
    off = W.prepare(V, F, 2400, marks=dict(tail=[], **{"not": te.tolist()}))
    assert not len(off.tails) and abs(lift(off)) < .05 * base
    back = W.prepare(V, F, 2400, marks=dict(tail=te.tolist()))
    assert len(back.tails) == len(found.tails) and lift(back) == pytest.approx(base, rel=.05)


def test_gaps_between_hull_parts_do_not_blow_up():
    """Blocks a fraction of a cell to two cells apart, some leaning together, as between the Reclaimer's hull parts."""
    box = new_shape(1, "Box", length=1.0, width=1.0, height=1.0)
    V, F, n = [], [], 0
    for i, (gap, lean) in enumerate([(0, 0), (.01, 0), (.03, 0), (.05, .12), (.02, -.2), (.06, .3)]):
        v = np.asarray(box.V, float)
        v = (v - v.min(0)) / np.ptp(v, axis=0) * [2.0, .8, .25]
        v = v + [0, -.4, i * .25 + gap]
        v[:, 2] += lean * v[:, 0] * .3
        V.append(v)
        F.append(np.asarray(box.F) + n)
        n += len(v)
    b = tunnel.whole(np.concatenate(V), np.concatenate(F))
    grid = flow.make_box(b, 3e5, .3, True)
    has = grid.six >= 0
    assert has.sum(1).max() < 4 and not (has[:, ::2] & has[:, 1::2]).any()         # no cell of air is shut in
    r, f = flow.solve(b, 4, .3, cells=3e5)
    assert abs(r.lift) < 2 and 0 < r.drag < 2


def _block(lo, hi):
    b = new_shape(1, "Box", length=1.0, width=1.0, height=1.0)
    v = np.asarray(b.V, float)
    return np.array(lo) + (v - v.min(0)) / np.ptp(v, axis=0) * (np.array(hi) - lo), np.asarray(b.F)


def _closed(*blocks):
    """(body, its grid, air between lo and hi treated as closed) for overlapping blocks."""
    V, F, n = [], [], 0
    for lo, hi in blocks:
        v, f = _block(lo, hi)
        V.append(v)
        F.append(f + n)
        n += len(v)
    b = tunnel.whole(np.concatenate(V), np.concatenate(F))
    was = b.V.copy()
    grid = flow.make_box(b, 4e6, .3)
    assert np.array_equal(b.V, was)                                   # the model keeps its shape

    def share(lo, hi):
        X = np.stack(np.meshgrid(*grid.c, indexing="ij"), -1).transpose(2, 1, 0, 3).reshape(-1, 3)
        on = ((X > lo) & (X < hi)).all(1)
        assert on.sum() > 3
        return grid.closed[on].mean()
    return share


def test_small_closed_gaps_are_passed_over_and_open_ones_are_kept():
    """Holes in a 4 m hull's deck, deep, shallow and too long, and two fins as close together as a closed gap is wide."""
    def deck(x0, x1, w, floor=.1):                                     # a deck up to .3 with a hole down to the floor
        return [((0, -.8, -.6), (4, .8, floor)), ((0, -.8, floor - .05), (x0, .8, .3)), ((x1, -.8, floor - .05), (4, .8, .3)),
                ((x0 - .05, -.8, floor - .05), (x1 + .05, -w, .3)), ((x0 - .05, w, floor - .05), (x1 + .05, .8, .3))]
    wide = .9 * flow.GAP * 4
    deep = _closed(*deck(2, 2 + wide, .3, -.4))
    assert deep((2, -.3, -.4), (2 + wide, .3, .3)) > .9
    shallow = _closed(*deck(2, 2 + wide, .3, .15))                     # nearly 5 times as long as deep: a dip
    assert 0 < shallow((2, -.3, .15), (2 + wide, .3, .3)) < .97
    assert shallow((2 + .4 * wide, -.1, .25), (2 + .6 * wide, .1, .3)) == 0
    long = _closed(*deck(1, 3, .6))
    assert long((1.6, -.1, .1), (2.4, .1, .3)) == 0
    half = .4 * flow.GAP * 4
    fins = _closed(((0, -.5, 0), (4, .5, .3)), ((3, -half - .05, .25), (3.8, -half, .8)), ((3, half, .25), (3.8, half + .05, .8)))
    assert fins((3, -half, .3), (3.8, half, .8)) == 0


def test_a_row_of_pillars_is_a_flat_wall_or_undulations():
    """Pillars along the side of a 4 m hull and between two hulls: the air between them is not solved on its own."""
    hull = ((0, -.5, 0), (4, 0, .5))

    def side(gap, n, *more):                                           # pillars .1 long, .4 out from the hull's side and .4 high
        return _closed(hull, *more, *[((1 + i * (.1 + gap), -.05, .05), (1.1 + i * (.1 + gap), .4, .45)) for i in range(n)])
    between = (1.1, .0, .05), (1.4, .4, .45)
    assert side(.3, 5)(*between) > .9                                  # close together: flat
    apart = side(.7, 4)
    assert .1 < apart((1.1, 0, .05), (1.8, .4, .45)) < .95             # wider: undulations
    assert apart((1.4, .1, .4), (1.5, .3, .45)) == 0 and apart((1.11, .1, .2), (1.15, .2, .3)) == 1
    assert side(1.0, 3)((1.1, 0, .05), (2.1, .4, .45)) == 0            # over 20% of the length: each on its own
    assert side(.3, 2)(*between) == 0                                  # one gap is not a row, as between a wing and the tail
    assert side(.3, 5, ((0, .35, 0), (4, .8, .5)))((1.1, .02, .06), (1.4, .33, .44)) > .9        # between two hulls


def test_a_wing_is_never_joined_to_the_tail():
    """Flat surfaces in line along a 4 m fuselage with gaps well under 20% of its length, also with booms beside them."""
    body = ((0, -.2, -.2), (4, .2, .2))
    def plate(x0, x1):
        return ((x0, -1, -.06), (x1, 1, .06))
    two = plate(1.5, 2.2), plate(2.5, 2.8)
    three = plate(.9, 1.2), plate(1.5, 1.8), plate(2.1, 2.4)           # canard, short wing and tail: a row but for their shape
    booms = ((1.4, .9, -.06), (2.9, 1.1, .06)), ((1.4, -1.1, -.06), (2.9, -.9, .06))
    for parts, (a, b) in ((two, (2.2, 2.5)), (three, (1.2, 1.5)), (three, (1.8, 2.1)), ((*two, *booms), (2.2, 2.5))):
        assert _closed(body, *parts)((a, .25, -.06), (b, .85, .06)) == 0


def test_air_beside_a_wing_strut_stays_open():
    """A high wing on struts, as on the Cessna 172: one strut and two in line on each side."""
    body, wing = ((0, -.3, 0), (4, .3, .8)), ((1.4, -2, .75), (2.2, 2, .85))
    struts = [((x, y, .1), (x + .08, y + .05, .8)) for x in (1.6, 1.9) for y in (-.9, .85)]
    foot = [((x, -.9, .1), (x + .08, .9, .15)) for x in (1.6, 1.9)]
    for k in (1, 2):
        share = _closed(body, wing, *struts[:2 * k], *foot[:k])
        assert share((1.4, .35, .2), (2.2, .8, .7)) == 0 and share((1.4, .95, .2), (2.2, 1.5, .7)) == 0


def test_cells_grow_with_the_front_facing_area():
    slim, blunt = (tunnel.whole(m.V, m.F) for m in (new_shape(1, "Box", length=10.0, width=1.0, height=1.0), new_shape(1, "Box", length=1.0, width=1.0, height=1.0)))
    assert flow.front_area(slim) == pytest.approx(1, rel=.01)
    assert flow.cells_for(slim, "Normal", memory=24e9) == flow.CELLS["Normal"]
    assert flow.cells_for(blunt, "Normal", memory=24e9) == flow.MOST_MORE * flow.CELLS["Normal"]
    assert flow.cells_for(blunt, "Fine", memory=2e9) * flow.BYTES < 2e9             # no more than the card holds
    assert flow.cells_for(blunt, "Normal", card=False) == flow.CELLS["Normal"] / flow.SLOW


def test_streams_slide_along_the_skin_instead_of_sticking_to_it(monkeypatch):
    """The exact air around a ball (potential flow): a stream used to end where its drawing step landed inside the ball. It must
    go round and on, never through."""
    import trimesh
    ball = trimesh.creation.icosphere(3, 1.0)
    b = tunnel.whole(np.array(ball.vertices), np.array(ball.faces))
    box = flow.make_box(b, 1e6, .3)
    cell = max(np.diff(e)[np.abs(c) < 1].max() for e, c in zip(box.edges, box.c))
    assert cell < .15
    q = np.zeros((5, int(np.prod(box.shape))))
    X = box.middle(np.arange(q.shape[1]))
    r, U = np.maximum(np.linalg.norm(X, axis=1), 1)[:, None], np.array([-.3, 0, 0])
    q[0], q[1:4], q[4] = 1, (U * (1 + .5 / r ** 3) - 1.5 * (X @ U)[:, None] * X / r ** 5).T, 1 / flow.G
    f = flow.Field(box, q, .3, False, 0.0)
    got = tunnel.field_lines(b, f, 0.0, 0.0)
    ends = got["points"][np.cumsum(got["count"]) - 1]
    assert len(ends) > 60 and (ends[:, 0] < -2).all()
    assert (np.linalg.norm(got["points"], axis=1) > 1 - cell).all()
    monkeypatch.delattr(flow.Field, "slide")                                         # the rule is what does it
    got = tunnel.field_lines(b, f, 0.0, 0.0)
    assert (got["points"][np.cumsum(got["count"]) - 1][:, 0] > 0).any()


def test_a_cell_whose_air_spirals_is_mended_then_left_out(monkeypatch):
    """One cell beside a ball is made to spiral. Once: its walls are squared and the drag is that of a run without the trouble.
    For as long as it holds air: it is left out, with a note, and the run still ends. A whole patch of such cells gives up."""
    import trimesh
    ball = trimesh.creation.icosphere(3, 1.0)
    b = tunnel.whole(np.array(ball.vertices), np.array(ball.faces))
    go = lambda: flow.solve(b, 0.0, .3, beta=1.0, cells=3e5, steps=1500)[0]         # sideslip: the whole body, not half
    well = go()
    init, run, many, times, place = flow.Card.__init__, flow.Card.run, [1], [1], []

    def begin(self, box, free, U):
        init(self, box, free, U)
        self.grid = box

    def trouble(self, steps):
        run(self, steps)
        if not place:
            wall = np.flatnonzero(self.grid.link >= 0)
            place.append(wall[np.argsort(np.linalg.norm(self.grid.middle(wall) - [-1, 0, 0], axis=1))])
        ill = place[0][:many[0]]
        if not times[0] or (self.grid.link[ill] == -2).all():
            return                                               # mended, or gone: no more trouble
        times[0] -= 1
        U = self.read()
        U[0, ill] *= 50
        self.cl.enqueue_copy(self.queue, self.U[0], np.ascontiguousarray(U))
    monkeypatch.setattr(flow.Card, "__init__", begin)
    monkeypatch.setattr(flow.Card, "run", trouble)
    once = go()
    assert not times[0] and not any("left out" in x for x in once.note) and once.drag == pytest.approx(well.drag, abs=.02)
    times[0] = 99
    r = go()
    assert any("1 of the cells" in x and "left out" in x for x in r.note) and 90 < times[0] < 99
    assert r.drag == pytest.approx(well.drag, abs=.02)           # at the rear, where a bump does not trip the air
    many[0], times[0] = 500, 99
    with pytest.raises(ValueError, match="did not settle"):
        go()
