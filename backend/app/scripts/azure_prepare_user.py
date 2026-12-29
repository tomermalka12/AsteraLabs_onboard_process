"""Prepare the target account for automatic onboarding using Microsoft Graph."""

import sys
from urllib.parse import quote

import requests
from azure.core.exceptions import AzureError

if __package__:
    from .azure_mirror_groups import add_user_to_group, get_graph_token, get_user_group_ids
    from .progress import change, report
else:
    from azure_mirror_groups import add_user_to_group, get_graph_token, get_user_group_ids
    from progress import change, report

GRAPH = "https://graph.microsoft.com/v1.0"
COMPANY = "Astera Labs"
E3_SKU = "05e9a617-0261-4cee-bb44-138d3ef5d965"  # Microsoft 365 E3 (SPE_E3)
ENROLLMENT_GROUPS = ("New Hires Device Enrollment Group", "New Mac Device Enrollment Group")


def graph_request(method, path, headers, **kwargs):
    response = requests.request(method, f"{GRAPH}/{path}", headers=headers, timeout=30, **kwargs)
    response.raise_for_status()
    return response


def prepare_user(target, headers):
    report(15, "Checking target account and license")
    user = graph_request("GET", f"users/{quote(target, safe='')}", headers, params={
        "$select": "id,accountEnabled,assignedLicenses,companyName,usageLocation",
    }).json()
    user_id = user["id"]
    enabled = user["accountEnabled"]
    if not isinstance(enabled, bool):
        raise ValueError("Graph did not return the target's account status. Check account read permissions.")
    user_path = f"users/{quote(user_id, safe='')}"
    has_e3 = any(license["skuId"].lower() == E3_SKU for license in user["assignedLicenses"])
    if not has_e3 and not user.get("usageLocation"):
        raise ValueError("Set the target's Usage location in Entra before assigning Microsoft 365 E3.")

    report(30, "Resolving enrollment groups")
    groups = []
    for name in ENROLLMENT_GROUPS:
        page = graph_request("GET", "groups", headers, params={
            "$filter": f"displayName eq '{name}'",
            "$select": "id,displayName,groupTypes",
            "$top": 2,
        }).json()
        matches = page["value"]
        if len(matches) != 1 or page.get("@odata.nextLink") or matches[0]["displayName"] != name:
            raise ValueError(f"Expected one Entra group named '{name}'. Check the group name and duplicates.")
        if "DynamicMembership" in matches[0]["groupTypes"]:
            raise ValueError(f"'{name}' uses dynamic membership and cannot be assigned manually.")
        groups.append((name, matches[0]["id"]))
    memberships = {group["id"] for group in get_user_group_ids(user_id, headers)}

    report(45, "Updating target account properties")
    properties = {}
    if not enabled:
        properties["accountEnabled"] = True
    if user.get("companyName") != COMPANY:
        properties["companyName"] = COMPANY
    if properties:
        graph_request("PATCH", user_path, headers, json=properties)
    change("Enable account", target, "applied" if "accountEnabled" in properties else "skipped")
    change("Set company name", COMPANY, "applied" if "companyName" in properties else "skipped")

    report(65, "Checking Microsoft 365 E3 assignment")
    if not has_e3:
        graph_request("POST", f"{user_path}/assignLicense", headers, json={
            "addLicenses": [{"skuId": E3_SKU, "disabledPlans": []}],
            "removeLicenses": [],
        })
    change("Assign license", "Microsoft 365 E3", "skipped" if has_e3 else "applied")

    report(80, "Ensuring enrollment group memberships")
    for name, group_id in groups:
        if group_id in memberships:
            change("Add to group", name, "skipped", "Target is already a member")
        elif add_user_to_group(group_id, name, user_id, headers):
            change("Add to group", name, "applied")
        else:
            change("Add to group", name, "failed")
            raise ValueError(f"Could not ensure membership in '{name}'. Check the Graph response above.")
    report(99, "Target account ready",
           "Account enabled, company name and Microsoft 365 E3 confirmed; both enrollment groups ensured.")


def main():
    try:
        target = input("Enter target Entra user email: ").strip()
        if not target:
            raise ValueError("A target email is required.")
        report(5, "Authenticating with Azure")
        prepare_user(target, {"Authorization": f"Bearer {get_graph_token()}"})
    except requests.HTTPError as exc:
        try:
            message = exc.response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = str(exc)
        print(f"Error preparing target Entra account (HTTP {exc.response.status_code}): {message}")
        return 1
    except (AzureError, requests.RequestException, ValueError, KeyError) as exc:
        print(f"Error preparing target Entra account: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
