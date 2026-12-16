"""Coverage Map: where the signal reaches over real ground, the power and height a path needs, and the best place to stand."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QSlider

from .. import ground, landcover, links, nec, terrain, weather
from ..const import EARTH_R_EFF
from . import common, plots, theme
from .common import Tab
from .plots import XYPlot
from .view3d import View3D
from .widgets import Choice, Number, button, check, documents, label, row

COLOURS = ("s4", "s1", "s3", "s5")
LEVELS = [(0, "Just enough"), (10, "Good, 10 dB to spare"), (20, "Strong, 20 dB"), (30, "Very strong, 30 dB")]


class MapTab(Tab):
    title = "Coverage Map"

    def make_middle(self):
        self.view = View3D()
        self.view.clicked.connect(self._click)
        return self.view

    def __init__(self, app):
        super().__init__(app)
        self.cover = self.path = None
        self.places, self.tool, self.tall, self.fit, self.paint = [], "point", 1.0, True, True
        self.info, self.warn, self.budget, self.credit = label(""), label("", "warn"), label(""), label("", "muted")
        for x in (self.info, self.budget):
            x.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.profile, self.heights = XYPlot(230), XYPlot(200)
        s = self.side
        s.head("Coverage")
        s.add(self.info)
        for c, (_, t) in zip(COLOURS, LEVELS):
            box = label("", None, False)
            box.setFixedSize(26, 14)
            box.setStyleSheet(f"background: {theme.q(c).name()}")
            s.add(row(box, label(t, None, False), stretch=True))
        s.add(self.warn)
        s.head("Path to the last point")
        s.add(self.budget, self.profile, self.heights)
        s.add(self.credit)
        self.heights.hide()

    # ------------------------------------------------------------ controls
    def refresh(self):
        p, s, st, rx = self.panel, self.p.site, self.p.station, self.p.receiver
        st["design"] = min(st["design"], len(self.p.designs) - 1)
        p.reset()
        p.add(row(button("Work out the coverage", self.solve, "How strong the signal is on the ground all round the station", True), stretch=True))
        p.head("Map")
        here = s.where() or (None, None)
        lat, lon = [Number(v or 0.0, "°", 1, -a, a, 5, .1, fn) for v, a, fn in ((here[0], 85, lambda v: self._site("lat", v)), (here[1], 180, lambda v: self._site("lon", v)))]
        p.field("Latitude", lat)
        p.field("Longitude", lon)
        w = Number(self._half() * 2, "mi" if self.app.unit == "ft" else "km", 1 / 1609.344 if self.app.unit == "ft" else .001, .5, 700, 1, 5)
        w.setToolTip("Width of the square of land to fetch")
        p.field("Width", w)
        p.add(row(button("Fetch the land", lambda: self._fetch(lat.value(), lon.value(), w.value() / w.k), "Heights from the Copernicus satellite map. Uses the internet; only the names of whole-degree squares are sent"),
                  button("Open a file", self._file, "GeoTIFF, HGT, ASC or a grey picture"), stretch=True))
        if s.map is not None:
            p.add(row(button("Fetch trees and buildings", self._cover, "Land cover from ESA WorldCover: woods and towns stand in the way of the signal. Uses the internet"), button("Remove the map", self._clear), stretch=True))
        elif s.kind == "land":
            p.add(label("Flat land is used until a map is fetched", "muted"))
        p.field("Open ground", Choice([(g.replace(" (ITU)", ""), g) for g in links.known_grounds()], s.ground, lambda v: self._site("ground", v)))
        wt = s.weather
        p.field("Rain", Number(wt.get("rain", 0.0), "mm/h", 1, 0, 300, 1, 5, lambda v: (wt.update(rain=v), self._edited())))
        if s.where():
            p.add(button("Fetch the weather now", self._weather, "Rain, air and wind at this place, from Open-Meteo. Sends the place to about 10 m"))
        p.head("Your station")
        d = self.p.designs[st["design"]]
        p.field("Antenna", Choice([(x.name, i) for i, x in enumerate(self.p.designs)], st["design"], lambda v: self._st("design", v, True)))
        p.add(label(f"{d.freq / 1e6:.6g} MHz. Change it in Antenna design", "muted"))
        p.field("Antenna height", self.metres(st["height"], lambda v: self._st("height", max(v, .1)), .1, 3000, "Above the ground at its foot"))
        p.field("Transmitter power", Number(st["power"], "W", 1, 1e-6, 5e6, 4, 5, lambda v: self._st("power", v)))
        p.field("Feed line loss", Number(st["loss"], "dB", 1, 0, 60, 2, .5, lambda v: self._st("loss", v)))
        p.field("Antenna turned", Number(st["turn"], "°", 1, -360, 360, 1, 5, lambda v: self._st("turn", v)))
        p.field("Place: east, north", row(self.metres(st["x"], lambda v: self._st("x", v), digits=0), self.metres(st["y"], lambda v: self._st("y", v), digits=0)))
        r = Number(st["reach"], "mi" if self.app.unit == "ft" else "km", 1 / 1609.344 if self.app.unit == "ft" else .001, .05, 500, 2, 5, lambda v: self._st("reach", v, True))
        r.setToolTip("How far out to work out the coverage")
        p.field("Look out to", r)
        p.head("Who listens")
        m = Choice([*links.MODES, "Own numbers"], st["mode"], self._mode)
        m.setToolTip("Fills in bandwidth and signal needed with planning values. Read your radio's data sheet for the real ones")
        p.field("Kind of signal", m)
        for t, k, u, lo, hi, tip in (("Antenna gain", "gain", "dBi", -40, 80, "Of the receiving antenna, less its feed line"), ("Bandwidth", "width", "Hz", 1, 1e9, "Of the receiver"),
                                     ("Signal over noise", "need", "dB", -40, 80, "Least that the receiver needs"), ("Receiver noise", "figure", "dB", 0, 60, "Its noise figure")):
            n = Number(getattr(rx, k), u, 1, lo, hi, 1, 1, lambda v, k=k: self._rx(k, v))
            n.setToolTip(tip)
            p.field(t, n)
        p.field("Its height", self.metres(rx.height, lambda v: self._rx("height", max(v, .1)), .1, 3000))
        p.field("Noise around it", Choice(list(links.NOISE), rx.area, lambda v: self._rx("area", v)))
        p.head("Click on the map to")
        p.add(Choice([("Check the path to a point", "point"), ("Place the station", "place"), ("Add a place that must be reached", "spot")], self.tool, lambda v: setattr(self, "tool", v)))
        if st["spots"]:
            p.add(label(f"{len(st['spots'])} place(s) must be reached", "muted"), button("Forget them", lambda: (st["spots"].clear(), self._edited(True))))
        p.add(button("Find the best place", self._best, "Try the station at 49 places round here: for the places that must be reached, or else for the most ground covered"))
        for i, (score, x, y, g) in enumerate(self.places[:4]):
            p.add(button(f"{i + 1}. " + (f"{score:.1f} dB to spare at the worst place" if st["spots"] else f"{score:,.0f} km² covered") + f", ground {self.length(g)}", lambda x=x, y=y: self._move(x, y), "Move the station here"))
        p.head("Picture")
        p.add(check("Show the coverage", self.paint, self._paint))
        q = QSlider(Qt.Orientation.Horizontal)
        q.setRange(10, 100)
        q.setValue(int(self.tall * 10))
        q.setToolTip("Draws hills taller than they are. The calculation does not change")
        q.valueChanged.connect(lambda v: (setattr(self, "tall", v / 10), self.view.set_heights(v / 10)))
        p.field("Hills drawn taller", q)
        self.credit.setText(s.map.credit if s.map is not None else "")
        self.draw()

    def _half(self):
        m = self.p.site.map
        return max(m.size()) / 2 if m is not None else max(self.p.station["reach"], 1000.0)

    def _edited(self, rebuild=False):
        self.changed()
        if self.cover is not None:
            self.warn.setText("Something changed since this coverage was worked out. Work it out again to see the effect")
        if rebuild:
            self.refresh()
        else:
            self.draw()

    def _site(self, k, v):
        setattr(self.p.site, k, v)
        if k in ("lat", "lon") and self.p.site.map is None and None in (self.p.site.lat, self.p.site.lon):
            self.p.site.lat, self.p.site.lon = self.p.site.lat or 0.0, self.p.site.lon or 0.0
        self._edited()

    def _st(self, k, v, rebuild=False):
        self.p.station[k] = v
        self._edited(rebuild)

    def _rx(self, k, v):
        setattr(self.p.receiver, k, v)
        if k in ("width", "need"):
            self.p.station["mode"] = "Own numbers"
        self._edited()

    def _mode(self, m):
        self.p.station["mode"] = m
        if m in links.MODES:
            self.p.receiver.width, self.p.receiver.need = links.MODES[m]
        self._edited(True)

    # ------------------------------------------------------------ the land
    def _fetch(self, lat, lon, width):
        def done(m):
            s = self.p.site
            s.map, s.cover_grid, s.kind, s.lat, s.lon, self.cover, self.fit = m, None, "land", None, None, None, True
            if m.z.min() < -1 or (m.z == 0).mean() > .02:
                s.kind = "mixed"
                s.coast, s.slope, s.depth = 1e9, 1e-9, 1.0                     # off the map the land goes on; on it, water lies where the map is at sea level
                s.map = terrain.HeightMap(np.where(m.z <= 0, -1.0, m.z), m.dx, m.dy, m.x0, m.y0, m.name, m.credit, m.lat, m.lon)
            self.p.station.update(x=0.0, y=0.0, spots=[], reach=min(self.p.station["reach"], width / 2))
            self.places, self.path = [], None
            self._edited(True)
            self.app.say(f"Heights from {m.z.min():.0f} to {m.z.max():.0f} m")
        self.run.start(lambda p, s: terrain.fetch_map(lat, lon, width, lambda x, t=None: p(x), stop=s), done, "Fetching the land")

    def _file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open a height map", documents(), "Height maps (*.tif *.tiff *.hgt *.asc *.png *.jpg *.bmp)")
        if not f:
            return
        try:
            m = terrain.read_map(f)
        except LookupError:
            w, ok = QInputDialog.getDouble(self, "Size of the map", "Width in km:", 10, .01, 2000, 3)
            if not ok:
                return
            lo, ok = QInputDialog.getDouble(self, "Heights", "Height of black, m:", 0, -12000, 9000, 1)
            hi, ok2 = QInputDialog.getDouble(self, "Heights", "Height of white, m:", 500, -12000, 9000, 1)
            if not (ok and ok2):
                return
            m = terrain.read_map(f, w * 1000, lo, hi)
        except (ValueError, OSError, KeyError) as e:
            self.app.say(str(e), True)
            return
        s = self.p.site
        s.map, s.cover_grid, s.kind, self.cover, self.fit = m, None, "land", None, True
        self._edited(True)

    def _clear(self):
        s = self.p.site
        s.lat, s.lon = s.where() or (None, None)
        s.map, s.cover_grid, s.kind, self.cover, self.fit = None, None, "land", None, True
        self._edited(True)

    def _cover(self):
        s, half = deepcopy(self.p.site), self._half()

        def done(g):
            self.p.site.cover_grid = g[0] if isinstance(g, tuple) else g
            self._edited(True)
            self.app.say("Trees and buildings are on the map")
        self.run.start(lambda p, stop: landcover.worldcover(s, half, progress=lambda x, t=None: p(x), stop=stop), done, "Fetching trees and buildings")

    def _weather(self):
        lat, lon = self.p.site.where()

        def done(got):
            weather.apply(self.p.site, got)
            self._edited(True)
            self.app.say(f"Weather of {got['time']}. " + " ".join(got["notes"]))
        self.run.start(lambda p, s: weather.fetch(lat, lon), done, "Fetching the weather")

    # ------------------------------------------------------------ the work
    def transmitter(self):
        """A function that makes the station ready in the background, from copies."""
        st, d = dict(self.p.station), deepcopy(self.p.designs[self.p.station["design"]])

        def make():
            d.power = 1.0
            if d.ground != "free" and d.kind in ("vertical", "phased"):        # it needs the ground to work: keep it, but only above the horizon
                d.ground, d.height = "perfect", "0"
                r = nec.of(d)
                r.gain, r.gain_v, r.gain_h = [np.concatenate([g, g[-2::-1]]) for g in (r.gain - 3.01, r.gain_v - 3.01, r.gain_h - 3.01)]
                r.theta = np.arange(len(r.gain)) * (r.theta[1] - r.theta[0])
            else:
                d.ground = "free"
                r = nec.of(d)
            return links.Transmitter(st["x"], st["y"], st["height"], d.freq, st["power"] * 10 ** (-st["loss"] / 10), r, 0.0, st["turn"], links.polarisation(r), d.name)
        return make

    def solve(self):
        s, rx, make, reach = deepcopy(self.p.site), replace(self.p.receiver), self.transmitter(), self.p.station["reach"]

        def done(c):
            self.cover = c
            f = c["freq"]
            t = [f"{c['area'] / 1e6:,.1f} km² covered, {c['area'] / c['whole']:.0%} of the circle", f"Farthest covered point: {self.far(c['farthest'])}", f"Noise at the receiver: {c['noise']:.0f} dBm"]
            self.info.setText("\n".join(t))
            w = []
            if f < 30e6:
                w.append("Below 30 MHz this shows the ground wave only, roughly. Waves returned by the sky are not in it: see Band conditions")
            if f > 250e6:
                w.append("Outside noise above 250 MHz is carried on from lower frequencies: an estimate")
            m = s.map
            if m is not None and (abs(self.p.station["x"]) + reach > m.size()[0] / 2 * 1.02 or abs(self.p.station["y"]) + reach > m.size()[1] / 2 * 1.02):
                w.append("Part of the circle lies off the map, where the land is taken as level at sea height")
            self.warn.setText("\n".join(w))
            self.draw()

        def work(p, stop):
            tx = make()
            return {**links.coverage(s, tx, rx, reach, 144, 90, p, stop), "freq": tx.freq}
        self.run.start(work, done, "Working out the coverage")

    def _click(self, pos, mods):
        q = self._ground_at(pos)
        if q is None:
            return
        if self.tool == "place":
            self._move(*q)
        elif self.tool == "spot":
            self.p.station["spots"].append([float(x) for x in q])
            self._edited(True)
        else:
            self._check(q)

    def _ground_at(self, pos):
        o, d = self.view.ray(pos)
        R = self._half() * 4
        t = np.linspace(0, 4 * R + np.linalg.norm(o), 4000)
        P = o + d * t[:, None]
        under = P[:, 2] < self.p.site.surface(P[:, 0], P[:, 1])
        i = int(np.argmax(under))
        return P[i, :2] if under[i] and i else None

    def _move(self, x, y):
        self.p.station.update(x=float(round(x, 1)), y=float(round(y, 1)))
        self._edited(True)

    def _check(self, q):
        s, rx, make = deepcopy(self.p.site), replace(self.p.receiver), self.transmitter()

        def work(p, stop):
            tx = make()
            r = links.receive(s, tx, rx, q)
            return tx, r, links.need_height(s, tx, rx, q, 60, lambda x: p(x), stop)

        def done(out):
            tx, r, (h, m, need) = out
            self.path = q
            L, st = r["loss"], self.p.station
            p_tx = r["power"] * 10 ** (st["loss"] / 10)
            t = [f"{self.far(r['distance'])} away: {r['dbm']:.0f} dBm, {abs(r['margin']):.1f} dB {'to spare' if r['margin'] >= 0 else 'too weak'}",
                 f"Sent towards it: {r['eirp']:.1f} dBm EIRP", f"Lost: {L['free']:.0f} dB distance, {L['terrain']:.0f} dB hills and the Earth's curve, {L['ground']:.0f} dB wave off the ground" + (f", {L['air']:.1f} dB air and rain" if L["air"] > .05 else ""),
                 f"Transmitter power needed: {p_tx:.3g} W" if p_tx < 1e6 else "No practical power would do: raise the antenna or move it",
                 f"Lowest antenna height that works: {self.length(need)}" if need else f"No height up to {self.length(60)} works at this power"]
            self.budget.setText("\n".join(t))
            d, g = r["profile"]
            k, u = (1 / 1609.344, "mi") if self.app.unit == "ft" else (.001, "km")
            ft, v = (1 / .3048, "ft") if self.app.unit == "ft" else (1, "m")
            D = d[-1]
            bulge = d * (D - d) / (2 * EARTH_R_EFF)
            a, b = g[0] + tx.height, g[-1] + rx.height
            zone = .6 * np.sqrt(299792458.0 / tx.freq * np.maximum(d * (D - d), 0) / max(D, 1))
            sight = a + (b - a) * d / max(D, 1)
            self.profile.set(d * k, [("Ground and curve", (g + bulge) * ft, "s3", False), ("Line of sight", sight * ft, "s1", False), ("Keep clear below", (sight - zone) * ft, "s1", "dot")], f"Distance, {u}", v)
            self.heights.set(h * ft, [("To spare", m, "s1", False)], f"Antenna height, {v}", "dB to spare", level=(0, "Enough"))
            self.heights.show()
            self.draw()
        self.run.start(work, done, "Checking the path")

    def _best(self):
        s, rx, make, st = deepcopy(self.p.site), replace(self.p.receiver), self.transmitter(), deepcopy(self.p.station)
        km, ok = QInputDialog.getDouble(self, "Find the best place", "Search this many km each way from the station:", min(st["reach"], self._half()) / 4000, .01, 200, 2)
        if not ok:
            return

        def done(out):
            self.places = out
            self.refresh()
            self.app.say("The best places are in the list. Choose one to move the station there")
        self.run.start(lambda p, stop: links.best_place(s, make(), rx, st["reach"], st["spots"], km * 1000, 49, p, stop), done, "Trying places")

    # ------------------------------------------------------------ the picture
    def draw(self):
        v, s, st = self.view, self.p.site, self.p.station
        half = max(self._half(), 1.0) if s.map is not None else st["reach"] * 1.1
        n = 220
        g = np.linspace(-half, half, n)
        c = (0, 0) if s.map is not None else (st["x"], st["y"])
        X, Y = np.meshgrid(g + c[0], g + c[1])
        Z = s.surface(X, Y)
        V = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
        i = (np.arange(n - 1)[:, None] * n + np.arange(n - 1)).ravel()
        F = np.concatenate([np.c_[i, i + 1, i + n + 1], np.c_[i, i + n + 1, i + n]])
        lo, hi = float(Z.min()), float(Z.max())
        rgb = plots._mix([theme.c("land"), theme.c("high")], (Z.ravel() - lo) / max(hi - lo, 1))
        if s.cover_grid is not None:
            k = s.cover(X, Y).ravel()
            for j, t in enumerate(ground.types()):
                tint = {"forest": (38, 84, 48), "town": (126, 112, 112), "water": (52, 110, 150)}.get(t.name)
                if tint:
                    rgb[k == j] = tint
        if s.has_water():
            rgb[np.asarray(s.is_water(X, Y)).ravel()] = (42, 106, 148)
        v.mesh("land", V, F, rgb=rgb, smooth=True)
        v.remove("cover", "mast", "spot", "slabel", "link", "ant")
        if self.cover is not None and self.paint:
            self._draw_cover(v, s)
        z = float(s.surface(st["x"], st["y"]))
        size = half * .05
        v.lines("mast", np.array([[st["x"], st["y"], z], [st["x"], st["y"], z + max(st["height"], size)]]), [[0, 1]], "pick", 4, front=True)
        v.label("mast_name", (st["x"], st["y"], z + max(st["height"], size)), self.p.designs[st["design"]].name)
        for j, q in enumerate(st["spots"]):
            v.points(f"spot{j}", np.array([[*q, float(s.surface(*q)) + 2]]), "s5", 11)
            v.label(f"slabel{j}", (*q, float(s.surface(*q))), f"Reach {j + 1}")
        if self.path is not None:
            q = self.path
            v.lines("link", np.array([[st["x"], st["y"], z + st["height"]], [*q, float(s.surface(*q)) + self.p.receiver.height]]), [[0, 1]], "s2", 3, front=True)
        v.corner_text("bl", "Left click: what the list on the left says. Right drag: turn. Middle drag: move. Wheel: zoom")
        if self.fit:
            v.look((*c, (lo + hi) / 2), half * 3, -90, 50)
            self.fit = False
        v.redraw()

    def _draw_cover(self, v, s):
        c = self.cover
        az, d, m = np.r_[c["az"], c["az"][0]], c["d"], np.concatenate([c["margin"], c["margin"][:1]])
        x, y = c["at"][0] + np.cos(az)[:, None] * d, c["at"][1] + np.sin(az)[:, None] * d
        z = s.surface(x, y) + max(2.0, c["reach"] * .002)
        a, b = m.shape
        V = np.c_[x.ravel(), y.ravel(), z.ravel()]
        i = (np.arange(a - 1)[:, None] * b + np.arange(b - 1)).ravel()
        Q = np.stack([i, i + b, i + b + 1, i + 1], 1)
        g = m.ravel()[Q].mean(1)
        for k, (lim, _) in enumerate(LEVELS):
            top = LEVELS[k + 1][0] if k + 1 < len(LEVELS) else np.inf
            q = Q[(g >= lim) & (g < top)]
            if len(q):
                v.mesh(f"cover{k}", V, np.concatenate([q[:, :3], q[:, [0, 2, 3]]]), COLOURS[k], opacity=(.3, .4, .5, .55)[k], light=False, over=True)

    def _paint(self, on):
        self.paint = on
        self.draw()
