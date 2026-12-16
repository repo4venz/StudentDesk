"""Phase 4 browser journeys, admin: set a password (random never shown; the email has a link and a code, never a password; refused
without the portal's email), 2-step sign-in at home per person and for everyone, the generic email (set up, test, replace the secret),
the personal email permission matrix, off-site destinations against fakes (a sign-in failure stays until dismissed; removing clears
the settings), backups (encrypted download, restore staged), the error log (test entry, search, mark resolved, resolve all with the
exact count), the audit log (search, pages, CSV), health, firewall, network and certificates.
Run: pytest tests/test_journey_admin.py --browser chromium --browser firefox"""
import html
import re

import pytest
from playwright.sync_api import expect

import tests.run_all as R
from tests.journey_support import site, person, browser_context_args, sign_in, path_of, body_text, post_from_page, PW, EMAIL  # noqa: F401

pytestmark = [pytest.mark.browser]


def nav(page, locator):
    with page.expect_navigation(): locator.click()


def confirm_if_asked(page):
    dlg = page.locator("dialog.modal")
    if dlg.is_visible(): dlg.locator("[data-ok]").click()


def user_form(page, act, uid):
    return page.locator(f"form:has(input[name=act][value={act}]):has(input[name=uid][value='{uid}'])")


def test_random_password_is_never_shown_and_needs_the_portals_email(site, page):
    sign_in(page, site, "admin", land="/admin")
    pid = site.ids["parent"]; before = site.one("SELECT pw_hash FROM users WHERE id = ?", (pid,))
    page.goto(site.url("/admin/users"))
    nav(page, user_form(page, "reset", pid).get_by_role("button", name="Set a random password"))
    shown = body_text(page)
    _, mail = site.wait_mail(EMAIL["parent"], "/set-password/")
    assert site.one("SELECT pw_hash FROM users WHERE id = ?", (pid,)) != before
    assert re.search(r"Type this code: \d{6}", mail) and not re.search(r"(new|temporary) password( is|:)\s*\S", mail, re.I)
    assert not re.search(r"password (is|was set to)\s*:?\s*\S{8,}", shown, re.I)                       # the random password is never on screen
    site.setting("smtp_host", "")                                              # without the portal's email there'd be no way to pass it on
    sid = site.ids["student"]; before = site.one("SELECT pw_hash FROM users WHERE id = ?", (sid,))
    page.goto(site.url("/admin/users"))
    expect(user_form(page, "reset", sid).get_by_role("button", name="Set a random password")).to_be_disabled()
    post_from_page(page, "/admin/users", {"act": "reset", "uid": str(sid), "temp": "1"})
    assert site.one("SELECT pw_hash FROM users WHERE id = ?", (sid,)) == before


def test_add_an_account_the_type_follows_the_role_and_a_refusal_keeps_what_was_typed(site, page):
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/admin/users"))
    f = page.locator("form:has(input[name=act][value=create])")
    kind = f.locator("select[name=user_type]")
    expect(kind).to_have_value("guardian")
    f.locator("select[name=role]").select_option("student")
    expect(kind).to_have_value("student")                                      # SD-011: the type follows the role
    expect(f.locator("optgroup[data-role=parent]")).to_be_disabled()
    f.locator("select[name=role]").select_option("parent")
    expect(kind).to_have_value("guardian")
    kind.select_option("viewer"); f.locator("select[name=role]").select_option("parent")
    expect(kind).to_have_value("viewer")                                       # a fitting choice is kept
    f.locator("select[name=role]").select_option("student")
    f.locator("input[name=name]").fill("Young Cousin"); f.locator("input[name=username]").fill("student")   # taken
    f.locator("input[name=password]").fill("Bright-Star-2026"); f.locator("input[name=email]").fill("cousin@example.com")
    f.locator("input[name=description]").fill("Year 5 student")
    nav(page, f.get_by_role("button", name="Create account"))
    expect(page.get_by_text("That username is already taken.")).to_be_visible()
    f = page.locator("form:has(input[name=act][value=create])")
    expect(f.locator("input[name=name]")).to_have_value("Young Cousin")       # what was typed is kept
    expect(f.locator("input[name=email]")).to_have_value("cousin@example.com")
    expect(f.locator("select[name=role]")).to_have_value("student"); expect(f.locator("select[name=user_type]")).to_have_value("student")
    expect(f.locator("input[name=password]")).to_have_value("")                # never the password
    f.locator("input[name=username]").fill("cousin"); f.locator("input[name=password]").fill("Bright-Star-2026")
    nav(page, f.get_by_role("button", name="Create account"))
    assert site.one("SELECT user_type FROM users WHERE username = 'cousin'") == "student"


