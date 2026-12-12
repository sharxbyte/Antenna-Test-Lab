"""Range animations: turning markers, rings, shots, bursts and weather, as plain geometry."""
import numpy as np
import pytest

from rcsrange import air
from rcsrange.ui import effects

flat = lambda x, y: np.zeros(np.shape(x))


def test_turn_points_the_front_at_the_bearing():
    for b, d in ((0, [0, 1, 0]), (90, [1, 0, 0]), (225, [-.7071, -.7071, 0])):
        assert effects.turn(b) @ [1, 0, 0] == pytest.approx(d, abs=1e-4)
        assert effects.bearing(d) % 360 == pytest.approx(b)


def test_rings_grow_and_repeat():
    a, b = effects.rings(0.5, 2.0), effects.rings(2.5, 2.0)
    assert a == pytest.approx(b) and len(a) == 3 and ((0 <= a) & (a < 1)).all()


def test_a_shot_flies_from_launch_to_the_hit_and_then_bursts():
    a = dict(launch=10.0, hit=14.0, at=[4000.0, 0.0, 3000.0])
    assert effects.shot(a, 9.9, [0, 0, 0]) is None and effects.burst(a, 13.9) is None
    p, s = effects.shot(a, 12.0, [0, 0, 0])
    assert p == pytest.approx([2000, 0, 1500]) and s == pytest.approx([0, 0, 0])
    assert effects.shot(a, 14.0, [0, 0, 0]) is None and effects.burst(a, 14.0) == 0
    assert effects.burst(a, 14 + effects.BURST) is None
    assert effects.shot(dict(launch=None, hit=None, at=None), 5, [0, 0, 0]) is None


def test_rain_falls_between_the_ground_and_its_top_and_moves():
    w = {**air.CLEAR, "rain": 10.0, "rain_top": 500.0}
    kind, V, S = effects.falling(w, [0, 0, 0], 1000.0, flat, 0.0)
    assert kind == "rain" and len(S) == len(V) // 2
    assert V[:, 2].min() >= 0 and V[:, 2].max() <= 500 + 1e-6
    assert not np.allclose(V, effects.falling(w, [0, 0, 0], 1000.0, flat, .3)[1])
    assert effects.falling({**w, "temp": -5.0}, [0, 0, 0], 1000.0, flat, 0)[0] == "snow"
    assert effects.falling(air.CLEAR, [0, 0, 0], 1000.0, flat, 0) is None


def test_fog_and_cloud_follow_the_settings():
    assert effects.fog(air.CLEAR, [0, 0, 0], 500, flat) == [] and effects.clouds(air.CLEAR, [0, 0, 0], 500, 0) is None
    thin, thick = (effects.fog({**air.CLEAR, "fog": f, "fog_top": 100.0}, [0, 0, 0], 500, flat) for f in (1000.0, 50.0))
    assert thick[0][2] > thin[0][2] and max(V[:, 2].max() for V, _, _ in thick) < 100
    w = {**air.CLEAR, "cloud": "Stratus", "cloud_base": 500.0, "cloud_top": 1200.0, "cloud_cover": 50.0}
    V, F = effects.clouds(w, [0, 0, 0], 5000, 0)
    assert V[:, 2].min() >= 500 - 1e-6 and F.max() < len(V)
    assert len(effects.clouds({**w, "cloud_cover": 100.0}, [0, 0, 0], 5000, 0)[0]) > len(V)
