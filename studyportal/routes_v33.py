"""Version 33: open work by its test or attempt ID; batched time and idle heartbeats; the parent's time charts with drill-down."""
import datetime, json
from flask import g, request, redirect, url_for, render_template, abort, jsonify
from . import db, ids


def register(app, h):
    login_required, kid_ids, log = h["login_required"], h["kid_ids"], h["log"]

    def att_ids(pk):
        r = g.con.execute("SELECT test_id, attempt_id FROM attempts WHERE id = ?", (pk,)).fetchone()
        return {"test": (r["test_id"] if r else "") or "", "attempt": (r["attempt_id"] if r else "") or ""}

    def asg_ids(pk):
        r = g.con.execute("SELECT a.test_id, (SELECT t.attempt_id FROM attempts t WHERE t.test_id = a.test_id AND t.student_id = a.student_id ORDER BY t.id DESC LIMIT 1) AS attempt_id "
                          "FROM assignments a WHERE a.id = ?", (pk,)).fetchone()
        return {"test": (r["test_id"] if r else "") or "", "attempt": (r["attempt_id"] if r else "") or ""}
    app.jinja_env.globals.update(att_ids=att_ids, asg_ids=asg_ids, now_iso=db.now)

    # ------------------------------------------------------------------ open a test or attempt by its ID
    @app.route("/go")
    @login_required()
    def jump():
        """A student opens or resumes their own work; a parent goes straight to evaluating (or rescheduling) their child's. Anyone else's ID is 'not found'."""
        raw = (request.args.get("id") or "").strip(); key = ids.normalise(raw)
        role = g.user["role"]; parent = "parent" in h["caps"](g.user)
        if role != "student" and not parent: abort(403)
        def nothing(msg=None):
            return render_template("jump.html", key=raw[:40], found=None, msg=msg or "No test or attempt with that ID is yours to open. Check the ID (it looks like TST-20261214-A7K2 or ATT-20261214-M9P4)."), 404
        if not raw: return render_template("jump.html", key="", found=None, msg=None, ask=True)          # no ID yet: show the box
        if not key: return nothing("That doesn't look like a test or attempt ID. They look like TST-20261214-A7K2 or ATT-20261214-M9P4 (capitals or small letters both work).")
        allowed = [g.user["id"]] if role == "student" else sorted(kid_ids())
        if not allowed: return nothing()
        q = ",".join("?" * len(allowed))
        col = "attempt_id" if key.startswith("ATT") else "test_id"
        t = g.con.execute(f"SELECT id, status FROM attempts WHERE {col} = ? AND student_id IN ({q}) ORDER BY id DESC LIMIT 1", (key, *allowed)).fetchone()
        if t:
            log("Opened work by ID", key)
            if role == "student": return redirect(url_for("take", tid=t["id"]) if t["status"] == "in_progress" else url_for("summary", tid=t["id"]))
            return redirect(url_for("parent_attempt", tid=t["id"]))
        if col == "test_id":
            a = g.con.execute(f"SELECT a.*, x.code, x.title, s.name AS subject FROM assignments a JOIN assessments x ON x.id = a.assessment_id JOIN subjects s ON s.id = x.subject_id "
                              f"WHERE a.test_id = ? AND a.student_id IN ({q})", (key, *allowed)).fetchone()
            if a:
                log("Opened work by ID", key)
                if role != "student": return redirect(url_for("parent_assignment_edit", asg=a["id"]))
                return render_template("jump.html", key=key, found=a, msg=None)
        return nothing()

    # ------------------------------------------------------------------ time and idle heartbeats (batched by the test page)
    @app.route("/attempt/<int:tid>/heartbeat", methods=["POST"])
    @login_required("student")
    def heartbeat(tid):
        """Running totals for this attempt: active and idle seconds overall and per question. Totals only ever grow, and can't exceed the time since it started."""
        a = g.con.execute("SELECT * FROM attempts WHERE id = ? AND student_id = ?", (tid, g.user["id"])).fetchone()
        if not a: abort(404)
        if a["status"] != "in_progress": return jsonify(ok=False, reason="finished"), 409
        try:
            body = request.get_json(silent=True) or json.loads(request.form.get("data") or "{}")
            started = datetime.datetime.fromisoformat(str(a["started_at"])[:19].replace("T", " "))
            elapsed = max(0, int((db.parse_now() - started).total_seconds())) + 120 if hasattr(db, "parse_now") else 24 * 3600
        except (ValueError, TypeError, RecursionError): body, elapsed = {}, 24 * 3600
        if not isinstance(body, dict): body = {}          # V38-B36 (SD-044): a body that isn't the page's shape counts nothing, never a server error
        def cap(v):
            try: return max(0, min(int(v or 0), elapsed))
            except (TypeError, ValueError, OverflowError): return 0          # not a number (or Infinity): counts as 0
        valid = {r["id"] for r in g.con.execute("SELECT id FROM questions WHERE assessment_id = ?", (a["assessment_id"],))}
        act, idl = cap(body.get("active")), cap(body.get("idle"))
        if act + idl > elapsed: idl = max(0, elapsed - act)
        g.con.execute("UPDATE attempts SET active_seconds = MAX(COALESCE(active_seconds, 0), ?), idle_seconds = MAX(COALESCE(idle_seconds, 0), ?) WHERE id = ?", (act, idl, tid))
        for kind, colname in (("q", "time_spent"), ("qi", "idle_seconds")):
            part = body.get(kind)
            for k, v in list(part.items() if isinstance(part, dict) else [])[:500]:
                try: qid, secs = int(k), cap(v)
                except (TypeError, ValueError): continue
                if qid not in valid: continue
                g.con.execute(f"INSERT INTO responses(attempt_id, question_id, {colname}) VALUES (?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET {colname} = MAX(COALESCE({colname}, 0), excluded.{colname})",
                              (tid, qid, secs))
        return jsonify(ok=True)

    # ------------------------------------------------------------------ the parent's time charts, with drill-down: attempts -> sections -> questions
    @app.route("/parent/time")
    @login_required("parent")
    def parent_time():
        kids = sorted(kid_ids())
        if request.args.get("student") and request.args.get("student", type=int) not in kids: abort(403)        # another family's child: refused, never a page
        if not kids: return render_template("message.html", title="No children linked yet", text="Ask the admin to link your children to your account (Admin > Users).")
        sid = request.args.get("student", type=int) or kids[0]
        if sid not in kids: abort(403)
        kind = request.args.get("kind", "")
        kinds = ["Activity", "Homework", "Quiz", "Practice Test", "Surprise Test"]
        stu = g.con.execute("SELECT * FROM users WHERE id = ?", (sid,)).fetchone()
        rows = g.con.execute("SELECT t.*, x.code, x.title, x.kind, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                             "WHERE t.student_id = ? AND t.status IN ('submitted', 'evaluated')" + (" AND x.kind = ?" if kind in kinds else "") +
                             " ORDER BY COALESCE(t.submitted_at, t.started_at) DESC LIMIT 20", (sid, kind) if kind in kinds else (sid,)).fetchall()
        atts, sections = [], {}
        for t in rows:
            qs = g.con.execute("SELECT q.id, q.qno, q.section, q.marks AS max, r.marks AS got, COALESCE(r.time_spent, 0) AS act, COALESCE(r.idle_seconds, 0) AS idl "
                               "FROM questions q LEFT JOIN responses r ON r.question_id = q.id AND r.attempt_id = ? WHERE q.assessment_id = ? ORDER BY q.pos", (t["id"], t["assessment_id"])).fetchall()
            secs = {}
            for q in qs:
                s_ = secs.setdefault(q["section"] or "General", {"name": q["section"] or "General", "qs": [], "act": 0, "idl": 0, "got": 0.0, "max": 0.0})
                s_["qs"].append(dict(q)); s_["act"] += q["act"]; s_["idl"] += q["idl"]; s_["got"] += q["got"] or 0; s_["max"] += q["max"] or 0
                g_ = sections.setdefault((t["subject"], q["section"] or "General"), {"subject": t["subject"], "name": q["section"] or "General", "n": 0, "act": 0, "idl": 0, "items": []})
                g_["n"] += 1; g_["act"] += q["act"]; g_["idl"] += q["idl"]; g_["items"].append({"tid": t["id"], "attempt_id": t["attempt_id"], "code": t["code"], "qno": q["qno"], "act": q["act"], "idl": q["idl"], "got": q["got"], "max": q["max"]})
            total = t["time_spent"] or (t["active_seconds"] or 0) + (t["idle_seconds"] or 0)
            atts.append({"t": t, "total": total, "act": t["active_seconds"] or sum(q["act"] for q in qs), "idl": t["idle_seconds"] or sum(q["idl"] for q in qs), "sections": list(secs.values())})
        top = max([a["total"] for a in atts] + [a["act"] + a["idl"] for a in atts] + [1])
        sec_rows = sorted(({**v, "avg": round(v["act"] / v["n"]) if v["n"] else 0} for v in sections.values()), key=lambda v: -v["avg"])
        stop = max([s["avg"] for s in sec_rows] + [1])
        return render_template("parent_time.html", stu=stu, atts=atts, top=top, sec_rows=sec_rows[:15], stop=stop, kind=kind, kinds=kinds)
