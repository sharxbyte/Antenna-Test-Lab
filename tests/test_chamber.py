"""The virtual radar chamber: the field across the room and the power the layers take in."""
import numpy as np
import pytest

from rcsrange import chamber
from rcsrange.const import C0, ETA0
from rcsrange.materials import AIR, PEC
from rcsrange.model import Model
from rcsrange.stack import Layer, Stack

F10 = 10e9


def plate(stack, side=.5):
    h = side / 2
    V = np.array([[0, -h, -h], [0, h, -h], [0, h, h], [0, -h, h]], float)
    return Model(1, "Plate", V, np.array([[0, 1, 2], [0, 2, 3]]), face_stack=np.zeros(2, int), stacks=[stack])


def test_field_map_of_a_plate_follows_the_radar_equation():
    """Face on, a metal plate's echo back toward the emitter is 4 pi A^2 / lambda^2 (Knott, table 2.1); its density
    falls as sigma / (4 pi r^2), and behind it lies a shadow."""
    m = plate(Stack("Metal", base=PEC))
    r = chamber.field_map(m, m.stacks, F10, 0.0, (20, 20, 20), n=41)
    lam = C0 / F10
    assert r["sigma"][np.argmin(np.abs(r["sigma_az"]))] == pytest.approx(4 * np.pi * .25 ** 2 / lam ** 2, rel=.02)
    x, y = r["x"], r["y"]
    i, j = np.argmin(np.abs(x - 5)), np.argmin(np.abs(y))                # 5 m in front, on the line to the emitter
    want = 10 * np.log10(r["sigma"][np.argmin(np.abs(r["sigma_az"]))] / (4 * np.pi * x[i] ** 2))
    assert r["scattered"][i, j] == pytest.approx(want, abs=.5)
    k = np.argmin(np.abs(x + 5))
    assert r["shadow"][k, j] and not r["shadow"][i, j]                     # behind it, not in front
    assert np.isnan(r["level"][np.argmin(np.abs(x)), j])                   # no value at the model itself
    turned = chamber.field_map(m, m.stacks, F10, 30.0, (20, 20, 20), n=41)
    at = lambda a: turned["sigma"][np.argmin(np.abs(turned["sigma_az"] - a))]
    assert at(-60) > 100 * at(0) and at(-60) == pytest.approx(.75 * r["sigma"].max(), rel=.02)    # 60 degrees aside, 4 pi (A cos 30)^2 / lambda^2


def test_absorbed_power_of_metal_and_a_salisbury_screen():
    metal = plate(Stack("Metal", base=PEC))
    a = chamber.absorbed(metal, metal.stacks, F10, 0.0)
    assert a["reflected"] == pytest.approx(1) and a["absorbed"] == pytest.approx(0, abs=1e-12)
    screen = Stack("Salisbury", layers=[Layer(AIR, C0 / F10 / 4), Layer(AIR, 0, sheet_ohm=ETA0)])
    s = plate(screen)
    b = chamber.absorbed(s, s.stacks, F10, 0.0)
    assert b["absorbed"] == pytest.approx(1, abs=1e-6) and np.allclose(b["per_face"], 1, atol=1e-6)
    off = chamber.absorbed(s, s.stacks, F10, 40.0, "H")
    assert off["absorbed"] < b["absorbed"] and off["reflected"] + off["absorbed"] + off["through"] == pytest.approx(1)
    with pytest.raises(ValueError, match="No face"):
        chamber.absorbed(s, s.stacks, F10, 180.0)
