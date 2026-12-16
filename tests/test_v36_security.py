"""Version 36 penetration tests: what a malicious visitor, student, parent or admin could try against the new pages."""
import re, time
import pytest
import tests.run_all as R
from tests.conftest import csrf_of, text
from tests.test_v36_requirements import mail, wait, post, uid, set_generic, settings, create, activation_link, seed_weekly, passphrases  # noqa: F401  (fixtures and helpers)
from studyportal import v36

NEW_POSTS = ["/admin/offsite/onedrive/dismiss-error", "/admin/offsite/box/remove", "/admin/errors/resolve-all", "/admin/users/mfa-home", "/forgot", "/activate"]


def test_every_new_form_needs_the_csrf_token(portal, clients):
    a = clients["admin"]; pid = portal.ids["parent"]
    urls = NEW_POSTS + [f"/admin/users/{pid}/mfa-home", f"/admin/users/{pid}/activation", "/admin/errors/E20261201-000000-abcdef/resolve", "/activate/" + "x" * 30, "/reset/" + "x" * 30]
    for u in urls: assert a.post(u, {"confirm": "1", "policy": "ask", "mfa_home": "ask", "who": "parent"}, follow=False).status_code == 400, u
    assert settings(portal).get("sec_2fa_home") == "skip"


def test_admin_only_endpoints_refuse_everyone_else(portal, clients):
    a = clients["admin"]; set_generic(a); passphrases(portal, "box")
    post(a, "/admin/offsite/box", {"client_id": "c", "client_secret": "Box-Secret-1", "enterprise_id": "1", "folder_id": "2"}, page="/admin/offsite")
    pid = portal.ids["parent"]
    for role in ("anon", "student", "parent", "viewer", "auditor"):
        c = clients[role]
        for u, data in ((f"/admin/users/{pid}/mfa-home", {"mfa_home": "skip"}), ("/admin/users/mfa-home", {"policy": "ask", "everyone": "1"}),
                        ("/admin/offsite/box/remove", {"confirm": "1"}), ("/admin/offsite/box/dismiss-error", {}), ("/admin/errors/resolve-all", {"confirm": "1", "expected": "0"}),
                        (f"/admin/users/{pid}/activation", {})):
            r = c.post(u, dict(data, csrf=csrf_of(c, "/account") if role != "anon" else csrf_of(c, "/login")), follow=False)
            assert r.status_code in (302, 403), (role, u, r.status_code)
            if role == "anon": assert "/login" in r.headers.get("Location", "")
    s = settings(portal)
    assert v36.is_provider_ready(s, "box") and s.get("sec_2fa_home") == "skip"


def test_tokens_resist_guessing_reuse_and_cross_purpose_use(portal, clients, mail):
    a = clients["admin"]; set_generic(a); create(a, "target", "target@example.com")
    tok, code = activation_link(mail, "target@example.com")
    assert "isn't valid" in text(portal.client().get(f"/reset/{tok}"))                      # an activation link isn't a reset link
    for bad in ("../../etc/passwd", "' OR 1=1 --", "<script>", "a" * 500):
        r = portal.client().get("/activate/" + bad.replace("/", "%2F"))
        assert r.status_code in (400, 404) and "<script>" not in r.get_data(as_text=True)
    c = portal.client()
    for i in range(5): post(c, f"/activate/{tok}", {"act": "code", "code": f"{(int(code) + 1 + i) % 1000000:06d}"}, page=f"/activate/{tok}")
    assert "Too many wrong codes" in text(post(c, f"/activate/{tok}", {"act": "code", "code": code}, page="/login", follow=True))   # the right code is useless now
    assert portal.one("SELECT pending_activation FROM users WHERE username = 'target'")[0] == 1
    assert "Hello" not in text(portal.client().login("target", "Given-Pass-Word-1"))       # still can't sign in
    row = portal.one("SELECT * FROM one_time_tokens WHERE user_id = ? ORDER BY id DESC", (uid(portal, "target"),))
    assert len(row["token_hash"]) == 64 and len(row["code_hash"]) == 64 and code not in row["code_hash"]


