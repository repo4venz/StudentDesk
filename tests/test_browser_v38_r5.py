"""38.0 R5 in real browsers (Chromium and Firefox; Edge uses Chromium's engine), at 1440x900 (laptop) and 390x844 (phone):
the surprise-test summary follows the choices and stops Set when nothing can be made (5.1), "Show questions for the ticked topics"
opens the list in place and scrolls smoothly to it with nothing typed lost (5.2, V38-B15), and the Overview's two charts sit side by
side on a wide screen and one above the other on a phone, in the theme's chart colours, light and dark (5.3).
Run: pytest tests/test_browser_v38_r5.py --browser chromium --browser firefox"""
import os
import pytest
from tests.test_browser_ui import live, sign_in, browsers, VIEWPORTS
from tests.test_v38_r5 import year_topics, clear_window, marked, when

pytestmark = [pytest.mark.browser]
PARENT = ("parent", "Kettle-Blue-42")
SHOTS = os.environ.get("STUDYDESK_SHOTS")             # optional: a folder for screenshots to look at

SUMMARY = """() => { const q = k => document.querySelector('[data-sum="' + k + '"]');
  return {n: +q('questions').textContent, marks: q('marks').textContent, none: q('none').hidden, notes: [...q('notes').children].map(li => li.textContent),
          subjects: [...q('subjects').children].map(li => li.textContent), set: document.querySelector('button[data-set]').disabled,
          over: document.documentElement.scrollWidth - innerWidth}; }"""

CHARTS = """() => { const s = document.querySelector('.charts-two'); if (!s) return null;
  const [a, b] = [...s.children].map(e => e.getBoundingClientRect()), svg = s.querySelector('svg.mbars'), bar = svg && svg.querySelector('path.s1');
  const sb = svg ? svg.getBoundingClientRect() : null;
  return {a: {l: a.left, r: a.right, t: a.top, b: a.bottom}, b: {l: b.left, r: b.right, t: b.top, b: b.bottom}, bars: svg ? svg.querySelectorAll('path[class^="s"]').length : 0,
          fill: bar ? getComputedStyle(bar).fill : null, line: (l => l ? getComputedStyle(l).stroke : null)(s.querySelector('svg.chart:not(.mbars) .line')), token: getComputedStyle(document.documentElement).getPropertyValue('--chart-1').trim(),
          svgFits: sb ? sb.right <= b.right + 0.5 && sb.width > 150 : false, legend: s.querySelectorAll('.chart-legend li').length,
          over: document.documentElement.scrollWidth - innerWidth}; }"""


def rgb(hexv):
    h = hexv.lstrip("#"); return f"rgb({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)})"


def settle(pg, js, ms=4000):
    """Waits until the summary has been redrawn from the server (the request is debounced by 300 ms)."""
    pg.wait_for_timeout(450); pg.wait_for_load_state("networkidle", timeout=ms); return pg.evaluate(js)


