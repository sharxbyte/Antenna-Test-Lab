"""One time-ordered pass over an air strike game (ROADMAP steps 2 to 7).

Every launch, strike and loss is resolved in chronological order, because each changes what can happen next:
  - a unit that is killed takes no further part. A killed sensor detects nothing, a killed aircraft or
    emplacement fires no missiles. A missile already in flight still arrives at its arrival time.
  - an aircraft carries an ordered queue of targets. It strikes the one at the head once it is inside its missile's range,
    and only then moves on. A target already killed counts as destroyed.
  - opposing aircraft fire missiles at one another when the other is detected (by a friendly sensor) and inside range.
  - a killed aircraft leaves its route and crashes (crash.crash) into the surface, leaving a wreck.
Sensor returns are computed once per path elsewhere (simulate.run) and passed in as boolean arrays.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import crash, defence

DETECTED, LAUNCHED, HIT, CRASHED, STRUCK, DESTROYED = "detected", "launched", "hit", "crashed", "struck", "destroyed"
PASS, DRAW, INCOMPLETE = "Pass", "Draw", "Incomplete"
FALLBACK_RANGE, FALLBACK_SPEED, FALLBACK_COUNT = 5000.0, 600.0, 2          # estimates for a typed missile with no figures


@dataclass(frozen=True)
class Missile:
    name: str
    range: float                  # m
    speed: float                  # m/s
    count: int
    estimated: tuple = ()         # which of range, speed, count are educated guesses


def missile_for(system):
    """The missile of a named range system (data/defence): an interceptor's missile first, else the man-portable figures."""
    s = defence.systems().get(system)
    if s is None:
        return Missile(str(system), FALLBACK_RANGE, FALLBACK_SPEED, FALLBACK_COUNT, ("range", "speed", "count"))
    if s.jet:
        j = s.jet
        return Missile(f"{s.name} missile" if j.missile in ("", "marker", "missile") else j.missile, j.missile_range, j.missile_mach * defence.SOUND, j.missiles, tuple(e for e in s.estimated if e == "missile count"))
    est = tuple(k for k, v in (("range", s.guess), ("speed", s.speed is None), ("count", s.ready is None)) if v)
    return Missile(s.name, s.published, s.speed or FALLBACK_SPEED, s.ready or FALLBACK_COUNT, est)


@dataclass
class Chase:
    """A responding aircraft: parked at its airfield until a sensor that alerts the airfield detects an enemy aircraft within the
    airfield's reach, takes off one scramble time later, and then flies after the nearest enemy aircraft: at its dash speed
    for the first dash_m metres, then at cruise speed."""
    base: np.ndarray
    dash: float                                 # m/s
    cruise: float                               # m/s
    dash_m: float
    scramble: float                             # s from detection to take-off
    reach: float                                # m, of the airfield: an enemy must come this near to be answered
    alert: dict = field(default_factory=dict)   # sensor id -> bool array: when that sensor alerts this airfield
    home: int = 0                               # id of the airfield on the range


@dataclass
class Aircraft:
    id: int
    name: str
    side: str                                   # "player" or "defender"
    X: np.ndarray                               # (n, 3) planned positions at the run's times (filled in as it flies, for a chase)
    missile: Missile | None = None
    targets: list = field(default_factory=list)         # ids of fixed units, in order
    mass: float = crash.FALLBACK_KG
    area: float = 1.0
    own_sensor: float = 0.0                     # m, how far it detects an enemy aircraft by itself
    chase: Chase | None = None


@dataclass
class Fixed:
    """A unit that does not move: sensor, receiver, emplacement, airfield, prop."""
    id: int
    name: str
    pos: np.ndarray
    side: str = "defender"
    sensor: bool = False


def clock(t):
    """Seconds as m:ss."""
    t = int(round(float(t)))
    return f"{t // 60}:{t % 60:02d}"


def _ev(t, kind, who, other, text):
    return dict(t=float(t), kind=kind, item=who, object=other, text=text)


