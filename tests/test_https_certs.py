"""HTTPS and certificate management (HTTPS_ASSESSMENT.md, decisions D1 to D8; build plan in section 10).

Covers: the private home CA and its Name Constraints, home certificates (names and addresses, never ports), checks on uploaded certificates,
staged installs and undo, the listener plan (home HTTP and HTTPS ports, internet 80/443, tunnel), real HTTP and HTTPS sockets on this laptop
(verified against the CA), hot reload of a renewed certificate with no restart, the internet listener failing closed, the plain-HTTP policy
from the internet (send to HTTPS / off / allow), the home redirect, the per-request Secure __Host- cookie, HSTS on the internet name only,
and the one-time upgrade of older settings. Nothing here reaches Let's Encrypt, DuckDNS or Cloudflare: local stand-ins only.
"""
import datetime, ipaddress, json, os, socket, ssl, threading, time, urllib.request

import pytest
from cryptography import x509
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, ec

from studyportal import certs, tlsconf, origin, db


def _key(bits=2048): return rsa.generate_private_key(public_exponent=65537, key_size=bits)
def _pem_key(k): return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption())
def _pem(c): return c.public_bytes(serialization.Encoding.PEM)


def _cert(key, names=("study.example.org",), issuer_key=None, issuer=None, days=90, start=-1, ca=False, h=None, eku=True, san=True, cn="x"):
    now = datetime.datetime.now(datetime.timezone.utc)
    subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    b = (x509.CertificateBuilder().subject_name(subj).issuer_name(issuer or subj).public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now + datetime.timedelta(days=start)).not_valid_after(now + datetime.timedelta(days=days))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if eku and not ca: b = b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
    if san:
        alt = []
        for n in names:
            try: alt.append(x509.IPAddress(ipaddress.ip_address(n)))
            except ValueError: alt.append(x509.DNSName(n))
        b = b.add_extension(x509.SubjectAlternativeName(alt), critical=False)
    return b.sign(issuer_key or key, h or hashes.SHA256())


@pytest.fixture(scope="module")
def ca_dir(tmp_path_factory):
    d = str(tmp_path_factory.mktemp("ca"))
    pw = certs.make_ca(d, ["study.example.co.uk"])
    return d, pw


def _serve_tls(ctx_holder, answer=b"HTTP/1.0 200 OK\r\n\r\nok"):
    """A tiny TLS server on a random 127.0.0.1 port that uses whatever context ctx_holder.context is when each connection arrives (like cheroot)."""
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(8); port = srv.getsockname()[1]
    def loop():
        while True:
            try: c, _ = srv.accept()
            except OSError: return
            try:
                s = ctx_holder.context.wrap_socket(c, server_side=True); s.recv(100); s.sendall(answer); s.close()
            except Exception:
                try: c.close()
                except Exception: pass
    threading.Thread(target=loop, daemon=True).start()
    return srv, port


def _peer(port, cafile=None, host="127.0.0.1"):
    """(certificate seen, error) for a TLS connection to 127.0.0.1:port, verified against cafile when given."""
    ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl._create_unverified_context()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=10) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as s:
                der = s.getpeercert(binary_form=True); s.sendall(b"GET / HTTP/1.0\r\n\r\n")
                return x509.load_der_x509_certificate(der), None
    except ssl.SSLError as e:
        return None, getattr(e, "verify_message", None) or str(e)


# ---------------------------------------------------------------------------------------------- the private CA (D3)
def test_ca_is_constrained_to_home_names_and_its_key_is_encrypted(ca_dir):
    d, pw = ca_dir
    ca = certs.ca_cert(d)
    bc = ca.extensions.get_extension_for_class(x509.BasicConstraints)
    assert bc.critical and bc.value.ca and bc.value.path_length == 0
    nc = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert nc.critical
    dns, nets = certs.ca_permitted(ca)
    assert set(certs.HOME_SUFFIXES) <= set(dns) and "study.example.co.uk" in dns and "example.co.uk" not in dns
    assert {str(n) for n in nets} == set(certs.HOME_NETS)
    ku = ca.extensions.get_extension_for_class(x509.KeyUsage).value
    assert ku.key_cert_sign and ku.crl_sign and not ku.digital_signature
    raw = open(certs.ca_files(d)[1], "rb").read()
    assert b"ENCRYPTED PRIVATE KEY" in raw
    with pytest.raises(TypeError): serialization.load_pem_private_key(raw, None)          # useless without the passphrase
    with pytest.raises(certs.CertError): certs.ca_key(d, "wrong-passphrase")
    assert b"PRIVATE" not in certs.ca_public_pem(d)


