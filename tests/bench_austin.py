"""Compare our radar results with the Austin RCS Benchmark Suite.

Suite: https://github.com/UTAustinCEMGroup/AustinCEMBenchmarks (Austin-RCS-Benchmarks), Copyright 2023 The University of
Texas at Austin; its LICENSE.txt sits beside the data. The data stay outside the repository, in
"3d models to practice on/Austin RCS benchmarks" (git-ignored), for test validation only.

Each problem: backscatter in one plane (theta fixed, phi swept every 0.5 degrees), VV (sigma theta-theta) and HH
(sigma phi-phi), against the suite's integral-equation reference (ARCHIE-AIM) and, where given, its measurements.
Error: the suite's measure, the mean of |ours - ref| in dB after both are clipped at (max of ref - 80 dB).

Run:  python quiet.py tests/bench_austin.py [almond prime_closed prime_open cobra cylinder plate4 plate6]
Writes results_<problem>.csv and one plot per problem into the data folder's "results" folder.
"""
import csv
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rcsrange import model as M  # noqa: E402
from rcsrange.rcs import Body, direction, scatter  # noqa: E402

DATA = ROOT / "3d models to practice on" / "Austin RCS benchmarks"
INCH = .0254


def unv(path):
    """Triangles of a Universal File (datasets 2411 nodes, 2412 elements; type 91 and 41 are triangles)."""
    lines = path.read_text().splitlines()
    nodes, tris, i = {}, [], 0
    while i < len(lines) - 1:
        kind = lines[i + 1].strip()
        if lines[i].strip() == "-1" and kind in ("2411", "2412"):
            i += 2
            while lines[i].strip() != "-1":
                a = lines[i].split()
                if kind == "2411":
                    nodes[int(a[0])] = [float(x.replace("D", "E")) for x in lines[i + 1].split()]
                    i += 2
                elif a[1] in ("91", "41"):
                    tris.append([int(x) for x in lines[i + 1].split()])
                    i += 2
                elif a[1] in ("11", "21", "22", "23", "24"):              # beams carry one more record
                    i += 3
                else:
                    raise ValueError(f"{path.name}: element type {a[1]} is not a triangle")
        i += 1
    ids = np.array(sorted(nodes))
    look = {k: j for j, k in enumerate(ids)}
    return np.array([nodes[k] for k in ids]), np.array([[look[k] for k in t] for t in tris], np.int64)


def stl(path):
    import trimesh
    m = trimesh.load(path, force="mesh")
    return np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)


def scaled(V, length):
    """Scale a full-size mesh, laid along x, to the measured model's length in metres. The suite's frame is kept."""
    return V * (length / np.ptp(V[:, 0]))


def plate(w, flat):
    """Zero-thickness plate W x 7W/4 as a sheet. flat: lying in the x-y plane, 7W/4 along x and W along y, as in the IIA
    diagram, seen 10 degrees above grazing (theta = 80). Otherwise standing, facing +x with W upright: the W = 6 in plate's
    reference (theta = 90) peaks at phi = 0 at its flat-plate value 4 pi A^2 / lambda^2."""
    n = 40
    a, b = np.meshgrid(np.linspace(-7 * w / 8, 7 * w / 8, 2 * n), np.linspace(-w / 2, w / 2, n))
    V = np.stack([a.ravel(), b.ravel(), np.zeros(a.size)], 1) if flat else np.stack([np.zeros(a.size), a.ravel(), b.ravel()], 1)

    i = np.arange(V.shape[0]).reshape(n, 2 * n)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
    return V, np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])


def thinned(V, F):
    """The suite's print mesh made lighter: 454,616 faces to about 2,300, the surface moved by under 0.01 mm."""
    from rcsrange import simplify as S
    V2, F2, _ = S.thin(V, F, most=60000)
    far, _ = S.measure(V, F, V2, F2)
    if far > .001:
        raise ValueError(f"Thinning moved the surface by {far * 1000:.2f} mm")
    return V2, F2


@dataclass
class Case:
    key: str
    folder: str           # problem set, e.g. IIIA
    tag: str              # middle of the reference names, e.g. III.A.s1
    shape: object         # () -> (V, F) in metres
    note: str


