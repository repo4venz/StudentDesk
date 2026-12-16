"""38.0 R6 in real browsers (Chromium and Firefox; Edge uses Chromium's engine), at 1440x900 (laptop) and 390x844 (phone): Admin > Health's
"Data folder" line shows long Windows folder paths (which have no spaces to break at) without pushing the page sideways, for an admin and an auditor.
Run: pytest tests/test_browser_v38_r6.py --browser chromium --browser firefox"""
import json, os
import pytest
from tests.test_browser_ui import live, sign_in, browsers, VIEWPORTS
import tests.run_all as R

pytestmark = [pytest.mark.browser]

ROW = """() => { const li = [...document.querySelectorAll('ul.health li')].find(l => l.textContent.includes('Data folder'));
  if (!li) return null; const r = li.getBoundingClientRect(), a = li.querySelector('a.btn').getBoundingClientRect();
  return {text: li.textContent, right: r.right, btn: a.right, vw: innerWidth, over: document.documentElement.scrollWidth - innerWidth}; }"""


def test_health_data_folder_line_fits_every_screen(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    d = portal.app.config["PATHS"]["data"]
    far = os.path.join(d, "an-older-version", "Users", "someone.with.a.long.name", "AppData", "Local", "StudyDesk")
    json.dump({"from": far, "to": d, "at": "2026-12-16T09:30:00", "files": 41, "rows": 5120, "tables": 33, "source_db": None, "links_skipped": []},
              open(os.path.join(d, "migration.json"), "w", encoding="utf-8"))
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = p.__getattribute__(name).launch()
            for w, h in VIEWPORTS:
                for who, pw in (("admin", R.PW_ADMIN), ("auditor", "Audit-Pass-2026x")):
                    pg = b.new_page(viewport={"width": w, "height": h}); errors = []
                    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                    sign_in(pg, base, who, pw); pg.goto(f"{base}/admin/health", wait_until="load")
                    r = pg.evaluate(ROW)
                    if not r: problems.append((name, w, who, "no Data folder line")); pg.close(); continue
                    if "Moved here from" not in r["text"] or far not in r["text"]: problems.append((name, w, who, "the line doesn't say where the data came from", r["text"][:200]))
                    if r["over"] > 1 or r["right"] > r["vw"] + 0.5 or r["btn"] > r["vw"] + 0.5: problems.append((name, w, who, "the line pushes the page sideways", r))
                    if errors: problems.append((name, w, who, "console errors", errors))
                    pg.close()
            b.close()
    assert not problems, problems
