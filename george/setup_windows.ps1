# setup_windows.ps1 — Schedule George on Windows via Task Scheduler
#
# Run from PowerShell (as Administrator):
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
#   .\setup_windows.ps1

$GeorgeDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $Python) {
    Write-Error "Python not found in PATH."
    exit 1
}

$TaskName = "George-Academic-Assistant"
$Action   = New-ScheduledTaskAction `
    -Execute $Python `
    -Argument "main.py" `
    -WorkingDirectory $GeorgeDir

$Trigger  = New-ScheduledTaskTrigger -Daily -At "08:00"
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable

# Remove existing task if present
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action   $Action `
    -Trigger  $Trigger `
    -Settings $Settings `
    -Description "George Personal Academic Assistant — daily 8 AM briefing" `
    -RunLevel Highest

Write-Host ""
Write-Host "Task '$TaskName' scheduled to run at 8:00 AM daily."
Write-Host "To remove: Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
