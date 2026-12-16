"""38.0 R5: surprise tests (Very long and Custom lengths, the exact live summary, one stated timer, a checked timer, a page that keeps
what was typed) and the Overview's two charts. Decisions D38-46 to D38-50; defects V38-B13, B14 and B15."""
import re
import pytest
from tests.conftest import csrf_of, text
from studyportal import db


def year_topics(portal, n=2):
    """Topics of the child's year that have bank questions, from different subjects where possible."""
    year = portal.one("SELECT year FROM users WHERE id = ?", (portal.ids["student"],))[0] or "Year 7"
    rows = portal.q("SELECT tp.id, s.name FROM topics tp JOIN subjects s ON s.id = tp.subject_id WHERE s.year = ? AND s.name != 'Mixed subjects' AND EXISTS "
                    "(SELECT 1 FROM assessments x JOIN questions q ON q.assessment_id = x.id WHERE x.topic_id = tp.id AND x.generated = 0 AND x.active = 1 AND q.marks > 0) ORDER BY s.name, tp.id", (year,))
    out, seen = [], set()
    for tid, sname in rows:
        if sname not in seen: out.append(tid); seen.add(sname)
        if len(out) == n: break
    return out or [rows[0][0]]


def latest_surprise(portal):
    return portal.one("SELECT * FROM assessments WHERE kind = 'Surprise Test' ORDER BY id DESC LIMIT 1")


def count_surprises(portal): return portal.one("SELECT COUNT(*) FROM assessments WHERE kind = 'Surprise Test'")[0]


def set_test(c, kid, **form):
    data = {"csrf": csrf_of(c, f"/parent/surprise?student={kid}"), "student": kid}; data.update(form)
    return c.post("/parent/surprise", data, follow=False)


# ============================================================================================== 5.1: lengths
def test_lengths_offer_very_long_and_a_checked_custom_box(portal, clients):
    h = text(clients["parent"].get(f"/parent/surprise?student={portal.ids['student']}"))
    for k in ("short", "standard", "long", "very_long", "custom"): assert f'name="size" value="{k}"' in h
    assert "Very long (about 60 marks)" in h and "Very_Long" not in h and "Short (about 10 marks)" in h
    assert re.search(r'type="number" name="custom_marks" id="custom_marks" min="1" max="200" step="1"', h)
    assert re.search(r'type="number" name="minutes" id="minutes" min="0" max="300" step="1"', h)
    assert "about a minute per mark" not in h                       # the stale promise is gone (the timer is the parent's default)


def test_very_long_aims_for_60_marks_from_the_question_bank(portal, clients):
    kid = portal.ids["student"]; tids = year_topics(portal, 3)
    set_test(clients["parent"], kid, topic=[str(t) for t in tids], size="very_long", marks="999")
    x = latest_surprise(portal)
    bank = portal.one("SELECT SUM(sq.marks) FROM questions q JOIN questions sq ON sq.id = q.source_qid WHERE q.assessment_id = ?", (x["id"],))[0]
    have = portal.one(f"SELECT SUM(q.marks) FROM questions q JOIN assessments a ON a.id = q.assessment_id WHERE a.topic_id IN ({','.join('?' * len(tids))}) AND a.generated = 0 AND a.active = 1 AND q.marks > 0", tids)[0]
    assert x["total_marks"] == bank and x["total_marks"] != 999                  # marks come from the bank, never from the form
    assert x["total_marks"] >= min(60, have)                                      # it reaches the target, or uses all there is


def test_custom_marks_are_a_target_and_the_bank_marks_are_kept(portal, clients):
    kid = portal.ids["student"]; tids = year_topics(portal, 2)
    set_test(clients["parent"], kid, topic=[str(t) for t in tids], size="custom", custom_marks="7")
    x = latest_surprise(portal)
    bank = portal.one("SELECT SUM(sq.marks), COUNT(*) FROM questions q JOIN questions sq ON sq.id = q.source_qid WHERE q.assessment_id = ?", (x["id"],))
    assert x["total_marks"] == bank[0] and x["total_marks"] >= 7 and bank[1] >= 1


