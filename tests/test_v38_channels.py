"""Version 38.0 (R3): the four notification channels (Telegram, email, ntfy, Textbelt) and nothing else.

Covers sealing of destinations (D38-5), single-use hashed codes (V38-B2), fail-closed 2-step (V38-B3), portal-made ntfy topics and
content-free pushes (V38-B4), codes never over a public ntfy topic or the free Textbelt key (D38-6), Telegram deep-link binding and the
webhook on the tunnel listener only (D38-7), email confirmation (D38-17), groups and parent locks (D38-18, D38-19), the free Textbelt
quota (D38-20), recipients that mirror who sees a notice in the portal (no other family, no auditor), credential ownership, redaction,
the hidden Paid SMS and personal mailbox pages (D38-4), the admin senders screen and the one-time copy of old sign-in code settings.
Every outbound call is faked: nothing leaves the machine.
"""
import glob, hashlib, json, os, re, time
import pytest
from studyportal import db, channels as C, otp, v36
from tests import run_all as R
from tests.conftest import PW, csrf_of, text

TOKEN = "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawX"
TUNNEL = {"REMOTE_ADDR": "127.0.0.1", "studentdesk.listener": "tunnel"}          # serve.py's tunnel listener (origin.LISTENER_KEY, 38.0 R6 name)


@pytest.fixture
def ch(portal, monkeypatch):
    """Senders faked: every call is recorded and answered as a working service would."""
    sent = []

    def fake_http(url, data=None, headers=None, method=None, timeout=15):
        sent.append((url, data.decode("utf-8", "replace") if isinstance(data, bytes) else data, dict(headers or {})))
        if "api.telegram.org" in url:
            if url.endswith("/getMe"): return 200, json.dumps({"ok": True, "result": {"username": "family_desk_bot"}})
            return 200, json.dumps({"ok": True, "result": []})
        if "textbelt.com/quota" in url: return 200, json.dumps({"success": True, "quotaRemaining": 40})
        if "textbelt.com" in url: return 200, json.dumps({"success": True})
        return 200, json.dumps({"healthy": True})
    monkeypatch.setattr(C, "_http", fake_http)
    monkeypatch.setattr(C, "SYNC", True)
    for k, v in {"telegram_bot_token": TOKEN, "telegram_bot_username": "family_desk_bot", "smtp_host": "smtp.example.com", "smtp_port": "587",
                 "smtp_security": "starttls", "smtp_user": "portal@example.com", "smtp_password": "app-secret-2026", "smtp_from": "portal@example.com"}.items():
        db.set_setting(portal.con, k, v, portal.db_path)
    portal.con.commit()
    return sent


def user(portal, name):
    return portal.one("SELECT * FROM users WHERE username = ?", (name,))


def connect_all(portal, name, phone="+447700900123"):
    u = user(portal, name)
    C.connect(portal.con, u["id"], "telegram", str(5550000 + u["id"]), True)
    C.connect(portal.con, u["id"], "ntfy", "sd-" + "%032x" % (u["id"] * 7919), True)
    C.connect(portal.con, u["id"], "sms_textbelt", phone, True)
    portal.con.execute("UPDATE users SET email = ?, email_verified = 1 WHERE id = ?", (f"{name}@example.com", u["id"])); portal.con.commit()
    return user(portal, name)


# ---------------------------------------------------------------------------------------------- sealing and redaction (D38-5)
def test_destinations_are_sealed_and_bound_to_their_account_and_channel(portal):
    con = portal.con; uid = portal.ids["parent"]
    C.connect(con, uid, "sms_textbelt", "+447700900123", True); con.commit()
    stored = portal.one("SELECT dest, dest_hint FROM user_channels WHERE user_id = ? AND channel = 'sms_textbelt'", (uid,))
    assert stored["dest"].startswith("g1:") and "7700900123" not in stored["dest"]
    assert "900123" not in stored["dest_hint"] and stored["dest_hint"].endswith("123")
    assert C.destination(con, user(portal, "parent"), "sms_textbelt") == "+447700900123"
    assert C.unseal(con, stored["dest"], C.aad(portal.ids["student"], "sms_textbelt")) == ""          # moved to another account: unreadable
    assert C.unseal(con, stored["dest"], C.aad(uid, "telegram")) == ""                                # or to another channel
    raw = portal.one("SELECT value FROM settings WHERE key = 'channel_aes_key'")["value"]
    assert raw and "g1:" not in raw and len(raw) > 44                                                  # the key itself is protected like every secret setting


