import io
import json
from types import SimpleNamespace

import pytest

from app.scripts import azure_mirror_groups as azure
from app.scripts import bitbucket_mirror_groups as bitbucket
from app.services import runner


@pytest.fixture(autouse=True)
def isolate_runs(monkeypatch, tmp_path):
    monkeypatch.setenv("JENKINS_URL", "")
    monkeypatch.setenv("ASTERA_RUN_HISTORY_DB", str(tmp_path / "runs.sqlite3"))


@pytest.mark.parametrize("exit_code", [0, 1])
def test_reader_reports_work_and_completion(exit_code):
    event = {"progress": 70, "phase": "Processed 2 of 3 groups", "summary": "Copied 2; failed 1."}
    job = {"output": [], "issues": [], "progress": None, "summary": None}
    output = "ASTERA_PROGRESS:" + json.dumps(event) + "\n"
    if exit_code:
        output += "Failed to add group: HTTP 403 - access denied\n"
    proc = SimpleNamespace(stdout=io.StringIO(output), wait=lambda: exit_code)

    runner._reader(job, proc)

    assert job["progress"] == (70 if exit_code else 100)
    assert job["status"] == ("failed" if exit_code else "success")
    assert job["summary"] == event["summary"]
    assert all("ASTERA_PROGRESS:" not in line for line in job["output"])
    if exit_code:
        assert "HTTP 403" in job["issues"][0]


def test_reader_collects_changes_and_rejects_invalid():
    good = {"action": "Add to group", "target": "alice", "status": "applied", "detail": "ok"}
    bad = {"action": "x", "target": "y", "status": "bogus"}
    output = "ASTERA_CHANGE:" + json.dumps(good) + "\nASTERA_CHANGE:" + json.dumps(bad) + "\n"
    job = {"output": [], "issues": [], "changes": [], "progress": None, "summary": None}
    proc = SimpleNamespace(stdout=io.StringIO(output), wait=lambda: 0)

    runner._reader(job, proc)

    assert [c["target"] for c in job["changes"]] == ["alice"]
    assert job["issues"]


def test_start_failure_has_summary(monkeypatch):
    def fail(*args, **kwargs):
        raise FileNotFoundError("pwsh is not installed")

    monkeypatch.setattr(runner.subprocess, "Popen", fail)
    job = runner.start_job({"id": "test", "file": "test.ps1", "runner": "pwsh", "inputs": []}, {})
    assert job["status"] == "failed"
    assert job["progress"] is None
    assert "pwsh is not installed" in job["summary"]
    assert job["issues"]


@pytest.mark.parametrize("success,onboarding,exit_code", [(True, False, 0), (False, False, 1), (False, True, 2)])
def test_azure_partial_failure_is_not_success(monkeypatch, capsys, success, onboarding, exit_code):
    monkeypatch.setenv("ASTERA_PROGRESS", "1")
    monkeypatch.setenv("ASTERA_ONBOARDING", "1" if onboarding else "0")
    monkeypatch.setenv("AZURE_SOURCE_USER", "source")
    monkeypatch.setenv("AZURE_TARGET_USER", "target")
    monkeypatch.setattr(azure, "get_graph_token", lambda: "test")
    monkeypatch.setattr(azure, "get_user_object_id", lambda *args: "target-id")
    monkeypatch.setattr(azure, "get_user_group_ids", lambda user, headers: [
        {"id": "existing", "name": "Existing"},
        *([{"id": "new", "name": "New"}] if user == "source" else []),
    ])
    monkeypatch.setattr(azure, "add_user_to_group", lambda *args: success)
    if success:
        azure.main()
    else:
        with pytest.raises(SystemExit) as exc:
            azure.main()
        assert exc.value.code == exit_code
    events = [json.loads(line.split(":", 1)[1]) for line in capsys.readouterr().out.splitlines()
              if line.startswith("ASTERA_PROGRESS:")]
    assert any(event["progress"] == 74 for event in events)
    assert events[-1]["progress"] == 99
    assert f"failed {0 if success else 1}" in events[-1]["summary"]
    assert "already a member of 1" in events[-1]["summary"]


