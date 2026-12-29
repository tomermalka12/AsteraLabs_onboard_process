from types import SimpleNamespace

import pytest

from app.scripts import azure_prepare_user as azure


@pytest.fixture
def graph(monkeypatch):
    user = {"id": "target-id", "accountEnabled": False, "assignedLicenses": [],
            "companyName": "Old company", "usageLocation": "US"}
    group_names = ["New Hires Device Enrollment Group", "New Mac Device Enrollment Group"]
    matches = {
        f"displayName eq '{name}'": [{"id": f"group-{i}", "displayName": name, "groupTypes": []}]
        for i, name in enumerate(group_names)
    }
    group_ids = [{"id": "group-0"}]
    writes = []

    def request(method, url, *, headers, timeout, params=None, json=None):
        assert headers == {"Authorization": "Bearer test"}
        assert timeout == 30
        if method != "GET":
            writes.append((method, url, json))
            return SimpleNamespace(raise_for_status=lambda: None)
        if url.endswith("/users/new%40example.com"):
            assert params["$select"] == "id,accountEnabled,assignedLicenses,companyName,usageLocation"
            body = user
        else:
            assert url.endswith("/groups")
            body = {"value": matches[params["$filter"]]}
        return SimpleNamespace(json=lambda: body, raise_for_status=lambda: None)

    def add_group(group_id, name, user_id, headers):
        writes.append(("GROUP", group_id, user_id))
        return True

    monkeypatch.setattr(azure.requests, "request", request)
    monkeypatch.setattr(azure, "get_user_group_ids", lambda *_: group_ids)
    monkeypatch.setattr(azure, "add_user_to_group", add_group)
    return SimpleNamespace(user=user, matches=matches, group_ids=group_ids, writes=writes)


@pytest.mark.parametrize("already_prepared", [False, True])
def test_prepares_target_without_reapplying_existing_access(graph, already_prepared):
    if already_prepared:
        graph.user.update(accountEnabled=True, companyName="Astera Labs",
                          assignedLicenses=[{"skuId": "05E9A617-0261-4CEE-BB44-138D3EF5D965"}],
                          usageLocation=None)
        graph.group_ids.append({"id": "group-1"})
    azure.prepare_user("new@example.com", {"Authorization": "Bearer test"})

    assert graph.writes == ([] if already_prepared else [
        ("PATCH", "https://graph.microsoft.com/v1.0/users/target-id",
         {"accountEnabled": True, "companyName": "Astera Labs"}),
        ("POST", "https://graph.microsoft.com/v1.0/users/target-id/assignLicense",
         {"addLicenses": [{"skuId": "05e9a617-0261-4cee-bb44-138d3ef5d965", "disabledPlans": []}],
          "removeLicenses": []}),
        ("GROUP", "group-1", "target-id"),
    ])


@pytest.mark.parametrize("problem", ["account status", "usage location", "duplicate group", "dynamic group"])
def test_setup_validates_prerequisites_before_writing(graph, problem):
    group = graph.matches["displayName eq 'New Mac Device Enrollment Group'"]
    if problem == "account status":
        graph.user["accountEnabled"] = None
    elif problem == "usage location":
        graph.user["usageLocation"] = None
    elif problem == "duplicate group":
        group.append({**group[0], "id": "duplicate"})
    else:
        group[0]["groupTypes"] = ["DynamicMembership"]

    with pytest.raises(ValueError, match="account status|Usage location|Expected one|dynamic membership"):
        azure.prepare_user("new@example.com", {"Authorization": "Bearer test"})

    assert not graph.writes
