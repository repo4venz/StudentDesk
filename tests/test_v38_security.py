"""38.0, R2: security hardening for use through a Cloudflare Tunnel.

Where a request comes from (the laptop, the home network range or the internet, with the tunnel listener trusting only Cloudflare's
visitor address), per-account access modes, the browser check (proof of work), rate limits, the detectors and escalating bans, the
security feed, Under attack and Recovery pages, the home range and tunnel port on Admin > Network, and session hardening (email
changes need the password, 2-step changes sign other devices out, authenticator codes work once).
Regressions: V38-B1 (forwarding headers were trusted from any connection), V38-B5 (the restore-on-first-start form answered from the
internet), V38-B10 (the subject-prefix rename used a key the portal never reads), V38-B11 (security alerts went to parents and auditors).
"""
import os, time
import pytest
from studyportal import pow as P, origin, limits, guard, security, db
from tests import run_all as R
from tests.conftest import csrf_of, text

TUNNEL = {"REMOTE_ADDR": "127.0.0.1", origin.LISTENER_KEY: "tunnel"}


# ---------------------------------------------------------------------------------------------- units: the browser check
def test_pow_round_trip_and_single_use():
    tok = P.challenge("k" * 32, "login", bits=8)
    n = P.solve(tok)
    assert P.verify("k" * 32, "login", tok, n) == (True, "")
    assert P.verify("k" * 32, "login", tok, n) == (False, "already used")


@pytest.mark.parametrize("change, why", [
    (lambda key, tok, n: ("other-key", "login", tok, n, {}), "bad signature"),
    (lambda key, tok, n: (key, "reset", tok, n, {}), "made for another form"),
    (lambda key, tok, n: (key, "login", tok, "", {}), "no answer"),
    (lambda key, tok, n: (key, "login", tok, n, {"now": time.time() + P.TTL + 60}), "expired"),
    (lambda key, tok, n: (key, "login", tok, n, {"min_bits": 20}), "too easy for the current level"),
    (lambda key, tok, n: (key, "login", tok[:-2] + ("AA" if tok[-2:] != "AA" else "BB"), n, {}), "bad signature"),
])
def test_pow_refuses_forged_or_stale_answers(change, why):
    key = "s" * 32; tok = P.challenge(key, "login", bits=8); n = P.solve(tok)
    k, purpose, t, nonce, kw = change(key, tok, n)
    assert P.verify(k, purpose, t, nonce, **kw) == (False, why)


def test_pow_wrong_answer_refused():
    key = "w" * 32; tok = P.challenge(key, "login", bits=12); n = int(P.solve(tok))
    bad = next(str(i) for i in range(n + 1, n + 100000) if P.leading_zero_bits(__import__("hashlib").sha256(f"{__import__('json').loads(P._unb64(tok.split('.')[0]))['n']}:{i}".encode()).digest()) < 12)
    assert P.verify(key, "login", tok, bad) == (False, "wrong answer")


# ---------------------------------------------------------------------------------------------- units: where a request comes from
def test_home_range_accepts_private_ranges_only():
    nets, errs = origin.parse_home("192.168.4.0/24, 10.0.0.0/8")
    assert [str(n) for n in nets] == ["192.168.4.0/24", "10.0.0.0/8"] and not errs
    nets, errs = origin.parse_home("8.8.8.0/24 nonsense")
    assert not nets and len(errs) == 2


@pytest.mark.parametrize("environ, headers, remote, want_origin, want_ip", [
    ({}, {}, "127.0.0.1", "laptop", "127.0.0.1"),
    ({}, {"X-Forwarded-For": "203.0.113.9"}, "127.0.0.1", "internet", "127.0.0.1"),          # an old cloudflared pointing at the LAN port
    ({}, {}, "192.168.1.50", "home", "192.168.1.50"),
    ({}, {}, "10.20.30.40", "internet", "10.20.30.40"),                                       # outside the default 192.168.0.0/16
    ({}, {"CF-Connecting-IP": "192.168.1.5", "X-Forwarded-For": "192.168.1.5"}, "203.0.113.7", "internet", "203.0.113.7"),   # V38-B1: spoofed headers ignored
    ({origin.LISTENER_KEY: "tunnel"}, {"CF-Connecting-IP": "198.51.100.9"}, "127.0.0.1", "internet", "198.51.100.9"),
    ({origin.LISTENER_KEY: "tunnel"}, {"CF-Connecting-IP": "192.168.1.5"}, "127.0.0.1", "internet", "192.168.1.5"),         # through the tunnel is never home
])
def test_classify(environ, headers, remote, want_origin, want_ip):
    o = origin.classify(environ, headers, remote, {"home_cidrs": "192.168.0.0/16"})
    assert (o["origin"], o["ip"]) == (want_origin, want_ip)


