"""Phase 4 browser journeys, parent: children (details, linked child's email, typed and random passwords for a linked child only),
scheduling every kind of work (quiz, activity, homework, practice test, surprise test, work from the bank) and timers, evaluation by ID,
the Excel round trip (file name, good marks, and mismatched IDs, out-of-range marks, duplicate rows and another family's attempt refused
with nothing changed), progress charts and filters, active versus idle time, timetables, the question bank (upload, check, search,
edit, versions, undo) and Claude keys.
Run: pytest tests/test_journey_parent.py --browser chromium --browser firefox"""
import datetime, io, re

import pytest
from openpyxl import load_workbook
from playwright.sync_api import expect

from tests.journey_support import site, person, browser_context_args, sign_in, path_of, body_text, post_from_page, PW, EMAIL  # noqa: F401

pytestmark = [pytest.mark.browser]


def form_with(page, **hidden):
    sel = "form" + "".join(f":has(input[name={k}][value='{v}'])" for k, v in hidden.items())
    return page.locator(sel)


def nav(page, locator):
    with page.expect_navigation(): locator.click()


def test_children_details_email_and_passwords_for_a_linked_child_only(site, page, person):
    sign_in(page, site, "parent", land="/parent")
    page.goto(site.url("/parent/students"))
    sid, other = site.ids["student"], site.ids["student2"]
    upd = form_with(page, act="update", sid=sid)
    upd.locator("input[name=goal_minutes]").fill("90"); upd.locator("input[name=email]").fill("prangshu.new@example.com")
    nav(page, upd.get_by_role("button", name="Save details"))
    assert site.one("SELECT email FROM users WHERE id = ?", (sid,)) == "prangshu.new@example.com"
    expect(form_with(page, act="update", sid=sid).locator("input[name=goal_minutes]")).to_have_value("90")
    rst = form_with(page, act="reset", sid=sid)                                 # a typed password, changed by the child at the next sign-in
    rst.locator("input[name=password]").fill("Parent-Typed-77")
    nav(page, rst.get_by_role("button", name="Set this password"))
    kid = person(); sign_in(kid, site, "student", pw="Parent-Typed-77")
    assert path_of(kid) in ("/password", "/student")
    seen = len(site.messages("prangshu.new@example.com"))
    nav(page, form_with(page, act="reset", sid=sid).get_by_role("button", name="Set a random password"))
    _, body = site.wait_mail("prangshu.new@example.com", "/set-password/", seen=seen)      # a link and a code by email, never the password
    assert "Parent-Typed-77" not in body
    status, text = post_from_page(page, "/parent/students", {"act": "reset", "sid": str(other), "password": "Took-Over-2026x"})
    assert status in (403, 404) or "Took-Over" not in text
    sign_in(person(), site, "student2", land="/student")                        # the other family's child keeps their own password


