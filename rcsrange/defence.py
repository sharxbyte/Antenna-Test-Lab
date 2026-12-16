"""Air defences placed on the range, and the flights they meet.

Ranges are published figures (see data/defence/systems.csv). Where only a guess exists, WINDOW is added to it. Weapons that
need to see the aircraft, by light, heat or laser, lose range in fog and cloud.

A defence fires only once the aircraft has been detected while within its reach. Its shot leaves after the reaction
time and flies at the top speed (missiles) or muzzle velocity (guns), in a straight line to where the aircraft will be.
Both are the fastest case, so the aircraft is never safer than shown. An aircraft that leaves the reach before any shot
could arrive is safe. Each weapon has its ready shots (missiles, or gun bursts), shared by every aircraft, a time between
shots, and a chance that a shot that arrives destroys the aircraft: 1 unless a kill figure is published. Figures marked
"Estimate:" in systems.csv are educated guesses with their method; a figure that is missing altogether is taken as zero
time, no limit or a sure kill, and the run says so.

An air strip (class "air", data/defence/interceptors.csv) sends jets instead. A jet takes off one scramble time after the
detection, flies DASH at its top speed and the rest at its cruise speed, and fires its missile from the missile's range.
An aircraft that is met is always destroyed (user, 2026-12-15), so each jet takes one aircraft. Jets do not land again
within a run.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np

from . import air
from .const import EARTH_R_EFF, data_dir

WINDOW = 1.5                                  # added to a guessed range: 150% of it, so 2.5 times the guess
CLASSES = {"long": "Long-range missiles", "medium": "Medium-range missiles", "short": "Short-range missiles",
           "shoulder": "Shoulder-launched missiles", "turret": "Automatic turrets", "flak": "Anti-aircraft guns (flak)", "laser": "Lasers",
           "air": "Air strip (interceptor jets)"}
WAVE = {"infrared": 4e-6, "optical": .55e-6, "laser": 1.06e-6}       # m, of the light each needs
GUIDES = {"active radar": "The missile finds the aircraft with its own radar", "radar": "Guided by radar from the ground",
          "infrared": "Homes on heat, so fog and cloud shorten its range", "optical": "Aimed by eye or camera, so fog and cloud shorten its range",
          "laser": "A laser beam, so fog and cloud shorten its range"}
CLEAR_WAY, OPEN, PASSED, TRACKED, HIT, ESCAPED = "Clear", "In range", "Passed", "Detected", "Hit", "Escaped"
SHUT = "Shut down"
STATES = [CLEAR_WAY, OPEN, TRACKED, PASSED, HIT, ESCAPED, SHUT]   # blue, grey, yellow (detected), green, orange (hit), green, red (shut down)
LIGHT = 299_792_458.0                         # m/s, a laser's "shot"
SURE = .99                                    # chance of a kill after which no more shots are spent on an aircraft
SOUND = 295.07                                # m/s at 11 km, where jets fly (standard atmosphere)
DASH = 241e3                                  # m a jet flies at top speed: the F-35's published dash of 150 miles
JETS = 3                                      # planes of the first kind on a new air strip
RADAR_SYSTEM = "ess4Hundred (40N6E missile)"        # what a radar calls on, until another is chosen


def _rows(name):
    with open(data_dir() / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


@dataclass(frozen=True)
class Jet:
    """An interceptor and the missile it carries."""
    radius: float                             # m, combat radius
    dash: float                               # Mach, with afterburner where that is published
    cruise: float                             # Mach
    missile: str
    missile_range: float                      # m
    missile_mach: float
    missiles: int

    def time(self, d):
        """Seconds from take-off until its missile meets something d metres from the strip."""
        d = np.asarray(d, float)
        leg = np.maximum(d - self.missile_range, 0.0)
        fast = np.minimum(leg, DASH)
        return (fast / self.dash + (leg - fast) / self.cruise + np.minimum(d, self.missile_range) / self.missile_mach) / SOUND


@dataclass(frozen=True)
class System:
    name: str
    country: str
    kind: str
    published: float                          # m
    ceiling: float | None
    guidance: str
    guess: bool
    source: str
    note: str
    speed: float | None = None                # m/s, top speed of the missile or muzzle velocity of the shell
    reaction: float | None = None             # s, from detection to firing
    ready: int | None = None                  # shots ready: missiles, or gun bursts. None: no limit known
    between: float | None = None              # s between shots
    kill: float | None = None                 # chance a shot that arrives destroys the aircraft. None: taken as 1
    estimated: tuple = ()                     # which of speed, reaction, ready, between are educated guesses
    jet: Jet | None = None                    # the plane, for class "air"

    @property
    def manual(self):
        """Aimed and fired by a person: shoulder-launched, or aimed by eye."""
        return self.kind == "shoulder" or self.guidance == "optical"

    @property
    def flies(self):
        """m/s its shot travels at, or None when no speed is published."""
        return LIGHT if self.guidance == "laser" else self.speed

    @property
    def way(self):
        """What intercept needs of it: a speed in m/s, or for a jet the time it takes over a distance."""
        return self.jet.time if self.jet else self.flies

    @property
    def reach(self):
        return self.published * (1 + WINDOW) if self.guess else self.published

    def text(self):
        """Where the range comes from, in one sentence."""
        if not self.guess:
            return f"Published range: {self.published / 1000:g} km"
        return f"No range is published. {self.published / 1000:g} km is the best guess, and 150% is added to be safe"


@lru_cache(maxsize=1)
def systems():
    return {**_weapons(), **_jets()}


GAME_JET = dict(dash_mach=2.0, cruise_mach=0.9, missile_mach=4.0, missiles=4, scramble_s=300.0)   # game values where the table gives none


def _jets():
    out = {}
    for r in _rows("defence/interceptors.csv"):
        g = lambda k: float(r[k]) if r.get(k) else GAME_JET[k]
        missing = tuple(w for w, k in (("top speed", "dash_mach"), ("cruise speed", "cruise_mach"), ("missile speed", "missile_mach"),
                                       ("missile count", "missiles")) if not r.get(k))
        jet = Jet(float(r["radius_m"]), g("dash_mach"), g("cruise_mach"), r.get("missile") or "marker", float(r["missile_range_m"]), g("missile_mach"), int(g("missiles")))
        out[r["plane"]] = System(r["plane"], r["country"], "air", jet.radius + jet.missile_range, _num(r, "ceiling_m"), "active radar", False, r.get("source_url", ""),
                                 r.get("note", ""), jet.dash * SOUND, g("scramble_s"), JETS, None, 1.0,
                                 missing + tuple(w for w, k in (("combat radius", "radius"), ("top speed", "dash"), ("cruise speed", "cruise"), ("missile count", "missiles"))
                                                 if (r.get(k + "_location") or "").startswith("Estimate") and w not in missing), jet)
    return out


def planes(item):
    """{plane: how many} on an air strip."""
    return item.planes if item.planes is not None else {item.system: JETS}


def weapons(item):
    """[(number in engage, the item with one weapon)]: an air strip has one for every kind of plane that stands on it."""
    s = systems().get(item.system)
    if s is None or s.jet is None:
        return [(item.id, item)]
    return [((item.id, n), replace(item, system=n, planes={n: k}, rounds=k)) for n, k in planes(item).items() if k > 0 and n in systems()]


def _weapons():
    return {r["system"]: System(r["system"], r["country"], r["class"], float(r["range_m"]), float(r["ceiling_m"]) if r["ceiling_m"] else None,
                                r.get("guidance") or "radar", r.get("status") == "guess", r.get("source_url", ""), r.get("note", ""),
                                _num(r, "speed_m_s"), _num(r, "reaction_s"), _num(r, "ready_shots", int), _num(r, "between_s"), _num(r, "kill"),
                                tuple(k for k, c in (("speed", "speed"), ("reaction", "reaction"), ("ready", "ready"), ("between", "between"))
                                      if r.get(c + "_location", "").startswith("Estimate")))
            for r in _rows("defence/systems.csv")}


def _num(r, k, kind=float):
    return kind(float(r[k])) if r.get(k) else None


def first(kind):
    """The most advanced system of a class, which is the default."""
    return next(s.name for s in systems().values() if s.kind == kind)


@lru_cache(maxsize=1)
def missions():
    """{mission: [flights]}. The first of each is the most advanced, and the default."""
    out = {}
    for r in _rows("aircraft/missions.csv"):
        guess = [n for n, k in (("height", "height_status"), ("speed", "speed_status")) if r[k] == "guess"]
        out.setdefault(r["mission"], []).append(dict(aircraft=r["aircraft"], country=r["country"], height=float(r["height_m"]), speed=float(r["speed_m_s"]),
                                                     guess=guess, source=r["source_url"], note=r["note"]))
    return out


def reach_of(item):
    """(range in m, system or None) an item answers with. None for an item that answers with nothing."""
    s = systems().get(item.system)
    if s and s.jet:                                            # the plane on the strip that reaches furthest
        there = [systems()[n] for n, k in planes(item).items() if k > 0 and n in systems()]
        s = max(there, key=lambda x: x.reach) if there else s
        return (s.reach if there else 0.0), s
    r = item.reach if item.reach is not None else s.reach if s else None
    return r, s


def alerted_by(item, radars, t):
    """{radar id: at which times t it is the one that alerts this defence}: the closest radar, while the defence stands within
    that radar's detection range (user, 2026-12-15)."""
    if not radars:
        return {}
    d = np.array([np.linalg.norm(e.position(t) - item.position(t), axis=1) for e in radars])
    first = d.argmin(0)
    return {e.id: (first == i) & (d[i] <= e.limit) for i, e in enumerate(radars)}


