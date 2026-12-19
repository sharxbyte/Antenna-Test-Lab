"""Ground types and water from map imports: ESA WorldCover land cover and OpenStreetMap rivers, lakes, woods and buildings.

Only when asked. WorldCover: only the blocks of the 3 by 3 degree tiles that the range needs are read, at the coarsest level
that is fine enough, so a large range costs a few small requests. OpenStreetMap: one Overpass query for the range's box,
kept small because the public servers limit use. Credits and licences are in data/terrain/sources.csv."""
from __future__ import annotations

import io
import json
import math
import urllib.parse
import urllib.request

import numpy as np

from . import ground
from .const import Cancelled
from .terrain import M_PER_DEG

WORLDCOVER = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{}_Map.tif"
WORLDCOVER_CREDIT = "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium"
OVERPASS = "https://overpass.private.coffee/api/interpreter"      # open to any project, commercial use included (read 2026-12)
OSM_CREDIT = "© OpenStreetMap contributors (ODbL)"
OSM_MOST = 25_000.0                     # m, the widest box asked of the public Overpass server
OSM_BOXES = 8                           # at most this many boxes, one round each group of objects (ROADMAP 0.3)
OSM_PAUSE = 2.0                         # s between two boxes: the public server limits requests from one address
COVER_STEP = 1_500.0                    # m between WorldCover samples over the whole map, at least ...
COVER_LEAST, COVER_MOST = 400, 1200     # ... and this many samples along each side


def osm_centres(points, most=OSM_BOXES):
    """Centres of the OpenStreetMap boxes: the places on the range (m), grouped on a grid of the box's width, the groups
    with the most places first."""
    P = np.asarray(points, float).reshape(-1, 2)
    if not len(P):
        return [(0.0, 0.0)]
    cell = np.round(P / OSM_MOST).astype(int)
    keys, inv, cnt = np.unique(cell, axis=0, return_inverse=True, return_counts=True)
    order = np.argsort(-cnt)[:most]
    return [tuple(P[inv.ravel() == k].mean(0)) for k in order]


def cover_n(half):
    """Samples along each side of the grid over the whole map."""
    return int(np.clip(2 * half / COVER_STEP, COVER_LEAST, COVER_MOST))


def whole_cover(site, half, points, opener=urllib.request.urlopen, progress=None, stop=None, wait=None, have=None, osm_wanted=True, failed=None):
    """(CoverMap over the whole grid, areas, rivers): WorldCover read from the reduced levels of its files over the square
    of side 2 half, and OpenStreetMap only in a box round each group of places (`osm_centres`).

    The grid is filled one 3 by 3 degree square at a time, nearest the centre first, and what `have` (an earlier grid of the
    same size) already holds is kept, so a stopped or failed run is continued by running it again. Stopping hands back
    what was read. areas and rivers are None when OpenStreetMap was not asked for (osm_wanted False) or was stopped before all
    its boxes were read, which tells install() to leave the earlier ones alone."""
    import time
    share = .8 if osm_wanted else 1.0                    # of the bar: the rest is OpenStreetMap
    grid = worldcover(site, half, cover_n(half), opener, progress=lambda x: progress(share * x) if progress else None, stop=stop, have=have, failed=failed)
    if not osm_wanted or (stop and stop()):
        return grid, None, None
    areas, rivers, seen = [], [], set()
    cs = osm_centres(points)
    for i, c in enumerate(cs):
        if stop and stop():
            return grid, None, None
        if i:
            (wait or time.sleep)(OSM_PAUSE)
        a, r = osm(site, OSM_MOST / 2, opener, c)
        for got, into in ((a, areas), (r, rivers)):       # boxes may overlap: a shape met twice is kept once
            for k in got:
                if repr(k) not in seen:
                    seen.add(repr(k))
                    into.append(k)
        if progress:
            progress(.8 + .2 * (i + 1) / len(cs))
    return grid, areas, rivers
RIVER_WIDTH = dict(river=30.0, canal=15.0, stream=5.0)    # m, when the map gives no width: assumptions, shown to the user
BLOCK = 1 << 16


