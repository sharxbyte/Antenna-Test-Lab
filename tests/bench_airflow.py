"""Airflow test set: real shapes through the Wind Tunnel's methods, with plain-sense checks.

The model files are Creative Commons models kept outside the repository in "3d models to practice on" (git-ignored),
for testing only; they are never shared. Each is brought to its real size, closed and lightened with the program's own
tools (model.import_model, simplify.auto), then run at one speed and angle.

Checks on every shape (ROADMAP section 0.2):
- forces are finite;
- the frontmost 3% of the length carries a median pressure coefficient of at least 0.3 (the air meets the nose);
- the air lines run from front to back: at most 5% of their steps run clearly upstream (toward +x, the nose);
- the result is not absurd: |lift coefficient| and drag coefficient below 50.
Reference figures with sources are added per shape as they are found; until then only these checks are made.

Run:  python quiet.py tests/bench_airflow.py [Quick|Detailed] [--detail=Quick|Normal|Fine] [--cpu] [--raw] [name ...]
--cpu runs without the graphics card; times, processor, memory and card load are recorded with each result.
Writes results.csv into "3d models to practice on/Airflow test set results".
"""
import csv
import math
import os
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rcsrange import model as M  # noqa: E402
from rcsrange import simplify, tunnel  # noqa: E402

DATA = ROOT / "3d models to practice on"
OUT = DATA / "Airflow test set results"


@dataclass
class Shape:
    name: str
    file: str | None             # None: made in the program
    unit: str
    largest: float | None        # real size of the largest side, m; None keeps the file's size in `unit`
    scale: float = 1.0           # extra factor when `largest` is None
    mach: float = .2
    alpha: float = 4.0
    size_from: str = ""          # where the real size comes from


SHAPES = [
    Shape("cube", None, "m", 1.0, mach=.1, alpha=0.0, size_from="made in the program, 1 m"),
    Shape("sphere", None, "m", .0254, mach=.1, alpha=0.0,
          size_from="user, 2026-12-14: a ball bearing, high-carbon steel with a mirror polish; 1 inch (25.4 mm), a common bearing ball size"),
    Shape("apple", "Apple.stl", "mm", None, 2.0, mach=.1, alpha=0.0, size_from="user, 2026-12-14: 4 cm, twice the file in mm"),
    Shape("cessna172", "cessna_172_aircraft.stl", "mm", 11.00, size_from="span 36 ft 1 in, Wikipedia 'Cessna 172', Specifications (172R); to verify"),
    Shape("f16", "f16.stl", "mm", 15.06, size_from="length 49 ft 5 in, Wikipedia 'General Dynamics F-16 Fighting Falcon', Specifications; to verify"),
    Shape("f150", "Ford_F-150_Raptor_2021_Print-in-Place.stl", "mm", 5.91, mach=.1, alpha=0.0,
          size_from="length about 5.9 m (2021 F-150 Raptor); figure to verify against Ford's specification"),
    Shape("enyaq", "skoda-enyaq-coupe_1_24-stl-model_files/enyaq with tires.stl", "mm", 4.653, mach=.1, alpha=0.0,
          size_from="length 4,653 mm (Skoda Enyaq Coupe); to verify against Skoda's specification. File re-exported by the user with tyres, 59.1 units long"),
    Shape("testplane", "testplane.stl", "mm", None, 1.0, size_from="file, mm at full size (16.9 m)"),
    Shape("reclaimer", "Aegis-Reclaimer-ZULTEK/Reclaimer-Body-(NoTag)-Zultek.stl", "mm", 158.0, size_from="user, 2026-12-14: 158 m"),
]


