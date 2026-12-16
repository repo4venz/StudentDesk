"""Phase 4 browser journeys, signed out: signing in and out, wrong passwords, the account lockout and the address ban,
the email sign-in code, a forgotten password (link and code), activation and the version 37 set-password email
(link, code and the person's own password), idle and absolute session time-outs, forged forms, and every protected page.
Run: pytest tests/test_journey_signed_out.py --browser chromium --browser firefox"""
import re

import pytest
from playwright.sync_api import expect

import tests.run_all as R
from tests.journey_support import site, person, browser_context_args, sign_in, sign_out, path_of, body_text, PW, EMAIL  # noqa: F401 (fixtures)
from tests.route_inventory import inventory, NO_DECORATOR

pytestmark = [pytest.mark.browser]


def test_sign_in_lands_on_own_home_and_sign_out_ends_it(site, page):
    page.goto(site.url("/parent/progress"))
    assert path_of(page) == "/login"                                  # a protected page sends a signed-out visitor to sign in
    sign_in(page, site, "parent", land="/parent")                     # always the person's own home page first
    expect(page.locator("header")).to_contain_text("Dad")
    page.goto(site.url("/parent/progress")); assert path_of(page) == "/parent/progress"
    sign_out(page)
    assert path_of(page) == "/login"
    page.goto(site.url("/parent/progress")); assert path_of(page) == "/login"
    assert site.one("SELECT COUNT(*) FROM sessions s JOIN users u ON u.id = s.user_id WHERE u.username = 'parent' AND s.revoked = 0") == 0


def test_wrong_password_then_account_lockout(site, person):
    site.setting("fw_login_max_fail", "50")                           # keep the address ban out of this journey (it has its own)
    away = person(ip="10.20.30.41")
    for i in range(10):                                               # sec_lock_after: 10 wrong passwords
        sign_in(away, site, "parent", pw=f"Wrong-Guess-{i}")
        assert path_of(away) == "/login"
        expect(away.locator("body")).to_contain_text("That username and password don't match")
    assert site.one("SELECT locked_until FROM users WHERE username = 'parent'")
    sign_in(away, site, "parent")                                     # the right password, while locked
    assert path_of(away) == "/login"
    expect(away.locator("body")).to_contain_text("This account is locked for a few minutes")
    laptop = person()                                                 # the laptop itself is never locked out
    sign_in(laptop, site, "parent", land="/parent")
    site.move_clock(16)                                               # sec_lock_minutes: 15
    sign_in(away, site, "parent", land="/parent")


def test_wrong_passwords_from_one_address_block_it(site, person):
    bad = person(ip="10.20.30.42")
    for i in range(5):                                                # fw_login_max_fail: 5 in 15 minutes
        sign_in(bad, site, "nobody-here", pw=f"Guess-{i}")
    bad.goto(site.url("/login"))
    expect(bad.locator("body")).to_contain_text("Access blocked")
    assert site.one("SELECT COUNT(*) FROM ip_rules WHERE cidr = '10.20.30.42' AND action = 'block'") == 1
    other = person(ip="10.20.30.43")                                  # another address in the home is not affected
    sign_in(other, site, "student", land="/student")


def test_email_sign_in_code(site, page):
    site.setting("email_login", "1")
    page.goto(site.url("/login"))
    page.get_by_role("link", name="Forgot your password? Email me a sign-in code").click()
    page.get_by_label("Username or email address").fill("parent")
    page.get_by_role("button", name="Email me a code").click()
    expect(page.locator("body")).to_contain_text("a 5-digit code is on its way")
    _, body = site.wait_mail(EMAIL["parent"], "Your sign-in code is")
    code = re.search(r"Your sign-in code is (\d{5})", body).group(1)
    assert PW["parent"] not in body
    page.get_by_label("Code").fill(code)
    with page.expect_navigation(): page.get_by_role("button", name="Sign in").click()
    assert path_of(page) == "/parent"
    page.goto(site.url("/login/code"))                                # a used code can't be used again: the session goes home
    assert path_of(page) != "/login/code" or "Email me a code" in body_text(page)


def test_forgotten_password_link_and_code(site, page, person):
    page.goto(site.url("/login"))
    page.get_by_role("link", name="Forgot your password? Reset it by email").click()
    page.get_by_label("Username or email address").fill("nobody-at-all")
    page.get_by_role("button", name="Email me a reset link").click()
    neutral = "If an account matches, we've emailed a link and a 6-digit code"
    expect(page.locator("body")).to_contain_text(neutral)            # the same answer whether or not the account exists
    page.goto(site.url("/forgot"))
    page.get_by_label("Username or email address").fill("student")
    page.get_by_role("button", name="Email me a reset link").click()
    expect(page.locator("body")).to_contain_text(neutral)
    _, body = site.wait_mail(EMAIL["student"], "/reset/")
    assert PW["student"] not in body
    page.goto(site.url(site.link(body, "reset")))
    page.get_by_label("Code from the email").fill(site.code(body))
    page.get_by_label("New password (at least").fill("Brand-New-Maple-77")
    page.get_by_label("New password again").fill("Brand-New-Maple-77")
    page.get_by_role("button", name="Save my new password").click()
    expect(page.locator("h1")).to_have_text("Password changed")
    page.goto(site.url(site.link(body, "reset")))                    # the link works once
    expect(page.get_by_label("Code from the email")).to_have_count(0)
    old = person(); sign_in(old, site, "student")                     # the old password no longer works
    assert path_of(old) == "/login"
    sign_in(person(), site, "student", pw="Brand-New-Maple-77", land="/student")


