import json
from types import SimpleNamespace

import pytest

from app.scripts import atlassian_mirror_user_groups as mirror


@pytest.mark.parametrize("confirm,exit_code", [("n", 0), ("y", 1)])
def test_mirrors_directory_groups_with_pagination_and_reports_failures(monkeypatch, capsys, confirm, exit_code):
    for key, value in {
        "ATLASSIAN_ORG_ID": "org", "ATLASSIAN_DIRECTORY_ID": "directory",
        "ATLASSIAN_ADMIN_API_KEY": "test-key", "ASTERA_PROGRESS": "1",
    }.items():
        monkeypatch.setenv(key, value)
    answers = iter(["source@example.com", "target@example.com", confirm])
    monkeypatch.setattr(mirror, "load_dotenv", lambda *_: None)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    writes = []
    base = "https://api.atlassian.com/admin/v2/orgs/org/directories/directory"

    def post(url, *, json, headers, timeout, allow_redirects):
        assert headers["Authorization"] == "Bearer test-key"
        assert url.startswith(base + "/")
        route = url[len(base):]
        links = {}
        if route == "/users/search":
            email, = json["emails"]
            data = [{"email": email.upper(), "accountId": email.split("@")[0], "status": "invited"}]
        elif route == "/groups/search":
            if json["accountIds"] == ["target"]:
                data = [{"id": "already", "name": "Same name"}]
            elif "cursor" not in json:
                data = [{"id": "already", "name": "Same name"}, {"id": "new", "name": "Same name"}]
                links = {"next": "page2"}
            else:
                assert json["cursor"] == "page2"
                data = [
                    {"id": "sync", "name": "Synced", "externalSynced": True},
                    {"id": "blocked", "name": "License limited"},
                ]
        else:
            assert route in ("/groups/new/memberships", "/groups/blocked/memberships")
            writes.append((route, json))
            return SimpleNamespace(status_code=204 if "/new/" in route else 409)
        return SimpleNamespace(status_code=200, json=lambda: {"data": data, "links": links})

    monkeypatch.setattr(mirror.requests, "post", post)
    assert mirror.main() == exit_code
    changes = [json.loads(line.split(":", 1)[1]) for line in capsys.readouterr().out.splitlines()
               if line.startswith("ASTERA_CHANGE:")]
    if confirm == "n":
        assert not writes
        assert [c["status"] for c in changes] == ["preview"] * 3
    else:
        assert writes == [
            ("/groups/new/memberships", {"accountId": "target"}),
            ("/groups/blocked/memberships", {"accountId": "target"}),
        ]
        assert [(c["target"], c["status"]) for c in changes] == [
            ("Same name", "applied"), ("Synced", "failed"), ("License limited", "failed"),
        ]
        assert "external identity provider" in changes[1]["detail"]
        assert "HTTP 409" in changes[2]["detail"]


@pytest.mark.parametrize("users", [
    [{"email": "similar@example.com", "accountId": "wrong"}],
    [{"email": "exact@example.com", "accountId": "one"}, {"email": "exact@example.com", "accountId": "two"}],
])
def test_directory_user_lookup_rejects_non_unique_exact_matches(monkeypatch, users):
    monkeypatch.setattr(mirror, "search", lambda *_: users)
    with pytest.raises(mirror.DirectoryError, match="No unique directory user"):
        mirror.resolve_user("exact@example.com", "directory", {})


def test_directory_search_rejection_is_not_treated_as_empty(monkeypatch):
    monkeypatch.setattr(mirror, "post", lambda *_: SimpleNamespace(status_code=403))
    with pytest.raises(mirror.DirectoryError, match="HTTP 403"):
        mirror.groups_for("user-id", "directory", {})


def test_falls_back_to_jira_site_api_without_org_settings(monkeypatch, capsys):
    for key in mirror.ORG_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in {"JIRA_DOMAIN": "acme.atlassian.net", "JIRA_USER": "admin@example.com",
                       "JIRA_API_TOKEN": "token", "ASTERA_PROGRESS": "1"}.items():
        monkeypatch.setenv(key, value)
    answers = iter(["source@example.com", "target-id", "y"])
    monkeypatch.setattr(mirror, "load_dotenv", lambda *_: None)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    writes = []
    groups = {"source": [{"groupId": "g1", "name": "jira-users"}, {"groupId": "g2", "name": "dev"},
                         {"groupId": "g3", "name": "synced"}],
              "target-id": [{"groupId": "g1", "name": "jira-users"}]}

    def request(method, url, *, auth, timeout, allow_redirects, headers, params=None, json=None):
        assert auth == ("admin@example.com", "token")
        path = url.removeprefix("https://acme.atlassian.net/rest/api/3")
        if path == "/user/search":
            data = [{"accountId": "other", "emailAddress": "source@example.com.au"},
                    {"accountId": "source", "emailAddress": "SOURCE@example.com"}]
        elif path == "/user":
            data = {"accountId": params["accountId"]}
        elif path == "/user/groups":
            data = groups[params["accountId"]]
        else:
            assert (method, path) == ("POST", "/group/user")
            writes.append((params["groupId"], json))
            if params["groupId"] == "g2":
                return SimpleNamespace(status_code=201)
            return SimpleNamespace(status_code=403, json=lambda: {"errorMessages": ["Group is managed by SCIM"]})
        return SimpleNamespace(status_code=200, json=lambda: data)

    monkeypatch.setattr(mirror.requests, "request", request)
    assert mirror.main() == 1
    changes = [json.loads(line.split(":", 1)[1]) for line in capsys.readouterr().out.splitlines()
               if line.startswith("ASTERA_CHANGE:")]
    assert writes == [("g2", {"accountId": "target-id"}), ("g3", {"accountId": "target-id"})]
    assert [(c["target"], c["status"]) for c in changes] == [("dev", "applied"), ("synced", "failed")]
    assert "HTTP 403" in changes[1]["detail"] and "SCIM" in changes[1]["detail"]
