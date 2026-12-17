"""Version 36: rules shared by many pages, kept in one place so every page applies them the same way.

* Secrets never leave the portal: scrub() removes passwords, tokens, client secrets and Authorization headers from anything written to a log or shown.
* Email: the portal-wide (generic) mailbox is the only sender of automated email; is_generic_email_configured() says whether it can send.
  Who may see or change whose personal email settings is decided by email_access() (strict isolation between admins).
* One-time tokens (account activation, email sign-in codes, password resets) are stored hashed with the pepper, expire, count wrong tries and work once.
* 2-step sign-in at home: asks_at_home() and on_home_network() decide whether a code is needed.
* Off-site backups: is_provider_ready() is the single answer to "can this destination be used?"; reset_provider() clears everything a destination stored.
* Error log review (per entry) and log search with escaped, parameterised SQL LIKE.
"""
import datetime, hashlib, hmac, json, re, secrets, sqlite3
from . import db, security, timekeeper
from .fieldrules import whole_number

# =============================================================================================== secrets never leave the portal
_SENSITIVE_EXACT = {"current", "new", "confirm", "code", "pw", "pin", "key", "phone", "target"}           # 38.0: destinations too (D38-5)
_SENSITIVE_PARTS = ("password", "passphrase", "secret", "token", "api_key", "apikey", "pass_", "pass2_", "refresh", "private")


def sensitive_name(name):
    """True for a form field whose value must never be written to a log (password, current_password, new_password, confirm_password, temp_password, secrets...)."""
    n = (name or "").lower()
    return n in _SENSITIVE_EXACT or any(p in n for p in _SENSITIVE_PARTS) or n.endswith("_key")


def sensitive_values(form):
    """The values typed into sensitive fields of a request form (only long enough ones, so ordinary words aren't blanked by accident)."""
    out = []
    try:
        for k in form.keys():
            if sensitive_name(k):
                for v in form.getlist(k):
                    if v and len(v) >= 4: out.append(v)
    except Exception: pass
    return sorted(set(out), key=len, reverse=True)


_PATTERNS = [
    (re.compile(r"(?i)(authorization\s*[\"']?\s*[:=]\s*[\"']?)(?:bearer|basic|token|negotiate)?\s*[A-Za-z0-9\-._~+/=]{4,}"), r"\1[removed]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]{8,}=*"), "Bearer [removed]"),
    (re.compile(r"(?i)([\"']?\b(?:access_token|refresh_token|id_token|client_secret|device_code|password|passwd|pwd|passphrase|app_password|api_key|apikey|secret|smtp_password|"
                r"current_password|new_password|confirm_password|temp_password)\b[\"']?\s*[:=]\s*[\"']?)([^\"'&\s,;}]+)"), r"\1[removed]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}"), "[removed token]"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{8,}"), "sk-ant-[removed]"),
    (re.compile(r"\b(?:EwB|M\.C\d|1//0)[A-Za-z0-9_\-*!.$]{20,}"), "[removed token]"),          # Microsoft and Google refresh-token shapes
    (re.compile(r"\bpep1\$scrypt:[^\s\"']+"), "[removed hash]"),                                 # a stored password hash, should one ever reach a message
    (re.compile(r"\bscrypt:\d+:\d+:\d+\$[^\s\"']+"), "[removed hash]"),
    (re.compile(r"(/(?:activate|reset|set-password)/)[A-Za-z0-9_-]{8,}"), r"\1[link]"),         # single-use links (activation, reset, set-password) in a logged path or referrer
]


def scrub(text, values=()):
    """Removes secrets from text: values typed into password fields, OAuth tokens, client secrets, Authorization headers and password hashes.
    Reasons and error codes (such as AADSTS70000 or invalid_grant) are kept."""
    if text is None: return ""
    t = str(text)
    for v in sorted({v for v in values if v and len(str(v)) >= 4}, key=len, reverse=True):
        t = t.replace(str(v), "[removed]")
    for rx, rep in _PATTERNS: t = rx.sub(rep, t)
    from .channels import redact as _channel_redact                 # 38.0 (R3): bot tokens, /bot<token>/ addresses, chat IDs, topics, phone numbers, keys, codes
    return _channel_redact(t)


