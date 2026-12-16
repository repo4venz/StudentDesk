"""Phase 5: UI and non-functional checks in real browsers. Every GET page each persona can open (the Phase 3 route map: the rules
that answer 200 for that persona), at 1440x900 and 390x844, in Chromium and Firefox. A page fails on: a console or page error;
an HTTP 5xx (the page or anything it loads); sideways scrolling; a control off-screen or overlapping another; clipped text;
a tap target under 44 px on the phone size; an axe violation of serious or critical impact (colour contrast below WCAG AA
included); a visible date not in UK form. The colour-scheme sweep repeats the layout and contrast checks in all 6 schemes,
light and dark. Visual differences are compared against approved baselines in test-results\\p5\\baselines (the first run writes
candidates to test-results\\p5\\candidates).
Run: pytest tests/test_ui_sweep.py --browser chromium --browser firefox -m browser"""
import io
import json
import os
import re

import pytest
from playwright.sync_api import expect  # noqa: F401

import tests.run_all as R
from studyportal import themes
from tests.journey_support import site, sign_in  # noqa: F401
from tests.route_inventory import inventory
from tests.test_route_matrix import samples, address, PADMIN

pytestmark = [pytest.mark.browser]

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(os.path.dirname(os.path.dirname(HERE)), "test-results", "p5")
VIEWPORTS = {"laptop": {"width": 1440, "height": 900}, "phone": {"width": 390, "height": 844}}
PERSONAS = ["anon", "student", "parent", "padmin", "viewer", "admin", "auditor", "god"]
SKIP = ("/logout", "/ping", "/r-<token>")                        # signing out, the keep-alive, the recovery console (Phase 4)
NOT_PAGES = re.compile(r"download|\.csv|\.zip|\.xlsx|\.bat|\.ics|/excel|template|blank-|/media/|/static/|/heartbeat|/status$|\.well-known|/preview$")

@pytest.fixture
def browser_context_args(browser_context_args):
    """Each test chooses its own window size."""
    return {k: v for k, v in browser_context_args.items() if k != "viewport"}


# ------------------------------------------------------------------ one probe for layout: overflow, off-screen, overlap, clipped, small targets, dates
PROBE = r"""(phone) => {
  const vis = e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && !e.closest('[hidden], details:not([open]) > :not(summary), dialog:not([open])'); };
  const name = e => ((e.innerText || e.value || e.getAttribute('aria-label') || e.name || e.tagName) + '').trim().replace(/\s+/g, ' ').slice(0, 30);
  const scroller = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if (o === 'auto' || o === 'scroll' || o === 'hidden') return true; } return false; };
  const out = {over: document.documentElement.scrollWidth - window.innerWidth, offscreen: [], overlap: [], clipped: [], small: [], dates: []};
  const ctl = [...document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, summary')].filter(e => vis(e) && !e.closest('svg'));
  for (const e of ctl) { const r = e.getBoundingClientRect(); if ((r.right > window.innerWidth + 1 || r.left < -1) && !scroller(e)) out.offscreen.push(name(e)); }
  // each line box of a control (a link that wraps onto two lines has two boxes; its bounding box would wrongly cover the line before)
  const main = ctl.filter(e => e.closest('main')), R = main.map(e => [...e.getClientRects()].filter(b => b.width > 0 && b.height > 0));
  const hit = (P, Q) => P.some(p => Q.some(q => Math.min(p.right, q.right) - Math.max(p.left, q.left) > 3 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 3));
  for (let i = 0; i < main.length; i++) for (let j = i + 1; j < main.length; j++) {
    const a = main[i], b = main[j];
    if (a.contains(b) || b.contains(a) || (a.closest('label') && a.closest('label') === b.closest('label'))) continue;
    if (hit(R[i], R[j])) out.overlap.push(name(a) + ' / ' + name(b));
  }
  const textBox = e => { const rg = document.createRange(), it = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); let l = Infinity, r = -Infinity;
    for (let n = it.nextNode(); n; n = it.nextNode()) { if (!n.textContent.trim() || n.parentElement.closest('[aria-hidden=true], .sr-only')) continue;
      rg.selectNodeContents(n); for (const b of rg.getClientRects()) { l = Math.min(l, b.left); r = Math.max(r, b.right); } }
    return r > l ? [l, r] : null; };
  document.querySelectorAll('.btn, .tag, header .nav a, .adminnav a, nav.subnav a, h1, h2, h3, label, .chip, th, td').forEach(e => {
    if (!vis(e) || getComputedStyle(e).textOverflow === 'ellipsis') return;
    const t = textBox(e), b = e.getBoundingClientRect(); if (!t) return;
    if (t[0] < b.left - 1 || t[1] > b.right + 1) out.clipped.push(name(e)); });         // the words themselves run past their box
  if (phone) for (const e of ctl) {
    const inline = e.tagName === 'A' && !e.classList.contains('btn') && e.parentElement && (e.parentElement.innerText || '').trim().length > (e.innerText || '').trim().length + 15;
    if (inline) continue;                                                                             // a link inside a sentence (WCAG 2.5.5 exception)
    const t = e.matches('input[type=checkbox], input[type=radio]') && e.closest('label') ? e.closest('label') : e;   // a tick box's label is its target: it must be big enough
    const r = t.getBoundingClientRect(); if (Math.min(r.width, r.height) < 44 - 0.5) out.small.push(name(e) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
  }
  const walker = document.createTreeWalker(document.querySelector('main') || document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const p = n.parentElement; if (!p || p.closest('code, pre, .ids, script, style, textarea, [data-iso]') || !vis(p)) continue;
    const m = n.textContent.match(/\b(\d{4}-\d{2}-\d{2})\b|\b(\d{1,2}\/\d{1,2}\/\d{2,4})\b/); if (m) out.dates.push(m[0] + ' in "' + n.textContent.trim().slice(0, 40) + '"');
  }
  for (const k of ['offscreen', 'overlap', 'clipped', 'small', 'dates']) out[k] = [...new Set(out[k])].slice(0, 6);
  return out; }"""


