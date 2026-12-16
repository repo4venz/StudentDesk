"""Phase 4 browser journeys for the read-only roles and god mode: the view-only relative (sees the linked child's progress and
timetable; is offered nothing it can't do; every change refused), the auditor (reads every admin page it's given; is offered
nothing it can't do; every change refused) and god mode (opened through the real recovery console on the laptop only; every
page reachable; resets an admin's password; no password, password hash or stored secret on any page, export or download).
Each refusal test stays under the forbidden-page limit (5 in 10 minutes), so the account under test is never blocked by it.
Run: pytest tests/test_journey_roles.py --browser chromium --browser firefox"""
import html
import io
import re
import zipfile

import pytest
from playwright.sync_api import expect

import tests.run_all as R
from studyportal import recovery
from tests.journey_support import site, person, browser_context_args, sign_in, path_of, body_text, post_from_page, PW  # noqa: F401
from tests.route_inventory import inventory, NO_DECORATOR

pytestmark = [pytest.mark.browser]

# the endpoints every signed-in person may post to for their own account (as the portal's own view-only list has them)
OWN = {"logout", "password", "account", "account_codes", "account_2fa", "help_ask", "notes_seen", "settings_email",
       "account_display", "account_calendar", "theme_switch"}


def own_paths(site):
    return sorted({r.rule for r in site.portal.app.url_map.iter_rules() if r.endpoint in OWN and "<" not in r.rule})


def offered_changes(page, site, paths):
    """Every enabled submit button in a POST form on these pages that doesn't change only the person's own account."""
    own = own_paths(site); out = []
    for p in paths:
        page.goto(site.url(p))
        found = page.evaluate("""() => [...document.querySelectorAll('form')]
            .filter(f => (f.getAttribute('method') || 'get').toLowerCase() === 'post')
            .flatMap(f => [...f.querySelectorAll('button, input[type=submit]')]
                .filter(b => (b.type || 'submit') === 'submit' && !b.matches(':disabled'))
                .map(b => [new URL(f.action || location.href, location.href).pathname, (b.innerText || b.value || '').trim().slice(0, 60)]))""")
        out += [(p, action, text) for action, text in found if action not in own]
    return out


def refused(status, text):
    return status == 403


def nav(page, locator):
    with page.expect_navigation(): locator.click()


# ====================================================================== view-only relative
VIEWER_PAGES = ["/parent", "/parent/progress", "/parent/results", "/parent/time", "/parent/assignments", "/parent/activity",
                "/parent/students", "/timetable", "/work"]


def test_view_only_relative_sees_the_childs_progress_and_timetable(site, page):
    sign_in(page, site, "viewer", land="/parent")
    expect(page.locator("h1").first).to_contain_text("Prangshu")
    for p in VIEWER_PAGES:
        resp = page.goto(site.url(p))
        assert resp.status == 200 and path_of(page) == p, (p, resp.status, path_of(page))
        text = body_text(page)
        assert "Other Child" not in text, p                                   # another family's child is never shown
    page.goto(site.url("/timetable")); expect(page.locator("h1").first).to_contain_text("Prangshu")
    page.goto(site.url("/parent/progress")); expect(page.locator("main")).to_contain_text("Biology")


def test_view_only_relative_every_change_is_refused(site, page):
    sign_in(page, site, "viewer", land="/parent")
    sid = site.ids["student"]; asg = site.ids["assignment"]
    name = site.one("SELECT name FROM users WHERE id = ?", (sid,))
    counts = lambda: [site.one(f"SELECT COUNT(*) FROM {t}") for t in ("assignments", "timetables", "attempts")]
    before = counts(); hash_before = site.one("SELECT pw_hash FROM users WHERE id = ?", (sid,))
    tries = [("/parent/students", {"act": "update", "sid": str(sid), "name": "Changed By Gran", "email": "gran@example.com"}),
             ("/parent/students", {"act": "reset", "sid": str(sid), "password": "Gran-Set-Pass-1", "must_change": "1"}),
             ("/parent/set-test", {"student": str(sid), "kind": "quiz", "subject": "1"}),
             (f"/parent/assignments/{asg}", {"act": "delete"})]                  # 4 refusals: under the forbidden-page limit
    for path, fields in tries:
        status, text = post_from_page(page, path, fields)
        assert refused(status, text) and "View only" in html.unescape(text), (path, status)
    assert site.one("SELECT name FROM users WHERE id = ?", (sid,)) == name
    assert site.one("SELECT pw_hash FROM users WHERE id = ?", (sid,)) == hash_before and counts() == before
    assert site.one("SELECT blocked FROM users WHERE username = 'viewer'") == 0  # refusals of offered actions never block the relative
    resp = page.goto(site.url("/parent")); assert resp.status == 200 and path_of(page) == "/parent"
    page.goto(site.url("/account"))                                            # their own account still works
    expect(page.get_by_role("heading", name="My account")).to_be_visible()


