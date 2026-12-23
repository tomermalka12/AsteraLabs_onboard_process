import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from app.services import jenkins


@pytest.fixture
def configured(monkeypatch):
    for key, value in {
        "JENKINS_URL": "http://localhost:8080",
        "JENKINS_USER": "test-user",
        "JENKINS_API_TOKEN": "test-token",
        "JENKINS_JOB": "Learning Folder/Onboard_pipline_test_01",
        "JENKINS_APP_URL": "http://127.0.0.1:8000",
    }.items():
        monkeypatch.setenv(key, value)
    return {
        "id": "abcdef123456", "status": "success",
        "jenkins": {"status": "pending", "url": None, "error": None},
    }


def test_trigger_submits_run_reference_not_script_inputs(monkeypatch, configured):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(jenkins.requests, "post", post)
    jenkins._submit(configured)
    assert configured["jenkins"]["status"] == "submitted"
    url, options = calls[0]
    assert url == "http://localhost:8080/job/Learning%20Folder/job/Onboard_pipline_test_01/buildWithParameters"
    assert options["data"] == {"APP_RUN_ID": "abcdef123456", "APP_URL": "http://127.0.0.1:8000"}
    assert options["auth"] == ("test-user", "test-token")
    assert options["allow_redirects"] is False
    assert "test-token" not in json.dumps(configured)


@pytest.mark.parametrize("failure", [403, 404, 302, "timeout"])
def test_trigger_failure_does_not_change_script_result(monkeypatch, configured, failure):
    def post(*args, **kwargs):
        if failure == "timeout":
            raise requests.Timeout("secret request internals")
        return SimpleNamespace(status_code=failure)

    monkeypatch.setattr(jenkins.requests, "post", post)
    jenkins._submit(configured)
    assert configured["status"] == "success"
    assert configured["jenkins"]["status"] == "failed"
    assert configured["jenkins"]["error"]
    assert "secret request internals" not in configured["jenkins"]["error"]


def test_missing_credentials_is_explicit(monkeypatch, configured):
    monkeypatch.delenv("JENKINS_API_TOKEN")
    jenkins._submit(configured)
    assert configured["jenkins"]["status"] == "failed"
    assert "configuration" in configured["jenkins"]["error"]


def test_disabled_integration_starts_no_thread(monkeypatch):
    monkeypatch.setenv("JENKINS_URL", "")
    job = {}
    jenkins.notify(job)
    assert job["jenkins"]["status"] == "disabled"


@pytest.fixture
def observer(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[3] / "ci/scripts/observe_run.py"
    spec = importlib.util.spec_from_file_location("observe_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "REPORT", tmp_path / "reports/app-run.json")
    return module


@pytest.mark.parametrize("status", ["success", "partial", "failed"])
def test_observer_follows_existing_run_and_reports_result(observer, monkeypatch, capsys, status):
    states = iter(["running", status])
    urls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            state = next(states)
            return json.dumps({
                "id": "abcdef123456", "script_id": "azure_mirror_groups",
                "status": state, "progress": 50 if state != "success" else 100,
                "phase": "Copying groups", "summary": "Result summary",
                "issues": ["Group update denied"] if state == "failed" else [],
                "exit_code": 1 if state == "failed" else 0,
                "group_failures": [{"service": "Azure", "group": "Team"}] if state == "partial" else [],
                "output": ["Not copied into the report"],
            }).encode()

    def urlopen(url, **kwargs):
        urls.append(url)
        return Response()

    monkeypatch.setattr(observer, "urlopen", urlopen)
    observer.watch_run("http://127.0.0.1:8000", "abcdef123456", interval=0)
    assert len(urls) == 2
    assert all(url.endswith("/api/jobs/abcdef123456") for url in urls)
    assert observer.report_result() == (0 if status == "success" else 1)
    if status == "partial":
        assert "Group not mirrored (Azure): Team" in capsys.readouterr().out
    assert "output" not in json.loads(observer.REPORT.read_text())


def test_observer_rejects_invalid_run_id(observer):
    with pytest.raises(ValueError, match="APP_RUN_ID"):
        observer.fetch_run("http://localhost:8000", "../not-a-run")


def test_observer_timeout_is_not_reported_as_success(observer, monkeypatch):
    job = {"script_id": "test", "status": "running", "phase": "Waiting", "progress": None}
    monkeypatch.setattr(observer, "fetch_run", lambda *args: job)
    with pytest.raises(TimeoutError, match="may still be running"):
        observer.watch_run("http://localhost:8000", "abcdef123456", timeout=0)
