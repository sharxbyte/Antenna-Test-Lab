"""Air defences, missions, fog and cloud, the default glue, and roughness from the pattern."""
from dataclasses import replace

import numpy as np
import pytest

from rcsrange import air, defence, hot
from rcsrange.materials import library
from rcsrange.model import new_shape
from rcsrange.project import Item, Project
from rcsrange.simulate import run
from rcsrange.stack import Layer, Stack
from tests.test_hot import INCONEL, box


# ---------------------------------------------------------------- weather

def test_fog_and_cloud_loss_match_the_itu():
    """P.840-9: 0.4 dB/km for 1 g/m3 near 20 GHz and 0 C, 4 to 5 near 94 GHz. Fog water at the two distances it gives."""
    assert air.droplet_loss(10e9) == pytest.approx(.093, rel=.03) and air.droplet_loss(94e9) == pytest.approx(4.5, rel=.05)
    assert air.fog_water(50) == pytest.approx(.5) and air.fog_water(300) == pytest.approx(.05) and air.fog_water(0) == 0
    w = dict(fog=50.0, fog_top=100.0, temp=0.0)
    lost = lambda z1, z2, w, f=35e9: float(air.path_loss(f, z1, z2, 10_000.0, w)[1])
    assert lost(50, 50, w) == pytest.approx(air.droplet_loss(35e9, 0) * .5 * 10) and lost(200, 200, w) == 0
    assert lost(0, 200, w) == pytest.approx(lost(50, 50, w) / 2)                  # half of the way lies in the fog
    c = dict(cloud="Low grey layer (stratus)", cloud_base=500.0, cloud_top=1500.0, cloud_water=.5, cloud_cover=100.0)
    assert lost(1000, 1000, c) > 0 == lost(100, 100, c) and lost(1000, 1000, {**c, "cloud_cover": 50.0}) == pytest.approx(lost(1000, 1000, c) / 2)
    assert lost(8500, 8500, dict(cloud="Thin high cloud (cirrus)", cloud_base=8000.0, cloud_top=9000.0, cloud_water=.03)) == 0
    assert lost(50, 50, dict(temp=15.0, humidity=58.0, rain=0.0, rain_top=3000.0)) == 0      # weather saved before fog existed


def test_fog_hides_the_aircraft_from_eyes_more_than_from_heat_seekers():
    dark = lambda wave, **w: air.light_loss(wave, 50, 50, 1000.0, w)
    assert dark(.55e-6) < .2 and dark(.55e-6, fog=1000.0, fog_top=100.0) == pytest.approx(3.912, rel=.05)      # 2% of the contrast is left where sight ends
    assert dark(4e-6, fog=1000.0, fog_top=100.0) < dark(.55e-6, fog=1000.0, fog_top=100.0)


# ---------------------------------------------------------------- reach

def gun(name, z=0.0, **k):
    return Item(1, "D", "defence", [0.0, 0.0, z], system=name, **k)


def test_systems_and_the_margin_on_guesses():
    S = defence.systems()
    assert {s.kind for s in S.values()} == set(defence.CLASSES) and all(s.source.startswith("http") for s in S.values())
    for s in S.values():
        assert s.reach == pytest.approx(s.published * (2.5 if s.guess else 1)) and (s.guidance in defence.GUIDES)
    assert any(s.guess for s in S.values()) and all(defence.first(k) in S for k in defence.CLASSES)
    assert defence.reach_of(gun("Iron Beam", reach=123.0))[0] == 123.0 and defence.reach_of(gun(None))[0] is None


