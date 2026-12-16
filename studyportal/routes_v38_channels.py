"""Version 38 (R3): the four notification channels (Telegram, email, ntfy, Textbelt text messages).

* /account/notifications: each person's own channels (connect, confirm, test, switch on or off, disconnect) and the groups of notices they
  get. A parent sees and locks the lockable groups of their linked children; a view-only relative sees them read-only (D38-19).
* /account/notifications/child/<sid>: a parent's view of one linked child's groups and channel status (never the destinations).
* /verify-email/<link>: the link in an email-confirmation message (D38-17).
* /telegram/webhook: Telegram's updates, accepted only on the tunnel listener with the secret token (D38-7). Exempt from the form token.
* /admin/otp (the same address and form fields as before): the guided screen for the shared senders, with health checks.
* /account/codes (the same address and form fields as before): sign-in codes by message, now with server-side single-use codes (V38-B2),
  destinations from the person's confirmed channels (no typed chat IDs or topics, V38-B4), never over a public ntfy topic or the free
  Textbelt key (D38-6), and the destination stored encrypted (D38-5).

Credential ownership: everyone manages only their own channels. A form that names another account is refused with 403 and an audit row
that names no destination. Destinations are never shown in full, logged or sent back in a page.
"""
import hashlib, json, re, secrets, time
from flask import g, request, redirect, url_for, render_template, flash, abort, session, jsonify
from . import db, channels as C, otp, mailer, origin


def _email_fp(addr):
    return hashlib.sha256((addr or "").strip().lower().encode()).hexdigest()[:16]


def phone_number(cc, number):
    """+<country code><number> without spaces, or '' when it doesn't look like a mobile number."""
    n = re.sub(r"[^0-9+]", "", number or "")
    if n.startswith("00"): n = "+" + n[2:]
    if not n.startswith("+"):
        cc = cc if any(cc == c for c, _ in C.COUNTRY_CODES) else "+44"
        n = cc + n.lstrip("0")
    return n if re.fullmatch(r"\+[0-9]{8,15}", n) else ""


