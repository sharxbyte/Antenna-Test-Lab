import argparse
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE_DIR = ROOT / ".claude"
QUEUE_FILE = CLAUDE_DIR / "test_queue.json"
LOG_FILE = CLAUDE_DIR / "test_errors.log"
RUNNER = CLAUDE_DIR / "run_tests.py"

LMSTUDIO_URL = os.environ.get(
    "LMSTUDIO_URL",
    "http://localhost:1234/v1/chat/completions",
)
LOCAL_MODEL = os.environ.get(
    "LMSTUDIO_MODEL",
    "qwen2.5-coder-32b-instruct",
)


def ask_local_model(prompt: str) -> str:
    body = json.dumps({
        "model": LOCAL_MODEL,
        "max_tokens": 1024,
        "temperature": 0.1,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    request = urllib.request.Request(
        LMSTUDIO_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer lmstudio",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        data = json.loads(response.read().decode("utf-8"))

    if "choices" in data:
        return data["choices"][0]["message"].get("content", "").strip()

    content = data.get("content", [])
    return "".join(
        block.get("text", "")
        for block in content
        if block.get("type") == "text"
    ).strip()


def load_tasks() -> list[dict]:
    if not QUEUE_FILE.exists():
        return []
    data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
    return data.get("tasks", [])


def save_tasks(tasks: list[dict]) -> None:
    QUEUE_FILE.write_text(
        json.dumps({"tasks": tasks}, indent=2) + "\n",
        encoding="utf-8",
    )


def process_once() -> int | None:
    tasks = load_tasks()
    pending = [
        task
        for task in tasks
        if task.get("status") in (None, "pending", "failed")
    ]
    if not pending:
        return None

    rc = subprocess.run(
        [sys.executable, str(RUNNER)],
        cwd=ROOT,
    ).returncode
    if rc == 0:
        return 0

    tasks = load_tasks()
    error_text = (
        LOG_FILE.read_text(encoding="utf-8")
        if LOG_FILE.exists()
        else ""
    )

    changed = False
    for task in tasks:
        if task.get("status") != "failed":
            continue
        attempts = task.get("attempts", 0)
        if attempts >= 2:
            task["status"] = "escalate"
            task["reason"] = (
                f"Failed {attempts} times. Needs Claude troubleshooting."
            )
        else:
            task["local_triage"] = ask_local_model(
                "Summarize the root cause in 3 bullet points and recommend "
                "one concrete next test or fix. Do not edit files:\n\n"
                + error_text[:3000]
            )
        changed = True

    if changed:
        save_tasks(tasks)

    return rc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run queued tests and optionally watch for more.")
    parser.add_argument("--watch", action="store_true", help="keep watching the queue instead of exiting after one batch")
    args = parser.parse_args(argv)
    print(f"LM Studio endpoint: {LMSTUDIO_URL}")
    print(f"LM Studio model: {LOCAL_MODEL}")
    if not args.watch:
        try:
            result = process_once()
        except (urllib.error.URLError, TimeoutError) as exc:
            print(f"[worker error] LM Studio unavailable: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"[worker error] {exc}", file=sys.stderr)
            return 1
        if result is None:
            print("No pending test tasks.")
            return 0
        return result

    print("Watching .claude/test_queue.json (Ctrl+C to stop)...")
    while True:
        try:
            process_once()
        except (urllib.error.URLError, TimeoutError) as exc:
            print(f"[worker error] LM Studio unavailable: {exc}", file=sys.stderr)
        except Exception as exc:
            print(f"[worker error] {exc}", file=sys.stderr)
        time.sleep(5)


if __name__ == "__main__":
    import guardrails

    guardrails.lower_priority()
    guardrails.apply_env()
    raise SystemExit(main())
