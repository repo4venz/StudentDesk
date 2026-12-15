"""Version 4 pages: admin dashboard and users, time, text-message codes, free HTTPS certificates, and My account."""
import datetime, json, os, re, secrets, threading, time
from flask import g, request, session, redirect, url_for, render_template, flash, abort, Response
from .passwords import generate_password_hash, check_password_hash
from . import db, security, timekeeper, sms, acme, netsetup, backup


def start_background(db_path):
    """Checks the clock against the time servers every 6 hours and renews the HTTPS certificate when it has under 30 days left."""
    def clock():
        while True:
            try:
                con = db.connect(db_path); s = db.get_settings(con, db_path)
                if s.get("ntp_enabled") == "1": run_sync(con, s, db_path)
                con.close()
            except Exception as e:
                from . import problems
                problems.background(db.data_dir_of(db_path), "Checking the time against time servers", e, "TIME")
            time.sleep(6 * 3600)
    def renew():
        time.sleep(120)
        while True:
            try:
                con = db.connect(db_path); s = db.get_settings(con, db_path)
                if s.get("acme_auto") == "1" and s.get("acme_domain") and "letsencrypt" in (s.get("cert_file") or ""):
                    left = acme.days_left(s["cert_file"])
                    if left is not None and left < 30: run_issue(db_path, s)
                con.close()
            except Exception as e:
                from . import problems
                problems.background(db.data_dir_of(db_path), "Renewing the HTTPS certificate", e, "HTTPS")
            time.sleep(24 * 3600)
    threading.Thread(target=clock, daemon=True).start(); threading.Thread(target=renew, daemon=True).start()

def run_sync(con, s, db_path):
    servers = [x.strip() for x in (s.get("ntp_servers") or "").split(",") if x.strip()][:8]
    rep = timekeeper.sync(servers, port=int(s.get("ntp_port") or 123))
    if rep["ok"]:
        db.set_setting(con, "ntp_offset", f"{rep['offset']:.3f}", db_path)
        timekeeper.configure(s.get("time_tz"), rep["offset"], s.get("ntp_apply") == "1")
    db.set_setting(con, "ntp_last", timekeeper.now().isoformat(sep=" ") + (" ok" if rep["ok"] else " failed"), db_path)
    db.set_setting(con, "ntp_report", json.dumps(rep["rows"]), db_path); con.commit()
    return rep

ISSUING = {"busy": False}

def run_issue(db_path, s):
    """Gets a Let's Encrypt certificate in the background, writing progress to the settings so the page can show it."""
    if ISSUING["busy"]: return
    ISSUING["busy"] = True; lines = []
    con = db.connect(db_path)
    def log(msg):
        lines.append(f"{timekeeper.now():%H:%M:%S} {msg}"); db.set_setting(con, "acme_log", "\n".join(lines[-30:]), db_path); con.commit()
    try:
        directory = s.get("acme_directory") or (acme.LETSENCRYPT_STAGING if s.get("acme_staging") == "1" else acme.LETSENCRYPT)
        data_dir = db.data_dir_of(db_path)
        cf, kf = acme.issue(s["acme_domain"], s.get("acme_email", ""), os.path.join(data_dir, "certs"), method=s.get("acme_method", "dns"), directory=directory,
                            duckdns_token=s.get("duckdns_token", ""), port80=s.get("acme_port80") == "1", challenge_port=int(s.get("acme_challenge_port") or 80), log=log,
                            dns_wait=int(s.get("acme_dns_wait") or 40), poll_wait=float(s.get("acme_poll_wait") or 2))
        ok, info = netsetup.cert_info(cf, kf)
        if not ok: raise acme.AcmeError(info)
        db.set_setting(con, "cert_file", cf, db_path); db.set_setting(con, "key_file", kf, db_path); db.set_setting(con, "https", "1", db_path)
        db.set_setting(con, "acme_status", f"ok {timekeeper.now():%Y-%m-%d %H:%M}: {info}" + (" (TEST certificate: browsers won't trust it; untick 'test certificate' for a real one)" if s.get("acme_staging") == "1" else ""), db_path)
        db.notify(con, "A new HTTPS certificate was saved. Restart the portal to use it.", "/admin/certs", audience="admin"); log("Done. Restart the portal to use it.")
    except Exception as e:
        from . import friendly, problems
        plain = str(e) if isinstance(e, acme.AcmeError) else friendly.why(e, "Let's Encrypt")
        db.set_setting(con, "acme_status", f"failed {timekeeper.now():%Y-%m-%d %H:%M}: {plain}", db_path); log(f"Stopped: {e}")
        try: rep = problems.write(db.data_dir_of(db_path), "Getting an HTTPS certificate failed", friendly.details(e), user="(admin)", told=plain, kind="operation", area="HTTPS")
        except Exception: rep = ""
        db.notify(con, "Getting an HTTPS certificate didn't work. Admin > HTTPS certificates shows the steps it got through" + (f"; the details are in Admin > Error log ({rep})." if rep else "."), "/admin/certs", audience="admin")
    finally:
        con.commit(); con.close(); ISSUING["busy"] = False

