"""38.0, R1: grading feedback and review.

Reasons for each mark lost (deductions), model answers, one review page for every way of marking, the marking history,
attempt counts that count handed-in work only, the student's searchable past attempts, the configurable confidence choices,
and the Excel round trip with Claude (format 3, still reading format 2 files).
Regressions: V38-B6 (marks-ready notices went to every family), V38-B7 (the Summary formulas were turned into text),
V38-B8 (another family's attempt ID got a different message from an unknown one).
"""
import html, io, re
import pytest
from openpyxl import load_workbook
from studyportal import grading, excel_io, db
from tests.conftest import csrf_of, text


# ---------------------------------------------------------------------------------------------- units: deductions
@pytest.mark.parametrize("raw, expected", [
    ("-1: no units given", [(1.0, "no units given")]),
    ("1 mark - forgot the label\n-0.5 | rounding", [(1.0, "forgot the label"), (0.5, "rounding")]),
    ("−2: wrong method", [(2.0, "wrong method")]),                                   # a real minus sign, as Word and Excel type it
    ("-1,5: comma decimal", [(1.5, "comma decimal")]),
    ("-1: first; -1: second", [(1.0, "first"), (1.0, "second")]),                   # two in one spreadsheet cell
    ("-1: wrong; 2 marks were for the method", [(1.0, "wrong; 2 marks were for the method")]),   # a ';' inside a reason stays in it
    ("-1:   spread\tout   words  ", [(1.0, "spread out words")]),
    ("", []), ("\n\n", [])])
def test_parse_deductions(raw, expected):
    deds, errs = grading.parse_deductions(raw)
    assert deds == expected and errs == []


@pytest.mark.parametrize("raw", ["no number here", "-0: nothing lost", "-1 no separator", ": no marks"])
def test_parse_deductions_refuses_unclear_lines(raw):
    deds, errs = grading.parse_deductions(raw)
    assert deds == [] and len(errs) == 1 and ("should look like" in errs[0] or "more than 0" in errs[0])


def test_parse_deductions_limits():
    deds, errs = grading.parse_deductions("\n".join(f"-1: reason {i}" for i in range(25)))
    assert len(deds) == grading.MAX_DEDUCTIONS and any("at most" in e for e in errs)
    deds, _ = grading.parse_deductions("-1: " + "x" * 900)
    assert len(deds[0][1]) == grading.MAX_REASON


def test_format_and_check_deductions():
    rows = [{"marks_lost": 1.0, "reason": "no units"}, {"marks_lost": 0.5, "reason": "rounding"}]
    text_ = grading.format_deductions(rows)
    assert text_ == "-1: no units\n-0.5: rounding" and grading.parse_deductions(text_)[0] == [(1.0, "no units"), (0.5, "rounding")]
    assert grading.check_deductions([(1.0, "a"), (0.5, "b")], 2.5, 4) == ([], [])
    errs, warns = grading.check_deductions([(3.0, "a"), (2.0, "b")], 0, 4)
    assert errs and "more than the question's 4 marks" in errs[0]
    errs, warns = grading.check_deductions([(1.0, "a")], 1, 4)
    assert not errs and "3 marks were lost" in warns[0]
    assert grading.check_deductions([], 1, 4) == ([], []) and grading.check_deductions([(1.0, "a")], None, 4) == ([], [])


def test_same_text_and_mark_ignore_what_a_browser_changes():
    assert grading.same_text("line one\nline two", "line one\r\nline two  ") and not grading.same_text("a", "b")
    assert grading.same_mark(1.333333, 1.33333) and not grading.same_mark(1, 1.5) and grading.same_mark(None, None) and not grading.same_mark(None, 0)


# ---------------------------------------------------------------------------------------------- units: confidence choices
def test_confidence_states_default_hidden_and_labels():
    assert grading.confidence_pairs({}) == [("sure", "Sure"), ("unsure", "Not sure"), ("guess", "Guess")]
    s = {"confidence_states": "sure:Certain,-guess:Guess,very:Very sure"}
    assert grading.confidence_pairs(s) == [("sure", "Certain"), ("very", "Very sure")]
    assert grading.confidence_keys(s) == {"sure", "very"}                       # a hidden state is no longer accepted from the form
    assert grading.confidence_label(s, "guess") == "Guess"                      # ...but old answers keep their label
    assert grading.confidence_pairs({"confidence_states": "-sure:Sure"}) == grading.confidence_pairs({})   # never left with nothing to choose
    assert grading.confidence_pairs({"confidence_states": "BAD KEY:x,ok:Fine,ok:Twice,:empty"}) == [("ok", "Fine")]


