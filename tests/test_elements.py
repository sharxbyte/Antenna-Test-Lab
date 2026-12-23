"""Elements across a boom placed by their centre: slid, turned whole, or split into two halves (user request of 2026-12-22)."""
import numpy as np
import pytest

from antennalab import nec, station, windload
from antennalab.antennas import Design, elements, plan_default

from tests.test_window import win  # noqa: F401  (the same window fixture)


def yagi(**plans):
    d = Design.new("phased_yagi", 28.5e6)
    for n, p in plans.items():
        q = plan_default()
        for k, v in p.items():
            q[k] = dict(q[k], **v) if isinstance(v, dict) else v
        d.placement[n.replace("_", " ")] = q
    return d


def by_name(m, n):
    return next(w for w in m.wires if w.name == n)


def test_elements_are_found_and_default_is_unchanged():
    d = yagi()
    m = d.model()
    assert [m.wires[k].name for k in elements(m)] == ["Rear driver", "Front driver", "Director"]
    d2 = yagi(Director=plan_default())
    assert [(w.a, w.b) for w in d2.model().wires] == [(w.a, w.b) for w in m.wires]


def test_whole_element_turns_and_tips_about_its_centre():
    m0 = yagi().model()
    m = yagi(Director=dict(mode="whole", turn="10", tilt="5", slide="2 in")).model()
    w0, w = by_name(m0, "Director"), by_name(m, "Director")
    c0, c = np.add(w0.a, w0.b) / 2, np.add(w.a, w.b) / 2
    assert c == pytest.approx(c0 + (2 * .0254, 0, 0))
    assert w.length() == pytest.approx(w0.length())
    d = (np.subtract(w.b, w.a)) / w.length()                             # b is the left (+y) end
    assert d[0] == pytest.approx(np.sin(np.radians(10))) and d[2] > 0     # left end forward and up
    assert m.boom[0][1][0] >= c[0]                                       # the boom still reaches it
    r = nec.of(yagi(Director=dict(mode="whole", turn="10")))
    assert np.isfinite(r.z[0]) and r.swr < 3


def test_halves_keep_feed_and_line_on_the_centre_piece():
    d = yagi(Front_driver=dict(mode="halves", left=dict(droop="20"), right=dict(droop="20")))
    m = d.model()
    names = [w.name for w in m.wires]
    assert names[1:4] == ["Front driver, centre", "Front driver, left half", "Front driver, right half"]
    assert m.feeds[0].wire == 1 and m.feeds[0].at == pytest.approx(.5)
    assert {m.lines[0].a, m.lines[0].b} == {0, 1} and m.lines[0].at_b == pytest.approx(.5)
    left, right = m.wires[2], m.wires[3]
    assert left.one_side and right.one_side
    assert sum(s for s, _ in left.taper) == pytest.approx(left.length())
    assert left.b[2] < left.a[2] and right.b[2] < right.a[2]             # both tips down
    assert left.b[1] > 0 > right.b[1]
    r = nec.of(d)
    assert np.isfinite(r.z[0]) and 20 < r.z[0].real < 120


@pytest.mark.parametrize("name", ["Rear driver", "Front driver", "Director"])
def test_straight_split_matches_the_whole_element(name):
    r0, r = nec.of(yagi()), nec.of(yagi(**{name.replace(" ", "_"): dict(mode="halves")}))
    assert abs(r.z[0] - r0.z[0]) < .05 * abs(r0.z[0])                    # the estimate stated in nec._ends
    assert nec.facts(r)["gain"] == pytest.approx(nec.facts(r0)["gain"], abs=.1)


def test_stepped_tubes_solve_at_any_length():
    """User report 2026-12-22: a 205 in half length failed with "the solver cannot take these wires" (the plain stand-in of
    the stepped tube came out 1e300 m thick near 29.1 MHz, where each half is a half wave long)."""
    IN = .0254
    for half in range(60, 251, 10):
        secs = ((24 * IN, .375 * IN), (18 * IN, .3125 * IN), (half * IN - 42 * IN, .25 * IN))
        for f in 28.5 * np.linspace(.94, 1.06, 25):
            h, r = nec.uniform(secs, float(f))
            assert .25 * IN <= r <= .375 * IN and .8 < h / (half * IN) < 1.2
    for whole in ("300 in", "410 in", "205 in"):                      # halves of 150 and 205 in, and the user's 205 in
        d = yagi()
        d.params["len1"] = whole
        z = nec.sweep(d, d.freq * np.linspace(.94, 1.06, 61))
        assert np.isfinite(z).all()
        assert np.abs(np.diff(z, 2)).max() < 1.0                       # no jump where the stand-in changes method
    assert nec.of(yagi()).z[0] == pytest.approx(53.06 + 2.14j, abs=.02)  # the article's Yagi, as before


