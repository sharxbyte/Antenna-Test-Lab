"""The fine airflow solver, PyFR, inside WSL (ROADMAP §15).

PyFR does not run on Windows itself (it needs fcntl), so it lives in a venv inside a WSL distribution, at
~/.local/share/rcsrange/pyfr-venv, with the versions in requirements-wsl.txt. setup() makes that venv from the Linux wheels
shipped with the program (offline), or from PyPI when they are absent. It needs no administrator rights: the venv is made
without Ubuntu's python3-venv package and pip is started from its own wheel.

Inside WSL, PyFR uses the graphics card through HIP (AMD, with ROCm for WSL) or CUDA (NVIDIA, with CUDA for WSL). OpenCL
inside WSL is not used: AMD's driver there refuses the out-of-order queues PyFR needs. The processor (PyFR's OpenMP back
end, which needs gcc) is the last resort. Runs go through solvers.Job, with its limits and its one-job-at-a-time lock.
"""
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import solvers

VENV = ".local/share/rcsrange/pyfr-venv"                # under the WSL user's home
PYTHON = "3.12"                                          # the shipped wheels are for this Python (Ubuntu 24.04)
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def root():
    """Folder with requirements-wsl.txt: the source tree, or the compiled program's own folder."""
    here = Path(__file__).resolve().parent.parent
    return here if (here / "requirements-wsl.txt").is_file() else Path(sys.executable).resolve().parent


def wheels():
    """The shipped Linux wheels, or None (then setup uses PyPI)."""
    for p in (root() / "wsl_wheels", root() / "build" / "wsl_wheels"):
        if p.is_dir() and any(p.glob("pyfr-*.whl")):
            return p
    return None


def pinned():
    """{name: version} from requirements-wsl.txt."""
    out = {}
    for line in (root() / "requirements-wsl.txt").read_text(encoding="utf-8").splitlines():
        if "==" in line and not line.startswith("#"):
            k, v = line.split("==")
            out[k.strip().lower()] = v.strip()
    return out


