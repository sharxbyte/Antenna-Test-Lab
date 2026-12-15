"""Radar Cross Section Test Program.

With no arguments this opens the window. From a command line:

    main.py open PROJECT
    main.py simulate PROJECT [--out results.csv]
    main.py report PROJECT [--model NAME] [--seen-by NAME] [--sector "All round"] [--elevation 0] [--out report.html]
    main.py check [--online]        try every part of the program, for testing a build
"""
import argparse
import sys
from pathlib import Path


def cli(argv):
    ap = argparse.ArgumentParser(prog="RCSTestRange", description="Run a saved test range without the window.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("open", "simulate", "report"):
        s = sub.add_parser(n)
        s.add_argument("project")
        if n != "open":
            s.add_argument("--out")
        if n == "report":
            s.add_argument("--model")
            s.add_argument("--seen-by")
            s.add_argument("--sector", default="All round")
            s.add_argument("--elevation", type=float, default=0.0)
    s = sub.add_parser("check")
    s.add_argument("--online", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        from rcsrange.check import run
        return run(a.online)
    if a.cmd == "open":
        from rcsrange.ui.window import run
        return run(a.project)
    from rcsrange.project import Project
    p = Project.load(a.project)
    if a.cmd == "simulate":
        return _simulate(p, a)
    from rcsrange import report
    from rcsrange.const import DEFAULT_RADAR_HZ
    if a.sector not in report.SECTORS:
        raise ValueError("Sector must be one of: " + ", ".join(report.SECTORS))
    m = next((m for m in p.models if a.model in (None, m.name)), None)
    e = next((e for e in p.emitters() if a.seen_by in (None, e.name)), None)
    if m is None or (a.seen_by and e is None):
        raise ValueError("No model or sensor has that name")
    r = report.make(p, m.id, e.freq if e else DEFAULT_RADAR_HZ, bool(e) and e.kind == "sonar", e.pol if e else "V", a.sector, a.elevation)
    out = Path(a.out or Path(a.project).stem + " report.html")
    (report.to_csv if out.suffix.lower() == ".csv" else report.to_html)(r, out)
    print(f"Average {report.fmt_level(r['mean'], r['sonar'])}, mitigation {r['total_db']:.1f} dB. Wrote {out}")
    return 0


def _simulate(p, a):
    import csv

    from rcsrange import simulate
    r = simulate.run(p)
    name = {i.id: i.name for i in p.items}
    f = open(a.out, "w", encoding="utf-8-sig", newline="") if a.out else sys.stdout
    try:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("time_s,emitter,receiver,object,state,distance_to_emitter_m,rcs_m2,margin_db,detection_chance,doppler_hz".split(","))
        for x in r["rows"]:
            for i, t in enumerate(r["t"]):
                w.writerow([f"{t:.3f}", name[x["emitter"]], name[x["receiver"]], name[x["object"]], simulate.STATES[x["state"][i]]]
                           + [f"{x[k][i]:.6g}" for k in ("rt", "sigma", "margin", "chance", "doppler")])
    finally:
        if a.out:
            f.close()
    for x in r["warnings"]:
        print("Note:", x, file=sys.stderr)
    return 0


def main():
    from rcsrange import limits                   # before numpy loads: its thread pools take their size from these
    limits.set_thread_env()
    for f in (sys.stdout, sys.stderr):            # a terminal's own code page may lack m², and a windowed start has none
        if f is not None:
            f.reconfigure(errors="replace", encoding="utf-8")
    if len(sys.argv) == 1:
        from rcsrange.ui.window import run
        return run()
    if len(sys.argv) == 2 and sys.argv[1].lower().endswith(".rcsproj"):
        return cli(["open", sys.argv[1]])
    try:
        return cli(sys.argv[1:])
    except (ValueError, OSError) as e:
        print("Error:", e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()             # the built program starts its helper processes (measuring, meshing) through this file
    sys.exit(main())