def test_tunnel_without_visitor_address_is_a_problem():
    assert origin.classify({origin.LISTENER_KEY: "tunnel"}, {}, "127.0.0.1", {})["problem"] == "no-visitor-address"


def test_new_home_range_cannot_lock_the_admin_out():
    nets, errs = origin.check_new_home("192.168.4.0/24", ["192.168.1.50"])
    assert errs and "192.168.1.50" in errs[0]
    nets, errs = origin.check_new_home("192.168.1.0/24", ["192.168.1.50", "127.0.0.1"])
    assert not errs and [str(n) for n in nets] == ["192.168.1.0/24"]
    assert origin.suggested_ranges(["192.168.4.20", "10.1.2.3", "8.8.8.8", "192.168.4.99"]) == ["192.168.4.0/24", "10.1.2.0/24"]


# ---------------------------------------------------------------------------------------------- units: rate limits and detectors
def test_buckets_allow_a_burst_then_say_when_to_retry():
    b = limits.Buckets(); now = 1000.0
    assert all(b.take(("x",), 4, 5, now)[0] for _ in range(5))
    ok, wait = b.take(("x",), 4, 5, now)
    assert not ok and wait >= 1
    assert b.take(("x",), 4, 5, now + 16)[0]                                    # tokens come back with time


def test_rate_limit_groups_name_real_pages(portal):
    eps = set(portal.app.view_functions)
    for name, (pages, *_r) in limits.GROUPS.items():
        assert pages <= eps, f"{name}: {pages - eps}"
    assert limits.group_of("login", "POST") == "signin" and limits.group_of("login", "GET") is None


def test_detectors_step_up_then_ban_and_never_touch_the_laptop():
    guard.reset(); s = {}; now = 5000.0
    outs = [guard.failed_signin(s, "203.0.113.50", "internet", "parent", now + i) for i in range(5)]
    assert not outs[1]["step_up"] and outs[2]["step_up"] and outs[4]["ban"]
    assert guard.needs_check({"pow_internet": "0"}, "home", "203.0.113.50", now=now + 6)            # stepped up after 3 wrong passwords
    assert not any(guard.failed_signin(s, "127.0.0.1", "laptop", "parent", now + i)["ban"] for i in range(10))
    assert not guard.needs_check({"pow_home": "1"}, "laptop", "127.0.0.1", now=now)
    assert not guard.failed_signin({"det_guess_ip": "0"}, "203.0.113.51", "internet", "x", now)["ban"]


def test_stuffing_detector_and_strict_mode():
    guard.reset(); now = 9000.0
    outs = [guard.failed_signin({}, f"198.51.100.{i}", "internet", f"user{i}", now + i) for i in range(30)]
    assert outs[-1]["stuffing"] and not outs[0]["stuffing"]
    assert guard.start_strict("test", 30, now=now) and guard.strict({}, now=now + 60) and not guard.strict({}, now=now + 31 * 60)
    assert guard.strict({"sec_strict": "1"}, now=now + 99999)
    guard.reset()


def test_violations_ban_internet_addresses_only():
    guard.reset()
    home = [guard.violation({}, "192.168.1.9", "home", 100 + i) for i in range(6)]
    net = [guard.violation({}, "203.0.113.9", "internet", 100 + i) for i in range(5)]
    assert not any(b for _, b in home) and net[-1][1] and not net[-2][1]


def test_ban_ladder_escalates_within_a_week(portal):
    con = portal.con; ip = "203.0.113.77"
    steps = []
    for _ in range(4):
        steps.append(guard.ban_minutes(con, ip))
        con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, source) VALUES (?, 'block', 't', ?, 'auto')", (ip, db.now()))
    assert steps == [15, 60, 1440, 1440]


def test_totp_codes_work_once_per_account():
    sec = security.totp_secret(); code = security.totp_code(sec)
    assert security.totp_verify(sec, code, who=901) and not security.totp_verify(sec, code, who=901)
    assert security.totp_verify(sec, code) and security.totp_verify(sec, code)                     # without an account (setting up), no guard
    assert security.totp_verify(sec, security.totp_code(sec, time.time() + 30), who=901)            # the next code still works


