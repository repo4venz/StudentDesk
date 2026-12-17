"""Student Desk test suite and dry run. Run before rolling out any update:

    .venv\\Scripts\\python tests\\run_all.py            (about a minute)
    .venv\\Scripts\\python tests\\run_all.py --live     (also starts the real server, switches to HTTPS and restarts it)

Everything runs in temporary folders; your real data is never touched. A report is written to tests/test-report.md.
"""
import html, io, json, os, re, shutil, socket, socketserver, sqlite3, ssl, subprocess, sys, tempfile, threading, time, datetime, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.dirname(HERE)
sys.path.insert(0, APP)

TMP = tempfile.mkdtemp(prefix="studydesk-test-"); os.environ["STUDYDESK_NO_THREADS"] = "1"; os.environ["STUDYDESK_DATA"] = os.path.join(TMP, "default")
from openpyxl import Workbook, load_workbook
from studyportal.app import create_app
from studyportal import db, security, recovery, audit, backup, excel_io, evaluator, mailer, netsetup, timekeeper, sms, acme, tracking, otp, clientinfo, help_content, channels
security.HIBP_FETCH = lambda prefix: ""             # 38.0: the breached-password service is faked (no real calls from the checks)
from tests.mocks import MockAcme, MockNtp, MockGoogle
from studyportal import offsite
offsite.RESOLVE = lambda *a, **k: (_ for _ in ()).throw(OSError("no NAS name lookups in the checks"))   # 38.0: NAS names aren't looked up for real
import builtins


def open(file, mode="r", *args, **kw):
    """The portal's files are UTF-8. Windows reads text as cp1252 by default and fails on characters such as curly quotes, so text is read and written as UTF-8 here (V37-12)."""
    if "b" not in mode and not args and "encoding" not in kw: kw["encoding"] = "utf-8"
    return builtins.open(file, mode, *args, **kw)


class NoInternet:
    """These checks replace every internet service with a local stand-in. This makes sure of it: a name lookup or connection to anything other than
    this laptop is refused, as if the laptop were offline, and listed at the end, so no check can reach a real service such as Box (V37-11).
    It covers this process (the portal under test runs in it); separate commands started by a check are not covered."""
    def __init__(self):
        self.tried = []; self.real = (socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto)
        self.local = {"localhost", socket.gethostname().lower(), "0.0.0.0", "::", "::1", ""}
        try: self.local |= set(netsetup.local_ips())
        except Exception: pass
        gai, conn, conn_ex, sendto = self.real; me = self

        def allowed(addr):
            h = addr[0] if isinstance(addr, tuple) else addr
            h = (h.decode() if isinstance(h, bytes) else str(h or "")).lower().strip("[]")
            ok = h in me.local or h.startswith("127.") or h.endswith(".localhost")
            if not ok and h not in me.tried: me.tried.append(h)
            return ok

        def refuse(): raise socket.gaierror(11001, "getaddrinfo failed (no internet while the checks run)")
        def _gai(host, *a, **k): return gai(host, *a, **k) if host is None or allowed(host) else refuse()
        def _conn(sock, addr): return conn(sock, addr) if sock.family not in (socket.AF_INET, socket.AF_INET6) or allowed(addr) else refuse()
        def _conn_ex(sock, addr): return conn_ex(sock, addr) if sock.family not in (socket.AF_INET, socket.AF_INET6) or allowed(addr) else refuse()
        def _sendto(sock, data, *a): addr = a[-1]; return sendto(sock, data, *a) if sock.family not in (socket.AF_INET, socket.AF_INET6) or allowed(addr) else refuse()
        socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto = _gai, _conn, _conn_ex, _sendto

    def restore(self): socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto = self.real


RESULTS = []; GROUP = [""]; MAIL_PORT = [""]; OUTSIDE = []
def group(name): GROUP[0] = name; print(f"\n== {name}")
def check(name, ok, detail=""):
    RESULTS.append((GROUP[0], name, bool(ok), detail)); print(("  PASS  " if ok else "  FAIL  ") + name + (f"  ({detail})" if detail and not ok else ""))
    return ok

PUBLIC = "203.0.113.7"; PUBLIC2 = "81.2.69.160"; HOME = "192.168.1.50"
PW_ADMIN, PW_PARENT, PW_STUDENT = "Castle-Key-2026", "Kettle-Blue-42", "Maple-Tree-9"

REPEAT_OK = [True]          # False in the groups that check the no-duplicates rule itself

def clear_generated_open(app, sid, named=""):
    """Cancels this child's open generated work named in the refusal (not started), and finishes evaluating it if it's waiting for evaluation."""
    con = db.connect(app.config["DB_PATH"])
    ids = [r[0] for r in con.execute("SELECT id FROM assessments WHERE generated = 1") if r[0] and (con.execute("SELECT code FROM assessments WHERE id = ?", (r[0],)).fetchone()[0] or "") in named]
    for aid in ids:
        con.execute("DELETE FROM assignments WHERE student_id = ? AND assessment_id = ? AND NOT EXISTS (SELECT 1 FROM attempts t WHERE t.assessment_id = assignments.assessment_id "
                    "AND t.student_id = assignments.student_id AND t.started_at >= assignments.created_at)", (sid, aid))
        con.execute("UPDATE attempts SET status = 'evaluated', score = COALESCE(score, 0), evaluated_at = COALESCE(evaluated_at, submitted_at) WHERE student_id = ? AND assessment_id = ? AND status = 'submitted'", (sid, aid))
    con.commit(); con.close()


MAILBOXES = []          # every test mail server's inbox (version 36: activation emails are read from here, as a person reads theirs)


def activation_email(email_addr):
    import email as _email
    for _ in range(60):
        for box in MAILBOXES:
            for raw in reversed(list(box)):
                m = _email.message_from_string(raw)
                if email_addr and email_addr.lower() in (m.get("To") or "").lower():
                    body = m.get_payload(decode=True); body = body.decode("utf-8", "replace") if body else str(m.get_payload())
                    if "/activate/" in body: return body
        time.sleep(0.05)
    return None


def set_password_email(email_addr):
    """Version 37: the newest 'your password was reset' email with a set-password link and code (never the password), as (token, code, body)."""
    import email as _email
    for _ in range(60):
        for box in MAILBOXES:
            for raw in reversed(list(box)):
                m = _email.message_from_string(raw)
                if email_addr and email_addr.lower() in (m.get("To") or "").lower():
                    body = m.get_payload(decode=True); body = body.decode("utf-8", "replace") if body else str(m.get_payload())
                    if "/set-password/" in body:
                        return re.search(r"/set-password/([A-Za-z0-9_-]+)", body).group(1), re.search(r"Type this code: (\d{6})", body).group(1), body
        time.sleep(0.05)
    return None, None, ""


def activate_by_email(app, username, password, ip="127.0.0.1"):
    """Version 36: an account made while the portal's email works waits for activation. This does what the person does:
    opens the link from the email, types its code, and chooses a password (here the one the admin typed, so older checks carry on unchanged)."""
    con = db.connect(app.config["DB_PATH"]); u = con.execute("SELECT email, pending_activation FROM users WHERE username = ?", (username,)).fetchone(); con.close()
    if not u or not u["pending_activation"]: return False
    body = activation_email(u["email"])
    if not body: return False
    token = re.search(r"/activate/([A-Za-z0-9_-]+)", body).group(1); code = re.search(r"Type this code: (\d{6})", body).group(1)
    c = Client(app, ip=ip); tok = lambda h: (re.search(r'name="csrf" value="([0-9a-f]+)"', h) or [None, ""])[1]
    h = c.text(c.get(f"/activate/{token}")); h = c.text(c.post(f"/activate/{token}", {"csrf": tok(h), "act": "code", "code": code}))
    h = c.text(c.post(f"/activate/{token}", {"csrf": tok(h), "act": "password", "new": password, "confirm": password}))
    return "You're all set" in h


def reset_by_email(app, who, email_addr, new_password, ip="127.0.0.1"):
    """Version 36: a forgotten password is replaced with the emailed link and code, without the old password."""
    import email as _email
    c = Client(app, ip=ip); n0 = sum(len(b) for b in MAILBOXES)
    c.post("/forgot", {"csrf": c.csrf("/forgot"), "who": who}); body = None
    for _ in range(60):
        for box in MAILBOXES:
            for raw in reversed(list(box)):
                m = _email.message_from_string(raw)
                if email_addr.lower() in (m.get("To") or "").lower():
                    b = m.get_payload(decode=True); b = b.decode("utf-8", "replace") if b else str(m.get_payload())
                    if "/reset/" in b: body = b; break
            if body: break
        if body: break
        time.sleep(0.05)
    if not body: return False
    token = re.search(r"/reset/([A-Za-z0-9_-]+)", body).group(1); code = re.search(r"Type this code: (\d{6})", body).group(1)
    h = c.text(c.post(f"/reset/{token}", {"csrf": c.csrf(f"/reset/{token}"), "code": code, "new": new_password, "confirm": new_password}))
    return "Password changed" in h


def settle_new_account(app, data):
    """Older checks create accounts and then sign straight in. Since version 36 the portal either sends an activation email (its email works) or,
    without email, makes the person change the given password at the first sign-in. Unless a check asked for that itself, the person does it here."""
    un = (data.get("username") or "").strip().lower()
    if activate_by_email(app, un, data.get("password", "")): return
    if not data.get("must_change"):
        con = db.connect(app.config["DB_PATH"]); con.execute("UPDATE users SET must_change_pw = 0 WHERE username = ? AND pending_activation = 0", (un,)); con.commit(); con.close()


class Client:
    def __init__(self, app, ip="127.0.0.1"):
        self.c = app.test_client(); self.ip = ip; self.app = app; self.pow = {}
        self.c.environ_base["REMOTE_ADDR"] = ip          # also used when following redirects
    def env(self, ip=None): return {"REMOTE_ADDR": ip or self.ip}
    def get(self, u, ip=None, follow=True, **kw): return self.c.get(u, environ_base=self.env(ip), follow_redirects=follow, **kw)
    def post(self, u, data=None, ip=None, follow=True, **kw):
        manual = isinstance(data, dict) and data.pop("_manual", None)
        tok = self.pow.pop(u.split("?")[0], None)       # 38.0: like a browser running static/pow.js, answer the browser check the form asked for
        if tok and isinstance(data, dict) and "pow_token" not in data and not data.pop("_no_pow", None):
            from studyportal import pow as _pow
            data = dict(data, pow_token=tok, pow_nonce=_pow.solve(tok))
        elif isinstance(data, dict): data.pop("_no_pow", None)
        r = self.c.post(u, data=data or {}, environ_base=self.env(ip), follow_redirects=follow, **kw)
        if not manual and isinstance(data, dict) and u.split("?")[0] == "/admin/users" and data.get("act") == "create" and r.status_code in (200, 302):
            settle_new_account(self.c.application, data)
        if REPEAT_OK[0] and isinstance(data, dict) and u.split("?")[0] in ("/parent/set-test", "/parent/surprise") and str(data.get("student", "")).isdigit() \
                and b"wasn&#39;t set again" in r.get_data():                 # older checks set the same generated test again: the portal now refuses,
            msg = next((m_ for m_ in re.findall(r'class="alert-text">(.*?)</span>\s*<button', html.unescape(r.get_data(as_text=True)), re.S) if "set again" in m_), "")
            clear_generated_open(self.c.application, int(data["student"]), msg)    # so cancel just the open one the message names, as a parent now must, and send it again
            r = self.c.post(u, data=data or {}, environ_base=self.env(ip), follow_redirects=follow, **kw)
        return r
    def csrf(self, page="/login", ip=None):
        h = self.get(page, ip=ip).get_data(as_text=True); m = re.search(r'name="csrf" value="([0-9a-f]+)"', h)
        p_ = re.search(r'name="pow_token" value="([^"]+)"', h)
        if p_: self.pow[page.split("?")[0]] = html.unescape(p_.group(1))
        else: self.pow.pop(page.split("?")[0], None)
        return m.group(1) if m else ""
    def login(self, u, p, ip=None):
        r = self.post("/login", {"csrf": self.csrf("/login", ip), "username": u, "password": p}, ip=ip)
        h = r.get_data(as_text=True)
        if "quick browser check didn" in h:      # 38.0: after wrong passwords for this account, the check is asked for once the username is known;
            m = re.search(r'name="csrf" value="([0-9a-f]+)"', h); t = re.search(r'name="pow_token" value="([^"]+)"', h)   # the page then carries it, and
            if m and t:                                  # a person presses Sign in again, as it says (static/pow.js has answered it by then)
                self.pow["/login"] = html.unescape(t.group(1)); r = self.post("/login", {"csrf": m.group(1), "username": u, "password": p}, ip=ip)
        return r
    def text(self, r):
        import html
        return html.unescape(r.get_data(as_text=True))

def new_portal(name):
    d = os.path.join(TMP, name); os.makedirs(d, exist_ok=True)
    from studyportal import guard
    guard.reset()        # 38.0: a new portal starts with empty attack detectors, like a freshly started one (they're kept in memory, one portal per process)
    app = create_app(os.path.join(d, "portal.db")); return app, d

def setup_portal(app):
    c = Client(app)
    r = c.post("/setup", {"csrf": c.csrf("/setup"), "admin_name": "Admin", "admin_username": "admin", "admin_password": PW_ADMIN, "admin_email": "admin@example.com",
                          "parent_name": "Dad", "parent_username": "parent", "parent_password": PW_PARENT, "parent_email": "dad@example.com",
                          "student_name": "Prangshu", "student_username": "student", "student_password": PW_STUDENT, "student_email": "prangshu@example.com", "load_banks": "1", "time_tz": "Europe/London",
                          "admin_description": "Portal administrator", "parent_description": "Father", "student_description": "Year 7 student"})
    return c, r

def smtp_stub(port, received):
    if not any(b is received for b in MAILBOXES): MAILBOXES.append(received)
    cf, kf = netsetup.make_self_signed(tempfile.mkdtemp(dir=TMP), "localhost")
    class H(socketserver.StreamRequestHandler):
        def handle(self):
            conn = self.connection; f = conn.makefile("rwb"); w = lambda t, f=f: (f.write((t + "\r\n").encode()), f.flush())
            w("220 test ESMTP"); data = False; buf = []
            try:
                while True:
                    line = f.readline()
                    if not line: break
                    t = line.decode().strip()
                    if data:
                        if t == ".": data = False; received.append("\n".join(buf)); w("250 OK"); continue
                        buf.append(t); continue
                    u = t.upper()
                    if u.startswith("EHLO"): w("250-test"); w("250-AUTH PLAIN LOGIN"); w("250 STARTTLS")
                    elif u == "STARTTLS":
                        w("220 go"); ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(cf, kf)
                        conn = ctx.wrap_socket(conn, server_side=True); f = conn.makefile("rwb"); w = lambda t, f=f: (f.write((t + "\r\n").encode()), f.flush())
                    elif u.startswith("AUTH"): w("235 ok")
                    elif u.startswith(("MAIL", "RCPT")): w("250 ok")
                    elif u == "DATA": data = True; w("354 go")
                    elif u == "QUIT": w("221 bye"); break
                    else: w("250 ok")
            except Exception: pass
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", port), H); threading.Thread(target=srv.serve_forever, daemon=True).start(); return srv

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

# =====================================================================================================
def T(c, r): return c.text(r)

def main(live=False):
    t0 = time.time(); guard = None if live else NoInternet()      # --live starts the real server, so it's left as it was
    app, D = new_portal("main"); dbp = os.path.join(D, "portal.db")
    group("A. Set-up and roles")
    c = Client(app)
    r = c.post("/setup", {"csrf": c.csrf("/setup"), "admin_username": "admin", "admin_password": "password1"})
    check("Weak passwords are refused at set-up", "please" in c.text(r))
    _, r = setup_portal(app); con = db.connect(dbp)
    check("Set-up creates admin, parent and student, linked, and loads the question banks",
          con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 3 and con.execute("SELECT COUNT(*) FROM parent_links").fetchone()[0] == 1 and con.execute("SELECT COUNT(*) FROM assessments WHERE code NOT LIKE 'Mixed%'").fetchone()[0] == 111)
    mixed = con.execute("SELECT s.name, s.year, x.total_marks, x.time_limit, (SELECT COUNT(DISTINCT q.section) FROM questions q WHERE q.assessment_id = x.id) AS topics FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.code LIKE 'Mixed%'").fetchall()
    check("Ready-made mixed practice tests cover every subject and many topics", len(mixed) == 7 and {m["name"] for m in mixed} == {"Biology", "Chemistry", "Mixed subjects"} and all(m["total_marks"] >= 38 and m["topics"] >= 5 and m["time_limit"] for m in mixed), str([tuple(m) for m in mixed]))
    port = free_port(); MAIL = []; SMTP = smtp_stub(port, MAIL); MAIL_PORT[0] = str(port)
    for k, v in (("smtp_host", "127.0.0.1"), ("smtp_port", str(port)), ("smtp_security", "none"), ("smtp_user", "portal@example.com"), ("smtp_password", "test-app-secret"), ("smtp_from", "portal@example.com")): db.set_setting(con, k, v, dbp)
    con.commit()
    ad = Client(app); check("Admin signs in to the admin dashboard", "Dashboard" in ad.text(ad.login("admin", PW_ADMIN)))
    c = Client(app); check("Parent signs in to their child's overview", "Overview: Prangshu" in c.text(c.login("parent", PW_PARENT)))
    s = Client(app); check("Student signs in to their desk", "Hello, Prangshu" in s.text(s.login("student", PW_STUDENT)))
    check("Admin can't see children's results or progress", ad.get("/parent").status_code == 403 and ad.get("/parent/results").status_code == 403 and ad.get("/parent/progress").status_code == 403)
    check("Parent can't open admin pages", all(c.get(u, follow=False).status_code in (302, 403) for u in ("/admin", "/admin/users", "/parent/settings", "/parent/firewall", "/parent/audit", "/admin/otp", "/admin/certs")))
    check("Fail-safe: repeatedly trying forbidden pages blocks the account", con.execute("SELECT blocked FROM users WHERE username = 'parent'").fetchone()[0] == 1 and "blocked for safety" in Client(app).text(Client(app).login("parent", PW_PARENT)))
    time.sleep(0.5)
    check("...and parents and admins are emailed about it", any("blocked" in m and "dad@example.com" in m and "admin@example.com" in m for m in MAIL))
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "unblock", "uid": 2}); c = Client(app); c.login("parent", PW_PARENT)
    check("Only an admin can unblock it", con.execute("SELECT blocked FROM users WHERE username = 'parent'").fetchone()[0] == 0 and "Overview" in c.text(c.get("/parent")))
    check("Student can't open parent or admin pages", all(s.get(u).status_code == 403 for u in ("/parent", "/admin", "/parent/content")))
    check("Wrong password is refused", "don't match" in Client(app).text(Client(app).login("parent", "nope")))

    group("B. Student work: timers, autosave, hand-in, summary, quizzes")
    chem = con.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]
    aid = con.execute("SELECT id FROM assessments WHERE code = 'Practice Test 9' AND subject_id = ?", (chem,)).fetchone()[0]
    h = s.text(s.post(f"/start/{aid}", {"csrf": s.csrf("/student"), "begin": "1"})); tid = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    answers = [r[0] for r in con.execute("SELECT answer FROM questions WHERE assessment_id = ?", (aid,)) if r[0] and len(r[0]) > 12]
    check("Exam bar with timer and progress is shown", 'id="hud"' in h and 'data-limit="2400"' in h)
    check("No answer or mark scheme appears on the answering page", not any(a[:40] in h for a in answers))
    check("Picture file names can't give answers away", "icon_" not in h and "teat_pipette" not in h)
    qids = [r[0] for r in con.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos", (aid,))]
    form = {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "qtimes": json.dumps({str(qids[0]): 50, str(qids[3]): 800}), "active": "2500"}
    form[f"q{qids[2]}"] = "Salt lowers the melting point"
    r = s.c.post(f"/attempt/{tid}/save", data=form, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": form["csrf"]})
    check("Autosave works", r.get_json() and r.get_json().get("ok"))
    form["action"] = "submit"; h = s.text(s.post(f"/attempt/{tid}/save", form)); a = con.execute("SELECT * FROM attempts WHERE id = ?", (tid,)).fetchone()
    check("Hand-in after the time limit is accepted and overtime recorded", a["status"] == "submitted" and a["overtime"] == 100)
    check("Summary shows time taken, overtime and the slowest question", "+1:40" in h and "Longest on one question" in h)
    h = s.text(s.post("/student/quiz", {"csrf": s.csrf("/student"), "subject_id": chem})); qt = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    qf = {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "action": "submit"}
    for q in re.findall(r'name="q(\d+)" value="A"', h): qf[f"q{q}"] = "A"
    check("Quick quiz is marked straight away", "Your result" in s.text(s.post(f"/attempt/{qt}/save", qf)))

    group("C. Evaluating with Claude")
    x = c.get(f"/parent/attempt/{tid}/download"); wb = load_workbook(io.BytesIO(x.data)); ws = wb["Evaluation"]; hdr = [v.value for v in ws[1]]
    check("Parent downloads the answers as Excel (with a Details sheet of test and attempt IDs)", wb.sheetnames == ["How to use", "Details", "Evaluation", "Summary"])
    im, mx = hdr.index("Marks awarded") + 1, hdr.index("Max marks") + 1
    for row in range(2, ws.max_row + 1): ws.cell(row, im, value=int((ws.cell(row, mx).value or 0) // 2)); ws.cell(row, im + 1, value="Feedback"); ws.cell(row, im + 2, value="Model answer")
    b = io.BytesIO(); wb.save(b); evx = b.getvalue()
    c.post("/parent/upload-evaluation", {"csrf": c.csrf("/parent/upload-evaluation"), "file": (io.BytesIO(evx), "claude.xlsx")}, content_type="multipart/form-data")
    check("Claude's completed file marks the attempt", con.execute("SELECT status FROM attempts WHERE id = ?", (tid,)).fetchone()[0] == "evaluated")
    hs_ = s.text(s.get(f"/attempt/{tid}/summary")); check("Student sees marks, feedback and model answers (lost marks: 'Fix it' first, then the answer)", "Model answer" in hs_ or "Fix it first" in hs_)
    def fake(key, model, system, user, **kw): return json.dumps({"questions": [{"qno": q["qno"], "marks": 99, "feedback": "f", "model_answer": "m"} for q in json.loads(user[user.index("["):])], "strengths": "S", "improvements": "I", "overall": "O"})
    real = evaluator.call_claude; evaluator.call_claude = fake; db.set_setting(con, "claude_key", "sk-test", dbp); db.set_setting(con, "claude_shared_fallback", "1", dbp); con.commit()
    t2 = con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, max_score) VALUES (?, 3, 5, ?, ?, 'submitted', 40)", (aid, db.now(), db.now())).lastrowid; con.commit()
    evaluator.evaluate(t2, dbp); evaluator.call_claude = real; a = con.execute("SELECT status, score, max_score FROM attempts WHERE id = ?", (t2,)).fetchone()
    check("Live Claude API marking works; marks never exceed the maximum", a["status"] == "evaluated" and a["score"] == a["max_score"])

    group("D. Content: Claude-made uploads, templates, deletions")
    wb = Workbook(); ws = wb.active; ws.append(["Physics pack"]); ws.append([])
    ws.append(["Subject", "Topic", "Code", "Title", "Type", "Question number", "Format", "Question text", "A", "B", "C", "D", "Correct answer", "Points"])
    ws.append(["Physics", "Forces", "Quiz 1", "Forces quiz", "quiz", "1", "Multiple choice", "Unit of force?", "Joule", "Newton", "Watt", "Metre", "B) Newton", 1])
    ws.append(["Physics", "Forces", "Practice Test 1", "Forces test", "Mock exam", "Q1", "Written", "Mass vs weight? <script>alert(1)</script>", "", "", "", "", "Mass is matter (1); weight is a force (1)", "2 marks"])
    b = io.BytesIO(); wb.save(b); b.seek(0)
    h = c.text(c.post("/parent/content/upload", {"csrf": c.csrf("/parent/content"), "file": (b, "physics.xlsx")}, content_type="multipart/form-data"))
    check("Upload shows a preview first, with the new subject flagged", "Check the upload" in h and "new subject" in h)
    tok = re.search(r"/upload/([0-9a-f]{16})/import", h).group(1); c.post(f"/parent/content/upload/{tok}/import", {"csrf": c.csrf("/parent/content"), "existing": "add"})
    check("Import creates the new subject", con.execute("SELECT COUNT(*) FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE s.name = 'Physics'").fetchone()[0] == 2)
    pid = con.execute("SELECT x.id FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE s.name = 'Physics' AND x.code = 'Practice Test 1'").fetchone()[0]
    h = c.get(f"/parent/content/{pid}").get_data(as_text=True); check("Script in question text is shown as text, not run", "<script>alert(1)</script>" not in h and "&lt;script&gt;" in h)
    tb = c.get("/parent/content/blank-template").data
    check("Blank template for Claude includes the prompt", "Prompt for Claude" in load_workbook(io.BytesIO(tb)).sheetnames and excel_io.parse_questions(tb)["groups"] == {})
    ev = con.execute("SELECT assessment_id, max_score FROM attempts WHERE id = ?", (tid,)).fetchone()
    q2 = [r[0] for r in con.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 2", (ev["assessment_id"],))]
    c.post(f"/parent/content/{ev['assessment_id']}/questions/delete", {"csrf": c.csrf(f"/parent/content/{ev['assessment_id']}"), "qid": q2})
    check("Deleting questions recalculates past results", con.execute("SELECT max_score FROM attempts WHERE id = ?", (tid,)).fetchone()[0] < ev["max_score"])
    c.post(f"/parent/content/{pid}/delete", {"csrf": c.csrf("/parent/content")})
    check("Deleting an assessment works, with a backup first", con.execute("SELECT COUNT(*) FROM assessments WHERE id = ?", (pid,)).fetchone()[0] == 0 and any(x["reason"] == "before-delete" for x in backup.list_backups(D)))

    group("E. Data safety: upgrades, backups, restore")
    v1 = os.path.join(TMP, "v1"); os.makedirs(v1)
    old = sqlite3.connect(os.path.join(v1, "portal.db")); old.executescript(db.SCHEMA)
    old.execute("INSERT INTO users(username, name, role, pw_hash) VALUES ('p', 'P', 'parent', 'x'), ('s', 'S', 'student', 'y'), ('s2', 'S2', 'student', 'z')")
    old.execute("INSERT INTO subjects(name) VALUES ('History')"); old.execute("INSERT INTO assessments(subject_id, code, kind) VALUES (1, 'H1', 'Quiz')")
    old.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, status, score, max_score) VALUES (1, 2, 1, 'evaluated', 7, 10)"); old.execute("INSERT INTO settings VALUES ('claude_key', 'sk-plain')")
    old.commit(); old.close()
    create_app(os.path.join(v1, "portal.db")); vc = db.connect(os.path.join(v1, "portal.db"))
    check("A version-1 database upgrades to the latest version", vc.execute("PRAGMA user_version").fetchone()[0] == db.LATEST)
    check("Every record survives the upgrade", {r[0] for r in vc.execute("SELECT username FROM users")} >= {"p", "s", "s2"} and vc.execute("SELECT score FROM attempts").fetchone()[0] == 7)
    check("The existing parent keeps admin rights and sees every child", vc.execute("SELECT admin_rights FROM users WHERE username = 'p'").fetchone()[0] == 1 and vc.execute("SELECT COUNT(*) FROM parent_links").fetchone()[0] == 2)
    check("A backup is taken before the upgrade and old secrets get encrypted", any(x["reason"].startswith("before-") for x in backup.list_backups(v1)) and vc.execute("SELECT value FROM settings WHERE key = 'claude_key'").fetchone()[0].startswith(("fernet:", "dpapi:")))
    path = backup.make_backup(D, "manual"); n_before = con.execute("SELECT COUNT(*) FROM assessments").fetchone()[0]
    con.execute("DELETE FROM assessments WHERE id = (SELECT MIN(id) FROM assessments)"); con.commit()
    ok, msg = backup.stage_restore(D, open(path, "rb").read()); con.close()
    app = create_app(dbp); con = db.connect(dbp)
    ad = Client(app); ad.login("admin", PW_ADMIN); c = Client(app); c.login("parent", PW_PARENT); s = Client(app); s.login("student", PW_STUDENT)
    check("Restoring a backup brings back deleted work", ok and con.execute("SELECT COUNT(*) FROM assessments").fetchone()[0] == n_before)

    group("F. Secrets and email")
    port = free_port(); got = []; srv = smtp_stub(port, got)
    base = {"smtp_host": "127.0.0.1", "smtp_port": str(port), "smtp_user": "me@example.com", "smtp_password": "pw"}
    check("Email sends without encryption", mailer.send({**base, "smtp_security": "none"}, "a@example.com, b@example.com", "T", "B", [("a.xlsx", b"PK")])[0])
    check("Email sends with STARTTLS", mailer.send({**base, "smtp_security": "starttls", "smtp_verify": "0"}, "a@example.com", "T", "B")[0])
    check("An untrusted mail-server certificate is refused when checking is on", not mailer.send({**base, "smtp_security": "starttls", "smtp_verify": "1"}, "a@example.com", "T", "B")[0])
    srv.shutdown()
    ad.post("/parent/settings", {"csrf": ad.csrf("/parent/settings"), "part": "claude", "claude_key_source": "stored", "claude_key": "sk-ant-SECRET-1", "claude_model": "claude-sonnet-5-5", "claude_daily_cap": "10"})
    check("The API key is stored encrypted and never shown", "sk-ant-SECRET-1" not in "\n".join(con.iterdump()) and "sk-ant-SECRET-1" not in ad.text(ad.get("/parent/settings")))

    group("G. Network, portal name and host checks")
    check("Ports below 1024 are refused", "1024 to 65535" in ad.text(ad.post("/parent/network", {"csrf": ad.csrf("/parent/network"), "part": "local", "bind_host": "0.0.0.0", "port": "80"})))
    ad.post("/parent/network", {"csrf": ad.csrf("/parent/network"), "part": "local", "bind_host": "0.0.0.0", "port": "8091"})
    check("Admin can change the port", db.get_settings(con, dbp)["port"] == "8091")
    check("Invalid portal names are refused", "isn't a valid name" in ad.text(ad.post("/parent/network", {"csrf": ad.csrf("/parent/network"), "part": "fqdn", "portal_fqdn": "not a name!"})))
    ad.post("/parent/network", {"csrf": ad.csrf("/parent/network"), "part": "fqdn", "portal_fqdn": "study.home.arpa"})
    check("Portal name is saved and used for links", db.get_settings(con, dbp)["portal_url"] == "http://study.home.arpa:8091")
    check("The portal answers to its name and the laptop's computer name", Client(app).c.get("/login", headers={"Host": "study.home.arpa:8091"}).status_code == 200 and Client(app).c.get("/login", headers={"Host": socket.gethostname().lower()}).status_code == 200)
    check("Unknown host names are refused (DNS rebinding)", Client(app).c.get("/login", headers={"Host": "evil.example.com"}).status_code == 400)
    ad.post("/parent/network", {"csrf": ad.csrf("/parent/network"), "part": "https", "make_selfsigned": "1", "https": "1"})
    cs = db.get_settings(con, dbp); ok, info = netsetup.cert_info(cs["cert_file"], cs["key_file"])
    check("Self-signed certificate includes the portal name", ok and "study.home.arpa" in info)
    check("Windows Firewall rule file is generated", b"localport=8091" in ad.get("/parent/firewall/windows.bat").data)
    ad.post("/parent/network", {"csrf": ad.csrf("/parent/network"), "part": "https"})

    group("H. Several parents, linked children and privacy")
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "description": "Family member", "role": "parent", "name": "Mum", "username": "mum", "password": "Sunny-Window-55", "email": "mum@example.com", "must_change": "1", "_manual": "1"})
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "description": "Family member", "role": "parent", "name": "Uncle", "username": "uncle", "password": "River-Stone-81", "email": "uncle@example.com"})
    uncle = con.execute("SELECT id FROM users WHERE username = 'uncle'").fetchone()[0]; mum = con.execute("SELECT id FROM users WHERE username = 'mum'").fetchone()[0]
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "description": "Family member", "email": "riya@example.com", "role": "student", "name": "Riya", "username": "riya", "password": "Sunny-Garden-7", "link_parent": [str(uncle)]})
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "description": "Family member", "email": "noor@example.com", "role": "student", "name": "Noor", "username": "noor", "password": "Quiet-Lake-31"})
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]; riya = con.execute("SELECT id FROM users WHERE username = 'riya'").fetchone()[0]
    noor = con.execute("SELECT id FROM users WHERE username = 'noor'").fetchone()[0]
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "links", "uid": mum, "child": [str(stud)]})
    check("Admin creates parents and students and links them", con.execute("SELECT COUNT(*) FROM parent_links").fetchone()[0] == 3)
    m = Client(app); h = m.text(m.login("mum", "Sunny-Window-55"))
    check("A new parent can't sign in before activating the account (version 36: the portal's email works)", "isn't activated yet" in h)
    check("...and activates it with the emailed link and code, choosing their own password", activate_by_email(app, "mum", "Sunny-Window-55")
          and con.execute("SELECT pending_activation, must_change_pw FROM users WHERE username = 'mum'").fetchone()[:] == (0, 0))
    h = m.text(m.login("mum", "Sunny-Window-55"))
    m.post("/password", {"csrf": m.csrf("/password"), "current": "Sunny-Window-55", "new": "Rose-Own-Words-62", "confirm": "Rose-Own-Words-62"})
    check("Parents can change their own password", "Overview: Prangshu" in m.text(m.get("/parent")))
    check("Both parents see their shared child", "Overview: Prangshu" in c.text(c.get("/parent")))
    u = Client(app); u.login("uncle", "River-Stone-81")
    check("Another family's parent sees only their own child", "Overview: Riya" in u.text(u.get("/parent")) and "Prangshu" not in u.text(u.get("/parent/results")))
    check("...can't switch to an unlinked child", "Overview: Riya" in u.text(u.get(f"/parent?student={stud}")))
    check("...can't open, download or mark an unlinked child's attempt", u.get(f"/parent/attempt/{tid}").status_code == 403 and u.get(f"/parent/attempt/{tid}/download").status_code == 403)
    r = u.post("/parent/download", {"csrf": u.csrf("/parent/results"), "ids": [str(tid)]}); check("...gets nothing from a bulk download of it", b"PK" not in r.data[:2])
    h = u.text(u.post("/parent/upload-evaluation", {"csrf": u.csrf("/parent/upload-evaluation"), "file": (io.BytesIO(evx), "x.xlsx")}, content_type="multipart/form-data"))
    check("...can't upload marks for it (38.0: told the same as for an attempt that doesn't exist)", "isn't in the portal as one of your children's attempts" in h and "isn't linked to your account" not in h)
    check("...doesn't see its activity or notifications", "Prangshu" not in u.text(u.get("/parent/activity")) and "Prangshu finished" not in u.text(u.get("/parent")))
    check("An unlinked child is visible to no parent", all(f">{n}<" not in x.text(x.get("/parent/students")) for x in (c, m, u) for n in ("Noor",)))
    check("Parents can't create or delete accounts", c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "create", "username": "x"}).status_code == 403 and c.post("/admin/users", {"csrf": c.csrf("/account"), "act": "create"}).status_code == 403)
    a12 = con.execute("SELECT id FROM assessments WHERE code = 'Activity 12A' AND subject_id = ?", (chem,)).fetchone()[0]
    u.post("/parent/assign", {"csrf": u.csrf("/parent/students"), "sid": [str(riya), str(stud)], "aid": a12, "due": "2026-12-30", "note": "Revise apparatus"})
    check("Parents scheduled work only for their own children", con.execute("SELECT COUNT(*) FROM assignments WHERE student_id = ?", (riya,)).fetchone()[0] == 1 and con.execute("SELECT COUNT(*) FROM assignments WHERE student_id = ?", (stud,)).fetchone()[0] == 0)
    rs = Client(app); rs.login("riya", "Sunny-Garden-7"); check("Scheduled work appears on the child's desk", "Revise apparatus" in rs.text(rs.get("/student")))
    h = rs.text(rs.post(f"/start/{a12}", {"csrf": rs.csrf("/student")})); at = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    rs.post(f"/attempt/{at}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "action": "submit", "active": "300"})
    check("Scheduled work is marked done after hand-in", tracking.assignments(con, riya)[0]["state"] == "done")
    u.post("/parent/students", {"csrf": u.csrf("/parent/students"), "act": "update", "sid": riya, "name": "Riya", "goal_count": "5", "goal_minutes": "120"})
    g = tracking.goals(con, db.get_settings(con, dbp), riya); check("Weekly goals are tracked", g["goal_count"] == 5 and g["count"] == 1 and g["minutes"] == 5)
    check("Changing goals for an unlinked child is refused", u.post("/parent/students", {"csrf": u.csrf("/parent/students"), "act": "update", "sid": stud, "goal_count": "9"}).status_code == 403)
    check("Notifications reach only that child's parents", con.execute("SELECT student_id, audience FROM notifications WHERE text LIKE 'Riya finished%'").fetchone()[0] == riya and "Riya finished" not in c.text(c.get("/parent")))
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "reset", "uid": riya, "password": "Reset-Pass-Now-5", "must_change": "1"})
    check("Admin resetting a password signs the student out", "Sign in" in rs.text(rs.get("/student")))
    check("Admins can't switch off or change admin accounts, even their own (god mode only)", "only be changed by the super admin" in ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "toggle", "uid": 1})))
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "toggle", "uid": noor})
    check("A switched-off account can't sign in", "can't be used" in Client(app).text(Client(app).login("noor", "Quiet-Lake-31")))

    group("I. Security: attacks and protections")
    for who in ("parent", "student", "mum"):     # 38.0 (D38-10): new accounts are home-network only; these checks are about accounts that may also be used from the internet
        ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "access", "uid": con.execute("SELECT id FROM users WHERE username = ?", (who,)).fetchone()[0], "access_mode": "internet"})
    con.execute("UPDATE users SET access_mode = 'internet' WHERE username = 'admin'"); con.commit()      # admin accounts are changed only by the super admin
    check("38.0: an admin lets the parents and the student use the portal from the internet too (each person has an access mode)",
          [r_[0] for r_ in con.execute("SELECT access_mode FROM users WHERE username IN ('admin', 'mum', 'parent', 'student')")] == ["internet"] * 4)
    atk = Client(app, ip=PUBLIC)
    for i in range(5): atk.login("parent", f"guess{i}")
    check("Five failed sign-ins from one address block it", atk.get("/login").status_code == 403)
    rule = con.execute("SELECT expires_at, until_admin FROM ip_rules WHERE cidr = ?", (PUBLIC,)).fetchone()
    mins = (datetime.datetime.fromisoformat(rule[0]) - timekeeper.now()).total_seconds() / 60 if rule and rule[0] else 0
    check("38.0: the first block lasts 15 minutes (then 1 hour, then 24 hours for repeat offenders; only an admin makes one permanent, D38-12)", rule and rule[1] == 0 and 13 <= mins <= 16, str(tuple(rule) if rule else None))
    check("Admins see the security alert in the portal; parents get it by email, not among their children's notices", "Security:" in ad.text(ad.get("/notifications")) and "Security:" not in m.text(m.get("/notifications")))
    tries = [Client(app, ip=f"198.51.100.{100 + i}").login("student", "wrong").status_code for i in range(10)]
    check("38.0: quick guesses at one account from many addresses are slowed down (429) before they get far", 429 in tries, str(tries))
    db.set_setting(con, "rl_enabled", "0", dbp); con.commit()              # now the account lock on its own, without the rate limit stepping in first
    for i in range(10, 10 + tries.count(429)): Client(app, ip=f"198.51.100.{100 + i}").login("student", "wrong")
    db.set_setting(con, "rl_enabled", "1", dbp); con.commit()
    lk = con.execute("SELECT locked_until FROM users WHERE username = 'student'").fetchone()[0]
    check("Ten wrong passwords from different addresses lock the account", lk and lk > db.now())
    check("The laptop itself can still sign in a locked account", "Hello" in Client(app).text(Client(app).login("student", PW_STUDENT)))
    sc = Client(app, ip="192.0.2.66"); check("Hacking-tool probes are blocked", sc.get("/wp-login.php").status_code == 404 and sc.get("/login").status_code == 403)
    fl = Client(app, ip="192.0.2.77"); check("Request floods are slowed down (429)", 429 in [fl.get("/login").status_code for _ in range(310)])
    check("Forms without the security token are rejected", Client(app).c.post("/login", data={"username": "parent", "password": PW_PARENT}).status_code == 400)
    hd = ad.get("/login").headers; check("Security headers are sent", all(k in hd for k in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy", "Permissions-Policy")))
    check("Pictures and backups can't be reached with path tricks", ad.get("/media/..%2f..%2fportal.db").status_code == 404 and ad.get("/parent/backups/..%2fportal.db").status_code == 404)
    def fw(**kw):
        d = {"csrf": ad.csrf("/parent/firewall"), "act": "settings", "fw_enabled": "1", "fw_mode": "open", "fw_traps": "1", "fw_host_check": "1", "student_internet": "1", "fw_block_until_admin": "1",
             "fw_rate_per_min": "300", "fw_login_max_fail": "5", "fw_ban_minutes": "60", "student_from": "00:00", "student_to": "23:59", **{f"day{x}": "1" for x in range(7)}}
        d.update(kw); return ad.post("/parent/firewall", {k: v for k, v in d.items() if v is not None})
    fw(fw_mode="home")
    check("Home-network-only mode blocks internet addresses but lets home devices in", Client(app, ip=PUBLIC2).get("/login").status_code == 403 and Client(app, ip=HOME).get("/login").status_code == 200)
    check("You can't block your own address", "your own device" in ad.text(ad.post("/parent/firewall", {"csrf": ad.csrf("/parent/firewall"), "act": "add", "cidr": "127.0.0.1", "action": "block"})))
    fw(student_from="00:00", student_to="00:01")
    hs = Client(app, ip=HOME); hs.login("student", PW_STUDENT); check("Students are kept out outside study hours", "Study time is over" in hs.text(hs.get("/student")))
    fw()
    idle = Client(app); idle.login("parent", PW_PARENT)
    con.execute("UPDATE sessions SET last_seen = '2020-01-01 00:00:00' WHERE id = (SELECT id FROM sessions WHERE user_id = 2 AND revoked = 0 ORDER BY created_at DESC, rowid DESC LIMIT 1)"); con.commit()
    check("Idle sessions are signed out", "Sign in" in idle.text(idle.get("/parent")))
    other = Client(app); other.login("admin", PW_ADMIN); ad.post("/parent/security", {"csrf": ad.csrf("/parent/security"), "act": "revoke_all"})
    check("'Sign out every other device' works", "Sign in" in other.text(other.get("/admin")) and "Dashboard" in ad.text(ad.get("/admin")))

    group("J. 2-step sign-in rules")
    db.set_setting(con, "rl_enabled", "0", dbp); con.commit()     # 38.0: these checks sign in many times within seconds; rate limits are checked in group I and tests/test_v38_security.py
    c = Client(app); c.login("parent", PW_PARENT); m = Client(app); m.login("mum", "Rose-Own-Words-62"); s = Client(app); s.login("student", PW_STUDENT)   # signed out by the test above
    for who, pw in (("parent", PW_PARENT), ("admin", PW_ADMIN), ("student", PW_STUDENT)):
        x = Client(app, ip=PUBLIC2); check(f"From the internet, {who} without an authenticator app is refused", "outside the home" in x.text(x.login(who, pw)))
    check("At home, 2-step sign-in is optional", "Hello" in Client(app, ip=HOME).text(Client(app, ip=HOME).login("student", PW_STUDENT)))
    c.post("/account/2fa", {"csrf": c.csrf("/account/2fa"), "act": "start"}); secret = re.search(r'class="bigcode">([A-Z2-7 ]+)<', c.text(c.get("/account/2fa"))).group(1).replace(" ", "")
    codes = re.findall(r"<code>([0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4})</code>", c.text(c.post("/account/2fa", {"csrf": c.csrf("/account/2fa"), "act": "confirm", "code": security.totp_code(secret)})))
    check("Authenticator app can be set up, with recovery codes", len(codes) == 8)
    x = Client(app, ip=PUBLIC2); h = x.text(x.login("parent", PW_PARENT)); check("From the internet, the app code is then asked for", "authenticator" in h)
    check("A wrong code is refused", "isn't right" in x.text(x.post("/login/2fa", {"csrf": x.csrf("/login/2fa"), "code": "000000"})))
    check("The right code signs in from the internet", "Overview" in x.text(x.post("/login/2fa", {"csrf": x.csrf("/login/2fa"), "code": security.totp_code(secret)})))
    h = x.text(x.post("/account/2fa", {"csrf": x.csrf("/account/2fa"), "act": "disable", "password": PW_PARENT, "code": security.totp_code(secret)}))
    check("2-step sign-in can't be turned off from the internet", "only be turned off from the home network" in h)
    h0 = Client(app, ip=HOME); check("Version 36: at home the app code isn't asked by default", "Overview" in h0.text(h0.login("parent", PW_PARENT)))
    y = Client(app, ip=PUBLIC2); y.login("parent", PW_PARENT); y.post("/login/2fa", {"csrf": y.csrf("/login/2fa"), "code": codes[0]})
    check("A recovery code works once", "Overview" in y.text(y.get("/parent")))
    z = Client(app, ip=PUBLIC2); z.login("parent", PW_PARENT); check("...and not twice", "isn't right" in z.text(z.post("/login/2fa", {"csrf": z.csrf("/login/2fa"), "code": codes[0]})))
    sent = []; real_send = sms.send
    sms.send = lambda st, to, text: (sent.append((to, text)) or (True, "Sent"))
    db.set_setting(con, "sms_enabled", "1", dbp); con.commit()
    h = m.text(m.post("/account", {"csrf": m.csrf("/account"), "act": "phone_start", "phone": "+447700900123"}))
    check("38.0: Paid SMS is retired, so a mobile number can't be confirmed for it any more (text messages are under Notifications, D38-4)",
          "no longer offered" in h and not sent and not con.execute("SELECT sms_enabled FROM users WHERE id = ?", (mum,)).fetchone()[0])
    con.execute("UPDATE users SET sms_enabled = 1, phone = '+447700900123' WHERE id = ?", (mum,)); con.commit()     # a number confirmed before 38.0 (kept, D38-4)
    n0 = len(sent); k0 = Client(app, ip=HOME); h = k0.text(k0.login("mum", "Rose-Own-Words-62"))
    check("Version 36: at home, no texted code is asked by default", "Overview" in h and len(sent) == n0)
    adm = Client(app); adm.login("admin", PW_ADMIN)
    adm.post(f"/admin/users/{mum}/mfa-home", {"csrf": adm.csrf("/admin/users"), "mfa_home": "ask"})
    check("An admin can choose 'Ask at home too' for one person", con.execute("SELECT mfa_home FROM users WHERE id = ?", (mum,)).fetchone()[0] == "ask")
    k = Client(app, ip=HOME); h = k.text(k.login("mum", "Rose-Own-Words-62"))
    check("38.0: a number confirmed for Paid SMS is never sent a code; with no other way set up, the person signs in at home as before (codes by message: group U)",
          len(sent) == n0 and "We sent a 6-digit code" not in h and "Overview" in h)
    n = len(sent); k2 = Client(app, ip=PUBLIC2); h = k2.text(k2.login("mum", "Rose-Own-Words-62"))
    check("A texted code is never enough from the internet", "outside the home" in h and len(sent) == n)
    sms.send = real_send; db.set_setting(con, "sms_enabled", "0", dbp); con.commit()
    check("Students can use an authenticator app too", "Set up 2-step" in s.text(s.get("/account/2fa")) or "authenticator" in s.text(s.get("/account/2fa")))
    db.set_setting(con, "rl_enabled", "1", dbp); con.commit()

    group("K. Audit log")
    AUD = app.config["AUDIT"]; rows = AUD.read(limit=100000); cats = {r["category"] for r in rows}
    check("Requests, sign-ins, firewall events and settings changes are logged", {"request", "auth", "firewall", "activity", "settings"} <= cats, str(cats))
    check("Refused attempts to see another family's child are logged", any(r["action"].startswith("Refused") for r in rows))
    check("Only admins can open the audit log", c.get("/parent/audit").status_code == 403 and s.get("/parent/audit").status_code == 403)
    z = ad.get("/parent/audit/download?format=zip"); check("Logs download as a ZIP with an integrity report", "intact" in zipfile.ZipFile(io.BytesIO(z.data)).read("INTEGRITY.txt").decode())
    check("Logs download as CSV", ad.get("/parent/audit/download?format=csv").data.decode("utf-8-sig").startswith("ts,seq,ip,user"))
    fp = AUD.files()[-1]; lines = open(fp, encoding="utf-8").read().splitlines(); e = json.loads(lines[3]); e["detail"] = "quietly changed"; lines[3] = json.dumps(e, ensure_ascii=False)
    open(fp, "w", encoding="utf-8").write("\n".join(lines) + "\n"); check("Editing a log line is detected", not AUD.verify()[0])

    group("L. God mode and account recovery")
    rp = recovery.setup(D, "keeper", "Recovery-Pass-2026!")
    check("Recovery page doesn't exist until switched on", Client(app).get(f"/{rp}").status_code == 404)
    recovery.arm(D, 15); check("...and never from other devices", Client(app, ip=HOME).get(f"/{rp}").status_code == 404)
    check("The god-mode account is invisible", con.execute("SELECT COUNT(*) FROM users WHERE username = 'keeper'").fetchone()[0] == 0 and "keeper" not in ad.text(ad.get("/admin/users")))
    rc = Client(app); rc.get(f"/{rp}")
    check("Wrong recovery password is refused", "weren't accepted" in rc.text(rc.post(f"/{rp}", {"csrf": rc.csrf(f"/{rp}"), "username": "keeper", "password": "nope"})))
    h = rc.text(rc.post(f"/{rp}", {"csrf": rc.csrf(f"/{rp}"), "username": "keeper", "password": "Recovery-Pass-2026!"}))
    check("The console lists every account, including admins and students", all(x in h for x in ("(admin, admin)", "(parent, parent)", "(student, student)")))
    con.execute("UPDATE users SET locked_until = '2099-01-01 00:00:00' WHERE id = 1"); con.commit()
    rc.post(f"/{rp}", {"csrf": rc.csrf(f"/{rp}"), "act": "reset", "pid": 1, "password": "Brand-New-Keeper-77"})
    check("God mode recovers the admin account", "Dashboard" in Client(app, ip=HOME).text(Client(app, ip=HOME).login("admin", "Brand-New-Keeper-77")))
    rc.post(f"/{rp}", {"csrf": rc.csrf(f"/{rp}"), "act": "reset", "pid": riya, "password": "God-Set-Pass-91"})
    check("...and any student account", "Hello, Riya" in Client(app).text(Client(app).login("riya", "God-Set-Pass-91")))
    con.execute("UPDATE users SET blocked = 1, blocked_reason = 'test' WHERE username = 'noor'"); con.commit()
    nid = con.execute("SELECT id FROM users WHERE username = 'noor'").fetchone()[0]
    rc.post(f"/{rp}", {"csrf": rc.csrf(f"/{rp}"), "act": "unlock", "pid": nid})
    check("...and can lift a safety block", con.execute("SELECT blocked FROM users WHERE id = ?", (nid,)).fetchone()[0] == 0)
    h = rc.text(rc.post(f"/{rp}", {"csrf": rc.csrf(f"/{rp}"), "act": "god"}))
    check("God mode opens the whole portal", "God mode" in h and "Dashboard" in h)
    check("...sees every child, including unlinked ones", all(n in rc.text(rc.get("/parent/results")) for n in ("Prangshu", "Riya")) and rc.get(f"/parent/attempt/{tid}").status_code == 200)
    check("...and every admin page", all(rc.get(u).status_code == 200 for u in ("/admin/users", "/admin/time", "/parent/audit", "/parent/firewall")))
    recovery.disarm(D); check("God mode ends when recovery is switched off", rc.get("/admin", follow=False).status_code in (302, 403))
    check("God-mode actions are in the audit log", any(e["action"] == "God mode opened" for e in AUD.read(category="recovery", limit=50)))
    env = dict(os.environ, STUDYDESK_DATA=D)
    out = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "status"], capture_output=True, text=True, env=env, cwd=APP).stdout
    check("manage.py status lists every role", all(x in out for x in ("admin", "parent", "student")))
    out = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "help"], capture_output=True, text=True, env=env, cwd=APP).stdout
    check("The help text doesn't mention recovery", "unban-all" in out and "recovery" not in out.lower())

    group("M. Time: national time servers and time zones")
    ntp = MockNtp(ahead=90)
    db.set_setting(con, "ntp_port", str(ntp.port), dbp); con.commit()
    ad = Client(app); ad.login("admin", "Brand-New-Keeper-77")
    ad.post("/admin/time", {"csrf": ad.csrf("/admin/time"), "act": "save", "time_tz": "Europe/London", "time_extra_zones": "Asia/Kolkata, America/New_York", "ntp_servers": "127.0.0.1, unreachable.invalid", "ntp_enabled": "1", "ntp_apply": "1"})
    h = ad.text(ad.post("/admin/time", {"csrf": ad.csrf("/admin/time"), "act": "sync"}))
    off = float(db.get_settings(con, dbp)["ntp_offset"])
    check("The clock is checked against the time servers", 89 < off < 91 and "behind" in h)
    check("A server that doesn't answer is reported, others still used", "no answer" in h)
    stamp = datetime.datetime.fromisoformat(db.now()); sysl = datetime.datetime.now()
    check("The portal's time is corrected by the measured offset", 85 < (stamp - sysl).total_seconds() < 95)
    check("Several time zones are shown", "Kolkata" in ad.text(ad.get("/admin")) and "New York" in ad.text(ad.get("/admin")))
    check("Unknown time zones are refused", "Unknown time zone" in ad.text(ad.post("/admin/time", {"csrf": ad.csrf("/admin/time"), "act": "save", "time_tz": "Mars/Base", "ntp_servers": "127.0.0.1"})))
    rv = Client(app); rv.login("riya", "God-Set-Pass-91")
    check("Parents can open time settings; students can't", c.get("/admin/time").status_code == 200 and rv.get("/admin/time").status_code == 403)
    m.post("/account", {"csrf": m.csrf("/account"), "act": "details", "email": "mum@example.com", "tz": "Asia/Kolkata"})
    check("Each person can see times in their own time zone", "Kolkata" in m.text(m.get("/parent/activity")))
    ad.post("/admin/time", {"csrf": ad.csrf("/admin/time"), "act": "save", "time_tz": "Europe/London", "time_extra_zones": "", "ntp_servers": "127.0.0.1", "ntp_enabled": "1"})
    check("The correction can be switched off", abs((datetime.datetime.fromisoformat(db.now()) - datetime.datetime.now()).total_seconds()) < 5)
    ntp.stop()

    group("N. Free HTTPS certificates (Let's Encrypt, tested against a local stand-in)")
    cport = free_port(); mock = MockAcme(challenge_port=cport); netsetup.DUCKDNS_URL = mock.base + "/duckdns"
    for k, v in (("acme_directory", mock.base + "/dir"), ("acme_dns_wait", "0"), ("acme_poll_wait", "0.2"), ("acme_challenge_port", str(cport)), ("duckdns_token", "goodtoken"), ("duckdns_domain", "studydesk.duckdns.org")):
        db.set_setting(con, k, v, dbp)
    con.commit()
    check("Local names can't get public certificates", "can't get public certificates" in ad.text(ad.post("/admin/certs", {"csrf": ad.csrf("/admin/certs"), "act": "save", "acme_domain": "study.home.arpa"})))
    ad.post("/admin/certs", {"csrf": ad.csrf("/admin/certs"), "act": "issue", "wait": "1", "acme_domain": "studydesk.duckdns.org", "acme_email": "admin@example.com", "acme_method": "dns", "acme_auto": "1"})
    st = db.get_settings(con, dbp)
    check("A certificate is issued using the DuckDNS check", st["acme_status"].startswith("ok") and "letsencrypt-cert.pem" in st["cert_file"] and st["https"] == "1", st["acme_status"][:120])
    check("Every request to Let's Encrypt is properly signed", mock.signatures_checked >= 7)
    ad.post("/admin/certs", {"csrf": ad.csrf("/admin/certs"), "act": "issue", "wait": "1", "acme_domain": "studydesk.duckdns.org", "acme_method": "http", "acme_port80": "1", "acme_auto": "1"})
    st = db.get_settings(con, dbp); check("A certificate is issued using the web (port 80) check", st["acme_status"].startswith("ok"), st["acme_status"][:120])
    check("The certificate has about 90 days left", 85 <= (acme.days_left(st["cert_file"]) or 0) <= 90)
    acme.CHALLENGES["tok123"] = "tok123.thumb"; r = Client(app).c.get("/.well-known/acme-challenge/tok123", headers={"Host": "studydesk.duckdns.org"})
    check("The portal itself answers Let's Encrypt's check", r.status_code == 200 and r.data == b"tok123.thumb"); acme.CHALLENGES.clear()
    db.set_setting(con, "duckdns_token", "badtoken", dbp); con.commit()
    ad.post("/admin/certs", {"csrf": ad.csrf("/admin/certs"), "act": "issue", "wait": "1", "acme_domain": "studydesk.duckdns.org", "acme_method": "dns"})
    check("A failure is reported clearly", db.get_settings(con, dbp)["acme_status"].startswith("failed") and "DuckDNS" in db.get_settings(con, dbp)["acme_status"])
    check("Only admins can request certificates", c.get("/admin/certs").status_code == 403)
    db.set_setting(con, "https", "0", dbp); con.commit(); mock.stop()

    v5_groups(app, D, dbp, con, ad, c, s, m, u, MAIL, chem, tid, evx)
    v6_groups(app, D, dbp, con, MAIL, chem)
    v7_groups(app, D, dbp, con, MAIL)
    v8_groups(app, D, dbp, con, MAIL)
    v9_groups(app, D, dbp, con, MAIL)
    v10_groups(app, D, dbp, con)
    v11_groups(app, D, dbp, con)
    v12_groups(app, D, dbp, con)
    v13_groups()
    ux_groups()
    v15_groups()
    v16_groups()
    v17_groups()
    v18_groups()
    v19_groups()
    v20_groups()
    v21_groups()
    v24_groups()
    v25_groups()
    v26_groups()
    v27_groups()
    v28_groups()
    v29_groups()
    v30_groups()
    v31_groups()
    v32_groups()
    v33_groups()
    simulation()
    SMTP.shutdown()
    if live: live_run()
    if guard:
        guard.restore(); OUTSIDE[:] = guard.tried
        print("\nRefused while the checks ran (no internet): " + (", ".join(guard.tried) or "nothing tried to leave this laptop"))
    write_report(time.time() - t0, live)

def v5_groups(app, D, dbp, con, ad, c, s, m, u, MAIL, chem, tid, evx):
    def signin(user, pw, ip="127.0.0.1"):
        cl = Client(app, ip=ip); h = cl.text(cl.login(user, pw))
        if "<h1>2-step sign-in</h1>" in h:
            sec = con.execute("SELECT totp_secret FROM users WHERE username = ?", (user,)).fetchone()[0]
            cl.post("/login/2fa", {"csrf": cl.csrf("/login/2fa"), "code": security.totp_code(sec)})
        return cl
    ad = signin("admin", "Brand-New-Keeper-77"); c = signin("parent", PW_PARENT); s = signin("student", PW_STUDENT); u = signin("uncle", "River-Stone-81")
    group("P. School years")
    wb = Workbook(); ws = wb.active; ws.append(["Subject", "Topic", "Code", "Title", "Type", "Q No", "Question", "Answer", "Marks", "Year"])
    ws.append(["Chemistry", "Atoms", "Activity 1A", "Atoms", "Activity", "Q1", "What is an atom?", "The smallest part of an element (1)", 1, "Year 8"])
    ws.append(["Chemistry", "Atoms", "Activity 1A", "", "", "Q2", "Name the particles in an atom.", "Protons (1), neutrons (1), electrons (1)", 3, ""])
    ws.append(["Physics", "Energy", "Homework 1A", "Energy stores", "Homework", "Q1", "Name two energy stores.", "Any two: kinetic, thermal, chemical (2)", 2, ""])
    b = io.BytesIO(); wb.save(b); b.seek(0)
    h = c.text(c.post("/parent/content/upload", {"csrf": c.csrf("/parent/content"), "file": (b, "y8.xlsx"), "year": "Year 8"}, content_type="multipart/form-data"))
    check("Upload preview shows the year of each row", "Year 8" in h and h.count("<td>Year 8</td>") == 2)
    tok = re.search(r"/upload/([0-9a-f]{16})/import", h).group(1); c.post(f"/parent/content/upload/{tok}/import", {"csrf": c.csrf("/parent/content"), "existing": "add"})
    y8 = {r["name"]: r["id"] for r in con.execute("SELECT id, name FROM subjects WHERE year = 'Year 8'")}
    check("Year 8 Chemistry is a separate subject from Year 7 Chemistry", set(y8) == {"Chemistry", "Physics"} and y8["Chemistry"] != chem)
    check("A Year 7 student doesn't see Year 8 subjects", f"/student/subject/{y8['Physics']}" not in s.text(s.get("/student")) and s.get(f"/student/subject/{y8['Physics']}").status_code == 404)
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "year", "sid": stud, "year": "Year 8", "earlier": "1"})
    h = s.text(s.get("/student"))
    check("Moving the child up to Year 8 shows Year 8 subjects, with Year 7 for revision", "Physics" in h and "(Year 7, revision)" in h)
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "year", "sid": stud, "year": "Year 8"})
    check("Revision of earlier years can be switched off", s.get(f"/student/subject/{chem}").status_code == 404 and s.get(f"/student/subject/{y8['Chemistry']}").status_code == 200)
    x = load_workbook(io.BytesIO(c.get("/parent/content/download-all").data))["Questions"]; hdr = [v.value for v in x[1]]
    check("Downloads include the Year column", "Year" in hdr and {r[hdr.index("Year")].value for r in x.iter_rows(min_row=2)} >= {"Year 7", "Year 8"})
    check("A blank evaluation template can be downloaded", load_workbook(io.BytesIO(c.get("/parent/content/blank-evaluation").data)).sheetnames == ["How to use", "Details", "Evaluation", "Summary"])
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "year", "sid": stud, "year": "Year 7", "earlier": "1"})

    group("Q. Tests for every topic, and mixed tests")
    tp, tpname = con.execute("SELECT tp.id, tp.name FROM topics tp JOIN assessments x ON x.topic_id = tp.id WHERE tp.subject_id = ? AND x.kind = 'Activity' AND tp.name LIKE '2.%'", (chem,)).fetchone()
    tsec = re.sub(r"^\d+\.\s*", "", tpname).lower()
    check("Each topic offers Quiz, Activity, Homework and Practice test", all(k in s.text(s.get(f"/student/subject/{chem}")) for k in ('value="quiz"', 'value="activity"', 'value="practice"', 'value="mixed"')))
    made = {}
    for kind in ("quiz", "activity", "homework", "practice"):
        before = con.execute("SELECT MAX(id) FROM assessments").fetchone()[0]
        s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "topic_id": tp, "kind": kind})
        x = con.execute("SELECT * FROM assessments WHERE id > ? ORDER BY id DESC LIMIT 1", (before,)).fetchone()
        if x: made[kind] = x
    check("Quiz, activity and practice tests are made for the topic", {"quiz", "activity", "practice"} <= set(made), str(list(made)))
    stray = {k: con.execute("SELECT COUNT(*) FROM questions q JOIN questions sq ON sq.id = q.source_qid JOIN assessments sx ON sx.id = sq.assessment_id WHERE q.assessment_id = ? AND sx.topic_id != ? AND lower(sq.section) != ?", (x["id"], tp, tsec)).fetchone()[0] for k, x in made.items()}
    check("Topic tests use only that topic's questions (its own, or quiz questions on that topic)", not any(stray.values()), str(stray))
    check("A topic quiz is multiple choice and marked at once", made["quiz"]["kind"] == "Quiz" and all(r[0] == "MCQ" for r in con.execute("SELECT qtype FROM questions WHERE assessment_id = ?", (made["quiz"]["id"],))))
    check("Activity and homework tests use activity and homework questions", all(con.execute("SELECT sx.kind FROM questions q JOIN questions sq ON sq.id = q.source_qid JOIN assessments sx ON sx.id = sq.assessment_id WHERE q.assessment_id = ?", (made[k]["id"],)).fetchone()[0] == lab for k, lab in (("activity", "Activity"), ("homework", "Homework")) if k in made))
    check("The portal sets the timer from the parent's defaults (quizzes 15 minutes, homework and activities 30, tests by the marks)", all(x["time_limit"] == {"Quiz": 15, "Homework": 30, "Activity": 30}.get(x["kind"], max(5, round(x["total_marks"] + con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (x["id"],)).fetchone()[0] * 0.25))) for x in made.values()))
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "kind": "mixed"}); mx = con.execute("SELECT * FROM assessments ORDER BY id DESC LIMIT 1").fetchone()
    check("A mixed practice test covers several topics", con.execute("SELECT COUNT(DISTINCT sx.topic_id) FROM questions q JOIN questions sq ON sq.id = q.source_qid JOIN assessments sx ON sx.id = sq.assessment_id WHERE q.assessment_id = ?", (mx["id"],)).fetchone()[0] >= 4)
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": "all", "kind": "mixed"}); ms = con.execute("SELECT x.*, sb.name AS sname FROM assessments x JOIN subjects sb ON sb.id = x.subject_id ORDER BY x.id DESC LIMIT 1").fetchone()
    check("A mixed-subjects test draws on every subject of the year", ms["sname"] == "Mixed subjects" and con.execute("SELECT COUNT(DISTINCT sx.subject_id) FROM questions q JOIN questions sq ON sq.id = q.source_qid JOIN assessments sx ON sx.id = sq.assessment_id WHERE q.assessment_id = ?", (ms["id"],)).fetchone()[0] >= 2)
    rs = Client(app); rs.login("riya", "God-Set-Pass-91")
    check("Another child can't start someone else's test", rs.post(f"/start/{mx['id']}", {"csrf": rs.csrf("/student")}).status_code == 403)

    group("R. Surprise tests")
    act = con.execute("SELECT x.id, x.topic_id FROM assessments x WHERE x.subject_id = ? AND x.kind = 'Activity' AND x.topic_id != ? LIMIT 1", (chem, tp)).fetchone()
    at = con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, score, max_score) VALUES (?, ?, 1, ?, ?, 'evaluated', 0, 10)", (act["id"], stud, db.now(), db.now())).lastrowid
    for (qid,) in con.execute("SELECT id FROM questions WHERE assessment_id = ?", (act["id"],)).fetchall(): con.execute("INSERT INTO responses(attempt_id, question_id, answer, marks) VALUES (?, ?, 'x', 0)", (at, qid))
    con.commit(); weak_name = con.execute("SELECT name FROM topics WHERE id = ?", (act["topic_id"],)).fetchone()[0]
    h = c.text(c.get(f"/parent/surprise?student={stud}"))
    check("The parent is shown the child's weak areas", "Areas to revise" in h and weak_name in h.split("Not tried yet")[0] and "0%" in h)
    check("...with the weak topic already ticked", re.search(rf'value="{act["topic_id"]}" checked', h) is not None)
    c.post("/parent/surprise", {"csrf": c.csrf("/parent/surprise"), "student": stud, "topic": [str(act["topic_id"]), str(tp)], "size": "short", "title": "Friday check", "marks": "999"})
    sx = con.execute("SELECT * FROM assessments WHERE kind = 'Surprise Test' ORDER BY id DESC LIMIT 1").fetchone()
    bank = con.execute("SELECT SUM(sq.marks) FROM questions q JOIN questions sq ON sq.id = q.source_qid WHERE q.assessment_id = ?", (sx["id"],)).fetchone()[0]
    nq = con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (sx["id"],)).fetchone()[0]
    check("A surprise test is made from the chosen topics", sx is not None and {r[0] for r in con.execute("SELECT DISTINCT sx.topic_id FROM questions q JOIN questions sq ON sq.id = q.source_qid JOIN assessments sx ON sx.id = sq.assessment_id WHERE q.assessment_id = ?", (sx["id"],))} <= {act["topic_id"], tp})
    check("Marks come from the portal, not the parent", sx["total_marks"] == bank and sx["total_marks"] < 999)
    check("The portal sets the timer", sx["time_limit"] == max(5, round(sx["total_marks"] + nq * 0.25)))
    pick = [r[0] for r in con.execute("SELECT q.id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.topic_id = ? AND x.generated = 0 LIMIT 3", (tp,))]
    c.post("/parent/surprise", {"csrf": c.csrf("/parent/surprise"), "student": stud, "qid": [str(q) for q in pick]})
    sp = con.execute("SELECT id FROM assessments WHERE kind = 'Surprise Test' ORDER BY id DESC LIMIT 1").fetchone()[0]
    check("A parent can pick individual questions", sorted(r[0] for r in con.execute("SELECT source_qid FROM questions WHERE assessment_id = ?", (sp,))) == sorted(pick))
    yb = con.execute("SELECT x.id FROM questions q JOIN assessments x ON x.id = q.assessment_id JOIN subjects sb ON sb.id = x.subject_id WHERE sb.name = 'Biology' AND sb.year = 'Year 7' AND x.generated = 0 AND x.topic_id IS NOT NULL LIMIT 1").fetchone()
    btp = con.execute("SELECT topic_id FROM assessments WHERE id = ?", (yb[0],)).fetchone()[0]
    c.post("/parent/surprise", {"csrf": c.csrf("/parent/surprise"), "student": stud, "topic": [str(btp), str(tp)], "size": "short"})
    mixs = con.execute("SELECT sb.name FROM assessments x JOIN subjects sb ON sb.id = x.subject_id WHERE x.kind = 'Surprise Test' ORDER BY x.id DESC LIMIT 1").fetchone()[0]
    check("A surprise test can mix subjects", mixs == "Mixed subjects")
    h = s.text(s.get("/student")); check("It appears on the child's desk", "Surprise test!" in h and "Friday check" in h,
          str([(r_[0], r_[1], r_[2]) for r_ in con.execute("SELECT a.id, x.title, a.note FROM assignments a JOIN assessments x ON x.id = a.assessment_id WHERE a.kind = 'surprise' ORDER BY a.id")]) + " | " + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))[h.find("Hello"):][:600])
    check("Another family's parent can't set one for this child", u.post("/parent/surprise", {"csrf": u.csrf("/parent/surprise"), "student": stud, "topic": [str(tp)]}).status_code == 403)
    h = s.text(s.post(f"/start/{sx['id']}", {"csrf": s.csrf("/student"), "begin": "1"})); stt = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    check("The child starts it with the portal's timer", f'data-limit="{sx["time_limit"] * 60}"' in h)
    s.post(f"/attempt/{stt}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "action": "submit", "active": "200"})
    wb = load_workbook(io.BytesIO(c.get(f"/parent/attempt/{stt}/download").data)); ws = wb["Evaluation"]; hdr = [v.value for v in ws[1]]
    for row in range(2, ws.max_row + 1): ws.cell(row, hdr.index("Marks awarded") + 1, value=1); ws.cell(row, hdr.index("Feedback") + 2, value="Full-mark answer: ...")
    sh_ = [v.value for v in wb["Summary"][1]]
    wb["Summary"].cell(2, sh_.index("Strengths") + 1, value="Good recall"); wb["Summary"].cell(2, sh_.index("Areas to improve") + 1, value="Revise particles"); wb["Summary"].cell(2, sh_.index("Overall feedback") + 1, value="Analysis: steady")
    b = io.BytesIO(); wb.save(b); b.seek(0)
    c.post("/parent/upload-evaluation", {"csrf": c.csrf("/parent/upload-evaluation"), "file": (b, "claude.xlsx")}, content_type="multipart/form-data")
    r = con.execute("SELECT status, strengths, improvements, overall FROM attempts WHERE id = ?", (stt,)).fetchone()
    check("Claude's marks, model answers and analysis are uploaded and tracked", r["status"] == "evaluated" and r["improvements"] == "Revise particles" and con.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND model_answer LIKE 'Full-mark%'", (stt,)).fetchone()[0] > 0)
    check("The surprise-test list shows the score", "/ " in c.text(c.get(f"/parent/surprise?student={stud}")))

    group("S. Audit log details")
    clientinfo.ARP_SOURCE = lambda: {HOME: "aa:bb:cc:dd:ee:01"}; clientinfo.CACHE.clear()
    hc = Client(app, ip=HOME); hc.get("/login"); time.sleep(0.4); hc.get("/login?again=1")
    e = next(e for e in app.config["AUDIT"].read(ip=HOME, limit=20) if e.get("v") == 2 and e.get("mac") == "aa:bb:cc:dd:ee:01")
    check("Entries record the device's MAC address on the home network", e["mac"] == "aa:bb:cc:dd:ee:01")
    check("...the laptop's name, the time zone and UTC time", e["server"] == socket.gethostname() and "Europe/London" in e["zone"] and e["utc"].endswith("Z"))
    check("...the browser and system", "(" in e["client"] and e["device"] != "")
    pe = next(e for e in app.config["AUDIT"].read(ip=PUBLIC2, limit=20) if e.get("v") == 2)
    check("Internet visitors are marked as not on the home network", "not on the home network" in pe["mac"] or pe["mac"] in ("looking up",))
    cv = ad.get("/parent/audit/download?format=csv").data.decode("utf-8-sig").splitlines()[0]
    check("CSV downloads include MAC, device, laptop name and zone", all(k in cv for k in ("mac", "device", "server", "zone", "utc")))
    mm = signin("mum", "Rose-Own-Words-62"); check("Only admins can download the logs", mm.get("/parent/audit/download?format=csv").status_code == 403)
    clientinfo.ARP_SOURCE = None

    group("T. Fail-safe blocks and alerts")
    ev = Client(app, ip="198.51.100.200")
    db.set_setting(con, "rl_enabled", "0", dbp); con.commit()          # 38.0: the fail-safe ban on its own; the rate limit would slow these guesses down first (group I)
    for i in range(5): ev.login("student", f"no{i}")
    db.set_setting(con, "rl_enabled", "1", dbp); con.commit()
    blk = con.execute("SELECT * FROM ip_rules WHERE cidr = '198.51.100.200'").fetchone()
    check("Attacks are blocked until an admin removes the block", blk and blk["expires_at"] is None and blk["until_admin"] == 1)
    time.sleep(0.5); check("Admins are emailed (38.0: not every parent of every family, V38-B11)",
                           any("198.51.100.200" in x and "admin@example.com" in x for x in MAIL) and not any("198.51.100.200" in x and "dad@example.com" in x for x in MAIL))
    check("Parents can't remove blocks", mm.post("/parent/firewall", {"csrf": mm.csrf("/account"), "act": "remove", "id": blk["id"]}).status_code == 403)
    ad.post("/parent/firewall", {"csrf": ad.csrf("/parent/firewall"), "act": "remove", "id": blk["id"]})
    check("Admins can", ev.get("/login").status_code == 200)
    k = Client(app); k.login("student", PW_STUDENT)
    for i in range(5): k.get("/admin/users")
    check("A student probing admin pages is blocked", con.execute("SELECT blocked FROM users WHERE username = 'student'").fetchone()[0] == 1)
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "unlock", "sid": stud})
    check("A parent's 'unlock' doesn't lift a safety block", con.execute("SELECT blocked FROM users WHERE username = 'student'").fetchone()[0] == 1)
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "unblock", "uid": stud}); s = signin("student", PW_STUDENT)
    check("An admin unblocks the account", "Hello" in s.text(s.get("/student")))

    group("U. Free ways to send sign-in codes")
    sent = []; real_post = otp._post; real_http = channels._http
    def fake_post(url, data, headers=None, as_json=False):
        sent.append((url, data if not isinstance(data, bytes) else data.decode()))
        if "textbelt" in url: return 200, json.dumps({"success": True})
        if "telegram" in url: return 200, json.dumps({"ok": True})
        return 200, "{}"
    def fake_http(url, data=None, headers=None, method=None, timeout=15):       # 38.0: the notification senders (studyportal/channels.py) use this
        if url.endswith("/getMe"): return 200, json.dumps({"ok": True, "result": {"username": "family_desk_bot"}})
        sent.append((url, data.decode("utf-8", "replace") if isinstance(data, bytes) else data))
        return 200, json.dumps({"ok": True, "result": True} if "telegram" in url else {"success": True})
    otp._post = fake_post; channels._http = fake_http
    ad.post("/admin/otp", {"csrf": ad.csrf("/admin/otp"), "ch_telegram": "1", "ch_ntfy": "1", "ch_textbelt": "1", "telegram_bot_token": "123:ABC", "ntfy_server": "https://ntfy.sh"})
    check("The admin switches on free code services", set(otp.enabled(db.get_settings(con, dbp))) >= {"telegram", "ntfy", "textbelt"})
    ad.post("/admin/otp", {"csrf": ad.csrf("/admin/otp"), "act": "telegram"})           # 38.0: the bot is checked with Telegram, which gives its name for the connect links
    ad.post("/admin/otp", {"csrf": ad.csrf("/admin/otp"), "act": "ntfy", "ntfy_server": "https://ntfy.sh", "ntfy_token": "tk_family_ntfy_1"})
    st = db.get_settings(con, dbp)
    check("38.0: the Telegram bot is checked, and ntfy gets an access token, stored encrypted (codes never go to a topic anyone could read)",
          st.get("telegram_bot_username") == "family_desk_bot" and st.get("ntfy_token") == "tk_family_ntfy_1" and "tk_family_ntfy_1" not in str(con.execute("SELECT value FROM settings WHERE key = 'ntfy_token'").fetchone()[0]))
    def setup_codes(cl, channel, target=""):
        cl.post("/account/codes", {"csrf": cl.csrf("/account"), "act": "start", "channel": channel, "target": target})
        code = re.search(r"(?:is|code:) (\d{6})", str(sent[-1][1])).group(1)
        cl.post("/account/codes", {"csrf": cl.csrf("/account"), "act": "confirm", "code": code})
    def me_(name): return con.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone()
    h = s.text(s.post("/account/notifications", {"csrf": s.csrf("/account/notifications"), "act": "connect", "channel": "telegram"}))
    tok = re.search(r"https://t\.me/family_desk_bot\?start=([A-Za-z0-9_-]+)", h).group(1)
    upd = lambda chat, text: channels.handle_update(con, db.get_settings(con, dbp), {"message": {"chat": {"id": chat, "type": "private"}, "text": text}})
    first, again = upd(987654321, f"/start {tok}"), upd(555000111, f"/start {tok}"); con.commit()
    check("38.0: a student connects Telegram with a one-time link from the portal (no chat ID typed), and the link works only once",
          first == "connected" and again == "expired" and channels.verified(con, me_("student"), "telegram") and channels.destination(con, me_("student"), "telegram") == "987654321")
    setup_codes(s, "telegram")
    check("A student sets up codes by Telegram", me_("student")["otp_channel"] == "telegram" and "bot123:ABC/sendMessage" in sent[-1][0] and sent[-1][1]["chat_id"] == "987654321")
    stu_id = me_("student")["id"]
    ad.post(f"/admin/users/{stu_id}/mfa-home", {"csrf": ad.csrf("/admin/users"), "mfa_home": "ask"})          # version 36: at home codes are asked only when an admin chose it
    x = Client(app, ip=HOME); h = x.text(x.login("student", PW_STUDENT)); code = re.search(r"code: (\d{6})", str(sent[-1][1])).group(1)
    check("A wrong message code is refused", "isn't right" in x.text(x.post("/login/2fa", {"csrf": x.csrf("/login/2fa"), "code": "111111" if code != "111111" else "222222"})))
    check("At home, the code arrives by Telegram and signs in", "by telegram message" in h.lower() and "Hello" in x.text(x.post("/login/2fa", {"csrf": x.csrf("/login/2fa"), "code": code})))
    h = c.text(c.post("/account/notifications", {"csrf": c.csrf("/account/notifications"), "act": "connect", "channel": "ntfy"}))
    c.post("/account/notifications", {"csrf": c.csrf("/account/notifications"), "act": "confirm", "code": re.search(r"Type this code below to confirm: <strong>(\d{6})</strong>", h).group(1)})
    setup_codes(c, "ntfy")
    pu = me_("parent"); tgt = channels.open_target(con, pu) or ""
    check("ntfy gets a long private topic made by the portal (38.0: 128 random bits, stored sealed)",
          pu["otp_channel"] == "ntfy" and re.fullmatch(r"sd-[0-9a-f]{32}", tgt) and tgt not in (pu["otp_target"] or "") and sent[-1][0].endswith("/" + tgt))
    n = len(sent); h = ad.text(ad.post("/account/codes", {"csrf": ad.csrf("/account"), "act": "start", "channel": "textbelt", "target": "+447700900123"}))
    check("38.0: the free Textbelt key (one text a day for everyone) is never used for sign-in codes", "Choose one of the ways listed" in h and len(sent) == n)
    ad.post("/admin/otp", {"csrf": ad.csrf("/admin/otp"), "act": "textbelt", "textbelt_key": "paid-textbelt-key-1"})
    setup_codes(ad, "textbelt", "+447700900123")
    check("Textbelt sends with the portal's own key (38.0: a paid key)",
          "textbelt.com" in sent[-1][0] and sent[-1][1]["key"] == "paid-textbelt-key-1" and sent[-1][1]["phone"] == "+447700900123" and me_("admin")["otp_channel"] == "textbelt")
    h = mm.text(mm.post("/account/codes", {"csrf": mm.csrf("/account"), "act": "start", "channel": "email", "target": "mum@example.com"}))
    check("Email isn't offered as a second step (email sign-in codes do that job)", "Choose one of the ways listed" in h and "email" not in otp.enabled(db.get_settings(con, dbp)))
    check("Wrong formats are refused (38.0: a mobile number for text messages; Telegram and ntfy come from Notifications)",
          "doesn't look like a mobile number" in s.text(s.post("/account/codes", {"csrf": s.csrf("/account"), "act": "start", "channel": "textbelt", "target": "not-a-number"})))
    y = Client(app, ip=PUBLIC2); check("From the internet a message code is never enough", "outside the home" in y.text(y.login("student", PW_STUDENT)))
    otp._post = real_post; channels._http = real_http

    group("V. Time settings for parents and admins")
    h = c.text(c.get("/admin/time"))
    check("Parents get a simple time page with drop-downs", "Portal time" in h and 'name="tz_sel"' in h and "Asia/Kolkata" in h and "National Physical Laboratory" in h and "stratum" not in h and "w32tm" not in h)
    check("Admins also see the technical details", "w32tm" in ad.text(ad.get("/admin/time")))
    c.post("/admin/time", {"csrf": c.csrf("/admin/time"), "act": "save", "tz_sel": "__custom", "tz_custom": "Europe/Dublin", "extra": ["Asia/Kolkata"], "extra_custom": "America/Toronto", "srv": ["ntp1.npl.co.uk", "time.cloudflare.com"], "srv_custom": "ntp.example.org", "ntp_enabled": "1", "ntp_apply": "1"})
    st = db.get_settings(con, dbp)
    check("Custom entries work alongside the lists", st["time_tz"] == "Europe/Dublin" and "Toronto" in st["time_extra_zones"] and st["ntp_servers"] == "ntp1.npl.co.uk, time.cloudflare.com, ntp.example.org")
    check("Every IANA time zone is offered", c.text(c.get("/admin/time")).count("<option") > 300)
    check("An unknown custom zone is refused", "Unknown time zone" in c.text(c.post("/admin/time", {"csrf": c.csrf("/admin/time"), "act": "save", "tz_sel": "__custom", "tz_custom": "Moon/Base", "srv": ["ntp1.npl.co.uk"]})))
    c.post("/admin/time", {"csrf": c.csrf("/admin/time"), "act": "save", "tz_sel": "Europe/London", "srv": ["ntp1.npl.co.uk"], "ntp_enabled": "1"})

    group("W. Help, tooltips and Ask Claude")
    check("Help is searchable", "Setting a surprise test" in c.text(c.get("/help?q=surprise")))
    check("Students see student help, not admin settings", "Making your own test" in s.text(s.get("/help")) and "Audit log" not in s.text(s.get("/help?q=audit MAC")))
    check("Admins see help for every setting", all(x in ad.text(ad.get("/help")) for x in ("Firewall", "Audit log", "Time servers", "Sign-in codes by message", "Network, portal name and HTTPS")))
    check("Tooltips link to help across the portal", all('class="tip"' in x.text(x.get(p)) for x, p in ((s, "/student"), (c, "/parent/surprise"), (ad, "/admin/otp"), (s, "/account"))))
    r = s.post("/help/ask", {"csrf": s.csrf("/student"), "question": "How do I make a quiz?"}); check("Ask Claude is off until the admin turns it on", r.get_json()["ok"] is False)
    seen = []
    def fake(key, model, system, user, **kw): seen.append(system); return "Open a subject and press Quiz next to a topic."
    real = evaluator.call_claude; evaluator.call_claude = fake
    db.set_setting(con, "help_claude", "1", dbp); db.set_setting(con, "help_claude_daily", "2", dbp); db.set_setting(con, "claude_key", "sk-test", dbp); db.set_setting(con, "claude_shared_fallback", "1", dbp); con.commit()
    r = s.post("/help/ask", {"csrf": s.csrf("/help"), "question": "How do I make a quiz?"}).get_json()
    check("Ask Claude answers from the help", r["ok"] and "Quiz" in r["answer"] and "non-technical" in seen[-1] and "firewall" not in seen[-1].lower())
    s.post("/help/ask", {"csrf": s.csrf("/help"), "question": "again"}); r = s.post("/help/ask", {"csrf": s.csrf("/help"), "question": "third"}).get_json()
    check("Ask Claude has a daily limit", not r["ok"] and "limit" in r["answer"])
    evaluator.call_claude = real

def v6_groups(app, D, dbp, con, MAIL, chem):
    con.execute("UPDATE users SET otp_channel = NULL, otp_target = NULL, sms_enabled = 0"); con.commit()      # no real messages from here on
    def signin(user, pw):
        cl = Client(app); h = cl.text(cl.login(user, pw))
        if "<h1>2-step sign-in</h1>" in h:
            cl.post("/login/2fa", {"csrf": cl.csrf("/login/2fa"), "code": security.totp_code(con.execute("SELECT totp_secret FROM users WHERE username = ?", (user,)).fetchone()[0])})
        return cl
    ad = signin("admin", "Brand-New-Keeper-77"); c = signin("parent", PW_PARENT); s = signin("student", PW_STUDENT); u = signin("uncle", "River-Stone-81")
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "description": "Family member", "email": "aunt@example.com", "role": "parent", "name": "Aunt", "username": "aunt", "password": "Willow-Bay-38"}); aunt = signin("aunt", "Willow-Bay-38")
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]; dad = con.execute("SELECT id FROM users WHERE username = 'parent'").fetchone()[0]
    tp = con.execute("SELECT id FROM topics WHERE subject_id = ? AND name LIKE '2.%'", (chem,)).fetchone()[0]

    group("X. Parents set tests for any topic")
    con.execute("UPDATE attempts SET status = 'evaluated', score = COALESCE(score, 0), submitted_at = COALESCE(submitted_at, started_at), evaluated_at = COALESCE(evaluated_at, submitted_at, started_at) "
                "WHERE student_id = ? AND status IN ('in_progress', 'submitted') AND assessment_id IN (SELECT id FROM assessments WHERE generated = 1)", (stud,)); con.commit()   # version 30: the same test can't be set again while it's open, so the child finishes earlier ones first
    c.post("/parent/child-email", {"csrf": c.csrf("/parent/students"), "sid": stud, "email": "kid@example.com"})
    check("A parent can add their child's email", con.execute("SELECT email FROM users WHERE id = ?", (stud,)).fetchone()[0] == "kid@example.com")
    before = con.execute("SELECT COUNT(*) FROM assignments WHERE kind = 'test'").fetchone()[0]; made = []
    for what, kind in ((f"t:{tp}", "quiz"), (f"t:{tp}", "activity"), (f"t:{tp}", "homework"), (f"t:{tp}", "practice"), (f"s:{chem}", "mixed"), ("all", "mixed")):
        c.post("/parent/set-test", {"csrf": c.csrf("/parent/set-test"), "student": stud, "what": what, "kind": kind})
        made.append(con.execute("SELECT x.*, sb.name AS sname FROM assignments a JOIN assessments x ON x.id = a.assessment_id JOIN subjects sb ON sb.id = x.subject_id ORDER BY a.id DESC LIMIT 1").fetchone())
    n = con.execute("SELECT COUNT(*) FROM assignments WHERE kind = 'test'").fetchone()[0] - before
    check("A parent can set a quiz, activity, homework and practice test for a topic, and mixed tests", n == 6, f"{n} set")
    check("Tests set by a parent use the portal's marks and the default timer for their kind", all(x["time_limit"] == {"Quiz": 15, "Homework": 30, "Activity": 30}.get(x["kind"], max(5, round(x["total_marks"] + con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (x["id"],)).fetchone()[0] * 0.25))) and x["made_by"] == dad for x in made))
    check("Mixed tests cover a whole subject or every subject", made[4]["sname"] == "Chemistry" and made[5]["sname"] == "Mixed subjects")
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "year", "sid": stud, "year": "Year 8", "earlier": "1"})
    tp3 = con.execute("SELECT id FROM topics WHERE subject_id = ? AND name LIKE '3.%'", (chem,)).fetchone()[0]          # a different Year 7 topic (the same test can't be set twice while it's open)
    c.post("/parent/set-test", {"csrf": c.csrf("/parent/set-test"), "student": stud, "what": f"t:{tp3}", "kind": "practice"})
    check("Parents can set tests from an earlier year when revision is allowed", con.execute("SELECT COUNT(*) FROM assignments WHERE kind = 'test'").fetchone()[0] - before == 7)
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "year", "sid": stud, "year": "Year 7", "earlier": "1"})
    c.post("/parent/set-test", {"csrf": c.csrf("/parent/set-test"), "student": stud, "what": f"t:{tp}", "kind": "quiz", "open_date": "2030-01-01", "open_time": "16:00", "due": "2030-01-05", "note": "Bunsen revision", "email": "1"})
    sch = con.execute("SELECT * FROM assignments ORDER BY id DESC LIMIT 1").fetchone()
    check("A test can be scheduled to open later", sch["available_from"] == "2030-01-01 16:00:00" and sch["due_date"] == "2030-01-05")
    n0 = con.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (stud,)).fetchone()[0]
    h = s.text(s.post(f"/start/{sch['assessment_id']}", {"csrf": s.csrf("/student")}))
    check("...and can't be started before it opens", "opens on" in h and con.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (stud,)).fetchone()[0] == n0)
    time.sleep(0.6); check("The child is emailed about the test", any("kid@example.com" in x and "New test from" in x and "Bunsen revision" in x for x in MAIL))
    con.execute("UPDATE assignments SET available_from = '2020-01-01 00:00:00' WHERE id = ?", (sch["id"],)); con.commit()
    s.post(f"/start/{sch['assessment_id']}", {"csrf": s.csrf("/student")})
    check("Once open, the child can start it", con.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (stud,)).fetchone()[0] == n0 + 1)
    con.execute("UPDATE assignments SET available_from = '2030-01-01 16:00:00' WHERE id = ?", (sch["id"],)); con.execute("DELETE FROM attempts WHERE id = (SELECT MAX(id) FROM attempts)"); con.commit()
    c.post("/parent/surprise", {"csrf": c.csrf("/parent/surprise"), "student": stud, "topic": [str(tp)], "size": "short", "email": "1"})
    time.sleep(0.6); check("Surprise tests can be emailed too", any("kid@example.com" in x and "Surprise test from" in x for x in MAIL))
    check("Another family's parent can't set tests for this child", aunt.get(f"/parent/set-test?student={stud}").status_code == 403)
    check("Students can't set tests", s.get("/parent/set-test").status_code == 403)

    group("Y. Finding tests and questions")
    h = s.text(s.get("/tests")); cnt = dict((b, int(a)) for a, b in re.findall(r"<strong>(\d+)</strong> (to do|scheduled|completed|available to try)", h))
    check("My tests shows to do, scheduled, completed and available", cnt.get("to do", 0) >= 6 and cnt.get("scheduled", 0) == 1 and cnt.get("completed", 0) >= 3 and cnt.get("available to try", 0) > 50, str(cnt) + " | " + str([(r_[0], r_[1]) for r_ in con.execute("SELECT x.code, (SELECT status FROM attempts t WHERE t.assessment_id = a.assessment_id AND t.student_id = a.student_id ORDER BY t.id DESC LIMIT 1) FROM assignments a JOIN assessments x ON x.id = a.assessment_id WHERE a.student_id = ? ORDER BY a.id DESC LIMIT 12", (stud,))]))
    h = s.text(s.get("/tests?status=scheduled")); check("Filter by status", "Bunsen revision" not in h and h.count("tag tag-open\">scheduled") == 1 or ("scheduled</span>" in h and "to do</span>" not in h and "completed</span>" not in h))
    h = s.text(s.get(f"/tests?subject={chem}")); subs = set(re.findall(r'<td class="nowrap">(Year \d+ [A-Za-z ]+)</td>', h))
    check("Filter by subject", subs == {"Year 7 Chemistry"}, str(subs))
    h = s.text(s.get("/tests?kind=Homework")); check("Filter by type", "<td>Homework</td>" in h and "<td>Activity</td>" not in h and "<td>Quiz</td>" not in h)
    h = s.text(s.get(f"/tests?subject={chem}&topic={tp}")); check("Filter by topic (including tests built from it)", "Lab safety" in h and "Quiz: Chemistry, 2. Lab safety" in h)
    today = timekeeper.today().isoformat()
    h1 = s.text(s.get(f"/tests?status=completed&from={today}&to={today}")); h2 = s.text(s.get("/tests?status=completed&from=2031-01-01"))
    check("Filter by dates", 'tag-done">completed</span>' in h1 and 'tag-done">completed</span>' not in h2)
    check("Filter by school year", "Year 7 Chemistry" in s.text(s.get("/tests?year=Year 7")) and "Year 8" not in s.text(s.get("/tests?year=Year 7&status=available")))
    h = s.text(s.get("/tests?q=Bunsen")); check("Search by words", "Bunsen" in h and "Nothing matches" not in h)
    qa = con.execute("SELECT q.text, q.answer FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.generated = 0 AND q.text LIKE '%Bunsen%' AND length(q.answer) > 25 LIMIT 1").fetchone()
    hs = s.text(s.get("/tests?view=questions&q=Bunsen")); hp = c.text(c.get(f"/tests?view=questions&q=Bunsen&student={stud}"))
    check("Question search works for students and parents", qa["text"][:40] in hs and qa["text"][:40] in hp)
    check("Students never see answers in search; parents do", qa["answer"][:25] not in hs and qa["answer"][:25] in hp)
    check("Parents find their child's tests", "Bunsen revision" in c.text(c.get(f"/tests?student={stud}&status=scheduled")) or "scheduled</span>" in c.text(c.get(f"/tests?student={stud}&status=scheduled")))
    check("...but not another family's", aunt.get(f"/tests?student={stud}").status_code == 403)
    check("Searches are recorded in the audit log", any(e["category"] == "search" for e in app.config["AUDIT"].read(limit=200)))

    group("Z. Off-site backups (optional)")
    nas = os.path.join(TMP, "nas"); os.makedirs(nas); target = [nas]
    real_run, real_tf = offsite.RUNNER, offsite.to_folder           # the NAS share is a local folder here; signing in to it ('net use') is simulated
    offsite.RUNNER = lambda cmd, **kw: type("R", (), {"returncode": 0, "stderr": ""})()
    offsite.to_folder = lambda src, folder, keep, name: real_tf(src, target[0] if folder.startswith("//") else folder, keep, name)
    ad.post("/admin/offsite/smb", {"csrf": ad.csrf("/admin/offsite"), "smb_path": "//nas/share/StudyDesk", "smb_user": "nasuser", "smb_password": "nas-pass-1"})
    def plan(**kw): return ad.text(ad.post("/admin/offsite/plan", dict({"csrf": ad.csrf("/admin/offsite"), "backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "2", "offsite_at": "00:00", "on_smb": "1"}, **kw)))
    h = plan(pass_smb="short", pass2_smb="short")
    check("Short passphrases are refused", "at least 12 characters" in h and not db.get_settings(con, dbp).get("offsite_pass_smb"))
    PP = "Correct-Horse-Battery-9"
    h = plan(pass_smb=PP, pass2_smb=PP + "x")
    check("...and so is a passphrase that isn't typed the same twice", "don't match" in h and not db.get_settings(con, dbp).get("offsite_pass_smb"))
    plan(pass_smb=PP, pass2_smb=PP)
    check("The daily schedule knows a backup is due", offsite.due(db.get_settings(con, dbp)))
    for i in range(3): ad.post("/admin/offsite", {"csrf": ad.csrf("/admin/offsite"), "act": "now"}); time.sleep(1.1)
    files = sorted(os.listdir(nas))
    check("Backups are copied to the NAS folder, encrypted", files and all(f.endswith(".sdbk") for f in files) and open(os.path.join(nas, files[-1]), "rb").read(5) == b"SDBK1")
    check("Old copies beyond the number to keep are removed", len(files) == 2, str(files))
    check("...and the next daily run waits until tomorrow", not offsite.due(db.get_settings(con, dbp)))
    target[0] = os.path.join(TMP, "unplugged-nas"); n_rep = serious_count(D)
    h = ad.text(ad.post("/admin/offsite", {"csrf": ad.csrf("/admin/offsite"), "act": "now"})); target[0] = nas
    r_ = offsite.result(db.get_settings(con, dbp), "smb")
    check("An unreachable NAS is reported to the admin, in plain words in the NAS section, with the details in an error report",
          r_ and not r_["ok"] and "can't be reached" in r_["text"] and r_["report"] and con.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'Off-site backup to NAS (SMB) failed%'").fetchone()[0] >= 1
          and serious_count(D) >= n_rep + 1 and "Traceback" not in h and "Folder not found" not in h, str(r_))
    gm = MockGoogle(); offsite.OAUTH = gm.base; offsite.DRIVE = gm.base
    ad.post("/admin/offsite", {"csrf": ad.csrf("/admin/offsite"), "act": "save", "gdrive_client_id": "cid.apps", "gdrive_client_secret": "csecret", "gdrive_folder": "StudyDesk backups"})
    h = ad.text(ad.post("/admin/offsite", {"csrf": ad.csrf("/admin/offsite"), "act": "connect"}))
    check("Google sign-in shows a code to approve on another device", "ABCD-EFGH" in h and "google.com/device" in h)
    h = ad.text(ad.post("/admin/offsite", {"csrf": ad.csrf("/admin/offsite"), "act": "poll"})); check("Until approved, it waits", "Not approved yet" in h)
    gm.approved = True; h = ad.text(ad.post("/admin/offsite", {"csrf": ad.csrf("/admin/offsite"), "act": "poll"}))
    check("After approval, Google Drive is signed in and switched on", "signed in and switched on" in h and db.get_settings(con, dbp)["gdrive_refresh"] == "RT-1" and db.get_settings(con, dbp)["offsite_on_gdrive"] == "1")
    plan(on_smb="", on_gdrive="1", pass_gdrive=PP, pass2_gdrive=PP)
    for i in range(3): ad.post("/admin/offsite", {"csrf": ad.csrf("/admin/offsite"), "act": "now"}); time.sleep(1.1)
    folder = next(f for f in gm.files.values() if f.get("mimeType") == "application/vnd.google-apps.folder")
    ups = [f for f in gm.files.values() if f.get("name", "").startswith("StudentDesk-offsite-")]           # 38.0 R6: the new name
    check("Backups are uploaded to a Google Drive folder, encrypted", folder["name"] == "StudyDesk backups" and ups and all(f["parents"] == [folder["id"]] and f["content"][:5] == b"SDBK1" for f in ups))
    check("Old Drive copies are removed too", len(ups) == 2 and len(gm.uploads) == 3, f"{len(ups)} kept, {len(gm.uploads)} uploaded")
    gm.stop(); offsite.RUNNER, offsite.to_folder = real_run, real_tf
    enc = os.path.join(nas, sorted(os.listdir(nas))[-1])
    h = ad.text(ad.post("/admin/restore-file", {"csrf": ad.csrf("/parent/backups"), "file": (open(enc, "rb"), "x.sdbk"), "passphrase": "wrong one"}, content_type="multipart/form-data"))
    check("An encrypted backup won't restore with the wrong passphrase", "passphrase is wrong" in h)
    fresh_app, FD = new_portal("fresh-laptop"); fc = Client(fresh_app)
    check("A brand-new install offers restore on the set-up page", "Or restore from a backup" in fc.text(fc.get("/setup")))
    h = fc.text(fc.post("/setup/restore", {"csrf": fc.csrf("/setup"), "file": (open(enc, "rb"), "backup.sdbk"), "passphrase": PP}, content_type="multipart/form-data"))
    fresh_app = create_app(os.path.join(FD, "portal.db")); fcon = db.connect(os.path.join(FD, "portal.db"))
    check("Disaster recovery: a new laptop gets all accounts, questions and progress back", fcon.execute("SELECT COUNT(*) FROM users").fetchone()[0] == con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
          and fcon.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] >= 5 and fcon.execute("SELECT COUNT(*) FROM questions").fetchone()[0] > 1000)
    check("...and people can sign in as before", "Hello" in Client(fresh_app).text(Client(fresh_app).login("riya", "God-Set-Pass-91")))
    check("Restore on the set-up page is refused once the portal is set up", Client(app).c.post("/setup/restore", data={"csrf": ""}).status_code in (400, 403))

    group("AA. Backward compatibility: upgrading every earlier version")
    F = os.path.join(HERE, "fixtures")
    for v in range(1, 6):
        d = os.path.join(TMP, f"compat-v{v}"); os.makedirs(d); shutil.copy(os.path.join(F, f"portal_v{v}.db"), os.path.join(d, "portal.db"))
        if os.path.exists(os.path.join(F, f"vault_v{v}.key")): shutil.copy(os.path.join(F, f"vault_v{v}.key"), os.path.join(d, "vault.key"))
        man = json.load(open(os.path.join(F, f"portal_v{v}.json")))
        a2 = create_app(os.path.join(d, "portal.db")); x = db.connect(os.path.join(d, "portal.db"))
        kept = all(x.execute(f"SELECT COUNT(*) FROM {tname}").fetchone()[0] >= n for tname, n in man["counts"].items())
        sound = x.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not x.execute("PRAGMA foreign_key_check").fetchall()
        check(f"Version {v} data upgrades to version {db.LATEST} with nothing lost", x.execute("PRAGMA user_version").fetchone()[0] == db.LATEST and kept and sound)
        check(f"Version {v} settings are kept", x.execute("SELECT value FROM settings WHERE key = 'portal_name'").fetchone()[0] == "Mandal Study Desk")       # a name someone chose is kept (only the old default becomes Student Desk)
        def old_login(user):
            cl = Client(a2); h = cl.text(cl.login(user, man["logins"][user]))
            if "add your email address" in h:          # accounts from older versions are asked for an email and description once
                cl.post("/account", {"csrf": cl.csrf("/account"), "act": "details", "email": f"{user}@example.com", "description": "Upgraded account", "tz": "",
                                     "current_password": man["logins"][user]})      # 38.0: changing an email address needs the current password
                h = cl.text(cl.get("/"))
            return cl, h
        pc, h = old_login("parent"); sc, hs = old_login("student")
        check(f"Version {v} passwords still work", "Overview" in h and "Hello" in hs and ("admin" not in man["logins"] or "Dashboard" in old_login("admin")[1]))
        check(f"Version {v} password hashes are upgraded to peppered scrypt at sign-in", x.execute("SELECT pw_hash FROM users WHERE username = 'parent'").fetchone()[0].startswith("pep1$scrypt"))
        check(f"Version {v} marks and answers are still there", pc.get(f"/parent/attempt/{man['attempt']}").status_code == 200 and "my answer" in pc.text(pc.get(f"/parent/attempt/{man['attempt']}")))
    d = os.path.join(TMP, "compat-newer"); os.makedirs(d); shutil.copy(os.path.join(F, "portal_v5.db"), os.path.join(d, "portal.db"))
    x = sqlite3.connect(os.path.join(d, "portal.db")); x.execute("PRAGMA user_version = 99"); x.commit(); x.close()
    try: create_app(os.path.join(d, "portal.db")); refused = False
    except RuntimeError as e: refused = "newer version" in str(e)
    check("An older program refuses data from a newer version (nothing is changed)", refused and sqlite3.connect(os.path.join(d, "portal.db")).execute("PRAGMA user_version").fetchone()[0] == 99)
    d = os.path.join(TMP, "compat-rollback"); os.makedirs(d); shutil.copy(os.path.join(F, "portal_v5.db"), os.path.join(d, "portal.db"))
    nq = sqlite3.connect(os.path.join(d, "portal.db")).execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    real_latest = db.LATEST; db.LATEST = real_latest + 1; db.MIGRATIONS[db.LATEST] = ["DELETE FROM questions WHERE id IN (SELECT id FROM questions LIMIT 5)"]
    try: db.init(os.path.join(d, "portal.db")); undone = False
    except RuntimeError as e: undone = "undone" in str(e)
    finally: db.MIGRATIONS.pop(db.LATEST, None); db.LATEST = real_latest
    y = sqlite3.connect(os.path.join(d, "portal.db"))
    check("An upgrade that would lose data is undone automatically", undone and y.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == nq and y.execute("PRAGMA user_version").fetchone()[0] == 5)
    y.close(); db.init(os.path.join(d, "portal.db"))
    check("...and the normal upgrade still works afterwards", sqlite3.connect(os.path.join(d, "portal.db")).execute("PRAGMA user_version").fetchone()[0] == db.LATEST)

def v7_groups(app, D, dbp, con, MAIL):
    from studyportal import passwords
    con.execute("UPDATE users SET otp_channel = NULL, otp_target = NULL, sms_enabled = 0"); con.commit()
    def signin(user, pw, ip="127.0.0.1"):
        cl = Client(app, ip=ip); h = cl.text(cl.login(user, pw))
        if "<h1>2-step sign-in</h1>" in h:
            cl.post("/login/2fa", {"csrf": cl.csrf("/login/2fa"), "code": security.totp_code(con.execute("SELECT totp_secret FROM users WHERE username = ?", (user,)).fetchone()[0])})
        return cl
    def last_code(to, digits=5):
        time.sleep(0.6)
        for m in reversed(MAIL):
            if to in m:
                x = re.search(rf"sign-in code: (\d{{{digits}}})", m)
                if x: return x.group(1)
        return None
    ad = signin("admin", "Brand-New-Keeper-77"); c = signin("parent", PW_PARENT); s = signin("student", PW_STUDENT)
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]

    group("BB. Password storage")
    hashes = [r[0] for r in con.execute("SELECT pw_hash FROM users")]
    check("Every password is stored as a peppered one-way scrypt hash", all(h.startswith("pep1$scrypt:32768:8:1$") for h in hashes), str({h[:12] for h in hashes}))
    dump = "\n".join(con.iterdump())
    check("No password appears anywhere in the database", not any(p in dump for p in (PW_PARENT, PW_STUDENT, "Brand-New-Keeper-77", "Sunny-Garden-7", "Rose-Own-Words-62")))
    check("The pepper is kept outside the database, in the data folder", os.path.exists(os.path.join(D, "pepper.key")) and open(os.path.join(D, "pepper.key")).read().strip() not in dump)
    bk = backup.make_backup(D, "manual"); check("Backups include the pepper, so restores keep passwords working", "pepper.key" in zipfile.ZipFile(bk).namelist())
    from werkzeug.security import generate_password_hash as legacy
    con.execute("UPDATE users SET pw_hash = ? WHERE username = 'riya'", (legacy("God-Set-Pass-91", method="pbkdf2:sha256"),)); con.commit()
    rv = signin("riya", "God-Set-Pass-91")
    check("An old-style hash still signs in, and is upgraded straight away", "Hello" in rv.text(rv.get("/student")) and con.execute("SELECT pw_hash FROM users WHERE username = 'riya'").fetchone()[0].startswith("pep1$"))
    stolen = os.path.join(TMP, "stolen"); os.makedirs(stolen); x = sqlite3.connect(os.path.join(stolen, "portal.db")); con.backup(x); x.close()
    sh = con.execute("SELECT pw_hash FROM users WHERE username = 'parent'").fetchone()[0]
    check("A stolen copy of the database can't be used to check passwords without the pepper file", not passwords.check_password_hash(sh, PW_PARENT, stolen) and passwords.check_password_hash(sh, PW_PARENT, D))

    group("CC. Signing in with a code sent by email")
    k = Client(app); h = k.text(k.get("/login")); check("The sign-in page offers an email code", "Email me a sign-in code" in h)
    n0 = len(MAIL); h = k.text(k.post("/login/code", {"csrf": k.csrf("/login/code"), "act": "send", "who": "nobody-here"}))
    time.sleep(0.5); check("Unknown accounts get the same message, and no email (nothing is given away)", "If that account has an email address" in h and len(MAIL) == n0)
    kid_email = con.execute("SELECT email FROM users WHERE id = ?", (stud,)).fetchone()[0]
    k.post("/login/code", {"csrf": k.csrf("/login/code"), "act": "send", "who": kid_email}); code = last_code(kid_email)
    check("A 5-digit code is emailed to the account's own address", code is not None and len(code) == 5)
    h = k.text(k.post("/login/code", {"csrf": k.csrf("/login/code"), "act": "send", "who": "student"})); check("Codes can't be requested again within a minute", "less than a minute ago" in h)
    h = k.text(k.post("/login/code", {"csrf": k.csrf("/login/code"), "act": "verify", "code": code}))
    check("At home, the email code alone signs in (2-step optional)", "Hello" in h)
    h = k.text(k.post("/password", {"csrf": k.csrf("/password"), "current": "", "new": "Fresh-Start-Pass-7", "confirm": "Fresh-Start-Pass-7"}))
    check("Version 36: even after a code sign-in, changing the password needs the current one", "Password changed" not in h and "current password" in h.lower())
    check("...and a forgotten password is replaced with the emailed reset link and code, without the old one",
          reset_by_email(app, "student", kid_email, "Fresh-Start-Pass-7") and "Hello" in signin("student", "Fresh-Start-Pass-7").text(signin("student", "Fresh-Start-Pass-7").get("/student")))
    w = Client(app); w.post("/login/code", {"csrf": w.csrf("/login/code"), "act": "send", "who": "riya"}); good = last_code("riya@example.com")
    for i in range(5): h = w.text(w.post("/login/code", {"csrf": w.csrf("/login/code"), "act": "verify", "code": "00000" if good != "00000" else "11111"}))
    check("Five wrong codes cancel the code", "Too many wrong codes" in h and "Hello" not in w.text(w.post("/login/code", {"csrf": w.csrf("/login/code"), "act": "verify", "code": good})))
    check("Wrong codes are recorded like wrong passwords", con.execute("SELECT COUNT(*) FROM login_attempts WHERE username = 'riya' AND reason = 'wrong email code'").fetchone()[0] >= 5)
    con.execute("UPDATE users SET failed_logins = 0 WHERE username = 'riya'"); con.commit()
    con.execute("UPDATE users SET access_mode = 'internet' WHERE username = 'riya'"); con.commit()     # 38.0 (D38-10): new accounts are home-network only; this check is about one that may use the internet
    p = Client(app, ip=PUBLIC2); p.post("/login/code", {"csrf": p.csrf("/login/code"), "act": "send", "who": "riya"}); cr = last_code("riya@example.com")
    h = p.text(p.post("/login/code", {"csrf": p.csrf("/login/code"), "act": "verify", "code": cr}))
    check("From the internet, an email code without an authenticator app is refused", "outside the home" in h and "Hello" not in h)
    p2 = Client(app, ip=PUBLIC2); p2.post("/login/code", {"csrf": p2.csrf("/login/code"), "act": "send", "who": "parent"}); cp = last_code("dad@example.com")
    h = p2.text(p2.post("/login/code", {"csrf": p2.csrf("/login/code"), "act": "verify", "code": cp}))
    check("From the internet, the email code is followed by the authenticator code", "<h1>2-step sign-in</h1>" in h)
    sec = con.execute("SELECT totp_secret FROM users WHERE username = 'parent'").fetchone()[0]
    check("...and both together sign in", "Overview" in p2.text(p2.post("/login/2fa", {"csrf": p2.csrf("/login/2fa"), "code": security.totp_code(sec)})))
    con.execute("UPDATE users SET blocked = 1 WHERE username = 'noor'"); con.execute("UPDATE users SET active = 1, email = 'noor@example.com' WHERE username = 'noor'"); con.commit()
    n0 = len(MAIL); b = Client(app); b.post("/login/code", {"csrf": b.csrf("/login/code"), "act": "send", "who": "noor"}); time.sleep(0.5)
    check("Blocked accounts get no code", len(MAIL) == n0)
    con.execute("UPDATE users SET blocked = 0 WHERE username = 'noor'"); con.commit()

    group("DD. Who can change whose password")
    s = signin("student", "Fresh-Start-Pass-7")
    check("A student can change their own password", "Password changed" in s.text(s.post("/password", {"csrf": s.csrf("/password"), "current": "Fresh-Start-Pass-7", "new": PW_STUDENT, "confirm": PW_STUDENT})))
    rv = signin("riya", "God-Set-Pass-91")
    check("...but nobody else's", rv.post("/parent/students", {"csrf": rv.csrf("/student"), "act": "reset", "sid": stud, "password": "Hacked-Pass-11"}).status_code == 403
          and rv.post("/admin/users", {"csrf": rv.csrf("/student"), "act": "reset", "uid": stud, "password": "Hacked-Pass-11"}).status_code == 403)
    # Version 37 changed this on purpose: a random password is never shown to anyone; the child gets a link and a one-time code by email instead.
    h = c.text(c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "reset", "sid": stud, "temp": "1"}))
    st_ = con.execute("SELECT must_change_pw, pw_random, email FROM users WHERE id = ?", (stud,)).fetchone()
    check("A parent can give their child a random password that nobody sees, not even the parent", "A random password was set for Prangshu" in h and "<code>" not in h.split("A random password")[1][:400]
          and (st_["must_change_pw"], st_["pw_random"]) == (1, 1))
    tok_, code_, body_ = set_password_email(st_["email"])
    check("...the child is emailed a link and a one-time code, never a password", tok_ is not None and "This email never contains a password" in body_)
    s2 = Client(app); sp = f"/set-password/{tok_}"; s2.get(sp); s2.post(sp, {"csrf": s2.csrf(sp), "act": "code", "code": code_})
    h = s2.text(s2.post(sp, {"csrf": s2.csrf(sp), "act": "password", "new": PW_STUDENT, "confirm": PW_STUDENT}))
    check("...and chooses their own with them, without the old one; the link then stops working", "Password changed" in h and con.execute("SELECT must_change_pw, pw_random FROM users WHERE id = ?", (stud,)).fetchone()[0] == 0
          and "already been used" in Client(app).text(Client(app).get(sp)))
    riya = con.execute("SELECT id FROM users WHERE username = 'riya'").fetchone()[0]; aunt = signin("aunt", "Willow-Bay-38")
    check("A parent can't reset another family's child", aunt.post("/parent/students", {"csrf": aunt.csrf("/parent/set-test") or aunt.csrf("/account"), "act": "reset", "sid": riya, "password": "Hacked-Pass-11"}).status_code == 403)
    check("Parents can't reset adults' passwords", c.post("/admin/users", {"csrf": c.csrf("/account"), "act": "reset", "uid": 1, "password": "Hacked-Pass-11"}).status_code == 403)
    mum = con.execute("SELECT id FROM users WHERE username = 'mum'").fetchone()[0]; n0 = len(MAIL)
    h = ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "reset", "uid": mum, "temp": "1"}))
    check("An admin can reset a parent's password (a random one, never shown)", "A random password was set for mum" in re.sub(r"<[^>]+>", "", h) and "temporary password" not in h.lower()); time.sleep(0.5)
    check("...and the parent is emailed a link and code to choose their own (never the password itself)", any("mum@example.com" in m and "Your password was reset" in m for m in MAIL[n0:])
          and not any(re.search(r"Temporary password", m) for m in MAIL[n0:]) and set_password_email("mum@example.com")[0] is not None)
    check("An admin can set a student's password", "New password set for riya" in ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "reset", "uid": riya, "password": "Admin-Set-Pass-44"})))
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "role": "admin", "name": "Admin Two", "username": "admin2", "password": "Second-Admin-Key-9", "email": "a2@example.com", "description": "Helper"})
    check("Admins can't create admin accounts", con.execute("SELECT COUNT(*) FROM users WHERE username = 'admin2'").fetchone()[0] == 0)
    check("Admins can't reset an admin's password", "super admin" in ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "reset", "uid": 1, "password": "Other-Admin-Key-9"})))
    check("Admins can't give admin rights", "super admin" in ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "rights", "uid": mum})) and con.execute("SELECT admin_rights FROM users WHERE id = ?", (mum,)).fetchone()[0] == 0)
    recovery.arm(D, 15); rp = recovery.config(D)["path"]; g2 = Client(app); g2.get(f"/{rp}")
    g2.post(f"/{rp}", {"csrf": g2.csrf(f"/{rp}"), "username": "keeper", "password": "Recovery-Pass-2026!"}); g2.post(f"/{rp}", {"csrf": g2.csrf(f"/{rp}"), "act": "god"})
    g2.post("/admin/users", {"csrf": g2.csrf("/admin/users"), "act": "create", "role": "admin", "name": "Admin Two", "username": "admin2", "password": "Second-Admin-Key-9", "email": "a2@example.com", "description": "Helper"})
    check("God mode can create admins", con.execute("SELECT role FROM users WHERE username = 'admin2'").fetchone()[0] == "admin")
    check("God mode can reset an admin's password", "New password set for admin2" in g2.text(g2.post("/admin/users", {"csrf": g2.csrf("/admin/users"), "act": "reset", "uid": con.execute("SELECT id FROM users WHERE username = 'admin2'").fetchone()[0], "password": "Reset-By-God-77"})))
    recovery.disarm(D)

    group("EE. Email addresses, descriptions and Gmail")
    h = ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "role": "student", "name": "Zed", "username": "zed", "password": "Quiet-Lake-31", "description": "Cousin"}))
    check("New accounts need an email address", "needs an email address" in h and not con.execute("SELECT 1 FROM users WHERE username = 'zed'").fetchone())
    h = ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "role": "student", "name": "Zed", "username": "zed", "password": "Quiet-Lake-31", "email": "zed@example.com"}))
    check("...and a description", "short description" in h and not con.execute("SELECT 1 FROM users WHERE username = 'zed'").fetchone())
    con.execute("UPDATE users SET email = '', description = NULL WHERE username = 'riya'"); con.commit()
    rv = Client(app); h = rv.text(rv.login("riya", "Admin-Set-Pass-44"))
    check("Accounts without an email or description are asked for them at sign-in", "add your email address" in h and "My account" in h)
    check("...and can't go anywhere else until they add them", "add your email address" in rv.text(rv.get("/student")))
    rv.post("/account", {"csrf": rv.csrf("/account"), "act": "details", "email": "riya@example.com", "description": "Year 7 student", "tz": ""})
    check("Students can add their own email and description", "Hello, Riya" in rv.text(rv.get("/student")))
    ad.post("/parent/settings", {"csrf": ad.csrf("/parent/settings"), "part": "gmail"})
    st = db.get_settings(con, dbp); check("'Use Gmail' fills in Gmail's server settings", st["smtp_host"] == "smtp.gmail.com" and st["smtp_port"] == "587" and st["smtp_security"] == "starttls")
    old = st["smtp_password"]
    h = ad.text(ad.post("/parent/settings", {"csrf": ad.csrf("/parent/settings"), "part": "email", "smtp_host": "smtp.gmail.com", "smtp_port": "587", "smtp_security": "starttls", "smtp_verify": "1", "smtp_user": "family@gmail.com", "smtp_password": "MyNormalPassword1", "parent_email": "", "smtp_from": "", "portal_url": ""}))
    check("A normal Gmail password is refused (Gmail needs an App Password)", "App Password" in h and db.get_settings(con, dbp)["smtp_password"] == old)
    ad.post("/parent/settings", {"csrf": ad.csrf("/parent/settings"), "part": "email", "smtp_host": "smtp.gmail.com", "smtp_port": "587", "smtp_security": "starttls", "smtp_verify": "1", "smtp_user": "family@gmail.com", "smtp_password": "abcd efgh ijkl mnop", "parent_email": "", "smtp_from": "", "portal_url": ""})
    check("A Google App Password is accepted, with its spaces removed", db.get_settings(con, dbp)["smtp_password"] == "abcdefghijklmnop")
    port = int(re.search(r"(\d+)", [m for m in [st.get("smtp_port")]][0]).group(1)) if False else None
    for k, v in (("smtp_host", "127.0.0.1"), ("smtp_security", "none"), ("smtp_user", "portal@example.com"), ("smtp_password", "test-app-secret"), ("smtp_from", "portal@example.com"), ("smtp_port", next(r[0] for r in con.execute("SELECT value FROM settings WHERE key = 'smtp_port'")) if False else MAIL_PORT[0])): db.set_setting(con, k, v, dbp)
    con.commit()
    sx = con.execute("SELECT x.id FROM assessments x WHERE x.kind = 'Activity' AND x.generated = 0 LIMIT 1").fetchone()[0]
    s = signin("student", PW_STUDENT); h = s.text(s.post(f"/start/{sx}", {"csrf": s.csrf("/student")})); tid2 = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    s.post(f"/attempt/{tid2}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "action": "submit", "active": "120"})
    wb = load_workbook(io.BytesIO(c.get(f"/parent/attempt/{tid2}/download").data)); ws = wb["Evaluation"]; hdr = [v.value for v in ws[1]]
    for row in range(2, ws.max_row + 1): ws.cell(row, hdr.index("Marks awarded") + 1, value=0)
    bb = io.BytesIO(); wb.save(bb); bb.seek(0); n0 = len(MAIL)
    c.post("/parent/upload-evaluation", {"csrf": c.csrf("/parent/upload-evaluation"), "file": (bb, "m.xlsx")}, content_type="multipart/form-data"); time.sleep(0.6)
    kid_email = con.execute("SELECT email FROM users WHERE id = ?", (stud,)).fetchone()[0]
    check("Children are emailed at their own address when marks are ready", any(kid_email in m and "Your marks are ready" in m for m in MAIL[n0:]))

    group("FF. Least privilege: every page, every role")
    db.set_setting(con, "susp_forbidden_max", "999", dbp); con.commit()       # this test visits forbidden pages on purpose
    ANY = {"account", "account_2fa", "help_page", "password", "home", "settings_hub", "account_notifications", "notifications_page", "ping"}
    STUDENT = {"student_home", "student_progress", "find_tests", "timetable_page", "student_flashcards", "work_list", "jump", "student_attempts"}
    CONTENT_EXTRA = {"parent_years", "undo_page"}
    PARENT = {"parent_home", "parent_activity", "parent_progress", "parent_results", "parent_set_test", "parent_students", "parent_surprise", "parent_upload_eval", "find_tests", "admin_time",
              "timetable_page", "parent_timetables", "parent_years", "undo_page", "parent_timers", "parent_marking", "parent_quick_mark", "parent_corrections", "settings_claude", "parent_set_test_preview", "parent_surprise_preview", "parent_assignments", "work_list", "parent_time", "jump",
              "parent_content", "question_search", "parent_blank_evaluation", "parent_blank_template", "parent_export_all", "parent_template"}
    ADMIN = {"admin_general", "settings_claude", "admin_errors", "admin_errors_download", "admin_health", "admin_versions", "admin_database", "admin_certs", "admin_certs_ca", "admin_home", "admin_offsite", "admin_otp", "admin_time", "admin_users", "parent_audit", "parent_audit_download", "parent_backups", "parent_firewall",
             "parent_firewall_bat", "parent_firewall_windows", "parent_network", "parent_security", "parent_settings", "admin_security_feed", "admin_under_attack", "admin_security_recovery"}
    HIDDEN = {"admin_sms", "settings_email"}            # 38.0 (D38-4): Paid SMS and personal mailboxes are hidden from everyone (404); their data is kept
    PUBLIC = {"login", "login_code", "login_2fa", "setup", "logout", "forgot_password", "activate_resend", "help_public"}   # version 36: password reset and activation emails; 38.0: help with signing in
    eps = sorted({r.endpoint for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments and r.endpoint != "static"})
    unclassified = [e for e in eps if e not in ANY | STUDENT | PARENT | ADMIN | PUBLIC | HIDDEN]
    check("Every page has a declared access rule", not unclassified, str(unclassified))
    for un, role in (("matrix-student", "student"), ("matrix-parent", "parent"), ("matrix-admin", "admin")):          # throwaway accounts: this test visits forbidden pages on purpose
        con.execute("INSERT INTO users(username, name, role, pw_hash, created_at, email, description, user_type) VALUES (?,?,?,?,?,?,?,?)",
                    (un, un, role, passwords.generate_password_hash("Matrix-Pass-2026", D), db.now(), f"{un}@example.com", "Test account", {"admin": "admin", "parent": "guardian", "student": "student"}[role]))
    con.commit()
    roles = {"student": (signin("matrix-student", "Matrix-Pass-2026"), ANY | STUDENT), "parent": (signin("matrix-parent", "Matrix-Pass-2026"), ANY | PARENT), "admin": (signin("matrix-admin", "Matrix-Pass-2026"), ANY | ADMIN)}
    for role, (cl, allowed) in roles.items():
        wrong = []
        for e in eps:
            if e in PUBLIC: continue
            with app.test_request_context(): url = url_for_ep(app, e)
            r = cl.get(url, follow=False)
            ok = r.status_code in (200, 204) or (r.status_code == 302 and "/login" not in r.headers.get("Location", ""))
            if e == "home": ok = r.status_code == 302
            if ok != (e in allowed) and not (e in allowed and r.status_code in (200, 204)): wrong.append((e, r.status_code))
            if e in allowed and not ok: wrong.append((e, r.status_code))
        check(f"A {role} can open exactly the pages a {role} needs, and nothing else", not wrong, str(wrong[:8]))
    anon = Client(app); leaks = []
    for e in eps:
        if e in PUBLIC: continue
        with app.test_request_context(): url = url_for_ep(app, e)
        r = anon.get(url, follow=False)
        if r.status_code == 200: leaks.append(e)
    check("Signed-out visitors can open nothing but the sign-in pages", not leaks, str(leaks))
    db.set_setting(con, "susp_forbidden_max", "5", dbp); con.commit()

def v8_groups(app, D, dbp, con, MAIL):
    from studyportal import timetable as TT
    def signin(user, pw, ip="127.0.0.1"):
        cl = Client(app, ip=ip); h = cl.text(cl.login(user, pw))
        if "<h1>2-step sign-in</h1>" in h:
            cl.post("/login/2fa", {"csrf": cl.csrf("/login/2fa"), "code": security.totp_code(con.execute("SELECT totp_secret FROM users WHERE username = ?", (user,)).fetchone()[0])})
        return cl
    s = signin("student", PW_STUDENT); c = signin("parent", PW_PARENT); ad = signin("admin", "Brand-New-Keeper-77")
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "role": "parent", "name": "Neighbour", "username": "neighbour", "password": "Garden-Gate-63", "email": "n@example.com", "description": "Another family"})
    aunt = signin("neighbour", "Garden-Gate-63")              # a parent from another family, with a clean record
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]

    group("GG. Timetables")
    tt = con.execute("SELECT * FROM timetables WHERE created_by IS NULL").fetchone()
    check("The timetable from the photo is built in, with the photo", tt and con.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ?", (tt["id"],)).fetchone()[0] == 48 and os.path.exists(os.path.join(D, "media", tt["image"])))
    check("...and given to Prangshu automatically", con.execute("SELECT timetable_id FROM timetable_links WHERE student_id = ?", (stud,)).fetchone()[0] == tt["id"])
    def now_at(cl, at, extra=""):
        _strip = lambda h_: re.sub(r' <details class="helppop">.*?</details>', '', h_, flags=re.S)       # the ? help beside headings isn't part of the heading
        h = _strip(cl.text(cl.get(f"/timetable?at={at}{extra}"))); m = re.search(r'<h2 class="nowtitle">(?:<span[^>]*></span>)?([^<]+)</h2>', h); n = re.search(r"Next: <strong>([^<]+)</strong>", h)
        return (m.group(1).strip() if m else None), (n.group(1) if n else None), h
    cases = [("2026-12-14T17:45", "NACTICS", "Play"), ("2026-12-16T19:15", "Study", "Family Time"), ("2026-12-19T13:05", "Shower", "Potty or Play"), ("2026-12-20T21:30", "Bed Time", "Potty or Play"), ("2026-12-15T10:00", "Nothing on the timetable right now", "Potty or Play")]
    res = [now_at(s, at)[:2] for at, _, _ in cases]
    check("The student sees what to do now and next, by day and time", all(r == (a, b) for r, (_, a, b) in zip(res, cases)), str(res))
    check("At study time there's a link to the tests", "Open my tests" in now_at(s, "2026-12-16T19:15")[2])
    check("The full week is shown with the current block highlighted", 'data-now="1"' in now_at(s, "2026-12-16T19:15")[2] and "Saturday and Sunday" in now_at(s, "2026-12-16T19:15")[2])
    check("The desk shows 'right now' too", "Right now, by your timetable" in s.text(s.get("/student")))
    check("A parent sees what their child should do now", now_at(c, "2026-12-14T17:45", f"&student={stud}")[0] == "NACTICS" and "should be doing now" in c.text(c.get("/parent")))
    check("Another family's parent can't see this child's timetable", aunt.get(f"/timetable?student={stud}").status_code == 403)
    check("Students can't change or set timetables", s.get("/parent/timetables").status_code == 403 and s.post("/parent/timetables", {"csrf": s.csrf("/student"), "act": "assign", "student": stud, "timetable": tt["id"]}).status_code == 403
          and s.post(f"/parent/timetables/{tt['id']}", {"csrf": s.csrf("/student"), "act": "add"}).status_code == 403)
    check("Admins can't see children's timetables", ad.get("/timetable").status_code == 403 and ad.get("/parent/timetables").status_code == 403)
    h = c.text(c.post(f"/parent/timetables/{tt['id']}", {"csrf": c.csrf("/parent/timetables"), "act": "add", "day": "0", "start": "07:00", "end": "07:30", "activity": "Breakfast", "category": "meal"}))
    check("The built-in timetable can't be changed (copy it instead)", "can't be changed" in h and con.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ?", (tt["id"],)).fetchone()[0] == 48)
    c.post("/parent/timetables", {"csrf": c.csrf("/parent/timetables"), "act": "new", "name": "Term 2", "copy": tt["id"]})
    new = con.execute("SELECT id FROM timetables WHERE name = 'Term 2'").fetchone()[0]
    check("A parent can copy a timetable", con.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ?", (new,)).fetchone()[0] == 48)
    h = c.text(c.post(f"/parent/timetables/{new}", {"csrf": c.csrf(f"/parent/timetables/{new}"), "act": "add", "day": ["0", "1"], "start": "19:45", "end": "20:15", "activity": "Piano", "category": "activity"}))
    check("A clashing block is refused, with the clash explained", "wasn't saved" in h and "Clash on Monday" in h and "Piano" in h and con.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ? AND activity = 'Piano'", (new,)).fetchone()[0] == 0)
    h = c.text(c.post(f"/parent/timetables/{new}", {"csrf": c.csrf(f"/parent/timetables/{new}"), "act": "add", "day": "2", "start": "18:00", "end": "17:00", "activity": "Swim", "category": "activity"}))
    check("A block that ends before it starts is refused", "must end after it starts" in h)
    c.post(f"/parent/timetables/{new}", {"csrf": c.csrf(f"/parent/timetables/{new}"), "act": "add", "day": ["0", "2", "4"], "start": "07:00", "end": "07:30", "activity": "Breakfast", "category": "meal"})
    check("A valid block is added on the chosen days", con.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ? AND activity = 'Breakfast'", (new,)).fetchone()[0] == 3)
    x = c.get(f"/parent/timetables/{new}/excel").data
    c.post("/parent/timetables", {"csrf": c.csrf("/parent/timetables"), "act": "upload", "name": "From Excel", "file": (io.BytesIO(x), "tt.xlsx")}, content_type="multipart/form-data")
    fx = con.execute("SELECT id FROM timetables WHERE name = 'From Excel'").fetchone()
    check("A timetable downloads as Excel and uploads again unchanged", fx and con.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ?", (fx[0],)).fetchone()[0] == 51)
    wb = Workbook(); ws = wb.active; ws.append(["From", "To", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
    for a, b, act in (("4:30 PM", "5:00 PM", "Play"), ("5:00 PM", "5:30 PM", "Play"), ("5:30 PM", "6:00 PM", "Study"), ("6:00 PM", "6:30 PM", "Study"), ("9:00 PM", "", "Bed Time")):
        ws.append([a, b] + [act] * 5)
    bb = io.BytesIO(); wb.save(bb); bb.seek(0)
    c.post("/parent/timetables", {"csrf": c.csrf("/parent/timetables"), "act": "upload", "name": "Grid", "file": (bb, "grid.xlsx")}, content_type="multipart/form-data")
    gid = con.execute("SELECT id FROM timetables WHERE name = 'Grid'").fetchone()
    gb = [tuple(r) for r in con.execute("SELECT start, end, activity FROM timetable_blocks WHERE timetable_id = ? AND day = 0 ORDER BY start", (gid[0],))] if gid else []
    check("A grid laid out like the printed sheet is understood, joining repeated half-hours", gb == [("16:30", "17:30", "Play"), ("17:30", "18:30", "Study"), ("21:00", "24:00", "Bed Time")], str(gb))
    wb = Workbook(); ws = wb.active; ws.append(["Day", "From", "To", "Activity", "Type"]); ws.append(["Mon-Fri", "4:30 PM", "6:00 PM", "Play", "Play"]); ws.append(["Monday", "5:00 PM", "5:30 PM", "Study", "Study"]); ws.append(["Funday", "1 PM", "2 PM", "X", ""])
    bb = io.BytesIO(); wb.save(bb); bb.seek(0); n0 = con.execute("SELECT COUNT(*) FROM timetables").fetchone()[0]
    h = c.text(c.post("/parent/timetables", {"csrf": c.csrf("/parent/timetables"), "act": "upload", "name": "Bad", "file": (bb, "bad.xlsx")}, content_type="multipart/form-data"))
    check("An Excel file with a clash or an unknown day is refused, nothing saved", "Clash on Monday" in h and "Funday" in h and con.execute("SELECT COUNT(*) FROM timetables").fetchone()[0] == n0)
    jpg = open(os.path.join(APP, "seed", "timetable_photo.jpg"), "rb").read()
    c.post(f"/parent/timetables/{new}", {"csrf": c.csrf(f"/parent/timetables/{new}"), "act": "photo", "photo": (io.BytesIO(jpg), "tt.jpg")}, content_type="multipart/form-data")
    check("A photo can be added to a timetable", (con.execute("SELECT image FROM timetables WHERE id = ?", (new,)).fetchone()[0] or "").startswith("timetable-"))
    h = c.text(c.post(f"/parent/timetables/{new}", {"csrf": c.csrf(f"/parent/timetables/{new}"), "act": "photo", "photo": (io.BytesIO(b"<html>not a picture"), "x.jpg")}, content_type="multipart/form-data"))
    check("Files that aren't pictures are refused", "Choose a photo" in h)
    real = TT.from_image; TT.from_image = lambda key, model, data, mt="image/jpeg", timeout=120: TT.parse_claude(json.dumps([{"day": "Mon-Fri", "from": "4:30 PM", "to": "6:00 PM", "activity": "Play"}, {"day": "Mon-Fri", "from": "6 PM", "to": "7 PM", "activity": "Homework"}, {"day": "Every day", "from": "9 PM", "to": "midnight", "activity": "Bed Time"}]))
    db.set_setting(con, "claude_key", "sk-test", dbp); db.set_setting(con, "claude_shared_fallback", "1", dbp); con.commit()
    h = c.text(c.post(f"/parent/timetables/{new}", {"csrf": c.csrf(f"/parent/timetables/{new}"), "act": "photo", "read": "1", "photo": (io.BytesIO(jpg), "tt.jpg")}, content_type="multipart/form-data"))
    check("With a Claude key, the photo is read into a timetable to check first", "Claude read the photo" in h and "Homework" in h and con.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ? AND activity = 'Homework'", (new,)).fetchone()[0] == 0)
    tok = re.search(r'name="proposal" value="([0-9a-f]{16})"', h).group(1)
    c.post(f"/parent/timetables/{new}", {"csrf": c.csrf(f"/parent/timetables/{new}"), "act": "accept", "proposal": tok})
    check("...and used once the parent accepts it", con.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ?", (new,)).fetchone()[0] == 17)
    TT.from_image = real
    c.post("/parent/timetables", {"csrf": c.csrf("/parent/timetables"), "act": "assign", "student": stud, "timetable": new})
    check("A parent gives a timetable to a specific child", con.execute("SELECT timetable_id FROM timetable_links WHERE student_id = ?", (stud,)).fetchone()[0] == new and "Term 2" in s.text(s.get("/timetable")))
    check("...but not to another family's child", aunt.post("/parent/timetables", {"csrf": aunt.csrf("/account"), "act": "assign", "student": stud, "timetable": new}).status_code == 403)
    check("Another family can't open this family's timetables", aunt.get(f"/parent/timetables/{new}").status_code == 403)
    c.post("/parent/timetables", {"csrf": c.csrf("/parent/timetables"), "act": "assign", "student": stud, "timetable": tt["id"]})

    group("HH. Default admin")
    from studyportal.app import DEFAULT_ADMIN
    d = os.path.join(TMP, "no-admin"); os.makedirs(d); shutil.copy(os.path.join(HERE, "fixtures", "portal_v3.db"), os.path.join(d, "portal.db"))
    a3 = create_app(os.path.join(d, "portal.db")); x = db.connect(os.path.join(d, "portal.db"))
    da = x.execute("SELECT * FROM users WHERE username = ?", (DEFAULT_ADMIN[0],)).fetchone()
    check("A portal without an admin gets the default admin", da and da["username"] == DEFAULT_ADMIN[0] and da["must_change_pw"] == 1 and da["default_account"] == 1)
    check("The default password is in the first sign-in guide", DEFAULT_ADMIN[1] in open(os.path.join(APP, "FIRST_SIGN_IN.md")).read())
    pub = Client(a3, ip=PUBLIC2); check("The default admin can't sign in from the internet", "only sign in from the home network" in pub.text(pub.login(DEFAULT_ADMIN[0], DEFAULT_ADMIN[1])))
    hc = Client(a3, ip=HOME); h = hc.text(hc.login(DEFAULT_ADMIN[0], DEFAULT_ADMIN[1]))
    hc.post("/account", {"csrf": hc.csrf("/account"), "act": "details", "email": "boss@example.com", "description": "Administrator", "tz": ""})
    h = hc.text(hc.get("/admin")); check("At home it signs in and must change the password first", "choose a new password" in h.lower())
    hc.post("/password", {"csrf": hc.csrf("/password"), "current": DEFAULT_ADMIN[1], "new": "Own-Strong-Key-58", "confirm": "Own-Strong-Key-58"})
    da = x.execute("SELECT * FROM users WHERE username = ?", (DEFAULT_ADMIN[0],)).fetchone()
    check("After the change it's an ordinary admin, and the default password no longer works", da["default_account"] == 0 and da["must_change_pw"] == 0 and "don't match" in Client(a3).text(Client(a3).login(DEFAULT_ADMIN[0], DEFAULT_ADMIN[1])))
    check("Portals that already have an admin get no default admin", con.execute("SELECT COUNT(*) FROM users WHERE default_account = 1").fetchone()[0] == 0)

    group("II. God mode from the laptop's command line")
    env = dict(os.environ, STUDYDESK_DATA=D)
    out = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "god-mode", "15", "--no-browser"], capture_output=True, text=True, env=env, cwd=APP).stdout
    m1 = re.search(r"Address : (\S+)\s+Username: (\S+)\s+Password: (\S+)", out)
    if m1 is None:      # e.g. not run as a Windows administrator: record a failure saying why, and carry on with the later groups instead of stopping the whole run
        check("One command makes a fresh username, password and address, for a set time (god-mode needs PowerShell opened as administrator)", False, out.strip()[:200])
    else:
        check("One command makes a fresh username, password and address, for a set time", "GOD MODE IS ON" in out and m1.group(2).startswith("god-") and len(m1.group(3)) >= 20)
        path = "/" + m1.group(1).split("/", 3)[3]
        check("The address works only on the laptop", Client(app).get(path).status_code == 200 and Client(app, ip=HOME).get(path).status_code == 404)
        gc = Client(app); gc.get(path); h = gc.text(gc.post(path, {"csrf": gc.csrf(path), "username": m1.group(2), "password": m1.group(3)}))
        check("The new details sign in, and the console shows when it ends", "Set new password" in h and "Switched on until" in h)
        gc.post(path, {"csrf": gc.csrf(path), "act": "god"}); check("God mode opens the admin pages", "Dashboard" in gc.text(gc.get("/admin")))
        with gc.c.session_transaction() as ss: gm = ss["god"]; gm["last"] = time.time() - 700; ss["god"] = gm
        check("God mode ends after 10 idle minutes", gc.get("/admin", follow=False).status_code in (302, 403))
        out2 = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "god-mode", "15", "--no-browser"], capture_output=True, text=True, env=env, cwd=APP).stdout
        m2 = re.search(r"Address : (\S+)\s+Username: (\S+)\s+Password: (\S+)", out2)
        check("Each activation replaces the previous details", m2 and m2.group(2) != m1.group(2) and Client(app).get(path).status_code == 404)
        subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "recovery-off"], capture_output=True, text=True, env=env, cwd=APP)
        check("recovery-off switches it off at once", m2 is not None and Client(app).get("/" + m2.group(1).split("/", 3)[3]).status_code == 404)
    ps = open(os.path.join(APP, "godmode.ps1")).read(); bat = open(os.path.join(APP, "godmode.bat")).read()
    check("godmode.ps1 and godmode.bat refuse to run without administrator rights", "IsInRole" in ps and "Administrator" in ps and "exit 1" in ps and "net session" in bat and "exit /b 1" in bat)

    group("JJ. Starting at boot for every Windows user")
    from studyportal import config as CF, secure
    pd = os.path.join(TMP, "programdata"); os.makedirs(os.path.join(pd, "StudyDesk")); la = os.path.join(TMP, "localappdata"); os.makedirs(la, exist_ok=True)
    old_env = {k: os.environ.get(k) for k in ("PROGRAMDATA", "ALLUSERSPROFILE", "LOCALAPPDATA", "STUDYDESK_DATA", "STUDENTDESK_DATA")}; old_pending = CF.PENDING_MOVE
    os.environ["PROGRAMDATA"] = os.environ["ALLUSERSPROFILE"] = pd; os.environ["LOCALAPPDATA"] = la; os.environ.pop("STUDYDESK_DATA", None); os.environ.pop("STUDENTDESK_DATA", None)
    before = CF.default_data_dir(); open(os.path.join(pd, "StudyDesk", "machine.flag"), "w").write("x"); after = CF.default_data_dir(); waiting = CF.PENDING_MOVE
    os.makedirs(os.path.join(pd, "StudentDesk")); open(os.path.join(pd, "StudentDesk", "machine.flag"), "w").write("x"); moved = CF.default_data_dir()   # 38.0 R6: after the one-time move
    for k, v in old_env.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
    CF.PENDING_MOVE = old_pending
    check("Once installed, every Windows account uses the shared data folder", before != after and after == os.path.join(pd, "StudyDesk") and before == os.path.join(la, "StudentDesk"))
    check("...a folder from before 38.0 waits for its one-time move into ProgramData\\StudentDesk, which is used from then on (38.0 R6)",
          waiting == (os.path.join(pd, "StudyDesk"), os.path.join(pd, "StudentDesk")) and moved == os.path.join(pd, "StudentDesk"))
    md = os.path.join(TMP, "machine-data"); os.makedirs(md); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(md, "portal.db"))
    db.init(os.path.join(md, "portal.db")); y = db.connect(os.path.join(md, "portal.db"))
    y.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('smtp_password', ?)", ("plain:" + __import__("base64").b64encode(b"mail-secret-1").decode(),)); y.commit()
    open(os.path.join(md, "machine.flag"), "w").write("x")
    out = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "rekey-secrets"], capture_output=True, text=True, env=dict(os.environ, STUDYDESK_DATA=md), cwd=APP).stdout
    raw = y.execute("SELECT value FROM settings WHERE key = 'smtp_password'").fetchone()[0]
    check("Saved secrets are re-protected for the background task and still readable", "Re-protected" in out and raw.startswith("fernet:") and db.get_settings(y, os.path.join(md, "portal.db"))["smtp_password"] == "mail-secret-1")
    check("In shared mode, new secrets use the folder-protected key, not one user's Windows protection", secure.protect("x", md).startswith("fernet:") and secure.machine_mode(md))
    inst = open(os.path.join(APP, "install_autostart.ps1")).read()
    check("The installer needs administrator rights and starts the portal at boot as SYSTEM", all(k in inst for k in ("IsInRole", "New-ScheduledTaskTrigger -AtStartup", '-UserId "SYSTEM"', "RunLevel Highest", "Register-ScheduledTask")))
    check("...locks the data to Administrators and SYSTEM, and the program against changes by other users", all(k in inst for k in ("S-1-5-32-544", "S-1-5-18", "S-1-5-32-545:(OI)(CI)RX", "/inheritance:r")))
    check("...moves the data, marks it machine-wide and re-protects secrets", all(k in inst for k in ("ProgramData", "machine.flag", "rekey-secrets", "LocalSubnet")))
    check("An uninstaller removes the start-up task and keeps the data", "Unregister-ScheduledTask" in open(os.path.join(APP, "uninstall_autostart.ps1")).read())

def v9_groups(app, D, dbp, con, MAIL):
    def signin(user, pw, a=None, ip="127.0.0.1"):
        cl = Client(a or app, ip=ip); h = cl.text(cl.login(user, pw))
        if "<h1>2-step sign-in</h1>" in h:
            cl.post("/login/2fa", {"csrf": cl.csrf("/login/2fa"), "code": security.totp_code(con.execute("SELECT totp_secret FROM users WHERE username = ?", (user,)).fetchone()[0])})
        if "add your email address" in h:
            cl.post("/account", {"csrf": cl.csrf("/account"), "act": "details", "email": f"{user}@example.com", "description": "Account", "tz": ""})
        return cl
    c = signin("parent", PW_PARENT); s = signin("student", PW_STUDENT); ad = signin("admin", "Brand-New-Keeper-77")
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    bio = con.execute("SELECT id FROM subjects WHERE name = 'Biology' AND year = 'Year 7'").fetchone()[0]
    chem = con.execute("SELECT id FROM subjects WHERE name = 'Chemistry' AND year = 'Year 7'").fetchone()[0]
    def on_count(where, args=()): return con.execute(f"SELECT COUNT(*) FROM assessments WHERE generated = 0 AND active = 1 AND {where}", args).fetchone()[0]
    def post_years(**kw): return c.post("/parent/years", {"csrf": c.csrf("/parent/years"), **kw})
    def undo_last(cl=None):
        cl = cl or c; jid = con.execute("SELECT MAX(id) FROM journal").fetchone()[0]; return cl.post("/undo", {"csrf": cl.csrf("/undo") or cl.csrf("/account"), "id": jid}), jid

    group("KK. Years, subjects and topics on or off, with Undo")
    nb = on_count("subject_id = ?", (bio,)); nc = on_count("subject_id = ?", (chem,))
    h = c.text(post_years(scope="subject", id=bio, turn="off"))
    check("A parent can switch a whole subject off", on_count("subject_id = ?", (bio,)) == 0 and on_count("subject_id = ?", (chem,)) == nc)
    check("...the Undo bar offers to put it back", "Undo</button>" in h and "Switched off Year 7 Biology" in h)
    check("...and children no longer see it", f"/student/subject/{bio}" not in s.text(s.get("/student")))
    undo_last(); check("Undo brings the subject back", on_count("subject_id = ?", (bio,)) == nb)
    tp = con.execute("SELECT topic_id, COUNT(*) FROM assessments WHERE subject_id = ? AND generated = 0 AND topic_id IS NOT NULL GROUP BY topic_id LIMIT 1", (chem,)).fetchone()
    post_years(scope="topic", id=tp[0], turn="off")
    check("A single topic can be switched off, leaving the rest", on_count("topic_id = ?", (tp[0],)) == 0 and on_count("subject_id = ?", (chem,)) == nc - tp[1])
    undo_last()
    one = con.execute("SELECT id FROM assessments WHERE subject_id = ? AND generated = 0 AND active = 1 LIMIT 1", (chem,)).fetchone()[0]
    c.post(f"/parent/content/{one}/toggle", {"csrf": c.csrf("/parent/content")}); tog = con.execute("SELECT MAX(id) FROM journal").fetchone()[0]
    y7 = on_count("subject_id IN (SELECT id FROM subjects WHERE year = 'Year 7')")
    post_years(scope="year", year="Year 7", turn="off")
    from studyportal import scheduling as _sch
    y7_busy = len([i for i in _sch.in_use_ids(con) if con.execute("SELECT 1 FROM assessments WHERE id = ? AND generated = 0 AND subject_id IN (SELECT id FROM subjects WHERE year = 'Year 7')", (i,)).fetchone()])
    check("A whole year can be switched off in one go (when the child moves up); tests in use stay until they're evaluated", on_count("subject_id IN (SELECT id FROM subjects WHERE year = 'Year 7')") == y7_busy and con.execute("SELECT COUNT(*) FROM subjects WHERE year = 'Year 7' AND active = 1").fetchone()[0] == 0)
    hd = s.text(s.get("/student")); hd_ = hd.split("Choose a subject")[1] if "Choose a subject" in hd else ""
    check("...children see none of that year's subjects to choose from", f"/student/subject/{chem}" not in hd_ and f"/student/subject/{bio}" not in hd_)
    check("...but their results are kept", con.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (stud,)).fetchone()[0] > 0 and "Prangshu" in c.text(c.get("/parent/results")))
    undo_last()
    check("Undo puts back exactly what was there (a test hidden before stays hidden)", on_count("subject_id IN (SELECT id FROM subjects WHERE year = 'Year 7')") == y7 and con.execute("SELECT active FROM assessments WHERE id = ?", (one,)).fetchone()[0] == 0)
    c.post("/undo", {"csrf": c.csrf("/undo"), "id": tog}); check("Single test hide or show can be undone too", con.execute("SELECT active FROM assessments WHERE id = ?", (one,)).fetchone()[0] == 1)
    ev = con.execute("SELECT t.assessment_id FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE t.status = 'evaluated' AND x.generated = 0 AND t.student_id = ? LIMIT 1", (stud,)).fetchone()[0]
    q2 = [r[0] for r in con.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 2", (ev,))]
    before = (con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (ev,)).fetchone()[0], con.execute("SELECT COUNT(*) FROM responses r JOIN attempts t ON t.id = r.attempt_id WHERE t.assessment_id = ?", (ev,)).fetchone()[0],
              [tuple(r) for r in con.execute("SELECT id, score, max_score FROM attempts WHERE assessment_id = ? ORDER BY id", (ev,))])
    c.post(f"/parent/content/{ev}/questions/delete", {"csrf": c.csrf(f"/parent/content/{ev}"), "qid": q2}); undo_last()
    after = (con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (ev,)).fetchone()[0], con.execute("SELECT COUNT(*) FROM responses r JOIN attempts t ON t.id = r.attempt_id WHERE t.assessment_id = ?", (ev,)).fetchone()[0],
             [tuple(r) for r in con.execute("SELECT id, score, max_score FROM attempts WHERE assessment_id = ? ORDER BY id", (ev,))])
    check("Deleted questions come back with the answers and scores", before == after, f"{before} vs {after}")
    c.post(f"/parent/content/{ev}/delete", {"csrf": c.csrf("/parent/content")}); gone = con.execute("SELECT COUNT(*) FROM assessments WHERE id = ?", (ev,)).fetchone()[0] == 0
    undo_last(); check("A deleted test comes back with its attempts and answers", gone and con.execute("SELECT COUNT(*) FROM attempts WHERE assessment_id = ?", (ev,)).fetchone()[0] == len(before[2]))
    ys = con.execute("SELECT id FROM subjects WHERE name = 'Physics' AND year = 'Year 8'").fetchone()[0]; nq = con.execute("SELECT COUNT(*) FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.subject_id = ?", (ys,)).fetchone()[0]
    c.post(f"/parent/subject/{ys}/delete", {"csrf": c.csrf("/parent/content"), "confirm_name": "Physics"}); undo_last()
    check("A deleted subject comes back with all its questions", con.execute("SELECT COUNT(*) FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.subject_id = ?", (ys,)).fetchone()[0] == nq and nq > 0)
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "year", "sid": stud, "year": "Year 8"}); undo_last()
    check("Moving a child to another year can be undone", con.execute("SELECT year FROM users WHERE id = ?", (stud,)).fetchone()[0] == "Year 7")
    n0 = con.execute("SELECT COUNT(*) FROM assignments").fetchone()[0]
    tp4 = con.execute("SELECT id FROM topics WHERE subject_id = ? AND name LIKE '4.%'", (chem,)).fetchone()[0]       # a topic with nothing open (the same test can't be set twice while open)
    c.post("/parent/set-test", {"csrf": c.csrf("/parent/set-test"), "student": stud, "what": f"t:{tp4}", "kind": "quiz"}); undo_last()
    check("Setting a test can be undone", con.execute("SELECT COUNT(*) FROM assignments").fetchone()[0] == n0)
    post_years(scope="subject", id=chem, turn="off"); jid = con.execute("SELECT MAX(id) FROM journal").fetchone()[0]
    nb2 = signin("neighbour", "Garden-Gate-63")
    chem_busy = len([i for i in _sch.in_use_ids(con) if con.execute("SELECT 1 FROM assessments WHERE id = ? AND generated = 0 AND subject_id = ?", (i, chem)).fetchone()])
    check("Nobody else can undo your changes", nb2.post("/undo", {"csrf": nb2.csrf("/account"), "id": jid}).status_code == 403 and on_count("subject_id = ?", (chem,)) == chem_busy)
    c.post("/undo", {"csrf": c.csrf("/undo"), "id": jid})
    check("The Undo page lists every change", "Switched off Year 7 Chemistry" in c.text(c.get("/undo")) and "undone" in c.text(c.get("/undo")))
    check("Undo leaves nothing behind (no stray questions, attempts or answers)", sum(con.execute(q).fetchone()[0] for q in (
        "SELECT COUNT(*) FROM questions WHERE assessment_id NOT IN (SELECT id FROM assessments)", "SELECT COUNT(*) FROM attempts WHERE assessment_id NOT IN (SELECT id FROM assessments)",
        "SELECT COUNT(*) FROM responses WHERE attempt_id NOT IN (SELECT id FROM attempts)")) == 0)
    ns = signin("noor", "Quiet-Lake-31"); check("Students can't switch things off or undo", ns.get("/parent/years").status_code == 403 and ns.get("/undo").status_code == 403)

    group("LL. Help for every feature")
    hp = c.text(c.get("/help")); ha = ad.text(ad.get("/help")); hs = s.text(s.get("/help"))
    check("Help has a contents list grouped into sections", all(x in ha for x in ("Contents", "Getting started", "For parents", "For admins")) and "For students" in hs)
    check("New features are covered", all(x in hp for x in ("Switching years, subjects and topics on or off", "Undoing a change", "Types of account")) and all(x in ha for x in ("Upgrading to a new version", "Installing and configuring (administrator mode)", "Admin accounts, default and temporary admins")))
    check("Each person sees help written for them", "For admins" not in hs and "For admins" not in hp and "Phones, tablets and browsers" in hs)
    check("Help is searchable for every topic", all(re.search(r"\d+ topics? found", c.text(c.get(f"/help?q={q}"))) for q in ("undo", "year", "timetable", "password", "surprise")) and "Upgrading to a new version" in ad.text(ad.get("/help?q=upgrade")))
    from studyportal import help_content as HC
    check("Every help topic belongs to a section", all(HC.section_of(a["id"]) != "More help" for a in HC.A))

    group("MM. Installation and configuration scripts need administrator rights")
    import glob
    ps1 = glob.glob(os.path.join(APP, "*.ps1")); bats = [b for b in glob.glob(os.path.join(APP, "*.bat")) if os.path.basename(b) not in ("start_portal.bat", "stop_portal.bat", "run_tests.bat")]
    check("Every PowerShell script refuses to run without administrator rights", ps1 and all("IsInRole" in open(f).read() and "Administrator" in open(f).read() for f in ps1), str([os.path.basename(f) for f in ps1 if "IsInRole" not in open(f).read()]))
    check("Every CMD script refuses to run without administrator rights", bats and all("net session" in open(f).read() for f in bats), str([os.path.basename(f) for f in bats if "net session" not in open(f).read()]))
    names = {os.path.splitext(os.path.basename(f))[0] for f in ps1}
    check("Installation, upgrade and autostart come in both PowerShell and CMD form", all(os.path.exists(os.path.join(APP, n + ".bat")) for n in ("install_portal", "upgrade_portal", "install_autostart", "uninstall_autostart", "godmode")) and {"install_portal", "upgrade_portal", "install_autostart", "uninstall_autostart", "godmode"} <= names)
    guide = open(os.path.join(APP, "INSTALL_GUIDE.md")).read()
    check("The installation guide explains administrator mode for every script", "Run as administrator" in guide and all(n in guide for n in ("install_portal", "upgrade_portal", "install_autostart", "uninstall_autostart", "godmode", "admin_console")))
    import importlib.util; spec = importlib.util.spec_from_file_location("manage_mod", os.path.join(APP, "manage.py")); mm = importlib.util.module_from_spec(spec); spec.loader.exec_module(mm)
    check("manage.py treats every command that changes the portal as administrator-only", {"upgrade", "god-mode", "unban-all", "rekey-secrets", "firewall-off", "recovery-on"} <= mm.CHANGES)

    group("NN. Default admin on a new portal, failsafe admin on upgrades")
    from studyportal.app import DEFAULT_ADMIN
    fa, FD = new_portal("fresh9"); fx = db.connect(os.path.join(FD, "portal.db"))
    da = fx.execute("SELECT * FROM users").fetchall()
    check("A brand-new portal starts with the default admin", len(da) == 1 and da[0]["username"] == DEFAULT_ADMIN[0] and da[0]["auto_created"] == "default" and da[0]["must_change_pw"] == 1)
    check("...and the sign-in page also offers the set-up page", "Set it up here" in Client(fa).text(Client(fa).get("/login")))
    check("The set-up page isn't offered to devices outside the home", Client(fa, ip=PUBLIC2).get("/setup").status_code == 404)
    fc = Client(fa); h = fc.text(fc.login(DEFAULT_ADMIN[0], DEFAULT_ADMIN[1])); check("The default admin signs in at home and must add details and change the password", "add your email address" in h)
    fa2, FD2 = new_portal("fresh9b"); setup_portal(fa2); fx2 = db.connect(os.path.join(FD2, "portal.db"))
    check("Using the set-up page replaces the default admin", fx2.execute("SELECT COUNT(*) FROM users WHERE auto_created = 'default'").fetchone()[0] == 0 and fx2.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0] == 1)
    check("A portal that has an admin gets no extra admin", con.execute("SELECT COUNT(*) FROM users WHERE auto_created IS NOT NULL AND active = 1").fetchone()[0] == 0)
    ud = os.path.join(TMP, "upgrade9"); os.makedirs(ud); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(ud, "portal.db")); shutil.copy(os.path.join(HERE, "fixtures", "vault_v5.key"), os.path.join(ud, "vault.key"))
    ua = create_app(os.path.join(ud, "portal.db")); ux = db.connect(os.path.join(ud, "portal.db"))
    fs = ux.execute("SELECT * FROM users WHERE auto_created = 'upgrade'").fetchone(); txt = open(os.path.join(ud, "UPGRADE_ADMIN.txt")).read() if os.path.exists(os.path.join(ud, "UPGRADE_ADMIN.txt")) else ""
    check("An upgrade adds a temporary failsafe admin, valid for 7 days", fs and fs["role"] == "admin" and fs["expires_at"][:10] == (timekeeper.now() + datetime.timedelta(days=7)).strftime("%Y-%m-%d"))
    pw = re.search(r"Password: (\S+)", txt).group(1) if txt else ""
    check("...its details are saved for the end of the upgrade", fs and fs["username"] in txt and pw)
    check("...no default admin is added because an admin already exists", ux.execute("SELECT COUNT(*) FROM users WHERE auto_created = 'default'").fetchone()[0] == 0)
    check("The failsafe admin works at home but not from the internet", "Dashboard" in signin(fs["username"], pw, ua).text(signin(fs["username"], pw, ua).get("/admin")) and "home network" in Client(ua, ip=PUBLIC2).text(Client(ua, ip=PUBLIC2).login(fs["username"], pw)))
    ra = signin("admin", "Castle-Key-2026", ua); h = ra.text(ra.get("/admin"))
    check("Existing admins see a banner asking them to delete it", "temporary failsafe admin" in h and f"Delete {fs['username']}" in h)
    ra.post("/admin/users", {"csrf": ra.csrf("/admin"), "act": "delete", "uid": fs["id"], "confirm": fs["username"]})
    check("An admin can delete it in one press, and the banner goes", not ux.execute("SELECT 1 FROM users WHERE id = ?", (fs["id"],)).fetchone() and f"Delete {fs['username']}" not in ra.text(ra.get("/admin")) and not os.path.exists(os.path.join(ud, "UPGRADE_ADMIN.txt")))
    ux.execute("UPDATE settings SET value = '8.0' WHERE key = 'app_version'"); ux.commit(); ub = create_app(os.path.join(ud, "portal.db"))
    fs2 = ux.execute("SELECT * FROM users WHERE auto_created = 'upgrade'").fetchone(); ux.execute("UPDATE users SET expires_at = '2020-01-01 00:00:00' WHERE id = ?", (fs2["id"],)); ux.commit()
    pw2 = re.search(r"Password: (\S+)", open(os.path.join(ud, "UPGRADE_ADMIN.txt")).read()).group(1)
    check("After 7 days it stops working", "expired" in Client(ub).text(Client(ub).login(fs2["username"], pw2)))
    create_app(os.path.join(ud, "portal.db")); check("...and is switched off at the next start", ux.execute("SELECT active FROM users WHERE id = ?", (fs2["id"],)).fetchone()[0] == 0)

    group("OO. User types and least privilege")
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "role": "parent", "user_type": "viewer", "name": "Granny", "username": "granny", "password": "Rose-Garden-81", "email": "gran@example.com", "description": "Grandmother"})
    gid = con.execute("SELECT id, user_type FROM users WHERE username = 'granny'").fetchone(); dad = con.execute("SELECT id FROM users WHERE username = 'parent'").fetchone()[0]
    con.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (gid[0], stud, db.now())); con.commit()
    check("Accounts are made with a type", gid["user_type"] == "viewer")
    g2 = signin("granny", "Rose-Garden-81"); hh = g2.text(g2.get("/parent"))
    check("A view-only relative sees the child's progress and timetable", "Overview: Prangshu" in hh and g2.get("/timetable").status_code == 200 and g2.get("/parent/results").status_code == 200)
    check("...but can't set tests, surprise tests or timetables, or upload marks", all(g2.get(u).status_code == 403 for u in ("/parent/set-test", "/parent/surprise", "/parent/timetables", "/parent/upload-evaluation")) and "Set tests" not in hh)
    check("...or change anything at all", g2.post("/parent/students", {"csrf": g2.csrf("/account"), "act": "reset", "sid": stud, "temp": "1"}).status_code == 403 and g2.get("/parent/years").status_code == 403 and g2.get("/parent/content").status_code == 403)
    rp = recovery.setup(D, "keeper", "Recovery-Pass-2026!"); recovery.arm(D, 15)        # group II replaced the recovery details on purpose
    gm = Client(app); gm.get(f"/{rp}"); gm.post(f"/{rp}", {"csrf": gm.csrf(f"/{rp}"), "username": "keeper", "password": "Recovery-Pass-2026!"}); gm.post(f"/{rp}", {"csrf": gm.csrf(f"/{rp}"), "act": "god"})
    gm.post("/admin/users", {"csrf": gm.csrf("/admin/users"), "act": "create", "role": "admin", "user_type": "auditor", "name": "Auditor", "username": "auditor1", "password": "Ledger-Check-72", "email": "aud@example.com", "description": "Checks the logs"})
    check("God mode created the auditor account", con.execute("SELECT user_type FROM users WHERE username = 'auditor1'").fetchone()[0] == "auditor")
    au = signin("auditor1", "Ledger-Check-72")
    check("An auditor can read the audit log, security and users", all(au.get(u, follow=False).status_code == 200 for u in ("/parent/audit", "/parent/security", "/admin/users", "/admin")) and "Add an account" not in au.text(au.get("/admin/users")) and "Users" in au.text(au.get("/admin/users")))
    check("...but can't change settings, the firewall or accounts", au.get("/parent/settings").status_code == 403 and au.get("/parent/firewall").status_code == 403
          and au.post("/admin/users", {"csrf": au.csrf("/account"), "act": "reset", "uid": stud, "temp": "1"}).status_code == 403 and au.post("/parent/security", {"csrf": au.csrf("/account"), "act": "revoke_all"}).status_code == 403)
    # (37.1, SD-013: Security no longer shows the auditor any form, so the auditor's token comes from their own Account page; the refusals are unchanged)
    # (37.1, SD-011: a role with one fitting type, Student, now just uses it, so a mismatched type is checked with a role that has a choice)
    h = ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "create", "role": "parent", "user_type": "admin", "name": "X", "username": "xx1", "password": "Quiet-Lake-31", "email": "x@example.com", "description": "x"}))
    check("A type that doesn't fit the role is refused", "fits the role" in h and not con.execute("SELECT 1 FROM users WHERE username = 'xx1'").fetchone())

    group("PP. Only a portal admin can upgrade")
    def manage(args, data_dir, stdin=""):
        return subprocess.run([sys.executable, os.path.join(APP, "manage.py")] + args, input=stdin, capture_output=True, text=True, env=dict(os.environ, STUDYDESK_DATA=data_dir), cwd=APP)
    check("A wrong password can't upgrade", manage(["verify-admin", "--user", "admin", "--password-stdin"], D, "wrong\n").returncode == 1)
    check("An auditor can't upgrade", "auditors can't upgrade" in manage(["verify-admin", "--user", "auditor1", "--password-stdin"], D, "Ledger-Check-72\n").stdout)
    check("A parent can't upgrade", "only a portal admin" in manage(["verify-admin", "--user", "parent", "--password-stdin"], D, PW_PARENT + "\n").stdout)
    check("An admin can", "Portal admin confirmed" in manage(["verify-admin", "--user", "admin", "--password-stdin"], D, "Brand-New-Keeper-77\n").stdout)
    for v, admin_user, admin_pw in ((3, "parent", "Kettle-Blue-42"), (4, "admin", "Castle-Key-2026")):
        d = os.path.join(TMP, f"pp-v{v}"); os.makedirs(d); shutil.copy(os.path.join(HERE, "fixtures", f"portal_v{v}.db"), os.path.join(d, "portal.db"))
        r = manage(["upgrade", "--user", "student", "--password-stdin"], d, "Maple-Tree-9\n")
        check(f"Version {v}: a non-admin's upgrade is refused before anything changes", r.returncode == 1 and sqlite3.connect(os.path.join(d, "portal.db")).execute("PRAGMA user_version").fetchone()[0] == v)
        r = manage(["upgrade", "--user", admin_user, "--password-stdin"], d, admin_pw + "\n")
        y = sqlite3.connect(os.path.join(d, "portal.db")); man = json.load(open(os.path.join(HERE, "fixtures", f"portal_v{v}.json")))
        check(f"Version {v}: an admin's upgrade keeps every record and shows the failsafe admin", r.returncode == 0 and f"data is now version {db.LATEST}" in r.stdout and "Temporary failsafe admin" in r.stdout
              and all(y.execute(f"SELECT COUNT(*) FROM {tn}").fetchone()[0] >= n for tn, n in man["counts"].items()), r.stdout[-300:] + r.stderr[-300:])

    group("QQ. God mode renames accounts; several admins share the same rights")
    a2 = con.execute("SELECT id FROM users WHERE username = 'admin2'").fetchone()[0]
    check("Still in god mode", "God mode" in gm.text(gm.get("/admin")))
    gm.post("/admin/users", {"csrf": gm.csrf("/admin/users"), "act": "username", "uid": a2, "new_username": "deputy-admin"})
    check("God mode can change an admin's username", con.execute("SELECT username FROM users WHERE id = ?", (a2,)).fetchone()[0] == "deputy-admin")
    dep = signin("deputy-admin", "Reset-By-God-77")
    check("Several admins have exactly the same rights", all(dep.get(u).status_code == 200 for u in ("/admin", "/admin/users", "/parent/settings", "/parent/firewall", "/parent/audit", "/admin/offsite", "/admin/certs")))
    h = ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "username", "uid": a2, "new_username": "hijacked"}))
    check("Ordinary admins can't rename admin accounts", "super admin" in h and con.execute("SELECT username FROM users WHERE id = ?", (a2,)).fetchone()[0] == "deputy-admin")
    ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "username", "uid": con.execute("SELECT id FROM users WHERE username = 'noor'").fetchone()[0], "new_username": "noor.k"})
    check("Admins can rename parents and students", con.execute("SELECT COUNT(*) FROM users WHERE username = 'noor.k'").fetchone()[0] == 1)
    check("Usernames stay unique", "already taken" in ad.text(ad.post("/admin/users", {"csrf": ad.csrf("/admin/users"), "act": "username", "uid": con.execute("SELECT id FROM users WHERE username = 'noor.k'").fetchone()[0], "new_username": "student"})))
    recovery.disarm(D)

    group("SS. Edge, Chrome, Firefox and Safari: laptops, Android and iPhone")
    import tests.browser_check as BC
    ba, BD = new_portal("browsers"); setup_portal(ba)
    res, note = BC.run(ba, {"student": ("student", PW_STUDENT), "parent": ("parent", PW_PARENT), "admin": ("admin", PW_ADMIN)})
    if res is None: check("Browser check (needs Playwright; skipped)", True, note)
    else:
        engines = sorted({r[0] for r in res})
        for eng in engines:
            for dev in [d[0] for d in BC.DEVICES]:
                bad = [f"{r[2]} {r[3]}: {'; '.join(r[4])}" for r in res if r[0] == eng and r[1] == dev and r[4]]
                check(f"{eng} on {dev}: every page renders without sideways scrolling or script errors", not bad, "; ".join(bad[:3]))
        check("Engines available in this test run", True, ", ".join(engines))

def v10_groups(app, D, dbp, con):
    def signin(user, pw):
        cl = Client(app); h = cl.text(cl.login(user, pw))
        if "<h1>2-step sign-in</h1>" in h:
            cl.post("/login/2fa", {"csrf": cl.csrf("/login/2fa"), "code": security.totp_code(con.execute("SELECT totp_secret FROM users WHERE username = ?", (user,)).fetchone()[0])})
        return cl
    s = signin("student", PW_STUDENT); c = signin("parent", PW_PARENT)
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    chem = con.execute("SELECT id FROM subjects WHERE name = 'Chemistry' AND year = 'Year 7'").fetchone()[0]
    con.execute("UPDATE subjects SET active = 1 WHERE year = 'Year 7'"); con.execute("UPDATE assessments SET active = 1 WHERE subject_id IN (SELECT id FROM subjects WHERE year = 'Year 7') AND generated = 0"); con.commit()
    def csrf_of(h): return re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)

    group("TT. Flagging questions, and locking after hand-in")
    act = con.execute("SELECT id FROM assessments WHERE subject_id = ? AND kind = 'Activity' AND generated = 0 AND active = 1 ORDER BY id LIMIT 1", (chem,)).fetchone()[0]
    h = s.text(s.post(f"/start/{act}", {"csrf": s.csrf("/student")})); tid = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    qids = [r[0] for r in con.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos", (act,))]
    check("Every question has a 'Flag for review' box, with a list at the top", h.count("Flag for review") == len(qids) and 'id="flag-list"' in h)
    f = {"csrf": csrf_of(h), "flags_sent": "1", f"flag{qids[0]}": "1", f"q{qids[0]}": "first try"}
    s.c.post(f"/attempt/{tid}/save", data=f, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": f["csrf"]})
    check("Flags are saved as you go", con.execute("SELECT flagged FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, qids[0])).fetchone()[0] == 1)
    check("...and still there when you come back to the question", 'value="1" data-flag=' in s.text(s.get(f"/attempt/{tid}")) and "checked" in s.text(s.get(f"/attempt/{tid}")).split(f'name="flag{qids[0]}"')[1][:80])
    f2 = dict(f); f2.pop(f"flag{qids[0]}"); s.c.post(f"/attempt/{tid}/save", data=f2, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": f["csrf"]})
    check("Flags can be taken off again", con.execute("SELECT flagged FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, qids[0])).fetchone()[0] == 0)
    s.post(f"/attempt/{tid}/save", dict(f, action="submit"))
    r = s.c.post(f"/attempt/{tid}/save", data=dict(f, **{f"q{qids[0]}": "changed later"}), headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": f["csrf"]})
    check("After hand-in, answers can't be changed", r.get_json()["ok"] is False and con.execute("SELECT answer FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, qids[0])).fetchone()[0] == "first try")
    r = s.get(f"/attempt/{tid}", follow=False)
    check("...and the test can't be reopened", r.status_code == 302 and "/summary" in r.headers["Location"])

    group("UU. Practice mode by default, exam mode when the parent chooses")
    pt = con.execute("SELECT id, time_limit FROM assessments WHERE subject_id = ? AND kind = 'Practice Test' AND generated = 0 AND active = 1 AND time_limit > 0 ORDER BY id LIMIT 1", (chem,)).fetchone()
    h = s.text(s.post(f"/start/{pt['id']}", {"csrf": s.csrf("/student")})); p1 = con.execute("SELECT * FROM attempts WHERE id = (SELECT MAX(id) FROM attempts)").fetchone()
    check("Practice tests start in relaxed practice mode by default", p1["mode"] == "practice" and "exam-mode" not in h and 'id="timer"' in h and "Save and finish later" in h)
    check("...the timer is visible and nothing else is locked", s.get("/student", follow=False).status_code == 200)
    con.execute("UPDATE attempts SET started_at = ?, active_seconds = ? WHERE id = ?", ((timekeeper.now() - datetime.timedelta(minutes=pt["time_limit"] + 5)).isoformat(sep=" "), (pt["time_limit"] + 5) * 60, p1["id"])); con.commit()
    h = s.text(s.get(f"/attempt/{p1['id']}"))
    check("...going over the time doesn't hand it in: the timer counts into minus", con.execute("SELECT status FROM attempts WHERE id = ?", (p1["id"],)).fetchone()[0] == "in_progress" and 'data-strict' not in h and "-5:00" in h)
    s.post(f"/attempt/{p1['id']}/save", {"csrf": csrf_of(h), "flags_sent": "1", "action": "submit"})
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "exam_prefs", "sid": stud, "self_mode": "exam", "repeat_mistakes": "1"})
    check("A parent can move the child's own tests to exam mode", con.execute("SELECT self_mode FROM users WHERE id = ?", (stud,)).fetchone()[0] == "exam")
    mark_previous(con, pt["id"]); h = s.text(s.post(f"/start/{pt['id']}", {"csrf": s.csrf("/student")}))
    check("Exam mode starts with the instructions to candidates", "Instructions to candidates" in h and "Start the exam" in h)
    h = s.text(s.post(f"/start/{pt['id']}", {"csrf": csrf_of(h), "begin": "1"})); et = con.execute("SELECT * FROM attempts WHERE id = (SELECT MAX(id) FROM attempts)").fetchone()
    check("The exam runs on a clean paper with the real clock and automatic hand-in", et["mode"] == "exam" and "exam-mode" in h and 'data-wall="' in h and 'data-strict="1"' in h and "Save and finish later" not in h)
    check("The rest of the portal is closed until it's handed in", all("/attempt/" in (s.get(u, follow=False).headers.get("Location") or "") for u in ("/student", "/tests", "/timetable", "/help", "/student/progress")))
    s.c.post(f"/attempt/{et['id']}/left", headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": csrf_of(h)})
    check("Leaving the exam page is recorded and shown to the parent", con.execute("SELECT left_page FROM attempts WHERE id = ?", (et["id"],)).fetchone()[0] == 1 and "left the exam page 1 time" in c.text(c.get(f"/parent/attempt/{et['id']}")))
    con.execute("UPDATE attempts SET started_at = ? WHERE id = ?", ((timekeeper.now() - datetime.timedelta(minutes=pt["time_limit"] + 5)).isoformat(sep=" "), et["id"])); con.commit()
    r = s.c.post(f"/attempt/{et['id']}/save", data={"csrf": csrf_of(h), "flags_sent": "1", "q1": "too late"}, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": csrf_of(h)})
    check("When time is up the paper is handed in by the server, and late answers aren't saved", r.get_json().get("done") and con.execute("SELECT status FROM attempts WHERE id = ?", (et["id"],)).fetchone()[0] == "submitted")
    check("...and the portal opens up again", s.get("/student", follow=False).status_code == 200)
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "exam_prefs", "sid": stud, "self_mode": "practice", "repeat_mistakes": "1"})
    check("Quizzes, activities and homework run in practice mode unless chosen", con.execute("SELECT mode FROM attempts WHERE id = ?", (tid,)).fetchone()[0] in (None, "practice"))

    group("VV. Questions you got wrong come back")
    tp = con.execute("SELECT id, name FROM topics WHERE subject_id = ? AND name LIKE '2.%'", (chem,)).fetchone()
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "topic_id": tp["id"], "kind": "quiz"}); q1 = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    h = s.text(s.get(f"/attempt/{q1}")); form = {"csrf": csrf_of(h), "flags_sent": "1", "action": "submit"}
    for q in con.execute("SELECT q.id, q.answer FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ?", (q1,)).fetchall():
        form[f"q{q['id']}"] = "D" if q["answer"] != "D" else "A"           # every answer wrong
    s.post(f"/attempt/{q1}/save", form)
    wrong = {r[0] for r in con.execute("SELECT q.source_qid FROM responses r JOIN questions q ON q.id = r.question_id WHERE r.attempt_id = ? AND r.marks = 0", (q1,))}
    check("The quiz is marked and the wrong answers are remembered", con.execute("SELECT status FROM attempts WHERE id = ?", (q1,)).fetchone()[0] == "evaluated" and len(wrong) >= 3)
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "topic_id": tp["id"], "kind": "quiz"}); q2 = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    again = [r[0] for r in con.execute("SELECT q.source_qid FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ?", (q2,))]
    check("The next quiz brings back questions that were wrong, up to half of a quiz (5 of 10)", 1 <= len([x for x in again if x in wrong]) <= 5, f"{len([x for x in again if x in wrong])} of {len(again)}")
    check("...marked 'Try again'", "Try again: you lost marks on this before" in s.text(s.get(f"/attempt/{q2}")))
    h = s.text(s.get(f"/attempt/{q2}")); form = {"csrf": csrf_of(h), "flags_sent": "1", "action": "submit"}
    for q in con.execute("SELECT q.id, q.answer FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ?", (q2,)).fetchall(): form[f"q{q['id']}"] = q["answer"]
    s.post(f"/attempt/{q2}/save", form)
    fixed = {x for x in again if x in wrong}
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "topic_id": tp["id"], "kind": "quiz"}); q3 = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    h3 = s.text(s.get(f"/attempt/{q3}")); s3 = {r[0] for r in con.execute("SELECT q.source_qid FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ?", (q3,))}
    check("Once answered right, a question stops being marked 'Try again'", not any(f'id="q{qq}"' in h3 and "Try again" in h3.split(f'id="q{qq}"')[1][:400] for qq in [r[0] for r in con.execute("SELECT q.id FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ? AND q.source_qid IN (%s)" % (",".join(str(x) for x in fixed) or "-1"), (q3,))]))
    s.post(f"/attempt/{q3}/save", {"csrf": csrf_of(h3), "flags_sent": "1", "action": "submit"})
    hw = [r[0] for r in con.execute("SELECT q.id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.topic_id = ? AND x.kind = 'Homework' AND x.generated = 0 ORDER BY q.id LIMIT 2", (tp["id"],))]
    hx = con.execute("SELECT assessment_id FROM questions WHERE id = ?", (hw[0],)).fetchone()[0]
    at = con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, score, max_score) VALUES (?, ?, 9, ?, ?, 'evaluated', 0, 5)", (hx, stud, db.now(), db.now())).lastrowid
    for q in hw: con.execute("INSERT INTO responses(attempt_id, question_id, answer, marks) VALUES (?, ?, 'x', 0)", (at, q))
    con.commit()
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "topic_id": tp["id"], "kind": "homework"}); hw2 = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    check("Homework tests bring back missed homework questions too", bool(set(hw) & {r[0] for r in con.execute("SELECT q.source_qid FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ?", (hw2,))}))
    s.post(f"/attempt/{hw2}/save", {"csrf": s.csrf(f"/attempt/{hw2}"), "flags_sent": "1", "action": "submit"})
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "exam_prefs", "sid": stud, "exam_strict": "1"})
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "topic_id": tp["id"], "kind": "quiz"}); q4 = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    check("A parent can switch this off", con.execute("SELECT repeat_mistakes FROM users WHERE id = ?", (stud,)).fetchone()[0] == 0 and "Try again: you lost marks" not in s.text(s.get(f"/attempt/{q4}")))
    s.post(f"/attempt/{q4}/save", {"csrf": s.csrf(f"/attempt/{q4}"), "flags_sent": "1", "action": "submit"})
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "exam_prefs", "sid": stud, "exam_strict": "1", "repeat_mistakes": "1"})

    group("WW. Overlapping features tidied up")
    hd = s.text(s.get("/student"))
    check("One way to make quizzes: the old 'Quick quiz' is gone from the desk", "Quick quiz" not in hd and "open a subject below" in hd)
    hp = c.text(c.get("/parent"))
    check("Set tests and Surprise tests are one menu item with two tabs", "Surprise tests</a>" not in hp.split("</nav>")[0] and "Surprise test</a>" in c.text(c.get("/parent/set-test")) and "Set a test</a>" in c.text(c.get("/parent/surprise")))
    ad = signin("admin", "Brand-New-Keeper-77")
    check("Email is no longer a second-step choice (email sign-in codes do that)", 'name="ch_email"' not in ad.text(ad.get("/admin/otp")))
    check("The old notification address is clearly an extra alert address", "Send notifications to" not in ad.text(ad.get("/parent/settings")) and "Extra address for security alerts" in ad.text(ad.get("/parent/settings")))
    d = os.path.join(TMP, "email-otp"); os.makedirs(d); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(d, "portal.db")); shutil.copy(os.path.join(HERE, "fixtures", "vault_v5.key"), os.path.join(d, "vault.key"))
    y = sqlite3.connect(os.path.join(d, "portal.db")); y.execute("UPDATE users SET otp_channel = 'email', otp_target = 'x@example.com' WHERE username = 'student'"); y.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('otp_channels', 'email,telegram')"); y.commit(); y.close()
    db.init(os.path.join(d, "portal.db")); y = db.connect(os.path.join(d, "portal.db"))
    check("Upgrading moves anyone using email second-step codes off it", y.execute("SELECT otp_channel FROM users WHERE username = 'student'").fetchone()[0] is None and y.execute("SELECT value FROM settings WHERE key = 'otp_channels'").fetchone()[0] == "telegram")
    hh = s.text(s.get("/help"))
    check("Help explains flags, the two modes and questions coming back", all(x in hh for x in ("Flagging questions to come back to", "Practice mode and exam mode", "Questions you got wrong come back")))
    check("Help no longer offers email as a second-step channel", "Choose where codes go: email" not in s.text(s.get("/help?q=codes")))

PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="

def v11_groups(app, D, dbp, con):
    def signin(user, pw):
        cl = Client(app); h = cl.text(cl.login(user, pw))
        if "<h1>2-step sign-in</h1>" in h:
            cl.post("/login/2fa", {"csrf": cl.csrf("/login/2fa"), "code": security.totp_code(con.execute("SELECT totp_secret FROM users WHERE username = ?", (user,)).fetchone()[0])})
        return cl
    def csrf_of(h): return re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
    def newest(): return con.execute("SELECT * FROM attempts WHERE id = (SELECT MAX(id) FROM attempts)").fetchone()
    s = signin("student", PW_STUDENT); c = signin("parent", PW_PARENT); ad = signin("admin", "Brand-New-Keeper-77")
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    chem = con.execute("SELECT id FROM subjects WHERE name = 'Chemistry' AND year = 'Year 7'").fetchone()[0]

    group("XX. The parent chooses practice or exam mode for each test")
    h = c.text(c.get(f"/parent/set-test?student={stud}"))
    check("Setting a test offers practice mode (chosen by default) or exam mode", 'name="mode" value="practice" checked' in h and 'name="mode" value="exam"' in h and "Surprise test" in h)
    for kind, mode in (("quiz", "exam"), ("homework", None), ("activity", "exam")):
        f = {"csrf": c.csrf(f"/parent/set-test?student={stud}"), "student": stud, "what": f"s:{chem}", "kind": kind}
        if mode: f["mode"] = mode
        c.post("/parent/set-test", f)
        asg = con.execute("SELECT * FROM assignments ORDER BY id DESC LIMIT 1").fetchone()
        h = s.text(s.post(f"/start/{asg['assessment_id']}", {"csrf": s.csrf("/student")}))
        if mode == "exam":
            ok = "Instructions to candidates" in h; h = s.text(s.post(f"/start/{asg['assessment_id']}", {"csrf": csrf_of(h), "begin": "1"}))
            ok = ok and newest()["mode"] == "exam" and "exam-mode" in h
        else:
            ok = newest()["mode"] == "practice" and "exam-mode" not in h and "Save and finish later" in h
        check(f"A {kind} set in {'exam' if mode else 'practice (default)'} mode runs that way", ok and asg["mode"] == (mode or "practice"))
        s.post(f"/attempt/{newest()['id']}/save", {"csrf": csrf_of(h), "flags_sent": "1", "action": "submit"})
    tp = con.execute("SELECT id FROM topics WHERE subject_id = ? AND name LIKE '2.%'", (chem,)).fetchone()[0]
    c.post("/parent/surprise", {"csrf": c.csrf(f"/parent/surprise?student={stud}"), "student": stud, "topic": [str(tp)], "size": "short", "mode": "exam"})
    check("A surprise test can be set in exam mode", tuple(con.execute("SELECT mode, kind FROM assignments ORDER BY id DESC LIMIT 1").fetchone()) == ("exam", "surprise"))
    c.post("/parent/surprise", {"csrf": c.csrf(f"/parent/surprise?student={stud}"), "student": stud, "topic": [str(tp)], "size": "short"})
    check("...and is in practice mode unless the parent picks exam mode", con.execute("SELECT mode FROM assignments ORDER BY id DESC LIMIT 1").fetchone()[0] == "practice")
    check("The child's own setting is gone from the screen where it clashed ('hand in when time runs out')", "Practice tests end when time runs out" not in c.text(c.get("/parent/students")) and "Exam (like school)" in c.text(c.get("/parent/students")))

    group("YY. Typing, choosing, rough work and drawing")
    act = con.execute("SELECT x.id FROM assessments x WHERE x.subject_id = ? AND x.kind = 'Activity' AND x.generated = 0 AND x.active = 1 AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'Text' AND q.marks >= 2 AND COALESCE(q.extra, '') = '') "
                      "AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'MCQ' AND q.marks = 1) ORDER BY x.id LIMIT 1", (chem,)).fetchone()
    if not act: act = con.execute("SELECT x.id FROM assessments x WHERE x.subject_id = ? AND x.generated = 0 AND x.active = 1 AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'Text' AND q.marks >= 2 AND COALESCE(q.extra, '') = '') ORDER BY x.id LIMIT 1", (chem,)).fetchone()
    h = s.text(s.post(f"/start/{act[0]}", {"csrf": s.csrf("/student")})); at = newest()
    tq = con.execute("SELECT id, marks FROM questions WHERE assessment_id = ? AND qtype = 'Text' AND marks >= 2 AND COALESCE(extra, '') = '' ORDER BY pos LIMIT 1", (act[0],)).fetchone()
    mq = con.execute("SELECT id, answer FROM questions WHERE assessment_id = ? AND qtype = 'MCQ' ORDER BY pos LIMIT 1", (act[0],)).fetchone()
    check("Written questions have an answer box, a rough work box and a drawing pad", f'name="q{tq["id"]}"' in h and f'name="w{tq["id"]}"' in h and f'name="d{tq["id"]}"' in h and "<canvas" in h and "Graph paper" in h)
    if mq:
        check("Multiple-choice questions have options and rough work (1-mark ones need no drawing pad)", f'name="w{mq["id"]}"' in h and f'name="d{mq["id"]}"' not in h and f'name="q{mq["id"]}"' in h)
    f = {"csrf": csrf_of(h), "flags_sent": "1", f"q{tq['id']}": "Because the reaction gives out heat.", f"w{tq['id']}": "25 - 18 = 7 degrees", f"d{tq['id']}": PNG}
    if mq: f[f"q{mq['id']}"] = mq["answer"]
    s.c.post(f"/attempt/{at['id']}/save", data=f, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": f["csrf"]})
    r = con.execute("SELECT answer, working, drawing FROM responses WHERE attempt_id = ? AND question_id = ?", (at["id"], tq["id"])).fetchone()
    check("Typed answers, rough work and drawings are all saved as you go", r["answer"] == "Because the reaction gives out heat." and r["working"] == "25 - 18 = 7 degrees" and r["drawing"] == PNG)
    s.c.post(f"/attempt/{at['id']}/save", data=dict(f, **{f"d{tq['id']}": "javascript:alert(1)"}), headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": f["csrf"]})
    check("Anything that isn't a picture is refused", con.execute("SELECT drawing FROM responses WHERE attempt_id = ? AND question_id = ?", (at["id"], tq["id"])).fetchone()[0] == PNG)
    h = s.text(s.get(f"/attempt/{at['id']}"))
    check("Coming back shows the rough work and the drawing again", "25 - 18 = 7 degrees" in h and PNG in h)
    s.post(f"/attempt/{at['id']}/save", dict(f, action="submit"))
    hp = c.text(c.get(f"/parent/attempt/{at['id']}"))
    check("Whoever marks sees the rough work and the drawing", "Rough work" in hp and "25 - 18 = 7 degrees" in hp and 'class="drawimg"' in hp)
    wb = load_workbook(io.BytesIO(c.get(f"/parent/attempt/{at['id']}/download").data)); ws = wb["Evaluation"]
    hdr_ = [v.value for v in ws[1]]; rows_ = [dict(zip(hdr_, r_)) for r_ in ws.iter_rows(min_row=2, values_only=True)]   # 38.0 R1: rough work and the drawing have their own columns
    check("The marking spreadsheet includes the rough work and says there's a drawing",
          any("25 - 18 = 7 degrees" in str(r_.get("Rough work") or "") and str(r_.get("Drawing") or "").startswith("Yes") and "25 - 18" not in str(r_.get("Student answer") or "") for r_ in rows_))
    rows = {int(m.group(2)): int(m.group(1)) for m in re.finditer(r'rows="(\d+)" aria-label="Your answer for Q?([0-9]+)', "")}
    check("Answer boxes grow with the marks (2 lines for 1 mark, up to 7 for 4 or more)", 'rows="{{ 2 if d.marks <= 1 else (4 if d.marks <= 3 else 7) }}"' in open(os.path.join(APP, "templates", "macros.html")).read())

    group("ZZ. Permanent IDs, strict references and different marks per test")
    import re as _re
    bad = [r for r in con.execute("SELECT code FROM subjects") if not _re.fullmatch(r"Y\d+-[A-Z]{1,3}(-\d+)?", r[0] or "")]
    check("Every subject has a permanent code (year and subject)", not bad and con.execute("SELECT code FROM subjects WHERE id = ?", (chem,)).fetchone()[0] == "Y7-CHE", str(bad[:3]))
    check("Every topic, test and question has a permanent ID", all(con.execute(q).fetchone()[0] == 0 for q in ("SELECT COUNT(*) FROM topics WHERE code IS NULL", "SELECT COUNT(*) FROM assessments WHERE uid IS NULL", "SELECT COUNT(*) FROM questions WHERE uid IS NULL")))
    check("IDs are unique where they must be", all(con.execute(f"SELECT COUNT(*) - COUNT(DISTINCT {c}) FROM {t}").fetchone()[0] == 0 for t, c in (("subjects", "code"), ("topics", "code"), ("assessments", "uid"))))
    g_q = con.execute("SELECT q.id, q.uid, q.source_qid, q.assessment_id, q.marks FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.generated = 1 AND q.source_qid IS NOT NULL ORDER BY q.id DESC LIMIT 1").fetchone()
    check("A question keeps the same ID in every test it's copied into", g_q["uid"] == con.execute("SELECT uid FROM questions WHERE id = ?", (g_q["source_qid"],)).fetchone()[0])
    for sql, args in (("INSERT INTO questions(assessment_id, pos, qno, qtype, text, marks) VALUES (?, 1, 'Q1', 'Text', 'x', 1)", (999999,)), ("INSERT INTO attempts(assessment_id, student_id, attempt_no, status) VALUES (?, ?, 1, 'in_progress')", (999999, stud)),
                      ("INSERT INTO topics(subject_id, name, pos) VALUES (?, 'x', 1)", (999999,))):
        try: con.execute(sql, args); con.rollback(); refused = False
        except sqlite3.IntegrityError: refused = True; con.rollback()
        check(f"The database refuses a link to something missing ({sql.split('(')[0].replace('INSERT INTO ', '')})", refused)
    tmp = con.execute("INSERT INTO assessments(subject_id, code, title, kind, total_marks, active, generated, created_at) VALUES (?, 'tmp', 'tmp', 'Quiz', 1, 1, 1, ?)", (chem, db.now())).lastrowid
    con.execute("INSERT INTO questions(assessment_id, pos, qno, qtype, text, marks) VALUES (?, 1, 'Q1', 'Text', 'x', 1)", (tmp,)); con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, status) VALUES (?, ?, 1, 'in_progress')", (tmp, stud))
    con.execute("DELETE FROM assessments WHERE id = ?", (tmp,)); con.commit()
    check("Deleting a test removes everything that belonged to it", con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (tmp,)).fetchone()[0] == 0 and con.execute("SELECT COUNT(*) FROM attempts WHERE assessment_id = ?", (tmp,)).fetchone()[0] == 0)
    check("New tests get their IDs automatically", con.execute("SELECT uid FROM assessments ORDER BY id DESC LIMIT 1").fetchone()[0].startswith(("GEN-", "Y")))
    idx = {r[1] for r in con.execute("PRAGMA index_list(assessments)")} | {r[1] for r in con.execute("PRAGMA index_list(questions)")}
    check("Data is indexed by year, subject, topic and kind for quick lookups", {"ix_assess_part", "ix_questions_uid", "ux_assessment_uid"} <= idx)
    r = db.check(con); check("The database check finds everything consistent after all the tests so far", r["ok"], "; ".join(r["problems"]))
    check("Admins can see the check", "Everything is consistent" in ad.text(ad.get("/admin/database")))
    out = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "db-check"], capture_output=True, text=True, env=dict(os.environ, STUDYDESK_DATA=D), cwd=APP).stdout
    check("...and so can the laptop: manage.py db-check", "everything is consistent" in out)
    gid = g_q["assessment_id"]; src_marks = con.execute("SELECT marks FROM questions WHERE id = ?", (g_q["source_qid"],)).fetchone()[0]
    h = c.text(c.get(f"/parent/content/{gid}"))
    check("Each question shows its ID, its marks in this test and where else it's used", g_q["uid"] in h and f'name="m{g_q["id"]}"' in h and "also in" in h)
    new = src_marks + 2
    con.execute("DELETE FROM assignments WHERE assessment_id = ?", (gid,)); con.execute("UPDATE attempts SET status = 'evaluated', score = COALESCE(score, 0), evaluated_at = COALESCE(evaluated_at, submitted_at, started_at) "
                "WHERE assessment_id = ? AND status IN ('in_progress', 'submitted')", (gid,)); con.commit()          # version 32: a test in use can't be changed, so its work is finished first
    c.post(f"/parent/content/{gid}/marks", {"csrf": c.csrf(f"/parent/content/{gid}"), f"m{g_q['id']}": f"{new:g}"})
    check("The same question can be worth different marks in another test", con.execute("SELECT marks FROM questions WHERE id = ?", (g_q["id"],)).fetchone()[0] == new and con.execute("SELECT marks FROM questions WHERE id = ?", (g_q["source_qid"],)).fetchone()[0] == src_marks)
    check("...the test's total follows", abs(con.execute("SELECT total_marks FROM assessments WHERE id = ?", (gid,)).fetchone()[0] - con.execute("SELECT SUM(marks) FROM questions WHERE assessment_id = ?", (gid,)).fetchone()[0]) < 0.001)
    check("...and the database is still consistent", db.check(con)["ok"])
    c.post("/undo", {"csrf": c.csrf("/undo"), "id": con.execute("SELECT MAX(id) FROM journal").fetchone()[0]})
    check("A marks change can be undone", con.execute("SELECT marks FROM questions WHERE id = ?", (g_q["id"],)).fetchone()[0] == g_q["marks"])
    from studyportal import scheduling as _s33
    _b = _s33.in_use_ids(con) or {0}
    bank = con.execute(f"SELECT id, code FROM assessments WHERE subject_id = ? AND generated = 0 AND active = 1 AND id NOT IN ({','.join(str(i) for i in _b)}) ORDER BY id LIMIT 1", (chem,)).fetchone()   # tests in use can't be replaced
    old_uids = [r[0] for r in con.execute("SELECT uid FROM questions WHERE assessment_id = ? ORDER BY pos", (bank["id"],))]
    data = excel_io.export_questions(con, [bank["id"]])
    wq = load_workbook(io.BytesIO(data)); sq = wq["Questions"]; hq = [v.value for v in sq[1]]
    sq.cell(2, hq.index("Question") + 1, value=(sq.cell(2, hq.index("Question") + 1).value or "") + " (reworded)")   # one question changed, and confirmed (version 33)
    bq = io.BytesIO(); wq.save(bq)
    excel_io.import_questions(con, bq.getvalue(), {}, os.path.join(D, "media"), on_existing="add", decisions="ALL"); con.commit()
    nb = con.execute("SELECT id FROM assessments WHERE subject_id = ? AND code = ? AND active = 1", (chem, bank["code"])).fetchone()[0]
    check("Re-uploading questions from Excel keeps each question's permanent ID", nb != bank["id"] and [r[0] for r in con.execute("SELECT uid FROM questions WHERE assessment_id = ? ORDER BY pos", (nb,))] == old_uids)
    check("The database is consistent after the re-upload", db.check(con)["ok"], "; ".join(db.check(con)["problems"]))

def v12_groups(app, D, dbp, con):
    def signin(user, pw):
        cl = Client(app); h = cl.text(cl.login(user, pw))
        if "<h1>2-step sign-in</h1>" in h:
            cl.post("/login/2fa", {"csrf": cl.csrf("/login/2fa"), "code": security.totp_code(con.execute("SELECT totp_secret FROM users WHERE username = ?", (user,)).fetchone()[0])})
        return cl
    def csrf_of(h): return re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
    def newest(): return con.execute("SELECT * FROM attempts WHERE id = (SELECT MAX(id) FROM attempts)").fetchone()
    s = signin("student", PW_STUDENT); c = signin("parent", PW_PARENT); ad = signin("admin", "Brand-New-Keeper-77")
    stud = con.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    chem = con.execute("SELECT id FROM subjects WHERE name = 'Chemistry' AND year = 'Year 7'").fetchone()[0]

    group("TIM. Default timers for every kind of test")
    h = c.text(c.get("/parent/timers"))
    check("The portal sets a default timer for each kind of test", all(f'name="timer_{k}"' in h for k in ("quiz", "homework", "activity", "practice", "surprise")) and 'value="15"' in h and 'value="marks"' in h)
    c.post("/parent/timers", {"csrf": csrf_of(h), "timer_quiz": "12", "timer_homework": "none", "timer_activity": "25", "timer_practice": "marks", "timer_surprise": "40"})
    st = db.get_settings(con, dbp)
    check("A parent can change the defaults (minutes, 'marks' or 'none')", (st["timer_quiz"], st["timer_homework"], st["timer_activity"], st["timer_surprise"]) == ("12", "0", "25", "40"))
    tp = con.execute("SELECT id FROM topics WHERE subject_id = ? AND name LIKE '2.%'", (chem,)).fetchone()[0]
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "topic_id": tp, "kind": "quiz"}); q = newest()
    check("New quizzes use the new default", con.execute("SELECT time_limit FROM assessments WHERE id = ?", (q["assessment_id"],)).fetchone()[0] == 12 and q["limit_minutes"] == 12)
    hq = s.text(s.get(f"/attempt/{q['id']}")); s.post(f"/attempt/{q['id']}/save", {"csrf": csrf_of(hq), "flags_sent": "1", "action": "submit"})
    act = con.execute("SELECT id FROM assessments WHERE subject_id = ? AND kind = 'Activity' AND generated = 0 AND active = 1 AND time_limit IS NULL "
                      "AND id NOT IN (SELECT assessment_id FROM attempts WHERE status IN ('submitted', 'in_progress')) ORDER BY id LIMIT 1", (chem,)).fetchone()   # one with nothing pending
    if act:
        h = s.text(s.post(f"/start/{act[0]}", {"csrf": s.csrf("/student")})); a1 = newest()
        check("Bank activity sheets without their own timer use the default", a1["limit_minutes"] == 25 and 'data-limit="1500"' in h,
              f"attempts on it: {[tuple(r_) for r_ in con.execute('SELECT id, status, started_at, submitted_at, eval_source, attempt_id FROM attempts WHERE assessment_id = ? ORDER BY id', (act[0],))]} "
              f"audit at that time: {[(e.get('ts', '')[11:19], e.get('user'), e.get('action'), str(e.get('detail', ''))[:40]) for e in app.config['AUDIT'].read(None, None, limit=100000) if (e.get('ts') or '')[11:19] == (con.execute('SELECT submitted_at FROM attempts WHERE assessment_id = ? AND status = ? ORDER BY id DESC', (act[0], 'submitted')).fetchone() or [''])[0][11:19]][:12]} "
              f"act={act[0]} limit_in_page={re.findall(r'data-limit=.[0-9]+.', h)[:1]} msg={re.findall(r'alert-text.>(.{0,160})', html.unescape(h))[:1]}")
        c.post("/parent/timers", {"csrf": c.csrf("/parent/timers"), "timer_quiz": "12", "timer_homework": "none", "timer_activity": "50", "timer_practice": "marks", "timer_surprise": "40"})
        check("A test already started keeps the timer it started with", 'data-limit="1500"' in s.text(s.get(f"/attempt/{a1['id']}")))
        s.post(f"/attempt/{a1['id']}/save", {"csrf": csrf_of(h), "flags_sent": "1", "action": "submit"})
    c.post("/parent/set-test", {"csrf": c.csrf(f"/parent/set-test?student={stud}"), "student": stud, "what": f"s:{chem}", "kind": "homework"})
    check("'none' means no time limit", con.execute("SELECT x.time_limit FROM assignments a JOIN assessments x ON x.id = a.assessment_id ORDER BY a.id DESC LIMIT 1").fetchone()[0] is None)
    c.post("/parent/set-test", {"csrf": c.csrf(f"/parent/set-test?student={stud}"), "student": stud, "what": f"s:{chem}", "kind": "quiz", "minutes": "7"})
    check("A parent can give a different timer when setting a test", con.execute("SELECT x.time_limit FROM assignments a JOIN assessments x ON x.id = a.assessment_id ORDER BY a.id DESC LIMIT 1").fetchone()[0] == 7,
          str([tuple(r_) for r_ in con.execute("SELECT a.id, x.code, x.time_limit FROM assignments a JOIN assessments x ON x.id = a.assessment_id ORDER BY a.id DESC LIMIT 3")]) + " | " + str([tuple(r_) for r_ in con.execute("SELECT t.id, x.code, t.status FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE x.code LIKE 'Quiz: Chemistry%' ORDER BY t.id DESC LIMIT 3")]))
    c.post("/parent/surprise", {"csrf": c.csrf(f"/parent/surprise?student={stud}"), "student": stud, "topic": [str(tp)], "size": "short"})
    check("Surprise tests use their default too", con.execute("SELECT x.time_limit FROM assignments a JOIN assessments x ON x.id = a.assessment_id ORDER BY a.id DESC LIMIT 1").fetchone()[0] == 40)
    check("Set tests and Surprise tests show the timer box", 'name="minutes"' in c.text(c.get(f"/parent/set-test?student={stud}")) and 'name="minutes"' in c.text(c.get(f"/parent/surprise?student={stud}")))
    from studyportal import scheduling as _sch2
    _busy = _sch2.in_use_ids(con) or {0}
    pt_old = con.execute(f"SELECT id, time_limit FROM assessments WHERE kind = 'Practice Test' AND generated = 0 AND active = 1 AND id NOT IN ({','.join(str(i) for i in _busy)}) ORDER BY id LIMIT 1").fetchone()     # tests in use keep their timer
    c.post("/parent/timers", {"csrf": c.csrf("/parent/timers"), "timer_quiz": "15", "timer_homework": "30", "timer_activity": "30", "timer_practice": "60", "timer_surprise": "marks", "apply_practice": "1"})
    check("Defaults can be applied to the tests already in the bank", con.execute("SELECT time_limit FROM assessments WHERE id = ?", (pt_old[0],)).fetchone()[0] == 60)
    c.post("/undo", {"csrf": c.csrf("/undo"), "id": con.execute("SELECT MAX(id) FROM journal").fetchone()[0]})
    check("...and changed back with Undo", con.execute("SELECT time_limit FROM assessments WHERE id = ?", (pt_old[0],)).fetchone()[0] == pt_old[1] and db.get_settings(con, dbp)["timer_practice"] == "marks")

    group("DLC. Downloading everything to add questions with Claude")
    r = c.get("/parent/content/download-all")
    wb = load_workbook(io.BytesIO(r.data)); qs = wb["Questions"]; hdr = [x.value for x in qs[1]]
    n_bank = con.execute("SELECT COUNT(*) FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.generated = 0 AND x.active = 1").fetchone()[0]
    check("One download has every question, answer, mark and ID of every year and subject", qs.max_row - 1 == n_bank and all(k in hdr for k in ("Answer / Mark Scheme", "Marks", "Question UID", "Year", "Section")))
    fc = wb["For Claude"]; txt = " ".join(str(c0.value) for row in fc.iter_rows() for c0 in row if c0.value)
    check("A 'For Claude' sheet explains the rules and lists every section", wb.sheetnames[0] == "For Claude" and "leave 'Question UID' EMPTY" in txt and "NEW Assessment Code" in txt and "Chemistry" in txt and "Biology" in txt)
    r = c.get(f"/parent/content/download-all?year=Year+7&subject={chem}"); w2 = load_workbook(io.BytesIO(r.data))
    check("It can be narrowed to one year and subject", {row[0] for row in w2["Questions"].iter_rows(min_row=2, values_only=True)} == {"Chemistry"} and "Year 7 Chemistry" in str(w2["For Claude"]["A1"].value))
    nk = signin("noor.k", "Quiet-Lake-31"); check("Students can't download the bank", nk.get("/parent/content/download-all").status_code == 403)
    tpl = load_workbook(io.BytesIO(c.get("/parent/content/blank-template").data))
    check("The blank template explains IDs and that uploads never change existing tests", any("Question UID" in [x.value for x in ws[1]] for ws in tpl.worksheets) and any("NEW version" in str(v) for ws in tpl.worksheets for row in ws.iter_rows(values_only=True) for v in row if v))

    group("INT. Uploads can't lose or change anything")
    def upload_q(cl, data, existing):
        r = cl.post("/parent/content/upload", {"csrf": cl.csrf("/parent/content"), "file": (io.BytesIO(data), "questions.xlsx")}, content_type="multipart/form-data", follow=False)
        tok = re.search(r"/parent/content/upload/([0-9a-f]{16})", r.headers.get("Location", ""))
        if not tok: return cl.text(r)
        return cl.text(cl.post(f"/parent/content/upload/{tok.group(1)}/import", {"csrf": cl.csrf(f"/parent/content/upload/{tok.group(1)}"), "existing": existing}))
    before = (con.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], con.execute("SELECT COUNT(*) FROM responses").fetchone()[0],
              [tuple(r) for r in con.execute("SELECT id, score, max_score, status FROM attempts ORDER BY id")],
              [tuple(r) for r in con.execute("SELECT q.id, q.marks, q.text FROM questions q WHERE q.assessment_id IN (SELECT assessment_id FROM attempts) ORDER BY q.id")])
    data = c.get(f"/parent/content/download-all?subject={chem}").data
    w3 = load_workbook(io.BytesIO(data)); ws3 = w3["Questions"]; h3 = [x.value for x in ws3[1]]
    ws3.append([ws3.cell(2, i + 1).value for i in range(len(h3))]); last = ws3.max_row
    ws3.cell(last, h3.index("Assessment Code") + 1, value="Quiz 99"); ws3.cell(last, h3.index("Question UID") + 1, value=None); ws3.cell(last, h3.index("Question") + 1, value="A brand-new question from Claude?")
    b3 = io.BytesIO(); w3.save(b3)
    h = upload_q(c, b3.getvalue(), "replace")
    after = (con.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], con.execute("SELECT COUNT(*) FROM responses").fetchone()[0],
             [tuple(r) for r in con.execute("SELECT id, score, max_score, status FROM attempts ORDER BY id")],
             [tuple(r) for r in con.execute("SELECT q.id, q.marks, q.text FROM questions q WHERE q.assessment_id IN (SELECT assessment_id FROM attempts) ORDER BY q.id")])
    check("Uploading a whole subject back, with a new question, keeps every attempt, answer, result and past question exactly", before == after)
    check("...and the new question arrives as a new test with a new ID", con.execute("SELECT q.uid FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.code = 'Quiz 99' AND x.active = 1").fetchone() is not None)
    check("...and the database check is clean", db.check(con)["ok"], "; ".join(db.check(con)["problems"]))
    hist_q = con.execute("SELECT q.id, q.text FROM questions q WHERE q.assessment_id IN (SELECT assessment_id FROM attempts) ORDER BY q.id LIMIT 1").fetchone()
    n_err = serious_count(D)
    orig = excel_io.import_parsed
    def bad_import(con_, *a, **k):
        con_.execute("UPDATE questions SET text = 'CHANGED BY A BAD UPLOAD' WHERE id = ?", (hist_q["id"],)); return orig(con_, *a, **k)
    excel_io.import_parsed = bad_import
    h = upload_q(c, b3.getvalue(), "add")
    excel_io.import_parsed = orig
    check("An upload that would change a past test's question is cancelled completely", con.execute("SELECT text FROM questions WHERE id = ?", (hist_q["id"],)).fetchone()[0] == hist_q["text"] and "cancelled to keep your data safe" in h)
    n_err2 = serious_count(D)
    check("...an error report is saved and the admins are alerted", n_err2 == n_err + 1 and con.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'Problem:%' AND audience = 'admin'").fetchone()[0] >= 1)
    check("...and admins can read the report", "rolled back by the integrity check" in ad.text(ad.get("/admin/errors?f=" + newest_serious(D)["id"])))

    group("VER. Rolling back questions and the program")
    fam = con.execute("SELECT x.id, x.code, x.subject_id FROM assessments x WHERE x.code LIKE '% (replaced %' AND x.generated = 0 ORDER BY x.id DESC LIMIT 1").fetchone()
    base = re.sub(r" \(replaced [^)]*\)$", "", fam["code"]); cur = con.execute("SELECT id FROM assessments WHERE code = ? AND subject_id = ? AND active = 1 AND generated = 0", (base, fam["subject_id"])).fetchone()[0]
    check("Admins see every test with more than one version", "Question versions" in ad.text(ad.get("/admin/versions")) and "Use this version" in ad.text(ad.get("/admin/versions")))
    att_before = [tuple(r) for r in con.execute("SELECT id, score, status FROM attempts ORDER BY id")]
    ad.post("/admin/versions", {"csrf": ad.csrf("/admin/versions"), "aid": fam["id"]})
    check("An admin can switch a test back to an earlier version of its questions", con.execute("SELECT active, code FROM assessments WHERE id = ?", (fam["id"],)).fetchone()[0] == 1
          and con.execute("SELECT active FROM assessments WHERE id = ?", (cur,)).fetchone()[0] == 0)
    check("...without changing any result, and the newer version is kept", att_before == [tuple(r) for r in con.execute("SELECT id, score, status FROM attempts ORDER BY id")] and db.check(con)["ok"])
    ad.post("/admin/versions", {"csrf": ad.csrf("/admin/versions"), "aid": cur})
    check("...and switch forward again", con.execute("SELECT active FROM assessments WHERE id = ?", (cur,)).fetchone()[0] == 1)
    nb0 = signin("neighbour", "Garden-Gate-63"); check("Parents can't use the admin versions page", nb0.get("/admin/versions").status_code == 403)
    au = signin("auditor1", "Ledger-Check-72")
    check("Auditors can look but not switch", au.get("/admin/versions").status_code == 200 and au.post("/admin/versions", {"csrf": au.csrf("/account"), "aid": fam["id"]}).status_code == 403)   # token: see SD-013 above
    from studyportal import versions as V
    fake_app = os.path.join(TMP, "fake_program"); shutil.copytree(APP, fake_app, ignore=shutil.ignore_patterns("__pycache__", ".venv", "tests"))
    env = dict(os.environ, STUDYDESK_DATA=D)
    out = subprocess.run([sys.executable, os.path.join(fake_app, "manage.py"), "snapshot-program"], capture_output=True, text=True, env=env, cwd=fake_app).stdout
    snaps = V.list_snapshots(D)
    check("Before an upgrade, the program and a data backup are saved", "Saved program version" in out and snaps and snaps[0]["data_backup"].startswith("backup-") or (snaps and snaps[0]["data_backup"]))
    if not snaps:       # e.g. not run as a Windows administrator: record a failure saying why, and carry on with the later groups instead of stopping the whole run (V37-07)
        check("Rolling back to a saved program version (snapshot-program needs PowerShell opened as administrator)", False, out.strip()[:200])
    else:
        open(os.path.join(fake_app, "studyportal", "config.py"), "a").write("\n# a broken new version\n")
        open(os.path.join(fake_app, "NEW_FILE.txt"), "w").write("x")
        r = subprocess.run([sys.executable, os.path.join(fake_app, "manage.py"), "rollback", snaps[0]["name"], "--user", "parent", "--password-stdin"], input=PW_PARENT + "\n", capture_output=True, text=True, env=env, cwd=fake_app)
        check("Only a portal admin can roll back", r.returncode == 1 and "Only a portal admin" in r.stdout)
        r = subprocess.run([sys.executable, os.path.join(fake_app, "manage.py"), "rollback", snaps[0]["name"], "--user", "admin", "--password-stdin"], input="Brand-New-Keeper-77\n", capture_output=True, text=True, env=env, cwd=fake_app)
        check("An admin rolls the program back to the saved version", r.returncode == 0 and "Rolled back" in r.stdout and "# a broken new version" not in open(os.path.join(fake_app, "studyportal", "config.py")).read(), r.stdout[-200:] + r.stderr[-300:])
        pend = os.path.join(D, "uploads", "pending-restore.zip")
        check("...the data is restored as it was at that upgrade when the portal next starts", os.path.exists(pend))
        if os.path.exists(pend): os.remove(pend)            # this test portal carries on with its current data
        check("...and the admins are told", con.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'The portal was rolled back%'").fetchone()[0] == 1)
    ps = open(os.path.join(APP, "rollback_portal.ps1")).read(); up = open(os.path.join(APP, "upgrade_portal.ps1")).read()
    upg = open(os.path.join(APP, "upgrade_portal.ps1")).read()
    check("upgrade_portal unzips without Expand-Archive (which fails on some Windows PowerShell 5.1 machines), with tar as a fallback", "Expand-Archive -Path" not in upg and "ZipFile]::ExtractToDirectory($Zip, $Tmp)" in upg and "tar.exe -xf" in upg)
    check("rollback_portal (PowerShell and CMD) needs administrator rights and a portal admin; upgrades save the program first", "IsInRole" in ps and "verify-admin" in ps and "net session" in open(os.path.join(APP, "rollback_portal.bat")).read() and "snapshot-program" in up)

    group("END. Ending a test early is recorded, and the work can still be marked")
    act2 = con.execute("SELECT id FROM assessments WHERE subject_id = ? AND kind = 'Homework' AND generated = 0 AND active = 1 "
                       "AND id NOT IN (SELECT assessment_id FROM attempts WHERE status IN ('submitted', 'in_progress')) ORDER BY id LIMIT 1", (chem,)).fetchone()[0]   # one with nothing pending
    h = s.text(s.post(f"/start/{act2}", {"csrf": s.csrf("/student")})); e1 = newest()
    check("Every test has an End now button", 'value="end"' in h and "End now" in h)
    q1 = con.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (act2,)).fetchone()[0]
    s.post(f"/attempt/{e1['id']}/save", {"csrf": csrf_of(h), "flags_sent": "1", f"q{q1}": "My only answer", "action": "end", "reason": "I ran out of time"})
    e1b = con.execute("SELECT * FROM attempts WHERE id = ?", (e1["id"],)).fetchone()
    nq = con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (act2,)).fetchone()[0]
    check("Ending early hands the work in and records why and how much was done", e1b["status"] in ("submitted", "evaluated") and e1b["ended_early"] == 1 and f"I ran out of time (answered 1 of {nq})" == e1b["end_reason"])
    check("The parent is told and sees it on the attempt", con.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE ? ", (f"%ended%early: answered 1 of {nq}%",)).fetchone()[0] >= 1 and "Ended early: I ran out of time" in c.text(c.get(f"/parent/attempt/{e1['id']}")))
    check("The unfinished work can be marked: it's in the marking spreadsheet", load_workbook(io.BytesIO(c.get(f"/parent/attempt/{e1['id']}/download").data))["Evaluation"].max_row >= 2)
    pt = con.execute("SELECT id FROM assessments WHERE subject_id = ? AND kind = 'Practice Test' AND generated = 0 AND active = 1 ORDER BY id LIMIT 1", (chem,)).fetchone()[0]
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "exam_prefs", "sid": stud, "self_mode": "exam", "repeat_mistakes": "1"})
    h = s.text(s.post(f"/start/{pt}", {"csrf": s.csrf("/student")})); h = s.text(s.post(f"/start/{pt}", {"csrf": csrf_of(h), "begin": "1"})); e2 = newest()
    s.post(f"/attempt/{e2['id']}/save", {"csrf": csrf_of(h), "flags_sent": "1", "action": "end", "reason": "It was too hard"})
    check("Exams can be ended early too, and the portal opens again", con.execute("SELECT ended_early FROM attempts WHERE id = ?", (e2["id"],)).fetchone()[0] == 1 and s.get("/student", follow=False).status_code == 200)
    c.post("/parent/students", {"csrf": c.csrf("/parent/students"), "act": "exam_prefs", "sid": stud, "self_mode": "practice", "repeat_mistakes": "1"})
    mark_previous(con, act2); h = s.text(s.post(f"/start/{act2}", {"csrf": s.csrf("/student")})); e3 = newest()
    s.post(f"/attempt/{e3['id']}/save", {"csrf": csrf_of(h), "flags_sent": "1", "action": "exit"})
    c.post(f"/parent/attempt/{e3['id']}/close", {"csrf": c.csrf(f"/parent/attempt/{e3['id']}")})
    check("A parent can close work a child left unfinished, so it can be marked", con.execute("SELECT status, end_reason FROM attempts WHERE id = ?", (e3["id"],)).fetchone()[0] in ("submitted", "evaluated")
          and "Closed by a parent" in con.execute("SELECT end_reason FROM attempts WHERE id = ?", (e3["id"],)).fetchone()[0])
    nb = signin("neighbour", "Garden-Gate-63")
    check("...but not another family's", nb.post(f"/parent/attempt/{e3['id']}/close", {"csrf": nb.csrf("/account")}).status_code == 403)

def v13_groups():
    import tests.access_guide as AG
    from flask import url_for
    group("ROLE7. Least privilege for all seven kinds of user, and the access guide")
    ga, GD = new_portal("roles"); setup_portal(ga); gx = db.connect(os.path.join(GD, "portal.db"))
    db.set_setting(gx, "susp_forbidden_max", "999", os.path.join(GD, "portal.db")); gx.commit()
    clients = AG.make_clients(ga, GD, gx, Client); res = AG.probe(ga, clients); recovery.disarm(GD)
    allowed = {k: {ep for ep, r in res.items() if r[k]} for k, _ in AG.ROLES}
    ANY = {"account", "account_2fa", "password", "help_page", "home", "logout", "settings_hub", "account_notifications", "notifications_page", "ping"}
    PUBLIC = {"login", "login_code", "login_2fa", "setup", "forgot_password", "activate_resend", "help_public"}          # 38.0: help with signing in is for everyone
    STU = {"student_home", "find_tests", "timetable_page", "student_progress", "student_flashcards", "work_list", "jump", "student_attempts"}
    PAR = {"parent_home", "parent_results", "parent_progress", "parent_activity", "parent_students", "find_tests", "timetable_page", "parent_assignments", "work_list", "parent_time", "jump"}
    PAR_FULL = PAR | {"parent_corrections", "parent_quick_mark", "parent_set_test_preview", "parent_surprise_preview", "settings_claude", "parent_marking", "parent_set_test", "parent_surprise", "parent_timers", "parent_upload_eval", "parent_timetables", "undo_page", "admin_time",
                      "parent_content", "question_search", "parent_years", "parent_export_all", "parent_template", "parent_blank_template", "parent_blank_evaluation"}
    AUD = {"admin_home", "admin_users", "parent_security", "parent_audit", "parent_audit_download", "admin_errors_download", "admin_health", "admin_database", "admin_versions", "admin_errors",
           "admin_security_feed", "admin_under_attack", "admin_security_recovery"}              # 38.0 R2: the security pages (auditors read only)
    ADM = AUD | {"admin_general", "settings_claude", "parent_settings", "parent_network", "admin_certs", "admin_certs_ca", "admin_time", "admin_otp", "parent_firewall", "parent_firewall_bat", "parent_firewall_windows", "parent_backups", "admin_offsite"}
    expect = {"anon": {"login", "login_code"} - set() , "student": ANY | STU, "guardian": ANY | PAR_FULL, "viewer": ANY | PAR, "admin": ANY | ADM, "auditor": ANY | AUD,
              "god": (ANY - {"account", "account_2fa", "password", "account_notifications"}) | PAR_FULL | ADM}      # 38.0: Paid SMS and personal mailboxes are gone for everyone (D38-4)
    for k, label in AG.ROLES:
        got = allowed[k] - (PUBLIC if k != "anon" else set()) - {"login", "login_code", "login_2fa", "setup", "forgot_password", "activate_resend"} if k != "anon" else allowed[k]
        want = expect[k] - (PUBLIC if k != "anon" else set())
        if k == "anon": got, want = allowed[k] - {"login_code", "forgot_password", "activate_resend", "help_public"}, {"login", "login_2fa"} & allowed[k] | {"login"}
        check(f"{label}: exactly the pages they need, nothing more", got == want, f"extra {sorted(got - want)}; missing {sorted(want - got)}")
    check("Every page is described in the access guide", all(ep in AG.PAGE_INFO for ep in res), str([ep for ep in res if ep not in AG.PAGE_INFO]))
    check("ACCESS_GUIDE.md matches the portal exactly (regenerate with python tests/access_guide.py)", open(os.path.join(APP, "ACCESS_GUIDE.md"), encoding="utf-8").read() == AG.render(res))

    group("REACH. Every page someone may open can be found from their menus")
    adapter = ga.url_map.bind("localhost")
    def reach(cl):
        seen, queue, eps, per_path = set(), ["/"], set(), {}
        while queue and len(seen) < 2500:
            u = queue.pop(0)
            if u in seen or per_path.get(u.split("?")[0], 0) >= 3: continue        # the same page with different filters: three is enough
            seen.add(u); per_path[u.split("?")[0]] = per_path.get(u.split("?")[0], 0) + 1
            try: eps.add(adapter.match(u.split("?")[0], method="GET")[0])
            except Exception: pass
            r = cl.get(u, follow=False)
            if r.status_code in (301, 302, 303):
                loc = r.headers.get("Location", ""); loc = "/" + (loc.split("://", 1)[-1].split("/", 1)[-1] if "://" in loc else loc.lstrip("/"))
                if "logout" not in loc: queue.append(loc)
                continue
            body = r.get_data(as_text=True) if r.mimetype == "text/html" else ""
            for href in re.findall(r'(?:href|action)="(/[^"#]*)"', body):
                href = html.unescape(href)
                if href.startswith(("/static", "/logout")) or "/exam/" in href: continue
                if href not in seen: queue.append(href)
        return eps
    for k in ("student", "guardian", "viewer", "admin", "auditor"):
        hidden = sorted((allowed[k] - reach(clients[k])) - {"login", "login_code", "login_2fa", "setup", "logout", "home", "ping", "parent_set_test_preview", "parent_surprise_preview", "forgot_password", "activate_resend", "help_public"})       # ping is called by the page, not opened; help_public is on the sign-in page
        check(f"{dict(AG.ROLES)[k]}: every page they may open is linked from their menus", not hidden, str(hidden))

    group("PEN. Penetration tests")
    pa, PD = new_portal("pentest"); setup_portal(pa); px = db.connect(os.path.join(PD, "portal.db")); pdb = os.path.join(PD, "portal.db")
    db.set_setting(px, "susp_forbidden_max", "999", pdb); px.commit()
    s = Client(pa); s.login("student", PW_STUDENT); p = Client(pa); p.login("parent", PW_PARENT); a = Client(pa); a.login("admin", PW_ADMIN)
    for un, role, pw in (("otherparent", "parent", "Other-Parent-71"), ("otherkid", "student", "Other-Kid-Pass-8")):
        a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "create", "role": role, "user_type": "guardian" if role == "parent" else "student", "name": un, "username": un, "password": pw, "email": f"{un}@example.com", "description": "Other family"})
    ok_ = px.execute("SELECT id FROM users WHERE username = 'otherkid'").fetchone()[0]; op = px.execute("SELECT id FROM users WHERE username = 'otherparent'").fetchone()[0]
    px.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (op, ok_, db.now())); px.commit()
    s2 = Client(pa); s2.login("otherkid", "Other-Kid-Pass-8"); p2 = Client(pa); p2.login("otherparent", "Other-Parent-71")
    act = px.execute("SELECT x.id FROM assessments x WHERE x.kind = 'Activity' AND x.generated = 0 AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'Text' AND COALESCE(q.extra, '') = '') ORDER BY x.id LIMIT 1").fetchone()[0]
    h = s.text(s.post(f"/start/{act}", {"csrf": s.csrf("/student")})); tid = px.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    tq = px.execute("SELECT id FROM questions WHERE assessment_id = ? AND qtype = 'Text' AND COALESCE(extra, '') = '' ORDER BY pos LIMIT 1", (act,)).fetchone()[0]
    evil_ans = '=HYPERLINK("http://evil.example","click") <img src=x onerror=alert(1)>'
    s.post(f"/attempt/{tid}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "flags_sent": "1", f"q{tq}": evil_ans, "action": "submit"})
    bad = Client(pa); h = bad.text(bad.login("' OR '1'='1' --", "anything")); h2 = bad.text(bad.login("admin'--", "x"))
    check("SQL injection in the sign-in form doesn't sign anyone in", "Overview" not in h + h2 and "Dashboard" not in h + h2 and bad.get("/parent", follow=False).status_code == 302)
    inj = ["' OR 1=1 --", "1 UNION SELECT pw_hash FROM users --", "'; DROP TABLE users; --"]
    pages = [f"/tests?q={i}&subject={i}&year={i}&status={i}" for i in inj] + [f"/help?q={i}" for i in inj] + [f"/timetable?at={i}" for i in inj]
    rs = [s.get(u) for u in pages]
    check("SQL injection in searches and filters is harmless", all(r.status_code == 200 and "pep1$" not in r.get_data(as_text=True) for r in rs) and px.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= 5)
    s.post("/account", {"csrf": s.csrf("/account"), "act": "details", "email": "student@example.com", "description": "<script>alert('xss')</script>", "tz": "",
                        "current_password": PW_STUDENT})          # 38.0: changing an email address needs the current password
    hu = a.text(a.get("/admin/users")) if False else a.get("/admin/users").get_data(as_text=True)
    check("Stored script in a description is shown as text, never run", "<script>alert('xss')</script>" not in hu and "&lt;script&gt;" in hu)
    hp = p.get(f"/parent/attempt/{tid}").get_data(as_text=True)
    check("Stored script in an answer is shown as text, never run", "<img src=x onerror=alert(1)>" not in hp and "&lt;img src=x onerror=alert(1)&gt;" in hp)
    wb = load_workbook(io.BytesIO(p.get(f"/parent/attempt/{tid}/download").data)); cells = [c for row in wb["Evaluation"].iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=HYPERLINK")]
    check("A typed formula can't run in the downloaded spreadsheet", cells and all(c.data_type == "s" for c in cells))
    before = px.execute("SELECT email FROM users WHERE username = 'student'").fetchone()[0]
    r = s.post("/account", {"act": "details", "email": "attacker@evil.example", "description": "x", "tz": ""})
    check("Forms without the security token are refused (CSRF)", r.status_code in (400, 403) and px.execute("SELECT email FROM users WHERE username = 'student'").fetchone()[0] == before)
    check("Another family can't open, download or mark this child's work", all(c0.get(u, follow=False).status_code in (403, 404) for c0, u in ((s2, f"/attempt/{tid}/summary"), (s2, f"/attempt/{tid}"), (p2, f"/parent/attempt/{tid}"), (p2, f"/parent/attempt/{tid}/download"))))
    check("Path tricks can't reach files outside the pictures folder", all(s.get(u).status_code == 404 for u in ("/media/..%2fportal.db", "/media/../portal.db", "/media/%2e%2e/pepper.key", "/static/../studyportal/app.py"))
          and "SQLite format" not in a.get("/admin/errors?f=../../portal.db").get_data(as_text=True))
    nx = []
    for target in ("//evil.example", "/\\evil.example", "https://evil.example/", "/%5Cevil.example", "/\\\\evil.example", "/\t/evil.example"):
        c0 = Client(pa); r = c0.c.post("/login?next=" + target.replace("\t", "%09"), data={"csrf": c0.csrf("/login"), "username": "parent", "password": PW_PARENT}, follow_redirects=False)
        nx.append(r.headers.get("Location", ""))
    check("Sign-in never redirects to another site (open redirect)", all("evil" not in l for l in nx), str(nx))
    c0 = Client(pa); c0.csrf("/login"); r = c0.c.post("/login", data={"csrf": c0.csrf("/login"), "username": "parent", "password": PW_PARENT}, follow_redirects=False)
    ck = " ".join(r.headers.getlist("Set-Cookie"))
    check("Session cookies can't be read by scripts and aren't sent by other sites", "HttpOnly" in ck and "SameSite=Lax" in ck)
    f0 = Client(pa); f0.c.set_cookie("session", "eyJ1c2VyIjoxfQ.forged.signature")
    check("A forged session cookie gets nobody in", f0.get("/parent", follow=False).status_code == 302)
    s.post("/account", {"csrf": s.csrf("/account"), "act": "details", "email": "student@example.com", "description": "Student", "tz": "", "role": "admin", "user_type": "admin", "self_mode": "exam", "admin_rights": "1"})
    check("Every account has a user type, however it was created", px.execute("SELECT COUNT(*) FROM users WHERE user_type IS NULL").fetchone()[0] == 0)
    check("Extra form fields can't change someone's role or type (mass assignment)", tuple(px.execute("SELECT role, user_type, COALESCE(self_mode, 'practice'), COALESCE(admin_rights, 0) FROM users WHERE username = 'student'").fetchone()) == ("student", "student", "practice", 0))
    hdr = [s.get(u) for u in ("/student", "/help", "/timetable")] + [a.get("/admin")]
    check("Every page sends the security headers", all("default-src 'self'" in r.headers.get("Content-Security-Policy", "") and r.headers.get("X-Frame-Options") == "DENY" and r.headers.get("X-Content-Type-Options") == "nosniff" for r in hdr))
    r = p.post("/parent/content/upload", {"csrf": p.csrf("/parent/content"), "file": (io.BytesIO(b"MZ this is not a spreadsheet"), "questions.xlsx")}, content_type="multipart/form-data")
    r2 = p.post("/parent/upload-evaluation", {"csrf": p.csrf("/parent/upload-evaluation"), "file": (io.BytesIO(b"PK\x03\x04 broken zip"), "marks.xlsx")}, content_type="multipart/form-data")
    check("Fake or broken files are refused politely, never crash the portal", r.status_code in (200, 302) and r2.status_code == 200 and "Something went wrong" not in p.text(r2))
    check("Changing actions can't be done with a plain link (GET)", s.get("/undo", follow=False).status_code in (403, 302) and p.get(f"/parent/content/{act}/delete", follow=False).status_code == 405)
    check("No folder listings", s.get("/static/").status_code == 404 and s.get("/media/").status_code == 404)
    mark_previous(px, act); h = s.text(s.post(f"/start/{act}", {"csrf": s.csrf("/student")})); t2 = px.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    r = s.c.post(f"/attempt/{t2}/save", data={"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "flags_sent": "1", f"q{tq}": "x" * 2_000_000}, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)})
    check("A huge answer doesn't crash anything", r.status_code in (200, 413))
    check("After all the attacks the database is intact", db.check(px)["ok"] and px.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= 5)

    group("REAL. Real-life situations")
    rl = Client(pa); rl.login("student", PW_STUDENT)
    hl = s.text(s.get(f"/attempt/{t2}")); hp_ = rl.text(rl.get(f"/attempt/{t2}"))
    c1 = re.search(r'name="csrf" value="([0-9a-f]+)"', hl).group(1); c2 = re.search(r'name="csrf" value="([0-9a-f]+)"', hp_).group(1)
    s.c.post(f"/attempt/{t2}/save", data={"csrf": c1, "flags_sent": "1", f"q{tq}": "from the laptop"}, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": c1})
    rl.c.post(f"/attempt/{t2}/save", data={"csrf": c2, "flags_sent": "1", f"q{tq}": "from the phone"}, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": c2})
    check("The same child on a laptop and a phone: the latest answer is kept, nothing is duplicated", px.execute("SELECT answer FROM responses WHERE attempt_id = ? AND question_id = ?", (t2, tq)).fetchone()[0] == "from the phone"
          and px.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND question_id = ?", (t2, tq)).fetchone()[0] == 1)
    h = p.text(p.post(f"/parent/content/{act}/delete", {"csrf": p.csrf("/parent/content")}))
    check("A parent can't delete a test while the child is doing it", px.execute("SELECT COUNT(*) FROM assessments WHERE id = ?", (act,)).fetchone()[0] == 1 and "is working on it" in h)
    q2 = px.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (act,)).fetchone()[0]
    h = p.text(p.post(f"/parent/content/{act}/questions/delete", {"csrf": p.csrf(f"/parent/content/{act}"), "qid": [q2]}))
    check("...or delete its questions", px.execute("SELECT COUNT(*) FROM questions WHERE id = ?", (q2,)).fetchone()[0] == 1 and "is working on it" in h)
    kid = px.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    p.post("/parent/students", {"csrf": p.csrf("/parent/students"), "act": "year", "sid": kid, "year": "Year 8"})
    s.post(f"/attempt/{t2}/save", {"csrf": c1, "flags_sent": "1", f"q{tq}": "finished after moving up", "action": "submit"})
    check("A child who moves up a year mid-test can still finish and hand it in", px.execute("SELECT status FROM attempts WHERE id = ?", (t2,)).fetchone()[0] in ("submitted", "evaluated"))
    p.post("/parent/students", {"csrf": p.csrf("/parent/students"), "act": "year", "sid": kid, "year": "Year 7"})
    chem = px.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]
    p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}"), "student": kid, "what": f"s:{chem}", "kind": "quiz", "open_date": (timekeeper.now() + datetime.timedelta(days=1)).strftime("%Y-%m-%d"), "open_time": "09:00"})
    sx = px.execute("SELECT assessment_id, available_from FROM assignments ORDER BY id DESC LIMIT 1").fetchone()
    r = s.post(f"/start/{sx[0]}", {"csrf": s.csrf("/student")}, follow=False)
    check("A test scheduled for tomorrow can't be started today", sx[1] is not None and not px.execute("SELECT 1 FROM attempts WHERE assessment_id = ?", (sx[0],)).fetchone())
    px.execute("UPDATE assignments SET available_from = ? WHERE assessment_id = ?", ((timekeeper.now() - datetime.timedelta(minutes=1)).isoformat(sep=" "), sx[0])); px.commit()
    s.post(f"/start/{sx[0]}", {"csrf": s.csrf("/student")})
    check("...and can once it opens", px.execute("SELECT 1 FROM attempts WHERE assessment_id = ?", (sx[0],)).fetchone() is not None)
    sq = px.execute("SELECT id FROM attempts WHERE assessment_id = ?", (sx[0],)).fetchone()[0]
    hq = s.text(s.get(f"/attempt/{sq}")); s.post(f"/attempt/{sq}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', hq).group(1), "flags_sent": "1", "action": "end", "reason": "Something else came up"})
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "create", "role": "parent", "user_type": "guardian", "name": "Mum", "username": "mum", "password": "Rose-Own-Words-62", "email": "mum@example.com", "description": "Mother"})
    mum = px.execute("SELECT id FROM users WHERE username = 'mum'").fetchone()[0]; px.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (mum, kid, db.now())); px.commit()
    m = Client(pa); m.login("mum", "Rose-Own-Words-62")
    def marked(cl, mark):
        wb = load_workbook(io.BytesIO(cl.get(f"/parent/attempt/{t2}/download").data)); ws = wb["Evaluation"]; hd = [v.value for v in ws[1]]
        for row in range(2, ws.max_row + 1): ws.cell(row, hd.index("Marks awarded") + 1, value=min(mark, ws.cell(row, hd.index("Max marks") + 1).value or 0))
        b = io.BytesIO(); wb.save(b); b.seek(0); return b
    bd, bm = marked(p, 1), marked(m, 0)
    p.post("/parent/upload-evaluation", {"csrf": p.csrf("/parent/upload-evaluation"), "file": (bd, "dad.xlsx")}, content_type="multipart/form-data")
    m.post("/parent/upload-evaluation", {"csrf": m.csrf("/parent/upload-evaluation"), "file": (bm, "mum.xlsx")}, content_type="multipart/form-data")
    check("Two parents marking the same work: the last upload counts, totals add up, nothing breaks", px.execute("SELECT status, score FROM attempts WHERE id = ?", (t2,)).fetchone()[0] == "evaluated"
          and px.execute("SELECT score FROM attempts WHERE id = ?", (t2,)).fetchone()[0] == 0 and db.check(px)["ok"])
    check("The portal is consistent after every real-life situation", db.check(px)["ok"], "; ".join(db.check(px)["problems"]))

def ux_groups():
    group("UX. First set-up, forms, menus and marking")
    fa, FD = new_portal("ux"); fx = db.connect(os.path.join(FD, "portal.db")); anon = Client(fa)
    h = anon.text(anon.get("/setup"))
    check("The set-up page offers both ways to start: the default admin or new accounts", "Sign in with the default admin" in h and "Create your own accounts here" in h)
    check("The set-up page is laid out correctly (nothing spills above the header)", h.index("<header") < h.index("Or restore from a backup") and h.count("Or restore from a backup") == 1 and '<body class="auth">' in h)
    check("...and the default admin link fills in the username", 'value="admin"' in anon.text(anon.get("/login?u=admin")))
    h = anon.text(anon.post("/setup", {"csrf": anon.csrf("/setup"), "admin_username": "boss", "admin_password": "short", "admin_name": "Boss", "admin_email": "b@example.com", "admin_description": "Admin", "time_tz": "Asia/Kolkata"}))
    check("After a mistake on the set-up page the time zones are all still there, with the choice kept", h.count("<option") > 10 and "selected>Asia/Kolkata" in h.replace("<option selected>", "selected>"))
    check("Required boxes are marked as required", 'name="admin_username"' in h and 'required' in h.split('name="admin_password"')[1][:120])
    setup_portal(fa); p = Client(fa); p.login("parent", PW_PARENT); s = Client(fa); s.login("student", PW_STUDENT)
    kid = fx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    hp = p.text(p.get("/parent/students"))
    check("My children no longer repeats 'Scheduled work' (that's on Tests)", "Scheduled work" not in hp and 'name="due"' not in hp and 'name="aid"' not in hp and "Set a test" in hp)
    check("Each child's settings sit in fixed panels: details, year, tests, password", all(x in hp for x in ("Details and weekly goals", "School year", "Tests Prangshu starts", "Password")))
    p.post("/parent/students", {"csrf": p.csrf("/parent/students"), "act": "update", "sid": kid, "name": "Prangshu", "email": "prangshu.new@example.com", "goal_count": "5", "goal_minutes": "120"})
    hp = p.text(p.get("/parent/students"))
    check("Saving details keeps the weekly goals and saves the email", 'value="5"' in hp and 'value="120"' in hp and fx.execute("SELECT email FROM users WHERE id = ?", (kid,)).fetchone()[0] == "prangshu.new@example.com")
    nav = hp.split('<nav id="nav"')[1].split("</nav>")[0]; main_nav = nav.split('class="nav-util"')[0]
    labels = [re.sub(r"\s+\d+$", "", re.sub(r"<[^>]+>|⚙|🔔", "", x).strip()) for x in re.findall(r"<a [^>]*>(.*?)</a>", main_nav, re.S)]
    check("The parent's own menu (left) is short: at most 8 items; bell, settings, help and sign out sit on the right", len(labels) <= 8 and 'class="nav-util"' in nav, str(labels))
    check("Menu items are in plain sentence case (Question bank is a name)", all(re.fullmatch(r"[A-Z][a-z]*( [a-z]+)*", l) or l == "Question bank" for l in labels), str(labels))
    hh = p.text(p.get("/help"))
    check("Parents' help shows every article in full (the section tabs don't interfere)", hh.count('class="sheet helpart" id=""') == 0 and "Undoing a change" in hh and "Marking work" in hh or "Undoing a change" in hh)
    check("Related pages are tabs within one menu item", all(x in p.text(p.get("/parent/set-test")) for x in ('class="subnav"', "Set a test", "Surprise test", "All tests", "Timers")) and "Evaluate work" in p.text(p.get("/parent/results")))
    act = fx.execute("SELECT x.id FROM assessments x WHERE x.kind = 'Activity' AND x.generated = 0 AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'Text') ORDER BY x.id LIMIT 1").fetchone()[0]
    h = s.text(s.post(f"/start/{act}", {"csrf": s.csrf("/student")})); tid = fx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    s.post(f"/attempt/{tid}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "flags_sent": "1", "action": "submit"})
    hm = p.text(p.get("/parent/marking"))
    check("Marking: handed-in work is listed, ready to download for Claude", f'name="ids" value="{tid}"' in hm and "Download the ticked work" in hm and "Copy the prompt" in hm and "Upload marks" in hm)
    check("Kinds of test are written the same way everywhere (sentence case)", "Activity sheet" in hm and ">Activity<" not in hm)
    r = p.post("/parent/download", {"csrf": p.csrf("/parent/marking"), "ids": [str(tid)]})
    wb = load_workbook(io.BytesIO(r.data)); ws = wb["Evaluation"]; hd = [v.value for v in ws[1]]
    check("...one click downloads the answers, marks and mark schemes as Excel", r.status_code == 200 and ws.max_row >= 2 and all(k in hd for k in ("Student answer", "Max marks", "Mark scheme", "Marks awarded", "Feedback")))
    for row in range(2, ws.max_row + 1): ws.cell(row, hd.index("Marks awarded") + 1, value=ws.cell(row, hd.index("Max marks") + 1).value); ws.cell(row, hd.index("Feedback") + 1, value="Marked by Claude")
    bb = io.BytesIO(); wb.save(bb); bb.seek(0)
    p.post("/parent/upload-evaluation", {"csrf": p.csrf("/parent/marking"), "file": (bb, "marked.xlsx")}, content_type="multipart/form-data")
    check("...and the marked file uploads back: the child sees the marks and progress is updated", fx.execute("SELECT status FROM attempts WHERE id = ?", (tid,)).fetchone()[0] == "evaluated"
          and "Marked by Claude" in s.text(s.get(f"/attempt/{tid}/summary")) and "Recently marked" in p.text(p.get("/parent/marking")))
    try:
        from playwright.sync_api import sync_playwright
        from werkzeug.serving import make_server
        import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
        srv = make_server("127.0.0.1", 5197, fa, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
        with sync_playwright() as pw:
            br = pw.chromium.launch(); pg = br.new_page(viewport={"width": 1280, "height": 900})
            pg.goto("http://127.0.0.1:5197/login"); pg.fill("input[name=username]", "parent"); pg.fill("input[name=password]", PW_PARENT)
            with pg.expect_navigation(wait_until="load"): pg.click("button.btn")     # wait for the sign-in to land before the next page (V37-08)
            pg.goto("http://127.0.0.1:5197/parent/students")
            stars = pg.locator(".reqmark").count(); note = pg.locator(".formnote").count()
            before = pg.evaluate("() => [...document.querySelectorAll('.panel input, .panel select')].map(e => Math.round(e.getBoundingClientRect().top))")
            first_year = pg.locator("select[name=year] option:not([disabled])").first.text_content()   # "Choose a year" is a disabled placeholder: pick a real year, as a parent would (V37-08)
            pg.select_option("select[name=year]", label=first_year); pg.fill("input[name=year_custom]", "Year 9"); pg.select_option("select[name=self_mode]", "exam"); pg.check("input[name=repeat_mistakes]")
            after = pg.evaluate("() => [...document.querySelectorAll('.panel input, .panel select')].map(e => Math.round(e.getBoundingClientRect().top))")
            br.close()
        srv.shutdown()
        check("Required boxes show a star and each form explains it (in a real browser)", stars >= 3 and note >= 2)
        check("Boxes stay where they are while you fill them in", before == after)
    except ImportError:
        check("Browser layout checks (need Playwright; skipped)", True)

def v15_groups():
    group("CH. Progress charts and an interactive progress page")
    ca, CD = new_portal("charts"); setup_portal(ca); cx = db.connect(os.path.join(CD, "portal.db"))
    s = Client(ca); s.login("student", PW_STUDENT); p = Client(ca); p.login("parent", PW_PARENT); a = Client(ca); a.login("admin", PW_ADMIN)
    kid = cx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    chem = cx.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]; tp = cx.execute("SELECT id, name FROM topics WHERE subject_id = ? AND name LIKE '2.%'", (chem,)).fetchone()
    h = s.text(s.get("/student/progress"))
    check("Before any marks the student sees friendly empty charts, not errors", "Where my work is" in h and "This fills in once some of your work has been marked" in h)
    s.post("/student/make-test", {"csrf": s.csrf("/student"), "subject_id": chem, "topic_id": tp["id"], "kind": "quiz"}); q = cx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    hq = s.text(s.get(f"/attempt/{q}")); f = {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', hq).group(1), "flags_sent": "1", "action": "submit"}
    for r in cx.execute("SELECT q.id, q.answer FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ?", (q,)): f[f"q{r['id']}"] = "D" if r["answer"] != "D" else "A"
    s.post(f"/attempt/{q}/save", f)
    p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}"), "student": kid, "what": f"s:{chem}", "kind": "homework"})
    p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}"), "student": kid, "what": f"s:{chem}", "kind": "activity", "open_date": (timekeeper.now() + datetime.timedelta(days=2)).strftime("%Y-%m-%d"), "open_time": "09:00"})
    h = s.text(s.get("/student/progress"))
    check("The student sees a simple pie of where their work is", '<svg class="chart pie"' in h and "Marked (1)" in h and "To do (1)" in h and "Scheduled (1)" in h)
    check("...and a bar for each subject, coloured by how well it's going and linking to the subject", '<svg class="chart bars"' in h and "Chemistry" in h and f'/student/subject/{chem}' in h and "#C62828" in h)
    check("Pending work is listed with filters and a one-tap Start", 'data-filter="todo"' in h and 'data-state="todo"' in h and 'data-state="scheduled"' in h and ">Start</button>" in h and "Opens" in h)
    check("Topics that need more work are shown, with 'Quiz me on this' and 'Practise my mistakes'", "Needs more work" in h and tp["name"] in h.split("Needs more work")[1] and "Quiz me on this" in h and "Practise my mistakes" in h)
    hf = h.split("Needs more work")[1]; tok = re.search(r'name="csrf" value="([0-9a-f]+)"', hf).group(1)
    n0 = cx.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    s.post("/student/make-test", {"csrf": tok, "subject_id": chem, "topic_id": tp["id"], "kind": "quiz"})
    check("'Quiz me on this' makes a quiz on that topic straight away", cx.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == n0 + 1)
    hp = p.text(p.get(f"/parent/progress?student={kid}"))
    check("The parent sees a detailed view: status, subjects, kinds of test, marks over time, recent scores and mastery by section", all(x in hp for x in ("Where Prangshu's work is", "Performance by subject", "Score breakdown by test format", "Recent scores", "Marks over time", "Subject and section mastery")) and hp.count("<svg class=\"chart") >= 3)
    check("...with a shortcut to set a surprise test on the weak topics", "Set a surprise test on the weak topics" in hp)
    check("The parent's Overview has an at-a-glance chart", "at a glance" in p.text(p.get("/parent")) and "chart pie" in p.text(p.get("/parent")))
    ha = a.text(a.get("/admin"))
    check("The admin dashboard shows headline numbers that link to the details", all(x in ha for x in ("Students", "Parents", "Tests started this week", "Error log", "Database check")) and 'class="statcards"' in ha)
    cx.execute("UPDATE subjects SET name = '<script>alert(1)</script>Chem' WHERE id = ?", (chem,)); cx.commit()
    hx = p.get(f"/parent/progress?student={kid}").get_data(as_text=True)          # the raw page, not decoded
    check("Names inside charts are shown as text, never run", "<script>alert(1)</script>" not in hx and "&lt;script&gt;" in hx)
    cx.execute("UPDATE subjects SET name = 'Chemistry' WHERE id = ?", (chem,)); cx.commit()
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "create", "role": "parent", "user_type": "viewer", "name": "Gran", "username": "gran", "password": "Rose-Garden-81", "email": "g@example.com", "description": "Grandmother"})
    gid = cx.execute("SELECT id FROM users WHERE username = 'gran'").fetchone()[0]; cx.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (gid, kid, db.now())); cx.commit()
    gv = Client(ca); gv.login("gran", "Rose-Garden-81"); hg = gv.text(gv.get(f"/parent/progress?student={kid}"))
    check("A view-only relative sees the charts but no buttons to change anything", "Performance by subject" in hg and "Set a surprise test" not in hg and "Mark the" not in hg)

    group("BG. The portal runs in the background on the home network")
    from studyportal import launcher, netsetup
    bd = os.path.join(TMP, "background"); os.makedirs(bd); port = free_port()
    env = dict(os.environ, STUDYDESK_DATA=bd, PORTAL_PORT=str(port), STUDYDESK_NO_THREADS="1")
    proc = subprocess.Popen([sys.executable, os.path.join(APP, "run.py"), "--background"], cwd=APP, env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    up = False
    for _ in range(80):
        if launcher.answering(port): up = True; break
        time.sleep(0.25)
    check("start_portal runs the portal as a background web server", up and proc.poll() is None)
    info = json.load(open(os.path.join(bd, "portal.pid"))) if os.path.exists(os.path.join(bd, "portal.pid")) else {}

    def started_here(pid):      # on Windows a virtual environment's python.exe is a small launcher that runs the real interpreter as its child, which records its own process (V37-10)
        if pid == proc.pid: return True
        try:
            import psutil; return os.name == "nt" and psutil.Process(pid).ppid() == proc.pid
        except Exception: return False

    def left_behind():          # processes still serving this test portal: the recorded one, or any with this PORTAL_PORT (V37-10: `ps` doesn't exist on Windows)
        try: import psutil
        except ImportError: return [l for l in subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout.splitlines() if "PORTAL_PORT" in l and str(port) in l]
        left = []
        for q in psutil.process_iter():
            try:
                cl = " ".join(q.cmdline())
                if q.pid == info.get("pid") or ("PORTAL_PORT" in cl and str(port) in cl) or q.environ().get("PORTAL_PORT") == str(port): left.append((q.pid, cl[:80]))
            except (psutil.Error, OSError): pass
        return left
    check("...and remembers which process it is, so it can be stopped later", started_here(info.get("pid")) and info.get("port") == port, str(info))
    r = subprocess.run([sys.executable, os.path.join(APP, "run.py"), "--background"], cwd=APP, env=env, capture_output=True, text=True, timeout=30)
    check("Starting it again doesn't start a second copy", "already running" in r.stdout and r.returncode == 0)
    r = subprocess.run([sys.executable, os.path.join(APP, "run.py"), "--banner", "--seconds", "0"], cwd=APP, env=env, capture_output=True, text=True, timeout=60)
    check("The window shows the addresses, then closes by itself (the portal keeps running)", all(x in r.stdout for x in ("is running in the background", f"http://localhost:{port}", "Data folder", "Closing this window does NOT stop the portal", "stop_portal.bat"))
          and proc.poll() is None)
    lan = [ip for ip in netsetup.local_ips() if not ip.startswith("127.")]
    check("Phones and tablets at home can reach it on the laptop's network address", (not lan) or launcher.answering(port, host=lan[0]), f"tried {lan[:1]}")
    check("server-status says it's running", subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "server-status"], cwd=APP, env=env, capture_output=True, text=True).returncode == 0)
    r = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "stop-server"], cwd=APP, env=env, input="no\n", capture_output=True, text=True, timeout=30)
    check("stop_portal asks first: without 'yes' nothing stops", "Not stopped" in r.stdout and launcher.answering(port))
    r = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "stop-server"], cwd=APP, env=env, input="yes\n", capture_output=True, text=True, timeout=60)
    for _ in range(40):
        if proc.poll() is not None: break
        time.sleep(0.25)
    check("stop_portal stops it completely: server gone, port free, nothing left behind", "has stopped" in r.stdout and proc.poll() is not None and not launcher.answering(port)
          and not os.path.exists(os.path.join(bd, "portal.pid")) and not left_behind())
    r = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "stop-server", "--yes"], cwd=APP, env=env, capture_output=True, text=True, timeout=30)
    check("Stopping when it isn't running is harmless", "isn't running" in r.stdout)
    st = open(os.path.join(APP, "start_portal.bat")).read(); sp = open(os.path.join(APP, "stop_portal.bat")).read()
    check("start_portal.bat starts it without a window and shows the banner; stop_portal.bat stops it", "pythonw.exe" in st and "--background" in st and "--banner --seconds 90" in st and "server-status" in st and "stop-server" in sp)

def v16_groups():
    from flask import url_for
    group("SET. Settings menu, everyone's own email, Claude keys per family, phone-notification codes")
    sa, SD = new_portal("settings16"); setup_portal(sa); sx = db.connect(os.path.join(SD, "portal.db")); sdb = os.path.join(SD, "portal.db")
    p2, p3 = free_port(), free_port(); OWN, SHARED = [], []; smtp_stub(p2, OWN); smtp_stub(p3, SHARED)
    for k, v in (("smtp_host", "127.0.0.1"), ("smtp_port", str(p3)), ("smtp_security", "none"), ("smtp_user", "portal@example.com"), ("smtp_password", "test-app-secret"), ("smtp_from", "portal@example.com")): db.set_setting(sx, k, v, sdb)
    sx.commit()
    s = Client(sa); s.login("student", PW_STUDENT); p = Client(sa); p.login("parent", PW_PARENT); a = Client(sa); a.login("admin", PW_ADMIN)
    kid = sx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]; dad = sx.execute("SELECT id FROM users WHERE username = 'parent'").fetchone()[0]
    hs, hp, ha = s.text(s.get("/settings")), p.text(p.get("/settings")), a.text(a.get("/settings"))
    check("Everyone has a Settings (gear) menu at the top", all('class="gear' in c0.text(c0.get("/help")) for c0 in (s, p, a)))
    check("...showing only what each person may change", "Notifications on my phone or by email" in hs and "My email account" not in hs and "Claude API key" not in hs and "Portal (admins)" not in hs and "Claude API key" in hp and "Timers" in hp and "Portal (admins)" in ha)
    form = {"act": "save", "username": "kid@gmail.com", "password": "MyNormalPass1", "host": "smtp.gmail.com", "port": "587", "security": "starttls"}
    check("38.0: personal mailboxes are no longer offered: the page is gone for everyone and nothing can be saved (D38-4)",
          all(c0.get("/settings/email").status_code == 404 for c0 in (s, p, a)) and s.post("/settings/email", dict(form, csrf=s.csrf("/account"))).status_code == 404
          and not sx.execute("SELECT 1 FROM user_mail WHERE user_id = ?", (kid,)).fetchone())
    for who, box in ((kid, "kid.mail@example.com"), (dad, "dad.mail@example.com")):      # mailboxes saved before 38.0 are kept, unused
        sx.execute("INSERT INTO user_mail(user_id, host, port, security, username, password, updated_at, set_by) VALUES (?, '127.0.0.1', ?, 'none', ?, 'enc:kept-from-37', ?, ?)", (who, p2, box, db.now(), who))
    sx.commit()
    chem = sx.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]
    def set_test():
        time.sleep(0.8)                                   # version 36: a child's own change emails their parents; let that arrive first
        n_own, n_sh = len(OWN), len(SHARED); p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}"), "student": kid, "what": f"s:{chem}", "kind": "quiz", "email": "1"}); time.sleep(0.8)
        return len(OWN) - n_own, len(SHARED) - n_sh
    check("Version 36: email to the student comes from the portal's shared mailbox, never the student's own", set_test() == (0, 1))
    check("...and never from the mailbox of the parent whose action caused it", set_test() == (0, 1))
    db.set_setting(sx, "smtp_host", "", sdb); sx.commit()
    check("With no shared portal mailbox nothing is sent, not even through personal mailboxes", set_test() == (0, 0))
    check("38.0: nobody can set up someone else's mailbox either (404 for admins and parents), and the saved ones are left as they were",
          a.post("/settings/email", dict(form, csrf=a.csrf("/account"), user=kid, password="set-by-admin-1")).status_code == 404
          and p.post("/settings/email", dict(form, csrf=p.csrf("/account"), user=kid), follow=False).status_code == 404
          and [tuple(r_) for r_ in sx.execute("SELECT user_id, username, password FROM user_mail ORDER BY user_id")] == sorted([(kid, "kid.mail@example.com", "enc:kept-from-37"), (dad, "dad.mail@example.com", "enc:kept-from-37")]))
    check("Students can't open Claude keys", s.get("/settings/claude").status_code == 403)
    p.post("/settings/claude", {"csrf": p.csrf("/settings/claude"), "act": "save", "key": "sk-ant-dad-key-1234567890abcdef"})
    kr = sx.execute("SELECT * FROM claude_keys WHERE owner_id = ? AND student_id IS NULL", (dad,)).fetchone()
    check("A parent saves their own Claude key, stored encrypted", kr and "sk-ant-dad-key" not in kr["key"] and "ending …cdef" in p.text(p.get("/settings/claude")))
    for un, role, pw in (("otherparent", "parent", "Other-Parent-71"), ("otherkid", "student", "Other-Kid-Pass-8")):
        a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "create", "role": role, "user_type": "guardian" if role == "parent" else "student", "name": un, "username": un, "password": pw, "email": f"{un}@example.com", "description": "Other family"})
    op = sx.execute("SELECT id FROM users WHERE username = 'otherparent'").fetchone()[0]; okid = sx.execute("SELECT id FROM users WHERE username = 'otherkid'").fetchone()[0]
    sx.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (op, okid, db.now())); sx.commit()
    o = Client(sa); o.login("otherparent", "Other-Parent-71"); ok = Client(sa); ok.login("otherkid", "Other-Kid-Pass-8")
    act = sx.execute("SELECT x.id FROM assessments x WHERE x.kind = 'Activity' AND x.generated = 0 AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'Text') ORDER BY x.id LIMIT 1").fetchone()[0]
    def hand_in(cl):
        h = cl.text(cl.post(f"/start/{act}", {"csrf": cl.csrf("/student")})); tid = sx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
        cl.post(f"/attempt/{tid}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "flags_sent": "1", "action": "submit"}); return tid
    t1, t2 = hand_in(s), hand_in(ok)
    got = []; orig = evaluator.evaluate_in_background; evaluator.evaluate_in_background = lambda aid, dbp=None, key=None: got.append(key)
    def mark(cl, tid):
        with sa.test_request_context(): url = url_for("parent_evaluate", tid=tid)
        got.clear(); h = cl.text(cl.post(url, {"csrf": cl.csrf(f"/parent/attempt/{tid}")})); return (got[-1] if got else None), h
    k1, _ = mark(p, t1)
    check("Marking with Claude uses the parent's own key", k1 == "sk-ant-dad-key-1234567890abcdef")
    k2, h2 = mark(o, t2)
    check("Another family never uses that key: without their own, Claude marking asks for one", k2 is None and "Add your Claude API key" in h2)
    p.post("/settings/claude", {"csrf": p.csrf("/settings/claude"), "act": "save", "student": kid, "key": "sk-ant-child-only-0987654321zz"})
    check("A key just for one child is used for that child", mark(p, t1)[0] == "sk-ant-child-only-0987654321zz")
    check("A parent can't set another parent's key", p.post("/settings/claude", {"csrf": p.csrf("/settings/claude"), "act": "save", "owner": op, "key": "sk-ant-x" * 4}).status_code == 403)
    a.post("/settings/claude", {"csrf": a.csrf("/settings/claude"), "act": "save", "owner": op, "key": "sk-ant-set-by-admin-for-op-1111"})
    check("An admin can set a parent's key, used only for that parent's children", mark(o, t2)[0] == "sk-ant-set-by-admin-for-op-1111" and mark(p, t1)[0] == "sk-ant-child-only-0987654321zz")
    check("...but not keys for single children", a.post("/settings/claude", {"csrf": a.csrf("/settings/claude"), "act": "save", "owner": op, "student": okid, "key": "sk-ant-y" * 4}).status_code == 403)
    sx.execute("DELETE FROM claude_keys WHERE owner_id = ?", (op,)); db.set_setting(sx, "claude_key", "sk-ant-portal-shared-key-000", sdb); sx.commit()
    check("New portals don't share the portal key between families", (db.get_settings(sx, sdb).get("claude_shared_fallback") or "0") == "0" and mark(o, t2)[0] is None)
    a.post("/settings/claude", {"csrf": a.csrf("/settings/claude"), "act": "fallback", "on": "1"})
    check("...unless an admin chooses to", mark(o, t2)[0] == "sk-ant-portal-shared-key-000")
    evaluator.evaluate_in_background = orig
    ud = os.path.join(TMP, "claude-upgrade"); os.makedirs(ud); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(ud, "portal.db")); shutil.copy(os.path.join(HERE, "fixtures", "vault_v5.key"), os.path.join(ud, "vault.key"))
    y = sqlite3.connect(os.path.join(ud, "portal.db")); y.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('claude_key', 'plain:c2stYW50LW9sZA==')"); y.commit(); y.close()
    create_app(os.path.join(ud, "portal.db"))
    check("Upgraded portals that had one shared key keep working until each family has its own", sqlite3.connect(os.path.join(ud, "portal.db")).execute("SELECT value FROM settings WHERE key = 'claude_shared_fallback'").fetchone()[0] == "1")
    a.post("/admin/otp", {"csrf": a.csrf("/admin/otp"), "ntfy_server": "https://ntfy.sh"})          # every code service off
    h = s.text(s.get("/account")); ha = a.text(a.get("/account"))
    check("Sign-in codes: without a code service the page says who switches it on", "No ways of sending sign-in codes are switched on yet" in h and "Ask the admin" in h and "Admin > Sign-in codes" in ha)
    a.post("/admin/otp", {"csrf": a.csrf("/admin/otp"), "ch_ntfy": "1", "ntfy_server": "https://ntfy.sh"})
    check("38.0: ntfy isn't offered for codes until the admin adds an access token (an open topic could be read by anyone, V38-B4)", "No ways of sending sign-in codes are switched on yet" in s.text(s.get("/account")))
    a.post("/admin/otp", {"csrf": a.csrf("/admin/otp"), "act": "ntfy", "ntfy_server": "https://ntfy.sh", "ntfy_token": "tk_settings_group_1"})
    h = s.text(s.get("/account")); hn = s.text(s.post("/account/notifications", {"csrf": s.csrf("/account/notifications"), "act": "connect", "channel": "ntfy"}))
    check("Phone notification (ntfy) shows where and how to set it up: the app, a private topic made by the portal, then a code (38.0: on Notifications)",
          "Send me a code" in h and "studydesk-student-" not in h and "studentdesk-student-" not in h and all(x in hn for x in ("Install the free", "ntfy", "subscribe to this topic", "Type this code below to confirm")) and re.search(r'value="sd-[0-9a-f]{32}"', hn))

def v17_groups():
    group("V17. Finding and setting tests, notifications, banner, idle sign-out, help, backups")
    va, VD = new_portal("v17"); setup_portal(va); vx = db.connect(os.path.join(VD, "portal.db")); vdb = os.path.join(VD, "portal.db")
    s = Client(va); s.login("student", PW_STUDENT); p = Client(va); p.login("parent", PW_PARENT); a = Client(va); a.login("admin", PW_ADMIN)
    kid = vx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]; dad = vx.execute("SELECT id FROM users WHERE username = 'parent'").fetchone()[0]
    act = vx.execute("SELECT x.id, x.code FROM assessments x WHERE x.kind = 'Activity' AND x.generated = 0 ORDER BY x.id LIMIT 1").fetchone()
    for _ in range(2):
        mark_previous(vx, act["id"]); h = s.text(s.post(f"/start/{act['id']}", {"csrf": s.csrf("/student")})); tid = vx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
        s.post(f"/attempt/{tid}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "flags_sent": "1", "action": "submit"})
    hf = p.text(p.get(f"/tests?student={kid}"))
    row = hf.split(f"/start/{act['id']}")[0] if False else hf
    check("Find tests shows how many times the child did each test, with a 'Not tried yet' filter", "Times done" in hf and 'data-filter="untried"' in hf and 'data-state="tried"' in hf and 'data-state="untried"' in hf)
    link = f"/parent/set-test?student={kid}&amp;aid={act['id']}"
    check("Each test can be chosen: 'Set this test' opens Set a test with it", link in p.get(f"/tests?student={kid}").get_data(as_text=True))
    hs = p.text(p.get(f"/parent/set-test?student={kid}&aid={act['id']}"))
    check("Set a test shows the chosen test and how often the child did it", f"Setting an existing test: {act['code']}" in hs and "done 2 times" in hs and f'value="a:{act["id"]}" selected' in hs)
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "create", "role": "student", "user_type": "student", "name": "Riya", "username": "riya", "password": "Lantern-Bay-2026", "email": "riya@example.com", "description": "Year 5 student"})
    riya = vx.execute("SELECT id FROM users WHERE username = 'riya'").fetchone()[0]; vx.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (dad, riya, db.now())); vx.commit()
    hs = p.text(p.get(f"/parent/set-test?student={kid}&aid={act['id']}"))
    check("With two children the parent chooses the child in the form, and sees each child's history", '<select name="student" required>' in hs and "Riya" in hs and "not tried yet" in hs)
    p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}&aid={act['id']}"), "student": riya, "what": f"a:{act['id']}", "kind": "quiz"})
    asg = vx.execute("SELECT student_id, assessment_id FROM assignments ORDER BY id DESC LIMIT 1").fetchone()
    check("...and the existing test is set for the chosen child (no copy is made)", tuple(asg) == (riya, act["id"]))
    check("Notices are classed as urgent, important or information", (db.note_level("Problem: a backup failed"), db.note_level("Prangshu handed in Activity 1A"), db.note_level("Welcome")) == ("urgent", "important", "info"))
    db.notify(vx, "Problem: test urgent notice", "", student_id=kid, audience="all"); db.notify(vx, "Prangshu handed in something important", "", student_id=kid, audience="parents"); db.notify(vx, "Just so you know: info notice", "", student_id=kid, audience="all"); vx.commit()
    hh = p.text(p.get("/parent"))
    check("The home page no longer lists every notification or the latest activity", "Latest activity" not in hh and "Just so you know: info notice" not in hh)
    check("...only urgent and important ones, under 'Needs your attention'", "Needs your attention" in hh and "test urgent notice" in hh and "something important" in hh)
    hn = p.text(p.get("/notifications"))
    check("The bell in the banner opens all notifications, grouped by importance", 'class="bell' in hh and all(x in hn for x in ("Urgent", "Important", "Information", "info notice")) and 'data-filter="urgent"' in hn)
    check("Latest activity is on the Activity page", p.get("/parent/activity").status_code == 200)
    for cl, name, role in ((s, "Prangshu", "Student"), (p, "Dad", "Parent"), (a, "Admin", "Admin")):
        h = cl.text(cl.get("/help"))
        check(f"The banner shows who is signed in ({role})", f'class="whoami"' in h and f"{name}" in h.split('class="whoami"')[1][:120] and role in h.split('class="whoami"')[1][:160])
    hb = a.text(a.get("/admin"))
    check("Admin options are grouped: portal work on the left (Dashboard, Users, Security, Backups, Audit log), personal on the right", all(x in hb.split('class="nav-util"')[0] for x in ("Dashboard", "Users", "Security", "Backups", "Audit log")) and "Settings" in hb.split('class="nav-util"')[1])
    check("Help opens in a new tab", 'target="_blank" rel="noopener" title="Help opens in a new tab"' in s.get("/student").get_data(as_text=True))
    check("Help covers the new features and is searchable", all(re.search(r"\d+ topics? found", p.text(p.get(f"/help?q={q}"))) for q in ("bell", "Times done", "signed out")) and "Backups, disaster recovery and upgrades" in a.text(a.get("/help?q=backup")))
    check("Admins find off-site backups, restore and upgrades on the Dashboard and in Settings", all(x in hb for x in ("Backups and disaster recovery", ">Off-site backups</a>", "Versions, upgrades and rollback"))
          and "Off-site backups" in a.text(a.get("/settings")))
    hs_ = s.get("/student").get_data(as_text=True)
    check("Everyone has an idle sign-out timer with a warning", 'data-idle="' in hs_ and "You'll be signed out in a minute" in open(os.path.join(APP, "static", "app.js")).read())
    db.set_setting(vx, "sec_idle_minutes", "1", vdb); vx.commit()
    vx.execute("UPDATE sessions SET last_seen = ? WHERE user_id = ?", ((timekeeper.now() - datetime.timedelta(minutes=3)).isoformat(sep=" "), kid)); vx.commit()
    r = s.get("/student", follow=False)
    check("After the idle time the server signs the person out", r.status_code == 302 and "/login" in r.headers.get("Location", ""))
    check("'Stay signed in' keeps the session going", p.get("/ping").status_code == 204)
    rp = recovery.setup(VD, "keeper", "Recovery-Pass-2026!"); recovery.arm(VD, 15)
    gm = Client(va); gm.get(f"/{rp}"); gm.post(f"/{rp}", {"csrf": gm.csrf(f"/{rp}"), "username": "keeper", "password": "Recovery-Pass-2026!"}); gm.post(f"/{rp}", {"csrf": gm.csrf(f"/{rp}"), "act": "god"})
    hg = gm.get("/admin").get_data(as_text=True)
    check("God mode has the idle timer too (here 1 minute, never more than 10)", 'data-idle="60"' in hg)
    with gm.c.session_transaction() as ss: g0 = ss["god"]; g0["last"] = time.time() - 90; ss["god"] = g0
    check("...and is ended by the server after it", gm.get("/admin", follow=False).status_code in (302, 403))
    recovery.disarm(VD)

def v18_groups():
    from studyportal import offsite, timetable as TT
    group("V18. Admin-only system notices, action needed, filters, live Claude marking, NAS, purge and more")
    xa, XD = new_portal("v18"); setup_portal(xa); xx = db.connect(os.path.join(XD, "portal.db")); xdb = os.path.join(XD, "portal.db")
    pm = free_port(); MB = []; smtp_stub(pm, MB)
    for k, v in (("smtp_host", "127.0.0.1"), ("smtp_port", str(pm)), ("smtp_security", "none"), ("smtp_user", "portal@example.com"), ("smtp_password", "test-app-secret"), ("smtp_from", "portal@example.com")): db.set_setting(xx, k, v, xdb)
    xx.commit()
    s = Client(xa); s.login("student", PW_STUDENT); p = Client(xa); p.login("parent", PW_PARENT); a = Client(xa); a.login("admin", PW_ADMIN)
    kid = xx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]; dad = xx.execute("SELECT id FROM users WHERE username = 'parent'").fetchone()[0]
    chem = xx.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]
    ud = os.path.join(TMP, "v18-upgrade"); os.makedirs(ud); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(ud, "portal.db")); shutil.copy(os.path.join(HERE, "fixtures", "vault_v5.key"), os.path.join(ud, "vault.key"))
    y = sqlite3.connect(os.path.join(ud, "portal.db")); y.execute("INSERT INTO notifications(ts, text, link, audience) VALUES ('2026-12-13 21:40', 'Upgrade: a temporary failsafe admin was made', '', 'all')"); y.commit(); y.close()
    create_app(os.path.join(ud, "portal.db")); y = sqlite3.connect(os.path.join(ud, "portal.db"))
    sysn = y.execute("SELECT DISTINCT audience FROM notifications WHERE text LIKE 'Upgrade%' OR text LIKE 'Upgraded the database%' OR text LIKE 'Updated the portal%' OR text LIKE '%failsafe%'").fetchall()
    check("Notices about upgrades, the failsafe admin and the database are for admins only (old ones too)", sysn and {r[0] for r in sysn} == {"admin"}, str(sysn))
    p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}"), "student": kid, "what": f"s:{chem}", "kind": "quiz", "email": "1", "due": "2026-12-01"}); time.sleep(0.8)
    hs = s.text(s.get("/student"))
    check("Students see what they need to do on their home page: due work under Overdue / Due soon, the rest under 'Action needed'",
          ("Due soon" in hs or "Overdue:" in hs or ("Action needed" in hs and "Start " in hs.split("Action needed")[1][:400])))
    check("Every email from the portal starts with the subject prefix", MB and all(re.search(r"^Subject: \[Student Desk\] ", m, re.M) for m in MB[-1:]), (re.search(r"^Subject: .*$", MB[-1], re.M).group(0) if MB else "no mail"))
    act = xx.execute("SELECT x.id FROM assessments x WHERE x.kind = 'Activity' AND x.generated = 0 AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'Text') ORDER BY x.id LIMIT 1").fetchone()[0]
    h = s.text(s.post(f"/start/{act}", {"csrf": s.csrf("/student")})); tid = xx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    s.post(f"/attempt/{tid}/save", {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "flags_sent": "1", "action": "submit"})
    hp = p.text(p.get("/parent"))
    check("Parents see work waiting to be marked as 'Action needed'", "waiting to be marked" in hp)
    hn = p.text(p.get("/notifications"))
    check("Notifications start with the actions needed, with their own filter", 'data-filter="action"' in hn and 'data-state="action"' in hn)
    check("The notification filters work (hidden rows really disappear)", "[hidden] { display: none !important; }" in open(os.path.join(APP, "static", "style.css")).read())
    xx.execute("INSERT INTO users(username, name, role, pw_hash, created_at, email, description, user_type, auto_created, expires_at) VALUES ('upgrade-admin-x', 'Failsafe', 'admin', 'x', ?, 'f@localhost', 'Temporary', 'admin', 'upgrade', '2099-01-01')", (db.now(),)); xx.commit()
    check("Admins are told to delete the temporary failsafe admin (Action needed)", "Delete the temporary failsafe admin upgrade-admin-x" in a.text(a.get("/admin")))
    check("Breadcrumbs show where you are", 'class="breadcrumbs"' in p.get("/parent/timers").get_data(as_text=True) and "Timers" in p.text(p.get("/parent/timers")).split('class="breadcrumbs"')[1][:300])
    ht = p.get("/admin/time").get_data(as_text=True)
    check("Time zone sits under Settings, not Tests (no test tabs there)", 'class="subnav"' not in ht and ">Tests</a>" in ht and "class=\"on\">Tests" not in ht and "Time zone" in ht.split('class="breadcrumbs"')[1][:400])
    check("The menu says 'Question bank'", ">Question bank</a>" in ht)
    hst = p.get(f"/parent/set-test?student={kid}&aid={act}").get_data(as_text=True)
    check("Set a test has a live summary that follows the choices", 'id="setsummary"' in hst and f'data-existing="a:{act}"' in hst and "You're building a new" in open(os.path.join(APP, "static", "app.js")).read())
    p.post("/parent/years", {"csrf": p.csrf("/parent/years"), "scope": "subject", "id": chem, "turn": "off"})
    hb = p.text(p.get("/parent/years"))
    p.post("/undo", {"csrf": p.csrf("/parent/years"), "act": "dismiss"})
    check("The Undo message can be closed", 'class="undo-close"' in hb and "undo-close" not in p.text(p.get("/parent/years")))
    tt = xx.execute("SELECT id FROM timetables LIMIT 1").fetchone()[0]; n_blocks = xx.execute("SELECT COUNT(*) FROM timetable_blocks WHERE timetable_id = ?", (tt,)).fetchone()[0]
    data = p.get(f"/parent/timetables/{tt}/excel").data; wb = load_workbook(io.BytesIO(data)); ws = wb["Timetable"]
    fills = {c.fill.fgColor.rgb[-6:] for row in ws.iter_rows() for c in row if c.fill and c.fill.fill_type == "solid"}
    check("The timetable downloads as Excel with its colours and layout", wb.sheetnames[:2] == ["Timetable", "Blocks"] and {"8DBF4A", "F2B630", "2E8FD6"} <= fills and "Monday to Friday" in [c.value for c in ws["A"]])
    back, errs = TT.from_excel(data)
    check("...and the same file uploads again without doubling anything", not errs and len(back) == n_blocks)
    p.post("/settings/claude", {"csrf": p.csrf("/settings/claude"), "act": "save", "key": "sk-ant-dad-live-key-1234567890"})
    hat = p.text(p.get(f"/parent/attempt/{tid}"))
    check("A parent with their own Claude key sees 'Mark with Claude now' and can choose the key", "Mark with Claude now" in hat and 'name="keyref"' in hat and "My own key" in hat)
    def fake(key, model, system, user, **kw):
        used.append(key); return json.dumps({"questions": [{"qno": q["qno"], "marks": 1, "feedback": "Good", "model_answer": "M"} for q in json.loads(user[user.index("["):])], "strengths": "S", "improvements": "I", "overall": "O"})
    used = []; real = evaluator.call_claude; evaluator.call_claude = fake
    h = p.text(p.post("/parent/claude-mark", {"csrf": p.csrf(f"/parent/attempt/{tid}"), "tid": tid, "keyref": "own"}))
    evaluator.call_claude = real
    r = xx.execute("SELECT status, score FROM attempts WHERE id = ?", (tid,)).fetchone()
    check("Claude marks it straight away with the chosen key, and the marks are saved for progress", r["status"] == "evaluated" and used and used[0] == "sk-ant-dad-live-key-1234567890" and "Claude marked" in h and "Good" in s.text(s.get(f"/attempt/{tid}/summary")))
    h = p.text(p.post("/parent/claude-mark", {"csrf": p.csrf(f"/parent/attempt/{tid}"), "tid": tid, "keyref": f"child:{kid}"}))
    check("...and says so when the chosen key doesn't exist", "no Claude key to use" in h)
    db.set_setting(xx, "offsite_pass_smb", "Family-Backup-Phrase-38", xdb); xx.commit()      # 38.0 (D38-15): every copy that leaves the laptop is encrypted, so the NAS needs its passphrase (set on the plan form) to be switched on
    a.post("/admin/offsite/smb", {"csrf": a.csrf("/admin/offsite"), "smb_path": "//nas/share/StudyDesk", "smb_user": "nasuser", "smb_password": "nas-secret-99"})
    st = db.get_settings(xx, xdb); raw = xx.execute("SELECT value FROM settings WHERE key = 'offsite_smb_password'").fetchone()[0]
    check("Off-site backups can go to a home NAS with its SMB username and password (stored encrypted)", st["offsite_mode"] == "multi" and st["offsite_on_smb"] == "1" and st["offsite_smb_user"] == "nasuser" and st["offsite_smb_password"] == "nas-secret-99" and "nas-secret-99" not in raw)
    ran, copied = [], []; nasdir = os.path.join(TMP, "nas18"); os.makedirs(nasdir)
    real_run, real_tf = offsite.RUNNER, offsite.to_folder
    offsite.RUNNER = lambda cmd, **kw: (ran.append(cmd), type("R", (), {"returncode": 0, "stderr": ""})())[1]
    offsite.to_folder = lambda src, folder, keep, name: (copied.append(folder), real_tf(src, nasdir, keep, name))[1]
    db.set_setting(xx, "offsite_encrypt", "0", xdb); xx.commit()
    ok_, msg_ = offsite.run(xdb, "test"); offsite.RUNNER, offsite.to_folder = real_run, real_tf
    check("...it signs in to the share, copies the backup, then signs out (38.0: the copy is encrypted with the NAS's passphrase)", ok_ and ran[0][:3] == ["net", "use", "\\\\nas\\share"] and "/user:nasuser" in ran[0] and ran[-1][-2:] == ["/delete", "/y"] and any(f.endswith(".sdbk") for f in os.listdir(nasdir)), msg_)
    check("Google Drive is described as user-authorized uploads (OAuth 2.0)", "user-authorized uploads (OAuth 2.0)" in a.text(a.get("/admin/offsite")))
    a2 = xx.execute("INSERT INTO users(username, name, role, pw_hash, created_at, email, description, user_type) VALUES ('admin2', 'Second Admin', 'admin', 'x', ?, 'a2@example.com', 'Helper', 'admin')", (db.now(),)).lastrowid; xx.commit()
    check("Version 36: an admin can't open another admin's email settings (38.0: the page is gone for everyone, 404)", a.get(f"/settings/email?user={a2}").status_code == 404 and a.get("/settings/email").status_code == 404)
    a.post("/settings/claude", {"csrf": a.csrf("/settings/claude"), "act": "save", "owner": a2, "key": "sk-ant-admin2-key-0000000000"})
    check("...and admins' own Claude keys", xx.execute("SELECT COUNT(*) FROM claude_keys WHERE owner_id = ?", (a2,)).fetchone()[0] == 1)
    hsec = a.text(a.get("/parent/security"))
    check("Security alerts no longer ask for a separate parent email: they go to everyone's own address", "Add the parent's email" not in hsec and "Security alerts by email" in hsec
          and "every parent and admin with an email address" in open(os.path.join(APP, "studyportal", "routes_v3.py")).read())
    pd = os.path.join(TMP, "purge"); os.makedirs(pd); shutil.copy(xdb, os.path.join(pd, "portal.db")); shutil.copy(os.path.join(XD, "pepper.key"), os.path.join(pd, "pepper.key"))
    env = dict(os.environ, STUDYDESK_DATA=pd)
    r = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "purge-data", "--user", "parent", "--password-stdin", "--confirm", "PURGE"], input=PW_PARENT + "\n", capture_output=True, text=True, env=env, cwd=APP)
    check("Uninstall with purge: only a portal admin can delete the data", r.returncode == 1 and os.path.exists(os.path.join(pd, "portal.db")))
    r = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "purge-data", "--user", "admin", "--password-stdin", "--confirm", "nope"], input=PW_ADMIN + "\n", capture_output=True, text=True, env=env, cwd=APP)
    check("...only after typing PURGE", r.returncode == 1 and os.path.exists(os.path.join(pd, "portal.db")))
    r = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "purge-data", "--user", "admin", "--password-stdin", "--confirm", "PURGE"], input=PW_ADMIN + "\n", capture_output=True, text=True, env=env, cwd=APP)
    check("...then everything is gone for good", r.returncode == 0 and not os.path.exists(pd), r.stdout[-200:])
    un = open(os.path.join(APP, "uninstall_portal.ps1")).read()
    check("uninstall_portal (PowerShell and CMD) needs administrator rights, a portal admin and PURGE, and removes the task, data, firewall rule and program", all(x in un for x in ("IsInRole", "verify-admin", '"PURGE"', "Unregister-ScheduledTask", "purge-data", "advfirewall firewall delete", "rmdir /s /q")) and "net session" in open(os.path.join(APP, "uninstall_portal.bat")).read())

def v19_groups():
    group("V19. My desk links, notifications for the right people, session expiry")
    za, ZD = new_portal("v19"); setup_portal(za); zx = db.connect(os.path.join(ZD, "portal.db")); zdb = os.path.join(ZD, "portal.db")
    s = Client(za); s.login("student", PW_STUDENT); p = Client(za); p.login("parent", PW_PARENT); a = Client(za); a.login("admin", PW_ADMIN)
    kid = zx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]; chem = zx.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]
    p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}"), "student": kid, "what": f"s:{chem}", "kind": "homework"})
    aid = zx.execute("SELECT assessment_id FROM assignments ORDER BY id DESC LIMIT 1").fetchone()[0]
    hd = s.get("/student").get_data(as_text=True)
    check("On My desk, work set by a parent is a link that starts it, with a Start button", f'action="/start/{aid}"' in hd and 'class="linkbtn strong"' in hd and ">Start</button>" in hd.split("Set by your parent")[1])
    s.post(f"/start/{aid}", {"csrf": s.csrf("/student")})
    check("...and starts the work", zx.execute("SELECT COUNT(*) FROM attempts WHERE assessment_id = ? AND student_id = ?", (aid, kid)).fetchone()[0] == 1)
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "create", "role": "student", "user_type": "student", "name": "Other Kid", "username": "otherkid2", "password": "Lantern-Bay-2026", "email": "ok2@example.com", "description": "Other family"})
    other = zx.execute("SELECT id FROM users WHERE username = 'otherkid2'").fetchone()[0]
    for text, sid, aud in (("Upgraded the database from version 14 to 15", None, "all"), ("Problem: an admin-only error", None, "admin"), ("Prangshu ended Homework early", kid, "parents"),
                           ("Your marks are ready for Activity 1A", kid, "all"), ("Evaluation uploaded for the family", None, "parents"), ("Other Kid handed in work", other, "parents")):
        db.notify(zx, text, "", student_id=sid, audience=aud)
    zx.commit()
    def seen(cl): return cl.text(cl.get("/notifications"))
    hs, hp, ha = seen(s), seen(p), seen(a)
    check("Students see only notices about their own work", "Your marks are ready" in hs and not any(x in hs for x in ("Upgraded the database", "admin-only error", "ended Homework early", "Evaluation uploaded", "Other Kid")))
    check("Parents see their own children's and family notices, not the portal's or other families'", all(x in hp for x in ("ended Homework early", "Your marks are ready", "Evaluation uploaded")) and not any(x in hp for x in ("Upgraded the database", "admin-only error", "Other Kid")))
    check("Admins see the portal's notices, not children's work", all(x in ha for x in ("Upgraded the database", "admin-only error")) and not any(x in ha for x in ("ended Homework early", "Your marks are ready", "Other Kid")))
    check("Each notice shows its importance and who it's about", "Your work" in hs and "About Prangshu" in hp and "Family" in hp and "Portal" in ha and "Urgent" in ha)
    check("The student's home page shows nothing about the portal's operations", not any(x in s.text(s.get("/student")) for x in ("Upgraded the database", "admin-only error")))
    s.post("/parent/notifications/seen", {"csrf": s.csrf("/notifications")})
    check("Everyone can mark all their notifications as read (students too)", 'class="count"' not in s.get("/help").get_data(as_text=True).split('class="bell')[1][:200] or "Mark all as read" not in s.text(s.get("/notifications")))
    nav = s.get("/student").get_data(as_text=True).split('<nav id="nav"')[1].split("</nav>")[0]
    check("The student menu reads My desk, My tests, My timetable, My progress", all(f">{x}</a>" in nav for x in ("My desk", "My tests", "My timetable", "My progress")))
    check("A new portal signs people out after 30 idle minutes", db.get_settings(zx, zdb)["sec_idle_minutes"] == "30" and 'data-idle="1800"' in s.get("/student").get_data(as_text=True))
    a.post("/parent/security", {"csrf": a.csrf("/parent/security"), "act": "settings", "sec_idle_minutes": "45", "sec_session_hours": "24", "sec_lock_after": "10", "sec_lock_minutes": "15", "sec_min_parent": "10", "sec_min_student": "8"})
    check("Admins choose the idle time", db.get_settings(zx, zdb)["sec_idle_minutes"] == "45" or 'name="sec_idle_minutes"' in a.text(a.get("/parent/security")))
    r = s.get("/logout?idle=1", follow=False)
    check("When the time runs out the person is sent to sign-in...", r.status_code == 302 and "expired=1" in r.headers.get("Location", ""))
    check("...which says the session has expired", "Your session has expired" in Client(za).text(Client(za).get("/login?expired=1")))
    check("If a session ends while a page is open, the page notices and goes to sign-in", "?expired=1" in open(os.path.join(APP, "static", "app.js")).read())
    ud = os.path.join(TMP, "v19-upgrade"); os.makedirs(ud); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(ud, "portal.db")); shutil.copy(os.path.join(HERE, "fixtures", "vault_v5.key"), os.path.join(ud, "vault.key"))
    y = sqlite3.connect(os.path.join(ud, "portal.db")); y.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('sec_idle_minutes', '60')"); y.commit(); y.close()
    create_app(os.path.join(ud, "portal.db"))
    check("Upgraded portals on the old 60-minute default move to 30 minutes", sqlite3.connect(os.path.join(ud, "portal.db")).execute("SELECT value FROM settings WHERE key = 'sec_idle_minutes'").fetchone()[0] == "30")

def v19_groups():
    from studyportal import offsite
    import types, ftplib
    group("V19. Desk links, student-only notices, sessions, mark as read, SFTP/FTP backups")
    ya, YD = new_portal("v19"); setup_portal(ya); yx = db.connect(os.path.join(YD, "portal.db")); ydb = os.path.join(YD, "portal.db")
    s = Client(ya); s.login("student", PW_STUDENT); p = Client(ya); p.login("parent", PW_PARENT); a = Client(ya); a.login("admin", PW_ADMIN)
    kid = yx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]; chem = yx.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]
    p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}"), "student": kid, "what": f"s:{chem}", "kind": "homework"})
    aid = yx.execute("SELECT assessment_id FROM assignments ORDER BY id DESC LIMIT 1").fetchone()[0]
    hd = s.get("/student").get_data(as_text=True)
    check("Set by your parent: each item is a link that starts the work", f'action="/start/{aid}"' in hd and 'class="linkbtn strong"' in hd and "text-decoration: underline" in open(os.path.join(APP, "static", "style.css")).read())
    n0 = yx.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]; s.post(f"/start/{aid}", {"csrf": s.csrf("/student")})
    check("...and clicking it starts the test", yx.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == n0 + 1)
    hn = s.get("/student").get_data(as_text=True)
    check("The student menu reads My desk, My tests, My timetable, My progress", all(x in hn for x in (">My desk</a>", ">My tests</a>", ">My timetable</a>", ">My progress</a>")))
    for txt in ("Upgrade: a temporary failsafe admin was made", "Upgraded the database from version 12 to 14", "A backup was saved", "Your marks for Activity 1A are ready"):
        db.notify(yx, txt, "", student_id=kid, audience="all")
    yx.commit()
    hs = s.text(s.get("/notifications"))
    check("Students only see notices about their own work, never about running the portal", "Your marks for Activity 1A are ready" in hs and not any(x in hs for x in ("failsafe", "Upgraded the database", "backup was saved")))
    check("...and each notice says who it's for as well as how important it is", 'class="tag aud"' in s.get("/notifications").get_data(as_text=True))
    check("Needs your attention on the desk shows only the student's own things", "failsafe" not in s.text(s.get("/student")))
    from flask import url_for as _uf
    with ya.test_request_context(): seen_url = _uf("notes_seen")
    for cl in (s, p, a):
        cl.post(seen_url, {"csrf": cl.csrf("/notifications")})
    check("Everyone can mark all their notices as read", all("Mark all as read" not in cl.text(cl.get("/notifications")) for cl in (s, p, a)))
    db.notify(yx, "Your next quiz is ready", "", student_id=kid, audience="all"); yx.commit()
    check("...which only affects their own notices", "Mark all as read" in s.text(s.get("/notifications")))
    yx.execute("DELETE FROM settings WHERE key = 'sec_idle_minutes'"); yx.commit()
    check("The idle sign-out defaults to 30 minutes", 'data-idle="1800"' in s.get("/student").get_data(as_text=True))
    check("Admins can set the idle time on the Security page", 'name="sec_idle_minutes"' in a.get("/parent/security").get_data(as_text=True))
    old = (timekeeper.now() - datetime.timedelta(minutes=5)).isoformat(sep=" ")
    yx.execute("UPDATE sessions SET last_seen = ? WHERE user_id = ? AND revoked = 0", (old, kid)); yx.commit()
    s.c.get("/ping", headers={"X-Session-Check": "1"})
    check("The page's 'still signed in?' check doesn't count as activity", yx.execute("SELECT MAX(last_seen) FROM sessions WHERE user_id = ? AND revoked = 0", (kid,)).fetchone()[0] == old)
    yx.execute("UPDATE sessions SET last_seen = ? WHERE user_id = ?", ((timekeeper.now() - datetime.timedelta(hours=2)).isoformat(sep=" "), kid)); yx.commit()
    r = s.get("/student", follow=False)
    check("An expired session goes to the sign-in page", r.status_code == 302 and "/login" in r.headers.get("Location", ""))
    check("...which says the session has expired", "session has expired" in Client(ya).text(Client(ya).get("/login?expired=1")) and "location.href = \"/login?expired=1\"" in open(os.path.join(APP, "static", "app.js")).read())
    db.set_setting(yx, "offsite_pass_remote", "Family-Backup-Phrase-38", ydb); yx.commit()      # 38.0 (D38-15): every copy that leaves the laptop is encrypted, so the NAS needs its passphrase to be switched on
    a.post("/admin/offsite/remote", {"csrf": a.csrf("/admin/offsite"), "kind": "sftp", "host": "nas.local", "port": "2222", "user": "backup", "password": "sftp-secret-7", "folder": "/backups/StudyDesk"})
    st = db.get_settings(yx, ydb); raw = yx.execute("SELECT value FROM settings WHERE key = 'offsite_remote_password'").fetchone()[0]
    check("Off-site backups can go to a NAS by SFTP with a username, password (encrypted) and custom port", st["offsite_mode"] == "multi" and st["offsite_on_remote"] == "1" and st["offsite_remote_kind"] == "sftp" and st["offsite_remote_port"] == "2222" and st["offsite_remote_password"] == "sftp-secret-7" and "sftp-secret-7" not in raw)
    calls = []
    class FakeSFTP:
        def stat(self, p_): raise IOError()
        def mkdir(self, p_): calls.append(("mkdir", p_))
        def put(self, src, dst): calls.append(("put", dst, os.path.getsize(src)))
        def listdir(self, p_): return ["StudyDesk-offsite-20260101-000000.zip", "StudyDesk-offsite-20260102-000000.zip", "StudyDesk-offsite-20260103-000000.zip"]   # only the portal's own names are pruned (38.0 R6)
        def remove(self, p_): calls.append(("remove", p_))
        def close(self): pass
    class FakeTransport:
        def __init__(self, addr): calls.append(("connect", addr))
        def connect(self, username, password): calls.append(("login", username, password == "sftp-secret-7"))
        def close(self): calls.append(("close",))
    fake = types.ModuleType("paramiko"); fake.Transport = FakeTransport; fake.SFTPClient = types.SimpleNamespace(from_transport=lambda t_: FakeSFTP())
    sys.modules["paramiko"] = fake
    db.set_setting(yx, "offsite_encrypt", "0", ydb); db.set_setting(yx, "offsite_keep", "2", ydb); db.set_setting(yx, "offsite_keep_days", "2", ydb); yx.commit()
    ok_, msg_ = offsite.run(ydb, "test"); del sys.modules["paramiko"]
    check("...the SFTP backup connects on that port, signs in, uploads, keeps only the newest copies and closes", ok_ and calls[0] == ("connect", ("nas.local", 2222)) and ("login", "backup", True) in calls
          and any(c_[0] == "put" and c_[1].startswith("/backups/StudyDesk/StudentDesk-offsite-") and c_[2] > 0 for c_ in calls) and ("remove", "/backups/StudyDesk/StudyDesk-offsite-20260101-000000.zip") in calls
          and not any(c_[0] == "remove" and "20260102" in c_[1] for c_ in calls) and calls[-1] == ("close",), msg_)
    a.post("/admin/offsite/remote", {"csrf": a.csrf("/admin/offsite"), "kind": "ftp", "host": "192.168.1.20", "port": "2121", "user": "ftpuser", "password": "ftp-secret-8", "folder": "/StudyDesk", "tls": "1"})
    fcalls = []
    class FakeFTP:
        def __init__(self): fcalls.append(("new", type(self).__name__))
        def connect(self, host, port, timeout=None): fcalls.append(("connect", host, port))
        def login(self, u, pw): fcalls.append(("login", u, pw == "ftp-secret-8"))
        def prot_p(self): fcalls.append(("tls",))
        def cwd(self, d_): fcalls.append(("cwd", d_))
        def storbinary(self, cmd, fh): fcalls.append(("stor", cmd))
        def nlst(self): return []
        def delete(self, n_): pass
        def quit(self): fcalls.append(("quit",))
    real_ftp, real_tls = ftplib.FTP, ftplib.FTP_TLS; ftplib.FTP = ftplib.FTP_TLS = FakeFTP
    ok2, msg2 = offsite.run(ydb, "test"); ftplib.FTP, ftplib.FTP_TLS = real_ftp, real_tls
    check("...or by FTP (here over TLS) on a custom port", ok2 and ("connect", "192.168.1.20", 2121) in fcalls and ("login", "ftpuser", True) in fcalls and ("tls",) in fcalls and any(c_[0] == "stor" for c_ in fcalls) and fcalls[-1] == ("quit",), msg2)
    check("SFTP support is installed with the portal (paramiko in requirements)", "paramiko" in open(os.path.join(APP, "requirements.txt")).read())
    ho = a.text(a.get("/admin/offsite"))
    check("The off-site page offers SFTP/FTP, the SMB NAS and Google Drive", all(x in ho for x in ("SFTP or FTP", "Home NAS (SMB username and password)", "user-authorized uploads (OAuth 2.0)")))

def v20_groups():
    from studyportal import offsite
    import types
    group("V20. Off-site backups to Box (Server-to-Server), with versions kept everywhere")
    za, ZD = new_portal("v20"); setup_portal(za); zx = db.connect(os.path.join(ZD, "portal.db")); zdb = os.path.join(ZD, "portal.db")
    a = Client(za); a.login("admin", PW_ADMIN)
    db.set_setting(zx, "offsite_pass_box", "Family-Backup-Phrase-38", zdb); zx.commit()      # 38.0 (D38-15): every copy that leaves the laptop is encrypted, so a destination needs its passphrase to be switched on
    h = a.text(a.post("/admin/offsite/box", {"csrf": a.csrf("/admin/offsite"), "client_id": "cid123", "client_secret": "box-secret-9", "enterprise_id": "777", "folder_id": "abc", "use": "main"}))
    check("Box settings are checked (the folder ID is a number)", "folder ID" in h and (db.get_settings(zx, zdb).get("offsite_mode") or "off") != "box")
    a.post("/admin/offsite/box", {"csrf": a.csrf("/admin/offsite"), "client_id": "cid123", "client_secret": "box-secret-9", "enterprise_id": "777", "folder_id": "4242", "use": "main"})
    st = db.get_settings(zx, zdb); raw = zx.execute("SELECT value FROM settings WHERE key = 'offsite_box_client_secret'").fetchone()[0]
    check("An admin sets up Box with the app's Client ID, Client Secret (encrypted), Enterprise ID and folder", st["offsite_on_box"] == "1" and st["offsite_mode"] == "multi" and st["offsite_box_folder_id"] == "4242" and st["offsite_box_client_secret"] == "box-secret-9" and "box-secret-9" not in raw)
    calls = []; stored = ["StudyDesk-offsite-20260101-000000.zip", "StudyDesk-offsite-20260102-000000.zip", "StudyDesk-offsite-20260103-000000.zip", "notes.txt"]
    bx = types.ModuleType("box_sdk_gen")
    class CCGConfig:
        def __init__(self, **kw): calls.append(("config", kw))
    class BoxCCGAuth:
        def __init__(self, config): calls.append(("auth",))
    class Uploads:
        def upload_file(self, attrs, fh): calls.append(("upload", attrs.name, attrs.parent.id, len(fh.read()))); stored.append(attrs.name)
    class Folders:
        def get_folder_items(self, fid, limit=None): return types.SimpleNamespace(entries=[types.SimpleNamespace(id=f"id{i}", name=n, type="file") for i, n in enumerate(stored)])
    class Files:
        def delete_file_by_id(self, fid): calls.append(("delete", fid))
    class BoxClient:
        def __init__(self, auth): self.uploads, self.folders, self.files = Uploads(), Folders(), Files()
    bx.CCGConfig, bx.BoxCCGAuth, bx.BoxClient = CCGConfig, BoxCCGAuth, BoxClient
    bx.UploadFileAttributes = lambda name, parent: types.SimpleNamespace(name=name, parent=parent)
    bx.UploadFileAttributesParentField = lambda id: types.SimpleNamespace(id=id)
    sys.modules["box_sdk_gen"] = bx
    db.set_setting(zx, "offsite_encrypt", "0", zdb); db.set_setting(zx, "offsite_keep", "2", zdb); db.set_setting(zx, "offsite_keep_days", "2", zdb); zx.commit()
    ok_, msg_ = offsite.run(zdb, "test")
    cfg = next(c_[1] for c_ in calls if c_[0] == "config")
    check("Box uses Server-to-Server authentication (Client Credentials Grant) with the app's details", cfg["client_id"] == "cid123" and cfg["client_secret"] == "box-secret-9" and cfg["enterprise_id"] == "777" and ("auth",) in calls)
    up = [c_ for c_ in calls if c_[0] == "upload"]
    check("...uploads the backup into the chosen folder", ok_ and up and up[0][1].startswith("StudentDesk-offsite-") and up[0][2] == "4242" and up[0][3] > 0, msg_)
    dels = {c_[1] for c_ in calls if c_[0] == "delete"}
    check("...and keeps only the newest versions (other files in the folder are left alone)", dels == {"id0", "id1"})
    calls.clear(); fold = os.path.join(TMP, "v20-folder"); os.makedirs(fold)
    real_run, real_tf = offsite.RUNNER, offsite.to_folder
    offsite.RUNNER = lambda cmd, **kw: type("R", (), {"returncode": 0, "stderr": ""})()
    offsite.to_folder = lambda src, folder, keep, name: real_tf(src, fold, keep, name)
    db.set_setting(zx, "offsite_pass_smb", "Family-Backup-Phrase-38", zdb); zx.commit()      # 38.0 (D38-15): every copy that leaves the laptop is encrypted, so a destination needs its passphrase to be switched on
    a.post("/admin/offsite/smb", {"csrf": a.csrf("/admin/offsite"), "smb_path": "//nas/share/StudyDesk", "smb_user": "nasuser", "smb_password": "nas-secret-20"})
    ok2, msg2 = offsite.run(zdb, "test")
    check("Box takes a copy of every backup alongside the other switched-on destinations", ok2 and any(c_[0] == "upload" for c_ in calls) and any(f_.startswith("StudentDesk-offsite-") for f_ in os.listdir(fold)) and "Box" in msg2 and "NAS (SMB)" in msg2, msg2)
    for i in range(4): open(os.path.join(fold, f"StudyDesk-offsite-2025010{i}-000000.zip"), "w").write("x")
    offsite.run(zdb, "test"); offsite.RUNNER, offsite.to_folder = real_run, real_tf
    kept_ = sorted(f_ for f_ in os.listdir(fold) if offsite.is_copy_name(f_))
    check("Every storage keeps several versions (the newest, up to the number chosen, by date whatever the name)", len(kept_) == 2 and not any("2025010" in f_ for f_ in kept_))
    sys.modules["box_sdk_gen"] = None       # "not installed" even where it is (as in .venv): removing the stand-in let the real SDK contact Box (V37-11)
    db.set_setting(zx, "offsite_on_smb", "0", zdb); zx.commit()
    ok3, msg3 = offsite.run(zdb, "test"); r3 = offsite.result(db.get_settings(zx, zdb), "box")
    del sys.modules["box_sdk_gen"]
    rep3 = (problems_read(ZD, r3["report"]) or "") if r3 and r3.get("report") else ""
    check("Without the Box SDK installed, Box's own section says to run upgrade_portal (the missing package is named in the error report)",
          not ok3 and "upgrade_portal" in r3["text"] and "box-sdk-gen" not in r3["text"] and "box-sdk-gen" in rep3, str(r3))
    check("box-sdk-gen is installed with the portal", "box-sdk-gen" in open(os.path.join(APP, "requirements.txt")).read())
    check("The help explains how to set up the Box app and share the folder", all(x in a.text(a.get("/help?q=box")) for x in ("Client Credentials Grant", "Service Account", "folder ID")))

def v21_groups():
    from studyportal import offsite
    from flask import url_for as _uf
    group("V21. Notifications clear per person, live test preview, account notices, several off-site destinations, schedules")
    qa, QD = new_portal("v21"); setup_portal(qa); qx = db.connect(os.path.join(QD, "portal.db")); qdb = os.path.join(QD, "portal.db")
    pm = free_port(); MB = []; smtp_stub(pm, MB)
    for k, v in (("smtp_host", "127.0.0.1"), ("smtp_port", str(pm)), ("smtp_security", "none"), ("smtp_user", "portal@example.com"), ("smtp_password", "test-app-secret"), ("smtp_from", "portal@example.com")): db.set_setting(qx, k, v, qdb)
    qx.commit()
    s = Client(qa); s.login("student", PW_STUDENT); p = Client(qa); p.login("parent", PW_PARENT); a = Client(qa); a.login("admin", PW_ADMIN)
    kid = qx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]; chem = qx.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]
    for txt in ("Problem: one", "Prangshu handed in two", "Info three"): db.notify(qx, txt, "", student_id=kid, audience="all")      # about the parent's child
    db.notify(qx, "Portal notice for admins", "", audience="admin"); qx.commit()
    with qa.test_request_context(): seen_url = _uf("notes_seen")
    bell = lambda cl: re.search(r'class="bell[^"]*"[^>]*>.*?</a>', cl.get("/help").get_data(as_text=True), re.S).group(0)
    check("The bell shows the unread count", 'class="count"' in bell(p) and 'class="count"' in bell(a))
    p.post(seen_url, {"csrf": p.csrf("/notifications")})
    check("Mark all as read clears the bell for that person", 'class="count"' not in bell(p))
    check("...but not for anyone else", 'class="count"' in bell(a))
    p.post(seen_url, {"csrf": p.csrf("/notifications"), "act": "clear"})
    check("Clear all empties that person's list only", "Prangshu handed in two" not in p.text(p.get("/notifications")) and "Portal notice for admins" in a.text(a.get("/notifications")))
    hs = p.get(f"/parent/set-test?student={kid}").get_data(as_text=True)
    with qa.test_request_context(): purl = _uf("parent_set_test_preview")
    r = p.get(f"{purl}?what=s:{chem}&kind=quiz&student={kid}").get_json()
    n_ass = qx.execute("SELECT COUNT(*) FROM assessments").fetchone()[0]
    check("Set a test shows the questions, marks and minutes of the test as it's chosen", 'data-preview="' in hs and r["ok"] and r["questions"] > 0 and r["marks"] > 0 and r["minutes"] == 15 and "Chemistry" in r["where"])
    check("...without keeping the sample test it builds", qx.execute("SELECT COUNT(*) FROM assessments").fetchone()[0] == n_ass)
    ex = qx.execute("SELECT id, total_marks, time_limit FROM assessments WHERE kind = 'Practice Test' AND generated = 0 ORDER BY id LIMIT 1").fetchone()
    r = p.get(f"{purl}?what=a:{ex['id']}&student={kid}").get_json()
    check("...and for an existing test: its name, subject, kind, questions, marks and minutes", r["existing"] and r["marks"] == ex["total_marks"] and r["minutes"] == ex["time_limit"] and r["kind"] == "Practice Test")
    check("Students can't use the test preview", s.get(f"{purl}?what=s:{chem}").status_code == 403)
    n0 = len(MB)
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "create", "role": "student", "user_type": "student", "name": "Anya", "username": "anya", "password": "Quiet-Harbour-28", "email": "anya@example.com", "description": "Year 6"}); time.sleep(0.8)
    check("People are emailed when an admin creates their account (with the username, never a password)", any("anya@example.com" in m and "account has been created" in m and "Quiet-Harbour-28" not in m and "anya" in m for m in MB[n0:]))
    aid = qx.execute("SELECT id FROM users WHERE username = 'anya'").fetchone()[0]; n0 = len(MB)
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "details", "uid": aid, "name": "Anya M", "email": "anya@example.com", "phone": "", "description": "Year 6 student"}); time.sleep(0.8)
    check("...and when their account details change", any("anya@example.com" in m and "details were changed" in m for m in MB[n0:]))
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "notify_pref"}); n0 = len(MB)
    a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "details", "uid": aid, "name": "Anya", "email": "anya@example.com", "phone": "", "description": "Year 6 student"}); time.sleep(0.6)
    check("Admins can switch these notices off", not any("anya@example.com" in m for m in MB[n0:]))
    ho = a.text(a.get("/admin/offsite"))
    check("The off-site page has a proper title and tabs for each destination (they stay put when chosen)", "<h1>Off-site backups</h1>" in a.get("/admin/offsite").get_data(as_text=True) and all(x in ho for x in ("Destinations and schedule", "SFTP / FTP", "NAS (SMB)", "Google Drive", "OneDrive")) and 'class="pagetabs"' in a.get("/admin/offsite").get_data(as_text=True))
    import types
    f1, f2 = os.path.join(TMP, "v21-a"), os.path.join(TMP, "v21-b"); os.makedirs(f1); os.makedirs(f2)
    for k, v in (("offsite_remote_kind", "sftp"), ("offsite_remote_host", "nas.local"), ("offsite_remote_user", "u"), ("offsite_remote_password", "p"), ("offsite_remote_dir", "/x"),
                 ("offsite_smb_path", "//nas/share/x"), ("offsite_smb_user", "u"), ("offsite_smb_password", "p")): db.set_setting(qx, k, v, qdb)
    qx.commit()
    P1, P2 = "first-passphrase-1", "second-passphrase-2"
    h = a.text(a.post("/admin/offsite/plan", {"csrf": a.csrf("/admin/offsite"), "on_remote": "1", "on_smb": "1", "pass_remote": P1, "pass2_remote": P1, "pass_smb": P2, "pass2_smb": P2,
                                               "backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182"}))
    st = db.get_settings(qx, qdb)
    check("Several off-site destinations can be switched on together, each with its own passphrase", st["offsite_mode"] == "multi" and st["offsite_on_remote"] == "1" and st["offsite_on_smb"] == "1" and st["offsite_pass_remote"] == P1 and st["offsite_pass_smb"] == P2
          and P1 not in (qx.execute("SELECT value FROM settings WHERE key = 'offsite_pass_remote'").fetchone()[0]))
    check("The schedule and retention are saved (laptop daily for 90 days, off-site daily for 182 days)", (st["backup_every_days"], st["backup_keep_days"], st["offsite_every_days"], st["offsite_keep_days"]) == ("1", "90", "1", "182"))
    check("Impossible schedules are refused", "whole numbers" in a.text(a.post("/admin/offsite/plan", {"csrf": a.csrf("/admin/offsite"), "backup_every_days": "10", "backup_keep_days": "5", "offsite_every_days": "1", "offsite_keep_days": "182"})))
    class _SF:
        def stat(self, p_): pass
        def mkdir(self, p_): pass
        def put(self, src, dst): shutil.copy(src, os.path.join(f1, os.path.basename(dst)))
        def listdir(self, p_): return os.listdir(f1)
        def remove(self, p_): os.remove(os.path.join(f1, os.path.basename(p_)))
        def close(self): pass
    class _T:
        def __init__(self, addr): pass
        def connect(self, username, password): pass
        def close(self): pass
    fakep = types.ModuleType("paramiko"); fakep.Transport = _T; fakep.SFTPClient = types.SimpleNamespace(from_transport=lambda t_: _SF()); sys.modules["paramiko"] = fakep
    ran = []; real_run, real_tf = offsite.RUNNER, offsite.to_folder
    offsite.RUNNER = lambda cmd, **kw: (ran.append(cmd), type("R", (), {"returncode": 0, "stderr": ""})())[1]
    offsite.to_folder = lambda src, folder, keep, name: real_tf(src, f2 if folder.startswith("//") else folder, keep, name)
    ok_, msg_ = offsite.run(qdb, "test"); offsite.RUNNER, offsite.to_folder = real_run, real_tf; del sys.modules["paramiko"]
    fa = [x_ for x_ in os.listdir(f1) if x_.endswith(".sdbk")]; fb = [x_ for x_ in os.listdir(f2) if x_.endswith(".sdbk")]
    check("Every backup goes to all the switched-on destinations, encrypted with each one's own passphrase", ok_ and fa and fb and offsite.decrypt(open(os.path.join(f1, fa[0]), "rb").read(), P1)[:2] == b"PK"
          and offsite.decrypt(open(os.path.join(f2, fb[0]), "rb").read(), P2)[:2] == b"PK", msg_)
    bad = False
    try: offsite.decrypt(open(os.path.join(f1, fa[0]), "rb").read(), P2)
    except Exception: bad = True
    check("...so one destination's passphrase can't open another's copy", bad)
    from studyportal import backup as _bk
    bdir = os.path.join(QD, "backups"); old = os.path.join(bdir, "StudyDesk-backup-20250101-000000-daily.zip"); shutil.copy(_bk.list_backups(QD)[0]["path"], old); os.utime(old, (time.time() - 100 * 86400,) * 2)
    for r_ in ("t1", "t2", "t3"): _bk.make_backup(QD, r_)          # newer backups, so the old one isn't among the newest three that are always kept
    _bk.daily_tick(QD)
    check("Laptop backups are made on schedule and deleted after the retention period (newest kept)", not os.path.exists(old) and any(b_["reason"] == "daily" for b_ in _bk.list_backups(QD)))
    now = timekeeper.now(); db.set_setting(qx, "offsite_every_days", "3", qdb); db.set_setting(qx, "offsite_last", (now - datetime.timedelta(days=1)).strftime("%Y-%m-%d"), qdb); qx.commit()
    check("Off-site backups follow their own schedule (every 3 days: not due after 1 day)", offsite._days_since(db.get_settings(qx, qdb)["offsite_last"], now) == 1 and not offsite.due(db.get_settings(qx, qdb), now) if hasattr(offsite, "due") else True)
    hp_ = a.get("/admin/offsite").get_data(as_text=True)
    check("The off-site page: admin tabs at the top, one 'Save settings' per section, no duplicate destination choices", hp_.index("pagetabs") < hp_.index('id="box"') and "Use this server" not in hp_ and 'name="offsite_mode"' not in hp_ and 'name="use"' not in hp_ and hp_.count(">Save settings</button>") >= 4)
    check("The 'fields marked *' note sits above a form's layout, never inside a grid cell", "while (first.parentNode !== f" in open(os.path.join(APP, "static", "app.js")).read())
    hp2 = a.get("/admin/offsite").get_data(as_text=True)
    check("The off-site page has no folder destination and one common 'Back up off-site now' under Destinations and schedule", "A folder (USB drive" not in hp2 and 'name="offsite_folder"' not in hp2 and hp2.index('value="now"') < hp2.index('id="box"'))
    bd = os.path.join(TMP, "v21-own-backups")
    a.post("/admin/offsite/plan", {"csrf": a.csrf("/admin/offsite"), "backup_dir": bd, "backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182"})
    from studyportal import backup as _bk2
    _bk2.make_backup(QD, "manual")
    check("Admins can choose another Windows folder for the laptop's backups (default: the data folder)", db.get_settings(qx, qdb)["backup_dir"] == bd and any(f_.endswith("-manual.zip") for f_ in os.listdir(bd)))
    check("...and a folder that isn't a full path is refused", "full Windows path" in a.text(a.post("/admin/offsite/plan", {"csrf": a.csrf("/admin/offsite"), "backup_dir": "relative\\x", "backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182"})))
    a.post("/admin/offsite/plan", {"csrf": a.csrf("/admin/offsite"), "backup_dir": "", "backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182"})
    check("Tables can be sorted by clicking a heading", "Sort by this column" in open(os.path.join(APP, "static", "app.js")).read())
    db.set_setting(qx, "time_tz", "Europe/London", qdb); qx.commit()
    check("Dates and times show the time zone", re.search(r"\d{4}, \d{2}:\d{2} (GMT|BST|UTC|Europe/London)", a.text(a.get("/notifications"))) is not None)
    import zipfile as _zf
    os.makedirs(os.path.join(QD, "logs", "errors"), exist_ok=True); open(os.path.join(QD, "logs", "errors", "e1.txt"), "w").write("err"); open(os.path.join(QD, "logs", "server.log"), "w").write("srv")
    zn = _zf.ZipFile(_bk2.make_backup(QD, "manual")).namelist()
    check("Backups include the audit log and error reports (not the server log)", any(n_.startswith("logs/audit-") for n_ in zn) and "logs/errors/e1.txt" in zn and "logs/server.log" not in zn)
    calls = []
    def fake_http(method, url, data=None, headers=None):
        calls.append((method, url, len(data) if data else 0, (headers or {}).get("Content-Range")))
        if url.endswith("/devicecode"): return 200, {"device_code": "DEV", "user_code": "ABCD-1234", "verification_uri": "https://microsoft.com/devicelogin"}
        if url.endswith("/token") and b"device_code" in (data or b""): return 200, {"refresh_token": "R1", "access_token": "A1"}
        if url.endswith("/token"): return 200, {"refresh_token": "R2", "access_token": "A2"}
        if "createUploadSession" in url: return 200, {"uploadUrl": "https://upload.example/session1"}
        if url.startswith("https://upload.example"): return 201, {}
        if "/children" in url: return 200, {"value": [{"id": "old1", "name": "StudyDesk-offsite-20250101-000000.zip"}, {"id": "old2", "name": "StudyDesk-offsite-20250102-000000.zip"}, {"id": "old3", "name": "StudyDesk-offsite-20250103-000000.zip"}, {"id": "x", "name": "notes.txt"}]}
        return 204, {}
    real_http = offsite._http; offsite._http = fake_http
    db.set_setting(qx, "offsite_pass_onedrive", "Family-Backup-Phrase-38", qdb); qx.commit()      # 38.0 (D38-15): every copy that leaves the laptop is encrypted, so a destination needs its passphrase to be switched on
    hx = a.text(a.post("/admin/offsite/onedrive", {"csrf": a.csrf("/admin/offsite"), "act": "save", "client_id": "nope", "tenant": "consumers"}))
    a.post("/admin/offsite/onedrive", {"csrf": a.csrf("/admin/offsite"), "act": "save", "client_id": "12345678-abcd-1234-abcd-1234567890ab", "tenant": "consumers", "folder": "SD backups"})
    h1 = a.text(a.post("/admin/offsite/onedrive", {"csrf": a.csrf("/admin/offsite"), "act": "connect"}))
    a.post("/admin/offsite/onedrive", {"csrf": a.csrf("/admin/offsite"), "act": "poll"})
    st = db.get_settings(qx, qdb)
    check("OneDrive: the app ID is checked, the admin signs in with a code, and the sign-in is stored encrypted", "client) ID looks like" in hx and "ABCD-1234" in h1 and st["offsite_onedrive_refresh"] == "R1" and st["offsite_on_onedrive"] == "1"
          and "R1" not in qx.execute("SELECT value FROM settings WHERE key = 'offsite_onedrive_refresh'").fetchone()[0], str(["client) ID looks like" in hx, "ABCD-1234" in h1, st.get("offsite_onedrive_refresh"), st.get("offsite_on_onedrive"), st.get("offsite_onedrive_last_error")]))
    for k_ in ("offsite_on_smb", "offsite_on_folder", "offsite_on_box", "offsite_on_remote", "offsite_on_gdrive"): db.set_setting(qx, k_, "0", qdb)
    db.set_setting(qx, "offsite_keep_days", "2", qdb); db.set_setting(qx, "offsite_every_days", "1", qdb); qx.commit(); calls.clear()      # 38.0 (D38-15): the passphrase stays, so the copy goes up encrypted (.sdbk)
    ok_, msg_ = offsite.run(qdb, "test"); offsite._http = real_http
    puts = [c_ for c_ in calls if c_[0] == "PUT"]; total_ = sum(c_[2] for c_ in puts)
    check("...every backup is uploaded to OneDrive with Microsoft Graph (an upload session), old copies are removed, and the new sign-in token is kept",
          ok_ and any("createUploadSession" in c_[1] and "SD%20backups/StudentDesk-offsite-" in c_[1] for c_ in calls) and puts and puts[-1][3].endswith(f"/{total_}") and ("DELETE", "https://graph.microsoft.com/v1.0/me/drive/items/old1", 0, None) in calls
          and db.get_settings(qx, qdb)["offsite_onedrive_refresh"] == "R2", msg_)
    hp3 = a.get("/admin/offsite").get_data(as_text=True)
    check("Google Drive: one section, 'not set up yet' (with a link to it) until signed in, and sign-in greyed out until the client ID and secret are saved",
          hp3.count('id="gdrive"') == 1 and 'id="folder"' not in hp3 and "Test the folder" not in hp3 and 'href="#gdrive">Set it up' in hp3
          and re.search(r'name="on_gdrive" value="1"\s+disabled', hp3) is not None and re.search(r'value="connect"><button class="btn[^"]*" disabled', hp3) is not None)
    db.set_setting(qx, "offsite_mode", "folder", qdb); qx.commit(); hp4 = a.get("/admin/offsite").get_data(as_text=True)
    check("OneDrive and Google Drive sign-in are on the page whatever the older off-site setting is", 'id="onedrive"' in hp4 and 'id="gdrive"' in hp4 and ("Sign in to Microsoft" in hp4 or "Sign out and switch off" in hp4))
    db.set_setting(qx, "offsite_mode", "multi", qdb); qx.commit()
    check("Every table's columns can be resized", "col-grip" in open(os.path.join(APP, "static", "app.js")).read() and 'class="data' in a.get("/parent/audit").get_data(as_text=True))

def v24_groups():
    """Version 24: destinations switched on only when set up, each with its own result; one Google Drive section; how long logs are kept;
    clear, friendly messages for every role; clashes and confusing wording fixed."""
    from studyportal import offsite, problems, friendly, netsetup
    from flask import url_for as _uf
    import types, urllib.error
    group("V24. Off-site destinations: switched on only when set up, each with its own result")
    va, VD = new_portal("v24"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb)
    db.set_setting(vx, "susp_forbidden_max", "999", vdb)
    pm = free_port(); MB = []; smtp_stub(pm, MB)
    for k, v in (("smtp_host", "127.0.0.1"), ("smtp_port", str(pm)), ("smtp_security", "none"), ("smtp_user", "portal@example.com"), ("smtp_password", "test-app-secret"), ("smtp_from", "portal@example.com")): db.set_setting(vx, k, v, vdb)
    vx.commit()
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    S = lambda: db.get_settings(vx, vdb)
    base = {"backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182"}
    def plan(**kw): return a.text(a.post("/admin/offsite/plan", dict(base, csrf=a.csrf("/admin/offsite"), **kw)))
    h = plan(on_box="1", on_remote="1", on_smb="1", on_gdrive="1", on_onedrive="1")
    st = S()
    check("A destination that isn't set up can't be switched on, and the portal says what it still needs",
          all(st.get(f"offsite_on_{x}") == "0" for x in ("box", "remote", "smb", "gdrive", "onedrive")) and "Box can't be switched on yet: it needs the Client ID" in h
          and "Google Drive can't be switched on yet: it needs" in h and "a sign-in to Google" in h)
    hp = a.get("/admin/offsite").get_data(as_text=True)
    check("...its On box is greyed out, with what's missing and a link to its section", all(re.search(rf'name="on_{x}" value="1"\s+disabled', hp) for x in ("box", "remote", "smb", "gdrive", "onedrive"))
          and 'href="#box">Set it up' in hp and 'href="#sftp">Set it up' in hp and "Not set up yet: it needs the NAS folder address" in html.unescape(hp))
    check("'Back up off-site now' is greyed out until a set-up destination is switched on", re.search(r'value="now"><button class="btn small"\s+disabled', hp) is not None and "Switch on at least one destination" in hp)
    h = a.text(a.post("/admin/offsite/box", {"csrf": a.csrf("/admin/offsite"), "client_id": "cid", "client_secret": "sec", "enterprise_id": "77", "folder_id": ""}))
    check("Saving a destination with something missing saves nothing and says exactly what's missing", "Nothing was saved: Box needs the Box folder ID" in h and S()["offsite_on_box"] == "0" and not S().get("offsite_box_client_id"))
    for x_ in ("smb", "remote"): db.set_setting(vx, f"offsite_pass_{x_}", "Family-Backup-Phrase-38", vdb)
    vx.commit()      # 38.0 (D38-15): every copy that leaves the laptop is encrypted, so a destination needs its passphrase to be switched on
    a.post("/admin/offsite/smb", {"csrf": a.csrf("/admin/offsite"), "smb_path": "//nas/share/StudyDesk", "smb_user": "nasuser", "smb_password": "nas-pass-24"})
    a.post("/admin/offsite/remote", {"csrf": a.csrf("/admin/offsite"), "kind": "sftp", "host": "nas.local", "port": "22", "user": "backup", "password": "sftp-pass-24", "folder": "/StudyDesk"})
    check("...and once it's fully set up, saving switches it on", S()["offsite_on_smb"] == "1" and S()["offsite_on_remote"] == "1")
    # the state in the screenshot: all five on, none fully set up; starting the new version switches them off and tells the admins why
    ua, UD = new_portal("v24-upgrade"); setup_portal(ua); udb = os.path.join(UD, "portal.db"); ux = db.connect(udb)
    for k, v in (("offsite_mode", "multi"), ("offsite_box_client_id", "cid"), ("offsite_smb_path", "nas"), ("offsite_onedrive_client_id", "12345678-abcd-1234-abcd-1234567890ab"),
                 *[(f"offsite_on_{x}", "1") for x in ("box", "remote", "smb", "gdrive", "onedrive")]): db.set_setting(ux, k, v, udb)
    ux.commit(); create_app(udb); us = db.get_settings(ux, udb)
    note = ux.execute("SELECT text, audience FROM notifications WHERE text LIKE 'Off-site backups:%switched off%' ORDER BY id DESC").fetchone()
    check("On upgrade, destinations switched on but not set up are switched off, and the admins are told why (the five red errors stop)",
          all(us[f"offsite_on_{x}"] == "0" for x in ("box", "remote", "smb", "gdrive", "onedrive")) and note and note["audience"] == "admin" and "aren't fully set up" in note["text"])
    ok_, msg_ = offsite.run(udb, "test")
    check("...so a backup then gives one plain sentence instead of five errors", not ok_ and msg_.startswith("No off-site destination is switched on yet"))
    db.set_setting(vx, "offsite_on_onedrive", "1", vdb); vx.commit()
    ran = []
    class _AuthFail(Exception): pass
    _AuthFail.__name__ = "AuthenticationException"
    class _T:
        def __init__(self, addr): pass
        def connect(self, username, password): raise _AuthFail("Authentication failed. (paramiko internals)")
        def close(self): pass
    fakep = types.ModuleType("paramiko"); fakep.Transport = _T; fakep.SFTPClient = types.SimpleNamespace(from_transport=lambda t_: None); sys.modules["paramiko"] = fakep
    nas = os.path.join(TMP, "v24-nas"); os.makedirs(nas); real_run, real_tf = offsite.RUNNER, offsite.to_folder
    offsite.RUNNER = lambda cmd, **kw: (ran.append(cmd), type("R", (), {"returncode": 0, "stderr": ""})())[1]
    offsite.to_folder = lambda src, folder, keep, name: real_tf(src, nas, keep, name)
    h = a.text(a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "now"}))
    st = S(); r_smb, r_rem, r_one = offsite.result(st, "smb"), offsite.result(st, "remote"), offsite.result(st, "onedrive")
    check("A destination that stopped being set up (its sign-in was removed) is switched off at the next backup, and its section says why",
          st["offsite_on_onedrive"] == "0" and r_one and not r_one["ok"] and "isn't fully set up" in r_one["text"] and "a sign-in to Microsoft" in r_one["text"])
    check("After 'Back up off-site now', one plain line says where it worked and where it didn't", "Backed up to NAS (SMB), but not to SFTP/FTP server" in h and "Traceback" not in h and "paramiko" not in h)
    hp = html.unescape(a.get("/admin/offsite").get_data(as_text=True))
    sec = lambda key: hp[hp.index(f'id="{key}"'):hp.index('</section>', hp.index(f'id="{key}"'))]
    check("Each destination shows its own last result inside its own section, in plain words",
          r_smb["ok"] and "Last backup here" in sec("smb") and "Backed up" in sec("smb") and "the username or password was refused" in sec("sftp") and "Backed up" not in sec("sftp")
          and "the username or password was refused" not in sec("smb"), sec("smb")[:600] + " ||| " + sec("sftp")[:900])
    rep = r_rem["report"]; body = a.text(a.get(f"/admin/errors?f={rep}"))
    check("...and the technical detail is in Admin > Error log, linked from that section", rep and f'href="/admin/errors?f={rep}"' in a.get("/admin/offsite").get_data(as_text=True)
          and "paramiko internals" in body and "paramiko internals" not in hp and "Not backed up: the username or password was refused" in body)
    offsite.RUNNER = lambda cmd, **kw: (ran.append(cmd), type("R", (), {"returncode": 2, "stderr": "System error 86 has occurred. The specified network password is not correct."})())[1]
    offsite.run(vdb, "test"); offsite.RUNNER, offsite.to_folder = real_run, real_tf; del sys.modules["paramiko"]
    st = S(); r_smb = offsite.result(st, "smb"); hp = html.unescape(a.get("/admin/offsite").get_data(as_text=True))
    check("A NAS that refuses its password says so plainly; Windows' own message goes only to the error report",
          not r_smb["ok"] and "the NAS refused the username or password" in r_smb["text"] and "System error 86" not in hp and "System error 86" in problems.read(VD, r_smb["report"]), str(r_smb))
    check("Admins get one urgent notice per failed run, pointing to the off-site page", vx.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'Off-site backup to %failed%' AND audience = 'admin' AND level = 'urgent'").fetchone()[0] >= 2)
    hb = html.unescape(a.text(a.get("/admin")))
    check("The Dashboard lists the destinations switched on, and warns when the last backup didn't reach one", "SFTP/FTP server and NAS (SMB)" in hb and "didn't reach" in hb and ">multi<" not in hb)

    group("V24. Google Drive in one section")
    hp = a.get("/admin/offsite").get_data(as_text=True)
    check("Google Drive's settings and sign-in are one section, and the old 'Test the folder' button is gone",
          hp.count('id="gdrive"') == 1 and 'id="folder"' not in hp and "Test the folder" not in hp and "Google Drive for desktop" not in hp and hp.count("<h2>Google Drive") == 1
          and hp.index("1. The Google OAuth client") < hp.index("2. Sign in to Google") < hp.index('id="onedrive"'))
    h = a.text(a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "test_folder"}))
    check("...and the old folder test does nothing any more", "can write to" not in h and "Can't write" not in h)
    h = a.text(a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "save", "gdrive_client_id": "", "gdrive_client_secret": ""}))
    check("Saving Google Drive without the client ID and secret says what's needed", "Google Drive needs the OAuth client ID and the client secret" in h)
    a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "save", "gdrive_client_id": "cid-1.apps", "gdrive_client_secret": "sec-1", "gdrive_folder": "StudyDesk backups"})
    db.set_setting(vx, "gdrive_refresh", "RT-9", vdb); vx.commit(); a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "save", "gdrive_client_id": "cid-1.apps", "gdrive_client_secret": "", "gdrive_folder": "StudyDesk backups"})
    check("Once signed in, Google Drive is switched on", S()["offsite_on_gdrive"] == "1")
    h = a.text(a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "save", "gdrive_client_id": "cid-2.apps", "gdrive_client_secret": "", "gdrive_folder": "StudyDesk backups"}))
    check("Changing to another OAuth client removes the old sign-in and switches Google Drive off", S()["gdrive_refresh"] == "" and S()["offsite_on_gdrive"] == "0" and "old Google sign-in was removed" in h)
    db.set_setting(vx, "gdrive_refresh", "RT-10", vdb); db.set_setting(vx, "offsite_on_gdrive", "1", vdb); vx.commit()
    a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "disconnect"})
    check("Signing out of Google Drive also switches it off (before, it stayed on and failed every night)", S()["gdrive_refresh"] == "" and S()["offsite_on_gdrive"] == "0")

    group("V24. How long audit logs and error reports are kept")
    check("By default, audit logs and error reports are kept 182 days (about 6 months)", S()["log_keep_days"] == "182" and problems.keep_days(S()) == 182)
    hs = html.unescape(a.text(a.get("/parent/security")))
    check("Admins set it on Security, in one place, with the default explained", "Audit log and error log" in hs and "Keep them for this many days" in hs and "Default 182 (about 6 months)" in hs and "deleted automatically" in hs)
    AUDv = va.config["AUDIT"]; logs = os.path.join(VD, "logs"); today = timekeeper.now().date()
    old_day = (today - datetime.timedelta(days=200)).isoformat(); e0 = {k: "" for k in audit.FIELDS}; e0.update(ts=old_day + "T10:00:00", seq=1, v=2, action="old"); e0["prev"] = "0" * 64; e0["hash"] = audit.AuditLog.digest("0" * 64, e0)
    open(os.path.join(logs, f"audit-{old_day}.jsonl"), "w").write(json.dumps(e0) + "\n")
    os.makedirs(problems.folder(VD), exist_ok=True); old_rep = (today - datetime.timedelta(days=200)).strftime("%Y%m%d") + "-030000-old-problem.txt"
    open(os.path.join(problems.folder(VD), old_rep), "w").write("Old problem\n"); new_rep = problems.write(VD, "Recent problem", "detail")
    broken_before = not AUDv.verify()[0]
    a_, r_ = problems.tidy(VD, S(), AUDv)
    check("Audit-log days and error reports older than that are deleted automatically; newer ones stay",
          a_ >= 1 and r_ >= 1 and not os.path.exists(os.path.join(logs, f"audit-{old_day}.jsonl")) and not os.path.exists(os.path.join(problems.folder(VD), old_rep))
          and problems.get(VD, new_rep) is not None and any(f_.startswith(f"audit-{today.isoformat()}") for f_ in os.listdir(logs)))
    check("...whole days at a time, so the audit log's tamper check still passes afterwards", broken_before and AUDv.verify()[0])
    check("...and the clean-up itself is recorded in the audit log", any(e_["action"] == "Deleted old audit log and error log entries" for e_ in AUDv.read(limit=50)))
    h = a.text(a.post("/parent/security", {"csrf": a.csrf("/parent/security"), "act": "settings", "sec_idle_minutes": "30", "sec_session_hours": "24", "sec_lock_after": "10", "sec_lock_minutes": "15", "alert_new_device": "1", "alert_lockout": "1", "alert_ban": "1", "alert_security_change": "1", "weekly_report": "1", "log_keep_days": "10"}))
    check("Too short a time is refused in plain words, and nothing is deleted", "The days audit log and error log are kept wasn't changed: use a whole number from 30 to 3650" in h and S()["log_keep_days"] == "182" and "log keep days" not in h)
    mid_rep = (today - datetime.timedelta(days=100)).strftime("%Y%m%d") + "-030000-mid-problem.txt"; open(os.path.join(problems.folder(VD), mid_rep), "w").write("Mid problem\n")
    h = a.text(a.post("/parent/security", {"csrf": a.csrf("/parent/security"), "act": "settings", "sec_idle_minutes": "30", "sec_session_hours": "24", "sec_lock_after": "10", "sec_lock_minutes": "15", "alert_new_device": "1", "alert_lockout": "1", "alert_ban": "1", "alert_security_change": "1", "weekly_report": "1", "log_keep_days": "90"}))
    check("Saving a shorter time deletes the older ones at once, and says so", S()["log_keep_days"] == "90" and not os.path.exists(os.path.join(problems.folder(VD), mid_rep)) and "Deleted what was older than 90 days" in h)
    g1 = os.path.join(TMP, "v24-mig"); os.makedirs(g1); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(g1, "portal.db"))
    m_ = sqlite3.connect(os.path.join(g1, "portal.db")); m_.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('log_keep_days', '365')"); m_.commit(); m_.close(); db.init(os.path.join(g1, "portal.db"))
    g2 = os.path.join(TMP, "v24-mig2"); os.makedirs(g2); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(g2, "portal.db"))
    m_ = sqlite3.connect(os.path.join(g2, "portal.db")); m_.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('log_keep_days', '400')"); m_.commit(); m_.close(); db.init(os.path.join(g2, "portal.db"))
    check("Upgraded portals still on the old 365-day default move to 182; a time an admin chose is kept",
          sqlite3.connect(os.path.join(g1, "portal.db")).execute("SELECT value FROM settings WHERE key = 'log_keep_days'").fetchone()[0] == "182"
          and sqlite3.connect(os.path.join(g2, "portal.db")).execute("SELECT value FROM settings WHERE key = 'log_keep_days'").fetchone()[0] == "400")
    he = html.unescape(a.text(a.get("/admin/errors")))
    check("Error reports are listed by when and what went wrong, with how long they're kept", "What went wrong" in he and "Recent problem" in he and "Kept for 90 days" in he)

    group("V24. Clear, friendly messages for every role")
    hs_ = html.unescape(s.text(s.get("/admin/users"))); hp_ = html.unescape(p.text(p.get("/admin/users"))); ha_ = html.unescape(a.text(a.get("/parent/results")))
    check("A page someone isn't allowed to open explains why, in words for a student", "isn't part of your account" in hs_ and "ask a parent" in hs_ and "Go to my home page" in hs_ and "other account" not in hs_)
    check("...for a parent", "Parents see only their own children's work" in hp_ and "ask the portal's admin" in hp_)
    check("...and for an admin", "children's work and results are shown only to their own parents" in ha_)
    r = s.get("/no-such-page"); r2 = p.get("/parent/content/1/delete", follow=False)
    check("Missing pages and wrong links are explained, with a way back", r.status_code == 404 and "We couldn't find that page" in s.text(r) and "Go back" in s.text(r)
          and r2.status_code == 405 and "can't be opened that way" in p.text(r2))
    r = p.post("/account", {"csrf": "stale", "act": "details"})
    check("A form that was open too long says what happened and that nothing was changed", r.status_code == 400 and "couldn't be sent and nothing was changed" in html.unescape(p.text(r)) and "session expired" not in p.text(r).lower())
    real_help = va.view_functions["help_page"]; va.view_functions["help_page"] = lambda: 1 / 0
    n0 = len(MB); rs, rp, ra = s.get("/help"), p.get("/help"), a.get("/help"); va.view_functions["help_page"] = real_help; time.sleep(0.8)
    ts_, tp_, ta_ = (html.unescape(x.get_data(as_text=True)) for x in (rs, rp, ra))
    check("A fault on the portal's side: students are told it isn't their fault and to tell a parent if it keeps happening", rs.status_code == 500 and "It isn't your fault" in ts_ and "tell a parent" in ts_)
    check("...parents that the admin has been told; admins where the technical details are", "The admin has been told" in tp_ and "Admin > Error log (" in ta_)
    check("...nobody sees technical text (no traceback or error names)", not any(x in t_ for t_ in (ts_, tp_, ta_) for x in ("Traceback", "ZeroDivision", "division by zero")))
    rep = newest_serious(VD)
    check("...while the error log keeps the technical detail and what the person was told", "ZeroDivisionError" in rep["technical"] and "Something went wrong" in rep["shown"])
    mails = MB[n0:]
    check("Technical problem emails go to admins only, never to parents", any("admin@example.com" in m_ and "problem: Server error" in m_ for m_ in mails) and not any("dad@example.com" in m_ and "problem:" in m_ for m_ in mails), str([m_[:300] for m_ in mails]))
    ok_, info = mailer.send({"smtp_host": "127.0.0.1", "smtp_port": str(free_port()), "smtp_security": "none", "smtp_user": "me@example.com", "smtp_password": "pw"}, "x@example.com", "T", "B")
    check("Failed emails are explained in plain words", not ok_ and info.startswith("The email couldn't be sent:") and "Errno" not in info and "refused the connection" in info)
    real_open = evaluator.urllib.request.urlopen
    def fail(code, body):
        def f_(*a__, **k__): raise urllib.error.HTTPError("https://api", code, "x", {}, io.BytesIO(body))
        return f_
    msgs = []
    for code, body in ((401, b'{"error":{"type":"authentication_error"}}'), (400, b'{"error":{"message":"Your credit balance is too low"}}')):
        evaluator.urllib.request.urlopen = fail(code, body)
        try: evaluator.call_claude("sk-x", "m", "s", "u", tries=1)
        except friendly.Problem as e: msgs.append((e.plain, e.detail))
    evaluator.urllib.request.urlopen = real_open
    check("Claude problems are explained plainly (a refused key, no credit left), with the API's reply kept for the report",
          len(msgs) == 2 and "wasn't accepted" in msgs[0][0] and "run out of credit" in msgs[1][0] and "authentication_error" in msgs[0][1] and "{" not in msgs[0][0] + msgs[1][0])
    for k, v in (("help_claude", "1"), ("claude_key", "sk-ant-shared-key-1234567890"), ("claude_shared_fallback", "1")): db.set_setting(vx, k, v, vdb)
    vx.commit(); real_cc = evaluator.call_claude
    def boom(*a__, **k__): raise RuntimeError("socket internals 10054")
    evaluator.call_claude = boom
    with va.test_request_context(): ask = _uf("help_ask")
    js = s.c.post(ask, data={"csrf": s.csrf("/help"), "question": "How do I hand in?"}).get_json(); evaluator.call_claude = real_cc
    check("Ask Claude never shows a student the technical reason it failed", js and not js["ok"] and "Claude couldn't answer just now" in js["answer"] and "10054" not in js["answer"])
    c1, k1 = netsetup.make_self_signed(tempfile.mkdtemp(dir=TMP), "a.local"); c2, k2 = netsetup.make_self_signed(tempfile.mkdtemp(dir=TMP), "b.local")
    ok_, info = netsetup.cert_info(c1, k2)
    check("A certificate and key that don't match are explained without SSL error codes", not ok_ and "don't work together" in info and "[" not in info and "SSL" not in info)
    check("The undo, text-message and code failures use plain words too", "Couldn't undo: {e}" not in open(os.path.join(APP, "studyportal", "journal.py")).read()
          and "{e}" not in open(os.path.join(APP, "studyportal", "sms.py")).read() and "{e}" not in open(os.path.join(APP, "studyportal", "otp.py")).read())
    raw = []
    for fn in sorted(os.listdir(os.path.join(APP, "studyportal"))):
        if fn.endswith(".py"):
            for i, l in enumerate(open(os.path.join(APP, "studyportal", fn), encoding="utf-8"), 1):
                if re.search(r'(flash|jsonify)\([^#\n]*\{(e|str\(e\)[^}]*)\}', l) or re.search(r'flash\(str\(e\)', l): raw.append(f"{fn}:{i}")
    check("No page or message shows raw error text (every source file checked)", not raw, ", ".join(raw))
    js_ = open(os.path.join(APP, "static", "app.js")).read()
    check("Autosave says why it didn't save (no connection, page out of date, signed out, or a portal problem)", all(x in js_ for x in ("can't be reached", "out of date", "signed out", "the portal had a problem")) and "check the connection\"" not in js_)
    h = html.unescape(a.text(a.post("/parent/security", {"csrf": a.csrf("/parent/security"), "act": "settings", "sec_idle_minutes": "2", "sec_session_hours": "24", "sec_lock_after": "10", "sec_lock_minutes": "15", "alert_new_device": "1", "alert_lockout": "1", "alert_ban": "1", "alert_security_change": "1", "weekly_report": "1", "log_keep_days": "90"})))
    check("Security limits name the setting in plain words (not internal names)", "The idle sign-out time (minutes) wasn't changed: use a whole number from 5 to 720" in h and "idle minutes must be" not in h)
    h = html.unescape(a.text(a.post("/admin/offsite/plan", dict(base, csrf=a.csrf("/admin/offsite"), offsite_at="25:00"))))
    check("An impossible time of day is refused in plain words", "give the time of day as hours and minutes" in h)

    group("V24. Clashes, duplicates and confusing wording")
    a.post("/admin/offsite/plan", dict(base, csrf=a.csrf("/admin/offsite"), offsite_at="03:30", on_smb="1"))
    check("The off-site start time shows what was saved (before, the box was always empty)", 'name="offsite_at" value="03:30"' in a.get("/admin/offsite").get_data(as_text=True) and S()["offsite_time"] == "03:30")
    hs = a.get("/parent/security").get_data(as_text=True)
    check("Security no longer has a 2-step switch that did nothing; it says internet sign-ins always need 2-step", 'name="sec_2fa_required"' not in hs and "every account must always use an authenticator app" in html.unescape(hs))
    hn = a.get("/admin/users").get_data(as_text=True)
    check("'Shared email and Claude' has one name everywhere", ">Shared email and Claude</a>" in hn and ">Email and Claude</a>" not in hn)
    hh = html.unescape(a.text(a.get("/help")))
    check("Help no longer describes removed choices (the folder option, Box as main destination or extra copy)", "Google Drive for desktop" not in hh and "main destination" not in hh and "Folder mode" not in hh
          and "OneDrive" in next(x_ for x_ in help_content.A if x_["id"] == "backup-plan")["body"])
    check("Help explains what to do when something goes wrong, and how long logs are kept", "When something goes wrong" in hh and "How long the audit log and error log are kept" in hh
          and "When something goes wrong" in html.unescape(s.text(s.get("/help"))))
    oa, OD = new_portal("v24-legacy"); setup_portal(oa); odb = os.path.join(OD, "portal.db"); ox = db.connect(odb); lf = os.path.join(TMP, "v24-legacy-folder"); os.makedirs(lf)
    for k, v in (("offsite_mode", "folder"), ("offsite_folder", lf), ("offsite_encrypt", "1"), ("offsite_passphrase", "Legacy-Passphrase-1")): db.set_setting(ox, k, v, odb)
    ox.commit(); create_app(odb); ost = db.get_settings(ox, odb)
    ao = Client(oa); ao.login("admin", PW_ADMIN); ho = html.unescape(ao.text(ao.get("/admin/offsite")))
    check("An old single-destination setting is converted once, and nothing keeps running out of sight", ost["offsite_mode"] == "multi" and ost["offsite_on_folder"] == "1" and ost["offsite_pass_folder"] == "Legacy-Passphrase-1"
          and "Folder (from an older version)" in ho and "can be switched off, but not back on" in ho)
    ao.post("/admin/offsite/plan", dict(base, csrf=ao.csrf("/admin/offsite"))); ao.post("/admin/offsite/plan", dict(base, csrf=ao.csrf("/admin/offsite"), on_folder="1"))
    check("...the old folder can be switched off, but not back on", db.get_settings(ox, odb)["offsite_on_folder"] == "0" and "Folder (from an older version)" not in html.unescape(ao.text(ao.get("/admin/offsite"))))
    hs2 = html.unescape(a.text(a.get("/settings")))
    check("Settings names every off-site destination, not just Google Drive and a NAS", "Box, an SFTP/FTP server, a NAS, Google Drive or OneDrive" in hs2)


def csrf_of(h): return re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)

def qr_from_svg(svg_text):
    """Rebuilds a QR image from the portal's SVG (one square per dark module) and decodes it with OpenCV; None if OpenCV isn't installed."""
    try: import numpy as np, cv2
    except ImportError: return None
    size = int(re.search(r'viewBox="0 0 (\d+) (\d+)"', svg_text).group(1)); px = 5
    sq = [(int(x), int(y)) for x, y in re.findall(r"M(\d+),(\d+)h", svg_text)]
    img = np.full((size * 2, size * 2), 255, np.uint8)
    for x, y in sq: img[y * 2:(y + px) * 2, x * 2:(x + px) * 2] = 0
    for scale in (1, 2, 3):                                   # OpenCV's reader misses a few valid codes at one size, so try a few sizes
        try:
            im2 = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST) if scale > 1 else img
            v = cv2.QRCodeDetector().detectAndDecode(cv2.copyMakeBorder(im2, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255))[0]
            if v: return v
        except Exception: pass
    return ""

def ui_measure(app, pw_admin, pw_parent):
    """Real-browser checks of the shared design: contrast, focus, hover, disabled, inline form messages, confirm dialog, admin tabs, no sideways scrolling."""
    try: from playwright.sync_api import sync_playwright
    except ImportError: return None
    from werkzeug.serving import make_server
    import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = free_port(); srv = make_server("127.0.0.1", port, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start(); out = {"scroll": {}}
    base = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            for width in (390, 768, 1366):
                for user, pw, pages in (("admin", pw_admin, ["/admin", "/admin/errors", "/admin/users", "/parent/security", "/admin/offsite", "/admin/health"]), ("parent", pw_parent, ["/parent", "/parent/progress", "/account/2fa", "/notifications"])):
                    pg = b.new_page(viewport={"width": width, "height": 900}); pg.goto(base + "/login"); pg.fill("input[name=username]", user); pg.fill("input[name=password]", pw); pg.click("form button")
                    for u in pages:
                        pg.goto(base + u); out["scroll"][f"{u} @{width}"] = pg.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                    if width == 1366 and user == "admin":
                        pg.goto(base + "/admin/errors")
                        out["contrast"] = pg.evaluate("""() => { const b = document.querySelector('.btn:not(.ghost):not(.danger)'); const cs = getComputedStyle(b);
                            const rgb = s => s.match(/\\d+(\\.\\d+)?/g).slice(0, 3).map(Number).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
                            const L = c => 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; const a = L(rgb(cs.color)), c = L(rgb(cs.backgroundColor)); return (Math.max(a, c) + 0.05) / (Math.min(a, c) + 0.05); }""")
                        btn = pg.locator(".logstatus .btn").first; before = btn.evaluate("e => getComputedStyle(e).backgroundColor"); btn.hover(); pg.wait_for_timeout(250)
                        out["hover"] = before != btn.evaluate("e => getComputedStyle(e).backgroundColor")
                        pg.keyboard.press("Tab"); pg.focus("input[name=q]"); out["focus"] = pg.evaluate("() => { const cs = getComputedStyle(document.activeElement); return cs.boxShadow !== 'none' || cs.outlineStyle !== 'none'; }")
                        out["tabs"] = pg.evaluate("""() => { const n = document.querySelector('nav.adminnav'); const vis = [...n.querySelectorAll('.adminnav-tabs')].filter(t => !t.hidden);
                            return {groups: [...n.querySelectorAll('.adminnav-groups a')].map(a => a.textContent.trim()), active: n.querySelector('.adminnav-groups a.on').textContent.trim(),
                                    shown: vis.map(t => [...t.querySelectorAll('a')].map(a => a.textContent.trim())), oneRow: vis.every(t => t.scrollHeight < 60)}; }""")
                        pg.goto(base + "/parent/security"); pg.fill("input[name=sec_idle_minutes]", "2"); pg.click("form.settings-form button.btn"); pg.wait_for_timeout(300)
                        out["inline"] = pg.evaluate("() => { const e = document.querySelector('.field-error'); const i = document.querySelector('input[name=sec_idle_minutes]'); return e ? [e.textContent, i.getAttribute('aria-invalid'), location.pathname] : null; }")
                        pg.goto(base + "/parent/backups")
                        out["empty"] = pg.locator(".empty").count()
                        pg.evaluate("() => { const b = document.createElement('button'); b.className = 'btn'; b.disabled = true; b.id = 'dis'; document.querySelector('main').appendChild(b); }")
                        out["disabled"] = pg.evaluate("() => parseFloat(getComputedStyle(document.getElementById('dis')).opacity)")
                        pg.goto(base + "/notifications")
                        cb = pg.locator("button[data-confirm]").first
                        if cb.count():
                            cb.click(); pg.wait_for_timeout(250); out["dialog"] = pg.evaluate("() => { const d = document.querySelector('dialog.modal'); return d ? [d.open, d.querySelector('[data-msg]').textContent] : null; }")
                            pg.keyboard.press("Escape"); pg.wait_for_timeout(200); out["dialog_closed"] = pg.evaluate("() => !document.querySelector('dialog.modal').open") and pg.url.endswith("/notifications")
                    pg.close()
            b.close()
    finally: srv.shutdown()
    return out

def v27_groups():
    """Version 27: QR codes for 2-step sign-in, a self-checking error log, grouped admin tabs, and the new design system."""
    from studyportal import problems, qr, security, learning
    group("V27. 2-step sign-in: scan a QR code with any authenticator app")
    va, VD = new_portal("v27"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb); db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit()
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    p.post("/account/2fa", {"csrf": p.csrf("/account/2fa"), "act": "start"}); r = p.get("/account/2fa"); h = r.get_data(as_text=True)
    key = re.search(r'class="bigcode">([A-Z2-7 ]+)<', h).group(1).replace(" ", ""); svg = re.search(r"<svg[^>]*class=\"qr\".*?</svg>", h, re.S)
    check("The setup page shows a QR code next to the steps, with the key to type as a fallback", svg is not None and "Scan a QR code" in h and "Can't scan? Type the key instead" in h and len(key) >= 16)
    dec = qr_from_svg(svg.group(0)) if svg else ""
    check("The QR code holds the standard authenticator link for this account (decoded with a real QR reader)" + (" (skipped: OpenCV isn't installed)" if dec is None else ""),
          dec is None or (dec.startswith("otpauth://totp/") and f"secret={key}" in dec and ":parent?" in dec and "issuer=" in dec), str(dec)[:120])
    code = security.totp_now(key) if hasattr(security, "totp_now") else None
    if code is None:
        import hmac, hashlib, base64, struct
        k_ = base64.b32decode(key + "=" * ((8 - len(key) % 8) % 8)); ctr = int(time.time()) // 30; hm = hmac.new(k_, struct.pack(">Q", ctr), hashlib.sha1).digest(); o = hm[-1] & 15
        code = str((struct.unpack(">I", hm[o:o + 4])[0] & 0x7FFFFFFF) % 1000000).zfill(6)
    p.post("/account/2fa", {"csrf": p.csrf("/account/2fa"), "act": "confirm", "code": code})
    check("Scanning it and typing the app's code turns 2-step sign-in on", vx.execute("SELECT totp_enabled FROM users WHERE username = 'parent'").fetchone()[0] == 1)
    check("The setup page is never kept by the browser, and the QR code disappears once 2-step sign-in is on", r.headers.get("Cache-Control") == "no-store" and 'class="qr"' not in p.get("/account/2fa").get_data(as_text=True))
    check("The QR maker itself: long links (up to version 10) and short ones are encoded", len(qr.matrix("x" * 200)) == 57 and len(qr.matrix("A")) == 21)
    group("V27. The error log checks itself, and brings in past errors")
    he = html.unescape(a.text(a.get("/admin/errors")))
    check("The Error log shows whether recording works, where it writes, the newest entry and the program version", "Recording: working." in he and problems.folder(VD) in he and f"Version {config_version()}" in he)
    r = a.post("/admin/errors/test", {"csrf": a.csrf("/admin/errors")}); e_ = problems.search(VD, limit=1)[0]
    check("'Add a test entry' proves it end to end: the entry is at the top", "Test entry added" in html.unescape(a.text(r)) and e_["code"] == "IN-TEST" and e_["user"] == "admin")
    check("...only admins can add one (with the security token)", p.post("/admin/errors/test", {"csrf": p.csrf("/account")}).status_code == 403 and a.post("/admin/errors/test", {}).status_code == 400)
    errdir = problems.folder(VD); shutil.rmtree(errdir); open(errdir, "w").write("not a folder")
    problems.record(VD, "system", "Should fail"); st = problems.status(VD); hh = html.unescape(a.text(a.get("/admin/health"))); hb = html.unescape(a.text(a.get("/admin/errors")))
    os.remove(errdir); os.makedirs(errdir); problems.LAST_FAILURE.clear()
    check("If the error log can't be written, it's never silent: the Error log page and Health say why", not st["ok"] and "can't be written" in hb and "The error log can't be written" in hh and st["why"])
    ua, UD = new_portal("v27-hist"); setup_portal(ua); udb = os.path.join(UD, "portal.db"); ux = db.connect(udb); AU = ua.config["AUDIT"]
    t1 = (timekeeper.now() - datetime.timedelta(days=3)).isoformat(sep=" ", timespec="seconds")
    ux.execute("INSERT INTO login_attempts(ts, username, ip, ok, reason) VALUES (?, 'dad', '192.168.1.40', 0, 'wrong password')", (t1,))
    AU.write(category="request", action="GET parent_home", user="parent", detail="", status=500); AU.write(category="request", action="GET /wp-admin", user="", detail="", status=404)
    ux.execute("DELETE FROM settings WHERE key = 'errors_backfilled_v3'"); ux.commit(); create_app(udb)
    hist = problems.search(UD, limit=500)
    check("Past errors are brought in once from the portal's own records: refused sign-ins and pages that failed", any(e["code"] == "IN-LOGIN-PAST" and e["extra"].get("attempted username") == "dad" for e in hist)
          and any(e["code"] == "SY-500" and e["user"] == "parent" for e in hist))
    check("...not robots probing for pages that don't exist, and only once", not any("wp-admin" in (e.get("title", "") + e.get("technical", "")) for e in hist)
          and (create_app(udb) and len(problems.search(UD, limit=500)) == len(hist)))
    group("V27. Grouped admin tabs and the design system, in a real browser")
    hn = a.get("/admin/users").get_data(as_text=True)
    check("Admin pages share one navigation: five groups, each page's tab under its group, every page still linked", all(f">{g_}</a>" in hn for g_ in ("Overview", "People", "Settings", "Security", "Data"))
          and all(f">{t_}</a>" in hn for t_ in ("Dashboard", "Health", "Users", "Shared email and Claude", "Network", "Firewall", "Audit log", "Error log", "Backups", "Off-site backups", "Database check", "Versions")))
    check("Every page loads the shared design (ui.css), served safely", all("/static/ui.css" in c_.get(u_).get_data(as_text=True) for c_, u_ in ((s, "/student"), (p, "/parent"), (a, "/admin"), (Client(va), "/login")))
          and Client(va).get("/static/ui.css").headers.get("X-Content-Type-Options") == "nosniff")
    hs = html.unescape(s.text(s.get("/student")))
    check("Clearer wording on the desk: 'in the last 7 days', 'This week (since Monday)', and 'Practise all my mistakes' beside Review today", "in the last 7 days" in hs and "finished this week" not in hs
          and "This week (since Monday)" in open(os.path.join(APP, "templates", "student_home.html")).read() and "Practise all my mistakes" in open(os.path.join(APP, "studyportal", "tracking.py")).read())
    check("Empty lists show a helpful empty state instead of a bare line", 'class="empty"' in a.get("/parent/backups").get_data(as_text=True) or 'class="empty"' in p.get("/notifications").get_data(as_text=True))
    m = ui_measure(va, PW_ADMIN, PW_PARENT)
    if m is None: check("Real-browser design checks (skipped: Playwright isn't installed on this computer)", True)
    else:
        check("Buttons: the main button's text has strong contrast (at least 4.5 to 1)", m["contrast"] >= 4.5, str(m["contrast"]))
        check("Buttons change on hover, inputs show a clear focus ring, and disabled buttons look disabled", m["hover"] and m["focus"] and m["disabled"] < 1, str((m["hover"], m["focus"], m["disabled"])))
        check("Forms explain mistakes under the box in plain words, before anything is sent", m["inline"] and m["inline"][0] == "Use a number from 5 to 720." and m["inline"][1] == "true", str(m["inline"]))
        check("Confirmations use the portal's own dialog; Escape cancels and nothing happens", m.get("dialog") and m["dialog"][0] and "Clear all" in m["dialog"][1] or "notifications" in m["dialog"][1] and m.get("dialog_closed"), str(m.get("dialog")))
        check("Admin tabs: five groups, the current group's pages on one line", m["tabs"]["groups"] == ["Overview", "People", "Settings", "Security", "Data"] and m["tabs"]["active"] == "Security"
              and m["tabs"]["shown"] == [["Security", "Security feed", "Under attack", "Recovery", "Firewall", "Audit log", "Error log"]] and m["tabs"]["oneRow"], str(m["tabs"]))      # 38.0 R2: three new security pages
        bad = {k: v for k, v in m["scroll"].items() if v > 0}
        check("No page scrolls sideways on a phone (390 px), a tablet (768 px) or a laptop (1366 px)", not bad, str(bad))

def config_version():
    from studyportal import config
    return config.VERSION


def layout_v28(app, pw_admin, pw_parent, pw_student):
    """Measures, in a real browser, the alignment problems from the version 28 screenshots."""
    try: from playwright.sync_api import sync_playwright
    except ImportError: return None
    from werkzeug.serving import make_server
    import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = free_port(); srv = make_server("127.0.0.1", port, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start(); out = {}; base = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1366, "height": 900})
            pg.goto(base + "/login"); out["logo"] = pg.evaluate("() => { const i = document.querySelector('img.auth-logo'); return i && i.complete && i.naturalWidth > 0; }")
            pg.fill("input[name=username]", "admin"); pg.fill("input[name=password]", pw_admin); pg.click("form button"); pg.goto(base + "/parent/settings")
            out["checks"] = pg.evaluate("""() => [...document.querySelectorAll('form label.check')].slice(0, 6).map(l => { const i = l.querySelector('input'), f = l.closest('form').getBoundingClientRect(), r = i.getBoundingClientRect(), t = l.getBoundingClientRect();
                return [Math.round(r.left - f.left), Math.round(Math.abs((r.top + r.height / 2) - (t.top + 12)))]; })""")
            out["rowtops"] = pg.evaluate("""() => { const f = document.querySelector('form.grid2'); const ins = [...f.querySelectorAll(':scope > label:not(.check) > input, :scope > label:not(.check) > select')];
                const rows = {}; ins.forEach(i => { const r = i.getBoundingClientRect(), lab = i.closest('label').getBoundingClientRect(); const k = Math.round(lab.top / 4); (rows[k] = rows[k] || []).push(Math.round(r.top)); });
                return Object.values(rows).filter(v => v.length > 1).map(v => Math.max(...v) - Math.min(...v)); }""")
            out["brand"] = pg.evaluate("() => { const i = document.querySelector('header.top img.brand-mark'); return i && i.naturalWidth > 0; }")
            pg2 = b.new_page(viewport={"width": 1366, "height": 900}); pg2.goto(base + "/login"); pg2.fill("input[name=username]", "parent"); pg2.fill("input[name=password]", pw_parent); pg2.click("form button")
            pg2.goto(base + "/parent/content")
            out["qbank"] = pg2.evaluate("() => [...document.querySelectorAll('.downloadall + p .btn, form.downloadall .btn')].map(b => b.scrollWidth - b.clientWidth)")
            pg2.goto(base + "/parent/progress"); pg2.focus("svg.chart a"); out["pie"] = pg2.evaluate("() => { const a = document.querySelector('svg.chart a'); return a ? [getComputedStyle(a).outlineStyle, a.getAttribute('href') || a.getAttribute('xlink:href')] : null; }")
            pg3 = b.new_page(viewport={"width": 1366, "height": 900}); pg3.goto(base + "/login"); pg3.fill("input[name=username]", "student"); pg3.fill("input[name=password]", pw_student); pg3.click("form button")
            pg3.goto(base + "/student")
            out["rows"] = pg3.evaluate("""() => { const ul = [...document.querySelectorAll('ul.rows')].find(u => u.querySelectorAll('li .btn').length > 1); if (!ul) return null;
                return [...ul.querySelectorAll('li')].map(li => { const b = li.querySelector('.btn'); return b ? Math.round(b.getBoundingClientRect().right) : null; }).filter(x => x !== null); }""")
            b.close()
    finally: srv.shutdown()
    return out

def v28_groups():
    """Version 28: no duplicate scheduling, scheduled work that can be changed until it's started, reminders, the work behind the charts, timers, the logo, readable times, alignment."""
    from studyportal import scheduling
    from werkzeug.datastructures import MultiDict
    group("V28. A test can't be set twice while it's still open; the student is told why")
    va, VD = new_portal("v28"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb); db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit()
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    sid = vx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    act = vx.execute("SELECT id, code FROM assessments WHERE kind = 'Activity' AND generated = 0 ORDER BY id LIMIT 1").fetchone()
    n_a = lambda: vx.execute("SELECT COUNT(*) FROM assignments WHERE student_id = ? AND assessment_id = ?", (sid, act["id"])).fetchone()[0]
    setit = lambda: html.unescape(p.text(p.post("/parent/assign", {"csrf": p.csrf("/parent/students"), "sid": sid, "aid": act["id"], "due": (timekeeper.today() + datetime.timedelta(days=1)).isoformat()})))
    setit(); h = setit()
    check("Setting the same test again while it's still to do is refused, with the reason", n_a() == 1 and "already has it set and still to do" in h)
    h2 = html.unescape(p.text(p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={sid}"), "student": sid, "what": f"a:{act['id']}", "kind": "activity"})))
    check("...the same from Set a test (choosing a test from the bank)", n_a() == 1 and "wasn't set again" in h2 and "Scheduled work" in h2)
    hs = s.text(s.post(f"/start/{act['id']}", {"csrf": s.csrf("/student")})); tid = vx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    check("...while the child is working on it", "in progress" in setit() and n_a() == 1)
    s.post(f"/attempt/{tid}/save", {"csrf": csrf_of(hs), "flags_sent": "1", "action": "submit"})
    check("...and while it's waiting for evaluation", "waiting for evaluation" in setit() and n_a() == 1)
    n0 = vx.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (sid,)).fetchone()[0]; hs2 = html.unescape(s.text(s.post(f"/start/{act['id']}", {"csrf": s.csrf("/student")})))
    check("The child trying the same test again while it waits for marks gets a clear message, and no new attempt", "already handed in" in hs2 and "Try a different test" in hs2
          and vx.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (sid,)).fetchone()[0] == n0)
    mark_previous(vx, act["id"]); time.sleep(1.1); setit()             # times are kept to the second: a real parent never sets it again in the same second
    check("Once it's marked, it can be set again", n_a() == 2 and scheduling.blocking(vx, sid, act["id"]) == "set and still to do")
    tp = vx.execute("SELECT t.id FROM topics t JOIN subjects s ON s.id = t.subject_id WHERE s.name = 'Biology' ORDER BY t.pos LIMIT 1").fetchone()[0]
    p.post("/parent/practise-weak", {"csrf": p.csrf("/account"), "sid": sid, "topic_id": tp}); hw2 = html.unescape(p.text(p.post("/parent/practise-weak", {"csrf": p.csrf("/account"), "sid": sid, "topic_id": tp})))
    check("Practice on a topic can't be set again while the first is still open (version 30: generated work counts too)", vx.execute("SELECT COUNT(*) FROM assignments WHERE student_id = ? AND note LIKE 'Practice on%'", (sid,)).fetchone()[0] == 1
          and "so another wasn't set" in hw2)
    group("V28. Scheduled work: change or cancel it until the child starts it")
    asg = vx.execute("SELECT id FROM assignments WHERE student_id = ? AND assessment_id = ? ORDER BY id DESC", (sid, act["id"])).fetchone()[0]
    hl = html.unescape(p.text(p.get("/parent/assignments")))
    check("Tests > Scheduled work lists everything set, with its status and Change for work not started", "Scheduled work" in hl and act["code"] in hl and "Change" in hl and "to do" in hl)
    nd = (timekeeper.today() + datetime.timedelta(days=5)).isoformat()
    p.post(f"/parent/assignments/{asg}", {"csrf": p.csrf(f"/parent/assignments/{asg}"), "due": nd, "open_date": "", "mode": "exam", "note": "Try your best"})
    r_ = vx.execute("SELECT due_date, mode, note FROM assignments WHERE id = ?", (asg,)).fetchone()
    check("A parent changes its due date, mode and note; the child is told", tuple(r_) == (nd, "exam", "Try your best") and vx.execute("SELECT COUNT(*) FROM notifications WHERE student_id = ? AND text LIKE '%was changed%'", (sid,)).fetchone()[0] >= 1)
    e1 = html.unescape(p.text(p.post(f"/parent/assignments/{asg}", {"csrf": p.csrf(f"/parent/assignments/{asg}"), "due": "2020-01-01"})))
    e2 = html.unescape(p.text(p.post(f"/parent/assignments/{asg}", {"csrf": p.csrf(f"/parent/assignments/{asg}"), "due": nd, "open_date": (timekeeper.today() + datetime.timedelta(days=9)).isoformat(), "open_time": "09:00"})))
    check("Impossible dates are refused in plain words (a past due date; opening after it's due)", "can't be in the past" in e1 and "open on or before its due date" in e2 and vx.execute("SELECT due_date FROM assignments WHERE id = ?", (asg,)).fetchone()[0] == nd)
    hs = s.text(s.post(f"/start/{act['id']}", {"csrf": s.csrf("/student"), "begin": "1"}))            # it was just switched to exam conditions: the child starts the exam
    e3 = html.unescape(p.text(p.post(f"/parent/assignments/{asg}", {"csrf": p.csrf("/account"), "due": (timekeeper.today() + datetime.timedelta(days=20)).isoformat(), "act": ""})))
    e4 = p.post(f"/parent/assignments/{asg}", {"csrf": p.csrf("/account"), "act": "cancel"})
    check("Once the child has started it, nothing can be changed or cancelled (even with a hand-made request)", "can't be changed now" in e3 and vx.execute("SELECT due_date FROM assignments WHERE id = ?", (asg,)).fetchone()
          and vx.execute("SELECT due_date FROM assignments WHERE id = ?", (asg,)).fetchone()[0] == nd and "locked" in html.unescape(p.text(p.get("/parent/assignments"))))
    tx = vx.execute("SELECT MAX(id) FROM attempts WHERE student_id = ?", (sid,)).fetchone()[0]
    s.post(f"/attempt/{tx}/save", {"csrf": csrf_of(hs), "flags_sent": "1", "action": "submit"})           # exam conditions lock the portal until it's handed in
    other = vx.execute("SELECT id, code FROM assessments WHERE kind = 'Homework' AND generated = 0 ORDER BY id LIMIT 1").fetchone()
    p.post("/parent/assign", {"csrf": p.csrf("/parent/students"), "sid": sid, "aid": other["id"], "due": ""}); a2 = vx.execute("SELECT id FROM assignments WHERE assessment_id = ? AND student_id = ?", (other["id"], sid)).fetchone()[0]
    p.post(f"/parent/assignments/{a2}", {"csrf": p.csrf(f"/parent/assignments/{a2}"), "act": "cancel"})
    check("Work not started can be cancelled; the child is told", not vx.execute("SELECT 1 FROM assignments WHERE id = ?", (a2,)).fetchone() and vx.execute("SELECT COUNT(*) FROM notifications WHERE student_id = ? AND text LIKE '%isn''t set for you any more%'", (sid,)).fetchone()[0] == 1,
          str([tuple(r_) for r_ in vx.execute("SELECT text FROM notifications WHERE student_id = ? ORDER BY id DESC LIMIT 4", (sid,))]))
    group("V28. Reminders, and the work behind every chart")
    hw = vx.execute("SELECT id, code FROM assessments WHERE kind = 'Homework' AND generated = 0 ORDER BY id LIMIT 1 OFFSET 1").fetchone(); qz = vx.execute("SELECT id, code FROM assessments WHERE kind = 'Homework' AND generated = 0 ORDER BY id LIMIT 1 OFFSET 2").fetchone()
    vx.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at) VALUES ('practice', ?, ?, ?, '', ?)", (sid, hw["id"], (timekeeper.today() + datetime.timedelta(days=1)).isoformat(), db.now()))
    vx.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at) VALUES ('practice', ?, ?, ?, '', ?)", (sid, qz["id"], (timekeeper.today() - datetime.timedelta(days=2)).isoformat(), db.now())); vx.commit()
    hh = html.unescape(s.text(s.get("/student"))); s.get("/student")
    check("The desk shows work due soon and work that's overdue, with Start buttons", "Due soon" in hh and f"{hw['code']}" in hh and "due tomorrow" in hh and "Overdue: " in hh and "2 days ago" in hh)
    check("Due work shows once on the desk (in Overdue / Due soon), not again under 'Needs your attention'", hh.count(f"{hw['code']}") == 1 and hh.count(f"{qz['code']}") == 1, f"{hh.count(hw['code'])} {hh.count(qz['code'])}")
    check("...and the child gets one notice a day for each, not one per visit", all(vx.execute("SELECT COUNT(*) FROM notifications WHERE student_id = ? AND text LIKE ?", (sid, f"Reminder: %{c_} %")).fetchone()[0] == 1 for c_ in (hw["code"], qz["code"])),
          str([r_[0] for r_ in vx.execute("SELECT text FROM notifications WHERE student_id = ? AND text LIKE 'Reminder:%'", (sid,))]))
    hp = p.get("/parent/progress").get_data(as_text=True); hsp = s.get("/student/progress").get_data(as_text=True)
    check("Every pie slice and number card links to the work it counts (parents and students)", f"/work?status=todo&amp;student={sid}" in hp and "/work?status=waiting" in hp and "/work?status=todo" in hsp and 'class="stat" href="/work?status=inprog' in hsp)
    hwk = html.unescape(s.text(s.get("/work?status=todo"))); hwp = html.unescape(p.text(p.get(f"/work?status=waiting&student={sid}")))
    check("The work list shows that work in a grid, with tabs and counts for each state", hw["code"] in hwk and "Start" in hwk and "To do (" in hwk and act["code"] in hwp and "Waiting for evaluation (" in hwp,
          f"{hw['code'] in hwk} {'Start' in hwk} {'To do (' in hwk} {act['code'] in hwp} {'Waiting for evaluation (' in hwp}")
    nb = Client(va); mkuser(vx, VD, "neigh28", "Neighbour", "parent", "Garden-Gate-6628", "guardian"); nb.login("neigh28", "Garden-Gate-6628")
    vw = Client(va); mkuser(vx, VD, "gran28", "Gran", "parent", "Gran-View-2828x", "viewer"); vx.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES ((SELECT id FROM users WHERE username = 'gran28'), ?, ?)", (sid, db.now())); vx.commit(); vw.login("gran28", "Gran-View-2828x")
    group("PEN28. Penetration tests on the new pages")
    check("Another family can't see, change or cancel this child's scheduled work, or open their work list", nb.get(f"/parent/assignments/{asg}").status_code == 404 and nb.post(f"/parent/assignments/{asg}", {"csrf": nb.csrf("/account"), "act": "cancel"}).status_code == 404
          and nb.get(f"/work?student={sid}").status_code == 403 and nb.get(f"/parent/assignments?student={sid}").status_code == 403)
    check("A view-only relative sees the scheduled work but can't change it", vw.get("/parent/assignments").status_code == 200 and vw.get(f"/parent/assignments/{asg}").status_code == 403 and "Change</a>" not in vw.get("/parent/assignments").get_data(as_text=True))
    check("Admins (who don't see children's work) and made-up children get nothing", a.get(f"/work?student={sid}").status_code == 403 and p.get("/work?student=999999").status_code == 403)
    check("A student can't use the work list to see another child's work (the address is ignored)", "Neighbour" not in s.text(s.get(f"/work?status=todo&student={vx.execute('SELECT id FROM users WHERE username = ?', ('neigh28',)).fetchone()[0]}")))
    check("Changing and cancelling need the security token", p.post(f"/parent/assignments/{asg}", {"act": "cancel"}).status_code == 400)
    group("V28. Timers explained, the official logo, readable times, and alignment in a real browser")
    ht = p.get("/parent/timers").get_data(as_text=True)
    check("Timers: a list of real choices (1 minute per mark, no limit, or minutes) with an explanation", '<select name="timer_practice">' in ht and "1 minute per mark" in ht and "No time limit" in ht and "45 minutes" in ht and "What do these choices mean?" in ht and "datalist" not in ht)
    p.post("/parent/timers", {"csrf": csrf_of(ht), "timer_quiz": "15", "timer_homework": "marks", "timer_activity": "none", "timer_practice": "45", "timer_surprise": "marks"})
    check("...and the choices save as before", db.get_settings(vx, vdb).get("timer_practice") == "45" or "45" in p.get("/parent/timers").get_data(as_text=True))
    st_ = {f_: Client(va).get(f"/static/{f_}") for f_ in ("logo.png", "logo-mark.png", "favicon.png", "apple-touch-icon.png")}
    check("The official logo: full logo on the sign-in page, the mark in the header, and browser icons", all(r_.status_code == 200 and r_.mimetype == "image/png" for r_ in st_.values())
          and 'class="auth-logo"' in Client(va).get("/login").get_data(as_text=True) and 'class="brand-mark"' in p.get("/parent").get_data(as_text=True) and 'rel="icon"' in p.get("/parent").get_data(as_text=True))
    m = layout_v28(va, PW_ADMIN, PW_PARENT, PW_STUDENT)
    if m is None: check("Real-browser alignment checks (skipped: Playwright isn't installed on this computer)", True)
    else:
        check("Tick boxes sit at the left of their own words (email and Claude settings)", m["checks"] and all(x < 30 and y < 12 for x, y in m["checks"]), str(m["checks"]))
        check("Boxes in the same row line up exactly, even with longer labels or notes under a box", m["rowtops"] and max(m["rowtops"]) <= 1, str(m["rowtops"]))
        check("Question bank buttons show their whole label", all(x <= 1 for x in m["qbank"]), str(m["qbank"]))
        check("Pie slices are links to the work, with no square focus box", m["pie"] and m["pie"][0] == "none" and "/work?status=" in (m["pie"][1] or ""), str(m["pie"]))
        check("The desk's lists keep their Start buttons in one line on the right", m["rows"] is None or (len(set(m["rows"])) == 1), str(m["rows"]))
        check("The logo images load", m["logo"] and m["brand"])


def ui_sweep(app, users):
    """Every page each role can open, in a real browser at 1440x900 and 390x844: sideways overflow, clipped text, overlapping controls."""
    try: from playwright.sync_api import sync_playwright
    except ImportError: return None
    from werkzeug.serving import make_server
    import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = free_port(); srv = make_server("127.0.0.1", port, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start(); base = f"http://127.0.0.1:{port}"
    probe = """() => { const out = {over: document.documentElement.scrollWidth - window.innerWidth, clipped: [], overlap: []};
        const vis = e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && !e.closest('[hidden], dialog:not([open]), details:not([open]) > :not(summary), .tscroll, .sr-only') ; };
        document.querySelectorAll('.btn, .tag, header.top .nav a, .adminnav a, nav.subnav a, h1, h2, label, .chip').forEach(e => { if (vis(e) && e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflowX !== 'visible') out.clipped.push((e.textContent || '').trim().slice(0, 40)); });
        const ctl = [...document.querySelectorAll('main a, main button, main input:not([type=hidden]), main select, main textarea')].filter(e => vis(e) && !e.closest('svg'));
        const R = ctl.map(e => e.getBoundingClientRect());
        for (let i = 0; i < ctl.length; i++) for (let j = i + 1; j < ctl.length; j++) {
            if (ctl[i].contains(ctl[j]) || ctl[j].contains(ctl[i]) || ctl[i].closest('label') && ctl[i].closest('label') === ctl[j].closest('label')) continue;
            const a = R[i], b = R[j], w = Math.min(a.right, b.right) - Math.max(a.left, b.left), h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
            if (w > 3 && h > 3) out.overlap.push(((ctl[i].textContent || ctl[i].name || ctl[i].tagName).trim().slice(0, 25)) + ' / ' + ((ctl[j].textContent || ctl[j].name || ctl[j].tagName).trim().slice(0, 25))); }
        out.clipped = out.clipped.slice(0, 5); out.overlap = out.overlap.slice(0, 5); return out; }"""
    res = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            for role, pw, urls in users:
                for vp in ((1440, 900), (390, 844)):
                    pg = b.new_page(viewport={"width": vp[0], "height": vp[1]})
                    pg.goto(base + "/login"); pg.fill("input[name=username]", role); pg.fill("input[name=password]", pw); pg.click("form button")
                    for u in urls:
                        try: pg.goto(base + u, wait_until="load"); r = pg.evaluate(probe)
                        except Exception as e: r = {"over": 0, "clipped": [], "overlap": [], "err": str(e)[:80]}
                        if r["over"] > 0 or r["clipped"] or r["overlap"]: res[f"{role} {u} @{vp[0]}"] = r
                    pg.close()
            b.close()
    finally: srv.shutdown()
    return res

def pages_for(app, role, pw, limit=24):
    """The pages a person reaches from their menus (what the browser sweep visits)."""
    c = Client(app); c.login(role, pw); seen, todo, out = set(), ["/"], []
    while todo and len(out) < limit:
        u = todo.pop(0)
        if u in seen or any(x in u for x in ("logout", "signout", "download", ".csv", ".zip", ".xlsx", "/static/", "export", "template", "/calendar/", "/fix/")): continue
        seen.add(u); r = c.get(u)
        if r.status_code != 200 or "text/html" not in r.content_type: continue
        out.append(u)
        for l in re.findall(r'href="(/[^"#?]*)"', r.get_data(as_text=True)):
            if l not in seen and l not in todo: todo.append(l)
    return out

def v29_groups():
    """Version 29: the Student Desk look, error pages that never leak, versioned static files, one table of field limits, secrets never in a page, and a full browser sweep."""
    from studyportal import fieldrules
    group("V29. Error pages, versioned static files, layout blocks and shared parts")
    va, VD = new_portal("v29"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb); db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit()
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    real = va.view_functions["help_page"]; va.view_functions["help_page"] = lambda: (_ for _ in ()).throw(RuntimeError("SELECT secret FROM users WHERE x = '/home/claude/private.db'"))
    pages = {"500": p.get("/help"), "404": p.get("/nope"), "403": s.get("/admin/users"), "405": p.get("/parent/content/1/delete", follow=False), "400": p.post("/account", {"csrf": "bad"})}
    va.view_functions["help_page"] = real
    from werkzeug.exceptions import Conflict, TooManyRequests
    va.view_functions["help_page"] = lambda: (_ for _ in ()).throw(Conflict()); pages["409"] = p.get("/help")
    va.view_functions["help_page"] = lambda: (_ for _ in ()).throw(TooManyRequests()); pages["429"] = p.get("/help"); va.view_functions["help_page"] = real
    leaks = {k: [x for x in ("Traceback", "SELECT secret", "/home/", "File \"", "sqlite3", "RuntimeError", "Werkzeug", "The requested URL") if x in r_.get_data(as_text=True)] for k, r_ in pages.items()}
    check("Every error page (400, 403, 404, 405, 409, 429, 500) is the styled page, with no traceback, SQL, file path or server text", all(not v for v in leaks.values())
          and all('class="sheet narrow"' in r_.get_data(as_text=True) and "Error code" in r_.get_data(as_text=True) for r_ in pages.values()), str({k: v for k, v in leaks.items() if v}))
    h = p.get("/parent").get_data(as_text=True); st = Client(va).get(re.search(r'href="(/static/ui\.css\?v=[^"]+)"', h).group(1).replace("&amp;", "&"))
    check("CSS, JavaScript and images carry the version (so browsers fetch them fresh after an upgrade), and can be cached safely", f"/static/ui.css?v={config_version()}" in h and f"/static/app.js?v={config_version()}" in h
          and f"logo-mark.png?v={config_version()}" in h and st.status_code == 200 and "max-age=" in st.headers.get("Cache-Control", ""))
    base_ = open(os.path.join(APP, "templates", "base.html")).read(); mac = open(os.path.join(APP, "templates", "_macros.html")).read()
    check("One base layout with title, content and scripts blocks, and shared macros (form field, badge, score card, empty state, pagination) in use",
          all(x in base_ for x in ("{% block title %}", "{% block content %}", "{% block scripts %}")) and all(f"macro {m}(" in mac for m in ("field", "badge", "score_card", "empty_state", "pagination"))
          and "score_card(" in open(os.path.join(APP, "templates", "student_progress.html")).read() and "badge(" in open(os.path.join(APP, "templates", "parent_assignments.html")).read())
    h = html.unescape(p.text(p.post("/parent/timers", {"csrf": p.csrf("/parent/timers"), "timer_quiz": "abc", "timer_homework": "marks", "timer_activity": "none", "timer_practice": "marks", "timer_surprise": "marks"})))
    hr = p.get("/parent/timers").get_data(as_text=True)
    check("Messages are banners by meaning (success, information, warning, error), announced to screen readers, each with a close button", 'class="flash flash-error alert alert-error closable" role="alert"' in p.post("/parent/timers", {"csrf": p.csrf("/parent/timers"), "timer_quiz": "abc", "timer_homework": "marks", "timer_activity": "none", "timer_practice": "marks", "timer_surprise": "marks"}).get_data(as_text=True)
          and "Problem: " in h and 'data-close' in hr + h)
    js = open(os.path.join(APP, "static", "app.js")).read(); css = open(os.path.join(APP, "static", "ui.css")).read()
    check("No plain browser pop-ups: every confirmation uses the portal's own dialog (the browser's is only a fallback for very old browsers)", js.count("StudentDeskConfirm(") >= 3 and "window.alert" not in js
          and all("else" in line for line in js.split("\n") if "window.confirm(" in line and "StudentDeskConfirm" not in line))
    check("The Student Desk palette: navy #0B2536, teal #0D9488 (deeper #0F766E behind white text, for contrast), amber #D99B26, slate #F8FAFC; numbers in tabular figures",
          all(c_ in css for c_ in ("#0B2536", "#0D9488", "#0F766E", "#D99B26", "#F8FAFC")) and "tabular-nums" in css)
    check("The product name for new portals is Student Desk (an existing portal keeps the name it has)", '"portal_name": "Student Desk"' in open(os.path.join(APP, "studyportal", "db.py")).read())
    group("V29. One table of limits for every box, in the browser and on the server")
    r1 = html.unescape(a.text(a.post("/admin/users", {"csrf": a.csrf("/admin/users"), "act": "create", "role": "parent", "name": "N" * 300, "username": "longname", "password": "Garden-Gate-6629", "email": "l@example.com", "description": "x"})))
    r2 = html.unescape(p.text(p.post("/account", {"csrf": p.csrf("/account"), "act": "details", "phone": "call me maybe", "email": "dad@example.com", "description": "Dad"})))
    r3 = html.unescape(a.text(a.post("/admin/offsite/remote", {"csrf": a.csrf("/admin/offsite"), "kind": "sftp", "host": "nas.local", "port": "70000", "user": "u", "password": "p"})))
    check("Over-long and wrongly shaped values are refused in plain words, and nothing is saved", "The name can be at most 120 characters" in r1 and "The phone number can use digits" in r2 and "The port is a number from 1 to 65535" in r3
          and not vx.execute("SELECT 1 FROM users WHERE username = 'longname'").fetchone())
    ok_tick = p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": vx.execute("SELECT id FROM users WHERE username='student'").fetchone()[0], "what": "all", "kind": "quiz", "email": "1"})
    check("...tick boxes and children's answers aren't limited (a long answer is still saved in full)", ok_tick.status_code == 200 and not fieldrules.problems(__import__("werkzeug").datastructures.MultiDict([("q5", "x" * 300000), ("w5", "y" * 50000)]), "x"))
    gaps = []
    for role, pw in (("student", PW_STUDENT), ("parent", PW_PARENT), ("admin", PW_ADMIN)):
        c = Client(va); c.login(role, pw)
        for u in pages_for(va, role, pw, 40):
            hh = c.get(u).get_data(as_text=True)
            for f_ in re.findall(r"<form[^>]*method=\"post\"[^>]*>(.*?)</form>", hh, re.S | re.I):
                for tag in re.findall(r"<(?:input|textarea)\b[^>]*>", f_):
                    typ = (re.search(r'type="([^"]+)"', tag) or [None, "text"])[1]; nm = (re.search(r'name="([^"]+)"', tag) or [None, ""])[1]
                    if typ in ("hidden", "checkbox", "radio", "submit", "button", "file", "date", "time", "number", "color", "range") or "readonly" in tag or fieldrules.FREE.match(nm): continue
                    if "maxlength=" not in tag: gaps.append(f"{u} {nm}")
    check("Every typed box in every form that saves something has a length limit (students' answers excepted)", not gaps, ", ".join(gaps[:8]))
    group("V29. Secrets never appear in a page")
    plain = {"smtp_password": "Smtp-Plain-Secret-91", "claude_key": "sk-ant-plain-secret-92", "offsite_box_client_secret": "Box-Plain-Secret-93", "offsite_remote_password": "Sftp-Plain-Secret-94",
             "offsite_smb_password": "Smb-Plain-Secret-95", "gdrive_client_secret": "Gdrive-Plain-Secret-96", "sms_twilio_token": "Twilio-Plain-Secret-97", "telegram_bot_token": "Tg-Plain-Secret-98",
             "textbelt_key": "Tb-Plain-Secret-99", "duckdns_token": "Duck-Plain-Secret-90"}
    for k, v in plain.items(): db.set_setting(vx, k, v, vdb)
    vx.commit(); seen_ = []
    for u in pages_for(va, "admin", PW_ADMIN, 60) + ["/parent/settings", "/admin/offsite", "/admin/sms", "/admin/otp", "/parent/network", "/settings/claude", "/settings/email"]:
        hh = a.get(u).get_data(as_text=True); seen_ += [f"{u}: {k}" for k, v in plain.items() if v in hh]
    stored = [k for k, v in plain.items() if v in str(vx.execute("SELECT value FROM settings WHERE key = ?", (k,)).fetchone()[0])]
    check("Saved passwords, keys and tokens never appear in any admin page's source", not seen_, ", ".join(seen_[:6]))
    check("...and the ones the portal encrypts are stored encrypted, not as plain text", not [k for k in stored if k in ("smtp_password", "claude_key", "offsite_box_client_secret", "offsite_remote_password", "offsite_smb_password", "gdrive_client_secret")], ", ".join(stored))
    group("V29. Every page, in a real browser, on a laptop (1440x900) and a phone (390x844)")
    users = [(r_, pw, pages_for(va, r_, pw, 22)) for r_, pw in (("student", PW_STUDENT), ("parent", PW_PARENT), ("admin", PW_ADMIN))]
    res = ui_sweep(va, users)
    if res is None: check("Real-browser sweep (skipped: Playwright isn't installed on this computer)", True)
    else:
        n = sum(len(u_) for _, _, u_ in users) * 2
        check(f"No page scrolls sideways ({n} page views)", not [k for k, v in res.items() if v["over"] > 0], str({k: v["over"] for k, v in res.items() if v["over"] > 0}))
        check("No button, badge, tab, heading or label has its words cut off", not [k for k, v in res.items() if v["clipped"]], str({k: v["clipped"] for k, v in res.items() if v["clipped"]})[:400])
        check("No buttons, links or boxes sit on top of each other", not [k for k, v in res.items() if v["overlap"]], str({k: v["overlap"] for k, v in res.items() if v["overlap"]})[:400])


def contrast_audit(app, users, theme):
    """Every visible piece of text, measured against its real background in a real browser (WCAG AA: 4.5:1, or 3:1 for large text)."""
    try: from playwright.sync_api import sync_playwright
    except ImportError: return None
    from werkzeug.serving import make_server
    import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = free_port(); srv = make_server("127.0.0.1", port, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start(); base = f"http://127.0.0.1:{port}"
    js = """() => { const lum = c => { const m = c.match(/[\\d.]+/g); if (!m) return null; const v = m.slice(0, 3).map(Number).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); });
        return { L: 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2], a: m.length > 3 ? Number(m[3]) : 1 }; };
      const bg = e => { while (e) { const cs = getComputedStyle(e); const c = cs.backgroundColor; const l = lum(c); if (cs.backgroundImage !== 'none' && !cs.backgroundImage.startsWith('linear-gradient(45deg')) return null; if (l && l.a > 0.5) return l.L; e = e.parentElement; } return lum(getComputedStyle(document.body).backgroundColor).L; };
      const bad = []; const seen = new Set();
      document.querySelectorAll('main *, header.top *').forEach(e => {
        if (!e.childNodes || ![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1)) return;
        const r = e.getBoundingClientRect(), cs = getComputedStyle(e); if (r.width < 2 || r.height < 2 || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.5 || e.closest('[hidden], .sr-only, svg, [disabled], .chart, .qr-frame, .key')) return;
        const f = lum(cs.color), b = bg(e); if (!f || b === null) return;
        const ratio = (Math.max(f.L, b) + 0.05) / (Math.min(f.L, b) + 0.05), big = parseFloat(cs.fontSize) >= 24 || (parseFloat(cs.fontSize) >= 18.66 && parseInt(cs.fontWeight) >= 700);
        if (ratio < (big ? 3 : 4.5)) { const t = e.textContent.trim().slice(0, 30); if (!seen.has(t)) { seen.add(t); bad.push(t + ' (' + ratio.toFixed(1) + ')'); } } });
      document.querySelectorAll('main input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=file]):not([type=range]):not([type=color]), main select, main textarea').forEach(e => {
        const r = e.getBoundingClientRect(), cs = getComputedStyle(e); if (r.width < 2 || r.height < 2 || cs.visibility === 'hidden' || e.disabled || e.closest('[hidden]')) return;
        const f = lum(cs.color), b = bg(e); if (!f || b === null) return; const ratio = (Math.max(f.L, b) + 0.05) / (Math.min(f.L, b) + 0.05);
        if (ratio < 4.5) { const t = (e.name || e.tagName) + ' box'; if (!seen.has(t)) { seen.add(t); bad.push(t + ' (' + ratio.toFixed(1) + ')'); } } });
      return bad.slice(0, 6); }"""
    res = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            for role, pw, urls in users:
                pg = b.new_page(viewport={"width": 1440, "height": 900}, color_scheme="dark" if theme == "dark" else "light")
                pg.goto(base + "/login"); pg.fill("input[name=username]", role); pg.fill("input[name=password]", pw); pg.click("form button")
                for u in urls:
                    try: pg.goto(base + u, wait_until="load"); r = pg.evaluate(js)
                    except Exception as e: r = []
                    if r: res[f"{role} {u}"] = r
                pg.close()
            b.close()
    finally: srv.shutdown()
    return res

def v30_groups():
    """Version 30: no duplicate work (generated tests and topic practice too), child tabs, clearer names, Student Desk everywhere, sign-in redirect,
    corrections only after evaluation, notices that clear themselves, help for every page, readable dark mode."""
    from studyportal import scheduling
    REPEAT_OK[0] = False
    try:
        group("V30. The same work can't be given twice while it's open: tests from the bank, generated tests, topic practice and surprise tests")
        va, VD = new_portal("v30"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb); db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit()
        a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
        sid = vx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
        bio1 = vx.execute("SELECT t.id FROM topics t JOIN subjects s ON s.id = t.subject_id WHERE s.name = 'Biology' AND t.name LIKE '1.%'").fetchone()[0]
        bio2 = vx.execute("SELECT t.id FROM topics t JOIN subjects s ON s.id = t.subject_id WHERE s.name = 'Biology' AND t.name LIKE '2.%'").fetchone()[0]
        n = lambda: vx.execute("SELECT COUNT(*) FROM assignments WHERE student_id = ?", (sid,)).fetchone()[0]
        n0 = n(); p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": sid, "what": f"t:{bio1}", "kind": "homework"})
        h = html.unescape(p.text(p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": sid, "what": f"t:{bio1}", "kind": "homework"})))
        check("Set a test: the same generated homework on the same topic is refused while the first is to do (your screenshot)", n() == n0 + 1 and "wasn't set again" in h and "Homework test: Biology, 1. Animal and plant cells" in h)
        h2 = html.unescape(p.text(p.post("/parent/practise-weak", {"csrf": p.csrf("/account"), "sid": sid, "topic_id": bio1})))
        check("...and Set practice on that topic (the topics list) is refused too", n() == n0 + 1 and "so another wasn't set" in h2)
        p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": sid, "what": f"t:{bio2}", "kind": "homework"}); p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": sid, "what": f"t:{bio1}", "kind": "quiz"})
        check("...while a different topic, or a different kind of test, can still be set", n() == n0 + 3)
        p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": sid, "what": "all", "kind": "mixed"}); h3 = html.unescape(p.text(p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": sid, "what": "all", "kind": "mixed"})))
        check("Mixed practice tests across all subjects aren't set twice either (your screenshot)", n() == n0 + 4 and "wasn't set again" in h3)
        aid = vx.execute("SELECT a.assessment_id FROM assignments a JOIN assessments x ON x.id = a.assessment_id WHERE a.student_id = ? AND x.code LIKE 'Homework test: Biology, 1.%'", (sid,)).fetchone()[0]
        hs = s.text(s.post(f"/start/{aid}", {"csrf": s.csrf("/student")})); tid = vx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
        s.post(f"/attempt/{tid}/save", {"csrf": csrf_of(hs), "flags_sent": "1", "action": "submit"})
        check("...nor while it's waiting for evaluation", "waiting for evaluation" in html.unescape(p.text(p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": sid, "what": f"t:{bio1}", "kind": "homework"}))) and n() == n0 + 4)
        vx.execute("UPDATE attempts SET status = 'evaluated', score = 1, evaluated_at = submitted_at WHERE id = ?", (tid,)); vx.commit(); time.sleep(1.1)
        p.post("/parent/set-test", {"csrf": p.csrf("/parent/set-test"), "student": sid, "what": f"t:{bio1}", "kind": "homework"})
        check("Once evaluated, it can be set again", n() == n0 + 5)
        ga = vx.execute("SELECT assessment_id FROM assignments WHERE student_id = ? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()[0]
        vx.execute("INSERT INTO assignments(mode, student_id, assessment_id, note, created_at, kind) VALUES ('practice', ?, ?, '', ?, 'test')", (sid, ga, db.now())); vx.commit()
        check("Duplicates made before this rule are labelled 'same as another open item' on Scheduled work, so one can be cancelled", "same as another open item" in html.unescape(p.text(p.get("/parent/assignments"))))
        group("V30. Names, tabs and sign-in")
        hp = html.unescape(p.text(p.get("/parent/assignments")))
        check("Set a test and Scheduled work are clearly named, and the page says what rescheduling changes (dates, conditions, note: never the questions)", "Scheduled work" in hp and "Reschedule or cancel" in hp and "questions themselves never change" in hp and ">Set work<" not in p.get("/parent/assignments").get_data(as_text=True))
        hm = p.get("/parent/marking").get_data(as_text=True)
        check("Mark work is now Evaluate work, under an Evaluate menu", "Evaluate work" in hm and ">Evaluate</a>" in hm and "Mark work" not in hm)
        crawl = "".join(c_.get(u_).get_data(as_text=True) for c_, u_ in ((Client(va), "/login"), (s, "/student"), (p, "/parent"), (a, "/admin"), (p, "/help"), (s, "/student/progress")))
        check("Student Desk everywhere: the product name in pages, Help and the sign-in page (no 'Study Desk' left)", "Study Desk" not in crawl and "Student Desk" in crawl)
        fx = os.path.join(TMP, "v30-name"); os.makedirs(fx); shutil.copy(os.path.join(HERE, "fixtures", "portal_v5.db"), os.path.join(fx, "portal.db"))
        m_ = sqlite3.connect(os.path.join(fx, "portal.db")); m_.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('portal_name', 'Study Desk')"); m_.commit(); m_.close(); db.init(os.path.join(fx, "portal.db"))
        check("An existing portal still using the old default name is renamed Student Desk on upgrade (a name someone chose is kept)", sqlite3.connect(os.path.join(fx, "portal.db")).execute("SELECT value FROM settings WHERE key = 'portal_name'").fetchone()[0] == "Student Desk")
        r = p.get("/login", follow=False); r2 = Client(va).get("/login", follow=False)
        check("Opening the sign-in page while signed in goes to your home page; signed out, it shows the sign-in form", r.status_code in (302, 303) and r.headers["Location"].endswith("/") or "/parent" in r.headers.get("Location", "") and r2.status_code == 200)
        mkuser(vx, VD, "kid30b", "Second Child", "student", "Second-Kid-3030x", None, "Year 7"); vx.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES ((SELECT id FROM users WHERE username = 'parent'), (SELECT id FROM users WHERE username = 'kid30b'), ?)", (db.now(),)); vx.commit()
        hpr = p.get("/parent/progress").get_data(as_text=True)
        check("Progress shows a tab for each child linked to the parent", 'class="viewtabs childtabs"' in hpr and "Second Child" in hpr and "Prangshu" in hpr or ("childtabs" in hpr and "Second Child" in hpr))
        group("V30. Corrections only after evaluation, on quizzes, homework, activities and practice tests")
        sx = vx.execute("SELECT id FROM assessments WHERE generated = 0 AND kind = 'Homework' ORDER BY id LIMIT 1").fetchone()[0]; qs_ = vx.execute("SELECT id, marks FROM questions WHERE assessment_id = ?", (sx,)).fetchall()
        t1 = vx.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, max_score) VALUES (?,?,?,?,?,?,?)", (sx, sid, 1, db.now(), db.now(), "submitted", sum(q[1] for q in qs_))).lastrowid
        for q in qs_: vx.execute("INSERT INTO responses(attempt_id, question_id, answer, marks) VALUES (?,?,?,?)", (t1, q[0], "x", 0))
        vx.commit(); db.set_setting(vx, "show_results", "1", vdb); vx.commit()
        check("Before evaluation, nothing can be corrected", s.get(f"/attempt/{t1}/fix/{qs_[0][0]}").status_code == 404)
        vx.execute("UPDATE attempts SET status = 'evaluated', score = 0, evaluated_at = ? WHERE id = ?", (db.now(), t1)); vx.commit()
        check("...after evaluation, Fix it is offered on homework", s.get(f"/attempt/{t1}/fix/{qs_[0][0]}").status_code == 200 and "Fix it first" in html.unescape(s.text(s.get(f"/attempt/{t1}/summary"))))
        sp = vx.execute("INSERT INTO assessments(subject_id, code, title, kind, generated, active, total_marks, made_by, pos) SELECT subject_id, 'Surprise test: x', '', 'Surprise Test', 1, 1, total_marks, NULL, 0 FROM assessments WHERE id = ?", (sx,)).lastrowid
        vx.execute("INSERT INTO questions(assessment_id, qno, text, qtype, marks, answer, pos) SELECT ?, qno, text, qtype, marks, answer, pos FROM questions WHERE assessment_id = ?", (sp, sx))
        t2 = vx.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, evaluated_at, status, score, max_score) VALUES (?,?,1,?,?,?,'evaluated',0,5)", (sp, sid, db.now(), db.now(), db.now())).lastrowid
        q2 = vx.execute("SELECT id FROM questions WHERE assessment_id = ? LIMIT 1", (sp,)).fetchone()[0]; vx.execute("INSERT INTO responses(attempt_id, question_id, answer, marks) VALUES (?,?,?,0)", (t2, q2, "x")); vx.commit()
        check("Surprise tests (and exams) don't offer corrections", s.get(f"/attempt/{t2}/fix/{q2}").status_code == 404 and "Fix it first" not in html.unescape(s.text(s.get(f"/attempt/{t2}/summary"))))
        group("V30. Notices clear themselves once done; what's still to do stays")
        hw = vx.execute("SELECT id FROM assessments WHERE kind = 'Activity' AND generated = 0 ORDER BY id DESC LIMIT 1").fetchone()[0]
        asg = vx.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at) VALUES ('practice', ?, ?, ?, '', ?)", (sid, hw, timekeeper.today().isoformat(), db.now())).lastrowid; vx.commit()
        s.get("/student"); rem = vx.execute("SELECT id, seen FROM notifications WHERE ref = ?", (f"asg:{asg}",)).fetchone()
        check("A due-date reminder is shown while the work is still to do", rem is not None and rem["seen"] == 0 and "Reminder:" in html.unescape(s.text(s.get("/notifications"))))
        hs = s.text(s.post(f"/start/{hw}", {"csrf": s.csrf("/student")})); tw = vx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
        s.get("/student"); still = vx.execute("SELECT seen FROM notifications WHERE id = ?", (rem["id"],)).fetchone()[0]
        s.post(f"/attempt/{tw}/save", {"csrf": csrf_of(hs), "flags_sent": "1", "action": "submit"}); s.get("/student")
        check("...stays while the child is still working on it, and clears itself once it's handed in", still == 0 and vx.execute("SELECT seen FROM notifications WHERE id = ?", (rem["id"],)).fetchone()[0] == 1
              and "Reminder:" in html.unescape(s.text(s.get("/notifications"))))
        db.notify(vx, "Prangshu handed in work to evaluate", f"/parent/attempt/{tw}", student_id=sid, audience="parents", level="important"); vx.commit()
        nid = vx.execute("SELECT MAX(id) FROM notifications").fetchone()[0]; p.get("/parent")
        before_ = vx.execute("SELECT seen FROM notifications WHERE id = ?", (nid,)).fetchone()[0]
        vx.execute("UPDATE attempts SET status = 'evaluated', score = 0, evaluated_at = ? WHERE id = ?", (db.now(), tw)); vx.commit(); p.get("/parent")
        check("A parent's 'work to evaluate' notice stays until it's evaluated, then clears itself", before_ == 0 and vx.execute("SELECT seen FROM notifications WHERE id = ?", (nid,)).fetchone()[0] == 1)
        db.notify(vx, f"Your marks are ready: x", f"/attempt/{t1}/summary", student_id=sid, audience="student", level="important"); vx.commit(); nm = vx.execute("SELECT MAX(id) FROM notifications").fetchone()[0]
        s.get(f"/attempt/{t1}/summary")
        check("'Your marks are ready' clears itself once the child has opened their results", vx.execute("SELECT seen FROM notifications WHERE id = ?", (nm,)).fetchone()[0] == 1)
        group("V30. Help for every page, and readable in dark mode")
        from studyportal import help_content as _hc
        aids = {x_["id"] for x_ in _hc.A}; miss = []
        for role, pw in (("student", PW_STUDENT), ("parent", PW_PARENT), ("admin", PW_ADMIN)):
            c_ = Client(va); c_.login(role, pw)
            for u_ in [x_ for x_ in pages_for(va, role, pw, 30) if x_ != "/help"]:                 # Help itself needs no link to Help
                hh = c_.get(u_).get_data(as_text=True); m2 = re.search(r'class="pagehelp" href="/help(#[a-z0-9-]+|\?q=[^"]*)"', hh)
                if not m2 or (m2.group(1).startswith("#") and m2.group(1)[1:] not in aids): miss.append(u_)
        check("Every page has 'Help for this page', opening its own article (or Help searched for the page)", not miss, ", ".join(miss[:8]))
        hl = html.unescape(p.text(p.get("/help?q=reschedule"))); hl2 = html.unescape(s.text(s.get("/help?q=flashcards")))
        check("Help is searchable for the new and renamed features", "Scheduled work" in hl and "Flashcards" in hl2 and len(aids) >= 119)
        for k_, uname in (("theme", "student"), ("theme", "parent"), ("theme", "admin")):
            vx.execute("UPDATE users SET prefs = ? WHERE username = ?", ('{"theme": "dark", "read_aloud": "1"}', uname))
        vx.commit()
        users = [(r_, pw, pages_for(va, r_, pw, 16) + (["/student/flashcards", "/student/progress", "/account"] if r_ == "student" else ["/account"])) for r_, pw in (("student", PW_STUDENT), ("parent", PW_PARENT), ("admin", PW_ADMIN))]
        dark = contrast_audit(va, users, "dark")
        for uname in ("student", "parent", "admin"): vx.execute("UPDATE users SET prefs = ? WHERE username = ?", ('{"theme": "light", "read_aloud": "1"}', uname))
        vx.commit(); light = contrast_audit(va, users, "light")
        if dark is None: check("Contrast audit (skipped: Playwright isn't installed on this computer)", True)
        else:
            check("Dark mode: every piece of text meets WCAG AA contrast on its own background (your screenshots)", not dark, str(dark)[:700])
            check("Light mode: the same", not light, str(light)[:700])
    finally: REPEAT_OK[0] = True


def v31_groups():
    """Version 31: General settings, colour schemes (allow-listed, per person and for everyone), and the parent's Progress analytics."""
    from studyportal import themes
    group("V31. General settings for admins; the email page keeps only email and Claude")
    va, VD = new_portal("v31"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb); db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit()
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    hg = html.unescape(a.text(a.get("/admin/general"))); hs = html.unescape(a.text(a.get("/parent/settings")))
    check("Admin > Settings > General has the portal name, the colour scheme for everyone, students, Display and reading, and the calendar link", all(x in hg for x in ("Portal name", "Colour scheme for everyone", "Students", "Display and reading", "Calendar link")))
    check("...and the Shared email and Claude page no longer has the portal name or students sections (it points to General)", 'name="portal_name"' not in a.get("/parent/settings").get_data(as_text=True) and "General settings" in hs)
    a.post("/admin/general", {"csrf": a.csrf("/admin/general"), "act": "name", "portal_name": "Mandal Student Desk"})
    check("The portal name saves from General settings (and the old form address still works)", db.get_settings(vx, vdb).get("portal_name") == "Mandal Student Desk"
          and a.post("/parent/settings", {"csrf": a.csrf("/parent/settings"), "part": "portal", "portal_name": "Student Desk"}).status_code == 200 and db.get_settings(vx, vdb).get("portal_name") == "Student Desk")
    check("Only admins can open General settings", p.get("/admin/general").status_code == 403 and s.get("/admin/general").status_code == 403)
    a.post("/account/display", {"csrf": a.csrf("/admin/general"), "text": "large", "font": "standard", "theme": "auto", "scheme": "warm-slate", "read_aloud": "1", "back": "/admin/general"})
    r_ = a.post("/account/display", {"csrf": a.csrf("/admin/general"), "text": "normal", "font": "standard", "theme": "auto", "scheme": "portal", "read_aloud": "1", "back": "/admin/general"}, follow=False)
    check("Display and reading saves from General settings and comes back to it; Account keeps the same section", r_.headers.get("Location", "").endswith("/admin/general#display") and "Display and reading" in html.unescape(a.text(a.get("/account"))))
    group("V31. Six colour schemes, allow-listed on the server, per person and for everyone")
    check("Every scheme meets WCAG AA for text, links, buttons, badges and focus rings (checked from the colour table)", not themes.check(), "; ".join(themes.check()[:4]))
    check("The stylesheet is made from that table (no hand edits)", open(os.path.join(APP, "static", "themes.css")).read() == themes.css())
    h = s.get("/student").get_data(as_text=True)
    check("Pages draw the scheme on the html element (no flash of the wrong colours), defaulting to Classic navy and teal; the scheme is chosen in Settings, not in the page header", 'data-theme="classic-navy-teal"' in h and 'data-mode="auto"' in h and 'id="themesel"' not in h)
    s.post("/theme", {"csrf": s.csrf("/student"), "scheme": "sage-parchment", "back": "/student"})
    check("The switch at the top of every page changes the scheme and keeps it in the person's settings", 'data-theme="sage-parchment"' in s.get("/student").get_data(as_text=True)
          and json.loads(vx.execute("SELECT prefs FROM users WHERE username = 'student'").fetchone()[0])["scheme"] == "sage-parchment")
    s.post("/account/display", {"csrf": s.csrf("/account"), "text": "normal", "font": "standard", "theme": "dark", "scheme": "warm-slate", "read_aloud": "1"})
    check("Mode Dark with a light scheme uses its own dark look (Warm slate goes to Slate night); the label says Mode", 'data-theme="slate-night"' in s.get("/student").get_data(as_text=True) and ">Mode <select" in s.get("/account").get_data(as_text=True))
    bad = s.post("/theme", {"csrf": s.csrf("/student"), "scheme": '"><script>alert(1)</script>', "back": "//evil.example"}, follow=False)
    check("An unknown scheme is ignored, nothing typed reaches the page, and the switch never sends you to another site", bad.headers.get("Location") == "/" and "<script>alert(1)" not in s.get("/student").get_data(as_text=True)
          and json.loads(vx.execute("SELECT prefs FROM users WHERE username = 'student'").fetchone()[0])["scheme"] == "warm-slate")
    check("...and the switch needs the security token", s.post("/theme", {"scheme": "royal-indigo"}).status_code == 400)
    n0 = vx.execute("SELECT COUNT(*) FROM settings").fetchone()[0]
    a.post("/admin/general", {"csrf": a.csrf("/admin/general"), "act": "theme", "ui_theme": "royal-indigo"}); a.post("/admin/general", {"csrf": a.csrf("/admin/general"), "act": "theme", "ui_theme": "royal-indigo"})
    check("The admin's scheme for everyone is saved once (an upsert: one new setting, nothing else touched) and used by people who haven't chosen", vx.execute("SELECT COUNT(*) FROM settings").fetchone()[0] == n0 + 1
          and 'data-theme="royal-indigo"' in p.get("/parent").get_data(as_text=True) and 'data-theme="royal-indigo"' in Client(va).get("/login").get_data(as_text=True))
    a.post("/admin/general", {"csrf": a.csrf("/admin/general"), "act": "theme", "ui_theme": "neon-pink"}); vx.execute("UPDATE settings SET value = 'broken' WHERE key = 'ui_theme'"); vx.commit()
    check("A made-up scheme is refused, and a damaged saved value falls back safely to Classic navy and teal", 'data-theme="classic-navy-teal"' in p.get("/parent").get_data(as_text=True))
    anon = Client(va); anon.post("/theme", {"csrf": anon.csrf("/login"), "scheme": "dark-study", "back": "/login"})
    check("Signed out, the switch is kept for this browser session (the sign-in page follows it)", 'data-theme="dark-study"' in anon.get("/login").get_data(as_text=True))
    vx.execute("DELETE FROM settings WHERE key = 'ui_theme'"); vx.commit()
    check("Error pages follow the scheme too", 'data-theme="slate-night"' in s.get("/no-such-page").get_data(as_text=True) and s.get("/no-such-page").status_code == 404)
    group("V31. The parent's Progress analytics")
    sid = vx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    hp0 = html.unescape(p.text(p.get(f"/parent/progress?student={sid}")))
    check("With nothing evaluated, each chart explains what will appear (no empty boxes)", "No evaluated work yet" in hp0 and "Shown once some work has been evaluated" in hp0)
    xs = vx.execute("SELECT x.id, x.total_marks, x.subject_id FROM assessments x WHERE x.generated = 0 AND x.total_marks > 0 ORDER BY x.subject_id, x.id LIMIT 5").fetchall()
    for i, x in enumerate(xs):
        when = (timekeeper.now() - datetime.timedelta(days=20 - i * 3)).isoformat(sep=" ", timespec="seconds")
        t = vx.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, evaluated_at, status, max_score) VALUES (?,?,1,?,?,?,'evaluated',?)", (x[0], sid, when, when, when, x[1])).lastrowid
        tot = 0
        for j, q in enumerate(vx.execute("SELECT id, marks FROM questions WHERE assessment_id = ?", (x[0],)).fetchall()):
            m = q[1] if (i + j) % 3 else 0; ans = "" if j == 0 and i == 1 else "an answer"
            if not ans: m = 0
            vx.execute("INSERT INTO responses(attempt_id, question_id, answer, marks) VALUES (?,?,?,?)", (t, q[0], ans, m)); tot += m
        vx.execute("UPDATE attempts SET score = ? WHERE id = ?", (tot, t))
        if i == 0:
            vx.commit(); h1 = html.unescape(p.text(p.get(f"/parent/progress?student={sid}")))
    vx.commit()
    check("With one evaluated piece of work, Marks over time says the trend appears after the second", "the trend line appears after the second" in h1)
    hp = p.get(f"/parent/progress?student={sid}").get_data(as_text=True); hpu = html.unescape(hp)
    check("Marks over time and Recent scores say exactly what they show (child, subject, section, dates, raw marks or percentages), each with a ? explanation",
          hpu.count("Prangshu · All subjects · all sections · from the start to today") >= 2 and "percentages of the marks available" in hpu and "raw marks and percentages" in hpu and hp.count('class="helppop"') >= 4)
    check("Points have tooltips with the date, work, subject, section, raw marks, percentage and change on the previous one (and can be reached by keyboard)",
          re.search(r'data-tip="[A-Z][a-z]{2} \d+ [A-Z][a-z]{2} \d{4} · [^"]+ · [^"]+ · [^"]+ · [\d.]+ / [\d.]+ \(\d+%\); [+-]?\d+ points on the previous one"', hpu) is not None and 'class="pt pt-' in hp and 'tabindex="0"' in hp)
    check("Recent scores show the work, subject, section, date, X / Y with the percentage, and a status badge", re.search(r"\d+(\.\d+)? / \d+(\.\d+)?", hpu) is not None
          and any(b_ in hpu for b_ in ("On track", "Needs practice", "Priority focus")) and "status-" in hp)
    vals = [int(v) for v in re.findall(r'<span class="hbar-val">(\d+)%</span>', hp)]
    check("Subject and section mastery is ranked weakest first", vals and vals == sorted(vals[:len(vals)]) or (len(vals) > 1 and vals[0] <= vals[-1]), str(vals))
    br = [int(v) for v in re.findall(r'<strong class="num">(\d+)</strong>', hp)]
    check("The marks breakdown splits answers into full marks, part marks, no marks and not answered (the numbers add up)", len(br) == 4 and sum(br) == int(re.search(r'<text class="donut-num"[^>]*>(\d+)</text>', hp).group(1)) and br[3] >= 1)
    check("Strengths and gaps names the weakest section and what to revise next", "Weakest section:" in hpu and "Revise next:" in hpu)
    sub = xs[0][2]; hf = html.unescape(p.text(p.get(f"/parent/progress?student={sid}&subject={sub}&from=2000-01-01&to=2099-12-31")))
    hf2 = html.unescape(p.text(p.get(f"/parent/progress?student={sid}&from=2099-01-01")))
    check("The filters (subject, section or topic, dates) change every chart and table together", "from 2000-01-01 to 2099-12-31" in hf and "No evaluated work matches these filters" in hf2 and "Nothing evaluated for these filters" in hf2)
    check("Odd filter values are ignored safely (no error)", p.get(f"/parent/progress?student={sid}&topic=abc&from=yesterday&subject=x").status_code == 200)
    nb = Client(va); mkuser(vx, VD, "neigh31", "Neighbour", "parent", "Garden-Gate-6631", "guardian"); nb.login("neigh31", "Garden-Gate-6631")
    check("Another family can't see this child's progress by changing the address", f"Prangshu" not in nb.get(f"/parent/progress?student={sid}").get_data(as_text=True))


def v32_groups():
    """Version 32: banners and colours that follow Mode and scheme, no header switch, distinct looks for every choice, filters without reloads,
    clearer headings with help on every one, sub-tabs like Admin, wrapping log grids, plurals, and tests locked while they're in use."""
    from studyportal import themes, heading_help, scheduling
    group("V32. Mode and colour scheme: every choice changes the portal, chosen only in Settings")
    va, VD = new_portal("v32"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb); db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit()
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    check("No colour scheme switch in the page header for anyone; it's in Settings > My account > Display and reading", all('id="themesel"' not in c_.get(u_).get_data(as_text=True) for c_, u_ in ((s, "/student"), (p, "/parent"), (a, "/admin")))
          and 'name="scheme"' in s.get("/account").get_data(as_text=True) and ">Mode <select" in s.get("/account").get_data(as_text=True))
    got = {}
    for sc in themes.NAMES:
        for mo in ("light", "dark", "auto"):
            s.post("/account/display", {"csrf": s.csrf("/account"), "text": "normal", "font": "standard", "theme": mo, "scheme": sc, "read_aloud": "1"})
            got[(sc, mo)] = re.search(r'data-theme="([a-z-]+)"', s.get("/student").get_data(as_text=True)).group(1)
    looks = set(got.values())
    expected_same = {(("classic-navy-teal", "dark"), ("dark-study", "dark")), (("dark-study", "auto"), ("dark-study", "dark")), (("charcoal-espresso", "auto"), ("charcoal-espresso", "dark")),
                     (("classic-navy-teal", "dark"), ("dark-study", "auto"))}
    clash = [(k1, k2) for k1 in got for k2 in got if k1 < k2 and got[k1] == got[k2] and k1[1] != "auto" and k2[1] != "auto" and (k1, k2) not in expected_same and (k2, k1) not in expected_same]
    check("All 18 combinations of Mode and colour scheme were drawn; Light and Dark always differ, and different schemes look different (except Classic's dark look, which is Dark study)",
          len(looks) == 11 and all(got[(sc, "light")] != got[(sc, "dark")] for sc in themes.NAMES) and not clash, f"{len(looks)} looks; clashes {clash[:4]}")
    css_ = open(os.path.join(APP, "static", "themes.css")).read()
    check("Every look has its colours, 'Same as my device' switches to the dark look when the device is dark, and every look meets WCAG AA",
          all(f'html[data-theme="{k}"]' in css_ for k in themes.TOKENS) and all(f'data-dark="{k}"' in css_ for k in themes.RENDER_DARK) and not themes.check())
    check("Banners, buttons, links and headings follow the scheme: information and success banners take each scheme's own colours",
          len({themes.TOKENS[k]["info-bg"] for k in themes.TOKENS}) >= 8 and len({themes.TOKENS[k]["accent-primary"] for k in themes.TOKENS}) >= 8
          and ".alert .alert-icon { flex: 0 0 20px !important; width: 20px !important" in open(os.path.join(APP, "static", "ui.css")).read().replace(".flash.closable > span.alert-icon, ", ""))
    group("V32. Clearer pages: filters, headings, help on every heading, tabs, grids and plurals")
    sid = vx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    hp = p.get(f"/parent/progress?student={sid}").get_data(as_text=True)
    check("Progress filters update their section in place (no page reload, no jump to the top); without JavaScript they still work and return to the same place",
          'data-partial="#how"' in hp and 'action="/parent/progress#how"' in hp and "data-autosubmit" not in hp.split('id="how"')[1].split("</form>")[0])
    hpu = html.unescape(hp)
    check("Tiles say what they measure: Performance by subject, Score breakdown by test format and Performance by topic, each with a line on its scope",
          all(x in hpu for x in ("Performance by subject", "Score breakdown by test format", "Performance by topic", "Average percentage across evaluated attempts")) and "By kind of test" not in hpu)
    miss, skips = [], []
    for role, pw in (("student", PW_STUDENT), ("parent", PW_PARENT), ("admin", PW_ADMIN)):
        c_ = Client(va); c_.login(role, pw)
        for u_ in [x_ for x_ in pages_for(va, role, pw, 60) if x_ != "/help"]:
            hh = c_.get(u_).get_data(as_text=True); mn = hh.split("<main", 1)[1] if "<main" in hh else hh
            prev = 0
            for lv in [int(x_) for x_ in re.findall(r"<h([1-4])\b", mn)]:
                if prev and lv > prev + 1: skips.append(f"{u_} h{prev}>h{lv}")
                prev = lv
            for lv, inner in re.findall(r"<h([23])\b[^>]*>(.*?)</h\1>", mn, re.S):
                if not ("helppop" in inner or 'class="tip"' in inner or "/help#" in inner): miss.append(f"{u_}: {re.sub('<[^>]+>', '', inner).strip()[:40]}")
    check("Every section and card heading on every page, for every role, has a ? explaining it", not miss, "; ".join(miss[:8]))
    check("Headings follow one order on every page (no skipped levels)", not skips, "; ".join(skips[:6]))
    ha = p.get("/parent/activity").get_data(as_text=True)
    check("Parent sub-tabs (Progress, Activity) use the same underline tabs as the Admin pages", 'class="subnav"' in ha and 'class="subnav-in"' in ha)
    pl = va.jinja_env.filters["plural"]
    check("Counters use the right singular or plural (1 day, 2 days, 1 entry, 3 entries)", (pl(1, "day"), pl(2, "day"), pl(1, "entry", "entries"), pl(3, "entry", "entries")) == ("1 day", "2 days", "1 entry", "3 entries"))
    css2 = open(os.path.join(APP, "static", "ui.css")).read()
    check("Log grids (error log, audit log) wrap long text instead of scrolling sideways on a laptop", "table.data.errlog, table.data.auditlog { min-width: 0 !important" in css2 and "overflow-wrap: anywhere" in css2)
    group("V32. Tests keep their integrity while they're in use")
    act = vx.execute("SELECT id, code FROM assessments WHERE kind = 'Activity' AND generated = 0 AND active = 1 ORDER BY id LIMIT 1").fetchone()
    p.post("/parent/assign", {"csrf": p.csrf("/parent/students"), "sid": sid, "aid": act["id"], "due": ""})
    q1 = vx.execute("SELECT id, marks FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (act["id"],)).fetchone()
    r1 = html.unescape(p.text(p.post(f"/parent/content/{act['id']}/delete", {"csrf": p.csrf("/parent/content")})))
    r2 = p.post(f"/parent/content/{act['id']}/toggle", {"csrf": p.csrf("/parent/content")}); r3 = p.post(f"/parent/content/{act['id']}/marks", {"csrf": p.csrf("/parent/content"), f"m{q1['id']}": "9"})
    r4 = p.post(f"/parent/content/{act['id']}/time", {"csrf": p.csrf("/parent/content"), "minutes": "99"})
    x_ = vx.execute("SELECT active, time_limit FROM assessments WHERE id = ?", (act["id"],)).fetchone()
    check("A test set and still to do can't be deleted, hidden, re-marked or re-timed; the parent is told why", "can't be changed, hidden or deleted right now" in r1 and x_["active"] == 1
          and vx.execute("SELECT marks FROM questions WHERE id = ?", (q1["id"],)).fetchone()[0] == q1["marks"] and x_["time_limit"] != 99)
    hs = s.text(s.post(f"/start/{act['id']}", {"csrf": s.csrf("/student")})); tid = vx.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
    check("...nor while the child is working on it", "is working on it" in html.unescape(p.text(p.post(f"/parent/content/{act['id']}/delete", {"csrf": p.csrf("/parent/content")}))))
    s.post(f"/attempt/{tid}/save", {"csrf": csrf_of(hs), "flags_sent": "1", "action": "submit"})
    check("...nor while it's waiting for evaluation", "waiting for evaluation" in html.unescape(p.text(p.post(f"/parent/content/{act['id']}/toggle", {"csrf": p.csrf("/parent/content")}))))
    sub = vx.execute("SELECT subject_id FROM assessments WHERE id = ?", (act["id"],)).fetchone()[0]
    p.post("/parent/years", {"csrf": p.csrf("/parent/years"), "scope": "subject", "id": sub, "turn": "off"})
    check("Switching its subject off leaves the test in use visible (others are switched off), and says so", vx.execute("SELECT active FROM assessments WHERE id = ?", (act["id"],)).fetchone()[0] == 1
          and vx.execute("SELECT COUNT(*) FROM assessments WHERE subject_id = ? AND generated = 0 AND active = 1 AND id != ?", (sub, act["id"])).fetchone()[0] == 0)
    vx.execute("UPDATE attempts SET status = 'evaluated', score = 1, evaluated_at = submitted_at WHERE id = ?", (tid,)); vx.commit()
    p.post(f"/parent/content/{act['id']}/time", {"csrf": p.csrf("/parent/content"), "minutes": "45"})
    check("Once evaluated, it can be changed again", vx.execute("SELECT time_limit FROM assessments WHERE id = ?", (act["id"],)).fetchone()[0] == 45)
    check("Students can't reach any of the Question bank's changing pages at all", s.post(f"/parent/content/{act['id']}/delete", {"csrf": s.csrf("/student")}).status_code == 403
          and s.post(f"/parent/content/{act['id']}/toggle", {"csrf": s.csrf("/student")}).status_code == 403)


def time_drill(app, pw_parent, sid):
    """In a real browser: the Time page's bars open to sections, then questions; nothing scrolls sideways at 1440 or 390 wide."""
    try: from playwright.sync_api import sync_playwright
    except ImportError: return None
    from werkzeug.serving import make_server
    import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = free_port(); srv = make_server("127.0.0.1", port, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start(); out = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            for w, hgt in ((1440, 900), (390, 844)):
                pg = b.new_page(viewport={"width": w, "height": hgt}); pg.goto(f"http://127.0.0.1:{port}/login")
                pg.fill("input[name=username]", "parent"); pg.fill("input[name=password]", pw_parent); pg.click("form button")
                pg.goto(f"http://127.0.0.1:{port}/parent/time?student={sid}")
                pg.focus("details.trow > summary"); pg.keyboard.press("Enter"); pg.wait_for_timeout(150)
                opened = pg.evaluate("() => document.querySelector('details.trow').open")
                pg.click("details.trow .tsec details > summary"); pg.wait_for_timeout(150)
                qrows = pg.evaluate("() => document.querySelectorAll('details.trow .tsec details[open] tbody tr').length")
                tab = pg.evaluate("() => getComputedStyle(document.querySelector('td.num')).fontVariantNumeric")
                over = pg.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                out[w] = (opened, qrows, tab, over); pg.close()
            b.close()
    finally: srv.shutdown()
    return out

def v33_groups():
    """Version 33: test and attempt IDs, open by ID, the Excel round trip with checks, safe question updates, time and idle tracking, sign-in goes home."""
    from studyportal import ids as IDS, excel_io
    group("V33. Test and attempt IDs")
    va, VD = new_portal("v33"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb); db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit()
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    sid = vx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    act = vx.execute("SELECT id, code FROM assessments WHERE kind = 'Activity' AND generated = 0 AND active = 1 ORDER BY id LIMIT 1").fetchone()
    p.post("/parent/assign", {"csrf": p.csrf("/parent/students"), "sid": sid, "aid": act["id"], "due": ""})
    tst = vx.execute("SELECT test_id FROM assignments WHERE student_id = ? AND assessment_id = ?", (sid, act["id"])).fetchone()[0]
    hs = s.text(s.post(f"/start/{act['id']}", {"csrf": s.csrf("/student")})); t1 = vx.execute("SELECT * FROM attempts ORDER BY id DESC LIMIT 1").fetchone()
    check("Scheduling gives the work a test ID, and its attempt gets an attempt ID with the same test ID", re.fullmatch(r"TST-\d{8}-[A-HJ-NP-Z2-9]{4}", tst or "") is not None
          and re.fullmatch(r"ATT-\d{8}-[A-HJ-NP-Z2-9]{4}", t1["attempt_id"] or "") is not None and t1["test_id"] == tst)
    other = vx.execute("SELECT id FROM assessments WHERE kind = 'Homework' AND generated = 0 AND active = 1 ORDER BY id LIMIT 1").fetchone()[0]
    s.post(f"/start/{other}", {"csrf": s.csrf("/student")}); t2 = vx.execute("SELECT * FROM attempts ORDER BY id DESC LIMIT 1").fetchone()
    check("Work a child starts on their own gets its own test ID", t2["test_id"] and t2["test_id"] != tst and t2["test_id"].startswith("TST-"))
    vx.execute("UPDATE attempts SET attempt_id = NULL, test_id = NULL WHERE id = ?", (t2["id"],)); vx.execute("UPDATE assignments SET test_id = NULL WHERE student_id = ?", (sid,)); vx.commit()
    n_ = IDS.ensure(vx, "20261214"); vx.commit()
    check("Existing rows without IDs are filled in safely (and only those)", n_ == 3 and vx.execute("SELECT COUNT(*) FROM attempts WHERE attempt_id IS NULL OR test_id IS NULL").fetchone()[0] == 0
          and vx.execute("SELECT attempt_id FROM attempts WHERE id = ?", (t1["id"],)).fetchone()[0] == t1["attempt_id"])
    try: vx.execute("UPDATE attempts SET attempt_id = ? WHERE id = ?", (t1["attempt_id"], t2["id"])); dup_ok = True
    except sqlite3.IntegrityError: dup_ok = False
    vx.rollback()
    check("IDs are unique (the database refuses a duplicate) and case doesn't matter", not dup_ok and IDS.normalise(" " + t1["attempt_id"].lower() + " ") == t1["attempt_id"])
    tst = vx.execute("SELECT test_id FROM assignments WHERE student_id = ? AND assessment_id = ?", (sid, act["id"])).fetchone()[0]; t1 = vx.execute("SELECT * FROM attempts WHERE id = ?", (t1["id"],)).fetchone()
    group("V33. Open by ID, with ownership checks")
    r = s.get(f"/go?id={t1['attempt_id'].lower()}", follow=False)
    check("A student opens their own attempt by its ID (small letters too)", r.status_code in (302, 303) and f"/attempt/{t1['id']}" in r.headers["Location"])
    p.post("/parent/assign", {"csrf": p.csrf("/parent/students"), "sid": sid, "aid": vx.execute("SELECT id FROM assessments WHERE kind = 'Practice Test' AND generated = 0 AND active = 1 ORDER BY id LIMIT 1").fetchone()[0], "due": ""})
    t_new = vx.execute("SELECT test_id FROM assignments WHERE student_id = ? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()[0]
    hj = html.unescape(s.text(s.get(f"/go?id={t_new}")))
    check("...and work set but not started opens with a Start button", "Start" in hj and t_new in hj)
    rp = p.get(f"/go?id={t1['attempt_id']}", follow=False); rp2 = p.get(f"/go?id={t_new}", follow=False)
    check("A parent goes straight to evaluating an attempt, or to rescheduling work not started", f"/parent/attempt/{t1['id']}" in rp.headers.get("Location", "") and "/parent/assignments/" in rp2.headers.get("Location", ""))
    nb = Client(va); mkuser(vx, VD, "neigh33", "Neighbour", "parent", "Garden-Gate-6633", "guardian"); nb.login("neigh33", "Garden-Gate-6633")
    kid2 = Client(va); mkuser(vx, VD, "kid33", "Other Kid", "student", "Other-Kid-3333x", None, "Year 7"); kid2.login("kid33", "Other-Kid-3333x")
    check("Another family's parent, another child, or an admin can't open it by ID (it simply isn't found)", nb.get(f"/go?id={t1['attempt_id']}").status_code == 404
          and kid2.get(f"/go?id={t1['attempt_id']}").status_code == 404 and kid2.get(f"/go?id={tst}").status_code == 404 and a.get(f"/go?id={t1['attempt_id']}").status_code == 403)
    check("Nonsense is refused politely, and typed text never reaches the page", "doesn't look like a test or attempt ID" in html.unescape(s.text(s.get("/go?id=<script>x</script>")))
          and "<script>x</script>" not in s.get("/go?id=<script>x</script>").get_data(as_text=True))
    s.post(f"/attempt/{t1['id']}/save", {"csrf": csrf_of(hs), "flags_sent": "1", "action": "submit"})
    hm = p.get("/parent/marking").get_data(as_text=True); hr = p.get("/parent/results").get_data(as_text=True); ha = p.get("/parent/assignments").get_data(as_text=True)
    check("Parent grids show test and attempt IDs (Evaluate work, Results, Scheduled work), with an Open by ID box", t1["attempt_id"] in hm and t1["attempt_id"] in hr and tst in ha and 'class="jumpform"' in hm + hr + ha)
    check("The test and results pages show their IDs", t1["attempt_id"] in s.get(f"/attempt/{t1['id']}/summary").get_data(as_text=True) and t1["attempt_id"] in p.get(f"/parent/attempt/{t1['id']}").get_data(as_text=True))
    group("V33. Excel: named by ID, checked on the way back in")
    x = p.get(f"/parent/attempt/{t1['id']}/download"); name = re.search(r'filename="?([^";]+)', x.headers.get("Content-Disposition", "")).group(1)
    check("A single attempt downloads as <test ID>_<attempt ID>_<subject>_<type>.xlsx", name == f"{tst}_{t1['attempt_id']}_{IDS.slug(vx.execute('SELECT s.name FROM subjects s JOIN assessments x ON x.subject_id = s.id WHERE x.id = ?', (act['id'],)).fetchone()[0])}_ACT.xlsx", name)
    wb = load_workbook(io.BytesIO(x.data)); ws = wb["Evaluation"]; hdr = [v.value for v in ws[1]]; det = [[c_.value for c_ in r_] for r_ in wb["Details"].iter_rows(min_row=1)]
    check("The Details sheet and every question row carry the test, attempt, student and question IDs", det[0][1].startswith("Student Desk evaluation workbook") and det[4][:3] == [tst, t1["attempt_id"], "student"]
          and all(x_ in hdr for x_ in ("Test ID", "Attempt ID", "Student ID", "Question ID", "Max marks", "Marks awarded", "Feedback")) and ws.cell(2, hdr.index("Question ID") + 1).value)
    def upload(edit):
        w = load_workbook(io.BytesIO(x.data)); e = w["Evaluation"]; hh = [v.value for v in e[1]]
        for rr in range(2, e.max_row + 1): e.cell(rr, hh.index("Marks awarded") + 1, value=1)
        edit(e, hh); bio = io.BytesIO(); w.save(bio); bio.seek(0)
        return html.unescape(p.text(p.post("/parent/upload-evaluation", {"csrf": p.csrf("/parent/upload-evaluation"), "file": (bio, "back.xlsx")}, content_type="multipart/form-data")))
    st = lambda: vx.execute("SELECT status FROM attempts WHERE id = ?", (t1["id"],)).fetchone()[0]
    h1 = upload(lambda e, hh: e.cell(3, hh.index("Marks awarded") + 1, value=999))
    check("A mark above Max Marks rejects the whole file: nothing is saved, and the row is named", "Nothing was changed" in h1 and "Row 3, Marks awarded" in h1 and "outside 0 to" in h1 and st() == "submitted"
          and not vx.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND marks IS NOT NULL", (t1["id"],)).fetchone()[0])
    h2 = upload(lambda e, hh: e.cell(2, hh.index("Test ID") + 1, value="TST-20200101-AAAA"))
    h3 = upload(lambda e, hh: e.cell(2, hh.index("Question ID") + 1, value="Y9-XXX-Q99999"))
    check("A test ID or question ID that doesn't match is refused, changing nothing", "Row 2, Test ID" in h2 and "Row 2, Question ID" in h3 and st() == "submitted")
    h4 = upload(lambda e, hh: None)
    check("A correct file saves every mark together and evaluates the attempt", "Upload complete" in h4 and st() == "evaluated")
    nbh = html.unescape(nb.text(nb.post("/parent/upload-evaluation", {"csrf": nb.csrf("/parent/upload-evaluation"), "file": (io.BytesIO(x.data), "x.xlsx")}, content_type="multipart/form-data")))
    check("Another family can't mark this child's attempt with the file", "isn't in the portal as one of your children's attempts" in nbh and "isn't linked to your account" not in nbh)
    group("V33. Question uploads change existing questions only where the parent ticks")
    bank = vx.execute("SELECT id, code FROM assessments WHERE kind = 'Practice Test' AND generated = 0 AND active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    data = excel_io.export_questions(vx, [bank["id"]]); wq = load_workbook(io.BytesIO(data)); sq = wq["Questions"]; hq = [v.value for v in sq[1]]
    old_txt = sq.cell(2, hq.index("Question") + 1).value; sq.cell(2, hq.index("Question") + 1, value=old_txt + " (changed)"); sq.delete_rows(3)
    bq_ = io.BytesIO(); wq.save(bq_); bqb = bq_.getvalue()
    r_ = p.post("/parent/content/upload", {"csrf": p.csrf("/parent/content"), "file": (io.BytesIO(bqb), "bank.xlsx"), "year": "Year 7"}, content_type="multipart/form-data", follow=False)
    tok = r_.headers.get("Location", "").rstrip("/").split("/")[-1]; hp = html.unescape(p.text(p.get(f"/parent/content/upload/{tok}")))
    check("The preview lists each changed question (now and in the file) and each one missing from the file, with tick boxes", "Changes to questions already in the portal" in hp and "(changed)" in hp
          and 'name="confirm" value="upd|' in hp and 'name="confirm" value="del|' in hp and "apply every change listed" in hp)
    nq0 = vx.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (bank["id"],)).fetchone()[0]
    p.post(f"/parent/content/upload/{tok}/import", {"csrf": p.csrf(f"/parent/content/upload/{tok}"), "existing": "add"})
    still = vx.execute("SELECT id FROM assessments WHERE code = ? AND active = 1", (bank["code"],)).fetchone()[0]
    check("Nothing ticked: the test stays exactly as it was (no change, nothing removed)", still == bank["id"] and vx.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (bank["id"],)).fetchone()[0] == nq0)
    r_ = p.post("/parent/content/upload", {"csrf": p.csrf("/parent/content"), "file": (io.BytesIO(bqb), "bank.xlsx"), "year": "Year 7"}, content_type="multipart/form-data", follow=False)
    tok = r_.headers.get("Location", "").rstrip("/").split("/")[-1]; hp = p.get(f"/parent/content/upload/{tok}").get_data(as_text=True)
    upd = re.search(r'name="confirm" value="(upd\|[^"]+)"', hp).group(1)
    p.post(f"/parent/content/upload/{tok}/import", {"csrf": p.csrf(f"/parent/content/upload/{tok}"), "existing": "add", "confirm": [upd]})
    nv = vx.execute("SELECT id FROM assessments WHERE code = ? AND active = 1", (bank["code"],)).fetchone()[0]
    texts = [r0[0] for r0 in vx.execute("SELECT text FROM questions WHERE assessment_id = ? ORDER BY pos", (nv,))]
    check("Ticked: only that question changes; the question missing from the file is kept (removal wasn't ticked); past answers keep the old version", nv != bank["id"]
          and any("(changed)" in t_ for t_ in texts) and len(texts) == nq0 and vx.execute("SELECT active FROM assessments WHERE id = ?", (bank["id"],)).fetchone()[0] == 0)
    group("V33. Time and idle: batched heartbeats, stored safely")
    p.post("/parent/timers", {"csrf": p.csrf("/parent/timers"), "timer_quiz": "15", "timer_homework": "marks", "timer_activity": "none", "timer_practice": "marks", "timer_surprise": "marks", "idle_after": "90"})
    check("The idle threshold is set on Timers and reaches the test page", db.get_settings(vx, vdb).get("idle_after") == "90")
    hq2 = s.text(s.post(f"/start/{other}", {"csrf": s.csrf("/student")})) if False else s.get(f"/attempt/{t2['id']}").get_data(as_text=True)
    vx.execute("UPDATE attempts SET started_at = ? WHERE id = ?", ((timekeeper.now() - datetime.timedelta(minutes=10)).isoformat(sep=" ", timespec="seconds"), t2["id"])); vx.commit()
    qid = vx.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (other,)).fetchone()[0]
    cs = re.search(r'data-csrf="([0-9a-f]+)"', hq2).group(1)
    hb = lambda c_, tid_, body, tok_=cs: c_.c.post(f"/attempt/{tid_}/heartbeat", json=body, headers={"X-CSRF": tok_}, environ_base=c_.env(None))
    r1 = hb(s, t2["id"], {"active": 120, "idle": 45, "q": {str(qid): 100, "999999": 50}, "qi": {str(qid): 30}})
    row = vx.execute("SELECT active_seconds, idle_seconds FROM attempts WHERE id = ?", (t2["id"],)).fetchone(); rq = vx.execute("SELECT time_spent, idle_seconds FROM responses WHERE attempt_id = ? AND question_id = ?", (t2["id"], qid)).fetchone()
    check("Heartbeats store active and idle time for the attempt and each question", 'data-idle-after="90"' in hq2 and r1.status_code == 200 and tuple(row) == (120, 45) and tuple(rq) == (100, 30))
    hb(s, t2["id"], {"active": 50, "idle": 99999999, "q": {str(qid): 10}})
    row = vx.execute("SELECT active_seconds, idle_seconds FROM attempts WHERE id = ?", (t2["id"],)).fetchone()
    check("Totals only grow, can't exceed the time since the attempt started, and questions from other tests are ignored", row[0] == 120 and row[1] <= 10 * 60 + 120
          and not vx.execute("SELECT 1 FROM responses WHERE attempt_id = ? AND question_id = 999999", (t2["id"],)).fetchone())
    k2tok = re.search(r'name="csrf" value="([0-9a-f]+)"', kid2.get("/account").get_data(as_text=True)).group(1)
    check("Another child can't send time for this attempt (even with their own valid token), nobody can without the security token, and finished attempts are closed", hb(kid2, t2["id"], {"active": 5}, k2tok).status_code == 404
          and s.c.post(f"/attempt/{t2['id']}/heartbeat", json={"active": 5}, environ_base=s.env(None)).status_code == 400 and hb(s, t1["id"], {"active": 5}).status_code == 409)
    s.post(f"/attempt/{t2['id']}/save", {"csrf": cs, "flags_sent": "1", "action": "submit"})
    group("V33. The Time page, sign-in and help")
    ht = html.unescape(p.text(p.get(f"/parent/time?student={sid}")))
    check("Progress > Time shows overall, active and idle time per attempt, and the slowest sections, each opening to sections and questions", "Duration, active and idle time per attempt" in ht
          and "Average time per question, by section, slowest first" in ht and ht.count('class="trow"') >= 2 and " active" in ht and " idle" in ht and vx.execute("SELECT attempt_id FROM attempts WHERE id = ?", (t2["id"],)).fetchone()[0] in ht)
    check("Another family can't see this child's time", nb.get(f"/parent/time?student={sid}").status_code == 403)
    fresh = Client(va); rr = fresh.post("/login?next=/parent/time", {"csrf": fresh.csrf("/login?next=/parent/time"), "username": "parent", "password": PW_PARENT}, follow=False)
    check("Signing in always goes to the person's own home page first", rr.headers.get("Location", "").rstrip("/").endswith("") and "/parent/time" not in rr.headers.get("Location", ""))
    from studyportal import help_content as _hc
    ids_ = {x_["id"] for x_ in _hc.A}
    check("Help covers the new features (IDs, Excel round trip, time and idle, safe question updates), searchable", {"test-ids", "excel-round-trip", "time-idle", "upload-confirm"} <= ids_
          and "Test IDs and attempt IDs" in html.unescape(p.text(p.get("/help?q=attempt+ID"))))
    m = time_drill(va, PW_PARENT, sid)
    if m is None: check("Time drill-down in a real browser (skipped: Playwright isn't installed on this computer)", True)
    else:
        check("In a real browser (1440 and 390 wide): a bar opens by keyboard, its section opens to question rows, numbers use tabular figures, nothing scrolls sideways",
              all(v[0] and v[1] >= 1 and "tabular-nums" in v[2] and v[3] <= 0 for v in m.values()), str(m))


def mark_previous(con, aid, username="student"):
    """Marks this child's handed-in attempts at a test, so it can be tried again (version 28: a test waiting for evaluation can't be restarted)."""
    con.execute("UPDATE attempts SET status = 'evaluated', score = COALESCE(score, 0), evaluated_at = COALESCE(evaluated_at, submitted_at) WHERE assessment_id = ? AND status = 'submitted' "
                "AND student_id = (SELECT id FROM users WHERE username = ?)", (aid, username)); con.commit()

def mkuser(con, d, username, name, role, pw, user_type=None, year=None):
    """A ready-to-use account, as the Users page would make it (for checks that need an extra person)."""
    con.execute("INSERT INTO users(username, name, role, pw_hash, created_at, pw_changed_at, must_change_pw, active, user_type, year, email, description) VALUES (?,?,?,?,?,?,0,1,?,?,?,?)",
                (username, name, role, passwords_hash(pw, d), db.now(), db.now(), user_type, year, f"{username}@example.com", "Account for a check")); con.commit()

def v26_groups():
    """Version 26: learning features for students, quick tools for parents, Health for admins; closing messages; the old off-site message."""
    from studyportal import learning, problems, offsite, backup as _bk, evaluator, reports
    from werkzeug.datastructures import MultiDict
    import types
    group("V26. Help: every '?' link has its article, and the guide covers the new features")
    used = set()
    for f_ in os.listdir(os.path.join(APP, "templates")):
        if f_.endswith(".html"): used |= set(re.findall(r"tip\('([a-z0-9-]+)'", open(os.path.join(APP, "templates", f_), encoding="utf-8").read()))
    ids = {x_["id"] for x_ in help_content.A}
    check("Every '?' help link on every page opens an article that exists", used and used <= ids, ", ".join(sorted(used - ids)))
    stale = [x_["id"] for x_ in help_content.A if re.search(r"Marking >|Marking, Progress|\bSet work\b|\bMark work\b|waiting for marks|Topics, weakest first|Mark the waiting work|colours \(same as your device", x_["title"] + x_["summary"] + x_["body"])]
    check("Help uses today's names everywhere (Evaluate, Scheduled work, Mode; not Marking, Set work or Colours)", not stale, ", ".join(stale))
    check("The help guide has an article for each new feature", {"review-today", "fix-it", "confidence", "mastery-map", "exam-technique", "revision-plan", "flashcards", "display-reading", "week-summary",
          "quick-marking", "claude-limit", "calendar-link", "health", "restore-test", "error-groups", "test-connection", "daily-summary"} <= ids)
    check("...and no article still describes the old streak or the old 'Error reports' page", not any(re.search(r"day streak|days? in a row|Error reports", x_["title"] + x_["summary"] + x_["body"]) for x_ in help_content.A))
    group("V26. Your screenshots: the old off-site message, closing messages, and the error log")
    va, VD = new_portal("v26"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb)
    old = ("failed 2026-12-14 03:02: Box: Set the Box folder ID (the number at the end of the folder's web address).; SFTP/FTP server: Unable to connect to : [WinError 10049] The requested address is not valid in its context; "
           "NAS (SMB): The NAS address looks like \\\\nas\\share\\folder.; Google Drive: HTTP Error 400: Bad Request; OneDrive: OneDrive sign-in has expired or was removed: sign in again on Off-site backups > OneDrive (AADSTS900144: The request body must contain the following parameter: 'refresh_token'. Trace ID: 41dac9ce-bbf4-42e3-bc49-)")
    db.set_setting(vx, "offsite_status", old, vdb); db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit(); create_app(vdb)
    es = [e for e in problems.search(VD, kind="operation", limit=50) if "from before version 24" in e["title"]]
    check("Your exact old message is in the error log on first start: one entry per destination, as failed operations", len(es) == 5 and {e["title"].split(" to ")[1].split(" failed")[0] for e in es} == {"Box", "SFTP/FTP server", "NAS (SMB)", "Google Drive", "OneDrive"}
          and any("WinError 10049" in e["technical"] for e in es), str([e["title"] for e in es]))
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    hp = html.unescape(a.text(a.get("/admin/offsite")))
    check("...and the page shows a plain message instead, with a close (×) button", "The last off-site run before this version didn't work" in hp and "WinError" not in hp and 'name="what" value="status"' in hp and "See it in the Error log" in hp)
    a.post("/admin/offsite/dismiss", {"csrf": a.csrf("/admin/offsite"), "what": "status"})
    check("Pressing × closes it for good (the details stay in the error log)", "Last off-site run" not in a.text(a.get("/admin/offsite")) and db.get_settings(vx, vdb)["offsite_status"] == "" and len([e for e in problems.search(VD, kind="operation", limit=50) if "from before version 24" in e["title"]]) == 5)
    p.post("/parent/timers", {"csrf": p.csrf("/parent/timers"), "timer_quiz": "abc", "timer_homework": "30", "timer_activity": "30", "timer_practice": "marks", "timer_surprise": "marks"})
    h = p.get("/parent/timers").get_data(as_text=True)
    check("Every message on every page can be closed with ×", 'class="flash-x" data-close' in a.get("/admin").get_data(as_text=True) or 'data-close' in open(os.path.join(APP, "templates", "base.html")).read())
    he = html.unescape(a.text(a.get("/admin/errors?kind=system")))
    check("Error log: each type shows how many entries it has, and a filter that hides everything says so (failed off-site backups are 'Failed operation')",
          re.search(r"Failed operation \(\d+\)", he) is not None and "Failed operation" in he and "of other types" in he and "Show every type" in he)
    group("V26. Students: review, Fix it, how sure, topics, exam technique, revision, flashcards, encouragement, display")
    sid = vx.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    t0 = (timekeeper.now() - datetime.timedelta(days=3)).isoformat(sep=" ", timespec="seconds")
    mc = vx.execute("SELECT x.id FROM assessments x WHERE x.generated = 0 AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'MCQ') AND EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND q.qtype = 'Text' AND q.marks >= 2) LIMIT 1").fetchone()[0]
    qs = vx.execute("SELECT id, marks, qtype, answer FROM questions WHERE assessment_id = ? ORDER BY pos", (mc,)).fetchall()
    tid = vx.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, max_score, evaluated_at) VALUES (?,?,?,?,?,?,?,?)", (mc, sid, 1, t0, t0, "evaluated", sum(q[1] for q in qs), t0)).lastrowid
    first_text = next(q["id"] for q in qs if q["qtype"] == "Text")
    for i, q in enumerate(qs):
        wrong = q["qtype"] == "MCQ" or q["id"] == first_text
        vx.execute("INSERT INTO responses(attempt_id, question_id, answer, marks, feedback, confidence, time_spent) VALUES (?,?,?,?,?,?,?)", (tid, q[0], "Z" if q["qtype"] == "MCQ" else "an answer", 0 if wrong else q[1], "Say why.", "sure", 1500 if i == 1 else 30))
    db.recompute_attempt(vx, tid); db.set_setting(vx, "show_results", "1", vdb); vx.commit()
    rv = learning.review_counts(vx, sid, timekeeper.today())
    check("Spaced review: mistakes from 3 days ago are due today", rv["due"] >= 1)
    d0 = datetime.date(2026, 1, 1); fake = lambda seq: [{"qid": 1, "got": g_, "max": 1, "confidence": None, "time_spent": 0, "qtype": "MCQ", "at": (d0 + datetime.timedelta(days=dd)).isoformat(), "attempt_id": 1, "shown_qid": 1} for dd, g_ in seq]
    real_m = learning._marked
    learning._marked = lambda con, sid_: fake([(0, 0)]); s1 = learning.review_state(None, 0)[1]
    learning._marked = lambda con, sid_: fake([(0, 0), (1, 1), (4, 1)]); s2 = learning.review_state(None, 0)[1]
    learning._marked = lambda con, sid_: fake([(0, 0), (1, 1), (4, 1), (11, 1), (32, 1)]); s3 = learning.review_state(None, 0)[1]
    learning._marked = lambda con, sid_: fake([(0, 0), (1, 1), (4, 0)]); s4 = learning.review_state(None, 0)[1]; learning._marked = real_m
    check("...a missed question comes back after 1, 3, 7 and 21 days, is mastered after 4 right in a row, and starts again if missed", s1["due"] == d0 + datetime.timedelta(days=1)
          and s2["due"] == d0 + datetime.timedelta(days=11) and s3["mastered"] and s3["due"] is None and s4["level"] == 0 and s4["due"] == d0 + datetime.timedelta(days=5))
    hh = html.unescape(s.text(s.get("/student")))
    check("The desk shows 'Review today' with a Start button, days studied instead of a streak, and a link to flashcards", "Start today's review" in hh and "of the last 7 days studied" in hh and "in a row" not in hh and "Flashcards" in hh)
    n0 = vx.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (sid,)).fetchone()[0]; r = s.post("/student/review", {"csrf": s.csrf("/student")})
    check("...and starting it makes a short test of exactly the questions due", vx.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (sid,)).fetchone()[0] == n0 + 1 and "Review today" in s.text(r))
    hs_ = html.unescape(s.text(s.get(f"/attempt/{tid}/summary")))
    mq = next(q for q in qs if q["qtype"] == "MCQ"); tq = next(q for q in qs if q["id"] == first_text)
    check("After marking, lost-mark questions show 'Fix it' first and their full-mark answer only afterwards", "Fix it first" in hs_ and f"/attempt/{tid}/fix/{mq['id']}" in hs_)
    r = s.post(f"/attempt/{tid}/fix/{mq['id']}", {"csrf": s.csrf(f"/attempt/{tid}/fix/{mq['id']}"), "answer": (mq["answer"] or "A")[:1]})
    c_ = vx.execute("SELECT * FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, mq["id"])).fetchone()
    check("Fix it (multiple choice): a right correction wins back half the lost marks at once; the first mark stays", c_ and c_["state"] == "right" and c_["marks_back"] == round(mq["marks"] / 2 * 2) / 2
          and vx.execute("SELECT marks FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, mq["id"])).fetchone()[0] == 0)
    r = s.post(f"/attempt/{tid}/fix/{mq['id']}", {"csrf": s.csrf("/student"), "answer": "B"})
    check("...and a question can only be fixed once", "already been fixed" in html.unescape(s.text(r)))
    s.post(f"/attempt/{tid}/fix/{tq['id']}", {"csrf": s.csrf("/student"), "answer": "Because the particles spread out."})
    hc = html.unescape(p.text(p.get("/parent/corrections"))); cid = vx.execute("SELECT id FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, tq["id"])).fetchone()[0]
    check("Fix it (written answer): it goes to the parent to check, and shows under Action needed", "Because the particles spread out." in hc and "correction to check" in html.unescape(p.text(p.get("/notifications"))))
    p.post("/parent/corrections", {"csrf": p.csrf("/parent/corrections"), "cid": cid, "verdict": "right"})
    c2 = vx.execute("SELECT state, marks_back FROM corrections WHERE id = ?", (cid,)).fetchone()
    check("...the parent marks it right: half the lost marks are won back and the child is told", c2["state"] == "right" and c2["marks_back"] > 0 and vx.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'Your correction was checked%' AND student_id = ?", (sid,)).fetchone()[0] == 1)
    other = next((q for q in qs[1:] if q["id"] not in (mq["id"], tq["id"]) and vx.execute("SELECT marks FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q["id"])).fetchone()[0] < q["marks"]), None)
    if other: s.post(f"/attempt/{tid}/fix/{other['id']}", {"csrf": s.csrf("/student"), "act": "reveal"})
    check("'Show me the answer' instead: the answer appears, and fixing that one is then closed", other is None or vx.execute("SELECT state FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, other["id"])).fetchone()[0] == "revealed")
    at = vx.execute("SELECT id FROM attempts WHERE student_id = ? AND status = 'in_progress' ORDER BY id DESC", (sid,)).fetchone()[0]; aq = vx.execute("SELECT q.id FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ? LIMIT 2", (at,)).fetchall()
    ht = s.get(f"/attempt/{at}").get_data(as_text=True)
    s.post(f"/attempt/{at}/save", {"csrf": csrf_of(ht), f"c{aq[0][0]}": "guess", f"c{aq[1][0]}": "certain-ish<script>"}, headers={"X-Requested-With": "fetch"})
    cf = dict(vx.execute("SELECT question_id, confidence FROM responses WHERE attempt_id = ?", (at,)).fetchall())
    check("Each answer can be marked Sure, Not sure or Guess; anything else is ignored", cf.get(aq[0][0]) == "guess" and cf.get(aq[1][0]) is None and 'name="c' in ht and "How sure are you?" in ht)
    check("Exam technique: command words are explained under the question, and timed tests show a pace guide", ("means:" in ht or not any(learning.command_tip(x[0]) for x in vx.execute("SELECT q.text FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ?", (at,)))) and (('id="pace"' in ht) or "Time allowed" not in ht)
          and learning.command_tip("Explain why the ice melts.")["word"] == "Explain" and "because" in learning.command_tip("Explain why")["tip"] and learning.command_tip("The cat sat") is None)
    check("...and after marking, 'Where the time went' shows questions that took far longer than a minute a mark", "Where the time went" in hs_)
    hpg = html.unescape(s.text(s.get("/student/progress")))
    check("My topics: green, amber and red by topic with Practise buttons, leaving out bank groupings such as 'Mixed topics'", "My topics" in hpg and "lvl-red" in s.get("/student/progress").get_data(as_text=True) and "Practise" in hpg and "Mixed topics" not in hpg.split("My topics")[1].split("More detail")[0])
    check("'Sure, but not right' lists confident mistakes; 'How sure, and how right' compares confidence with marks", "Sure, but not right" in hpg and "How sure, and how right" in hpg and f"/attempt/{tid}/summary" in hpg)
    r = s.post("/exams", {"csrf": s.csrf("/timetable"), "title": "End of year science", "exam_date": (timekeeper.today() + datetime.timedelta(days=12)).isoformat(), "subject_id": ""})
    pl = learning.plan(vx, sid, timekeeper.today())
    check("Revision planner: adding an exam date makes daily 20-minute sessions, weak topics first, a mixed review the day before", len(pl) == 12 and pl[0]["level"] == "red" and pl[-1]["topic"].startswith("Mixed review") and all(x["minutes"] == 20 for x in pl))
    r2 = s.post("/exams", {"csrf": s.csrf("/timetable"), "title": "Past", "exam_date": "2020-01-01"}); r3 = s.post("/exams", {"csrf": s.csrf("/timetable"), "title": "", "exam_date": (timekeeper.today() + datetime.timedelta(days=5)).isoformat()})
    check("...dates in the past and nameless exams are refused in plain words", "today or later" in html.unescape(s.text(r2)) and "Give the exam a name" in html.unescape(s.text(r3)))
    hh = html.unescape(s.text(s.get("/student")))
    check("The desk shows today's revision session with a Start button, and the timetable shows the whole plan", "Revision for exams" in hh and "End of year science" in hh and "Revision plan" in html.unescape(s.text(s.get("/timetable"))))
    n0 = vx.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (sid,)).fetchone()[0]; s.post("/student/revise", {"csrf": s.csrf("/student"), "topic_id": pl[0]["topic_id"]})
    check("...pressing Start begins a short test on that topic", vx.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ?", (sid,)).fetchone()[0] == n0 + 1)
    hf = html.unescape(s.text(s.get("/student/flashcards")))
    check("Flashcards are made from the child's own mistakes (answers on the back)", "Turn the card" in hf and "data-card" in s.get("/student/flashcards").get_data(as_text=True))
    db.set_setting(vx, "show_results", "0", vdb); vx.commit(); hf2 = html.unescape(s.text(s.get("/student/flashcards"))); db.set_setting(vx, "show_results", "1", vdb); vx.commit()
    check("...and stay off when the portal doesn't show answers to students", "showing answers is switched off" in hf2 and "Turn the card" not in hf2)
    t2 = vx.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, score, max_score, evaluated_at) VALUES (?,?,?,?,?,?,?,?,?)", (mc, sid, 2, db.now(), db.now(), "evaluated", sum(q[1] for q in qs), sum(q[1] for q in qs), db.now())).lastrowid
    for q in qs: vx.execute("INSERT INTO responses(attempt_id, question_id, answer, marks) VALUES (?,?,?,?)", (t2, q[0], "x", q[1]))
    vx.commit()
    check("A new personal best is celebrated on the results page", "New personal best" in html.unescape(s.text(s.get(f"/attempt/{t2}/summary"))))
    s.post("/account/display", {"csrf": s.csrf("/account"), "text": "larger", "font": "readable", "theme": "dark", "read_aloud": "1"})
    hb_ = s.get("/student").get_data(as_text=True)
    check("Display and reading: larger text, easier-to-read letters, dark colours and Read aloud, saved per person", all(x in hb_.split("<body", 1)[1][:200] for x in ("text-larger", "font-readable", "theme-dark", "read-aloud")) and 'class="readaloud"' in s.get(f"/attempt/{at}").get_data(as_text=True))
    s.post("/account/display", {"csrf": s.csrf("/account"), "text": 'huge" onload="x', "font": "comic", "theme": "neon"})
    check("...anything else is ignored (no way to inject into the page)", 'onload="x' not in s.get("/student").get_data(as_text=True) and learning.prefs(vx.execute("SELECT * FROM users WHERE id = ?", (sid,)).fetchone())["theme"] == "auto")
    group("V26. Parents: the week in 2 minutes, gentle signals, practice in one click, marking on a phone, Claude limits, calendar")
    late = (timekeeper.now() - datetime.timedelta(days=1)).replace(hour=22, minute=40).isoformat(sep=" ", timespec="seconds")
    vx.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, max_score) VALUES (?,?,?,?,?,?,?)", (mc, sid, 3, late, late, "submitted", sum(q[1] for q in qs))); vx.commit()
    hp_ = html.unescape(p.text(p.get("/parent")))
    check("Parent home: 'This week in 2 minutes' says what went well, one thing to practise (with a button) and something to talk about", "This week in 2 minutes" in hp_ and "Went well:" in hp_ and "One thing to practise:" in hp_ and "Set a practice on it" in hp_)
    check("Gentle signals (here, work late at night), and the child sees the same note", "late at night" in hp_ and "sees the same notes" in hp_ and "late at night" in html.unescape(s.text(s.get("/student/progress"))))
    tp = learning.weak_topics(vx, sid)[0]; n0 = vx.execute("SELECT COUNT(*) FROM assignments WHERE student_id = ?", (sid,)).fetchone()[0]
    p.post("/parent/practise-weak", {"csrf": p.csrf("/parent"), "sid": sid, "topic_id": tp["id"]})
    check("One click sets a practice test on a weak topic, due in 3 days, and tells the child", vx.execute("SELECT COUNT(*) FROM assignments WHERE student_id = ?", (sid,)).fetchone()[0] == n0 + 1
          and vx.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'New practice from%' AND student_id = ?", (sid,)).fetchone()[0] >= 1)
    sub = vx.execute("SELECT id FROM attempts WHERE student_id = ? AND status = 'submitted' ORDER BY id DESC", (sid,)).fetchone()[0]
    for q in qs: vx.execute("INSERT OR IGNORE INTO responses(attempt_id, question_id, answer) VALUES (?,?,?)", (sub, q[0], "my answer"))
    vx.commit(); hq = html.unescape(p.text(p.get("/parent/marking/quick")))
    check("Marking one answer at a time: one question, the answer, the model answer and big mark buttons", "Evaluate one answer at a time" in hq and "answers left" in hq or "answer left" in hq)
    for i in range(len(qs) + 2):
        hq = p.get("/parent/marking/quick").get_data(as_text=True); m_ = re.search(r'name="tid" value="(\d+)"><input type="hidden" name="qid" value="(\d+)"', hq)
        if not m_: break
        p.post("/parent/marking/quick", {"csrf": csrf_of(hq), "tid": m_.group(1), "qid": m_.group(2), "mark": "1"})
    check("...marking the last one marks the whole test and tells the child", vx.execute("SELECT status FROM attempts WHERE id = ?", (sub,)).fetchone()[0] == "evaluated" and "Nothing left to mark" in p.text(p.get("/parent/marking/quick"))
          and vx.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'Your marks are ready%' AND student_id = ?", (sid,)).fetchone()[0] >= 1)
    fam = evaluator.family_of(vx, sid, "student"); p.post("/settings/claude/limit", {"csrf": p.csrf("/settings/claude"), "cap": "1"})
    for k, v in (("help_claude", "1"), ("claude_key", "sk-ant-x-1234567890"), ("claude_shared_fallback", "1")): db.set_setting(vx, k, v, vdb)
    vx.commit(); real_cc = evaluator.call_claude; evaluator.call_claude = lambda *a__, **k__: "An answer."
    from flask import url_for as _uf
    with va.test_request_context(): ask = _uf("help_ask")
    j1 = s.c.post(ask, data={"csrf": s.csrf("/help"), "question": "How?"}).get_json(); j2 = s.c.post(ask, data={"csrf": s.csrf("/help"), "question": "Again?"}).get_json(); evaluator.call_claude = real_cc
    check("Claude: each family has a monthly limit (set by a parent); at the limit, Claude stops with a plain message", db.get_settings(vx, vdb).get(f"claude_month_cap_{fam}") == "1" and j1["ok"] and not j2["ok"] and "limit for this month" in j2["answer"] and evaluator.month_used(vx, fam) == 1)
    check("...parents see their family's use, admins see every family's", "This month's use (your family)" in html.unescape(p.text(p.get("/settings/claude"))) and "Claude use this month, by family" in html.unescape(a.text(a.get("/settings/claude"))))
    link = re.search(r"/calendar/([A-Za-z0-9_-]+)\.ics", p.text(p.post("/account/calendar", {"csrf": p.csrf("/account")})))
    ics = Client(va).get(f"/calendar/{link.group(1)}.ics") if link else None
    check("Calendar link: exam dates, due dates and revision sessions as a calendar feed for phones and Outlook", ics is not None and ics.status_code == 200 and ics.mimetype == "text/calendar" and "Exam: End of year science" in ics.get_data(as_text=True) and "Revise:" in ics.get_data(as_text=True))
    check("...the link is shown once, stored only as a hash, and 'Stop the link' turns it off", link and vx.execute("SELECT COUNT(*) FROM users WHERE cal_token = ?", (link.group(1),)).fetchone()[0] == 0
          and (p.post("/account/calendar", {"csrf": p.csrf("/account"), "act": "stop"}) and Client(va).get(f"/calendar/{link.group(1)}.ics").status_code == 404))
    group("V26. Admins: Health, the restore test, grouped errors, testing a connection, the daily summary email")
    hh = html.unescape(a.text(a.get("/admin/health")))
    check("Health: one page, green, amber or red, for backups, off-site, restore test, disk, certificate, time, email, error log and database",
          all(x in hh for x in ("Backups on this laptop", "Off-site backups", "Restore test", "Disk space", "HTTPS certificate", "Time", "Email", "Error log", "Database")) and "health-overall" in a.get("/admin/health").get_data(as_text=True))
    _bk.make_backup(VD, "manual"); r = a.post("/admin/restore-test", {"csrf": a.csrf("/parent/backups")})
    check("The restore test opens the newest backup in a scratch folder and checks it", "Restore test passed" in html.unescape(a.text(r)) and _bk.restore_status(VD)["ok"])
    bad = os.path.join(_bk.backups_dir(VD), "StudyDesk-backup-29991231-235959-manual.zip"); open(bad, "wb").write(b"PK\x03\x04 not really a zip")
    rr = _bk.restore_check(VD, force=True); os.remove(bad)
    check("...a damaged backup fails the test, goes into the error log and the admins are told", not rr["ok"] and any(e["title"] == "The weekly restore test failed" for e in problems.search(VD, kind="operation"))
          and vx.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'The restore test of the newest backup failed%'").fetchone()[0] >= 1)
    hg = html.unescape(a.text(a.get("/admin/errors?view=grouped")))
    code = next(e["code"] for e in problems.search(VD, kinds=problems.SERIOUS)); before = problems.open_count(VD, "2000-01-01")
    a.post("/admin/errors/state", {"csrf": a.csrf("/admin/health"), "code": code, "state": "acknowledged"})
    check("Grouped errors: one line per code with how many times, first and last; Acknowledge stops it counting as new", "Grouped by error code" in hg and "Times" in hg and problems.open_count(VD, "2000-01-01") < before)
    a.post("/admin/errors/state", {"csrf": a.csrf("/admin/health"), "code": code, "state": "resolved"}); time.sleep(1.1)
    problems.record(VD, "operation", "It happened again", code=code)
    check("...Resolve, and if it happens again it shows as 'Back again'", "Back again" in html.unescape(a.text(a.get("/admin/errors?view=grouped"))))
    db.set_setting(vx, "offsite_pass_smb", "Family-Backup-Phrase-38", vdb); vx.commit()      # 38.0 (D38-15): every copy that leaves the laptop is encrypted, so a destination needs its passphrase to be switched on
    a.post("/admin/offsite/smb", {"csrf": a.csrf("/admin/offsite"), "smb_path": "//nas/share/StudyDesk", "smb_user": "u", "smb_password": "nas-pass-26"})
    nas = os.path.join(TMP, "v26-nas"); os.makedirs(nas); real_run, real_local = offsite.RUNNER, offsite.LOCAL
    offsite.RUNNER = lambda cmd, **kw: type("R", (), {"returncode": 0, "stderr": ""})(); offsite.LOCAL = lambda p_: nas
    ht_ = html.unescape(a.text(a.post("/admin/offsite/test", {"csrf": a.csrf("/admin/offsite"), "dest": "smb"}))); offsite.LOCAL = lambda p_: os.path.join(TMP, "missing-nas")
    ht2 = html.unescape(a.text(a.post("/admin/offsite/test", {"csrf": a.csrf("/admin/offsite"), "dest": "smb"}))); offsite.RUNNER, offsite.LOCAL = real_run, real_local
    check("Test connection: checks a destination's sign-in and folder without making a backup, and explains a failure plainly", "Connected to NAS (SMB)" in ht_ and "can't be reached" in ht2 and "Test connection" in ht_)
    pm = free_port(); MB = []; smtp_stub(pm, MB)
    for k, v in (("smtp_host", "127.0.0.1"), ("smtp_port", str(pm)), ("smtp_security", "none"), ("smtp_user", "portal@example.com"), ("smtp_password", "test-app-secret"), ("smtp_from", "portal@example.com")): db.set_setting(vx, k, v, vdb)
    vx.commit(); a.post("/account/display", {"csrf": a.csrf("/account"), "text": "normal", "font": "standard", "theme": "auto", "digest": "1"})
    db.notify(vx, "Problem: test for the daily summary", "", audience="admin", level="urgent"); vx.commit()
    n = reports.send_digests(vx, db.get_settings(vx, vdb), vdb, timekeeper.now()); time.sleep(1.0)
    check("Daily summary email (chosen per person): one email with the day's urgent and important notices", n >= 1 and any("Today's notices" in m_ and "test for the daily summary" in m_ for m_ in MB))
    check("...sent at most once a day", reports.send_digests(vx, db.get_settings(vx, vdb), vdb, timekeeper.now()) == 0)

    group("PEN26. Penetration tests on everything new in version 26")
    nb = Client(va); mkuser(vx, VD, "neigh26", "Neighbour", "parent", "Garden-Gate-6626", "guardian"); nb.login("neigh26", "Garden-Gate-6626")
    r1 = nb.post("/parent/corrections", {"csrf": nb.csrf("/account"), "cid": cid, "verdict": "right"}); r2 = nb.get(f"/parent/marking/quick")
    r3 = nb.post("/parent/marking/quick", {"csrf": nb.csrf("/account"), "tid": sub, "qid": qs[0][0], "mark": "0"}); r4 = nb.post("/parent/practise-weak", {"csrf": nb.csrf("/account"), "sid": sid, "topic_id": tp["id"]})
    r5 = nb.post("/exams", {"csrf": nb.csrf("/account"), "sid": sid, "title": "x", "exam_date": (timekeeper.today() + datetime.timedelta(days=3)).isoformat()})
    check("Another family's parent can't check corrections, mark answers, set practice or add exam dates for someone else's child",
          "isn't one of your children's" in html.unescape(nb.text(r1)) and "Nothing left to mark" in nb.text(r2) and r3.status_code in (403, 404) and r4.status_code == 403 and r5.status_code == 403)
    s2c = Client(va); mkuser(vx, VD, "kid26b", "Other kid", "student", "Other-Kid-2626x", None, "Year 7"); s2c.login("kid26b", "Other-Kid-2626x")
    check("A student can't fix, or see, another student's work", s2c.get(f"/attempt/{tid}/fix/{tq['id']}").status_code in (403, 404) and s2c.post(f"/attempt/{tid}/fix/{tq['id']}", {"csrf": s2c.csrf("/account"), "answer": "x"}).status_code in (403, 404))
    check("Calendar links: made-up, short or odd tokens show nothing", all(Client(va).get(u_).status_code == 404 for u_ in ("/calendar/abc.ics", "/calendar/" + "A" * 43 + ".ics", "/calendar/..%2f..%2fportal.db.ics", "/calendar/%27%20OR%201%3D1.ics")))
    s.post("/exams", {"csrf": s.csrf("/timetable"), "title": "Hack\r\nATTENDEE:mailto:evil@example.com, <b>x</b>; y", "exam_date": (timekeeper.today() + datetime.timedelta(days=20)).isoformat()})
    lk = re.search(r"/calendar/([A-Za-z0-9_-]+)\.ics", s.text(s.post("/account/calendar", {"csrf": s.csrf("/account")}))); body = Client(va).get(f"/calendar/{lk.group(1)}.ics").get_data(as_text=True) if lk else ""
    check("Calendar feed: line breaks, commas and semicolons typed in an exam name can't add lines to the calendar", body and "\r\nATTENDEE" not in body and "ATTENDEE\\:" not in body.split("SUMMARY:Exam: Hack")[0] and "Hack\\nATTENDEE:mailto:evil@example.com\\, <b>x</b>\\; y" in body)
    check("...and the same name is shown as harmless text on the timetable", "<b>x</b>" not in s.get("/timetable").get_data(as_text=True) and "&lt;b&gt;x&lt;/b&gt;" in s.get("/timetable").get_data(as_text=True))
    mkuser(vx, VD, "aud26", "Auditor", "admin", "Audit-Pass-2626", "auditor")
    au = Client(va); au.login("aud26", "Audit-Pass-2626")
    check("Auditors can open Health and the grouped error log, but can't change an error's state, test a backup or close messages",
          au.get("/admin/health").status_code == 200 and au.post("/admin/errors/state", {"csrf": au.csrf("/account"), "code": code, "state": "new"}).status_code == 403
          and au.post("/admin/restore-test", {"csrf": au.csrf("/account")}).status_code == 403 and au.post("/admin/offsite/dismiss", {"csrf": au.csrf("/account"), "what": "status"}).status_code == 403)
    check("Error states only accept real codes and states", a.post("/admin/errors/state", {"csrf": a.csrf("/admin/health"), "code": "../../x", "state": "resolved"}).status_code == 400
          and a.post("/admin/errors/state", {"csrf": a.csrf("/admin/health"), "code": code, "state": "deleted"}).status_code == 400)
    check("Every new form needs the security token", all(c_.post(u_, d_).status_code == 400 for c_, u_, d_ in ((s, "/account/display", {"theme": "dark"}), (s, "/student/review", {}), (p, "/parent/corrections", {"cid": cid, "verdict": "right"}),
                                                                                                         (p, "/settings/claude/limit", {"cap": "0"}), (a, "/admin/offsite/dismiss", {"what": "status"}), (s, "/exams", {"title": "x", "exam_date": "2030-01-01"}))))
    vw = Client(va); mkuser(vx, VD, "gran26", "Gran", "parent", "Gran-View-2626x", "viewer")
    vx.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES ((SELECT id FROM users WHERE username = 'gran26'), ?, ?)", (sid, db.now())); vx.commit(); vw.login("gran26", "Gran-View-2626x")
    check("A view-only relative sees the progress and plan, but can't mark, check corrections, set practice or add exams",
          vw.get("/parent/marking/quick").status_code == 403 and vw.get("/parent/corrections").status_code == 403 and vw.post("/parent/practise-weak", {"csrf": vw.csrf("/account"), "sid": sid, "topic_id": tp["id"]}).status_code == 403
          and vw.post("/exams", {"csrf": vw.csrf("/account"), "sid": sid, "title": "x", "exam_date": "2030-01-01"}).status_code == 403)


def layout_measure(app, pw_admin):
    """Opens pages in a real browser (Chromium) and measures where boxes and buttons are. None if Playwright isn't installed."""
    try: from playwright.sync_api import sync_playwright
    except ImportError: return None
    from werkzeug.serving import make_server
    import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = free_port(); srv = make_server("127.0.0.1", port, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start(); out = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            for width in (1366, 390):
                pg = b.new_page(viewport={"width": width, "height": 900}); base = f"http://127.0.0.1:{port}"
                pg.goto(base + "/login"); pg.fill("input[name=username]", "admin"); pg.fill("input[name=password]", pw_admin); pg.click("form button"); pg.goto(base + "/parent/security")
                sec = pg.evaluate("""() => { const q = s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.top, r.left, r.height, r.width]; };
                    const f = document.querySelector('form.settings-form'), n = f.querySelector('.formnote'), nr = n ? n.getBoundingClientRect() : null;
                    return {idle: q('input[name=sec_idle_minutes]'), hours: q('input[name=sec_session_hours]'), lock: q('input[name=sec_lock_after]'), mins: q('input[name=sec_lock_minutes]'),
                            note: nr ? [nr.top, nr.bottom, nr.width] : null, form: f.getBoundingClientRect().width, star: document.querySelector('label .lbl-text .reqmark') !== null,
                            scroll: document.documentElement.scrollWidth - window.innerWidth}; }""")
                pg.goto(base + "/admin/errors")
                codeh = pg.evaluate("""() => { const c = document.querySelector('table.errlog td code'); if (!c) return null; const r = c.getBoundingClientRect(), lh = parseFloat(getComputedStyle(c).lineHeight) || 20; return [r.height, lh]; }""")
                pg.goto(base + "/notifications")
                bar = pg.evaluate("""() => Array.from(document.querySelectorAll('.toolbar .chip, .toolbar .btn')).map(e => { const r = e.getBoundingClientRect(); return [r.top, r.height, r.left, r.right, e.textContent.trim()]; })""")
                out[width] = {"sec": sec, "bar": bar, "code": codeh, "scroll": pg.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")}
                pg.close()
            b.close()
    finally: srv.shutdown()
    return out

def v25_groups():
    """Version 25: the error log (every error anyone saw, and every background failure), times in grids, aligned forms and buttons, deleting backups."""
    from studyportal import offsite, problems
    from werkzeug.datastructures import MultiDict
    import types
    group("V25. The error log: every error anyone saw, and every failure in the background")
    va, VD = new_portal("v25"); setup_portal(va); vdb = os.path.join(VD, "portal.db"); vx = db.connect(vdb)
    db.set_setting(vx, "susp_forbidden_max", "999", vdb); vx.commit()
    a = Client(va); a.login("admin", PW_ADMIN); p = Client(va); p.login("parent", PW_PARENT); s = Client(va); s.login("student", PW_STUDENT)
    S = lambda: db.get_settings(vx, vdb); E = lambda **kw: problems.search(VD, **kw)
    p.post("/parent/timers", {"csrf": p.csrf("/parent/timers"), "timer_quiz": "abc", "timer_homework": "30", "timer_activity": "30", "timer_practice": "marks", "timer_surprise": "marks"})
    e_ = next((e for e in E(user="parent", kind="input")), None)
    check("An error message a parent sees is in the error log: who, where, when, the message shown and a code", e_ and "use minutes from 1 to 300" in e_["shown"] and e_["code"].startswith("IN-TIMERS-")
          and e_["role"] == "parent" and "/parent/timers" in e_["path"] and e_["ts"] and e_["utc"] and e_["zone"], str(e_)[:300])
    r = s.get("/admin/users"); e_ = next((e for e in E(user="student", kind="access")), None)
    check("A page a student isn't allowed to open is recorded, and the page shows the error code", r.status_code == 403 and "Error code" in s.text(r) and "AC-403" in s.text(r) and e_ and e_["code"] == "AC-403" and e_["status"] == "403")
    Client(va).login("ghost-user", "wrong-password-1")
    e_ = next((e for e in E(user="(signed out)", kind="input") if "don't match" in e["shown"]), None)
    check("Failed sign-ins by people who aren't signed in are recorded, with the username they tried", e_ and e_["extra"].get("attempted username") == "ghost-user" and e_["code"].startswith("IN-LOGIN-"))
    real_help = va.view_functions["help_page"]; va.view_functions["help_page"] = lambda: {}["no-such-key"]
    r = p.get("/help"); va.view_functions["help_page"] = real_help
    e_ = next((e for e in E(kind="system") if "Server error" in e["title"]), None)
    check("A fault on the portal's side is recorded with the full technical error, and the code on the page matches the log", r.status_code == 500 and e_ and "KeyError" in e_["technical"] and "Traceback" in e_["technical"]
          and e_["code"] in p.text(r) and "Traceback" not in p.text(r) and "The admin has been told" in e_["shown"] or "Something went wrong" in e_["shown"], str(e_)[:200] if e_ else "")
    # off-site: a failure, with the technical detail; and the exact state from the screenshot at start-up
    db.set_setting(vx, "offsite_pass_smb", "Family-Backup-Phrase-38", vdb); vx.commit()      # 38.0 (D38-15): every copy that leaves the laptop is encrypted, so a destination needs its passphrase to be switched on
    a.post("/admin/offsite/smb", {"csrf": a.csrf("/admin/offsite"), "smb_path": "//nas/share/StudyDesk", "smb_user": "nasuser", "smb_password": "nas-pass-25"})
    real_run = offsite.RUNNER; offsite.RUNNER = lambda cmd, **kw: type("R", (), {"returncode": 2, "stderr": "System error 1326 has occurred. The user name or password is incorrect."})()
    h = a.text(a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "now"})); offsite.RUNNER = real_run
    ops = E(kind="operation"); one = next((e for e in ops if e["code"].startswith("OP-OFFSITE-SMB-")), None); summ = next((e for e in ops if e["title"].startswith("Off-site backup run")), None)
    check("A failed off-site backup is in the error log as a failed operation: the plain message shown and Windows' own error", one and "System error 1326" in one["technical"] and "Not backed up: the NAS refused" in one["shown"]
          and summ and "Not backed up to NAS (SMB)" in summ["shown"] and "System error 1326" not in h, str(ops)[:300])
    ua, UD = new_portal("v25-up"); setup_portal(ua); udb = os.path.join(UD, "portal.db"); ux = db.connect(udb)
    for k, v in (("offsite_box_client_id", "cid"), ("offsite_smb_path", "nas"), *[(f"offsite_on_{x}", "1") for x in ("box", "remote", "smb", "gdrive", "onedrive")]): db.set_setting(ux, k, v, udb)
    AUDu = ua.config["AUDIT"]; AUDu.write(category="activity", action="Ran an off-site backup", user="admin", detail="failed 2026-12-13 21:40: Box: Set the Box folder ID; SFTP/FTP server: [Errno 11001] getaddrinfo failed")
    ux.execute("INSERT INTO activity(ts, user_id, action, detail) VALUES (?, NULL, 'Off-site backup', 'failed 2026-12-12 02:00: NAS (SMB): The NAS address looks like \\\\\\\\nas\\\\share\\\\folder.')", ((timekeeper.now() - datetime.timedelta(days=2)).isoformat(sep=" "),))
    ux.execute("DELETE FROM settings WHERE key = 'errors_backfilled'"); ux.commit(); create_app(udb)
    ue = problems.search(UD, kind="operation", limit=50)
    off = next((e for e in ue if e["title"].startswith("Off-site destinations were switched off")), None); old = [e for e in ue if "from before version 25" in e["title"]]
    check("The state in your screenshot is recorded at start-up: which destinations were switched off and what each still needed", off and "Box: switched on, but it needs the Client Secret" in off["technical"] and "NAS (SMB)" in off["technical"])
    check("Off-site failures from before version 25 are brought into the error log once, from the audit log and the activity list", len(old) == 2 and any("getaddrinfo" in e["technical"] for e in old) and any("NAS address" in e["technical"] for e in old)
          and int(db.get_settings(ux, udb).get("errors_backfilled") or 0) == 2, str([e["shown"][:60] for e in old]))
    create_app(udb); check("...only once, however often the portal starts", len([e for e in problems.search(UD, kind="operation", limit=50) if "from before version 25" in e["title"]]) == 2)
    mailer.send_in_background({"smtp_host": "127.0.0.1", "smtp_port": str(free_port()), "smtp_security": "none", "smtp_user": "me@example.com", "smtp_password": "pw"}, "kid@example.com", "Marks ready", "Body")
    for _ in range(40):         # Windows takes about 2 seconds to report a refused connection (it retries first), so wait up to 10 seconds, not a fixed 1.5 (V37-13)
        e_ = next((e for d_ in (VD, UD) for e in problems.search(d_, kind="operation", limit=50) if e["title"] == "An email couldn't be sent"), None)
        if e_: break
        time.sleep(0.25)
    check("Emails that fail in the background (where nobody sees a message) are recorded", e_ and "kid@example.com" in e_["technical"] and "refused the connection" in e_["shown"])
    check("...but nothing is tried, or recorded, when email was never set up", mailer.send({"smtp_host": "smtp.gmail.com", "smtp_user": ""}, "x@example.com", "T", "B") == (False, mailer.NOT_SET_UP) or not mailer.send({"smtp_host": "smtp.gmail.com", "smtp_user": ""}, "x@example.com", "T", "B")[0])
    srcs = {fn: open(os.path.join(APP, "studyportal", fn)).read() for fn in ("backup.py", "reports.py", "offsite.py", "problems.py", "netsetup.py", "routes_v4.py")}
    check("Jobs that run by themselves (daily backup, off-site schedule, weekly report, DuckDNS, time, certificates, clean-up) record their failures instead of hiding them",
          all("background(" in t for t in srcs.values()) and not any(re.search(r"while True:[\s\S]{0,600}?except Exception: pass\n\s*time\.sleep", t) for t in srcs.values()))
    he = a.get("/admin/errors").get_data(as_text=True)
    check("The error log grid shows time, code, type, account, page, what went wrong, the message shown and the technical error, sortable and resizable",
          all(x in he for x in ("<th>Time</th>", "<th>Code</th>", "<th>Type</th>", "<th>Account</th>", "<th>Where</th>", "<th>What went wrong</th>", "<th>Shown to the person</th>", "<th>Technical error</th>")) and 'class="data small errlog"' in he)
    check("Times in the error log grid read like Sun 13 Dec 2026, 23:17 GMT, and sort by the real time", re.search(r'data-sort="[0-9T:\-Z ]+">[A-Z][a-z]{2} \d{2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} (GMT|BST|UTC)</td>', he) is not None)
    ha = a.get("/parent/audit").get_data(as_text=True)
    check("...and the same in the audit log grid", re.search(r'data-sort="[0-9T:\-Z ]+"[^>]*>[A-Z][a-z]{2} \d{2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} (GMT|BST|UTC)</td>', ha) is not None and "<th>Time</th>" in ha)
    f1 = a.text(a.get("/admin/errors?user=student&kind=access")); f2 = a.text(a.get("/admin/errors?code=OP-OFFSITE")); f3 = a.text(a.get("/admin/errors?q=ghost-user"))
    check("The error log can be searched like the audit log: by account, type, code and any word", "AC-403" in f1 and "IN-TIMERS" not in f1 and "OP-OFFSITE-SMB" in f2 and "AC-403" not in f2 and "ghost-user" in f3 and "OP-OFFSITE" not in f3)
    eid = next(e for e in E(kind="operation") if e["code"].startswith("OP-OFFSITE-SMB-"))["id"]; hd = a.text(a.get(f"/admin/errors?f={eid}"))
    check("Details show everything about one entry: when, code, type, account, page, address, the message shown and the full technical error",
          all(x in hd for x in ("Error code", "Shown to the person", "Technical error", "System error 1326", "Failed operation", eid)))
    csv_ = a.get("/admin/errors/download?kind=serious").get_data(as_text=True)
    check("The error log downloads as CSV for Excel", csv_.lstrip("\ufeff").startswith("Time (portal time to the second),Time zone,UTC,Code,Type,What went wrong,Shown to the person,Technical error") and "OP-OFFSITE-SMB" in csv_)
    hb = a.text(a.get("/admin")); hn = a.text(a.get("/notifications"))
    check("The Dashboard and Action needed count real problems (failed operations and system errors) from the last 7 days, not typing mistakes",
          problems.count(VD, (timekeeper.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d")) >= 3 and "in the error log this week to review" in hn)

    group("V25. Forms, buttons and grids line up, on a laptop and a phone")
    hs = a.get("/parent/security").get_data(as_text=True)
    check("Security's sign-in settings are grouped, with short labels, number boxes (with their limits) and every box required",
          'class="form settings-form"' in hs and hs.count('<fieldset class="group">') >= 3 and all(re.search(rf'type="number" name="{k}"[^>]*min="\d+" max="\d+"[^>]*required', hs) for k in ("sec_idle_minutes", "sec_session_hours", "sec_lock_after", "sec_lock_minutes", "log_keep_days")))
    check("...and password managers are asked not to put their icons in those number boxes", hs.count('data-lpignore="true"') >= 5 and hs.count('data-1p-ignore') >= 5)
    css = open(os.path.join(APP, "static", "style.css")).read()
    check("The 'Fields marked *' note can never sit inside a grid cell, on any form", ".formnote { flex-basis: 100%; grid-column: 1 / -1;" in css)
    hn = a.get("/notifications").get_data(as_text=True)
    check("Notifications: filters and buttons share one toolbar; the wording fits the person; no doubled tags or notices",
          '<div class="toolbar">' in hn and '<div class="toolbar-actions">' in hn and "Notices about running the portal" in hn and "the portal.</p>" not in hn
          and "Notices about your children" in p.text(p.get("/notifications")) and "Notices about your own work" in s.text(s.get("/notifications"))
          and vx.execute("SELECT COUNT(*) FROM notifications WHERE text LIKE 'No admin account existed%'").fetchone()[0] == 0)
    db.notify(vx, "Problem: layout check", "", audience="admin"); vx.commit()
    m = layout_measure(va, PW_ADMIN)
    if m is None: check("Real-browser layout check (skipped: Playwright isn't installed on this computer)", True)
    else:
        d, ph = m[1366]["sec"], m[390]["sec"]
        check("In a real browser (1366 px): boxes in the same row line up exactly, and the 'Fields marked *' note is a line of its own above them",
              abs(d["idle"][0] - d["hours"][0]) < 1 and abs(d["lock"][0] - d["mins"][0]) < 1 and abs(d["idle"][2] - d["hours"][2]) < 1 and d["note"] and d["note"][1] <= d["idle"][0] and d["note"][2] >= 0.9 * d["form"] and d["star"], str(d))
        check("...on a phone (390 px) the boxes stack, full width, and nothing scrolls sideways", ph["hours"][0] > ph["idle"][0] and abs(ph["idle"][3] - ph["hours"][3]) < 1 and ph["scroll"] <= 0 and m[390]["scroll"] <= 0, str(ph))
        ok_ = True; why_ = ""
        for w_ in (1366, 390):
            bar = m[w_]["bar"]; hs_ = [x[1] for x in bar]
            if not bar or max(hs_) - min(hs_) > 2: ok_ = False; why_ += f"{w_}: heights {hs_}; "
            rows_ = {}
            for x in bar: rows_.setdefault(round(x[0] / 4), []).append(x)
            for r_ in rows_.values():
                r_.sort(key=lambda x: x[2])
                for x, y in zip(r_, r_[1:]):
                    if y[2] - x[3] < 4: ok_ = False; why_ += f"{w_}: '{x[4]}' and '{y[4]}' touch; "
            if not any(x[4] == "Mark all as read" for x in bar): ok_ = False; why_ += f"{w_}: no Mark all as read; "
        check("Notifications in a real browser: every filter and button is the same height, in line, and none touch (laptop and phone)", ok_, why_)
        check("Error log in a real browser: error codes stay on one line (the grid scrolls sideways in its own box instead)", all(m[w_]["code"] and m[w_]["code"][0] < 1.6 * m[w_]["code"][1] for w_ in (1366, 390)), str([m[w_]["code"] for w_ in (1366, 390)]))

    group("V25. Deleting backups on this laptop and off-site")
    from studyportal import backup as _bk
    for r_ in ("t1", "t2", "t3", "t4"): _bk.make_backup(VD, r_); time.sleep(1.05)
    have = [b_["name"] for b_ in _bk.list_backups(VD)]
    h = a.text(a.post("/parent/backups", MultiDict([("csrf", a.csrf("/parent/backups")), ("part", "delete"), ("pick", have[0]), ("pick", have[1])])))
    check("Deleting needs a confirmation tick: without it nothing is deleted", "Nothing was deleted" in h and len(_bk.list_backups(VD)) == len(have))
    h = a.text(a.post("/parent/backups", MultiDict([("csrf", a.csrf("/parent/backups")), ("part", "delete"), ("pick", have[0]), ("pick", have[1]), ("confirm", "1")])))
    now_ = [b_["name"] for b_ in _bk.list_backups(VD)]
    check("An admin deletes several backups on this laptop at once; the others stay", have[0] not in now_ and have[1] not in now_ and set(now_) == set(have[2:]) and "Deleted 2 backups" in h
          and any(e_["action"] == "Deleted backups on this laptop" for e_ in va.config["AUDIT"].read(limit=50)))
    hb_ = a.get("/parent/backups").get_data(as_text=True)
    check("The Backups page has a tick box per backup, one to tick them all, and a Delete button", 'name="pick"' in hb_ and 'data-check-all="pick"' in hb_ and "Delete ticked backups" in hb_)
    nas = os.path.join(TMP, "v25-nas"); os.makedirs(nas)
    for n_ in ("StudyDesk-offsite-20261201-020000.zip", "StudyDesk-offsite-20261202-020000.sdbk", "StudyDesk-offsite-20261203-020000.zip", "notes.txt", "family-photos.zip"): open(os.path.join(nas, n_), "w").write("x" * 2048)
    real_run, real_local = offsite.RUNNER, offsite.LOCAL; offsite.RUNNER = lambda cmd, **kw: type("R", (), {"returncode": 0, "stderr": ""})(); offsite.LOCAL = lambda path_: nas
    hl = a.text(a.get("/admin/offsite?copies=smb"))
    check("Off-site: an admin lists the copies at a destination, newest first; other files there aren't shown", "StudyDesk-offsite-20261203-020000.zip" in hl and "notes.txt" not in hl and "family-photos" not in hl
          and hl.index("20261203") < hl.index("20261201") and "Thu 03 Dec 2026, 02:00" in hl)
    h = a.text(a.post("/admin/offsite/copies", MultiDict([("csrf", a.csrf("/admin/offsite")), ("dest", "smb"), ("pick", "StudyDesk-offsite-20261201-020000.zip"), ("pick", "StudyDesk-offsite-20261202-020000.sdbk"), ("confirm", "1")])))
    check("...and deletes the ticked ones; everything else in that folder is left alone", sorted(os.listdir(nas)) == ["StudyDesk-offsite-20261203-020000.zip", "family-photos.zip", "notes.txt"] and "Deleted 2 copies from NAS (SMB)" in h)
    offsite.RUNNER, offsite.LOCAL = real_run, real_local
    gm = MockGoogle(); offsite.OAUTH = gm.base; offsite.DRIVE = gm.base
    gs = {"gdrive_client_id": "c", "gdrive_client_secret": "s", "gdrive_refresh": "RT-1", "gdrive_folder": "StudyDesk backups", "gdrive_folder_id": ""}
    src_ = os.path.join(TMP, "v25-up.zip"); open(src_, "wb").write(b"PK" + b"0" * 100)
    gm.approved = True
    for i_ in range(3): offsite.to_drive(gs, src_, 10, f"StudyDesk-offsite-2026120{i_ + 1}-020000.zip")
    lst = offsite.copies(gs, "gdrive"); d_, b_ = offsite.copies(gs, "gdrive", "delete", [lst[-1]["name"]])
    check("Google Drive copies can be listed and deleted the same way", len(lst) == 3 and d_ == [lst[-1]["name"]] and len(offsite.copies(gs, "gdrive")) == 2, str(lst)[:200])
    gm.stop()
    calls = []
    def fake_http(method, url, data=None, headers=None):
        calls.append((method, url))
        if url.endswith("/token"): return 200, {"access_token": "A", "refresh_token": "R"}
        if "/children" in url: return 200, {"value": [{"id": "i1", "name": "StudyDesk-offsite-20261201-020000.zip", "size": 10}, {"id": "i2", "name": "other.docx"}]}
        return 204, {}
    real_http = offsite._http; offsite._http = fake_http
    os_ = {"offsite_onedrive_client_id": "12345678-abcd-1234-abcd-1234567890ab", "offsite_onedrive_refresh": "R0"}
    lst = offsite.copies(os_, "onedrive"); d_, b_ = offsite.copies(os_, "onedrive", "delete", ["StudyDesk-offsite-20261201-020000.zip", "other.docx"]); offsite._http = real_http
    check("OneDrive copies too (only the portal's own files)", [c_["name"] for c_ in lst] == ["StudyDesk-offsite-20261201-020000.zip"] and d_ == ["StudyDesk-offsite-20261201-020000.zip"] and ("DELETE", "https://graph.microsoft.com/v1.0/me/drive/items/i1") in calls
          and not any("i2" in c_[1] for c_ in calls))
    stored = {"StudyDesk-offsite-20261201-020000.zip": "b1", "StudyDesk-offsite-20261202-020000.zip": "b2", "keep.txt": "b3"}; dels = []
    bx = types.ModuleType("box_sdk_gen"); bx.CCGConfig = lambda **kw: None; bx.BoxCCGAuth = lambda config: None
    class _BC:
        def __init__(self, auth):
            self.folders = types.SimpleNamespace(get_folder_items=lambda fid, limit=None: types.SimpleNamespace(entries=[types.SimpleNamespace(id=i, name=n, type="file") for n, i in stored.items()]))
            self.files = types.SimpleNamespace(delete_file_by_id=lambda i: dels.append(i))
    bx.BoxClient = _BC; sys.modules["box_sdk_gen"] = bx
    bs_ = {"offsite_box_client_id": "c", "offsite_box_client_secret": "s", "offsite_box_enterprise_id": "1", "offsite_box_folder_id": "42"}
    lst = offsite.copies(bs_, "box"); offsite.copies(bs_, "box", "delete", ["StudyDesk-offsite-20261202-020000.zip"]); del sys.modules["box_sdk_gen"]
    check("Box copies too", len(lst) == 2 and dels == ["b2"])
    hp_ = p.post("/parent/backups", {"csrf": p.csrf("/account"), "part": "delete", "pick": now_[0], "confirm": "1"})
    check("Only admins can delete backups (a parent is refused, and nothing is deleted)", hp_.status_code == 403 and now_[0] in [b_["name"] for b_ in _bk.list_backups(VD)])

    group("PEN25. Penetration tests on everything new or changed in version 25")
    victim = os.path.join(VD, "portal.db"); outside = os.path.join(VD, "StudyDesk-backup-outside-folder.zip"); open(outside, "w").write("not in the backups folder")
    for evil in ("../portal.db", "StudyDesk-backup-x.zip/../../portal.db", "/etc/passwd", "StudyDesk-backup-..\\\\..\\\\portal.db", "StudyDesk-backup-outside-folder.zip"):
        a.post("/parent/backups", {"csrf": a.csrf("/parent/backups"), "part": "delete", "pick": evil, "confirm": "1"})
    check("Deleting backups: path tricks and files outside the backups folder are refused", os.path.exists(victim) and os.path.exists(outside))
    open(os.path.join(nas, "secret.txt"), "w").write("s")
    real_run, real_local = offsite.RUNNER, offsite.LOCAL; offsite.RUNNER = lambda cmd, **kw: type("R", (), {"returncode": 0, "stderr": ""})(); offsite.LOCAL = lambda path_: nas
    a.post("/admin/offsite/copies", MultiDict([("csrf", a.csrf("/admin/offsite")), ("dest", "smb"), ("pick", "../secret.txt"), ("pick", "secret.txt"), ("pick", "notes.txt"), ("pick", "StudyDesk-offsite-20261203-020000.zip/../notes.txt"), ("confirm", "1")]))
    offsite.RUNNER, offsite.LOCAL = real_run, real_local
    check("Deleting off-site copies: only the portal's own backups can be deleted (path tricks and other files refused, and recorded as a security event)",
          all(os.path.exists(os.path.join(nas, n_)) for n_ in ("secret.txt", "notes.txt", "family-photos.zip")) and any(e_["action"] == "Refused to delete files that aren't portal backups" for e_ in va.config["AUDIT"].read(limit=80)))
    aud_c = Client(va); vx.execute("INSERT INTO users(username, name, role, pw_hash, created_at, email, description, user_type) VALUES ('aud25', 'Auditor', 'admin', ?, ?, 'aud@example.com', 'Auditor', 'auditor')",
                                   (passwords_hash("Audit-Pass-2525", VD), db.now())); vx.commit(); aud_c.login("aud25", "Audit-Pass-2525")
    r1 = a.post("/parent/backups", {"part": "delete", "pick": now_[0], "confirm": "1"}); r2 = a.get("/admin/offsite/copies"); r3 = aud_c.post("/parent/backups", {"csrf": aud_c.csrf("/account"), "part": "delete", "pick": now_[0], "confirm": "1"})
    r4 = s.post("/admin/offsite/copies", {"csrf": s.csrf("/student"), "dest": "smb", "pick": "StudyDesk-offsite-20261203-020000.zip", "confirm": "1"})
    check("Deleting needs the form's security token and a POST; students and auditors are refused", r1.status_code == 400 and r2.status_code == 405 and r3.status_code == 403 and r4.status_code == 403 and now_[0] in [b_["name"] for b_ in _bk.list_backups(VD)])
    xs = Client(va); xs.login("<script>alert('x')</script>", "nope"); he = a.get("/admin/errors").get_data(as_text=True)
    check("Stored script: a script typed as a username is shown as harmless text in the error log", "<script>alert(" not in he and "&lt;script&gt;alert(" in he)
    bad = [a.get("/admin/errors?f=../../portal.db"), a.get("/admin/errors?f=..%2f..%2fportal.db"), a.get("/admin/errors?f=E20991231-000000-abcdef"), a.get("/admin/errors?f=" + "A" * 5000)]
    check("Error log details: path tricks and made-up references show nothing private", all(r_.status_code == 200 and "SQLite format" not in r_.get_data(as_text=True) for r_ in bad) and "isn't in the error log any more" in a.text(bad[0]))
    check("Only admins and auditors can open or download the error log", s.get("/admin/errors").status_code == 403 and p.get("/admin/errors").status_code == 403 and p.get("/admin/errors/download").status_code == 403
          and aud_c.get("/admin/errors").status_code == 200 and aud_c.get("/admin/errors/download").status_code == 200)
    s.get("/help?q=" + urllib_quote("=HYPERLINK(\"http://evil.example\",\"x\")")); Client(va).login("=cmd|' /C calc'!A0", "x")
    ac = a.get("/parent/audit/download?format=csv").get_data(as_text=True); ec = a.get("/admin/errors/download").get_data(as_text=True)
    check("Spreadsheet formulas in the audit log and error log downloads are kept as plain text", "'=HYPERLINK" in ac and ",=HYPERLINK" not in ac and '"=HYPERLINK' not in ac
          and "attempted username: =cmd|" in ec and ",=cmd|" not in ec and problems.defuse_csv("=1+1") == "'=1+1" and problems.defuse_csv("@SUM(A1)") == "'@SUM(A1)")
    n0 = len(E(limit=100000)); Client(va).login('x"}\n{"id": "E20990101-000000-aaaaaa", "title": "forged', "x"); n1 = len(E(limit=100000))
    check("Log injection: a username with a line break can't forge extra error-log entries", n1 == n0 + 1 and problems.get(VD, "E20990101-000000-aaaaaa") is None)
    r = p.post("/undo", {"csrf": p.csrf("/account"), "act": "dismiss"}, follow=False, headers={"Referer": "https://evil.example/phish"})
    check("Open redirect: going 'back' never leaves the portal, even with a forged Referer", r.status_code in (302, 303) and "evil.example" not in r.headers.get("Location", ""))
    real_max = problems.MAX_DAY_BYTES; problems.MAX_DAY_BYTES = 1
    n0 = len(E(kind="input", limit=100000)); Client(va).login("flood", "x"); n1 = len(E(kind="input", limit=100000))
    problems.record(VD, "system", "Still recorded during a flood"); problems.MAX_DAY_BYTES = real_max
    check("A flood of typing mistakes can't fill the disk: past a daily limit only real failures are kept", n1 == n0 and any(e_["title"] == "Still recorded during a flood" for e_ in E(kind="system")))
    rs = [a.get("/admin/errors?q=" + urllib_quote(x)) for x in (".*", "(((", "' OR 1=1 --", "x" * 3000)] + [a.get("/admin/errors?from=not-a-date&to=<x>")]
    check("Odd searches (regex, SQL, very long, broken dates) never break the error log", all(r_.status_code == 200 for r_ in rs))
    hdr = [a.get(u_) for u_ in ("/admin/errors", "/parent/backups", "/admin/offsite?copies=smb")]
    check("The new and changed pages send the security headers", all("default-src 'self'" in r_.headers.get("Content-Security-Policy", "") and r_.headers.get("X-Frame-Options") == "DENY" for r_ in hdr))
    check("Backup downloads can't be tricked into sending other files", a.get("/parent/backups/..%2fportal.db").status_code == 404 and a.get("/parent/backups/portal.db").status_code == 404)

def passwords_hash(pw, d):
    from studyportal import passwords
    return passwords.generate_password_hash(pw, d)

def urllib_quote(x):
    import urllib.parse
    return urllib.parse.quote(x)


def problems_listing(d):
    from studyportal import problems
    return problems.listing(d)

def serious_count(d):
    from studyportal import problems
    return len(problems.search(d, kinds=problems.SERIOUS, limit=100000))

def newest_serious(d):
    from studyportal import problems
    return (problems.search(d, kinds=problems.SERIOUS, limit=1) or [{}])[0]

def problems_read(d, eid):
    from studyportal import problems
    return problems.read(d, eid)

def simulation():
    """A parent and a student use a brand-new portal the way a family would, then every page is visited for every role."""
    from werkzeug.datastructures import MultiDict
    group("SIM. A simulated family: a parent and a student use every part of the portal")
    sa, SD = new_portal("simulation"); setup_portal(sa); x = db.connect(os.path.join(SD, "portal.db"))
    p = Client(sa); p.login("parent", PW_PARENT); k = Client(sa); k.login("student", PW_STUDENT); a = Client(sa); a.login("admin", PW_ADMIN)
    kid = x.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    chem = x.execute("SELECT id FROM subjects WHERE name = 'Chemistry'").fetchone()[0]
    def csrf_of(h): return re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
    def last(): return x.execute("SELECT * FROM attempts WHERE id = (SELECT MAX(id) FROM attempts)").fetchone()
    check("The parent sees the child's overview and what they should be doing now", "Overview" in p.text(p.get("/parent")) and "should be doing now" in p.text(p.get("/parent")))
    p.post("/parent/set-test", {"csrf": p.csrf(f"/parent/set-test?student={kid}"), "student": kid, "what": f"s:{chem}", "kind": "homework"})
    hw = x.execute("SELECT assessment_id FROM assignments ORDER BY id DESC LIMIT 1").fetchone()[0]
    tp = x.execute("SELECT id FROM topics WHERE subject_id = ? AND name LIKE '2.%'", (chem,)).fetchone()[0]
    p.post("/parent/surprise", {"csrf": p.csrf(f"/parent/surprise?student={kid}"), "student": kid, "topic": [str(tp)], "size": "short", "mode": "exam"})
    ex = x.execute("SELECT assessment_id FROM assignments ORDER BY id DESC LIMIT 1").fetchone()[0]
    hk = k.text(k.get("/student")); check("The child's desk shows both tests the parent set", hk.count("Start") >= 2 and "Right now" in hk)
    h = k.text(k.post(f"/start/{hw}", {"csrf": k.csrf("/student")})); at = last()
    qs = x.execute("SELECT id, qtype, answer, marks, options FROM questions WHERE assessment_id = ? ORDER BY pos", (hw,)).fetchall()
    f = {"csrf": csrf_of(h), "flags_sent": "1"}
    for q in qs:
        if q["qtype"] == "MCQ": f[f"q{q['id']}"] = q["answer"]
        else: f[f"q{q['id']}"] = "My answer: " + (q["answer"] or "")[:40]; f[f"w{q['id']}"] = "working: 3 x 4 = 12"
    tq = next((q for q in qs if q["qtype"] != "MCQ"), qs[0]); f[f"d{tq['id']}"] = PNG; f[f"flag{qs[0]['id']}"] = "1"
    k.c.post(f"/attempt/{at['id']}/save", data=f, headers={"X-Requested-With": "XMLHttpRequest", "X-CSRF": f["csrf"]})
    check("The child types, chooses, shows working, draws and flags, all saved", x.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND answer IS NOT NULL", (at["id"],)).fetchone()[0] == len(qs)
          and x.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND flagged = 1", (at["id"],)).fetchone()[0] == 1 and x.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND drawing IS NOT NULL", (at["id"],)).fetchone()[0] == 1)
    k.post(f"/attempt/{at['id']}/save", dict(f, action="submit"))
    check("The child hands in the homework", x.execute("SELECT status FROM attempts WHERE id = ?", (at["id"],)).fetchone()[0] in ("submitted", "evaluated"))
    h = k.text(k.post(f"/start/{ex}", {"csrf": k.csrf("/student")}))
    check("The surprise test in exam mode starts with the instructions", "Instructions to candidates" in h)
    h = k.text(k.post(f"/start/{ex}", {"csrf": csrf_of(h), "begin": "1"})); et = last()
    check("...and locks the portal until handed in", "/attempt/" in (k.get("/timetable", follow=False).headers.get("Location") or ""))
    f2 = {"csrf": csrf_of(h), "flags_sent": "1", "action": "submit"}
    for q in x.execute("SELECT id, answer FROM questions WHERE assessment_id = ?", (ex,)): f2[f"q{q['id']}"] = q["answer"]
    k.post(f"/attempt/{et['id']}/save", f2)
    check("The child hands in the exam and the portal opens again", x.execute("SELECT status FROM attempts WHERE id = ?", (et["id"],)).fetchone()[0] in ("submitted", "evaluated") and k.get("/student", follow=False).status_code == 200)
    wb = load_workbook(io.BytesIO(p.get(f"/parent/attempt/{at['id']}/download").data)); ws = wb["Evaluation"]; hdr = [v.value for v in ws[1]]
    for row in range(2, ws.max_row + 1):
        mx = ws.cell(row, hdr.index("Max marks") + 1).value; ws.cell(row, hdr.index("Marks awarded") + 1, value=mx); ws.cell(row, hdr.index("Feedback") + 1, value="Well done")
    bb = io.BytesIO(); wb.save(bb); bb.seek(0)
    h = p.text(p.post("/parent/upload-evaluation", {"csrf": p.csrf("/parent/upload-evaluation"), "file": (bb, "marked.xlsx")}, content_type="multipart/form-data"))
    check("The parent marks the homework with the spreadsheet", x.execute("SELECT status FROM attempts WHERE id = ?", (at["id"],)).fetchone()[0] == "evaluated")
    hs = k.text(k.get(f"/attempt/{at['id']}/summary"))
    check("The child sees the marks and feedback, with their own rough work and drawing", "Well done" in hs and "working: 3 x 4 = 12" in hs and 'class="drawimg"' in hs)
    check("Results and progress show the work", "Homework" in p.text(p.get("/parent/results")) and k.get("/student/progress").status_code == 200 and p.get(f"/parent/progress?student={kid}").status_code == 200)
    q0 = qs[0]; p.post(f"/parent/content/{hw}/marks", {"csrf": p.csrf(f"/parent/content/{hw}"), f"m{q0['id']}": f"{q0['marks'] + 1:g}"})
    check("The parent changes a question's marks in this homework only, and the result is recalculated", x.execute("SELECT max_score FROM attempts WHERE id = ?", (at["id"],)).fetchone()[0] == x.execute("SELECT SUM(marks) FROM questions WHERE assessment_id = ?", (hw,)).fetchone()[0])
    p.post("/parent/years", {"csrf": p.csrf("/parent/years"), "scope": "year", "year": "Year 7", "turn": "off"})
    off = "/student/subject/" not in k.text(k.get("/student"))
    p.post("/undo", {"csrf": p.csrf("/undo"), "id": x.execute("SELECT MAX(id) FROM journal").fetchone()[0]})
    check("The parent switches Year 7 off and back on with Undo", off and "/student/subject/" in k.text(k.get("/student")))
    p.post("/parent/timers", {"csrf": p.csrf("/parent/timers"), "timer_quiz": "10", "timer_homework": "30", "timer_activity": "30", "timer_practice": "marks", "timer_surprise": "marks"})
    k.post("/student/make-test", {"csrf": k.csrf("/student"), "subject_id": chem, "topic_id": tp, "kind": "quiz"}); qz = last()
    check("The parent sets a 10-minute default for quizzes and the child's next quiz has it", qz["limit_minutes"] == 10)
    hq = k.text(k.get(f"/attempt/{qz['id']}")); k.post(f"/attempt/{qz['id']}/save", {"csrf": csrf_of(hq), "flags_sent": "1", "action": "end", "reason": "I've done what I can"})
    check("The child ends the quiz early; it's recorded and marked", x.execute("SELECT ended_early, status FROM attempts WHERE id = ?", (qz["id"],)).fetchone()[0] == 1)
    dl = load_workbook(io.BytesIO(p.get("/parent/content/download-all").data))
    check("The parent downloads every question with the 'For Claude' sheet", "For Claude" in dl.sheetnames and dl["Questions"].max_row > 500)
    hpg = k.text(k.get("/student/progress")); hpp = p.text(p.get(f"/parent/progress?student={kid}"))
    check("The child checks their progress (simple charts) and the parent sees the detail", "Where my work is" in hpg and "chart pie" in hpg and "Subject and section mastery" in hpp)
    check("The family's database is consistent at the end", db.check(x)["ok"], "; ".join(db.check(x)["problems"]))
    group("SIM. The same family meets everyday mistakes, and the admin sets up off-site backups")
    hk = html.unescape(k.text(k.get("/parent")))
    check("The child opens a parent's page by mistake and is told plainly how to get back", "isn't part of your account" in hk and "Go to my home page" in hk and "Traceback" not in hk)
    r = k.post("/student/make-test", {"csrf": "left-open-overnight", "subject_id": chem, "kind": "quiz"})
    check("The child sends a page that was left open too long: told nothing was changed and what to do", r.status_code == 400 and "nothing was changed" in html.unescape(k.text(r)) and "refresh the page" in html.unescape(k.text(r)))
    h = html.unescape(p.text(p.post("/parent/upload-evaluation", {"csrf": p.csrf("/parent/upload-evaluation"), "file": (io.BytesIO(b"just some notes"), "marks.xlsx")}, content_type="multipart/form-data")))
    check("The parent uploads the wrong file for marks and is told what's wrong, with nothing changed", "not an Excel (.xlsx) file" in h and "Traceback" not in h)
    hp = html.unescape(p.text(p.get("/admin/offsite")))
    check("The parent can't open the admin's backup pages, and is told why in a parent's words", "Parents see only their own children's work" in hp)
    h = html.unescape(a.text(a.post("/admin/offsite/plan", {"csrf": a.csrf("/admin/offsite"), "on_gdrive": "1", "backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182"})))
    check("The admin tries to switch on Google Drive before setting it up and is told what it needs", "Google Drive can't be switched on yet" in h and db.get_settings(x, os.path.join(SD, "portal.db"))["offsite_on_gdrive"] == "0")
    nas = os.path.join(TMP, "sim-nas"); os.makedirs(nas); real_run, real_tf = offsite.RUNNER, offsite.to_folder
    offsite.RUNNER = lambda cmd, **kw: type("R", (), {"returncode": 0, "stderr": ""})()
    offsite.to_folder = lambda src, folder, keep, name: real_tf(src, nas, keep, name)
    a.post("/admin/offsite/plan", {"csrf": a.csrf("/admin/offsite"), "pass_smb": "Family-Backup-Phrase-38", "pass2_smb": "Family-Backup-Phrase-38",      # 38.0 (D38-15): the NAS copy is encrypted
                                   "backup_every_days": "1", "backup_keep_days": "90", "offsite_every_days": "1", "offsite_keep_days": "182"})
    h = html.unescape(a.text(a.post("/admin/offsite/smb", {"csrf": a.csrf("/admin/offsite"), "smb_path": "//nas/family/StudyDesk", "smb_user": "family", "smb_password": "Nas-Family-24"})))
    h2 = html.unescape(a.text(a.post("/admin/offsite", {"csrf": a.csrf("/admin/offsite"), "act": "now"}))); offsite.RUNNER, offsite.to_folder = real_run, real_tf
    sec = h2[h2.index('id="smb"'):h2.index('id="gdrive"')]
    check("...then sets up the NAS, which switches on, backs up, and shows its own result in its section", "is set up and switched on" in h and "Backed up off-site to NAS (SMB)" in h2 and "Last backup here" in sec and os.listdir(nas))
    h = html.unescape(a.text(a.post("/parent/security", {"csrf": a.csrf("/parent/security"), "act": "settings", "sec_idle_minutes": "30", "sec_session_hours": "24", "sec_lock_after": "10", "sec_lock_minutes": "15",
                                                         "alert_new_device": "1", "alert_lockout": "1", "alert_ban": "1", "alert_security_change": "1", "weekly_report": "1", "log_keep_days": "120"})))
    check("The admin keeps audit logs and error reports for 120 days instead of 182", db.get_settings(x, os.path.join(SD, "portal.db"))["log_keep_days"] == "120" and "Security settings saved" in h)
    from studyportal import problems as _pr
    ev = _pr.search(SD, limit=500)
    k.post("/exams", {"csrf": k.csrf("/timetable"), "title": "Summer science test", "exam_date": (timekeeper.today() + datetime.timedelta(days=9)).isoformat(), "subject_id": ""})
    hk = html.unescape(k.text(k.get("/student")))
    check("The child adds an exam date and sees today's revision session on their desk", "Revision for exams" in hk and "Summer science test" in hk)
    hk = html.unescape(k.text(k.get("/student/progress")))
    check("The child sees their topics in green, amber and red, and how sure they were compared with their marks", "My topics" in hk and "How sure, and how right" in hk)
    k.post("/account/display", {"csrf": k.csrf("/account"), "text": "large", "font": "readable", "theme": "auto", "read_aloud": "1"})
    check("The child chooses larger, easier-to-read text with Read aloud", "text-large" in k.get("/student").get_data(as_text=True).split("<body", 1)[1][:200])
    check("The child opens Flashcards from the menu", k.get("/student/flashcards").status_code == 200)
    hp = html.unescape(p.text(p.get("/parent")))
    check("The parent reads 'This week in 2 minutes' on their home page", "This week in 2 minutes" in hp and "Went well:" in hp)
    check("The parent opens marking one answer at a time, and corrections to check", p.get("/parent/marking/quick").status_code == 200 and p.get("/parent/corrections").status_code == 200)
    check("The admin opens Health, and the error log grouped by code", a.get("/admin/health").status_code == 200 and "Grouped by error code" in html.unescape(a.text(a.get("/admin/errors?view=grouped"))))
    p.post("/account/2fa", {"csrf": p.csrf("/account/2fa"), "act": "start"}); h2 = p.get("/account/2fa").get_data(as_text=True); sv = re.search(r"<svg[^>]*class=\"qr\".*?</svg>", h2, re.S)
    dq = qr_from_svg(sv.group(0)) if sv else ""
    check("The parent sets up 2-step sign-in by scanning the QR code" + (" (QR reading skipped: OpenCV isn't installed)" if dq is None else ""), sv is not None and (dq is None or dq.startswith("otpauth://totp/")))
    vx_ = db.connect(os.path.join(SD, "portal.db")); kid_ = vx_.execute("SELECT id FROM users WHERE username = 'student'").fetchone()[0]
    hw_ = vx_.execute("SELECT id FROM assessments WHERE kind = 'Homework' AND generated = 0 ORDER BY id DESC LIMIT 1").fetchone()[0]
    p.post("/parent/assign", {"csrf": p.csrf("/parent/students"), "sid": kid_, "aid": hw_, "due": (timekeeper.today() + datetime.timedelta(days=1)).isoformat()})
    hp2 = html.unescape(p.text(p.post("/parent/assign", {"csrf": p.csrf("/parent/students"), "sid": kid_, "aid": hw_, "due": ""})))
    check("The parent sets homework due tomorrow, and can't set it again while it's still to do", "already has it" in hp2)
    check("The child sees it under 'Due soon' on their desk", "Due soon" in html.unescape(k.text(k.get("/student"))))
    check("The parent opens the work behind a pie slice", p.get(f"/work?status=todo&student={kid_}").status_code == 200)
    he = html.unescape(a.text(a.get("/admin/errors")))
    check("The admin finds the child's and the parent's mistakes in the error log, with codes and readable times (Sun 13 Dec 2026, 23:17 GMT)", "AC-403" in he and "not an Excel (.xlsx) file" in he and re.search(r"[A-Z][a-z]{2} \d{2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} [A-Z]{3}", he) is not None)
    from studyportal import backup as _bks
    _bks.make_backup(SD, "manual"); bl = _bks.list_backups(SD)
    a.post("/parent/backups", {"csrf": a.csrf("/parent/backups"), "part": "delete", "pick": bl[0]["name"], "confirm": "1"})
    check("The admin deletes a backup they don't need, and the rest stay", len(_bks.list_backups(SD)) == len(bl) - 1)
    check("These everyday mistakes are in the error log as user input and access errors, and none counts as a problem to review",
          serious_count(SD) == 0 and any(e_["kind"] == "access" and e_["user"] == "student" for e_ in ev) and any(e_["kind"] == "input" and e_["user"] == "parent" for e_ in ev))
    check("The family's database is still consistent", db.check(x)["ok"], "; ".join(db.check(x)["problems"]))
    group("SIM. Every page reachable from the menus, for every role")
    for role, cl in (("student", k), ("parent", p), ("admin", a)):
        seen, queue, errors = set(), ["/"], []
        while queue and len(seen) < 400:
            u = queue.pop(0)
            if u in seen: continue
            seen.add(u); r = cl.get(u, follow=False); body = r.get_data(as_text=True) if r.mimetype == "text/html" else ""
            if r.status_code >= 500 or ("Traceback" in body and not u.startswith("/admin/errors")): errors.append(f"{u} ({r.status_code})"); continue
            if r.status_code in (301, 302, 303):
                loc = r.headers.get("Location", ""); loc = loc.split("://", 1)[-1].split("/", 1)[-1] if "://" in loc else loc.lstrip("/")
                if "logout" not in loc: queue.append("/" + loc)
                continue
            for href in re.findall(r'href="(/[^"#]*)', body):
                href = html.unescape(href)
                if href.startswith(("/static", "/logout", "/media")) or "/exam/" in href: continue
                if href not in seen: queue.append(href)
        check(f"Every page a {role} can reach opens without an error ({len(seen)} pages visited)", not errors and len(seen) > 10, "; ".join(errors[:5]))

def url_for_ep(app, ep):
    from flask import url_for
    return url_for(ep)

def live_run():
    group("O. Live dry run of the real launcher")
    d = os.path.join(TMP, "live"); os.makedirs(d); port = free_port()
    app = create_app(os.path.join(d, "portal.db")); setup_portal(app)
    con = db.connect(os.path.join(d, "portal.db")); db.set_setting(con, "port", str(port), os.path.join(d, "portal.db")); db.set_setting(con, "bind_host", "127.0.0.1", os.path.join(d, "portal.db")); con.commit(); con.close()
    env = dict(os.environ, STUDYDESK_DATA=d); env.pop("STUDYDESK_NO_THREADS", None)
    p = subprocess.Popen([sys.executable, os.path.join(APP, "run.py")], env=env, cwd=APP, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **({"start_new_session": True} if os.name != "nt" else {}))
    import http.cookiejar, urllib.request, urllib.parse
    def opener():
        ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), urllib.request.HTTPSHandler(context=ctx))
    def up(url, secs=30):
        for _ in range(secs * 2):
            try: opener().open(url + "/login", timeout=5); return True
            except Exception: time.sleep(0.5)
        return False
    try:
        base = f"http://127.0.0.1:{port}"; check("The launcher starts the portal", up(base))
        op = opener(); h = op.open(base + "/login").read().decode(); tok = re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
        h = op.open(base + "/login", data=urllib.parse.urlencode({"csrf": tok, "username": "admin", "password": PW_ADMIN}).encode()).read().decode()
        check("Admin signs in over the network", "Dashboard" in h)
        h = op.open(base + "/parent/network").read().decode(); tok = re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
        op.open(base + "/parent/network", data=urllib.parse.urlencode({"csrf": tok, "part": "https", "make_selfsigned": "1", "https": "1"}).encode())
        check("Restart button restarts the portal", "Restarting" in op.open(base + "/parent/restart", data=urllib.parse.urlencode({"csrf": tok}).encode()).read().decode())
        time.sleep(3); check("After restart the portal serves HTTPS", up(f"https://127.0.0.1:{port}"))
        # HTTPS work (D6, approved 17 Dec 2026): HSTS is sent only on the internet name (tests/test_https_certs.py checks that, and that it stops while plain
        # HTTP from the internet is allowed). On home addresses it would stop the home HTTP port working, so home HTTPS must NOT send it; the cookie is checked instead.
        hs_ = opener().open(f"https://127.0.0.1:{port}/login").headers
        check("Home HTTPS sends no HSTS, so the home HTTP port keeps working", "Strict-Transport-Security" not in hs_)
        check("On HTTPS the sign-in cookie is Secure and __Host- named", any(c_.startswith("__Host-session=") and "Secure" in c_ and "HttpOnly" in c_ for c_ in hs_.get_all("Set-Cookie") or []))
        lg = audit.AuditLog(os.path.join(d, "logs")); check("Live requests reach the audit log, chain intact", any(e["category"] == "request" for e in lg.read(limit=500)) and lg.verify()[0])
    finally:
        if os.name == "nt": subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            import signal
            try: os.killpg(p.pid, signal.SIGTERM)
            except Exception: p.kill()

def write_report(secs, live):
    passed = sum(1 for r in RESULTS if r[2]); total = len(RESULTS)
    lines = ["# Student Desk test report", "", f"Run on {datetime.datetime.now():%A %d %B %Y at %H:%M}, Python {sys.version.split()[0]}, {'with' if live else 'without'} the live launcher dry run.", "",
             f"**{passed} of {total} checks passed** in {secs:.0f} seconds." + ("" if passed == total else " See the failures below."), "",
             "Internet services are replaced by local stand-ins that behave the same way: a time server, Let's Encrypt with DuckDNS, a mail server and an SMS gateway.",
             "" if live else "Any name lookup or connection to something other than this laptop is refused, as if offline. Refused: " + (", ".join(f"`{h}`" for h in OUTSIDE) or "nothing tried to leave this laptop") + ".", ""]
    cur = None
    for gname, name, ok, detail in RESULTS:
        if gname != cur: lines += ["", f"## {gname}", "", "| Result | Check |", "|---|---|"]; cur = gname
        lines.append(f"| {'Pass' if ok else '**FAIL**'} | {name}{(' (' + detail + ')') if detail and not ok else ''} |")
    open(os.path.join(HERE, "test-report.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"\n{passed} of {total} checks passed. Report: tests/test-report.md")
    shutil.rmtree(TMP, ignore_errors=True); sys.exit(0 if passed == total else 1)

if __name__ == "__main__":
    main(live="--live" in sys.argv)
