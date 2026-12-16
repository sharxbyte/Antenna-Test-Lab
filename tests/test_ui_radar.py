"""Small Scale Range tab input modes."""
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
    assert tab.win.tabs.buttons[-1].text() == "Small Scale Range"


def test_radar_test_chamber_fit_scale_and_state(radar):
    tab, model = radar
    assert (tab.chamber_width, tab.chamber_depth, tab.chamber_height) == (20.0, 20.0, 20.0)
    tab.fit_model()
    span = np.ptp(model.V, axis=0)
    expected = min(1.0 / max(float(axis_span), 1e-9) for axis_span in span)
    assert tab.model_scale == pytest.approx(expected, rel=.01)
    fitted, _ = tab.analysis_model(tab.model_scale)
    assert np.max(np.ptp(fitted.V, axis=0)) <= 1.0 + 1e-9
    full, _ = tab.analysis_model()                     # what the radar calculates: the model at full size
    assert np.ptp(full.V, axis=0) == pytest.approx(np.ptp(model.V, axis=0))
    shown, _ = tab.shown_vertices()
    assert (shown.min(0) + shown.max(0)) / 2 == pytest.approx([0, 0, 0])

    tab.chamber_width = 2.0
    tab.chamber_depth = 1.5
    tab.chamber_height = 1.2
    tab.model_scale = 1.25
    tab.pedestal_height = .08
    tab.mode = "layers"
    scaled, stacks = tab.analysis_model(tab.model_scale)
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


def test_tab_is_called_test_results(win):
    assert win.tabs.buttons[3].text() == "Radar Profile"


def test_first_model_is_fitted_without_being_chosen(win):
    p = Project()
    p.models.append(new_shape(p.new_id(), "Box", length=12.0, width=8.0, height=2.0))
    win.replace_project(p)
    win.show_tab(4)
    spin()
    tab = win.radar_tab
    shown, _ = tab.shown_vertices()
    assert np.ptp(shown, axis=0).max() == pytest.approx(1.0)
    assert "Fitted to the 1 m test volume" in tab.scale_note.text() and "12 m" in tab.scale_note.text()


def test_controls_fill_the_column_and_dividers_are_kept(radar, tmp_path):
    from PySide6.QtCore import QSettings
    from rcsrange.ui.window import Window
    tab, _ = radar
    assert tab.panel.width() >= 340 and tab.panel.height() > tab.height() * .8
    assert tab.model_pick.width() > 150
    sp = tab.splitters[0]
    sp.setSizes([500, 900])
    sp.splitterMoved.emit(500, 1)
    assert tab.win.settings.value("split/radar")
    again = Window(tab.win.p, settings=tab.win.settings)
    again.show_tab(4)
    again.show()
    spin()
    assert abs(again.radar_tab.splitters[0].sizes()[0] - sp.sizes()[0]) <= 10
    again.close()


def test_radar_is_a_dish_and_every_colour_has_a_key(radar):
    from rcsrange.ui.plots import RADAR
    from tests.test_ui import wait
    tab, _ = radar
    tab.draw()
    assert {"r_radar", "r_radar_label", "r_beam"} <= set(tab.view.actors) and "r_emitter" not in tab.view.actors
    titles = lambda: [t for t, _ in tab.key.rows]
    tab.preview()
    wait(tab.win)
    assert titles() == ["Strength of the echo on the model and in the room, each against its own strongest point"]
    assert tab.key.rows[0][1][0][0] == RADAR                 # the radar colours as one gradient (user, 2026-12-14)
    words = str(tab.key.rows).lower()
    assert "beam" not in words and "dish" not in words and "emitter" not in words
    tab.set_colour("absorbed")
    assert any("absorb" in t for t in titles())
    tab.scan()
    wait(tab.win, 300)
    assert titles()[0].startswith("3D RCS pattern") and "r_ball" in tab.view.actors and "r_field" not in tab.view.actors
    tab.set_value("angle", 30.0)                             # all sides stay known when only the angle shown changes
    tab.preview_timer.stop()
    assert tab.ball_on() and "r_ball" in tab.view.actors
    tab.show_as("room")
    assert "r_ball" not in tab.view.actors and any(t.startswith("Ring") for t in titles())
    tab.map_chamber()
    wait(tab.win)
    assert any("in the room" in t for t in titles())
    assert tab.field["x"].max() == pytest.approx(tab.chamber_width / 2)     # worked out at full size, drawn in the chamber


