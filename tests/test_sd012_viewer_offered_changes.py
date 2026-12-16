"""SD-012: a view-only relative was offered changes that are always refused ("View only", 403): on My children the details, year,
test choices and password forms and a 'Set a test' link; on Overview and Results the 'Download ... for Claude' tools and the
'Upload an evaluation' links. Now the relative sees the values only; a parent or guardian still gets every form."""
import re

CHILD_FORMS = ('name="act" value="update"', 'name="act" value="year"', 'name="act" value="exam_prefs"', 'name="act" value="reset"')
CLAUDE_TOOLS = ("Download all", "Download ticked for Claude", "/parent/upload-evaluation", 'name="ids"')


def test_my_children_shows_a_view_only_relative_the_values_without_forms(clients, portal):
    page = clients["viewer"].text(clients["viewer"].get("/parent/students"))
    assert not [f for f in CHILD_FORMS if f in page], "change forms offered"
    assert "Set this password" not in page and "/parent/set-test" not in page
    assert "view-only access" in page
    email = portal.one("SELECT email FROM users WHERE id = ?", (portal.ids["student"],))[0]
    assert email in page and ("Practice (relaxed)" in page or "Exam (like school)" in page)


def test_overview_and_results_offer_a_view_only_relative_no_evaluation_tools(clients):
    v = clients["viewer"]
    for path in ("/parent", "/parent/results"):
        page = v.text(v.get(path))
        assert not [t for t in CLAUDE_TOOLS if t in page], path
        assert not re.search(r'<form method="post" action="/parent/download"', page), path
    assert "Download Excel" in v.text(v.get("/parent"))                          # one attempt's answers still download (a GET it may use)


def test_a_parent_or_guardian_still_gets_every_form(clients):
    p = clients["parent"]
    page = p.text(p.get("/parent/students"))
    assert all(f in page for f in CHILD_FORMS) and "/parent/set-test" in page
    assert "Download all" in p.text(p.get("/parent")) and "Download ticked for Claude" in p.text(p.get("/parent/results"))
