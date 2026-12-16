"""Fuzzing (Phase 7) of the Excel files the portal reads and writes: the question import (any workbook, any cell), the marks import
(Claude's completed evaluation workbook), and the exports (nothing typed into the portal can become a formula, or stop the download).
Fixed seed and modest example counts here; FUZZ_LONG=1 for the long exploratory run (tests/fuzz_settings.py)."""
import datetime
import io
import math
import re

import pytest
from hypothesis import assume, example, given, strategies as st
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from studyportal import excel_io
from studyportal.problems import defuse_csv
from tests.fuzz_settings import fuzz

TEXT = st.text(st.characters(codec="utf-8"), max_size=60)
SHEET_TEXT = TEXT.map(lambda s: ILLEGAL_CHARACTERS_RE.sub("", s))         # a workbook can't hold control characters
FORMULAS = st.sampled_from(["=1+1", "=SUM(A1:A9)", '=HYPERLINK("http://example.com","x")', "=cmd|' /C calc'!A0", "@SUM(1)", "+1+1", "-1+1", "=", "=A1"])
CELL = st.one_of(st.none(), SHEET_TEXT, FORMULAS, st.integers(-10**6, 10**12), st.floats(allow_nan=False, allow_infinity=False), st.booleans(),
                 st.dates(min_value=datetime.date(1900, 3, 1)), st.sampled_from(["", " ", "EXAMPLE", "Example row", "x" * 5000, "Ünïcødé ✓ 漢字", "1"*400]))
HEADER_WORDS = sorted({n for names in excel_io.ALIASES.values() for n in names} | {"Subject", "Question", "Marks", "Assessment Code", "junk", "", "Notes"})


def xlsx(sheets):
    wb = Workbook(); wb.remove(wb.active)
    for i, rows in enumerate(sheets):
        ws = wb.create_sheet(f"Sheet{i + 1}")
        for r in rows: ws.append(list(r))
    if not sheets: wb.create_sheet("Empty")
    b = io.BytesIO(); wb.save(b); return b.getvalue()


def one_question(marks):
    return xlsx([[["Subject", "Assessment Code", "Question", "Answer / Mark Scheme", "Marks"], ["Biology", "T1", "What is a cell?", "The unit of life", marks]]])


def questions_of(parsed):
    return [q for qs in parsed["groups"].values() for q in qs]


# ------------------------------------------------------------------------------------------------ the question import
@fuzz(150)
@given(header=st.lists(st.sampled_from(HEADER_WORDS), max_size=14), core=st.booleans(), header_row=st.integers(1, 6),
       rows=st.lists(st.lists(CELL, max_size=16), max_size=8), more=st.lists(st.lists(st.lists(CELL, max_size=6), max_size=4), max_size=2))
def test_any_workbook_gives_questions_or_plain_errors_never_a_crash(header, core, header_row, rows, more):
    head = (["Subject", "Assessment Code", "Question", "Marks"] if core else []) + header
    sheet = [[None] * 3] * (header_row - 1) + [head] + rows
    r = excel_io.parse_questions(xlsx([sheet, *more]))
    assert set(r) >= {"groups", "errors", "warnings", "rows"}
    assert all(isinstance(m, str) and m for m in r["errors"] + r["warnings"])
    for q in questions_of(r):
        assert q["qtype"] in ("MCQ", "Gap", "Table", "Text")
        if q["qtype"] == "MCQ": assert q["answer"] in "ABCD" and q["options"][("ABCD".index(q["answer"]))]
        assert isinstance(q["marks"], float) and q["marks"] >= 0


@fuzz(100)
@given(st.binary(max_size=2000))
def test_a_file_that_isnt_a_workbook_is_refused_plainly(data):
    r = excel_io.parse_questions(data)
    assert r["errors"] and not r["groups"]