def test_reach_by_height_and_weather():
    stinger = gun(defence.first("shoulder"))
    R, s = defence.reach_of(stinger)
    assert defence.farthest(stinger, None, 1000.0) == R and defence.farthest(stinger, None, s.ceiling + 1) == 0
    fog = dict(fog=50.0, fog_top=3000.0)
    assert defence.farthest(stinger, fog, 1000.0) < .5 * R
    far = gun(defence.first("long"))
    assert defence.farthest(far, fog, 1000.0) == defence.reach_of(far)[0]                  # guided by radar
    for k, s in defence.systems().items():                                                # the ring and the run agree
        d = defence.farthest(gun(k), fog, 500.0)
        if d:
            at = lambda q: defence.in_reach(gun(k), np.array([[np.sqrt(q ** 2 - 500 ** 2), 0, 500.0]]), np.zeros((1, 3)), fog)[0]
            assert d <= 500 or (at(max(d * .99, 501)) and not at(d * 1.02)), k


def test_ring_radius():
    far = gun(defence.first("long"), z=10.0)
    R = defence.reach_of(far)[0]
    assert defence.ring(far, None, 10_010.0, 0.0) == pytest.approx(np.sqrt(R ** 2 - 1e8))        # its missile has its own radar
    sam = replace(far, kind="radar")
    assert defence.ring(sam, None, 50.0, 0.0) == pytest.approx(4124 * (10 ** .5 + 50 ** .5), rel=.01)    # the horizon, 4.12 km times the roots
    assert defence.ring(sam, None, 10_010.0, 0.0, 20_000.0) == pytest.approx(np.sqrt(3e8))
    assert defence.ring(gun(defence.first("shoulder")), None, 15_000.0, 0.0) == 0


def test_states():
    f = lambda a, b, c: [defence.STATES[k] for k in defence.states(a, b, c)]
    assert f([0, 0], [0, 0], [0, 0]) == ["Clear", "Clear"]
    assert f([0, 1, 1, 0], [0, 0, 1, 0], [0, 0, 0, 0]) == ["Clear", "In range", "In range", "Passed"]
    assert f([0, 1, 1, 0], [0, 1, 1, 0], [0, 0, 1, 0]) == ["Clear", "In range", "Detected", "Detected"]        # stays red
    g = lambda hit: [defence.STATES[k] for k in defence.states([0, 1, 1, 1, 0], [0, 1, 1, 1, 0], [0, 1, 1, 1, 0], hit, np.arange(5.0))]
    assert g(2.5) == ["Clear", "Detected", "Detected", "Hit", "Hit"]
    assert g(False) == ["Clear", "Escaped", "Escaped", "Escaped", "Escaped"]


def test_every_speed_and_reaction_time_has_a_location():
    for s in defence.systems().values():
        if s.jet:
            r = next(r for r in defence._rows("defence/interceptors.csv") if r["plane"] == s.name)
            assert all(r[k + "_location"] for k in ("radius", "dash", "cruise", "missile", "missiles", "scramble")), s.name
            continue
        r = next(r for r in defence._rows("defence/systems.csv") if r["system"] == s.name)
        assert s.flies is None or r["speed_location"], s.name
        assert s.reaction is None or r["reaction_location"], s.name
    assert defence.systems()["minstral III"].manual and defence.systems()["ZU-32-2 (23 mm twin)"].manual
    assert not defence.systems()["Thor-M2"].manual


def _line(t, x0, v, z=5e3):
    return np.c_[x0 + v * t, np.zeros_like(t), np.full_like(t, z)]


def test_a_shot_meets_an_oncoming_aircraft_after_the_reaction_time_and_its_flight():
    """1000 m/s straight at a 1000 m/s missile with 20 km of reach and 5 s to react: they close at 2000 m/s."""
    t = np.linspace(0, 100, 10001)
    X, P = _line(t, -50e3, 1000.0), np.zeros((len(t), 3))
    ok = np.linalg.norm(X - P, axis=1) <= 20e3
    start = t[np.argmax(ok)]
    launch, hit, at = defence.intercept(t, X, P, start, ok, 1000.0, 5.0)
    assert launch == pytest.approx(start + 5, abs=.02)
    assert np.linalg.norm(at) == pytest.approx(1000.0 * (hit - launch), rel=1e-3)
    assert defence.intercept(t, X, P, start, ok, None, 0.0)[1] == pytest.approx(start)          # no speed published: at once


