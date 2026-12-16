"""One table of limits for every box in the portal, used twice: the browser gets a matching maxlength (and the right box type),
and the server refuses anything longer or in the wrong shape, in plain words, before any page saves it. Students' answers, working
and drawings aren't limited here (they have their own handling), so nothing a child writes is ever cut short."""
import re

LIMITS = {
    "name": 120, "username": 40, "new_username": 40, "description": 500, "email": 254, "parent_email": 1000, "smtp_from": 254, "smtp_user": 254, "phone": 20,
    "year": 20, "year_custom": 20, "portal_name": 80, "portal_url": 300, "portal_fqdn": 253, "public_host": 253, "smtp_host": 253, "host": 253, "ntfy_server": 300,
    "sms_webhook_url": 500, "smb_path": 300, "user": 128, "smb_user": 128, "folder": 300, "gdrive_folder": 200, "tz_custom": 64, "srv_custom": 500, "target": 254,
    "client_id": 200, "gdrive_client_id": 200, "enterprise_id": 30, "folder_id": 30, "user_id": 30, "note": 200, "title": 200, "sms_twilio_sid": 64, "sms_twilio_from": 20,
    "port": 5, "smtp_port": 5, "public_port": 5, "offsite_every_days": 4, "offsite_keep_days": 4, "backup_every_days": 4, "backup_keep_days": 4, "minutes": 6, "custom_marks": 4, "seed": 10,
    "susp_2fa_max": 4, "susp_forbidden_max": 4, "q": 200, "code": 60, "cap": 6,
}
SECRETS = ("password", "new", "new_password", "smtp_password", "passphrase", "client_secret", "gdrive_client_secret", "smb_password", "sms_twilio_token",
           "sms_webhook_secret", "telegram_bot_token", "textbelt_key", "claude_key", "api_key", "key", "token", "duckdns_token")
SECRET_MAX = 256
TYPE_MAX = {"text": 200, "search": 200, "email": 254, "url": 2048, "tel": 20, "password": SECRET_MAX}
TEXTAREA_MAX = 5000
SAFETY_MAX = 200000          # for fields not in the table: only stops abuse, never a real entry
FREE = re.compile(r"^(q\d+|w\d+|d\d+|t\d+|text\d*|answer\d*|working\d*|drawing\d*|shared\d*|opt\w*|model\w*|feedback\d*|prompt|body|html|data|svg)$")   # children's answers, question editing: not limited here
LABELS = {"name": "The name", "username": "The username", "new_username": "The username", "description": "The description", "email": "The email address", "parent_email": "The alert addresses",
          "phone": "The phone number", "note": "The note", "title": "The title", "portal_name": "The portal name", "portal_url": "The portal address", "port": "The port", "smtp_port": "The port",
          "public_port": "The port", "smb_path": "The NAS folder", "host": "The server name", "folder": "The folder", "q": "The search"}
EMAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+")
FORMATS = {
    "phone": (re.compile(r"\+?[0-9][0-9 ()\-]{5,18}"), "The phone number can use digits, spaces, brackets, dashes and a leading +, for example +44 7700 900123."),
    "email": (EMAIL, "Enter an email address, like name@example.com."),
    "smtp_from": (EMAIL, "Enter the sending email address, like portal@example.com."),
    "parent_email": (re.compile(r"\s*[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+(\s*[,;]\s*[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+)*\s*"), "Enter email addresses separated by commas, like a@example.com, b@example.com."),
    "port": (re.compile(r"[0-9]{1,5}"), "The port is a number from 1 to 65535, for example 587."),
    "smtp_port": (re.compile(r"[0-9]{1,5}"), "The port is a number from 1 to 65535, for example 587."),
    "public_port": (re.compile(r"[0-9]{1,5}"), "The port is a number from 1 to 65535, for example 443."),
}
TICK_NAMES = {"email"}          # fields that are also tick boxes on some forms ("email the child about this test")
SKIP_ENDPOINTS = {"login", "login_code", "login_2fa", "setup", "help_ask", "save_answers", "autosave"}


def whole_number(v):
    """True for a non-empty run of ASCII digits 0-9, so int(v) always works. (str.isdigit() is also true for "²", "³" and other
    digits that int() refuses, which turned crafted values into errors, SD-004.)"""
    return isinstance(v, str) and v.isascii() and v.isdigit()


def limit(name, typ="text", tag="input"):
    if FREE.match(name or ""): return None
    if name in LIMITS: return LIMITS[name]
    if name in SECRETS or (name or "").startswith(("pass_", "pass2_")) or typ == "password": return SECRET_MAX
    if tag == "textarea": return TEXTAREA_MAX
    return TYPE_MAX.get(typ)


def problems(form, endpoint):
    """Plain-language reasons a form can't be saved, before any page sees it (empty when it's fine).
    Fields in the table get their exact limit and shape; secrets 256 characters; anything else only a generous safety cap."""
    if endpoint in SKIP_ENDPOINTS: return []
    out = []
    for name in form:
        if FREE.match(name or ""): continue
        n = LIMITS.get(name) or (SECRET_MAX if (name in SECRETS or name.startswith(("pass_", "pass2_"))) else SAFETY_MAX)
        for v in form.getlist(name):
            if len(v) > n: out.append(f"{LABELS.get(name, 'One of the boxes')} can be at most {n} characters (it had {len(v)})."); break
            if v.strip() and name in FORMATS and not (name in TICK_NAMES and v.strip().lower() in ("1", "0", "on", "off", "yes", "no")):   # only a tick box that shares a name is exempt
                rx, msg = FORMATS[name]
                if not rx.fullmatch(v.strip()) or (name.endswith("port") and not (1 <= int(v.strip()) <= 65535)): out.append(msg); break
    return out


TAG = re.compile(r"<(input|textarea)\b([^>]*?)(/?)>", re.I)
ATTR = lambda a, k: (re.search(rf'\b{k}="([^"]*)"', a) or [None, None])[1]


def add_limits(page):
    """Gives every box without one a maxlength from the table, and email boxes the email type."""
    def fix(m):
        tag, attrs, slash = m.group(1).lower(), m.group(2), m.group(3)
        typ = (ATTR(attrs, "type") or ("textarea" if tag == "textarea" else "text")).lower(); name = ATTR(attrs, "name") or ""
        if typ in ("hidden", "checkbox", "radio", "submit", "button", "file", "date", "time", "datetime-local", "color", "range", "number", "image", "reset"): return m.group(0)
        if name == "parent_email" and typ == "text": attrs = re.sub(r'\btype="text"', 'type="email" multiple', attrs) if 'type="text"' in attrs else attrs + ' type="email" multiple'
        if re.search(r"\bmaxlength=", attrs, re.I) or re.search(r"\breadonly\b", attrs): return f"<{m.group(1)}{attrs}{slash}>"
        n = limit(name, typ, tag)
        return f"<{m.group(1)}{attrs} maxlength=\"{n}\"{slash}>" if n else f"<{m.group(1)}{attrs}{slash}>"
    return TAG.sub(fix, page)
