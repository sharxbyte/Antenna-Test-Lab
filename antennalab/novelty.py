"""A joke, not engineering and not cooking advice: how long a radio wave would take to cook a chicken.

Two cases. In an oven, the magnetron's power goes into the bird with an assumed share absorbed. In the open, the
bird sits at a distance from an antenna and catches only the power density times its own cross-section: the point
of the joke is how harmless a far antenna is, which is the same arithmetic as the exposure check.

Energy to heat: m c ΔT, from fridge temperature to the USDA safe minimum for poultry, 165 °F (74 °C), checked with
a thermometer (USDA FSIS, "Safe Minimum Internal Temperature Chart"). The specific heat of raw chicken and the
share an oven puts into food are estimates, stated below; nothing here is a measured material value.
"""
from __future__ import annotations

import math

LB = .45359237                                # kg in a pound, exact by definition
START_C, DONE_C = 4.0, 74.0                   # fridge, and USDA's 165 °F for poultry
HEAT = 3300.0                                 # J/(kg K). Estimate: lean meat is about 70 % water (4186 J/kg K) and the rest near 1500; 0.7*4186 + 0.3*1500 = 3380, rounded down
OVEN_SHARE = .6                               # Estimate: share of the rated oven power that ends up in the food; rated output is already after the magnetron's own loss
DENSITY = 1050.0                              # kg/m3. Estimate: meat is a little denser than water
NOTE = ("A joke, not engineering and not cooking advice. Cook poultry until a food thermometer reads 165 °F (74 °C) in the thickest part (USDA). "
        "The heat capacity of chicken and the oven's efficiency are rough estimates.")
BANDS = [("915 MHz (industrial ovens)", 915e6), ("2.45 GHz (kitchen ovens)", 2.45e9), ("5.8 GHz", 5.8e9)]


def joules(kg):
    return kg * HEAT * (DONE_C - START_C)


def oven_seconds(kg, watts, share=OVEN_SHARE):
    """Time in a microwave oven of `watts` rated output."""
    return joules(kg) / (watts * share)


def cross_section(kg):
    """Area the bird shows to a wave, m2: a sphere of the same volume. A sphere is the generous shape: it catches the most for its mass."""
    r = (3 * kg / DENSITY / (4 * math.pi)) ** (1 / 3)
    return math.pi * r * r


def open_air_seconds(kg, watts, gain_dbi, metres, absorbed=.5):
    """Time at `metres` in the main beam of an antenna fed `watts`. Power density P G / (4 pi d^2) over the bird's
    cross-section, half of it absorbed (estimate), ignoring the heat the bird loses meanwhile (which, at a distance, is all of it)."""
    s = watts * 10 ** (gain_dbi / 10) / (4 * math.pi * metres ** 2)
    return joules(kg) / (s * cross_section(kg) * absorbed), s


def words(seconds):
    """A time in the largest unit that keeps it readable."""
    for n, k in (("years", 365.25 * 86400), ("days", 86400), ("hours", 3600), ("minutes", 60)):
        if seconds >= 2 * k:
            return f"{seconds / k:,.1f} {n}"
    return f"{seconds:,.0f} seconds"