def matrix_pages(persona, site):
    """The rules the Phase 3 matrix found open (200) for this persona, as concrete addresses."""
    who = "padmin" if persona == "padmin" else persona
    path = os.path.join(os.path.dirname(RESULTS), "p3", "matrix", f"matrix-{who}.csv")
    ok = {(r.split(",")[0], r.split(",")[1]) for r in open(path, encoding="utf-8").read().splitlines()[1:] if r.endswith(",2")}
    s = samples(site.portal); out = []
    for row in inventory(site.portal.app):
        if row["method"] != "GET" or (row["rule"], "GET") not in ok or row["rule"] in SKIP or NOT_PAGES.search(row["rule"]): continue
        out.append(address(row["rule"], row["endpoint"], s))
    return sorted(set(out))


def open_as(persona, site, page):
    """Signs the persona in through the real sign-in page (god mode through the recovery console)."""
    site.setting("susp_forbidden_max", "100000")
    if persona == "anon": return
    if persona == "padmin":
        R.mkuser(site.con, site.dir, PADMIN[0], "Parent Admin", "parent", PADMIN[1], "guardian")
        site.con.execute("UPDATE users SET admin_rights = 1 WHERE username = ?", (PADMIN[0],))
        site.con.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES ((SELECT id FROM users WHERE username = ?), ?, datetime('now'))", (PADMIN[0], site.ids["student"]))
        site.con.commit(); sign_in(page, site, PADMIN[0], pw=PADMIN[1]); return
    if persona == "god":
        secret = site.god_secret(); page.goto(site.url(f"/{secret}"))
        page.get_by_label("Username").fill("keeper"); page.get_by_label("Password").fill("Recovery-Pass-2026!")
        with page.expect_navigation(): page.get_by_role("button", name="Continue").click()
        with page.expect_navigation(): page.get_by_role("button", name="Open the whole portal in god mode").click()
        return
    sign_in(page, site, persona)


def watch(page):
    seen = {"console": [], "pageerror": [], "5xx": []}
    page.on("console", lambda m: seen["console"].append(m.text[:160]) if m.type == "error" else None)
    page.on("pageerror", lambda e: seen["pageerror"].append(str(e)[:160]))
    page.on("response", lambda r: seen["5xx"].append(f"{r.status} {r.url[-80:]}") if r.status >= 500 else None)
    return seen


def axe_serious(page):
    from axe_playwright_python.sync_playwright import Axe
    res = Axe().run(page)
    v = res.response.get("violations", [])
    return [f"{x['id']} ({x['impact']}, {len(x['nodes'])}): {x['nodes'][0]['target'] if x['nodes'] else ''}" for x in v if x.get("impact") in ("serious", "critical")]


def check_pages(page, site, urls, phone, axe=True):
    problems = {}
    seen = watch(page)
    for u in urls:
        for k in seen: seen[k].clear()
        resp = page.goto(site.url(u), wait_until="load")
        try: page.wait_for_load_state("networkidle", timeout=5000)
        except Exception: pass
        bad = {}
        if resp is not None and resp.status >= 500: bad["status"] = resp.status
        for k in ("console", "pageerror", "5xx"):
            if seen[k]: bad[k] = list(seen[k])[:4]
        r = page.evaluate(PROBE, phone)
        if r["over"] > 0: bad["sideways"] = r["over"]
        for k in ("offscreen", "overlap", "clipped", "small", "dates"):
            if r[k]: bad[k] = r[k]
        if axe:
            a = axe_serious(page)
            if a: bad["axe"] = a
        if bad: problems[u] = bad
    return problems


