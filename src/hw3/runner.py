"""Detached, checkpointed controller for a real model/MCP workflow."""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from src.hw3.core import ROOT, atomic, encoded, event, query, render, sha

def run_dir(run_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id):
        raise ValueError("run-id must contain only letters, numbers, underscore or hyphen")
    folder = (ROOT / "results/hw3/runs" / run_id).resolve()
    folder.relative_to((ROOT / "results/hw3/runs").resolve())
    return folder

def events(folder: Path) -> list[dict]:
    p = folder / "events.jsonl"
    return [json.loads(s) for s in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

def verify(folder: Path, require_report: bool = True) -> dict:
    data = json.loads((folder / "tool_result.json").read_text(encoding="utf-8"))
    if data != query():
        raise ValueError("Tool output differs from the current complete input table")
    if not any(e["event"] == "tool_completed" for e in events(folder)):
        raise ValueError("No recorded MCP tool completion")
    if require_report:
        if (folder / "inventory.md").read_text(encoding="utf-8") != render(data):
            raise ValueError("Report differs from verified tool output")
    return {"row_count": data["row_count"], "source_sha256": data["source_sha256"],
            "result_sha256": sha(folder / "tool_result.json"),
            "report_sha256": sha(folder / "inventory.md") if require_report else None}

def terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)

def worker(folder: Path) -> int:
    with (folder / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 3
        state = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        if state["status"] == "done":
            verify(folder)
            return 0
        if state["input_sha256"] != sha(ROOT / "paper/indicators_table.md"):
            state.update(status="failed", error="input changed")
            atomic(folder / "job.json", state)
            return 2
        state.update(status="running", worker_pid=os.getpid(), session_id=os.getsid(0))
        atomic(folder / "job.json", state)
        event(folder, "worker_started", pid=os.getpid(), session_id=os.getsid(0))
        for attempt in range(state.get("attempt", 0) + 1, state["max_attempts"] + 1):
            state.update(attempt=attempt, status="running")
            atomic(folder / "job.json", state)
            event(folder, "attempt_started", attempt=attempt)
            try:
                # A completed read-only MCP stage is a reusable checkpoint.
                if (folder / "tool_result.json").exists():
                    verify(folder, require_report=False)
                    event(folder, "checkpoint_reused", attempt=attempt)
                else:
                    env = os.environ.copy()
                    env.update({"HW3_ATTEMPT": str(attempt),
                                "HW3_INJECT_DROP": "1" if state["inject_drop"] else "0",
                                "PYTHONDONTWRITEBYTECODE": "1"})
                    command = [sys.executable, "-B", "-m", "src.hw3.bridge",
                               "--sdk-home", state["sdk_home"], "--run-dir", str(folder),
                               "--model", state["model"]]
                    with (folder / f"attempt_{attempt}.log").open("w", encoding="utf-8") as log:
                        proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log,
                                                stderr=subprocess.STDOUT, start_new_session=True)
                        try:
                            code = proc.wait(timeout=state["attempt_timeout"])
                        except subprocess.TimeoutExpired:
                            terminate(proc)
                            event(folder, "attempt_timeout", attempt=attempt)
                            raise TimeoutError("model attempt timed out")
                    event(folder, "agent_exited", attempt=attempt, exit_code=code)
                    if code != 0:
                        raise RuntimeError(f"agent exit {code}")
                    verify(folder, require_report=False)
                data = json.loads((folder / "tool_result.json").read_text(encoding="utf-8"))
                report = folder / "inventory.md"
                tmp = folder / "inventory.md.tmp"
                tmp.write_text(render(data), encoding="utf-8")
                os.replace(tmp, report)
                result = verify(folder)
                state.update(status="done", result=result)
                atomic(folder / "job.json", state)
                event(folder, "job_completed", attempt=attempt, **result)
                return 0
            except Exception as exc:
                # Exception classes and controlled messages only, never credentials.
                state.update(status="retrying", error=type(exc).__name__)
                atomic(folder / "job.json", state)
                event(folder, "attempt_failed", attempt=attempt, error_type=type(exc).__name__)
                if attempt < state["max_attempts"]:
                    event(folder, "retry_scheduled", attempt=attempt,
                          delay_seconds=state["retry_delay"])
                    time.sleep(state["retry_delay"])
        state.update(status="failed")
        atomic(folder / "job.json", state)
        event(folder, "job_failed", attempts=state["attempt"])
        return 1

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["start", "worker", "status", "verify"])
    p.add_argument("--run-id", required=True)
    p.add_argument("--sdk-home", type=Path, default=Path.home() / "AI4Science")
    p.add_argument("--model", default="qwen")
    p.add_argument("--inject-drop", action="store_true")
    p.add_argument("--max-attempts", type=int, default=3)
    p.add_argument("--retry-delay", type=float, default=2)
    p.add_argument("--attempt-timeout", type=float, default=180)
    args = p.parse_args()
    folder = run_dir(args.run_id)
    if args.action == "status":
        print((folder / "job.json").read_text(encoding="utf-8"))
        return 0
    if args.action == "verify":
        print(json.dumps(verify(folder), ensure_ascii=False, sort_keys=True))
        return 0
    if args.action == "worker":
        return worker(folder)
    if not 1 <= args.max_attempts <= 5 or args.retry_delay < 0 or args.attempt_timeout <= 0:
        p.error("Invalid retry bounds")
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "job.json").exists():
        print((folder / "job.json").read_text(encoding="utf-8"))
        return 0
    state = {"status": "pending", "attempt": 0, "model": args.model,
             "sdk_home": str(args.sdk_home.resolve()), "inject_drop": args.inject_drop,
             "max_attempts": args.max_attempts, "retry_delay": args.retry_delay,
             "attempt_timeout": args.attempt_timeout,
             "input_sha256": sha(ROOT / "paper/indicators_table.md"),
             "launcher_pid": os.getpid()}
    atomic(folder / "job.json", state)
    source_files = sorted((ROOT / "src/hw3").glob("*.py"))
    manifest = {
        "python": sys.version,
        "packages": {k: importlib.metadata.version(k) for k in ["mcp", "requests", "PyYAML"]},
        "code_sha256": {str(f.relative_to(ROOT)): sha(f) for f in source_files},
        "input_sha256": state["input_sha256"],
        "task_sha256": sha(ROOT / "src/hw3/task.txt"),
        "course_launcher_sha256": sha(args.sdk_home / "bin/ai4science.py"),
        "model_alias": args.model,
    }
    atomic(folder / "manifest.json", manifest)
    with (folder / "worker.log").open("a", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, "-B", "-m", "src.hw3.runner",
                                 "worker", "--run-id", args.run_id], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    event(folder, "detached_started", launcher_pid=os.getpid(), worker_pid=proc.pid)
    print(json.dumps({"run_id": args.run_id, "worker_pid": proc.pid,
                      "job": str(folder / "job.json")}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
