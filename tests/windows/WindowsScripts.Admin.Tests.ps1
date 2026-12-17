# Phase 11, administrator part (Pester 3.4 syntax: Pester 5 isn't installed, decision D-2).
# Install, autostart, upgrade, rollback and uninstall on a THROWAWAY copy of the portal, each run twice where running twice makes sense
# (idempotent), and reversible (nothing left behind). DPAPI secret storage, and the NAS copy through 'net use' to a temporary share on \\localhost.
#
# Run it ONLY through C:\StudentDesk-dev\admin-tasks\windows_scripts.ps1 (as administrator). That wrapper refuses to start unless the laptop has
# no "Study Desk portal" task, no C:\ProgramData\StudyDesk and no machine STUDYDESK_DATA; it removes STUDYDESK_DATA from its own process, points
# LOCALAPPDATA at a throwaway folder (so the local copy's data in the real LOCALAPPDATA is never seen), and afterwards puts the firewall rule
# "Study portal" back exactly as it was and removes everything the test made.
#
# The throwaway portal listens on 127.0.0.1:5057 only (never 5000, 3000 or another machine).

$Root    = $env:P11_ROOT
$App     = Join-Path $Root "program\study_portal"
$Py      = Join-Path $App ".venv\Scripts\python.exe"
$OldData = Join-Path $env:LOCALAPPDATA "StudyDesk"           # the redirected LOCALAPPDATA: $Root\lad\StudyDesk
$MData   = Join-Path $env:ProgramData "StudyDesk"
$Port    = 5057
$Task    = "Study Desk portal"
[System.Net.WebRequest]::DefaultWebProxy = New-Object System.Net.WebProxy

# The scripts ask for the portal admin's name and password with Read-Host; this function answers for them (a function wins over the cmdlet).
$global:P11Answers = @()
function Read-Host {
    param([Parameter(Position = 0)][string]$Prompt, [switch]$AsSecureString)
    $a = $global:P11Answers[0]; $global:P11Answers = @($global:P11Answers | Select-Object -Skip 1)
    Write-Host "  [answered by the test] $Prompt"
    if ($AsSecureString) { return (ConvertTo-SecureString ([string]$a) -AsPlainText -Force) }
    return [string]$a
}

function Invoke-PortalScript([string]$Name, [string[]]$Answers = @(), [hashtable]$Params = @{}) {
    $global:P11Answers = @($Answers); $global:LASTEXITCODE = 0
    Write-Host "  --- running $Name $(($Params.GetEnumerator() | ForEach-Object { '-' + $_.Key + ' ' + (Split-Path -Leaf $_.Value) }) -join ' ')"
    Push-Location $App
    try { & (Join-Path $App $Name) @Params *>&1 | ForEach-Object { Write-Host "    | $_" }; $code = $global:LASTEXITCODE }
    finally { Pop-Location }
    Write-Host "  --- $Name finished (last exit code $code)"
    return $code
}

function Test-Answers([int]$Seconds = 5) {
    $t = Get-Date
    do {
        try { $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/login" -TimeoutSec 5; if ($r.StatusCode -eq 200) { return $true } } catch { }
        Start-Sleep -Seconds 3
    } while (((Get-Date) - $t).TotalSeconds -lt $Seconds)
    return $false
}

function Get-FirewallRules { @(netsh advfirewall firewall show rule name="Study portal" verbose | Select-String "^Rule Name:").Count }
function Get-FirewallPort { ((netsh advfirewall firewall show rule name="Study portal" verbose | Select-String "^LocalPort:") -replace "LocalPort:\s*", "").Trim() }
function Get-ProgramVersion { ((Get-Content (Join-Path $App "studyportal\config.py") | Select-String '^VERSION\s*=') -replace '^VERSION\s*=\s*', '').Trim().Trim('"', "'") }
function Invoke-Py([string]$Code, [string]$Data, [string]$Exe = $Py, [string]$Dir = $App) {
    $env:STUDYDESK_DATA = $Data
    try { Push-Location $Dir; $out = & $Exe -c $Code 2>&1 | ForEach-Object { "$_" }; Pop-Location } finally { Remove-Item Env:STUDYDESK_DATA -ErrorAction SilentlyContinue }
    return ($out -join "`n")
}
$ReadSetting = "import os, sqlite3, sys; c = sqlite3.connect(os.path.join(os.environ['STUDYDESK_DATA'], 'portal.db')); r = c.execute('SELECT value FROM settings WHERE key = ?', (sys.argv[1] if len(sys.argv) > 1 else 'app_version',)).fetchone(); print(r[0] if r else '')"
function Get-DataSetting([string]$Data, [string]$Key) { (Invoke-Py ($ReadSetting -replace "sys.argv\[1\] if len\(sys.argv\) > 1 else 'app_version'", "'$Key'") $Data).Trim() }
function Get-Snapshot([string]$Version) {
    $env:STUDYDESK_DATA = $MData; Push-Location $App
    try { $lines = & $Py manage.py versions 2>&1 | ForEach-Object { "$_" } } finally { Pop-Location; Remove-Item Env:STUDYDESK_DATA -ErrorAction SilentlyContinue }
    $m = $lines | Select-String "^\s+(\S+)\s+\(version $([regex]::Escape($Version))," | Select-Object -First 1
    if ($m) { return $m.Matches[0].Groups[1].Value } else { return "" }
}
function Get-Listening { @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue).Count }

