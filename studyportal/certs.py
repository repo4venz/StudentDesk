"""HTTPS certificates (HTTPS work, decisions D3, D4 and D7 in HTTPS_ASSESSMENT.md).

Two certificate "slots":
* home: used on the home network (the home HTTPS port). Its certificate normally comes from the portal's own private certificate
  authority (CA): devices that install the CA's public certificate once then trust the portal with no warnings. The CA can only vouch
  for home names and addresses (Name Constraints), so even a stolen CA key couldn't impersonate a real website.
* internet: used on the internet listeners (direct HTTPS and the Cloudflare Tunnel listener). Its certificate comes from Let's Encrypt
  or is uploaded by an admin.

Certificates hold names and addresses only, never port numbers (ports are configured separately). Private keys are never logged,
shown on a page or sent anywhere; the CA key is stored encrypted with a random passphrase that is itself sealed in the settings.
Installs are staged: the new pair is written next to the old one, checked by loading it the way the web server will, and only then
swapped in, keeping the previous pair for Undo.
"""
import datetime, ipaddress, os, re, secrets, socket, ssl, tempfile, threading

from cryptography import x509
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, ec
from .friendly import Problem

SLOTS = ("home", "internet")
CA_FILE, CA_KEY_FILE = "home-ca.pem", "home-ca-key.pem"
CA_YEARS = 10
LEAF_DAYS = 397                 # the most any browser accepts for a server certificate
RENEW_DAYS = 30                 # renew (or warn) when fewer days than this are left
ALERT_DAYS = (30, 14, 7, 0)     # expiry warnings for certificates the portal can't renew itself
MAX_PEM = 64 * 1024
HOME_SUFFIXES = ("localhost", "home.arpa", "local", "lan", "internal")
HOME_NETS = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "fc00::/7", "::1/128")
NAME_RE = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
_lock = threading.Lock()


class CertError(Problem):
    """A plain-English reason a certificate can't be used (friendly.why() shows it as it is)."""


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def folder(data_dir):
    d = os.path.join(data_dir, "certs"); os.makedirs(d, exist_ok=True); return d


def slot_files(data_dir, slot, prev=False):
    if slot not in SLOTS: raise ValueError(slot)
    d = folder(data_dir); tag = ".prev" if prev else ""
    return os.path.join(d, f"{slot}-cert{tag}.pem"), os.path.join(d, f"{slot}-key{tag}.pem")


def _private(path):
    if os.name != "nt":
        try: os.chmod(path, 0o600)
        except OSError: pass


def _write(path, data):
    """Writes a file atomically (temporary file, then rename), readable only by the portal's account on Linux and macOS."""
    d = os.path.dirname(path); fd, tmp = tempfile.mkstemp(dir=d, prefix=".new-", suffix=".pem")
    try:
        with os.fdopen(fd, "wb") as f: f.write(data)
        _private(tmp); os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.remove(tmp)


# ---------------------------------------------------------------------------- reading certificates
def load_certs(data):
    """Every certificate in a PEM file or text, in order."""
    if isinstance(data, str): data = data.encode()
    try: return x509.load_pem_x509_certificates(data)
    except ValueError: return []


def not_after(c): return getattr(c, "not_valid_after_utc", None) or c.not_valid_after.replace(tzinfo=datetime.timezone.utc)
def not_before(c): return getattr(c, "not_valid_before_utc", None) or c.not_valid_before.replace(tzinfo=datetime.timezone.utc)


def fingerprint(c):
    return ":".join(f"{b:02X}" for b in c.fingerprint(hashes.SHA256()))


def san_of(c):
    """(dns names, ip addresses) in a certificate's Subject Alternative Name."""
    try: ext = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound: return [], []
    return [n.lower() for n in ext.get_values_for_type(x509.DNSName)], [str(a) for a in ext.get_values_for_type(x509.IPAddress)]


def describe_name(name):
    """A certificate name as people read it: its common name, else the full name."""
    cn = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    return cn[0].value if cn else name.rfc4514_string()


