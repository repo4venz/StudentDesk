"""38.0: fixes for the defects the 37.x testing reported for 38.0 (V38_GAP_ANALYSIS.md B19 to B27, K12).
The fuzz and risky-branch tests that found most of them (tests/test_fuzz_*.py, tests/test_p6_risky_branches.py) check the rest."""
import os
import re

import pytest

from studyportal import audit, v36 as V
from tests.conftest import PW, text

NEW_PW = "Lantern-Field-2026x"


def uid(p, username): return p.one("SELECT id FROM users WHERE username = ?", (username,))[0]


def pw_hash(p, username): return p.one("SELECT pw_hash FROM users WHERE username = ?", (username,))[0]


def token_status(p, me, purpose): return p.one("SELECT status, consumed_at FROM one_time_tokens WHERE user_id = ? AND purpose = ? ORDER BY id DESC LIMIT 1", (me, purpose))


def audit_actions(p): return [e.get("action") for e in audit.AuditLog(os.path.join(p.dir, "logs")).read(limit=2000)]


def main_text(r):
    body = text(r)
    return " ".join(re.sub(r"<[^>]+>", " ", body.split("<main", 1)[-1].split("</main>", 1)[0]).split())


def block(p, me): p.con.execute("UPDATE users SET blocked = 1, blocked_reason = 'test' WHERE id = ?", (me,)); p.con.commit()


# ------------------------------------------------------------------------------------------------ B26 (SD-032): the account is checked before the code
def test_b26_reset_link_for_a_blocked_account_keeps_the_code_and_audits_the_reason(portal):
    p = portal; me = uid(p, "student"); before = pw_hash(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset"); block(p, me)
    c = p.client()
    r = c.get(f"/reset/{link}")
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r) and 'name="new"' not in text(r)     # no form
    r = c.post(f"/reset/{link}", {"csrf": c.csrf("/login"), "new": NEW_PW, "confirm": NEW_PW, "code": code})
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r) and "None" not in main_text(r)
    assert pw_hash(p, "student") == before
    assert token_status(p, me, "password_reset")["consumed_at"] is None            # the code wasn't used up: unblocked, the same email still works
    acts = audit_actions(p)
    assert "Password-reset link refused: account switched off or blocked" in acts and "Wrong password-reset code" not in acts
    p.con.execute("UPDATE users SET blocked = 0 WHERE id = ?", (me,)); p.con.commit()
    r = c.post(f"/reset/{link}", {"csrf": c.csrf(f"/reset/{link}"), "new": NEW_PW, "confirm": NEW_PW, "code": code})
    assert "Password changed" in text(r) and pw_hash(p, "student") != before


def test_b26_reset_link_for_a_switched_off_account_is_refused_the_same_way(portal):
    p = portal; me = uid(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset")
    p.con.execute("UPDATE users SET active = 0 WHERE id = ?", (me,)); p.con.commit()
    r = p.client().get(f"/reset/{link}")
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r)


def test_b26_activation_link_for_an_account_blocked_meanwhile_says_why(portal):
    """The same pattern on /activate/<token>: the right code used to be used up, the page said 'None' and the audit log said 'Wrong activation code'."""
    p = portal; me = uid(p, "student")
    p.con.execute("UPDATE users SET pending_activation = 1 WHERE id = ?", (me,))
    link, code = V.issue_token(p.con, p.dir, me, "account_activation"); block(p, me)
    c = p.client()
    r = c.post(f"/activate/{link}", {"csrf": c.csrf("/login"), "code": code})
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r) and "None" not in main_text(r)
    assert p.one("SELECT pending_activation FROM users WHERE id = ?", (me,))[0] == 1
    assert token_status(p, me, "account_activation")["consumed_at"] is None
    acts = audit_actions(p)
    assert "Activation link refused: account switched off or blocked" in acts and "Wrong activation code" not in acts


def test_b26_activation_blocked_between_the_code_and_the_new_password_saves_nothing(portal):
    p = portal; me = uid(p, "student"); before = pw_hash(p, "student")
    p.con.execute("UPDATE users SET pending_activation = 1 WHERE id = ?", (me,))
    link, code = V.issue_token(p.con, p.dir, me, "account_activation"); p.con.commit()
    c = p.client()
    r = c.post(f"/activate/{link}", {"csrf": c.csrf(f"/activate/{link}"), "code": code})
    assert "new password" in text(r).lower()
    block(p, me)
    r = c.post(f"/activate/{link}", {"csrf": c.csrf("/login"), "act": "password", "new": NEW_PW, "confirm": NEW_PW})
    assert r.status_code == 403 and "This account can't be used right now" in main_text(r)
    assert pw_hash(p, "student") == before


