from dataclasses import replace

import numpy as np
import pytest

from rcsrange.const import C0
from rcsrange.materials import Material, library
from rcsrange.model import (SHAPES, Model, areas, new_shape, refine, tile_map)
from rcsrange.rcs import Body, dbsm, direction, scatter, triangle_phase, ufimtsev
from rcsrange.stack import Layer, Stack

F = 10e9
LAM = C0 / F


def shape(kind, **p):
    return replace(new_shape(1, kind, **p), mirror=None)


def test_triangle_phase():
    g = np.random.default_rng(1)
    th = np.vstack([g.normal(size=(20, 3)) * s for s in (.01, .3, 3, 20)] + [[[0, 0, 5], [1, 1, 1], [0, 1e-9, 4]]])
    n = 900
    i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    s = i + j < n
    a, b = (i[s] + 1 / 3) / n, (j[s] + 1 / 3) / n
    num = np.array([np.exp(1j * (t[0] * a + t[1] * b + t[2] * (1 - a - b))).mean() for t in th])
    assert np.allclose(triangle_phase(th), num, atol=2e-2)
    assert np.allclose(triangle_phase(th[:40]), num[:40], atol=2e-3)


@pytest.mark.parametrize("pol", ["V", "H"])
def test_plate_normal(pol):
    r = scatter(Body.of(shape("Flat plate")), F, [[0, 0, 1], [0, 0, -1]], pol=pol, edges=False)
    assert r.sigma == pytest.approx(4 * np.pi * .09 ** 2 / LAM ** 2, rel=1e-9)


def test_large_sphere():
    az = np.arange(0, 360, 20)
    s = scatter(Body.of(new_shape(1, "Sphere", radius=.2)), 3e9, direction(az, 10)).sigma
    assert dbsm(s.mean()) == pytest.approx(dbsm(np.pi * .04), abs=1.0)


def test_near_settles_to_far():
    b = Body.of(refine(shape("Flat plate"), .03))
    d = direction(0, 88)
    far = scatter(b, F, d, edges=False).sigma[0]
    e = [abs(scatter(b, F, d, r_tx=r, r_rx=r, edges=False).sigma[0] / far - 1) for r in (4, 12, 45)]
    assert e[0] > e[1] > e[2] and e[2] < .03


def test_po_equals_its_edge_waves():
    """The PO part of the wedge functions, on one pair of edges, must equal the PO surface integral."""
    import rcsrange.rcs as R
    b = Body.of(shape("Flat plate", length=.2, width=.3))
    s = np.abs(b.edges["a"][:, 0] - b.edges["b"][:, 0]) < 1e-9
    b.edges = {k: v[s] for k, v in b.edges.items()}
    orig = R.ufimtsev
    for d in (direction(10, 35), direction(25, 50), direction(70, 20)):
        for pol in "VH":
            po = scatter(b, F, d, pol=pol, edges=False).field[0]
            try:
                R.ufimtsev = lambda p, a, phi0: (lambda q: (q[2], -q[2]))(orig(p, a, True))
                ed = scatter(b, F, d, pol=pol, edges=True).field[0] - po
            finally:
                R.ufimtsev = orig
            assert ed == pytest.approx(po, rel=2e-2, abs=2e-4)


def test_fringe_is_finite_everywhere():
    for a in (1.5 * np.pi, 2 * np.pi, 1.2 * np.pi):
        p = np.linspace(.01, a - .01, 2001)
        f, g = ufimtsev(p, a)
        assert np.isfinite(f).all() and np.abs(f).max() < 60 and np.abs(g).max() < 60
    f, g = ufimtsev(np.array([np.pi / 2]), 2 * np.pi)
    assert np.abs([f, g]).max() < 1


def test_dihedral_and_trihedral():
    a = .2
    r = scatter(Body.of(shape("Two-sided corner", side=a)), F, direction(45, 0), edges=False)
    assert dbsm(r.sigma[0]) == pytest.approx(dbsm(8 * np.pi * a ** 4 / LAM ** 2), abs=.5)
    r = scatter(Body.of(shape("Three-sided corner", side=a)), F, direction(45, np.degrees(np.arctan(2 ** -.5))), edges=False)
    assert dbsm(r.sigma[0]) == pytest.approx(dbsm(12 * np.pi * a ** 4 / LAM ** 2), abs=.7)


def test_shadowing():
    a, b = shape("Flat plate"), shape("Flat plate")
    V = np.vstack([a.V, b.V + [0, 0, .5]])
    m = Model(1, "two", V, np.vstack([a.F, b.F + len(a.V)]))
    one = scatter(Body.of(a), F, [[0, 0, 1.]], edges=False, bounces=False).sigma[0]
    assert scatter(Body.of(m), F, [[0, 0, 1.]], edges=False, bounces=False).sigma[0] == pytest.approx(one)


