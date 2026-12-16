"""Every process the program starts, so that none outlives it (user, 2026-12-15; a helper of 0.1.6.5 once kept 2.4 GB
after its window had closed).

Processes are started only through this module, which keeps them on one list until they end. Three safeguards, none of
which needs the others:

- end_all(), called when the window closes, kills everything on the list and whatever those processes started.
- Our own helpers (apart) watch the main process from a thread and end themselves when it is gone. They wait on the
  process itself (multiprocessing's handle to it), not on its number, which Windows may give to another program.
- On Windows every process is put in a job object, which Windows empties when the main process ends, however it ends.
  This covers the outside solvers, which cannot watch for us. Only processes started here go in, so a browser or a folder
  the user opens from the program stays open.

A solver inside WSL is a Linux process that none of this reaches: solvers.Wsl gives it a guard of its own.
"""
import ctypes
import multiprocessing as mp
import os
import queue
import signal
import subprocess
import sys
import threading
import time

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_lock = threading.RLock()
_running = {}                               # pid: subprocess.Popen or multiprocessing.Process
_closing = False


class Closing(RuntimeError):
    """The program is ending, so nothing new is started."""


class Died(RuntimeError):
    """A helper ended without an answer."""


def running():
    """What is on the list and still runs."""
    with _lock:
        for pid, p in list(_running.items()):
            if not _alive(p):
                del _running[pid]
        return list(_running.values())


def _alive(p):
    return p.poll() is None if isinstance(p, subprocess.Popen) else p.is_alive()


def _start(make):
    """Start a process and put it on the list, as one step, so that end_all cannot miss one."""
    with _lock:
        if _closing:
            raise Closing("The program is closing")
        p = make()
        _running[p.pid] = p
        try:
            _into_job(p.pid)
        except OSError:
            if _alive(p):                                         # one that has already ended cannot be put in a job
                kill(p)
                raise
        return p


def popen(cmd, **kw):
    """subprocess.Popen, on the list."""
    return _start(lambda: subprocess.Popen(cmd, **kw))


def run(cmd, input=None, capture_output=False, timeout=None, **kw):
    """subprocess.run, on the list. At the time limit everything the command started ends too."""
    if input is not None:
        kw["stdin"] = subprocess.PIPE
    if capture_output:
        kw["stdout"] = kw["stderr"] = subprocess.PIPE
    if sys.platform != "win32":
        kw.setdefault("start_new_session", True)
    p = popen(cmd, **kw)
    try:
        with p:
            try:
                out, err = p.communicate(input, timeout=timeout)
            except BaseException:
                kill(p)
                raise
        return subprocess.CompletedProcess(cmd, p.returncode, out, err)
    finally:
        forget(p)


def forget(p):
    """Take a process that has ended off the list."""
    with _lock:
        if _running.get(p.pid) is p and not _alive(p):
            del _running[p.pid]


def kill(p):
    """End a process and everything it started."""
    if _alive(p):
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW)
        elif isinstance(p, subprocess.Popen) and os.getpgid(p.pid) == p.pid:
            os.killpg(p.pid, signal.SIGKILL)
        if _alive(p):
            p.kill()
    if isinstance(p, subprocess.Popen):
        p.wait(10)
    else:
        p.join(10)
    forget(p)


def end_all(final=False):
    """End everything on the list. final: the program itself is ending, so nothing may be started any more."""
    global _closing
    with _lock:
        _closing = _closing or final
        left = running()
    for p in left:
        kill(p)


# ---------------------------------------------------------------- our own helpers


def _watch():
    """End this process as soon as the one that started it is gone."""
    parent = mp.parent_process()

    def wait():
        parent.join()
        os._exit(1)                                               # at once, whatever the main thread is calculating
    threading.Thread(target=wait, daemon=True, name="watch the main process").start()


def _child(q, fn, args):
    _watch()
    fn(q, *args)


