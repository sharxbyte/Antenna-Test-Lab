"""Mission time and run time, echoes only within a radar's range, defences alerted by their closest radar, and the heat map from
the first detection on (user, 2026-12-15)."""
import numpy as np
import pytest

from rcsrange import defence, rcs, simulate
from rcsrange.project import demo
from rcsrange.simulate import DETECTED, FAR, run
from tests.test_ui import app, spin, wait, win  # noqa: F401


def crossing():
    """An aircraft that flies through one radar's range: 20 km out at first, 5 km either side."""
    p = demo()
    p.calc["bounces"] = p.calc["heat"] = False
    r, o = p.emitters()[0], next(i for i in p.items if i.kind == "object")
    r.pos, r.limit, r.aim, r.sens = [0.0, 0.0, 10.0], 5e3, "track", dict(mode="range", range_m=5e3, ref=1e-9)
    o.pos, o.path = [-20e3, 0.0, 700.0], dict(kind="constant", speed=200.0, course=90.0, climb=0.0, points=[])
    p.sim.update(samples=61)
    return p, r, o


def test_mission_time_follows_the_flight():
    p, r, o = crossing()
    p.fit_time()
    assert p.sim["duration"] == pytest.approx(25e3 / 200, abs=6)           # until it has left the range
    o.path = dict(kind="waypoints", speed=0, course=0, climb=0, points=[[-10e3, 0.0, 700.0, 100.0], [0.0, 0.0, 700.0, 200.0]])
    p.fit_time()
    assert p.sim["duration"] == pytest.approx(150, abs=1)
    p.sim["auto"] = False
    p.sim["duration"] = 40.0
    p.fit_time()
    assert p.sim["duration"] == 40.0


def test_echo_is_worked_out_only_within_range(monkeypatch):
    p, r, o = crossing()
    p.fit_time()
    asked, real = [], rcs.scatter
    monkeypatch.setattr(simulate, "scatter", lambda b, f, d, *a, **k: (asked.append(len(d)), real(b, f, d, *a, **k))[1])
    x = run(p)["rows"][0]
    near = x["rt"] <= r.limit
    assert 0 < near.sum() < len(near) and sum(asked) == near.sum()
    assert (x["state"][~near] == FAR).all() and (x["state"][near] != FAR).all() and (np.isfinite(x["sigma"]) == near).all()
    o.pos[1] = 50e3
    asked.clear()
    assert any("never comes within range" in w for w in run(p)["warnings"]) and not asked


def test_a_defence_listens_to_its_closest_radar_only():
    p, r, o = crossing()
    p.fit_time()
    d = p.add_item("defence", 1000.0, 0.0)
    d.reach = 20e3
    get = lambda: next(a for a in run(p)["answers"] if a["item"] == d.id)
    assert get()["alert"] is not None
    d.pos[0] = 6e3                                                         # outside the radar's range: not active
    res = run(p)
    assert next(a for a in res["answers"] if a["item"] == d.id)["alert"] is None and any("closest radar" in w for w in res["warnings"])
    d.pos[0] = 1000.0
    q = p.add_item("radar", 1000.0, 500.0)                                 # closer, and blind: the other one's detection does not count
    q.limit, q.aim, q.sens = 5e3, "track", dict(mode="range", range_m=1.0, ref=1e9)
    on = defence.alerted_by(d, [r, q], np.zeros(1))
    assert on[q.id].all() and not on[r.id].any() and get()["alert"] is None


def test_run_time_changes_only_the_playback(win):                          # noqa: F811
    p, r, o = crossing()
    win.replace_project(p)
    win.show_tab(0)
    t = win.range_tab
    t.tabs.set(2)
    t.run()
    wait(win)
    key, was = p.fingerprint(), t.result()
    t.set_rate(10)
    assert t.run_w.value() == pytest.approx(p.sim["duration"] / 10, abs=.1)
    t.run_w.setValue(p.sim["duration"] / 4)
    assert t.rate == pytest.approx(4, rel=.01) and t.result() is was and not t.stale() and p.fingerprint() == key
    t.set_time(0)
    t.toggle_play()
    spin(1.0)
    t.toggle_play()
    assert 2.5 < t.t < 6                                                   # 4 mission seconds for each second


def test_heat_map_waits_for_a_detection(win):                              # noqa: F811
    p, r, o = crossing()
    win.replace_project(p)
    win.show_tab(0)
    t = win.range_tab
    t.tabs.set(2)
    t.glow.o.update(on=True, detail="Quick", count=3)
    t.glow.run()
    wait(win, 120)
    g, fresh = t.glow.result()
    x = t.result()["rows"][0]                                              # the run came with it
    seen = np.asarray(t.result()["t"])[x["state"] == DETECTED]
    assert fresh and len(g["t"]) == 3 and g["t"][0] == seen[0] and g["t"][-1] == seen[-1]
    t.set_time(0)
    assert "glow" not in t.view.actors
    t.set_time(float(seen[0]))
    assert "glow" in t.view.actors
    r.sens = dict(mode="range", range_m=1.0, ref=1e9)
    win.touch()
    t.glow.run()
    wait(win, 120)
    assert t.glow.never == t.glow.key() and "glow" not in t.view.actors


def test_runs_use_the_pattern_of_the_other_tabs(win, monkeypatch):        # noqa: F811
    from rcsrange import pattern, sphere
    p, r, o = crossing()
    p.fit_time()
    true = run(p)["rows"][0]
    win.replace_project(p)
    win.show_tab(0)
    t = win.range_tab
    t.tabs.set(2)
    t.to_profile()                                                         # set to this radar and object
    assert win.page() is win.report_tab and win.report_tab.seen() is r
    win.report_tab.opt["fineness"] = "Normal"
    win.report_tab.studies.run("all")
    wait(win, 300)
    data = p.results[pattern.NAME]["data"]
    k = np.arange(0, len(data["dirs"]), 97)
    assert np.allclose(pattern.toward(data, data["dirs"][k]), data["sigma"][k], rtol=1e-6)        # exact at its own directions
    two = p.add_item("object", 0.0, 0.0, model=o.model)                    # a second use, and another frequency kept beside the first
    p.items.remove(two)
    e2 = pattern.entry(p, o.model, sphere.all_directions(p, o.model, 1e9, pol=r.pol, points=700), 700)
    pattern.keep(p, e2)
    assert pattern.find(p, o.model, r.freq, False, r.pol)["data"] is data and pattern.find(p, o.model, 1e9, False, r.pol) is e2
    monkeypatch.setattr(simulate, "scatter", lambda *a, **k: pytest.fail("worked out again"))
    win.show_tab(0)
    t.run()
    wait(win)
    x = t.result()["rows"][0]
    near = x["rt"] <= r.limit
    assert near.any() and (np.isfinite(x["sigma"]) == near).all() and any("read from its 3D RCS pattern" in w for w in t.result()["warnings"])
    db = lambda v: np.median(10 * np.log10(v[near]))                       # the mean hangs on one step straight over the radar, in its near field
    assert abs(db(x["sigma"]) - db(true["sigma"])) < 4 and any("reads too strong" in w for w in t.result()["warnings"])
    q = p.snapshot()
    q.calc = dict(q.calc, edges=False)
    assert pattern.find(q, o.model, r.freq, False, r.pol) is None          # another setting: not passed off as the same
