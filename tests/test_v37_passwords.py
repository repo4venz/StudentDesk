"""Version 37: setting someone's password from the portal (random or specific), the emailed link and one-time code, and the forced change.
Every test runs on its own temporary portal (conftest.py). Email goes to a fake mail server (the `mail` fixture); nothing leaves the machine."""
import os, re, time
import pytest
import tests.run_all as R
from tests.conftest import text
from tests.test_v36_requirements import mail, post, wait, uid, set_generic          # noqa: F401  (mail is a fixture)
from studyportal import db, passwords, routes_v37

KNOWN_RANDOM = "Random-Known-Value-For-Test-91"


@pytest.fixture
def known_random(monkeypatch):
    """The random password is normally unknowable; fixing it here lets the tests prove it never appears anywhere."""
    monkeypatch.setattr(routes_v37, "random_password", lambda: KNOWN_RANDOM)
    return KNOWN_RANDOM


def email_of(portal, username): return portal.one("SELECT email FROM users WHERE username = ?", (username,))[0]


def set_link(mail, addr):
    """The newest set-password link and code emailed to this address."""
    assert wait(lambda: any("/set-password/" in m[4] for m in mail.to(addr))), [m[3] for m in mail]
    body = [m for m in mail.to(addr) if "/set-password/" in m[4]][-1][4]
    return re.search(r"/set-password/([A-Za-z0-9_-]+)", body).group(1), re.search(r"Type this code: (\d{6})", body).group(1), body


def reset(client, user_id, page="/admin/users", url="/admin/users", key="uid", **form):
    return post(client, url, dict({"act": "reset", key: user_id}, **form), page=page, follow=True)


def everything_written(portal):
    """Every file in the portal's data folder (database, audit log, error log, backups) as text, to search for leaks."""
    out = []
    for root, _, files in os.walk(portal.dir):
        for f in files:
            p = os.path.join(root, f)
            try:
                if os.path.getsize(p) < 20_000_000: out.append(open(p, "rb").read().decode("utf-8", "ignore"))
            except OSError: pass
    return "\n".join(out)


# ============================================================================================== random passwords: never visible, never recoverable
def test_random_password_is_never_visible_logged_emailed_or_kept(portal, clients, mail, known_random):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]
    h = text(reset(a, sid, temp="1"))
    assert "A random password was set for student" in h and "Nobody can see it, including you" in h
    assert known_random not in h and known_random not in text(a.get("/admin/users"))
    tok, code, body = set_link(mail, email_of(portal, "student"))
    assert known_random not in body and "This email never contains a password" in body
    assert all(known_random not in m[4] and known_random not in m[3] for m in mail)
    assert known_random not in everything_written(portal)                                   # database, audit and error logs
    row = portal.one("SELECT * FROM users WHERE id = ?", (sid,))
    assert row["pw_random"] == 1 and row["must_change_pw"] == 1 and passwords.check_password_hash(row["pw_hash"], known_random, portal.dir)
    for who in ("god", "parent"):                                                           # nobody can open a page that shows it
        for page in ("/admin/users", "/parent/students", "/parent/settings", "/parent/audit"):
            r = clients[who].get(page)
            assert known_random not in r.get_data(as_text=True)


def test_random_password_needs_an_email_address_and_changes_nothing_without_one(portal, clients, mail):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]
    portal.con.execute("UPDATE users SET email = '' WHERE id = ?", (sid,)); portal.con.commit()
    before = portal.one("SELECT pw_hash, session_version FROM users WHERE id = ?", (sid,))
    h = text(reset(a, sid, temp="1"))
    assert "No random password was set for student" in h and "no email address" in h and "Nothing was changed" in h
    assert tuple(portal.one("SELECT pw_hash, session_version FROM users WHERE id = ?", (sid,))) == tuple(before)
    h = text(portal.client().login("student", R.PW_STUDENT))                                 # still signs in as before (then asked for an email address)
    assert "add your email address" in h and "don't match" not in h


