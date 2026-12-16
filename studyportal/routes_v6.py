"""Version 6 pages: parents set tests for any topic, searching tests and questions, off-site backups, and restoring encrypted backups."""
import datetime, json, os, re, tempfile, threading, time
from flask import g, request, session, redirect, url_for, render_template, flash, abort
from . import db, mailer, offsite, backup, tracking, timekeeper, security
from .fieldrules import whole_number

KIND_LABELS = [("quiz", "Quiz (multiple choice, marked at once)"), ("activity", "Activity test"), ("homework", "Homework test"), ("practice", "Practice test (timed)"), ("mixed", "Mixed practice test")]


def register(app, h):
    login_required, log, setv, audit_event, caps = h["login_required"], h["log"], h["setv"], h["audit_event"], h["caps"]
    DBP = app.config["DB_PATH"]; DATA = app.config["PATHS"]["data"]

    def email_child(kid, subject, lines):
        """Emails the child (if they have an email address). Returns a short note for the parent."""
        to = (kid["email"] or "").strip()
        if not to: return f"{kid['name']} has no email address yet; add one on My children to email them."
        if not g.settings.get("smtp_host"): return "Email isn't set up on this portal yet, so no email was sent."
        url = g.settings.get("portal_url") or ""
        mailer.send_in_background(g.settings, to, subject, "\n".join(lines + ([f"", f"Open the portal: {url}"] if url else [])))
        return f"An email is on its way to {kid['name']}."

    def child(sid):
        if sid not in h["kid_ids"]():
            audit_event("security", "Refused: child not linked to this parent", str(sid), 403); h["suspicious"]("forbidden", f"child {sid}"); abort(403)
        return g.con.execute("SELECT * FROM users WHERE id = ?", (sid,)).fetchone()

    # ------------------------------------------------------------------ parents set tests for any topic
    @app.route("/parent/set-test/preview")
    @login_required("parent")
    def parent_set_test_preview():
        """What the chosen test would be: questions, marks and minutes (a new test is built as a sample, then removed)."""
        from flask import jsonify
        if "viewer" in caps(g.user): abort(403)
        kids = h["kid_rows"](); what = request.args.get("what", ""); kind = request.args.get("kind", "quiz")
        if not kids or not what: return jsonify(ok=False)
        kid = child(request.args.get("student", type=int) or kids[0]["id"])
        if what.startswith("a:") and whole_number(what[2:]):
            x = g.con.execute("SELECT x.*, s.name AS subject, s.year FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ?", (int(what[2:]),)).fetchone()
            if not x: return jsonify(ok=False)
            n = g.con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (x["id"],)).fetchone()[0]
            return jsonify(ok=True, existing=True, title=f"{x['code']}" + (f": {x['title']}" if x["title"] else ""), where=f"{x['year']} {x['subject']}", kind=x["kind"], questions=n, marks=x["total_marks"] or 0, minutes=x["time_limit"])
        if what == "all": subject, topic = "all", None
        elif what.startswith("s:"): subject, topic = what[2:], None
        elif what.startswith("t:") and whole_number(what[2:]):
            tp = g.con.execute("SELECT subject_id FROM topics WHERE id = ?", (int(what[2:]),)).fetchone(); subject, topic = (str(tp["subject_id"]) if tp else "0"), int(what[2:])
        else: return jsonify(ok=False)
        g.con.commit(); db.begin_write(g.con)                          # V38-B19: the write lock first (SD-009), so the sample can't fail half-way
        aid, title = h["build_test"](kid, kind, subject, topic)
        if not aid: g.con.rollback(); return jsonify(ok=False, msg=title)
        x = g.con.execute("SELECT x.*, s.name AS subject, s.year FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ?", (aid,)).fetchone()
        n = g.con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (aid,)).fetchone()[0]
        out = dict(ok=True, existing=False, title=x["title"] or title, where=f"{x['year']} {x['subject']}", kind=x["kind"], questions=n, marks=x["total_marks"] or 0, minutes=x["time_limit"])
        g.con.execute("DELETE FROM assessments WHERE id = ?", (aid,)); g.con.commit()          # only a sample: nothing is kept
        return jsonify(out)

    @app.route("/parent/set-test", methods=["GET", "POST"])
    @login_required("parent")
    def parent_set_test():
        if request.values.get("student"): child(request.values.get("student", type=int))     # refuses (and records) a child who isn't linked
        kids = h["kid_rows"]()
        if not kids: return render_template("message.html", title="No children linked yet", text="Ask the admin to link your children to your account.")
        kid = child(request.values.get("student", type=int) or kids[0]["id"])
        years = h["student_years"](kid)
        if request.method == "POST":
            f = request.form; what = f.get("what", ""); kind = f.get("kind", "quiz")
            if what == "all": subject, topic = "all", None
            elif what.startswith("s:"): subject, topic = what[2:], None
            elif what.startswith("t:"):
                tp = g.con.execute("SELECT subject_id FROM topics WHERE id = ?", (int(what[2:]),)).fetchone()
                subject, topic = (str(tp["subject_id"]) if tp else "0"), int(what[2:])
            elif what.startswith("a:") and whole_number(what[2:]): subject = topic = None          # an existing test chosen on Find tests
            else: flash("Choose what the test should cover.", "error"); return redirect(url_for("parent_set_test", student=kid["id"]))
            existing = what.startswith("a:")
            if existing:
                x0 = g.con.execute("SELECT id, code, title FROM assessments WHERE id = ? AND active = 1 AND generated = 0", (int(what[2:]),)).fetchone()
                aid, title = (x0["id"], x0["code"] + (f": {x0['title']}" if x0["title"] else "")) if x0 else (None, "That test isn't available any more.")
            else:
                if topic is None and kind != "mixed" and what == "all": kind = "mixed"
                db.begin_write(g.con); g.con.execute("SAVEPOINT newwork")         # SD-009: the write lock first
                aid, title = h["build_test"](kid, kind, subject, topic)
                if aid:
                    from . import scheduling
                    why = scheduling.blocking(g.con, kid["id"], aid, ignore=aid)
                    if why:
                        g.con.execute("ROLLBACK TO newwork"); g.con.execute("RELEASE newwork")
                        flash(f"{kid['name']} already has {title} {why}, so it wasn't set again. It can be set again once it's been evaluated. To change its dates, use Scheduled work.", "error")
                        return redirect(url_for("parent_assignments", student=kid["id"]))
                g.con.execute("RELEASE newwork")
            if not aid: flash(title, "error"); return redirect(url_for("parent_set_test", student=kid["id"]))
            if existing:
                from . import scheduling
                why = scheduling.blocking(g.con, kid["id"], aid)
                if why:
                    flash(f"{kid['name']} already has {title} {why}, so it wasn't set again. It can be set again once it's been evaluated. To change its dates, use Scheduled work.", "error")
                    return redirect(url_for("parent_assignments", student=kid["id"]))
            opens = ""
            if f.get("open_date"):
                opens = f"{f['open_date']} {f.get('open_time') or '00:00'}:00"
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:00", opens): opens = ""
            due = f.get("due") if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", f.get("due", "")) else None
            note = f.get("note", "").strip()[:120]
            asg_id = g.con.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at, kind, created_by, available_from) VALUES (?, ?,?,?,?,?,?,?,?)",
                          ("exam" if request.form.get("mode") == "exam" else "practice", kid["id"], aid, due, note, db.now(), "test", g.user["id"], opens or None)).lastrowid
            _m = "" if existing else request.form.get("minutes", "").strip()    # a test from the bank keeps its own timer (change it on the Questions page)
            if not existing:
                _x = g.con.execute("SELECT kind, total_marks FROM assessments WHERE id = ?", (aid,)).fetchone()
                g.con.execute("UPDATE assessments SET time_limit = ? WHERE id = ?", ((int(_m) or None) if whole_number(_m) and int(_m) <= 300 else h["default_minutes"](_x["kind"], _x["total_marks"], g.con.execute("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (aid,)).fetchone()[0]), aid))
            h["journal"](f"Set a test for {kid['name']}: {title}", [{"sql": "DELETE FROM assignments WHERE id = ?", "params": [asg_id]}] + ([] if existing else [{"sql": "DELETE FROM assessments WHERE id = ?", "params": [aid]}]))
            x = g.con.execute("SELECT total_marks, time_limit FROM assessments WHERE id = ?", (aid,)).fetchone()
            db.notify(g.con, f"Test set for {kid['name']}: {title}", "/parent/set-test", student_id=kid["id"], audience="parents")
            log("Set a test", f"{kid['username']}: {title}" + (f", opens {opens[:16]}" if opens else ""))
            msg = f"Set for {kid['name']}: {title} ({x['total_marks']:g} marks, {x['time_limit']} minutes)" + (f", opening {opens[:16]}" if opens else "") + "."
            if f.get("email"):
                msg += " " + email_child(kid, f"New test from {g.user['name']}: {title}", [f"Hello {kid['name']},", "", f"{g.user['name']} has set you a test: {title}.",
                       f"It has {x['total_marks']:g} marks and the timer is {x['time_limit']} minutes."] + ([f"It opens on {opens[:16]}."] if opens else []) + ([f"Please finish it by {due}."] if due else []) + ([f"Note: {note}"] if note else []))
                g.con.execute("UPDATE assignments SET emailed = 1 WHERE assessment_id = ? AND student_id = ?", (aid, kid["id"]))
            flash(msg, "ok"); return redirect(url_for("parent_set_test", student=kid["id"]))
        subjects = []
        for y in years:
            for s in g.con.execute("SELECT * FROM subjects WHERE year = ? AND name != 'Mixed subjects' ORDER BY name", (y,)):
                tps = g.con.execute("SELECT tp.* FROM topics tp WHERE tp.subject_id = ? AND EXISTS (SELECT 1 FROM assessments x WHERE x.topic_id = tp.id AND x.generated = 0 AND x.active = 1) ORDER BY tp.pos", (s["id"],)).fetchall()
                subjects.append({"id": s["id"], "name": s["name"], "year": y, "topics": tps})
        rows = [a for a in tracking.assignments(g.con, kid["id"]) if a.get("kind") in ("test", "surprise")][::-1][:30]
        pre, history = None, []
        if request.args.get("aid", type=int):                  # an existing test chosen on Find tests
            pre = g.con.execute("SELECT x.*, s.name AS subject, s.year FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = ?", (request.args.get("aid", type=int),)).fetchone()
            for k in kids:
                r = g.con.execute("SELECT COUNT(*) AS n, MAX(submitted_at) AS last, MAX(CASE WHEN max_score > 0 THEN score * 100.0 / max_score END) AS best FROM attempts WHERE assessment_id = ? AND student_id = ? AND status != 'in_progress'",
                                  (request.args.get("aid", type=int), k["id"])).fetchone()
                history.append({"name": k["name"], "n": r["n"], "last": r["last"], "best": r["best"]})
        return render_template("parent_set_test.html", kids=kids, kid=kid, years=years, subjects=subjects, kinds=KIND_LABELS, rows=rows, pre=pre, history=history)

    @app.route("/parent/child-email", methods=["POST"])
    @login_required("parent")
    def parent_child_email():
        kid = child(request.form.get("sid", type=int)); em = request.form.get("email", "").strip()
        if em and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", em): flash("That email address doesn't look right.", "error")
        else:
            g.con.execute("UPDATE users SET email = ? WHERE id = ?", (em, kid["id"])); log("Set child's email", kid["username"]); flash(f"Saved {kid['name']}'s email.", "ok")
        return redirect(request.referrer or url_for("parent_students"))

    # ------------------------------------------------------------------ finding tests and questions (students: their own; parents: their children)
    @app.route("/tests")
    @login_required()
    def find_tests():
        me = caps(g.user); a = request.args
        if "student" in me: kid = g.user; kids = []
        elif "parent" in me:
            if a.get("student"): child(a.get("student", type=int))
            kids = h["kid_rows"]()
            if not kids: return render_template("message.html", title="No children linked yet", text="Ask the admin to link your children to your account.")
            kid = child(a.get("student", type=int) or kids[0]["id"])
        else: abort(403)
        years = h["student_years"](kid)
        year = a.get("year", ""); subj = a.get("subject", type=int); topic = a.get("topic", type=int); kind = a.get("kind", ""); status = a.get("status", "")
        d1, d2, q = a.get("from", ""), a.get("to", ""), a.get("q", "").strip()[:80]; view = a.get("view", "tests")
        want_years = [year] if year in years else years
        subjects = g.con.execute(f"SELECT * FROM subjects WHERE year IN ({','.join('?' * len(years))}) ORDER BY year, name", years).fetchall()
        topics = g.con.execute("SELECT * FROM topics WHERE subject_id = ? ORDER BY pos", (subj,)).fetchall() if subj else []
        now = db.now(); rows = []; questions = []
        if view == "questions":
            sql = ("SELECT q.id, q.qno, q.text, q.shared, q.marks, q.qtype, q.answer, q.section, x.code, x.kind, s.name AS subject, s.year, tp.name AS topic "
                   "FROM questions q JOIN assessments x ON x.id = q.assessment_id JOIN subjects s ON s.id = x.subject_id LEFT JOIN topics tp ON tp.id = x.topic_id "
                   f"WHERE x.generated = 0 AND x.active = 1 AND s.year IN ({','.join('?' * len(want_years))})")
            args = list(want_years)
            if subj: sql += " AND s.id = ?"; args.append(subj)
            if topic: sql += " AND x.topic_id = ?"; args.append(topic)
            if kind: sql += " AND x.kind = ?"; args.append(kind)
            if q: sql += " AND (q.text LIKE ? OR q.shared LIKE ? OR q.section LIKE ?)"; args += [f"%{q}%"] * 3
            questions = g.con.execute(sql + " ORDER BY s.year, s.name, tp.pos, x.pos, q.pos LIMIT 200", args).fetchall()
        else:
            # every test the child can see: from the bank, set for them, or made by them; with its status for this child
            sql = ("SELECT x.id, x.code, x.title, x.kind, x.total_marks, x.time_limit, x.generated, x.created_at, s.name AS subject, s.year, tp.name AS topic, tp.id AS topic_id, "
                   f"(SELECT COUNT(*) FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = {int(kid['id'])} AND t.status != 'in_progress') AS tries, "
                   "a.id AS asg, a.kind AS asg_kind, a.due_date, a.available_from, a.created_at AS set_at, "
                   "(SELECT t.status FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = ? ORDER BY t.id DESC LIMIT 1) AS att_status, "
                   "(SELECT t.id FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = ? ORDER BY t.id DESC LIMIT 1) AS att_id, "
                   "(SELECT t.submitted_at FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = ? ORDER BY t.id DESC LIMIT 1) AS done_at, "
                   "(SELECT t.score FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = ? ORDER BY t.id DESC LIMIT 1) AS score "
                   "FROM assessments x JOIN subjects s ON s.id = x.subject_id LEFT JOIN topics tp ON tp.id = x.topic_id "
                   "LEFT JOIN assignments a ON a.assessment_id = x.id AND a.student_id = ? "
                   f"WHERE x.active = 1 AND (x.generated = 0 AND s.year IN ({','.join('?' * len(want_years))}) OR a.id IS NOT NULL "
                   "OR EXISTS (SELECT 1 FROM attempts t2 WHERE t2.assessment_id = x.id AND t2.student_id = ?))")
            args = [kid["id"]] * 5 + list(want_years) + [kid["id"]]
            if year and year in years: sql += " AND s.year = ?"; args.append(year)
            if subj: sql += " AND s.id = ?"; args.append(subj)
            if topic:
                tn = re.sub(r"^\d+\.\s*", "", (g.con.execute("SELECT name FROM topics WHERE id = ?", (topic,)).fetchone() or {"name": ""})["name"]).lower()
                sql += (" AND (x.topic_id = ? OR EXISTS (SELECT 1 FROM questions q JOIN questions sq ON sq.id = q.source_qid JOIN assessments sx ON sx.id = sq.assessment_id "
                        "WHERE q.assessment_id = x.id AND (sx.topic_id = ? OR lower(sq.section) = ?)))"); args += [topic, topic, tn]
            if kind: sql += " AND x.kind = ?"; args.append(kind)
            if q: sql += " AND (x.code LIKE ? OR x.title LIKE ? OR EXISTS (SELECT 1 FROM questions q WHERE q.assessment_id = x.id AND (q.text LIKE ? OR q.section LIKE ?)))"; args += [f"%{q}%"] * 4
            for r in g.con.execute(sql + " ORDER BY COALESCE(a.created_at, x.created_at) DESC, x.id DESC LIMIT 600", args).fetchall():
                d = dict(r)
                if r["att_status"] in ("submitted", "evaluated"): st = "completed"
                elif r["asg"] and r["available_from"] and r["available_from"] > now: st = "scheduled"
                elif r["asg"] or r["att_status"] == "in_progress": st = "todo"
                else: st = "available"
                d["status"] = st
                d["when"] = (r["done_at"] if st == "completed" else (r["available_from"] if st == "scheduled" else (r["set_at"] or r["created_at"]))) or ""
                if status and st != status: continue
                if d1 and d["when"][:10] < d1: continue
                if d2 and d["when"][:10] > d2: continue
                rows.append(d)
        counts = {}
        for r in rows: counts[r["status"]] = counts.get(r["status"], 0) + 1
        if q or d1 or d2 or subj or kind or status: audit_event("search", "Searched tests" if view != "questions" else "Searched questions", json.dumps({k: v for k, v in a.items() if v})[:200])
        return render_template("tests.html", kid=kid, kids=kids, years=years, subjects=subjects, topics=topics, rows=rows[:300], questions=questions, counts=counts, f=a, view=view,
                               kinds=h["KINDS"] + ["Surprise Test"], is_parent="parent" in me)

    # ------------------------------------------------------------------ off-site backups (admin, optional)
    @app.route("/admin/offsite", methods=["GET", "POST"])
    @login_required("admin")
    def admin_offsite():
        failed = app.config["FAILED"]
        from . import v36 as _v36

        def gdrive_error(label, e, plain=None):
            """Records the failure (technical part in the Error log) and keeps it on the Google Drive panel until a sign-in works or an admin dismisses it."""
            told = failed(label, e, plain, service="Google")[0]
            from .friendly import details
            _v36.set_provider_error(g.con, DBP, "gdrive", told, details(e) if not isinstance(e, str) else e, _v36.provider_secrets(db.get_settings(g.con, DBP), "gdrive"))
        if request.method == "POST":
            f = request.form; act = f.get("act"); anchor = "#gdrive"
            if act == "now":
                anchor = "#plan"; g.con.commit(); ok, msg = offsite.run(DBP, "manual"); log("Ran an off-site backup", msg[:150])
                if not ok:
                    st_ = db.get_settings(g.con, DBP)
                    app.config["RECORD"]("operation", "Off-site backup run didn't reach every destination", shown=msg, area="OFFSITE",
                                         technical="\n".join(f"{offsite.DEST_NAMES[x]}: " + ((("backed up" if r_["ok"] else r_["text"]) + (f" (details: {r_['report']})" if r_.get("report") else ""))
                                                              if (r_ := offsite.result(st_, x)) else "no result") for x in offsite.switched_on(st_) or offsite.SHOWN))
                flash(msg, "ok" if ok else "error")
            elif act == "save":                                   # Google Drive's own settings: the OAuth client and the folder name
                cid = f.get("gdrive_client_id", "").strip(); sec = f.get("gdrive_client_secret", "").strip(); folder = f.get("gdrive_folder", "").strip() or "StudentDesk backups"
                need = [n for n, ok in (("the OAuth client ID", cid), ("the client secret", sec or g.settings.get("gdrive_client_secret"))) if not ok]
                if need: flash(f"Nothing was saved: Google Drive needs {offsite.and_list(need)} from Google Cloud Console.", "error")
                else:
                    if g.settings.get("gdrive_refresh") and cid != g.settings.get("gdrive_client_id"):
                        setv("gdrive_refresh", ""); setv("gdrive_folder_id", ""); setv("offsite_on_gdrive", "0")
                        flash("The OAuth client changed, so the old Google sign-in was removed and Google Drive was switched off. Sign in again below.", "ok")
                    if folder != (g.settings.get("gdrive_folder") or offsite.OLD_FOLDER): setv("gdrive_folder_id", "")
                    setv("gdrive_client_id", cid); setv("gdrive_folder", folder)
                    if sec: setv("gdrive_client_secret", sec)
                    audit_event("settings", "Changed Google Drive settings for off-site backups", cid[:12])
                    st = db.get_settings(g.con, DBP)
                    if not st.get("gdrive_refresh"): flash("Saved. Now press Sign in to Google Drive.", "ok")
                    else: setv("offsite_on_gdrive", "1"); flash("Saved. Google Drive is set up and switched on in Destinations and schedule.", "ok")
            elif act == "connect":
                if not (g.settings.get("gdrive_client_id") and g.settings.get("gdrive_client_secret")): flash("Save the OAuth client ID and secret first, then press Sign in to Google Drive.", "error")
                else:
                    try:
                        r = offsite.device_start(g.settings.get("gdrive_client_id", ""))
                        session["gdrive_device"] = {"code": r["device_code"], "user": r["user_code"], "url": r.get("verification_url") or r.get("verification_uri"), "t": time.time(), "interval": r.get("interval", 5)}
                    except Exception as e:
                        gdrive_error("Google Drive sign-in couldn't start", e, "Google didn't accept the sign-in request. Check the OAuth client is of type 'TVs and Limited Input devices' and that the Google Drive API is switched on for its project.")
            elif act == "poll":
                dv = session.get("gdrive_device")
                if not dv: _v36.set_provider_error(g.con, DBP, "gdrive", "The sign-in had already finished or expired. Press Sign in to Google Drive to start again.")
                else:
                    try:
                        tok = offsite.device_poll(g.settings.get("gdrive_client_id", ""), g.settings.get("gdrive_client_secret", ""), dv["code"])
                        if tok:
                            setv("gdrive_refresh", tok); setv("gdrive_folder_id", ""); session.pop("gdrive_device", None); setv("offsite_on_gdrive", "1"); _v36.clear_provider_error(g.con, DBP, "gdrive")
                            audit_event("settings", "Connected Google Drive for backups", "")
                            flash("Google Drive is signed in and switched on in Destinations and schedule. Press 'Back up off-site now' to test it.", "ok")
                        else: flash("Not approved yet. Finish the steps on the other device, then press the button again.", "error")
                    except Exception as e: session.pop("gdrive_device", None); gdrive_error("Google Drive sign-in didn't finish", e)
            elif act == "disconnect":
                gone = _v36.reset_provider(g.con, DBP, "gdrive"); session.pop("gdrive_device", None)
                audit_event("settings", "Removed Google Drive from off-site backups", f"{len(gone)} setting(s) cleared"); flash("Google Drive is signed out, switched off and its settings are cleared.", "ok")
            return redirect(url_for("admin_offsite") + anchor)
        st = g.settings; cx = request.args.get("copies", ""); listing, list_error = None, ""
        if cx in offsite.DESTS and _v36.is_provider_ready(st, cx):
            try: listing = offsite.copies(st, cx, "list", save=lambda v: setv("offsite_onedrive_refresh", v), pin=lambda v: setv("offsite_sftp_hostkey", v))
            except Exception as e: list_error = failed(f"Listing the copies at {offsite.DEST_NAMES[cx]} failed", e, service=offsite.DEST_NAMES[cx])[0]
        elif cx: list_error = (f"{offsite.DEST_NAMES[cx]} isn't switched on and set up, so its copies can't be listed. Choose one of the destinations in the list." if cx in offsite.DEST_NAMES
                               else "Choose one of the destinations in the list."); cx = ""
        m = re.match(r"(ok|failed) (\d{4}-\d{2}-\d{2} \d{2}:\d{2}): (.*)", st.get("offsite_status") or "", re.S)
        last = {"ok": m.group(1) == "ok", "when": m.group(2), "text": m.group(3)} if m else None
        return render_template("admin_offsite.html", device=session.get("gdrive_device"), connected=bool(st.get("gdrive_refresh")), rows=offsite.overview(st),
                               dests={r["key"]: r for r in offsite.overview(st)}, any_on=any(r["on"] and r["ready"] for r in offsite.overview(st)),
                               last=last, time_of_day=st.get("offsite_time") or "02:00", cx=cx, listing=listing, list_error=list_error)

    @app.route("/admin/offsite/copies", methods=["POST"])
    @login_required("admin")
    def admin_offsite_copies():
        """Deletes the copies the admin ticked at one off-site destination. Only files named like the portal's own backups can be deleted."""
        failed = app.config["FAILED"]; f = request.form; x = f.get("dest", "")
        if x not in offsite.DESTS: abort(400)
        from . import v36 as _v36
        if not _v36.is_provider_ready(g.settings, x):
            audit_event("security", "Refused: off-site copies at a destination that isn't switched on and set up", x, 400)
            return render_template("message.html", title="That destination can't be used", text=f"{offsite.DEST_NAMES[x]} isn't switched on and fully set up, so nothing was deleted there. Choose a destination from the list on Off-site backups.", back=True, code=400), 400
        name = offsite.DEST_NAMES[x]; picked = f.getlist("pick")
        odd = [n for n in picked if not re.fullmatch(offsite.COPY_NAME, n or "")]
        if odd: audit_event("security", "Refused to delete files that aren't portal backups", f"{name}: {', '.join(odd)[:150]}", 400)
        if not picked: flash("Tick at least one copy to delete.", "error")
        elif f.get("confirm") != "1": flash("Nothing was deleted: tick 'Yes, delete the ticked copies' to confirm.", "error")
        else:
            try:
                done, bad = offsite.copies(g.settings, x, "delete", picked, save=lambda v: setv("offsite_onedrive_refresh", v), pin=lambda v: setv("offsite_sftp_hostkey", v))
                if done: log(f"Deleted off-site copies at {name}", ", ".join(done)[:400]); flash(f"Deleted {len(done)} cop{'y' if len(done) == 1 else 'ies'} from {name}.", "ok")
                if bad or odd: flash(f"{len(bad) + len(odd)} of the ticked copies couldn't be deleted: they may have been removed already, or aren't portal backups.", "error")
            except Exception as e: flash(failed(f"Deleting copies at {name} failed", e, service=name)[0], "error")
        return redirect(url_for("admin_offsite", copies=x) + "#copies")

    # ------------------------------------------------------------------ restoring (including encrypted backups), also on a brand-new laptop
    def stage(file, passphrase):
        data = file.read()
        try: data = offsite.decrypt(data, passphrase)
        except ValueError as e: return False, str(e)
        return backup.stage_restore(DATA, data)

    @app.route("/setup/restore", methods=["POST"])
    def setup_restore():
        if not security.at_home(): abort(404)            # 38.0 (V38-B5): like /setup, only from the home network or the laptop
        if g.con.execute("SELECT 1 FROM users WHERE NOT (COALESCE(auto_created, '') = 'default' AND default_account = 1) LIMIT 1").fetchone(): abort(403)   # only on a new portal
        up = request.files.get("file")
        if not up or not up.filename: flash("Choose a backup file.", "error"); return redirect(url_for("setup"))
        ok, msg = stage(up, request.form.get("passphrase", ""))
        if not ok: flash(msg, "error"); return redirect(url_for("setup"))
        audit_event("system", "Restoring a backup on a new install", up.filename[:80], user="(setup)")
        if h["restart_soon"](): return render_template("restarting.html", new_url=url_for("login", _external=True))
        return render_template("message.html", title="Backup ready to restore", text="Close the portal window and start it again: your accounts, questions and progress will be back.")

    @app.route("/admin/restore-file", methods=["POST"])
    @login_required("admin")
    def admin_restore_file():
        up = request.files.get("file")
        if not up or not up.filename: flash("Choose a backup file.", "error"); return redirect(url_for("parent_backups"))
        ok, msg = stage(up, request.form.get("passphrase", ""))
        if not ok: flash(msg, "error"); return redirect(url_for("parent_backups"))
        log("Restoring a backup", up.filename[:80])
        if h["restart_soon"](): return render_template("restarting.html", new_url=url_for("login", _external=True))
        flash(msg + " Close the portal window and start it again to finish restoring.", "ok"); return redirect(url_for("parent_backups"))