def describe(cert_file):
    """Details of the first certificate in a file (or None): subject, issuer, names, dates, days left, fingerprint."""
    try:
        with open(cert_file, "rb") as f: chain = load_certs(f.read())
    except (OSError, TypeError): return None
    if not chain: return None
    c = chain[0]; dns, ips = san_of(c); end = not_after(c)
    cn = c.subject.get_attributes_for_oid(NameOID.COMMON_NAME); icn = c.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
    return {"subject": cn[0].value if cn else c.subject.rfc4514_string(), "issuer": icn[0].value if icn else c.issuer.rfc4514_string(),
            "self_signed": c.subject == c.issuer, "dns": dns, "ips": ips, "names": dns + ips, "not_before": not_before(c), "not_after": end,
            "days_left": (end - now()).days, "expired": end <= now(), "fingerprint": fingerprint(c), "serial": format(c.serial_number, "X"),
            "chain": len(chain), "file": os.path.basename(cert_file)}


def days_left(cert_file):
    d = describe(cert_file) if cert_file else None
    return d["days_left"] if d else None


def covers(c, name):
    """True when the certificate's SAN covers a host name or IP address (one-label wildcards, as browsers do)."""
    name = (name or "").strip().lower().rstrip(".")
    if not name: return False
    dns, ips = san_of(c)
    try:
        ip = ipaddress.ip_address(name.strip("[]")); return str(ip) in ips
    except ValueError: pass
    for d in dns:
        if d == name: return True
        if d.startswith("*.") and name.count(".") == d.count(".") and name.split(".", 1)[1] == d[2:]: return True
    return False


# ---------------------------------------------------------------------------- the private CA (home network)
def is_home_name(name):
    name = (name or "").lower().rstrip(".")
    return any(name == s or name.endswith("." + s) for s in HOME_SUFFIXES)


def is_home_ip(ip):
    try: a = ipaddress.ip_address(str(ip).strip("[]"))
    except ValueError: return False
    return any(a.version == n.version and a in n for n in map(ipaddress.ip_network, HOME_NETS))


def ca_files(data_dir):
    d = folder(data_dir); return os.path.join(d, CA_FILE), os.path.join(d, CA_KEY_FILE)


def ca_cert(data_dir):
    cf, _ = ca_files(data_dir)
    try:
        with open(cf, "rb") as f: chain = load_certs(f.read())
    except OSError: return None
    return chain[0] if chain else None


def ca_permitted(c):
    """(dns names, ip networks) the CA may vouch for."""
    try: nc = c.extensions.get_extension_for_class(x509.NameConstraints).value
    except x509.ExtensionNotFound: return None, None
    sub = nc.permitted_subtrees or []
    return [g.value.lower() for g in sub if isinstance(g, x509.DNSName)], [g.value for g in sub if isinstance(g, x509.IPAddress)]


def ca_allows(c, name):
    dns, nets = ca_permitted(c)
    if dns is None: return True
    try:
        a = ipaddress.ip_address(name.strip("[]")); return any(a.version == n.version and a in n for n in nets)
    except ValueError: pass
    name = name.lower().rstrip(".")
    return any(name == d or name.endswith("." + d) for d in dns)


