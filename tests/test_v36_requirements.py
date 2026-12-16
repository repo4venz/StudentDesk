"""Version 36 requirements, one test (or more) for each automated test the specification asks for.
Every test runs on its own temporary portal (conftest.py); email, web calls, SFTP and Box are fakes, so nothing leaves the machine."""
import datetime, email as _email, json, os, re, smtplib, time
import pytest
import tests.run_all as R
from tests.conftest import csrf_of, text
from studyportal import db, problems, offsite, secure, security, timekeeper, v36
from studyportal.friendly import Problem

HOME, PUBLIC = "192.168.1.50", "203.0.113.7"


# ---------------------------------------------------------------------------------------------- helpers
class Mailbox(list):
    """Every email the portal handed to a mail server: (server, port, To, Subject, body)."""
    def to(self, addr): return [m for m in self if addr.lower() in (m[2] or "").lower()]


@pytest.fixture
def mail(monkeypatch):
    box = Mailbox()

    class SMTP:
        def __init__(self, host="", port=0, *a, **k): self.host, self.port = host, port; box.connects.append((host, port))
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self, *a, **k): return (250, b"ok")
        def starttls(self, *a, **k): return (220, b"ok")
        def login(self, *a, **k): return (235, b"ok")
        def send_message(self, msg, *a, **k):
            body = msg.get_body(("plain",)); box.append((self.host, self.port, msg.get("To", ""), msg.get("Subject", ""), body.get_content() if body else ""))
            return {}
        def quit(self): return (221, b"bye")
        def close(self): pass
    box.connects = []
    monkeypatch.setattr(smtplib, "SMTP", SMTP); monkeypatch.setattr(smtplib, "SMTP_SSL", SMTP)
    return box


def wait(cond, secs=3.0):
    t = time.time()
    while time.time() - t < secs:
        if cond(): return True
        time.sleep(0.05)
    return cond()


def post(c, url, data, page="/account", follow=False, **kw):
    # 38.0: R.Client.csrf() also answers the browser check a page asks for (sign-in, code and reset forms from the internet), as a browser would
    d = dict(data); d.setdefault("csrf", c.csrf(page) if isinstance(c, R.Client) else csrf_of(c, page)); return c.post(url, d, follow=follow, **kw)


def internet_access(portal, *names):
    """38.0 (D38-10): new accounts are home-network only; these tests are about accounts that may also be used from the internet."""
    for n in names: portal.con.execute("UPDATE users SET access_mode = 'internet' WHERE username = ?", (n,))
    portal.con.commit()


def uid(portal, username): return portal.one("SELECT id FROM users WHERE username = ?", (username,))[0]


def settings(portal): return db.get_settings(portal.con, portal.db_path)


GENERIC = {"part": "email", "smtp_host": "smtp.example.com", "smtp_port": "587", "smtp_security": "starttls", "smtp_user": "portal@example.com",
           "smtp_password": "Generic-App-Secret-1", "smtp_from": "portal@example.com", "smtp_from_name": "Student Desk", "smtp_verify": "1", "parent_email": "", "portal_url": ""}


def set_generic(client, **over):
    return post(client, "/parent/settings", dict(GENERIC, **over), page="/parent/settings")


def make_admin2(portal, clients):
    """A second Admin, created by the super admin (god mode), who has changed the password they were given."""
    post(clients["god"], "/admin/users", {"act": "create", "role": "admin", "user_type": "admin", "name": "Admin Two", "username": "admin2", "password": "Second-Admin-Key-9x",
                                         "email": "a2@example.com", "description": "Helper", "_manual": "1"}, page="/admin/users")
    portal.con.execute("UPDATE users SET must_change_pw = 0, pending_activation = 0 WHERE username = 'admin2'"); portal.con.commit()
    c = portal.client(); c.login("admin2", "Second-Admin-Key-9x"); return c


# ============================================================================================== 1. persistent OneDrive and Google Drive errors
def test_onedrive_error_persists_scrubbed_until_dismissed_or_success(portal, clients, monkeypatch):
    a = clients["admin"]
    secret = "Sup3rS3cret-Value-99"
    def bad_http(method, url, data=None, headers=None):
        return 400, {"error": "invalid_client", "error_description": f"AADSTS7000215: Invalid client secret provided. client_secret={secret} Authorization: Bearer eyJhbGciOiJI.eyJzdWIiOiIxMjM0.c2lnbmF0dXJl"}
    monkeypatch.setattr(offsite, "_http", bad_http)
    post(a, "/admin/offsite/onedrive", {"act": "save", "client_id": "12345678-abcd-1234-abcd-1234567890ab", "tenant": "consumers"}, page="/admin/offsite")
    post(a, "/admin/offsite/onedrive", {"act": "connect"}, page="/admin/offsite")
    stored = settings(portal)["offsite_onedrive_last_error"]
    assert "AADSTS7000215" in stored and secret not in stored and "eyJzdWIi" not in stored and "Bearer eyJ" not in stored
    for _ in range(2):                                                    # survives redirects and reloads (it isn't a flash message)
        h = text(a.get("/admin/offsite"))
        panel = h.split('id="onedrive"')[1].split("</section>")[0]
        assert 'id="error-onedrive"' in panel and "AADSTS7000215" in panel and secret not in h
    assert 'id="error-onedrive"' not in text(a.get("/admin/offsite")).split('id="gdrive"')[1].split("</section>")[0]       # only in its own panel
    post(a, "/admin/offsite/onedrive/dismiss-error", {}, page="/admin/offsite")
    assert 'id="error-onedrive"' not in text(a.get("/admin/offsite")) and settings(portal)["offsite_onedrive_last_error"] == ""
    post(a, "/admin/offsite/onedrive", {"act": "connect"}, page="/admin/offsite")         # fails again ...
    assert 'id="error-onedrive"' in text(a.get("/admin/offsite"))
    def good_http(method, url, data=None, headers=None):
        if url.endswith("/devicecode"): return 200, {"device_code": "DEV", "user_code": "ABCD-1234", "verification_uri": "https://microsoft.com/devicelogin"}
        if url.endswith("/token"): return 200, {"refresh_token": "R1", "access_token": "A1"}
        return 204, {}
    monkeypatch.setattr(offsite, "_http", good_http)
    post(a, "/admin/offsite/onedrive", {"act": "connect"}, page="/admin/offsite"); post(a, "/admin/offsite/onedrive", {"act": "poll"}, page="/admin/offsite")
    assert settings(portal)["offsite_onedrive_last_error"] == "" and 'id="error-onedrive"' not in text(a.get("/admin/offsite"))      # ... until a sign-in works


