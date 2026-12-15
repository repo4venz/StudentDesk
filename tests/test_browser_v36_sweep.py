"""Every page each kind of user can open, rendered in a real browser at 1440x900 and 390x844: no console or script errors, no server errors,
no sideways scrolling and no controls pushed off the screen. Pages come from the portal's own route map, so new pages are never missed.
Run: python tests/minipytest.py -m browser --browser chromium tests/test_browser_v36_sweep.py"""
import re
import pytest
from tests.test_browser_ui import live, sign_in, browsers
from tests.conftest import PW
from studyportal import problems, db

pytestmark = [pytest.mark.browser]
VIEWPORTS = [(1440, 900), (390, 844)]
CREDS = {"student": ("student", PW["student"]), "parent": ("parent", PW["parent"]), "admin": ("admin", PW["admin"]), "viewer": ("viewer", "Gran-Views-2026x"),
         "auditor": ("auditor", "Audit-Pass-2026x")}
SKIP = {"logout", "static", "ping", "media", "setup"}
PROBE = """() => {
  const W = window.innerWidth, out = {over: document.documentElement.scrollWidth - W, clipped: []};
  document.querySelectorAll('button, .btn, input:not([type=hidden]), select, textarea, a.btn').forEach(e => {
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    if (r.width === 0 || cs.visibility === 'hidden' || cs.display === 'none' || e.closest('.tscroll, [hidden], details:not([open]), .sr-only, pre')) return;
    if (r.right > W + 1 || r.left < -1) out.clipped.push((e.textContent || e.name || e.type || '').trim().slice(0, 30));
  });
  out.clipped = out.clipped.slice(0, 5); return out; }"""


def seed_v36(portal):
    """Content on the new parts of pages: a kept OneDrive error, a review queue, a waiting activation."""
    db.set_setting(portal.con, "offsite_onedrive_last_error", "Microsoft didn't accept the sign-in request. Error code: AADSTS700016.", portal.db_path)
    db.set_setting(portal.con, "offsite_onedrive_last_error_at", "2026-12-14 10:00", portal.db_path)
    for i in range(3): problems.record(portal.dir, "system", f"Weekly job failed with a long message that has to wrap nicely {i} " + "x" * 120, shown="Nobody saw it", technical="Traceback\nOSError: disk")
    portal.con.execute("UPDATE users SET pending_activation = 1 WHERE username = 'student2'"); portal.con.commit()


PROBE_AS = {"student": ("student", None), "parent": ("parent", "guardian"), "viewer": ("parent", "viewer"), "admin": ("admin", "admin"), "auditor": ("admin", "auditor")}


def prober(portal, role):
    """A throwaway account of the same kind: probing every page visits forbidden ones on purpose, and the portal blocks an account that does that."""
    import tests.run_all as R
    if role == "anon": return portal.client()
    r, t = PROBE_AS[role]; un = f"probe-{role}"
    R.mkuser(portal.con, portal.dir, un, "Probe", r, "Probe-Pass-2026x", t, "Year 7" if r == "student" else None)
    if r == "parent": portal.con.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES ((SELECT id FROM users WHERE username = ?), ?, ?)", (un, portal.ids["student"], db.now()))
    portal.con.commit(); c = portal.client(); c.login(un, "Probe-Pass-2026x"); return c


def pages_for(portal, client, role):
    out = []
    for rule in sorted(portal.app.url_map.iter_rules(), key=lambda r: r.rule):
        if "GET" not in rule.methods or rule.arguments or rule.endpoint in SKIP: continue
        r = client.get(rule.rule, follow=False)
        if r.status_code == 403 and role != "anon":                          # the portal counts forbidden pages and blocks the account: unblock and carry on
            portal.con.execute("UPDATE users SET blocked = 0, blocked_reason = NULL WHERE username = ?", (f"probe-{role}",)); portal.con.commit()
            client.login(f"probe-{role}", "Probe-Pass-2026x")
        if r.status_code == 200 and r.mimetype == "text/html": out.append(rule.rule)
    return out


@pytest.mark.parametrize("role", ["anon", "student", "parent", "viewer", "admin", "auditor"])
def test_every_page_renders_cleanly(portal, clients, pytestconfig, role):
    from playwright.sync_api import sync_playwright
    seed_v36(portal)
    urls = pages_for(portal, prober(portal, role), role)
    if role == "anon": urls += ["/reset/" + "x" * 32, "/activate/" + "x" * 32]
    if role in ("admin", "auditor"): urls += ["/admin/errors?scope=queue", "/admin/errors?view=grouped", "/parent/audit?q=%25_%27"]
    if role == "parent":
        qid = portal.one("SELECT id FROM questions LIMIT 1")[0]; urls += [f"/parent/content/questions/{qid}/edit", f"/settings/email?user={portal.ids['student']}"]
    assert len(urls) >= (4 if role == "anon" else 8), urls
    bad = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = getattr(p, name).launch()
            for w, h in VIEWPORTS:
                ctx = b.new_context(viewport={"width": w, "height": h}); page = ctx.new_page(); errs = []
                page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); page.on("pageerror", lambda e: errs.append(str(e)))
                if role != "anon": sign_in(page, base, *CREDS[role]); page.wait_for_load_state()
                for u in urls:
                    errs.clear(); resp = page.goto(base + u)
                    if resp is None or resp.status >= 500: bad.append((name, w, u, "status", resp.status if resp else None)); continue
                    pr = page.evaluate(PROBE)
                    if pr["over"] > 1: bad.append((name, w, u, "scrolls sideways", pr["over"]))
                    if pr["clipped"]: bad.append((name, w, u, "controls off-screen", pr["clipped"]))
                    real = [e for e in errs if "favicon" not in e and not (("/reset/" in u or "/activate/" in u) and "status of 400" in e)]   # an invalid link answers 400 on purpose
                    if real: bad.append((name, w, u, "console", real[:2]))
                ctx.close()
            b.close()
    assert not bad, bad[:12]
