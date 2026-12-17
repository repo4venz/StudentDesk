"""HTTPS and certificate management in real browsers (Chromium and Firefox, 1440x900 and 390x844):
- Admin > HTTPS certificates and Admin > Network render cleanly (no sideways scrolling, big enough targets on a phone, no console errors),
  the long fingerprints wrap, the home certificate can be made, and the CA download link is there;
- allowing plain HTTP from the internet needs the confirmation tick, and then a warning shows on Admin pages;
- a browser on the home HTTPS port (a real TLS listener with the portal's own certificate) signs in, and the sign-in cookie it keeps is
  Secure and named __Host-session.
Run: pytest tests/test_browser_https.py --browser chromium --browser firefox"""
import socket, threading, time

import pytest

from studyportal import certops, db, tlsconf
from tests.conftest import PW
from tests.test_browser_ui import live, sign_in, browsers, VIEWPORTS, PROBE

pytestmark = [pytest.mark.browser]


# a choice whose words start below its box (v37.css SD-022 lets a check label wrap; on a phone the words fell under the radio)
BESIDE = """() => { const bad = []; for (const l of document.querySelectorAll("label.check")) { const i = l.querySelector("input[type=radio], input[type=checkbox]");
  if (!i || !l.offsetParent) continue; const r = document.createRange(); r.setStartAfter(i); r.setEnd(l, l.childNodes.length);
  const words = [...r.getClientRects()].filter(x => x.width > 2)[0]; if (words && words.top > i.getBoundingClientRect().bottom + 2) bad.push(l.textContent.trim().slice(0, 50)); }
  return bad; }"""


def _problems(pg, name, w, u):
    r = pg.evaluate(PROBE); out = []
    for k in ("smallInputs", "smallTargets", "badHeadings"):
        if r[k]: out.append((name, w, u, k, r[k]))
    if r["over"] > 0: out.append((name, w, u, "overflow", r["over"]))
    under = pg.evaluate(BESIDE)
    if under: out.append((name, w, u, "words under the box", under[:5]))
    return out


def test_certificate_and_network_pages_in_real_browsers(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = getattr(p, name).launch()
            for w, h in VIEWPORTS:
                pg = b.new_page(viewport={"width": w, "height": h}); errs = []
                pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); pg.on("pageerror", lambda e: errs.append(str(e)))
                sign_in(pg, base, "admin", PW["admin"])
                pg.goto(base + "/admin/certs"); pg.wait_for_load_state("networkidle")
                assert pg.get_by_role("heading", name="Home network certificate").is_visible() and pg.get_by_role("heading", name="Internet certificate").is_visible()
                with pg.expect_navigation(): pg.get_by_role("button", name="Make the home certificate").first.click()
                assert "Home certificate made" in pg.locator(".flash").first.inner_text()
                assert pg.locator("a[href$='/admin/certs/ca.crt']").first.is_visible()
                problems += _problems(pg, name, w, "/admin/certs")
                pg.goto(base + "/parent/network"); pg.wait_for_load_state("networkidle")
                problems += _problems(pg, name, w, "/parent/network")
                f = pg.locator("form:has(input[name=part][value=internet])")
                f.locator("input[name=internet_mode][value=tunnel]").check(); f.locator("input[name=internet_http][value=allow]").check()
                with pg.expect_navigation(): f.get_by_role("button", name="Save internet settings").click()
                assert "tick the box" in pg.locator(".flash").first.inner_text()
                f = pg.locator("form:has(input[name=part][value=internet])")
                f.locator("input[name=internet_http][value=allow]").check(); f.locator("input[name=confirm_allow]").check()
                with pg.expect_navigation(): f.get_by_role("button", name="Save internet settings").click()
                pg.goto(base + "/admin"); pg.wait_for_load_state("networkidle")
                assert pg.get_by_text("plain HTTP from the internet is allowed", exact=False).first.is_visible()
                pg.goto(base + "/parent/network")
                f = pg.locator("form:has(input[name=part][value=internet])")
                f.locator("input[name=internet_http][value=redirect]").check()
                with pg.expect_navigation(): f.get_by_role("button", name="Save internet settings").click()
                if errs: problems.append((name, w, "console", errs[:3]))
                pg.close()
            b.close()
    assert not problems, problems[:12]


def test_a_browser_signs_in_over_home_https_with_a_secure_host_cookie(portal, clients, pytestconfig):
    import serve
    from playwright.sync_api import sync_playwright
    s = db.get_settings(portal.con, portal.db_path)
    certops.make_home_cert(portal.con, portal.db_path, s); portal.con.commit()
    sock = socket.socket(); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
    db.set_setting(portal.con, "https", "1", portal.db_path); db.set_setting(portal.con, "home_https_port", str(port), portal.db_path); portal.con.commit()
    s = db.get_settings(portal.con, portal.db_path)
    tlsconf.forget()
    l = dict(name="home-https", host="127.0.0.1", port=port, tls="home", tag="lan", label="Home network (HTTPS)")
    threading.Thread(target=serve.serve_one, args=(portal.app, l, s), daemon=True).start()
    base = f"https://127.0.0.1:{port}"
    try:
        with sync_playwright() as p:
            for name in browsers(pytestconfig):
                b = getattr(p, name).launch()
                ctx = b.new_context(ignore_https_errors=True)          # the test browser doesn't have the portal's CA installed; the TLS checks are in test_https_certs
                pg = ctx.new_page()
                for _ in range(40):
                    try: pg.goto(base + "/login"); break
                    except Exception: time.sleep(0.25)
                sign_in(pg, base, "admin", PW["admin"])
                assert "/admin" in pg.url or pg.get_by_text("Dashboard").first.is_visible()
                ck = [c for c in ctx.cookies() if c["name"].endswith("session")]
                assert ck and all(c["name"] == "__Host-session" and c["secure"] and c["httpOnly"] and c["path"] == "/" for c in ck), ck
                ctx.close(); b.close()
    finally:
        tlsconf.forget()
