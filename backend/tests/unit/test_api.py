import time
import sys

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_runs(monkeypatch, tmp_path):
    from app.services import runner

    monkeypatch.setenv("JENKINS_URL", "")
    monkeypatch.setenv("ASTERA_RUN_HISTORY_DB", str(tmp_path / "runs.sqlite3"))
    monkeypatch.setattr(runner, "JOBS", {})


def test_lists_scripts():
    data = client.get("/api/scripts").json()
    assert any(s["id"] == "bitbucket_mirror_groups" for s in data)
    assert any(s["id"] == "atlassian_mirror_user_groups" for s in data)
    assert all("file" not in s for s in data)


def test_unknown_script_404():
    assert client.post("/api/scripts/nope/run", json={}).status_code == 404


def test_missing_inputs_422():
    assert client.post("/api/scripts/azure_mirror_groups/run", json={"inputs": {}}).status_code == 422
    assert client.post("/api/scripts/atlassian_mirror_user_groups/run",
                       json={"inputs": {}}).status_code == 422


def test_run_read_only_script():
    # The invalid address makes the script stop before it tries to connect anywhere.
    inputs = {"VNC_HOST": "-invalid", "VNC_USER": "user", "VNC_PASSWORD": "secret"}
    job = client.post("/api/scripts/vnc_slowness_debug/run", json={"inputs": inputs}).json()
    for _ in range(60):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "running":
            break
        time.sleep(0.5)
    assert job["status"] in ("success", "failed")
    assert job["output"]
    history = client.get("/api/jobs").json()
    assert history[0]["id"] == job["id"]
    assert history[0]["status"] == job["status"]
    assert "output" not in history[0]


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


ONBOARDING = {"source_user": "from@example.com", "target_user": "to@example.com", "confirm": True}


@pytest.mark.parametrize("invalid", [
    {"source_user": "azure-object-id"}, {"target_user": "FROM@example.com"},
    {"target_user": "to@example.com\ny"}, {"confirm": False},
])
def test_onboarding_requires_distinct_emails_and_approval(monkeypatch, invalid):
    from app.services import runner

    monkeypatch.setattr(runner, "start_onboarding", lambda *_: pytest.fail("Unexpected onboarding run"))
    response = client.post("/api/onboarding/run", json={**ONBOARDING, **invalid})
    assert response.status_code == 422


def wait_for_job(job_id, condition):
    for _ in range(150):
        job = client.get(f"/api/jobs/{job_id}").json()
        if condition(job):
            return job
        time.sleep(0.02)
    pytest.fail(f"Unexpected job state: {job}")


@pytest.mark.parametrize("failure", [
    None, "setup", "azure", "access", "atlassian", "bitbucket",
    "failed_change", "launch", "partial", "partial_then_atlassian",
])
def test_onboarding_runs_in_order_and_reports_group_failures(monkeypatch, tmp_path, failure):
    from app.services import runner

    commands = []
    monkeypatch.setenv("AZURE_SOURCE_USER", "other@example.com")
    monkeypatch.setenv("AZURE_TARGET_USER", "wrong@example.com")
    gate = tmp_path / "azure-finished"
    partial = failure in ("partial", "partial_then_atlassian")
    groups = {"azure_prepare_user": "Enrollment Group", "azure_mirror_groups": "Azure Team",
              "atlassian_grant_app_access": "confluence-users",
              "atlassian_mirror_user_groups": "Jira Team", "bitbucket_mirror_groups": "repo-a"}
    stdin = {"azure_prepare_user": ["to@example.com"],
             "azure_mirror_groups": ["from@example.com", "to@example.com"],
             "atlassian_grant_app_access": ["to@example.com", "y"],
             "atlassian_mirror_user_groups": ["from@example.com", "to@example.com", "y"],
             "bitbucket_mirror_groups": ["from@example.com", "to@example.com", "y"]}

    def command(script):
        sid = script["id"]
        commands.append(sid)
        azure = sid == "azure_mirror_groups"
        if failure == "launch":
            return [str(tmp_path / "missing-script")]
        failing = {"setup": "azure_prepare_user", "azure": "azure_mirror_groups",
                   "access": "atlassian_grant_app_access",
                   "atlassian": "atlassian_mirror_user_groups", "bitbucket": "bitbucket_mirror_groups",
                   "partial_then_atlassian": "atlassian_mirror_user_groups"}.get(failure)
        exit_code = 2 if azure and partial else int(sid == failing)
        status = "failed" if (azure and failure == "failed_change") or exit_code else "applied"
        code = f"""
import os, sys, time
from progress import change, report
assert os.environ["ASTERA_ONBOARDING"] == "1"
assert not os.getenv("AZURE_SOURCE_USER") and not os.getenv("AZURE_TARGET_USER")
assert sys.stdin.read().splitlines() == {stdin[sid]!r}
print("Working on a group")
report(40, "Checking groups")
if {azure}:
    for _ in range(250):
        if os.path.exists({str(gate)!r}):
            break
        time.sleep(0.02)
    else:
        sys.exit("Timed out waiting for test")
change("Add to group", "{groups[sid]}", "{status}")
report(99, "Done", "Processed Team")
sys.exit({exit_code})
"""
        return [sys.executable, "-u", "-c", code]

    monkeypatch.setattr(runner, "_command", command)
    response = client.post("/api/onboarding/run", json=ONBOARDING)
    assert response.status_code == 200
    job_id = response.json()["id"]
    if failure not in ("setup", "launch"):
        active = wait_for_job(job_id, lambda j: j["progress"] == 28)
        assert [s["status"] for s in active["steps"]] == ["success", "running", "pending", "pending", "pending"]
        assert "Working on a group" in active["output"]
        assert commands == list(groups)[:2]
        gate.touch()
    job = wait_for_job(job_id, lambda j: j["status"] != "running")
    expected = ("partial" if failure in ("partial", "access", "bitbucket")
                else "failed" if failure in ("setup", "azure", "atlassian", "failed_change",
                                             "launch", "partial_then_atlassian")
                else "success")
    assert job["status"] == expected
    assert (job["progress"] == 100) == (expected != "failed")
    assert bool(job["issues"]) == (expected == "failed" or failure in ("access", "bitbucket"))
    expected_groups = []
    if failure == "setup":
        expected_groups.append({"service": "Entra setup", "group": "Enrollment Group", "detail": None})
    if partial or failure in ("azure", "failed_change"):
        expected_groups.append({"service": "Azure", "group": "Azure Team", "detail": None})
    if failure == "access":
        expected_groups.append({"service": "Atlassian app access", "group": "confluence-users", "detail": None})
    if failure in ("atlassian", "partial_then_atlassian"):
        expected_groups.append({"service": "Atlassian", "group": "Jira Team", "detail": None})
    if failure == "bitbucket":
        expected_groups.append({"service": "Bitbucket", "group": "repo-a", "detail": None})
    assert job["group_failures"] == expected_groups
    runner.JOBS.clear()
    archived = client.get("/api/jobs").json()
    assert archived == [{
        **{key: job[key] for key in ("id", "script_id", "status", "started_at", "finished_at",
                                     "summary", "steps", "group_failures")},
        "source_user": ONBOARDING["source_user"], "target_user": ONBOARDING["target_user"],
    }]
    if failure in ("atlassian", "partial_then_atlassian"):
        assert commands == list(groups)[:4]
        assert [s["status"] for s in job["steps"]][3:] == ["failed", "skipped"]
    elif failure in ("setup", "launch"):
        assert commands == ["azure_prepare_user"]
        assert [s["status"] for s in job["steps"]] == ["failed", "skipped", "skipped", "skipped", "skipped"]
    elif failure in ("azure", "failed_change"):
        assert commands == list(groups)[:2]
        assert [s["status"] for s in job["steps"]] == ["success", "failed", "skipped", "skipped", "skipped"]
    else:
        assert commands == list(groups)
        assert [s["status"] for s in job["steps"]] == [
            "success",
            "partial" if partial else "success",
            "failed" if failure == "access" else "success",
            "success",
            "failed" if failure == "bitbucket" else "success",
        ]
        assert [c["action"] for c in job["changes"]] == [
            "Entra setup: Add to group", "Azure: Add to group", "Atlassian app access: Add to group",
            "Atlassian: Add to group",
            "Bitbucket: Add to group",
        ]
        assert job["steps"][0]["summary"] == "Processed Team"