def test_an_aircraft_detected_too_late_is_safe():
    t = np.linspace(0, 100, 1001)
    X, P = _line(t, 0.0, 1000.0), np.zeros((len(t), 3))                       # flying away from the weapon
    ok = np.linalg.norm(X - P, axis=1) <= 20e3
    assert defence.intercept(t, X, P, 2.0, ok, 1000.0) is None                 # the shot can never catch up
    assert defence.intercept(t, X, P, 2.0, ok, 3000.0) is not None
    assert defence.intercept(t, X, P, 15.0, ok, 3000.0) is None                # detected 15 km out: the shot needs 10 s more, it has 5 s


def test_a_flight_past_four_radars_gives_the_four_states_on_time(tmp_path):
    """1000 m/s at 10 km, over radars that detect anything within 30 km."""
    p = Project()
    p.models.append(replace(new_shape(1, "Box"), id=1))
    p.calc["heat"] = False
    o = p.add_item("object", model=1)
    o.pos, o.path = [-100e3, 0.0, 10e3], dict(kind="constant", speed=1000.0, course=90.0, climb=0.0, points=[])
    made = []
    for y, reach in ((200e3, 25e3), (0.0, 5e3), (0.0, 20e3)):              # too far away; reach below the aircraft; both in reach
        r = p.add_item("radar", 0.0, y)
        r.pos[2], r.aim, r.limit, r.reach, r.sens = 0.0, "track", 30e3, reach, dict(mode="range", range_m=30e3, ref=1e-9)
        made.append(r)
    d = p.add_item("defence", 0.0, 0.0)
    d.reach = 15e3
    p.sim = dict(duration=200.0, samples=2001)
    res = run(p)
    A = {a["item"]: a for a in res["answers"]}
    say = lambda i, t: defence.STATES[A[i]["state"][int(round(t * 10))]]
    far, near = 100 - np.sqrt(30 ** 2 - 10 ** 2), 100 + np.sqrt(30 ** 2 - 10 ** 2)
    assert (A[made[0].id]["state"] == 0).all() and A[made[0].id]["alert"] is None
    b, c = made[1].id, made[2].id
    assert [say(b, t) for t in (far - .3, far + .3, near - .3, near + .3)] == ["Clear", "In range", "In range", "Passed"] and A[b]["reached"] is None
    inn = 100 - np.sqrt(20 ** 2 - 10 ** 2)
    assert [say(c, t) for t in (far - .3, inn - .3, inn + .3, 200)] == ["Clear", "In range", "Detected", "Hit"]
    S4 = defence.systems()[defence.RADAR_SYSTEM]
    assert inn + S4.reaction <= A[c]["launch"] + .1 and A[c]["launch"] <= A[c]["hit"] < inn + S4.reaction + 20e3 / S4.speed
    assert A[c]["alert"] == pytest.approx(far, abs=.2) and A[c]["reached"] == pytest.approx(inn, abs=.2)
    assert A[d.id]["reached"] is None or A[d.id]["reached"] > inn                           # Minstral cannot climb to 10 km, or reaches later
    assert any("top speed" in w for w in res["warnings"]) and any("educated guess" in w for w in res["warnings"])
    p.results["sim"] = dict(key=p.fingerprint(), data=res)
    p.save(tmp_path / "a.rcs")
    q = Project.load(tmp_path / "a.rcs")
    assert q.item(d.id).reach == 15e3 and q.item(d.id).system == d.system and q.fingerprint() == p.fingerprint()
    assert (np.asarray(next(a for a in q.results["sim"]["data"]["answers"] if a["item"] == c)["state"]) == A[c]["state"]).all()


def test_defence_without_a_radar_stays_clear():
    p = Project()
    p.models.append(replace(new_shape(1, "Box"), id=1))
    p.add_item("object", model=1)
    p.add_item("defence", 100.0, 0.0)
    r = run(p)
    assert (r["answers"][0]["state"] == 0).all() and any("no radar" in w for w in r["warnings"])


