"""38.0 R7 in real browsers (Chromium and Firefox; Edge uses Chromium's engine; WebKit for iPhone and Mac Safari when installed):
- bug 1: "Set a practice on it" is sent once (its button is disabled at once), and the page then shows "Practice set";
- bugs 3 and 4: every chart's words (4.5:1) and marks (3:1), and every banner's words (4.5:1), are readable in all 11 colour schemes,
  on the parent's, the child's and the admin's pages and a signed-out page, at 1440x900 and 390x844.
Contrast is measured from the colours the browser actually draws (computed styles, transparent layers blended), not from the stylesheet.
Run: pytest tests/test_browser_v38_r7.py --browser chromium --browser firefox"""
import pytest

from studyportal import themes
from tests.conftest import PW
from tests.test_browser_ui import live, sign_in, browsers, VIEWPORTS

pytestmark = [pytest.mark.browser]

SCHEMES = list(themes.TOKENS)                                # all 11: 6 light, 5 dark

AUDIT = r"""(scheme) => {
  if (!document.getElementById('r7-still')) {                // colours change at once: links and buttons fade between colours, which would be measured half-way
    const st = document.createElement('style'); st.id = 'r7-still'; st.textContent = '*, *::before, *::after { transition: none !important; animation: none !important; }';
    document.head.appendChild(st);
  }
  const html = document.documentElement; html.setAttribute('data-theme', scheme); html.setAttribute('data-mode', 'light');
  void html.offsetHeight;
  const rgba = s => { const m = (s || '').match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  const over = (top, bot) => { const a = top[3]; return [0, 1, 2].map(i => top[i] * a + bot[i] * (1 - a)).concat(1); };
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const bgOf = el => {                                       // the colour behind an element: its own and its ancestors' backgrounds, blended
    const layers = [];
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const c = rgba(getComputedStyle(e).backgroundColor); if (c && c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
    }
    let out = [255, 255, 255, 1]; for (let i = layers.length - 1; i >= 0; i--) out = over(layers[i], out); return out;
  };
  const shown = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const name = el => (el.className && el.className.baseVal !== undefined ? el.tagName + '.' + el.className.baseVal : el.tagName + '.' + el.className) + ' "' + (el.textContent || '').trim().slice(0, 40) + '"';
  const bad = [];
  // banners: every element with its own words, and every link and button in it
  const BANNERS = '.undobar, .flash, .persist-alert, .alert, .signals, .fixit, .fixdone, .pacereview, .notice, .banner, .callout, .health-overall';
  document.querySelectorAll(BANNERS).forEach(b => {
    if (!shown(b)) return;
    [b, ...b.querySelectorAll('*')].forEach(el => {
      if (!shown(el) || el.closest('[disabled]') || el.matches(':disabled')) return;
      const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
      if (!own) return;
      const fg = rgba(getComputedStyle(el).color), back = bgOf(el); if (!fg) return;
      const r = ratio(over(fg, back), back); if (r < 4.5) bad.push(['banner', name(el), +r.toFixed(2)]);
    });
  });
  // charts: words 4.5:1 against what they sit on; marks 3:1 against the card
  document.querySelectorAll('svg.chart').forEach(svg => {
    if (!shown(svg)) return;
    const card = bgOf(svg);
    svg.querySelectorAll('text').forEach(t => {
      if (!t.textContent.trim()) return;
      let back = card;
      if (t.classList.contains('in')) { const bar = t.previousElementSibling; back = over(rgba(getComputedStyle(bar).fill), card); }
      const fg = rgba(getComputedStyle(t).fill); if (!fg) return;
      const r = ratio(over(fg, back), back); if (r < 4.5) bad.push(['chart words', name(t), +r.toFixed(2)]);
    });
    svg.querySelectorAll('circle, rect:not(.track):not(.hit-area), path, polyline').forEach(m => {
      if (m.closest('.hit') && m.classList.contains('hit-area')) return;
      const s = getComputedStyle(m); const paint = m.tagName === 'circle' && s.fill === 'none' || m.tagName === 'polyline' ? s.stroke : s.fill;
      const c = rgba(paint); if (!c || c[3] === 0) return;
      if (m.tagName === 'circle' && s.fill !== 'none' && m.classList.contains('dot')) return;   // a hollow dot: drawn by its outline
      const r = ratio(over(c, card), card); if (r < 3) bad.push(['chart mark', name(m), +r.toFixed(2)]);
    });
  });
  return bad;
}"""


