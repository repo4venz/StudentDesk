"""38.0: fixes for the defects the 37.x testing reported for 38.0 (V38_GAP_ANALYSIS.md B19 to B27, K12).
The fuzz and risky-branch tests that found most of them (tests/test_fuzz_*.py, tests/test_p6_risky_branches.py) check the rest."""
import os
import re

import pytest

from studyportal import audit, db, v36 as V
from tests.conftest import PW, text

NEW_PW = "Lantern-Field-2026x"


def uid(p, username): return p.one("SELECT id FROM users WHERE username = ?", (username,))[0]


def pw_hash(p, username): return p.one("SELECT pw_hash FROM users WHERE username = ?", (username,))[0]


def token_status(p, me, purpose): return p.one("SELECT status, consumed_at FROM one_time_tokens WHERE user_id = ? AND purpose = ? ORDER BY id DESC LIMIT 1", (me, purpose))


def audit_actions(p): return [e.get("action") for e in audit.AuditLog(os.path.join(p.dir, "logs")).read(limit=2000)]


def main_text(r):
    body = text(r)
    return " ".join(re.sub(r"<[^>]+>", " ", body.split("<main", 1)[-1].split("</main>", 1)[0]).split())


def block(p, me): p.con.execute("UPDATE users SET blocked = 1, blocked_reason = 'test' WHERE id = ?", (me,)); p.con.commit()


# ------------------------------------------------------------------------------------------------ B26 (SD-032): the account is checked before the code
def test_b26_reset_link_for_a_blocked_account_keeps_the_code_and_audits_the_reason(portal):
    p = portal; me = uid(p, "student"); before = pw_hash(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset"); block(p, me)
    c = p.client()
    r = c.get(f"/reset/{link}")
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r) and 'name="new"' not in text(r)     # no form
    r = c.post(f"/reset/{link}", {"csrf": c.csrf("/login"), "new": NEW_PW, "confirm": NEW_PW, "code": code})
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r) and "None" not in main_text(r)
    assert pw_hash(p, "student") == before
    assert token_status(p, me, "password_reset")["consumed_at"] is None            # the code wasn't used up: unblocked, the same email still works
    acts = audit_actions(p)
    assert "Password-reset link refused: account switched off or blocked" in acts and "Wrong password-reset code" not in acts
    p.con.execute("UPDATE users SET blocked = 0 WHERE id = ?", (me,)); p.con.commit()
    r = c.post(f"/reset/{link}", {"csrf": c.csrf(f"/reset/{link}"), "new": NEW_PW, "confirm": NEW_PW, "code": code})
    assert "Password changed" in text(r) and pw_hash(p, "student") != before


def test_b26_reset_link_for_a_switched_off_account_is_refused_the_same_way(portal):
    p = portal; me = uid(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset")
    p.con.execute("UPDATE users SET active = 0 WHERE id = ?", (me,)); p.con.commit()
    r = p.client().get(f"/reset/{link}")
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r)


def test_b26_activation_link_for_an_account_blocked_meanwhile_says_why(portal):
    """The same pattern on /activate/<token>: the right code used to be used up, the page said 'None' and the audit log said 'Wrong activation code'."""
    p = portal; me = uid(p, "student")
    p.con.execute("UPDATE users SET pending_activation = 1 WHERE id = ?", (me,))
    link, code = V.issue_token(p.con, p.dir, me, "account_activation"); block(p, me)
    c = p.client()
    r = c.post(f"/activate/{link}", {"csrf": c.csrf("/login"), "code": code})
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r) and "None" not in main_text(r)
    assert p.one("SELECT pending_activation FROM users WHERE id = ?", (me,))[0] == 1
    assert token_status(p, me, "account_activation")["consumed_at"] is None
    acts = audit_actions(p)
    assert "Activation link refused: account switched off or blocked" in acts and "Wrong activation code" not in acts


def test_b26_activation_blocked_between_the_code_and_the_new_password_saves_nothing(portal):
    p = portal; me = uid(p, "student"); before = pw_hash(p, "student")
    p.con.execute("UPDATE users SET pending_activation = 1 WHERE id = ?", (me,))
    link, code = V.issue_token(p.con, p.dir, me, "account_activation"); p.con.commit()
    c = p.client()
    r = c.post(f"/activate/{link}", {"csrf": c.csrf(f"/activate/{link}"), "code": code})
    assert "new password" in text(r).lower()
    block(p, me)
    r = c.post(f"/activate/{link}", {"csrf": c.csrf("/login"), "act": "password", "new": NEW_PW, "confirm": NEW_PW})
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r)
    assert pw_hash(p, "student") == before


def test_b26_activation_still_works_for_an_account_in_good_standing(portal):
    p = portal; me = uid(p, "student")
    p.con.execute("UPDATE users SET pending_activation = 1 WHERE id = ?", (me,))
    link, code = V.issue_token(p.con, p.dir, me, "account_activation"); p.con.commit()
    c = p.client()
    r = c.post(f"/activate/{link}", {"csrf": c.csrf(f"/activate/{link}"), "code": code})
    assert "new password" in text(r).lower()
    r = c.post(f"/activate/{link}", {"csrf": c.csrf("/login"), "act": "password", "new": NEW_PW, "confirm": NEW_PW})
    assert "You're all set" in text(r)
    assert p.client().login("student", NEW_PW).request.path.startswith("/student")


# ------------------------------------------------------------------------------------------------ R7 bug 2: targeted practice takes the child's weak questions
from studyportal import learning, timekeeper                                                          # noqa: E402

TARGET_NAME = "9. Targeted practice: your weak areas"                                                 # in the sample question bank (Biology)


def targeted(p): return p.one("SELECT id, subject_id FROM topics WHERE name = ?", (TARGET_NAME,))


def bank_size(p): return p.one("SELECT COUNT(*) FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.generated = 0")[0]


def newest_generated(p, sid):
    return p.one("SELECT x.id, x.code FROM assignments a JOIN assessments x ON x.id = a.assessment_id WHERE a.student_id = ? AND x.generated = 1 ORDER BY a.id DESC LIMIT 1", (sid,))


def sources(p, aid): return [r[0] for r in p.q("SELECT source_qid FROM questions WHERE assessment_id = ? ORDER BY pos", (aid,))]


def answer_later(p, sid, src, got, confidence=None):
    """The child answers a copy of bank question 'src' in a later, evaluated generated test."""
    q = p.one("SELECT x.subject_id, q.marks, q.text FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE q.id = ?", (src,))
    aid = p.con.execute("INSERT INTO assessments(subject_id, code, title, kind, total_marks, active, generated, created_at) VALUES (?, 'Later practice', '', 'Practice', ?, 1, 1, ?)",
                        (q["subject_id"], q["marks"], db.now())).lastrowid
    qid = p.con.execute("INSERT INTO questions(assessment_id, pos, section, qno, qtype, text, marks, source_qid) VALUES (?, 0, '', 'Q1', 'Text', ?, ?, ?)", (aid, q["text"], q["marks"], src)).lastrowid
    w = timekeeper.now().isoformat(sep=" ", timespec="seconds")
    t = p.con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, evaluated_at, status, max_score, score) VALUES (?,?,1,?,?,?, 'evaluated', ?, ?)",
                      (aid, sid, w, w, w, q["marks"], got)).lastrowid
    p.con.execute("INSERT INTO responses(attempt_id, question_id, answer, marks, confidence) VALUES (?,?,?,?,?)", (t, qid, "later answer", got, confidence)); p.con.commit()
    return t


def greedy(weak, budget, by_count=False):
    out, used = [], 0
    for w in weak:
        cost = 1 if by_count else (w["marks"] or 1)
        if used + cost <= budget: out.append(w["id"]); used += cost
    return out


def test_r7_targeted_practice_takes_the_childs_lost_questions_first(portal):
    p = portal; sid = p.ids["student"]; tp = targeted(p); before = bank_size(p)
    weak = learning.weak_questions(p.con, sid, tp["subject_id"])
    lost = {r[0] for r in p.q("SELECT COALESCE(q.source_qid, q.id) FROM responses r JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id "
                              "JOIN assessments x ON x.id = t.assessment_id WHERE t.student_id = ? AND t.status = 'evaluated' AND r.marks < q.marks AND x.subject_id = ?", (sid, tp["subject_id"]))}
    assert lost and {w["id"] for w in weak} == lost                    # every question listed under 'most marks were lost' (none answered right since)
    c = p.client("parent")
    r = c.post("/parent/practise-weak", {"csrf": c.csrf("/parent"), "sid": sid, "topic_id": tp["id"]})
    assert "Set for" in text(r), " ".join(text(r).split())[:400]
    x = newest_generated(p, sid); src = sources(p, x["id"])
    want = greedy(weak, 20)                                            # a homework test: 20 marks, weak questions first, biggest loss first
    assert src[:len(want)] == want and "Targeted practice" in x["code"]
    own = {r[0] for r in p.q("SELECT q.id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.topic_id = ? OR lower(q.section) = lower(?)",
                             (tp["id"], "Targeted practice: your weak areas"))}
    assert all(s in own for s in src[len(want):])                       # the rest from the topic's own questions
    assert bank_size(p) == before                                       # nothing added to the shared question bank


def test_r7_weak_questions_refresh_with_later_answers_and_confidence(portal):
    p = portal; sid = p.ids["student"]; tp = targeted(p)
    weak = learning.weak_questions(p.con, sid, tp["subject_id"]); first = weak[0]["id"]
    answer_later(p, sid, first, weak[0]["marks"], "sure")               # now answered fully and surely: drops out
    assert first not in {w["id"] for w in learning.weak_questions(p.con, sid, tp["subject_id"])}
    answer_later(p, sid, first, weak[0]["marks"], "guess")              # right again, but a guess: back in, after the real losses
    again = learning.weak_questions(p.con, sid, tp["subject_id"])
    assert again[-1]["id"] == first and not again[-1]["lost"]
    right = p.one("SELECT COALESCE(q.source_qid, q.id), q.marks FROM responses r JOIN questions q ON q.id = r.question_id WHERE r.attempt_id = ? AND r.marks >= q.marks AND q.marks > 0 "
                  "ORDER BY q.pos LIMIT 1", (p.ids["evaluated"],))
    answer_later(p, sid, right[0], 0, "sure")                           # a question once right is now lost, confidently: it comes in first
    now = learning.weak_questions(p.con, sid, tp["subject_id"])
    assert now[0]["id"] == right[0] and now[0]["confidence"] == "sure"


def test_r7_targeted_practice_without_weak_questions_is_built_as_before(portal):
    p = portal; tp = targeted(p); s2 = p.ids["student2"]                # Other Child: nothing marked yet
    assert learning.weak_questions(p.con, s2, tp["subject_id"]) == []
    c = p.client(); c.login("parent2", "Other-Parent-2026")
    r = c.post("/parent/practise-weak", {"csrf": c.csrf("/parent"), "sid": s2, "topic_id": tp["id"]})
    mine = {r_[0] for r_ in p.q("SELECT COALESCE(q.source_qid, q.id) FROM responses r JOIN questions q ON q.id = r.question_id JOIN attempts t ON t.id = r.attempt_id WHERE t.student_id = ?", (p.ids["student"],))}
    x = newest_generated(p, s2)
    if x:                                                              # set from the topic's own questions only (none of the first child's)
        assert "Set for" in text(r) and not (set(sources(p, x["id"])) & mine)
    else:
        assert "enough questions" in text(r)


