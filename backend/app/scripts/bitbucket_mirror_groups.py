###### Start Safe Header ######
# Developed by: Tomer Malka Pinto
# Purpose: Mirror Bitbucket Explicit Individual Repo Permissions Only
# date: 12/08/2026
# version: 2.6.0
###### End Safe Header ########

import math
import os
import sys
import time
import requests
from colorama import Fore, Style, init
import pyfiglet
from dotenv import load_dotenv

if __package__:
    from .atlassian_mirror_user_groups import JIRA_KEYS, DirectoryError, JiraSite, configured
    from .progress import change, report
else:
    from atlassian_mirror_user_groups import JIRA_KEYS, DirectoryError, JiraSite, configured
    from progress import change, report

load_dotenv()
init(autoreset=True)

def visual_start_script():
    figlet = pyfiglet.Figlet(font="slant")
    big_title = figlet.renderText("Bitbucket Copy Repositories Script")
    border = "=" * 70

    print(Fore.CYAN + Style.BRIGHT + border)
    print(Fore.GREEN + Style.BRIGHT + big_title)
    print(Fore.CYAN + Style.BRIGHT + border)

    print(f"  {Fore.GREEN}{Style.BRIGHT}Developed by:{Style.RESET_ALL} Tomer Malka Pinto")
    print(f"  {Fore.GREEN}{Style.BRIGHT}Version:{Style.RESET_ALL}      2.6.0 (Strict Permission Matching)")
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

    source_user = input("Enter Source User (Username, Email, or UUID): ").strip()
    target_user = input("Enter Target User (Username, Email, or UUID): ").strip()

    if not workspace or not source_user or not target_user:
        print(f"{Fore.RED}Error: Workspace, Source User, and Target User are all required.")
        sys.exit(1)

    return workspace.strip(), source_user, target_user

def get_user_uuid(user_identifier, workspace, headers):
    user_identifier = user_identifier.strip()

    if user_identifier.startswith("{") and user_identifier.endswith("}"):
        return user_identifier

    raw_term = user_identifier.split("@")[0].lower() if "@" in user_identifier else user_identifier.lower()
    clean_term = raw_term.replace(".", " ").replace("_", " ").replace("-", " ")
    search_parts = [p for p in clean_term.split() if len(p) > 1]

    print(f"{Fore.CYAN}Searching workspace '{workspace}' members for '{user_identifier}'...")

    url = f"https://api.bitbucket.org/2.0/workspaces/{workspace}/members"
    all_members = []

    while url:
        res = requests.get(url, headers=headers, timeout=30)
        if res.status_code == 200:
            data = res.json()
            for member in data.get("values", []):
                user = member.get("user", {})
                display_name = user.get("display_name", "")
                nickname = user.get("nickname", "")
                uuid = user.get("uuid", "")

                if not uuid:
                    continue

                all_members.append({"name": display_name, "nickname": nickname, "uuid": uuid})
                d_lower = display_name.lower()
                n_lower = nickname.lower()

                if raw_term in [d_lower, n_lower] or clean_term in [d_lower, n_lower]:
                    print(f"  {Fore.GREEN}✔ Matched user:{Style.RESET_ALL} {display_name} ({uuid})")
                    return uuid

                if search_parts and all(part in d_lower or part in n_lower for part in search_parts):
                    print(f"  {Fore.GREEN}✔ Matched user:{Style.RESET_ALL} {display_name} ({uuid})")
                    return uuid

            url = data.get("next")
        else:
            break

    url = f"https://api.bitbucket.org/2.0/users/{user_identifier}"
    res = requests.get(url, headers=headers, timeout=30)
    if res.status_code == 200:
        return res.json().get("uuid")

    print(f"\n{Fore.RED}Error: Could not resolve '{user_identifier}' in workspace '{workspace}'.")
    if all_members:
        print(f"\n{Fore.YELLOW}Available members in workspace '{workspace}':")
        for m in all_members[:15]:
            print(f"  • Name: {Fore.WHITE}{m['name']}{Style.RESET_ALL} | Handle/Nickname: {Fore.CYAN}{m['nickname']}{Style.RESET_ALL}")
    sys.exit(1)