PLAIN_MARKS = re.compile(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(?:marks?|points?|pts?)?\s*", re.I | re.ASCII)
TYPED_MARKS = r" {0,2}[0-9]{1,4}(\.[0-9]{1,2})? {0,2}((mark|marks|point|points|pts|Marks) {0,2})?"     # what a person types in a cell


@fuzz(200)
@given(st.one_of(st.integers(0, 1000), st.integers(0, 200).map(lambda n: n / 2), st.from_regex(TYPED_MARKS, fullmatch=True)))
def test_marks_written_as_a_number_are_read_exactly(marks):
    r = excel_io.parse_questions(one_question(marks))
    want = float(marks) if not isinstance(marks, str) else float(PLAIN_MARKS.fullmatch(marks).group(1))
    assert not r["errors"] and [q["marks"] for q in questions_of(r)] == [want]


@pytest.mark.xfail(strict=True, reason="SD-029 (open for 38.0): Marks text that isn't a number is read as a different number without a word")
@fuzz(100)
@example("1,5")
@example("-2")
@example("1e3")
@example("2-3")
@example("10 (2 each)")
@example("two")
@example("½")
@example("1" * 400)
@given(SHEET_TEXT)
def test_sd029_marks_that_arent_a_number_are_refused_or_flagged(marks):
    """A Marks cell is a number ('2', '2.5', '2 marks'); anything else is reported on its row (an error or a warning), never read as some
    other number: today '1,5' becomes 15, '-2' becomes 2, '1e3' becomes 13, '10 (2 each)' becomes 102 and 'two' becomes 1, silently."""
    assume(marks.strip() and not PLAIN_MARKS.fullmatch(marks))
    r = excel_io.parse_questions(one_question(marks))
    assert any("row 2" in m for m in r["errors"] + r["warnings"]), f"{marks!r} was read as {[q['marks'] for q in questions_of(r)]} without a word"


# ------------------------------------------------------------------------------------------------ the exports: no formulas, no failures
@fuzz(200)
@given(TEXT)
def test_a_csv_cell_never_starts_like_a_formula(v):
    out = defuse_csv(v)
    assert out in (v, "'" + v) and out[:1] not in ("=", "+", "-", "@", "\t", "\r")


def cells(xlsx_bytes):
    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    return [(ws.title, c) for ws in wb.worksheets for row in ws.iter_rows() for c in row]


def first_question(portal):
    return portal.one("SELECT q.id, q.assessment_id FROM questions q WHERE q.assessment_id = ? ORDER BY q.pos LIMIT 1", (portal.ids["assessment"],))


@pytest.mark.xfail(strict=True, reason="SD-030 (open for 38.0): the question bank download doesn't turn formula-like text into plain text")
@fuzz(60)
@example(text="=HYPERLINK(\"http://example.com\",\"Click for the answer\")", answer="=1+1")
@given(text=st.one_of(FORMULAS, SHEET_TEXT), answer=st.one_of(FORMULAS, SHEET_TEXT))
def test_sd030_question_bank_download_has_no_formulas(portal, text, answer):
    """Question text and answers typed by a parent or admin (or imported) are plain text in Question bank > Download, as they already are in
    the evaluation workbook and the timetable (excel_io.defuse). Today '=…' is written as a live formula."""
    qid, aid = first_question(portal)
    portal.con.execute("UPDATE questions SET text = ?, answer = ? WHERE id = ?", (text, answer, qid)); portal.con.commit()
    out = excel_io.export_questions(portal.con, [aid])
    assert not [c.coordinate for _, c in cells(out) if c.data_type == "f"]


SD031 = re.compile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\ufffe\\uffff]")                   # what a worksheet can't hold (SD-031, open for 38.0)
ANSWER = st.one_of(TEXT, FORMULAS, st.sampled_from(["tab\there", "two\nlines", "x" * 6000, "\u00dcn\u00efc\u00f8d\u00e9 \u2713 \u6f22\u5b57"])).filter(lambda s: not SD031.search(s))


def set_answer(portal, tid, answer, working=None, feedback=None):
    qid = portal.one("SELECT q.id FROM questions q JOIN attempts a ON a.assessment_id = q.assessment_id WHERE a.id = ? ORDER BY q.pos LIMIT 1", (tid,))[0]
    portal.con.execute("INSERT INTO responses(attempt_id, question_id, answer, working, feedback) VALUES (?,?,?,?,?) ON CONFLICT(attempt_id, question_id) "
                       "DO UPDATE SET answer = excluded.answer, working = excluded.working, feedback = excluded.feedback", (tid, qid, answer, working, feedback))
    portal.con.commit()


@fuzz(80)
@given(answer=ANSWER, working=st.one_of(st.none(), ANSWER), feedback=st.one_of(st.none(), ANSWER))
def test_evaluation_download_never_fails_and_has_only_its_own_formula(portal, answer, working, feedback):
    """Whatever a child typed or a parent wrote as feedback, Evaluate > Download for Claude works, and its only formula is the Summary sheet's
    own Marks Obtained (SUMIFS). Control characters and U+FFFE/U+FFFF are SD-031 (test_sd031_*), so they're left out here."""
    tid = portal.ids["submitted"]
    set_answer(portal, tid, answer, working, feedback)
    out = excel_io.export_attempts(portal.con, [tid])
    formulas = [(t, c.value) for t, c in cells(out) if c.data_type == "f"]
    assert all(t == "Summary" and str(v).startswith("=SUMIFS(Evaluation!P:P") for t, v in formulas), formulas


