"""Step-by-step range runs, the timeline's markers and the growing grid (ROADMAP §6)."""
import numpy as np
import pytest

from rcsrange.project import Project, demo


def test_grid_holds_the_whole_path():
    p = Project()
    r = p.add_item("radar", 0, 0)
    r.limit = 5000.0
    o = p.add_item("object", 1000, 0)
    o.path.update(kind="constant", speed=300.0, course=90.0, climb=0.0)
    p.sim["duration"] = 100.0
    assert p.extent() >= 1000 + 300 * 100 - 1


def small():
    from tests.test_range import project
    p = project()
    p.sim["samples"] = 17
    return p


def test_step_by_step_equals_full_run():
    from rcsrange import simulate
    p = small()
    full = simulate.run(p.snapshot())
    s = simulate.Stepper(p)
    for upto in (1, 2, 7, 12, 17):
        s.step(upto)
    got = s.result()
    assert got["done"] == 17 and len(got["rows"]) == len(full["rows"])
    for a, b in zip(full["rows"], got["rows"]):
        assert np.array_equal(a["state"], b["state"])
        assert np.allclose(a["sigma"], b["sigma"], equal_nan=True, rtol=1e-6)
        assert np.allclose(a["margin"], b["margin"], equal_nan=True, rtol=1e-6)
    assert len(full["answers"]) == len(got["answers"])
    for a, b in zip(full["answers"], got["answers"]):
        assert (a["item"], a["object"], a["alert"], a["launch"]) == (b["item"], b["object"], b["alert"], b["launch"])
        assert np.array_equal(a["state"], b["state"])


def test_path_change_ahead_keeps_flown_part():
    from rcsrange import simulate
    p = small()
    s = simulate.Stepper(p)
    s.step(8)
    before = [x["margin"][:8].copy() for x in s.rows]
    o = next(i for i in p.items if i.kind == "object")
    q = p.snapshot()
    qo = q.item(o.id)
    qo.path["climb"] = qo.path.get("climb", 0.0) + 20.0
    s.replan(q)
    assert s.done == 8 and all(np.array_equal(a, x["margin"][:8], equal_nan=True) for a, x in zip(before, s.rows))
    assert np.isnan(s.rows[0]["margin"][8:]).all()
    s.step(17)
    assert np.isfinite(s.rows[0]["margin"][8:]).any()
    m = q.models[0]
    q.models[0] = type(m)(**{**m.__dict__, "name": m.name})               # same model: still the same scene
    q.calc["bounces"] = True                                               # a setting that changes echoes clears it
    with pytest.raises(ValueError):
        s.replan(q)


def test_spikes_are_glints_over_a_low_median():
    from rcsrange.simulate import spikes
    a = np.arange(100) * .5                                  # half a degree per sample
    m = np.full(100, -6.0)
    m[40] = 3.0                                              # one glint
    m[70:90] = 2.0                                           # a broad lobe: its median is over the level too
    g = spikes(m, a)
    assert g[40] and not g[70:90].any() and g.sum() == 1


def test_events_mark_rings_detections_and_spikes():
    from rcsrange import simulate
    p = small()
    r = simulate.run(p.snapshot())
    ev = simulate.events(p, r)
    assert all(a["t"] <= b["t"] for a, b in zip(ev, ev[1:]))
    kinds = {e["kind"] for e in ev}
    assert kinds <= {"enter", "leave", "detected", "lost", "spike"}
    for x in r["rows"]:
        s = np.asarray(x["state"]) == simulate.DETECTED
        flips = int((s[1:] != s[:-1]).sum())
        assert flips == sum(e["kind"] in ("detected", "lost") and e["item"] == x["receiver"] and e["object"] == x["object"] for e in ev)


def test_step_results_are_saved(tmp_path):
    from rcsrange import simulate
    from rcsrange.project import Project
    p = small()
    s = simulate.Stepper(p)
    s.step(5)
    p.results["sim"] = dict(key=p.fingerprint(), data=s.result())
    p.save(tmp_path / "s.rcsproj")
    q = Project.load(tmp_path / "s.rcsproj")
    d = q.results["sim"]["data"]
    assert d["done"] == 5 and np.array_equal(np.asarray(d["rows"][0]["state"]), s.rows[0]["state"])
    f = d["flown"]
    pos = np.asarray((f.get(p.items[0].id) or next(iter(f.values())))["pos"], float)
    assert np.isfinite(pos[:5]).all() and np.isnan(pos[5:]).all()
