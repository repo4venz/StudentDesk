# Student Desk: stop starting the portal automatically at boot. Run in PowerShell opened as administrator. The data is kept.
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host "Please run this in PowerShell opened as administrator." -ForegroundColor Red; exit 1 }
$App = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py  = Join-Path $App ".venv\Scripts\python.exe"
foreach ($T in @("Student Desk portal", "Study Desk portal")) {          # its name since 38.0, and the one before
    Get-ScheduledTask -TaskName $T -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $T -Confirm:$false -ErrorAction SilentlyContinue
}
# check the portal really stopped, and stop a server left running after its task stopped (V38-B34, SD-041)
$Running = $false
if (Test-Path $Py) {
    & $Py (Join-Path $App "manage.py") stop-server --yes | Out-Null
    $Running = $true
    for ($i = 0; $i -lt 15; $i++) { & $Py (Join-Path $App "manage.py") server-status | Out-Null; if ($LASTEXITCODE -ne 0) { $Running = $false; break }; Start-Sleep -Seconds 2 }
}
$Data = Join-Path $env:ProgramData "StudentDesk"
if (-not (Test-Path (Join-Path $Data "portal.db"))) { $Data = Join-Path $env:ProgramData "StudyDesk" }   # not yet moved (before 38.0)
if ($Running) { Write-Host "The portal no longer starts at boot, but it is still running now. Stop it with stop_portal.bat (as administrator), or restart the laptop. Its data is still in $Data." -ForegroundColor Red; exit 1 }
Write-Host "The portal no longer starts at boot. Its data is still in $Data."
