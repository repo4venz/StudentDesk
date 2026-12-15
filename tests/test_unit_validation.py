"""Unit tests: input validation, boundaries, escaping, SQL injection and wording."""
import re, html
import pytest
from tests.conftest import csrf_of, text
from studyportal import fieldrules
from werkzeug.datastructures import MultiDict

XSS = ["<script>alert(1)</script>", "\"><img src=x onerror=alert(1)>", "'><svg onload=alert(1)>", "javascript:alert(1)"]
SQLI = ["' OR '1'='1", "1; DROP TABLE users; --", "%' --", "\" OR \"\"=\"", "') UNION SELECT password_hash FROM users --"]


@pytest.mark.parametrize("n, one, many, expected", [(0, "day", None, "0 days"), (1, "day", None, "1 day"), (2, "day", None, "2 days"), (1, "minute", None, "1 minute"),
                                                    (2, "minute", None, "2 minutes"), ("1", "entry", "entries", "1 entry"), (3, "entry", "entries", "3 entries"),
                                                    (1.0, "mark", None, "1.0 mark"), ("2.5", "mark", None, "2.5 marks"), ("lots", "day", None, "lots days")])
def test_plural_wording(portal, n, one, many, expected):
    assert portal.app.jinja_env.filters["plural"](n, one, many) == expected


@pytest.mark.parametrize("field, value, ok", [("name", "", True), ("name", "   ", True), ("name", "x" * 120, True), ("name", "x" * 121, False), ("name", "Ünïcödé 名前 " * 8, True),
                                              ("port", "1", True), ("port", "65535", True), ("port", "0", False), ("port", "65536", False), ("port", "-1", False), ("port", "abc", False),
                                              ("phone", "+44 7700 900123", True), ("phone", "call me", False), ("email", "a@b.co", True), ("email", "not-an-email", False),
                                              ("email", "1", True), ("parent_email", "a@b.co, c@d.org", True), ("q12", "x" * 300000, True)])
def test_field_rules_boundaries(field, value, ok):
    assert (not fieldrules.problems(MultiDict([(field, value)]), "anything")) == ok


@pytest.mark.parametrize("payload", XSS)
def test_typed_text_is_escaped_everywhere_it_is_shown(portal, clients, payload):
    p = clients["parent"]
    p.post("/account", {"csrf": csrf_of(p), "act": "details", "email": "dad@example.com", "description": payload, "phone": ""})
    asg = portal.ids["assignment"]
    p.post(f"/parent/assignments/{asg}", {"csrf": csrf_of(p), "due": "", "open_date": "", "mode": "practice", "note": payload[:100]})
    for page in ("/account", "/parent/assignments", f"/parent/assignments/{asg}", f"/tests?q={payload}", f"/help?q={payload}", f"/go?id={payload}"):
        body = p.get(page).get_data(as_text=True)
        if payload.startswith("javascript:"): assert 'href="javascript:' not in body.lower(), page      # plain text is harmless; never a link
        else: assert payload not in body, page                                                       # markup is never raw
        assert "{{7*7}}" not in body or "49" not in body


def test_template_code_typed_in_is_not_run(portal, clients):
    p = clients["parent"]
    p.post("/account", {"csrf": csrf_of(p), "act": "details", "email": "dad@example.com", "description": "{{ 7*7 }} {% if 1 %}yes{% endif %}", "phone": ""})
    body = text(p.get("/account"))
    assert "{{ 7*7 }}" in body and "49 yes" not in body


@pytest.mark.parametrize("payload", SQLI)
@pytest.mark.parametrize("page", ["/tests?words={}", "/help?q={}", "/admin/errors?q={}", "/parent/audit?text={}", "/go?id={}", "/parent/assignments?state={}"])
def test_sql_injection_is_harmless(portal, clients, payload, page):
    who = clients["admin"] if page.startswith(("/admin", "/parent/audit")) else clients["parent"]
    users = portal.one("SELECT COUNT(*) FROM users")[0]
    r = who.get(page.format(payload))
    assert r.status_code in (200, 404), (page, r.status_code)
    body = r.get_data(as_text=True)
    assert "sqlite3" not in body and "OperationalError" not in body and "syntax error" not in body
    assert portal.one("SELECT COUNT(*) FROM users")[0] == users


@pytest.mark.parametrize("value, accepted", [("0", True), ("max", True), ("-1", False), ("max+1", False), ("abc", False), ("", None)])
def test_quick_mark_boundaries(portal, clients, value, accepted):
    """Marking one answer at a time: 0 and the full mark are fine; negative, too high or text are refused; blank isn't a mark."""
    p = clients["parent"]; tid = portal.ids["submitted"]
    r_ = portal.one("SELECT r.question_id, q.marks FROM responses r JOIN questions q ON q.id = r.question_id WHERE r.attempt_id = ? ORDER BY q.pos LIMIT 1", (tid,))
    v = {"max": f"{r_[1]:g}", "max+1": f"{r_[1] + 1:g}"}.get(value, value)
    p.post("/parent/marking/quick", {"csrf": csrf_of(p, "/parent/marking/quick"), "tid": tid, "qid": r_[0], "mark": v, "feedback": ""})
    got = portal.one("SELECT marks FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, r_[0]))[0]
    if accepted is True: assert got is not None and abs(got - float(v)) < 1e-9
    else: assert got is None or (0 <= got <= r_[1])


def test_field_limits_reach_the_page(clients):
    body = clients["parent"].get("/account").get_data(as_text=True)
    assert re.search(r'name="email"[^>]*maxlength="254"', body) or re.search(r'maxlength="254"[^>]*name="email"', body)


def test_regression_port_zero_is_refused():
    """Bug 34-02: port 0 slipped past the field rules because "0" also looks like a tick box's value; only the 'email' tick box is exempt now."""
    assert fieldrules.problems(MultiDict([("port", "0")]), "x") and fieldrules.problems(MultiDict([("smtp_port", "0")]), "x")
    assert not fieldrules.problems(MultiDict([("email", "1")]), "x")