@pytest.mark.parametrize("bad", ["0", "201", "abc", "7.5", "-3", ""])
def test_a_custom_length_that_cant_be_used_is_refused_and_nothing_is_set(portal, clients, bad):
    kid = portal.ids["student"]; tids = year_topics(portal, 1); before = count_surprises(portal); c = clients["parent"]
    r = set_test(c, kid, topic=[str(tids[0])], size="custom", custom_marks=bad, title="Friday check", minutes="25", mode="exam")
    assert r.status_code == 302 and count_surprises(portal) == before
    loc = r.headers["Location"]
    assert "csrf" not in loc and "size=custom" in loc and f"topic={tids[0]}" in loc and "title=Friday" in loc and "#surprise" in loc   # sent back with the choice kept
    h = text(c.get(loc))
    assert "Custom length: use a whole number of marks from 1 to 200." in h and "Nothing was set." in h
    assert 'value="Friday check"' in h and 'value="25"' in h and re.search(r'name="mode" value="exam"\s+checked', h) and re.search(r'name="size" value="custom"\s+checked', h)


@pytest.mark.parametrize("bad", ["301", "-1", "ten", "1.5", "99999"])
def test_b14_a_timer_that_cant_be_used_is_refused_not_quietly_replaced(portal, clients, bad):
    """V38-B14: before 38.0 a bad timer was ignored and the default used without a word."""
    kid = portal.ids["student"]; tids = year_topics(portal, 1); before = count_surprises(portal); c = clients["parent"]
    r = set_test(c, kid, topic=[str(tids[0])], size="short", minutes=bad)
    assert count_surprises(portal) == before
    h = text(c.get(r.headers["Location"]))
    assert "Timer: use a whole number of minutes from 0 to 300 (0 for no time limit), or leave it empty for your default." in h


def test_b13_the_message_notification_and_email_state_the_timer_the_test_has(portal, clients, monkeypatch):
    """V38-B13: before 38.0 they said 'a minute per mark' even when the parent's default or typed timer was different."""
    from studyportal import mailer
    sent = []; monkeypatch.setattr(mailer, "send_in_background", lambda s, to, subj, body, *a, **k: sent.append((to, subj, body)))
    kid = portal.ids["student"]; tids = year_topics(portal, 2); c = clients["parent"]
    portal.con.execute("UPDATE users SET email = 'kid@example.com' WHERE id = ?", (kid,))
    for k, v in (("timer_surprise", "40"), ("smtp_host", "smtp.example.com")): db.set_setting(portal.con, k, v, portal.db_path)
    portal.con.commit()
    h = text(c.post("/parent/surprise", {"csrf": csrf_of(c, f"/parent/surprise?student={kid}"), "student": kid, "topic": [str(t) for t in tids], "size": "short", "email": "1"}))
    x = latest_surprise(portal)
    assert x["time_limit"] == 40 and "40 minutes. It's on their desk now." in h
    note = portal.one("SELECT text FROM notifications WHERE text LIKE 'Surprise test set for%' ORDER BY id DESC LIMIT 1")[0]
    assert note.endswith("marks, 40 minutes") and sent and "the timer is 40 minutes" in sent[-1][2]
    h = text(c.post("/parent/surprise", {"csrf": csrf_of(c, f"/parent/surprise?student={kid}"), "student": kid, "topic": [str(t) for t in tids], "size": "short", "minutes": "0",
                                         "title": "No clock", "email": "1"}))
    x = latest_surprise(portal)
    assert x["time_limit"] is None and "no time limit. It's on their desk now." in h and "there's no time limit" in sent[-1][2]
    assert portal.one("SELECT text FROM notifications WHERE text LIKE 'Surprise test set for%' ORDER BY id DESC LIMIT 1")[0].endswith("no time limit")


