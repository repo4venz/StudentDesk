"""Version 38 pages.

R1 (grading feedback and review):
* /student/attempts: a student searches and reviews every attempt they have handed in (their own only), each opening the same results page,
  whichever way it was marked (by a parent, by Claude, from Claude's uploaded file, or automatically).
* /admin/confidence: the portal-wide confidence choices ("How sure are you?").
"""
from flask import g, request, redirect, url_for, render_template, flash, abort
from . import grading, excel_io, learning
from . import v36 as V
from .fieldrules import whole_number

PER_PAGE = 25


class _Confidence:
    """The CONFIDENCE template global: the confidence choices offered now, read from the settings at the moment a page is drawn."""
    def __iter__(self):
        return iter(grading.confidence_pairs(g.get("settings") or {}))


def register(app, h):
    login_required, log, audit_event, setv = h["login_required"], h["log"], h["audit_event"], h["setv"]
    app.jinja_env.globals.update(CONFIDENCE=_Confidence(), claude_prompt=excel_io.claude_prompt, source_label=lambda k: grading.SOURCE_LABELS.get(k or "", ""),
                                 confidence_states=lambda: grading.confidence_states(g.get("settings") or {}, include_hidden=True))
    app.jinja_env.filters["capfirst"] = lambda s: (str(s)[:1].upper() + str(s)[1:]) if s else ""
    learning.CONFIDENCE_SOURCE = lambda: [(s["key"], s["label"]) for s in grading.confidence_states(g.get("settings") or {}, include_hidden=True)]

    @app.route("/student/attempts")
    @login_required("student")
    def student_attempts():
        """Every attempt this student has handed in, newest first, with search and filters. Only their own: the query is fixed to their id."""
        f = request.args; uid = int(g.user["id"]); show = g.settings.get("show_results") == "1"
        sql = ("SELECT t.id, t.attempt_id, t.test_id, t.attempt_no, t.status, t.eval_status, t.score, t.max_score, t.submitted_at, t.started_at, t.eval_source, t.assessment_id, "
               "x.code, x.title, x.kind, s.name AS subject, "
               "(SELECT COUNT(*) FROM attempts t2 WHERE t2.student_id = t.student_id AND t2.assessment_id = t.assessment_id AND t2." + grading.HANDED_IN_SQL + ") AS tries, "
               "(SELECT COUNT(*) FROM attempts t2 WHERE t2.student_id = t.student_id AND t2.assessment_id = t.assessment_id AND t2." + grading.HANDED_IN_SQL + " AND "
               "(COALESCE(t2.submitted_at, t2.started_at) < COALESCE(t.submitted_at, t.started_at) OR (COALESCE(t2.submitted_at, t2.started_at) = COALESCE(t.submitted_at, t.started_at) AND t2.id <= t.id))) AS pos, "
               "(SELECT COUNT(*) FROM deductions d WHERE d.attempt_id = t.id AND d.superseded_at IS NULL) AS nded "
               "FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id WHERE t.student_id = ? AND t." + grading.HANDED_IN_SQL)
        args = [uid]
        q = (f.get("q") or "").strip()[:100]
        if q:
            like = "%" + V.like_escape(q) + "%"
            parts = ["x.code LIKE ? ESCAPE '\\'", "x.title LIKE ? ESCAPE '\\'", "s.name LIKE ? ESCAPE '\\'", "t.attempt_id LIKE ? ESCAPE '\\'", "t.test_id LIKE ? ESCAPE '\\'",
                     "EXISTS (SELECT 1 FROM responses r JOIN questions qq ON qq.id = r.question_id WHERE r.attempt_id = t.id AND (qq.text LIKE ? ESCAPE '\\' OR r.answer LIKE ? ESCAPE '\\'))"]
            n = 7
            if show:      # feedback and the reasons for lost marks are searched only when results are shown to students
                parts += ["(t.status = 'evaluated' AND EXISTS (SELECT 1 FROM responses r WHERE r.attempt_id = t.id AND (r.feedback LIKE ? ESCAPE '\\' OR r.model_answer LIKE ? ESCAPE '\\')))",
                          "(t.status = 'evaluated' AND EXISTS (SELECT 1 FROM deductions d WHERE d.attempt_id = t.id AND d.superseded_at IS NULL AND d.reason LIKE ? ESCAPE '\\'))"]
                n += 3
            sql += " AND (" + " OR ".join(parts) + ")"; args += [like] * n
        if whole_number(f.get("subject") or ""): sql += " AND s.id = ?"; args.append(int(f["subject"]))
        if f.get("kind"): sql += " AND x.kind = ?"; args.append(f["kind"][:40])
        if f.get("status") in ("evaluated", "submitted"): sql += " AND t.status = ?"; args.append(f["status"])
        if f.get("from"): sql += " AND substr(COALESCE(t.submitted_at, t.started_at), 1, 10) >= ?"; args.append(f["from"][:10])
        if f.get("to"): sql += " AND substr(COALESCE(t.submitted_at, t.started_at), 1, 10) <= ?"; args.append(f["to"][:10])
        rows = g.con.execute(sql + " ORDER BY COALESCE(t.submitted_at, t.started_at) DESC, t.id DESC", args).fetchall()
        try: page = max(1, int(f.get("page") or 1))
        except ValueError: page = 1
        pages = max(1, (len(rows) + PER_PAGE - 1) // PER_PAGE); page = min(page, pages)
        subjects = g.con.execute("SELECT DISTINCT s.id, s.name FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                                 "WHERE t.student_id = ? ORDER BY s.name", (uid,)).fetchall()
        kinds = [r[0] for r in g.con.execute("SELECT DISTINCT x.kind FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE t.student_id = ? ORDER BY x.kind", (uid,))]
        log("Looked at past attempts", f"{len(rows)} found" + (f" for '{q[:40]}'" if q else ""))
        return render_template("student_attempts.html", rows=rows[(page - 1) * PER_PAGE: page * PER_PAGE], total=len(rows), page=page, pages=pages, f=f, show=show,
                               subjects=subjects, kinds=kinds)

    @app.route("/admin/confidence", methods=["POST"])
    @login_required("admin")
    def admin_confidence():
        """Admins rename, add or hide the confidence choices. A choice is never deleted, so answers that used it keep their label."""
        f = request.form
        value, errors = grading.build_confidence_setting(g.settings, f.getlist("key"), f.getlist("label"), set(f.getlist("hide")))
        if errors:
            for e in errors: flash(e, "error")
        else:
            old = g.settings.get("confidence_states") or grading.DEFAULT_CONFIDENCE
            if value != old:
                setv("confidence_states", value); audit_event("settings", "Changed the confidence choices", value[:300])
                flash("Saved. Students see the new choices on their next question.", "ok")
            else: flash("Nothing had changed.", "ok")
        return redirect(url_for("admin_general") + "#confidence")