def test_surprise_summary_and_questions_in_place_in_real_browsers(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    kid = portal.ids["student"]; tids = year_topics(portal, 2); problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = getattr(p, name).launch()
            for w, h in VIEWPORTS:
                pg = b.new_page(viewport={"width": w, "height": h}); errors = []
                pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                sign_in(pg, base, *PARENT); pg.goto(f"{base}/parent/surprise?student={kid}", wait_until="load")
                pg.evaluate("() => document.querySelectorAll('input[name=topic]:checked').forEach(e => e.click())")
                s = settle(pg, SUMMARY)
                if not (s["n"] == 0 and not s["none"] and s["set"]): problems.append((name, w, "nothing ticked: the summary should say so and Set should wait", s))
                for t in tids: pg.check(f'input[name=topic][value="{t}"]')
                pg.check('input[name=size][value="very_long"]')
                s = settle(pg, SUMMARY)
                want = pg.evaluate("""async () => { const f = document.getElementById('surprise'), p = new URLSearchParams();
                    ['student', 'seed'].forEach(n => p.append(n, f.elements[n].value)); p.append('size', 'very_long');
                    f.querySelectorAll('input[name=topic]:checked').forEach(e => p.append('topic', e.value));
                    return (await fetch(f.dataset.preview + '?' + p, {headers: {Accept: 'application/json'}})).json(); }""")
                if not (s["n"] == want["questions"] and s["marks"] == want["marks"] and len(s["subjects"]) == len(want["subjects"]) and not s["set"] and s["none"]):
                    problems.append((name, w, "the summary doesn't match the test Set would make", s, want))
                pg.fill("#custom_marks", "0")
                s = settle(pg, SUMMARY)
                if not (pg.is_checked('input[name=size][value="custom"]') and s["set"] and any("1 to 200" in n for n in s["notes"])):
                    problems.append((name, w, "a custom length of 0 should choose Custom, explain the range and stop Set", s))
                pg.fill("#custom_marks", "12")
                s = settle(pg, SUMMARY)
                if s["set"] or s["n"] < 1: problems.append((name, w, "a custom length of 12 should be usable", s))
                if s["over"] > 0: problems.append((name, w, "the surprise page scrolls sideways", s["over"]))
                if SHOTS: pg.locator("#summary").screenshot(path=os.path.join(SHOTS, f"r5_summary_{name}_{w}.png"))

                # 5.2: the questions open in place and the page glides to them; nothing typed is lost (V38-B15)
                pg.fill('input[name=title]', "Friday check"); pg.fill("#minutes", "25")
                pg.evaluate("""() => { window.__same = 1; window.__glide = [];
                    const o = Element.prototype.scrollIntoView; Element.prototype.scrollIntoView = function (a) { window.__glide.push([this.id, a && a.behavior]); return o.apply(this, arguments); }; }""")
                btn = pg.locator('button[name=pick]'); btn.scroll_into_view_if_needed()
                btn.click()
                pg.wait_for_function("() => document.activeElement && document.activeElement.id === 'pick-h'", timeout=8000)
                pg.wait_for_function("""() => new Promise(r => { let last = scrollY, still = 0; const t = setInterval(() => { if (Math.abs(scrollY - last) < 1) { if (++still > 4) { clearInterval(t); r(true); } }
                                         else { still = 0; last = scrollY; } }, 60); })""", timeout=8000)
                st = pg.evaluate("""() => ({same: window.__same === 1, glide: window.__glide, top: document.getElementById('pick-h').getBoundingClientRect().top, y: scrollY,
                                           title: document.querySelector('input[name=title]').value, minutes: document.getElementById('minutes').value,
                                           size: (document.querySelector('input[name=size]:checked') || {}).value, rows: document.querySelectorAll('#pick input[name=qid]').length,
                                           hash: location.hash})""")
                if not st["same"]: problems.append((name, w, "the page reloaded instead of opening the questions in place", st))
                if not (0 <= st["top"] <= 120): problems.append((name, w, "the questions' heading isn't at the top of the screen", st))
                if st["glide"] != [["pick-h", "smooth"]]: problems.append((name, w, "the page should glide (smooth scrolling) to the questions' heading", st))
                if (st["title"], st["minutes"], st["size"]) != ("Friday check", "25", "custom") or st["rows"] < 1: problems.append((name, w, "something typed was lost", st))
                pg.check('#pick input[name=qid] >> nth=0')
                s = settle(pg, SUMMARY)
                if s["n"] != 1 or not any("exactly those" in n for n in s["notes"]): problems.append((name, w, "one picked question should make a one-question test", s))
                if errors: problems.append((name, w, "console errors", errors))
                pg.close()
            # reduced motion: the page moves at once instead of gliding
            ctx = b.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce"); pg = ctx.new_page()
            sign_in(pg, base, *PARENT); pg.goto(f"{base}/parent/surprise?student={kid}&topic={tids[0]}&refill=1", wait_until="load")
            pg.evaluate("""() => { window.__glide = []; const o = Element.prototype.scrollIntoView;
                Element.prototype.scrollIntoView = function (a) { window.__glide.push([this.id, a && a.behavior]); return o.apply(this, arguments); }; }""")
            pg.locator('button[name=pick]').click()
            pg.wait_for_function("() => document.activeElement && document.activeElement.id === 'pick-h'", timeout=8000)
            g = pg.evaluate("() => window.__glide")
            if g != [["pick-h", "auto"]]: problems.append((name, "reduced motion should move at once", g))
            ctx.close()
            b.close()
    assert not problems, problems


def test_overview_charts_side_by_side_or_stacked_in_theme_colours(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    from studyportal import themes
    kid = portal.ids["student"]; clear_window(portal)
    for k, (nm, got) in enumerate((("Zoology R5", 7), ("Astronomy R5", 4), ("Geology R5", 9))):
        marked(portal, nm, got, 10, when(k)); marked(portal, nm, got - 2, 10, when(k + 2))
    light, dark = rgb(themes.TOKENS["classic-navy-teal"]["chart-1"]), rgb(themes.TOKENS["dark-study"]["chart-1"])
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = getattr(p, name).launch()
            for w, h in VIEWPORTS:
                for scheme, want in (("light", light), ("dark", dark)):
                    ctx = b.new_context(viewport={"width": w, "height": h}, color_scheme=scheme); pg = ctx.new_page(); errors = []
                    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                    sign_in(pg, base, *PARENT); pg.goto(f"{base}/parent?student={kid}", wait_until="load")
                    c = pg.evaluate(CHARTS)
                    if not c: problems.append((name, w, scheme, "the two charts are missing")); ctx.close(); continue
                    if w > 700 and not (abs(c["a"]["t"] - c["b"]["t"]) < 2 and c["b"]["l"] >= c["a"]["r"]): problems.append((name, w, scheme, "not side by side on a wide screen", c))
                    if w < 700 and not (c["b"]["t"] >= c["a"]["b"] - 0.5): problems.append((name, w, scheme, "not one above the other on a phone", c))
                    if c["bars"] != 6 or c["legend"] != 3: problems.append((name, w, scheme, "bars or legend missing", c))
                    if c["fill"] != want: problems.append((name, w, scheme, "bars don't use the theme's chart colour", c["fill"], want))
                    if c["line"] != want: problems.append((name, w, scheme, "the overall line doesn't use the theme's chart colour (V38-B17)", c["line"], want))
                    if not c["svgFits"] or c["over"] > 0: problems.append((name, w, scheme, "the chart overflows", c))
                    pg.locator(".charts-two details.chart-table summary").click()
                    t = pg.evaluate("() => { const d = document.querySelector('.charts-two details.chart-table'); return {open: d.open, rows: d.querySelectorAll('tbody tr').length, over: document.documentElement.scrollWidth - innerWidth}; }")
                    if not (t["open"] and t["rows"] == 6 and t["over"] <= 0): problems.append((name, w, scheme, "the table view doesn't open cleanly", t))
                    if SHOTS: pg.locator(".charts-two").screenshot(path=os.path.join(SHOTS, f"r5_charts_{name}_{w}_{scheme}.png"))
                    if errors: problems.append((name, w, scheme, "console errors", errors))
                    ctx.close()
            b.close()
    assert not problems, problems
