"""Builds ACCESS_GUIDE.md from the portal itself: it signs in as every type of user, opens every page, and records who gets in.
Run:  python tests/access_guide.py   (writes ACCESS_GUIDE.md next to README.md)"""
import os, re, sys

ROLES = [("anon", "Signed out"), ("student", "Student"), ("guardian", "Parent or guardian"), ("viewer", "Relative (view only)"),
         ("admin", "Administrator"), ("auditor", "Auditor"), ("god", "God mode")]

AREAS = [("Signing in", ["login", "login_code", "login_2fa", "forgot_password", "activate_resend", "help_public", "setup", "logout", "home"]),
         ("Everyone's own pages", ["notifications_page", "ping", "settings_hub", "account", "account_notifications", "account_2fa", "password", "settings_claude", "help_page"]),
         ("Student pages", ["student_home", "find_tests", "student_attempts", "timetable_page", "student_progress", "student_flashcards", "work_list", "jump"]),
         ("Parent pages", ["parent_home", "parent_marking", "parent_quick_mark", "parent_corrections", "parent_assignments", "parent_time", "jump", "parent_results", "parent_progress", "parent_activity", "parent_students", "parent_set_test", "parent_set_test_preview", "parent_surprise", "parent_surprise_preview", "parent_timers",
                           "parent_upload_eval", "parent_timetables", "undo_page"]),
         ("Question bank", ["parent_content", "question_search", "parent_years", "parent_export_all", "parent_template", "parent_blank_template", "parent_blank_evaluation"]),
         ("Administration", ["admin_home", "admin_users", "admin_general", "parent_settings", "parent_network", "admin_certs", "admin_certs_ca", "admin_time", "admin_otp", "parent_security",
                             "admin_security_feed", "admin_under_attack", "admin_security_recovery", "parent_firewall", "parent_firewall_bat", "parent_firewall_windows", "parent_audit", "parent_audit_download", "parent_backups", "admin_offsite",
                             "admin_database", "admin_versions", "admin_errors", "admin_errors_download", "admin_health"]),
         ("No longer offered (38.0)", ["admin_sms", "settings_email"])]

