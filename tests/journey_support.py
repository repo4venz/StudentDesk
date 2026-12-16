"""Shared set-up for the browser journeys (tests/test_journey_*.py, testing phase 4).

Each journey gets its own seeded portal (the `portal` fixture in conftest.py), served by waitress in this pytest process on 127.0.0.1,
and real browsers (pytest-playwright: --browser chromium --browser firefox) that click through it as a person would.
- Email really flows: the portal's generic email points at a local test mail server (run_all.smtp_stub), and the journeys read
  the links and codes from the messages, as a person reads their inbox. Nothing leaves the laptop.
- Time can be moved forward (studyportal.timekeeper), so idle and absolute session time-outs are tested without waiting.
- The laptop itself (127.0.0.1) is always let through the lockout and the address ban, so a browser can be given another
  address for those journeys only: ClientAddress sets REMOTE_ADDR from a test header before the portal sees the request.
Run: pytest tests/test_journey_*.py --browser chromium --browser firefox --tracing retain-on-failure --screenshot only-on-failure --output <folder>"""
import email as _email
import os, re, smtplib, threading, time
from urllib.parse import urlsplit

import pytest

import tests.run_all as R
from studyportal import db, recovery, timekeeper

REAL_SMTP, REAL_SMTP_SSL = smtplib.SMTP, smtplib.SMTP_SSL       # captured at import, before conftest's no_network fake replaces them for each test
VIEWPORT = {"width": 1440, "height": 900}
PW = {"admin": R.PW_ADMIN, "parent": R.PW_PARENT, "student": R.PW_STUDENT, "parent2": "Other-Parent-2026", "student2": "Other-Child-2026x",
      "viewer": "Gran-Views-2026x", "auditor": "Audit-Pass-2026x"}
EMAIL = {"admin": "admin@example.com", "parent": "dad@example.com", "student": "prangshu@example.com"}


class ClientAddress:
    """WSGI wrapper used only by these tests: a browser context can send X-Journey-Client-Ip to appear to come from that address."""
    def __init__(self, app): self.app = app
    def __call__(self, environ, start_response):
        ip = environ.pop("HTTP_X_JOURNEY_CLIENT_IP", None)
        if ip: environ["REMOTE_ADDR"] = ip
        return self.app(environ, start_response)


class Site:
    def __init__(self, portal, base, inbox):
        self.portal, self.base, self.inbox, self.con, self.dir = portal, base, inbox, portal.con, portal.dir
        self.db_path = portal.db_path; self.ids = portal.ids

    def url(self, path): return self.base + path
    def one(self, sql, args=()): r = self.con.execute(sql, args).fetchone(); return r[0] if r else None
    def setting(self, key, value): db.set_setting(self.con, key, value, self.db_path); self.con.commit()

    # ------------------------------------------------------------------ email, read as a person reads their inbox
    def messages(self, to):
        out = []
        for raw in list(self.inbox):
            m = _email.message_from_string(raw)
            if to.lower() in (m.get("To") or "").lower():
                part = next((p for p in m.walk() if p.get_content_type() == "text/plain"), m)
                body = part.get_payload(decode=True); body = body.decode("utf-8", "replace") if body else str(part.get_payload())
                out.append((m.get("Subject") or "", body))
        return out

    def wait_mail(self, to, needle, seen=0, timeout=15):
        """The newest message to `to` (after the first `seen` of them) whose body contains `needle`."""
        end = time.time() + timeout
        while time.time() < end:
            msgs = self.messages(to)[seen:]
            for subj, body in reversed(msgs):
                if needle in body: return subj, body
            time.sleep(0.1)
        raise AssertionError(f"no email to {to} containing {needle!r}; got {[s for s, _ in self.messages(to)]}")

    def link(self, body, kind):
        """The path of the /<kind>/<token> link in an email. A link to any other machine is never followed."""
        m = re.search(r"(https?://[^\s/]+)?(/%s/[A-Za-z0-9_-]+)" % re.escape(kind), body)
        assert m, f"no /{kind}/ link in: {body[:300]}"
        if m.group(1): assert urlsplit(m.group(1)).hostname in ("127.0.0.1", "localhost"), f"the email links to another machine: {m.group(1)}"
        return m.group(2)

    @staticmethod
    def code(body):
        m = re.search(r"Type this code: (\d{6})", body); assert m, body[:300]; return m.group(1)

    # ------------------------------------------------------------------ time
    def move_clock(self, minutes):
        timekeeper.STATE["apply"] = True; timekeeper.STATE["offset"] += minutes * 60

    # ------------------------------------------------------------------ god mode, opened the way the recovery console opens it
    def god_secret(self):
        secret = recovery.setup(self.dir, "keeper", "Recovery-Pass-2026!"); recovery.arm(self.dir, 15); return secret


