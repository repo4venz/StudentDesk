"""Version 8 pages: weekly timetables. Students and parents see what to do now; only parents change and assign timetables."""
import datetime, io, json, os, re, secrets
from flask import g, request, session, redirect, url_for, render_template, flash, abort, send_file
from . import db, timetable as T, timekeeper
from .fieldrules import whole_number


def register(app, h):
    def problems_page(errs, back):
        """The timetable wasn't saved: the problems are listed on the page, and recorded in the error log."""
        app.config["RECORD"]("input", "Timetable not saved: clashes or impossible times", shown="; ".join(str(e) for e in errs[:20])[:2000], status=200,
                             technical=f"{len(errs)} problem(s):\n" + "\n".join(str(e) for e in errs[:200]))
        return render_template("timetable_problems.html", errs=errs, back=back)
    login_required, log, audit_event, caps = h["login_required"], h["log"], h["audit_event"], h["caps"]
    MEDIA = app.config["MEDIA_DIR"]; UPLOADS = app.config["PATHS"]["uploads"]

    def tt_now_for(student):
        """For the desk and overview cards: what the child should be doing now, and next."""
        link = g.con.execute("SELECT timetable_id FROM timetable_links WHERE student_id = ?", (student["id"],)).fetchone()
        if not link: return None
        when = timekeeper.now()
        if student["tz"]: when = timekeeper.convert(when, timekeeper.STATE.get("tz") or "", student["tz"])
        r = T.now_next(blocks_of(link[0]), when); r["T"] = T; return r
    app.jinja_env.globals["tt_now_for"] = tt_now_for

    def blocks_of(tid):
        return [dict(r) for r in g.con.execute("SELECT * FROM timetable_blocks WHERE timetable_id = ? ORDER BY day, start", (tid,))]

    def visible(tid):
        """A parent sees timetables they made, the built-in one, and any given to their children. God mode sees all."""
        t = g.con.execute("SELECT * FROM timetables WHERE id = ?", (tid,)).fetchone()
        if not t: abort(404)
        if g.user["role"] == "god": return t
        kids = h["kid_ids"]()
        linked = {r[0] for r in g.con.execute("SELECT student_id FROM timetable_links WHERE timetable_id = ?", (tid,))}
        if t["created_by"] == g.user["id"] or t["created_by"] is None or linked & kids: return t
        audit_event("security", "Refused: timetable belongs to another family", str(tid), 403); h["suspicious"]("forbidden", f"timetable {tid}"); abort(403)

    def child(sid):
        if sid not in h["kid_ids"]():
            audit_event("security", "Refused: child not linked to this parent", str(sid), 403); h["suspicious"]("forbidden", f"child {sid}"); abort(403)
        return g.con.execute("SELECT * FROM users WHERE id = ?", (sid,)).fetchone()

    def when_for(student):
        """Now, in the child's own time zone (or the portal's); ?at=YYYY-MM-DDTHH:MM shows another moment."""
        at = request.args.get("at", "")
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", at): return datetime.datetime.fromisoformat(at), True
        now = timekeeper.now()
        if student["tz"]: now = timekeeper.convert(now, timekeeper.STATE.get("tz") or "", student["tz"])
        return now, False

    # ------------------------------------------------------------------ viewing (students: their own; parents: their children)
    @app.route("/timetable")
    @login_required()
    def timetable_page():
        me = caps(g.user)
        if "student" in me: kid, kids = g.user, []
        elif "parent" in me:
            if request.args.get("student"): child(request.args.get("student", type=int))
            kids = h["kid_rows"]()
            if not kids: return render_template("message.html", title="No children linked yet", text="Ask the admin to link your children to your account.")
            kid = child(request.args.get("student", type=int) or kids[0]["id"])
        else: abort(403)
        link = g.con.execute("SELECT t.* FROM timetable_links l JOIN timetables t ON t.id = l.timetable_id WHERE l.student_id = ?", (kid["id"],)).fetchone()
        when, custom = when_for(kid)
        blocks = blocks_of(link["id"]) if link else []
        nn = T.now_next(blocks, when) if blocks else None
        weekdays = T.grid(blocks, [0, 1, 2, 3, 4]); weekend = T.grid(blocks, [5, 6])
        tot = {T.CATEGORIES[k][0]: f"{v // 60} h {v % 60:02d} min" if v % 60 else f"{v // 60} h" for k, v in sorted(T.totals(blocks).items(), key=lambda x: -x[1])}
        return render_template("timetable.html", kid=kid, kids=kids, tt=link, nn=nn, when=when, custom=custom, weekdays=weekdays, weekend=weekend, totals=tot,
                               T=T, is_parent="parent" in me, today=when.weekday())

    # ------------------------------------------------------------------ managing (parents only)
    @app.route("/parent/timetables", methods=["GET", "POST"])
    @login_required("parent")
    def parent_timetables():
        kids = h["kid_rows"](); kid_ids = {k["id"] for k in kids}
        if request.method == "POST":
            f = request.form; act = f.get("act")
            if act == "new":
                name = f.get("name", "").strip()[:80] or "New timetable"; src = f.get("copy", type=int)
                blocks = blocks_of(visible(src)["id"]) if src else []
                tid = g.con.execute("INSERT INTO timetables(name, created_by, created_at, updated_at) VALUES (?,?,?,?)", (name, g.user["id"], db.now(), db.now())).lastrowid
                for b in blocks: g.con.execute("INSERT INTO timetable_blocks(timetable_id, day, start, end, activity, category) VALUES (?,?,?,?,?,?)", (tid, b["day"], b["start"], b["end"], b["activity"], b["category"]))
                log("Made a timetable", name); return redirect(url_for("parent_timetable_edit", tid=tid))
            if act == "upload":
                up = request.files.get("file")
                if not up or not up.filename.lower().endswith(".xlsx"): flash("Choose an Excel (.xlsx) file.", "error"); return redirect(url_for("parent_timetables"))
                blocks, errs = T.from_excel(up.read()); errs += T.validate(blocks)
                if errs: return problems_page(errs, url_for("parent_timetables"))
                tid = g.con.execute("INSERT INTO timetables(name, created_by, created_at, updated_at) VALUES (?,?,?,?)", ((f.get("name", "").strip()[:80] or up.filename[:-5]), g.user["id"], db.now(), db.now())).lastrowid
                for b in blocks: g.con.execute("INSERT INTO timetable_blocks(timetable_id, day, start, end, activity, category) VALUES (?,?,?,?,?,?)", (tid, b["day"], b["start"], b["end"], b["activity"], b["category"]))
                log("Uploaded a timetable", f"{len(blocks)} blocks"); flash(f"Timetable uploaded: {len(blocks)} blocks, no clashes.", "ok"); return redirect(url_for("parent_timetable_edit", tid=tid))
            if act == "assign":
                sid = f.get("student", type=int); tid = f.get("timetable", type=int)
                kid = child(sid); t = visible(tid)
                errs = T.validate(blocks_of(tid))
                if errs: return problems_page(errs, url_for("parent_timetables"))
                from . import journal as _j
                prev = _j.snapshot(g.con, "timetable_links", "student_id = ?", (sid,))
                h["journal"](f"Gave {kid['name']} the timetable '{t['name']}'", [{"sql": "DELETE FROM timetable_links WHERE student_id = ?", "params": [sid]}] + prev)
                g.con.execute("INSERT INTO timetable_links(student_id, timetable_id, set_by, set_at) VALUES (?,?,?,?) ON CONFLICT(student_id) DO UPDATE SET timetable_id = excluded.timetable_id, set_by = excluded.set_by, set_at = excluded.set_at",
                              (sid, tid, g.user["id"], db.now()))
                db.notify(g.con, f"{kid['name']}'s timetable is now '{t['name']}'", "/timetable", student_id=sid, audience="parents")
                log("Gave a timetable to a child", f"{kid['username']}: {t['name']}"); flash(f"{kid['name']} now follows '{t['name']}'.", "ok")
            return redirect(url_for("parent_timetables"))
        ids = {r[0] for r in g.con.execute("SELECT id FROM timetables WHERE created_by = ? OR created_by IS NULL", (g.user["id"],))}
        ids |= {r[0] for r in g.con.execute(f"SELECT timetable_id FROM timetable_links WHERE student_id IN ({','.join(str(int(k)) for k in kid_ids) or '-1'})")}
        if g.user["role"] == "god": ids = {r[0] for r in g.con.execute("SELECT id FROM timetables")}
        tts = g.con.execute(f"SELECT t.*, (SELECT COUNT(*) FROM timetable_blocks b WHERE b.timetable_id = t.id) AS n FROM timetables t WHERE t.id IN ({','.join(str(i) for i in ids) or '-1'}) ORDER BY t.updated_at DESC").fetchall()
        links = {r["student_id"]: r["timetable_id"] for r in g.con.execute("SELECT * FROM timetable_links")}
        return render_template("parent_timetables.html", tts=tts, kids=kids, links=links)

    @app.route("/parent/timetables/<int:tid>", methods=["GET", "POST"])
    @login_required("parent")
    def parent_timetable_edit(tid):
        t = visible(tid)
        if t["created_by"] is None and g.user["role"] != "god" and request.method == "POST" and request.form.get("act") not in ("copy",):
            flash("The built-in timetable can't be changed. Make a copy first (button below), then change the copy.", "error"); return redirect(url_for("parent_timetable_edit", tid=tid))
        blocks = blocks_of(tid)
        if request.method == "POST":
            f = request.form; act = f.get("act")
            if act == "rename":
                g.con.execute("UPDATE timetables SET name = ?, updated_at = ? WHERE id = ?", (f.get("name", "").strip()[:80] or t["name"], db.now(), tid)); flash("Renamed.", "ok")
            elif act == "add":
                days = [int(d) for d in f.getlist("day") if whole_number(d) and 0 <= int(d) <= 6]
                st, en, act_ = T.parse_time(f.get("start")), T.parse_time(f.get("end")), f.get("activity", "").strip()[:60]
                cat = f.get("category") if f.get("category") in T.CATEGORIES else T.guess_category(act_)
                new = [{"day": d, "start": st, "end": en, "activity": act_, "category": cat} for d in days]
                errs = (["Tick at least one day."] if not days else []) + T.validate(blocks + new)
                if errs: return problems_page(errs, url_for("parent_timetable_edit", tid=tid))
                for b in new: g.con.execute("INSERT INTO timetable_blocks(timetable_id, day, start, end, activity, category) VALUES (?,?,?,?,?,?)", (tid, b["day"], b["start"], b["end"], b["activity"], b["category"]))
                log("Changed a timetable", f"{t['name']}: added {act_}"); flash(f"Added '{act_}' on {len(days)} day(s).", "ok")
            elif act == "delete":
                g.con.execute("DELETE FROM timetable_blocks WHERE id = ? AND timetable_id = ?", (f.get("bid", type=int), tid)); log("Changed a timetable", f"{t['name']}: removed a block"); flash("Removed.", "ok")
            elif act == "replace":
                up = request.files.get("file")
                if not up or not up.filename: flash("Choose an Excel file.", "error")
                else:
                    nb, errs = T.from_excel(up.read()); errs += T.validate(nb)
                    if errs: return problems_page(errs, url_for("parent_timetable_edit", tid=tid))
                    g.con.execute("DELETE FROM timetable_blocks WHERE timetable_id = ?", (tid,))
                    for b in nb: g.con.execute("INSERT INTO timetable_blocks(timetable_id, day, start, end, activity, category) VALUES (?,?,?,?,?,?)", (tid, b["day"], b["start"], b["end"], b["activity"], b["category"]))
                    log("Replaced a timetable from Excel", f"{t['name']}: {len(nb)} blocks"); flash(f"Replaced with {len(nb)} blocks from the Excel file. No clashes found.", "ok")
            elif act == "photo":
                up = request.files.get("photo"); data = up.read() if up else b""
                kind = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ("jpg" if data[:2] == b"\xff\xd8" else None)
                if not kind or len(data) > 15 * 1024 * 1024: flash("Choose a photo (JPEG or PNG, up to 15 MB).", "error")
                else:
                    fn = f"timetable-{secrets.token_hex(8)}.{kind}"; open(os.path.join(MEDIA, fn), "wb").write(data)
                    g.con.execute("UPDATE timetables SET image = ?, updated_at = ? WHERE id = ?", (fn, db.now(), tid)); log("Added a timetable photo", t["name"])
                    ck = h["claude_settings"]()
                    if f.get("read") and ck.get("claude_key"):
                        try:
                            nb, errs = T.from_image(ck["claude_key"], g.settings.get("claude_model") or "claude-sonnet-5-5", data, "image/png" if kind == "png" else "image/jpeg")
                            tok = secrets.token_hex(8); json.dump(nb, open(os.path.join(UPLOADS, f"tt-{tok}.json"), "w"))
                            return redirect(url_for("parent_timetable_edit", tid=tid, proposal=tok))
                        except Exception as e:
                            from . import friendly
                            why_ = friendly.why(e, "Claude") if isinstance(e, friendly.Problem) else app.config["FAILED"]("Reading a timetable photo with Claude failed", e, "Claude couldn't read the photo")[0]
                            flash(f"{why_} The photo is saved; enter the blocks below or upload an Excel file instead.", "error")
                    else: flash("Photo saved. Enter the blocks below, or upload them as Excel.", "ok")
            elif act == "accept":
                tok = f.get("proposal", "")
                fn = os.path.join(UPLOADS, f"tt-{tok}.json") if re.fullmatch(r"[0-9a-f]{16}", tok) else ""
                if not fn or not os.path.exists(fn): flash("That suggestion has expired. Read the photo again.", "error")
                else:
                    nb = json.load(open(fn)); errs = T.validate(nb)
                    if errs: return problems_page(errs, url_for("parent_timetable_edit", tid=tid))
                    g.con.execute("DELETE FROM timetable_blocks WHERE timetable_id = ?", (tid,))
                    for b in nb: g.con.execute("INSERT INTO timetable_blocks(timetable_id, day, start, end, activity, category) VALUES (?,?,?,?,?,?)", (tid, b["day"], b["start"], b["end"], b["activity"], b["category"]))
                    os.remove(fn); log("Set a timetable from a photo", f"{t['name']}: {len(nb)} blocks"); flash(f"Timetable set from the photo: {len(nb)} blocks.", "ok")
            g.con.execute("UPDATE timetables SET updated_at = ? WHERE id = ?", (db.now(), tid))
            return redirect(url_for("parent_timetable_edit", tid=tid))
        proposal = None; tok = request.args.get("proposal", "")
        if re.fullmatch(r"[0-9a-f]{16}", tok) and os.path.exists(os.path.join(UPLOADS, f"tt-{tok}.json")):
            pb = json.load(open(os.path.join(UPLOADS, f"tt-{tok}.json"))); proposal = {"tok": tok, "blocks": pb, "errs": T.validate(pb), "grid": T.grid(pb, list(range(7)))}
        return render_template("parent_timetable_edit.html", t=t, blocks=blocks, T=T, proposal=proposal, can_read=bool(h["claude_settings"]().get("claude_key")),
                               builtin=t["created_by"] is None and g.user["role"] != "god", weekdays=T.grid(blocks, [0, 1, 2, 3, 4]), weekend=T.grid(blocks, [5, 6]))

    @app.route("/parent/timetables/<int:tid>/excel")
    @login_required("parent")
    def parent_timetable_excel(tid):
        t = visible(tid)
        return send_file(io.BytesIO(T.to_excel_grid(t["name"], blocks_of(tid))), as_attachment=True, download_name=re.sub(r"[^\w-]+", "_", t["name"]) + ".xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
