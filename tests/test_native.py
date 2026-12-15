"""The compiled geometry module (native/) and its numpy fallback build the same meshes."""
import numpy as np
import pytest

from rcsrange import native
from rcsrange.ui import effects, markers
from tests.test_ui import app, win  # noqa: F401


@pytest.fixture
def both():
    """Run fn once compiled and once with numpy; give back both results. The module must be built."""
    assert native.available(), "build it: python -m maturin develop --release -m native/Cargo.toml"

    def run(fn):
        try:
            native.use(True)
            a = fn()
            native.use(False)
            b = fn()
        finally:
            native.use(True)
        return a, b
    return run


def same(a, b):
    (Va, Fa), (Vb, Fb) = a, b
    assert Fa.dtype.kind == Fb.dtype.kind == "i"
    np.testing.assert_array_equal(Fa, Fb)
    np.testing.assert_allclose(Va, Vb, rtol=0, atol=1e-12)


@pytest.mark.parametrize("axis", [[0, 0, 1], [1, 0, 0], [0, -1, .3], [.2, .5, -.95]])
def test_lathe_matches(both, axis):
    prof = [(0, -.1), (.3, 0), (.25, .4), (0, .5)]
    a, b = both(lambda: native.lathe(prof, [1.5, -2, 3], axis, 9))
    same(a, b)
    V, F = a
    assert V.shape == (4 * 9, 3) and F.shape == (3 * 2 * 9, 3) and F.max() == len(V) - 1


def test_lathes_is_the_copies_joined(both):
    prof = np.c_[np.sin(np.linspace(0, np.pi, 7)), np.linspace(0, 1, 7)]
    bases, scales = np.array([[0, 0, 0], [5, 1, 2], [-3, 4, 1.0]]), np.array([1.0, .5, 2.0])
    a, b = both(lambda: native.lathes(prof, bases, scales, [0, 0, 1], 10))
    same(a, b)
    one = [native.lathe(prof * s, p, [0, 0, 1], 10) for p, s in zip(bases, scales)]
    np.testing.assert_allclose(a[0], np.concatenate([v for v, _ in one]), atol=1e-12)
    np.testing.assert_array_equal(a[1], np.concatenate([f + 70 * k for k, (_, f) in enumerate(one)]))


def test_along_is_interp_with_clamped_ends(both):
    rng = np.random.default_rng(3)
    lines = [rng.random((m, 3)) for m in (2, 5, 17)]
    dists = [np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))] for p in lines]
    at = np.array([[-1, 0, d[-1] / 3, d[-1] + 1] for d in dists])
    a, b = both(lambda: native.along(lines, dists, at))
    np.testing.assert_allclose(a, b, atol=1e-12)
    want = np.stack([np.stack([np.interp(x, d, p[:, c]) for c in range(3)], -1) for p, d, x in zip(lines, dists, at)])
    np.testing.assert_allclose(a, want, atol=1e-12)


def test_markers_and_clouds_match(both):
    for shape in markers.SHAPES.values():
        same(*both(shape))
    w = dict(cloud=True, cloud_base=400.0, cloud_top=1500.0, cloud_cover=80.0)
    a, b = both(lambda: effects.clouds(w, np.array([10.0, -20, 0]), 3000.0, 12.5))
    same(a, b)
    assert len(a[0]) == 32 * 3 * 7 * 10                        # 32 puffs of three lumps, 7 rings of 10


def test_bad_input_is_refused(both):
    for on in (True, False):
        native.use(on)
        with pytest.raises(ValueError):
            native.lathe([(0, 0)], [0, 0, 0], [0, 0, 1], 8)
        with pytest.raises(ValueError):
            native.lathes([(0, 0), (1, 1)], [[0, 0, 0]], [1.0, 2.0], [0, 0, 1], 8)
    native.use(True)


def test_view_menu_switch_is_kept(app, win):        # noqa: F811
    from PySide6.QtWidgets import QMenu
    assert native.active()                                     # on by default
    m = QMenu()
    win.fill_options(m)
    a = next(x for x in m.actions() if x.text().startswith("Compiled drawing"))
    assert a.isEnabled() and a.isChecked()
    a.trigger()
    assert not native.active() and win.settings.value("native") == "false"
    win.toggle_native()
    assert native.active() and win.settings.value("native") == "true"


def test_terrain_strokes_match(both):
    from rcsrange.terrain import Site
    s = Site(kind="mixed")
    rng = np.random.default_rng(5)
    for k in range(60):
        op = ("raise", "lower", "flatten", "smooth")[k % 4]
        s.strokes = s.stroke(op, *rng.uniform(-900, 900, 2), rng.uniform(50, 400), 15.0)
    x, y = np.meshgrid(np.linspace(-1000, 1000, 40), np.linspace(-1000, 1000, 30))
    a, b = both(lambda: s.height(x, y))
    assert a.shape == x.shape
    np.testing.assert_allclose(a, b, rtol=0, atol=1e-9)
    a, b = both(lambda: s.height(np.float64(12.0), 30.0))      # one point
    assert np.shape(a) == np.shape(b) == ()
    np.testing.assert_allclose(a, b, atol=1e-9)
