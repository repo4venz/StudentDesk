"""Real-browser checks with Playwright, at 1440x900 (laptop) and 390x844 (phone).
Run: pytest -m browser --browser chromium --browser firefox   (needs: pip install pytest-playwright; python -m playwright install chromium firefox)"""
import re, threading, datetime, contextlib
import pytest

pytestmark = [pytest.mark.browser]
VIEWPORTS = [(1440, 900), (390, 844)]
PAGES = {"student": ["/student", "/tests", "/student/progress", "/timetable", "/student/flashcards", "/account", "/notifications", "/help", "/go"],
         "parent": ["/parent", "/parent/progress", "/parent/time", "/parent/marking", "/parent/results", "/parent/assignments", "/parent/set-test", "/parent/timers", "/parent/content", "/parent/content/questions", "/parent/content/questions?kind=Homework&pics=with", "/account"],
         "admin": ["/admin", "/admin/general", "/admin/users", "/admin/errors", "/parent/audit", "/parent/settings", "/admin/offsite", "/admin/health"]}


def browsers(config):
    return config.getoption("--browser") or ["chromium"]


@contextlib.contextmanager
def live(portal):
    from werkzeug.serving import make_server
    import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
    import tests.run_all as R
    port = R.free_port(); srv = make_server("127.0.0.1", port, portal.app, threaded=True); th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    try: yield f"http://127.0.0.1:{port}"
    finally: srv.shutdown()


def sign_in(page, base, user, pw):
    page.goto(base + "/login")
    page.wait_for_load_state("networkidle")     # the sign-in page's own icons too: submitting while Firefox still fetches them cancels them (NS_BINDING_ABORTED, seen under load in the 37.1 run; V37-09 follow-up)
    page.fill("input[name=username]", user); page.fill("input[name=password]", pw)
    with page.expect_navigation(wait_until="load"): page.click("form button")     # wait for the sign-in to land, so the next goto doesn't abort it (seen as a failed request)
    page.wait_for_load_state("networkidle")     # Firefox fetches the page icons after "load": let them finish too (V37-09)


PROBE = """() => {
  const out = {over: document.documentElement.scrollWidth - window.innerWidth, smallInputs: [], smallTargets: [], numsNotTabular: 0, badHeadings: []};
  const vis = e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && !e.closest('[hidden], .sr-only, details:not([open]) > :not(summary)'); };
  if (window.innerWidth < 500) {
    document.querySelectorAll('main input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=file]), main select, main textarea').forEach(e => { if (vis(e) && parseFloat(getComputedStyle(e).fontSize) < 16) out.smallInputs.push(e.name || e.tagName); });
    document.querySelectorAll('main .btn, header.top .nav a, nav.subnav a, .adminnav a').forEach(e => { if (vis(e) && e.getBoundingClientRect().height < 43.5) out.smallTargets.push((e.textContent || '').trim().slice(0, 20)); });
  }
  document.querySelectorAll('td.num').forEach(e => { if (vis(e) && !getComputedStyle(e).fontVariantNumeric.includes('tabular-nums')) out.numsNotTabular++; });
  document.querySelectorAll('main h1, main h2, main h3').forEach(e => { const t = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
    if (t.length > 3 && (t === t.toUpperCase() && /[A-Z]{4}/.test(t) || /[^.]\\.$/.test(t))) out.badHeadings.push(t.slice(0, 40)); });
  out.smallInputs = out.smallInputs.slice(0, 5); out.smallTargets = out.smallTargets.slice(0, 5); return out; }"""


