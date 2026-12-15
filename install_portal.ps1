# Student Desk: first installation. Run in PowerShell opened as administrator, from the portal folder:  .\install_portal.ps1
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host "Please run this in PowerShell opened as administrator (right-click > Run as administrator)." -ForegroundColor Red; exit 1 }
$App = Split-Path -Parent $MyInvocation.MyCommand.Path; Set-Location $App
$PyLauncher = (Get-Command py -ErrorAction SilentlyContinue); $PyExe = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $PyLauncher -and -not $PyExe) { Write-Host "Install Python 3.10 or newer from python.org first (tick 'Add python.exe to PATH' and 'Install for all users')." -ForegroundColor Red; exit 1 }
if (-not (Test-Path ".venv\Scripts\python.exe")) { Write-Host "Setting up Python for the portal..."; if ($PyLauncher) { py -3 -m venv .venv } else { python -m venv .venv } }
& ".venv\Scripts\python.exe" -m pip install --upgrade pip | Out-Null
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt
netsh advfirewall firewall delete rule name="Study portal" | Out-Null
netsh advfirewall firewall add rule name="Study portal" dir=in action=allow protocol=TCP localport=5000 remoteip=LocalSubnet profile=private | Out-Null
Write-Host ""
Write-Host "Installed. Next:" -ForegroundColor Green
Write-Host "  - Start it now: double-click start_portal.bat, then open http://localhost:5000"
Write-Host "  - Or start it automatically at boot for every Windows user: right-click install_autostart.bat > Run as administrator"
Write-Host "  - First sign-in: see FIRST_SIGN_IN.md (default admin) or use the set-up page."
