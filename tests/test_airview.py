"""Contours and shock surfaces from the airflow file (rcsrange/airview.py, ROADMAP §15)."""
import numpy as np
import pytest

from rcsrange import airview

G = 1.4


def _field(mach_of_x, rho_of_x=None, p_of_x=None, M=2.0, n=(41, 21, 21)):
    """An airflow file's arrays for air along +x whose state depends on x only."""
    x, y, z = np.linspace(-1, 1, n[0]), np.linspace(-.5, .5, n[1]), np.linspace(-.5, .5, n[2])
    X = np.broadcast_to(x[None, None, :], (n[2], n[1], n[0]))
    rho = rho_of_x(X) if rho_of_x else np.ones_like(X)
    p = p_of_x(X) if p_of_x else np.full_like(X, 1 / G)
    a = np.sqrt(G * p / rho)
    speed = mach_of_x(X) * a                                         # over the free speed of sound
    vel = np.stack([speed / M, 0 * X, 0 * X])                       # stored over the wind speed
    cp = (G * p - 1) / (G * M ** 2 / 2)
    return dict(x=x, y=y, z=z, half=np.array(False), y0=np.array(0.0), mach_free=np.array(M), density=rho, velocity=vel,
                cp=cp, mach=mach_of_x(X), inside=np.zeros(X.shape, bool))


def _normal_shock(M1=2.0):
    """Rankine-Hugoniot jump at x = 0, smeared over a few cells as a solver would."""
    r = (G + 1) * M1 ** 2 / ((G - 1) * M1 ** 2 + 2)
    p2 = 1 + 2 * G / (G + 1) * (M1 ** 2 - 1)
    M2 = np.sqrt((1 + (G - 1) / 2 * M1 ** 2) / (G * M1 ** 2 - (G - 1) / 2))
    s = lambda X: .5 * (1 + np.tanh(X / .05))                       # noqa: E731  0 ahead, 1 behind
    return _field(lambda X: M1 + (M2 - M1) * s(X), lambda X: 1 + (r - 1) * s(X), lambda X: (1 + (p2 - 1) * s(X)) / G, M=M1)


def test_a_normal_shock_is_found_where_it_stands():
    V, F = airview.shock_surfaces(_normal_shock())
    assert len(F) > 50
    assert np.abs(V[:, 0]).max() < .1                                 # a plane at x = 0, within a cell or two
    assert np.ptp(V[:, 1]) > .8 and np.ptp(V[:, 2]) > .8               # across the whole box


def test_smooth_air_has_no_shock():
    d = _field(lambda X: 1.5 + .2 * X, M=1.5)                         # supersonic, but the pressure does not jump
    V, F = airview.shock_surfaces(d)
    assert len(F) == 0


def test_mach_contours_sit_where_the_mach_number_is_theirs():
    d = _field(lambda X: 1 + .5 * X, M=1.0)
    V, segs, val = airview.contours(d, axis=1, levels=5)
    assert len(segs) > 10
    assert np.abs(V[:, 1]).max() < 1e-9                               # on the middle plane
    assert V[:, 0] == pytest.approx((val - 1) / .5, abs=1e-6)          # Mach 1 + x / 2: each line at its own x


def test_no_lines_inside_the_model():
    d = _field(lambda X: 1 + .5 * X, M=1.0)
    x, y, z = d["x"], d["y"], d["z"]
    Z, Y, X = np.meshgrid(z, y, x, indexing="ij")
    d["inside"] = (X ** 2 + Z ** 2) < .3 ** 2                         # a rod across the box
    V, segs, _ = airview.contours(d, axis=1, levels=7)
    mid = V[segs].mean(1)
    assert len(segs) and ((mid[:, 0] ** 2 + mid[:, 2] ** 2) > .25 ** 2).all()


def test_lift_on_each_face_adds_up_and_spreads_along_the_span():
    from rcsrange import section
    from rcsrange import wind as W
    from tests.aircraft import wing
    V, F = wing(section.naca("0012"), 1.5, 1)
    b = W.prepare(V, F, 1200)
    r = W.Quick(b, .3).run(4, re=np.inf)
    lift, drag = airview.surface_loads(b.V, b.F, r.cp, 4, 0)
    area = W.geometry(b.V, b.F)[2]
    assert (lift * area).sum() / b.area == pytest.approx(r.lift, rel=.05)   # the pressure lift: the quick method's, with no friction
    y, per = airview.span_loading(b.V, b.F, r.cp, 4, 0)
    assert (per * np.diff(np.linspace(y[0] - (y[1] - y[0]) / 2, y[-1] + (y[1] - y[0]) / 2, len(y) + 1))).sum() == pytest.approx(
        (lift * area).sum(), rel=1e-6)
    mid, tip = per[len(per) // 2], per[[0, -1]]
    assert mid > tip.max() > 0                                              # most in the middle, falling off to the tips


def test_a_vortex_is_found_round_its_core():
    n = (41, 41, 41)
    d = _field(lambda X: np.ones_like(X), M=1.0, n=n)
    x, y, z = d["x"], d["y"], d["z"]
    Z, Y, X = np.meshgrid(z, y, x, indexing="ij")
    r2 = Y ** 2 + Z ** 2
    swirl = 3 * np.exp(-r2 / .1 ** 2)                                       # a Lamb-Oseen-like core along x, 0.1 across
    d["velocity"] = np.stack([np.ones_like(X), -swirl * Z, swirl * Y])
    V, F = airview.vortices(d, size=1.0)
    assert len(F) > 20
    assert np.hypot(V[:, 1], V[:, 2]).max() < .2 and np.ptp(V[:, 0]) > 1.5   # a tube round the x axis, the box's length
    d["velocity"] = np.stack([np.ones_like(X), 0 * X, 0 * X])
    assert len(airview.vortices(d, size=1.0)[1]) == 0
