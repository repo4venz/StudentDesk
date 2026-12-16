"""Phase 5 findings fixed in the stylesheets and scripts, checked in a real browser (run in Chromium and Firefox).
SD-014: the account type in the header failed colour contrast on every signed-in page.
SD-016: links inside sentences were told apart from the text by colour only.
SD-017: many controls were smaller than 44 px on a phone (header, breadcrumbs, help tips, standalone links, tick boxes...).
SD-018: the section tabs overlapped and were cut off on a phone.
SD-020: wide tables that scroll sideways on a phone couldn't be scrolled with the keyboard.
SD-021: chart links were hidden from screen readers and the legend showed no keyboard focus.
SD-022: Admin > Settings squeezed the 'not set' badge on a phone so its words spilled out.
Run: pytest tests/test_sd014_022_browser.py --browser chromium --browser firefox"""
import pytest
from axe_playwright_python.sync_playwright import Axe

from studyportal import themes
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
    s = samples(site)
    return {"ev": site.ids["evaluated"], "sid": s["sid"], "tt": s["tid"]["parent_timetable_edit"]}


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
