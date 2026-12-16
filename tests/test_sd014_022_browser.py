"""Phase 5 findings fixed in the stylesheets and scripts, checked in a real browser (run in Chromium and Firefox).
SD-014: the account type in the header failed colour contrast on every signed-in page.
SD-016: links inside sentences were told apart from the text by colour only.
SD-017: many controls were smaller than 44 px on a phone (header, breadcrumbs, help tips, standalone links, tick boxes...).
SD-018: the section tabs overlapped and were cut off on a phone.
SD-020: wide tables that scroll sideways on a phone couldn't be scrolled with the keyboard.
SD-021: chart links were hidden from screen readers and the legend showed no keyboard focus.
SD-021a: on My progress, a subject bar's link name didn't contain the words read inside it (axe label-content-name-mismatch).
SD-022: Admin > Settings squeezed the 'not set' badge on a phone so its words spilled out.
SD-023: in the dark colour schemes the file pickers, the marks bar, the pace line and the chart bar values were too faint
(fixed light colours under the scheme's light text, or fixed dark text on the scheme's dark background).
SD-024: a subject at 100% (or close) had its value cut off at the chart's right edge ('100%' showed as '10'), and a name
starting with A or W lost the foot of its first letter at the left edge.
Run: pytest tests/test_sd014_022_browser.py --browser chromium --browser firefox"""
import pytest
from axe_playwright_python.sync_playwright import Axe

import os

from studyportal import charts, themes
from tests.journey_support import site, sign_in  # noqa: F401
from tests.test_ui_sweep import open_as, PROBE, FOCUS, VIEWPORTS, browser_context_args  # noqa: F401
from tests.test_route_matrix import samples

pytestmark = [pytest.mark.browser]
LAPTOP, PHONE = VIEWPORTS["laptop"], VIEWPORTS["phone"]


def axe(page, rules, where=None):
    res = Axe().run(page, context=where, options={"runOnly": {"type": "rule", "values": rules}})
    return [f"{v['id']}: {[n['target'] for n in v['nodes']][:4]}" for v in res.response.get("violations", [])]


def as_(persona, site, new_context, viewport):
    page = new_context(viewport=viewport).new_page(); page.set_default_timeout(20000)
    open_as(persona, site, page); return page


def ids(site):
    s = samples(site.portal)
    return {"ev": site.ids["evaluated"], "live": site.ids["in_progress"], "sid": s["sid"], "tt": s["tid"]["parent_timetable_edit"],
            "qid": s["qid"]["fix_it"], "aid": s["aid"]}


def visit(page, site, path):
    page.goto(site.url(path), wait_until="load")
    try: page.wait_for_load_state("networkidle", timeout=5000)
    except Exception: pass


# ------------------------------------------------------------------ SD-014
def test_sd014_the_account_type_in_the_header_is_readable_in_every_scheme(site, new_context):
    site.con.execute("UPDATE users SET prefs = NULL"); site.con.commit()             # everyone follows the portal's scheme and the device
    page = as_("parent", site, new_context, LAPTOP); bad = {}
    for scheme in themes.NAMES:
        site.setting("ui_theme", scheme)
        for mode in ("light", "dark"):
            page.emulate_media(color_scheme=mode); visit(page, site, "/parent")
            assert page.locator("header .whoami .role").is_visible()
            v = axe(page, ["color-contrast"], "header")
            if v: bad[f"{scheme} {mode}"] = v
    assert not bad, bad


# ------------------------------------------------------------------ SD-016
LINK_PAGES = {"admin": ["/password", "/admin/errors", "/parent/network", "/parent/settings", "/admin/users"],
              "parent": ["/parent/assignments", "/parent/students", "/timetable", "/parent/set-test", "/parent/timetables/{tt}"],
              "padmin": ["/parent/timers"], "student": ["/student", "/student/subject/{sid}", "/attempt/{ev}/summary"], "viewer": ["/parent/attempt/{ev}"]}


