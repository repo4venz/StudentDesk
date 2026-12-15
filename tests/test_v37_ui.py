"""Version 37: tidier overview pages, plain account-type words, UK dates on pages (never in exports, form values or sort keys).
Every test runs on its own temporary portal (conftest.py)."""
import datetime, io, re
import pytest
from openpyxl import load_workbook
from tests.conftest import text
from studyportal import timekeeper
from studyportal.routes_v37 import uk_date, role_label, role_short

ISO = re.compile(r"\b20\d\d-\d\d-\d\d\b")


# ============================================================================================== the helpers
@pytest.mark.parametrize("value, with_time, shown", [
    ("2026-12-17", False, "17 Dec 2026"), ("2026-12-17 16:05:00", False, "17 Dec 2026"), ("2026-12-17 16:05:00", True, "17 Dec 2026, 16:05"),
    ("2026-12-17T08:30:00", True, "17 Dec 2026, 08:30"), ("2026-01-02", True, "2 Jan 2026"), ("", False, ""), (None, True, ""),
    ("not a date", False, "not a date"), ("Tue 15 Dec 2026, 14:00", True, "Tue 15 Dec 2026, 14:00")])
def test_uk_date(value, with_time, shown):
    assert uk_date(value, with_time) == shown


def test_account_types_in_plain_words():
    assert role_label({"role": "admin", "user_type": "auditor"}) == "Auditor (read only)"
    assert role_label({"role": "parent", "user_type": "viewer"}) == "Relative (view only)"
    assert role_label({"role": "parent", "user_type": "guardian", "admin_rights": 1}) == "Parent or guardian with admin rights"
    assert role_label({"role": "god"}) == "Super administrator" and role_short({"role": "god"}) == "Super admin"
    assert role_short({"role": "parent", "user_type": "guardian", "admin_rights": 1}) == "Parent, admin" and role_short({"role": "admin", "user_type": "auditor"}) == "Auditor"


# ============================================================================================== Student desk
def add_work(portal, note="", due=None, code=None):
    """One more piece of work set by the parent (optionally with a long title)."""
    con = portal.con; aid = portal.one("SELECT id FROM assessments WHERE generated = 0 AND active = 1 AND kind = 'Homework' ORDER BY id DESC LIMIT 1")[0]
    if code: con.execute("UPDATE assessments SET code = ? WHERE id = ?", (code, aid))
    con.execute("INSERT INTO assignments(mode, student_id, assessment_id, due_date, note, created_at, created_by) VALUES ('practice', ?, ?, ?, ?, datetime('now'), ?)",
                (portal.ids["student"], aid, due, note, portal.ids["parent"])); con.commit()
    return aid


def test_student_desk_work_list_is_one_aligned_grid_with_uk_dates(portal, clients):
    add_work(portal, note="Read the chapter first, then answer every question in full sentences", code="Homework with a deliberately long title that has to wrap")
    h = clients["student"].get("/student").get_data(as_text=True)
    assert 'class="rows worklist"' in h and 'class="span-all"' in h and "Set by your parent" in h
    wl = h.split('class="rows worklist"')[1].split("</ul>")[0]
    rows = wl.split("<li>")[1:]
    assert len(rows) >= 4 and all(all(c in r for c in ('class="wl-title"', 'class="wl-due', 'class="wl-state"', 'class="wl-act"')) for r in rows)   # every row has all four cells
    due = (timekeeper.today() + datetime.timedelta(days=3))
    assert f"due {due.day} {due:%b %Y}" in wl and not ISO.search(re.sub(r'(action|href|value)="[^"]*"', "", wl))
    assert 'class="tag tag-open">to do' in wl


def test_review_and_revision_empty_states_are_compact_and_the_flashcards_link_has_room(portal, clients):
    h = clients["student"].get("/student").get_data(as_text=True)
    assert '<body class="overview' in h
    card = h.split('<section class="sheet two today-card">')[1].split("</section>")[0]
    assert "No exam dates yet" in card and re.findall(r'class="empty[^"]*"', card) and all(c == 'class="empty compact"' for c in re.findall(r'class="empty[^"]*"', card))
    assert 'class="small flashlink"' in card and "Flashcards from my mistakes" in card


def test_overview_pages_use_the_compact_layout(portal, clients):
    for who, page in (("student", "/student"), ("parent", "/parent"), ("admin", "/admin")):
        assert '<body class="overview' in clients[who].get(page).get_data(as_text=True), page