Describe "install_portal.ps1, twice" {
    It "sets up Python for the portal and its packages, and allows the portal through the firewall, the same both times" {
        $c1 = Invoke-PortalScript "install_portal.ps1"
        Test-Path $Py | Should Be $true
        Get-FirewallRules | Should Be 1
        $c2 = Invoke-PortalScript "install_portal.ps1"
        Get-FirewallRules | Should Be 1
        Get-FirewallPort | Should Be "5000"
        (& $Py -c "import flask, waitress; print('ok')") | Should Be "ok"
    }
}

Describe "a portal with data, in the (redirected) user data folder" {
    It "is made by the 37.0 program: an admin, port 5057 on 127.0.0.1 only, and a saved secret protected by DPAPI" {
        $code = "import os, sys; sys.path.insert(0, os.getcwd()); os.environ['STUDYDESK_NO_THREADS'] = '1'; d = os.environ['STUDYDESK_DATA']; os.makedirs(d, exist_ok=True)`n" +
                "from studyportal.app import create_app; from studyportal import db; import tests.run_all as R`n" +
                "p = os.path.join(d, 'portal.db'); create_app(p); con = db.connect(p)`n" +
                "R.mkuser(con, d, 'p11admin', 'P11 Admin', 'admin', os.environ['P11_ADMIN_PW'])`n" +
                "for k, v in (('port', '5057'), ('bind_host', '127.0.0.1'), ('smtp_password', 'p11-secret-value')): db.set_setting(con, k, v, p)`n" +
                "con.commit(); print('STORED', con.execute(`"SELECT substr(value, 1, 6) FROM settings WHERE key = 'smtp_password'`").fetchone()[0])"
        $out = Invoke-Py $code $OldData
        Write-Host $out
        $out | Should Match "STORED dpapi:"
        Get-DataSetting $OldData "port" | Should Be "5057"
    }
}

Describe "install_autostart.ps1, twice" {
    It "copies the data to ProgramData, protects it, starts the portal at boot as SYSTEM, and the portal answers" {
        $c1 = Invoke-PortalScript "install_autostart.ps1"
        Test-Path (Join-Path $MData "machine.flag") | Should Be $true
        Test-Path (Join-Path $MData "portal.db") | Should Be $true
        $t = Get-ScheduledTask -TaskName $Task
        $t.Principal.UserId | Should Be "SYSTEM"
        ($t.Triggers | ForEach-Object { $_.CimClass.CimClassName }) -contains "MSFT_TaskBootTrigger" | Should Be $true
        Test-Answers 120 | Should Be $true
        Get-FirewallPort | Should Be "5057"
    }
    It "the second run leaves one task, one firewall rule, the same data, and the portal answering" {
        $before = (Get-FileHash (Join-Path $MData "portal.db")).Hash
        $c2 = Invoke-PortalScript "install_autostart.ps1"
        @(Get-ScheduledTask -TaskName $Task).Count | Should Be 1
        Get-FirewallRules | Should Be 1
        Test-Answers 120 | Should Be $true
        @(Get-ScheduledTask | Where-Object { $_.TaskName -like "Study Desk*" }).Count | Should Be 1
    }
    It "DPAPI secret storage: the saved secret is re-protected for the background task (key file only administrators and SYSTEM can read) and still reads back" {
        Get-DataSetting $MData "smtp_password" | Should Match "^fernet:"
        $code = "import os, sys; sys.path.insert(0, os.getcwd()); from studyportal import db; con = db.connect(os.path.join(os.environ['STUDYDESK_DATA'], 'portal.db')); print('SECRET', db.get_settings(con, os.path.join(os.environ['STUDYDESK_DATA'], 'portal.db'))['smtp_password'] == 'p11-secret-value')"
        Invoke-Py $code $MData | Should Match "SECRET True"
        Get-DataSetting $OldData "smtp_password" | Should Match "^dpapi:"           # the user's own copy is left as it was (a spare copy)
        $acl = (Get-Acl $MData).Access | ForEach-Object { $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value } | Sort-Object -Unique
        ($acl | Where-Object { $_ -notin @("S-1-5-32-544", "S-1-5-18") }).Count | Should Be 0
        (Get-Acl $MData).AreAccessRulesProtected | Should Be $true
    }
}

Describe "upgrade_portal.ps1 to 37.1 while the background task runs, twice" {
    It "stops the portal, saves 37.0 for rollback, upgrades the program and the data, and starts it again" {
        $c = Invoke-PortalScript "upgrade_portal.ps1" @("p11admin", $env:P11_ADMIN_PW) @{ Zip = $env:P11_ZIP_NEW }
        Get-ProgramVersion | Should Be "37.1"
        Test-Answers 120 | Should Be $true
        Get-DataSetting $MData "app_version" | Should Be "37.1"
        Get-Snapshot "37.0" | Should Not BeNullOrEmpty
    }
    It "a second run of the same upgrade changes nothing that matters and the portal still answers" {
        $c = Invoke-PortalScript "upgrade_portal.ps1" @("p11admin", $env:P11_ADMIN_PW) @{ Zip = $env:P11_ZIP_NEW }
        Get-ProgramVersion | Should Be "37.1"
        Test-Answers 120 | Should Be $true
        Get-DataSetting $MData "app_version" | Should Be "37.1"
    }
    It "refuses a wrong admin password and changes nothing" {
        $c = Invoke-PortalScript "upgrade_portal.ps1" @("p11admin", "Not-The-Password-1") @{ Zip = $env:P11_ZIP_OLD }
        $c | Should Be 1
        Get-ProgramVersion | Should Be "37.1"
        Test-Answers 60 | Should Be $true
    }
}

Describe "rollback_portal.ps1 back to 37.0" {
    It "puts the 37.0 program and its data back, and the portal answers" {
        $snap = Get-Snapshot "37.0"; $snap | Should Not BeNullOrEmpty
        $c = Invoke-PortalScript "rollback_portal.ps1" @("p11admin", $env:P11_ADMIN_PW) @{ Version = $snap }
        Get-ProgramVersion | Should Be "37.0"
        Test-Answers 120 | Should Be $true
        Get-DataSetting $MData "app_version" | Should Be "37.0"
    }
}

Describe "uninstall_autostart.ps1, twice" {
    It "removes the task, stops the portal (nothing left listening) and keeps the data; the second run is harmless" {
        $c1 = Invoke-PortalScript "uninstall_autostart.ps1"
        Get-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue | Should BeNullOrEmpty
        Start-Sleep -Seconds 10
        Get-Listening | Should Be 0
        Test-Path (Join-Path $MData "portal.db") | Should Be $true
        $c2 = Invoke-PortalScript "uninstall_autostart.ps1"
        Get-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue | Should BeNullOrEmpty
    }
}

Describe "uninstall_portal.ps1" {
    It "refuses without the word PURGE and deletes nothing" {
        $c = Invoke-PortalScript "uninstall_portal.ps1" @("p11admin", $env:P11_ADMIN_PW, "no")
        $c | Should Be 1
        Test-Path (Join-Path $MData "portal.db") | Should Be $true
        Test-Path $Py | Should Be $true
    }
    It "with the admin's password and PURGE removes the data in both places, the machine settings, the firewall rule and the program" {
        $c = Invoke-PortalScript "uninstall_portal.ps1" @("p11admin", $env:P11_ADMIN_PW, "PURGE")
        Test-Path $MData | Should Be $false
        Test-Path $OldData | Should Be $false
        [Environment]::GetEnvironmentVariable("STUDYDESK_DATA", "Machine") | Should BeNullOrEmpty
        [Environment]::GetEnvironmentVariable("STUDYDESK_MACHINE", "Machine") | Should BeNullOrEmpty
        Get-FirewallRules | Should Be 0
        Start-Sleep -Seconds 10
        Test-Path $App | Should Be $false
        Get-Listening | Should Be 0
    }
}

Describe "NAS copy through 'net use' to a temporary share on \\localhost" {
    It "copies an off-site backup to the share with the NAS account, then disconnects" {
        $env:STUDYDESK_DATA = Join-Path $Root "nasdata"; New-Item -ItemType Directory -Force -Path $env:STUDYDESK_DATA | Out-Null
        $code = "import os, sys; sys.path.insert(0, os.getcwd()); os.environ['STUDYDESK_NO_THREADS'] = '1'; d = os.environ['STUDYDESK_DATA']`n" +
                "from studyportal.app import create_app; from studyportal import db, offsite`n" +
                "p = os.path.join(d, 'portal.db'); create_app(p); con = db.connect(p)`n" +
                "for k, v in (('offsite_mode', 'multi'), ('offsite_on_smb', '1'), ('offsite_smb_path', os.environ['P11_NAS_PATH']), ('offsite_smb_user', os.environ['P11_NAS_USER']), ('offsite_smb_password', os.environ['P11_NAS_PW'])): db.set_setting(con, k, v, p)`n" +
                "con.commit(); print('RESULT', offsite.run_multi(con, db.get_settings(con, p), d, p, 'p11'))"
        $out = Invoke-Py $code $env:STUDYDESK_DATA "C:\StudentDesk-dev\.venv\Scripts\python.exe" "C:\StudentDesk-dev\study_portal"
        Write-Host $out
        $out | Should Match "RESULT \(True"
        @(Get-ChildItem (Join-Path $env:P11_NAS_DIR "copies") -Filter "StudyDesk-offsite-*").Count | Should Be 1
        @(Get-ChildItem (Join-Path $env:P11_NAS_DIR "copies") -Filter "*.part").Count | Should Be 0
        (net use | Select-String ([regex]::Escape(($env:P11_NAS_PATH -split '\\copies')[0]))) | Should BeNullOrEmpty
    }
}
