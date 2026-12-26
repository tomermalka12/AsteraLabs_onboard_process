import os
import sys
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import load_dotenv

if __package__:
    from .progress import change, report
else:
    from progress import change, report


REQUEST_TIMEOUT = 20


class DirectoryError(Exception):
    pass


ORG_KEYS = ("ATLASSIAN_ORG_ID", "ATLASSIAN_DIRECTORY_ID", "ATLASSIAN_ADMIN_API_KEY")
JIRA_KEYS = ("JIRA_DOMAIN", "JIRA_USER", "JIRA_API_TOKEN")


def configured(keys):
    return [os.getenv(key, "").strip() for key in keys]


def directory_config():
    values = configured(ORG_KEYS)
    missing = [key for key, value in zip(ORG_KEYS, values) if not value]
    if missing:
        raise DirectoryError(f"Set {', '.join(missing)} in the project .env file.")
    org_id, directory_id, api_key = values
    base = f"https://api.atlassian.com/admin/v2/orgs/{quote(org_id, safe='')}"
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    return f"{base}/directories/{quote(directory_id, safe='')}", headers


def post(url, headers, body, operation):
    try:
        return requests.post(url, headers=headers, json=body, timeout=REQUEST_TIMEOUT, allow_redirects=False)
    except requests.RequestException as exc:
        raise DirectoryError(f"{operation}: request could not be confirmed ({type(exc).__name__}).") from exc


def search(directory, headers, resource, filters):
    operation = f"Search Atlassian directory {resource}"
    body = {**filters, "limit": 100}
    seen_cursors = set()
    while True:
        response = post(f"{directory}/{resource}/search", headers, body, operation)
        if response.status_code != 200:
            raise DirectoryError(
                f"{operation}: HTTP {response.status_code}. Check directory settings and key permissions."
            )
        try:
            page = response.json()
        except ValueError as exc:
            raise DirectoryError(f"{operation}: invalid JSON.") from exc
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise DirectoryError(f"{operation}: expected a list of results.")
        links = page.get("links", {})
        if not isinstance(links, dict):
            raise DirectoryError(f"{operation}: invalid pagination links.")
        for item in page["data"]:
            if not isinstance(item, dict):
                raise DirectoryError(f"{operation}: invalid result.")
            yield item
        cursor = links.get("next")
        if cursor is None:
            return
        if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
            raise DirectoryError(f"{operation}: invalid or repeated pagination cursor.")
        seen_cursors.add(cursor)
        body = {**body, "cursor": cursor}


def resolve_user(identifier, directory, headers):
    email = "@" in identifier
    field, filter_key = ("email", "emails") if email else ("accountId", "accountIds")
    expected = identifier.casefold() if email else identifier
    matches = []
    for user in search(directory, headers, "users", {filter_key: [identifier]}):
        value = user.get(field)
        if isinstance(value, str) and (value.casefold() if email else value) == expected:
            matches.append(user.get("accountId"))
    if len(matches) != 1 or not isinstance(matches[0], str) or not matches[0]:
        raise DirectoryError(
            f"No unique directory user matched '{identifier}'. Check the email or Atlassian account ID."
        )
    return matches[0]


def groups_for(account_id, directory, headers):
    groups = {}
    for group in search(directory, headers, "groups", {"accountIds": [account_id]}):
        if not all(isinstance(group.get(key), str) and group[key] for key in ("id", "name")):
            raise DirectoryError("Atlassian returned a group without an ID or name.")
        groups[group["id"]] = group
    return groups


def add_group(group, target_id, directory, headers):
    if group.get("externalSynced") or group.get("managedBy") == "external":
        raise DirectoryError("Managed by an external identity provider. Update membership there.")
    group_id = quote(group["id"], safe="")
    response = post(f"{directory}/groups/{group_id}/memberships", headers,
                    {"accountId": target_id}, "Add Atlassian group membership")
    if response.status_code == 409 and group["id"] in groups_for(target_id, directory, headers):
        return "skipped", "Already a member."
    if response.status_code != 204:
        raise DirectoryError(f"Atlassian rejected the membership update (HTTP {response.status_code}).")
    return "applied", "Membership added."


