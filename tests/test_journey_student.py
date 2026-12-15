"""Phase 4 browser journeys, student: open work by test ID and attempt ID; start, leave and resume; answer every kind of question
(multiple choice, written, gap and table boxes, drawing, rough work) with flags and confidence; heartbeats recording active and idle
time; exam conditions (full screen, leaving the page, the exam lock, no 'finish later'); hand in; results; Fix it; flashcards;
timetable; progress; the version 37 forced password change without retyping the given password; and refusals.
Run: pytest tests/test_journey_student.py --browser chromium --browser firefox"""
import json, re

import pytest
from playwright.sync_api import expect

from tests.journey_support import site, person, browser_context_args, sign_in, path_of, body_text, PW  # noqa: F401 (fixtures)

pytestmark = [pytest.mark.browser]


def attempt_of(page):
    m = re.match(r"^/attempt/(\d+)", path_of(page)); assert m, page.url; return int(m.group(1))


def ids_on_paper(page):
    codes = page.locator("p.idline code").all_inner_texts(); assert len(codes) == 2, codes; return codes[0], codes[1]     # test ID, attempt ID


def start_test(page, site, title):
    """Find a test on My tests by its title and start it, as the student does."""
    page.goto(site.url("/tests"))
    page.locator("form[method=get] input[name=q]").fill(title)
    with page.expect_navigation(): page.get_by_role("button", name="Search").click()
    with page.expect_navigation(): page.get_by_role("button", name=re.compile(r"^(Start|Continue)$")).first.click()
    if page.get_by_role("button", name="Start the exam").count():
        with page.expect_navigation(): page.get_by_role("button", name="Start the exam").click()
    return attempt_of(page)


def draw_on(page, q):
    q.locator("details.drawbox > summary").click()
    box = q.locator("canvas").bounding_box()
    page.mouse.move(box["x"] + 30, box["y"] + 30); page.mouse.down()
    page.mouse.move(box["x"] + 160, box["y"] + 90, steps=8); page.mouse.move(box["x"] + 220, box["y"] + 40, steps=8); page.mouse.up()


def answer_everything(page):
    """Answers every question on the paper with the controls it shows. Returns what was done per question id."""
    done = {}
    for q in page.locator("#paper .q").all():
        qid = int(q.get_attribute("id")[1:]); kinds = []
        if q.locator("fieldset.mcq").count():
            q.locator("label.opt").nth(1).click(); kinds.append("mcq")
        else:
            boxes = q.locator("textarea.answer, input[type=text]")
            for j in range(boxes.count()):
                if boxes.nth(j).is_visible(): boxes.nth(j).fill(f"my answer {qid}.{j}")
            kinds.append(f"boxes:{boxes.count()}")
        done[qid] = kinds
    return done


def hand_in(page):
    page.get_by_role("button", name="Hand in my answers").click()
    dlg = page.locator("dialog.modal")
    expect(dlg).to_be_visible()
    with page.expect_navigation(): dlg.get_by_role("button", name="Hand in").click()


def test_answer_every_kind_leave_resume_by_id_and_hand_in(site, page):
    sign_in(page, site, "student", land="/student")
    tid = start_test(page, site, "Practicals and unicellular organisms")       # Practice Test 2 (not tried yet): multiple choice and written questions
    test_id, att_id = ids_on_paper(page)
    assert re.fullmatch(r"TST-\d{8}-[A-Z2-9]{4}", test_id) and re.fullmatch(r"ATT-\d{8}-[A-Z2-9]{4}", att_id)
    done = answer_everything(page)
    assert any("mcq" in k for k in done.values()) and any(k[0].startswith("boxes:") and k[0] != "boxes:0" for k in done.values())
    qs = page.locator("#paper .q")
    first, second = qs.nth(0), qs.nth(1)
    first.evaluate("e => e.scrollIntoView({block: 'center'})")                 # below the sticky time bar, where a person sees it
    first.get_by_label("Flag for review").check()
    expect(page.locator("#flag-list")).not_to_have_text("none")
    first.locator("fieldset.confidence label", has_text="Not sure").click()
    second.locator("details.rough > summary").click(); second.locator("textarea[name^=w]").fill("cell -> tissue -> organ")
    long_q = page.locator("#paper .q:has(details.drawbox)").first
    draw_on(page, long_q)
    fq, sq, dq = (int(x.get_attribute("id")[1:]) for x in (first, second, long_q))
    with page.expect_navigation(): page.get_by_role("button", name="Save and finish later").click()
    assert not path_of(page).startswith("/attempt/")
    con = site.con
    row = lambda qid: con.execute("SELECT * FROM responses WHERE attempt_id = ? AND question_id = ?", (tid, qid)).fetchone()
    assert row(fq)["flagged"] == 1 and row(fq)["confidence"] == "unsure"
    assert row(sq)["working"] == "cell -> tissue -> organ"
    assert (row(dq)["drawing"] or "").startswith("data:image/")
    assert sum(1 for q in done if (row(q)["answer"] or row(q)["answer_json"] or "").strip()) == len(done)       # every answer was kept
    for typed in (att_id.lower(), test_id):                                     # open it again by attempt ID (any case) and by test ID
        page.goto(site.url("/go")); page.get_by_label(re.compile("ID", re.I)).first.fill(typed)
        with page.expect_navigation(): page.get_by_role("button", name="Open").first.click()
        assert attempt_of(page) == tid
    expect(page.locator(f"#q{fq} input[name=flag{fq}]")).to_be_checked()
    hand_in(page)
    assert path_of(page) == f"/attempt/{tid}/summary"
    assert con.execute("SELECT status FROM attempts WHERE id = ?", (tid,)).fetchone()[0] in ("submitted", "evaluated")
    page.goto(site.url(f"/attempt/{tid}"))                                      # handed in: the paper can't be changed any more
    assert path_of(page) == f"/attempt/{tid}/summary"