PAGE_INFO = {
    "login": ("Sign in", "Sign in with a password (2-step code from the internet)."),
    "login_code": ("Sign in with an email code", "A 5-digit code by email instead of a password."),
    "forgot_password": ("Reset a forgotten password", "A link and a 6-digit code by email from the portal's own mailbox; the same answer whether or not the account exists."),
    "activate_resend": ("New activation email", "For an account waiting for activation: a new link and code (earlier ones stop working)."),
    "help_public": ("Help with signing in", "Help for people who aren't signed in: signing in, resets, activation, the browser check and being blocked from outside. Linked from the sign-in page."),
    "login_2fa": ("2-step sign-in", "The authenticator or message code after the password."),
    "setup": ("Set-up page", "Only on a brand-new portal, only from home: create the admin, a parent and a student."),
    "logout": ("Sign out", "Ends the session."),
    "home": ("Home", "Sends each person to their own start page."),
    "notifications_page": ("Notifications (bell)", "Every notice, grouped into urgent, important and information."),
    "ping": ("Stay signed in", "Used by the 'Stay signed in' button before the idle sign-out."),
    "settings_hub": ("Settings (gear icon)", "Every setting this person may change, in one place."),
    "settings_email": ("My email account (no longer offered)", "38.0: personal mailboxes are hidden from everyone (404); every email goes through the portal's shared mailbox. Mailboxes saved before are kept, unused."),
    "admin_sms": ("Paid SMS (no longer offered)", "38.0: hidden from everyone (404); text messages go through Textbelt (Sign-in codes and senders). Saved settings are kept."),
    "settings_claude": ("Claude API keys", "A parent's own key (or one per child); admins set parents' keys. Never shared between families."),
    "account": ("My account", "Name, email, description, time zone, sign-in codes."),
    "account_2fa": ("2-step sign-in set-up", "Authenticator app and recovery codes."),
    "password": ("Change password", "Change your own password: the current one is needed, except straight after signing in with a password someone set for you and asked you to change (forgotten it? Reset it by email)."),
    "help_page": ("Help", "Searchable help written for each type of user; Ask Claude if switched on."),
    "student_home": ("My desk", "What to do now, scheduled work, surprise tests, subjects, making tests, practising mistakes."),
    "find_tests": ("My tests / Find tests", "To do, scheduled and completed tests; parents search their children's tests and questions."),
    "timetable_page": ("Timetable", "What to do right now and the whole week."),
    "student_progress": ("My progress", "Simple charts, what's waiting (with filters), and what needs more work, with one-tap quizzes."),
    "parent_home": ("Overview", "Each child's latest work, what they should be doing now, notices."),
    "parent_marking": ("Evaluate work", "Download handed-in work for Claude in one Excel file, then upload the marked file back."),
    "parent_results": ("Results", "Every attempt; open one to mark it, see rough work and drawings, close unfinished work."),
    "parent_progress": ("Progress", "Each child in a tab: where the work is, then one set of filters for strengths and gaps, marks over time, recent scores, mastery by section and a marks breakdown; topics, exam plans and more detail."),
    "parent_activity": ("Activity", "When each child signed in and what they did."),
    "parent_students": ("My children", "Year, goals, practice or exam mode, missed questions coming back, passwords (typed, or random and never shown)."),
    "parent_set_test": ("Set tests", "Build a test for a child: kind, timer, practice or exam mode, opening and due dates."),
    "parent_set_test_preview": ("Test preview", "Questions, marks and minutes of the test being chosen on Set a test."),
    "parent_surprise": ("Surprise test", "Pick topics or questions and a length (10, 20, 40, 60 marks or Custom); a summary shows exactly the test before it is set."),
    "parent_surprise_preview": ("Surprise test summary", "The questions, marks, timer and subjects of the surprise test being chosen (step 4), for the parent's own children."),
    "parent_timers": ("Timers", "Default timer for each kind of test."),
    "parent_upload_eval": ("Upload marks", "Upload the marking spreadsheet (checked by the integrity guard)."),
    "parent_timetables": ("Timetables", "Make, copy, upload or photograph timetables and give them to a child."),
    "undo_page": ("My recent changes", "Undo any change you made."),
    "parent_content": ("Questions", "Every test, preview, marks per test, hide or show, delete, upload, download."),
    "parent_years": ("Years", "Switch a year, subject or topic on or off."),
    "parent_export_all": ("Download questions", "Every question, answer, mark and ID, with a sheet that briefs Claude."),
    "parent_template": ("Column guide", "Upload template with every column explained and an example row."),
    "parent_blank_template": ("New-subject template", "Empty template with a prompt for Claude."),
    "parent_blank_evaluation": ("Blank marking sheet", "Empty marking spreadsheet."),
    "admin_home": ("Admin dashboard", "Status, notices, links to every admin page."),
    "admin_users": ("Users", "Accounts, user types, links, passwords (typed, or random and never shown), renames (read-only for auditors)."),
    "parent_settings": ("Shared email and Claude", "Mail server (Gmail App Password) and the Claude key. The portal name is in General settings."),
    "parent_network": ("Network", "Address, home HTTP and HTTPS ports, the home network range, internet access (Cloudflare Tunnel or direct), the internet ports and what happens to plain HTTP from the internet."),
    "admin_security_feed": ("Security feed", "Every automatic and manual security action; mark rows reviewed or as a false positive (read-only for auditors)."),
    "admin_under_attack": ("Under attack", "Live numbers, strict and maintenance mode, the browser check, rate limits, detectors, signing everyone out and blocks (read-only for auditors)."),
    "admin_security_recovery": ("Recovery", "The recovery checklist after an attack, rotating the session key and the incident timeline (read-only for auditors)."),
    "admin_certs": ("HTTPS certificates", "The home certificate from the portal's own certificate authority, the internet certificate (Let's Encrypt or uploaded), renewal, undo and recent certificate events."),
    "admin_certs_ca": ("Download the home CA certificate", "The portal's certificate authority's public certificate, to install on the family's devices (never its key). Admins only."),
    "admin_time": ("Time", "Time zone and time servers (parents may change these too)."),
    "admin_otp": ("Sign-in codes and senders", "The four shared senders (Telegram bot, shared mailbox, ntfy server, Textbelt key) with health checks; which ways people can connect; which ways can carry sign-in codes."),
    "account_notifications": ("Notifications on my phone or by email", "Each person's own Telegram, email, ntfy app and text messages (connect, confirm, test, switch off, disconnect) and which groups of notices they get. Parents also lock their children's groups (view-only relatives see them)."),
    "parent_security": ("Security", "Sessions, lockouts, blocked accounts, how long logs are kept (read-only for auditors)."),
    "parent_firewall": ("Firewall", "Allow and block lists, traps, study hours, and where new accounts can be used."),
    "parent_firewall_bat": ("Firewall script", "Windows Firewall rules as a script."),
    "parent_firewall_windows": ("Windows firewall help", "Rules for Windows Firewall."),
    "parent_audit": ("Audit log", "Every action, tamper-evident; kept 182 days by default."),
    "parent_audit_download": ("Audit log download", "The log as a file."),
    "parent_backups": ("Backups", "Make, download, restore and delete backups."),
    "admin_offsite": ("Off-site backups", "Copies to Box, SFTP/FTP, a NAS, Google Drive or OneDrive; each destination's own result."),
    "admin_database": ("Database check", "Every link, ID and total checked."),
    "admin_versions": ("Versions", "Program versions saved for rollback; switch a test between versions of its questions."),
    "admin_errors": ("Error log", "Every error anyone saw and every background failure: time, code, message shown, technical error (sortable, searchable)."),
    "admin_errors_download": ("Error log download", "The filtered error log as CSV."),
    "admin_health": ("Health", "Backups, off-site, restore test, disk, certificate, time, email, errors, database: green, amber or red."),
    "admin_general": ("General settings", "The portal's name, the colour scheme for everyone, the 'How sure are you?' choices students see, notes about students, and the admin's own display and calendar settings."),
    "question_search": ("Search questions", "Find any question in the question bank by year, subject, topic, section, type of work, question type, marks, pictures or words, and edit it."),
    "student_attempts": ("Past attempts", "Every piece of work this student has handed in, with search and filters; only their own. Feedback is searched only while results are shown to students."),
    "jump": ("Open by ID", "Type a test ID (TST-...) or attempt ID (ATT-...) to open your own work, or, for parents, to go straight to evaluating it."),
    "parent_time": ("Time", "How long each piece of work took: overall, active and idle, with drill-down to sections and questions."),
    "work_list": ("Work list", "The work behind each pie slice and number card: to do, scheduled, in progress, waiting for evaluation, marked."),
    "parent_assignments": ("Scheduled work", "Everything set for each child; change or cancel it until it's started."),
    "student_flashcards": ("Flashcards", "Cards made from the child's own marked mistakes."),
    "parent_corrections": ("Corrections to check", "Answers a child fixed after marking: give back half the lost marks."),
    "parent_quick_mark": ("Mark one at a time", "Mark answers one by one (phone friendly, swipe to skip)."),
}

