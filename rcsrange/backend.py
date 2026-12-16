"""Which kind of graphics card the outside solvers can use: Cuda (NVIDIA), Rocm (AMD, HIP) or Cpu (ROADMAP §15, §16).

The probe only collects what the system reports: OpenCL devices, `nvidia-smi`, `rocm-smi`, `hipInfo`, and on Linux
`/dev/kfd` and `/dev/dri`. `detect` turns a probe into a choice without running anything, so tests feed it recorded probes
and pass on a computer with no graphics card. The graphics card comes first; the processor only when no card is usable.
Our own kernels stay OpenCL whatever this says (gpu.py); this choice is for outside solvers' builds.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path

from . import procs

TIMEOUT = 10.0                         # seconds for each tool the probe runs


class Backend(Enum):
    CUDA = "Cuda"
    ROCM = "Rocm"
    CPU = "Cpu"


@dataclass
class Probe:
    """Raw answers from the system. None: the tool is not there. Text: what it printed."""
    system: str = sys.platform
    opencl: list = field(default_factory=list)          # [{"vendor", "name", "memory"}] for each OpenCL graphics device
    opencl_error: str | None = None
    nvidia_smi: str | None = None
    rocm_smi: str | None = None
    hipinfo: str | None = None
    kfd: bool = False                                    # /dev/kfd: the ROCm kernel driver (Linux)
    dri: bool = False                                    # /dev/dri: render nodes (Linux)
    errors: list = field(default_factory=list)           # tools that were found but failed, with what they said

    def to_json(self):
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text):
        return cls(**json.loads(text))


@dataclass
class Device:
    backend: Backend
    name: str
    memory: int                                          # bytes, 0 when unknown
    index: int = 0


@dataclass
class Found:
    backend: Backend
    device: Device | None                                # the card the outside solver should use, None on the processor
    devices: list                                        # every card found, best first
    opencl: bool                                         # our own OpenCL kernels have a card
    why: list                                            # how the choice was made, in words for the window


def _tool(name, extra=()):
    """Path of a tool on PATH or in the given folders, or None."""
    found = shutil.which(name)
    if found:
        return found
    for d in extra:
        p = Path(d) / (name + (".exe" if sys.platform == "win32" else ""))
        if p.is_file():
            return str(p)
    return None


def _run(path, args, errors, run):
    try:
        r = run([path, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        errors.append(f"{Path(path).name}: {e}")
        return None
    if r.returncode != 0:
        errors.append(f"{Path(path).name} exited with {r.returncode}: {(r.stderr or r.stdout).strip()[:300]}")
        return None
    return r.stdout


def probe(run=procs.run):
    """Ask the system. Nothing here decides; see detect()."""
    p = Probe(system=sys.platform)
    try:
        import pyopencl as cl
        for plat in cl.get_platforms():
            for d in plat.get_devices(cl.device_type.GPU):
                p.opencl.append(dict(vendor=plat.vendor, name=d.name.strip(), memory=int(d.global_mem_size)))
    except ImportError as e:
        p.opencl_error = f"pyopencl is not installed: {e}"
    except Exception as e:                                # an OpenCL driver that is missing or broken raises its own types
        p.opencl_error = f"{type(e).__name__}: {e}"
    smi = _tool("nvidia-smi")
    if smi:
        p.nvidia_smi = _run(smi, ["--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], p.errors, run)
    rsmi = _tool("rocm-smi")
    if rsmi:
        p.rocm_smi = _run(rsmi, ["--showproductname"], p.errors, run)
    hip = [Path(os.environ[k]) / "bin" for k in ("HIP_PATH", "ROCM_PATH") if os.environ.get(k)] + [Path("/opt/rocm/bin")]
    info = _tool("hipInfo", hip) or _tool("hipinfo", hip)
    if info:
        p.hipinfo = _run(info, [], p.errors, run)
    if sys.platform.startswith("linux"):
        p.kfd, p.dri = os.path.exists("/dev/kfd"), os.path.isdir("/dev/dri")
    return p


def _nvidia(text):
    out = []
    for i, line in enumerate(l for l in (text or "").splitlines() if l.strip()):
        name, _, mib = line.rpartition(",")
        try:
            out.append(Device(Backend.CUDA, name.strip(), int(float(mib)) * 2 ** 20, i))
        except ValueError:
            continue
    return out


def _hip(text):
    """Cards in hipInfo's report: a 'device#' line, then 'Name:' and 'totalGlobalMem: 23.98 GB'."""
    out = []
    for block in re.split(r"^device#\s+", text or "", flags=re.M)[1:]:
        i = int(block.split()[0])
        name = re.search(r"^Name:\s+(.+)$", block, re.M)
        mem = re.search(r"^totalGlobalMem:\s+([\d.]+)\s*([KMGT]?)B", block, re.M)
        size = int(float(mem.group(1)) * 1024 ** "_KMGT".index(mem.group(2) or "_")) if mem else 0
        out.append(Device(Backend.ROCM, name.group(1).strip() if name else f"HIP device {i}", size, i))
    return out


def detect(p: Probe):
    """The backend for outside solvers: the card with the most memory that a solver build can use, else the processor."""
    why, cards = [], _nvidia(p.nvidia_smi) + _hip(p.hipinfo)
    if p.nvidia_smi is not None:
        why.append(f"nvidia-smi lists {len(_nvidia(p.nvidia_smi))} NVIDIA card(s)")
    if p.hipinfo is not None:
        why.append(f"hipInfo lists {len(_hip(p.hipinfo))} card(s) for HIP")
    if p.rocm_smi is not None and not _hip(p.hipinfo) and (p.kfd or not p.system.startswith("linux")):
        named = [l.split(":")[-1].strip() for l in p.rocm_smi.splitlines() if "Card series" in l or "Card Series" in l]
        cards += [Device(Backend.ROCM, n, 0, i) for i, n in enumerate(named)]
        why.append(f"rocm-smi lists {len(named)} card(s)")
    if p.system.startswith("linux") and any(d.backend is Backend.ROCM for d in cards) and not p.kfd:
        cards = [d for d in cards if d.backend is not Backend.ROCM]
        why.append("/dev/kfd is missing, so ROCm cannot run here")
    why += p.errors
    cards.sort(key=lambda d: -d.memory)
    opencl = bool(p.opencl)
    if p.opencl_error:
        why.append(f"OpenCL: {p.opencl_error}")
    if cards:
        best = cards[0]
        why.append(f"Using {best.name} ({best.backend.value}, {best.memory / 2 ** 30:.1f} GB)")
        return Found(best.backend, best, cards, opencl, why)
    why.append("No card a solver build can use, so solvers run on the processor"
               + (" (our own OpenCL kernels still use the card)" if opencl else ""))
    return Found(Backend.CPU, None, [], opencl, why)


_found = None


def found(refresh=False):
    """detect(probe()), kept for the session."""
    global _found
    if _found is None or refresh:
        _found = detect(probe())
    return _found
