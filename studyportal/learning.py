"""Helping children learn, not just score: spaced review of mistakes, a topic mastery map, confident-but-wrong answers,
encouragement without streak pressure, gentle signals for parents, the weekly two-minute summary, exam command words,
flashcards and a revision planner. Everything here is worked out from the answers already in the database."""
import datetime, json, re

INTERVALS = [1, 3, 7, 21]          # days until a missed question comes back: after a mistake, then after each right answer in a row
MASTERED_AFTER = 4                 # right this many times in a row since the last mistake: no longer reviewed
GREEN, AMBER = 75, 50              # topic mastery: green at 75% or more, amber from 50%, red below


def _d(ts):
    try: return datetime.date.fromisoformat(str(ts)[:10])
    except (ValueError, TypeError): return None


def _marked(con, sid):
    """Every marked answer by this child, oldest first, mapped back to the question in the bank."""
    return con.execute(
        "SELECT COALESCE(q.source_qid, q.id) AS qid, r.marks AS got, q.marks AS max, r.confidence, r.time_spent, q.qtype, "
        "COALESCE(t.evaluated_at, t.submitted_at, t.started_at) AS at, t.id AS attempt_id, q.id AS shown_qid "
        "FROM responses r JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id "
        "WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL AND q.marks > 0 ORDER BY at, t.id", (sid,)).fetchall()


# ------------------------------------------------------------------ spaced review of mistakes
def review_state(con, sid):
    """For every question the child has ever lost marks on: how many right answers in a row since, when it was last seen, when it's due."""
    st = {}
    for r in _marked(con, sid):
        full = (r["got"] or 0) >= (r["max"] or 0); day = _d(r["at"])
        s = st.get(r["qid"])
        if s is None:
            if full: continue                                  # only questions that were once got wrong are reviewed
            s = st[r["qid"]] = {"level": 0, "last": day}
        else:
            s["level"] = s["level"] + 1 if full else 0; s["last"] = day
    for s in st.values():
        s["mastered"] = s["level"] >= MASTERED_AFTER
        s["due"] = None if s["mastered"] or not s["last"] else s["last"] + datetime.timedelta(days=INTERVALS[min(s["level"], len(INTERVALS) - 1)])
    return st


def due_today(con, sid, today, limit=12):
    """Questions due for review today (or overdue), the longest-waiting first; only questions still in the question bank."""
    st = review_state(con, sid)
    live = {r[0] for r in con.execute("SELECT q.id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.generated = 0 AND x.active = 1")}
    due = sorted((s["due"], q) for q, s in st.items() if s["due"] and s["due"] <= today and q in live)
    return [q for _d_, q in due][:limit]


def review_counts(con, sid, today):
    st = review_state(con, sid)
    return {"due": sum(1 for s in st.values() if s["due"] and s["due"] <= today), "waiting": sum(1 for s in st.values() if s["due"] and s["due"] > today),
            "mastered": sum(1 for s in st.values() if s["mastered"])}


# ------------------------------------------------------------------ topic mastery
def _strip(n): return re.sub(r"^\d+\.\s*", "", n or "").strip().lower()


