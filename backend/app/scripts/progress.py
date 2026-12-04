import json
import os


def report(progress, phase, summary=None):
    if os.environ.get("ASTERA_PROGRESS") == "1":
        print("\nASTERA_PROGRESS:" + json.dumps({
            "progress": progress, "phase": phase, "summary": summary,
        }), flush=True)