def test_password_setup_step_cant_be_used_for_another_account(portal, clients, mail):
    a = clients["admin"]; set_generic(a); create(a, "victimx", "victimx@example.com"); create(a, "attackr", "attackr@example.com")
    t_att, c_att = activation_link(mail, "attackr@example.com"); t_vic, _ = activation_link(mail, "victimx@example.com")
    c = portal.client(); h = text(post(c, f"/activate/{t_att}", {"act": "code", "code": c_att}, page=f"/activate/{t_att}", follow=True))
    tok = re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
    h = text(c.post(f"/activate/{t_vic}", {"csrf": tok, "act": "password", "new": "Hijack-Attempt-77", "confirm": "Hijack-Attempt-77"}))
    assert "expired" in h                                                                     # the set-up step is bound to its own link
    assert "Hello" not in text(portal.client().login("victimx", "Hijack-Attempt-77")) and "Overview" not in text(portal.client().login("victimx", "Hijack-Attempt-77"))


def test_reset_links_cant_be_poisoned_by_a_forged_host_header(portal, clients, mail):
    set_generic(clients["admin"])
    c = portal.client()
    r = c.post("/forgot", {"csrf": csrf_of(c, "/forgot"), "who": "parent"}, headers={"Host": "evil.example.net"}, follow=False)
    assert r.status_code == 400                                                               # unknown host names are refused before the page runs
    time.sleep(0.3); assert not mail.to("dad@example.com")
    R_ = portal.con; R_.execute("UPDATE settings SET value = 'https://study.home.arpa' WHERE key = 'portal_url'"); R_.commit()
    post(portal.client(), "/forgot", {"who": "parent"}, page="/forgot")
    assert wait(lambda: mail.to("dad@example.com")) and "https://study.home.arpa/reset/" in mail.to("dad@example.com")[-1][4]


def test_forgot_password_is_rate_limited_and_never_mails_pending_or_blocked(portal, clients, mail):
    a = clients["admin"]; set_generic(a)
    for _ in range(6): post(portal.client(), "/forgot", {"who": "parent"}, page="/forgot")
    time.sleep(0.6); assert 1 <= len(mail.to("dad@example.com")) <= 3
    create(a, "pend", "pend@example.com"); n = len(mail.to("pend@example.com"))
    post(portal.client(), "/forgot", {"who": "pend"}, page="/forgot"); time.sleep(0.4)
    assert not any("/reset/" in m[4] for m in mail.to("pend@example.com")[n:])
    portal.con.execute("UPDATE users SET blocked = 1 WHERE username = 'student'"); portal.con.commit()
    post(portal.client(), "/forgot", {"who": "student"}, page="/forgot"); time.sleep(0.4)
    em = portal.one("SELECT email FROM users WHERE username = 'student'")[0]; assert not any("/reset/" in m[4] for m in mail.to(em))


def test_reset_signs_out_every_other_session(portal, clients, mail):
    set_generic(clients["admin"]); p = clients["parent"]; assert p.get("/parent").status_code == 200
    post(portal.client(), "/forgot", {"who": "parent"}, page="/forgot"); assert wait(lambda: any("/reset/" in m[4] for m in mail.to("dad@example.com")))
    body = [m for m in mail.to("dad@example.com") if "/reset/" in m[4]][-1][4]
    tok = re.search(r"/reset/([A-Za-z0-9_-]+)", body).group(1); code = re.search(r"Type this code: (\d{6})", body).group(1)
    post(portal.client(), f"/reset/{tok}", {"code": code, "new": "Brand-New-Family-9", "confirm": "Brand-New-Family-9"}, page=f"/reset/{tok}")
    assert p.get("/parent", follow=False).status_code == 302 and "Overview" in text(portal.client().login("parent", "Brand-New-Family-9"))   # old session gone, new password works


