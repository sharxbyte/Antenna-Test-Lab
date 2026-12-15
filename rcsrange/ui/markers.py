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


def radar(split=False):
    """A radar on land: a dish tilted up on a four-legged tower. split: (tower, turning dish, pivot)."""
    legs = [tube([sx * .22, sy * .22, 0], [sx * .08, sy * .08, .62], .025, 4) for sx in (-1, 1) for sy in (-1, 1)]
    braces = [tube([sx * .15, -.15, .3], [sx * .15, .15, .3], .015, 4) for sx in (-1, 1)]
    deck = box([0, 0, .64], [.26, .26, .04])
    d = _up(20)
    dish = lathe([(0, -.05), (.34, .07), (.31, .09), (0, .0)], np.array([.02, 0, .78]) - .06 * d, d)
    feed = tube([.02, 0, .78], np.array([.02, 0, .78]) + .2 * d, .015, 4)
    base, head = [*legs, *braces, deck], [tube([0, 0, .66], [0, 0, .78], .05, 8), dish, feed]
    return (join(*base), join(*head), (0, 0, .66)) if split else join(*base, *head)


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


def sam(split=False):
    """Four missiles side by side on a rail raised 35 degrees, on a turntable on a low base."""
    d = _up(35)
    base = [box([0, 0, .08], [.9, .5, .16])]
    parts = [lathe([(0, .16), (.18, .16), (.18, .24), (0, .24)], [0, 0, 0], [0, 0, 1])]
    parts += [box([-.2, 0, .3], [.08, .5, .05]), box([.05, 0, .48], [.08, .5, .05]),          # cradles under the missiles
              tube([-.2, 0, .16], [-.2, 0, .28], .04, 6), tube([.05, 0, .16], [.05, 0, .46], .04, 6)]
    for y in (-.18, -.06, .06, .18):
        p0 = np.array([-.42, y, .2])
        parts += [tube(p0, p0 + .7 * d, .05, 8), lathe([(0, 0), (.05, 0), (0, .14)], p0 + .7 * d, d, 8),
                  box(p0 + .06 * d, [.08, .005, .12], pitch=35)]                          # a fin
    return (join(*base), join(*parts), (0, 0, .16)) if split else join(*base, *parts)


def cannon(split=False):
    """A squat turret with twin short barrels raised 50 degrees: a quick-firing anti-aircraft gun."""
    d = _up(50)
    base = [lathe([(0, 0), (.4, 0), (.4, .12), (.32, .16), (0, .16)], [0, 0, 0], [0, 0, 1], 16)]
    parts = [box([0, 0, .32], [.42, .4, .32]),
             box([.2, 0, .38], [.12, .34, .16], pitch=50)]
    for y in (-.09, .09):
        p0 = np.array([.2, y, .38])
        parts += [tube(p0, p0 + .62 * d, .03, 6), tube(p0 + .5 * d, p0 + .56 * d, .05, 6)]
    return (join(*base), join(*parts), (0, 0, .16)) if split else join(*base, *parts)


def flak(split=False):
    """A long single barrel raised 45 degrees with a shield, on a cross of four outrigger legs: a heavy flak gun."""
    d = _up(45)
    base = [box([0, 0, .03], [1.1, .1, .06]), box([0, 0, .03], [.1, 1.1, .06]),
            lathe([(0, .06), (.16, .06), (.16, .18), (0, .18)], [0, 0, 0], [0, 0, 1], 10)]
    parts = [box([0, 0, .28], [.28, .22, .2]),
             box([.14, 0, .38], [.04, .44, .32], pitch=-15)]
    p0 = np.array([-.12, 0, .32])
    parts += [tube(p0, p0 + .95 * d, .03, 6), tube(p0 + .88 * d, p0 + .98 * d, .05, 6),
              tube(p0 - .02 * d, p0 + .3 * d, .07, 8)]
    return (join(*base), join(*parts), (0, 0, .18)) if split else join(*base, *parts)


def antenna(split=False):
    """A receiving aerial on land: a mast with three crossed rods (a Yagi) at the top and a small box at its foot."""
    base = [box([0, 0, .1], [.3, .24, .2]), tube([0, 0, .2], [0, 0, .95], .025, 6)]
    parts = [tube([-.3, 0, .9], [.3, 0, .9], .015, 4)]                       # boom, facing +x
    for x, w in ((-.25, .32), (-.05, .26), (.15, .22), (.28, .2)):
        parts.append(tube([x, -w, .9], [x, w, .9], .01, 4))
    return (join(*base), join(*parts), (0, 0, .9)) if split else join(*base, *parts)


