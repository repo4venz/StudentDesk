"""Phase 8 (load) and Phase 9 (sqlmap) findings on the local copy, as regression tests on a throwaway portal.

SD-043: a page opened after more than a minute away records the session's last-seen time in app.before, and that write's
transaction stays open until the request ends (teardown commits), so the request holds the database's write lock while the page
is built and rendered. Under load every other write waits behind it; past the 30 s busy timeout they fail with 'database is locked'
(500). Seen on the local copy on 17 Dec under sqlmap: SY-HOME-B66D GET /student, SY-HOME-ACC3 GET /parent, SY-ERRORS-3326,
SY-ERROR-RESOLVE-FF47 (all in app.before), and SY-TAKE-E202, SY-EXAMS-EDIT-7775 queued behind such requests.

SD-044: the test page's save and heartbeat read per-question times sent by the browser as JSON and assume their shape: a number,
a list or null instead of an object, or a word for a number of seconds, ends in a server error (500) instead of the answer being
saved and the odd times ignored. Infinity or 1e400 (int() raises OverflowError) and deeply nested JSON (RecursionError) are the
same fault, found by the 38.0 session (V38-B49). Seen on the local copy on 17 Dec: SY-SAVE-732C POST /attempt/<id>/save, "'int' object has no
attribute 'items'", from sqlmap's student run (the page itself always sends an object)."""
import datetime
import re
import sqlite3

import pytest

import studyportal.app as A
from studyportal import timekeeper


def other_program_can_write(db_path):
    """True if another connection can take the write lock within half a second (as the next request would, but without waiting 30 s)."""
    other = sqlite3.connect(db_path, timeout=0.5)
    try:
        other.execute("BEGIN IMMEDIATE"); other.rollback(); return True
    except sqlite3.OperationalError as e:
        return str(e)
    finally:
        other.close()


# SD-043, fixed in 38.0 (V38-B48)
def test_a_page_opened_after_a_minute_away_doesnt_hold_the_write_lock_while_it_is_built(portal, monkeypatch):
    p = portal; s = p.client("student"); sid = p.ids["student"]
    during = []
    real = A.render_template
    def spy(*a, **k):
        during.append(other_program_can_write(p.db_path)); return real(*a, **k)
    monkeypatch.setattr(A, "render_template", spy)
    r = s.get("/student")                                        # active a moment ago: no last-seen write, so nothing holds the lock
    assert r.status_code == 200 and during and during[0] is True, during
    away = (timekeeper.now() - datetime.timedelta(minutes=2)).isoformat(sep=" ", timespec="seconds")
    p.con.execute("UPDATE sessions SET last_seen = ? WHERE user_id = ?", (away, sid)); p.con.commit()
    during.clear()
    r = s.get("/student")                                        # back after two minutes: last-seen is recorded, then the page is built
    assert r.status_code == 200 and during, during
    assert during[0] is True, f"while the page was being built, another writer got: {during[0]!r}"
    assert p.one("SELECT MAX(last_seen) FROM sessions WHERE user_id = ?", (sid,))[0] > away         # the last-seen time is still recorded