def test_table_answers_on_an_activity_sheet(site, page):
    sign_in(page, site, "student", land="/student")
    tid = site.ids["in_progress"]                                               # Activity 1A, already started: a table to fill in
    page.goto(site.url(f"/attempt/{tid}"))
    cells = page.locator("#paper td.box input[type=text]")
    assert cells.count() >= 4
    for i in range(cells.count()): cells.nth(i).fill(f"cell {i}")
    page.get_by_role("button", name="Save and finish later").click()
    page.wait_for_load_state()
    stored = [json.loads(r[0]) for r in site.con.execute("SELECT answer_json FROM responses WHERE attempt_id = ? AND answer_json IS NOT NULL", (tid,))]
    values = {v for d in stored for v in d.values()}
    assert {f"cell {i}" for i in range(cells.count())} <= values, values


def test_heartbeats_record_active_and_idle_time(site, page):
    site.setting("idle_after", "20")                                            # 20 seconds without touching anything counts as idle
    sign_in(page, site, "student", land="/student")
    page.clock.install()
    tid = start_test(page, site, "End-of-unit test (all topics)")
    site.move_clock(3)                                                          # the server's own limit: never more time than since the start
    page.locator("#paper .q").first.locator("label.opt").first.click()          # activity
    page.clock.run_for(95_000)                                                  # 95 seconds on screen without touching anything after that
    page.wait_for_timeout(1500)
    a = site.con.execute("SELECT active_seconds, idle_seconds FROM attempts WHERE id = ?", (tid,)).fetchone()
    assert a["active_seconds"] >= 15 and a["idle_seconds"] >= 45, tuple(a)
    assert a["active_seconds"] + a["idle_seconds"] <= 3 * 60 + 60


def test_exam_conditions(site, page, browser_name):
    sign_in(page, site, "student", land="/student")
    page.goto(site.url("/student"))
    row = page.locator("li, tr, .card").filter(has_text="Practice Test 3").filter(has=page.get_by_role("button", name="Start")).last
    with page.expect_navigation(): row.get_by_role("button", name="Start").click()
    expect(page.get_by_role("button", name="Start the exam")).to_be_visible()   # the rules come first
    with page.expect_navigation(): page.get_by_role("button", name="Start the exam").click()
    tid = attempt_of(page)
    assert site.con.execute("SELECT mode FROM attempts WHERE id = ?", (tid,)).fetchone()[0] == "exam"
    expect(page.get_by_role("button", name="Save and finish later")).to_have_count(0)
    page.locator("#paper .q").first.locator("label.opt").first.click()
    # leaving the page (another tab or app) shows the warning and is recorded for the parent
    page.evaluate("""() => { Object.defineProperty(document, 'hidden', {value: true, configurable: true});
                             Object.defineProperty(document, 'visibilityState', {value: 'hidden', configurable: true});
                             document.dispatchEvent(new Event('visibilitychange')); }""")
    page.evaluate("""() => { Object.defineProperty(document, 'hidden', {value: false, configurable: true});
                             Object.defineProperty(document, 'visibilityState', {value: 'visible', configurable: true});
                             document.dispatchEvent(new Event('visibilitychange')); }""")
    expect(page.locator("#left-warning")).to_be_visible()
    page.wait_for_timeout(500)
    assert site.con.execute("SELECT left_page FROM attempts WHERE id = ?", (tid,)).fetchone()[0] >= 1
    if page.evaluate("document.fullscreenEnabled"):                            # full screen where the browser offers it
        page.get_by_role("button", name="Full screen").click()
        page.wait_for_function("!!document.fullscreenElement")
        before = site.con.execute("SELECT left_page FROM attempts WHERE id = ?", (tid,)).fetchone()[0]
        page.evaluate("document.exitFullscreen()")
        page.wait_for_timeout(700)
        assert site.con.execute("SELECT left_page FROM attempts WHERE id = ?", (tid,)).fetchone()[0] == before + 1
    page.goto(site.url("/student/progress"))                                    # while the exam runs, other pages lead back to it
    assert attempt_of(page) == tid
    hand_in(page)
    assert path_of(page) == f"/attempt/{tid}/summary"
    page.goto(site.url("/student/progress")); assert path_of(page) == "/student/progress"