def test_build_confidence_setting():
    cur = {}
    v, errs = grading.build_confidence_setting(cur, ["sure", "unsure", "guess", ""], ["Sure", "Not sure", "Guess", "Very sure"], {"guess"})
    assert not errs and v == "sure:Sure,unsure:Not sure,-guess:Guess,very_sure:Very sure"
    v, errs = grading.build_confidence_setting({"confidence_states": v}, ["sure"], ["Certain"], set())   # rows left out are kept, hidden
    assert not errs and v.startswith("sure:Certain,") and "-unsure:Not sure" in v and "-very_sure:Very sure" in v
    for keys, labels, hide, msg in [(["sure", "unsure", "guess"], ["", "Not sure", "Guess"], set(), "needs a name"),
                                    (["sure", ""], ["Sure", "Sure"], set(), "used twice"),
                                    (["sure", ""], ["Sure", "a, b"], set(), "commas and colons"),
                                    (["sure", "unsure", "guess"], ["Sure", "Not sure", "Guess"], {"sure", "unsure", "guess"}, "at least one"),
                                    (["sure", "unsure", "guess"] + [""] * 6, ["Sure", "Not sure", "Guess"] + [f"Extra {i}" for i in range(6)], set(), "at most 8"),
                                    (["sure", ""], ["Sure", "x" * 31], set(), "too long")]:
        assert any(msg in e for e in grading.build_confidence_setting(cur, keys, labels, hide)[1]), msg
    assert grading.slug("Very sure", {"very_sure"}) == "very_sure_2" and grading.slug("100%", set()) == "s_100"


def test_claude_prompt_is_generic_and_asks_for_deductions():
    p = excel_io.claude_prompt()
    for need in ("-1:", "Mark deductions", "Rough work", "Confidence", "Model answer", "UK"):
        assert need in p, need
    assert "Year 9" in excel_io.claude_prompt("Physics, Year 9")
    for child in ("Prangshu", "Riya"):
        assert child not in p


# ---------------------------------------------------------------------------------------------- helpers for the portal tests
def questions(portal, tid):
    return portal.q("SELECT q.id, q.qno, q.marks, q.qtype FROM questions q JOIN attempts t ON t.assessment_id = q.assessment_id WHERE t.id = ? ORDER BY q.pos", (tid,))


def form_of(page):
    """The parent review form as a browser would send it untouched: every input and text box, with text-box line endings as CRLF."""
    f = {k: html.unescape(v) for k, v in re.findall(r'<input class="mark-in" name="(m\d+)" value="([^"]*)"', page)}
    for k, v in re.findall(r'<textarea[^>]*name="(\w+)"[^>]*>(.*?)</textarea>', page, re.S):
        f[k] = html.unescape(v).replace("\n", "\r\n")
    return f


def mark_all(portal, clients, tid, first_lost=1, reason="no units given", model="Speed = distance / time, in m/s", who="parent"):
    """A parent marks every question: full marks, except the first loses `first_lost` with a reason."""
    c = clients[who]; f = {"csrf": csrf_of(c, f"/parent/attempt/{tid}")}
    for i, q in enumerate(questions(portal, tid)):
        lost = first_lost if i == 0 and (q["marks"] or 0) >= first_lost else 0
        f[f"m{q['id']}"] = f"{(q['marks'] or 0) - lost:g}"; f[f"f{q['id']}"] = "Clear working" if i == 0 else ""
        f[f"ded{q['id']}"] = f"-{lost:g}: {reason}" if lost else ""; f[f"mod{q['id']}"] = model if i == 0 else ""
    return text(c.post(f"/parent/attempt/{tid}", f))


def export(clients, tid, who="parent"):
    x = clients[who].get(f"/parent/attempt/{tid}/download")
    assert x.status_code == 200, x.status_code
    return load_workbook(io.BytesIO(x.data))


def upload(clients, wb, who="parent", name="back.xlsx"):
    b = io.BytesIO(); wb.save(b); b.seek(0); c = clients[who]
    return text(c.post("/parent/upload-evaluation", {"csrf": csrf_of(c, "/parent/upload-evaluation"), "file": (b, name)}, content_type="multipart/form-data"))


