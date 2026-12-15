"""The Radar Profile tab's further views: sweeps, parts of the model, heat and infrared, and measured results."""
from __future__ import annotations

import numpy as np
from PySide6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from .. import pattern, sparam, sphere, sweep
from ..physics import spectral_emission
from ..rcs import dbsm, direction
from ..report import BANDS
from . import theme
from .plots import RADAR, RAMP, HeatMap, RingPlot, XYPlot, radar_colours, radar_db, shade
from .widgets import Choice, Number, button, documents, label, row

VIEWS = [("All directions, with a limit", "all"), ("Frequency and angle", "freq"), ("Separate emitter and receiver", "two"), ("Map of all directions", "map"), ("Parts of the model", "parts")]
WHAT = {"all": "The echo in every direction, back to the sensor: round the side, round the top, and in 3D as a rounded body around the model. The further out and the hotter a lobe, the stronger the echo that way.",
        "freq": "How the echo changes with frequency, over the angles chosen at the top.",
        "two": "The emitter stays in one place and the receiver goes all the way round.",
        "map": "The echo over half of all directions at once, for one emitter.",
        "parts": "Which faces and sharp edges make the echo from one direction."}


class Studies:
    """Builds its sections into the report's panel. Results are kept with the project, each with the state it belongs to."""
    OPT = dict(view="all", fineness="Normal", limit_radar=None, limit_sonar=None, fill=None, see=0, pattern3d=True, cause=None, f1=None, f2=None, steps=31, tx_az=0.0, rx_el=0.0, behind=False, band="8–14 µm", meas_az=0.0, meas_stack=0)

    def __init__(self, tab):
        self.tab, self.win = tab, tab.win

    @property
    def p(self):
        return self.win.p

    @property
    def o(self):
        return self.tab.opt

    def sensor(self):
        """(frequency, sonar, polarization) of the chosen emitter."""
        e = self.tab.seen()
        return (e.freq, e.kind == "sonar", e.pol) if e else (10e9, False, "V")

    def put(self, k, rebuild=True):
        def f(v):
            self.o[k] = v
            if rebuild:
                self.tab.later()
        return f

    def key(self, kind):
        o = self.o
        if kind == "all":                              # shared with the Small Scale Range
            return pattern.key(self.p, o["model"], *self.sensor())
        use = {"cause": ("cause",), "freq": ("sector", "elevation", "f1", "f2", "steps"), "two": ("tx_az", "elevation", "rx_el"), "map": ("tx_az", "elevation", "behind"),
               "parts": ("tx_az", "elevation"), "ir": ("tx_az", "elevation", "band")}[kind]
        return "|".join([self.p.fingerprint(), str(o["model"]), self.tab.seen_key(), *(str(o[k]) for k in use)])

    def result(self, kind):
        """(result, whether it still belongs to what is set now)."""
        if kind == "all" and (e := pattern.find(self.p, self.o["model"], *self.sensor())) is not None:
            return e["data"], True
        r = self.p.results.get("study_" + kind)
        return (r["data"], r["key"] == self.key(kind)) if r and r["data"].get("model_id") == self.o["model"] else (None, False)

    def run(self, kind):
        from ..report import looks
        if kind == "all":
            r, fresh = self.result("all")
            if fresh and r.get("asked", 0) >= sphere.FINENESS[self.o["fineness"]]:
                self.tab.paint = "all"
                self.tab.show_result()
                self.win.message("Already worked out, here or in the Small Scale Range: shown without calculating again")
                return
        q, o, key = self.p.snapshot(), dict(self.o), self.key(kind)
        f, sonar, pol = self.sensor()
        m, tx = o["model"], (o["tx_az"], o["elevation"])
        dens, limit = self.tab.density() or 1.0, self.limit()

        def fn(prog, stop):
            k = dict(sonar=sonar, pol=pol, progress=prog, stop=stop)
            if kind == "all":
                r = sphere.all_directions(q, m, f, limit=limit, points=sphere.FINENESS[o["fineness"]], **k)
            elif kind == "cause":
                r = sweep.parts(q, m, f, tuple(o["cause"]), **k)
            elif kind == "freq":
                a, b = sorted((o["f1"] or f / 2, o["f2"] or f * 2))
                r = sweep.over_frequency(q, m, np.linspace(a, b, int(o["steps"])), looks(o["sector"], 73), o["elevation"], **k)
            elif kind == "two":
                r = sweep.two_places(q, m, f, tx, np.arange(0, 361, 2.0), o["rx_el"], **k)
            elif kind == "map":
                r = sweep.cosine_map(q, m, f, tx, behind=o["behind"], **k)
            elif kind == "parts":
                r = sweep.parts(q, m, f, tx, **k)
            else:
                r = sweep.infrared(q, m, f, tx, dens, BANDS[o["band"]])
            return dict(r, model_id=m)

        def done(r):
            if kind == "all":
                e = pattern.entry(q, m, r, sphere.FINENESS[o["fineness"]])
                if e["key"] == self.key("all"):
                    self.win.share(e, self.tab)
                else:                                  # changed meanwhile: kept, and marked out of date
                    pattern.keep(self.p, e)
            else:
                self.p.results["study_" + kind] = dict(key=key, data=r)
            self.win.dirty = True
            self.tab.paint = kind if kind in ("all", "cause", "parts", "ir") else self.tab.paint
            self.tab.show_result()
            self.win.message("Finished")
        self.win.start(fn, done, "Calculating")

    def stale(self, P, fresh):
        if not fresh:
            P.add(label("Out of date: the design or the choices have changed. Press Calculate again.", "warn"))

    # ------------------------------------------------------------ sweeps
    def build(self, P):
        o, (f, sonar, _) = self.o, self.sensor()
        P.head("Other views of the echo")
        v = o["view"]
        ws = [Choice(VIEWS, v, self.put("view"))]
        ws[0].setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToContents)
        k, u = (1e-3, "kHz") if sonar else (1e-9, "GHz")
        if v == "all":
            est = sphere.default_limit(sonar)[0]
            typed = self.limit() != est
            names = [("Coated submarine, full size (estimate)" if sonar else "Stealth aircraft (estimate)", False), ("Typed", True)]
            ws += [label("limit", wrap=False), Choice(names, typed, lambda t: self.set_limit(est + 1 if t else None)),
                   Number(self.limit(), "dB" if sonar else "dBsm", 1, -200, 200, 1, fn=self.set_limit),
                   label("fineness", wrap=False), Choice(list(sphere.FINENESS), o["fineness"], self.put("fineness"))]
            for c in ws[2], ws[5]:
                c.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToContents)
        elif v == "freq":
            ws += [label("from", wrap=False), Number(o["f1"] or f / 2, u, k, .001, 1e4, 3, fn=self.put("f1")), label("to", wrap=False),
                   Number(o["f2"] or f * 2, u, k, .001, 1e4, 3, fn=self.put("f2")), Number(o["steps"], "steps", 1, 3, 400, 0, fn=self.put("steps"))]
        else:
            ws += [label("emitter at", wrap=False), Number(o["tx_az"], "° azimuth", 1, -360, 360, 1, fn=self.put("tx_az"))]
        if v == "two":
            ws += [label("receiver at", wrap=False), Number(o["rx_el"], "° elevation", 1, -89, 89, 1, fn=self.put("rx_el"))]
        if v == "map":
            ws.append(Choice([("Back toward the emitter", False), ("Onward, past the model", True)], o["behind"], self.put("behind")))
            ws[-1].setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToContents)
        self.go = button("Calculate 3D profile" if v == "all" else "Calculate view", lambda: self.run(v))
        files = [button("Export pattern…", self.export, "Save the 3D profile with its model and layers as a file that this tab or the Small Scale "
                        "Range can open in any project"),
                 button("Import pattern…", self.win.import_echo, "Open a pattern saved here or in the Small Scale Range. The model comes with it "
                        "if this project does not have it")] if v == "all" else []
        P.add(row(*ws, self.go, stretch=True), *([row(*files, stretch=True)] if files else []))
        P.add(label(WHAT[v] + (" Azimuth 0° is ahead of the nose and 90° is to the left." if v not in ("freq", "all") else ""), "muted"))
        r, fresh = self.result(v)
        if r is None:
            return
        self.stale(P, fresh)
        if v == "all" and fresh and r.get("asked", 0) < sphere.FINENESS[o["fineness"]]:
            P.add(label(f"Worked out in {len(r['dirs']):,} directions. Press Calculate 3D profile for the {o['fineness'].lower()} setting.", "muted"))
        unit = "dB" if r["sonar"] else "dBsm"
        lv = (lambda x: dbsm(np.asarray(x) / (4 * np.pi))) if r["sonar"] else (lambda x: dbsm(np.asarray(x)))
        what = "Target strength" if r["sonar"] else "RCS"
        if v == "all":
            self.show_all(P, r, unit)
        elif v == "freq":
            x, s = r["freqs"] * k, r["sigma"]
            q = XYPlot(260)
            q.set(x, [("Average over the angles", lv(s.mean(1)), "s1", False), ("Largest", lv(s.max(1)), "s2", True)], f"Frequency, {u}", f"{what}, {unit}", floor=60)
            P.add(q)
            h = HeatMap()
            h.set(r["az"], x, lv(s.T), "Azimuth, °", f"Frequency, {u}", unit)
            P.add(h)
        elif v == "two":
            q = XYPlot(280)
            q.set(r["az"], [(what, lv(r["sigma"]), "s1", False)], "Receiver azimuth, °", f"{what}, {unit}", floor=60)
            q.mark = r["tx"][0] % 360
            P.add(q, label(f"Upright line: the emitter at {r['tx'][0]:g}°. Straight past the model, at {(r['tx'][0] + 180) % 360:g}°, the figure is "
                           "the shadow the model casts, not an echo.", "muted"))
        elif v == "map":
            h = HeatMap(420)
            h.set(r["axis"], r["axis"], lv(r["sigma"]), "Right, direction cosine", "Up, direction cosine", unit, round_=True)
            P.add(h, label(("The middle is straight past the model." if r["behind"] else "The middle is straight back to the emitter.")
                           + " Right and up are as seen from the emitter. 0.5 is 30° off the middle and the rim is 90° off.", "muted"))
        else:
            F, E = float(np.sum(r["faces"])), float(np.sum(r["edges"]))
            P.add(label(f"{what}: {float(lv(r['sigma'])):+.1f} {unit}. Faces and bounces make {100 * F:.0f}% of the signal, and sharp edges {100 * E:.0f}%. "
                        "A part below 0 works against the rest, so shares can pass 100%."))
            P.add(button("Show on the model", lambda: self.show("parts")))
        for w in r["warnings"]:
            P.add(label("• " + w, "muted"))

    # ------------------------------------------------------------ every direction
    def export(self):
        r, fresh = self.result("all")
        if fresh:
            self.win.export_echo(self.p, pattern.find(self.p, self.o["model"], *self.sensor()))
        else:
            self.win.message("Press Calculate 3D profile first: there is no pattern for these settings yet", "warn")

    def limit(self):
        v = self.o["limit_sonar" if self.sensor()[1] else "limit_radar"]
        return sphere.default_limit(self.sensor()[1])[0] if v is None else float(v)

    def set_limit(self, v):
        self.o["limit_sonar" if self.sensor()[1] else "limit_radar"] = v
        self.tab.later()

    def scale_of(self, r):
        """(lowest, highest) dB of all three graphs."""
        v = [sphere.level(r, r[k]).max() for k in ("sigma", "top", "side")]
        top = np.ceil((max(v) + .01) / 10) * 10
        return float(max(min(top - 60, np.floor(self.limit() / 10) * 10 - 10), top - 110)), float(top)

    def show_all(self, P, r, unit):
        o, m, lim = self.o, self.p.flown(self.o["model"]), self.limit()
        bad = sphere.failures(r, lim)
        P.add(label(f"{100 * bad['share']:.3g}% of all directions are over {lim:g} {unit}." if bad["worst"] else f"No direction is over {lim:g} {unit}."))
        src = sphere.default_limit(r["sonar"])
        P.add(label(("The starting limit is an estimate. " + ("It comes from a coated research model scaled to full size, and suits a full-size submarine only. "
                     if r["sonar"] else f"Public figures for stealth aircraft run from −20 to −40 dBsm, mostly for views from the nose, and {src[0]:g} is the middle. ")
                     + "Sources: data/aircraft/echo_thresholds.csv"), "muted"))
        if bad["worst"]:
            P.add(label("Strongest directions. Choose one to see what causes it:", wrap=False))
            bs = [button(f"{i + 1}:  {v:.1f} {unit}\naz {az:.0f}°, el {el:.0f}°", lambda a=az, e=el: self.why(a, e))
                  for i, (v, az, el, _) in enumerate(bad["worst"])]
            P.add(row(*bs[:4], stretch=True), *([row(*bs[4:], stretch=True)] if bs[4:] else []))
        lo, top = self.scale_of(r)
        V = m.V - (m.V.min(0) + m.V.max(0)) / 2
        t = (V / max(np.linalg.norm(V, axis=1).max(), 1e-12))[m.F[:: max(1, len(m.F) // 12_000)] if len(m.F) > 12_000 else m.F]
        big = o["fill"] in ("side", "top")
        h = max(330, self.tab.panel.viewport().height() - 70) if big else 330
        qs = []
        for k, name, names, shape, start, turn in (
                ("side", "Side view", ("Nose", "Above", "Tail", "Below"), np.stack([-t[..., 0], t[..., 2]], -1), 180.0, -1),
                ("top", "Top view", ("Nose", "Left", "Tail", "Right"), np.stack([-t[..., 1], t[..., 0]], -1), 90.0, 1)):
            if big and o["fill"] != k:
                continue
            q = RingPlot(h)
            q.set(r["ring"], sphere.level(r, r[k]), unit, names, shape, lo, top, lim, start, turn)
            P_ = self.boxed(row(label(name, "head", wrap=False), button("Show all" if big else "Fill", lambda k=k: self.fill(None if big else k)), stretch=True), q)
            qs.append(P_)
        P.add(row(*qs))
        P.add(label("Hatched red: over the limit, which is the dashed ring. All graphs share one scale in " + unit + ".", "muted"),
              row(button("Show the 3D graph", lambda: self.show("all")), stretch=True))

    @staticmethod
    def boxed(*ws):
        b = QWidget()
        v = QVBoxLayout(b)
        v.setContentsMargins(0, 0, 0, 0)
        for w in ws:
            v.addWidget(w)
        return b

    def fill(self, k):
        self.o["fill"] = k
        if k in ("side", "top"):
            self.tab.paint = None                      # the 3D graph makes room
        elif k is None:
            self.tab.paint = "all"
        self.tab.later()

    def why(self, az, el):
        self.o["cause"] = [round(float(az), 3), round(float(el), 3)]
        self.o["fill"] = None
        r, fresh = self.result("cause")
        if r is not None and fresh:
            self.show("cause")
        else:
            self.run("cause")

    def surface(self, r):
        """Points of the echo surface around the model, in metres, and its level from 0 to 1."""
        m = self.p.flown(self.o["model"])
        lo, top = self.scale_of(r)
        x = np.clip((sphere.level(r, r["sigma"]) - lo) / (top - lo), 0, 1)
        c, s = (m.V.min(0) + m.V.max(0)) / 2, m.size()
        return c + r["dirs"] * (s * (.6 + 1.1 * x))[:, None], x, c, s

    def paint_all(self, r, fresh):
        t, v, m, lim = self.tab, self.tab.view, self.p.flown(self.o["model"]), self.limit()
        P, x, c, s = self.surface(r)
        lo, top = self.scale_of(r)
        unit = "dB" if r["sonar"] else "dBsm"
        t.side_title.setText("Echo around the model")
        v.mesh("p_body", m.V, m.F)
        bad = sphere.failures(r, lim)
        k = (.6 + 1.1 * np.clip((lim - lo) / (top - lo), 0, 1)) * s
        if bad["worst"]:
            e = sphere.contour(r, lim)
            if len(e):
                v.lines("p_edge", c + e.reshape(-1, 3) * k * 1.004, np.arange(2 * len(e)).reshape(-1, 2), "error", 2.5)
            i = np.nonzero(bad["over"])[0]
            if bad["share"] < .2:                      # where most directions fail, dots would hide the surface
                v.points("p_over", (P[i] - c) * 1.004 + c, "error", 4, False)
            for j, (_, _, _, q) in enumerate(bad["worst"]):
                v.label(f"p_lab{j}", c + (P[q] - c) * 1.03, str(j + 1), size=14)
        ring = np.radians(np.arange(0, 361, 4))
        n = len(ring)
        shell = np.concatenate([np.stack(a, 1) for a in ((np.cos(ring), np.sin(ring), 0 * ring), (np.cos(ring), 0 * ring, np.sin(ring)),
                                                         (0 * ring, np.cos(ring), np.sin(ring)))])
        v.lines("p_shell", c + shell * k, [(i, i + 1) for i in range(3 * n - 1) if (i + 1) % n], "error", 1, .8)
        if self.o["pattern3d"]:
            if getattr(self, "_lobes", None) is None or self._lobes[0] is not r:
                self._lobes = (r, *sphere.lobes(r["dirs"], x))
            _, D, F, h, src = self._lobes
            V = c + D * (s * (.6 + 1.1 * h))[:, None]
            v.mesh("p_echo", V, F, rgb=radar_colours(h), opacity=1 - self.o["see"] / 100, smooth=True)
        self._cut = (P, x, c, r["dirs"])
        self.draw_cut()
        if not r["sonar"]:                             # the radar the study looks from, as a line out of the model
            d = direction(self.o["tx_az"], self.o["elevation"])[0]
            v.lines("p_radar", [c, c + d * s * 2.2], [[0, 1]], "accent", 2.5, .9)
            v.label("p_radar_label", c + d * s * 2.3, "Radar", "accent", 12)
        for name, d in (("Nose", (1, 0, 0)), ("Left", (0, 1, 0)), ("Above", (0, 0, 1))):
            v.label("p_at" + name, c + np.array(d) * s * 1.85, name, "muted", 12)
        t.side_scale.set(RADAR, [f"{lo:.0f} {unit}", f"{(lo + top) / 2:.0f}", f"{top:.0f} {unit}"])
        lv = sphere.level(r, r["sigma"])
        self._pick = (V, F, lv[src], r["dirs"][src], unit) if self.o["pattern3d"] else (P, r["tris"], lv, r["dirs"], unit)

    def draw_cut(self):
        """With the 3D pattern hidden, its cut in the plane across the line of sight, as a line round the model."""
        v = self.tab.view
        v.remove("p_cut")
        if self.o["pattern3d"] or getattr(self, "_cut", None) is None or self.tab.paint != "all":
            return
        P, x, c, dirs = self._cut
        n = v.eye() - v.focus()
        n = n / max(np.linalg.norm(n), 1e-12)
        u = np.cross(n, [0, 0, 1.0] if abs(n[2]) < .9 else [1.0, 0, 0])
        u /= np.linalg.norm(u)
        w = np.cross(n, u)
        t = np.linspace(0, 2 * np.pi, 181)
        ring = np.cos(t)[:, None] * u + np.sin(t)[:, None] * w
        near = np.argmax(ring @ dirs.T, 1)              # the nearest worked-out direction to each point of the cut
        pts = c + ring * np.linalg.norm(P[near] - c, axis=1)[:, None]
        mid = (x[near][:-1] + x[near][1:]) / 2
        v.lines("p_cut", pts, np.c_[np.arange(180), np.arange(1, 181)], "accent", 3, 1, rgb=radar_colours(mid))
        self.colour_faces(n)

    def colour_faces(self, n):
        """With the pattern hidden, the model's faces in the radar colours by their echo toward the viewer (direction n),
        worked out away from the window; a newer view replaces a colouring still running."""
        from .widgets import Job
        from .. import rcs
        m = self.p.flown(self.o["model"])
        if m is None:
            return
        f, sonar, pol = self.sensor()
        if sonar:
            return
        q, card = self.p.snapshot(), self.p.use_gpu()
        old = getattr(self, "_faces_job", None)
        if old is not None and old.isRunning():
            old.stopped = True
            old.finished_ok.disconnect()
            self._retired = getattr(self, "_retired", set()) | {old}
            old.finished.connect(lambda x=old: self._retired.discard(x))
        mm = q.flown(m.id)
        j = Job(lambda prog, stop: rcs.scatter(rcs.Body.of(mm), f, np.asarray(n, float)[None], pol=pol, stacks=mm.stacks,
                                               mats=q.mats(), edges=False, bounces=False, gpu=card).face_share)

        def done(share):
            v = self.tab.view
            if self.o["pattern3d"] or share is None or len(share) != len(m.F) or self.tab.paint != "all":
                return
            v.mesh("p_body", m.V, m.F, rgb=radar_colours(radar_db(share)[0]))
            self._face_share = (m, np.asarray(share, float))
            v.redraw()
        j.finished_ok.connect(done)
        self._faces_job = j
        j.start()

    @staticmethod
    def _hit(o, u, P, T):
        """(nearest triangle hit by the ray o + t u, its barycentric x and y), or None."""
        a, e1, e2 = P[T[:, 0]], P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]
        h = np.cross(u, e2)
        det = (e1 * h).sum(1)
        f = 1 / np.where(np.abs(det) < 1e-300, 1e-300, det)
        s = o - a
        x = f * (s * h).sum(1)
        q = np.cross(s, e1)
        y, z = f * (q @ u), f * (e2 * q).sum(1)
        ok = np.nonzero((x >= 0) & (y >= 0) & (x + y <= 1) & (z > 0))[0]
        if not len(ok):
            return None
        i = ok[np.argmin(z[ok])]
        return i, x[i], y[i]

    def point_face(self, at):
        """With the pattern hidden: the face under the mouse, its share of the echo toward the viewer and its layers."""
        m, share = self._face_share
        o, u = self.tab.view.ray(at)
        got = self._hit(o, u, m.V, m.F)
        if got is None:
            self.tab.view.corner_text("tl", "")
            return None
        i = int(got[0])
        st = m.stacks[int(m.face_stack[i])]
        layers = ", ".join(f"{l.material} {1000 * l.thickness:.3g} mm" for l in st.layers) or "no layers"
        words = (f"Face {i:,}: {100 * share[i]:.3g}% of the echo toward you ({10 * np.log10(max(share[i] / share.max(), 1e-30)):.1f} dB "
                 f"below the strongest face). Stack “{st.name}”: {layers}, on {st.base}")
        self.tab.view.corner_text("tl", words, "text", 13)
        return i, float(share[i])

    def point(self, at):
        """Direction and level of the echo surface under the mouse; with the pattern hidden, the face under it."""
        if self.tab.paint != "all":
            return None
        fs = getattr(self, "_face_share", None)
        if not self.o["pattern3d"] and fs is not None and fs[0] is self.p.flown(self.o["model"]) and len(fs[1]) == len(fs[0].F):
            return self.point_face(at)
        if getattr(self, "_pick", None) is None:
            return None
        P, T, lv, d, unit = self._pick
        o, u = self.tab.view.ray(at)
        got = self._hit(o, u, P, T)
        if got is None:
            self.tab.view.corner_text("tl", "")
            return None
        i, xi, yi = got
        n = T[i][np.argmax([1 - xi - yi, xi, yi])]      # the direction that makes the lobe there, with its own echo
        az, el = sphere.angles(d[n])
        out = float(az[0]), float(el[0]), float(lv[n])
        words = f"Azimuth {out[0]:.0f}°, elevation {out[1]:.0f}°: {out[2]:.1f} {unit}"
        if unit == "dBsm":
            m2 = 10 ** (out[2] / 10)
            words += f" ({m2:.3g} m²); a radar sees it at {m2 ** .25:.2f} × the range of a 1 m² target"
        self.tab.view.corner_text("tl", words, "text", 13)
        return out

    def show(self, kind):
        self.tab.paint = kind
        self.paint()

    # ------------------------------------------------------------ the model in colour
    def paint(self):
        """Draw the coloured model beside the report, if there is a result for it."""
        t, kind = self.tab, self.tab.paint
        r, fresh = self.result(kind) if kind else (None, False)
        m = self.p.flown(self.o["model"])
        on = r is not None and m is not None
        big = on and kind == "all" and self.o["fill"] == "3d"
        if on and (t.side.isHidden() or big == t.panel.isVisible()):
            w = max(t.width(), 800)
            t.side.show()
            t.panel.setVisible(not big)
            t.split.setSizes([int(.58 * w), int(.42 * w)])
        t.side.setVisible(on)
        t.panel.setVisible(not big)
        t.show_tools(kind == "all", big)
        if r is None or m is None:
            return
        v = t.view
        v.restyle()
        v.remove("p_")
        v.corner_text("tl", "")
        t.side_old.setText("" if fresh else "Out of date")
        if kind == "all":
            self.paint_all(r, fresh)
            if t.seen_model != (m.id, kind):
                t.seen_model = (m.id, kind)
                s = m.size()
                v.min_dist, v.max_dist = s * .01, s * 60
                v.look((m.V.min(0) + m.V.max(0)) / 2, s * 7, 35, 25)
            v.redraw()
            return
        if len(m.F) != len(r["rise"] if kind == "ir" else r["faces"]):
            t.side.hide()                              # the mesh has changed since
            return
        a = np.maximum(m.mesh().area_faces, 1e-12)
        if kind != "ir":
            d = r["faces"] / a
            top = max(float(np.percentile(np.abs(d), 99)), 1e-12)
            rgb, stops = radar_colours((d / top + 1) / 2), (RADAR[1], RADAR[len(RADAR) // 2], RADAR[-2])
            texts = ["Works against", "Adds nothing", "Adds to the echo"]
            t.side_title.setText("What makes the echo" + (f" toward azimuth {r['tx'][0]:.0f}°, elevation {r['tx'][1]:.0f}°" if kind == "cause" else ""))
            e = r["edges"]
            big = np.abs(e) > .02 * max(np.abs(e).max(initial=0), np.abs(r["faces"]).max(initial=0), 1e-12)
            for name, s, c in (("p_add", big & (e > 0), stops[2]), ("p_cut", big & (e < 0), stops[0])):
                if s.any():
                    v.lines(name, r["ends"][s].reshape(-1, 3), np.arange(2 * s.sum()).reshape(-1, 2), c, 5 if name == "p_add" else 3, front=True)
            from ..model import areas
            lab = areas(m)
            tot = np.bincount(lab, r["faces"])
            parts = [(abs(e[j]), f"Edge {100 * e[j]:+.0f}%", r["ends"][j].mean(0)) for j in np.argsort(-np.abs(e))[:4]]
            for j in np.argsort(-np.abs(tot))[:4]:
                s = lab == j
                parts.append((abs(tot[j]), f"Face {100 * tot[j]:+.0f}%", (m.V[m.F[s]].mean(1) * a[s, None]).sum(0) / a[s].sum()))
            named = []                                 # the largest parts, where their names do not cover each other
            for size, text, at in sorted(parts, key=lambda q: -q[0]):
                if size > .02 and len(named) < 4 and all(np.linalg.norm(at - q) > .12 * m.size() for q in named):
                    v.label(f"p_lab{len(named)}", at, text, size=12)
                    named.append(at)
        else:
            d = np.nan_to_num(r["extra"])
            top = max(float(d.max()), 1e-30)
            rgb, stops = shade(d / top), RAMP[theme.name()]
            rgb = np.where(np.isnan(r["extra"])[:, None], (np.array(theme.rgb("hidden")) * 255).astype(np.uint8), rgb)
            texts = ["No change", f"{top:.3g} W/m² more"]
            t.side_title.setText(f"Extra infrared, {r['band'][0]:g}–{r['band'][1]:g} µm")
        v.mesh("p_body", m.V, m.F, rgb=rgb, light=False)
        if m.cad:
            if len(m.wire):
                v.lines("p_net", m.V, m.wire[:, :2], "edge", 1.5, .7, front="near")
        elif len(m.F) < 20_000:
            e = np.unique(np.sort(np.concatenate([m.F[:, [0, 1]], m.F[:, [1, 2]], m.F[:, [2, 0]]]), 1), axis=0)
            v.lines("p_net", m.V, e, "edge", 1, .35)
        from ..rcs import direction
        u, c, s = direction(*r["tx"]), (m.V.min(0) + m.V.max(0)) / 2, m.size()
        v.lines("p_in", np.array([c + u * s * .95, c + u * s * .6]), [[0, 1]], "text", 2)
        v.label("p_from", c + u * s * .95, "Signal from here", size=12)
        t.side_scale.set(stops, texts)
        view = (m.id, kind, *(r["tx"] if kind == "cause" else ()))
        if t.seen_model != view:
            t.seen_model = view
            v.min_dist, v.max_dist = s * .01, s * 60
            v.look(c, s * 2.4, r["tx"][0] + 25, float(np.clip(r["tx"][1] + (20 if r["tx"][1] < 50 else -20), -85, 85)))
        v.redraw()

    # ------------------------------------------------------------ heat and infrared
    def heat(self, P, r):
        """Temperature through each stack, what it radiates, and the infrared view."""
        air = 293.15
        for x in r["heat"]:
            if "rise" not in x:
                continue
            if x.get("missing"):
                P.add(label(f"{x['stack']}: temperature through the stack needs the heat conductivity, heat capacity and density of "
                            + ", ".join(x["missing"]) + ". Type them in with New material on the Model tab.", "muted"))
            if "through" in x:
                i = [int(np.argmin(np.abs(x["time"] - k * x["settle"]))) for k in (.05, .25, 1)]
                name = lambda s: f"{s:.3g} s" if s < 120 else f"{s / 60:.3g} min"
                a, b = XYPlot(240), XYPlot(240)
                a.set(x["depth"] * 1000, [("Steady", x["steady"], "text", True)] + [(name(x["time"][j]), x["through"][j], c, False) for j, c in zip(i, ("s1", "s3", "s2"))],
                      "From the body outward, mm", "Warming, K")
                b.set(x["time"], [("Outside", x["through"][:, -1], "s1", False), ("Next to the body", x["through"][:, 0], "s2", True)], "Time, s", "Warming, K", lo=0)
                P.add(label(f"{x['stack']}: warming through the layers, then over time"), row(a, b))
                P.add(label("The body behind is taken to let no heat through, which is the warmest case.", "muted"))
            if "infrared" in x:
                w = np.linspace(2, 15, 200)
                q = XYPlot(230)
                e = x["emissivity"]
                q.set(w, [("At 20 °C", spectral_emission(air, w, e), "s1", True), (f"Warmed by {x['rise']:.3g} K", spectral_emission(air + x["rise"], w, e), "s2", False)],
                      "Wavelength, µm", "Radiated, W/m² per µm", lo=0)
                P.add(label(f"{x['stack']}: infrared given off, with emissivity {e:g} at every wavelength"), q)
        if any("rise" in x for x in r["heat"]):
            self.ir = button("Show infrared on the model", lambda: self.run("ir"), "Every face after long enough to settle, lit by the radar from the azimuth given here")
            P.add(row(label("Band", wrap=False), Choice(list(BANDS), self.o["band"], self.put("band", False)), label("radar at", wrap=False),
                      Number(self.o["tx_az"], "° azimuth", 1, -360, 360, 1, fn=self.put("tx_az", False)), self.ir, stretch=True))
            s, _ = self.result("ir")
            if s:
                P.add(label(f"Infrared view: the warmest face rises {s['rise'].max():.3g} K for {s['density']:.3g} W/m² arriving. Heat is not spread sideways."
                            + (" Emissivity is missing for " + ", ".join(s["missing"]) + ", shown in grey." if s["missing"] else ""), "muted"))

    # ------------------------------------------------------------ measured results
    def measured(self, P, r):
        P.head("Measured results")
        d = self.p.results.get("measured")
        load = button("Load measurement…", self.load, "Touchstone, or CSV with two columns: angle in deg or frequency in GHz, then the level in dB")
        if not d:
            P.add(row(load, stretch=True), label("Compare a measured curve with the calculated one.", "muted"))
            return
        P.add(row(load, button("Remove measurement", self.drop), stretch=True))
        try:
            x, calc, lab, unit, fit = self.partner(P, d, r)
            c = sparam.compare(x, calc, d["x"], d["y"], turn=fit)
        except ValueError as e:
            P.add(label(f"{d['name']}: {e}", "warn"))
            return
        s = 1e-9 if d["kind"] == "frequency" else 1
        mx = (d["x"] - x[0]) % 360 + x[0] if fit else d["x"]
        q = XYPlot(260)
        q.set(x * s, [("Calculated", calc, "s1", False), (f"Measured: {d['name']}", d["y"], "s2", False, mx * s)], lab, unit, floor=60)
        P.add(q)
        P.add(label(f"{c['points']} measured points. The measurement is {abs(c['mean']):.1f} dB {'above' if c['mean'] >= 0 else 'below'} the calculation on average, "
                    f"{c['rms']:.1f} dB apart overall (RMS), and {c['worst']:+.1f} dB at worst, at {c['at'] * s:.4g} {'GHz' if s != 1 else '°'}."))

    def partner(self, P, d, r):
        """The calculated curve a measurement belongs to: (x, dB, axis name, unit, whether x turns round)."""
        if d["kind"] == "angle":
            if r is None:
                raise ValueError("press Calculate at the top to compare it")
            lv = dbsm(r["sigma"] / (4 * np.pi) if r["sonar"] else r["sigma"])
            return r["az"], lv, "Azimuth, °", "Level, dB" if r["sonar"] else "RCS, dBsm", True
        m = self.p.flown(self.o["model"])
        if d["reflection"]:
            i = min(int(self.o["meas_stack"]), len(m.stacks) - 1)
            P.add(row(label("Compared with the stack, hit straight on:", wrap=False), Choice([(s.name, j) for j, s in enumerate(m.stacks)], i, self.put("meas_stack")), stretch=True))
            x = np.linspace(d["x"][0], d["x"][-1], 201)
            c = sweep.stack_curves(self.p, m.stacks[i], freqs=x)
            return x, 10 * np.log10(np.maximum(c["curves"]["Reflected, TE"], 1e-12)), "Frequency, GHz", "Reflected, dB", False
        s, _ = self.result("freq")
        if s is None:
            raise ValueError("choose Frequency and angle under Other views, and press Calculate view, to compare it")
        P.add(row(label("Measured at azimuth", wrap=False), Number(self.o["meas_az"], "°", 1, -360, 360, 1, fn=self.put("meas_az")), stretch=True))
        j = int(np.argmin(np.abs((s["az"] - self.o["meas_az"] + 180) % 360 - 180)))
        lv = dbsm(s["sigma"][:, j] / (4 * np.pi) if s["sonar"] else s["sigma"][:, j])
        return s["freqs"], lv, "Frequency, GHz", "Level, dB" if s["sonar"] else "RCS, dBsm", False

    def load(self, f=None):
        if not f:
            f, _ = QFileDialog.getOpenFileName(self.tab, "Load measurement", documents(), "Measurements (*.csv *.s1p *.s2p)")
        if not f:
            return
        try:
            self.p.results["measured"] = sparam.read_measured(f)
        except (ValueError, OSError) as e:
            self.win.message(f"The measurement could not be read: {e}", "error")
            return
        self.win.dirty = True
        self.tab.later()

    def drop(self):
        self.p.results.pop("measured", None)
        self.win.dirty = True
        self.tab.later()