def test_two_step_at_home_for_one_person_and_for_everyone(site, page):
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/admin/users"))
    pid = site.ids["parent"]
    one = page.locator(f"form[action='/admin/users/{pid}/mfa-home']")
    values = one.locator("select[name=mfa_home] option").evaluate_all("os => os.map(o => o.value)")
    current = one.locator("select[name=mfa_home]").input_value()
    pick = next(v for v in values if v != current)
    one.locator("select[name=mfa_home]").select_option(pick); nav(page, one.get_by_role("button", name="Save"))
    row = dict(site.con.execute("SELECT * FROM users WHERE id = ?", (pid,)).fetchone())
    assert pick in [str(v) for v in row.values()], (pick, {k: v for k, v in row.items() if "mfa" in k})
    every = page.locator("form[action='/admin/users/mfa-home']")
    pol = every.locator("select[name=policy] option").evaluate_all("os => os.map(o => o.value)")
    before = dict(site.con.execute("SELECT key, value FROM settings").fetchall())
    every.locator("select[name=policy]").select_option(pol[-1])
    if every.locator("input[name=everyone]").count(): every.locator("input[name=everyone]").check()
    nav(page, every.get_by_role("button", name="Save"))
    after = dict(site.con.execute("SELECT key, value FROM settings").fetchall())
    users_after = [dict(r) for r in site.con.execute("SELECT * FROM users")]
    assert before != after or all(pol[-1] in [str(v) for v in u.values()] for u in users_after if u["role"] != "god"), "nothing changed"


def test_generic_email_set_up_test_and_replace_the_secret(site, page):
    inbox = []; port = R.free_port(); stub = R.smtp_stub(port, inbox)
    try:
        sign_in(page, site, "admin", land="/admin")
        page.goto(site.url("/parent/settings"))
        f = page.locator("form:has(input[name=part][value=email])")
        f.locator("input[name=smtp_host]").fill("127.0.0.1"); f.locator("input[name=smtp_port]").fill(str(port))
        f.locator("select[name=smtp_security]").select_option("none")
        f.locator("input[name=smtp_user]").fill("family@example.com"); f.locator("input[name=smtp_password]").fill("First-Secret-111")
        f.locator("input[name=smtp_from]").fill("family@example.com")
        nav(page, f.get_by_role("button", name="Save email settings"))
        assert "First-Secret-111" not in page.content()
        first = site.one("SELECT value FROM settings WHERE key = 'smtp_password'")
        assert first and "First-Secret-111" not in first                       # stored protected
        nav(page, page.locator("form[action='/parent/settings/test-email']").get_by_role("button", name="Send a test email"))
        for _ in range(100):
            if inbox: break
            page.wait_for_timeout(100)
        assert inbox, body_text(page)[-500:]
        f = page.locator("form:has(input[name=part][value=email])")            # an empty password box keeps the saved secret
        f.locator("input[name=smtp_from_name]").fill("Our family portal"); nav(page, f.get_by_role("button", name="Save email settings"))
        assert site.one("SELECT value FROM settings WHERE key = 'smtp_password'") == first
        f = page.locator("form:has(input[name=part][value=email])")            # typing a new one replaces it
        f.locator("input[name=smtp_password]").fill("Second-Secret-222"); nav(page, f.get_by_role("button", name="Save email settings"))
        assert site.one("SELECT value FROM settings WHERE key = 'smtp_password'") not in (first, None)
        assert "Second-Secret-222" not in page.content()
    finally:
        stub.shutdown(); stub.server_close()
        if inbox in R.MAILBOXES: R.MAILBOXES.remove(inbox)


