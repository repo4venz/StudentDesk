# Student Desk: uninstall and PURGE. Deletes the portal, its start-up task and firewall rule, and ALL data, backups and settings on this laptop.
# Nothing can be recovered afterwards (except off-site copies you made yourself). Run in PowerShell opened as administrator:  .\uninstall_portal.ps1
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host "Please run this in PowerShell opened as administrator." -ForegroundColor Red; exit 1 }
$App = Split-Path -Parent $MyInvocation.MyCommand.Path; Set-Location $App
$Py = Join-Path $App ".venv\Scripts\python.exe"
Write-Host "This PERMANENTLY deletes Student Desk and all its data: accounts, results, questions, backups and settings." -ForegroundColor Yellow
$User = Read-Host "Portal admin username"; $Sec = Read-Host "Portal admin password" -AsSecureString
$Pw = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($Sec))
if (Test-Path $Py) { $Pw | & $Py manage.py verify-admin --user $User --password-stdin; if ($LASTEXITCODE -ne 0) { exit 1 } }
$Word = Read-Host "Type PURGE to delete everything"
if ($Word -ne "PURGE") { Write-Host "Nothing was deleted."; exit 1 }
# 1. stop the portal
foreach ($T in @("Student Desk portal", "Study Desk portal")) {          # its name since 38.0, and the one before
    Get-ScheduledTask -TaskName $T -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $T -Confirm:$false -ErrorAction SilentlyContinue
}
if (Test-Path $Py) { & $Py manage.py stop-server --yes | Out-Null }
# 2. delete the data: StudentDesk (38.0 on) and StudyDesk (before), for all users and for this user, and copies set aside by a move or rollback
$Places = foreach ($B in @($env:ProgramData, $env:LOCALAPPDATA)) { foreach ($N in @("StudentDesk", "StudyDesk")) {
  Join-Path $B $N; Get-ChildItem -Path $B -Directory -Filter "$N (*" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName } } }
foreach ($D in $Places) {
  if (Test-Path $D) {
    $env:STUDENTDESK_DATA = $D; $env:STUDYDESK_DATA = $null
    if (Test-Path $Py) { $Pw | & $Py manage.py purge-data --user $User --password-stdin --confirm PURGE }
    if (Test-Path $D) { Remove-Item $D -Recurse -Force -ErrorAction SilentlyContinue }
  }
}
foreach ($V in @("STUDENTDESK_DATA", "STUDENTDESK_MACHINE", "STUDYDESK_DATA", "STUDYDESK_MACHINE")) { [Environment]::SetEnvironmentVariable($V, $null, "Machine") }
# 3. remove the firewall rule and, last, the program folder itself
netsh advfirewall firewall delete rule name="Study portal" | Out-Null
Set-Location $env:TEMP
Start-Process cmd.exe -ArgumentList "/c timeout /t 3 >nul & rmdir /s /q `"$App`"" -WindowStyle Hidden
Write-Host "Student Desk has been removed from this laptop, with all its data." -ForegroundColor Green