def resolve(t, aircraft, fixed, seen, surface=lambda x, y: 0.0, scripted=()):
    """Run the scenario once, in time order.

    t: sample times. aircraft: [Aircraft]. fixed: [Fixed]. seen: {(sensor id, aircraft id): bool array}, where the sensor is
    a Fixed with sensor=True or an Aircraft. surface(x, y): ground or sea height. scripted: [(launch, arrival, shooter id,
    target id)], shots worked out elsewhere (ground defences): one is cancelled if its shooter is killed before it leaves, and
    one that arrives at an aircraft already killed hits nothing.
    Returns dict(events, killed {id: (time, by id)}, crashes {aircraft id: crash.Crash}, tracks {aircraft id: (n,3)}, targets
    {aircraft id: [dict(target, state, t, why)]}, outcome {aircraft id: ..., "group": ...}, flights [(shooter, target,
    launch, arrival)], born {aircraft id: take-off time} for the chasers).
    """
    t = np.asarray(t, float)
    byid = {a.id: a for a in aircraft}
    fx = {f.id: f for f in fixed}
    name = {**{a.id: a.name for a in aircraft}, **{f.id: f.name for f in fixed}}
    dead: dict[int, tuple] = {}                 # id -> (time, by)
    crashes, events, flights = {}, [], []
    left = {a.id: (a.missile.count if a.missile else 0) for a in aircraft}
    flying: list = []                           # (arrival, shooter, target, launch)
    queue = {a.id: list(a.targets) for a in aircraft}
    result = {a.id: [] for a in aircraft}
    engaged = set()
    born: dict[int, float] = {}                 # chasers: when they leave the ground
    alerted: dict[int, float] = {}              # chasers: when they were alerted
    flown = {a.id: 0.0 for a in aircraft}
    todo = sorted(scripted)
    gone = lambda i, now: i in dead and dead[i][0] <= now + 1e-9
    parked = lambda a, now: a.chase is not None and not (a.id in born and born[a.id] <= now + 1e-9)
    out = lambda a, now: gone(a.id, now) or parked(a, now)           # takes no part

    def kill(target, when, by):
        if target in dead:
            return
        dead[target] = (when, by)
        events.append(_ev(when, HIT, by, target, f"{name[target]} hit by {name[by]} at {clock(when)}"))
        a = byid.get(target)
        if a is None:
            return
        i = int(np.clip(np.searchsorted(t, when), 0, len(t) - 1))
        j = max(i - 1, 0)
        v = (a.X[i] - a.X[j]) / max(t[i] - t[j], 1e-9) if i != j else np.zeros(3)
        try:
            f = crash.crash(when, np.array([np.interp(when, t[:i + 1], a.X[:i + 1, k]) if i else a.X[0, k] for k in range(3)]), v, a.mass, a.area, surface)
        except ValueError:
            return
        crashes[target] = f
        events.append(_ev(f.impact, CRASHED, by, target, f"{name[target]} killed by {name[by]}: crashed at {clock(f.impact)}"))

    def send(a_id, tg, now, d, speed, text):
        flying.append((now + d / speed, a_id, tg, now))
        flights.append((a_id, tg, float(now), float(now + d / speed)))
        events.append(_ev(now, LAUNCHED, a_id, tg, text))

    for i, now in enumerate(t):
        for a in aircraft:                                                # responding aircraft: alert, take off, pursue
            c = a.chase
            if c is None or gone(a.id, now):
                continue
            if a.id not in alerted:
                for sid, on in c.alert.items():
                    if on[i] and not gone(sid, now) and any(seen.get((sid, b.id), np.zeros(len(t), bool))[i] and not out(b, now)
                                                            and b.side != a.side and np.linalg.norm(b.X[i] - c.base) <= c.reach for b in aircraft):
                        alerted[a.id] = now
                        born[a.id] = now + c.scramble
                        events.append(_ev(now, LAUNCHED, c.home, a.id, f"{name[c.home]}: {a.name} is alerted and takes off at {clock(now + c.scramble)}"))
                        break
            if parked(a, now):
                a.X[i] = c.base
            elif i:
                prey = [b for b in aircraft if b.side != a.side and not out(b, now)]
                here = a.X[i - 1]
                if prey:
                    b = min(prey, key=lambda b: float(np.linalg.norm(b.X[i - 1] - here)))
                    way = b.X[i - 1] - here
                    dist = float(np.linalg.norm(way))
                    v = c.dash if flown[a.id] < c.dash_m else c.cruise
                    step = min(v * (now - t[i - 1]), dist)
                    a.X[i] = here + way / max(dist, 1e-9) * step
                    flown[a.id] += step
                else:
                    a.X[i] = here
            else:
                a.X[i] = c.base
        while flying and min(x[0] for x in flying) <= now + 1e-9:         # arrivals first, earliest first
            flying.sort(key=lambda x: x[0])
            at, s, tg, _ = flying.pop(0)
            if tg in byid and tg in dead and dead[tg][0] < at - 1e-9:
                continue                                                  # already gone: it hits nothing new
            if tg not in byid and tg in dead:
                continue
            kill(tg, at, s)
            if tg not in byid:
                events.append(_ev(at, STRUCK, s, tg, f"{name[s]} struck {name[tg]} at {clock(at)}"))
                if s in queue and tg in queue[s]:
                    queue[s].remove(tg)
        while todo and todo[0][0] <= now + 1e-9:                          # shots worked out for ground defences
            la, ar, sh, tg = todo.pop(0)
            if gone(sh, la):
                continue
            flying.append((ar, sh, tg, la))
            flights.append((sh, tg, float(la), float(ar)))
            events.append(_ev(la, LAUNCHED, sh, tg, f"{name[sh]} fires at {name[tg]}"))
        for a in aircraft:
            if out(a, now):
                continue
            q = queue[a.id]
            while q and q[0] in dead:                                     # killed by another aircraft: counts as destroyed
                o = q.pop(0)
                result[a.id].append(dict(target=o, state="destroyed", t=dead[o][0], why=f"killed by {name[dead[o][1]]}"))
                events.append(_ev(now, DESTROYED, a.id, o, f"{name[o]} already destroyed"))
            m = a.missile
            if m is None or left[a.id] <= 0:
                continue
            p = a.X[i]
            if q and not any(x[1] == a.id and x[2] == q[0] for x in flying):       # the head of the queue, once the one before has arrived
                d = float(np.linalg.norm(fx[q[0]].pos - p))
                if d <= m.range:
                    left[a.id] -= 1
                    send(a.id, q[0], now, d, m.speed, f"{name[a.id]} fires {m.name} at {name[q[0]]}")
            for b in aircraft:
                if b.side == a.side or out(b, now) or left[a.id] <= 0 or (a.id, b.id) in engaged \
                        or any(x[2] == b.id and byid.get(x[1], a).side == a.side for x in flying):      # one missile at a time at the same aircraft
                    continue
                d = float(np.linalg.norm(b.X[i] - p))
                friend = any((s.id, b.id) in seen and seen[(s.id, b.id)][i] and not gone(s.id, now) and s.side == a.side for s in fixed if s.sensor) \
                    or any((c.id, b.id) in seen and seen[(c.id, b.id)][i] and not out(c, now) and c.side == a.side for c in aircraft) \
                    or (a.own_sensor and d <= a.own_sensor)
                if friend and d <= m.range:
                    left[a.id] -= 1
                    engaged.add((a.id, b.id))
                    send(a.id, b.id, now, d, m.speed, f"{name[a.id]} fires {m.name} at {name[b.id]}")
    for at, s, tg, _ in sorted(flying):                                  # still in the air when the run ends
        if at <= t[-1] + 1e-9 and tg not in dead:
            kill(tg, at, s)
            if tg not in byid:
                events.append(_ev(at, STRUCK, s, tg, f"{name[s]} struck {name[tg]} at {clock(at)}"))
                if tg in queue.get(s, []):
                    queue[s].remove(tg)
    for a in aircraft:
        for o in queue[a.id]:
            why = f"{name[a.id]} was killed" if a.id in dead else "never came within range"
            result[a.id].append(dict(target=o, state="missed", t=None, why=why))
    for e in [x for x in events if x["kind"] == STRUCK]:
        a = byid.get(e["item"])
        if a is not None:
            result[a.id].append(dict(target=e["object"], state="struck", t=e["t"], why=None))
    for a in aircraft:
        order = {o: k for k, o in enumerate(a.targets)}
        result[a.id].sort(key=lambda r: order.get(r["target"], 1e9))
    tracks = {}
    for a in aircraft:
        X = a.X.copy()
        if a.id in crashes:
            f = crashes[a.id]
            k = t >= dead[a.id][0]
            for c in range(3):
                X[k, c] = np.where(t[k] <= f.impact, np.interp(t[k], f.t, f.X[:, c]), f.at[c])
        elif a.id in dead:
            X[t >= dead[a.id][0]] = a.X[int(np.clip(np.searchsorted(t, dead[a.id][0]), 0, len(t) - 1))]
        tracks[a.id] = X
    return dict(events=sorted(events, key=lambda e: e["t"]), killed=dead, crashes=crashes, tracks=tracks, targets=result,
                outcome=outcome([a for a in aircraft if a.chase is None], result, dead), flights=flights, born=born)


