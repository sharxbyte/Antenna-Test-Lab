"""The quick airflow method on models with open space between parts, the air drawn ahead of and behind the model,
and the nose found on import (ROADMAP §9)."""
import numpy as np
import trimesh

from rcsrange import model as M
from rcsrange import section, tunnel
from rcsrange import wind as W
from tests.aircraft import delta, wing

O = dict(mach=.2, alpha=4.0, beta=0.0, height=0.0, warmer=0.0, method="Quick", detail="Quick", curve=False)


def _two(V, F, V2, F2):
    return np.vstack([V, V2]), np.vstack([F, F2 + len(V)])


def test_open_space_between_parts_is_not_filled_in():
    V, F = wing(section.naca("0012"), 3, 1)
    one = W.prepare(V, F, 1200)
    assert not any("own surface" in n for n in one.note)               # one closed wing keeps the usual grid
    up = V + [0, 0, .6]
    b = W.prepare(*_two(V, F, up, F), 1200)                           # two wings, one above the other, with air between
    assert any("own surface" in n for n in b.note)
    assert abs(b.wet - 2 * one.wet) < .02 * b.wet
    lo = W._volume(V, F)
    assert W._volume(b.V, b.F) < 2.1 * lo                               # the space between them stays open
    span = np.ptp(V[:, 1])
    along = np.linalg.norm(b.V[b.tails[:, 0]] - b.V[b.tails[:, 1]], axis=1).sum()
    assert abs(along / (2 * span) - 1) < .05                         # the wake leaves the whole span of both wings
    single = W.Quick(one, .2).run(4, re=np.inf).lift
    both = W.Quick(b, .2).run(4, re=np.inf).lift
    assert 1.1 * single < both < 2.0 * single                          # two wings over one area lift more, but less than twice


def test_split_long_keeps_the_surface_closed():
    V, F = wing(section.naca("0012"), 3, 1, ny=6)
    V2, F2 = W.split_long(V, F, .1)
    E = np.sort(F2[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    _, n = np.unique(E, axis=0, return_counts=True)
    assert (n == 2).all()
    assert np.linalg.norm(V2[F2] - np.roll(V2[F2], 1, 1), axis=2).max() <= .1 + 1e-9
    assert abs(W._volume(V2, F2) / W._volume(V, F) - 1) < 1e-9


def test_field_around_the_model_matches_the_panels():
    V, F = wing(section.naca("0012"), 3, 1)
    b = W.prepare(V, F, 600)
    q = W.Quick(b, .2)
    U = W.wind_vector(4)
    phi, gam = q.potential(U)
    f = W.QuickField(q, 4)
    sq = f.sq
    p, r = b.V[b.tails[:, 0]] * sq, b.V[b.tails[:, 1]] * sq
    back = np.array([-60 * max(b.chord, b.span), 0, 0])
    k, i = len(p), np.arange(len(p))
    T = np.concatenate([np.c_[i, i + k, i + 3 * k], np.c_[i, i + 3 * k, i + 2 * k]])
    up = (np.cross(r - p, back) * q.fn[b.tails[:, 2]]).sum(1)
    T = np.where(np.tile(up < 0, 2)[:, None], T[:, ::-1], T)
    wake = np.concatenate([p, r, p + back, r + back])

    def exact(X):
        D, S = W._influence(b.V * sq, b.F, X * sq, q.group)
        return D @ phi - S @ ((q.n @ U - q.blow) / q.k) + W._influence(wake, T, X * sq, np.tile(i, 2), False)[0] @ gam
    X = np.array([[.8, 0, 0], [-.5, 1, .5], [-1.6, .5, .1], [-1.3, -2, -.3], [-.5, 0, .9]])
    h = 1e-3
    fd = np.stack([(exact(X + h * e) - exact(X - h * e)) / (2 * h) for e in np.eye(3)], 1)
    v = f.at(X)[0] - U
    # Off the body, W._influence gives minus the disturbance (checked against the exact flow past a sphere,
    # test_fieldcl.test_air_round_a_sphere_matches_the_exact_flow), so the air is minus its gradient.
    assert np.abs(v + fd).max() < .05 * np.abs(fd).max()
    assert f.at(X)[3].all()
    assert not f.at(np.array([[-.3, 0, 0]]))[3][0]                      # inside the wing


def test_quick_lines_start_ahead_and_run_on_behind():
    V, F = wing(section.naca("0012"), 3, 1)
    r = tunnel.run(M.Model(1, "w", V, F), O)
    P = r["lines"]["points"]
    size = np.ptp(V, axis=0).max()
    assert P[:, 0].max() > V[:, 0].max() + .1 * size
    assert P[:, 0].min() < V[:, 0].min() - .3 * size


def _stl(tmp_path, V, F, name):
    path = tmp_path / name
    trimesh.Trimesh(V, F).export(path)
    return path


def test_import_turns_a_sideways_delta_nose_first(tmp_path):
    V, F = delta(60, .05, 2.0)
    side = np.c_[-V[:, 1], V[:, 0], V[:, 2]]                            # nose along +y, span along x
    m, warn = M.import_model(1, _stl(tmp_path, side, F, "d.stl"), "m")
    L = np.ptp(m.V[:, 0])
    front = m.V[m.V[:, 0] > m.V[:, 0].max() - .1 * L]
    back = m.V[m.V[:, 0] < m.V[:, 0].min() + .1 * L]
    assert np.ptp(front[:, 1]) < .5 * np.ptp(back[:, 1])
    assert any("point first" in w for w in warn)
    assert np.allclose(np.ptp(m.V, 0), np.ptp(V, 0), atol=1e-6)


def test_import_leaves_other_shapes_alone(tmp_path):
    box = trimesh.creation.box((1, 2, .3))
    m, warn = M.import_model(1, _stl(tmp_path, box.vertices, box.faces, "b.stl"), "m")
    assert not any("nose" in w for w in warn)
    V, F = delta(60, .05, 2.0)
    stood = np.c_[V[:, 0], V[:, 2], V[:, 1]]                            # standing on its edge, not lying level
    m, warn = M.import_model(1, _stl(tmp_path, stood, F, "s.stl"), "m")
    assert not any("nose" in w for w in warn)


def test_many_small_parts_take_more_panels_than_asked():
    """Struts, wheels and turrets each keep a few panels however coarse the rest: the Reclaimer and the Cessna stopped
    with "cannot cut this model into fewer than 2666 panels (800 asked for)" (2026-12-14). More panels are taken, up to
    what the matrices hold, in place of stopping."""
    V, F = wing(section.naca("0012"), 3, 1)
    box = trimesh.creation.box((.04, .04, .04))
    parts = [(V, F)]
    for i in range(60):                                                # 60 small boxes in a row under the wing
        parts.append((box.vertices + [.5, -1.45 + i * .05, -.3], box.faces))
    n, Vs, Fs = 0, [], []
    for v, f in parts:
        Vs.append(v)
        Fs.append(np.asarray(f) + n)
        n += len(v)
    b = W.prepare(np.vstack(Vs), np.vstack(Fs), 200)                    # 400 asked for the own surface
    assert len(b.F) > 1.5 * 400
    assert len(b.F) <= W.OWN_MOST
