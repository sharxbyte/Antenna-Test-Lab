"""Low-poly markers for the range: a few hundred triangles each, standing on z = 0, about one unit tall, facing +x.

Built from turned profiles and boxes, so nothing is loaded from files. They only need to be told apart at a glance."""

import numpy as np

from .. import native

N = 12                                            # sides of a turned part


def lathe(prof, base, axis, n=N):
    """Turn a profile of (radius, height) about an axis from base. Start and end at radius 0 to close it."""
    return native.lathe(prof, base, axis, n)


def tube(p0, p1, r, n=N):
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    L = np.linalg.norm(p1 - p0)
    return lathe([(0, 0), (r, 0), (r, L), (0, L)], p0, p1 - p0, n)


def box(centre, size, yaw=0.0, pitch=0.0):
    """A box of the given (length, width, height), turned by pitch (nose up) and then yaw, in degrees."""
    s = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float) * np.asarray(size, float) / 2
    p, y = np.radians(pitch), np.radians(yaw)
    Ry = np.array([[np.cos(p), 0, -np.sin(p)], [0, 1, 0], [np.sin(p), 0, np.cos(p)]])
    Rz = np.array([[np.cos(y), -np.sin(y), 0], [np.sin(y), np.cos(y), 0], [0, 0, 1]])
    V = s @ (Rz @ Ry).T + centre
    F = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return V, F


def join(*parts):
    V, F, k = [], [], 0
    for v, f in parts:
        V.append(v)
        F.append(f + k)
        k += len(v)
    return np.concatenate(V), np.concatenate(F)


def _up(deg):
    """A direction forward (+x) and up by deg degrees."""
    e = np.radians(deg)
    return np.array([np.cos(e), 0, np.sin(e)])


def radar():
    """A dish tilted up on a four-legged tower."""
    legs = [tube([sx * .22, sy * .22, 0], [sx * .08, sy * .08, .62], .025, 4) for sx in (-1, 1) for sy in (-1, 1)]
    braces = [tube([sx * .15, -.15, .3], [sx * .15, .15, .3], .015, 4) for sx in (-1, 1)]
    deck = box([0, 0, .64], [.26, .26, .04])
    d = _up(20)
    dish = lathe([(0, -.05), (.34, .07), (.31, .09), (0, .0)], np.array([.02, 0, .78]) - .06 * d, d)
    feed = tube([.02, 0, .78], np.array([.02, 0, .78]) + .2 * d, .015, 4)
    return join(*legs, *braces, deck, tube([0, 0, .66], [0, 0, .78], .05, 8), dish, feed)


def dish():
    """The chamber's radar: a level dish one unit across facing +x, with its feed, on a box behind it. No stand.
    The centre of the dish's rim is at the origin."""
    a = np.array([1.0, 0, 0])
    bowl = lathe([(0, -.16), (.25, -.12), (.5, 0), (.47, .01), (0, -.14)], [0, 0, 0], a, 16)
    feed = tube([-.14, 0, 0], [.22, 0, 0], .02, 6)
    struts = [tube([0, .45 * np.cos(t), .45 * np.sin(t)], [.22, 0, 0], .01, 4) for t in (np.pi / 2, 7 * np.pi / 6, 11 * np.pi / 6)]
    neck = tube([-.3, 0, 0], [-.15, 0, 0], .06, 8)
    body = box([-.48, 0, 0], [.36, .42, .34])
    return join(bowl, feed, *struts, neck, body)


def sam():
    """Four missiles side by side on a rail raised 35 degrees, on a turntable on a low base."""
    d = _up(35)
    parts = [box([0, 0, .08], [.9, .5, .16]), lathe([(0, .16), (.18, .16), (.18, .24), (0, .24)], [0, 0, 0], [0, 0, 1])]
    parts += [box([-.2, 0, .3], [.08, .5, .05]), box([.05, 0, .48], [.08, .5, .05]),          # cradles under the missiles
              tube([-.2, 0, .16], [-.2, 0, .28], .04, 6), tube([.05, 0, .16], [.05, 0, .46], .04, 6)]
    for y in (-.18, -.06, .06, .18):
        p0 = np.array([-.42, y, .2])
        parts += [tube(p0, p0 + .7 * d, .05, 8), lathe([(0, 0), (.05, 0), (0, .14)], p0 + .7 * d, d, 8),
                  box(p0 + .06 * d, [.08, .005, .12], pitch=35)]                          # a fin
    return join(*parts)


def cannon():
    """A squat turret with twin short barrels raised 50 degrees: a quick-firing anti-aircraft gun."""
    d = _up(50)
    parts = [lathe([(0, 0), (.4, 0), (.4, .12), (.32, .16), (0, .16)], [0, 0, 0], [0, 0, 1], 16),
             box([0, 0, .32], [.42, .4, .32]),
             box([.2, 0, .38], [.12, .34, .16], pitch=50)]
    for y in (-.09, .09):
        p0 = np.array([.2, y, .38])
        parts += [tube(p0, p0 + .62 * d, .03, 6), tube(p0 + .5 * d, p0 + .56 * d, .05, 6)]
    return join(*parts)


def flak():
    """A long single barrel raised 45 degrees with a shield, on a cross of four outrigger legs: a heavy flak gun."""
    d = _up(45)
    parts = [box([0, 0, .03], [1.1, .1, .06]), box([0, 0, .03], [.1, 1.1, .06]),
             lathe([(0, .06), (.16, .06), (.16, .18), (0, .18)], [0, 0, 0], [0, 0, 1], 10),
             box([0, 0, .28], [.28, .22, .2]),
             box([.14, 0, .38], [.04, .44, .32], pitch=-15)]
    p0 = np.array([-.12, 0, .32])
    parts += [tube(p0, p0 + .95 * d, .03, 6), tube(p0 + .88 * d, p0 + .98 * d, .05, 6),
              tube(p0 - .02 * d, p0 + .3 * d, .07, 8)]
    return join(*parts)


def passive():
    """A dome with a pointed aerial on top: a receiver that only listens."""
    t = np.linspace(0, np.pi / 2, 6)
    dome = [(0, 0), (.42, 0), (.42, .08)] + [(.42 * np.cos(a), .08 + .42 * np.sin(a)) for a in t[1:]]
    return join(lathe(dome, [0, 0, 0], [0, 0, 1], 16),
                lathe([(0, 0), (.03, 0), (.012, .48), (0, .5)], [0, 0, .49], [0, 0, 1], 6))


def sonar():
    """A ball on a stem."""
    return lathe([(0, -.12), (.22, -.06), (.36, .2), (.3, .42), (.04, .55), (.04, .9), (0, .9)], [0, 0, 0], [0, 0, 1], 16)


SHAPES = dict(radar=radar, sam=sam, cannon=cannon, flak=flak, passive=passive, sonar=sonar)


def shape_for(kind, system=None):
    """The marker for an item kind; for a defence, by its weapon: missiles, guns or heavy flak."""
    if kind == "receiver":
        return "passive"
    if kind != "defence":
        return kind if kind in SHAPES else "passive"
    if system is None:
        return "sam"
    name = system.name.lower()
    if system.kind == "flak" or "flak" in name:
        return "flak"
    if system.kind in ("turret", "laser") and "missile" not in name:
        return "cannon"
    return "sam"


_cache = {}


def mesh(shape):
    if shape not in _cache:
        _cache[shape] = SHAPES[shape]()
    return _cache[shape]
