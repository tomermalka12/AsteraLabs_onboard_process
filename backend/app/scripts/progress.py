import json
import os

GROUP_UPDATE_FAILURES_EXIT_CODE = 2


def report(progress, phase, summary=None):
    if os.environ.get("ASTERA_PROGRESS") == "1":
        print("\nASTERA_PROGRESS:" + json.dumps({
            "progress": progress, "phase": phase, "summary": summary,
        }), flush=True)


def change(action, target, status, detail=None):
    """Report one change for the UI. Status: applied, preview, skipped, failed or info."""
    if os.environ.get("ASTERA_PROGRESS") == "1":
        print("\nASTERA_CHANGE:" + json.dumps({
            "action": action, "target": target, "status": status, "detail": detail,
        }), flush=True)
