"""Run the test range over time: who detects what, and why not."""
from __future__ import annotations

import numpy as np

from . import limits
from . import air, defence, flight, hot, ocean, pattern
from .const import C0, Cancelled
from .physics import SEAWATER_DENSITY, beam_loss, detection_chance, radar_snr, ridge_loss, snr_needed
from .project import Project, need_waterproof
from .rcs import Body, scatter, unit

DETECTED, WEAK, HIDDEN, OUTSIDE, NO_PATH, FAR = range(6)
STATES = ["Detected", "Too weak", "Hidden", "Outside beam", "No path", "Out of range"]
SIM_RAYS = 20_000
BENT = 41                        # points kept of each bent sound path
SPIKE_WINDOW = 5.0               # degrees of aspect angle over which the median signal is taken (timeline spikes)


def pairs(p: Project):
    """(emitter, receiver) pairs. Every emitter hears its own echo."""
    out = [(e, e) for e in p.emitters()]
    for r in p.items:
        if r.kind == "receiver":
            out += [(e, r) for e in p.emitters() if not r.listens or e.id in r.listens]
    return out


def _off_beam(it, v, t):
    """Angle between an item's beam and the direction v, split into bearing and elevation, degrees."""
    if it.aim == "track":
        return np.zeros(len(v)), np.zeros(len(v))
    el = np.degrees(np.arcsin(np.clip(v[:, 2], -1, 1))) - it.elevation
    if it.aim == "rotate":                          # the beam passes every bearing once per turn
        return np.zeros(len(v)), el
    b = np.degrees(np.arctan2(v[:, 0], v[:, 1]))
    h = it.bearing + (it.headings(t) - it.heading if it.path["kind"] != "still" else 0)
    return (b - h + 180) % 360 - 180, el


def _beam_db(it, v, t):
    a, b = _off_beam(it, v, t)
    return beam_loss(a, it.beam_az) + beam_loss(b, it.beam_el)


def _bent(site, a, x, f):
    """Bent paths from a to x: (loss, time, direction leaving a, direction from x back along the path, points), or None."""
    ps = ocean.find_paths(site, a, x, f)
    if not ps:
        return None
    best = ps[0]                                    # the strongest sets the angles; echoes add their power
    h = (x - a)[:2] / max(np.hypot(*(x - a)[:2]), 1e-9)
    out, back = np.radians(best.leave), np.radians(best.arrive)
    s = np.linspace(0, best.r[-1], BENT)
    pts = np.c_[a[:2] + s[:, None] * h, np.interp(s, best.r, best.z)]
    return (-10 * np.log10(sum(10 ** (-p.loss / 10) for p in ps)), best.time, np.r_[h * np.cos(out), np.sin(out)],
            -np.r_[h * np.cos(back), np.sin(back)], pts.astype(np.float32))


def _prepare(p: Project, t):
    """What every sample needs: objects, pairs, bodies, and the heat soaked in along the whole planned path."""
    p.refresh_routes()
    objs = [o for o in p.items if o.kind == "object" and p.model(o.model)]
    prs = pairs(p)
    if p.site.has_water() and any(e.kind == "sonar" for e, _ in prs):
        need_waterproof(p, *(p.model(o.model) for o in objs if (o.position(t)[:, 2] < 0).any()))
    flown = {o.model: p.flown(o.model) for o in objs}
    bodies = {k: Body.of(m) for k, m in flown.items()}
    warn, heat, warm = [], [], {}
    for o in objs:
        X = o.position(t)
        under = p.site.has_water() & (X[:, 2] < 0)
        m, soaks = flown[o.model], None
        if hot.flies(o) and p.calc.get("heat", True) and not under.all():
            soaks = hot.along(m, p.mats(), t, hot.path_speed(o, t), X[:, 2], flight.settings(m)["warmer"])
            fails = sorted((f for s in soaks.values() for f in s.failures), key=lambda f: f.time)
            heat.append(dict(object=o.id, hottest=np.max([s.hottest.max(1) if s.plies else np.full(len(t), np.nan) for s in soaks.values()], axis=0),
                             failures=[{**f.__dict__, "text": f.text()} for f in fails]))
            notes = [n for s in soaks.values() for n in s.notes]
            if max((np.abs(s.hottest - hot.ROOM).max() for s in soaks.values() if s.plies), default=0) > hot.SMALL or any("Choose what" in n for n in notes):
                warn += [f"{o.name}: {n}" for n in notes]
            warn += [f"{o.name}: {f.text()}" for f in fails]
        warm[o.id] = (m, soaks, {}) if soaks else None
    return objs, prs, bodies, heat, warn, warm