SAYS = "progress"                                                 # (SAYS, ...) in the queue is news on the way, not the answer


def apart(fn, args, seconds=None, stop=lambda: False, progress=None):
    """fn(q, *args) in a helper process; returns the one thing it puts in the queue q. Raises TimeoutError after `seconds`,
    simulate.Cancelled once stop() is true, and Died if the helper ends without an answer. progress(*rest) is called for
    every (SAYS, *rest) it puts there before."""
    from .simulate import Cancelled

    def halted():
        if stop():
            raise Cancelled
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    p = _helper(ctx, (q, fn, args))
    try:
        got = _answer(p, q, halted, progress, seconds)
        p.join(10)
        return got
    finally:
        kill(p)
        q.close()


def _helper(ctx, args):
    def make():
        p = ctx.Process(target=_child, args=args, daemon=True)
        p.start()
        return p
    return _start(make)


def _answer(p, q, look, progress=None, seconds=None):
    """The next thing the helper p puts in q that is not news. look() is called several times a second and may raise."""
    end = None if seconds is None else time.monotonic() + seconds
    while True:
        ended = not p.is_alive()                                  # asked before looking, so that a last answer is not missed
        try:
            got = q.get(timeout=.2)
        except queue.Empty:
            look()
            if ended:
                raise Died(f"exit code {p.exitcode}") from None
            if end is not None and time.monotonic() > end:
                raise TimeoutError(f"longer than {seconds:.0f} s") from None
            continue
        if not (isinstance(got, tuple) and got and isinstance(got[0], str) and got[0] == SAYS):
            return got
        if progress:
            progress(*got[1:])
        look()


class Helper:
    """A helper process that keeps what it has made ready and answers one question after another. It runs
    fn(ask, q, halt, *args): ask.get() is the next question, q takes the answer, and halt is an event that is set when the
    answer is no longer wanted, upon which fn still puts something in q."""

    def __init__(self, fn, args=()):
        ctx = mp.get_context("spawn")
        self.asks, self.q, self.halt = ctx.Queue(), ctx.Queue(), ctx.Event()
        self.p = _helper(ctx, (self.q, _keep, (fn, self.asks, self.halt, args)))

    def ask(self, what, stop=lambda: False, progress=None):
        self.halt.clear()
        self.asks.put(what)
        return self.answer(stop, progress)

    def answer(self, stop=lambda: False, progress=None):
        return _answer(self.p, self.q, lambda: stop() and self.halt.set(), progress)

    def close(self):
        kill(self.p)
        for q in (self.asks, self.q):
            q.cancel_join_thread()
            q.close()


def _keep(q, fn, asks, halt, args):
    fn(asks, q, halt, *args)


# ---------------------------------------------------------------- Windows job object

_job = None                                                       # its handle, open for as long as the program runs


def _into_job(pid):
    """Put a process in the job that Windows ends together with this program. What it starts joins by itself."""
    global _job
    if sys.platform != "win32":
        return
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.OpenProcess.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.CloseHandle.argtypes = [w.HANDLE]
    if _job is None:
        class Basic(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", w.DWORD), ("least", ctypes.c_size_t),
                        ("most", ctypes.c_size_t), ("processes", w.DWORD), ("affinity", ctypes.c_size_t), ("priority", w.DWORD),
                        ("scheduling", w.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
        job = k.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        x = Extended()
        x.basic.flags = 0x2000                                    # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k.SetInformationJobObject(job, 9, ctypes.byref(x), ctypes.sizeof(x)):      # 9: extended limits
            e = ctypes.WinError(ctypes.get_last_error())
            k.CloseHandle(job)
            raise e
        _job = job
    h = k.OpenProcess(0x0100 | 0x0001, False, pid)                # PROCESS_SET_QUOTA, PROCESS_TERMINATE
    if not h:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not k.AssignProcessToJobObject(_job, h):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        k.CloseHandle(h)
