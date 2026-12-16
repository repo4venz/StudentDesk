"""SD-005 (found by the Phase 3 route matrix, 15 Dec 2026): a student's "Make a test" with an empty or non-number subject, and "Quick quiz" with a
non-number subject, gave a 500 (SY-MAKE-TEST-FB03): build_test() and quick_quiz() turned the subject into a number without checking it.
They now say what's wrong and go back, like every other refusal on the desk."""
import pytest
from tests.conftest import csrf_of, text


@pytest.mark.parametrize("subject", ["", "abc", "²", "1 OR 1=1", "999999"])
def test_make_test_with_a_bad_subject_says_so(clients, portal, subject):
    c = clients["student"]; before = portal.one("SELECT COUNT(*) FROM assessments")[0]
    r = c.post("/student/make-test", {"csrf": csrf_of(c, "/student"), "kind": "quiz", "subject_id": subject}, follow=False)
    assert r.status_code == 302, f"subject {subject!r}: {r.status_code}"
    page = text(c.get(r.headers["Location"]))
    assert "subject" in page.lower() and portal.one("SELECT COUNT(*) FROM assessments")[0] == before


@pytest.mark.parametrize("subject", ["", "abc", "²", "999999"])
def test_quick_quiz_with_a_bad_subject_says_so(clients, portal, subject):
    c = clients["student"]
    r = c.post("/student/quiz", {"csrf": csrf_of(c, "/student"), "subject_id": subject}, follow=False)
    assert r.status_code == 302, f"subject {subject!r}: {r.status_code}"


def test_make_test_still_works_with_a_real_subject(clients, portal):
    import re
    c = clients["student"]
    sid = re.search(r'/student/subject/(\d+)', c.get("/student").get_data(as_text=True)).group(1)       # a subject on the child's own desk
    r = c.post("/student/make-test", {"csrf": csrf_of(c, "/student"), "kind": "quiz", "subject_id": str(sid)}, follow=False)
    loc = r.headers.get("Location", "")
    assert r.status_code == 302 and ("/attempt/" in loc or "/exam/" in loc), (r.status_code, loc)