def test_stored_and_reflected_input_is_escaped_and_headers_cant_be_injected(portal, clients, mail):
    a = clients["admin"]; s = clients["student"]
    post(s, "/settings/email", {"act": "save", "username": "kid@example.com", "password": "Kid-Secret-1234", "host": "smtp.example.com", "port": "587", "security": "starttls",
                                "from_name": '<script>alert("x")</script>Kid'}, page="/settings/email")
    h = s.get("/settings/email").get_data(as_text=True); assert "<script>alert" not in h
    set_generic(a, smtp_from_name="Desk\r\nBcc: victim@example.com")
    assert "\r" not in settings(portal)["smtp_from_name"] and "\n" not in settings(portal)["smtp_from_name"]
    post(portal.client(), "/forgot", {"who": "parent"}, page="/forgot"); assert wait(lambda: mail.to("dad@example.com"))
    assert not mail.to("victim@example.com")
    for url in ("/parent/audit", "/admin/errors"):
        assert "<img src=x onerror" not in a.get(url, query_string={"q": "<img src=x onerror=alert(1)>"}).get_data(as_text=True)


def test_unknown_account_numbers_look_like_forbidden_ones(portal, clients):
    # 38.0 (D38-4, V38-K7): the personal mailbox page is "not found" whatever the number; the child notifications page answers an
    # unknown account number exactly as it answers someone else's child, so numbers can't be probed
    a = clients["admin"]; a2 = 999999
    r1, r2 = a.get(f"/settings/email?user={a2}", follow=False), a.get(f"/settings/email?user={uid(portal, 'auditor')}", follow=False)
    assert r1.status_code == r2.status_code == 404
    p = clients["parent"]
    r1, r2 = p.get(f"/account/notifications/child/{a2}", follow=False), p.get(f"/account/notifications/child/{portal.ids['student2']}", follow=False)
    assert r1.status_code == r2.status_code == 403 and text(r1) == text(r2)


def test_new_pages_send_security_headers(portal, clients):
    for c, url in ((portal.client(), "/forgot"), (portal.client(), "/activate"), (clients["admin"], "/admin/errors"), (clients["admin"], "/parent/audit"), (clients["student"], "/settings/email")):
        r = c.get(url)
        assert r.headers.get("X-Frame-Options") == "DENY" and "default-src 'self'" in r.headers.get("Content-Security-Policy", "") and "no-store" in r.headers.get("Cache-Control", "")


def test_secrets_never_rendered_in_any_admin_page(portal, clients):
    a = clients["admin"]; set_generic(a)
    post(a, "/admin/offsite/box", {"client_id": "c", "client_secret": "Box-Client-Secret-XYZ", "enterprise_id": "1", "folder_id": "2"}, page="/admin/offsite")
    post(clients["parent"], "/settings/email", {"act": "save", "username": "p@example.com", "password": "Parent-App-Pass-ABC", "host": "smtp.example.com", "port": "587", "security": "starttls"}, page="/settings/email")
    for rule in portal.app.url_map.iter_rules():
        if "GET" not in rule.methods or rule.arguments or rule.endpoint in ("static", "logout"): continue
        for role in ("admin", "god", "parent"):
            b = clients[role].get(rule.rule, follow=False).get_data()
            for secret in (b"Generic-App-Secret-1", b"Box-Client-Secret-XYZ", b"Parent-App-Pass-ABC"): assert secret not in b, (role, rule.rule)


def test_password_set_through_old_shared_settings_form_signs_the_child_out(portal, clients):
    """The old 'student' part of Shared settings has no form any more, but a crafted request still reached it and left the child's sessions open."""
    portal.con.execute("UPDATE users SET admin_rights = 1 WHERE username = 'parent'"); portal.con.commit()
    s = clients["student"]; assert s.get("/student", follow=False).status_code == 200
    r = post(clients["parent"], "/parent/settings", {"part": "student", "name": "", "new_password": "Crafted-Child-Pass-1"}, page="/parent/settings")
    assert r.status_code == 302
    assert s.get("/student", follow=False).status_code == 302                                 # the child's old session ended
    row = portal.one("SELECT must_change_pw FROM users WHERE id = ?", (portal.ids["student"],)); assert row[0] == 1
