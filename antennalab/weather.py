"""Weather now from the nearest reporting station, through NOAA's Aviation Weather Center: worldwide, without a key, a work of
the US government. Only when asked: it sends the corners of a square round the site, rounded to a tenth of a degree."""
from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request

URL = "https://aviationweather.gov/api/data/metar"
CREDIT = "Station report from NOAA's Aviation Weather Center"
FOG = 1000.0                     # m: fog is weather in which one sees less than 1 km (the meteorological definition)
KNOT, MILE = .514444, 1609.344
# mm/h: the middle of the classes observers use (light up to 2.5, moderate to 7.6, heavy above; US National Weather Service)
RAIN = {"-": 1.2, "": 5.0, "+": 12.0}
OKTA = {"FEW": 20.0, "SCT": 45.0, "BKN": 75.0, "OVC": 100.0}


def fetch(lat, lon, opener=urllib.request.urlopen):
    """The nearest station's report: dict(values, time, notes), values with Site.weather keys plus wind (m/s) and wind_dir."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Latitude and longitude are out of range")
    for half in (.5, 2.0, 5.0):
        box = ",".join(f"{v:.1f}" for v in (max(lat - half, -90), max(lon - half, -180), min(lat + half, 90), min(lon + half, 180)))
        q = urllib.request.Request(URL + "?" + urllib.parse.urlencode(dict(bbox=box, format="json")), headers={"User-Agent": "weather-client/1.0"})
        with opener(q, timeout=30) as r:
            t = r.read().decode("utf-8")
        rows = [x for x in (json.loads(t) if t.strip() else []) if x.get("temp") is not None]
        if rows:
            break
    else:
        raise ValueError("No weather station has reported near here. Type the weather yourself")

    def far(x):
        return 111.2 * math.hypot(x["lat"] - lat, (x["lon"] - lon) * math.cos(math.radians(lat)))
    x = min(rows, key=far)
    v = values(x)
    n = [f"{CREDIT}: {x.get('name') or x.get('icaoId')}, {far(x):.0f} km away"]
    if "rain" in v and v["rain"]:
        n.append("Stations report rain as light, moderate or heavy: a middle value of that class is used")
    return dict(values=v, time=str(x.get("reportTime", ""))[:16].replace("T", " ") + " UTC", notes=n)


def values(x):
    out = dict(temp=float(x["temp"]))
    if x.get("dewp") is not None:                                              # Magnus formula
        a, b = [math.exp(17.625 * t / (243.04 + t)) for t in (float(x["dewp"]), float(x["temp"]))]
        out["humidity"] = min(100.0, 100 * a / b)
    if x.get("wspd") is not None:
        out["wind"] = float(x["wspd"]) * KNOT
    if str(x.get("wdir", "")).replace(".", "").isdigit():
        out["wind_dir"] = float(x["wdir"])
    wx = str(x.get("wxString") or "")
    m = re.search(r"(^|\s)([-+]?)(TS|SH|FZ)?(RA|DZ)", wx)
    out["rain"] = RAIN[m.group(2)] if m else 0.0
    see = str(x.get("visib", "")).rstrip("+")
    try:
        see = float(see) * MILE
    except ValueError:
        see = None
    out["fog"] = see if see is not None and see < FOG else 0.0
    sky = [OKTA[c["cover"]] for c in x.get("clouds") or [] if c.get("cover") in OKTA]
    if sky:
        out["cloud_cover"] = max(sky)
    return out


def apply(site, got):
    """Put fetched values into the site: wind speed and direction on the site, the rest in its weather."""
    v = dict(got["values"])
    if "wind" in v:
        site.wind = v.pop("wind")
    if "wind_dir" in v:
        site.wind_dir = v.pop("wind_dir")
    if not site.weather.get("cloud"):
        v.pop("cloud_cover", None)
    site.weather = {**site.weather, **v}
    return site
