"""Simple animations on the range: sensors that turn and listen, shots and bursts, and the weather. Pure geometry from a time.

Nothing here changes a result. Shots follow the straight line the calculation assumed (defence.intercept), so a burst
on screen is where and when the aircraft was hit. Rain, snow, fog and cloud are drawn where the camera looks, and are
only a picture of the weather settings: drops fall at a speed chosen to be seen, not their real one.
"""
import numpy as np

from .. import native
from .markers import lathe

SHOT_DOT = 4.0                                    # screen points across the ball of a shot in flight
BURST = 1.5                                       # s a burst stays on screen
BEAM = 1.0                                        # s a laser beam stays on screen
PING = 2.0                                        # s between a receiver's listening rings
SONAR_PING = 4.0                                  # s between sonar pings
FALL = 1.2                                        # s a raindrop takes to cross the shown column
SNOW = 6.0                                        # s a snowflake takes


def turn(bearing):
    """Rotation that points a marker's front (+x) at a bearing in degrees clockwise from north."""
    y = np.radians(90.0 - bearing)
    return np.array([[np.cos(y), -np.sin(y), 0], [np.sin(y), np.cos(y), 0], [0, 0, 1.0]])


def bearing(d):
    """Degrees clockwise from north of a direction (x east, y north)."""
    return float(np.degrees(np.arctan2(d[0], d[1])))


def rings(t, period, n=3):
    """Sizes, 0 to 1, of n rings that grow outward one after another and repeat every period seconds."""
    return np.sort((t / period + np.arange(n) / n) % 1.0)


def ball(centre, r, n=10):
    """A low-poly sphere: (V, F)."""
    prof = [(r * np.sin(a), -r * np.cos(a)) for a in np.linspace(0, np.pi, 7)]
    return lathe(prof, centre, [0, 0, 1], n)


def circle(centre, r, n=40):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    V = np.c_[centre[0] + r * np.cos(a), centre[1] + r * np.sin(a), np.full(n, centre[2])]
    i = np.arange(n)
    return V, np.c_[i, (i + 1) % n]


def shot(a, t, start):
    """Where a defence's shot is at time t: (point, the point it left from) or None outside its flight.

    a: an answer from simulate.run with launch, hit and at. start: the weapon's position at the launch.
    """
    if a.get("hit") is None or not a["launch"] <= t < a["hit"]:
        return None
    f = (t - a["launch"]) / max(a["hit"] - a["launch"], 1e-9)
    s, e = np.asarray(start, float), np.asarray(a["at"], float)
    return s + (e - s) * f, s


def burst(a, t):
    """How far a burst at the hit point has run, 0 to 1, or None when there is none at time t."""
    if a.get("hit") is None or not a["hit"] <= t < a["hit"] + BURST:
        return None
    return (t - a["hit"]) / BURST


def _box(centre, half, n, seed):
    r = np.random.default_rng(seed)
    return centre[0] + half * (2 * r.random(n) - 1), centre[1] + half * (2 * r.random(n) - 1), r.random(n)


def falling(weather, centre, half, ground, t):
    """Rain as short streaks, or snow as flakes when it is at or below freezing.

    Returns (kind, V, segs or None) with kind "rain" or "snow", or None in dry weather. ground(x, y) gives heights.
    """
    rate = weather.get("rain", 0.0) or 0.0
    if rate <= 0:
        return None
    snow = weather.get("temp", 15.0) <= 0.0
    n = int(np.clip(60 * np.sqrt(rate), 60, 700))
    x, y, phase = _box(centre, half, n, 7)
    g = np.asarray(ground(x, y), float)
    H = max(min(weather.get("rain_top", 3000.0), 1.5 * half), 1.0)
    f = (phase - t / (SNOW if snow else FALL)) % 1.0             # 1 at the top, 0 at the ground
    z = g + H * f
    if snow:
        w = .01 * half * np.sin(2 * np.pi * (t / 3 + phase * 7))
        return "snow", np.c_[x + w, y + w * .6, z], None
    return "rain", *streaks(x, y, z, g, H)


def streaks(x, y, z, g, H):
    """Rain drops at (x, y, z) over ground g as short slanting lines, for a column H high: (V, segs)."""
    n, L = len(x), .05 * H
    V = np.empty((2 * n, 3))
    V[0::2] = np.c_[x, y, z]
    V[1::2] = np.c_[x - .1 * L, y, np.maximum(z - L, g)]
    return V, np.arange(2 * n).reshape(-1, 2)


def fog(weather, centre, half, ground, n=16, layers=3):
    """Thin sheets over the ground up to the top of the fog: [(V, F, opacity)], empty without fog."""
    see = weather.get("fog", 0.0) or 0.0
    if see <= 0:
        return []
    u = np.linspace(-half, half, n)
    X, Y = np.meshgrid(centre[0] + u, centre[1] + u)
    G = np.asarray(ground(X.ravel(), Y.ravel()), float)
    i, j = np.meshgrid(np.arange(n - 1), np.arange(n - 1))
    k = (j * n + i).ravel()
    F = np.r_[np.c_[k, k + 1, k + n + 1], np.c_[k, k + n + 1, k + n]]
    thick = float(np.clip(1 - see / 2000.0, .15, .95))           # 50 m of sight is nearly opaque, 2 km nearly clear
    top = weather.get("fog_top", 200.0)
    return [(np.c_[X.ravel(), Y.ravel(), G + top * (h + .5) / layers], F, thick / layers) for h in range(layers)]


def clouds(weather, centre, half, t):
    """Puffs between the cloud base and top, drifting slowly east: (V, F) of one mesh, or None without cloud."""
    if not weather.get("cloud"):
        return None
    base, top = weather.get("cloud_base", 500.0), weather.get("cloud_top", 1200.0)
    if top <= base:
        return None
    n = int(round(40 * np.clip(weather.get("cloud_cover", 100.0), 0, 100) / 100))
    if not n:
        return None
    x, y, h = _box(centre, half, n, 11)
    x = centre[0] - half + (x - centre[0] + half + t * half / 120) % (2 * half)
    return puffs(x, y, base + (top - base) * .3 * h, base, top, half)


def puffs(x, y, z, base, top, half):
    """Cloud puffs of three lumps each, their bases at (x, y, z): (V, F) of one mesh, or None with none."""
    n = len(x)
    if not n:
        return None
    r = min(max(top - base, half / 12), half / 5)
    a = np.linspace(0, np.pi, 7)
    lump = np.c_[np.sin(a), .7 * (1 - np.cos(a))]                 # one unit lump, scaled per copy
    bases = np.stack([np.c_[x, y, z], np.c_[x + .8 * r, y + .2 * r, z], np.c_[x - .7 * r, y - .3 * r, z + .1 * r]], 1)
    scales = np.tile([r, .7 * r, .6 * r], n)                       # three lumps to a puff
    return native.lathes(lump, bases.reshape(-1, 3), scales, [0, 0, 1], 10)
