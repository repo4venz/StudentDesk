"""SD-007 (found by the Phase 3 route matrix, 15 Dec 2026): the question bank is shared by every family on the portal, but deleting a test, some of its
questions or a whole subject also deleted every child's attempts and answers there, so one family's parent could wipe another family's marked work
("Deleted Biology: Practice Test 1 and its 1 attempt(s)"). Now such a delete is refused while children in another family have work there
(god mode excepted); a family can still delete what only its own children used, and hiding keeps everyone's work."""
import re
from tests.conftest import csrf_of, text


def counts(p, aid):
    return (p.one("SELECT COUNT(*) FROM assessments WHERE id = ?", (aid,))[0], p.one("SELECT COUNT(*) FROM attempts WHERE assessment_id = ?", (aid,))[0],
            p.one("SELECT COUNT(*) FROM responses r JOIN attempts t ON t.id = r.attempt_id WHERE t.assessment_id = ?", (aid,))[0])


def test_other_family_cannot_delete_a_test_with_our_marked_work(clients, portal):
    p = portal; aid = p.ids["assessment"]; before = counts(p, aid); assert before[1] >= 1
    c = clients["parent2"]
    page = text(c.post(f"/parent/content/{aid}/delete", {"csrf": csrf_of(c, "/parent/content")}))
    assert counts(p, aid) == before, "family 1's test, attempt and answers must all still be there"
    assert "another family" in page and "Prangshu" not in page


def test_other_family_cannot_delete_questions_we_answered(clients, portal):
    p = portal; aid = p.ids["assessment"]; before = counts(p, aid)
    qids = [r[0] for r in p.q("SELECT id FROM questions WHERE assessment_id = ? ORDER BY id LIMIT 2", (aid,))]
    c = clients["parent2"]
    page = text(c.post(f"/parent/content/{aid}/questions/delete", {"csrf": csrf_of(c, "/parent/content"), "qid": [str(q) for q in qids]}))
    assert counts(p, aid) == before and p.one(f"SELECT COUNT(*) FROM questions WHERE id IN ({qids[0]}, {qids[1]})")[0] == 2
    assert "another family" in page


def test_other_family_cannot_delete_a_subject_with_our_work(clients, portal):
    p = portal; aid = p.ids["assessment"]
    sid, name = p.one("SELECT s.id, s.name FROM subjects s JOIN assessments x ON x.subject_id = s.id WHERE x.id = ?", (aid,))
    before = counts(p, aid)
    c = clients["parent2"]
    page = text(c.post(f"/parent/subject/{sid}/delete", {"csrf": csrf_of(c, "/parent/content"), "confirm_name": name}))
    assert counts(p, aid) == before and p.one("SELECT COUNT(*) FROM subjects WHERE id = ?", (sid,))[0] == 1
    assert "another family" in page


def test_a_family_can_still_delete_a_test_only_its_own_children_used(clients, portal):
    p = portal; aid = p.ids["assessment"]
    c = clients["parent"]
    page = text(c.post(f"/parent/content/{aid}/delete", {"csrf": csrf_of(c, "/parent/content")}))
    assert counts(p, aid)[0] == 0 and re.search(r"Deleted .* and its 1 attempt", page)


def test_god_mode_can_still_delete_any_test(clients, portal):
    p = portal; aid = p.ids["assessment"]
    c = clients["god"]
    c.post(f"/parent/content/{aid}/delete", {"csrf": csrf_of(c, "/parent/content")})
    assert counts(p, aid)[0] == 0


def test_hiding_keeps_everyones_work(clients, portal):
    p = portal; aid = p.ids["assessment"]; before = counts(p, aid)
    c = clients["parent2"]
    c.post(f"/parent/content/{aid}/toggle", {"csrf": csrf_of(c, "/parent/content")})
    assert counts(p, aid) == before
