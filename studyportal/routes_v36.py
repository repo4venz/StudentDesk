"""Version 36 pages: account activation, forgotten-password reset, resending activation, reviewing error-log entries (one or all),
keeping off-site sign-in errors until dismissed, removing an off-site destination, and 2-step sign-in at home."""
import datetime, json, re, secrets, time
from flask import g, request, session, redirect, url_for, render_template, flash, abort
from .passwords import generate_password_hash
from . import db, security, timekeeper, mailer, problems, offsite
from . import v36 as V


ACCOUNT_OFF = "This account can't be used right now. Please ask a parent or the admin."     # as on /set-password (routes_v37)


def register(app, h):
    login_required, log, audit_event, caps = h["login_required"], h["log"], h["audit_event"], h["caps"]
    DATA = app.config["PATHS"]["data"]; DBP = app.config["DB_PATH"]
    app.jinja_env.globals.update(generic_ready=V.is_generic_email_configured, home_2fa_asks=lambda u: V.asks_at_home(u, g.get("settings") or {}))

    def portal_link(endpoint, **kw):
        """A link for an email: the portal address the admin set, else the address this page was opened at (host names are already checked)."""
        base = (g.settings.get("portal_url") or "").strip().rstrip("/") or request.host_url.rstrip("/")
        return base + url_for(endpoint, **kw)

    def min_len(role): return 10 if g.settings.get("internet_mode", "off") != "off" or role in ("parent", "admin") else 8

    def throttled(user, reason, per_hour=3):
        hour = (timekeeper.now() - datetime.timedelta(hours=1)).isoformat(sep=" ")
        n_user = g.con.execute("SELECT COUNT(*) FROM login_attempts WHERE username = ? AND reason = ? AND ts >= ?", (user["username"], reason, hour)).fetchone()[0] if user else 0
        n_ip = g.con.execute("SELECT COUNT(*) FROM login_attempts WHERE ip = ? AND reason LIKE ? AND ts >= ?", (g.ip, reason.split(" ")[0] + "%", hour)).fetchone()[0]
        return n_user >= per_hour or n_ip >= 20

    def find_account(who):
        who = (who or "").strip().lower()[:120]
        if not who: return None
        rows = g.con.execute("SELECT * FROM users WHERE username = ? OR lower(email) = ?", (who, who)).fetchall()
        exact = [r for r in rows if r["username"] == who]
        return exact[0] if exact else (rows[0] if len(rows) == 1 else None)

    # ------------------------------------------------------------------ activation: sent when an account is created and the portal's email works
    def send_activation(user):
        """Emails an activation link and a one-time code. Returns True if it was handed to the mail server queue."""
        if not (mailer.configured(g.settings) and (user["email"] or "").strip()): return False
        link, code = V.issue_token(g.con, DATA, user["id"], "account_activation", g.ip)
        g.con.execute("UPDATE users SET pending_activation = 1 WHERE id = ?", (user["id"],))
        mailer.send_in_background(g.settings, user["email"], f"Activate your {g.settings.get('portal_name', 'Student Desk')} account",
                                  f"Hello {user['name']},\n\nAn account was made for you on {g.settings.get('portal_name', 'Student Desk')}. Your username is {user['username']}.\n\n"
                                  f"1. Open this link: {portal_link('activate', token=link)}\n2. Type this code: {code}\n3. Choose your own password.\n\n"
                                  f"The link and code work once, for 48 hours. If you didn't expect this email, you can ignore it.")
        g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), user["username"], g.ip, 1, "activation sent"))
        audit_event("account", "Activation email sent", user["username"])
        return True
    app.config["SEND_ACTIVATION"] = send_activation

    @app.route("/activate/<token>", methods=["GET", "POST"])
    def activate(token):
        row = V.find_token(g.con, DATA, "account_activation", link=token)
        setup = session.get("pw_setup")
        if request.method == "POST" and request.form.get("act") == "password":
            # the single-use password set-up that follows a valid link and code: no old password is asked for, once only, for 10 minutes
            if not setup or time.time() - setup.get("t", 0) > 600 or setup.get("token") != V._hash(DATA, "setup", token):
                session.pop("pw_setup", None); flash("This step has expired. Sign in with the password you were given, or ask the admin for a new activation email.", "error")
                return redirect(url_for("login"))
            user = g.con.execute("SELECT * FROM users WHERE id = ?", (setup["uid"],)).fetchone()
            if user is None or not user["active"] or user["blocked"]:      # V38-B26: switched off or blocked since the code was typed
                session.pop("pw_setup", None)
                audit_event("auth", "Activation link refused: account switched off or blocked", "", 403, user=user["username"] if user else "")
                return render_template("activate.html", stage="bad", why=ACCOUNT_OFF, token=token), 403
            f = request.form; probs = security.password_problems(f.get("new", ""), user["username"], min_len(user["role"]))
            if probs: flash("For the new password, please " + "; ".join(probs) + ".", "error")
            elif f.get("new") != f.get("confirm"): flash("The two new passwords don't match.", "error")
            else:
                g.con.execute("UPDATE users SET pw_hash = ?, session_version = COALESCE(session_version, 1) + 1, must_change_pw = 0, pw_random = 0, pw_changed_at = ? WHERE id = ?",
                              (generate_password_hash(f["new"]), db.now(), user["id"]))
                g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user["id"],)); session.pop("pw_setup", None)
                from .routes_v37 import cancel_links; cancel_links(g.con, user["id"])
                audit_event("security", "Password set after activation", "", user=user["username"])
                return render_template("message.html", title="You're all set", text="Your account is active and your password is saved. Sign in with your username and new password.", back=False, link=url_for("login"), link_label="Sign in")
            return render_template("activate.html", stage="password", token=token, min_len=min_len(user["role"]), who=user)
        state = V.token_state(row)
        if state != "ok": return render_template("activate.html", stage="bad", why=V.TOKEN_WORDS.get(state, V.TOKEN_WORDS["missing"]), token=token), 400 if state == "missing" else 200
        user = g.con.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone()
        if user is None or not user["active"] or user["blocked"]:          # V38-B26: the account first, so the code isn't used up and the page says why
            audit_event("auth", "Activation link refused: account switched off or blocked", "", 403, user=user["username"] if user else "")
            return render_template("activate.html", stage="bad", why=ACCOUNT_OFF, token=token), 403
        if request.method == "POST":
            ok, why = V.check_code(g.con, DATA, row, request.form.get("code", ""))
            if ok and user and user["active"] and not user["blocked"]:
                g.con.execute("UPDATE users SET pending_activation = 0, activated_at = ?, must_change_pw = 1 WHERE id = ?", (db.now(), user["id"]))
                session.clear(); session["csrf"] = secrets.token_hex(16)
                session["pw_setup"] = {"uid": user["id"], "t": time.time(), "token": V._hash(DATA, "setup", token)}
                audit_event("account", "Account activated", "", user=user["username"])
                return render_template("activate.html", stage="password", token=token, min_len=min_len(user["role"]), who=user)
            audit_event("auth", "Wrong activation code", why, 401, user=user["username"] if user else "")
            if why != "wrong": return render_template("activate.html", stage="bad", why=V.TOKEN_WORDS.get(why), token=token)
            flash(V.TOKEN_WORDS["wrong"], "error")
        return render_template("activate.html", stage="code", token=token, who=user)

    @app.route("/activate", methods=["GET", "POST"])
    def activate_resend():
        if not mailer.configured(g.settings): return render_template("account_email.html", mode="activate", unavailable=V.CONTACT_ADMIN)
        if request.method == "POST":
            u = find_account(request.form.get("who"))
            if u and u["pending_activation"] and u["active"] and not u["blocked"] and not throttled(u, "activation sent"): send_activation(u)
            else: audit_event("auth", "Activation email asked for (not sent)", (request.form.get("who") or "")[:40])
            return render_template("account_email.html", mode="activate", sent=True)
        return render_template("account_email.html", mode="activate")

    @app.route("/admin/users/<int:uid>/activation", methods=["POST"])
    @login_required("admin")
    def admin_resend_activation(uid):
        u = g.con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if u is None: abort(404)
        if V.is_admin_account(u) and g.user["role"] != "god": abort(403)
        if not u["pending_activation"]: flash(f"{u['username']} is already activated.", "error")
        elif not mailer.configured(g.settings): flash("The portal's email isn't set up, so no activation email can be sent. Set it up on Shared email and Claude, or share a temporary password instead.", "error")
        elif not (u["email"] or "").strip(): flash("This account has no email address.", "error")
        else: send_activation(u); log("Sent a new activation email", u["username"]); flash(f"A new activation email is on its way to {u['email']}. Earlier links no longer work.", "ok")
        return redirect(url_for("admin_users") + f"#u{uid}")

    # ------------------------------------------------------------------ forgotten password: a link and a code by email, then a new password
    NEUTRAL = "If an account matches, we've emailed a link and a 6-digit code to its address. They work once, for 30 minutes. Check your spam folder too."

    @app.route("/forgot", methods=["GET", "POST"])
    def forgot_password():
        if not mailer.configured(g.settings):
            if request.method == "POST": audit_event("auth", "Password reset not sent: the portal's email isn't set up", "", 503)
            return render_template("account_email.html", mode="reset", unavailable=V.CONTACT_ADMIN)
        if request.method == "POST":
            u = find_account(request.form.get("who"))
            usable = u is not None and u["active"] and not u["blocked"] and not u["pending_activation"] and (u["email"] or "").strip() and u["role"] in ("admin", "parent", "student")
            if usable and not throttled(u, "reset sent"):
                link, code = V.issue_token(g.con, DATA, u["id"], "password_reset", g.ip)
                mailer.send_in_background(g.settings, u["email"], f"Reset your {g.settings.get('portal_name', 'Student Desk')} password",
                                          f"Hello {u['name']},\n\nSomeone asked to reset the password for {u['username']}.\n\n1. Open this link: {portal_link('reset_password', token=link)}\n"
                                          f"2. Type this code: {code}\n3. Choose a new password.\n\nThe link and code work once, for 30 minutes. If you didn't ask, ignore this email: your password stays as it is.")
                g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), u["username"], g.ip, 1, "reset sent"))
                audit_event("auth", "Password reset email sent", "", user=u["username"])
            else:
                g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), "", g.ip, 0, "reset asked"))
                audit_event("auth", "Password reset asked for (not sent)", "")
            return render_template("account_email.html", mode="reset", sent=True, neutral=NEUTRAL)       # the same answer whether or not the account exists
        return render_template("account_email.html", mode="reset")

    @app.route("/reset/<token>", methods=["GET", "POST"])
    def reset_password(token):
        row = V.find_token(g.con, DATA, "password_reset", link=token)
        state = V.token_state(row)
        if state != "ok": return render_template("reset.html", stage="bad", why=V.TOKEN_WORDS.get(state, V.TOKEN_WORDS["missing"])), 400 if state == "missing" else 200
        user = g.con.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone()
        if user is None or not user["active"] or user["blocked"]:          # V38-B26: the account first, so the code isn't used up and the page says why
            audit_event("auth", "Password-reset link refused: account switched off or blocked", "", 403, user=user["username"] if user else "")
            return render_template("reset.html", stage="bad", why=ACCOUNT_OFF), 403
        if request.method == "POST":
            f = request.form; probs = security.password_problems(f.get("new", ""), user["username"], min_len(user["role"]))
            if probs: flash("For the new password, please " + "; ".join(probs) + ". Your code wasn't used, so you can try again.", "error")
            elif f.get("new") != f.get("confirm"): flash("The two new passwords don't match. Your code wasn't used, so you can try again.", "error")
            else:
                ok, why = V.check_code(g.con, DATA, row, f.get("code", ""))
                if ok and user["active"] and not user["blocked"]:
                    g.con.execute("UPDATE users SET pw_hash = ?, session_version = COALESCE(session_version, 1) + 1, must_change_pw = 0, pw_random = 0, failed_logins = 0, locked_until = NULL, pw_changed_at = ? WHERE id = ?",
                                  (generate_password_hash(f["new"]), db.now(), user["id"]))
                    g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user["id"],)); session.clear()
                    from .routes_v37 import cancel_links; cancel_links(g.con, user["id"], ("password_set",))     # a link from a password set by an admin or parent can't undo this
                    audit_event("security", "Password reset with an emailed link and code", "other sessions signed out", user=user["username"])
                    mailer.send_in_background(g.settings, user["email"], "Your password was changed", f"Hello {user['name']},\n\nThe password for {user['username']} was just reset with a link and code sent to this address. "
                                              "If this wasn't you, tell the admin straight away.")
                    return render_template("message.html", title="Password changed", text="Your new password is saved and any other devices were signed out. Sign in with it now.", back=False, link=url_for("login"), link_label="Sign in")
                audit_event("auth", "Wrong password-reset code", why, 401, user=user["username"])
                if why != "wrong": return render_template("reset.html", stage="bad", why=V.TOKEN_WORDS.get(why))
                flash(V.TOKEN_WORDS["wrong"], "error")
        return render_template("reset.html", stage="form", min_len=min_len(user["role"]), who=user)

    # ------------------------------------------------------------------ off-site: dismiss a kept sign-in error; remove a destination completely
    @app.route("/admin/offsite/<x>/dismiss-error", methods=["POST"])
    @login_required("admin")
    def admin_offsite_dismiss_error(x):
        if x not in offsite.DESTS: abort(400)
        V.clear_provider_error(g.con, DBP, x); log("Dismissed an off-site sign-in error", offsite.DEST_NAMES[x])
        flash(f"Dismissed. The details stay in the Error log.", "ok"); return redirect(url_for("admin_offsite") + "#" + offsite.SECTION.get(x, "plan"))

    @app.route("/admin/offsite/<x>/remove", methods=["POST"])
    @login_required("admin")
    def admin_offsite_remove(x):
        if x not in offsite.DESTS: abort(400)
        if request.form.get("confirm") != "1": flash("Nothing was removed: tick 'Yes, remove it' first.", "error"); return redirect(url_for("admin_offsite") + "#" + offsite.SECTION.get(x, "plan"))
        gone = V.reset_provider(g.con, DBP, x)
        if x == "gdrive": session.pop("gdrive_device", None)
        audit_event("settings", f"Removed {offsite.DEST_NAMES[x]} from off-site backups", f"{len(gone)} setting(s) cleared: " + ", ".join(sorted(gone))[:300])
        flash(f"{offsite.DEST_NAMES[x]} is switched off and everything it stored (IDs, secrets, sign-ins, folder, passphrase and messages) was removed. Copies already made there are untouched.", "ok")
        return redirect(url_for("admin_offsite") + "#" + offsite.SECTION.get(x, "plan"))

    @login_required("admin")
    def admin_offsite_test_ready():
        """Testing a destination: only one that's switched on and set up; OneDrive and Google Drive keep a failure on their own panel."""
        x = request.form.get("dest", "")
        if x not in offsite.DESTS: abort(400)
        name = offsite.DEST_NAMES[x]
        if not V.is_provider_ready(g.settings, x):
            audit_event("security", "Refused: testing a destination that isn't switched on and set up", x, 400)
            return render_template("message.html", title="That destination can't be used", text=f"{name} isn't switched on and fully set up, so it can't be tested. Set it up on Off-site backups first.", back=True, code=400), 400
        try:
            lst = offsite.copies(g.settings, x, "list", save=lambda v: db.set_setting(g.con, "offsite_onedrive_refresh", v, DBP), pin=lambda v: db.set_setting(g.con, "offsite_sftp_hostkey", v, DBP))
            if x in V.OAUTH_PROVIDERS: V.clear_provider_error(g.con, DBP, x)
            log(f"Tested the connection to {name}", f"{len(lst)} copies"); flash(f"Connected to {name}: the sign-in and folder work ({len(lst)} portal backup{'s' if len(lst) != 1 else ''} there).", "ok")
        except Exception as e:
            told = app.config["FAILED"](f"Testing the connection to {name} failed", e, service=name)[0]
            if x in V.OAUTH_PROVIDERS:
                from .friendly import details
                V.set_provider_error(g.con, DBP, x, told, details(e), V.provider_secrets(g.settings, x))
            else: flash(told, "error")
        return redirect(url_for("admin_offsite") + "#" + offsite.SECTION.get(x, "plan"))
    app.config["OFFSITE_TEST"] = admin_offsite_test_ready                     # the older route (same address) hands over to this one

    # ------------------------------------------------------------------ error log: resolve one entry, or every entry matching the filters
    def back_to_errors(f):
        keep = {k: f.get(k) for k in ("from", "to", "user", "kind", "code", "q", "status", "view", "page", "scope") if f.get(k)}
        return redirect(url_for("admin_errors", **keep))

    @app.route("/admin/errors/<eid>/resolve", methods=["POST"])
    @login_required("admin")
    def admin_error_resolve(eid):
        e = problems.get(DATA, eid)
        if e is None: abort(404)
        V.resolve(g.con, [(e["id"], e.get("code", ""))], g.user["id"] if isinstance(g.user["id"], int) else None, g.user["username"])
        audit_event("audit", "Resolved an error-log entry", f"{e['id']} ({e.get('code', '')})"); flash(f"Resolved {e.get('code', '')} ({e['id']}).", "ok")
        return back_to_errors(request.form)

    @app.route("/admin/errors/resolve-all", methods=["POST"])
    @login_required("admin")
    def admin_errors_resolve_all():
        f = request.form
        rows, scope = h["error_rows"](f, open_only=True)
        if f.get("confirm") != "1" or str(len(rows)) != (f.get("expected") or ""):
            # first press (or the list changed since): show exactly how many entries would be resolved, and ask again
            return render_template("confirm_resolve.html", n=len(rows), scope=scope, f={k: v for k, v in f.items() if k not in ("csrf", "confirm", "expected")},
                                   changed=f.get("confirm") == "1")
        n = V.resolve(g.con, [(e["id"], e.get("code", "")) for e in rows], g.user["id"] if isinstance(g.user["id"], int) else None, g.user["username"])
        audit_event("audit", "Resolved error-log entries in a batch", json.dumps({"actor_id": g.user["id"], "actor": g.user["username"], "count": n, "scope": scope}, ensure_ascii=False)[:480])
        flash(f"Resolved {n} {'entry' if n == 1 else 'entries'}.", "ok")
        return back_to_errors(f)

    # ------------------------------------------------------------------ 2-step sign-in at home: each person, or everyone at once
    @app.route("/admin/users/<int:uid>/mfa-home", methods=["POST"])
    @login_required("admin")
    def admin_mfa_home(uid):
        u = g.con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if u is None: abort(404)
        v = request.form.get("mfa_home", "")
        if v not in dict(V.HOME_CHOICES): abort(400)
        g.con.execute("UPDATE users SET mfa_home = ? WHERE id = ?", (v or None, uid))
        label = dict(V.HOME_CHOICES)[v]
        audit_event("security", "Changed 2-step sign-in at home", f"{u['username']}: {label}")
        if v == "skip" and u["role"] in ("admin", "parent"): h["alert"]("security_change", f"2-step sign-in is no longer asked at home for '{u['username']}'", "Changed on Admin > Users.")
        flash(f"{u['name']}: {label.lower()}{' (' + ('ask' if V.portal_home_policy(g.settings) == 'ask' else 'not asked') + ' at home)' if not v else ''}. Away from home the code is always needed once 2-step sign-in is on.", "ok")
        return redirect(url_for("admin_users") + f"#u{uid}")

    @app.route("/admin/users/mfa-home", methods=["POST"])
    @login_required("admin")
    def admin_mfa_home_all():
        v = request.form.get("policy", "skip")
        if v not in ("skip", "ask"): abort(400)
        db.set_setting(g.con, "sec_2fa_home", v, DBP)
        n = g.con.execute("UPDATE users SET mfa_home = NULL WHERE mfa_home IS NOT NULL").rowcount if request.form.get("everyone") == "1" else 0
        audit_event("security", "Changed the portal default for 2-step sign-in at home", f"{v}; individual choices cleared: {n}")
        flash(("At home, 2-step sign-in is now asked for" if v == "ask" else "At home, 2-step sign-in is now skipped") + " for everyone who follows the portal default" +
              (f"; {n} individual choice{'s' if n != 1 else ''} cleared, so it applies to every account." if request.form.get("everyone") == "1" else ".") , "ok")
        return redirect(url_for("admin_users") + "#mfa-home")
