"""One-port Touchstone files (.s1p): the match of an antenna against frequency, as every network analyser saves it."""
from __future__ import annotations

from pathlib import Path

import numpy as np

UNITS = {"HZ": 1.0, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}


def gamma(z, z0=50.0):
    return (np.asarray(z) - z0) / (np.asarray(z) + z0)


def impedance(g, z0=50.0):
    g = np.asarray(g, complex)
    return z0 * (1 + g) / np.where(abs(1 - g) < 1e-9, 1e-9, 1 - g)


def write(path, f, z, z0=50.0, note="Antenna Test Lab"):
    g = gamma(z, z0)
    with open(path, "w", encoding="ascii", errors="replace") as t:
        t.write(f"! {note}\n# HZ S RI R {z0:g}\n" + "".join(f"{a:.0f} {b.real:.8f} {b.imag:.8f}\n" for a, b in zip(f, g)))


def read(path):
    """(frequencies in Hz, impedances in ohm, reference ohm) of the first port of a Touchstone file."""
    unit, kind, form, ref, rows = 1e9, "S", "MA", 50.0, []
    for line in Path(path).read_text(encoding="latin-1").splitlines():
        line = line.split("!")[0].strip()
        if not line or line.startswith("["):
            continue
        if line.startswith("#"):
            p = line[1:].upper().split()
            for i, x in enumerate(p):
                if x in UNITS:
                    unit = UNITS[x]
                elif x in ("S", "Z", "Y", "G", "H"):
                    kind = x
                elif x in ("RI", "MA", "DB"):
                    form = x
                elif x == "R" and i + 1 < len(p):
                    ref = float(p[i + 1])
            continue
        try:
            v = [float(x) for x in line.replace(",", " ").split()]
        except ValueError:
            raise ValueError(f"{Path(path).name}: a line does not hold numbers: {line[:40]}") from None
        if len(v) >= 3:
            rows.append(v[:3])
    if not rows:
        raise ValueError(f"{Path(path).name} holds no measurements")
    q = np.array(rows)
    q = q[np.argsort(q[:, 0], kind="stable")]
    v = q[:, 1] + 1j * q[:, 2] if form == "RI" else (q[:, 1] if form == "MA" else 10 ** (q[:, 1] / 20)) * np.exp(1j * np.radians(q[:, 2]))
    if kind == "S":
        z = impedance(v, ref)
    elif kind == "Z":
        z = v * ref
    else:
        raise ValueError(f"{Path(path).name} holds {kind} parameters; S and Z are read")
    return q[:, 0] * unit, z, ref
