"""Version 38 (R3): the four notification channels, Telegram, email, ntfy and text messages (Textbelt), and nothing else.

* Each person has one flat set of channels (user_channels): Telegram and email on by default, ntfy and text messages off. Every notice
  they get goes to every channel they switched on and verified; there's no per-notice channel mapping.
* What they get is decided by notification groups (admin 6, parent 4, student 3, D38-18): each notice belongs to one group with a
  severity. People switch groups on or off; mandatory groups (security, account) can't be switched off; a parent can lock a linked
  child's lockable groups on.
* Destinations that must be read to send (Telegram chat ID, ntfy topic, phone number) are sealed with AES-256-GCM, bound to the account
  and channel (D38-5). Codes and links are only ever stored as hashes, in one_time_tokens, with a try limit and an expiry, and each works
  once (fixes V38-B2).
* Telegram is connected with a single-use deep link (no typing chat IDs); updates arrive by webhook on the tunnel listener only
  (secret_token checked) or by long polling when the portal isn't on the internet (D38-7). ntfy topics are made by the portal, 128 bits
  (V38-B4), and pushes carry no content. The free Textbelt key (1 text a day for the whole portal) is kept for critical alerts to admins
  (D38-20); a paid key lifts that.
"""
import base64, datetime, hashlib, hmac, json, os, re, secrets, threading, time, urllib.parse, urllib.request
from . import db, timekeeper

CHANNELS = ("telegram", "email", "ntfy", "sms_textbelt")
NAMES = {"telegram": "Telegram", "email": "Email", "ntfy": "Phone notifications (ntfy app)", "sms_textbelt": "Text messages (Textbelt)"}
DEFAULT_ON = {"telegram": 1, "email": 1, "ntfy": 0, "sms_textbelt": 0}
TELEGRAM_API = "https://api.telegram.org"
TEXTBELT_URL = "https://textbelt.com/text"
TEXTBELT_QUOTA = "https://textbelt.com/quota/"
SYNC = False                     # the tests deliver in the calling thread
COUNTRY_CODES = (("+44", "United Kingdom +44"), ("+353", "Ireland +353"), ("+91", "India +91"), ("+1", "United States or Canada +1"),
                 ("+61", "Australia +61"), ("+64", "New Zealand +64"), ("+33", "France +33"), ("+49", "Germany +49"), ("+34", "Spain +34"),
                 ("+971", "United Arab Emirates +971"), ("+65", "Singapore +65"), ("+27", "South Africa +27"))

# notification groups: key -> (role, label, what it covers, severity, mandatory, parent can lock, on by default, also by email)
# "also by email" is off where the portal already sends its own email for those events (so nobody gets two).
GROUPS = {
    "admin_security": ("admin", "Security alerts", "Attacks, blocks, strict mode and security changes", "critical", True, False, True, False),
    "admin_problems": ("admin", "Problems and errors", "Something went wrong and was recorded in the error log", "urgent", False, False, True, False),
    "admin_backups":  ("admin", "Backups and off-site copies", "Backups that failed or destinations switched off", "important", False, False, True, True),
    "admin_accounts": ("admin", "Accounts and temporary admins", "Temporary admins, failsafe accounts and account problems", "important", False, False, True, True),
    "admin_system":   ("admin", "Upgrades, certificates and restarts", "Upgrades, HTTPS certificates and anything that needs a restart", "info", False, False, True, True),
    "admin_content":  ("admin", "Restored versions", "Someone restored an earlier version of a question file", "info", False, False, False, True),
    "parent_work":    ("parent", "Work handed in or ended early", "When your child hands in work or ends a test early", "important", False, False, True, False),
    "parent_marks":   ("parent", "Marking and corrections", "Marks given, Claude's marking and corrections to check", "important", False, False, True, True),
    "parent_set":     ("parent", "Tests and timetables set", "Tests, surprise tests and timetables set for your child", "info", False, False, True, True),
    "parent_account": ("parent", "Your account and Claude use", "Your account's security and your family's Claude use", "important", True, False, True, True),
    "student_work":   ("student", "Work set and due reminders", "New work, changes to it and reminders before it's due", "important", False, True, True, True),
    "student_marks":  ("student", "Marks and feedback ready", "When your work has been marked and corrections checked", "important", False, True, True, False),
    "student_account": ("student", "Account and security", "Your account's security", "critical", True, False, True, True),
}