def run(p: Project, progress=None, stop=None):
    """Returns a dict of plain values and arrays, ready to save with the project."""
    t = np.linspace(0, p.sim["duration"], int(p.sim["samples"]))
    objs, prs, bodies, heat, warn, warm = _prepare(p, t)
    rows = []
    total = max(1, len(objs) * len(prs))
    for a, o in enumerate(objs):
        X, R = o.position(t), o.rotations(t)
        under = p.site.has_water() & (X[:, 2] < 0)
        for b, (e, r) in enumerate(prs):
            done = a * len(prs) + b

            def tick(x, done=done):
                if stop and stop():
                    raise Cancelled
                limits.breathe(stop)                       # slower while the computer is past 85% busy
                if progress:
                    progress((done + x) / total)
            tick(0)
            rows.append(_pair(p, t, o, X, R, under, e, r, bodies[o.model], tick, warn, warm[o.id]))
    if not objs:
        warn.append("There is no object on the range to look at")
    if not prs:
        warn.append("There is no radar or sonar on the range")
    for o in objs:
        mine = [r["state"] for r in rows if r["object"] == o.id]
        if mine and all(np.isin(s, (FAR, NO_PATH)).all() for s in mine) and any((s == FAR).any() for s in mine):
            warn.append(f"{o.name} never comes within range of a radar or sonar, so its echo was not calculated")
    answers = _answers(p, t, objs, rows, warn) if objs else []
    return dict(t=t, rows=rows, warnings=sorted(set(warn)), heat=heat, answers=answers)


