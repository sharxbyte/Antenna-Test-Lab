"""Coverage Map: where the signal reaches over real ground, the power and height a path needs, and the best place to stand."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit, QSlider

from .. import foxhunt, globe, grid, ground, landcover, links, nec, obstacles, qrz, results, sky, sun, terrain, weather
from ..const import EARTH_R_EFF, user_dir
from ..project import HOME_MAP, MAP_SUFFIX, load_map, save_map
from . import common, plots, theme
from .help import qrz_client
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
        self.pending, self.rings = None, None                # first click of a fence or line; sky-wave rings (near, far) in m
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
        self.links_text, self.fox_text, self.sky_text = label(""), label(""), label("")
        for x in (self.links_text, self.fox_text, self.sky_text):
            x.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        s.head("Links between stations")
        s.add(self.links_text)
        s.head("Fox hunt")
        s.add(self.fox_text)
        s.head("Sky waves")
        s.add(self.sky_text)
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
        loc = QLineEdit(grid.locator(*here) if here[0] is not None else "")
        loc.setMaxLength(8)
        loc.setPlaceholderText("such as DM79lr")
        loc.setToolTip("Maidenhead grid locator of the centre. Type one to move there (the middle of its square)")
        loc.editingFinished.connect(lambda: self._locator(loc.text()))
        p.field("Grid locator", loc)
        w = Number(self._half() * 2, "mi" if self.app.unit == "ft" else "km", 1 / 1609.344 if self.app.unit == "ft" else .001, .5, 700, 1, 5)
        w.setToolTip("Width of the square of land to fetch")
        p.field("Width", w)
        p.add(row(button("Fetch the land", lambda: self._fetch(lat.value(), lon.value(), w.value() / w.k), "Heights from the Copernicus satellite map. Uses the internet; only the names of whole-degree squares are sent"),
                  button("Open a file", self._file, "GeoTIFF, HGT, ASC or a grey picture"), stretch=True))
        if s.map is not None:
            p.add(row(button("Fetch trees and buildings", self._cover, "Land cover from ESA WorldCover: woods and towns stand in the way of the signal. Uses the internet"), button("Remove the map", self._clear), stretch=True))
            home = user_dir() / HOME_MAP
            p.add(row(button("Save the map", self._save_map, f"The map, its place and the structures on it, as a {MAP_SUFFIX} file to open in any project"),
                      button("Keep for new projects", self._keep_map, "New projects start on this map. The map is also kept in every saved project and in the last session"),
                      *([button("Stop keeping it", self._forget_map, "New projects start without a map")] if home.exists() else []), stretch=True))
            if home.exists():
                p.add(label("A map is kept for new projects", "muted"))
        elif s.kind == "land":
            p.add(label("Flat land is used until a map is fetched", "muted"))
        p.field("Open ground", Choice([(g.replace(" (ITU)", ""), g) for g in links.known_grounds()], s.ground, lambda v: self._site("ground", v)))
        wt = s.weather
        p.field("Rain", Number(wt.get("rain", 0.0), "mm/h", 1, 0, 300, 1, 5, lambda v: (wt.update(rain=v), self._edited())))
        if s.where():
            p.add(button("Fetch the weather now", self._weather, "Rain, air and wind at this place, from Open-Meteo. Sends the place to about 10 m"))
        p.head("Your station")
        call = self.app.settings.value("callsign", "") or ""
        at = s.latlon(st["x"], st["y"]) if s.where() else None
        p.add(label((f"{call}, " if call else "No callsign set (Help → Station settings), ") + (f"grid {grid.locator(*at)}" if at else "place not set"), "muted"))
        if call:
            p.add(button(f"Look up {call} at QRZ.com", lambda: self._lookup(call, self._own_found), "Name, place and grid that QRZ holds for your callsign. Needs the QRZ login in Help → Station settings"))
        own = getattr(self, "own_qrz", None)
        if own:
            p.add(label("QRZ.com: " + qrz.who(own), "muted"))
            if "lat" in own and "lon" in own:
                p.add(button("Put the station at that place", lambda: self._go_to(own["lat"], own["lon"]), "Moves the station there, or the map's centre if no map is fetched"))
        d = self.p.designs[st["design"]]
        p.field("Antenna", Choice([(x.name, i) for i, x in enumerate(self.p.designs)], st["design"], lambda v: self._st("design", v, True)))
        p.add(label(f"{d.freq / 1e6:.6g} MHz. Change it in Antenna design", "muted"))
        pf = st.get("pattern_file")
        p.add(row(button("Use a saved pattern", self._use_pattern, "An .antresult from the Antenna Lab, or a measured pattern as CSV: elevation, azimuth, gain in dBi"),
                  *([button("Use the solved one", lambda: (st.pop("pattern_file", None), self._edited(True)))] if pf else []), stretch=True))
        if pf:
            p.add(label(f"Pattern from {pf}", "warn"))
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
        tools = [("Check the path to a point", "point"), ("Place the station", "place"), ("Add a place that must be reached", "spot"),
                 ("Place another station", "other"), ("Add a fox-hunt bearing taken here", "bear")]
        tools += [(f"Draw: {v[0]}" + (" (click both ends)" if v[1] == "line" else ""), "draw:" + k) for k, v in obstacles.KINDS.items() if v[1] in ("line", "spot")]
        p.add(Choice(tools, self.tool, self._tool))
        if st["spots"]:
            p.add(label(f"{len(st['spots'])} place(s) must be reached", "muted"), button("Forget them", lambda: (st["spots"].clear(), self._edited(True))))
        if self.cover is not None:
            p.add(button("Save the coverage", self._save_cover, "Coverage and the links, as an .antresult file"))
        p.add(button("Find the best place", self._best, "Try the station at 49 places round here: for the places that must be reached, or else for the most ground covered"))
        for i, (score, x, y, g) in enumerate(self.places[:4]):
            p.add(button(f"{i + 1}. " + (f"{score:.1f} dB to spare at the worst place" if st["spots"] else f"{score:,.0f} km² covered") + f", ground {self.length(g)}", lambda x=x, y=y: self._move(x, y), "Move the station here"))
        self._more_panels(p, st, s)
        p.head("Picture")
        p.add(check("Show the coverage", self.paint, self._paint))
        self.world = getattr(self, "world", False)
        p.add(check("World view, low resolution", self.world, self._world, "The whole Earth with coastlines: the station, other stations, sky-wave rings "
                    "and fox-hunt bearings as great circles. Clicks on the map work in the normal view only"))
        self.bent = getattr(self, "bent", False)
        p.add(check("Show where diffraction decides", self.bent, lambda v: (setattr(self, "bent", v), self.draw()),
                    "Places reached only by bending over hills or the Earth's curve, shaded by the dB that bending costs (6 dB or more)"))
        q = QSlider(Qt.Orientation.Horizontal)
        q.setRange(10, 100)
        q.setValue(int(self.tall * 10))
        q.setToolTip("Draws hills taller than they are. The calculation does not change")
        q.valueChanged.connect(lambda v: (setattr(self, "tall", v / 10), self.view.set_heights(v / 10)))
        p.field("Hills drawn taller", q)
        self.credit.setText(s.map.credit if s.map is not None else "")
        self.draw()

    # ------------------------------------------------------------ more stations, structures, fox hunt, sky waves
    def _tool(self, v):
        self.tool, self.pending = v, None

    def _more_panels(self, p, st, s):
        p.head("Other stations")
        for i, o in enumerate(st["others"]):
            p.add(label(f"{o['name']}: {self.length(o['x'])} east, {self.length(o['y'])} north", "muted"))
            c = QLineEdit(o.get("call", ""))
            c.setMaxLength(16)
            c.setPlaceholderText("Callsign, if it has one")
            c.editingFinished.connect(lambda c=c, o=o: self._other(o, "call", c.text().strip().upper()))
            p.field("Callsign", row(c, button("Look up", lambda c=c, o=o: self._lookup(c.text(), lambda r, o=o: self._other_found(o, r)),
                                                  "Puts the station at the place QRZ.com holds for this callsign, if it lies on the map")))
            if o.get("qrz"):
                p.add(label("QRZ.com: " + qrz.who(o["qrz"]), "muted"))
            p.field("Antenna", Choice([(x.name, k) for k, x in enumerate(self.p.designs)], o["design"], lambda v, o=o: self._other(o, "design", v)))
            p.field("Height, power", row(self.metres(o["height"], lambda v, o=o: self._other(o, "height", max(v, .1)), .1, 3000),
                                          Number(o["power"], "W", 1, 1e-6, 5e6, 4, 5, lambda v, o=o: self._other(o, "power", v))))
            p.field("Turned", row(Number(o["turn"], "°", 1, -360, 360, 1, 5, lambda v, o=o: self._other(o, "turn", v)), button("Remove", lambda i=i: self._drop(st["others"], i))))
        if st["others"]:
            p.add(button("Work out the links both ways", self._links, "Every pair of stations, each way, with heights, ground and the antennas' patterns", True))
        else:
            p.add(label("Choose \"Place another station\" below and click on the map", "muted"))
        p.head("Structures")
        n = len(s.things)
        p.add(label(f"{n} on the map. They stand in the way of the coverage and the paths" if n else "None yet: draw them with the tools below, or look them up", "muted"))
        if n:
            for i, t in enumerate(s.things[-4:]):
                j = n - min(n, 4) + i
                p.add(row(label(f"{t['name']}, {self.length(t['height'])} high" + (" (OpenStreetMap)" if t.get("source") == "osm" else ""), None, False),
                          button("×", lambda j=j: self._drop(s.things, j), "Remove it"), stretch=True))
            p.add(button("Remove all structures", lambda: (s.things.clear(), self._edited(True))))
        if s.where():
            p.add(button("Look up structures (OpenStreetMap)", self._osm, "Power lines, towers, fences, walls and buildings near the station. "
                         "Sends the corners of a square round it to the Overpass service. Data (c) OpenStreetMap contributors, ODbL"))
        p.head("Fox hunt")
        self._fox()
        for i, b in enumerate(st["bearings"]):
            p.field(f"Bearing {i + 1}", row(Number(b[2], "°", 1, 0, 360, 1, 1, lambda v, b=b: self._bear(b, v)), button("×", lambda i=i: self._drop(st["bearings"], i))))
        if not st["bearings"]:
            p.add(label("Choose \"Add a fox-hunt bearing\" and click where each bearing was taken, then type the bearing, degrees from north", "muted"))
        if self.p.designs[st["design"]].freq < 30e6:
            p.head("Sky waves")
            p.add(button("Show the skip zone and NVIS", self._sky, "Rings where waves come back from the sky now, from the sun's numbers in Band conditions"))

    def _other(self, o, k, v):
        o[k] = v
        self._edited()

    # ------------------------------------------------------------ QRZ.com lookups
    def _lookup(self, call, done):
        call = call.strip().upper()
        if not call:
            self.app.say("Type a callsign first", True)
            return
        try:
            c = qrz_client(self.app.settings)
        except qrz.QrzError as e:
            self.app.say(str(e), True)
            return

        def got(r):
            if c.note():
                self.app.say("QRZ.com: " + c.note())
            done(r)
        self.run.start(lambda p, s: c.lookup(call), got, f"Looking up {call} at QRZ.com")

    def _own_found(self, r):
        self.own_qrz = r
        self.refresh()

    def _go_to(self, lat, lon):
        """Put the station at a latitude and longitude: on the fetched map if it lies there, else move the map's centre."""
        s, st = self.p.site, self.p.station
        if s.map is None:
            s.lat, s.lon = lat, lon
            st["x"] = st["y"] = 0.0
            self._edited(True)
            return
        x, y = (float(v) for v in s.xy(lat, lon))
        if not self._on_map(x, y):
            self.app.say("That place is off the fetched map. Remove the map, or fetch one there", True)
            return
        st["x"], st["y"] = round(x, 1), round(y, 1)
        self._edited(True)

    def _on_map(self, x, y):
        m = self.p.site.map
        if m is None:
            h = self._half()
            return abs(x) <= h and abs(y) <= h
        w, h = m.size()
        return m.x0 <= x <= m.x0 + w and m.y0 <= y <= m.y0 + h

    def _other_found(self, o, r):
        """Keep what places the station (call, grid, lat, lon, where QRZ got the place) and move it there if it is on the map."""
        o["qrz"] = {k: r[k] for k in ("call", "grid", "lat", "lon", "geoloc", "country", "state") if k in r}
        o["call"] = r.get("call", o.get("call", "")).upper()
        o["name"] = o["call"] or o["name"]
        s = self.p.site
        if "lat" in r and "lon" in r and s.where():
            x, y = (float(v) for v in s.xy(r["lat"], r["lon"]))
            if self._on_map(x, y):
                o["x"], o["y"] = round(x, 1), round(y, 1)
            else:
                self.app.say(f"{o['call']} is {np.hypot(x, y) / 1000:,.0f} km away, off this map: the station stays where it was", True)
        elif "lat" not in r:
            self.app.say("QRZ.com sent no place for that callsign (a QRZ XML subscription gives the full record)", True)
        self._edited(True)

    def _drop(self, rows, i):
        del rows[i]
        self._edited(True)

    def _bear(self, b, v):
        b[2] = float(v)
        self._fox()
        self.changed()
        self.draw()

    def _fox(self):
        b = self.p.station["bearings"]
        c = foxhunt.crossing(b)
        if len(b) < 2:
            self.fox_text.setText("Two bearings or more find where they cross" if b else "")
        elif c is None:
            self.fox_text.setText("The bearings are parallel: take one from another place")
        else:
            here = self.p.site.latlon(c["x"], c["y"]) if self.p.site.where() else None
            self.fox_text.setText(f"Best crossing: {self.length(c['x'])} east, {self.length(c['y'])} north" + (f", grid {grid.locator(*here)}" if here else "")
                                  + f". The lines miss it by {self.length(c['spread'])} on average." + (f" {c['why']}" if c["why"] else ""))
        self.crossing = c

    def _links(self):
        st, s, rx = self.p.station, deepcopy(self.p.site), replace(self.p.receiver)
        makes = [self.transmitter()] + [self.transmitter(o) for o in st["others"]]

        def done(out):
            t = []
            names = [self.p.designs[st["design"]].name] + [o["name"] for o in st["others"]]
            for q in out:
                head = f"{names[q['a']]} and {names[q['b']]}, {self.far(q['distance'])} apart"
                if q["why"]:
                    t.append(f"{head}: {q['why']}")
                    continue
                for w in q["ways"]:
                    head += f"\n  {w['sender']} → {w['hearer']}: {w['dbm']:.0f} dBm, {abs(w['margin']):.1f} dB {'to spare' if w['margin'] >= 0 else 'too weak'}"
                t.append(head)
            self.links_text.setText("\n".join(t))
        self.run.start(lambda p, stop: links.between(s, [m() for m in makes], rx), done, "Working out the links")

    def _osm(self):
        s, st = self.p.site, self.p.station
        half = min(self._half(), 1500.0)

        def done(got):
            s.things[:] = [t for t in s.things if t.get("source") != "osm"] + got
            self._edited(True)
            self.app.say(f"{len(got)} structures from OpenStreetMap, {self.far(half * 2)} square. {obstacles.CREDIT}")
        site = deepcopy(s)
        self.run.start(lambda p, stop: obstacles.fetch(site, st["x"], st["y"], half), done, "Looking up structures")

    def _sky(self):
        st, s = self.p.station, self.p.site
        here = s.latlon(st["x"], st["y"]) if s.where() else None
        if here is None:
            self.app.say("Give the map a latitude and longitude first", True)
            return
        d, q = self.p.designs[st["design"]], self.p.sun
        import datetime as dt
        z = sky.zones(d.freq, *here, dt.datetime.now(sun.UTC), q["flux"], q["k"])
        if not z["open"]:
            self.rings = None
            self.sky_text.setText(f"{d.freq / 1e6:.6g} MHz: the sky does not return it here now ({z['why']}). Ground wave only")
        else:
            r = nec.of(d)
            up = float(r.gain[r.theta <= 30].max()) if r.ground != "free" else float(r.gain[(r.theta <= 30) | (r.theta >= 150)].max())
            self.rings = (z["near"] * 1000, z["far"] * 1000)
            nvis = z["near"] < 1e-6
            self.sky_text.setText(
                (f"NVIS works now: waves sent nearly straight up return all round, out to about {z['far']:.0f} km in one hop. "
                 if nvis else f"Skip zone: sky waves come down from {z['near']:.0f} km out to about {z['far']:.0f} km in one hop. Between the ground wave's end and {z['near']:.0f} km, nothing is heard. ")
                + f"Highest frequency returned straight up about {z['top'] / sky.LONG:.1f} MHz. Your antenna sends {up:.1f} dBi within 30° of straight up"
                + (", good for NVIS." if up > 3 else ": low for NVIS; a low horizontal wire, 0.1 to 0.25 wave up, does better.")
                + " Rule of thumb for one layer at 300 km, not a forecast. Diffraction round hills is in the coverage; the sky wave is not.")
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

    def _use_pattern(self):
        f, _ = QFileDialog.getOpenFileName(self, "Use a saved pattern", documents(), f"Antenna results (*{results.SUFFIX});;Measured pattern (*.csv)")
        if not f:
            return
        try:
            q = results.load(f)
        except ValueError as e:
            self.app.say(str(e), True)
            return
        if q.get("pattern") is None or q["pattern"].gain is None:
            self.app.say("That file holds no pattern", True)
            return
        self.p.station["pattern_file"] = f
        self._edited(True)

    def _save_cover(self):
        if self.cover is None:
            return
        n = self.p.designs[self.p.station["design"]].name
        f, _ = QFileDialog.getSaveFileName(self, "Save the coverage", documents(n + " coverage" + results.SUFFIX), f"Antenna results (*{results.SUFFIX})")
        if f:
            results.save(f, name=n, coverage={k: v for k, v in self.cover.items() if k != "at"} | {"at": list(self.cover["at"])}, links=self.links_text.text() or None)
            self.app.say(f"Saved {f}")

    def _locator(self, text):
        t = text.strip()
        here = self.p.site.where()
        if not t or here and grid.locator(*here, pairs=len(t) // 2).upper() == t.upper():
            return
        if self.p.site.map is not None:
            self.app.say("The fetched map sets the place. Remove the map to move by locator", True)
            self.refresh()
            return
        try:
            lat, lon = grid.centre(t)
        except ValueError as e:
            self.app.say(str(e), True)
            return
        self.p.site.lat, self.p.site.lon = lat, lon
        self._edited(True)

    def _st(self, k, v, rebuild=False):
        self.p.station[k] = v
        if k == "design":                                  # the station's antenna is the one every tab shows
            self.p.current, self.fit = v, True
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
        f, _ = QFileDialog.getOpenFileName(self, "Open a height map", documents(), f"Height maps (*{MAP_SUFFIX} *.tif *.tiff *.hgt *.asc *.png *.jpg *.bmp)")
        if not f:
            return
        if f.lower().endswith(MAP_SUFFIX):
            try:
                load_map(self.p.site, f)
            except (ValueError, OSError) as e:
                self.app.say(str(e), True)
                return
            self.cover, self.fit, self.places, self.path = None, True, [], None
            self._edited(True)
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

    def _save_map(self):
        f, _ = QFileDialog.getSaveFileName(self, "Save the map", documents((self.p.site.map.name or "Map") + MAP_SUFFIX), f"Antenna Test Lab maps (*{MAP_SUFFIX})")
        if f:
            self.app.guard(lambda: save_map(self.p.site, f if f.endswith(MAP_SUFFIX) else f + MAP_SUFFIX), f"Saved {f}. Open a file opens it again")

    def _keep_map(self):
        self.app.guard(lambda: save_map(self.p.site, user_dir() / HOME_MAP), "New projects will start on this map")
        self.refresh()

    def _forget_map(self):
        try:
            (user_dir() / HOME_MAP).unlink()
        except OSError as e:
            self.app.say(f"The kept map could not be removed: {e}", True)
            return
        self.app.say("New projects start without a map")
        self.refresh()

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
    def transmitter(self, other=None):
        """A function that makes the station (or another one) ready in the background, from copies."""
        st = dict(other or self.p.station)
        d = deepcopy(self.p.designs[st["design"]])

        def make():
            d.power = 1.0
            if st.get("pattern_file"):
                r = results.load(st["pattern_file"])["pattern"]
                return links.Transmitter(st["x"], st["y"], st["height"], r.freq or d.freq, st["power"] * 10 ** (-st["loss"] / 10), r, 0.0, st["turn"], links.polarisation(r), st.get("name", d.name), st["loss"])
            if d.ground != "free" and d.kind in ("vertical", "phased"):        # it needs the ground to work: keep it, but only above the horizon
                d.ground, d.height = "perfect", "0"
                r = nec.of(d)
                r.gain, r.gain_v, r.gain_h = [np.concatenate([g, g[-2::-1]]) for g in (r.gain - 3.01, r.gain_v - 3.01, r.gain_h - 3.01)]
                r.theta = np.arange(len(r.gain)) * (r.theta[1] - r.theta[0])
            else:
                d.ground = "free"
                r = nec.of(d)
            return links.Transmitter(st["x"], st["y"], st["height"], d.freq, st["power"] * 10 ** (-st["loss"] / 10), r, 0.0, st["turn"], links.polarisation(r), st.get("name", d.name), st["loss"])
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
        if getattr(self, "world", False):
            self.app.say("Switch the world view off to click on the map", True)
            return
        q = self._ground_at(pos)
        if q is None:
            return
        st = self.p.station
        if self.tool == "other":
            d = st["design"]
            st["others"].append(dict(name=f"Station {len(st['others']) + 2}", x=float(round(q[0], 1)), y=float(round(q[1], 1)), height=st["height"], design=d, power=st["power"], loss=st["loss"], turn=0.0))
            self._edited(True)
        elif self.tool == "bear":
            c = getattr(self, "crossing", None)
            st["bearings"].append([float(round(q[0], 1)), float(round(q[1], 1)), foxhunt.bearing_to(q, (c["x"], c["y"])) if c else 0.0])
            self._fox()
            self._edited(True)
        elif self.tool.startswith("draw:"):
            k = self.tool[5:]
            if obstacles.KINDS[k][1] == "spot":
                self.p.site.things.append(obstacles.make(k, [q]))
                self._edited(True)
            elif self.pending is None:
                self.pending = [float(x) for x in q]
                self.app.say("Now click the other end")
            else:
                self.p.site.things.append(obstacles.make(k, [self.pending, [float(x) for x in q]]))
                self.pending = None
                self._edited(True)
        elif self.tool == "place":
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
        if getattr(self, "world", False):
            self._draw_globe(v, s, st)
            return
        v.remove("globe")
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
        v.remove("cover", "mast", "spot", "slabel", "link", "ant", "thing", "other", "bear", "fox", "ring")
        v.remove("bent")
        if self.cover is not None and self.paint:
            self._draw_cover(v, s)
        if self.cover is not None and self.bent and "diffraction" in self.cover:
            self._draw_bent(v, s)
        z = float(s.surface(st["x"], st["y"]))
        size = half * .05
        v.lines("mast", np.array([[st["x"], st["y"], z], [st["x"], st["y"], z + max(st["height"], size)]]), [[0, 1]], "pick", 4, front=True)
        v.label("mast_name", (st["x"], st["y"], z + max(st["height"], size)), self.p.designs[st["design"]].name)
        for j, q in enumerate(st["spots"]):
            v.points(f"spot{j}", np.array([[*q, float(s.surface(*q)) + 2]]), "s5", 11)
            v.label(f"slabel{j}", (*q, float(s.surface(*q))), f"Reach {j + 1}")
        self._draw_more(v, s, st, half, z)
        if self.path is not None:
            q = self.path
            v.lines("link", np.array([[st["x"], st["y"], z + st["height"]], [*q, float(s.surface(*q)) + self.p.receiver.height]]), [[0, 1]], "s2", 3, front=True)
        v.corner_text("bl", "Left click: what the list on the left says. Right drag: turn. Middle drag: move. Wheel: zoom")
        if self.fit:
            v.look((*c, (lo + hi) / 2), half * 3, -90, 50)
            self.fit = False
        v.redraw()

    def _draw_more(self, v, s, st, half, z):
        for i, t in enumerate(s.things):
            P = np.array(t["points"], float)
            g = s.surface(P[:, 0], P[:, 1])
            if len(P) == 1:
                v.lines(f"thing{i}", np.array([[*P[0], g[0]], [*P[0], g[0] + t["height"]]]), [[0, 1]], "s4", max(3, int(t.get("width", 1) > 5) * 8), front=True)
                v.label(f"thing_n{i}", (*P[0], g[0] + t["height"]), t["name"])
            else:
                V = np.r_[np.c_[P, g], np.c_[P, g + t["height"]]]
                m = len(P)
                S = [[k, k + 1] for k in range(m - 1)] + [[m + k, m + k + 1] for k in range(m - 1)] + [[k, m + k] for k in range(m)]
                v.lines(f"thing{i}", V, S, "s4" if t["kind"] not in obstacles.LIVE else "error", 2, front=True)
        for i, o in enumerate(st["others"]):
            g = float(s.surface(o["x"], o["y"]))
            v.lines(f"other{i}", np.array([[o["x"], o["y"], g], [o["x"], o["y"], g + max(o["height"], half * .05)]]), [[0, 1]], "s3", 4, front=True)
            v.label(f"other_n{i}", (o["x"], o["y"], g + max(o["height"], half * .05)), o["name"])
        L = half * 2.5
        for i, (x, y, b) in enumerate(st["bearings"]):
            u = foxhunt.way(b)
            g = float(s.surface(x, y)) + 3
            v.lines(f"bear{i}", np.array([[x, y, g], [x + u[0] * L, y + u[1] * L, g]]), [[0, 1]], "s5", 2, front=True)
            v.points(f"bear_o{i}", np.array([[x, y, g]]), "s5", 9)
        c = getattr(self, "crossing", None)
        if c and len(st["bearings"]) >= 2:
            v.points("fox", np.array([[c["x"], c["y"], float(s.surface(c["x"], c["y"])) + 5]]), "pick", 16)
            v.label("fox_n", (c["x"], c["y"], float(s.surface(c["x"], c["y"])) + 5), "Fox?")
        if self.rings:
            a = np.radians(np.arange(0, 361, 3))
            for k, r in enumerate(self.rings):
                if r > 0:
                    P = np.c_[st["x"] + r * np.cos(a), st["y"] + r * np.sin(a), np.full(len(a), z + 5)]
                    v.lines(f"ring{k}", P, [[j, j + 1] for j in range(len(a) - 1)], "s1" if k else "s2", 2, front=True)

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

    def _world(self, on):
        self.world, self.fit = on, True
        self.view.remove("land", "cover", "mast", "spot", "slabel", "link", "ant", "thing", "other", "bear", "fox", "ring", "bent", "grid")
        self.draw()

    def _draw_globe(self, v, s, st):
        v.remove("land", "cover", "mast", "spot", "slabel", "link", "ant", "thing", "other", "bear", "fox", "ring", "bent", "globe")
        V, F = globe.sphere(36)
        v.mesh("globe_sea", V * .998, F, "sea", opacity=1.0)
        for k, c in enumerate(globe.coast()):
            P = globe.xyz(c[:, 0], c[:, 1])
            v.lines(f"globe_c{k}", P, np.c_[np.arange(len(P) - 1), np.arange(1, len(P))], "land", 1.5)
        for lat in range(-60, 61, 30):
            a, b = np.full(73, lat), np.linspace(-180, 180, 73)
            P = globe.xyz(a, b, globe.R * 1.001)
            v.lines(f"globe_g{lat}", P, np.c_[np.arange(72), np.arange(1, 73)], "grid", 1, .5)
        here = s.where()
        if here is None:
            v.corner_text("bl", "Give the map a latitude and longitude to place the station on the globe")
            v.redraw()
            return
        at = s.latlon(st["x"], st["y"])
        v.points("globe_st", globe.xyz(*at, globe.R * 1.003)[None], "pick", 12)
        v.label("globe_stn", globe.xyz(*at, globe.R * 1.01), self.p.designs[st["design"]].name)
        for i, o in enumerate(st["others"]):
            q = s.latlon(o["x"], o["y"])
            v.points(f"globe_o{i}", globe.xyz(*q, globe.R * 1.003)[None], "s3", 9)
        if self.rings:
            for k, r in enumerate(self.rings):
                if r > 0:
                    a, b = globe.ring(*at, r / 1000)
                    P = globe.xyz(a, b, globe.R * 1.002)
                    v.lines(f"globe_r{k}", P, np.c_[np.arange(len(P) - 1), np.arange(1, len(P))], "s1" if k else "s2", 2.5, front=True)
        for i, (x, y, br) in enumerate(st["bearings"]):
            q = s.latlon(x, y)
            a, b = globe.along(*q, br, np.linspace(0, 5000, 100))
            P = globe.xyz(a, b, globe.R * 1.002)
            v.lines(f"globe_b{i}", P, np.c_[np.arange(99), np.arange(1, 100)], "s5", 2, front=True)
        v.corner_text("bl", "World view, low resolution: coastlines 1:110 million (Natural Earth). Fox-hunt lines are great circles here")
        if self.fit:
            v.look((0, 0, 0), globe.R * 3.2, at[1], float(np.clip(at[0], -80, 80)))
            self.fit = False
        v.redraw()

    def _draw_bent(self, v, s):
        c = self.cover
        az, d, m = np.r_[c["az"], c["az"][0]], c["d"], np.concatenate([c["diffraction"], c["diffraction"][:1]])
        x, y = c["at"][0] + np.cos(az)[:, None] * d, c["at"][1] + np.sin(az)[:, None] * d
        z = s.surface(x, y) + max(3.0, c["reach"] * .003)
        a, b = m.shape
        V = np.c_[x.ravel(), y.ravel(), z.ravel()]
        i = (np.arange(a - 1)[:, None] * b + np.arange(b - 1)).ravel()
        Q = np.stack([i, i + b, i + b + 1, i + 1], 1)
        g = m.ravel()[Q].mean(1)
        q = Q[g >= 6]
        if len(q):
            F = np.concatenate([q[:, :3], q[:, [0, 2, 3]]])
            t = np.clip(np.r_[g[g >= 6], g[g >= 6]] / 40, 0, 1)
            v.mesh("bent", V, F, rgb=plots._mix(["#c9b6ff", "#5b2a9e"], t), opacity=.55, light=False, over=True)

    def _paint(self, on):
        self.paint = on
        self.draw()
