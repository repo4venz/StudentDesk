"""Local stand-ins used by the test suite: a Let's Encrypt (ACME) server with a DuckDNS endpoint, and an NTP time server."""
import base64, datetime, hashlib, http.server, json, re, socket, struct, threading, time, urllib.parse, urllib.request
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding

def b64d(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

class MockAcme:
    def __init__(self, challenge_port=None):
        self.challenge_port = challenge_port; self.txt = {}; self.accounts = {}; self.state = {}; self.signatures_checked = 0
        # HTTPS work (D8): a Cloudflare DNS API stand-in at <base>/cf: one zone, one good token; records seen and removed are kept for checks
        self.cf_zone, self.cf_token, self.cf_records, self.cf_log = "example.org", "cf-good-token", {}, []
        self.ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Mock Test CA")]); now = datetime.datetime.now(datetime.timezone.utc)
        self.ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(self.ca_key.public_key()).serial_number(1)
                   .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=3650)).sign(self.ca_key, hashes.SHA256()))
        me = self
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def send(self, code, obj=None, headers=None, raw=None, ctype="application/json"):
                self.send_response(code); self.send_header("Replay-Nonce", base64.b16encode(time.time_ns().to_bytes(8, "big")).decode())
                for k, v in (headers or {}).items(): self.send_header(k, v)
                body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
                self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            def do_HEAD(self): self.send(200)
            def cf(self, method):
                u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query)); me.cf_log.append((method, u.path, self.headers.get("Authorization", "")))
                if self.headers.get("Authorization") != f"Bearer {me.cf_token}":
                    return self.send(403, {"success": False, "errors": [{"code": 9109, "message": "Invalid access token"}], "result": None})
                if method == "GET" and u.path == "/cf/zones":
                    return self.send(200, {"success": True, "result": [{"id": "Z1", "name": me.cf_zone}] if q.get("name") == me.cf_zone else []})
                if method == "POST" and u.path == "/cf/zones/Z1/dns_records":
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    rid = f"R{len(me.cf_records) + 1}"; me.cf_records[rid] = body; return self.send(200, {"success": True, "result": {"id": rid}})
                if method == "DELETE" and u.path.startswith("/cf/zones/Z1/dns_records/"):
                    me.cf_records.pop(u.path.rsplit("/", 1)[-1], None); return self.send(200, {"success": True, "result": {}})
                return self.send(404, {"success": False, "errors": [{"code": 7003, "message": "Could not route"}]})
            def do_DELETE(self): return self.cf("DELETE")
            def do_GET(self):
                u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
                if u.path.startswith("/cf/"): return self.cf("GET")
                if u.path == "/dir": return self.send(200, {k: me.base + v for k, v in {"newNonce": "/nonce", "newAccount": "/acct", "newOrder": "/order"}.items()})
                if u.path == "/nonce": return self.send(200)
                if u.path == "/duckdns":
                    if q.get("token") != "goodtoken": return self.send(200, raw=b"KO", ctype="text/plain")
                    me.txt[q["domains"]] = "" if q.get("clear") else q.get("txt", ""); return self.send(200, raw=b"OK", ctype="text/plain")
                self.send(404)
            def do_POST(self):
                if self.path.startswith("/cf/"): return self.cf("POST")
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                prot = json.loads(b64d(body["protected"])); payload = json.loads(b64d(body["payload"])) if body["payload"] else None
                jwk = prot.get("jwk") or me.accounts[prot["kid"]]
                pub = rsa.RSAPublicNumbers(int.from_bytes(b64d(jwk["e"]), "big"), int.from_bytes(b64d(jwk["n"]), "big")).public_key()
                pub.verify(b64d(body["signature"]), f"{body['protected']}.{body['payload']}".encode(), padding.PKCS1v15(), hashes.SHA256()); me.signatures_checked += 1
                thumb = b64(hashlib.sha256(json.dumps(jwk, sort_keys=True, separators=(",", ":")).encode()).digest())
                p = urllib.parse.urlparse(self.path).path
                if p == "/acct":
                    kid = me.base + "/acct/1"; me.accounts[kid] = jwk; return self.send(201, {"status": "valid"}, {"Location": kid})
                if p == "/order":
                    dom = payload["identifiers"][0]["value"]; me.state = {"domain": dom, "token": b64(b"tok" + str(time.time()).encode()), "authz": "pending", "order": "pending", "thumb": thumb}
                    return self.send(201, {"status": "pending", "authorizations": [me.base + "/authz/1"], "finalize": me.base + "/finalize/1"}, {"Location": me.base + "/order/1"})
                if p == "/authz/1":
                    st = me.state; return self.send(200, {"status": st["authz"], "identifier": {"type": "dns", "value": st["domain"]},
                        "challenges": [{"type": "http-01", "url": me.base + "/chall/http", "token": st["token"]}, {"type": "dns-01", "url": me.base + "/chall/dns", "token": st["token"]}]})
                if p.startswith("/chall/"):
                    st = me.state; keyauth = f"{st['token']}.{st['thumb']}"
                    if p.endswith("http"):
                        try: got = urllib.request.urlopen(f"http://127.0.0.1:{me.challenge_port}/.well-known/acme-challenge/{st['token']}", timeout=5).read().decode()
                        except Exception: got = ""
                        st["authz"] = "valid" if got == keyauth else "invalid"
                    else:
                        want = b64(hashlib.sha256(keyauth.encode()).digest()); sub = st["domain"].replace(".duckdns.org", "")
                        on_cf = any(r.get("type") == "TXT" and r.get("name") == f"_acme-challenge.{st['domain']}" and r.get("content") == want for r in me.cf_records.values())
                        st["authz"] = "valid" if me.txt.get(sub) == want or on_cf else "invalid"
                    return self.send(200, {"status": "processing"})
                if p == "/finalize/1":
                    csr = x509.load_der_x509_csr(b64d(payload["csr"])); now = datetime.datetime.now(datetime.timezone.utc)
                    cert = (x509.CertificateBuilder().subject_name(csr.subject).issuer_name(me.ca.subject).public_key(csr.public_key()).serial_number(x509.random_serial_number())
                            .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=90))
                            .add_extension(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, critical=False).sign(me.ca_key, hashes.SHA256()))
                    me.state["pem"] = cert.public_bytes(serialization.Encoding.PEM) + me.ca.public_bytes(serialization.Encoding.PEM); me.state["order"] = "valid"
                    return self.send(200, {"status": "processing"})
                if p == "/order/1": return self.send(200, {"status": me.state["order"], "certificate": me.base + "/cert/1"})
                if p == "/cert/1": return self.send(200, raw=me.state["pem"], ctype="application/pem-certificate-chain")
                self.send(404)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
    def stop(self): self.srv.shutdown()

