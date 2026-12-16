"""Limits on the computer's resources, for the program and the outside solvers it starts (user rule, 2026-12-14).

The program uses the whole computer up to the limits: every thread but two cores' worth, normal priority (outside solvers
such as PyFR too), no start that would leave less than 10% of the memory or of the card's memory free, and while any of
processor, memory or card memory passes 85% in use, long jobs slow down (`breathe`) until it is back under. One heavy job
at a time machine-wide (the same lock file as the development tools, so a test run and a solver never overlap).

Tests keep the development rules of AGENTS.md: they run under quiet.py at below-normal priority, and a solver started
from them inherits it (Windows gives a child its parent's below-normal class when the child asks for none).
"""
import contextlib
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAM_MAX_USED = .90                    # a start may bring memory use to this share; 10% stays free
VRAM_MAX_SHARE = .90                  # and the card's memory to this share
BUSY = .85                            # past this share of processor, memory or card memory, long jobs slow down
FREE_CORES = 2                        # whole cores left to the rest of the computer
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
    """Threads the program and its solvers may use: all but FREE_CORES whole cores (with two threads to a core where the
    processor has them: 24 of 28 on a 20-core, 28-thread processor)."""
    logical = os.cpu_count() or 1
    phys = physical_cores() or logical
    per_core = -(-logical // phys)
    return max(1, logical - FREE_CORES * per_core)


def set_thread_env(env=None):
    """Thread pools of numpy's BLAS, OpenMP, rayon and numexpr sized to max_workers, unless already set. Must run before
    numpy is first imported (main.py does it first thing)."""
    env = os.environ if env is None else env
    n = str(max_workers())
    for var in THREAD_VARS:
        env.setdefault(var, n)
    return env


def limited_env(base=None):
    """A copy of the environment with every thread pool capped."""
    env = dict(os.environ if base is None else base)
    n = str(max_workers())
    for var in THREAD_VARS:
        env[var] = n
    env["GUARDRAIL_MAX_WORKERS"] = n
    return env


def child_flags():
    """Windows creation flags for a solver: no console window, its own group so it can be stopped. No priority class: it
    runs at normal priority from the program (user rule, 2026-12-14), and at below-normal under a test runner."""
    if sys.platform != "win32":
        return 0
    return subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP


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


# ---------------------------------------------------------------- how busy the computer is


class _Times(ctypes.Structure):
    _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]


_last_cpu = None


def cpu():
    """Share of the processor in use since the last call (0 to 1), or None where it cannot be read."""
    global _last_cpu
    if sys.platform != "win32":
        try:
            return min(1.0, os.getloadavg()[0] / (os.cpu_count() or 1))
        except OSError:
            return None
    idle, kernel, user = _Times(), _Times(), _Times()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    now = [(t.hi << 32) | t.lo for t in (idle, kernel, user)]     # kernel time includes idle time
    last, _last_cpu = _last_cpu, now
    if last is None:
        return None
    d_idle, d_all = now[0] - last[0], (now[1] - last[1]) + (now[2] - last[2])
    return None if d_all <= 0 else max(0.0, min(1.0, 1 - d_idle / d_all))


def ram_used():
    total, avail = ram()
    return (total - avail) / total


_pdh = None


def vram_used(card_memory=None):
    """Share of the graphics card's own memory in use, all programs together (Windows' "GPU Adapter Memory" counter), or
    None where it cannot be read. card_memory: bytes on the card (gpu.device().global_mem_size)."""
    global _pdh
    if sys.platform != "win32" or not card_memory:
        return None
    try:
        pdh = ctypes.windll.pdh
        if _pdh is None:
            q, c = ctypes.c_void_p(), ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, None, ctypes.byref(q)) or pdh.PdhAddEnglishCounterW(
                    q, "\\GPU Adapter Memory(*)\\Dedicated Usage", None, ctypes.byref(c)):
                _pdh = False
                return None
            _pdh = (q, c)
        if not _pdh:
            return None
        q, c = _pdh
        if pdh.PdhCollectQueryData(q):
            return None

        class Value(ctypes.Structure):
            _fields_ = [("status", ctypes.c_ulong), ("pad", ctypes.c_ulong), ("value", ctypes.c_longlong)]

        class Item(ctypes.Structure):
            _fields_ = [("name", ctypes.c_wchar_p), ("v", Value)]
        size, count = ctypes.c_ulong(0), ctypes.c_ulong(0)
        PDH_FMT_LARGE, MORE = 0x400, 0x800007D2
        if pdh.PdhGetFormattedCounterArrayW(c, PDH_FMT_LARGE, ctypes.byref(size), ctypes.byref(count), None) & 0xFFFFFFFF != MORE:
            return None
        buf = ctypes.create_string_buffer(size.value)
        if pdh.PdhGetFormattedCounterArrayW(c, PDH_FMT_LARGE, ctypes.byref(size), ctypes.byref(count), buf):
            return None
        items = ctypes.cast(buf, ctypes.POINTER(Item))
        most = max((items[i].v.value for i in range(count.value)), default=0)   # the adapter in use holds the most
        return most / card_memory
    except (OSError, AttributeError):
        return None


OWN_MARGIN = .05                      # processor share above the program's own allowance before it counts as busy


