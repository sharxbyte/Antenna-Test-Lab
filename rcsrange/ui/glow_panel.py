"""Heat map of the reflected signal on the Test Range: its settings, and drawing it over the ground, the sea or a level slice."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QTimer

from .. import glow, simulate
from ..sphere import crossing
from .plots import RADAR, Scale, radar_colours
from .widgets import Choice, Number, button, check, label


class Glow:
    OPT = dict(on=False, emitter=None, where="surface", depth=50.0, detail="Normal", count=12, most=False, only=False, see=25)

    def __init__(self, tab):
        self.tab, self.win, self.o = tab, tab.win, dict(self.OPT)
        self.scale = None
        self.never = None                              # key() of the settings for which no aircraft is ever detected

    @property
    def p(self):
        return self.win.p

    def emitter(self):
        em = self.p.emitters()
        if self.o["emitter"] == "radars" and any(e.kind == "radar" for e in em):
            return next(e for e in em if e.kind == "radar")
        return next((e for e in em if e.id == self.o["emitter"]), em[0] if em else None)

    def chosen(self):
        """The emitter's id, or "radars" for every radar summed."""
        e = self.emitter()
        return "radars" if self.o["emitter"] == "radars" and e is not None else (e.id if e else None)

    def key(self):
        o, e = self.o, self.emitter()
        sonar = e is not None and e.kind == "sonar"
        return "|".join(map(str, (self.p.fingerprint(), self.chosen(), o["detail"], o["count"], o["where"] if sonar else "",
                                  o["depth"] if sonar and o["where"] == "slice" else "")))

    def result(self):
        """(heat map, whether it belongs to what is set now)."""
        r = self.p.results.get("glow")
        return (r["data"], r["key"] == self.key()) if r else (None, False)

    def put(self, k, rebuild=False):
        def f(v):
            self.o[k] = v
            if rebuild:
                QTimer.singleShot(0, self.tab.build)
            self.draw()
            self.tab.view.redraw()
        return f

    def build(self, P):
        o, e = self.o, self.emitter()
        P.head("Reflected signal on the ground")
        P.add(check("Show a heat map", o["on"], self.put("on", True)))
        self.scale = None
        if not o["on"]:
            return
        if e is None:
            P.add(label("Place a radar or sonar first.", "muted"))
            return
        radars = [i for i in self.p.emitters() if i.kind == "radar"]
        P.field("Emitter", Choice(([("Every radar, added together", "radars")] if len(radars) > 1 else [])
                                  + [(i.name, i.id) for i in self.p.emitters()], self.chosen(), self.put("emitter", True)))
        if e.kind == "sonar":
            P.field("Shown on", Choice([(n, k) for k, n in glow.SURFACES.items()], o["where"], self.put("where", True)))
            if o["where"] == "slice":
                P.field("Depth", Number(o["depth"], "m", 1, 1, 11_000, 1, fn=self.put("depth", True)))
        P.field("Detail", Choice(list(glow.DETAIL), o["detail"], self.put("detail", True)))
        moving = any(i.moving() for i in self.p.items)
        if moving:
            P.field("Moments", Number(o["count"], "along the path", 1, 1, 400, 0, fn=lambda v: self.put("count", True)(int(v))))
        P.add(button("Calculate heat map", self.run))
        P.add(label("Worked out, and shown, only for the time an aircraft is detected.", "muted"))
        if self.never == self.key():
            P.add(label("No aircraft is ever detected in this run, so there is no heat map.", "warn"))
            return
        r, fresh = self.result()
        if r is None:
            P.add(label("The signal that a receiver at each spot would get from the object's reflection.", "muted"))
            return
        if not fresh:
            P.add(label("Out of date: the scene or these choices have changed. Calculate it again.", "warn"))
        if len(r["t"]) > 1:
            P.field("Show", Choice([("Level now", False), ("Strongest over the path", True)], o["most"], self.put("most")))
        P.add(check("Only where a receiver would detect it", o["only"], self.put("only")))
        P.field("See-through", Number(o["see"], "%", 1, 0, 95, 0, fn=self.put("see")))
        self.scale = P.add(Scale())
        P.add(label("dB above what a receiver can just detect. The line marks 0 dB. The darkest colour is shadow or almost nothing.", "muted"))
        P.add(label("\n".join("• " + w for w in r["warnings"]), "muted"))
        self.draw()

    def run(self):
        q, o, key = self.p.snapshot(), dict(self.o), self.key()
        n = max(1, int(o["count"])) if any(i.moving() for i in q.items) else 1
        have, stamp, sonar = self.tab.result(), q.fingerprint(), self.emitter() is not None and self.emitter().kind == "sonar"
        if self.tab.stale() or (have and have.get("done", len(have["t"])) < len(have["t"])):
            have = None

        def work(prog, stop):
            # first when an aircraft is detected, from the run itself; then the map at moments spread over that time only
            run = have or simulate.run(q, lambda x: prog(.3 * x), stop)
            rows = [np.asarray(x["state"]) == simulate.DETECTED for x in run["rows"] if x["sonar"] == sonar]
            seen = np.any(rows, axis=0) if rows else np.zeros(len(run["t"]), bool)
            at = np.flatnonzero(seen)
            if not len(at):
                return run, None
            at = at[np.unique(np.linspace(0, len(at) - 1, min(n, len(at))).round().astype(int))]
            r = glow.make(q, chosen, np.asarray(run["t"])[at], o["detail"], o["where"], o["depth"], lambda x: prog(.3 + .7 * x), stop)
            return run, dict(r, when=np.asarray(run["t"]), seen=seen)

        def done(got):
            run, r = got
            self.win.share_all(simulate.take_patterns(run))
            if have is None and self.tab.stepper is None and self.p.fingerprint() == stamp:
                self.p.results["sim"] = dict(key=stamp, data=run)       # worked out on the way, so it is not run twice
                self.tab.update_strips()
            self.never = key if r is None else None
            if r is None:
                self.tab.build()
                self.tab.draw()
                self.win.message("No aircraft is detected during this run, so there is no heat map to calculate", "warn")
                return
            self.p.results["glow"] = dict(key=key, data=r)
            self.win.dirty = True
            self.tab.build()
            self.tab.draw()
            self.win.message("Heat map finished")
        chosen = self.chosen()
        self.win.start(work, done, "Calculating the heat map")

    def span(self, r):
        v = r["most"][np.isfinite(r["most"])]
        top = float(np.ceil((v.max() if len(v) else 0) / 10 + .01) * 10)
        return min(top - 60, -10.0), top

    def moment(self, r):
        """Index of the calculated moment nearest to the time shown, None for the strongest level, or -1 while nothing is detected."""
        if self.o["most"] and len(r["t"]) > 1:
            return None
        if "seen" in r and not r["seen"][int(np.argmin(np.abs(np.asarray(r["when"]) - self.tab.now())))]:
            return -1
        return int(np.argmin(np.abs(np.asarray(r["t"]) - self.tab.now())))

    def on_item(self, i):
        """Level that reaches another object, for its label, or None."""
        r, fresh = self.result()
        if not (self.o["on"] and fresh and self.tab.tabs.index() == 2) or (k := self.moment(r)) is None or k < 0:
            return None
        return r["others"][k].get(str(i))

    def draw(self):
        v = self.tab.view
        v.remove("glow")
        r, fresh = self.result()
        if not (self.o["on"] and fresh and self.tab.tabs.index() == 2):
            return
        k = self.shown = self.moment(r)
        if k == -1:
            return
        L = np.asarray(r["most"] if k is None else r["level"][k], float)
        lo, hi = self.span(r)
        n, m = L.shape
        X, Y = np.meshgrid(r["x"], r["y"], indexing="ij")
        P = np.c_[X.ravel(), Y.ravel(), np.asarray(r["z"], float).ravel() - (glow.ABOVE if not r["sonar"] else 0)]
        i = np.arange(n * m).reshape(n, m)
        a, b, c, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
        F = np.concatenate([np.c_[a, b, c], np.c_[a, c, d]])
        q = L.ravel()
        F = F[~np.isnan(q)[F].any(1)]                  # land for a sonar, or under the seabed
        q = np.where(np.isfinite(q), np.maximum(q, lo), lo)
        E = crossing(F, q, P, 0.0)
        if self.o["only"]:
            F = F[(q[F] >= 0).any(1)]
        if len(F):
            v.mesh("glow", P, F, rgb=radar_colours((q - lo) / (hi - lo)), opacity=1 - self.o["see"] / 100, light=False, smooth=True)
        if len(E):
            v.lines("glow_edge", E.reshape(-1, 3), np.arange(2 * len(E)).reshape(-1, 2), "text", 2, front=True)
        self.place()
        if self.scale is not None:
            self.scale.set(RADAR, [f"{lo:.0f} dB", f"{(lo + hi) / 2:.0f}", f"{hi:.0f} dB"])

    def place(self):
        """Keep the map clear of the ground, which is drawn more coarsely."""
        v = self.tab.view
        for k in ("glow", "glow_edge"):
            v.place(k, None, (0, 0, .004 * v.distance() * (1 if v.eye()[2] > 0 else -1)))

    def follow(self):
        """The time has moved."""
        r, fresh = self.result()
        if self.o["on"] and fresh and self.moment(r) != getattr(self, "shown", -2):
            self.draw()