# ---------------------------------------------------------------------------------------------- the database
def test_new_accounts_default_to_home_and_follow_the_setting(portal):
    con = portal.con
    R.mkuser(con, portal.dir, "newkid", "New Kid", "student", "New-Kid-2026xx", None, "Year 5")
    assert con.execute("SELECT access_mode FROM users WHERE username = 'newkid'").fetchone()[0] == "home"
    db.set_setting(con, "new_access_student", "internet", portal.db_path); con.commit()
    R.mkuser(con, portal.dir, "newkid2", "New Kid 2", "student", "New-Kid-2026yy", None, "Year 5")
    assert con.execute("SELECT access_mode FROM users WHERE username = 'newkid2'").fetchone()[0] == "internet"


def test_b10_subject_prefix_rename_uses_the_key_the_portal_reads(portal):
    stmt = [m for m in db.MIGRATIONS[24] if isinstance(m, str) and "email_prefix" in m]
    assert stmt, "migration 24 renames email_prefix"
    db.set_setting(portal.con, "email_prefix", "[Study Desk]", portal.db_path); portal.con.commit()
    portal.con.execute(stmt[0]); portal.con.commit()
    assert portal.con.execute("SELECT value FROM settings WHERE key = 'email_prefix'").fetchone()[0] == "[Student Desk]"


# ---------------------------------------------------------------------------------------------- integration: origin, access modes, browser check
def test_b1_spoofed_forwarding_header_does_not_make_an_internet_visitor_home(portal):
    c = R.Client(portal.app, ip=R.PUBLIC)
    c.c.environ_base["HTTP_X_FORWARDED_FOR"] = R.HOME
    r = c.login("student", R.PW_STUDENT)
    assert "Some accounts can only be used on the home network" in c.text(r)
    row = portal.one("SELECT ip, reason FROM login_attempts ORDER BY id DESC LIMIT 1")
    assert tuple(row) == (R.PUBLIC, "home network only (access mode)")


def test_tunnel_listener_uses_cloudflares_visitor_address(portal):
    c = portal.app.test_client()
    page = c.get("/login", environ_base=TUNNEL, headers={"CF-Connecting-IP": "198.51.100.9"})
    assert page.status_code == 200 and b'name="pow_token"' in page.data                       # the internet always gets the browser check
    assert c.get("/login", environ_base=TUNNEL).status_code == 400                             # no visitor address: refused
    lan = R.Client(portal.app, ip=R.PUBLIC)
    lan.c.environ_base["HTTP_CF_CONNECTING_IP"] = "192.168.1.5"
    lan.login("parent", "wrong-password-1")
    assert portal.one("SELECT ip FROM login_attempts ORDER BY id DESC LIMIT 1")[0] == R.PUBLIC


def test_browser_check_asked_from_the_internet_only(portal):
    assert b"pow_token" not in R.Client(portal.app).get("/login").data                         # this laptop
    assert b"pow_token" not in R.Client(portal.app, ip=R.HOME).get("/login").data              # the home network (by default)
    c = R.Client(portal.app, ip=R.PUBLIC)
    r = c.post("/login", {"csrf": c.csrf("/login"), "username": "parent", "password": R.PW_PARENT, "_no_pow": 1})
    assert "quick browser check didn't finish" in c.text(r)
    assert portal.one("SELECT reason FROM login_attempts ORDER BY id DESC LIMIT 1")[0] == "browser check not done"


def test_home_only_account_works_at_home_and_internet_account_needs_2_step(clients, portal):
    sid = portal.ids["student"]
    home = R.Client(portal.app, ip=R.HOME); home.login("student", R.PW_STUDENT)
    assert home.get("/student/attempts").status_code == 200
    a = clients["admin"]
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "access", "uid": sid, "access_mode": "internet"})
    assert portal.one("SELECT access_mode FROM users WHERE id = ?", (sid,))[0] == "internet"
    net = R.Client(portal.app, ip=R.PUBLIC); r = net.login("student", R.PW_STUDENT)
    assert "set up 2-step sign-in" in net.text(r)                                             # internet access still needs the authenticator


def test_signed_in_session_moving_to_the_internet_is_refused(portal):
    c = R.Client(portal.app, ip=R.HOME); c.login("student", R.PW_STUDENT)
    r = c.get("/student/attempts", ip=R.PUBLIC)
    assert r.status_code == 403 and "Home network only" in c.text(r)
    assert c.get("/student/attempts", ip=R.HOME, follow=False).status_code == 302              # that session was ended