def test_b16_the_list_of_surprise_tests_names_each_test_and_states_its_timer(portal, clients):
    """V38-B16: before 38.0 the list's Test column was always blank (a made test keeps its name in code, not title), and a test with no
    time limit would have shown 'None min'."""
    kid = portal.ids["student"]; tids = year_topics(portal, 1); c = clients["parent"]
    db.set_setting(portal.con, "timer_surprise", "40", portal.db_path); portal.con.commit()
    set_test(c, kid, topic=[str(tids[0])], size="short", title="Friday check")
    set_test(c, kid, topic=[str(tids[0])], size="short", title="No clock", minutes="0")
    rows = re.findall(r"<tr><td class=\"nowrap\">[^<]*</td><td>([^<]*)</td><td class=\"num\">[^<]*</td><td>([^<]*)</td>", text(c.get(f"/parent/surprise?student={kid}")))
    assert [(n.split(":")[0], t) for n, t in rows[:2]] == [("No clock", "no time limit"), ("Friday check", "40 min")]       # named as on the child's desk


@pytest.mark.parametrize("size,extra,target", [("very_long", {}, 60), ("custom", {"custom_marks": "150"}, 150)])
def test_very_long_and_custom_tests_go_to_excel_and_back(portal, clients, size, extra, target):
    """5.1: a 60-mark and a 150-mark custom test are stored by sqlite3 and survive the Download for Claude workbook (openpyxl) and its upload."""
    import io
    from openpyxl import load_workbook
    from studyportal import ids as IDS, timekeeper as TK
    kid = portal.ids["student"]; c = clients["parent"]; tids = year_topics(portal, 6)
    set_test(c, kid, topic=[str(t) for t in tids], size=size, **extra)
    x = latest_surprise(portal); qs = portal.q("SELECT id, marks FROM questions WHERE assessment_id = ? ORDER BY pos", (x["id"],))
    have = portal.one(f"SELECT SUM(q.marks) FROM questions q JOIN assessments a ON a.id = q.assessment_id WHERE a.topic_id IN ({','.join('?' * len(tids))}) AND a.generated = 0 AND a.active = 1 AND q.marks > 0", tids)[0]
    assert x["total_marks"] >= min(target, have) and x["total_marks"] == sum(q[1] or 0 for q in qs)
    at = TK.now().isoformat(sep=" ", timespec="seconds")
    t = portal.con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, max_score) VALUES (?,?,1,?,?,'submitted',?)",
                           (x["id"], kid, at, at, x["total_marks"])).lastrowid
    for qid, _ in qs: portal.con.execute("INSERT INTO responses(attempt_id, question_id, answer) VALUES (?,?,?)", (t, qid, "My answer"))
    IDS.ensure(portal.con, TK.now().strftime("%Y%m%d")); portal.con.commit()
    r = c.get(f"/parent/attempt/{t}/download"); assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.data)); e = wb["Evaluation"]; hd = [cell.value for cell in e[1]]
    assert e.max_row - 1 == len(qs) and sum(e.cell(i, hd.index("Max marks") + 1).value or 0 for i in range(2, e.max_row + 1)) == x["total_marks"]
    sm = wb["Summary"]; sh = [cell.value for cell in sm[1]]
    assert sm.cell(2, sh.index("Max marks") + 1).value == x["total_marks"]
    for i in range(2, e.max_row + 1): e.cell(i, hd.index("Marks awarded") + 1, value=e.cell(i, hd.index("Max marks") + 1).value)
    b = io.BytesIO(); wb.save(b); b.seek(0)
    out = text(c.post("/parent/upload-evaluation", {"csrf": csrf_of(c, "/parent/upload-evaluation"), "file": (b, "back.xlsx")}, content_type="multipart/form-data"))
    assert "Upload complete" in out, out[:2000]
    a = portal.one("SELECT status, score, max_score FROM attempts WHERE id = ?", (t,))
    assert a["status"] == "evaluated" and a["score"] == a["max_score"] == x["total_marks"]


