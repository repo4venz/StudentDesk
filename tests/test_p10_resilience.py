"""Phase 10: resilience, on temporary portals only.

- upgrading data from every fixture database (versions 1 to 5) and from a real 36.0 portal (built with 36.0's own program from
  StudentDesk_Portal_v36.0.zip) keeps every row of every table exactly, and ends at the current database version;
- the 36.0 program refuses the upgraded data without changing it; rolling back (the program snapshot and the data backup taken before
  the upgrade, as manage.py rollback does) gives 36.0 its data back exactly, and 36.0 starts on it;
- a restart in the middle of a test keeps every answer and every second, and the child carries on and hands in;
- a database held locked by another program: a save waits and succeeds; if the lock outlasts the wait, the child sees a plain message,
  nothing is half saved, and the save works once the lock is gone;
- the disk filling up during a backup leaves no half-written backup, says so, and the next backup works;
- clock changes: a time-zone change, the clocks going forward or back during a timed exam, and the time-server correction;
- no network at all: every role's main pages still open;
- ten times the questions and attempts: the busiest pages still open quickly;
- backup and restore round trip, plain and encrypted (.sdbk), gives back every row exactly."""
import datetime
import errno
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import zipfile

import pytest

import tests.run_all as R
from studyportal import backup, db, offsite, timekeeper, versions
from studyportal.app import create_app

HERE = os.path.dirname(os.path.abspath(__file__)); APP = os.path.dirname(HERE)
ZIP36 = os.path.join(os.path.dirname(APP), "StudentDesk_Portal_v36.0.zip")
PY = sys.executable


# ------------------------------------------------------------------------------------------------ helpers
def rows_of(path):
    """Every row of every table, keyed by table and rowid, as {column: value}."""
    c = sqlite3.connect(path); c.row_factory = sqlite3.Row; out = {}
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
        try: out[t] = {r["rowid_"]: {k: r[k] for k in r.keys() if k != "rowid_"} for r in c.execute(f'SELECT rowid AS rowid_, * FROM "{t}"')}
        except sqlite3.OperationalError: out[t] = {r[0]: dict(zip([d[0] for d in c.execute(f'SELECT * FROM "{t}" LIMIT 0').description], r)) for r in enumerate(c.execute(f'SELECT * FROM "{t}"'))}
    c.close(); return out


def differences(before, after, allowed=(), ok=None):
    """Rows or values of `before` that are missing or changed in `after` (new tables, columns and rows are fine). `allowed` names
    (table, column) or (table, column, settings key) pairs that may change; `ok(table, old row, column, new value)` may accept a change."""
    out = []
    for t, rows in before.items():
        if t not in after: out.append(f"table {t} is gone"); continue
        for rid, row in rows.items():
            new = after[t].get(rid)
            if new is None: out.append(f"{t} row {rid} is gone: {row}"); continue
            for k, v in row.items():
                if (t, k) in allowed or (t, k, row.get("key")) in allowed: continue
                if k not in new: out.append(f"{t}.{k} column is gone"); break
                if new[k] != v and not (ok and ok(t, row, k, new[k])): out.append(f"{t} row {rid} {k}: {v!r} became {new[k]!r}")
    return out