def role_groups(role):
    return [k for k, v in GROUPS.items() if v[0] == role]


# ---------------------------------------------------------------- AES-256-GCM for destinations (D38-5)
_KEYS = {}
_lock = threading.Lock()


def db_path_of(con):
    try:
        return con.execute("PRAGMA database_list").fetchone()[2]
    except Exception:
        return ""


def _key(con):
    path = db_path_of(con)
    with _lock:
        if path in _KEYS: return _KEYS[path]
    s = db.get_settings(con, path)
    try: raw = base64.b64decode(s.get("channel_aes_key") or "")
    except ValueError: raw = b""
    if len(raw) != 32:
        stored = con.execute("SELECT value FROM settings WHERE key = 'channel_aes_key'").fetchone()
        if stored and stored[0]: raise RuntimeError("The channel key can't be read")      # never replace a key that exists: that would lose every destination
        raw = os.urandom(32); db.set_setting(con, "channel_aes_key", base64.b64encode(raw).decode(), path)
    with _lock: _KEYS[path] = raw
    return raw


def forget_keys():
    with _lock: _KEYS.clear()


def seal(con, value, aad):
    """'g1:' + base64(nonce + ciphertext). aad (account and channel) binds the value to its row, so it can't be moved to another account."""
    if not value: return ""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    n = os.urandom(12)
    return "g1:" + base64.b64encode(n + AESGCM(_key(con)).encrypt(n, str(value).encode("utf-8"), aad.encode())).decode()


def unseal(con, stored, aad):
    if not stored or not str(stored).startswith("g1:"): return ""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        raw = base64.b64decode(stored[3:])
        return AESGCM(_key(con)).decrypt(raw[:12], raw[12:], aad.encode()).decode("utf-8")
    except Exception:
        return ""


def aad(uid, channel): return f"{int(uid)}:{channel}"


# ---------------------------------------------------------------- single-use codes and links (V38-B2)
# The version 36 store (one_time_tokens, studyportal/v36.py): link and code kept only as keyed hashes (HMAC with the portal's pepper),
# an expiry, 5 wrong codes and it's cancelled, a newer one replaces the older, and each works once. Version 38 adds these purposes.
PURPOSE_MINUTES = {"signin_code": 5, "channel_verify": 10, "tg_bind": 15, "email_verify": 48 * 60}


def _register_purposes():
    from . import v36
    v36.PURPOSES.update(PURPOSE_MINUTES); v36.DIGITS.update({k: 6 for k in PURPOSE_MINUTES})


_register_purposes()


def _dd(con): return db.data_dir_of(db_path_of(con))


def issue(con, user_id, purpose, meta="", ip=""):
    """(link token, 6-digit code) for one purpose; only their hashes are stored. meta (never a secret) says what the code is for."""
    from . import v36
    link, code = v36.issue_token(con, _dd(con), user_id, purpose, ip)
    if meta: con.execute("UPDATE one_time_tokens SET meta = ? WHERE id = (SELECT MAX(id) FROM one_time_tokens WHERE user_id = ? AND purpose = ?)", (meta, user_id, purpose))
    return link, code


def check(con, user_id, purpose, code):
    """(True, meta) for the right code (used up at once); otherwise (False, state): missing, used, replaced, locked, expired or wrong."""
    from . import v36
    r = v36.find_token(con, _dd(con), purpose, user_id=user_id)
    ok, st = v36.check_code(con, _dd(con), r, code)
    return (True, (r["meta"] if "meta" in r.keys() else "") or "") if ok else (False, st)


def redeem(con, purpose, link):
    """The token row for a link (used up at once), or None when it's unknown, used, replaced, locked or expired."""
    from . import v36
    r = v36.find_token(con, _dd(con), purpose, link=link)
    if v36.token_state(r) != "ok": return None
    n = con.execute("UPDATE one_time_tokens SET consumed_at = ?, status = 'used' WHERE id = ? AND consumed_at IS NULL", (db.now(), r["id"])).rowcount
    return r if n == 1 else None


def pending(con, user_id, purpose):
    from . import v36
    r = v36.find_token(con, _dd(con), purpose, user_id=user_id)
    return r if v36.token_state(r) == "ok" else None


def pending_link(con, purpose, link):
    """The token row for a link that still works, without using it up (a GET only shows a button)."""
    from . import v36
    r = v36.find_token(con, _dd(con), purpose, link=link)
    return r if v36.token_state(r) == "ok" else None


