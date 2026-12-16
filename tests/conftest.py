"""Shared pytest fixtures for Student Desk.

Every test gets its own portal in pytest's tmp_path (a fresh SQLite database, data folder and keys), seeded with realistic settings, people in every
role, subjects, topics, questions, scheduled work of every kind, attempts in every state, answers and timing records. A live database is never touched.
Outbound services (email, ntfy and other web calls, SFTP through paramiko, the Box SDK) are replaced by fakes for every test, so nothing leaves the
machine and no external folder is changed."""
import os, sys, re, io, json, html, types, datetime

import pytest

HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.dirname(HERE)
if APP not in sys.path: sys.path.insert(0, APP)
os.environ.setdefault("STUDYDESK_NO_THREADS", "1")

import tests.run_all as R                     # the original check script's helpers (Client, setup_portal, mkuser): reused, not duplicated
from studyportal import db, recovery, timekeeper

PW = {"admin": R.PW_ADMIN, "parent": R.PW_PARENT, "student": R.PW_STUDENT}


def pytest_addoption(parser):
    try: parser.addoption("--browser", action="append", default=[], help="Browser(s) for the browser tests: chromium, firefox or webkit (pytest-playwright's option).")
    except ValueError: pass                       # pytest-playwright already provides --browser


def pytest_configure(config):
    config.addinivalue_line("markers", "browser: real-browser checks with Playwright")
    config.addinivalue_line("markers", "legacy: the original end-to-end check script")


# ---------------------------------------------------------------------------------------------- no network, ever
class Outbox(list):
    """Everything the portal tried to send: emails, web requests (ntfy, Telegram, cloud backups), SFTP connections."""
    def kinds(self, k): return [x for x in self if x[0] == k]


