"""Network helpers: local addresses, public IP, DuckDNS dynamic DNS and HTTPS certificates."""
import os, socket, ssl, threading, time, datetime, urllib.request, urllib.parse
from . import db

def local_ips():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET): ips.add(info[4][0])
    except OSError: pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.connect(("192.168.1.1", 80)); ips.add(s.getsockname()[0])
    except OSError: pass
    finally: s.close()
    return sorted(ip for ip in ips if not ip.startswith("127."))

def public_ip(timeout=8):
    with urllib.request.urlopen("https://api.ipify.org", timeout=timeout) as r:
        return r.read().decode().strip()

DUCKDNS_URL = "https://www.duckdns.org/update"

def duckdns_update(domain, token, timeout=10):
    sub = domain.replace(".duckdns.org", "").strip()
    url = DUCKDNS_URL + "?" + urllib.parse.urlencode({"domains": sub, "token": token, "ip": ""})
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode().strip() == "OK"

def start_duckdns_updater(db_path):
    def loop():
        while True:
            try:
                con = db.connect(db_path); s = db.get_settings(con, db_path)
                if s.get("internet_mode") in ("forward", "direct", "both") and s.get("duckdns_domain") and s.get("duckdns_token"):
                    try: ok = duckdns_update(s["duckdns_domain"], s["duckdns_token"]); msg = ("updated " if ok else "rejected by DuckDNS (check the domain and token) ")
                    except Exception as e:
                        from . import problems, friendly
                        msg = "could not reach DuckDNS: " + friendly.why(e, "DuckDNS") + " "; problems.background(db.data_dir_of(db_path), "Updating DuckDNS", e, "DUCKDNS")
                    db.set_setting(con, "duckdns_status", msg + datetime.datetime.now().strftime("%d %b %H:%M"), db_path); con.commit()
                con.close()
            except Exception as e:
                from . import problems
                problems.background(db.data_dir_of(db_path), "The DuckDNS updater", e, "DUCKDNS")
            time.sleep(300)
    threading.Thread(target=loop, daemon=True).start()

def make_self_signed(cert_dir, hostname, extra_names=()):
    """Self-signed certificate: traffic is encrypted, but browsers show a warning until you accept it."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    import ipaddress
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname or "studentdesk.local")])
    alt = [x509.DNSName(hostname or "studentdesk.local"), x509.DNSName("localhost")] + [x509.DNSName(x) for x in extra_names if x and x != hostname]
    for ip in local_ips() + ["127.0.0.1"]:
        alt.append(x509.IPAddress(ipaddress.ip_address(ip)))
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False).sign(key, hashes.SHA256()))
    cf, kf = os.path.join(cert_dir, "selfsigned-cert.pem"), os.path.join(cert_dir, "selfsigned-key.pem")
    with open(cf, "wb") as f: f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(kf, "wb") as f: f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return cf, kf

def cert_info(cert_file, key_file):
    """Checks a certificate and key pair; returns (ok, description)."""
    if not (cert_file and key_file and os.path.exists(cert_file) and os.path.exists(key_file)): return False, "No certificate yet."
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(cert_file, key_file)
    except Exception as e:
        return False, "The certificate and key don't work together, so they weren't used. Check you chose the matching pair of files (both in PEM format, the key without a password)."
    try:
        from cryptography import x509
        c = x509.load_pem_x509_certificate(open(cert_file, "rb").read())
        end = getattr(c, "not_valid_after_utc", None) or c.not_valid_after
        who = c.subject.rfc4514_string(); issuer = c.issuer.rfc4514_string()
        days = (end.replace(tzinfo=None) - datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)).days
        self_signed = who == issuer
        return True, f"{who}; {'self-signed' if self_signed else 'issued by ' + issuer}; expires {end:%d %b %Y} ({days} days)."
    except Exception:
        return True, "Certificate loaded."

def duckdns_txt(domain, token, value, clear=False, timeout=15):
    """Sets (or clears) the DuckDNS TXT record, used to prove domain ownership to Let's Encrypt."""
    sub = domain.replace(".duckdns.org", "").strip()
    q = {"domains": sub, "token": token, "txt": value, "verbose": "true"}
    if clear: q["clear"] = "true"
    with urllib.request.urlopen(DUCKDNS_URL + "?" + urllib.parse.urlencode(q), timeout=timeout) as r:
        return r.read().decode().strip().startswith("OK")
