"""Security helpers: client IPs, the portal firewall, rate limits, scanner traps, password rules and 2-step sign-in (TOTP)."""
import base64, collections, hashlib, hmac, ipaddress, json, re, secrets, struct, threading, time, datetime
from . import db

COMMON = set("""password password1 password123 123456 1234567 12345678 123456789 1234567890 qwerty qwerty123 abc123 111111 000000 letmein welcome
iloveyou admin admin123 football monkey dragon sunshine princess master shadow trustno1 baseball superman batman starwars whatever freedom
passw0rd changeme secret login hello123 study student parent family school homework teacher chemistry biology science welcome1""".split())

def password_problems(pw, username="", min_len=8):
    p = []
    if len(pw) < min_len: p.append(f"use at least {min_len} characters")
    if pw.lower() in COMMON or pw.lower().rstrip("0123456789!") in COMMON: p.append("avoid very common passwords")
    if username and username.lower() in pw.lower(): p.append("don't include the username")
    kinds = sum(bool(re.search(r, pw)) for r in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    if min_len >= 10 and kinds < 3: p.append("mix at least three of: lower case, upper case, numbers, symbols")
    return p

# ---------------------------------------------------------------- addresses
def parse_ip(ip):
    try: return ipaddress.ip_address((ip or "").split("%")[0])
    except ValueError: return None

HOME_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10")]

def is_private(ip):
    """True for home-network addresses (RFC 1918, the laptop itself, link-local and IPv6 local addresses) only."""
    a = parse_ip(ip)
    if a is None: return False
    if getattr(a, "ipv4_mapped", None): a = a.ipv4_mapped
    return any(a in n for n in HOME_NETS if n.version == a.version)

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
    """Blocks an address. With until_admin, the block never expires: only an admin can remove it."""
    if matching_rule(con, ip, "block"): return False
    from . import timekeeper
    until = None if until_admin else (timekeeper.now() + datetime.timedelta(minutes=minutes)).isoformat(sep=" ")
    con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, expires_at, source, until_admin) VALUES (?, 'block', ?, ?, ?, 'auto', ?)", (ip, reason, db.now(), until, 1 if until_admin else 0))
    return True

def firewall_decision(con, s, ip, path):
    """Returns (allowed, reason). Localhost is always allowed so the laptop itself can never be locked out."""
    if parse_ip(ip) and parse_ip(ip).is_loopback: return True, "localhost"
    if s.get("fw_enabled", "1") != "1": return True, "firewall off"
    if matching_rule(con, ip, "allow"): return True, "allow list"
    r = matching_rule(con, ip, "block")
    if r: return False, f"blocked ({r['note'] or 'block list'})"
    mode = s.get("fw_mode", "open")
    if mode == "home" and not is_private(ip): return False, "home-network-only mode"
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

def totp_verify(secret, code, window=1):
    code = re.sub(r"\s", "", code or "")
    if not re.fullmatch(r"\d{6}", code or ""): return False
    now = time.time()
    return any(hmac.compare_digest(totp_code(secret, now + k * 30), code) for k in range(-window, window + 1))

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
