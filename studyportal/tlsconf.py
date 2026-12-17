"""Which sockets the portal listens on, and the live HTTPS certificates (HTTPS work, decisions D2, D4 and D5 in HTTPS_ASSESSMENT.md).

Listeners (serve.py starts them):
* home HTTP:   the address and port on Admin > Network (`bind_host`, `port`), as before.
* home HTTPS:  `home_https_port` when HTTPS is on. Left empty (as on every portal before this change), HTTPS replaces HTTP on `port`.
* internet:    direct (the router forwards ports 80 and 443 to this laptop; DuckDNS or the family's own domain): HTTPS on `internet_https_port` (443) and, unless switched off,
               HTTP on `internet_http_port` (80). Every request on these counts as the internet (origin "inet").
* tunnel:      127.0.0.1:`tunnel_port` for cloudflared, HTTPS with the internet certificate when `tunnel_https` is on.

Internet HTTPS can't be switched off: the internet HTTPS listener runs whenever direct internet access is on, and it never starts
without a working internet certificate (fails closed). Certificates are reloaded in place when they change (renewal, upload, undo),
so no restart is needed for a new certificate.
"""
import os, ssl, threading, time

HOME_TAGS = ("lan",)
MODES = ("off", "tunnel", "direct", "both", "forward")      # forward: the older setup (the router sends the internet to the home port); kept working
MODE_NAMES = {"off": "Off (home network only)", "tunnel": "Cloudflare Tunnel", "direct": "Direct (the portal's own internet ports)",
              "both": "Cloudflare Tunnel and direct", "forward": "Router to the home port (older setup)"}
HTTP_POLICIES = ("redirect", "off", "allow")


def port_of(v, default=None):
    try:
        p = int(str(v).strip())
    except (TypeError, ValueError):
        return default
    return p if 1 <= p <= 65535 else default


def direct_on(s): return (s or {}).get("internet_mode") in ("direct", "both")
def tunnel_on(s): return (s or {}).get("internet_mode") in ("tunnel", "both")
def internet_on(s): return (s or {}).get("internet_mode") in ("tunnel", "direct", "both", "forward")
def http_policy(s):
    v = (s or {}).get("internet_http") or "redirect"
    return v if v in HTTP_POLICIES else "redirect"


def home_https_separate(s, port=None):
    """The home HTTPS port when it is its own port (HTTP stays on `port`), else None."""
    if (s or {}).get("https") != "1": return None
    hp = port_of(s.get("home_https_port"))
    port = port if port is not None else port_of(s.get("port"), 5000)
    return hp if hp and hp != port else None


def home_scheme(s):
    """The scheme on the home port (`port`): https only when HTTPS is on and shares that port (the way it worked before)."""
    return "https" if (s or {}).get("https") == "1" and home_https_separate(s) is None else "http"


def slot_pair(s, slot):
    if slot == "home": return s.get("cert_file") or "", s.get("key_file") or ""
    return s.get("internet_cert_file") or "", s.get("internet_key_file") or ""


def plan(s, port=None, host=None):
    """(listeners, notes). Each listener: {name, host, port, tls: None | 'home' | 'internet', tag: 'lan' | 'inet' | 'tunnel', label}.
    The first is the main (home) listener. Clashing ports are left out with a note for admins."""
    s = s or {}
    host = host or s.get("bind_host") or "0.0.0.0"
    port = port if port is not None else port_of(s.get("port"), 5000)
    out, notes = [], []
    sep = home_https_separate(s, port)
    if s.get("https") == "1" and sep is None:
        out.append(dict(name="home", host=host, port=port, tls="home", tag="lan", label="Home network (HTTPS)"))
    else:
        out.append(dict(name="home", host=host, port=port, tls=None, tag="lan", label="Home network (HTTP)"))
        if sep: out.append(dict(name="home-https", host=host, port=sep, tls="home", tag="lan", label="Home network (HTTPS)"))
    if direct_on(s):
        out.append(dict(name="internet-https", host="0.0.0.0", port=port_of(s.get("internet_https_port"), 443), tls="internet", tag="inet", label="Internet (HTTPS)"))
        if http_policy(s) != "off":
            out.append(dict(name="internet-http", host="0.0.0.0", port=port_of(s.get("internet_http_port"), 80), tls=None, tag="inet", label="Internet (HTTP)"))
    if tunnel_on(s):
        out.append(dict(name="tunnel", host="127.0.0.1", port=port_of(s.get("tunnel_port"), 5081), tls="internet" if s.get("tunnel_https") == "1" else None,
                        tag="tunnel", label="Cloudflare Tunnel (for cloudflared)"))
    kept, used = [], {}
    for l in out:
        if l["port"] in used:
            notes.append(f"{l['label']} wasn't started: port {l['port']} is already used by {used[l['port']]}. Choose different ports on Admin > Network.")
            continue
        used[l["port"]] = l["label"]; kept.append(l)
    return kept, notes


