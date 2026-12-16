"""Local weather by coordinates from Open-Meteo (data/weather/sources.csv). Only when asked: it sends the site's latitude
and longitude to an outside service. Free for non-commercial use; the data are CC BY 4.0."""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request

FORECAST = "https://api.open-meteo.com/v1/forecast"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FIELDS = ["temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "cloud_cover", "visibility", "precipitation"]
CREDIT = "Weather data by Open-Meteo.com (CC BY 4.0)"
FOG = 1000.0                     # m: fog is weather in which one sees less than 1 km (the meteorological definition)


def _get(url, params, opener):
    with opener(url + "?" + urllib.parse.urlencode(params), timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch(lat, lon, when="now", hours_ahead=0, date=None, hour=12, opener=urllib.request.urlopen):
    """Weather at one place and moment: when is "now", "forecast" (hours_ahead from now) or "past" (date, hour in UTC).
    Returns dict(values, time, notes), values with Site.weather keys plus wind (m/s at 10 m) and wind_dir (degrees from)."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Latitude and longitude are out of range")
    base = dict(latitude=f"{lat:.4f}", longitude=f"{lon:.4f}", wind_speed_unit="ms", timezone="GMT")
    if when == "now":
        d = _get(FORECAST, dict(base, current=",".join(FIELDS)), opener)
        row, t = d["current"], d["current"]["time"]
    else:
        if when == "forecast":
            at = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=hours_ahead)).replace(minute=0, second=0, microsecond=0)
            if hours_ahead > 16 * 24 - 1:
                raise ValueError("Forecasts reach 16 days ahead at most")
            q = dict(base, hourly=",".join(FIELDS), start_date=at.date().isoformat(), end_date=at.date().isoformat())
            d = _get(FORECAST, q, opener)
        elif when == "past":
            day = date if isinstance(date, dt.date) else dt.date.fromisoformat(str(date))
            if day < dt.date(1940, 1, 1):
                raise ValueError("Past weather starts in 1940")
            at = dt.datetime(day.year, day.month, day.day, int(hour), tzinfo=dt.timezone.utc)
            q = dict(base, hourly=",".join(f for f in FIELDS if f != "visibility"), start_date=day.isoformat(), end_date=day.isoformat())
            d = _get(ARCHIVE, q, opener)
        else:
            raise ValueError(f"Unknown time choice {when}")
        h = d["hourly"]
        key = at.strftime("%Y-%m-%dT%H:00")
        if key not in h["time"]:
            raise ValueError(f"No weather was returned for {key} UTC")
        i = h["time"].index(key)
        row, t = {k: v[i] for k, v in h.items()}, key
    return dict(values=_values(row), time=t + " UTC", notes=_notes(row))


def _values(row):
    out = {}
    pick = dict(temperature_2m="temp", relative_humidity_2m="humidity", precipitation="rain", wind_speed_10m="wind",
                wind_direction_10m="wind_dir")
    for k, n in pick.items():
        if row.get(k) is not None:
            out[n] = float(row[k])
    if row.get("visibility") is not None:
        out["fog"] = float(row["visibility"]) if row["visibility"] < FOG else 0.0
    if row.get("cloud_cover") is not None:
        out["cloud_cover"] = float(row["cloud_cover"])
    return out


def _notes(row):
    n = [CREDIT, "Rain is the amount in the hour before, taken as the rate per hour"]
    if row.get("visibility") is None:
        n.append("No visibility was given (past weather has none), so the fog setting was kept")
    if row.get("cloud_cover"):
        n.append("Only the share of sky covered is known: the kind of cloud, its base and its water stay as you set them")
    return n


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