def test_an_unreadable_channel_key_is_never_replaced(portal):
    con = portal.con
    C.seal(con, "x", "1:telegram"); C.forget_keys()
    con.execute("UPDATE settings SET value = 'enc:garbage' WHERE key = 'channel_aes_key'"); con.commit()
    with pytest.raises(RuntimeError): C._key(con)
    assert portal.one("SELECT value FROM settings WHERE key = 'channel_aes_key'")["value"] == "enc:garbage"
    C.forget_keys()


def test_redaction_removes_tokens_chat_ids_topics_phones_keys_and_codes():
    t = (f"POST https://api.telegram.org/bot{TOKEN}/sendMessage {TOKEN} chat_id=987654321 topic sd-0123456789abcdef0123456789abcdef "
         "phone +447700900123 key=abcdEFGH1234 your code is 123456")
    out = v36.scrub(t)
    for secret in (TOKEN, "987654321", "0123456789abcdef0123456789abcdef", "+447700900123", "abcdEFGH1234", "123456"):
        assert secret not in out
    assert "[removed]" in out and "sd-[topic removed]" in out


# ---------------------------------------------------------------------------------------------- single-use codes (V38-B2)
def test_codes_are_hashed_work_once_and_lock_after_five_wrong_tries(portal):
    con = portal.con; uid = portal.ids["parent"]
    _l, code = C.issue(con, uid, "channel_verify", meta="ntfy")
    row = portal.one("SELECT * FROM one_time_tokens WHERE user_id = ? AND purpose = 'channel_verify'", (uid,))
    assert code not in " ".join(str(v) for v in tuple(row)) and row["meta"] == "ntfy"
    assert C.check(con, uid, "channel_verify", code) == (True, "ntfy")
    assert C.check(con, uid, "channel_verify", code)[0] is False                                         # used up at once
    _l, code = C.issue(con, uid, "channel_verify", meta="ntfy")
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5): C.check(con, uid, "channel_verify", wrong)
    assert C.check(con, uid, "channel_verify", code)[0] is False                                         # five wrong tries cancel it


def code_user(portal, monkeypatch, fail=False):
    """The parent with Telegram sign-in codes, asked at home; returns the list the faked sender fills."""
    msgs = []

    def fake_post(url, data, headers=None, as_json=False):
        msgs.append(data)
        if fail: raise OSError("network down")
        return 200, json.dumps({"ok": True})
    monkeypatch.setattr(otp, "_post", fake_post)
    con = portal.con; uid = portal.ids["parent"]
    for k, v in {"telegram_bot_token": TOKEN, "otp_channels": "telegram", "sec_2fa_home": "ask"}.items(): db.set_setting(con, k, v, portal.db_path)
    C.connect(con, uid, "telegram", "55511122", True)
    con.execute("UPDATE users SET otp_channel = 'telegram', otp_target = ? WHERE id = ?", (C.seal(con, "55511122", C.aad(uid, "otp")), uid)); con.commit()
    return msgs


def test_b2_signin_code_is_kept_server_side_hashed_and_works_once(portal, monkeypatch):
    msgs = code_user(portal, monkeypatch)
    c = R.Client(portal.app, R.HOME)
    r = c.login("parent", PW["parent"])
    assert "/login/2fa" in r.request.path and msgs and msgs[0]["chat_id"] == "55511122" and msgs[0]["protect_content"] is True
    code = re.search(r"code: (\d{6})", msgs[0]["text"]).group(1)
    with c.c.session_transaction() as s:
        assert s["pre2fa"]["sms"] is True and code not in json.dumps(dict(s))                          # nothing in the cookie to guess against
    row = portal.one("SELECT * FROM one_time_tokens WHERE user_id = ? AND purpose = 'signin_code' ORDER BY id DESC", (portal.ids["parent"],))
    assert row and code not in " ".join(str(v) for v in tuple(row))
    r = c.post("/login/2fa", {"csrf": c.csrf("/login/2fa"), "code": code})
    assert r.request.path not in ("/login", "/login/2fa") and c.get("/account").status_code == 200
    c2 = R.Client(portal.app, R.HOME); c2.login("parent", PW["parent"])
    c2.post("/login/2fa", {"csrf": c2.csrf("/login/2fa"), "code": code})
    assert c2.get("/account").request.path == "/login"                                                   # the old code doesn't work twice