def farthest(item, weather, rise, level=0.0):
    """Range in m at which the item's weapon can meet an aircraft `rise` m above it, in this weather. 0 where it cannot."""
    R, s = reach_of(item)
    if R is None or (s and s.ceiling is not None and rise > s.ceiling) or abs(rise) >= R:
        return 0.0
    if s is None or s.guidance not in WAVE:
        return R
    lo, hi = max(abs(rise), 1.0), R
    good = lambda d: _sees(s, R, d, level, level + rise, weather)
    if good(hi):
        return R
    if not good(lo):
        return 0.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if good(mid) else (lo, mid)
    return lo


def ring(item, weather, height, ground, limit=None):
    """Distance over level ground in m at which the item can answer an aircraft at `height` m above the sea. 0 where it cannot.

    ground: height of the ground at the item. limit: furthest distance at which its radar can detect anything.
    """
    rise = height - item.pos[2]
    R = farthest(item, weather, rise, item.pos[2])
    R = R if limit is None else min(R, limit)
    if R <= abs(rise):
        return 0.0
    s = reach_of(item)[1]
    far = float(np.sqrt(R ** 2 - rise ** 2))
    if item.kind == "defence" and s and s.guidance == "active radar":       # a radar elsewhere may see what this one cannot
        return far
    return min(far, horizon(item.pos[2] - ground, height - ground))