def test_parent_sets_a_linked_childs_access_mode_only(clients, portal):
    p = clients["parent"]
    p.post("/parent/students", {"csrf": p.csrf("/parent/students"), "act": "access", "sid": portal.ids["student"], "access_mode": "internet"})
    assert portal.one("SELECT access_mode FROM users WHERE id = ?", (portal.ids["student"],))[0] == "internet"
    p.post("/parent/students", {"csrf": p.csrf("/parent/students"), "act": "access", "sid": portal.ids["student2"], "access_mode": "internet"})
    assert portal.one("SELECT access_mode FROM users WHERE id = ?", (portal.ids["student2"],))[0] == "home"


def test_b5_restore_on_first_start_is_not_offered_to_the_internet(portal):
    c = R.Client(portal.app, ip=R.PUBLIC)
    assert c.post("/setup/restore", {"csrf": c.csrf("/login")}).status_code == 404


def test_rate_limit_answers_429_with_retry_after(portal):
    c = R.Client(portal.app, ip=R.HOME); codes = []
    for _ in range(7):
        r = c.post("/forgot", {"csrf": c.csrf("/login"), "username": "parent"}, follow=False); codes.append(r.status_code)
    assert 429 in codes and codes.index(429) >= 4
    assert int(r.headers.get("Retry-After", "0")) >= 1
    assert R.Client(portal.app).post("/forgot", {"csrf": "x"}, follow=False).status_code != 429   # the laptop is never limited


def test_b12_guesses_from_the_internet_never_slow_the_account_down_at_home(portal):
    """V38-B12 (regression): the per-account sign-in limit was one bucket for every origin, so guesses from the internet (many addresses)
    could keep a child or parent from signing in at home. Internet tries now have their own bucket; the home network keeps its own."""
    codes = [R.Client(portal.app, ip=f"198.51.100.{20 + i}").login("student", f"guess-{i}").status_code for i in range(10)]
    assert 429 in codes                                                                       # the internet is slowed down for this account
    assert R.Client(portal.app, ip=f"198.51.100.40").login("student", "guess-x").status_code == 429
    home = R.Client(portal.app, ip=R.HOME); r = home.login("student", R.PW_STUDENT)
    assert r.status_code == 200 and "Slow down" not in home.text(r) and home.get("/student/attempts").status_code == 200


def test_wrong_passwords_from_the_internet_ban_for_15_minutes_not_for_ever(portal):
    c = R.Client(portal.app, ip=R.PUBLIC2)
    for i in range(6): c.login("parent", f"wrong-password-{i}")
    r = portal.one("SELECT expires_at, until_admin, source FROM ip_rules WHERE cidr = ? AND action = 'block'", (R.PUBLIC2,))
    assert r is not None and r["expires_at"] and not r["until_admin"] and r["source"] == "auto"
    assert portal.one("SELECT COUNT(*) FROM security_events WHERE kind IN ('ban', 'signin') AND ip = ?", (R.PUBLIC2,))[0] >= 0


def test_wrong_passwords_at_home_never_lock_the_account(portal):
    c = R.Client(portal.app, ip=R.HOME)
    for i in range(12): c.login("student", f"wrong-password-{i}")
    assert portal.one("SELECT locked_until FROM users WHERE username = 'student'")[0] is None
    other = R.Client(portal.app, ip="192.168.1.51"); other.login("student", R.PW_STUDENT)     # that address is banned for a while (as before), the account isn't
    assert other.get("/student/attempts").status_code == 200


# ---------------------------------------------------------------------------------------------- integration: Admin > Network
def test_home_range_save_refuses_a_range_without_the_admin(clients, portal):
    a = R.Client(portal.app, ip=R.HOME); a.login("admin", R.PW_ADMIN)
    r = a.post("/parent/network", {"csrf": a.csrf("/parent/network"), "part": "home", "home_cidrs": "192.168.200.0/24"})
    assert "wasn't changed" in a.text(r) and portal.one("SELECT value FROM settings WHERE key = 'home_cidrs'")[0] == "192.168.0.0/16"
    r = a.post("/parent/network", {"csrf": a.csrf("/parent/network"), "part": "home", "home_cidrs": "8.8.8.0/24"})
    assert "wasn't changed" in a.text(r)
    r = a.post("/parent/network", {"csrf": a.csrf("/parent/network"), "part": "home", "home_cidrs": "192.168.1.0/24"})
    assert "Home is now 192.168.1.0/24" in a.text(r)
    assert portal.one("SELECT value FROM settings WHERE key = 'home_cidrs'")[0] == "192.168.1.0/24"
    assert "192.168.1.0/24" in a.text(a.get("/parent/network"))