def started_attempt(p):
    s = p.client("student"); aid = p.one("SELECT id FROM assessments WHERE kind = 'Activity' AND generated = 0 AND active = 1 ORDER BY id DESC LIMIT 1")[0]
    s.post(f"/start/{aid}", {"csrf": s.csrf("/student")}); tid = p.one("SELECT MAX(id) FROM attempts")[0]
    q = p.one("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (aid,))[0]
    token = re.search(r'data-csrf="([0-9a-f]+)"', s.text(s.get(f"/attempt/{tid}"))).group(1)
    return s, tid, q, token


# SD-044, fixed in 38.0 (V38-B49)
@pytest.mark.parametrize("qtimes", ["5", "[1, 2]", "null", '"60"', '{"QID": Infinity}', '{"QID": 1e400}', "[" * 100000 + "]" * 100000],
                         ids=["number", "list", "null", "word", "infinity", "huge", "deeply-nested"])
def test_a_save_with_per_question_times_of_the_wrong_shape_still_saves_the_answer(portal, qtimes):
    p = portal; s, tid, q, token = started_attempt(p)
    r = s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{q}": "kept", "active": "30", "qtimes": qtimes.replace("QID", str(q))}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 200 and r.get_json()["ok"], (r.status_code, s.text(r)[:300])
    assert p.one("SELECT answer FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] == "kept"


# SD-044, fixed in 38.0 (V38-B49)
@pytest.mark.parametrize("body", [[1], {"active": "abc"}, {"q": 5}, {"qi": [1, 2]}, {"active": 10, "idle": {"x": 1}}, {"active": float("inf")}, {"idle": 1e300 * 1e300}],
                         ids=["list", "word", "q-number", "qi-list", "idle-object", "active-infinity", "idle-infinity"])
def test_a_heartbeat_of_the_wrong_shape_is_refused_or_ignored_never_a_server_error(portal, body):
    p = portal; s, tid, q, token = started_attempt(p)
    r = s.c.post(f"/attempt/{tid}/heartbeat", json=body, headers={"X-CSRF": token}, environ_base=s.env())
    assert r.status_code in (200, 400), (r.status_code, r.get_data(as_text=True)[:300])
    r = s.c.post(f"/attempt/{tid}/heartbeat", json={"active": 20, "idle": 5, "q": {str(q): 20}, "qi": {str(q): 5}}, headers={"X-CSRF": token}, environ_base=s.env())
    assert r.status_code == 200 and r.get_json()["ok"]                                              # the next real heartbeat still counts
    assert p.one("SELECT time_spent FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] >= 20


# SD-045: every signed-in page view (any role) runs routes_v28.clear_done_notices, which looks at up to 200 unread notices
# portal-wide and, for each notice about an error (ref "err:<id>", one per server error), calls problems.get, which reads and
# parses that day's whole error log until it finds the entry. On the local copy on 17 Dec, 194 unread error notices and a 5.5 MB
# error log made every signed-in page take about 8 s with nobody else using the portal (GET / 7.7 s, /student 8.3 s, POSTs 0.2 s).
# Under load the page holds the write lock meanwhile when last-seen is stale (SD-043), so other writes time out, each timeout is
# another error and another notice, and pages get slower still.
# SD-045, fixed in 38.0 (V38-B50)
@pytest.mark.parametrize("role", ["student", "parent", "admin"])
def test_unread_error_notices_dont_make_every_page_view_read_the_error_log_again(portal, monkeypatch, role):
    from studyportal import db, problems
    p = portal; data = p.app.config["PATHS"]["data"]
    for i in range(40):
        fn = problems.write(data, f"Load test failure {i}", "OperationalError: database is locked")
        assert fn
        db.notify(p.con, f"Problem: Load test failure {i}. See Admin > Error log ({fn}).", "/admin/errors", audience="admin", ref=f"err:{fn}")
    p.con.commit()
    s = p.client(role); home = "/" + role
    reads = []
    real = problems.entries
    def counting(*a, **k):
        reads.append(a[1:]); return real(*a, **k)
    monkeypatch.setattr(problems, "entries", counting)
    p.con.execute("UPDATE notifications SET seen = 1 WHERE ref LIKE 'err:%'"); p.con.commit()
    assert s.get(home).status_code == 200
    seen_reads = len(reads); reads.clear()                     # the page's own reads (the admin home counts recent errors)
    p.con.execute("UPDATE notifications SET seen = 0 WHERE ref LIKE 'err:%'"); p.con.commit()
    assert s.get(home).status_code == 200
    assert len(reads) - seen_reads <= 1, f"40 unread error notices made one page view read the error log {len(reads) - seen_reads} more times ({seen_reads} without them)"
    assert p.one("SELECT COUNT(*) FROM notifications WHERE ref LIKE 'err:%' AND seen = 0")[0] == 40      # still unread: nobody has dealt with them yet


# SD-045, second part: the admin home reads the last 7 days' error log in full five times per view (the task count in the menu
# and on the page, the "errors this week" figure, and the health summary twice), so it slows down as the error log grows
# (2.5 s on the local copy with 8.6 MB of error logs, even once the error notices were cleared).
# SD-045, fixed in 38.0 (V38-B50)
def test_the_admin_home_reads_the_error_log_at_most_once_per_view(portal, monkeypatch):
    from studyportal import problems
    s = portal.client("admin"); reads = []
    real = problems.entries
    def counting(*a, **k):
        reads.append(a[1:]); return real(*a, **k)
    monkeypatch.setattr(problems, "entries", counting)
    assert s.get("/admin").status_code == 200
    assert len(reads) <= 1, f"one view of the admin home read the error log {len(reads)} times: {reads}"

# SD-046: the Security page (GET /parent/security, admin and auditor) runs AuditLog.verify() on every view, which reads and
# re-hashes every line of every day the audit log keeps (182 days by default), and then reads the log backwards twice more for
# the latest security and firewall events. Every request is one audit line (about 800 bytes), so the page slows down as the
# portal is used: on the local copy on 17 Dec, 94 MB / 118,000 lines took 4.8 s to check with nothing else running, and the page
# took 15-16 s per view (16 s median under the 2-hour soak, 27 s p95), holding one of waitress's 10 threads meanwhile.
AUDIT_ROW = re.compile(r'<li class="(ok|todo)"><span class="pen">[^<]*</span> Audit log intact')


def audit_log_row(s, r):
    m = AUDIT_ROW.search(s.text(r)); assert m, "the Security page no longer shows the 'Audit log intact' check"
    return m.group(1)


@pytest.mark.xfail(strict=True, reason="SD-046 (open for 38.0): the Security page re-checks the whole audit log's hash chain on every view")
def test_the_security_page_doesnt_recheck_the_whole_audit_log_on_every_view(portal, monkeypatch):
    from studyportal import audit
    p = portal; aud = p.app.config["AUDIT"]
    busy_day = timekeeper.today().isoformat()
    for i in range(1000):                                          # a busy day of heartbeats
        aud.write(category="request", action="POST heartbeat", detail="40 ms", status=200, user="student", role="student", method="POST", path=f"/attempt/{i}/heartbeat")
    monkeypatch.setitem(timekeeper.STATE, "offset", (timekeeper.STATE.get("offset") or 0) + 86400)   # the next day: that day's log is closed
    monkeypatch.setitem(timekeeper.STATE, "apply", True)
    assert timekeeper.today().isoformat() > busy_day
    s = p.client("admin")
    r = s.get("/parent/security")                                  # the first view may check the whole log
    assert r.status_code == 200 and audit_log_row(s, r) == "ok"
    hashed = []
    real = audit.AuditLog.digest
    monkeypatch.setattr(audit.AuditLog, "digest", staticmethod(lambda prev, e: hashed.append(1) or real(prev, e)))
    r = s.get("/parent/security")
    assert r.status_code == 200 and audit_log_row(s, r) == "ok"
    assert len(hashed) <= 50, f"the second view of the Security page hashed {len(hashed)} audit lines again, though only a few were added since the first"
    fp = aud.files(busy_day, busy_day)[0]
    with open(fp, encoding="utf-8", newline="") as f: lines = f.readlines()
    lines[100] = lines[100].replace('"40 ms"', '"41 ms"')         # someone edits a closed day's line
    with open(fp, "w", encoding="utf-8", newline="") as f: f.writelines(lines)
    r = s.get("/parent/security")
    assert r.status_code == 200 and audit_log_row(s, r) == "todo", "an edited line in a closed day's audit log is no longer reported on the Security page"
