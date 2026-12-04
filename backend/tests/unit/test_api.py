import time
import sys

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def disable_real_jenkins(monkeypatch):
    monkeypatch.setenv("JENKINS_URL", "")


def test_lists_scripts():
    data = client.get("/api/scripts").json()
    assert any(s["id"] == "bitbucket_mirror_groups" for s in data)
    assert all("file" not in s for s in data)


def test_unknown_script_404():
    assert client.post("/api/scripts/nope/run", json={}).status_code == 404


def test_missing_inputs_422():
    assert client.post("/api/scripts/azure_mirror_groups/run", json={"inputs": {}}).status_code == 422


def test_run_read_only_script():
    job = client.post("/api/scripts/vnc_slowness_debug/run", json={}).json()
    for _ in range(60):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "running":
            break
        time.sleep(0.5)
    assert job["status"] in ("success", "failed")
    assert job["output"]


@pytest.mark.parametrize("exit_code", [0, 1])
def test_job_api_includes_progress_and_issue_summary(monkeypatch, exit_code):
    from app.services import runner

    code = (
        'print(\'ASTERA_PROGRESS:{"progress":40,"phase":"Checking groups","summary":null}\', flush=True);'
        'print("Error: access denied" if ' + str(exit_code) + ' else "Done", flush=True);'
        'import sys; sys.stdin.read(); sys.exit(' + str(exit_code) + ')'
    )
    monkeypatch.setattr(runner, "_command", lambda script: [sys.executable, "-u", "-c", code])
    response = client.post("/api/scripts/azure_mirror_groups/run",
                           json={"inputs": {"source_user": "source", "target_user": "target"}})
    assert response.status_code == 200
    job = response.json()
    for _ in range(100):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "running":
            break
        time.sleep(0.02)
    assert job["status"] == ("failed" if exit_code else "success")
    assert job["progress"] == (40 if exit_code else 100)
    assert job["summary"]
    assert job["issues"] == (["Error: access denied"] if exit_code else [])
    assert job["jenkins"]["status"] == "disabled"


def test_app_run_requests_one_observer_build_without_reexecuting_script(monkeypatch):
    from app.services import runner

    commands = []
    notifications = []

    def command(script):
        commands.append(script["id"])
        return [sys.executable, "-c", "import sys; sys.stdin.read()"]

    def notify(job):
        notifications.append(job["id"])
        job["jenkins"] = {"status": "submitted", "url": "http://localhost:8080/job/test/", "error": None}

    monkeypatch.setattr(runner, "_command", command)
    monkeypatch.setattr(runner.jenkins, "notify", notify)
    response = client.post("/api/scripts/azure_mirror_groups/run",
                           json={"inputs": {"source_user": "source", "target_user": "target"}})
    job = response.json()
    for _ in range(100):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "running":
            break
        time.sleep(0.02)
    assert job["status"] == "success"
    assert job["jenkins"]["status"] == "submitted"
    assert notifications == [job["id"]]
    assert commands == ["azure_mirror_groups"]
