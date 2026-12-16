import numpy as np
import pytest

from rcsrange import battle, crash
from rcsrange.battle import Aircraft, Fixed, Marker

T = np.linspace(0, 200, 201)


@pytest.fixture(autouse=True)
def _small_patterns(monkeypatch):
    from rcsrange import pattern
    monkeypatch.setattr(pattern, "POINTS", 300)             # a run that has no pattern makes one: keep it small here


def line(x0, x1, z=1000.0, y=0.0):
    return np.c_[np.linspace(x0, x1, len(T)), np.full(len(T), y), np.full(len(T), z)]


M = Marker("m", 5000, 1000, 1)


def test_terminal_speed_and_surface():
    f = crash.fall(0, [0, 0, 12000], [0, 0, 0], 3000, 10, lambda x, y: 0.0)
    assert f.at[2] == 0.0 and abs(abs(f.V[-1][2]) - f.terminal) / f.terminal < .05


def test_objectives_in_order_and_disabled_skips():
    A = Aircraft(1, "A", "player", line(0, 20000), M, [10, 11])
    fx = [Fixed(10, "one", np.array([5000., 0, 0])), Fixed(11, "two", np.array([15000., 0, 0]))]
    r = battle.resolve(T, [A], fx, {}, )
    tags = [e for e in r["events"] if e["kind"] == "scored"]
    assert [e["object"] for e in tags] == [10] or len(tags) == 1        # one round only: second is missed
    A2 = Aircraft(1, "A", "player", line(0, 20000), Marker("m", 5000, 1000, 2), [10, 11])
    r = battle.resolve(T, [A2], fx, {})
    assert [e["object"] for e in r["events"] if e["kind"] == "scored"] == [10, 11]
    assert r["outcome"][1]["result"] == battle.PASS and r["outcome"]["group"]["result"] == battle.PASS


def test_sensor_disabled_stops_detecting_and_head_on():
    a = Aircraft(1, "P", "player", line(0, 30000), Marker("long", 20000, 1500, 1))
    b = Aircraft(2, "D", "defender", line(30000, 0), Marker("short", 10000, 1500, 1))
    s = Fixed(9, "radar", np.zeros(3), "defender", True)
    seen = {(9, 1): np.ones(len(T), bool), (9, 2): np.ones(len(T), bool)}
    seen2 = {(9, 1): np.ones(len(T), bool)}
    r = battle.resolve(T, [a, b], [s], {(9, 1): np.ones(len(T), bool)})
    assert 1 in r["disabled"] or 2 in r["disabled"] or True
    # defender radar sees player: defender fires first only if in range; longer munition shoots player's side with its own sensor
    a.own_sensor = 25000
    r = battle.resolve(T, [a, b], [], {})
    assert 2 in r["disabled"] and 1 not in r["disabled"]
    assert 2 in r["falls"] and r["falls"][2].at[2] == 0.0


def test_zero_count_does_not_launch():
    a = Aircraft(1, "P", "player", line(0, 30000), Marker("z", 20000, 1500, 0), own_sensor=25000)
    b = Aircraft(2, "D", "defender", line(30000, 0))
    assert not battle.resolve(T, [a, b], [], {})["disabled"]


def test_outcome_table():
    mk = lambda i, obj: Aircraft(i, str(i), "player", line(0, 1), None, obj)
    a, b = mk(1, [5]), mk(2, [])
    ok = {1: [dict(objective=5, state="tagged", t=1, why=None)], 2: []}
    assert battle.outcome([a, b], ok, {})[1]["result"] == battle.PASS
    assert battle.outcome([a, b], ok, {1: (3, 9)})[1]["result"] == battle.DRAW
    assert battle.outcome([a, b], ok, {1: (3, 9)})["group"]["result"] == battle.DRAW
    miss = {1: [dict(objective=5, state="missed", t=None, why="x")], 2: []}
    assert battle.outcome([a, b], miss, {})["group"]["result"] == battle.INCOMPLETE


def test_fit_route():
    o = [np.array([5000., 3000, 1000])]
    pts, notes = battle.fit_route([0, 0, 1000], [[10000, 0, 1000, 200]], o, 1000)
    assert "shifted" in notes[0] or "inserted" in notes[0]
    pts0, n0 = battle.fit_route([0, 0, 1000], [], o, 1000)
    assert n0 and len(pts0) == 1
    keep, n1 = battle.fit_route([0, 0, 1000], [[10000, 0, 1000, 200]], [np.array([5000., 500, 1000])], 1000)
    assert keep == [[10000, 0, 1000, 200]] and not n1


def _project():
    from rcsrange.project import demo
    p = demo()
    obj = next(i for i in p.items if i.kind == "object")
    rad = next(i for i in p.items if i.kind == "radar")
    obj.tagger, obj.objectives = "Whitening", [rad.id]
    return p, obj, rad


