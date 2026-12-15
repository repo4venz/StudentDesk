"""SD-004 (found while triaging bandit in Phase 2, 15 Dec 2026): about 40 checks used str.isdigit(), which is true for characters such as "²" and "³"
(digits, but not decimal) that int() rejects. A crafted address gave a 500 (an error-log entry), and a few settings could be saved as "²" and then
broke the feature that reads them for everyone. Number checks now accept ASCII digits only (fieldrules.whole_number)."""
import os, re
import pytest
from studyportal import fieldrules
from tests.conftest import csrf_of

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("v,ok", [("0", True), ("42", True), ("65535", True), ("", False), (" 1", False), ("-1", False), ("1.5", False),
                                  ("²", False), ("1²", False), ("³", False), ("٣", False), ("１２", False), (None, False), (7, False)])
def test_whole_number_accepts_ascii_digits_only(v, ok):
    assert fieldrules.whole_number(v) is ok
    if ok: int(v)


@pytest.mark.parametrize("role,url", [("parent", "/parent/surprise?topic=%C2%B2"), ("parent", "/parent/activity?who=%C2%B2"),
                                      ("parent", "/parent/content/questions?subject=%C2%B2&topic=%C2%B3"), ("god", "/parent/activity?who=%C2%B2")])
def test_superscript_digits_in_the_address_are_ignored_not_a_500(clients, role, url):
    r = clients[role].get(url)
    assert r.status_code == 200, f"{url} gave {r.status_code}"


def test_superscript_digits_posted_to_a_form_are_refused_not_a_500(clients):
    c = clients["parent"]
    r = c.post("/parent/surprise", {"csrf": csrf_of(c, "/parent/surprise"), "topic": "²", "qid": "³"})
    assert r.status_code < 500


def test_settings_never_store_a_value_int_cannot_read(clients, portal):
    c = clients["admin"]
    r = c.post("/parent/settings", {"csrf": csrf_of(c, "/parent/settings"), "part": "claude", "claude_daily_cap": "²", "help_claude_daily": "³"})
    assert r.status_code < 500
    for k in ("claude_daily_cap", "help_claude_daily"):
        row = portal.one("SELECT value FROM settings WHERE key = ?", (k,))
        if row and row[0]: int(row[0])                                            # whatever was saved, the features that read it can use it


def test_no_bare_isdigit_left_on_input():
    """Every number check in the portal goes through fieldrules.whole_number (templates use Jinja's |int, which never raises)."""
    found = []
    for folder, names in ((os.path.join(APP, "studyportal"), None), (APP, ("manage.py", "serve.py", "run.py"))):
        for fn in names or sorted(os.listdir(folder)):
            if not fn.endswith(".py") or fn == "fieldrules.py": continue
            for i, line in enumerate(open(os.path.join(folder, fn), encoding="utf-8"), 1):
                if re.search(r"\.isdigit\(\)", line): found.append(f"{fn}:{i}")
    assert not found, "use fieldrules.whole_number instead of .isdigit(): " + ", ".join(found)
