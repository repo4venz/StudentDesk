"""SD-006 (found by the Phase 3 route matrix, 15 Dec 2026): My account shows a view-only relative the Display (colour scheme, text size, reading)
and Calendar sections, but saving them gave the "View only" refusal page and was logged as a security refusal. The same happened to the sign-in
and password-link pages (sign in, email code, forgot, activation, reset, set-password) if the relative was still signed in on that browser.
Those change only the relative's own account; everything that changes the children's data must still be refused."""
import json
import pytest
from tests.conftest import csrf_of, text


def test_viewer_saves_their_own_display_choices(clients, portal):
    c = clients["viewer"]
    r = c.post("/account/display", {"csrf": csrf_of(c, "/account"), "text": "large", "font": "readable", "theme": "dark", "scheme": "sage-parchment"}, follow=False)
    assert r.status_code == 302 and r.headers["Location"].endswith("/account#display"), r.status_code
    prefs = json.loads(portal.one("SELECT prefs FROM users WHERE username = 'viewer'")[0] or "{}")
    assert prefs.get("text") == "large" and prefs.get("scheme") == "sage-parchment"
    assert "View only" not in text(c.get("/account"))


def test_viewer_makes_and_stops_their_own_calendar_link(clients, portal):
    c = clients["viewer"]
    r = c.post("/account/calendar", {"csrf": csrf_of(c, "/account")}, follow=False)
    assert r.status_code == 302 and portal.one("SELECT cal_token FROM users WHERE username = 'viewer'")[0]
    r = c.post("/account/calendar", {"csrf": csrf_of(c, "/account"), "act": "stop"}, follow=False)
    assert r.status_code == 302 and portal.one("SELECT cal_token FROM users WHERE username = 'viewer'")[0] is None


def test_viewer_colour_scheme_switch(clients):
    c = clients["viewer"]
    r = c.post("/theme", {"csrf": csrf_of(c, "/account"), "scheme": "warm-slate"}, follow=False)
    assert r.status_code == 302


@pytest.mark.parametrize("url,expect", [("/login", 200), ("/login/code", 200), ("/forgot", 200), ("/activate", 200),
                                        ("/reset/0123456789abcdef", 400), ("/set-password/0123456789abcdef", 400), ("/activate/0123456789abcdef", 400)])
def test_sign_in_and_password_pages_answer_a_signed_in_viewer_like_anyone_else(clients, url, expect):
    c = clients["viewer"]
    r = c.post(url, {"csrf": csrf_of(c, "/account")}, follow=False)
    assert r.status_code == expect and "View only" not in text(r), (url, r.status_code)


@pytest.mark.parametrize("url", ["/parent/set-test", "/parent/surprise", "/parent/students", "/parent/timetables", "/parent/timers", "/parent/corrections",
                                 "/parent/assign", "/parent/claude-mark", "/settings/claude", "/admin/time", "/undo"])
def test_viewer_still_cannot_change_anything_about_the_children(clients, url):
    c = clients["viewer"]
    r = c.post(url, {"csrf": csrf_of(c, "/account")}, follow=False)
    assert r.status_code == 403, (url, r.status_code)


def test_viewer_still_cannot_evaluate_or_delete_work(clients, portal):
    c = clients["viewer"]; tid = portal.ids["submitted"]
    for url in (f"/parent/attempt/{tid}/evaluate", f"/parent/attempt/{tid}/delete", f"/parent/attempt/{tid}/close"):
        assert c.post(url, {"csrf": csrf_of(c, "/account")}, follow=False).status_code == 403, url
    assert portal.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "submitted"
