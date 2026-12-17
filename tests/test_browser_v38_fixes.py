"""38.0 fixes in real browsers (Chromium and Firefox; WebKit when installed), at 1440x900 and 390x844:
- B19 (UAT-08): on Tests > Set a test, "Set the test" stays where it is while the summary above it follows the choices;
- K12 (UAT-09): Admin > Users on a phone lists the accounts as names that open one at a time;
- B52 (SD-047): Admin > Versions scrolls its own tables on a phone, never the whole page;
- B53 (SD-048): a question's information is never drawn under 'Flag for review' and keeps the question's full width.
Run: pytest tests/test_browser_v38_fixes.py --browser chromium --browser firefox"""
import pytest

from tests.conftest import PW
from tests.test_browser_ui import live, sign_in, browsers, VIEWPORTS

pytestmark = [pytest.mark.browser]

WATCH_BUTTON = r"""async (choices) => {
  const btn = [...document.querySelectorAll('form.sheet.form button')].find(b => b.textContent.trim() === 'Set the test');
  const sum = document.getElementById('setsummary'), sel = document.querySelector('select[name=what]');
  const y = () => btn.getBoundingClientRect().top + window.scrollY;
  const frames = async ms => { const t0 = performance.now(); let lo = Infinity, hi = -Infinity;
    while (performance.now() - t0 < ms) { await new Promise(r => requestAnimationFrame(r)); const v = y(); lo = Math.min(lo, v); hi = Math.max(hi, v); } return [lo, hi]; };
  const settle = await frames(1500);                         // the page's own first summary
  const y0 = y(), moves = [];
  for (const val of choices) {
    sel.value = val; sel.dispatchEvent(new Event('change', {bubbles: true}));
    const [lo, hi] = await frames(1500);
    moves.push([val, Math.round(Math.max(hi - y0, y0 - lo)), sum.textContent.trim().slice(0, 90), Math.round(sum.getBoundingClientRect().height)]);
  }
  return {load: Math.round(settle[1] - settle[0]), moves};
}"""