def _wsl(args, distro=None, timeout=60, run=subprocess.run, script=None):
    """Run in a distribution. A script goes to `bash -s` on stdin: Windows quoting would mangle it as an argument."""
    cmd = ["wsl.exe"] + (["-d", distro] if distro else []) + ["--", *args]
    data = script.replace("\r\n", "\n").encode("utf-8") if script is not None else None
    # never this program's own stdin: without a console it has none, and Windows then says "The handle is invalid"
    r = run(cmd, capture_output=True, timeout=timeout, creationflags=FLAGS, **({"stdin": subprocess.DEVNULL} if data is None else {"input": data}))
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def distros(run=subprocess.run):
    """Installed WSL distributions, the default first."""
    try:
        r = run(["wsl.exe", "--list", "--quiet"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, creationflags=FLAGS)
    except FileNotFoundError:                             # WSL itself is not installed
        return []
    if r.returncode != 0:
        return []
    return [n for n in r.stdout.decode("utf-16-le", "replace").replace("\x00", "").split() if n]


PROBE = r"""
echo "home=$HOME"
echo "python=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
echo "pyfr=$("$HOME/__VENV__/bin/python" -c 'import pyfr; print(pyfr.__version__)' 2>/dev/null)"
echo "hip=$(rocminfo 2>/dev/null | grep -m1 -E 'Name:\s+gfx' | awk '{print $2}')"
echo "hipname=$(rocminfo 2>/dev/null | grep -m2 'Marketing Name' | tail -1 | sed 's/.*Marketing Name:\s*//')"
echo "cuda=$(nvidia-smi -L 2>/dev/null | head -1)"
echo "gcc=$(command -v gcc)"
""".replace("__VENV__", VENV)


@dataclass
class Status:
    distro: str | None = None
    home: str = ""
    python: str = ""
    pyfr: str = ""
    backend: str | None = None                           # "hip", "cuda", "openmp" (processor) or None
    card: str = ""
    problems: list = field(default_factory=list)          # what stops the fine solver, in words for the window
    note: str = ""                                       # what works but is slower, in words for the window

    @property
    def ready(self):
        return not self.problems


def parse(text, distro):
    """Status from what PROBE printed."""
    v = dict((k.strip(), x.strip()) for k, x in (line.split("=", 1) for line in text.splitlines() if "=" in line))
    s = Status(distro, v.get("home", ""), v.get("python", ""), v.get("pyfr", ""))
    if v.get("hip"):
        s.backend, s.card = "hip", v.get("hipname") or v["hip"]
    elif v.get("cuda"):
        s.backend, s.card = "cuda", re.sub(r"^GPU \d+:\s*", "", v["cuda"]).split(" (UUID")[0]
    elif v.get("gcc"):
        s.backend, s.card = "openmp", "processor"
        s.note = ("No graphics card is usable inside WSL (no ROCm for WSL or CUDA for WSL), so the fine solver runs on the "
                  "processor, which is much slower. Install AMD's ROCm for WSL or NVIDIA's CUDA for WSL")
    else:
        s.problems.append("Inside WSL there is no graphics card driver and no C compiler, so PyFR cannot run. Install ROCm for WSL "
                          "(AMD) or CUDA for WSL (NVIDIA)")
    if s.python != PYTHON:
        s.problems.append(f"{distro} has Python {s.python or 'missing'}; the fine solver needs Python {PYTHON} (Ubuntu 24.04)")
    want = pinned().get("pyfr")
    if s.pyfr != want:
        s.problems.append(f"PyFR {want} is not set up in {distro} yet" + (f" (found {s.pyfr})" if s.pyfr else ""))
    return s


def status(distro=None, run=subprocess.run):
    """Where the fine solver stands on this computer."""
    if sys.platform != "win32":
        return Status(problems=["WSL exists only on Windows"])
    names = distros(run)
    if not names:
        return Status(problems=["WSL has no Linux distribution. Install one with: wsl --install -d Ubuntu-24.04"])
    distro = distro or names[0]
    if distro not in names:
        return Status(distro, problems=[f"WSL has no distribution named {distro}"])
    code, out, err = _wsl(["bash", "-s"], distro, run=run, script=PROBE)
    if code != 0:
        return Status(distro, problems=[f"WSL did not answer: {(err or out).strip()[:300]}"])
    return parse(out, distro)


SETUP = r"""
set -e
V="$HOME/__VENV__"
W="$1"
REQ="$2"
echo "step 1 of 3"
if [ ! -x "$V/bin/python" ]; then python3 -m venv --without-pip "$V"; fi
echo "step 2 of 3"
if ! "$V/bin/python" -m pip --version >/dev/null 2>&1; then
  if [ -n "$W" ]; then "$V/bin/python" "$(ls "$W"/pip-*.whl | head -1)/pip" install --quiet --no-index --find-links "$W" pip
  else curl -sSL https://bootstrap.pypa.io/get-pip.py -o /tmp/rcsrange-get-pip.py && "$V/bin/python" /tmp/rcsrange-get-pip.py --quiet; fi
fi
echo "step 3 of 3"
if [ -n "$W" ]; then "$V/bin/python" -m pip install --quiet --no-index --find-links "$W" -r "$REQ"
else "$V/bin/python" -m pip install --quiet -r "$REQ"; fi
"$V/bin/python" -c "import pyfr, mpi4py.MPI; print('ready', pyfr.__version__)"
""".replace("__VENV__", VENV)


def setup(distro, folder: Path, progress=None, stop=None):
    """Make or update the venv in a distribution. folder: a Windows folder for the script and its log."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "setup_pyfr.sh"
    script.write_bytes(SETUP.replace("\r\n", "\n").encode("utf-8"))
    w = wheels()
    argv = ["bash", solvers.wsl_path(script), solvers.wsl_path(w) if w else "", solvers.wsl_path(root() / "requirements-wsl.txt")]
    step = re.compile(r"step (\d) of (\d)")

    def share(line):
        m = step.search(line)
        return (int(m.group(1)) - 1) / int(m.group(2)) if m else None
    return solvers.Job(argv, folder, runner=solvers.Wsl(distro), progress_of=share, log_name="setup_pyfr.log").run(progress, stop)


def argv(s: Status, *args):
    """A PyFR command for a status that is ready, with the back end's libraries on the path."""
    libs = {"hip": "/opt/rocm/lib", "cuda": "/usr/local/cuda/lib64:/usr/lib/wsl/lib"}.get(s.backend)
    return ["env", *([f"PYFR_LIBRARY_PATH={libs}"] if libs else []), f"{s.home}/{VENV}/bin/pyfr", *args]


def job(s: Status, case: Path, *args, **kw):
    """solvers.Job for `pyfr <args>` in a case folder on a Windows drive."""
    return solvers.Job(argv(s, *args), case, runner=solvers.Wsl(s.distro), **kw)
