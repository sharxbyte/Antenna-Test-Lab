"""Times in the user's own time zone. The zone is kept with the program's settings, not in a project."""
from __future__ import annotations

import datetime as dt
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

OWN = "This computer's"
COMMON = [("US Eastern", "America/New_York"), ("US Central", "America/Chicago"), ("US Mountain", "America/Denver"), ("US Arizona", "America/Phoenix"), ("US Pacific", "America/Los_Angeles"),
          ("US Alaska", "America/Anchorage"), ("US Hawaii", "Pacific/Honolulu"), ("UTC", "UTC"), ("UK", "Europe/London"), ("Central Europe", "Europe/Berlin"), ("Japan", "Asia/Tokyo"),
          ("Eastern Australia", "Australia/Sydney")]


@lru_cache(maxsize=1)
def choices():
    """[(words, key)]: this computer's zone, the common ones, then every other by name."""
    known = {k for _, k in COMMON}
    return [(OWN, OWN)] + COMMON + [(k.replace("_", " "), k) for k in sorted(available_timezones()) if k not in known and "/" in k and not k.startswith(("Etc/", "SystemV/"))]


def zone(key):
    """tzinfo of a choice; None means this computer's own."""
    if not key or key == OWN:
        return None
    try:
        return ZoneInfo(key)
    except (KeyError, ValueError):
        return None


def local(t, key):
    return t.astimezone(zone(key))


def name(key, when=None):
    """Short name with the offset, such as "MST (UTC-7)"."""
    t = local(when or dt.datetime.now(dt.timezone.utc), key)
    h = t.utcoffset().total_seconds() / 3600
    n = t.tzname() or ""
    short = n if len(n) <= 5 and n.isalpha() else "".join(w[0] for w in n.split()) if " " in n else ""
    off = f"UTC{h:+g}" if h else "UTC"
    return off if short in ("", "UTC") else f"{short} ({off})"


def moment(day, hour, key):
    """UTC time of an hour on a day in the zone. day: a date or None for today; hour: None for now."""
    now = local(dt.datetime.now(dt.timezone.utc), key)
    d, h = day or now.date(), now.hour + now.minute / 60 if hour is None else float(hour)
    t = dt.datetime(d.year, d.month, d.day, int(h) % 24, int(h % 1 * 60))
    z = zone(key)
    return (t.replace(tzinfo=z) if z else t.astimezone()).astimezone(dt.timezone.utc)