def test_gdrive_error_persists_scrubbed_until_dismissed_or_success(portal, clients, monkeypatch):
    a = clients["admin"]; secret = "GSecretValue-ABCDEF-123"
    post(a, "/admin/offsite", {"act": "save", "gdrive_client_id": "123-abc.apps.googleusercontent.com", "gdrive_client_secret": secret, "gdrive_folder": "SD"}, page="/admin/offsite")
    def boom(cid): raise Problem("Google didn't accept the sign-in request.", f"invalid_client: The OAuth client was not found. client {cid} secret {secret} access_token=ya29.a0AfH6SMBx")
    monkeypatch.setattr(offsite, "device_start", boom)
    post(a, "/admin/offsite", {"act": "connect"}, page="/admin/offsite")
    for _ in range(2):
        h = text(a.get("/admin/offsite")); panel = h.split('id="gdrive"')[1].split("</section>")[0]
        assert 'id="error-gdrive"' in panel and "invalid_client" in panel and secret not in h and "ya29.a0AfH6SMBx" not in h
    assert secret not in settings(portal)["offsite_gdrive_last_error"]
    post(a, "/admin/offsite/gdrive/dismiss-error", {}, page="/admin/offsite")
    assert 'id="error-gdrive"' not in text(a.get("/admin/offsite"))
    post(a, "/admin/offsite", {"act": "connect"}, page="/admin/offsite"); assert 'id="error-gdrive"' in text(a.get("/admin/offsite"))
    monkeypatch.setattr(offsite, "device_start", lambda cid: {"device_code": "D", "user_code": "WXYZ", "verification_url": "https://google.com/device"})
    monkeypatch.setattr(offsite, "device_poll", lambda cid, sec, code: "refresh-token-1")
    post(a, "/admin/offsite", {"act": "connect"}, page="/admin/offsite"); post(a, "/admin/offsite", {"act": "poll"}, page="/admin/offsite")
    assert settings(portal)["offsite_gdrive_last_error"] == "" and 'id="error-gdrive"' not in text(a.get("/admin/offsite"))


def test_dismiss_needs_admin_and_token(portal, clients):
    assert clients["parent"].post("/admin/offsite/onedrive/dismiss-error", {"csrf": csrf_of(clients["parent"])}, follow=False).status_code in (302, 403)
    assert clients["admin"].post("/admin/offsite/onedrive/dismiss-error", {}, follow=False).status_code == 400          # no CSRF token


# ============================================================================================== 2 and 5. provider reset, status and dropdowns
def copies_options(h):
    m = re.search(r'<select name="copies".*?</select>', h, re.S); return re.findall(r'<option value="(\w+)"', m.group(0)) if m else []


def passphrases(portal, *dests):
    """38.0 (D38-15): every copy that leaves the laptop is encrypted, so a destination is only ready with its passphrase (set on the plan form)."""
    for x in dests: db.set_setting(portal.con, f"offsite_pass_{x}", "Family-Backup-Phrase-38", portal.db_path)
    portal.con.commit()


def configure_box(a):
    post(a, "/admin/offsite/box", {"client_id": "box-client-1", "client_secret": "Box-Secret-Value-1", "enterprise_id": "12345", "folder_id": "987654"}, page="/admin/offsite")


def configure_sftp(a):
    post(a, "/admin/offsite/remote", {"kind": "sftp", "host": "nas.local", "port": "22", "user": "backup", "password": "Remote-Pass-123", "folder": "/sd"}, page="/admin/offsite")


def test_disabling_box_purges_everything_and_removes_it_everywhere(portal, clients):
    a = clients["admin"]; passphrases(portal, "box"); configure_box(a)
    s = settings(portal); assert v36.is_provider_ready(s, "box") and "box" in copies_options(text(a.get("/admin/offsite")))
    assert portal.one("SELECT value FROM settings WHERE key = 'offsite_box_client_secret'")[0].startswith(("fernet:", "dpapi:", "plain:"))
    post(a, "/admin/offsite/plan", {"backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182"}, page="/admin/offsite")   # Box unticked
    keys = {r[0] for r in portal.q("SELECT key FROM settings WHERE key LIKE 'offsite_box_%'")}
    assert not keys & {"offsite_box_client_id", "offsite_box_client_secret", "offsite_box_enterprise_id", "offsite_box_folder_id"}
    s = settings(portal); assert not v36.is_provider_ready(s, "box") and s.get("offsite_on_box") == "0" and not s.get("offsite_box_client_secret")
    h = text(a.get("/admin/offsite"))
    assert "box" not in copies_options(h) and re.search(r'id="status-box".*?Not set up', h, re.S) and not re.search(r'id="status-box">\s*<p><span class="tag tag-done">Ready', h)
    r = post(a, "/admin/offsite/copies", {"dest": "box", "pick": "StudyDesk-offsite-20260101-000000.zip", "confirm": "1"}, page="/admin/offsite")
    assert r.status_code == 400 and "can't be used" in text(r)
    assert post(a, "/admin/offsite/test", {"dest": "box"}, page="/admin/offsite").status_code == 400
    assert "isn't switched on and set up" in text(a.get("/admin/offsite?copies=box"))


def test_removing_sftp_clears_secrets_even_with_empty_secret_preservation(portal, clients):
    a = clients["admin"]; passphrases(portal, "remote"); configure_sftp(a); assert v36.is_provider_ready(settings(portal), "remote")
    configure_sftp(a)                                                           # saving again with the password box filled keeps it working
    assert post(a, "/admin/offsite/remote/remove", {"confirm": "1"}, page="/admin/offsite").status_code == 302
    s = settings(portal)
    assert not s.get("offsite_remote_password") and not s.get("offsite_remote_host") and not v36.is_provider_ready(s, "remote")
    assert "remote" not in copies_options(text(a.get("/admin/offsite")))
    assert post(a, "/admin/offsite/copies", {"dest": "remote", "pick": "StudyDesk-offsite-20260101-000000.zip", "confirm": "1"}, page="/admin/offsite").status_code == 400
    assert post(a, "/admin/offsite/remote/remove", {}, page="/admin/offsite").status_code == 302          # without the confirmation tick nothing happens (and nothing breaks)


