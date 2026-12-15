"""Six colour schemes in a real browser: every page each role reaches, at 1440x900 and 390x844, for sideways overflow, clipped words,
overlapping controls and text contrast (WCAG AA). Runs in Chromium, and in Firefox too when Playwright has it installed.
Run:  python tests/theme_check.py   (writes tests/theme-report.md)"""
import os, sys, json, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import tests.run_all as R
from studyportal import db, themes

def main():
    t0 = time.time(); app, D = R.new_portal("themes"); R.setup_portal(app); con = db.connect(os.path.join(D, "portal.db"))
    roles = [("student", R.PW_STUDENT), ("parent", R.PW_PARENT), ("admin", R.PW_ADMIN)]
    pages = {r: R.pages_for(app, r, pw, 7) for r, pw in roles}
    rows, fails = [], 0
    for th, mode in [(k, m) for k in themes.NAMES for m in ("light", "dark")]:
        look = themes.resolve(th, mode, None)[0]
        for r, _ in roles: con.execute("UPDATE users SET prefs = ? WHERE username = ?", (json.dumps({"scheme": th, "theme": mode, "read_aloud": "1"}), r))
        con.commit()
        users = [(r, pw, pages[r]) for r, pw in roles]
        sweep = R.ui_sweep(app, users) or {}; contrast = R.contrast_audit(app, users, mode) or {}
        over = {k: v for k, v in sweep.items() if v["over"] > 0}; clip = {k: v["clipped"] for k, v in sweep.items() if v["clipped"]}; lap = {k: v["overlap"] for k, v in sweep.items() if v["overlap"]}
        ok = not (over or clip or lap or contrast); fails += 0 if ok else 1
        rows.append(f"| {themes.NAMES[th]}, {mode} mode ({look}) | {sum(len(p) for p in pages.values()) * 2} | {'none' if not over else len(over)} | {'none' if not clip else len(clip)} | {'none' if not lap else len(lap)} | {'none' if not contrast else str(contrast)[:160]} | {'pass' if ok else 'FAIL'} |")
        print(th, mode, look, "pass" if ok else "FAIL", over or "", clip or "", lap or "", str(contrast)[:300] if contrast else "")
    rep = ["# Colour schemes in a real browser", "", f"Chromium; every page each role reaches from their menus ({', '.join(f'{r}: {len(p)}' for r, p in pages.items())}), at 1440x900 and 390x844; "
           "contrast measured for every piece of text and every box against its real background (WCAG AA).", "",
           "| Scheme and mode (look drawn) | Page views | Sideways overflow | Clipped words | Overlapping controls | Contrast problems | Result |", "|---|---|---|---|---|---|---|"] + rows + ["",
           f"**{len(rows) - fails} of {len(rows)} scheme and mode combinations pass** in {round(time.time() - t0)} seconds. Firefox: " + ("checked" if os.environ.get("THEME_FIREFOX") else "not installed in the test environment, so not run here."), ""]
    open(os.path.join(HERE, "theme-report.md"), "w").write("\n".join(rep)); print("\n".join(rep[-2:]))
    return 0 if not fails else 1

if __name__ == "__main__":
    guard = R.NoInternet()      # nothing may leave this laptop while it runs (V37-11)
    try: code = main()
    finally: guard.restore(); print("Refused while it ran (no internet): " + (", ".join(guard.tried) or "nothing tried to leave this laptop"))
    sys.exit(code)