def journal_something(pg, base):
    """Sets a test on Tests > Set a test, so the 'Done: ... Undo' bar shows on every page afterwards."""
    pg.goto(f"{base}/parent/set-test", wait_until="load")
    pg.evaluate("""() => { const s = document.querySelector('select[name=what]'); const o = [...s.options].find(o => o.value.startsWith('t:')); s.value = o.value;
                           s.dispatchEvent(new Event('change', {bubbles: true})); }""")
    with pg.expect_navigation(wait_until="load"): pg.click("button:has-text('Set the test')")


def test_r7_set_a_practice_is_sent_once_and_then_shows_practice_set(portal, pytestconfig):
    from playwright.sync_api import sync_playwright
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = p.__getattribute__(name).launch(); pg = b.new_page(viewport={"width": 1440, "height": 900})
            sign_in(pg, base, "parent", PW["parent"])
            pg.goto(f"{base}/parent", wait_until="load")
            btn = pg.locator("section.week2 form[data-once] button")
            if btn.count() != 1: problems.append((name, "no 'Set a practice on it' button")); b.close(); continue
            pg.route("**/parent/practise-weak", lambda route: route.fulfill(status=204))      # 204: the browser stays on the page, so we can look at the button
            btn.click(); pg.wait_for_timeout(300)
            if not pg.evaluate("() => document.querySelector('section.week2 form[data-once] button').disabled"): problems.append((name, "the button can still be pressed after sending"))
            pg.unroute("**/parent/practise-weak")
            pg.goto(f"{base}/parent", wait_until="load")
            with pg.expect_navigation(wait_until="load"): pg.locator("section.week2 form[data-once] button").click()
            week = pg.locator("section.week2")
            if week.locator("button:has-text('Practice set')").count() != 1 or not week.locator("button:has-text('Practice set')").is_disabled():
                problems.append((name, "no disabled 'Practice set' after setting it", week.inner_text()[:300]))
            if week.locator("form[action$='/parent/practise-weak']").count(): problems.append((name, "the form to set it again is still there"))
            b.close()
            # put the practice back for the next browser
            portal.con.execute("DELETE FROM assignments WHERE note LIKE 'Practice on %'"); portal.con.commit()
    assert not problems, problems


def test_r7_charts_and_banners_are_readable_in_every_colour_scheme(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    problems = []
    pages = {"parent": ["/parent", "/parent/progress", "/parent/surprise", "/parent/set-test"], "student": ["/student", "/student/progress"],
             "admin": ["/admin/health", "/admin/users"], None: ["/reset/not-a-real-link"]}
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = p.__getattribute__(name).launch()
            for w, h in VIEWPORTS:
                for who, urls in pages.items():
                    pg = b.new_page(viewport={"width": w, "height": h})
                    if who: sign_in(pg, base, who, PW[who])
                    if who == "parent": journal_something(pg, base)                      # the undo bar, and a flash message, on the next page
                    for u in urls:
                        pg.goto(base + u, wait_until="load")
                        seen = pg.evaluate("() => ({charts: document.querySelectorAll('svg.chart').length, banners: document.querySelectorAll('.undobar, .flash, .persist-alert').length})")
                        for s in SCHEMES:
                            for kind, what, r in pg.evaluate(AUDIT, s):
                                problems.append((name, w, who, u, s, kind, what, r))
                        if u == "/parent" and (not seen["charts"] or not seen["banners"]): problems.append((name, w, who, u, "the page had no charts or no undo bar to check", seen))
                    pg.close()
            b.close()
    assert not problems, "\n".join(map(str, problems[:60])) + f"\n({len(problems)} in all)"
