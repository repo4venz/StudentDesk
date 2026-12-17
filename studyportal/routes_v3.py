"""Version 3 pages: students and assignments, 2-step sign-in, security, firewall, audit log and account recovery."""
import datetime, io, json, os, platform, re, secrets, shutil, subprocess, time
from flask import g, request, session, redirect, url_for, render_template, flash, abort, send_file
from .passwords import generate_password_hash, check_password_hash
from .fieldrules import whole_number
from . import db, security, recovery, backup, config, tracking, reports, timekeeper, mailer


def register(app, h):
    login_required, log, setv, audit_event, alert = h["login_required"], h["log"], h["setv"], h["audit_event"], h["alert"]
    AUD = h["AUD"]; DATA = app.config["PATHS"]["data"]

    def save_setting(key, value, label=None):
        old = g.settings.get(key)
        if str(old) != str(value):
            setv(key, value); audit_event("settings", f"Changed {label or key}", f"{old} -> {value}" if "token" not in key and "password" not in key and "key" not in key else "changed")

    # ------------------------------------------------------------------ students (parent only)
    @app.route("/parent/students", methods=["GET", "POST"])
    @login_required("parent")
    def parent_students():
        if request.method == "POST":
            f = request.form; act = f.get("act"); sid = f.get("sid", type=int)
            stu = g.con.execute("SELECT * FROM users WHERE id = ? AND role = 'student'", (sid,)).fetchone() if sid in h["kid_ids"]() else None
            if sid and not stu: audit_event("security", "Refused: child not linked to this parent", str(sid), 403); abort(403)
            if act in ("create", "delete", "toggle"): abort(403)       # accounts are created and removed on Admin > Users
            if act == "create":
                u = f.get("username", "").strip().lower(); name = f.get("name", "").strip(); pw = f.get("password", "")
                probs = security.password_problems(pw, u, h["min_password"]("student"))
                if not re.fullmatch(r"[a-z0-9._-]{3,30}", u): flash("Usernames use 3 to 30 letters, numbers, dots, dashes or underscores.", "error")
                elif g.con.execute("SELECT 1 FROM users WHERE username = ?", (u,)).fetchone(): flash("That username is already taken.", "error")
                elif probs: flash("For the password, please " + "; ".join(probs) + ".", "error")
                else:
                    g.con.execute("INSERT INTO users(username, name, role, pw_hash, created_at, must_change_pw, pw_changed_at) VALUES (?,?,?,?,?,?,?)",
                                  (u, name or u, "student", generate_password_hash(pw), db.now(), 1 if f.get("must_change") else 0, db.now()))
                    log("Created student account", u); flash(f"Student account '{u}' created.", "ok")
            elif stu and act == "reset":
                # Version 37: only a linked child (checked above), never by a view-only relative (refused in before()). 'temp' is the
                # "Set a random password" button: a password nobody ever sees. The child is emailed a link and a one-time code, never the password.
                ok, msg = app.config["ASSIGN_PASSWORD"](stu, bool(f.get("temp")), f.get("password", ""), bool(f.get("must_change")), h["min_password"]("student"))
                flash(msg.replace(f"for {stu['username']}", f"for {stu['name']}", 1), "ok" if ok else "error")
            elif stu and act == "update":
                g.con.execute("UPDATE users SET name = ? WHERE id = ?", (f.get("name", "").strip() or stu["name"], stu["id"]))
                em = f.get("email", "").strip()
                if em and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", em): g.con.execute("UPDATE users SET email = ? WHERE id = ?", (em, stu["id"]))
                for k in ("goal_count", "goal_minutes"):
                    v = f.get(k, "").strip(); save_setting(f"{k}_{stu['id']}", v if whole_number(v) else "", f"{k.replace('_', ' ')} for {stu['username']}")
                log("Updated student", stu["username"]); flash("Saved.", "ok")
            elif stu and act == "toggle":
                g.con.execute("UPDATE users SET active = 1 - active WHERE id = ?", (stu["id"],)); g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (stu["id"],))
                log("Switched student account " + ("off" if stu["active"] else "on"), stu["username"]); flash(f"{stu['name']}'s account is now {'switched off' if stu['active'] else 'switched on'}.", "ok")
            elif stu and act == "year":
                yr = (f.get("year_custom", "").strip() if f.get("year") == "__custom" else f.get("year", "")).strip()
                if not re.fullmatch(r"[\w ]{1,20}", yr): flash("Choose a school year, e.g. Year 8.", "error")
                else:
                    from . import journal as _j
                    h["journal"](f"Moved {stu['name']} to {yr}", _j.values(g.con, "users", "year", "id = ?", (stu["id"],)) + _j.values(g.con, "users", "show_earlier_years", "id = ?", (stu["id"],)))
                    g.con.execute("UPDATE users SET year = ?, show_earlier_years = ? WHERE id = ?", (yr, 1 if f.get("earlier") else 0, stu["id"]))
                    log("Changed school year", f"{stu['username']}: {yr}"); flash(f"{stu['name']} is now in {yr}.", "ok")
            elif stu and act == "exam_prefs":
                from . import journal as _j
                h["journal"](f"Changed exam settings for {stu['name']}", _j.values(g.con, "users", "exam_strict", "id = ?", (stu["id"],)) + _j.values(g.con, "users", "repeat_mistakes", "id = ?", (stu["id"],)))
                h["journal"](f"Changed test settings for {stu['name']}", _j.values(g.con, "users", "self_mode", "id = ?", (stu["id"],)))
                g.con.execute("UPDATE users SET self_mode = ?, repeat_mistakes = ? WHERE id = ?", ("exam" if f.get("self_mode") == "exam" else "practice", 1 if f.get("repeat_mistakes") else 0, stu["id"]))
                log("Changed exam settings", stu["username"]); flash(f"Exam settings saved for {stu['name']}.", "ok")
            elif stu and act == "access":               # 38.0: a parent decides where their own child can use the portal (D38-10)
                m = f.get("access_mode")
                if m not in ("home", "internet"): flash("Choose home network only, or home and internet.", "error")
                else:
                    g.con.execute("UPDATE users SET access_mode = ? WHERE id = ?", (m, stu["id"]))
                    log("Changed where a child can use the portal", f"{stu['username']}: {m}"); audit_event("security", "Access mode changed", f"{stu['username']}: {m}")
                    flash(f"{stu['name']} can now use the portal " + ("on the home network only." if m == "home" else "at home and from the internet (with 2-step sign-in)."), "ok")
            elif stu and act == "unlock":
                g.con.execute("UPDATE users SET locked_until = NULL, failed_logins = 0 WHERE id = ?", (stu["id"],)); log("Unlocked student", stu["username"]); flash("Unlocked.", "ok")
            elif stu and act == "delete":
                if f.get("confirm", "").strip().lower() != stu["username"]: flash(f"To delete, type the username '{stu['username']}' exactly.", "error")
                else:
                    h["safety_backup"]("before-delete")
                    g.con.execute("DELETE FROM attempts WHERE student_id = ?", (stu["id"],)); g.con.execute("DELETE FROM sessions WHERE user_id = ?", (stu["id"],))
                    g.con.execute("DELETE FROM users WHERE id = ?", (stu["id"],)); log("Deleted student and their results", stu["username"]); flash(f"Deleted {stu['name']} and all their results. A backup was saved first.", "ok")
            return redirect(url_for("parent_students"))
        rows = []
        for s in h["kid_rows"]():
            d = dict(s); d["attempts"] = g.con.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ? AND status != 'in_progress'", (s["id"],)).fetchone()[0]
            d["goals"] = tracking.goals(g.con, g.settings, s["id"]); d["assign"] = tracking.assignments(g.con, s["id"])
            d["locked"] = bool(s["locked_until"] and s["locked_until"] > db.now())
            rows.append(d)
        work = g.con.execute("SELECT x.id, x.code, x.title, s.name AS subject FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.active = 1 AND x.generated = 0 ORDER BY s.name, x.pos").fetchall()
        years = sorted({r[0] for r in g.con.execute("SELECT DISTINCT year FROM subjects")} | {f"Year {n}" for n in range(1, 14)}, key=lambda y: int(re.sub(r"\D", "", y) or 0))
        return render_template("parent_students.html", rows=rows, work=work, min_len=h["min_password"]("student"), years=years, mail_ok=mailer.configured(g.settings))

    @app.route("/parent/assign", methods=["POST"])
    @login_required("parent")
    def parent_assign():
        f = request.form; sids = [int(x) for x in f.getlist("sid") if whole_number(x) and int(x) in h["kid_ids"]()]; aid = f.get("aid", type=int); due = f.get("due", "").strip()
        if not sids or not aid: flash("Choose a student and a piece of work.", "error")
        else:
            from . import scheduling
            refused = []
            for sid in list(sids):
                why = scheduling.blocking(g.con, sid, aid)
                if why:
                    nm = g.con.execute("SELECT name FROM users WHERE id = ?", (sid,)).fetchone()["name"]; refused.append(f"{nm} already has it {why}"); sids.remove(sid)
            if refused: flash("Not set again: " + "; ".join(refused) + ". It can be set again once it's been marked; to change the dates, use Tests > Scheduled work.", "error")
            for sid in sids:
                g.con.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at) VALUES (?, ?,?,?,?,?)", ("exam" if request.form.get("mode") == "exam" else "practice", sid, aid, due or None, f.get("note", "").strip(), db.now()))
            if sids: log("Scheduled work", f"assessment {aid} for {len(sids)} student(s), due {due or 'no date'}"); flash("Work set. It appears on the student's desk.", "ok")
        return redirect(request.referrer or url_for("parent_students"))

    @app.route("/parent/assignments/<int:asg>/delete", methods=["POST"])
    @login_required("parent")
    def parent_unassign(asg):
        r = g.con.execute("SELECT student_id FROM assignments WHERE id = ?", (asg,)).fetchone()
        if not r or r["student_id"] not in h["kid_ids"](): abort(403)
        g.con.execute("DELETE FROM assignments WHERE id = ?", (asg,)); log("Removed scheduled work", str(asg)); return redirect(request.referrer or url_for("parent_students"))

    # ------------------------------------------------------------------ 2-step sign-in for any account
    @app.route("/account/2fa", methods=["GET", "POST"])
    @login_required()
    def account_2fa():
        u = g.user; codes = None
        if request.method == "POST":
            act = request.form.get("act")
            if act == "start":
                session["new_totp"] = security.totp_secret()
            elif act == "confirm" and session.get("new_totp"):
                if security.totp_verify(session["new_totp"], request.form.get("code", "")):
                    codes, stored = security.new_recovery_codes()
                    g.con.execute("UPDATE users SET totp_secret = ?, totp_enabled = 1, recovery_codes = ? WHERE id = ?", (session.pop("new_totp"), stored, u["id"]))
                    g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ? AND id != ?", (u["id"], g.sess["id"] if g.get("sess") else ""))   # 38.0: other devices sign in again
                    log("Turned on 2-step sign-in"); audit_event("security", "2-step sign-in turned on; other devices signed out")
                    alert("security_change", f"2-step sign-in turned on for '{u['username']}'", "If this wasn't you, contact the super admin.", owner_id=u["id"])
                    flash("2-step sign-in is on. Save the recovery codes below now: they are shown only once.", "ok")
                    return render_template("account_2fa.html", codes=codes, secret=None, uri=None)
                flash("That code didn't match. Check the time on your phone is correct and try the newest code.", "error")
            elif act == "disable" and not security.at_home():
                flash("2-step sign-in can only be turned off from the home network.", "error")
            elif act == "disable":
                if check_password_hash(u["pw_hash"], request.form.get("password", "")) and security.totp_verify(u["totp_secret"], request.form.get("code", ""), who=u["id"]):
                    g.con.execute("UPDATE users SET totp_enabled = 0, totp_secret = NULL, recovery_codes = NULL WHERE id = ?", (u["id"],))
                    g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ? AND id != ?", (u["id"], g.sess["id"] if g.get("sess") else ""))   # 38.0
                    audit_event("security", "2-step sign-in turned off; other devices signed out")
                    log("Turned off 2-step sign-in"); alert("security_change", f"2-step sign-in turned off for '{u['username']}'", "If this wasn't you, change the password now.", owner_id=u["id"])
                    flash("2-step sign-in is off.", "ok")
                else: flash("The password or code was wrong, so 2-step sign-in is still on.", "error")
            elif act == "codes":
                if security.totp_verify(u["totp_secret"], request.form.get("code", ""), who=u["id"]):
                    codes, stored = security.new_recovery_codes(); g.con.execute("UPDATE users SET recovery_codes = ? WHERE id = ?", (stored, u["id"]))
                    log("Made new 2-step recovery codes"); return render_template("account_2fa.html", codes=codes, secret=None, uri=None)
                flash("That code didn't match.", "error")
            return redirect(url_for("account_2fa"))
        u = g.con.execute("SELECT * FROM users WHERE id = ?", (u["id"],)).fetchone()
        secret = session.get("new_totp") if not u["totp_enabled"] else None
        left = len(json.loads(u["recovery_codes"] or "[]")) if u["totp_enabled"] else 0
        from flask import make_response
        resp = make_response(render_template("account_2fa.html", codes=None, secret=secret, uri=security.otpauth_uri(secret, u["username"], g.settings.get("portal_name") or "Student Desk") if secret else None, left=left))
        resp.headers["Cache-Control"] = "no-store"; return resp            # the setup key and QR code must never be kept by the browser

    # ------------------------------------------------------------------ security overview, sessions, health
    def checklist():
        s = g.settings; online = s.get("internet_mode", "off") != "off"
        parent = g.con.execute("SELECT * FROM users WHERE role = 'parent' ORDER BY id LIMIT 1").fetchone()
        last_bk = backup.list_backups(DATA)[:1]
        ok_log, n_log, prob = AUD.verify()          # V38-B51 (SD-046): only lines not checked before (the answer is the same as checking every line)
        items = [
            ("2-step sign-in for every admin and parent", not g.con.execute("SELECT 1 FROM users WHERE active = 1 AND role IN ('admin', 'parent') AND totp_enabled = 0").fetchone(), "Each admin and parent: My account > 2-step sign-in.", True),
            ("Portal clock checked against time servers", s.get("ntp_enabled") == "1" and bool(s.get("ntp_last")), "Check the time on Admin > Time.", True),
            ("HTTPS", s.get("https") == "1" or s.get("internet_mode") in ("tunnel", "direct", "both"), "Turn on HTTPS under Settings > Network (or use a Cloudflare Tunnel).", online),
            ("Plain HTTP from the internet isn't allowed", s.get("internet_http") != "allow", "Choose 'Send to HTTPS' under Admin > Network: plain HTTP lets passwords and codes be read on the way.", online),
            ("Portal firewall on", s.get("fw_enabled") == "1", "Switch the firewall on.", True),
            ("Traps for hacking tools", s.get("fw_traps") == "1", "Turn on scanner traps on the Firewall page.", True),
            ("Only answers to the portal's own names", s.get("fw_host_check") == "1", "Turn on the host-name check on the Firewall page.", True),
            ("Automatic blocking after failed sign-ins", int(s.get("fw_login_max_fail") or 99) <= 10, "Set failed sign-ins before blocking to 10 or fewer.", True),
            ("Short idle time-out", int(s.get("sec_idle_minutes") or 999) <= (30 if online else 120), "Lower the idle time-out on this page.", True),
            ("Security alerts by email", bool(g.con.execute("SELECT 1 FROM users WHERE active = 1 AND role IN ('admin', 'parent') AND COALESCE(email, '') != '' LIMIT 1").fetchone()) and s.get("alert_ban") == "1",
             "Alerts go to every parent and admin with an email address on their account: switch them on under Alerts below.", True),
            ("Recent backup", bool(last_bk) and (time.time() - os.path.getmtime(last_bk[0]["path"])) < 2 * 86400, "Make a backup on the Backups page.", True),
            ("Audit log intact", ok_log, prob or "", True),
            ("Account recovery prepared", recovery.config(DATA) is not None, "Ask the super admin to prepare account recovery on the laptop.", True),
        ]
        items = [i for i in items if i[3]]
        return items, round(100 * sum(1 for i in items if i[1]) / len(items))

    def folder_size(p):
        total = 0
        for root, _, files in os.walk(p):
            for fn in files:
                try: total += os.path.getsize(os.path.join(root, fn))
                except OSError: pass
        return total

    @app.route("/parent/security", methods=["GET", "POST"])
    @login_required("audit")
    def parent_security():
        if request.method == "POST" and "admin" not in h["caps"](g.user): abort(403)
        if request.method == "POST":
            f = request.form; act = f.get("act")
            if act == "settings":
                labels = {"sec_idle_minutes": "The idle sign-out time (minutes)", "sec_session_hours": "The hours before signing in again", "sec_lock_after": "The number of wrong passwords before an account is locked",
                          "sec_lock_minutes": "The minutes an account stays locked", "log_keep_days": "The days audit log and error log are kept"}
                bad = []
                for k, lo, hi in (("sec_idle_minutes", 5, 720), ("sec_session_hours", 1, 168), ("sec_lock_after", 3, 50), ("sec_lock_minutes", 1, 1440), ("log_keep_days", 30, 3650)):
                    v = f.get(k, "").strip()
                    if k not in f: continue
                    if whole_number(v) and lo <= int(v) <= hi: save_setting(k, v)
                    else: bad.append(k); flash(f"{labels[k]} wasn't changed: use a whole number from {lo} to {hi}.", "error")
                for k in ("alert_new_device", "alert_lockout", "alert_ban", "alert_security_change", "weekly_report"): save_setting(k, "1" if f.get(k) else "0")
                flash("Security settings saved." if not bad else "The other security settings were saved.", "ok")
                if "log_keep_days" in f and "log_keep_days" not in bad:
                    from . import problems
                    a_, r_ = problems.tidy(app.config["PATHS"]["data"], {"log_keep_days": f["log_keep_days"].strip()}, app.config["AUDIT"])
                    if a_ or r_: flash(f"Deleted what was older than {int(f['log_keep_days'])} days: {a_} day(s) of audit log and {r_} day(s) of error log. Backups made earlier still have them.", "ok")
            elif act == "revoke":
                g.con.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (f.get("id", ""),)); log("Signed out a session"); flash("That device was signed out.", "ok")
            elif act == "revoke_all":
                g.con.execute("UPDATE sessions SET revoked = 1 WHERE id != ?", (g.sess["id"] if g.sess else "",)); log("Signed out every other device"); flash("Every other device was signed out.", "ok")
            elif act == "report":
                ok, info = reports.send(g.con, g.settings); log("Sent the weekly report", "ok" if ok else info); flash("Weekly report sent." if ok else info, "ok" if ok else "error")
            return redirect(url_for("parent_security"))
        since = (timekeeper.now() - datetime.timedelta(hours=24)).replace(microsecond=0).isoformat(sep=" ")
        sessions = g.con.execute("SELECT s.*, u.username, u.role FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.revoked = 0 ORDER BY s.last_seen DESC").fetchall()
        idle = int(g.settings.get("sec_idle_minutes") or 30); cutoff = (timekeeper.now() - datetime.timedelta(minutes=idle)).replace(microsecond=0).isoformat(sep=" ")
        sessions = [x for x in sessions if x["last_seen"] >= cutoff]
        fails = g.con.execute("SELECT * FROM login_attempts WHERE ok = 0 AND ts >= ? ORDER BY id DESC LIMIT 20", (since,)).fetchall()
        bans = security.rules(g.con, "block")
        items, score = checklist()
        du = shutil.disk_usage(DATA)
        health = {"version": config.VERSION, "python": platform.python_version(), "data": DATA, "data_mb": round(folder_size(DATA) / 1048576, 1), "db_mb": round(os.path.getsize(app.config["DB_PATH"]) / 1048576, 1),
                  "logs_mb": round(folder_size(os.path.join(DATA, "logs")) / 1048576, 1), "free_gb": round(du.free / 1073741824, 1), "backups": len(backup.list_backups(DATA)),
                  "last_backup": (backup.list_backups(DATA)[:1] or [{"when": "never"}])[0]["when"], "students": len(h["students"]()), "questions": g.con.execute("SELECT COUNT(*) FROM questions").fetchone()[0]}
        events = AUD.read(category="security", limit=15) + AUD.read(category="firewall", limit=15)
        events.sort(key=lambda e: e["seq"], reverse=True)
        return render_template("parent_security.html", sessions=sessions, fails=fails, bans=bans, items=items, score=score, health=health, events=events[:20], my_sid=g.sess["id"] if g.sess else "",
                               read_only="admin" not in h["caps"](g.user))                      # SD-013: the auditor sees values, not forms it can't use

    # ------------------------------------------------------------------ portal firewall (parent only)
    @app.route("/parent/firewall", methods=["GET", "POST"])
    @login_required("admin")
    def parent_firewall():
        if request.method == "POST":
            f = request.form; act = f.get("act")
            if act == "settings":
                mode = f.get("fw_mode", "open")
                if mode == "allowlist" and not security.matching_rule(g.con, g.ip, "allow") and not security.parse_ip(g.ip).is_loopback:
                    flash(f"Add your own address ({g.ip}) or network to the allow list first, or you would lock yourself out.", "error"); mode = g.settings.get("fw_mode", "open")
                if mode == "home" and not security.at_home():
                    flash("You're connected from the internet, so 'home network only' would lock you out. Change it from home.", "error"); mode = g.settings.get("fw_mode", "open")
                save_setting("fw_mode", mode if mode in ("open", "home", "allowlist") else "open", "firewall mode")
                for k in ("fw_enabled", "fw_traps", "fw_host_check"): save_setting(k, "1" if f.get(k) else "0")
                for k in ("new_access_student", "new_access_parent", "new_access_admin"):        # 38.0: defaults for new accounts (each person has their own access mode)
                    if f.get(k) in ("home", "internet"): save_setting(k, f[k])
                for k, lo, hi in (("fw_rate_per_min", 30, 5000), ("fw_login_max_fail", 3, 50), ("fw_ban_minutes", 5, 10080)):
                    v = f.get(k, "")
                    if whole_number(v) and lo <= int(v) <= hi: save_setting(k, v)
                    else: flash({"fw_rate_per_min": "The requests allowed per minute", "fw_login_max_fail": "The failed sign-ins before an address is blocked",
                                 "fw_ban_minutes": "The minutes an address stays blocked"}[k] + f" wasn't changed: use a whole number from {lo} to {hi}.", "error")
                save_setting("allowed_hosts_extra", ",".join(x.strip().lower() for x in f.get("allowed_hosts_extra", "").split(",") if x.strip()))
                fr, to = f.get("student_from", "00:00"), f.get("student_to", "23:59")
                if re.fullmatch(r"[0-9][0-9]:[0-9][0-9]", fr) and re.fullmatch(r"[0-9][0-9]:[0-9][0-9]", to) and fr < to: save_setting("student_from", fr); save_setting("student_to", to)
                else: flash("Study hours need a start time before the end time, like 07:00 and 21:30.", "error")
                save_setting("student_days", "".join(d for d in "0123456" if f.get(f"day{d}")) or "0123456")
                save_setting("fw_block_until_admin", "1" if f.get("fw_block_until_admin") else "0", "blocks stay until an admin removes them")
                for k in ("susp_forbidden_max", "susp_2fa_max"):
                    v = f.get(k, "")
                    if whole_number(v) and 3 <= int(v) <= 50: save_setting(k, v)
                alert("security_change", "firewall settings changed", "The portal firewall settings were changed. If this wasn't you, check Security > Audit log.")
                flash("Firewall settings saved.", "ok")
            elif act == "add":
                cidr = f.get("cidr", "").strip(); action = f.get("action")
                if not security.valid_cidr(cidr) or action not in ("allow", "block"): flash("Enter an address like 203.0.113.7 or a network like 192.168.1.0/24.", "error")
                elif action == "block" and (security.in_cidrs(g.ip, [cidr]) or security.in_cidrs("127.0.0.1", [cidr])): flash("That would block your own device, so it wasn't added.", "error")
                else:
                    g.con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, source) VALUES (?,?,?,?, 'manual')", (cidr, action, f.get("note", "").strip()[:80], db.now()))
                    audit_event("firewall", f"Added {action} rule", cidr); flash(f"Added {cidr} to the {'allow' if action == 'allow' else 'block'} list.", "ok")
            elif act == "remove":
                r = g.con.execute("SELECT * FROM ip_rules WHERE id = ?", (f.get("id", type=int),)).fetchone()
                if r:
                    if r["action"] == "allow" and g.settings.get("fw_mode") == "allowlist" and security.in_cidrs(g.ip, [r["cidr"]]) and not any(security.in_cidrs(g.ip, [x["cidr"]]) for x in security.rules(g.con, "allow") if x["id"] != r["id"]):
                        flash("That entry is what lets you in while 'allow list only' is on, so it wasn't removed.", "error")
                    else:
                        g.con.execute("DELETE FROM ip_rules WHERE id = ?", (r["id"],)); audit_event("firewall", f"Removed {r['action']} rule", r["cidr"]); flash(f"Removed {r['cidr']}.", "ok")
            elif act == "unban_all":
                n = g.con.execute("DELETE FROM ip_rules WHERE action = 'block' AND source = 'auto'").rowcount; audit_event("firewall", "Removed all automatic blocks", str(n)); flash(f"Removed {n} automatic blocks.", "ok")
            return redirect(url_for("parent_firewall"))
        allow = security.rules(g.con, "allow"); block = security.rules(g.con, "block")
        blocked_today = [e for e in AUD.read(d1=timekeeper.today().isoformat(), category="firewall", limit=60)]
        from . import tlsconf
        port = g.settings.get("port", "5000") + (f",{tlsconf.home_https_separate(g.settings)}" if tlsconf.home_https_separate(g.settings) else "")
        scope = "LocalSubnet" if g.settings.get("fw_mode") == "home" or g.settings.get("internet_mode") in ("off", "tunnel", "direct", "both") else "any"
        inet = ",".join(str(l["port"]) for l in tlsconf.plan(g.settings)[0] if l["tag"] == "inet")
        win_rules = [f'netsh advfirewall firewall delete rule name="Study portal"',
                     f'netsh advfirewall firewall add rule name="Study portal" dir=in action=allow protocol=TCP localport={port} remoteip={scope} profile=private' + (",public" if g.settings.get("internet_mode") == "forward" else "")]
        if inet: win_rules.append(f'netsh advfirewall firewall add rule name="Study portal (internet)" dir=in action=allow protocol=TCP localport={inet} remoteip=any profile=private,public')
        status = windows_rule_status()
        return render_template("parent_firewall.html", allow=allow, block=block, recent=blocked_today, win_rules=win_rules, status=status, my_ip=g.ip)

    def windows_rule_status():
        if os.name != "nt": return "Windows Firewall can only be checked when the portal runs on Windows."
        try:
            out = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", 'name=Study portal'], capture_output=True, text=True, timeout=10).stdout
            return "A 'Study portal' rule exists in Windows Firewall." if "Rule Name" in out or "Regelname" in out else "No 'Study portal' rule found in Windows Firewall yet."
        except Exception as e:
            return f"Couldn't check Windows Firewall ({e})."

    @app.route("/parent/firewall/windows.bat")
    @login_required("admin")
    def parent_firewall_windows():
        from . import tlsconf
        port = g.settings.get("port", "5000")
        hp = tlsconf.home_https_separate(g.settings)                           # HTTPS work (D2, D4): the home HTTPS port and the internet ports too
        ports = port + (f",{hp}" if hp else "")
        scope = "LocalSubnet" if g.settings.get("fw_mode") == "home" or g.settings.get("internet_mode") in ("off", "tunnel", "direct", "both") else "any"
        profiles = "private" + (",public" if g.settings.get("internet_mode") == "forward" else "")
        inet = ",".join(str(l["port"]) for l in tlsconf.plan(g.settings)[0] if l["tag"] == "inet")
        bat = ("@echo off\r\nrem Study portal: Windows Firewall rule. Right-click this file > Run as administrator.\r\n"
               'netsh advfirewall firewall delete rule name="Study portal" >nul 2>&1\r\n'
               'netsh advfirewall firewall delete rule name="Study portal (internet)" >nul 2>&1\r\n'
               f'netsh advfirewall firewall add rule name="Study portal" dir=in action=allow protocol=TCP localport={ports} remoteip={scope} profile={profiles}\r\n'
               + (f'netsh advfirewall firewall add rule name="Study portal (internet)" dir=in action=allow protocol=TCP localport={inet} remoteip=any profile=private,public\r\n' if inet else "")
               + "echo.\r\necho Done. Only the portal's ports are opened" + (", and only to devices on your home network." if scope == "LocalSubnet" and not inet else ".") + "\r\npause\r\n")
        audit_event("firewall", "Downloaded Windows Firewall rule", f"port {port}, scope {scope}")
        return send_file(io.BytesIO(bat.encode()), as_attachment=True, download_name="study_portal_firewall.bat", mimetype="application/octet-stream")

    # ------------------------------------------------------------------ audit log (parent only)
    @app.route("/parent/audit")
    @login_required("audit")
    def parent_audit():
        a = request.args; d1 = a.get("from") or (timekeeper.today() - datetime.timedelta(days=2)).isoformat(); d2 = a.get("to") or timekeeper.today().isoformat()
        from . import v36 as _v36
        rows = audit_rows(a, d1, d2); page_rows, page, pages = _v36.page_of(rows, a.get("page"), 100)
        verify = AUD.verify(fresh=True) if a.get("verify") else None          # V38-B51: the 'Check the audit log' button checks every line again
        if verify: audit_event("audit", "Checked the audit log", f"{verify[1]} lines, {'intact' if verify[0] else verify[2]}")
        users = [r["username"] for r in g.con.execute("SELECT username FROM users ORDER BY role, username")]
        return render_template("parent_audit.html", rows=page_rows, total=len(rows), page=page, pages=pages, f=a, d1=d1, d2=d2, users=users, verify=verify, folder=AUD.folder,
                               filtered=any(a.get(k) for k in ("from", "to", "user", "category", "ip", "q")))

    AUDIT_FIELDS = ("user", "role", "category", "action", "detail", "path", "ip", "status", "method")

    def audit_rows(a, d1, d2):
        """Audit entries for these filters, newest first. Words are matched with escaped, parameterised SQL LIKE across account, type, action, details, page and address."""
        from . import v36 as _v36
        rows = AUD.read(d1 or None, d2 or None, (a.get("user") or "")[:80], (a.get("category") or "")[:20], (a.get("ip") or "")[:45], "", limit=200000)
        return _v36.sql_filter(rows, a.get("q", ""), AUDIT_FIELDS)

    @app.route("/parent/audit/download")
    @login_required("audit")
    def parent_audit_download():
        a = request.args; d1 = a.get("from") or ""; d2 = a.get("to") or ""
        audit_event("audit", "Downloaded audit log", f"{a.get('format', 'zip')} {d1} to {d2}")
        if a.get("format") == "csv":
            rows = audit_rows(a, d1, d2)
            return send_file(io.BytesIO(AUD.csv_bytes(rows)), as_attachment=True, download_name=f"audit-log-{d1 or 'all'}-to-{d2 or 'now'}.csv", mimetype="text/csv")
        return send_file(io.BytesIO(AUD.zip_bytes(d1 or None, d2 or None)), as_attachment=True, download_name=f"audit-log-{d1 or 'all'}-to-{d2 or 'now'}.zip", mimetype="application/zip")

    # ------------------------------------------------------------------ hidden account recovery (localhost only, after manage.py recovery-on)
    def recovery_gate(token):
        c = recovery.config(DATA); ip = security.parse_ip(g.ip)
        if not c or c["path"] != "r-" + token or not recovery.armed(DATA) or not (ip and ip.is_loopback): abort(404)
        return c

    @app.route("/r-<token>", methods=["GET", "POST"])
    def recovery_console(token):
        recovery_gate(token)
        rec = session.get("rec")
        if rec and time.time() - rec.get("t", 0) > 900: session.pop("rec", None); rec = None
        if request.method == "POST" and not rec:
            if recovery.check(DATA, request.form.get("username", ""), request.form.get("password", "")):
                session.clear(); session["rec"] = {"t": time.time()}; session["csrf"] = secrets.token_hex(16)
                audit_event("recovery", "Recovery sign-in", "", user="(god-mode)"); alert("security_change", "the recovery account was used", "The hidden recovery account signed in on the portal laptop.")
                return redirect(url_for("recovery_console", token=token))
            audit_event("recovery", "Recovery sign-in failed", "", 401, user="(recovery)")
            flash("That username and password weren't accepted.", "error")
        elif request.method == "POST" and rec:
            f = request.form; act = f.get("act"); uid = f.get("pid", type=int)
            who = g.con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone() if uid else None
            if act == "finish":
                recovery.disarm(DATA); session.clear(); audit_event("recovery", "Recovery finished", "", user="(god-mode)"); return redirect(url_for("login"))
            if act == "god":
                session["god"] = {"t": time.time()}; audit_event("recovery", "God mode opened", "", user="(god-mode)")
                alert("security_change", "god mode was opened", "The hidden super-user (god mode) opened the portal on the laptop.")
                return redirect(url_for("admin_home"))
            if act == "unban":
                n = g.con.execute("DELETE FROM ip_rules WHERE action = 'block'").rowcount; save_setting("fw_mode", "open"); audit_event("recovery", "Removed all blocks", str(n), user="(god-mode)"); flash(f"Removed {n} blocks and set the firewall to open.", "ok")
            elif who and act == "reset":
                pw = f.get("password", ""); probs = security.password_problems(pw, who["username"], 10 if who["role"] != "student" else 8)
                if probs: flash("Please " + "; ".join(probs) + ".", "error")
                else:
                    g.con.execute("UPDATE users SET pw_hash = ?, session_version = session_version + 1, locked_until = NULL, failed_logins = 0, active = 1, blocked = 0, blocked_reason = NULL, pw_changed_at = ?, must_change_pw = ? WHERE id = ?",
                                  (generate_password_hash(pw), db.now(), 1 if f.get("must_change") else 0, who["id"]))
                    g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (who["id"],))
                    audit_event("recovery", "Reset password", f"{who['role']} {who['username']}", user="(god-mode)"); alert("security_change", f"the password for '{who['username']}' was reset by recovery", "The hidden recovery account reset this password.")
                    flash(f"New password set for {who['username']}.", "ok")
            elif who and act == "unlock":
                g.con.execute("UPDATE users SET locked_until = NULL, failed_logins = 0, active = 1, blocked = 0, blocked_reason = NULL WHERE id = ?", (who["id"],)); audit_event("recovery", "Unlocked account", who["username"], user="(god-mode)"); flash("Unlocked and unblocked.", "ok")
            elif who and act == "no2fa":
                g.con.execute("UPDATE users SET totp_enabled = 0, totp_secret = NULL, recovery_codes = NULL, sms_enabled = 0 WHERE id = ?", (who["id"],)); audit_event("recovery", "Turned off 2-step sign-in", who["username"], user="(god-mode)"); flash("2-step sign-in turned off.", "ok")
            elif who and act == "signout":
                g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (who["id"],)); audit_event("recovery", "Signed out everywhere", who["username"], user="(god-mode)"); flash("Signed out everywhere.", "ok")
            return redirect(url_for("recovery_console", token=token))
        parents = g.con.execute("SELECT * FROM users ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'parent' THEN 1 ELSE 2 END, username").fetchall() if session.get("rec") else []
        return render_template("recovery.html", signed_in=bool(session.get("rec")), parents=parents, now=db.now(), until=recovery.armed_until(DATA)[11:16])
