"""A design as something to build from: its tubes and wires as solids (STEP, STL), its centre lines as a drawing (DXF), and the
views and dimensions a drawing of it shows.

Lengths in the files are millimetres. Each tube of a stepped element is its own cylinder, as long as the part that shows: the
overlap inside the next tube and the clamps are not drawn, so cut lists add them by hand.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Tube:
    a: np.ndarray                 # m, after the design is turned and lifted
    b: np.ndarray
    r: float                      # m
    name: str
    material: str
    kind: str = "wire"            # wire, or boom (holds the elements, not part of the radio model)


def tubes(design, placed=True):
    """Every straight piece of metal of a design: one per wire, or one per step of a stepped tube."""
    m = design.model(placed)
    out = []
    for w in m.wires:
        a, b = np.array(w.a, float), np.array(w.b, float)
        L = float(np.linalg.norm(b - a))
        if L <= 0:
            continue
        u = (b - a) / L
        if not w.taper:
            out.append(Tube(a, b, float(w.r), w.name, w.material))
            continue
        if w.one_side:                                  # half of an element: its steps run from a outwards (the inset is already cut off)
            at, steps = 0.0, list(w.taper)
            for k, (s, r) in enumerate(steps):
                s = L - at if k == len(steps) - 1 else min(float(s), L - at)
                if s > 0:
                    out.append(Tube(a + u * at, a + u * (at + s), float(r), f"{w.name}, tube {k + 1}", w.material))
                    at += s
            continue
        mid, at = (a + b) / 2, 0.0                      # steps from the middle out, the same both ways
        for k, (s, r) in enumerate(w.taper):
            s = L / 2 - at if k == len(w.taper) - 1 else min(float(s), L / 2 - at)
            if s <= 0:
                continue
            if k == 0:
                out.append(Tube(mid - u * s, mid + u * s, float(r), f"{w.name}, centre tube", w.material))
            else:
                for side, sign in (("left", -1), ("right", 1)):
                    p, q = mid + sign * u * at, mid + sign * u * (at + s)
                    out.append(Tube(p, q, float(r), f"{w.name}, tube {k + 1} {side}", w.material))
            at += s
    for a, b, r in m.boom:
        out.append(Tube(np.array(a, float), np.array(b, float), float(r), "Boom", "", "boom"))
    return out


def shape(design, boom=True):
    """The design's metal as OpenCascade solids in millimetres, each tube its own solid in one compound."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    from . import cad
    solids = []
    for t in tubes(design):
        if t.kind == "boom" and not boom:
            continue
        a, b = t.a * 1000, t.b * 1000
        d = b - a
        L = float(np.linalg.norm(d))
        if L < 1e-6 or t.r <= 0:
            continue
        ax = gp_Ax2(gp_Pnt(*map(float, a)), gp_Dir(*map(float, d / L)))
        solids.append(BRepPrimAPI_MakeCylinder(ax, t.r * 1000, L).Shape())
    if not solids:
        raise ValueError("The design has no wires to export")
    return cad.together(solids)


def write_step(design, path, boom=True):
    from . import cad
    cad.write(shape(design, boom), path)


def write_stl(design, path, boom=True):
    from . import sketch
    sketch.save_stl(shape(design, boom), path)


def write_dxf(design, path):
    """Centre lines of every tube in 3D, in millimetres, one layer per material, as an AutoCAD R12 DXF (read by every CAD
    program). The tube's diameter is in its layer name and as a text at its middle."""
    out = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for t in tubes(design):
        layer = _layer(t)
        a, b = t.a * 1000, t.b * 1000
        out += ["0", "LINE", "8", layer] + [x for k, v in zip((10, 20, 30), a) for x in (str(k), f"{v:.4f}")] + \
               [x for k, v in zip((11, 21, 31), b) for x in (str(k), f"{v:.4f}")]
        m = (a + b) / 2
        out += ["0", "TEXT", "8", layer, "10", f"{m[0]:.4f}", "20", f"{m[1]:.4f}", "30", f"{m[2]:.4f}", "40", f"{max(t.r * 2000, 5):.3f}",
                "1", f"{t.name}: {np.linalg.norm(b - a):.1f} long, {t.r * 2000:.2f} across"]
    out += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii", errors="replace", newline="\r\n") as f:
        f.write("\n".join(out) + "\n")


def _layer(t):
    name = (t.material or t.kind or "metal").upper()
    return "".join(c if c.isalnum() else "_" for c in name)[:31] + f"_D{t.r * 2000:.1f}".replace(".", "_")


# ------------------------------------------------------------------ views for a drawing

VIEWS = {"top": (0, 1), "side": (0, 2), "front": (1, 2)}       # which model axes run across and up the page


def outline(design, view):
    """[(p, q, radius, name)] of the tubes seen from one side, in m: p and q are 2D points on the page's axes."""
    i, j = VIEWS[view]
    return [((float(t.a[i]), float(t.a[j])), (float(t.b[i]), float(t.b[j])), t.r, t.name) for t in tubes(design, False)]


def dimensions(design):
    """Lengths worth a dimension line on the top view: each wire end to end, and the spacing of the elements along x.
    [(p, q, text-free length in m, kind)] with kind 'length' or 'spacing'."""
    m = design.model(False)
    dims = []
    xs = []
    for w in m.wires:
        a, b = np.array(w.a, float), np.array(w.b, float)
        if np.linalg.norm(b - a) <= 0:
            continue
        dims.append(((a[0], a[1]), (b[0], b[1]), float(np.linalg.norm((b - a)[:2])), "length"))
        if abs(b[1] - a[1]) > 3 * abs(b[0] - a[0]):        # crosses the boom: an element
            xs.append((a[0] + b[0]) / 2)
    xs = sorted({round(x, 6) for x in xs})
    for p, q in zip(xs, xs[1:]):
        dims.append(((p, 0.0), (q, 0.0), q - p, "spacing"))
    return dims