def test_personal_email_permission_matrix(site, page):
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/settings/email"))                                      # own account: every field, the password too
    f = page.locator("form:has(input[name=act][value=save])")
    f.locator("input[name=username]").fill("admin.own@example.com"); f.locator("input[name=password]").fill("Own-App-Pass-1")
    f.locator("summary", has_text="Not Gmail?").click()
    f.locator("input[name=host]").fill("127.0.0.1"); f.locator("select[name=security]").select_option("none")
    nav(page, f.get_by_role("button", name="Save"))
    me = site.one("SELECT id FROM users WHERE username = 'admin'")
    assert site.one("SELECT username FROM user_mail WHERE user_id = ?", (me,)) == "admin.own@example.com"
    other_admin = site.one("SELECT id FROM users WHERE username = 'auditor'")
    resp = page.goto(site.url(f"/settings/email?user={other_admin}"))           # another admin's: refused
    assert resp.status == 403
    for who in ("parent", "student"):                                          # a parent's or child's: the non-secret fields only
        uid = site.ids[who]
        resp = page.goto(site.url(f"/settings/email?user={uid}")); assert resp.status == 200
        f = page.locator("form:has(input[name=act][value=save])")
        assert not f.locator("input[name=password]").count() or not f.locator("input[name=password]").is_editable()
        status, _ = post_from_page(page, f"/settings/email?user={uid}", {"act": "save", "username": f"{who}@example.com", "password": "Sneaky-Pass-1", "host": "127.0.0.1", "security": "none"})
        assert status == 403, who


def test_offsite_destination_failure_kept_until_dismissed_and_remove_clears(site, page, monkeypatch):
    from studyportal import offsite
    calls = []; answer = {"token": (400, {"error": "invalid_grant", "error_description": "AADSTS70000: the refresh token has expired. refresh_token=Fake-Refresh-Token-77"})}

    def fake_http(method, url, data=None, headers=None):                       # OneDrive, faked: nothing leaves this laptop
        calls.append((method, url))
        if "/oauth2/v2.0/token" in url: return answer["token"]
        return 404, {}                                                         # the backups folder doesn't exist yet: an empty list
    monkeypatch.setattr(offsite, "_http", fake_http)
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/admin/offsite"))
    post_from_page(page, "/admin/offsite/plan", {"on_box": "1", "pass_box": "Offsite-Phrase-2026", "pass2_box": "Offsite-Phrase-2026"})
    assert site.one("SELECT value FROM settings WHERE key = 'offsite_on_box'") in (None, "", "0")                  # a destination that isn't set up isn't accepted
    status, text = post_from_page(page, "/admin/offsite/test", {"dest": "box"})
    assert status == 400 and "can't be tested" in html.unescape(text)       # nor tested
    # SFTP/FTP server: saved, switched on, a failed connection test is reported and the password never shown
    page.goto(site.url("/admin/offsite"))
    r = page.locator("form[action='/admin/offsite/remote']")
    kinds = r.locator("select[name=kind] option").evaluate_all("os => os.map(o => o.value)")
    r.locator("select[name=kind]").select_option("ftp" if "ftp" in kinds else kinds[0])
    r.locator("input[name=host]").fill("127.0.0.1"); r.locator("input[name=port]").fill(str(R.free_port()))       # nothing listens there
    r.locator("input[name=user]").fill("nas-user"); r.locator("input[name=password]").fill("Nas-Pass-2026"); r.locator("input[name=folder]").fill("/backups")
    nav(page, r.get_by_role("button", name="Save settings"))
    assert "Nas-Pass-2026" not in page.content()
    # OneDrive (its sign-in is faked): signed in, then switched on with the remote server
    site.setting("offsite_onedrive_client_id", "11111111-2222-3333-4444-555555555555"); site.setting("offsite_onedrive_refresh", "Fake-Refresh-Token-77")
    page.goto(site.url("/admin/offsite"))
    plan = page.locator("form[action='/admin/offsite/plan']")
    for x in ("remote", "onedrive"):
        plan.locator(f"input[name=on_{x}]").check()
        plan.locator(f"input[name=pass_{x}]").fill("Offsite-Phrase-2026"); plan.locator(f"input[name=pass2_{x}]").fill("Offsite-Phrase-2026")
    nav(page, plan.get_by_role("button", name=re.compile("^Save")))
    assert site.one("SELECT value FROM settings WHERE key = 'offsite_on_remote'") == "1" and site.one("SELECT value FROM settings WHERE key = 'offsite_on_onedrive'") == "1"
    nav(page, page.locator("form:has(input[name=dest][value=remote])").get_by_role("button", name="Test connection"))
    expect(page.locator(".flash-error, [role=alert]").first).to_contain_text("refused the connection")
    assert "Nas-Pass-2026" not in page.content()
    # a OneDrive sign-in failure stays on its panel, across pages, until it's dismissed or a test works; the secret is never shown
    nav(page, page.locator("form:has(input[name=dest][value=onedrive])").get_by_role("button", name="Test connection"))
    expect(page.locator("#error-onedrive")).to_contain_text("didn't work")
    assert "Fake-Refresh-Token-77" not in page.content()
    page.goto(site.url("/admin")); page.goto(site.url("/admin/offsite"))
    expect(page.locator("#error-onedrive")).to_contain_text("sign-in has expired")
    nav(page, page.locator("#error-onedrive").get_by_role("button", name=re.compile("Dismiss")))
    expect(page.locator("#error-onedrive")).to_have_count(0)
    nav(page, page.locator("form:has(input[name=dest][value=onedrive])").get_by_role("button", name="Test connection"))
    expect(page.locator("#error-onedrive")).to_be_visible()                    # fails again, kept again
    answer["token"] = (200, {"access_token": "Fake-Access-Token-88"})          # Microsoft answers again: a working test clears it
    nav(page, page.locator("form:has(input[name=dest][value=onedrive])").get_by_role("button", name="Test connection"))
    expect(page.locator("#error-onedrive")).to_have_count(0)
    expect(page.get_by_text("Connected to OneDrive")).to_be_visible()
    assert all(u.startswith(("https://login.microsoftonline.com/", "https://graph.microsoft.com/")) for _, u in calls) and calls   # only the faked service was asked
    # removing a destination clears everything it stored
    for x, gone in (("remote", ("nas-user", "127.0.0.1", "/backups")), ("onedrive", ("11111111-2222-3333-4444-555555555555",))):
        page.goto(site.url("/admin/offsite"))
        rm = page.locator(f"form[action='/admin/offsite/{x}/remove']")
        rm.locator("xpath=ancestor::details").locator("summary").click()
        rm.locator("input[name=confirm]").check(); nav(page, rm.get_by_role("button", name="Remove and clear"))
        assert site.one(f"SELECT value FROM settings WHERE key = 'offsite_on_{x}'") == "0"
        left = dict(site.con.execute("SELECT key, value FROM settings WHERE value NOT IN ('', '0') AND (key LIKE ? OR key LIKE ?)", (f"offsite_{x}%", f"offsite_pass_{x}")).fetchall())
        assert not left and not any(v in gone for v in left.values()), left


