"""Maidenhead grid locator, as adopted by IARU Region 1 (Brighton, 1980) and used by all regions.

Field: 20° of longitude by 10° of latitude, letters A to R from 180° W and 90° S. Square: 2° by 1°, digits 0 to 9.
Subsquare: 5' by 2.5', letters a to x. Extended square: digits 0 to 9 again. Each pair splits longitude first.
"""
from __future__ import annotations

import re

STEPS = [(20.0, 10.0, 18, "A"), (2.0, 1.0, 10, "0"), (2 / 24, 1 / 24, 24, "a"), (2 / 240, 1 / 240, 10, "0")]
PATTERN = re.compile(r"^[A-R]{2}(?:[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?)?$", re.I)


def locator(lat, lon, pairs=3):
    """Locator of a place, 1 to 4 pairs: "DM79lr" at 3."""
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError(f"No such place: {lat}, {lon}")
    x, y = min(lon + 180, 360 - 1e-9), min(lat + 90, 180 - 1e-9)
    out = ""
    for dx, dy, n, first in STEPS[:pairs]:
        i, j = int(x // dx), int(y // dy)
        out += chr(ord(first) + min(i, n - 1)) + chr(ord(first) + min(j, n - 1))
        x, y = x - i * dx, y - j * dy
    return out


def centre(loc):
    """(lat, lon) of the middle of a locator's square."""
    s = loc.strip()
    if not PATTERN.match(s):
        raise ValueError(f"Not a Maidenhead locator: {loc!r}")
    s = s.upper()
    x = y = 0.0
    pairs = len(s) // 2
    for k in range(pairs):
        dx, dy, _, first = STEPS[k]
        a, b = s[2 * k], s[2 * k + 1]
        x += (ord(a) - ord(first.upper())) * dx
        y += (ord(b) - ord(first.upper())) * dy
    dx, dy = STEPS[pairs - 1][:2]
    return y + dy / 2 - 90, x + dx / 2 - 180