def test_b3_two_step_fails_closed_when_the_code_cannot_be_sent(portal, monkeypatch):
    code_user(portal, monkeypatch, fail=True)
    c = R.Client(portal.app, R.HOME)
    r = c.login("parent", PW["parent"])
    assert "couldn't be sent" in text(r) and "signed in with your password only" not in text(r)
    assert c.get("/account").request.path == "/login"                                                    # not signed in with the password alone


def test_d38_6_codes_never_go_over_a_public_ntfy_topic_or_the_free_textbelt_key(portal, monkeypatch):
    s = {"telegram_bot_token": TOKEN, "textbelt_key": "textbelt", "ntfy_token": ""}
    assert C.code_route_ok(s, "telegram") and not C.code_route_ok(s, "ntfy") and not C.code_route_ok(s, "textbelt") and not C.code_route_ok(s, "sms")
    assert C.code_route_ok(dict(s, ntfy_token="tk_x", textbelt_key="paid-key-123"), "ntfy") and C.code_route_ok(dict(s, textbelt_key="paid-key-123"), "textbelt")
    ok, why = otp.send({"otp_channels": "textbelt", "textbelt_key": "textbelt"}, "textbelt", "+447700900123", "code 123456")
    assert not ok and "free key" in why
    msgs = code_user(portal, monkeypatch)                                                                # a person whose codes went to an old ntfy topic
    uid = portal.ids["parent"]
    portal.con.execute("UPDATE users SET otp_channel = 'ntfy', otp_target = 'studydesk-parent-1234' WHERE id = ?", (uid,))
    db.set_setting(portal.con, "otp_channels", "ntfy", portal.db_path); portal.con.commit()
    c = R.Client(portal.app, R.HOME); c.login("parent", PW["parent"])
    assert not msgs                                                                                      # nothing was sent to the public topic


# ---------------------------------------------------------------------------------------------- connecting channels
def test_ntfy_topic_is_made_by_the_portal_and_confirmed_with_a_code(portal, clients, ch):
    c = clients["parent"]
    r = c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "connect", "channel": "ntfy"})
    h = text(r); topic = re.search(r'value="(sd-[0-9a-f]{32})"', h).group(1)
    code = re.search(r"Type this code below to confirm: <strong>(\d{6})</strong>", h).group(1)
    assert not C.verified(portal.con, user(portal, "parent"), "ntfy")
    c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "confirm", "code": code})
    assert C.verified(portal.con, user(portal, "parent"), "ntfy") and C.destination(portal.con, user(portal, "parent"), "ntfy") == topic
    assert "studydesk-parent" not in text(c.get("/account")) and "studentdesk-parent" not in text(c.get("/account"))                                              # no guessable topic offered any more (V38-B4)


def test_telegram_deep_link_binds_a_private_chat_once(portal, clients, ch):
    c = clients["student"]
    h = text(c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "connect", "channel": "telegram"}))
    link = re.search(r"https://t\.me/family_desk_bot\?start=([A-Za-z0-9_-]+)", h).group(1)
    s = db.get_settings(portal.con, portal.db_path)
    assert C.handle_update(portal.con, s, {"message": {"chat": {"id": -100123, "type": "group"}, "text": "/start " + link}}) == "ignored"
    assert C.handle_update(portal.con, s, {"message": {"chat": {"id": 4242424242, "type": "private"}, "text": "/start " + link}}) == "connected"
    assert C.handle_update(portal.con, s, {"message": {"chat": {"id": 99999999, "type": "private"}, "text": "/start " + link}}) == "expired"
    st = user(portal, "student")
    assert C.verified(portal.con, st, "telegram") and C.destination(portal.con, st, "telegram") == "4242424242"
    assert C.handle_update(portal.con, s, {"message": {"chat": {"id": 4242424242, "type": "private"}, "text": "/stop"}}) == "disconnected"
    assert not C.verified(portal.con, user(portal, "student"), "telegram")
    assert all(json.loads(d).get("protect_content") for u, d, _h in ch if "sendMessage" in u)