def _answers(p, t, objs, rows, warn):
    """Who answers an alert, when, and the shots fired. One entry for each object and each radar, receiver and defence.

    A weapon may fire once the aircraft is detected within its reach (see defence.engage); its ready shots are shared by
    every aircraft on the range.
    """
    radars = [e for e in p.emitters() if e.kind == "radar"]
    items = [a for a in p.items if a.kind in ("radar", "receiver", "defence") and defence.reach_of(a)[0] is not None]
    weapons = {a.id: defence.weapons(a) for a in items}
    found, tracks = [], []
    for o in objs:
        X = o.position(t)
        mine = [r for r in rows if r["object"] == o.id and not r["sonar"]]
        near = {e.id: np.linalg.norm(X - e.position(t), axis=1) <= e.limit for e in radars}
        for a in items:
            s = defence.reach_of(a)[1]
            if a.kind == "defence":                            # alerted by its closest radar only, and only inside that radar's range
                on = defence.alerted_by(a, radars, t)
                close = np.any([near[i] & k for i, k in on.items()], axis=0) if on else np.zeros(len(t), bool)
                use = [(r["state"] == DETECTED) & on[r["emitter"]] for r in mine if r["emitter"] in on]
            else:
                calls = [a] if a.kind == "radar" else [e for e in radars if not a.listens or e.id in a.listens]
                close = np.any([near[e.id] for e in calls], axis=0) if calls else np.zeros(len(t), bool)
                use = [r["state"] == DETECTED for r in mine if r["receiver"] == a.id]
            seen = np.any(use, axis=0) if use else np.zeros(len(t), bool)
            P = a.position(t)
            sight = a.kind == "defence" and (s is None or s.guidance != "active radar")     # it needs a clear line to the aircraft itself
            memo = {}

            def clear(i, P=P, X=X, sight=sight, memo=memo):
                if not sight:
                    return True
                if i not in memo:
                    d, g = p.site.profile(P[i], X[i], radar=True)
                    memo[i] = bool(d[-1] < 1 or not ridge_loss(d, g, P[i, 2], X[i, 2], 1e-6, curved=True)[1])
                return memo[i]
            firsts, late = [], False
            for w, one in weapons[a.id]:
                reach = defence.in_reach(one, X, P, p.site.weather)
                k = next((i for i in np.flatnonzero(seen & reach) if clear(i)), None)
                if k is not None:
                    firsts.append(k)
                    tracks.append(defence.Track(w, o.id, t, X, P, reach, float(t[k]), defence.reach_of(one)[1], clear))
                    late |= bool(reach[-1])
            found.append((o, a, s, close, seen, min(firsts, default=None), late))
    shots, left = defence.engage(tracks, {w: one.rounds for ws in weapons.values() for w, one in ws if one.rounds is not None})
    out = []
    for o, a, s, close, seen, first, late in found:
        mine = sorted((x for w, _ in weapons[a.id] for x in shots.get((w, o.id), [])), key=lambda x: x[1])
        plane = next((one.system for w, one in weapons[a.id] if s and s.jet and shots.get((w, o.id))), None)
        hit = np.zeros(len(t), bool)
        if first is not None:
            hit[first] = True
        chance = 1 - float(np.prod([1 - x[3] for x in mine])) if mine else 0.0
        why = None
        if first is not None and not mine:
            why = ("every jet was already sent" if s and s.jet else "it had no shots left") if all(left.get(w) == 0 for w, _ in weapons[a.id]) else "it was already destroyed" if any(
                k[1] == o.id and v for k, v in shots.items()) else "the run ended before a jet could get there" if s and s.jet and late else "it left before any shot could meet it"
        st = defence.states(close, seen, hit, (mine[0][1] if mine else None if why.startswith(("it was already", "the run ended")) else False) if first is not None else None, t)
        when = lambda k: float(t[np.argmax(k)]) if k.any() else None
        out.append(dict(object=o.id, item=a.id, state=st, alert=when(seen), reached=when(hit),
                        launch=mine[0][0] if mine else None, hit=mine[0][1] if mine else None, at=mine[0][2].tolist() if mine else None,
                        shots=[dict(launch=x[0], hit=x[1], at=x[2].tolist(), kill=x[3]) for x in mine], chance=chance, why=why, plane=plane))
    for a in items:
        s = defence.reach_of(a)[1]
        if s and s.guess and a.reach is None:
            warn.append(f"{a.name}: the range of {s.name} is not published. {s.reach / 1000:g} km is a guess with 150% added")
        if a.kind == "defence" and not radars:
            warn.append(f"{a.name}: there is no radar on the range to alert it")
        elif a.kind == "defence" and not any(k.any() for k in defence.alerted_by(a, radars, t).values()):
            warn.append(f"{a.name}: it is never within range of its closest radar, so nothing alerts it. Place it nearer to a radar")
        if not any(k[0] in {w for w, _ in weapons[a.id]} for k in shots):
            continue
        if s and s.jet:
            for _, one in weapons[a.id]:
                x = defence.systems()[one.system]
                if x.estimated:
                    warn.append(f"{a.name}: the {', '.join(x.estimated)} of the {x.name} " + ("is an educated guess" if len(x.estimated) == 1 else "are educated guesses"))
            warn.append(f"{a.name}: an aircraft that a jet meets counts as destroyed. Jets dash the first {defence.DASH / 1000:g} km at top speed, then cruise")
            continue
        if s is None:
            warn.append(f"{a.name}: a typed range has no speed or reaction time, so its shots are taken as instant and sure")
            continue
        miss = [w for w, v in (("speed", s.flies), ("reaction time", s.reaction)) if v is None]
        if miss:
            warn.append(f"{a.name}: no {' or '.join(miss)} for {s.name}, so it is taken as instant")
        if s.estimated:
            warn.append(f"{a.name}: the {', '.join(s.estimated)} of {s.name} " + ("is an educated guess" if len(s.estimated) == 1 else "are educated guesses")
                        + (". It is aimed by hand" if s.manual else ""))
        if a.rounds is None and s.ready is None:
            warn.append(f"{a.name}: no ammunition count for {s.name}, so it never runs out")
        if s.kill is None:
            warn.append(f"{a.name}: no kill figure for {s.name}, so every shot that arrives destroys the aircraft")
    if out:
        warn.append("Shots leave after the reaction time and fly at the weapon's top speed in a straight line: the fastest case")
    return out