# ---------------------------------------------------------------------------------------------- schema
def test_migration_24_is_additive(portal):
    assert db.LATEST >= 24 and portal.one("PRAGMA user_version")[0] == db.LATEST
    cols = {r[1] for r in portal.q("PRAGMA table_info(responses)")}
    assert {"eval_source", "evaluated_by", "evaluated_at", "answer", "marks", "feedback", "model_answer", "confidence", "working", "drawing"} <= cols
    assert "evaluated_by" in {r[1] for r in portal.q("PRAGMA table_info(attempts)")}
    assert {"evaluations", "deductions"} <= {r[0] for r in portal.q("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"evaluations", "deductions", "corrections", "exams"} <= set(db.KEEP_TABLES)


# ---------------------------------------------------------------------------------------------- the parent's review page
def test_parent_marks_with_reasons_and_model_answer_and_the_child_sees_them(portal, clients):
    tid = portal.ids["submitted"]; qs = questions(portal, tid); q0 = qs[0]
    page = mark_all(portal, clients, tid)
    assert "Marks saved" in page and "Total" in page
    a = portal.one("SELECT status, eval_source, evaluated_by, score, max_score FROM attempts WHERE id = ?", (tid,))
    assert a["status"] == "evaluated" and a["eval_source"] == "manual" and a["evaluated_by"] == portal.ids["parent"] and a["score"] == a["max_score"] - 1
    d = portal.q("SELECT marks_lost, reason, superseded_at, evaluation_id FROM deductions WHERE attempt_id = ?", (tid,))
    assert [(r[0], r[1], r[2]) for r in d] == [(1.0, "no units given", None)] and d[0][3]
    r = portal.one("SELECT eval_source, evaluated_by, model_answer FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q0["id"]))
    assert tuple(r) == ("manual", portal.ids["parent"], "Speed = distance / time, in m/s")
    ev = portal.q("SELECT source, by_user, score, snapshot, superseded_at FROM evaluations WHERE attempt_id = ?", (tid,))
    assert len(ev) == 1 and ev[0]["source"] == "manual" and ev[0]["superseded_at"] is None and "no units given" in ev[0]["snapshot"]
    # the child is told; so are their own parents; no one else (V38-B6)
    notes = portal.q("SELECT audience, student_id, text FROM notifications WHERE link LIKE ? OR link LIKE ?", (f"%/attempt/{tid}/summary%", f"%/parent/attempt/{tid}"))
    assert notes and all(n["student_id"] == portal.ids["student"] and n["audience"] in ("student", "parents") for n in notes)
    # the child's results page: the same review, whichever way it was marked
    portal.con.execute("INSERT INTO settings(key, value) VALUES ('show_results', '1') ON CONFLICT(key) DO UPDATE SET value = '1'"); portal.con.commit()
    s = text(clients["student"].get(f"/attempt/{tid}/summary"))
    assert "Where the marks went" in s and "no units given" in s and "−1" in s
    assert "Fix it first" in s and "Speed = distance / time, in m/s" not in s           # the full-mark answer waits until the child has tried to fix it (SD-010 rule kept)
    assert "Attempt 1 of 1" in s and "marked by a parent" in s and "Marked by a parent" in s
    portal.con.execute("UPDATE responses SET model_answer = 'Full marks look like this' WHERE attempt_id = ? AND question_id = ?", (tid, qs[1]["id"])); portal.con.commit()
    assert "Full marks look like this" in text(clients["student"].get(f"/attempt/{tid}/summary"))   # a question with full marks shows it at once


def test_saving_an_untouched_form_records_nothing(portal, clients):
    tid = portal.ids["submitted"]; mark_all(portal, clients, tid)
    portal.con.execute("UPDATE responses SET feedback = ? WHERE attempt_id = ? AND question_id = ?", ("Line one\nLine two  ", tid, questions(portal, tid)[0]["id"])); portal.con.commit()
    c = clients["parent"]; page = c.get(f"/parent/attempt/{tid}").get_data(as_text=True)
    f = form_of(page); f["csrf"] = csrf_of(c, f"/parent/attempt/{tid}")
    assert any(k.startswith("ded") for k in f) and any(k.startswith("mod") for k in f)
    before = portal.one("SELECT COUNT(*) FROM evaluations WHERE attempt_id = ?", (tid,))[0]
    out = text(c.post(f"/parent/attempt/{tid}", f))
    assert "Nothing had changed" in out
    assert portal.one("SELECT COUNT(*) FROM evaluations WHERE attempt_id = ?", (tid,))[0] == before
    assert portal.one("SELECT COUNT(*) FROM deductions WHERE attempt_id = ? AND superseded_at IS NOT NULL", (tid,))[0] == 0


def test_bad_reasons_are_refused_but_the_rest_is_saved(portal, clients):
    tid = portal.ids["submitted"]; q0 = questions(portal, tid)[0]
    out = mark_all(portal, clients, tid, first_lost=1, reason="fine")
    c = clients["parent"]; f = form_of(c.get(f"/parent/attempt/{tid}").get_data(as_text=True)); f["csrf"] = csrf_of(c, f"/parent/attempt/{tid}")
    f[f"ded{q0['id']}"] = "-99: far too many"; f[f"f{q0['id']}"] = "New feedback"
    out = text(c.post(f"/parent/attempt/{tid}", f))
    assert "more than the question's" in out and "weren't saved" in out
    assert portal.one("SELECT feedback FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q0["id"]))[0] == "New feedback"
    assert [tuple(r) for r in portal.q("SELECT marks_lost, reason FROM deductions WHERE attempt_id = ? AND superseded_at IS NULL", (tid,))] == [(1.0, "fine")]
    f[f"ded{q0['id']}"] = "lost some"                                                # not in the '-1: reason' form
    assert "should look like" in text(c.post(f"/parent/attempt/{tid}", f))
    f[f"ded{q0['id']}"] = "-1: fine"; f[f"m{q0['id']}"] = "lots"
    assert "isn't a number" in text(c.post(f"/parent/attempt/{tid}", f))


def test_remarking_keeps_the_history(portal, clients):
    tid = portal.ids["submitted"]; q0 = questions(portal, tid)[0]
    if (q0["marks"] or 0) < 2: pytest.skip("needs a question worth 2 or more marks")
    mark_all(portal, clients, tid, first_lost=1, reason="first reason")
    c = clients["parent"]; f = form_of(c.get(f"/parent/attempt/{tid}").get_data(as_text=True)); f["csrf"] = csrf_of(c, f"/parent/attempt/{tid}")
    f[f"m{q0['id']}"] = f"{q0['marks'] - 2:g}"; f[f"ded{q0['id']}"] = "-1: second reason\n-1: another"
    assert "Marks saved" in text(c.post(f"/parent/attempt/{tid}", f))
    cur = [r[0] for r in portal.q("SELECT reason FROM deductions WHERE attempt_id = ? AND superseded_at IS NULL ORDER BY pos", (tid,))]
    old = [r[0] for r in portal.q("SELECT reason FROM deductions WHERE attempt_id = ? AND superseded_at IS NOT NULL", (tid,))]
    assert cur == ["second reason", "another"] and old == ["first reason"]                # superseded, never deleted
    ev = portal.q("SELECT id, superseded_at, snapshot FROM evaluations WHERE attempt_id = ? ORDER BY id", (tid,))
    assert len(ev) == 2 and ev[0]["superseded_at"] and ev[1]["superseded_at"] is None and "first reason" in ev[0]["snapshot"]
    page = text(c.get(f"/parent/attempt/{tid}"))
    assert "Marking history" in page and "Current" in page and "first reason" in page
    # changing only the mark, without sending reasons, sets the old reasons aside (they no longer fit); they stay in the history
    f.pop(f"ded{q0['id']}"); f[f"m{q0['id']}"] = f"{q0['marks']:g}"
    c.post(f"/parent/attempt/{tid}", f)
    assert portal.one("SELECT COUNT(*) FROM deductions WHERE attempt_id = ? AND superseded_at IS NULL", (tid,))[0] == 0
    assert portal.one("SELECT COUNT(*) FROM deductions WHERE attempt_id = ?", (tid,))[0] == 3


def test_who_may_open_and_change_the_review_page(portal, clients):
    tid = portal.ids["submitted"]; other = portal.ids["other_child_attempt"]
    v = clients["viewer"].get(f"/parent/attempt/{tid}"); vt = text(v)
    assert v.status_code == 200 and "View only" in vt and 'name="m' not in vt and 'name="ded' not in vt and "Delete this attempt" not in vt
    r = clients["viewer"].post(f"/parent/attempt/{tid}", {"csrf": csrf_of(clients["viewer"]), f"m{questions(portal, tid)[0]['id']}": "0"})
    assert r.status_code == 403 and portal.one("SELECT COUNT(*) FROM evaluations WHERE attempt_id = ?", (tid,))[0] == 0
    assert clients["parent2"].get(f"/parent/attempt/{tid}").status_code == 403
    r = clients["parent2"].post(f"/parent/attempt/{tid}", {"csrf": csrf_of(clients["parent2"], "/parent"), f"m{questions(portal, tid)[0]['id']}": "0"})
    assert r.status_code == 403 and portal.one("SELECT COUNT(*) FROM evaluations")[0] == 0
    assert clients["parent"].get(f"/parent/attempt/{other}").status_code == 403
    for who in ("student", "student2"):
        assert clients[who].get(f"/parent/attempt/{tid}").status_code in (302, 403) or "Parent" not in text(clients[who].get(f"/parent/attempt/{tid}"))
    anon = clients["anon"].get(f"/parent/attempt/{tid}", follow=False)
    assert anon.status_code in (302, 303) and "/login" in anon.headers["Location"]
    assert clients["student2"].get(f"/attempt/{tid}/summary").status_code == 403


def test_quick_marking_takes_reasons_and_a_model_answer(portal, clients):
    tid = portal.ids["submitted"]; q = next(q for q in questions(portal, tid) if (q["marks"] or 0) >= 1)
    c = clients["parent"]; base = {"csrf": csrf_of(c, "/parent/marking/quick"), "tid": tid, "qid": q["id"], "skipped": ""}
    out = text(c.post("/parent/marking/quick", dict(base, mark=f"{q['marks'] - 1:g}", deductions=f"-{q['marks'] + 1:g}: too many")))
    assert "Nothing was saved" in out and portal.one("SELECT marks FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q["id"]))[0] is None
    c.post("/parent/marking/quick", dict(base, mark=f"{q['marks'] - 1:g}", deductions="-1: missed the second point", model_answer="Both points, with units"))
    r = portal.one("SELECT marks, model_answer, eval_source FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q["id"]))
    assert r["marks"] == q["marks"] - 1 and r["model_answer"] == "Both points, with units" and r["eval_source"] == "manual"
    assert portal.one("SELECT reason FROM deductions WHERE attempt_id = ? AND question_id = ? AND superseded_at IS NULL", (tid, q["id"]))[0] == "missed the second point"
    page = text(c.get("/parent/marking/quick"))
    assert "Model answer" not in page.split("Where the marks went")[0] or "Mark scheme" in page


# ---------------------------------------------------------------------------------------------- Excel round trip with Claude
def test_export_is_format_3_and_keeps_the_summary_formulas(portal, clients):
    tid = portal.ids["submitted"]
    portal.con.execute("UPDATE responses SET working = 'v = 12 / 3', confidence = 'unsure' WHERE attempt_id = ? AND question_id = ?", (tid, questions(portal, tid)[0]["id"])); portal.con.commit()
    wb = export(clients, tid)
    assert {"How to use", "Evaluation", "Summary"} <= set(wb.sheetnames)
    e = wb["Evaluation"]; h = [c.value for c in e[1]]
    assert h == excel_io.ECOLS
    row = [c.value for c in e[2]]
    assert row[h.index("Rough work")] == "v = 12 / 3" and row[h.index("Confidence")] == "Not sure" and "v = 12 / 3" not in str(row[h.index("Student answer")])
    assert str(row[h.index("Drawing")]).startswith(("No", "Yes"))
    sm = wb["Summary"]; sh = [c.value for c in sm[1]]
    assert sh == excel_io.SCOLS
    formulas = [c.value for r in sm.iter_rows(min_row=2) for c in r if isinstance(c.value, str) and c.value.startswith("=")]
    assert formulas, "V38-B7: the Summary's totals must stay formulas, not text"
    how = " ".join(str(c.value or "") for r in wb["How to use"].iter_rows() for c in r)
    assert "-1:" in how and "Mark deductions" in how


def test_upload_with_reasons_marks_the_attempt(portal, clients):
    tid = portal.ids["submitted"]; wb = export(clients, tid); e = wb["Evaluation"]; h = [c.value for c in e[1]]
    for r in range(2, e.max_row + 1):
        mx = e.cell(r, h.index("Max marks") + 1).value or 0
        e.cell(r, h.index("Marks awarded") + 1, value=max(0, mx - 1)); e.cell(r, h.index("Feedback") + 1, value="Claude says")
        e.cell(r, h.index("Model answer") + 1, value="Model from Claude")
        e.cell(r, h.index("Mark deductions") + 1, value="-1: missing unit" if mx >= 1 else "")
    out = upload(clients, wb)
    assert "Upload complete" in out, out[:3000]
    a = portal.one("SELECT status, eval_source FROM attempts WHERE id = ?", (tid,))
    assert tuple(a) == ("evaluated", "claude_upload")
    assert portal.one("SELECT COUNT(*) FROM deductions WHERE attempt_id = ? AND superseded_at IS NULL AND reason = 'missing unit'", (tid,))[0] >= 1
    ev = portal.one("SELECT source, by_user, file_name, file_sha256 FROM evaluations WHERE attempt_id = ?", (tid,))
    assert ev["source"] == "claude_upload" and ev["by_user"] == portal.ids["parent"] and ev["file_name"] == "back.xlsx" and len(ev["file_sha256"]) == 64
    # V38-B6: marks-ready notices go to this child and their own parents only
    notes = portal.q("SELECT audience, student_id FROM notifications WHERE text LIKE '%Evaluation uploaded%' OR (student_id IS NULL AND audience IN ('parents', 'all') AND text LIKE '%marked%')")
    assert notes == []
    assert "Marked:" not in text(clients["parent2"].get("/notifications"))
    # a parent then changes one answer by hand: the attempt shows it was marked in more than one way
    q0 = questions(portal, tid)[0]; c = clients["parent"]
    f = form_of(c.get(f"/parent/attempt/{tid}").get_data(as_text=True)); f["csrf"] = csrf_of(c, f"/parent/attempt/{tid}"); f[f"f{q0['id']}"] = "A parent's own words"
    c.post(f"/parent/attempt/{tid}", f)
    assert portal.one("SELECT eval_source FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q0["id"]))[0] == "manual"
    assert portal.one("SELECT eval_source FROM attempts WHERE id = ?", (tid,))[0] in ("mixed", "manual")


def test_upload_refuses_reasons_worth_more_than_the_question(portal, clients):
    tid = portal.ids["submitted"]; wb = export(clients, tid); e = wb["Evaluation"]; h = [c.value for c in e[1]]
    for r in range(2, e.max_row + 1): e.cell(r, h.index("Marks awarded") + 1, value=0)
    e.cell(2, h.index("Mark deductions") + 1, value="-50: far too much")
    out = upload(clients, wb)
    assert "Nothing was changed" in out and "Row 2, Mark deductions" in out
    assert portal.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "submitted" and portal.one("SELECT COUNT(*) FROM deductions")[0] == 0


def test_a_format_2_file_with_title_case_headers_still_imports(portal, clients):
    tid = portal.ids["submitted"]; wb = export(clients, tid); e = wb["Evaluation"]
    old = {"Marks awarded": "Marks Awarded", "Max marks": "Max Marks", "Model answer": "Model Answer", "Student answer": "Student Answer", "Mark scheme": "Mark Scheme", "Q no": "Q No", "Type code": "Type Code"}
    for c in e[1]:
        if c.value in old: c.value = old[c.value]
    for col in ("Flagged for review", "Confidence", "Drawing", "Rough work", "Mark deductions"):          # format 2 had none of these
        h = [c.value for c in e[1]]; e.delete_cols(h.index(col) + 1)
    h = [c.value for c in e[1]]
    for r in range(2, e.max_row + 1): e.cell(r, h.index("Marks Awarded") + 1, value=e.cell(r, h.index("Max Marks") + 1).value)
    out = upload(clients, wb)
    assert "Upload complete" in out and portal.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "evaluated"


def test_unknown_and_other_family_attempts_get_the_same_answer(portal, clients):
    """V38-B8: the upload must not reveal whether an attempt ID exists in another family."""
    tid = portal.ids["submitted"]; other = portal.one("SELECT attempt_id FROM attempts WHERE id = ?", (portal.ids["other_child_attempt"],))[0]
    def reply(value):
        wb = export(clients, tid); e = wb["Evaluation"]; h = [c.value for c in e[1]]
        for r in range(2, e.max_row + 1): e.cell(r, h.index("Marks awarded") + 1, value=0)
        e.cell(2, h.index("Attempt ID") + 1, value=value)
        out = upload(clients, wb); m = re.search(r"Row 2, Attempt ID: \S+ (.*?)\.", out)
        return m.group(1) if m else out[:400]
    assert reply(other) == reply("ATT-20200101-ZZZZ") == "isn't in the portal as one of your children's attempts"
    assert portal.one("SELECT status FROM attempts WHERE id = ?", (portal.ids["other_child_attempt"],))[0] == "submitted"


def test_claude_api_marking_records_reasons(portal, clients, monkeypatch):
    from studyportal import evaluator
    tid = portal.ids["submitted"]; qs = questions(portal, tid)
    items = [{"qno": q["qno"], "marks": max(0, (q["marks"] or 0) - 1), "feedback": "API feedback", "model_answer": "API model",
              "deductions": [{"marks": 1, "reason": "no\nunits"}] if (q["marks"] or 0) >= 1 else []} for q in qs]
    items[0]["deductions"] = [{"marks": 99, "reason": "too much"}]                    # worth more than the question: not used
    import json
    monkeypatch.setattr(evaluator, "call_claude", lambda *a, **k: json.dumps({"questions": items, "strengths": "s", "improvements": "i", "overall": "o"}))
    portal.con.execute("INSERT INTO settings(key, value) VALUES ('claude_key', 'sk-test') ON CONFLICT(key) DO UPDATE SET value = 'sk-test'"); portal.con.commit()
    evaluator.evaluate(tid, portal.db_path)
    a = portal.one("SELECT status, eval_source, eval_status FROM attempts WHERE id = ?", (tid,))
    assert a["eval_status"] == "done" and a["eval_source"] == "claude_api", tuple(a)
    reasons = [r[0] for r in portal.q("SELECT reason FROM deductions WHERE attempt_id = ? AND superseded_at IS NULL", (tid,))]
    assert "too much" not in reasons and (not reasons or set(reasons) == {"no units"})
    assert portal.one("SELECT source FROM evaluations WHERE attempt_id = ?", (tid,))[0] == "claude_api"


# ---------------------------------------------------------------------------------------------- attempts and the student's past attempts
def test_attempt_counts_count_handed_in_work_only(portal, clients):
    tid = portal.ids["submitted"]; a = portal.one("SELECT assessment_id, student_id FROM attempts WHERE id = ?", (tid,))
    assert grading.tries(portal.con, a["student_id"], a["assessment_id"]) == 1
    portal.con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, status, max_score) VALUES (?,?,2,?, 'in_progress', 10)", (a["assessment_id"], a["student_id"], db.now()))
    portal.con.commit()
    assert grading.tries(portal.con, a["student_id"], a["assessment_id"]) == 1 and grading.next_attempt_no(portal.con, a["student_id"], a["assessment_id"]) == 3
    page = text(clients["parent"].get("/parent/results"))
    assert "In progress" in page and "1 of 1" in page and "of 2" not in page
    assert "Attempt 1 of 1" in text(clients["parent"].get(f"/parent/attempt/{tid}"))
    r = text(clients["parent"].get("/parent/results?q=" + portal.one("SELECT attempt_id FROM attempts WHERE id = ?", (tid,))[0]))
    assert f"/parent/attempt/{tid}\"" in r and f"/parent/attempt/{portal.ids['evaluated']}\"" not in r
    assert "Nothing matches" in text(clients["parent"].get("/parent/results?q=%25_nothing"))


def test_student_past_attempts_shows_own_handed_in_work_only(portal, clients):
    s = clients["student"]; r = s.get("/student/attempts"); page = text(r)
    assert r.status_code == 200 and "Past attempts" in page
    assert f"/attempt/{portal.ids['submitted']}/summary" in page and f"/attempt/{portal.ids['evaluated']}/summary" in page
    assert f"/attempt/{portal.ids['in_progress']}/summary" not in page and f"/attempt/{portal.ids['other_child_attempt']}/summary" not in page
    code = portal.one("SELECT x.code FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE t.id = ?", (portal.ids["submitted"],))[0]
    found = text(s.get("/student/attempts", query_string={"q": code}))
    assert f"/attempt/{portal.ids['submitted']}/summary" in found
    assert "Nothing matches" in text(s.get("/student/attempts", query_string={"q": "%"})) or "%" not in code
    assert text(s.get("/student/attempts", query_string={"q": "' OR 1=1 --"})).count("/summary\"") == 0
    # feedback is searched only while results are shown to students
    portal.con.execute("INSERT INTO settings(key, value) VALUES ('show_results', '0') ON CONFLICT(key) DO UPDATE SET value = '0'"); portal.con.commit()
    assert f"/attempt/{portal.ids['evaluated']}/summary" not in text(s.get("/student/attempts", query_string={"q": "Good start"}))
    portal.con.execute("UPDATE settings SET value = '1' WHERE key = 'show_results'"); portal.con.commit()
    assert f"/attempt/{portal.ids['evaluated']}/summary" in text(s.get("/student/attempts", query_string={"q": "Good start"}))
    assert f"/attempt/{portal.ids['submitted']}/summary" not in text(s.get("/student/attempts", query_string={"status": "evaluated"}))
    assert s.get("/student/attempts", query_string={"page": "x", "subject": "y", "from": "nonsense"}).status_code == 200
    # the other child sees none of these; other roles can't open the page
    assert f"/attempt/{portal.ids['submitted']}/summary" not in text(clients["student2"].get("/student/attempts"))
    for who in ("parent", "viewer", "admin", "auditor"):
        rr = clients[who].get("/student/attempts", follow=False)
        assert rr.status_code in (302, 303, 403), (who, rr.status_code)
    rr = clients["anon"].get("/student/attempts", follow=False)
    assert rr.status_code in (302, 303) and "/login" in rr.headers["Location"]


def test_summary_lists_the_other_attempts(portal, clients):
    tid = portal.ids["evaluated"]; a = portal.one("SELECT assessment_id, student_id, max_score FROM attempts WHERE id = ?", (tid,))
    t2 = portal.con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, status, max_score) VALUES (?,?,2,?,?, 'submitted', ?)",
                            (a["assessment_id"], a["student_id"], db.now(), db.now(), a["max_score"])).lastrowid
    portal.con.commit()
    page = text(clients["student"].get(f"/attempt/{t2}/summary"))
    assert "Attempt 2 of 2" in page and "Your attempts at this work" in page and f"/attempt/{tid}/summary" in page


# ---------------------------------------------------------------------------------------------- confidence choices
def test_admin_changes_the_confidence_choices(portal, clients):
    adm = clients["admin"]; page = text(adm.get("/admin/general"))
    assert 'id="confidence"' in page and "Not sure" in page
    out = text(adm.post("/admin/confidence", {"csrf": csrf_of(adm, "/admin/general"), "key": ["sure", "unsure", "guess", ""], "label": ["Certain", "Not sure", "Guess", "Very sure"], "hide": ["guess"]}))
    assert "Saved" in out
    v = portal.one("SELECT value FROM settings WHERE key = 'confidence_states'")[0]
    assert v == "sure:Certain,unsure:Not sure,-guess:Guess,very_sure:Very sure"
    # the student is offered the new list; a hidden choice is no longer accepted
    tid = portal.ids["in_progress"]; s = clients["student"]; take = text(s.get(f"/attempt/{tid}"))
    assert "Certain" in take and "Very sure" in take and 'value="guess"' not in take
    q0 = questions(portal, tid)[0]
    s.post(f"/attempt/{tid}/save", {"csrf": csrf_of(s, f"/attempt/{tid}"), f"c{q0['id']}": "guess"})
    assert portal.one("SELECT confidence FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q0["id"]))[0] != "guess"
    s.post(f"/attempt/{tid}/save", {"csrf": csrf_of(s, f"/attempt/{tid}"), f"c{q0['id']}": "very_sure"})
    assert portal.one("SELECT confidence FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, q0["id"]))[0] == "very_sure"
    # an old answer that used the hidden choice still shows its name to the parent
    sub = portal.ids["submitted"]; portal.con.execute("UPDATE responses SET confidence = 'guess' WHERE attempt_id = ? AND question_id = ?", (sub, questions(portal, sub)[0]["id"])); portal.con.commit()
    assert "Said: Guess" in text(clients["parent"].get(f"/parent/attempt/{sub}"))
    # only admins may change them
    for who in ("parent", "student", "viewer", "auditor"):
        c = clients[who]; before = portal.one("SELECT value FROM settings WHERE key = 'confidence_states'")[0]
        r = c.post("/admin/confidence", {"csrf": csrf_of(c), "key": ["sure"], "label": ["Hacked"]}, follow=False)
        assert r.status_code in (302, 303, 403) and portal.one("SELECT value FROM settings WHERE key = 'confidence_states'")[0] == before, who
    assert "Leave at least one" in text(adm.post("/admin/confidence", {"csrf": csrf_of(adm, "/admin/general"), "key": ["sure", "unsure", "guess", "very_sure"],
                                                                       "label": ["Certain", "Not sure", "Guess", "Very sure"], "hide": ["sure", "unsure", "guess", "very_sure"]}))
