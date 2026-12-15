
import numpy as np
import pytest

from rcsrange import report, simulate
from rcsrange import terrain
from rcsrange.const import C0, Cancelled
from rcsrange.materials import Material
from rcsrange.model import morph, new_shape, refine
from rcsrange.physics import (knife_edge, ridge_loss)
from rcsrange.project import Project, demo
from rcsrange.stack import Layer, Stack
from rcsrange.terrain import HeightMap, Site


def test_ridge():
    d = np.linspace(0, 10_000, 201)
    g = np.zeros(201)
    g[100] = 50
    lam = .03
    v = 50 * np.sqrt(2 * 10_000 / (lam * 5000 ** 2))
    loss, hidden = ridge_loss(d, g, 0, 0, lam, curved=False)
    assert hidden and loss == pytest.approx(float(knife_edge(v)), abs=.2)
    assert float(knife_edge(0)) == pytest.approx(6.0, abs=.1)
    assert ridge_loss(d, np.zeros(201), 500, 500, lam) == (0.0, False)


def test_fetch_map_covers_the_full_range_grid(tmp_path, monkeypatch):
    import tifffile
    import urllib.error

    monkeypatch.setattr(terrain, "user_dir", lambda: tmp_path)
    cache = tmp_path / "maps"
    cache.mkdir()
    tile = terrain.tile_name(0, 0, fine=False)
    tifffile.imwrite(cache / f"{tile}.tif", np.full((2, 2), 125, dtype=np.int16))

    asked = []

    def missing_tile(url, timeout=60):
        asked.append(url)
        raise urllib.error.HTTPError(url, 404, "Not found", None, None)

    height_map = terrain.fetch_map(0, 0, terrain.MAX_FETCH_WIDTH_M, opener=missing_tile)
    assert height_map.size() == pytest.approx((1_224_000, 1_224_000))
    assert len(asked) == 12 * 12 - 1                                 # every one-degree square but the cached one
    with pytest.raises(ValueError, match="1,224 km"):
        terrain.fetch_map(0, 0, terrain.MAX_FETCH_WIDTH_M + 1, opener=missing_tile)


def test_fetch_map_can_be_stopped_between_tiles(tmp_path, monkeypatch):
    monkeypatch.setattr(terrain, "user_dir", lambda: tmp_path)
    with pytest.raises(Cancelled):
        terrain.fetch_map(0, 0, 5000, opener=lambda *a, **k: pytest.fail("download was not cancelled"),
                          stop=lambda: True)


def absorber():
    return Material("Rubber", [(9.41e9, 7, .03, 1.6, .9)], custom=True)


def project():
    p = demo()
    p.materials["Rubber"] = absorber()
    p.sim["samples"] = 21
    p.calc["bounces"] = False
    return p


def test_save_and_reload(tmp_path):
    p = project()
    m = refine(new_shape(p.new_id(), "Box"), .1)
    m = morph(m, [0], [.01, .02, .03])
    m.locked = np.arange(len(m.V)) == 3
    m.stacks = [Stack("Skin", tile=.015, layers=[Layer("Rubber", 2e-3, pattern="pyramids", depth=1e-3, sculpt=np.random.rand(48, 48) * 1e-4)])]
    p.models.append(m)
    p.site = Site("mixed", map=HeightMap(np.random.default_rng(0).normal(size=(60, 70)).cumsum(0) * 10, 30, 30, -1000, -900, "m", "c"))
    p.site.strokes = p.site.stroke("raise", 0, 0, 500, 40)
    p.view = dict(tab=1, camera=[1, 2, 3])
    r = simulate.run(p)
    p.results["sim"] = dict(key=p.fingerprint(), data=r)
    p.save(tmp_path / "a.rcsproj")
    q = Project.load(tmp_path / "a.rcsproj")
    assert q.fingerprint() == p.fingerprint() == q.results["sim"]["key"]
    a, b = p.models[1], q.models[1]
    assert (a.V == b.V).all() and (a.F == b.F).all() and (a.locked == b.locked).all() and (a.first[0] == b.first[0]).all()
    assert (a.stacks[0].layers[0].sculpt == b.stacks[0].layers[0].sculpt).all()
    x = np.linspace(-900, 900, 50)
    assert (p.site.height(x, x) == q.site.height(x, x)).all()
    assert q.view == p.view and q.next_id == p.next_id
    assert np.array_equal(q.results["sim"]["data"]["rows"][0]["state"], r["rows"][0]["state"])