def test_random_password_refused_when_the_portals_email_isnt_set_up(portal, clients):
    a = clients["admin"]; sid = portal.ids["student"]
    before = portal.one("SELECT pw_hash FROM users WHERE id = ?", (sid,))[0]
    h = text(reset(a, sid, temp="1"))
    assert "No random password was set" in h and "email isn't set up" in h
    assert portal.one("SELECT pw_hash FROM users WHERE id = ?", (sid,))[0] == before


# ============================================================================================== specific passwords: the email has a link and code, never the password
def test_specific_password_email_has_the_link_and_code_but_never_the_password(portal, clients, mail):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]
    h = text(reset(a, sid, password="Given-By-Admin-55", must_change="1"))
    assert "New password set for student" in h and "link and a one-time code" in h and "Given-By-Admin-55" not in h
    tok, code, body = set_link(mail, email_of(portal, "student"))
    assert "Given-By-Admin-55" not in body and "Your password was reset" in [m[3] for m in mail.to(email_of(portal, "student"))][-1]
    assert portal.one("SELECT COUNT(*) FROM one_time_tokens WHERE token_hash = ? OR code_hash = ? OR token_hash LIKE ?", (tok, code, f"%{tok}%"))[0] == 0   # only hashes
    t = portal.one("SELECT * FROM one_time_tokens WHERE purpose = 'password_set' AND user_id = ? ORDER BY id DESC", (sid,))
    assert t["issued_by"] == uid(portal, "admin") and t["consumed_at"] is None and len(t["token_hash"]) == 64
    assert "Given-By-Admin-55" not in everything_written(portal)


def test_specific_password_without_an_email_address_still_works_and_says_so(portal, clients, mail):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]
    portal.con.execute("UPDATE users SET email = '' WHERE id = ?", (sid,)); portal.con.commit()
    h = text(reset(a, sid, password="Given-No-Email-55", must_change="1"))
    assert "New password set for student" in h and "no email address, so no link was sent" in h
    time.sleep(0.3); assert not [m for m in mail if "/set-password/" in m[4]]
    c = portal.client(); h = text(c.login("student", "Given-No-Email-55")); assert "Change password" in h


# ============================================================================================== the link and one-time code: forced change, no current password, single use
def test_link_and_code_force_a_change_without_the_current_password_then_stop_working(portal, clients, mail, known_random):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]
    reset(a, sid, temp="1"); tok, code, _ = set_link(mail, email_of(portal, "student"))
    c = portal.client(); h = text(c.get(f"/set-password/{tok}"))
    assert "Type the 6-digit code" in h and "Current password" not in h
    wrong = "000000" if code != "000000" else "111111"
    assert "isn't right" in text(post(c, f"/set-password/{tok}", {"act": "code", "code": wrong}, page=f"/set-password/{tok}", follow=True))
    h = text(post(c, f"/set-password/{tok}", {"act": "code", "code": code}, page=f"/set-password/{tok}", follow=True))
    assert "Now choose your own password" in h and "Current password" not in h
    assert portal.one("SELECT consumed_at FROM one_time_tokens WHERE purpose = 'password_set' AND user_id = ? ORDER BY id DESC", (sid,))[0] is None   # not used up yet
    h = text(post(c, f"/set-password/{tok}", {"act": "password", "new": "Own-Choice-Pass-7x", "confirm": "Own-Choice-Pass-7x"}, page=f"/set-password/{tok}", follow=True))
    assert "Password changed" in h
    row = portal.one("SELECT * FROM users WHERE id = ?", (sid,))
    assert row["must_change_pw"] == 0 and row["pw_random"] == 0
    assert portal.one("SELECT status FROM one_time_tokens WHERE purpose = 'password_set' AND user_id = ? ORDER BY id DESC", (sid,))[0] == "used"
    assert "Hello" in text(portal.client().login("student", "Own-Choice-Pass-7x"))
    assert "already been used" in text(portal.client().get(f"/set-password/{tok}"))
    c2 = portal.client()                                                                        # the same code again: refused
    assert "already been used" in text(post(c2, f"/set-password/{tok}", {"act": "code", "code": code}, page="/login", follow=True))
    assert "Hello" in text(portal.client().login("student", "Own-Choice-Pass-7x"))           # unchanged
    assert tok not in everything_written(portal)                                               # the link never reaches a log