# ============================================================================================== 5.1: the live summary is exactly what Set makes (D38-46)
def preview(c, **args):
    r = c.get("/parent/surprise/preview", query_string=args)
    assert r.status_code == 200 and r.mimetype == "application/json"
    return r.get_json()


def test_the_preview_is_exactly_the_test_that_set_makes(portal, clients):
    kid = portal.ids["student"]; tids = year_topics(portal, 2); c = clients["parent"]
    choice = {"student": kid, "topic": [str(t) for t in tids], "size": "standard", "seed": "424242"}
    d = preview(c, **choice)
    assert d == preview(c, **choice)                                      # the same choice and seed pick the same questions
    set_test(c, kid, **{k: v for k, v in choice.items() if k != "student"})
    x = latest_surprise(portal)
    n = portal.one("SELECT COUNT(*) FROM questions WHERE assessment_id = ?", (x["id"],))[0]
    by = {r[0]: r[1] for r in portal.q("SELECT s.name, COUNT(*) FROM questions q JOIN questions sq ON sq.id = q.source_qid JOIN assessments sx ON sx.id = sq.assessment_id "
                                        "JOIN subjects s ON s.id = sx.subject_id WHERE q.assessment_id = ? GROUP BY s.name", (x["id"],))}
    assert d["questions"] == n and d["marks"] == f"{x['total_marks']:g}" and {s["name"]: s["count"] for s in d["subjects"]} == by
    assert d["timer"] == (f"{x['time_limit']} minutes" if x["time_limit"] else "no time limit")


def test_the_preview_explains_nothing_chosen_picked_questions_and_short_topics(portal, clients):
    kid = portal.ids["student"]; tids = year_topics(portal, 1); c = clients["parent"]
    d = preview(c, student=kid)
    assert d["questions"] == 0 and d["marks"] == "0" and d["subjects"] == [] and d["timer"] == ""
    qids = [r[0] for r in portal.q("SELECT q.id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.topic_id = ? AND x.generated = 0 ORDER BY q.id LIMIT 2", (tids[0],))]
    d = preview(c, student=kid, qid=[str(q) for q in qids], size="custom", custom_marks="500")
    assert d["questions"] == len(qids) and d["picked"] and not d["errors"] and any("You picked questions" in n for n in d["notes"])
    d = preview(c, student=kid, topic=str(tids[0]), size="custom", custom_marks="200")
    assert any("only have" in n and "shorter than the 200 marks" in n for n in d["notes"])
    d = preview(c, student=kid, topic=str(tids[0]), size="custom", custom_marks="0", minutes="400")
    assert sorted(d["fields"]) == ["custom_marks", "minutes"] and len(d["errors"]) == 2


def test_the_preview_is_for_a_parents_own_children_only(portal, clients):
    kid = portal.ids["student"]
    for who in ("viewer", "student", "admin", "auditor"):
        assert clients[who].get("/parent/surprise/preview", query_string={"student": kid}, follow=False).status_code in (302, 403), who
    assert clients["parent2"].get("/parent/surprise/preview", query_string={"student": kid}, follow=False).status_code == 403
    assert clients["anon"].get("/parent/surprise/preview", follow=False).status_code == 302
    d = preview(clients["parent"], student=kid, topic=[str(t) for t in year_topics(portal, 2)])
    assert set(d) == {"questions", "marks", "timer", "subjects", "notes", "errors", "fields", "picked"}          # counts and names only: no question text or answers


def test_a_parent_with_no_children_yet_gets_an_empty_summary_not_an_error(portal):
    """Found by run_all's page check: the page says 'No children linked yet', so its summary does too (it was a 404)."""
    import tests.run_all as R
    R.mkuser(portal.con, portal.dir, "parent3", "New Parent", "parent", "New-Parent-2026x", "guardian"); portal.con.commit()
    c = portal.client(); c.login("parent3", "New-Parent-2026x")
    r = c.get("/parent/surprise/preview", headers={"Accept": "application/json"})
    assert r.status_code == 200 and r.get_json()["questions"] == 0 and "No children linked yet" in r.get_json()["notes"][0]
    assert "No children linked yet" in text(c.get("/parent/surprise"))