class RangeFile(io.RawIOBase):
    """A file read through ranges of bytes: fetch(start, end) returns bytes [start, end). Blocks are kept once read."""

    def __init__(self, size, fetch):
        self.size, self.fetch, self.pos, self.cache, self.calls = size, fetch, 0, {}, 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, o, whence=0):
        self.pos = o if whence == 0 else self.pos + o if whence == 1 else self.size + o
        return self.pos

    def read(self, n=-1):
        a = self.pos
        b = self.size if n is None or n < 0 else min(a + n, self.size)
        if b <= a:
            return b""
        for k in range(a // BLOCK, (b - 1) // BLOCK + 1):
            if k not in self.cache:
                self.calls += 1
                self.cache[k] = self.fetch(k * BLOCK, min((k + 1) * BLOCK, self.size))
        data = b"".join(self.cache[k] for k in range(a // BLOCK, (b - 1) // BLOCK + 1))
        s = a - (a // BLOCK) * BLOCK
        self.pos = b
        return data[s:s + b - a]

    def readinto(self, buf):
        d = self.read(len(buf))
        buf[:len(d)] = d
        return len(d)


def http_file(url, opener=urllib.request.urlopen):
    """A RangeFile over HTTP, or None when the tile does not exist (open sea)."""
    import urllib.error
    try:
        with opener(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
            size = int(r.headers["Content-Length"])
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return None
        raise

    def fetch(a, b):
        with opener(urllib.request.Request(url, headers={"Range": f"bytes={a}-{b - 1}"}), timeout=60) as r:
            return r.read()
    return RangeFile(size, fetch)


def tile_name(lat, lon):
    """WorldCover tiles are 3 by 3 degrees, named by their south-west corner."""
    a, b = 3 * math.floor(lat / 3), 3 * math.floor(lon / 3)
    return f"{'N' if a >= 0 else 'S'}{abs(a):02d}{'E' if b >= 0 else 'W'}{abs(b):03d}"


def read_window(f, step_deg, lat, lon):
    """Values of a land-cover GeoTIFF (a RangeFile or path) at points lat, lon (degrees), read from the coarsest level whose
    pixels are no larger than step_deg. Only the blocks holding the points are read. 0 where the file has no data."""
    import tifffile
    with tifffile.TiffFile(f) as t:
        top = t.pages[0]
        sx, sy = top.tags[33550].value[:2]
        tie = top.tags[33922].value
        lon0, lat0 = float(tie[3]), float(tie[4])
        levels = t.series[0].levels
        full = levels[0].shape
        k = max([i for i, lv in enumerate(levels) if sx * full[1] / lv.shape[1] <= step_deg] or [0])
        lv = levels[k]
        page = lv.keyframe if hasattr(lv, "keyframe") else lv.pages[0]
        ny, nx = lv.shape[:2]
        px, py = sx * full[1] / nx, sy * full[0] / ny
        col = np.clip(((np.asarray(lon) - lon0) / px).astype(int), 0, nx - 1)
        row = np.clip(((lat0 - np.asarray(lat)) / py).astype(int), 0, ny - 1)
        tw, th = page.tilewidth or nx, page.tilelength or ny
        per_row = -(-nx // tw)
        out = np.zeros(np.shape(col), np.uint8)
        need = np.unique((row // th) * per_row + col // tw)
        fh = t.filehandle
        for i in need:
            off, size = page.dataoffsets[i], page.databytecounts[i]
            if not size:
                continue
            fh.seek(off)
            a, _, _ = page.decode(fh.read(size), int(i), jpegtables=page.jpegtables)
            a = np.asarray(a).reshape(a.shape[-3], a.shape[-2]) if a is not None else None
            if a is None:
                continue
            on = (row // th) * per_row + col // tw == i
            out[on] = a[row[on] % th, col[on] % tw]
    return out


def classes():
    """WorldCover class value -> ground-type index."""
    out = {}
    for i, t in enumerate(ground.types()):
        for v in t.worldcover:
            out[v] = i
    return out


def worldcover(site, half, n=400, opener=urllib.request.urlopen, progress=None, stop=None, have=None, failed=None):
    """A ground.CoverMap of WorldCover classes over the square of side 2 half round the range's centre.

    It reads one 3 by 3 degree square at a time, nearest the centre first. have: an earlier map of the same size, whose
    squares are kept and not read again. A square that cannot be read is left out and put in `failed` ({name: why}); stop()
    ending the run returns what has been read so far. map.tiles names the squares read, map.total how many are needed."""
    import tifffile
    if site.where() is None:
        raise ValueError("The range has no position: fetch a map or type its latitude and longitude")
    g = np.linspace(-half, half, n)
    X, Y = np.meshgrid(g, g)
    lat, lon = site.latlon(X, Y)
    lon = (lon + 180) % 360 - 180
    step = 2 * half / (n - 1) / M_PER_DEG
    names = np.array([tile_name(a, b) for a, b in zip(lat.ravel(), lon.ravel())]).reshape(X.shape)
    lut = np.full(256, ground.UNSET, np.uint8)
    for v, i in classes().items():
        lut[v] = i
    same = (have is not None and have.k.shape == X.shape and np.isclose(have.x0, -half) and np.isclose(have.dx, g[1] - g[0]) and have.total > 0)
    cover = have.k.copy() if same else np.full(X.shape, ground.UNSET, np.uint8)
    done = set(have.tiles) if same else set()
    tiles = sorted(set(map(str, names.ravel())), key=lambda t: float(np.hypot(X[names == t], Y[names == t]).mean()))
    todo = [t for t in tiles if t not in done]
    for j, name in enumerate(todo):
        if stop and stop():
            break
        if progress:
            progress(j / len(todo))
        try:
            f = http_file(WORLDCOVER.format(name), opener)
            on = names == name
            if f is not None:
                cover[on] = lut[read_window(f, step, lat[on], lon[on])]
        except (OSError, ValueError, tifffile.TiffFileError) as e:        # the square stays unread; the next run tries it again
            if failed is not None:
                failed[str(name)] = f"{type(e).__name__}: {e}"
            continue
        done.add(name)
    if progress:
        progress(1.0)
    return ground.CoverMap(cover, g[1] - g[0], g[1] - g[0], -half, -half, WORLDCOVER_CREDIT, tuple(sorted(map(str, done))), len(tiles))


def osm_query(s, w, n, e):
    box = f"({s:.6f},{w:.6f},{n:.6f},{e:.6f})"
    return ("[out:json][timeout:60];("
            f"way[waterway~'^(river|stream|canal)$']{box};"
            f"way[natural=water]{box};relation[natural=water]{box};"
            f"way[landuse=forest]{box};way[natural=wood]{box};relation[landuse=forest]{box};relation[natural=wood]{box};"
            f"way[building]{box};"
            ");out geom;")


def osm(site, half, opener=urllib.request.urlopen, centre=(0.0, 0.0)):
    """Areas and rivers from OpenStreetMap over a square round centre (m on the range; the range's centre unless given).
    Returns (areas, rivers): areas as ["area", type, points, "osm"], rivers as (points, width, kind)."""
    if site.where() is None:
        raise ValueError("The range has no position: fetch a map or type its latitude and longitude")
    half = min(half, OSM_MOST / 2)
    cx, cy = (float(v) for v in centre)
    (s, w), (n, e) = site.latlon(cx - half, cy - half), site.latlon(cx + half, cy + half)
    body = urllib.parse.urlencode(dict(data=osm_query(s, w, n, e))).encode()
    with opener(urllib.request.Request(OVERPASS, data=body, headers={"User-Agent": "map-client/1.0"}), timeout=90) as r:
        d = json.loads(r.read().decode("utf-8"))
    areas, rivers = [], []

    def pts(geom):
        x, y = site.xy(np.array([q["lat"] for q in geom]), np.array([q["lon"] for q in geom]))
        return [[float(a), float(b)] for a, b in zip(x, y)]
    for el in d.get("elements", []):
        tags = el.get("tags", {})
        kind = ("water" if tags.get("natural") == "water" else "forest" if tags.get("landuse") == "forest" or tags.get("natural") == "wood"
                else "town" if "building" in tags else None)
        if el["type"] == "way" and tags.get("waterway") in RIVER_WIDTH and el.get("geometry"):
            try:
                wd = float(str(tags.get("width", "")).split()[0])
            except (ValueError, IndexError):                   # no width, or not a number
                wd = RIVER_WIDTH[tags["waterway"]]
            rivers.append((pts(el["geometry"]), wd, tags["waterway"]))
        elif el["type"] == "way" and kind and el.get("geometry") and len(el["geometry"]) >= 4:
            areas.append(["area", kind, pts(el["geometry"]), "osm"])
        elif el["type"] == "relation" and kind:
            for m in el.get("members", []):
                if m.get("role") == "outer" and m.get("geometry") and len(m["geometry"]) >= 4:
                    areas.append(["area", kind, pts(m["geometry"]), "osm"])
    order = {"forest": 0, "water": 1, "town": 2}                  # buildings on top of woods, lakes on woods
    areas.sort(key=lambda a: order[a[1]])
    return areas, rivers


def install(site, grid=None, areas=None, rivers=None, depth=3.0):
    """Put imported ground types on the site. The previous import is replaced; hand-drawn areas and rivers stay on top."""
    if grid is not None:
        site.cover_grid = grid
    if areas is not None:
        site.cover_import = list(areas)
    if rivers is not None:
        kept = [k for k in site.strokes if not (k[0] == "river" and len(k) > 4 and k[4] == "osm")]
        new = []
        for pts, wd, _ in rivers:
            P = np.asarray(pts)
            t = np.linspace(0, 1, 50)
            seg = np.concatenate([a + (b - a) * t[:, None] for a, b in zip(P[:-1], P[1:])]) if len(P) > 1 else P
            low = float(site.height(seg[:, 0], seg[:, 1]).min())
            new.append(["river", pts, wd, low - depth, "osm"])
        site.strokes = new + kept                                  # under the hand edits, which come after
    return site