def hull(length=1.0, beam=.38, depth=.16):
    """A small open boat, bow toward +x, its waterline at z = 0."""
    xs = np.linspace(-.5, .5, 7) * length
    w = beam / 2 * np.clip(1.25 * np.cos(np.pi / 2 * np.clip((xs / length - .05) / .5, -1, 1)) ** .5, 0, 1)
    w[0] = beam * .42
    V, F = [], []
    for x, b in zip(xs, w):                                           # each station: keel, two chines, two gunwales
        V += [[x, 0, -depth * .6], [x, -b * .8, -depth * .3], [x, b * .8, -depth * .3], [x, -b, depth * .4], [x, b, depth * .4]]
    ring = [0, 1, 3, 4, 2]
    for i in range(len(xs) - 1):
        a, c = 5 * i, 5 * i + 5
        for k in range(5):
            p, q = ring[k], ring[(k + 1) % 5]
            if {p, q} == {3, 4}:
                continue                                             # open on top
            F += [[a + p, c + p, c + q], [a + p, c + q, a + q]]
    V, F = np.array(V, float), np.array(F)
    deck = box([-.05 * length, 0, depth * .25], [.6 * length, beam * .8, .04])
    return join((V, F), deck)


def boat_radar(split=False):
    """A radar at sea: a small dish on a short mast on a boat. It turns about the top of the mast."""
    d = _up(20)
    dish = lathe([(0, -.03), (.2, .04), (.18, .055), (0, 0)], np.array([0, 0, .62]) - .04 * d, d)
    base = [hull(), box([-.1, 0, .2], [.3, .26, .18]), tube([-.1, 0, .29], [-.1, 0, .6], .03, 6)]
    head = [dish, tube([0, 0, .62], np.array([0, 0, .62]) + .12 * d, .01, 4)]
    return (join(*base), join(*head), (-.1, 0, .6)) if split else join(*base, *head)


def buoy():
    """A receiver at sea: a float with a cage and an aerial on top, its waterline at z = 0."""
    t = np.linspace(0, np.pi, 7)
    ball = [(0, -.22)] + [(.26 * np.sin(a), -.08 - .14 * np.cos(a)) for a in t[1:-1]] + [(.26, .08), (.2, .12), (0, .12)]
    cage = [tube([.16 * np.cos(a), .16 * np.sin(a), .12], [.05 * np.cos(a), .05 * np.sin(a), .5], .015, 4) for a in np.linspace(0, 2 * np.pi, 4, endpoint=False)]
    return join(lathe(ball, [0, 0, 0], [0, 0, 1], 14), *cage, tube([0, 0, .5], [0, 0, 1.0], .012, 4),
                lathe([(0, 0), (.06, 0), (.06, .05), (0, .05)], [0, 0, .5], [0, 0, 1], 8))


def footing(height, x, y, side, n=8):
    """A level square base on the ground, in world units: its sides rise from the ground until the top is a full level square.
    height(x, y) gives the ground. Returns V, F and the height of the top."""
    s = np.linspace(-side / 2, side / 2, n + 1)
    edge = np.concatenate([np.c_[s[:-1], np.full(n, -side / 2)], np.c_[np.full(n, side / 2), s[:-1]],
                           np.c_[s[:0:-1], np.full(n, side / 2)], np.c_[np.full(n, -side / 2), s[:0:-1]]]) + [x, y]
    X, Y = np.meshgrid(s + x, s + y)
    top = float(max(np.max(height(X, Y)), np.max(height(edge[:, 0], edge[:, 1]))))
    g = np.asarray(height(edge[:, 0], edge[:, 1]), float)
    m = len(edge)
    V = np.concatenate([np.c_[edge, g], np.c_[edge, np.full(m, top)], [[x, y, top]]])
    i = np.arange(m)
    j = (i + 1) % m
    F = np.concatenate([np.c_[i, j, m + j], np.c_[i, m + j, m + i], np.c_[m + i, m + j, np.full(m, 2 * m)]])
    return V, F, top


def tree(height=1.0):
    """A low-poly conifer, `height` tall: a trunk and two cones. About 40 triangles."""
    h = height
    return join(tube([0, 0, 0], [0, 0, .25 * h], .04 * h, 5),
                lathe([(0, .2 * h), (.28 * h, .2 * h), (0, .7 * h)], [0, 0, 0], [0, 0, 1], 6),
                lathe([(0, .5 * h), (.2 * h, .5 * h), (0, h)], [0, 0, 0], [0, 0, 1], 6))


