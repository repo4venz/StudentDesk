"""Integration: security across roles: tokens, redirects, sessions, isolation, secrets, and the exam hall."""
import re, json, datetime
import pytest
from studyportal import db
from tests.conftest import csrf_of, text


@pytest.mark.parametrize("make", [
    lambda c: c.post("/login?next=https://evil.example/x", {"csrf": c.csrf("/login"), "username": "parent", "password": "Kettle-Blue-42"}, follow=False),
    lambda c: c.post("/login?next=//evil.example", {"csrf": c.csrf("/login"), "username": "parent", "password": "Kettle-Blue-42"}, follow=False),
])
def test_sign_in_never_redirects_to_another_site(portal, make):
    r = make(portal.client())
    assert r.status_code in (302, 303) and "evil" not in r.headers["Location"]


@pytest.mark.parametrize("url, data", [("/theme", {"scheme": "warm-slate", "back": "//evil.example/x"}), ("/theme", {"scheme": "warm-slate", "back": "https://evil.example"}),
                                       ("/account/display", {"text": "normal", "font": "standard", "theme": "auto", "scheme": "portal", "back": "https://evil.example"}),
                                       ("/parent/practise-weak", {"sid": "0", "topic_id": "0", "back": "//evil.example"})])
def test_back_addresses_stay_on_the_portal(clients, url, data):
    p = clients["parent"]; r = p.post(url, dict(data, csrf=csrf_of(p)), follow=False)
    assert "evil" not in r.headers.get("Location", "")


def test_referrer_from_another_site_is_ignored(portal, clients):
    s = clients["student"]; tid = portal.ids["submitted"]
    aid = portal.one("SELECT assessment_id FROM attempts WHERE id = ?", (tid,))[0]
    r = s.c.post(f"/start/{aid}", data={"csrf": csrf_of(s, "/student")}, headers={"Referer": "https://evil.example/page"}, environ_base=s.env(None))
    assert "evil" not in r.headers.get("Location", "")


@pytest.mark.parametrize("token", ["", "0" * 32, "not-a-token", "' OR 1=1 --"])
def test_tampered_or_missing_tokens_are_refused(clients, token):
    p = clients["parent"]
    r = p.post("/account", {"csrf": token, "act": "details", "email": "x@example.com", "description": "changed", "phone": ""}, follow=False)
    assert r.status_code == 400


@pytest.mark.parametrize("user, pw", [("parent", "wrong"), ("nobody", "Kettle-Blue-42"), ("", ""), ("parent' --", "x"), ("parent", "kettle-blue-42"), ("   ", "   ")])
def test_invalid_sign_in_is_refused(portal, user, pw):
    c = portal.client(); r = c.post("/login", {"csrf": c.csrf("/login"), "username": user, "password": pw})
    assert "Sign in" in text(r) and c.get("/parent", follow=False).status_code in (302, 303)


def test_idle_session_expires(portal, clients):
    p = clients["parent"]
    portal.con.execute("UPDATE sessions SET last_seen = ? WHERE user_id = ?", ((datetime.datetime.now() - datetime.timedelta(hours=5)).isoformat(sep=" ", timespec="seconds"), portal.ids["parent"]))
    portal.con.commit()
    r = p.get("/parent", follow=False)
    assert r.status_code in (302, 303) and "/login" in r.headers["Location"]


def test_usernames_ignore_case_and_spaces_but_passwords_dont(portal):
    c = portal.client(); c.post("/login", {"csrf": c.csrf("/login"), "username": "  PARENT ", "password": "Kettle-Blue-42"})
    assert c.get("/parent", follow=False).status_code == 200


def test_logout_ends_the_session(clients):
    s = clients["student"]; s.get("/logout")
    assert s.get("/student", follow=False).status_code in (302, 303)


def test_regression_another_site_cannot_sign_people_out(clients):
    """Bug 34-03: sign-out is a plain link, so any website could sign a user out by embedding it (cross-site request forgery).
    A request the browser marks as cross-site now gets a confirmation page; signing out from the portal itself works as before."""
    s = clients["student"]
    r = s.c.get("/logout", headers={"Sec-Fetch-Site": "cross-site"}, environ_base=s.env(None))
    assert r.status_code == 200 and "Sign out?" in r.get_data(as_text=True) and s.get("/student", follow=False).status_code == 200
    s.c.get("/logout", headers={"Sec-Fetch-Site": "same-origin"}, environ_base=s.env(None))
    assert s.get("/student", follow=False).status_code in (302, 303)


