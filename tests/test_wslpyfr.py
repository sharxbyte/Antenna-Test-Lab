"""Fine solver (PyFR in WSL): reading the probe, the commands it builds. No WSL needed except the last test."""
import subprocess
import sys
from pathlib import Path

import pytest

from rcsrange import wslpyfr as P

FIX = Path(__file__).parent / "fixtures" / "wsl"


def probe(**over):
    v = {"home": "/home/user", "python": "3.12", "pyfr": P.pinned()["pyfr"], "hip": "", "hipname": "", "cuda": "",
         "gcc": "/usr/bin/gcc"}
    v.update(over)
    return "\n".join(f"{k}={x}" for k, x in v.items()) + "\n"


def test_recorded_probe_from_this_pc_is_ready_on_hip():
    s = P.parse((FIX / "probe_ubuntu2404_rx7900xtx.txt").read_text(encoding="utf-8"), "Ubuntu-24.04")
    assert s.ready and s.backend == "hip" and s.card == "AMD Radeon RX 7900 XTX" and s.home == "/home/user"


def test_nvidia_card_name_is_trimmed():
    s = P.parse(probe(cuda="GPU 0: NVIDIA GeForce RTX 4090 (UUID: GPU-1234)"), "Ubuntu-24.04")
    assert s.ready and s.backend == "cuda" and s.card == "NVIDIA GeForce RTX 4090"


def test_no_card_falls_back_to_processor_as_a_note_not_a_problem():
    s = P.parse(probe(), "Ubuntu-24.04")
    assert s.ready and s.backend == "openmp" and "much slower" in s.note


def test_missing_pieces_are_named():
    s = P.parse(probe(python="", pyfr="", gcc=""), "Ubuntu-22.04")
    assert not s.ready and s.backend is None
    text = " ".join(s.problems)
    assert "no C compiler" in text and "Python missing" in text and "not set up in Ubuntu-22.04" in text


def test_old_pyfr_is_reported_with_its_version():
    s = P.parse(probe(hip="gfx1100", pyfr="2.0"), "Ubuntu-24.04")
    assert not s.ready and "(found 2.0)" in s.problems[0]


def test_command_puts_the_back_end_libraries_on_the_path():
    s = P.parse(probe(hip="gfx1100"), "Ubuntu-24.04")
    assert P.argv(s, "run", "-b", "hip", "m.pyfrm", "c.ini") == [
        "env", "PYFR_LIBRARY_PATH=/opt/rocm/lib", f"/home/user/{P.VENV}/bin/pyfr", "run", "-b", "hip", "m.pyfrm", "c.ini"]
    cpu = P.parse(probe(), "Ubuntu-24.04")
    assert P.argv(cpu, "run")[:2] == ["env", f"/home/user/{P.VENV}/bin/pyfr"]


def test_probe_is_sent_on_stdin_with_unix_line_ends():
    seen = {}

    def run(cmd, **kw):
        seen.update(cmd=cmd, input=kw["input"])
        return subprocess.CompletedProcess(cmd, 0, b"home=/h\n", b"")
    P._wsl(["bash", "-s"], "Ubuntu-24.04", run=run, script="echo a\r\necho b\r\n")
    assert seen["cmd"] == ["wsl.exe", "-d", "Ubuntu-24.04", "--", "bash", "-s"] and seen["input"] == b"echo a\necho b\n"


def test_every_pinned_package_has_a_wheel_when_built():
    w = P.wheels()
    if w is None:
        pytest.fail("No WSL wheels: run `python build.py wsl-wheels` first")
    names = {f.name.split("-")[0].lower().replace("_", "-") for f in w.glob("*.whl")}
    assert {k.replace("_", "-") for k in P.pinned()} <= names


@pytest.mark.skipif(sys.platform != "win32", reason="WSL exists only on Windows")
def test_status_on_this_pc():
    s = P.status()
    assert s.ready, s.problems


def test_a_program_without_a_console_can_still_ask_wsl():
    """Windows refused to start wsl.exe ("The handle is invalid") when the program's own input was not a real handle."""
    import ctypes
    if sys.platform != "win32":
        pytest.skip("Windows only")
    k = ctypes.windll.kernel32
    k.GetStdHandle.restype, k.SetStdHandle.argtypes = ctypes.c_void_p, (ctypes.c_ulong, ctypes.c_void_p)
    old = k.GetStdHandle(0xFFFFFFF6)                      # STD_INPUT_HANDLE, -10
    k.SetStdHandle(0xFFFFFFF6, 0x7FFC)
    try:
        assert isinstance(P.distros(), list)
        assert P.status().distro or P.status().problems
    finally:
        k.SetStdHandle(0xFFFFFFF6, old)
