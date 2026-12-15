"""Sits every built-in test, quiz, homework, activity sheet and practice test as a student, on a temporary portal.

For each one it starts the work, reads the page the student sees, checks every question (text shown, pictures present and served,
multiple-choice answer key among the options, marks), answers every question, hands it in, opens the results page, and records anything a
student would trip over. Run:  python tests/student_walkthrough.py   (writes tests/student-walkthrough.md)"""
import html, json, os, re, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
os.environ["STUDYDESK_NO_THREADS"] = "1"
import tests.run_all as R
from studyportal import db

REF = re.compile(r"\b(previous question|question above|the question before|see question \d+|in question \d+|from question \d+|in q\d+|from q\d+|part \(?[a-h]\)? above)\b", re.I)
PICTURE_WORDS = re.compile(r"\b(diagram|picture|photo|figure|drawing shows|image|numbered \d|labelled [A-H]\b|letters? [A-H]\b|shown (?:here|below|above))\b", re.I)
COLOURS = re.compile(r"\b(red|yellow|blue) (?:objective )?lens\b", re.I)


# Read by a person and judged fine: drawing tasks, general questions about scientific diagrams, the microscope's (optical) image, and text-only scenarios.
REVIEWED = {("Practice Test 1", "Q6"), ("Activity 6B", "Q4"), ("Homework 12A", "Q4"), ("Homework 12B", "Q3"), ("Homework 3B", "Q4"), ("Homework 6A", "Q4"),
            ("Practice Test 3", "Q3"), ("Practice Test 5", "Q8"), ("Practice Test 5", "Q23"), ("Mixed Subjects Test 1", "Q21")}


def norm(t): return re.sub(r"[^a-z0-9]+", " ", html.unescape(str(t or "")).lower()).strip()


