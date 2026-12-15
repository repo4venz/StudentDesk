"""Unit tests: the picture checker, the picture route, and the built-in question bank's clarity and corrections."""
import io, re, os
import pytest
from openpyxl import load_workbook
from studyportal import pictures, bank_fixes, db
from tests.conftest import csrf_of, text


def png():
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (4, 4), (200, 30, 30)).save(b, "PNG"); return b.getvalue()


def jpg():
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (4, 4), (30, 30, 200)).save(b, "JPEG"); return b.getvalue()


SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(document.cookie)</script></svg>'


@pytest.mark.parametrize("name, data, ok, words", [
    ("cells.png", "png", True, ""), ("cells.JPG", "jpg", True, ""), ("cells.jpeg", "jpg", True, ""),
    ("cells.webp", b"RIFF\x10\x00\x00\x00WEBPVP8 ", True, ""), ("cells.webp", b"RIFF\x10\x00\x00\x00AVI LIST", False, "isn't really"),
    ("cells.svg", SVG, False, "can't be used"), ("cells.png", b"<html><script>alert(1)</script></html>", False, "isn't really a PNG"),
    ("cells.gif", b"GIF89a....", True, ""), ("cells.png", b"", False, "empty"), ("cells", "png", False, "can't be used"),
    ("cells.html", b"<b>x</b>", False, "can't be used"), ("big.png", "big", False, "up to 5 MB")])
def test_picture_checker(name, data, ok, words):
    blob = {"png": png(), "jpg": jpg(), "big": b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024 + 1)}.get(data, data) if isinstance(data, str) else data
    why = pictures.check(name, blob)
    assert (why is None) == ok and (ok or words in why), why


def test_picture_route_serves_only_pictures_safely(portal, clients):
    media = portal.app.config["MEDIA_DIR"]
    open(os.path.join(media, "evil.svg"), "wb").write(SVG); open(os.path.join(media, "ok.png"), "wb").write(png())
    s = clients["student"]
    assert s.get("/media/evil.svg").status_code == 404
    r = s.get("/media/ok.png")
    assert r.status_code == 200 and r.headers["X-Content-Type-Options"] == "nosniff" and "sandbox" in r.headers["Content-Security-Policy"]
    assert clients["anon"].get("/media/ok.png", follow=False).status_code in (302, 303, 403)


REF = re.compile(r"\b(in Q\s?\d+|question \d+ above|the investigation above|which student in Q)\b", re.I)


@pytest.mark.parametrize("subject", ["Biology", "Chemistry"])
def test_built_in_questions_make_sense_on_their_own(subject):
    """Every built-in question is answerable by itself: no 'in Q1', and an investigation or results are shown with the question that uses them."""
    ws = load_workbook(f"seed/Year7_{subject}_Question_Bank.xlsx", data_only=True)["Questions"]; hdr = [c.value for c in ws[1]]; I = {h: i for i, h in enumerate(hdr)}
    bad = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        q = str(r[I["Question"]] or ""); ctx = str(r[I["Shared Text"]] or "") + str(r[I["Images"]] or "") + str(r[I["Table"]] or "")
        if not q: continue
        if REF.search(q): bad.append((r[I["Assessment Code"]], r[I["Q No"]], q[:60]))
        if re.search(r"\b(this investigation|the results|Josh’s results|the method says)\b", q, re.I) and not ctx and not re.search(r"\b(held|timed|investigation into|wire)\b", q): bad.append((r[I["Assessment Code"]], r[I["Q No"]], q[:60]))
    assert not bad, bad


def test_your_reported_questions_are_now_clear():
    """TST-20261213-45RE: 'Which student in Q1…' and 'Dependent variable' couldn't be answered on their own."""
    b = load_workbook("seed/Year7_Biology_Question_Bank.xlsx", data_only=True)["Questions"]; c = load_workbook("seed/Year7_Chemistry_Question_Bank.xlsx", data_only=True)["Questions"]
    def cell(ws, code, qno, col):
        hdr = [x.value for x in ws[1]]
        return next(r[hdr.index(col)] for r in ws.iter_rows(min_row=2, values_only=True) if r[hdr.index("Assessment Code")] == code and r[hdr.index("Q No")] == qno)
    q = cell(b, "Homework 3B", "Q2", "Question")
    assert "in Q1" not in q and all(n in q for n in ("Mia", "Leo", "Ava", "Sam", "×40"))
    sh = cell(c, "Activity 5B", "Q4b", "Shared Text")
    assert "nichrome wire" in sh and "4.20" in sh and "Name the variables in this investigation." in sh


def old_portal(portal, code, qno, field, old, attempt=True, in_use=False, subject=None):
    con = portal.con
    x = con.execute("SELECT x.id FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.code = ? AND x.active = 1 AND x.generated = 0" + (" AND s.name = ?" if subject else ""), (code, subject) if subject else (code,)).fetchone()[0]
    con.execute(f"UPDATE questions SET {field} = ? WHERE assessment_id = ? AND qno = ?", (old, x, qno))
    if attempt: con.execute("INSERT INTO attempts(assessment_id, student_id, attempt_no, started_at, submitted_at, evaluated_at, status) VALUES (?, ?, 1, '2026-12-01 10:00:00', '2026-12-01 10:30:00', '2026-12-02 09:00:00', 'evaluated')", (x, portal.ids["student"]))
    if in_use: con.execute("INSERT INTO assignments(mode, student_id, assessment_id, created_at) VALUES ('practice', ?, ?, '2026-12-13 09:00:00')", (portal.ids["student"], x))
    con.execute("DELETE FROM settings WHERE key = 'bank_fixes_done'"); con.commit()
    return x


def test_corrections_reach_an_existing_portal_safely(portal):
    con = portal.con
    x = old_portal(portal, "Homework 3B", "Q2", "text", "Which student in Q1 sees the cells at the highest magnification?", subject="Biology")
    applied, waiting = bank_fixes.apply(con); con.commit()
    assert "b-3b-2" in applied
    new = con.execute("SELECT x.id, q.text FROM questions q JOIN assessments x ON x.id = q.assessment_id JOIN subjects s ON s.id = x.subject_id WHERE s.name = 'Biology' AND x.code = 'Homework 3B' AND x.active = 1 AND q.qno = 'Q2'").fetchone()
    assert new[0] != x and new[1].startswith("Four students")                                                         # a new version…
    assert con.execute("SELECT text FROM questions WHERE assessment_id = ? AND qno = 'Q2'", (x,)).fetchone()[0].startswith("Which student in Q1")  # …and the past attempt keeps its wording
    assert bank_fixes.apply(con) == ([], [])                                                                            # once only


def test_corrections_wait_for_tests_in_use_and_never_overwrite_a_parent(portal):
    con = portal.con
    x = old_portal(portal, "Activity 5B", "Q4b", "shared", "Name the variables in this investigation.", attempt=False, in_use=True, subject="Chemistry")
    applied, waiting = bank_fixes.apply(con); con.commit()
    assert "c-5b-4b" in waiting and con.execute("SELECT shared FROM questions WHERE assessment_id = ? AND qno = 'Q4b'", (x,)).fetchone()[0] == "Name the variables in this investigation."
    con.execute("DELETE FROM assignments WHERE assessment_id = ?", (x,)); con.execute("UPDATE questions SET shared = 'My own wording' WHERE assessment_id = ? AND qno = 'Q4b'", (x,)); con.commit()
    bank_fixes.apply(con); con.commit()
    assert con.execute("SELECT shared FROM questions WHERE assessment_id = ? AND qno = 'Q4b'", (x,)).fetchone()[0] == "My own wording"