def test_password_step_is_bound_to_the_browser_and_times_out(portal, clients, mail):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]
    reset(a, sid, password="Given-By-Admin-56", must_change="1"); tok, code, _ = set_link(mail, email_of(portal, "student"))
    other = portal.client()                                                                     # skipping the code step: refused
    h = text(post(other, f"/set-password/{tok}", {"act": "password", "new": "Sneaky-Choice-88x", "confirm": "Sneaky-Choice-88x"}, page=f"/set-password/{tok}", follow=True))
    assert "timed out" in h and "Type the 6-digit code" in h
    c = portal.client(); post(c, f"/set-password/{tok}", {"act": "code", "code": code}, page=f"/set-password/{tok}", follow=True)
    with c.c.session_transaction() as sess: sess["pw_assign"] = dict(sess["pw_assign"], t=time.time() - 3600)
    assert "timed out" in text(post(c, f"/set-password/{tok}", {"act": "password", "new": "Late-Choice-88xx", "confirm": "Late-Choice-88xx"}, page=f"/set-password/{tok}", follow=True))
    assert passwords.check_password_hash(portal.one("SELECT pw_hash FROM users WHERE id = ?", (sid,))[0], "Given-By-Admin-56", portal.dir)
    c = portal.client(); post(c, f"/set-password/{tok}", {"act": "code", "code": code}, page=f"/set-password/{tok}", follow=True)   # the code still works
    h = text(post(c, f"/set-password/{tok}", {"act": "password", "new": "Given-By-Admin-56", "confirm": "Given-By-Admin-56"}, page=f"/set-password/{tok}", follow=True))
    assert "different from the one that was set for you" in h
    assert "Password changed" in text(post(c, f"/set-password/{tok}", {"act": "password", "new": "Fresh-Own-Choice-9", "confirm": "Fresh-Own-Choice-9"}, page=f"/set-password/{tok}", follow=True))


def test_five_wrong_codes_cancel_the_link(portal, clients, mail):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]
    reset(a, sid, password="Given-By-Admin-57", must_change="1"); tok, code, _ = set_link(mail, email_of(portal, "student"))
    c = portal.client()
    for i in range(5): h = text(post(c, f"/set-password/{tok}", {"act": "code", "code": f"{(int(code) + i + 1) % 1000000:06d}"}, page=f"/set-password/{tok}", follow=True))
    assert "Too many wrong codes" in h
    assert "Too many wrong codes" in text(portal.client().get(f"/set-password/{tok}"))           # the page no longer offers the code box
    late = portal.client()                                                                      # and even the right code is refused
    assert "Too many wrong codes" in text(post(late, f"/set-password/{tok}", {"act": "code", "code": code}, page="/login", follow=True))
    assert portal.one("SELECT consumed_at FROM one_time_tokens WHERE purpose = 'password_set' AND user_id = ? ORDER BY id DESC", (sid,))[0] is not None


def test_a_newer_password_cancels_older_links(portal, clients, mail):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]; addr = email_of(portal, "student")
    reset(a, sid, password="First-Given-Pass-1", must_change="1"); tok1, code1, _ = set_link(mail, addr)
    n = len(mail.to(addr)); reset(a, sid, password="Second-Given-Pass-2", must_change="1")
    assert wait(lambda: len(mail.to(addr)) > n); tok2, code2, _ = set_link(mail, addr)
    assert tok1 != tok2 and "newer email" in text(portal.client().get(f"/set-password/{tok1}"))
    c = portal.client(); c.login("student", "Second-Given-Pass-2")                            # choosing their own another way also cancels the link
    post(c, "/password", {"new": "Chosen-Another-Way-3", "confirm": "Chosen-Another-Way-3"}, page="/password")
    assert "newer email" in text(portal.client().get(f"/set-password/{tok2}"))


