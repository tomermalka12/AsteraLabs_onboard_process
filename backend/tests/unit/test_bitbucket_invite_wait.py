from types import SimpleNamespace

import pytest

from app.scripts import bitbucket_mirror_groups as bb


@pytest.mark.parametrize("accepts_after", [2, None])
def test_onboarding_waits_for_bitbucket_invitation(monkeypatch, accepts_after):
    for key, value in {"JIRA_DOMAIN": "acme.atlassian.net", "JIRA_USER": "a", "JIRA_API_TOKEN": "t"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(bb.JiraSite, "resolve_user", lambda self, email: "acct-1")
    clock = {"now": 0.0, "checks": 0}
    monkeypatch.setattr(bb.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(bb.time, "sleep", lambda s: clock.__setitem__("now", clock["now"] + s))

    def get(url, headers, timeout):
        if url.endswith("/users/acct-1"):
            clock["checks"] += 1
            joined = accepts_after is not None and clock["checks"] > accepts_after
            return SimpleNamespace(status_code=200 if joined else 404, json=lambda: {"uuid": "{u-1}"})
        assert url.endswith("/workspaces/ws/members/{u-1}")
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(bb.requests, "get", get)
    if accepts_after:
        assert bb.resolve_onboarding_user("new@example.com", "ws", {}, wait_seconds=600, poll_seconds=60) == "{u-1}"
        assert clock["now"] == 120
    else:
        with pytest.raises(bb.DirectoryError, match="has not joined Bitbucket workspace 'ws' after waiting 10 minutes"):
            bb.resolve_onboarding_user("new@example.com", "ws", {}, wait_seconds=600, poll_seconds=60)
        assert clock["now"] == 600