def test_home_certificate_covers_home_names_and_addresses_never_ports(ca_dir):
    d, pw = ca_dir
    dns, ips = certs.home_names(["192.168.4.20", "8.8.8.8", "10.1.2.3"], "study.home.arpa", hostname="Desk-PC")
    assert dns == ["study.home.arpa", "localhost", "desk-pc.local"] and ips == ["127.0.0.1", "192.168.4.20", "10.1.2.3"]
    cp, kp, skipped = certs.issue_leaf(d, pw, dns + ["www.bank.example"], ips + ["8.8.8.8"])
    assert skipped == ["www.bank.example", "8.8.8.8"], "names the CA can't vouch for are left out"
    c = x509.load_pem_x509_certificate(cp)
    got_dns, got_ips = certs.san_of(c)
    assert got_dns == dns and got_ips == ips
    assert not any(":" in n and not n.count(":") > 1 for n in got_dns), "no port numbers in a certificate"
    life = certs.not_after(c) - certs.not_before(c)
    assert datetime.timedelta(days=396) < life <= datetime.timedelta(days=398)
    assert c.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value == x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH])
    assert not c.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert c.issuer == certs.ca_cert(d).subject


def test_tls_clients_trust_the_home_certificate_by_ip_and_refuse_names_outside_the_constraints(ca_dir, tmp_path):
    d, pw = ca_dir
    cp, kp, _ = certs.issue_leaf(d, pw, ["study.home.arpa", "localhost"], ["127.0.0.1"])
    cf, kf = certs.install(str(tmp_path), "home", cp, kp)
    holder = type("H", (), {})(); holder.context = tlsconf.context(cf, kf)
    srv, port = _serve_tls(holder)
    try:
        seen, err = _peer(port, certs.ca_files(d)[0], "127.0.0.1")
        assert err is None and seen.serial_number == x509.load_pem_x509_certificate(cp).serial_number
        assert _peer(port, certs.ca_files(d)[0], "study.home.arpa")[1] is None
        # a certificate the CA signed for a real website (as a thief with the CA key might) is refused by the client: Name Constraints
        k = _key(); ca = certs.ca_cert(d)
        bad = _cert(k, ["www.bank.example"], issuer_key=certs.ca_key(d, pw), issuer=ca.subject)
        bad = (x509.CertificateBuilder().subject_name(bad.subject).issuer_name(ca.subject).public_key(k.public_key()).serial_number(7)
               .not_valid_before(certs.now() - datetime.timedelta(hours=1)).not_valid_after(certs.now() + datetime.timedelta(days=5))
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
               .add_extension(x509.SubjectAlternativeName([x509.DNSName("www.bank.example")]), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()), critical=False)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(k.public_key()), critical=False).sign(certs.ca_key(d, pw), hashes.SHA256()))
        bcf, bkf = tmp_path / "bad.pem", tmp_path / "bad-key.pem"
        bcf.write_bytes(_pem(bad)); bkf.write_bytes(_pem_key(k))
        holder.context = tlsconf.context(str(bcf), str(bkf))
        seen, err = _peer(port, certs.ca_files(d)[0], "www.bank.example")
        assert seen is None and "subtree" in (err or "")
    finally:
        srv.close()


def test_server_context_refuses_old_tls(ca_dir, tmp_path):
    d, pw = ca_dir
    cp, kp, _ = certs.issue_leaf(d, pw, ["localhost"], ["127.0.0.1"])
    cf, kf = certs.install(str(tmp_path), "home", cp, kp)
    ctx = tlsconf.context(cf, kf)
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2


