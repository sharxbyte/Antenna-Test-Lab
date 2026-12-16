"""The crash of an aircraft that has been killed (ROADMAP step 3).

From the moment it is killed the aircraft leaves its route, keeps the velocity it had, and falls under gravity and
quadratic drag until it hits the surface. Horizontal speed bleeds away through the same drag, so the descent tends to the
terminal speed sqrt(2 m g / (rho Cd A)).

Estimation rules (the game has no published figure for a model on this range; shown to the user as estimates):
  mass: the model's own structure mass (flight.mass_parts) when it has faces, else FALLBACK_KG.
  area: the area the airflow meets when the aircraft crashes, half of the summed face area projected onto the ground plane.
  Cd:   TUMBLE_CD = 1.0, a tumbling bluff body (Hoerner, Fluid-Dynamic Drag, ch. 3: 0.8 to 1.2 for irregular bodies).
Air density is the ISA troposphere (ICAO Doc 7488), exponential above 11 km.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

G = 9.80665
TUMBLE_CD = 1.0
FALLBACK_KG = 1000.0
RHO0, T0, LAPSE, P0 = 1.225, 288.15, 0.0065, 101325.0
RHO11, H11, SCALE = 0.3639, 11000.0, 6341.6      # density at 11 km, and the isothermal scale height above it


def density(z):
    """Air density in kg/m3 at z m above the sea."""
    z = np.maximum(np.asarray(z, float), 0.0)
    low = RHO0 * (1 - LAPSE * z / T0) ** 4.2559
    return np.where(z <= H11, low, RHO11 * np.exp(-(z - H11) / SCALE))


def terminal_speed(mass, area, cd=TUMBLE_CD, z=0.0):
    """m/s, the speed at which drag balances weight at height z."""
    return float(np.sqrt(2 * mass * G / (density(z) * cd * area)))


def estimate(m):
    """(mass kg, area m2, notes) for a model, by the rules above. The notes say what was estimated."""
    from . import flight
    notes = [f"drag coefficient {TUMBLE_CD:g} is an estimate for a tumbling body"]
    try:
        _, kg, _ = flight.mass_parts(m)
        mass = float(kg.sum())
    except Exception:                                  # a model with no faces has no parts
        mass = 0.0
    if mass <= 0:
        mass = FALLBACK_KG
        notes.append(f"no mass for the model: {FALLBACK_KG:g} kg assumed")
    else:
        notes.append("mass is estimated from the model's structure")
    n, a = m.mesh().face_normals, m.mesh().area_faces
    area = float(np.sum(a * np.abs(n[:, 2])) / 2) or 1.0
    notes.append("reference area is estimated from the model's shape")
    return mass, area, notes


@dataclass
class Crash:
    t: np.ndarray                  # s, absolute times
    X: np.ndarray                  # (n, 3) positions
    V: np.ndarray                  # (n, 3) velocities
    impact: float                  # time the aircraft hit the surface
    at: np.ndarray                 # where
    terminal: float                # m/s terminal speed at the impact height


def crash(t0, x0, v0, mass, area, surface, cd=TUMBLE_CD, dt=0.05, limit=3600.0):
    """Crash from position x0 (3,) with velocity v0 (3,) at time t0 until z <= surface(x, y). Semi-implicit steps of dt s.

    Returns a Crash. Raises ValueError when the surface is not reached within `limit` s.
    """
    x, v, t = np.array(x0, float), np.array(v0, float), float(t0)
    T, X, V = [t], [x.copy()], [v.copy()]
    k = cd * area / (2 * mass)
    while True:
        if t - t0 > limit:
            raise ValueError("the aircraft does not reach the surface")
        a = np.array([0.0, 0.0, -G]) - k * density(x[2]) * np.linalg.norm(v) * v
        v = v + a * dt
        nx = x + v * dt
        g = float(surface(nx[0], nx[1]))
        if nx[2] <= g:
            f = (x[2] - g) / max(x[2] - nx[2], 1e-12)          # fraction of the step to the surface
            f = min(max(f, 0.0), 1.0)
            at = x + f * (nx - x)
            at[2] = g
            T.append(t + f * dt)
            X.append(at)
            V.append(v.copy())
            return Crash(np.array(T), np.array(X), np.array(V), T[-1], at, terminal_speed(mass, area, cd, g))
        x, t = nx, t + dt
        T.append(t)
        X.append(x.copy())
        V.append(v.copy())
