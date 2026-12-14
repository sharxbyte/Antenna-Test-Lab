"""Limits on the computer's resources for outside solvers, so the desktop never locks up (AGENTS.md, ROADMAP §15).

The same rules as the development tools' .claude/guardrails.py, which the installed program does not carry: below-normal
priority, at most min(logical cores - 4, physical cores - 2) threads, no start that would pass 88% of the memory, one heavy
job at a time machine-wide (the same lock file, so a test run and a solver never overlap), and less than 90% of the card's
memory.
"""
import contextlib
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAM_MAX_USED = .88
VRAM_MAX_SHARE = .90
LOCK_FILE = Path(tempfile.gettempdir()) / "agent_heavy_job.lock"
LOCK_ENV = "GUARDRAIL_LOCK_HELD"
THREAD_VARS = ("OMP_NUM_THREADS", "RAYON_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_MAX_THREADS")


class Refused(Exception):
    """A job that would pass a limit. The message says which, in words for the window."""


def physical_cores():
    """Physical core count on Windows, else None."""
    if sys.platform != "win32":
        return None
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    n = ctypes.c_ulong(0)
    k.GetLogicalProcessorInformationEx(0, None, ctypes.byref(n))        # 0 = RelationProcessorCore; asks for the size
    buf = ctypes.create_string_buffer(n.value)
    if not k.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(n)):
        raise ctypes.WinError(ctypes.get_last_error())
    count = off = 0
    while off < n.value:                                                  # records of varying size: DWORD kind, DWORD size
        count += 1
        off += int.from_bytes(buf.raw[off + 4:off + 8], "little")
    return count


def max_workers():
    logical = os.cpu_count() or 1
    phys = physical_cores()
    return max(1, logical - 4 if phys is None else min(logical - 4, phys - 2))


def limited_env(base=None):
    """A copy of the environment with every thread pool capped."""
    env = dict(os.environ if base is None else base)
    n = str(max_workers())
    for var in THREAD_VARS:
        env[var] = n
    env["GUARDRAIL_MAX_WORKERS"] = n
    return env


def child_flags():
    """Windows creation flags for a solver: below-normal priority, no console window, its own group so it can be stopped."""
    if sys.platform != "win32":
        return 0
    return subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP


def ram():
    """(total, available) bytes of memory."""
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


def check_ram(projected, memory=ram):
    total, avail = memory()
    used = (total - avail + projected) / total
    if used > RAM_MAX_USED:
        raise Refused(f"This run needs about {projected / 2 ** 30:.1f} GB of memory, which would bring the computer to {used:.0%} "
                      f"(the limit is {RAM_MAX_USED:.0%}; {avail / 2 ** 30:.1f} GB free of {total / 2 ** 30:.1f} GB). "
                      "Choose a coarser setting or close other programs")


def check_vram(projected, card_memory):
    """card_memory: bytes on the card, or 0 when unknown (then nothing is checked)."""
    if card_memory and projected > VRAM_MAX_SHARE * card_memory:
        raise Refused(f"This run needs about {projected / 2 ** 30:.1f} GB on the graphics card, more than {VRAM_MAX_SHARE:.0%} of its "
                      f"{card_memory / 2 ** 30:.1f} GB. Choose a coarser setting")


@contextlib.contextmanager
def heavy_lock(stop=lambda: False, poll=.5, path=None):
    """One heavy job at a time on this computer: yields True once it is this job's turn, or False if stop() turned true
    while waiting. A process started by one that holds the lock (its pid in LOCK_ENV) goes ahead. Threads of one process
    queue like separate programs, because each opens the lock file anew."""
    held = os.environ.get(LOCK_ENV)
    if path is None and held and held != str(os.getpid()):
        yield True
        return
    f = open(path or LOCK_FILE, "a+")
    try:
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if stop():
                    yield False
                    return
                time.sleep(poll)
        try:
            yield True
        finally:
            if sys.platform == "win32":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)
    finally:
        f.close()