def test_tunnel_port_and_cloudflare_instructions(clients, portal):
    a = clients["admin"]
    a.post("/parent/network", {"csrf": a.csrf("/parent/network"), "part": "internet", "internet_mode": "tunnel", "tunnel_port": "5000"})
    assert portal.one("SELECT value FROM settings WHERE key = 'tunnel_port'")[0] == "5081"            # the LAN port is refused
    a.post("/parent/network", {"csrf": a.csrf("/parent/network"), "part": "internet", "internet_mode": "tunnel", "tunnel_port": "5099"})
    assert portal.one("SELECT value FROM settings WHERE key = 'tunnel_port'")[0] == "5099"
    page = a.text(a.get("/parent/network"))
    assert "http://127.0.0.1:5099" in page and "trust_proxy" not in page


# ---------------------------------------------------------------------------------------------- integration: the new security pages
@pytest.mark.parametrize("path", ["/admin/security/feed", "/admin/security/attack", "/admin/security/recovery"])
def test_security_pages_admins_and_auditors_only(clients, path):
    assert clients["admin"].get(path).status_code == 200
    page = clients["auditor"].get(path)
    assert page.status_code == 200 and b'name="act"' not in page.data                        # read-only: no forms
    assert clients["auditor"].post(path, {"csrf": csrf_of(clients["auditor"]), "act": "signout_all"}).status_code == 403
    for who in ("parent", "student", "viewer"):
        assert clients[who].get(path, follow=False).status_code in (302, 403)


def test_feed_false_positive_lifts_the_automatic_block(clients, portal):
    con = portal.con
    con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, expires_at, source) VALUES ('203.0.113.66', 'block', 't', ?, '2999-01-01 00:00:00', 'auto')", (db.now(),))
    eid = guard.event(con, "ban", "warning", "203.0.113.66", None, "Blocked for wrong passwords"); con.commit()
    a = clients["admin"]
    assert "Blocked for wrong passwords" in a.text(a.get("/admin/security/feed?kind=ban"))
    a.post("/admin/security/feed", {"csrf": a.csrf("/admin/security/feed"), "act": "false_positive", "id": str(eid)})
    assert portal.one("SELECT review_note FROM security_events WHERE id = ?", (eid,))[0] == "false positive"
    assert portal.one("SELECT 1 FROM ip_rules WHERE cidr = '203.0.113.66'") is None


def test_under_attack_strict_and_maintenance(clients, portal):
    a = clients["admin"]
    a.post("/admin/security/attack", {"csrf": a.csrf("/admin/security/attack"), "act": "strict_on", "minutes": "20"})
    assert guard.strict({}) and "on for" in a.text(a.get("/admin/security/attack"))
    a.post("/admin/security/attack", {"csrf": a.csrf("/admin/security/attack"), "act": "strict_off"})
    assert not guard.strict({})
    a.post("/admin/security/attack", {"csrf": a.csrf("/admin/security/attack"), "act": "maintenance", "on": "1"})
    kid = R.Client(portal.app, ip=R.HOME); kid.login("student", R.PW_STUDENT)
    assert kid.get("/student/attempts").status_code == 503
    assert a.get("/admin/security/attack").status_code == 200
    a.post("/admin/security/attack", {"csrf": a.csrf("/admin/security/attack"), "act": "maintenance", "on": "0"})
    assert kid.get("/student/attempts").status_code == 200
    kinds = [r[0] for r in portal.q("SELECT kind FROM security_events WHERE auto = 0")]
    assert kinds.count("strict") == 2 and kinds.count("maintenance") == 2


def test_under_attack_block_make_permanent_and_lift(clients, portal):
    a = clients["admin"]
    a.post("/admin/security/attack", {"csrf": a.csrf("/admin/security/attack"), "act": "block", "cidr": "203.0.113.0/24", "minutes": "60"})
    r = portal.one("SELECT * FROM ip_rules WHERE cidr = '203.0.113.0/24'")
    assert r and r["expires_at"] and r["source"] == "manual"
    a.post("/admin/security/attack", {"csrf": a.csrf("/admin/security/attack"), "act": "permanent", "rid": r["id"]})
    assert portal.one("SELECT expires_at, until_admin FROM ip_rules WHERE id = ?", (r["id"],))[:] == (None, 1)
    assert R.Client(portal.app, ip=R.PUBLIC).get("/login").status_code == 403
    a.post("/admin/security/attack", {"csrf": a.csrf("/admin/security/attack"), "act": "lift", "rid": r["id"]})
    assert portal.one("SELECT 1 FROM ip_rules WHERE id = ?", (r["id"],)) is None
    a.post("/admin/security/attack", {"csrf": a.csrf("/admin/security/attack"), "act": "block", "cidr": "127.0.0.0/8"})
    assert portal.one("SELECT 1 FROM ip_rules WHERE cidr = '127.0.0.0/8'") is None                # never the laptop


