"""One way to run an outside solver, whatever starts it: a program on this computer (the default), WSL2, or a container
(ROADMAP §15, §16 milestone 1).

A Job prepares nothing itself: the solver's own module writes the case folder and gives the command, the memory it expects
and a function that reads progress from the solver's output. The Job checks the limits (limits.py), waits its turn for the
one heavy job allowed at a time, starts the solver at its parent's priority with capped threads, follows its output into a
log, and stops the whole process tree when asked.
"""
import os
import queue
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from . import limits, procs
from .backend import Backend


class Stopped(Exception):
    pass


class Failed(Exception):
    """The solver ended with an error. The message ends with the last lines it printed."""


class Runner:
    name = "runner"
    guarded = False                                       # whether its solvers run where procs cannot end them, under GUARD

    def available(self):
        """(usable, why not)."""
        raise NotImplementedError

    def command(self, argv, case: Path):
        raise NotImplementedError

    def path(self, p: Path, case: Path):
        """How the solver sees a file of the case."""
        raise NotImplementedError


class Native(Runner):
    """The solver as a program on this computer."""
    name = "native"

    def available(self):
        return True, ""

    def command(self, argv, case):
        return list(argv)

    def path(self, p, case):
        return str(p)


def wsl_path(p):
    """C:\\a\\b -> /mnt/c/a/b."""
    w = PureWindowsPath(p)
    if not w.drive or w.drive.startswith("\\\\"):
        raise ValueError(f"{p} is not on a drive letter, so WSL cannot reach it by /mnt")
    return "/mnt/" + w.drive[0].lower() + "/" + "/".join(w.parts[1:])


# Run inside Linux, where ending wsl.exe may leave the solver running: the solver gets a process group of its own, which is
# ended as soon as this script's input closes. The program holds the other end, so that happens however the program ends.
GUARD = """exec 3<&0
setsid "$@" </dev/null 3<&- &
solver=$!
( while read -r _ <&3; do :; done; kill -KILL -- "-$solver" ) >/dev/null 2>&1 &
guard=$!
exec 3<&-
wait "$solver"
code=$?
kill "$guard" 2>/dev/null
exit "$code"
"""
GUARD_NAME = "run_guarded.sh"


class Wsl(Runner):
    """The Linux build of a solver, inside WSL2."""
    name = "WSL2"
    guarded = True

    def __init__(self, distro=None, run=procs.run):
        self.distro, self._run = distro, run

    def available(self):
        if sys.platform != "win32":
            return False, "WSL2 exists only on Windows"
        exe = shutil.which("wsl")
        if not exe:
            return False, "WSL is not installed"
        r = self._run([exe, "--list", "--quiet"], stdin=subprocess.DEVNULL, capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        names = [n for n in r.stdout.decode("utf-16-le", "replace").replace("\x00", "").split() if n] if r.returncode == 0 else []
        if not names:
            return False, "WSL has no Linux distribution installed"
        if self.distro and self.distro not in names:
            return False, f"WSL has no distribution named {self.distro}"
        return True, ""

    def command(self, argv, case):
        head = ["wsl.exe"] + (["-d", self.distro] if self.distro else [])
        return head + ["--cd", wsl_path(case), "--", *argv]

    def path(self, p, case):
        return wsl_path(p)


class Container(Runner):
    """The solver in a container image, with the case folder mounted at /work."""
    name = "container"

    def __init__(self, image, backend=Backend.CPU, engine=None):
        self.image, self.backend = image, backend
        self.engine = engine or shutil.which("docker") or shutil.which("podman")

    def available(self):
        if not self.engine:
            return False, "Neither Docker nor Podman is installed"
        return True, ""

    def gpu_flags(self):
        if self.backend is Backend.CUDA:
            return ["--gpus", "all"]
        if self.backend is Backend.ROCM:
            return ["--device=/dev/kfd", "--device=/dev/dri", "--group-add", "video"]
        return []

    def command(self, argv, case):
        return [self.engine or "docker", "run", "--rm", "-v", f"{case}:/work", "-w", "/work", *self.gpu_flags(), self.image, *argv]

    def path(self, p, case):
        return "/work/" + Path(p).relative_to(case).as_posix()


@dataclass
class Job:
    argv: list                                           # the solver and its arguments, as the runner's world sees them
    case: Path                                           # folder with the case; the log is written here
    runner: Runner = field(default_factory=Native)
    ram: int = 0                                         # bytes the solver is expected to need
    vram: int = 0                                        # bytes on the card
    card_memory: int = 0                                 # bytes the card has, 0 for the processor
    progress_of: object = None                           # line -> share done (0..1) or None
    log_name: str = "solver.log"
    memory: object = limits.ram                          # for tests

    def check(self):
        ok, why = self.runner.available()
        if not ok:
            raise limits.Refused(f"Cannot use {self.runner.name}: {why}")
        limits.check_ram(self.ram, self.memory)
        limits.check_vram(self.vram, self.card_memory)

    def run(self, progress=None, stop=None, lock_path=None):
        """Run to the end. Returns the log's text. Raises Stopped, Failed or limits.Refused."""
        stop = stop or (lambda: False)
        self.check()
        self.case.mkdir(parents=True, exist_ok=True)
        with limits.heavy_lock(stop, path=lock_path) as got:
            if not got:
                raise Stopped
            return self._run(progress, stop)

    def _run(self, progress, stop):
        argv = self.argv
        if self.runner.guarded:
            (self.case / GUARD_NAME).write_bytes(GUARD.encode("ascii"))
            argv = ["bash", self.runner.path(self.case / GUARD_NAME, self.case), *argv]
        cmd = self.runner.command(argv, self.case)
        log = open(self.case / self.log_name, "w", encoding="utf-8", errors="replace")
        try:
            p = procs.popen(cmd, cwd=self.case, env={**limits.limited_env(), limits.LOCK_ENV: str(os.getpid())}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.PIPE if self.runner.guarded else subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                            creationflags=limits.child_flags(), start_new_session=sys.platform != "win32")
        except OSError as e:
            log.close()
            raise Failed(f"The solver could not be started ({cmd[0]}): {e}") from e
        lines, tail = queue.Queue(), []
        reader = threading.Thread(target=lambda: [lines.put(l) for l in p.stdout] + [lines.put(None)], daemon=True)
        reader.start()
        try:
            while True:
                try:
                    line = lines.get(timeout=.2)
                except queue.Empty:
                    if stop():
                        raise Stopped
                    continue
                if line is None:
                    break
                log.write(line)
                tail = (tail + [line.rstrip()])[-20:]
                if progress and self.progress_of:
                    share = self.progress_of(line)
                    if share is not None:
                        progress(min(max(share, 0.0), 1.0))
                if stop():
                    raise Stopped
            code = p.wait()
        finally:
            if p.stdin:
                p.stdin.close()                           # the guard inside WSL ends the solver on this
            procs.kill(p)                                 # nothing to do after a normal end
            log.close()
        if code != 0:
            raise Failed(f"The solver stopped with code {code}. Its last lines:\n" + "\n".join(tail))
        return (self.case / self.log_name).read_text(encoding="utf-8", errors="replace")
