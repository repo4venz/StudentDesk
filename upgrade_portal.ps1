# Student Desk: upgrade to a new version. Only a portal admin can do this, from PowerShell opened as administrator:
#   .\upgrade_portal.ps1 -Zip C:\Users\you\Downloads\StudentDesk_Portal_vX.zip
param([Parameter(Mandatory = $true)][string]$Zip)
$ErrorActionPreference = "Stop"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Host "Please run this in PowerShell opened as administrator." -ForegroundColor Red; exit 1 }
$App = Split-Path -Parent $MyInvocation.MyCommand.Path; Set-Location $App
$Py = Join-Path $App ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { Write-Host "The portal isn't installed here. Run install_portal.bat as administrator first." -ForegroundColor Red; exit 1 }
if (-not (Test-Path $Zip)) { Write-Host "Can't find $Zip" -ForegroundColor Red; exit 1 }
# 1. only a portal admin may upgrade (checked before anything changes)
$User = Read-Host "Portal admin username"; $Sec = Read-Host "Portal admin password" -AsSecureString
$Pw = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($Sec))
$Pw | & $Py manage.py verify-admin --user $User --password-stdin
if ($LASTEXITCODE -ne 0) { exit 1 }
# 2. stop the portal, back up, replace the program (the data folder is never touched), install anything new
$Task = Get-ScheduledTask -TaskName "Study Desk portal" -ErrorAction SilentlyContinue
if ($Task) { Stop-ScheduledTask -TaskName "Study Desk portal" }
& $Py manage.py backup-now
& $Py manage.py snapshot-program          # keep this version of the program, so an admin can roll back
$Zip = (Resolve-Path $Zip).Path
$Tmp = Join-Path $env:TEMP ("studydesk-upgrade-" + [guid]::NewGuid()); New-Item -ItemType Directory -Force -Path $Tmp | Out-Null
# Unzip without Expand-Archive (on some Windows PowerShell 5.1 machines it fails with "Cannot find an overload for ExtractToDirectory")
try {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($Zip, $Tmp)
} catch {
    Write-Host "Unzipping with Windows' built-in tar instead..."
    & tar.exe -xf $Zip -C $Tmp
    if ($LASTEXITCODE -ne 0) { Write-Host "Couldn't unzip $Zip. Nothing has been changed." -ForegroundColor Red; exit 1 }
}
$Src = Get-ChildItem $Tmp -Directory | Select-Object -First 1
robocopy $Src.FullName $App /E /XD .venv /NFL /NDL /NJH /NJS | Out-Null
& $Py -m pip install -r requirements.txt | Out-Null
# 3. upgrade the data (add-only, verified, backed up) and make the temporary failsafe admin
$Pw | & $Py manage.py upgrade --user $User --password-stdin
Remove-Item $Tmp -Recurse -Force
if ($Task) { Start-ScheduledTask -TaskName "Study Desk portal"; Write-Host "The portal has been restarted." } else { Write-Host "Start the portal again with start_portal.bat." }