def test_out_of_date_home_certificate_is_spotted(ca_dir, tmp_path):
    d, pw = ca_dir
    cp, kp, _ = certs.issue_leaf(d, pw, ["localhost"], ["127.0.0.1", "192.168.4.20"])
    cf, _ = certs.install(str(tmp_path), "home", cp, kp)
    ca = certs.ca_cert(d)
    assert certs.leaf_out_of_date(cf, ["localhost"], ["127.0.0.1", "192.168.4.20"], ca) is None
    assert "192.168.4.77" in certs.leaf_out_of_date(cf, ["localhost"], ["127.0.0.1", "192.168.4.77"], ca), "a new laptop address needs a new certificate"
    cp, kp, _ = certs.issue_leaf(d, pw, ["localhost"], ["127.0.0.1"], days=20)
    cf, _ = certs.install(str(tmp_path), "home", cp, kp)
    assert "days left" in certs.leaf_out_of_date(cf, ["localhost"], ["127.0.0.1"], ca)
    assert certs.leaf_out_of_date(str(tmp_path / "none.pem"), [], [], ca) == "there is no home certificate yet"


# ---------------------------------------------------------------------------------------------- uploaded certificates
def test_a_good_upload_passes_and_reports_its_names():
    k = _key(); c = _cert(k, ["study.example.org", "www.study.example.org"])
    probs, warns, info = certs.check_pair(_pem(c), _pem_key(k), ["study.example.org"])
    assert probs == [] and info["names"] == ["study.example.org", "www.study.example.org"] and len(info["fingerprint"]) == 95


@pytest.mark.parametrize("case, expect", [
    ("mismatched key", "doesn't belong"), ("encrypted key", "has a password"), ("expired", "expired"), ("not yet valid", "isn't valid until"),
    ("short key", "too short"), ("sha1", "SHA1"), ("ca as leaf", "certificate authority"), ("no san", "no Subject Alternative Names"),
    ("wrong name", "doesn't cover study.example.org"), ("not pem", "isn't in PEM"), ("key not pem", "isn't a PEM private key"),
    ("too big", "under 64 KB"), ("wrong order", "wrong order"), ("no server auth", "web servers"), ("bad curve", "curve"),
])
def test_bad_uploads_are_refused_with_a_plain_reason(case, expect):
    k = _key(); good = _cert(k); cert, key = _pem(good), _pem_key(k)
    if case == "mismatched key": key = _pem_key(_key())
    elif case == "encrypted key": key = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(b"secret"))
    elif case == "expired": cert = _pem(_cert(k, days=-1, start=-30))
    elif case == "not yet valid": cert = _pem(_cert(k, days=60, start=3))
    elif case == "short key": k2 = _key(1024); cert, key = _pem(_cert(k2)), _pem_key(k2)
    elif case == "sha1":                          # cryptography no longer signs with SHA-1, so this one was made once with openssl (-sha1)
        fx = os.path.join(os.path.dirname(__file__), "fixtures")
        cert, key = open(os.path.join(fx, "sha1-signed-cert.pem"), "rb").read(), open(os.path.join(fx, "sha1-signed-key.pem"), "rb").read()
    elif case == "ca as leaf": cert = _pem(_cert(k, ca=True))
    elif case == "no san": cert = _pem(_cert(k, san=False))
    elif case == "wrong name": cert = _pem(_cert(k, ["other.example.org"]))
    elif case == "not pem": cert = good.public_bytes(serialization.Encoding.DER)
    elif case == "key not pem": key = b"not a key"
    elif case == "too big": cert = cert + b"\n" * (certs.MAX_PEM + 1)
    elif case == "wrong order":
        ik = _key(); inter = _cert(ik, ca=True, cn="Intermediate")
        leaf = _cert(k, issuer_key=ik, issuer=inter.subject)
        cert = _pem(inter) + _pem(leaf)
    elif case == "no server auth":
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = _pem(x509.CertificateBuilder().subject_name(good.subject).issuer_name(good.subject).public_key(k.public_key()).serial_number(3)
                    .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=30))
                    .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
                    .add_extension(x509.SubjectAlternativeName([x509.DNSName("study.example.org")]), critical=False).sign(k, hashes.SHA256()))
    elif case == "bad curve":
        ek = ec.generate_private_key(ec.SECP256K1()); cert, key = _pem(_cert(ek)), ek.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    probs, _, _ = certs.check_pair(cert, key, ["study.example.org"])
    assert probs and any(expect in p for p in probs), probs


