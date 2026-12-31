import json
from types import SimpleNamespace

import pytest

from app.scripts import atlassian_grant_app_access as grant


def test_default_access_groups_excludes_service_groups(monkeypatch):
    monkeypatch.delenv("ATLASSIAN_APP_ACCESS_GROUPS", raising=False)

    assert grant.access_groups() == ["jira-software-users-asteralabs", "confluence-users"]


@pytest.mark.parametrize("onboarding,minutes", [("1", 10), ("0", 0)])
def test_waits_only_during_onboarding(monkeypatch, onboarding, minutes):
    for key in grant.JIRA_KEYS:
        monkeypatch.setenv(key, "value")
    monkeypatch.setenv("JIRA_DOMAIN", "acme.atlassian.net")
    monkeypatch.setenv("ASTERA_ONBOARDING", onboarding)
    monkeypatch.delenv("ATLASSIAN_APP_ACCESS_WAIT_MINUTES", raising=False)
    monkeypatch.setattr(grant, "load_dotenv", lambda *_: None)
    monkeypatch.setattr("builtins.input", lambda _: "target@example.com")
    sleeps = []
    monkeypatch.setattr(grant.time, "sleep", sleeps.append)

    def resolve(*args):
        assert sum(sleeps) == minutes * 60
        raise grant.DirectoryError("stop after the wait")

    monkeypatch.setattr(grant.JiraSite, "resolve_user", resolve)

    assert grant.main() == 1


@pytest.mark.parametrize("confirm", ["n", "y"])
def test_grants_only_missing_access_groups(monkeypatch, capsys, confirm):
    for key, value in {"JIRA_DOMAIN": "acme.atlassian.net", "JIRA_USER": "admin@example.com",
                       "JIRA_API_TOKEN": "token", "ASTERA_PROGRESS": "1",
                       "ATLASSIAN_APP_ACCESS_GROUPS": "jira-users, confluence-users,service-desk"}.items():
        monkeypatch.setenv(key, value)
    answers = iter(["target@example.com", confirm])
    monkeypatch.setattr(grant, "load_dotenv", lambda *_: None)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    writes = []

    def request(method, url, *, auth, timeout, allow_redirects, headers, params=None, json=None):
        path = url.removeprefix("https://acme.atlassian.net/rest/api/3")
        if path == "/user/search":
            data = [{"accountId": "target", "emailAddress": "target@example.com"}]
        elif path == "/group/bulk":
            name = params["groupName"]
            data = {"values": [{"name": name, "groupId": f"id-{name}"}, {"name": name + "-x", "groupId": "other"}]}
        elif path == "/user/groups":
            data = [{"name": "jira-users", "groupId": "id-jira-users"}]
        else:
            writes.append(params["groupId"])
            if params["groupId"] == "id-service-desk":
                return SimpleNamespace(status_code=400, json=lambda: {"errorMessages": ["No seats available"]})
            return SimpleNamespace(status_code=201)
        return SimpleNamespace(status_code=200, json=lambda: data)

    monkeypatch.setattr(grant.JiraSite, "request", lambda self, method, path, operation, **kw: request(
        method, self.base + path, auth=self.auth, timeout=0, allow_redirects=False, headers={}, **kw))
    assert grant.main() == (1 if confirm == "y" else 0)
    changes = [json.loads(line.split(":", 1)[1]) for line in capsys.readouterr().out.splitlines()
               if line.startswith("ASTERA_CHANGE:")]
    statuses = [(c["target"], c["status"]) for c in changes]
    if confirm == "n":
        assert not writes
        assert statuses == [("jira-users", "skipped"), ("confluence-users", "preview"), ("service-desk", "preview")]
    else:
        assert writes == ["id-confluence-users", "id-service-desk"]
        assert statuses == [("jira-users", "skipped"), ("confluence-users", "applied"), ("service-desk", "failed")]
        assert "No seats available" in changes[2]["detail"]