@pytest.mark.parametrize("persona", list(LINK_PAGES))
def test_sd016_links_in_sentences_are_not_told_apart_by_colour_only(site, new_context, persona):
    page = as_(persona, site, new_context, LAPTOP); n = ids(site); bad = {}
    for u in LINK_PAGES[persona]:
        visit(page, site, u.format(**n))
        v = axe(page, ["link-in-text-block"])
        if v: bad[u] = v
    assert not bad, bad


# ------------------------------------------------------------------ SD-017
TAP_PAGES = {"anon": ["/login", "/forgot", "/login/code"],
             "student": ["/student", "/notifications", "/work", "/attempt/{ev}/summary", "/student/flashcards", "/student/progress", "/tests",
                         "/attempt/{live}", "/attempt/{ev}/fix/{qid}"],
             "parent": ["/parent", "/parent/marking", "/parent/timetables", "/parent/content", "/tests", "/parent/attempt/{ev}", "/parent/content/{aid}",
                        "/parent/results"],
             "admin": ["/admin", "/admin/offsite", "/help", "/settings/email", "/account", "/parent/network", "/admin/otp", "/admin/users", "/parent/firewall"],
             "auditor": ["/settings"]}


@pytest.mark.parametrize("persona", list(TAP_PAGES))
def test_sd017_every_control_is_at_least_44px_on_a_phone(site, new_context, persona):
    page = as_(persona, site, new_context, PHONE); n = ids(site); bad = {}
    for u in TAP_PAGES[persona]:
        visit(page, site, u.format(**n))
        r = page.evaluate(PROBE, True)
        if r["small"]: bad[u] = r["small"]
        if r["overlap"]: bad[u + " overlap"] = r["overlap"]                          # bigger targets mustn't run into each other
        if r["over"] > 0: bad[u + " sideways"] = r["over"]
    assert not bad, bad


# ------------------------------------------------------------------ SD-018
TABS = r"""() => { const a = [...document.querySelectorAll('nav.subnav a')].filter(e => e.getBoundingClientRect().width > 0);
  const out = []; a.forEach(e => { if (e.scrollWidth > e.clientWidth + 1) out.push('cut off: ' + e.textContent.trim()); });
  for (let i = 0; i + 1 < a.length; i++) { const p = a[i].getBoundingClientRect(), q = a[i + 1].getBoundingClientRect(); if (q.left < p.right - 1) out.push('overlap: ' + a[i].textContent.trim() + ' / ' + a[i + 1].textContent.trim()); }
  return {n: a.length, out: out}; }"""


def test_sd018_the_section_tabs_are_whole_and_apart_on_a_phone(site, new_context):
    page = as_("parent", site, new_context, PHONE); bad = {}
    for u in ("/parent/set-test", "/parent/content", "/tests", "/parent/surprise"):
        visit(page, site, u)
        r = page.evaluate(TABS)
        assert r["n"] >= 3, u
        if r["out"]: bad[u] = r["out"]
    assert not bad, bad
    visit(page, site, "/parent/set-test")                                            # the row scrolls to the last tab, which is whole and can be tapped
    last = page.locator("nav.subnav a").last
    last.scroll_into_view_if_needed(); box = last.bounding_box()
    assert box and box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"] + 1 and box["height"] >= 44


# ------------------------------------------------------------------ SD-020
SCROLL_PAGES = {"student": ["/timetable"], "admin": ["/parent/security"], "parent": ["/parent/attempt/{ev}", "/parent/timetables/{tt}"]}
REGION = r"""() => { const e = document.activeElement; const cs = getComputedStyle(e);
  return {region: e.classList.contains('tscroll'), role: e.getAttribute('role'), name: e.getAttribute('aria-label') || '',
          ring: cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 1}; }"""


