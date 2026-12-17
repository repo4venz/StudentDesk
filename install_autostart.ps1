# Student Desk: start the portal automatically when this laptop starts, whichever Windows user signs in.
# Run ONCE in PowerShell opened with "Run as administrator", from the portal folder:   .\install_autostart.ps1
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host "Please run this in PowerShell opened as administrator." -ForegroundColor Red; exit 1 }
$App  = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py   = Join-Path $App ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { Write-Host "First run start_portal.bat once (it sets up Python for the portal), close it, then run this again." -ForegroundColor Red; exit 1 }
$Base = & $Py -c "import sys; print(sys.base_prefix)"
if ($Base -like "$env:SystemDrive\Users\*") { Write-Host "Note: Python is installed for one Windows user only ($Base). It works, but reinstalling Python with 'Install for all users' is more robust." -ForegroundColor Yellow }
$Data = Join-Path $env:ProgramData "StudentDesk"
$Old  = Join-Path $env:LOCALAPPDATA "StudentDesk"
$TaskName = "Student Desk portal"; $OldTask = "Study Desk portal"     # 38.0: the task's name; one made by an earlier version is replaced

# 1. one shared data folder for everyone (copied from this user's folder; the original is left as a spare copy)
foreach ($T in @($TaskName, $OldTask)) { Get-ScheduledTask -TaskName $T -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue }
for ($i = 0; $i -lt 15; $i++) { & $Py (Join-Path $App "manage.py") server-status | Out-Null; if ($LASTEXITCODE -ne 0) { break }; Start-Sleep -Seconds 2 }
# a data folder from before 38.0 (StudyDesk: this user's, or the one installed for all users) is first moved into StudentDesk and checked;
# the old folder is left as it is, as a spare copy. Nothing else changes if that fails.
$env:STUDENTDESK_DATA = $null; $env:STUDYDESK_DATA = $null
& $Py (Join-Path $App "manage.py") data-folder --migrate
if ($LASTEXITCODE -ne 0) { Write-Host "The data folder couldn't be moved into StudentDesk (the reason is above), so nothing else was changed." -ForegroundColor Red; exit 1 }
New-Item -ItemType Directory -Force -Path $Data | Out-Null
if ((Test-Path (Join-Path $Old "portal.db")) -and -not (Test-Path (Join-Path $Data "portal.db"))) {
    Write-Host "Copying the portal's data to $Data ..."
    Copy-Item -Path (Join-Path $Old "*") -Destination $Data -Recurse -Force -Exclude "migration.json", "portal.pid", "server.pid", "*.lock"
}
# 2. re-protect saved secrets (email password, API keys) so the background task can read them
$env:STUDENTDESK_DATA = $Data
Set-Content -Path (Join-Path $Data "machine.flag") -Value "Installed for all users on $(Get-Date -Format s) by $env:USERNAME"
& $Py (Join-Path $App "manage.py") rekey-secrets
# 3. lock down: only Administrators and SYSTEM can read the data; ordinary users can't change the program
icacls $Data /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" | Out-Null
icacls $App  /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX" | Out-Null
# 4. start at boot, before anyone signs in, and restart if it stops
$Action    = New-ScheduledTaskAction -Execute $Py -Argument "`"$App\run.py`"" -WorkingDirectory $App
$Trigger   = New-ScheduledTaskTrigger -AtStartup
$Principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$Settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "Student Desk home study portal" -Force | Out-Null
Unregister-ScheduledTask -TaskName $OldTask -Confirm:$false -ErrorAction SilentlyContinue     # the same task under its name from before 38.0
# 5. allow devices at home to connect
#    HTTPS work: the home HTTP and HTTPS ports for the home network; the internet ports (direct access) for everyone
$Ports = @(& $Py -c "from studyportal import db, config, tlsconf; c = db.connect(config.paths()['db']); ls = tlsconf.plan(db.get_settings(c))[0]; print(','.join(str(l['port']) for l in ls if l['tag'] == 'lan')); print(','.join(str(l['port']) for l in ls if l['tag'] == 'inet') or '-')")
$Port = $Ports[0]; $InetPorts = if ($Ports.Count -gt 1) { $Ports[1] } else { "-" }
netsh advfirewall firewall delete rule name="Study portal" | Out-Null
netsh advfirewall firewall delete rule name="Study portal (internet)" | Out-Null
netsh advfirewall firewall add rule name="Study portal" dir=in action=allow protocol=TCP localport=$Port remoteip=LocalSubnet profile=private | Out-Null
if ($InetPorts -and $InetPorts -ne "-") { netsh advfirewall firewall add rule name="Study portal (internet)" dir=in action=allow protocol=TCP localport=$InetPorts remoteip=any profile=private,public | Out-Null }
Start-ScheduledTask -TaskName $TaskName
Write-Host ""
Write-Host "Done. The portal now starts whenever this laptop starts, for every Windows user." -ForegroundColor Green
Write-Host "Data folder: $Data (only administrators can open it). Don't use start_portal.bat any more."
Write-Host "To undo: .\uninstall_autostart.ps1 (as administrator)."
