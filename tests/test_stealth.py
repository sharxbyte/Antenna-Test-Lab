"""The stealth scale: published levels, the full-size rule for scaled models, and the range rule."""
import numpy as np
import pytest

from rcsrange import openings, stealth
from rcsrange.model import new_shape
from rcsrange.rcs import Body, direction, scatter
from rcsrange.sphere import thresholds


def test_levels_come_from_sourced_rows():
    levels = stealth.levels()
    assert [x[1] for x in levels] == sorted(x[1] for x in levels)
    band = next(x for x in levels if x[3] == "stealth")
    assert (band[1], band[2]) == (-40.0, -30.0)
    assert next(x for x in levels if x[3] == "limit")[1] == -30.0
    small = next(x for x in levels if x[0] == "Small combat aircraft")
    assert small[1:3] == pytest.approx((10 * np.log10(2), 10 * np.log10(3)), abs=.05)       # 2–3 m² on the page
    for r in thresholds():
        if r["confidence"] in ("typical", "estimate"):
            assert r["source_url"] and r["note"]


def test_range_goes_with_the_fourth_root():
    assert stealth.range_share(1e-3) == pytest.approx(.178, abs=.001)
    assert stealth.range_share(1e-4) == pytest.approx(.1)


def test_scaled_metal_ball_reads_true_at_full_size():
    """A ball shrunk by k and lit at f echoes like the full ball at f × k, times k²."""
    ball = new_shape(1, "Sphere", radius=.2)
    k, f = 2.5, 3e9
    d = direction(np.arange(0, 360, 20), 10)
    small = scatter(Body.of(openings.scaled(ball, k)), f, d).sigma
    full, at = stealth.full_size(small, k, f)
    same = scatter(Body.of(ball), at, d).sigma
    assert stealth.db(full.mean()) == pytest.approx(stealth.db(same.mean()), abs=.1)
    assert stealth.db(full.mean()) == pytest.approx(stealth.db(stealth.metal_ball(.4)), abs=1.0)


def test_verdict_words():
    assert stealth.verdict(1e-5).startswith("Effective stealth: at or below")
    assert stealth.verdict(10 ** -3.5).startswith("Effective stealth: within")
    assert stealth.verdict(1e-2).startswith("Not stealthy")
    assert "small combat aircraft" in stealth.verdict(2.5)
    assert "10% of the range" in stealth.verdict(1e-4)
