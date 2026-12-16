"""SD-010: Fix it offered its form again after the question was fixed or its answer shown (sending then said "already been fixed").
Now the page shows what happened, with a link back to the results, and no form; sending anyway is still refused."""
import re

import pytest

CHOICES = ("Send my correction", "Show me the answer instead")


@pytest.fixture
def student(portal):
    portal.con.execute("INSERT INTO settings(key, value) VALUES ('show_results', '1') ON CONFLICT(key) DO UPDATE SET value = '1'"); portal.con.commit()
    return portal.client("student")


def fix_links(c, tid):
    page = c.text(c.get(f"/attempt/{tid}/summary"))
    return sorted({int(q) for q in re.findall(rf"/attempt/{tid}/fix/(\d+)", page)})


def test_after_the_answer_is_shown_the_question_is_not_offered_again(portal, student):
    tid = portal.ids["evaluated"]; qid = fix_links(student, tid)[0]
    first = student.text(student.get(f"/attempt/{tid}/fix/{qid}"))
    assert all(x in first for x in CHOICES)                                   # offered once
    student.post(f"/attempt/{tid}/fix/{qid}", {"csrf": student.csrf(f"/attempt/{tid}/fix/{qid}"), "act": "reveal"})
    r = student.get(f"/attempt/{tid}/fix/{qid}"); again = student.text(r)
    assert r.status_code == 200
    assert not any(x in again for x in CHOICES), "the form is offered again"
    assert "can't be fixed now" in again and f"/attempt/{tid}/summary#q{qid}" in again


def test_after_a_correction_is_sent_the_question_is_not_offered_again(portal, student):
    tid = portal.ids["evaluated"]; qids = fix_links(student, tid)
    qid = qids[-1]
    page = student.text(student.get(f"/attempt/{tid}/fix/{qid}"))
    answer = "A" if 'type="radio" name="answer"' in page else "A corrected answer with the key word"
    student.post(f"/attempt/{tid}/fix/{qid}", {"csrf": student.csrf(f"/attempt/{tid}/fix/{qid}"), "answer": answer})
    state = portal.one("SELECT state FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, qid))[0]
    assert state in ("waiting", "right", "wrong")
    again = student.text(student.get(f"/attempt/{tid}/fix/{qid}"))
    assert not any(x in again for x in CHOICES), "the form is offered again"
    assert "already" in again and "Back to your results" in again
    n = portal.one("SELECT COUNT(*) FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, qid))[0]
    r = student.post(f"/attempt/{tid}/fix/{qid}", {"csrf": student.csrf("/student"), "answer": "Another go"})   # sending anyway: still refused
    assert "already been fixed" in student.text(r)
    assert portal.one("SELECT COUNT(*) FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, qid))[0] == n
