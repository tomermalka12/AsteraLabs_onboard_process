"""Observe an existing app run; never launch a script or repeat its changes."""

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

REPORT = Path("reports/app-run.json")


def fetch_run(app_url, run_id):
    if not re.fullmatch(r"[a-f0-9]{12}", run_id):
        raise ValueError("APP_RUN_ID must be the 12-character ID returned by the app.")
    parsed = urlsplit(app_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("APP_URL must be an HTTP(S) URL reachable from the Jenkins agent.")
    with urlopen(f"{app_url.rstrip('/')}/api/jobs/{run_id}", timeout=10) as response:
        job = json.load(response)
    if job.get("id") != run_id or job.get("status") not in ("running", "success", "partial", "failed"):
        raise ValueError("The app returned an invalid run status.")
    snapshot = {key: job[key] for key in (
        "id", "script_id", "status", "progress", "phase", "summary", "issues", "exit_code",
    )}
    if "group_failures" in job:
        snapshot["group_failures"] = job["group_failures"]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return snapshot


def watch_run(app_url, run_id, timeout=600, interval=2):
    deadline = time.monotonic() + timeout
    previous = None
    while True:
        job = fetch_run(app_url, run_id)
        progress = f"{job['progress']}%" if job["progress"] is not None else "progress unavailable"
        message = f"{job['script_id']}: {job['status']} - {job['phase']} ({progress})"
        if message != previous:
            print(message, flush=True)
            previous = message
        if job["status"] != "running":
            return
        if time.monotonic() >= deadline:
            raise TimeoutError("Observation timed out. The script may still be running in the app.")
        time.sleep(interval)


def report_result():
    job = json.loads(REPORT.read_text(encoding="utf-8"))
    print(f"Run {job['id']} / {job['script_id']}: {job['status']}")
    print(job["summary"] or "No summary was provided; review the output in the app.")
    for issue in job["issues"]:
        print(f"Issue: {issue}")
    for failure in job.get("group_failures", []):
        print(f"Group not mirrored ({failure['service']}): {failure['group']}")
    return 0 if job["status"] == "success" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("validate", "watch", "report"))
    parser.add_argument("--app-url", default="http://127.0.0.1:8000")
    parser.add_argument("--run-id", default="")
    args = parser.parse_args()
    try:
        if args.stage == "validate":
            job = fetch_run(args.app_url, args.run_id)
            print(f"Validated existing run {job['id']} for {job['script_id']}. No script will be launched.")
        elif args.stage == "watch":
            watch_run(args.app_url, args.run_id)
        else:
            return report_result()
    except (OSError, URLError, ValueError, KeyError) as exc:
        print(f"Observation failed: {exc}. Check APP_URL, connectivity and the run ID; "
              "app restarts clear live run status; completed summaries remain in the app's Run history.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