def test_the_summary_is_drawn_by_the_server_too(portal, clients):
    kid = portal.ids["student"]; tids = year_topics(portal, 2); c = clients["parent"]
    h = text(c.get("/parent/surprise", query_string={"student": kid, "topic": [str(t) for t in tids], "size": "long", "seed": "77", "refill": "1"}))
    d = preview(c, student=kid, topic=[str(t) for t in tids], size="long", seed="77")
    assert "4. Check before setting" in h and f'data-sum="questions">{d["questions"]}<' in h and f'data-sum="marks">{d["marks"]}<' in h
    for s in d["subjects"]: assert s["name"] in h.split("4. Check before setting")[1]
    assert 'name="seed" value="77"' in h
    h0 = text(c.get(f"/parent/surprise?student={kid}"))
    assert re.search(r'name="seed" value="\d+"', h0)


# ============================================================================================== 5.2: "Show questions" keeps the parent where they were (V38-B15)
def test_b15_showing_questions_keeps_everything_typed_and_lands_on_the_list(portal, clients):
    """V38-B15: before 38.0 the page came back at the top with the length, title, note, timer and mode forgotten."""
    kid = portal.ids["student"]; tids = year_topics(portal, 1); c = clients["parent"]
    h = text(c.get("/parent/surprise", query_string={"student": kid, "topic": str(tids[0]), "pick": "1", "size": "long", "title": "Friday check", "note": "Do your best",
                                                    "minutes": "25", "mode": "exam"}))
    assert re.search(r'name="size" value="long"\s+checked', h) and 'value="Friday check"' in h and 'value="Do your best"' in h and 'value="25"' in h
    assert re.search(r'name="mode" value="exam"\s+checked', h) and not re.search(r'name="mode" value="practice"\s+checked', h)
    assert '<div id="pick"><h2 id="pick-h" tabindex="-1">Or pick individual questions' in h
    assert re.search(r'formaction="/parent/surprise#pick" formnovalidate name="pick" value="1"', h)
    assert re.search(rf'value="{tids[0]}"\s+checked', h)
    h = text(c.get("/parent/surprise", query_string={"student": kid, "pick": "1"}))
    assert "Tick at least one topic first, then show its questions." in h                 # nothing ticked: said plainly, nothing re-ticked for them
    assert 'src="/static/surprise.js' in h or "surprise.js" in h


# ============================================================================================== 5.3: Overview, marks over time overall and subject wise (D38-49)
from studyportal import timekeeper, themes, charts as CH
import os

LONG = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def month_ago(k):
    now = timekeeper.now(); y, m = now.year, now.month - k
    while m < 1: y, m = y - 1, m + 12
    return y, m


def when(k, day=15): y, m = month_ago(k); return f"{y:04d}-{m:02d}-{day:02d} 10:00:00"
def long_month(k): y, m = month_ago(k); return f"{LONG[m - 1]} {y}"


def clear_window(portal):
    """Moves the seeded marked work out of the last six months, so each test knows exactly what the chart should show."""
    portal.con.execute("UPDATE attempts SET started_at = '2020-01-10 10:00:00', submitted_at = '2020-01-10 10:00:00', evaluated_at = '2020-01-11 10:00:00'"); portal.con.commit()


