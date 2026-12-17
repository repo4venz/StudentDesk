# Student Desk: installation and upgrade guide

**Every installation and configuration step runs as administrator.** For each script there's a `.bat` (CMD) and a `.ps1` (PowerShell) version, and both refuse to run without administrator rights:

* **CMD:** right-click the `.bat` file > **Run as administrator**.
* **PowerShell:** Start > type *PowerShell* > right-click > **Run as administrator**, then `cd` to the portal folder and run the `.ps1`. If Windows blocks scripts, use the `.bat` version; it runs the PowerShell script for you.

| Task | CMD (as administrator) | PowerShell (as administrator) |
|---|---|---|
| First installation | `install_portal.bat` | `.\install_portal.ps1` |
| Start at boot for every Windows user | `install_autostart.bat` | `.\install_autostart.ps1` |
| Stop starting at boot (data kept) | `uninstall_autostart.bat` | `.\uninstall_autostart.ps1` |
| Upgrade to a new version (portal admins only) | `upgrade_portal.bat <zip>` | `.\upgrade_portal.ps1 -Zip <zip>` |
| Roll back to a saved program version (portal admins only) | `rollback_portal.bat` | `.\rollback_portal.ps1` |
| Uninstall and **purge all data** (cannot be undone) | `uninstall_portal.bat` | `.\uninstall_portal.ps1` |
| God mode (super user, for a few minutes) | `godmode.bat` | `.\godmode.ps1` |
| Open the firewall for home devices | `allow_on_home_network.bat` | (included in install_portal) |
| Maintenance commands (`python manage.py ...`) | `admin_console.bat` | run `manage.py` in PowerShell as administrator |

These don't need administrator rights:
* `start_portal.bat` starts the portal **in the background**, when it isn't installed to start at boot. A window shows the addresses for 90 seconds, then closes by itself. The portal keeps running, so closing a window can't stop it by accident, and starting it twice doesn't run two copies.
* `stop_portal.bat` stops the portal started by `start_portal.bat`, after you type **yes** to confirm.
* `run_tests.bat` checks every feature in temporary folders.

## 1. First installation

1. Install **Python 3.10 or newer** from python.org. Tick **Add python.exe to PATH**, and choose **Customize installation > Install for all users**.
2. Unzip the portal somewhere permanent, for example `C:\StudyPortal`.
3. Run **install_portal** as administrator. It installs the portal's Python packages and opens the firewall for devices on your home network.
4. Start the portal, either way:
   * now: double-click `start_portal.bat`;
   * at every boot, for every Windows user: run **install_autostart** as administrator (recommended).
5. Open `http://localhost:5000` and either:
   * use the **set-up page** to create the admin, the first parent and the first student, which replaces the default admin; or
   * sign in with the **default admin** from `FIRST_SIGN_IN.md` and change its password at once.
6. In Admin > Users, add parents and students, choosing a **user type** for each (least privilege), and link children to their parents.

## 2. Upgrading (portal admins only)

1. Optional: run `run_tests.bat` from the new version's folder to dry-run every feature.
2. Run **upgrade_portal** as administrator with the path of the new zip.
3. Type a **portal admin's username and password** when asked. Auditors, temporary admins and the unchanged default admin are refused, and nothing is changed until this check passes.
4. The script then:
   * stops the portal however it was started (the background task, or `start_portal.bat`). If the portal is still running after that, the script stops and nothing is changed: stop it with `stop_portal.bat` (as administrator if it was started that way), then run the upgrade again;
   * saves a backup;
   * replaces the program files (your data folder is never touched);
   * installs any new packages;
   * upgrades the data (only adding, never removing) and checks every table still has all its records, putting the backup back if not;
   * restarts the background task, or tells you to start the portal again with `start_portal.bat`.

   If pages fail after an upgrade and **Admin > Error log** says the program files were replaced while the portal kept running, restart the portal: `stop_portal.bat`, then `start_portal.bat`. `start_portal.bat` also warns you when the portal running is still an older version than the one installed.
5. When the portal first starts after the upgrade, admins get a notice if anything needs a look. For example, from version 24.0, off-site destinations that were switched on but not fully set up are switched off, and the notice says which.
6. At the end it shows a **temporary failsafe admin**, which works from home only and expires after 7 days. Keep it private. Once you've signed in normally, every admin sees a banner with a **Delete** button: delete it.