@pytest.mark.parametrize("status", [204, 403])
def test_azure_group_update_returns_result(monkeypatch, status):
    monkeypatch.setattr(azure.requests, "post", lambda *args, **kwargs:
                        SimpleNamespace(status_code=status, text="Access denied"))
    assert azure.add_user_to_group("group", "Group", "target", {}) is (status == 204)


@pytest.mark.parametrize("confirmation,success", [("n", True), ("y", True), ("y", False)])
def test_bitbucket_preview_and_update_summary(monkeypatch, capsys, confirmation, success):
    monkeypatch.setenv("ASTERA_PROGRESS", "1")
    monkeypatch.setattr(bitbucket, "visual_start_script", lambda: None)
    monkeypatch.setattr(bitbucket, "get_bitbucket_token", lambda: "test")
    monkeypatch.setattr(bitbucket, "get_interactive_inputs", lambda: ("workspace", "source", "target"))
    monkeypatch.setattr(bitbucket, "get_user_uuid", lambda *args: "{uuid}")
    monkeypatch.setattr(bitbucket, "get_workspace_repositories", lambda *args: [{"slug": "repo"}])
    monkeypatch.setattr(bitbucket, "get_explicit_permission", lambda *args: "read")
    grants = []

    def grant(*args):
        grants.append(args)
        return success

    monkeypatch.setattr(bitbucket, "grant_explicit_permission", grant)
    monkeypatch.setattr("builtins.input", lambda *args: confirmation)
    if confirmation == "y" and not success:
        with pytest.raises(SystemExit) as exc:
            bitbucket.main()
        assert exc.value.code == 1
    else:
        bitbucket.main()
    events = [json.loads(line.split(":", 1)[1]) for line in capsys.readouterr().out.splitlines()
              if line.startswith("ASTERA_PROGRESS:")]
    assert any(event["progress"] == 60 for event in events)
    assert events[-1]["progress"] == 99
    if confirmation == "n":
        assert not grants
        assert "Preview only" in events[-1]["summary"]
    else:
        assert len(grants) == 1
        assert f"failed {0 if success else 1}" in events[-1]["summary"]


@pytest.mark.parametrize("operation,error", [("repositories", SystemExit),
                                             ("permissions", bitbucket.RepoPermissionCheckError)])
def test_bitbucket_api_error_does_not_look_like_empty_results(monkeypatch, operation, error):
    monkeypatch.setattr(bitbucket.requests, "get", lambda *args, **kwargs:
                        SimpleNamespace(status_code=403, text="Access denied"))
    with pytest.raises(error):
        if operation == "repositories":
            bitbucket.get_workspace_repositories("workspace", {})
        else:
            bitbucket.get_explicit_permission("workspace", "repo", "source", {})


def test_bitbucket_rate_limit_is_retried_instead_of_skipping(monkeypatch):
    responses = iter([
        SimpleNamespace(status_code=429, headers={}),
        SimpleNamespace(status_code=429, headers={"Retry-After": "5"}),
        SimpleNamespace(status_code=200, json=lambda: {"permission": "write"}),
    ])
    sleeps = []
    monkeypatch.setattr(bitbucket.requests, "get", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(bitbucket.time, "sleep", sleeps.append)

    assert bitbucket.get_explicit_permission("workspace", "repo", "source", {}) == "write"
    assert sleeps == [60, 5]


def test_bitbucket_summary_mentions_unchecked_repositories(monkeypatch, capsys):
    monkeypatch.setenv("ASTERA_PROGRESS", "1")
    monkeypatch.setattr(bitbucket, "visual_start_script", lambda: None)
    monkeypatch.setattr(bitbucket, "get_bitbucket_token", lambda: "test")
    monkeypatch.setattr(bitbucket, "get_interactive_inputs", lambda: ("workspace", "source", "target"))
    monkeypatch.setattr(bitbucket, "get_user_uuid", lambda *args: "{uuid}")
    monkeypatch.setattr(bitbucket, "get_workspace_repositories", lambda *args: [{"slug": "repo"}])
    monkeypatch.setattr(bitbucket.requests, "get", lambda *args, **kwargs:
                        SimpleNamespace(status_code=403, text="Access denied"))

    bitbucket.main()

    events = [json.loads(line.split(":", 1)[1]) for line in capsys.readouterr().out.splitlines()
              if line.startswith("ASTERA_PROGRESS:")]
    assert events[-1]["summary"].endswith("Could not check 1.")