class MockNtp:
    """Answers SNTP requests with a clock that is `ahead` seconds ahead of this computer."""
    def __init__(self, ahead=90):
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.s.bind(("127.0.0.1", 0)); self.port = self.s.getsockname()[1]; self.ahead = ahead
        threading.Thread(target=self.run, daemon=True).start()
    def run(self):
        while True:
            try: data, addr = self.s.recvfrom(512)
            except OSError: return
            t = time.time() + self.ahead + 2208988800; sec, frac = int(t), int((t % 1) * 2 ** 32)
            r = bytearray(48); r[0] = 0x24; r[1] = 1; r[32:40] = r[40:48] = struct.pack("!II", sec, frac); self.s.sendto(bytes(r), addr)
    def stop(self): self.s.close()

class MockGoogle:
    """Google sign-in (device flow) and Google Drive, as used by off-site backups."""
    def __init__(self):
        self.approved = False; self.files = {}; self.next_id = 1; self.uploads = []
        me = self
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def reply(self, code, obj):
                b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def body(self): return self.rfile.read(int(self.headers.get("Content-Length") or 0))
            def authed(self): return self.headers.get("Authorization") == "Bearer AT-1"
            def do_POST(self):
                u = urllib.parse.urlparse(self.path); raw = self.body()
                if u.path == "/device/code": return self.reply(200, {"device_code": "DC-1", "user_code": "ABCD-EFGH", "verification_url": "https://www.google.com/device", "interval": 1, "expires_in": 1800})
                if u.path == "/token":
                    f = dict(urllib.parse.parse_qsl(raw.decode()))
                    if f.get("grant_type", "").endswith("device_code"):
                        return self.reply(200, {"access_token": "AT-1", "refresh_token": "RT-1"}) if me.approved else self.reply(428, {"error": "authorization_pending"})
                    if f.get("grant_type") == "refresh_token" and f.get("refresh_token") == "RT-1": return self.reply(200, {"access_token": "AT-1"})
                    return self.reply(400, {"error": "invalid_grant"})
                if not self.authed(): return self.reply(401, {"error": "unauthorized"})
                if u.path == "/drive/v3/files":
                    m = json.loads(raw); fid = f"F{me.next_id}"; me.next_id += 1; me.files[fid] = dict(m, id=fid, parents=[]); return self.reply(200, {"id": fid})
                if u.path == "/upload/drive/v3/files":
                    boundary = self.headers["Content-Type"].split("boundary=")[1].encode(); parts = raw.split(b"--" + boundary)
                    meta = json.loads(parts[1].split(b"\r\n\r\n", 1)[1].rstrip(b"\r\n")); content = parts[2].split(b"\r\n\r\n", 1)[1][:-2]
                    fid = f"F{me.next_id}"; me.next_id += 1; me.files[fid] = dict(meta, id=fid, content=content); me.uploads.append(fid)
                    return self.reply(200, {"id": fid, "name": meta["name"], "size": len(content)})
                self.reply(404, {})
            def do_GET(self):
                if not self.authed(): return self.reply(401, {"error": "unauthorized"})
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query)).get("q", "")
                out = []
                for f in me.files.values():
                    if "mimeType = 'application/vnd.google-apps.folder'" in q:
                        if f.get("mimeType") == "application/vnd.google-apps.folder" and f"name = '{f['name']}'" in q: out.append(f)
                    elif "in parents" in q:
                        parent = q.split("'")[1]
                        wanted = re.findall(r"name contains '([^']+)'", q)        # like Drive: any of the 'name contains' terms (38.0 R6: both prefixes)
                        if parent in f.get("parents", []) and any(w in f.get("name", "") for w in wanted): out.append(f)
                self.reply(200, {"files": [{"id": f["id"], "name": f["name"]} for f in out]})
            def do_DELETE(self):
                if not self.authed(): return self.reply(401, {})
                me.files.pop(self.path.rsplit("/", 1)[-1], None); self.send_response(204); self.end_headers()
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
    def stop(self): self.srv.shutdown()
