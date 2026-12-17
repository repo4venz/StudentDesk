"""Version 28: scheduled work a parent can review, edit or cancel until the child starts it; the work behind every pie slice and number card;
due-date reminders on the student's desk."""
import datetime, re
from flask import g, request, redirect, url_for, render_template, flash, abort
from . import db, scheduling, timekeeper
from .fieldrules import whole_number
from .routes_v37 import uk_date


def register(app, h):
    login_required, log, caps, kid_ids = h["login_required"], h["log"], h["caps"], h["kid_ids"]
    progress_for = lambda sid: app.jinja_env.globals["progress_for"](sid)

    def rows_for(where, args):
        rows = g.con.execute("SELECT a.*, x.code, x.title, x.kind, x.generated, s.name AS subject, u.name AS child, p.name AS setter FROM assignments a JOIN assessments x ON x.id = a.assessment_id "
                             "JOIN subjects s ON s.id = x.subject_id JOIN users u ON u.id = a.student_id LEFT JOIN users p ON p.id = a.created_by WHERE " + where +
                             " ORDER BY COALESCE(a.due_date, '9999'), a.id DESC", args).fetchall()
        return scheduling.duplicates(g.con, [dict(r, **scheduling.status(g.con, r)) for r in rows])

    # ------------------------------------------------------------------ parents: every piece of scheduled work, editable until it's started
    @app.route("/parent/assignments")
    @login_required("parent")
    def parent_assignments():
        kids = sorted(kid_ids()) or [0]; sid = request.args.get("student", type=int)
        if sid and sid not in kids: abort(403)
        rows = rows_for(f"a.student_id IN ({','.join('?' * len(kids))})" + (" AND a.student_id = ?" if sid else ""), (*kids, *([sid] if sid else [])))
        st = request.args.get("state", "")
        if st: rows = [r for r in rows if r["state"] == st]
        return render_template("parent_assignments.html", rows=rows, state=st, sid=sid, kids=g.con.execute(f"SELECT id, name FROM users WHERE id IN ({','.join('?' * len(kids))}) ORDER BY name", tuple(kids)).fetchall())

    @app.route("/parent/assignments/<int:asg>", methods=["GET", "POST"])
    @login_required("parent")
    def parent_assignment_edit(asg):
        r = g.con.execute("SELECT a.*, x.code, x.title, s.name AS subject, u.name AS child FROM assignments a JOIN assessments x ON x.id = a.assessment_id JOIN subjects s ON s.id = x.subject_id "
                          "JOIN users u ON u.id = a.student_id WHERE a.id = ?", (asg,)).fetchone()
        if not r or r["student_id"] not in kid_ids(): abort(404)
        st = scheduling.status(g.con, r)
        if request.method == "POST":
            if not st["editable"]:
                flash(f"This can't be changed now: {r['child']} has {'started it' if st['state'] == 'in progress' else 'handed it in' if st['state'] == 'waiting for evaluation' else 'finished it'}. Work that's been started stays exactly as it was set.", "error")
                return redirect(url_for("parent_assignments"))
            f = request.form
            if f.get("act") == "cancel":
                g.con.execute("DELETE FROM assignments WHERE id = ?", (asg,))
                db.notify(g.con, f"{r['subject']}: {r['code']} isn't set for you any more.", url_for("student_home"), student_id=r["student_id"], audience="student")
                log("Cancelled scheduled work", f"{r['child']}: {r['code']}"); flash(f"Cancelled: {r['subject']} {r['code']} for {r['child']}. They've been told.", "ok")
                return redirect(url_for("parent_assignments"))
            due = (f.get("due") or "").strip(); od = (f.get("open_date") or "").strip(); ot = (f.get("open_time") or "").strip() or "00:00"
            problems_ = []
            if due and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", due): problems_.append("Choose the due date from the calendar.")
            elif due and due < timekeeper.today().isoformat(): problems_.append("The due date can't be in the past.")
            opens = ""
            if od:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", od) or not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", ot): problems_.append("Give the opening date and time from the boxes.")
                else: opens = f"{od} {ot}:00"
            if opens and due and opens[:10] > due: problems_.append("It must open on or before its due date.")
            if problems_:
                for p_ in problems_: flash(p_, "error")
                return redirect(url_for("parent_assignment_edit", asg=asg))
            mode = "exam" if f.get("mode") == "exam" else "practice"; note = (f.get("note") or "").strip()[:120]
            g.con.execute("UPDATE assignments SET due_date = ?, available_from = ?, note = ?, mode = ? WHERE id = ?", (due or None, opens or None, note, mode, asg))
            db.notify(g.con, f"{r['subject']}: {r['code']} was changed" + (f": now due {uk_date(due)}" if due else "") + ".", url_for("student_home"), student_id=r["student_id"], audience="student")
            log("Changed scheduled work", f"{r['child']}: {r['code']} due {due or '-'} opens {opens or '-'} {mode}"); flash(f"Saved. {r['child']} sees the change on their desk.", "ok")
            return redirect(url_for("parent_assignments"))
        return render_template("parent_assignment_edit.html", r=r, st=st)

    # ------------------------------------------------------------------ the work behind each pie slice and number card, as a grid
    STATES = {"todo": "To do", "scheduled": "Scheduled", "inprog": "In progress", "waiting": "Waiting for evaluation", "marked": "Marked"}

    @app.route("/work")
    @login_required()
    def work_list():
        u = g.user; st = request.args.get("status", "todo")
        if st not in STATES: st = "todo"
        if u["role"] == "student": sid = u["id"]
        elif "parent" in caps(u):
            if request.args.get("student") and request.args.get("student", type=int) not in kid_ids(): abort(403)
            if not kid_ids(): return render_template("work_list.html", items=[], st=st, STATES=STATES, kid=None, counts={k: 0 for k in STATES}, mine=False)
            sid = request.args.get("student", type=int) or min(kid_ids())
            if sid not in kid_ids(): abort(403)
        else: abort(403)
        kid = g.con.execute("SELECT id, name FROM users WHERE id = ?", (sid,)).fetchone()
        pd = progress_for(sid); items = []
        if st in ("todo", "scheduled", "inprog"):
            for p in pd["pending"]:
                if p["state"] == st: items.append(p)
        else:
            want = "submitted" if st == "waiting" else "evaluated"
            for r in g.con.execute("SELECT t.id, t.score, t.max_score, t.submitted_at, t.evaluated_at, x.code, x.title, x.kind, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id "
                                   "JOIN subjects s ON s.id = x.subject_id WHERE t.student_id = ? AND t.status = ? ORDER BY COALESCE(t.evaluated_at, t.submitted_at) DESC", (sid, want)):
                items.append(dict(state=st, tid=r["id"], title=f"{r['subject']}: {r['code']}", kind=r["kind"], when=r["evaluated_at"] if st == "marked" else r["submitted_at"],
                                  score=r["score"], max=r["max_score"]))
        counts = {k: (pd.get(k) if k in ("todo", "scheduled", "inprog", "waiting", "marked") else 0) for k in STATES}
        return render_template("work_list.html", items=items, st=st, STATES=STATES, kid=kid, counts=counts, mine=u["role"] == "student")

    # ------------------------------------------------------------------ reminders on the student's desk (and one notice a day per piece of work)
    def reminders_for(sid):
        today = timekeeper.today(); out = {"soon": [], "overdue": []}
        for a in g.con.execute("SELECT a.*, x.code, x.title, s.name AS subject FROM assignments a JOIN assessments x ON x.id = a.assessment_id JOIN subjects s ON s.id = x.subject_id "
                               "WHERE a.student_id = ? AND a.due_date IS NOT NULL", (sid,)).fetchall():
            st = scheduling.status(g.con, a)
            if st["state"] not in ("to do", "overdue", "in progress"): continue
            try: due = datetime.date.fromisoformat(a["due_date"][:10])
            except ValueError: continue
            left = (due - today).days; item = dict(a, left=left, state=st["state"], tid=st["tid"])
            if left < 0: out["overdue"].append(item)
            elif left <= 2: out["soon"].append(item)
            else: continue
            key = f"Reminder: {a['subject']} {a['code']} " + ("is overdue" if left < 0 else "is due today" if left == 0 else "is due tomorrow" if left == 1 else f"is due in {left} days")
            if g.user["role"] == "student" and not g.con.execute("SELECT 1 FROM notifications WHERE student_id = ? AND text = ? AND ts >= ?", (sid, key + ".", today.isoformat())).fetchone():
                db.notify(g.con, key + ".", url_for("student_home"), student_id=sid, audience="student", level="important" if left >= 0 else "urgent", ref=f"asg:{a['id']}")
        out["soon"].sort(key=lambda x: x["left"]); out["overdue"].sort(key=lambda x: x["left"])
        return out
    app.jinja_env.globals["reminders_for"] = reminders_for

    # ------------------------------------------------------------------ notices clear themselves once what they're about is done
    def resolved(n):
        ref, link = (n["ref"] or "") if "ref" in n.keys() else "", n["link"] or ""
        if ref.startswith("asg:") and whole_number(ref[4:]):
            a = g.con.execute("SELECT * FROM assignments WHERE id = ?", (int(ref[4:]),)).fetchone()
            return a is None or scheduling.status(g.con, a)["state"] in ("waiting for evaluation", "marked")
        if ref.startswith("corrfor:") and whole_number(ref[8:]):
            return not g.con.execute("SELECT 1 FROM corrections WHERE student_id = ? AND state = 'waiting'", (int(ref[8:]),)).fetchone()
        if ref.startswith("err:"):
            from . import problems
            e = problems.get(app.config["PATHS"]["data"], ref[4:])
            return e is not None and problems.state_of(e["code"], e["ts"], problems.states(app.config["PATHS"]["data"])) in ("acknowledged", "resolved")
        if ref == "restore" or (link.startswith("/admin/health") and n["text"].startswith("The restore test")):
            from . import backup
            r = backup.restore_status(app.config["PATHS"]["data"]); return bool(r and r["ok"] and r["when"] > str(n["ts"]))
        if ref == "offsite" or (link.startswith("/admin/offsite") and "failed" in n["text"]):
            from . import offsite
            on = [r for r in offsite.overview(g.settings) if r["ready"]]
            return bool(on) and all(r["result"] and r["result"]["ok"] and r["result"]["when"] > str(n["ts"])[:16] for r in on)
        m_ = re.match(r"/parent/attempt/(\d+)", link)
        if m_:
            t = g.con.execute("SELECT status FROM attempts WHERE id = ?", (int(m_.group(1)),)).fetchone(); return t is None or t["status"] == "evaluated"
        if link.startswith("/parent/corrections") and n["student_id"]:
            return not g.con.execute("SELECT 1 FROM corrections WHERE student_id = ? AND state = 'waiting'", (n["student_id"],)).fetchone()
        return False

    @app.before_request
    def clear_done_notices():
        """Once per page view: notices about something now done (handed in, evaluated, checked, acknowledged, fixed) are marked read,
        so they leave the home page and the bell. They stay in the full notifications list; anything still to do stays in view."""
        if request.method != "GET" or g.get("user") is None or request.endpoint in (None, "static") or g.get("con") is None: return None
        try:
            rows = g.con.execute("SELECT * FROM notifications WHERE seen = 0 AND (COALESCE(ref, '') != '' OR link LIKE '/parent/attempt/%' OR link LIKE '/parent/corrections%' "
                                 "OR link LIKE '/admin/health%' OR link LIKE '/admin/offsite%') ORDER BY id DESC LIMIT 200").fetchall()
            done = [n["id"] for n in rows if resolved(n)]
            if done: g.con.execute(f"UPDATE notifications SET seen = 1 WHERE id IN ({','.join('?' * len(done))})", done); g.con.commit()     # V38-B48 (SD-043): saved at once, not while the page is built
        except Exception: pass
        return None
