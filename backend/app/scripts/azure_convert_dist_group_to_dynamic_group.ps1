# ==============================================================================
# Script: Convert-GroupToDynamic.ps1
# Description: Installs Graph modules, connects to Entra ID, and converts an
#              assigned group to a dynamic membership group excluding .c@ users.
# ==============================================================================

# 1. Define Target Group and Dynamic Rule
function Send-AsteraProgress {
    param([int]$Percent, [string]$Phase, [string]$Summary = $null)
    if ($env:ASTERA_PROGRESS -eq "1") {
        Write-Output ("ASTERA_PROGRESS:" + (@{ progress = $Percent; phase = $Phase; summary = $Summary } | ConvertTo-Json -Compress))
    }
}

function Send-AsteraChange {
    param([string]$Action, [string]$Target, [string]$Status, [string]$Detail = $null)
    if ($env:ASTERA_PROGRESS -eq "1") {
        Write-Output ("ASTERA_CHANGE:" + (@{ action = $Action; target = $Target; status = $Status; detail = $Detail } | ConvertTo-Json -Compress))
    }
}

Send-AsteraProgress 0 "Starting"

# EDIT THIS: Replace with your actual group display name
$groupDisplayName = "ILDC All Employees"

# Rule: Include @asteralabs.com users, exclude those ending in .c@asteralabs.com
$membershipRule = '(user.userPrincipalName -match "@asteralabs\.com$") -and -not (user.userPrincipalName -match "\.c@asteralabs\.com$")'

# 2. Locate Group and Convert
Send-AsteraProgress 20 "Searching for group"
Write-Host "Searching for group '$groupDisplayName'..." -ForegroundColor Cyan
$group = Get-MgGroup -Filter "displayName eq '$groupDisplayName'"

If ($group) {
    Write-Host "Found Group: $($group.DisplayName) (ID: $($group.Id))" -ForegroundColor Green
    Write-Host "Converting group to Dynamic Membership..." -ForegroundColor Yellow
    Send-AsteraProgress 50 "Converting group to dynamic membership"

    try {
        Update-MgGroup -GroupId $group.Id `
          -GroupTypes @("DynamicMembership") `
          -MembershipRule $membershipRule `
          -MembershipRuleProcessingState "On" `
          -ErrorAction Stop
    }
    catch {
        Write-Host "Error: Failed to convert group: $($_.Exception.Message)" -ForegroundColor Red
        Send-AsteraChange "Convert to dynamic group" $groupDisplayName "failed" $_.Exception.Message
        exit 1
    }

    Write-Host "Successfully converted group to Dynamic!" -ForegroundColor Green
    Write-Host "Note: Dynamic membership processing can take 5 to 15 minutes to evaluate existing users." -ForegroundColor Gray
    Send-AsteraChange "Convert to dynamic group" $groupDisplayName "applied" "Membership rule: $membershipRule"
    Send-AsteraProgress 99 "Conversion finished" "Converted '$groupDisplayName' to a dynamic membership group."
} Else {
    Write-Host "Error: Group '$groupDisplayName' was not found in Entra ID." -ForegroundColor Red
    Send-AsteraChange "Convert to dynamic group" $groupDisplayName "failed" "Group not found in Entra ID"
    exit 1
}