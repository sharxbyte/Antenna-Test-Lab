"""Ground and seabed as one height map. The sea surface is at zero; x is east, y is north."""
from __future__ import annotations

import math
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import native
from .const import Cancelled, user_dir

M_PER_DEG = 111_320.0
BASE = 4.0                     # m, side of the square base under a land sensor (a display and height convention, not a survey figure)
MAX_FETCH_WIDTH_M = 1_224_000.0
COPERNICUS = ("Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH "
              "2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved")


@dataclass
class HeightMap:
    """Row 0 is the southern edge, column 0 the western edge. Centred on the range unless moved."""
    z: np.ndarray
    dx: float
    dy: float
    x0: float
    y0: float
    name: str = "Map"
    credit: str = ""
    lat: float | None = None              # degrees, of the range's centre (x = y = 0), when the map says where it is
    lon: float | None = None

    def __post_init__(self):
        # heights are kept on a 16-bit scale, so saving loses nothing further
        z = np.asarray(self.z, float)
        z = np.where(np.isfinite(z) & (z > -12000) & (z < 9500), z, np.nan)
        if np.isnan(z).all():
            raise ValueError("The map holds no usable heights")
        z = np.where(np.isnan(z), np.nanmin(z), z)
        lo, span = float(z.min()), float(np.ptp(z))
        self.step = max(span / 65535, 1e-4)
        self.low = lo
        self.q = np.round((z - lo) / self.step).astype(np.uint16)
        self.z = lo + self.q * self.step

    def size(self):
        return self.dx * (self.z.shape[1] - 1), self.dy * (self.z.shape[0] - 1)

    def sample(self, x, y):
        """(height, weight); weight falls to 0 at the map's edge."""
        ny, nx = self.z.shape
        u, v = (np.asarray(x) - self.x0) / self.dx, (np.asarray(y) - self.y0) / self.dy
        edge = np.minimum(np.minimum(u / (nx - 1), 1 - u / (nx - 1)), np.minimum(v / (ny - 1), 1 - v / (ny - 1)))
        u, v = np.clip(u, 0, nx - 1.000001), np.clip(v, 0, ny - 1.000001)
        i, j = v.astype(int), u.astype(int)
        a, b = v - i, u - j
        z = self.z
        h = ((z[i, j] * (1 - b) + z[i, j + 1] * b) * (1 - a) + (z[i + 1, j] * (1 - b) + z[i + 1, j + 1] * b) * a)
        return h, np.clip(edge / 0.03, 0, 1)


