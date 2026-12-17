"""Phase 6: tests for the risky branches that the quick suite never ran (coverage of 16 Dec 2026, test-results/p6/uncovered-targets.txt):
the firewall's decisions, single-use codes running out, password reset and set-password edge cases, the audit log's tamper detection,
the checks a backup must pass before a restore, malformed password hashes, code channels the admin switched off, and a parent signing
in from the internet when that's switched off."""
import io
import json
import os
import re
import sqlite3
import zipfile

import pytest

from studyportal import audit, backup, db, otp, passwords, routes_v37, security, v36 as V
from tests.conftest import PW, text
import tests.run_all as R

NEW_PW = "Lantern-Field-2026x"


def uid(p, username): return p.one("SELECT id FROM users WHERE username = ?", (username,))[0]


def pw_hash(p, username): return p.one("SELECT pw_hash FROM users WHERE username = ?", (username,))[0]


# ------------------------------------------------------------------------------------------------ the firewall (security.firewall_decision)
def rule(p, cidr, action, note="", expires=None):
    p.con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, expires_at, source) VALUES (?,?,?,?,?, 'admin')", (cidr, action, note, db.now(), expires))


def test_firewall_localhost_is_never_locked_out(portal):
    rule(portal, "127.0.0.0/8", "block", "by mistake")
    for mode in ("open", "home", "allowlist"):
        assert security.firewall_decision(portal.con, {"fw_mode": mode}, "127.0.0.1", "/") == (True, "localhost")


def test_firewall_off_lets_everyone_in_even_a_blocked_address(portal):
    rule(portal, "203.0.113.0/24", "block", "bad")
    assert security.firewall_decision(portal.con, {"fw_enabled": "0", "fw_mode": "allowlist"}, "203.0.113.7", "/") == (True, "firewall off")


def test_firewall_allow_list_wins_over_the_block_list(portal):
    rule(portal, "203.0.113.0/24", "block", "the whole range"); rule(portal, "203.0.113.7", "allow", "Gran's house")
    assert security.firewall_decision(portal.con, {"fw_mode": "allowlist"}, "203.0.113.7", "/") == (True, "allow list")
    ok, why = security.firewall_decision(portal.con, {"fw_mode": "open"}, "203.0.113.8", "/")
    assert not ok and "the whole range" in why


def test_firewall_an_expired_block_no_longer_applies(portal):
    rule(portal, "198.51.100.9", "block", "for an hour", expires="2000-01-01 00:00:00")
    assert security.firewall_decision(portal.con, {"fw_mode": "open"}, "198.51.100.9", "/") == (True, "ok")


# 38.0 (D38-9): the home range defaults to 192.168.0.0/16, so 10.1.2.3 is no longer home and home-only mode refuses it
@pytest.mark.parametrize("ip, mode, ok", [("192.168.4.20", "home", True), ("10.1.2.3", "home", False), ("203.0.113.7", "home", False),
                                          ("::ffff:192.168.1.5", "home", True), ("192.168.4.20", "allowlist", False), ("203.0.113.7", "open", True)])
def test_firewall_modes(portal, ip, mode, ok):
    assert security.firewall_decision(portal.con, {"fw_mode": mode}, ip, "/")[0] == ok


def test_a_second_ban_of_the_same_address_adds_nothing(portal):
    assert security.ban(portal.con, "203.0.113.50", 30, "trap path") is True
    assert security.ban(portal.con, "203.0.113.50", 30, "trap path again") is False
    assert portal.one("SELECT COUNT(*) FROM ip_rules WHERE cidr = '203.0.113.50'")[0] == 1