def test_old_half_lengths_become_whole_lengths():
    from antennalab.antennas import TEMPLATES
    d = Design.from_dict(dict(name="old", kind="phased_yagi", freq=28.5e6,
                              params={**{k: v for k, _, v, _ in TEMPLATES["phased_yagi"].params if not k.startswith("len")},
                                      "half1": "102.5 in", "half2": "0.23 * wavelength", "half3": "95 in", "gap": "half1 - 1 in"}))
    assert d.params["len1"] == "205 in" and d.params["len2"] == "2 * (0.23 * wavelength)" and d.params["len3"] == "190 in"
    assert d.params["gap"] == "(len1 / 2) - 1 in" and "half1" not in d.params
    assert d.values()["gap"] == pytest.approx(101.5 * .0254)
    assert by_name(d.model(), "Rear driver").length() == pytest.approx(205 * .0254)


def test_sizes_stay_and_steer_own_wires():
    from antennalab.antennas import TEMPLATES
    d = yagi()
    own = d.to_own()
    assert own.params == d.params and own.labels["len1"][0] == "Rear driver, length"
    assert own.rows[0][2:6:3] == ["-len1 / 2", "len1 / 2"] and own.rows[1][1] == "x2" and own.rows[0][9] == "s1: r1; s2: r2; : r3"
    assert own.lines[0][2] == "line"
    for x in (d, own):
        x.params["len1"] = "220 in"
    assert nec.of(own).z[0] == pytest.approx(nec.of(d).z[0], rel=1e-9)
    for k in TEMPLATES:                                                  # every template keeps its result as own wires,
        t = Design.new(k, 14.2e6)                                        # pieces included (an end-fed half wave was 56 % off)
        assert nec.of(t.to_own()).z[0] == pytest.approx(nec.of(t).z[0], rel=1e-4), k


def test_halves_each_have_their_own_length():
    d = yagi(Director=dict(mode="halves", left=dict(length="2.7"), right=dict(length="", sweep="-15")))
    m = d.model()
    w0 = by_name(yagi().model(), "Director")
    mid = np.add(w0.a, w0.b) / 2
    assert np.linalg.norm(np.subtract(by_name(m, "Director, left half").b, mid)) == pytest.approx(2.7, rel=1e-3)
    right = by_name(m, "Director, right half")
    assert right.b[0] < right.a[0]                                       # swept back
    assert np.isfinite(nec.of(d).z[0])
    with pytest.raises(ValueError, match="inner tubes are longer"):
        yagi(Director=dict(mode="halves", left=dict(length="1"))).model()


def test_split_elements_carry_into_own_wires_wind_and_parts():
    d = yagi(Director=dict(mode="halves", left=dict(droop="10"), right=dict(droop="10")), Rear_driver=dict(turn="5", mode="whole"))
    z = nec.of(d).z[0]
    own = d.to_own()
    assert any(r[9].startswith(">") for r in own.rows)
    assert nec.of(own).z[0] == pytest.approx(z, rel=1e-3)
    assert windload.study(d, windload.Setup())["push"] > 0
    assert len(station.parts(d)) > 3
    for k in (3, 5):                                                     # Yagis of plain tubes split too
        y = Design.new(f"yagi{k}", 144e6)
        q = plan_default()
        q.update(mode="halves", left=dict(length="", sweep="0", droop="30"), right=dict(length="", sweep="0", droop="30"))
        y.placement["Reflector"] = q
        assert np.isfinite(nec.of(y).z[0])


def test_window_asks_and_splits(win, monkeypatch):
    from antennalab.check import spin
    from antennalab.ui.common import Formula
    app, w = win
    tab = w.pages[0]
    w.tabs.set(0)
    spin(app, w)
    tab._pick_element("Director")
    spin(app, w)
    monkeypatch.setattr(tab, "_ask_how", lambda n: "halves")
    box = next(f for f in tab.panel.findChildren(Formula) if f.tip.startswith("About the boom"))
    box.setText("10")
    box.editingFinished.emit()
    spin(app, w)
    q = tab.p.design.placement["Director"]
    assert q["mode"] == "halves" and q["left"]["droop"] == "-10" == q["right"]["droop"]
    assert "Director, left half" in [x.name for x in tab.model.wires]
    tab._join("Director")
    spin(app, w)
    assert "Director" not in tab.p.design.placement
    monkeypatch.setattr(tab, "_ask_how", lambda n: "whole")
    box = next(f for f in tab.panel.findChildren(Formula) if f.tip.startswith("In its own plane"))
    box.setText("8")
    box.editingFinished.emit()
    spin(app, w)
    assert tab.p.design.placement["Director"]["mode"] == "whole"
    assert by_name(tab.model, "Director").a[0] != by_name(tab.model, "Director").b[0]