def test_r7_a_targeted_quiz_takes_multiple_choice_questions_only(portal):
    p = portal; tp = targeted(p); c = p.client("student")
    r = c.post("/student/make-test", {"csrf": c.csrf("/student"), "kind": "quiz", "subject_id": tp["subject_id"], "topic_id": tp["id"]})
    t = p.one("SELECT assessment_id FROM attempts WHERE student_id = ? ORDER BY id DESC LIMIT 1", (p.ids["student"],))
    src = sources(p, t[0])
    weak_mcq = [w for w in learning.weak_questions(p.con, p.ids["student"], tp["subject_id"]) if w["qtype"] == "MCQ"]
    assert src[:len(greedy(weak_mcq, 10, True))] == greedy(weak_mcq, 10, True)
    assert {r_[0] for r_ in p.q(f"SELECT qtype FROM questions WHERE assessment_id = ?", (t[0],))} == {"MCQ"}


def test_r7_progress_shows_what_feeds_targeted_practice_and_what_is_now_right(portal):
    p = portal; sid = p.ids["student"]; tp = targeted(p)
    weak = learning.weak_questions(p.con, sid, tp["subject_id"])
    answer_later(p, sid, weak[0]["id"], weak[0]["marks"], "sure")
    c = p.client("parent"); page = text(c.get(f"/parent/progress?student={sid}"))
    sec = page.split("Questions where most marks were lost", 1)[1].split("All sections", 1)[0]
    assert TARGET_NAME in sec and f"Takes {len(weak) - 1} of" in sec and "Set targeted practice" in sec
    assert sec.count("now right") >= 1
    v = p.client(); v.login("viewer", "Gran-Views-2026x")
    vsec = text(v.get(f"/parent/progress?student={sid}")).split("Questions where most marks were lost", 1)[1].split("All sections", 1)[0]
    assert TARGET_NAME in vsec and "Set targeted practice" not in vsec      # a view-only relative sees it, can't set it


def test_r7_mastery_still_leaves_targeted_practice_out(portal):
    names = [t["name"] for s in learning.mastery(portal.con, portal.ids["student"]) for t in s["topics"]]
    assert TARGET_NAME not in names and "3. Calculating magnification" in names


# ------------------------------------------------------------------------------------------------ R7 bug 1: a practice that is already set can't be set again by mistake
def week_section(page): return page.split("This week in 2 minutes", 1)[1].split("</section>", 1)[0]


def test_r7_set_a_practice_on_it_turns_into_practice_set_until_evaluated(portal):
    p = portal; sid = p.ids["student"]; c = p.client("parent")
    week = week_section(text(c.get("/parent")))
    m = re.search(r'name="topic_id" value="(\d+)"', week)
    assert m and "Set a practice on it" in week and "data-once" in week
    r = c.post("/parent/practise-weak", {"csrf": c.csrf("/parent"), "sid": sid, "topic_id": m.group(1)})
    assert "Set for" in text(r)
    week = week_section(text(c.get("/parent")))
    assert "Practice set" in week and "disabled" in week and "Set a practice on it" not in week and "action=\"/parent/practise-weak\"" not in week
    assert "Set and still to do, due " in week                          # what state it's in, with a UK date
    r = c.post("/parent/practise-weak", {"csrf": c.csrf("/parent"), "sid": sid, "topic_id": m.group(1)})
    assert "so another wasn't set" in text(r)                           # the server still refuses a second one
    x = newest_generated(p, sid); w = timekeeper.now().isoformat(sep=" ", timespec="seconds")
    p.con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, evaluated_at, status, max_score, score) VALUES (?,?,1,?,?,?, 'evaluated', 10, 4)",
                  (x["id"], sid, w, w, w)); p.con.commit()
    week = week_section(text(c.get("/parent")))
    assert "Practice set" not in week and "action=\"/parent/practise-weak\"" in week   # evaluated: it can be set again


def test_r7_mastery_map_set_practice_turns_into_practice_set(portal):
    p = portal; sid = p.ids["student"]; c = p.client("parent")
    page = text(c.get(f"/parent/progress?student={sid}")); mastery = page.split('id="mastery"', 1)[1]
    tid = re.search(r'name="topic_id" value="(\d+)"', mastery).group(1)
    c.post("/parent/practise-weak", {"csrf": c.csrf("/parent"), "sid": sid, "topic_id": tid, "back": "/parent/progress"})
    mastery = text(c.get(f"/parent/progress?student={sid}")).split('id="mastery"', 1)[1].split("</section>", 1)[0]
    assert f'name="topic_id" value="{tid}"' not in mastery and "Practice set" in mastery


# ------------------------------------------------------------------------------------------------ R7 bugs 3 and 4: charts and banners follow the colour scheme
# (tests/test_browser_v38_r7.py measures the drawn colours in all 11 schemes; these check the parts that make them)
def test_r7_the_work_pie_takes_its_colours_from_the_theme(portal, clients):
    body = text(clients["parent"].get("/parent"))
    pie = body.split('<svg class="chart pie"', 1)[1].split("</svg>", 1)[0]
    assert 'class="k-chart-3"' in pie and 'class="pie-total"' in pie
    assert "#CBD5E1" not in pie and "#0B2536" not in pie                # the old fixed colours: 1.04:1 on a dark card, 2.4:1 on a light one


def test_r7_banner_and_chart_words_use_theme_colours_that_pass_in_every_scheme():
    from studyportal import themes
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "style.css"), encoding="utf-8").read()
    undobar = re.search(r"\.undobar \{[^}]*\}", css).group(0)
    assert "var(--warning-soft)" in undobar and "color: var(--warning)" in undobar
    assert re.search(r"svg\.chart \.pie-total \{[^}]*fill: var\(--text\)", css) and re.search(r"svg\.chart text \{[^}]*fill: var\(--text\)", css)
    pairs = {(a, b) for a, b, _ in themes.PAIRS_AA}
    assert {("warning-fg", "warning-bg"), ("text-primary", "warning-bg"), ("on-band", "band-hi"), ("chart-7", "bg-surface")} <= pairs
    assert themes.check() == []


# ------------------------------------------------------------------------------------------------ B27 (SD-033): removing the newest audit lines is found
def chain(tmp_path, n=4):
    log = audit.AuditLog(str(tmp_path / "logs"))
    for i in range(n): log.write(category="auth", action=f"Event {i}", user="dad", detail=f"detail {i}")
    fp = log.files()[-1]
    return log, fp, open(fp, encoding="utf-8").read().splitlines()


def test_b27_removing_one_or_more_newest_lines_says_how_many(tmp_path):
    log, fp, lines = chain(tmp_path)
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:3]) + "\n")
    ok, n, why = log.verify()
    assert not ok and n == 3 and "the newest line was removed" in why
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:1]) + "\n")
    ok, n, why = log.verify()
    assert not ok and "the newest 3 lines were removed" in why


def test_b27_replacing_the_newest_line_with_a_valid_one_is_found(tmp_path):
    log, fp, lines = chain(tmp_path)
    import json
    e = json.loads(lines[-1]); e["detail"] = "nothing to see"; e["hash"] = audit.AuditLog.digest(e["prev"], e)   # a re-hashed forgery of the last line
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:-1] + [json.dumps(e)]) + "\n")
    ok, _n, why = log.verify()
    assert not ok and "was replaced" in why


def test_b27_an_intact_log_and_one_still_being_written_pass(tmp_path):
    log, fp, lines = chain(tmp_path)
    assert log.verify() == (True, 4, "")
    import json
    head = json.load(open(log.head_file))
    log.write(category="auth", action="Written while checking", user="dad")
    json.dump(head, open(log.head_file, "w"))             # as if verify() had read the head just before this line was written
    assert log.verify()[0]


def test_b27_pruning_old_days_and_a_log_without_a_saved_head_still_pass(tmp_path):
    import datetime
    log, fp, lines = chain(tmp_path, 3)
    os.rename(fp, os.path.join(log.folder, "audit-2000-01-01.jsonl"))                  # those three lines become an old day...
    for i in range(2): log.write(category="auth", action=f"Today {i}", user="dad")      # ...and the chain carries on in today's file
    assert len(log.files()) == 2 and log.verify() == (True, 5, "")
    log.prune(30)                                                                       # removes only the old day
    assert len(log.files()) == 1 and log.verify() == (True, 2, "")
    log2, fp2, _ = chain(tmp_path / "second")
    os.remove(log2.head_file)                                                           # a log from before the head was kept
    assert log2.verify()[0]


def test_b27_the_audit_page_and_audit_zip_report_removed_lines(portal):
    p = portal; c = p.client("admin")
    lg = audit.AuditLog(os.path.join(p.dir, "logs"))
    assert "no edits or deletions found" in text(c.get("/parent/audit?verify=1"))
    lg.write(category="auth", action="Something to remove", user="dad")
    fp = lg.files()[-1]; lines = open(fp, encoding="utf-8").read().splitlines()
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:-1]) + "\n")
    import io, zipfile
    z = zipfile.ZipFile(io.BytesIO(lg.zip_bytes()))
    assert "PROBLEM: the newest line was removed" in z.read("INTEGRITY.txt").decode()
    page = text(c.get("/parent/audit?verify=1"))                                         # every page view writes a new line, and the check still finds the gap
    assert "lines were removed" in page or "line was removed" in page or "is missing" in page, page[page.find("Checked"):][:300]


# ------------------------------------------------------------------------------------------------ B22 (SD-028): digits from other scripts in typed values
ARABIC = "٢٠٢٦-١٢-٢٠"          # 2026-12-20 in Arabic-Indic digits
WIDE = "１２:３０"               # 12:30 in full-width digits


def test_b22_set_a_test_ignores_a_due_date_or_opening_time_in_other_digits(portal):
    p = portal; c = p.client("parent"); sid = p.ids["student"]
    tid = p.one("SELECT tp.id FROM topics tp JOIN subjects s ON s.id = tp.subject_id WHERE s.name = 'Biology' AND tp.name LIKE '1.%'")[0]
    c.post("/parent/set-test", {"csrf": c.csrf("/parent/set-test"), "student": sid, "what": f"t:{tid}", "kind": "quiz", "due": ARABIC, "open_date": ARABIC, "open_time": WIDE})
    a = p.one("SELECT due_date, available_from FROM assignments WHERE student_id = ? ORDER BY id DESC LIMIT 1", (sid,))
    assert a["due_date"] is None and a["available_from"] is None          # never stored as text that isn't a date


