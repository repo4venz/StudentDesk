"""The parent's Progress analytics: marks over time, recent scores, mastery by subject and section, a marks breakdown and a plain-English
summary, for one child, filtered by subject, topic and dates. Read-only: everything comes from the existing tables."""
import datetime, html, re

def _e(s): return html.escape(str(s), quote=True)

def _day(ts):
    try: return datetime.date.fromisoformat(str(ts)[:10])
    except ValueError: return None

def _nice(d): return f"{d:%a} {d.day} {d:%b %Y}" if d else ""

def status(pct):
    return ("On track", "good") if pct >= 75 else (("Needs practice", "mid") if pct >= 50 else ("Priority focus", "low"))


def analytics(con, sid, subject=None, topic=None, d1="", d2=""):
    d1 = d1 if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", d1 or "") else ""; d2 = d2 if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", d2 or "") else ""
    tnames = {r["id"]: (r["name"], r["subject_id"]) for r in con.execute("SELECT id, name, subject_id FROM topics")}
    tby = {}
    for i, (n, s_) in tnames.items(): tby.setdefault(s_, {})[re.sub(r"^\d+\.\s*", "", n).strip().lower()] = i
    atts = con.execute("SELECT t.id, t.score, t.max_score, COALESCE(t.evaluated_at, t.submitted_at) AS at, x.code, x.title, x.kind, x.subject_id, s.name AS subject, x.topic_id "
                       "FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
                       "WHERE t.student_id = ? AND t.status = 'evaluated' AND t.max_score > 0 ORDER BY COALESCE(t.evaluated_at, t.submitted_at), t.id", (sid,)).fetchall()
    resp = {}
    for r in con.execute("SELECT r.attempt_id, r.marks, r.answer, q.marks AS qmax, q.section, COALESCE(sx.topic_id, x.topic_id) AS topic_id, x.subject_id "
                         "FROM responses r JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id JOIN assessments x ON x.id = t.assessment_id "
                         "LEFT JOIN questions sq ON sq.id = q.source_qid LEFT JOIN assessments sx ON sx.id = sq.assessment_id "
                         "WHERE t.student_id = ? AND t.status = 'evaluated' AND q.marks > 0", (sid,)):
        tid_ = r["topic_id"] or tby.get(r["subject_id"], {}).get(re.sub(r"^\d+\.\s*", "", r["section"] or "").strip().lower())
        resp.setdefault(r["attempt_id"], []).append({"got": r["marks"] or 0, "max": r["qmax"] or 0, "answered": bool((r["answer"] or "").strip()), "topic": tid_,
                                                      "section": (tnames[tid_][0] if tid_ in tnames else (r["section"] or "General")), "subject_id": r["subject_id"]})
    points, prev = [], None
    for a in atts:
        day = _day(a["at"])
        if subject and a["subject_id"] != subject: continue
        if d1 and (not day or day.isoformat() < d1): continue
        if d2 and (not day or day.isoformat() > d2): continue
        rs = resp.get(a["id"], [])
        if topic:
            rs = [x for x in rs if x["topic"] == topic]
            if not rs: continue
            got, mx = sum(x["got"] for x in rs), sum(x["max"] for x in rs)
        else: got, mx = a["score"] or 0, a["max_score"] or 0
        if not mx: continue
        secs = {x["section"] for x in rs}
        pct = round(100 * got / mx)
        points.append({"tid": a["id"], "date": day, "when": _nice(day), "title": a["code"] + (f": {a['title']}" if a["title"] else ""), "subject": a["subject"],
                       "section": next(iter(secs)) if len(secs) == 1 else ("Mixed topics" if secs else "Whole test"), "got": got, "max": mx, "pct": pct,
                       "change": None if prev is None else pct - prev, "rs": rs, "status": status(pct)})
        prev = pct
    allr = [x for p in points for x in p["rs"]]
    def agg(key):
        d = {}
        for x in allr:
            k = key(x)
            if k is None: continue
            e = d.setdefault(k, [0.0, 0.0, 0]); e[0] += x["got"]; e[1] += x["max"]; e[2] += 1
        return d
    sname = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM subjects")}
    subj_rows = sorted(({"label": sname.get(k, "?"), "pct": round(100 * g / m), "got": g, "max": m, "n": n} for k, (g, m, n) in agg(lambda x: x["subject_id"]).items() if m), key=lambda r: (r["pct"], r["label"]))
    sec_rows = sorted(({"label": (sname.get(k[0], "") + ": " if len({x["subject_id"] for x in allr}) > 1 else "") + k[1], "pct": round(100 * g / m), "got": g, "max": m, "n": n}
                       for k, (g, m, n) in agg(lambda x: (x["subject_id"], x["section"])).items() if m), key=lambda r: (r["pct"], r["label"]))
    recent = [x for p in points[-10:] for x in p["rs"]]
    br = {"correct": sum(1 for x in recent if x["max"] and x["got"] >= x["max"]), "partial": sum(1 for x in recent if 0 < x["got"] < x["max"]),
          "incorrect": sum(1 for x in recent if x["got"] == 0 and x["answered"]), "unanswered": sum(1 for x in recent if x["got"] == 0 and not x["answered"])}
    solid = [r for r in sec_rows if r["max"] >= 3]
    summary = None
    if solid:
        weak, strong = solid[0], solid[-1]
        nxt = weak if weak["pct"] < 75 else None
        summary = {"strength": strong if strong["pct"] >= 60 and strong is not weak else None, "weakest": weak, "next": nxt}
    return {"points": points, "recent": list(reversed(points[-8:])), "subjects": subj_rows, "sections": sec_rows[:12], "breakdown": br, "summary": summary,
            "filters": {"subject": subject, "topic": topic, "from": d1, "to": d2},
            "topic_name": tnames.get(topic, ("", 0))[0] if topic else "", "subject_name": sname.get(subject, "") if subject else ""}