def strength(p, e, rt, rr, ze, zo, zr, s10, tl=None, r=None, warn=None):
    """Received signal above what can just be detected, dB, before terrain, beams and the receiver's own noise.

    rt, rr: distances from the object to emitter and receiver. ze, zo, zr: their heights. s10: echo area in dB of a square metre.
    tl: loss of both sound paths when they were followed, otherwise straight lines are used.
    """
    warn = [] if warn is None else warn
    r, S, site = r or e, e.sens, p.site
    need = snr_needed()
    if e.kind == "sonar":
        alpha = ocean.absorption(site, e.freq, max(0.0, -float(np.mean(zo))))
        if tl is None:
            tl = 20 * np.log10(rt) + alpha * rt + 20 * np.log10(rr) + alpha * rr
        tl = np.where(np.isfinite(tl), tl, 400.0)
        ts = s10 - 10 * np.log10(4 * np.pi)
        if S["mode"] == "range":
            warn.append(f"{e.name}: sensitivity is an assumption. It just detects a target strength of {S['ref']:g} dB at {S['range_m'] / 1000:g} km")
            return 40 * np.log10(S["range_m"]) + 2 * alpha * S["range_m"] - tl + ts - S["ref"]
        noise = S["noise_db"]
        if S.get("sea_noise"):
            noise = ocean.noise_in_beam(e.freq, S.get("bandwidth_hz", 100.0), r.beam_az, r.beam_el, site.wind, site.shipping)
            warn.append(f"{e.name}: the sea's background noise is {noise:.0f} dB in the beam, for {site.wind:g} m/s of wind. Noise "
                        "from the ship that carries the receiver is not included")
        return S["source_db"] - tl + ts - noise - need
    pr = e.pol if r is e or r.rx_pol == "same" else r.rx_pol
    ge, we = air.path_loss(e.freq, ze, zo, rt, site.weather, e.pol)
    gr, wr = air.path_loss(e.freq, zr, zo, rr, site.weather, pr)
    lost = ge + gr + we + wr
    if S["mode"] == "range":                           # the published range already includes the loss in clear air
        warn.append(f"{e.name}: sensitivity is an assumption. It just detects {S['ref']:g} m² at {S['range_m'] / 1000:g} km")
        z0 = float(np.ravel(ze)[0])
        ref = 2 * float(air.path_loss(e.freq, z0, z0, S["range_m"], None, e.pol)[0])
        return 40 * np.log10(S["range_m"] / np.sqrt(rt * rr)) + s10 - 10 * np.log10(max(S["ref"], 1e-12)) + ref - lost
    return radar_snr(S["power_w"], S["gain_db"], e.freq, 10 ** (s10 / 10), rt, rr, S["bandwidth_hz"],
                     S["noise_fig_db"], S["loss_db"], S["pulses"]) - need - lost


def _aspect(R, d):
    """Aspect angle swept so far, degrees: how far the direction d (toward the sensors, world axes) has turned in body axes."""
    b = unit(np.einsum("nji,nj->ni", R, d))
    turn = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", b[1:], b[:-1]), -1, 1)))
    return np.r_[0.0, np.cumsum(turn)]


def spikes(margin, aspect, window=SPIKE_WINDOW):
    """Glints that cause a detection, as radar cross-section measurements are summarised: the signal is over the detection level
    while its median over a sliding window of aspect angle (window degrees wide) stays below it. Returns a boolean per sample."""
    m, a = np.asarray(margin, float), np.asarray(aspect, float)
    lo, hi = np.searchsorted(a, a - window / 2, "left"), np.searchsorted(a, a + window / 2, "right")
    med = np.array([np.nanmedian(m[i:j]) if np.isfinite(m[i:j]).any() else np.nan for i, j in zip(lo, hi)])
    return (m >= 0) & (med < 0)


def actions(p: Project, result, upto=None):
    """The moments worth watching slowly, in time order: every shot, every hit (an interceptor's too) and every escape from
    a weapon that had detected the aircraft. Each is dict(t, kind, item, object, text, shot: the answer's shot, or None); upto as in events."""
    t = np.asarray(result["t"], float)
    t = t[:len(t) if upto is None else int(upto)]
    out = []
    if not len(t):
        return out
    for a in result.get("answers", []):
        it, o = p.item(a["item"]), p.item(a["object"])
        if it is None or o is None:
            continue
        add = lambda at, kind, text, it=it, o=o, shot=None: out.append(dict(t=float(at), kind=kind, item=it.id, object=o.id, text=text, shot=shot))
        for x in a.get("shots", []):
            if a.get("plane"):
                add(x["launch"], "shot", f"{it.name}: a {a['plane']} takes off toward {o.name}", shot=x)
                add(x["hit"], "hit", f"{o.name} intercepted by a {a['plane']} from {it.name}", shot=x)
            else:
                add(x["launch"], "shot", f"{it.name} fires at {o.name}", shot=x)
                add(x["hit"], "hit", f"{it.name} hits {o.name}", shot=x)
        if a.get("reached") is not None and (a.get("why") or "").startswith("it left"):      # not one already destroyed
            reach = defence.reach_of(it)[0]
            d = np.hypot(*(o.position(t) - it.position(t))[:, :2].T)
            gone = np.flatnonzero((t >= a["reached"]) & (d > reach)) if reach is not None else []
            if len(gone):
                add(t[gone[0]], "escape", f"{o.name} escapes {it.name}")
    return sorted((x for x in out if x["t"] <= t[-1] + 1e-9), key=lambda v: v["t"])