def test_a_chain_in_the_right_order_passes_and_wildcards_cover_one_label():
    ik = _key(); inter = _cert(ik, ca=True, cn="Intermediate")
    k = _key(); leaf = _cert(k, ["*.example.org"], issuer_key=ik, issuer=inter.subject)
    probs, _, info = certs.check_pair(_pem(leaf) + _pem(inter), _pem_key(k), ["study.example.org"])
    assert probs == [] and info["chain"] == 2
    assert certs.covers(leaf, "study.example.org") and not certs.covers(leaf, "a.b.example.org") and not certs.covers(leaf, "example.org")


# ---------------------------------------------------------------------------------------------- staged install and undo
def test_install_keeps_the_previous_pair_and_undo_puts_it_back(tmp_path):
    d = str(tmp_path)
    k1 = _key(); c1 = _cert(k1); k2 = _key(); c2 = _cert(k2)
    old_c, old_k = tmp_path / "uploaded-cert.pem", tmp_path / "uploaded-key.pem"        # a certificate from before slots existed
    old_c.write_bytes(_pem(c1)); old_k.write_bytes(_pem_key(k1))
    cf, kf = certs.install(d, "internet", _pem(c2), _pem_key(k2), current=(str(old_c), str(old_k)))
    assert certs.describe(cf)["serial"] == format(c2.serial_number, "X") and certs.has_prev(d, "internet")
    certs.undo(d, "internet")
    assert certs.describe(cf)["serial"] == format(c1.serial_number, "X")
    assert certs.pair_ok(cf, kf)
    certs.undo(d, "internet")                                                           # undo again: back to the newer one
    assert certs.describe(cf)["serial"] == format(c2.serial_number, "X")


def test_a_pair_that_does_not_load_changes_nothing(tmp_path):
    d = str(tmp_path)
    k1 = _key(); c1 = _cert(k1)
    cf, kf = certs.install(d, "home", _pem(c1), _pem_key(k1))
    before = open(cf, "rb").read()
    with pytest.raises(certs.CertError): certs.install(d, "home", _pem(_cert(_key())), _pem_key(k1))
    assert open(cf, "rb").read() == before and certs.pair_ok(cf, kf)
    assert not [f for f in os.listdir(os.path.join(d, "certs")) if f.startswith(".")], "no staging files left behind"


# ---------------------------------------------------------------------------------------------- listeners (D2, D4)
def test_plan_before_the_change_is_unchanged():
    ls, notes = tlsconf.plan({"port": "5000"})
    assert [(l["name"], l["port"], l["tls"], l["tag"]) for l in ls] == [("home", 5000, None, "lan")] and not notes
    ls, _ = tlsconf.plan({"port": "5000", "https": "1"})
    assert [(l["name"], l["port"], l["tls"]) for l in ls] == [("home", 5000, "home")], "HTTPS on the home port, as before"
    ls, _ = tlsconf.plan({"port": "5000", "internet_mode": "tunnel", "tunnel_port": "5081"})
    assert [(l["name"], l["host"], l["port"], l["tls"], l["tag"]) for l in ls] == [("home", "0.0.0.0", 5000, None, "lan"), ("tunnel", "127.0.0.1", 5081, None, "tunnel")]
    ls, _ = tlsconf.plan({"port": "3000", "internet_mode": "forward"})
    assert [l["name"] for l in ls] == ["home"], "the older forwarding setup still uses the home port only"


