"""Student Desk: a home study portal for a student and a parent (Flask + SQLite)."""
import hashlib, traceback
import os, io, re, json, random, secrets, shutil, functools, datetime, time
from flask import Flask, g, session, request, redirect, url_for, render_template, abort, flash, send_file, jsonify
from .passwords import generate_password_hash, check_password_hash, dummy_check
from .fieldrules import whole_number
from . import db, content, excel_io, evaluator, mailer, config, backup, netsetup, security, audit, recovery, tracking, timekeeper, sms, otp, clientinfo, journal, versions
from . import v36 as _v36
from . import routes_v37 as _v37
from . import grading as _grading
from . import origin as _origin, guard as _guard, limits as _limits, pow as _pow
from . import tlsconf as _tls, certs as _certs

BASE = config.APP_DIR
SEED_DIR = os.path.join(BASE, "seed")
KINDS = ["Activity", "Homework", "Quiz", "Practice Test", "Practice"]
FAILED = {}  # username -> (count, first_failure_time)


def _same_folder(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def visitor_https(req=None):
    """HTTPS work (D5, D6): did the visitor's browser use HTTPS? On the tunnel listener cloudflared reaches the portal on this laptop, so
    Cloudflare's CF-Visitor header says how the visitor reached Cloudflare (only cloudflared can connect there, so it can be trusted)."""
    req = req or request
    if req.environ.get(_origin.LISTENER_KEY) == "tunnel":
        try: return (json.loads(req.headers.get("CF-Visitor") or "{}") or {}).get("scheme", "https") != "http"
        except (ValueError, AttributeError): return True
    return req.is_secure


from flask.sessions import SecureCookieSessionInterface


class PerRequestCookie(SecureCookieSessionInterface):
    """HTTPS work (D6): the sign-in cookie is marked Secure and named __Host-<name> (no Domain, Path=/) whenever the visitor uses HTTPS, so it
    is never sent over plain HTTP and can't be set by another site. Plain HTTP (the home HTTP port, or the internet when an admin allows it)
    keeps the old name, so nothing changes there; on HTTPS people sign in once more after the upgrade."""
    def get_cookie_name(self, app):
        name = app.config["SESSION_COOKIE_NAME"]
        try: return "__Host-" + name if visitor_https() else name
        except RuntimeError: return name
    def get_cookie_secure(self, app):
        try: return visitor_https()
        except RuntimeError: return bool(app.config.get("SESSION_COOKIE_SECURE"))
    def get_cookie_domain(self, app):
        try:
            if visitor_https(): return None                         # __Host- cookies must not name a domain
        except RuntimeError: pass
        return super().get_cookie_domain(app)


def create_app(db_path=None):
    app = Flask(__name__, template_folder=os.path.join(BASE, "templates"), static_folder=os.path.join(BASE, "static"))
    app.session_interface = PerRequestCookie()                    # HTTPS work (D6): Secure and __Host- on HTTPS, decided per request
    moved = None
    if config.PENDING_MOVE and (db_path is None or _same_folder(os.path.dirname(os.path.abspath(db_path)), config.PENDING_MOVE[0])):
        moved, moved_ok = config.move_data_folder()            # 38.0 R6: once, the folder from before 38.0 is copied into StudentDesk, checked, then used
        if db_path is not None and moved_ok: db_path = config.paths()["db"]
    if db_path is None:
        legacy = config.adopt_legacy_data()
        db_path = config.paths()["db"]
    else:
        legacy = None
    P = config.ensure_dirs(os.path.dirname(os.path.abspath(db_path)))
    MEDIA_DIR = P["media"]
    if not os.path.exists(P["secret"]):
        with open(P["secret"], "w") as f: f.write(secrets.token_hex(32))
    app.secret_key = open(P["secret"]).read().strip()
    _guard.reset()                                                          # 38.0: a new portal starts with empty detector windows
    notes = db.init(db_path) + ([legacy] if legacy else []) + ([moved] if moved else [])
    if moved:
        try: audit.AuditLog(os.path.join(P["data"], "logs")).write(category="system", action="Data folder moved to StudentDesk" if not config.PENDING_MOVE else "Data folder not moved", user="(start-up)", detail=moved)
        except Exception: pass
        if config.PENDING_MOVE:                                 # the move failed: the Error log keeps why, as well as the admin notice
            from . import problems as _pr
            try: _pr.record(P["data"], "system", "Moving the data folder to StudentDesk failed", shown=moved, user="(start-up)", area="DATAFOLDER")
            except Exception: pass
    boot = db.connect(db_path); bs = db.get_settings(boot, db_path)
    timekeeper.configure(bs.get("time_tz"), bs.get("ntp_offset") or 0, bs.get("ntp_apply") == "1")
    old_ver = boot.execute("SELECT value FROM settings WHERE key = 'app_version'").fetchone()
    if boot.execute("SELECT 1 FROM users LIMIT 1").fetchone() and (not old_ver or old_ver[0] != config.VERSION):
        try:
            bk = backup.make_backup(P["data"], f"before-version-{config.VERSION}")
            notes.append(f"Updated the portal to version {config.VERSION}. Everything was kept, and a backup was saved first ({os.path.basename(bk)}).")
            if old_ver: make_failsafe_admin(boot, P["data"], notes)
        except Exception as e:
            from . import friendly as _fr
            notes.append(f"Updated to version {config.VERSION}, but the safety backup before the update didn't work ({_fr.why(e)}). Make a backup now on Admin > Backups.")
    boot.execute("INSERT INTO settings(key, value) VALUES ('app_version', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (config.VERSION,))
    from . import timetable as _tt
    db.ensure_keys(boot)
    one_topic = ("FROM questions q JOIN questions src ON src.id = q.source_qid JOIN assessments x2 ON x2.id = src.assessment_id WHERE q.assessment_id = assessments.id AND x2.topic_id IS NOT NULL")
    boot.execute(f"UPDATE assessments SET topic_id = (SELECT MIN(x2.topic_id) {one_topic}) WHERE generated = 1 AND topic_id IS NULL AND (SELECT COUNT(DISTINCT x2.topic_id) {one_topic}) = 1"); boot.commit()
    seed_photo_timetable(boot, MEDIA_DIR); ensure_default_admin(boot, P["data"], notes); expire_temporary_admins(boot)
    stray = journal.clean_orphans(boot)
    if stray: AUD.write(category="system", action="Removed rows left behind by an earlier undo", user="(system)", detail=str(stray))
    from . import channels as _ch
    db.NOTIFY_HOOK = _ch.on_notice                                 # 38.0 (R3): every notice also goes to the recipients' chosen channels
    try: _ch.migrate_legacy(boot, db_path)                         # once: confirmed Telegram chats and phones copied, sealed; nothing deleted
    except Exception as e:
        from . import friendly as _fr
        notes.append("The notification channels couldn't be set up from the old sign-in code settings (" + _fr.why(e) + "). People can connect them under My account > Notifications.")
    for n in notes: db.notify(boot, n, audience="admin")          # upgrades, failsafe admin, database: admins only
    from . import offsite as _off
    _off.tidy_settings(boot, db_path)                              # old single-destination setting converted; destinations that aren't set up are switched off
    for n in _tls.tidy_settings(boot, db_path): db.notify(boot, n, "/parent/network", audience="admin")    # HTTPS work: once, older internet setups keep working
    boot.commit(); bs = db.get_settings(boot, db_path); boot.close()
    secure_cookie = bs.get("https") == "1"                       # 38.0: through the tunnel the cookie is marked Secure per request (after_request)
    app.config.update(MAX_CONTENT_LENGTH=40 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=secure_cookie,
                      PERMANENT_SESSION_LIFETIME=datetime.timedelta(days=14), DB_PATH=db_path, PATHS=P, MEDIA_DIR=MEDIA_DIR)
    # 38.0 (V38-B1): no ProxyFix. Forwarding headers are trusted only on the tunnel listener, and only CF-Connecting-IP (studyportal/origin.py).
    AUD = audit.AuditLog(os.path.join(P["data"], "logs")); app.config["AUDIT"] = AUD
    from . import problems
    try: problems.tidy(P["data"], bs, AUD)                        # audit log and error log older than the admin's choice (default 182 days)
    except Exception: pass
    AUD.write(category="system", action="Portal started", user="(system)", detail=f"version {config.VERSION}")
    backfill_error_log(db_path, P["data"], AUD); backfill_from_history(db_path, P["data"], AUD)
    try:                                                    # corrections to the built-in question bank (version 35): applied once, safely
        from . import bank_fixes as _bf
        _c = db.connect(db_path); _done, _wait = _bf.apply(_c); _c.commit(); _c.close()
        if _done: AUD.write(category="content", action="Corrected built-in questions", detail=f"{len(_done)} correction(s): " + ", ".join(_done))
    except Exception as _e:
        import logging; logging.getLogger("studentdesk").error("Question bank corrections failed: %s", _e)

    def record_here(kind, title, shown="", technical="", code="", status="", extra=None, area=None):
        """Records an error someone saw on a page: who, where, what they were shown, and the technical part."""
        from . import problems
        try:
            u = g.get("user"); ep = request.endpoint or ""
            ex = dict(extra or {})
            if u is None and ep in ("login", "login_code", "login_2fa", "setup") and request.form.get("username"): ex["attempted username"] = request.form.get("username", "")[:60]
            vals = _v36.sensitive_values(request.form) if request and request.method == "POST" else []
            title, shown, technical = _v36.scrub(title, vals), _v36.scrub(shown, vals), _v36.scrub(technical, vals)
            ex = {k: _v36.scrub(v, vals) for k, v in ex.items()}
            eid = problems.record(P["data"], kind, title, shown=shown, technical=technical, code=code, area=area or problems.area_of(ep or request.path.strip("/").split("/")[0]),
                                  user=(u["username"] if u is not None else "(signed out)"), role=(u["role"] if u is not None else ""), ip=g.get("ip", ""), method=request.method,
                                  path=_v36.scrub(request.full_path.rstrip("?"), vals)[:300] if request else "", status=status, extra=ex)
            g.setdefault("recorded_msgs", set()).add(shown)
            return eid
        except Exception: return ""
    app.config["RECORD"] = record_here

    import logging as _logging
    class _ScrubSecrets(_logging.Filter):
        """Exceptions written to the server log: values typed into password fields, tokens and secrets are removed first."""
        def filter(self, record):
            try:
                from flask import has_request_context
                vals = _v36.sensitive_values(request.form) if has_request_context() and request.method == "POST" else []
                if record.exc_info and not record.exc_text: record.exc_text = _v36.scrub(_logging.Formatter().formatException(record.exc_info), vals)
                msg = _v36.scrub(record.getMessage(), vals); record.msg, record.args = msg, ()
            except Exception: pass
            return True
    app.logger.addFilter(_ScrubSecrets())

    from flask import message_flashed
    def on_flash(sender, message, category, **kw):
        """Every error message shown to anyone goes into the error log, unless it was already recorded with its technical detail."""
        if category != "error" or message in g.get("recorded_msgs", set()): return
        record_here("input", message, shown=message, technical=f"Shown after {request.method} {request.path} (no technical error: what was sent wasn't accepted).", status=200)
    message_flashed.connect(on_flash, app, weak=False)          # kept for the app's lifetime (a weak link would be dropped after start-up)

    def mail_failed(info, to, subject):
        from . import problems
        problems.record(P["data"], "operation", "An email couldn't be sent", shown=info, technical=f"To: {to}\nSubject: {subject}\n{info}", user="(background)", area="EMAIL")
    mailer.ON_FAIL = mail_failed
    LIMIT = security.RateLimiter(); HOSTS = {"t": 0, "ips": []}
    BUCKETS = _limits.Buckets(); LIMITED = {}; app.config["BUCKETS"] = BUCKETS; app.config["LIMITED_REF"] = LIMITED
    POW_ENDPOINTS = {"login_code": "code", "forgot_password": "reset", "activate_resend": "activate", "reset_password": "reset", "reset_assigned_password": "reset", "activate": "activate"}
    if not app.config.get("TESTING_NO_THREADS") and config.env("NO_THREADS") != "1":
        backup.start_daily_backups(P["data"]); netsetup.start_duckdns_updater(db_path)
        from . import reports
        reports.start_weekly_reports(db_path)
        from . import offsite
        offsite.start_schedule(db_path); problems.start_tidying(db_path, AUD)
    app.jinja_env.globals.update(md=content.md, pct=pct, fmt_time=fmt_time, fmt_secs=fmt_secs, fmt_mmss=fmt_mmss, grid_time=grid_time)
    from . import problems as _probs
    app.jinja_env.globals["err_summary"] = _probs.summary
    app.jinja_env.globals["portal_version"] = config.VERSION

    def plural(n, one, many=None):
        """'1 day', '2 days', '0 days', '2.5 marks' (n can be a number or a number already formatted as text)."""
        try: v = float(str(n).replace(",", ""))
        except ValueError: return f"{n} {many or one + 's'}"
        return f"{n} {one if v == 1 else (many or one + 's')}"
    app.jinja_env.filters["plural"] = plural
    app.config["PLURAL"] = plural
    from . import themes as _themes

    @app.context_processor
    def theme_context():
        """The colour scheme for this page: the person's own choice, else the one kept in this browser session, else the portal's default,
        else the Student Desk brand scheme. Only known schemes are ever used (anything else falls back safely)."""
        from flask import session
        from . import learning as _l
        u = g.get("user"); pr = _l.prefs(u) if u is not None else {"theme": "auto", "scheme": "portal"}
        portal = _themes.valid((g.get("settings") or {}).get("ui_theme")) or _themes.DEFAULT
        chosen = _themes.valid(pr.get("scheme")) or _themes.valid(session.get("theme")) or portal
        t, mode, dark = _themes.resolve(chosen, pr.get("theme"), portal)
        return {"active_theme": t, "theme_mode": mode, "theme_dark": dark, "chosen_theme": chosen, "portal_theme": portal,
                "available_themes": list(_themes.NAMES.items()), "theme_names": _themes.NAMES}


    PAGE_HELP = {"student_home": "getting-started", "find_tests": "maketest", "timetable_page": "revision-plan", "student_progress": "my-progress", "student_flashcards": "flashcards",
                 "work_list": "work-list", "summary": "fix-it", "fix_it": "fix-it", "take": "exam-technique", "parent_home": "week-summary", "parent_students": "child-tabs",
                 "parent_set_test": "scheduled-work", "parent_assignments": "scheduled-work", "parent_assignment_edit": "scheduled-work", "parent_surprise": "surprise", "parent_timers": "timers",
                 "parent_marking": "evaluate-work", "parent_quick_mark": "quick-marking", "parent_corrections": "fix-it", "parent_results": "evaluate-work", "parent_progress": "mastery-map",
                 "parent_content": "content", "parent_time": "time-idle", "jump": "test-ids", "parent_upload_preview": "upload-checks", "question_search": "question-search", "question_edit": "question-edit", "parent_upload_eval": "excel-round-trip", "notifications": "notices", "account": "display-reading", "account_2fa": "twostep", "settings_claude": "claude-limit", "forgot_password": "forgot-password", "reset_password": "forgot-password", "reset_assigned_password": "password-set-link","activate": "account-activation", "activate_resend": "account-activation", "settings_email": "email-permissions",
                 "admin_home": "admin-navigation", "admin_health": "health", "admin_errors": "error-review", "parent_audit": "admin-audit", "parent_backups": "delete-backups", "admin_offsite": "backup-plan",
                 "parent_security": "log-retention", "admin_users": "admin-navigation",
                 "student_attempts": "past-attempts", "parent_attempt": "review-page", "admin_general": "portal-general",
                 "admin_security_feed": "security-feed", "admin_under_attack": "under-attack", "admin_security_recovery": "security-recovery", "parent_network": "home-range", "parent_firewall": "access-modes",
                 "account_notifications": "notifications-channels", "account_notifications_child": "notification-locks", "admin_otp": "admin-senders", "verify_email": "channel-email"}
    def page_help(endpoint):
        from . import help_content as _hc
        ids = {x_["id"] for x_ in _hc.for_role(caps(g.get("user")))}; aid = PAGE_HELP.get(endpoint or "")      # 38.0 (D38-29): only an article this reader may see
        if aid in ids: return (aid, "")
        words = (endpoint or "").replace("parent_", "").replace("admin_", "").replace("student_", "").replace("_", " ")
        return ("", words)
    app.jinja_env.globals["page_help"] = page_help
    from . import qr as _qr
    app.jinja_env.globals["qr_svg"] = _qr.svg

    # ------------------------------------------------------------------ plumbing
    def req_details():
        if not request: return {}
        ip = g.get("ip", ""); c = clientinfo.describe(ip, security.is_private(ip)) if ip else {}
        return {"mac": c.get("mac", ""), "device": c.get("host", ""), "client": clientinfo.agent_summary(request.headers.get("User-Agent", "")),
                "server": clientinfo.SERVER["name"], "port": request.environ.get("REMOTE_PORT", ""), "session": (g.sess["id"][:10] if g.get("sess") else ""),
                "forwarded": request.headers.get("X-Forwarded-For", "")[:150], "referrer": _v37.scrub_link_path(request.headers.get("Referer", ""))[:150]}

    def audit_event(category, action, detail="", status="", user=None):
        u = user if user is not None else (g.user["username"] if g.get("user") is not None else ("(recovery)" if session.get("rec") else ""))
        detail = _v36.scrub(detail, _v36.sensitive_values(request.form) if request and request.method == "POST" else [])
        AUD.write(category=category, action=action, detail=detail, status=status, user=u, role=(g.user["role"] if g.get("user") is not None else ""),
                  ip=g.get("ip", ""), method=request.method if request else "", path=request.path if request else "", agent=request.headers.get("User-Agent", "") if request else "", **req_details())

    def admin_emails():
        rows = g.con.execute("SELECT email FROM users WHERE active = 1 AND COALESCE(email, '') != '' AND (role = 'admin' OR (role = 'parent' AND admin_rights = 1))").fetchall()
        return ", ".join(sorted({r["email"] for r in rows} | ({g.settings["parent_email"]} if g.settings.get("parent_email") else set())))

    def parent_emails(student_id):
        rows = g.con.execute("SELECT u.email FROM users u JOIN parent_links l ON l.parent_id = u.id WHERE l.student_id = ? AND u.active = 1 AND COALESCE(u.email, '') != ''", (student_id,)).fetchall()
        return ", ".join(sorted({r["email"] for r in rows})) or g.settings.get("parent_email", "")

    def security_emails():
        """Security alerts go to admins only (38.0, V38-B11): never to every parent of every family."""
        rows = g.con.execute("SELECT email FROM users WHERE active = 1 AND COALESCE(email, '') != '' AND role = 'admin' AND COALESCE(user_type, '') != 'auditor'").fetchall()
        return ", ".join(sorted({r["email"] for r in rows}))

    def owner_emails(uid):
        """The account's own address, and for a student their own parents' (alerts about their own account only)."""
        u = g.con.execute("SELECT id, role, email FROM users WHERE id = ?", (uid,)).fetchone()
        if not u: return set()
        out = {u["email"]} if (u["email"] or "").strip() else set()
        if u["role"] == "student": out |= {e.strip() for e in parent_emails(u["id"]).split(",") if e.strip()}
        return out

    ALERTED = {}
    def alert(kind, subject, body, owner_id=None, severity="warning"):
        """Tells the admins (and, for an alert about one account, its owner) once: the same alert within alert_min_minutes is counted in the
        security feed instead of sent again, so a distributed attack can't flood the mailbox."""
        st = g.settings; key = (kind, subject); now = time.time(); quiet = int(st.get("alert_min_minutes") or 10) * 60
        _guard.event(g.con, kind, severity, g.get("ip", ""), owner_id, subject + ". " + body[:300], dedup=f"alert:{kind}:{subject}"[:200])
        if now - ALERTED.get(key, 0) < quiet: return
        ALERTED[key] = now
        if len(ALERTED) > 5000: ALERTED.clear()
        to = {e.strip() for e in security_emails().split(",") if e.strip()} | (owner_emails(owner_id) if owner_id else set())
        if st.get(f"alert_{kind}", "1") == "1" and to:
            mailer.send_in_background(st, ", ".join(sorted(to)), f"{st.get('portal_name', 'Student Desk')} security: {subject}", body + f"\n\nTime: {db.now()}\nIP address: {g.get('ip', '')}")
        db.notify(g.con, f"Security: {subject}", "/parent/security", audience="admin")

    SUSP = {}

    def block_ip(reason, minutes=None):
        """Blocks the request's address. 38.0: bans escalate (15 minutes, 1 hour, 24 hours for repeat offenders within a week); only an
        admin makes one permanent, unless the old 'until an admin unblocks it' setting is still switched on. The laptop is never blocked."""
        if g.get("origin") == "laptop": return False
        until_admin = g.settings.get("fw_block_until_admin", "0") == "1"
        mins = max(int(minutes or 0), _guard.ban_minutes(g.con, g.ip))
        if security.ban(g.con, g.ip, mins, reason, until_admin=until_admin):
            audit_event("firewall", "Blocked address: " + reason, g.ip, 403)
            alert("ban", f"blocked {g.ip}: {reason}", f"The address {g.ip} was blocked ({reason})." + (" It stays blocked until an admin unblocks it (Admin > Firewall)." if until_admin else f" The block lasts {_fmt_minutes(mins)}; an admin can lift it or make it permanent (Admin > Firewall)."))
            return True
        return False

    def _fmt_minutes(m):
        return f"{m // 1440} day{'s' if m // 1440 != 1 else ''}" if m >= 1440 and m % 1440 == 0 else (f"{m // 60} hour{'s' if m // 60 != 1 else ''}" if m >= 60 and m % 60 == 0 else f"{m} minutes")

    def user_access(u):
        """'internet' or 'home' for an account (38.0 access modes). Default and temporary admins are home only, whatever is set."""
        if u is None: return "home"
        if u["role"] == "god": return "laptop"
        if (u["default_account"] if "default_account" in u.keys() else 0) or (u["auto_created"] if "auto_created" in u.keys() else None): return "home"
        m = u["access_mode"] if "access_mode" in u.keys() else None
        return m if m in ("home", "internet") else "home"
    app.config["USER_ACCESS"] = user_access

    def block_account(uid, reason):
        u = g.con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not u or u["blocked"]: return
        g.con.execute("UPDATE users SET blocked = 1, blocked_reason = ? WHERE id = ?", (f"{db.now()[:16]}: {reason}", uid))
        g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (uid,)); g.con.commit()
        audit_event("security", "Blocked account", f"{u['username']}: {reason}", 403, user=u["username"])
        alert("lockout", f"account '{u['username']}' blocked: {reason}", f"For safety, the account '{u['username']}' was blocked ({reason}). Only an admin can unblock it (Admin > Users).", owner_id=uid)   # V38-K5: about one account, so its owner is told too

    def suspicious(kind, detail=""):
        """Counts warning signs; past the limit, the account (or address) is blocked until an admin unblocks it."""
        if g.get("user") is None or g.user["role"] == "god": return
        key = (kind, g.user["id"]); now = time.time(); q = [t for t in SUSP.get(key, []) if now - t < 600] + [now]; SUSP[key] = q
        limit = int(g.settings.get("susp_forbidden_max") or 5)
        if len(q) >= limit: block_account(g.user["id"], f"{len(q)} attempts to open pages it isn't allowed to ({detail[:60]})"); SUSP.pop(key, None)

    def allowed_hosts():
        if time.time() - HOSTS["t"] > 60: HOSTS["ips"] = netsetup.local_ips(); HOSTS["t"] = time.time()
        st = g.settings
        import socket
        me = socket.gethostname().lower()
        names = {"localhost", "127.0.0.1", "::1", me, me + ".local", me.split(".")[0]} | set(HOSTS["ips"]) | {x.strip().lower() for x in [st.get("portal_fqdn", ""), st.get("public_host", ""), st.get("acme_domain", ""), st.get("duckdns_domain", "")] + st.get("allowed_hosts_extra", "").split(",") if x.strip()}
        return names

    BLOCK_CODES = {"Access blocked": ("security", "SE-FIREWALL"), "Slow down": ("security", "SE-429"), "Account blocked": ("security", "SE-ACCOUNT-BLOCKED"),
                   "Home network only": ("access", "AC-HOME-ONLY"), "Available at home only": ("access", "AC-HOME-ONLY"), "Study time is over": ("access", "AC-STUDY-HOURS"),
                   "2-step sign-in needed": ("security", "SE-2STEP-NEEDED"), "View only": ("access", "AC-VIEW-ONLY"), "Not available": ("access", "AC-TEMP-ADMIN"),
                   "Not found": ("security", "SE-TRAP"), "Unknown address": ("security", "SE-HOST"), "HTTPS only": ("security", "SE-HTTPS-ONLY")}

    def blocked(title, text, code):
        kind, ecode = BLOCK_CODES.get(title, ("access", f"AC-{code}"))
        if not g.get("skip_audit"): record_here(kind, title, shown=text, code=ecode, status=code, technical=f"Refused before the page was opened: {title} ({code}).")
        return render_template("blocked.html", title=title, text=text, ecode=ecode), code

    GOD = {"id": 0, "username": "(god-mode)", "name": "God mode", "role": "god", "totp_enabled": 1, "must_change_pw": 0, "admin_rights": 1, "session_version": 1, "active": 1,
           "blocked": 0, "blocked_reason": None, "year": None, "show_earlier_years": 1, "otp_channel": None, "otp_target": None, "description": "Super user", "default_account": 0,
           "user_type": "god", "expires_at": None, "auto_created": None, "exam_strict": 1, "repeat_mistakes": 1, "self_mode": "practice",
           "email": "", "phone": "", "tz": "", "sms_enabled": 0, "pw_hash": "", "last_login_at": "", "last_login_ip": "", "locked_until": None, "recovery_codes": None, "totp_secret": None}

    VIEWER_POST_OK = {"logout", "password", "account", "account_codes", "account_2fa", "help_ask", "notes_seen", "settings_email", "account_notifications", "verify_email", "telegram_webhook",
                      "account_display", "account_calendar", "theme_switch",                          # SD-006: the relative's own display and calendar choices
                      "login", "login_code", "login_2fa", "forgot_password", "activate_resend", "activate", "reset_password", "reset_assigned_password",
                      "setup", "setup_restore", "recovery_console"}                                   # SD-006: sign-in and password-link pages answer as for anyone
    VIEWER_NO = {"parent_set_test", "parent_surprise", "parent_surprise_preview", "parent_upload_eval", "parent_timetables", "parent_timetable_edit", "admin_time", "undo_page", "parent_timers", "parent_marking", "parent_corrections", "parent_quick_mark", "parent_assignment_edit"}
    STUDENT_ANYTIME = {"take", "save", "summary", "status", "logout", "password", "account_2fa", "media", "static", "home"}

    def safe_host(fallback=""):
        """The host name the visitor used, when it is one of the portal's own names; otherwise the fallback (never an address someone else chose)."""
        h = (request.host or "")
        h = h[1:].split("]")[0] if h.startswith("[") else h.rsplit(":", 1)[0]
        h = h.strip().lower()
        if h and h in allowed_hosts(): return f"[{h}]" if ":" in h else h
        return fallback

    def https_rules(st):
        g.visitor_https = secure = visitor_https()
        if secure or request.path.startswith("/.well-known/acme-challenge/"): return None
        path = request.full_path if request.query_string else request.path
        if g.origin == "internet" and st.get("internet_mode", "off") != "off":      # internet access off: the home rules (home-only accounts, 2-step) apply as before
            pol = _tls.http_policy(st)
            if pol == "allow": return None
            public = (st.get("public_host") or st.get("acme_domain") or "").strip().lower()
            host = safe_host(public) if g.via in ("inet", "tunnel") else public      # on the home port, send internet visitors to the public name
            p_ = _tls.port_of(st.get("internet_https_port"), 443)
            https_there = g.via == "tunnel" or _tls.direct_on(st) or (g.via == "lan" and _tls.tunnel_on(st))
            if pol == "redirect" and request.method in ("GET", "HEAD") and host and https_there:
                port_ = "" if g.via == "tunnel" or p_ == 443 or (g.via == "lan" and not _tls.direct_on(st)) else f":{p_}"
                return redirect(f"https://{host}{port_}{path}", 308)
            audit_event("firewall", "Refused plain HTTP from the internet", f"{request.method} {request.path[:100]}", 403); g.con.commit(); g.skip_audit = True
            return blocked("HTTPS only", "This portal is only available over HTTPS from the internet. Open it with https:// at the start of its address.", 403)
        if g.origin == "home" and g.via == "lan" and st.get("home_redirect") == "1" and request.method in ("GET", "HEAD"):
            hp = _tls.home_https_separate(st)
            host = safe_host()
            if hp and host: return redirect(f"https://{host}:{hp}{path}", 308)
        return None

    def hsts_wanted(st):
        """HTTPS work (D6): HSTS only on HTTPS to the internet name, and only while plain HTTP from the internet isn't allowed. Never on home
        addresses or the home name, where the HTTP port must keep working."""
        if not g.get("visitor_https") or _tls.http_policy(st) == "allow" or not _tls.internet_on(st): return False
        if g.get("via") in ("inet", "tunnel"): return True
        h = (request.host or "").rsplit(":", 1)[0].strip("[]").lower()
        names = {x.strip().lower() for x in (st.get("public_host"), st.get("acme_domain"), st.get("duckdns_domain")) if x}
        return bool(h) and h in names and h != (st.get("portal_fqdn") or "").lower()

    @app.before_request
    def before():
        g.t0 = time.time(); g.ip = request.remote_addr or ""
        g.con = db.connect(app.config["DB_PATH"])
        g.settings = st = db.get_settings(g.con, app.config["DB_PATH"])
        g.user = None; g.sess = None
        # 0. where the request comes from: the laptop, the home network or the internet (38.0, V38-B1; studyportal/origin.py)
        security.CURRENT = st
        o = _origin.classify(request.environ, request.headers, request.remote_addr, st)
        g.ip, g.origin, g.via = o["ip"], o["origin"], o["via"]
        if o["problem"] == "no-visitor-address":
            audit_event("firewall", "Refused: tunnel request without a visitor address", "", 400); g.con.commit(); g.skip_audit = True
            return blocked("Not available", "This request didn't come through the portal's Cloudflare Tunnel properly.", 400)
        if o["problem"] == "forwarded-to-lan" and time.time() - app.config.get("FWD_WARNED", 0) > 600:
            app.config["FWD_WARNED"] = time.time()
            _guard.event(g.con, "config", "warning", g.ip, None, "Requests from this laptop carry forwarding headers (" + ", ".join(o["forwarded"]) + "): cloudflared or another proxy "
                         "still points at the home-network port. They're treated as internet traffic. Point cloudflared at the tunnel port shown on Admin > Network.", dedup="config:forwarded-to-lan")
        loop = g.origin == "laptop"
        # 1. portal firewall
        ok, why = security.firewall_decision(g.con, st, g.ip, request.path, g.origin)
        if not ok:
            audit_event("firewall", "Blocked request", why, 403); g.con.commit(); g.skip_audit = True
            return blocked("Access blocked", "This device isn't allowed to use the portal.", 403)
        allow_listed = loop or security.matching_rule(g.con, g.ip, "allow") is not None
        # 2. traps for hacking tools that probe for common weaknesses
        if st.get("fw_traps", "1") == "1" and security.is_trap(request.path) and not allow_listed:
            mins = int(st.get("fw_ban_minutes") or 60)
            _guard.probe_hit(st, g.ip)
            block_ip(f"probed {request.path[:60]} (hacking-tool trap)", mins)
            g.con.commit(); g.skip_audit = True
            return blocked("Not found", "That page doesn't exist.", 404)
        # 3. rate limit
        lim = int(st.get("fw_rate_per_min") or 300)
        if st.get("fw_enabled", "1") == "1" and not allow_listed:
            ok, n = LIMIT.hit(g.ip, lim)
            if not ok:
                if n > lim * 3: block_ip(f"{n} requests in a minute (flood)")
                g.con.commit(); g.skip_audit = n > lim + 5
                return blocked("Slow down", "Too many requests from this device. Wait a minute and try again.", 429)
        # 4. only answer to this portal's own names (stops DNS-rebinding and host-header tricks)
        if st.get("fw_host_check", "1") == "1" and request.host:
            host = request.host.rsplit(":", 1)[0].strip("[]").lower() if not request.host.startswith("[") else request.host[1:].split("]")[0].lower()
            if host not in allowed_hosts():
                audit_event("firewall", "Refused unknown host name", request.host[:100], 400); g.con.commit(); g.skip_audit = True
                return blocked("Unknown address", "Open the portal using its usual address.", 400)
        # 4a. HTTPS work (D5, D2): plain HTTP from the internet follows the admin's choice (send to HTTPS, refuse, or allow); the home
        # network can be sent to the home HTTPS port. Let's Encrypt's checks are always answered. The laptop itself is never redirected.
        sent = https_rules(st)
        if sent is not None: return sent
        if request.endpoint == "static": return None
        # 5. server-side sessions with idle and absolute time-outs (god mode: only on the laptop, only while recovery is on)
        gm = session.get("god")
        if gm:
            if loop and recovery.armed(P["data"]) and time.time() - gm.get("t", 0) < 3600 and time.time() - gm.get("last", gm.get("t", 0)) < min(600, int(st.get("sec_idle_minutes") or 30) * 60):
                g.user = GOD; gm["last"] = time.time(); session["god"] = gm        # ends after 10 idle minutes
            else:
                session.pop("god", None); audit_event("recovery", "God mode ended", "", user="(god-mode)")
        sid = session.get("sid") if g.user is None else None
        if sid:
            row = g.con.execute("SELECT s.*, u.active, u.session_version FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.id = ?", (security.hash_token(sid),)).fetchone()
            now = timekeeper.now(); why = ""
            if row:                                               # V38-B28: corrected for clock changes, so the change isn't an hour of idling
                idle_s = timekeeper.seconds_since(row["last_seen"], row["seen_tzoff"] if "seen_tzoff" in row.keys() else None)
                age_s = timekeeper.seconds_since(row["created_at"], row["created_tzoff"] if "created_tzoff" in row.keys() else None)
            if not row: why = "unknown session"
            elif row["revoked"]: why = "session was signed out"
            elif not row["active"]: why = "account switched off"
            elif row["version"] != row["session_version"]: why = "password changed"
            elif idle_s > int(st.get("sec_idle_minutes") or 30) * 60: why = "idle time-out"
            elif age_s > int(st.get("sec_session_hours") or 24) * 3600: why = "session too old"
            if why:
                if row: g.con.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (row["id"],))
                session.pop("sid", None); audit_event("auth", "Session ended", why); g.con.commit()
                if request.endpoint not in ("login", "setup"): flash("Your session has expired. Please sign in again." if why != "idle time-out" else "You were signed out after a period without activity.", "ok")
            else:
                g.user = g.con.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone(); g.sess = row
                if idle_s > 60:
                    if not request.headers.get("X-Session-Check"):          # the page's own "still signed in?" check isn't activity
                        g.con.execute("UPDATE sessions SET last_seen = ?, seen_tzoff = ?, ip = ? WHERE id = ?", (db.now(), timekeeper.offset_minutes(), g.ip, row["id"]))
                        g.con.commit()          # V38-B48 (SD-043): saved at once, so the page isn't built holding the database's write lock (other writers waited, then failed)
        # 6. forms must come from the portal itself (CSRF). Telegram's webhook has its own secret token instead (routes_v38_channels, D38-7).
        if request.method == "POST" and request.endpoint != "telegram_webhook":
            token = request.form.get("csrf") or request.headers.get("X-CSRF")
            if not token or not secrets.compare_digest(str(token).encode(), str(session.get("csrf") or "").encode()):    # 38.0: constant-time
                audit_event("security", "Rejected form without a valid token", "", 400)
                key = ("csrf", g.ip); now = time.time(); q = [t for t in SUSP.get(key, []) if now - t < 600] + [now]; SUSP[key] = q
                if len(q) >= 10 and not (security.parse_ip(g.ip) and security.parse_ip(g.ip).is_loopback): block_ip("10 forged or expired forms in 10 minutes")
                g.con.commit()
                abort(400, "This form was open too long (or was opened in another tab or before you signed in again), so it couldn't be sent and nothing was changed. Go back, refresh the page and try again.")
        # 6a. the browser check on code, reset and activation forms (the sign-in form does its own, so failures count as wrong passwords)
        if request.method == "POST" and request.endpoint in POW_ENDPOINTS and not allow_listed and not pow_passed(POW_ENDPOINTS[request.endpoint], request.form.get("username")):
            g.con.commit()
            flash("The quick browser check didn't finish, so nothing was sent or changed. Wait a moment and try again (JavaScript must be switched on).", "error")
            return redirect(request.full_path.rstrip("?"))
        # 6b. rate limits by address, account and kind of page (38.0): sign-in, codes, search, uploads, downloads and Claude
        if st.get("rl_enabled", "1") == "1" and not allow_listed:
            acct = (request.form.get("username") if request.method == "POST" else None) or (g.user["username"] if g.user is not None and g.user["role"] != "god" else None)
            ok, wait, grp = _limits.check(BUCKETS, request.endpoint, request.method, g.ip, acct, scale=0.5 if _guard.strict(st) else 1.0,
                                          scope="internet" if g.get("origin") == "internet" else "home")      # V38-B12
            if not ok:
                if time.time() - LIMITED.get((g.ip, grp), 0) > 60:
                    LIMITED[(g.ip, grp)] = time.time(); audit_event("firewall", f"Rate limit: {grp}", f"retry after {wait} s", 429)
                    if len(LIMITED) > 5000: LIMITED.clear()
                g.con.commit(); g.skip_audit = True
                html_, code_ = blocked("Slow down", f"Too many tries on this kind of page. Wait {wait} second{'s' if wait != 1 else ''} and try again.", 429)
                r_ = app.make_response((html_, code_)); r_.headers["Retry-After"] = str(wait); return r_
        if request.endpoint in ("home", None) and setup_open(): return redirect(url_for("setup"))
        if g.user is None: return None
        ep = request.endpoint or ""
        # 6c. maintenance mode (Admin > Security > Under attack): only admins and the laptop
        if st.get("sec_maintenance") == "1" and not loop and g.user["role"] != "god" and "admin" not in caps(g.user) and ep not in ("logout", "static", "ping"):
            return blocked("Down for maintenance", "The portal is closed for a short while for maintenance. Please try again later.", 503)
        if g.user["role"] != "god" and g.user["blocked"]:
            if g.sess: g.con.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (g.sess["id"],))
            session.pop("sid", None); g.con.commit()
            return blocked("Account blocked", "This account has been blocked for safety. Please ask the admin to unblock it.", 403)
        # 7. who may use the portal from where and when
        if g.user["role"] != "god" and not security.at_home() and user_access(g.user) != "internet":
            audit_event("firewall", "Internet access refused: home network only", g.ip, 403)
            step_up, ban_ = _guard.violation(st, g.ip, g.origin)
            if g.sess: g.con.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (g.sess["id"],))
            session.pop("sid", None)
            if ban_ and not allow_listed: block_ip("repeated access from the internet to home-only accounts")
            g.con.commit()
            return blocked("Home network only", "This account can only be used on the home network. Ask a parent or the admin if you need it away from home.", 403)
        if g.user["role"] == "student":
            if ep not in STUDENT_ANYTIME and not study_time_now(st):
                return blocked("Study time is over", f"The portal is open from {st.get('student_from')} to {st.get('student_to')}. Unfinished work you've started can still be handed in.", 403)
        # 8. from the internet, every account must use an authenticator app (2-step sign-in)
        if g.user["role"] != "god" and not security.at_home() and not g.user["totp_enabled"]:
            if g.sess: g.con.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (g.sess["id"],))
            session.pop("sid", None); audit_event("security", "Internet access without 2-step sign-in refused", g.ip, 403); g.con.commit()
            return blocked("2-step sign-in needed", "To use the portal from outside the home, set up 2-step sign-in with an authenticator app first, at home.", 403)
        # 8a. during an exam (practice and surprise tests), the rest of the portal is closed, like an exam hall
        if g.user["role"] == "student" and ep not in EXAM_OK:
            ex = g.con.execute("SELECT id FROM attempts WHERE student_id = ? AND status = 'in_progress' AND mode = 'exam' LIMIT 1", (g.user["id"],)).fetchone()
            if ex: return redirect(url_for("take", tid=ex["id"]))
        # 8a2. god mode has no account of its own
        if g.user["role"] == "god" and ep in ("account", "account_2fa", "password", "account_codes"):
            flash("God mode has no account of its own: its details are set on the laptop (see the private super-admin guide).", "error"); return redirect(url_for("admin_home"))
        # 8b. view-only relatives can look, never change
        if g.user["role"] == "parent" and g.user["user_type"] == "viewer" and ((request.method == "POST" and ep not in VIEWER_POST_OK) or ep in VIEWER_NO):
            audit_event("security", "Refused: view-only account", ep, 403); return blocked("View only", "This account can see progress and timetables, but can't change anything.", 403)
        # 8c. temporary admins (default or upgrade failsafe) only from home, and only until they expire
        if g.user["auto_created"] and (not security.at_home() or (g.user["expires_at"] and g.user["expires_at"] < db.now())):
            session.pop("sid", None); return blocked("Not available", "This temporary admin account works only on the home network and only for a limited time.", 403)
        # 9a. every account needs an email address (for notifications and sign-in codes) and a description
        if g.user["role"] != "god" and (not (g.user["email"] or "").strip() or not (g.user["description"] or "").strip()) and ep not in ("account", "logout", "password", "media", "help_page", "forgot_password", "reset_password", "reset_assigned_password"):
            flash("Please add your email address and a short description of yourself to continue.", "error"); return redirect(url_for("account"))
        # 9. required step: a new password
        if g.user["must_change_pw"] and ep not in ("password", "logout", "media", "forgot_password", "reset_password", "reset_assigned_password", "help_page"):
            flash("Please choose a new password to continue.", "ok"); return redirect(url_for("password"))

    def study_time_now(st):
        now = timekeeper.now()
        if str(now.weekday()) not in (st.get("student_days") or "0123456"): return False
        return (st.get("student_from") or "00:00") <= now.strftime("%H:%M") <= (st.get("student_to") or "23:59")

    @app.after_request
    def headers(resp):
        if not g.get("skip_audit") and (request.endpoint != "static" or resp.status_code >= 400) and g.get("t0"):
            AUD.write(category="request", action=f"{request.method} {request.endpoint or _v37.scrub_link_path(request.path)[:60]}", detail=f"{int((time.time() - g.t0) * 1000)} ms",
                      status=resp.status_code, user=g.user["username"] if g.get("user") is not None else ("(recovery)" if session.get("rec") else ""),
                      role=g.user["role"] if g.get("user") is not None else "", ip=g.get("ip", ""), method=request.method, path=_v37.scrub_link_path(request.path)[:200], agent=request.headers.get("User-Agent", ""), **req_details())
        if 300 <= resp.status_code < 400 and resp.headers.get("Location"):
            from urllib.parse import urlparse
            loc = urlparse(resp.headers["Location"]); here = (request.host or "").lower()
            if loc.netloc and loc.netloc.lower() != here and loc.hostname and loc.hostname.lower() not in allowed_hosts():
                audit_event("security", "Refused a redirect to another site", resp.headers["Location"][:150], 302); resp.headers["Location"] = url_for("home")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if request.endpoint != "static": resp.headers.setdefault("Cache-Control", "no-store")
        resp.headers.pop("Server", None)
        # V38-B32 (SD-037): base-uri and form-action don't fall back to default-src, so they are set too: no <base> pointing elsewhere, forms post only here
        resp.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if g.get("settings") is not None and hsts_wanted(g.settings): resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")    # HTTPS work (D6)
        if g.get("via") == "tunnel":                       # 38.0: through the tunnel the visitor uses HTTPS, so the cookie is sent over HTTPS only
            cookies = resp.headers.getlist("Set-Cookie")
            if cookies:
                resp.headers.remove("Set-Cookie")
                for c_ in cookies: resp.headers.add("Set-Cookie", c_ if "; Secure" in c_ else c_ + "; Secure")
        return resp

    @app.route("/media/<path:fn>")
    def media(fn):
        if g.user is None: abort(403)
        from flask import send_from_directory
        if os.path.splitext(fn)[1].lower() not in (".png", ".jpg", ".jpeg", ".gif", ".webp"): abort(404)          # only pictures are ever served from here
        resp = send_from_directory(app.config["MEDIA_DIR"], fn, max_age=86400)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox; base-uri 'none'; form-action 'none'"          # nothing in a picture can run
        return resp

    @app.teardown_request
    def teardown(exc):
        con = g.pop("con", None)
        if con is not None:
            if exc is None: con.commit()
            con.close()

    @app.context_processor
    def inject():
        if "csrf" not in session: session["csrf"] = secrets.token_hex(16)
        unread = 0; my_caps = caps(g.get("user"))
        if g.get("user") is not None and "staff" in my_caps:
            unread = visible_notes(1)[1]
        kids = kid_rows() if "parent" in my_caps else []
        clocks = []
        for z in [g.get("settings", {}).get("time_tz", "")] + [x.strip() for x in g.get("settings", {}).get("time_extra_zones", "").split(",") if x.strip()]:
            t = timekeeper.clock_in(z)
            if t: clocks.append((z.split("/")[-1].replace("_", " "), t.strftime("%H:%M")))
        return {"csrf": session["csrf"], "me": g.get("user"), "S": g.get("settings", {}), "unread": unread, "md": content.md, "pct": pct, "fmt_time": fmt_time, "fmt_secs": fmt_secs,
                "kids": kids, "viewing": session.get("view_student"), "caps": my_caps, "clocks": clocks, "last_undo": last_undo(),
                "setup_open": setup_open() if g.get("user") is None else False,
                "tasks_n": len(pending_tasks()) if g.get("user") is not None and request.endpoint not in ("static", "media", "ping", "save") else 0,
                "failsafe": (g.con.execute("SELECT * FROM users WHERE auto_created = 'upgrade' AND active = 1").fetchall() if "admin" in my_caps else [])}

    def caps(u):
        """What an account may do. Admin: settings and accounts. Parent: their own linked children. Student: their own work. God mode: everything."""
        if u is None: return set()
        r = u["role"]
        if r == "god": return {"parent", "admin", "content", "staff", "time", "audit", "god"}
        if r == "student": return {"student"}
        t = u["user_type"] if "user_type" in u.keys() else None
        if r == "admin" and t == "auditor": return {"staff", "audit"}                 # read-only: security, audit log, users
        if r == "parent" and t == "viewer": return {"staff", "parent", "viewer"}     # read-only: their children's progress and timetable
        c = {"staff", "time"}
        if r == "parent": c |= {"parent", "content"}
        if r == "admin" or (r == "parent" and u["admin_rights"]): c |= {"admin", "audit"}
        return c

    def last_undo():
        jid = session.get("last_undo")
        if not jid or g.get("user") is None: return None
        r = g.con.execute("SELECT * FROM journal WHERE id = ? AND undone = 0 AND ts >= ?", (jid, (timekeeper.now() - datetime.timedelta(minutes=30)).isoformat(sep=" "))).fetchone()
        return r

    def safe_next(nxt):
        """Only addresses on this portal: no other sites, no '//' or '/\\' tricks, no control characters."""
        from urllib.parse import urlparse
        if not nxt or not nxt.startswith("/") or "\\" in nxt or nxt.startswith("//") or any(ord(ch) < 32 for ch in nxt): return url_for("home")
        p = urlparse(nxt)
        return nxt if not p.scheme and not p.netloc else url_for("home")

    def login_required(cap=None):
        def deco(fn):
            @functools.wraps(fn)
            def wrap(*a, **k):
                if g.user is None: return redirect(url_for("login", next=request.path))
                if cap and cap not in caps(g.user):
                    audit_event("security", "Refused: not allowed for this account", request.path[:100], 403); suspicious("forbidden", request.path); g.con.commit(); abort(403)
                return fn(*a, **k)
            return wrap
        return deco

    def kid_rows():
        """Students this account may see: a parent sees only their linked children; god mode sees everyone."""
        if g.get("user") is None: return []
        if g.user["role"] == "god": return g.con.execute("SELECT * FROM users WHERE role = 'student' ORDER BY name").fetchall()
        if g.user["role"] == "parent":
            return g.con.execute("SELECT u.* FROM users u JOIN parent_links l ON l.student_id = u.id WHERE l.parent_id = ? ORDER BY u.name", (g.user["id"],)).fetchall()
        return []

    def kid_ids(): return {r["id"] for r in kid_rows()}
    app.jinja_env.globals["my_kids"] = kid_rows                          # the child tabs work on any page, even where the macro is imported without the page's context

    def in_kids(sql_col):
        ids = sorted(kid_ids()) or [-1]
        return f" AND {sql_col} IN ({','.join(str(int(i)) for i in ids)})"

    def visible_notes(limit=8):
        u = g.user; c_ = caps(u)
        # who sees what: students their own work; parents their own children (and family notices); admins the portal's operations; god mode everything
        if u["role"] == "god": where = "1 = 1"
        elif u["role"] == "student":         # only notices about this student; never anything about running the portal
            where = (f"student_id = {int(u['id'])} AND audience IN ('all', 'student') AND lower(text) NOT LIKE '%upgrade%' AND lower(text) NOT LIKE '%admin%' "
                     "AND lower(text) NOT LIKE '%backup%' AND lower(text) NOT LIKE '%database%' AND lower(text) NOT LIKE 'problem:%' AND lower(text) NOT LIKE '%security%'")
        else:
            parts = []
            if "parent" in c_:
                kids_ = ",".join(str(int(i)) for i in kid_ids())
                parts.append(f"(audience IN ('all', 'parents') AND (student_id IN ({kids_ or '-1'}) OR (student_id IS NULL AND audience = 'parents')))")
            if "audit" in c_: parts.append("(audience = 'admin' OR (audience = 'all' AND student_id IS NULL))")
            where = "(" + (" OR ".join(parts) or "0") + ")"
        last = int(g.settings.get(f"notif_seen_{u['id']}") or 0)
        where = f"({where}) AND id > {int(g.settings.get('notif_cleared_' + str(u['id'])) or 0)}"
        rows = g.con.execute(f"SELECT * FROM notifications WHERE {where} ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        unread = g.con.execute(f"SELECT COUNT(*) FROM notifications WHERE {where} AND id > ?", (last,)).fetchone()[0]
        top = g.con.execute(f"SELECT MAX(id) FROM notifications WHERE {where}").fetchone()[0] or 0
        return rows, unread, top

    def log(action, detail=""):
        db.log(g.con, g.user["id"] if g.user else None, action, detail); audit_event("activity", action, detail)
        if request.method in ("GET", "HEAD"): g.con.commit()          # V38-B48 (SD-043): on a page view it's saved at once, not while the page is built (a form's change and its row stay together)
    def setv(k, v): db.set_setting(g.con, k, v, app.config["DB_PATH"])
    # ---------------- each person's own email account, and each family's own Claude key
    from flask import has_request_context
    from . import secure
    def user_mail_row(c, uid):
        return c.execute("SELECT * FROM user_mail WHERE user_id = ? AND COALESCE(username, '') != '' AND COALESCE(password, '') != ''", (uid,)).fetchone()

    def resolve_mail(s, to):
        """Every automated email (activation, sign-in codes, password resets, alerts, notices, reports) comes from the portal-wide (generic) mailbox.
        Personal mailboxes are never used for it; only a person's own 'Send a test email' uses theirs (marked _mail_resolved)."""
        if s.get("_mail_resolved"): return s
        return dict(s, _mail_resolved=True)
    _send, _send_bg = mailer.send, mailer.send_in_background
    if not getattr(mailer, "_per_user", False):
        def _pfx(s, subject):
            p = (s.get("email_prefix") or "[Student Desk]").strip()
            return subject if not p or (subject or "").startswith(p) else f"{p} {subject}"
        mailer.send = lambda s, to, subject, body, attachments=(): _send(resolve_mail(s, to), to, _pfx(s, subject), body, attachments)
        mailer.send_in_background = lambda s, to, subject, body, attachments=(), on_done=None: _send_bg(resolve_mail(s, to), to, _pfx(s, subject), body, attachments, on_done)
        mailer._per_user = True

    def claude_key_for(student_id=None):
        """A parent's key (for one child, or their own); for a student, their own parents' keys. Never another family's.
        The portal-wide key is used only if an admin chose to share it."""
        u = g.get("user"); owners = []
        if u is not None and u["role"] in ("parent", "god", "admin") and isinstance(u["id"], int): owners = [u["id"]]
        if u is not None and u["role"] == "student":
            student_id = student_id or u["id"]
            owners = [r[0] for r in g.con.execute("SELECT parent_id FROM parent_links WHERE student_id = ? ORDER BY parent_id", (student_id,))]
        for o in owners:
            for sid in ([student_id] if student_id else []) + [None]:
                r = g.con.execute("SELECT key FROM claude_keys WHERE owner_id = ? AND COALESCE(student_id, 0) = COALESCE(?, 0)", (o, sid)).fetchone()
                if r: return secure.reveal(r["key"], P["data"])
        return g.settings.get("claude_key", "") if g.settings.get("claude_shared_fallback") == "1" else ""

    def claude_settings(student_id=None):
        return dict(g.settings, claude_key=claude_key_for(student_id))

    def J(label, inverse):
        """Records how to reverse a parent's change, and offers Undo at the top of the page for the next 30 minutes."""
        jid = journal.record(g.con, g.user["id"], label, inverse)
        if jid: session["last_undo"] = jid
        return jid

    # ------------------------------------------------------------------ setup and accounts
    def setup_open():
        """True on a new portal: no accounts yet except the untouched default admin."""
        return not g.con.execute("SELECT 1 FROM users WHERE NOT (COALESCE(auto_created, '') = 'default' AND default_account = 1) LIMIT 1").fetchone()

    @app.route("/setup", methods=["GET", "POST"])
    def setup():
        if not setup_open(): return redirect(url_for("login"))
        if not security.at_home(): abort(404)
        if request.method == "POST":
            f = request.form; errs = []; plan = [("admin", 10, True), ("parent", 10, False), ("student", 8, False)]
            names = set()
            for who, n, required in plan:
                u = f.get(f"{who}_username", "").strip().lower(); pw = f.get(f"{who}_password", "")
                if not u and not required: continue
                if not re.fullmatch(r"[a-z0-9._-]{3,30}", u): errs.append(f"Give the {who} a username of 3 to 30 letters, numbers, dots, dashes or underscores.")
                elif u in names: errs.append("Each account needs a different username.")
                probs = security.password_problems(pw, u, n)
                if probs: errs.append(f"For the {who}'s password, please " + "; ".join(probs) + ".")
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", f.get(f"{who}_email", "").strip()): errs.append(f"Give the {who} an email address (used for notifications and sign-in codes).")
                if not f.get(f"{who}_description", "").strip(): errs.append(f"Give the {who} a short description, e.g. 'Father' or 'Year 7 student'.")
                names.add(u)
            if errs:
                for e in errs: flash(e, "error")
                return render_template("setup.html", f=f, zones=timekeeper.COMMON_ZONES)
            ids = {}
            for who, n, required in plan:
                u = f.get(f"{who}_username", "").strip().lower()
                if not u: continue
                if who == "admin": g.con.execute("DELETE FROM users WHERE username = ? AND auto_created = 'default' AND default_account = 1", (u,))
                ids[who] = g.con.execute("INSERT INTO users(username, name, role, pw_hash, created_at, pw_changed_at, email, description) VALUES (?,?,?,?,?,?,?,?)",
                                         (u, f.get(f"{who}_name", "").strip() or who.title(), who, generate_password_hash(f[f"{who}_password"]), db.now(), db.now(),
                                          f.get(f"{who}_email", "").strip(), f.get(f"{who}_description", "").strip()[:120])).lastrowid
            g.con.execute("DELETE FROM users WHERE auto_created = 'default' AND default_account = 1")      # the default admin isn't needed now
            g.con.execute("DELETE FROM notifications WHERE text LIKE 'No admin account existed%'")         # ...nor the notice that it was added
            if "student" in ids: seed_photo_timetable(g.con, MEDIA_DIR)
            if "parent" in ids and "student" in ids:
                g.con.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?,?,?)", (ids["parent"], ids["student"], db.now()))
            db.set_setting(g.con, "portal_name", f.get("portal_name", "").strip() or "Student Desk")
            if f.get("time_tz") and timekeeper.valid_zone(f["time_tz"]): db.set_setting(g.con, "time_tz", f["time_tz"]); timekeeper.configure(f["time_tz"], 0, True)
            audit_event("system", "Portal set up", ", ".join(ids), user="(setup)")
            if f.get("load_banks"): load_banks(g.con)
            g.con.commit(); flash("All set. Sign in with any of the accounts you created.", "ok")
            return redirect(url_for("login"))
        return render_template("setup.html", f={}, zones=timekeeper.COMMON_ZONES)

    def load_banks(con):
        report = []
        images = {}
        idir = os.path.join(SEED_DIR, "images")
        if os.path.isdir(idir):
            for fn in os.listdir(idir):
                with open(os.path.join(idir, fn), "rb") as fh: images[fn] = fh.read()
        for fn in sorted(os.listdir(SEED_DIR)) if os.path.isdir(SEED_DIR) else []:
            if fn.endswith(".xlsx"):
                with open(os.path.join(SEED_DIR, fn), "rb") as fh:
                    r = excel_io.import_questions(con, fh.read(), images, MEDIA_DIR)
                report.append(f"{fn}: {len(r['created'])} assessments" + (f", {len(r['errors'])} problems" if r["errors"] else ""))
        mixed = excel_io.build_mixed_tests(con, "Year 7")
        if mixed: report.append(f"Mixed practice tests: {len(mixed)}")
        return report

    def min_password(role=None):
        return 10 if g.settings.get("internet_mode", "off") != "off" or role == "parent" else 8

    def complete_login(user):
        session.clear(); session.permanent = True
        sid = secrets.token_urlsafe(32); session["sid"] = sid; session["csrf"] = secrets.token_hex(16)
        g.con.execute("INSERT INTO sessions(id, user_id, kind, version, created_at, last_seen, ip, agent, created_tzoff, seen_tzoff) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (security.hash_token(sid), user["id"], "user", user["session_version"] or 1, db.now(), db.now(), g.ip, request.headers.get("User-Agent", "")[:200],
                       timekeeper.offset_minutes(), timekeeper.offset_minutes()))
        new_ip = g.con.execute("SELECT 1 FROM known_ips WHERE user_id = ? AND ip = ?", (user["id"], g.ip)).fetchone() is None
        seen_before = g.con.execute("SELECT 1 FROM known_ips WHERE user_id = ?", (user["id"],)).fetchone() is not None
        g.con.execute("INSERT OR IGNORE INTO known_ips(user_id, ip, first_seen) VALUES (?,?,?)", (user["id"], g.ip, db.now()))
        g.con.execute("UPDATE users SET failed_logins = 0, locked_until = NULL, last_login_at = ?, last_login_ip = ? WHERE id = ?", (db.now(), g.ip, user["id"]))
        g.user = g.con.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        log("Signed in", f"from {g.ip}")
        if new_ip and seen_before and user["role"] == "parent":
            alert("new_device", "parent signed in from a new address", f"The parent account '{user['username']}' signed in from {g.ip}, which hasn't been used before. If this wasn't you, change the password and check Security > Sessions.")

    def renew_session(version):
        """V38-B30 (SD-036): after a password change the person here gets a new session (new id, cookie and form token), as at sign-in, so a
        copy of the old cookie stops working too. Every earlier session of the account is signed out."""
        g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (g.user["id"],))
        sid = secrets.token_urlsafe(32)
        g.con.execute("INSERT INTO sessions(id, user_id, kind, version, created_at, last_seen, ip, agent, created_tzoff, seen_tzoff) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (security.hash_token(sid), g.user["id"], (g.sess["kind"] if g.sess else None) or "user", version, db.now(), db.now(), g.ip,
                       request.headers.get("User-Agent", "")[:200], timekeeper.offset_minutes(), timekeeper.offset_minutes()))
        session["sid"] = sid; session["csrf"] = secrets.token_hex(16)

    def pow_needed(username=None):
        return _guard.needs_check(g.settings, g.get("origin", "internet"), g.ip, username)

    def pow_passed(purpose, username=None):
        """True when no browser check is needed, or the one sent with the form is right (each works once)."""
        if not pow_needed(username): return True
        bits = _pow.STRICT_BITS if _guard.strict(g.settings) else 0
        ok, why = _pow.verify(app.secret_key, purpose, request.form.get("pow_token", ""), request.form.get("pow_nonce", ""), min_bits=bits)
        if not ok: audit_event("security", "Browser check failed", f"{purpose}: {why}", 400)
        return ok

    def pow_fields(purpose):
        """The hidden fields of the browser check for a sign-in, code or reset form (nothing when it isn't needed). static/pow.js fills them."""
        from markupsafe import Markup, escape
        if not pow_needed(request.form.get("username", "") if request.method == "POST" else None): return ""
        tok = _pow.challenge(app.secret_key, purpose, _pow.STRICT_BITS if _guard.strict(g.settings) else _pow.DEFAULT_BITS)
        return Markup(f'<input type="hidden" name="pow_token" value="{escape(tok)}"><input type="hidden" name="pow_nonce" value="">'
                      '<p class="pow-note muted small" hidden aria-live="polite"></p>'
                      '<noscript><p class="flash flash-error">This page needs JavaScript switched on for a quick security check.</p></noscript>')
    app.jinja_env.globals["pow_fields"] = pow_fields
    app.config["POW_PASSED"] = pow_passed

    def signin_failed(username, user, trusted):
        """Feeds the detectors (studyportal/guard.py) after a failed sign-in: stuffing switches strict mode on, an attacked account is reported."""
        if trusted: return
        since = (timekeeper.now() - datetime.timedelta(minutes=15)).replace(microsecond=0).isoformat(sep=" ")
        fails = g.con.execute("SELECT COUNT(*) FROM login_attempts WHERE ip = ? AND ok = 0 AND ts >= ?", (g.ip, since)).fetchone()[0]
        if _guard.on(g.settings, "guess_ip") and fails >= int(g.settings.get("fw_login_max_fail") or 5):
            block_ip(f"{fails} wrong passwords in 15 minutes")              # 15 minutes, then 1 hour, then 24 hours for repeat offenders
        det = _guard.failed_signin(g.settings, g.ip, g.origin, username)
        if det["stuffing"] and _guard.start_strict("credential stuffing"):
            alert("stuffing", "many wrong sign-ins from many addresses (strict mode on)", "Strict mode is on for 30 minutes: every sign-in from the internet needs the browser check, "
                  "and limits are tighter. See Admin > Security > Under attack.", severity="critical")
        if det["account_attacked"] and user is not None:
            alert("account_attack", f"account '{user['username']}' is being guessed from several addresses", "Each try from the internet now needs the browser check and is slowed down. "
                  "The account isn't locked for its owner at home. If the password is weak, change it.", owner_id=user["id"])

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET" and g.get("user") is not None:            # already signed in: straight to your own home page
            return redirect(url_for("home"))
        if request.method == "POST":
            st = g.settings; u = request.form.get("username", "").strip().lower(); p = request.form.get("password", "")
            loop = g.origin == "laptop"
            trusted = loop or security.matching_rule(g.con, g.ip, "allow") is not None
            if not trusted and not pow_passed("login", u):                    # 38.0: the browser check (D38-11), before the password is even looked at
                g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,0,'browser check not done')", (db.now(), u[:60], g.ip))
                signin_failed(u, None, trusted); g.con.commit()
                flash("The quick browser check didn't finish, so nothing was checked yet. Wait a moment and press Sign in again (JavaScript must be switched on).", "error")
                return render_template("login.html")
            user = g.con.execute("SELECT * FROM users WHERE username = ?", (u,)).fetchone()
            # 38.0: a lock made by wrong passwords holds only for tries from the internet, so nobody can lock a family out of its own home
            locked = user and user["locked_until"] and user["locked_until"] > db.now() and not trusted and g.origin == "internet"
            # V38-B31: a name that doesn't exist, a locked or a switched-off account costs the same password work, so timing tells nothing
            good = bool(check_password_hash(user["pw_hash"], p)) if user and not locked and user["active"] else dummy_check(p)
            if good and user["auto_created"] and user["expires_at"] and user["expires_at"] < db.now():
                audit_event("security", "Expired temporary admin refused", "", 403, user=u); good = False
                flash("This temporary admin account has expired.", "error"); return render_template("login.html")
            if good and (user["default_account"] or user["auto_created"]) and not security.at_home():
                audit_event("security", "Default admin refused from the internet", g.ip, 403, user=u); good = False
                flash("The default admin can only sign in from the home network until its password is changed.", "error"); return render_template("login.html")
            if good and user["pending_activation"]:
                audit_event("auth", "Sign-in refused: account not activated yet", "", 403, user=u)
                flash("This account isn't activated yet. Open the link in the activation email and type its code, or ask the admin to send a new one.", "error"); return render_template("login.html")
            if good and user["blocked"]:
                audit_event("security", "Blocked account tried to sign in", user["blocked_reason"] or "", 403, user=u)
                flash("This account has been blocked for safety. Please ask the admin to unblock it.", "error"); return render_template("login.html")
            if good and not security.at_home() and user_access(user) != "internet":
                good = False; reason = "home network only (access mode)"
            else:
                reason = "ok" if good else ("account locked" if locked else ("account switched off" if user and not user["active"] else "wrong username or password"))
            g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), u[:60], g.ip, 1 if good else 0, reason))
            if good:
                audit_event("auth", "Password accepted", "", user=u)
                from . import passwords as _pw
                if _pw.needs_upgrade(user["pw_hash"]):
                    g.con.execute("UPDATE users SET pw_hash = ? WHERE id = ?", (generate_password_hash(p), user["id"])); audit_event("security", "Password storage upgraded", "peppered scrypt", user=u)
                internet = not security.at_home()
                if internet and not user["totp_enabled"]:
                    audit_event("security", "Internet sign-in without 2-step sign-in refused", g.ip, 403, user=u)
                    flash("To sign in from outside the home, set up 2-step sign-in with an authenticator app first (do this at home: My account > 2-step sign-in).", "error")
                    return render_template("login.html")
                methods = []; ask = internet or _v36.asks_at_home(user, st)           # at home the code is skipped unless an admin chose 'Ask at home too'
                if user["totp_enabled"] and ask: methods.append("app")
                ch, tgt = (user["otp_channel"], _ch.open_target(g.con, user)) if user["otp_channel"] else (None, None)     # 38.0: Paid SMS retired (D38-4)
                if not internet and ask and ch and tgt and ch in otp.enabled(st) and _ch.code_route_ok(st, ch): methods.append("sms")
                if not methods and (user["totp_enabled"] or (ch and tgt)) and not internet: audit_event("auth", "2-step code not asked: home network", g.ip, user=u)
                if methods:
                    session.clear(); session["csrf"] = secrets.token_hex(16)
                    pre = {"uid": user["id"], "t": time.time(), "methods": methods, "internet": internet, "pw": True}
                    if methods == ["sms"]:
                        # 38.0 (V38-B2): the code is kept only as a keyed hash in one_time_tokens (5 tries, 5 minutes, once), never in the cookie
                        _l, code = _ch.issue(g.con, user["id"], "signin_code", ip=g.ip); pre["sms"] = True; pre["sms_t"] = time.time()
                        ok, info = otp.send(st, ch, tgt, f"{st.get('portal_name', 'Student Desk')} sign-in code: {code}. It expires in 5 minutes.")
                        audit_event("auth", "Text-message code sent" if ok else "Text-message code failed", _ch.redact(info)[:100], user=u)
                        if not ok:                                     # 38.0 (V38-B3): fail closed: never signed in with the password alone
                            pre["sms"] = False; pre["sms_t"] = 0
                            flash("Your sign-in code couldn't be sent, so you can't sign in this way just now. Try sending it again below in a minute, use your authenticator app if you have one, or sign in with an email code. " + _ch.redact(info), "error")
                    session["pre2fa"] = pre
                    return redirect(url_for("login_2fa"))
                complete_login(user); _v37.mark_password_proven(user)        # a forced change right after this won't ask for the same password again
                return redirect(url_for("home"))                 # always the person's own home page first
            audit_event("auth", "Sign-in failed", reason, 401, user=u)
            signin_failed(u, user, trusted)
            if user and not locked and user["active"] and g.origin == "internet":
                n = (user["failed_logins"] or 0) + 1
                g.con.execute("UPDATE users SET failed_logins = ? WHERE id = ?", (n, user["id"]))
                if n >= int(st.get("sec_lock_after") or 10):
                    until = (timekeeper.now() + datetime.timedelta(minutes=int(st.get("sec_lock_minutes") or 15))).replace(microsecond=0).isoformat(sep=" ")
                    g.con.execute("UPDATE users SET locked_until = ?, failed_logins = 0 WHERE id = ?", (until, user["id"]))
                    audit_event("security", "Account locked", f"{u} until {until[11:16]}", user=u)
                    alert("lockout", f"account '{u}' locked", f"After {n} wrong passwords from the internet, '{u}' is locked for internet sign-ins until {until[11:16]}. It can still sign in at home and from the laptop itself.", owner_id=user["id"])
            flash(("That username and password don't match, or the account can't be used right now." + (" Some accounts can only be used on the home network." if g.origin == "internet" else "")) if not locked
                  else "This account is locked for a few minutes after too many wrong passwords.", "error")
        return render_template("login.html")

    @app.route("/login/2fa", methods=["GET", "POST"])
    def login_2fa():
        pre = session.get("pre2fa")
        if not pre or time.time() - pre["t"] > 300: session.pop("pre2fa", None); flash("Please sign in again.", "ok"); return redirect(url_for("login"))
        user = g.con.execute("SELECT * FROM users WHERE id = ?", (pre["uid"],)).fetchone()
        methods = pre.get("methods", ["app"])
        if request.method == "POST" and request.form.get("act") == "send_sms" and "sms" in methods:
            if time.time() - pre.get("sms_t", 0) < 30: flash("Wait half a minute before asking for another code.", "error")
            else:
                ch, tgt = user["otp_channel"], _ch.open_target(g.con, user)
                if not (ch and tgt and _ch.code_route_ok(g.settings, ch)):
                    flash("Codes can't be sent that way any more. Use your authenticator app, or sign in with an email code.", "error"); return redirect(url_for("login_2fa"))
                _l, code = _ch.issue(g.con, user["id"], "signin_code", ip=g.ip); pre["sms"] = True; pre["sms_t"] = time.time(); session["pre2fa"] = pre
                ok, info = otp.send(g.settings, ch, tgt, f"{g.settings.get('portal_name', 'Student Desk')} sign-in code: {code}. It expires in 5 minutes.")
                audit_event("auth", "Text-message code sent" if ok else "Text-message code failed", _ch.redact(info)[:100], user=user["username"])
                if not ok: pre["sms"] = False; session["pre2fa"] = pre
                flash(f"Code sent ({otp.mask(ch, tgt)})." if ok else info, "ok" if ok else "error")
            return redirect(url_for("login_2fa"))
        if request.method == "POST":
            code = request.form.get("code", "").strip()
            ok = "app" in methods and security.totp_verify(user["totp_secret"], code, who=user["id"])
            if not ok and "sms" in methods and pre.get("sms") is True and re.fullmatch(r"[0-9]{6}", code):
                ok = _ch.check(g.con, user["id"], "signin_code", code)[0]           # 5 minutes, 5 tries, used up at once (V38-B2)
                if ok: audit_event("auth", "Signed in with a text-message code", "", user=user["username"])
            if not ok and len(code) > 6 and "app" in methods:
                ok, rest = security.use_recovery_code(user["recovery_codes"], code)
                if ok:
                    g.con.execute("UPDATE users SET recovery_codes = ? WHERE id = ?", (rest, user["id"])); audit_event("auth", "Used a 2-step recovery code", "", user=user["username"])
                    alert("security_change", "a 2-step recovery code was used", f"'{user['username']}' signed in with a one-time recovery code. {len(json.loads(rest))} codes are left.")
            if ok:
                via = pre.get("via_code"); complete_login(user)
                if via: session["via_code"] = time.time()
                if pre.get("pw"): _v37.mark_password_proven(user)          # only when this sign-in began with the password (not an email code)
                return redirect(url_for("home"))
            g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), user["username"], g.ip, 0, "wrong 2-step code"))
            audit_event("auth", "Wrong 2-step code", "", 401, user=user["username"]); flash("That code isn't right. Use the current code from your authenticator app or message.", "error")
            since = (timekeeper.now() - datetime.timedelta(minutes=15)).isoformat(sep=" ")
            if g.con.execute("SELECT COUNT(*) FROM login_attempts WHERE username = ? AND reason = 'wrong 2-step code' AND ts >= ?", (user["username"], since)).fetchone()[0] >= int(g.settings.get("susp_2fa_max") or 5):
                block_account(user["id"], "too many wrong 2-step codes"); session.pop("pre2fa", None); return redirect(url_for("login"))
        ch, tgt = (user["otp_channel"], _ch.open_target(g.con, user)) if user["otp_channel"] else ("sms", "")
        return render_template("login_2fa.html", methods=methods, phone=otp.mask(ch, tgt), sms_sent=pre.get("sms") is True, channel=otp.CHANNELS.get(ch, ("message",))[0])

    def count_failure(user, reason):
        """A wrong code counts like a wrong password: towards locking the account and blocking the address."""
        st = g.settings
        g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), user["username"] if user else "", g.ip, 0, reason))
        if user:
            n = (user["failed_logins"] or 0) + 1; g.con.execute("UPDATE users SET failed_logins = ? WHERE id = ?", (n, user["id"]))
            if n >= int(st.get("sec_lock_after") or 10):
                until = (timekeeper.now() + datetime.timedelta(minutes=int(st.get("sec_lock_minutes") or 15))).isoformat(sep=" ")
                g.con.execute("UPDATE users SET locked_until = ?, failed_logins = 0 WHERE id = ?", (until, user["id"]))
        loop = security.parse_ip(g.ip) is not None and security.parse_ip(g.ip).is_loopback
        if not loop and not security.matching_rule(g.con, g.ip, "allow"):
            since = (timekeeper.now() - datetime.timedelta(minutes=15)).isoformat(sep=" ")
            fails = g.con.execute("SELECT COUNT(*) FROM login_attempts WHERE ip = ? AND ok = 0 AND ts >= ?", (g.ip, since)).fetchone()[0]
            if fails >= int(st.get("fw_login_max_fail") or 5): block_ip(f"{fails} wrong passwords or codes in 15 minutes")

    @app.route("/login/code", methods=["GET", "POST"])
    def login_code():
        if request.method == "GET" and g.get("user") is not None: return redirect(url_for("home"))
        st = g.settings
        if st.get("email_login", "1") != "1":
            flash("Signing in with an email code is switched off on this portal. Ask the admin if you need it.", "error"); return redirect(url_for("login"))
        if not mailer.configured(st):                       # never another person's mailbox: without the portal's own, nothing can be sent
            if request.method == "POST": audit_event("auth", "Email sign-in code not sent: the portal's email isn't set up", "", 503)
            return render_template("login_code.html", stage=None, unavailable=_v36.CONTACT_ADMIN)
        stage = session.get("email_login")
        if request.method == "POST":
            act = request.form.get("act")
            if act == "send":
                who = request.form.get("who", "").strip().lower()[:120]
                rows = g.con.execute("SELECT * FROM users WHERE username = ? OR lower(email) = ?", (who, who)).fetchall() if who else []
                user = rows[0] if len(rows) == 1 else None
                if len(rows) > 1 and not any(r["username"] == who for r in rows):
                    flash("Several accounts use that email address. Type your username instead.", "error"); return render_template("login_code.html", stage=None)
                user = next((r for r in rows if r["username"] == who), user)
                generic = "If that account has an email address, a 5-digit code is on its way. It expires in 10 minutes."
                usable = (user and user["active"] and not user["blocked"] and not user["pending_activation"] and (user["email"] or "").strip()
                          and not (user["locked_until"] and user["locked_until"] > db.now()))
                hour = (timekeeper.now() - datetime.timedelta(hours=1)).isoformat(sep=" ")
                if usable and stage and stage.get("uid") == user["id"] and time.time() - stage.get("t", 0) < 60:
                    flash("A code was sent less than a minute ago. Check your email, or wait a moment.", "error"); return render_template("login_code.html", stage=stage)
                if usable and g.con.execute("SELECT COUNT(*) FROM login_attempts WHERE username = ? AND reason = 'email code sent' AND ts >= ?", (user["username"], hour)).fetchone()[0] >= 5:
                    audit_event("security", "Email code limit reached", "", 429, user=user["username"]); usable = False
                if usable:
                    _link, code = _v36.issue_token(g.con, P["data"], user["id"], "email_signin", g.ip)
                    session["email_login"] = stage = {"uid": user["id"], "t": time.time()}
                    mailer.send_in_background(st, user["email"], f"{st.get('portal_name', 'Student Desk')} sign-in code: {code}",
                                              f"Your sign-in code is {code}. It expires in 10 minutes.\n\nIf you didn't ask for it, you can ignore this email; someone may have typed your username by mistake.")
                    g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), user["username"], g.ip, 1, "email code sent"))
                    audit_event("auth", "Email sign-in code sent", "", user=user["username"])
                else: audit_event("auth", "Email sign-in code requested (not sent)", who[:40], user=who[:40])
                flash(generic, "ok"); return render_template("login_code.html", stage=stage or {"t": time.time()})
            if act == "verify":
                if not stage or not stage.get("uid"):
                    session.pop("email_login", None); flash("That code has expired. Ask for a new one.", "error"); return redirect(url_for("login_code"))
                user = g.con.execute("SELECT * FROM users WHERE id = ?", (stage["uid"],)).fetchone()
                row = _v36.find_token(g.con, P["data"], "email_signin", user_id=stage["uid"])
                ok, why = _v36.check_code(g.con, P["data"], row, request.form.get("code", ""))
                if ok and user and user["active"] and not user["blocked"] and not user["pending_activation"]:
                    session.pop("email_login", None)
                    internet = not security.at_home()
                    if internet and user_access(user) != "internet":
                        audit_event("firewall", "Internet sign-in refused: home network only", "email code", 403, user=user["username"])
                        flash("This account can only be used on the home network.", "error"); return redirect(url_for("login"))
                    if internet and not user["totp_enabled"]:
                        audit_event("security", "Internet sign-in without 2-step sign-in refused", "email code", 403, user=user["username"])
                        flash("To sign in from outside the home, set up 2-step sign-in with an authenticator app first (do this at home: My account > 2-step sign-in).", "error")
                        return redirect(url_for("login"))
                    audit_event("auth", "Email sign-in code accepted", "", user=user["username"])
                    if user["totp_enabled"] and (internet or _v36.asks_at_home(user, st)):
                        session.clear(); session["csrf"] = secrets.token_hex(16)
                        session["pre2fa"] = {"uid": user["id"], "t": time.time(), "methods": ["app"], "internet": internet, "via_code": True}
                        return redirect(url_for("login_2fa"))
                    complete_login(user); session["via_code"] = time.time()
                    return redirect(url_for("home"))
                if why in ("wrong", "locked"): count_failure(user, "wrong email code")
                audit_event("auth", "Wrong email sign-in code" if why in ("wrong", "locked") else f"Email sign-in code refused ({why})", "", 401, user=user["username"] if user else "")
                if why != "wrong":
                    session.pop("email_login", None)
                    flash("Too many wrong codes. Ask for a new code." if why == "locked" else "That code has expired. Ask for a new one." if why in ("expired", "missing") else _v36.TOKEN_WORDS.get(why, "Ask for a new code."), "error")
                    return redirect(url_for("login_code"))
                flash("That code isn't right. Check the newest email.", "error")
        return render_template("login_code.html", stage=stage)

    @app.route("/logout")
    def logout():
        # another website can't sign people out: a cross-site request gets a confirmation page instead (browsers say where a request comes from)
        if g.user and request.headers.get("Sec-Fetch-Site", "") == "cross-site":
            return render_template("message.html", title="Sign out?", text="Another website tried to sign you out. If you meant to, use Sign out in the menu."), 200
        if g.user:
            log("Signed out")
            if g.sess: g.con.execute("UPDATE sessions SET revoked = 1 WHERE id = ?", (g.sess["id"],))
        session.clear(); return redirect(url_for("login", expired=1) if request.args.get("idle") else url_for("login"))

    @app.route("/password", methods=["GET", "POST"])
    @login_required()
    def password():
        if g.user["role"] == "god": flash("God mode has no password here. Use the recovery console.", "error"); return redirect(url_for("home"))
        # Version 37: right after signing in with a password someone set for them ("Ask them to choose their own at the next sign-in"), the person
        # chooses their own without typing that password a second time. Any other change (or after an email-code sign-in) still needs the current one.
        just_proven = _v37.password_proven(g.user)
        if request.method == "POST":
            f = request.form; probs = security.password_problems(f.get("new", ""), g.user["username"], min_password(g.user["role"]))
            if not just_proven and not f.get("current"): flash("Type your current password. Forgotten it? Use 'Reset my password by email' on this page.", "error")
            elif not just_proven and not check_password_hash(g.user["pw_hash"], f.get("current", "")): flash("Your current password is wrong.", "error"); audit_event("security", "Password change refused: wrong current password", "", 401)
            elif probs: flash("For the new password, please " + "; ".join(probs) + ".", "error")
            elif f.get("new") != f.get("confirm"): flash("The two new passwords don't match.", "error")
            elif check_password_hash(g.user["pw_hash"], f.get("new", "")): flash("Choose a password you haven't used here before.", "error")
            else:
                v = (g.user["session_version"] or 1) + 1
                g.con.execute("UPDATE users SET pw_hash = ?, session_version = ?, must_change_pw = 0, default_account = 0, pw_random = 0, pw_changed_at = ? WHERE id = ?", (generate_password_hash(f["new"]), v, db.now(), g.user["id"]))
                renew_session(v)                                       # V38-B30: this browser too gets a new session; every other one is signed out
                _v37.cancel_links(g.con, g.user["id"])                 # an older emailed link or code can't undo the new password
                session.pop("pw_proven", None)
                log("Changed password"); audit_event("security", "Password changed", "other sessions signed out" + ("; chosen at the forced change after signing in" if just_proven else ""))
                flash("Password changed. Any other devices signed in to this account were signed out.", "ok"); return redirect(url_for("home"))
        return render_template("password.html", min_len=min_password(g.user["role"]), by_code=False, forced=bool(g.user["must_change_pw"]), ask_current=not just_proven)

    @app.route("/")
    @login_required()
    def home():
        c = caps(g.user)
        return redirect(url_for("student_home" if "student" in c else ("parent_home" if "parent" in c else "admin_home")))

    # ------------------------------------------------------------------ shared data helpers
    def students(active_only=False):
        return g.con.execute("SELECT * FROM users WHERE role = 'student'" + (" AND active = 1" if active_only else "") + " ORDER BY name").fetchall()

    def student():
        """The child the parent is looking at (?student=ID, remembered for the session). Only linked children."""
        kids = kid_rows(); ids = {k["id"] for k in kids}
        want = request.args.get("student", type=int)
        if want in ids: session["view_student"] = want
        elif want: audit_event("security", "Refused: child not linked to this parent", str(want), 403); suspicious("forbidden", f"child {want}")
        sid = session.get("view_student")
        return next((k for k in kids if k["id"] == sid), None) or (kids[0] if kids else None)

    def attempt_row(aid):
        a = g.con.execute("SELECT t.*, x.code, x.title, x.kind, COALESCE(t.limit_minutes, x.time_limit) AS time_limit, x.generated, x.subject_id, s.name AS subject, tp.name AS topic FROM attempts t "
                          "JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id LEFT JOIN topics tp ON tp.id = x.topic_id WHERE t.id = ?", (aid,)).fetchone()
        if not a: abort(404)
        return a

    def questions_for(assessment_id, attempt_id=None, with_answers=False):
        """Question dicts for rendering. Student views never include the answer key."""
        out = []
        for q in g.con.execute("SELECT * FROM questions WHERE assessment_id = ? ORDER BY pos", (assessment_id,)):
            blocks = content.parse_blocks(q["extra"])
            d = {"id": q["id"], "uid": q["uid"], "source_qid": q["source_qid"], "qno": q["qno"], "section": q["section"] or "General", "qtype": q["qtype"], "marks": q["marks"], "shared": q["shared"] or "",
                 "text": q["text"] or "", "options": json.loads(q["options"] or "[]"), "images": [i for i in (q["images"] or "").split(";") if i],
                 "blocks": blocks, "answer_tables": content.answer_tables(blocks), "dims": json.loads(q["img_dims"] or "{}") if "img_dims" in q.keys() else {}}
            if with_answers: d["answer"] = q["answer"]
            out.append(d)
        if attempt_id:
            resp = {r["question_id"]: r for r in g.con.execute("SELECT * FROM responses WHERE attempt_id = ?", (attempt_id,))}
            for d in out:
                r = resp.get(d["id"])
                d["given"] = r["answer"] if r else ""; d["given_json"] = json.loads(r["answer_json"]) if r and r["answer_json"] else {}
                d["got"] = r["marks"] if r else None; d["feedback"] = r["feedback"] if r else ""; d["model_answer"] = r["model_answer"] if r else ""
                d["secs"] = (r["time_spent"] or 0) if r else 0
                d["flagged"] = bool(r["flagged"]) if r and "flagged" in r.keys() else False
                d["confidence"] = r["confidence"] if r and "confidence" in r.keys() else None
                d["working"] = (r["working"] or "") if r and "working" in r.keys() else ""
                d["drawing"] = (r["drawing"] or "") if r and "drawing" in r.keys() else ""
                d["mark_source"] = (r["eval_source"] or "") if r and "eval_source" in r.keys() else ""
                d["confidence_label"] = _grading.confidence_label(g.settings, d["confidence"]) if d["confidence"] else ""
            deds = _grading.deductions_for(g.con, attempt_id)
            for d in out: d["deductions"] = deds.get(d["id"], [])
        return out

    def answered(d):
        return bool((d.get("given") or "").strip())

    def timing(qs):
        timed = sorted([d for d in qs if d.get("secs")], key=lambda d: -d["secs"])
        total = sum(d["secs"] for d in timed) or 1
        return {"slowest": timed[0] if timed else None, "top": timed[:5], "all": timed, "total": total}

    def section_summary(qs):
        secs = {}
        for d in qs:
            s = secs.setdefault(d["section"], {"name": d["section"], "total": 0, "answered": 0, "max": 0, "got": 0, "marked": 0})
            s["total"] += 1; s["max"] += d["marks"] or 0
            if answered(d): s["answered"] += 1
            if d.get("got") is not None: s["got"] += d["got"]; s["marked"] += 1
        return list(secs.values())

    def save_times(attempt, form):
        try: qt = json.loads(form.get("qtimes") or "{}")
        except (ValueError, RecursionError): qt = {}
        if not isinstance(qt, dict): qt = {}          # V38-B49 (SD-044): times that aren't an object are ignored; the answers are still saved
        valid = {r["id"] for r in g.con.execute("SELECT id FROM questions WHERE assessment_id = ?", (attempt["assessment_id"],))}
        for k, v in qt.items():
            try: qid, secs = int(k), max(0, min(int(v), 6 * 3600))
            except (TypeError, ValueError, OverflowError): continue          # V38-B49: not a number (or Infinity): skipped
            if qid not in valid: continue
            g.con.execute("INSERT INTO responses(attempt_id, question_id, time_spent) VALUES (?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET time_spent = MAX(COALESCE(time_spent, 0), excluded.time_spent)",
                          (attempt["id"], qid, secs))
        try: act = max(0, min(int(form.get("active") or 0), 24 * 3600))
        except ValueError: act = 0
        g.con.execute("UPDATE attempts SET active_seconds = MAX(COALESCE(active_seconds, 0), ?) WHERE id = ?", (act, attempt["id"]))

    def save_answers(attempt, form):
        save_times(attempt, form)
        for qid in [r["id"] for r in g.con.execute("SELECT id FROM questions WHERE assessment_id = ?", (attempt["assessment_id"],))]:
            w, dr = form.get(f"w{qid}"), form.get(f"d{qid}")          # rough work and drawings
            if w is not None:
                g.con.execute("INSERT INTO responses(attempt_id, question_id, working) VALUES (?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET working = excluded.working", (attempt["id"], qid, w[:20000]))
            if dr is not None and (dr == "" or (dr.startswith("data:image/png;base64,") and len(dr) < 900_000)):
                g.con.execute("INSERT INTO responses(attempt_id, question_id, drawing) VALUES (?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET drawing = excluded.drawing", (attempt["id"], qid, dr or None))
        for qid in [r["id"] for r in g.con.execute("SELECT id FROM questions WHERE assessment_id = ?", (attempt["assessment_id"],))]:
            c_ = form.get(f"c{qid}")                      # how sure the child is: one of the confidence choices offered now (anything else is ignored)
            if c_ in _grading.confidence_keys(g.settings):
                g.con.execute("INSERT INTO responses(attempt_id, question_id, confidence) VALUES (?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET confidence = excluded.confidence", (attempt["id"], qid, c_))
        if form.get("flags_sent"):                     # "flag for review" boxes on every question
            for qid in [r["id"] for r in g.con.execute("SELECT id FROM questions WHERE assessment_id = ?", (attempt["assessment_id"],))]:
                fl = 1 if form.get(f"flag{qid}") else 0
                g.con.execute("INSERT INTO responses(attempt_id, question_id, flagged) VALUES (?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET flagged = excluded.flagged", (attempt["id"], qid, fl))
        for d in questions_for(attempt["assessment_id"]):
            qid = d["id"]; ans, js = None, None
            if d["answer_tables"]:
                vals = {k: v for k, v in form.items() if k.startswith(f"t{qid}_")}
                js = json.dumps(vals) if vals else None
                ans = content.compose_table_answer(d["blocks"], vals, qid)
                extra = (form.get(f"q{qid}") or "").strip()
                if extra: ans = (ans + "\n" + extra).strip()
            elif f"q{qid}" in form:
                ans = (form.get(f"q{qid}") or "").strip()
            else:
                continue
            g.con.execute("INSERT INTO responses(attempt_id, question_id, answer, answer_json) VALUES (?,?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET "
                          "answer = excluded.answer, answer_json = excluded.answer_json", (attempt["id"], qid, ans, js))

    def finish_attempt(a, late=False):
        now = timekeeper.now()
        act = g.con.execute("SELECT active_seconds FROM attempts WHERE id = ?", (a["id"],)).fetchone()[0] or 0
        spent = act or int(since_start(a))
        over = max(0, spent - a["time_limit"] * 60) if a["time_limit"] else 0
        late = over > 0
        g.con.execute("UPDATE attempts SET status = 'submitted', submitted_at = ?, time_spent = ?, overtime = ? WHERE id = ?", (db.now(), spent, over, a["id"]))
        # automatic marking for multiple choice
        for q in g.con.execute("SELECT id, answer, marks FROM questions WHERE assessment_id = ? AND qtype = 'MCQ'", (a["assessment_id"],)).fetchall():
            r = g.con.execute("SELECT answer FROM responses WHERE attempt_id = ? AND question_id = ?", (a["id"], q["id"])).fetchone()
            given = (r["answer"] if r else "") or ""
            got = q["marks"] if given[:1].upper() == (q["answer"] or "")[:1].upper() and given else 0
            g.con.execute("INSERT INTO responses(attempt_id, question_id, answer, marks, eval_source, evaluated_at) VALUES (?,?,?,?,'auto',?) ON CONFLICT(attempt_id, question_id) "
                          "DO UPDATE SET marks = excluded.marks, eval_source = 'auto', evaluated_at = excluded.evaluated_at", (a["id"], q["id"], given, got, db.now()))
        complete, got, mx = db.recompute_attempt(g.con, a["id"])
        if complete:
            _grading.finish(g.con, _grading.begin(g.con, a["id"], "auto"), a["id"])
        n_ = _grading.position(g.con, a)[0] or a["attempt_no"]            # the n-th time this work was handed in (38.0: one meaning of "attempt" everywhere)
        log("Submitted", f"{a['subject']}: {a['code']} (attempt {n_}), {fmt_secs(spent)}" + (f", {fmt_secs(over)} over the time limit" if late else ""))
        db.notify(g.con, f"{g.user['name']} finished {a['subject']}: {a['code']} (attempt {n_})" + (f": {got:g} / {mx:g}" if complete else ": ready for evaluation"), f"/parent/attempt/{a['id']}", student_id=g.user["id"], audience="parents")
        g.con.commit()
        s = claude_settings(a["student_id"])
        if not complete and s.get("claude_auto") == "1" and s.get("claude_key"):
            g.con.execute("UPDATE attempts SET eval_status = 'pending' WHERE id = ?", (a["id"],)); g.con.commit()
            evaluator.evaluate_in_background(a["id"], app.config["DB_PATH"], key=s["claude_key"])
        to = parent_emails(g.user["id"])
        if to:
            qs = questions_for(a["assessment_id"], a["id"]); secs = section_summary(qs)
            lines = [f"{g.user['name']} has finished {a['subject']}: {a['code']} {a['title'] or ''} (attempt {n_}).", "",
                     f"Time taken: {fmt_secs(spent)}" + (f" ({fmt_secs(over)} over the {a['time_limit']}-minute limit)" if late else ""), f"Questions answered: {sum(x['answered'] for x in secs)} of {sum(x['total'] for x in secs)}", ""]
            lines += [f"  {x['name']}: {x['answered']} of {x['total']} answered" for x in secs]
            lines += ["", ("The attached Excel file" if s.get("email_attach") == "1" else "The Excel file (download it from the portal: Evaluate > All results)") +
                      f" has every question, its marks, the mark scheme, the answers given, the rough work and how sure {g.user['name']} was.",
                      "To evaluate with Claude: open claude.ai, attach the file, and paste the prompt from its 'How to use' sheet.",
                      "Claude fills in the marks, feedback, a model answer and the reason for each mark lost (Mark deductions).",
                      "Then upload Claude's completed file in the portal: Evaluate > Upload evaluation. You can check or change everything afterwards on the work's review page."]
            if s.get("portal_url"): lines += ["", f"Open in the portal: {s['portal_url'].rstrip('/')}/parent/attempt/{a['id']}"]
            att = []
            if s.get("email_attach") == "1":
                try: att = [(f"{a['subject']}_{a['code']}_attempt{a['attempt_no']}.xlsx".replace(" ", "_"), excel_io.export_attempts(g.con, [a["id"]], g.settings))]
                except Exception as e_:                      # V38-B25: the attachment never stops a hand-in; the email says where to get the file instead
                    lines = [l.replace("The attached Excel file", "The Excel file (it couldn't be attached this time: download it from the portal, Evaluate > All results)", 1) for l in lines]
                    problems.record(P["data"], "system", "The Excel file for an emailed hand-in couldn't be made", shown="(email sent without it)", user=g.user["username"], area="EXCEL", technical=repr(e_)[:300])
            dbp = app.config["DB_PATH"]
            def done(ok, info):
                c = db.connect(dbp); db.log(c, None, "Email to parent", ("sent" if ok else info)); c.commit(); c.close()
            mailer.send_in_background(s, to, f"{g.settings.get('portal_name')}: {g.user['name']} finished {a['code']}", "\n".join(lines), att, done)

    # ------------------------------------------------------------------ student portal
    def year_no(y):
        m = re.search(r"(\d+)", y or ""); return int(m.group(1)) if m else 0

    def student_years(u):
        """The student's own year first, then earlier years if their parent allows revision of them."""
        cur = u["year"] or g.settings.get("default_year") or "Year 7"
        years = [cur]
        if u["show_earlier_years"]:
            years += sorted({r[0] for r in g.con.execute("SELECT DISTINCT year FROM subjects") if r[0] != cur and 0 < year_no(r[0]) < year_no(cur)}, key=year_no, reverse=True)
        return years

    def system_minutes(total_marks, n_questions):
        """The timer the portal sets for built and surprise tests: about a minute per mark, plus a little reading time."""
        return max(5, int(round(total_marks * 1.0 + n_questions * 0.25)))

    @app.route("/student")
    @login_required("student")
    def student_home():
        sid = g.user["id"]
        subjects = []; years = student_years(g.user)
        for s in g.con.execute(f"SELECT * FROM subjects WHERE year IN ({','.join('?' * len(years))}) AND COALESCE(active, 1) = 1 ORDER BY name", years):      # a subject switched off isn't offered
            n = g.con.execute("SELECT COUNT(*) FROM assessments WHERE subject_id = ? AND active = 1 AND generated = 0", (s["id"],)).fetchone()[0]
            if not n: continue
            done = g.con.execute("SELECT COUNT(DISTINCT t.assessment_id) FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE x.subject_id = ? AND t.student_id = ? AND t.status != 'in_progress' AND x.generated = 0", (s["id"], sid)).fetchone()[0]
            subjects.append({"id": s["id"], "name": s["name"], "year": s["year"], "total": n, "done": done, "current": s["year"] == years[0]})
        subjects.sort(key=lambda x: (not x["current"], -year_no(x["year"]), x["name"] == "Mixed subjects", x["name"]))
        inprog = g.con.execute("SELECT t.*, x.code, x.title, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                               "WHERE t.student_id = ? AND t.status = 'in_progress' ORDER BY t.started_at DESC", (sid,)).fetchall()
        recent = g.con.execute("SELECT t.*, x.code, x.title, x.kind, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                               "WHERE t.student_id = ? AND t.status != 'in_progress' ORDER BY t.submitted_at DESC LIMIT 6", (sid,)).fetchall()
        mistakes = len(mistake_questions(sid)); secs = section_stats(sid)
        return render_template("student_home.html", subjects=subjects, inprog=inprog, recent=recent, stats=student_stats(sid), mistakes=mistakes, my_year=years[0],
                               assign=[a for a in tracking.assignments(g.con, sid) if a["state"] != "done" or a["created_at"] >= (timekeeper.today() - datetime.timedelta(days=7)).isoformat()],
                               goals=tracking.goals(g.con, g.settings, sid), cal=tracking.calendar(g.con, sid), next=tracking.suggestions(g.con, sid, secs["weak"], mistakes))

    @app.route("/student/subject/<int:sid>")
    @login_required("student")
    def student_subject(sid):
        subj = g.con.execute("SELECT * FROM subjects WHERE id = ?", (sid,)).fetchone() or abort(404)
        if subj["year"] not in student_years(g.user): abort(404)
        rows = g.con.execute("SELECT x.*, tp.name AS topic, tp.pos AS tpos, (SELECT COUNT(*) FROM questions q WHERE q.assessment_id = x.id) AS nq, "
                             "(SELECT COUNT(*) FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = ? AND t.status != 'in_progress') AS tries, "
                             "(SELECT MAX(CASE WHEN t.max_score > 0 AND t.score IS NOT NULL THEN 100.0 * t.score / t.max_score END) FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = ?) AS best, "
                             "(SELECT t.id FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = ? AND t.status = 'in_progress' LIMIT 1) AS open_id "
                             "FROM assessments x LEFT JOIN topics tp ON tp.id = x.topic_id WHERE x.subject_id = ? AND x.active = 1 AND x.generated = 0 ORDER BY tp.pos, x.pos", (g.user["id"],) * 3 + (sid,)).fetchall()
        topics = {}
        for r in rows: topics.setdefault(r["topic"] or "General", []).append(r)
        kind = request.args.get("kind", "")
        counts = {}
        for r in g.con.execute("SELECT tp.id AS tid, tp.name AS topic, x.kind, q.qtype, COUNT(*) AS n FROM questions q JOIN assessments x ON x.id = q.assessment_id LEFT JOIN topics tp ON tp.id = x.topic_id "
                               "WHERE x.subject_id = ? AND x.active = 1 AND x.generated = 0 GROUP BY tp.id, x.kind, q.qtype", (sid,)):
            c = counts.setdefault(r["topic"] or "General", {"tid": r["tid"], "mcq": 0, "Activity": 0, "Homework": 0, "all": 0})
            c["all"] += r["n"]
            if r["qtype"] == "MCQ": c["mcq"] += r["n"]
            if r["kind"] in ("Activity", "Homework"): c[r["kind"]] += r["n"]
        by_section = {r[0]: r[1] for r in g.con.execute("SELECT lower(q.section), COUNT(*) FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.subject_id = ? AND x.active = 1 AND x.generated = 0 AND q.qtype = 'MCQ' GROUP BY 1", (sid,))}
        for tname, c in counts.items(): c["mcq"] = max(c["mcq"], by_section.get(re.sub(r"^\d+\.\s*", "", tname).lower(), 0))
        return render_template("student_subject.html", subj=subj, topics=topics, kind=kind, kinds=sorted({r["kind"] for r in rows}), counts=counts)

    @app.route("/start/<int:aid>", methods=["POST"])
    @login_required("student")
    def start(aid):
        x = g.con.execute("SELECT x.*, s.name AS subject FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ? AND x.active = 1", (aid,)).fetchone() or abort(404)
        sched = g.con.execute("SELECT MIN(COALESCE(available_from, '')) FROM assignments WHERE assessment_id = ? AND student_id = ?", (aid, g.user["id"])).fetchone()[0]
        if sched and sched > db.now() and not g.con.execute("SELECT 1 FROM attempts WHERE assessment_id = ? AND student_id = ?", (aid, g.user["id"])).fetchone():
            flash(f"This test opens on {fmt_time(sched)}.", "error"); return redirect(url_for("student_home"))
        if x["generated"] and not (x["made_by"] == g.user["id"] or g.con.execute("SELECT 1 FROM assignments WHERE assessment_id = ? AND student_id = ?", (aid, g.user["id"])).fetchone()
                                   or g.con.execute("SELECT 1 FROM attempts WHERE assessment_id = ? AND student_id = ?", (aid, g.user["id"])).fetchone()):
            audit_event("security", "Refused: test belongs to someone else", str(aid), 403); suspicious("forbidden", f"test {aid}"); g.con.commit(); abort(403)
        open_ = g.con.execute("SELECT id FROM attempts WHERE assessment_id = ? AND student_id = ? AND status = 'in_progress'", (aid, g.user["id"])).fetchone()
        if open_: flash("You've already started this one, so you're carrying on where you left off.", "ok"); return redirect(url_for("take", tid=open_["id"]))
        if g.con.execute("SELECT 1 FROM attempts WHERE assessment_id = ? AND student_id = ? AND status = 'submitted' AND id = (SELECT MAX(id) FROM attempts WHERE assessment_id = ? AND student_id = ?)",
                         (aid, g.user["id"], aid, g.user["id"])).fetchone():
            flash(f"You've already handed in {x['code']} and it's waiting for evaluation, so it can't be started again yet. Try a different test: it helps you learn more. "
                  "You can try this one again once it's been marked.", "error")
            return redirect(request.referrer if (request.referrer or "").startswith(request.host_url) else url_for("find_tests"))
        if mode_for(aid, g.user) == "exam" and request.form.get("begin") != "1": return redirect(url_for("exam_intro", aid=aid))   # exam mode: read the instructions first
        n = _grading.next_attempt_no(g.con, g.user["id"], aid)
        tid = g.con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, status, max_score, started_tzoff) VALUES (?,?,?,?,?,?,?)",
                            (aid, g.user["id"], n, db.now(), "in_progress", x["total_marks"], timekeeper.offset_minutes())).lastrowid
        g.con.execute("UPDATE attempts SET mode = ? WHERE id = ?", (mode_for(aid, g.user), tid))
        log("Started", f"{x['subject']}: {x['code']} (attempt {n})")
        return redirect(url_for("take", tid=tid))

    def own_attempt(tid):
        a = attempt_row(tid)
        if a["student_id"] != g.user["id"]:
            audit_event("security", "Refused: another student's attempt", str(tid), 403); suspicious("forbidden", f"attempt {tid}"); g.con.commit(); abort(403)
        return a

    EXAM_KINDS = ("Practice Test", "Surprise Test")
    EXAM_OK = {"take", "save", "summary", "exam_left", "logout", "static", "media", "exam_intro", "start", "heartbeat"}   # heartbeats must reach the server during an exam too

    def mode_for(aid, student):
        """Practice mode (the default) or exam mode: what the parent chose when setting this test, otherwise the child's setting for tests they start themselves."""
        asg = g.con.execute("SELECT mode FROM assignments WHERE assessment_id = ? AND student_id = ? ORDER BY id DESC LIMIT 1", (aid, student["id"])).fetchone()
        m = (asg["mode"] if asg else None) or (student["self_mode"] if "self_mode" in student.keys() else None) or "practice"
        if asg and m != "exam":                                        # work set by a parent: the kinds the parent always wants under exam conditions
            kind = g.con.execute("SELECT kind FROM assessments WHERE id = ?", (aid,)).fetchone()
            if kind and kind["kind"] in [k for k in (g.settings.get("exam_kinds") or "").split(",") if k]: m = "exam"
        return "exam" if m == "exam" else "practice"

    def exam_overdue(a):
        """Exam mode hands the paper in when time runs out: the server's clock decides, with 30 seconds' grace for the automatic hand-in."""
        if (a["mode"] if "mode" in a.keys() else None) != "exam" or not a["time_limit"] or not a["started_at"]: return False
        return since_start(a) > a["time_limit"] * 60 + 30

    def since_start(a):
        """Seconds since the attempt started, corrected for clock changes when its offset was stored (V38-B28)."""
        return timekeeper.seconds_since(a["started_at"], a["started_tzoff"] if "started_tzoff" in a.keys() else None)

    def failed_sources(sid):
        """Questions (by their original in the bank) the student lost marks on the last time they answered them."""
        last = {}
        for r in g.con.execute("SELECT COALESCE(q.source_qid, q.id) AS src, r.marks AS got, q.marks AS mx FROM responses r JOIN questions q ON q.id = r.question_id "
                               "JOIN attempts t ON t.id = r.attempt_id WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL ORDER BY t.id", (sid,)):
            last[r["src"]] = r["got"] < (r["mx"] or 0)
        return {k for k, v in last.items() if v}

    @app.route("/exam/<int:aid>")
    @login_required("student")
    def exam_intro(aid):
        x = g.con.execute("SELECT x.*, s.name AS subject, (SELECT COUNT(*) FROM questions q WHERE q.assessment_id = x.id) AS nq FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ? AND x.active = 1", (aid,)).fetchone() or abort(404)
        going = g.con.execute("SELECT id FROM attempts WHERE assessment_id = ? AND student_id = ? AND status = 'in_progress'", (aid, g.user["id"])).fetchone()
        if going: return redirect(url_for("take", tid=going["id"]))
        if mode_for(aid, g.user) != "exam": return redirect(url_for("student_home"))
        return render_template("exam_intro.html", x=x, strict=True)

    @app.route("/parent/content/<int:aid>/marks", methods=["POST"])
    @login_required("content")
    def parent_question_marks(aid):
        """The same question can be worth different marks in different tests: this changes it in this test only."""
        x = g.con.execute("SELECT * FROM assessments WHERE id = ?", (aid,)).fetchone() or abort(404)
        changed = []
        for q in g.con.execute("SELECT id, qno, marks FROM questions WHERE assessment_id = ?", (aid,)).fetchall():
            v = request.form.get(f"m{q['id']}", "").strip()
            try: v = float(v)
            except ValueError: continue
            if v != q["marks"] and 0.5 <= v <= 50 and (v * 2).is_integer(): changed.append((q, v))
        if not changed: flash("No marks were changed (marks go from 0.5 to 50, in halves).", "error"); return redirect(url_for("parent_preview", aid=aid))
        inv = (journal.snapshot(g.con, "questions", f"assessment_id = ?", (aid,), existing=True) + journal.snapshot(g.con, "attempts", "assessment_id = ?", (aid,), existing=True)
               + journal.snapshot(g.con, "responses", "attempt_id IN (SELECT id FROM attempts WHERE assessment_id = ?)", (aid,), existing=True) + journal.snapshot(g.con, "assessments", "id = ?", (aid,), existing=True))
        for q, v in changed:
            g.con.execute("UPDATE questions SET marks = ? WHERE id = ?", (v, q["id"]))
            g.con.execute("UPDATE responses SET marks = ? WHERE question_id = ? AND marks > ?", (v, q["id"], v))      # nobody keeps more marks than the question is now worth
        total = db.recompute_assessment(g.con, aid)
        J(f"Changed marks in {x['code']}", inv); log("Changed question marks", f"{x['code']}: " + ", ".join(f"{q['qno']} {q['marks']:g}->{v:g}" for q, v in changed))
        flash(f"Marks changed in {x['code']} only ({len(changed)} question(s)); it's now worth {total:g} marks. Other tests using these questions keep their own marks.", "ok")
        return redirect(url_for("parent_preview", aid=aid))

    @app.route("/admin/database")
    @login_required("audit")
    def admin_database():
        return render_template("admin_database.html", r=db.check(g.con))

    def end_early(tid, reason):
        a = attempt_row(tid)
        n = g.con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (a["assessment_id"],)).fetchone()[0]
        done = g.con.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND (COALESCE(answer, '') != '' OR COALESCE(drawing, '') != '')", (tid,)).fetchone()[0]
        finish_attempt(a)
        g.con.execute("UPDATE attempts SET ended_early = 1, end_reason = ? WHERE id = ?", (f"{reason} (answered {done} of {n})", tid))
        stu = g.con.execute("SELECT name FROM users WHERE id = ?", (a["student_id"],)).fetchone()["name"]
        db.notify(g.con, f"{stu} ended {a['code']} early: answered {done} of {n}. It can be marked as it is.", f"/parent/attempt/{tid}", student_id=a["student_id"], audience="parents")
        log("Ended a test early", f"{a['code']}: {reason}, answered {done} of {n}")

    @app.route("/parent/attempt/<int:tid>/close", methods=["POST"])
    @login_required("parent")
    def parent_close_attempt(tid):
        a = attempt_row(tid)
        if a["student_id"] not in kid_ids(): abort(403)
        if a["status"] == "in_progress": end_early(tid, "Closed by a parent"); flash("Closed and handed in, so it can be marked.", "ok")
        return redirect(url_for("parent_attempt", tid=tid))

    # ---------------- integrity guard, error reports and alerts for admins
    def report_error(label, details, told="", alert=True, kind="system"):
        """Saves an error report (Admin > Error log) with the technical detail. With alert, every admin gets a notice and an email.
        The person who hit the problem is only ever shown a plain message (see friendly.py)."""
        from . import problems
        who = g.user["username"] if g.get("user") is not None else "(system)"
        fn = record_here(kind, label, shown=told, technical=str(details), status=500 if kind == "system" else "") if has_request_context() else problems.write(P["data"], label, details, user=who, told=told, kind=kind)
        if alert:
            try:
                db.notify(g.con, f"Problem: {label}. See Admin > Error log ({fn}).", "/admin/errors", audience="admin", ref=f"err:{fn}"); g.con.commit()
                to = admin_emails()
                if to and g.settings.get("alert_security_change", "1") == "1":
                    mailer.send_in_background(g.settings, to, f"{g.settings.get('portal_name', 'Student Desk')} problem: {label}",
                                              f"{label}\n\nThe full report is in Admin > Error log ({fn}).\n\nTime: {db.now()}")
            except Exception: pass
        AUD.write(category="system", action=f"Error report: {label}", user=who if who != "(system)" else "(system)", detail=fn, status=500)
        return fn

    def failed(label, exc, plain=None, alert=False, service="the service"):
        """A failed operation: the detail goes into an error report, and the person gets a plain message worded for their role."""
        from . import friendly
        plain = plain or friendly.why(exc, service)
        msg = friendly.for_role(plain, friendly.role(g.get("user"), caps(g.get("user"))), reported=True)
        fn = report_error(label, friendly.details(exc), told=msg, alert=alert, kind="operation")
        g.setdefault("recorded_msgs", set()).add(msg)
        return msg, fn

    def told(plain):
        from . import friendly
        return friendly.for_role(plain, friendly.role(g.get("user"), caps(g.get("user"))))
    app.config["FAILED"] = failed; app.config["TOLD"] = told

    def integrity_state():
        c = g.con
        hist = c.execute("SELECT q.id, q.assessment_id, q.marks, q.text, q.answer, q.options FROM questions q WHERE q.assessment_id IN "
                         "(SELECT assessment_id FROM attempts UNION SELECT assessment_id FROM assignments) ORDER BY q.id").fetchall()
        res = c.execute("SELECT id, score, max_score, status FROM attempts ORDER BY id").fetchall()
        return {"counts": {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("users", "attempts", "responses", "assignments", "subjects", "topics")},
                "hist": hashlib.sha256(repr([tuple(r) for r in hist]).encode()).hexdigest(), "results": hashlib.sha256(repr([tuple(r) for r in res]).encode()).hexdigest()}

    def guarded(label, fn, results_may_change=False):
        """Runs a change in one transaction, then checks that nothing was lost: every account, attempt, answer and set test still there,
        every question used by a past or set test unchanged, results unchanged (unless marking), and the database check clean.
        If anything is wrong, the whole change is rolled back and the admins get an error report."""
        from . import friendly
        who = friendly.role(g.get("user"), caps(g.get("user")))
        g.con.commit(); before = integrity_state()
        try: result = fn()
        except Exception:
            msg = friendly.for_role(f"{label} didn't work, so nothing was changed", who, reported=True)
            g.con.rollback(); report_error(f"{label} failed and was rolled back", traceback.format_exc(), told=msg)
            return None, [msg]
        after = integrity_state(); probs = []
        for t, n in before["counts"].items():
            if after["counts"][t] < n: probs.append(f"{n - after['counts'][t]} {t} would have been lost")
        if after["hist"] != before["hist"]: probs.append("questions used by past or set tests would have changed")
        if not results_may_change and after["results"] != before["results"]: probs.append("past results would have changed")
        chk = db.check(g.con)
        if not chk["ok"]: probs += chk["problems"]
        if probs:
            plain = f"{label} was cancelled to keep your data safe, so nothing was changed"
            if any("past" in p_ or "lost" in p_ for p_ in probs) and who != "admin":
                plain += " (it would have changed or removed work that's already been done)"
            msg = friendly.for_role(plain, who, reported=True)
            g.con.rollback(); report_error(f"{label} rolled back by the integrity check", "\n".join(probs), told=msg, kind="operation")
            return None, [msg]
        g.con.commit(); return result, []

    def who_am_i():
        from . import friendly
        return friendly.role(g.get("user"), caps(g.get("user"))) if g.get("con") is not None else "anon"

    NOISE = ("/favicon.ico", "/apple-touch-icon", "/robots.txt", "/.well-known/", "/sitemap.xml")

    def error_page(title, text, code, link=True, ecode=None):
        """Every error page: a plain explanation for the person's role, a code they can quote, and a way back. The error log gets the details."""
        kind = {400: "input", 413: "input", 500: "system"}.get(code, "access")
        if ecode is None:
            ecode = {400: "IN-400-FORM" if "form" in text.lower() else "IN-400", 403: "AC-403", 404: "AC-404", 405: "AC-405", 413: "IN-413"}.get(code, f"AC-{code}")
            if g.get("con") is not None and not request.path.startswith(NOISE):
                record_here(kind, title, shown=text, code=ecode, status=code, technical=f"{request.method} {request.path} answered {code} ({title}).")
        try: return render_template("message.html", title=title, text=text, back=link, code=code, ecode=ecode), code
        except Exception: return f"<h1>{title}</h1><p>{text}</p>", code

    @app.errorhandler(500)
    def server_error(e):
        fn = ""; ecode = "SY-500"
        disk = config.version_on_disk(); stale = bool(disk) and disk != config.VERSION     # SD-001: the program was replaced under this process
        restart = (f"The program files were replaced while the portal kept running: it is still running version {config.VERSION}, but version {disk} is installed. "
                   "Restart the portal: double-click stop_portal.bat (as administrator if it was started that way) and type yes, then double-click start_portal.bat. "
                   "If it starts at boot for every Windows user, restart the 'Student Desk portal' task as administrator (called 'Study Desk portal' if it was set up before version 38).") if stale else ""
        try:
            g.con.rollback(); fn = report_error(f"Server error on {request.path}", traceback.format_exc() + (f"\n{restart}" if stale else ""), told="Something went wrong on the portal's side (the page shown depends on who it was).")
            from . import problems
            ecode = (problems.get(P["data"], fn) or {}).get("code") or ecode
        except Exception: pass
        who = who_am_i()
        if stale and who == "admin":
            return error_page("Something went wrong", f"This page couldn't open because the portal needs a restart. {restart} The details are in Admin > Error log{f' ({fn})' if fn else ''}.", 500, ecode=ecode)
        text = {"admin": f"Something went wrong on the portal's side and what you were doing wasn't finished. Try again. The technical details are in Admin > Error log{f' ({fn})' if fn else ''}.",
                "parent": "Something went wrong on the portal's side and what you were doing wasn't finished. Please try again. The admin has been told.",
                "student": "Something went wrong on the portal's side. It isn't your fault. Go back and try again; if it keeps happening, tell a parent."}.get(who, "Something went wrong on the portal's side. Please try again in a moment.")
        return error_page("Something went wrong", text, 500, ecode=ecode)

    @app.route("/attempt/<int:tid>/left", methods=["POST"])
    @login_required("student")
    def exam_left(tid):
        a = own_attempt(tid)
        if a["status"] == "in_progress" and a["mode"] == "exam":
            g.con.execute("UPDATE attempts SET left_page = COALESCE(left_page, 0) + 1 WHERE id = ?", (tid,)); audit_event("activity", "Left the exam page", f"attempt {tid}")
        return jsonify(ok=True)

    @app.route("/attempt/<int:tid>")
    @login_required("student")
    def take(tid):
        a = own_attempt(tid)
        if a["status"] != "in_progress": return redirect(url_for("summary", tid=tid))
        if a["limit_minutes"] is None:          # the timer is fixed when the test starts: later changes to defaults don't touch it
            x0 = g.con.execute("SELECT time_limit, kind, total_marks FROM assessments WHERE id = ?", (a["assessment_id"],)).fetchone()
            lm = x0["time_limit"] if x0["time_limit"] is not None else default_minutes(x0["kind"], x0["total_marks"], g.con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (a["assessment_id"],)).fetchone()[0])
            g.con.execute("UPDATE attempts SET limit_minutes = ? WHERE id = ?", (lm or 0, tid)); g.con.commit(); a = attempt_row(tid)     # V38-B48: saved before the page is built
        if exam_overdue(a):
            finish_attempt(a); flash("Time's up: your paper was handed in, just like in a real exam.", "ok"); return redirect(url_for("summary", tid=tid))
        qs = questions_for(a["assessment_id"], tid)
        for d in qs: d["source"] = d.get("source_qid") or d["id"]
        qtimes = {str(d["id"]): d["secs"] for d in qs if d.get("secs")}
        exam = a["mode"] == "exam"
        repeat = failed_sources(g.user["id"]) if a["kind"] in ("Quiz", "Homework") and g.user["repeat_mistakes"] else set()
        for d in qs: d["repeat"] = d["source"] in repeat
        return render_template("take.html", a=a, qs=qs, qtimes=json.dumps(qtimes), active=a["active_seconds"] or 0, limit=(a["time_limit"] or 0) * 60,
                               exam=exam, strict=exam, repeat=repeat,
                               wall_left=(int(a["time_limit"] * 60 - since_start(a)) if exam and a["time_limit"] else None))

    @app.route("/attempt/<int:tid>/save", methods=["POST"])
    @login_required("student")
    def save(tid):
        a = own_attempt(tid)
        if a["status"] != "in_progress":
            if request.headers.get("X-Requested-With"): return jsonify(ok=False, msg="This attempt has already been handed in.")
            return redirect(url_for("summary", tid=tid))
        if exam_overdue(a):
            finish_attempt(a)
            if request.headers.get("X-Requested-With"): return jsonify(ok=False, msg="Time's up: your paper was handed in.", done=True)
            flash("Time's up: your paper was handed in at the deadline. Answers after the deadline weren't saved.", "ok"); return redirect(url_for("summary", tid=tid))
        save_answers(a, request.form)
        if request.headers.get("X-Requested-With"): return jsonify(ok=True, at=timekeeper.now().strftime("%H:%M"))
        if request.form.get("action") == "end":
            end_early(tid, (request.form.get("reason") or "Ended by the student")[:80]); flash("Ended. What you've done so far has been handed in, so it can be marked.", "ok")
            return redirect(url_for("summary", tid=tid))
        if request.form.get("action") == "submit":
            finish_attempt(attempt_row(tid))
            return redirect(url_for("summary", tid=tid))
        log("Saved for later", f"{a['subject']}: {a['code']}")
        flash("Your answers are saved. You can carry on later.", "ok")
        return redirect(url_for("student_home") if request.form.get("action") == "exit" else url_for("take", tid=tid))

    @app.route("/attempt/<int:tid>/summary")
    @login_required("student")
    def summary(tid):
        a = own_attempt(tid)
        if a["status"] == "in_progress": return redirect(url_for("take", tid=tid))
        qs = questions_for(a["assessment_id"], tid)
        show = a["status"] == "evaluated" and g.settings.get("show_results") == "1"
        if not show:
            for d in qs: d["got"] = None; d["feedback"] = ""; d["model_answer"] = ""; d["deductions"] = []
        else:
            # model answers appear only after marking; MCQ shows the correct letter
            for d, q in zip(qs, questions_for(a["assessment_id"], with_answers=True)):
                if d["qtype"] == "MCQ" and not d["model_answer"]:
                    k = "ABCD".find((q.get("answer") or "?")[:1]); d["model_answer"] = f"{q['answer']}: {d['options'][k]}" if 0 <= k < len(d["options"]) else ""
            fixes = {r_["question_id"]: r_ for r_ in g.con.execute("SELECT * FROM corrections WHERE attempt_id = ?", (tid,))}
            can_fix = app.config["FIXABLE"](a)
            for d in qs:
                if d.get("got") is not None and d["got"] < (d["marks"] or 0):
                    c_ = fixes.get(d["id"])
                    if not c_ and can_fix: d["model_answer"] = ""; d["fix_url"] = url_for("fix_it", tid=tid, qid=d["id"])     # try to fix it first; the answer comes after
                    elif c_: d["correction"] = dict(c_)
        if g.user["role"] == "student":
            g.con.execute("UPDATE notifications SET seen = 1 WHERE seen = 0 AND student_id = ? AND link LIKE ?", (g.user["id"], f"/attempt/{tid}/summary%")); g.con.commit()     # V38-B48: saved before the page is built
        from . import learning as _lrn
        log("Viewed summary", f"{a['subject']}: {a['code']} (attempt {a['attempt_no']})")
        pos = _grading.position(g.con, a)
        return render_template("summary.html", a=a, qs=qs, secs=section_summary(qs), show=show, timing=timing(qs), best=show and _lrn.personal_best(g.con, a),
                               pos=pos, sib=_grading.siblings(g.con, a), src_label=_grading.SOURCE_LABELS.get(a["eval_source"] or "", ""),
                               slow=[d for d in qs if (d.get("secs") or 0) > max(120, 120 * (d["marks"] or 1))][:3])

    @app.route("/attempt/<int:tid>/status")
    @login_required("student")
    def status(tid):
        a = own_attempt(tid); return jsonify(status=a["status"], eval_status=a["eval_status"] or "")

    def mistake_questions(sid):
        """Latest marked attempt at each question where marks were lost (mapped back to the original question)."""
        rows = g.con.execute("SELECT COALESCE(q.source_qid, q.id) AS qid, r.marks AS got, q.marks AS max, t.submitted_at FROM responses r JOIN questions q ON q.id = r.question_id "
                             "JOIN attempts t ON t.id = r.attempt_id WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL ORDER BY t.submitted_at", (sid,)).fetchall()
        latest = {}
        for r in rows: latest[r["qid"]] = r
        return [qid for qid, r in latest.items() if r["got"] < (r["max"] or 0)]

    TIMER_KINDS = {"Quiz": "quiz", "Homework": "homework", "Activity": "activity", "Practice Test": "practice", "Surprise Test": "surprise"}
    TIMER_DEFAULTS = {"quiz": "15", "homework": "30", "activity": "30", "practice": "marks", "surprise": "marks"}

    def default_minutes(kind, marks, nq=0):
        """The parent's default timer for this kind of test: minutes, 'marks' (1 minute per mark plus a little reading time per question) or 0 (no time limit)."""
        k = TIMER_KINDS.get(kind)
        if not k: return None
        v = (g.settings.get(f"timer_{k}") or TIMER_DEFAULTS[k]).strip()
        if v == "marks": return max(5, round((marks or 0) + nq * 0.25))
        return int(v) if whole_number(v) and int(v) > 0 else None             # 0 or 'none': no time limit

    def make_generated(subject_id, title, kind, qids, minutes=None):
        if minutes is None and qids:
            minutes = default_minutes(kind, sum(r[0] or 0 for r in g.con.execute(f"SELECT marks FROM questions WHERE id IN ({','.join('?' * len(qids))})", tuple(qids))), len(qids))
        aid = g.con.execute("INSERT INTO assessments(subject_id, code, title, kind, time_limit, total_marks, active, generated, created_at) VALUES (?,?,?,?,?,?,1,1,?)",
                            (subject_id, title, "", kind, minutes, 0, db.now())).lastrowid
        total = 0
        for p, qid in enumerate(qids):
            q = g.con.execute("SELECT * FROM questions WHERE id = ?", (qid,)).fetchone()
            g.con.execute("INSERT INTO questions(assessment_id, pos, section, qno, qtype, shared, text, options, answer, marks, images, extra, source_qid, img_dims) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (aid, p, q["section"], f"Q{p + 1}", q["qtype"], q["shared"], q["text"], q["options"], q["answer"], q["marks"], q["images"], q["extra"], qid, q["img_dims"]))
            total += q["marks"] or 0
        g.con.execute("UPDATE assessments SET total_marks = ? WHERE id = ?", (total, aid))
        if qids:                                   # a test made from one topic belongs to that topic, so its results count in the topic's progress
            tps = {r[0] for r in g.con.execute(f"SELECT DISTINCT x.topic_id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE q.id IN ({','.join('?' * len(qids))})", tuple(qids)) if r[0]}
            if len(tps) == 1: g.con.execute("UPDATE assessments SET topic_id = ? WHERE id = ? AND topic_id IS NULL", (tps.pop(), aid))
        return aid

    TEST_KINDS = {"quiz": ("Quiz", 10), "activity": ("Activity", 15), "homework": ("Homework", 20), "practice": ("Practice Test", 30), "mixed": ("Practice Test", 40)}

    def pick_questions(pool, target_marks, by_count=False, rng=None):
        """Takes questions from each topic in turn until the target is reached (target = marks, or number of questions).
        rng: a seeded random.Random, so the same choice picks the same questions again (the surprise-test summary, 38.0 R5)."""
        rng = rng or random
        topics = {}
        for r in pool: topics.setdefault(r["tname"] or "General", []).append(r)
        for v in topics.values(): rng.shuffle(v)
        order = list(topics); rng.shuffle(order); out, total = [], 0
        first = True                      # every chosen topic gets at least one question, even if one big question alone would reach the target
        while (total < target_marks or first) and any(topics.values()):
            for t in order:
                if topics[t] and (total < target_marks or first):
                    q = topics[t].pop(); out.append(q["id"]); total += 1 if by_count else (q["marks"] or 1)
            first = False
        return out

    def build_test(student, kind, subject, topic_id=None):
        """Builds a test from the question bank for a student's years. Used by students themselves and by parents.
        Returns (assessment id, title) or (None, reason)."""
        if kind not in TEST_KINDS: return None, "Unknown kind of test."
        years = student_years(student); label, target = TEST_KINDS[kind]
        if subject == "all":
            subs = [r["id"] for r in g.con.execute("SELECT id FROM subjects WHERE year = ? AND name != 'Mixed subjects'", (years[0],))]
            home_subject = db.subject_id(g.con, "Mixed subjects", years[0]); name = "All subjects"
        else:
            if not whole_number(str(subject)): return None, "Choose a subject."            # SD-005: a missing or made-up subject is a message, not an error
            subj = g.con.execute("SELECT * FROM subjects WHERE id = ?", (int(subject),)).fetchone()
            if not subj or subj["year"] not in years: return None, "That subject isn't in this student's years."
            subs = [subj["id"]]; home_subject = subj["id"]; name = subj["name"]
        sql = ("SELECT q.id, q.marks, tp.name AS tname FROM questions q JOIN assessments x ON x.id = q.assessment_id LEFT JOIN topics tp ON tp.id = x.topic_id "
               f"WHERE x.subject_id IN ({','.join('?' * len(subs)) or 'NULL'}) AND x.generated = 0 AND x.active = 1 AND q.marks > 0")
        args = list(subs)
        if topic_id:
            # a topic's own questions, plus questions from quizzes and practice tests whose section is that topic
            trow = g.con.execute("SELECT subject_id, name FROM topics WHERE id = ?", (topic_id,)).fetchone()
            if not trow or trow["subject_id"] not in subs: return None, "That topic isn't in this subject."
            sql += " AND (x.topic_id = ? OR (x.subject_id = ? AND lower(q.section) = lower(?)))"; args += [topic_id, trow["subject_id"], re.sub(r"^\d+\.\s*", "", trow["name"])]
        if kind == "quiz": sql += " AND q.qtype = 'MCQ'"
        if kind in ("activity", "homework"): sql += " AND x.kind = ?"; args.append(label)
        pool = g.con.execute(sql, args).fetchall()
        chosen = []; weak = []
        from . import learning as _learning
        if topic_id and _learning.is_targeted(trow["name"]):
            # V38 R7 (D38-60/61): a 'Targeted practice' topic takes this child's own weak questions in the subject first (refreshed from their
            # newest marked answers), then the topic's imported questions fill the rest, as before. Nothing is copied into the shared bank.
            weak = [w for w in _learning.weak_questions(g.con, student["id"], trow["subject_id"]) if kind != "quiz" or w["qtype"] == "MCQ"]
            used = 0
            for w in weak:
                cost = 1 if kind == "quiz" else (w["marks"] or 1)
                if used + cost > target: continue
                chosen.append(w["id"]); used += cost
            target -= used
        elif kind in ("quiz", "homework") and (student["repeat_mistakes"] if "repeat_mistakes" in student.keys() else 1):
            failed = failed_sources(student["id"]); again = [p for p in pool if p["id"] in failed]; random.shuffle(again)
            budget = target // 2; used = 0
            for p in again:
                cost = 1 if kind == "quiz" else (p["marks"] or 1)
                if used + cost > budget: continue
                chosen.append(p["id"]); used += cost
            target -= used
        qids = chosen + (pick_questions([p for p in pool if p["id"] not in chosen], max(target, 0), by_count=(kind == "quiz")) if target > 0 or not weak else [])   # weak questions filled it
        if len(qids) < 3: return None, "There aren't enough questions of that kind here yet. Try another kind of test."
        tname = g.con.execute("SELECT name FROM topics WHERE id = ?", (topic_id,)).fetchone()["name"] if topic_id else ("mixed topics" if len(subs) == 1 else "mixed subjects")
        title = f"{'Mixed practice test' if kind == 'mixed' else label + (' test' if kind in ('activity', 'homework') else '')}: {name}, {tname}"
        marks = {p["id"]: p["marks"] for p in pool}; marks.update({w["id"]: w["marks"] for w in weak}); total = sum(marks[q] for q in qids)
        _lab = label if kind != "quiz" else "Quiz"
        aid = make_generated(home_subject, title, _lab, qids, minutes=default_minutes(_lab, total, len(qids)) if _lab in TIMER_KINDS else system_minutes(total, len(qids)))
        g.con.execute("UPDATE assessments SET made_by = ? WHERE id = ?", (g.user["id"], aid))
        return aid, title

    @app.route("/student/make-test", methods=["POST"])
    @login_required("student")
    def make_test():
        f = request.form
        aid, title = build_test(g.user, f.get("kind", "quiz"), f.get("subject_id", ""), f.get("topic_id", type=int))
        if not aid:
            flash(title, "error"); return redirect(request.referrer or url_for("student_home"))
        log("Made a test", title)
        return redirect_start(aid)

    @app.route("/student/quiz", methods=["POST"])
    @login_required("student")
    def quick_quiz():
        sid = request.form.get("subject_id", type=int) or 0                                  # SD-005: a missing or made-up subject is a message, not an error
        subj = g.con.execute("SELECT name FROM subjects WHERE id = ?", (sid,)).fetchone()
        if not subj: flash("Choose a subject.", "error"); return redirect(url_for("student_home"))
        pool = [r["id"] for r in g.con.execute("SELECT q.id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.subject_id = ? AND x.generated = 0 AND x.active = 1 AND q.qtype = 'MCQ'", (sid,))]
        if len(pool) < 3: flash("There aren't enough multiple-choice questions in this subject for a quiz yet.", "error"); return redirect(url_for("student_home"))
        name = subj["name"]
        aid = make_generated(sid, f"Quick quiz {timekeeper.now():%d %b %H:%M}", "Quiz", random.sample(pool, min(10, len(pool))), minutes=10)
        log("Made a quick quiz", name)
        return redirect_start(aid)

    def redirect_start(aid):
        if mode_for(aid, g.user) == "exam": return redirect(url_for("exam_intro", aid=aid))
        n = 1
        tid = g.con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, status, max_score, started_tzoff) VALUES (?,?,?,?,?,(SELECT total_marks FROM assessments WHERE id = ?),?)",
                            (aid, g.user["id"], n, db.now(), "in_progress", aid, timekeeper.offset_minutes())).lastrowid
        return redirect(url_for("take", tid=tid))

    @app.route("/student/mistakes", methods=["POST"])
    @login_required("student")
    def mistakes():
        qids = mistake_questions(g.user["id"])
        if not qids: flash("No marked mistakes to practise yet. Well done!", "ok"); return redirect(url_for("student_home"))
        random.shuffle(qids); qids = qids[:15]
        subj = g.con.execute("SELECT x.subject_id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE q.id = ?", (qids[0],)).fetchone()["subject_id"]
        aid = make_generated(subj, f"Practise my mistakes {timekeeper.now():%d %b %H:%M}", "Practice", qids)
        log("Started mistakes practice", f"{len(qids)} questions")
        return redirect_start(aid)

    def student_stats(sid):
        ev = g.con.execute("SELECT t.*, x.code, x.kind, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                           "WHERE t.student_id = ? AND t.status = 'evaluated' AND t.max_score > 0 ORDER BY t.submitted_at", (sid,)).fetchall()
        days = sorted({r["submitted_at"][:10] for r in g.con.execute("SELECT submitted_at FROM attempts WHERE student_id = ? AND submitted_at IS NOT NULL", (sid,))}, reverse=True)
        streak, d = 0, timekeeper.today()
        if days and days[0] != d.isoformat(): d = d - datetime.timedelta(days=1)
        for day in days:
            if day == d.isoformat(): streak += 1; d -= datetime.timedelta(days=1)
            elif day < d.isoformat(): break
        week = (timekeeper.today() - datetime.timedelta(days=6)).isoformat()
        wk = g.con.execute("SELECT COUNT(*), COALESCE(SUM(time_spent), 0) FROM attempts WHERE student_id = ? AND submitted_at >= ?", (sid, week)).fetchone()
        avg = round(sum(100.0 * r["score"] / r["max_score"] for r in ev) / len(ev)) if ev else None
        waiting = g.con.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ? AND status = 'submitted'", (sid,)).fetchone()[0]
        return {"evaluated": ev, "streak": streak, "week_count": wk[0], "week_time": wk[1], "avg": avg, "waiting": waiting}

    def section_stats(sid, subject_id=None):
        q = ("SELECT s.name AS subject, q.section, SUM(r.marks) AS got, SUM(q.marks) AS max, COUNT(*) AS n FROM responses r JOIN questions q ON q.id = r.question_id "
             "JOIN attempts t ON t.id = r.attempt_id JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
             "WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL" + (" AND x.subject_id = ?" if subject_id else "") + " GROUP BY s.name, q.section")
        rows = [dict(r) for r in g.con.execute(q, (sid, subject_id) if subject_id else (sid,))]
        for r in rows: r["pct"] = round(100.0 * r["got"] / r["max"]) if r["max"] else 0
        enough = [r for r in rows if r["max"] >= 4]
        return {"all": sorted(rows, key=lambda r: (r["subject"] or "", r["section"] or "")), "weak": sorted([r for r in enough if r["pct"] < 70], key=lambda r: r["pct"])[:6],
                "strong": sorted([r for r in enough if r["pct"] >= 70], key=lambda r: -r["pct"])[:6]}

    def chart_points(evaluated):
        pts = [{"label": ((r["submitted_at"] or r["evaluated_at"] or r["started_at"] or "") if "evaluated_at" in r.keys() else (r["submitted_at"] or ""))[:10] or "earlier",
                "pct": round(100.0 * r["score"] / r["max_score"]), "name": f"{r['subject']}: {r['code']}"} for r in evaluated if r["max_score"] and r["score"] is not None][-20:]
        return pts

    MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    MONTHS_LONG = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")

    def subject_months(sid, n=6):
        """Marks scored each month by subject, the last n calendar months (this one included), for the Overview's subject-wise chart (38.0, D38-49).
        Same rule as the by-section figures: evaluated attempts, marked questions worth marks. A question copied into a mixed test (a surprise
        test) counts for the subject of the question it came from. A blank subject name shows as "Other subject"; past six subjects, the five
        with the most marks available are kept and the rest join "Other subjects". Series keep the order the subjects were added in."""
        now = timekeeper.now(); y, m = now.year, now.month; keys = []
        for _ in range(n):
            keys.insert(0, (y, m)); y, m = (y, m - 1) if m > 1 else (y - 1, 12)
        months = [{"key": f"{yy:04d}-{mm:02d}", "label": MONTHS[mm - 1] + (f" {yy}" if i == 0 or mm == 1 else ""), "long": f"{MONTHS_LONG[mm - 1]} {yy}"}
                  for i, (yy, mm) in enumerate(keys)]
        start = months[0]["key"] + "-01"; yy, mm = keys[-1]; end = f"{yy + (mm == 12):04d}-{mm % 12 + 1:02d}-01"
        when = "COALESCE(t.submitted_at, t.evaluated_at, t.started_at)"
        rows = g.con.execute(
            f"SELECT substr({when}, 1, 7) AS ym, CASE WHEN so.id IS NOT NULL THEN so.name ELSE s.name END AS subj, "
            "CASE WHEN so.id IS NOT NULL THEN so.id ELSE s.id END AS subj_id, SUM(r.marks) AS got, SUM(q.marks) AS mx "
            "FROM responses r JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id JOIN assessments x ON x.id = t.assessment_id "
            "LEFT JOIN subjects s ON s.id = x.subject_id LEFT JOIN questions oq ON oq.id = q.source_qid LEFT JOIN assessments ox ON ox.id = oq.assessment_id "
            "LEFT JOIN subjects so ON so.id = ox.subject_id "
            f"WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL AND q.marks > 0 AND {when} >= ? AND {when} < ? "
            "GROUP BY ym, subj, subj_id", (sid, start, end)).fetchall()
        subj = {}                                            # name -> {"first": lowest subject id, "max": marks available, "cells": {ym: [got, max]}}
        for r in rows:
            name = (r["subj"] or "").strip() or "Other subject"
            e = subj.setdefault(name, {"first": r["subj_id"] if r["subj_id"] is not None else 10 ** 12, "max": 0.0, "cells": {}})
            if r["subj_id"] is not None: e["first"] = min(e["first"], r["subj_id"])
            e["max"] += r["mx"] or 0; c = e["cells"].setdefault(r["ym"], [0.0, 0.0]); c[0] += r["got"] or 0; c[1] += r["mx"] or 0
        names = list(subj)
        if len(names) > 6:
            keep = sorted(names, key=lambda k: (-subj[k]["max"], k.casefold()))[:5]
            other = {"first": 10 ** 13, "max": 0.0, "cells": {}}
            for k in names:
                if k in keep: continue
                for ym, (a, b) in subj.pop(k)["cells"].items():
                    c = other["cells"].setdefault(ym, [0.0, 0.0]); c[0] += a; c[1] += b
            subj["Other subjects"] = other
        order = sorted(subj, key=lambda k: (k in ("Other subject", "Other subjects"), subj[k]["first"], k.casefold()))
        return {"months": months, "series": [{"name": k, "n": i + 1, "cells": {ym: (round(a, 2), round(b, 2)) for ym, (a, b) in subj[k]["cells"].items()}}
                                             for i, k in enumerate(order)]}

    @app.route("/student/progress")
    @login_required("student")
    def student_progress():
        st = student_stats(g.user["id"])
        return render_template("student_progress.html", stats=st, secs=section_stats(g.user["id"]), pts=chart_points(st["evaluated"]), cal=tracking.calendar(g.con, g.user["id"]))

    # ------------------------------------------------------------------ parent portal
    @app.route("/parent")
    @login_required("parent")
    def parent_home():
        stu = student()
        st = student_stats(stu["id"]) if stu else None
        notes = visible_notes(8)[0]
        waiting = g.con.execute("SELECT t.*, x.code, x.title, x.kind, s.name AS subject, u.name AS student FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                                "JOIN users u ON u.id = t.student_id WHERE t.status = 'submitted'" + in_kids("t.student_id") + " ORDER BY t.submitted_at DESC").fetchall()
        since = (timekeeper.now() - datetime.timedelta(hours=24)).replace(microsecond=0).isoformat(sep=" ")
        sec = {"fails": g.con.execute("SELECT COUNT(*) FROM login_attempts WHERE ok = 0 AND ts >= ?", (since,)).fetchone()[0], "bans": len(security.rules(g.con, "block")),
               "twofa": bool(g.user["totp_enabled"]), "online": g.settings.get("internet_mode", "off") != "off"}
        acts = g.con.execute("SELECT a.*, u.name FROM activity a LEFT JOIN users u ON u.id = a.user_id WHERE (a.user_id = ?" + in_kids("a.user_id").replace(" AND", " OR") + ") ORDER BY a.id DESC LIMIT 10", (g.user["id"],)).fetchall()
        return render_template("parent_home.html", stu=stu, st=st, notes=notes, waiting=waiting, acts=acts, secs=section_stats(stu["id"]) if stu else None,
                               pts=chart_points(st["evaluated"]) if st else [], months=subject_months(stu["id"]) if stu else None, nbank=g.con.execute("SELECT COUNT(*) FROM assessments WHERE generated = 0").fetchone()[0],
                               assign=tracking.assignments(g.con, stu["id"]) if stu else [], goals=tracking.goals(g.con, g.settings, stu["id"]) if stu else None,
                               cal=tracking.calendar(g.con, stu["id"]) if stu else None, sec=sec)

    @app.route("/parent/notifications/seen", methods=["POST"])
    @login_required()
    def notes_seen():
        top = str(visible_notes(1)[2]); setv(f"notif_seen_{g.user['id']}", top)
        if request.form.get("act") == "clear": setv(f"notif_cleared_{g.user['id']}", top)          # cleared from this person's list only
        return redirect(request.referrer or url_for("home"))

    @app.route("/parent/activity")
    @login_required("parent")
    def parent_activity():
        f = request.args; d1 = f.get("from") or (timekeeper.today() - datetime.timedelta(days=7)).isoformat(); d2 = f.get("to") or timekeeper.today().isoformat()
        who = f.get("who", "student")
        sql = "SELECT a.*, u.name, u.role FROM activity a LEFT JOIN users u ON u.id = a.user_id WHERE substr(a.ts, 1, 10) BETWEEN ? AND ?"
        args = [d1, d2]
        if g.user["role"] != "god": sql += " AND (a.user_id = " + str(int(g.user["id"])) + in_kids("a.user_id").replace(" AND", " OR") + ")"
        if who in ("student", "parent"): sql += " AND u.role = ?"; args.append(who)
        elif whole_number(who): sql += " AND u.id = ?"; args.append(int(who))
        rows = g.con.execute(sql + " ORDER BY a.id DESC LIMIT 1000", args).fetchall()
        people = [p for p in g.con.execute("SELECT id, name, role FROM users ORDER BY role, name").fetchall() if p["id"] in kid_ids() or p["id"] == g.user["id"]]
        return render_template("parent_activity.html", rows=rows, d1=d1, d2=d2, who=who, people=people)

    def attempts_query(f):
        sql = ("SELECT t.*, x.code, x.title, x.kind, x.generated, s.name AS subject, u.name AS student, (SELECT COUNT(*) FROM questions q WHERE q.assessment_id = x.id) AS nq, "
               "(SELECT COUNT(*) FROM responses r WHERE r.attempt_id = t.id AND TRIM(COALESCE(r.answer, '')) != '') AS na, "
               "(SELECT COUNT(*) FROM attempts t2 WHERE t2.assessment_id = t.assessment_id AND t2.student_id = t.student_id AND t2.status IN ('submitted', 'evaluated')) AS tries, "
               "(SELECT COUNT(*) FROM attempts t2 WHERE t2.assessment_id = t.assessment_id AND t2.student_id = t.student_id AND t2.status IN ('submitted', 'evaluated') AND "
               "(COALESCE(t2.submitted_at, t2.started_at) < COALESCE(t.submitted_at, t.started_at) OR (COALESCE(t2.submitted_at, t2.started_at) = COALESCE(t.submitted_at, t.started_at) AND t2.id <= t.id))) AS pos "
               "FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id JOIN users u ON u.id = t.student_id WHERE 1 = 1" + in_kids("t.student_id"))
        args = []
        if f.get("subject"): sql += " AND s.id = ?"; args.append(f["subject"])
        if f.get("who"): sql += " AND t.student_id = ?"; args.append(f["who"])
        if f.get("kind"): sql += " AND x.kind = ?"; args.append(f["kind"])
        if f.get("status"): sql += " AND t.status = ?"; args.append(f["status"])
        if (f.get("q") or "").strip():
            like = "%" + _v36.like_escape(f["q"].strip()[:100]) + "%"
            sql += " AND (x.code LIKE ? ESCAPE '\\' OR x.title LIKE ? ESCAPE '\\' OR t.attempt_id LIKE ? ESCAPE '\\' OR t.test_id LIKE ? ESCAPE '\\' OR u.name LIKE ? ESCAPE '\\')"; args += [like] * 5
        if f.get("from"): sql += " AND substr(t.started_at, 1, 10) >= ?"; args.append(f["from"])
        if f.get("to"): sql += " AND substr(t.started_at, 1, 10) <= ?"; args.append(f["to"])
        return g.con.execute(sql + " ORDER BY t.started_at DESC", args).fetchall()

    @app.route("/parent/results")
    @login_required("parent")
    def parent_results():
        rows = attempts_query(request.args)
        return render_template("parent_results.html", rows=rows, f=request.args, subjects=g.con.execute("SELECT * FROM subjects ORDER BY name").fetchall(), kinds=KINDS)

    def kid_attempt(tid):
        a = attempt_row(tid)
        if a["student_id"] not in kid_ids():
            audit_event("security", "Refused: attempt of a child not linked to this parent", str(tid), 403); suspicious("forbidden", f"attempt {tid}"); g.con.commit(); abort(403)
        return a

    @app.route("/parent/attempt/<int:tid>", methods=["GET", "POST"])
    @login_required("parent")
    def parent_attempt(tid):
        a = kid_attempt(tid)
        if request.method == "POST":
            f = request.form; db.begin_write(g.con); g.con.execute("SAVEPOINT mark")
            ev = _grading.begin(g.con, tid, "manual", g.user["id"]); changed = False
            for q in g.con.execute("SELECT id, qno, marks FROM questions WHERE assessment_id = ? ORDER BY pos", (a["assessment_id"],)).fetchall():
                if f"m{q['id']}" not in f: continue
                v = f.get(f"m{q['id']}", "").strip(); mark = None
                if v != "":
                    try: mark = max(0.0, min(float(v.replace(",", ".")), q["marks"] or 0))
                    except ValueError: flash(f"{q['qno']}: '{v[:12]}' isn't a number, so that question wasn't saved.", "error"); continue
                deds, bad = _grading.parse_deductions(f.get(f"ded{q['id']}", ""))
                errs, warns = _grading.check_deductions(deds, mark, q["marks"]) if not bad else (bad, [])
                if f"ded{q['id']}" not in f: deds, errs, warns = _grading.KEEP, [], []      # no deductions box for this question: leave them as they are
                if errs: flash(f"{q['qno']}: " + "; ".join(errs) + ". Its deductions weren't saved; the rest was.", "error"); deds = _grading.KEEP
                for w in warns: flash(f"{q['qno']}: {w}.", "error")
                changed |= _grading.record(g.con, tid, q["id"], "manual", g.user["id"], ev, marks=mark, feedback=f.get(f"f{q['id']}", "").strip()[:4000],
                                           model_answer=f.get(f"mod{q['id']}", "").strip()[:4000] if f"mod{q['id']}" in f else _grading.KEEP, deductions=deds)
            overall = (f.get("strengths", "")[:4000], f.get("improvements", "")[:4000], f.get("overall", "")[:4000])
            if overall != (a["strengths"] or "", a["improvements"] or "", a["overall"] or ""):
                g.con.execute("UPDATE attempts SET strengths = ?, improvements = ?, overall = ? WHERE id = ?", (*overall, tid)); changed = True
            if not changed:
                g.con.execute("ROLLBACK TO mark"); g.con.execute("RELEASE mark"); g.con.commit()
                flash("Nothing had changed, so nothing was saved.", "ok"); return redirect(url_for("parent_attempt", tid=tid))
            g.con.execute("RELEASE mark")
            complete, got, mx = _grading.finish(g.con, ev, tid, overall=dict(zip(("strengths", "improvements", "overall"), overall)))
            g.con.execute("UPDATE attempts SET evaluated_by = ? WHERE id = ?", (g.user["id"], tid))
            if complete and a["status"] == "submitted": _grading.tell_family(g.con, tid, got, mx, url_for("summary", tid=tid), url_for("parent_attempt", tid=tid))
            log("Marked by parent", f"{a['subject']}: {a['code']} attempt {a['attempt_no']}")
            flash("Marks saved." + (f" Total {got:g} / {mx:g}." if complete else " Some questions still need a mark."), "ok")
            return redirect(url_for("parent_attempt", tid=tid))
        qs = questions_for(a["assessment_id"], tid, with_answers=True)
        for d in qs: d["deductions_text"] = _grading.format_deductions(d.get("deductions"))
        sib = {s["id"]: s["pos"] for s in _grading.siblings(g.con, a)}            # "attempt n" counts work handed in only
        prev = [dict(r, pos=sib.get(r["id"])) for r in g.con.execute("SELECT t.id, t.attempt_no, t.score, t.max_score, t.status, t.submitted_at FROM attempts t WHERE t.assessment_id = ? AND t.student_id = ? ORDER BY t.attempt_no", (a["assessment_id"], a["student_id"])).fetchall()]
        return render_template("parent_attempt.html", a=a, qs=qs, secs=section_summary(qs), prev=prev, models=evaluator.MODELS, timing=timing(qs),
                               hist=_grading.history(g.con, tid), pos=_grading.position(g.con, a), read_only="viewer" in caps(g.user), src_labels=_grading.SOURCE_LABELS)

    @app.route("/parent/attempt/<int:tid>/evaluate", methods=["POST"])
    @login_required("parent")
    def parent_evaluate(tid):
        a = kid_attempt(tid)
        ck = claude_key_for(a["student_id"])
        if not ck: flash("Add your Claude API key first (Settings, the gear icon, then Claude key), or use Marking to download the work for Claude.", "error")
        elif a["status"] == "in_progress": flash("This attempt hasn't been handed in yet.", "error")
        else:
            g.con.execute("UPDATE attempts SET eval_status = 'pending' WHERE id = ?", (tid,)); g.con.commit()
            evaluator.evaluate_in_background(tid, app.config["DB_PATH"], key=ck); log("Asked Claude to mark", f"{a['code']} attempt {a['attempt_no']}")
            flash("Claude is marking this attempt. Refresh the page in a minute.", "ok")
        return redirect(url_for("parent_attempt", tid=tid))

    @app.route("/parent/attempt/<int:tid>/delete", methods=["POST"])
    @login_required("parent")
    def parent_delete_attempt(tid):
        a = kid_attempt(tid); g.con.execute("DELETE FROM attempts WHERE id = ?", (tid,)); log("Deleted attempt", f"{a['code']} attempt {a['attempt_no']}")
        flash("Attempt deleted.", "ok"); return redirect(url_for("parent_results"))

    def xlsx_response(data, name):
        return send_file(io.BytesIO(data), as_attachment=True, download_name=name, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.route("/parent/attempt/<int:tid>/download")
    @login_required("parent")
    def parent_download_one(tid):
        a = kid_attempt(tid); log("Downloaded answers", f"{a['code']} attempt {a['attempt_no']}")
        data = excel_io.export_attempts(g.con, [tid], g.settings); i_ = g.con.execute("SELECT test_id, attempt_id FROM attempts WHERE id = ?", (tid,)).fetchone()
        from . import ids as _ids
        return xlsx_response(data, _ids.filename(i_["test_id"], i_["attempt_id"], a["subject"], a["kind"]))

    @app.route("/parent/download", methods=["POST"])
    @login_required("parent")
    def parent_download_many():
        ids = [int(x) for x in request.form.getlist("ids")]
        if request.form.get("which") == "waiting":
            ids = [r["id"] for r in g.con.execute("SELECT id FROM attempts t WHERE status = 'submitted'" + in_kids("t.student_id") + " ORDER BY submitted_at")]
        mine = {r["id"] for r in g.con.execute("SELECT id FROM attempts t WHERE 1 = 1" + in_kids("t.student_id"))}
        ids = [i for i in ids if i in mine]
        if not ids: flash("Tick at least one attempt to download.", "error"); return redirect(url_for("parent_results"))
        log("Downloaded answers", f"{len(ids)} attempts")
        data = excel_io.export_attempts(g.con, ids, g.settings)
        if len(ids) == 1:
            from . import ids as _ids
            r_ = g.con.execute("SELECT t.test_id, t.attempt_id, s.name AS subject, x.kind FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id WHERE t.id = ?", (ids[0],)).fetchone()
            return xlsx_response(data, _ids.filename(r_["test_id"], r_["attempt_id"], r_["subject"], r_["kind"]))
        return xlsx_response(data, f"Answers_for_Claude_{len(ids)}-attempts_{timekeeper.today()}.xlsx")

    @app.route("/parent/upload-evaluation", methods=["GET", "POST"])
    @login_required("parent")
    def parent_upload_eval():
        report = None
        if request.method == "POST":
            f = request.files.get("file")
            if not f or not f.filename.lower().endswith(".xlsx"): flash("Choose the .xlsx file that Claude completed.", "error")
            else:
                waiting = {r["id"] for r in g.con.execute("SELECT id FROM attempts t WHERE status != 'evaluated'" + in_kids("t.student_id"))}
                _data = f.read()
                report, gp = guarded("Marks upload", lambda: excel_io.import_evaluation(g.con, _data, allowed_students=kid_ids(), by_user=g.user["id"], file_name=f.filename), results_may_change=True)
                if gp: report = {"ok": False, "errors": gp, "warnings": [], "updated": []}
                for r in g.con.execute("SELECT t.id, t.score, t.max_score, u.name, u.email, x.code FROM attempts t JOIN users u ON u.id = t.student_id JOIN assessments x ON x.id = t.assessment_id WHERE t.status = 'evaluated'" + in_kids("t.student_id")).fetchall():
                    if r["id"] in waiting and (r["email"] or "").strip() and g.settings.get("smtp_host"):
                        mailer.send_in_background(g.settings, r["email"], f"Your marks are ready: {r['code']}", f"Hello {r['name']},\n\nYour work '{r['code']}' has been marked: {r['score']:g} out of {r['max_score']:g}.\n"
                                                  "Open the portal to see the feedback and what a full-mark answer looks like.")
                log("Uploaded evaluation", f"{f.filename}: {len(report.get('updated', []))} attempts")
                for aid_, got_, mx_ in ([] if gp else report.get("completed", [])):          # the child and their own parents only, never other families (V38-B6)
                    _grading.tell_family(g.con, aid_, got_, mx_, url_for("summary", tid=aid_), url_for("parent_attempt", tid=aid_))
                if report.get("completed") and not gp: g.con.commit()
                if report.get("errors") and not gp:              # shown on the page itself, so recorded here
                    app.config["RECORD"]("input", "Marks upload: some rows couldn't be used", shown="; ".join(report["errors"][:20])[:2000], status=200,
                                         technical=f"File {f.filename}: {len(report['errors'])} row problem(s), {len(report.get('updated', []))} attempt(s) updated.\n" + "\n".join(report["errors"][:200]))
        return render_template("parent_upload_eval.html", report=report)

    @app.route("/parent/content")
    @login_required("content")
    def parent_content():
        rows = g.con.execute("SELECT x.*, s.name AS subject, s.year AS year, tp.name AS topic, (SELECT COUNT(*) FROM questions q WHERE q.assessment_id = x.id) AS nq, "
                             "(SELECT COUNT(*) FROM attempts t WHERE t.assessment_id = x.id) AS tries FROM assessments x JOIN subjects s ON s.id = x.subject_id "
                             "LEFT JOIN topics tp ON tp.id = x.topic_id WHERE x.generated = 0 ORDER BY s.year, s.name, x.active DESC, tp.pos, x.pos").fetchall()
        years = sorted({r[0] for r in g.con.execute("SELECT DISTINCT year FROM subjects")} | {g.settings.get("default_year", "Year 7")}, key=year_no)
        want = request.args.get("year", "")
        subj = {}
        for r in rows:
            if want and r["year"] != want: continue
            subj.setdefault(f"{r['year']}: {r['subject']}", []).append(r)
        return render_template("parent_content.html", subj=subj, years=years, want=want, all_years=[f"Year {n}" for n in range(1, 14)],
                               has_seed=os.path.isdir(SEED_DIR), prompt=excel_io.CLAUDE_CREATE_PROMPT.format(year="{year number}", subject="{subject}", topics="{topic 1, topic 2}", per_topic="2 activities, 2 homework sheets and 1 quiz, plus 2 practice tests for the whole subject", curriculum="KS3 National"))

    @app.route("/parent/content/template")
    @login_required("content")
    def parent_template():
        return xlsx_response(excel_io.question_template(), "Question_upload_template.xlsx")

    def safety_backup(reason):
        try: backup.make_backup(app.config["PATHS"]["data"], reason)
        except Exception as e: flash(failed("Safety backup before a change failed", e, "The safety backup before this change couldn't be made, but the change went ahead", alert=True)[0], "error")

    @app.route("/parent/content/upload", methods=["POST"])
    @login_required("content")
    def parent_upload_questions():
        x = request.files.get("file")
        if not x or not x.filename.lower().endswith(".xlsx"): flash("Choose an .xlsx file.", "error"); return redirect(url_for("parent_content"))
        token = secrets.token_hex(8); folder = os.path.join(app.config["PATHS"]["uploads"], "q-" + token); os.makedirs(os.path.join(folder, "images"))
        data = x.read()
        with open(os.path.join(folder, "questions.xlsx"), "wb") as f: f.write(data)
        from . import pictures as _pics
        refused = []
        for im in request.files.getlist("images"):
            if im and im.filename:
                nm = os.path.basename(im.filename.replace("\\", "/")); blob = im.read(); why = _pics.check(nm, blob)
                if why or not re.fullmatch(r"[\w .()+-]{1,120}", nm): refused.append({"name": nm[:120], "why": why or "the file name has characters that can't be used."}); continue
                with open(os.path.join(folder, "images", nm), "wb") as f: f.write(blob)
        with open(os.path.join(folder, "refused.json"), "w", encoding="utf-8") as f: json.dump(refused, f)
        with open(os.path.join(folder, "name.txt"), "w", encoding="utf-8") as f: f.write(x.filename)
        yr = request.form.get("year", "").strip() or g.settings.get("default_year", "Year 7")
        with open(os.path.join(folder, "year.txt"), "w", encoding="utf-8") as f: f.write(yr if re.fullmatch(r"[\w ]{1,20}", yr) else "Year 7")
        return redirect(url_for("parent_upload_preview", token=token))

    def upload_folder(token):
        if not re.match(r"^[0-9a-f]{16}$", token): abort(404)
        folder = os.path.join(app.config["PATHS"]["uploads"], "q-" + token)
        if not os.path.isdir(folder): flash("That upload has expired. Upload the file again.", "error"); return None
        return folder

    @app.route("/parent/content/upload/<token>")
    @login_required("content")
    def parent_upload_preview(token):
        folder = upload_folder(token)
        if not folder: return redirect(url_for("parent_content"))
        yr = open(os.path.join(folder, "year.txt"), encoding="utf-8").read() if os.path.exists(os.path.join(folder, "year.txt")) else "Year 7"
        parsed = excel_io.parse_questions(open(os.path.join(folder, "questions.xlsx"), "rb").read(), yr)
        have = set(os.listdir(os.path.join(folder, "images")))
        rows = excel_io.summarise(g.con, parsed)
        for r in rows: r["missing"] = [p for p in r["pictures"] if os.path.basename(p) not in have]
        refused = json.load(open(os.path.join(folder, "refused.json"), encoding="utf-8")) if os.path.exists(os.path.join(folder, "refused.json")) else []
        named = set()
        for qs_ in parsed["groups"].values():
            for q_ in qs_:
                named |= {os.path.basename(n.strip()) for n in ((q_.get("images") or "") + ";" + (q_.get("answer_images") or "")).split(";") if n.strip()}
                named |= {os.path.basename(m_) for m_ in re.findall(r"img:([^\s|]+)", q_.get("table") or "")}
        dupes = [w_ for w_ in (parsed.get("warnings") or []) if "appears twice" in w_]          # the parser keeps the repeat, renamed with a *
        from . import scheduling as _sch
        busy = []
        for (sj_, yr_, cd_) in parsed["groups"]:
            o_ = g.con.execute("SELECT x.id FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE s.name = ? AND s.year = ? AND x.code = ? AND x.active = 1", (sj_, yr_, cd_)).fetchone()
            if o_ and _sch.in_use(g.con, o_["id"]): busy.append(f"{sj_} {cd_}")
        checks = {"refused": refused, "unused": sorted(have - named), "dupes": dupes, "busy": busy,
                  "missing": sorted({p for r in rows for p in r["missing"]}), "errors": parsed.get("errors") or []}
        if parsed.get("errors"):                                # shown on the page itself, so recorded here
            app.config["RECORD"]("input", "Question upload: problems found in the file", shown="; ".join(parsed["errors"][:20])[:2000], status=200,
                                 technical=f"{len(parsed['errors'])} problem(s):\n" + "\n".join(parsed["errors"][:200]))
        up_imgs = {fn: open(os.path.join(folder, "images", fn), "rb").read() for fn in os.listdir(os.path.join(folder, "images"))}
        diffs = excel_io.diff_existing(g.con, parsed, up_imgs)
        for r in rows: r["diff"] = diffs.get((r["subject"], r["year"], r["code"]))
        return render_template("parent_upload_preview.html", token=token, rows=rows, parsed=parsed, checks=checks, fname=open(os.path.join(folder, "name.txt"), encoding="utf-8").read())

    @app.route("/parent/content/upload/<token>/import", methods=["POST"])
    @login_required("content")
    def parent_upload_import(token):
        folder = upload_folder(token)
        if not folder: return redirect(url_for("parent_content"))
        yr = open(os.path.join(folder, "year.txt"), encoding="utf-8").read() if os.path.exists(os.path.join(folder, "year.txt")) else "Year 7"
        parsed = excel_io.parse_questions(open(os.path.join(folder, "questions.xlsx"), "rb").read(), yr)
        imgs = {fn: open(os.path.join(folder, "images", fn), "rb").read() for fn in os.listdir(os.path.join(folder, "images"))}
        safety_backup("before-upload")
        decisions = "ALL" if request.form.get("confirm_all") == "1" else set(request.form.getlist("confirm"))     # existing questions change only where the parent ticked
        report, _gp = guarded("Question upload", lambda: excel_io.import_parsed(g.con, parsed, imgs, app.config["MEDIA_DIR"], request.form.get("existing", "add"), decisions))
        if _gp: report = {"ok": False, "errors": _gp, "warnings": [], "created": [], "skipped": []}
        log("Uploaded questions", f"{len(report['created'])} assessments")
        for c in report["created"]: flash("Added " + c, "ok")
        for c in report["skipped"]: flash("Skipped (already in the portal) " + c, "ok")
        for e in report["errors"][:15]: flash(e, "error")
        shutil.rmtree(folder, ignore_errors=True)
        return redirect(url_for("parent_content"))

    @app.route("/parent/content/blank-evaluation")
    @login_required("content")
    def parent_blank_evaluation():
        return xlsx_response(excel_io.blank_evaluation_template(), "Blank_evaluation_template.xlsx")

    @app.route("/parent/content/blank-template")
    @login_required("content")
    def parent_blank_template():
        return xlsx_response(excel_io.blank_template(), "Blank_template_for_Claude.xlsx")

    def other_families_work(where, args):
        """SD-007: the question bank is shared by every family, so a delete that would also remove attempts or answers of children outside this
        account's family is refused (god mode excepted). `where` filters attempts t (and responses r, joined when it names them)."""
        if g.user["role"] == "god": return 0
        mine = sorted(kid_ids()) or [-1]
        join = " JOIN responses r ON r.attempt_id = t.id" if "r." in where else ""
        return g.con.execute(f"SELECT COUNT(*) FROM attempts t{join} WHERE ({where}) AND t.student_id NOT IN ({','.join('?' * len(mine))})", (*args, *mine)).fetchone()[0]
    OTHER_FAMILY = ("Children in another family have work on {what}, so it can't be deleted: their answers and marks would go too. "
                    "{instead} keeps everyone's work.")

    @app.route("/parent/content/<int:aid>/delete", methods=["POST"])
    @login_required("content")
    def parent_delete_assessment(aid):
        x = g.con.execute("SELECT x.*, s.name AS subject, (SELECT COUNT(*) FROM attempts t WHERE t.assessment_id = x.id) AS tries FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ?", (aid,)).fetchone() or abort(404)
        if other_families_work("t.assessment_id = ?", (aid,)):
            flash(OTHER_FAMILY.format(what=f"{x['subject']}: {x['code']}", instead="Hiding it (Hide on the Questions page)"), "error"); return redirect(url_for("parent_content"))
        busy = g.con.execute("SELECT u.name FROM attempts t JOIN users u ON u.id = t.student_id WHERE t.assessment_id = ? AND t.status = 'in_progress'", (aid,)).fetchall()
        if busy:
            flash(f"{', '.join(sorted({b['name'] for b in busy}))} is doing this test right now, so it can't be deleted. Wait until it's handed in, or close it on the attempt page first.", "error")
            return redirect(url_for("parent_content"))
        safety_backup("before-delete")
        inv = (journal.snapshot(g.con, "assessments", "id = ?", (aid,)) + journal.snapshot(g.con, "questions", "assessment_id = ?", (aid,)) + journal.snapshot(g.con, "attempts", "assessment_id = ?", (aid,))
               + journal.snapshot(g.con, "responses", "attempt_id IN (SELECT id FROM attempts WHERE assessment_id = ?)", (aid,)) + journal.snapshot(g.con, "assignments", "assessment_id = ?", (aid,)))
        g.con.execute("DELETE FROM assessments WHERE id = ?", (aid,)); J(f"Deleted {x['subject']}: {x['code']}", inv)
        log("Deleted assessment", f"{x['subject']}: {x['code']} with {x['tries']} attempts")
        flash(f"Deleted {x['subject']}: {x['code']} and its {x['tries']} attempt(s). A backup was saved first (Settings > Backups).", "ok")
        return redirect(url_for("parent_content"))

    @app.route("/parent/content/<int:aid>/questions/delete", methods=["POST"])
    @login_required("content")
    def parent_delete_questions(aid):
        x = g.con.execute("SELECT x.*, s.name AS subject FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ?", (aid,)).fetchone() or abort(404)
        ids = [int(i) for i in request.form.getlist("qid") if whole_number(i)]
        n = g.con.execute(f"SELECT COUNT(*) FROM questions WHERE assessment_id = ? AND id IN ({','.join('?' * len(ids)) or 'NULL'})", (aid, *ids)).fetchone()[0]
        if not n: flash("Tick the questions you want to delete.", "error"); return redirect(url_for("parent_preview", aid=aid))
        if other_families_work(f"r.question_id IN ({','.join('?' * len(ids))})", tuple(ids)):
            flash(OTHER_FAMILY.format(what="these questions", instead="Leaving them in (or hiding the whole test)"), "error"); return redirect(url_for("parent_preview", aid=aid))
        if n == g.con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (aid,)).fetchone()[0]:
            flash("That would delete every question. To remove the whole assessment, use Delete on the Questions page.", "error"); return redirect(url_for("parent_preview", aid=aid))
        safety_backup("before-delete")
        if g.con.execute("SELECT 1 FROM attempts WHERE assessment_id = ? AND status = 'in_progress'", (aid,)).fetchone():
            flash("A child is doing this test right now, so its questions can't be deleted. Wait until it's handed in.", "error"); return redirect(url_for("parent_preview", aid=aid))
        qmark = ','.join('?' * len(ids))
        inv = (journal.snapshot(g.con, "questions", f"assessment_id = ? AND id IN ({qmark})", (aid, *ids)) + journal.snapshot(g.con, "responses", f"question_id IN ({qmark})", tuple(ids))
               + journal.snapshot(g.con, "attempts", "assessment_id = ?", (aid,), existing=True) + journal.snapshot(g.con, "assessments", "id = ?", (aid,), existing=True))
        g.con.execute(f"DELETE FROM questions WHERE assessment_id = ? AND id IN ({qmark})", (aid, *ids)); J(f"Deleted {n} question(s) from {x['code']}", inv)
        total = db.recompute_assessment(g.con, aid)
        log("Deleted questions", f"{x['subject']}: {x['code']}, {n} question(s)")
        flash(f"Deleted {n} question(s). {x['code']} is now worth {total:g} marks, and past results were recalculated.", "ok")
        return redirect(url_for("parent_preview", aid=aid))

    @app.route("/parent/subject/<int:sid>/delete", methods=["POST"])
    @login_required("content")
    def parent_delete_subject(sid):
        subj = g.con.execute("SELECT * FROM subjects WHERE id = ?", (sid,)).fetchone() or abort(404)
        if request.form.get("confirm_name", "").strip().lower() != subj["name"].lower():
            flash(f"To delete {subj['name']}, type its name in the box exactly.", "error"); return redirect(url_for("parent_content"))
        if other_families_work("t.assessment_id IN (SELECT id FROM assessments WHERE subject_id = ?)", (sid,)):
            flash(OTHER_FAMILY.format(what=f"{subj['name']} ({subj['year']})", instead="Switching it off on Years"), "error"); return redirect(url_for("parent_content"))
        safety_backup("before-delete")
        if g.con.execute("SELECT 1 FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE x.subject_id = ? AND t.status = 'in_progress'", (sid,)).fetchone():
            flash("A child is doing a test in this subject right now, so it can't be deleted. Wait until it's handed in.", "error"); return redirect(url_for("parent_content"))
        inv = (journal.snapshot(g.con, "subjects", "id = ?", (sid,)) + journal.snapshot(g.con, "topics", "subject_id = ?", (sid,)) + journal.snapshot(g.con, "assessments", "subject_id = ?", (sid,))
               + journal.snapshot(g.con, "questions", "assessment_id IN (SELECT id FROM assessments WHERE subject_id = ?)", (sid,)) + journal.snapshot(g.con, "attempts", "assessment_id IN (SELECT id FROM assessments WHERE subject_id = ?)", (sid,))
               + journal.snapshot(g.con, "responses", "attempt_id IN (SELECT t.id FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE x.subject_id = ?)", (sid,))
               + journal.snapshot(g.con, "assignments", "assessment_id IN (SELECT id FROM assessments WHERE subject_id = ?)", (sid,)))
        g.con.execute("DELETE FROM subjects WHERE id = ?", (sid,)); J(f"Deleted the subject {subj['year']} {subj['name']}", inv); log("Deleted subject", subj["name"])
        flash(f"Deleted the subject {subj['name']} with all its questions and results. A backup was saved first.", "ok")
        return redirect(url_for("parent_content"))

    @app.route("/parent/content/<int:aid>/time", methods=["POST"])
    @login_required("content")
    def parent_set_time(aid):
        v = request.form.get("minutes", "").strip()
        J("Changed a time limit", journal.values(g.con, "assessments", "time_limit", "id = ?", (aid,)))
        g.con.execute("UPDATE assessments SET time_limit = ? WHERE id = ?", (int(v) if whole_number(v) and int(v) > 0 else None, aid))
        flash("Time limit saved." if whole_number(v) and int(v) > 0 else "Time limit removed.", "ok"); return redirect(request.referrer or url_for("parent_content"))

    @app.route("/parent/content/load-banks", methods=["POST"])
    @login_required("content")
    def parent_load_banks():
        for line in load_banks(g.con): flash("Loaded " + line, "ok")
        log("Loaded question banks"); return redirect(url_for("parent_content"))

    @app.route("/parent/content/<int:aid>/toggle", methods=["POST"])
    @login_required("content")
    def parent_toggle(aid):
        J("Showed or hid a test", journal.values(g.con, "assessments", "active", "id = ?", (aid,))); g.con.execute("UPDATE assessments SET active = 1 - active WHERE id = ?", (aid,)); return redirect(url_for("parent_content"))

    @app.route("/parent/content/<int:aid>/download")
    @login_required("content")
    def parent_export_assessment(aid):
        x = g.con.execute("SELECT code FROM assessments WHERE id = ?", (aid,)).fetchone() or abort(404)
        return xlsx_response(excel_io.export_questions(g.con, [aid]), f"{x['code']}.xlsx".replace(" ", "_"))

    @app.route("/parent/content/download-all")
    @login_required("content")
    def parent_export_all():
        yr, sid = request.args.get("year", ""), request.args.get("subject", type=int)
        sql, args = "SELECT x.id FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.generated = 0 AND x.active = 1", []
        if yr: sql += " AND s.year = ?"; args.append(yr)
        if sid: sql += " AND s.id = ?"; args.append(sid)
        ids = [r["id"] for r in g.con.execute(sql + " ORDER BY s.year, s.name, x.pos", args)]
        scope = " ".join(filter(None, [yr, (g.con.execute("SELECT name FROM subjects WHERE id = ?", (sid,)).fetchone() or {"name": ""})["name"] if sid else ""])) or "every year and subject"
        log("Downloaded questions", scope)
        return xlsx_response(excel_io.add_claude_sheet(g.con, excel_io.export_questions(g.con, ids), ids, scope), f"Questions_{re.sub(r'[^A-Za-z0-9]+', '_', scope)}.xlsx")

    @app.route("/parent/content/<int:aid>")
    @login_required("content")
    def parent_preview(aid):
        x = g.con.execute("SELECT x.*, s.name AS subject FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ?", (aid,)).fetchone() or abort(404)
        qs = questions_for(aid, with_answers=True)
        for d in qs:
            d["elsewhere"] = [dict(r) for r in g.con.execute("SELECT x.code, q.marks FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE q.uid = ? AND q.assessment_id != ? AND x.active = 1 LIMIT 8", (d["uid"], aid))]
        return render_template("parent_preview.html", x=x, qs=qs)

    @app.route("/parent/progress")
    @login_required("parent")
    def parent_progress():
        stu = student()
        if not stu: return render_template("message.html", title="No children linked yet", text="Ask the admin to link your children to your account (Admin > Users).")
        st = student_stats(stu["id"])
        subj = request.args.get("subject", type=int)
        topics = g.con.execute("SELECT s.name AS subject, COALESCE(tp.name, 'General') AS topic, COUNT(DISTINCT x.id) AS assessments, COUNT(t.id) AS attempts, "
                               "AVG(CASE WHEN t.status = 'evaluated' AND t.max_score > 0 THEN 100.0 * t.score / t.max_score END) AS avg, "
                               "MAX(CASE WHEN t.status = 'evaluated' AND t.max_score > 0 THEN 100.0 * t.score / t.max_score END) AS best, SUM(COALESCE(t.time_spent, 0)) AS secs "
                               "FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id LEFT JOIN topics tp ON tp.id = x.topic_id "
                               "WHERE t.student_id = ? AND t.status != 'in_progress'" + (" AND s.id = ?" if subj else "") + " GROUP BY s.name, tp.name ORDER BY s.name, tp.pos", (stu["id"], subj) if subj else (stu["id"],)).fetchall()
        missed = g.con.execute("SELECT s.name AS subject, x.code, q.qno, q.section, q.text, q.marks, r.marks AS got, COALESCE(q.source_qid, q.id) AS src FROM responses r JOIN questions q ON q.id = r.question_id "
                               "JOIN attempts t ON t.id = r.attempt_id JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                               "WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks < q.marks" + (" AND s.id = ?" if subj else "") + " ORDER BY (q.marks - r.marks) DESC, t.submitted_at DESC LIMIT 25",
                               (stu["id"], subj) if subj else (stu["id"],)).fetchall()
        from . import progress_view as _pv, learning as _learning
        latest = _learning.latest_results(g.con, stu["id"])                 # V38 R7 (D38-62): which lost questions are now right, and what feeds targeted practice
        targeted = [dict(t, n=len(_learning.weak_questions(g.con, stu["id"], t["subject_id"], latest))) for t in _learning.targeted_topics(g.con, student_years(stu), subj)]
        an = _pv.analytics(g.con, stu["id"], subj, request.args.get("topic", type=int), request.args.get("from", ""), request.args.get("to", ""))
        ptopics = g.con.execute("SELECT tp.id, tp.name, s.name AS subject FROM topics tp JOIN subjects s ON s.id = tp.subject_id WHERE s.year IN (SELECT DISTINCT s2.year FROM attempts t "
                                "JOIN assessments x ON x.id = t.assessment_id JOIN subjects s2 ON s2.id = x.subject_id WHERE t.student_id = ?)" + (" AND s.id = ?" if subj else "") + " ORDER BY s.name, tp.pos",
                                (stu["id"], subj) if subj else (stu["id"],)).fetchall()
        return render_template("parent_progress.html", latest=latest, targeted=targeted, an=an, pv=_pv, ptopics=ptopics, stu=stu, st=st, secs=section_stats(stu["id"], subj), topics=topics, missed=missed, pts=chart_points(st["evaluated"]), cal=tracking.calendar(g.con, stu["id"]),
                               subjects=g.con.execute("SELECT * FROM subjects ORDER BY name").fetchall(), subj=subj)

    @app.route("/parent/settings", methods=["GET", "POST"])
    @login_required("admin")
    def parent_settings():
        stu = student()
        if request.method == "POST":
            f = request.form; part = f.get("part")
            if part == "gmail":
                for k, v in (("smtp_host", "smtp.gmail.com"), ("smtp_port", "587"), ("smtp_security", "starttls"), ("smtp_verify", "1")): setv(k, v)
                flash("Gmail settings filled in. Now enter your Gmail address and a Google App Password (not your normal password).", "ok"); return redirect(url_for("parent_settings"))
            if part == "email" and "email_prefix" in f: setv("email_prefix", f.get("email_prefix", "").strip()[:40])
            if part == "email":
                before = {k: str(g.settings.get(k, "") or "") for k, _ in _v36.GENERIC_FIELDS}; old_secret = g.settings.get("smtp_password", "")
                host_ = f.get("smtp_host", "").strip(); sec_ = f.get("smtp_security") if f.get("smtp_security") in ("ssl", "starttls", "none") else "starttls"; port_ = f.get("smtp_port", "").strip()
                if not _v36.security_ok(sec_, host_):
                    flash("Nothing was saved: choose SSL/TLS or STARTTLS. Email without encryption is allowed only to a mail relay on this laptop (127.0.0.1).", "error"); return redirect(url_for("parent_settings"))
                if port_ and not (whole_number(port_) and 0 < int(port_) < 65536):
                    flash("Nothing was saved: the port must be a number from 1 to 65535 (usually 465 for SSL/TLS or 587 for STARTTLS).", "error"); return redirect(url_for("parent_settings"))
                if f.get("smtp_from", "").strip() and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+|[^@\s]+@localhost", f.get("smtp_from", "").strip()):
                    flash("Nothing was saved: the sender address must be a full email address.", "error"); return redirect(url_for("parent_settings"))
                for k in ("parent_email", "smtp_host", "smtp_port", "smtp_user", "smtp_from", "portal_url"): setv(k, f.get(k, "").strip())
                setv("smtp_from_name", re.sub(r"[\r\n<>\"]", "", f.get("smtp_from_name", "")).strip()[:80])
                setv("smtp_security", sec_)
                if f.get("smtp_password"):
                    pw = f["smtp_password"].strip()
                    if re.search(r"(^|\.)(gmail|googlemail)\.com$", f.get("smtp_host", "").strip().lower()):
                        pw = re.sub(r"\s", "", pw)
                        if not re.fullmatch(r"[a-z]{16}", pw):
                            pw = None; flash("Gmail needs a Google App Password: 16 letters, made at myaccount.google.com/apppasswords (2-Step Verification must be on). Your normal Gmail password won't work and wasn't saved.", "error")
                        elif "@" not in f.get("smtp_user", ""): flash("For Gmail, the username is your full Gmail address.", "error")
                    if pw: setv("smtp_password", pw)
                setv("smtp_verify", "1" if f.get("smtp_verify") else "0"); setv("email_attach", "1" if f.get("email_attach") else "0")
                after = db.get_settings(g.con, app.config["DB_PATH"])
                changed = [label for k, label in _v36.GENERIC_FIELDS if str(after.get(k, "") or "") != before[k]] + (["app secret"] if after.get("smtp_password", "") != old_secret else [])
                audit_event("settings", "Changed the portal-wide (generic) email settings", ("fields: " + ", ".join(changed)) if changed else "no changes")
                flash("Email settings saved." + ("" if mailer.configured(after) else " The portal can't send email yet: it still needs " +
                      ", ".join(n for n, ok in (("the mail server", after.get("smtp_host")), ("the port", after.get("smtp_port")), ("a sender address", after.get("smtp_from") or after.get("smtp_user")), ("the app password", after.get("smtp_password"))) if not ok) + "."), "ok")
            elif part == "claude":
                setv("claude_key_source", "env" if f.get("claude_key_source") == "env" else "stored")
                if f.get("claude_key"): setv("claude_key", f["claude_key"].strip())
                if f.get("clear_key"): setv("claude_key", "")
                setv("claude_model", f.get("claude_model", "claude-sonnet-5-5"))
                cap = f.get("claude_daily_cap", "20").strip(); setv("claude_daily_cap", cap if whole_number(cap) else "20")
                setv("claude_auto", "1" if f.get("claude_auto") else "0"); setv("show_results", "1" if f.get("show_results") else "0")
                setv("help_claude", "1" if f.get("help_claude") else "0")
                if whole_number(f.get("help_claude_daily", "")): setv("help_claude_daily", f["help_claude_daily"])
                flash("Claude settings saved.", "ok")
            elif part == "student" and stu:
                name = f.get("name", "").strip() or stu["name"]; g.con.execute("UPDATE users SET name = ? WHERE id = ?", (name, stu["id"]))
                if f.get("new_password"):
                    if len(f["new_password"]) < min_password("student"): flash(f"The student's new password needs at least {min_password('student')} characters.", "error")
                    else:
                        g.con.execute("UPDATE users SET pw_hash = ?, session_version = COALESCE(session_version, 1) + 1, must_change_pw = 1, pw_changed_at = ? WHERE id = ?", (generate_password_hash(f["new_password"]), db.now(), stu["id"]))
                        g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (stu["id"],)); flash("Student password changed; they were signed out and will choose their own at the next sign-in.", "ok")
                flash("Student details saved.", "ok")
            elif part == "portal":
                setv("portal_name", f.get("portal_name", "").strip() or "Student Desk"); flash("Portal name saved.", "ok")
            log("Changed settings", part or "")
            return redirect(url_for("parent_settings"))
        used = evaluator.used_today(g.con)
        return render_template("parent_settings.html", stu=stu, models=evaluator.MODELS, security=mailer.SECURITY, used=used, env_key=bool(os.environ.get("ANTHROPIC_API_KEY")))

    # ---------------------------------------------------------------- network and internet access
    def restart_soon():
        if config.env("SUPERVISED") != "1": return False
        import threading
        threading.Timer(1.5, lambda: os._exit(3)).start()
        return True

    def port_clash(changing):
        """HTTPS work (D2, D4): the problem when a port an admin is saving is already used by another of the portal's listeners, or None.
        changing: {listener: port} with listener one of home, home_https, internet_https, internet_http, tunnel."""
        st = g.settings
        cur = {"home": st.get("port") or "5000", "home_https": st.get("home_https_port") if st.get("https") == "1" or "home_https" in changing else "",
               "tunnel": (st.get("tunnel_port") or "5081") if _tls.tunnel_on(st) or "tunnel" in changing else "",
               "internet_https": (st.get("internet_https_port") or "443") if _tls.direct_on(st) or "internet_https" in changing else "",
               "internet_http": (st.get("internet_http_port") or "80") if (_tls.direct_on(st) and _tls.http_policy(st) != "off") or "internet_http" in changing else ""}
        cur.update(changing)
        names = {"home": "the home HTTP port", "home_https": "the home HTTPS port", "tunnel": "the tunnel port", "internet_https": "the internet HTTPS port", "internet_http": "the internet HTTP port"}
        for k, v in changing.items():
            for other, ov in cur.items():
                if other != k and ov and str(ov).strip() == str(v).strip():
                    return f"Port {v} is already used by {names[other]}."
        return None

    @app.route("/parent/network", methods=["GET", "POST"])
    @login_required("admin")
    def parent_network():
        P = app.config["PATHS"]
        if request.method == "POST":
            f = request.form; part = f.get("part")
            if part == "local":
                host = f.get("bind_host", "0.0.0.0").strip(); port = f.get("port", "5000").strip()
                if host not in ["0.0.0.0", "127.0.0.1"] + netsetup.local_ips(): flash("Choose one of the listed addresses.", "error")
                elif not whole_number(port) or not (1024 <= int(port) <= 65535): flash("The port must be a number from 1024 to 65535.", "error")
                elif clash := port_clash({"home": port}): flash(clash, "error")
                else: setv("bind_host", host); setv("port", port); flash("Address and port saved. Press Restart to use them.", "ok")
            elif part == "https":
                if f.get("make_selfsigned"):
                    try:
                        cf, kf = netsetup.make_self_signed(P["certs"], g.settings.get("portal_fqdn") or g.settings.get("public_host") or "studentdesk.local", [g.settings.get("public_host")]); setv("cert_file", cf); setv("key_file", kf)
                        flash("Made a self-signed certificate. Browsers will show a warning the first time; choose to continue.", "ok")
                    except Exception as e: flash(failed("Making a self-signed certificate failed", e, "The self-signed certificate couldn't be made, so nothing was changed")[0], "error")
                cert, key = request.files.get("cert"), request.files.get("key")
                if cert and cert.filename and key and key.filename:
                    cf, kf = os.path.join(P["certs"], "uploaded-cert.pem"), os.path.join(P["certs"], "uploaded-key.pem")
                    cert.save(cf); key.save(kf)
                    ok, info = netsetup.cert_info(cf, kf)
                    if ok: setv("cert_file", cf); setv("key_file", kf); flash("Certificate saved: " + info, "ok")
                    else: flash(info, "error")
                want = "1" if f.get("https") else "0"
                if want == "1" and not netsetup.cert_info(db.get_settings(g.con, app.config["DB_PATH"]).get("cert_file"), db.get_settings(g.con, app.config["DB_PATH"]).get("key_file"))[0]:
                    try:                                                     # HTTPS work (D3): no certificate yet, so the portal's own CA makes one
                        from . import certops as _co
                        info_, notes_ = _co.make_home_cert(g.con, app.config["DB_PATH"], db.get_settings(g.con, app.config["DB_PATH"]), user=g.user["username"])
                        flash(f"Made a home certificate from the portal's own certificate authority (covers {', '.join(info_['names'])}). Install the CA certificate on your devices: Admin > HTTPS certificates.", "ok")
                    except Exception as e:
                        flash(failed("Making the home certificate failed", e, "Add a certificate before turning HTTPS on")[0], "error"); want = "0"
                if "home_https_port" in f or "home_redirect" in f or "home_ports" in f:          # HTTPS work (D2): the home HTTPS port and the redirect switch
                    hp = (f.get("home_https_port") or "").strip()
                    if hp and (not whole_number(hp) or not (1024 <= int(hp) <= 65535)): flash("The HTTPS port must be a number from 1024 to 65535, so it wasn't changed.", "error")
                    elif hp == str(g.settings.get("port") or "5000"): setv("home_https_port", "")          # the HTTP port: HTTPS replaces HTTP there
                    elif hp and (clash := port_clash({"home_https": hp})): flash(clash + " The HTTPS port wasn't changed.", "error")
                    else: setv("home_https_port", hp if hp != g.settings.get("port") else "")
                    setv("home_redirect", "1" if f.get("home_redirect") and want == "1" else "0")
                if want != g.settings.get("https"): audit_event("security", "Home HTTPS " + ("switched on" if want == "1" else "switched off"))
                setv("https", want); flash("HTTPS settings saved. Press Restart to use them.", "ok")
            elif part == "internet":
                old_mode = g.settings.get("internet_mode", "off")
                mode = f.get("internet_mode", "off")
                mode = mode if mode in ("off", "tunnel", "direct", "both") or (mode == "forward" and old_mode == "forward") else "off"     # 'forward': older setups only
                setv("internet_mode", mode)
                if mode != old_mode: audit_event("security", "Internet access changed", f"{_tls.MODE_NAMES.get(old_mode, old_mode)} -> {_tls.MODE_NAMES.get(mode, mode)}")
                for k in ("public_host", "public_port", "duckdns_domain"): setv(k, f.get(k, "").strip())
                if f.get("duckdns_token"): setv("duckdns_token", f["duckdns_token"].strip())
                tp = (f.get("tunnel_port") or "").strip()                              # 38.0: the tunnel listener (the "trust proxy" switch is retired)
                if tp:
                    if whole_number(tp) and 1024 <= int(tp) <= 65535 and tp != str(g.settings.get("port", "5000")) and not port_clash({"tunnel": tp}): setv("tunnel_port", tp)
                    else: flash("The tunnel port must be a number from 1024 to 65535, different from the home-network port, so it wasn't changed.", "error")
                for key_, label_ in (("internet_https_port", "internet HTTPS port"), ("internet_http_port", "internet HTTP port")):     # HTTPS work (D4)
                    v_ = (f.get(key_) or "").strip()
                    if not v_ or v_ == g.settings.get(key_): continue
                    if not whole_number(v_) or not (1 <= int(v_) <= 65535): flash(f"The {label_} must be a number from 1 to 65535, so it wasn't changed.", "error")
                    elif clash := port_clash({key_.replace("_port", ""): v_}): flash(clash + f" The {label_} wasn't changed.", "error")
                    else: setv(key_, v_)
                pol = f.get("internet_http")                                           # HTTPS work (D5): plain HTTP from the internet
                if pol in _tls.HTTP_POLICIES and pol != _tls.http_policy(g.settings):
                    if pol == "allow" and not f.get("confirm_allow"):
                        flash("Plain HTTP wasn't allowed: tick the box to confirm you accept that passwords and codes sent over HTTP can be read on the way.", "error")
                    else:
                        setv("internet_http", pol)
                        names_ = {"redirect": "send to HTTPS", "off": "refused (HTTPS only)", "allow": "allowed"}
                        audit_event("security", "Plain HTTP from the internet: " + names_[pol], f"was {names_[_tls.http_policy(g.settings)]}")
                        if pol == "allow":
                            setv("internet_http_allowed_at", db.now())
                            alert("security_change", "plain HTTP from the internet allowed", f"{g.user['username']} allowed plain HTTP from the internet. Passwords, sign-in codes and pages sent that way can be read on the way. Change it on Admin > Network.")
                            db.notify(g.con, f"Security: {g.user['username']} allowed plain HTTP from the internet. Passwords and codes sent that way can be read on the way.", "/parent/network", audience="admin")
                if "tunnel_https_form" in f:
                    want_t = "1" if f.get("tunnel_https") else "0"
                    if want_t == "1" and not _certs.pair_ok(g.settings.get("internet_cert_file"), g.settings.get("internet_key_file")):
                        flash("HTTPS to cloudflared needs an internet certificate first (Admin > HTTPS certificates), so it wasn't switched on.", "error")
                    else:
                        if want_t != g.settings.get("tunnel_https", "0"): audit_event("security", "HTTPS to cloudflared " + ("switched on" if want_t == "1" else "switched off"))
                        setv("tunnel_https", want_t)
                s_ = db.get_settings(g.con, app.config["DB_PATH"])
                if _tls.direct_on(s_) and not _certs.pair_ok(s_.get("internet_cert_file"), s_.get("internet_key_file")):
                    flash("Direct internet access needs an internet certificate: until there is one, nothing is served on the internet HTTPS port. Get one on Admin > HTTPS certificates.", "error")
                host_ = f.get("public_host", "").strip()
                if host_:
                    if mode in ("tunnel", "both"): url_ = f"https://{host_}"
                    elif mode == "direct": p_ = _tls.port_of(s_.get("internet_https_port"), 443); url_ = f"https://{host_}" + ("" if p_ == 443 else f":{p_}")
                    else: url_ = ("https://" if g.settings.get("https") == "1" else "http://") + host_ + (f":{f['public_port']}" if f.get("public_port") and mode == "forward" else "")
                    setv("portal_url", url_)
                flash("Internet settings saved. Press Restart to use them.", "ok")
            elif part == "home":                                                      # 38.0: the home network range (D38-9)
                nets, errs = _origin.check_new_home(f.get("home_cidrs", ""), [g.ip])   # the laptop itself always gets in on 127.0.0.1
                if errs: flash("The home network range wasn't changed: " + "; ".join(errs) + ".", "error")
                else:
                    val = ", ".join(str(n) for n in nets)
                    outside = [ip for ip in netsetup.local_ips() if _origin.in_home(ip, g.settings) and not _origin._ip(ip).is_loopback and not any(_origin._ip(ip) in n for n in nets if _origin._ip(ip).version == n.version)]
                    if outside: flash("Note: this laptop's own address" + ("es " if len(outside) > 1 else " ") + ", ".join(outside) + (" are" if len(outside) > 1 else " is")
                                      + " outside the new range, so opening the portal there counts as the internet. On the laptop, http://127.0.0.1 always works.", "ok")
                    if val != g.settings.get("home_cidrs"):
                        old = g.settings.get("home_cidrs"); setv("home_cidrs", val); audit_event("security", "Home network range changed", f"{old} -> {val}")
                        alert("security_change", "home network range changed", f"The home network range is now {val} (it was {old}).")
                    flash(f"Saved. Home is now {val}.", "ok")
            elif part == "fqdn":
                name = f.get("portal_fqdn", "").strip().lower().rstrip(".")
                if name and not re.fullmatch(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", name): flash("That isn't a valid name. Use something like study.home.arpa or study.yourdomain.co.uk.", "error")
                else:
                    setv("portal_fqdn", name); setv("fqdn_redirect", "1" if f.get("fqdn_redirect") and name else "0")
                    if name: setv("portal_url", ("https" if g.settings.get("https") == "1" or g.settings.get("internet_mode") == "tunnel" else "http") + f"://{name}" + ("" if g.settings.get("internet_mode") == "tunnel" else f":{g.settings.get('port', '5000')}"))
                    flash("Portal name saved." if name else "Portal name removed.", "ok")
            elif part == "duckdns_now":
                try:
                    ok = netsetup.duckdns_update(g.settings.get("duckdns_domain", ""), g.settings.get("duckdns_token", ""))
                    setv("duckdns_status", ("updated " if ok else "rejected by DuckDNS ") + timekeeper.now().strftime("%d %b %H:%M")); flash("DuckDNS updated." if ok else "DuckDNS rejected the domain or token.", "ok" if ok else "error")
                except Exception as e: flash(failed("DuckDNS update failed", e, service="DuckDNS")[0], "error")
            log("Changed network settings", part or "")
            return redirect(url_for("parent_network"))
        pub = None
        if request.args.get("check") == "ip":
            try: pub = netsetup.public_ip()
            except Exception as e: flash(failed("Finding the public IP address failed", e, "The portal couldn't find this home's public IP address. Check the internet connection and try again")[0], "error")
        ok, cinfo = netsetup.cert_info(g.settings.get("cert_file"), g.settings.get("key_file"))
        resolve = None
        if request.args.get("check") == "name" and g.settings.get("portal_fqdn"):
            import socket
            try:
                addr = socket.gethostbyname(g.settings["portal_fqdn"]); resolve = (addr in netsetup.local_ips() or addr.startswith("127."), addr)
            except OSError: resolve = (False, "")
        fw = g.con.execute("SELECT ts FROM security_events WHERE dedup_key = 'config:forwarded-to-lan' ORDER BY id DESC LIMIT 1").fetchone()   # 38.0
        fwd_warning = fw["ts"][:16] if fw and fw["ts"] >= (timekeeper.now() - datetime.timedelta(days=1)).isoformat(sep=" ") else None
        return render_template("parent_network.html", ips=netsetup.local_ips(), pub=pub, cert_ok=ok, cert_info=cinfo, supervised=config.env("SUPERVISED") == "1", resolve=resolve,
                               running=f"{request.scheme}://{request.host}", my_ip=g.ip, my_origin=g.origin, suggested=_origin.suggested_ranges(netsetup.local_ips()), fwd_warning=fwd_warning,
                               home_scheme=_tls.home_scheme(g.settings), home_https_port=_tls.home_https_separate(g.settings))

    @app.route("/parent/network/firewall.bat")
    @login_required("admin")
    def parent_firewall_bat():
        port = g.settings.get("port", "5000")
        home_ports = [port] + ([str(_tls.home_https_separate(g.settings))] if _tls.home_https_separate(g.settings) else [])     # HTTPS work (D2, D4)
        inet = [str(l["port"]) for l in _tls.plan(g.settings)[0] if l["tag"] == "inet"]
        bat = ("@echo off\r\nrem Run as administrator: right-click > Run as administrator.\r\n"
               + "".join(f'netsh advfirewall firewall add rule name="Study portal (port {p_})" dir=in action=allow protocol=TCP localport={p_} profile=private\r\n' for p_ in home_ports)
               + (f'netsh advfirewall firewall add rule name="Study portal internet (port {port})" dir=in action=allow protocol=TCP localport={port} profile=public\r\n' if g.settings.get("internet_mode") == "forward" else "")
               + "".join(f'netsh advfirewall firewall add rule name="Study portal internet (port {p_})" dir=in action=allow protocol=TCP localport={p_} profile=private,public\r\n' for p_ in inet)
               + "pause\r\n")
        return send_file(io.BytesIO(bat.encode()), as_attachment=True, download_name=f"allow_port_{port}.bat", mimetype="application/octet-stream")

    @app.route("/parent/restart", methods=["POST"])
    @login_required("admin")
    def parent_restart():
        s2 = g.settings; hp = _tls.home_https_separate(s2)                     # HTTPS work (D2): the HTTPS port when it has its own
        scheme = "https" if s2.get("https") == "1" else "http"
        host = s2.get("portal_fqdn") or (request.host.split(":")[0] if s2.get("bind_host") in ("0.0.0.0",) else s2.get("bind_host"))
        if request.host.split(":")[0] in ("127.0.0.1", "localhost") and not hp: host = request.host.split(":")[0]
        new_url = f"{scheme}://{host}:{hp or s2.get('port', '5000')}/parent/network"
        log("Restarted the portal")
        if restart_soon():
            return render_template("restarting.html", new_url=new_url)
        flash("Close the portal window and start it again (start_portal.bat) to use the new settings.", "ok")
        return redirect(url_for("parent_network"))

    # ---------------------------------------------------------------- backups
    @app.route("/parent/backups", methods=["GET", "POST"])
    @login_required("admin")
    def parent_backups():
        P = app.config["PATHS"]
        if request.method == "POST":
            f = request.form
            if f.get("part") == "now":
                try: path = backup.make_backup(P["data"], "manual")
                except Exception as e:                                 # V38-B29: nothing half-made is kept (backup.py); say why in plain words
                    from . import friendly as _fr
                    flash(failed("Backup now failed", e, "The backup couldn't be finished, so nothing was kept. " + _fr.why(e) + " Free some space, or choose another backup folder on this page, and try again.")[0], "error")
                else: log("Made a backup"); flash(f"Backup saved: {os.path.basename(path)}", "ok")
            elif f.get("part") == "delete":
                names = [n for n in f.getlist("pick") if backup.is_backup_name(n)]
                have = {b_["name"]: b_["path"] for b_ in backup.list_backups(P["data"])}
                if not names: flash("Tick at least one backup to delete.", "error")
                elif f.get("confirm") != "1": flash("Nothing was deleted: tick 'Yes, delete the ticked backups' to confirm.", "error")
                else:
                    gone = []
                    for n in names:
                        if n in have:
                            try: os.remove(have[n]); gone.append(n)
                            except OSError as e: flash(failed("Deleting a backup failed", e, f"The backup {n} couldn't be deleted (it may be open in another program)")[0], "error")
                    missing_ = [n for n in names if n not in have]
                    if missing_: flash(f"{len(missing_)} of the ticked backups weren't there any more.", "error")
                    if gone:
                        log("Deleted backups on this laptop", ", ".join(gone)[:400])
                        left = len(have) - len(gone)
                        flash(f"Deleted {len(gone)} backup{'' if len(gone) == 1 else 's'} from this laptop. {left} left." + (" There are no backups on this laptop now: press 'Make a backup now'." if not left else ""), "ok")
            elif f.get("part") == "restore":
                up = request.files.get("file"); name = f.get("name", "")
                if up and up.filename: data = up.read()
                elif name and backup.is_backup_name(name) and os.path.exists(os.path.join(P["backups"], name)): data = open(os.path.join(P["backups"], name), "rb").read()
                else: flash("Choose a backup file.", "error"); return redirect(url_for("parent_backups"))
                ok, msg = backup.stage_restore(P["data"], data)
                if not ok: flash(msg, "error"); return redirect(url_for("parent_backups"))
                log("Restoring a backup", name or up.filename)
                if restart_soon(): return render_template("restarting.html", new_url=url_for("login", _external=True))
                flash(msg + " Close the portal window and start it again to finish restoring.", "ok")
            return redirect(url_for("parent_backups"))
        return render_template("parent_backups.html", items=backup.list_backups(P["data"]), data_dir=P["data"])

    @app.route("/parent/backups/<name>", methods=["GET", "POST"])
    @login_required("admin")
    def parent_backup_download(name):
        """A backup holds every account (password hashes, 2-step secrets) and the keys that protect them, so it only ever leaves the laptop
        encrypted with a passphrase the admin chooses (.sdbk, which Restore accepts). No page hands out a readable copy, not even in god mode."""
        if not backup.is_backup_name(name): abort(404)
        fp = os.path.join(app.config["PATHS"]["backups"], name)
        if not os.path.exists(fp): abort(404)
        if request.method == "POST":
            p1, p2 = request.form.get("passphrase", ""), request.form.get("passphrase2", "")
            if len(p1) < 12: flash("Choose a passphrase of at least 12 characters: the download is encrypted with it.", "error")
            elif p1 != p2: flash("The two passphrases don't match. Type it twice, exactly the same.", "error")
            else:
                from . import offsite as _off
                with open(fp, "rb") as fh: data = _off.encrypt(fh.read(), p1)
                audit_event("backup", "Downloaded an encrypted backup", name)
                return send_file(io.BytesIO(data), as_attachment=True, download_name=name[:-4] + ".sdbk", mimetype="application/octet-stream")
        return render_template("backup_download.html", name=name)

    @app.route("/parent/settings/test-email", methods=["POST"])
    @login_required("admin")
    def parent_test_email():
        to = g.settings.get("parent_email") or (g.user["email"] if g.user["role"] != "god" else "") or ""
        if not mailer.configured(g.settings): flash("The portal-wide email isn't complete yet: fill in the mail server, port, security, sender address and app password, then test again.", "error"); return redirect(url_for("parent_settings"))
        ok, info = mailer.send(g.settings, to, f"{g.settings.get('portal_name')}: test email", "Email from the study portal is working.")
        audit_event("settings", "Tested the portal-wide email", "sent" if ok else "failed")
        flash(f"Test email sent to {to}. Check the inbox (and spam folder)." if ok else info, "ok" if ok else "error"); return redirect(url_for("parent_settings"))

    @app.route("/parent/settings/test-claude", methods=["POST"])
    @login_required("admin")
    def parent_test_claude():
        try:
            evaluator.test_key(g.settings.get("claude_key", ""), g.settings.get("claude_model", "claude-sonnet-5-5")); flash("Claude replied. The API key works.", "ok")
        except Exception as e:
            from . import friendly as _fr
            flash(_fr.for_role(_fr.why(e, "Claude"), "admin") if isinstance(e, _fr.Problem) else failed("Testing the Claude key failed", e, service="Claude")[0], "error")
        return redirect(url_for("parent_settings"))

    from . import routes_v3
    routes_v3.register(app, dict(login_required=login_required, log=log, setv=setv, student=student, students=students, safety_backup=safety_backup, xlsx_response=xlsx_response,
                                 audit_event=audit_event, alert=alert, complete_login=complete_login, min_password=min_password, student_stats=student_stats, section_stats=section_stats,
                                 chart_points=chart_points, mistake_questions=mistake_questions, restart_soon=restart_soon, load_banks=load_banks, AUD=AUD,
                                 caps=caps, kid_rows=kid_rows, kid_ids=kid_ids, GOD=GOD, journal=J))
    @app.route("/notifications")
    @login_required()
    def notifications_page():
        rows, unread, _top = visible_notes(300)
        names = {r["id"]: r["name"] for r in g.con.execute("SELECT id, name FROM users WHERE role = 'student'")}
        def cat(r):
            if r["student_id"]: return "Your work" if g.user["role"] == "student" else f"About {names.get(r['student_id'], 'a child')}"
            return "Family" if r["audience"] == "parents" else "Portal"
        notes = [dict(r, seen=i >= unread, cat=cat(r), level=(r["level"] if "level" in r.keys() and r["level"] else "info")) for i, r in enumerate(rows)]      # newest first: the first 'unread' are new
        groups = [(lvl, label, [n for n in notes if n["level"] == lvl]) for lvl, label in (("urgent", "Urgent"), ("important", "Important"), ("info", "Information"))]
        return render_template("notifications.html", groups=groups, unread=unread)

    @app.route("/ping")
    @login_required()
    def ping():
        """'Stay signed in': any request counts as activity."""
        return ("", 204)

    def attention_notes():
        rows, unread, _top = visible_notes(60)
        return [r for r in rows[:unread] if "level" in r.keys() and r["level"] in ("urgent", "important")][:6]      # unread, urgent or important only
    app.jinja_env.globals["attention_notes"] = attention_notes
    app.jinja_env.globals["idle_seconds"] = lambda: (min(600, int(g.settings.get("sec_idle_minutes") or 30) * 60) if g.get("user") is not None and g.user["role"] == "god" else int(g.settings.get("sec_idle_minutes") or 30) * 60)

    def backup_status():
        from . import backup as _bk
        b = _bk.list_backups(P["data"])
        from . import offsite as _off
        on = [r for r in _off.overview(g.settings) if r["ready"]]
        return {"last": b[0]["when"] if b and "when" in b[0] else (b[0].get("name", "") if b else ""), "count": len(b), "offsite_on": on,
                "offsite": _off.and_list([r["name"] for r in on]) if on else "off", "offsite_last": g.settings.get("offsite_last") or "",
                "offsite_failed": [r["name"] for r in on if r["result"] and not r["result"]["ok"]]}
    app.jinja_env.globals["backup_status"] = backup_status

    def pending_tasks():
        """What each person needs to act on now (home page, first in Notifications, counted on the bell)."""
        u = g.get("user"); out = []
        if u is None or not isinstance(u["id"], int): return out
        c = g.con; today = db.now()[:10]
        if u["role"] == "student":
            for p_ in app.jinja_env.globals["progress_for"](u["id"])["pending"]:
                soon = p_.get("due") and p_["due"][:10] <= (datetime.date.fromisoformat(today) + datetime.timedelta(days=2)).isoformat()
                if p_["state"] == "todo" and soon: continue          # due within 2 days or overdue: shown once, in the desk's Overdue / Due soon box and as a reminder notice
                if p_["state"] == "todo": out.append((f"Start {p_['title']}" + (f" (due {_v37.uk_date(p_['due'])})" if p_.get("due") else ""), url_for("find_tests", status="todo"), "urgent" if p_.get("due") and p_["due"][:10] <= today else "important"))
                elif p_["state"] == "inprog": out.append((f"Finish {p_['title']}", url_for("take", tid=p_["tid"]), "important"))
        if "parent" in caps(u) and "viewer" not in caps(u):
            ids = ",".join(str(int(i)) for i in kid_ids()) or "-1"
            n = c.execute(f"SELECT COUNT(*) FROM attempts WHERE status = 'submitted' AND student_id IN ({ids})").fetchone()[0]
            if n: out.append((f"{n} piece{'' if n == 1 else 's'} of work waiting to be marked", url_for("parent_marking"), "important"))
            nc = c.execute(f"SELECT COUNT(*) FROM corrections WHERE state = 'waiting' AND student_id IN ({ids})").fetchone()[0]
            if nc: out.append((f"{nc} correction{'' if nc == 1 else 's'} to check (your child fixed an answer)", url_for("parent_corrections"), "important"))
            for r in c.execute(f"SELECT u.name, x.code, a.due_date FROM assignments a JOIN users u ON u.id = a.student_id JOIN assessments x ON x.id = a.assessment_id WHERE a.student_id IN ({ids}) "
                               "AND a.due_date IS NOT NULL AND substr(a.due_date, 1, 10) < ? AND NOT EXISTS (SELECT 1 FROM attempts t WHERE t.assessment_id = a.assessment_id AND t.student_id = a.student_id AND t.status != 'in_progress') LIMIT 5", (today,)):
                out.append((f"{r['name']} hasn't handed in {r['code']} (due {_v37.uk_date(r['due_date'])})", url_for("parent_results"), "urgent"))
        if "admin" in caps(u):
            for r in c.execute("SELECT username FROM users WHERE auto_created = 'upgrade' AND active = 1"): out.append((f"Delete the temporary failsafe admin {r['username']}", url_for("admin_users"), "urgent"))
            nb = c.execute("SELECT COUNT(*) FROM users WHERE blocked = 1").fetchone()[0]
            if nb: out.append((f"{nb} blocked account{'' if nb == 1 else 's'} to review", url_for("parent_security"), "urgent"))
            from . import problems as _pr
            ne = _pr.open_count(P["data"], (timekeeper.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d"), c)
            if ne: out.append((f"{ne} problem{'' if ne == 1 else 's'} in the error log this week to review", url_for("admin_errors", kind="serious"), "important"))
        return out[:10]
    app.jinja_env.globals["pending_tasks"] = pending_tasks
    app.jinja_env.globals["data_dir"] = P["data"]

    app.jinja_env.globals["all_users"] = lambda: g.con.execute("SELECT id, name, username, role FROM users WHERE active = 1 AND role IN ('admin', 'parent', 'student') ORDER BY role, name").fetchall() if "admin" in caps(g.user) else []

    def claude_key_choices(student_id=None):
        """Keys a parent may use for Claude marking: automatic, their own, each child's, and the shared key if allowed."""
        u = g.user
        mine = {r["student_id"] for r in g.con.execute("SELECT student_id FROM claude_keys WHERE owner_id = ?", (u["id"],))} if isinstance(u["id"], int) else set()
        shared = g.settings.get("claude_shared_fallback") == "1" and bool(g.settings.get("claude_key"))
        ch = [("auto", "Automatic (the child's key, else my key" + (", else the shared key)" if shared else ")"))]
        if None in mine: ch.append(("own", "My own key"))
        for k in kid_rows():
            if k["id"] in mine: ch.append((f"child:{k['id']}", f"The key for {k['name']}"))
        if shared: ch.append(("shared", "The shared portal key"))
        return ch if (len(ch) > 1 or claude_key_for(student_id)) else []
    app.jinja_env.globals["claude_key_choices"] = claude_key_choices

    @app.route("/parent/claude-mark", methods=["POST"])
    @login_required("parent")
    def parent_claude_mark():
        """Marks work with Claude straight away (a real-time call) with the key the parent chose; marks are saved and progress updates."""
        ids = [int(i) for i in request.form.getlist("ids") if whole_number(i)] or ([request.form.get("tid", type=int)] if request.form.get("tid") else [])
        ref = request.form.get("keyref", "auto"); done, failed = [], []
        def stored(owner, sid):
            r = g.con.execute("SELECT key FROM claude_keys WHERE owner_id = ? AND COALESCE(student_id, 0) = COALESCE(?, 0)", (owner, sid)).fetchone()
            return secure.reveal(r["key"], P["data"]) if r else ""
        for tid in ids:
            a = kid_attempt(tid)
            if a["status"] == "in_progress": failed.append(f"{a['code']}: not handed in yet"); continue
            if ref == "own": key = stored(g.user["id"], None)
            elif ref.startswith("child:") and whole_number(ref[6:]) and int(ref[6:]) in kid_ids(): key = stored(g.user["id"], int(ref[6:]))
            elif ref == "shared": key = g.settings.get("claude_key", "") if g.settings.get("claude_shared_fallback") == "1" else ""
            else: key = claude_key_for(a["student_id"])
            if not key: failed.append(f"{a['code']}: there's no Claude key to use (Settings > Claude API key)"); continue
            g.con.commit()
            try:
                evaluator.evaluate(tid, app.config["DB_PATH"], key=key)
                r = g.con.execute("SELECT status, score, max_score FROM attempts WHERE id = ?", (tid,)).fetchone()
                if r["status"] == "evaluated": done.append(f"{a['code']} {r['score'] or 0:g}/{r['max_score'] or 0:g}")
                else: failed.append(f"{a['code']}: Claude couldn't mark it this time")
            except Exception as e:
                from . import friendly as _fr
                failed.append(f"{a['code']}: " + (_fr.why(e, "Claude") if isinstance(e, _fr.Problem) else app.config["FAILED"]("Marking with Claude failed", e, service="Claude")[0]))
        if done: log("Marked with Claude now", ", ".join(done)); flash("Claude marked " + "; ".join(done) + ". Progress has been updated.", "ok")
        for f_ in failed: flash(f_, "error")
        return redirect(request.referrer or url_for("parent_marking"))

    register_v12(app, dict(login_required=login_required, log=log, journal=J, caps=caps, guarded=guarded, report_error=report_error, setv=setv, TIMER_DEFAULTS=TIMER_DEFAULTS, kid_ids=kid_ids,
                           audit_event=audit_event, alert=alert))
    @app.route("/theme", methods=["POST"])
    def theme_switch():
        """The colour scheme switch at the top of every page: kept for this browser session, and in the person's settings when signed in."""
        from flask import session
        from . import learning as _l
        key = _themes.valid(request.form.get("scheme"))
        if key:
            session["theme"] = key
            if g.get("user") is not None and isinstance(g.user["id"], int):
                p = _l.prefs(g.user); p["scheme"] = key
                g.con.execute("UPDATE users SET prefs = ? WHERE id = ?", (json.dumps(p), g.user["id"]))
                audit_event("settings", "Changed colour scheme", key)
        back = request.form.get("back") or "/"
        return redirect(back if back.startswith("/") and not back.startswith("//") else "/")

    @app.route("/admin/general", methods=["GET", "POST"])
    @login_required("admin")
    def admin_general():
        """Portal general settings: the portal name, the default colour scheme, notes about students, and the admin's own display and calendar settings."""
        if request.method == "POST":
            f = request.form
            if f.get("act") == "name":
                setv("portal_name", (f.get("portal_name") or "").strip()[:80] or "Student Desk"); flash("Portal name saved.", "ok")
            elif f.get("act") == "theme":
                key = _themes.valid(f.get("ui_theme"))
                if not key: flash("Choose one of the colour schemes in the list.", "error")
                else:
                    g.con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", ("ui_theme", key))
                    audit_event("settings", "Changed the portal's colour scheme", key); flash(f"Saved. Everyone who hasn't chosen their own now sees {_themes.NAMES[key]}.", "ok")
            return redirect(url_for("admin_general"))
        return render_template("admin_general.html", tab="general")

    _v37.register(app, dict(log=log, audit_event=audit_event))
    from . import routes_v36
    routes_v36.register(app, dict(login_required=login_required, log=log, audit_event=audit_event, caps=caps, alert=alert, error_rows=lambda a, open_only=False: app.config["ERROR_ROWS"](a, open_only, for_batch=True)))
    from . import routes_v35
    routes_v35.register(app, dict(login_required=login_required, log=log))
    from . import routes_v33
    routes_v33.register(app, dict(login_required=login_required, kid_ids=kid_ids, log=log, caps=caps))
    from . import routes_v28
    routes_v28.register(app, dict(login_required=login_required, log=log, caps=caps, kid_ids=kid_ids))
    from . import routes_v26
    routes_v26.register(app, dict(login_required=login_required, log=log, caps=caps, setv=setv, kid_ids=kid_ids, build_test=build_test, make_generated=make_generated,
                                  redirect_start=redirect_start, own_attempt=own_attempt, questions_for=questions_for, student_years=student_years, audit_event=audit_event, kid_attempt=kid_attempt))
    register_v16(app, dict(login_required=login_required, log=log, caps=caps, kid_rows=kid_rows, audit_event=audit_event, setv=setv, user_mail_row=user_mail_row, resolve_mail=resolve_mail))
    from . import routes_v38 as _v38
    _v38.register(app, dict(login_required=login_required, log=log, audit_event=audit_event, setv=setv, caps=caps))
    from . import routes_v38_security as _v38s
    _v38s.register(app, dict(login_required=login_required, log=log, audit_event=audit_event, setv=setv, caps=caps, alert=alert))
    KIND_NAMES = {"Practice Test": "Practice test", "Surprise Test": "Surprise test", "Activity": "Activity sheet"}
    app.jinja_env.filters["kindname"] = lambda k: KIND_NAMES.get(k, k)
    from . import routes_v9
    routes_v9.register(app, dict(login_required=login_required, log=log, audit_event=audit_event, journal=J, kid_rows=kid_rows))
    from . import routes_v8
    routes_v8.register(app, dict(login_required=login_required, log=log, audit_event=audit_event, caps=caps, kid_rows=kid_rows, kid_ids=kid_ids, suspicious=suspicious, journal=J, claude_settings=claude_settings))
    from . import routes_v6
    routes_v6.register(app, dict(login_required=login_required, log=log, setv=setv, audit_event=audit_event, caps=caps, kid_rows=kid_rows, kid_ids=kid_ids, suspicious=suspicious,
                                 build_test=build_test, student_years=student_years, year_no=year_no, restart_soon=restart_soon, KINDS=KINDS, journal=J, default_minutes=default_minutes))
    from . import routes_v5
    routes_v5.register(app, dict(login_required=login_required, log=log, setv=setv, audit_event=audit_event, caps=caps, kid_rows=kid_rows, kid_ids=kid_ids, suspicious=suspicious, journal=J, default_minutes=default_minutes, claude_settings=claude_settings,
                                 pick_questions=pick_questions, system_minutes=system_minutes, make_generated=make_generated))
    from . import routes_v4
    routes_v4.register(app, dict(login_required=login_required, log=log, setv=setv, audit_event=audit_event, alert=alert, caps=caps, kid_ids=kid_ids,
                                 complete_login=complete_login, min_password=min_password, safety_backup=safety_backup, restart_soon=restart_soon, AUD=AUD, GOD=GOD))

    @app.errorhandler(403)
    def forbidden(e):
        u = g.get("user"); who = who_am_i()
        if u is not None and "viewer" in caps(u): text = "Your account is view-only: it shows your children's progress and timetables, but not this page."
        elif who == "student": text = "This page isn't part of your account. Use the menu to go back to your desk. If you think you should see it, ask a parent."
        elif who == "parent": text = "This page isn't available to your account. Parents see only their own children's work, and portal settings are for admins. If you need it, ask the portal's admin."
        elif who == "admin": text = ("This page isn't available to your account. Admins look after accounts and settings; children's work and results are shown only to their own parents."
                                     if "admin" in caps(u) else "Your auditor account can look at security, the audit log and users, but can't open or change this.")
        else: text = "Please sign in to see this page."
        return error_page("Not available to your account", text, 403)

    @app.errorhandler(404)
    def not_found(e): return error_page("Page not found", "We couldn't find that page. It may have been moved or deleted, or the link was typed wrongly. Use the menu to find what you need.", 404)

    @app.errorhandler(405)
    def wrong_method(e): return error_page("That didn't work", "This page can't be opened that way. Go back and use the buttons on the page instead.", 405)

    @app.errorhandler(400)
    def bad(e):
        d = getattr(e, "description", "") or ""
        if not d or d.startswith(("The browser (or proxy)", "The server could not")): d = "Something in what was sent didn't look right, so nothing was changed. Go back, refresh the page and try again."
        return error_page("Please try again", d, 400)

    @app.errorhandler(413)
    def too_big(e): return error_page("That file is too large", "Uploads can be up to 40 MB in total. Try a smaller file, or fewer pictures at a time.", 413)

    from werkzeug.exceptions import HTTPException as _HTTPException
    @app.errorhandler(_HTTPException)
    def any_http_error(e):
        """Every other HTTP error (401, 409, 410, 415, 422, 429, 501, 503 ...) gets the same calm, styled page: never Werkzeug's default, a traceback or a file path."""
        code = getattr(e, "code", 500) or 500
        if code >= 500: return server_error(e)
        words = {401: ("Please sign in", "Sign in to see this page."), 409: ("That clashed with another change", "Someone may have changed this at the same time. Go back, refresh the page and try again."),
                 410: ("That's no longer here", "This page or file has been removed."), 415: ("That file type isn't supported", "Choose a file of the kind the page asks for."),
                 422: ("Please check what you sent", "Something in the form wasn't accepted. Go back and check the boxes."), 429: ("Slow down a little", "Too many requests in a short time. Wait a minute, then try again.")}
        t, x = words.get(code, ("That didn't work", "Go back and try again. If it keeps happening, the admin can see the details in the error log."))
        return error_page(t, x, code)

    # one table of limits for every box: the server refuses over-long or wrongly shaped values in plain words; the browser gets matching limits
    from . import fieldrules as _fr
    @app.before_request
    def field_rules():
        if request.method != "POST" or request.content_type is None or not request.content_type.startswith(("application/x-www-form-urlencoded", "multipart/form-data")): return None
        why = _fr.problems(request.form, request.endpoint or "")
        if why: abort(400, description="Nothing was saved: " + " ".join(why) + " Go back, change it and try again.")

    @app.after_request
    def field_limits(resp):
        if resp.mimetype == "text/html" and not resp.direct_passthrough and resp.status_code < 500:
            try:
                page = _fr.add_limits(resp.get_data(as_text=True))
                if request.endpoint not in ("help_page", "help_public"):   # every section heading explains itself (Help itself, signed in or out, needs no help; V38-K8)
                    from . import heading_help as _hh
                    page = _hh.add_help(page, request.endpoint or "")
                resp.set_data(page)
            except Exception: pass
        return resp

    # tests keep their integrity while they're in use: no changing, hiding or deleting a test that's scheduled, to do, being worked on or waiting for evaluation
    LOCKED_ENDPOINTS = ("parent_question_marks", "parent_delete_assessment", "parent_delete_questions", "parent_set_time", "parent_toggle")
    @app.before_request
    def tests_in_use_are_locked():
        if request.method != "POST" or g.get("user") is None: return None
        ep = request.endpoint or ""; aid = (request.view_args or {}).get("aid")
        if aid is None or ep not in LOCKED_ENDPOINTS: return None
        if "content" not in caps(g.user): return None          # SD-008: no question-bank rights: the view's own check refuses it (403, counted)
        from . import scheduling as _sch
        why = _sch.in_use(g.con, aid)
        if why:
            x_ = g.con.execute("SELECT code FROM assessments WHERE id = ?", (aid,)).fetchone()
            audit_event("content", "Refused: change to a test in use", f"{x_['code'] if x_ else aid}: {why}", 409)
            flash(f"{x_['code'] if x_ else 'This test'} can't be changed, hidden or deleted right now: {why}. Tests stay exactly as they are while they're scheduled, being worked on "
                  "or waiting for evaluation. To move or cancel the work itself, use Tests > Scheduled work.", "error")
            return redirect(url_for("parent_preview", aid=aid))
        return None

    # static files carry the program version, so browsers fetch new CSS and JavaScript after every upgrade
    @app.url_defaults
    def static_version(endpoint, values):
        if endpoint == "static" and "v" not in values: values["v"] = config.VERSION
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 60 * 60 * 24 * 7                 # safe to cache for a week: the address changes with each version

    _ft = app.jinja_env.globals.get("fmt_time") or locals().get("fmt_time")
    if _ft:
        def fmt_time_tz(*a_, **k_):
            out = _ft(*a_, **k_)
            if not out: return out
            try:
                name = g.settings.get("time_tz") or g.settings.get("tz") or g.settings.get("timezone") or ""
                z = ""
                try: z = timekeeper.now().tzname() or ""
                except Exception: pass
                if not z and name:
                    try:
                        import zoneinfo, datetime as _dt
                        z = _dt.datetime.now(zoneinfo.ZoneInfo(name)).tzname() or name
                    except Exception: z = name          # no time-zone database (common on Windows): show the zone's name
            except Exception: z = ""
            return f"{out} {z}" if z and not str(out).endswith(z) else out
        app.jinja_env.globals["fmt_time"] = fmt_time_tz
        @app.context_processor
        def _fmt_time_with_zone(): return {"fmt_time": fmt_time_tz}          # registered last, so every page shows the zone
    from . import routes_v38_channels as _v38c                                 # 38.0 (R3): registered last, as it takes over /admin/otp and /account/codes
    _v38c.register(app, dict(login_required=login_required, log=log, audit_event=audit_event, setv=setv, caps=caps, kid_ids=kid_ids))

    @app.route("/help/signing-in")
    def help_public():
        """38.0 (R4, D38-29): help for people who aren't signed in: signing in, resets, activation, the browser check and being blocked from outside."""
        from . import help_content as _hc
        q = request.args.get("q", "")[:80]
        arts = _hc.search(set(), q)
        return render_template("help_public.html", arts=arts, q=q)
    return app


def grid_time(ts, utc=""):
    """Times in tables (audit log, error log and others): for example Sun 13 Dec 2026, 23:17 GMT, in the portal's time zone. Downloads keep the full time, to the second, with UTC."""
    if not ts and not utc: return ""
    z = timekeeper.zone(timekeeper.STATE.get("tz") or "")
    try:
        if utc: d = datetime.datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc); d = d.astimezone(z) if z else d.astimezone()
        else:
            d = datetime.datetime.fromisoformat(str(ts).replace("T", " ")[:19])
            d = d.replace(tzinfo=z) if z and d.tzinfo is None else (d.astimezone() if d.tzinfo is None else d)
        return d.strftime("%a %d %b %Y, %H:%M") + f" {d.tzname() or ''}".rstrip()
    except (ValueError, TypeError): return str(ts)


def backfill_error_log(db_path, data_dir, aud):
    """Once, on the first start of version 25: off-site backup failures from before the error log existed are added to it,
    from the audit log, the activity list and old notices, so the Error log shows them (within the retention period)."""
    from . import problems
    con = db.connect(db_path)
    try:
        if con.execute("SELECT value FROM settings WHERE key = 'errors_backfilled'").fetchone(): return
        keep = problems.keep_days({r[0]: r[1] for r in con.execute("SELECT key, value FROM settings WHERE key = 'log_keep_days'")})
        cut = (timekeeper.now() - datetime.timedelta(days=keep)).isoformat(sep=" ")
        seen, found = set(), []
        for e in aud.read(text="off-site", limit=20000):
            if e.get("action") == "Ran an off-site backup" and "fail" in str(e.get("detail", "")).lower(): found.append((e["ts"].replace("T", " ")[:19], e.get("user", ""), e["detail"]))
        for r in con.execute("SELECT ts, detail FROM activity WHERE action = 'Off-site backup' AND detail LIKE 'failed%'"): found.append((r[0][:19], "(scheduled)", r[1]))
        for r in con.execute("SELECT ts, text FROM notifications WHERE text LIKE 'Off-site backup failed%' OR text LIKE 'Off-site backup to % failed%'"): found.append((r[0][:19], "(scheduled)", r[1]))
        for ts, user, text in sorted(found):
            if ts < cut or ts[:16] in seen: continue
            seen.add(ts[:16])
            try: when = datetime.datetime.fromisoformat(ts)
            except ValueError: continue
            problems.record(data_dir, "operation", "Off-site backup failed (from before version 25)", shown=text[:2000],
                            technical=text + "\n\nRecorded before version 25: only the message shown at the time was kept, not the technical detail.", user=user or "(scheduled)", area="OFFSITE", ts=when)
        con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('errors_backfilled', ?)", (str(len(seen)),)); con.commit()
    except Exception: pass
    finally: con.close()


def backfill_from_history(db_path, data_dir, aud):
    """Once, on the first start of version 27: errors from before the error log covered everything are added from the records the portal
    already keeps (the audit log and the sign-in history), within the retention period: refused sign-ins, pages that failed, pages refused to signed-in people."""
    from . import problems
    con = db.connect(db_path)
    try:
        if con.execute("SELECT value FROM settings WHERE key = 'errors_backfilled_v3'").fetchone(): return
        keep = problems.keep_days({r[0]: r[1] for r in con.execute("SELECT key, value FROM settings WHERE key = 'log_keep_days'")})
        since = (timekeeper.now() - datetime.timedelta(days=keep)).isoformat(sep=" ")
        have = {(e.get("ts", "")[:16], e.get("code", "")) for e in problems.search(data_dir, d1=since[:10], limit=200000)}
        n = 0; note = "Recorded before version 27 from the portal's own history; only what that history kept is shown."
        for r in con.execute("SELECT ts, username, ip, reason FROM login_attempts WHERE ok = 0 AND ts >= ? ORDER BY ts", (since,)).fetchall():
            ts = str(r["ts"])[:19].replace("T", " ")
            if (ts[:16], "IN-LOGIN-PAST") in have: continue
            try: when = datetime.datetime.fromisoformat(ts)
            except ValueError: continue
            problems.record(data_dir, "input", "Sign-in refused", shown="That username and password don't match, or the account can't be used right now.", code="IN-LOGIN-PAST",
                            technical=f"Reason recorded: {r['reason'] or 'wrong password'}\n{note}", user="(signed out)", ip=r["ip"] or "", path="/login", status=401,
                            extra={"attempted username": (r["username"] or "")[:60], "from": "sign-in history"}, ts=when); n += 1
        for e in aud.read(since[:10], None, limit=200000):
            st = str(e.get("status") or "")
            if not st[:1] in ("4", "5") or st in ("401",) or (st == "404" and e.get("user") in ("", "(signed out)", None)): continue
            if e.get("category") in ("firewall",) or str(e.get("action", "")).startswith(("Error report", "Refused a redirect")): continue
            ts = str(e.get("ts", ""))[:19].replace("T", " "); code = {"403": "AC-403", "404": "AC-404", "405": "AC-405", "400": "IN-400", "413": "IN-413", "429": "SE-429"}.get(st, "SY-500" if st.startswith("5") else f"AC-{st}")
            if (ts[:16], code) in have: continue
            try: when = datetime.datetime.fromisoformat(ts)
            except ValueError: continue
            kind = "system" if st.startswith("5") else "input" if st in ("400", "413") else "security" if st == "429" else "access"
            problems.record(data_dir, kind, f"{e.get('action', 'A page')} answered {st}", shown="(the page shown at the time wasn't kept)", code=code,
                            technical=f"{e.get('category', '')}: {e.get('action', '')} {e.get('detail', '')}\n{note}", user=e.get("user") or "(signed out)", ip=e.get("ip", ""),
                            path=e.get("path", ""), status=st, extra={"from": "the audit log"}, ts=when); n += 1
        con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('errors_backfilled_v3', ?)", (str(n),)); con.commit()
    except Exception as ex:
        import logging; logging.getLogger("studentdesk").error("Bringing past errors into the error log failed: %s", ex)
    finally: con.close()


def pct(a, b):
    return round(100.0 * a / b) if b else 0

def fmt_time(ts):
    if not ts: return ""
    d = datetime.datetime.fromisoformat(ts)
    from flask import g as _g
    u = _g.get("user"); mine = (u["tz"] if u is not None and u["tz"] else "") if u is not None else ""
    portal = timekeeper.STATE.get("tz") or ""
    if mine and mine != portal:
        d = timekeeper.convert(d, portal, mine)
        return d.strftime("%a %d %b %Y, %H:%M") + " " + mine.split("/")[-1].replace("_", " ")
    return d.strftime("%a %d %b %Y, %H:%M")

def fmt_secs(s):
    if not s: return "0 min"
    s = int(s); h, m = s // 3600, (s % 3600) // 60
    return f"{h} h {m} min" if h else f"{max(m, 1)} min"

def fmt_mmss(s):
    s = int(s or 0); sign = "-" if s < 0 else ""; s = abs(s)
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    return f"{sign}{h}:{m:02d}:{sec:02d}" if h else f"{sign}{m}:{sec:02d}"


DEFAULT_ADMIN = ("admin", "StudentDesk-Admin-2026!")         # a new portal's first admin; it must be changed at first sign-in (D38-58)

def ensure_default_admin(con, data_dir, notes):
    """If the portal has accounts but no admin, add the default admin (password in FIRST_SIGN_IN.md; must be changed at first sign-in, home network only until then)."""
    if con.execute("SELECT 1 FROM users WHERE role = 'admin' AND active = 1 AND COALESCE(auto_created, '') != 'upgrade'").fetchone(): return
    from . import passwords
    name = DEFAULT_ADMIN[0] if not con.execute("SELECT 1 FROM users WHERE username = ?", (DEFAULT_ADMIN[0],)).fetchone() else "admin-default"
    con.execute("INSERT INTO users(username, name, role, pw_hash, created_at, pw_changed_at, must_change_pw, default_account, email, description, user_type, auto_created) VALUES (?,?,?,?,?,?,1,1,'',?,'admin','default')",
                (name, "Default admin", "admin", passwords.generate_password_hash(DEFAULT_ADMIN[1], data_dir), db.now(), db.now(), "Default administrator: change the password"))
    msg = f"No admin account existed, so the default admin '{name}' was added (password in FIRST_SIGN_IN.md). Sign in from home and change the password straight away."
    notes.append(msg); con.commit()                                # the start-up turns every note into one admin notice

def seed_photo_timetable(con, media_dir):
    """Builds the timetable from the photo of Prangshu's printed weekly timetable once, and gives it to any student called Prangshu without one."""
    from . import timetable as T
    seeded = con.execute("SELECT value FROM settings WHERE key = 'timetable_seeded'").fetchone()
    if not seeded or seeded[0] != "1":
        img = ""
        src = os.path.join(SEED_DIR, "timetable_photo.jpg")
        if os.path.exists(src):
            img = "timetable-photo.jpg"; import shutil as _sh; _sh.copyfile(src, os.path.join(media_dir, img))
        tid = con.execute("INSERT INTO timetables(name, created_by, created_at, updated_at, image, note) VALUES (?, NULL, ?, ?, ?, ?)",
                          (T.PHOTO_TIMETABLE["name"], db.now(), db.now(), img, "From the photo of the printed timetable")).lastrowid
        for b in T.PHOTO_TIMETABLE["blocks"]:
            con.execute("INSERT INTO timetable_blocks(timetable_id, day, start, end, activity, category) VALUES (?,?,?,?,?,?)", (tid, b["day"], b["start"], b["end"], b["activity"], b["category"]))
        con.execute("INSERT INTO settings(key, value) VALUES ('timetable_seeded', '1') ON CONFLICT(key) DO UPDATE SET value = '1'")
    photo = con.execute("SELECT id FROM timetables WHERE name = ? AND created_by IS NULL ORDER BY id LIMIT 1", (T.PHOTO_TIMETABLE["name"],)).fetchone()
    if photo:
        for st in con.execute("SELECT id FROM users WHERE role = 'student' AND lower(name) = 'prangshu' AND id NOT IN (SELECT student_id FROM timetable_links)").fetchall():
            con.execute("INSERT INTO timetable_links(student_id, timetable_id, set_by, set_at) VALUES (?, ?, NULL, ?)", (st[0], photo[0], db.now()))
    con.commit()


def make_failsafe_admin(con, data_dir, notes):
    """During an upgrade: a temporary admin in case nobody can sign in afterwards. Home network only, expires in 7 days.
    Its details are written to UPGRADE_ADMIN.txt in the data folder (only administrators can read it) and shown by upgrade_portal."""
    import secrets as _s, string, datetime as _dt
    from . import passwords, timekeeper
    name = "upgrade-admin-" + timekeeper.now().strftime("%Y%m%d")
    if con.execute("SELECT 1 FROM users WHERE username = ?", (name,)).fetchone(): name += "-" + _s.token_hex(2)
    pw = "".join(_s.choice(string.ascii_letters + string.digits) for _ in range(16)) + _s.choice("!#%+") + _s.choice(string.digits)
    until = (timekeeper.now() + _dt.timedelta(days=7)).isoformat(sep=" ")
    con.execute("INSERT INTO users(username, name, role, pw_hash, created_at, pw_changed_at, email, description, user_type, auto_created, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (name, "Upgrade failsafe admin", "admin", passwords.generate_password_hash(pw, data_dir), db.now(), db.now(), "failsafe@localhost", "Temporary failsafe admin (made during the upgrade)", "admin", "upgrade", until))
    with open(os.path.join(data_dir, "UPGRADE_ADMIN.txt"), "w") as f:
        f.write(f"Temporary failsafe admin made during the upgrade to version {config.VERSION} on {db.now()[:16]}\nUsername: {name}\nPassword: {pw}\n"
                f"Works only on the home network, until {until[:16]}. Delete it in Admin > Users once you know you can sign in.\n")
    from .routes_v37 import uk_date
    msg = f"Upgrade: a temporary failsafe admin '{name}' was made (until {uk_date(until)}). Its password is in UPGRADE_ADMIN.txt in the data folder. Delete it once you've signed in."
    db.notify(con, msg, "/admin/users", audience="admin")             # V38-B21: one notice, with its link (not again from the start-up notes), UK date

def expire_temporary_admins(con):
    con.execute("UPDATE users SET active = 0 WHERE auto_created = 'upgrade' AND expires_at IS NOT NULL AND expires_at < ? AND active = 1", (db.now(),)); con.commit()


def register_v12(app, h):
    """Version 12 pages: default timers (parents), question versions and error reports (admins)."""
    from flask import g, request, render_template, redirect, url_for, flash, abort
    from . import db, journal, versions
    login_required, log, J, caps, guarded, report_error = h["login_required"], h["log"], h["journal"], h["caps"], h["guarded"], h["report_error"]

    from . import charts as _charts
    app.jinja_env.globals.update(chart_pie=_charts.pie, chart_bars=_charts.bars, chart_trend=_charts.trend, chart_months=_charts.month_bars)

    def progress_for(sid):
        """Everything the progress pages show for one child: where the work stands, averages by subject, topic and kind, what's pending, and what needs more work."""
        c = g.con; now = db.now()
        ev = c.execute("SELECT t.score, t.max_score, x.kind, s.id AS sid, s.name AS subject, tp.id AS tid, tp.name AS topic, t.submitted_at FROM attempts t JOIN assessments x ON x.id = t.assessment_id "
                       "JOIN subjects s ON s.id = x.subject_id LEFT JOIN topics tp ON tp.id = x.topic_id WHERE t.student_id = ? AND t.status = 'evaluated' AND t.max_score > 0 ORDER BY t.submitted_at", (sid,)).fetchall()
        def agg(key, label):
            d = {}
            for r in ev:
                if r[key] is None: continue
                e = d.setdefault(r[key], {"label": r[label], "got": 0.0, "max": 0.0, "n": 0, "sid": r["sid"], "key": r[key]})
                e["got"] += r["score"] or 0; e["max"] += r["max_score"] or 0; e["n"] += 1
            return sorted([dict(v, pct=round(100 * v["got"] / v["max"]) if v["max"] else 0) for v in d.values()], key=lambda x: (x["pct"], x["label"] or ""))
        subj, tops, kinds = agg("sid", "subject"), agg("tid", "topic"), agg("kind", "kind")
        sname = {r["sid"]: r["subject"] for r in ev}
        for t in tops: t["label"] = f"{sname.get(t['sid'], '')}: {t['label']}" if len(sname) > 1 else t["label"]       # two subjects can have topics with the same name
        pending = []
        for r in c.execute("SELECT a.assessment_id, a.due_date, a.available_from, x.code, x.title, x.kind, s.name AS subject FROM assignments a JOIN assessments x ON x.id = a.assessment_id JOIN subjects s ON s.id = x.subject_id "
                           "WHERE a.student_id = ? AND NOT EXISTS (SELECT 1 FROM attempts t WHERE t.assessment_id = a.assessment_id AND t.student_id = a.student_id) ORDER BY COALESCE(a.due_date, '9999')", (sid,)):
            pending.append(dict(state="scheduled" if r["available_from"] and r["available_from"] > now else "todo", aid=r["assessment_id"], due=r["due_date"], opens=r["available_from"],
                                title=f"{r['subject']}: {r['code']}", kind=r["kind"]))
        for r in c.execute("SELECT t.id, x.code, x.kind, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                           "WHERE t.student_id = ? AND t.status = 'in_progress' ORDER BY t.started_at DESC", (sid,)):
            pending.append(dict(state="inprog", tid=r["id"], title=f"{r['subject']}: {r['code']}", kind=r["kind"]))
        n = lambda st: sum(1 for p in pending if p["state"] == st)
        waiting = c.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ? AND status = 'submitted'", (sid,)).fetchone()[0]
        marked = c.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ? AND status = 'evaluated'", (sid,)).fetchone()[0]
        got, mx = sum(r["score"] or 0 for r in ev), sum(r["max_score"] or 0 for r in ev)
        W = lambda st: url_for("work_list", status=st, student=None if g.user["role"] == "student" else sid)
        segs = [("Marked", marked, "chart-3", W("marked")), ("Waiting for evaluation", waiting, "chart-4", W("waiting")), ("In progress", n("inprog"), "chart-1", W("inprog")), ("To do", n("todo"), "chart-neutral", W("todo")),
                ("Scheduled", n("scheduled"), "chart-7", W("scheduled"))]          # theme tokens, right in light and dark (38.0 R7, D38-63)
        return {"segs": segs, "todo": n("todo"), "inprog": n("inprog"), "scheduled": n("scheduled"), "waiting": waiting, "marked": marked,
                "overall": round(100 * got / mx) if mx else None, "pending": pending, "subjects": subj, "topics": tops, "kinds": kinds,
                "subject_bars": [(x["label"], x["pct"], f"{x['n']} marked", f"/student/subject/{x['sid']}") for x in subj],
                "subject_plain": [(x["label"], x["pct"], f"{x['n']} marked", None) for x in subj],
                "kind_bars": [({"Practice Test": "Practice test", "Surprise Test": "Surprise test", "Activity": "Activity sheet"}.get(x["label"], x["label"]), x["pct"], f"{x['n']} marked", None) for x in kinds],
                "topic_bars": [(x["label"], x["pct"], f"{x['n']} marked", None) for x in tops],
                "weak": [t for t in tops if t["pct"] < 60][:6], "trend": [((r["submitted_at"] or "")[:10], round(100 * (r["score"] or 0) / r["max_score"])) for r in ev[-12:]]}
    app.jinja_env.globals["progress_for"] = progress_for

    def admin_stats():
        from . import timekeeper as _tk
        c = g.con; week = (_tk.now() - datetime.timedelta(days=7)).isoformat(sep=" ")
        d = os.path.join(app.config["PATHS"]["data"], "logs", "errors")
        return {"users": {r[0]: r[1] for r in c.execute("SELECT role, COUNT(*) FROM users WHERE active = 1 GROUP BY role")},
                "week": c.execute("SELECT COUNT(*) FROM attempts WHERE started_at >= ?", (week,)).fetchone()[0],
                "errors": __import__("studyportal.problems", fromlist=["count"]).count(app.config["PATHS"]["data"], (timekeeper.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d")), "db_ok": db.check(c)["ok"]}
    app.jinja_env.globals["admin_stats"] = admin_stats

    app.jinja_env.globals["bank_scopes"] = lambda: g.con.execute("SELECT id, year, name FROM subjects ORDER BY year, name").fetchall()

    @app.route("/parent/timers", methods=["GET", "POST"])
    @login_required("parent")
    def parent_timers():
        kinds = [("quiz", "Quizzes", "Quiz"), ("homework", "Homework", "Homework"), ("activity", "Activity sheets", "Activity"), ("practice", "Practice tests", "Practice Test"), ("surprise", "Surprise tests", "Surprise Test")]
        if request.method == "POST":
            inv, changed = [], 0
            ek = [k for k in request.form.getlist("exam_kinds") if k in ("Practice Test", "Surprise Test", "Homework", "Quiz", "Activity")]
            db.set_setting(g.con, "exam_kinds", ",".join(ek), app.config["DB_PATH"])
            ia = request.form.get("idle_after", "")
            if ia in ("30", "60", "90", "120", "180", "300"): db.set_setting(g.con, "idle_after", ia, app.config["DB_PATH"])
            for k, label, kind in kinds:
                v = request.form.get(f"timer_{k}", "").strip()
                v = "marks" if v == "marks" else ("0" if v in ("0", "none") else (str(int(v)) if whole_number(v) and 0 < int(v) <= 300 else None))
                if v is None: flash(f"{label}: use minutes from 1 to 300, 'marks' or 'none'.", "error"); continue
                old = g.settings.get(f"timer_{k}") or h["TIMER_DEFAULTS"][k]
                if v != old:
                    inv.append({"sql": "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", "params": [f"timer_{k}", old]})
                    h["setv"](f"timer_{k}", v); changed += 1
                from . import scheduling as _sch
                _in_use = _sch.in_use_ids(g.con)
                if request.form.get(f"apply_{k}"):
                    inv += journal.values(g.con, "assessments", "time_limit", "kind = ? AND generated = 0", (kind,))
                    for x in g.con.execute("SELECT id, total_marks FROM assessments WHERE kind = ? AND generated = 0", (kind,)).fetchall():
                        if x["id"] in _in_use: continue                 # tests that are scheduled, being worked on or waiting for evaluation keep their timer
                        nq = g.con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (x["id"],)).fetchone()[0]
                        g.con.execute("UPDATE assessments SET time_limit = ? WHERE id = ?", ((max(5, round((x["total_marks"] or 0) + nq * 0.25)) if v == "marks" else (int(v) or None)), x["id"]))
                    changed += 1
            if changed: J("Changed default timers", inv); log("Changed default timers", ", ".join(f"{k}={request.form.get('timer_' + k)}" for k, _, _ in kinds)); flash("Timers saved. Tests already started keep the timer they started with.", "ok")
            return redirect(url_for("parent_timers"))
        cur = {k: (g.settings.get(f"timer_{k}") or h["TIMER_DEFAULTS"][k]) for k, _, _ in kinds}
        return render_template("parent_timers.html", kinds=kinds, cur=cur, defaults=h["TIMER_DEFAULTS"])

    @app.route("/parent/marking")
    @login_required("parent")
    def parent_marking():
        """Marking with Claude in one place: download the handed-in work as one Excel file, then upload the marked file back."""
        ids = h["kid_ids"]()
        rows = g.con.execute(f"SELECT t.*, x.code, x.title, x.kind, s.name AS subject, u.name AS student FROM attempts t JOIN assessments x ON x.id = t.assessment_id "
                             f"JOIN subjects s ON s.id = x.subject_id JOIN users u ON u.id = t.student_id WHERE t.student_id IN ({','.join(str(int(i)) for i in ids) or '-1'}) "
                             "AND t.status IN ('submitted', 'evaluated') ORDER BY t.status = 'evaluated', COALESCE(t.submitted_at, t.started_at) DESC LIMIT 300").fetchall()
        return render_template("parent_marking.html", waiting=[r for r in rows if r["status"] == "submitted"], done=[r for r in rows if r["status"] == "evaluated"][:40])

    def offsite_switch_on(x):
        """After a destination's details are saved: switched on if it's now fully set up. Returns what it still needs (empty when on)."""
        from . import offsite as _off
        st = db.get_settings(g.con, DB_PATH_)
        _off.adopt_legacy(g.con, st, DB_PATH_); st = db.get_settings(g.con, DB_PATH_)
        need = _off.missing(st, x)
        if not need: h["setv"](f"offsite_on_{x}", "1")
        g.settings = db.get_settings(g.con, DB_PATH_)
        return need

    def offsite_saved(x, label):
        from . import offsite as _off
        need = offsite_switch_on(x)
        if need: flash(f"Saved. {label} isn't switched on yet: it still needs {_off.and_list(need)}.", "ok")
        else: flash(f"Saved. {label} is set up and switched on in Destinations and schedule. Press 'Back up off-site now' to test it.", "ok")

    DB_PATH_ = app.config["DB_PATH"]

    @app.route("/admin/offsite/onedrive", methods=["POST"])
    @login_required("admin")
    def admin_offsite_onedrive():
        """OneDrive by Microsoft Graph: the app's client ID, the account type, the folder, then a one-time device sign-in."""
        from . import offsite as _off
        f = request.form; act = f.get("act", "save"); st = g.settings

        def od_error(label, e, plain=None):
            """Recorded in the Error log, and kept on the OneDrive panel (secrets removed) until a sign-in works or an admin dismisses it."""
            told = app.config["FAILED"](label, e, plain, service="Microsoft")[0]
            from .friendly import details
            _v36.set_provider_error(g.con, DB_PATH_, "onedrive", told, details(e), _v36.provider_secrets(db.get_settings(g.con, DB_PATH_), "onedrive"))
        if act == "save":
            cid = f.get("client_id", "").strip(); ten = f.get("tenant") if f.get("tenant") in ("consumers", "organizations", "common") else "consumers"
            if not re.fullmatch(r"[0-9a-fA-F-]{36}", cid): flash("The Application (client) ID looks like 12345678-abcd-1234-abcd-1234567890ab. Copy it from the app's Overview page in Microsoft Entra.", "error")
            else:
                if st.get("offsite_onedrive_refresh") and (cid != st.get("offsite_onedrive_client_id") or ten != (st.get("offsite_onedrive_tenant") or "consumers")):
                    for k in ("offsite_onedrive_refresh", "offsite_onedrive_device", "offsite_onedrive_code", "offsite_onedrive_uri"): h["setv"](k, "")
                    h["setv"]("offsite_on_onedrive", "0"); flash("The app or account type changed, so the old Microsoft sign-in was removed and OneDrive was switched off.", "ok")
                h["setv"]("offsite_onedrive_client_id", cid); h["setv"]("offsite_onedrive_tenant", ten); h["setv"]("offsite_onedrive_folder", f.get("folder", "").strip().strip("/") or "StudentDesk backups")
                log("Set OneDrive for off-site backups", cid[:8] + "...")
                if not db.get_settings(g.con, DB_PATH_).get("offsite_onedrive_refresh"): flash("Saved. Now press Sign in to Microsoft.", "ok")
                else: offsite_saved("onedrive", "OneDrive")
        elif act == "connect":
            if not st.get("offsite_onedrive_client_id"): flash("Save the Application (client) ID first, then press Sign in to Microsoft.", "error")
            else:
                try:
                    r = _off.onedrive_start(st["offsite_onedrive_client_id"], st.get("offsite_onedrive_tenant"))
                    h["setv"]("offsite_onedrive_device", r["device_code"]); h["setv"]("offsite_onedrive_code", r["user_code"]); h["setv"]("offsite_onedrive_uri", r.get("verification_uri", "https://microsoft.com/devicelogin"))
                    flash(f"Go to {r.get('verification_uri', 'https://microsoft.com/devicelogin')}, enter the code {r['user_code']} and sign in, then press 'I've signed in'.", "ok")
                except Exception as e: od_error("OneDrive sign-in couldn't start", e)
        elif act == "poll":
            try:
                tok = _off.onedrive_poll(st.get("offsite_onedrive_client_id", ""), st.get("offsite_onedrive_device", ""), st.get("offsite_onedrive_tenant"))
                if tok is None: flash("Microsoft is still waiting for you to sign in with the code. Finish on the Microsoft page, then press 'I've signed in' again.", "error")
                else:
                    h["setv"]("offsite_onedrive_refresh", tok)
                    for k in ("offsite_onedrive_device", "offsite_onedrive_code", "offsite_onedrive_uri"): h["setv"](k, "")
                    offsite_switch_on("onedrive"); _v36.clear_provider_error(g.con, DB_PATH_, "onedrive"); log("Connected OneDrive for off-site backups", "")
                    flash("OneDrive is signed in and switched on in Destinations and schedule. Press 'Back up off-site now' to test it.", "ok")
            except Exception as e:
                for k in ("offsite_onedrive_device", "offsite_onedrive_code", "offsite_onedrive_uri"): h["setv"](k, "")
                od_error("OneDrive sign-in didn't finish", e)
        elif act == "disconnect":
            gone = _v36.reset_provider(g.con, DB_PATH_, "onedrive")
            log("Removed OneDrive from off-site backups", f"{len(gone)} setting(s) cleared"); flash("OneDrive is signed out, switched off and its settings are cleared.", "ok")
        return redirect(url_for("admin_offsite") + "#onedrive")

    @app.route("/admin/offsite/plan", methods=["POST"])
    @login_required("admin")
    def admin_offsite_plan():
        """Which off-site destinations are on (several at once), each one's optional passphrase, and how often backups run and how long they're kept."""
        from . import offsite as _off
        f = request.form
        try: nums = {k: int(f.get(k) or d_) for k, d_ in (("backup_every_days", 1), ("backup_keep_days", 90), ("offsite_every_days", 1), ("offsite_keep_days", 182))}
        except ValueError: nums = None
        if not nums or not all(1 <= v <= 3650 for v in nums.values()) or nums["backup_keep_days"] < nums["backup_every_days"] or nums["offsite_keep_days"] < nums["offsite_every_days"]:
            flash("Nothing was saved: use whole numbers of days from 1 to 3650, and keep backups at least as long as the time between them (for example every 1 day, kept 90 days).", "error"); return redirect(url_for("admin_offsite") + "#plan")
        bd = (f.get("backup_dir") or "").strip()
        if bd:
            try:
                if not os.path.isabs(bd): raise ValueError()
                os.makedirs(bd, exist_ok=True); open(os.path.join(bd, ".write-test"), "w").close(); os.remove(os.path.join(bd, ".write-test"))
            except Exception: flash("Nothing was saved: the backup folder must be a full Windows path the portal can write to, such as D:\\StudentDesk backups.", "error"); return redirect(url_for("admin_offsite") + "#plan")
        if "offsite_at" in f and not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", f.get("offsite_at", "") or ""):
            flash("Nothing was saved: give the time of day as hours and minutes, such as 02:00.", "error"); return redirect(url_for("admin_offsite") + "#plan")
        st = db.get_settings(g.con, DB_PATH_); _off.adopt_legacy(g.con, st, DB_PATH_); st = db.get_settings(g.con, DB_PATH_)
        problems_ = []; passes = {}
        for x in _off.DESTS:
            p1, p2 = f.get(f"pass_{x}") or "", f.get(f"pass2_{x}") or ""
            if f.get(f"clear_pass_{x}"): passes[x] = ""
            elif p1 or p2:
                if len(p1) < 12: problems_.append(f"{_off.DEST_NAMES[x]}'s new passphrase wasn't saved: use at least 12 characters.")
                elif p1 != p2: problems_.append(f"{_off.DEST_NAMES[x]}'s new passphrase wasn't saved: the two boxes don't match. Type it twice, exactly the same.")
                else: passes[x] = p1
        if "backup_dir" in f: h["setv"]("backup_dir", bd)
        if f.get("offsite_at"): h["setv"]("offsite_time", f["offsite_at"])
        for k, v in nums.items(): h["setv"](k, str(v))
        for x, v in passes.items(): h["setv"](f"offsite_pass_{x}", v)
        if "require_encryption" in f or "require_encryption_shown" in f:              # 38.0 (D38-15): on unless an admin switches it off, with a warning
            req = "1" if f.get("require_encryption") else "0"
            if req != (st.get("offsite_require_encryption") or "1"):
                h["setv"]("offsite_require_encryption", req); h["audit_event"]("security", "Off-site encryption rule " + ("switched on" if req == "1" else "switched off"))
                if req == "0": h["alert"]("security_change", "unencrypted off-site copies allowed", f"{g.user['username']} allowed off-site backup copies without a passphrase.")
        st = db.get_settings(g.con, DB_PATH_)                                        # the passphrases just saved count when deciding what can be switched on
        on, refused, cleared = [], [], []
        for x in _off.DESTS:
            want = bool(f.get(f"on_{x}"))
            if not want and st.get(f"offsite_on_{x}") == "1":            # unticked: switched off AND everything it stored is removed (no secret is kept)
                _v36.reset_provider(g.con, DB_PATH_, x); cleared.append(_off.DEST_NAMES[x]); continue
            if x not in _off.SHOWN and st.get(f"offsite_on_{x}") != "1": want = False          # the old folder destination can be switched off, never back on
            if want and not _off.ready(st, x): refused.append(f"{_off.DEST_NAMES[x]} can't be switched on yet: it needs {_off.and_list(_off.missing(st, x))}. Set it up in its own section first."); want = False
            h["setv"](f"offsite_on_{x}", "1" if want else "0")
            if want: on.append(_off.DEST_NAMES[x])
        h["setv"]("offsite_mode", "multi")
        log("Changed the backup plan", (", ".join(on) or "this laptop only") + f"; {nums}")
        for m in refused + problems_: flash(m, "error")
        if cleared: flash(f"{_off.and_list(cleared)} {'was' if len(cleared) == 1 else 'were'} switched off and {'its' if len(cleared) == 1 else 'their'} settings, secrets and sign-ins were removed. Set {'it' if len(cleared) == 1 else 'them'} up again to use {'it' if len(cleared) == 1 else 'them'}.", "ok")
        flash("Saved. Backups: on this laptop every " + str(nums["backup_every_days"]) + " day(s), kept " + str(nums["backup_keep_days"]) + " days" +
              (("; off-site to " + _off.and_list(on) + " every " + str(nums["offsite_every_days"]) + " day(s), kept " + str(nums["offsite_keep_days"]) + " days.") if on else "; no off-site destination is switched on, so backups stay on this laptop."), "ok")
        return redirect(url_for("admin_offsite") + "#plan")

    @app.after_request
    def tell_account_change(resp):
        """Admins (and parents for their children) changing an account: the person is told by email and by their text channel. Never a password."""
        try:
            if request.method != "POST" or request.endpoint not in ("admin_users", "parent_students") or g.get("user") is None: return resp
            act = request.form.get("act")
            what = {"create": "Your Student Desk account has been created", "details": "Your Student Desk account details were changed", "username": "Your Student Desk username was changed",
                    "type": "Your Student Desk account type was changed", "toggle": "Your Student Desk account was switched on or off", "unlock": "Your Student Desk account was unlocked",
                    "update": "Your Student Desk account details were changed", "year": "Your school year in Student Desk was changed"}
            if request.endpoint == "parent_students": what["reset"] = "Your Student Desk password was changed"
            if act not in what or g.settings.get("notify_account_changes", "1") != "1" or resp.status_code not in (200, 302): return resp
            fl = session.get("_flashes") or []
            if fl and fl[-1][0] == "error": return resp
            if act == "reset" and g.get("pw_link_sent"): return resp      # version 37: they already have one email (the link and one-time code); no second one
            row = (g.con.execute("SELECT * FROM users WHERE username = ?", (request.form.get("username", "").strip().lower(),)).fetchone() if act == "create"
                   else g.con.execute("SELECT * FROM users WHERE id = ?", (request.form.get("uid", type=int) or request.form.get("sid", type=int) or 0,)).fetchone())
            if not row: return resp
            text = f"Hello {row['name']},\n\n{what[act]} by {g.user['name']}" + (f". Your username is {row['username']}" if act in ("create", "username") else "") + ".\nIf you didn't expect this, tell a parent or the admin."
            if (row["email"] or "").strip() and mailer.configured(g.settings): mailer.send_in_background(g.settings, row["email"], what[act], text)
            from . import channels as _ch
            if row["otp_channel"] and row["otp_target"] and _ch.code_route_ok(g.settings, row["otp_channel"]):
                import threading as _th
                st_, ch_, tg_ = dict(g.settings), row["otp_channel"], _ch.open_target(g.con, row)
                _th.Thread(target=lambda: otp.send(st_, ch_, tg_, f"Student Desk: {what[act]} by {g.user['name'] if False else 'an adult'}.", what[act]), daemon=True).start()
            AUD.write(category="account", action="Told the person about an account change", user=g.user["username"] if isinstance(g.user["username"], str) else "", detail=f"{act} {row['username']}")
        except Exception: pass
        return resp

    @app.route("/admin/offsite/box", methods=["POST"])
    @login_required("admin")
    def admin_offsite_box():
        """Box (Server-to-Server, Client Credentials Grant): Client ID, Client Secret (encrypted), Enterprise ID and the folder ID."""
        f = request.form; folder = f.get("folder_id", "").strip(); eid = f.get("enterprise_id", "").strip(); cid = f.get("client_id", "").strip()
        need = [n for n, ok in (("the Client ID", cid), ("the Client Secret", f.get("client_secret", "").strip() or g.settings.get("offsite_box_client_secret")),
                                ("the Enterprise ID (a number)", whole_number(eid) or whole_number(f.get("user_id", "").strip())), ("the Box folder ID (a number)", whole_number(folder))) if not ok]
        if need:
            from . import offsite as _off
            flash(f"Nothing was saved: Box needs {_off.and_list(need)}. The folder ID is the number at the end of the folder's web address in Box.", "error"); return redirect(url_for("admin_offsite") + "#box")
        for k, v in (("offsite_box_client_id", cid), ("offsite_box_enterprise_id", eid), ("offsite_box_user_id", f.get("user_id", "").strip()), ("offsite_box_folder_id", folder)):
            h["setv"](k, v)
        if f.get("client_secret", "").strip(): h["setv"]("offsite_box_client_secret", f["client_secret"].strip())
        log("Set Box for off-site backups", f"folder {folder}")
        offsite_saved("box", "Box")
        return redirect(url_for("admin_offsite") + "#box")

    @app.route("/admin/offsite/remote", methods=["POST"])
    @login_required("admin")
    def admin_offsite_remote():
        """A NAS or server reached by SFTP or FTP: host, port, username, password (stored encrypted) and folder."""
        f = request.form; kind = f.get("kind") if f.get("kind") in ("sftp", "ftp") else "sftp"
        host = f.get("host", "").strip(); port_txt = f.get("port", "").strip(); port = int(port_txt) if whole_number(port_txt) else (22 if kind == "sftp" else 21) if not port_txt else -1
        need = [n for n, ok in (("the server name or address (letters, numbers, dots and dashes only)", re.fullmatch(r"[A-Za-z0-9.\-]+", host or "-") and host),
                                ("a port from 1 to 65535", 0 < port < 65536), ("the username", f.get("user", "").strip()),
                                ("the password", f.get("password") or g.settings.get("offsite_remote_password"))) if not ok]
        if need:
            from . import offsite as _off
            flash(f"Nothing was saved: the SFTP/FTP server needs {_off.and_list(need)}.", "error"); return redirect(url_for("admin_offsite") + "#sftp")
        for k, v in (("offsite_remote_kind", kind), ("offsite_remote_host", host), ("offsite_remote_port", str(port)), ("offsite_remote_user", f.get("user", "").strip()),
                     ("offsite_remote_dir", f.get("folder", "").strip() or "/StudentDesk"), ("offsite_ftp_tls", "1" if f.get("tls") and kind == "ftp" else "0")):
            h["setv"](k, v)
        if f.get("password"): h["setv"]("offsite_remote_password", f["password"])
        if f.get("forget_hostkey") or host != (g.settings.get("offsite_remote_host") or "") or str(port) != (g.settings.get("offsite_remote_port") or ""):
            if g.settings.get("offsite_sftp_hostkey"): h["audit_event"]("security", "SFTP server identity forgotten", f"{host}:{port}")
            h["setv"]("offsite_sftp_hostkey", "")                                     # V38-B9: a new server (or a reinstalled one) is remembered afresh
        log("Set an SFTP/FTP server for off-site backups", f"{kind}://{host}:{port}")
        offsite_saved("remote", f"The {kind.upper()} server {host}:{port}")
        return redirect(url_for("admin_offsite") + "#sftp")

    @app.route("/admin/offsite/smb", methods=["POST"])
    @login_required("admin")
    def admin_offsite_smb():
        """Home NAS over SMB: the share address, username and password (stored encrypted)."""
        from . import offsite as _off
        f = request.form; path = f.get("smb_path", "").strip()
        need = [n for n, ok in (("the NAS folder address, written like //nas/share/StudentDesk", _off.smb_ok(path)), ("the NAS username", f.get("smb_user", "").strip()),
                                ("the NAS password", f.get("smb_password") or g.settings.get("offsite_smb_password"))) if not ok]
        if need: flash(f"Nothing was saved: the NAS (SMB) needs {_off.and_list(need)}.", "error")
        else:
            h["setv"]("offsite_smb_path", path); h["setv"]("offsite_smb_user", f.get("smb_user", "").strip())
            if f.get("smb_password"): h["setv"]("offsite_smb_password", f["smb_password"])
            log("Set the NAS (SMB) for off-site backups", path); offsite_saved("smb", "The NAS (SMB)")
        return redirect(url_for("admin_offsite") + "#smb")

    @app.route("/admin/versions", methods=["GET", "POST"])
    @login_required("audit")
    def admin_versions():
        base_of = lambda c: re.sub(r" \(replaced [^)]*\)$", "", c or "")
        if request.method == "POST":
            if "admin" not in caps(g.user): abort(403)
            v = g.con.execute("SELECT * FROM assessments WHERE id = ? AND generated = 0", (request.form.get("aid", type=int),)).fetchone() or abort(404)
            base = base_of(v["code"])
            def swap():
                inv = journal.snapshot(g.con, "assessments", "subject_id = ? AND generated = 0 AND (code = ? OR code LIKE ?)", (v["subject_id"], base, base + " (replaced %"), existing=True)
                for cur in g.con.execute("SELECT id FROM assessments WHERE subject_id = ? AND code = ? AND active = 1 AND id != ?", (v["subject_id"], base, v["id"])).fetchall():
                    g.con.execute("UPDATE assessments SET active = 0, code = ? WHERE id = ?", (f"{base} (replaced {db.now()[:16]}, version restore)", cur["id"]))
                g.con.execute("UPDATE assessments SET active = 1, code = ? WHERE id = ?", (base, v["id"]))
                J(f"Restored an earlier version of {base}", inv)
            _, probs = guarded("Question version restore", swap)
            if probs: flash(" ".join(probs), "error")
            else:
                log("Restored an earlier question version", f"{base}: version {v['uid']}")
                db.notify(g.con, f"{g.user['name']} restored an earlier version of {base} (version {v['uid']}). Earlier results are unchanged.", "/admin/versions", audience="admin")
                flash(f"{base} now uses the version from {(v['created_at'] or '')[:16]}. The newer version is kept and can be restored the same way; results are unchanged.", "ok")
            return redirect(url_for("admin_versions"))
        fam = {}
        for x in g.con.execute("SELECT x.*, s.name AS subject, s.year, (SELECT COUNT(*) FROM questions q WHERE q.assessment_id = x.id) AS nq, "
                               "(SELECT COUNT(*) FROM attempts t WHERE t.assessment_id = x.id) AS na FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.generated = 0 ORDER BY x.id"):
            fam.setdefault((x["year"], x["subject"], base_of(x["code"])), []).append(x)
        fam = {k: v for k, v in fam.items() if len(v) > 1}
        return render_template("admin_versions.html", fam=fam, snaps=versions.list_snapshots(app.config["PATHS"]["data"]), read_only="admin" not in caps(g.user))

    ERR_FIELDS = ("title", "shown", ("technical", lambda e: __import__("studyportal.problems", fromlist=["summary"]).summary(e.get("technical"), 400)), "path", "area", "user", "role", "code",
                  ("kind", lambda e: __import__("studyportal.problems", fromlist=["KINDS"]).KINDS.get(e.get("kind"), ("", e.get("kind")))[1]), "id", "ip")
    DAY = re.compile(r"\d{4}-\d{2}-\d{2}")

    def error_rows(a, open_only=False, for_batch=False):
        """The error-log entries for these filters (dates, account, type, code, review status, words), newest first, and a description of the scope.
        With no filter at all, a batch works on the review queue: serious entries from the last 7 days that are still open."""
        from . import problems
        data = app.config["PATHS"]["data"]; today = timekeeper.today()
        filtered = any(a.get(k) for k in ("from", "to", "user", "kind", "code", "q", "status"))
        rv = _v36.reviews(g.con); st = problems.states(data)
        if a.get("scope") == "queue" or (for_batch and not filtered):
            d1 = (today - datetime.timedelta(days=7)).isoformat(); d2 = today.isoformat()
            rows = _v36.flagged(problems.search(data, d1, d2, kinds=problems.SERIOUS, limit=100000), rv, st)
            rows = _v36.sql_filter(rows, a.get("q", ""), ERR_FIELDS)
            return rows, {"scope": "review queue (serious, open, last 7 days)", "from": d1, "to": d2, **({"q": a.get("q")} if a.get("q") else {})}
        d1 = a.get("from") if DAY.fullmatch(a.get("from") or "") else (today - datetime.timedelta(days=30)).isoformat()
        d2 = a.get("to") if DAY.fullmatch(a.get("to") or "") else today.isoformat()
        kind = (a.get("kind") or "")[:20]; kinds = problems.SERIOUS if kind == "serious" else None
        rows = problems.search(data, d1, d2, (a.get("user") or "")[:80], "" if kind == "serious" else kind, (a.get("code") or "")[:40], "", kinds=kinds, limit=100000)
        status = "open" if open_only else (a.get("status") if a.get("status") in ("open", "resolved") else "")
        if status: rows = [e for e in rows if _v36.entry_status(e, rv, st) == status]
        rows = _v36.sql_filter(rows, a.get("q", ""), ERR_FIELDS)
        return rows, {"scope": "filters", "from": d1, "to": d2, **{k: a.get(k) for k in ("user", "kind", "code", "q") if a.get(k)}, **({"status": status} if status else {})}

    app.config["ERROR_ROWS"] = error_rows

    @app.route("/admin/errors")
    @login_required("audit")
    def admin_errors():
        from . import problems
        data = app.config["PATHS"]["data"]; a = request.args; pick = a.get("f", "")
        entry = problems.get(data, pick) if pick else None
        if pick and entry is None: flash("That entry isn't in the error log any more: entries are deleted automatically after the number of days set on Security.", "error")
        rows, scope = error_rows(a); d1, d2 = scope["from"], scope["to"]
        every = problems.search(data, d1, d2, limit=20000)
        users = sorted({e.get("user", "") for e in every if e.get("user")})
        counts = {k: sum(1 for e in every if e.get("kind") == k) for k in problems.KINDS}; counts["serious"] = counts["system"] + counts["operation"]
        view = "grouped" if a.get("view") == "grouped" else "list"; st = problems.states(data); rv = _v36.reviews(g.con)
        for e in rows: e["review"] = _v36.entry_status(e, rv, st); e["reviewed"] = rv.get(e["id"])
        groups = problems.grouped(rows, st) if view == "grouped" else []
        for x in groups:
            mine = [e for e in rows if e["code"] == x["code"]]; x["open"] = sum(1 for e in mine if e["review"] == "open")
            if (st.get(x["code"]) or {}).get("state") == "acknowledged": x["state"] = "acknowledged"
            elif not x["open"]: x["state"] = "resolved"
            else: x["state"] = "back" if any(e["review"] == "resolved" for e in mine) else "new"
        batch_n = len(error_rows(a, open_only=True, for_batch=True)[0])
        queue_n = problems.open_count(data, (timekeeper.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d"), g.con)
        return render_template("admin_errors.html", rows=rows, entry=entry, f=a, d1=d1, d2=d2, users=users, kinds=problems.KINDS, keep=problems.keep_days(g.settings), tab="errors", log_status=problems.status(data),
                               counts=counts, total=len(every), view=view, groups=groups, batch_n=batch_n, queue_n=queue_n, scope=scope,
                               filtered=any(a.get(k) for k in ("from", "to", "user", "kind", "code", "q", "status", "scope")))

    @app.route("/admin/errors/test", methods=["POST"])
    @login_required("admin")
    def admin_errors_test():
        """Writes a harmless test entry, so an admin can see for themselves that the error log works."""
        eid = app.config["RECORD"]("input", f"Test entry made by {g.user['username']}", shown="(a test entry: nobody saw an error)", code="IN-TEST",
                                   technical="Made with 'Add a test entry' on the Error log page, to check the error log is being written.")
        flash("Test entry added: it's at the top of the list." if eid else "The test entry couldn't be written: see the status line for why.", "ok" if eid else "error")
        return redirect(url_for("admin_errors"))

    @app.route("/admin/errors/download")
    @login_required("audit")
    def admin_errors_download():
        from . import problems
        a = request.args; rows, scope = error_rows(a); d1, d2 = scope["from"], scope["to"]
        AUDIT_ = app.config["AUDIT"]; AUDIT_.write(category="audit", action="Downloaded the error log", user=g.user["username"], detail=f"{len(rows)} entries, {d1} to {d2}")
        return send_file(io.BytesIO(problems.csv_bytes(rows)), as_attachment=True, download_name=f"error-log-{d1 or 'all'}-to-{d2 or 'now'}.csv", mimetype="text/csv")


def register_v16(app, h):
    """Version 16: the Settings hub (gear icon), each person's own email account, and per-family Claude keys."""
    import re as _re
    from flask import g, request, render_template, redirect, url_for, flash, abort
    from . import db, secure, mailer
    login_required, log, caps = h["login_required"], h["log"], h["caps"]
    DATA = app.config["PATHS"]["data"]

    @app.route("/settings")
    @login_required()
    def settings_hub():
        return render_template("settings_hub.html")

    def target_user(cap_needed="admin"):
        """Whose settings: your own, or someone else's chosen with ?user=. Whether that's allowed is decided by each page (see v36.email_access).
        An unknown account is refused like a forbidden one, so account numbers can't be discovered."""
        uid = request.values.get("user", type=int)
        if not uid or uid == g.user["id"]: return g.user, False
        t = g.con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if t is None or t["role"] == "god": h["audit_event"]("security", "Refused: someone else's settings", str(uid), 403); abort(403)
        return t, True

    def mail_people():
        """The accounts this person may open on My email account: never another admin's."""
        out = []
        for r in g.con.execute("SELECT * FROM users WHERE active = 1 AND role IN ('admin', 'parent', 'student') AND id != ? ORDER BY role, name", (g.user["id"],)).fetchall():
            acc = _v36.email_access(g.con, g.user, caps(g.user), r)
            if acc["view"]: out.append({"id": r["id"], "name": r["name"], "username": r["username"], "role": r["role"], "acc": acc,
                                        "has": g.con.execute("SELECT 1 FROM user_mail WHERE user_id = ?", (r["id"],)).fetchone() is not None})
        return out

    def tell_parents_of_child_change(child, fields):
        """A child changed their own email settings: every linked parent with an email address is told which fields changed (never any value)."""
        from . import mailer as _m
        to = [r["email"] for r in g.con.execute("SELECT u.email FROM users u JOIN parent_links l ON l.parent_id = u.id WHERE l.student_id = ? AND u.active = 1 AND COALESCE(u.email, '') != ''", (child["id"],))]
        if not to: return 0
        if not _m.configured(g.settings): h["audit_event"]("email", "Parents not told about a child's email change: the portal's email isn't set up", child["username"]); return 0
        body = (f"Hello,\n\n{child['name']} changed their email settings in {g.settings.get('portal_name', 'Student Desk')} on {db.now()[:16]}.\n"
                f"What changed: {', '.join(fields)}.\n\nFor safety this email never contains passwords or other values. If this wasn't expected, check with {child['name']}.")
        for addr in sorted(set(to)): _m.send_in_background(g.settings, addr, f"{child['name']} changed their email settings", body)
        h["audit_event"]("email", "Told parents about a child's email change", f"{child['username']}: {', '.join(fields)} -> {len(set(to))} parent(s)")
        return len(set(to))

    @app.route("/settings/email", methods=["GET", "POST"])
    @login_required()
    def settings_email():
        if g.user["role"] == "god": flash("God mode has no account of its own.", "error"); return redirect(url_for("settings_hub"))
        t, other = target_user()
        acc = _v36.email_access(g.con, g.user, caps(g.user), t)
        if not acc["view"]:
            h["audit_event"]("security", "Refused: someone else's email settings", f"{t['username']} ({t['role']})", 403); abort(403)
        if request.method == "POST":
            f = request.form; act = f.get("act"); pw = f.get("password", "")
            old = g.con.execute("SELECT * FROM user_mail WHERE user_id = ?", (t["id"],)).fetchone()
            changed = []
            if act == "remove":
                if not acc["secret"]: h["audit_event"]("security", "Refused: removing someone else's email password", t["username"], 403); abort(403)
                if old: g.con.execute("DELETE FROM user_mail WHERE user_id = ?", (t["id"],)); changed = ["mailbox removed (address, server, port, security, sender name, app password)"]
                log("Removed an email account", t["username"]); flash("Removed. This mailbox and its password were deleted.", "ok")
            elif act == "save":
                if not acc["settings"]: abort(403)
                if pw and not acc["secret"]:
                    h["audit_event"]("security", "Refused: setting someone else's email password", f"{t['username']} ({t['role']})", 403); abort(403)
                host = f.get("host", "").strip().lower() or "smtp.gmail.com"; user = f.get("username", "").strip()
                port = f.get("port", type=int) or 587; sec = f.get("security") if f.get("security") in ("starttls", "ssl", "none") else "starttls"
                from_name = _re.sub(r"[\r\n<>\"]", "", f.get("from_name", "")).strip()[:80]
                if not (0 < port < 65536): flash("The port must be a number from 1 to 65535.", "error"); return redirect(request.url)
                if not _v36.security_ok(sec, host): flash("Choose SSL/TLS or STARTTLS. No encryption is only allowed for a mail relay on this laptop.", "error"); return redirect(request.url)
                if not _re.fullmatch(r"[a-z0-9.-]{1,253}", host): flash("The mail server is a name like smtp.gmail.com.", "error"); return redirect(request.url)
                if _re.search(r"(^|\.)(gmail|googlemail)\.com$", host) and pw:
                    pw = _re.sub(r"\s", "", pw)
                    if not _re.fullmatch(r"[a-z]{16}", pw): flash("Gmail needs a Google App Password: 16 letters, made at myaccount.google.com/apppasswords (2-Step Verification must be on). Your normal Gmail password won't work.", "error"); return redirect(request.url)
                if not _re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", user): flash("Enter the full email address of the mailbox.", "error"); return redirect(request.url)
                if acc["secret"] and not pw and not (old and old["password"]): flash("Enter the App Password.", "error"); return redirect(request.url)
                enc = secure.protect(pw, DATA) if pw else (old["password"] if old else "")          # an empty password box keeps the saved secret
                for k, v, label in (("host", host, "mail server"), ("port", port, "port"), ("security", sec, "security"), ("username", user, "mailbox address"), ("from_name", from_name, "sender name")):
                    if not old or str(old[k] if k in old.keys() else "") != str(v): changed.append(label)
                if pw: changed.append("app password")
                g.con.execute("INSERT INTO user_mail(user_id, host, port, security, username, password, updated_at, set_by, from_name, secret_updated_at) VALUES (?,?,?,?,?,?,?,?,?,?) "
                              "ON CONFLICT(user_id) DO UPDATE SET host = excluded.host, port = excluded.port, security = excluded.security, username = excluded.username, "
                              "password = excluded.password, updated_at = excluded.updated_at, set_by = excluded.set_by, from_name = excluded.from_name, "
                              "secret_updated_at = COALESCE(excluded.secret_updated_at, user_mail.secret_updated_at)",
                              (t["id"], host, port, sec, user, enc, db.now(), g.user["id"], from_name, db.now() if pw else (old["secret_updated_at"] if old else None)))
                log("Saved an email account", f"{t['username']}: " + (", ".join(changed) or "no changes") + (" (by someone else)" if other else ""))
                flash("Saved." + (" The password is stored encrypted and is never shown again." if pw else (" The saved password was kept." if old and old["password"] else "")), "ok")
            elif act == "test":
                if not acc["test"]: h["audit_event"]("security", "Refused: testing someone else's mailbox", t["username"], 403); abort(403)
                if not (old and old["password"]): flash("Save this mailbox and its app password first.", "error")
                else:
                    cfg = dict(g.settings, smtp_host=old["host"], smtp_port=str(old["port"] or 587), smtp_security=old["security"] or "starttls", smtp_user=old["username"], smtp_from=old["username"],
                               smtp_from_name=old["from_name"] or "", smtp_password=secure.reveal(old["password"], DATA), smtp_verify="1", _mail_resolved=True)
                    ok, msg = mailer.send(cfg, t["email"] or old["username"], "Student Desk test email", f"Hello {t['name']},\n\nThis is a test of your own mailbox from Student Desk. Your email settings work.")
                    flash(("Test email sent to " + (t["email"] or old["username"]) + " through this mailbox.") if ok else f"The test email didn't go: {_v36.scrub(msg, [cfg['smtp_password']])}", "ok" if ok else "error")
            else: abort(400)
            g.con.commit()
            if changed: h["audit_event"]("settings", "Changed personal email settings", f"{t['username']}: fields " + ", ".join(changed))
            if changed and t["role"] == "student" and t["id"] == g.user["id"]: tell_parents_of_child_change(t, changed)
            return redirect(url_for("settings_email", user=t["id"]) if other else url_for("settings_email"))
        row = g.con.execute("SELECT user_id, host, port, security, username, from_name, updated_at, secret_updated_at, (COALESCE(password, '') != '') AS has_secret FROM user_mail WHERE user_id = ?", (t["id"],)).fetchone()
        return render_template("settings_email.html", t=t, other=other, row=row, acc=acc, people=mail_people() if not other else [], generic_ok=mailer.configured(g.settings))

    @app.route("/settings/claude", methods=["GET", "POST"])
    @login_required()
    def settings_claude():
        is_parent = g.user["role"] in ("parent", "god") and "viewer" not in caps(g.user)
        is_admin = "admin" in caps(g.user)
        if not (is_parent or is_admin): h["audit_event"]("security", "Refused: Claude keys", "", 403); abort(403)
        if request.method == "POST":
            f = request.form; owner = f.get("owner", type=int) or g.user["id"]; sid = f.get("student", type=int) or None
            if owner != g.user["id"]:
                o = g.con.execute("SELECT * FROM users WHERE id = ? AND role IN ('parent', 'admin')", (owner,)).fetchone()
                if not (is_admin and o) or sid: abort(403)                  # admins set a parent's own key, not per-child keys
            if sid and sid not in {k["id"] for k in h["kid_rows"]()}: abort(403)
            if f.get("act") == "remove":
                g.con.execute("DELETE FROM claude_keys WHERE owner_id = ? AND COALESCE(student_id, 0) = COALESCE(?, 0)", (owner, sid)); log("Removed a Claude key", f"owner {owner}, child {sid or '-'}"); flash("Key removed.", "ok")
            elif f.get("act") == "save":
                k = f.get("key", "").strip()
                if len(k) < 20 or " " in k: flash("That doesn't look like a Claude API key (they start with sk-ant- and are long).", "error")
                else:
                    g.con.execute("INSERT INTO claude_keys(owner_id, student_id, key, updated_at, set_by) VALUES (?,?,?,?,?) ON CONFLICT(owner_id, COALESCE(student_id, 0)) DO UPDATE SET key = excluded.key, updated_at = excluded.updated_at, set_by = excluded.set_by",
                                  (owner, sid, secure.protect(k, DATA), db.now(), g.user["id"]))
                    log("Saved a Claude key", f"owner {owner}, child {sid or '-'}"); flash("Key saved (encrypted; it's never shown again). Only this family's work uses it.", "ok")
            elif f.get("act") == "fallback" and is_admin:
                h["setv"]("claude_shared_fallback", "1" if f.get("on") else "0"); log("Changed shared Claude key use", f.get("on") or "off")
                flash("Saved.", "ok")
            g.con.commit(); return redirect(url_for("settings_claude"))
        def tail(enc):
            try: v = secure.reveal(enc, DATA); return "…" + v[-4:] if v else ""
            except Exception: return "saved"
        mine = {r["student_id"]: tail(r["key"]) for r in g.con.execute("SELECT * FROM claude_keys WHERE owner_id = ?", (g.user["id"],))} if is_parent else {}
        parents = [dict(p, key=tail(p["key"]) if p["key"] else "") for p in g.con.execute("SELECT u.id, u.name, u.username, k.key FROM users u LEFT JOIN claude_keys k ON k.owner_id = u.id AND k.student_id IS NULL WHERE u.role IN ('parent', 'admin') AND u.active = 1 ORDER BY u.role DESC, u.name")] if is_admin else []
        return render_template("settings_claude.html", is_parent=is_parent, is_admin=is_admin, mine=mine, kids=h["kid_rows"]() if is_parent else [], parents=parents)