def test_b22_ids_ports_and_targets_take_ascii_digits_only():
    from studyportal import ids, otp
    assert ids.PATTERN.match("TST-20261216-ABCD") and not ids.PATTERN.match("TST-٢٠٢٦١٢١٦-ABCD")
    for ch, good, bad in (("telegram", "123456789", "١٢٣٤٥٦٧٨٩"), ("sms", "+447700900123", "+٤٤٧٧٠٠٩٠٠١٢٣")):
        assert otp.valid_target(ch, good) and not otp.valid_target(ch, bad)


def test_b22_progress_date_filter_ignores_other_digits(portal):
    from studyportal import progress_view
    p = portal
    plain = progress_view.analytics(p.con, p.ids["student"], None, None, "", "")
    assert progress_view.analytics(p.con, p.ids["student"], None, None, ARABIC, ARABIC) == plain     # the filter is ignored, as for any text that isn't a date


# ------------------------------------------------------------------------------------------------ B25 (SD-031): control characters in timetable downloads
def test_b25_timetable_downloads_survive_control_characters():
    import io
    from openpyxl import load_workbook
    from studyportal import timetable as T
    blocks = [{"day": 0, "start": "16:30", "end": "17:30", "activity": "Maths\x07 revision\x0bpart two", "category": "study"},
              {"day": 5, "start": "10:00", "end": "11:00", "activity": "Swim\x00ming ￾", "category": "activity"}]
    for make in (T.to_excel, T.to_excel_grid):
        wb = load_workbook(io.BytesIO(make("Week\x1b plan", blocks)))
        cells = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
        assert any("Maths revision\npart two" in v for v in cells), make.__name__
        assert any("Swimming " in v for v in cells), make.__name__
        assert not any(ch in v for v in cells for ch in "\x07\x00\x1b￾"), make.__name__


def test_b25_an_excel_file_that_cant_be_made_never_stops_a_hand_in(portal, clients, monkeypatch):
    """If the attachment can't be built for any reason, the work is still handed in, the parent still gets the email (saying where to
    download the file instead) and Admin > Problems records why."""
    from studyportal import excel_io, mailer, problems
    from tests.conftest import csrf_of
    p, tid = portal, portal.ids["in_progress"]
    for k, v in {"email_attach": "1", "parent_email": "dad@example.com", "smtp_host": "smtp.example.com", "smtp_user": "u", "smtp_password": "p",
                 "smtp_from": "portal@example.com"}.items():
        p.con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
    p.con.commit()
    def boom(*a, **k): raise ValueError("cannot build the workbook")
    sent = []
    monkeypatch.setattr(excel_io, "export_attempts", boom)
    monkeypatch.setattr(mailer, "send_in_background", lambda s, to, subject, body, att=(), done=None: sent.append((to, body, list(att))))
    s = clients["student"]; s.get(f"/attempt/{tid}")
    r = s.post(f"/attempt/{tid}/save", {"csrf": csrf_of(s, f"/attempt/{tid}"), "action": "submit"})
    assert r.status_code == 200 and "Your answers have been sent for marking" in text(r)
    assert p.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "submitted"
    assert len(sent) == 1 and sent[0][2] == []
    assert "couldn't be attached this time: download it from the portal" in sent[0][1] and "The attached Excel file" not in sent[0][1]
    from studyportal import config
    logged = [e for e in problems.entries(config.paths(p.dir)["data"]) if e.get("title") == "The Excel file for an emailed hand-in couldn't be made"]
    assert logged and "cannot build the workbook" in logged[0].get("technical", "") and logged[0].get("area") == "EXCEL"


# ------------------------------------------------------------------------------------------------ B20 (SD-026) and B21 (SD-027): UK dates, one failsafe notice
def test_b20_a_replaced_test_shows_a_uk_date_on_pages_and_keeps_iso_in_storage_and_exports(portal, clients):
    import io
    from openpyxl import load_workbook
    from studyportal import excel_io, qversions
    p = portal
    aid, qid = p.one("SELECT x.id, q.id FROM attempts t JOIN assessments x ON x.id = t.assessment_id JOIN questions q ON q.assessment_id = x.id "
                     "WHERE t.status = 'evaluated' AND x.generated = 0 ORDER BY t.id LIMIT 1")
    new_aid, _, how = qversions.edit(p.con, qid, {"text": "Reworded for B20"}); p.con.commit()
    assert how == "new version"
    code = p.one("SELECT code FROM assessments WHERE id = ?", (aid,))[0]
    iso = re.search(r"\(replaced ([0-9]{4})-([0-9]{2})-([0-9]{2})\)$", code)
    assert iso, code                                                  # stored as before: version restore and the exports match on it
    import datetime
    uk = f"(replaced {int(iso.group(3))} {datetime.date(int(iso.group(1)), int(iso.group(2)), 1):%b} {iso.group(1)})"
    tid = p.one("SELECT id FROM attempts WHERE assessment_id = ? ORDER BY id LIMIT 1", (aid,))[0]
    for who, url in (("parent", f"/parent/attempt/{tid}"), ("parent", "/parent/evaluate"), ("student", "/student/progress")):
        body = text(clients[who].get(url))
        if code.split(" (replaced")[0] in body:
            assert uk in body and iso.group(0) not in body, (who, url)
    wb = load_workbook(io.BytesIO(excel_io.export_attempts(p.con, [tid], {})))
    cells = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value]
    assert any(iso.group(0) in v for v in cells) and not any(uk in v for v in cells)


def test_b20_the_page_filter_keeps_safe_html_safe_and_leaves_other_text_alone():
    from markupsafe import Markup
    from studyportal.routes_v37 import replaced_uk
    assert replaced_uk("Test 1A (replaced 2026-12-16)") == "Test 1A (replaced 16 Dec 2026)"
    assert replaced_uk("Test 1A (replaced 2026-12-16 09:30, version restore)") == "Test 1A (replaced 16 Dec 2026, 09:30, version restore)"
    out = replaced_uk(Markup("<b>Test 1A (replaced 2026-12-16)</b>"))
    assert isinstance(out, Markup) and out == Markup("<b>Test 1A (replaced 16 Dec 2026)</b>")
    assert replaced_uk("I replaced 2026-12-16 with tomorrow") == "I replaced 2026-12-16 with tomorrow" and replaced_uk(7) == 7


