"""Rules for setting work, shared by every page that sets it.
A test from the bank can't be set again for a child while the earlier one is still open: scheduled, to do, in progress,
or handed in and waiting for evaluation. Once it's marked, it can be set again. Generated tests (surprise tests, practice on a weak topic)
are new tests each time, so they're never duplicates."""
from . import db, timekeeper


def same_work(con, aid):
    """The tests that count as 'the same work' as this one: itself, and for a test the portal generated, every generated test of the same kind,
    subject and title (for example two 'Homework test: Biology, 1. Animal and plant cells')."""
    x = con.execute("SELECT id, generated, kind, subject_id, code, title FROM assessments WHERE id = ?", (aid,)).fetchone()
    if not x or not x["generated"]: return [aid]
    # a generated test's name is in 'code' (for example 'Homework test: Biology, 1. Animal and plant cells'); its title is usually empty
    return [r[0] for r in con.execute("SELECT id FROM assessments WHERE generated = 1 AND kind = ? AND subject_id = ? AND COALESCE(code, '') = COALESCE(?, '') AND COALESCE(title, '') = COALESCE(?, '')",
                                      (x["kind"], x["subject_id"], x["code"], x["title"]))] or [aid]


def blocking(con, sid, aid, ignore=None):
    """Why this work can't be set (or started again) for this child right now, in plain words; None if it can.
    'ignore' is a test just built for this request, which has no assignment yet."""
    ids = [i for i in same_work(con, aid) if i != ignore] or ([aid] if aid != ignore else [])
    for i in ids:
        t = con.execute("SELECT status FROM attempts WHERE student_id = ? AND assessment_id = ? ORDER BY id DESC LIMIT 1", (sid, i)).fetchone()
        if t and t["status"] == "in_progress": return "in progress"
        if t and t["status"] == "submitted": return "handed in and waiting for evaluation"
        a = con.execute("SELECT a.available_from FROM assignments a WHERE a.student_id = ? AND a.assessment_id = ? AND NOT EXISTS (SELECT 1 FROM attempts t "
                        "WHERE t.assessment_id = a.assessment_id AND t.student_id = a.student_id AND t.started_at >= a.created_at) ORDER BY a.id DESC LIMIT 1", (sid, i)).fetchone()
        if a: return "scheduled (it opens later)" if a["available_from"] and a["available_from"] > db.now() else "set and still to do"
    return None


def duplicates(con, rows):
    """Marks open pieces of scheduled work that are the same work as another open one (from before this rule existed), so a parent can cancel the extra."""
    key = lambda r: (r["student_id"], r.get("kind"), r.get("subject"), (r.get("code"), r.get("title")) if r.get("generated") else r["assessment_id"])
    seen = {}
    for r in rows:
        if r["state"] in ("to do", "overdue", "scheduled"):
            k = key(r); r["duplicate"] = k in seen; seen.setdefault(k, r["id"])
    return rows


def status(con, a):
    """Where one piece of scheduled work stands, and whether the parent may still change it."""
    nxt = con.execute("SELECT MIN(created_at) FROM assignments WHERE student_id = ? AND assessment_id = ? AND id > ?", (a["student_id"], a["assessment_id"], a["id"])).fetchone()[0]
    t = con.execute("SELECT id, status, score, max_score FROM attempts WHERE assessment_id = ? AND student_id = ? AND started_at >= ? AND started_at < ? ORDER BY id DESC LIMIT 1",
                    (a["assessment_id"], a["student_id"], a["created_at"], nxt or "9999")).fetchone()      # only attempts made for this piece of scheduled work, not for a later one
    today = timekeeper.today().isoformat()
    if not t:
        st = "scheduled" if a["available_from"] and a["available_from"] > db.now() else ("overdue" if a["due_date"] and a["due_date"][:10] < today else "to do")
        return {"state": st, "tid": None, "editable": True}
    return {"state": {"in_progress": "in progress", "submitted": "waiting for evaluation", "evaluated": "marked"}.get(t["status"], t["status"]), "tid": t["id"], "editable": False,
            "score": t["score"], "max": t["max_score"]}


def child_name_for_viewer(con, student_id, name):
    """SD-008: a child's name only for someone who may see that child (the child, their linked parents and relatives, god mode, or no one signed in,
    as in scripts); anyone else reads "a child in another family" (or "a child" for accounts with no family, such as admins)."""
    try:
        from flask import g, has_request_context
        if not has_request_context() or g.get("user") is None: return name
        u = g.user
    except (ImportError, RuntimeError): return name
    if u["role"] == "god" or u["id"] == student_id: return name
    if u["role"] == "parent" and con.execute("SELECT 1 FROM parent_links WHERE parent_id = ? AND student_id = ?", (u["id"], student_id)).fetchone(): return name
    return "a child in another family" if u["role"] in ("parent", "student") else "a child"


def in_use(con, aid, ignore_assignments=()):
    """Why this test can't be changed, hidden or deleted now (it's scheduled, to do, being worked on or waiting for evaluation for a child), or None.
    Tests keep their integrity while they're in motion; reschedule or cancel the work itself on Scheduled work instead."""
    r = con.execute("SELECT u.id, u.name, t.status FROM attempts t JOIN users u ON u.id = t.student_id WHERE t.assessment_id = ? AND t.status IN ('in_progress', 'submitted') ORDER BY t.id DESC LIMIT 1", (aid,)).fetchone()
    if r:
        who = child_name_for_viewer(con, r["id"], r["name"])
        return f"{who} is working on it" if r["status"] == "in_progress" else (f"{who}'s attempt is waiting for evaluation" if who == r["name"] else f"an attempt by {who} is waiting for evaluation")
    ign = tuple(i for i in ignore_assignments if isinstance(i, int))
    r = con.execute("SELECT u.id, u.name, a.available_from FROM assignments a JOIN users u ON u.id = a.student_id WHERE a.assessment_id = ? AND NOT EXISTS (SELECT 1 FROM attempts t "
                    "WHERE t.assessment_id = a.assessment_id AND t.student_id = a.student_id AND t.started_at >= a.created_at)" + (f" AND a.id NOT IN ({','.join('?' * len(ign))})" if ign else "")
                    + " ORDER BY a.id DESC LIMIT 1", (aid,) + ign).fetchone()
    if r:
        who = child_name_for_viewer(con, r["id"], r["name"])
        return f"it's scheduled for {who}" if r["available_from"] and r["available_from"] > db.now() else f"it's set for {who} and still to do"
    return None


def in_use_ids(con):
    """Every test that's in use right now (see in_use)."""
    ids = {r[0] for r in con.execute("SELECT DISTINCT assessment_id FROM attempts WHERE status IN ('in_progress', 'submitted')")}
    ids |= {r[0] for r in con.execute("SELECT DISTINCT a.assessment_id FROM assignments a WHERE NOT EXISTS (SELECT 1 FROM attempts t WHERE t.assessment_id = a.assessment_id "
                                      "AND t.student_id = a.student_id AND t.started_at >= a.created_at)")}
    return ids
