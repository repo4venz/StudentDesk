"""Security helpers: client IPs, the portal firewall, rate limits, scanner traps, password rules and 2-step sign-in (TOTP)."""
import base64, collections, hashlib, hmac, ipaddress, json, re, secrets, struct, threading, time, datetime
from . import db

COMMON = set("""password password1 password123 123456 1234567 12345678 123456789 1234567890 qwerty qwerty123 abc123 111111 000000 letmein welcome
iloveyou admin admin123 football monkey dragon sunshine princess master shadow trustno1 baseball superman batman starwars whatever freedom
passw0rd changeme secret login hello123 study student parent family school homework teacher chemistry biology science welcome1""".split())

def password_problems(pw, username="", min_len=8, check_breach=None):
    """What's wrong with a new password, in plain words. 38.0 (D38-14): a password that otherwise passes is also checked against known
    data breaches (setting breach_check, on by default; check_breach overrides it)."""
    p = []
    if len(pw) < min_len: p.append(f"use at least {min_len} characters")
    if pw.lower() in COMMON or pw.lower().rstrip("0123456789!") in COMMON: p.append("avoid very common passwords")
    if username and username.lower() in pw.lower(): p.append("don't include the username")
    kinds = sum(bool(re.search(r, pw)) for r in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    if min_len >= 10 and kinds < 3: p.append("mix at least three of: lower case, upper case, numbers, symbols")
    if not p and (check_breach if check_breach is not None else (CURRENT or {}).get("breach_check", "1") == "1") and breached(pw)[0]:
        p.append("choose another password: this one has appeared in a data breach, so attackers try it first")
    return p


HIBP = "https://api.pwnedpasswords.com/range/"

def _hibp_fetch(prefix):
    import urllib.request
    req = urllib.request.Request(HIBP + prefix, headers={"User-Agent": "Student Desk password check", "Add-Padding": "true"})
    with urllib.request.urlopen(req, timeout=4) as r: return r.read().decode("utf-8", "replace")

HIBP_FETCH = _hibp_fetch          # replaced by a fake in the tests

def breached(pw):
    """(True or False, 'online' or 'offline'). Have I Been Pwned's range check: only the first 5 characters of the password's SHA-1 leave
    the laptop, never the password or its full hash. Without the internet, the bundled list of very common passwords is used."""
    h = hashlib.sha1((pw or "").encode("utf-8")).hexdigest().upper(); pre, rest = h[:5], h[5:]
    try:
        body = HIBP_FETCH(pre)
    except Exception:
        return (pw or "").lower() in COMMON, "offline"
    for line in (body or "").splitlines():
        suf, _, n = line.strip().partition(":")
        if suf.upper() == rest and n.strip() not in ("", "0"): return True, "online"
    return False, "online"

# ---------------------------------------------------------------- addresses
def parse_ip(ip):
    try: return ipaddress.ip_address((ip or "").split("%")[0])
    except ValueError: return None

HOME_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10")]   # before 38.0; kept for reference
CURRENT = {}          # 38.0: the settings of the request being handled (for the home range); set by the app for each request

def is_private(ip):
    """True for the laptop itself or an address inside the home network range (setting home_cidrs, default 192.168.0.0/16).
    For a request, use at_home(): it also knows whether the request came through the Cloudflare Tunnel."""
    from . import origin
    return origin.in_home(ip, CURRENT)

def at_home():
    """The request being handled comes from the laptop or the home network (never through the tunnel; see studyportal/origin.py)."""
    try:
        from flask import g, has_request_context
        return has_request_context() and g.get("origin") in ("laptop", "home")
    except Exception:
        return False

def on_laptop():
    try:
        from flask import g, has_request_context
        return has_request_context() and g.get("origin") == "laptop"
    except Exception:
        return False

def in_cidrs(ip, cidrs):
    a = parse_ip(ip)
    if not a: return False
    for c in cidrs:
        try:
            if a in ipaddress.ip_network(c.strip(), strict=False): return True
        except ValueError: continue
    return False

def valid_cidr(c):
    try: ipaddress.ip_network(c.strip(), strict=False); return True
    except ValueError: return False

# ---------------------------------------------------------------- firewall rules (stored in ip_rules)
def rules(con, action):
    return con.execute("SELECT * FROM ip_rules WHERE action = ? AND (expires_at IS NULL OR expires_at > ?) ORDER BY id DESC", (action, db.now())).fetchall()

def matching_rule(con, ip, action):
    for r in rules(con, action):
        if in_cidrs(ip, [r["cidr"]]): return r
    return None

def ban(con, ip, minutes, reason, until_admin=False):
    """Blocks an address. With until_admin, the block never expires: only an admin can remove it. True only for the request that added
    the rule: that one writes the audit line and raises the alert. V38-B54 (SD-049): it takes the write lock before it looks, so the
    requests of one flood (each on its own connection, all at once) add one rule between them, not one each."""
    mine = not con.in_transaction
    db.begin_write(con)
    if matching_rule(con, ip, "block"):
        if mine: con.commit()           # nothing else was in it: give the write lock back at once (the request may still build a page)
        return False
    from . import timekeeper
    until = None if until_admin else (timekeeper.now() + datetime.timedelta(minutes=minutes)).isoformat(sep=" ")
    con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, expires_at, source, until_admin) VALUES (?, 'block', ?, ?, ?, 'auto', ?)", (ip, reason, db.now(), until, 1 if until_admin else 0))
    return True

