"""The backend detector, from recorded probes, so it passes with no graphics card (ROADMAP §16 milestone 1)."""
import subprocess
from pathlib import Path

import pytest

from rcsrange import backend as B

HERE = Path(__file__).parent / "fixtures" / "backend"


def found(name):
    return B.detect(B.Probe.from_json((HERE / name).read_text(encoding="utf-8")))


def test_amd_on_windows_uses_hip():
    f = found("amd_windows_rx7900xtx.json")
    assert f.backend is B.Backend.ROCM and f.opencl
    assert f.device.name == "AMD Radeon RX 7900 XTX"
    assert 23 * 2 ** 30 < f.device.memory < 25 * 2 ** 30


def test_nvidia_uses_cuda():
    f = found("nvidia_windows.json")
    assert f.backend is B.Backend.CUDA
    assert f.device.memory == 24564 * 2 ** 20


def test_linux_rocm_needs_the_kernel_driver():
    assert found("amd_linux_rocm.json").backend is B.Backend.ROCM
    f = found("amd_linux_no_kfd.json")
    assert f.backend is B.Backend.CPU
    assert any("/dev/kfd" in w for w in f.why)


def test_no_card_falls_back_to_the_processor():
    f = found("cpu_only.json")
    assert f.backend is B.Backend.CPU and f.device is None and not f.opencl
    assert any("PLATFORM_NOT_FOUND" in w for w in f.why)


def test_the_card_with_most_memory_wins_whoever_made_it():
    f = found("nvidia_and_amd.json")
    assert f.backend is B.Backend.ROCM
    assert [d.backend for d in f.devices] == [B.Backend.ROCM, B.Backend.CUDA]


def test_a_broken_tool_is_reported_not_hidden():
    f = found("nvidia_smi_broken.json")
    assert f.backend is B.Backend.CPU and f.opencl                     # the Intel card still serves our OpenCL kernels
    assert any("couldn't communicate" in w for w in f.why)


def test_probe_records_tool_failures(monkeypatch):
    monkeypatch.setattr(B, "_tool", lambda name, extra=(): f"C:/tools/{name}.exe" if name == "nvidia-smi" else None)

    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 9, "", "NVIDIA-SMI has failed")
    p = B.probe(run)
    assert p.nvidia_smi is None
    assert p.errors and "exited with 9" in p.errors[0]


def test_round_trip():
    p = B.Probe.from_json((HERE / "amd_windows_rx7900xtx.json").read_text(encoding="utf-8"))
    assert B.Probe.from_json(p.to_json()) == p


@pytest.mark.parametrize("name", sorted(p.name for p in HERE.glob("*.json")))
def test_every_fixture_gives_a_reason(name):
    assert found(name).why