def events(p: Project, result, upto=None):
    """Moments to mark on the timeline, in time order: entering and leaving each ring, detected and lost, and spikes.
    Each is dict(t, kind, item, object, text). upto: the samples calculated so far (all when None)."""
    t = np.asarray(result["t"], float)
    n = len(t) if upto is None else int(upto)
    t = t[:n]
    out = []

    def edges(flag, k_in, k_out, item, obj, what):
        f = np.asarray(flag[:n], bool)
        for i in np.flatnonzero(f[1:] != f[:-1]) + 1:
            out.append(dict(t=float(t[i]), kind=k_in if f[i] else k_out, item=item.id, object=obj.id,
                            text=f"{obj.name} {'enters' if f[i] else 'leaves'} {item.name}'s {what}"))
    objs = {x["object"] for x in result["rows"]}
    for oid in objs:
        o = p.item(oid)
        if o is None or not len(t):
            continue
        X = o.position(t)
        for a in p.items:
            if a.kind not in ("radar", "sonar", "receiver", "defence"):
                continue
            d = np.hypot(*(X - a.position(t))[:, :2].T)
            if a.emitter():
                edges(d <= a.limit, "enter", "leave", a, o, "detection range")
            R = defence.reach_of(a)[0]
            if R is not None:
                edges(d <= R, "enter", "leave", a, o, "weapon reach")
    for x in result["rows"]:
        o, e, r = (p.item(x[k]) for k in ("object", "emitter", "receiver"))
        if None in (o, e, r):
            continue
        who = e.name + (f" → {r.name}" if r is not e else "")
        s = np.asarray(x["state"])[:n] == DETECTED
        for i in np.flatnonzero(s[1:] != s[:-1]) + 1:
            out.append(dict(t=float(t[i]), kind="detected" if s[i] else "lost", item=r.id, object=o.id,
                            text=f"{who}: {o.name} {'detected' if s[i] else 'lost'}"))
        if "aspect" in x and n:
            g = spikes(np.asarray(x["margin"])[:n], np.asarray(x["aspect"])[:n])
            for i in np.flatnonzero(g & ~np.r_[False, g[:-1]]):
                out.append(dict(t=float(t[i]), kind="spike", item=r.id, object=o.id,
                                text=f"{who}: a glint from {o.name} lifts the echo over the detection level"))
    return sorted(out, key=lambda v: v["t"])