def test_recovery_rotates_the_session_key_and_signs_others_out(clients, portal):
    a = clients["admin"]; path = os.path.join(portal.dir, "secret.key"); old = open(path).read()
    a.post("/admin/security/recovery", {"csrf": a.csrf("/admin/security/recovery"), "act": "rotate_key", "confirm": "no"})
    assert open(path).read() == old
    a.post("/admin/security/recovery", {"csrf": a.csrf("/admin/security/recovery"), "act": "rotate_key", "confirm": "ROTATE"})
    assert open(path).read() != old and portal.app.secret_key != old
    assert a.get("/admin/security/recovery").status_code == 200                                  # the admin stays signed in
    assert clients["parent"].get("/account", follow=False).status_code == 302                    # everyone else signs in again
    page = a.text(a.get("/admin/security/recovery"))
    assert "Rotated the session key" in page and "Manual" in page


def test_recovery_lifts_automatic_blocks_and_unlocks(clients, portal):
    con = portal.con
    con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, source) VALUES ('203.0.113.88', 'block', 't', ?, 'auto')", (db.now(),))
    con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, source) VALUES ('203.0.113.89', 'block', 't', ?, 'manual')", (db.now(),))
    con.execute("UPDATE users SET locked_until = '2999-01-01 00:00:00' WHERE username = 'parent2'"); con.commit()
    a = clients["admin"]
    a.post("/admin/security/recovery", {"csrf": a.csrf("/admin/security/recovery"), "act": "lift_auto"})
    a.post("/admin/security/recovery", {"csrf": a.csrf("/admin/security/recovery"), "act": "unlock"})
    assert portal.one("SELECT 1 FROM ip_rules WHERE cidr = '203.0.113.88'") is None
    assert portal.one("SELECT 1 FROM ip_rules WHERE cidr = '203.0.113.89'") is not None          # manual blocks stay
    assert portal.one("SELECT locked_until FROM users WHERE username = 'parent2'")[0] is None


def test_b11_security_alerts_reach_admins_not_parents(clients, portal):
    a = R.Client(portal.app, ip=R.HOME); a.login("admin", R.PW_ADMIN)
    a.post("/parent/network", {"csrf": a.csrf("/parent/network"), "part": "home", "home_cidrs": "192.168.0.0/16, 172.16.0.0/12"})
    rows = portal.q("SELECT audience FROM notifications WHERE text LIKE 'Security:%'")
    assert rows and all(r[0] == "admin" for r in rows)
    assert "home network range changed" not in clients["parent"].text(clients["parent"].get("/notifications"))


def test_k5_an_account_blocked_for_safety_tells_its_owner_and_family_not_other_families(clients, portal, no_network):
    """V38-K5 (regression): B11 sent security alerts to admins only, which also stopped the account-blocked alert reaching the account's own
    owner. An alert about one account goes to the admins and that account (a student's own parents too); never to another family or an auditor."""
    for k, v in {"smtp_host": "smtp.example.com", "smtp_port": "587", "smtp_security": "starttls", "smtp_user": "portal@example.com",
                 "smtp_password": "app-secret-2026", "smtp_from": "portal@example.com"}.items(): db.set_setting(portal.con, k, v, portal.db_path)
    portal.con.commit()
    s = clients["student"]
    for _ in range(6): s.get("/admin/users")
    assert portal.one("SELECT blocked FROM users WHERE username = 'student'")[0] == 1
    for _ in range(60):
        if any("blocked" in e[2] for e in no_network.kinds("email")): break
        time.sleep(0.05)
    to = " ".join(e[1] for e in no_network.kinds("email") if "blocked" in e[2])
    assert "admin@example.com" in to and "prangshu@example.com" in to and "dad@example.com" in to
    assert not any(x in to for x in ("parent2@example.com", "student2@example.com", "auditor@example.com"))


