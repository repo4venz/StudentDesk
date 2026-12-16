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
