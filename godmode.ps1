# Student Desk: switch on GOD MODE (super user) for a short time.
# Run in PowerShell opened with "Run as administrator":   .\godmode.ps1            (20 minutes)
#                                                          .\godmode.ps1 -Minutes 30
param([int]$Minutes = 20)
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "God mode can only be switched on from PowerShell opened as administrator (right-click > Run as administrator)." -ForegroundColor Red
    exit 1
}
$App = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py = Join-Path $App ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { Write-Host "Start the portal once with start_portal.bat first." -ForegroundColor Red; exit 1 }
Set-Location $App
& $Py (Join-Path $App "manage.py") god-mode $Minutes
