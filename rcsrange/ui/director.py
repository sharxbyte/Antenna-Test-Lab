"""How the Simulate tab plays the action: slowly, with the camera on it, and one thing at a time (user, 2026-12-15).

Queue keeps the mission time. Around each action (simulate.actions) lies a part that is played slowly. Parts that overlap
are played one after another in order of occurrence: at the end of one, time goes back to the start of the next. After the
last, time goes on from the furthest moment shown.

view() and Camera choose and fly the view: looking down at the isometric angle, turned so that the line from what comes in
to what it comes for lies across the screen, with both in the picture.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import effects

BEFORE, AFTER = 3.0, 3.0                    # seconds of the mission played slowly before and after an action
ISO = float(np.degrees(np.arctan(1 / np.sqrt(2))))      # 35.26 degrees: the isometric view's angle above the level
EASE = .3                                   # seconds in which the camera covers 63% of the way to where it should be
WIDE = 5.0                                  # camera distance over half the distance between the two things shown (view angle 30 degrees)
CLOSE = 6.0                                 # nearest camera distance, over the size of the thing shown


@dataclass
class Part:
    a: float
    b: float
    actions: list = field(default_factory=list)

    @property
    def key(self):                           # stays the same when later actions join it
        x = self.actions[0]
        return x["item"], x["object"], round(x["t"], 6)

    def nearest(self, t):
        return min(self.actions, key=lambda x: abs(x["t"] - t))


def parts(actions, end, apart):
    """The slow parts of a mission that ends at `end`. apart: one for each weapon and aircraft, in order of occurrence, so that
    simultaneous ones can be shown in turn; otherwise everything that overlaps is one part."""
    out = []
    for x in sorted(actions, key=lambda x: x["t"]):
        a, b = max(x["t"] - BEFORE, 0.0), min(x["t"] + AFTER, end)
        same = next((p for p in reversed(out) if a <= p.b and (not apart or p.key[:2] == (x["item"], x["object"]))), None)
        if same:
            same.b = max(same.b, b)
            same.actions.append(x)
        else:
            out.append(Part(a, b, [x]))
    return out


class Queue:
    def __init__(self):
        self.parts, self.now, self.t, self.high, self.shown = [], None, 0.0, 0.0, {}     # shown: up to where each part was played

    def set(self, parts):
        """New parts, as when another step was calculated. What was shown stays shown."""
        self.parts = parts
        if self.now is not None:
            self.now = next((p for p in parts if p.key == self.now.key), None)

    def seek(self, t):
        """The clock was moved by hand, or went back to the start of the loop."""
        self.t = self.high = t
        self.shown = {p.key: p.b for p in self.parts if p.b <= t}
        self.now = next((p for p in self.parts if p.a <= t < p.b), None)

    def start(self, p, first):
        return max(p.a, self.shown.get(p.key, -np.inf), first)

    def due(self, first=0.0, end=np.inf):
        """The next part that has begun by the furthest moment shown and was not played yet."""
        left = [p for p in self.parts if p.a <= self.high + 1e-9 and self.start(p, first) < min(p.b, end) - 1e-6]
        return min(left, key=lambda p: p.actions[0]["t"], default=None)

    def advance(self, dt, rate, slow, first=0.0, end=np.inf):
        """dt seconds of playback further, no further than `end`; first: the start of the loop. Parts are met exactly,
        however fast the rest plays."""
        while dt > 1e-9:
            if self.now is None:
                p = self.due(first, end)
                if p is not None:
                    self.now, self.t = p, self.start(p, first)
            if self.now is not None:
                until, r = min(self.now.b, end), slow
            else:
                until, r = min([p.a for p in self.parts if p.a > self.high + 1e-9] + [end]), rate
                if self.t >= end:
                    break
            if self.t + r * dt < until:
                self.t += r * dt
                self.high = max(self.high, self.t)
                break
            dt -= max(until - self.t, 0.0) / r
            self.t = until
            self.high = max(self.high, until)
            if self.now is not None:
                self.shown[self.now.key], self.now = self.now.b if self.now.b <= end else end, None
                p = self.due(first, end)
                self.now, self.t = p, self.high if p is None else self.start(p, first)
        return self.t

    def hold(self, t):
        """The calculation has only come as far as t."""
        if self.high == self.t:
            self.high = t
        self.t = t


def subject(p, x, t):
    """(what comes in, what it comes for, size of the thing the view closes in on) for an action at time t: two places."""
    if x.get("span"):
        return _span(x["span"], x["kind"], t)
    it, o = p.item(x["item"]), p.item(x["object"])
    m = p.model(o.model)
    size, plane, weapon = (m.size() if m else 15.0), o.position(t)[0], it.position(t)[0]
    if x["kind"] == "escape":
        return weapon + .9 * (plane - weapon), plane, size
    shot = x["shot"]
    at, left = np.asarray(shot["at"], float), it.position(shot["launch"])[0]
    go = effects.shot(shot, t, left)
    place = go[0] if go else left if t < shot["launch"] else at
    if x["kind"] == "shot":                                       # the weapon, and its shot leaving toward the aircraft
        return weapon, place if np.linalg.norm(place - weapon) > 1 else weapon + 100.0 * _unit(at - weapon), 40.0
    return place, plane if t < shot["hit"] else at, size


def _span(s, kind, t):
    """The subject of an action from the time-ordered pass (simulate._battle_actions): a missile in flight, a take-off or a crash,
    given as a start, an end and the times between."""
    a, b = np.asarray(s["a"], float), np.asarray(s["b"], float)
    here = a + (b - a) * float(np.clip((t - s["t0"]) / max(s["t1"] - s["t0"], 1e-9), 0, 1))
    if s["kind"] == "flight":
        if kind == "shot":                                        # leaving: the sender, and the missile on its way
            return a, here if np.linalg.norm(here - a) > 1 else a + 100.0 * _unit(b - a), 40.0
        return here, b, 40.0                                      # arriving: the missile, and what it comes for
    if s["kind"] == "takeoff":
        return a, here if np.linalg.norm(here - a) > 1 else a + 100.0 * _unit(b - a), 40.0
    return here, b, 40.0                                          # a crash: the stricken aircraft, and where it lands


def _unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else np.array([1.0, 0, 0])


def view(near, to, size, az0=-50.0, ground=None, az=None):
    """(focus, distance, azimuth, elevation) that shows two places. Of eight isometric views round them, the one that shows the
    line between them longest, is not blocked by the ground, and then lies closest to az0, the view before. az: keep this one."""
    near, to = np.asarray(near, float), np.asarray(to, float)
    focus, gap = (near + to) / 2, to - near
    dist = max(WIDE * .5 * np.linalg.norm(gap) * 1.2, CLOSE * size)
    if az is None:
        line = np.degrees(np.arctan2(gap[1], gap[0])) if np.hypot(*gap[:2]) > 1e-6 else az0 + 90
        best = []
        for turn in (90, -90, 60, -60, 120, -120, 30, -30):
            d = _way(line + turn)
            seen = np.linalg.norm(np.cross(_unit(gap), d))       # share of the line's length that can be seen
            eye = focus + d * dist
            blocked = ground is not None and any(_hidden(eye, q, ground) for q in (near, to))
            swing = abs((line + turn - az0 + 180) % 360 - 180) / 180
            best.append((seen - 2 * blocked - .05 * swing, line + turn))
        az = max(best)[1]
    return focus, float(dist), float((az + 180) % 360 - 180), ISO


def _way(az, el=ISO):
    a, e = np.radians([az, el])
    return np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])


def _hidden(eye, q, ground):
    P = eye + np.linspace(0, .97, 60)[:, None] * (q - eye)
    return bool((np.asarray(ground(P[:, 0], P[:, 1])) > P[:, 2] + 1).any())


class Camera:
    """Flies the 3D view to the part being played, and back to where the user had it."""

    def __init__(self, v):
        self.v, self.home, self.part, self.az, self.free = v, None, None, None, False     # home: the user's own view; free: the user took over

    def _at(self):
        d = np.asarray(self.v.camera.GetPosition(), float) - self.v.camera.GetFocalPoint()
        r = max(np.linalg.norm(d), 1e-9)
        return self.v.focus(), float(r), float(np.degrees(np.arctan2(d[1], d[0]))), float(np.degrees(np.arcsin(np.clip(d[2] / r, -1, 1))))

    def taken(self):
        """The user moved the camera: it is theirs until the next part."""
        self.free, self.home = True, None

    def follow(self, p, part, t, dt):
        """One frame; returns whether the camera moved."""
        key = part.key if part else None
        if key != self.part:
            self.part, self.az, self.free = key, None, False
        if self.free or part is None and self.home is None:
            return False
        now = self._at()
        if part is not None:
            if self.home is None:
                self.home = now
            x = part.nearest(t)
            near, to, size = subject(p, x, t)
            if self.az is None or self.az[0] != x["kind"]:        # chosen once for each action, so the view does not turn about
                self.az = x["kind"], view(near, to, size, now[2], p.site.height)[2]
            goal = view(near, to, size, az=self.az[1])
        else:
            goal = self.home
        k = 1 - np.exp(-max(dt, 0.0) / EASE)
        turn = (goal[2] - now[2] + 180) % 360 - 180
        new = (now[0] + k * (goal[0] - now[0]), now[1] * (goal[1] / now[1]) ** k, now[2] + k * turn, now[3] + k * (goal[3] - now[3]))
        if part is None and np.linalg.norm(goal[0] - now[0]) < .003 * goal[1] and abs(np.log(goal[1] / now[1])) < .003 and abs(turn) < .2:
            new, self.home = goal, None
        self.v.look(*new, draw=False)
        return True

    def back(self):
        """At once to the user's own view."""
        if self.home is not None:
            self.v.look(*self.home)
        self.home = self.part = None