def documented_upgrade_change(dbp):
    """The changes an upgrade makes on purpose, each exactly: corrections to built-in bank questions (bank_fixes.FIXES, only where a parent
    hasn't changed the wording), settings still at an old default (db.MIGRATIONS 10, 16 and 17), the old default portal name, and the
    program version it last ran."""
    from studyportal import bank_fixes
    fixes = {}
    for _fid, subj, code, qno, field, _old, new in bank_fixes.FIXES: fixes.setdefault((subj, code, qno), {})[field] = new
    c = sqlite3.connect(dbp)
    def ok(t, row, k, new):
        old = row[k]
        if t == "settings":
            key = row.get("key")
            return (key in ("app_version", "bank_fixes_done") or (key == "portal_name" and old in ("", None, "Study Desk")) or (key == "sec_idle_minutes" and (old, new) == ("60", "30"))
                    or (key == "log_keep_days" and (old, new) == ("365", "182"))
                    or (key == "otp_channels" and new == old.replace("email,", "").replace(",email", "").replace("email", ""))
                    or (key == "fw_block_until_admin" and (old, new) == ("1", "0")))           # 38.0 (D38-12): escalating bans; changed only if still the old default
        if t == "questions" and k in ("text", "shared", "images", "img_dims"):
            where = c.execute("SELECT s.name, x.code FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ?", (row["assessment_id"],)).fetchone()
            fx = fixes.get((where[0], where[1], row["qno"])) if where else None
            if not fx: return False
            if k == "img_dims": return "images" in fx
            if k not in fx: return False
            if fx[k] == "@Q1": return new == (c.execute("SELECT images FROM questions WHERE assessment_id = ? AND qno = 'Q1'", (row["assessment_id"],)).fetchone() or [""])[0]
            return new == fx[k]
        return False
    return ok


def version_of(path):
    c = sqlite3.connect(path)
    try: return c.execute("PRAGMA user_version").fetchone()[0]
    finally: c.close()                    # an open connection keeps portal.db-wal in use, and a restore at the next start can't replace it


# ------------------------------------------------------------------------------------------------ upgrades keep every row
@pytest.mark.parametrize("v", [1, 2, 3, 4, 5])
def test_upgrading_each_older_version_keeps_every_row(tmp_path, monkeypatch, v):
    d = tmp_path / f"v{v}"; d.mkdir(); F = os.path.join(HERE, "fixtures")
    shutil.copy(os.path.join(F, f"portal_v{v}.db"), d / "portal.db")
    if os.path.exists(os.path.join(F, f"vault_v{v}.key")): shutil.copy(os.path.join(F, f"vault_v{v}.key"), d / "vault.key")
    monkeypatch.setenv("STUDYDESK_DATA", str(d))
    before = rows_of(str(d / "portal.db"))
    create_app(str(d / "portal.db"))
    after = rows_of(str(d / "portal.db"))
    assert version_of(str(d / "portal.db")) == db.LATEST
    assert differences(before, after, ok=documented_upgrade_change(str(d / "portal.db"))) == []
    old_name = next((r["value"] for r in before.get("settings", {}).values() if r.get("key") == "portal_name"), None)
    new_name = next(r["value"] for r in after["settings"].values() if r.get("key") == "portal_name")
    assert new_name == (old_name if old_name not in (None, "", "Study Desk") else new_name)


