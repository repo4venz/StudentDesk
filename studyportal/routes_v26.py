"""Version 26: learning features for students, parents' quick tools, and the admin's Health page.
Students: review of mistakes when due, flashcards, revision sessions, exam dates, "Fix it" after marking, display choices.
Parents: practice from weak topics in one click, marking one answer at a time (phone friendly), checking corrections,
Claude's monthly limit per family, a calendar feed. Admins: Health, restore test, grouped errors, off-site connection test."""
import datetime, hashlib, json, os, re, secrets, shutil, sqlite3
from flask import g, request, redirect, url_for, render_template, flash, abort, Response, jsonify
from . import db, learning, timekeeper, problems, offsite, backup, mailer
from .fieldrules import whole_number
from .routes_v37 import uk_date


def register(app, h):
    login_required, log, caps, setv = h["login_required"], h["log"], h["caps"], h["setv"]
    kid_ids, build_test, make_generated, redirect_start = h["kid_ids"], h["build_test"], h["make_generated"], h["redirect_start"]
    own_attempt, questions_for, student_years, audit_event, kid_attempt = h["own_attempt"], h["questions_for"], h["student_years"], h["audit_event"], h["kid_attempt"]
    DATA = app.config["PATHS"]["data"]; DBP = app.config["DB_PATH"]
    today = lambda: timekeeper.today()
    app.jinja_env.globals.update(body_classes=learning.body_classes, command_tip=learning.command_tip, my_prefs=learning.prefs, CONFIDENCE=learning.CONFIDENCE)

    def student_row(sid):
        r = g.con.execute("SELECT * FROM users WHERE id = ? AND role = 'student' AND active = 1", (sid,)).fetchone()
        if not r: abort(404)
        return r

    def may_see(sid):
        u = g.user
        return (u["role"] == "student" and u["id"] == sid) or ("parent" in caps(u) and sid in kid_ids())

    # ------------------------------------------------------------------ students: review, flashcards, revision
    @app.route("/student/review", methods=["POST"])
    @login_required("student")
    def student_review():
        qids = learning.due_today(g.con, g.user["id"], today())
        if not qids:
            flash("Nothing is due for review today: well done. Questions you got wrong come back after 1, 3, 7 and 21 days.", "ok"); return redirect(url_for("student_home"))
        subj = g.con.execute("SELECT x.subject_id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE q.id = ?", (qids[0],)).fetchone()["subject_id"]
        aid = make_generated(subj, f"Review today {timekeeper.now():%d %b}", "Practice", qids)
        log("Started today's review", f"{len(qids)} questions"); return redirect_start(aid)

    @app.route("/student/flashcards")
    @login_required("student")
    def student_flashcards():
        if g.settings.get("show_results") != "1":
            return render_template("flashcards.html", cards=[], off=True)
        cards = learning.flashcards(g.con, g.user["id"]); log("Opened flashcards", f"{len(cards)} cards")
        return render_template("flashcards.html", cards=cards, off=False)

    @app.route("/student/revise", methods=["POST"])
    @login_required("student")
    def student_revise():
        tid = request.form.get("topic_id", type=int); sj = request.form.get("subject_id", "")
        if tid:
            t = g.con.execute("SELECT subject_id FROM topics WHERE id = ?", (tid,)).fetchone()
            if not t: abort(404)
            sj = str(t["subject_id"])
        why = "Choose a topic."
        for kind in ("quiz", "homework", "activity"):
            aid, why = build_test(g.user, kind, sj or "all", tid)
            if aid: log("Started a revision session", why); return redirect_start(aid)
        flash(why, "error"); return redirect(url_for("student_home"))

    # ------------------------------------------------------------------ exam dates (child or parent)
    @app.route("/exams", methods=["POST"])
    @login_required()
    def exams_edit():
        f = request.form; sid = f.get("sid", type=int) or g.user["id"]
        if not may_see(sid) or "viewer" in caps(g.user): abort(403)
        back = request.form.get("back") if (request.form.get("back") or "").startswith("/") and not (request.form.get("back") or "").startswith("//") else url_for("timetable_page")
        if f.get("act") == "delete":
            g.con.execute("DELETE FROM exams WHERE id = ? AND student_id = ?", (f.get("eid", type=int), sid)); log("Removed an exam date", ""); flash("Exam date removed.", "ok")
        else:
            title = (f.get("title") or "").strip()[:80]; d = (f.get("exam_date") or "").strip(); subj = f.get("subject_id", type=int)
            try: dd = datetime.date.fromisoformat(d)
            except ValueError: dd = None
            if not title: flash("Give the exam a name, such as 'End of year science'.", "error")
            elif not dd or dd < today() or dd > today() + datetime.timedelta(days=400): flash("Choose the exam's date: today or later, within the next year.", "error")
            elif subj and not g.con.execute("SELECT 1 FROM subjects WHERE id = ?", (subj,)).fetchone(): flash("Choose one of the subjects in the list.", "error")
            else:
                g.con.execute("INSERT INTO exams(student_id, subject_id, title, exam_date, created_by, created_at) VALUES (?,?,?,?,?,?)", (sid, subj or None, title, dd.isoformat(), g.user["id"], db.now()))
                log("Added an exam date", f"{title} on {dd}"); flash(f"Added {title} on {dd:%a %d %b}. The revision plan now includes it.", "ok")
        return redirect(back)

    # ------------------------------------------------------------------ "Fix it" after marking
    FIXABLE = ("Quiz", "Homework", "Activity", "Practice Test")

    def fixable(a):
        """Corrections are for evaluated quizzes, homework, activities and practice tests only: not surprise tests, exams or review sets."""
        x = g.con.execute("SELECT kind FROM assessments WHERE id = ?", (a["assessment_id"],)).fetchone()
        m = g.con.execute("SELECT mode FROM attempts WHERE id = ?", (a["id"],)).fetchone()
        return bool(x) and x["kind"] in FIXABLE and (m is None or (m["mode"] or "practice") != "exam")
    app.config["FIXABLE"] = fixable

    def lost(a, qid):
        r = g.con.execute("SELECT r.marks, q.marks AS max, q.qtype, q.answer, q.text, q.options, r.answer AS mine, r.feedback FROM responses r JOIN questions q ON q.id = r.question_id "
                          "WHERE r.attempt_id = ? AND r.question_id = ?", (a["id"], qid)).fetchone()
        return r if r and r["marks"] is not None and r["marks"] < (r["max"] or 0) else None

    @app.route("/attempt/<int:tid>/fix/<int:qid>", methods=["GET", "POST"])
    @login_required("student")
    def fix_it(tid, qid):
        a = own_attempt(tid)
        if a["status"] != "evaluated" or g.settings.get("show_results") != "1" or not fixable(a): abort(404)
        r = lost(a, qid)
        if not r: abort(404)
        cur = g.con.execute("SELECT * FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, qid)).fetchone()
        if request.method == "POST":
            if cur: flash("This question has already been fixed or its answer shown.", "error"); return redirect(url_for("summary", tid=tid) + f"#q{qid}")
            back_marks = round(((r["max"] or 0) - (r["marks"] or 0)) / 2 * 2) / 2      # half the marks lost, to the nearest half mark
            try:                                                       # V38-B33 (SD-039): a second request at the same moment
                if request.form.get("act") == "reveal":
                    g.con.execute("INSERT INTO corrections(attempt_id, question_id, student_id, state, lost, created_at) VALUES (?,?,?,?,?,?)", (tid, qid, g.user["id"], "revealed", r["max"] - r["marks"], db.now()))
                    return redirect(url_for("summary", tid=tid) + f"#q{qid}")
                ans = (request.form.get("answer") or "").strip()[:4000]
                if not ans: flash("Write your corrected answer first (or press 'Show me the answer').", "error"); return redirect(url_for("fix_it", tid=tid, qid=qid))
                if r["qtype"] == "MCQ":
                    right = ans[:1].upper() == (r["answer"] or "?")[:1].upper()
                    g.con.execute("INSERT INTO corrections(attempt_id, question_id, student_id, answer, state, marks_back, lost, created_at, checked_at) VALUES (?,?,?,?,?,?,?,?,?)",
                                  (tid, qid, g.user["id"], ans[:1].upper(), "right" if right else "wrong", back_marks if right else 0, r["max"] - r["marks"], db.now(), db.now()))
                    flash(f"Right this time: {back_marks:g} mark{'s' if back_marks != 1 else ''} won back." if right else "Not quite. Have a look at the full-mark answer now.", "ok" if right else "error")
                else:
                    g.con.execute("INSERT INTO corrections(attempt_id, question_id, student_id, answer, state, lost, created_at) VALUES (?,?,?,?,?,?,?)", (tid, qid, g.user["id"], ans, "waiting", r["max"] - r["marks"], db.now()))
                    db.notify(g.con, f"{g.user['name']} fixed an answer in {a['code']}: check it to give back up to {back_marks:g} mark{'s' if back_marks != 1 else ''}.", url_for("parent_corrections"), ref=f"corrfor:{g.user['id']}", student_id=g.user["id"], audience="parents")
                    flash("Sent to your parent to check. The full-mark answer is below now.", "ok")
                log("Fixed an answer", f"{a['code']} {qid}"); return redirect(url_for("summary", tid=tid) + f"#q{qid}")
            except sqlite3.IntegrityError:                             # (a double click) got in first: the plain message, not an error page
                flash("This question has already been fixed or its answer shown.", "error"); return redirect(url_for("summary", tid=tid) + f"#q{qid}")
        q = next((d for d in questions_for(a["assessment_id"], tid) if d["id"] == qid), None)
        return render_template("fix_it.html", a=a, q=q, r=r, cur=cur)

    @app.route("/parent/corrections", methods=["GET", "POST"])
    @login_required("parent")
    def parent_corrections():
        kids = kid_ids() or {0}
        if request.method == "POST":
            c = g.con.execute(f"SELECT c.*, q.marks AS max FROM corrections c JOIN questions q ON q.id = c.question_id WHERE c.id = ? AND c.state = 'waiting' AND c.student_id IN ({','.join('?' * len(kids))})",
                              (request.form.get("cid", type=int), *kids)).fetchone()
            if not c: flash("That correction has already been checked, or isn't one of your children's.", "error")
            else:
                right = request.form.get("verdict") == "right"; back_marks = round((c["lost"] or 0) / 2 * 2) / 2
                g.con.execute("UPDATE corrections SET state = ?, marks_back = ?, checked_by = ?, checked_at = ? WHERE id = ?", ("right" if right else "wrong", back_marks if right else 0, g.user["id"], db.now(), c["id"]))
                db.notify(g.con, f"Your correction was checked: {'well done, ' + format(back_marks, 'g') + ' mark(s) won back' if right else 'not quite yet, look at the full-mark answer'}.", url_for("summary", tid=c["attempt_id"]), student_id=c["student_id"], audience="student")
                log("Checked a correction", f"{c['id']}: {'right' if right else 'not yet'}"); flash("Checked. Your child has been told.", "ok")
            return redirect(url_for("parent_corrections"))
        rows = g.con.execute(f"SELECT c.*, q.text, q.answer AS model, q.marks AS max, r.answer AS first, r.feedback, u.name, x.code FROM corrections c JOIN questions q ON q.id = c.question_id "
                             f"JOIN responses r ON r.attempt_id = c.attempt_id AND r.question_id = c.question_id JOIN users u ON u.id = c.student_id JOIN attempts t ON t.id = c.attempt_id "
                             f"JOIN assessments x ON x.id = t.assessment_id WHERE c.state = 'waiting' AND c.student_id IN ({','.join('?' * len(kids))}) ORDER BY c.created_at", tuple(kids)).fetchall()
        return render_template("parent_corrections.html", rows=rows)

    # ------------------------------------------------------------------ parents: practice from weak topics, quick marking
    @app.route("/parent/practise-weak", methods=["POST"])
    @login_required("parent")
    def parent_practise_weak():
        sid = request.form.get("sid", type=int); tid = request.form.get("topic_id", type=int)
        if sid not in kid_ids(): abort(403)
        stu = student_row(sid); t = g.con.execute("SELECT subject_id, name FROM topics WHERE id = ?", (tid,)).fetchone()
        if not t: flash("Choose a topic.", "error"); return redirect(url_for("parent_home"))
        why = ""
        from . import scheduling
        back = request.form.get("back") if (request.form.get("back") or "").startswith("/") and not request.form.get("back", "").startswith("//") else url_for("parent_home")
        for kind in ("homework", "quiz", "activity"):
            db.begin_write(g.con); g.con.execute("SAVEPOINT practice")         # SD-009: the write lock first
            aid, why = build_test(stu, kind, str(t["subject_id"]), tid)
            if aid:
                dup = scheduling.blocking(g.con, sid, aid, ignore=aid)
                if dup:                       # the same practice is still open: refuse (and don't quietly fall back to another kind on the same topic)
                    g.con.execute("ROLLBACK TO practice"); g.con.execute("RELEASE practice")
                    flash(f"{stu['name']} already has {why} {dup}, so another wasn't set. It can be set again once it's been evaluated.", "error"); return redirect(back)
            g.con.execute("RELEASE practice")
            if aid:
                asg_ = g.con.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at, created_by) VALUES (?,?,?,?,?,?,?)",
                              ("practice", sid, aid, (today() + datetime.timedelta(days=3)).isoformat(), f"Practice on {t['name']}", db.now(), g.user["id"])).lastrowid
                db.notify(g.con, f"New practice from {g.user['name']}: {why}", url_for("student_home"), student_id=sid, audience="student", ref=f"asg:{asg_}")
                log("Set practice on a weak topic", f"{stu['name']}: {why}"); flash(f"Set for {stu['name']}: {why} (due in 3 days).", "ok")
                return redirect(request.form.get("back") if (request.form.get("back") or "").startswith("/") and not request.form.get("back", "").startswith("//") else url_for("parent_home"))
        flash(why or "There aren't enough questions on that topic yet.", "error"); return redirect(url_for("parent_home"))

    def practice_open(sid, topic_id):
        """V38 R7 (D38-59): a practice the portal generated on this topic for this child that is still open (scheduled, to do, in progress
        or waiting for evaluation, as scheduling.blocking says), as {title, due, why}; None when another one can be set."""
        cache = g.setdefault("_open_practice", {})
        if sid not in cache:
            from . import scheduling
            rows = g.con.execute("SELECT a.assessment_id, a.due_date, x.code, x.subject_id, x.topic_id FROM assignments a JOIN assessments x ON x.id = a.assessment_id "
                                 "WHERE a.student_id = ? AND x.generated = 1 AND NOT EXISTS (SELECT 1 FROM attempts t WHERE t.assessment_id = a.assessment_id "
                                 "AND t.student_id = a.student_id AND t.status = 'evaluated') ORDER BY a.id DESC LIMIT 200", (sid,)).fetchall()
            out, seen = [], set()
            for r in rows:
                if r["assessment_id"] in seen: continue
                seen.add(r["assessment_id"]); why = scheduling.blocking(g.con, sid, r["assessment_id"])
                if why: out.append({"title": r["code"] or "", "due": r["due_date"], "why": why, "subject_id": r["subject_id"], "topic_id": r["topic_id"]})
            cache[sid] = out
        t = g.con.execute("SELECT subject_id, name FROM topics WHERE id = ?", (topic_id,)).fetchone()
        if not t: return None
        for o in cache[sid]:
            if o["subject_id"] == t["subject_id"] and (o["topic_id"] == topic_id or o["title"].endswith(", " + t["name"])): return o
        return None
    app.jinja_env.globals["practice_open"] = practice_open

    def marking_queue():
        kids = kid_ids() or {0}
        return g.con.execute(f"SELECT r.attempt_id, r.question_id, t.student_id, u.name, x.code, s.name AS subject FROM responses r JOIN attempts t ON t.id = r.attempt_id "
                             f"JOIN questions q ON q.id = r.question_id JOIN users u ON u.id = t.student_id JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                             f"WHERE t.status = 'submitted' AND r.marks IS NULL AND q.marks > 0 AND t.student_id IN ({','.join('?' * len(kids))}) ORDER BY t.submitted_at, q.pos", tuple(kids)).fetchall()

    @app.route("/parent/marking/quick", methods=["GET", "POST"])
    @login_required("parent")
    def parent_quick_mark():
        if request.method == "POST":
            tid = request.form.get("tid", type=int); qid = request.form.get("qid", type=int)
            a = kid_attempt(tid)
            q = g.con.execute("SELECT marks FROM questions WHERE id = ? AND assessment_id = ?", (qid, a["assessment_id"])).fetchone()
            if not q: abort(404)
            if request.form.get("act") != "skip":
                from . import grading
                try: m = max(0.0, min(float(request.form.get("mark", "")), q["marks"] or 0))
                except ValueError: flash("Choose a mark first.", "error"); return redirect(url_for("parent_quick_mark", tid=tid, qid=qid))
                deds, bad = grading.parse_deductions(request.form.get("deductions", ""))
                errs, warns = grading.check_deductions(deds, m, q["marks"]) if not bad else (bad, [])
                if errs: flash("; ".join(errs).capitalize() + ". Nothing was saved: correct the deductions, or leave them empty.", "error"); return redirect(url_for("parent_quick_mark", tid=tid, qid=qid))
                for w in warns: flash(w.capitalize() + ".", "error")
                db.begin_write(g.con)
                ev = grading.begin(g.con, tid, "manual", g.user["id"])
                grading.record(g.con, tid, qid, "manual", g.user["id"], ev, marks=m, feedback=(request.form.get("feedback") or "").strip()[:2000], deductions=deds,
                               model_answer=(request.form.get("model_answer") or "").strip()[:4000] or grading.KEEP)
                complete, got, mx = grading.finish(g.con, ev, tid)
                if complete and a["status"] == "submitted":
                    grading.tell_family(g.con, tid, got, mx, url_for("summary", tid=tid), url_for("parent_attempt", tid=tid))
                    flash(f"{a['code']} is fully marked: {got:g} / {mx:g}. {a['name'] if 'name' in a.keys() else 'Your child'} has been told.", "ok")
                log("Marked one answer", f"{a['code']} {qid}: {m:g}")
            skip = set(filter(None, (request.form.get("skipped") or "").split(","))) | ({f"{tid}-{qid}"} if request.form.get("act") == "skip" else set())
            return redirect(url_for("parent_quick_mark", skipped=",".join(sorted(skip))[:2000]))
        skipped = set(filter(None, (request.args.get("skipped") or "").split(",")))
        queue = [r for r in marking_queue() if f"{r['attempt_id']}-{r['question_id']}" not in skipped]
        cur = None
        if queue:
            r = queue[0]; a = kid_attempt(r["attempt_id"])
            d = next((x for x in questions_for(a["assessment_id"], r["attempt_id"], with_answers=True) if x["id"] == r["question_id"]), None)
            cur = {"a": a, "q": d, "who": r["name"], "left": len(queue)}
        return render_template("parent_quick_mark.html", cur=cur, skipped=",".join(sorted(skipped)))

    # ------------------------------------------------------------------ calendar feed (a secret link; no sign-in needed by calendar apps)
    @app.route("/account/calendar", methods=["POST"])
    @login_required()
    def account_calendar():
        if not isinstance(g.user["id"], int): abort(403)
        if request.form.get("act") == "stop":
            g.con.execute("UPDATE users SET cal_token = NULL WHERE id = ?", (g.user["id"],)); audit_event("settings", "Stopped the calendar link", ""); flash("The calendar link no longer works.", "ok")
        else:
            tok = secrets.token_urlsafe(32)
            g.con.execute("UPDATE users SET cal_token = ? WHERE id = ?", (hashlib.sha256(tok.encode()).hexdigest(), g.user["id"],)); audit_event("settings", "Made a new calendar link", "")
            from flask import session
            session["cal_link"] = url_for("calendar_feed", token=tok, _external=True)
            flash("New calendar link made (any older link stopped working). Copy it into your calendar app now: it's shown only once.", "ok")
        back = request.form.get("back", "")
        return redirect(back + "#calendar" if back in ("/admin/general", "/account") else url_for("account") + "#calendar")

    @app.route("/calendar/<token>.ics")
    def calendar_feed(token):
        if not re.fullmatch(r"[A-Za-z0-9_-]{30,60}", token or ""): abort(404)
        u = g.con.execute("SELECT * FROM users WHERE cal_token = ? AND active = 1", (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        if not u: abort(404)
        if u["role"] == "student": kids = [u["id"]]
        else: kids = [r[0] for r in g.con.execute("SELECT student_id FROM parent_links WHERE parent_id = ?", (u["id"],))]
        ev = []
        for sid in kids:
            n = g.con.execute("SELECT name FROM users WHERE id = ?", (sid,)).fetchone()["name"]; who = "" if u["role"] == "student" else f"{n}: "
            for e in learning.exams(g.con, sid, today()):
                ev.append({"uid": f"exam-{e['id']}", "date": datetime.date.fromisoformat(e["exam_date"]), "title": f"{who}Exam: {e['title']}"})
            for a in g.con.execute("SELECT a.id, a.due_date, x.code, x.title FROM assignments a JOIN assessments x ON x.id = a.assessment_id WHERE a.student_id = ? AND a.due_date >= ?", (sid, today().isoformat())):
                try: ev.append({"uid": f"due-{a['id']}", "date": datetime.date.fromisoformat(a["due_date"][:10]), "title": f"{who}Due: {a['code']}", "note": a["title"]})
                except ValueError: pass
            for i, p in enumerate(learning.plan(g.con, sid, today())):
                ev.append({"uid": f"rev-{sid}-{p['date']}-{i}", "date": p["date"], "title": f"{who}Revise: {p['subject']}, {p['topic']} ({p['minutes']} min)", "note": f"For {p['exam']}"})
        audit_event("activity", "Calendar feed read", f"{len(ev)} events", user=u["username"])
        return Response(learning.ics(ev, f"Student Desk: {u['name']}"), mimetype="text/calendar", headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------------ display and reading choices; daily summary email
    @app.route("/account/display", methods=["POST"])
    @login_required()
    def account_display():
        if not isinstance(g.user["id"], int): abort(403)
        p = {k: (request.form.get(k) if request.form.get(k) in v else (learning.prefs(g.user).get(k) if k == "scheme" else v[0])) for k, v in learning.PREF_CHOICES.items() if k not in ("read_aloud", "digest")}
        p["read_aloud"] = "1" if request.form.get("read_aloud") else "0"; p["digest"] = "1" if request.form.get("digest") else "0"
        g.con.execute("UPDATE users SET prefs = ? WHERE id = ?", (json.dumps(p), g.user["id"])); audit_event("settings", "Changed display and reading choices", json.dumps(p))
        from flask import session
        if p.get("scheme") and p["scheme"] != "portal": session["theme"] = p["scheme"]
        else: session.pop("theme", None)
        flash("Saved. The portal now looks and reads the way you chose.", "ok")
        back = request.form.get("back", "")
        return redirect(back + "#display" if back in ("/admin/general", "/account") else url_for("account") + "#display")

    # ------------------------------------------------------------------ Claude: a monthly limit per family
    @app.route("/settings/claude/limit", methods=["POST"])
    @login_required("parent")
    def claude_limit():
        from . import evaluator
        v = (request.form.get("cap") or "").strip(); fam = evaluator.family_of(g.con, g.user["id"], "parent")
        if not whole_number(v) or int(v) > 100000: flash("Use a whole number of Claude uses a month (0 means no limit).", "error")
        else: setv(f"claude_month_cap_{fam}", str(int(v))); log("Set the family's monthly Claude limit", v); flash("Saved." + (f" Claude can be used {int(v)} times a month by your family." if int(v) else " No monthly limit."), "ok")
        return redirect(url_for("settings_claude"))

    # ------------------------------------------------------------------ admins: Health, restore test, grouped errors, off-site test, dismissing
    def health():
        from . import acme, evaluator
        s = g.settings; rows = []; now = timekeeper.now()
        def add(name, level, text, link): rows.append({"name": name, "level": level, "text": text, "link": link})
        b = backup.list_backups(DATA)
        if not b: add("Backups on this laptop", "red", "There are no backups on this laptop.", url_for("parent_backups"))
        else:
            age = (datetime.datetime.now() - datetime.datetime.fromtimestamp(os.path.getmtime(b[0]["path"]))).days
            add("Backups on this laptop", "green" if age <= 2 else "amber" if age <= 7 else "red", f"Newest: {b[0]['when']} ({len(b)} kept).", url_for("parent_backups"))
        on = [r for r in offsite.overview(s) if r["ready"]]
        if not on: add("Off-site backups", "amber", "No off-site destination is switched on: a fire or theft would lose everything.", url_for("admin_offsite"))
        for r in on:
            res = r["result"]
            if not res: add(f"Off-site: {r['name']}", "amber", "Switched on, but no backup has gone there yet.", url_for("admin_offsite") + "#" + r["section"])
            else:
                old = (now - datetime.datetime.fromisoformat(res["when"])).days if res.get("when") else 99
                lvl = "red" if not res["ok"] else "green" if old <= int(s.get("offsite_every_days") or 1) + 1 else "amber"
                add(f"Off-site: {r['name']}", lvl, f"{res['text']} ({res.get('when', '')})", url_for("admin_offsite") + "#" + r["section"])
        rt = backup.restore_status(DATA)
        if not rt: add("Restore test", "amber", "No backup has been test-restored yet.", url_for("parent_backups") + "#restore-test")
        else: add("Restore test", "green" if rt["ok"] and (now - datetime.datetime.fromisoformat(rt["when"])).days <= 8 else "red" if not rt["ok"] else "amber", f"{rt['text']} ({uk_date(rt['when'], True)})", url_for("parent_backups") + "#restore-test")
        try:
            du = shutil.disk_usage(DATA); free_gb = du.free / 1024 ** 3; pct = 100.0 * du.free / du.total
            add("Disk space", "green" if free_gb >= 2 and pct >= 10 else "amber" if free_gb >= 0.5 else "red", f"{free_gb:.1f} GB free ({pct:.0f}%).", url_for("parent_backups"))
        except OSError: add("Disk space", "amber", "Couldn't read the free space.", url_for("parent_backups"))
        from . import certops as _co, tlsconf as _tl                       # HTTPS work (D4): the home and internet certificates, each one in use
        cst = _co.slot_status(s, DATA); shown = 0
        for slot_, label_ in (("home", "HTTPS certificate"), ("internet", "Internet HTTPS certificate")):
            x_ = cst[slot_]
            if not x_["used"] and not (slot_ == "internet" and _tl.direct_on(s)): continue
            shown += 1; i_ = x_["info"]; left = i_["days_left"] if i_ else None
            lvl = "red" if left is None or not x_["ok"] or left < 7 else "amber" if left < (14 if x_["auto"] else 30) else "green"
            txt = (f"{left} days left" + ("; renews by itself." if x_["auto"] else "; replace it before then.")) if i_ and x_["ok"] else "The certificate can't be read or has expired."
            add(label_, lvl, txt, url_for("admin_certs") + "#" + slot_)
        if s.get("internet_http") == "allow" and s.get("internet_mode", "off") != "off":
            add("Plain HTTP from the internet", "red", "Allowed: passwords and codes sent over HTTP can be read on the way.", url_for("parent_network")); shown += 1
        if not shown: add("HTTPS certificate", "info", "Not using HTTPS (fine on a home network only).", url_for("parent_network"))
        st = timekeeper.STATE
        add("Time", "info" if s.get("ntp_enabled") != "1" else "green" if st.get("ok") else "amber", "Checked against time servers." if st.get("ok") else "Not checked against time servers yet." if s.get("ntp_enabled") == "1" else "Time servers aren't used.", url_for("admin_time"))
        ms = mailer.STATUS
        if not mailer.configured(s): add("Email", "amber", "Email isn't set up, so nobody gets alerts or marks by email.", url_for("parent_settings"))
        else: add("Email", "red" if ms.get("fail_at", "") > ms.get("ok_at", "") else "green", ("Last email failed: " + ms.get("fail", "")) if ms.get("fail_at", "") > ms.get("ok_at", "") else "Set up" + (f"; last sent {uk_date(ms['ok_at'], True)}." if ms.get("ok_at") else "."), url_for("parent_settings"))
        ls = problems.status(DATA)
        if not ls["ok"]: add("Error log", "red", "The error log can't be written: " + ls["why"], url_for("admin_errors"))
        n = problems.open_count(DATA, (now - datetime.timedelta(days=7)).strftime("%Y-%m-%d"))
        add("Error log", "green" if not n else "amber" if n <= 5 else "red", f"{n} problem{'s' if n != 1 else ''} this week not yet acknowledged." if n else "No new problems this week.", url_for("admin_errors", kind="serious", view="grouped"))
        chk = db.check(g.con); add("Database", "green" if chk["ok"] else "red", "Checked: all consistent." if chk["ok"] else "; ".join(chk["problems"])[:200], url_for("admin_database"))
        from . import config as _cfg, datafolder as _df          # 38.0 R6 (D38-55): where the data is, and how the one-time move went
        mv, pend, hlp = _df.status(DATA), _cfg.PENDING_MOVE, url_for("help_page", q="data folder")
        if pend and os.path.normcase(os.path.abspath(pend[0])) == os.path.normcase(os.path.abspath(DATA)):
            add("Data folder", "amber", f"Still using the older folder {DATA}: moving it to {pend[1]} didn't work, so the move will be tried again at the next start. "
                "Nothing was lost. The error log and the admin notice say why.", url_for("admin_errors"))
        elif mv and mv.get("old_changed"):
            add("Data folder", "amber", f"{DATA}. The older folder {mv['from']} has changed since its data was moved here ({uk_date(mv.get('at', ''), True)}): an older copy of "
                "the portal or a script may still be using it. This portal uses only the folder above, and the older folder is left as it is.", hlp)
        elif mv:
            add("Data folder", "green", f"{DATA}. Moved here from {mv['from']} ({uk_date(mv.get('at', ''), True)}): {mv.get('files', 0)} files and {mv.get('rows', 0)} database rows checked. "
                + ("The older folder is kept as a spare copy." if mv.get("old_present") else "The older folder has since been removed."), hlp)
        else: add("Data folder", "info", f"{DATA}.", hlp)
        worst = "red" if any(r["level"] == "red" for r in rows) else "amber" if any(r["level"] == "amber" for r in rows) else "green"
        return rows, worst
    app.config["HEALTH"] = health

    @app.route("/admin/health")
    @login_required("audit")
    def admin_health():
        rows, worst = health(); return render_template("admin_health.html", rows=rows, worst=worst, tab="health")

    @app.route("/admin/restore-test", methods=["POST"])
    @login_required("admin")
    def admin_restore_test():
        r = backup.restore_check(DATA, force=True)
        log("Tested restoring the newest backup", r["text"] if r else "no backups")
        flash(("Restore test passed: " if r["ok"] else "Restore test failed: ") + r["text"] if r else "There's no backup to test yet: make one first.", "ok" if r and r["ok"] else "error")
        return redirect(request.form.get("back") if (request.form.get("back") or "").startswith("/admin/health") else url_for("parent_backups") + "#restore-test")

    @app.route("/admin/errors/state", methods=["POST"])
    @login_required("admin")
    def admin_errors_state():
        code = (request.form.get("code") or "").strip()[:60]; st = request.form.get("state", "")
        if not re.fullmatch(r"[A-Z]{2}-[A-Z0-9-]{1,40}", code) or st not in ("new", "acknowledged", "resolved"): abort(400)
        problems.set_state(DATA, code, st, g.user["username"]); audit_event("settings", f"Marked an error code {st}", code)
        from . import v36 as _v36
        if st == "resolved":
            items = [(e["id"], e["code"]) for e in problems.search(DATA, code=code, limit=100000) if e.get("code") == code]
            _v36.resolve(g.con, items, g.user["id"] if isinstance(g.user["id"], int) else None, g.user["username"])
        elif st == "new": g.con.execute("DELETE FROM error_reviews WHERE code = ?", (code,))
        flash(f"{code}: {'acknowledged (it stays listed, but no longer counts as new)' if st == 'acknowledged' else 'resolved (it shows as back again if it happens again)' if st == 'resolved' else 'marked new again'}.", "ok")
        return redirect(url_for("admin_errors", view="grouped", **{k: request.form.get(k, "") for k in ("from", "to", "kind")}))

    @app.route("/admin/offsite/test", methods=["POST"])
    @login_required("admin")
    def admin_offsite_test():
        if app.config.get("OFFSITE_TEST"): return app.config["OFFSITE_TEST"]()     # version 36: only a destination that's switched on and set up; OAuth errors stay on their panel
        x = request.form.get("dest", "")
        if x not in offsite.DESTS: abort(400)
        name = offsite.DEST_NAMES[x]
        try:
            lst = offsite.copies(g.settings, x, "list", save=lambda v: setv("offsite_onedrive_refresh", v), pin=lambda v: setv("offsite_sftp_hostkey", v))
            log(f"Tested the connection to {name}", f"{len(lst)} copies"); flash(f"Connected to {name}: the sign-in and folder work ({len(lst)} portal backup{'s' if len(lst) != 1 else ''} there).", "ok")
        except Exception as e: flash(app.config["FAILED"](f"Testing the connection to {name} failed", e, service=name)[0], "error")
        return redirect(url_for("admin_offsite") + "#" + offsite.SECTION.get(x, "plan"))

    @app.route("/admin/offsite/dismiss", methods=["POST"])
    @login_required("admin")
    def admin_offsite_dismiss():
        what = request.form.get("what", "")
        if what == "status":
            offsite.record_status(g.con, DBP, g.settings); setv("offsite_status", ""); log("Closed the last off-site run message", "")
        elif what in offsite.DESTS:
            setv(f"offsite_result_{what}", ""); log("Closed an off-site result", offsite.DEST_NAMES[what])
        else: abort(400)
        flash("Closed. The details stay in the Error log.", "ok"); return redirect(url_for("admin_offsite") + ("#plan" if what == "status" else "#" + offsite.SECTION.get(what, "plan")))

    # ------------------------------------------------------------------ what the pages show (each page only asks about a child it may already show)
    def claude_family():
        from . import evaluator
        u = g.user; role = "student" if u["role"] == "student" else "parent" if "parent" in caps(u) else "admin"
        fam = evaluator.family_of(g.con, u["id"], role) if isinstance(u["id"], int) else 0
        return {"family": fam, "used": evaluator.month_used(g.con, fam) if fam else 0, "cap": int(g.settings.get(f"claude_month_cap_{fam}") or 0) if fam else 0}

    def families_usage():
        from . import evaluator
        start = timekeeper.now().strftime("%Y-%m-01")
        rows = g.con.execute("SELECT family_id, COUNT(*) AS n FROM api_usage WHERE ts >= ? GROUP BY family_id ORDER BY n DESC", (start,)).fetchall()
        out = []
        for r in rows:
            fid = r["family_id"] or 0; who = g.con.execute("SELECT name FROM users WHERE id = ?", (fid,)).fetchone() if fid else None
            out.append({"family": (who["name"] + "'s family") if who else ("Admins and older uses" if not fid else f"Family {fid}"), "n": r["n"], "cap": int(g.settings.get(f"claude_month_cap_{fid}") or 0) if fid else 0})
        return out

    app.jinja_env.globals.update(
        review_for=lambda sid: learning.review_counts(g.con, sid, today()), plan_for=lambda sid, days=14: learning.plan(g.con, sid, today(), days),
        exams_for=lambda sid: learning.exams(g.con, sid, today()), mastery_for=lambda sid: learning.mastery(g.con, sid),
        week_for=lambda stu: learning.week_summary(g.con, stu, today()), signals_for=lambda sid: learning.signals(g.con, sid, today()),
        encourage_for=lambda sid: learning.encouragement(g.con, sid, today()), confident_wrong_for=lambda sid: learning.confident_wrong(g.con, sid),
        calibration_for=lambda sid: learning.calibration(g.con, sid), exam_subjects=lambda: g.con.execute("SELECT id, name, year FROM subjects WHERE active = 1 AND name != 'Mixed subjects' ORDER BY year, name").fetchall(),
        claude_family=claude_family, families_usage=families_usage, health_summary=lambda: health()[1] if g.get("user") is not None and "audit" in caps(g.user) else None,
        today_iso=lambda: today().isoformat(), restore_status=lambda: backup.restore_status(DATA))