def test_app_access_waits_only_the_first_time_for_a_target(monkeypatch):
    from app.services import runner

    exit_codes, waits = {"azure_prepare_user": 1}, []

    def command(script):
        sid = script["id"]
        code = ("import os, sys; sys.stdin.read(); "
                "print(os.getenv('ATLASSIAN_APP_ACCESS_WAIT_MINUTES', 'default')); "
                f"sys.exit({exit_codes.get(sid, 0)})")
        return [sys.executable, "-c", code]

    monkeypatch.delenv("ATLASSIAN_APP_ACCESS_WAIT_MINUTES", raising=False)
    monkeypatch.setattr(runner, "_command", command)

    def onboard(**users):
        job = client.post("/api/onboarding/run", json={**ONBOARDING, **users}).json()
        job = wait_for_job(job["id"], lambda j: j["status"] != "running")
        output = job["output"]
        header = "--- Atlassian Grant Jira & Confluence Access ---"
        if header in output:
            waits.append(output[output.index(header) + 1])

    onboard()  # stops at Entra setup, before app access
    exit_codes.clear()
    onboard()
    onboard(source_user="other@example.com", target_user="TO@example.com")
    onboard(target_user="new@example.com")

    assert waits == ["default", "0", "default"]


def test_onboarding_again_runs_only_unsuccessful_steps(monkeypatch):
    from app.services import runner

    commands, exit_codes = [], {}

    def command(script):
        commands.append(script["id"])
        exit_code = exit_codes.get(script["id"], 0)
        change = ""
        if exit_code == 2:
            change = 'print(\'ASTERA_CHANGE:{"action":"Add","target":"Team","status":"failed"}\');'
        return [sys.executable, "-c", f"import sys; sys.stdin.read(); {change} sys.exit({exit_code})"]

    monkeypatch.setattr(runner, "_command", command)

    def onboard(failures, **users):
        commands.clear()
        exit_codes.clear()
        exit_codes.update(failures)
        job = client.post("/api/onboarding/run", json={**ONBOARDING, **users}).json()
        job = wait_for_job(job["id"], lambda j: j["status"] != "running")
        return [s["status"] for s in job["steps"]]

    steps = [script_id for script_id, _, _ in runner.ONBOARDING_STEPS]
    onboard({"azure_mirror_groups": 2, "atlassian_mirror_user_groups": 1})
    assert commands == steps[:4]

    assert onboard({"azure_mirror_groups": 1}) == ["success", "failed", "success", "skipped", "skipped"]
    assert commands == ["azure_mirror_groups"]

    assert onboard({}, source_user="From@example.com") == ["success"] * 5
    assert commands == [steps[1], steps[3], steps[4]]

    onboard({})
    assert commands == steps