def make_ca(data_dir, extra_names=(), label="Student Desk"):
    """Makes a new private CA. Returns the passphrase that protects its key (store it sealed). extra_names: the portal's own name
    (Admin > Network), allowed as well when it isn't already a home name."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    pw = secrets.token_urlsafe(32)
    dns = list(HOME_SUFFIXES)
    for n in extra_names or ():
        n = (n or "").strip().lower().rstrip(".")
        if n and NAME_RE.fullmatch(n) and "." in n and not is_home_name(n) and n not in dns: dns.append(n)
    permitted = [x509.DNSName(d) for d in dns] + [x509.IPAddress(ipaddress.ip_network(n)) for n in HOME_NETS]
    host = re.sub(r'[,+;=<>#"\\]', " ", socket.gethostname() or "laptop")[:40].strip() or "laptop"     # plain words: no character a certificate name escapes with "\"
    name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, label[:60] or "Student Desk"),
                      x509.NameAttribute(NameOID.COMMON_NAME, f"{label[:30] or 'Student Desk'} home CA for {host} ({now():%Y-%m-%d})")])
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now() - datetime.timedelta(hours=1)).not_valid_after(now() + datetime.timedelta(days=365 * CA_YEARS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.NameConstraints(permitted_subtrees=permitted, excluded_subtrees=None), critical=True)
            .add_extension(ski, critical=False)
            .sign(key, hashes.SHA256()))
    cf, kf = ca_files(data_dir)
    with _lock:
        _write(kf, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(pw.encode())))
        _write(cf, cert.public_bytes(serialization.Encoding.PEM))
    return pw


def ca_key(data_dir, passphrase):
    _, kf = ca_files(data_dir)
    try:
        with open(kf, "rb") as f: data = f.read()
    except OSError: raise CertError("The home certificate authority hasn't been made yet.")
    try: return serialization.load_pem_private_key(data, (passphrase or "").encode() or None)
    except (ValueError, TypeError): raise CertError("The home certificate authority's key couldn't be opened (it was made on another computer or its passphrase is missing). Make a new one.")


def ca_public_pem(data_dir):
    c = ca_cert(data_dir)
    return c.public_bytes(serialization.Encoding.PEM) if c else None


def home_names(local_ips=(), portal_fqdn="", hostname=None):
    """(dns names, ip addresses) the home certificate should cover: this laptop's private addresses, 127.0.0.1, localhost, the portal's
    name and the laptop's .local name. Ports are never part of a certificate."""
    dns = ["localhost"]
    n = (portal_fqdn or "").strip().lower().rstrip(".")
    if n and NAME_RE.fullmatch(n) and n not in dns: dns.insert(0, n)
    h = (hostname if hostname is not None else socket.gethostname() or "").strip().lower().split(".")[0]
    if h and re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", h) and f"{h}.local" not in dns: dns.append(f"{h}.local")
    ips = ["127.0.0.1"]
    for ip in local_ips or ():
        if is_home_ip(ip) and ip not in ips: ips.append(ip)
    return dns, ips


def issue_leaf(data_dir, passphrase, dns, ips, days=LEAF_DAYS):
    """A server certificate for the home network, signed by the private CA. Returns (cert pem, key pem, names left out). Names the CA
    isn't allowed to vouch for are left out (the portal's name changed to a public one since the CA was made: make a new CA)."""
    ca = ca_cert(data_dir)
    if ca is None: raise CertError("The home certificate authority hasn't been made yet.")
    if not_after(ca) <= now() + datetime.timedelta(days=1): raise CertError("The home certificate authority has expired. Make a new one.")
    k = ca_key(data_dir, passphrase)
    keep_dns = [d for d in dns if ca_allows(ca, d)]; keep_ips = [i for i in ips if ca_allows(ca, i)]
    skipped = [d for d in dns if d not in keep_dns] + [i for i in ips if i not in keep_ips]
    if not keep_dns and not keep_ips: raise CertError("None of the names can be covered by the home certificate authority.")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    end = min(now() + datetime.timedelta(days=days), not_after(ca) - datetime.timedelta(hours=1))
    alt = [x509.DNSName(d) for d in keep_dns] + [x509.IPAddress(ipaddress.ip_address(i)) for i in keep_ips]
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Student Desk (home network)")]))
            .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now() - datetime.timedelta(hours=1)).not_valid_after(end)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=True, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()), critical=False)
            .sign(k, hashes.SHA256()))
    return (cert.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()), skipped)


def leaf_out_of_date(cert_file, dns, ips, ca=None):
    """Why the home certificate needs remaking, or None: missing, under 30 days left, a name or address it doesn't cover, or not from the CA."""
    d = describe(cert_file) if cert_file else None
    if not d: return "there is no home certificate yet"
    if d["days_left"] < RENEW_DAYS: return f"it has {max(d['days_left'], 0)} days left"
    if ca is not None:
        with open(cert_file, "rb") as f: c = load_certs(f.read())[0]
        if c.issuer != ca.subject: return "it wasn't made by the home certificate authority"
        missing = [n for n in list(dns) + list(ips) if ca_allows(ca, n) and not covers(c, n)]
        if missing: return "it doesn't cover " + ", ".join(missing)
    return None