@pytest.mark.parametrize("persona", list(SCROLL_PAGES))
def test_sd020_a_table_that_scrolls_sideways_can_be_reached_and_scrolled_by_keyboard(site, new_context, persona):
    page = as_(persona, site, new_context, PHONE); n = ids(site); bad = {}
    for u in SCROLL_PAGES[persona]:
        visit(page, site, u.format(**n))
        v = axe(page, ["scrollable-region-focusable"])
        if v: bad[u] = v; continue
        wide = page.evaluate("() => [...document.querySelectorAll('.tscroll')].filter(e => e.scrollWidth > e.clientWidth + 1).length")
        assert wide, f"{u}: no table wider than the phone"
        page.locator("body").click(position={"x": 1, "y": 1}); found = None
        for _ in range(150):
            page.keyboard.press("Tab"); f = page.evaluate(REGION)
            if f["region"]: found = f; break
        if not found: bad[u] = "Tab never reaches the scrolling table"; continue
        if not (found["role"] == "region" and found["name"] and found["ring"]): bad[u] = found; continue
        before = page.evaluate("() => document.activeElement.scrollLeft")
        page.keyboard.press("ArrowRight"); page.keyboard.press("ArrowRight"); page.wait_for_timeout(300)
        if page.evaluate("() => document.activeElement.scrollLeft") <= before: bad[u] = "the arrow keys don't scroll it"
    assert not bad, bad


# ------------------------------------------------------------------ SD-021
def test_sd021_chart_links_are_reachable_named_and_show_focus(site, new_context):
    page = as_("parent", site, new_context, LAPTOP)
    visit(page, site, "/parent")
    assert not axe(page, ["nested-interactive"])
    page.locator("body").click(position={"x": 1, "y": 1}); seen = []
    for _ in range(120):
        page.keyboard.press("Tab")
        if page.evaluate("() => !!document.activeElement.closest('svg.chart')"):
            f = page.evaluate(FOCUS); seen.append(f)
            if len(seen) >= 2: break
    assert seen, "Tab never reaches a chart link"
    assert all(f["ring"] and f["inview"] for f in seen), seen
    assert all(f["name"] and f["name"] != "a" for f in seen), seen               # each is named by the words it shows


# ------------------------------------------------------------------ SD-021b
SLICE_FOCUS = r"""() => { const a = document.activeElement; return a && a.closest('svg.chart') ? getComputedStyle(a).outlineStyle : null; }"""


def test_sd021b_a_focused_pie_slice_has_no_square_box_and_its_legend_row_keeps_the_ring(site, new_context):
    page = as_("parent", site, new_context, LAPTOP)
    visit(page, site, "/parent/progress")
    slice_ = page.locator("svg.chart.pie a[tabindex='-1']").first
    assert slice_.count(), "no pie slice links to check"
    page.keyboard.press("Tab"); slice_.focus()                                          # focus after a key press, so :focus-visible applies
    assert page.evaluate(SLICE_FOCUS) == "none", "a focused pie slice draws a square focus box"
    row = page.locator("svg.chart.pie a:not([tabindex])").first
    page.keyboard.press("Tab"); row.focus()
    assert page.evaluate(SLICE_FOCUS) == "solid", "the legend row lost its focus ring (SD-021)"


# ------------------------------------------------------------------ SD-021a
@pytest.mark.parametrize("viewport", [LAPTOP, PHONE], ids=["laptop", "phone"])
def test_sd021a_each_subject_bar_link_is_named_by_the_words_on_it(site, new_context, viewport):
    page = as_("student", site, new_context, viewport)
    visit(page, site, "/student/progress")
    assert page.locator("svg.chart.bars a[aria-label]").count() >= 1, "no subject bar links to check"
    assert not axe(page, ["label-content-name-mismatch", "nested-interactive", "svg-img-alt"])


# ------------------------------------------------------------------ SD-022
def test_sd022_the_not_set_badge_keeps_its_words_on_a_phone(site, new_context):
    page = as_("admin", site, new_context, PHONE)
    visit(page, site, "/parent/settings")
    badge = page.locator("label.check .tag").first
    assert badge.is_visible()
    assert page.evaluate("() => { const e = document.querySelector('label.check .tag'); return e.scrollWidth <= e.clientWidth + 1; }")
    r = page.evaluate(PROBE, True)
    assert not r["clipped"], r["clipped"]