def test_link_for_a_switched_off_account_is_refused(portal, clients, mail):
    a = clients["admin"]; set_generic(a); sid = portal.ids["student"]
    reset(a, sid, password="Given-By-Admin-58", must_change="1"); tok, code, _ = set_link(mail, email_of(portal, "student"))
    portal.con.execute("UPDATE users SET active = 0 WHERE id = ?", (sid,)); portal.con.commit()
    r = portal.client().get(f"/set-password/{tok}"); assert r.status_code == 403 and "can't be used right now" in text(r)


def test_bad_links_get_a_neutral_answer(portal):
    c = portal.client()
    assert c.get("/set-password/not-a-real-token-at-all-123456").status_code == 400
    assert "isn't valid" in text(c.get("/set-password/not-a-real-token-at-all-123456"))


# ============================================================================================== "Ask them to choose their own at the next sign-in"
def test_ask_to_choose_on_forces_a_change_at_sign_in_without_retyping_and_clears_the_flag(portal, clients):
    a = clients["admin"]; sid = portal.ids["student"]                                           # no portal email: shared another way
    h = text(reset(a, sid, password="Shared-By-Phone-41", must_change="1"))
    assert "share the password with them another secure way" in h and "asked to choose their own" in h
    c = portal.client(); h = text(c.login("student", "Shared-By-Phone-41"))
    assert "Change password" in h and "Current password" not in h
    assert "/password" in c.get("/student", follow=False).headers.get("Location", "")         # can't go on until they do
    assert "Password changed" in text(post(c, "/password", {"new": "Own-After-Sign-In-5", "confirm": "Own-After-Sign-In-5"}, page="/password", follow=True))
    assert portal.one("SELECT must_change_pw FROM users WHERE id = ?", (sid,))[0] == 0
    assert c.get("/student", follow=False).status_code == 200


def test_ask_to_choose_off_allows_a_normal_sign_in(portal, clients):
    a = clients["admin"]; sid = portal.ids["student"]
    text(reset(a, sid, password="Shared-Keep-It-42"))                                           # checkbox not ticked
    assert portal.one("SELECT must_change_pw FROM users WHERE id = ?", (sid,))[0] == 0
    c = portal.client(); h = text(c.login("student", "Shared-Keep-It-42"))
    assert "Hello" in h and "Change password" not in h


@pytest.mark.parametrize("ticked", [True, False])
def test_add_an_account_without_portal_email_respects_the_ask_to_choose_box(portal, clients, ticked):
    """V37-03: before 37.0 the box was ignored and every such account had to change its password."""
    form = {"act": "create", "role": "student", "user_type": "student", "name": "New Kid", "username": "newkid", "password": "Given-At-Home-37",
            "email": "newkid@example.com", "description": "Cousin"}
    if ticked: form["must_change"] = "1"
    h = text(post(clients["admin"], "/admin/users", form, page="/admin/users", follow=True))
    assert ("asked to choose their own" in h) == ticked and ("you didn't ask them to choose their own" in h) == (not ticked)
    assert portal.one("SELECT must_change_pw FROM users WHERE username = 'newkid'")[0] == (1 if ticked else 0)
    h = text(portal.client().login("newkid", "Given-At-Home-37"))
    assert ("Change password" in h and "Current password" not in h) if ticked else ("Change password" not in h)


def test_email_code_sign_in_still_needs_the_current_password(portal, clients):
    a = clients["admin"]; sid = portal.ids["student"]; reset(a, sid, password="Shared-By-Phone-43", must_change="1")
    c = portal.client(); c.login("student", "Shared-By-Phone-43")
    with c.c.session_transaction() as sess: sess.pop("pw_proven", None)                        # as after an email-code sign-in (no password typed)
    assert "Current password" in text(c.get("/password"))
    assert "Type your current password" in text(post(c, "/password", {"new": "Own-After-Code-66", "confirm": "Own-After-Code-66"}, page="/password", follow=True))


def test_voluntary_change_still_needs_the_current_password(portal, clients):
    s = clients["student"]
    assert "Current password" in text(s.get("/password"))
    post(s, "/password", {"new": "No-Current-Given-1", "confirm": "No-Current-Given-1"}, page="/password")
    assert "Hello" in text(portal.client().login("student", R.PW_STUDENT))


