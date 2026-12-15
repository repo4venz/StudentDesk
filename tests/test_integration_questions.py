"""Integration: searching and editing questions, the upload checks, pictures on questions and answers, and shared information."""
import io, re, os
import pytest
from openpyxl import load_workbook
from studyportal import excel_io
from tests.conftest import csrf_of, text
from tests.test_unit_pictures_and_bank import png, jpg, SVG


@pytest.mark.parametrize("params, rule", [
    ("kind=Homework", lambda r: "Homework" in r), ("qtype=MCQ", lambda r: "Multiple choice" in r), ("marks_min=4&marks_max=6", None), ("pics=with", None),
    ("q=magnification", None), ("test=Homework+3B", lambda r: "Homework 3B" in r), ("year=Year+7&subject=1", None)])
def test_search_filters(portal, clients, params, rule):
    p = clients["parent"]; h = text(p.get("/parent/content/questions?" + params))
    n = int(re.search(r"([\d,]+) questions? found", h).group(1).replace(",", ""))
    assert n > 0
    rows = re.findall(r"<tr><td><strong>.*?</tr>", p.get("/parent/content/questions?" + params).get_data(as_text=True), re.S)
    if rule: assert rows and all(rule(text_ := re.sub("<[^>]+>", " ", r)) for r in rows), params
    if params.startswith("q="):                                       # words match the question, its shared information, its answer or its ID
        assert n == portal.one("SELECT COUNT(*) FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.generated = 0 AND x.active = 1 AND "
                               "(q.text LIKE '%magnification%' OR q.shared LIKE '%magnification%' OR q.answer LIKE '%magnification%' OR q.uid LIKE '%magnification%')")[0]
    if "marks_min" in params:
        assert all(4 <= float(m) <= 6 for m in re.findall(r'<td class="num">([\d.]+)</td>', p.get("/parent/content/questions?" + params).get_data(as_text=True)))


@pytest.mark.parametrize("payload", ["' OR 1=1 --", "%' UNION SELECT password_hash FROM users --", "<script>alert(1)</script>"])
def test_search_is_safe(portal, clients, payload):
    r = clients["parent"].get("/parent/content/questions", query_string={"q": payload, "section": payload, "test": payload, "marks_min": payload})
    assert r.status_code == 200 and "<script>alert(1)</script>" not in r.get_data(as_text=True) and "OperationalError" not in r.get_data(as_text=True)


@pytest.mark.parametrize("who", ["student", "viewer", "anon", "parent2"])
def test_search_and_edit_need_the_right_person(portal, clients, who):
    qid = portal.one("SELECT id FROM questions LIMIT 1")[0]
    c = clients[who]
    assert c.get("/parent/content/questions", follow=False).status_code in ((302, 303, 403) if who != "parent2" else (200,))
    if who != "parent2": assert c.get(f"/parent/content/questions/{qid}/edit", follow=False).status_code in (302, 303, 403)


def fresh_question(portal, qtype="Text"):
    """A question in a test nobody has taken and nobody is set."""
    return portal.one("SELECT q.id FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.generated = 0 AND x.active = 1 AND q.qtype = ? "
                      "AND x.id NOT IN (SELECT assessment_id FROM attempts) AND x.id NOT IN (SELECT assessment_id FROM assignments) ORDER BY q.id LIMIT 1", (qtype,))[0]


def form_for(portal, qid, **over):
    q = portal.one("SELECT * FROM questions WHERE id = ?", (qid,))
    f = {"section": q["section"] or "", "shared": q["shared"] or "", "text": q["text"], "answer": q["answer"] or "x", "marks": f"{q['marks']:g}"}
    import json
    for k, o in zip("ABCD", json.loads(q["options"] or "[]") + ["", "", "", ""]): f[f"opt{k}"] = o
    f.update(over); return f


def test_edit_in_place_when_nobody_has_taken_it(portal, clients):
    p = clients["parent"]; qid = fresh_question(portal)
    r = p.post(f"/parent/content/questions/{qid}/edit", dict(form_for(portal, qid, text="A clearer question?", marks="3"), csrf=csrf_of(p)))
    assert "changed straight away" in text(r)
    q = portal.one("SELECT text, marks FROM questions WHERE id = ?", (qid,))
    assert q["text"] == "A clearer question?" and q["marks"] == 3