ERROR_CODES = re.compile(r"\b(AADSTS\d{4,6}|invalid_grant|invalid_client|invalid_request|unauthorized_client|access_denied|expired_token|consent_required|"
                         r"interaction_required|invalid_scope|authorization_pending|slow_down|server_error|temporarily_unavailable|HTTP ?[45]\d\d)\b", re.I)


def error_codes(text):
    seen = []
    for m in ERROR_CODES.findall(str(text or "")):
        if m not in seen: seen.append(m)
    return seen[:4]


# =============================================================================================== email: one sender for everything automated
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
CONTACT_ADMIN = "Email isn't set up on this portal yet, so nothing can be sent to you. Please contact the administrator."
GENERIC_FIELDS = (("smtp_host", "mail server"), ("smtp_port", "port"), ("smtp_security", "security"), ("smtp_user", "username"), ("smtp_from", "sender address"),
                  ("smtp_from_name", "sender name"), ("smtp_verify", "certificate check"), ("parent_email", "extra address for security alerts"), ("portal_url", "portal address"),
                  ("email_attach", "attach answers"), ("email_prefix", "subject prefix"))


def security_ok(sec, host):
    """SSL/TLS or STARTTLS; no encryption only for a mail relay on this laptop itself (nothing then crosses the network)."""
    return sec in ("ssl", "starttls") or (sec == "none" and (host or "").strip().lower() in LOCAL_HOSTS)


