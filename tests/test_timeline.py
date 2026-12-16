"""The simulation timeline zooms and moves along (user, 2026-12-15)."""
import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest

from tests.test_ui import app, spin, wait, win  # noqa: F401


def wheel(w, x, clicks, keys=Qt.KeyboardModifier.NoModifier):
    at = QPointF(x, 30)
    w.wheelEvent(QWheelEvent(at, w.mapToGlobal(at), QPoint(), QPoint(0, 120 * clicks), Qt.MouseButton.NoButton, keys,
                             Qt.ScrollPhase.NoScrollPhase, False))


@pytest.fixture
def line(app):                                                             # noqa: F811
    from rcsrange.ui.widgets import Timeline
    w = Timeline()
    w.resize(1200, w.height())
    t = np.linspace(0, 600, 601)
    w.set([("Radar", (t > 300).astype(int))], t, 450, [dict(t=300.0, kind="detected", text="a"), dict(t=303.0, kind="lost", text="b")], 600)
    w.show()
    yield w
    w.close()


def test_wheel_zooms_round_the_pointer_to_single_steps_and_back(line):
    x = line.x_of(300)
    for _ in range(40):
        wheel(line, x, 1)
        assert line.t_of(x) == pytest.approx(300, abs=1e-6)
    a, b = line.view
    assert b - a == pytest.approx(3)
    line.grab()                                                            # it draws
    for _ in range(40):
        wheel(line, x, -1)
    assert line.whole and line.view == (0, 600)


def test_markers_come_apart_and_are_still_clicked(line):
    assert abs(line.x_of(303) - line.x_of(300)) < 7
    line.show_part(290, 310)
    assert abs(line.x_of(303) - line.x_of(300)) > 50
    got = []
    line.scrubbed.connect(got.append)
    y = line.RULER + line.MARKS // 2
    QTest.mouseClick(line, Qt.MouseButton.LeftButton, pos=QPoint(round(line.x_of(303)), y))
    assert got == [303.0]
    line.show_part(0, 20)
    assert line.event_at(QPointF(line.x_of(20), y)) is None                # markers out of sight are not found


def test_moves_along_and_follows_the_handle(line):
    line.show_part(100, 200)
    wheel(line, 700, -1, Qt.KeyboardModifier.ShiftModifier)
    assert line.view == pytest.approx((110, 210))
    line.show_part(-50, 50)
    assert line.view == (0, 100)
    line.go(95)                                                            # in sight and not playing: nothing moves
    assert line.view == (0, 100)
    line.go(95, True)
    assert line.view == pytest.approx((15, 115))
    line.go(400)
    assert line.view[0] < 400 < line.view[1]
    line.set(line.rows, line.t, 451, line.events, 600)                     # another step calculated: the zoom stays
    assert line.view[1] - line.view[0] == pytest.approx(100)
    line.set(line.rows, line.t, None, (), 900)                             # another mission length: all of it
    assert line.view == (0, 900)


def test_signal_plot_and_bar_keep_the_same_scale(win):                     # noqa: F811
    win.show_tab(0)
    r = win.range_tab
    r.tabs.set(2)
    spin()
    assert r.whole_b.isHidden() and r.along.isHidden()
    d = r.strips.span
    r.strips.show_part(.25 * d, .5 * d)
    assert r.signal.view == r.strips.view and not r.whole_b.isHidden() and not r.along.isHidden()
    r.along.setValue(round(1000 * .4 * d))
    assert r.strips.view == pytest.approx((.4 * d, .65 * d), abs=.01)
    r.signal.resize(r.strips.width(), 170)
    L, _, w, _ = r.signal._box()
    assert (L, L + w) == pytest.approx((r.strips.x_of(r.strips.view[0]), r.strips.x_of(r.strips.view[1])))
    r.whole_b.click()
    assert r.strips.whole and r.whole_b.isHidden()


def test_shift_drag_marks_a_section_and_a_click_removes_it(line):
    got = []
    line.looped.connect(lambda: got.append(line.loop))
    shift, left = Qt.KeyboardModifier.ShiftModifier, Qt.MouseButton.LeftButton
    a, b = (QPoint(round(line.x_of(t)), 10) for t in (400, 200))
    QTest.mousePress(line, left, shift, a)
    QTest.mouseMove(line, b)
    QTest.mouseRelease(line, left, shift, b)
    assert got[-1] == pytest.approx((200, 400), abs=1)                     # dragged backwards, still from A to B
    line.looping = True
    line.grab()
    line.show_part(150, 450)
    line.go(395, True)
    assert line.view == (150, 450)                                         # the whole loop is in sight, so the view stays still
    QTest.mouseClick(line, left, shift, b)
    assert got[-1] is None and not line.looping


def scene(win):                                                            # noqa: F811
    """An aircraft that is detected and shot down."""
    from tests.test_ui_defence import scene as make
    o, r, d = make(win)
    t = win.range_tab
    o = win.p.item(o.id)
    o.pos, o.path = [-40_000.0, 1000.0, 3000.0], dict(kind="constant", speed=1500.0, course=90.0, climb=0.0, points=[])
    win.p.item(r.id).sens["ref"] = 1e-6
    win.p.item(r.id).aim = "track"
    t.tabs.set(2)
    t.run()
    wait(win)
    return t


def test_playback_slows_down_for_the_action_and_loops(win):                # noqa: F811
    from rcsrange import simulate
    t = scene(win)
    acts = simulate.actions(t.p, t.result())
    hits = [x for x in acts if x["kind"] == "hit"]
    assert hits and any(x["kind"] == "shot" for x in acts) and "hits" in hits[0]["text"]
    assert t.queue.parts and all(any(a <= x["t"] <= b for a, b in t.strips.slow) for x in acts)
    a = t.queue.parts[0].a
    t.set_rate(1000)
    t.t = max(a - 100, 0.0)
    lead = (a - t.t) / 1000
    assert t.advance(lead + .5) == pytest.approx(a + .5, abs=1e-6)         # real time, though one frame could jump over it all
    t.slow_w.setValue(.5)
    assert t.advance(lead + .5) == pytest.approx(a + .25, abs=1e-6)
    t.set_rate(.1)
    t.t = a
    assert t.advance(1) == pytest.approx(a + .1)                           # already slower: left alone
    t.slow_b.setChecked(False)
    assert not t.queue.parts and not t.strips.slow and not t.zoom_b.isEnabled()
    # the loop: ends at the handle, played over and over
    t.set_time(4)
    t.mark_end(0)
    t.set_time(5)
    t.mark_end(1)
    assert t.strips.loop == (4, 5) and t.strips.looping and t.loop_b.isChecked()
    t.set_rate(4)
    t.set_time(20)
    t.toggle_play()
    assert t.t == 4
    seen = []
    for _ in range(20):
        spin(.05)
        seen.append(t.t)
    assert t.playing and min(seen) >= 4 and max(seen) < 5 and (np.diff(seen) < 0).any()
    t.toggle_play()
    s = t.get_state()
    t.set_loop(False)
    assert t.strips.loop == (4, 5) and not t.strips.looping                # switched off, the marks stay
    t.set_state(s)
    spin(.1)
    assert t.strips.looping and t.strips.loop == (4, 5) and not t.slow_b.isChecked()