def test_b21_an_upgrade_stores_one_failsafe_notice_with_its_link_and_a_uk_date(portal):
    from studyportal.app import create_app
    p = portal
    p.con.execute("UPDATE settings SET value = '36.0' WHERE key = 'app_version'"); p.con.commit()   # older than any program this test runs on
    before = p.one("SELECT COALESCE(MAX(id), 0) FROM notifications")[0]
    create_app(p.db_path)                                             # the portal starts on the new program: an upgrade
    assert p.one("SELECT COUNT(*) FROM users WHERE auto_created = 'upgrade'")[0] == 1
    rows = p.q("SELECT text, link, audience FROM notifications WHERE id > ? AND text LIKE '%failsafe admin%'", (before,))
    assert len(rows) == 1, rows
    t, link, audience = rows[0]
    assert link == "/admin/users" and audience == "admin"
    assert re.search(r"\(until [0-9]{1,2} [A-Z][a-z]{2} [0-9]{4}\)", t) and not re.search(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", t), t


# ------------------------------------------------------------------------------------------------ B19 (UAT-08): Set a test's preview
def test_b19_the_preview_takes_the_write_lock_and_keeps_nothing(portal, clients, monkeypatch):
    """The sample test is built and removed inside one write transaction (the SD-009 pattern), so another save can't make it fail at once."""
    from studyportal import db
    calls = []
    real = db.begin_write
    monkeypatch.setattr(db, "begin_write", lambda con: (calls.append(1), real(con))[1])
    before = portal.one("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM assessments")
    tid = portal.one("SELECT id FROM topics ORDER BY id LIMIT 1")[0]
    r = clients["parent"].get(f"/parent/set-test/preview?what=t:{tid}&kind=quiz")
    assert r.status_code == 200 and r.get_json()["ok"] is True and calls
    assert portal.one("SELECT COUNT(*) FROM assessments")[0] == before[0]


# ------------------------------------------------------------------------------------------------ B28 (SD-034): clock changes for summer time
# (tests/test_p10_resilience.py runs an exam across both changes; these check the parts it rests on)
def test_b28_elapsed_time_is_right_across_both_clock_changes_and_old_rows_still_work():
    import datetime
    from studyportal import timekeeper
    saved = dict(timekeeper.STATE)
    try:
        real = datetime.datetime.now(datetime.timezone.utc)
        at = lambda *utc: timekeeper.configure("Europe/London", (datetime.datetime(*utc, tzinfo=datetime.timezone.utc) - real).total_seconds(), True)
        at(2027, 3, 28, 0, 55); loc, off = timekeeper.now().isoformat(sep=" "), timekeeper.offset_minutes()
        assert loc.endswith("00:55:00") and off == 0
        at(2027, 3, 28, 1, 5)                                           # ten real minutes later the local clock reads 02:05 (BST)
        assert timekeeper.now().isoformat(sep=" ").endswith("02:05:00") and timekeeper.offset_minutes() == 60
        assert abs(timekeeper.seconds_since(loc, off) - 600) < 2        # 10 minutes, not 70
        assert abs(timekeeper.seconds_since(loc, None) - 4200) < 2      # a row from before 38.0 (no offset): measured as before
        at(2026, 10, 25, 0, 50); loc, off = timekeeper.now().isoformat(sep=" "), timekeeper.offset_minutes()
        assert loc.endswith("01:50:00") and off == 60                   # 01:50 BST
        at(2026, 10, 25, 1, 20)                                         # 30 real minutes later the clock reads 01:20 (GMT): earlier than before
        assert timekeeper.now().isoformat(sep=" ").endswith("01:20:00")
        assert abs(timekeeper.seconds_since(loc, off) - 1800) < 2
        assert abs(timekeeper.seconds_since(loc, str(off)) - 1800) < 2
        assert abs(timekeeper.seconds_since(loc, "\u0666\u0660") - timekeeper.seconds_since(loc, None)) < 2   # not ASCII digits (SD-004): no offset
        assert timekeeper.seconds_since("not a time", 0) == 0 and timekeeper.seconds_since(None) == 0
    finally:
        timekeeper.STATE.update(saved)


def test_b28_sessions_and_attempts_store_the_offset(portal, clients):
    from studyportal import timekeeper
    p = portal
    row = p.one("SELECT created_tzoff, seen_tzoff FROM sessions WHERE revoked = 0 AND user_id = ? ORDER BY rowid DESC LIMIT 1", (uid(p, "student"),))
    assert row and row[0] == row[1] == timekeeper.offset_minutes()
    aid = p.one("SELECT id FROM assessments WHERE generated = 0 AND active = 1 AND kind = 'Practice Test' ORDER BY id LIMIT 1")[0]
    s = clients["student"]; s.post(f"/start/{aid}", {"csrf": s.csrf("/student"), "begin": "1"})
    assert p.one("SELECT started_tzoff FROM attempts ORDER BY id DESC LIMIT 1")[0] == timekeeper.offset_minutes()


def test_b28_a_session_from_before_38_without_offsets_still_works_and_times_out(portal, clients):
    p = portal; s = clients["parent"]
    p.con.execute("UPDATE sessions SET created_tzoff = NULL, seen_tzoff = NULL WHERE user_id = ?", (uid(p, "parent"),)); p.con.commit()
    assert s.get("/parent").status_code == 200
    p.con.execute("UPDATE sessions SET last_seen = '2000-01-01 00:00:00' WHERE user_id = ? AND revoked = 0", (uid(p, "parent"),)); p.con.commit()
    assert "/login" in s.get("/parent", follow=False).headers.get("Location", "")


def test_b28_a_data_folder_already_on_this_version_gets_columns_added_to_it_later(tmp_path):
    import sqlite3
    from studyportal import db as _db
    path = str(tmp_path / "portal.db"); _db.init(path)
    c = sqlite3.connect(path)
    # a database made by an earlier 38.0 build: version 24, without the columns added to step 24 afterwards
    cols = [r[1] for r in c.execute("PRAGMA table_info(attempts)")]
    assert "started_tzoff" in cols
    c.execute("ALTER TABLE attempts DROP COLUMN started_tzoff"); c.commit()
    assert c.execute("PRAGMA user_version").fetchone()[0] == _db.LATEST; c.close()
    _db.init(path)
    c = sqlite3.connect(path); assert "started_tzoff" in [r[1] for r in c.execute("PRAGMA table_info(attempts)")]; c.close()


# ------------------------------------------------------------------------------------------------ B29 (SD-035): a backup that can't be finished
def test_b29_any_failure_leaves_no_backup_and_no_database_copy(portal, monkeypatch):
    """The same make_backup serves Back up now, the daily backup and the backup before an upgrade: a failure anywhere leaves nothing."""
    import errno, zipfile
    from studyportal import backup, config
    p = portal; before = {f["name"] for f in backup.list_backups(p.dir)}
    real = zipfile.ZipFile.writestr
    def full(self, name, *a, **k):
        if name == "backup-info.json": raise OSError(errno.ENOSPC, "No space left on device")      # the very last step
        return real(self, name, *a, **k)
    monkeypatch.setattr(zipfile.ZipFile, "writestr", full)
    with pytest.raises(OSError): backup.make_backup(p.dir, "daily")
    folder = backup.backups_dir(p.dir)
    assert {f["name"] for f in backup.list_backups(p.dir)} == before
    assert not [f for f in os.listdir(folder) if f.endswith(".part")]
    assert not [f for f in os.listdir(config.paths(p.dir)["uploads"]) if f.startswith("snapshot-")]


def test_b29_back_up_now_says_why_in_plain_words(portal, clients, monkeypatch):
    import errno
    from studyportal import backup
    def full(*a, **k): raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(backup, "_write_backup", full)
    a = clients["admin"]; r = a.post("/parent/backups", {"csrf": a.csrf("/parent/backups"), "part": "now"})
    body = main_text(r)
    assert r.status_code == 200 and "The backup couldn't be finished, so nothing was kept" in body and "free space" in body and "Backup saved" not in body


def test_b29_leftovers_of_a_cut_off_backup_are_tidied_once_old(portal):
    import time
    from studyportal import backup, config
    p = portal; folder = backup.backups_dir(p.dir); up = config.paths(p.dir)["uploads"]; os.makedirs(folder, exist_ok=True)
    old_part = os.path.join(folder, "StudentDesk-backup-20261201-010000-daily.zip.part"); new_part = os.path.join(folder, "StudentDesk-backup-20261216-235900-daily.zip.part")
    old_snap = os.path.join(up, "snapshot-20261201-010000.db"); mine = os.path.join(folder, "my-notes.zip.part")
    for fp in (old_part, new_part, old_snap, mine): open(fp, "wb").write(b"x")
    for fp in (old_part, old_snap, mine): os.utime(fp, (time.time() - 7 * 3600, time.time() - 7 * 3600))
    backup.make_backup(p.dir, "manual")
    assert not os.path.exists(old_part) and not os.path.exists(old_snap)
    assert os.path.exists(new_part) and os.path.exists(mine)          # a backup could still be writing it; and not the portal's own name


# ------------------------------------------------------------------------------------------------ B30 (SD-036): a new session after a password change
def test_b30_a_password_change_gives_this_browser_a_new_session_and_signs_out_the_rest(portal):
    p = portal; me = uid(p, "parent")
    v = p.client("parent"); other = p.client("parent")
    old_ids = {r[0] for r in p.q("SELECT id FROM sessions WHERE user_id = ? AND revoked = 0", (me,))}
    old_csrf = v.csrf("/password")
    r = v.post("/password", {"csrf": old_csrf, "current": PW["parent"], "new": NEW_PW, "confirm": NEW_PW})
    assert "Password changed" in text(r)
    live = p.q("SELECT id, version, created_tzoff FROM sessions WHERE user_id = ? AND revoked = 0", (me,))
    assert len(live) == 1 and live[0][0] not in old_ids and live[0][2] is not None
    assert live[0][1] == p.one("SELECT session_version FROM users WHERE id = ?", (me,))[0]
    assert v.get("/parent").status_code == 200 and v.csrf("/account") != old_csrf          # still signed in here, with a new form token
    assert "/login" in other.get("/parent", follow=False).headers.get("Location", "")
    assert "Password changed" in audit_actions(p)


def test_b30_the_forced_change_after_a_set_password_also_renews_the_session(portal):
    p = portal; me = uid(p, "student")
    s = p.client("student")
    p.con.execute("UPDATE users SET must_change_pw = 1 WHERE id = ?", (me,)); p.con.commit()
    before = {r[0] for r in p.q("SELECT id FROM sessions WHERE user_id = ? AND revoked = 0", (me,))}
    s.post("/password", {"csrf": s.csrf("/password"), "current": PW["student"], "new": NEW_PW, "confirm": NEW_PW})
    after = {r[0] for r in p.q("SELECT id FROM sessions WHERE user_id = ? AND revoked = 0", (me,))}
    assert len(after) == 1 and not (after & before) and s.get("/student").status_code == 200


# ------------------------------------------------------------------------------------------------ B31: an unknown name is answered as slowly as a real one
def test_b31_every_sign_in_try_costs_one_password_check_whoever_it_names(portal, monkeypatch):
    import tests.run_all as R
    from studyportal import passwords
    p = portal; calls = []; real = passwords._check
    monkeypatch.setattr(passwords, "_check", lambda *a, **k: calls.append(1) or real(*a, **k))
    def tries(who, ip=None):
        c = R.Client(p.app, ip=ip) if ip else p.client()
        token = c.csrf("/login"); del calls[:]
        c.post("/login", {"csrf": token, "username": who, "password": "Wrong-Guess-1234"})
        return len(calls)
    assert tries("parent") == 1                                     # a real account, wrong password
    assert tries("nobody-here-x") == 1                              # no such account: the same work (was none)
    p.con.execute("UPDATE users SET active = 0 WHERE username = 'student'"); p.con.commit()
    assert tries("student") == 1                                    # switched off
    p.con.execute("UPDATE users SET locked_until = '2999-01-01 00:00:00', access_mode = 'internet' WHERE username = 'parent'"); p.con.commit()
    assert tries("parent", ip="203.0.113.9") == 1                   # locked for internet tries


def test_b31_the_recovery_console_checks_the_password_even_for_a_wrong_name(tmp_path, monkeypatch):
    from studyportal import recovery
    d = str(tmp_path); calls = []; real = recovery.check_password_hash
    monkeypatch.setattr(recovery, "check_password_hash", lambda *a, **k: calls.append(1) or real(*a, **k))
    monkeypatch.setattr(recovery, "config", lambda data_dir: {"username": "rescue", "hash": recovery.generate_password_hash("Right-Pass-123")})
    assert recovery.check(d, "not-rescue", "Right-Pass-123") is False and len(calls) == 1
    assert recovery.check(d, "rescue", "Right-Pass-123") is True and len(calls) == 2


# ------------------------------------------------------------------------------------------------ B32 (SD-037) and B33 (SD-039)
def test_b32_pictures_also_forbid_base_addresses_and_forms(portal):
    p = portal; c = p.client("parent")
    for path in ("/login", "/parent"):
        csp = c.get(path, follow=False).headers.get("Content-Security-Policy", "")
        assert "base-uri 'self'" in csp and "form-action 'self'" in csp and "script-src 'self'" in csp, csp      # nothing else loosened
    import studyportal.app as A
    src = open(A.__file__, encoding="utf-8").read()
    assert "sandbox; base-uri 'none'; form-action 'none'" in src                 # the picture responses' own policy


def test_b33_a_second_written_fix_at_the_same_moment_gets_the_plain_message_and_one_notice(portal, monkeypatch):
    import sqlite3, sys
    from studyportal import db as DB
    p = portal; tid = p.ids["evaluated"]
    p.con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('show_results', '1')"); p.con.commit()
    qid = p.one("SELECT r.question_id FROM responses r JOIN questions q ON q.id = r.question_id WHERE r.attempt_id = ? AND r.marks < q.marks "
                "ORDER BY r.question_id LIMIT 1", (tid,))[0]
    s = p.client("student"); token = s.csrf(f"/attempt/{tid}/fix/{qid}")
    notices = p.one("SELECT COUNT(*) FROM notifications")[0]
    real = DB.now; fired = []
    def now_with_a_second_request(*a, **k):
        if not fired and sys._getframe(1).f_code.co_name == "fix_it":
            fired.append(1); c = sqlite3.connect(p.db_path, timeout=10)
            c.execute("INSERT INTO corrections(attempt_id, question_id, student_id, answer, state, lost, created_at) VALUES (?,?,?,?,?,?,?)",
                      (tid, qid, p.ids["student"], "B", "waiting", 1, real()))
            c.commit(); c.close()
        return real(*a, **k)
    monkeypatch.setattr(DB, "now", now_with_a_second_request)
    r = s.post(f"/attempt/{tid}/fix/{qid}", {"csrf": token, "answer": "B"}, follow=False)
    assert fired and r.status_code in (302, 303)
    monkeypatch.setattr(DB, "now", real)
    assert "already been fixed or its answer shown" in text(s.get(r.headers["Location"]))
    assert p.one("SELECT COUNT(*) FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, qid))[0] == 1
    assert p.one("SELECT COUNT(*) FROM notifications")[0] == notices                # no second 'fixed an answer' notice from the lost request


# ------------------------------------------------------------------------------------------------ B34 (SD-041): stopping the background task stops the whole portal
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_b34_the_server_ends_as_soon_as_its_supervisor_ends():
    import subprocess, sys, threading
    import serve
    sup = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    gone = threading.Event()
    try:
        assert serve.exit_with_supervisor(sup.pid, on_gone=gone.set, poll=0.1) is not None
        assert not gone.wait(1.5), "the server must keep serving while its supervisor runs"
        sup.kill(); sup.wait(timeout=30)                                  # ended the way stopping a task ends it
        assert gone.wait(15), "the server must end as soon as its supervisor ends"
    finally:
        if sup.poll() is None: sup.kill()


def test_b34_a_server_started_without_a_supervisor_watches_nothing(monkeypatch):
    import serve
    for k in ("STUDENTDESK_SUPERVISOR_PID", "STUDYDESK_SUPERVISOR_PID"): monkeypatch.delenv(k, raising=False)
    never = lambda: pytest.fail("a server nobody supervises must not end by itself")
    assert serve.exit_with_supervisor(on_gone=never) is None
    assert serve.exit_with_supervisor("not-a-number", on_gone=never) is None and serve.exit_with_supervisor(0, on_gone=never) is None


def test_b34_run_py_tells_the_server_which_process_is_its_supervisor(monkeypatch):
    import run
    seen = {}

    class Child:
        def __init__(self, args, env=None, **k): seen.update(args=args, env=env)
        def wait(self): return 0                                           # the server ended normally, so run.py ends too
    monkeypatch.setattr(run.subprocess, "Popen", Child)
    run.main()
    assert seen["args"][-1].endswith("serve.py") and seen["env"]["STUDENTDESK_SUPERVISOR_PID"] == str(os.getpid())


def test_b34_listeners_are_read_from_netstat_whatever_language_windows_uses():
    from studyportal import launcher
    out = "\n".join(["Aktive Verbindungen", "", "  Proto  Lokale Adresse         Remoteadresse          Status           PID",
                     "  TCP    0.0.0.0:5057           0.0.0.0:0              ABHÖREN          4242",
                     "  TCP    127.0.0.1:5057         127.0.0.1:61000        HERGESTELLT      4242",
                     "  TCP    127.0.0.1:61000        127.0.0.1:5057         HERGESTELLT      777",
                     "  TCP    0.0.0.0:50570          0.0.0.0:0              ABHÖREN          888",
                     "  TCP    [::]:5057              [::]:0                 ABHÖREN          4243",
                     "  UDP    0.0.0.0:5057           *:*                                     999"])
    assert launcher.listeners(out, 5057) == {4242, 4243}
    assert launcher.listeners("", 5057) == set() and launcher.listeners(None, 5057) == set()


def task_portal(tmp_path, monkeypatch, listening, refuse=False):
    """A portal answering on 5999 that start_portal.bat didn't start (no portal.pid), whose serve.py wrote server.pid (process 4242, supervisor 4141)."""
    import json, types
    from studyportal import config, launcher
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path)); monkeypatch.setenv("PORTAL_PORT", "5999")
    with open(os.path.join(str(tmp_path), "server.pid"), "w") as f: json.dump({"pid": 4242, "supervisor": 4141, "port": 5999}, f)
    state, calls = {"up": True}, []

    def run(args, **k):
        calls.append(list(args))
        if not refuse: state["up"] = False
        return types.SimpleNamespace(returncode=128 if refuse else 0, stdout="", stderr="ERROR: Access is denied." if refuse else "")
    monkeypatch.setattr(launcher.subprocess, "run", run)
    monkeypatch.setattr(launcher, "alive", lambda pid: state["up"] and pid in (4242, 4141))
    monkeypatch.setattr(launcher, "answering", lambda *a, **k: state["up"])
    monkeypatch.setattr(launcher, "listening_pids", lambda port: listening)
    monkeypatch.setattr(launcher.time, "sleep", lambda s: None)
    return calls