def mats():
    m = dict(library())
    m["L"] = Material("L", [(F, 3, 0, 1, 0)], custom=True)
    m["X"] = Material("X", [(F, 4, .3, 1.5, .5)], custom=True)
    return m


def test_coating_scales_plate():
    from rcsrange.stack import flat_response
    s = Stack(layers=[Layer("X", 2e-3)])
    m = shape("Flat plate")
    m.stacks = [s]
    got = scatter(Body.of(m), F, [[0, 0, 1.]], mats=mats(), edges=False).sigma[0]
    R = flat_response(s, F, 0., mats())["R"][0]
    assert got == pytest.approx(4 * np.pi * .09 ** 2 / LAM ** 2 * R)


def test_grating_lobe_angle():
    """A pattern repeating every 0.9 wavelengths must send energy back where sin = wavelength / 2p."""
    p = .9 * LAM
    m = shape("Flat plate")
    m.stacks = [Stack(tile=p, fade=False, layers=[Layer("L", 6e-3, pattern="ribs", depth=5e-3)])]
    el = np.arange(45, 70, .25)
    s = scatter(Body.of(m), F, direction(0, el), mats=mats(), edges=False).sigma
    want = 90 - np.degrees(np.arcsin(LAM / 2 / p))
    assert el[np.argmax(s)] == pytest.approx(want, abs=.5)


@pytest.mark.parametrize("kind", SHAPES)
def test_shapes(kind):
    m = shape(kind)
    t = m.mesh()
    if kind not in ("Flat plate", "Regular polygon", "Two-sided corner", "Three-sided corner"):
        assert t.is_watertight and t.volume > 0
    assert np.isfinite(scatter(Body.of(m), 1e9, direction([0, 33], 5), max_rays=4000).sigma).all()


def test_tiles_lie_flat_and_fade():
    m = shape("Cylinder")
    m.stacks = [Stack(tile=.015, layers=[Layer("L", 3e-3, pattern="pyramids", depth=1e-3)])]
    assert len(np.unique(areas(m))) == 3
    tm = tile_map(m)
    e3 = np.linalg.norm(m.V[m.F[:, 1]] - m.V[m.F[:, 0]], axis=1)
    e2 = np.linalg.norm(tm.uv[:, 1] - tm.uv[:, 0], axis=1)
    assert np.allclose(e2, e3)                     # no stretching
    assert 0 < tm.weight.min() and tm.weight.max() <= 1


# ---------------------------------------------------------------- against independent solutions

K = 2 * np.pi / LAM


def strip_moment_method(w, a0, a, n=240):
    """Full-wave echo width of a thin metal strip, electric field along the edges, over every receiver angle a."""
    from scipy.special import hankel2
    h = w / n
    x = (np.arange(n) + .5) * h - w / 2
    D = np.abs(x[:, None] - x)
    np.fill_diagonal(D, 1)
    Z = hankel2(0, K * D)
    np.fill_diagonal(Z, 1 - 2j / np.pi * (np.log(1.781072 * K * h / 4) - 1))
    J = np.linalg.solve(Z * h, np.exp(1j * K * x * np.sin(a0)))
    return 4 / K * np.abs(np.exp(1j * K * np.outer(np.sin(a), x)) @ J * h) ** 2


def strip():
    from rcsrange.model import _grid_plate
    V, Fc = _grid_plate(4 * LAM, 60 * LAM, 2)
    return Body.of(Model(1, "strip", V, Fc)), lambda a: np.stack([np.sin(a), 0 * a, np.cos(a)], -1), 2 * (60 * LAM) ** 2 / LAM


@pytest.mark.parametrize("a0", [0, .5, 1.1])
def test_edges_match_full_wave_at_separate_angles(a0):
    b, d, scale = strip()
    a = np.radians(np.linspace(-80, 80, 41))
    ref = strip_moment_method(4 * LAM, a0, a)
    s = scatter(b, F, np.repeat(d(np.array([a0])), len(a), 0), d(a), pol="H", bounces=False).sigma / scale
    ok = ref > 1e-3 * ref.max()
    assert np.sqrt(np.mean((dbsm(s[ok]) - dbsm(ref[ok])) ** 2)) < .4


