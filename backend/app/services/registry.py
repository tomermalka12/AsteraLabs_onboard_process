"""Catalog of runnable scripts shown in the UI.

Inputs with target "env" are passed as environment variables (so the script
skips its own prompt); inputs with target "stdin" are fed to the script's
prompts in the order listed.
"""

SCRIPTS = [
    {
        "id": "bitbucket_mirror_groups",
        "name": "Bitbucket Mirror Repo Permissions",
        "category": "Bitbucket",
        "purpose": "Mirror a user's explicit individual repository permissions in Bitbucket to another user.",
        "file": "bitbucket_mirror_groups.py",
        "runner": "python",
        "modifies": True,
        "inputs": [
            {"key": "source_user", "label": "Source user (username, email or UUID)", "target": "stdin"},
            {"key": "target_user", "label": "Target user (username, email or UUID)", "target": "stdin"},
            {"key": "confirm", "label": "Apply changes after preview?", "target": "stdin",
             "type": "select", "options": ["n", "y"], "default": "n"},
        ],
    },
    {
        "id": "bitbucket_copy_group_users",
        "name": "Bitbucket Copy Group Users",
        "category": "Bitbucket",
        "purpose": "Copy all users from one Bitbucket group to another, with display names.",
        "file": "bitbucket_copy_user_from_group_to_group_script.py",
        "runner": "python",
        "modifies": True,
        "inputs": [
            {"key": "BITBUCKET_WORKSPACE", "label": "Workspace slug", "target": "env"},
            {"key": "source_group", "label": "Source group name", "target": "stdin"},
            {"key": "target_group", "label": "Target group name", "target": "stdin"},
        ],
    },
    {
        "id": "atlassian_copy_group_users",
        "name": "Bitbucket to Jira Group Copy",
        "category": "Atlassian",
        "purpose": "Copy users from a Bitbucket group into a Jira group, with display names.",
        "file": "atlassian_copy_user_from_group_to_group_script.py",
        "runner": "python",
        "modifies": True,
        "inputs": [
            {"key": "BITBUCKET_WORKSPACE", "label": "Bitbucket workspace slug", "target": "env"},
            {"key": "JIRA_DOMAIN", "label": "Jira domain (company.atlassian.net)", "target": "env"},
            {"key": "source_group", "label": "Source Bitbucket group", "target": "stdin"},
            {"key": "target_group", "label": "Target Jira group", "target": "stdin"},
        ],
    },
    {
        "id": "atlassian_mirror_user_groups",
        "name": "Atlassian Mirror User Groups",
        "category": "Atlassian",
        "purpose": "Copy Atlassian Administration group memberships between existing users.",
        "file": "atlassian_mirror_user_groups.py",
        "runner": "python",
        "modifies": True,
        "inputs": [
            {"key": "source_user", "label": "Source Atlassian email or account ID", "target": "stdin"},
            {"key": "target_user", "label": "Target Atlassian email or account ID", "target": "stdin"},
            {"key": "confirm", "label": "Add missing groups after preview?", "target": "stdin",
             "type": "select", "options": ["n", "y"], "default": "n"},
        ],
    },
    {
        "id": "atlassian_grant_app_access",
        "name": "Atlassian Grant Jira & Confluence Access",
        "category": "Atlassian",
        "purpose": "Give an existing Atlassian user Jira and Confluence access through the app access groups.",
        "file": "atlassian_grant_app_access.py",
        "runner": "python",
        "modifies": True,
        "inputs": [
            {"key": "target_user", "label": "Target Atlassian email or account ID", "target": "stdin"},
            {"key": "confirm", "label": "Grant missing access after preview?", "target": "stdin",
             "type": "select", "options": ["n", "y"], "default": "n"},
        ],
    },
    {
        "id": "azure_mirror_groups",
        "name": "Azure Mirror User Groups",
        "category": "Azure",
        "purpose": "Copy group memberships from a source Azure user to a target user.",
        "file": "azure_mirror_groups.py",
        "runner": "python",
        "modifies": True,
        "inputs": [
            {"key": "source_user", "label": "Source user (email or Object ID)", "target": "stdin"},
            {"key": "target_user", "label": "Target user (email or Object ID)", "target": "stdin"},
        ],
    },
    {
        "id": "azure_add_users_py",
        "name": "Azure Add Users to Distribution Group (Python)",
        "category": "Azure",
        "purpose": "Add users from a CSV file to an Azure distribution group using Microsoft Graph.",
        "file": "azure_adding_users_to_groups.py",
        "runner": "python",
        "modifies": True,
        "inputs": [
            {"key": "group_email", "label": "Distribution group email", "target": "stdin"},
        ],
    },
    {
        "id": "azure_add_users_ps1",
        "name": "Azure Add Users to Distribution Group (PowerShell)",
        "category": "Azure",
        "purpose": "PowerShell version of adding users from a CSV file to an Azure distribution group.",
        "file": "azure_adding_users_to_groups.ps1",
        "runner": "pwsh",
        "modifies": True,
        "inputs": [
            {"key": "group_email", "label": "Distribution group email", "target": "stdin"},
        ],
    },
    {
        "id": "azure_convert_dynamic",
        "name": "Azure Convert Group to Dynamic",
        "category": "Azure",
        "purpose": "Convert an assigned Entra ID group to a dynamic membership group (excludes contractor accounts).",
        "file": "azure_convert_dist_group_to_dynamic_group.ps1",
        "runner": "pwsh",
        "modifies": True,
        "inputs": [],
    },
    {
        "id": "vnc_slowness_debug",
        "name": "VNC Slowness Debug",
        "category": "Diagnostics",
        "purpose": "Connect to a slow or stuck VNC VM over SSH, diagnose it and apply safe, no-sudo fixes.",
        "file": "vnc_slowness_debug_script.sh",
        "runner": "bash",
        "modifies": True,
        "warning": "Fixes lower the priority of your busy background processes and turn off desktop effects. "
                   "Nothing is killed, closed or deleted.",
        "inputs": [
            {"key": "VNC_HOST", "label": "VNC VM IPv4 address or DNS name", "target": "env"},
            {"key": "VNC_USER", "label": "SSH username", "target": "env"},
            {"key": "VNC_PASSWORD", "label": "SSH password", "target": "env", "type": "password"},
            {"key": "APPLY_FIXES", "label": "Apply safe fixes?", "target": "env",
             "type": "select", "options": ["y", "n"], "default": "y"},
        ],
    },
]


ONBOARDING_PREPARATION = {
    "id": "azure_prepare_user",
    "name": "Prepare target Entra account",
    "file": "azure_prepare_user.py",
    "runner": "python",
    "inputs": [{"key": "target_user", "target": "stdin"}],
}


def get_script(script_id):
    return next((s for s in SCRIPTS if s["id"] == script_id), None)