def marked(portal, subject, got, mx, at, student=None, year="Year 7"):
    """One evaluated one-question test in a subject (made if needed), handed in at the given time."""
    con = portal.con; sid = student or portal.ids["student"]
    row = con.execute("SELECT id FROM subjects WHERE name = ? AND year = ?", (subject, year)).fetchone()
    subj = row[0] if row else con.execute("INSERT INTO subjects(name, year) VALUES (?, ?)", (subject, year)).lastrowid
    aid = con.execute("INSERT INTO assessments(subject_id, code, title, kind, total_marks, active, generated, created_at) VALUES (?, ?, 'Chart check', 'Practice Test', ?, 1, 0, ?)",
                      (subj, f"CH-{subj}-{at[:7]}-{got}", mx, db.now())).lastrowid
    qid = con.execute("INSERT INTO questions(assessment_id, pos, qno, qtype, text, marks) VALUES (?, 1, '1', 'short', 'Explain.', ?)", (aid, mx)).lastrowid
    t = con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, evaluated_at, status, score, max_score) VALUES (?,?,1,?,?,?,'evaluated',?,?)",
                    (aid, sid, at, at, at, got, mx)).lastrowid
    con.execute("INSERT INTO responses(attempt_id, question_id, answer, marks) VALUES (?, ?, 'an answer', ?)", (t, qid, got)); con.commit()
    return subj


def subject_chart(c, kid):
    h = text(c.get(f"/parent?student={kid}"))
    assert "Marks over time (subject wise)" in h
    return h.split("Marks over time (subject wise)", 1)[1].split("</section>", 1)[0]


def legend(part): return re.findall(r'<li><span class="sw sw-(\d)" aria-hidden="true"></span>([^<]*)</li>', part)


def test_the_overview_shows_marks_over_time_overall_beside_subject_wise(portal, clients):
    h = text(clients["parent"].get(f"/parent?student={portal.ids['student']}"))
    assert "Marks over time (overall)" in h and "Marks over time (subject wise)" in h
    assert not re.search(r"<h2>Marks over time\s*(<details|</h2>)", h)                                    # the old heading is renamed
    sec = re.search(r'<section class="sheet two charts-two">(.*?)</section>', h, re.S).group(1)
    assert sec.index("Marks over time (overall)") < sec.index("Marks over time (subject wise)")
    assert 'class="chart mbars"' in sec and "Show as a table" in sec
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "v38.css"), encoding="utf-8").read()
    assert "body.overview .sheet.two.charts-two { grid-template-columns: repeat(auto-fit, minmax(min(100%, 24rem), 1fr))" in css   # side by side when wide, stacked when narrow


def test_each_bar_is_one_subjects_percentage_for_one_month(portal, clients):
    kid = portal.ids["student"]; clear_window(portal)
    marked(portal, "Zoology R5", 18, 25, when(0)); marked(portal, "Zoology R5", 5, 10, when(2)); marked(portal, "Zoology R5", 3, 10, when(2, 20))
    marked(portal, "Astronomy R5", 0, 10, when(0))
    part = subject_chart(clients["parent"], kid)
    assert f"Zoology R5, {long_month(0)}: 72% (18 of 25 marks)" in part
    assert f"Zoology R5, {long_month(2)}: 40% (8 of 20 marks)" in part                                     # two tests in a month add up
    assert f"Astronomy R5, {long_month(0)}: 0% (0 of 10 marks)" in part                                    # 0% is shown, not left out
    assert legend(part) == [("1", "Zoology R5"), ("2", "Astronomy R5")]                                    # colours follow the order subjects were added
    table = part.split("Show as a table", 1)[1]
    assert table.count('<th scope="row">') == 6 and f'<th scope="row">{long_month(1)}</th><td class="num muted">none</td><td class="num muted">none</td>' in table
    assert f'<th scope="row">{long_month(0)}</th><td class="num">72% <span class="muted small">(18 of 25)</span></td>' in table


def test_the_chart_covers_this_month_and_the_five_before_it(portal, clients):
    kid = portal.ids["student"]; clear_window(portal)
    marked(portal, "Zoology R5", 9, 10, when(5, 1)); marked(portal, "Zoology R5", 1, 10, when(6, 28))
    part = subject_chart(clients["parent"], kid)
    assert f"Zoology R5, {long_month(5)}: 90%" in part and long_month(6) not in part
    labels = re.findall(r'class="ax" text-anchor="middle">([^<]+)</text>', part)
    short = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    want = [short[month_ago(k)[1] - 1] + (f" {month_ago(k)[0]}" if k == 5 or month_ago(k)[1] == 1 else "") for k in range(5, -1, -1)]
    assert labels == want                                                                                  # the year on the first month and on January


