"""Phase 3 (TESTING_PROMPT step 3): every URL rule and method of create_app().url_map, as every kind of user, against an explicit table of what
each one must get. A missing or wrong permission check, a new route without an entry here, or any 5xx fails.

Users (columns of EXPECTED, in this order): signed out, student, parent/guardian, parent with admin rights, view-only relative, admin, auditor,
god mode (through the real recovery console), and a second family's parent and child. IDs in the addresses belong to the FIRST family (its child's
attempts, assignment and a timetable its parent made), so the last two columns are the cross-family checks. Each user gets a fresh portal.

Outcome codes: 2 = 2xx page or data, 3 = redirect (not to sign-in), L = redirect to the sign-in page, F = 403 refused, N = 404, B = 400.
POSTs carry a valid csrf token and no other fields, so they test who may reach the action, not the action itself (Phase 4 does the journeys).
Requests run GETs first, then POSTs, then POSTs that delete, close, restore or restart, then sign-out, so no request removes what a later one needs.
The portal's forbidden-page block is raised for this test only (susp_forbidden_max); it is tested itself in Phase 9."""
import csv, os, re
import pytest
import tests.run_all as R
from tests.conftest import csrf_of
from tests.route_inventory import inventory, NO_DECORATOR

ROLES = ["anon", "student", "parent", "padmin", "viewer", "admin", "auditor", "god", "parent2", "student2"]
DESTRUCTIVE = re.compile(r"delete|remove|restore|restart|unassign|close")
PADMIN = ("padmin", "Parent-Admin-2026x")

# Rules exercised here only with made-up tokens or names, and why that is enough (the real journeys are Phase 4 and 9):
JUSTIFIED = {
    "/.well-known/acme-challenge/<token>": "answers only while Let's Encrypt checks the domain (Phase 9: HTTPS); here every user gets 404 for an unknown token",
    "/r-<token>": "the recovery console's secret address; god mode is opened through it by the clients fixture; unknown addresses are 404 for everyone",
    "/calendar/<token>.ics": "a calendar link made on My account; unknown tokens are 404 for everyone (Phase 9: token guessing)",
    "/activate/<token>": "activation link; a made-up token is refused (400) for everyone (Phase 4: real activation)",
    "/reset/<token>": "password-reset link; a made-up token is refused (400) for everyone (Phase 4: real reset)",
    "/set-password/<token>": "set-password link (37.0); a made-up token is refused (400) for everyone (Phase 4: real link and code)",
    "/static/<path:filename>": "public files (style sheets, scripts, icons)",
    "/media/<path:fn>": "question pictures; signed-out visitors are refused, a missing file is 404 (Phase 9: path traversal)",
    "/parent/content/upload/<token>": "an upload waiting for review; a made-up token is sent back to the question bank",
    "/parent/content/upload/<token>/import": "as above",
    "/verify-email/<link>": "email-confirmation link (38.0); a made-up link is refused (400) for everyone (test_v38_channels: real link and code)",
    "/telegram/webhook": "Telegram's updates (38.0), only on the tunnel listener with the secret token; here (the home-network listener) 404 for everyone (test_v38_channels)",
}

# Fields sent with a POST besides the csrf token, where an empty form couldn't show who may act: a child of the FIRST family.
FORM = {"parent_child_email": lambda s: {"sid": s["uid"], "email": "child.one@example.com"},
        "parent_practise_weak": lambda s: {"sid": s["uid"], "topic_id": s["topic"]}}