CASES = {c.key: c for c in [
    Case("almond", "IIIA", "III.A.s1", lambda: M.almond(9.936 * INCH, 400, 200), "NASA almond, L = 9.936 in, from Woo 1993"),
    Case("prime_closed", "IVA", "IV.A.s1",
         lambda: (lambda V, F: (scaled(V, 9.1875 * INCH), F))(*unv(DATA / "meshes/Closed-Duct_PRIME_model_meshBB/Closed-Duct_PRIME_model_meshBB.unv")),
         "Closed-duct PRIME, L = 9.1875 in, suite mesh BB (43,528 triangles)"),
    Case("prime_open", "IVC", "IV.C.s1",
         lambda: (lambda V, F: (scaled(V, 9.0116 * INCH), F))(*unv(DATA / "meshes/Open-Duct_PRIME_model_meshBB/Open-Duct_PRIME_model_meshBB.unv")),
         "Open-duct PRIME, L = 9.0116 in, suite mesh BB (48,284 triangles)"),
    Case("cobra", "IIISB", "IIIS.B.s1",
         lambda: (lambda V, F: (scaled(V, .40), F))(*stl(DATA / "meshes/Cobra-Duct_Camera_Box_s6 stl/Cobra-Duct_Camera_Box_s6.stl")),
         "Cobra-duct camera box, L = 40 cm, suite STL"),
    Case("cylinder", "IIISC", "IIIS.C.s1",
         lambda: thinned(scaled(*stl(DATA / "meshes/Cylindrical-Duct_Camera_Box_s6 stl/Cylindrical-Duct_Camera_Box_s6.stl")[:1], .40),
                         stl(DATA / "meshes/Cylindrical-Duct_Camera_Box_s6 stl/Cylindrical-Duct_Camera_Box_s6.stl")[1]),
         "Cylindrical-duct camera box, L = 40 cm, suite STL thinned from 454,616 faces"),
    Case("plate4", "IIA", "II.A.s1", lambda: plate(4 * INCH, True), "PEC plate W = 4 in, zero thickness, lying flat"),
    Case("plate6", "IIA", "II.A.sx1", lambda: plate(6 * INCH, False), "PEC plate W = 6 in, zero thickness, standing"),
]}


def table(path):
    a = np.loadtxt(path)
    return a[0, 0], a[0, 1], a[:, 2], a[:, 3]                          # f (Hz), theta, phi, dBsm


def references(case):
    """{(freq index, pol): {"ref": file, "meas": [files]}}, freq index as in the names (f10, fx1, ...)."""
    out = {}
    for p in (DATA / case.folder).rglob(f"*_rcs.{case.tag}.*.txt"):
        m = re.match(rf"(ref|meas(?:\.m\d)?)_rcs\.{re.escape(case.tag)}\.(f\w+)\.([HV])\.txt$", p.name)
        if not m:
            continue
        d = out.setdefault((m.group(2), m.group(3)), {"ref": None, "meas": []})
        if m.group(1) == "ref":
            d["ref"] = p
        else:
            d["meas"].append(p)
    return {k: v for k, v in sorted(out.items()) if v["ref"]}


def avg_err(ours, ref):
    """The suite's error: mean |difference| in dB after clipping both at max(ref) - 80 dB."""
    th = ref.max() - 80
    return float(np.mean(np.abs(np.maximum(ours, th) - np.maximum(ref, th))))


def run(case, out):
    V, F = M._outward(*case.shape())                              # the suite's UNV meshes are not wound consistently
    body = Body.of(M.Model(1, case.key, np.asarray(V, float), np.asarray(F, np.int64)))
    rows = []
    for (fi, pol), files in references(case).items():
        f, theta, phi, ref = table(files["ref"])
        d = direction(phi, 90 - theta)
        t = time.perf_counter()
        r = scatter(body, f, d, pol=pol)
        took = time.perf_counter() - t
        ours = 10 * np.log10(np.maximum(r.sigma, 1e-30))
        meas = []
        for mp in files["meas"]:
            _, _, mphi, mdb = table(mp)
            meas.append((mp.name.split("_")[0], mphi, mdb))
        row = dict(problem=case.key, set=case.folder, f_GHz=f / 1e9, pol=pol + pol, faces=len(F), seconds=round(took, 1),
                   err_vs_ref_dB=round(avg_err(ours, ref), 2),
                   ref_vs_meas_dB=";".join(f"{n}:{avg_err(np.interp(phi, mp_, md), ref):.2f}" for n, mp_, md in meas),
                   ours_vs_meas_dB=";".join(f"{n}:{avg_err(ours, np.interp(phi, mp_, md)):.2f}" for n, mp_, md in meas),
                   peak_ours=round(ours.max(), 1), peak_ref=round(ref.max(), 1), warnings=" | ".join(r.warnings))
        rows.append(row)
        print({k: row[k] for k in ("problem", "f_GHz", "pol", "seconds", "err_vs_ref_dB", "ours_vs_meas_dB", "peak_ours", "peak_ref")}, flush=True)
        plot(out / f"{case.key}_{f / 1e9:g}GHz_{pol}{pol}.png", case, f, pol, phi, ours, ref, meas, row["err_vs_ref_dB"])
    return rows


def plot(path, case, f, pol, phi, ours, ref, meas, err):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(phi, ref, color="#1f77b4", lw=1.2, label="Austin reference (ARCHIE-AIM)")
    for n, mphi, mdb in meas:
        ax.plot(mphi, mdb, color="#999999", lw=.7, label=f"Measured ({n})")
    ax.plot(phi, ours, color="#d62728", lw=1, label=f"This program (avg. error {err:.2f} dB)")
    ax.set(xlabel="phi (degrees)", ylabel=f"{pol}{pol} RCS (dBsm)", title=f"{case.note}, {f / 1e9:g} GHz")
    ax.grid(alpha=.3)
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main(keys):
    if not DATA.exists():
        sys.exit(f"No benchmark data at {DATA}")
    out = DATA / "results"
    out.mkdir(exist_ok=True)
    for k in keys or CASES:
        rows = run(CASES[k], out)
        with open(out / f"results_{k}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)

if __name__ == "__main__":
    main(sys.argv[1:])