def test_a_mixed_surprise_test_counts_each_question_for_its_own_subject(portal, clients):
    kid = portal.ids["student"]; clear_window(portal); tids = year_topics(portal, 2); c = clients["parent"]
    set_test(c, kid, topic=[str(t) for t in tids], size="long")
    x = latest_surprise(portal)
    qs = portal.q("SELECT q.id, q.marks, so.name FROM questions q JOIN questions oq ON oq.id = q.source_qid JOIN assessments ox ON ox.id = oq.assessment_id "
                  "JOIN subjects so ON so.id = ox.subject_id WHERE q.assessment_id = ? AND q.marks > 0", (x["id"],))
    names = sorted({r[2] for r in qs}); assert len(names) == 2, "the test should mix two subjects"
    full = names[0]; at = when(0)
    t = portal.con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, evaluated_at, status, max_score) VALUES (?,?,1,?,?,?,'evaluated',?)",
                           (x["id"], kid, at, at, at, x["total_marks"])).lastrowid
    for qid, mk, nm in qs: portal.con.execute("INSERT INTO responses(attempt_id, question_id, answer, marks) VALUES (?,?,?,?)", (t, qid, "a", mk if nm == full else 0))
    portal.con.execute("UPDATE attempts SET score = (SELECT SUM(marks) FROM responses WHERE attempt_id = ?) WHERE id = ?", (t, t)); portal.con.commit()
    part = subject_chart(c, kid)
    want = {nm: sum(mk for _, mk, n in qs if n == nm) for nm in names}
    assert f"{full}, {long_month(0)}: 100% ({want[full]:g} of {want[full]:g} marks)" in part
    assert f"{names[1]}, {long_month(0)}: 0% (0 of {want[names[1]]:g} marks)" in part                    # not folded into the test's own subject


def test_a_subject_without_a_name_shows_as_other_subject(portal, clients):
    kid = portal.ids["student"]; clear_window(portal)
    marked(portal, "Zoology R5", 6, 10, when(0)); marked(portal, "   ", 4, 10, when(0))
    part = subject_chart(clients["parent"], kid)
    assert f"Other subject, {long_month(0)}: 40% (4 of 10 marks)" in part
    assert legend(part) == [("1", "Zoology R5"), ("2", "Other subject")]                                  # an unnamed subject comes last


def test_past_six_subjects_the_smallest_join_other_subjects(portal, clients):
    kid = portal.ids["student"]; clear_window(portal)
    for i, nm in enumerate(["S1 R5", "S2 R5", "S3 R5", "S4 R5", "S5 R5", "S6 R5", "S7 R5", "S8 R5"]):
        marked(portal, nm, 5, 10 * (i + 1), when(1))                                                       # S1 has the fewest marks available
    part = subject_chart(clients["parent"], kid)
    lg = legend(part)
    assert [n for _, n in lg] == ["S4 R5", "S5 R5", "S6 R5", "S7 R5", "S8 R5", "Other subjects"] and [k for k, _ in lg] == ["1", "2", "3", "4", "5", "6"]
    assert f"Other subjects, {long_month(1)}: 25% (15 of 60 marks)" in part                                # S1 to S3 together
    assert part.count('<path class="s') == 6 and "S1 R5" not in part


def test_with_no_marked_work_in_six_months_the_chart_says_so(portal, clients):
    kid = portal.ids["student"]; clear_window(portal)
    part = subject_chart(clients["parent"], kid)
    assert "The chart appears once some work from the last six months has been marked." in part and "<svg" not in part
    marked(portal, "Zoology R5", 7, 10, when(3))
    part = subject_chart(clients["parent"], kid)
    assert "Only Zoology R5 has marked work in these months." in part and not legend(part)              # one subject: named, no legend needed