def test_b26_activation_still_works_for_an_account_in_good_standing(portal):
    p = portal; me = uid(p, "student")
    p.con.execute("UPDATE users SET pending_activation = 1 WHERE id = ?", (me,))
    link, code = V.issue_token(p.con, p.dir, me, "account_activation"); p.con.commit()
    c = p.client()
    r = c.post(f"/activate/{link}", {"csrf": c.csrf(f"/activate/{link}"), "code": code})
    assert "new password" in text(r).lower()
    r = c.post(f"/activate/{link}", {"csrf": c.csrf("/login"), "act": "password", "new": NEW_PW, "confirm": NEW_PW})
    assert "You're all set" in text(r)
    assert p.client().login("student", NEW_PW).request.path.startswith("/student")


# ------------------------------------------------------------------------------------------------ B27 (SD-033): removing the newest audit lines is found
def chain(tmp_path, n=4):
    log = audit.AuditLog(str(tmp_path / "logs"))
    for i in range(n): log.write(category="auth", action=f"Event {i}", user="dad", detail=f"detail {i}")
    fp = log.files()[-1]
    return log, fp, open(fp, encoding="utf-8").read().splitlines()


def test_b27_removing_one_or_more_newest_lines_says_how_many(tmp_path):
    log, fp, lines = chain(tmp_path)
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:3]) + "\n")
    ok, n, why = log.verify()
    assert not ok and n == 3 and "the newest line was removed" in why
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:1]) + "\n")
    ok, n, why = log.verify()
    assert not ok and "the newest 3 lines were removed" in why


def test_b27_replacing_the_newest_line_with_a_valid_one_is_found(tmp_path):
    log, fp, lines = chain(tmp_path)
    import json
    e = json.loads(lines[-1]); e["detail"] = "nothing to see"; e["hash"] = audit.AuditLog.digest(e["prev"], e)   # a re-hashed forgery of the last line
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:-1] + [json.dumps(e)]) + "\n")
    ok, _n, why = log.verify()
    assert not ok and "was replaced" in why


def test_b27_an_intact_log_and_one_still_being_written_pass(tmp_path):
    log, fp, lines = chain(tmp_path)
    assert log.verify() == (True, 4, "")
    import json
    head = json.load(open(log.head_file))
    log.write(category="auth", action="Written while checking", user="dad")
    json.dump(head, open(log.head_file, "w"))             # as if verify() had read the head just before this line was written
    assert log.verify()[0]


def test_b27_pruning_old_days_and_a_log_without_a_saved_head_still_pass(tmp_path):
    import datetime
    log, fp, lines = chain(tmp_path, 3)
    os.rename(fp, os.path.join(log.folder, "audit-2000-01-01.jsonl"))                  # those three lines become an old day...
    for i in range(2): log.write(category="auth", action=f"Today {i}", user="dad")      # ...and the chain carries on in today's file
    assert len(log.files()) == 2 and log.verify() == (True, 5, "")
    log.prune(30)                                                                       # removes only the old day
    assert len(log.files()) == 1 and log.verify() == (True, 2, "")
    log2, fp2, _ = chain(tmp_path / "second")
    os.remove(log2.head_file)                                                           # a log from before the head was kept
    assert log2.verify()[0]


def test_b27_the_audit_page_and_audit_zip_report_removed_lines(portal):
    p = portal; c = p.client("admin")
    lg = audit.AuditLog(os.path.join(p.dir, "logs"))
    assert "no edits or deletions found" in text(c.get("/parent/audit?verify=1"))
    lg.write(category="auth", action="Something to remove", user="dad")
    fp = lg.files()[-1]; lines = open(fp, encoding="utf-8").read().splitlines()
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:-1]) + "\n")
    import io, zipfile
    z = zipfile.ZipFile(io.BytesIO(lg.zip_bytes()))
    assert "PROBLEM: the newest line was removed" in z.read("INTEGRITY.txt").decode()
    page = text(c.get("/parent/audit?verify=1"))                                         # every page view writes a new line, and the check still finds the gap
    assert "lines were removed" in page or "line was removed" in page or "is missing" in page, page[page.find("Checked"):][:300]


# ------------------------------------------------------------------------------------------------ B22 (SD-028): digits from other scripts in typed values
ARABIC = "٢٠٢٦-١٢-٢٠"          # 2026-12-20 in Arabic-Indic digits
WIDE = "１２:３０"               # 12:30 in full-width digits


