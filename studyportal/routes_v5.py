"""Version 5 pages: surprise tests, help (with Ask Claude), sign-in code services and each person's code settings."""
import json, random, re, secrets, time
from flask import g, request, session, redirect, url_for, render_template, flash, abort, jsonify
from . import db, security, otp, help_content, evaluator, timekeeper
from .fieldrules import whole_number

SIZES = {"short": 10, "standard": 20, "long": 40, "very_long": 60}                 # 38.0 R5 (D38-47): Very long, and Custom beside them
SIZE_LABELS = {"short": "Short", "standard": "Standard", "long": "Long", "very_long": "Very long"}
CUSTOM_MAX, TIMER_MAX = 200, 300


def timer_words(m):
    """The timer in words, the same in the summary, the message, the notification and the email (V38-B13)."""
    return "no time limit" if not m else f"{m} minute" + ("" if m == 1 else "s")


def register(app, h):
    login_required, log, setv, audit_event, caps = h["login_required"], h["log"], h["setv"], h["audit_event"], h["caps"]
    DBP = app.config["DB_PATH"]

    # ------------------------------------------------------------------ surprise tests (parents, for their own children)
    def topic_stats(sid):
        """Marks by topic for a child, using the topic of the original bank question when a test was built from the bank."""
        rows = g.con.execute(
            "SELECT s.name AS subject, s.year AS year, COALESCE(tp2.id, tp.id) AS tid, COALESCE(tp2.name, tp.name) AS topic, SUM(q.marks) AS mx, SUM(COALESCE(r.marks, 0)) AS got "
            "FROM attempts t JOIN responses r ON r.attempt_id = t.id JOIN questions q ON q.id = r.question_id JOIN assessments x ON x.id = q.assessment_id "
            "LEFT JOIN topics tp ON tp.id = x.topic_id LEFT JOIN questions sq ON sq.id = q.source_qid LEFT JOIN assessments sx ON sx.id = sq.assessment_id "
            "LEFT JOIN topics tp2 ON tp2.id = sx.topic_id JOIN subjects s ON s.id = COALESCE(tp2.subject_id, tp.subject_id, x.subject_id) "
            "WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL GROUP BY 1, 2, 3, 4", (sid,)).fetchall()
        return {r["tid"]: {"pct": round(100 * r["got"] / r["mx"]) if r["mx"] else None, "marks": r["mx"]} for r in rows if r["tid"]}

    def child_or_403(sid):
        if sid not in h["kid_ids"]():
            audit_event("security", "Refused: child not linked to this parent", str(sid), 403); h["suspicious"]("forbidden", f"surprise test for child {sid}"); abort(403)
        return g.con.execute("SELECT * FROM users WHERE id = ?", (sid,)).fetchone()

    def read_choice(src):
        """What the parent has chosen so far, from the form or the address, checked the same way for the summary, its preview and Set (38.0 R5)."""
        errors = {}
        tids = [int(x) for x in src.getlist("topic") if whole_number(x)]; qids = [int(x) for x in src.getlist("qid") if whole_number(x)]
        size = src.get("size") or "standard"
        if size not in SIZES and size != "custom": size = "standard"
        target = SIZES.get(size)
        if size == "custom" and not qids:                      # picked questions decide the length themselves (D38-47)
            cm = (src.get("custom_marks") or "").strip()
            if whole_number(cm) and 1 <= int(cm) <= CUSTOM_MAX: target = int(cm)
            else: errors["custom_marks"] = f"Custom length: use a whole number of marks from 1 to {CUSTOM_MAX}."
        mt = (src.get("minutes") or "").strip(); typed = None
        if mt:                                                  # V38-B14: a timer that can't be used is refused, not quietly replaced
            if whole_number(mt) and int(mt) <= TIMER_MAX: typed = int(mt)
            else: errors["minutes"] = f"Timer: use a whole number of minutes from 0 to {TIMER_MAX} (0 for no time limit), or leave it empty for your default."
        sd = (src.get("seed") or "").strip()
        seed = int(sd) if whole_number(sd) and len(sd) <= 10 else None
        return {"tids": tids, "qids": qids, "size": size, "target": target, "typed": typed, "seed": seed, "errors": errors}

    def plan(ch, year):
        """The test this choice makes: exactly what Set makes with the same choice and seed (D38-46). Marks always come from the question bank."""
        notes, rows, chosen = [], [], []
        if ch["qids"]:
            rows = g.con.execute(f"SELECT q.id, q.marks, x.subject_id, s.name AS sname, tp.name AS tname FROM questions q JOIN assessments x ON x.id = q.assessment_id "
                                 f"LEFT JOIN topics tp ON tp.id = x.topic_id LEFT JOIN subjects s ON s.id = x.subject_id "
                                 f"WHERE q.id IN ({','.join('?' * len(ch['qids']))}) AND x.generated = 0 AND s.year = ? ORDER BY q.id", ch["qids"] + [year]).fetchall()
            chosen = [r["id"] for r in rows]
            if chosen: notes.append("You picked questions, so the test has exactly those and the length you chose isn't used.")
        elif ch["tids"] and ch["target"]:
            rows = g.con.execute(f"SELECT q.id, q.marks, x.subject_id, s.name AS sname, tp.name AS tname FROM questions q JOIN assessments x ON x.id = q.assessment_id "
                                 f"JOIN topics tp ON tp.id = x.topic_id JOIN subjects s ON s.id = x.subject_id "
                                 f"WHERE x.topic_id IN ({','.join('?' * len(ch['tids']))}) AND x.generated = 0 AND x.active = 1 AND q.marks > 0 AND s.year = ? ORDER BY q.id",
                                 ch["tids"] + [year]).fetchall()
            chosen = h["pick_questions"](rows, ch["target"], rng=random.Random(ch["seed"]) if ch["seed"] is not None else None)
            have = sum(r["marks"] or 0 for r in rows)
            if not rows: notes.append("The ticked topics have no questions yet. Choose other topics.")
            elif have < ch["target"]: notes.append(f"The ticked topics only have {have:g} marks of questions, so the test is shorter than the {ch['target']} marks you chose.")
        byid = {r["id"]: r for r in rows}; used = [byid[i] for i in chosen if i in byid]
        total = sum(r["marks"] or 0 for r in used); n = len(used)
        subjects = {}
        for r in used:
            k = (r["sname"] or "").strip() or "Other subject"; subjects[k] = subjects.get(k, 0) + 1
        if ch["typed"] is not None: minutes = ch["typed"] or None          # 0: no time limit
        else: minutes = h["default_minutes"]("Surprise Test", total, n) if n else None
        return {"chosen": [r["id"] for r in used], "rows": used, "total": total, "n": n, "subjects": sorted(subjects.items()), "minutes": minutes,
                "timer": timer_words(minutes) if n else "", "notes": notes, "names": sorted({r["tname"] or "" for r in used})}

    def refill_args(f, sid, tids, qids):
        """Where to send the parent back to after a mistake, with everything they chose and typed (V38-B15). The security token is never put in an address."""
        out = {"student": sid, "topic": tids, "size": f.get("size", ""), "custom_marks": f.get("custom_marks", ""), "title": f.get("title", ""), "note": f.get("note", ""),
               "minutes": f.get("minutes", ""), "mode": f.get("mode", ""), "seed": f.get("seed", ""), "refill": "1"}
        if f.get("email"): out["email"] = "1"
        if qids: out.update(qid=qids, pick="1")
        return {k: v for k, v in out.items() if v not in ("", [], None)}

    @app.route("/parent/surprise", methods=["GET", "POST"])
    @login_required("parent")
    def parent_surprise():
        kids = h["kid_rows"]()
        if not kids: return render_template("message.html", title="No children linked yet", text="Ask the admin to link your children to your account.")
        sid = request.values.get("student", type=int) or kids[0]["id"]; kid = child_or_403(sid)
        year = kid["year"] or g.settings.get("default_year", "Year 7")
        if request.method == "POST":
            f = request.form; ch = read_choice(f)
            back = lambda: redirect(url_for("parent_surprise", _anchor="surprise", **refill_args(f, sid, ch["tids"], ch["qids"])))
            if not ch["tids"] and not ch["qids"]:
                flash("Tick at least one topic, or pick some questions.", "error"); return back()
            if ch["errors"]:
                for e in ch["errors"].values(): flash(e + " Nothing was set.", "error")
                return back()
            p = plan(ch, year); chosen, rows = p["chosen"], p["rows"]
            if not chosen: flash("No questions matched. Choose other topics.", "error"); return back()
            subs = {r["subject_id"] for r in rows}
            home = next(iter(subs)) if len(subs) == 1 else db.subject_id(g.con, "Mixed subjects", year)
            total, minutes, names = p["total"], p["minutes"], p["names"]
            title = (f.get("title", "").strip()[:60] or "Surprise test") + ": " + (", ".join(names[:3]) + ("…" if len(names) > 3 else ""))
            db.begin_write(g.con); g.con.execute("SAVEPOINT surprise")         # SD-009: the write lock first
            aid = h["make_generated"](home, title, "Surprise Test", chosen, minutes=h["system_minutes"](total, len(chosen)))
            from . import scheduling
            dup = scheduling.blocking(g.con, sid, aid, ignore=aid)
            if dup:
                g.con.execute("ROLLBACK TO surprise"); g.con.execute("RELEASE surprise")
                flash(f"{kid['name']} already has {title} {dup}, so it wasn't set again. Give it a different title or choose other topics.", "error")
                return back()
            g.con.execute("RELEASE surprise")
            g.con.execute("UPDATE assessments SET time_limit = ? WHERE id = ?", (minutes, aid))           # the timer in the summary, exactly (D38-48)
            g.con.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at, kind, created_by) VALUES (?, ?,?,?,?,?,?,?)",
                          ("exam" if request.form.get("mode") == "exam" else "practice", sid, aid, f.get("due") or None, f.get("note", "").strip()[:120], db.now(), "surprise", g.user["id"]))
            words = timer_words(minutes)                                 # V38-B13: one timer, stated the same way everywhere
            db.notify(g.con, f"Surprise test set for {kid['name']}: {total:g} marks, {words}", "/parent/surprise", student_id=sid, audience="parents")
            h["journal"](f"Set a surprise test for {kid['name']}", [{"sql": "DELETE FROM assignments WHERE assessment_id = ?", "params": [aid]}, {"sql": "DELETE FROM assessments WHERE id = ?", "params": [aid]}])
            log("Set a surprise test", f"{kid['username']}: {len(chosen)} questions, {total:g} marks, {words}")
            note_email = ""
            if f.get("email"):
                to = (kid["email"] or "").strip()
                if not to: note_email = f" {kid['name']} has no email address yet; add one on My children."
                elif not g.settings.get("smtp_host"): note_email = " Email isn't set up on this portal yet."
                else:
                    from . import mailer
                    timer_line = f"the timer is {words}" if minutes else "there's no time limit"
                    mailer.send_in_background(g.settings, to, f"Surprise test from {g.user['name']}", f"Hello {kid['name']},\n\n{g.user['name']} has set you a surprise test: {title}.\n"
                                              f"It has {total:g} marks and {timer_line}. It's on your desk now. Good luck!")
                    g.con.execute("UPDATE assignments SET emailed = 1 WHERE assessment_id = ? AND student_id = ?", (aid, sid)); note_email = f" An email is on its way to {kid['name']}."
            flash(f"Surprise test set for {kid['name']}: {len(chosen)} questions, {total:g} marks, {words}. It's on their desk now." + note_email, "ok")
            return redirect(url_for("parent_surprise", student=sid))
        stats = topic_stats(sid)
        subjects = []
        for s in g.con.execute("SELECT * FROM subjects WHERE year = ? AND name != 'Mixed subjects' ORDER BY name", (year,)):
            tps = []
            for t in g.con.execute("SELECT tp.*, (SELECT COUNT(*) FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.topic_id = tp.id AND x.generated = 0 AND x.active = 1) AS nq "
                                   "FROM topics tp WHERE tp.subject_id = ? ORDER BY tp.pos", (s["id"],)):
                if t["nq"]: tps.append({"id": t["id"], "name": t["name"], "nq": t["nq"], "pct": (stats.get(t["id"]) or {}).get("pct")})
            if tps: subjects.append({"id": s["id"], "name": s["name"], "topics": tps})
        weak = sorted([(t["pct"], s["name"], t) for s in subjects for t in s["topics"] if t["pct"] is not None and t["pct"] < 65], key=lambda x: x[0])[:6]
        untried = [(s["name"], t) for s in subjects for t in s["topics"] if t["pct"] is None][:6]
        a = request.args; refill = bool(a.get("refill") or a.get("pick"))      # the page came back with the parent's own choice (V38-B15)
        picked = [int(x) for x in a.getlist("topic") if whole_number(x)]
        ticked = picked if (picked or refill) else [t["id"] for s in subjects for t in s["topics"] if t["pct"] is not None and t["pct"] < 65]
        questions = []
        if picked and a.get("pick"):
            questions = g.con.execute(f"SELECT q.id, q.qno, q.text, q.shared, q.marks, q.qtype, x.code, tp.name AS topic FROM questions q JOIN assessments x ON x.id = q.assessment_id JOIN topics tp ON tp.id = x.topic_id "
                                      f"WHERE x.topic_id IN ({','.join('?' * len(picked))}) AND x.generated = 0 AND x.active = 1 AND q.marks > 0 ORDER BY tp.pos, x.pos, q.pos LIMIT 300", picked).fetchall()
        ch = read_choice(a); ch["tids"] = ticked
        if ch["seed"] is None: ch["seed"] = secrets.randbelow(10 ** 9)
        summary = plan(ch, year)
        fv = {k: a.get(k, "") for k in ("size", "custom_marks", "title", "note", "minutes", "mode")}
        fv["email"] = bool(a.get("email")) if refill else bool(kid["email"])
        tests = g.con.execute("SELECT a.*, COALESCE(NULLIF(x.title, ''), x.code) AS title, x.total_marks, x.time_limit, (SELECT t.id FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = a.student_id ORDER BY t.id DESC LIMIT 1) AS tid, "
                              "(SELECT t.status FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = a.student_id ORDER BY t.id DESC LIMIT 1) AS status, "
                              "(SELECT t.score FROM attempts t WHERE t.assessment_id = x.id AND t.student_id = a.student_id ORDER BY t.id DESC LIMIT 1) AS score "
                              "FROM assignments a JOIN assessments x ON x.id = a.assessment_id WHERE a.kind = 'surprise' AND a.student_id = ? ORDER BY a.id DESC LIMIT 30", (sid,)).fetchall()
        return render_template("parent_surprise.html", kids=kids, kid=kid, year=year, subjects=subjects, weak=weak, untried=untried, picked=picked, ticked=ticked, questions=questions,
                               picked_q={int(x) for x in a.getlist("qid") if whole_number(x)}, pick_asked=bool(a.get("pick")), tests=tests, sizes=SIZES, size_labels=SIZE_LABELS,
                               custom_max=CUSTOM_MAX, timer_max=TIMER_MAX, seed=ch["seed"], summary=summary, choice_errors=ch["errors"], fv=fv)

    @app.route("/parent/surprise/preview")
    @login_required("parent")
    def parent_surprise_preview():
        """The live summary (38.0 R5, D38-46): what Set would make from the choice so far, counts and names only. Reads, never writes;
        a parent's own children only, never view-only relatives (VIEWER_NO)."""
        kids = h["kid_rows"]()
        if not kids:                                     # like the page: nothing to choose from yet, said plainly
            return jsonify({"questions": 0, "marks": "0", "timer": None, "subjects": [], "errors": [], "fields": [], "picked": False,
                            "notes": ["No children linked yet. Ask the admin to link your children to your account."]})
        sid = request.args.get("student", type=int) or kids[0]["id"]; kid = child_or_403(sid)
        year = kid["year"] or g.settings.get("default_year", "Year 7")
        ch = read_choice(request.args); p = plan(ch, year)
        return jsonify({"questions": p["n"], "marks": f"{p['total']:g}", "timer": p["timer"], "subjects": [{"name": k, "count": v} for k, v in p["subjects"]],
                        "notes": p["notes"], "errors": list(ch["errors"].values()), "fields": sorted(ch["errors"]), "picked": bool(ch["qids"])})

    # ------------------------------------------------------------------ help
    @app.route("/help")
    @login_required()
    def help_page():
        q = request.args.get("q", "")
        arts = help_content.search(caps(g.user), q)
        if q: audit_event("help", "Searched help", q[:80])
        return render_template("help.html", arts=arts, q=q, groups=help_content.grouped(arts), can_ask=g.settings.get("help_claude") == "1" and bool(h["claude_settings"]().get("claude_key")))

    @app.route("/help/ask", methods=["POST"])
    @login_required()
    def help_ask():
        s = h["claude_settings"](); question = request.form.get("question", "").strip()[:600]      # the family's own key
        if s.get("help_claude") != "1" or not s.get("claude_key"): return jsonify(ok=False, answer="Asking Claude isn't switched on. An admin can turn it on under Admin > Shared email and Claude.")
        if not question: return jsonify(ok=False, answer="Type a question first.")
        used = g.con.execute("SELECT COUNT(*) FROM api_usage WHERE detail = 'help' AND substr(ts, 1, 10) = ?", (db.now()[:10],)).fetchone()[0]
        if used >= int(s.get("help_claude_daily") or 20): return jsonify(ok=False, answer="Today's limit for help questions has been reached. Try the search, or ask again tomorrow.")
        mine = caps(g.user); role = "admin" if "admin" in mine else ("parent" if "parent" in mine else "student")
        context = "\n\n".join(f"## {a['title']}\n{a['body']}" for a in help_content.for_role(mine))
        system = (f"You are the help assistant inside Student Desk, a home study portal. You are answering a {role}. "
                  + ("Use plain, friendly, non-technical words and short steps. " if role != "admin" else "The admin is technical; precise technical answers are fine. ")
                  + "Answer only questions about using this portal, based on the help articles below. If the articles don't cover it, say so and suggest asking the admin. "
                  "Never ask for or repeat passwords, codes or keys. Keep answers under 150 words.\n\nHELP ARTICLES:\n" + context)
        from . import evaluator as _ev, friendly as _fr
        fam = _ev.family_of(g.con, g.user["id"], "student" if g.user["role"] == "student" else "parent" if "parent" in mine else "admin")
        try: _ev.check_family_limit(g.con, g.settings, fam, app.config["DB_PATH"])
        except _fr.Problem as e: return jsonify(ok=False, answer=e.plain)
        g.con.execute("INSERT INTO api_usage(ts, attempt_id, ok, detail, family_id) VALUES (?, NULL, 0, 'help', ?)", (db.now(), fam)); g.con.commit()
        try:
            answer = evaluator.call_claude(s["claude_key"], s.get("claude_model") or "claude-sonnet-5-5", system, question, max_tokens=600, timeout=60, tries=2)
            audit_event("help", "Asked Claude for help", question[:120]); return jsonify(ok=True, answer=answer.strip())
        except Exception as e:
            from . import friendly
            plain = friendly.why(e, "Claude") if isinstance(e, friendly.Problem) else "Something went wrong reaching Claude."
            app.config["RECORD"]("operation", "Ask Claude couldn't answer", shown="Claude couldn't answer just now. " + ("Try the search instead." if role != "admin" else plain + " Try the search instead."),
                                 technical=friendly.details(e), area="ASK-CLAUDE")
            return jsonify(ok=False, answer="Claude couldn't answer just now. " + ("Try the search instead." if role != "admin" else plain + " Try the search instead."))

    # ------------------------------------------------------------------ sign-in code services (admin) and each person's choice (everyone)
    @app.route("/admin/otp", methods=["GET", "POST"])
    @login_required("admin")
    def admin_otp():
        if request.method == "POST":
            f = request.form
            setv("otp_channels", ",".join(c for c in ("telegram", "ntfy", "textbelt") if f.get(f"ch_{c}")))
            if f.get("telegram_bot_token"): setv("telegram_bot_token", f["telegram_bot_token"].strip())
            if f.get("clear_telegram"): setv("telegram_bot_token", "")
            srv = f.get("ntfy_server", "").strip() or "https://ntfy.sh"
            if not srv.startswith("https://"): flash("The ntfy server address should start with https://", "error")
            else: setv("ntfy_server", srv.rstrip("/"))
            if f.get("textbelt_key"): setv("textbelt_key", f["textbelt_key"].strip())
            audit_event("settings", "Changed sign-in code services", g.settings.get("otp_channels", ""))
            flash("Sign-in code services saved.", "ok"); return redirect(url_for("admin_otp"))
        return render_template("admin_otp.html", channels=otp.CHANNELS, on=set(otp.enabled(g.settings)))

    @app.route("/account/codes", methods=["POST"])
    @login_required()
    def account_codes():
        if g.user["role"] == "god": abort(403)
        f = request.form; act = f.get("act")
        if act == "start":
            ch = f.get("channel", ""); target = f.get("target", "").strip()
            if ch == "ntfy" and not target: target = otp.new_topic()
            if ch not in otp.enabled(g.settings): flash("Choose one of the ways listed.", "error")
            elif not otp.valid_target(ch, target): flash("That doesn't look right. " + otp.CHANNELS[ch][2] + ".", "error")
            else:
                code = f"{secrets.randbelow(1000000):06d}"
                ok, info = otp.send(g.settings, ch, target, f"{g.settings.get('portal_name', 'Student Desk')}: your code to confirm is {code}", "Confirm your sign-in codes")
                audit_event("auth", "Sign-in code setup message " + ("sent" if ok else "failed"), f"{ch}: {info[:80]}")
                if ok:
                    session["code_check"] = {"ch": ch, "target": target, "code": security.hash_token(code), "t": time.time()}
                    flash(f"Code sent ({otp.mask(ch, target)}). Type it below to finish." + (f" In the ntfy app, subscribe to the topic {target}." if ch == "ntfy" else ""), "ok")
                else: flash(info, "error")
        elif act == "confirm":
            cc = session.get("code_check")
            if cc and time.time() - cc["t"] < 600 and secrets.compare_digest(security.hash_token(f.get("code", "").strip()), cc["code"]):
                g.con.execute("UPDATE users SET otp_channel = ?, otp_target = ? WHERE id = ?", (cc["ch"], cc["target"], g.user["id"])); session.pop("code_check", None)
                log("Turned on sign-in codes", cc["ch"]); flash("Done. At home, you'll get a sign-in code this way.", "ok")
            else: flash("That code isn't right or has expired.", "error")
        elif act == "off":
            g.con.execute("UPDATE users SET otp_channel = NULL, otp_target = NULL, sms_enabled = 0 WHERE id = ?", (g.user["id"],)); log("Turned off sign-in codes"); flash("Sign-in codes are off.", "ok")
        return redirect(url_for("account"))