class JiraSite:
    """Same groups as Atlassian Administration, managed through a Jira admin's site API token."""

    def __init__(self, domain, user, token):
        self.base = (domain if domain.startswith("http") else f"https://{domain}").rstrip("/") + "/rest/api/3"
        self.auth = (user, token)

    def request(self, method, path, operation, **kwargs):
        try:
            return requests.request(method, f"{self.base}{path}", auth=self.auth, timeout=REQUEST_TIMEOUT,
                                    allow_redirects=False, headers={"Accept": "application/json"}, **kwargs)
        except requests.RequestException as exc:
            raise DirectoryError(f"{operation}: request could not be confirmed ({type(exc).__name__}).") from exc

    def json(self, response, operation):
        if response.status_code != 200:
            raise DirectoryError(f"{operation}: HTTP {response.status_code}. Check JIRA_* settings and permissions.")
        try:
            return response.json()
        except ValueError as exc:
            raise DirectoryError(f"{operation}: invalid JSON.") from exc

    def resolve_user(self, identifier):
        if "@" in identifier:
            operation = "Search Atlassian users"
            users = self.json(self.request("GET", "/user/search", operation,
                                           params={"query": identifier, "maxResults": 50}), operation)
            matches = [u.get("accountId") for u in users if isinstance(u, dict)
                       and str(u.get("emailAddress", "")).casefold() == identifier.casefold()]
        else:
            response = self.request("GET", "/user", "Get Atlassian user", params={"accountId": identifier})
            matches = [] if response.status_code == 404 else [self.json(response, "Get Atlassian user").get("accountId")]
        if len(matches) != 1 or not isinstance(matches[0], str) or not matches[0]:
            raise DirectoryError(
                f"No unique Atlassian user matched '{identifier}'. Check the email or Atlassian account ID."
            )
        return matches[0]

    def groups_for(self, account_id):
        operation = "Read Atlassian user groups"
        groups = {}
        for group in self.json(self.request("GET", "/user/groups", operation, params={"accountId": account_id}),
                               operation):
            if not isinstance(group, dict) or not all(isinstance(group.get(k), str) and group[k]
                                                      for k in ("groupId", "name")):
                raise DirectoryError("Atlassian returned a group without an ID or name.")
            groups[group["groupId"]] = {"id": group["groupId"], "name": group["name"]}
        return groups

    def add_group(self, group, target_id):
        response = self.request("POST", "/group/user", "Add Atlassian group membership",
                                params={"groupId": group["id"]}, json={"accountId": target_id})
        if response.status_code == 201:
            return "applied", "Membership added."
        if response.status_code == 400 and group["id"] in self.groups_for(target_id):
            return "skipped", "Already a member."
        try:
            reason = "; ".join(response.json().get("errorMessages", []))
        except (ValueError, AttributeError):
            reason = ""
        raise DirectoryError(f"Atlassian rejected the membership update (HTTP {response.status_code})."
                             + (f" {reason}" if reason else ""))


class OrgDirectory:
    def __init__(self):
        self.directory, self.headers = directory_config()

    def resolve_user(self, identifier):
        return resolve_user(identifier, self.directory, self.headers)

    def groups_for(self, account_id):
        return groups_for(account_id, self.directory, self.headers)

    def add_group(self, group, target_id):
        return add_group(group, target_id, self.directory, self.headers)


def select_backend():
    if all(configured(ORG_KEYS)):
        print("Using Atlassian Administration organization API.")
        return OrgDirectory()
    jira = configured(JIRA_KEYS)
    if all(jira):
        print("Using Jira site admin API (Atlassian Administration API key not configured).")
        return JiraSite(*jira)
    raise DirectoryError(
        f"Set either {', '.join(ORG_KEYS)} or {', '.join(JIRA_KEYS)} in the project .env file."
    )


def mirror_groups():
    report(0, "Reading user identifiers")
    backend = select_backend()
    source_input = input("Source Atlassian email or account ID: ").strip()
    target_input = input("Target Atlassian email or account ID: ").strip()
    if not source_input or not target_input:
        raise DirectoryError("Both source and target user identifiers are required.")

    report(10, "Finding users in Atlassian")
    source_id = backend.resolve_user(source_input)
    target_id = backend.resolve_user(target_input)
    if source_id == target_id:
        raise DirectoryError("Source and target resolve to the same Atlassian user; no changes made.")
    report(30, "Reading Atlassian groups")
    source_groups = backend.groups_for(source_id)
    target_groups = backend.groups_for(target_id)
    missing = [group for group_id, group in source_groups.items() if group_id not in target_groups]
    print(f"Found {len(source_groups)} source group(s); {len(missing)} missing from the target.")
    for group in missing:
        print(f"  - {group['name']}")

    if not missing:
        report(99, "No changes needed", "Target already belongs to all source groups.")
        return 0
    if input("Add the missing groups to the target user? (y/N): ").strip().lower() != "y":
        for group in missing:
            change("Add to group", group["name"], "preview", "Target is missing from this group.")
        report(99, "Preview complete", f"Preview only; no changes made. {len(missing)} missing group(s).")
        return 0

    counts = {"applied": 0, "skipped": 0, "failed": 0}
    for index, group in enumerate(missing, 1):
        print(f"Processing Atlassian group: {group['name']}", flush=True)
        try:
            status, detail = backend.add_group(group, target_id)
        except DirectoryError as exc:
            status, detail = "failed", str(exc)
            print(f"Failed to mirror '{group['name']}': {detail}")
        counts[status] += 1
        change("Add to group", group["name"], status, detail)
        report(50 + 49 * index // len(missing), f"Processed {index} of {len(missing)} groups")

    summary = f"Added {counts['applied']} group(s); already a member of {counts['skipped']}; failed {counts['failed']}."
    print(summary)
    report(99, "Group processing finished", summary)
    return int(counts["failed"] > 0)


def main():
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    try:
        return mirror_groups()
    except (DirectoryError, EOFError) as exc:
        print(f"Error: {exc or 'Missing onboarding inputs.'}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
