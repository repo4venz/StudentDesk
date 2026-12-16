"""Version 37: setting someone else's password from the portal (Admin > Users, a parent for a linked child, or god mode), with the least exposure.

* A random password comes from the operating system's secure generator and is stored only as a peppered hash. It is never shown, logged,
  emailed or recoverable by anyone: not the person, their parent, an admin or god mode.
* Whether the password is random or one the adult typed, the person is emailed a link and a one-time code, never the password. Only hashes of
  the link and the code are stored (one_time_tokens, purpose 'password_set'), with an expiry, a wrong-code limit and single use.
* The link and code lead to a forced change that doesn't ask for the current password. They stop working the moment the new password is saved,
  and as soon as anyone sets a newer password.
* "Ask them to choose their own at the next sign-in" (users.must_change_pw): after signing in with the assigned password, the person chooses
  their own before going on, without typing the assigned password a second time (mark_password_proven / password_proven).
"""
import datetime, hmac, re, secrets, time
from flask import g, request, session, redirect, url_for, render_template, flash
from .passwords import generate_password_hash, check_password_hash
from . import db, security, mailer
from . import v36 as V

PURPOSE = "password_set"
LINK_HOURS = V.PURPOSES[PURPOSE] // 60
STEP_SECONDS = 600                     # after a right code, the password step lasts 10 minutes, in this browser, for this link only
PROVEN_SECONDS = 900                   # after a password sign-in, the forced change doesn't ask for that password again for 15 minutes
PASSWORD_LINKS = ("password_reset", "password_set")


_LINK_IN_PATH = re.compile(r"(/(?:activate|reset|set-password)/)[A-Za-z0-9_-]{8,}")


def scrub_link_path(text):
    """Hides the secret part of an emailed link (activation, password reset, password set) in a path or URL before it reaches a log."""
    return _LINK_IN_PATH.sub(r"\1[link]", text or "")


def random_password():
    """A password nobody will ever see: 32 URL-safe characters (192 bits) from the operating system's secure random generator."""
    return secrets.token_urlsafe(24)


def cancel_links(con, user_id, purposes=PASSWORD_LINKS):
    """Every unused emailed link and code of these kinds for this person stops working (a newer password makes them stale)."""
    marks = ",".join("?" for _ in purposes)
    return con.execute(f"UPDATE one_time_tokens SET consumed_at = ?, status = 'replaced' WHERE user_id = ? AND consumed_at IS NULL AND purpose IN ({marks})",
                       (db.now(), user_id, *purposes)).rowcount


def verify_code(con, data_dir, row, code):
    """Like v36.check_code, except that a right code doesn't use the link up yet: that happens when the new password is saved (use_up).
    A wrong code counts, and the fifth wrong one cancels the link. Returns (ok, state)."""
    st = V.token_state(row)
    if st != "ok": return False, st
    code = re.sub(r"\s", "", code or "")
    if re.fullmatch(r"[0-9]{4,8}", code) and hmac.compare_digest(V._hash(data_dir, row["purpose"], "code:" + code), row["code_hash"]): return True, "ok"
    tries = (row["attempts"] or 0) + 1
    if tries >= V.MAX_TRIES:
        con.execute("UPDATE one_time_tokens SET attempts = ?, consumed_at = ?, status = 'locked' WHERE id = ?", (tries, db.now(), row["id"])); return False, "locked"
    con.execute("UPDATE one_time_tokens SET attempts = ? WHERE id = ?", (tries, row["id"]))
    return False, "wrong"


def use_up(con, row_id):
    """Uses a link up as the new password is saved. A second, simultaneous use (or an expired link) finds nothing to update. True if this call used it."""
    now = db.now()
    return con.execute("UPDATE one_time_tokens SET consumed_at = ?, status = 'used' WHERE id = ? AND consumed_at IS NULL AND expires_at >= ? AND attempts < ?",
                       (now, row_id, now, V.MAX_TRIES)).rowcount == 1


def mark_password_proven(user):
    """Right after a sign-in where the person typed their password: for a short while, the forced change won't ask for it a second time."""
    session["pw_proven"] = {"uid": user["id"], "t": time.time(), "sv": user["session_version"] or 1}