# ---------------------------------------------------------------- each person's channels
def hint(channel, value):
    v = str(value or "")
    if channel == "telegram": return "chat ending " + v[-3:] if v else ""
    if channel == "ntfy": return v[:7] + "…" if v else ""
    if channel == "sms_textbelt": return (v[:3] + " •••• " + v[-3:]) if len(v) > 6 else ""
    if channel == "email" and "@" in v: n, d = v.split("@", 1); return n[:2] + "•••@" + d
    return ""


def row(con, uid, channel):
    return con.execute("SELECT * FROM user_channels WHERE user_id = ? AND channel = ?", (uid, channel)).fetchone()


def _ensure(con, uid, channel):
    if not row(con, uid, channel):
        con.execute("INSERT OR IGNORE INTO user_channels(user_id, channel, enabled, verified, created_at, updated_at) VALUES (?,?,?,0,?,?)",
                    (uid, channel, DEFAULT_ON[channel], db.now(), db.now()))


def destination(con, user, channel):
    """Where to send for this person and channel ('' when not connected). Email is the account's own address."""
    if channel == "email": return (user["email"] or "").strip()
    r = row(con, user["id"], channel)
    return unseal(con, r["dest"], aad(user["id"], channel)) if r and r["dest"] else ""


def verified(con, user, channel):
    if channel == "email":
        return bool((user["email"] or "").strip()) and bool(user["email_verified"] if "email_verified" in user.keys() else 1)
    r = row(con, user["id"], channel)
    return bool(r and r["verified"] and r["dest"])


def enabled(con, user, channel):
    r = row(con, user["id"], channel)
    return bool(r["enabled"]) if r else bool(DEFAULT_ON[channel])


def connect(con, uid, channel, value, is_verified):
    """Stores a destination, sealed. A new destination starts unverified unless is_verified."""
    _ensure(con, uid, channel)
    con.execute("UPDATE user_channels SET dest = ?, dest_hint = ?, verified = ?, verified_at = ?, enabled = 1, updated_at = ?, last_error = NULL WHERE user_id = ? AND channel = ?",
                (seal(con, value, aad(uid, channel)), hint(channel, value), 1 if is_verified else 0, db.now() if is_verified else None, db.now(), uid, channel))


def mark_verified(con, uid, channel):
    con.execute("UPDATE user_channels SET verified = 1, verified_at = ?, enabled = 1, updated_at = ? WHERE user_id = ? AND channel = ?", (db.now(), db.now(), uid, channel))


def set_enabled(con, uid, channel, on):
    _ensure(con, uid, channel)
    con.execute("UPDATE user_channels SET enabled = ?, updated_at = ? WHERE user_id = ? AND channel = ?", (1 if on else 0, db.now(), uid, channel))


def disconnect(con, uid, channel):
    _ensure(con, uid, channel)
    con.execute("UPDATE user_channels SET dest = NULL, dest_hint = NULL, verified = 0, verified_at = NULL, enabled = 0, updated_at = ? WHERE user_id = ? AND channel = ?",
                (db.now(), uid, channel))


def offered_raw(s):
    """The channels an admin has switched on (setting channels_on), whether or not their sender is set up yet."""
    v = s.get("channels_on")
    on = {c.strip() for c in (v if v is not None else ",".join(CHANNELS)).split(",") if c.strip()}
    return [c for c in CHANNELS if c in on]


def offered(s):
    """The channels an admin has made available (settings channels_on and the shared senders)."""
    on = set(offered_raw(s))
    out = []
    for c in CHANNELS:
        if c not in on: continue
        if c == "telegram" and not s.get("telegram_bot_token"): continue
        if c == "email":
            from . import mailer
            if not mailer.configured(s): continue
        out.append(c)
    return out


def overview(con, s, user):
    """One row per channel for the person's page."""
    out = []
    for c in CHANNELS:
        r = row(con, user["id"], c)
        out.append({"key": c, "name": NAMES[c], "offered": c in offered(s), "enabled": enabled(con, user, c), "verified": verified(con, user, c),
                    "hint": hint("email", user["email"]) if c == "email" else (r["dest_hint"] if r else ""), "last_error": (r["last_error"] if r else "") or "",
                    "last_ok": (r["last_ok_at"] if r else "") or "", "connected": bool((user["email"] or "").strip()) if c == "email" else bool(r and r["dest"])})
    return out


