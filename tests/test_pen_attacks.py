"""Phase 9: manual attacks, each proven impossible here on temporary portals (the ZAP and sqlmap runs on the local copy are separate).

What earlier suites already prove is not repeated (route matrix: every route as all 10 users; test_integration_security, test_v36_security,
test_v37_passwords and run_all.py: isolation between families, open redirects, security headers and cookie flags, token reuse and cross-purpose
use, host-header poisoning of emailed links, reset signs other sessions out). This file adds:
- CSRF on EVERY form: each POST route without the form token, as each kind of user, is refused and changes nothing at all;
- a stolen session cookie stops working after sign-out and after a password change; a cookie from before sign-in is never signed in (fixation);
- the sign-in and forgotten-password pages answer the same for a real and an unknown account (no enumeration);
- path traversal through pictures and backup downloads;
- forged forwarding headers never make an internet request count as home (2-step bypass) or reach the recovery console;
- guessing 2-step codes blocks the account; the right code no longer works;
- an error page shows no traceback, file path or secret;
- outbound addresses can't be steered (SSRF): user input only ever goes into the query, never the host."""
import hashlib
import os
import re
import sqlite3
import time
import urllib.parse

import pytest

import tests.run_all as R
from studyportal import netsetup, otp, security, v36 as V36
from tests.conftest import csrf_of
from tests.route_inventory import inventory
from tests.test_route_matrix import FORM, address, order, samples

ROLES = ["anon", "student", "parent", "viewer", "admin", "auditor", "god", "parent2", "student2"]
QUIET = {"sessions"}                     # last_seen moves on every signed-in request


def fingerprint(path):
    """A hash of every row of every table (except sessions' activity times), read with a separate connection."""
    c = sqlite3.connect(path); out = {}
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        if t in QUIET: out[t] = c.execute(f'SELECT COUNT(*), COALESCE(SUM(revoked), 0) FROM "{t}"').fetchone(); continue
        h = hashlib.sha256()
        for r in c.execute(f'SELECT * FROM "{t}" ORDER BY 1'): h.update(repr(r).encode())
        out[t] = h.hexdigest()
    c.close(); return out


# ------------------------------------------------------------------------------------------------ CSRF on every form
@pytest.mark.parametrize("role", ROLES)
def test_every_post_without_the_form_token_is_refused_and_changes_nothing(portal, clients, role):
    p = portal; c = clients[role]
    p.con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('susp_forbidden_max', '100000')"); p.con.commit()
    s = samples(p); before = fingerprint(p.db_path); got = {}
    for row in sorted(inventory(p.app), key=order):
        if row["method"] != "POST": continue
        form = dict(FORM[row["endpoint"]](s)) if row["endpoint"] in FORM else {}
        form.pop("csrf", None)
        r = c.post(address(row["rule"], row["endpoint"], s), dict(form, _manual=1), follow=False)
        got[row["rule"]] = r.status_code
        if r.status_code != 400: continue
        assert "Traceback" not in r.get_data(as_text=True)
    # 38.0 (D38-7): Telegram's webhook carries its own secret instead of a form token: without it the answer is 404 and nothing changes
    wrong = {k: v for k, v in got.items() if v != (404 if k == "/telegram/webhook" else 400)}
    assert not wrong, f"{role}: POSTs without the form token that weren't refused with 400: {wrong}"
    assert len(got) > 90
    after = fingerprint(p.db_path)
    assert {t for t in before if before[t] != after.get(t)} == set(), f"{role}: a refused form still changed the data"


# ------------------------------------------------------------------------------------------------ session theft and fixation
def cookie(c):
    k = c.c.get_cookie("session"); return k.value if k else None


def thief_with(p, value):
    t = R.Client(p.app); t.c.set_cookie("session", value); return t


def signed_in(c, home="/parent"):
    r = c.get(home, follow=False); return r.status_code == 200


def test_a_stolen_session_cookie_stops_working_after_sign_out(portal):
    p = portal; v = p.client("parent"); stolen = cookie(v)
    t = thief_with(p, stolen); assert signed_in(t)                     # the copy works while the owner is signed in (that is what a cookie is)
    v.get("/logout"); assert not signed_in(v)
    assert not signed_in(thief_with(p, stolen)), "a copied cookie still worked after the owner signed out"


def test_a_cookie_stolen_from_another_device_stops_working_after_a_password_change(portal):
    p = portal; other = p.client("parent"); stolen = cookie(other)             # the thief copied the cookie of the parent's other device
    v = p.client("parent")
    r = v.post("/password", {"csrf": csrf_of(v, "/password"), "current": R.PW_PARENT, "new": "Brand-New-Lantern-77", "confirm": "Brand-New-Lantern-77"})
    assert "Password changed" in v.text(r) and signed_in(v)
    assert not signed_in(thief_with(p, stolen)), "a cookie of another device still worked after the password change"