@pytest.mark.parametrize("listening", [{9999}, set(), None], ids=["another-program", "nobody", "cannot-tell"])
def test_b34_a_stale_server_pid_never_stops_another_program(tmp_path, monkeypatch, capsys, listening):
    from studyportal import launcher
    calls = task_portal(tmp_path, monkeypatch, listening)
    assert launcher.stop_server(confirm=False) == 1
    assert "Stop-ScheduledTask" in capsys.readouterr().out
    assert not [c for c in calls if c and c[0] == "taskkill"], "nothing may be stopped unless the process on the port is the one server.pid names"


def test_b34_stop_server_stops_the_background_tasks_portal_supervisor_first(tmp_path, monkeypatch, capsys):
    from studyportal import launcher
    calls = task_portal(tmp_path, monkeypatch, {4242})
    assert launcher.stop_server(confirm=False) == 0
    assert "The portal has stopped." in capsys.readouterr().out
    assert calls[0] == ["taskkill", "/PID", "4141", "/T", "/F"], "run.py first, with everything it started, or it would start the server again"
    assert not os.path.exists(os.path.join(str(tmp_path), "server.pid"))


def test_b34_stop_server_asks_first_and_says_when_windows_refuses(tmp_path, monkeypatch, capsys):
    import builtins
    from studyportal import launcher
    calls = task_portal(tmp_path, monkeypatch, {4242}, refuse=True)
    monkeypatch.setattr(builtins, "input", lambda prompt="": "no")
    assert launcher.stop_server(confirm=True) == 1 and "Not stopped." in capsys.readouterr().out and not calls
    assert launcher.stop_server(confirm=False) == 1
    out = capsys.readouterr().out
    assert calls and "administrator" in out and "stop_portal.bat" in out and "has stopped" not in out
    assert os.path.exists(os.path.join(str(tmp_path), "server.pid")), "kept while the portal still runs, so the next try can find it"


def test_b34_server_pid_is_never_copied_to_a_new_data_folder(tmp_path):
    from studyportal import datafolder
    src = tmp_path / "StudyDesk"; (src / "media").mkdir(parents=True)
    (src / "server.pid").write_text("{}"); (src / "portal.pid").write_text("{}"); (src / "media" / "a.png").write_bytes(b"x")
    files = [f for f, _ in datafolder._walk(str(src))[1]]
    assert os.path.join("media", "a.png") in files and "server.pid" not in files and "portal.pid" not in files
    assert '"server.pid"' in open(os.path.join(HERE, "install_autostart.ps1"), encoding="utf-8").read()