def mastery(con, sid, years=None):
    """Each subject's topics, green / amber / red / not tried, from the child's last 30 marked answers in that topic."""
    subs = con.execute("SELECT id, name, year FROM subjects WHERE active = 1 AND name != 'Mixed subjects'" + (f" AND year IN ({','.join('?' * len(years))})" if years else "") + " ORDER BY year, name",
                       tuple(years or ())).fetchall()
    NOT_TOPICS = re.compile(r"^(\d+\.\s*)?(practice tests?|mixed topics|targeted practice\b.*)$", re.I)       # groupings in the question bank, not topics to master
    topics = {s["id"]: [t for t in con.execute("SELECT id, name FROM topics WHERE subject_id = ? AND active = 1 ORDER BY pos, name", (s["id"],)).fetchall() if not NOT_TOPICS.match(t["name"].strip())] for s in subs}
    by_name = {(sid_, _strip(t["name"])): t["id"] for sid_, ts in topics.items() for t in ts}
    real = {t["id"] for ts in topics.values() for t in ts}
    rows = con.execute(
        "SELECT r.marks AS got, q.marks AS max, ox.topic_id, oq.section, ox.subject_id FROM responses r JOIN questions q ON q.id = r.question_id "
        "JOIN questions oq ON oq.id = COALESCE(q.source_qid, q.id) JOIN assessments ox ON ox.id = oq.assessment_id JOIN attempts t ON t.id = r.attempt_id "
        "WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL AND q.marks > 0 ORDER BY COALESCE(t.evaluated_at, t.submitted_at)", (sid,)).fetchall()
    per = {}
    for r in rows:
        tid = by_name.get((r["subject_id"], _strip(r["section"]))) or (r["topic_id"] if r["topic_id"] in real else None)   # the question's own section first
        if tid: per.setdefault(tid, []).append((r["got"] or 0, r["max"] or 0))
    out = []
    for s in subs:
        ts = []
        for t in topics[s["id"]]:
            got = per.get(t["id"], [])[-30:]
            mx = sum(m for _g, m in got); pct = round(100.0 * sum(g_ for g_, _m in got) / mx) if mx else None
            level = "none" if pct is None or mx < 3 else "green" if pct >= GREEN else "amber" if pct >= AMBER else "red"
            ts.append({"id": t["id"], "name": t["name"], "pct": pct, "n": len(got), "level": level, "subject_id": s["id"], "subject": s["name"]})
        if ts: out.append({"subject": s["name"], "subject_id": s["id"], "year": s["year"], "topics": ts})
    return out


def weak_topics(con, sid, years=None, n=3):
    flat = [t for s in mastery(con, sid, years) for t in s["topics"]]
    return sorted([t for t in flat if t["level"] in ("red", "amber")], key=lambda t: (t["level"] != "red", t["pct"] or 0))[:n]


def strong_topics(con, sid, years=None, n=3):
    flat = [t for s in mastery(con, sid, years) for t in s["topics"]]
    return sorted([t for t in flat if t["level"] == "green"], key=lambda t: -(t["pct"] or 0))[:n]


# ------------------------------------------------------------------ confidence
CONFIDENCE = (("sure", "Sure"), ("unsure", "Not sure"), ("guess", "Guess"))


def confident_wrong(con, sid, limit=8):
    """Answers the child was sure of but lost marks on: the misunderstandings most worth fixing."""
    return con.execute(
        "SELECT q.qno, q.text, q.marks AS max, r.marks AS got, x.code, s.name AS subject, t.id AS attempt_id FROM responses r JOIN questions q ON q.id = r.question_id "
        "JOIN attempts t ON t.id = r.attempt_id JOIN assessments x ON x.id = t.assessment_id JOIN subjects s ON s.id = x.subject_id "
        "WHERE t.student_id = ? AND t.status = 'evaluated' AND r.confidence = 'sure' AND r.marks IS NOT NULL AND r.marks < q.marks ORDER BY t.evaluated_at DESC LIMIT ?", (sid, limit)).fetchall()


# ------------------------------------------------------------------ targeted practice on the child's own weak questions (38.0, V38 R7, D38-60/61)
TARGETED = re.compile(r"^(\d+\.\s*)?targeted practice\b", re.I)       # a question-bank topic such as "9. Targeted practice: your weak areas"


def is_targeted(name):
    return bool(TARGETED.match((name or "").strip()))


def latest_results(con, sid):
    """{original question id: (marks got, marks max, confidence, attempt id)} from the child's newest marked answer to each question
    (a copy in a generated test counts for its original in the bank)."""
    last = {}
    for r in con.execute("SELECT COALESCE(q.source_qid, q.id) AS src, r.marks AS got, q.marks AS mx, r.confidence, t.id AS tid FROM responses r "
                         "JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id "
                         "WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL AND q.marks > 0 "
                         "ORDER BY COALESCE(t.evaluated_at, t.submitted_at, t.started_at), t.id", (sid,)):
        last[r["src"]] = (r["got"] or 0, r["mx"] or 0, r["confidence"], r["tid"])
    return last


