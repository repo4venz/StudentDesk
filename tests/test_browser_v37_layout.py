"""Version 37 layout in real browsers (Chromium and Firefox; Edge uses Chromium's engine), at 1440x900 (laptop) and 390x844 (phone):
the student's work list lines up, the flashcards link isn't clipped, the overview empty states are compact, Admin > Users doesn't scroll sideways,
"Waiting for evaluation" rows keep long titles apart from their buttons, and the question bank's row actions sit on one line.
Run: pytest tests/test_browser_v37_layout.py --browser chromium --browser firefox"""
import pytest
from tests.test_browser_ui import live, sign_in, browsers, VIEWPORTS
from tests.test_v37_ui import add_work

pytestmark = [pytest.mark.browser]
CREDS = {"student": ("student", "Maple-Tree-9"), "parent": ("parent", "Kettle-Blue-42"), "admin": ("admin", "Castle-Key-2026")}

WORKLIST = """() => {
  const ul = document.querySelector('ul.rows.worklist'); if (!ul) return null;
  const box = e => { if (!e) return null; const b = e.getBoundingClientRect(); return {l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width}; };
  return {over: document.documentElement.scrollWidth - innerWidth, rows: [...ul.children].map(li => ({li: box(li), title: box(li.querySelector('.wl-title')),
    due: box(li.querySelector('.wl-due')), dueText: li.querySelector('.wl-due').textContent.trim(), tag: box(li.querySelector('.wl-state .tag')), btn: box(li.querySelector('.wl-act .btn'))}))};
}"""

FLASH = """async () => {
  const a = [...document.querySelectorAll('a')].find(x => x.textContent.trim() === 'Flashcards from my mistakes'); if (!a) return null;
  a.scrollIntoView({block: 'end'}); await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const b = a.getBoundingClientRect(), hit = document.elementFromPoint(b.left + Math.min(8, b.width / 2), b.top + b.height / 2);
  let clipped = false;
  for (let e = a.parentElement; e && e !== document.body; e = e.parentElement) { const cs = getComputedStyle(e); if (cs.overflowY !== 'visible' || cs.overflowX !== 'visible') { const p = e.getBoundingClientRect(); if (b.bottom > p.bottom + 0.5 || b.right > p.right + 0.5) clipped = true; } }
  const empties = [...document.querySelectorAll('.today-card .empty')].map(e => e.getBoundingClientRect().height);
  const vh = document.documentElement.clientHeight;
  return {inView: b.top >= -0.5 && b.bottom <= vh + 0.5, hit: !!hit && (hit === a || a.contains(hit)), clipped, h: b.height, top: b.top, bottom: b.bottom, vh, empties};
}"""

USERS = """() => { const s = document.querySelector('.tscroll:has(> table.users)'), t = document.querySelector('table.users');
  return {side: s ? s.scrollWidth - s.clientWidth : null, over: document.documentElement.scrollWidth - innerWidth, rows: t ? t.querySelectorAll('tbody tr').length : 0}; }"""

EVAL = """() => { const out = []; document.querySelectorAll('ul.evallist > li').forEach(li => { const L = li.getBoundingClientRect(), t = li.querySelector('.ev-title').getBoundingClientRect(),
    m = li.querySelector('.ev-meta').getBoundingClientRect(), b = li.querySelector('.ev-meta .btn').getBoundingClientRect();
    out.push({inside: b.left >= L.left - 0.5 && b.right <= L.right + 0.5, apart: t.right <= m.left + 0.5 || t.bottom <= m.top + 0.5}); });
  return {rows: out, over: document.documentElement.scrollWidth - innerWidth}; }"""

QBANK = """() => { const rows = [...document.querySelectorAll('.rowacts')].slice(0, 12).map(g => { const tops = [...g.children].filter(c => !c.classList.contains('sep')).map(c => Math.round(c.getBoundingClientRect().top));
    return Math.max(...tops) - Math.min(...tops); });
  const ta = document.getElementById('claude-prompt'), cs = ta ? getComputedStyle(ta) : null, lb = ta ? ta.parentElement.getBoundingClientRect() : null, tb = ta ? ta.getBoundingClientRect() : null;
  return {spread: rows, weight: cs ? cs.fontWeight : null, fits: ta ? tb.right <= lb.right + 0.5 && tb.width > 200 : null, over: document.documentElement.scrollWidth - innerWidth}; }"""


