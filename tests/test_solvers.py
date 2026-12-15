"""Outside solvers run through one guarded interface (ROADMAP §16 milestone 1). The solver here is a small Python script."""
import sys
import threading
import time
from pathlib import Path

import pytest

from rcsrange import limits, solvers
from rcsrange.backend import Backend

FAKE = """
import os, sys, time
print("threads", os.environ.get("OMP_NUM_THREADS"), flush=True)
if sys.platform == "win32":
    import ctypes
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.GetPriorityClass.argtypes = [ctypes.c_void_p]
    print("priority", hex(k.GetPriorityClass(k.GetCurrentProcess())), flush=True)
steps = int(sys.argv[1])
for i in range(steps):
    print(f"iter {i + 1} of {steps}", flush=True)
    time.sleep(float(sys.argv[2]))
sys.exit(int(sys.argv[3]))
"""


def _job(tmp_path, steps=3, wait=0.0, code=0, **kw):
    script = tmp_path / "fake_solver.py"
    script.write_text(FAKE, encoding="utf-8")

    def share(line):
        if line.startswith("iter "):
            i, _, n = line.split()[1:4]
            return int(i) / int(n)
    return solvers.Job([sys.executable, "-I", str(script), str(steps), str(wait), str(code)], tmp_path / "case",
                       progress_of=share, **kw)


def test_runs_capped_below_normal_and_reports_progress(tmp_path):
    seen = []
    text = _job(tmp_path).run(seen.append, lock_path=tmp_path / "lock")
    assert seen == pytest.approx([1 / 3, 2 / 3, 1.0])
    assert f"threads {limits.max_workers()}" in text
    if sys.platform == "win32":                                        # the solver asks for no class of its own (normal from
        assert "priority 0x4000" in text                               # the program); under the test runner it inherits
        assert not limits.child_flags() & 0x4000                       # BELOW_NORMAL_PRIORITY_CLASS from it
    assert (tmp_path / "case" / "solver.log").read_text(encoding="utf-8") == text


def test_failure_shows_the_last_lines(tmp_path):
    with pytest.raises(solvers.Failed, match="code 3(.|\n)*iter 2 of 2"):
        _job(tmp_path, steps=2, code=3).run(lock_path=tmp_path / "lock")


def test_stop_ends_the_whole_run(tmp_path):
    job = _job(tmp_path, steps=200, wait=.05)
    flag = threading.Event()
    threading.Timer(.8, flag.set).start()
    t = time.time()
    with pytest.raises(solvers.Stopped):
        job.run(stop=flag.is_set, lock_path=tmp_path / "lock")
    assert time.time() - t < 6


def test_memory_limits_refuse_before_starting(tmp_path):
    job = _job(tmp_path, ram=60 * 2 ** 30, memory=lambda: (64 * 2 ** 30, 32 * 2 ** 30))
    with pytest.raises(limits.Refused, match="memory"):
        job.run(lock_path=tmp_path / "lock")
    assert not (tmp_path / "case").exists()
    with pytest.raises(limits.Refused, match="graphics card"):
        _job(tmp_path, vram=23 * 2 ** 30, card_memory=24 * 2 ** 30).run(lock_path=tmp_path / "lock")


def test_one_heavy_job_at_a_time(tmp_path):
    lock = tmp_path / "lock"
    first = _job(tmp_path, steps=10, wait=.1)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("a", first.run(lock_path=lock)))
    t.start()
    time.sleep(.3)                                                       # the first holds the lock now
    (tmp_path / "b").mkdir()
    second = _job(tmp_path / "b", steps=1)
    with pytest.raises(solvers.Stopped):                                 # it waits, and stopping while waiting gives up
        second.run(stop=lambda: True, lock_path=lock)
    assert not (tmp_path / "b" / "case" / "solver.log").exists()         # it never started
    t.join()
    assert "iter 10 of 10" in out["a"]


def test_wsl_and_container_commands(tmp_path):
    case = Path("C:/Users/x/AppData/Local/RCS/case 1")
    w = solvers.Wsl("Ubuntu")
    assert w.command(["SU2_CFD", "run.cfg"], case) == ["wsl.exe", "-d", "Ubuntu", "--cd", "/mnt/c/Users/x/AppData/Local/RCS/case 1",
                                                       "--", "SU2_CFD", "run.cfg"]
    assert w.path(case / "mesh.su2", case) == "/mnt/c/Users/x/AppData/Local/RCS/case 1/mesh.su2"
    with pytest.raises(ValueError):
        solvers.wsl_path("\\\\server\\share\\x")
    c = solvers.Container("su2code/su2:8", Backend.ROCM, engine="docker")
    cmd = c.command(["SU2_CFD", "run.cfg"], case)
    assert cmd[:3] == ["docker", "run", "--rm"] and "--device=/dev/kfd" in cmd and cmd[-3:] == ["su2code/su2:8", "SU2_CFD", "run.cfg"]
    assert "--gpus" in solvers.Container("x", Backend.CUDA, engine="docker").command([], case)
    assert c.path(case / "out" / "flow.vtu", case) == "/work/out/flow.vtu"
    gone = solvers.Container("x")
    gone.engine = None
    assert gone.available() == (False, "Neither Docker nor Podman is installed")


def test_unavailable_runner_is_refused(tmp_path):
    class Gone(solvers.Runner):
        name = "nowhere"

        def available(self):
            return False, "not installed"
    with pytest.raises(limits.Refused, match="nowhere: not installed"):
        _job(tmp_path, runner=Gone()).run(lock_path=tmp_path / "lock")