Every upgrade first saves the current program, along with a data backup made at that moment. If an upgrade causes problems, run **rollback_portal** as administrator. It lists the saved versions and asks for a portal admin's sign-in, then puts that program back and restores the data as it was just before that upgrade (a backup of the current data is saved first). Admins are told in the portal. Saved versions are listed under Admin > Versions, which can also switch any test back to an earlier version of its questions.

## 3. Where things are

* **Data:** `C:\ProgramData\StudentDesk` once installed for all users (only administrators can open it), otherwise `%LOCALAPPDATA%\StudentDesk` (on a Mac `~/Library/Application Support/StudentDesk`, on Linux `~/.local/share/StudentDesk`). Versions before 38.0 used a folder called `StudyDesk`: see Upgrading to 38.0. It holds the database, pictures, backups, logs and the password pepper.
* **Off-site backups:** Box (Server-to-Server app, using `box-sdk-gen`), a NAS or server by SFTP or FTP (using `paramiko`), a home NAS by SMB, Google Drive and OneDrive (Admin > Off-site backups). Set each one up in its own section; it can be switched on once it's fully set up. The Python packages they need are installed by install_portal and upgrade_portal.
* **Logs:** the audit log and the error log (Admin > Error log: every error anyone saw, and every background failure) are in the data folder's `logs` folder. They're kept 182 days (about 6 months) by default and older entries are deleted automatically; admins change this on Admin > Security. Backups include them. The server log (`logs/server.log`) isn't in backups.
* **Backups:** Admin > Backups lists the backups on this laptop (download, restore, or tick several and delete them). Admin > Off-site backups > Copies off-site lists and deletes copies at each off-site destination.
* **2-step sign-in:** Settings > My account > 2-step sign-in shows a QR code to scan with any authenticator app (Authy, Google or Microsoft Authenticator).
* **Health:** Admin > Health shows at a glance whether backups, off-site copies, the weekly restore test, disk space, the certificate, time, email and the database are fine.
* **Program:** the folder you unzipped. When installed for all users, only administrators can change it.
* **Guides:** `README.md` (what's new), `ACCESS_GUIDE.md` (who can open which page and do what), `FIRST_SIGN_IN.md` (default admin), and the private super-admin guide for god mode.

## 4. HTTPS and certificates

HTTPS encrypts everything between a browser and the portal. Certificates name the portal's addresses and names only, never port numbers; ports are set on Admin > Network.

* **At home:** Admin > Network > HTTPS on the home network. Give HTTPS its own port (for example 5443) and the HTTP port keeps working, or leave it empty and HTTPS replaces HTTP. "Send HTTP to HTTPS" is off unless you switch it on. The certificate comes from the portal's own certificate authority (CA): download the CA certificate on Admin > HTTPS certificates (admins only) and install it once on each device (the page lists the steps for Windows, Mac, iPhone and iPad, Android and Chromebooks, and the fingerprint to check). The home certificate lasts 397 days and is renewed and applied by itself.
* **From the internet:** choose Cloudflare Tunnel, Direct (the router forwards the internet HTTPS port, usually 443, and HTTP port, usually 80, to this computer) or both. HTTPS from the internet is always on. Get the internet certificate on Admin > HTTPS certificates: Let's Encrypt with DuckDNS, a Cloudflare DNS token (limited to "Edit zone DNS" for one zone) or the web check on port 80, or upload your own. It's renewed 30 days before it expires and applied without a restart; admins are told about every renewal and failure, and warned 30, 14 and 7 days before an uploaded certificate expires.
* **Plain HTTP from the internet** is sent to HTTPS unless an admin chooses Off (HTTPS only) or Allow (not safe: it needs a confirmation, every admin is told and Admin pages show a warning).
* **Cloudflare Tunnel:** the portal listens for cloudflared on 127.0.0.1 (the tunnel port). With "HTTPS to cloudflared" on, set cloudflared's service to `https://127.0.0.1:<tunnel port>` and `originServerName` to your domain.
* **Firewall:** after changing ports, download the firewall file from Admin > Network or Admin > Firewall and run it as administrator (it opens the home ports to the home network and the internet ports to everyone). `install_autostart` opens them too.
* **Certificates are in** the data folder's `certs` folder and in every backup. The CA's key is stored encrypted.

## Upgrading: HTTPS and certificates (next release; rename to "Upgrading to X" at release)

* Nothing needs doing: every existing setting keeps working. A portal already on HTTPS keeps HTTPS on its port with its certificate; a Cloudflare Tunnel keeps plain HTTP to cloudflared until you switch on "HTTPS to cloudflared".
* **Router port forwarding without HTTPS** (the older internet setup) keeps working, but plain HTTP from the internet is set to Allow for it and admins are told: choose Direct, get an internet certificate, and set plain HTTP to "Send to HTTPS".
* On HTTPS, the sign-in cookie has a new, stricter name (`__Host-session`), so people sign in once more after the upgrade. Plain HTTP pages keep the old cookie.
* HSTS (browsers remembering to use HTTPS) is now sent only on the internet name, not on home addresses, so the home HTTP port keeps working.
* **Rolling back:** the new settings are ignored by older versions and certificate files stay in the `certs` folder; nothing is deleted.

## Upgrading to 38.0

Run `upgrade_portal` as administrator as usual. Student Desk now uses its name everywhere, including its data folder:

* **The data folder moves once.** During the upgrade, the data in `StudyDesk` (`C:\ProgramData\StudyDesk`, or `%LOCALAPPDATA%\StudyDesk`) is copied into `StudentDesk` next to it. Every file and every database row is checked before the portal uses the new folder. The old folder is left exactly as it was, with a note `MOVED TO StudentDesk.txt`, as a spare copy: delete it yourself once you're happy. If the copy can't be finished (for example, the disk is full), nothing changes: the portal goes on using the old folder and tries again at each start, and admins get a notice saying why. Admin > Health shows the folder in use and how the move went. `python manage.py data-folder` shows the same; add `--migrate`, with the portal stopped, to move it straight away.
* **The background task keeps its old name** ("Study Desk portal") after the upgrade, and the 38.0 scripts find it by either name. Run `install_autostart.bat` again (as administrator) if you'd like it renamed to "Student Desk portal"; nothing else changes.
* **If the upgrade says the portal is still running** although the background task was stopped: versions before 38.0 can leave the portal's server running when their task is stopped (SD-041, fixed in 38.0). In PowerShell opened as administrator in the portal folder, run `Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object { $_.CommandLine -like "*$PWD\serve.py*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }`, then run the upgrade again.
* **Rolling back** to a version before 38.0 with `rollback_portal` renames the `StudentDesk` folder (it's kept), so the older version uses its own folder again; the next upgrade moves it again, with any work done in the meantime.
* **New file names:** backups are `StudentDesk-backup-…zip` and off-site copies `StudentDesk-offsite-…`. Older `StudyDesk-…` files are still listed, restored and tidied away, by their date. Off-site destinations keep the folders they already use.
* **If you set `STUDYDESK_DATA`** to choose the data folder yourself, it still works and that folder is never moved; `STUDENTDESK_DATA` is the new name and wins if both are set.
* A **new** portal's default admin password is now `StudentDesk-Admin-2026!` (see FIRST_SIGN_IN.md). Existing accounts don't change.

## Upgrading to 37.1

Nothing new needs installing, and the database doesn't change. **From 37.0, stop the portal first:** 37.0's own `upgrade_portal` doesn't stop a portal started with `start_portal.bat` (fixed in 37.1).

1. Run `stop_portal.bat` as administrator, and close any window `start_portal.bat` opened. Check that `manage.py server-status` says it isn't running.
2. Run `upgrade_portal` as administrator as usual.
3. Start the portal again with `start_portal.bat` (or restart the background task), then check that Admin > Security shows version 37.1.

From 37.1 on, `upgrade_portal` stops the portal itself.

## Upgrading to 37.0

Run `upgrade_portal` as administrator as usual. Nothing new needs installing. The database moves to version 23 by additions only, after a backup (two new columns: whether a password was set at random, and who issued a set-your-password link). Afterwards:

1. **Admin > Shared email and Claude:** a random password can only be set when the portal's email works, so check it's complete.
2. Make sure parents and students have an **email address** (Admin > Users), so they can get the link and code to choose their own password.
3. Nothing else changes: existing passwords, sign-ins, results, questions and exports are kept as they are.

## Upgrading to 36.0

Run `upgrade_portal` as administrator as usual. Nothing new needs installing. The database moves to version 22 by additions only, after a backup. Afterwards:

1. **Admin > Shared email and Claude:** check the portal's mailbox is complete (server, port, SSL/TLS or STARTTLS, sender address and app password). Every automatic email now comes only from it.
2. **Admin > Users > 2-step sign-in at home:** at home the 2-step code is now skipped by default. Choose "Ask for the code at home too" if you want the old behaviour.
3. **Admin > Off-site backups:** unticking a destination now removes its settings too. Downloads of local backups are always encrypted with a passphrase you choose.