def test_sonar_edges_are_the_hard_and_soft_twins():
    from rcsrange.materials import AIR
    b, d, _ = strip()
    a, c = np.radians(np.linspace(-80, 80, 21)), 1500.0
    for st, pol in ((Stack(), "V"), (Stack(base=AIR), "H")):
        b.model.stacks = [Stack()]
        em = scatter(b, F, d(a), pol=pol).sigma
        b.model.stacks = [st]
        assert scatter(b, c / LAM, d(a), water=(1000.0, c)).sigma == pytest.approx(em, rel=.01)


def test_bounces_up_close_and_in_water():
    b = Body.of(shape("Three-sided corner", side=.2))
    u = direction(45, np.degrees(np.arctan(2 ** -.5)))
    far = 2 * b.size ** 2 / LAM
    s = [dbsm(scatter(b, F, u, r_tx=r, r_rx=r).sigma[0]) for r in (np.inf, 3.9 * far, far / 4)]
    assert s[1] == pytest.approx(s[0], abs=.15) and s[2] < s[0] - 1
    v = direction(45, 34)                                                # swapping the two ends changes little near the peak
    assert dbsm(scatter(b, F, u, v, r_tx=9., r_rx=15.).sigma[0]) == pytest.approx(dbsm(scatter(b, F, v, u, r_tx=15., r_rx=9.).sigma[0]), abs=.4)
    c = 1500.0
    b = Body.of(shape("Two-sided corner", side=.2))
    assert dbsm(scatter(b, c / LAM, direction(45, 0), water=(1000., c)).sigma[0]) == pytest.approx(dbsm(8 * np.pi * .2 ** 4 / LAM ** 2), abs=.3)


def test_grazing_rays_do_not_swamp_the_bounces():
    """One ray that lands almost edge-on once gave most of the echo here, and 26 dB too much on average."""
    b = Body.of(shape("Faceted aircraft"))
    u = direction([21.0, 160.0], 12)
    assert (np.abs(scatter(b, 9.4e9, u, edges=False).field) < 1.5).all()      # was 9.7


def test_graphics_card_agrees():
    u = direction(np.arange(0, 360, 24.), 12)
    for kind, st in (("Three-sided corner", Stack(tile=.012, layers=[Layer("Nylon", 2e-3, pattern="ribs", depth=1e-3)])),
                     ("Faceted aircraft", Stack())):
        m = shape(kind)
        m.stacks = [st]
        b = Body.of(m)
        for f, k in ((9.4e9, {}), (5e4, dict(water=(1025., 1500.))), (9.4e9, dict(r_tx=30., r_rx=20.)),
                     (9.4e9, dict(to_rx=direction(np.arange(0, 360, 24.) + 15, 5), pol_rx="H"))):
            x, y = [scatter(b, f, u, edges=False, max_rays=n, gpu=g, **k).field for g, n in ((False, 60_000), (True, 5000))]
            assert np.abs(x - y).max() < .1 * np.abs(x).max()      # single rays that land edge-on differ; the ray count matters ten times more


def test_random_rough_surface():
    """Steady and random parts of a rough metal plate, against an average over many made-up surfaces."""
    from rcsrange.tile import tile_table
    sig, L, n, side = .08 * LAM, .8 * LAM, 128, 16 * LAM
    st = Stack(base="Perfect conductor", tile=LAM / 2, layers=[Layer("Perfect conductor", 4 * sig, pattern="rough", depth=sig, corr=L)])
    th = np.radians(25)
    tab = tile_table(st, F)
    g, q = np.random.default_rng(3), 2 * np.pi * np.fft.fftfreq(n, side / n)
    H = np.exp(-(q[:, None] ** 2 + q ** 2) * L ** 2 / 8)
    H *= sig * n / np.sqrt((H ** 2).sum())
    fld = [np.exp(2j * K * np.cos(th) * np.fft.ifft2(np.fft.fft2(g.normal(size=(n, n))) * H).real) for _ in range(150)]
    steady = np.mean([x.mean() for x in fld])
    assert abs(tab.lookup(np.array([th]), np.array([0.]))[0, 0]) == pytest.approx(abs(steady), abs=.02)
    P = np.mean([np.abs(np.fft.fft2(x - steady)) ** 2 for x in fld], 0) * (side / n ** 2) ** 2
    i = int(round(2 * K * np.sin(th) / (2 * np.pi / side)))             # sideways change that sends power back
    got = tab.diffuse(np.array([th]), np.array([2 * K * np.sin(th)]))[0, 0]
    assert got == pytest.approx(np.mean([P[i, 0], P[-i, 0], P[0, i], P[0, -i]]), rel=.25)
    m = shape("Flat plate")
    m.stacks = [st]
    r = scatter(Body.of(m), F, direction(0, [90., 60.]), edges=False)
    assert 0 < r.diffuse[0] < r.sigma[0] and r.diffuse[1] > .5 * r.sigma[1]