# ------------------------------------------------------------------ SD-023
CHART_CONTRAST = r"""() => { const rgb = s => (s.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
  const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const x = lum(rgb(a)), y = lum(rgb(b)); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const out = [];
  for (const t of document.querySelectorAll('svg.chart text.val')) {
    const b = t.getBBox(), cx = b.x + b.width / 2, cy = b.y + b.height / 2; let under = null;
    for (const r of t.ownerSVGElement.querySelectorAll('rect')) { const q = r.getBBox(); if (cx >= q.x && cx <= q.x + q.width && cy >= q.y && cy <= q.y + q.height) under = r; }
    if (under) { const k = ratio(getComputedStyle(t).fill, getComputedStyle(under).fill);
      if (k < 4.5) out.push([t.textContent, getComputedStyle(t).fill, getComputedStyle(under).fill, Math.round(k * 100) / 100]); } }
  return out; }"""
DARK = [("dark-study", "dark"), ("classic-navy-teal", "dark"), ("charcoal-espresso", "light")]


@pytest.mark.parametrize("scheme,mode", DARK, ids=[f"{s}-{m}" for s, m in DARK])
def test_sd023_text_is_readable_in_the_dark_schemes(site, new_context, scheme, mode):
    site.setting("ui_theme", scheme); site.con.execute("UPDATE users SET prefs = NULL"); site.con.commit()
    i = ids(site); bad = {}
    for persona, paths in (("parent", ["/parent/marking", "/parent/content", f"/parent/content/{i['aid']}"]), ("admin", ["/parent/network"]),
                           ("student", [f"/attempt/{i['live']}", "/student/progress"])):
        ctx = new_context(viewport=LAPTOP, color_scheme=mode); page = ctx.new_page(); page.set_default_timeout(20000)
        open_as(persona, site, page)
        for path in paths:
            visit(page, site, path)
            found = axe(page, ["color-contrast"])
            if page.locator("#pace").count():
                for state in ("behind", "ahead", "ontrack"):                 # the pace line in each state it can show
                    page.evaluate("s => { const p = document.querySelector('#pace'); p.classList.remove('behind', 'ahead', 'ontrack'); p.classList.add(s); if (!p.textContent.trim()) p.textContent = 'Pace: 3 of 20 marks'; }", state)
                    found += [f"pace {state}: {x}" for x in axe(page, ["color-contrast"], "#pace")]
            found += [f"chart value {x}" for x in page.evaluate(CHART_CONTRAST)]
            if found: bad[f"{persona} {path}"] = found
        ctx.close()
    assert not bad, "\n".join(f"{k}: {v}" for k, v in bad.items())


# ------------------------------------------------------------------ SD-024
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
# text outside the chart's box is cut off (a value at the right edge, or the foot of an 'A' or 'W' at the left)
OUTSIDE = r"""() => { const s = document.querySelector('svg.chart'), vb = s.viewBox.baseVal, out = [];
  for (const t of s.querySelectorAll('text')) { const b = t.getBBox(); if (b.x < vb.x - 0.5 || b.x + b.width > vb.x + vb.width + 0.5) out.push([t.textContent, Math.round(b.x), Math.round(b.x + b.width), vb.width]); }
  return out; }"""


@pytest.mark.parametrize("scheme,mode", [("classic-navy-teal", "light"), ("dark-study", "dark")], ids=["light", "dark"])
@pytest.mark.parametrize("viewport", [LAPTOP, PHONE], ids=["laptop", "phone"])
def test_sd024_a_bar_value_is_never_cut_off_and_stays_readable(new_context, viewport, scheme, mode):
    css = "".join(open(os.path.join(STATIC, f), encoding="utf-8").read() for f in ("style.css", "ui.css", "themes.css", "v37.css"))
    page = new_context(viewport=viewport, color_scheme=mode).new_page()
    for items in ([("Maths", 100, "", "/a"), ("Physics", 98, "", None), ("Biology", 96, "", None), ("Chemistry", 50, "", None), ("Art", 0, "", None)],
                  [("English Language and Literature Studies", 100, "", "/a"), ("Maths", 99, "", None), ("Art", 3, "", None)]):
        page.set_content(f'<!doctype html><html lang="en-GB" data-theme="{scheme}"><head><style>{css}</style></head>'
                         f'<body><main><section class="card">{charts.bars(items, "By subject")}</section></main></body></html>')
        assert not page.evaluate(OUTSIDE), page.evaluate(OUTSIDE)
        assert not page.evaluate(CHART_CONTRAST), page.evaluate(CHART_CONTRAST)