def weak_questions(con, sid, subject_id, latest=None):
    """The child's weak questions in one subject, most worth practising first: every question (its original in the bank, still in use)
    whose newest marked answer lost marks, or was right but not marked 'Sure'. Order: share of the marks lost, then a confident wrong
    answer first, then the most recent. As the child answers them fully and surely they drop out; new losses come in."""
    latest = latest_results(con, sid) if latest is None else latest
    keep = {k: v for k, v in latest.items() if v[1] and (v[0] < v[1] or (v[2] and v[2] != "sure"))}
    if not keep: return []
    rows, ids = [], list(keep)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        rows += con.execute(f"SELECT q.id, q.marks, q.qtype FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE q.id IN ({','.join('?' * len(part))}) "
                            "AND x.subject_id = ? AND x.generated = 0 AND x.active = 1 AND q.marks > 0", (*part, subject_id)).fetchall()
    out = []
    for q in rows:
        got, mx, conf, tid = keep[q["id"]]
        out.append({"id": q["id"], "marks": q["marks"], "qtype": q["qtype"], "got": got, "max": mx, "confidence": conf, "lost": got < mx,
                    "_key": (-(mx - got) / mx, 0 if (got < mx and conf == "sure") else 1, -tid)})
    out.sort(key=lambda w: w["_key"])
    for w in out: w.pop("_key")
    return out


def targeted_topics(con, years=None, subject_id=None):
    """The question bank's 'Targeted practice ...' topics (one per subject at most is expected), for the child's years."""
    rows = con.execute("SELECT tp.id, tp.name, tp.subject_id, s.name AS subject, s.year FROM topics tp JOIN subjects s ON s.id = tp.subject_id WHERE tp.active = 1 AND s.active = 1"
                       + (f" AND s.year IN ({','.join('?' * len(years))})" if years else "") + (" AND s.id = ?" if subject_id else "") + " ORDER BY s.year, s.name, tp.pos",
                       (*(years or ()), *((subject_id,) if subject_id else ()))).fetchall()
    return [r for r in rows if is_targeted(r["name"])]


CONFIDENCE_SOURCE = None          # set by routes_v38: the portal's own confidence choices (CONFIDENCE stays the default list)


def calibration(con, sid):
    """How often each confidence level turned out right (full marks)."""
    out = {}
    for c, _l in (CONFIDENCE_SOURCE() if CONFIDENCE_SOURCE else CONFIDENCE):
        r = con.execute("SELECT COUNT(*), SUM(CASE WHEN r.marks >= q.marks THEN 1 ELSE 0 END) FROM responses r JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id "
                        "WHERE t.student_id = ? AND t.status = 'evaluated' AND r.confidence = ? AND r.marks IS NOT NULL AND q.marks > 0", (sid, c)).fetchone()
        out[c] = {"n": r[0] or 0, "right": r[1] or 0, "pct": round(100.0 * (r[1] or 0) / r[0]) if r[0] else None}
    return out