def summary(aircraft, targets, dead, outcome_, name):
    """Plain lines for the readout: the group result first, then each aircraft with its targets in order."""
    out = []
    g = outcome_["group"]["result"]
    if g:
        out.append(f"Group: {g}" + (f", remaining: {', '.join(name[o] for o in outcome_['group']['remaining'])}" if outcome_["group"]["remaining"] else ""))
    for a in aircraft:
        o = outcome_[a.id]
        down = f"killed by {name[dead[a.id][1]]} at {clock(dead[a.id][0])}" if a.id in dead else "active"
        out.append(f"{a.name}: {o['result'] or 'no targets'} ({down})")
        for r in targets[a.id]:
            out.append(f"   {name[r['target']]}: " + (f"struck at {clock(r['t'])}" if r["state"] == "struck" else
                                                    f"already destroyed at {clock(r['t'])}, {r['why']}" if r["state"] == "destroyed" else f"missed, {r['why']}"))
    return out


def outcome(aircraft, targets, dead):
    """Individual and group results (ROADMAP step 7). An aircraft with no targets has only a status and no say in the group."""
    out, group = {}, []
    for a in aircraft:
        rs = targets[a.id]
        if not a.targets:
            out[a.id] = dict(result=None, status="killed" if a.id in dead else "active", remaining=[])
            continue
        left = [r["target"] for r in rs if r["state"] == "missed"]
        down = a.id in dead
        res = INCOMPLETE if left else (DRAW if down else PASS)
        out[a.id] = dict(result=res, status="killed" if down else "active", remaining=left)
        group.append((res, left))
    left = [o for _, l in group for o in l]
    if not group:
        g = None
    elif left:
        g = INCOMPLETE
    else:
        g = DRAW if any(r == DRAW for r, _ in group) else PASS
    out["group"] = dict(result=g, remaining=left)
    return out


