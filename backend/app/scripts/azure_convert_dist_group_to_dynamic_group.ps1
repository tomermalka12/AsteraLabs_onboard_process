# ==============================================================================
# Script: Convert-GroupToDynamic.ps1
# Description: Installs Graph modules, connects to Entra ID, and converts an
#              assigned group to a dynamic membership group excluding .c@ users.
# ==============================================================================

# 1. Define Target Group and Dynamic Rule
# EDIT THIS: Replace with your actual group display name
$groupDisplayName = "ILDC All Employees"

# Rule: Include @asteralabs.com users, exclude those ending in .c@asteralabs.com
$membershipRule = '(user.userPrincipalName -match "@asteralabs\.com$") -and -not (user.userPrincipalName -match "\.c@asteralabs\.com$")'

# 2. Locate Group and Convert
Write-Host "Searching for group '$groupDisplayName'..." -ForegroundColor Cyan
$group = Get-MgGroup -Filter "displayName eq '$groupDisplayName'"

If ($group) {
    Write-Host "Found Group: $($group.DisplayName) (ID: $($group.Id))" -ForegroundColor Green
    Write-Host "Converting group to Dynamic Membership..." -ForegroundColor Yellow

    Update-MgGroup -GroupId $group.Id `
      -GroupTypes @("DynamicMembership") `
      -MembershipRule $membershipRule `
      -MembershipRuleProcessingState "On"

    Write-Host "Successfully converted group to Dynamic!" -ForegroundColor Green
    Write-Host "Note: Dynamic membership processing can take 5 to 15 minutes to evaluate existing users." -ForegroundColor Gray
} Else {
    Write-Host "Error: Group '$groupDisplayName' was not found in Entra ID." -ForegroundColor Red
}