def report(name, problems):
    os.makedirs(RESULTS, exist_ok=True)
    with open(os.path.join(RESULTS, f"{name}.json"), "w", encoding="utf-8") as f: json.dump(problems, f, indent=1, ensure_ascii=False)
    return "\n".join(f"{u}: {json.dumps(v, ensure_ascii=False)[:600]}" for u, v in problems.items())


@pytest.mark.parametrize("size", list(VIEWPORTS))
@pytest.mark.parametrize("persona", PERSONAS)
def test_every_page_each_persona_opens_is_clean(site, new_context, browser_name, persona, size):
    page = new_context(viewport=VIEWPORTS[size]).new_page(); page.set_default_timeout(20000)
    open_as(persona, site, page)
    urls = matrix_pages(persona, site)
    assert len(urls) >= 3, urls
    problems = check_pages(page, site, urls, size == "phone")
    assert not problems, f"{len(problems)} of {len(urls)} pages:\n" + report(f"sweep-{browser_name}-{persona}-{size}", problems)


# ====================================================================== all 6 colour schemes, light and dark: layout and contrast
def axe_contrast(page):
    from axe_playwright_python.sync_playwright import Axe
    res = Axe().run(page, options={"runOnly": {"type": "rule", "values": ["color-contrast", "link-in-text-block"]}})
    return [f"{x['id']} ({len(x['nodes'])}): {x['nodes'][0]['target'] if x['nodes'] else ''}" for x in res.response.get("violations", []) if x.get("impact") in ("serious", "critical")]


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("scheme", list(themes.NAMES))
def test_every_colour_scheme_keeps_layout_and_contrast(site, new_context, browser_name, scheme, mode):
    """The portal's scheme with the device in light or dark mode (everyone's own choice left on 'portal' and 'auto')."""
    site.setting("ui_theme", scheme)
    site.con.execute("UPDATE users SET prefs = NULL"); site.con.commit()
    problems = {}
    for persona in PERSONAS:
        ctx = new_context(viewport=VIEWPORTS["laptop"], color_scheme=mode); page = ctx.new_page(); page.set_default_timeout(20000)
        open_as(persona, site, page)
        for u in matrix_pages(persona, site):
            page.goto(site.url(u), wait_until="load")
            r = page.evaluate(PROBE, False); bad = {}
            if r["over"] > 0: bad["sideways"] = r["over"]
            for k in ("offscreen", "overlap", "clipped"):
                if r[k]: bad[k] = r[k]
            c = axe_contrast(page)
            if c: bad["contrast"] = c
            if bad: problems[f"{persona} {u}"] = bad
        ctx.close()
    assert not problems, f"{len(problems)} pages:\n" + report(f"schemes-{browser_name}-{scheme}-{mode}", problems)


# ====================================================================== keyboard only: focus is never lost or invisible
FLOWS = {"anon": ["/login", "/forgot"], "student": ["/student", "/tests", "/student/flashcards", "/timetable"],
         "parent": ["/parent", "/parent/set-test", "/parent/marking", "/parent/content"], "admin": ["/admin/users", "/parent/backups", "/admin/errors"]}
FOCUS = r"""() => { const e = document.activeElement; if (!e || e === document.body || e === document.documentElement) return {lost: true};
  const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
  const ring = (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 1) || (cs.boxShadow && cs.boxShadow !== 'none');
  const inview = r.bottom > 0 && r.top < window.innerHeight && r.right > 0 && r.left < window.innerWidth && r.width > 0 && r.height > 0;
  return {lost: false, ring: ring, inview: inview, name: ((e.innerText || e.value || e.getAttribute('aria-label') || e.name || e.tagName) + '').trim().slice(0, 30)}; }"""


@pytest.mark.parametrize("persona", list(FLOWS))
def test_keyboard_focus_is_never_lost_or_invisible(site, new_context, browser_name, persona):
    page = new_context(viewport=VIEWPORTS["laptop"]).new_page(); page.set_default_timeout(20000)
    open_as(persona, site, page)
    problems = {}
    for u in FLOWS[persona]:
        page.goto(site.url(u), wait_until="load"); page.locator("body").click(position={"x": 1, "y": 1})
        bad = []
        for i in range(40):
            page.keyboard.press("Tab"); f = page.evaluate(FOCUS)
            if f["lost"]:
                if i < 3: bad.append(f"focus lost after {i + 1} Tab")
                break
            if not f["ring"]: bad.append(f"no visible focus on '{f['name']}'")
            if not f["inview"]: bad.append(f"focused '{f['name']}' is off-screen")
        if bad: problems[u] = sorted(set(bad))[:8]
    assert not problems, report(f"focus-{browser_name}-{persona}", problems)