def fit_route(start, points, targets, reach, shift=0.5):
    """Adjust a route so that every target (in order) comes within `reach` m of it (ROADMAP step 6).

    start: (3,) first position. points: [[x, y, z, speed], ...] drawn route (may be empty). targets: [(3,)] in order.
    A leg passing within reach is left alone. Otherwise the nearer end of the nearest leg is moved toward the target if
    that is under `shift` of the leg's length (a shifted leg); else a new point is inserted on the leg's closest approach
    (an inserted leg). With no route, one is generated from the targets. Returns (new points, notes). The input is not changed.
    """
    pts = [list(map(float, p)) for p in points]
    speed = pts[-1][3] if pts else 200.0
    notes = []
    stand = reach * .9
    for k, o in enumerate(map(lambda v: np.asarray(v, float), targets)):
        P = np.vstack([np.asarray(start, float)] + [np.asarray(p[:3], float) for p in pts]) if pts else np.asarray([start], float)
        if len(P) == 1:
            if np.linalg.norm(P[0] - o) <= reach:
                continue
            u = (o - P[0]) / max(np.linalg.norm(o - P[0]), 1e-9)
            pts.append([*(o - u * stand)[:2], P[0][2], speed])
            notes.append(f"target {k + 1}: route generated")
            continue
        best = (np.inf, 0, None)
        for j in range(len(P) - 1):
            a, b = P[j], P[j + 1]
            s = np.clip(np.dot(o - a, b - a) / max(np.dot(b - a, b - a), 1e-12), 0, 1)
            c = a + s * (b - a)
            d = np.linalg.norm(o - c)
            if d < best[0]:
                best = (d, j, c)
        d, j, c = best
        if d <= reach:
            continue
        a, b = P[j], P[j + 1]
        need = d - stand
        end = j + 1 if np.linalg.norm(b - c) <= np.linalg.norm(a - c) else j
        if end >= 1 and need < shift * np.linalg.norm(b - a):
            q = P[end]
            u = (o - q) / max(np.linalg.norm(o - q), 1e-9)
            pts[end - 1][:3] = list(q + u * np.linalg.norm(o - q) - stand)
            notes.append(f"target {k + 1}: leg {j + 1} shifted")
        else:
            u = (o - c) / max(np.linalg.norm(o - c), 1e-9)
            pts.insert(j, [*(c + u * need), pts[j][3] if j < len(pts) else speed])
            notes.append(f"target {k + 1}: leg inserted")
    return pts, notes