def test_overdue_and_due_soon_dates_are_uk_style(portal, clients):
    add_work(portal, due=(timekeeper.today() - datetime.timedelta(days=2)).isoformat())
    h = text(clients["student"].get("/student")); d = timekeeper.today() - datetime.timedelta(days=2)
    assert f"was due {d.day} {d:%b %Y} (2 days ago)" in h


# ============================================================================================== Parent overview and question bank
def test_waiting_for_evaluation_rows_keep_title_child_and_actions_apart(portal, clients):
    h = clients["parent"].get("/parent").get_data(as_text=True)
    ev = h.split('class="rows evallist"')[1].split("</ul>")[0]
    assert 'class="ev-title"' in ev and re.search(r'class="ev-who muted small">[^<(]+, attempt \d+</span>', ev)      # no brackets squeezed into the title
    assert 'class="ev-meta"' in ev and 'class="when muted small"' in ev and "Download Excel" in ev


def test_question_bank_row_actions_are_one_compact_group(portal, clients):
    h = clients["parent"].get("/parent/content").get_data(as_text=True)
    acts = re.findall(r'<div class="rowacts">(.*?)</div>', h, re.S)
    assert acts and all(">Open</a>" in a and ">Excel</a>" in a and (">Hide</button>" in a or ">Show</button>" in a) and ">Delete</button>" in a for a in acts)
    assert all(a.count('class="sep"') == 3 for a in acts)
    assert '<textarea id="claude-prompt"' in h and 'class="sr-only">Actions<' in h


# ============================================================================================== Admin > Users
def test_admin_users_table_uses_plain_words_and_labels_for_phones(portal, clients):
    for who in ("admin", "god"):
        h = clients[who].get("/admin/users").get_data(as_text=True)
        table = h.split('<table class="data users">')[1].split("</table>")[0]
        assert "<th>Account type</th>" in table and "Auditor (read only)" in table and "Relative (view only)" in table and "Parent or guardian" in table
        kinds = set(re.findall(r'data-label="Account type">([^<]*)', table))
        assert kinds and kinds <= {"Administrator", "Auditor (read only)", "Parent or guardian", "Parent or guardian with admin rights", "Relative (view only)", "Student"}, kinds
        assert "god mode" not in table.lower()
        tds = re.findall(r"<td[^>]*>", table); assert tds and all("data-label=" in t for t in tds)
        assert re.search(r'class="tag tag-done">Active<', table)
    h = text(clients["admin"].get("/admin/users"))
    assert "Only the super administrator can change accounts with admin rights" in h and "god mode" not in h.lower()


def test_header_shows_a_short_account_type_and_never_god_mode_twice(portal, clients):
    h = text(clients["god"].get("/admin")); chip = re.search(r'<span class="whoami"[^>]*>(.*?)</span></span>', h, re.S).group(1)
    assert chip.count("God mode") == 1 and "Super administrator" in chip
    h = text(clients["auditor"].get("/admin")); assert re.search(r'<span class="whoami" title="Signed in as Auditor \(read only\)">Auditor <span class="role">Auditor</span>', h)
    h = text(clients["viewer"].get("/parent")); assert '<span class="role">Relative</span>' in h


# ============================================================================================== help
def test_the_new_help_article_is_in_a_section_and_can_be_found(portal, clients):
    from studyportal import help_content as HC
    assert HC.section_of("password-set-link") == "Getting started" and all(HC.section_of(a["id"]) != "More help" for a in HC.A)
    assert "Choosing your own password after someone set one for you" in text(clients["student"].get("/help?q=choose+your+own"))


# ============================================================================================== exports and stored data are unchanged
def test_exports_keep_iso_dates_and_their_columns(portal, clients):
    """Pages show UK dates; the Excel files keep the same sheets, headers and date values as before."""
    p = clients["parent"]; tid = portal.ids["submitted"]
    wb = load_workbook(io.BytesIO(p.get(f"/parent/attempt/{tid}/download").data))
    assert "Evaluation" in wb.sheetnames
    cells = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert not any(re.fullmatch(r"\d{1,2} [A-Z][a-z]{2} 20\d\d(, \d\d:\d\d)?", v) for v in cells)            # no UK display dates leaked into the workbook
    assert portal.one("SELECT due_date FROM assignments ORDER BY id LIMIT 1")[0].count("-") == 2             # stored dates stay ISO