def test_relatives_see_the_charts_and_families_never_mix(portal, clients):
    kid = portal.ids["student"]; clear_window(portal); marked(portal, "Zoology R5", 7, 10, when(0))
    marked(portal, "Botany R5", 2, 10, when(0), student=portal.ids["student2"])
    assert f"Zoology R5, {long_month(0)}: 70%" in subject_chart(clients["viewer"], kid)
    assert "Botany R5" not in subject_chart(clients["parent"], kid)
    other = subject_chart(clients["parent2"], portal.ids["student2"])
    assert "Botany R5" in other and "Zoology R5" not in other
    assert clients["student"].get(f"/parent?student={kid}", follow=False).status_code in (302, 403)


def test_bar_colours_are_theme_tokens_with_3_to_1_contrast_in_every_scheme():
    assert themes.check() == []
    for k, t in themes.TOKENS.items():
        for n in range(1, 7): assert t[f"chart-{n}"].startswith("#"), k
    assert all((f"chart-{n}", "bg-surface", 3.0) in themes.PAIRS_AA for n in range(1, 7))
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "themes.css"), encoding="utf-8").read()
    assert css.replace("\r\n", "\n") == themes.css() and css.count("--chart-6:") == len(themes.TOKENS) + 1 + len(themes.RENDER_DARK)
    v38 = open(os.path.join(os.path.dirname(__file__), "..", "static", "v38.css"), encoding="utf-8").read()
    block = v38.split("38.0 R5: Overview", 1)[1]
    assert not re.search(r"#[0-9A-Fa-f]{3,6}\b", block)                                                    # only theme variables
    for n in range(1, 7): assert f"svg.chart.mbars .s{n} {{ fill: var(--chart-{n}); }}" in block and f".sw-{n} {{ background: var(--chart-{n}); }}" in block


def test_b17_the_overall_line_chart_is_drawn_in_theme_colours():
    """V38-B17: before 38.0 the overall chart's line was navy (#1C3F94) and its points white in every scheme: about 1.6:1 on the dark schemes."""
    v38 = open(os.path.join(os.path.dirname(__file__), "..", "static", "v38.css"), encoding="utf-8").read()
    for rule in ("svg.chart .line { stroke: var(--chart-1); }", "svg.chart .dot { fill: var(--surface); stroke: var(--danger); }", "svg.chart:not(.mbars) .grid { stroke: var(--border-subtle); }"):
        assert rule in v38
    for k, t in themes.TOKENS.items():
        assert themes.ratio(t["chart-1"], t["bg-surface"]) >= 3 and themes.ratio(t["error-fg"], t["bg-surface"]) >= 3, k


def test_month_bars_draws_thin_rounded_bars_and_escapes_names():
    months = [{"key": f"2026-{m:02d}", "label": f"M{m}", "long": f"Month {m}"} for m in range(7, 13)]
    one = {"name": "<b>Art</b>", "n": 1, "cells": {"2026-07": (0, 10), "2026-12": (10, 10)}}
    s = CH.month_bars({"months": months, "series": [one, {"name": "Maths", "n": 2, "cells": {"2026-12": (5, 10)}}]}, "Marks")
    assert "<b>" not in s and "&lt;b&gt;Art&lt;/b&gt;" in s and 'role="img" aria-label="Marks"' in s
    widths = [float(w) - 2 for w in re.findall(r'class="hit-area" width="([\d.]+)"', s.replace('height=', ' height=').replace(' class="hit-area"', ' class="hit-area"'))] or \
             [float(m.group(1)) - 2 for m in re.finditer(r'width="([\d.]+)" height="[\d.]+" class="hit-area"', s)]
    assert widths and max(widths) <= 24
    assert "Q" in re.search(r'<path class="s1" d="([^"]+)"', s).group(1)                                   # a rounded data end
    assert "&lt;b&gt;Art&lt;/b&gt;, Month 7: 0% (0 of 10 marks)" in s                                     # a 0% month still has a bar to point at
    assert CH.month_bars(None, "x").startswith('<p class="muted">') and CH.month_bars({"months": months, "series": []}, "x").startswith('<p class="muted">')