def test_dropdown_lists_only_ready_providers_with_placeholder(portal, clients):
    a = clients["admin"]
    h = text(a.get("/admin/offsite")); assert copies_options(h) == [] and "No off-site destination is switched on and set up" in h
    configure_box(a); configure_sftp(a)
    assert copies_options(text(a.get("/admin/offsite"))) == []                     # 38.0 (D38-15): not ready without a passphrase
    passphrases(portal, "box", "remote"); configure_box(a); configure_sftp(a)
    opts = copies_options(text(a.get("/admin/offsite"))); assert set(opts) == {"box", "remote"}
    assert 'value="" selected disabled>Choose a destination' in text(a.get("/admin/offsite")) or 'Choose a destination' in text(a.get("/admin/offsite"))
    portal.con.execute("UPDATE settings SET value = '0' WHERE key = 'offsite_on_remote'"); portal.con.commit()   # switched off from elsewhere: gone at once
    assert copies_options(text(a.get("/admin/offsite"))) == ["box"]


def test_is_provider_ready_needs_enabled_and_every_credential():
    full = {"offsite_on_box": "1", "offsite_box_client_id": "c", "offsite_box_client_secret": "s", "offsite_box_enterprise_id": "1", "offsite_box_folder_id": "2",
            "offsite_pass_box": "Family-Backup-Phrase-38"}
    assert v36.is_provider_ready(full, "box")
    assert not v36.is_provider_ready(dict(full, offsite_on_box="0"), "box")
    for k in ("offsite_box_client_id", "offsite_box_client_secret", "offsite_box_folder_id", "offsite_pass_box"): assert not v36.is_provider_ready(dict(full, **{k: ""}), "box")
    assert v36.is_provider_ready(dict(full, offsite_pass_box="", offsite_require_encryption="0"), "box")    # only when an admin switched the rule off
    assert not v36.is_provider_ready(full, "nope")


# ============================================================================================== 3. parent portal: Question bank tab and breadcrumbs
def test_question_bank_search_is_a_tab_with_breadcrumbs(portal, clients):
    p = clients["parent"]
    hc = p.get("/parent/content").get_data(as_text=True)
    header = hc.split('<header class="top">')[1].split("</header>")[0]
    assert "/parent/content/questions" not in header                                 # not in the top bar
    assert "Search and edit questions" not in hc                                    # the old standalone button is gone
    assert re.search(r'role="tab"[^>]*>Search question bank</a>', hc)               # but it's a tab of Question bank
    hs = p.get("/parent/content/questions").get_data(as_text=True)
    assert re.search(r'href="/parent/content/questions" role="tab" aria-selected="true" class="on" aria-current="page">Search question bank</a>', hs)
    crumbs = re.search(r'<nav class="breadcrumbs" aria-label="Breadcrumb"><ol>(.*?)</ol></nav>', hs, re.S).group(1)
    items = [re.sub(r"<[^>]+>", "", li).strip() for li in re.findall(r"<li[^>]*>(.*?)</li>", crumbs, re.S)]
    assert items == ["Parent portal", "Question bank", "Search question bank"] and '<li aria-current="page">Search question bank</li>' in crumbs
    qid = portal.one("SELECT id FROM questions LIMIT 1")[0]
    he = p.get(f"/parent/content/questions/{qid}/edit").get_data(as_text=True)
    items = [re.sub(r"<[^>]+>", "", li).strip() for li in re.findall(r"<li[^>]*>(.*?)</li>", he.split('class="breadcrumbs"')[1].split("</nav>")[0], re.S)]
    assert items == ["Parent portal", "Question bank", "Search question bank", "Edit question"] and re.search(r'aria-selected="true" class="on"[^>]*>Search question bank', he)
    nav = hs.split('<nav id="nav"')[1].split("</nav>")[0]
    assert re.search(r'class="on" aria-current="page">Question bank</a>', nav)        # the section stays highlighted


# ============================================================================================== 4 and 10. error log review and search; audit log search
def seed_weekly(portal, n, title="Weekly backup failed", kind="system", **kw):
    ids = []
    for i in range(n):
        ids.append(problems.record(portal.dir, kind, title, shown="Nobody saw it", technical=f"Traceback ...\nOSError: disk {i}", user="(scheduled)", area="OFFSITE", **kw))
    return ids


