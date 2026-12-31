import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from app.scripts.progress import GROUP_UPDATE_FAILURES_EXIT_CODE
from app.services import history, jenkins, registry

logger = logging.getLogger(__name__)
SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
JOBS = {}
MAX_JOBS = 100
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
ERROR_LINE = re.compile(r"\b(error|failed|exception|denied|cannot|not found)\b", re.IGNORECASE)
PROGRESS_PREFIX = "ASTERA_PROGRESS:"
CHANGE_PREFIX = "ASTERA_CHANGE:"
CHANGE_STATUSES = ("applied", "preview", "skipped", "failed", "info")
MAX_CHANGES = 1000


def _command(script):
    path = str(SCRIPTS_DIR / script["file"])
    runner = script["runner"]
    if runner == "python":
        return [sys.executable, "-u", path]
    if runner == "pwsh":
        return ["pwsh", "-NoProfile", "-File", path]
    return ["bash", path]


def _add_change(job, text):
    try:
        event = json.loads(text)
        if (not isinstance(event, dict)
                or event.get("status") not in CHANGE_STATUSES
                or not isinstance(event.get("action"), str)
                or not isinstance(event.get("target"), str)
                or (event.get("detail") is not None and not isinstance(event["detail"], str))):
            raise ValueError("Invalid change fields")
    except ValueError as exc:
        message = f"Invalid script change update: {exc}"
        job["issues"].append(message)
        job["output"].append(message)
        return
    if job.get("onboarding") and event["status"] == "failed":
        job["group_failures"].append({"group": event["target"], "detail": event.get("detail")})
    if len(job["changes"]) < MAX_CHANGES:
        job["changes"].append({k: event.get(k) for k in ("action", "target", "status", "detail")})


def _reader(job, proc, archive=False):
    for line in proc.stdout:
        line = ANSI.sub("", line.rstrip("\n"))
        if line.startswith(CHANGE_PREFIX):
            _add_change(job, line[len(CHANGE_PREFIX):])
        elif line.startswith(PROGRESS_PREFIX):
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
    group_failures = job.get("group_failures")
    partial = (job.get("onboarding") and job["script_id"] == "azure_mirror_groups"
               and job["exit_code"] == GROUP_UPDATE_FAILURES_EXIT_CODE and group_failures and not job["issues"])
    failed = job["exit_code"] != 0 or bool(job["issues"]) or bool(group_failures)
    if partial:
        job["progress"] = 100
        job["phase"] = "Completed with group failures"
    elif failed:
        errors = [line for line in job["output"] if ERROR_LINE.search(line)]
        job["issues"].extend(errors[-20:] or job["output"][-5:])
        job["summary"] = job["summary"] or f"Script failed with exit code {job['exit_code']}."
        job["phase"] = "Run failed"
    else:
        job["progress"] = 100
        job["phase"] = "Run complete"
        job["summary"] = job["summary"] or "Script finished with exit code 0. Review the output for details."
    job["finished_at"] = time.time()
    status = "partial" if partial else "failed" if failed else "success"
    if archive:
        _archive(job, status)
    job["status"] = status


def _new_job(script_id):
    return {
        "id": uuid.uuid4().hex[:12],
        "script_id": script_id,
        "status": "running",
        "output": [],
        "exit_code": None,
        "started_at": time.time(),
        "finished_at": None,
        "progress": None,
        "phase": "Starting script",
        "summary": None,
        "issues": [],
        "changes": [],
    }


def _launch(job, script, values):
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["NO_COLOR"] = "1"
    env["ASTERA_PROGRESS"] = "1"
    if job.get("onboarding"):
        # Azure otherwise prefers inherited user IDs over the submitted pair.
        env.pop("AZURE_SOURCE_USER", None)
        env.pop("AZURE_TARGET_USER", None)
        env["ASTERA_ONBOARDING"] = "1"
        env.update(job.get("env", {}))
    stdin_lines = []
    for field in script["inputs"]:
        value = str(values.get(field["key"], field.get("default", ""))).strip()
        if field["target"] == "env":
            env[field["key"]] = value
        else:
            stdin_lines.append(value)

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
    except (OSError, ValueError) as exc:
        message = f"Cannot start script: {exc}"
        job.update(status="failed", output=[message], issues=[message],
                   summary=message, phase="Could not start", exit_code=-1,
                   finished_at=time.time())
        return None

    try:
        proc.stdin.write("\n".join(stdin_lines) + "\n")
        proc.stdin.close()
    except OSError as exc:
        message = f"Script could not receive its inputs: {exc}"
        job["issues"].append(message)
        job["output"].append(message)
    return proc


def start_job(script, values):
    job = _new_job(script["id"])
    proc = _launch(job, script, values)
    _store(job)
    if proc is not None:
        threading.Thread(target=_reader, args=(job, proc, True), daemon=True).start()
    else:
        _archive(job, job["status"])
    jenkins.notify(job)
    return job


# (script, label shown in the UI, keep going if this step fails)
ONBOARDING_STEPS = (
    ("azure_prepare_user", "Entra setup", False),
    ("azure_mirror_groups", "Azure", False),
    ("atlassian_grant_app_access", "Atlassian app access", True),
    ("atlassian_mirror_user_groups", "Atlassian", False),
    ("bitbucket_mirror_groups", "Bitbucket", True),
)


def _onboarding_script(script_id):
    if script_id == registry.ONBOARDING_PREPARATION["id"]:
        return registry.ONBOARDING_PREPARATION
    return registry.get_script(script_id)


