# Student Desk: roll the program back to a version saved before an upgrade (portal admins only).
# Run in PowerShell opened as administrator:   .\rollback_portal.ps1            (lists the saved versions)
#                                                .\rollback_portal.ps1 -Version 10.0-20261213-171500
param([string]$Version = "")
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host "Please run this in PowerShell opened as administrator." -ForegroundColor Red; exit 1 }
$App = Split-Path -Parent $MyInvocation.MyCommand.Path; Set-Location $App
$Py = Join-Path $App ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { Write-Host "The portal isn't installed here." -ForegroundColor Red; exit 1 }
& $Py manage.py versions
if (-not $Version) { $Version = Read-Host "Type the name of the version to go back to" }
$User = Read-Host "Portal admin username"; $Sec = Read-Host "Portal admin password" -AsSecureString
$Pw = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($Sec))
$Pw | & $Py manage.py verify-admin --user $User --password-stdin
if ($LASTEXITCODE -ne 0) { exit 1 }
# Stop the portal however it was started (background task or start_portal.bat), so the old program isn't left running (SD-001)
$Task = Get-ScheduledTask -TaskName "Study Desk portal" -ErrorAction SilentlyContinue
if ($Task) { Stop-ScheduledTask -TaskName "Study Desk portal" }
& $Py manage.py stop-server --yes
$Running = $true
for ($i = 0; $i -lt 15; $i++) { & $Py manage.py server-status | Out-Null; if ($LASTEXITCODE -ne 0) { $Running = $false; break }; Start-Sleep -Seconds 2 }
if ($Running) { Write-Host "The portal is still running, so it can't be rolled back now. Nothing has been changed. Stop it (stop_portal.bat as administrator, or close the window it runs in), then run the rollback again." -ForegroundColor Red; exit 1 }
$Pw | & $Py manage.py rollback $Version --user $User --password-stdin
if ($Task) { Start-ScheduledTask -TaskName "Study Desk portal"; Write-Host "The portal has been restarted." } else { Write-Host "Start the portal again with start_portal.bat." }