# ------------------------------------------------------------------ encouragement (no streaks that punish a missed day)
def encouragement(con, sid, today):
    ev = con.execute("SELECT t.score, t.max_score, COALESCE(t.submitted_at, t.evaluated_at) AS at, x.subject_id, s.name AS subject FROM attempts t JOIN assessments x ON x.id = t.assessment_id "
                     "JOIN subjects s ON s.id = x.subject_id WHERE t.student_id = ? AND t.status = 'evaluated' AND t.max_score > 0 ORDER BY at", (sid,)).fetchall()
    this_m = today.strftime("%Y-%m"); last_m = (today.replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")
    def avg(m):
        xs = [100.0 * r["score"] / r["max_score"] for r in ev if (r["at"] or "")[:7] == m and r["score"] is not None]
        return round(sum(xs) / len(xs)) if xs else None
    best = {}
    for r in ev:
        if r["score"] is None: continue
        p = round(100.0 * r["score"] / r["max_score"]); best[r["subject"]] = max(best.get(r["subject"], 0), p)
    days = {str(r[0])[:10] for r in con.execute("SELECT COALESCE(submitted_at, started_at) FROM attempts WHERE student_id = ? AND COALESCE(submitted_at, started_at) >= ?",
                                                (sid, (today - datetime.timedelta(days=6)).isoformat()))}
    a1, a0 = avg(this_m), avg(last_m)
    return {"this_month": a1, "last_month": a0, "better": a1 is not None and a0 is not None and a1 > a0, "bests": best, "days_7": len(days)}


def personal_best(con, attempt):
    """True if this marked attempt is the child's best percentage so far in this subject (with at least one earlier attempt)."""
    if not attempt["max_score"] or attempt["score"] is None: return False
    me = attempt["score"] / attempt["max_score"]
    rows = con.execute("SELECT t.score, t.max_score FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE t.student_id = ? AND t.status = 'evaluated' AND t.max_score > 0 "
                       "AND t.id != ? AND x.subject_id = (SELECT subject_id FROM assessments WHERE id = ?) AND COALESCE(t.submitted_at, '') <= COALESCE(?, '9999')",
                       (attempt["student_id"], attempt["id"], attempt["assessment_id"], attempt["submitted_at"])).fetchall()
    return bool(rows) and all(me > (r["score"] or 0) / r["max_score"] for r in rows)


# ------------------------------------------------------------------ gentle signals (the child sees the same list)
def signals(con, sid, today, days=7):
    since = (today - datetime.timedelta(days=days - 1)).isoformat(); out = []
    rs = con.execute("SELECT r.answer, r.time_spent, q.qtype, q.marks FROM responses r JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id "
                     "WHERE t.student_id = ? AND t.status IN ('submitted', 'evaluated') AND COALESCE(t.submitted_at, t.started_at) >= ? AND q.marks > 0", (sid, since)).fetchall()
    written = [r for r in rs if r["qtype"] == "Text" and (r["answer"] or "").strip() and r["time_spent"]]
    quick = [r for r in written if r["time_spent"] < 8 * (r["marks"] or 1)]
    if len(written) >= 5 and len(quick) >= 0.4 * len(written):
        out.append({"kind": "rushing", "text": f"{len(quick)} of {len(written)} written answers took under 8 seconds a mark. Slowing down a little usually earns more marks."})
    if len(rs) >= 8:
        blank = [r for r in rs if not (r["answer"] or "").strip()]
        if len(blank) >= 0.25 * len(rs):
            out.append({"kind": "blanks", "text": f"{round(100 * len(blank) / len(rs))}% of questions were left blank. Even a partly right answer can earn marks."})
    late = [r for r in con.execute("SELECT COALESCE(submitted_at, started_at) AS at FROM attempts WHERE student_id = ? AND COALESCE(submitted_at, started_at) >= ?", (sid, since))
            if str(r["at"] or "")[11:16] and (str(r["at"])[11:16] >= "21:30" or str(r["at"])[11:16] < "06:00")]
    if late: out.append({"kind": "late", "text": f"{len(late)} piece{'s' if len(late) != 1 else ''} of work {'were' if len(late) != 1 else 'was'} done late at night (after 9:30 pm). Sleep helps memory more than late revision."})
    return out


# ------------------------------------------------------------------ the weekly two-minute summary for parents
def week_summary(con, student, today):
    sid = student["id"]; name = (student["name"] or "your child").split()[0]
    since = (today - datetime.timedelta(days=6)).isoformat()
    ev = con.execute("SELECT t.score, t.max_score, x.code, x.title FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE t.student_id = ? AND t.status = 'evaluated' "
                     "AND t.max_score > 0 AND COALESCE(t.evaluated_at, t.submitted_at) >= ?", (sid, since)).fetchall()
    done = con.execute("SELECT COUNT(*) FROM attempts WHERE student_id = ? AND submitted_at >= ?", (sid, since)).fetchone()[0]
    years = [r[0] for r in con.execute("SELECT DISTINCT s.year FROM subjects s WHERE s.active = 1")]
    strong, weak = strong_topics(con, sid, None, 1), weak_topics(con, sid, None, 1)
    best = max(ev, key=lambda r: (r["score"] or 0) / r["max_score"]) if ev else None
    if strong: well = f"{strong[0]['subject']}: {strong[0]['name']} is going well ({strong[0]['pct']}%)."
    elif best: well = f"Best this week: {best['code']}, {round(100 * (best['score'] or 0) / best['max_score'])}%."
    else: well = f"{name} hasn't had any work marked this week yet." if not done else f"{name} finished {done} piece{'s' if done != 1 else ''} of work this week."
    starter = None
    q = con.execute("SELECT q.text FROM responses r JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id WHERE t.student_id = ? AND t.status = 'evaluated' "
                    "AND q.qtype = 'Text' AND q.marks >= 2 AND r.marks >= q.marks AND COALESCE(t.evaluated_at, t.submitted_at) >= ? ORDER BY RANDOM() LIMIT 1", (sid, since)).fetchone()
    if q: starter = f"Ask {name} to explain this, as if teaching you: “{re.sub(r'[*_#`|]', '', q['text']).strip()[:140]}”"
    elif weak: starter = f"Ask {name} what feels tricky about {weak[0]['name']}, and what would help."
    elif strong: starter = f"Ask {name} to teach you something about {strong[0]['name']}."
    return {"name": name, "done": done, "marked": len(ev), "avg": round(sum(100.0 * (r["score"] or 0) / r["max_score"] for r in ev) / len(ev)) if ev else None,
            "well": well, "practise": weak[0] if weak else None, "starter": starter, "signals": signals(con, sid, today)}


# ------------------------------------------------------------------ exam technique: command words
COMMAND_WORDS = {
    "state": "Give a short answer: no explanation needed.", "name": "Give the word or name only.", "give": "A short answer is enough.", "identify": "Pick out or name it.",
    "list": "Give the items one after another.", "define": "Give the meaning in one clear sentence.", "describe": "Say what happens or what it's like, in order. No 'why' needed.",
    "explain": "Say what happens AND why: use 'because' or 'so'.", "compare": "Give similarities and differences, about both things.", "contrast": "Give the differences, about both things.",
    "evaluate": "Give points for and against, then your own judgement.", "suggest": "Use what you know to give a sensible idea; more than one answer can be right.",
    "calculate": "Show your working and give the unit.", "predict": "Say what you think will happen, and why.", "outline": "Give the main points briefly.",
    "justify": "Give reasons for your answer, using evidence.", "complete": "Fill in the gaps.", "label": "Add the names to the diagram.", "draw": "Draw it neatly, with labels.",
    "plot": "Mark the points accurately on the graph.", "sketch": "A simple drawing showing the main features.", "determine": "Work it out from the information given.",
    "estimate": "Give a sensible rough value.", "discuss": "Give several points or sides, with detail.", "write": "Write it clearly; a word or symbol equation if asked.",
}


def command_tip(text):
    words = re.findall(r"[A-Za-z]+", re.sub(r"[*_#`]|\([a-z]\)|^\s*[a-z0-9]+[.)]", " ", text or "")[:80])
    for w in words[:3]:
        if w.lower() in COMMAND_WORDS: return {"word": w.capitalize(), "tip": COMMAND_WORDS[w.lower()]}
    return None


# ------------------------------------------------------------------ flashcards from the child's own mistakes and weak topics
def flashcards(con, sid, limit=20):
    rows = con.execute(
        "SELECT q.id, q.text, q.qtype, q.options, q.answer, q.shared, MAX(r.model_answer) AS model, MIN(CASE WHEN r.marks < q.marks THEN 0 ELSE 1 END) AS ok FROM responses r "
        "JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks IS NOT NULL AND q.marks > 0 "
        "GROUP BY COALESCE(q.source_qid, q.id) ORDER BY ok, MAX(t.evaluated_at) DESC LIMIT ?", (sid, limit * 2)).fetchall()
    cards = []
    for r in rows:
        back = (r["model"] or "").strip()
        if not back and r["qtype"] == "MCQ":
            try: opts = json.loads(r["options"] or "[]")
            except ValueError: opts = []
            k = "ABCD".find((r["answer"] or "?")[:1]); back = f"{r['answer']}: {opts[k]}" if 0 <= k < len(opts) else (r["answer"] or "")
        if not back: back = (r["answer"] or "").strip()
        if back and len(r["text"] or "") < 600: cards.append({"front": r["text"], "back": back, "missed": not r["ok"]})
        if len(cards) >= limit: break
    return cards


# ------------------------------------------------------------------ revision planner
def exams(con, sid, today=None):
    rows = con.execute("SELECT e.*, s.name AS subject FROM exams e LEFT JOIN subjects s ON s.id = e.subject_id WHERE e.student_id = ? ORDER BY e.exam_date", (sid,)).fetchall()
    return [r for r in rows if not today or r["exam_date"] >= today.isoformat()]


def plan(con, sid, today, days=14, years=None):
    """Short daily sessions (20 minutes) until each exam, weak topics first and more often, topics mixed; the day before an exam is a mixed review."""
    ex = [e for e in exams(con, sid, today) if _d(e["exam_date"]) and (_d(e["exam_date"]) - today).days <= 60]
    if not ex: return []
    m = mastery(con, sid, years); sessions = []
    by_subject = {s["subject_id"]: s["topics"] for s in m}
    rank = {"red": 0, "amber": 1, "none": 2, "green": 3}
    pools = {}
    for e in ex:
        ts = [t for sid_, tl in by_subject.items() if not e["subject_id"] or sid_ == e["subject_id"] for t in tl]
        ts.sort(key=lambda t: (rank[t["level"]], t["pct"] or 0))
        pools[e["id"]] = [t for t in ts for _w in range(2 if t["level"] == "red" else 1)] or []
    turn = {e["id"]: 0 for e in ex}
    for i in range(days):
        day = today + datetime.timedelta(days=i)
        live = [e for e in ex if _d(e["exam_date"]) > day]
        if not live: break
        e = live[i % len(live)] if len(live) > 1 else live[0]
        if (_d(e["exam_date"]) - day).days == 1:
            sessions.append({"date": day, "exam": e["title"], "subject": e["subject"] or "All subjects", "subject_id": e["subject_id"], "topic": "Mixed review of everything for this exam", "topic_id": None, "minutes": 20})
            continue
        pool = pools.get(e["id"]) or []
        if not pool: continue
        t = pool[turn[e["id"]] % len(pool)]; turn[e["id"]] += 1
        sessions.append({"date": day, "exam": e["title"], "subject": t["subject"], "subject_id": t["subject_id"], "topic": t["name"], "topic_id": t["id"], "minutes": 20, "level": t["level"]})
    return sessions


# ------------------------------------------------------------------ display preferences
PREF_CHOICES = {"text": ("normal", "large", "larger"), "font": ("standard", "readable"), "theme": ("auto", "light", "dark"), "read_aloud": ("1", "0"), "digest": ("0", "1"),
                "scheme": ("portal", "classic-navy-teal", "warm-slate", "sage-parchment", "royal-indigo", "dark-study", "charcoal-espresso")}


def prefs(user):
    try: p = json.loads(user["prefs"] or "{}") if user is not None and "prefs" in user.keys() else {}
    except (ValueError, TypeError): p = {}
    out = {k: (p.get(k) if p.get(k) in v else v[0]) for k, v in PREF_CHOICES.items()}
    if user is not None and "read_aloud" not in p: out["read_aloud"] = "1" if user["role"] == "student" else "0"
    return out


def body_classes(user):
    p = prefs(user)
    return " ".join(x for x in (f"text-{p['text']}" if p["text"] != "normal" else "", "font-readable" if p["font"] == "readable" else "", f"theme-{p['theme']}",
                                "read-aloud" if p["read_aloud"] == "1" else "") if x)


# ------------------------------------------------------------------ calendar feed (iCalendar), safe against line-break and comma tricks
def ics_escape(s):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", str(s or "")).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")[:200]


def ics(events, name="Student Desk"):
    """events: dicts with uid, date (datetime.date), title, and optional note. All-day events."""
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Student Desk//EN", "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{ics_escape(name)}"]
    stamp = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    for e in events:
        d = e["date"]; out += ["BEGIN:VEVENT", f"UID:{ics_escape(e['uid'])}@studydesk", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
                               f"DTEND;VALUE=DATE:{d + datetime.timedelta(days=1):%Y%m%d}", f"SUMMARY:{ics_escape(e['title'])}"]
        if e.get("note"): out.append(f"DESCRIPTION:{ics_escape(e['note'])}")
        out.append("END:VEVENT")
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"