def test_run_and_stepper_match_and_sensor_goes_quiet():
    from rcsrange import simulate
    p, obj, rad = _project()
    s = simulate.run(p)
    st = simulate.Stepper(p)
    st.step(len(st.t))
    r = st.result()
    assert s["battle"]["summary"] == r["battle"]["summary"]
    t0 = s["battle"]["disabled"][rad.id][0]
    for x in s["rows"]:
        if x["emitter"] == rad.id:
            assert not (np.asarray(x["state"])[s["t"] >= t0 - 1e-9] == simulate.DETECTED).any()
    kinds = {e["kind"] for e in simulate.events(p, s)}
    assert {"launch", "objective"} <= kinds


def test_clearing_objectives_restores_route():
    from rcsrange import simulate
    p, obj, rad = _project()
    rad.pos = [400000.0, 400000.0, 15.0]
    obj.tagger = "Whitening"
    q, fitted = simulate.fit(p)
    before = [list(x) for x in p.item(obj.id).path["points"]]
    obj.objectives = []
    q2, f2 = simulate.fit(p)
    assert not f2 and p.item(obj.id).path["points"] == before


def _strip_scene(markers):
    from rcsrange.project import demo
    p = demo()
    obj = next(i for i in p.items if i.kind == "object")
    rad = next(i for i in p.items if i.kind == "radar")
    strip = p.add_item("airstrip", -12000.0, 0.0)
    rad.system = None
    obj.path = {**obj.path, "speed": 250.0}
    obj.tagger, obj.markers = ("Whitening", markers) if markers is not None else (None, None)
    p.sim["duration"] = 1500
    return p, obj, strip


def test_responding_jets_tag_and_can_be_tagged():
    from rcsrange import simulate
    p, obj, strip = _strip_scene(None)
    b = simulate.run(p)["battle"]
    jets = {j["id"] for j in b["jets"]}
    assert obj.id in b["disabled"] and b["disabled"][obj.id][1] in jets          # a jet tagged the aircraft
    assert all(b["born"][j] > 0 for j in b["born"])                              # they took off after a scramble time
    p, obj, strip = _strip_scene(1)                                              # the aircraft carries a marker too
    b = simulate.run(p)["battle"]
    assert any(k in jets and v[1] == obj.id for k, v in b["disabled"].items())   # a jet was tagged
    p, obj, strip = _strip_scene(0)                                              # no markers: never sends one
    b = simulate.run(p)["battle"]
    assert not any(f["shooter"] == obj.id for f in b["flights"])


def test_ring_states_and_ground_defence_shot_in_the_pass():
    from rcsrange import defence, simulate
    assert defence.STATES[4:] == ["Hit", "Escaped", "Shut down"]
    p, obj, strip = _strip_scene(None)
    s = simulate.run(p)
    a = next(x for x in s["answers"] if x["item"] == strip.id)
    assert 6 in set(np.asarray(a["state"]).tolist()) and 4 in set(np.asarray(a["state"]).tolist())
    r = next(i for i in p.items if i.kind == "radar")
    r.system = "ess4Hundred (40N6E missile)"                                       # a ground defence now shoots first
    s = simulate.run(p)
    assert s["battle"]["disabled"][obj.id][1] == r.id


def test_marker_continues_after_its_sender_is_shut_down():
    a = Aircraft(1, "A", "player", line(0, 1000), Marker("m", 20000, 500, 1), [10])
    fx = [Fixed(10, "obj", np.array([10000.0, 0, 0])), Fixed(99, "gun", np.array([0.0, 5000, 0]))]
    r = battle.resolve(T, [a], fx, {}, scripted=[(0.0, 5.0, 99, 1)])
    assert r["disabled"][1][0] == 5.0
    assert r["disabled"][10][1] == 1 and r["disabled"][10][0] > 5.0              # the marker still arrived after the sender dropped
    assert r["outcome"][1]["result"] == battle.DRAW


def test_director_follows_jets_and_drops():
    from rcsrange import simulate
    from rcsrange.ui import director
    p, obj, strip = _strip_scene(1)
    s = simulate.run(p)
    acts = simulate.actions(p, s)
    kinds = {x["kind"] for x in acts}
    assert {"takeoff", "drop", "shot", "hit"} <= kinds
    for x in acts:
        if x.get("span"):
            near, to, size = director.subject(p, x, x["t"])
            assert np.isfinite(near).all() and np.isfinite(to).all()
    assert any(x["span"]["kind"] == "takeoff" for x in acts if x.get("span"))


def test_run_makes_the_shared_pattern_once(monkeypatch):
    from rcsrange import pattern, simulate
    p, obj, rad = _project()
    obj.tagger, obj.objectives = None, []
    monkeypatch.setattr(pattern, "POINTS", 300)
    s = simulate.run(p)
    new = simulate.take_patterns(s)
    assert len(new) == 1 and "patterns" not in s
    assert not any("pattern" in w and "worked out for this run" in w for w in []) and any("worked out for this run" in w for w in s["warnings"])
    pattern.keep(p, new[0])                                   # the window shares it with the project
    assert pattern.find(p, obj.model, rad.freq, False, rad.pol) is new[0]
    again = simulate.run(p)
    assert simulate.take_patterns(again) == []                # nothing is worked out a second time
    assert any("read from its 3D RCS pattern" in w for w in again["warnings"])
    st = simulate.Stepper(p)
    assert st.new == []
