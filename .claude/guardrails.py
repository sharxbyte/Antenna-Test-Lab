"""System resource guardrails for tests, solvers and subagents (see AGENTS.md / CLAUDE.md).

- CPU: run at High priority; cap workers at min(logical - 4, physical - 2).
- RAM: refuse to start when total use would pass 88 %.
- GPU / heavy jobs: one at a time, machine-wide, through a lock file.
- VRAM: peak below 21.5 GB (10 % of 24 GB free); exported as GUARDRAIL_VRAM_BYTES for solvers to size chunks.
"""
import contextlib
import ctypes
import os
import sys
import tempfile
import time
from pathlib import Path

RAM_MAX_USED = 0.88
VRAM_MAX_BYTES = int(21.5 * 2**30)
HIGH_PRIORITY_CLASS = 0x80                       # user, 2026-12-16: high or real time is fine; below normal made builds and tests slow
LOCK_FILE = Path(tempfile.gettempdir()) / "agent_heavy_job.lock"
LOCK_ENV = "GUARDRAIL_LOCK_HELD"
THREAD_VARS = ("OMP_NUM_THREADS", "RAYON_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
               "NUMEXPR_MAX_THREADS", "RUST_TEST_THREADS", "PYTEST_XDIST_AUTO_NUM_WORKERS")


def physical_cores() -> int | None:
    """Physical core count on Windows, else None."""
    if sys.platform != "win32":
        return None
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    n = ctypes.c_ulong(0)
    k.GetLogicalProcessorInformationEx(0, None, ctypes.byref(n))        # 0 = RelationProcessorCore; asks for size
    buf = ctypes.create_string_buffer(n.value)
    if not k.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(n)):
        raise ctypes.WinError(ctypes.get_last_error())
    count = off = 0
    while off < n.value:                                                  # variable-size records: DWORD kind, DWORD size
        count += 1
        off += int.from_bytes(buf.raw[off + 4:off + 8], "little")
    return count


def max_workers() -> int:
    logical = os.cpu_count() or 1
    phys = physical_cores()
    cap = logical - 4 if phys is None else min(logical - 4, phys - 2)
    return max(1, cap)


def limited_env(base: dict | None = None) -> dict:
    """A copy of the environment with every thread-pool variable set to the worker cap."""
    env = dict(os.environ if base is None else base)
    n = str(max_workers())
    for var in THREAD_VARS:
        env[var] = n
    env["GUARDRAIL_MAX_WORKERS"] = n
    env["GUARDRAIL_VRAM_BYTES"] = str(VRAM_MAX_BYTES)
    return env


def apply_env() -> None:
    os.environ.update(limited_env())


def lower_priority() -> None:
    """Put this process (and the children it starts) at High priority on Windows. (The name is kept for its callers.)"""
    if sys.platform == "win32":
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        if not k.SetPriorityClass(k.GetCurrentProcess(), HIGH_PRIORITY_CLASS):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.nice(5)


def ram() -> tuple[int, int]:
    """(total, available) bytes of physical memory."""
    if sys.platform == "win32":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong)] + [(f"_{i}", ctypes.c_ulonglong) for i in range(5)]
        s = Status()
        s.length = ctypes.sizeof(s)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
            raise ctypes.WinError()
        return s.total, s.avail
    page = os.sysconf("SC_PAGE_SIZE")
    return os.sysconf("SC_PHYS_PAGES") * page, os.sysconf("SC_AVPHYS_PAGES") * page


def check_ram(projected_bytes: int = 0) -> None:
    """Raise if starting a job of projected_bytes would push RAM use above 88 %."""
    total, avail = ram()
    used = (total - avail + projected_bytes) / total
    if used > RAM_MAX_USED:
        raise MemoryError(f"RAM guardrail: projected use {used:.0%} > {RAM_MAX_USED:.0%} "
                          f"({avail / 2**30:.1f} GiB free of {total / 2**30:.1f} GiB); downscale or wait.")


@contextlib.contextmanager
def heavy_lock(poll: float = 2.0):
    """Machine-wide lock: one heavy test suite / solver / GPU job at a time. Re-entrant across child processes."""
    if os.environ.get(LOCK_ENV):
        yield
        return
    f = open(LOCK_FILE, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt
            while True:
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(poll)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        os.environ[LOCK_ENV] = str(os.getpid())
        try:
            yield
        finally:
            os.environ.pop(LOCK_ENV, None)
            if sys.platform == "win32":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        f.close()


def guard_process(projected_ram_bytes: int = 0) -> None:
    """One call for a runner script: lower priority, cap threads, check RAM."""
    lower_priority()
    apply_env()
    check_ram(projected_ram_bytes)
