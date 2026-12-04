import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from app.services import jenkins

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
JOBS = {}
MAX_JOBS = 100
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
ERROR_LINE = re.compile(r"\b(error|failed|exception|denied|cannot|not found)\b", re.IGNORECASE)
PROGRESS_PREFIX = "ASTERA_PROGRESS:"


def _command(script):
    path = str(SCRIPTS_DIR / script["file"])
    runner = script["runner"]
    if runner == "python":
        return [sys.executable, "-u", path]
    if runner == "pwsh":
        return ["pwsh", "-NoProfile", "-File", path]
    return ["bash", path]


def _reader(job, proc):
    for line in proc.stdout:
        line = ANSI.sub("", line.rstrip("\n"))
        if line.startswith(PROGRESS_PREFIX):
            try:
                event = json.loads(line[len(PROGRESS_PREFIX):])
                if (not isinstance(event, dict)
                        or not isinstance(event.get("progress"), int)
                        or not 0 <= event["progress"] <= 99
                        or not isinstance(event.get("phase"), str)
                        or (event.get("summary") is not None and not isinstance(event["summary"], str))):
                    raise ValueError("Invalid progress fields")
            except ValueError as exc:
                message = f"Invalid script progress update: {exc}"
                job["issues"].append(message)
                job["output"].append(message)
                continue
            job["progress"] = event["progress"]
            job["phase"] = event["phase"]
            if event.get("summary"):
                job["summary"] = event["summary"]
        else:
            job["output"].append(line)
    job["exit_code"] = proc.wait()
    failed = job["exit_code"] != 0 or bool(job["issues"])
    if failed:
        errors = [line for line in job["output"] if ERROR_LINE.search(line)]
        job["issues"].extend(errors[-5:] or job["output"][-5:])
        job["summary"] = job["summary"] or f"Script failed with exit code {job['exit_code']}."
        job["phase"] = "Run failed"
    else:
        job["progress"] = 100
        job["phase"] = "Run complete"
        job["summary"] = job["summary"] or "Script finished with exit code 0. Review the output for details."
    job["finished_at"] = time.time()
    job["status"] = "failed" if failed else "success"


def start_job(script, values):
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["NO_COLOR"] = "1"
    env["ASTERA_PROGRESS"] = "1"
    stdin_lines = []
    for field in script["inputs"]:
        value = str(values.get(field["key"], field.get("default", ""))).strip()
        if field["target"] == "env":
            env[field["key"]] = value
        else:
            stdin_lines.append(value)

    job_id = uuid.uuid4().hex[:12]
    job = {
        "id": job_id,
        "script_id": script["id"],
        "status": "running",
        "output": [],
        "exit_code": None,
        "started_at": time.time(),
        "finished_at": None,
        "progress": None,
        "phase": "Starting script",
        "summary": None,
        "issues": [],
    }
    try:
        proc = subprocess.Popen(
            _command(script),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            cwd=str(SCRIPTS_DIR),
        )
    except OSError as exc:
        message = f"Cannot start script: {exc}"
        job.update(status="failed", output=[message], issues=[message],
                   summary=message, phase="Could not start", exit_code=-1,
                   finished_at=time.time())
        _store(job)
        jenkins.notify(job)
        return job

    try:
        proc.stdin.write("\n".join(stdin_lines) + "\n")
        proc.stdin.close()
    except BrokenPipeError:
        message = "Script exited before accepting its inputs."
        job["issues"].append(message)
        job["output"].append(message)
    _store(job)
    threading.Thread(target=_reader, args=(job, proc), daemon=True).start()
    jenkins.notify(job)
    return job


def _store(job):
    JOBS[job["id"]] = job
    while len(JOBS) > MAX_JOBS:
        JOBS.pop(next(iter(JOBS)))


def get_job(job_id):
    return JOBS.get(job_id)