def test_activation_link_code_and_own_password(site, page, person):
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/admin/users"))
    form = page.locator("form:has(input[name=act][value=create])")
    form.locator("select[name=role]").select_option("student")
    form.locator("select[name=user_type]").select_option("student")
    form.locator("input[name=name]").fill("Ishaan")
    form.locator("input[name=username]").fill("ishaan")
    form.locator("input[name=password]").fill("Given-Pass-2026x")
    form.locator("input[name=email]").fill("ishaan@example.com")
    form.locator("input[name=description]").fill("Year 5 student")
    form.get_by_role("button", name="Create account").click()
    expect(page.locator("body")).to_contain_text("ishaan")
    assert site.one("SELECT pending_activation FROM users WHERE username = 'ishaan'") == 1
    _, body = site.wait_mail("ishaan@example.com", "/activate/")
    assert "Given-Pass-2026x" not in body                             # the email never carries a password
    kid = person(); sign_in(kid, site, "ishaan", pw="Given-Pass-2026x")
    expect(kid.locator("body")).to_contain_text("isn't activated yet")
    kid.goto(site.url(site.link(body, "activate")))
    kid.get_by_label("Code").fill(site.code(body)); kid.get_by_role("button", name="Activate").click()
    expect(kid.locator("body")).to_contain_text("Your account is active, Ishaan")
    kid.get_by_label("New password (at least").fill("My-Own-Choice-2026")
    kid.get_by_label("New password again").fill("My-Own-Choice-2026")
    kid.get_by_role("button", name="Save my password").click()
    expect(kid.locator("h1")).to_have_text("You're all set")
    sign_in(kid, site, "ishaan", pw="Given-Pass-2026x"); assert path_of(kid) == "/login"     # the given password isn't needed or kept
    sign_in(kid, site, "ishaan", pw="My-Own-Choice-2026", land="/student")


def test_set_password_email_link_and_code(site, page, person):
    """Version 37: an admin sets a random password; the person gets a link and a code (never the password) and chooses their own."""
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/admin/users"))
    uid = site.ids["student"]
    form = page.locator(f"form:has(input[name=act][value=reset]):has(input[name=uid][value='{uid}'])")
    form.get_by_role("button", name="Set a random password").click()
    text = body_text(page)
    _, body = site.wait_mail(EMAIL["student"], "/set-password/")
    assert not re.search(r"password (is|was set to)\s*:?\s*\S{8,}", body, re.I)                   # a link and a code, never a password
    kid = person(); sign_in(kid, site, "student"); assert path_of(kid) == "/login"               # the old password stopped working
    kid.goto(site.url(site.link(body, "set-password")))
    kid.get_by_label("Code from the email").fill(site.code(body)); kid.get_by_role("button", name="Continue").click()
    expect(kid.locator("body")).to_contain_text("Code accepted, Prangshu")
    kid.get_by_label("New password (at least").fill("Kid-Picked-This-1")
    kid.get_by_label("New password again").fill("Kid-Picked-This-1")
    kid.get_by_role("button", name="Save my password").click()
    expect(kid.locator("h1")).to_have_text("Password changed")
    sign_in(kid, site, "student", pw="Kid-Picked-This-1", land="/student")
    assert "Kid-Picked-This-1" not in text


def test_idle_and_absolute_session_time_outs(site, page):
    sign_in(page, site, "parent", land="/parent")
    site.move_clock(31)                                               # sec_idle_minutes: 30
    page.goto(site.url("/parent/progress"))
    assert path_of(page) == "/login"
    expect(page.locator("body")).to_contain_text("You were signed out after a period without activity.")
    site.setting("sec_session_hours", "1")
    sign_in(page, site, "parent", land="/parent")
    for _ in range(2):                                                # active every 25 minutes: still signed in at 50 minutes
        site.move_clock(25); page.goto(site.url("/parent")); assert path_of(page) == "/parent"
    site.move_clock(25)                                               # 75 minutes since signing in: over the 1-hour limit
    page.goto(site.url("/parent"))
    assert path_of(page) == "/login"
    expect(page.locator("body")).to_contain_text("Your session has expired")


def test_forged_or_stale_form_is_refused(site, page, person):
    sign_in(page, site, "student", land="/student")
    page.goto(site.url("/password"))
    page.evaluate("document.querySelectorAll('input[name=csrf]').forEach(e => e.value = '0'.repeat(32))")
    page.get_by_label("Current password").fill(PW["student"])
    page.get_by_label("New password (at least").fill("Forged-Change-2026")
    page.get_by_label("New password again").fill("Forged-Change-2026")
    page.get_by_role("button", name="Change password").click()
    expect(page.locator("body")).to_contain_text("couldn't be sent and nothing was changed")
    sign_in(person(), site, "student", land="/student")             # the password is unchanged


def test_every_protected_page_sends_a_visitor_to_sign_in(site, page):
    rows = [r for r in inventory(site.portal.app) if r["method"] == "GET" and r["cap"] not in ("", NO_DECORATOR) and "<" not in r["rule"]]
    assert len(rows) > 60
    wrong = []
    for r in rows:
        resp = page.goto(site.url(r["rule"]))
        if path_of(page) != "/login": wrong.append((r["rule"], path_of(page), resp.status if resp else None))
    assert not wrong, wrong