# ---------------------------------------------------------------- sign-in codes by message (a separate sign-in setting, D38-6)
OTP_CHANNEL = {"telegram": "telegram", "ntfy": "ntfy", "textbelt": "sms_textbelt"}


def code_route_ok(s, ch):
    """Whether sign-in codes may go this way: never over a public ntfy topic (an access token must be set, so the topic is protected),
    never with the free Textbelt key, never by the retired Paid SMS (D38-4, D38-6)."""
    if ch == "telegram": return bool(s.get("telegram_bot_token"))
    if ch == "ntfy": return bool(s.get("ntfy_token"))
    if ch == "textbelt": return not free_textbelt(s)
    return False


def open_target(con, user):
    """The sign-in code destination: sealed since 38.0 (D38-5); a value saved before is read as it is until it's sealed."""
    t = user["otp_target"] if "otp_target" in user.keys() else ""
    if not t: return ""
    return unseal(con, t, aad(user["id"], "otp")) if str(t).startswith("g1:") else t


def migrate_legacy(con, path=None):
    """Once, after the upgrade to 38.0: copies confirmed Telegram chats and phone numbers into the person's channels (sealed), and seals
    every sign-in code destination in place. Nothing is deleted. ntfy topics chosen before 38.0 may be guessable (V38-B4), so they aren't
    copied and aren't used for sign-in codes any more; the people concerned set ntfy up again. Returns what it did."""
    if con.execute("SELECT 1 FROM settings WHERE key = 'channels_migrated'").fetchone(): return None
    if not {"user_channels"} <= {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}: return None
    done = {"telegram": 0, "sms_textbelt": 0, "sealed": 0, "ntfy_reset": 0}
    for u in con.execute("SELECT * FROM users").fetchall():
        ch, tgt = u["otp_channel"], (u["otp_target"] or "")
        plain = tgt if tgt and not tgt.startswith("g1:") else ""
        if ch == "telegram" and re.fullmatch(r"-?\d{5,15}", plain or ""):
            if not row(con, u["id"], "telegram") or not row(con, u["id"], "telegram")["dest"]: connect(con, u["id"], "telegram", plain, True); done["telegram"] += 1
        elif ch == "textbelt" and re.fullmatch(r"\+\d{8,15}", plain or ""):
            if not row(con, u["id"], "sms_textbelt") or not row(con, u["id"], "sms_textbelt")["dest"]:
                connect(con, u["id"], "sms_textbelt", plain, True); set_enabled(con, u["id"], "sms_textbelt", False); done["sms_textbelt"] += 1
        elif ch == "ntfy" and plain:
            done["ntfy_reset"] += 1
        phone = re.sub(r"[^\d+]", "", u["phone"] or "")
        if u["sms_enabled"] and re.fullmatch(r"\+\d{8,15}", phone) and not (row(con, u["id"], "sms_textbelt") and row(con, u["id"], "sms_textbelt")["dest"]):
            connect(con, u["id"], "sms_textbelt", phone, True); set_enabled(con, u["id"], "sms_textbelt", False); done["sms_textbelt"] += 1
        if plain:
            con.execute("UPDATE users SET otp_target = ? WHERE id = ?", (seal(con, plain, aad(u["id"], "otp")), u["id"])); done["sealed"] += 1
    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('channels_migrated', ?)", (db.now(),))
    if done["ntfy_reset"]:
        db.notify(con, f"Notifications: {done['ntfy_reset']} account{'s' if done['ntfy_reset'] != 1 else ''} used ntfy for sign-in codes with a topic chosen before 38.0. "
                  "Those topics may be guessable, so codes aren't sent there any more: ask them to set up ntfy again under My account > Notifications.", "/admin/otp", audience="admin")
    return done


# ---------------------------------------------------------------- groups and parent locks
def applies(user, group):
    """Whether a group is for this account: by role (a parent with admin rights gets both sets; auditors get no admin pushes, D38-16)."""
    role = GROUPS[group][0]
    if role == "admin": return user["role"] == "admin" and (user["user_type"] or "") != "auditor" or (user["role"] == "parent" and bool(user["admin_rights"]))
    return user["role"] == role


def pref(con, uid, group):
    return con.execute("SELECT * FROM notification_prefs WHERE user_id = ? AND group_key = ?", (uid, group)).fetchone()


