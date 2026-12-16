"""Answers that must stay right: checked against theory, the solver itself, or a published antenna."""
import numpy as np
import pytest

from antennalab import bands, cad, fields, links, nec, params, shielding, sketch, station, sun, terrain, windload
from antennalab.antennas import TEMPLATES, Design
from antennalab.project import Project, example


@pytest.mark.parametrize("kind", list(TEMPLATES))
def test_every_template_solves(kind):
    d = Design.new(kind, {"phased_yagi": 28.5e6, "helix": 146e6, "jpole": 146e6, "ground_plane": 146e6}.get(kind, 14.2e6))
    r = nec.of(d)
    assert r.z[0].real > 0 and 0 < r.efficiency <= 1.02 and np.isfinite(r.gain.max())


def test_wires_that_cross_are_named():
    d = Design.new("phased_yagi", 28.5e6).to_own()
    d.rows.append(["Post", "0", "0", "0", "0", "0", "1", "1 mm", "Copper", ""])
    with pytest.raises(ValueError, match="Post"):
        nec.of(d)


def test_dipole_and_jpole():
    r = nec.of(Design.new("dipole", 14.2e6))
    assert 60 < r.z[0].real < 80 and nec.facts(r)["gain"] == pytest.approx(2.1, abs=.15)
    assert nec.of(Design.new("jpole", 146e6)).swr < 1.5


def test_cebik_yagi_matches_the_article():
    r = nec.of(Design.new("phased_yagi", 28.5e6))
    q = nec.facts(r)
    assert r.swr < 1.15 and q["gain"] == pytest.approx(6.8, abs=.15) and q["front_back"] == pytest.approx(17.4, abs=1)


def cebik_sketch():
    s, el = sketch.Sketch(name="Elements"), []
    for x, h in ((0, 2540), (508, 2286), (1524, 2286)):
        el.append(s.line(s.point(x, 1 - h), s.point(x + 1, h)))
        s.rule("upright", [("i", el[-1])])
    m = [s.point(x, 3) for x in (30, 700, 1500)]
    s.rule("together", [("p", 0), ("p", m[0])])
    for k, e in zip(m, el):
        s.rule("middle", [("p", k), ("i", e)])
    for k, v in zip(m[1:], ("25 in", "64 in")):
        s.rule("up", [("p", 0), ("p", k)], "0")
        s.rule("across", [("p", 0), ("p", k)], v)
    for e, v in zip(el, ("205 in", "193 in", "190 in")):
        s.rule("length", [("i", e)], v)
    return s


def test_cebik_yagi_drawn_in_cad_gives_the_same_antenna():
    s = cebik_sketch()
    q = s.solve()
    assert q["ok"] and q["free"] == 0
    d = Design("From a sketch", "own", 28.5e6)
    sketch.to_wires(s, d, "0.375 in", "Aluminium 6061-T6")
    for r in d.rows:
        r.append("24 in: 0.375 in; 18 in: 0.3125 in; : 0.25 in")
    d.feeds, d.lines = [[1, .5, 1, 0]], [[0, 1, "250", "0", True]]
    assert nec.of(d).z[0] == pytest.approx(nec.of(Design.new("phased_yagi", 28.5e6)).z[0], abs=.1)


def test_sketch_conflict_and_solid():
    s = sketch.Sketch()
    n = s.rectangle(-30, -20, 40, 25)
    s.rule("length", [("i", n[0])], "100 mm")
    s.rule("length", [("i", n[1])], "w / 2")
    assert s.solve({"w": .12})["ok"]
    b = sketch.Body([s])
    b.add("extrude", distance="10 mm")
    shape, bad = b.build({"w": .12})
    assert not bad and cad.volume(shape) == pytest.approx(60000)
    s.rule("length", [("i", n[2])], "90 mm")
    assert not s.solve({"w": .12})["ok"]


def test_near_fields_match_the_solver():
    d = Design.new("dipole", 146e6)
    m = d.model()
    src = fields.Source.of(nec.solve(m, d.freq, power=100))
    run = nec._Run(m, d.freq)
    run.drive([1 + 0j])
    run.c.ne_card(0, 12, 1, 1, .3, .1, .2, .2, 0, 0)
    run.c.nh_card(0, 12, 1, 1, .3, .1, .2, .2, 0, 0)
    run.c.xq_card(0)
    V, I = run.read()
    k = np.sqrt(100 / (.5 * (V * I.conj()).real.sum()))
    P = np.c_[.3 + .2 * np.arange(12), np.full(12, .1), np.full(12, .2)]
    _, E, H = fields.parts(src, P)[0]
    for i, X in enumerate((E, H)):
        q = run.c.get_near_field_pattern(i)
        N = np.stack([np.array(getattr(q, "get_field_" + a)(), complex) for a in "xyz"], 1) * k
        assert np.abs(N[:12] - X).max() < .01 * np.abs(N[:12]).max()