def password_proven(user):
    """True when the forced change may skip the current password: this browser signed in with the password moments ago, and nothing changed since."""
    p = session.get("pw_proven") or {}
    return bool(user is not None and user["must_change_pw"] and p.get("uid") == user["id"] and p.get("sv") == (user["session_version"] or 1)
                and time.time() - p.get("t", 0) < PROVEN_SECONDS)


# =============================================================================================== UK dates and plain role names on pages
def uk_date(value, with_time=False):
    """A stored date ('2026-12-17' or '2026-12-17 16:00:00') shown the UK way: '17 Dec 2026' (with_time: '17 Dec 2026, 16:00').
    Anything that isn't a date is shown as it is. For pages only: exports, file names, form values and sort keys keep ISO dates."""
    s = str(value or "").strip()
    try: d = datetime.date.fromisoformat(s[:10])
    except ValueError: return s
    out = f"{d.day} {d:%b %Y}"
    if with_time and len(s) >= 16 and s[10] in " T" and re.fullmatch(r"\d{2}:\d{2}", s[11:16]): out += f", {s[11:16]}"
    return out


REPLACED = re.compile(r" \(replaced ([0-9]{4}-[0-9]{2}-[0-9]{2})( [0-9]{2}:[0-9]{2})?(, version restore)?\)")


def replaced_uk(value):
    """V38-B20: a test replaced by a new version keeps '(replaced 2026-12-16)' in its stored code (exports and matching use it);
    pages show '(replaced 16 Dec 2026)'. Applied to everything a page prints, so no page can miss it."""
    if isinstance(value, str) and " (replaced " in value:
        out = REPLACED.sub(lambda m: f" (replaced {uk_date(m.group(1) + (m.group(2) or ''), bool(m.group(2)))}{m.group(3) or ''})", value)
        return type(value)(out) if type(value) is not str else out          # HTML already made safe (a macro's output) stays safe: only digits and words change
    return value


ROLE_LABELS = {("admin", "admin"): "Administrator", ("admin", "auditor"): "Auditor (read only)", ("parent", "guardian"): "Parent or guardian",
               ("parent", "viewer"): "Relative (view only)", ("student", "student"): "Student", ("god", "god"): "Super administrator"}
ROLE_DEFAULTS = {"admin": "Administrator", "parent": "Parent or guardian", "student": "Student", "god": "Super administrator"}


def role_label(u):
    """The account type in plain words ('Parent or guardian with admin rights'), instead of the raw role and type codes."""
    def get(k):
        try: return u[k]
        except (KeyError, IndexError, TypeError): return None
    role = get("role") or ""
    label = ROLE_LABELS.get((role, get("user_type"))) or ROLE_DEFAULTS.get(role, role.capitalize())
    if role == "parent" and get("admin_rights"): label += " with admin rights"
    return label


ROLE_SHORT = {("admin", "auditor"): "Auditor", ("parent", "viewer"): "Relative"}


def role_short(u):
    """The short account type for the header ('Parent', 'Auditor', 'Relative'): the full one is in the tooltip."""
    def get(k):
        try: return u[k]
        except (KeyError, IndexError, TypeError): return None
    role = get("role") or ""
    label = ROLE_SHORT.get((role, get("user_type"))) or {"admin": "Admin", "parent": "Parent", "student": "Student", "god": "Super admin"}.get(role, role.capitalize())
    return label + (", admin" if role == "parent" and get("admin_rights") else "")