def wants(con, user, group):
    g_ = GROUPS[group]
    if g_[4]: return True                                         # mandatory
    p = pref(con, user["id"], group)
    if p and p["locked_by"]: return True
    return bool(p["enabled"]) if p else g_[6]


def set_pref(con, uid, group, on, locked_by=None, keep_lock=True):
    p = pref(con, uid, group)
    if p and p["locked_by"] and keep_lock and not locked_by: return False      # a parent's lock wins over the child's own choice
    lb = locked_by if locked_by else (p["locked_by"] if (p and keep_lock) else None)
    con.execute("INSERT INTO notification_prefs(user_id, group_key, enabled, locked_by, updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(user_id, group_key) DO UPDATE SET enabled = excluded.enabled, locked_by = excluded.locked_by, updated_at = excluded.updated_at",
                (uid, group, 1 if on else 0, lb, db.now()))
    return True


def lock(con, student_id, group, parent_id, on):
    """A linked parent locks a lockable student group on (the child can't switch it off), or unlocks it (the child chooses again)."""
    if not GROUPS[group][5]: return False
    if on: set_pref(con, student_id, group, True, locked_by=parent_id)
    else:
        p = pref(con, student_id, group)
        con.execute("UPDATE notification_prefs SET locked_by = NULL, updated_at = ? WHERE user_id = ? AND group_key = ?", (db.now(), student_id, group)) if p else None
    return True


def groups_for(con, user):
    out = []
    for k, (role, label, what, sev, mandatory, lockable, default_on, _e) in GROUPS.items():
        if not applies(user, k): continue
        p = pref(con, user["id"], k)
        locker = con.execute("SELECT name FROM users WHERE id = ?", (p["locked_by"],)).fetchone() if p and p["locked_by"] else None
        out.append({"key": k, "label": label, "what": what, "severity": sev, "mandatory": mandatory, "lockable": lockable, "on": wants(con, user, k),
                    "locked_by": locker["name"] if locker else ""})
    return out


# ---------------------------------------------------------------- which group a notice belongs to
def group_for(text, audience, ref=None, link=None, student_id=None):
    t = (text or "").lower(); r = ref or ""; ln = link or ""
    if audience == "admin" or (audience == "all" and not student_id):
        if t.startswith("security:"): return "admin_security"
        if t.startswith("problem:") or r.startswith("err:"): return "admin_problems"
        if r == "offsite" or "off-site" in t or "backup" in t: return "admin_backups"
        if "/admin/users" in ln or "temporary admin" in t or "failsafe" in t or "account" in t: return "admin_accounts"
        if "/admin/versions" in ln or "restored an earlier version" in t: return "admin_content"
        return "admin_system"
    if audience == "student":
        if r.startswith("marks:") or "marks are ready" in t or "correction was checked" in t: return "student_marks"
        if "security" in t or "password" in t or "sign-in" in t: return "student_account"
        return "student_work"
    if "claude use" in t or "password" in t or "security" in t: return "parent_account"
    if " finished " in t or "ended " in t or "ready for evaluation" in t: return "parent_work"
    if r.startswith(("marked:", "corrfor")) or t.startswith("marked:") or "fixed an answer" in t or "claude marked" in t: return "parent_marks"
    if "test set for" in t or "surprise test" in t or "timetable" in t: return "parent_set"
    return "parent_marks"


def recipients(con, audience, student_id):
    if audience == "admin" or (audience == "all" and not student_id):
        return con.execute("SELECT * FROM users WHERE active = 1 AND ((role = 'admin' AND COALESCE(user_type, '') != 'auditor') OR (role = 'parent' AND admin_rights = 1))").fetchall()
    if audience == "student":
        return con.execute("SELECT * FROM users WHERE id = ? AND role = 'student' AND active = 1", (student_id,)).fetchall() if student_id else []
    if student_id:
        return con.execute("SELECT u.* FROM users u JOIN parent_links l ON l.parent_id = u.id WHERE l.student_id = ? AND u.active = 1", (student_id,)).fetchall()
    return []


# ---------------------------------------------------------------- the senders
def _http(url, data=None, headers=None, method=None, timeout=15):
    req = urllib.request.Request(url, data=data, headers=dict(headers or {}), method=method or ("POST" if data is not None else "GET"))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return getattr(r, "status", 200), r.read().decode("utf-8", "replace")


def telegram_call(s, method, payload=None):
    st, body = _http(f"{TELEGRAM_API}/bot{s.get('telegram_bot_token', '')}/{method}", json.dumps(payload or {}).encode(), {"Content-Type": "application/json"})
    try: return json.loads(body or "{}")
    except ValueError: return {}