def test_b22_set_a_test_ignores_a_due_date_or_opening_time_in_other_digits(portal):
    p = portal; c = p.client("parent"); sid = p.ids["student"]
    tid = p.one("SELECT tp.id FROM topics tp JOIN subjects s ON s.id = tp.subject_id WHERE s.name = 'Biology' AND tp.name LIKE '1.%'")[0]
    c.post("/parent/set-test", {"csrf": c.csrf("/parent/set-test"), "student": sid, "what": f"t:{tid}", "kind": "quiz", "due": ARABIC, "open_date": ARABIC, "open_time": WIDE})
    a = p.one("SELECT due_date, available_from FROM assignments WHERE student_id = ? ORDER BY id DESC LIMIT 1", (sid,))
    assert a["due_date"] is None and a["available_from"] is None          # never stored as text that isn't a date


def test_b22_ids_ports_and_targets_take_ascii_digits_only():
    from studyportal import ids, otp
    assert ids.PATTERN.match("TST-20261216-ABCD") and not ids.PATTERN.match("TST-٢٠٢٦١٢١٦-ABCD")
    for ch, good, bad in (("telegram", "123456789", "١٢٣٤٥٦٧٨٩"), ("sms", "+447700900123", "+٤٤٧٧٠٠٩٠٠١٢٣")):
        assert otp.valid_target(ch, good) and not otp.valid_target(ch, bad)


def test_b22_progress_date_filter_ignores_other_digits(portal):
    from studyportal import progress_view
    p = portal
    plain = progress_view.analytics(p.con, p.ids["student"], None, None, "", "")
    assert progress_view.analytics(p.con, p.ids["student"], None, None, ARABIC, ARABIC) == plain     # the filter is ignored, as for any text that isn't a date


# ------------------------------------------------------------------------------------------------ B25 (SD-031): control characters in timetable downloads
def test_b25_timetable_downloads_survive_control_characters():
    import io
    from openpyxl import load_workbook
    from studyportal import timetable as T
    blocks = [{"day": 0, "start": "16:30", "end": "17:30", "activity": "Maths\x07 revision\x0bpart two", "category": "study"},
              {"day": 5, "start": "10:00", "end": "11:00", "activity": "Swim\x00ming ￾", "category": "activity"}]
    for make in (T.to_excel, T.to_excel_grid):
        wb = load_workbook(io.BytesIO(make("Week\x1b plan", blocks)))
        cells = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
        assert any("Maths revision\npart two" in v for v in cells), make.__name__
        assert any("Swimming " in v for v in cells), make.__name__
        assert not any(ch in v for v in cells for ch in "\x07\x00\x1b￾"), make.__name__


def test_b25_an_excel_file_that_cant_be_made_never_stops_a_hand_in(portal, clients, monkeypatch):
    """If the attachment can't be built for any reason, the work is still handed in, the parent still gets the email (saying where to
    download the file instead) and Admin > Problems records why."""
    from studyportal import excel_io, mailer, problems
    from tests.conftest import csrf_of
    p, tid = portal, portal.ids["in_progress"]
    for k, v in {"email_attach": "1", "parent_email": "dad@example.com", "smtp_host": "smtp.example.com", "smtp_user": "u", "smtp_password": "p",
                 "smtp_from": "portal@example.com"}.items():
        p.con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
    p.con.commit()
    def boom(*a, **k): raise ValueError("cannot build the workbook")
    sent = []
    monkeypatch.setattr(excel_io, "export_attempts", boom)
    monkeypatch.setattr(mailer, "send_in_background", lambda s, to, subject, body, att=(), done=None: sent.append((to, body, list(att))))
    s = clients["student"]; s.get(f"/attempt/{tid}")
    r = s.post(f"/attempt/{tid}/save", {"csrf": csrf_of(s, f"/attempt/{tid}"), "action": "submit"})
    assert r.status_code == 200 and "Your answers have been sent for marking" in text(r)
    assert p.one("SELECT status FROM attempts WHERE id = ?", (tid,))[0] == "submitted"
    assert len(sent) == 1 and sent[0][2] == []
    assert "couldn't be attached this time: download it from the portal" in sent[0][1] and "The attached Excel file" not in sent[0][1]
    from studyportal import config
    logged = [e for e in problems.entries(config.paths(p.dir)["data"]) if e.get("title") == "The Excel file for an emailed hand-in couldn't be made"]
    assert logged and "cannot build the workbook" in logged[0].get("technical", "") and logged[0].get("area") == "EXCEL"