# ============================================================================================== least access
def test_parent_sets_only_a_linked_childs_password(portal, clients, mail):
    set_generic(clients["admin"]); p = clients["parent"]; sid = portal.ids["student"]; other = portal.ids["student2"]
    h = text(reset(p, sid, page="/parent/students", url="/parent/students", key="sid", password="Parent-Set-Pass-1", must_change="1"))
    assert "New password set for" in h and "link and a one-time code" in h
    set_link(mail, email_of(portal, "student"))
    before = portal.one("SELECT pw_hash FROM users WHERE id = ?", (other,))[0]
    r = post(p, "/parent/students", {"act": "reset", "sid": other, "temp": "1"}, page="/parent/students"); assert r.status_code == 403
    r = post(clients["viewer"], "/parent/students", {"act": "reset", "sid": sid, "temp": "1"}, page="/account"); assert r.status_code == 403
    r = post(clients["auditor"], "/admin/users", {"act": "reset", "uid": sid, "temp": "1"}, page="/account"); assert r.status_code == 403
    assert portal.one("SELECT COUNT(*) FROM one_time_tokens WHERE purpose = 'password_set' AND user_id = ?", (sid,))[0] == 1          # only the parent's own reset
    r = post(clients["student"], "/admin/users", {"act": "reset", "uid": other, "temp": "1"}, page="/account"); assert r.status_code in (302, 403)
    assert portal.one("SELECT pw_hash FROM users WHERE id = ?", (other,))[0] == before


def test_only_god_mode_sets_an_admins_password(portal, clients, mail):
    a = clients["admin"]; g = clients["god"]; set_generic(a)
    post(g, "/admin/users", {"act": "create", "role": "admin", "user_type": "admin", "name": "Admin Two", "username": "admin2", "password": "Second-Admin-Key-9x",
                             "email": "a2@example.com", "description": "Helper", "_manual": "1"}, page="/admin/users")
    a2 = uid(portal, "admin2"); before = portal.one("SELECT pw_hash FROM users WHERE id = ?", (a2,))[0]
    assert "super admin" in text(reset(a, a2, temp="1")) and portal.one("SELECT pw_hash FROM users WHERE id = ?", (a2,))[0] == before
    h = text(reset(g, a2, temp="1")); assert "A random password was set for admin2" in h
    tok, code, body = set_link(mail, "a2@example.com")
    assert "An administrator set a new password" in body and "God mode" not in body
    assert portal.one("SELECT issued_by FROM one_time_tokens WHERE purpose = 'password_set' AND user_id = ? ORDER BY id DESC", (a2,))[0] == 0


def test_activation_and_reset_links_are_scrubbed_from_the_audit_log(portal, clients, mail):
    a = clients["admin"]; set_generic(a)
    post(portal.client(), "/forgot", {"who": "parent"}, page="/forgot")
    assert wait(lambda: any("/reset/" in m[4] for m in mail.to(email_of(portal, "parent"))))
    tok = re.search(r"/reset/([A-Za-z0-9_-]+)", [m for m in mail.to(email_of(portal, "parent")) if "/reset/" in m[4]][-1][4]).group(1)
    c = portal.client(); c.get(f"/reset/{tok}"); c.c.get("/login", headers={"Referer": f"http://localhost/reset/{tok}"})
    written = everything_written(portal)
    assert tok not in written and "/reset/[link]" in written
    assert routes_v37.scrub_link_path("/activate/abcdefghijklmnopqrstuvwxyz012345/x") == "/activate/[link]/x"


def test_schema_change_is_additive(portal):
    assert db.LATEST >= 23                       # 23 brought these columns; later versions only add (38.0: 24)
    cols = {r[1] for r in portal.con.execute("PRAGMA table_info(users)")}; assert {"pw_random", "must_change_pw", "pw_hash"} <= cols
    assert "issued_by" in {r[1] for r in portal.con.execute("PRAGMA table_info(one_time_tokens)")}
    assert portal.one("PRAGMA user_version")[0] == db.LATEST