def test_missions():
    M = defence.missions()
    assert {"Reconnaissance", "Bombing from high up", "Fighter patrol", "Cruise missile strike"} <= set(M)
    assert M["Bombing from high up"][0]["aircraft"] == "B-21" and M["Bombing from high up"][0]["guess"] == ["height", "speed"]
    assert all(f["height"] > 0 and f["speed"] > 0 and f["source"].startswith("http") for v in M.values() for f in v)
    names = [f["aircraft"] for v in M.values() for f in v]
    assert len(set(names)) == len(names)


# ---------------------------------------------------------------- surface and glue

def test_default_glue_by_temperature():
    assert hot.glue(-50, 100).name.startswith("Supreme 10HT") and hot.glue(-50, 230).name.startswith("DOWSIL") and hot.glue(20, 900).high == 260
    m = box(Stack("Coat", layers=[Layer("PTFE", 1e-3)]))
    plies, _ = hot.wall(m, m.stacks[0], library())
    assert "glue" in {k for _, k, _, _ in hot.failures(plies, m.stacks[0], [280.0, 280.0])}
    assert "glue" not in {k for _, k, _, _ in hot.failures(plies, replace(m.stacks[0], bond=1e6), [280.0, 280.0])}


def test_the_body_skin_never_fails():
    m = box(Stack("Bare"), "Aluminium")
    plies, _ = hot.wall(m, m.stacks[0], library())
    assert plies and hot.failures(plies, m.stacks[0], [3000.0]) == []
    m = box(Stack("Coat", layers=[Layer("PTFE", 1e-3)]), INCONEL)
    plies, _ = hot.wall(m, m.stacks[0], library())
    assert all(i != 0 for i, *_ in hot.failures(plies, m.stacks[0], [2000.0, 2000.0]))


def test_pattern_adds_to_the_roughness():
    """Ribs stand half up and half down: RMS is half the depth, with no skew. Pyramids rise to points, which slow the air more."""
    plain, wedge = Stack("A", layers=[Layer("PTFE", 2e-3)]), Stack("B", layers=[Layer("PTFE", 2e-3, pattern="ribs", depth=1e-3)], tile=.01)
    assert hot.relief(plain) == 0 and hot.grain(plain) == hot.finish(plain)
    assert hot.relief(wedge) == pytest.approx(2.11 * .5e-3, rel=.02)
    assert hot.grain(wedge) == pytest.approx(np.hypot(hot.relief(wedge), hot.finish(wedge)))
    deep = replace(wedge, layers=[replace(wedge.layers[0], depth=2e-3)])
    assert hot.relief(deep) == pytest.approx(2 * hot.relief(wedge), rel=.01)
    m = box(plain)
    assert hot.key(m) != hot.key(replace(m, stacks=[wedge])) != hot.key(replace(m, stacks=[deep]))


def test_everyday_roughness_scale():
    S = hot.scale()
    mids = [np.sqrt(a * b) for _, a, b, _ in S]
    assert S[0][0] == "Mirror polish" and S[-1][0] == "Pumice stone" and S[-1][3]
    assert hot.like(3e-7) == "Mirror polish" and hot.like(5e-4) == "Red brick" and hot.like(3e-3) in ("Pumice stone", "Concrete")
    assert all(hot.like(m) == s[0] or s[0] in ("Planed wood", "Concrete") for m, s in zip(mids, S))
    assert hot.grade(6.45 * .8e-6) == "N6" and hot.grade(6.45 * 3.2e-6) == "N8" and "rougher" in hot.grade(5e-3)      # ISO 1302: Ra 0.8 is N6, 3.2 is N8


def _track(weapon, target, system, x0=-50e3, v=1000.0, n=2001):
    t = np.linspace(0, 100, n)
    X, P = _line(t, x0, v), np.zeros((n, 3))
    ok = np.linalg.norm(X - P, axis=1) <= 20e3
    return defence.Track(weapon, target, t, X, P, ok, float(t[np.argmax(ok)]), system)