# ---------------------------------------------------------------- charts (themed by CSS classes; every mark can be focused and has a tooltip)
def line_chart(points, title):
    if not points: return ""
    W, H, L, R, T, B = 640, 240, 44, 18, 14, 40
    n = len(points); xs = [L + (W - L - R) * (i / (n - 1) if n > 1 else 0.5) for i in range(n)]
    y = lambda p: T + (H - T - B) * (1 - p / 100)
    out = [f'<svg class="pchart line" viewBox="0 0 {W} {H}" role="group" aria-label="{_e(title)}"><title>{_e(title)}</title>']
    for v in (0, 25, 50, 75, 100):
        out.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/><text class="axis" x="{L - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{v}%</text>')
    if n > 1: out.append('<polyline class="ln" points="' + " ".join(f"{xs[i]:.1f},{y(p['pct']):.1f}" for i, p in enumerate(points)) + '"/>')
    step = max(1, n // 4)
    for i, p in enumerate(points):
        ch = "" if p["change"] is None else (f"; {'+' if p['change'] >= 0 else ''}{p['change']} points on the previous one")
        tip = f"{p['when']} · {p['title']} · {p['subject']} · {p['section']} · {p['got']:g} / {p['max']:g} ({p['pct']}%){ch}"
        out.append(f'<circle class="pt pt-{p["status"][1]}" cx="{xs[i]:.1f}" cy="{y(p["pct"]):.1f}" r="6" tabindex="0" role="img" aria-label="{_e(tip)}" data-tip="{_e(tip)}"/>')
        if i % step == 0 or i == n - 1:
            out.append(f'<text class="axis" x="{xs[i]:.1f}" y="{H - 14}" text-anchor="{"start" if i == 0 and n > 1 else ("end" if i == n - 1 and n > 1 else "middle")}">{_e(p["date"].strftime("%d %b") if p["date"] else "")}</text>')
    out.append("</svg>")
    return "".join(out)


def hbars(rows, kind):
    out = ['<div class="hbars" role="list">']
    for r in rows:
        st = status(r["pct"])
        tip = f"{r['label']}: {r['got']:g} / {r['max']:g} marks ({r['pct']}%) from {r['n']} question{'s' if r['n'] != 1 else ''} · {st[0]}"
        out.append(f'<div class="hbar" role="listitem" tabindex="0" data-tip="{_e(tip)}" aria-label="{_e(tip)}"><span class="hbar-label">{_e(r["label"])}</span>'
                   f'<span class="hbar-track"><span class="hbar-fill band-{st[1]}" style="width: {max(2, r["pct"])}%"></span></span><span class="hbar-val">{r["pct"]}%</span></div>')
    out.append("</div>")
    return "".join(out)


def donut(br):
    total = sum(br.values())
    if not total: return ""
    labels = {"correct": "Full marks", "partial": "Part marks (careless or incomplete)", "incorrect": "No marks (answered)", "unanswered": "Not answered"}
    C = 2 * 3.14159265 * 40; off = 0.0
    out = ['<div class="donutwrap"><svg class="pchart donut" viewBox="0 0 120 120" role="group" aria-label="Marks breakdown"><title>Marks breakdown</title>',
           '<circle class="donut-bg" cx="60" cy="60" r="40"/>']
    for k in ("correct", "partial", "incorrect", "unanswered"):
        v = br[k]
        if not v: continue
        frac = v / total; tip = f"{labels[k]}: {v} answer{'s' if v != 1 else ''} ({round(100 * frac)}%)"
        out.append(f'<circle class="seg seg-{k}" cx="60" cy="60" r="40" stroke-dasharray="{C * frac:.2f} {C:.2f}" stroke-dashoffset="{-off:.2f}" transform="rotate(-90 60 60)" tabindex="0" role="img" aria-label="{_e(tip)}" data-tip="{_e(tip)}"/>')
        off += C * frac
    out.append(f'<text class="donut-num" x="60" y="64" text-anchor="middle">{total}</text></svg><ul class="donut-legend">')
    for k in ("correct", "partial", "incorrect", "unanswered"):
        out.append(f'<li><span class="sw seg-{k}"></span>{labels[k]} <strong class="num">{br[k]}</strong> <span class="muted">({round(100 * br[k] / total)}%)</span></li>')
    out.append("</ul></div>")
    return "".join(out)
