"""Version 9 pages: switching whole years, subjects and topics on or off, and undoing parents' changes."""
import json, re
from flask import g, request, session, redirect, url_for, render_template, flash, abort
from . import db, journal


def register(app, h):
    login_required, log, audit_event, J = h["login_required"], h["log"], h["audit_event"], h["journal"]

    @app.route("/parent/years", methods=["GET", "POST"])
    @login_required("content")
    def parent_years():
        if request.method == "POST":
            f = request.form; turn = 1 if f.get("turn") == "on" else 0; scope = f.get("scope"); word = "Switched on" if turn else "Switched off"
            if scope == "year":
                yr = f.get("year", ""); subs = "SELECT id FROM subjects WHERE year = ?"; args = (yr,); label = f"{word} everything in {yr}"
                where_s, where_t, where_a = "year = ?", f"subject_id IN ({subs})", f"subject_id IN ({subs})"
            elif scope == "subject":
                sid = f.get("id", type=int); s = g.con.execute("SELECT * FROM subjects WHERE id = ?", (sid,)).fetchone() or abort(404); args = (sid,)
                label = f"{word} {s['year']} {s['name']}"; where_s, where_t, where_a = "id = ?", "subject_id = ?", "subject_id = ?"
            elif scope == "topic":
                tid = f.get("id", type=int); t = g.con.execute("SELECT t.*, s.name AS sname, s.year FROM topics t JOIN subjects s ON s.id = t.subject_id WHERE t.id = ?", (tid,)).fetchone() or abort(404)
                args = (tid,); label = f"{word} {t['year']} {t['sname']}: {t['name']}"; where_s, where_t, where_a = None, "id = ?", "topic_id = ?"
            else: abort(400)
            inv = (journal.values(g.con, "subjects", "active", where_s, args) if where_s else []) + journal.values(g.con, "topics", "active", where_t, args) + journal.values(g.con, "assessments", "active", f"generated = 0 AND {where_a}", args)
            if where_s: g.con.execute(f"UPDATE subjects SET active = ? WHERE {where_s}", (turn,) + args)
            g.con.execute(f"UPDATE topics SET active = ? WHERE {where_t}", (turn,) + args)
            from . import scheduling as _sch
            keep = _sch.in_use_ids(g.con) if not turn else set()
            n = g.con.execute(f"UPDATE assessments SET active = ? WHERE generated = 0 AND {where_a}" + (f" AND id NOT IN ({','.join('?' * len(keep))})" if keep else ""), (turn,) + args + tuple(keep)).rowcount
            if keep and g.con.execute(f"SELECT COUNT(*) FROM assessments WHERE generated = 0 AND {where_a} AND id IN ({','.join('?' * len(keep))})", args + tuple(keep)).fetchone()[0]:
                flash("Tests that are scheduled, being worked on or waiting for evaluation stay visible until they're evaluated.", "error")
            J(label, inv); log(label, f"{n} tests, quizzes and sheets")
            flash(f"{label}: {n} tests, quizzes and sheets. Changed your mind? Use Undo at the top of the page.", "ok")
            return redirect(url_for("parent_years") + (f"#y-{re.sub(r'[^A-Za-z0-9]', '', f.get('year', ''))}" if scope == "year" else ""))
        years = {}
        for s in g.con.execute("SELECT s.*, (SELECT COUNT(*) FROM assessments x WHERE x.subject_id = s.id AND x.generated = 0) AS n, "
                               "(SELECT COUNT(*) FROM assessments x WHERE x.subject_id = s.id AND x.generated = 0 AND x.active = 1) AS n_on FROM subjects s ORDER BY s.year, s.name").fetchall():
            tps = g.con.execute("SELECT t.*, (SELECT COUNT(*) FROM assessments x WHERE x.topic_id = t.id AND x.generated = 0) AS n, "
                                "(SELECT COUNT(*) FROM assessments x WHERE x.topic_id = t.id AND x.generated = 0 AND x.active = 1) AS n_on FROM topics t WHERE t.subject_id = ? ORDER BY t.pos", (s["id"],)).fetchall()
            years.setdefault(s["year"], []).append({"s": s, "topics": tps})
        kids = h["kid_rows"]()
        return render_template("parent_years.html", years=years, kids=kids)

    @app.route("/undo", methods=["GET", "POST"])
    @login_required("parent")
    def undo_page():
        mine = "1 = 1" if g.user["role"] == "god" else "user_id = ?"
        args = () if g.user["role"] == "god" else (g.user["id"],)
        if request.method == "POST" and request.form.get("act") == "dismiss":
            session.pop("last_undo", None); return redirect(request.referrer or url_for("undo_page"))
        if request.method == "POST":
            jid = request.form.get("id", type=int)
            if not g.con.execute(f"SELECT 1 FROM journal WHERE id = ? AND {mine}", (jid,) + args).fetchone():
                audit_event("security", "Refused: undo of someone else's change", str(jid), 403); abort(403)
            ok, msg = journal.undo(g.con, jid); log("Undid a change" if ok else "Undo failed", msg[:150]); flash(msg, "ok" if ok else "error")
            if session.get("last_undo") == jid: session.pop("last_undo", None)
            return redirect(request.referrer or url_for("undo_page"))
        rows = g.con.execute(f"SELECT * FROM journal WHERE {mine} ORDER BY id DESC LIMIT 60", args).fetchall()
        return render_template("undo.html", rows=rows)