def test_view_only_relative_is_offered_no_change_it_cant_make(site, page):
    sign_in(page, site, "viewer", land="/parent")
    offered = offered_changes(page, site, VIEWER_PAGES)
    assert not offered, "offered but always refused:\n" + "\n".join(map(str, offered))


# ====================================================================== auditor
AUDITOR_PAGES = ["/admin", "/admin/users", "/admin/errors", "/admin/health", "/admin/versions", "/admin/database", "/parent/audit",
                 "/parent/security", "/notifications"]


def test_auditor_reads_every_page_it_is_given(site, page):
    sign_in(page, site, "auditor", land="/admin")
    for p in AUDITOR_PAGES:
        resp = page.goto(site.url(p))
        assert resp.status == 200 and path_of(page) == p, (p, resp.status, path_of(page))
    page.goto(site.url("/admin/users")); expect(page.get_by_text("You have read-only access.")).to_be_visible()
    page.goto(site.url("/parent/audit?q=Sign-in")); expect(page.locator("main")).to_contain_text("Sign")
    csv = page.request.get(site.url("/admin/errors/download")); assert csv.status == 200 and "text/csv" in csv.headers["content-type"]
    z = page.request.get(site.url("/parent/audit/download")); assert z.status == 200 and z.body()[:2] == b"PK"


def test_auditor_every_change_is_refused(site, page):
    sign_in(page, site, "auditor", land="/admin")
    pid = site.ids["parent"]
    settings = lambda: dict(site.con.execute("SELECT key, value FROM settings").fetchall())
    before = settings(); hash_before = site.one("SELECT pw_hash FROM users WHERE id = ?", (pid,))
    page.goto(site.url("/parent/security"))
    tries = [("/parent/security", {"act": "settings", "sec_idle_minutes": "700", "sec_session_hours": "100", "sec_lock_after": "40", "sec_lock_minutes": "1000", "log_keep_days": "3000"}),
             ("/admin/users", {"act": "reset", "uid": str(pid), "password": "Auditor-Set-Pass-1"}),
             ("/admin/errors/resolve-all", {}),
             ("/parent/firewall", {"act": "block", "ip": "10.9.8.7"})]              # 4 refusals: under the forbidden-page limit
    for path, fields in tries:
        status, _ = post_from_page(page, path, fields)
        assert status == 403, (path, status)
    after = settings()
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k) and not k.startswith(("last_", "stat_", "seen_"))}
    assert not changed, changed
    assert site.one("SELECT pw_hash FROM users WHERE id = ?", (pid,)) == hash_before
    assert not site.one("SELECT COUNT(*) FROM ip_rules WHERE cidr LIKE '10.9.8.7%'")
    assert site.one("SELECT blocked FROM users WHERE username = 'auditor'") == 0
    resp = page.goto(site.url("/admin")); assert resp.status == 200


def test_auditor_is_offered_no_change_it_cant_make(site, page):
    sign_in(page, site, "auditor", land="/admin")
    offered = offered_changes(page, site, AUDITOR_PAGES)
    assert not offered, "offered but always refused:\n" + "\n".join(map(str, offered))


# ====================================================================== god mode
def open_recovery(page, site, secret):
    page.goto(site.url(f"/{secret}"))
    page.get_by_label("Username").fill("keeper"); page.get_by_label("Password").fill("Recovery-Pass-2026!")
    nav(page, page.get_by_role("button", name="Continue"))
    expect(page.get_by_role("button", name="Open the whole portal in god mode")).to_be_visible()


def secrets_of(site):
    """Every password, hash and stored secret that must never be shown, even to god mode."""
    words = set(PW.values()) | {R.PW_ADMIN, R.PW_PARENT, R.PW_STUDENT, "Recovery-Pass-2026!", "test-app-secret"}
    for (h,) in site.con.execute("SELECT pw_hash FROM users WHERE pw_hash IS NOT NULL AND pw_hash != ''"):
        words |= {h, h.rsplit("$", 1)[-1]}
    rc = recovery.config(site.dir) or {}
    if rc.get("hash"): words |= {rc["hash"], rc["hash"].rsplit("$", 1)[-1]}
    return {w for w in words if w and len(w) >= 8}