def test_plan_with_separate_home_ports_internet_ports_and_tunnel_https():
    s = {"port": "3000", "bind_host": "0.0.0.0", "https": "1", "home_https_port": "3443", "internet_mode": "both", "internet_http_port": "80",
         "internet_https_port": "443", "tunnel_port": "5081", "tunnel_https": "1"}
    ls, notes = tlsconf.plan(s)
    assert [(l["name"], l["port"], l["tls"], l["tag"]) for l in ls] == [
        ("home", 3000, None, "lan"), ("home-https", 3443, "home", "lan"), ("internet-https", 443, "internet", "inet"),
        ("internet-http", 80, None, "inet"), ("tunnel", 5081, "internet", "tunnel")] and not notes
    ls, _ = tlsconf.plan(dict(s, internet_http="off"))
    assert "internet-http" not in [l["name"] for l in ls], "Off: no plain HTTP listener on the internet at all"
    assert tlsconf.home_scheme(s) == "http" and tlsconf.home_scheme(dict(s, home_https_port="")) == "https"


def test_clashing_ports_are_left_out_with_a_note():
    ls, notes = tlsconf.plan({"port": "443", "internet_mode": "direct"})
    assert [l["name"] for l in ls] == ["home", "internet-http"] and "port 443" in notes[0]
    assert tlsconf.port_problems({"Home HTTP port": ("3000", 1024), "Home HTTPS port": ("3000", 1024)}) == ["Home HTTPS port and Home HTTP port can't both use port 3000."]
    assert tlsconf.port_problems({"Home HTTPS port": ("80", 1024)}) == ["Home HTTPS port must be a number from 1024 to 65535."]
    assert tlsconf.port_problems({"Internet HTTPS port": ("443", 1), "Internet HTTP port": ("80", 1)}) == []


def test_the_internet_https_listener_never_starts_without_a_certificate(portal, monkeypatch):
    import serve
    monkeypatch.setattr(serve, "can_bind", lambda h, p: True)
    s = {"port": "5000", "internet_mode": "direct", "internet_http": "redirect", "internet_cert_file": "", "internet_key_file": ""}
    ls, _ = tlsconf.plan(s)
    ready = serve.check_listeners(portal.con, s, ls, 5000)
    assert [l["name"] for l in ready] == ["home", "internet-http"], "fails closed: no internet HTTPS without a certificate"
    note = portal.one("SELECT text FROM notifications ORDER BY id DESC LIMIT 1")[0]
    assert "Internet (HTTPS) wasn't started" in note and "Nothing is served there without HTTPS" in note
    s2 = {"port": "5000", "https": "1", "cert_file": "", "key_file": ""}
    ready = serve.check_listeners(portal.con, s2, tlsconf.plan(s2)[0], 5000)
    assert [(l["name"], l["tls"]) for l in ready] == [("home", None)], "the home port falls back to HTTP, as before"


# ---------------------------------------------------------------------------------------------- real sockets: HTTP and HTTPS together, hot reload
def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def _get(url, cafile=None, host=None):
    """GET over a real socket (http.client, not urllib, which the shared test set-up replaces with a fake)."""
    import http.client, urllib.parse
    u = urllib.parse.urlparse(url)
    for _ in range(60):
        try:
            if u.scheme == "https":
                conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=10, context=ssl.create_default_context(cafile=cafile) if cafile else ssl._create_unverified_context())
            else:
                conn = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
            conn.request("GET", u.path or "/", headers={"Host": host} if host else {})
            r = conn.getresponse(); body = r.read(); hd = {k: v for k, v in r.getheaders()}; conn.close()
            return r.status, hd, body
        except ssl.SSLError: raise
        except OSError: time.sleep(0.25)
    raise AssertionError("listener never answered: " + url)