@pytest.mark.xfail(strict=True, reason="SD-031 (open for 38.0): a control character or U+FFFE in an answer breaks the evaluation workbook")
@pytest.mark.parametrize("answer", ["line one\x0bline two", "bell\x07", "\x1b[31mred", "a\x00b", "noncharacter \ufffe"])
def test_sd031_evaluation_download_works_whatever_the_answer(portal, answer):
    """Found by test_evaluation_download_never_fails_and_has_only_its_own_formula: openpyxl refuses control characters (the download is a
    500), and writes U+FFFE into XML that no spreadsheet can open. Passes once the export leaves such characters out."""
    tid = portal.ids["submitted"]
    set_answer(portal, tid, answer)
    load_workbook(io.BytesIO(excel_io.export_attempts(portal.con, [tid])))


@pytest.mark.xfail(strict=True, reason="SD-031 (open for 38.0): with 'attach the Excel file' on, handing in such an answer shows the child an error")
def test_sd031_hand_in_with_a_control_character_works(portal, clients):
    """Through the real pages: the child types (or pastes) an answer with a vertical tab, which pasted soft line breaks can carry, and hands in
    while Admin > Email has 'attach the Excel file' on. The work is handed in, but the child gets the error page, the parent no email, and
    Evaluate > Download for Claude is a 500 for that attempt."""
    from tests.conftest import csrf_of
    p, tid = portal, portal.ids["in_progress"]
    qid = p.one("SELECT q.id FROM questions q JOIN attempts a ON a.assessment_id = q.assessment_id WHERE a.id = ? AND q.qtype != 'MCQ' ORDER BY q.pos LIMIT 1", (tid,))[0]
    for k, v in {"email_attach": "1", "parent_email": "dad@example.com", "smtp_host": "smtp.example.com", "smtp_user": "u", "smtp_password": "p",
                 "smtp_from": "portal@example.com"}.items():
        p.con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
    p.con.commit()
    s = clients["student"]; s.get(f"/attempt/{tid}")
    r = s.post(f"/attempt/{tid}/save", {"csrf": csrf_of(s, f"/attempt/{tid}"), f"q{qid}": "line one\x0bline two", "action": "submit"})
    assert p.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "submitted"
    assert r.status_code == 302, f"the hand-in answered {r.status_code}"
    assert clients["parent"].get(f"/parent/attempt/{tid}/download").status_code == 200


# ------------------------------------------------------------------------------------------------ the marks import
MARK = st.one_of(st.none(), st.integers(-5, 50), st.floats(allow_nan=False, allow_infinity=False, min_value=-1e6, max_value=1e6), SHEET_TEXT,
                 st.sampled_from(["nan", "NaN", "-nan", "inf", "-inf", "Infinity", "1e400", "1_0", "3/5", " 2 ", "٣", "=10", "=1/0", "½", "0x1", ""]))


@fuzz(120)
@example(mark="nan")
@example(mark="NaN")
@example(mark="1e400")
@given(mark=MARK)
def test_marks_import_saves_only_marks_from_0_to_the_maximum(portal, mark):
    """Claude's completed workbook with any value in Marks awarded: either the whole file is refused and nothing changes, or every saved mark is
    a real number from 0 to the question's maximum, and the attempt's score adds up."""
    tid = portal.ids["submitted"]
    out = excel_io.export_attempts(portal.con, [tid])
    wb = load_workbook(io.BytesIO(out)); ws = wb["Evaluation"]
    im = [str(c.value or "").lower() for c in ws[1]].index("marks awarded") + 1     # 38.0 (D38-27): headers are sentence case; the importer ignores case
    for r in range(2, ws.max_row + 1): ws.cell(r, im).value = 0
    ws.cell(2, im).value = mark
    b = io.BytesIO(); wb.save(b)
    before = portal.q("SELECT question_id, marks FROM responses WHERE attempt_id = ? ORDER BY question_id", (tid,))
    res = excel_io.import_evaluation(portal.con, b.getvalue())
    after = portal.q("SELECT r.question_id, r.marks, q.marks AS max FROM responses r JOIN questions q ON q.id = r.question_id WHERE r.attempt_id = ? ORDER BY r.question_id", (tid,))
    if not res["ok"]:
        portal.con.rollback()
        assert res["errors"] and [tuple(x) for x in before] == [tuple(x) for x in portal.q("SELECT question_id, marks FROM responses WHERE attempt_id = ? ORDER BY question_id", (tid,))]
        return
    portal.con.commit()
    for x in after:
        assert x["marks"] is None or (isinstance(x["marks"], (int, float)) and math.isfinite(x["marks"]) and 0 <= x["marks"] <= (x["max"] or 0)), dict(x)
    score = portal.one("SELECT score FROM attempts WHERE id = ?", (tid,))[0]
    assert score is None or (math.isfinite(score) and score >= 0)