HASH = re.compile(r"(?:scrypt|pbkdf2)(?::[a-z0-9]+)+\$[^\s\"'<$]+\$[0-9a-f]{16,}")


def readable(body, kind):
    """The text of a page or download, with every file inside an Excel file or zip opened too."""
    if body[:2] == b"PK":
        out = []
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            for n in z.namelist(): out.append(readable(z.read(n), ""))
        return "\n".join(out)
    t = body.decode("utf-8", "ignore")
    return html.unescape(t) if "html" in kind or "xml" in kind or t.lstrip().startswith("<") else t


def test_god_mode_opens_on_the_laptop_only_and_reaches_every_page_without_showing_a_secret(site, page, person):
    secret = site.god_secret()
    away = person(ip="10.20.30.44")                                             # the recovery console doesn't exist away from the laptop
    resp = away.goto(site.url(f"/{secret}")); assert resp.status == 404
    open_recovery(page, site, secret)
    nav(page, page.get_by_role("button", name="Open the whole portal in god mode"))
    assert path_of(page) == "/admin"
    ids = site.ids
    qid = site.one("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (ids["assessment"],))
    rows = [r for r in inventory(site.portal.app) if r["method"] == "GET" and r["cap"] not in ("", NO_DECORATOR) and "<" not in r["rule"] and r["rule"] != "/logout"]
    desk = sorted({r["rule"] for r in rows if r["cap"] == "student"})            # a student's own desk: god mode has no student identity (caps: everything but 'student')
    pages = sorted({r["rule"] for r in rows if r["cap"] != "student"})
    for p in desk:
        r = page.request.get(site.url(p)); assert r.status == 403, (p, r.status)  # refused cleanly, never broken
    pages += [f"/parent/attempt/{ids['evaluated']}", f"/parent/attempt/{ids['evaluated']}/download", f"/parent/assignments/{ids['assignment']}",
              f"/parent/content/{ids['assessment']}", f"/parent/content/{ids['assessment']}/download", f"/parent/content/questions/{qid}/edit"]
    assert len(pages) > 60
    words = secrets_of(site); refused_, broken, leaks = [], [], []
    assert len(words) >= 10 and HASH.search(site.one("SELECT pw_hash FROM users WHERE username = 'admin'"))   # the search itself works
    for p in pages:
        r = page.request.get(site.url(p))
        if r.status == 403: refused_.append(p)
        if r.status >= 500: broken.append((p, r.status))
        text = readable(r.body(), r.headers.get("content-type", ""))
        leaks += [(p, w[:12] + "...") for w in words if w in text] + [(p, m[:20] + "...") for m in HASH.findall(text)]
    assert not broken, broken
    assert not refused_, refused_                                               # god mode can open everything
    assert not leaks, leaks
    for p in ("/admin/users", "/parent/students", "/parent/settings", "/admin/offsite", "/settings/claude"):
        page.goto(site.url(p)); assert path_of(page) == p                       # the same pages, seen in the browser
        content = page.content()
        assert not [w for w in words if w in content] and not HASH.search(content), p


def test_god_mode_resets_an_admin_password_from_the_recovery_console(site, page, person):
    secret = site.god_secret()
    open_recovery(page, site, secret)
    box = page.locator("details", has=page.locator("summary", has_text="(admin, admin)"))
    box.locator("summary").click()
    box.get_by_label("New password", exact=True).fill("Fresh-Keeper-Pass-2027")
    box.get_by_label("Ask for a new password at the next sign-in").check()
    nav(page, box.get_by_role("button", name="Set new password"))
    expect(page.get_by_text("New password set for admin")).to_be_visible()
    assert "Fresh-Keeper-Pass-2027" not in page.content()
    old = person(); sign_in(old, site, "admin")                                 # the old password no longer works
    assert path_of(old) == "/login"
    new = person(); sign_in(new, site, "admin", pw="Fresh-Keeper-Pass-2027")
    assert path_of(new) == "/password"                                          # and a new one is asked for at once
    nav(page, page.get_by_role("button", name="Open the whole portal in god mode"))   # the reset is in the audit log
    page.goto(site.url("/parent/audit?q=Reset+password"))
    expect(page.locator("main")).to_contain_text("Reset password")
    expect(page.locator("main")).to_contain_text("(god-mode)")
