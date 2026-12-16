"""The program's self-check: one try of every part, for a build that has no test files beside it."""
from __future__ import annotations

import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np


def need(ok, text):
    if not ok:
        raise RuntimeError(text)


def solver():
    from . import nec
    from .antennas import Design
    r = nec.of(Design.new("dipole", 146e6))
    need(60 < r.z[0].real < 85, f"dipole {r.z[0]}")
    r = nec.of(Design.new("phased_yagi", 28.5e6))
    need(abs(r.z[0] - (53.1 + 2.1j)) < 2 and abs(nec.facts(r)["gain"] - 6.8) < .2, f"Yagi {r.z[0]}")


def solids():
    from . import cad, sketch
    s = sketch.Sketch()
    n = s.rectangle(-30, -20, 40, 25)
    for k, v in (("length", "100 mm"), ):
        s.rule(k, [("i", n[0])], v)
    s.rule("length", [("i", n[1])], "60 mm")
    need(s.solve()["ok"], "sketch")
    b = sketch.Body([s])
    b.add("extrude", distance="10 mm")
    shape, bad = b.build()
    need(not bad and abs(cad.volume(shape) - 60000) < 1, f"solid {bad}")
    with tempfile.TemporaryDirectory() as t:
        cad.write(shape, Path(t) / "a.step")
        sketch.imported(Path(t) / "a.step")
        sketch.save_stl(shape, Path(t) / "a.stl")


def lab():
    from . import fields, nec, shielding
    from .antennas import Design
    s = fields.Source.of(nec.of(Design.new("dipole", 146e6)))
    w = fields.Wall((2, -2), (2, 2), 3, -1.5, shielding.PRESETS[0])
    _, e, h = fields.parts(s, np.array([[5.0, 0, 0], [-5, 0, 0]]), [w])[0]
    need(np.isfinite(e).all() and np.isfinite(h).all(), "fields")


def links():
    from . import links as k
    from . import terrain
    r = k.receive(terrain.Site(), k.Transmitter(0, 0, 10, 146e6, 50), k.Receiver(), (5000, 0))
    need(-120 < r["dbm"] < -30, f"link {r['dbm']}")


def rest():
    from . import bands, materials, nec, station, sun, windload
    from .antennas import Design
    need(len(bands.table()) > 20 and len(station.cables()) > 3, "tables")
    need(len(sun.conditions(120, 2, 40)) > 5, "bands")
    d = Design.new("phased_yagi", 28.5e6)
    need(windload.study(d, windload.Setup())["push"] > 10, "wind")
    w = station.Wiring.standard()
    need(station.run(w, d.freq, complex(nec.of(d).z[0]), 6.8)["steps"] and station.parts(d, w), "station")
    need(materials, "materials")


def window():
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication

    from .project import Project, example
    from .ui.window import Window
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication([])
    faults, old = [], sys.excepthook
    sys.excepthook = lambda *a: (faults.append(a[1]), old(*a))
    with tempfile.TemporaryDirectory() as t:
        p = example()
        p.save(Path(t) / "a.antproj")
        w = Window(Project.load(Path(t) / "a.antproj"), QSettings(str(Path(t) / "s.ini"), QSettings.Format.IniFormat))
        w.quiet = True
        w.show()
        for i in range(len(w.pages)):
            w.tabs.set(i)
            spin(app, w)
        w.pages[3].solve()
        spin(app, w)
        w.close()
        w.deleteLater()
        app.processEvents()
    sys.excepthook = old
    if faults:
        raise faults[0]


def spin(app, w, most=120.0):
    """Let the window work until every tab is at rest."""
    end, calm = time.time() + most, time.time() + .5
    while time.time() < calm:
        app.processEvents()
        time.sleep(.01)
        if any(t.run.busy() or getattr(t, "later", None) is not None and t.later.isActive() for t in w.pages):
            calm = time.time() + .2
        need(time.time() < end, "the window did not come to rest")


def online():
    from . import sun
    need(sun.fetch().get("flux"), "solar data")


def run(with_online=False):
    bad = 0
    for f in (solver, solids, lab, links, rest, window) + ((online,) if with_online else ()):
        t = time.time()
        try:
            f()
            print(f"ok      {f.__name__} ({time.time() - t:.1f} s)", flush=True)
        except Exception:                                        # a check reports every part, whatever failed in it
            bad += 1
            print(f"FAILED  {f.__name__}", flush=True)
            traceback.print_exc(file=sys.stdout)
    return 1 if bad else 0