def test_results_fix_it_flashcards_timetable_and_progress(site, page):
    site.setting("show_results", "1")
    sign_in(page, site, "student", land="/student")
    tid = site.ids["evaluated"]
    page.goto(site.url(f"/attempt/{tid}"))
    assert path_of(page) == f"/attempt/{tid}/summary"
    expect(page.locator("body")).to_contain_text("Good start")                 # the parent's feedback
    lost = page.get_by_role("link", name="Fix it")
    assert lost.count() >= 1
    with page.expect_navigation(): lost.first.click()
    qid = int(re.search(r"/fix/(\d+)", page.url).group(1))
    if page.locator("input[type=radio][name=answer]").count(): page.locator("input[type=radio][name=answer]").first.check()
    else: page.get_by_label("Your corrected answer").fill("A corrected answer with the key word")
    with page.expect_navigation(): page.get_by_role("button", name="Send my correction").click()
    assert path_of(page) == f"/attempt/{tid}/summary"
    assert site.con.execute("SELECT state FROM corrections WHERE attempt_id = ? AND question_id = ?", (tid, qid)).fetchone()[0] in ("waiting", "right", "wrong")
    page.goto(site.url(f"/attempt/{tid}/fix/{qid}"))                            # once only: going back to it doesn't offer the form again
    expect(page.get_by_role("button", name="Send my correction")).to_have_count(0)
    page.goto(site.url("/student/flashcards"))
    page.get_by_role("button", name="Turn the card").click()
    page.get_by_role("button", name=re.compile("^(Got it|Not yet)$")).first.click()
    page.goto(site.url("/timetable"))
    form = page.locator("form[action='/exams']")
    form.locator("input[name=title]").fill("Science end of term")
    form.locator("input[name=exam_date]").fill("2027-03-15")
    with page.expect_navigation(): form.get_by_role("button", name="Add the exam").click()
    expect(page.locator("body")).to_contain_text("Science end of term")
    page.goto(site.url("/student/progress"))
    page.get_by_role("button", name="To do").click()
    expect(page.locator("body")).to_contain_text("My progress")


def test_forced_change_after_an_assigned_password_does_not_ask_for_it_again(site, page, person):
    adm = person(); sign_in(adm, site, "admin", land="/admin")
    adm.goto(site.url("/admin/users"))
    uid = site.ids["student"]
    form = adm.locator(f"form:has(input[name=act][value=reset]):has(input[name=uid][value='{uid}'])")
    form.locator("input[name=password]").fill("Given-By-Admin-9")
    if not form.locator("input[name=must_change]").is_checked(): form.locator("input[name=must_change]").check()
    with adm.expect_navigation(): form.get_by_role("button", name="Set this password").click()
    sign_in(page, site, "student", pw="Given-By-Admin-9")
    assert path_of(page) == "/password"
    expect(page.get_by_label("Current password")).to_have_count(0)            # version 37: just proven at sign-in, so not asked again
    page.get_by_label("New password (at least").fill("Chosen-By-Me-77")
    page.get_by_label("New password again").fill("Chosen-By-Me-77")
    with page.expect_navigation(): page.get_by_role("button", name="Change password").click()
    page.goto(site.url("/student")); assert path_of(page) == "/student"
    sign_in(person(), site, "student", pw="Chosen-By-Me-77", land="/student")


def test_another_students_work_and_other_peoples_pages_are_refused(site, page):
    sign_in(page, site, "student", land="/student")
    other = site.ids["other_child_attempt"]
    other_id = site.one("SELECT attempt_id FROM attempts WHERE id = ?", (other,))
    page.goto(site.url("/go")); page.get_by_label(re.compile("ID", re.I)).first.fill(other_id)
    page.get_by_role("button", name="Open").first.click(); page.wait_for_load_state()
    expect(page.locator("body")).to_contain_text("No test or attempt with that ID is yours to open")
    for path in (f"/attempt/{other}", "/parent", "/admin"):                    # 3 refusals (5 would block the account: a defence tested in phase 9)
        resp = page.goto(site.url(path))
        assert resp.status in (403, 404), (path, resp.status)
        assert "Other Child" not in body_text(page) and "answer 1" not in body_text(page), path
