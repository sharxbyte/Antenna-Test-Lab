"""Antenna Test Lab.

With no arguments this opens the window. From a command line:

    main.py open PROJECT
    main.py report PROJECT           every antenna of the project: match, gain and wind
    main.py check [--online]         try every part of the program, for testing a build
"""
import argparse
import sys


def cli(argv):
    ap = argparse.ArgumentParser(prog="AntennaTestLab", description="Design, test and place antennas.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("open", "report"):
        sub.add_parser(n).add_argument("project")
    sub.add_parser("check").add_argument("--online", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        from antennalab.check import run
        return run(a.online)
    if a.cmd == "open":
        from antennalab.ui.window import run
        return run(a.project)
    from antennalab import nec
    from antennalab.project import Project
    for d in Project.load(a.project).designs:
        r = nec.of(d)
        q = nec.facts(r)
        print(f"{d.name}: {d.freq / 1e6:g} MHz, {r.z[0].real:.1f} {r.z[0].imag:+.1f}j ohm, SWR {r.swr:.2f}, {q['gain']:.2f} dBi")
    return 0


def main():
    from antennalab import limits                 # before numpy loads: its thread pools take their size from these
    limits.set_thread_env()
    for f in (sys.stdout, sys.stderr):            # a terminal's own code page may lack m², and a windowed start has none
        if f is not None:
            f.reconfigure(errors="replace", encoding="utf-8")
    if len(sys.argv) == 1:
        from antennalab.ui.window import run
        return run()
    if len(sys.argv) == 2 and sys.argv[1].lower().endswith(".antproj"):
        return cli(["open", sys.argv[1]])
    try:
        return cli(sys.argv[1:])
    except (ValueError, OSError) as e:
        print("Error:", e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