def temp_password():
    """A strong one-time password: shown once to whoever reset it; the person must change it at the next sign-in."""
    import secrets as _s
    words = ["Maple", "River", "Cobalt", "Falcon", "Harbor", "Lantern", "Meadow", "Orbit", "Pepper", "Quartz", "Saffron", "Timber", "Velvet", "Willow", "Zephyr", "Ember"]
    return f"{_s.choice(words)}-{_s.choice(words)}-{_s.randbelow(90) + 10}{_s.choice('!#%+?')}"

EMAIL_RE = r"[^@\s]+@[^@\s]+\.[^@\s]+"

def mailer_configured(s):
    from .mailer import configured
    return configured(s)
USER_TYPES = {"admin": [("admin", "Administrator: settings, security and accounts"), ("auditor", "Auditor: read-only security, audit log and users")],
              "parent": [("guardian", "Parent or guardian: full access to their own children"), ("viewer", "Relative: view only (progress and timetable)")],
              "student": [("student", "Student: their own work only")]}


def register(app, h):
    login_required, log, setv, audit_event, caps = h["login_required"], h["log"], h["setv"], h["audit_event"], h["caps"]
    DBP = app.config["DB_PATH"]
    if not app.config.get("TESTING_NO_THREADS") and os.environ.get("STUDYDESK_NO_THREADS") != "1":
        start_background(DBP)

    def save(key, value, label=None):
        if str(g.settings.get(key)) != str(value):
            setv(key, value); audit_event("settings", f"Changed {label or key}", "changed" if any(w in key for w in ("token", "secret", "key", "password")) else f"{g.settings.get(key)} -> {value}")

    def admin_count(exclude=None):
        return g.con.execute("SELECT COUNT(*) FROM users WHERE active = 1 AND (role = 'admin' OR (role = 'parent' AND admin_rights = 1)) AND id != ?", (exclude or -1,)).fetchone()[0]

    # ------------------------------------------------------------------ admin dashboard
    @app.route("/admin")
    @login_required("audit")
    def admin_home():
        counts = {r["role"]: r["n"] for r in g.con.execute("SELECT role, COUNT(*) AS n FROM users WHERE active = 1 GROUP BY role")}
        no2fa = g.con.execute("SELECT username, role FROM users WHERE active = 1 AND totp_enabled = 0 AND role != 'student' ORDER BY role").fetchall()
        unlinked = g.con.execute("SELECT name FROM users u WHERE role = 'student' AND active = 1 AND NOT EXISTS (SELECT 1 FROM parent_links l WHERE l.student_id = u.id)").fetchall()
        since = (timekeeper.now() - datetime.timedelta(hours=24)).isoformat(sep=" ")
        fails = g.con.execute("SELECT COUNT(*) FROM login_attempts WHERE ok = 0 AND ts >= ?", (since,)).fetchone()[0]
        s = g.settings; left = acme.days_left(s.get("cert_file")) if s.get("https") == "1" and s.get("cert_file") else None
        notes = g.con.execute("SELECT * FROM notifications WHERE audience IN ('admin', 'all') AND student_id IS NULL ORDER BY id DESC LIMIT 8").fetchall()
        return render_template("admin_home.html", counts=counts, no2fa=no2fa, unlinked=unlinked, fails=fails, bans=len(security.rules(g.con, "block")), cert_left=left,
                               backups=backup.list_backups(app.config["PATHS"]["data"])[:1], notes=notes, now=timekeeper.now())

    # ------------------------------------------------------------------ users: create, reset, switch off, rights, links
    @app.route("/admin/users", methods=["GET", "POST"])
    @login_required("audit")
    def admin_users():
        if request.method == "POST":
            f = request.form; act = f.get("act"); uid = f.get("uid", type=int)
            u = g.con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone() if uid else None
            god = g.user["role"] == "god"
            if "admin" not in caps(g.user): audit_event("security", "Refused: read-only account", act or "", 403); abort(403)
            def admin_capable(x): return x["role"] == "admin" or (x["role"] == "parent" and x["admin_rights"])
            if u is not None and act == "delete" and u["auto_created"] == "upgrade" and f.get("confirm", "").strip().lower() == u["username"]:
                g.con.execute("DELETE FROM sessions WHERE user_id = ?", (u["id"],)); g.con.execute("DELETE FROM users WHERE id = ?", (u["id"],))
                try: os.remove(os.path.join(app.config["PATHS"]["data"], "UPGRADE_ADMIN.txt"))
                except OSError: pass
                log("Deleted the upgrade failsafe admin", u["username"]); flash(f"Deleted the temporary admin {u['username']}.", "ok"); return redirect(url_for("admin_users"))
            if u is not None and (admin_capable(u) or act == "rights") and not god:
                audit_event("security", "Refused: admin accounts are managed in god mode only", f"{act} {u['username']}", 403)
                flash("Admin accounts (and admin rights) can only be changed by the super admin in god mode. Change your own details under My account.", "error")
                return redirect(url_for("admin_users") + f"#u{uid}")
            if act == "notify_pref":
                h["setv"]("notify_account_changes", "1" if f.get("on") else "0"); flash("Saved.", "ok"); return redirect(url_for("admin_users"))
            if act == "create":
                role = f.get("role"); name = f.get("name", "").strip(); un = f.get("username", "").strip().lower(); pw = f.get("password", "")
                utype = f.get("user_type") or {"admin": "admin", "parent": "guardian", "student": "student"}.get(role)
                if utype not in [t for t, _ in USER_TYPES.get(role, [])]: flash("Choose a user type that fits the role.", "error"); return redirect(url_for("admin_users"))
                probs = security.password_problems(pw, un, 8 if role == "student" else 10)
                if role == "admin" and not god: flash("Only the super admin (god mode) can create admin accounts.", "error")
                elif role not in ("admin", "parent", "student"): flash("Choose admin, parent or student.", "error")
                elif not re.fullmatch(EMAIL_RE, f.get("email", "").strip()): flash("Every account needs an email address (for notifications and sign-in codes).", "error")
                elif not f.get("description", "").strip(): flash("Give a short description, e.g. 'Mother' or 'Year 8 student'.", "error")
                elif not re.fullmatch(r"[a-z0-9._-]{3,30}", un): flash("Usernames use 3 to 30 letters, numbers, dots, dashes or underscores.", "error")
                elif g.con.execute("SELECT 1 FROM users WHERE username = ?", (un,)).fetchone(): flash("That username is already taken.", "error")
                elif probs: flash("For the password, please " + "; ".join(probs) + ".", "error")
                else:
                    new = g.con.execute("INSERT INTO users(username, name, role, pw_hash, created_at, pw_changed_at, must_change_pw, email, phone, description, user_type) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                        (un, name or un, role, generate_password_hash(pw), db.now(), db.now(), 1 if f.get("must_change") else 0, f.get("email", "").strip(), f.get("phone", "").strip(),
                                         f.get("description", "").strip()[:120], utype)).lastrowid
                    for pid in f.getlist("link_parent") if role == "student" else []:
                        g.con.execute("INSERT OR IGNORE INTO parent_links(parent_id, student_id, created_at) VALUES (?,?,?)", (int(pid), new, db.now()))
                    log("Created account", f"{role} {un}")
                    nu = g.con.execute("SELECT * FROM users WHERE id = ?", (new,)).fetchone()
                    if app.config["SEND_ACTIVATION"](nu):            # the portal's email works: they activate with a link and code, then choose their own password
                        g.con.execute("UPDATE users SET must_change_pw = 0 WHERE id = ?", (new,))
                        flash(f"Created the {role} account '{un}'. An activation email with a link and a one-time code went to {nu['email']}. "
                              "They can't sign in until they activate it and choose their own password.", "ok")
                    else:                                             # no portal email: share the username and password yourself; they change it at the first sign-in
                        g.con.execute("UPDATE users SET must_change_pw = 1 WHERE id = ?", (new,))
                        flash(f"Created the {role} account '{un}'. The portal's email isn't set up, so give them the username and password yourself through a safe channel "
                              "(in person or by phone). At the first sign-in they must type that password again and choose their own.", "ok")
            elif u is None: abort(404)
            elif act == "details":
                if not re.fullmatch(EMAIL_RE, f.get("email", "").strip()) or not f.get("description", "").strip():
                    flash("Every account needs an email address and a description.", "error"); return redirect(url_for("admin_users") + f"#u{uid}")
                g.con.execute("UPDATE users SET name = ?, email = ?, phone = ?, description = ? WHERE id = ?", (f.get("name", "").strip() or u["name"], f.get("email", "").strip(), f.get("phone", "").strip(), f.get("description", "").strip()[:120], u["id"]))
                if u["role"] == "student" and re.fullmatch(r"[\w ]{1,20}", f.get("year", "").strip()): g.con.execute("UPDATE users SET year = ? WHERE id = ?", (f["year"].strip(), u["id"]))
                log("Updated account details", u["username"]); flash("Saved.", "ok")
            elif act == "reset":
                temp = bool(f.get("temp")); pw = temp_password() if temp else f.get("password", ""); probs = security.password_problems(pw, u["username"], 8 if u["role"] == "student" else 10)
                if probs: flash("For the new password, please " + "; ".join(probs) + ".", "error")
                else:
                    g.con.execute("UPDATE users SET pw_hash = ?, session_version = session_version + 1, must_change_pw = ?, failed_logins = 0, locked_until = NULL, pw_changed_at = ? WHERE id = ?",
                                  (generate_password_hash(pw), 1 if f.get("must_change") else 0, db.now(), u["id"]))
                    g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (u["id"],)); log("Reset password", u["username"] + (" (temporary)" if temp else ""))
                    if temp: g.con.execute("UPDATE users SET must_change_pw = 1 WHERE id = ?", (u["id"],))
                    if temp: g.reveal_once = {"username": u["username"], "name": u["name"], "password": pw}
                    else: flash(f"New password set for {u['username']}; they were signed out everywhere.", "ok")
                    if (u["email"] or "").strip() and mailer_configured(g.settings):
                        from . import mailer
                        mailer.send_in_background(g.settings, u["email"], "Your password was reset", f"Hello {u['name']},\n\n{g.user['name']} reset your password for {g.settings.get('portal_name', 'Student Desk')}. "
                                                  "Use the new password you were given, or sign in with a code sent to this email address.\nIf you didn't expect this, tell an adult or the admin.")
            elif act == "toggle":
                if u["active"] and u["id"] == g.user["id"]: flash("You can't switch off your own account.", "error")
                elif u["active"] and u["role"] != "student" and admin_count(exclude=u["id"]) == 0 and (u["role"] == "admin" or u["admin_rights"]): flash("This is the last admin account, so it stays on.", "error")
                else:
                    g.con.execute("UPDATE users SET active = 1 - active WHERE id = ?", (u["id"],)); g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (u["id"],))
                    log("Switched account " + ("off" if u["active"] else "on"), u["username"]); flash(f"{u['username']} is now {'switched off' if u['active'] else 'switched on'}.", "ok")
            elif act == "unlock":
                g.con.execute("UPDATE users SET locked_until = NULL, failed_logins = 0 WHERE id = ?", (u["id"],)); log("Unlocked account", u["username"]); flash("Unlocked.", "ok")
            elif act == "username":
                new = f.get("new_username", "").strip().lower()
                if not re.fullmatch(r"[a-z0-9._-]{3,30}", new): flash("Usernames use 3 to 30 letters, numbers, dots, dashes or underscores.", "error")
                elif g.con.execute("SELECT 1 FROM users WHERE username = ? AND id != ?", (new, u["id"])).fetchone(): flash("That username is already taken.", "error")
                else:
                    g.con.execute("UPDATE users SET username = ? WHERE id = ?", (new, u["id"])); g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (u["id"],))
                    log("Changed a username", f"{u['username']} -> {new}"); h["alert"]("security_change", f"username '{u['username']}' changed to '{new}'", "A username was changed on Admin > Users.")
                    flash(f"{u['name']} now signs in as '{new}'.", "ok")
            elif act == "type":
                ut = f.get("user_type")
                if ut not in [t for t, _ in USER_TYPES.get(u["role"], [])]: flash("Choose a user type that fits the role.", "error")
                else: g.con.execute("UPDATE users SET user_type = ? WHERE id = ?", (ut, u["id"])); g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (u["id"],)); log("Changed a user type", f"{u['username']}: {ut}"); flash("User type saved; they were signed out so it takes effect.", "ok")
            elif act == "unblock":
                g.con.execute("UPDATE users SET blocked = 0, blocked_reason = NULL, failed_logins = 0, locked_until = NULL WHERE id = ?", (u["id"],))
                log("Unblocked account", u["username"]); audit_event("security", "Admin unblocked account", u["username"]); flash(f"{u['username']} is unblocked.", "ok")
            elif act == "no2fa":
                g.con.execute("UPDATE users SET totp_enabled = 0, totp_secret = NULL, recovery_codes = NULL, sms_enabled = 0 WHERE id = ?", (u["id"],))
                log("Turned off 2-step sign-in for an account", u["username"]); flash(f"2-step sign-in turned off for {u['username']}. They should set it up again on their new phone.", "ok")
            elif act == "signout":
                g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (u["id"],)); log("Signed account out everywhere", u["username"]); flash("Signed out everywhere.", "ok")
            elif act == "rights" and u["role"] == "parent":
                if u["admin_rights"] and admin_count(exclude=u["id"]) == 0: flash("This is the last admin, so admin rights stay on.", "error")
                else:
                    g.con.execute("UPDATE users SET admin_rights = 1 - admin_rights WHERE id = ?", (u["id"],)); log(("Removed" if u["admin_rights"] else "Gave") + " admin rights", u["username"])
                    h["alert"]("security_change", f"admin rights {'removed from' if u['admin_rights'] else 'given to'} '{u['username']}'", "Admin rights were changed on Admin > Users."); flash("Admin rights updated.", "ok")
            elif act == "links" and u["role"] == "parent":
                want = {int(x) for x in f.getlist("child")}; have = {r[0] for r in g.con.execute("SELECT student_id FROM parent_links WHERE parent_id = ?", (u["id"],))}
                for sid in want - have: g.con.execute("INSERT OR IGNORE INTO parent_links(parent_id, student_id, created_at) VALUES (?,?,?)", (u["id"], sid, db.now()))
                for sid in have - want: g.con.execute("DELETE FROM parent_links WHERE parent_id = ? AND student_id = ?", (u["id"], sid))
                log("Changed linked children", f"{u['username']}: +{len(want - have)} -{len(have - want)}"); flash(f"Linked children saved for {u['name']}.", "ok")
            elif act == "delete":
                if f.get("confirm", "").strip().lower() != u["username"]: flash(f"To delete, type the username '{u['username']}' exactly.", "error")
                elif u["id"] == g.user["id"]: flash("You can't delete your own account.", "error")
                elif u["role"] != "student" and (u["role"] == "admin" or u["admin_rights"]) and admin_count(exclude=u["id"]) == 0: flash("This is the last admin account, so it can't be deleted.", "error")
                else:
                    h["safety_backup"]("before-delete")
                    if u["role"] == "student": g.con.execute("DELETE FROM attempts WHERE student_id = ?", (u["id"],))
                    g.con.execute("DELETE FROM sessions WHERE user_id = ?", (u["id"],)); g.con.execute("DELETE FROM users WHERE id = ?", (u["id"],))
                    log("Deleted account", f"{u['role']} {u['username']}"); flash(f"Deleted {u['username']}. A backup was saved first.", "ok")
            if not g.get("reveal_once"): return redirect(url_for("admin_users") + (f"#u{uid}" if uid else ""))
        users = g.con.execute("SELECT * FROM users ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'parent' THEN 1 ELSE 2 END, name").fetchall()
        links = {}
        for r in g.con.execute("SELECT parent_id, student_id FROM parent_links"): links.setdefault(r["parent_id"], set()).add(r["student_id"])
        parents_of = {}
        for p, kids in links.items():
            for k in kids: parents_of.setdefault(k, []).append(p)
        names = {u["id"]: u["name"] for u in users}
        link_txt = {p: ", ".join(sorted(names[k] for k in kids if k in names)) for p, kids in links.items()}
        parent_txt = {k: ", ".join(sorted(names[p] for p in ps if p in names)) for k, ps in parents_of.items()}
        return render_template("admin_users.html", user_types=USER_TYPES, read_only="admin" not in caps(g.user), users=users, links=links, parents_of=parents_of, names=names, link_txt=link_txt, parent_txt=parent_txt, students=[u for u in users if u["role"] == "student"],
                               parents=[u for u in users if u["role"] == "parent"], now=db.now(), reveal=g.get("reveal_once"), home_choices=__import__("studyportal.v36", fromlist=["HOME_CHOICES"]).HOME_CHOICES,
                               home_default=__import__("studyportal.v36", fromlist=["portal_home_policy"]).portal_home_policy(g.settings), mail_ok=mailer_configured(g.settings))

    # ------------------------------------------------------------------ time: zones and time servers
    @app.route("/admin/time", methods=["GET", "POST"])
    @login_required("time")
    def admin_time():
        if request.method == "POST":
            f = request.form
            if f.get("act") == "sync":
                rep = run_sync(g.con, db.get_settings(g.con, DBP), DBP); log("Checked the clock against time servers", "ok" if rep["ok"] else "failed")
                flash(f"Checked: the laptop's clock is {abs(rep['offset']):.2f} seconds {'behind' if rep['offset'] > 0 else 'ahead'}." if rep["ok"] else "No time server answered. Check the internet connection and server names.", "ok" if rep["ok"] else "error")
            else:
                tz = (f.get("time_tz") or (f.get("tz_custom") if f.get("tz_sel") == "__custom" else f.get("tz_sel")) or "").strip()
                extra = [z.strip() for z in (f.get("time_extra_zones") or "").split(",") if z.strip()] + [z for z in f.getlist("extra") if z] + [z.strip() for z in f.get("extra_custom", "").split(",") if z.strip()]
                if f.get("srv") or f.get("srv_custom"):
                    f = f.copy(); f["ntp_servers"] = ", ".join(list(dict.fromkeys(f.getlist("srv") + [x.strip() for x in f.get("srv_custom", "").split(",") if x.strip()])))
                bad = [z for z in [tz] + extra if not timekeeper.valid_zone(z)]
                servers = [x.strip() for x in f.get("ntp_servers", "").split(",") if x.strip()]
                if bad: flash("Unknown time zone: " + ", ".join(bad) + ". Use names like Europe/London or Asia/Kolkata.", "error")
                elif not servers or any(not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", x) for x in servers): flash("List one or more time servers, separated by commas.", "error")
                else:
                    save("time_tz", tz, "portal time zone"); save("time_extra_zones", ", ".join(extra), "extra clocks"); save("ntp_servers", ", ".join(servers[:8]), "time servers")
                    save("ntp_enabled", "1" if f.get("ntp_enabled") else "0"); save("ntp_apply", "1" if f.get("ntp_apply") else "0")
                    timekeeper.configure(tz, float(g.settings.get("ntp_offset") or 0), bool(f.get("ntp_apply")))
                    flash("Time settings saved.", "ok")
            return redirect(url_for("admin_time"))
        s = g.settings; rows = json.loads(s.get("ntp_report") or "[]")
        sysnow = datetime.datetime.now().replace(microsecond=0)
        clocks = [(z, timekeeper.clock_in(z)) for z in [s.get("time_tz")] + [x.strip() for x in s.get("time_extra_zones", "").split(",") if x.strip()]]
        servers = " ".join(x.strip() for x in s.get("ntp_servers", "").split(",") if x.strip())
        chosen = [x.strip() for x in s.get("ntp_servers", "").split(",") if x.strip()]; known = {x for x, _ in timekeeper.FREE_SERVERS}
        extra_now = [x.strip() for x in s.get("time_extra_zones", "").split(",") if x.strip()]
        return render_template("admin_time.html", rows=rows, portal_now=timekeeper.now(), sysnow=sysnow, zone_clocks=[c for c in clocks if c[1]], zones=timekeeper.all_zones(), servers=servers,
                               free=timekeeper.FREE_SERVERS, chosen=chosen, custom_servers=", ".join(x for x in chosen if x not in known), extra_now=extra_now, tech="admin" in caps(g.user))

    # ------------------------------------------------------------------ text-message codes (optional)
    @app.route("/admin/sms", methods=["GET", "POST"])
    @login_required("admin")
    def admin_sms():
        if request.method == "POST":
            f = request.form
            if f.get("act") == "test":
                to = (g.user["phone"] or "") if g.user["role"] != "god" else ""
                ok, info = sms.send(db.get_settings(g.con, DBP), to, f"{g.settings.get('portal_name')}: test message.") if to else (False, "Add your mobile number under My account first.")
                flash(info, "ok" if ok else "error")
            else:
                save("sms_enabled", "1" if f.get("sms_enabled") else "0", "text-message codes"); save("sms_provider", f.get("sms_provider", "twilio"))
                for k in ("sms_twilio_sid", "sms_twilio_from", "sms_webhook_url"): save(k, f.get(k, "").strip())
                for k in ("sms_twilio_token", "sms_webhook_secret"):
                    if f.get(k): save(k, f[k].strip())
                if f.get("sms_webhook_url") and not f["sms_webhook_url"].startswith("https://"): flash("The gateway address should start with https://", "error")
                flash("Text-message settings saved.", "ok")
            return redirect(url_for("admin_sms"))
        return render_template("admin_sms.html", providers=sms.PROVIDERS)

    # ------------------------------------------------------------------ free HTTPS certificates (Let's Encrypt)
    @app.route("/admin/certs", methods=["GET", "POST"])
    @login_required("admin")
    def admin_certs():
        if request.method == "POST":
            f = request.form; dom = f.get("acme_domain", "").strip().lower()
            if not re.fullmatch(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", dom) or dom.endswith((".local", ".home.arpa", ".lan")):
                flash("Use a public domain name (for example yourname.duckdns.org). Names ending .local, .lan or .home.arpa can't get public certificates.", "error")
            else:
                save("acme_domain", dom, "certificate domain"); save("acme_email", f.get("acme_email", "").strip()); save("acme_method", "http" if f.get("acme_method") == "http" else "dns")
                save("acme_staging", "1" if f.get("acme_staging") else "0"); save("acme_port80", "1" if f.get("acme_port80") else "0"); save("acme_auto", "1" if f.get("acme_auto") else "0")
                if f.get("act") == "issue":
                    s = db.get_settings(g.con, DBP)
                    if s["acme_method"] == "dns" and not (s.get("duckdns_token") and dom.endswith(".duckdns.org")):
                        flash("The DuckDNS check needs a .duckdns.org domain and its token (Settings > Network and internet).", "error")
                    elif ISSUING["busy"]: flash("A certificate request is already running.", "error")
                    else:
                        log("Requested an HTTPS certificate", dom); g.con.commit()      # save first, so the request below can write its progress
                        if request.form.get("wait") == "1": run_issue(DBP, s)
                        else: threading.Thread(target=run_issue, args=(DBP, s), daemon=True).start()
                        flash("Getting the certificate. This page updates by itself; it usually takes one to two minutes.", "ok")
                else: flash("Saved.", "ok")
            return redirect(url_for("admin_certs"))
        s = g.settings; ok, info = netsetup.cert_info(s.get("cert_file"), s.get("key_file"))
        return render_template("admin_certs.html", busy=ISSUING["busy"], cert_ok=ok, cert_info=info, left=acme.days_left(s.get("cert_file")) if ok else None,
                               suggest=s.get("acme_domain") or s.get("duckdns_domain") or s.get("public_host") or "")

    @app.route("/.well-known/acme-challenge/<token>")
    def acme_challenge(token):
        val = acme.CHALLENGES.get(token)
        if not val: abort(404)
        return Response(val, mimetype="text/plain")

    # ------------------------------------------------------------------ My account (everyone)
    @app.route("/account", methods=["GET", "POST"])
    @login_required()
    def account():
        if g.user["role"] == "god": return redirect(url_for("admin_home"))
        u = g.user
        if request.method == "POST":
            f = request.form; act = f.get("act")
            if act == "details":
                tz = (f.get("tz_custom") if f.get("tz") == "__custom" else f.get("tz", "")).strip()
                if tz and not timekeeper.valid_zone(tz): flash("Unknown time zone.", "error")
                elif not re.fullmatch(EMAIL_RE, f.get("email", "").strip()): flash("Please enter a valid email address.", "error")
                elif not f.get("description", "").strip(): flash("Please add a short description of yourself, e.g. 'Year 7 student' or 'Mother'.", "error")
                else:
                    g.con.execute("UPDATE users SET email = ?, tz = ?, description = ? WHERE id = ?", (f.get("email", "").strip(), tz or None, f.get("description", "").strip()[:120], u["id"]))
                    log("Updated my account"); flash("Saved.", "ok")
            elif act == "phone_start" and u["role"] in ("parent", "admin"):
                phone = re.sub(r"[^\d+]", "", f.get("phone", ""))
                if not re.fullmatch(r"\+\d{8,15}", phone): flash("Enter the number in international form, e.g. +447700900123.", "error")
                else:
                    code = f"{secrets.randbelow(1000000):06d}"; ok, info = sms.send(g.settings, phone, f"{g.settings.get('portal_name')}: your code to confirm this number is {code}.")
                    if ok: session["phone_check"] = {"phone": phone, "code": security.hash_token(code), "t": time.time()}; flash(f"Code sent to {sms.mask(phone)}.", "ok")
                    else: flash(info, "error")
            elif act == "phone_confirm":
                pc = session.get("phone_check")
                if pc and time.time() - pc["t"] < 600 and secrets.compare_digest(security.hash_token(f.get("code", "").strip()), pc["code"]):
                    g.con.execute("UPDATE users SET phone = ?, sms_enabled = 1 WHERE id = ?", (pc["phone"], u["id"])); session.pop("phone_check", None)
                    log("Turned on text-message codes"); flash("Number confirmed. At home, you can now sign in with a code sent by text message.", "ok")
                else: flash("That code isn't right or has expired.", "error")
            elif act == "sms_off":
                g.con.execute("UPDATE users SET sms_enabled = 0 WHERE id = ?", (u["id"],)); log("Turned off text-message codes"); flash("Text-message codes are off.", "ok")
            return redirect(url_for("account"))
        from . import otp
        return render_template("account.html", zones=timekeeper.all_zones(), phone_check=session.get("phone_check"), masked=sms.mask(u["phone"] or ""),
                               channels=[(c, otp.CHANNELS[c]) for c in otp.enabled(g.settings)], code_check=session.get("code_check"), my_code=(otp.CHANNELS.get(u["otp_channel"], ("",))[0], otp.mask(u["otp_channel"], u["otp_target"])) if u["otp_channel"] else None)
