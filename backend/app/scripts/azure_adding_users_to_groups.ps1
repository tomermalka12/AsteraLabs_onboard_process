###### Start Safe Header ######
# Developed by: Tomer Malka Pinto
# Purpose: Automate Azure adding users to distribution groups using PowerShell
# date: 10/08/2026
# version: 1.0.0
###### End Safe Header ########

# Requires ExchangeOnlineManagement Module
# To install once, run in PowerShell: Install-Module -Name ExchangeOnlineManagement -Scope CurrentUser

# Clear console for a clean output
# Requires ExchangeOnlineManagement Module

Clear-Host

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "       Bulk Add Users to Distribution Group (PowerShell)    " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

# ==================== CONFIGURATION ====================
# Configure your CSV file path here (Supports Windows & WSL paths)
$CsvFilePath = "/mnt/c/Users/TomerMalkaPinto/OneDrive - Astera Labs, Inc/Documents/Docs/CSV/ILDC All Interns List.csv"
# =======================================================

# 1. Validate CSV File Existence
if (-not (Test-Path -Path $CsvFilePath)) {
    Write-Host "[✗ ERROR] CSV file not found at path: '$CsvFilePath'" -ForegroundColor Red
    exit
}

# 2. Verify Exchange Online Connection
try {
    $null = Get-OrganizationConfig -ErrorAction Stop
    Write-Host "[✓ SUCCESS] Active connection to Exchange Online confirmed!" -ForegroundColor Green
}
catch {
    Write-Host "[i INFO] Connecting to Exchange Online via Device Code..." -ForegroundColor Blue
    Connect-ExchangeOnline -Device
}

# 3. Prompt User for Group Email Interactively
$GroupEmail = ""
while ([string]::IsNullOrWhiteSpace($GroupEmail)) {
    $GroupEmail = Read-Host "Enter the distribution group email address"
    if ([string]::IsNullOrWhiteSpace($GroupEmail)) {
        Write-Host "[! WARN] Email address cannot be empty. Please try again." -ForegroundColor Yellow
    }
}

# Verify if Group Exists
try {
    $Group = Get-DistributionGroup -Identity $GroupEmail -ErrorAction Stop
    Write-Host "[✓ SUCCESS] Found Group: '$($Group.DisplayName)' ($GroupEmail)" -ForegroundColor Green
}
catch {
    Write-Host "[✗ ERROR] Distribution group '$GroupEmail' was not found in Exchange Online." -ForegroundColor Red
    exit
}

# 4. Import CSV Content (Handles CSV without Headers)
Write-Host "[i INFO] Reading CSV file..." -ForegroundColor Blue
$Users = Import-Csv -Path $CsvFilePath -Header "UserEmail"
$TotalUsers = $Users.Count

if ($TotalUsers -eq 0) {
    Write-Host "[! WARN] CSV file is empty. No users to add." -ForegroundColor Yellow
    exit
}

Write-Host "[✓ SUCCESS] Loaded $TotalUsers rows from CSV." -ForegroundColor Green
Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "                Starting Bulk Addition Process              " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

# Counter Variables
$AddedCount = 0
$SkippedCount = 0
$FailedCount = 0
$Index = 1

# 5. Process Users
foreach ($User in $Users) {
    $Email = $User.UserEmail.Trim()
    $Progress = "[$Index/$TotalUsers]"

    if ([string]::IsNullOrWhiteSpace($Email) -or $Email -notlike "*@*") {
        Write-Host "$Progress [! WARN] Row ${Index}: Invalid email format ('$Email'). Skipping..." -ForegroundColor Yellow
        $SkippedCount++
        $Index++
        continue
    }

    try {
        # Add member to Distribution Group
        Add-DistributionGroupMember -Identity $GroupEmail -Member $Email -ErrorAction Stop
        Write-Host "$Progress [✓ SUCCESS] Added $Email to $GroupEmail" -ForegroundColor Green
        $AddedCount++
    }
    catch {
        $ErrMsg = $_.Exception.Message
        # Check if error is due to user already being a member
        if ($ErrMsg -like "*already exists*") {
            Write-Host "$Progress [! WARN] $Email is already a member of the group." -ForegroundColor Yellow
            $SkippedCount++
        }
        else {
            Write-Host "$Progress [✗ ERROR] Failed to add ${Email}: ${ErrMsg}" -ForegroundColor Red
            $FailedCount++
        }
    }

    $Index++
}

# 6. Summary Report
Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "                      Execution Summary                     " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  • Target Group: $GroupEmail" -ForegroundColor White
Write-Host "  • CSV File Path: $CsvFilePath" -ForegroundColor White
Write-Host "  • Successfully Added: $AddedCount" -ForegroundColor Green
Write-Host "  • Skipped / Already Member: $SkippedCount" -ForegroundColor Yellow
Write-Host "  • Failed: $FailedCount" -ForegroundColor Red
Write-Host "  • Total Processed: $TotalUsers" -ForegroundColor Cyan
Write-Host ""