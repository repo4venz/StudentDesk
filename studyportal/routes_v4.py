"""Version 4 pages: admin dashboard and users, time, text-message codes, free HTTPS certificates, and My account."""
import datetime, json, os, re, secrets, threading, time
from flask import g, request, session, redirect, url_for, render_template, flash, abort, Response
from .passwords import generate_password_hash, check_password_hash
from . import db, security, timekeeper, sms, acme, netsetup, backup, config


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
        """HTTPS work (D3, D4): twice a day, renews the home certificate (private CA) and Let's Encrypt certificates 30 days ahead, applies them
        without a restart, and warns admins about certificates it can't renew (studyportal/certops.py)."""
        time.sleep(120)
        while True:
            try:
                from . import certops
                certops.maintenance(db_path, run_issue=run_issue)
            except Exception as e:
                from . import problems
                problems.background(db.data_dir_of(db_path), "Renewing the HTTPS certificate", e, "HTTPS")
            time.sleep(12 * 3600)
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
        from . import certops, tlsconf
        cport = int(s.get("acme_challenge_port") or s.get("internet_http_port") or 80)
        own = s.get("acme_port80") == "1" and not tlsconf.serving(cport)      # HTTPS work (D8): the internet HTTP listener answers the check when it runs
        if s.get("acme_method") == "http" and s.get("acme_port80") == "1" and not own: log(f"The portal's own listener on port {cport} answers the check")
        cf, kf = acme.issue(s["acme_domain"], s.get("acme_email", ""), os.path.join(data_dir, "certs"), method=s.get("acme_method", "dns"), directory=directory,
                            duckdns_token=s.get("duckdns_token", ""), port80=own, challenge_port=cport, log=log,
                            dns_wait=int(s.get("acme_dns_wait") or 40), poll_wait=float(s.get("acme_poll_wait") or 2), cf_token=s.get("cf_dns_token", ""))
        ok, info = netsetup.cert_info(cf, kf)
        if not ok: raise acme.AcmeError(info)
        where, res = certops.after_issue(con, db_path, db.get_settings(con, db_path), cf, kf)
        live = any(r == "reloaded" for r in res.values())
        db.set_setting(con, "acme_status", f"ok {timekeeper.now():%Y-%m-%d %H:%M}: {info}" + (" (TEST certificate: browsers won't trust it; untick 'test certificate' for a real one)" if s.get("acme_staging") == "1" else ""), db_path)
        tail = "It's in use now (no restart needed)." if live else "Restart the portal to use it."
        db.notify(con, f"A new HTTPS certificate from Let's Encrypt was saved for {s['acme_domain']}. {tail}", "/admin/certs", audience="admin"); log("Done. " + tail)
    except Exception as e:
        from . import friendly, problems
        plain = str(e) if isinstance(e, acme.AcmeError) else friendly.why(e, "Let's Encrypt")
        db.set_setting(con, "acme_status", f"failed {timekeeper.now():%Y-%m-%d %H:%M}: {plain}", db_path); log(f"Stopped: {e}")
        try:
            from . import certops
            certops.audit(db_path, "Getting a Let's Encrypt certificate failed", plain)
        except Exception: pass
        try: rep = problems.write(db.data_dir_of(db_path), "Getting an HTTPS certificate failed", friendly.details(e), user="(admin)", told=plain, kind="operation", area="HTTPS")
        except Exception: rep = ""
        db.notify(con, "Getting an HTTPS certificate didn't work. Admin > HTTPS certificates shows the steps it got through" + (f"; the details are in Admin > Error log ({rep})." if rep else "."), "/admin/certs", audience="admin")
    finally:
        con.commit(); con.close(); ISSUING["busy"] = False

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
    if not app.config.get("TESTING_NO_THREADS") and config.env("NO_THREADS") != "1":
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
        from . import tlsconf as _tl
        inet_left = acme.days_left(s.get("internet_cert_file")) if _tl.direct_on(s) or (_tl.tunnel_on(s) and s.get("tunnel_https") == "1") else None
        notes = g.con.execute("SELECT * FROM notifications WHERE audience IN ('admin', 'all') AND student_id IS NULL ORDER BY id DESC LIMIT 8").fetchall()
        return render_template("admin_home.html", counts=counts, no2fa=no2fa, unlinked=unlinked, fails=fails, bans=len(security.rules(g.con, "block")), cert_left=left, inet_left=inet_left,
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
                fits = [t for t, _ in USER_TYPES.get(role, [])]
                if utype not in fits and len(fits) == 1: utype = fits[0]           # SD-011: a role with one fitting type (student) just uses it
                draft = {k: f.get(k, "").strip()[:120] for k in ("role", "user_type", "name", "username", "email", "description", "phone")}
                draft.update(link_parent=f.getlist("link_parent"), must_change=bool(f.get("must_change")))   # SD-011: a refused form keeps what was typed (never the password)
                if utype not in fits: flash("Choose a user type that fits the role.", "error"); session["create_draft"] = draft; return redirect(url_for("admin_users") + "#add")
                probs = security.password_problems(pw, un, 8 if role == "student" else 10)
                err = None
                if role == "admin" and not god: err = "Only the super admin (god mode) can create admin accounts."
                elif role not in ("admin", "parent", "student"): err = "Choose admin, parent or student."
                elif not re.fullmatch(EMAIL_RE, f.get("email", "").strip()): err = "Every account needs an email address (for notifications and sign-in codes)."
                elif not f.get("description", "").strip(): err = "Give a short description, e.g. 'Mother' or 'Year 8 student'."
                elif not re.fullmatch(r"[a-z0-9._-]{3,30}", un): err = "Usernames use 3 to 30 letters, numbers, dots, dashes or underscores."
                elif g.con.execute("SELECT 1 FROM users WHERE username = ?", (un,)).fetchone(): err = "That username is already taken."
                elif probs: err = "For the password, please " + "; ".join(probs) + "."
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
                    else:                                             # no portal email: share the username and password yourself (version 37: the checkbox decides the forced change)
                        flash(f"Created the {role} account '{un}'. The portal's email isn't set up, so give them the username and password yourself through a safe channel "
                              "(in person or by phone)." + (" At the first sign-in they'll be asked to choose their own." if f.get("must_change") else
                                                            " They can keep using it: you didn't ask them to choose their own."), "ok")
                if err: flash(err, "error"); session["create_draft"] = draft; return redirect(url_for("admin_users") + "#add")
            elif u is None: abort(404)
            elif act == "details":
                if not re.fullmatch(EMAIL_RE, f.get("email", "").strip()) or not f.get("description", "").strip():
                    flash("Every account needs an email address and a description.", "error"); return redirect(url_for("admin_users") + f"#u{uid}")
                g.con.execute("UPDATE users SET name = ?, email = ?, phone = ?, description = ? WHERE id = ?", (f.get("name", "").strip() or u["name"], f.get("email", "").strip(), f.get("phone", "").strip(), f.get("description", "").strip()[:120], u["id"]))
                if u["role"] == "student" and re.fullmatch(r"[\w ]{1,20}", f.get("year", "").strip()): g.con.execute("UPDATE users SET year = ? WHERE id = ?", (f["year"].strip(), u["id"]))
                log("Updated account details", u["username"]); flash("Saved.", "ok")
            elif act == "reset":
                # Version 37: 'temp' (the "Set a random password" button) makes a random password that nobody ever sees; otherwise the typed one is used.
                # Either way the person is emailed a link and a one-time code (never the password) to choose their own: see routes_v37.assign_password.
                ok, msg = app.config["ASSIGN_PASSWORD"](u, bool(f.get("temp")), f.get("password", ""), bool(f.get("must_change")), 8 if u["role"] == "student" else 10)
                flash(msg, "ok" if ok else "error")
            elif act == "toggle":
                if u["active"] and u["id"] == g.user["id"]: flash("You can't switch off your own account.", "error")
                elif u["active"] and u["role"] != "student" and admin_count(exclude=u["id"]) == 0 and (u["role"] == "admin" or u["admin_rights"]): flash("This is the last admin account, so it stays on.", "error")
                else:
                    g.con.execute("UPDATE users SET active = 1 - active WHERE id = ?", (u["id"],)); g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (u["id"],))
                    log("Switched account " + ("off" if u["active"] else "on"), u["username"]); flash(f"{u['username']} is now {'switched off' if u['active'] else 'switched on'}.", "ok")
            elif act == "access":                       # 38.0: who may use the portal from the internet (D38-10)
                m = f.get("access_mode")
                if m not in ("home", "internet"): flash("Choose home network only, or home and internet.", "error")
                else:
                    g.con.execute("UPDATE users SET access_mode = ? WHERE id = ?", (m, u["id"]))
                    log("Changed an access mode", f"{u['username']}: {m}"); audit_event("security", "Access mode changed", f"{u['username']}: {m}")
                    flash(f"{u['name']} can now use the portal " + ("on the home network only." if m == "home" else "at home and from the internet (with 2-step sign-in).") , "ok")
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
            return redirect(url_for("admin_users") + (f"#u{uid}" if uid else ""))
        users = g.con.execute("SELECT * FROM users ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'parent' THEN 1 ELSE 2 END, name").fetchall()
        links = {}
        for r in g.con.execute("SELECT parent_id, student_id FROM parent_links"): links.setdefault(r["parent_id"], set()).add(r["student_id"])
        parents_of = {}
        for p, kids in links.items():
            for k in kids: parents_of.setdefault(k, []).append(p)
        names = {u["id"]: u["name"] for u in users}
        link_txt = {p: ", ".join(sorted(names[k] for k in kids if k in names)) for p, kids in links.items()}
        parent_txt = {k: ", ".join(sorted(names[p] for p in ps if p in names)) for k, ps in parents_of.items()}
        return render_template("admin_users.html", draft=session.pop("create_draft", None) or {}, user_types=USER_TYPES, read_only="admin" not in caps(g.user), users=users, links=links, parents_of=parents_of, names=names, link_txt=link_txt, parent_txt=parent_txt, students=[u for u in users if u["role"] == "student"],
                               parents=[u for u in users if u["role"] == "parent"], now=db.now(), home_choices=__import__("studyportal.v36", fromlist=["HOME_CHOICES"]).HOME_CHOICES,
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

    # ------------------------------------------------------------------ HTTPS certificates: home (private CA) and internet (Let's Encrypt or upload)
    def certs_post():
        """HTTPS work (D3, D4, D7, D8). The Let's Encrypt form keeps its field names (acme_domain, acme_email, acme_method, acme_port80,
        acme_staging, acme_auto) and its act=issue / act=save buttons."""
        from . import certops, certs as C
        f = request.form; act = f.get("act", "save"); who = g.user["username"] if g.user["role"] != "god" else "(god-mode)"
        s = g.settings
        if act in ("home_make", "home_newca", "home_selfsigned", "home_upload", "home_undo", "home_auto", "internet_upload", "internet_undo"):
            try:
                if act == "home_make":
                    info, notes = certops.make_home_cert(g.con, DBP, s, user=who)
                    flash(f"Home certificate made: covers {', '.join(info['names'])}; expires {info['not_after']:%d %b %Y}." + (" " + " ".join(notes) if notes else ""), "ok")
                elif act == "home_newca":
                    if not f.get("confirm_newca"):
                        flash("Tick the box to confirm: every device that trusts the old certificate authority must install the new one.", "error")
                    else:
                        info, notes = certops.new_ca(g.con, DBP, s, user=who)
                        flash("New certificate authority made, and a home certificate from it. Install the new CA certificate on every device (the steps are below)."
                              + (" " + " ".join(notes) if notes else ""), "ok")
                elif act == "home_selfsigned":
                    cf, kf = netsetup.make_self_signed(app.config["PATHS"]["certs"], s.get("portal_fqdn") or s.get("public_host") or "studentdesk.local", [s.get("public_host")])
                    for k, v in (("cert_file", cf), ("key_file", kf), ("home_cert_source", "selfsigned")): setv(k, v)
                    certops.audit(DBP, "Made a self-signed home HTTPS certificate", "", who)
                    flash("Made a self-signed certificate. Browsers will warn about it on every device; a home certificate from the portal's own CA avoids that.", "ok")
                elif act == "home_auto":
                    save("home_cert_auto", "1" if f.get("home_cert_auto") else "0", "home certificate automatic renewal"); flash("Saved.", "ok")
                elif act in ("home_upload", "internet_upload"):
                    slot = act.split("_")[0]
                    cert, key = request.files.get(f"{slot}_cert"), request.files.get(f"{slot}_key")
                    if not (cert and cert.filename and key and key.filename): flash("Choose both the certificate file and its key file.", "error")
                    else:
                        ok, msgs = certops.install_upload(g.con, DBP, s, slot, cert.read(C.MAX_PEM + 1), key.read(C.MAX_PEM + 1), user=who)
                        flash(" ".join(msgs) if ok else "The certificate wasn't used: " + " ".join(msgs), "ok" if ok else "error")
                elif act in ("home_undo", "internet_undo"):
                    info = certops.undo_slot(g.con, DBP, s, act.split("_")[0], user=who)
                    flash("Went back to the previous certificate" + (f" (expires {info['not_after']:%d %b %Y})." if info else "."), "ok")
            except C.CertError as e:
                from . import friendly
                flash(friendly.why(e), "error")
            except Exception as e:
                from . import friendly
                flash("That didn't work: " + friendly.why(e) + ". Nothing was changed.", "error")
            return redirect(url_for("admin_certs"))
        if act == "cf_check":
            tok = (f.get("cf_dns_token") or "").strip() or s.get("cf_dns_token", "")
            dom = (f.get("acme_domain") or s.get("acme_domain") or "").strip().lower()
            try:
                zid, zname = acme.cloudflare_zone(dom, tok); flash(f"Cloudflare token works: it can see the zone {zname}.", "ok")
            except Exception as e:
                from . import friendly
                if isinstance(e, acme.AcmeError): flash(friendly.why(e, "Cloudflare"), "error")
                else: flash("Couldn't reach Cloudflare: " + friendly.why(e, "Cloudflare") + ".", "error")
            return redirect(url_for("admin_certs"))
        dom = f.get("acme_domain", "").strip().lower()
        if not re.fullmatch(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", dom) or dom.endswith((".local", ".home.arpa", ".lan", ".internal")):
            flash("Use a public domain name (for example yourname.duckdns.org). Names ending .local, .lan, .internal or .home.arpa can't get public certificates.", "error")
            return redirect(url_for("admin_certs"))
        method = f.get("acme_method") if f.get("acme_method") in ("http", "cloudflare") else "dns"
        save("acme_domain", dom, "certificate domain"); save("acme_email", f.get("acme_email", "").strip()); save("acme_method", method)
        save("acme_staging", "1" if f.get("acme_staging") else "0"); save("acme_port80", "1" if f.get("acme_port80") else "0"); save("acme_auto", "1" if f.get("acme_auto") else "0")
        if (f.get("cf_dns_token") or "").strip(): save("cf_dns_token", f["cf_dns_token"].strip(), "Cloudflare DNS token")
        if act == "issue":
            s = db.get_settings(g.con, DBP)
            if method == "dns" and not (s.get("duckdns_token") and dom.endswith(".duckdns.org")):
                flash("The DuckDNS check needs a .duckdns.org domain and its token (Settings > Network and internet).", "error")
            elif method == "cloudflare" and not s.get("cf_dns_token"):
                flash("The Cloudflare check needs an API token that can edit DNS for the domain's zone.", "error")
            elif ISSUING["busy"]: flash("A certificate request is already running.", "error")
            else:
                log("Requested an HTTPS certificate", dom); g.con.commit()      # save first, so the request below can write its progress
                if request.form.get("wait") == "1": run_issue(DBP, s)
                else: threading.Thread(target=run_issue, args=(DBP, s), daemon=True).start()
                flash("Getting the certificate. This page updates by itself; it usually takes one to two minutes.", "ok")
        else: flash("Saved.", "ok")
        return redirect(url_for("admin_certs"))

    @app.route("/admin/certs", methods=["GET", "POST"])
    @login_required("admin")
    def admin_certs():
        if request.method == "POST": return certs_post()
        from . import certops, certs as C, tlsconf
        s = g.settings; d = app.config["PATHS"]["data"]
        st = certops.slot_status(s, d)
        ok, info = netsetup.cert_info(s.get("cert_file"), s.get("key_file"))       # the older one-line summary, kept for the home slot
        ca = C.ca_cert(d)
        ca_info = {"fingerprint": C.fingerprint(ca), "subject": C.describe_name(ca.subject), "not_after": C.not_after(ca), "names": C.ca_permitted(ca)} if ca is not None else None
        dns, ips = certops.home_wanted(s)
        home_reason = C.leaf_out_of_date(s.get("cert_file"), dns, ips, ca) if st["home"]["source"] == "ca" else None
        try:
            since = (timekeeper.now() - datetime.timedelta(days=90)).strftime("%Y-%m-%d")
            events = [e for e in app.config["AUDIT"].read(d1=since, category="security", limit=400) if "certificate" in (e.get("action") or "").lower()][:12]
        except Exception: events = []
        listeners, _ = tlsconf.plan(s)
        hp = tlsconf.home_https_separate(s) or (tlsconf.port_of(s.get("port"), 5000) if s.get("https") == "1" else None)
        home_url = f"https://{s.get('portal_fqdn') or (ips[1] if len(ips) > 1 else 'localhost')}:{hp}" if hp else ""
        return render_template("admin_certs.html", busy=ISSUING["busy"], cert_ok=ok, cert_info=info, left=st["home"]["info"]["days_left"] if st["home"]["info"] else None,
                               suggest=s.get("acme_domain") or s.get("duckdns_domain") or s.get("public_host") or "", st=st, ca=ca_info, home_dns=dns, home_ips=ips,
                               home_reason=home_reason, prev={sl: C.has_prev(d, sl) for sl in C.SLOTS}, events=events, listeners=listeners,
                               home_url=home_url, cf_set=bool(s.get("cf_dns_token")))

    @app.route("/admin/certs/ca.crt")
    @login_required("admin")
    def admin_certs_ca():
        """D7: the home CA's public certificate, for admins to install on the family's devices. Never the key."""
        from . import certs as C, certops
        who = g.user["username"] if g.user["role"] != "god" else "(god-mode)"
        if C.ca_cert(app.config["PATHS"]["data"]) is None:                   # the first download makes the CA (the home certificate is made from it later)
            certops.ensure_ca(g.con, DBP, g.settings); g.con.commit()
            certops.audit(DBP, "Made the home certificate authority", f"fingerprint {C.fingerprint(C.ca_cert(app.config['PATHS']['data']))}", who)
        pem = C.ca_public_pem(app.config["PATHS"]["data"])
        certops.audit(DBP, "Downloaded the home CA certificate", f"fingerprint {C.fingerprint(C.ca_cert(app.config['PATHS']['data']))}", who)
        return Response(pem, mimetype="application/x-x509-ca-cert", headers={"Content-Disposition": 'attachment; filename="StudentDesk-home-CA.crt"'})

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
                elif (u["email"] or "") and f.get("email", "").strip().lower() != (u["email"] or "").strip().lower() and not check_password_hash(u["pw_hash"] or "", f.get("current_password", "")):
                    # 38.0: changing an email address that's already set needs the password again (sign-in codes and resets go there)
                    audit_event("security", "Email change refused: the password was wrong or missing"); flash("To change your email address, enter your current password too. Nothing was changed.", "error")
                else:
                    new_em = f.get("email", "").strip(); changed = (u["email"] or "") and new_em.lower() != (u["email"] or "").strip().lower()
                    g.con.execute("UPDATE users SET email = ?, tz = ?, description = ? WHERE id = ?", (new_em, tz or None, f.get("description", "").strip()[:120], u["id"]))
                    log("Updated my account")
                    if changed:                                                    # 38.0: other devices signed in to this account must sign in again
                        g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ? AND id != ?", (u["id"], g.sess["id"] if g.get("sess") else ""))
                        audit_event("security", "Email address changed; other devices signed out")
                        flash("Saved. Your other devices have been signed out. Confirm the new address under My account > Notifications so notices can be sent to it.", "ok")
                    else: flash("Saved.", "ok")
            elif act in ("phone_start", "phone_confirm"):
                # 38.0 (D38-4, V38-B2): Paid SMS (Twilio or a gateway) is retired; text messages are connected under My account > Notifications
                session.pop("phone_check", None)
                flash("Text messages through Twilio or a gateway are no longer offered. Connect text messages (Textbelt) under My account > Notifications.", "error")
            elif act == "sms_off":
                g.con.execute("UPDATE users SET sms_enabled = 0 WHERE id = ?", (u["id"],)); log("Turned off text-message codes"); flash("Text-message codes are off.", "ok")
            return redirect(url_for("account"))
        from . import otp, channels as _ch
        return render_template("account.html", zones=timekeeper.all_zones(), phone_check=None, masked=sms.mask(u["phone"] or ""),
                               channels=[(c, otp.CHANNELS[c]) for c in otp.enabled(g.settings) if _ch.code_route_ok(g.settings, c)], code_check=session.get("code_check"),
                               my_code=(otp.CHANNELS.get(u["otp_channel"], ("",))[0], otp.mask(u["otp_channel"], _ch.open_target(g.con, u))) if u["otp_channel"] else None,
                               code_ready={c: _ch.verified(g.con, u, _ch.OTP_CHANNEL[c]) for c in ("telegram", "ntfy")})
