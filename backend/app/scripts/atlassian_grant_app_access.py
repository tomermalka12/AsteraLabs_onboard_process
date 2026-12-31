import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

if __package__:
    from .atlassian_mirror_user_groups import JIRA_KEYS, DirectoryError, JiraSite, configured
    from .progress import change, report
else:
    from atlassian_mirror_user_groups import JIRA_KEYS, DirectoryError, JiraSite, configured
    from progress import change, report


# Membership in these groups grants Jira Software and Confluence access.
DEFAULT_ACCESS_GROUPS = "jira-software-users-asteralabs,confluence-users"


def access_groups():
    names = [n.strip() for n in os.getenv("ATLASSIAN_APP_ACCESS_GROUPS", DEFAULT_ACCESS_GROUPS).split(",")]
    names = [n for n in names if n]
    if not names:
        raise DirectoryError("ATLASSIAN_APP_ACCESS_GROUPS does not list any groups.")
    return names


def group_by_name(site, name):
    operation = f"Find Atlassian group '{name}'"
    page = site.json(site.request("GET", "/group/bulk", operation, params={"groupName": name}), operation)
    matches = [g for g in page.get("values", []) if isinstance(g, dict) and g.get("name") == name
               and isinstance(g.get("groupId"), str) and g["groupId"]] if isinstance(page, dict) else []
    if len(matches) != 1:
        raise DirectoryError(f"Access group '{name}' was not found. Check ATLASSIAN_APP_ACCESS_GROUPS.")
    return {"id": matches[0]["groupId"], "name": name}


def wait_before_onboarding_grant():
    """Give the account created earlier in onboarding time to appear in Atlassian."""
    remaining = int(os.getenv("ATLASSIAN_APP_ACCESS_WAIT_MINUTES", "10"))
    while remaining > 0:
        report(5, f"Waiting before granting app access ({remaining} min left)")
        print(f"Waiting {remaining} more minute(s) before granting app access...", flush=True)
        time.sleep(60)
        remaining -= 1


def grant_access():
    report(0, "Reading target user")
    jira = configured(JIRA_KEYS)
    if not all(jira):
        raise DirectoryError(f"Set {', '.join(JIRA_KEYS)} in the project .env file.")
    site = JiraSite(*jira)
    target_input = input("Target Atlassian email or account ID: ").strip()
    if not target_input:
        raise DirectoryError("A target user identifier is required.")

    if os.getenv("ASTERA_ONBOARDING") == "1":
        wait_before_onboarding_grant()
    report(10, "Finding user in Atlassian")
    target_id = site.resolve_user(target_input)
    report(25, "Reading app access groups")
    groups = [group_by_name(site, name) for name in access_groups()]
    current = site.groups_for(target_id)
    missing = [g for g in groups if g["id"] not in current]
    for group in groups:
        if group["id"] in current:
            change("Grant app access", group["name"], "skipped", "Already has access.")
    print(f"Target is missing {len(missing)} of {len(groups)} app access group(s).")
    for group in missing:
        print(f"  - {group['name']}")

    if not missing:
        report(99, "No changes needed", "Target already has Jira and Confluence access.")
        return 0
    if input("Grant the missing app access? (y/N): ").strip().lower() != "y":
        for group in missing:
            change("Grant app access", group["name"], "preview", "Target is missing this access group.")
        report(99, "Preview complete", f"Preview only; no changes made. {len(missing)} access group(s) missing.")
        return 0

    failed = 0
    for index, group in enumerate(missing, 1):
        print(f"Granting access via group: {group['name']}", flush=True)
        try:
            status, detail = site.add_group(group, target_id)
            if status == "applied":
                detail = "Access granted."
        except DirectoryError as exc:
            status, detail = "failed", str(exc)
            failed += 1
            print(f"Failed to grant '{group['name']}': {detail}")
        change("Grant app access", group["name"], status, detail)
        report(40 + 59 * index // len(missing), f"Processed {index} of {len(missing)} access groups")

    summary = f"Granted {len(missing) - failed} access group(s); failed {failed}."
    print(summary)
    report(99, "App access finished", summary)
    return int(failed > 0)


def main():
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    try:
        return grant_access()
    except (DirectoryError, EOFError) as exc:
        print(f"Error: {exc or 'Missing onboarding inputs.'}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
