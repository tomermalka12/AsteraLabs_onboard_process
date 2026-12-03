import pytest

from app.scripts import bitbucket_mirror_groups as m


def test_missing_token_exits(monkeypatch):
    monkeypatch.delenv("BITBUCKET_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        m.get_bitbucket_token()


def test_token_returned(monkeypatch):
    monkeypatch.setenv("BITBUCKET_TOKEN", "abc")
    assert m.get_bitbucket_token() == "abc"
