"""Weekly progress report emailed to the parent (Sunday from 18:00), or sent on request."""
import datetime, threading, time
from . import db, mailer, tracking, timekeeper

def build(con, s):
    lines = [f"Weekly report from {s.get('portal_name', 'Student Desk')}, week starting {tracking.week_start():%A %d %B %Y}", ""]
    start = tracking.week_start().isoformat()
    for st in con.execute("SELECT * FROM users WHERE role = 'student' AND active = 1 ORDER BY name").fetchall():
        rows = con.execute("SELECT t.*, x.code, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                           "WHERE t.student_id = ? AND t.submitted_at >= ? ORDER BY t.submitted_at", (st["id"], start)).fetchall()
        marked = [r for r in rows if r["status"] == "evaluated" and r["max_score"]]
        g = tracking.goals(con, s, st["id"])
        lines.append(f"{st['name']}")
        lines.append(f"  Finished: {len(rows)}" + (f" (goal {g['goal_count']})" if g["goal_count"] else "") + f";  time: {g['minutes']} min" + (f" (goal {g['goal_minutes']})" if g["goal_minutes"] else ""))
        if marked: lines.append(f"  Average mark: {round(sum(100 * r['score'] / r['max_score'] for r in marked) / len(marked))}% over {len(marked)} marked")
        from .routes_v37 import uk_date
        for r in rows: lines.append(f"    {uk_date(r['submitted_at'])}  {r['subject']}: {r['code']}" + (f"  {round(100 * r['score'] / r['max_score'])}%" if r in marked else "  (waiting for evaluation)"))
        over = [a for a in tracking.assignments(con, st["id"]) if a["state"] == "overdue"]
        if over: lines.append("  Overdue: " + ", ".join(f"{a['subject']} {a['code']} (due {uk_date(a['due_date'])})" for a in over))
        waiting = con.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ? AND status = 'submitted'", (st["id"],)).fetchone()[0]
        if waiting: lines.append(f"  Waiting for evaluation: {waiting} (download them from Results)")
        lines.append("")
    fails = con.execute("SELECT COUNT(*) FROM login_attempts WHERE ok = 0 AND ts >= ?", (start,)).fetchone()[0]
    bans = con.execute("SELECT COUNT(*) FROM ip_rules WHERE source = 'auto' AND created_at >= ?", (start,)).fetchone()[0]
    lines.append(f"Security this week: {fails} failed sign-ins, {bans} addresses blocked automatically.")
    return "\n".join(lines)

def send(con, s):
    return mailer.send(s, s.get("parent_email"), f"{s.get('portal_name', 'Student Desk')}: weekly report", build(con, s))

def send_digests(con, s, db_path, now):
    """At 18:00, everyone who chose the daily summary gets one email listing today's urgent and important notices meant for them."""
    from . import mailer, learning
    day = now.strftime("%Y-%m-%d"); since = (now - datetime.timedelta(days=1)).isoformat(sep=" ")
    sent = 0
    for u in con.execute("SELECT * FROM users WHERE active = 1 AND COALESCE(email, '') != ''").fetchall():
        if learning.prefs(u)["digest"] != "1" or s.get(f"digest_sent_{u['id']}") == day: continue
        if u["role"] == "student": where, args = "(audience IN ('student', 'all') AND (student_id IS NULL OR student_id = ?))", (u["id"],)
        elif u["role"] == "parent":
            kids = [r[0] for r in con.execute("SELECT student_id FROM parent_links WHERE parent_id = ?", (u["id"],))] or [0]
            where, args = f"(audience IN ('parents', 'all') AND (student_id IS NULL OR student_id IN ({','.join('?' * len(kids))})))", tuple(kids)
        else: where, args = "audience IN ('admin', 'all')", ()
        notes = con.execute(f"SELECT text, level FROM notifications WHERE ts >= ? AND level IN ('urgent', 'important') AND {where} ORDER BY ts", (since, *args)).fetchall()
        db.set_setting(con, f"digest_sent_{u['id']}", day, db_path)
        if not notes: continue
        body = f"Hello {u['name']},\n\nToday's notices from {s.get('portal_name', 'Student Desk')}:\n\n" + "\n".join(f"- {'URGENT: ' if n['level'] == 'urgent' else ''}{n['text']}" for n in notes) + "\n\nOpen the portal to see them all."
        mailer.send_in_background(s, u["email"], f"Today's notices ({len(notes)})", body); sent += 1
    con.commit()
    return sent


def start_weekly_reports(db_path):
    def loop():
        while True:
            try:
                now = timekeeper.now(); week = now.strftime("%G-W%V")
                if now.hour >= 18:
                    con = db.connect(db_path); send_digests(con, db.get_settings(con, db_path), db_path, now); con.close()
                if now.weekday() == 6 and now.hour >= 18:
                    con = db.connect(db_path); s = db.get_settings(con, db_path)
                    if s.get("weekly_report") == "1" and s.get("parent_email") and s.get("weekly_report_week") != week:
                        ok, info = send(con, s)
                        db.set_setting(con, "weekly_report_week", week, db_path); db.log(con, None, "Weekly report email", "sent" if ok else info); con.commit()
                        if not ok:
                            from . import problems
                            problems.record(db.data_dir_of(db_path), "operation", "The weekly progress report email couldn't be sent", shown=info, technical=info, user="(scheduled)", area="WEEKLY-REPORT")
                    con.close()
            except Exception as e:
                from . import problems
                problems.background(db.data_dir_of(db_path), "The weekly progress report", e, "WEEKLY-REPORT")
            time.sleep(900)
    threading.Thread(target=loop, daemon=True).start()
