###### Start Safe Header ######
# Developed by: Tomer Malka Pinto
# Purpose: Copy Bitbucket Users from One Group to Another with Display Names
# Date: 12/08/2026
# Version: 1.4.0
###### End Safe Header ########

import os
import sys
import requests
from colorama import Fore, Style, init
import pyfiglet
from dotenv import load_dotenv

if __package__:
    from .progress import change, report
else:
    from progress import change, report


def visual_start_script():
    init(autoreset=True)
    figlet = pyfiglet.Figlet(font="slant")
    big_title = figlet.renderText("Bitbucket Copy Users Script")
    border = "=" * 70

    print(Fore.CYAN + Style.BRIGHT + border)
    print(Fore.GREEN + Style.BRIGHT + big_title)
    print(Fore.CYAN + Style.BRIGHT + border)

    print(f"  {Fore.GREEN}{Style.BRIGHT}Developed by:{Style.RESET_ALL} Tomer Malka Pinto")
    print(f"  {Fore.GREEN}{Style.BRIGHT}Version:{Style.RESET_ALL}      1.4.0")
    print(Fore.CYAN + Style.BRIGHT + border + "\n")


def get_bitbucket_token():
    token = os.getenv("BITBUCKET_TOKEN")
    if not token:
        print(f"{Fore.RED}Error: BITBUCKET_TOKEN is not set in environment or .env file.")
        sys.exit(1)
    return token


def get_interactive_inputs():
    workspace = os.getenv("BITBUCKET_WORKSPACE")
    if not workspace:
        workspace = input("Enter Workspace Slug: ").strip()

    source_group = input("Enter Source Group Name: ").strip()
    target_group = input("Enter Target Group Name: ").strip()

    if not workspace or not source_group or not target_group:
        print(f"{Fore.RED}Error: Workspace, Source Group, and Target Group are all required.")
        sys.exit(1)

    return workspace.strip(), source_group, target_group


def extract_user_info(item):
    """Extracts (identifier, display_name) from user dictionary or string."""
    if isinstance(item, dict):
        # Extract ID for the API
        user_id = (
            item.get("account_id") or 
            item.get("uuid") or 
            item.get("username") or 
            item.get("user", {}).get("account_id") or
            item.get("user", {}).get("username")
        )
        # Extract readable name for terminal logs
        display_name = (
            item.get("display_name") or 
            item.get("user", {}).get("display_name") or 
            user_id
        )
        return user_id, display_name
    elif isinstance(item, str):
        return item.strip(), item.strip()
    
    return None, None


def main():
    report(0, "Reading inputs")
    load_dotenv()
    visual_start_script()
    token = get_bitbucket_token()
    workspace, source_group, target_group = get_interactive_inputs()

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    # Format group names into API slugs
    source_slug = source_group.strip().lower().replace(" ", "-")
    target_slug = target_group.strip().lower().replace(" ", "-")

    # 1. Fetch users from source group
    source_group_url = f"https://api.bitbucket.org/1.0/groups/{workspace}/{source_slug}/members"
    print(f"{Fore.CYAN}Fetching members from source group '{source_group}'...")
    report(10, "Fetching source group members")
    
    response = requests.get(source_group_url, headers=headers)
    if response.status_code != 200:
        print(f"{Fore.RED}Error fetching users from source group ({response.status_code}): {response.text}")
        sys.exit(1)

    try:
        source_data = response.json()
    except Exception as e:
        print(f"{Fore.RED}Failed to parse source group JSON response: {e}")
        sys.exit(1)

    source_users = source_data if isinstance(source_data, list) else source_data.get("values", [])

    if not source_users:
        print(f"{Fore.YELLOW}No users found in source group '{source_group}'.")
        report(99, "Nothing to copy", "Source group has no users. No changes were made.")
        sys.exit(0)

    # 2. Fetch existing members in target group
    target_group_url = f"https://api.bitbucket.org/1.0/groups/{workspace}/{target_slug}/members"
    print(f"{Fore.CYAN}Fetching existing members from target group '{target_group}'...")
    report(30, "Fetching target group members")
    
    target_response = requests.get(target_group_url, headers=headers)
    target_users_list = []
    
    if target_response.status_code == 200:
        try:
            target_data = target_response.json()
            target_users_list = target_data if isinstance(target_data, list) else target_data.get("values", [])
        except Exception:
            pass

    # Build set of existing target IDs/usernames (case-insensitive)
    existing_target_ids = set()
    for item in target_users_list:
        uid, _ = extract_user_info(item)
        if uid:
            existing_target_ids.add(str(uid).lower())

    # 3. Add source users to target group
    added = skipped = failed = 0
    report(40, "Adding users to target group")
    for index, item in enumerate(source_users, 1):
        user_id, display_name = extract_user_info(item)

        if not user_id:
            print(f"{Fore.YELLOW}Skipping unrecognized user entry: {item}")
            skipped += 1
            change("Add to group", str(item), "skipped", "Unrecognized user entry")
            continue

        # Check if user is already in target group
        if str(user_id).lower() in existing_target_ids:
            print(f"{Fore.YELLOW}The user '{display_name}' ({user_id}) is already part of '{target_group}' -- skips")
            skipped += 1
            change("Add to group", display_name, "skipped", f"Already a member of {target_group}")
            report(40 + int(59 * index / len(source_users)),
                   f"Processed {index} of {len(source_users)} users")
            continue

        # Add user to target group using account_id / uuid
        add_user_url = f"https://api.bitbucket.org/1.0/groups/{workspace}/{target_slug}/members/{requests.utils.quote(user_id)}"
        add_response = requests.put(add_user_url, headers=headers, json={})

        if add_response.status_code in (200, 201, 204):
            print(f"{Fore.GREEN}Successfully added '{display_name}' ({user_id}) to '{target_group}'.")
            added += 1
            change("Add to group", display_name, "applied", f"Added to {target_group}")
        else:
            print(f"{Fore.RED}Failed to add '{display_name}' ({add_response.status_code}): {add_response.text}")
            failed += 1
            change("Add to group", display_name, "failed",
                   f"HTTP {add_response.status_code} adding to {target_group}")
        report(40 + int(59 * index / len(source_users)),
               f"Processed {index} of {len(source_users)} users")

    summary = f"Added {added} users; skipped {skipped}; failed {failed}."
    print(summary)
    report(99, "User processing finished", summary)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()