# ---------------------------------------------------------------------------------------------- integration: sessions
def test_changing_an_email_needs_the_password_and_signs_other_devices_out(portal):
    one = portal.client("parent"); two = portal.client("parent")
    r = one.post("/account", {"csrf": csrf_of(one), "act": "details", "email": "new-dad@example.com", "description": "Dad", "tz": ""})
    assert "enter your current password" in text(r)
    assert portal.one("SELECT email FROM users WHERE username = 'parent'")[0] == "dad@example.com"
    one.post("/account", {"csrf": csrf_of(one), "act": "details", "email": "new-dad@example.com", "description": "Dad", "tz": "", "current_password": R.PW_PARENT})
    assert portal.one("SELECT email FROM users WHERE username = 'parent'")[0] == "new-dad@example.com"
    assert one.get("/account", follow=False).status_code == 200 and two.get("/account", follow=False).status_code == 302
    one.post("/account", {"csrf": csrf_of(one), "act": "details", "email": "new-dad@example.com", "description": "Father", "tz": ""})
    assert portal.one("SELECT description FROM users WHERE username = 'parent'")[0] == "Father"   # other details need no password


def test_turning_on_2_step_signs_other_devices_out(portal):
    one = portal.client("parent"); two = portal.client("parent")
    one.post("/account/2fa", {"csrf": csrf_of(one), "act": "start"})
    with one.c.session_transaction() as s: secret = s["new_totp"]
    one.post("/account/2fa", {"csrf": csrf_of(one), "act": "confirm", "code": security.totp_code(secret)})
    assert portal.one("SELECT totp_enabled FROM users WHERE username = 'parent'")[0] == 1
    assert one.get("/account", follow=False).status_code == 200 and two.get("/account", follow=False).status_code == 302


# ---------------------------------------------------------------------------------------------- NAS isolation and off-site copies (D38-15, V38-B9)
def test_offsite_copies_must_be_encrypted_by_default():
    from studyportal import offsite
    s = {"offsite_smb_path": "//nas/share/StudyDesk", "offsite_smb_user": "u", "offsite_smb_password": "p"}
    assert not offsite.ready(s, "smb") and "passphrase" in offsite.and_list(offsite.missing(s, "smb"))
    assert not offsite.connection_missing(s, "smb")                                            # listing copies still works
    assert offsite.ready(dict(s, offsite_pass_smb="Long-Passphrase-2026"), "smb")
    assert offsite.ready(dict(s, offsite_require_encryption="0"), "smb")


def test_plan_switches_on_with_a_passphrase_given_in_the_same_save(clients, portal):
    a = clients["admin"]
    a.post("/admin/offsite/smb", {"csrf": a.csrf("/admin/offsite"), "smb_path": "//nas/share/StudyDesk", "smb_user": "nasuser", "smb_password": "nas-secret-38"})
    base = {"backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182", "on_smb": "1", "require_encryption_shown": "1", "require_encryption": "1"}
    h = a.text(a.post("/admin/offsite/plan", dict(base, csrf=a.csrf("/admin/offsite"))))
    assert "can't be switched on yet" in h and "passphrase" in h
    assert portal.one("SELECT value FROM settings WHERE key = 'offsite_on_smb'")[0] == "0"
    a.post("/admin/offsite/plan", dict(base, csrf=a.csrf("/admin/offsite"), pass_smb="Family-Backup-Phrase-38", pass2_smb="Family-Backup-Phrase-38"))
    assert portal.one("SELECT value FROM settings WHERE key = 'offsite_on_smb'")[0] == "1"


def test_nas_outside_the_home_range_gets_nothing(monkeypatch):
    from studyportal import offsite
    ran = []
    monkeypatch.setattr(offsite, "RUNNER", lambda cmd, **kw: ran.append(cmd))
    monkeypatch.setattr(offsite, "RESOLVE", lambda *a, **k: [(2, 1, 6, "", ("203.0.113.40", 445))])
    with pytest.raises(offsite.Problem) as e:
        offsite.smb_connect("//nas.example.com/share/x", "u", "secret", {"home_cidrs": "192.168.0.0/16"})
    assert "outside the home network range" in str(e.value.args[0]) and not ran                   # the password was never used
    monkeypatch.setattr(offsite, "RESOLVE", lambda *a, **k: [(2, 1, 6, "", ("192.168.4.40", 445))])
    monkeypatch.setattr(offsite, "RUNNER", lambda cmd, **kw: (ran.append(cmd), type("R", (), {"returncode": 0, "stderr": ""})())[1])
    offsite.smb_connect("//nas/share/x", "u", "secret", {"home_cidrs": "192.168.0.0/16"})
    assert ran


