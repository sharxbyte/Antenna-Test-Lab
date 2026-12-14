import json
import pathlib
import subprocess
import sys
from datetime import datetime

import guardrails

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE_DIR = ROOT / ".claude"
QUEUE_FILE = CLAUDE_DIR / "test_queue.json"
LOG_FILE = CLAUDE_DIR / "test_errors.log"

MAX_TAIL_LINES = 40


def tail(text: str, lines: int = MAX_TAIL_LINES) -> str:
    rows = text.strip().splitlines()
    return "\n".join(rows[-lines:]) if rows else ""


def run_cmd(cmd: list[str] | str, shell: bool = False) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=ROOT,
        shell=shell,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part.strip())
    return proc.returncode, combined


def load_queue() -> tuple[list[dict], str | None]:
    if not QUEUE_FILE.exists():
        return [], None
    try:
        data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        tasks = data.get("tasks")
        if not isinstance(tasks, list):
            raise ValueError("'tasks' must be a JSON array")
        return tasks, None
    except Exception as exc:
        return [], f"Invalid test_queue.json: {exc}"


def save_queue(tasks: list[dict]) -> None:
    QUEUE_FILE.write_text(
        json.dumps({"tasks": tasks}, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    CLAUDE_DIR.mkdir(exist_ok=True)
    guardrails.lower_priority()
    guardrails.apply_env()
    failures: list[str] = []

    py_files = [
        path
        for path in ROOT.rglob("*.py")
        if ".venv" not in path.parts
        and "venv" not in path.parts
        and ".claude" not in path.parts
    ]
    for py_file in py_files:
        rc, out = run_cmd([sys.executable, "-m", "py_compile", str(py_file)])
        if rc != 0:
            failures.append(
                f"[SYNTAX] {py_file.relative_to(ROOT)}\n{tail(out, 15)}"
            )

    tasks, queue_error = load_queue()
    if queue_error:
        failures.append(f"[QUEUE] {queue_error}")
        save_queue([])
    else:
        remaining_tasks: list[dict] = []
        for task in tasks:
            status = task.get("status")
            if status == "escalate":
                failures.append(
                    f"[ESCALATED] {task.get('id', 'unknown')}: "
                    f"{task.get('reason', 'Local worker stuck')}"
                )
                remaining_tasks.append(task)
                continue
            if status == "passed":
                continue

            cmd = str(task.get("cmd", "")).strip()
            if not cmd:
                failures.append(
                    f"[QUEUE] {task.get('id', 'unknown')}: missing non-empty 'cmd'"
                )
                task["status"] = "failed"
                task["attempts"] = task.get("attempts", 0) + 1
                remaining_tasks.append(task)
                continue

            try:
                guardrails.check_ram()
            except MemoryError as exc:
                failures.append(f"[RESOURCES] {task.get('id', cmd)}: {exc}")
                remaining_tasks.append(task)
                continue
            with guardrails.heavy_lock():
                rc, out = run_cmd(cmd, shell=True)
            if rc == 0:
                task["status"] = "passed"
                task["checked_at"] = datetime.now().isoformat(timespec="seconds")
            else:
                task["status"] = "failed"
                task["attempts"] = task.get("attempts", 0) + 1
                failures.append(
                    f"[TEST FAIL] {task.get('id', cmd)} (exit {rc})\n"
                    f"Command: {cmd}\n{tail(out)}"
                )
                remaining_tasks.append(task)

        save_queue(remaining_tasks)

    if failures:
        header = (
            "=== Test Failures "
            f"({datetime.now().isoformat(timespec='seconds')}) ===\n"
        )
        LOG_FILE.write_text(
            header + "\n\n".join(failures) + "\n",
            encoding="utf-8",
        )
        print(
            f"FAILED: {len(failures)} issue(s) written to "
            f"{LOG_FILE.relative_to(ROOT)}"
        )
        return 1

    if LOG_FILE.exists():
        LOG_FILE.unlink()
    print("OK: All syntax checks and queued tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