def build_36(tmp_path):
    """A 36.0 portal made by 36.0's own program: set up, a test started, answered and handed in, and marked by the parent."""
    if not os.path.exists(ZIP36): pytest.skip("StudentDesk_Portal_v36.0.zip isn't in C:\\StudentDesk-dev")
    prog = tmp_path / "prog36"
    with zipfile.ZipFile(ZIP36) as z: z.extractall(prog)
    app36 = prog / "study_portal"; data = tmp_path / "data"; data.mkdir()
    script = r'''
import os, sys, re, json
sys.path.insert(0, os.getcwd()); DATA = sys.argv[1]
import tests.run_all as R
os.environ["STUDYDESK_DATA"] = DATA
from studyportal.app import create_app
from studyportal import db
app = create_app(os.path.join(DATA, "portal.db")); R.setup_portal(app)
con = db.connect(os.path.join(DATA, "portal.db"))
s = R.Client(app); s.login("student", R.PW_STUDENT)
aid = con.execute("SELECT id FROM assessments WHERE kind = 'Homework' AND generated = 0 AND active = 1 ORDER BY id LIMIT 1").fetchone()[0]
r = s.post(f"/start/{aid}", {"csrf": s.csrf("/student")}); tid = con.execute("SELECT MAX(id) FROM attempts").fetchone()[0]
qs = [q[0] for q in con.execute("SELECT id FROM questions WHERE assessment_id = ? AND qtype IN ('Text', 'MCQ') ORDER BY pos", (aid,))]
form = {"csrf": s.csrf(f"/attempt/{tid}"), "action": "submit", "active": "300"}
form.update({f"q{q}": f"36.0 answer {q}" for q in qs})
s.post(f"/attempt/{tid}/save", form)
p = R.Client(app); p.login("parent", R.PW_PARENT)
marks = {f"m{q}": "1" for q in qs}; marks.update(csrf=p.csrf(f"/parent/attempt/{tid}"), overall="Well done")
p.post(f"/parent/attempt/{tid}", marks)
print(json.dumps({"tid": tid, "status": con.execute("SELECT status FROM attempts WHERE id = ?", (tid,)).fetchone()[0], "version": con.execute("PRAGMA user_version").fetchone()[0]}))
'''
    r = subprocess.run([PY, "-c", script, str(data)], cwd=str(app36), capture_output=True, text=True, timeout=600, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    assert r.returncode == 0, r.stderr[-3000:]
    info = json.loads(r.stdout.strip().splitlines()[-1])
    return app36, data, info


def run_36(app36, data, code):
    script = "import os, sys; sys.path.insert(0, os.getcwd()); DATA = sys.argv[1]; os.environ['STUDYDESK_DATA'] = DATA\n" + code
    return subprocess.run([PY, "-c", script, str(data)], cwd=str(app36), capture_output=True, text=True, timeout=600, env=dict(os.environ, PYTHONIOENCODING="utf-8", STUDYDESK_DATA=str(data)))


def test_upgrading_a_real_36_0_portal_keeps_every_row_and_36_0_then_refuses_the_newer_data(tmp_path, monkeypatch):
    app36, data, info = build_36(tmp_path)
    assert info["version"] == 22 and info["status"] in ("submitted", "evaluated"), info
    dbp = str(data / "portal.db"); before = rows_of(dbp)
    monkeypatch.setenv("STUDYDESK_DATA", str(data))
    create_app(dbp)
    assert version_of(dbp) == db.LATEST == 23
    assert differences(before, rows_of(dbp), ok=documented_upgrade_change(dbp)) == []
    upgraded = rows_of(dbp)
    r = run_36(app36, data, "from studyportal.app import create_app\ntry:\n    create_app(os.path.join(DATA, 'portal.db')); print('STARTED')\nexcept RuntimeError as e: print('REFUSED', e)")
    assert "REFUSED" in r.stdout and "newer" in r.stdout, r.stdout + r.stderr[-1500:]
    assert version_of(dbp) == 23 and differences(upgraded, rows_of(dbp)) == []


def test_rolling_back_to_36_0_gives_back_the_program_and_its_data(tmp_path, monkeypatch):
    """What manage.py rollback does (it needs administrator rights, so its parts are called here): the program saved before the upgrade is
    put back, and the data backup taken before the upgrade is staged; 36.0 restores it at its next start and runs on it."""
    app36, data, info = build_36(tmp_path)
    dbp = str(data / "portal.db"); before = rows_of(dbp)
    monkeypatch.setenv("STUDYDESK_DATA", str(data))
    bk = backup.make_backup(str(data), "before-upgrade-from-36.0")
    snap = versions.snapshot_program(str(app36), str(data), "36.0", os.path.basename(bk))
    shutil.rmtree(app36 / "studyportal"); shutil.copytree(os.path.join(APP, "studyportal"), app36 / "studyportal")      # the 37 program is installed over it
    shutil.rmtree(app36 / "templates"); shutil.copytree(os.path.join(APP, "templates"), app36 / "templates")
    up = subprocess.run([PY, "-c", "import os, sys; sys.path.insert(0, os.getcwd()); from studyportal.app import create_app; create_app(sys.argv[1])", dbp],   # the 37 portal starts once
                        cwd=APP, capture_output=True, text=True, timeout=600, env=dict(os.environ, STUDYDESK_DATA=str(data), STUDYDESK_NO_THREADS="1"))
    assert up.returncode == 0 and version_of(dbp) == 23, up.stderr[-2000:]                        # and is stopped before the rollback, as rollback_portal.ps1 does
    s = [x for x in versions.list_snapshots(str(data)) if x["name"] == os.path.basename(snap)]
    assert s and s[0]["version"] == "36.0" and s[0]["data_backup"] == os.path.basename(bk)
    versions.restore_program(str(data), s[0]["name"], str(app36))
    assert backup.stage_restore(str(data), open(bk, "rb").read())[0]
    r = run_36(app36, data, "from studyportal import config\nfrom studyportal.app import create_app\nimport tests.run_all as R\n"
                            "app = create_app(os.path.join(DATA, 'portal.db')); c = R.Client(app); h = c.text(c.login('parent', R.PW_PARENT))\n"
                            "print('VERSION', config.VERSION, 'SIGNED_IN', 'Overview' in h)")
    assert "VERSION 36.0" in r.stdout and "SIGNED_IN True" in r.stdout, r.stdout + r.stderr[-2000:]
    assert version_of(dbp) == 22
    after = rows_of(dbp)
    # 36.0 checks its question-bank corrections again at every start (the bank loads at first sign-in, after the start that built this portal)
    # and notes the ones it finds already in place; every question row itself is still compared and must be unchanged
    assert differences(before, after, {("users", "last_login_at"), ("users", "last_login_ip"), ("users", "failed_logins"), ("users", "pw_hash"),
                                       ("settings", "value", "bank_fixes_done")}) == []


# ------------------------------------------------------------------------------------------------ restart in the middle of a test
def test_a_restart_in_the_middle_of_a_test_keeps_every_answer_and_second(portal):
    p = portal; s = p.client("student")
    for (aid,) in p.q("SELECT id FROM assessments WHERE kind = 'Homework' AND generated = 0 AND active = 1 ORDER BY id DESC"):
        s.post(f"/start/{aid}", {"csrf": s.csrf("/student")}); tid = p.one("SELECT MAX(id) FROM attempts")[0]
        page = s.text(s.get(f"/attempt/{tid}"))
        qs = [int(x) for x in re.findall(r'<textarea[^>]*name="q(\d+)"', page)]       # questions answered in a plain box (not a table)
        if len(qs) >= 2: break
    assert len(qs) >= 2, "no homework with two plain answer boxes"
    token = re.search(r'data-csrf="([0-9a-f]+)"', page).group(1)
    s.c.post(f"/attempt/{tid}/heartbeat", json={"active": 90, "idle": 15, "q": {str(qs[0]): 60}, "qi": {}}, headers={"X-CSRF": token})
    s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{qs[0]}": "before the restart", "active": "90"}, headers={"X-Requested-With": "XMLHttpRequest"})
    app2 = create_app(os.path.join(p.dir, "portal.db"))                       # the portal restarts (a new process opens the same data)
    s2 = R.Client(app2); s2.login("student", R.PW_STUDENT)
    page = s2.text(s2.get(f"/attempt/{tid}"))
    assert "before the restart" in page
    token = re.search(r'data-csrf="([0-9a-f]+)"', page).group(1)
    s2.c.post(f"/attempt/{tid}/heartbeat", json={"active": 150, "idle": 15, "q": {str(qs[0]): 60, str(qs[1]): 60}, "qi": {}}, headers={"X-CSRF": token})
    s2.post(f"/attempt/{tid}/save", {"csrf": token, f"q{qs[0]}": "before the restart", f"q{qs[1]}": "after the restart", "active": "150", "action": "submit"})
    a = p.one("SELECT status, active_seconds, idle_seconds, time_spent FROM attempts WHERE id = ?", (tid,))
    assert tuple(a) == ("submitted", 150, 15, 150)
    got = dict(p.q("SELECT question_id, answer FROM responses WHERE attempt_id = ? AND answer IS NOT NULL", (tid,)))
    assert got[qs[0]] == "before the restart" and got[qs[1]] == "after the restart"
    assert dict(p.q("SELECT question_id, time_spent FROM responses WHERE attempt_id = ? AND time_spent IS NOT NULL", (tid,)))[qs[1]] == 60


# ------------------------------------------------------------------------------------------------ a locked database
def started_attempt(p):
    s = p.client("student"); aid = p.one("SELECT id FROM assessments WHERE kind = 'Activity' AND generated = 0 AND active = 1 ORDER BY id DESC LIMIT 1")[0]
    s.post(f"/start/{aid}", {"csrf": s.csrf("/student")}); tid = p.one("SELECT MAX(id) FROM attempts")[0]
    q = p.one("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (aid,))[0]
    token = re.search(r'data-csrf="([0-9a-f]+)"', s.text(s.get(f"/attempt/{tid}"))).group(1)
    return s, tid, q, token


def test_a_save_waits_for_a_short_lock_and_succeeds(portal):
    p = portal; s, tid, q, token = started_attempt(p)
    other = sqlite3.connect(os.path.join(p.dir, "portal.db"), timeout=1, check_same_thread=False); other.execute("BEGIN IMMEDIATE")     # another program writing
    import threading
    threading.Timer(2.0, other.rollback).start()
    t = time.time(); r = s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{q}": "waited", "active": "30"}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 200 and r.get_json()["ok"] and time.time() - t >= 1.5
    assert p.one("SELECT answer FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] == "waited"


def test_a_lock_that_outlasts_the_wait_shows_a_plain_message_and_saves_nothing_half(portal, monkeypatch):
    p = portal; s, tid, q, token = started_attempt(p)
    real = sqlite3.connect
    monkeypatch.setattr(db.sqlite3, "connect", lambda *a, **k: real(*a, **dict(k, timeout=1)))      # the portal waits 1 s instead of 30 s
    other = real(os.path.join(p.dir, "portal.db")); other.execute("BEGIN IMMEDIATE")
    try:
        r = s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{q}": "during the lock", "active": "40", "action": "exit"})
        body = s.text(r)
        assert r.status_code in (500, 503) and "Traceback" not in body and "OperationalError" not in body and "database is locked" not in body.lower(), body[:500]
    finally:
        other.rollback(); other.close()
    assert p.one("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND answer = 'during the lock'", (tid,))[0] == 0
    r = s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{q}": "after the lock", "active": "40"}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 200 and r.get_json()["ok"]
    assert p.one("SELECT answer FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] == "after the lock"


# ------------------------------------------------------------------------------------------------ the disk fills up during a backup
@pytest.mark.xfail(strict=True, reason="SD-035 (open for 38.0): a disk filling up during a backup shows a generic error page, leaves a half-written backup in the list that the check calls complete, and leaves its temporary database copy behind")
def test_a_full_disk_during_a_backup_leaves_no_half_written_backup_and_the_next_one_works(portal, monkeypatch):
    p = portal; a = p.client("admin")
    before = {f["name"] for f in backup.list_backups(p.dir)}
    real_write = zipfile.ZipFile.write
    def full(self, filename, arcname=None, *args, **kw):
        if arcname and arcname.startswith("logs"): raise OSError(errno.ENOSPC, "No space left on device")
        return real_write(self, filename, arcname, *args, **kw)
    monkeypatch.setattr(zipfile.ZipFile, "write", full)
    r = a.post("/parent/backups", {"csrf": a.csrf("/parent/backups"), "part": "now"}); body = a.text(r)
    assert r.status_code in (200, 500, 503) and "Traceback" not in body
    left = {f["name"] for f in backup.list_backups(p.dir)} - before
    assert not left, f"a half-written backup was left: {left}"
    assert not [f for f in os.listdir(os.path.join(p.dir, "uploads")) if f.startswith("snapshot-")], "the temporary copy was left behind"
    monkeypatch.setattr(zipfile.ZipFile, "write", real_write)
    r = a.post("/parent/backups", {"csrf": a.csrf("/parent/backups"), "part": "now"})
    made = {f["name"] for f in backup.list_backups(p.dir)} - before
    assert len(made) == 1 and backup.verify_backup(os.path.join(backup.backups_dir(p.dir), made.pop()))[0]


# ------------------------------------------------------------------------------------------------ clock changes
@pytest.fixture
def clock():
    saved = dict(timekeeper.STATE)
    def at(utc):                                        # the portal's clock reads this UTC moment (the laptop's own clock is left alone)
        real = datetime.datetime.now(datetime.timezone.utc)
        timekeeper.configure("Europe/London", (utc.replace(tzinfo=datetime.timezone.utc) - real).total_seconds(), True)
    yield at
    timekeeper.STATE.update(saved)


def exam(p, minutes=40):
    aid = p.one("SELECT id FROM assessments WHERE kind = 'Practice Test' AND generated = 0 AND active = 1 ORDER BY id LIMIT 1")[0]
    p.con.execute("UPDATE assessments SET time_limit = ? WHERE id = ?", (minutes, aid))
    p.con.execute("UPDATE users SET self_mode = 'exam' WHERE id = ?", (p.ids["student"],)); p.con.commit()          # the child's own setting: exam conditions
    s = p.client("student"); s.post(f"/start/{aid}", {"csrf": s.csrf("/student"), "begin": "1"})
    tid = p.one("SELECT MAX(id) FROM attempts")[0]
    assert p.one("SELECT mode FROM attempts WHERE id = ?", (tid,))[0] == "exam"
    return s, tid


def keep_working(p, s, tid, clock, start, end, step=5):
    """The exam page stays open while the portal's clock moves from `start` to `end` (UTC): a heartbeat every `step` minutes (the real page
    sends one every 15 seconds, which keeps the child signed in), then the page's autosave, where the server hands the paper in if its time
    is up. Returns (heartbeat answers, the attempt's status, its active seconds)."""
    page = s.text(s.get(f"/attempt/{tid}")); token = re.search(r'data-csrf="([0-9a-f]+)"', page).group(1)
    t, active, beats = start, 0, []
    while t < end:
        nxt = min(end, t + datetime.timedelta(minutes=step)); active += int((nxt - t).total_seconds()); t = nxt; clock(t)
        r = s.c.post(f"/attempt/{tid}/heartbeat", json={"active": active, "idle": 0}, headers={"X-CSRF": token}); beats.append(r.status_code)
    s.c.post(f"/attempt/{tid}/save", data={"csrf": token, "active": str(active)}, headers={"X-Requested-With": "XMLHttpRequest"})
    a = p.one("SELECT status, active_seconds FROM attempts WHERE id = ?", (tid,))
    return beats, a[0], a[1], active


def test_a_time_zone_change_keeps_stored_times(portal, clock):
    p = portal; clock(datetime.datetime(2026, 12, 16, 10, 0))
    s, tid = exam(p); started = p.one("SELECT started_at FROM attempts WHERE id = ?", (tid,))[0]
    a = p.client("admin"); a.post("/admin/time", {"csrf": a.csrf("/admin/time"), "time_tz": "Asia/Kolkata", "ntp_servers": "ntp1.npl.co.uk", "ntp_apply": "1"})
    assert p.one("SELECT value FROM settings WHERE key = 'time_tz'")[0] == "Asia/Kolkata"
    assert p.one("SELECT started_at FROM attempts WHERE id = ?", (tid,))[0] == started


def test_the_time_server_correction_ends_an_exam_on_the_corrected_clock(portal, clock):
    p = portal; t0 = datetime.datetime(2026, 12, 16, 10, 0); clock(t0)
    s, tid = exam(p, 40)
    beats, status, _, _ = keep_working(p, s, tid, clock, t0, t0 + datetime.timedelta(minutes=41))
    assert set(beats) == {200} and status == "submitted"


@pytest.mark.xfail(strict=True, reason="SD-034 (open for 38.0): the portal stores and compares local clock times, so the clocks changing for summer time signs a working child out (the idle check sees an hour pass)")
def test_an_exam_on_the_night_the_clocks_go_forward_gets_its_full_time(portal, clock):
    """28 March 2027: at 01:00 GMT the clocks go forward to 02:00 BST. A 40-minute exam started at 00:50 GMT: 15 real minutes later the
    child must still be signed in and the paper still open."""
    p = portal; t0 = datetime.datetime(2027, 3, 28, 0, 50); clock(t0)
    s, tid = exam(p, 40)
    beats, status, _, _ = keep_working(p, s, tid, clock, t0, t0 + datetime.timedelta(minutes=15))
    assert set(beats) == {200}, f"signed out when the clocks went forward: heartbeat answers {beats}"
    assert status == "in_progress", "handed in after 15 of its 40 minutes"


@pytest.mark.xfail(strict=True, reason="SD-034 (open for 38.0): the portal stores and compares local clock times, so the clocks changing for summer time gives a timed exam an extra hour")
def test_an_exam_on_the_night_the_clocks_go_back_ends_on_time(portal, clock):
    """25 October 2026: at 02:00 BST the clocks go back to 01:00 GMT. A 40-minute exam started at 01:30 BST (00:30 UTC) must be handed
    in 45 real minutes later, not an hour after that."""
    p = portal; t0 = datetime.datetime(2026, 10, 25, 0, 30); clock(t0)
    s, tid = exam(p, 40)
    beats, status, _, _ = keep_working(p, s, tid, clock, t0, t0 + datetime.timedelta(minutes=45))
    assert set(beats) <= {200, 409} and status == "submitted", f"still {status} after 45 of its 40 minutes"


def test_time_keeps_counting_when_the_clocks_go_back(portal, clock):
    """The same night: 40 real minutes of work (2400 s) must all be counted, though the local clock reads earlier than the start."""
    p = portal; t0 = datetime.datetime(2026, 10, 25, 0, 30); clock(t0)
    s, tid = exam(p, 120)
    beats, status, stored, sent = keep_working(p, s, tid, clock, t0, t0 + datetime.timedelta(minutes=40))
    assert set(beats) == {200} and status == "in_progress"
    assert stored == sent == 2400, f"{stored} of {sent} seconds counted"


# ------------------------------------------------------------------------------------------------ no network at all
def test_with_no_network_every_role_still_opens_its_main_pages(portal, monkeypatch):
    p = portal; local = ("127.0.0.1", "localhost", "::1")
    real_conn, real_gai = socket.create_connection, socket.getaddrinfo
    def no_net(addr, *a, **k):
        if addr[0] not in local: raise OSError(errno.ENETUNREACH, "Network is unreachable")
        return real_conn(addr, *a, **k)
    def no_dns(host, *a, **k):
        if host not in local: raise socket.gaierror(socket.EAI_NONAME, "no network")
        return real_gai(host, *a, **k)
    monkeypatch.setattr(socket, "create_connection", no_net); monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    pages = {"student": ["/student", "/tests", "/student/progress", "/account"], "parent": ["/parent", "/parent/results", "/parent/progress", "/parent/marking", "/parent/time"],
             "admin": ["/admin", "/admin/users", "/admin/health", "/admin/offsite", "/admin/time", "/parent/backups", "/parent/security", "/admin/errors"]}
    for role, urls in pages.items():
        c = p.client(role)
        for u in urls:
            r = c.get(u)
            assert r.status_code == 200 and "Traceback" not in c.text(r), (role, u, r.status_code)


# ------------------------------------------------------------------------------------------------ ten times the volume
def test_ten_times_the_questions_and_attempts_keeps_the_busiest_pages_quick(portal):
    p = portal; con = p.con
    n_q, n_t = p.one("SELECT COUNT(*) FROM questions")[0], p.one("SELECT COUNT(*) FROM attempts")[0]
    cols_a = [r[1] for r in con.execute("PRAGMA table_info(assessments)") if r[1] not in ("id", "uid", "code")]
    cols_q = [r[1] for r in con.execute("PRAGMA table_info(questions)") if r[1] not in ("id", "assessment_id", "uid")]
    sid = p.ids["student"]
    for k in range(9):
        for (aid,) in con.execute("SELECT id FROM assessments WHERE generated = 0 AND id <= (SELECT MAX(id) FROM assessments WHERE code NOT LIKE 'X%')").fetchall():
            new = con.execute(f"INSERT INTO assessments({', '.join(cols_a)}, code) SELECT {', '.join(cols_a)}, 'X{k}-' || code FROM assessments WHERE id = ?", (aid,)).lastrowid
            con.execute(f"INSERT INTO questions(assessment_id, {', '.join(cols_q)}) SELECT ?, {', '.join(cols_q)} FROM questions WHERE assessment_id = ?", (new, aid))
            if k < 9 and new % 4 == 0:
                t = con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, max_score, time_spent, active_seconds) "
                                "VALUES (?, ?, 1, ?, ?, 'submitted', 10, 600, 600)", (new, sid, db.now(), db.now())).lastrowid
                con.execute("INSERT INTO responses(attempt_id, question_id, answer, time_spent) SELECT ?, id, 'volume answer', 30 FROM questions WHERE assessment_id = ?", (t, new))
        con.commit()
    assert p.one("SELECT COUNT(*) FROM questions")[0] >= 9 * n_q and p.one("SELECT COUNT(*) FROM attempts")[0] >= n_t + 100
    slow = []
    for role, urls in {"student": ["/student", "/tests", "/student/progress"], "parent": ["/parent", "/parent/results", "/parent/progress", "/parent/marking", "/parent/time", "/parent/content"],
                       "admin": ["/admin/health", "/admin/database", "/parent/backups"]}.items():
        c = p.client(role)
        for u in urls:
            t = time.time(); r = c.get(u); took = time.time() - t
            assert r.status_code == 200, (role, u)
            if took > 3: slow.append(f"{role} {u} {took:.1f} s")
    assert not slow, slow


# ------------------------------------------------------------------------------------------------ backup and restore round trip
@pytest.mark.parametrize("encrypted", [False, True])
def test_backup_then_restore_gives_back_every_row(portal, monkeypatch, encrypted):
    p = portal; dbp = os.path.join(p.dir, "portal.db"); monkeypatch.setenv("STUDYDESK_DATA", p.dir)
    p.con.commit(); before = rows_of(dbp)
    path = backup.make_backup(p.dir, "manual"); blob = open(path, "rb").read()
    if encrypted:
        blob = offsite.encrypt(blob, "Round-Trip-Phrase-2026")
        assert blob[:5] == b"SDBK1"
        with pytest.raises(ValueError): offsite.decrypt(blob, "wrong phrase")
        blob = offsite.decrypt(blob, "Round-Trip-Phrase-2026")
    p.con.execute("DELETE FROM responses"); p.con.execute("UPDATE users SET name = 'Changed after the backup'"); p.con.commit(); p.con.close()
    assert backup.stage_restore(p.dir, blob)[0]
    create_app(dbp)                                            # the restore is applied at the next start
    assert differences(before, rows_of(dbp), {("settings", "value", "bank_fixes_done")}) == []     # the start after the restore records the bank corrections it checked
    p.con = db.connect(dbp)