@pytest.mark.skipif(os.name != "nt", reason="the background task, netstat and taskkill are Windows")
def test_b34_stop_server_stops_a_portal_started_like_the_background_task(tmp_path):
    import json, socket, subprocess, sys, time
    from studyportal import launcher
    data = tmp_path / "data"; data.mkdir()
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    env = dict(os.environ, STUDENTDESK_DATA=str(data), STUDYDESK_DATA=str(data), PYTHONDONTWRITEBYTECODE="1", STUDYDESK_NO_THREADS="1")
    made = subprocess.run([sys.executable, "-c",
                           "import os, sys; sys.path.insert(0, os.getcwd()); from studyportal.app import create_app; from studyportal import db; "
                           "p = os.path.join(os.environ['STUDYDESK_DATA'], 'portal.db'); create_app(p); c = db.connect(p); "
                           f"db.set_setting(c, 'port', '{port}', p); db.set_setting(c, 'bind_host', '127.0.0.1', p); c.commit()"],
                          cwd=HERE, env=env, capture_output=True, text=True, timeout=300)
    assert made.returncode == 0, made.stderr[-800:]
    top = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py")], cwd=HERE, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)   # what the task runs
    try:
        for _ in range(120):
            if launcher.answering(port) and (data / "server.pid").exists(): break
            time.sleep(0.5)
        else:
            pytest.fail("the portal didn't start")
        srv = json.loads((data / "server.pid").read_text(encoding="utf-8"))
        assert srv["pid"] in launcher.listening_pids(port) and srv["supervisor"] and not (data / "portal.pid").exists()
        r = subprocess.run([sys.executable, "manage.py", "stop-server", "--yes"], cwd=HERE, env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0 and "The portal has stopped." in r.stdout, r.stdout + r.stderr
        top.wait(timeout=30)                                               # the task's own process ends too, so the task shows as stopped
        assert not launcher.answering(port) and not launcher.alive(srv["pid"]) and not (data / "server.pid").exists()
    finally:
        if top.poll() is None: subprocess.run(["taskkill", "/PID", str(top.pid), "/T", "/F"], capture_output=True)


def test_b34_the_uninstall_scripts_check_the_portal_really_stopped():
    def read(n): return open(os.path.join(HERE, n), encoding="utf-8").read()
    ua = read("uninstall_autostart.ps1")
    stop, check = ua.index("stop-server --yes"), ua.index("server-status")
    assert ua.index("Unregister-ScheduledTask") < stop < check < ua.index("but it is still running now") < ua.index('Write-Host "The portal no longer starts at boot. Its data')
    up = read("uninstall_portal.ps1")
    check, refuse = up.index("server-status"), up.index("so nothing has been deleted")
    assert check < refuse < up.index("Unregister-ScheduledTask") and refuse < up.index("purge-data") and refuse < up.index("Remove-Item")
    done = up.index('"Student Desk has been removed from this laptop, with all its data."')
    tail = up[up.index("purge-data"):done]
    assert "$Left = @($Places | Where-Object { Test-Path $_ }" in tail and "$Kept" in tail and "if ($Left.Count)" in tail and "exit 1" in tail


# ---------------------------------------------------------------- V38-B48 (SD-043): writes made before a page is built are saved at once,
# so the page is never built holding the database's write lock (other requests waited behind it, then failed with 'database is locked')
def can_write_now(db_path):
    import sqlite3
    other = sqlite3.connect(db_path, timeout=0.5)
    try:
        other.execute("BEGIN IMMEDIATE"); other.rollback(); return True
    except sqlite3.OperationalError as e:
        return str(e)
    finally:
        other.close()


def started_test(p):
    s = p.client("student"); aid = p.one("SELECT id FROM assessments WHERE kind = 'Activity' AND generated = 0 AND active = 1 ORDER BY id DESC LIMIT 1")[0]
    s.post(f"/start/{aid}", {"csrf": s.csrf("/student")}); tid = p.one("SELECT MAX(id) FROM attempts")[0]
    return s, tid, aid


def test_b48_opening_a_test_the_first_time_doesnt_hold_the_write_lock_while_the_page_is_built(portal, monkeypatch):
    import studyportal.app as A
    p = portal; s, tid, aid = started_test(p)
    p.con.execute("UPDATE attempts SET limit_minutes = NULL WHERE id = ?", (tid,)); p.con.commit()          # as before the test page was first opened
    during = []; real = A.render_template
    def spy(name, *a, **k):
        if name == "take.html": during.append(can_write_now(p.db_path))
        return real(name, *a, **k)
    monkeypatch.setattr(A, "render_template", spy)
    r = s.get(f"/attempt/{tid}")
    assert r.status_code == 200 and during == [True], during
    assert p.one("SELECT limit_minutes FROM attempts WHERE id = ?", (tid,))[0] is not None                  # the timer is still fixed when it's first opened
    during.clear(); r = s.get(f"/attempt/{tid}")
    assert r.status_code == 200 and during == [True], during


def test_b48_the_last_seen_time_is_kept_even_when_the_page_then_fails(portal, monkeypatch):
    import datetime
    import studyportal.app as A
    p = portal; s = p.client("student"); sid = p.ids["student"]
    away = (timekeeper.now() - datetime.timedelta(minutes=2)).isoformat(sep=" ", timespec="seconds")
    p.con.execute("UPDATE sessions SET last_seen = ? WHERE user_id = ?", (away, sid)); p.con.commit()
    real = A.render_template; calls = []
    def broken(*a, **k):
        calls.append(a[0] if a else "")
        if len(calls) == 1: raise RuntimeError("the page failed while it was being built")
        return real(*a, **k)
    monkeypatch.setattr(A, "render_template", broken)
    r = s.get("/student")
    assert r.status_code == 500 and calls, (r.status_code, calls)
    assert p.one("SELECT MAX(last_seen) FROM sessions WHERE user_id = ?", (sid,))[0] > away                 # saved before the page was built, so not rolled back


def test_b48_the_pages_own_signed_in_check_still_isnt_counted_as_activity(portal):
    import datetime
    p = portal; s = p.client("student"); sid = p.ids["student"]
    away = (timekeeper.now() - datetime.timedelta(minutes=2)).isoformat(sep=" ", timespec="seconds")
    p.con.execute("UPDATE sessions SET last_seen = ? WHERE user_id = ?", (away, sid)); p.con.commit()
    s.c.get("/student", headers={"X-Session-Check": "1"}, environ_base=s.env())
    assert p.one("SELECT MAX(last_seen) FROM sessions WHERE user_id = ?", (sid,))[0] == away
    s.get("/student")
    assert p.one("SELECT MAX(last_seen) FROM sessions WHERE user_id = ?", (sid,))[0] > away


# ---------------------------------------------------------------- V38-B49 (SD-044): odd per-question times from the test page never end in a 500
def open_test_page(p):
    s, tid, aid = started_test(p)
    q = p.one("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (aid,))[0]
    token = re.search(r'data-csrf="([0-9a-f]+)"', text(s.get(f"/attempt/{tid}"))).group(1)
    return s, tid, q, token


@pytest.mark.parametrize("value", ["Infinity", "-Infinity", "1e400", "NaN", '"abc"', "{}", "[1]"])
def test_b49_a_save_with_seconds_that_arent_a_number_still_saves_the_answer(portal, value):
    p = portal; s, tid, q, token = open_test_page(p)
    r = s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{q}": "kept", "active": "30", "qtimes": '{"%d": %s}' % (q, value)}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 200 and r.get_json()["ok"], (r.status_code, text(r)[:300])
    assert tuple(p.one("SELECT answer, COALESCE(time_spent, 0) FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))) == ("kept", 0)


def test_b49_a_save_with_deeply_nested_times_still_saves_the_answer(portal):
    p = portal; s, tid, q, token = open_test_page(p)
    r = s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{q}": "kept", "active": "30", "qtimes": "[" * 50000}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 200 and r.get_json()["ok"], (r.status_code, text(r)[:300])
    assert p.one("SELECT answer FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] == "kept"


def test_b49_a_save_still_records_real_times_including_numbers_sent_as_text(portal):
    p = portal; s, tid, q, token = open_test_page(p)
    r = s.post(f"/attempt/{tid}/save", {"csrf": token, f"q{q}": "kept", "active": "30", "qtimes": '{"%d": "45"}' % q}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 200 and r.get_json()["ok"]
    assert p.one("SELECT time_spent FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] == 45
    assert p.one("SELECT active_seconds FROM attempts WHERE id = ?", (tid,))[0] >= 30


@pytest.mark.parametrize("raw", ['{"active": Infinity}', '{"active": 10, "idle": 1e400}', '{"active": -Infinity}', '{"q": {"%(q)d": Infinity}}',
                                 '{"qi": {"%(q)d": 1e400}}', "[" * 50000, '"text"', "5", "null"])
def test_b49_a_heartbeat_with_odd_json_is_ignored_and_the_next_real_one_counts(portal, raw):
    p = portal; s, tid, q, token = open_test_page(p)
    body = raw % {"q": q} if "%(q)d" in raw else raw
    r = s.c.post(f"/attempt/{tid}/heartbeat", data=body, content_type="application/json", headers={"X-CSRF": token}, environ_base=s.env())
    assert r.status_code in (200, 400), (r.status_code, r.get_data(as_text=True)[:300])
    assert p.one("SELECT COALESCE(MAX(time_spent), 0) FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] < 6 * 3600          # no row yet, or nothing counted
    r = s.c.post(f"/attempt/{tid}/heartbeat", json={"active": 20, "idle": 5, "q": {str(q): 20}, "qi": {str(q): 5}}, headers={"X-CSRF": token}, environ_base=s.env())
    assert r.status_code == 200 and r.get_json()["ok"]
    assert p.one("SELECT time_spent FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] >= 20


@pytest.mark.parametrize("data", ["5", "[1, 2]", '"text"', "[" * 50000])
def test_b49_a_heartbeat_sent_as_a_form_that_isnt_an_object_is_ignored(portal, data):
    p = portal; s, tid, q, token = open_test_page(p)
    r = s.c.post(f"/attempt/{tid}/heartbeat", data={"data": data}, headers={"X-CSRF": token}, environ_base=s.env())
    assert r.status_code in (200, 400), (r.status_code, r.get_data(as_text=True)[:300])
    r = s.c.post(f"/attempt/{tid}/heartbeat", data={"data": '{"active": 20, "q": {"%d": 20}}' % q}, headers={"X-CSRF": token}, environ_base=s.env())
    assert r.status_code == 200 and r.get_json()["ok"]
    assert p.one("SELECT time_spent FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q))[0] >= 20


def lock_while_building(app, db_path):
    """Records, for every page template rendered, whether another program could take the write lock at that moment."""
    from flask import before_render_template
    seen = []
    def check(sender, template, context, **extra): seen.append((template.name, can_write_now(db_path)))
    before_render_template.connect(check, app)
    return seen, lambda: before_render_template.disconnect(check, app)


def test_b48_the_result_page_doesnt_hold_the_write_lock_while_it_is_built(portal):
    p = portal; s = p.client("student"); sid = p.ids["student"]; tid = p.ids["evaluated"]
    db.notify(p.con, "Your work was marked", f"/attempt/{tid}/summary", student_id=sid, audience="all"); p.con.commit()
    seen, stop = lock_while_building(p.app, p.db_path)
    try:
        r = s.get(f"/attempt/{tid}/summary")
    finally:
        stop()
    pages = [ok for name, ok in seen if name == "summary.html"]
    assert r.status_code == 200 and pages == [True], seen
    assert p.one("SELECT COUNT(*) FROM notifications WHERE link LIKE ? AND seen = 0", (f"/attempt/{tid}/summary%",))[0] == 0      # still marked seen


def test_b48_clearing_finished_notices_doesnt_hold_the_write_lock_while_the_page_is_built(portal):
    p = portal; s = p.client("parent"); sid = p.ids["student"]; tid = p.ids["evaluated"]
    db.notify(p.con, "Waiting for you to mark", f"/parent/attempt/{tid}", student_id=sid, audience="parents"); p.con.commit()
    seen, stop = lock_while_building(p.app, p.db_path)
    try:
        r = s.get("/parent")
    finally:
        stop()
    assert r.status_code == 200 and seen and all(ok is True for name, ok in seen), seen
    assert p.one("SELECT COUNT(*) FROM notifications WHERE link = ? AND seen = 0", (f"/parent/attempt/{tid}",))[0] == 0          # an evaluated attempt's notice is still cleared



@pytest.mark.parametrize("role", ["student", "parent", "admin"])
def test_b48_no_page_linked_from_home_is_built_holding_the_write_lock(portal, role):
    p = portal; s = p.client(role)
    home = text(s.get("/"))
    links = sorted({h for h in re.findall(r'href="(/[^"#?]*)', home) if not h.startswith(("/static", "/media", "/logout"))})[:60]
    assert len(links) >= 5, links
    seen, stop = lock_while_building(p.app, p.db_path)
    held = []
    try:
        for link in links:
            seen.clear(); r = s.get(link)
            held += [(link, name, ok) for name, ok in seen if ok is not True]
            assert r.status_code < 500, (link, r.status_code)
    finally:
        stop()
    assert not held, held


# ---------------------------------------------------------------------------------------------- V38-B50 (SD-045): the error log is read once per page view
def count_log_reads(monkeypatch):
    """Every read of the error log's files (problems.entries) from now on, as (first day, last day)."""
    from studyportal import problems
    reads = []; real = problems.entries
    def counting(*a, **k):
        reads.append(a[1:]); return real(*a, **k)
    monkeypatch.setattr(problems, "entries", counting)
    return reads


def error_notices(p, n, days_ago=0, title="Load test failure"):
    """n serious errors from days_ago days back, each with the admin notice the portal sends for one. Returns their ids."""
    import datetime
    from studyportal import problems, timekeeper
    data = p.app.config["PATHS"]["data"]; when = (timekeeper.now() - datetime.timedelta(days=days_ago)).replace(microsecond=0); out = []
    for i in range(n):
        eid = problems.record(data, "system", f"{title} {i}", technical="OperationalError: database is locked", area="LOAD", ts=when)
        assert eid
        db.notify(p.con, f"Problem: {title} {i}. See Admin > Error log ({eid}).", "/admin/errors", audience="admin", ref=f"err:{eid}"); out.append(eid)
    p.con.commit()
    return out


def test_b50_unread_error_notices_from_several_days_read_each_day_once_per_page_view(portal, monkeypatch):
    p = portal
    for d in (0, 1, 3): error_notices(p, 15, d)
    s = p.client("student"); reads = count_log_reads(monkeypatch)
    assert s.get("/student").status_code == 200
    assert len(reads) == len(set(reads)) <= 3 and all(a == b for a, b in reads), reads          # 45 notices: each of the 3 days read once
    assert p.one("SELECT COUNT(*) FROM notifications WHERE ref LIKE 'err:%' AND seen = 0")[0] == 45


def test_b50_notices_about_acknowledged_errors_still_clear_themselves_and_the_rest_stay(portal):
    from studyportal import problems
    p = portal; data = p.app.config["PATHS"]["data"]
    done = error_notices(p, 5, 0, "Backup failure"); left = error_notices(p, 5, 1, "Email failure")
    problems.set_state(data, problems.get(data, done[0])["code"], "acknowledged", "admin")
    assert p.client("parent").get("/parent").status_code == 200
    seen = {r[0]: r[1] for r in p.q("SELECT ref, seen FROM notifications WHERE ref LIKE 'err:%'")}
    assert [seen[f"err:{e}"] for e in done] == [1] * 5 and [seen[f"err:{e}"] for e in left] == [0] * 5, seen


@pytest.mark.parametrize("path, shown", [("/admin", "3 problems in the error log this week to review"), ("/admin/health", "3 problems this week not yet acknowledged"),
                                         ("/notifications", "3 problems in the error log this week to review"), ("/admin/users", "")])
def test_b50_admin_pages_read_the_weeks_error_log_once_and_still_count_it(portal, monkeypatch, path, shown):
    p = portal; error_notices(p, 3, 1)
    p.con.execute("UPDATE notifications SET seen = 1 WHERE ref LIKE 'err:%'"); p.con.commit()
    s = p.client("admin"); reads = count_log_reads(monkeypatch)
    r = s.get(path)
    assert r.status_code == 200 and len(reads) <= 1, reads                                     # the menu's task count, the page's own counts and Health share one read
    assert shown in main_text(r)


def test_b50_within_one_page_view_new_and_deleted_errors_are_seen_and_changing_an_entry_changes_nothing_stored(portal):
    import datetime
    from studyportal import problems, timekeeper
    p = portal; data = p.app.config["PATHS"]["data"]; week = (timekeeper.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
    eid = error_notices(p, 2, 0)[0]
    old = problems.record(data, "system", "Old failure", area="LOAD", ts=(timekeeper.now() - datetime.timedelta(days=400)).replace(microsecond=0))
    with p.app.test_request_context("/admin"):
        n = problems.count(data, week)
        e = problems.get(data, eid); e["title"] = "changed"; problems.search(data, d1=week)[0]["title"] = "changed too"
        assert problems.get(data, eid)["title"] != "changed" and all(x["title"] != "changed too" for x in problems.search(data, d1=week))
        assert problems.record(data, "system", "Another failure", area="LOAD")
        assert problems.count(data, week) == n + 1                                                # an error recorded during the page view is counted by the rest of it
        assert problems.get(data, old) and any(x["id"] == old for x in problems.search(data))
        assert problems.prune_reports(data, 182) >= 1
        assert problems.get(data, old) is None and not any(x["id"] == old for x in problems.search(data))    # deleted days are gone for the rest of it too


def test_b50_outside_a_page_view_every_read_of_the_error_log_is_fresh(portal, monkeypatch):
    import datetime
    from studyportal import problems, timekeeper
    p = portal; data = p.app.config["PATHS"]["data"]; week = (timekeeper.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
    eid = error_notices(p, 1, 0)[0]; reads = count_log_reads(monkeypatch)
    n = problems.count(data, week); assert problems.get(data, eid)
    problems.record(data, "system", "Background failure", area="LOAD")
    assert problems.count(data, week) == n + 1 and problems.get(data, eid) and len(reads) == 4          # 2 counts, 2 look-ups: background jobs never use a page view's copy


def test_b50_the_error_logs_status_finds_the_newest_entry_reading_only_the_end_of_the_file(tmp_path, monkeypatch):
    import datetime, json
    from studyportal import problems
    d = str(tmp_path); f = problems.folder(d); os.makedirs(f)
    def same():
        assert problems._newest(d) == next(problems.entries(d), None)
    same()                                                                                         # nothing yet
    with open(os.path.join(f, "20240101-101010-backup.txt"), "w", encoding="utf-8") as fh: fh.write("Backup failed\nUser: admin\nTraceback...")
    same()                                                                                         # only a version 24 report
    problems.record(d, "system", "First", area="LOAD", ts=datetime.datetime(2026, 12, 10, 9, 0, 0)); same()
    problems.record(d, "system", "Second", area="LOAD", ts=datetime.datetime(2026, 12, 10, 9, 5, 0)); same()
    with open(os.path.join(f, "errors-2026-12-10.jsonl"), "a", encoding="utf-8") as fh: fh.write('not json\n{"no": "id"}\n[1, 2]\n')
    same()                                                                                         # odd last lines are skipped, as entries() skips them
    problems.record(d, "system", "Long", area="LOAD", ts=datetime.datetime(2026, 12, 11, 8, 0, 0), extra={"big": "x" * 200000}); same()   # one line longer than the end read
    with open(os.path.join(f, "errors-2026-12-12.jsonl"), "w", encoding="utf-8") as fh: fh.write("garbage\n")
    same()                                                                                         # a newer day with nothing readable: the day before
    reads = count_log_reads(monkeypatch)
    problems.record(d, "system", "Newest", area="LOAD", ts=datetime.datetime(2026, 12, 12, 7, 0, 0))
    st = problems.status(d)
    assert st["newest"] == "2026-12-12 07:00:00" and reads == []                                   # Health doesn't read the whole newest file for this


# ---------------------------------------------------------------------------------------------- V38-B51 (SD-046): the audit log check doesn't start again on every view
def old_verify(log):
    """AuditLog.verify() as it was before V38-B51 (every line of every day, every time), to compare answers with."""
    import json
    try:
        head_seq, head_hash = json.load(open(log.head_file)); head_seq = int(head_seq); head_hash = str(head_hash)
    except Exception: head_seq = head_hash = None
    prev, n, at_head, last_seq = None, 0, None, None
    for fp in log.files():
        with open(fp, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                n += 1
                try: e = json.loads(line)
                except ValueError: return False, n, f"{os.path.basename(fp)} line {i} is not valid"
                if prev is not None and e.get("prev") != prev: return False, n, f"{os.path.basename(fp)} line {i}: a line before it was removed or changed"
                if log.digest(e.get("prev", ""), e) != e.get("hash"): return False, n, f"{os.path.basename(fp)} line {i} was edited"
                prev = e["hash"]; last_seq = e.get("seq")
                if head_seq is not None and e.get("seq") == head_seq: at_head = e["hash"]
    if n and head_hash:
        if at_head is None:
            if isinstance(last_seq, int) and last_seq < head_seq:
                k = head_seq - last_seq
                return False, n, (f"the newest {k} lines were removed" if k > 1 else "the newest line was removed") + f" (the log last wrote line {head_seq}; the newest left is line {last_seq})"
            return False, n, f"line {head_seq}, the last one the log wrote, is missing: lines were removed or replaced"
        if at_head != head_hash: return False, n, f"line {head_seq}, the last one the log wrote, was replaced"
    return True, n, ""


def old_read(log, d1=None, d2=None, user="", category="", ip="", text="", limit=500):
    """AuditLog.read() as it was before V38-B51 (every line parsed), to compare answers with."""
    import json
    rows = []
    for fp in reversed(log.files(d1, d2)):
        with open(fp, encoding="utf-8") as f: lines = f.readlines()
        for line in reversed(lines):
            try: e = json.loads(line)
            except ValueError: continue
            if user and e.get("user") != user: continue
            if category and e.get("category") != category: continue
            if ip and not str(e.get("ip", "")).startswith(ip): continue
            if text and text.lower() not in json.dumps(e, ensure_ascii=False).lower(): continue
            rows.append(e)
            if len(rows) >= limit: return rows
    return rows


def three_day_log(folder, n=30):
    """An audit log of n lines over two closed days and today, chained as the portal writes it."""
    from studyportal import audit
    log = audit.AuditLog(folder)
    for i in range(n):
        log.write(category="security" if i % 7 == 0 else "firewall" if i % 11 == 0 else "request", action=f"event {i}", detail=f"{i % 10} ms",
                  user=["admin", "student", "Zoë", "security"][i % 4], ip=f"192.0.2.{i % 3}", path="/parent/security" if i % 3 == 0 else f"/x/{i}")
    today = log.files()[-1]; lines = open(today, "rb").read().splitlines(keepends=True); k = n // 3
    with open(os.path.join(folder, "audit-2020-01-01.jsonl"), "wb") as f: f.write(b"".join(lines[:k]))
    with open(os.path.join(folder, "audit-2020-01-02.jsonl"), "wb") as f: f.write(b"".join(lines[k:2 * k]))
    with open(today, "wb") as f: f.write(b"".join(lines[2 * k:]))
    return log


def edit_keeping_size_and_time(fp, line_no, old, new):
    st = os.stat(fp)
    with open(fp, "rb") as f: lines = f.readlines()
    assert len(old) == len(new) and old in lines[line_no]
    lines[line_no] = lines[line_no].replace(old, new, 1)
    with open(fp, "wb") as f: f.writelines(lines)
    os.utime(fp, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert os.stat(fp).st_size == st.st_size and os.stat(fp).st_mtime_ns == st.st_mtime_ns


def rewrite(fp, change):
    with open(fp, "rb") as f: lines = f.readlines()
    with open(fp, "wb") as f: f.writelines(change(lines))


def head_at(log, line_no, fp, bad=False):
    import json
    e = json.loads(open(fp, "rb").readlines()[line_no])
    with open(log.head_file, "w") as f: json.dump([e["seq"], "f" * 64 if bad else e["hash"]], f)


B51_CHANGES = {
    "nothing": (lambda log, d: None, True),
    "more lines today": (lambda log, d: [log.write(category="request", action=f"later {i}") for i in range(3)], True),
    "a closed day's line edited, same size and modified time": (lambda log, d: edit_keeping_size_and_time(log.files()[0], 3, b'"3 ms"', b'"4 ms"'), True),
    "a line edited today": (lambda log, d: edit_keeping_size_and_time(log.files()[-1], 2, b'"2 ms"', b'"5 ms"'), True),
    "the newest line removed": (lambda log, d: rewrite(log.files()[-1], lambda l: l[:-1]), True),
    "a line removed from a closed day": (lambda log, d: rewrite(log.files()[1], lambda l: l[:4] + l[5:]), True),
    "the last line of a closed day removed": (lambda log, d: rewrite(log.files()[1], lambda l: l[:-1]), True),
    "a whole closed day removed": (lambda log, d: os.remove(log.files()[1]), True),
    "the oldest day removed (as pruning does)": (lambda log, d: os.remove(log.files()[0]), True),
    "a blank line added to a closed day": (lambda log, d: rewrite(log.files()[0], lambda l: l[:2] + [b"\r\n"] + l[2:]), True),
    "the saved head moved into a closed day": (lambda log, d: head_at(log, 4, log.files()[0]), True),
    "the saved head's line replaced": (lambda log, d: head_at(log, -1, log.files()[-1], bad=True), True),
    "a half-written line at the end of today": (lambda log, d: open(log.files()[-1], "ab").write(b'{"ts": "2026-'), True),
    "a line that isn't an object": (lambda log, d: rewrite(log.files()[1], lambda l: l[:3] + [b"[1, 2]\r\n"] + l[3:]), False),     # the old check ended in an error (500) here
    "bytes that aren't UTF-8": (lambda log, d: rewrite(log.files()[0], lambda l: l[:1] + [b"\xff\xfe\r\n"] + l[1:]), False),       # the old check ended in an error (500) here
}


@pytest.mark.parametrize("change", list(B51_CHANGES))
def test_b51_the_audit_log_check_gives_the_same_answer_as_checking_every_line(tmp_path, change):
    do, old_ok = B51_CHANGES[change]
    log = three_day_log(str(tmp_path))
    assert log.verify() == (True, 30, "") == old_verify(log)                    # the first check reads every line and remembers each file
    do(log, str(tmp_path))
    got = log.verify()
    assert got == log.verify(fresh=True) and got == log.verify(), (change, got)
    if old_ok: assert got == old_verify(log), (change, got, old_verify(log))
    if change not in ("nothing", "more lines today", "the oldest day removed (as pruning does)", "the saved head moved into a closed day"): assert got[0] is False, (change, got)


def test_b51_a_second_check_hashes_only_the_lines_added_since_and_fresh_checks_them_all(tmp_path, monkeypatch):
    from studyportal import audit
    log = three_day_log(str(tmp_path), 300); assert log.verify()[0]
    hashed = []; real = audit.AuditLog.digest
    monkeypatch.setattr(audit.AuditLog, "digest", staticmethod(lambda prev, e: hashed.append(1) or real(prev, e)))
    assert log.verify() == (True, 300, "") and hashed == []
    for i in range(5): log.write(category="request", action=f"later {i}")
    hashed.clear(); assert log.verify() == (True, 305, "") and len(hashed) == 5                    # only the new lines
    hashed.clear(); assert log.verify(fresh=True) == (True, 305, "") and len(hashed) == 305         # the button and downloads check every line
    os.remove(log.files()[0]); hashed.clear()
    assert log.verify() == (True, 205, "") and hashed == [] and len(log._checked) == 2               # a pruned day is forgotten


@pytest.mark.parametrize("kw", [dict(category="security", limit=15), dict(category="firewall", limit=60), dict(user="admin", limit=7), dict(user="security", limit=50),
                                dict(user="Zoë", limit=50), dict(category="security", user="student"), dict(category="request", ip="192.0.2.1", limit=4),
                                dict(category="security", d1="2020-01-02", d2="2020-01-02"), dict(text="EVENT 1", limit=5), dict(limit=8)])
def test_b51_reading_the_latest_events_gives_the_same_entries_and_parses_only_lines_that_can_match(tmp_path, monkeypatch, kw):
    import json
    from studyportal import audit
    log = three_day_log(str(tmp_path), 60)
    with open(log.files()[0], "ab") as f: f.write(b'not json "security"\r\n')
    want = old_read(log, **kw)
    parsed = []
    monkeypatch.setattr(audit, "json", type("J", (), {"loads": staticmethod(lambda s, *a, **k: parsed.append(1) or json.loads(s, *a, **k)), "dumps": staticmethod(json.dumps), "load": staticmethod(json.load), "dump": staticmethod(json.dump)}))
    assert log.read(**kw) == want and (want or kw.get("d1"))
    if kw.get("category") == "security" and "user" not in kw and "d1" not in kw:
        assert len(parsed) < 30, len(parsed)                                                       # 60 lines: only those holding "security" are parsed


def test_b51_the_security_page_finds_an_edit_that_keeps_the_size_and_time_and_the_check_button_reads_every_line(portal, monkeypatch):
    from studyportal import audit
    p = portal; aud = p.app.config["AUDIT"]
    aud.write(category="security", action="Signed in from a new device", detail="B51 check", user="admin")
    s = p.client("admin")
    r = s.get("/parent/security"); body = text(r)
    assert r.status_code == 200 and re.search(r'<li class="ok"><span class="pen">[^<]*</span> Audit log intact', body) and "Signed in from a new device" in body
    lines = sum(len(open(fp, "rb").readlines()) for fp in aud.files())
    fp = aud.files()[0]
    edit_keeping_size_and_time(fp, 0, b'"seq": 1,', b'"seq": 7,')
    r = s.get("/parent/security")
    assert re.search(r'<li class="todo"><span class="pen">[^<]*</span> Audit log intact', text(r)), "an edit that keeps the size and time isn't reported"
    hashed = []; real = audit.AuditLog.digest
    monkeypatch.setattr(audit.AuditLog, "digest", staticmethod(lambda prev, e: hashed.append(1) or real(prev, e)))
    r = s.get("/parent/audit?verify=1")
    assert r.status_code == 200 and "line 1 was edited" in text(r) and len(hashed) >= 1
    edit_keeping_size_and_time(fp, 0, b'"seq": 7,', b'"seq": 1,'); hashed.clear()
    r = s.get("/parent/audit?verify=1")
    assert "no edits or deletions found" in text(r) and len(hashed) >= lines                        # the button checks every line again


# ---------------------------------------------------------------------------------------------- V38-B52 (SD-047): Admin > Versions on a phone
def saved_versions_and_a_question_version(p, backup_name=""):
    """Two saved program versions (as two upgrades leave them) and a second version of one test (as uploading it again does)."""
    import json
    from studyportal import versions
    store = versions.store(p.app.config["PATHS"]["data"])
    for name, ver, saved in (("37.0-20261216-170809", "37.0", "2026-12-16T17:08:09"), ("37.1-20261216-171650", "37.1", "2026-12-16T17:16:50")):
        os.makedirs(os.path.join(store, name), exist_ok=True)
        with open(os.path.join(store, name, "version.json"), "w") as f:
            json.dump({"version": ver, "saved": saved, "data_backup": backup_name or f"StudyDesk-backup-{name[5:]}-before-upgrade-from-{ver}.zip"}, f)
    a = p.one("SELECT * FROM assessments WHERE generated = 0 AND active = 1 ORDER BY id LIMIT 1")
    cols = [r[1] for r in p.q("PRAGMA table_info(assessments)") if r[1] not in ("id", "uid")]
    row = {c: a[c] for c in cols} | {"active": 0, "code": f"{a['code']} (replaced 2026-12-16 16:06, upload)", "created_at": "2026-12-16 16:06:00"}
    p.con.execute(f"INSERT INTO assessments({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())); p.con.commit()
    return a["code"]


def test_b52_every_table_on_admin_versions_sits_in_a_box_that_scrolls_sideways(portal):
    p = portal; saved_versions_and_a_question_version(p)
    aud = p.client(); aud.login("auditor", "Audit-Pass-2026x")
    for s in (p.client("admin"), aud):
        html = text(s.get("/admin/versions"))
        assert "37.0-20261216-170809" in html and ("Use this version" in html or "earlier" in html)
        tables = len(re.findall(r'<table class="data', html)); boxed = len(re.findall(r'<div class="tscroll"><table class="data', html))
        assert tables >= 2 and boxed == tables, (tables, boxed)


# ------------------------------------------------------------------------------------------------ B54 (SD-049): one flood, one block rule
FLOOD_IP = "192.0.2.54"                                                          # a documentation address (counts as the internet)


def test_b54_a_flood_at_once_blocks_the_address_with_one_rule_one_audit_line_one_notice_and_one_email(portal, monkeypatch):
    """Through the real request path: three requests from one address, all past the flood limit, look for a block rule at the same
    moment. One rule is added, with one audit line, one 'Security: blocked' notice and one alert email; the others see it and add nothing."""
    import sys
    import threading
    from studyportal import mailer, security
    p = portal
    for k, v in {"fw_enabled": "1", "fw_mode": "open", "fw_rate_per_min": "1", "alert_ban": "1", "smtp_host": "smtp.example.com",
                 "smtp_user": "u", "smtp_password": "p", "smtp_from": "portal@example.com"}.items():
        p.con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
    p.con.execute("UPDATE users SET email = 'admin@example.com' WHERE username = 'admin'"); p.con.commit()
    sent = []
    monkeypatch.setattr(mailer, "send_in_background", lambda s, to, subject, body, *a, **k: sent.append(subject))
    real = security.matching_rule; gate = threading.Barrier(3, timeout=3)

    def looked(con, ip, action):
        r = real(con, ip, action)
        if sys._getframe(1).f_code.co_name == "ban":                             # only the look that decides whether to add the rule
            try: gate.wait()
            except threading.BrokenBarrierError: pass                            # a portal that makes them take turns doesn't wait for the others
        return r
    monkeypatch.setattr(security, "matching_rule", looked)
    c = p.client()
    for _ in range(3): c.get("/login", ip=FLOOD_IP)                              # 1 a minute allowed: the 2nd and 3rd are slowed down, not blocked
    assert p.one("SELECT COUNT(*) FROM ip_rules WHERE cidr = ?", (FLOOD_IP,))[0] == 0
    codes = []

    def one_request():
        codes.append(p.client().get("/login", ip=FLOOD_IP).status_code)          # 4th, 5th and 6th in the minute: past 3 times the limit
    ts = [threading.Thread(target=one_request) for _ in range(3)]
    for t in ts: t.start()
    for t in ts: t.join(60)
    assert sorted(codes) == [429, 429, 429]
    rules = p.q("SELECT note, source FROM ip_rules WHERE cidr = ? AND action = 'block'", (FLOOD_IP,))
    assert len(rules) == 1, f"{len(rules)} block rules for one flood: an admin has to remove the address {len(rules)} times"
    assert "requests in a minute (flood)" in rules[0]["note"] and rules[0]["source"] == "auto"
    aud = p.app.config["AUDIT"]
    lines = [e for e in aud.read(category="firewall", limit=1000) if str(e.get("action", "")).startswith("Blocked address")]
    assert len(lines) == 1, [e.get("action") for e in lines]
    notices = p.q("SELECT text FROM notifications WHERE text LIKE ?", (f"Security: blocked {FLOOD_IP}%",))
    assert len(notices) == 1, [n["text"] for n in notices]
    assert len([s for s in sent if f"blocked {FLOOD_IP}" in s]) == 1, sent
    assert c.get("/login", ip=FLOOD_IP).status_code == 403                      # and the address is blocked


def test_b54_a_ban_that_finds_the_address_blocked_gives_the_write_lock_back_and_never_commits_the_callers_work(portal):
    """ban now takes the write lock before it looks. When the address is already blocked and ban opened that transaction itself, it gives
    the lock back at once (the request may go on to build a page, SD-043); inside the caller's own transaction it commits nothing."""
    import sqlite3
    from studyportal import security
    path = portal.app.config["DB_PATH"]; ip = "192.0.2.55"
    con = db.connect(path); other = sqlite3.connect(path, timeout=0)
    try:
        assert security.ban(con, ip, 60, "B54 check") is True and con.in_transaction; con.commit()
        assert security.ban(con, ip, 60, "B54 check") is False
        assert not con.in_transaction
        other.execute("BEGIN IMMEDIATE"); other.execute("UPDATE settings SET value = value WHERE key = 'portal_name'"); other.commit()   # not 'database is locked'
        con.execute("INSERT INTO settings(key, value) VALUES ('b54_mark', '1')")                                # the caller's own unsaved work
        assert security.ban(con, ip, 60, "B54 check") is False and con.in_transaction                           # still the caller's to save or undo
        assert security.ban(con, "192.0.2.56", 60, "B54 check") is True
        con.rollback()
        assert con.execute("SELECT COUNT(*) FROM settings WHERE key = 'b54_mark'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM ip_rules WHERE cidr = '192.0.2.56'").fetchone()[0] == 0        # the rule is saved with the request's work, as before
        assert con.execute("SELECT COUNT(*) FROM ip_rules WHERE cidr = ?", (ip,)).fetchone()[0] == 1
    finally: other.close(); con.close()
