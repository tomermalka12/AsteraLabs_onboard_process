import os
import threading
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")


def notify(job):
    job["jenkins"] = {"status": "disabled", "url": None, "error": None}
    if not os.getenv("JENKINS_URL", "").strip():
        return
    job["jenkins"]["status"] = "pending"
    threading.Thread(target=_submit, args=(job,), daemon=True).start()


def _submit(job):
    tracking = job["jenkins"]
    base_url = os.environ["JENKINS_URL"].rstrip("/")
    username = os.getenv("JENKINS_USER", "")
    token = os.getenv("JENKINS_API_TOKEN", "")
    job_name = os.getenv("JENKINS_JOB", "Onboard_pipline_test_01")
    app_url = os.getenv("JENKINS_APP_URL", "http://127.0.0.1:8000")
    try:
        parsed = urlsplit(base_url)
    except ValueError:
        tracking.update(status="failed", error="Invalid JENKINS_URL. Use the Jenkins server base URL.")
        return
    if (parsed.scheme not in ("http", "https") or not parsed.netloc
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or not username or not token or not job_name
            or any(part in ("", ".", "..") for part in job_name.split("/"))):
        tracking.update(status="failed", error="Jenkins configuration is incomplete or invalid. "
                        "Set JENKINS_URL, JENKINS_USER, JENKINS_API_TOKEN and JENKINS_JOB in .env.")
        return
    job_path = "/".join("job/" + quote(part, safe="") for part in job_name.split("/"))
    tracking["url"] = f"{base_url}/{job_path}/"
    try:
        response = requests.post(
            tracking["url"] + "buildWithParameters",
            auth=(username, token),
            data={"APP_RUN_ID": job["id"], "APP_URL": app_url},
            timeout=10,
            allow_redirects=False,
        )
    except requests.RequestException:
        tracking.update(status="failed", error="Could not confirm Jenkins accepted the build "
                        "(connection error or timeout). Check Jenkins before retrying; the script was not rerun.")
        return
    if response.status_code != 201:
        tracking.update(status="failed", error=f"Jenkins returned HTTP {response.status_code}. "
                        "Check the base URL, job name, API token, Build permission and pipeline parameters.")
        return
    tracking["status"] = "submitted"