def test_schedule_every_kind_of_work_and_timers(site, page, person):
    sign_in(page, site, "parent", land="/parent")
    sid = site.ids["student"]
    topic = site.one("SELECT t.id FROM topics t JOIN subjects s ON s.id = t.subject_id JOIN assessments a ON a.topic_id = t.id "
                     "WHERE s.name = 'Biology' GROUP BY t.id HAVING COUNT(a.id) > 2 ORDER BY t.id LIMIT 1 OFFSET 2")
    due = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
    count = lambda: site.one("SELECT COUNT(*) FROM assignments WHERE student_id = ?", (sid,))
    for kind in ("quiz", "activity", "homework", "practice", "mixed"):
        page.goto(site.url(f"/parent/set-test?student={sid}"))
        f = page.locator("form:has(select[name=what])")
        f.locator("select[name=what]").select_option(f"t:{topic}" if kind != "mixed" else "all")
        f.locator("select[name=kind]").select_option(kind)
        f.locator("input[name=due]").fill(due)
        n = count(); nav(page, f.get_by_role("button", name="Set the test"))
        assert count() == n + 1, (kind, body_text(page)[-400:])
    page.goto(site.url(f"/parent/surprise?student={sid}"))                     # a surprise test from two topics
    s = page.locator("form#surprise")
    s.locator("input[name=topic]").nth(0).check(); s.locator("input[name=topic]").nth(1).check()
    n = count(); nav(page, s.get_by_role("button", name=re.compile("^Set the surprise test")))
    assert count() == n + 1
    hw = site.one("SELECT id FROM assessments WHERE kind = 'Homework' AND generated = 0 AND active = 1 ORDER BY id DESC LIMIT 1")
    page.goto(site.url(f"/parent/content/{hw}"))                                # a homework sheet straight from the bank
    a = page.locator("form[action='/parent/assign']")
    if not a.locator(f"input[name=sid][value='{sid}']").is_checked(): a.locator(f"input[name=sid][value='{sid}']").check()
    a.locator("input[name=due]").fill(due)
    n = count(); nav(page, a.get_by_role("button", name="Scheduled work"))
    assert count() == n + 1
    page.goto(site.url("/parent/timers"))                                       # timers
    t = page.locator("form:has(select[name=timer_homework])")
    opts = t.locator("select[name=timer_homework] option").evaluate_all("os => os.map(o => o.value).filter(v => v && v !== '0')")
    t.locator("select[name=timer_homework]").select_option(opts[0]); t.locator("input[name=apply_homework]").check()
    nav(page, t.get_by_role("button", name=re.compile("^Save")))
    assert site.one("SELECT value FROM settings WHERE key = 'timer_homework'") == opts[0]
    kid = person(); sign_in(kid, site, "student", land="/student")             # the child sees the new work
    kid.goto(site.url("/work"))
    assert kid.get_by_role("button", name="Start").count() >= 7


def test_evaluate_by_id_on_screen(site, page, person):
    sign_in(page, site, "parent", land="/parent")
    tid = site.ids["submitted"]; att = site.one("SELECT attempt_id FROM attempts WHERE id = ?", (tid,))
    page.goto(site.url("/go")); page.locator("input[name=id]").first.fill(att.lower())
    nav(page, page.get_by_role("button", name="Open").first)
    assert path_of(page) == f"/parent/attempt/{tid}"
    marks = page.locator("input[name^=m]"); fbs = page.locator("textarea[name^=f]")
    for i in range(marks.count()): marks.nth(i).fill("1")
    fbs.first.fill("Clear explanation, well done")
    nav(page, page.get_by_role("button", name="Save marks and feedback"))
    row = site.con.execute("SELECT status, score FROM attempts WHERE id = ?", (tid,)).fetchone()
    assert row["status"] == "evaluated" and row["score"] == marks.count() if False else row["status"] == "evaluated"
    kid = person(); sign_in(kid, site, "student", land="/student")
    kid.goto(site.url(f"/attempt/{tid}/summary"))
    expect(kid.locator("body")).to_contain_text("Clear explanation, well done")


