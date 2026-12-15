"""Sweeps of the echo: over frequency, over frequency and angle, with separate directions, and by part of the model."""
from __future__ import annotations

import numpy as np

from . import limits
from .const import C0
from .physics import SEAWATER_DENSITY, band_emission
from .project import need_waterproof
from .rcs import Body, direction, scatter, unit
from .simulate import Cancelled
from .stack import flat_response, gather, sound_response

RAYS = 20_000


def _setup(p, model_id, sonar):
    """Prepare the unchanged model; legacy control-surface angles are ignored."""
    m = p.flown(model_id)
    if m is None:
        raise ValueError("Choose a model first")
    if sonar:
        need_waterproof(p, m)
    return m, Body.of(m), (SEAWATER_DENSITY, p.sound_speed()) if sonar else None


def _call(p, body, f, to_tx, to_rx, pol, water, tick, rays=RAYS, **k):
    return scatter(body, f, to_tx, to_rx, pol=pol, water=water, mats=p.mats(), edges=p.calc["edges"], bounces=p.calc["bounces"],
                   progress=tick, max_rays=rays, gpu=p.use_gpu(), **k)


def _ticker(progress, stop, parts):
    def part(i):
        def tick(x):
            if stop and stop():
                raise Cancelled
            limits.breathe(stop)                       # slower while the computer is past 85% busy
            if progress:
                progress(min(.99, (i + x) / parts))
        return tick
    return part


def over_frequency(p, model_id, freqs, az, elevation=0.0, sonar=False, pol="V", progress=None, stop=None):
    """Echo area (frequencies, angles)."""
    m, body, water = _setup(p, model_id, sonar)
    d, part, out, warn = direction(np.asarray(az, float), elevation), _ticker(progress, stop, len(freqs)), [], set()
    for i, f in enumerate(freqs):
        r = _call(p, body, f, d, None, pol, water, part(i))
        out.append(r.sigma)
        warn |= set(r.warnings)
    return dict(model=m.name, freqs=np.asarray(freqs, float), az=np.asarray(az, float), sigma=np.array(out), elevation=elevation,
                sonar=sonar, pol=pol, warnings=gather(warn))


def two_places(p, model_id, f, tx, rx_az, rx_el, sonar=False, pol="V", pol_rx=None, progress=None, stop=None):
    """Echo area toward receivers at rx_az, rx_el degrees, for an emitter at tx = (azimuth, elevation)."""
    m, body, water = _setup(p, model_id, sonar)
    u = direction(np.asarray(rx_az, float), rx_el)
    r = _call(p, body, f, np.broadcast_to(direction(*tx), u.shape), u, pol, water, _ticker(progress, stop, 1)(0), pol_rx=pol_rx)
    return dict(model=m.name, freq=f, tx=list(tx), az=np.asarray(rx_az, float), sigma=r.sigma, sonar=sonar, pol=pol, warnings=r.warnings)


def cosine_map(p, model_id, f, tx, n=41, sonar=False, pol="V", behind=False, progress=None, stop=None):
    """Echo area over half of all directions, on an even grid of direction cosines.

    The centre is the way back to the emitter, or with behind the way the signal was going. The axes run to
    the right and up as seen from the emitter. Grid points outside the circle are NaN.
    """
    m, body, water = _setup(p, model_id, sonar)
    d = direction(*tx)
    right = np.cross([0, 0, 1.0], d)
    right = unit(right) if np.linalg.norm(right) > 1e-9 else np.array([0, 1.0, 0])
    up = np.cross(d, right)
    g = np.linspace(-1, 1, n)
    a, b = np.meshgrid(g, g, indexing="ij")
    ok = a ** 2 + b ** 2 < .999
    w = np.sqrt(1 - a[ok] ** 2 - b[ok] ** 2) * (-1 if behind else 1)
    u = a[ok][:, None] * right + b[ok][:, None] * up + w[:, None] * d
    r = _call(p, body, f, np.broadcast_to(d, u.shape), unit(u), pol, water, _ticker(progress, stop, 1)(0), rays=8000)
    s = np.full((n, n), np.nan)
    s[ok] = r.sigma
    return dict(model=m.name, freq=f, tx=list(tx), axis=g, sigma=s, sonar=sonar, pol=pol, behind=behind, warnings=r.warnings)


def parts(p, model_id, f, tx, rx=None, sonar=False, pol="V", progress=None, stop=None):
    """What each face and each sharp edge adds to the echo in one direction, as a share of the whole field."""
    m, body, water = _setup(p, model_id, sonar)
    r = _call(p, body, f, direction(*tx), None if rx is None else direction(*rx), pol, water, _ticker(progress, stop, 1)(0), rays=40_000)
    e = r.edge_share
    return dict(model=m.name, freq=f, tx=list(tx), sigma=float(r.sigma[0]), faces=r.face_share,
                edges=np.zeros(0) if e is None else e, ends=np.stack([body.edges["a"], body.edges["b"]], 1), sonar=sonar, warnings=r.warnings)


def stack_curves(p, stack, freqs=None, angles=None, f=10e9, theta=0.0, sonar=False):
    """Reflected, transmitted and absorbed power of a level stack against frequency or angle.

    Returns dict(x, names, curves {name: values}, warnings). For sonar only the reflected part is known.
    """
    warn, rows = set(), []
    x = np.asarray(freqs if freqs is not None else angles, float)
    for v in x:
        ff, th = (v, np.radians(theta)) if freqs is not None else (f, np.radians(min(v, 89.9)))
        if sonar:
            r, w = sound_response(stack, ff, th, SEAWATER_DENSITY, p.sound_speed(), p.mats())
            rows.append([float(np.abs(r) ** 2)])
        else:
            o = flat_response(stack, ff, th, p.mats())
            w = o["warnings"]
            rows.append([float(o[k][j]) for k in "RTA" for j in (0, 1)])
        warn |= set(w)
    names = ["Reflected"] if sonar else [f"{a}, {b}" for a in ("Reflected", "Transmitted", "Absorbed") for b in ("TE", "TM")]
    return dict(x=x, curves=dict(zip(names, np.array(rows).T)), warnings=gather(warn))


def infrared(p, model_id, f, tx, density=1.0, band=(8.0, 14.0), air=293.15):
    """Warming and extra infrared of every face, for a radar that has lit the model long enough to settle."""
    from .heat import faces
    from .report import surface_emissivity
    m = p.model(model_id)
    rise = faces(Body.of(m), m.stacks, f, direction(*tx), density, p.mats())
    out, lack = np.full(len(rise), np.nan), set()
    for i in np.unique(m.face_stack):
        s = m.face_stack == i
        e = surface_emissivity(m.stacks[i], p.mats())
        if e is None:
            lack.add(m.stacks[i].name)
            continue
        t = np.linspace(0, max(float(rise[s].max()), 1e-9), 33)
        out[s] = np.interp(rise[s], t, [band_emission(air + x, *band, emissivity=e[0]) for x in t]) - band_emission(air, *band, emissivity=e[0])
    return dict(rise=rise, extra=out, missing=sorted(lack), density=density, band=list(band), tx=list(tx), freq=f)


__all__ = ["over_frequency", "two_places", "cosine_map", "parts", "stack_curves", "infrared", "C0"]