def is_generic_email_configured(s):
    """The single readiness check for the portal-wide (Generic Portal Admin) mailbox: server, port, transport security, a sender address and the app secret."""
    s = s or {}
    host = (s.get("smtp_host") or "").strip(); port = str(s.get("smtp_port") or "").strip()
    sender = (s.get("smtp_from") or s.get("smtp_user") or "").strip()
    return bool(host and not host.startswith("(") and whole_number(port) and 0 < int(port) < 65536 and security_ok(s.get("smtp_security"), host)
                and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+|[^@\s]+@localhost", sender) and s.get("smtp_password"))


def generic_record(s):
    """The generic config as one record (scope 'generic', no owner), without its secret: what pages and JSON may show."""
    return {"scope": "generic", "owner_user_id": None, "host": s.get("smtp_host", ""), "port": s.get("smtp_port", ""), "security": s.get("smtp_security", ""),
            "username": s.get("smtp_user", ""), "sender": s.get("smtp_from") or s.get("smtp_user", ""), "sender_name": s.get("smtp_from_name", ""),
            "has_secret": bool(s.get("smtp_password")), "configured": is_generic_email_configured(s)}


def is_admin_account(u):
    """An account that counts as an Admin for email isolation: an admin (including auditors) or a parent given admin rights."""
    return u is not None and (u["role"] == "admin" or (u["role"] == "parent" and bool(u["admin_rights"])))


def linked(con, parent_id, student_id):
    return con.execute("SELECT 1 FROM parent_links WHERE parent_id = ? AND student_id = ?", (parent_id, student_id)).fetchone() is not None


NONE = {"view": False, "settings": False, "secret": False, "test": False}
FULL = {"view": True, "settings": True, "secret": True, "test": True}
SETTINGS_ONLY = {"view": True, "settings": True, "secret": False, "test": False}


def email_access(con, actor, actor_caps, target):
    """What the actor may do with the target's personal email settings (enforced on the server; the page only mirrors it).
    Own account: everything. Another admin's: nothing (strict peer-admin isolation). Parent on a linked child: everything.
    Portal admin on a parent or child: non-secret settings only. Anything else: nothing."""
    if actor is None or target is None or target["role"] == "god": return dict(NONE)
    if actor["role"] != "god" and actor["id"] == target["id"]: return dict(FULL)
    if is_admin_account(target): return dict(NONE)
    utype = actor["user_type"] if "user_type" in actor.keys() else None
    if actor["role"] == "parent" and utype != "viewer" and target["role"] == "student" and linked(con, actor["id"], target["id"]): return dict(FULL)
    if "admin" in (actor_caps or set()) and target["role"] in ("parent", "student"): return dict(SETTINGS_ONLY)
    return dict(NONE)


# =============================================================================================== one-time tokens
PURPOSES = {"account_activation": 48 * 60, "email_signin": 10, "password_reset": 30, "password_set": 24 * 60}     # password_set: version 37 (set by an admin, parent or god mode)
DIGITS = {"account_activation": 6, "email_signin": 5, "password_reset": 6, "password_set": 6}
MAX_TRIES = 5


def _pepper(data_dir):
    from . import passwords
    return passwords.pepper(data_dir)


def _hash(data_dir, purpose, value):
    return hmac.new(_pepper(data_dir), f"{purpose}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()


def issue_token(con, data_dir, user_id, purpose, ip=""):
    """A new link token and code for one purpose. Any earlier unused token for the same person and purpose stops working.
    Returns (link_token, code); only their hashes are stored."""
    if purpose not in PURPOSES: raise ValueError(purpose)
    now = timekeeper.now().replace(microsecond=0)
    con.execute("UPDATE one_time_tokens SET consumed_at = ?, status = 'replaced' WHERE user_id = ? AND purpose = ? AND consumed_at IS NULL",
                (now.isoformat(sep=" "), user_id, purpose))
    link = secrets.token_urlsafe(32); code = f"{secrets.randbelow(10 ** DIGITS[purpose]):0{DIGITS[purpose]}d}"
    con.execute("INSERT INTO one_time_tokens(user_id, purpose, token_hash, code_hash, expires_at, attempts, consumed_at, status, created_at, created_ip) VALUES (?,?,?,?,?,0,NULL,'active',?,?)",
                (user_id, purpose, _hash(data_dir, purpose, "link:" + link), _hash(data_dir, purpose, "code:" + code),
                 (now + datetime.timedelta(minutes=PURPOSES[purpose])).isoformat(sep=" "), now.isoformat(sep=" "), (ip or "")[:60]))
    return link, code


def find_token(con, data_dir, purpose, link=None, user_id=None):
    """The newest unused token for this link (or this person). None if there isn't one."""
    if link:
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", link or ""): return None
        return con.execute("SELECT * FROM one_time_tokens WHERE purpose = ? AND token_hash = ? ORDER BY id DESC LIMIT 1", (purpose, _hash(data_dir, purpose, "link:" + link))).fetchone()
    if user_id is not None:
        return con.execute("SELECT * FROM one_time_tokens WHERE purpose = ? AND user_id = ? ORDER BY id DESC LIMIT 1", (purpose, user_id)).fetchone()
    return None


def token_state(row):
    """'ok', or why it can't be used: missing, used, replaced, locked, expired."""
    if row is None: return "missing"
    if row["consumed_at"]: return row["status"] if row["status"] in ("replaced", "locked") else "used"
    if (row["expires_at"] or "") < timekeeper.now().isoformat(sep=" "): return "expired"
    if (row["attempts"] or 0) >= MAX_TRIES: return "locked"
    return "ok"


def check_code(con, data_dir, row, code):
    """Checks a code against a token. A right code uses the token up; a wrong one counts, and the fifth wrong one cancels it. Returns (ok, state)."""
    st = token_state(row)
    if st != "ok": return False, st
    code = re.sub(r"\s", "", code or "")
    if re.fullmatch(r"[0-9]{4,8}", code) and hmac.compare_digest(_hash(data_dir, row["purpose"], "code:" + code), row["code_hash"]):
        n = con.execute("UPDATE one_time_tokens SET consumed_at = ?, status = 'used' WHERE id = ? AND consumed_at IS NULL", (db.now(), row["id"])).rowcount
        return (n == 1), ("ok" if n == 1 else "used")                        # a second, simultaneous use of the same code finds it already used
    tries = (row["attempts"] or 0) + 1
    con.execute("UPDATE one_time_tokens SET attempts = ?" + (", consumed_at = ?, status = 'locked'" if tries >= MAX_TRIES else "") + " WHERE id = ?",
                ((tries, db.now(), row["id"]) if tries >= MAX_TRIES else (tries, row["id"])))
    return False, "locked" if tries >= MAX_TRIES else "wrong"


TOKEN_WORDS = {"missing": "That link isn't valid. Ask for a new one.", "used": "That link or code has already been used. Ask for a new one.",
               "replaced": "A newer email was sent, so this one no longer works. Use the newest email.", "locked": "Too many wrong codes, so this link stopped working. Ask for a new one.",
               "expired": "That link or code has expired. Ask for a new one.", "wrong": "That code isn't right. Check the newest email and try again."}


# =============================================================================================== 2-step sign-in at home
HOME_CHOICES = [("", "Portal default"), ("skip", "Don't ask at home"), ("ask", "Ask at home too")]


def portal_home_policy(s): return "ask" if (s or {}).get("sec_2fa_home") == "ask" else "skip"


def asks_at_home(user, s):
    """Whether 2-step sign-in is asked for on the home network. Away from home it always is (when the account has it)."""
    v = (user["mfa_home"] if user is not None and "mfa_home" in user.keys() else None) or ""
    return (v if v in ("skip", "ask") else portal_home_policy(s)) == "ask"


FORWARD_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Connecting-IP", "True-Client-IP")


def on_home_network(ip, headers, s):
    """The home network: a private address. A request that reached the laptop itself through a proxy the portal wasn't told to trust
    (it carries forwarding headers) may have come from the internet, so it doesn't count as home."""
    if not security.is_private(ip): return False
    a = security.parse_ip(ip)
    if a is not None and a.is_loopback and (s or {}).get("trust_proxy") != "1" and (s or {}).get("internet_mode") not in ("tunnel", "both"):
        try:
            if any(headers.get(h) for h in FORWARD_HEADERS): return False
        except Exception: pass
    return True


# =============================================================================================== off-site destinations
PROVIDER_KEYS = {
    "box": ["offsite_box_client_id", "offsite_box_client_secret", "offsite_box_enterprise_id", "offsite_box_user_id", "offsite_box_folder_id", "offsite_box_account"],
    "remote": ["offsite_remote_kind", "offsite_remote_host", "offsite_remote_port", "offsite_remote_user", "offsite_remote_password", "offsite_remote_dir", "offsite_ftp_tls"],
    "smb": ["offsite_smb_path", "offsite_smb_user", "offsite_smb_password"],
    "gdrive": ["gdrive_client_id", "gdrive_client_secret", "gdrive_refresh", "gdrive_folder_id", "gdrive_folder", "gdrive_access", "gdrive_token_expiry", "gdrive_account"],
    "onedrive": ["offsite_onedrive_client_id", "offsite_onedrive_tenant", "offsite_onedrive_folder", "offsite_onedrive_refresh", "offsite_onedrive_device",
                 "offsite_onedrive_code", "offsite_onedrive_uri", "offsite_onedrive_access", "offsite_onedrive_token_expiry", "offsite_onedrive_account"],
    "folder": ["offsite_folder"],
}
OAUTH_PROVIDERS = ("onedrive", "gdrive")


def provider_keys(x):
    return PROVIDER_KEYS.get(x, []) + [f"offsite_pass_{x}", f"offsite_result_{x}", f"offsite_{x}_last_error", f"offsite_{x}_last_error_at"]


def is_provider_ready(s, x):
    """The one answer every badge, dropdown and copy target uses: switched on AND every required credential and sign-in present."""
    from . import offsite
    return x in offsite.DESTS and (s or {}).get(f"offsite_on_{x}") == "1" and offsite.ready(s or {}, x)


def ready_providers(s):
    from . import offsite
    return [x for x in offsite.DESTS if is_provider_ready(s, x)]


def reset_provider(con, path, x):
    """Removes everything a destination stored (IDs, encrypted secrets, tokens, folder, account, passphrase, results and last error) and switches it off.
    Empty-secret preservation never applies here: nothing is kept. Returns the names of the settings removed."""
    keys = provider_keys(x)
    have = [r[0] for r in con.execute(f"SELECT key FROM settings WHERE key IN ({','.join('?' * len(keys))})", keys)]
    con.execute(f"DELETE FROM settings WHERE key IN ({','.join('?' * len(keys))})", keys)
    db.set_setting(con, f"offsite_on_{x}", "0", path)
    return have


def set_provider_error(con, path, x, plain, technical="", secrets_=()):
    """Keeps a sign-in or check failure on the destination's own panel until it works again or an admin dismisses it. Secrets are removed first."""
    codes = error_codes(technical) or error_codes(plain)
    text = scrub(plain, secrets_).strip()
    if codes: text += " Error code: " + ", ".join(codes) + "."
    detail = scrub(technical, secrets_).strip()
    if detail: text += " Details: " + detail[:400]
    db.set_setting(con, f"offsite_{x}_last_error", text[:900], path)
    db.set_setting(con, f"offsite_{x}_last_error_at", timekeeper.now().strftime("%Y-%m-%d %H:%M"), path)
    return text


def clear_provider_error(con, path, x):
    db.set_setting(con, f"offsite_{x}_last_error", "", path); db.set_setting(con, f"offsite_{x}_last_error_at", "", path)


def provider_secrets(s, x):
    """The stored secret values of a destination, so they can be removed from any message about it."""
    return [s.get(k) for k in provider_keys(x) if any(w in k for w in ("secret", "refresh", "password", "access", "device", "pass_")) and s.get(k)]


# =============================================================================================== error log: review each entry
def reviews(con):
    return {r["entry_id"]: r for r in con.execute("SELECT * FROM error_reviews")}


def entry_status(e, rv, st):
    """open or resolved. A per-entry review wins; otherwise an older code-level 'resolved' covers entries up to when it was resolved."""
    r = rv.get(e.get("id"))
    if r is not None: return r["status"]
    s = (st or {}).get(e.get("code"))
    if s and s.get("state") == "resolved" and str(e.get("ts", "")) <= str(s.get("at", "")): return "resolved"
    return "open"


def flagged(entries, rv, st, serious=("system", "operation")):
    """The review queue: serious entries that are still open and whose code nobody acknowledged."""
    return [e for e in entries if e.get("kind") in serious and entry_status(e, rv, st) == "open" and (st or {}).get(e.get("code"), {}).get("state") != "acknowledged"]


def resolve(con, items, user_id, username, status="resolved"):
    """Marks entries reviewed, all in one transaction. items: [(entry_id, code)]. Returns how many."""
    now = db.now()
    con.executemany("INSERT INTO error_reviews(entry_id, code, status, reviewed_at, reviewed_by_user_id, reviewed_by) VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(entry_id) DO UPDATE SET status = excluded.status, reviewed_at = excluded.reviewed_at, reviewed_by_user_id = excluded.reviewed_by_user_id, "
                    "reviewed_by = excluded.reviewed_by", [(i, c, status, now, user_id, username) for i, c in items])
    return len(items)


# =============================================================================================== log search: parameterised, escaped SQL LIKE
def like_escape(q):
    """Makes %, _ and \\ match themselves in a LIKE pattern (used with ESCAPE '\\')."""
    return (q or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def sql_filter(rows, q, fields):
    """Keeps the rows where any of the fields contains the typed text, ignoring case. The text is passed as a bound parameter with its wildcards escaped,
    so quotes, %, _ and backslashes are matched literally and can't change the query. fields: names, or (name, function) pairs."""
    rows = list(rows); q = (q or "").strip()[:200]
    if not q or not rows: return rows
    get = [(f if callable(f) else (f[1] if isinstance(f, tuple) else (lambda r, k=f: r.get(k) if isinstance(r, dict) else r[k]))) for f in fields]
    con = sqlite3.connect(":memory:")
    try:
        con.execute(f"CREATE TABLE t (i INTEGER PRIMARY KEY, {', '.join(f'c{n} TEXT' for n in range(len(get)))})")
        con.executemany(f"INSERT INTO t VALUES (?{', ?' * len(get)})", [(i, *[str(fn(r) if fn(r) is not None else "").casefold() for fn in get]) for i, r in enumerate(rows)])
        where = " OR ".join(f"c{n} LIKE ? ESCAPE '\\'" for n in range(len(get)))
        keep = [r[0] for r in con.execute(f"SELECT i FROM t WHERE {where} ORDER BY i", ["%" + like_escape(q.casefold()) + "%"] * len(get))]
    finally: con.close()
    return [rows[i] for i in keep]


def page_of(items, page, per=100):
    try: page = max(1, int(page))
    except (TypeError, ValueError): page = 1
    pages = max(1, (len(items) + per - 1) // per); page = min(page, pages)
    return items[(page - 1) * per: page * per], page, pages