def test_telegram_webhook_only_on_the_tunnel_listener_with_the_secret(portal, ch):
    for k, v in {"internet_mode": "tunnel", "public_host": "desk.example.org", "telegram_webhook_secret": "s3cret-webhook-token-2026"}.items():
        db.set_setting(portal.con, k, v, portal.db_path)
    _l, _c = C.issue(portal.con, portal.ids["parent"], "tg_bind"); portal.con.commit()
    up = json.dumps({"update_id": 1, "message": {"chat": {"id": 777777777, "type": "private"}, "text": "/start " + _l}})
    app = portal.app.test_client()
    assert app.post("/telegram/webhook", data=up, content_type="application/json", environ_base={"REMOTE_ADDR": "192.168.1.50"}).status_code == 404
    hdr = {"CF-Connecting-IP": "149.154.167.220"}
    assert app.post("/telegram/webhook", data=up, content_type="application/json", environ_base=TUNNEL, headers=hdr).status_code == 403
    r = app.post("/telegram/webhook", data=up, content_type="application/json", environ_base=TUNNEL, headers=dict(hdr, **{"X-Telegram-Bot-Api-Secret-Token": "s3cret-webhook-token-2026"}))
    assert r.status_code == 200 and C.verified(portal.con, user(portal, "parent"), "telegram")            # no form token needed: the secret token instead


def logs_text(portal):
    out = ""
    for f in glob.glob(os.path.join(portal.dir, "logs", "**", "*"), recursive=True):
        if os.path.isfile(f): out += open(f, encoding="utf-8", errors="replace").read()
    return out


def fp(addr): return hashlib.sha256(addr.encode()).hexdigest()[:16]


def test_email_is_confirmed_by_link_or_code_and_a_change_needs_it_again(portal, clients, ch, no_network):
    c = clients["parent"]; uid = portal.ids["parent"]
    portal.con.execute("UPDATE users SET email = 'parent@example.com' WHERE id = ?", (uid,)); portal.con.commit()
    assert user(portal, "parent")["email_verified"] == 0                                                 # a changed address isn't confirmed (D38-17)
    _l, code = C.issue(portal.con, uid, "email_verify", meta=fp("parent@example.com")); portal.con.commit()
    anon = portal.client()
    assert "Press the button" in text(anon.get(f"/verify-email/{_l}")) and user(portal, "parent")["email_verified"] == 0   # opening the link changes nothing
    anon.post(f"/verify-email/{_l}", {"csrf": csrf_of(anon, f"/verify-email/{_l}")})
    assert user(portal, "parent")["email_verified"] == 1
    portal.con.execute("UPDATE users SET email = 'new@example.com' WHERE id = ?", (uid,)); portal.con.commit()
    c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "email_send"})
    row = portal.one("SELECT * FROM one_time_tokens WHERE user_id = ? AND purpose = 'email_verify' ORDER BY id DESC", (uid,))
    assert row and row["consumed_at"] is None and row["meta"] == fp("new@example.com")
    for _ in range(40):
        if no_network.kinds("email"): break
        time.sleep(0.05)
    assert any("new@example.com" in e[1] and "confirm your email" in e[2] for e in no_network.kinds("email"))
    _l, code = C.issue(portal.con, uid, "email_verify", meta=fp("old@example.com")); portal.con.commit()     # a code made for another address
    c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "email_code", "code": code})
    assert user(portal, "parent")["email_verified"] == 0
    _l, code = C.issue(portal.con, uid, "email_verify", meta=fp("new@example.com")); portal.con.commit()
    c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "email_code", "code": code})
    assert user(portal, "parent")["email_verified"] == 1


def test_pre_38_addresses_count_as_confirmed_and_new_ones_do_not(portal):
    stmt = [m for m in db.MIGRATIONS[24] if isinstance(m, str) and m.startswith("UPDATE users SET email_verified = 1")]
    assert stmt, "migration 24 confirms addresses saved before 38.0"
    con = portal.con
    con.execute("UPDATE users SET email = 'old@example.com' WHERE username = 'parent'"); con.execute("UPDATE users SET email_verified = 0"); con.commit()
    con.execute(stmt[0]); con.commit()                                                                   # what the upgrade does to a 37.x database
    assert portal.one("SELECT email_verified FROM users WHERE username = 'parent'")[0] == 1
    assert portal.one("SELECT COUNT(*) FROM users WHERE COALESCE(email, '') != '' AND email_verified = 0")[0] == 0
    con.execute("UPDATE users SET email = 'changed@example.com' WHERE username = 'parent'"); con.commit()
    assert portal.one("SELECT email_verified FROM users WHERE username = 'parent'")[0] == 0