def flagged_now(portal):
    return problems.open_count(portal.dir, (timekeeper.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d"), portal.con)


def test_44_flagged_resolve_one_gives_43(portal, clients):
    a = clients["admin"]; base = flagged_now(portal)
    ids = seed_weekly(portal, 44); assert flagged_now(portal) == base + 44
    h = text(a.get("/admin/errors"))
    assert f"Review queue: {base + 44} open problems this week" in h
    r = post(a, f"/admin/errors/{ids[0]}/resolve", {"q": "Weekly"}, page="/admin/errors")
    assert r.status_code == 302 and "q=Weekly" in r.headers["Location"]                  # the filters come back
    assert flagged_now(portal) == base + 43
    row = portal.one("SELECT * FROM error_reviews WHERE entry_id = ?", (ids[0],))
    assert row["status"] == "resolved" and row["reviewed_by_user_id"] == uid(portal, "admin") and row["reviewed_at"]
    assert f"Review queue: {base + 43} open problems this week" in text(a.get("/admin/errors"))
    assert post(clients["auditor"], f"/admin/errors/{ids[1]}/resolve", {}, page="/account").status_code == 403   # auditors look, never resolve
    assert post(a, "/admin/errors/E20260101-000000-abcdef/resolve", {}, page="/admin/errors").status_code == 404


def test_resolve_all_needs_exact_count_and_resolves_only_matches(portal, clients):
    a = clients["admin"]
    batch = seed_weekly(portal, 5, title="Batch target alpha"); other = seed_weekly(portal, 3, title="Unrelated beta failure")
    r = post(a, "/admin/errors/resolve-all", {"q": "alpha"}, page="/admin/errors", follow=True)
    h = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", text(r))); assert "Resolve 5 entries?" in h and "exactly 5 error-log entries" in h, h[-600:]
    assert portal.one("SELECT COUNT(*) FROM error_reviews")[0] == 0                       # nothing yet: a confirmation first
    assert "list changed" in text(post(a, "/admin/errors/resolve-all", {"q": "alpha", "confirm": "1", "expected": "4"}, page="/admin/errors", follow=True))
    assert portal.one("SELECT COUNT(*) FROM error_reviews")[0] == 0
    r = post(a, "/admin/errors/resolve-all", {"q": "alpha", "confirm": "1", "expected": "5"}, page="/admin/errors")
    assert r.status_code == 302 and "q=alpha" in r.headers["Location"]
    done = {x["entry_id"]: x for x in portal.q("SELECT * FROM error_reviews")}
    assert set(done) == set(batch) and not set(other) & set(done)
    assert all(x["reviewed_by_user_id"] == uid(portal, "admin") and x["reviewed_at"] for x in done.values())
    aud = portal.app.config["AUDIT"].read(limit=200)
    summary = next(e for e in aud if e["action"] == "Resolved error-log entries in a batch")
    d = json.loads(summary["detail"]); assert d["count"] == 5 and d["actor_id"] == uid(portal, "admin") and d["scope"]["q"] == "alpha"


def test_resolve_all_defaults_to_review_queue(portal, clients):
    a = clients["admin"]; seed_weekly(portal, 2, title="Queue item"); seed_weekly(portal, 2, title="Typing mistake", kind="input")
    n = flagged_now(portal); h = text(post(a, "/admin/errors/resolve-all", {}, page="/admin/errors", follow=True))
    assert f"Resolve {n} entr" in h and "review queue" in h
    post(a, "/admin/errors/resolve-all", {"confirm": "1", "expected": str(n)}, page="/admin/errors")
    assert flagged_now(portal) == 0
    inputs = [e for e in problems.search(portal.dir, kinds=("input",), limit=100) if e["title"] == "Typing mistake"]
    assert inputs and not portal.q(f"SELECT 1 FROM error_reviews WHERE entry_id IN ({','.join('?' * len(inputs))})", [e["id"] for e in inputs])


SPECIAL = {"PCT": "MARKPCT 100% done", "UND": "MARKUND under_score here", "QUO": "MARKQUO O'Brien said \"hi\"", "BSL": "MARKBSL path C:\\temp\\x", "PLAIN": "MARKPLAIN nothing odd"}


def test_error_log_search_is_literal_and_safe(portal, clients):
    a = clients["admin"]
    for t in SPECIAL.values(): problems.record(portal.dir, "system", t, shown="x", technical="y")
    def found(q):
        h = a.get("/admin/errors", query_string={"q": q}).get_data(as_text=True)
        return {k for k in SPECIAL if f"MARK{k}" in h}
    assert found("%") == {"PCT"} and found("_") == {"UND"} and found("'") == {"QUO"} and found('"') == {"QUO"} and found("\\") == {"BSL"}
    assert found("markplain") == {"PLAIN"}                                                # case doesn't matter
    assert found("' OR 1=1 --") == set() and found("%' OR '1'='1") == set()               # can't widen the query
    assert a.get("/admin/errors", query_string={"q": "<script>alert(1)</script>"}).get_data(as_text=True).count("<script>alert(1)</script>") == 0
    h = a.get("/admin/errors", query_string={"q": "MARK", "status": "open"}).get_data(as_text=True)
    assert "Clear filters" in h and re.search(r'name="status".*?<option value="open" selected', h, re.S)


def test_error_log_pagination_and_csv_keep_filters(portal, clients):
    a = clients["admin"]; seed_weekly(portal, 120, title="Paged MARKPAGE item")
    h = a.get("/admin/errors", query_string={"q": "MARKPAGE"}).get_data(as_text=True)
    links = re.findall(r'<nav class="pagination".*?</nav>', h, re.S)[0]
    assert "q=MARKPAGE" in links and "page=2" in links
    h2 = a.get("/admin/errors", query_string={"q": "MARKPAGE", "page": "2"}).get_data(as_text=True); assert h2.count("Paged MARKPAGE item") >= 20
    csv = a.get("/admin/errors/download", query_string={"q": "MARKPAGE"}).get_data(as_text=True); assert csv.count("Paged MARKPAGE item") == 120
    resolve_form = re.search(r'action="/admin/errors/resolve-all".*?</form>', h, re.S).group(0)
    assert 'name="q" value="MARKPAGE"' in resolve_form                                    # Resolve all uses the same filters


def test_audit_log_search_is_literal_paged_and_clearable(portal, clients):
    a = clients["admin"]; AUD = portal.app.config["AUDIT"]
    for k, t in SPECIAL.items(): AUD.write(category="settings", action=t.replace("MARK", "AUD"), user="admin", detail="seeded")
    def found(q):
        h = a.get("/parent/audit", query_string={"q": q}).get_data(as_text=True); return {k for k in SPECIAL if f"AUD{k}" in h}
    assert found("%") == {"PCT"} and found("_") == {"UND"} and found("'") == {"QUO"} and found('"') == {"QUO"} and found("audplain") == {"PLAIN"}
    assert found("' OR 1=1 --") == set()
    for i in range(130): AUD.write(category="settings", action=f"AUDPAGE {i}", user="admin")
    h = a.get("/parent/audit", query_string={"q": "AUDPAGE"}).get_data(as_text=True)
    assert "130 entries match" in h and "Clear filters" in h and "q=AUDPAGE" in re.findall(r'<nav class="pagination".*?</nav>', h, re.S)[0]
    csv = a.get("/parent/audit/download", query_string={"q": "AUDPAGE", "format": "csv"}).get_data(as_text=True); assert csv.count("AUDPAGE") == 130


# ============================================================================================== 7. passwords can never be retrieved, not even in god mode
KNOWN = [R.PW_ADMIN, R.PW_PARENT, R.PW_STUDENT, "Other-Parent-2026", "Other-Child-2026x", "Gran-Views-2026x", "Audit-Pass-2026x"]


def test_passwords_are_one_way_hashes_never_plaintext(portal):
    for r in portal.q("SELECT username, pw_hash FROM users"):
        assert r["pw_hash"].startswith("pep1$scrypt:"), r["username"]
    raw = open(portal.db_path, "rb").read() + b"".join(open(os.path.join(portal.dir, f), "rb").read() for f in os.listdir(portal.dir) if f.endswith(("-wal", ".db")))
    for pw in KNOWN: assert pw.encode() not in raw


def test_god_mode_cannot_retrieve_passwords_or_hashes_anywhere(portal, clients):
    god = clients["god"]; hashes = [r[0] for r in portal.q("SELECT pw_hash FROM users")]
    bodies = []
    for rule in portal.app.url_map.iter_rules():
        if "GET" not in rule.methods or rule.arguments or rule.endpoint in ("static", "logout"): continue
        r = god.get(rule.rule, follow=False); bodies.append((rule.rule, r.get_data()))
    for fmt in ("csv", "zip"): bodies.append(("audit " + fmt, god.get("/parent/audit/download", query_string={"format": fmt}).get_data()))
    bodies.append(("errors csv", god.get("/admin/errors/download").get_data()))
    from studyportal import backup
    name = os.path.basename(backup.make_backup(portal.dir, "manual"))
    assert b"PK" != god.get(f"/parent/backups/{name}").get_data()[:2]                   # no readable download
    enc = post(god, f"/parent/backups/{name}", {"passphrase": "Long-Passphrase-1", "passphrase2": "Long-Passphrase-1"}, page=f"/parent/backups/{name}")
    assert enc.get_data()[:5] == offsite.MAGIC; bodies.append(("backup", enc.get_data()))
    for where, b in bodies:
        assert b"pep1$" not in b, where
        for h in hashes: assert h.encode() not in b, where
        for pw in KNOWN: assert pw.encode() not in b, where


def test_typed_passwords_never_reach_logs(portal, clients):
    import logging, io as _io
    buf = _io.StringIO(); handler = logging.StreamHandler(buf); portal.app.logger.addHandler(handler)
    s = clients["student"]
    post(s, "/password", {"current": "Wrong-Current-Pass-99", "new": "Brand-New-Secret-77", "confirm": "Brand-New-Secret-77"})
    app = portal.app
    app.view_functions["password"] = lambda: (_ for _ in ()).throw(RuntimeError("failed for password=Brand-New-Secret-77 and Wrong-Current-Pass-99"))
    post(s, "/password", {"current": "Wrong-Current-Pass-99", "new": "Brand-New-Secret-77", "confirm": "Brand-New-Secret-77", "temp_password": "Temp-Pass-Value-55"})
    logs = b""
    for root, _, files in os.walk(os.path.join(portal.dir, "logs")):
        for f in files: logs += open(os.path.join(root, f), "rb").read()
    for secret in (b"Brand-New-Secret-77", b"Wrong-Current-Pass-99", b"Temp-Pass-Value-55"):
        assert secret not in logs
    portal.app.logger.removeHandler(handler); out = buf.getvalue()
    assert "RuntimeError" in out and "Brand-New-Secret-77" not in out and "Wrong-Current-Pass-99" not in out and "Temp-Pass-Value-55" not in out


def test_random_password_is_never_shown_and_never_stored(portal, clients, mail, monkeypatch):
    # Version 37 deliberately replaced "a temporary password shown once" with "a random password nobody ever sees" (link and code by email instead).
    from studyportal import routes_v37
    monkeypatch.setattr(routes_v37, "random_password", lambda: "Random-Known-Value-For-Test-77")
    a = clients["admin"]; sid = portal.ids["student"]; set_generic(a)
    r = post(a, "/admin/users", {"act": "reset", "uid": sid, "temp": "1"}, page="/admin/users")
    assert r.status_code == 302                                                                 # no page that could show it: straight back
    h = text(a.get("/admin/users"))
    assert "A random password was set" in h and "Random-Known-Value-For-Test-77" not in h and "temporary password <code>" not in h
    cookie = "".join(c.value for c in a.c._cookies.values()) if hasattr(a.c, "_cookies") else ""
    import base64, zlib
    for part in re.findall(r"[A-Za-z0-9_-]{20,}", cookie):
        try: dec = zlib.decompress(base64.urlsafe_b64decode(part + "==")).decode()
        except Exception: continue
        assert "Random-Known-Value-For-Test-77" not in dec
    row = portal.one("SELECT pw_hash, must_change_pw, pw_random FROM users WHERE id = ?", (sid,))
    assert row["must_change_pw"] == 1 and row["pw_random"] == 1 and "Random-Known-Value-For-Test-77" not in row["pw_hash"]
    from studyportal import passwords
    assert passwords.check_password_hash(row["pw_hash"], "Random-Known-Value-For-Test-77", portal.dir)   # stored only as a hash of the random password
    assert wait(lambda: mail.to(portal.one("SELECT email FROM users WHERE id = ?", (sid,))[0]))
    assert all("Random-Known-Value-For-Test-77" not in m[4] for m in mail)


# ============================================================================================== email: generic config shared by every admin
def test_multi_admin_generic_config_and_operational_email_uses_it(portal, clients, mail):
    a1 = clients["admin"]; a2 = make_admin2(portal, clients)
    assert set_generic(a1).status_code == 302
    assert v36.is_generic_email_configured(settings(portal))
    raw = portal.one("SELECT value FROM settings WHERE key = 'smtp_password'")[0]; assert "Generic-App-Secret-1" not in raw
    set_generic(a2, smtp_host="smtp2.example.com", smtp_password="Generic-App-Secret-2")
    s = settings(portal); assert s["smtp_host"] == "smtp2.example.com" and s["smtp_password"] == "Generic-App-Secret-2"
    h = text(a2.get("/parent/settings")); assert "Generic-App-Secret" not in h
    aud = [e for e in portal.app.config["AUDIT"].read(limit=500) if e["action"] == "Changed the portal-wide (generic) email settings"]
    assert len(aud) >= 2 and all("Generic-App-Secret" not in e["detail"] for e in aud) and "app secret" in aud[0]["detail"] and "mail server" in aud[0]["detail"]
    assert {e["user"] for e in aud} >= {"admin", "admin2"}
    post(a1, "/settings/email", {"act": "save", "username": "admin.personal@example.com", "password": "Personal-Admin-Pw1", "host": "personal.example.com", "port": "587", "security": "starttls"}, page="/settings/email")
    anon = portal.client(); post(anon, "/forgot", {"who": "parent"}, page="/forgot")
    assert wait(lambda: mail.to("dad@example.com"))
    assert all(m[0] == "smtp2.example.com" for m in mail) and not any(h_ == "personal.example.com" for h_, _ in mail.connects)
    for who in ("parent", "student"): assert clients[who].get("/parent/settings", follow=False).status_code in (302, 403)


# ============================================================================================== email: strict peer-admin isolation, secret protection
def keep_old_mailbox(portal, user_id, address, secret):
    """A personal mailbox saved before 38.0. 38.0 no longer offers the page (D38-4) but keeps the stored row as it is."""
    portal.con.execute("INSERT OR REPLACE INTO user_mail(user_id, host, port, security, username, password, updated_at, set_by) VALUES (?, 'smtp.example.com', 587, 'starttls', ?, ?, ?, ?)",
                       (user_id, address, secure.protect(secret, portal.dir), db.now(), user_id))
    portal.con.commit()
    return tuple(portal.one("SELECT * FROM user_mail WHERE user_id = ?", (user_id,)))


MAILBOX_ACTS = (("save", {"username": "x@example.com", "host": "smtp.example.com", "port": "587", "security": "starttls"}),
                ("save", {"username": "x@example.com", "password": "Overwrite-1234", "host": "smtp.example.com", "port": "587", "security": "starttls"}),
                ("test", {}), ("remove", {}))


def test_admins_cannot_touch_another_admins_email_or_secret(portal, clients):
    # 38.0 (D38-4, V38-K7): personal mailboxes are no longer offered, so the page is "not found" for every account, its owner included.
    # A mailbox saved before 38.0 is kept exactly as it was: no admin can read, change, test or remove another admin's mailbox or secret.
    a1 = clients["admin"]; a2 = make_admin2(portal, clients); a2id = uid(portal, "admin2")
    before = keep_old_mailbox(portal, a2id, "a2.box@example.com", "Admin2-Mail-Secret")
    for c in (a1, a2):
        for url in (f"/settings/email?user={a2id}", "/settings/email"):
            r = c.get(url)
            assert r.status_code == 404 and "a2.box@example.com" not in text(r) and "Admin2-Mail-Secret" not in text(r)
            if c is a1: assert "Admin Two" not in text(r)                                       # admin2's own header shows their name
        for act, extra in MAILBOX_ACTS:
            assert post(c, "/settings/email", dict(extra, act=act, user=a2id)).status_code == 404
    assert tuple(portal.one("SELECT * FROM user_mail WHERE user_id = ?", (a2id,))) == before
    assert portal.client().get(f"/settings/email?user={a2id}", follow=False).status_code == 302          # signed out: to sign-in, as before


def test_admin_changes_parent_and_child_settings_but_never_their_secret(portal, clients):
    # 38.0 (D38-4, V38-K7): an admin can no longer change a parent's or child's personal mailbox at all, and its secret is never shown or replaced
    a = clients["admin"]
    for who in ("parent", "student"):
        tid = portal.ids[who]; c = clients[who]
        before = keep_old_mailbox(portal, tid, f"{who}.own@example.com", f"{who.title()}-Own-Secret-1")
        for body in ({"act": "save", "user": tid, "username": f"{who}.changed@example.com", "password": "", "host": "smtp.other.com", "port": "465", "security": "ssl", "from_name": "Changed"},
                     {"act": "save", "user": tid, "username": "z@example.com", "password": "Admin-Overwrite-1", "host": "smtp.other.com", "port": "465", "security": "ssl"},
                     {"act": "remove", "user": tid}):
            assert post(a, "/settings/email", body).status_code == 404 and post(c, "/settings/email", dict(body, user="")).status_code == 404
        assert tuple(portal.one("SELECT * FROM user_mail WHERE user_id = ?", (tid,))) == before                         # address and secret kept as they were
        page = text(a.get(f"/settings/email?user={tid}"))
        assert f"{who.title()}-Own-Secret-1" not in page and f"{who}.own@example.com" not in page and 'name="password"' not in page   # nothing to read, nowhere to type one


# ============================================================================================== email: parent and child scopes
def test_parent_scope_self_and_linked_child_only(portal, clients):
    # 38.0 (D38-4, V38-K7): the personal mailbox page is gone for parents too (nothing is saved). A parent's reach over a child's
    # settings is now the child's notifications page: their own linked child only, and a view-only relative can look but not change.
    p = clients["parent"]; kid = portal.ids["student"]
    ok = {"act": "save", "username": "p@example.com", "password": "Parent-Mail-Secret-1", "host": "smtp.example.com", "port": "587", "security": "starttls"}
    assert post(p, "/settings/email", ok).status_code == 404
    assert post(p, "/settings/email", dict(ok, user=kid, username="kid@example.com", password="Kid-Mail-Secret-1")).status_code == 404
    assert not portal.one("SELECT 1 FROM user_mail WHERE user_id IN (?, ?)", (portal.ids["parent"], kid))
    assert p.get(f"/account/notifications/child/{kid}").status_code == 200
    lock = {"act": "lock", "group": "student_marks"}
    for other in (portal.ids["student2"], portal.ids["parent2"], uid(portal, "admin")):
        assert p.get(f"/account/notifications/child/{other}").status_code == 403
        assert post(p, f"/account/notifications/child/{other}", lock).status_code == 403
    v = clients["viewer"]                                                                   # a view-only relative: can look, can't change
    assert v.get(f"/account/notifications/child/{kid}").status_code == 200
    assert post(v, f"/account/notifications/child/{kid}", lock).status_code == 403


def test_child_scope_and_parents_are_told_without_values(portal, clients, mail):
    # 38.0 (D38-4, V38-K7): a child can no longer save a personal mailbox, so nothing is stored and no "changed their email settings"
    # email goes out; a child still can't reach anyone else's page, and their parents' kept mailboxes are untouched.
    set_generic(clients["admin"])
    s = clients["student"]
    kept = {o: keep_old_mailbox(portal, o, f"kept{o}@example.com", f"Kept-Secret-{o}x") for o in (portal.ids["parent"], portal.ids["student2"])}
    r = post(s, "/settings/email", {"act": "save", "username": "kid.box@example.com", "password": "Kid-Own-Secret-22", "host": "smtp.example.com", "port": "587", "security": "starttls", "from_name": "Kid"})
    assert r.status_code == 404 and not portal.one("SELECT 1 FROM user_mail WHERE user_id = ?", (portal.ids["student"],))
    time.sleep(0.3)
    assert not [m for m in mail if "changed their email settings" in m[3]] and not [m for m in mail if "Kid-Own-Secret-22" in m[4] or "kid.box@example.com" in m[4]]
    for other in (portal.ids["student2"], portal.ids["parent"], uid(portal, "admin")):
        assert s.get(f"/settings/email?user={other}").status_code == 404
        assert post(s, "/settings/email", {"act": "save", "user": other, "username": "x@example.com", "host": "smtp.example.com", "port": "587", "security": "starttls"}).status_code == 404
        assert s.get(f"/account/notifications/child/{other}").status_code in (302, 403)                 # parents only
    for o, row in kept.items(): assert tuple(portal.one("SELECT * FROM user_mail WHERE user_id = ?", (o,))) == row


# ============================================================================================== email: no generic config means a clear message, never someone else's mailbox
def test_missing_generic_config_shows_contact_admin_even_if_admin_has_smtp(portal, clients, mail):
    post(clients["admin"], "/settings/email", {"act": "save", "username": "admin.box@example.com", "password": "Admin-Personal-1", "host": "smtp.personal.com", "port": "587", "security": "starttls"}, page="/settings/email")
    assert not v36.is_generic_email_configured(settings(portal))
    anon = portal.client()
    for url, data in (("/forgot", {"who": "parent"}), ("/login/code", {"act": "send", "who": "parent"}), ("/activate", {"who": "parent"})):
        assert v36.CONTACT_ADMIN in text(anon.get(url))
        r = post(anon, url, data, page="/login", follow=True); assert r.status_code == 200 and v36.CONTACT_ADMIN in text(r) and "Traceback" not in text(r), (url, r.status_code, re.sub(r"<[^>]+>", " ", text(r))[-500:])
    time.sleep(0.3); assert not mail and not mail.connects, (list(mail), mail.connects)


# ============================================================================================== activation and password lifecycle
def activation_link(mail, addr):
    assert wait(lambda: any("/activate/" in m[4] for m in mail.to(addr)))
    body = [m for m in mail.to(addr) if "/activate/" in m[4]][-1][4]
    return re.search(r"/activate/([A-Za-z0-9_-]+)", body).group(1), re.search(r"Type this code: (\d{6})", body).group(1)


def create(a, username, email, role="parent", pw="Given-Pass-Word-1"):
    return post(a, "/admin/users", {"act": "create", "role": role, "user_type": "guardian" if role == "parent" else "student", "name": username.title(), "username": username,
                                    "password": pw, "email": email, "description": "New", "must_change": "1", "_manual": "1"}, page="/admin/users")


def test_activation_with_generic_config(portal, clients, mail):
    a = clients["admin"]; set_generic(a); create(a, "newmum", "newmum@example.com")
    u = portal.one("SELECT * FROM users WHERE username = 'newmum'"); assert u["pending_activation"] == 1
    c = portal.client(); assert "isn't activated yet" in text(c.login("newmum", "Given-Pass-Word-1"))
    tok, code = activation_link(mail, "newmum@example.com")
    assert portal.one("SELECT COUNT(*) FROM one_time_tokens WHERE token_hash = ? OR code_hash = ?", (tok, code))[0] == 0      # only hashes are stored
    c = portal.client(); h = text(c.get(f"/activate/{tok}")); assert "Type the" in h
    wrong = "000000" if code != "000000" else "111111"
    assert "isn't right" in text(post(c, f"/activate/{tok}", {"act": "code", "code": wrong}, page=f"/activate/{tok}", follow=True))
    h = text(post(c, f"/activate/{tok}", {"act": "code", "code": code}, page=f"/activate/{tok}", follow=True))
    assert "choose your own password" in h and "Current password" not in h                # no default password asked for
    tokm = re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
    h = text(c.post(f"/activate/{tok}", {"csrf": tokm, "act": "password", "new": "My-Own-Choice-55", "confirm": "My-Own-Choice-55"}))
    assert "You're all set" in h
    assert "Overview" in text(portal.client().login("newmum", "My-Own-Choice-55")) or "Hello" in text(portal.client().login("newmum", "My-Own-Choice-55"))
    assert "already been used" in text(portal.client().get(f"/activate/{tok}"))             # reused link fails
    h = text(c.post(f"/activate/{tok}", {"csrf": tokm, "act": "password", "new": "Another-Choice-66", "confirm": "Another-Choice-66"}))
    assert "expired" in h and "Another-Choice-66" not in h                                    # the set-up step works once
    assert "isn't valid" in text(portal.client().get("/activate/not-a-real-token-at-all-123456"))


def test_activation_expired_and_too_many_wrong_codes(portal, clients, mail):
    a = clients["admin"]; set_generic(a); create(a, "late", "late@example.com"); create(a, "guess", "guess@example.com")
    tok, code = activation_link(mail, "late@example.com")
    portal.con.execute("UPDATE one_time_tokens SET expires_at = '2000-01-01 00:00:00' WHERE user_id = ?", (uid(portal, "late"),)); portal.con.commit()
    c = portal.client(); hx = text(c.get(f"/activate/{tok}")); assert "expired" in hx, re.sub(r"<[^>]+>", " ", hx)[-600:]
    tok2, code2 = activation_link(mail, "guess@example.com"); c = portal.client()
    for i in range(5): h = text(post(c, f"/activate/{tok2}", {"act": "code", "code": f"{(int(code2) + i + 1) % 1000000:06d}"}, page=f"/activate/{tok2}", follow=True))
    assert "Too many wrong codes" in h and "Too many wrong codes" in text(portal.client().get(f"/activate/{tok2}"))
    n = len([m for m in mail.to("guess@example.com") if "/activate/" in m[4]])
    post(a, f"/admin/users/{uid(portal, 'guess')}/activation", {}, page="/admin/users")       # a new email replaces the old one
    assert wait(lambda: len([m for m in mail.to("guess@example.com") if "/activate/" in m[4]]) > n)
    tok3, code3 = activation_link(mail, "guess@example.com"); assert tok3 != tok2
    assert "stopped working" in text(portal.client().get(f"/activate/{tok2}")) or "no longer works" in text(portal.client().get(f"/activate/{tok2}"))


def test_without_generic_config_first_login_forces_change_without_asking_again(portal, clients):
    # Version 37 deliberately changed this: right after signing in with the password they were given, they choose their own without typing it again.
    # Later (the sign-in is no longer fresh) the current password is still needed, as before.
    a = clients["admin"]; create(a, "kidnew", "kidnew@example.com", role="student", pw="Temp-Given-88")
    u = portal.one("SELECT * FROM users WHERE username = 'kidnew'"); assert u["must_change_pw"] == 1 and not u["pending_activation"]
    c = portal.client(); h = text(c.login("kidnew", "Temp-Given-88"))
    assert "Change password" in h and "Current password" not in h and "don't need to type it again" in h
    with c.c.session_transaction() as sess: sess["pw_proven"] = dict(sess["pw_proven"], t=time.time() - 3600)      # the sign-in is no longer fresh
    h = text(c.get("/password")); assert "Current password" in h
    assert "Type your current password" in text(post(c, "/password", {"current": "", "new": "Kid-Own-Pass-1", "confirm": "Kid-Own-Pass-1"}, page="/password", follow=True))
    assert "current password is wrong" in text(post(c, "/password", {"current": "Not-It-123", "new": "Kid-Own-Pass-1", "confirm": "Kid-Own-Pass-1"}, page="/password", follow=True))
    assert portal.one("SELECT must_change_pw FROM users WHERE username = 'kidnew'")[0] == 1
    c = portal.client(); c.login("kidnew", "Temp-Given-88")                                     # a fresh sign-in: no current password needed
    assert "Password changed" in text(post(c, "/password", {"new": "Kid-Own-Pass-1", "confirm": "Kid-Own-Pass-1"}, page="/password", follow=True))
    assert portal.one("SELECT must_change_pw FROM users WHERE username = 'kidnew'")[0] == 0


def test_logged_in_change_needs_current_password_even_after_email_code(portal, clients):
    s = clients["student"]
    for cur in ("", "Wrong-Current-1"):
        post(s, "/password", {"current": cur, "new": "New-Student-Pass-1", "confirm": "New-Student-Pass-1"}, page="/password")
        assert "Hello" in text(portal.client().login("student", R.PW_STUDENT))               # unchanged
    with s.c.session_transaction() as sess: sess["via_code"] = time.time()                    # signed in with an email code: still needs it
    post(s, "/password", {"current": "", "new": "New-Student-Pass-1", "confirm": "New-Student-Pass-1"}, page="/password")
    assert "Hello" in text(portal.client().login("student", R.PW_STUDENT))


def test_forgot_password_reset_and_neutral_answers(portal, clients, mail):
    set_generic(clients["admin"]); anon = portal.client()
    unknown = text(post(anon, "/forgot", {"who": "nobody-at-all"}, page="/forgot", follow=True))
    known = text(post(portal.client(), "/forgot", {"who": "parent"}, page="/forgot", follow=True))
    strip = lambda h: re.sub(r'name="csrf" value="[0-9a-f]+"', "", h)
    assert strip(unknown) == strip(known) and "If an account matches" in known
    assert wait(lambda: any("/reset/" in m[4] for m in mail.to("dad@example.com")))
    body = [m for m in mail.to("dad@example.com") if "/reset/" in m[4]][-1][4]
    tok = re.search(r"/reset/([A-Za-z0-9_-]+)", body).group(1); code = re.search(r"Type this code: (\d{6})", body).group(1)
    assert not mail.to("nobody-at-all")
    c = portal.client(); h = text(c.get(f"/reset/{tok}")); assert "don't need your old password" in h
    h = text(post(c, f"/reset/{tok}", {"code": code, "new": "Reset-By-Email-42", "confirm": "Reset-By-Email-42"}, page=f"/reset/{tok}", follow=True))
    assert "Password changed" in h
    assert "Overview" in text(portal.client().login("parent", "Reset-By-Email-42"))
    assert "don't match" in text(portal.client().login("parent", R.PW_PARENT)) or "can't be used" in text(portal.client().login("parent", R.PW_PARENT))
    assert "already been used" in text(portal.client().get(f"/reset/{tok}"))


# ============================================================================================== new: 2-step sign-in at home and away
def enable_totp(portal, username):
    sec = security.totp_secret(); portal.con.execute("UPDATE users SET totp_secret = ?, totp_enabled = 1 WHERE username = ?", (sec, username)); portal.con.commit(); return sec


def test_two_step_skipped_at_home_required_away(portal, clients):
    sec = enable_totp(portal, "parent"); internet_access(portal, "parent", "student")
    assert "Overview" in text(R.Client(portal.app, ip=HOME).login("parent", R.PW_PARENT))               # home: no code by default
    away = R.Client(portal.app, ip=PUBLIC); h = text(away.login("parent", R.PW_PARENT))
    assert "<h1>2-step sign-in</h1>" in h                                                                 # internet: code needed
    assert "Overview" in text(away.post("/login/2fa", {"csrf": away.csrf("/login/2fa"), "code": security.totp_code(sec)}))
    assert "outside the home" in text(R.Client(portal.app, ip=PUBLIC).login("student", R.PW_STUDENT))      # no 2-step: refused from the internet
    portal.con.execute("UPDATE users SET access_mode = 'home' WHERE username = 'parent'"); portal.con.commit()
    home_only = R.Client(portal.app, ip=R.PUBLIC2); home_only.login("parent", R.PW_PARENT)
    assert home_only.get("/account").request.path == "/login"                                            # 38.0: a home-only account isn't signed in from the internet at all


def test_admin_controls_two_step_at_home_per_user_and_for_everyone(portal, clients):
    enable_totp(portal, "parent"); enable_totp(portal, "student"); a = clients["admin"]; pid = portal.ids["parent"]
    post(a, f"/admin/users/{pid}/mfa-home", {"mfa_home": "ask"}, page="/admin/users")
    assert "<h1>2-step sign-in</h1>" in text(R.Client(portal.app, ip=HOME).login("parent", R.PW_PARENT))
    assert "Hello" in text(R.Client(portal.app, ip=HOME).login("student", R.PW_STUDENT))                  # others keep the default
    post(a, "/admin/users/mfa-home", {"policy": "ask", "everyone": "1"}, page="/admin/users")
    assert portal.one("SELECT mfa_home FROM users WHERE id = ?", (pid,))[0] is None
    assert "<h1>2-step sign-in</h1>" in text(R.Client(portal.app, ip=HOME).login("student", R.PW_STUDENT))
    post(a, f"/admin/users/{portal.ids['student']}/mfa-home", {"mfa_home": "skip"}, page="/admin/users")
    assert "Hello" in text(R.Client(portal.app, ip=HOME).login("student", R.PW_STUDENT))
    assert post(clients["parent"], f"/admin/users/{pid}/mfa-home", {"mfa_home": "skip"}).status_code in (302, 403)
    assert portal.one("SELECT mfa_home FROM users WHERE id = ?", (pid,))[0] is None                       # a parent couldn't change it
    assert post(a, f"/admin/users/{pid}/mfa-home", {"mfa_home": "evil"}, page="/admin/users").status_code == 400
    assert any(e["action"] == "Changed 2-step sign-in at home" for e in portal.app.config["AUDIT"].read(limit=300))


def test_forwarded_request_to_the_laptop_counts_as_internet(portal):
    enable_totp(portal, "parent"); internet_access(portal, "parent")
    c = R.Client(portal.app, ip="127.0.0.1"); c.c.environ_base["HTTP_X_FORWARDED_FOR"] = "203.0.113.9"      # every request, so the browser check is asked and answered
    h = text(c.login("parent", R.PW_PARENT))
    assert "<h1>2-step sign-in</h1>" in h
    assert v36.on_home_network("127.0.0.1", {}, {}) and not v36.on_home_network("127.0.0.1", {"X-Forwarded-For": "1.2.3.4"}, {})
    assert v36.on_home_network("192.168.1.5", {}, {}) and not v36.on_home_network("8.8.8.8", {}, {})


def test_two_step_for_email_code_sign_in_follows_the_same_rule(portal, clients, mail):
    set_generic(clients["admin"]); enable_totp(portal, "parent"); internet_access(portal, "parent")
    def code_login(ip):
        c = R.Client(portal.app, ip=ip); n = len(mail.to("dad@example.com"))
        post(c, "/login/code", {"act": "send", "who": "parent"}, page="/login/code", follow=True)
        assert wait(lambda: len(mail.to("dad@example.com")) > n)
        code = re.search(r"code is (\d{5})", mail.to("dad@example.com")[-1][4]).group(1)
        return text(post(c, "/login/code", {"act": "verify", "code": code}, page="/login/code", follow=True))
    assert "Overview" in code_login(HOME)
    portal.con.execute("DELETE FROM login_attempts"); portal.con.commit()
    assert "<h1>2-step sign-in</h1>" in code_login(PUBLIC)