def firewall_decision(con, s, ip, path, origin=None):
    """Returns (allowed, reason). The laptop itself is always allowed so it can never be locked out. origin (laptop, home or internet)
    comes from studyportal/origin.py; without it, the address alone decides (as before 38.0)."""
    if origin is None:
        a = parse_ip(ip); origin = "laptop" if a is not None and a.is_loopback else ("home" if is_private(ip) else "internet")
    if origin == "laptop": return True, "localhost"
    if s.get("fw_enabled", "1") != "1": return True, "firewall off"
    if matching_rule(con, ip, "allow"): return True, "allow list"
    r = matching_rule(con, ip, "block")
    if r: return False, f"blocked ({r['note'] or 'block list'})"
    mode = s.get("fw_mode", "open")
    if mode == "home" and origin == "internet": return False, "home-network-only mode"
    if mode == "allowlist": return False, "not on the allow list"
    return True, "ok"

# ---------------------------------------------------------------- rate limiting (in memory)
class RateLimiter:
    def __init__(self): self.hits = collections.defaultdict(collections.deque); self.lock = threading.Lock()
    def hit(self, key, limit, window=60):
        now = time.time()
        with self.lock:
            q = self.hits[key]
            while q and q[0] < now - window: q.popleft()
            q.append(now)
            return len(q) <= limit, len(q)

TRAPS = re.compile(r"^/(wp-admin|wp-login\.php|wp-content|wordpress|xmlrpc\.php|\.env|\.git|\.aws|\.ssh|phpmyadmin|pma|myadmin|admin\.php|administrator|"
                   r"cgi-bin|boaform|hnap1|actuator|vendor/phpunit|server-status|config\.php|setup\.php|shell|owa|autodiscover|solr|jenkins|manager/html|"
                   r"\.well-known/security\.txt\.php|.*\.(php|asp|aspx|jsp|cgi)$)", re.I)

def is_trap(path): return bool(TRAPS.match(path or ""))

# ---------------------------------------------------------------- 2-step sign-in (TOTP, RFC 6238)
def totp_secret(): return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")

def totp_code(secret, t=None, step=30, digits=6):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    counter = int((t if t is not None else time.time()) // step)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return str((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits)

TOTP_USED = {}                      # 38.0: (account id, secret fingerprint) -> the last 30-second step whose code was accepted (replay guard)
_totp_lock = threading.Lock()

def totp_verify(secret, code, window=1, who=None):
    """True when the code matches now (one step either side). With who (an account id), a code that was already used, or an older one,
    is refused, so a code seen over someone's shoulder can't be used again inside its 90 seconds."""
    code = re.sub(r"\s", "", code or "")
    if not secret or not re.fullmatch(r"[0-9]{6}", code or ""): return False
    now = time.time(); base = int(now // 30)
    for k in range(-window, window + 1):
        if hmac.compare_digest(totp_code(secret, now + k * 30), code):
            if who is None: return True
            key = (who, hashlib.sha256(secret.encode()).hexdigest()[:16])
            with _totp_lock:
                if TOTP_USED.get(key, -1) >= base + k: return False
                if len(TOTP_USED) > 5000: TOTP_USED.clear()
                TOTP_USED[key] = base + k
            return True
    return False

def otpauth_uri(secret, account, issuer="Student Desk"):
    from urllib.parse import quote
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}&digits=6&period=30"

def new_recovery_codes(n=8):
    codes = ["-".join(secrets.token_hex(2) for _ in range(3)) for _ in range(n)]
    return codes, json.dumps([hashlib.sha256(c.encode()).hexdigest() for c in codes])

def use_recovery_code(stored_json, code):
    hashes = json.loads(stored_json or "[]"); h = hashlib.sha256((code or "").strip().lower().encode()).hexdigest()
    if h in hashes:
        hashes.remove(h); return True, json.dumps(hashes)
    return False, stored_json

def hash_token(t): return hashlib.sha256(t.encode()).hexdigest()
