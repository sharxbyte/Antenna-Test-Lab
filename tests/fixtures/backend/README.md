# Recorded backend probes

What `rcsrange.backend.probe()` returns, saved as JSON so `tests/test_backend.py` runs on any computer.

| File | Where it came from |
|---|---|
| amd_windows_rx7900xtx.json | Recorded 2026-12-14 on the development PC: RX 7900 XTX, AMD HIP SDK 7.1 (`hipInfo.exe` under `HIP_PATH`), OpenCL |
| nvidia_windows.json, nvidia_and_amd.json, nvidia_smi_broken.json | Built by hand in the CSV format of `nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits`, not recorded |
| amd_linux_rocm.json, amd_linux_no_kfd.json | The recorded `hipInfo` text with Linux device flags set by hand, not recorded |
| cpu_only.json | Built by hand: no tools, and the error pyopencl gives with no OpenCL driver |

Replace a hand-built file with a real recording when one of those computers is at hand.
