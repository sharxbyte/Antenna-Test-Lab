"""Ground types and water from map imports (ROADMAP §14 step 8). The outside services are replaced by stand-ins."""
import io
import json

import numpy as np
import pytest
import tifffile

from rcsrange import ground, landcover
from rcsrange.terrain import Site


def cog(path, value_at):
    """A tiled GeoTIFF with reduced levels, like a WorldCover tile: 3 by 3 degrees from N36 W123."""
    n = 1200
    lat = 39 - (np.arange(n) + .5) * 3 / n
    lon = -123 + (np.arange(n) + .5) * 3 / n
    a = value_at(*np.meshgrid(lat, lon, indexing="ij")).astype(np.uint8)
    geo = dict(extratags=[(33550, 12, 3, (3 / n, 3 / n, 0.0), True), (33922, 12, 6, (0, 0, 0, -123.0, 39.0, 0), True)])
    with tifffile.TiffWriter(path) as w:
        w.write(a, tile=(256, 256), subifds=2, compression="zlib", **geo)
        for k in (2, 4):
            w.write(a[::k, ::k], tile=(256, 256), subfiletype=1, compression="zlib")
    return a


def local(path):
    data = open(path, "rb").read()
    return landcover.RangeFile(len(data), lambda a, b: data[a:b])


def test_reads_only_the_blocks_it_needs(tmp_path):
    p = tmp_path / "t.tif"
    noise = np.random.default_rng(0).integers(0, 255, (1200, 1200))
    cog(p, lambda la, lo: np.where(la > 38, noise, np.where(lo < -121.5, 10, 80)))      # the north is incompressible
    f = local(p)
    v = landcover.read_window(f, 3 / 1200 * 4, np.array([37.0, 37.0]), np.array([-122.9, -120.1]))
    assert list(v) == [10, 80]
    assert f.size > 4 * landcover.BLOCK and f.calls < f.size / landcover.BLOCK / 2       # far from the whole file


def test_worldcover_becomes_ground_types(tmp_path, monkeypatch):
    p = tmp_path / "t.tif"
    cog(p, lambda la, lo: np.where(la > 37.5, 50, 30))            # town to the north, grass to the south
    monkeypatch.setattr(landcover, "http_file", lambda url, opener=None: local(p) if "N36W123" in url else None)
    s = Site(lat=37.5, lon=-121.5)
    g = landcover.worldcover(s, 5000.0, n=41)
    names = ground.names()
    assert names[g.k[40, 20]] == "town" and names[g.k[0, 20]] == "grass"
    s.cover_grid = g
    s.cover_strokes = [["area", "rock", [[-100, 3000], [100, 3000], [100, 3200], [-100, 3200]]]]
    assert names[int(s.cover(0, 3100))] == "rock"                  # hand edits lie on top
    assert landcover.tile_name(37.5, -121.5) == "N36W123" and landcover.tile_name(-0.5, 1.0) == "S03E000"


def test_osm_rivers_lakes_woods_buildings():
    s = Site(lat=47.0, lon=8.0)
    s.strokes = [["river", [[0, 0], [10, 0]], 5.0, -3.0, "hand"]]
    g = lambda pts: [dict(lat=47 + y / 111320, lon=8 + x / (111320 * np.cos(np.radians(47)))) for x, y in pts]
    sq = lambda c, r: [[c[0] - r, c[1] - r], [c[0] + r, c[1] - r], [c[0] + r, c[1] + r], [c[0] - r, c[1] + r], [c[0] - r, c[1] - r]]
    body = dict(elements=[
        dict(type="way", tags=dict(waterway="river"), geometry=g([[-2000, 500], [2000, 500]])),
        dict(type="way", tags=dict(natural="water"), geometry=g(sq((-1000, -1000), 200))),
        dict(type="way", tags=dict(landuse="forest"), geometry=g(sq((1000, -1000), 300))),
        dict(type="way", tags=dict(building="yes"), geometry=g(sq((1000, -1000), 20))),
    ])
    sent = []

    def opener(req, timeout=None):
        sent.append(req)
        return io.BytesIO(json.dumps(body).encode())
    areas, rivers = landcover.osm(s, 5000.0, opener)
    assert len(rivers) == 1 and rivers[0][1] == landcover.RIVER_WIDTH["river"]
    landcover.install(s, areas=areas, rivers=rivers)
    names = ground.names()
    assert names[int(s.cover(-1000, -1000))] == "water" and names[int(s.cover(1200, -1000))] == "forest"
    assert names[int(s.cover(1000, -1000))] == "town" and names[int(s.cover(0, 500))] == "water"
    assert [k[4] for k in s.strokes if k[0] == "river"] == ["osm", "hand"]
    landcover.install(s, areas=[], rivers=[])                       # a new import replaces the old, the hand river stays
    assert [k[4] for k in s.strokes if k[0] == "river"] == ["hand"] and not s.cover_import
    assert b"overpass" not in sent[0].data and b"waterway" in sent[0].data


def test_the_whole_map_gets_land_cover_and_each_group_of_objects_its_own_box(tmp_path, monkeypatch):
    p = tmp_path / "t.tif"
    cog(p, lambda la, lo: np.where(la > 37.5, 50, 30))
    monkeypatch.setattr(landcover, "http_file", lambda url, opener=None: local(p) if "N36W123" in url else None)
    boxes = []

    def osm(site, half, opener=None, centre=(0.0, 0.0)):
        boxes.append((half, centre))
        return [], []
    monkeypatch.setattr(landcover, "osm", osm)
    s = Site(lat=37.5, lon=-121.5)
    places = [(0, 0), (1000, -500), (300_000, 200_000)]          # two near the middle, one far away
    g, _, _ = landcover.whole_cover(s, 612_000.0, places, wait=lambda t: None)
    assert g.k.shape[0] >= landcover.COVER_LEAST and g.x0 == pytest.approx(-612_000.0)        # the whole grid
    assert len(boxes) == 2 and all(h == landcover.OSM_MOST / 2 for h, _ in boxes)
    assert any(np.hypot(*c) < 2000 for _, c in boxes) and any(np.hypot(c[0] - 3e5, c[1] - 2e5) < 1 for _, c in boxes)
