"""No process the program starts outlives it (user, 2026-12-15)."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rcsrange import procs, solvers, wslpyfr

ROOT = Path(__file__).parent.parent

# a program with one helper of its own and one outside program, which prints their numbers and then waits
MAIN = """
import subprocess, sys, threading, time
from rcsrange import procs
from tests import test_procs as T
if __name__ == "__main__":
    if sys.argv[1] == "no job":
        procs._into_job = lambda pid: None
    threading.Thread(target=lambda: procs.apart(T.sleeper, ()), daemon=True).start()
    if sys.argv[1] != "no job":
        procs.popen([sys.executable, "-c", "import time; time.sleep(120)"])
    while len(procs.running()) < (1 if sys.argv[1] == "no job" else 2):
        time.sleep(.05)
    time.sleep(float(sys.argv[2]))
    print(*[p.pid for p in procs.running()], flush=True)
    time.sleep(120)
"""


def sleeper(q):
    time.sleep(120)


def answer(q, x):
    q.put(x * 2)


def silent(q):
    os._exit(7)


def alive(pid):
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True).stdout
        return f'"{pid}"' in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pids, seconds=8):
    end = time.time() + seconds
    while time.time() < end and any(map(alive, pids)):
        time.sleep(.2)
    return not any(map(alive, pids))


def test_a_helper_answers_and_leaves_the_list():
    assert procs.apart(answer, (21,)) == 42
    assert not procs.running()
    with pytest.raises(procs.Died, match="7"):
        procs.apart(silent, ())
    with pytest.raises(TimeoutError):
        procs.apart(sleeper, (), seconds=1)
    assert not procs.running()


def test_end_all_ends_everything():
    ps = [procs.popen([sys.executable, "-c", "import time; time.sleep(120)"]) for _ in range(2)]
    assert len(procs.running()) == 2
    procs.end_all()
    assert not procs.running() and gone([p.pid for p in ps])


@pytest.mark.parametrize("how, settle", [("job", 0), ("no job", 4)])
def test_nothing_is_left_when_the_program_is_killed(tmp_path, how, settle):
    """With the Windows job object, and without it, when the helper must notice by itself."""
    if how == "job" and sys.platform != "win32":
        pytest.skip("Windows only")
    f = tmp_path / "program.py"
    f.write_text(MAIN, encoding="utf-8")
    p = subprocess.Popen([sys._base_executable, str(f), how, str(settle)], stdout=subprocess.PIPE, text=True, cwd=ROOT,
                         env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), *sys.path])})
    pids = [int(x) for x in p.stdout.readline().split()]
    assert len(pids) == (2 if how == "job" else 1) and all(map(alive, pids))
    p.kill()                                                      # only the program itself, not what it started
    p.wait()
    assert gone(pids)


@pytest.mark.skipif(sys.platform != "win32", reason="WSL exists only on Windows")
@pytest.mark.parametrize("how", ["stop", "kill"])
def test_a_solver_inside_wsl_ends_too(tmp_path, how):
    names = wslpyfr.distros()
    if not names:
        pytest.skip("WSL has no distribution")
    mark = f"9{os.getpid()}" + ("1" if how == "stop" else "2")    # a length of sleep nothing else uses
    count = lambda: int(wslpyfr._wsl(["bash", "-s"], names[0], script=f"pgrep -fxc 'sleep {mark}'")[1].strip() or 0)
    job = solvers.Job(["sleep", mark], tmp_path / "case 1", runner=solvers.Wsl(names[0]))
    began, seen = time.time(), []

    def stop():
        if not seen:
            if not count() and time.time() - began < 40:          # WSL may first have to start
                return False
            seen.append(count())
            if how == "kill":
                procs.end_all()                                   # as when the window closes
        return how == "stop"
    with pytest.raises(solvers.Stopped if how == "stop" else solvers.Failed):
        job.run(stop=stop, lock_path=tmp_path / "lock")
    assert seen == [1]
    end = time.time() + 8
    while time.time() < end and count():
        time.sleep(.3)
    assert count() == 0


@pytest.mark.skipif(sys.platform != "win32", reason="WSL exists only on Windows")
def test_the_guard_passes_on_the_answer_and_the_exit_code(tmp_path):
    names = wslpyfr.distros()
    if not names:
        pytest.skip("WSL has no distribution")
    run = lambda *a: solvers.Job([*a], tmp_path / "case 1", runner=solvers.Wsl(names[0])).run(lock_path=tmp_path / "lock")
    assert run("echo", "hello").strip() == "hello"
    with pytest.raises(solvers.Failed, match="code 1"):
        run("false")