# SD-036, fixed in 38.0 (V38-B30)
def test_a_cookie_stolen_from_this_browser_stops_working_after_a_password_change(portal):
    p = portal; v = p.client("parent"); stolen = cookie(v)
    r = v.post("/password", {"csrf": csrf_of(v, "/password"), "current": R.PW_PARENT, "new": "Brand-New-Lantern-77", "confirm": "Brand-New-Lantern-77"})
    assert "Password changed" in v.text(r)
    assert signed_in(v), "the person who changed it stays signed in"
    assert not signed_in(thief_with(p, stolen)), "a cookie copied before the password change still worked (the session wasn't renewed)"


def test_a_cookie_from_before_sign_in_is_never_signed_in_and_each_sign_in_gets_a_new_session(portal):
    p = portal; attacker = p.client(); attacker.get("/login"); planted = cookie(attacker)
    victim = thief_with(p, planted)                                      # the victim's browser is given the attacker's cookie
    victim.login("parent", R.PW_PARENT); assert signed_in(victim)
    assert not signed_in(thief_with(p, planted)), "the planted cookie became signed in (session fixation)"
    sids = {r[0] for r in p.q("SELECT id FROM sessions WHERE user_id = (SELECT id FROM users WHERE username = 'parent') AND revoked = 0")}
    again = p.client(); again.login("parent", R.PW_PARENT)
    new = {r[0] for r in p.q("SELECT id FROM sessions WHERE user_id = (SELECT id FROM users WHERE username = 'parent') AND revoked = 0")} - sids
    assert len(new) == 1 and cookie(again) != cookie(victim)


# ------------------------------------------------------------------------------------------------ account enumeration
def flash_text(c, r):
    h = c.text(r); return re.sub(r"\s+", " ", " ".join(re.findall(r'class="alert-text">(.*?)</span>', h, re.S))).strip()


def test_sign_in_and_forgotten_password_answer_the_same_for_real_and_unknown_accounts(portal):
    p = portal; out = {}
    for who in ("parent", "nobody-here-x"):
        c = p.client(); times = []
        for _ in range(3):
            t0 = time.perf_counter(); r = c.post("/login", {"csrf": c.csrf("/login"), "username": who, "password": "Wrong-Guess-1234"}); times.append(time.perf_counter() - t0)
        f = c.post("/forgot", {"csrf": c.csrf("/forgot"), "username": who})
        out[who] = (r.status_code, flash_text(c, r), f.status_code, flash_text(c, f), sorted(times)[1])
    real, fake = out["parent"], out["nobody-here-x"]
    assert real[:4] == fake[:4], f"the answers differ: {real[:4]} vs {fake[:4]}"
    assert fake[4] > real[4] / 4, f"an unknown name is answered much faster ({fake[4]:.3f} s vs {real[4]:.3f} s), which tells real names apart"


# ------------------------------------------------------------------------------------------------ path traversal
TRAVERSALS = ["../portal.db", "..%2fportal.db", "..%252fportal.db", "%2e%2e/portal.db", "..\\portal.db", "..%5cportal.db", "....//portal.db",
              "../secret.key", "../../study_portal/studyportal/config.py", "C:/Windows/win.ini", "/etc/passwd", "%2e%2e%2f%2e%2e%2fsecret.key"]


@pytest.mark.parametrize("who", ["anon", "student", "admin"])
def test_pictures_and_backup_downloads_refuse_path_traversal(portal, clients, who):
    p = portal; c = clients[who]
    for t in TRAVERSALS:
        for url in (f"/media/{t}", f"/parent/backups/{t}", f"/parent/backups/StudyDesk-backup-{t}"):
            r = c.get(url, follow=False)
            if r.status_code in (301, 308):                                   # Werkzeug merging a double slash: stays on the portal, then checked again
                loc = r.headers.get("Location", ""); assert loc.startswith("/") or loc.startswith("http://localhost/"), loc
                r = c.get(url, follow=True)
            body = r.get_data()
            assert r.status_code in (302, 400, 403, 404, 405) or (r.status_code == 200 and b'name="password"' in body), f"{url}: {r.status_code}"
            assert b"SQLite format" not in body and b"[fonts]" not in body and b"root:" not in body and b"VERSION" not in body, url


# ------------------------------------------------------------------------------------------------ forged forwarding headers
def test_forged_forwarding_headers_never_count_as_home():
    s = {}
    assert V36.on_home_network("192.168.1.5", {}, s) and V36.on_home_network("127.0.0.1", {}, s)
    for ip, hdr in (("203.0.113.9", {"X-Forwarded-For": "192.168.1.5"}), ("203.0.113.9", {"X-Real-IP": "127.0.0.1"}),
                    ("127.0.0.1", {"X-Forwarded-For": "8.8.8.8"}), ("127.0.0.1", {"Forwarded": "for=8.8.8.8"}), ("127.0.0.1", {"CF-Connecting-IP": "8.8.8.8"}),
                    ("127.0.0.1", {"True-Client-IP": "1.1.1.1"})):
        assert not V36.on_home_network(ip, hdr, s), (ip, hdr)