# ---------------------------------------------------------------------------- uploaded certificates
def check_pair(cert_pem, key_pem, want=(), at=None):
    """Checks a certificate (with its chain) and key an admin uploaded. Returns (problems, warnings, details). problems: reasons it
    can't be used. want: names or addresses it must cover."""
    problems, warnings = [], []
    if isinstance(cert_pem, str): cert_pem = cert_pem.encode()
    if isinstance(key_pem, str): key_pem = key_pem.encode()
    if not cert_pem or not key_pem: return ["Choose both the certificate file and its key file."], [], {}
    if len(cert_pem) > MAX_PEM or len(key_pem) > MAX_PEM: return ["Each file must be under 64 KB (a certificate chain and key are a few KB)."], [], {}
    chain = load_certs(cert_pem)
    if not chain: return ["The certificate file isn't in PEM format (text starting -----BEGIN CERTIFICATE-----)."], [], {}
    if b"PRIVATE KEY" in cert_pem: warnings.append("The certificate file also holds a private key; only the certificates were used.")
    try:
        key = serialization.load_pem_private_key(key_pem, None)
    except TypeError:
        return ["The key file has a password. Export the key without a password (the portal keeps it in its own data folder)."], [], {}
    except (ValueError, Exception):
        return ["The key file isn't a PEM private key (text starting -----BEGIN PRIVATE KEY----- or -----BEGIN RSA PRIVATE KEY-----)."], [], {}
    leaf = chain[0]; t = at or now()
    if isinstance(key, rsa.RSAPrivateKey):
        if key.key_size < 2048: problems.append(f"The key is too short ({key.key_size} bits); use at least 2048 bits.")
    elif isinstance(key, ec.EllipticCurvePrivateKey):
        if key.curve.name not in ("secp256r1", "secp384r1", "secp521r1"): problems.append(f"The key uses the {key.curve.name} curve, which browsers don't accept; use P-256 or P-384.")
    else: problems.append("The key type isn't supported for HTTPS; use RSA (2048 bits or more) or ECDSA P-256 / P-384.")
    pub = lambda k: k.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if pub(key.public_key()) != pub(leaf.public_key()): problems.append("The key doesn't belong to this certificate. Choose the key that was made with it.")
    if not_before(leaf) > t + datetime.timedelta(minutes=5): problems.append(f"The certificate isn't valid until {not_before(leaf):%d %b %Y %H:%M} UTC.")
    if not_after(leaf) <= t: problems.append(f"The certificate expired on {not_after(leaf):%d %b %Y}.")
    elif (not_after(leaf) - t).days < RENEW_DAYS: warnings.append(f"The certificate expires in {(not_after(leaf) - t).days} days.")
    for i, c in enumerate(chain):                 # a root's signature on itself isn't checked by browsers; the server certificate's always is
        try: h = c.signature_hash_algorithm
        except Exception: h = None
        if h is not None and h.name in ("sha1", "md5") and (i == 0 or c.subject != c.issuer):
            problems.append(f"'{c.subject.rfc4514_string()[:60]}' is signed with {h.name.upper()}, which browsers refuse."); break
    try:
        bc = leaf.extensions.get_extension_for_class(x509.BasicConstraints).value
        if bc.ca: problems.append("This is a certificate authority's certificate, not a server certificate. Upload the server certificate.")
    except x509.ExtensionNotFound: pass
    try:
        eku = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if ExtendedKeyUsageOID.SERVER_AUTH not in eku: problems.append("The certificate isn't allowed for web servers (no 'server authentication' use).")
    except x509.ExtensionNotFound: pass
    dns, ips = san_of(leaf)
    if not dns and not ips: problems.append("The certificate has no Subject Alternative Names, so browsers won't accept it for any name.")
    for w in want:
        if w and not covers(leaf, w): problems.append(f"The certificate doesn't cover {w}.")
    for a, b in zip(chain, chain[1:]):
        try: a.verify_directly_issued_by(b)
        except Exception:
            problems.append("The certificates in the file are in the wrong order or don't belong together: put the server certificate first, then each intermediate."); break
    if not problems:
        with tempfile.TemporaryDirectory() as tdir:
            cf, kf = os.path.join(tdir, "c.pem"), os.path.join(tdir, "k.pem")
            with open(cf, "wb") as f: f.write(b"".join(c.public_bytes(serialization.Encoding.PEM) for c in chain))
            with open(kf, "wb") as f: f.write(key_pem)
            try: ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cf, kf)
            except (ssl.SSLError, OSError): problems.append("The web server couldn't load this certificate and key together.")
    info = {"subject": leaf.subject.rfc4514_string(), "names": dns + ips, "not_after": not_after(leaf), "fingerprint": fingerprint(leaf), "chain": len(chain)}
    return problems, warnings, info