ROLE_INFO = {
    "student": ("A child. Created by an admin (or on the set-up page) and linked to their parents.",
                "Their own desk, tests, timetable, progress, account and help. They take tests (typing, choosing, rough work, drawing, flags, end early), "
                "see their own results and change their own password. They can't see other children, answers before marking, or any parent or admin page."),
    "guardian": ("A parent or guardian. Created by an admin; linked to their own children.",
                 "Everything about their own linked children: results, marking, progress, activity, set and surprise tests (timer, practice or exam mode), timetables, years and "
                 "subjects on or off, the question bank (upload, download, marks per test), timers, the portal time, Undo, and their children's passwords. Nothing about other families, "
                 "and no portal settings unless the super admin gives them admin rights."),
    "viewer": ("A relative with a view-only account (for example a grandparent). Created by an admin.",
               "Sees the progress, results and timetable of the children linked to them. Can't change anything: no tests, no marking, no timetables, no question bank, no passwords."),
    "admin": ("Portal administrator. The default admin, the set-up page or the super admin creates admins. Several admins share the same rights.",
              "Settings (email, Claude, network, HTTPS, time, sign-in codes and senders), security, firewall, audit log, backups, off-site backups, database check, error reports, "
              "question versions, and parents' and students' accounts (create, type, rename, reset passwords). Admins don't see children's work or the question bank, and can't "
              "manage other admin accounts. Upgrading and rolling back the program also need Windows administrator rights on the laptop."),
    "auditor": ("A read-only admin. Created by the super admin.", "Reads the admin dashboard, users, security, audit log, database check, versions and error reports. Can't change anything."),
    "god": ("The super admin. Switched on from the laptop only (godmode script as Windows administrator), for a limited time, with one-time details.",
            "Everything parents and admins can do, plus admin accounts: create, rename, reset, remove, give admin rights. Every action is logged and emailed; it ends after 10 idle minutes."),
}

