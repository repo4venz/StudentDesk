"""Command-line tools for the laptop that runs the portal. Run from this folder, e.g.  .venv\\Scripts\\python manage.py status

  status              show the data folder, accounts (admin, parents, students), bans and log check
  data-folder         where the data folder is; --migrate moves it from an old StudyDesk folder into StudentDesk now (38.0)
  unban-all           remove every IP ban and block (if you blocked yourself)
  unlock <username>   unlock an account locked after wrong passwords
  verify-logs         check the audit log has not been edited
  firewall-off        switch the portal firewall off (emergency)
"""
import getpass, os, sys
from studyportal import config, db, recovery, audit, security, timekeeper
from studyportal.fieldrules import whole_number

CHANGES = {"purge-data", "snapshot-program", "rollback", "unban-all", "unlock", "firewall-off", "recovery-setup", "recovery-on", "recovery-off", "god-mode", "rekey-secrets", "upgrade", "backup-now"}

def windows_admin():
    """These commands change the portal, so on Windows they must run in PowerShell or CMD opened as administrator."""
    if os.name != "nt": return True
    try:
        import ctypes; return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception: return False

def read_credentials(argv):
    if "--user" in argv: user = argv[argv.index("--user") + 1]
    else: user = input("Portal admin username: ").strip()
    pw = sys.stdin.readline().rstrip("\n") if "--password-stdin" in argv else getpass.getpass("Portal admin password: ")
    return user.strip().lower(), pw

def verify_admin(db_path, data_dir, user, pw):
    """Only a portal admin (not an auditor, not a temporary or default account) may upgrade. Checked before anything is changed."""
    import sqlite3
    from studyportal import passwords
    if not os.path.exists(db_path): return True, "new portal"
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    u = c.execute("SELECT * FROM users WHERE username = ?", (user,)).fetchone(); c.close()
    if not u or not passwords.check_password_hash(u["pw_hash"], pw, data_dir): return False, "wrong username or password"
    if "active" in cols and not u["active"]: return False, "that account is switched off"
    if "blocked" in cols and u["blocked"]: return False, "that account is blocked"
    if "user_type" in cols and u["user_type"] == "auditor": return False, "auditors can't upgrade"
    if "auto_created" in cols and u["auto_created"]: return False, "temporary admin accounts can't upgrade"
    is_admin = u["role"] == "admin" or (u["role"] == "parent" and ("admin_rights" not in cols or u["admin_rights"]))
    return (True, "ok") if is_admin else (False, "only a portal admin can upgrade")