# ---------------------------------------------------------------------------------------------- the dispatcher: who gets what
def test_a_notice_about_one_child_reaches_only_that_familys_parents(portal, ch):
    for n in ("parent", "parent2", "viewer", "student", "admin", "auditor"): connect_all(portal, n)
    db.notify(portal.con, "Marked: Maths homework 8/10", "/parent/review", student_id=portal.ids["student"], audience="parents", ref="marked:1")
    who = {r["user_id"] for r in portal.q("SELECT user_id FROM channel_sends")}
    assert who == {portal.ids["parent"], user(portal, "viewer")["id"]}                                   # not the other family, not the child, not admins
    assert portal.one("SELECT grp FROM notifications ORDER BY id DESC LIMIT 1")["grp"] == "parent_marks"


def test_admin_notices_reach_admins_but_never_auditors_or_parents(portal, ch):
    for n in ("parent", "admin", "auditor"): connect_all(portal, n)
    db.notify(portal.con, "Problem: the nightly backup failed", "/admin/errors", audience="admin", ref="err:1")
    who = {r["user_id"] for r in portal.q("SELECT user_id FROM channel_sends")}
    assert who == {user(portal, "admin")["id"]}


def test_ntfy_pushes_carry_no_content_and_email_skips_groups_that_already_email(portal, ch):
    connect_all(portal, "parent")
    db.notify(portal.con, "Alex finished Fractions quiz", "/parent/review", student_id=portal.ids["student"], audience="parents")    # parent_work: no email
    ntfy = [d for u, d, _h in ch if "ntfy" in u]
    assert ntfy and all("Fractions" not in d for d in ntfy) and "new notice" in ntfy[0]
    assert not portal.q("SELECT 1 FROM channel_sends WHERE channel = 'email'")
    assert any("Fractions" in d for u, d, _h in ch if "api.telegram.org" in u)


def test_groups_switch_off_but_mandatory_ones_and_parent_locks_stay_on(portal, clients, ch):
    st = connect_all(portal, "student")
    c = clients["student"]
    c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "groups"})       # everything unticked
    assert not C.wants(portal.con, st, "student_work") and C.wants(portal.con, st, "student_account")
    p = clients["parent"]
    p.post(f"/account/notifications/child/{st['id']}", {"csrf": csrf_of(p, f"/account/notifications/child/{st['id']}"), "act": "lock", "group": "student_work"})
    assert C.wants(portal.con, st, "student_work")
    c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "groups"})
    assert C.wants(portal.con, st, "student_work") and "Kept on by" in text(c.get("/account/notifications"))
    v = clients["viewer"]
    assert v.get(f"/account/notifications/child/{st['id']}").status_code == 200
    assert v.post(f"/account/notifications/child/{st['id']}", {"csrf": csrf_of(v, "/account/notifications"), "act": "unlock", "group": "student_work"}).status_code == 403
    assert C.wants(portal.con, st, "student_work")
    o = clients["parent2"]
    assert o.get(f"/account/notifications/child/{st['id']}").status_code == 403                          # not their child
    assert p.post(f"/account/notifications/child/{st['id']}", {"csrf": csrf_of(p, f"/account/notifications/child/{st['id']}"), "act": "lock", "group": "student_account"}).status_code == 400


def test_critical_alerts_fall_back_to_telegram_even_when_switched_off(portal, ch):
    a = connect_all(portal, "admin")
    for c_ in C.CHANNELS: C.set_enabled(portal.con, a["id"], c_, False)
    db.notify(portal.con, "Security: blocked 203.0.113.7", "/parent/security", audience="admin")
    assert [r["channel"] for r in portal.q("SELECT channel FROM channel_sends")] == ["telegram"]


