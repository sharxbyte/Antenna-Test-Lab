"""Radar Test tab input modes."""
import pytest
import numpy as np

from rcsrange.materials import PEC
from rcsrange.model import new_shape
from rcsrange.project import Project
from tests.test_ui import app, spin, win


@pytest.fixture
def radar(win):
    p = Project()
    p.models.append(new_shape(p.new_id(), "Box"))
    win.replace_project(p)
    win.show_tab(4)
    spin()
    return win.radar_tab, p.models[0]


def test_radar_test_can_select_a_single_tile_or_geometry_only(radar):
    tab, model = radar
    tab.mode, tab.stack_i = "tile", 0
    tile, stacks = tab.analysis_model()
    assert len(tile.F) == 2 and tile.stacks == [model.stacks[0]] and stacks == [model.stacks[0]]
    n = np.cross(tile.V[tile.F[:, 1]] - tile.V[tile.F[:, 0]], tile.V[tile.F[:, 2]] - tile.V[tile.F[:, 0]])
    assert np.allclose(n / np.linalg.norm(n, axis=1)[:, None], [1, 0, 0])      # face on to the radar at 0°

    tab.mode = "geometry"
    _, stacks = tab.analysis_model()
    assert all(stack.base == PEC and not stack.layers for stack in stacks)
    assert tab.win.tabs.buttons[-1].text() == "Radar Test"


def test_radar_test_chamber_fit_scale_and_state(radar):
    tab, model = radar
    assert (tab.chamber_width, tab.chamber_depth, tab.chamber_height) == (20.0, 20.0, 20.0)
    tab.fit_model()
    span = np.ptp(model.V, axis=0)
    expected = min(1.0 / max(float(axis_span), 1e-9) for axis_span in span)
    assert tab.model_scale == pytest.approx(expected, rel=.01)
    fitted, _ = tab.analysis_model()
    assert np.max(np.ptp(fitted.V, axis=0)) <= 1.0 + 1e-9
    shown, _ = tab.shown_vertices()
    assert (shown.min(0) + shown.max(0)) / 2 == pytest.approx([0, 0, 0])

    tab.chamber_width = 2.0
    tab.chamber_depth = 1.5
    tab.chamber_height = 1.2
    tab.model_scale = 1.25
    tab.pedestal_height = .08
    tab.mode = "layers"
    scaled, stacks = tab.analysis_model()
    assert stacks == model.stacks
    assert len(scaled.V) == len(model.V)
    span = scaled.V.max(0) - scaled.V.min(0)
    assert span[0] == pytest.approx((model.V[:, 0].max() - model.V[:, 0].min()) * 1.25)
    shown, _ = tab.shown_vertices()
    assert (shown.min(0) + shown.max(0)) / 2 == pytest.approx([0, 0, .08])
    tab.angle = 90.0                                   # the radar looks from +y of the model, so +y turns to the emitter on +x
    shown, _ = tab.shown_vertices()
    tip = np.argmax(model.V[:, 1])
    assert shown[tip, 0] == pytest.approx(shown[:, 0].max())

    state = tab.get_state()
    tab.model_scale = 1
    tab.set_state(state)
    assert tab.model_scale == pytest.approx(1.25)
    assert tab.chamber_width == pytest.approx(2.0)


def test_radar_test_hides_camera_facing_chamber_wall(radar):
    tab, _ = radar
    visible = tab.chamber_visible_edges(np.array([1.0, 0.0, 0.0]))
    assert not {1, 5, 9, 10}.intersection(set(map(int, visible)))


def test_radar_test_maps_the_chamber_and_colours_absorption(radar):
    from tests.test_ui import wait
    tab, model = radar
    tab.preview()
    wait(tab.win)
    assert tab.taken is not None and "reflected" in tab.material_note.text()
    tab.set_colour("absorbed")
    assert "r_model" in tab.view.actors
    tab.map_chamber()
    wait(tab.win)
    assert tab.field is not None and tab.field["level"].shape == (41, 41)
    assert any(k.startswith("r_field") for k in tab.view.actors)
    tab.set_value("angle", 10.0)                                     # a new setting drops the old map
    assert tab.field is None and tab.taken is None
