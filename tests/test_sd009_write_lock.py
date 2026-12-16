"""SD-009: setting a test, a surprise test or practice on a weak topic failed with "database is locked" (500) when another
request committed a write while the new test was being built. The route opened a SAVEPOINT with no transaction open, so SQLite
started a deferred (read) transaction; the first INSERT then had to upgrade it, which SQLite refuses at once (no busy wait) when
another connection committed in between. The fix takes the write lock first (BEGIN IMMEDIATE) when no transaction is open.

The race is made certain here: the portal's own connection is a spy that, at the first SELECT after the savepoint, has a
second connection commit a small write (with a short timeout: once the portal holds the write lock it just gives up).
Old code: 500. Fixed code: the work is set."""
import datetime
import sqlite3

import pytest

from studyportal import db

REAL_CONNECT = sqlite3.connect
RACE = {"armed": False, "fired": 0, "other_wrote": 0, "path": None}


class RacingConnection(sqlite3.Connection):
    """After a SAVEPOINT, the next SELECT is followed by another connection's committed write (only while armed)."""
    pending = False

    def execute(self, sql, *a, **k):
        cur = super().execute(sql, *a, **k)
        s = sql.lstrip().upper()
        if RACE["armed"] and s.startswith("SAVEPOINT"): self.pending = True
        elif self.pending and s.startswith("SELECT"):
            self.pending = False; RACE["fired"] += 1
            other = REAL_CONNECT(RACE["path"], timeout=0.2)
            try:
                other.execute("INSERT INTO settings(key, value) VALUES ('sd009_other_writer', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                              (str(RACE["fired"]),)); other.commit(); RACE["other_wrote"] += 1
            except sqlite3.OperationalError: pass                       # the portal already holds the write lock: the other writer waits its turn
            finally: other.close()
        return cur


@pytest.fixture
def racing(portal, monkeypatch):
    RACE.update(armed=False, fired=0, other_wrote=0, path=portal.db_path)
    monkeypatch.setattr(db.sqlite3, "connect", lambda *a, **k: REAL_CONNECT(*a, factory=RacingConnection, **k))
    yield RACE
    RACE["armed"] = False


def topic_with_work(portal):
    return portal.one("SELECT t.id FROM topics t JOIN subjects s ON s.id = t.subject_id JOIN assessments a ON a.topic_id = t.id "
                      "WHERE s.name = 'Biology' AND a.generated = 0 AND a.active = 1 GROUP BY t.id HAVING COUNT(a.id) > 2 ORDER BY t.id LIMIT 1 OFFSET 2")[0]


def assignments(portal, sid):
    return portal.one("SELECT COUNT(*) FROM assignments WHERE student_id = ?", (sid,))[0]


def generated(portal):
    return portal.one("SELECT COUNT(*) FROM assessments WHERE generated = 1")[0]


def post_raced(client, racing, url, data):
    data = dict(data, csrf=client.csrf("/parent"))
    racing["armed"] = True
    try: r = client.post(url, data, follow=False)
    finally: racing["armed"] = False
    return r


@pytest.mark.parametrize("kind", ["quiz", "homework"])
def test_set_test_survives_a_write_from_another_request(portal, racing, kind):
    c = portal.client("parent"); sid = portal.ids["student"]; tp = topic_with_work(portal)
    due = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
    n = assignments(portal, sid)
    r = post_raced(c, racing, f"/parent/set-test?student={sid}", {"student": str(sid), "what": f"t:{tp}", "kind": kind, "due": due})
    assert racing["fired"] >= 1                                                  # the race really happened
    assert r.status_code in (302, 303), (r.status_code, c.text(r)[-300:])
    assert assignments(portal, sid) == n + 1


def test_surprise_test_survives_a_write_from_another_request(portal, racing):
    c = portal.client("parent"); sid = portal.ids["student"]
    topics = [r[0] for r in portal.q("SELECT t.id FROM topics t JOIN subjects s ON s.id = t.subject_id JOIN assessments a ON a.topic_id = t.id "
                                     "WHERE s.name = 'Biology' AND a.generated = 0 AND a.active = 1 GROUP BY t.id ORDER BY t.id LIMIT 2")]
    n = assignments(portal, sid)
    r = post_raced(c, racing, f"/parent/surprise?student={sid}", {"student": str(sid), "topic": [str(t) for t in topics], "size": "10", "title": "Race check"})
    assert racing["fired"] >= 1
    assert r.status_code in (302, 303), (r.status_code, c.text(r)[-300:])
    assert assignments(portal, sid) == n + 1


def test_practice_on_a_weak_topic_survives_a_write_from_another_request(portal, racing):
    c = portal.client("parent"); sid = portal.ids["student"]; tp = topic_with_work(portal)
    n = assignments(portal, sid)
    r = post_raced(c, racing, "/parent/practise-weak", {"sid": str(sid), "topic_id": str(tp)})
    assert racing["fired"] >= 1
    assert r.status_code in (302, 303), (r.status_code, c.text(r)[-300:])
    assert assignments(portal, sid) == n + 1


def test_without_another_writer_nothing_changes(portal, racing):
    """Without a race: every test built is either set or rolled back (never left behind), and no transaction stays open after the request."""
    c = portal.client("parent"); sid = portal.ids["student"]; tp = topic_with_work(portal)
    data = {"student": str(sid), "what": f"t:{tp}", "kind": "activity"}
    for _ in range(3):                                                           # the same again may be refused as a duplicate: then it's rolled back
        n, g0 = assignments(portal, sid), generated(portal)
        r = c.post(f"/parent/set-test?student={sid}", dict(data, csrf=c.csrf("/parent")), follow=False)
        assert r.status_code in (302, 303), r.status_code
        assert generated(portal) - g0 == assignments(portal, sid) - n
    other = REAL_CONNECT(portal.db_path, timeout=1); other.execute("INSERT INTO settings(key, value) VALUES ('sd009_after', '1') ON CONFLICT(key) DO UPDATE SET value = '1'"); other.commit(); other.close()