def test_ammunition_is_shared_and_runs_out():
    s = replace(defence.systems()["Thor-M2"], ready=1, kill=None)
    shots, left = defence.engage([_track(1, 10, s), _track(1, 11, s, x0=-60e3)])
    assert [len(shots[(1, 10)]), len(shots[(1, 11)])] == [1, 0] and left[1] == 0
    shots, _ = defence.engage([_track(1, 10, s), _track(1, 11, s, x0=-60e3)], {1: 2})          # typed: two ready
    assert len(shots[(1, 11)]) == 1 and shots[(1, 11)][0][0] >= shots[(1, 10)][0][0] + s.between


def test_a_kill_chance_below_one_fires_until_sure():
    s = replace(defence.systems()["Panzer-S1"], ready=12)
    shots, left = defence.engage([_track(1, 10, s)])
    ks = shots[(1, 10)]
    assert s.kill == .9 and len(ks) == 2 and left[1] == 10                                   # 1 - 0.1^2 = 0.99
    assert ks[1][0] == pytest.approx(ks[0][0] + s.between, abs=.06)
    shots, _ = defence.engage([_track(1, 10, s), _track(2, 10, replace(defence.systems()["Thor-M2"], kill=None))])
    assert sum(len(v) for v in shots.values()) <= 2                                           # no shots once it is surely down


def test_every_system_has_a_speed_and_reaction_time_now():
    for s in defence.systems().values():
        assert s.flies and s.reaction is not None, s.name
        if s.manual:
            assert s.reaction >= 10 and "reaction" in s.estimated or s.name == "minstral III", s.name


def test_an_air_strip_scrambles_its_jets():
    """A jet takes off five minutes after the detection, takes the published time over the distance, and destroys what it meets."""
    from rcsrange.project import demo
    from rcsrange.simulate import run
    p = demo()
    o = next(i for i in p.items if i.kind == "object")
    size = p.extent()
    next(i for i in p.items if i.kind == "radar").system = None                             # no missiles behind the radar
    a = p.add_item("airstrip", 5_000.0, 0.0)
    assert a.kind == "defence" and a.name == "Air strip 1" and p.extent() == size          # its reach does not stretch the grid
    j = defence.systems()[a.system].jet
    assert a.system.startswith("F-35A") and j.dash == 1.6 and j.cruise == .9
    assert j.time(j.missile_range + defence.DASH + 1e5) == pytest.approx((defence.DASH / 1.6 + 1e5 / .9 + j.missile_range / 4) / defence.SOUND)
    r = run(p)["answers"]
    x = next(x for x in r if x["item"] == a.id)
    assert x["hit"] is None and "run ended" in x["why"]                                     # 120 s is too short to scramble
    o.path.update(speed=20.0)
    p.sim.update(duration=900.0, samples=91)
    x = next(x for x in run(p)["answers"] if x["item"] == a.id)
    assert x["launch"] == pytest.approx(x["reached"] + 300, abs=1) and x["chance"] == 1 and x["plane"] == a.system and len(x["shots"]) == 1
    d = np.linalg.norm(np.array(x["at"]) - a.pos)
    assert x["hit"] - x["launch"] == pytest.approx(float(j.time(d)), rel=.02)
    a.planes = {"J-20": 0}
    assert defence.reach_of(a)[0] == 0 and next(x for x in run(p)["answers"] if x["item"] == a.id)["hit"] is None
    a.planes = {"Su-35S": 1, "J-20": 1}
    assert defence.reach_of(a)[0] == pytest.approx(2.2e6)
    q = p.add_item("object", 2_000, 6_500, model=o.model)
    q.pos[2] = 800.0
    third = p.add_item("object", 2_000, 7_000, model=o.model)
    third.pos[2] = 900.0
    q.path = third.path = dict(o.path)
    got = [x for x in run(p)["answers"] if x["item"] == a.id]
    assert sorted(x["plane"] or "" for x in got) == ["", "J-20", "Su-35S"]                  # one jet for each aircraft
    assert next(x for x in got if x["plane"] is None)["why"] == "every jet was already sent"