@pytest.mark.parametrize("who, url", [("student", "/attempt/{other}"), ("student", "/attempt/{other}/summary"), ("student2", "/attempt/{mine}"), ("parent2", "/parent/attempt/{mine}"),
                                      ("student", "/parent"), ("student", "/admin"), ("parent", "/admin/users"), ("viewer", "/parent/set-test"), ("auditor", "/parent/set-test")])
def test_isolation(portal, clients, who, url):
    r = clients[who].get(url.format(other=portal.ids["other_child_attempt"], mine=portal.ids["submitted"]), follow=False)
    assert r.status_code in (302, 303, 403, 404), (who, url, r.status_code)


@pytest.mark.parametrize("who", ["viewer", "auditor"])
def test_look_but_never_change(portal, clients, who):
    c = clients[who]; asg = portal.ids["assignment"]
    r = c.post(f"/parent/assignments/{asg}", {"csrf": csrf_of(c), "act": "cancel"}, follow=False)
    assert r.status_code in (403, 404) and portal.one("SELECT 1 FROM assignments WHERE id = ?", (asg,))


def test_secrets_never_appear_in_pages(portal, clients):
    plain = {"smtp_password": "Smtp-Plain-91", "claude_key": "sk-ant-plain-92", "offsite_remote_password": "Sftp-Plain-94", "telegram_bot_token": "Tg-Plain-98"}
    for k, v in plain.items(): db.set_setting(portal.con, k, v, portal.db_path)
    portal.con.commit()
    for who in ("admin", "god"):
        for page in ("/parent/settings", "/admin/offsite", "/admin/otp", "/admin/sms", "/settings/claude", "/admin/general", "/parent/network"):
            body = clients[who].get(page).get_data(as_text=True)
            assert not [k for k, v in plain.items() if v in body], (who, page)


def test_regression_heartbeat_reaches_the_server_during_an_exam(portal, clients):
    """Bug 34-01: the exam hall redirected every other request to the test page, including the time heartbeat, so active and idle time
    were never saved for work done under exam conditions. The heartbeat is now allowed through, like saving answers."""
    s = clients["student"]; tid = portal.ids["in_progress"]
    portal.con.execute("UPDATE attempts SET mode = 'exam', started_at = ? WHERE id = ?", ((datetime.datetime.now() - datetime.timedelta(minutes=10)).isoformat(sep=" ", timespec="seconds"), tid))
    portal.con.commit()
    page = s.get(f"/attempt/{tid}").get_data(as_text=True); tok = re.search(r'data-csrf="([0-9a-f]+)"', page).group(1)
    r = s.c.post(f"/attempt/{tid}/heartbeat", json={"active": 61, "idle": 7}, headers={"X-CSRF": tok}, environ_base=s.env(None))
    assert r.status_code == 200 and tuple(portal.one("SELECT active_seconds, idle_seconds FROM attempts WHERE id = ?", (tid,))) >= (61, 7)


def test_exam_conditions_close_the_rest_of_the_portal(portal, clients):
    s = clients["student"]; tid = portal.ids["in_progress"]
    portal.con.execute("UPDATE attempts SET mode = 'exam' WHERE id = ?", (tid,)); portal.con.commit()
    for page in ("/student", "/tests", "/student/progress", "/help"):
        r = s.get(page, follow=False); assert r.status_code in (302, 303) and f"/attempt/{tid}" in r.headers["Location"], page
    body = s.get(f"/attempt/{tid}").get_data(as_text=True)
    assert 'data-exam="1"' in body and 'id="left-warning"' in body


def test_exam_conditions_by_kind_for_work_a_parent_sets(portal, clients):
    p = clients["parent"]; s = clients["student"]
    p.post("/parent/timers", {"csrf": csrf_of(p, "/parent/timers"), "timer_quiz": "15", "timer_homework": "marks", "timer_activity": "none", "timer_practice": "marks",
                              "timer_surprise": "marks", "idle_after": "60", "exam_kinds": ["Homework"]})
    hw = portal.one("SELECT assessment_id FROM assignments WHERE note = 'Seeded Homework'")[0]
    page = text(s.post(f"/start/{hw}", {"csrf": csrf_of(s, "/student")}))
    assert "Start the exam" in page or 'data-exam="1"' in page                     # homework set by a parent: exam conditions
    own = portal.one("SELECT id FROM assessments WHERE kind = 'Homework' AND generated = 0 AND id NOT IN (SELECT assessment_id FROM assignments) AND id NOT IN (SELECT assessment_id FROM attempts) LIMIT 1")[0]
    page2 = s.post(f"/start/{own}", {"csrf": csrf_of(s, "/student")}).get_data(as_text=True)
    assert 'data-exam="1"' not in page2 and "Start the exam" not in page2           # homework the child starts alone: relaxed