OPERATIONS = [
    ("Take tests: type, choose options, rough work, draw, flag, hand in, end early", "student"),
    ("See own results, progress and timetable", "student"),
    ("Change own password, email, description, display and calendar choices, 2-step sign-in", "student guardian viewer admin auditor"),
    ("See children's results, progress, activity and timetable", "guardian viewer god"),
    ("Evaluate work (spreadsheet, on screen or with Claude); close unfinished work", "guardian god"),
    ("Set tests and surprise tests; choose timer and practice or exam mode", "guardian god"),
    ("Children's year, goals, mode, missed questions; reset children's passwords", "guardian god"),
    ("Timetables: make, change, upload, give to a child", "guardian god"),
    ("Question bank: upload, download for Claude, marks per test, hide, delete", "guardian god"),
    ("Switch years, subjects and topics on or off; Undo own changes", "guardian god"),
    ("Default timers; portal time zone", "guardian admin god"),
    ("Create parents and students, choose their type, rename them, reset their passwords", "admin god"),
    ("Create, rename or reset admin accounts; give admin rights", "god"),
    ("Connect own Telegram, email, ntfy app or text messages; choose which notices to get", "student guardian viewer admin auditor"),
    ("Lock a child's notification groups on", "guardian god"),
    ("Settings, network, HTTPS, sign-in codes and senders, firewall, backups, off-site backups", "admin god"),
    ("Read audit log, security, database check, versions, error reports", "admin auditor god"),
    ("Switch a test back to an earlier version of its questions", "admin god"),
    ("Upgrade or roll back the program (laptop, Windows administrator + portal admin)", "admin"),
    ("Switch on god mode (laptop, Windows administrator)", ""),
]