class Stepper:
    """A range run calculated one moment at a time as the aircraft flies. Finished steps are kept.

    Changing the path ahead keeps the part already flown (replan); changing the model, its layers or a sensor clears it (scene)."""

    def __init__(self, p: Project):
        self.p = p.snapshot()
        self.t = np.linspace(0, self.p.sim["duration"], int(self.p.sim["samples"]))
        self.key = scene(self.p)
        self.done = 0
        self.rows = None
        self.flown = {}                                  # object id -> positions and headings of the steps finished
        self._ready()

    def _ready(self):
        p, t = self.p, self.t
        self.objs, self.prs, self.bodies, self.heat, self.warn, self.warm = _prepare(p, t)
        old = {(x["object"], x["emitter"], x["receiver"]): x for x in self.rows or []}
        rows = []
        for o in self.objs:
            X, R = o.position(t), o.rotations(t)
            under = p.site.has_water() & (X[:, 2] < 0)
            for e, r in self.prs:
                x = _pair(p, t, o, X, R, under, e, r, self.bodies[o.model], lambda _: None, [], self.warm[o.id], np.zeros(len(t), bool))
                was = old.get((o.id, e.id, r.id))
                if was is not None and self.done:
                    _merge(x, was, np.arange(len(t)) < self.done)
                rows.append(x)
        self.rows = rows

    def replan(self, p: Project):
        """Take a changed path. The steps already flown keep their results and positions."""
        if scene(p) != self.key or int(p.sim["samples"]) != len(self.t) or p.sim["duration"] != self.t[-1]:
            raise ValueError("The scene changed: start the run again")
        self.p = p.snapshot()
        self._ready()

    def step(self, upto, progress=None, stop=None):
        """Calculate the samples up to index upto (not included)."""
        upto = int(min(max(upto, self.done), len(self.t)))
        if upto == self.done:
            return
        p, t = self.p, self.t
        only = (np.arange(len(t)) >= self.done) & (np.arange(len(t)) < upto)
        total, k = max(1, len(self.objs) * len(self.prs)), 0
        for o in self.objs:
            X, R = o.position(t), o.rotations(t)
            under = p.site.has_water() & (X[:, 2] < 0)
            for e, r in self.prs:
                def tick(x, k=k):
                    if stop and stop():
                        raise Cancelled
                    limits.breathe(stop)                       # slower while the computer is past 85% busy
                    if progress:
                        progress((k + x) / total)
                x = _pair(p, t, o, X, R, under, e, r, self.bodies[o.model], tick, self.warn, self.warm[o.id], only)
                i = next(j for j, y in enumerate(self.rows) if (y["object"], y["emitter"], y["receiver"]) == (o.id, e.id, r.id))
                _merge(self.rows[i], x, only)
                k += 1
            f = self.flown.setdefault(o.id, dict(pos=np.full((len(t), 3), np.nan), heading=np.full(len(t), np.nan)))
            f["pos"][only], f["heading"][only] = X[only], o.headings(t)[only]
        self.done = upto

    def result(self):
        """Like run(), with done: how many samples are calculated. Answers cover only those."""
        warn = list(self.warn)
        n = self.done
        cut = [{k: (v[:n] if isinstance(v, np.ndarray) and v.shape[:1] == self.t.shape else v) for k, v in x.items()} for x in self.rows]
        answers = _answers(self.p, self.t[:n], self.objs, cut, warn) if self.objs and n else []
        flown = {k: dict(pos=v["pos"].tolist(), heading=v["heading"].tolist()) for k, v in self.flown.items()}
        return dict(t=self.t, rows=self.rows, warnings=sorted(set(warn)), heat=self.heat, answers=answers, done=n, flown=flown)


def _merge(into, new, mask):
    """Copy the masked samples of one result row into another."""
    for k, v in new.items():
        if isinstance(v, np.ndarray) and v.shape[:1] == mask.shape:
            into[k][mask] = v[mask]
        elif k == "legs":
            for a, b in zip(into[k], v):
                a[mask] = b[mask]


def scene(p: Project):
    """Fingerprint of everything but the objects' paths: a change here clears a step-by-step run."""
    q = p.snapshot()
    for it in q.items:
        if it.kind == "object":
            it.pos, it.path = [0.0, 0.0, 0.0], dict(kind="still", speed=0.0, course=0.0, climb=0.0, points=[])
            it.heading = it.pitch = it.roll = 0.0
    q.sim = {k: v for k, v in q.sim.items() if k not in ("duration", "samples", "auto")}
    return q.fingerprint()