def test_stealth_scale_reads_a_metal_ball_at_full_size_and_at_scale(win):
    from tests.test_ui import wait
    p = Project()
    p.models.append(new_shape(p.new_id(), "Sphere", radius=.2))
    win.replace_project(p)
    win.show_tab(4)
    spin()
    tab = win.radar_tab
    tab.mode = "geometry"
    tab.build_controls()
    tab.set_value("frequency", 3e9)
    tab.set_value("pol", "H")
    tab.preview_timer.stop()
    assert tab.model_scale == pytest.approx(2.5, rel=.01)
    tab.scan()
    wait(win)
    db = lambda s: 10 * np.log10(np.mean(s))
    assert db(tab.sweep["full"]) == pytest.approx(10 * np.log10(np.pi * .2 ** 2), abs=1.0)      # 0.4 m ball at full size
    assert np.array_equal(tab.sweep["sigma"], tab.sweep["full"])    # shown as a 1 m ball, calculated once, at full size
    lo, hi = tab.stealth_scale.span
    assert lo <= 10 * np.log10(np.pi * .04) + 1 and hi >= 10 * np.log10(np.pi * .04) - 1
    assert "Not stealthy" in tab.verdict.text()
    tab.mode = "tile"
    tab.build_controls()
    tab.draw()
    assert tab.stealth_scale.isHidden() and "whole models" in tab.stealth_note.text()


def test_every_angle_in_one_call_gives_the_same_echo_as_one_call_each():
    """The Small Scale Range's scan now asks for all 73 angles at once (2026-12-14), so the body, its tables and the
    card's ray tracer are made once; the echoes must not change."""
    import numpy as np
    from rcsrange import gpu
    from rcsrange.rcs import Body, direction, scatter
    from tests.aircraft import jet
    body = Body.of(jet())
    az = np.array([-150.0, -40.0, 0.0, 25.0, 90.0])
    for card in (False, True) if gpu.device() is not None else (False,):
        once = scatter(body, 10e9, direction(az, 0), gpu=card).sigma
        each = np.array([scatter(body, 10e9, direction(a, 0), gpu=card).sigma[0] for a in az])
        # several looks at once have their lit faces summed on the card, in single precision: within .001 dB of one at a time
        assert np.allclose(once, each, rtol=2e-4 if card else 1e-6, atol=1e-12), (card, once, each)


def test_the_turntable_plays_stored_previews_and_follows_the_angle(win):
    from tests.test_ui import wait
    from rcsrange.ui.radar_tab import TURN_STEP
    p = Project()
    p.models.append(new_shape(p.new_id(), "Box"))
    win.replace_project(p)
    win.show_tab(4)
    spin()
    tab = win.radar_tab
    tab.mode = "geometry"
    tab.build_controls()
    tab.preview_timer.stop()
    tab.toggle_turning()
    wait(win)
    assert len(tab.turns["frames"]) == 360 / TURN_STEP and tab.turn_timer.isActive()
    seen = set()
    for _ in range(3):
        tab.next_turn()
        assert tab.result[0] == tab.angle and tab.field is not None
        seen.add(tab.angle)
    assert len(seen) == 3                                   # it turns, from stored results
    tab.set_value("frequency", 5e9)                         # a new setting stops it and drops the stored turn
    assert tab.turns is None and not tab.turn_timer.isActive()