@pytest.fixture
def site(portal, monkeypatch):
    """The seeded portal, live on 127.0.0.1 through waitress, with working email to a local test mail server."""
    import smtplib as _s
    from waitress.server import create_server
    monkeypatch.setattr(_s, "SMTP", REAL_SMTP); monkeypatch.setattr(_s, "SMTP_SSL", REAL_SMTP_SSL)   # the test mail server is on this laptop
    inbox = []; mport = R.free_port(); mail = R.smtp_stub(mport, inbox)
    for k, v in (("smtp_host", "127.0.0.1"), ("smtp_port", str(mport)), ("smtp_security", "none"), ("smtp_user", "portal@example.com"),
                 ("smtp_password", "test-app-secret"), ("smtp_from", "portal@example.com")):
        db.set_setting(portal.con, k, v, portal.db_path)
    portal.con.commit()
    monkeypatch.delenv("STUDYDESK_SUPERVISED", raising=False); monkeypatch.delenv("STUDENTDESK_SUPERVISED", raising=False)   # a restore or restart must never end the test process
    clock = dict(timekeeper.STATE)
    srv = create_server(ClientAddress(portal.app), host="127.0.0.1", port=0, threads=8)
    port = srv.socket.getsockname()[1]; th = threading.Thread(target=srv.run, daemon=True); th.start()
    try:
        yield Site(portal, f"http://127.0.0.1:{port}", inbox)
    finally:
        srv.close(); mail.shutdown(); mail.server_close()
        timekeeper.STATE.clear(); timekeeper.STATE.update(clock)
        if inbox in R.MAILBOXES: R.MAILBOXES.remove(inbox)


@pytest.fixture
def browser_context_args(browser_context_args):
    return {**browser_context_args, "viewport": VIEWPORT, "accept_downloads": True}


@pytest.fixture
def person(new_context, site):
    """A new browser profile (its own cookies), optionally coming from another address: person() or person(ip="10.20.30.40")."""
    def make(ip=None):
        ctx = new_context(extra_http_headers={"X-Journey-Client-Ip": ip} if ip else {})          # viewport and downloads come from browser_context_args
        pg = ctx.new_page(); pg.set_default_timeout(15000); return pg
    return make


# ---------------------------------------------------------------------- what a person does
def sign_in(page, site, user, pw=None, land=None):
    page.goto(site.url("/login"))
    page.get_by_label("Username").fill(user); page.get_by_label("Password").fill(PW.get(user, "") if pw is None else pw)
    with page.expect_navigation(): page.get_by_role("button", name="Sign in").click()
    if land: assert urlsplit(page.url).path.startswith(land), page.url
    return page


def sign_out(page):
    """The header's Sign out link (behind the Menu button on a phone)."""
    link = page.get_by_role("link", name="Sign out")
    if not link.is_visible():
        page.get_by_role("button", name="Menu").first.click()
    with page.expect_navigation(): link.click()


def path_of(page): return urlsplit(page.url).path


def body_text(page): return page.locator("body").inner_text()


def post_from_page(page, path, fields):
    """A form post made from inside the signed-in page (the person's own cookies and form token), for checks that a refused change
    is refused by the portal and not only hidden. Returns (status, text)."""
    return tuple(page.evaluate("""async ([path, fields]) => {
        let tok = (document.querySelector('input[name=csrf]') || {}).value || '';
        if (!tok) {                                   // a page with no form of its own: the session's token is on My account
            const m = (await (await fetch('/account', {credentials: 'same-origin'})).text()).match(/name="csrf" value="([0-9a-f]+)"/);
            tok = m ? m[1] : ''; }
        const fd = new URLSearchParams({csrf: tok, ...fields});
        const r = await fetch(path, {method: 'POST', body: fd, credentials: 'same-origin', redirect: 'follow'});
        return [r.status, await r.text()]; }""", [path, fields]))