@pytest.fixture(autouse=True)
def no_network(monkeypatch, request):
    out = Outbox()
    if request.node.get_closest_marker("legacy"): return out          # the original script runs its own local fake mail and web servers; it never reaches the internet

    class FakeSMTP:
        def __init__(self, host="", port=0, *a, **k): out.append(("smtp-connect", host, port))
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self, *a, **k): return (250, b"ok")
        def starttls(self, *a, **k): return (220, b"ok")
        def login(self, *a, **k): return (235, b"ok")
        def send_message(self, msg, *a, **k): out.append(("email", msg.get("To", ""), msg.get("Subject", ""))); return {}
        def sendmail(self, frm, to, body, *a, **k): out.append(("email", to, "")); return {}
        def quit(self): return (221, b"bye")
        def close(self): pass
    import smtplib, urllib.request
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP); monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)

    class FakeResp(io.BytesIO):
        status = 200
        def getcode(self): return 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake_urlopen(req, *a, **k):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        out.append(("http", url))
        if url.startswith(("http://127.0.0.1", "http://localhost")): return real_urlopen(req, *a, **k)
        return FakeResp(b"{}")
    real_urlopen = urllib.request.urlopen
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    fake_paramiko = types.ModuleType("paramiko")                   # SFTP: a fake server that accepts and remembers files
    class _SFTP:
        def __init__(self): self.files = {}
        def put(self, local, remote, *a, **k): out.append(("sftp-put", remote)); self.files[remote] = True
        def putfo(self, fo, remote, *a, **k): out.append(("sftp-put", remote)); self.files[remote] = True
        def listdir(self, *a): return list(self.files)
        def listdir_attr(self, *a): return []
        def remove(self, p): self.files.pop(p, None)
        def chdir(self, *a): pass
        def mkdir(self, *a): pass
        def stat(self, *a): raise FileNotFoundError
        def close(self): pass
    class _Transport:
        def __init__(self, sock, *a, **k): out.append(("sftp-connect", str(sock)))
        def connect(self, *a, **k): pass
        def close(self): pass
    class _SSHClient:
        def set_missing_host_key_policy(self, *a): pass
        def load_system_host_keys(self, *a): pass
        def connect(self, host, *a, **k): out.append(("sftp-connect", host))
        def open_sftp(self): return _SFTP()
        def close(self): pass
    fake_paramiko.SSHClient = _SSHClient; fake_paramiko.Transport = _Transport; fake_paramiko.AutoAddPolicy = object; fake_paramiko.RejectPolicy = object
    fake_paramiko.SFTPClient = types.SimpleNamespace(from_transport=lambda t: _SFTP())
    fake_paramiko.SSHException = Exception; fake_paramiko.AuthenticationException = Exception
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)
    from studyportal import security as _sec, offsite as _off           # 38.0: the breached-password service and NAS name lookups are faked too
    monkeypatch.setattr(_sec, "HIBP_FETCH", lambda prefix: "")
    monkeypatch.setattr(_off, "RESOLVE", lambda *a, **k: (_ for _ in ()).throw(OSError("no lookups in tests")))
    fake_box = types.ModuleType("box_sdk_gen")                     # Box: refuses politely, so the portal's own error handling is exercised
    fake_box.__getattr__ = lambda name: (lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Box isn't reachable in tests")))
    fake_box.__file__ = None                                       # a real attribute, so tools that read every module's __file__ (Hypothesis) don't get a function
    monkeypatch.setitem(sys.modules, "box_sdk_gen", fake_box)
    return out


# ---------------------------------------------------------------------------------------------- an isolated, realistic portal per test
class Portal:
    def __init__(self, app, d):
        self.app, self.dir = app, d; self.db_path = os.path.join(d, "portal.db"); self.con = db.connect(self.db_path); self.ids = {}
    def q(self, sql, args=()): return self.con.execute(sql, args).fetchall()
    def one(self, sql, args=()): return self.con.execute(sql, args).fetchone()
    def client(self, role=None):
        c = R.Client(self.app)
        if role: c.login(role, PW[role])
        return c


def seed(p):
    """Realistic data on top of the first sign-in: a second family (for isolation checks), an auditor, a view-only relative,
    scheduled work of every kind, attempts in progress, handed in and evaluated, answers, marks, feedback, and active/idle time."""
    con, now = p.con, timekeeper.now()
    sid = p.one("SELECT id FROM users WHERE username = 'student'")[0]; pid = p.one("SELECT id FROM users WHERE username = 'parent'")[0]
    R.mkuser(con, p.dir, "parent2", "Other Parent", "parent", "Other-Parent-2026", "guardian")
    R.mkuser(con, p.dir, "student2", "Other Child", "student", "Other-Child-2026x", None, "Year 7")
    s2 = p.one("SELECT id FROM users WHERE username = 'student2'")[0]; p2 = p.one("SELECT id FROM users WHERE username = 'parent2'")[0]
    con.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (p2, s2, db.now()))
    R.mkuser(con, p.dir, "viewer", "Gran", "parent", "Gran-Views-2026x", "viewer")
    con.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES ((SELECT id FROM users WHERE username = 'viewer'), ?, ?)", (sid, db.now()))
    R.mkuser(con, p.dir, "auditor", "Auditor", "admin", "Audit-Pass-2026x", "auditor")
    kinds = {}
    for k in ("Practice Test", "Homework", "Activity"):
        kinds[k] = p.q("SELECT id, total_marks FROM assessments WHERE kind = ? AND generated = 0 AND active = 1 ORDER BY id LIMIT 3", (k,))
    def attempt(aid, student, status, days_ago, frac=0.6):
        w = (now - datetime.timedelta(days=days_ago)).isoformat(sep=" ", timespec="seconds")
        mx = p.one("SELECT total_marks FROM assessments WHERE id = ?", (aid,))[0] or 0
        t = con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, evaluated_at, status, max_score, time_spent, active_seconds, idle_seconds) "
                        "VALUES (?,?,1,?,?,?,?,?,?,?,?)", (aid, student, w, None if status == "in_progress" else w, w if status == "evaluated" else None, status, mx, 900, 700, 200)).lastrowid
        got = 0
        for i, q in enumerate(p.q("SELECT id, marks FROM questions WHERE assessment_id = ? ORDER BY pos", (aid,))):
            m = (q[1] if i % 3 else 0) if status == "evaluated" else None
            con.execute("INSERT INTO responses(attempt_id, question_id, answer, marks, feedback, time_spent, idle_seconds) VALUES (?,?,?,?,?,?,?)",
                        (t, q[0], "" if i == 4 else f"answer {i}", m, "Good start" if m is not None else None, 40 + 10 * i, 5 * i)); got += m or 0
        if status == "evaluated": con.execute("UPDATE attempts SET score = ?, eval_source = 'manual' WHERE id = ?", (got, t))
        return t
    p.ids.update(student=sid, parent=pid, student2=s2, parent2=p2)
    p.ids["evaluated"] = attempt(kinds["Practice Test"][0][0], sid, "evaluated", 6)
    p.ids["submitted"] = attempt(kinds["Homework"][0][0], sid, "submitted", 2)
    p.ids["in_progress"] = attempt(kinds["Activity"][0][0], sid, "in_progress", 0)
    p.ids["other_child_attempt"] = attempt(kinds["Homework"][1][0], s2, "submitted", 1)
    for k, mode in (("Homework", "practice"), ("Activity", "practice"), ("Practice Test", "exam")):
        con.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at, created_by) VALUES (?,?,?,?,?,?,?)",
                    (mode, sid, kinds[k][2][0], (timekeeper.today() + datetime.timedelta(days=3)).isoformat(), f"Seeded {k}", db.now(), pid))
    p.ids["assignment"] = p.one("SELECT id FROM assignments WHERE student_id = ? ORDER BY id DESC LIMIT 1", (sid,))[0]
    from studyportal import ids as IDS
    IDS.ensure(con, now.strftime("%Y%m%d")); con.commit()
    p.ids["assessment"] = kinds["Practice Test"][0][0]
    return p


@pytest.fixture
def portal(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "TMP", str(tmp_path))
    monkeypatch.setenv("STUDYDESK_DATA", str(tmp_path / "default"))
    app, d = R.new_portal("portal"); R.setup_portal(app)
    p = seed(Portal(app, d))
    yield p
    p.con.close()


@pytest.fixture
def clients(portal):
    """Signed-in test clients for every kind of user, plus a signed-out visitor and god mode (opened through the real recovery console)."""
    p = portal
    c = {"anon": p.client(), "student": p.client("student"), "parent": p.client("parent"), "admin": p.client("admin")}
    for name, (u, pw) in {"student2": ("student2", "Other-Child-2026x"), "parent2": ("parent2", "Other-Parent-2026"), "viewer": ("viewer", "Gran-Views-2026x"),
                          "auditor": ("auditor", "Audit-Pass-2026x")}.items():
        c[name] = p.client(); c[name].login(u, pw)
    secret = recovery.setup(p.dir, "keeper", "Recovery-Pass-2026!"); recovery.arm(p.dir, 15)
    g = p.client(); g.get(f"/{secret}"); g.post(f"/{secret}", {"csrf": g.csrf(f"/{secret}"), "username": "keeper", "password": "Recovery-Pass-2026!"})
    g.post(f"/{secret}", {"csrf": g.csrf(f"/{secret}"), "act": "god"}); c["god"] = g
    return c


def csrf_of(client, page="/account"):
    h = client.get(page).get_data(as_text=True); m = re.search(r'name="csrf" value="([0-9a-f]+)"', h)
    return m.group(1) if m else ""


def text(resp): return html.unescape(resp.get_data(as_text=True))