def _processor_load():
    """cpu(), scaled so that the program's own full allowance (max_workers of the logical threads, plus OWN_MARGIN) reads as
    exactly BUSY. Otherwise a job that rightly uses every thread it may (24 of 28 is 86%) would read as past BUSY from its own
    load, and breathe() would hold it back while nothing else was running."""
    x = cpu()
    if x is None:
        return None
    room = max(BUSY, max_workers() / (os.cpu_count() or 1) + OWN_MARGIN)
    return min(1.0, x * BUSY / room)


def busiest(card_memory=None):
    """(name, share) of the most loaded of processor, memory and card memory."""
    loads = {"processor": _processor_load(), "memory": ram_used(), "graphics memory": vram_used(card_memory)}
    name = max((k for k in loads if loads[k] is not None), key=loads.get)
    return name, loads[name]


ROOM = .75                            # share_out() adds another worker only while everything is under this share
GAIN = 1.02                           # ... and only while the last ones added made the work at least this much faster
STEP = 2                              # workers added at a time while it climbs
FLOOR = 7 / 8                         # share of the allowed workers it goes straight to (21 of 24), with no gain test (user, 2026-12-15)
_tuned: dict = {}                     # name -> workers the last run of that kind settled on, where the next one starts


def share_out(work, count, start=lambda: None, most=None, stop=None, progress=None, every=.4, load=None, name=None):
    """[work(state, i) for i in range(count)], as many at once as the computer has room for (user, 2026-12-15).

    It watches processor, memory and card memory (busiest). It goes straight up to FLOOR of the workers allowed, as long as
    none is past BUSY; above that it adds STEP workers at a time while all are under ROOM and the last ones still made the
    work faster (a card that is kept full already gains nothing from more). Past BUSY it takes one away and stops adding. With a name, the number it settled on is where the next run of that name begins, so the many small runs of one
    calculation do not each climb from a single thread again; it still climbs from there while that helps. start() makes what a thread needs for itself, such as a queue on the card. The work must
    spend its time outside Python (numpy, the card, compiled code), or the threads only wait for each other.
    stop() ends it with Cancelled; an error in one part ends all and is raised here."""
    import threading
    from .const import Cancelled
    load = load or (lambda: busiest()[1])
    most = min(most or max_workers(), count)
    out, lock, wake = [None] * count, threading.Lock(), threading.Event()
    floor = max(1, min(most, -(-most * 7 // 8)))
    first = max(1, min(most, _tuned.get(name, floor))) if count else 1
    at = dict(next=0, done=0, want=first, live=0)
    error = []

    def worker():
        try:
            state = start()
            while True:
                with lock:
                    if error or at["next"] >= count or at["live"] > at["want"]:
                        return
                    i = at["next"]
                    at["next"] += 1
                out[i] = work(state, i)
                with lock:
                    at["done"] += 1
        except BaseException as e:                               # raised again by the caller below
            error.append(e)
        finally:
            with lock:
                at["live"] -= 1
            wake.set()

    threads = []

    def add():
        with lock:
            at["live"] += 1
        threads.append(threading.Thread(target=worker, daemon=True))
        threads[-1].start()
    for _ in range(first if count else 0):
        add()
    done, since, best, settled = 0, time.monotonic(), 0.0, False
    while True:
        wake.wait(.05)
        wake.clear()
        with lock:
            now, live, left = at["done"], at["live"], at["next"] < count
        if not error:
            try:
                if progress and count:
                    progress(now / count)                        # it may raise, which is how the window cancels
                if stop and stop():
                    raise Cancelled
            except BaseException as e:                           # the threads end first; raised again below
                error.append(e)
        if not live:
            if error or not left:
                break
            add()                                                # the last one was taken away: one always goes on
            continue
        took = time.monotonic() - since
        if error or not left or took < every or now - done < 2 * live:
            continue
        rate, share = (now - done) / took, load()
        if share is not None and share > BUSY:
            at["want"], settled = max(1, live - 1), True
        elif not settled and live < floor:                       # the part it always reaches: no gain test
            for _ in range(min(STEP, floor - live)):
                at["want"] = live + 1
                live += 1
                add()
        elif not settled and live < most and (share is None or share < ROOM):
            if rate > GAIN * best:
                best = rate
                for _ in range(min(STEP, most - live)):
                    at["want"] = live + 1
                    live += 1
                    add()
            else:
                at["want"], settled = max(1, live - 1), True     # the last one did not help
        done, since = now, time.monotonic()
    for t in threads:
        t.join()
    if name and not error:
        _tuned[name] = at["want"]
    if error:
        raise error[0]
    return out


_last_breath = [0.0]


def breathe(stop=None, card_memory=None, every=1.0, most=30.0):
    """Called often from a long job: while processor, memory or card memory is past BUSY, wait (up to `most` seconds at a
    time) so the rest of the computer keeps working. Checks at most once every `every` seconds. Returns seconds waited."""
    now = time.monotonic()
    if now - _last_breath[0] < every:
        return 0.0
    _last_breath[0] = now
    waited = 0.0
    while waited < most and not (stop and stop()):
        name, share = busiest(card_memory)
        if share is None or share <= BUSY:
            break
        time.sleep(.25)
        waited += .25
    return waited