def send_telegram(s, dest, title, text, con=None):
    r = telegram_call(s, "sendMessage", {"chat_id": dest, "text": f"{title}\n\n{text}" if title else text, "protect_content": True, "disable_web_page_preview": True})
    return bool(r.get("ok")), "Sent by Telegram" if r.get("ok") else "Telegram didn't accept the message: " + str(r.get("description") or "no reason given")[:120]


def send_email(s, dest, title, text, con=None):
    from . import mailer
    return mailer.send(s, dest, title or s.get("portal_name", "Student Desk"), text)


def send_ntfy(s, dest, title, text, con=None, priority="default"):
    h = {"Title": (title or "Student Desk").encode("ascii", "replace").decode(), "Content-Type": "text/plain; charset=utf-8", "Priority": priority, "Tags": "books"}
    if s.get("ntfy_token"): h["Authorization"] = "Bearer " + s["ntfy_token"]
    st, _b = _http(f"{(s.get('ntfy_server') or 'https://ntfy.sh').rstrip('/')}/{dest}", (text or "").encode("utf-8"), h)
    return 200 <= st < 300, "Sent to the ntfy app" if 200 <= st < 300 else f"The ntfy server answered {st}"


def free_textbelt(s): return (s.get("textbelt_key") or "textbelt").strip() == "textbelt"


def textbelt_used_today(con):
    return con.execute("SELECT COUNT(*) FROM channel_sends WHERE channel = 'sms_textbelt' AND ok = 1 AND free = 1 AND substr(ts, 1, 10) = ?", (db.now()[:10],)).fetchone()[0]


def textbelt_left(con, s):
    if not free_textbelt(s): return None
    return max(0, int(s.get("textbelt_free_per_day") or 1) - textbelt_used_today(con))


def send_textbelt(s, dest, title, text, con=None):
    if free_textbelt(s) and con is not None and textbelt_left(con, s) <= 0:
        return False, "Today's free text message has already been used (the free Textbelt key sends one a day for the whole portal)."
    st, body = _http(TEXTBELT_URL, urllib.parse.urlencode({"phone": dest, "message": (text or "")[:300], "key": s.get("textbelt_key") or "textbelt"}).encode(),
                     {"Content-Type": "application/x-www-form-urlencoded"})
    try: r = json.loads(body or "{}")
    except ValueError: r = {}
    return bool(r.get("success")), "Sent by Textbelt" if r.get("success") else "Textbelt didn't send it: " + str(r.get("error") or "no reason given")[:120]


SEND = {"telegram": send_telegram, "email": send_email, "ntfy": send_ntfy, "sms_textbelt": send_textbelt}


def record(con, uid, channel, group, severity, ok, info, free=False):
    con.execute("INSERT INTO channel_sends(ts, user_id, channel, group_key, severity, ok, info, free) VALUES (?,?,?,?,?,?,?,?)",
                (db.now(), uid, channel, group, severity, 1 if ok else 0, redact(str(info or ""))[:200], 1 if free else 0))
    if ok: con.execute("UPDATE user_channels SET last_ok_at = ?, last_error = NULL WHERE user_id = ? AND channel = ?", (db.now(), uid, channel))
    else: con.execute("UPDATE user_channels SET last_error = ? WHERE user_id = ? AND channel = ?", (redact(str(info or ""))[:200], uid, channel))


def send_one(con, s, user, channel, title, text, group="direct", severity="info"):
    """Sends straight away to one verified channel of one person (tests, confirmations) and records the result."""
    dest = destination(con, user, channel)
    if not dest: return False, "That channel isn't connected yet."
    try: ok, info = SEND[channel](s, dest, title, text, con)
    except Exception as e:
        from .friendly import why
        ok, info = False, why(e, NAMES[channel])
    record(con, user["id"], channel, group, severity, ok, info, free=(channel == "sms_textbelt" and free_textbelt(s)))
    return ok, info


