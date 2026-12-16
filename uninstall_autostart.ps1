# Student Desk: stop starting the portal automatically at boot. Run in PowerShell opened as administrator. The data is kept.
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host "Please run this in PowerShell opened as administrator." -ForegroundColor Red; exit 1 }
foreach ($T in @("Student Desk portal", "Study Desk portal")) {          # its name since 38.0, and the one before
    Get-ScheduledTask -TaskName $T -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $T -Confirm:$false -ErrorAction SilentlyContinue
}
$Data = Join-Path $env:ProgramData "StudentDesk"
if (-not (Test-Path (Join-Path $Data "portal.db"))) { $Data = Join-Path $env:ProgramData "StudyDesk" }   # not yet moved (before 38.0)
Write-Host "The portal no longer starts at boot. Its data is still in $Data."