# One character per user, in ROLES order. Reviewed against ACCESS_GUIDE.md and the code on 15 Dec 2026 (Phase 3). The rows marked with a bug ID
# are the corrected behaviour: SD-005 (make-test 500), SD-006 (view-only relative refused on their own settings and the sign-in pages),
# SD-008 (the "test in use" message before the permission check).
EXPECTED = {
    ('/', 'GET'):                                                "L333333333",
    ('/.well-known/acme-challenge/<token>', 'GET'):              "NNNNNNNNNN",
    ('/account', 'GET'):                                         "L222222322",
    ('/account', 'POST'):                                        "L333333333",
    ('/account/2fa', 'GET'):                                     "L222222322",
    ('/account/2fa', 'POST'):                                    "L333333333",
    ('/account/calendar', 'POST'):                               "L333333333",   # SD-006
    ('/account/codes', 'POST'):                                  "L333333333",
    ('/account/display', 'POST'):                                "L333333333",   # SD-006
    ('/account/notifications', 'GET'):                           "L222222F22",   # 38.0 R3: each person's own channels and groups (god mode has none)
    ('/account/notifications', 'POST'):                          "L333333F33",
    ('/account/notifications/child/<int:sid>', 'GET'):           "LF222FF2FF",   # 38.0 R3: a linked child's groups (view-only relatives read only)
    ('/account/notifications/child/<int:sid>', 'POST'):          "LF33FFF3FF",
    ('/activate', 'GET'):                                        "2222222222",
    ('/activate', 'POST'):                                       "2222222222",   # SD-006
    ('/activate/<token>', 'GET'):                                "BBBBBBBBBB",
    ('/activate/<token>', 'POST'):                               "BBBBBBBBBB",   # SD-006
    ('/admin', 'GET'):                                           "LFF2F222FF",
    ('/admin/certs', 'GET'):                                     "LFF2F2F2FF",
    ('/admin/confidence', 'POST'):                               "LFF3F3F3FF",   # 38.0 R1: the confidence choices (admins; auditors read only)
    ('/admin/certs', 'POST'):                                    "LFF3F3F3FF",
    ('/admin/certs/ca.crt', 'GET'):                              "LFF2F2F2FF",   # HTTPS work (D7): the home CA's public certificate, admins only
    ('/admin/database', 'GET'):                                  "LFF2F222FF",
    ('/admin/errors', 'GET'):                                    "LFF2F222FF",
    ('/admin/errors/<eid>/resolve', 'POST'):                     "LFFNFNFNFF",
    ('/admin/errors/download', 'GET'):                           "LFF2F222FF",
    ('/admin/errors/resolve-all', 'POST'):                       "LFF2F2F2FF",
    ('/admin/errors/state', 'POST'):                             "LFFBFBFBFF",
    ('/admin/errors/test', 'POST'):                              "LFF3F3F3FF",
    ('/admin/general', 'GET'):                                   "LFF2F2F2FF",
    ('/admin/general', 'POST'):                                  "LFF3F3F3FF",
    ('/admin/health', 'GET'):                                    "LFF2F222FF",
    ('/admin/offsite', 'GET'):                                   "LFF2F2F2FF",
    ('/admin/offsite', 'POST'):                                  "LFF3F3F3FF",
    ('/admin/offsite/<x>/dismiss-error', 'POST'):                "LFF3F3F3FF",
    ('/admin/offsite/<x>/remove', 'POST'):                       "LFF3F3F3FF",
    ('/admin/offsite/box', 'POST'):                              "LFF3F3F3FF",
    ('/admin/offsite/copies', 'POST'):                           "LFFBFBFBFF",
    ('/admin/offsite/dismiss', 'POST'):                          "LFFBFBFBFF",
    ('/admin/offsite/onedrive', 'POST'):                         "LFF3F3F3FF",
    ('/admin/offsite/plan', 'POST'):                             "LFF3F3F3FF",
    ('/admin/offsite/remote', 'POST'):                           "LFF3F3F3FF",
    ('/admin/offsite/smb', 'POST'):                              "LFF3F3F3FF",
    ('/admin/offsite/test', 'POST'):                             "LFFBFBFBFF",
    ('/admin/otp', 'GET'):                                       "LFF2F2F2FF",
    ('/admin/otp', 'POST'):                                      "LFF3F3F3FF",
    ('/admin/restore-file', 'POST'):                             "LFF3F3F3FF",
    ('/admin/restore-test', 'POST'):                             "LFF3F3F3FF",
    ('/admin/security/attack', 'GET'):                           "LFF2F222FF",   # 38.0 R2: Under attack (auditors read only)
    ('/admin/security/attack', 'POST'):                          "LFF3F3F3FF",
    ('/admin/security/feed', 'GET'):                             "LFF2F222FF",   # 38.0 R2: security feed
    ('/admin/security/feed', 'POST'):                            "LFF3F3F3FF",
    ('/admin/security/recovery', 'GET'):                         "LFF2F222FF",   # 38.0 R2: recovery checklist
    ('/admin/security/recovery', 'POST'):                        "LFF3F3F3FF",
    ('/admin/sms', 'GET'):                                       "LFFNFNFNFF",   # 38.0 (D38-4): Paid SMS hidden, settings kept
    ('/admin/sms', 'POST'):                                      "LFFNFNFNFF",
    ('/admin/time', 'GET'):                                      "LF22F2F22F",
    ('/admin/time', 'POST'):                                     "LF33F3F33F",
    ('/admin/users', 'GET'):                                     "LFF2F222FF",
    ('/admin/users', 'POST'):                                    "LFFNFNFNFF",
    ('/admin/users/<int:uid>/activation', 'POST'):               "LFF3F3F3FF",
    ('/admin/users/<int:uid>/mfa-home', 'POST'):                 "LFF3F3F3FF",
    ('/admin/users/mfa-home', 'POST'):                           "LFF3F3F3FF",
    ('/admin/versions', 'GET'):                                  "LFF2F222FF",
    ('/admin/versions', 'POST'):                                 "LFFNFNFNFF",
    ('/attempt/<int:tid>', 'GET'):                               "L2FFFFFFFF",
    ('/attempt/<int:tid>/fix/<int:qid>', 'GET'):                 "L2FFFFFFFF",
    ('/attempt/<int:tid>/fix/<int:qid>', 'POST'):                "L3FFFFFFFF",
    ('/attempt/<int:tid>/heartbeat', 'POST'):                    "L2FFFFFFFN",
    ('/attempt/<int:tid>/left', 'POST'):                         "L2FFFFFFFF",
    ('/attempt/<int:tid>/save', 'POST'):                         "L3FFFFFFFF",
    ('/attempt/<int:tid>/status', 'GET'):                        "L2FFFFFFFF",
    ('/attempt/<int:tid>/summary', 'GET'):                       "L2FFFFFFFF",
    ('/calendar/<token>.ics', 'GET'):                            "NNNNNNNNNN",
    ('/exam/<int:aid>', 'GET'):                                  "L3FFFFFFF3",
    ('/exams', 'POST'):                                          "L3FFFFFFF3",
    ('/forgot', 'GET'):                                          "2222222222",
    ('/forgot', 'POST'):                                         "2222222222",   # SD-006
    ('/go', 'GET'):                                              "L2222FF222",
    ('/help', 'GET'):                                            "L222222222",
    ('/help/ask', 'POST'):                                       "L222222222",
    ('/help/signing-in', 'GET'):                                 "2222222222",   # 38.0 R4: help for signed-out visitors (public articles only)
    ('/login', 'GET'):                                           "2333333333",
    ('/login', 'POST'):                                          "2222222222",   # SD-006
    ('/login/2fa', 'GET'):                                       "LLLLLLLLLL",
    ('/login/2fa', 'POST'):                                      "LLLLLLLLLL",   # SD-006
    ('/login/code', 'GET'):                                      "2333333333",
    ('/login/code', 'POST'):                                     "2222222222",   # SD-006
    ('/logout', 'GET'):                                          "LLLLLLLLLL",
    ('/media/<path:fn>', 'GET'):                                 "FNNNNNNNNN",
    ('/notifications', 'GET'):                                   "L222222222",
    ('/parent', 'GET'):                                          "LF222FF22F",
    ('/parent/activity', 'GET'):                                 "LF222FF22F",
    ('/parent/assign', 'POST'):                                  "LF33FFF33F",
    ('/parent/assignments', 'GET'):                              "LF222FF22F",
    ('/parent/assignments/<int:asg>', 'GET'):                    "LF22FFF2NF",
    ('/parent/assignments/<int:asg>', 'POST'):                   "LF33FFF3NF",
    ('/parent/assignments/<int:asg>/delete', 'POST'):            "LF33FFF3FF",
    ('/parent/attempt/<int:tid>', 'GET'):                        "LF222FF2FF",
    ('/parent/attempt/<int:tid>', 'POST'):                       "LF33FFF3FF",
    ('/parent/attempt/<int:tid>/close', 'POST'):                 "LF33FFF3FF",
    ('/parent/attempt/<int:tid>/delete', 'POST'):                "LF33FFF3FF",
    ('/parent/attempt/<int:tid>/download', 'GET'):               "LF222FF2FF",
    ('/parent/attempt/<int:tid>/evaluate', 'POST'):              "LF33FFF3FF",
    ('/parent/audit', 'GET'):                                    "LFF2F222FF",
    ('/parent/audit/download', 'GET'):                           "LFF2F222FF",
    ('/parent/backups', 'GET'):                                  "LFF2F2F2FF",
    ('/parent/backups', 'POST'):                                 "LFF3F3F3FF",
    ('/parent/backups/<name>', 'GET'):                           "LFFNFNFNFF",
    ('/parent/backups/<name>', 'POST'):                          "LFFNFNFNFF",
    ('/parent/child-email', 'POST'):                             "LF33FFF3FF",
    ('/parent/claude-mark', 'POST'):                             "LF33FFF33F",
    ('/parent/content', 'GET'):                                  "LF22FFF22F",
    ('/parent/content/<int:aid>', 'GET'):                        "LF22FFF22F",
    ('/parent/content/<int:aid>/delete', 'POST'):                "LF33FFF33F",   # SD-008
    ('/parent/content/<int:aid>/download', 'GET'):               "LF22FFF22F",
    ('/parent/content/<int:aid>/marks', 'POST'):                 "LF33FFF33F",
    ('/parent/content/<int:aid>/questions/delete', 'POST'):      "LFNNFFFN3F",   # SD-008
    ('/parent/content/<int:aid>/time', 'POST'):                  "LF33FFF33F",
    ('/parent/content/<int:aid>/toggle', 'POST'):                "LF33FFF33F",
    ('/parent/content/blank-evaluation', 'GET'):                 "LF22FFF22F",
    ('/parent/content/blank-template', 'GET'):                   "LF22FFF22F",
    ('/parent/content/download-all', 'GET'):                     "LF22FFF22F",
    ('/parent/content/load-banks', 'POST'):                      "LF33FFF33F",
    ('/parent/content/questions', 'GET'):                        "LF22FFF22F",
    ('/parent/content/questions/<int:qid>/edit', 'GET'):         "LF22FFF22F",
    ('/parent/content/questions/<int:qid>/edit', 'POST'):        "LF33FFF33F",
    ('/parent/content/template', 'GET'):                         "LF22FFF22F",
    ('/parent/content/upload', 'POST'):                          "LF33FFF33F",
    ('/parent/content/upload/<token>', 'GET'):                   "LF33FFF33F",
    ('/parent/content/upload/<token>/import', 'POST'):           "LF33FFF33F",
    ('/parent/corrections', 'GET'):                              "LF22FFF22F",
    ('/parent/corrections', 'POST'):                             "LF33FFF33F",
    ('/parent/download', 'POST'):                                "LF33FFF33F",
    ('/parent/firewall', 'GET'):                                 "LFF2F2F2FF",
    ('/parent/firewall', 'POST'):                                "LFF3F3F3FF",
    ('/parent/firewall/windows.bat', 'GET'):                     "LFF2F2F2FF",
    ('/parent/marking', 'GET'):                                  "LF22FFF22F",
    ('/parent/marking/quick', 'GET'):                            "LF22FFF22F",
    ('/parent/marking/quick', 'POST'):                           "LFNNFFFNNF",
    ('/parent/network', 'GET'):                                  "LFF2F2F2FF",
    ('/parent/network', 'POST'):                                 "LFF3F3F3FF",
    ('/parent/network/firewall.bat', 'GET'):                     "LFF2F2F2FF",
    ('/parent/notifications/seen', 'POST'):                      "L333333333",
    ('/parent/practise-weak', 'POST'):                           "LF33FFF3FF",
    ('/parent/progress', 'GET'):                                 "LF222FF22F",
    ('/parent/restart', 'POST'):                                 "LFF3F3F3FF",
    ('/parent/results', 'GET'):                                  "LF222FF22F",
    ('/parent/security', 'GET'):                                 "LFF2F222FF",
    ('/parent/security', 'POST'):                                "LFF3F3F3FF",
    ('/parent/set-test', 'GET'):                                 "LF22FFF22F",
    ('/parent/set-test', 'POST'):                                "LF33FFF33F",
    ('/parent/set-test/preview', 'GET'):                         "LF22FFF22F",
    ('/parent/settings', 'GET'):                                 "LFF2F2F2FF",
    ('/parent/settings', 'POST'):                                "LFF3F3F3FF",
    ('/parent/settings/test-claude', 'POST'):                    "LFF3F3F3FF",
    ('/parent/settings/test-email', 'POST'):                     "LFF3F3F3FF",
    ('/parent/students', 'GET'):                                 "LF222FF22F",
    ('/parent/students', 'POST'):                                "LF33FFF33F",
    ('/parent/subject/<int:sid>/delete', 'POST'):                "LF33FFF33F",
    ('/parent/surprise', 'GET'):                                 "LF22FFF22F",
    ('/parent/surprise', 'POST'):                                "LF33FFF33F",
    ('/parent/surprise/preview', 'GET'):                         "LF22FFF22F",
    ('/parent/time', 'GET'):                                     "LF222FF22F",
    ('/parent/timers', 'GET'):                                   "LF22FFF22F",
    ('/parent/timers', 'POST'):                                  "LF33FFF33F",
    ('/parent/timetables', 'GET'):                               "LF22FFF22F",
    ('/parent/timetables', 'POST'):                              "LF33FFF33F",
    ('/parent/timetables/<int:tid>', 'GET'):                     "LF2FFFF2FF",
    ('/parent/timetables/<int:tid>', 'POST'):                    "LF3FFFF3FF",
    ('/parent/timetables/<int:tid>/excel', 'GET'):               "LF2FFFF2FF",
    ('/parent/upload-evaluation', 'GET'):                        "LF22FFF22F",
    ('/parent/upload-evaluation', 'POST'):                       "LF22FFF22F",
    ('/parent/years', 'GET'):                                    "LF22FFF22F",
    ('/parent/years', 'POST'):                                   "LFBBFFFBBF",
    ('/password', 'GET'):                                        "L222222322",
    ('/password', 'POST'):                                       "L222222322",
    ('/ping', 'GET'):                                            "L222222222",
    ('/r-<token>', 'GET'):                                       "NNNNNNNNNN",
    ('/r-<token>', 'POST'):                                      "NNNNNNNNNN",   # SD-006
    ('/reset/<token>', 'GET'):                                   "BBBBBBBBBB",
    ('/reset/<token>', 'POST'):                                  "BBBBBBBBBB",   # SD-006
    ('/set-password/<token>', 'GET'):                            "BBBBBBBBBB",
    ('/set-password/<token>', 'POST'):                           "BBBBBBBBBB",   # SD-006
    ('/settings', 'GET'):                                        "L222222222",
    ('/settings/claude', 'GET'):                                 "LF22F2F22F",
    ('/settings/claude', 'POST'):                                "LF33F3F33F",
    ('/settings/claude/limit', 'POST'):                          "LF33FFF33F",
    ('/settings/email', 'GET'):                                  "LNNNNNNNNN",   # 38.0 (D38-4): personal mailboxes hidden, data kept
    ('/settings/email', 'POST'):                                 "LNNNNNNNNN",
    ('/setup', 'GET'):                                           "LLLLLLLLLL",
    ('/setup', 'POST'):                                          "LLLLLLLLLL",   # SD-006
    ('/setup/restore', 'POST'):                                  "FFFFFFFFFF",
    ('/start/<int:aid>', 'POST'):                                "L3FFFFFFF3",
    ('/static/<path:filename>', 'GET'):                          "2222222222",
    ('/student', 'GET'):                                         "L2FFFFFFF2",
    ('/student/flashcards', 'GET'):                              "L2FFFFFFF2",
    ('/student/make-test', 'POST'):                              "L3FFFFFFF3",   # SD-005
    ('/student/mistakes', 'POST'):                               "L3FFFFFFF3",
    ('/student/progress', 'GET'):                                "L2FFFFFFF2",
    ('/student/quiz', 'POST'):                                   "L3FFFFFFF3",
    ('/student/review', 'POST'):                                 "L3FFFFFFF3",
    ('/student/attempts', 'GET'):                                "L2FFFFFFF2",   # 38.0 R1: Past attempts (each child their own)
    ('/student/revise', 'POST'):                                 "L3FFFFFFF3",
    ('/student/subject/<int:sid>', 'GET'):                       "L2FFFFFFF2",
    ('/telegram/webhook', 'POST'):                               "NNNNNNNNNN",   # 38.0 R3: only on the tunnel listener (see JUSTIFIED)
    ('/tests', 'GET'):                                           "L2222FF222",
    ('/theme', 'POST'):                                          "3333333333",   # SD-006
    ('/timetable', 'GET'):                                       "L2222FF222",
    ('/undo', 'GET'):                                            "LF22FFF22F",
    ('/undo', 'POST'):                                           "LFFFFFFFFF",
    ('/verify-email/<link>', 'GET'):                             "BBBBBBBBBB",   # 38.0 R3: a made-up link (see JUSTIFIED)
    ('/verify-email/<link>', 'POST'):                            "BBBBBBBBBB",
    ('/work', 'GET'):                                            "L2222FF222",
}