def test_backup_encrypted_download_and_restore(site, page, tmp_path):
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/parent/backups"))
    nav(page, page.get_by_role("button", name="Make a backup now"))
    nav(page, page.get_by_role("link", name="Download (encrypted)").first)
    page.get_by_label("Passphrase (at least 12 characters)").fill("Family-Backup-Phrase-1")
    page.get_by_label("Passphrase again").fill("Family-Backup-Phrase-1")
    with page.expect_download() as dl: page.get_by_role("button", name="Download encrypted (.sdbk)").click()
    assert dl.value.suggested_filename.endswith(".sdbk")
    data = open(dl.value.path(), "rb").read()
    assert not data.startswith(b"PK") and b"SQLite format" not in data       # encrypted, not a plain zip or database
    path = tmp_path / dl.value.suggested_filename; path.write_bytes(data)
    page.goto(site.url("/parent/backups"))
    f = page.locator("form[action='/admin/restore-file']")
    f.locator("input[name=file]").set_input_files(str(path)); f.locator("input[name=passphrase]").fill("Wrong-Phrase-123")
    f.get_by_role("button", name="Restore this backup").click(); page.wait_for_timeout(300)
    with page.expect_navigation(): confirm_if_asked(page)
    assert re.search(r"passphrase|couldn't", body_text(page), re.I)
    page.goto(site.url("/parent/backups"))
    f = page.locator("form[action='/admin/restore-file']")
    f.locator("input[name=file]").set_input_files(str(path)); f.locator("input[name=passphrase]").fill("Family-Backup-Phrase-1")
    f.get_by_role("button", name="Restore this backup").click(); page.wait_for_timeout(300)
    with page.expect_navigation(): confirm_if_asked(page)
    assert re.search(r"restor", body_text(page), re.I)
    assert not re.search(r"passphrase (is wrong|didn't)", body_text(page), re.I)