# ====================================================================== visual differences against approved baselines
SHOTS = {"anon": ["/login"], "student": ["/student", "/tests", "/student/progress"], "parent": ["/parent", "/parent/progress", "/parent/set-test"],
         "admin": ["/admin", "/admin/users"]}


def differ(a, b):
    from PIL import Image, ImageChops
    x, y = Image.open(io.BytesIO(a)).convert("RGB"), Image.open(io.BytesIO(b)).convert("RGB")
    if x.size != y.size: return 1.0
    d = ImageChops.difference(x, y).convert("L").point(lambda v: 255 if v > 24 else 0)
    return sum(1 for v in d.getdata() if v) / (x.size[0] * x.size[1])


@pytest.mark.parametrize("size", list(VIEWPORTS))
@pytest.mark.parametrize("persona", list(SHOTS))
def test_pages_look_as_approved(site, new_context, browser_name, persona, size):
    page = new_context(viewport=VIEWPORTS[size], color_scheme="light").new_page(); page.set_default_timeout(20000)
    open_as(persona, site, page)
    base_dir, cand_dir = os.path.join(RESULTS, "baselines"), os.path.join(RESULTS, "candidates")
    os.makedirs(cand_dir, exist_ok=True); changed = {}
    for u in SHOTS[persona]:
        page.goto(site.url(u), wait_until="load")
        try: page.wait_for_load_state("networkidle", timeout=5000)
        except Exception: pass
        shot = page.screenshot(full_page=False, animations="disabled", mask=[page.locator("time, .when, .clock, .clocks, [data-clock], .ids, code")])
        name = f"{browser_name}-{persona}-{size}-{u.strip('/').replace('/', '_') or 'home'}.png"
        open(os.path.join(cand_dir, name), "wb").write(shot)
        approved = os.path.join(base_dir, name)
        if os.path.exists(approved):
            ratio = differ(open(approved, "rb").read(), shot)
            if ratio > 0.02: changed[u] = f"{ratio:.1%} of the page differs from {name}"
    assert not changed, report(f"visual-{browser_name}-{persona}-{size}", changed)


# ====================================================================== exports: dates in ISO form (pages show UK dates: see the sweep)
ISO_OK = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?$")
NOT_ISO = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{4}\b")


def cells(body):
    """Every cell of a CSV, or of every sheet in an Excel file (dates as Excel writes them, or as text)."""
    import csv, datetime, openpyxl, zipfile
    if body[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(body))
        if "xl/workbook.xml" in z.namelist():
            wb = openpyxl.load_workbook(io.BytesIO(body), read_only=True)
            for ws in wb.worksheets:
                for row in ws.iter_rows(values_only=True):
                    for v in row:
                        if isinstance(v, (datetime.date, datetime.datetime)): yield "DATE"
                        elif v is not None: yield str(v)
        else:
            for n in z.namelist():
                if n.endswith(".csv"): yield from cells(z.read(n))
                elif n.endswith(".jsonl"):                                       # the audit log's own files: one entry a line
                    for line in z.read(n).decode("utf-8", "ignore").splitlines():
                        if line.strip(): yield from (str(v) for v in json.loads(line).values() if v not in (None, ""))
        return
    for row in csv.reader(io.StringIO(body.decode("utf-8-sig", "ignore"))):
        yield from row


def test_exports_use_iso_dates(site, new_context):
    admin = new_context(viewport=VIEWPORTS["laptop"]).new_page(); open_as("admin", site, admin)
    parent = new_context(viewport=VIEWPORTS["laptop"]).new_page(); sign_in(parent, site, "parent")
    tt = site.one("SELECT id FROM timetables ORDER BY id LIMIT 1")
    urls = [(admin, "/parent/audit/download"), (admin, "/parent/audit/download?format=csv"), (admin, "/admin/errors/download"), (parent, f"/parent/attempt/{site.ids['evaluated']}/download"),
            (parent, "/parent/content/download-all")] + ([(parent, f"/parent/timetables/{tt}/excel")] if tt else [])
    bad, seen = {}, {}
    for page, u in urls:
        r = page.request.get(site.url(u)); assert r.status == 200, (u, r.status)
        all_ = list(cells(r.body())); seen[u] = sum(1 for c in all_ if c == "DATE" or ISO_OK.match(c.strip()) or re.match(r"^\d{4}-\d{2}-\d{2}[ T]", c.strip()))
        wrong = sorted({c for c in all_ if NOT_ISO.search(c)})[:5]
        if wrong: bad[u] = wrong
    assert seen["/parent/audit/download"] > 0 and seen["/parent/audit/download?format=csv"] > 0, seen                              # the check sees dates at all
    assert not bad, report("exports", bad)
