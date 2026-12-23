###### Start Safe Header ######
# Developed by: Tomer Malka Pinto
# Purpose: Automate Azure adding users to distribution groups using Python
# date: 10/08/2026
# version: 1.0.0
###### End Safe Header ########

import csv
import os
import sys
from azure.identity import DefaultAzureCredential
import requests
from colorama import Fore, Style, init

if __package__:
    from .progress import change, report
else:
    from progress import change, report

# Initialize colorama for cross-platform colored terminal output
init(autoreset=True)

# ==================== CONFIGURATION ====================
# Define your CSV file path here
CSV_FILE_PATH = "C:\\Users\\TomerMalkaPinto\\OneDrive - Astera Labs, Inc\\Documents\\Docs\\CSV\\ILDC All Employees List.csv" # Absolute or relative path
# =======================================================


def print_header(text):
    print(f"\n{Style.BRIGHT}{Fore.CYAN}{'='*60}")
    print(f"{Style.BRIGHT}{Fore.CYAN}{text.center(60)}")
    print(f"{Style.BRIGHT}{Fore.CYAN}{'='*60}\n")


def print_success(msg):
    print(f"[{Fore.GREEN}✓ SUCCESS{Style.RESET_ALL}] {msg}")


def print_info(msg):
    print(f"[{Fore.BLUE}i INFO{Style.RESET_ALL}] {msg}")


def print_warning(msg):
    print(f"[{Fore.YELLOW}! WARN{Style.RESET_ALL}] {msg}")


def print_error(msg):
    print(f"[{Fore.RED}✗ ERROR{Style.RESET_ALL}] {msg}")


def get_graph_token():
    """Get an access token specifically for Microsoft Graph API using DefaultAzureCredential."""
    print_info("Authenticating via DefaultAzureCredential...")
    try:
        credential = DefaultAzureCredential()
        token = credential.get_token("https://graph.microsoft.com/.default")
        print_success("Authentication successful! Acquired valid access token.")
        return token.token
    except Exception as e:
        print_error(f"Failed to acquire access token (Ensure 'az login' was executed): {e}")
        sys.exit(1)


def get_group_id_interactively(headers):
    """Prompt user for the distribution group email and resolve its Object ID via Microsoft Graph API."""
    while True:
        group_email = input(
            f"{Fore.YELLOW}Enter the distribution group email address: {Style.RESET_ALL}"
        ).strip()

        if not group_email:
            print_warning("Email address cannot be empty. Please try again.")
            continue

        print_info(f"Resolving Group Object ID for: {Fore.WHITE}{group_email}...")
        url = f"https://graph.microsoft.com/v1.0/groups?$filter=mail eq '{group_email}'"

        try:
            res = requests.get(url, headers=headers)
            if res.status_code == 200:
                data = res.json().get("value", [])
                if data:
                    group_id = data[0]["id"]
                    group_display_name = data[0].get("displayName", "N/A")
                    print_success(
                        f"Group found! Name: '{group_display_name}' | Object ID: {group_id}"
                    )
                    return group_id, group_email
                else:
                    print_error(
                        f"No group found with email address '{group_email}'. Please try again."
                    )
            else:
                print_error(f"Error retrieving group details: {res.status_code} - {res.text}")
        except Exception as e:
            print_error(f"Network error while communicating with Microsoft Graph API: {e}")


def process_bulk_addition():
    report(0, "Starting")
    print_header("Bulk Add Users to Distribution Group")

    # 1. Validate CSV file existence
    if not os.path.exists(CSV_FILE_PATH):
        print_error(f"CSV file not found at configured path: '{CSV_FILE_PATH}'")
        sys.exit(1)

    # 2. Acquire Token via DefaultAzureCredential
    report(5, "Authenticating with Azure")
    token = get_graph_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    # 3. Get Distribution Group Email interactively
    report(15, "Resolving distribution group")
    group_id, group_email = get_group_id_interactively(headers)

    # 4. Load CSV content
    report(25, "Reading CSV file")
    print_info(f"Reading CSV file from: {CSV_FILE_PATH}...")
    try:
        with open(CSV_FILE_PATH, mode="r", encoding="utf-8-sig") as f:
            reader = list(csv.DictReader(f))
            total_users = len(reader)
            print_success(f"CSV file loaded successfully. Found {total_users} rows to process.")
    except Exception as e:
        print_error(f"Failed to read CSV file: {e}")
        sys.exit(1)

    if total_users == 0:
        print_warning("The CSV file is empty. No users to add.")
        report(99, "Nothing to add", "The CSV file is empty. No changes were made.")
        return

    added_count = 0
    skipped_count = 0
    failed_count = 0

    print_header("Starting Bulk Addition Process")

    for idx, row in enumerate(reader, start=1):
        user_email = (
            row.get("UserPrincipalName")
            or row.get("PrimarySmtpAddress")
            or row.get("mail")
        )
        progress = f"[{idx}/{total_users}]"
        report(30 + int(69 * idx / total_users), f"Processed {idx} of {total_users} users")

        if not user_email:
            print_warning(f"{progress} Row {idx}: No valid email header found in CSV. Skipping...")
            skipped_count += 1
            change("Add to group", f"CSV row {idx}", "skipped", "No email column found")
            continue

        user_email = user_email.strip()

        # Resolve user Object ID in Entra ID
        user_url = f"https://graph.microsoft.com/v1.0/users/{user_email}"
        user_res = requests.get(user_url, headers=headers)

        if user_res.status_code != 200:
            print_error(f"{progress} User '{user_email}' does not exist in Entra ID.")
            failed_count += 1
            change("Add to group", user_email, "failed", "User does not exist in Entra ID")
            continue

        user_id = user_res.json().get("id")

        # Add user to distribution group
        add_member_url = f"https://graph.microsoft.com/v1.0/groups/{group_id}/members/$ref"
        payload = {
            "@odata.id": f"https://graph.microsoft.com/v1.0/directoryObjects/{user_id}"
        }

        add_res = requests.post(add_member_url, headers=headers, json=payload)

        if add_res.status_code in [200, 204]:
            print_success(f"{progress} Successfully added {user_email} to group!")
            added_count += 1
            change("Add to group", user_email, "applied", f"Added to {group_email}")
        elif add_res.status_code == 400 and "already exist" in add_res.text.lower():
            print_warning(f"{progress} {user_email} is already a member of this group.")
            skipped_count += 1
            change("Add to group", user_email, "skipped", f"Already a member of {group_email}")
        else:
            print_error(f"{progress} Failed to add {user_email}: {add_res.status_code} - {add_res.text}")
            failed_count += 1
            change("Add to group", user_email, "failed", f"HTTP {add_res.status_code} adding to {group_email}")

    # 5. Process Summary
    print_header("Execution Summary")
    print(f"  • Target Group: {Fore.WHITE}{group_email}{Style.RESET_ALL}")
    print(f"  • CSV Path: {Fore.WHITE}{CSV_FILE_PATH}{Style.RESET_ALL}")
    print(f"  • {Fore.GREEN}Successfully Added:{Style.RESET_ALL} {added_count}")
    print(f"  • {Fore.YELLOW}Skipped / Already Exists:{Style.RESET_ALL} {skipped_count}")
    print(f"  • {Fore.RED}Failed:{Style.RESET_ALL} {failed_count}")
    print(f"  • {Fore.CYAN}Total Processed:{Style.RESET_ALL} {total_users}\n")
    report(99, "Group processing finished",
           f"Added {added_count} users; skipped {skipped_count}; failed {failed_count}.")
    if failed_count:
        sys.exit(1)


if __name__ == "__main__":
    process_bulk_addition()