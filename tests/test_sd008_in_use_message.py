"""SD-008 (found by the Phase 3 route matrix, 15 Dec 2026): the "tests in use can't be changed" request hook ran before the permission check, for
every signed-in account. A student, admin, auditor or another family's child posting to a question-bank action got "Practice Test 3 can't be
changed ... it's set for Prangshu and still to do" instead of 403 (and the forbidden-page defence didn't count it), and another family's parent
saw the other family's child's name. Now accounts without question-bank rights get 403, and a child's name is shown only to someone who may
see that child (the child, their linked parents and relatives, god mode)."""
import pytest
from studyportal import scheduling
from tests.conftest import csrf_of, text

LOCKED = ["delete", "questions/delete", "marks", "time", "toggle"]


def scheduled_test(p):
    return p.one("SELECT assessment_id FROM assignments WHERE id = ?", (p.ids["assignment"],))[0]


@pytest.mark.parametrize("who", ["student", "student2", "admin", "auditor"])
@pytest.mark.parametrize("action", LOCKED)
def test_accounts_without_question_bank_rights_get_403(clients, portal, who, action):
    c = clients[who]; aid = scheduled_test(portal)
    r = c.post(f"/parent/content/{aid}/{action}", {"csrf": csrf_of(c, "/account")}, follow=False)
    assert r.status_code == 403, (who, action, r.status_code, r.headers.get("Location"))
    assert "can't be changed" not in text(c.get("/account")), "no 'test in use' message may follow a refused request"


def test_another_familys_parent_is_not_told_the_childs_name(clients, portal):
    c = clients["parent2"]; aid = scheduled_test(portal)
    page = text(c.post(f"/parent/content/{aid}/toggle", {"csrf": csrf_of(c, "/parent/content")}))
    assert "can't be changed" in page and "Prangshu" not in page and "a child in another family" in page


def test_the_childs_own_parent_still_sees_the_name(clients, portal):
    c = clients["parent"]; aid = scheduled_test(portal)
    page = text(c.post(f"/parent/content/{aid}/toggle", {"csrf": csrf_of(c, "/parent/content")}))
    assert "can't be changed" in page and "Prangshu" in page


def test_question_edit_page_hides_another_familys_child(clients, portal):
    aid = scheduled_test(portal); qid = portal.one("SELECT id FROM questions WHERE assessment_id = ? ORDER BY id", (aid,))[0]
    assert "Prangshu" not in text(clients["parent2"].get(f"/parent/content/questions/{qid}/edit"))
    assert "Prangshu" in text(clients["parent"].get(f"/parent/content/questions/{qid}/edit"))


def test_in_use_outside_a_request_still_names_the_child(portal):
    """Scripts and checks that run outside a page (no one signed in) keep the full reason."""
    assert "Prangshu" in (scheduling.in_use(portal.con, scheduled_test(portal)) or "")