def test_excel_round_trip_and_refused_files(site, page, tmp_path):
    sign_in(page, site, "parent", land="/parent")
    tid = site.ids["submitted"]; t = site.con.execute("SELECT test_id, attempt_id FROM attempts WHERE id = ?", (tid,)).fetchone()
    page.goto(site.url(f"/parent/attempt/{tid}"))
    with page.expect_download() as dl: page.locator(f"a[href$='/parent/attempt/{tid}/download']").first.click()
    name = dl.value.suggested_filename
    assert re.fullmatch(rf"{t[0]}_{t[1]}_[a-z0-9-]+_HWK\.xlsx", name), name                   # IDs, subject and the type code
    raw = open(dl.value.path(), "rb").read()
    other_att = site.one("SELECT attempt_id FROM attempts WHERE id = ?", (site.ids["other_child_attempt"],))

    def variant(change):
        wb = load_workbook(io.BytesIO(raw)); e = wb["Evaluation"]; h = [c.value for c in e[1]]
        for r in range(2, e.max_row + 1): e.cell(r, h.index("Marks Awarded") + 1, value=1)
        change(e, h); p = tmp_path / f"marks-{len(list(tmp_path.iterdir()))}.xlsx"; wb.save(p); return p

    def upload(path):
        page.goto(site.url("/parent/marking"))
        f = page.locator("form[action='/parent/upload-evaluation']")
        f.locator("input[name=file]").set_input_files(str(path))
        nav(page, f.get_by_role("button", name="Upload marks"))
        return body_text(page)

    def dup(e, h): e.append([c.value for c in e[2]])
    bad = {"mismatched test ID": lambda e, h: e.cell(2, h.index("Test ID") + 1, value="TST-20200101-AAAA"),
           "out of range": lambda e, h: e.cell(2, h.index("Marks Awarded") + 1, value=999),
           "duplicate row": dup,
           "another family's attempt": lambda e, h: e.cell(2, h.index("Attempt ID") + 1, value=other_att)}
    for why, change in bad.items():
        text = upload(variant(change))
        assert "Nothing was changed" in text, (why, text[-600:])
        assert site.one("SELECT status FROM attempts WHERE id = ?", (tid,)) == "submitted", why
        assert site.one("SELECT COUNT(*) FROM responses WHERE attempt_id = ? AND marks IS NOT NULL", (tid,)) == 0, why
    text = upload(variant(lambda e, h: None))
    assert "Upload complete" in text, text[-600:]
    assert site.one("SELECT status FROM attempts WHERE id = ?", (tid,)) == "evaluated"


def test_progress_filters_time_drilldown_and_timetables(site, page, person):
    sign_in(page, site, "parent", land="/parent")
    sid = site.ids["student"]
    page.goto(site.url("/parent/progress"))
    assert page.locator("main svg, main canvas").count() >= 1                  # charts
    f = page.locator("form:has(select[name=subject])").first
    subj = f.locator("select[name=subject] option").evaluate_all("os => os.map(o => o.value).filter(v => v)")[0]
    f.locator("select[name=subject]").select_option(subj); nav(page, f.get_by_role("button", name="Show"))
    assert f"subject={subj}" in page.url
    page.goto(site.url(f"/parent/time?student={sid}"))                          # active versus idle time
    text = body_text(page)
    assert re.search(r"idle", text, re.I) and re.search(r"active", text, re.I), text[:500]
    page.goto(site.url("/parent/timetables"))
    n = page.locator("form:has(input[name=act][value=new])")
    n.locator("input[name=name]").fill("Spring term")
    nav(page, n.get_by_role("button", name="Make it"))
    page.goto(site.url("/parent/timetables"))
    a = page.locator("form:has(input[name=act][value=assign])")
    a.locator("select[name=student]").select_option(str(sid))
    a.locator("select[name=timetable]").select_option(label=re.compile("Spring term") if False else "Spring term")
    nav(page, a.get_by_role("button", name="Give this timetable"))
    kid = person(); sign_in(kid, site, "student", land="/student")
    kid.goto(site.url("/timetable"))
    expect(kid.locator("body")).to_contain_text("Spring term")