def _pair(p, t, o, X, R, under, e, r, body, tick, warn, warm=None, only=None):
    """One emitter, receiver and object. Times t are when the signal reaches the object. warm: the model, its temperatures, and
    a store of the warm bodies made so far. only: the samples to calculate (all when None); the others are left with no path."""
    n, sonar, site = len(t), e.kind == "sonar", p.site
    mono = r is e
    c = p.sound_speed(max(0.0, -float(np.mean(X[:, 2])))) if sonar else C0
    Te, Tr = e.position(t), r.position(t)
    if sonar and (e.path["kind"] != "still" or r.path["kind"] != "still"):       # places when the sound left, and when the echo came back
        for _ in range(4):
            Te = e.position(t - np.linalg.norm(Te - X, axis=1) / c)
            Tr = r.position(t + np.linalg.norm(Tr - X, axis=1) / c)
    ve, vr = Te - X, Tr - X
    rt, rr = np.maximum(np.linalg.norm(ve, axis=1), 1e-3), np.maximum(np.linalg.norm(vr, axis=1), 1e-3)
    ds, dr = ve / rt[:, None], vr / rr[:, None]                # from the object, toward emitter and receiver
    le, lr = -ds, -dr                                          # from emitter and receiver, along the signal
    state = np.full(n, NO_PATH)
    loss, te, tr = np.zeros(n), rt / c, rr / c
    blocked = np.zeros(n, bool)
    lam = c / e.freq
    wet = (lambda P: site.is_water(P[:, 0], P[:, 1]) & (P[:, 2] <= 0)) if site.has_water() else (lambda P: np.zeros(len(P), bool))
    dry = lambda P: ~wet(P) | (P[:, 2] >= 0)
    ok = (wet(X) & wet(Te) & wet(Tr)) if sonar else (dry(X) & dry(Te) & dry(Tr)) & ~under
    if only is not None:
        ok = ok & only
    path, in_range = ok, np.maximum(rt, rr) <= e.limit
    ok = path & in_range                                       # nothing is worked out beyond the emitter's range (user, 2026-12-15)
    placed = e.path["kind"] == r.path["kind"] == o.path["kind"] == "still"
    still = placed and not o.spinning()
    bent = sonar and site.rays
    legs = [np.zeros((n, BENT, 3), np.float32) for _ in range(1 if mono else 2)] if bent else []
    tl = np.zeros((2, n))
    rays = np.nonzero(ok)[0]
    for i in rays:
        if placed and i > rays[0]:
            k0 = rays[0]
            loss[i], blocked[i], tl[:, i], te[i], tr[i] = loss[k0], blocked[k0], tl[:, k0], te[k0], tr[k0]
            for a in (ds, dr, le, lr, *legs):
                a[i] = a[k0]
            continue
        if bent:
            for j, q in enumerate((Te, Tr) if not mono or (Te[i] != Tr[i]).any() else (Te,)):
                b = _bent(site, q[i], X[i], e.freq)
                if b is None:
                    blocked[i] = True
                    tl[j, i] = np.inf
                    continue
                for k, v in zip(((tl[0], te, le, ds), (tl[1], tr, lr, dr))[j], b):
                    k[i] = v
                if j < len(legs):
                    legs[j][i] = b[4]
            if mono and (Te[i] == Tr[i]).all():
                tl[1, i], tr[i], lr[i], dr[i] = tl[0, i], te[i], le[i], ds[i]
            tick(.5 * i / n)
            continue
        for q, it, along in ((Te, e, le), (Tr, r, lr)) if not mono else ((Te, e, le),):
            d, g = site.profile(q[i], X[i], radar=not sonar)
            if d[-1] < 1:
                continue
            L, b = ridge_loss(d, g, q[i, 2], X[i, 2], lam, curved=not sonar)
            if site.reflect and not sonar and not b:
                off = float(_beam_db(it, along[i:i + 1], t[i:i + 1])[0])
                toward = lambda v, it=it, off=off, i=i: 10 ** ((off - float(_beam_db(it, v[None], t[i:i + 1])[0])) / 20)
                if it.aim == "track":                          # the beam points at the object, so the bounce is off its centre
                    b0 = np.degrees(np.arcsin(np.clip(along[i, 2], -1, 1)))
                    toward = lambda v, it=it, b0=b0: 10 ** (-float(beam_loss(np.degrees(np.arcsin(v[2])) - b0, it.beam_el)) / 20)
                pol = e.pol if it is e or r.rx_pol == "same" else r.rx_pol
                L -= 20 * np.log10(max(air.multipath(site, q[i], X[i], d, g, e.freq, pol, toward)[0], 1e-3))
            loss[i] += L * (2 if mono else 1)
            blocked[i] |= b
    a1, b1 = _off_beam(e, le, t)
    a2, b2 = _off_beam(r, lr, t)
    beam = (beam_loss(a1, e.beam_az) + beam_loss(b1, e.beam_el) + beam_loss(a2, r.beam_az) + beam_loss(b2, r.beam_el))
    outside = (np.abs(a1) > e.beam_az / 2) | (np.abs(b1) > e.beam_el / 2) | (np.abs(a2) > r.beam_az / 2) | (np.abs(b2) > r.beam_el / 2)
    sigma = np.full(n, np.nan)
    k = np.nonzero(ok)[0]
    if len(k):
        db = np.einsum("nji,nj->ni", R[k], ds[k])
        dr_b = db if mono else np.einsum("nji,nj->ni", R[k], dr[k])
        same = still and len(k) == n
        sel = slice(0, 1) if same else slice(None)
        parts = hot.groups(warm[0], warm[1], lam) if warm and not sonar else None
        group, mid = parts or (np.zeros(n, int), [None])
        used = [g for g in range(len(mid)) if (group[k] == g).any()]
        kept = pattern.find(p, o.model, e.freq, sonar, e.pol) if mono else None        # worked out already in another tab, or imported
        for j, g in enumerate(used):                           # an aircraft that warms is looked at once for each of a few temperatures
            on = slice(None) if len(used) == 1 else group[k] == g
            if mid[g] is None and kept is not None:
                sigma[k[on]] = pattern.toward(kept["data"], unit(db[on]))
                r_ = kept["data"]
                warn.append(f"{e.name}: the echo of {o.name} is read from its 3D RCS pattern, {len(r_['dirs']):,} directions about {r_['spacing']:.2g}° apart near "
                            "strong echoes. Between them it is blended, so a narrower spike can be missed")
                if rt[k][on].min() < 2 * body.size ** 2 / lam:
                    warn.append(f"{e.name}: {o.name} comes closer than {2 * body.size ** 2 / lam / 1000:.3g} km, where the pattern, made for a distant radar, reads too strong "
                                "square to large flat areas, by 10 dB or more close in")
                continue
            if mid[g] is None:
                b, mats = body, p.mats()
            else:
                if mid[g] not in warm[2]:
                    x, mats = hot.warm_model(warm[0], warm[1], mid[g], p.mats())
                    warm[2][mid[g]] = Body.of(x), mats
                b, mats = warm[2][mid[g]]
            step = lambda x, j=j: tick((.5 + .5 * (j + x) / len(used)) if bent else (j + x) / len(used))
            res = scatter(b, e.freq, unit(db[on][sel]), unit(dr_b[on][sel]), rt[k][on][sel], rr[k][on][sel], e.pol,
                          (SEAWATER_DENSITY, c) if sonar else None, mats, p.calc["edges"], p.calc["bounces"], progress=step, max_rays=SIM_RAYS,
                          pol_rx=None if mono or sonar or r.rx_pol == "same" else r.rx_pol, gpu=p.use_gpu())
            sigma[k[on]] = res.sigma if not same else res.sigma[0]
            warn += [f"{o.name}: {w}" for w in res.warnings]
    s10 = 10 * np.log10(np.maximum(np.where(np.isfinite(sigma), sigma, 1e-12), 1e-12))
    margin = strength(p, e, rt, rr, Te[:, 2], X[:, 2], Tr[:, 2], s10, tl.sum(0) if bent else None, r, warn)
    margin = margin - loss - beam - (0 if mono else r.noise)
    if bent:
        margin = np.where(blocked, np.minimum(margin, -1.0), margin)
        warn.append(f"{e.name}: {site.bed_loss:g} dB is assumed lost at each seabed reflection")
    elif sonar:
        warn.append(f"{e.name}: sound is assumed to travel in straight lines")
    if not sonar and site.reflect:
        warn.append("Ground reflection: every slope between the two ends that mirrors one toward the other, each with its own "
                    "ground type; the ground across the path is taken as level")
    hit = ok & (margin >= 0)
    state[path] = FAR
    state[ok] = WEAK
    state[ok & outside] = OUTSIDE
    state[ok & blocked] = HIDDEN
    state[hit] = DETECTED
    speed = lambda it, at: (it.position(at + .01) - it.position(at - .01)) / .02
    along = lambda u, v: np.einsum("ij,ij->i", u, v) / c
    vo, ee, rr_ = speed(o, t), along(le, speed(e, t - te)), along(lr, speed(r, t + tr))
    sent, heard = 1 - (along(-ds, vo) - ee) / (1 - ee), 1 + (along(-dr, vo) - rr_) / (1 + rr_)
    shift = sent / heard - 1                        # how much faster or slower the echo arrives than it was sent
    out = dict(object=o.id, emitter=e.id, receiver=r.id, sonar=sonar, state=state, rt=rt, rr=rr, sigma=sigma,
               margin=np.where(ok, margin, np.nan), chance=np.where(ok, detection_chance(margin + snr_needed()), 0.0),
               doppler=shift * e.freq, delay=te + tr, aspect=_aspect(R, ds + dr))
    if o.spinning():
        V = body.hull()
        v = np.cross(o.spin_axis(), V)                         # speed of each outer point, in body axes
        q = np.einsum("nji,nj->ni", R, ds + dr)
        out["spread"] = np.abs(v @ q.T).max(0) * e.freq / c
        step = o.spin["rpm"] * 360 / 60 * (t[1] - t[0]) if n > 1 else 0
        if abs(step) > 5:
            warn.append(f"{o.name} turns {abs(step):.0f}° between steps. Use more steps or a shorter time to see each turn")
    if bent:
        out["legs"] = legs
    return out