def test_home_http_and_https_ports_serve_together_and_a_renewed_certificate_is_used_without_a_restart(portal, ca_dir, monkeypatch):
    import serve
    d, pw = ca_dir
    hp, sp = _free_port(), _free_port()
    dns, ips = certs.home_names([], "", hostname="")
    cp, kp, _ = certs.issue_leaf(d, pw, dns, ips)
    cf, kf = certs.install(portal.dir, "home", cp, kp)
    for k, v in (("cert_file", cf), ("key_file", kf), ("https", "1"), ("home_https_port", str(sp)), ("port", str(hp)), ("bind_host", "127.0.0.1")):
        db.set_setting(portal.con, k, v, portal.db_path)
    portal.con.commit()
    s = db.get_settings(portal.con, portal.db_path)
    tlsconf.forget()
    ls = serve.check_listeners(portal.con, s, tlsconf.plan(s)[0], hp)
    assert [(l["name"], l["port"], l["tls"]) for l in ls] == [("home", hp, None), ("home-https", sp, "home")]
    for l in ls: threading.Thread(target=serve.serve_one, args=(portal.app, l, s), daemon=True).start()
    try:
        st, hd, body = _get(f"http://127.0.0.1:{hp}/login")
        assert st == 200 and b"Sign in" in body and "Strict-Transport-Security" not in hd
        st, hd, body = _get(f"https://127.0.0.1:{sp}/login", cafile=certs.ca_files(d)[0])     # verified against the home CA, by IP address
        assert st == 200 and "__Host-session=" in hd.get("Set-Cookie", "") and "Secure" in hd.get("Set-Cookie", "")
        assert "Strict-Transport-Security" not in hd, "D6: no HSTS on the home network"
        first, _ = _peer(sp, certs.ca_files(d)[0])
        cp2, kp2, _ = certs.issue_leaf(d, pw, dns, ips)
        certs.install(portal.dir, "home", cp2, kp2)                     # renewal writes the same files
        assert tlsconf.reload("home", cf, kf) == "reloaded"
        second, _ = _peer(sp, certs.ca_files(d)[0])
        assert second.serial_number == x509.load_pem_x509_certificate(cp2).serial_number != first.serial_number, "new connections get the new certificate"
        assert tlsconf.reload("home", cf, kf) == "same"
        st, _, _ = _get(f"https://127.0.0.1:{sp}/login", cafile=certs.ca_files(d)[0])
        assert st == 200
    finally:
        tlsconf.forget()


def test_a_broken_certificate_on_disk_keeps_the_old_one_in_use(tmp_path, ca_dir):
    d, pw = ca_dir
    cp, kp, _ = certs.issue_leaf(d, pw, ["localhost"], ["127.0.0.1"])
    cf, kf = certs.install(str(tmp_path), "home", cp, kp)
    holder = type("H", (), {})(); holder.context = tlsconf.context(cf, kf)
    tlsconf.forget(); tlsconf.register("home", holder, cf, kf)
    try:
        old = holder.context
        time.sleep(0.05); open(kf, "wb").write(_pem_key(_key()))        # a key that doesn't match
        assert tlsconf.reload("home", cf, kf).startswith("failed") and holder.context is old
    finally:
        tlsconf.forget()


# ---------------------------------------------------------------------------------------------- request rules (D5, D2) and cookies / HSTS (D6)
def _set(portal, **kv):
    for k, v in kv.items(): db.set_setting(portal.con, k, v, portal.db_path)
    portal.con.commit()


INET = {origin.LISTENER_KEY: "inet", "REMOTE_ADDR": "203.0.113.9"}
TUNNEL = {origin.LISTENER_KEY: "tunnel", "REMOTE_ADDR": "127.0.0.1"}


def test_plain_http_from_the_internet_is_sent_to_https_by_default(portal):
    _set(portal, internet_mode="direct", public_host="study.example.org")
    c = portal.app.test_client()
    r = c.get("/login?next=%2Fhome", base_url="http://study.example.org", environ_base=INET)
    assert r.status_code == 308 and r.headers["Location"] == "https://study.example.org/login?next=%2Fhome"
    _set(portal, internet_https_port="8443")
    assert c.get("/login", base_url="http://study.example.org", environ_base=INET).headers["Location"] == "https://study.example.org:8443/login"
    r = c.post("/login", data={"username": "admin", "password": "x"}, base_url="http://study.example.org", environ_base=INET)
    assert r.status_code == 403 and b"only available over HTTPS" in r.data, "a form sent over plain HTTP is refused, not acted on"
    r = c.get("/login", base_url="http://evil.example", environ_base=INET)
    assert r.status_code in (400, 403) or "evil.example" not in r.headers.get("Location", ""), "never redirected to a name someone else chose"