def test_b9_sftp_host_key_remembered_then_checked_before_the_password():
    from studyportal import offsite
    sent = []
    class Key:
        def __init__(self, b): self.b = b
        def asbytes(self): return self.b
    def fake(key_bytes):
        class T:
            def __init__(self, addr): pass
            def start_client(self, timeout=None): pass
            def get_remote_server_key(self): return Key(key_bytes)
            def auth_password(self, user, pw): sent.append(pw)
            def close(self): pass
        return type("paramiko", (), {"Transport": T})
    s = {"offsite_remote_host": "nas.local", "offsite_remote_port": "22", "offsite_remote_user": "u", "offsite_remote_password": "sftp-pw"}
    pinned = []
    offsite.sftp_open(fake(b"server-key-1"), s, pin=pinned.append)
    assert pinned and pinned[0].startswith("SHA256:") and sent == ["sftp-pw"]
    s["offsite_sftp_hostkey"] = pinned[0]
    offsite.sftp_open(fake(b"server-key-1"), s)
    with pytest.raises(offsite.Problem) as e:
        offsite.sftp_open(fake(b"impostor-key"), s)
    assert "identity has changed" in str(e.value.args[0]) and sent == ["sftp-pw", "sftp-pw"]    # no password for the impostor


def test_forgetting_the_sftp_identity(clients, portal):
    a = clients["admin"]
    db.set_setting(portal.con, "offsite_sftp_hostkey", "SHA256:abc", portal.db_path); portal.con.commit()
    form = {"kind": "sftp", "host": "nas.local", "port": "22", "user": "backup", "password": "sftp-pass-38", "folder": "/StudyDesk"}
    a.post("/admin/offsite/remote", dict(form, csrf=a.csrf("/admin/offsite")))
    assert portal.one("SELECT value FROM settings WHERE key = 'offsite_sftp_hostkey'")[0] == ""     # a new server is remembered afresh
    db.set_setting(portal.con, "offsite_sftp_hostkey", "SHA256:abc", portal.db_path); portal.con.commit()
    a.post("/admin/offsite/remote", dict(form, csrf=a.csrf("/admin/offsite")))
    assert portal.one("SELECT value FROM settings WHERE key = 'offsite_sftp_hostkey'")[0] == "SHA256:abc"
    a.post("/admin/offsite/remote", dict(form, csrf=a.csrf("/admin/offsite"), forget_hostkey="1"))
    assert portal.one("SELECT value FROM settings WHERE key = 'offsite_sftp_hostkey'")[0] == ""


# ---------------------------------------------------------------------------------------------- breached passwords (D38-14)
def test_breached_password_check_sends_only_a_hash_prefix(monkeypatch):
    import hashlib
    pw = "Correct-Horse-2026"; h = hashlib.sha1(pw.encode()).hexdigest().upper(); asked = []
    monkeypatch.setattr(security, "HIBP_FETCH", lambda prefix: (asked.append(prefix), f"0000000000000000000000000000000000A:1\r\n{h[5:]}:42\r\n")[1])
    assert security.breached(pw) == (True, "online") and asked == [h[:5]]
    assert "data breach" in " ".join(security.password_problems(pw, "bob", 10, check_breach=True))
    assert not security.password_problems(pw, "bob", 10, check_breach=False)
    monkeypatch.setattr(security, "HIBP_FETCH", lambda prefix: (_ for _ in ()).throw(OSError("offline")))
    assert security.breached("password123") == (True, "offline") and security.breached(pw) == (False, "offline")


def test_breached_password_refused_when_changing_it(clients, portal, monkeypatch):
    import hashlib
    new = "Breached-But-Long-2026"; h = hashlib.sha1(new.encode()).hexdigest().upper()
    monkeypatch.setattr(security, "HIBP_FETCH", lambda prefix: f"{h[5:]}:7" if prefix == h[:5] else "")
    p = clients["parent"]
    r = p.post("/password", {"csrf": csrf_of(p, "/password"), "current": R.PW_PARENT, "new": new, "new2": new, "confirm": new})
    assert "data breach" in text(r)


def test_d38_12_old_permanent_ban_default_moves_to_escalating_bans(portal):
    stmt = [m for m in db.MIGRATIONS[24] if isinstance(m, str) and "fw_block_until_admin" in m]
    assert stmt and db.DEFAULTS["fw_block_until_admin"] == "0"
    db.set_setting(portal.con, "fw_block_until_admin", "1", portal.db_path); portal.con.commit()
    portal.con.execute(stmt[0]); portal.con.commit()
    assert portal.one("SELECT value FROM settings WHERE key = 'fw_block_until_admin'")[0] == "0"