def register(app, h):
    login_required, log, audit_event, setv, caps, kid_ids = h["login_required"], h["log"], h["audit_event"], h["setv"], h["caps"], h["kid_ids"]

    def own_only():
        """Credential ownership: these forms only ever change the signed-in account. Naming another account is refused."""
        for k in ("uid", "user_id", "user", "sid", "for"):
            v = request.values.get(k)
            if v not in (None, "", str(g.user["id"])):
                audit_event("security", "Refused: tried to change someone else's notification channels", f"field {k}", 403); g.con.commit(); abort(403)

    def me():
        return g.con.execute("SELECT * FROM users WHERE id = ?", (g.user["id"],)).fetchone()

    def send_email_check(u, addr):
        link, code = C.issue(g.con, u["id"], "email_verify", meta=_email_fp(addr), ip=g.ip)
        base = (g.settings.get("portal_url") or request.host_url).rstrip("/")
        name = g.settings.get("portal_name", "Student Desk")
        body = (f"Hello {u['name']},\n\nPlease confirm this email address for {name}. Open this link within 48 hours:\n\n{base}{url_for('verify_email', link=link)}\n\n"
                f"Or type this code on My account > Notifications: {code}\n\nIf you didn't ask for this, you can ignore this email.")
        mailer.send_in_background(g.settings, addr, f"{name}: confirm your email address", body)
        audit_event("account", "Email confirmation sent", C.hint("email", addr))

    # ------------------------------------------------------------------ each person's own channels and groups
    @app.route("/account/notifications", methods=["GET", "POST"])
    @login_required()
    def account_notifications():
        if g.user["role"] == "god": abort(403)
        u = me(); s = g.settings; extra = {}
        if request.method == "POST":
            own_only()
            f = request.form; act = f.get("act", ""); ch = f.get("channel", "")
            if ch and ch not in C.CHANNELS: abort(400)
            offered = C.offered(s)
            if act in ("connect", "test", "resend") and ch and ch not in offered:
                flash("That way of sending isn't switched on. Ask the admin.", "error"); return redirect(url_for("account_notifications"))
            if act == "connect" and ch == "telegram":
                link, _code = C.issue(g.con, u["id"], "tg_bind", ip=g.ip)
                url = C.deep_link(s, link)
                if not url: flash("Telegram isn't fully set up yet (the bot's name is missing). Ask the admin to check it on Admin > Sign-in codes.", "error")
                else:
                    log("Started connecting Telegram"); g.con.commit()
                    extra = {"tg_url": url}                                  # shown once on this page, never stored in the cookie
            elif act == "connect" and ch == "ntfy":
                topic = "sd-" + secrets.token_hex(16)                        # 128 random bits, made by the portal (V38-B4)
                C.connect(g.con, u["id"], "ntfy", topic, False)
                _l, code = C.issue(g.con, u["id"], "channel_verify", meta="ntfy", ip=g.ip)
                log("Started connecting the ntfy app"); g.con.commit()
                extra = {"ntfy_topic": topic, "ntfy_server": (s.get("ntfy_server") or "https://ntfy.sh").rstrip("/"), "ntfy_code": code}
            elif act == "connect" and ch == "sms_textbelt":
                num = phone_number(f.get("cc", "+44"), f.get("phone", ""))
                if not num: flash("That doesn't look like a mobile number. Choose the country and type the number, for example 7700 900123.", "error")
                elif C.free_textbelt(s) and (C.textbelt_left(g.con, s) or 0) <= 0:
                    flash("Today's free text message has already been used, so the confirmation can't be sent. Try again tomorrow, or ask the admin about a paid Textbelt key.", "error")
                else:
                    C.connect(g.con, u["id"], "sms_textbelt", num, False)
                    _l, code = C.issue(g.con, u["id"], "channel_verify", meta="sms_textbelt", ip=g.ip)
                    ok, info = C.send_one(g.con, s, u, "sms_textbelt", "", f"{s.get('portal_name', 'Student Desk')}: your confirmation code is {code}. It expires in 10 minutes.", group="verify")
                    log("Started connecting text messages", "sent" if ok else "not sent")
                    flash("We've sent a code by text message. Type it below to finish." if ok else "The text message couldn't be sent: " + info, "ok" if ok else "error")
            elif act == "confirm":
                ok, meta = C.check(g.con, u["id"], "channel_verify", f.get("code", ""))
                if ok and meta in C.CHANNELS:
                    C.mark_verified(g.con, u["id"], meta); log("Confirmed a notification channel", meta); flash(f"{C.NAMES[meta]} is connected.", "ok")
                else:
                    audit_event("auth", "Wrong channel confirmation code", meta if not ok else "", 401)
                    flash("That code isn't right or has expired. Press Connect again for a new one.", "error")
            elif act == "email_send":
                if not (u["email"] or "").strip(): flash("Add your email address on My account first.", "error")
                elif not mailer.configured(s): flash("Email isn't set up on this portal yet, so a confirmation can't be sent.", "error")
                else: send_email_check(u, u["email"]); flash("We've sent you an email with a link and a code. Open the link, or type the code below.", "ok")
            elif act == "email_code":
                ok, meta = C.check(g.con, u["id"], "email_verify", f.get("code", ""))
                if ok and meta == _email_fp(u["email"]):
                    g.con.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (u["id"],)); log("Confirmed email address"); flash("Your email address is confirmed.", "ok")
                else: flash("That code isn't right or has expired (or the address has changed since). Send a new email.", "error")
            elif act == "test" and ch:
                if not C.verified(g.con, u, ch): flash("Connect and confirm it first.", "error")
                else:
                    if ch == "sms_textbelt" and C.free_textbelt(s) and (C.textbelt_left(g.con, s) or 0) <= 0:
                        flash("Today's free text message has already been used.", "error")
                    else:
                        body = ("This is a test from Student Desk. Open the portal to see your notices." if ch == "ntfy"
                                else f"This is a test message from {s.get('portal_name', 'Student Desk')}. Notices you choose will arrive here.")
                        ok, info = C.send_one(g.con, s, u, ch, f"{s.get('portal_name', 'Student Desk')}: test", body, group="test")
                        flash(("Test sent. " + ("It used today's free text message." if ch == "sms_textbelt" and C.free_textbelt(s) else "")) if ok else "The test couldn't be sent: " + info, "ok" if ok else "error")
            elif act in ("on", "off") and ch:
                C.set_enabled(g.con, u["id"], ch, act == "on"); log("Switched a notification channel " + act, ch)
                flash(f"{C.NAMES[ch]} is {'on' if act == 'on' else 'off'}.", "ok")
            elif act == "disconnect" and ch and ch != "email":
                C.disconnect(g.con, u["id"], ch); log("Disconnected a notification channel", ch)
                if u["otp_channel"] and C.OTP_CHANNEL.get(u["otp_channel"]) == ch:
                    g.con.execute("UPDATE users SET otp_channel = NULL, otp_target = NULL WHERE id = ?", (u["id"],))
                    flash("Sign-in codes by this way are off too.", "ok")
                if ch == "telegram":
                    try: C._reply(s, C.destination(g.con, u, ch), "Disconnected from Student Desk.")
                    except Exception: pass
                flash(f"{C.NAMES[ch]} is disconnected.", "ok")
            elif act == "groups":
                changed = []
                for gr in C.groups_for(g.con, u):
                    if gr["mandatory"] or gr["locked_by"]: continue
                    on = bool(f.get("g_" + gr["key"]))
                    if on != gr["on"]: C.set_pref(g.con, u["id"], gr["key"], on); changed.append(gr["key"])
                log("Changed notification groups", ", ".join(changed)[:200]); flash("Saved.", "ok")
            g.con.commit()
            if not extra: return redirect(url_for("account_notifications"))
            u = me()
        kids = []
        if u["role"] == "parent":
            for k in g.con.execute("SELECT u.* FROM users u JOIN parent_links l ON l.student_id = u.id WHERE l.parent_id = ? ORDER BY u.name", (u["id"],)).fetchall():
                kids.append(k)
        return render_template("account_notifications.html", rows=C.overview(g.con, g.settings, u), groups=C.groups_for(g.con, u), u=u, kids=kids,
                               offered=C.offered(g.settings), countries=C.COUNTRY_CODES, pending_ch=C.pending(g.con, u["id"], "channel_verify"),
                               email_pending=C.pending(g.con, u["id"], "email_verify"), textbelt_left=C.textbelt_left(g.con, g.settings),
                               mail_ok=mailer.configured(g.settings), **extra)

    @app.route("/account/notifications/child/<int:sid>", methods=["GET", "POST"])
    @login_required("parent")
    def account_notifications_child(sid):
        if sid not in kid_ids():
            audit_event("security", "Refused: not this parent's child", f"student {sid}", 403); g.con.commit(); abort(403)
        kid = g.con.execute("SELECT * FROM users WHERE id = ? AND role = 'student'", (sid,)).fetchone()
        if not kid: abort(404)
        viewer = "viewer" in caps(g.user)
        if request.method == "POST":
            if viewer: abort(403)
            grp = request.form.get("group", ""); act = request.form.get("act", "")
            if act in ("lock", "unlock") and (grp not in C.GROUPS or C.GROUPS[grp][0] != "student" or not C.GROUPS[grp][5]): abort(400)
            if act in ("lock", "unlock"):
                C.lock(g.con, sid, grp, g.user["id"], act == "lock")
                log(("Locked" if act == "lock" else "Unlocked") + " a child's notification group", f"{kid['username']}: {grp}")
                flash(f"{'Locked on' if act == 'lock' else 'Unlocked'}: {C.GROUPS[grp][1]}.", "ok")
            elif act == "disconnect":
                ch = request.form.get("channel", "")
                if ch in C.CHANNELS and ch != "email":
                    C.disconnect(g.con, sid, ch); log("Disconnected a child's notification channel", f"{kid['username']}: {ch}"); flash(f"{C.NAMES[ch]} disconnected for {kid['name']}.", "ok")
            g.con.commit(); return redirect(url_for("account_notifications_child", sid=sid))
        return render_template("account_notifications_child.html", kid=kid, rows=C.overview(g.con, g.settings, kid), groups=C.groups_for(g.con, kid), read_only=viewer)

    @app.route("/verify-email/<link>", methods=["GET", "POST"])
    def verify_email(link):
        r = C.redeem(g.con, "email_verify", link) if request.method == "POST" else C.pending_link(g.con, "email_verify", link)
        if request.method == "GET":
            # a GET only shows a button: mail scanners that open links don't use the link up
            return render_template("verify_email.html", title="Confirm your email address", text="Press the button to confirm this email address for Student Desk." if r else
                                   "This link has expired or was already used. Sign in and send a new confirmation from My account > Notifications.", back=False,
                                   form=url_for("verify_email", link=link) if r else None, form_label="Confirm", link=None if r else url_for("login"), link_label="Sign in"), 200 if r else 400
        u = g.con.execute("SELECT * FROM users WHERE id = ?", (r["user_id"],)).fetchone() if r else None
        if u and (r["meta"] or "") == _email_fp(u["email"]):
            g.con.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (u["id"],)); audit_event("account", "Email address confirmed by link", "", user=u["username"]); g.con.commit()
            return render_template("verify_email.html", title="Email address confirmed", text="Thank you. Notices you choose can now be sent to this address.", back=False, link=url_for("home"), link_label="Open Student Desk")
        g.con.commit()
        return render_template("verify_email.html", title="That link didn't work", text="This link has expired, was already used, or the address has changed since. Sign in and send a new confirmation from My account > Notifications.", back=False, link=url_for("login"), link_label="Sign in"), 400

    # ------------------------------------------------------------------ Telegram webhook (tunnel listener only, D38-7)
    @app.route("/telegram/webhook", methods=["POST"])
    def telegram_webhook():
        s = g.settings
        if request.environ.get(origin.LISTENER_KEY) != "tunnel" or not C.webhook_url(s) or not s.get("telegram_bot_token"): abort(404)
        want = s.get("telegram_webhook_secret") or ""
        got = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not want or not secrets.compare_digest(got.encode(), want.encode()):
            audit_event("security", "Refused a Telegram update without the secret token", "", 403); g.con.commit(); abort(403)
        try: up = json.loads(request.get_data(as_text=True) or "{}")
        except ValueError: abort(400)
        what = C.handle_update(g.con, s, up if isinstance(up, dict) else {})
        if what in ("connected", "disconnected"): audit_event("account", "Telegram " + what, "", user="(telegram)")
        g.con.commit()
        return jsonify(ok=True)

    # ------------------------------------------------------------------ the shared senders (admins), replacing the old page at the same address
    def admin_senders():
        s = g.settings; health = {}
        if request.method == "POST":
            f = request.form; act = f.get("act", "")
            if act == "":                                                      # the old form: sign-in code services (field names kept)
                setv("otp_channels", ",".join(c for c in ("telegram", "ntfy", "textbelt") if f.get(f"ch_{c}")))
                if f.get("telegram_bot_token"): setv("telegram_bot_token", f["telegram_bot_token"].strip())
                if f.get("clear_telegram"): setv("telegram_bot_token", ""); setv("telegram_bot_username", "")
                srv = f.get("ntfy_server", "").strip() or "https://ntfy.sh"
                if not srv.startswith("https://"): flash("The ntfy server address should start with https://", "error")
                else: setv("ntfy_server", srv.rstrip("/"))
                if f.get("textbelt_key"): setv("textbelt_key", f["textbelt_key"].strip())
                audit_event("settings", "Changed sign-in code services", f"codes: {','.join(c for c in ('telegram', 'ntfy', 'textbelt') if f.get(f'ch_{c}'))}")
                flash("Saved.", "ok")
            elif act == "channels":
                setv("channels_on", ",".join(c for c in C.CHANNELS if f.get("nc_" + c)))
                setv("notify_channels", "1" if f.get("notify_channels") else "0")
                audit_event("settings", "Changed notification channels", ",".join(c for c in C.CHANNELS if f.get("nc_" + c))); flash("Saved.", "ok")
            elif act == "telegram":
                if f.get("telegram_bot_token"): setv("telegram_bot_token", f["telegram_bot_token"].strip())
                if f.get("clear_telegram"): setv("telegram_bot_token", ""); setv("telegram_bot_username", ""); setv("telegram_webhook_secret", "")
                g.settings = db.get_settings(g.con, app.config["DB_PATH"])
                if g.settings.get("telegram_bot_token"):
                    ok, info = check_telegram(g.settings)
                    if ok:
                        mode = C.configure_webhook(g.con, g.settings, app.config["DB_PATH"])
                        flash(f"Telegram bot @{info} is working. " + ("Updates arrive by webhook through the Cloudflare Tunnel." if mode == "webhook" else "The portal asks Telegram for updates itself (long polling)."), "ok")
                    else: flash("Telegram didn't accept the token: " + info, "error")
                audit_event("settings", "Changed the Telegram sender", "token saved" if f.get("telegram_bot_token") else ("cleared" if f.get("clear_telegram") else "checked"))
            elif act == "ntfy":
                srv = f.get("ntfy_server", "").strip() or "https://ntfy.sh"
                if not srv.startswith("https://"): flash("The ntfy server address should start with https://", "error")
                else: setv("ntfy_server", srv.rstrip("/"))
                if f.get("ntfy_token"): setv("ntfy_token", f["ntfy_token"].strip())
                if f.get("clear_ntfy_token"): setv("ntfy_token", "")
                audit_event("settings", "Changed the ntfy sender", srv[:80]); flash("Saved.", "ok")
            elif act == "textbelt":
                if f.get("textbelt_key"): setv("textbelt_key", f["textbelt_key"].strip())
                if f.get("free_textbelt"): setv("textbelt_key", "textbelt")
                audit_event("settings", "Changed the Textbelt sender", "free key" if f.get("free_textbelt") else ("own key saved" if f.get("textbelt_key") else "")); flash("Saved.", "ok")
            elif act == "check":
                g.settings = s
                health = {"telegram": check_telegram(s) if s.get("telegram_bot_token") else (False, "No bot token saved."),
                          "email": (mailer.configured(s), "The shared mailbox is set up." if mailer.configured(s) else "No shared mailbox yet: Admin > Shared email and Claude."),
                          "ntfy": check_ntfy(s), "sms_textbelt": check_textbelt(g.con, s)}
                audit_event("settings", "Checked the shared senders", ", ".join(f"{k} {'ok' if v[0] else 'problem'}" for k, v in health.items()))
            elif act == "test_me":
                ch = f.get("channel", "")
                if ch in C.CHANNELS:
                    if not C.verified(g.con, g.user, ch): flash("Connect and confirm this way for yourself first (My account > Notifications).", "error")
                    else:
                        ok, info = C.send_one(g.con, g.settings, g.user, ch, f"{s.get('portal_name', 'Student Desk')}: test", "This is a test of the shared sender." if ch != "ntfy" else "This is a test from Student Desk.", group="test")
                        flash("Test sent to you." if ok else "The test couldn't be sent: " + info, "ok" if ok else "error")
            g.con.commit()
            if act != "check": return redirect(url_for("admin_otp"))
        s = g.settings
        sent = g.con.execute("SELECT channel, SUM(ok) AS ok, COUNT(*) - SUM(ok) AS bad FROM channel_sends WHERE ts >= ? GROUP BY channel", (db.now()[:10],)).fetchall()
        return render_template("admin_senders.html", on=set(otp.enabled(s)) - {"sms"}, channels_on=set(C.offered_raw(s)), offered=set(C.offered(s)), health=health,
                               textbelt_left=C.textbelt_left(g.con, s), free=C.free_textbelt(s), mode=("webhook" if C.webhook_url(s) else "polling"),
                               sent={r["channel"]: r for r in sent}, names=C.NAMES, code_ok={c: C.code_route_ok(s, c) for c in ("telegram", "ntfy", "textbelt")})

    def check_telegram(s):
        try:
            r = C.telegram_call(s, "getMe")
        except Exception as e:
            from .friendly import why
            return False, why(e, "Telegram")
        if r.get("ok") and (r.get("result") or {}).get("username"):
            name = r["result"]["username"]
            if s.get("telegram_bot_username") != name: setv("telegram_bot_username", name)
            return True, name
        return False, C.redact(str(r.get("description") or "no answer"))[:120]

    def check_ntfy(s):
        try:
            st, body = C._http((s.get("ntfy_server") or "https://ntfy.sh").rstrip("/") + "/v1/health", timeout=10)
            healthy = st == 200 and (json.loads(body or "{}").get("healthy", True) if body.strip().startswith("{") else True)
            return healthy, "The ntfy server is reachable." if healthy else f"The ntfy server answered {st}."
        except Exception as e:
            from .friendly import why
            return False, why(e, "ntfy")

    def check_textbelt(con, s):
        if C.free_textbelt(s):
            left = C.textbelt_left(con, s)
            return left > 0, f"Free key: {left} text message{'s' if left != 1 else ''} left today (the free key sends one a day for the whole portal, used only for critical security alerts to admins)."
        try:
            st, body = C._http(C.TEXTBELT_QUOTA + (s.get("textbelt_key") or ""), timeout=10)
            r = json.loads(body or "{}")
            return bool(r.get("success")), (f"Own key: {r.get('quotaRemaining')} text messages left." if r.get("success") else "Textbelt didn't recognise the key.")
        except Exception as e:
            from .friendly import why
            return False, why(e, "Textbelt")

    admin_senders = login_required("admin")(admin_senders)
    admin_senders.__name__ = "admin_otp"
    app.view_functions["admin_otp"] = admin_senders

    # ------------------------------------------------------------------ sign-in codes by message (same address and fields as before)
    def account_codes():
        if g.user["role"] == "god": abort(403)
        own_only()
        u = me(); s = g.settings
        f = request.form; act = f.get("act")
        if act == "start":
            ch = f.get("channel", "")
            if ch not in otp.enabled(s) or ch not in ("telegram", "ntfy", "textbelt") or not C.code_route_ok(s, ch):
                flash("Choose one of the ways listed.", "error")
            else:
                cch = C.OTP_CHANNEL[ch]
                if ch == "textbelt" and f.get("target"):
                    target = phone_number(f.get("cc", "+44"), f.get("target", ""))
                else: target = C.destination(g.con, u, cch) if C.verified(g.con, u, cch) else ""
                if not target:
                    flash("Connect and confirm " + C.NAMES[cch] + " under My account > Notifications first." if ch != "textbelt" else "That doesn't look like a mobile number.", "error")
                else:
                    _l, code = C.issue(g.con, u["id"], "channel_verify", meta="otp:" + ch, ip=g.ip)
                    try: ok, info = otp.send(s, ch, target, f"{s.get('portal_name', 'Student Desk')}: your code to confirm is {code}", "Confirm your sign-in codes")
                    except Exception as e:
                        from .friendly import why
                        ok, info = False, why(e, C.NAMES[cch])
                    audit_event("auth", "Sign-in code setup message " + ("sent" if ok else "failed"), f"{ch}: {C.redact(info)[:80]}")
                    if ok:
                        session["code_check"] = {"ch": ch, "dest": C.seal(g.con, target, C.aad(u["id"], "otp-pending")), "t": time.time()}   # no code or hash in the cookie (V38-B2)
                        flash(f"Code sent ({otp.mask(ch, target)}). Type it below to finish.", "ok")
                    else: flash(info, "error")
        elif act == "confirm":
            cc = session.get("code_check") or {}
            ok, meta = C.check(g.con, u["id"], "channel_verify", f.get("code", "")) if cc.get("dest") else (False, "missing")
            target = C.unseal(g.con, cc.get("dest", ""), C.aad(u["id"], "otp-pending")) if ok else ""
            if ok and meta == "otp:" + cc.get("ch", "") and target:
                g.con.execute("UPDATE users SET otp_channel = ?, otp_target = ? WHERE id = ?", (cc["ch"], C.seal(g.con, target, C.aad(u["id"], "otp")), u["id"]))
                if cc["ch"] == "textbelt" and not C.verified(g.con, u, "sms_textbelt"):
                    C.connect(g.con, u["id"], "sms_textbelt", target, True); C.set_enabled(g.con, u["id"], "sms_textbelt", False)
                session.pop("code_check", None)
                log("Turned on sign-in codes", cc["ch"]); flash("Done. At home, you'll get a sign-in code this way.", "ok")
            else:
                audit_event("auth", "Wrong sign-in code setup code", meta if not ok else "", 401)
                flash("That code isn't right or has expired.", "error")
        elif act == "off":
            g.con.execute("UPDATE users SET otp_channel = NULL, otp_target = NULL, sms_enabled = 0 WHERE id = ?", (u["id"],)); session.pop("code_check", None)
            log("Turned off sign-in codes"); flash("Sign-in codes are off.", "ok")
        g.con.commit()
        return redirect(url_for("account"))

    account_codes = login_required()(account_codes)
    account_codes.__name__ = "account_codes"
    app.view_functions["account_codes"] = account_codes

    # ------------------------------------------------------------------ hidden in 38.0 (D38-4): Paid SMS and personal mailboxes. Data and settings are kept.
    for ep, cap in (("admin_sms", "admin"), ("settings_email", None)):
        if ep in app.view_functions:
            def hidden(*a, **k): abort(404)
            hidden.__name__ = ep
            app.view_functions[ep] = login_required(cap)(hidden)              # the same sign-in check as before, then "not found"
