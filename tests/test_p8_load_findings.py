"""Phase 8 (load) and Phase 9 (sqlmap) findings on the local copy, as regression tests on a throwaway portal.

SD-043: a page opened after more than a minute away records the session's last-seen time in app.before, and that write's
transaction stays open until the request ends (teardown commits), so the request holds the database's write lock while the page
is built and rendered. Under load every other write waits behind it; past the 30 s busy timeout they fail with 'database is locked'
(500). Seen on the local copy on 17 Dec under sqlmap: SY-HOME-B66D GET /student, SY-HOME-ACC3 GET /parent, SY-ERRORS-3326,
SY-ERROR-RESOLVE-FF47 (all in app.before), and SY-TAKE-E202, SY-EXAMS-EDIT-7775 queued behind such requests.

SD-044: the test page's save and heartbeat read per-question times sent by the browser as JSON and assume their shape: a number,
a list or null instead of an object, or a word for a number of seconds, ends in a server error (500) instead of the answer being
saved and the odd times ignored. Seen on the local copy on 17 Dec: SY-SAVE-732C POST /attempt/<id>/save, "'int' object has no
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


@pytest.mark.xfail(strict=True, reason="SD-043 (open for 38.0): the last-seen update in app.before keeps the write lock until the request ends")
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


@pytest.mark.xfail(strict=True, reason="SD-044 (open for 38.0): per-question times that aren't a JSON object end the save in a 500")
@pytest.mark.parametrize("qtimes", ["5", "[1, 2]", "null", '"60"'])
def test_a_save_with_per_question_times_of_the_wrong_shape_still_saves_the_answer(portal, qtimes):
    p = portal; s, tid, q, token = started_attempt(p)
    r = s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{q}": "kept", "active": "30", "qtimes": qtimes}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 200 and r.get_json()["ok"], (r.status_code, s.text(r)[:300])
    assert p.one("SELECT answer FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] == "kept"


@pytest.mark.xfail(strict=True, reason="SD-044 (open for 38.0): a heartbeat whose JSON isn't the shape the page sends ends in a 500")
@pytest.mark.parametrize("body", [[1], {"active": "abc"}, {"q": 5}, {"qi": [1, 2]}, {"active": 10, "idle": {"x": 1}}])
def test_a_heartbeat_of_the_wrong_shape_is_refused_or_ignored_never_a_server_error(portal, body):
    p = portal; s, tid, q, token = started_attempt(p)
    r = s.c.post(f"/attempt/{tid}/heartbeat", json=body, headers={"X-CSRF": token}, environ_base=s.env())
    assert r.status_code in (200, 400), (r.status_code, r.get_data(as_text=True)[:300])
    r = s.c.post(f"/attempt/{tid}/heartbeat", json={"active": 20, "idle": 5, "q": {str(q): 20}, "qi": {str(q): 5}}, headers={"X-CSRF": token}, environ_base=s.env())
    assert r.status_code == 200 and r.get_json()["ok"]                                              # the next real heartbeat still counts
    assert p.one("SELECT time_spent FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] >= 20
