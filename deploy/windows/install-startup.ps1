$ErrorActionPreference = 'Stop'

$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$arguments = '-d Ubuntu-26.04 -u tomermalka12 --exec /bin/bash -lc "systemctl --user import-environment PATH WSL_INTEROP WSL_DISTRO_NAME && systemctl --user restart astera-onboard.service && exec /usr/bin/sleep infinity"'
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\wsl.exe" -Argument $arguments
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -StartWhenAvailable

Register-ScheduledTask -TaskName 'AsteraOnboardApp' -Action $action `
    -Trigger $trigger -Principal $principal -Settings $settings `
    -Description 'Keep the local Astera onboarding app available through WSL.' | Out-Null
Start-ScheduledTask -TaskName 'AsteraOnboardApp'
Write-Output 'Installed and started AsteraOnboardApp. Open http://localhost:8000.'