def code(r):
    s = r.status_code
    if s in (301, 302, 303, 307, 308): return "L" if r.headers.get("Location", "").split("?")[0].endswith("/login") else "3"
    return {403: "F", 404: "N", 400: "B"}.get(s, "2" if 200 <= s < 300 else str(s))


def order(row):
    return (row["endpoint"] == "logout", row["method"] != "GET", bool(DESTRUCTIVE.search(row["endpoint"])), row["rule"], row["method"])


def samples(p):
    one = lambda sql, a=(): (p.one(sql, a) or [None])[0]
    ev, live = p.ids["evaluated"], p.ids["in_progress"]
    own_tt = p.con.execute("INSERT INTO timetables(name, created_by, created_at, updated_at) VALUES ('Family one week', ?, datetime('now'), datetime('now'))", (p.ids["parent"],)).lastrowid
    p.con.commit()
    return {"tid": {"take": live, "heartbeat": live, "save": live, "exam_left": live, "status": live, "parent_timetable_edit": own_tt, "parent_timetable_excel": own_tt, "_": ev},
            "qid": {"fix_it": one("SELECT question_id FROM responses WHERE attempt_id = ? ORDER BY id", (ev,)), "_": one("SELECT id FROM questions ORDER BY id")},
            "aid": p.ids["assessment"], "asg": p.ids["assignment"], "sid": {"account_notifications_child": p.ids["student"], "_": one("SELECT id FROM subjects ORDER BY id")},
            "uid": p.ids["student"], "eid": "1", "x": "box", "link": "0123456789abcdef0123456789abcdef",
            "topic": one("SELECT id FROM topics ORDER BY id"),
            "name": "StudyDesk-backup-20990101-000000.zip", "token": "0123456789abcdef", "fn": "nothing-here.png", "filename": "v37.css"}


