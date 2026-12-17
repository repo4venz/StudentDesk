"""Phase 12 (UAT) findings, checked in a real browser (run in Chromium and Firefox).

SD-047: Admin > Versions scrolls the whole page sideways on a phone (390 px). Its two tables (the saved program versions, and each
test's question versions) aren't inside the sideways-scrolling box (.tscroll) that the other pages' wide tables use, so a saved
version's name, its backup file name, the dates and the 'Use this version' button push the page wider than the screen. Seen in the
UAT runs on 16 Dec (UAT-AUD-01, auditor, phone: 65 px in Chromium, 197 px in Firefox) and again on 17 Dec on a copy of the UAT data
(44 px in both, question versions only).
SD-048: on the test page, 'Flag for review' (floated right) is drawn across the border of the 'Read the information for this question
again' box: the box is a block with a border and background, and a block doesn't move aside for a float (only its lines do), so the
float sits on top of it. Seen in the UAT runs on 16 Dec (UAT-STU-03, prangshu, phone and laptop, Chromium and Firefox: the overlap
probe's '1 / Read the information for this ') and on 17 Dec on a copy of the UAT data (screenshots in
test-results/uat/2026-12-17-layout-diag).
Run: pytest tests/test_uat_findings_browser.py --browser chromium --browser firefox"""
import json
import os

import pytest

from studyportal import versions
from tests.journey_support import site, sign_in  # noqa: F401
from tests.test_ui_sweep import open_as, PROBE, VIEWPORTS, browser_context_args  # noqa: F401

pytestmark = [pytest.mark.browser]
PHONE = VIEWPORTS["phone"]


def saved_versions_like_the_uat_portal(site):
    """Two saved program versions (as two upgrades leave them) and a second version of one test (as uploading it again does)."""
    store = versions.store(site.portal.app.config["PATHS"]["data"])
    for name, ver, saved in (("37.0-20261216-170809", "37.0", "2026-12-16T17:08:09"), ("37.1-20261216-171650", "37.1", "2026-12-16T17:16:50")):
        os.makedirs(os.path.join(store, name), exist_ok=True)
        with open(os.path.join(store, name, "version.json"), "w") as f:
            json.dump({"version": ver, "saved": saved, "data_backup": f"StudyDesk-backup-{name[5:]}-before-upgrade-from-{ver}.zip"}, f)
    con = site.con
    a = con.execute("SELECT * FROM assessments WHERE generated = 0 AND active = 1 ORDER BY id LIMIT 1").fetchone()
    cols = [r[1] for r in con.execute("PRAGMA table_info(assessments)") if r[1] not in ("id", "uid")]
    row = {c: a[c] for c in cols} | {"active": 0, "code": f"{a['code']} (replaced 2026-12-16 16:06, upload)", "created_at": "2026-12-16 16:06:00"}
    con.execute(f"INSERT INTO assessments({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    con.commit()
    return a["code"]


@pytest.mark.xfail(strict=True, reason="SD-047 (open for 38.0): Admin > Versions scrolls sideways on a phone (its tables aren't in a .tscroll box)")
@pytest.mark.parametrize("persona", ["admin", "auditor"])
def test_admin_versions_doesnt_scroll_sideways_on_a_phone(site, new_context, persona):
    code = saved_versions_like_the_uat_portal(site)
    page = new_context(viewport=PHONE).new_page(); page.set_default_timeout(20000)
    open_as(persona, site, page)
    page.goto(site.url("/admin/versions"), wait_until="load")
    body = page.inner_text("body")
    assert "37.0-20261216-170809" in body and code in body, "the page doesn't show the saved versions this test made"
    r = page.evaluate(PROBE, True)
    assert r["over"] <= 0, f"Admin > Versions is {r['over']} px wider than a 390 px phone screen, so the whole page scrolls sideways"
    for t in page.locator("table.data").all():                  # every table still readable: its own box scrolls if it's too wide
        box = t.evaluate("e => { const s = e.closest('.tscroll') || e.parentElement; return [e.scrollWidth, s.clientWidth, getComputedStyle(s).overflowX]; }")
        assert box[0] <= box[1] or box[2] in ("auto", "scroll"), f"a table {box[0]} px wide is cut off in a {box[1]} px box that doesn't scroll"


@pytest.mark.xfail(strict=True, reason="SD-048 (open for 38.0): 'Flag for review' is drawn across the 'Read the information for this question again' box")
@pytest.mark.parametrize("size", ["phone", "laptop"])
def test_flag_for_review_isnt_drawn_over_the_read_the_information_again_box(site, new_context, size):
    tid = site.ids["in_progress"]
    aid = site.con.execute("SELECT assessment_id FROM attempts WHERE id = ?", (tid,)).fetchone()[0]
    qs = [r[0] for r in site.con.execute("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 2", (aid,))]
    assert len(qs) == 2
    site.con.execute("UPDATE questions SET shared = ? WHERE id IN (?, ?)", ["Read this first: a wire glows when a current flows through it.", *qs]); site.con.commit()
    page = new_context(viewport=VIEWPORTS[size]).new_page(); page.set_default_timeout(20000)
    open_as("student", site, page)
    page.goto(site.url(f"/attempt/{tid}"), wait_until="load")
    again = page.locator("details.shared-again").first
    # both boxes measured in one call, at the same moment: measured one after the other, the page can move in between (a picture above
    # finishing loading), and once in five runs in Chromium on a phone the two boxes didn't line up and the overlap was missed
    boxes = again.evaluate("""e => { const f = e.closest('.q') && e.closest('.q').querySelector('label.flagq');
        const r = x => { const b = x.getBoundingClientRect(); return {x: b.left, y: b.top, width: b.width, height: b.height}; };
        return f && f.getClientRects().length && e.getClientRects().length ? [r(f), r(e)] : null; }""")
    assert boxes, "the question with the information again has no 'Flag for review' or no information box"
    a, b = boxes
    apart = a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"] or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"]
    assert apart, f"'Flag for review' {a} is drawn on top of the 'Read the information for this question again' box {b}"