def load(s: Shape, mid, raw=False):
    """(model, notes, closed) at real size, closed and lightened; raw: as imported, without simplify.auto."""
    notes = []
    if s.file is None:
        m = M.new_shape(mid, "Sphere", radius=s.largest / 2) if s.name == "sphere" else M.new_shape(mid, "Box", length=s.largest, width=s.largest, height=s.largest)
    else:
        m, warn = M.import_model(mid, DATA / s.file, s.unit)
        notes += warn
    k = s.largest / float(np.ptp(m.V, axis=0).max()) if s.largest else s.scale
    if abs(k - 1) > 1e-12:
        m = M.Model(m.id, s.name, m.V * k, m.F)
    if raw:
        return m, notes + ["not simplified (--raw)"], bool(m.mesh().is_watertight)
    t = time.perf_counter()
    r = simplify.auto(m)
    notes.append(f"simplify.auto: {r.words()}, closed {r.closed}, moved up to {r.moved:.3g} m, volume change "
                 f"{'n/a' if r.volume is None else f'{100 * r.volume:.2g}%'}, {time.perf_counter() - t:.1f} s")
    return r.model, notes, r.closed


def checks(m, d):
    """Plain-sense checks on a tunnel.run result: (dict of values, list of failures)."""
    fail = []
    lo, hi = m.V.min(0), m.V.max(0)
    L = float(hi[0] - lo[0])
    V, F, cp = np.asarray(d["V"], float), np.asarray(d["F"]), np.asarray(d["cp"], float)
    c = V[F].mean(1)
    nose = c[:, 0] > hi[0] - .03 * L                               # the frontmost 3% of the length
    front = float(np.nanmedian(cp[nose])) if nose.any() else math.nan     # median: sharp corners give spikes
    P, n = np.asarray(d["lines"]["points"], float), np.asarray(d["lines"]["count"], int)
    ends = np.cumsum(n)
    i = np.setdiff1d(np.arange(len(P) - 1), ends - 1)
    dx = P[i + 1, 0] - P[i, 0] if len(i) else np.zeros(0)
    step = np.linalg.norm(P[i + 1] - P[i], axis=1) if len(i) else np.zeros(0)
    up = float((dx > .25 * step).mean()) if len(dx) else math.nan     # steps that run clearly upstream
    lift, drag = float(d["lift"]), float(d["drag"])
    if not (math.isfinite(lift) and math.isfinite(drag)):
        fail.append("forces not finite")
    if abs(lift) > 50 or abs(drag) > 50:
        fail.append(f"absurd coefficients (lift {lift:.3g}, drag {drag:.3g})")
    if not front >= .3:
        fail.append(f"median pressure on the frontmost faces only {front:.2f}")
    if not up <= .05:
        fail.append(f"{up:.0%} of air-line steps run upstream")
    return dict(lift=lift, drag=drag, cp_front=front, steps_upstream=up, cp_max=float(np.nanmax(cp)),
                cp_min=float(np.nanmin(cp)), span=float(d["span"]), area=float(d["area"]), re=float(d["re"])), fail