def main(argv):
    cmd0 = argv[1] if len(argv) > 1 else "status"
    if cmd0 in CHANGES and not windows_admin():
        print("This command changes the portal: run it in PowerShell or CMD opened as administrator (right-click > Run as administrator)."); sys.exit(1)
    p = config.ensure_dirs()
    if cmd0 == "purge-data":
        # uninstall_portal (as administrator): permanently deletes ALL data. Needs a portal admin and the word PURGE.
        user, pw = read_credentials(argv); ok, why = verify_admin(p["db"], p["data"], user, pw)
        if not ok: print(f"Refused: {why}. Only a portal admin can delete the portal's data."); sys.exit(1)
        word = argv[argv.index("--confirm") + 1] if "--confirm" in argv else input("This deletes every account, result, question, backup and setting for good. Type PURGE to continue: ").strip()
        if word != "PURGE": print("Not deleted."); sys.exit(1)
        import shutil as _sh
        _sh.rmtree(p["data"], ignore_errors=True)
        print(("Deleted the data folder " + p["data"]) if not os.path.exists(p["data"]) else "Some files couldn't be deleted (is the portal still running?): " + p["data"]); return
    if cmd0 in ("server-status", "stop-server"):
        from studyportal import launcher
        if cmd0 == "stop-server": sys.exit(launcher.stop_server(confirm="--yes" not in argv))
        p0, port, scheme, _ = launcher.settings(); info = launcher.read_pid(); up = launcher.answering(port, scheme)
        print((f"Running at {scheme}://localhost:{port}" + (f" (background, process {info['pid']})" if info and launcher.alive(info.get('pid')) else "")) if up else "Not running.")
        old = launcher.outdated(info) if up else None
        if old is not None: print("\n".join(launcher.outdated_lines(old)))        # SD-001: an older program left running after an upgrade
        sys.exit(0 if up else 1)
    if cmd0 in ("snapshot-program", "versions"):
        from studyportal import versions, backup as _b
        if cmd0 == "versions":
            for v in versions.list_snapshots(p["data"]): print(f"  {v['name']}  (version {v['version']}, saved {v['saved']})")
            return
        bk = _b.make_backup(p["data"], f"before-upgrade-from-{config.VERSION}") if os.path.exists(p["db"]) else ""
        d = versions.snapshot_program(os.path.dirname(os.path.abspath(__file__)), p["data"], config.VERSION, os.path.basename(bk) if bk else "")
        print(f"Saved program version {config.VERSION} for rollback: {os.path.basename(d)}"); return
    if cmd0 == "rollback":
        # python manage.py rollback <saved version name> --user <admin> --password-stdin  (run by rollback_portal as administrator)
        from studyportal import versions, backup as _b, datafolder as _df     # imported before the older program files are put back
        name = argv[2] if len(argv) > 2 and not argv[2].startswith("--") else ""
        user, pw = read_credentials(argv); ok, why = verify_admin(p["db"], p["data"], user, pw)
        if not ok: print(f"Refused: {why}. Only a portal admin can roll the portal back."); sys.exit(1)
        snap = next((v for v in versions.list_snapshots(p["data"]) if v["name"] == name), None)
        if not snap: print("Choose one of the saved versions:"); [print("  " + v["name"]) for v in versions.list_snapshots(p["data"])]; sys.exit(1)
        _b.make_backup(p["data"], "before-rollback")
        versions.restore_program(p["data"], name, os.path.dirname(os.path.abspath(__file__)))
        back = _df.back_for_rollback(p["data"]) if _df.older_than_38(snap["version"]) else (p["data"], None, False)
        if back[1]:                            # 38.0 R6 (D38-56): that version reads its own folder: the untouched one from before the upgrade, or a checked copy
            p = config.paths(back[0])
            if not back[2]: note = f"{back[1]}; it holds the data as it was before the upgrade"
            elif snap.get("data_backup") and os.path.exists(os.path.join(p["data"], "backups", snap["data_backup"])):
                _b.stage_restore(p["data"], open(os.path.join(p["data"], "backups", snap["data_backup"]), "rb").read())
                note = f"{back[1]}; the data as it was before that upgrade ({snap['data_backup']}) will be restored when the portal starts"
            else: note = f"{back[1]}; the data was copied there as it is now (no backup from before that upgrade was found)"
        elif snap.get("data_backup") and os.path.exists(os.path.join(p["data"], "backups", snap["data_backup"])):
            _b.stage_restore(p["data"], open(os.path.join(p["data"], "backups", snap["data_backup"]), "rb").read())
            note = f"the data as it was before that upgrade ({snap['data_backup']}) will be restored when the portal starts"
        else: note = "the data was left as it is"
        c = db.connect(p["db"])
        try: db.notify(c, f"The portal was rolled back to version {snap['version']} by {user}: {note}.", "/admin/errors", audience="admin"); c.commit()
        except Exception: pass
        audit.AuditLog(os.path.join(p["data"], "logs")).write(category="system", action=f"Program rolled back to {snap['version']}", user=user, detail=note)
        print(f"Rolled back to program version {snap['version']}; {note}. (A backup of the data just before the rollback was saved too.)"); return
    if cmd0 in ("upgrade", "verify-admin"):
        user, pw = read_credentials(argv); ok, why = verify_admin(p["db"], p["data"], user, pw)
        audit.AuditLog(os.path.join(p["data"], "logs")).write(category="system", action=f"Upgrade check for {user}", user="(console)", detail=why, status=200 if ok else 403)
        if not ok: print(f"Refused: {why}. Only a portal admin can upgrade the portal."); sys.exit(1)
        if cmd0 == "verify-admin": print("Portal admin confirmed."); return
        os.environ["STUDENTDESK_NO_THREADS"] = "1"
        from studyportal.app import create_app
        app = create_app(p["db"])              # moves the data to StudentDesk once (38.0 R6), backs up, upgrades it (add-only, verified), makes the failsafe admin
        p = app.config["PATHS"]                # the folder the data is in now
        c2 = db.connect(p["db"]); print(f"Upgrade finished: data is now version {c2.execute('PRAGMA user_version').fetchone()[0]}, program version {config.VERSION}.")
        f = os.path.join(p["data"], "UPGRADE_ADMIN.txt")
        if os.path.exists(f): print("\n--- Temporary failsafe admin (keep private; delete it in Admin > Users once you've signed in) ---\n" + open(f).read())
        return
    if cmd0 == "data-folder":
        # python manage.py data-folder [--migrate]   (38.0 R6): where the data is, and the one-time move into the StudentDesk folder
        from studyportal import datafolder as _df, launcher
        print("Data folder:", config.DATA_DIR)
        if config.PENDING_MOVE:
            print(f"Waiting to be moved: {config.PENDING_MOVE[0]} -> {config.PENDING_MOVE[1]} (at the portal's next start, or now with --migrate).")
        st = _df.status(config.DATA_DIR)
        if st:
            print(f"Moved from {st['from']} on {st['at']}: {st['files']} files and {st['rows']} rows checked."
                  + ("" if not st["old_present"] else " The old folder is still there" + (", and it has changed since the move (an older version used it)." if st["old_changed"] else ", unchanged (a spare copy).")))
        if "--migrate" in argv and config.PENDING_MOVE:
            if os.name == "nt" and os.path.isfile(os.path.join(config.PENDING_MOVE[0], "machine.flag")) and not windows_admin():
                print("The data is installed for every Windows user: run this in PowerShell or CMD opened as administrator."); sys.exit(1)
            _, port0, scheme0, _ = launcher.settings()
            if launcher.answering(port0, scheme0):
                print("The portal is running. Stop it first (stop_portal.bat, or Stop-ScheduledTask as administrator), then try again. Nothing was changed."); sys.exit(1)
            msg, ok = config.move_data_folder(); print(msg)
            if ok:
                p = config.ensure_dirs(); c3 = db.connect(p["db"])
                try: db.notify(c3, msg, "/admin/health", audience="admin"); c3.commit()
                finally: c3.close()
                audit.AuditLog(os.path.join(p["data"], "logs")).write(category="system", action="Data folder moved to StudentDesk", user="(console)", detail=msg)
            sys.exit(0 if ok else 1)
        return
    db.init(p["db"]); con = db.connect(p["db"])
    s0 = db.get_settings(con, p["db"]); timekeeper.configure(s0.get("time_tz"), s0.get("ntp_offset") or 0, s0.get("ntp_apply") == "1")
    log = audit.AuditLog(os.path.join(p["data"], "logs"))
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "status":
        print("Data folder:", p["data"])
        for u in con.execute("SELECT username, role, active, locked_until, totp_enabled FROM users"):
            print(f"  {u['role']:8} {u['username']:20} {'active' if u['active'] else 'switched off'}{'  LOCKED until ' + u['locked_until'] if u['locked_until'] and u['locked_until'] > db.now() else ''}{'  2-step on' if u['totp_enabled'] else ''}")
        print("Active bans/blocks:", len(security.rules(con, "block")))
        ok, n, problem = log.verify(); print("Audit log:", f"{n} lines, intact" if ok else "PROBLEM: " + problem)
    elif cmd == "unban-all":
        n = con.execute("DELETE FROM ip_rules WHERE action = 'block'").rowcount; con.commit(); print(f"Removed {n} bans/blocks.")
        log.write(category="security", action="Console: removed all bans", user="(console)", detail=f"{n} rules")
    elif cmd == "unlock" and len(argv) > 2:
        n = con.execute("UPDATE users SET locked_until = NULL, failed_logins = 0 WHERE username = ?", (argv[2].lower(),)).rowcount; con.commit()
        print("Unlocked." if n else "No such user."); log.write(category="security", action="Console: unlocked account", user="(console)", detail=argv[2])
    elif cmd == "verify-logs":
        ok, n, problem = log.verify(); print(f"Checked {n} lines:", "intact." if ok else "PROBLEM: " + problem)
    elif cmd == "firewall-off":
        db.set_setting(con, "fw_enabled", "0", p["db"]); con.commit(); print("Portal firewall switched off. Restart the portal.")
        log.write(category="security", action="Console: firewall switched off", user="(console)")
    # --- recovery commands are deliberately not listed in the help text above
    elif cmd == "recovery-setup":
        u = input("Recovery username: ").strip()
        while True:
            pw = getpass.getpass("Recovery password (at least 12 characters): ")
            probs = security.password_problems(pw, u, 12)
            if probs: print("Please " + "; ".join(probs) + "."); continue
            if getpass.getpass("Same password again: ") != pw: print("They don't match."); continue
            break
        path = recovery.setup(p["data"], u, pw)
        s = db.get_settings(con, p["db"]); port = s.get("port", "5000"); scheme = "https" if s.get("https") == "1" else "http"
        print("\nRecovery account saved. Keep these private:")
        print(f"  Address (works only on this laptop, only after recovery-on): {scheme}://localhost:{port}/{path}")
        log.write(category="recovery", action="Recovery account set up", user="(console)")
    elif cmd == "recovery-on":
        if not recovery.config(p["data"]): print("Set it up first: manage.py recovery-setup"); return
        mins = int(argv[2]) if len(argv) > 2 and whole_number(argv[2]) else 15
        until = recovery.arm(p["data"], mins); c = recovery.config(p["data"]); s = db.get_settings(con, p["db"])
        print(f"Recovery is on until {until[11:16]}. Open {'https' if s.get('https') == '1' else 'http'}://localhost:{s.get('port', '5000')}/{c['path']} on this laptop.")
        log.write(category="recovery", action="Recovery switched on", user="(console)", detail=f"{mins} minutes")
    elif cmd == "god-mode":
        # run by godmode.ps1 / godmode.bat as a Windows administrator: fresh one-time credentials, a new secret address, a time limit
        import secrets as _s, string, webbrowser
        mins = int(argv[2]) if len(argv) > 2 and whole_number(argv[2]) else 20; mins = max(5, min(mins, 60))
        user = "god-" + _s.token_hex(3)
        alphabet = string.ascii_letters + string.digits + "-_!#%+"
        pw = "".join(_s.choice(alphabet) for _ in range(20)) + _s.choice("!#%+") + _s.choice(string.digits)
        path = recovery.setup(p["data"], user, pw); until = recovery.arm(p["data"], mins)
        s = db.get_settings(con, p["db"]); port = s.get("port", "5000"); scheme = "https" if s.get("https") == "1" else "http"
        url = f"{scheme}://localhost:{port}/{path}"
        log.write(category="recovery", action="God mode activated from the laptop", user="(console)", detail=f"{mins} minutes, user {user}")
        print("\nGOD MODE IS ON until " + until[11:16] + f" ({mins} minutes). These details work once, only on this laptop:\n")
        print(f"  Address : {url}\n  Username: {user}\n  Password: {pw}\n")
        print("Every action is recorded in the audit log and emailed to the admins. To end early: python manage.py recovery-off")
        if "--no-browser" not in argv:
            try: webbrowser.open(url)
            except Exception: pass
    elif cmd == "rekey-secrets":
        # run by install_autostart.ps1 after moving the data folder: re-protect saved secrets so the background task can read them
        n = 0
        s = db.get_settings(con, p["db"])
        for k in db.SECRET_KEYS:
            if s.get(k): db.set_setting(con, k, s[k], p["db"]); n += 1
        con.commit(); print(f"Re-protected {n} saved secrets for the machine-wide data folder.")
        log.write(category="security", action="Console: secrets re-protected", user="(console)", detail=str(n))
    elif cmd == "db-check":
        db.ensure_keys(con); r = db.check(con)
        print("Database check: " + ("everything is consistent." if r["ok"] else f"{len(r['problems'])} problem(s):"))
        for pr in r["problems"]: print("  - " + pr)
        print("  " + ", ".join(f"{k}: {v}" for k, v in r["stats"].items()))
    elif cmd == "backup-now":
        from studyportal import backup as _b
        path = _b.make_backup(p["data"], "before-upgrade"); print(f"Backup saved: {path}")
    elif cmd == "recovery-off":
        recovery.disarm(p["data"]); print("Recovery is off."); log.write(category="recovery", action="Recovery switched off", user="(console)")
    else:
        print(__doc__)
    con.close()

if __name__ == "__main__":
    main(sys.argv)