def rock(size=1.0, seed=0):
    """A lumpy low-poly rock about `size` across, sitting on z = 0: a squashed octahedron with jittered corners."""
    r = np.random.default_rng(seed)
    V = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -.2]], float)
    V *= (.4 + .2 * r.random((6, 1))) * size
    V[:, 2] *= .6
    V[:, 2] -= V[:, 2].min()
    F = np.array([[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]])
    return V, F


def sonar():
    """A ball on a stem."""
    return lathe([(0, -.12), (.22, -.06), (.36, .2), (.3, .42), (.04, .55), (.04, .9), (0, .9)], [0, 0, 0], [0, 0, 1], 16)


def plane(length=1.0):
    """The small faceted aircraft of the example project, nose toward +x, its lowest point at z = 0."""
    from ..model import make_shape
    V, F = make_shape("Faceted aircraft", length=length)
    V = np.asarray(V, float) - [0, 0, np.min(np.asarray(V)[:, 2])]
    V[:, :2] -= (V[:, :2].min(0) + V[:, :2].max(0)) / 2
    return V, np.asarray(F, int)


def airstrip():
    """A landing strip along x with its markings, a control tower and three parked planes."""
    long, wide, top = 5.0, .5, .03
    parts = [box([0, 0, top / 2], [long, wide, top]), box([0, 1.0, top / 2], [2.6, .9, top]),                  # strip and apron
             *(box([x, .4, top / 2], [.25, .4, top]) for x in (-1.1, 1.1))]                                     # taxiways
    parts += [box([x, 0, top + .004], [.22, .03, .008]) for x in np.arange(-1.9, 2.0, .38)]                    # centre line
    parts += [box([s * 2.3, y, top + .004], [.24, .03, .008]) for s in (-1, 1) for y in np.linspace(-.18, .18, 5)]     # thresholds
    at = np.array([-1.0, 1.25, top])
    parts += [box(at + [.28, 0, .09], [.4, .3, .18]), lathe([(0, 0), (.09, 0), (.07, .62), (0, .62)], at, [0, 0, 1], 8),      # tower
              lathe([(0, .6), (.1, .6), (.17, .7), (.19, .86), (0, .86)], at, [0, 0, 1], 8), lathe([(0, .86), (.21, .86), (.12, .93), (0, .93)], at, [0, 0, 1], 8),
              tube(at + [0, 0, .92], at + [0, 0, 1.15], .01, 4)]
    V, F = plane(.46)
    a = np.radians(-90)                                                                                        # parked nose to the strip
    R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    parts += [(V @ R.T + [x, 1.05, top + .03], F) for x in (-.15, .45, 1.05)]
    return join(*parts)


def airstrip_rgb(c):
    """A colour per face of the air strip: grey paving with white paint on it, and the tower and planes in the marker's colour c (0 to 1)."""
    V, F = mesh("airstrip")
    high, y = V[F][..., 2].max(1), np.abs(V[F][..., 1]).max(1)
    paved, paint = high < .0301, (high < .039) & (y < .3)
    return np.where(paved[:, None], (84, 90, 98), np.where(paint[:, None], (235, 235, 235), 255 * np.asarray(c))).astype(np.uint8)


SHAPES = dict(airstrip=airstrip, plane=plane, radar=radar, sam=sam, cannon=cannon, flak=flak, sonar=sonar, antenna=antenna, boat_radar=boat_radar, buoy=buoy)


def shape_for(kind, system=None, water=False):
    """The marker for an item kind; for a defence, by its weapon: missiles, guns or heavy flak.
    On water a radar is a dish on a boat and a receiver an aerial on a buoy."""
    if kind == "receiver":
        return "buoy" if water else "antenna"
    if kind == "radar":
        return "boat_radar" if water else "radar"
    if kind != "defence":
        return kind if kind in SHAPES else "antenna"
    if system is None:
        return "sam"
    if system.jet:
        return "airstrip"
    name = system.name.lower()
    if system.kind == "flak" or "flak" in name:
        return "flak"
    if system.kind in ("turret", "laser") and "missile" not in name:
        return "cannon"
    return "sam"


TURNING = ("radar", "sam", "cannon", "flak", "antenna", "boat_radar")     # a fixed base and a head that turns


def turning(shape):
    """(base V, F; head V, F with the pivot at its origin; pivot) for a marker whose head turns on its base, else None."""
    if shape not in TURNING:
        return None
    key = shape + "/split"
    if key not in _cache:
        (bv, bf), (hv, hf), pivot = SHAPES[shape](split=True)
        _cache[key] = (bv, bf, hv - np.asarray(pivot, float), hf, np.asarray(pivot, float))
    return _cache[key]


_cache = {}


def mesh(shape):
    if shape not in _cache:
        _cache[shape] = SHAPES[shape]()
    return _cache[shape]