def address(rule, endpoint, s):
    def val(m):
        v = s[m.group(1)]
        return str(v.get(endpoint, v["_"]) if isinstance(v, dict) else v)
    return re.sub(r"<(?:[a-z]+:)?([a-z_]+)>", val, rule)


def run_role(p, clients, role):
    p.con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('susp_forbidden_max', '100000')"); p.con.commit()
    if role == "padmin":
        R.mkuser(p.con, p.dir, PADMIN[0], "Parent Admin", "parent", PADMIN[1], "guardian")
        p.con.execute("UPDATE users SET admin_rights = 1 WHERE username = ?", (PADMIN[0],))
        p.con.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES ((SELECT id FROM users WHERE username = ?), ?, datetime('now'))", (PADMIN[0], p.ids["student"]))
        p.con.commit(); c = p.client(); c.login(*PADMIN)
    else:
        c = clients[role]
    s = samples(p); got = {}
    for row in sorted(inventory(p.app), key=order):
        url = address(row["rule"], row["endpoint"], s)
        if row["method"] == "GET": r = c.get(url, follow=False)
        else: r = c.post(url, dict(FORM[row["endpoint"]](s) if row["endpoint"] in FORM else {}, csrf=csrf_of(c, "/account") or csrf_of(c, "/login")), follow=False)
        got[(row["rule"], row["method"])] = code(r)
    out = os.environ.get("ROUTE_MATRIX_OUT")
    if out:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, f"matrix-{role}.csv"), "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([["rule", "method", "outcome"]] + [[k[0], k[1], v] for k, v in got.items()])
    return got