# ---------------------------------------------------------------- redaction (D38-5)
_REDACT = [
    (re.compile(r"/bot\d{5,12}:[A-Za-z0-9_-]{20,}"), "/bot[removed]"),
    (re.compile(r"\b\d{5,12}:[A-Za-z0-9_-]{30,}\b"), "[bot token removed]"),
    (re.compile(r"\bsd-[0-9a-f]{32}\b"), "sd-[topic removed]"),
    (re.compile(r"(?<![\w.])\+\d{8,15}\b"), "[phone removed]"),
    (re.compile(r"(?i)(\"?chat_id\"?\s*[:=]\s*\"?)-?\d{5,15}"), r"\1[removed]"),
    (re.compile(r"(?i)(key=)[A-Za-z0-9_-]{8,}"), r"\1[removed]"),
    (re.compile(r"(?i)\b(code|sign-in code)(\s*(?:is|:)\s*)\d{6}\b"), r"\1\2[removed]"),
]


def redact(text):
    t = str(text or "")
    for rx, rep in _REDACT: t = rx.sub(rep, t)
    return t


# ---------------------------------------------------------------- the dispatcher (db.notify calls this for every notice)
def _portal_link(s, link):
    base = (s.get("portal_url") or "").rstrip("/")
    return (base + link) if base and link and link.startswith("/") else ""


def plan(con, s, text, link, student_id, audience, group):
    """[(user, channel, destination)] for one notice."""
    sev = GROUPS[group][3]; out = []
    allowed = set(offered(s))
    free_left = textbelt_left(con, s) if free_textbelt(s) else None           # the free key: one text a day for the whole portal (D38-20)
    for u in recipients(con, audience, student_id):
        if not applies(u, group): continue
        if not wants(con, u, group): continue
        mine = []
        for c in CHANNELS:
            if c not in allowed or not enabled(con, u, c) or not verified(con, u, c): continue
            if c == "email" and not GROUPS[group][7]: continue
            if c == "sms_textbelt" and free_left is not None:
                if not (sev == "critical" and GROUPS[group][0] == "admin") or free_left <= 0: continue
            d = destination(con, u, c)
            if d:
                mine.append((u, c, d))
                if c == "sms_textbelt" and free_left is not None: free_left -= 1
        if not mine and sev == "critical":                        # critical: fall back to a verified email or Telegram even if switched off
            for c in ("telegram", "email"):
                if c in allowed and verified(con, u, c):
                    d = destination(con, u, c)
                    if d: mine.append((u, c, d)); break
        out += mine
    return out


def on_notice(con, text, link="", student_id=None, audience="all", level=None, ref=None, note_id=None):
    """Classifies a notice into its group and sends it to every recipient's channels (network sends happen in the background)."""
    try:
        group = group_for(text, audience, ref, link, student_id)
        if note_id: con.execute("UPDATE notifications SET grp = ? WHERE id = ?", (group, note_id))
        s = db.get_settings(con, db_path_of(con))
        if s.get("notify_channels", "1") != "1": return []
        todo = plan(con, s, text, link, student_id, audience, group)
    except Exception:
        return []
    if not todo: return []
    title = s.get("portal_name") or "Student Desk"; sev = GROUPS[group][3]; url = _portal_link(s, link)
    jobs = []
    for u, c, d in todo:
        if c == "ntfy": body = "You have a new notice in Student Desk. Open the portal to see it."          # pushes carry no content (V38-B4)
        elif c == "sms_textbelt": body = f"{title}: {text}"[:300]
        else: body = text + (f"\n\nOpen it: {url}" if url else "") + "\n\nChange what you get under My account > Notifications."
        jobs.append((u["id"], c, d, body))
    path = db_path_of(con)
    sync = SYNC or os.environ.get("STUDYDESK_NO_THREADS") == "1"

    def run():
        results = []
        for uid, c, d, body in jobs:
            try: ok, info = SEND[c](s, d, title, body, con if sync else None)
            except Exception as e:
                from .friendly import why
                ok, info = False, why(e, NAMES[c])
            results.append((uid, c, ok, info))
        try:
            c2 = con if sync else db.connect(path)
            for uid, c, ok, info in results: record(c2, uid, c, group, sev, ok, info, free=(c == "sms_textbelt" and free_textbelt(s)))
            if not sync: c2.commit(); c2.close()
        except Exception:
            pass
        return results
    if SYNC or os.environ.get("STUDYDESK_NO_THREADS") == "1": return run()
    threading.Thread(target=run, daemon=True, name="notice-delivery").start()
    return jobs


# ---------------------------------------------------------------- Telegram: deep-link binding, webhook and long polling (D38-7)
def deep_link(s, token):
    bot = (s.get("telegram_bot_username") or "").lstrip("@")
    return f"https://t.me/{bot}?start={token}" if bot else ""