def test_b19_set_the_test_does_not_move_while_the_summary_changes(portal, pytestconfig):
    from playwright.sync_api import sync_playwright
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = p.__getattribute__(name).launch()
            for w, h in VIEWPORTS:
                pg = b.new_page(viewport={"width": w, "height": h})
                sign_in(pg, base, "parent", PW["parent"])
                pg.goto(f"{base}/parent/set-test", wait_until="load")
                opts = pg.evaluate("() => [...document.querySelectorAll('select[name=what] option')].map(o => o.value)")
                topics = [o for o in opts if o.startswith("t:")]
                choices = [topics[0], topics[-1], next(o for o in opts if o.startswith("s:")), topics[len(topics) // 2], "all"]
                out = pg.evaluate(WATCH_BUTTON, choices)
                for val, moved, said, tall in out["moves"]:
                    if moved > 1: problems.append((name, w, val, f"'Set the test' moved {moved}px", said, tall))
                    if not said or said.startswith("Choose what"): problems.append((name, w, val, "no summary of the chosen test", said))
                pg.close()
            b.close()
    assert not problems, "\n".join(map(str, problems))



CARDS = r"""() => [...document.querySelectorAll('details.ucard')].map(d => ({id: d.id, open: d.open, tall: Math.round(d.getBoundingClientRect().height),
  inView: d.getBoundingClientRect().top >= -1 && d.getBoundingClientRect().top < innerHeight,
  select: !!d.querySelector('select[name=mfa_home]') && d.querySelector('select[name=mfa_home]').getBoundingClientRect().height > 0}))"""


def test_k12_admin_users_on_a_phone_lists_accounts_that_open_one_at_a_time(portal, pytestconfig):
    from playwright.sync_api import sync_playwright
    problems = []
    parent = portal.one("SELECT id FROM users WHERE username = 'parent'")[0]
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = p.__getattribute__(name).launch()
            for w, h in VIEWPORTS:
                pg = b.new_page(viewport={"width": w, "height": h})
                sign_in(pg, base, "admin", PW["admin"])
                pg.goto(f"{base}/admin/users", wait_until="load")
                cards = pg.evaluate(CARDS)
                if len(cards) < 5: problems.append((name, w, "too few accounts to check", len(cards))); pg.close(); continue
                if w >= 1000:
                    if not all(c["open"] and c["select"] for c in cards): problems.append((name, w, "on a laptop every account should stay open", cards))
                else:
                    if any(c["open"] for c in cards): problems.append((name, w, "accounts open on a phone before one is chosen", [c["id"] for c in cards if c["open"]]))
                    if max(c["tall"] for c in cards) > 140: problems.append((name, w, "a closed account is taller than a name line", max(c["tall"] for c in cards)))
                    pg.click(f"table.users a[href='#u{parent}']"); pg.wait_for_timeout(300)
                    after = {c["id"]: c for c in pg.evaluate(CARDS)}
                    me = after[f"u{parent}"]
                    if not (me["open"] and me["select"] and me["inView"]): problems.append((name, w, "choosing a name in the list doesn't open its account", me))
                    if sum(c["open"] for c in after.values()) != 1: problems.append((name, w, "more than one account opened", [k for k, c in after.items() if c["open"]]))
                    pg.goto(f"{base}/admin/users#u{parent}", wait_until="load")          # where a save comes back to
                    again = pg.evaluate(CARDS)
                    if [c["id"] for c in again if c["open"]] != [f"u{parent}"]: problems.append((name, w, "the account a save returns to isn't the one open", [c["id"] for c in again if c["open"]]))
                pg.close()
            b.close()
    assert not problems, "\n".join(map(str, problems))


# V38-B52 (SD-047): Admin > Versions scrolls its own tables on a phone, never the whole page
PAGE_WIDTH = r"""() => ({over: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  tables: [...document.querySelectorAll('table.data')].map(t => { const s = t.closest('.tscroll');
    return {boxed: !!s, fits: t.scrollWidth <= (s || t.parentElement).clientWidth, scrolls: !!s && getComputedStyle(s).overflowX === 'auto'}; })})"""


def test_b52_admin_versions_scrolls_its_tables_not_the_page(portal, pytestconfig):
    from playwright.sync_api import sync_playwright
    from tests.test_v38_fixes import saved_versions_and_a_question_version
    saved_versions_and_a_question_version(portal, backup_name="StudyDesk-backup-20261216-170809-before-upgrade-from-37.0-on-the-family-laptop.zip")
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = p.__getattribute__(name).launch()
            for w, h in VIEWPORTS:
                pg = b.new_page(viewport={"width": w, "height": h})
                sign_in(pg, base, "admin", PW["admin"])
                pg.goto(f"{base}/admin/versions", wait_until="load")
                r = pg.evaluate(PAGE_WIDTH)
                if r["over"] > 0: problems.append((name, w, f"the page is {r['over']} px wider than the screen"))
                if len(r["tables"]) < 2: problems.append((name, w, "the saved versions and question versions aren't both shown", r))
                for t in r["tables"]:
                    if not t["boxed"] or not (t["fits"] or t["scrolls"]): problems.append((name, w, "a table isn't in a box that scrolls sideways", t))
                pg.close()
            b.close()
    assert not problems, "\n".join(map(str, problems))


# V38-B53 (SD-048): a question's information (shown the first time, or 'Read the information for this question again') is never drawn
# under 'Flag for review' (floated right), and keeps the question's full width
INFO_BOXES = r"""() => [...document.querySelectorAll('.q')].map(q => {
  const f = q.querySelector(':scope > label.flagq'), s = q.querySelector(':scope > div.shared, :scope > details.shared-again');
  if (!f || !s) return null;
  const r = x => { const b = x.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.top), Math.round(b.right), Math.round(b.bottom)]; };
  const cs = getComputedStyle(q);
  return {kind: s.tagName.toLowerCase(), flag: r(f), box: r(s), width: s.getBoundingClientRect().width, inner: q.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight)};
}).filter(Boolean)"""


def test_b53_a_questions_information_is_never_under_flag_for_review_and_keeps_its_width(portal, pytestconfig):
    from playwright.sync_api import sync_playwright
    tid = portal.ids["in_progress"]; aid = portal.one("SELECT assessment_id FROM attempts WHERE id = ?", (tid,))[0]
    qs = [r[0] for r in portal.q("SELECT id FROM questions WHERE assessment_id = ? ORDER BY pos LIMIT 3", (aid,))]
    assert len(qs) == 3
    portal.con.execute("UPDATE questions SET shared = ? WHERE id IN (?, ?, ?)", ["Read this first: " + "a wire glows when a current flows through it. " * 6, *qs]); portal.con.commit()
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = p.__getattribute__(name).launch()
            for w, h in VIEWPORTS:
                pg = b.new_page(viewport={"width": w, "height": h})
                sign_in(pg, base, "student", PW["student"])
                pg.goto(f"{base}/attempt/{tid}", wait_until="load"); pg.wait_for_timeout(300)
                boxes = pg.evaluate(INFO_BOXES)
                kinds = sorted({x["kind"] for x in boxes})
                if kinds != ["details", "div"]: problems.append((name, w, "expected the information shown once and then 'read it again'", kinds)); pg.close(); continue
                for x in boxes:
                    f, s = x["flag"], x["box"]
                    if not (f[2] <= s[0] or s[2] <= f[0] or f[3] <= s[1] or s[3] <= f[1]): problems.append((name, w, x["kind"], "drawn under 'Flag for review'", f, s))
                    if x["width"] < x["inner"] - 2: problems.append((name, w, x["kind"], f"squeezed to {x['width']:.0f} of {x['inner']:.0f} px"))
                pg.close()
            b.close()
    assert not problems, "\n".join(map(str, problems))