def port_problems(values, current_port=None):
    """Problems with a set of ports an admin wants to save: {label: port text}. Ports must be whole numbers, home ports 1024-65535,
    and no two listeners may share a port."""
    probs, seen = [], {}
    for label, (v, low) in values.items():
        if v in ("", None): continue
        p = port_of(v)
        if p is None or p < low:
            probs.append(f"{label} must be a number from {low} to 65535."); continue
        if p in seen: probs.append(f"{label} and {seen[p]} can't both use port {p}.")
        else: seen[p] = label
    return probs


def context(cert_file, key_file):
    """A server TLS context: TLS 1.2 or newer, the library's modern ciphers, no compression or renegotiation."""
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.options |= getattr(ssl, "OP_NO_COMPRESSION", 0) | getattr(ssl, "OP_NO_RENEGOTIATION", 0) | getattr(ssl, "OP_CIPHER_SERVER_PREFERENCE", 0)
    ctx.load_cert_chain(cert_file, key_file)
    return ctx


# ---------------------------------------------------------------------------- live certificates (hot reload)
LIVE = {}                       # slot -> list of adapters (objects with a .context) serving that slot
SERVING = {}                    # port -> listener name, for every listener running in this process
STAMP = {}                      # slot -> (cert path, key path, mtimes) last loaded
_lock = threading.Lock()


def _stamp(cf, kf):
    try: return (os.path.abspath(cf), os.path.abspath(kf), os.path.getmtime(cf), os.path.getmtime(kf), os.path.getsize(cf), os.path.getsize(kf))
    except (OSError, TypeError): return None


def adapter(slot, cert_file, key_file):
    """A cheroot TLS adapter whose certificate can be swapped while it runs."""
    from cheroot.ssl.builtin import BuiltinSSLAdapter
    a = BuiltinSSLAdapter(cert_file, key_file)
    a.context = context(cert_file, key_file)
    with _lock:
        LIVE.setdefault(slot, []).append(a); STAMP[slot] = _stamp(cert_file, key_file)
    return a


def register(slot, holder, cert_file, key_file):
    """Registers anything with a .context attribute (tests use a plain object) for reloads of a slot."""
    with _lock:
        LIVE.setdefault(slot, []).append(holder); STAMP[slot] = _stamp(cert_file, key_file)


def serving(port):
    """The name of the listener this process runs on a port, or None (Let's Encrypt's web check then needs its own small server)."""
    return SERVING.get(port_of(port))


def forget(slot=None):
    with _lock:
        if slot is None: LIVE.clear(); STAMP.clear()
        else: LIVE.pop(slot, None); STAMP.pop(slot, None)


def reload(slot, cert_file, key_file, force=False):
    """Loads a slot's certificate into every live listener using it, if it changed. Returns 'reloaded', 'same', 'idle' (no listener
    uses the slot) or 'failed: <reason>' (the old certificate stays in use)."""
    with _lock: holders = list(LIVE.get(slot, ()))
    if not holders: return "idle"
    st = _stamp(cert_file, key_file)
    if st is None: return "failed: the certificate files are missing"
    if not force and STAMP.get(slot) == st: return "same"
    try: ctx = context(cert_file, key_file)
    except (ssl.SSLError, OSError, ValueError) as e:
        return "failed: the certificate and key couldn't be loaded together"
    with _lock:
        for h in holders: h.context = ctx            # new connections use the new certificate; open ones finish on the old
        STAMP[slot] = st
    return "reloaded"