def test_pages_render_cleanly_for_every_role(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    creds = {"student": ("student", "Maple-Tree-9"), "parent": ("parent", "Kettle-Blue-42"), "admin": ("admin", "Castle-Key-2026")}
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = getattr(p, name).launch()
            for role, pages in PAGES.items():
                for w, h in VIEWPORTS:
                    pg = b.new_page(viewport={"width": w, "height": h}); errs, bad = [], []
                    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None); pg.on("pageerror", lambda e: errs.append(str(e)))
                    pg.on("response", lambda r: bad.append((r.status, r.url)) if r.status >= 500 else None); pg.on("requestfailed", lambda r: bad.append(("failed", r.url, r.failure)))
                    sign_in(pg, base, *creds[role])
                    extra = [f"/attempt/{portal.ids['in_progress']}"] if role == "student" else ([f"/parent/content/questions/{portal.one('SELECT id FROM questions ORDER BY id LIMIT 1')[0]}/edit"] if role == "parent" else [])
                    for u in pages + extra:
                        pg.goto(base + u, wait_until="load"); pg.wait_for_load_state("networkidle"); r = pg.evaluate(PROBE)   # every request, icons included, must finish before the next page (V37-09)
                        for k in ("smallInputs", "smallTargets", "badHeadings"):
                            if r[k]: problems.append((name, role, w, u, k, r[k]))
                        if r["over"] > 0: problems.append((name, role, w, u, "overflow", r["over"]))
                        if r["numsNotTabular"]: problems.append((name, role, w, u, "numbers", r["numsNotTabular"]))
                    if errs: problems.append((name, role, w, "console", errs[:3]))
                    if bad: problems.append((name, role, w, "network", bad[:3]))
                    pg.close()
            b.close()
    assert not problems, problems[:12]


def test_time_bar_and_button_row(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    tid = portal.ids["in_progress"]
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = getattr(p, name).launch()
            for w, h in VIEWPORTS:
                pg = b.new_page(viewport={"width": w, "height": h}); sign_in(pg, base, "student", "Maple-Tree-9"); pg.goto(f"{base}/attempt/{tid}"); pg.wait_for_timeout(300)
                geo = "() => { const h = document.querySelector('header.top').getBoundingClientRect(), d = document.getElementById('hud').getBoundingClientRect(); return [h.bottom, d.top, d.bottom, document.getElementById('hud').classList.contains('compact')]; }"
                top = pg.evaluate(geo); pg.mouse.wheel(0, 2000); pg.wait_for_timeout(500); mid = pg.evaluate(geo)
                pg.evaluate("() => window.scrollTo(0, 0)"); pg.wait_for_timeout(500); back = pg.evaluate(geo)
                assert top[1] >= top[0] - 1 and not top[3], (name, w, top)                       # full, below the header
                assert abs(mid[1] - mid[0]) <= 1 and mid[3] and mid[2] - mid[1] < 60, (name, w, mid)  # pinned under the header, slim
                assert not back[3], (name, w, back)                                                # full again at the top
                pg.evaluate("() => window.scrollTo(0, document.body.scrollHeight)"); pg.wait_for_timeout(200)
                boxes = pg.evaluate("() => [...document.querySelectorAll('.paper-foot .btn, .paper-foot select')].map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.height)]; })")
                if w >= 1000: assert len({t for t, _ in boxes}) == 1 and len({hh for _, hh in boxes}) == 1, boxes      # one row, one height
                pg.close()
            b.close()


def test_colour_scheme_persists_and_drilldown_works(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = getattr(p, name).launch(); pg = b.new_page(viewport={"width": 1440, "height": 900}); sign_in(pg, base, "parent", "Kettle-Blue-42")
            for scheme, mode, look in (("warm-slate", "dark", "slate-night"), ("royal-indigo", "light", "royal-indigo"), ("dark-study", "light", "study-light")):
                pg.goto(base + "/account"); pg.select_option("select[name=scheme]", scheme); pg.select_option("select[name=theme]", mode)
                with pg.expect_navigation(): pg.click("form:has(select[name=scheme]) button.btn")
                pg.reload(); assert pg.evaluate("() => document.documentElement.dataset.theme") == look
                pg.goto(base + "/parent/progress"); assert pg.evaluate("() => document.documentElement.dataset.theme") == look
            pg.goto(base + f"/parent/time?student={portal.ids['student']}"); pg.focus("details.trow > summary"); pg.keyboard.press("Enter"); pg.wait_for_timeout(150)
            assert pg.evaluate("() => document.querySelector('details.trow').open")
            pg.click("details.trow .tsec details > summary"); pg.wait_for_timeout(150)
            assert pg.evaluate("() => document.querySelectorAll('details.trow .tsec details[open] tbody tr').length") >= 1
            b.close()