@dataclass
class Site:
    kind: str = "land"                    # land, sea, mixed
    coast: float = 0.0                    # x of the shoreline; land lies to the east
    slope: float = 0.02                   # rise per metre away from the shore
    land_height: float = 20.0
    depth: float = 200.0                  # m
    water_temp: float = 10.0
    salinity: float = 35.0
    layers: list = field(default_factory=list)    # water that changes with depth: [depth, temperature, salinity]
    rays: bool = False                    # follow bent sound paths and their reflections
    bed_loss: float = 10.0                # dB lost at each seabed reflection, an assumption
    wind: float = 5.0                     # m/s at 10 m: background noise in the sea, and the wind over the range
    wind_dir: float = 270.0               # degrees the wind comes from, clockwise from north
    shipping: float = 0.5                 # 0 to 1, likewise
    weather: dict = field(default_factory=lambda: dict(temp=15.0, humidity=58.0, rain=0.0, rain_top=3000.0))      # and what else air.CLEAR holds
    reflect: bool = False                 # radar also bounces off the ground and sea
    ground: str = "Medium dry ground (ITU)"
    rough: float = 0.05                   # RMS height of small bumps on the ground, m
    waves: float = 0.5                    # significant wave height, m
    strokes: list = field(default_factory=list)   # [op, x, y, radius, value or plane], or ["river", points, width, bed, source]
    map: HeightMap | None = None
    cover_strokes: list = field(default_factory=list)   # ground types drawn by hand: ["area", type, [[x, y], ...]]
    cover_import: list = field(default_factory=list)    # the same, from a map import; replaced by the next import
    cover_grid: object = None             # ground.CoverMap from a land-cover import
    weather_zones: list = field(default_factory=list)   # drawn on the map: ["zone", {"rain": mm/h, "cloud_cover": %}, [[x, y], ...]]
    lat: float | None = None              # typed coordinates of the range's centre, used when the map does not say
    lon: float | None = None

    def has_water(self):
        return self.kind != "land"

    def height(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        if self.kind == "land":
            h = np.zeros(x.shape)
        elif self.kind == "sea":
            h = np.full(x.shape, -float(self.depth))
        else:
            h = np.clip((x - self.coast) * self.slope, -self.depth, self.land_height)
        if self.map is not None:
            m, w = self.map.sample(x, y)
            h = h * (1 - w) + m * w
        runs, k = [], 0                                            # rivers cut the heights in turn with the other strokes
        for i, s in enumerate(self.strokes + [None]):
            if s is None or s[0] == "river":
                if i > k:
                    runs.append(self.strokes[k:i])
                if s is not None:
                    runs.append(s)
                k = i + 1
        for run in runs:
            if run and run[0] == "river":
                from .ground import river_heights
                h = river_heights(h, x, y, run)
            else:
                h = self._brush(x, y, h, run)
        return h

    def _brush(self, x, y, h, strokes):
        done = native.strokes(x, y, h, strokes)                    # compiled, when built and switched on
        if done is not None:
            return done
        for op, sx, sy, r, val in strokes:
            d = np.hypot(x - sx, y - sy)
            near = d < r
            if not near.any():
                continue
            w = np.where(near, (1 - np.minimum(d / r, 1) ** 2) ** 2, 0)
            if op == "raise":
                h = h + w * val
            elif op == "flatten":
                h = h + w * (val - h)
            else:                                   # smooth: pull toward the best-fitting plane
                h = h + .7 * w * (val[0] + val[1] * (x - sx) + val[2] * (y - sy) - h)
        return h

    def surface(self, x, y):
        """What radar meets: the ground, or the sea surface over water."""
        h = self.height(x, y)
        return np.maximum(h, 0) if self.has_water() else h

    def is_water(self, x, y):
        return self.has_water() & (self.height(x, y) < 0)

    # ------------------------------------------------------------ ground types
    def cover(self, x, y):
        """Ground-type index at each point (ground.UNSET where none is known): imported grid, imported areas,
        areas drawn by hand, then rivers, each on top of the one before. Sea is water."""
        from . import ground
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        k = self.cover_grid.sample(x, y) if self.cover_grid is not None else np.full(x.shape, ground.UNSET, np.int64)
        names = ground.names()
        for s in self.cover_import + self.cover_strokes:
            k = np.where(ground.inside(x, y, s[2]), names.index(s[1]), k)
        w = names.index(ground.WATER)
        for s in self.strokes:
            if s[0] == "river":
                k = np.where(ground.to_line(x, y, s[1]) <= s[2] / 2, w, k)
        if self.has_water():
            k = np.where(self.height(x, y) < 0, w, k)
        return k

    def ground_type(self, x, y):
        """The ground type at one point, or None where none is set."""
        from . import ground
        k = int(self.cover(x, y))
        return None if k == ground.UNSET else ground.types()[k]

    def z0(self, x, y):
        """Roughness length for the wind, m. Where no type is set, the standard open terrain."""
        from . import ground
        k = self.cover(x, y)
        z = np.array([t.z0 for t in ground.types()] + [ground.OPEN_Z0])
        return z[np.where(k == ground.UNSET, len(z) - 1, k)]

    def cover_height(self, x, y):
        """Height of trees and buildings that block sight, m."""
        from . import ground
        k = self.cover(x, y)
        c = np.array([t.cover for t in ground.types()] + [0.0])
        return c[np.where(k == ground.UNSET, len(c) - 1, k)]

    def where(self):
        """(lat, lon) of the range's centre, from the map or as typed, or None."""
        m = self.map
        if m is not None and m.lat is not None:
            return self.latlon(0.0, 0.0)
        return (self.lat, self.lon) if self.lat is not None and self.lon is not None else None

    def latlon(self, x, y):
        """Latitude and longitude of a range point, from a map that says where it lies (flat-Earth near its centre)."""
        m = self.map
        if m is not None and m.lat is not None:
            w, h = m.size()
            cx, cy, lat0, lon0 = m.x0 + w / 2, m.y0 + h / 2, m.lat, m.lon
        elif self.lat is not None and self.lon is not None:
            cx = cy = 0.0
            lat0, lon0 = self.lat, self.lon
        else:
            return None
        return lat0 + (y - cy) / M_PER_DEG, lon0 + (x - cx) / (M_PER_DEG * math.cos(math.radians(lat0)))

    def xy(self, lat, lon):
        """Range position of a latitude and longitude: the inverse of latlon."""
        c = self.latlon(0.0, 0.0)
        if c is None:
            return None
        return ((np.asarray(lon) - c[1]) * M_PER_DEG * math.cos(math.radians(c[0])), (np.asarray(lat) - c[0]) * M_PER_DEG)

    def base_top(self, x, y, side=BASE):
        """Top of a level square base under a land sensor: the highest ground under its footprint.
        Its sides rise from the ground to there, so it stands level on any slope. Sensor heights are measured from it."""
        g = np.linspace(-side / 2, side / 2, 9)
        X, Y = np.meshgrid(g, g)
        return float(self.height(x + X, y + Y).max())

    def footing(self, x, y):
        """Where a sensor stands: its base top on land, or the sea surface over water."""
        return 0.0 if bool(self.is_water(x, y)) else self.base_top(x, y)

    def stroke(self, op, x, y, radius, strength):
        """Add a brush stroke. Returns the new list of strokes."""
        if op == "lower":
            s = ["raise", x, y, radius, -strength]
        elif op == "raise":
            s = ["raise", x, y, radius, strength]
        elif op == "flatten":
            s = ["flatten", x, y, radius, float(self.height(x, y))]
        else:
            g = np.linspace(-radius, radius, 9)
            X, Y = np.meshgrid(g, g)
            A = np.stack([np.ones(X.size), X.ravel(), Y.ravel()], 1)
            c = np.linalg.lstsq(A, self.height(x + X, y + Y).ravel(), rcond=None)[0]
            s = ["smooth", x, y, radius, [float(v) for v in c]]
        return self.strokes + [s]

    def profile(self, a, b, radar=True, n=240):
        """Distances and heights from a to b. Above water (radar, light) trees and buildings add their height, except in
        the clearing round a, where the sensor stands (ground.CLEARING)."""
        d = float(np.hypot(b[0] - a[0], b[1] - a[1]))
        t = np.linspace(0, 1, n)
        x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        if not radar:
            return d * t, self.height(x, y)
        g = self.surface(x, y)
        if self.cover_strokes or self.cover_import or self.cover_grid is not None:
            from .ground import CLEARING
            g = g + np.where(d * t > CLEARING, self.cover_height(x, y), 0.0)
        return d * t, g


# ---------------------------------------------------------------- reading maps

MAP_TYPES = (".tif", ".tiff", ".hgt", ".asc", ".png", ".jpg", ".bmp")


def _centred(z, dx, dy, name, credit="", lat=None, lon=None):
    """Wrap rows given north to south. lat, lon: the map's centre, when known."""
    ny, nx = z.shape
    return HeightMap(z[::-1], dx, dy, -dx * (nx - 1) / 2, -dy * (ny - 1) / 2, name, credit, lat, lon)


def read_map(path, width=None, low=None, high=None):
    """Read a height map. width (m), low and high (m) are needed only for plain images.

    Raises LookupError("size") when the file does not say how big it is.
    """
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".hgt":
        z = np.fromfile(path, ">i2").astype(float)
        n = int(round(math.sqrt(z.size)))
        if n * n != z.size:
            raise ValueError("This HGT file has an unexpected size")
        m = re.match(r"([NS])(\d+)([EW])(\d+)", path.stem.upper())
        lat = (int(m[2]) * (1 if m[1] == "N" else -1) + .5) if m else 0.0
        lon = (int(m[4]) * (1 if m[3] == "E" else -1) + .5) if m else None
        d = M_PER_DEG / (n - 1)
        return _centred(z.reshape(n, n), d * math.cos(math.radians(lat)), d, path.stem, "NASA SRTM", lat if m else None, lon)
    if ext == ".asc":
        head, rows = {}, []
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                p = line.split()
                if p and p[0][0].isalpha():
                    head[p[0].lower()] = float(p[1])
                elif p:
                    rows.append(np.array(p, float))
        z = np.concatenate(rows).reshape(int(head["nrows"]), int(head["ncols"]))
        z[z == head.get("nodata_value", -9999)] = np.nan
        d = head["cellsize"]
        y = head.get("yllcorner", head.get("yllcenter", 0.0))
        if d < 0.1:                                  # degrees
            lat = y + d * z.shape[0] / 2
            lon = head.get("xllcorner", head.get("xllcenter", 0.0)) + d * z.shape[1] / 2
            return _centred(z, d * M_PER_DEG * math.cos(math.radians(lat)), d * M_PER_DEG, path.stem, lat=lat, lon=lon)
        return _centred(z, d, d, path.stem)
    if ext in (".tif", ".tiff"):
        import tifffile
        with tifffile.TiffFile(path) as t:
            pg = t.pages[0]
            z = np.squeeze(pg.asarray()).astype(float)
            if z.ndim == 3:
                z = z[..., 0]
            tags = pg.tags
            scale = tags[33550].value if 33550 in tags else None
            tie = tags[33922].value if 33922 in tags else None
            geo = getattr(pg, "geotiff_tags", None) or {}
            nod = tags[42113].value if 42113 in tags else None
        if nod is not None:
            try:
                z[np.isclose(z, float(str(nod).strip("\x00 ")))] = np.nan
            except ValueError:
                pass
        if scale is not None:
            sx, sy = float(scale[0]), float(scale[1])
            geographic = int(geo.get("GTModelTypeGeoKey", 2 if sx < .1 else 1)) == 2
            where = (None, None)
            if geographic:
                lat = (float(tie[4]) if tie is not None else 0.0) - sy * z.shape[0] / 2
                if tie is not None:
                    where = (lat, float(tie[3]) + sx * z.shape[1] / 2)
                sx, sy = sx * M_PER_DEG * math.cos(math.radians(lat)), sy * M_PER_DEG
            return _centred(z, sx, sy, path.stem, lat=where[0], lon=where[1])
    else:
        z = _read_image(path)
    if width is None:
        raise LookupError("size")
    if low is not None and high is not None:
        z = low + (z - np.nanmin(z)) / max(np.nanmax(z) - np.nanmin(z), 1e-12) * (high - low)
    d = width / (z.shape[1] - 1)
    return _centred(z, d, d, path.stem)


def _read_image(path):
    from PySide6.QtGui import QImage
    im = QImage(str(path))
    if im.isNull():
        raise ValueError(f"{Path(path).name} could not be read as an image")
    im = im.convertToFormat(QImage.Format.Format_Grayscale16)
    a = np.frombuffer(im.constBits(), np.uint16, count=im.sizeInBytes() // 2)
    return a.reshape(im.height(), im.bytesPerLine() // 2)[:, :im.width()].astype(float)


# ---------------------------------------------------------------- fetching real terrain

def tile_name(lat, lon, fine=True):
    ns, ew = ("N" if lat >= 0 else "S"), ("E" if lon >= 0 else "W")
    res = 10 if fine else 30
    return f"Copernicus_DSM_COG_{res}_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"


BACK_OFF = (2, 4, 8, 16, 32, None)        # s waited after each busy answer from the store; None: give up


def _pause(seconds, stop=None):
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if stop and stop():
            raise Cancelled
        time.sleep(.2)


def fetch_map(lat, lon, size_m, progress=None, opener=urllib.request.urlopen, stop=None):
    """Copernicus heights for a square centred on lat, lon. Uses the internet, only when called.

    Only the names of the one-degree squares are sent. Squares with no land do not exist
    on the server and are taken as sea level.
    """
    import tifffile
    if not (-85 <= lat <= 85 and -180 <= lon <= 180):
        raise ValueError("Latitude must be within 85 degrees of the equator")
    if size_m > MAX_FETCH_WIDTH_M:
        raise ValueError("Fetch at most 1,224 km at a time")
    fine = size_m <= 60_000
    half = size_m / 2
    dlat, dlon = half / M_PER_DEG, half / (M_PER_DEG * math.cos(math.radians(lat)))
    lats = range(math.floor(lat - dlat), math.floor(lat + dlat) + 1)
    lons = range(math.floor(lon - dlon), math.floor(lon + dlon) + 1)
    n = int(min(1500, max(200, size_m / (30 if fine else 90)))) + 1
    ys, xs = np.linspace(lat - dlat, lat + dlat, n), np.linspace(lon - dlon, lon + dlon, n)
    out = np.zeros((n, n))
    cache = user_dir() / "maps"
    cache.mkdir(exist_ok=True)
    jobs, found = [(a, b) for a in lats for b in lons], 0
    bucket = "copernicus-dem-30m" if fine else "copernicus-dem-90m"
    for k, (a, b) in enumerate(jobs):
        if stop and stop():
            raise Cancelled
        if progress:
            progress(k / len(jobs), f"Square {k + 1} of {len(jobs)}")
        bb = (b + 180) % 360 - 180
        name = tile_name(a, bb, fine)
        p = cache / f"{name}.tif"
        if not p.exists():                             # squares already cached are not asked again: a stopped fetch resumes
            data = None
            for wait in BACK_OFF:
                try:
                    with opener(f"https://{bucket}.s3.amazonaws.com/{name}/{name}.tif", timeout=60) as r:
                        data = r.read()
                    break
                except urllib.error.HTTPError as e:
                    if e.code in (403, 404):
                        break
                    if e.code not in (429, 500, 502, 503, 504) or wait is None:
                        raise
                _pause(wait, stop)                     # the store is busy: wait longer each time, then ask again
            if data is None:
                continue
            tmp = p.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(p)
        with tifffile.TiffFile(p) as t:
            z = np.squeeze(t.pages[0].asarray()).astype(float)
        found += 1
        iy, ix = np.nonzero((ys >= a) & (ys < a + 1))[0], np.nonzero((xs >= b) & (xs < b + 1))[0]
        if len(iy) and len(ix):
            r = np.clip(((a + 1 - ys[iy]) * z.shape[0]).astype(int), 0, z.shape[0] - 1)
            c = np.clip(((xs[ix] - b) * z.shape[1]).astype(int), 0, z.shape[1] - 1)
            out[np.ix_(iy, ix)] = z[np.ix_(r, c)]
    if not found:
        raise ValueError("There is no land in that square")
    d = size_m / (n - 1)
    return HeightMap(out, d, d, -half, -half, f"{lat:.4f}, {lon:.4f}", COPERNICUS, lat, lon)