def horizon(a, b):
    """How far apart two heights in m above level ground still see each other by radar."""
    return float(np.sqrt(2 * EARTH_R_EFF) * (np.sqrt(max(a, 0.0)) + np.sqrt(max(b, 0.0))))


def _sees(s, R, d, z1, z2, weather):
    """Whether light over d m is no fainter than over the full range R m in clear air."""
    wave = WAVE[s.guidance]
    if s.guidance == "optical" and d > R:
        return False
    here = air.light_loss(wave, z1, z2, d, weather)
    best = air.light_loss(wave, z1, z1 + (z2 - z1) * min(R / max(d, 1e-9), 1e3) if d < R else z2, R, None)
    return here + 2 * np.log(d / R) <= best + 1e-9


def in_reach(item, X, P, weather):
    """For each position X (n, 3) of an aircraft and P (n, 3) of the item: can its weapon reach it, terrain aside."""
    R, s = reach_of(item)
    d, rise = np.linalg.norm(X - P, axis=1), X[:, 2] - P[:, 2]
    if R is None:
        return np.zeros(len(X), bool)
    ok = d <= R
    if s and s.ceiling is not None:
        ok &= rise <= s.ceiling
    if s and s.guidance in WAVE:
        for i in np.flatnonzero(ok):
            ok[i] = _sees(s, R, max(float(d[i]), 1.0), P[i, 2], X[i, 2], weather)
    return ok