# ------------------------------------------------------------------------------------------------ single-use codes running out
def test_the_fifth_wrong_code_locks_the_link_and_then_even_the_right_code_fails(portal):
    p = portal; me = uid(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset")
    wrong = f"{(int(code) + 1) % 1000000:06d}"
    for n in range(1, V.MAX_TRIES):
        assert V.check_code(p.con, p.dir, V.find_token(p.con, p.dir, "password_reset", link=link), wrong) == (False, "wrong"), n
    assert V.check_code(p.con, p.dir, V.find_token(p.con, p.dir, "password_reset", link=link), wrong) == (False, "locked")
    row = V.find_token(p.con, p.dir, "password_reset", link=link)
    assert V.token_state(row) == "locked" and V.check_code(p.con, p.dir, row, code) == (False, "locked")


def reset_post(c, link, code, new=NEW_PW):
    # A locked or expired link's page has no form (and no form token), so take the token from the sign-in page: it is the same for the whole browser session.
    return c.post(f"/reset/{link}", {"csrf": c.csrf("/login"), "new": new, "confirm": new, "code": code})


def test_password_reset_wrong_codes_then_locked_never_change_the_password(portal):
    p = portal; me = uid(p, "student"); before = pw_hash(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset"); p.con.commit()
    c = p.client(); wrong = f"{(int(code) + 1) % 1000000:06d}"
    r = reset_post(c, link, wrong)
    assert "That code isn't right" in text(r) and "Your new password is saved" not in text(r)
    for _ in range(V.MAX_TRIES - 2): reset_post(c, link, wrong)
    r = reset_post(c, link, wrong)
    assert "Too many wrong codes" in text(r)
    r = reset_post(c, link, code)                                       # the right code, too late
    assert "Too many wrong codes" in text(r) and pw_hash(p, "student") == before
    assert p.one("SELECT COUNT(*) FROM one_time_tokens WHERE user_id = ? AND status = 'locked'", (me,))[0] == 1


def test_password_reset_with_an_expired_link_says_so(portal):
    p = portal; me = uid(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset")
    p.con.execute("UPDATE one_time_tokens SET expires_at = '2000-01-01 00:00:00' WHERE user_id = ?", (me,)); p.con.commit()
    r = reset_post(p.client(), link, code)
    assert "expired" in text(r) and pw_hash(p, "student") != passwords.generate_password_hash(NEW_PW, p.dir)


def test_password_reset_for_an_account_blocked_meanwhile_is_refused_with_a_reason(portal):     # SD-032, fixed in 38.0 (V38-B26)
    """The email went out while the account was fine; then the admin blocked it. The right code must not change the password (it doesn't),
    and the page must say why (today it says 'None', and the audit log calls it a wrong code with reason 'ok')."""
    p = portal; me = uid(p, "student"); before = pw_hash(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset")
    p.con.execute("UPDATE users SET blocked = 1, blocked_reason = 'test' WHERE id = ?", (me,)); p.con.commit()
    r = reset_post(p.client(), link, code)
    assert pw_hash(p, "student") == before
    body = text(r)
    main = re.sub(r"<[^>]+>", " ", body.split("<main", 1)[-1].split("</main>", 1)[0])
    assert "None" not in main and ("blocked" in main or "can't be used" in main), " ".join(main.split())[:300]


def test_password_reset_for_an_account_blocked_meanwhile_never_changes_the_password(portal):
    p = portal; me = uid(p, "student"); before = pw_hash(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_reset")
    p.con.execute("UPDATE users SET blocked = 1, blocked_reason = 'test' WHERE id = ?", (me,)); p.con.commit()
    reset_post(p.client(), link, code)
    assert pw_hash(p, "student") == before
    assert not p.client().login("student", NEW_PW).request.path.startswith("/student")


def activation_blocked_meanwhile(p):
    """An activation email went out while the account was fine; then the admin blocked it, and the person types the right code."""
    me = uid(p, "student")
    p.con.execute("UPDATE users SET pending_activation = 1, activated_at = NULL WHERE id = ?", (me,))
    link, code = V.issue_token(p.con, p.dir, me, "account_activation")
    p.con.execute("UPDATE users SET blocked = 1, blocked_reason = 'test' WHERE id = ?", (me,)); p.con.commit()
    c = p.client(); r = c.post(f"/activate/{link}", {"csrf": c.csrf("/login"), "code": code})
    return me, r


@pytest.mark.xfail(strict=True, reason="SD-040 (open for 38.0, with SD-032): a right activation code for an account blocked after the invite was sent shows 'None'")
def test_activation_for_an_account_blocked_meanwhile_is_refused_with_a_reason(portal):
    p = portal; me, r = activation_blocked_meanwhile(p)
    main = re.sub(r"<[^>]+>", " ", text(r).split("<main", 1)[-1].split("</main>", 1)[0])
    assert "None" not in main and ("blocked" in main or "can't be used" in main), " ".join(main.split())[:300]


def test_activation_for_an_account_blocked_meanwhile_never_activates_it(portal):
    p = portal; me, r = activation_blocked_meanwhile(p)
    assert tuple(p.one("SELECT pending_activation, activated_at FROM users WHERE id = ?", (me,))) == (1, None)
    assert "new password" not in text(r).lower()


def test_set_password_link_used_up_by_another_browser_at_the_same_moment(portal, monkeypatch):
    """Two browsers finish the same set-password link at once: the one that loses the race is told the link was used, and its password isn't saved."""
    p = portal; me = uid(p, "student"); before = pw_hash(p, "student")
    link, code = V.issue_token(p.con, p.dir, me, "password_set"); p.con.commit()
    c = p.client()
    r = c.post(f"/set-password/{link}", {"csrf": c.csrf(f"/set-password/{link}"), "code": code})
    assert "new password" in text(r).lower()
    monkeypatch.setattr(routes_v37, "use_up", lambda con, row_id: False)
    r = c.post(f"/set-password/{link}", {"csrf": c.csrf(f"/set-password/{link}"), "act": "password", "new": NEW_PW, "confirm": NEW_PW})
    assert "already been used" in text(r) and pw_hash(p, "student") == before


# ------------------------------------------------------------------------------------------------ the audit log notices tampering
def three_entries(tmp_path):
    log = audit.AuditLog(str(tmp_path / "logs"))
    for i in range(3): log.write(category="auth", action=f"Event {i}", user="dad", detail=f"detail {i}")
    fp = log.files()[-1]
    return log, fp, open(fp, encoding="utf-8").read().splitlines()


def test_audit_log_an_untouched_log_verifies(tmp_path):
    log, _, lines = three_entries(tmp_path)
    assert log.verify() == (True, 3, "")


def test_audit_log_an_edited_line_is_found(tmp_path):
    log, fp, lines = three_entries(tmp_path)
    e = json.loads(lines[1]); e["detail"] = "nothing happened"; lines[1] = json.dumps(e, ensure_ascii=False)
    open(fp, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    ok, n, why = log.verify()
    assert not ok and "line 2 was edited" in why


def test_audit_log_a_removed_line_in_the_middle_is_found(tmp_path):
    log, fp, lines = three_entries(tmp_path)
    open(fp, "w", encoding="utf-8").write("\n".join([lines[0], lines[2]]) + "\n")
    ok, n, why = log.verify()
    assert not ok and "removed or changed" in why


def test_audit_log_a_line_that_isnt_json_is_found(tmp_path):
    log, fp, lines = three_entries(tmp_path)
    open(fp, "w", encoding="utf-8").write("\n".join([lines[0], "not json", lines[2]]) + "\n")
    ok, n, why = log.verify()
    assert not ok and "line 2 is not valid" in why


def test_audit_log_removing_the_newest_lines_is_found(tmp_path):         # SD-033, fixed in 38.0 (V38-B27)
    """audit.py promises that 'any edited or deleted line breaks the chain and is detected by verify()'. Removing the newest line(s) leaves an
    unbroken chain, and verify() never compares its end with the head it saved (logs/.chain), so it reports the log as intact."""
    log, fp, lines = three_entries(tmp_path)
    open(fp, "w", encoding="utf-8").write("\n".join(lines[:2]) + "\n")
    assert not log.verify()[0]


# ------------------------------------------------------------------------------------------------ a backup must pass its checks before a restore
def zip_of(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, data in files.items(): z.writestr(name, data)
    return b.getvalue()


def sqlite_bytes(tmp_path, users=1, settings=1, name="x.db"):
    fp = tmp_path / name; c = sqlite3.connect(fp)
    c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)"); c.execute("CREATE TABLE settings (key TEXT, value TEXT)")
    for i in range(users): c.execute("INSERT INTO users(username) VALUES (?)", (f"u{i}",))
    for i in range(settings): c.execute("INSERT INTO settings VALUES (?, ?)", (f"k{i}", "v"))
    c.commit(); c.close(); return fp.read_bytes()


def test_a_restore_upload_must_be_a_zip_with_a_real_database(tmp_path):
    assert backup.check_backup_zip(b"not a zip at all") == (False, "That file isn't a zip file.")
    assert backup.check_backup_zip(zip_of({"notes.txt": "hello"}))[1].startswith("This zip file isn't a portal backup")
    assert backup.check_backup_zip(zip_of({"portal.db": b"MZ\x90\x00 this is a program, not a database"}))[1] == "The database inside the backup is damaged."
    assert backup.check_backup_zip(zip_of({"portal.db": sqlite_bytes(tmp_path)}))[0] is True


def test_a_bad_restore_upload_is_never_staged(portal):
    staged = os.path.join(backup.config.paths(portal.dir)["uploads"], "pending-restore.zip")
    ok, msg = backup.stage_restore(portal.dir, zip_of({"notes.txt": "hello"}))
    assert not ok and not os.path.exists(staged)


INFO = {"backup-info.json": '{"reason": "manual"}'}                # written last by make_backup: 38.0 (V38-B29) refuses a backup without it


@pytest.mark.parametrize("case", ["no database", "damaged zip", "damaged database", "no accounts", "no settings", "not finished"])
def test_verify_backup_refuses_a_backup_that_couldnt_be_restored(tmp_path, case):
    fp = tmp_path / "b.zip"
    if case == "no database": fp.write_bytes(zip_of({"secret.key": b"k", **INFO}))
    elif case == "not finished": fp.write_bytes(zip_of({"portal.db": sqlite_bytes(tmp_path, users=3)}))
    elif case == "damaged zip":
        good = zip_of({"portal.db": sqlite_bytes(tmp_path) * 3, **INFO}); bad = bytearray(good)
        i = good.find(b"PK\x03\x04") + 60; bad[i:i + 200] = b"\x00" * 200; fp.write_bytes(bytes(bad))
    elif case == "damaged database":
        raw = bytearray(sqlite_bytes(tmp_path, users=200)); raw[4096 + 100:4096 + 2000] = os.urandom(1900); fp.write_bytes(zip_of({"portal.db": bytes(raw), **INFO}))
    elif case == "no accounts": fp.write_bytes(zip_of({"portal.db": sqlite_bytes(tmp_path, users=0), **INFO}))
    else: fp.write_bytes(zip_of({"portal.db": sqlite_bytes(tmp_path, settings=0), **INFO}))
    ok, msg = backup.verify_backup(str(fp))
    assert not ok and msg, (case, msg)
    reasons = {"no database": ("database is missing",), "damaged zip": ("damaged",), "damaged database": ("integrity", "couldn't be opened"),
               "no accounts": ("no accounts",), "no settings": ("no accounts or settings",), "not finished": ("wasn't finished",)}[case]
    assert any(r in msg for r in reasons), (case, msg)                # refused for its own reason, not an earlier one


def test_verify_backup_accepts_a_complete_backup_and_notes_missing_keys(tmp_path):
    fp = tmp_path / "b.zip"; fp.write_bytes(zip_of({"portal.db": sqlite_bytes(tmp_path, users=3), **INFO}))
    ok, msg = backup.verify_backup(str(fp))
    assert ok and "3 accounts" in msg and "secret.key" in msg and "pepper.key" in msg


# ------------------------------------------------------------------------------------------------ password hashes and code channels
@pytest.mark.parametrize("stored, pw", [(None, "x"), ("", "x"), ("garbage", "x"), ("pep1$scrypt:", "x"), ("scrypt:32768:8:1$salt$", "x"),
                                        ("pep1$scrypt:32768:8:1$zz$not-hex", "x"), ("whatever", None)])
def test_a_malformed_stored_password_never_matches_and_never_raises(portal, stored, pw):
    assert passwords.check_password_hash(stored, pw, portal.dir) is False


def test_a_real_password_still_matches(portal):
    h = passwords.generate_password_hash(NEW_PW, portal.dir)
    assert passwords.check_password_hash(h, NEW_PW, portal.dir) and not passwords.check_password_hash(h, NEW_PW + "!", portal.dir)


@pytest.mark.parametrize("channel", ["sms", "telegram", "ntfy"])
def test_a_code_channel_the_admin_switched_off_sends_nothing(channel):
    ok, why = otp.send({"otp_channels": ""}, channel, "+447700900123", "code 123456")
    assert not ok and "isn't switched on" in why


# ------------------------------------------------------------------------------------------------ a parent from the internet, when that's switched off
def test_parent_sign_in_from_the_internet_is_refused_when_parents_are_home_only(portal):
    p = portal
    for k, v in {"fw_parent_home_only": "1", "fw_mode": "open"}.items():
        p.con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
    p.con.commit()
    c = R.Client(p.app, ip=R.PUBLIC)
    r = c.login("parent", PW["parent"], ip=R.PUBLIC)
    assert r.request.path == "/login" and "/parent" not in r.request.path
    # 38.0 (D38-10): fw_parent_home_only becomes the parent's access mode "Home network only", and the refusal says so
    assert p.one("SELECT reason FROM login_attempts WHERE username = 'parent' ORDER BY id DESC LIMIT 1")[0] == "home network only (access mode)"
    home = R.Client(p.app, ip=R.HOME)
    assert home.login("parent", PW["parent"], ip=R.HOME).request.path.startswith("/parent")
