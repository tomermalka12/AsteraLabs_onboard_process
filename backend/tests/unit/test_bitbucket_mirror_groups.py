import pytest

from app.scripts import bitbucket_mirror_groups as m


def test_missing_token_exits(monkeypatch):
    monkeypatch.delenv("BITBUCKET_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        m.get_bitbucket_token()


def test_token_returned(monkeypatch):
    monkeypatch.setenv("BITBUCKET_TOKEN", "abc")
    assert m.get_bitbucket_token() == "abc"


class _Resp:
    def __init__(self, status_code, text=""):
        self.status_code = status_code
        self.text = text


def test_unavailable_repo_raises_skippable_error(monkeypatch):
    monkeypatch.setattr(m.requests, "get", lambda *a, **k: _Resp(403, "Repository currently not available."))
    with pytest.raises(m.RepoPermissionCheckError, match="403"):
        m.get_explicit_permission("ws", "pdguru-corpus", "{uuid}", {})


def test_unauthorized_still_exits(monkeypatch):
    monkeypatch.setattr(m.requests, "get", lambda *a, **k: _Resp(401, "bad token"))
    with pytest.raises(SystemExit):
        m.get_explicit_permission("ws", "repo", "{uuid}", {})


@pytest.mark.parametrize("name,slug,expected", [
    ("Roadstar FW", "roadstar-fw", True),
    ("PLIOPS-tools", "pliops-tools", True),
    ("chiron", "chiron", True),
    ("My Spider", "my-spider", False),
    ("pdguru-corpus", "pdguru-corpus", False),
])
def test_is_excluded_repo(name, slug, expected):
    assert m.is_excluded_repo(name, slug) is expected
