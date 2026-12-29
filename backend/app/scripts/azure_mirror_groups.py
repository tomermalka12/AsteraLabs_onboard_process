###### Start Safe Header ######
# Developed by: Tomer Malka Pinto
# Purpose: Automate Azure groups copying flow
# date: 10/08/2026
# version: 1.2.0
###### End Safe Header ########

import os
import sys
import urllib.parse
from azure.identity import DefaultAzureCredential
from colorama import Fore, Style, init
import pyfiglet
import requests

if __package__:
    from .progress import GROUP_UPDATE_FAILURES_EXIT_CODE, change, report
else:
    from progress import GROUP_UPDATE_FAILURES_EXIT_CODE, change, report

init(autoreset=True)


def Visual_start_script():
    figlet = pyfiglet.Figlet(font="slant")
    big_title = figlet.renderText("Azure Copy Groups Script")
    border = "=" * 70

    print(Fore.CYAN + Style.BRIGHT + border)
    print(Fore.GREEN + Style.BRIGHT + big_title)
    print(Fore.CYAN + Style.BRIGHT + border)

    # Developer details
    print(
        f"  {Fore.GREEN}{Style.BRIGHT}Developed by:{Style.RESET_ALL} Tomer Malka Pinto"
    )
    print(f"  {Fore.GREEN}{Style.BRIGHT}Version:{Style.RESET_ALL}      1.2.0")
    print(Fore.CYAN + Style.BRIGHT + border + "\n")


def get_graph_token():
    """Get an access token specifically for Microsoft Graph API."""
    credential = DefaultAzureCredential()
    token = credential.get_token("https://graph.microsoft.com/.default")
    return token.token


def get_users_from_input():
    source_user = input("Enter Source User (email or Object ID): ").strip()
    target_user = input("Enter Target User (email or Object ID): ").strip()

    if not source_user or not target_user:
        print(f"{Fore.RED}Error: Both source and target users are required.")
        sys.exit(1)

    return source_user, target_user


def get_user_object_id(user_identifier, headers):
    """Fetch the target user's 36-character Object ID (GUID) given an email or ID."""
    encoded_identifier = urllib.parse.quote(user_identifier, safe="")
    url = (
        f"https://graph.microsoft.com/v1.0/users/{encoded_identifier}?$select=id"
    )
    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    return response.json()["id"]


def get_user_group_ids(user_identifier, headers):
    """Fetch all direct non-dynamic group IDs and names a user belongs to, handling pagination."""
    encoded_identifier = urllib.parse.quote(user_identifier, safe="")
    url = f"https://graph.microsoft.com/v1.0/users/{encoded_identifier}/memberOf"
    groups = []

    while url:
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        data = response.json()

        for item in data.get("value", []):
            if item.get("@odata.type") == "#microsoft.graph.group":
                # Skip dynamic groups as membership is rule-based and cannot be manually assigned
                group_types = item.get("groupTypes", [])
                if "DynamicMembership" in group_types:
                    continue

                groups.append(
                    {"id": item["id"], "name": item.get("displayName") or item["id"]}
                )

        # Process next page if user belongs to >100 groups
        url = data.get("@odata.nextLink")

    return groups


def add_user_to_group(group_id, group_name, target_object_id, headers):
    """Add target user to a specific group using their Object ID."""
    url = f"https://graph.microsoft.com/v1.0/groups/{group_id}/members/$ref"

    body = {
        "@odata.id": f"https://graph.microsoft.com/v1.0/directoryObjects/{target_object_id}"
    }

    try:
        response = requests.post(url, headers=headers, json=body, timeout=30)
    except requests.RequestException as exc:
        print(f"{Fore.RED}Could not confirm group addition for '{group_name}' ({group_id}): {exc}")
        return False
    if response.status_code == 204:
        print(
            f"{Fore.GREEN}Successfully added user to group: '{group_name}' ({group_id})"
        )
        return True
    else:
        print(
            f"{Fore.RED}Failed to add user to group '{group_name}' ({group_id}): {response.text}"
        )
        return False


def main():
    Visual_start_script()
    report(0, "Reading inputs")
    # 1. Fetch Environment Variables & Token
    source_user = os.environ.get("AZURE_SOURCE_USER")
    target_user = os.environ.get("AZURE_TARGET_USER")

    if not source_user or not target_user:
        source_user, target_user = get_users_from_input()

    report(5, "Authenticating with Azure")
    token = get_graph_token()
    report(15, "Resolving target user")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    # 2. Resolve target user's Object ID (Required for adding to groups)
    print(
        f"{Fore.YELLOW}Resolving target user Object ID for: {target_user}..."
    )
    try:
        target_object_id = get_user_object_id(target_user, headers)
    except Exception as e:
        print(f"{Fore.RED}Failed to resolve Object ID for {target_user}: {e}")
        sys.exit(1)

    # 3. Get groups for both users
    report(25, "Fetching source groups")
    print(f"Fetching groups for source user: {source_user}...")
    source_groups = get_user_group_ids(source_user, headers)

    report(40, "Fetching target groups")
    print(f"Fetching groups for target user: {target_user}...")
    target_groups = get_user_group_ids(target_user, headers)

    # Create a set of group IDs the target user is already in
    target_group_ids = {g["id"] for g in target_groups}

    # 4. Compare and Copy
    print(
        f"\n{Fore.CYAN}--- Starting Group Membership Sync ---{Style.RESET_ALL}"
    )
    copied = skipped = failed = 0
    report(50, "Comparing group memberships")
    for index, group in enumerate(source_groups, 1):
        if group["id"] not in target_group_ids:
            print(f"Copying group membership: '{group['name']}'...")
            success = add_user_to_group(
                group["id"], group["name"], target_object_id, headers
            )
            if success:
                copied += 1
                change("Add to group", group["name"], "applied", f"Added {target_user}")
            else:
                failed += 1
                change("Add to group", group["name"], "failed", f"Could not add {target_user}")
        else:
            skipped += 1
            change("Add to group", group["name"], "skipped", f"{target_user} is already a member")
            print(
                f"{Fore.YELLOW}Target user is already in group: '{group['name']}'"
            )
        report(50 + int(49 * index / len(source_groups)),
               f"Processed {index} of {len(source_groups)} groups")

    summary = f"Copied {copied} groups; already a member of {skipped}; failed {failed}."
    print(summary)
    report(99, "Group processing finished", summary)
    if failed:
        sys.exit(GROUP_UPDATE_FAILURES_EXIT_CODE if os.getenv("ASTERA_ONBOARDING") == "1" else 1)


if __name__ == "__main__":
    main()