def register(app, h):
    log, audit_event = h["log"], h["audit_event"]
    DATA = app.config["PATHS"]["data"]
    app.jinja_env.filters["ukdate"] = uk_date
    app.jinja_env.filters["ukdatetime"] = lambda v: uk_date(v, True)
    app.jinja_env.finalize = replaced_uk                                # V38-B20: UK dates in replaced tests' names, on every page
    app.jinja_env.globals["role_label"] = role_label
    app.jinja_env.globals["role_short"] = role_short

    def portal_link(endpoint, **kw):
        """The portal address the admin set, else the address this page was opened at (host names are checked against the allow-list first)."""
        base = (g.settings.get("portal_url") or "").strip().rstrip("/") or request.host_url.rstrip("/")
        return base + url_for(endpoint, **kw)

    def min_len(role): return 10 if g.settings.get("internet_mode", "off") != "off" or role in ("parent", "admin") else 8

    def actor_label():
        return "An administrator" if g.user["role"] == "god" else g.user["name"]

    # ------------------------------------------------------------------ setting a password for someone else
    def assign_password(target, random_pw, typed, must_change, min_length):
        """Sets the target's password. The caller has already checked that the signed-in person may (role, ownership and linked-child checks).
        random_pw: a random password that nobody sees; otherwise the typed one, checked against the password rules.
        Returns (ok, message). The message never contains the password."""
        portal = g.settings.get("portal_name", "Student Desk")
        email = (target["email"] or "").strip()
        can_mail = bool(email) and mailer.configured(g.settings)
        if random_pw:
            if not can_mail:
                why = "they have no email address on their account" if not email else "the portal's email isn't set up"
                audit_event("account", "Random password not set: the link couldn't be sent", f"{target['username']}: {why}", 409)
                fix = ("Add an email address to their details, or set a specific password and share it another secure way." if not email
                       else "Set up the portal's email, or set a specific password and share it another secure way.")
                return False, f"No random password was set for {target['username']}, because {why} and they'd need the emailed link and code to sign in. Nothing was changed. {fix}"
            new_pw, must = random_password(), 1
        else:
            probs = security.password_problems(typed or "", target["username"], min_length)
            if probs: return False, "For the new password, please " + "; ".join(probs) + "."
            new_pw, must = typed, (1 if must_change else 0)
        g.con.execute("UPDATE users SET pw_hash = ?, pw_random = ?, session_version = COALESCE(session_version, 1) + 1, must_change_pw = ?, failed_logins = 0, "
                      "locked_until = NULL, pw_changed_at = ? WHERE id = ?", (generate_password_hash(new_pw), 1 if random_pw else 0, must, db.now(), target["id"]))
        g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (target["id"],))
        cancel_links(g.con, target["id"], ("password_reset",))           # an older 'forgot password' link must not undo this
        log("Reset password", target["username"] + (" (random)" if random_pw else ""))
        sent = False
        if can_mail:
            link, code = V.issue_token(g.con, DATA, target["id"], PURPOSE, g.ip)     # also cancels any earlier link of this kind
            g.con.execute("UPDATE one_time_tokens SET issued_by = ? WHERE user_id = ? AND purpose = ? AND consumed_at IS NULL", (g.user["id"], target["id"], PURPOSE))
            if random_pw: intro = f"{actor_label()} set a new password for your {portal} account ({target['username']}). Nobody can see it, so choose your own:"
            else: intro = f"{actor_label()} set a new password for your {portal} account ({target['username']}). To choose your own password now:"
            if random_pw: other = ""
            elif must: other = "\n\nIf you were given the new password another way, you can sign in with it instead. You'll then be asked to choose your own."
            else: other = "\n\nIf you were given the new password another way, you can also sign in with it as usual."
            body = (f"Hello {target['name']},\n\n{intro}\n\n1. Open this link: {portal_link('reset_assigned_password', token=link)}\n2. Type this code: {code}\n"
                    f"3. Choose your own password. You won't need the current one.\n\nThe link and code work once, for {LINK_HOURS} hours.{other}\n\n"
                    "This email never contains a password. If you didn't expect it, tell a parent or the admin.")
            g.con.commit()                                               # saved before the email leaves, so the link in it always works
            mailer.send_in_background(g.settings, email, "Your password was reset", body)
            g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), target["username"], g.ip, 1, "set-password link sent"))
            sent = True; g.pw_link_sent = True
        audit_event("account", "Set a random password" if random_pw else "Set a specific password",
                    f"{target['username']}; link and code {'emailed' if sent else 'not sent'}; {'must choose their own at the next sign-in' if must else 'may keep it'}")
        link_note = ("A link and a one-time code went to their email address so they can choose their own." if sent else
                     ("They have no email address, so no link was sent: share the password with them another secure way (in person or by phone)." if not email
                      else "The portal's email isn't set up, so no link was sent: share the password with them another secure way (in person or by phone)."))
        if random_pw:
            return True, f"A random password was set for {target['username']} and they were signed out everywhere. Nobody can see it, including you. {link_note}"
        return True, (f"New password set for {target['username']}; they were signed out everywhere. {link_note}" +
                      (" They'll be asked to choose their own at the next sign-in." if must else ""))
    app.config["ASSIGN_PASSWORD"] = assign_password

    # ------------------------------------------------------------------ the emailed link and one-time code: a forced change, no current password
    @app.route("/set-password/<token>", methods=["GET", "POST"])
    def reset_assigned_password(token):
        row = V.find_token(g.con, DATA, PURPOSE, link=token)
        state = V.token_state(row)
        step = session.get("pw_assign") or {}
        if state != "ok":
            if step: session.pop("pw_assign", None)
            return render_template("set_password.html", stage="bad", why=V.TOKEN_WORDS.get(state, V.TOKEN_WORDS["missing"])), 400 if state == "missing" else 200
        user = g.con.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone()
        if user is None or not user["active"] or user["blocked"]:
            audit_event("auth", "Set-password link refused: account switched off or blocked", "", 403, user=user["username"] if user else "")
            return render_template("set_password.html", stage="bad", why="This account can't be used right now. Please ask a parent or the admin."), 403
        bound = step.get("tid") == row["id"] and step.get("token") == V._hash(DATA, "assign", token) and time.time() - step.get("t", 0) < STEP_SECONDS
        if request.method == "POST" and request.form.get("act") == "password":
            if not bound:
                session.pop("pw_assign", None); flash("That step timed out. Type the code from the email again.", "error")
                return redirect(url_for("reset_assigned_password", token=token))
            f = request.form; new = f.get("new", "")
            probs = security.password_problems(new, user["username"], min_len(user["role"]))
            if probs: flash("For the new password, please " + "; ".join(probs) + ".", "error")
            elif new != f.get("confirm"): flash("The two new passwords don't match.", "error")
            elif check_password_hash(user["pw_hash"], new): flash("Choose a password of your own, different from the one that was set for you.", "error")
            elif not use_up(g.con, row["id"]):
                session.pop("pw_assign", None)
                return render_template("set_password.html", stage="bad", why=V.TOKEN_WORDS["used"])
            else:
                g.con.execute("UPDATE users SET pw_hash = ?, pw_random = 0, session_version = COALESCE(session_version, 1) + 1, must_change_pw = 0, default_account = 0, "
                              "failed_logins = 0, locked_until = NULL, pw_changed_at = ?, pending_activation = 0, activated_at = COALESCE(activated_at, ?) WHERE id = ?",
                              (generate_password_hash(new), db.now(), db.now(), user["id"]))
                g.con.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user["id"],))
                cancel_links(g.con, user["id"], ("password_reset", "password_set", "account_activation"))
                session.clear()
                audit_event("security", "Own password chosen with an emailed link and one-time code", "other sessions signed out", user=user["username"])
                g.con.commit()
                if (user["email"] or "").strip() and mailer.configured(g.settings):
                    mailer.send_in_background(g.settings, user["email"], "Your password was changed",
                                              f"Hello {user['name']},\n\nThe password for {user['username']} was just changed with the link and code sent to this address. "
                                              "Any other devices were signed out.\n\nIf this wasn't you, tell a parent or the admin straight away.")
                return render_template("message.html", title="Password changed", text="Your own password is saved and any other devices were signed out. Sign in with it now.",
                                       back=False, link=url_for("login"), link_label="Sign in")
            return render_template("set_password.html", stage="password", token=token, min_len=min_len(user["role"]), who=user)
        if request.method == "POST":
            ok, why = verify_code(g.con, DATA, row, request.form.get("code", ""))
            if ok:
                session.clear(); session["csrf"] = secrets.token_hex(16)
                session["pw_assign"] = {"tid": row["id"], "t": time.time(), "token": V._hash(DATA, "assign", token)}
                audit_event("auth", "One-time code accepted for a password set by someone else", "", user=user["username"])
                return redirect(url_for("reset_assigned_password", token=token))
            g.con.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?,?,?,?,?)", (db.now(), user["username"], g.ip, 0, "wrong set-password code"))
            audit_event("auth", "Wrong one-time code for a password set by someone else", why, 401, user=user["username"])
            if why != "wrong": return render_template("set_password.html", stage="bad", why=V.TOKEN_WORDS.get(why, V.TOKEN_WORDS["missing"]))
            flash(V.TOKEN_WORDS["wrong"], "error")
        if bound: return render_template("set_password.html", stage="password", token=token, min_len=min_len(user["role"]), who=user)
        return render_template("set_password.html", stage="code", token=token, who=user, hours=LINK_HOURS)
