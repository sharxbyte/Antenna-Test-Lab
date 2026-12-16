"""Runs a command on a hidden Windows desktop, so its windows never appear or take the keyboard and mouse.

    python quiet.py -m pytest          runs Python with those arguments
    python quiet.py some.exe check     runs a program
"""
import ctypes
import subprocess
import sys
from ctypes import wintypes as w
from pathlib import Path

ALL, INHERIT = 0x10000000, 0x100                         # GENERIC_ALL, STARTF_USESTDHANDLES
HIGH = 0x80                                              # HIGH_PRIORITY_CLASS (user, 2026-12-16: high or real time is fine, below normal slowed builds and tests); two cores' worth of threads stay free for the desktop


def _guardrails():
    """The shared resource limits in .claude/guardrails.py (thread caps, RAM check, one heavy job at a time)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("guardrails", Path(__file__).parent / ".claude" / "guardrails.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Start(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("_a", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR)] + [(n, w.DWORD) for n in "abcdefg"] + [
        ("flags", w.DWORD), ("show", w.WORD), ("_b", w.WORD), ("_c", ctypes.c_void_p), ("stdin", w.HANDLE), ("stdout", w.HANDLE),
        ("stderr", w.HANDLE)]


class _Proc(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def run(cmd, cwd=None):
    """Run cmd to its end, at High priority with capped threads, and return its exit code."""
    g = _guardrails()
    g.apply_env()                                        # the child inherits this environment
    g.check_ram()
    with g.heavy_lock():
        return _run(cmd, cwd)


def _run(cmd, cwd):
    user, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p]
    user.CreateDesktopW.restype, user.CloseDesktop.argtypes = w.HANDLE, [w.HANDLE]
    k.GetStdHandle.restype = w.HANDLE
    k.SetHandleInformation.argtypes = [w.HANDLE, w.DWORD, w.DWORD]
    k.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD, ctypes.c_void_p, w.LPCWSTR,
                                 ctypes.POINTER(_Start), ctypes.POINTER(_Proc)]
    k.WaitForSingleObject.argtypes, k.CloseHandle.argtypes = [w.HANDLE, w.DWORD], [w.HANDLE]
    k.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    name = "AntennaLabQuiet"
    desk = user.CreateDesktopW(name, None, None, 0, ALL, None)
    if not desk:
        raise ctypes.WinError(ctypes.get_last_error())
    s, p, code = _Start(), _Proc(), w.DWORD()
    s.cb, s.desktop, s.flags = ctypes.sizeof(s), name, INHERIT
    s.stdin, s.stdout, s.stderr = [k.GetStdHandle(w.DWORD(-n & 0xFFFFFFFF)) for n in (10, 11, 12)]
    for h in (s.stdin, s.stdout, s.stderr):
        if h:
            k.SetHandleInformation(h, 1, 1)
    try:
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(x) for x in cmd]))
        if not k.CreateProcessW(None, line, None, None, True, HIGH, None, str(cwd) if cwd else None, ctypes.byref(s), ctypes.byref(p)):
            raise ctypes.WinError(ctypes.get_last_error())
        while k.WaitForSingleObject(p.process, 500) == 258:             # wakes twice a second so Ctrl+C works
            pass
        k.GetExitCodeProcess(p.process, ctypes.byref(code))
        k.CloseHandle(p.thread)
        k.CloseHandle(p.process)
    finally:
        user.CloseDesktop(desk)
    return code.value


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    sys.exit(run([Path(a[0]).resolve()] + a[1:] if a[0].lower().endswith(".exe") else [sys.executable] + a))
