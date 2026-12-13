"""Tries every part of the program once. A compiled build can lose a library or a data file
without any error until that part is used, so this finds it straight away."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np


def run(online=False):
    bad = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        os.environ["RCSRANGE_USER"] = d
        for f in (_tables, _models, _meshes, _solids, _scatter, _card, _native, _studies, _openings, _heat_map, _wind, _hot, _defences, _maps, _report, _window) + ((_online,) if online else ()):
            try:
                print(f"ok    {f.__name__[1:]}: {f(Path(d))}", flush=True)
            except Exception:
                bad += 1
                print(f"FAIL  {f.__name__[1:]}\n{traceback.format_exc()}", flush=True)
    print("All parts work" if not bad else f"{bad} parts failed", flush=True)
    return int(bool(bad))


def _tables(d):
    from .const import data_dir
    from .materials import library
    from .project import presets
    n, m = len(library()), len(presets())
    assert n > 30 and m > 5
    return f"{n} materials and {m} sensor types from {data_dir()}"


def _write_3mf(m, path):
    import zipfile
    v = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in m.V.tolist())
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.F.tolist())
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", f'<model unit="meter"><resources><object id="1"><mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh></object>'
                                       '</resources><build><item objectid="1"/></build></model>')


def _meshes(d):
    import trimesh

    from . import openings, parts, simplify
    from .model import Model, merge_close, new_shape
    t = trimesh.creation.icosphere(5, 1.0)
    m = Model(1, "Ball", t.vertices, t.faces[20:])
    r = simplify.auto(m)
    assert r.closed and r.after < r.before / 3 and abs(r.volume) < .01
    assert len(simplify.simplify(m, .01).model.F) < r.before / 3 and len(merge_close(m, .05).F) < len(m.F)
    x, on = openings.imprint(r.model, openings.new_feature("Window", [0, 0, 1.0], [0, 0, 1], "Circle", .4, .4))
    assert [f["kind"] for f in openings.marked(parts.mark(x, on, "Intake"))] == ["Intake"]
    b = openings.turned(new_shape(1, "Box"), np.array([[0.0, 1, 0], [-1, 0, 0], [0, 0, 1]]))
    assert b.cad is not None
    return f"{r.before:,} faces made {r.after:,} and watertight, and a sketch marked as an intake"


def _models(d):
    from .model import IMPORT_TYPES, import_model, join_parts, morph, new_shape, round_edges
    box = new_shape(1, "Box")
    done = []
    for e in IMPORT_TYPES:
        f = d / ("box" + e)
        try:
            _write_3mf(box, f) if e == ".3mf" else box.mesh().export(f)
        except ValueError:                       # a type that can be read but not written
            continue
        m, _ = import_model(2, f, "m")
        assert np.allclose(np.ptp(m.V, axis=0), np.ptp(box.V, axis=0), rtol=1e-4), e
        done.append(e)
    assert len(round_edges(box, .02).F) > len(box.F)
    join_parts(box, [morph(new_shape(3, "Box"), np.arange(len(box.V)), [.1, 0, .1])])
    return "read " + " ".join(done)


def _solids(d):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.IGESControl import IGESControl_Writer
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    from .cad import to_bytes
    from .model import import_model, round_some, sharp_edges
    box = BRepPrimAPI_MakeBox(1000.0, 800.0, 600.0).Shape()
    w = STEPControl_Writer()
    w.Transfer(box, STEPControl_AsIs)
    w.Write(str(d / "a.step"))
    w = IGESControl_Writer()
    w.AddShape(box)
    w.Write(str(d / "a.igs"))
    (d / "a.brep").write_bytes(to_bytes(box))
    for f in ("a.step", "a.igs", "a.brep"):
        m, _ = import_model(2, d / f, "mm")
        assert np.allclose(np.ptp(m.V, axis=0), [1, .8, .6], rtol=1e-3), f
    e = sharp_edges(m)
    assert len(round_some(m, e[:1], [], .05).F) > len(m.F)
    return "read STEP, IGES and BREP, and rounded an edge exactly"


def _card(d):
    import pyopencl                              # noqa: F401  a build that left part of it out fails here

    from . import gpu
    if gpu.device() is None:
        return "no graphics card found, so the processor is used"
    from .model import new_shape
    from .rcs import Body, direction, scatter
    m = new_shape(1, "Three-sided corner")
    u = direction(np.array([20.0, 45.0]), np.array([25.0, 35.0]))
    a, b = (scatter(Body.of(m), 10e9, u, u, gpu=g).sigma for g in (False, True))
    assert np.allclose(a, b, rtol=.02), (a, b)
    return f"{gpu.name()} agrees with the processor"


def _native(d):
    """The compiled drawing module is in the build and agrees with numpy."""
    import numpy as np

    from . import native
    if not native.available():
        raise RuntimeError("rcsrange_native (Rust) is missing from this build")
    prof = [(0, 0), (.4, .1), (.2, .6), (0, .7)]
    a = native.lathe(prof, [1, 2, 3], [.3, .1, .9], 11)
    native.use(False)
    try:
        b = native.lathe(prof, [1, 2, 3], [.3, .1, .9], 11)
    finally:
        native.use(True)
    if not (np.array_equal(a[1], b[1]) and np.allclose(a[0], b[0], atol=1e-12)):
        raise RuntimeError("the compiled and numpy shapes differ")
    return "compiled drawing present and in agreement"


def _studies(d):
    from . import design, heat, sparam, sweep
    from .project import demo
    from .stack import Layer, Stack
    p = demo()
    r = sweep.over_frequency(p, p.models[0].id, np.array([9e9, 10e9]), np.array([0.0, 30.0]))
    s = Stack(layers=[Layer("Nylon", 3e-3)])
    best, _ = design.search(9e9, 10e9, ["Nylon", design.SHEET], 2, .01, n_freq=3, results=1)
    (d / "a.s2p").write_text("# GHz S RI R 50\n9 0 0 1 0 1 0 0 0\n10 0 0 1 0 1 0 0 0\n")
    f, S = sparam.read_touchstone(d / "a.s2p")
    assert r and best and len(f) == 2 and isinstance(heat.missing(s), list)
    return f"frequency sweep, design search ({best[0]['level']:.0f} dB) and Touchstone"


def _scatter(d):
    from .model import new_shape
    from .rcs import Body, dbsm, direction, scatter
    m = new_shape(1, "Three-sided corner")
    u = direction(np.array([10.0, 45.0]), np.array([5.0, 35.0]))
    r = scatter(Body.of(m), 10e9, u, u)
    assert np.isfinite(r.sigma).all()
    return ", ".join(f"{x:.1f} dBsm" for x in dbsm(r.sigma))


def _maps(d):
    import tifffile

    from .terrain import read_map
    z = np.add.outer(np.arange(64), np.arange(64)).astype(np.float32)
    f = d / "map.tif"
    tifffile.imwrite(f, z, compression="zlib", predictor=3, tile=(32, 32))
    try:
        m = read_map(f, 1000.0)
    except LookupError:
        m = read_map(f, 1000.0, 0.0, 126.0)
    assert abs(np.ptp(m.z) - 126) < 1
    return "compressed GeoTIFF"


def _report(d):
    from . import report, simulate
    from .project import Project, demo
    from .stack import Layer
    p = demo()
    p.models[0].stacks[0].tile = .012
    p.models[0].stacks[0].layers = [Layer("Nylon", 2e-3, pattern="pyramids", depth=1e-3)]
    p.save(d / "a.rcsproj")
    p = Project.load(d / "a.rcsproj")
    s = simulate.run(p)
    r = report.make(p, p.models[0].id, 9.41e9, False, "V", "All round", 0.0)
    report.to_html(r, d / "r.html")
    report.to_csv(r, d / "r.csv")
    return f"{len(s['rows'])} path simulated, mitigation {r['total_db']:.2f} dB"


def _window(d):
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication

    from .project import demo
    from .ui.window import Window
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    errors, old = [], sys.excepthook
    sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
    w = Window(demo(), settings=QSettings(str(d / "s.ini"), QSettings.Format.IniFormat))
    w.show()

    def spin(s):
        end = time.time() + s
        while time.time() < end:
            app.processEvents()
            time.sleep(.01)
    for i in range(len(w.pages)):
        w.show_tab(i)
        spin(.3)
    w.show_tab(0)
    w.range_tab.tabs.set(2)
    w.range_tab.run()
    end = time.time() + 120
    while w.job and time.time() < end:
        spin(.05)
    w.range_tab.set_time(60)
    w.flip_theme()
    spin(.3)
    im = w.screen().grabWindow(w.winId()).toImage()
    colours = {im.pixel(x, y) for x in range(0, im.width(), 37) for y in range(0, im.height(), 37)}
    ok = w.range_tab.result() is not None
    w.dirty = False
    w.close()
    spin(.2)
    sys.excepthook = old
    assert not errors, "\n".join(errors)
    assert ok and len(colours) > 5, "the window did not draw"
    return f"{len(w.pages)} tabs, simulation and both themes, {len(colours)} colours on screen"


def _openings(d):
    from . import openings
    from .model import new_shape
    from .stack import Layer, Stack, preset_stacks
    m = openings.build(new_shape(1, "Box"), [openings.new_feature("Window", (.25, 0, 0), (1, 0, 0), wide=.1, high=.1)])
    assert len(m.features) == 1 and (m.opens >= 0).any() and m.mesh().is_watertight
    from dataclasses import replace
    from .materials import AIR
    from .model import put_inside
    from .rcs import Body, direction, scatter
    card = Stack("Card", AIR, [Layer("Cardboard, corrugated", 4e-3)])
    shell, motor = [replace(new_shape(1, "Box", length=s, width=s, height=s), stacks=[k]).edited() for s, k in ((.5, card), (.2, Stack()))]
    both, empty = [scatter(Body.of(x), 10e9, direction(0, 0), bounces=False).sigma[0] for x in (put_inside(shell, motor), shell)]
    assert both != empty, "radar did not pass the cardboard"
    return f"a window cut into a box, metal seen through cardboard, and {len(preset_stacks())} layer presets"


def _heat_map(d):
    from . import glow
    from .project import demo
    p = demo()
    r = glow.make(p, p.emitters()[0].id, [30.0], "Quick")
    assert np.isfinite(r["most"]).any()
    return f"{r['x'].size} by {r['y'].size} points"


def _wind(d):
    from . import flow, gpu, section, thrust, tunnel
    from . import wind as W
    from .model import Model, new_shape
    assert abs(thrust.flow_per_area(101325, 288.15) - 241.5) < .5       # kg/s per m2, choked, NASA Glenn's example
    top = section.polar(section.naca("0012"), 6e6, .15, 0, 8, 4)["cl"][-1]
    s = new_shape(1, "Sphere")
    m = Model(1, "Ball", s.V, s.F, air=dict(mass=10.0))
    o = dict(mach=.3, alpha=2.0, beta=0.0, height=0.0, warmer=0.0, method="Quick", detail="Quick", curve=False)
    assert abs(tunnel.run(m, o)["lift"]) < .2
    b = W.prepare(m.V, m.F, 400)
    r, _ = flow.solve(b, 0, 2.0, cells=2e4, steps=200, slab=.02, card=False)
    if gpu.device() is not None:
        g, _ = flow.solve(b, 0, 2.0, cells=2e4, steps=200, slab=.02, card=True)
        assert abs(g.drag - r.drag) < .02 * abs(r.drag), (g.drag, r.drag)
    return f"section lift {top:.2f} at 8 degrees, and both airflow methods run"


def _hot(d):
    from . import hot
    from .materials import library
    from .model import new_shape
    from .stack import Layer, Stack
    m = new_shape(1, "Box")
    m.stacks, m.air = [Stack("Coat", layers=[Layer("PTFE", 1e-3)])], dict(skin="Nickel alloy Inconel 718", skin_thick=2e-3)
    x = hot.limits(m, 0, library(), 11000)
    s = hot.along(m, library(), [0, 120.0], [300.0, 900.0], [11000.0, 11000.0])[0]
    assert x.first and s.failures and s.failures[0].time > 0 and s.growth[-1] > 0
    return f"a PTFE coat lasts to Mach {x.ranges[-1][1]:.2f}, and fails {s.failures[0].time:.0f} s into a fast flight"


def _defences(d):
    from . import air, defence
    from .project import demo
    from .simulate import run
    S, M, C = defence.systems(), defence.missions(), air.clouds()
    p = demo()
    p.sim.update(samples=8)
    p.add_item("defence", 3000.0, 2000.0)
    p.site.weather.update(fog=300.0, cloud=next(iter(C)))
    a = run(p)["answers"]
    assert len(S) > 20 and len(M) > 5 and len(C) > 3 and len(a) == 2
    return f"{len(S)} defence systems, {len(M)} kinds of mission, {len(C)} clouds, and a run in fog"


def _online(d):
    from .terrain import fetch_map
    m = fetch_map(36.1, -112.1, 5000.0)
    return f"{m.name}, {m.z.min():.0f} to {m.z.max():.0f} m"