def make_clients(app, D, con, Client, PW="Guide-Pass-2026!"):
    """Throwaway accounts of every type (so the real accounts' fail-safe counters aren't touched), plus a god-mode session."""
    from studyportal import db, passwords, recovery
    kid = con.execute("SELECT id FROM users WHERE role = 'student' ORDER BY id LIMIT 1").fetchone()[0]
    clients = {"anon": Client(app)}
    for key, role, utype in (("student", "student", "student"), ("guardian", "parent", "guardian"), ("viewer", "parent", "viewer"), ("admin", "admin", "admin"), ("auditor", "admin", "auditor")):
        un = f"guide-{key}"
        if not con.execute("SELECT 1 FROM users WHERE username = ?", (un,)).fetchone():
            uid = con.execute("INSERT INTO users(username, name, role, pw_hash, created_at, email, description, user_type) VALUES (?,?,?,?,?,?,?,?)",
                              (un, f"Guide {key}", role, passwords.generate_password_hash(PW, D), db.now(), f"{un}@example.com", "Access guide test account", utype)).lastrowid
            if role == "parent": con.execute("INSERT INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (uid, kid, db.now()))
    con.commit()
    for key in ("student", "guardian", "viewer", "admin", "auditor"):
        cl = Client(app); cl.login(f"guide-{key}", PW); clients[key] = cl
    rp = recovery.setup(D, "guide-keeper", "Guide-Recovery-2026!"); recovery.arm(D, 15)
    gm = Client(app); gm.get(f"/{rp}"); gm.post(f"/{rp}", {"csrf": gm.csrf(f"/{rp}"), "username": "guide-keeper", "password": "Guide-Recovery-2026!"})
    gm.post(f"/{rp}", {"csrf": gm.csrf(f"/{rp}"), "act": "god"}); clients["god"] = gm
    return clients


def probe(app, clients):
    """{endpoint: {role: True/False}} for every page that can be opened without parameters."""
    from flask import url_for
    eps = sorted({r.endpoint for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments and r.endpoint != "static"})
    out = {}
    for ep in eps:
        with app.test_request_context(): url = url_for(ep)
        out[ep] = {}
        for role, cl in clients.items():
            if ep == "logout": out[ep][role] = role != "anon"; continue
            r = cl.get(url, follow=False)
            loc = r.headers.get("Location", "")
            out[ep][role] = r.status_code in (200, 204) if ep not in ("home", "setup", "login", "login_code", "login_2fa") else \
                (r.status_code == 200 or (r.status_code == 302 and "/login" not in loc and ep != "setup"))
    return out


def render(result):
    L = ["# Student Desk: who can do what", "",
         "This guide is generated from the portal itself: the test suite signs in as every type of user, opens every page and records who gets in. "
         "If the portal changes, the tests fail until this guide is regenerated (`python tests/access_guide.py`), so it always matches the portal.", "",
         "## Types of user", "", "| User | Who they are | What they can do |", "|---|---|---|"]
    for key, label in ROLES[1:]:
        who, what = ROLE_INFO[key]; L.append(f"| **{label}** | {who} | {what} |")
    L += ["", "Signed-out visitors can only open the sign-in pages (and, on a brand-new portal, the set-up page from the home network).", "",
          "## What each user can do", "", "| Operation | " + " | ".join(l for k, l in ROLES[1:]) + " |", "|---|" + "---|" * (len(ROLES) - 1)]
    for op, who in OPERATIONS:
        L.append(f"| {op} | " + " | ".join("✔" if k in who.split() else "" for k, _ in ROLES[1:]) + " |")
    L += ["", "God mode is switched on only from the laptop, by a Windows administrator running `godmode` (see the private super-admin guide).", "",
          "## Every page, and who can open it", "", "✔ = can open it; blank = refused (the attempt is logged, and repeated attempts block the account until an admin unblocks it).", ""]
    for area, eps in AREAS:
        L += [f"### {area}", "", "| Page | What it's for | " + " | ".join(l for k, l in ROLES) + " |", "|---|---|" + "---|" * len(ROLES)]
        for ep in eps:
            if ep not in result: continue
            name, what = PAGE_INFO[ep]
            L.append(f"| {name} | {what} | " + " | ".join("✔" if result[ep][k] else "" for k, _ in ROLES) + " |")
        L.append("")
    L += ["## Protections that apply to everyone", "",
          "* **Least privilege:** each account gets the lowest type that's enough; parents see only their linked children; admins see no children's work; auditors and relatives can't change anything.",
          "* **Sign-in:** strong passwords stored as peppered one-way hashes; lockout after repeated failures; 2-step sign-in required from the internet; email sign-in codes; temporary admins work only from home.",
          "* **Every request:** CSRF tokens on every form, security headers (content security policy, no framing, no sniffing), session cookies that scripts can't read, redirects only within the portal.",
          "* **Fail-safe:** refused attempts are logged; repeated ones block the account or address until an admin unblocks it; admins are alerted.",
          "* **Data:** uploads run inside the integrity guard (nothing lost, past tests unchanged, otherwise rolled back); every parent change can be undone; database rules refuse broken links; "
          "spreadsheet downloads never contain live formulas from typed text; backups daily, before changes and before upgrades; program versions kept for rollback.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(here)); sys.argv = sys.argv[:1]
    os.environ["STUDYDESK_NO_THREADS"] = "1"
    import tests.run_all as T
    from studyportal import db, recovery
    app, D = T.new_portal("guide"); T.setup_portal(app); con = db.connect(os.path.join(D, "portal.db"))
    db.set_setting(con, "susp_forbidden_max", "999", os.path.join(D, "portal.db")); con.commit()
    res = probe(app, make_clients(app, D, con, T.Client)); recovery.disarm(D)
    open(os.path.join(os.path.dirname(here), "ACCESS_GUIDE.md"), "w", encoding="utf-8").write(render(res))
    print("ACCESS_GUIDE.md written:", len(res), "pages")