def reload_from_settings(s, on_change=None, retry_wait=0):
    """Checks both slots against the settings and reloads what changed. on_change(slot, result) is called for 'reloaded' and 'failed'.
    A failure is tried once more after retry_wait seconds (a renewal may be between writing the key and the certificate)."""
    out = {}
    for slot in ("home", "internet"):
        cf, kf = slot_pair(s, slot)
        r = reload(slot, cf, kf)
        if r.startswith("failed") and retry_wait:
            time.sleep(retry_wait); r = reload(slot, cf, kf)
        out[slot] = r
        if on_change and r not in ("same", "idle"): on_change(slot, r)
    return out


def start_watcher(db_path, every=30):
    """Every `every` seconds, reloads a certificate that changed on disk or in the settings (renewals done by another process, uploads)."""
    from . import db

    def told(slot, r):
        try:
            con = db.connect(db_path)
            if r == "reloaded": _audit(db_path, f"Started using the new {slot} HTTPS certificate", "no restart needed")
            else: db.notify(con, f"The new {slot} HTTPS certificate couldn't be loaded, so the portal keeps using the previous one ({r[8:]}). Check Admin > HTTPS certificates.", "/admin/certs", audience="admin")
            con.commit(); con.close()
        except Exception: pass

    def loop():
        while True:
            time.sleep(every)
            try:
                con = db.connect(db_path); s = db.get_settings(con, db_path); con.close()
                reload_from_settings(s, told, retry_wait=3)
            except Exception as e:
                from . import problems
                problems.background(db.data_dir_of(db_path), "Reloading the HTTPS certificate", e, "HTTPS")
    t = threading.Thread(target=loop, daemon=True, name="cert-watch"); t.start()
    return t


def _audit(db_path, action, detail=""):
    from . import audit, db
    try: audit.AuditLog(os.path.join(db.data_dir_of(db_path), "logs")).write(category="security", action=action, user="(system)", detail=detail)
    except Exception: pass


def tidy_settings(con, db_path):
    """Once, at the first start after the HTTPS work: an older 'port forwarding' setup that had no HTTPS reached the portal over plain HTTP
    from the internet. It keeps working (internet HTTP is set to Allow for it) and admins are told, with the risk, how to move to HTTPS.
    Returns notices for admins. Nothing is deleted or renamed; only new settings keys are written."""
    from . import db
    if con.execute("SELECT 1 FROM settings WHERE key = 'https_tidy'").fetchone(): return []
    rows = dict(con.execute("SELECT key, value FROM settings WHERE key IN ('internet_mode', 'https')").fetchall())
    notes = []
    if rows.get("internet_mode") == "forward" and rows.get("https") != "1":      # only versions before this change could save 'forward'
        from . import audit
        try: audit.AuditLog(os.path.join(db.data_dir_of(db_path), "logs")).write(category="security", action="Internet HTTP set to Allow on upgrade", user="(system)",
                                                                                  detail="older port-forwarding setup without HTTPS kept working")
        except Exception: pass
        db.set_setting(con, "internet_http", "allow", db_path)
        db.set_setting(con, "internet_http_allowed_at", db.now(), db_path)
        notes.append("Security: this portal is reached from the internet over plain HTTP (router port forwarding without HTTPS), so passwords and sign-in "
                     "codes can be read on the way. It keeps working as before. To fix it, open Admin > Network: choose Direct (or Cloudflare Tunnel), "
                     "get a certificate on Admin > HTTPS certificates, and set plain HTTP from the internet to 'Send to HTTPS'.")
    db.set_setting(con, "https_tidy", "1", db_path)
    return notes