def handle_update(con, s, update):
    """One update from Telegram. Only private chats count; '/start <token>' with a valid single-use token connects that chat to the account
    the token was made for; '/stop' disconnects it. Returns what happened, for the log."""
    msg = (update or {}).get("message") or {}
    chat = msg.get("chat") or {}; text = (msg.get("text") or "").strip()
    if chat.get("type") != "private" or not chat.get("id"): return "ignored"
    cid = str(chat["id"])
    m = re.fullmatch(r"/start(?:@\w+)?\s+([A-Za-z0-9_-]{16,64})", text)
    if m:
        r = redeem(con, "tg_bind", m.group(1))
        if not r:
            _reply(s, cid, "This link has expired or was already used. Open Student Desk and press Connect Telegram again."); return "expired"
        connect(con, r["user_id"], "telegram", cid, True)
        u = con.execute("SELECT name FROM users WHERE id = ?", (r["user_id"],)).fetchone()
        _reply(s, cid, f"Connected to {s.get('portal_name') or 'Student Desk'} as {u['name'] if u else 'your account'}. You'll get your notices here. Send /stop to disconnect.")
        return "connected"
    if text.split("@")[0] == "/stop":
        n = 0
        for r in con.execute("SELECT user_id, dest FROM user_channels WHERE channel = 'telegram' AND dest IS NOT NULL").fetchall():
            if unseal(con, r["dest"], aad(r["user_id"], "telegram")) == cid: disconnect(con, r["user_id"], "telegram"); n += 1
        _reply(s, cid, "Disconnected. You won't get Student Desk notices here any more." if n else "This chat isn't connected to Student Desk.")
        return "disconnected" if n else "not connected"
    _reply(s, cid, "To connect this chat, open Student Desk, go to My account > Notifications and press Connect Telegram.")
    return "help"


def _reply(s, cid, text):
    try: telegram_call(s, "sendMessage", {"chat_id": cid, "text": text, "protect_content": True})
    except Exception: pass


def webhook_url(s):
    host = (s.get("public_host") or "").strip()
    return f"https://{host}/telegram/webhook" if host and s.get("internet_mode") == "tunnel" else ""


def configure_webhook(con, s, path):
    """With a Cloudflare Tunnel and a public name: a webhook with a secret token. Otherwise no webhook, so long polling works."""
    if not s.get("telegram_bot_token"): return "no bot"
    url = webhook_url(s)
    if url:
        sec = s.get("telegram_webhook_secret") or secrets.token_urlsafe(32)
        if not s.get("telegram_webhook_secret"): db.set_setting(con, "telegram_webhook_secret", sec, path)
        r = telegram_call(s, "setWebhook", {"url": url, "secret_token": sec, "allowed_updates": ["message"], "drop_pending_updates": True})
        db.set_setting(con, "telegram_webhook_url", url if r.get("ok") else "", path)
        return "webhook" if r.get("ok") else "webhook refused: " + redact(str(r.get("description") or ""))[:100]
    telegram_call(s, "deleteWebhook", {"drop_pending_updates": False})
    db.set_setting(con, "telegram_webhook_url", "", path)
    return "polling"


_POLLING = set()


def start_polling(db_path):
    """Long polling for Telegram updates while no webhook is in use (started by serve.py, never by the tests)."""
    if db_path in _POLLING: return
    _POLLING.add(db_path)

    def loop():
        offset = 0
        while True:
            try:
                con = db.connect(db_path); s = db.get_settings(con, db_path)
                if s.get("telegram_bot_token") and webhook_url(s) != (s.get("telegram_webhook_url") or ""):
                    configure_webhook(con, s, db_path); con.commit(); s = db.get_settings(con, db_path)     # the tunnel was switched on or off
                if not s.get("telegram_bot_token") or s.get("telegram_webhook_url") or "telegram" not in offered(s):
                    con.close(); time.sleep(30); continue
                r = telegram_call(s, "getUpdates", {"offset": offset, "timeout": 25, "allowed_updates": ["message"]})
                for up in r.get("result") or []:
                    offset = max(offset, int(up.get("update_id", 0)) + 1)
                    handle_update(con, s, up)
                con.commit(); con.close()
                if not r.get("ok"): time.sleep(30)
            except Exception:
                time.sleep(30)
    threading.Thread(target=loop, daemon=True, name="telegram-polling").start()
