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
        c = p.client()
        r = c.post("/login", {"csrf": c.csrf("/login"), "username": who, "password": "Wrong-Guess-1234"})
        f = c.post("/forgot", {"csrf": c.csrf("/forgot"), "username": who})
        out[who] = (r.status_code, flash_text(c, r), f.status_code, flash_text(c, f))
    assert out["parent"] == out["nobody-here-x"], f"the answers differ: {out}"


@pytest.mark.xfail(strict=True, reason="SD-038 (open for 38.0): sign-in checks the password only for an existing, active, unlocked account, "
                                       "so an unknown, locked or switched-off name is answered faster (timing tells real names apart)")
def test_sign_in_spends_the_same_password_work_on_every_name(portal, monkeypatch):
    """Timing, measured without a clock: every wrong sign-in must compute one password hash (scrypt, or PBKDF2 for an old hash),
    whether or not the name exists, so the answer takes as long either way. (A stopwatch version of this check was borderline: unknown
    names were answered in a quarter of the time.)"""
    import hashlib
    p = portal; calls = []
    real_scrypt, real_pbkdf2 = hashlib.scrypt, hashlib.pbkdf2_hmac
    monkeypatch.setattr(hashlib, "scrypt", lambda *a, **k: calls.append("scrypt") or real_scrypt(*a, **k))
    monkeypatch.setattr(hashlib, "pbkdf2_hmac", lambda *a, **k: calls.append("pbkdf2") or real_pbkdf2(*a, **k))
    p.con.execute("UPDATE users SET active = 0 WHERE username = 'viewer'")
    p.con.execute("UPDATE users SET locked_until = '2999-01-01 00:00:00' WHERE username = 'auditor'"); p.con.commit()
    work = {}
    for who in ("parent", "nobody-here-x", "viewer", "auditor"):
        c = R.Client(p.app, ip="192.168.1.50"); tok = c.csrf("/login", ip="192.168.1.50"); calls.clear()
        c.post("/login", {"csrf": tok, "username": who, "password": "Wrong-Guess-1234"}, ip="192.168.1.50"); work[who] = len(calls)
    assert work["parent"] >= 1 and len(set(work.values())) == 1, f"password hashes computed per wrong sign-in: {work}"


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
    shipped = re.search(r'^DUCKDNS_URL = "([^"]+)"', open(netsetup.__file__, encoding="utf-8").read(), re.M).group(1)
    monkeypatch.setattr(netsetup, "DUCKDNS_URL", shipped)          # run_all.py points it at its local stand-in and leaves it there
    for name in ("evil.example/x?", "x@127.0.0.1", "a#@169.254.169.254", "home\r\nHost: evil.example", "//evil.example", "home.duckdns.org@evil.example"):
        netsetup.duckdns_update(name, "token")
    assert seen and all(urllib.parse.urlsplit(u).hostname == "www.duckdns.org" and urllib.parse.urlsplit(u).path == "/update" for u in seen), seen


def test_message_targets_cant_carry_an_address():
    for ch in ("ntfy", "telegram", "sms"):
        for bad in ("../../admin", "https://evil.example/x", "topic/../../x", "studydesk-abc\r\nX: y", "127.0.0.1:8080/x"):
            assert not otp.valid_target(ch, bad), (ch, bad)


# ------------------------------------------------------------------------------------------------ security headers (found by ZAP, Phase 9)
@pytest.mark.xfail(strict=True, reason="SD-037 (open for 38.0): the Content-Security-Policy has no base-uri or form-action, which don't fall back to default-src")
def test_the_content_security_policy_also_limits_base_addresses_and_form_targets(portal, clients):
    for who, page in (("anon", "/login"), ("student", "/student"), ("parent", "/parent"), ("admin", "/parent/settings")):
        csp = clients[who].get(page, follow=False).headers.get("Content-Security-Policy", "")
        d = {x.strip().split(" ")[0]: x.strip() for x in csp.split(";") if x.strip()}
        assert d.get("base-uri") in ("base-uri 'self'", "base-uri 'none'"), (who, csp)
        assert d.get("form-action") == "form-action 'self'", (who, csp)


@pytest.mark.xfail(strict=True, reason="SD-039 (open for 38.0): two 'Show me the answer' or 'Fix it' requests for the same question at the same moment: "
                                       "the second is a 500 error page (UNIQUE constraint on corrections)")
def test_a_second_fix_it_request_at_the_same_moment_gets_the_plain_message(portal, monkeypatch):
    """Found by ZAP (student scan of the local copy): its spider posted 'Show me the answer' on several threads at once and 12 requests
    got 500. Here the other request is made to arrive between the page's check and its insert, every time."""
    import sys
    from studyportal import db as DB
    p = portal; tid = p.ids["evaluated"]
    p.con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('show_results', '1')"); p.con.commit()
    qid = p.one("SELECT r.question_id FROM responses r JOIN questions q ON q.id = r.question_id WHERE r.attempt_id = ? AND r.marks < q.marks "
                "ORDER BY r.question_id LIMIT 1", (tid,))[0]
    s = p.client("student")
    assert s.get(f"/attempt/{tid}/fix/{qid}", follow=False).status_code == 200
    token = s.csrf(f"/attempt/{tid}/fix/{qid}"); real = DB.now; fired = []
    def now_with_a_second_request(*a, **k):
        if not fired and sys._getframe(1).f_code.co_name == "fix_it":
            fired.append(1); c = sqlite3.connect(p.db_path, timeout=10)
            c.execute("INSERT INTO corrections(attempt_id, question_id, student_id, state, lost, created_at) VALUES (?,?,?,?,?,?)", (tid, qid, p.ids["student"], "revealed", 1, real()))
            c.commit(); c.close()
        return real(*a, **k)
    monkeypatch.setattr(DB, "now", now_with_a_second_request)
    r = s.post(f"/attempt/{tid}/fix/{qid}", {"csrf": token, "act": "reveal"}, follow=False)
    assert fired, "the second request wasn't made to arrive in between"
    assert r.status_code in (302, 303), f"{r.status_code}: the second request got an error page instead of 'already shown'"
    assert p.one("SELECT COUNT(*) FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, qid))[0] == 1