def test_flat_project_is_small(tmp_path):
    demo().save(tmp_path / "d.rcsproj")
    assert (tmp_path / "d.rcsproj").stat().st_size < 3000
    (tmp_path / "bad.rcsproj").write_bytes(b"junk")
    with pytest.raises(ValueError):
        Project.load(tmp_path / "bad.rcsproj")


def test_simulation_states():
    p = project()
    r = simulate.run(p)["rows"][0]
    assert r["state"].shape == (21,) and np.isfinite(r["sigma"]).all()
    # exact range rate: closing speed along the line of sight, doubled
    o, e = p.items[1], p.items[0]
    t = np.linspace(0, 120, 21)
    X, v = o.position(t) - e.pos, o.position(1.)[0] - o.position(0.)[0]
    want = -2 * (X @ v) / np.linalg.norm(X, axis=1) * e.freq / C0
    assert r["doppler"][5:15] == pytest.approx(want[5:15], rel=2e-3)
    # 40 dB for each tenfold distance, once far enough for flat wavefronts
    p.models[0] = new_shape(p.models[0].id, "Box")
    p.items[1].path["kind"] = "still"
    p.sim["samples"] = 2
    p.items[0].pos, p.items[0].aim = [0, 0, 5000.], "track"
    got = []
    for d in (3e3, 3e4):
        p.items[1].pos = [0., d, 5000.]
        got.append(simulate.run(p)["rows"][0]["margin"][0])
    assert got[0] - got[1] == pytest.approx(40, abs=.2)
    # a hill hides it
    p.items[0].pos, p.items[1].pos = [0., 0., 10.], [0., 2e4, 100.]
    p.site.strokes = [["raise", 0, 1e4, 3000, 900]]
    assert (simulate.run(p)["rows"][0]["state"] == simulate.HIDDEN).all()


def test_object_continues_on_heading_or_past_the_end_of_a_line_path():
    p = Project()
    it = p.add_item("object")
    assert it.path["kind"] == "constant"
    assert not it.moving()
    it.pos[2] = 5.0
    it.path.update(speed=20.0, course=90.0)
    assert it.moving()
    assert np.allclose(it.position([0.0, 1.0]), [[0, 0, it.pos[2]], [20, 0, it.pos[2]]])
    it.path = dict(kind="waypoints", speed=0.0, course=0.0, climb=0.0, points=[[100.0, 0.0, 5.0, 10.0]])
    assert it.position([15.0])[0] == pytest.approx([150.0, 0.0, 5.0])


def test_report_adds_up(tmp_path):
    p = project()
    m = new_shape(p.new_id(), "Box")
    p.models.append(m)
    f = 9.41e9
    r = report.make(p, m.id, f, n=24)
    assert r["total_db"] == 0 and not r["rows"]
    m.stacks = [Stack("Skin", layers=[Layer("Rubber", 2e-3)])]
    r = report.make(p, m.id, f, n=24)
    assert r["total_db"] > 1 and r["rows"][0]["percent"] == pytest.approx(100) and r["rows"][0]["material_percent"] == 100
    m.stacks = [Stack("Skin", tile=.016, layers=[Layer("Rubber", 2e-3), Layer("Nylon", 2e-3, pattern="pyramids", depth=1.5e-3)])]
    r = report.make(p, m.id, f, n=24)
    assert sum(x["db"] for x in r["rows"]) == pytest.approx(r["total_db"], abs=1e-9)
    assert r["rows"][1]["geometry_db"] != 0
    report.to_html(r, tmp_path / "r.html")
    report.to_csv(r, tmp_path / "r.csv")
    assert "Rubber" in (tmp_path / "r.html").read_text(encoding="utf-8")
