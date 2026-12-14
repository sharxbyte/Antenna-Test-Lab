"""Fetching local weather (ROADMAP §14 step 6). The outside service is replaced by a stand-in."""
import io
import json
import urllib.parse

import pytest

from rcsrange import weather
from rcsrange.terrain import Site


class Stub:
    def __init__(self, body):
        self.body, self.urls = body, []

    def __call__(self, url, timeout=None):
        self.urls.append(url)
        return io.BytesIO(json.dumps(self.body).encode())


def test_now_fills_the_site():
    stub = Stub(dict(current=dict(time="2026-12-14T00:00", temperature_2m=4.5, relative_humidity_2m=91, wind_speed_10m=7.2,
                                  wind_direction_10m=225, cloud_cover=80, visibility=600, precipitation=0.4)))
    got = weather.fetch(51.5, -0.12, opener=stub)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(stub.urls[0]).query)
    assert stub.urls[0].startswith(weather.FORECAST) and q["wind_speed_unit"] == ["ms"] and q["latitude"] == ["51.5000"]
    assert set(q) == {"latitude", "longitude", "wind_speed_unit", "timezone", "current"}       # nothing else is sent
    s = weather.apply(Site(), got)
    assert (s.wind, s.wind_dir) == (7.2, 225.0)
    assert s.weather["temp"] == 4.5 and s.weather["fog"] == 600.0 and s.weather["rain"] == .4
    assert "cloud_cover" not in s.weather or s.weather.get("cloud")                              # no cloud kind chosen: left alone
    assert any("Open-Meteo" in n for n in got["notes"])


def test_past_uses_the_archive_and_keeps_fog():
    stub = Stub(dict(hourly=dict(time=[f"2020-06-01T{h:02d}:00" for h in range(24)], temperature_2m=list(range(24)),
                                 relative_humidity_2m=[50] * 24, wind_speed_10m=[3.0] * 24, wind_direction_10m=[90] * 24,
                                 cloud_cover=[0] * 24, precipitation=[0.0] * 24)))
    got = weather.fetch(40, 10, "past", date="2020-06-01", hour=15, opener=stub)
    assert stub.urls[0].startswith(weather.ARCHIVE) and "visibility" not in stub.urls[0]
    assert got["values"]["temp"] == 15 and "fog" not in got["values"]
    with pytest.raises(ValueError):
        weather.fetch(40, 10, "past", date="1900-01-01", opener=stub)
