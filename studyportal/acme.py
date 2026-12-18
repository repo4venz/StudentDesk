"""Free HTTPS certificates from Let's Encrypt (ACME v2, RFC 8555), without extra software.
Domain ownership is proved over HTTP (port 80 must reach this laptop), with a DuckDNS TXT record, or (HTTPS work, D8) with a Cloudflare DNS
TXT record made through Cloudflare's API with a token limited to editing that one zone's DNS. No router changes for the DNS checks."""
import base64, datetime, hashlib, http.server, json, os, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding

LETSENCRYPT = "https://acme-v02.api.letsencrypt.org/directory"
LETSENCRYPT_STAGING = "https://acme-staging-v02.api.letsencrypt.org/directory"
CHALLENGES = {}                                   # token -> key authorisation, served at /.well-known/acme-challenge/<token>
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4"

def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

from .friendly import Problem

class AcmeError(Problem):
    """A Let's Encrypt or DNS provider failure, already in plain words: friendly.why() shows it as it is."""

class Client:
    def __init__(self, directory, account_key_pem=None, log=print):
        self.log = log; self.dir = self._get(directory)
        self.key = serialization.load_pem_private_key(account_key_pem, None) if account_key_pem else rsa.generate_private_key(public_exponent=65537, key_size=2048)
        nums = self.key.public_key().public_numbers()
        self.jwk = {"e": b64(nums.e.to_bytes((nums.e.bit_length() + 7) // 8, "big")), "kty": "RSA", "n": b64(nums.n.to_bytes((nums.n.bit_length() + 7) // 8, "big"))}
        self.thumb = b64(hashlib.sha256(json.dumps(self.jwk, sort_keys=True, separators=(",", ":")).encode()).digest())
        self.kid = None; self.nonce = None

    def key_pem(self): return self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())

    def _get(self, url):
        with urllib.request.urlopen(url, timeout=30) as r: return json.loads(r.read())

    def _new_nonce(self):
        req = urllib.request.Request(self.dir["newNonce"], method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r: return r.headers["Replay-Nonce"]

    def post(self, url, payload, retry=True):
        protected = {"alg": "RS256", "nonce": self.nonce or self._new_nonce(), "url": url}
        if self.kid: protected["kid"] = self.kid
        else: protected["jwk"] = self.jwk
        p64 = b64(json.dumps(protected).encode()); pl64 = "" if payload is None else b64(json.dumps(payload).encode())
        sig = self.key.sign(f"{p64}.{pl64}".encode(), padding.PKCS1v15(), hashes.SHA256())
        body = json.dumps({"protected": p64, "payload": pl64, "signature": b64(sig)}).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/jose+json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                self.nonce = r.headers.get("Replay-Nonce"); data = r.read()
                ctype = r.headers.get("Content-Type", "")
                return (json.loads(data) if "json" in ctype and data else data), r.headers
        except urllib.error.HTTPError as e:
            self.nonce = e.headers.get("Replay-Nonce"); err = e.read().decode("utf-8", "replace")
            if retry and "badNonce" in err: return self.post(url, payload, retry=False)
            try: detail = json.loads(err).get("detail", err)
            except ValueError: detail = err
            raise AcmeError(f"Let's Encrypt said: {detail}")

    def register(self, email):
        payload = {"termsOfServiceAgreed": True}
        if email: payload["contact"] = [f"mailto:{email}"]
        _, h = self.post(self.dir["newAccount"], payload); self.kid = h["Location"]

    def poll(self, url, done=("valid",), bad=("invalid",), wait=2, timeout=180):
        end = time.time() + timeout
        while time.time() < end:
            obj, _ = self.post(url, None)
            if obj.get("status") in done: return obj
            if obj.get("status") in bad:
                errs = [c.get("error", {}).get("detail") for c in obj.get("challenges", []) if c.get("error")] or [obj.get("error", {}).get("detail")]
                raise AcmeError("Domain check failed: " + "; ".join(e for e in errs if e))
            time.sleep(wait)
        raise AcmeError("Let's Encrypt took too long to answer.")

class ChallengeServer:
    """A tiny temporary web server that only answers Let's Encrypt's checks (used when port 80 is forwarded to this laptop)."""
    def __init__(self, port=80):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                tok = self.path.rsplit("/", 1)[-1]
                if self.path.startswith("/.well-known/acme-challenge/") and tok in CHALLENGES:
                    b = CHALLENGES[tok].encode(); self.send_response(200); self.send_header("Content-Type", "text/plain"); self.end_headers(); self.wfile.write(b)
                else: self.send_response(404); self.end_headers()
            def log_message(self, *a): pass
        self.srv = http.server.ThreadingHTTPServer(("0.0.0.0", port), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
    def stop(self): self.srv.shutdown(); self.srv.server_close()

def _cf(method, path, token, body=None, timeout=20):
    """One call to Cloudflare's API. Returns its 'result'; raises AcmeError with Cloudflare's own explanation."""
    req = urllib.request.Request(CLOUDFLARE_API + path, data=None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: out = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try: out = json.loads(e.read() or b"{}")
        except ValueError: out = {}
        if not out.get("errors"): raise AcmeError(f"Cloudflare refused the request (HTTP {e.code}). Check the API token.")
    if not isinstance(out, dict) or not out.get("success"):
        errs = "; ".join(str(x.get("message", "")) for x in (out.get("errors") or []) if isinstance(x, dict)) if isinstance(out, dict) else ""
        raise AcmeError("Cloudflare said: " + (errs or "the request didn't work") + ". Check the API token can edit DNS for this domain's zone.")
    return out.get("result")

def cloudflare_zone(domain, token):
    """(zone id, zone name) of the Cloudflare zone holding a domain, found by trying the name and each parent in turn."""
    labels = domain.lower().strip(".").split(".")
    for i in range(len(labels) - 1):
        name = ".".join(labels[i:])
        res = _cf("GET", "/zones?" + urllib.parse.urlencode({"name": name}), token)
        if res: return res[0]["id"], res[0].get("name", name)
    raise AcmeError(f"Cloudflare has no zone for {domain} that this API token can see. Check the domain, and that the token is for the right zone.")

def cloudflare_txt(domain, token, value):
    """Adds the _acme-challenge TXT record; returns (zone id, record id) so it can be removed afterwards."""
    zone, _ = cloudflare_zone(domain, token)
    rec = _cf("POST", f"/zones/{zone}/dns_records", token, {"type": "TXT", "name": f"_acme-challenge.{domain}", "content": value, "ttl": 60})
    return zone, rec["id"]

def cloudflare_clear(zone, record, token):
    try: _cf("DELETE", f"/zones/{zone}/dns_records/{record}", token)
    except Exception: pass

def _save(path, data):
    """Writes a certificate or key atomically, so a listener reloading it never reads half a file."""
    d = os.path.dirname(path); fd, tmp = tempfile.mkstemp(dir=d, prefix=".new-", suffix=".pem")
    try:
        with os.fdopen(fd, "wb") as f: f.write(data)
        if os.name != "nt": os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.remove(tmp)

def issue(domain, email, cert_dir, method="dns", directory=LETSENCRYPT, duckdns_token="", port80=False, challenge_port=80, log=print, dns_wait=40, poll_wait=2, cf_token=""):
    """Gets a certificate for one domain. method: 'dns' (DuckDNS TXT), 'cloudflare' (Cloudflare DNS TXT) or 'http'. Returns (cert_path, key_path)."""
    from . import netsetup
    os.makedirs(cert_dir, exist_ok=True); acct = os.path.join(cert_dir, "letsencrypt-account.pem")
    c = Client(directory, open(acct, "rb").read() if os.path.exists(acct) else None, log)
    if not os.path.exists(acct): open(acct, "wb").write(c.key_pem())
    log("Registering with Let's Encrypt"); c.register(email)
    order, h = c.post(c.dir["newOrder"], {"identifiers": [{"type": "dns", "value": domain}]}); order_url = h["Location"]
    server = None; cf_records = []
    try:
        for az_url in order["authorizations"]:
            az, _ = c.post(az_url, None)
            if az.get("status") == "valid": continue
            want = "dns-01" if method in ("dns", "cloudflare") else "http-01"
            ch = next((x for x in az["challenges"] if x["type"] == want), None)
            if not ch: raise AcmeError(f"Let's Encrypt didn't offer a {want} check.")
            keyauth = f"{ch['token']}.{c.thumb}"
            if method in ("dns", "cloudflare"):
                txt = b64(hashlib.sha256(keyauth.encode()).digest())
                if method == "dns":
                    log("Setting the DuckDNS TXT record")
                    if not netsetup.duckdns_txt(domain, duckdns_token, txt): raise AcmeError("DuckDNS didn't accept the TXT record. Check the domain and token.")
                else:
                    log("Adding the Cloudflare DNS TXT record"); cf_records.append(cloudflare_txt(domain, cf_token, txt))
                log(f"Waiting {dns_wait} seconds for DNS to update"); time.sleep(dns_wait)
            else:
                CHALLENGES[ch["token"]] = keyauth
                if port80 and server is None: server = ChallengeServer(challenge_port); log(f"Listening on port {challenge_port} for the check")
            log("Asking Let's Encrypt to check the domain"); c.post(ch["url"], {})
            c.poll(az_url, wait=poll_wait)
        log("Domain confirmed; requesting the certificate")
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        csr = (x509.CertificateSigningRequestBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, domain)]))
               .add_extension(x509.SubjectAlternativeName([x509.DNSName(domain)]), critical=False).sign(key, hashes.SHA256()))
        c.post(order["finalize"], {"csr": b64(csr.public_bytes(serialization.Encoding.DER))})
        done = c.poll(order_url, wait=poll_wait)
        pem, _ = c.post(done["certificate"], None)
        cf, kf = os.path.join(cert_dir, "letsencrypt-cert.pem"), os.path.join(cert_dir, "letsencrypt-key.pem")
        _save(kf, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
        _save(cf, pem if isinstance(pem, bytes) else str(pem).encode())
        log("Certificate saved"); return cf, kf
    finally:
        CHALLENGES.clear()
        if server: server.stop()
        if method == "dns":
            try: netsetup.duckdns_txt(domain, duckdns_token, "", clear=True)
            except Exception: pass
        for zone, rec in cf_records:
            log("Removing the Cloudflare DNS TXT record"); cloudflare_clear(zone, rec, cf_token)

def days_left(cert_file):
    try:
        c = x509.load_pem_x509_certificate(open(cert_file, "rb").read())
        end = getattr(c, "not_valid_after_utc", None) or c.not_valid_after.replace(tzinfo=datetime.timezone.utc)
        return (end - datetime.datetime.now(datetime.timezone.utc)).days
    except Exception: return None