def test_every_rule_has_an_expectation(portal):
    have = {(r["rule"], r["method"]) for r in inventory(portal.app)}
    assert not have - set(EXPECTED), f"routes with no entry in EXPECTED (add one after checking who may open them): {sorted(have - set(EXPECTED))}"
    assert not set(EXPECTED) - have, f"EXPECTED lists routes that no longer exist: {sorted(set(EXPECTED) - have)}"
    for rule in JUSTIFIED: assert any(k[0] == rule for k in have), rule


def test_every_rule_has_a_permission_check_or_a_reason(portal):
    open_ = {r["endpoint"] for r in inventory(portal.app) if r["cap"] == NO_DECORATOR}
    assert open_ == {"acme_challenge", "activate", "activate_resend", "calendar_feed", "forgot_password", "login", "login_2fa", "login_code", "logout", "media",
                     "recovery_console", "reset_assigned_password", "reset_password", "setup", "setup_restore", "static", "theme_switch",
                     "verify_email", "telegram_webhook", "help_public"}, \
        "a route without @login_required must check access itself: review it and add it here"


@pytest.mark.parametrize("role", ROLES)
def test_route_matrix(portal, clients, role):
    got = run_role(portal, clients, role); col = ROLES.index(role)
    fives = sorted(k for k, v in got.items() if v.startswith("5"))
    assert not fives, f"{role}: server errors on {fives}"
    wrong = [(k[1], k[0], EXPECTED[k][col], v) for k, v in sorted(got.items()) if k in EXPECTED and EXPECTED[k][col] != v]
    assert not wrong, f"{role}: {len(wrong)} routes answered differently from EXPECTED (method, rule, expected, got): {wrong}"