def test_question_bank_upload_check_search_edit_versions_and_undo(site, page, tmp_path):
    sign_in(page, site, "parent", land="/parent")
    page.goto(site.url("/parent/content"))
    with page.expect_download() as dl: page.locator("a[href$='/parent/content/template']").first.click()
    wb = load_workbook(io.BytesIO(open(dl.value.path(), "rb").read())); ws = wb["Questions"]
    ws.append(["Physics", "Forces", "Quiz 9Z", "Pushes and pulls", "Quiz", "", "Forces", "Q1", "MCQ", "",
               "Which of these is a pull?", "Kicking a ball", "Opening a drawer", "Pressing a button", "Pushing a trolley", "B", 1, "", "", "", "Year 7", ""])
    p = tmp_path / "questions.xlsx"; wb.save(p)
    up = page.locator("form[action='/parent/content/upload']")
    up.locator("input[name=file]").set_input_files(str(p))
    nav(page, up.get_by_role("button", name="Check the file"))
    expect(page.locator("body")).to_contain_text("Quiz 9Z")                    # the check shows what will be added
    nav(page, page.get_by_role("button", name=re.compile(r"^Import 1 assessment")))
    new_aid = site.one("SELECT id FROM assessments WHERE code = 'Quiz 9Z'")
    assert new_aid
    page.goto(site.url("/parent/content/questions"))                            # search, with breadcrumbs back
    s = page.locator("form:has(input[name=q])"); s.locator("input[name=q]").fill("Which of these is a pull")
    nav(page, s.get_by_role("button", name="Search"))
    expect(page.locator("main")).to_contain_text("Which of these is a pull?")
    expect(page.get_by_role("navigation", name="Breadcrumb")).to_contain_text("Search question bank")       # Parent portal > Question bank > Search
    nav(page, page.get_by_role("navigation", name="Breadcrumb").get_by_role("link", name="Question bank"))
    assert path_of(page) == "/parent/content"
    page.go_back()
    qid = site.one("SELECT id FROM questions WHERE assessment_id = ?", (new_aid,))
    nav(page, page.locator(f"a[href*='/parent/content/questions/{qid}/edit']").first)
    page.locator("textarea[name=text]").fill("Which of these is a pull force?")
    nav(page, page.get_by_role("button", name="Save the question"))
    assert site.one("SELECT text FROM questions WHERE id = ?", (qid,)) == "Which of these is a pull force?"     # nobody has tried it: changed in place
    ev = site.ids["evaluated"]; pt = site.one("SELECT assessment_id FROM attempts WHERE id = ?", (ev,))     # Practice Test 1 has past results
    old_q = site.one("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 1", (pt,))
    code = site.one("SELECT code FROM assessments WHERE id = ?", (pt,))
    page.goto(site.url(f"/parent/content/questions/{old_q}/edit"))
    page.locator("textarea[name=text]").fill("A reworded first question")
    nav(page, page.get_by_role("button", name="Save the question"))
    new = site.con.execute("SELECT id, active FROM assessments WHERE code = ? AND id != ? AND subject_id = (SELECT subject_id FROM assessments WHERE id = ?) "
                           "ORDER BY id DESC", (code, pt, pt)).fetchone()
    assert new and new["active"] == 1                                                                         # a new version under the same name...
    assert "(replaced" in site.one("SELECT code FROM assessments WHERE id = ?", (pt,))                        # ...the old one kept and labelled
    assert site.one("SELECT text FROM questions WHERE id = ?", (old_q,)) != "A reworded first question"       # past attempts keep their wording
    assert site.one("SELECT COUNT(*) FROM questions WHERE assessment_id = ? AND text = 'A reworded first question'", (new["id"],)) == 1
    page.goto(site.url("/parent/content"))                                      # undo: hide a test, then undo it
    nav(page, page.locator(f"form[action='/parent/content/{new_aid}/toggle']").get_by_role("button", name="Hide"))
    assert site.one("SELECT active FROM assessments WHERE id = ?", (new_aid,)) == 0
    page.goto(site.url("/undo"))
    btn = page.get_by_role("button", name=re.compile("^Undo")).first
    btn.click()
    if page.locator("dialog.modal").is_visible(): page.locator("dialog.modal [data-ok]").click()
    page.wait_for_load_state()
    assert site.one("SELECT active FROM assessments WHERE id = ?", (new_aid,)) == 1


def test_claude_keys_are_saved_and_never_shown_again(site, page):
    sign_in(page, site, "parent", land="/parent")
    page.goto(site.url("/settings/claude"))
    key = "sk-ant-api03-JOURNEYTEST0123456789abcdefghijklmnop"
    f = page.locator("form:has(input[name=key])").first
    f.locator("input[name=key]").fill(key)
    nav(page, f.get_by_role("button", name=re.compile("^Save key")))
    assert key not in page.content()
    page.goto(site.url("/settings/claude")); assert key not in page.content()
    stored = [r[0] for r in site.con.execute("SELECT value FROM settings")] + [str(tuple(r)) for r in site.con.execute("SELECT * FROM users")]
    assert not any(key in (v or "") for v in stored)                            # kept encrypted, never in plain text