def test_free_textbelt_key_sends_one_critical_admin_text_a_day(portal, ch):
    connect_all(portal, "admin"); connect_all(portal, "parent")
    portal.con.execute("UPDATE users SET admin_rights = 1 WHERE username = 'parent'")
    for u in ("admin", "parent"): C.set_enabled(portal.con, user(portal, u)["id"], "sms_textbelt", True)
    portal.con.commit()
    db.notify(portal.con, "Problem: something broke", "/admin/errors", audience="admin")                 # urgent, not critical: no free text
    assert not portal.q("SELECT 1 FROM channel_sends WHERE channel = 'sms_textbelt'")
    db.notify(portal.con, "Security: strict mode switched on", "/parent/security", audience="admin")
    db.notify(portal.con, "Security: another alert", "/parent/security", audience="admin")
    assert portal.one("SELECT COUNT(*) FROM channel_sends WHERE channel = 'sms_textbelt' AND ok = 1")[0] == 1


# ---------------------------------------------------------------------------------------------- ownership, hidden pages, the admin screen
def test_nobody_changes_someone_elses_channels(portal, clients, ch):
    c = clients["parent"]
    r = c.post("/account/notifications", {"csrf": csrf_of(c, "/account/notifications"), "act": "connect", "channel": "sms_textbelt", "uid": str(portal.ids["student"]),
                                          "cc": "+44", "phone": "7700900999"})
    assert r.status_code == 403 and not C.row(portal.con, portal.ids["student"], "sms_textbelt") and not C.row(portal.con, portal.ids["parent"], "sms_textbelt")
    logs = logs_text(portal)
    assert "someone else's notification channels" in logs and "7700900999" not in logs
    assert clients["god"].get("/account/notifications").status_code == 403


def test_paid_sms_and_personal_mailboxes_are_hidden_but_kept(portal, clients):
    a = clients["admin"]
    assert a.get("/admin/sms").status_code == 404 and a.get("/settings/email").status_code == 404
    assert "Paid SMS" not in text(a.get("/admin/otp")) and "My email account" not in text(a.get("/settings"))
    assert portal.one("SELECT 1 FROM settings WHERE key = 'sms_twilio_sid'")                              # settings kept (D38-4)
    r = a.post("/account", {"csrf": csrf_of(a, "/account"), "act": "phone_start", "phone": "+447700900123"})
    assert "no longer offered" in text(r)


def test_admin_senders_screen_checks_and_saves(portal, clients, ch):
    a = clients["admin"]
    h = text(a.get("/admin/otp"))
    assert "Telegram" in h and "ntfy" in h and "Textbelt" in h and TOKEN not in h
    r = a.post("/admin/otp", {"csrf": csrf_of(a, "/admin/otp"), "act": "check"})
    assert "working" in text(r) and db.get_settings(portal.con, portal.db_path)["telegram_bot_username"] == "family_desk_bot"
    a.post("/admin/otp", {"csrf": csrf_of(a, "/admin/otp"), "act": "channels", "nc_telegram": "1", "nc_email": "1", "notify_channels": "1"})
    s = db.get_settings(portal.con, portal.db_path)
    assert s["channels_on"] == "telegram,email" and C.offered(s) == ["telegram", "email"]
    a.post("/admin/otp", {"csrf": csrf_of(a, "/admin/otp"), "ch_telegram": "1", "ntfy_server": "https://ntfy.sh"})                 # the old form still works
    assert db.get_settings(portal.con, portal.db_path)["otp_channels"] == "telegram"
    for who in ("auditor", "parent", "student"): assert clients[who].get("/admin/otp").status_code in (403, 302)


def test_old_sign_in_code_settings_are_copied_sealed_and_ntfy_topics_not_reused(portal):
    con = portal.con; p, s = portal.ids["parent"], portal.ids["student"]
    con.execute("DELETE FROM settings WHERE key = 'channels_migrated'")
    con.execute("UPDATE users SET otp_channel = 'telegram', otp_target = '55512345' WHERE id = ?", (p,))
    con.execute("UPDATE users SET otp_channel = 'ntfy', otp_target = 'studydesk-student-1234' WHERE id = ?", (s,)); con.commit()
    done = C.migrate_legacy(con, portal.db_path); con.commit()
    assert done["telegram"] == 1 and done["ntfy_reset"] == 1 and done["sealed"] == 2
    pu = user(portal, "parent")
    assert pu["otp_target"].startswith("g1:") and C.open_target(con, pu) == "55512345" and C.destination(con, pu, "telegram") == "55512345"
    assert not C.row(con, s, "ntfy") and C.open_target(con, user(portal, "student")) == "studydesk-student-1234"     # kept, not used
    assert C.migrate_legacy(con, portal.db_path) is None                                                  # once only