def test_an_internet_sign_in_with_a_forged_home_address_still_needs_2_step(portal):
    p = portal
    for ip, hdr in (("203.0.113.9", {"X-Forwarded-For": "192.168.1.5"}), ("127.0.0.1", {"X-Forwarded-For": "203.0.113.9"})):
        c = R.Client(p.app, ip=ip)
        tok = c.csrf("/login")
        r = c.c.post("/login", data={"csrf": tok, "username": "parent", "password": R.PW_PARENT}, headers=hdr, environ_base={"REMOTE_ADDR": ip}, follow_redirects=False)
        assert not signed_in(c), f"signed in from {ip} with {hdr} without 2-step"


def test_the_recovery_console_ignores_forged_local_addresses(portal):
    from studyportal import recovery
    p = portal; secret = recovery.setup(p.dir, "keeper", "Recovery-Pass-2026!"); recovery.arm(p.dir, 15)
    for ip, hdr in (("192.168.1.5", {"X-Forwarded-For": "127.0.0.1"}), ("203.0.113.9", {"X-Real-IP": "127.0.0.1", "Host": "localhost:5000"})):
        c = R.Client(p.app, ip=ip)
        r = c.c.get(f"/{secret}", headers=hdr, environ_base={"REMOTE_ADDR": ip})
        assert r.status_code in (403, 404) and "keeper" not in r.get_data(as_text=True), (ip, hdr, r.status_code)


# ------------------------------------------------------------------------------------------------ 2-step code guessing
def test_guessing_2_step_codes_blocks_the_account_and_the_right_code_stops_working(portal):
    p = portal; secret = security.totp_secret()
    p.con.execute("UPDATE users SET totp_enabled = 1, totp_secret = ?, access_mode = 'internet' WHERE username = 'parent'", (secret,)); p.con.commit()   # 38.0 (D38-10): per-account access mode
    c = R.Client(p.app, ip="203.0.113.9")                                    # from the internet: 2-step is always asked
    c.login("parent", R.PW_PARENT)
    assert c.get("/login/2fa", follow=False).status_code == 200
    right = security.totp_code(secret)
    tries = 0
    for n in range(12):
        bad = f"{(int(right) + 1 + n * 7919) % 1000000:06d}"
        if security.totp_verify(secret, bad): continue
        r = c.post("/login/2fa", {"csrf": c.csrf("/login/2fa"), "code": bad}, follow=False); tries += 1
        if r.status_code in (302, 303) and "/login" in r.headers.get("Location", "") and "2fa" not in r.headers.get("Location", ""): break
    assert tries <= 6, f"{tries} wrong codes were allowed"
    blocked = p.one("SELECT active, locked_until FROM users WHERE username = 'parent'")
    c2 = R.Client(p.app, ip="203.0.113.9"); c2.login("parent", R.PW_PARENT)
    r = c2.post("/login/2fa", {"csrf": c2.csrf("/login/2fa"), "code": security.totp_code(secret)}, follow=False)
    assert not signed_in(c2), f"the right code still signed in after the guessing (account state {tuple(blocked)})"


# ------------------------------------------------------------------------------------------------ error pages
def test_an_error_page_shows_no_traceback_path_or_secret(portal):
    p = portal; c = p.client("parent")
    key = open(os.path.join(p.dir, "secret.key")).read().strip()
    def boom(*a, **k): raise RuntimeError(f"kaboom {key} at C:\\study_portal\\studyportal\\app.py")
    ep = next(e for e in ("help_page", "help_index", "help") if e in p.app.view_functions)
    real = p.app.view_functions[ep]; p.app.view_functions[ep] = boom
    try: r = c.get("/help", follow=False)
    finally: p.app.view_functions[ep] = real
    body = r.get_data(as_text=True)
    assert r.status_code == 500
    for bad in ("Traceback", "kaboom", key, "studyportal\\", "studyportal/", "RuntimeError", "File \""):
        assert bad not in body, bad


# ------------------------------------------------------------------------------------------------ outbound addresses (SSRF)
def test_a_duckdns_name_cant_steer_the_request_to_another_host(monkeypatch):
    seen = []
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"KO"
    monkeypatch.setattr(netsetup.urllib.request, "urlopen", lambda url, *a, **k: seen.append(url if isinstance(url, str) else url.full_url) or Resp())
    # the address as shipped: run_all (earlier in the same run) points DUCKDNS_URL at its local stand-in and leaves it there
    monkeypatch.setattr(netsetup, "DUCKDNS_URL", re.search(r'^DUCKDNS_URL = "([^"]+)"', open(netsetup.__file__, encoding="utf-8").read(), re.M).group(1))
    for name in ("evil.example/x?", "x@127.0.0.1", "a#@169.254.169.254", "home\r\nHost: evil.example", "//evil.example", "home.duckdns.org@evil.example"):
        netsetup.duckdns_update(name, "token")
    assert seen and all(urllib.parse.urlsplit(u).hostname == "www.duckdns.org" and urllib.parse.urlsplit(u).path == "/update" for u in seen), seen


def test_message_targets_cant_carry_an_address():
    for ch in ("ntfy", "telegram", "sms"):
        for bad in ("../../admin", "https://evil.example/x", "topic/../../x", "studydesk-abc\r\nX: y", "127.0.0.1:8080/x"):
            assert not otp.valid_target(ch, bad), (ch, bad)