def _previous_runs():
    """Saved onboarding runs, newest first."""
    try:
        return [run for run in history.recent_runs() if run["script_id"] == "onboarding"]
    except (OSError, sqlite3.Error, ValueError):
        logger.exception("Could not read run history; running every onboarding step")
        return []


def _completed_steps(runs, source_user, target_user):
    """Names of the steps to skip: those that succeeded if the last run for these users had problems."""
    users = (source_user.lower(), target_user.lower())
    for run in runs:
        if (run["source_user"].lower(), run["target_user"].lower()) == users:
            if run["status"] == "success":
                break
            return {step["name"] for step in run["steps"] if step["status"] == "success"}
    return set()


def _has_run_step(runs, target_user, name):
    return any(step["name"] == name and step["status"] not in ("pending", "skipped")
               for run in runs if run["target_user"].lower() == target_user.lower()
               for step in run["steps"])


def start_onboarding(source_user, target_user):
    runs = _previous_runs()
    completed = _completed_steps(runs, source_user, target_user)
    job = _new_job("onboarding")
    job.update(source_user=source_user, target_user=target_user)
    job["steps"] = []
    for script_id, label, optional in ONBOARDING_STEPS:
        script = _onboarding_script(script_id)
        step = _new_job(script_id)
        step.update(onboarding=True, group_failures=[], name=script["name"], service=label, optional=optional,
                    status="pending", phase="Waiting", progress=0)
        if script_id == "atlassian_grant_app_access" and _has_run_step(runs, target_user, script["name"]):
            step["env"] = {"ATLASSIAN_APP_ACCESS_WAIT_MINUTES": "0"}
        if step["name"] in completed:
            message = "Succeeded in a previous run, so it was not run again."
            step.update(status="success", phase="Already completed", progress=100,
                        summary=message, output=[message])
        job["steps"].append(step)
    values = {"source_user": source_user, "target_user": target_user, "confirm": "y"}
    _store(job)
    threading.Thread(target=_run_onboarding, args=(job, values), daemon=True).start()
    jenkins.notify(job)
    return job


def _run_onboarding(job, values):
    for index, step in enumerate(job["steps"]):
        if step["status"] == "success":
            continue
        step.update(status="running", phase="Starting script", started_at=time.time())
        proc = _launch(step, _onboarding_script(step["script_id"]), values)
        if proc is not None:
            _reader(step, proc)
        if step["status"] == "failed" and step["optional"]:
            step["progress"] = 100
        if step["status"] == "failed" and not step["optional"]:
            for remaining in job["steps"][index + 1:]:
                if remaining["status"] == "pending":
                    remaining.update(status="skipped", phase="Not run")
            reason = f" Reason: {step['issues'][-1]}" if step["issues"] else ""
            job.update(exit_code=step["exit_code"], finished_at=time.time(),
                       summary=f"{step['service']} failed.{reason} Any changes already applied remain in place.")
            _archive(job, "failed")
            job["status"] = "failed"
            return
    problems = [s for s in job["steps"] if s["status"] in ("partial", "failed")]
    if problems:
        names = ", ".join(s["service"] for s in problems)
        job.update(exit_code=GROUP_UPDATE_FAILURES_EXIT_CODE, finished_at=time.time(),
                   summary=f"Onboarding finished with issues in: {names}. Review Groups not added and Errors.")
    else:
        job.update(exit_code=0, finished_at=time.time(),
                   summary="Entra setup, Azure groups, Jira and Confluence access, Atlassian groups, "
                           "and Bitbucket repo permissions completed.")
    status = "partial" if problems else "success"
    _archive(job, status)
    job["status"] = status


def onboarding_snapshot(job):
    # Read the overall status first so the final poll always includes the last step's output.
    job = job.copy()
    steps = job["steps"]
    started = [s for s in steps if s["status"] not in ("pending", "skipped")]
    active = next((s for s in steps if s["status"] == "running"), started[-1] if started else steps[0])
    phase = f"{active['service']}: {active['phase']}"
    output, changes, issues = [], [], list(job["issues"])
    for step in steps:
        service = step["service"]
        if step["status"] not in ("pending", "skipped"):
            output.append(f"--- {step['name']} ---")
            output.extend(step["output"])
        changes.extend({**c, "action": f"{service}: {c['action']}"} for c in step["changes"])
        issues.extend(f"{service}: {message}" for message in step["issues"])
    return {
        **job,
        "progress": 100 if job["status"] in ("success", "partial") else min(
            99, sum(s["progress"] for s in steps) // len(steps)),
        "phase": {"success": "Onboarding complete", "partial": "Onboarding completed with issues"}.get(
            job["status"], phase),
        "steps": [{k: s[k] for k in ("name", "status", "phase", "progress", "summary")} for s in steps],
        "output": output, "changes": changes, "issues": issues,
        "group_failures": [
            {"service": step["service"], **failure} for step in steps for failure in step["group_failures"]
        ],
    }


def _archive(job, status):
    snapshot = {**job, "status": status}
    if job["script_id"] == "onboarding":
        snapshot = onboarding_snapshot(snapshot)
    fields = ("id", "script_id", "status", "started_at", "finished_at", "summary",
              "steps", "group_failures", "source_user", "target_user")
    try:
        history.save({key: snapshot[key] for key in fields if key in snapshot})
    except (OSError, sqlite3.Error):
        logger.exception("Could not save run %s to history", job["id"])
        job["issues"].append("This run could not be saved to history. Check the server logs and history storage.")


def _store(job):
    JOBS[job["id"]] = job
    while len(JOBS) > MAX_JOBS:
        JOBS.pop(next(iter(JOBS)))


def get_job(job_id):
    return JOBS.get(job_id)
