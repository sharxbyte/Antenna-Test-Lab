"""Slow playback, one action at a time, with the camera on it (user, 2026-12-15)."""
import numpy as np
import pytest

from rcsrange import simulate
from rcsrange.ui import director as D
from tests.test_timeline import scene
from tests.test_ui import app, spin, wait, win  # noqa: F401


def act(t, item, obj="o", kind="hit"):
    return dict(t=float(t), item=item, object=obj, kind=kind, text="", shot=None)


def play(q, dt, n, rate=10.0, slow=1.0, **k):
    out = []
    for _ in range(n):
        out.append((q.advance(dt, rate, slow, **k), q.now.key[0] if q.now else None))
    return out


def test_parts_join_or_stay_apart():
    acts = [act(20, "a", kind="shot"), act(21, "b"), act(24, "a")]
    assert [(p.a, p.b) for p in D.parts(acts, 100, False)] == [(17, 27)]
    assert [(p.a, p.b, len(p.actions)) for p in D.parts(acts, 100, True)] == [(17, 27, 2), (18, 24, 1)]
    assert D.parts([act(1, "a"), act(99, "a")], 100, True)[1].b == 100


def test_simultaneous_actions_are_shown_in_turn_in_order():
    q = D.Queue()
    q.set(D.parts([act(21, "b"), act(20, "a"), act(22, "c"), act(60, "d")], 100, True))
    q.seek(0)
    seen = play(q, .1, 400, end=100.0)
    order = list(dict.fromkeys(k for _, k in seen if k))
    assert order == ["a", "b", "c", "d"]
    for k, t0 in (("a", 20), ("b", 21), ("c", 22)):                        # each from its own start to its own end
        ts = [t for t, n in seen if n == k]
        assert min(ts) == pytest.approx(t0 - 3, abs=.11) and max(ts) == pytest.approx(t0 + 3, abs=.11)
    after = [t for t, n in seen if n is None and t > 23]
    assert min(after) >= 25 - 1e-6                                         # then on from the furthest moment shown
    assert seen[-1][0] == 100                                              # and to the end, which it does not pass


def test_moving_the_clock_and_new_steps():
    q = D.Queue()
    q.set(D.parts([act(20, "a"), act(21, "b")], 100, True))
    q.seek(50)
    assert q.advance(1, 1, 1) == 51 and q.now is None                      # what lies behind is not gone back for
    q.seek(19)
    assert q.now.key[0] == "a"
    q = D.Queue()                                                          # step by step: a hit found once its shot was shown
    q.set(D.parts([act(20, "a", kind="shot")], 100, True))
    q.seek(17)
    play(q, .1, 65)
    assert q.now is None
    q.set(D.parts([act(20, "a", kind="shot"), act(25, "a")], 100, True))
    q.advance(.1, 1, 1)
    assert q.now is not None and 23 <= q.t < 24                            # only the part not yet shown


def test_a_loop_shows_every_action_in_it_before_it_starts_again():
    q = D.Queue()
    q.set(D.parts([act(20, "a"), act(20.5, "b")], 100, True))
    q.seek(18)
    seen = play(q, .1, 80, first=18.0, end=22.0)
    assert [k for k in dict.fromkeys(k for _, k in seen) if k] == ["a", "b"]
    assert seen[-1][0] == 22 and min(t for t, _ in seen) >= 18


def test_view_is_isometric_and_across_the_approach():
    near, to = np.array([0, 0, 500.]), np.array([3000, 0, 500.])
    focus, dist, az, el = D.view(near, to, 15, az0=-80)
    assert el == pytest.approx(35.264, abs=.01) and az == pytest.approx(-90)      # from the side, and the side nearest the old view
    assert np.allclose(focus, (near + to) / 2)
    half = np.degrees(np.arcsin(np.linalg.norm(to - near) / 2 / dist))
    assert half < 15                                                       # both inside the 30 degree picture
    ground = lambda x, y: np.where((np.asarray(y) < -300) & (np.asarray(y) > -900), 1e5, 0.0)      # noqa: E731  a ridge on that side
    assert D.view(near, to, 15, az0=-80, ground=ground)[2] == pytest.approx(90)
    assert D.view(to, to, 15)[1] == pytest.approx(D.CLOSE * 15)            # close in at the moment of impact


def test_camera_flies_to_the_action_and_back(win):                         # noqa: F811
    t = scene(win)
    v = t.view
    home = np.array(v.camera_state())
    assert not any(x["kind"] == "escape" for x in simulate.actions(t.p, t.result()))      # it was shot down, so it escaped no one
    part = next(p for p in t.queue.parts if any(x["kind"] == "hit" for x in p.actions))
    hit = next(x for x in part.actions if x["kind"] == "hit")
    for _ in range(60):
        t.flying.follow(t.p, part, hit["t"] - .01, .1)
    assert np.linalg.norm(v.focus() - hit["shot"]["at"]) < 60
    for P in D.subject(t.p, hit, hit["t"] - .01)[:2]:
        q = v.project(P)[0][0]
        assert 0 < q[0] < v.width() and 0 < q[1] < v.height()              # both in the picture
    v.wheelEvent(type("E", (), dict(angleDelta=lambda s: type("P", (), dict(y=lambda s: 120))()))())
    assert not t.flying.follow(t.p, part, hit["t"], .1)                    # the user took over
    v.set_camera(home)
    t.flying.part = None
    for _ in range(10):
        t.flying.follow(t.p, part, hit["t"], .1)
    for _ in range(200):
        t.flying.follow(t.p, None, hit["t"] + 5, .1)
    assert np.allclose(v.camera_state(), home, rtol=1e-3, atol=1) and t.flying.home is None
    t.set_rate(20)
    t.set_time(max(part.a - .5, 0))
    t.toggle_play()
    spin(1.5)
    assert t.queue.now is not None and t.action_l.text()
    t.toggle_play()
