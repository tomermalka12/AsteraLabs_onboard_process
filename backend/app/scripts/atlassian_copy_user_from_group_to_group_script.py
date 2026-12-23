###### Start Safe Header ######
# Developed by: Tomer Malka Pinto
# Purpose: Copy Users from Bitbucket Group to Jira Group with Display Names
# Date: 12/08/2026
# Version: 1.2.0
###### End Safe Header ########

import os
import sys
import requests
from requests.auth import HTTPBasicAuth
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
    big_title = figlet.renderText("BB to Jira Group Copy")
    border = "=" * 70

    print(Fore.CYAN + Style.BRIGHT + border)
    print(Fore.GREEN + Style.BRIGHT + big_title)
    print(Fore.CYAN + Style.BRIGHT + border)

    print(f"  {Fore.GREEN}{Style.BRIGHT}Developed by:{Style.RESET_ALL} Tomer Malka Pinto")
    print(f"  {Fore.GREEN}{Style.BRIGHT}Version:{Style.RESET_ALL}      1.5.0")
    print(Fore.CYAN + Style.BRIGHT + border + "\n")


def get_env_credentials():
    bb_token = os.getenv("BITBUCKET_TOKEN")
    jira_user = os.getenv("JIRA_USER")
    jira_token = os.getenv("JIRA_API_TOKEN")

    if not bb_token or not jira_user or not jira_token:
        print(f"{Fore.RED}Error: BITBUCKET_TOKEN, JIRA_USER, and JIRA_API_TOKEN must be set in environment or .env file.")
        sys.exit(1)
    
    return bb_token, jira_user, jira_token


def get_interactive_inputs():
    workspace = os.getenv("BITBUCKET_WORKSPACE")
    if not workspace:
        workspace = input("Enter Bitbucket Workspace Slug: ").strip()

    jira_domain = os.getenv("JIRA_DOMAIN")
    if not jira_domain:
        jira_domain = input("Enter Jira Domain (e.g., yourcompany.atlassian.net): ").strip()

    source_group = input("Enter Source Bitbucket Group Name: ").strip()
    target_group = input("Enter Target Jira Group Name: ").strip()

    if not workspace or not jira_domain or not source_group or not target_group:
        print(f"{Fore.RED}Error: Workspace, Jira Domain, Source Group, and Target Group are all required.")
        sys.exit(1)

    # Clean up domain if user pasted a full URL
    jira_domain = jira_domain.replace("https://", "").replace("http://", "").strip("/")

    return workspace.strip(), jira_domain, source_group, target_group


def extract_user_info(item):
    """Extracts (identifier, display_name) from user dictionary or string."""
    if isinstance(item, dict):
        # Extract ID for the API (Atlassian accountId)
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
    
    bb_token, jira_user, jira_token = get_env_credentials()
    workspace, jira_domain, source_group, target_group = get_interactive_inputs()

    bb_headers = {
        "Authorization": f"Bearer {bb_token}",
        "Content-Type": "application/json"
    }

    jira_auth = HTTPBasicAuth(jira_user, jira_token)
    jira_headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }

    source_slug = source_group.strip().lower().replace(" ", "-")

    # 1. Fetch users from Bitbucket source group
    source_group_url = f"https://api.bitbucket.org/1.0/groups/{workspace}/{source_slug}/members"
    print(f"\n{Fore.CYAN}Fetching members from Bitbucket group '{source_group}'...")
    report(10, "Fetching Bitbucket group members")
    
    response = requests.get(source_group_url, headers=bb_headers)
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

    # 2. Fetch existing members in target Jira group
    target_group_url = f"https://{jira_domain}/rest/api/3/group/member"
    print(f"{Fore.CYAN}Fetching existing members from Jira target group '{target_group}'...")
    report(30, "Fetching Jira group members")
    
    target_response = requests.get(target_group_url, auth=jira_auth, headers=jira_headers, params={"groupname": target_group})
    
    existing_target_ids = set()
    if target_response.status_code == 200:
        try:
            target_data = target_response.json()
            target_users_list = target_data.get("values", [])
            for item in target_users_list:
                acc_id = item.get("accountId")
                if acc_id:
                    existing_target_ids.add(str(acc_id).lower())
        except Exception:
            pass
    elif target_response.status_code == 404:
        print(f"{Fore.YELLOW}Warning: Target group '{target_group}' not found in Jira. Creating it might be required first.")
    else:
        print(f"{Fore.YELLOW}Warning: Could not fetch Jira group members ({target_response.status_code}).")

    # 3. Add source users to Jira target group
    print(f"\n{Fore.CYAN}Starting user migration to Jira...{Style.RESET_ALL}")
    add_user_url = f"https://{jira_domain}/rest/api/3/group/user"
    added = skipped = failed = 0
    report(40, "Adding users to Jira group")

    for index, item in enumerate(source_users, 1):
        user_id, display_name = extract_user_info(item)

        if not user_id:
            print(f"{Fore.YELLOW}Skipping unrecognized user entry: {item}")
            skipped += 1
            change("Add to Jira group", str(item), "skipped", "Unrecognized user entry")
            continue

        # Check if user is already in target group
        if str(user_id).lower() in existing_target_ids:
            print(f"{Fore.YELLOW}The user '{display_name}' ({user_id}) is already part of '{target_group}' -- skips")
            skipped += 1
            change("Add to Jira group", display_name, "skipped", f"Already a member of {target_group}")
            report(40 + int(59 * index / len(source_users)),
                   f"Processed {index} of {len(source_users)} users")
            continue

        # Add user to Jira target group using accountId
        add_response = requests.post(
            add_user_url, 
            auth=jira_auth, 
            headers=jira_headers, 
            params={"groupname": target_group},
            json={"accountId": user_id}
        )

        if add_response.status_code in (200, 201, 204):
            print(f"{Fore.GREEN}Successfully added '{display_name}' ({user_id}) to '{target_group}'.")
            added += 1
            change("Add to Jira group", display_name, "applied", f"Added to {target_group}")
        elif add_response.status_code == 400 and "already a member" in add_response.text.lower():
            print(f"{Fore.YELLOW}The user '{display_name}' ({user_id}) is already part of '{target_group}' -- skips")
            skipped += 1
            change("Add to Jira group", display_name, "skipped", f"Already a member of {target_group}")
        else:
            print(f"{Fore.RED}Failed to add '{display_name}' ({add_response.status_code}): {add_response.text}")
            failed += 1
            change("Add to Jira group", display_name, "failed",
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