def run(out_path=None, limit=None):
    R.TMP = tempfile.mkdtemp(prefix="sd-walk-"); os.environ["STUDYDESK_DATA"] = os.path.join(R.TMP, "default")
    app, d = R.new_portal("walk"); R.setup_portal(app)
    con = db.connect(os.path.join(d, "portal.db")); media = app.config["MEDIA_DIR"]
    con.execute("UPDATE users SET exam_strict = 0 WHERE username = 'student'"); con.commit()
    s = R.Client(app); s.login("student", R.PW_STUDENT)
    tests = con.execute("SELECT x.id, x.code, x.kind, x.total_marks, s.name AS subject, s.year FROM assessments x JOIN subjects s ON s.id = x.subject_id "
                        "WHERE x.active = 1 AND x.generated = 0 ORDER BY s.year, s.name, x.kind, x.code").fetchall()
    if limit: tests = tests[:limit]
    issues, done, qcount, pics = [], [], 0, 0
    for x in tests:
        qs = con.execute("SELECT * FROM questions WHERE assessment_id = ? ORDER BY pos", (x["id"],)).fetchall(); qcount += len(qs)
        where = f"{x['subject']} {x['year']} · {x['code']} ({x['kind']})"
        if abs((x["total_marks"] or 0) - sum((q["marks"] or 0) for q in qs)) > 0.001: issues.append((where, "-", "total marks don't add up"))
        r = s.post(f"/start/{x['id']}", {"csrf": s.csrf("/student"), "begin": "1"}, follow=False)
        loc = r.headers.get("Location", "")
        m = re.search(r"/attempt/(\d+)", loc)
        if not m: issues.append((where, "-", f"couldn't start ({r.status_code} {loc[:60]})")); continue
        tid = int(m.group(1)); page = s.get(f"/attempt/{tid}")
        h = page.get_data(as_text=True)
        if page.status_code != 200: issues.append((where, "-", f"test page answered {page.status_code}")); continue
        form = {"csrf": re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1), "action": "submit", "active": "300", "flags_sent": "1"}
        for q in qs:
            tag = q["qno"] or q["uid"]
            if not (q["text"] or "").strip() and not (q["shared"] or "").strip(): issues.append((where, tag, "no question text"))
            if not q["marks"] or q["marks"] <= 0: issues.append((where, tag, "no marks"))
            names = [n for n in ((q["images"] or "").split(";") + (q["answer_images"] or "").split(";") + re.findall(r"img:([^\s|;]+)", q["extra"] or "")) if n]
            for n in names:
                pics += 1
                if not os.path.exists(os.path.join(media, n)): issues.append((where, tag, f"picture {n} is missing"))
            for n in [n for n in (q["images"] or "").split(";") if n]:
                if f"/media/{n}" not in h: issues.append((where, tag, f"picture {n} isn't on the page"))
                elif s.get(f"/media/{n}").status_code != 200: issues.append((where, tag, f"picture {n} doesn't load"))
            snippet = norm(q["text"])[:40]
            if snippet and snippet not in norm(re.sub(r"<[^>]+>", " ", h)): issues.append((where, tag, "question text not shown on the page"))
            if REF.search(q["text"] or "") and not (q["shared"] or "").strip(): issues.append((where, tag, "refers to another question: " + REF.search(q["text"]).group(0)))
            if PICTURE_WORDS.search(q["text"] or "") and (x["code"], q["qno"]) not in REVIEWED and not names and "img:" not in (q["shared"] or "") and not (q["shared"] or "").strip():
                issues.append((where, tag, "mentions a picture but has none: " + PICTURE_WORDS.search(q["text"]).group(0)))
            if COLOURS.search(q["text"] or "") and "colour" not in (q["shared"] or "").lower() and not re.search(r"×\s?\d+", q["shared"] or "") and "colour and magnification" not in (q["text"] or "").lower():
                issues.append((where, tag, "uses lens colours without saying their magnification"))
            radios = re.findall(rf'name="q{q["id"]}"[^>]*value="([^"]*)"', h) + re.findall(rf'value="([^"]*)"[^>]*name="q{q["id"]}"', h)
            if (q["qtype"] or "").upper() == "MCQ":
                if not radios: issues.append((where, tag, "multiple choice with no options on the page"))
                key = norm(q["answer"]); pick = next((v for v in radios if norm(v) == key or norm(v).startswith(key + " ") or key.startswith(norm(v) + " ")), None)
                if radios and pick is None:
                    letter = re.match(r"^\(?([a-h])\)?(\s|$)", key)
                    pick = next((v for v in radios if letter and norm(v).startswith(letter.group(1) + " ")), None) or (radios[0] if letter else None)
                    if pick is None: issues.append((where, tag, f"answer key '{q['answer'][:40]}' isn't one of the options"))
                form[f"q{q['id']}"] = html.unescape(pick or (radios[0] if radios else ""))
            else:
                tbl = re.findall(rf'name="(t{q["id"]}_[^"]+)"', h)
                for n in tbl: form[n] = "answer"
                if f'name="q{q["id"]}"' in h or not tbl: form[f"q{q['id']}"] = (q["answer"] or "My answer").split("\n")[0][:300]
            form[f"c{q['id']}"] = "sure"
        r = s.post(f"/attempt/{tid}/save", form, follow=False)
        st = con.execute("SELECT status, score FROM attempts WHERE id = ?", (tid,)).fetchone()
        if r.status_code >= 400 or st["status"] not in ("submitted", "evaluated"): issues.append((where, "-", f"couldn't hand in ({r.status_code}, {st['status']})")); continue
        saved = con.execute("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND COALESCE(answer, '') != ''", (tid,)).fetchone()[0]
        if saved < len(qs): issues.append((where, "-", f"only {saved} of {len(qs)} answers were saved"))
        sm = s.get(f"/attempt/{tid}/summary")
        if sm.status_code != 200: issues.append((where, "-", f"results page answered {sm.status_code}"))
        done.append((where, len(qs), st["status"], st["score"]))
        con.execute("UPDATE attempts SET status = 'evaluated', score = 0, evaluated_at = submitted_at WHERE id = ? AND status = 'submitted'", (tid,)); con.commit()   # a parent marks it, so the next can start
    lines = ["# Student walkthrough", "", f"Sat {len(done)} of {len(tests)} pieces of work as a student ({qcount} questions, {pics} picture references).", "",
             f"Issues found: {len(issues)}", ""]
    if issues:
        lines += ["| Work | Question | What a student would meet |", "|---|---|---|"] + [f"| {w} | {q} | {t} |" for w, q, t in issues]
    lines += ["", "## Work handed in", "", "| Work | Questions | Status after hand-in |", "|---|---|---|"] + [f"| {w} | {n} | {st} |" for w, n, st, _ in done]
    if out_path: open(out_path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    return done, tests, issues, qcount


if __name__ == "__main__":
    guard = R.NoInternet()      # nothing may leave this laptop while it runs (V37-11)
    t0 = time.time(); done, tests, issues, n = run(os.path.join(HERE, "student-walkthrough.md"))
    guard.restore(); print("Refused while it ran (no internet): " + (", ".join(guard.tried) or "nothing tried to leave this laptop"))
    print(f"Sat {len(done)} of {len(tests)} ({n} questions) in {time.time() - t0:.0f}s; {len(issues)} issue(s)")
    for i in issues[:60]: print("  ", " | ".join(map(str, i)))