def workspace_member_uuid(account_id, workspace, headers):
    """Return the Bitbucket UUID if the Atlassian account has joined the workspace, otherwise None."""
    res = requests.get(f"https://api.bitbucket.org/2.0/users/{account_id}", headers=headers, timeout=30)
    if res.status_code == 404:
        return None
    if res.status_code != 200:
        raise DirectoryError(f"Bitbucket user lookup failed: HTTP {res.status_code}")
    uuid = res.json().get("uuid")
    res = requests.get(f"https://api.bitbucket.org/2.0/workspaces/{workspace}/members/{uuid}",
                       headers=headers, timeout=30)
    if res.status_code == 404:
        return None
    if res.status_code != 200:
        raise DirectoryError(f"Bitbucket workspace membership check failed: HTTP {res.status_code}")
    return uuid


def resolve_onboarding_user(email, workspace, headers, wait_seconds=0, poll_seconds=60):
    """Exact lookup by email; optionally wait for a pending invitation to be accepted."""
    jira = configured(JIRA_KEYS)
    if not all(jira):
        raise DirectoryError(f"Set {', '.join(JIRA_KEYS)} in the project .env file to look up users by email.")
    account_id = JiraSite(*jira).resolve_user(email)
    deadline = time.monotonic() + wait_seconds
    while True:
        uuid = workspace_member_uuid(account_id, workspace, headers)
        if uuid:
            print(f"  {Fore.GREEN}✔ {email} is a member of workspace '{workspace}' ({uuid})")
            return uuid
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DirectoryError(
                f"{email} has not joined Bitbucket workspace '{workspace}'"
                + (f" after waiting {wait_seconds // 60} minutes" if wait_seconds else "")
                + ". Invite them, wait for them to accept, then run Bitbucket Mirror Repo Permissions."
            )
        report(5, f"Waiting for {email} to accept the Bitbucket invitation ({math.ceil(remaining / 60)} min left)")
        print(f"{email} has not joined workspace '{workspace}' yet. Checking again in {poll_seconds}s...", flush=True)
        time.sleep(min(poll_seconds, remaining))


RATE_LIMIT_POLL_SECONDS = 60
RATE_LIMIT_MAX_RETRIES = 70  # Bitbucket's limit is a one-hour rolling window.


def send_with_rate_limit_retry(send, url, **kwargs):
    for _ in range(RATE_LIMIT_MAX_RETRIES):
        res = send(url, timeout=30, **kwargs)
        if res.status_code != 429:
            return res
        retry_after = str(res.headers.get("Retry-After", ""))
        delay = int(retry_after) if retry_after.isdigit() else RATE_LIMIT_POLL_SECONDS
        print(f"Bitbucket hourly request limit reached. Retrying in {delay}s...", flush=True)
        time.sleep(delay)
    return send(url, timeout=30, **kwargs)


def get_workspace_repositories(workspace, headers):
    repositories = []
    url = f"https://api.bitbucket.org/2.0/repositories/{workspace}"

    while url:
        res = send_with_rate_limit_retry(requests.get, url, headers=headers)
        if res.status_code == 200:
            data = res.json()
            repositories.extend(data.get("values", []))
            print(f"  Loaded {len(repositories)} repositories so far...")
            url = data.get("next")
        else:
            print(f"{Fore.RED}Error fetching repositories for workspace '{workspace}': {res.status_code}")
            sys.exit(1)

    return repositories

EXCLUDED_REPO_PREFIXES = ("roadstar", "pliops", "chiron", "spider", "boxster")

def is_excluded_repo(repo_name, repo_slug):
    return any(
        value.lower().startswith(EXCLUDED_REPO_PREFIXES)
        for value in (repo_name or "", repo_slug or "")
    )

class RepoPermissionCheckError(Exception):
    pass

def get_explicit_permission(workspace, repo_slug, source_uuid, headers):
    # Keep curly braces intact in UUID as required by Bitbucket REST API
    url = f"https://api.bitbucket.org/2.0/repositories/{workspace}/{repo_slug}/permissions-config/users/{source_uuid}"
    res = send_with_rate_limit_retry(requests.get, url, headers=headers)
    
    if res.status_code == 200:
        perm = res.json().get("permission")
        # Only treat actual permission levels ('read', 'write', 'admin') as valid access
        if perm and str(perm).lower() in ["read", "write", "admin"]:
            return str(perm).lower()
    elif res.status_code == 401:
        print(f"{Fore.RED}Error checking permission on '{repo_slug}': HTTP 401 - {res.text}")
        sys.exit(1)
    elif res.status_code != 404:
        # Per-repo failures (e.g. 403 "Repository currently not available") should not abort the whole scan
        raise RepoPermissionCheckError(f"HTTP {res.status_code} - {res.text}")
    return None

