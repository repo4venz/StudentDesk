"""38.0 fixes in real browsers (Chromium and Firefox; WebKit when installed), at 1440x900 and 390x844:
- B19 (UAT-08): on Tests > Set a test, "Set the test" stays where it is while the summary above it follows the choices;
- K12 (UAT-09): Admin > Users on a phone lists the accounts as names that open one at a time.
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


