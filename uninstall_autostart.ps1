# Student Desk: stop starting the portal automatically at boot. Run in PowerShell opened as administrator. The data is kept.
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host "Please run this in PowerShell opened as administrator." -ForegroundColor Red; exit 1 }
Get-ScheduledTask -TaskName "Study Desk portal" -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName "Study Desk portal" -Confirm:$false -ErrorAction SilentlyContinue
Write-Host "The portal no longer starts at boot. Its data is still in $(Join-Path $env:ProgramData 'StudyDesk')."