def tidy_chain(cert_pem):
    """Only the certificates from an uploaded file (any key text in it is dropped), as PEM."""
    return b"".join(c.public_bytes(serialization.Encoding.PEM) for c in load_certs(cert_pem))


# ---------------------------------------------------------------------------- installing into a slot
def install(data_dir, slot, cert_pem, key_pem, current=None):
    """Staged install into a slot: writes the pair, checks the web server can load it, keeps the current pair (or `current`, an older
    (cert, key) pair from before slots existed) for Undo, then swaps the new pair in. Returns (cert path, key path)."""
    cf, kf = slot_files(data_dir, slot); pcf, pkf = slot_files(data_dir, slot, prev=True)
    d = folder(data_dir)
    with _lock:
        with tempfile.TemporaryDirectory(dir=d, prefix=".stage-") as tdir:
            ncf, nkf = os.path.join(tdir, "cert.pem"), os.path.join(tdir, "key.pem")
            with open(ncf, "wb") as f: f.write(cert_pem)
            with open(nkf, "wb") as f: f.write(key_pem)
            _private(nkf)
            try: ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(ncf, nkf)
            except (ssl.SSLError, OSError): raise CertError("The new certificate and key couldn't be loaded together, so nothing was changed.")
            old_c, old_k = (cf, kf) if os.path.exists(cf) and os.path.exists(kf) else (current or (None, None))
            if old_c and old_k and os.path.exists(old_c) and os.path.exists(old_k) and os.path.abspath(old_c) != os.path.abspath(ncf):
                with open(old_c, "rb") as f: oc = f.read()
                with open(old_k, "rb") as f: ok = f.read()
                _write(pcf, oc); _write(pkf, ok)
            _write(kf, key_pem); _write(cf, cert_pem)
    return cf, kf


def has_prev(data_dir, slot):
    pcf, pkf = slot_files(data_dir, slot, prev=True)
    return os.path.exists(pcf) and os.path.exists(pkf)


def undo(data_dir, slot):
    """Puts the previous pair back (and keeps the one it replaces as the new 'previous'). Returns (cert path, key path)."""
    cf, kf = slot_files(data_dir, slot); pcf, pkf = slot_files(data_dir, slot, prev=True)
    if not has_prev(data_dir, slot): raise CertError("There's no earlier certificate to go back to.")
    with open(pcf, "rb") as f: pc = f.read()
    with open(pkf, "rb") as f: pk = f.read()
    return install(data_dir, slot, pc, pk)


def pair_ok(cert_file, key_file):
    """True when the web server can load the pair."""
    if not (cert_file and key_file and os.path.exists(cert_file) and os.path.exists(key_file)): return False
    try: ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert_file, key_file); return True
    except (ssl.SSLError, OSError): return False


def source_of(cert_file, data_dir=None):
    """Where a certificate came from: 'ca' (the home CA), 'letsencrypt', 'upload', 'selfsigned', or '' when there's none."""
    if not cert_file or not os.path.exists(cert_file): return ""
    base = os.path.basename(cert_file)
    if base.startswith("letsencrypt"): return "letsencrypt"
    if base.startswith("selfsigned"): return "selfsigned"
    if base.startswith("uploaded"): return "upload"
    d = describe(cert_file)
    if d is None: return ""
    if data_dir:
        ca = ca_cert(data_dir)
        if ca is not None and d["issuer"] == (ca.subject.get_attributes_for_oid(NameOID.COMMON_NAME) or [None])[0].value: return "ca"
    if d["self_signed"]: return "selfsigned"
    return "upload"
