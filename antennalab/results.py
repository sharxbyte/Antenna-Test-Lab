"""Answers that tabs share and users exchange: antenna patterns, field shells, safety distances and coverage, in one
.antresult file (a zip of JSON and NumPy arrays). Also measured patterns as CSV."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np

from .nec import Result

SUFFIX = ".antresult"
FORMAT = 1


def _pack(x, arrays):
    if isinstance(x, np.ndarray):
        arrays.append(x)
        return {"__array__": len(arrays) - 1}
    if isinstance(x, np.generic):
        x = x.item()
    if isinstance(x, complex):
        return {"__complex__": [x.real, x.imag]}
    if isinstance(x, Result):
        return {"__result__": _pack(dict(x.__dict__), arrays)}
    if hasattr(x, "__dataclass_fields__"):
        return _pack(dict(x.__dict__), arrays)
    if isinstance(x, dict):
        return {str(k): _pack(v, arrays) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_pack(v, arrays) for v in x]
    if x is None or isinstance(x, (bool, int, float, str)):
        return x
    raise TypeError(f"{type(x).__name__} cannot be saved")


def _open(x, arrays):
    if isinstance(x, list):
        return [_open(v, arrays) for v in x]
    if not isinstance(x, dict):
        return x
    if "__array__" in x:
        return arrays[f"a{x['__array__']}"]
    if "__complex__" in x:
        return complex(*x["__complex__"])
    if "__result__" in x:
        q = _open(x["__result__"], arrays)
        return Result(**{k: v for k, v in q.items() if k in Result.__dataclass_fields__})
    return {k: _open(v, arrays) for k, v in x.items()}


def save(path, **what):
    """what: any of name, pattern (nec.Result), shells, safety, coverage, links, design (dict)."""
    arrays, path = [], Path(path)
    d = _pack(dict(format=FORMAT, **{k: v for k, v in what.items() if v is not None}), arrays)
    b = io.BytesIO()
    np.savez_compressed(b, **{f"a{i}": a for i, a in enumerate(arrays)})
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("result.json", json.dumps(d))
        z.writestr("arrays.npz", b.getvalue())


def load(path):
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return dict(name=path.stem, pattern=pattern_csv(path))
    try:
        with zipfile.ZipFile(path) as z:
            d = json.loads(z.read("result.json"))
            a = np.load(io.BytesIO(z.read("arrays.npz")), allow_pickle=False)
            if d.get("format", 0) > FORMAT:
                raise ValueError("These results were made by a newer version of the program")
            return _open(d, a)
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError):
        raise ValueError(f"{path.name} does not hold results of Antenna Test Lab") from None


def pattern_csv(path, freq=0.0):
    """A pattern from a table of elevation, azimuth and gain in dBi (as this program saves it), on an even grid of angles."""
    try:
        q = np.genfromtxt(path, delimiter=",", skip_header=1)
    except ValueError as e:
        raise ValueError(f"{Path(path).name}: {e}") from None
    if q.ndim != 2 or q.shape[1] < 3 or not np.isfinite(q[:, :3]).all():
        raise ValueError(f"{Path(path).name} needs three columns: elevation in degrees, azimuth in degrees, gain in dBi")
    th, ph = np.unique(np.round(90 - q[:, 0], 6)), np.unique(np.round(q[:, 1], 6))
    if len(th) * len(ph) != len(q) or len(th) < 3 or len(ph) < 3 or th[0] != 0 or np.ptp(np.diff(th)) > 1e-3 or np.ptp(np.diff(ph)) > 1e-3 or ph[-1] - ph[0] < 359.9:
        raise ValueError("The table must hold every pair of angles once, in even steps from straight up, and all the way round (0 to 360 degrees)")
    i = np.lexsort((q[:, 1], -q[:, 0]))
    g = q[i, 2].reshape(len(th), len(ph))
    v = q[i, 3].reshape(g.shape) if q.shape[1] > 3 else g
    h = q[i, 4].reshape(g.shape) if q.shape[1] > 4 else np.full(g.shape, -99.0)
    e = np.zeros((0, 3))
    return Result(freq, np.array([50 + 0j]), 50.0, 1.0, e, e, np.zeros(0), np.zeros(0, int), np.zeros(0, complex), "free" if th[-1] > 91 else "real", th, ph, g, v, h, None, ["Read from a file"])
