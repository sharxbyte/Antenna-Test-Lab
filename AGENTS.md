# Shared Agent Workflow

- Do not run full test suites or exploratory verification commands while implementing features.
- Append test work to `.claude/test_queue.json` using `{"id":"short-name","cmd":"pytest tests/test_example.py -q","status":"pending"}`.
- Update `HANDOFF.md` after each completed file or subtask.
- Troubleshoot only syntax/test failures in `.claude/test_errors.log` or tasks with `"status":"escalate"`.
- Preserve targeted tests for new or changed behavior.
- The local worker runs one queue batch and exits by default; use `-Watch` only when a persistent watcher is intended.

## System Resource Guardrails (mandatory for all tests, solvers and subagents)

Before running any test suite, benchmark or simulation, enforce these limits so the OS and UI never lock up. Pass these rules on to subagents.

1. **CPU (leave >= 2 full cores free)**
   - Run test runners and solvers at High priority (`start /high`, or PowerShell `$p.PriorityClass = 'High'`); high or real time is fine (user, 2026-12-16).
   - Cap worker concurrency at `MAX_WORKERS = min(LogicalCores - 4, PhysicalCores - 2)` (18 on this 20-core / 28-thread machine). Set `OMP_NUM_THREADS`, `RAYON_NUM_THREADS`, `MKL_NUM_THREADS`, and `pytest -n` / `cargo test -- --test-threads` to that cap.
   - Never run several heavy test suites or solver sweeps in parallel. Run them one at a time.
2. **RAM (leave >= 10% free)**: check available RAM before heavy CFD, mesh or batch jobs. Abort or downscale the mesh or batch if the projected working set would push total RAM use above 88%.
3. **GPU / VRAM (leave >= 10% free)**
   - Serialize GPU compute: at most 1 GPU process at a time.
   - Cap chunk/grid size or allocator fraction so peak VRAM stays below 21.5 GB (>= 10% of 24 GB free), and do not hold 100% compute continuously without yield intervals.
4. **Tooling**: `.claude/guardrails.py` (Test Agent Protocol) applies all of this. `run_tests.py`, `local_worker.py` and per-project runners call it to set priority, thread caps (`GUARDRAIL_MAX_WORKERS`, `GUARDRAIL_VRAM_BYTES`), a RAM check and a machine-wide one-heavy-job lock. New runner scripts must use it too.
