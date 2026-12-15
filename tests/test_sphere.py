"""The echo in every direction: the engine, the graphics card's share of it, and the three graphs."""
from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QPushButton

from rcsrange import gpu, rcs as R, sphere as S
from rcsrange.const import C0
from rcsrange.materials import library
from rcsrange.model import new_shape, refine
from rcsrange.project import Project
from rcsrange.rcs import Body, dbsm, scatter, unit
from rcsrange.stack import Layer, Stack
from rcsrange.ui.plots import RingPlot
from tests.test_ui import app, spin, wait, win  # noqa: F401
from tests.test_ui_report import rep, text  # noqa: F401


def project(kind, **k):
    p = Project()
    p.models.append(new_shape(p.new_id(), kind, **k))
    return p, p.models[0].id


def test_directions_and_their_shares():
    P = S.ball(3)
    assert len(P) == 642 and np.allclose(np.linalg.norm(P, axis=1), 1)
    for a in np.eye(3):
        assert np.abs(P @ a).max() == pytest.approx(1)
    w = S.weights(P, S.web(P))
    assert w.sum() == pytest.approx(1) and w.max() / w.min() < 1.6
    assert w[P[:, 2] > .5].sum() == pytest.approx(.25, abs=.01)                      # a cap of height h holds h / 2


def test_ball_is_even_and_the_limit_works():
    p, m = project("Sphere", radius=.2)
    r = S.all_directions(p, m, 3e9, points=1500)
    v = S.level(r, r["sigma"])
    assert v.mean() == pytest.approx(dbsm(np.pi * .04), abs=.6) and np.ptp(v) < 2.5
    none, every = S.failures(r, v.max() + 1), S.failures(r, v.min() - 1)
    assert none["share"] == 0 and not none["worst"] and not len(S.contour(r, v.max() + 1))
    assert every["share"] == pytest.approx(1)


