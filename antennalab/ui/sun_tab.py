"""Band conditions: what the sun allows on each band, hour by hour, for waves returned by the sky."""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .. import bands, clock, sun
from . import theme
from .common import Tab
from .plots import XYPlot
from .widgets import Number, button, label

COLOUR = {0: "line", 1: "weak", 2: "s1", 3: "detected"}


class Hours(QWidget):
    """Bands down, hours of the day across; each square holds a word's letter as well as a colour."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(320)
        self.data, self.now, self.el, self.zone = {}, 0.0, [], "UTC"

    def set(self, data, el, now, zone="UTC"):
        self.data, self.el, self.now, self.zone = data, el, now, zone
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.data:
            return
        L, T, n = 70, 46, len(self.data)
        w, h = (self.width() - L - 12) / 24, min((self.height() - T - 34) / (n + 1), 44)
        p.setPen(theme.q("muted"))
        for i in range(24):
            p.drawText(QRectF(L + i * w, T - 20, w, 18), Qt.AlignmentFlag.AlignCenter, str(i))
        p.drawText(QRectF(L, 4, self.width() - L, 18), Qt.AlignmentFlag.AlignLeft, f"Hour of the day, {self.zone}")
        p.drawText(QRectF(4, T, L - 8, h), Qt.AlignmentFlag.AlignVCenter, "Sun")
        for i, e in enumerate(self.el):
            r = QRectF(L + i * w + 1, T + 1, w - 2, h - 3)
            p.fillRect(r, theme.q("s5" if e > 6 else "s2" if e > -6 else "grid", 200 if e > -6 else 90))
            p.setPen(theme.q("text"))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, f"{e:.0f}°" if w > 24 else "")
        for j, (b, s) in enumerate(self.data.items()):
            y = T + (j + 1) * h
            p.setPen(theme.q("text"))
            p.drawText(QRectF(4, y, L - 8, h), Qt.AlignmentFlag.AlignVCenter, b)
            for i, v in enumerate(s):
                r = QRectF(L + i * w + 1, y + 1, w - 2, h - 2)
                p.fillRect(r, theme.q(COLOUR[v], 255 if v else 120))
                p.setPen(theme.q("on_accent" if v else "muted"))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "–PFG"[v])
        x = L + self.now * w
        p.setPen(QPen(theme.q("pick"), 2))
        p.drawLine(int(x), T, int(x), int(T + (n + 1) * h))
        y, x = T + (n + 1) * h + 8, L
        for v, t in enumerate(sun.WORDS):
            p.fillRect(QRectF(x, y, 16, 16), theme.q(COLOUR[v], 255 if v else 120))
            p.setPen(theme.q("text"))
            p.drawText(QRectF(x + 22, y - 2, 120, 20), Qt.AlignmentFlag.AlignVCenter, f"{'–PFG'[v]}  {t}")
            x += 110


class SunTab(Tab):
    title = "Band conditions"

    def make_middle(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.hours, self.plot = Hours(), XYPlot(220)
        v.addWidget(self.hours, 2)
        v.addWidget(self.plot, 1)
        return w

    def __init__(self, app):
        super().__init__(app)
        self.info, self.list = label(""), label("")
        s = self.side
        s.head("Now")
        s.add(self.info)
        s.head("Each band now")
        s.add(self.list)
        s.head("Read this first")
        s.add(label("These are rules of thumb for waves returned by the sky over a long hop, not a forecast. Real conditions depend on the whole path, the season, your antenna and the noise around you. "
                    "VHF and higher bands mostly do not use the sky: see the Coverage Map.", "muted"))

    def refresh(self):
        p, q = self.panel, self.p.sun
        s = self.p.site
        here = s.where() or (40.0, -100.0)
        p.reset()
        p.head("Place and day")
        p.field("Latitude", Number(here[0], "°", 1, -89, 89, 3, 1, lambda v: self._place("lat", v, here)))
        p.field("Longitude", Number(here[1], "°", 1, -180, 180, 3, 1, lambda v: self._place("lon", v, here)))
        self.day = getattr(self, "day", 0)
        p.field("Days from today", Number(self.day, "", 1, -366, 366, 0, 1, lambda v: (setattr(self, "day", int(v)), self.work())))
        p.head("The sun")
        p.add(button("Fetch the sun's data now", self._fetch, "Solar flux, magnetic activity and flares from NOAA. Uses the internet; sends nothing about you", True))
        n = Number(q["flux"], "", 1, 60, 400, 0, 5, lambda v: self._set("flux", v))
        n.setToolTip("10.7 cm solar flux: about 65 to 70 for a quiet sun, over 200 for a very active one")
        p.field("Solar flux", n)
        n = Number(q["k"], "", 1, 0, 9, 1, 1, lambda v: self._set("k", v))
        n.setToolTip("Planetary K index: 0 to 3 is calm, 5 or more a magnetic storm")
        p.field("K index", n)
        n = Number(q["radio"], "", 1, 0, 5, 0, 1, lambda v: self._set("radio", int(v)))
        n.setToolTip("NOAA's radio blackout scale, R0 to R5, from flares")
        p.field("Flare blackout, R", n)
        self.live = label("", "muted")
        p.add(self.live)
        x = q.get("live")
        if x:
            self.live.setText(f"From {x['credit']}, {x['time'][:16].replace('T', ' ')} UTC. X-rays {x.get('xray_class', '?')}, storm G{x.get('storm', 0)}" + (f", K up to {x['k_ahead']:.0f} in the next day" if "k_ahead" in x else "")
                              + (". Could not read: " + ", ".join(x["failed"]) if x["failed"] else ""))
        self.work()

    def _place(self, k, v, here):
        s = self.p.site
        if s.map is not None:
            self.app.say("The map sets the place. Remove it, or fetch another, in Coverage Map", True)
            self.refresh()
            return
        s.lat, s.lon = (v, here[1]) if k == "lat" else (here[0], v)
        self.changed()
        self.work()

    def _set(self, k, v):
        self.p.sun[k] = v
        self.changed()
        self.work()

    def _fetch(self):
        def done(x):
            q = self.p.sun
            q.update(flux=x.get("flux", q["flux"]), k=x.get("k", q["k"]), radio=x.get("radio", q["radio"]), live=x)
            self.changed()
            self.refresh()
        self.run.start(lambda p, s: sun.fetch(), done, "Fetching the sun's data")

    def work(self):
        q = self.p.sun
        lat, lon = self.p.site.where() or (40.0, -100.0)
        key = self.app.settings.value("timezone", clock.OWN)
        zn = clock.name(key)
        now = dt.datetime.now(sun.UTC)
        day = now + dt.timedelta(days=self.day)
        here = clock.local(day, key)
        midnight = here.replace(hour=0, minute=0, second=0, microsecond=0)
        _, el, plan = sun.day_plan(lat, lon, day, q["flux"], q["k"], start=midnight.astimezone(sun.UTC))
        e, az = sun.position(lat, lon, day)
        up, down = sun.crossings(lat, lon, day)

        def when(t):
            return "none" if t is None else f"{clock.local(t, key):%H:%M} {zn}"
        t = [f"The sun stands {e:.0f}° {'above' if e >= 0 else 'below'} the horizon, bearing {az:.0f}°", f"Sunrise {when(up)}, sunset {when(down)}"]
        if sun.twilight(lat, lon, day):
            t.append("The grey line passes here now: 160 m to 40 m can reach far along it")
        t.append(f"Highest frequency the sky may return: about {sun.highest(q['flux'], e):.0f} MHz")
        self.info.setText("\n".join(t))
        span = {n: bands.span(lo * 1e6, hi * 1e6) for n, lo, hi in sun.HF}
        self.list.setText("\n".join(f"{n} ({span[n]}): {sun.WORDS[s]}, {why}" for n, s, why in sun.conditions(q["flux"], q["k"], e, q["radio"])))
        hour = here.hour + here.minute / 60
        self.hours.set(plan, el, hour, zn)
        self.plot.set([h + .5 for h in range(24)], [("Highest", [sun.highest(q["flux"], x) for x in el], "s1", False)], f"Hour, {zn}", "Highest frequency returned, MHz (rough)", 0)
        self.plot.mark = hour
