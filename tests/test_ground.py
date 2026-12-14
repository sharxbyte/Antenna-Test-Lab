"""Ground types, rivers, cover that blocks sight, and coordinates on the range (ROADMAP §14, steps 1 to 5)."""
import numpy as np
import pytest

from rcsrange import ground
from rcsrange.ground import CoverMap
from rcsrange.physics import ridge_loss
from rcsrange.project import Project
from rcsrange.terrain import HeightMap, Site, read_map

SQUARE = [[-100, -100], [100, -100], [100, 100], [-100, 100]]


def test_types_have_sources():
    t = {x.name: x for x in ground.types()}
    assert set(t) == {"grass", "crops", "shrub", "forest", "rock", "sand", "snow and ice", "town", "wetland", "water"}
    assert (t["grass"].z0, t["water"].z0, t["forest"].z0) == (0.03, 0.0002, 1.0)
    assert t["forest"].cover > 0 and t["town"].cover > 0 and t["grass"].cover == 0


def test_layers_lie_on_top_of_each_other():
    s = Site()
    g = np.full((11, 11), ground.index("crops"), np.uint8)
    s.cover_grid = CoverMap(g, 100, 100, -500, -500)
    s.cover_import = [["area", "forest", SQUARE]]
    s.cover_strokes = [["area", "rock", [[0, 0], [50, 0], [50, 50], [0, 50]]]]
    names = ground.names()
    k = s.cover(np.array([-300, -50, 25, 2000]), np.array([0, 0, 25, 0]))
    assert [names[i] if i != ground.UNSET else None for i in k] == ["crops", "forest", "rock", None]
    assert s.z0(2000, 0) == ground.OPEN_Z0 and s.z0(-50, 0) == 1.0
    s.cover_import = []                                     # a new import replaces the old one, the hand edit stays
    assert names[int(s.cover(25, 25))] == "rock" and names[int(s.cover(-50, 0))] == "crops"


def test_river_cuts_a_channel_and_is_water():
    s = Site(kind="land")
    s.strokes = s.stroke("raise", 0, 0, 2000, 50)
    pts = [[-500, 0], [500, 0]]
    low = float(s.height(np.linspace(-500, 500, 50), 0).min())
    s.strokes = s.strokes + [["river", pts, 40.0, low - 3, "hand"]]
    assert float(s.height(0, 0)) == pytest.approx(low - 3)
    assert float(s.height(0, 300)) > low                      # away from it the ground is untouched
    assert ground.names()[int(s.cover(0, 10))] == "water" and int(s.cover(0, 300)) == ground.UNSET
    s.strokes = s.strokes[:-1]                               # undone like a brush stroke
    assert float(s.height(0, 0)) > low - 1


def test_forest_blocks_sight_up_to_its_height():
    s = Site(kind="land")
    a, b = np.array([0.0, 0, 5]), np.array([2000.0, 0, 5])
    d, g = s.profile(a, b)
    assert not ridge_loss(d, g, a[2], b[2], 1e-6, curved=False)[1]
    s.cover_strokes = [["area", "forest", [[900, -50], [1100, -50], [1100, 50], [900, 50]]]]
    d, g = s.profile(a, b)
    assert g.max() == pytest.approx(ground.types()[ground.index("forest")].cover)
    assert ridge_loss(d, g, a[2], b[2], 1e-6, curved=False)[1]
    s.cover_strokes = [["area", "forest", [[-50, -50], [20, -50], [20, 50], [-50, 50]]]]      # the sensor's own clearing
    d, g = s.profile(a, b)
    assert g.max() == 0


def test_radar_bounce_uses_the_ground_type():
    from rcsrange.air import ground_factor
    s = Site(kind="land", reflect=True)
    a, b = [0, 0, 20.0], [3000, 0, 50.0]
    dry = ground_factor(s, a, b, 3e9)
    s.cover_strokes = [["area", "water", [[-10, -500], [4000, -500], [4000, 500], [-10, 500]]]]
    assert ground_factor(s, a, b, 3e9) != pytest.approx(dry)


def test_coordinates_are_kept_and_saved(tmp_path):
    s = Site()
    assert s.where() is None
    s.lat, s.lon = 46.0, 7.0
    lat, lon = s.latlon(1000.0, 2000.0)
    assert np.allclose(s.xy(lat, lon), (1000.0, 2000.0))
    p = Project()
    p.site.map = HeightMap(np.random.default_rng(1).normal(size=(30, 40)), 30, 30, -600, -450, "m", "c", 36.5, -122.5)
    p.site.cover_grid = CoverMap(np.full((5, 5), 3, np.uint8), 200, 200, -400, -400, "ESA")
    p.site.cover_strokes = [["area", "town", SQUARE]]
    p.save(tmp_path / "g.rcsproj")
    q = Project.load(tmp_path / "g.rcsproj")
    assert (q.site.map.lat, q.site.map.lon) == (36.5, -122.5)
    assert q.site.where() == pytest.approx(p.site.where())
    assert (q.site.cover_grid.k == 3).all() and q.site.cover_strokes == p.site.cover_strokes


def test_hgt_file_names_give_coordinates(tmp_path):
    f = tmp_path / "N36W123.hgt"
    np.zeros((61, 61), ">i2").tofile(f)
    m = read_map(f)
    assert (m.lat, m.lon) == (36.5, -122.5)