def test_http_policy_off_refuses_and_allow_serves_but_lets_encrypt_is_always_answered(portal):
    from studyportal import acme
    _set(portal, internet_mode="direct", public_host="study.example.org", internet_http="off")
    c = portal.app.test_client()
    assert c.get("/login", base_url="http://study.example.org", environ_base=INET).status_code == 403
    acme.CHALLENGES["tok123"] = "tok123.thumb"
    try:
        r = c.get("/.well-known/acme-challenge/tok123", base_url="http://study.example.org", environ_base=INET)
        assert r.status_code == 200 and r.data == b"tok123.thumb"
    finally:
        acme.CHALLENGES.clear()
    _set(portal, internet_http="allow")
    r = c.get("/login", base_url="http://study.example.org", environ_base=INET)
    assert r.status_code == 200 and "Strict-Transport-Security" not in r.headers


def test_tunnel_visitors_on_plain_http_follow_the_policy_too(portal):
    _set(portal, internet_mode="tunnel", public_host="study.example.org")
    c = portal.app.test_client()
    h = {"CF-Connecting-IP": "203.0.113.9", "CF-Visitor": '{"scheme":"http"}'}
    r = c.get("/login", base_url="http://study.example.org", environ_base=TUNNEL, headers=h)
    assert r.status_code == 308 and r.headers["Location"] == "https://study.example.org/login", "no port: Cloudflare serves 443"
    r = c.get("/login", base_url="http://study.example.org", environ_base=TUNNEL, headers=dict(h, **{"CF-Visitor": '{"scheme":"https"}'}))
    assert r.status_code == 200 and r.headers.get("Strict-Transport-Security") == "max-age=31536000"
    assert "__Host-session=" in r.headers.get("Set-Cookie", "") and "Secure" in r.headers.get("Set-Cookie", "")


def test_home_devices_can_be_sent_to_the_home_https_port_but_the_laptop_never_is(portal):
    _set(portal, https="1", home_https_port="5443", port="5000")
    c = portal.app.test_client()
    assert c.get("/login", base_url="http://localhost", environ_base={"REMOTE_ADDR": "192.168.4.30"}).status_code == 200, "off by default (D2)"
    _set(portal, home_redirect="1")
    r = c.get("/login?a=1", base_url="http://localhost:5000", environ_base={"REMOTE_ADDR": "192.168.4.30"})
    assert r.status_code == 308 and r.headers["Location"] == "https://localhost:5443/login?a=1"
    assert c.get("/login", base_url="http://localhost:5000", environ_base={"REMOTE_ADDR": "127.0.0.1"}).status_code == 200, "127.0.0.1 is always a way in"
    _set(portal, home_https_port="")
    assert c.get("/login", base_url="http://localhost", environ_base={"REMOTE_ADDR": "192.168.4.30"}).status_code == 200, "no separate port: nothing to send to"


