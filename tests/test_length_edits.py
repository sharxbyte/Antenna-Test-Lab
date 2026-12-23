"""Changing lengths in the Antenna design tab (user report of 2026-12-22), and the direction arrow kept apart from the antenna."""
import numpy as np
import pytest

from antennalab import params
from antennalab.antennas import Design

from tests.test_window import win  # noqa: F401  (the same window fixture)


@pytest.mark.parametrize("text, metres", [("105 in", 2.667), ("105 In", 2.667), ("105 inches", 2.667), ('105"', 2.667), ("8.75 ft", 2.667),
                                          ("8 feet", 2.4384), ("8' 9\"", 2.667), ("8 ft 9 in", 2.667), ("2.7 meters", 2.7), ("2.7 M", 2.7),
                                          ("270 centimetres", 2.7), ("5 in + 1 ft", .4318)])
def test_lengths_people_write(text, metres):
    assert params.evaluate(text) == pytest.approx(metres, rel=1e-6)


def test_own_wire_with_steps_can_be_lengthened():
    d = Design.new("phased_yagi", 28.5e6).to_own()
    assert d.rows[0][9].split(";")[-1].strip().startswith(":")       # the tip step takes up the rest
    half = d.model().wires[0].length() / 2
    d.rows[0][5] = f"{d.rows[0][5]} + 0.2 m"                           # one end out by 20 cm
    w = d.model().wires[0]
    assert w.length() / 2 == pytest.approx(half + .1)
    assert sum(a for a, _ in w.taper) == pytest.approx(half + .1)
    d.rows[0][2], d.rows[0][5] = "-0.5", "0.5"                         # half of it shorter than the inner tubes: said so
    with pytest.raises(ValueError, match="inner steps are longer"):
        d.model()


def _box(tab, k):
    from antennalab.ui.common import Formula
    return next(f for f in tab.panel.findChildren(Formula) if f.text() == tab.p.design.params[k])


def _type(app, w, f, text):
    from antennalab.check import spin
    f.setFocus()
    f.setText(text)
    f.editingFinished.emit()
    spin(app, w)


def test_sizes_box_takes_its_unit_and_refuses_aloud(win):
    from antennalab.check import spin
    app, w = win
    tab = w.pages[0]
    w.tabs.set(0)
    spin(app, w)
    assert tab.p.design.kind == "phased_yagi"
    before = tab.model.extent()[1][1]
    f = _box(tab, "len1")
    _type(app, w, f, "220")                                            # a bare number in a box that showed inches
    assert tab.p.design.params["len1"] == "220 in" and f.text() == "220 in"
    assert tab.model.extent()[1][1] == pytest.approx(110 * .0254)      # the whole element, end to end
    assert tab.model.extent()[1][1] > before
    f = _box(tab, "len1")
    _type(app, w, f, "60 in")                                          # shorter than the centre and middle tubes
    assert tab.p.design.params["len1"] == "220 in"
    assert "Not used" in w.status.text() and "longer than the element" in w.status.text()
    assert "border-color" in f.styleSheet()                            # the box is marked
    _type(app, w, f, "210 inches")                                     # a spelled-out unit
    assert tab.p.design.params["len1"] == "210 inches"
    assert tab.model.extent()[1][1] == pytest.approx(105 * .0254)


def test_arrow_is_apart_from_every_wire(win):
    from antennalab.check import spin
    app, w = win
    tab = w.pages[0]
    w.tabs.set(0)
    spin(app, w)
    a = tab.view.actors["strongest"]
    assert "beam" not in tab.view.actors
    lo, hi = np.array(a.GetBounds()).reshape(3, 2).T
    P = np.array([q for x in tab.model.wires for q in (x.a, x.b)], float)
    size = float(np.linalg.norm(np.ptp(P, axis=0)))
    assert np.linalg.norm(hi - lo) < .35 * size                        # small beside the antenna
    gap = np.maximum(lo - P.max(axis=0), P.min(axis=0) - hi)           # per axis, from the wires' box to the arrow's box
    assert gap.max() > .05 * size                                      # clear of the wires on at least one axis
    assert tab.view.actors["strongest_text"].GetInput() == "Strongest direction"
