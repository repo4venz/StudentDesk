"""Progress tracking: assignments, weekly goals, the activity calendar and suggestions."""
import datetime
from . import db, timekeeper

def week_start(d=None):
    d = d or timekeeper.today(); return d - datetime.timedelta(days=d.weekday())

def assignments(con, sid):
    rows = con.execute("SELECT a.*, x.code, x.title, x.kind, x.active, s.name AS subject, "
                       "(SELECT t.id FROM attempts t WHERE t.assessment_id = a.assessment_id AND t.student_id = a.student_id AND t.submitted_at >= a.created_at ORDER BY t.id DESC LIMIT 1) AS done_attempt "
                       "FROM assignments a JOIN assessments x ON x.id = a.assessment_id JOIN subjects s ON s.id = x.subject_id WHERE a.student_id = ? ORDER BY a.due_date", (sid,)).fetchall()
    today = timekeeper.today().isoformat(); out = []
    for r in rows:
        d = dict(r)
        opens = r["available_from"] if "available_from" in r.keys() else None
        d["state"] = "done" if r["done_attempt"] else ("scheduled" if opens and opens > db.now() else ("overdue" if r["due_date"] and r["due_date"] < today else "due"))
        out.append(d)
    return out

def goals(con, s, sid):
    start = week_start().isoformat()
    n, secs = con.execute("SELECT COUNT(*), COALESCE(SUM(time_spent), 0) FROM attempts WHERE student_id = ? AND submitted_at >= ?", (sid, start)).fetchone()
    gc = int(s.get(f"goal_count_{sid}") or 0); gm = int(s.get(f"goal_minutes_{sid}") or 0)
    return {"count": n, "minutes": secs // 60, "goal_count": gc, "goal_minutes": gm}

def calendar(con, sid, weeks=12):
    """Minutes of work per day for the last N weeks, laid out Monday-first for a grid."""
    end = timekeeper.today(); start = week_start(end) - datetime.timedelta(weeks=weeks - 1)
    mins = {r[0]: r[1] // 60 for r in con.execute("SELECT substr(submitted_at, 1, 10), COALESCE(SUM(time_spent), 0) FROM attempts WHERE student_id = ? AND submitted_at >= ? GROUP BY 1", (sid, start.isoformat()))}
    cols = []
    for w in range(weeks):
        col = []
        for d in range(7):
            day = start + datetime.timedelta(weeks=w, days=d)
            m = mins.get(day.isoformat(), 0)
            col.append({"date": day.isoformat(), "min": m, "future": day > end, "lvl": 0 if not m else (1 if m < 15 else (2 if m < 40 else 3))})
        cols.append(col)
    active_days = sum(1 for c in cols for x in c if x["min"])
    return {"cols": cols, "active_days": active_days, "first": start, "total_min": sum(mins.values())}

def suggestions(con, sid, weak_sections, mistakes_count):
    out = []
    # work set by a parent has its own list on the desk (and the Overdue / Due soon box), so it isn't suggested here as well
    for w in weak_sections[:2]:
        r = con.execute("SELECT x.id, x.code, x.title, s.name AS subject FROM assessments x JOIN subjects s ON s.id = x.subject_id JOIN questions q ON q.assessment_id = x.id "
                        "WHERE s.name = ? AND q.section = ? AND x.active = 1 AND x.generated = 0 AND NOT EXISTS (SELECT 1 FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = ?) "
                        "GROUP BY x.id ORDER BY x.pos LIMIT 1", (w["subject"], w["section"], sid)).fetchone()
        if r and all(o.get("aid") != r["id"] for o in out):
            out.append({"why": f"Practise a weaker area: {w['section']} ({w['pct']}%)", "aid": r["id"], "label": f"{r['subject']}: {r['code']} {r['title'] or ''}"})
    if mistakes_count: out.append({"why": f"{mistakes_count} questions where you lost marks, including ones not due for review yet", "mistakes": True, "label": "Practise all my mistakes"})
    return out[:4]