def test_cookie_is_secure_and_host_prefixed_on_https_only(portal):
    c = portal.app.test_client()
    r = c.get("/login", base_url="http://localhost", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    ck = r.headers.get("Set-Cookie", "")
    assert ck.startswith("session=") and "Secure" not in ck and "HttpOnly" in ck and "SameSite=Lax" in ck
    c2 = portal.app.test_client()
    ck = c2.get("/login", base_url="https://localhost", environ_base={"REMOTE_ADDR": "127.0.0.1"}).headers.get("Set-Cookie", "")
    assert ck.startswith("__Host-session=") and "Secure" in ck and "HttpOnly" in ck and "Path=/" in ck and "Domain" not in ck


def test_signing_in_over_https_works_with_the_new_cookie(portal):
    from tests import run_all as R
    c = portal.app.test_client()
    h = c.get("/login", base_url="https://localhost", environ_base={"REMOTE_ADDR": "127.0.0.1"}).get_data(as_text=True)
    import re
    tok = re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
    r = c.post("/login", data={"csrf": tok, "username": "admin", "password": R.PW_ADMIN}, base_url="https://localhost", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert r.status_code in (302, 303)
    r = c.get("/admin", base_url="https://localhost", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert r.status_code in (200, 302) and b"Sign in" not in r.data[:4000] or r.status_code == 302


def test_hsts_only_on_the_internet_name_and_never_while_http_is_allowed(portal):
    c = portal.app.test_client()
    assert "Strict-Transport-Security" not in c.get("/login", base_url="https://localhost", environ_base={"REMOTE_ADDR": "127.0.0.1"}).headers
    _set(portal, internet_mode="direct", public_host="study.example.org", portal_fqdn="study.home.arpa", https="1")
    assert "Strict-Transport-Security" not in c.get("/login", base_url="https://study.home.arpa", environ_base={"REMOTE_ADDR": "192.168.4.30"}).headers
    assert c.get("/login", base_url="https://study.example.org", environ_base=INET).headers.get("Strict-Transport-Security") == "max-age=31536000"
    _set(portal, internet_http="allow")
    assert "Strict-Transport-Security" not in c.get("/login", base_url="https://study.example.org", environ_base=INET).headers


def test_direct_internet_listener_always_counts_as_the_internet():
    o = origin.classify({origin.LISTENER_KEY: "inet"}, {"X-Forwarded-For": "192.168.4.30"}, "192.168.4.30", {})
    assert o["origin"] == "internet" and o["ip"] == "192.168.4.30" and o["via"] == "inet"
    o = origin.classify({origin.LISTENER_KEY: "inet"}, {}, "127.0.0.1", {})
    assert o["origin"] == "internet", "even the laptop itself, on the internet port"
    assert origin.classify({}, {}, "192.168.4.30", {})["origin"] == "home"


# ---------------------------------------------------------------------------------------------- upgrade
def test_upgrade_keeps_an_older_http_forwarding_setup_working_and_tells_admins(tmp_path):
    p = str(tmp_path / "portal.db"); con = db.connect(p); db.init(p)
    con = db.connect(p)
    db.set_setting(con, "internet_mode", "forward", p); db.set_setting(con, "https", "0", p); con.commit()
    notes = tlsconf.tidy_settings(con, p)
    s = db.get_settings(con, p)
    assert s["internet_http"] == "allow" and notes and "plain HTTP" in notes[0]
    assert tlsconf.tidy_settings(con, p) == [], "only once"
    con.close()


def test_upgrade_changes_nothing_for_other_setups(tmp_path):
    for mode, https in (("off", "0"), ("tunnel", "0"), ("forward", "1")):
        p = str(tmp_path / f"{mode}{https}.db"); db.init(p); con = db.connect(p)
        db.set_setting(con, "internet_mode", mode, p); db.set_setting(con, "https", https, p); con.commit()
        assert tlsconf.tidy_settings(con, p) == [] and db.get_settings(con, p)["internet_http"] == "redirect"
        con.close()


def test_new_secrets_are_stored_sealed(tmp_path):
    p = str(tmp_path / "portal.db"); db.init(p); con = db.connect(p)
    db.set_setting(con, "home_ca_pass", "pass-phrase-123", p); db.set_setting(con, "cf_dns_token", "cf-token-456", p); con.commit()
    raw = dict(con.execute("SELECT key, value FROM settings WHERE key IN ('home_ca_pass', 'cf_dns_token')").fetchall())
    assert "pass-phrase-123" not in raw["home_ca_pass"] and "cf-token-456" not in raw["cf_dns_token"]
    s = db.get_settings(con, p)
    assert s["home_ca_pass"] == "pass-phrase-123" and s["cf_dns_token"] == "cf-token-456"
    con.close()