def intercept(t, X, P, start, ok, speed, reaction=0.0, clear=None):
    """The shot that meets the aircraft first: (launch time, hit time, hit point) or None.

    t (n,): times. X, P (n, 3): aircraft and weapon positions. start: time the aircraft was first detected within reach.
    ok (n,): the aircraft is within the weapon's reach there. speed: m/s of the shot, None or inf for at once.
    The shot may leave at any moment from start + reaction on, so it meets the aircraft at the first point within
    reach that it can fly to by then. speed may also be a function that gives the time over a distance (Jet.time). clear(i): whether step i also has a clear line; asked only of steps that would
    otherwise do, in order.
    """
    t, X, P, ok = np.asarray(t, float), np.asarray(X, float), np.asarray(P, float), np.asarray(ok, bool)
    d = np.linalg.norm(X - P, axis=1)
    way = speed if callable(speed) else (lambda q: q / speed) if speed else (lambda q: 0.0 * q)
    fly = way(d)
    slack = t - fly - start - (reaction or 0.0)                # >= 0 where a shot fired in time arrives
    can = np.flatnonzero(ok & (slack >= -1e-9))
    j = next((int(i) for i in can if clear is None or clear(int(i))), None)
    if j is None:
        return None
    hit = t[j]
    if j and ok[j - 1] and slack[j - 1] < 0:                   # the crossing between two steps
        f = slack[j - 1] / (slack[j - 1] - slack[j])
        hit = t[j - 1] + f * (t[j] - t[j - 1])
    x = np.array([np.interp(hit, t, X[:, k]) for k in range(3)])
    p = np.array([np.interp(hit, t, P[:, k]) for k in range(3)])
    launch = hit - way(np.linalg.norm(x - p))
    return float(launch), float(hit), x


@dataclass
class Track:
    """One weapon against one aircraft: what engage needs. clear(i): a clear line at step i (cached by the caller)."""
    weapon: int
    target: int
    t: np.ndarray
    X: np.ndarray
    P: np.ndarray
    ok: np.ndarray
    start: float                              # first detection within reach
    system: System | None
    clear: object = None


def engage(tracks, ready=None):
    """Shots by every weapon at every aircraft, in time order: {(weapon, target): [(launch, hit, at, kill chance)]}.

    ready: {weapon: shots}, overriding the system's figure. A weapon's shots are shared by all aircraft. It fires as soon
    as a shot can meet one (the earliest launch over all weapons goes first), waits `between` s, and keeps firing at an
    aircraft until the chance it has been destroyed reaches SURE.
    """
    left = {k.weapon: (ready or {}).get(k.weapon, k.system.ready if k.system else None) for k in tracks}
    free = {k.weapon: -np.inf for k in tracks}
    alive = {k.target: 1.0 for k in tracks}
    shots = {(k.weapon, k.target): [] for k in tracks}
    for _ in range(100_000):
        best = None
        for k in tracks:
            if left[k.weapon] == 0 or alive[k.target] <= 1 - SURE:
                continue
            s = k.system
            go = max(k.start + ((s.reaction or 0.0) if s else 0.0), free[k.weapon])
            shot = intercept(k.t, k.X, k.P, go, k.ok, s.way if s else None, 0.0, k.clear)
            first = shot and shot[1 if s and s.jet else 0]     # a jet is in the air for minutes: others may shoot meanwhile
            if shot and (best is None or first < best[2]):
                best = k, shot, first
        if best is None:
            break
        k, (launch, hit, at), _ = best
        s = k.system
        pk = s.kill if s and s.kill is not None else 1.0
        shots[(k.weapon, k.target)].append((launch, hit, at, pk))
        if left[k.weapon] is not None:
            left[k.weapon] -= 1
        free[k.weapon] = launch + max((s.between or 0.0) if s else 0.0, 1e-6)
        alive[k.target] *= 1 - pk
    return shots, left


def states(near, detected, reached, hit=None, t=None, down=None):
    """State number at each step (see STATES), from: inside the detection range, detected, and inside the weapon's reach.

    hit: None to leave time of flight out (red from the first detection within reach on); otherwise the time the shot
    arrives, or False when none can, which makes it "Escaped" from that detection on. t: the times, needed with hit and down.
    down: the time the aircraft reached the surface after being hit: "Shut down" from then on.
    """
    near, red = np.asarray(near, bool), np.maximum.accumulate(np.asarray(detected, bool) & np.asarray(reached, bool))
    been = np.maximum.accumulate(near)
    out = np.where(red, 2, np.where(near, 1, np.where(been, 3, 0))).astype(np.int8)
    if hit is False:
        out[red] = 5
    elif hit is not None:
        out[np.asarray(t) >= hit - 1e-9] = 4
    if down is not None:
        out[np.asarray(t) >= down - 1e-9] = 6
    return out