def test_error_log_search_resolve_and_resolve_all(site, page):
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/admin/errors"))
    for _ in range(3): nav(page, page.get_by_role("button", name="Add a test entry"))
    page.goto(site.url("/admin/errors?view=list&status=open"))
    open_n = page.get_by_role("button", name="Mark resolved").count()
    assert open_n >= 3
    nav(page, page.get_by_role("button", name="Mark resolved").first)
    page.goto(site.url("/admin/errors?view=list&status=open"))
    assert page.get_by_role("button", name="Mark resolved").count() == open_n - 1
    nav(page, page.get_by_role("button", name=re.compile(r"^Resolve all \d+")))
    m = re.search(r"(\d+)", body_text(page).split("Resolve", 1)[-1]); shown = int(m.group(1)) if m else None
    nav(page, page.get_by_role("button", name=re.compile(r"^(Resolve|Yes)")).first)
    expect(page.locator("body")).to_contain_text(re.compile(r"Resolved \d+ entr"))
    n = int(re.search(r"Resolved (\d+) entr", body_text(page)).group(1))
    assert n == open_n - 1 and (shown is None or shown == n)
    page.goto(site.url("/admin/errors?view=list&q=test"))
    assert page.locator("main table tbody tr").count() >= 1


def test_audit_log_search_pages_and_csv(site, page, person):
    for _ in range(3): sign_in(person(), site, "student")                     # a few more entries
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/parent/audit"))
    f = page.locator("form:has(input[name=q])")
    f.locator("input[name=q]").fill("Sign-in"); nav(page, f.get_by_role("button", name="Show"))
    assert "q=Sign-in" in page.url and page.locator("main table tbody tr").count() >= 1
    page.goto(site.url("/parent/audit"))
    nxt = page.get_by_role("link", name=re.compile(r"^(Next|Older|›|»)"))
    if nxt.count(): nav(page, nxt.first); assert "page=" in page.url
    with page.expect_download() as dl: page.locator("a[href*='/parent/audit/download']").first.click()
    head = open(dl.value.path(), "rb").read(400).decode("utf-8-sig", "replace")
    assert "," in head.splitlines()[0]


def test_health_firewall_network_and_certificates(site, page, person):
    sign_in(page, site, "admin", land="/admin")
    page.goto(site.url("/admin/health")); expect(page.locator("main")).not_to_be_empty()
    page.goto(site.url("/parent/firewall"))
    add = page.locator("form:has(input[name=act][value=add])")
    add.locator("input[name=cidr]").fill("10.9.8.7"); add.locator("input[name=note]").fill("journey test")
    add.locator("select[name=action]").select_option("block"); nav(page, add.get_by_role("button", name="Add"))
    blocked = person(ip="10.9.8.7"); blocked.goto(site.url("/login"))
    expect(blocked.locator("body")).to_contain_text("Access blocked")
    page.goto(site.url("/parent/firewall"))
    row = page.locator("tr", has_text="10.9.8.7")
    nav(page, row.get_by_role("button", name="Unblock"))
    blocked.goto(site.url("/login")); expect(blocked.get_by_role("button", name="Sign in")).to_be_visible()
    page.goto(site.url("/parent/network"))
    n = page.locator("form:has(input[name=part][value=fqdn])"); n.locator("input[name=portal_fqdn]").fill("studydesk.home")
    nav(page, n.get_by_role("button", name="Save portal name"))
    assert site.one("SELECT value FROM settings WHERE key = 'portal_fqdn'") == "studydesk.home"
    page.goto(site.url("/admin/certs"))
    c = page.locator("form:has(input[name=acme_domain])"); c.locator("input[name=acme_domain]").fill("studydesk.example.org")
    c.locator("input[name=acme_email]").fill("admin@example.com")
    nav(page, c.get_by_role("button", name="Save only"))
    assert site.one("SELECT value FROM settings WHERE key = 'acme_domain'") == "studydesk.example.org"
