"""Cross-browser check: renders key pages for each role in every installed browser engine and device profile, and reports
pages that fail, script errors, sideways scrolling, form fields too small for iPhones (which zoom in) and a menu that won't open.
Chromium covers Chrome and Edge; Firefox (Gecko) and WebKit (Safari, and every browser on iPhone) are used when installed."""
import threading
DEVICES = [("Windows laptop", None, {"viewport": {"width": 1366, "height": 768}}), ("Mac laptop", None, {"viewport": {"width": 1440, "height": 900}}),
           ("Android phone", "Pixel 7", {}), ("iPhone", "iPhone 14", {})]
PAGES = {"student": ["/student", "/tests", "/timetable", "/student/progress", "/account", "/help"],
         "parent": ["/parent", "/parent/marking", "/parent/students", "/parent/timers", "/parent/results", "/parent/students", "/parent/set-test", "/parent/surprise", "/tests", "/timetable", "/parent/timetables", "/parent/years", "/parent/content", "/help"],
         "admin": ["/admin", "/admin/users", "/admin/time", "/parent/settings", "/parent/network", "/parent/firewall", "/parent/audit", "/admin/offsite", "/help"]}

def run(app, logins, port=5199):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "Playwright isn't installed, so the browser check was skipped."
    from werkzeug.serving import make_server
    import logging; logging.getLogger("werkzeug").setLevel(logging.ERROR)
    srv = make_server("127.0.0.1", port, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"; results = []
    try:
        with sync_playwright() as p:
            for engine in ("chromium", "firefox", "webkit"):
                try: br = getattr(p, engine).launch()
                except Exception: continue
                for dev_name, descriptor, extra in DEVICES:
                    opts = dict(p.devices[descriptor]) if descriptor else {}
                    if engine == "firefox": opts.pop("is_mobile", None)
                    opts.update(extra)
                    for role, (user, pw) in logins.items():
                        ctx = br.new_context(**opts); page = ctx.new_page(); errors = []
                        page.on("pageerror", lambda e, errors=errors: errors.append(str(e)[:120]))
                        page.goto(base + "/login"); page.fill("input[name=username]", user); page.fill("input[name=password]", pw); page.click("button.btn"); page.wait_for_load_state()
                        for path in PAGES[role]:
                            r = page.goto(base + path); page.wait_for_load_state()
                            m = page.evaluate("""() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth,
                                small: [...document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea')].filter(e => e.offsetParent && parseFloat(getComputedStyle(e).fontSize) < 16).length})""")
                            problems = []
                            if not r or r.status != 200: problems.append(f"status {r.status if r else '?'}")
                            if m["sw"] > m["cw"] + 1: problems.append(f"sideways scrolling ({m['sw']} > {m['cw']} px)")
                            if dev_name in ("Android phone", "iPhone") and m["small"]: problems.append(f"{m['small']} form field(s) under 16 px (iPhone zooms in)")
                            results.append((engine, dev_name, role, path, problems))
                        if dev_name in ("Android phone", "iPhone"):
                            page.goto(base + PAGES[role][0]); btn = page.query_selector("#menu-toggle, .menu-toggle, button[aria-controls=nav]")
                            ok = True
                            if btn and btn.is_visible():
                                btn.click(); page.wait_for_timeout(150); ok = page.is_visible("#nav a")
                            results.append((engine, dev_name, role, "(menu)", [] if ok else ["the menu didn't open"]))
                        if errors: results.append((engine, dev_name, role, "(scripts)", [f"script error: {e}" for e in errors[:3]]))
                        ctx.close()
                br.close()
    finally:
        srv.shutdown()
    return results, ""
