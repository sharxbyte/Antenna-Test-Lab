"""The field round one antenna as a field strength meter carried round it would find it: at any distance, near or far."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import fields
from .const import C0, ETA0


def source(result, grounded, height=0.0, mirror=False, name="Antenna"):
    """The antenna's currents; over ground (or with mirror) also their image in level, perfectly reflecting ground. height lifts an
    antenna solved in free space."""
    s = fields.Source.of(result, (0, 0, 0.0 if grounded else height), name=name)
    if grounded or mirror:
        im = s.mirrored(np.zeros(3), np.array([0, 0, 1.0]))
        s = fields.Source(np.r_[s.pos, im.pos], np.r_[s.dl, -im.dl], s.freq, s.name, s.size)
    return s


def regions(size, f):
    """(end of the reactive near field, start of the far field) in metres from the antenna, for its largest size. The near field
    ends at the larger of wavelength / 2 pi and 0.62 sqrt(D^3 / wavelength); the far field starts at the larger of 2 D^2 /
    wavelength and two waves (C. A. Balanis, Antenna Theory, section 2.2; the two waves are for small antennas)."""
    lam = C0 / f
    near = max(lam / (2 * np.pi), .62 * np.sqrt(size ** 3 / lam))
    return float(near), float(max(2 * size * size / lam, 2 * lam, 1.5 * near))


@dataclass
class Shell:
    """Field strengths over a sphere. e: V/m and h: A/m, RMS; s: W/m2 outwards."""
    name: str
    radius: float
    theta: np.ndarray                        # degrees from straight up
    phi: np.ndarray
    e: np.ndarray                            # (theta, phi)
    h: np.ndarray
    s: np.ndarray

    def of(self, what):
        return dict(E=self.e, H=self.h, S=np.maximum(self.s, 0))[what]

    def level(self, what):
        """dB below the strongest direction."""
        v = self.of(what)
        k = 10 if what == "S" else 20
        return k * np.log10(np.maximum(v, 1e-30) / max(v.max(), 1e-30))


def directions(step, half=False):
    t, p = np.arange(0, (90 if half else 180) + step / 2, step), np.arange(0, 360 + step / 2, step)
    T, F = np.radians(t)[:, None], np.radians(p)[None]
    return t, p, np.stack([np.sin(T) * np.cos(F), np.sin(T) * np.sin(F), np.cos(T) * np.ones_like(F)], -1)


def shell(src, centre, radius, name="", step=5, half=False, progress=None, stop=None):
    t, p, u = directions(step, half)
    P = (np.asarray(centre, float) + u * radius).reshape(-1, 3)
    _, E, H = fields.parts(src, P, progress=progress, stop=stop)[0]
    S = .5 * np.cross(E, H.conj()).real
    m = len(t), len(p)
    return Shell(name, float(radius), t, p, np.sqrt((abs(E) ** 2).sum(1) / 2).reshape(m), np.sqrt((abs(H) ** 2).sum(1) / 2).reshape(m), (S * u.reshape(-1, 3)).sum(1).reshape(m))


def aperture(gain_dbi, f):
    """m2 a receiving antenna takes from a passing wave in a direction of this gain: the same pattern as for sending, by reciprocity."""
    return 10 ** (np.asarray(gain_dbi, float) / 10) * (C0 / f) ** 2 / (4 * np.pi)


def received(field_v_m, gain_dbi, f):
    """dBm into a matched load from a wave of this strength (V/m RMS)."""
    return 10 * np.log10(np.maximum(np.asarray(field_v_m) ** 2 / ETA0 * aperture(gain_dbi, f) * 1000, 1e-30))


def dbuv(v_m):
    """V/m as a field strength meter shows it: dB over one microvolt in a metre."""
    return 20 * np.log10(np.maximum(v_m, 1e-30) * 1e6)


REGIONS = ("Reactive near field", "Intermediate (radiating near) field", "Far field")


def three(src, centre, size, step=10, half=False, progress=None, stop=None):
    """[Shell] for the three regions a field strength meter walked outwards would meet: inside the reactive near field (at
    0.7 of its end, but never closer than 0.6 of the antenna's size, where the meter would touch the wires), in the middle of
    the intermediate field (geometric mean of its two ends) and in the far field (1.5 times its start)."""
    near, far = regions(size, src.freq)
    radii = (max(.7 * near, .6 * size), float(np.sqrt(near * far)), 1.5 * far)
    out = []
    for k, (n, r) in enumerate(zip(REGIONS, radii)):
        out.append(shell(src, centre, r, n, step, half, (lambda x, k=k: progress((k + x) / 3)) if progress else None, stop))
    return out


def directivity(sh):
    """Directivity in dBi by direction from a shell's outward power: 4 pi r^2 S over the power through the whole shell
    (through the upper half only, for a shell over ground). Losses in the antenna are not in it: it is not gain."""
    t, p = np.radians(sh.theta), np.radians(sh.phi)
    S = np.maximum(sh.s, 0)
    total = float(np.trapezoid(np.trapezoid(S * np.sin(t)[:, None], p, axis=1), t)) * sh.radius ** 2
    return 10 * np.log10(np.maximum(4 * np.pi * sh.radius ** 2 * S / max(total, 1e-300), 1e-30))