def test_walls():
    d = Design.new("dipole", 146e6)
    src = fields.Source.of(nec.of(d))
    metal = shielding.WallType("metal", [["layer", "Perfect conductor", .001]])
    P = np.array([[40.0, 0, 0]])
    free = np.linalg.norm(fields.parts(src, P)[0][1])
    half = fields.Wall((20, -4000), (20, 4000), 4000, -4000, metal)                   # its top edge is level with the wave
    assert shielding.db(np.linalg.norm(fields.parts(src, P, [half], False)[0][1]) / free) == pytest.approx(-6.02, abs=.1)
    air = fields.Wall((20, -4000), (20, 4000), 8000, -4000, shielding.WallType("air", [["layer", "Air", .1]]))
    assert np.linalg.norm(fields.parts(src, P, [air])[0][1]) == pytest.approx(free, rel=.01)
    behind = fields.Wall((-3, -400), (-3, 400), 800, -400, metal)                     # against the mirror image
    Q = np.array([[5.0, .3, .2]])
    e = fields.total([(d.freq, *x[1:]) for x in fields.parts(src, Q, [behind])]).E
    image = src.mirrored(np.array([-3.0, 0, 0]), np.array([1.0, 0, 0]))
    assert np.allclose(np.abs(e), np.abs(fields.parts(src, Q)[0][1] - fields.parts(image, Q)[0][1]), rtol=.01, atol=1e-3)


def test_shields_lose_more_than_they_pass():
    for w in shielding.PRESETS + shielding.shields()[0]:
        q = shielding.budget(w, 1e8)[0]
        assert q["loss_db"] > -.01


def test_links():
    s, rx = terrain.Site(), links.Receiver()
    tx = links.Transmitter(0, 0, 10, 146e6, 50)
    got = [links.receive(s, tx, rx, (x, 0))["dbm"] for x in (500, 2000, 10000, 30000, 60000)]
    assert all(a > b for a, b in zip(got, got[1:]))
    assert links.free_space(100e6, 1000.0) == pytest.approx(72.4, abs=.1)
    assert links.coverage(s, tx, rx, 20000, 24, 20)["area"] > 0


def test_wind_grows_with_speed_and_wires_count():
    d = Design.new("phased_yagi", 28.5e6)
    a, b = [windload.study(d, windload.Setup(speed=v))["push"] for v in (10, 20)]
    assert b == pytest.approx(4 * a, rel=.01)
    for k in TEMPLATES:
        assert windload.study(Design.new(k, 14.2e6), windload.Setup())["push"] > 0


def test_station():
    for z in (25 + 30j, 200 - 50j):
        for n in station.l_networks(z, 50, 14e6):
            assert station.through(n, z, 14e6, 14e6) == pytest.approx(50, abs=.01)
    w, d = station.Wiring.standard(), Design.new("phased_yagi", 28.5e6)
    q = station.run(w, d.freq, 53 + 2j, 6.8)
    watts = [s["watts"] for s in q["steps"]]
    assert watts == sorted(watts, reverse=True) and not q["problems"]
    assert len(station.parts(d, w)) > 8


def test_formulas_bands_sun():
    assert params.evaluate("wavelength / 4 + 1 in", {"wavelength": 2.0}) == pytest.approx(.5254)
    with pytest.raises(ValueError):
        params.evaluate("__import__('os')")
    assert "2 m" in bands.at(146e6)[0]["name"] and bands.amateur_power(146e6)
    state = {n: s for n, s, _ in sun.conditions(150, 2, 60)}
    assert state["160 m"] < state["20 m"]


def test_project_round_trip(tmp_path):
    p = example()
    p.save(tmp_path / "a.antproj")
    assert Project.load(tmp_path / "a.antproj").to_dict() == p.to_dict()


def test_nec_file_round_trip():
    d = Design.new("yagi3", 14.2e6)
    back, _ = nec.from_nec(nec.to_nec(d))
    assert nec.of(back).z[0] == pytest.approx(nec.of(d).z[0], abs=.5)