def test_v37_layout_in_real_browsers(portal, clients, pytestconfig):
    from playwright.sync_api import sync_playwright
    add_work(portal, note="Read the chapter first, then answer every question in full sentences, showing your working", code="Homework with a deliberately long title that has to wrap onto another line")
    add_work(portal)                                                                     # no due date: its due cell is empty, the columns still line up
    tid = portal.ids["submitted"]
    portal.con.execute("UPDATE assessments SET title = ? WHERE id = (SELECT assessment_id FROM attempts WHERE id = ?)",
                       ("A very long homework title about photosynthesis, respiration and the carbon cycle in green plants", tid)); portal.con.commit()
    problems = []
    with live(portal) as base, sync_playwright() as p:
        for name in browsers(pytestconfig):
            b = getattr(p, name).launch()
            for w, h in VIEWPORTS:
                wide = w > 700
                pg = b.new_page(viewport={"width": w, "height": h}); sign_in(pg, base, *CREDS["student"]); pg.goto(base + "/student", wait_until="load")
                wl = pg.evaluate(WORKLIST)
                if not wl or len(wl["rows"]) < 4: problems.append((name, w, "worklist missing", wl))
                else:
                    rows = wl["rows"]; btns = [r["btn"]["r"] for r in rows if r["btn"]]
                    if wl["over"] > 0: problems.append((name, w, "page scrolls sideways", wl["over"]))
                    if btns and max(btns) - min(btns) > 1: problems.append((name, w, "Start buttons don't share a right edge", btns))
                    for r in rows:
                        for k in ("title", "due", "tag", "btn"):
                            if r[k] and (r[k]["l"] < r["li"]["l"] - 0.5 or r[k]["r"] > r["li"]["r"] + 0.5): problems.append((name, w, f"{k} outside its row", r))
                    if wide:
                        tags = [r["tag"]["l"] for r in rows]; dues = [r["due"]["l"] for r in rows]
                        if max(tags) - min(tags) > 1: problems.append((name, w, "status badges don't line up", tags))
                        if max(dues) - min(dues) > 1: problems.append((name, w, "due dates don't line up", dues))
                        for r in rows:
                            if r["dueText"] and r["title"]["r"] > r["due"]["l"] + 0.5: problems.append((name, w, "title runs into the due date", r))
                fl = pg.evaluate(FLASH)
                if not fl or not (fl["inView"] and fl["hit"] and not fl["clipped"] and fl["h"] >= 18): problems.append((name, w, "flashcards link clipped or covered", fl))
                elif wide and any(x > 80 for x in fl["empties"]): problems.append((name, w, "empty state too tall", fl["empties"]))
                pg.close()

                pg = b.new_page(viewport={"width": w, "height": h}); sign_in(pg, base, *CREDS["admin"]); pg.goto(base + "/admin/users", wait_until="load")
                u = pg.evaluate(USERS)
                if u["rows"] < 5 or u["side"] is None or u["side"] > 0 or u["over"] > 0: problems.append((name, w, "Admin > Users scrolls sideways", u))
                pg.close()

                pg = b.new_page(viewport={"width": w, "height": h}); sign_in(pg, base, *CREDS["parent"]); pg.goto(base + "/parent", wait_until="load")
                e = pg.evaluate(EVAL)
                if not e["rows"] or e["over"] > 0 or not all(x["inside"] and x["apart"] for x in e["rows"]): problems.append((name, w, "Waiting for evaluation rows overlap", e))
                pg.goto(base + "/parent/content", wait_until="load")
                q = pg.evaluate(QBANK)
                if not q["spread"] or q["over"] > 0 or q["weight"] not in ("400", "normal") or not q["fits"]: problems.append((name, w, "question bank", q))
                elif wide and max(q["spread"]) > 1: problems.append((name, w, "Open, Excel, Hide and Delete aren't on one line", q["spread"]))
                pg.close()
            b.close()
    assert not problems, problems[:10]
