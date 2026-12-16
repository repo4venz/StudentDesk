"""Version 35: search the question bank, and edit one question (its wording, answer, marks and pictures) safely."""
import json, os, re
from flask import g, request, redirect, url_for, render_template, flash, abort
from . import qversions, pictures, excel_io
from .fieldrules import whole_number

KINDS = ["Activity", "Homework", "Quiz", "Practice Test"]
QTYPES = [("MCQ", "Multiple choice"), ("Text", "Written answer"), ("Table", "Table"), ("Drawing", "Drawing")]


def register(app, h):
    login_required, log = h["login_required"], h["log"]

    @app.route("/parent/content/questions")
    @login_required("content")
    def question_search():
        f = request.args
        num = lambda k: (float(f.get(k)) if re.fullmatch(r"[0-9]{1,3}(\.[0-9])?", f.get(k, "") or "") else None)
        where, args = ["x.generated = 0", "x.active = 1"], []
        if f.get("year"): where.append("s.year = ?"); args.append(f["year"][:20])
        if whole_number(f.get("subject", "")): where.append("s.id = ?"); args.append(int(f["subject"]))
        if whole_number(f.get("topic", "")): where.append("x.topic_id = ?"); args.append(int(f["topic"]))
        if f.get("section"): where.append("q.section LIKE ?"); args.append(f"%{f['section'][:60]}%")
        if f.get("kind") in KINDS: where.append("x.kind = ?"); args.append(f["kind"])
        if f.get("qtype") in dict(QTYPES): where.append("q.qtype = ?"); args.append(f["qtype"])
        if num("marks_min") is not None: where.append("q.marks >= ?"); args.append(num("marks_min"))
        if num("marks_max") is not None: where.append("q.marks <= ?"); args.append(num("marks_max"))
        if f.get("pics") == "with": where.append("(COALESCE(q.images, '') != '' OR COALESCE(q.answer_images, '') != '' OR q.extra LIKE '%img:%')")
        if f.get("pics") == "without": where.append("COALESCE(q.images, '') = '' AND COALESCE(q.answer_images, '') = '' AND COALESCE(q.extra, '') NOT LIKE '%img:%'")
        if f.get("test"): where.append("x.code LIKE ?"); args.append(f"%{f['test'][:40]}%")
        if f.get("q"):
            for w in f["q"].split()[:6]: where.append("(q.text LIKE ? OR q.shared LIKE ? OR q.answer LIKE ? OR q.uid LIKE ?)"); args += [f"%{w[:40]}%"] * 4
        page = max(1, f.get("page", 1, type=int) or 1)
        base = (" FROM questions q JOIN assessments x ON x.id = q.assessment_id JOIN subjects s ON s.id = x.subject_id LEFT JOIN topics t ON t.id = x.topic_id WHERE " + " AND ".join(where))
        total = g.con.execute("SELECT COUNT(*)" + base, args).fetchone()[0]
        rows = g.con.execute("SELECT q.id, q.uid, q.qno, q.section, q.qtype, q.marks, q.text, q.images, q.answer_images, x.id AS aid, x.code, x.kind, s.name AS subject, s.year, t.name AS topic"
                             + base + " ORDER BY s.year, s.name, x.code, q.pos LIMIT 50 OFFSET ?", (*args, (page - 1) * 50)).fetchall()
        subjects = g.con.execute("SELECT id, name, year FROM subjects ORDER BY year, name").fetchall()
        topics = g.con.execute("SELECT t.id, t.name, s.name AS subject FROM topics t JOIN subjects s ON s.id = t.subject_id ORDER BY s.name, t.pos").fetchall()
        years = [r[0] for r in g.con.execute("SELECT DISTINCT year FROM subjects ORDER BY year")]
        return render_template("question_search.html", rows=rows, total=total, page=page, f=f, subjects=subjects, topics=topics, years=years, kinds=KINDS, qtypes=QTYPES)

    def save_pictures(files):
        """Checks and stores uploaded pictures; returns (stored names, their sizes, problems)."""
        names, dims, problems = [], {}, []
        for im in files:
            if not im or not im.filename: continue
            blob = im.read(); why = pictures.check(im.filename, blob)
            if why: problems.append(f"{os.path.basename(im.filename)[:80]}: {why}"); continue
            fn = excel_io._media_name(blob, os.path.splitext(im.filename)[1].lower())
            with open(os.path.join(app.config["MEDIA_DIR"], fn), "wb") as fh: fh.write(blob)
            names.append(fn); dims[fn] = excel_io.image_size(blob)
        return names, dims, problems

    @app.route("/parent/content/questions/<int:qid>/edit", methods=["GET", "POST"])
    @login_required("content")
    def question_edit(qid):
        q = g.con.execute("SELECT q.*, x.code, x.kind, x.generated, s.name AS subject, s.year FROM questions q JOIN assessments x ON x.id = q.assessment_id JOIN subjects s ON s.id = x.subject_id WHERE q.id = ?", (qid,)).fetchone()
        if not q: abort(404)
        if request.method == "POST":
            fm = request.form; problems = []
            text = (fm.get("text") or "").strip()
            if not text: problems.append("The question can't be empty.")
            try:
                marks = float(fm.get("marks", ""))
                if not (0 < marks <= 100): raise ValueError
            except ValueError: problems.append("Marks must be a number from 0.5 to 100."); marks = q["marks"]
            opts = [(fm.get(f"opt{k}") or "").strip() for k in "ABCD"]; answer = (fm.get("answer") or "").strip()
            if q["qtype"] == "MCQ":
                if len([o for o in opts if o]) < 2: problems.append("A multiple-choice question needs at least two options.")
                if answer[:1].upper() not in "ABCD" or not answer or not opts["ABCD".index(answer[:1].upper())]: problems.append("For multiple choice, the answer must be the letter of one of the options (A to D).")
            elif not answer: problems.append("Give the answer or mark scheme, so the work can be evaluated.")
            imgs = [i for i in (q["images"] or "").split(";") if i.strip() and i not in fm.getlist("remove_img")]
            aimgs = [i for i in (q["answer_images"] or "").split(";") if i.strip() and i not in fm.getlist("remove_aimg")]
            n1, d1, p1 = save_pictures(request.files.getlist("add_images")); n2, d2, p2 = save_pictures(request.files.getlist("add_answer_images"))
            problems += [f"Picture not used: {p}" for p in p1 + p2]
            if problems:
                for p in problems: flash(p, "error")
                flash("Nothing was saved. Fix the points above and save again.", "error"); return redirect(url_for("question_edit", qid=qid))
            dims = json.loads(q["img_dims"] or "{}"); dims.update(d1); dims.update(d2)
            changes = {"text": text, "shared": (fm.get("shared") or "").strip(), "answer": answer, "marks": marks, "section": (fm.get("section") or q["section"] or "").strip()[:80],
                       "images": ";".join(imgs + n1), "answer_images": ";".join(aimgs + n2), "img_dims": json.dumps(dims)}
            if q["qtype"] == "MCQ": changes["options"] = [o for o in opts if o]
            try: new_aid, new_qid, how = qversions.edit(g.con, qid, changes)
            except qversions.InUse as busy_err:
                reason = busy_err.args[0] if busy_err.args else "it's in use"
                flash(f"{q['code']} can't be changed right now: {reason}. Tests stay exactly as they are while they're scheduled, being worked on or waiting for evaluation. "
                      "Edit it again once that work has been evaluated.", "error"); return redirect(url_for("question_edit", qid=qid))
            log("Edited a question", f"{q['code']} {q['qno']} ({how})")
            flash({"in place": "Saved. Nobody has taken this test yet, so it was changed straight away.",
                   "new version": f"Saved as a new version of {q['code']}. Past attempts keep the wording they answered; new work uses the new wording.",
                   "unchanged": "Nothing changed."}[how], "ok")
            return redirect(url_for("question_edit", qid=new_qid or qid))
        from . import scheduling
        return render_template("question_edit.html", q=q, opts=json.loads(q["options"] or "[]"), busy=scheduling.in_use(g.con, q["assessment_id"]),
                               attempted=bool(g.con.execute("SELECT 1 FROM attempts WHERE assessment_id = ? LIMIT 1", (q["assessment_id"],)).fetchone()))