def test_edit_makes_a_new_version_when_taken_before(portal, clients):
    p = clients["parent"]; aid = portal.one("SELECT assessment_id FROM attempts WHERE id = ?", (portal.ids["evaluated"],))[0]
    qid = portal.one("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (aid,))[0]; before = portal.one("SELECT text FROM questions WHERE id = ?", (qid,))[0]
    r = p.post(f"/parent/content/questions/{qid}/edit", dict(form_for(portal, qid, text="Reworded for clarity"), csrf=csrf_of(p)))
    assert "Saved as a new version" in text(r)
    assert portal.one("SELECT text FROM questions WHERE id = ?", (qid,))[0] == before and portal.one("SELECT active FROM assessments WHERE id = ?", (aid,))[0] == 0
    assert portal.one("SELECT COUNT(*) FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.active = 1 AND q.text = 'Reworded for clarity'")[0] == 1


def test_edit_refused_while_in_use(portal, clients):
    p = clients["parent"]; aid = portal.one("SELECT assessment_id FROM attempts WHERE id = ?", (portal.ids["submitted"],))[0]
    qid = portal.one("SELECT id FROM questions WHERE assessment_id = ? LIMIT 1", (aid,))[0]; before = portal.one("SELECT text FROM questions WHERE id = ?", (qid,))[0]
    h = text(p.post(f"/parent/content/questions/{qid}/edit", dict(form_for(portal, qid, text="Changed"), csrf=csrf_of(p))))
    assert "can't be changed right now" in h and portal.one("SELECT text FROM questions WHERE id = ?", (qid,))[0] == before


@pytest.mark.parametrize("over, message", [({"text": "  "}, "can't be empty"), ({"marks": "0"}, "Marks must be"), ({"marks": "101"}, "Marks must be"), ({"marks": "lots"}, "Marks must be"),
                                           ({"answer": ""}, "Give the answer")])
def test_edit_validation(portal, clients, over, message):
    p = clients["parent"]; qid = fresh_question(portal); before = portal.one("SELECT text, marks FROM questions WHERE id = ?", (qid,))
    h = text(p.post(f"/parent/content/questions/{qid}/edit", dict(form_for(portal, qid, **over), csrf=csrf_of(p))))
    assert message in h and "Nothing was saved" in h and tuple(portal.one("SELECT text, marks FROM questions WHERE id = ?", (qid,))) == tuple(before)


def test_multiple_choice_needs_a_real_letter(portal, clients):
    p = clients["parent"]; qid = fresh_question(portal, "MCQ")
    h = text(p.post(f"/parent/content/questions/{qid}/edit", dict(form_for(portal, qid, answer="E"), csrf=csrf_of(p))))
    assert "must be the letter of one of the options" in h


def test_pictures_added_removed_and_disguised_files_refused(portal, clients):
    p = clients["parent"]; qid = fresh_question(portal)
    f = dict(form_for(portal, qid), csrf=csrf_of(p)); f["add_images"] = [(io.BytesIO(png()), "a.png"), (io.BytesIO(jpg()), "b.jpg")]; f["add_answer_images"] = [(io.BytesIO(png()), "ans.png")]
    had = len([x for x in (portal.one("SELECT images FROM questions WHERE id = ?", (qid,))[0] or "").split(";") if x])
    p.post(f"/parent/content/questions/{qid}/edit", f, content_type="multipart/form-data")
    q = portal.one("SELECT images, answer_images FROM questions WHERE id = ?", (qid,))
    assert len([x for x in q["images"].split(";") if x]) == had + 2 and q["answer_images"] and all(os.path.exists(os.path.join(portal.app.config["MEDIA_DIR"], n)) for n in q["images"].split(";"))
    first = q["images"].split(";")[-1]
    f = dict(form_for(portal, qid), csrf=csrf_of(p)); f["remove_img"] = [first]; f["add_images"] = [(io.BytesIO(SVG), "evil.svg")]
    h = text(p.post(f"/parent/content/questions/{qid}/edit", f, content_type="multipart/form-data"))
    assert "can't be used" in h and "Nothing was saved" in h and first in portal.one("SELECT images FROM questions WHERE id = ?", (qid,))[0]
    f = dict(form_for(portal, qid), csrf=csrf_of(p)); f["remove_img"] = [first]
    p.post(f"/parent/content/questions/{qid}/edit", f, content_type="multipart/form-data")
    assert first not in portal.one("SELECT images FROM questions WHERE id = ?", (qid,))[0]


def test_edit_needs_the_security_token(portal, clients):
    qid = fresh_question(portal)
    assert clients["parent"].post(f"/parent/content/questions/{qid}/edit", form_for(portal, qid, text="x"), follow=False).status_code == 400


def upload(client, xlsx, files):
    p = client; data = {"csrf": csrf_of(p, "/parent/content"), "file": (io.BytesIO(xlsx), "bank.xlsx"), "year": "Year 7", "images": [(io.BytesIO(b), n) for n, b in files]}
    r = p.post("/parent/content/upload", data, content_type="multipart/form-data", follow=False)
    tok = r.headers["Location"].rstrip("/").split("/")[-1]
    return tok, text(p.get(f"/parent/content/upload/{tok}")), p.get(f"/parent/content/upload/{tok}").get_data(as_text=True)


def test_upload_checks_explain_every_problem(portal, clients):
    aid = portal.one("SELECT x.id FROM assessments x WHERE x.generated = 0 AND x.active = 1 AND x.id NOT IN (SELECT assessment_id FROM attempts) AND x.id NOT IN (SELECT assessment_id FROM assignments) ORDER BY x.id DESC LIMIT 1")[0]
    wb = load_workbook(io.BytesIO(excel_io.export_questions(portal.con, [aid]))); ws = wb["Questions"]; h = [c.value for c in ws[1]]
    ws.cell(2, h.index("Images") + 1, value="new-pic.png; missing.png"); ws.cell(3, h.index("Answer Images") + 1, value="ans.png")
    ws.append([c.value for c in ws[2]])                                                    # the same question number twice
    b = io.BytesIO(); wb.save(b)
    tok, page, raw = upload(clients["parent"], b.getvalue(), [("new-pic.png", png()), ("ans.png", jpg()), ("unused.png", png()), ("bad.svg", SVG), ("fake.png", b"<html>no</html>")])
    assert "Checks before importing" in page
    assert "bad.svg" in page and "fake.png" in page and "can't be used" in page and "isn't really a PNG" in page          # refused, with reasons
    assert "missing.png" in page and "weren't uploaded" in page                                                               # named but not uploaded
    assert "unused.png" in page and "used by any question" in page                                                            # uploaded but unused
    assert "appears twice" in page and "Q1*" in page                                                                          # repeated question number: reported, nothing lost
    assert not os.path.exists(os.path.join(portal.app.config["MEDIA_DIR"], "bad.svg"))


def test_picture_only_change_is_detected_and_force_update_applies_it(portal, clients):
    p = clients["parent"]
    aid = portal.one("SELECT x.id FROM assessments x WHERE x.generated = 0 AND x.active = 1 AND x.id NOT IN (SELECT assessment_id FROM attempts) AND x.id NOT IN (SELECT assessment_id FROM assignments) ORDER BY x.id DESC LIMIT 1")[0]
    code = portal.one("SELECT code FROM assessments WHERE id = ?", (aid,))[0]
    wb = load_workbook(io.BytesIO(excel_io.export_questions(portal.con, [aid]))); ws = wb["Questions"]; h = [c.value for c in ws[1]]
    ws.cell(2, h.index("Images") + 1, value="replacement.png"); ws.cell(2, h.index("Answer Images") + 1, value="answer-diagram.png")
    b = io.BytesIO(); wb.save(b)
    tok, page, raw = upload(p, b.getvalue(), [("replacement.png", png()), ("answer-diagram.png", png())])
    assert re.search(r'name="confirm" value="upd\|', raw) and "images" in page and "Force update" in page
    p.post(f"/parent/content/upload/{tok}/import", {"csrf": csrf_of(p, "/parent/content"), "existing": "add", "confirm_all": "1"})
    nq = portal.one("SELECT q.images, q.answer_images FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.code = ? AND x.active = 1 ORDER BY q.pos LIMIT 1", (code,))
    assert nq["images"] and nq["answer_images"] and nq["images"].endswith(".png")


def test_claude_prompt_explains_pictures():
    p = excel_io.CLAUDE_CREATE_PROMPT
    assert "Don't add pictures" not in p and "Answer Images" in p and "semicolons" in p and "img:" in p and "Pictures" in p and "in Q1" in p


def test_shared_information_shows_with_every_question(portal, clients):
    s = clients["student"]
    aid = portal.one("SELECT x.id FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE s.name = 'Biology' AND x.code = 'Homework 3B' AND x.active = 1")[0]
    h = s.post(f"/start/{aid}", {"csrf": csrf_of(s, "/student")}).get_data(as_text=True)
    assert h.count('class="shared"') >= 4 and "Read the information for this question again" in h