def grant_explicit_permission(workspace, repo_slug, target_uuid, permission, headers):
    url = f"https://api.bitbucket.org/2.0/repositories/{workspace}/{repo_slug}/permissions-config/users/{target_uuid}"
    payload = {"permission": permission}
    res = send_with_rate_limit_retry(requests.put, url, json=payload, headers=headers)

    if res.status_code in [200, 201]:
        print(f"  {Fore.GREEN}✔ Granted '{permission}' permission on '{repo_slug}'")
        return True
    else:
        print(f"  {Fore.RED}✖ Failed on '{repo_slug}': {res.status_code} - {res.text}")
        return False

def main():
    report(0, "Reading inputs")
    visual_start_script()
    token = get_bitbucket_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    workspace, source_user, target_user = get_interactive_inputs()

    report(5, "Resolving users")
    print(f"\n{Fore.CYAN}Resolving user UUIDs...")
    if os.getenv("ASTERA_ONBOARDING") == "1":
        wait_minutes = int(os.getenv("BITBUCKET_INVITE_WAIT_MINUTES", "180"))
        poll_seconds = int(os.getenv("BITBUCKET_INVITE_POLL_SECONDS", "60"))
        try:
            source_uuid = resolve_onboarding_user(source_user, workspace, headers)
            print(f"Make sure {target_user} has been invited to Bitbucket workspace '{workspace}'.", flush=True)
            target_uuid = resolve_onboarding_user(target_user, workspace, headers, wait_minutes * 60, poll_seconds)
        except DirectoryError as exc:
            print(f"{Fore.RED}Error: {exc}")
            sys.exit(1)
    else:
        source_uuid = get_user_uuid(source_user, workspace, headers)
        target_uuid = get_user_uuid(target_user, workspace, headers)

    report(15, "Fetching repositories")
    print(f"\n{Fore.CYAN}Fetching all repositories in workspace '{workspace}'...")
    repos = get_workspace_repositories(workspace, headers)

    if not repos:
        print(f"{Fore.YELLOW}No repositories found in workspace '{workspace}'.")
        report(99, "Scan finished", "No repositories found. No changes were made.")
        return

    print(f"{Fore.CYAN}Found {len(repos)} total repositories. Scanning for EXPLICIT direct permissions...\n")

    pending_mirrors = []
    failed_scans = []
    excluded_count = 0
    report(20, "Scanning explicit repository permissions")

    for idx, repo in enumerate(repos, 1):
        repo_name = repo.get("name", repo["slug"])
        repo_slug = repo["slug"]

        if is_excluded_repo(repo_name, repo_slug):
            print(f"[{idx}/{len(repos)}] {Fore.LIGHTBLACK_EX}• Skipped (Excluded by name prefix){Style.RESET_ALL}: {repo_name}")
            excluded_count += 1
            report(20 + int(40 * idx / len(repos)), f"Scanned {idx} of {len(repos)} repositories")
            continue

        try:
            permission = get_explicit_permission(workspace, repo_slug, source_uuid, headers)
        except RepoPermissionCheckError as e:
            print(f"[{idx}/{len(repos)}] {Fore.YELLOW}⚠ Could not check permission, skipping:{Style.RESET_ALL} {repo_name} ({e})")
            failed_scans.append({"slug": repo_slug, "name": repo_name, "error": str(e)})
            report(20 + int(40 * idx / len(repos)), f"Scanned {idx} of {len(repos)} repositories")
            continue

        if permission:
            print(f"[{idx}/{len(repos)}] {Fore.GREEN}✔ Explicit Access Found:{Style.RESET_ALL} {repo_name} ({permission.upper()})")
            pending_mirrors.append({"slug": repo_slug, "name": repo_name, "permission": permission})
        else:
            print(f"[{idx}/{len(repos)}] {Fore.LIGHTBLACK_EX}• Skipped (No direct permission / Inherited via Group){Style.RESET_ALL}: {repo_name}")
        report(20 + int(40 * idx / len(repos)), f"Scanned {idx} of {len(repos)} repositories")

    # ==========================================
    # POST-SCAN SUMMARY & DRY-RUN PREVIEW
    # ==========================================
    print("\n" + Fore.CYAN + "=" * 70)
    print(Fore.YELLOW + Style.BRIGHT + "               SCAN COMPLETE & REPOSITORY MIRROR SUMMARY")
    print(Fore.CYAN + "=" * 70)
    print(f" Total Repositories Scanned : {Fore.WHITE}{len(repos)}{Style.RESET_ALL}")
    print(f" Excluded by Name Prefix    : {Fore.LIGHTBLACK_EX}{excluded_count}{Style.RESET_ALL}")
    print(f" Explicit Permissions Found : {Fore.GREEN}{len(pending_mirrors)}{Style.RESET_ALL}")
    if failed_scans:
        print(f" Repositories Not Checked   : {Fore.YELLOW}{len(failed_scans)}{Style.RESET_ALL}")
        for item in failed_scans:
            print(f"   • {item['name']} ({item['slug']}): {item['error']}")
            change("Check repository permission", item["name"], "failed", item["error"])
    print(Fore.CYAN + "-" * 70)

    if not pending_mirrors:
        unchecked = f" Could not check {len(failed_scans)}." if failed_scans else ""
        print(f"{Fore.YELLOW}No explicit individual permissions found for source user in workspace '{workspace}'. Nothing to mirror.{unchecked}\n")
        report(99, "Scan finished",
               f"Scanned {len(repos)} repositories. No explicit permissions to mirror.{unchecked}")
        return

    print(f"\nThe following {len(pending_mirrors)} repository/repositories will be granted to target user '{target_user}':\n")
    for idx, item in enumerate(pending_mirrors, 1):
        print(f"  {idx:2d}. {Fore.GREEN}{item['name']:<40}{Style.RESET_ALL} ({item['slug']}) -> Permission: {Fore.MAGENTA}{item['permission'].upper()}{Style.RESET_ALL}")

    print("\n" + Fore.CYAN + "=" * 70 + "\n")

    # Interactive Confirmation Prompt
    confirm = input(f"{Fore.CYAN}{Style.BRIGHT}Do you want to apply these permission changes to target user '{target_user}'? (y/N): {Style.RESET_ALL}").strip().lower()

    if confirm != 'y':
        for item in pending_mirrors:
            change("Grant repository permission", item["name"], "preview",
                   f"Would grant {item['permission']} to {target_user}")
        print(f"\n{Fore.YELLOW}Operation canceled. No permission changes were made.")
        report(99, "Preview finished",
               f"Scanned {len(repos)} repositories; found {len(pending_mirrors)} explicit permissions. "
               "Preview only: no changes were made.")
        return

    # Execution Phase
    print(f"\n{Fore.CYAN}Applying permission changes...\n")
    successful_mirrors = []

    for index, item in enumerate(pending_mirrors, 1):
        print(f"Updating '{item['name']}'...")
        success = grant_explicit_permission(workspace, item['slug'], target_uuid, item['permission'], headers)
        if success:
            successful_mirrors.append(item)
            change("Grant repository permission", item["name"], "applied",
                   f"Granted {item['permission']} to {target_user}")
        else:
            change("Grant repository permission", item["name"], "failed",
                   f"Could not grant {item['permission']} to {target_user}")
        report(60 + int(39 * index / len(pending_mirrors)),
               f"Processed {index} of {len(pending_mirrors)} permission updates")

    print("\n" + Fore.CYAN + "=" * 70)
    print(Fore.GREEN + Style.BRIGHT + "                     EXECUTION SUMMARY")
    print(Fore.CYAN + "=" * 70)
    print(f"{Fore.GREEN}Successfully updated {len(successful_mirrors)} of {len(pending_mirrors)} repositories.{Style.RESET_ALL}\n")
    failed = len(pending_mirrors) - len(successful_mirrors)
    report(99, "Permission processing finished",
           f"Updated {len(successful_mirrors)} of {len(pending_mirrors)} repositories; failed {failed}.")
    if failed:
        sys.exit(1)

if __name__ == "__main__":
    main()