def test_plate_peaks_and_rings_agree():
    p, m = project("Flat plate")
    r = S.all_directions(p, m, 10e9, points=3000, limit=0)
    v = S.level(r, r["sigma"])
    bad = S.failures(r, v.max() - 3)
    assert sorted(round(x[2]) for x in bad["worst"]) == [-90, 90]                    # straight above and below
    assert v.max() == pytest.approx(dbsm(4 * np.pi * .09 ** 2 / (C0 / 10e9) ** 2), abs=.1)
    top, side = S.level(r, r["top"]), S.level(r, r["side"])
    n = len(top)
    nose = v[np.argmax(r["dirs"] @ [1, 0, 0])]
    assert top[0] == pytest.approx(side[0], abs=.01) and top[0] == pytest.approx(nose, abs=.05)
    assert top[n // 2] == pytest.approx(side[n // 2], abs=.01)
    assert side[n // 4] == pytest.approx(v[np.argmax(r["dirs"] @ [0, 0, 1])], abs=.05)
    c = S.contour(r, v.max() - 10)
    assert len(c) and (np.abs(c[..., 2]) > .9).all()


@pytest.mark.parametrize("water", [None, (1025.0, 1500.0)])
def test_card_agrees_with_the_processor(water):
    coat = Stack("Coat", layers=[Layer("Carbonyl iron in silicone rubber, 60% iron by mass", 2e-3)])
    b = Body.of(refine(replace(new_shape(1, "Faceted aircraft"), stacks=[coat]), .5))
    d = unit(np.random.default_rng(3).normal(size=(12, 3)))
    f = 2e4 if water else 3e9
    k = 2 * np.pi * f / (1500.0 if water else C0)
    t = gpu.Tracer(b, b.model.stacks, {}, [0], f, water, library())
    far = 2 * b.size ** 2 * k / (2 * np.pi)
    e = np.roll(d, 1, 0)
    for pol, back, rt, rr in (("V", d, np.inf, np.inf), ("H", d, np.inf, np.inf), ("V", e, np.inf, np.inf), ("H", e, 60.0, 90.0), ("V", d, 60.0, 60.0)):
        look = np.array([R._look(b, b.model.stacks, {}, [0], f, k, u, v, rt, rr, far, pol, pol, water, library(), [])[0].sum() for u, v in zip(d, back)])
        card = np.array([t.faces(k, u, v, rt, rr, pol, pol, water) for u, v in zip(d, back)])
        assert np.abs(card - look).max() < 2e-3 * np.abs(look).max()
        slow = scatter(b, f, d, back, rt, rr, pol, water, edges=False, max_rays=60_000, gpu=False).field - look
        fast = np.array([t.bounces(k, u, v, rt, rr, pol, pol, water, 60_000)[0] for u, v in zip(d, back)])
        assert np.abs(slow - fast).max() < .02 * max(np.abs(look).max(), np.abs(slow).max())


@pytest.mark.parametrize("water", [None, (1025.0, 1500.0)])
def test_many_receivers_in_one_launch_equal_one_launch_each(water, monkeypatch):
    """The heat map asks the card for every spot at once (2026-12-14: one call per spot cost about 2 ms each, and left
    the card 83% idle). The sums must be those of one call per spot, in batches too."""
    from tests.aircraft import jet
    b = Body.of(jet())
    f = 2e4 if water else 3e9
    k = 2 * np.pi * f / (1500.0 if water else C0)
    t = gpu.Tracer(b, b.model.stacks, {}, list(np.unique(b.model.face_stack)), f, water, library())
    dt = unit(np.array([.8, .3, .5]))
    drs = unit(np.random.default_rng(5).normal(size=(9, 3)))
    drs[0] = dt                                                         # one receiver beside the emitter
    for rt, rrs in ((np.inf, np.full(9, np.inf)), (60.0, np.r_[np.full(4, 90.0), np.full(5, np.inf)])):
        for pol in ("V", "H"):
            one = np.array([t.faces(k, dt, d, rt, r, pol, pol, water) for d, r in zip(drs, rrs)])
            assert np.allclose(t.faces_many(k, dt, drs, rt, rrs, pol, pol, water), one, rtol=1e-6, atol=1e-12)
            one = np.array([t.bounces(k, dt, d, rt, r, pol, pol, water, 20_000)[0] for d, r in zip(drs, rrs)])
            assert np.abs(one).max() > 0
            monkeypatch.setattr(gpu, "BATCH_BYTES", 8 * 20_000 * 2)    # small batches: two receivers a launch
            many, warn = t.bounces_many(k, dt, drs, rt, rrs, pol, pol, water, 20_000)
            monkeypatch.undo()
            assert np.allclose(many, one, rtol=1e-6, atol=1e-12)


def test_three_graphs(rep):                                                # noqa: F811
    t = rep
    t.opt["fineness"] = "Quick"
    t.show_result()
    t.studies.go.click()
    wait(t.win, 300)
    spin(.2)
    r, fresh = t.studies.result("all")
    assert fresh and len(t.panel.findChildren(RingPlot)) == 2 and t.side.isVisible() and "p_echo" in t.view.actors
    assert "over -30 dBsm" in text(t) and t.studies.limit() == -30
    top = S.level(r, r["sigma"]).max()
    t.studies.set_limit(round(float(top)) + 1)
    spin(.2)
    assert "No direction is over" in text(t) and "p_edge" not in t.view.actors
    t.studies.set_limit(round(float(top)) - 5)
    spin(.2)
    assert "p_edge" in t.view.actors and t.studies.point(QPointF(t.view.width() / 2, t.view.height() / 2)) is not None
    t.flip_full()
    spin(.2)
    assert not t.panel.isVisible() and t.view.isVisible()
    t.flip_full()
    spin(.2)
    t.studies.fill("top")
    spin(.2)
    assert len(t.panel.findChildren(RingPlot)) == 1 and not t.side.isVisible()
    t.studies.fill(None)
    spin(.2)
    next(b for b in t.panel.findChildren(QPushButton) if b.text().startswith("1:")).click()
    wait(t.win)
    spin(.2)
    assert t.paint == "cause" and "azimuth" in t.side_title.text() and not t.tools.isVisible()
    t.opt["fineness"] = "Normal"
    t.show_result()
    assert "for the normal setting" in text(t) and "Out of date" not in text(t)
    t.win.flip_calc("edges")
    spin(.2)
    assert "Out of date" in text(t)


def test_sonar_uses_target_strength():
    p, m = project("Sphere", radius=.5)
    r = S.all_directions(p, m, 2e4, sonar=True, points=700)
    assert S.level(r, r["sigma"]).mean() == pytest.approx(20 * np.log10(.5 / 2), abs=.6)       # a hard ball: a quarter of its radius squared
    assert S.default_limit(True)[0] == 15 and S.default_limit(False)[0] == -30


def test_lobes_are_rounded_and_keep_the_height_of_a_strong_echo():
    import trimesh
    d = S.ball(4)
    x = np.full(len(d), .2)
    k = int(np.argmax(d[:, 0]))
    x[k] = 1.0                                         # one very narrow, strong echo
    P, T, h, src = S.lobes(d, x)
    assert trimesh.Trimesh(P * (1 + h)[:, None], T, process=False).is_watertight
    off = np.degrees(np.arccos(np.clip(P @ d[k], -1, 1)))
    assert h.max() > .9 and off[h.argmax()] < 1 and src[h.argmax()] == k
    assert h[np.abs(off - 6) < 1].min() > .6           # round, not a needle
    assert np.allclose(h[off > 25], .2, atol=.03)      # and only there