class Load:
    """Processor, memory and graphics-card load of this process while a run lasts, sampled once a second.

    Processor: psutil, as a share of all logical processors. Card: Windows' GPU Engine counters (typeperf), the busiest
    compute or 3D engine of this process, and its dedicated memory (GPU Process Memory)."""

    def __init__(self):
        import subprocess, tempfile, threading
        import psutil
        self.p, self.pid = psutil.Process(), os.getpid()
        self.cpu, self.ram, self.stop = [], [], threading.Event()
        self.p.cpu_percent(None)
        self.file = Path(tempfile.gettempdir()) / f"bench_gpu_{self.pid}.csv"
        self.file.unlink(missing_ok=True)
        self.tp = subprocess.Popen(["typeperf", r"\GPU Engine(*)\Utilization Percentage", r"\GPU Process Memory(*)\Dedicated Usage",
                                    "-si", "1", "-f", "CSV", "-o", str(self.file), "-y"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def _loop(self):
        import psutil
        n = psutil.cpu_count()
        while not self.stop.wait(1.0):
            self.cpu.append(self.p.cpu_percent(None) / n)
            self.ram.append(psutil.virtual_memory().percent)

    def done(self):
        self.stop.set()
        self.th.join()
        self.tp.terminate()
        self.tp.wait()
        out = dict(cpu_mean=_mean(self.cpu), cpu_max=_max(self.cpu), ram_max=_max(self.ram), gpu_mean=math.nan, gpu_max=math.nan, vram_gb_max=math.nan)
        try:
            with open(self.file, newline="", encoding="utf-8", errors="replace") as f:
                rows = list(csv.reader(f))
        except OSError:
            return out
        if len(rows) < 2:
            return out
        head, tag = rows[0], f"pid_{self.pid}_"
        eng = [i for i, h in enumerate(head) if tag in h and "Utilization" in h and ("engtype_Compute" in h or "engtype_3D" in h)]
        mem = [i for i, h in enumerate(head) if tag in h and "Dedicated Usage" in h]
        val = lambda r, i: float(r[i]) if i < len(r) and r[i].strip() not in ("", " ") else 0.0
        g = [max((val(r, i) for i in eng), default=0.0) for r in rows[1:]]
        v = [sum(val(r, i) for i in mem) / 2 ** 30 for r in rows[1:]]
        out.update(gpu_mean=_mean(g), gpu_max=_max(g), vram_gb_max=_max(v))
        self.file.unlink(missing_ok=True)
        return out


def _mean(x):
    return round(float(np.mean(x)), 1) if len(x) else math.nan


def _max(x):
    return round(float(np.max(x)), 1) if len(x) else math.nan


def main():
    sys.stdout.reconfigure(encoding="utf-8")         # notes hold arrows and degree signs; a redirected Windows console is cp1252
    args = sys.argv[1:]
    method = args.pop(0) if args and args[0] in ("Quick", "Detailed") else "Quick"
    raw, cpu = "--raw" in args, "--cpu" in args
    detail = next((a.split("=", 1)[1] for a in args if a.startswith("--detail=")), "Normal")
    args = [a for a in args if a not in ("--raw", "--cpu") and not a.startswith("--detail=")]
    pick = [s for s in SHAPES if not args or s.name in args]
    OUT.mkdir(exist_ok=True)
    rows = []
    for k, s in enumerate(pick):
        print(f"--- {s.name} ({method})", flush=True)
        row = dict(shape=s.name, method=method, detail=detail, card=not cpu, simplified=not raw, mach=s.mach, alpha=s.alpha, size_from=s.size_from)
        try:
            t = time.perf_counter()
            m, notes, closed = load(s, k + 1, raw)
            row.update(faces=len(m.F), length=float(np.ptp(m.V[:, 0])), largest=float(np.ptp(m.V, axis=0).max()),
                       closed=closed, load_s=round(time.perf_counter() - t, 1))
            for x in notes:
                print("   ", x, flush=True)
            t = time.perf_counter()
            o = dict(mach=s.mach, alpha=s.alpha, beta=0.0, height=0.0, warmer=0.0, method=method, detail=detail,     # otherwise the Wind Tunnel tab's defaults
                     curve=False, through=True, ground=5.0, **tunnel.SMOOTH)
            load_now = Load()
            try:
                d = tunnel.run(m, o, gpu=not cpu)
            finally:
                row["run_s"] = round(time.perf_counter() - t, 1)
                row.update(load_now.done())
            v, fail = checks(m, d)
            row.update(v)
            row["failures"] = "; ".join(fail) or "none"
            row["notes"] = " | ".join(d["notes"])
        except Exception as e:                       # one shape failing must not stop the rest; the error is reported in full
            row["failures"] = f"error: {type(e).__name__}: {e}"
            traceback.print_exc()
        print("   ", {k2: (round(x, 4) if isinstance(x, float) else x) for k2, x in row.items() if k2 not in ("notes", "size_from")}, flush=True)
        rows.append(row)
    keys = list(dict.fromkeys(k2 for r in rows for k2 in r))
    path = OUT / f"results_{method}_{detail}{'_cpu' if cpu else ''}{'_raw' if raw else ''}.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader()
        w.writerows(rows)
    print("written", path)


if __name__ == "__main__":
    main()
