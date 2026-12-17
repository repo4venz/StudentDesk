import datetime, re
"""SQLite storage. The database lives in the data folder (see config.py) and upgrades itself in place:
new versions only ADD tables and columns, and a backup is taken before every upgrade."""
import os, sqlite3, datetime
from . import config, secure, backup, timekeeper

LATEST = 24
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT, role TEXT NOT NULL, pw_hash TEXT NOT NULL, created_at TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS subjects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, year TEXT NOT NULL DEFAULT 'Year 7', UNIQUE(name, year));
CREATE TABLE IF NOT EXISTS topics (id INTEGER PRIMARY KEY, subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE, name TEXT NOT NULL, pos INTEGER DEFAULT 0, UNIQUE(subject_id, name));
CREATE TABLE IF NOT EXISTS assessments (id INTEGER PRIMARY KEY, subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE, topic_id INTEGER REFERENCES topics(id) ON DELETE SET NULL,
  code TEXT NOT NULL, title TEXT, kind TEXT NOT NULL, time_limit INTEGER, total_marks REAL DEFAULT 0, active INTEGER DEFAULT 1, generated INTEGER DEFAULT 0, pos INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY, assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE, pos INTEGER, section TEXT, qno TEXT, qtype TEXT,
  shared TEXT, text TEXT, options TEXT, answer TEXT, marks REAL, images TEXT, extra TEXT, source_qid INTEGER);
CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY, assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE, student_id INTEGER NOT NULL, attempt_no INTEGER,
  started_at TEXT, submitted_at TEXT, status TEXT, time_spent INTEGER, score REAL, max_score REAL, eval_source TEXT, eval_status TEXT, evaluated_at TEXT, strengths TEXT, improvements TEXT, overall TEXT);
CREATE TABLE IF NOT EXISTS responses (id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE, question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  answer TEXT, answer_json TEXT, marks REAL, feedback TEXT, model_answer TEXT, UNIQUE(attempt_id, question_id));
CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY, ts TEXT, user_id INTEGER, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS notifications (id INTEGER PRIMARY KEY, ts TEXT, text TEXT, link TEXT, seen INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_q_assess ON questions(assessment_id, pos);
CREATE INDEX IF NOT EXISTS ix_att_student ON attempts(student_id, assessment_id);
CREATE INDEX IF NOT EXISTS ix_resp_attempt ON responses(attempt_id);
CREATE INDEX IF NOT EXISTS ix_act_ts ON activity(ts);
"""
# version 2: per-question timing, active time and overtime, picture sizes, API usage log
MIGRATIONS = {
    2: [("responses", "time_spent", "INTEGER DEFAULT 0"), ("attempts", "active_seconds", "INTEGER DEFAULT 0"), ("attempts", "overtime", "INTEGER DEFAULT 0"),
        ("questions", "img_dims", "TEXT"), "CREATE TABLE IF NOT EXISTS api_usage (id INTEGER PRIMARY KEY, ts TEXT, attempt_id INTEGER, ok INTEGER, detail TEXT)"],
    # version 3: several students, account security, sessions, firewall, assignments
    3: [("users", "active", "INTEGER DEFAULT 1"), ("users", "totp_secret", "TEXT"), ("users", "totp_enabled", "INTEGER DEFAULT 0"), ("users", "recovery_codes", "TEXT"),
        ("users", "failed_logins", "INTEGER DEFAULT 0"), ("users", "locked_until", "TEXT"), ("users", "last_login_at", "TEXT"), ("users", "last_login_ip", "TEXT"),
        ("users", "pw_changed_at", "TEXT"), ("users", "session_version", "INTEGER DEFAULT 1"), ("users", "must_change_pw", "INTEGER DEFAULT 0"),
        "CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, user_id INTEGER, kind TEXT DEFAULT 'user', version INTEGER, created_at TEXT, last_seen TEXT, ip TEXT, agent TEXT, revoked INTEGER DEFAULT 0)",
        "CREATE TABLE IF NOT EXISTS ip_rules (id INTEGER PRIMARY KEY, cidr TEXT NOT NULL, action TEXT NOT NULL, note TEXT, created_at TEXT, expires_at TEXT, source TEXT DEFAULT 'manual')",
        "CREATE TABLE IF NOT EXISTS login_attempts (id INTEGER PRIMARY KEY, ts TEXT, username TEXT, ip TEXT, ok INTEGER, reason TEXT)",
        "CREATE TABLE IF NOT EXISTS known_ips (user_id INTEGER, ip TEXT, first_seen TEXT, PRIMARY KEY (user_id, ip))",
        "CREATE TABLE IF NOT EXISTS assignments (id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE, due_date TEXT, note TEXT, created_at TEXT)",
        "CREATE INDEX IF NOT EXISTS ix_login_ip ON login_attempts(ip, ts)", "CREATE INDEX IF NOT EXISTS ix_sess_user ON sessions(user_id)"],
    # version 4: admin role, several parents linked to their own children, contact details, time zones
    4: [("users", "email", "TEXT"), ("users", "phone", "TEXT"), ("users", "tz", "TEXT"), ("users", "sms_enabled", "INTEGER DEFAULT 0"), ("users", "admin_rights", "INTEGER DEFAULT 0"),
        ("notifications", "student_id", "INTEGER"), ("notifications", "audience", "TEXT DEFAULT 'all'"),
        "CREATE TABLE IF NOT EXISTS parent_links (parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, created_at TEXT, PRIMARY KEY (parent_id, student_id))"],
    # version 5: school years, code delivery per person, admin-only blocks, surprise tests
    5: [("users", "year", "TEXT"), ("users", "otp_channel", "TEXT"), ("users", "otp_target", "TEXT"), ("users", "blocked", "INTEGER DEFAULT 0"), ("users", "blocked_reason", "TEXT"),
        ("users", "show_earlier_years", "INTEGER DEFAULT 1"), ("assignments", "kind", "TEXT DEFAULT 'work'"), ("assignments", "created_by", "INTEGER"),
        ("ip_rules", "until_admin", "INTEGER DEFAULT 0"), "SUBJECT_YEARS"],
    # version 6: tests set by parents can be scheduled; off-site backups
    6: [("assignments", "available_from", "TEXT"), ("assignments", "emailed", "INTEGER DEFAULT 0"), ("assessments", "made_by", "INTEGER")],
    # version 7: every account has a description (and an email address, asked for at the next sign-in)
    7: [("users", "description", "TEXT")],
    # version 8: weekly timetables for children; marker for the built-in default admin
    8: [("users", "default_account", "INTEGER DEFAULT 0"),
        "CREATE TABLE IF NOT EXISTS timetables (id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_by INTEGER, created_at TEXT, updated_at TEXT, image TEXT, note TEXT)",
        "CREATE TABLE IF NOT EXISTS timetable_blocks (id INTEGER PRIMARY KEY, timetable_id INTEGER NOT NULL REFERENCES timetables(id) ON DELETE CASCADE, day INTEGER NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, activity TEXT NOT NULL, category TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS timetable_links (student_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, timetable_id INTEGER NOT NULL REFERENCES timetables(id) ON DELETE CASCADE, set_by INTEGER, set_at TEXT)",
        "CREATE INDEX IF NOT EXISTS ix_tt_blocks ON timetable_blocks(timetable_id, day)"],
    # version 9: switch whole years, subjects and topics on or off; undo for parents' changes; user types; temporary admins
    9: [("subjects", "active", "INTEGER DEFAULT 1"), ("topics", "active", "INTEGER DEFAULT 1"), ("users", "user_type", "TEXT"), ("users", "expires_at", "TEXT"), ("users", "auto_created", "TEXT"),
        "CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY, user_id INTEGER, ts TEXT, label TEXT, inverse TEXT, undone INTEGER DEFAULT 0, undone_at TEXT)",
        "UPDATE users SET user_type = CASE role WHEN 'admin' THEN 'admin' WHEN 'parent' THEN 'guardian' ELSE 'student' END WHERE user_type IS NULL"],
    # version 10: flags for review, exam mode for practice tests, missed questions coming back; email is no longer a second-step channel
    10: [("responses", "flagged", "INTEGER DEFAULT 0"), ("attempts", "mode", "TEXT"), ("attempts", "left_page", "INTEGER DEFAULT 0"),
         ("users", "exam_strict", "INTEGER DEFAULT 1"), ("users", "repeat_mistakes", "INTEGER DEFAULT 1"),
         "UPDATE users SET otp_channel = NULL, otp_target = NULL WHERE otp_channel = 'email'",
         "UPDATE settings SET value = replace(replace(replace(value, 'email,', ''), ',email', ''), 'email', '') WHERE key = 'otp_channels'"],
    # version 11: rough work and drawings in answers; practice or exam mode chosen by parents; readable permanent IDs for subjects, topics, tests and questions
    11: [("responses", "working", "TEXT"), ("responses", "drawing", "TEXT"), ("assignments", "mode", "TEXT DEFAULT 'practice'"), ("users", "self_mode", "TEXT DEFAULT 'practice'"),
         ("subjects", "code", "TEXT"), ("topics", "code", "TEXT"), ("assessments", "uid", "TEXT"), ("questions", "uid", "TEXT")],
    # version 12: each attempt keeps the timer it started with; ending early is recorded so unfinished work can be marked
    12: [("attempts", "limit_minutes", "INTEGER"), ("attempts", "ended_early", "INTEGER DEFAULT 0"), ("attempts", "end_reason", "TEXT")],
    # version 13: each person's own email account; Claude API keys belong to a parent (or one child), never shared between families
    13: ["CREATE TABLE IF NOT EXISTS user_mail (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, host TEXT, port INTEGER, security TEXT, username TEXT, password TEXT, updated_at TEXT, set_by INTEGER)",
         "CREATE TABLE IF NOT EXISTS claude_keys (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, student_id INTEGER REFERENCES users(id) ON DELETE CASCADE, key TEXT NOT NULL, updated_at TEXT, set_by INTEGER)",
         "CREATE UNIQUE INDEX IF NOT EXISTS ux_claude_keys ON claude_keys(owner_id, COALESCE(student_id, 0))",
         "INSERT OR IGNORE INTO settings(key, value) SELECT 'claude_shared_fallback', '1' WHERE EXISTS (SELECT 1 FROM settings WHERE key = 'claude_key' AND COALESCE(value, '') != '')"],
    # version 14: notifications are sorted into urgent, important and for information
    14: [("notifications", "level", "TEXT"),
         "UPDATE notifications SET level = CASE WHEN " + " OR ".join(f"lower(text) LIKE '%{w}%'" for w in ("blocked", "locked", "problem", "error", "failed", "rolled back", "failsafe", "temporary admin", "expired", "restored", "unblock")) +
         " THEN 'urgent' WHEN " + " OR ".join(f"lower(text) LIKE '%{w}%'" for w in ("handed in", "ended", "marks", "set for", "surprise", "due", "waiting", "upgrade", "uploaded", "timetable")) + " THEN 'important' ELSE 'info' END WHERE level IS NULL"],
    # version 15: notices about upgrades, the failsafe admin and the database are for admins only
    15: ["UPDATE notifications SET audience = 'admin' WHERE text LIKE 'Upgrade:%' OR text LIKE 'Upgraded the database%' OR text LIKE 'Updated the portal%' "
         "OR text LIKE 'No admin account existed%' OR text LIKE '%failsafe admin%' OR text LIKE 'The portal was rolled back%' OR text LIKE 'Problem:%'"],
    # version 16: sign out after 30 idle minutes unless an admin chose otherwise (60 was the old default)
    16: ["UPDATE settings SET value = '30' WHERE key = 'sec_idle_minutes' AND value = '60'"],
    # version 17: audit log and error log are kept 182 days (about 6 months) unless an admin chose otherwise (365 was the old default)
    17: ["UPDATE settings SET value = '182' WHERE key = 'log_keep_days' AND value = '365'"],
    # version 18 (portal 26): how sure the child was of each answer, corrections after marking ("Fix it"), exam dates for the revision planner,
    # each person's display choices and calendar link, and Claude use counted per family
    18: [("responses", "confidence", "TEXT"), ("users", "prefs", "TEXT"), ("users", "cal_token", "TEXT"), ("api_usage", "family_id", "INTEGER"),
         "CREATE TABLE IF NOT EXISTS corrections (id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE, question_id INTEGER NOT NULL, "
         "student_id INTEGER NOT NULL, answer TEXT, state TEXT NOT NULL DEFAULT 'waiting', marks_back REAL, lost REAL, created_at TEXT, checked_by INTEGER, checked_at TEXT, UNIQUE(attempt_id, question_id))",
         "CREATE TABLE IF NOT EXISTS exams (id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, subject_id INTEGER, title TEXT NOT NULL, "
         "exam_date TEXT NOT NULL, created_by INTEGER, created_at TEXT)"],
    # version 19 (portal 30): a notice can say what it's about, so it clears itself once that's done; the old default name becomes Student Desk
    19: [("notifications", "ref", "TEXT"),
         "UPDATE settings SET value = 'Student Desk' WHERE key = 'portal_name' AND value = 'Study Desk'",
         "UPDATE settings SET value = '[Student Desk]' WHERE key = 'mail_subject_prefix' AND value = '[Study Desk]'"],
    # version 20 (portal 33): test and attempt IDs, idle time; all additive (new columns, indexes and triggers only)
    20: [("assignments", "test_id", "TEXT"), ("attempts", "attempt_id", "TEXT"), ("attempts", "test_id", "TEXT"), ("attempts", "idle_seconds", "INTEGER DEFAULT 0"),
         ("responses", "idle_seconds", "INTEGER DEFAULT 0"),
         "CREATE UNIQUE INDEX IF NOT EXISTS ux_assignments_test_id ON assignments(test_id)", "CREATE UNIQUE INDEX IF NOT EXISTS ux_attempts_attempt_id ON attempts(attempt_id)",
         "CREATE INDEX IF NOT EXISTS ix_attempts_test_id ON attempts(test_id)"],
    # version 21 (portal 35): pictures that go with an answer or mark scheme
    21: [("questions", "answer_images", "TEXT")],
    # version 22 (portal 36): 2-step sign-in at home per person, accounts waiting for activation, the sender name of personal mailboxes,
    # hashed one-time tokens (activation, email sign-in codes, password resets) and a review mark on each error-log entry. All additive.
    22: [("users", "mfa_home", "TEXT"), ("users", "pending_activation", "INTEGER DEFAULT 0"), ("users", "activated_at", "TEXT"),
         ("user_mail", "from_name", "TEXT"), ("user_mail", "secret_updated_at", "TEXT"),
         "CREATE TABLE IF NOT EXISTS one_time_tokens (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, purpose TEXT NOT NULL, "
         "token_hash TEXT NOT NULL, code_hash TEXT NOT NULL, expires_at TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, consumed_at TEXT, status TEXT DEFAULT 'active', "
         "created_at TEXT, created_ip TEXT)",
         "CREATE INDEX IF NOT EXISTS ix_ott_user ON one_time_tokens(user_id, purpose, consumed_at)", "CREATE INDEX IF NOT EXISTS ix_ott_hash ON one_time_tokens(token_hash)",
         "CREATE TABLE IF NOT EXISTS error_reviews (entry_id TEXT PRIMARY KEY, code TEXT, status TEXT NOT NULL DEFAULT 'open', reviewed_at TEXT, reviewed_by_user_id INTEGER, reviewed_by TEXT)",
         "CREATE INDEX IF NOT EXISTS ix_err_rev_code ON error_reviews(code)"],
    # version 23 (portal 37): passwords set for someone else by an admin, a parent or god mode. users.pw_random marks a random password that nobody
    # knows (the person chooses their own through the emailed link and one-time code); one_time_tokens.issued_by records who set it. The link and
    # code themselves stay hashed in one_time_tokens, as in version 22, and the forced change uses the existing users.must_change_pw. All additive.
    23: [("users", "pw_random", "INTEGER DEFAULT 0"), ("one_time_tokens", "issued_by", "INTEGER")],
    # version 24 (portal 38): a reason for every mark lost (deductions), a history of every marking (evaluations, with a snapshot of the result
    # after it), and how and by whom each answer was marked. Earlier deductions are marked superseded, never deleted. All additive.
    24: [("responses", "eval_source", "TEXT"), ("responses", "evaluated_by", "INTEGER"), ("responses", "evaluated_at", "TEXT"), ("attempts", "evaluated_by", "INTEGER"),
         "CREATE TABLE IF NOT EXISTS evaluations (id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE, source TEXT NOT NULL, "
         "by_user INTEGER, file_name TEXT, file_sha256 TEXT, score REAL, max_score REAL, snapshot TEXT, created_at TEXT, superseded_at TEXT)",
         "CREATE TABLE IF NOT EXISTS deductions (id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE, "
         "question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE, evaluation_id INTEGER REFERENCES evaluations(id) ON DELETE SET NULL, "
         "pos INTEGER DEFAULT 0, marks_lost REAL NOT NULL, reason TEXT NOT NULL, created_at TEXT, superseded_at TEXT)",
         "CREATE INDEX IF NOT EXISTS ix_deductions_resp ON deductions(attempt_id, question_id, superseded_at)",
         "CREATE INDEX IF NOT EXISTS ix_evaluations_attempt ON evaluations(attempt_id, id)",
         # R2: each person's access mode (home network only, or home and internet) and the security feed
         ("users", "access_mode", "TEXT"),
         # V38-B28 (SD-034): the time zone's UTC offset (minutes) when each moment the portal measures time from was stored (idle sign-out,
         # session age, the exam deadline), so the clocks changing for summer time neither signs a working child out nor gives a timed exam an
         # extra hour. The local times stay as they are; rows from before 38.0 have no offset and are measured as before.
         ("sessions", "created_tzoff", "INTEGER"), ("sessions", "seen_tzoff", "INTEGER"), ("attempts", "started_tzoff", "INTEGER"),
         "CREATE TABLE IF NOT EXISTS security_events (id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, severity TEXT, ip TEXT, user_id INTEGER, detail TEXT, action TEXT, "
         "auto INTEGER DEFAULT 1, dedup_key TEXT, repeats INTEGER DEFAULT 1, last_ts TEXT, reviewed_by INTEGER, reviewed_at TEXT, review_note TEXT)",
         "CREATE INDEX IF NOT EXISTS ix_security_events_ts ON security_events(ts)",
         "CREATE INDEX IF NOT EXISTS ix_security_events_dedup ON security_events(dedup_key, ts)",
         # access modes after the upgrade keep today's behaviour (D38-10): students follow student_internet, parents fw_parent_home_only,
         # admins and auditors keep the internet (still with the authenticator); default and temporary admins are home only anyway
         "UPDATE users SET access_mode = CASE "
         "WHEN role = 'student' THEN (CASE WHEN COALESCE((SELECT value FROM settings WHERE key = 'student_internet'), '1') = '1' THEN 'internet' ELSE 'home' END) "
         "WHEN role = 'parent' THEN (CASE WHEN COALESCE((SELECT value FROM settings WHERE key = 'fw_parent_home_only'), '0') = '1' THEN 'home' ELSE 'internet' END) "
         "WHEN default_account = 1 OR auto_created = 1 THEN 'home' ELSE 'internet' END WHERE access_mode IS NULL",
         # on an upgraded portal the old switches become the defaults for new accounts; a new install starts with home only (DEFAULTS)
         "INSERT OR IGNORE INTO settings(key, value) SELECT 'new_access_student', CASE WHEN COALESCE((SELECT value FROM settings WHERE key = 'student_internet'), '1') = '1' "
         "THEN 'internet' ELSE 'home' END WHERE EXISTS (SELECT 1 FROM users)",
         "INSERT OR IGNORE INTO settings(key, value) SELECT 'new_access_parent', CASE WHEN COALESCE((SELECT value FROM settings WHERE key = 'fw_parent_home_only'), '0') = '1' "
         "THEN 'home' ELSE 'internet' END WHERE EXISTS (SELECT 1 FROM users)",
         # every new account gets the default for its role, whichever page made it
         "CREATE TRIGGER IF NOT EXISTS users_access_default AFTER INSERT ON users WHEN NEW.access_mode IS NULL BEGIN "
         "UPDATE users SET access_mode = CASE WHEN NEW.role = 'student' THEN COALESCE((SELECT value FROM settings WHERE key = 'new_access_student'), 'home') "
         "WHEN NEW.role = 'parent' THEN COALESCE((SELECT value FROM settings WHERE key = 'new_access_parent'), 'home') "
         "ELSE COALESCE((SELECT value FROM settings WHERE key = 'new_access_admin'), 'home') END WHERE id = NEW.id; END",
         # B10: migration 19 renamed the subject prefix under a key the portal never reads; the portal reads email_prefix
         "UPDATE settings SET value = '[Student Desk]' WHERE key = 'email_prefix' AND value = '[Study Desk]'",
         # D38-12: automatic bans escalate (15 minutes, 1 hour, 24 hours) instead of lasting until an admin removes them; the old default
         # ('1', stored at install) moves to the new one, and an admin can still make any single ban permanent on Under attack
         "UPDATE settings SET value = '0' WHERE key = 'fw_block_until_admin' AND value = '1'",
         # R3: the four notification channels (studyportal/channels.py). Destinations that must be read to send are sealed (AES-256-GCM);
         # codes and links stay hashed in one_time_tokens (meta says what a code is for, never a secret). Email addresses saved before 38.0
         # count as verified (D38-17); notices remember their group.
         ("users", "email_verified", "INTEGER DEFAULT 0"), ("one_time_tokens", "meta", "TEXT"), ("notifications", "grp", "TEXT"),
         "UPDATE users SET email_verified = 1 WHERE COALESCE(email, '') != ''",
         # a new or changed address must be confirmed before notices go to it (D38-17); whoever changed it, by whatever page
         "CREATE TRIGGER IF NOT EXISTS users_email_unverified AFTER UPDATE OF email ON users WHEN COALESCE(NEW.email, '') != COALESCE(OLD.email, '') "
         "BEGIN UPDATE users SET email_verified = 0 WHERE id = NEW.id; END",
         "CREATE TABLE IF NOT EXISTS user_channels (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, channel TEXT NOT NULL, "
         "enabled INTEGER DEFAULT 0, verified INTEGER DEFAULT 0, dest TEXT, dest_hint TEXT, verified_at TEXT, created_at TEXT, updated_at TEXT, last_ok_at TEXT, last_error TEXT, "
         "UNIQUE(user_id, channel))",
         "CREATE TABLE IF NOT EXISTS notification_prefs (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, group_key TEXT NOT NULL, enabled INTEGER DEFAULT 1, "
         "locked_by INTEGER, updated_at TEXT, PRIMARY KEY(user_id, group_key))",
         "CREATE TABLE IF NOT EXISTS channel_sends (id INTEGER PRIMARY KEY, ts TEXT, user_id INTEGER, channel TEXT, group_key TEXT, severity TEXT, ok INTEGER, info TEXT, free INTEGER DEFAULT 0)",
         "CREATE INDEX IF NOT EXISTS ix_channel_sends_day ON channel_sends(channel, ts)",
         # people who chose Telegram, ntfy or Textbelt for sign-in codes before 38.0 keep that choice (their destination is sealed on first use)
         "INSERT OR IGNORE INTO settings(key, value) SELECT 'channels_on', 'telegram,email,ntfy,sms_textbelt' WHERE EXISTS (SELECT 1 FROM users)"],
}
DEFAULTS = {"portal_name": "Student Desk", "claude_model": "claude-sonnet-5-5", "claude_auto": "0", "claude_key": "", "claude_key_source": "stored", "claude_daily_cap": "20",
            "show_results": "1", "smtp_host": "smtp.gmail.com", "smtp_port": "587", "smtp_security": "starttls", "smtp_verify": "1", "smtp_user": "", "smtp_password": "",
            "smtp_from": "", "parent_email": "", "email_attach": "1", "portal_url": "",
            "bind_host": "0.0.0.0", "port": "5000", "https": "0", "cert_file": "", "key_file": "",
            "internet_mode": "off", "public_host": "", "public_port": "", "duckdns_domain": "", "duckdns_token": "", "duckdns_status": "", "trust_proxy": "0",
            "portal_fqdn": "", "fqdn_redirect": "0", "allowed_hosts_extra": "",
            "fw_enabled": "1", "fw_mode": "open", "fw_rate_per_min": "300", "fw_login_max_fail": "5", "fw_ban_minutes": "60", "fw_traps": "1", "fw_host_check": "1",
            "fw_parent_home_only": "0", "student_internet": "1", "student_from": "00:00", "student_to": "23:59", "student_days": "0123456",
            "sec_idle_minutes": "30", "sec_session_hours": "24", "sec_2fa_required": "1", "sec_lock_after": "10", "sec_lock_minutes": "15",
            "alert_new_device": "1", "alert_lockout": "1", "alert_ban": "1", "alert_security_change": "1", "weekly_report": "1", "weekly_report_week": "",
            "log_keep_days": "182",
            "time_tz": "Europe/London", "time_extra_zones": "Asia/Kolkata", "ntp_enabled": "1", "ntp_apply": "1", "ntp_offset": "0", "ntp_last": "", "ntp_report": "",
            "ntp_servers": "ntp1.npl.co.uk, ntp4.npl.co.uk, ntp5.npl.co.uk, time.nist.gov, ptbtime1.ptb.de",
            "sms_enabled": "0", "sms_provider": "twilio", "sms_twilio_sid": "", "sms_twilio_token": "", "sms_twilio_from": "", "sms_webhook_url": "", "sms_webhook_secret": "",
            "default_year": "Year 7", "fw_block_until_admin": "0", "susp_forbidden_max": "5", "susp_2fa_max": "5",
            "otp_channels": "email,telegram,ntfy,textbelt", "telegram_bot_token": "", "ntfy_server": "https://ntfy.sh", "textbelt_key": "textbelt",
            "help_claude": "0", "help_claude_daily": "20", "confidence_states": "sure:Sure,unsure:Not sure,guess:Guess",
            # 38.0 R2: the home network range, the tunnel listener, the browser check, rate limits, detectors, strict and maintenance modes
            "home_cidrs": "192.168.0.0/16", "tunnel_port": "5081", "pow_internet": "1", "pow_home": "0", "rl_enabled": "1", "sec_strict": "0", "sec_maintenance": "0",
            "det_guess_ip": "1", "det_stuffing": "1", "det_account": "1", "det_probe": "1", "det_violations": "1",
            "new_access_student": "home", "new_access_parent": "home", "new_access_admin": "home",
            "alert_min_minutes": "10", "channels_on": "telegram,email,ntfy,sms_textbelt", "notify_channels": "1", "ntfy_token": "", "telegram_bot_username": "",
            "telegram_webhook_secret": "", "telegram_webhook_url": "", "channel_aes_key": "", "textbelt_free_per_day": "1", "offsite_require_encryption": "1", "offsite_sftp_hostkey": "", "breach_check": "1",
            "email_login": "1",
            "offsite_mode": "multi", "offsite_folder": "", "offsite_time": "02:00", "offsite_keep": "14", "offsite_encrypt": "1", "offsite_passphrase": "",
            "offsite_last": "", "offsite_status": "", "gdrive_client_id": "", "gdrive_client_secret": "", "gdrive_refresh": "", "gdrive_folder": "StudentDesk backups", "gdrive_folder_id": "",
            "smtp_from_name": "", "sec_2fa_home": "skip", "offsite_onedrive_last_error": "", "offsite_onedrive_last_error_at": "", "offsite_gdrive_last_error": "", "offsite_gdrive_last_error_at": "",
            "acme_domain": "", "acme_email": "", "acme_method": "dns", "acme_staging": "1", "acme_port80": "0", "acme_auto": "1", "acme_status": "", "acme_log": "",
            # HTTPS work (D2 to D8): home HTTP and HTTPS ports, the internet ports and plain-HTTP policy, the two certificate slots, the home CA, Cloudflare DNS
            "home_https_port": "", "home_redirect": "0", "home_cert_source": "", "home_cert_auto": "1", "home_ca_pass": "",
            "internet_http_port": "80", "internet_https_port": "443", "internet_http": "redirect", "internet_http_allowed_at": "",
            "internet_cert_file": "", "internet_key_file": "", "internet_cert_source": "", "tunnel_https": "0", "cf_dns_token": "", "cert_alerts": "", "cert_status": ""}
SECRET_KEYS = {"home_ca_pass", "cf_dns_token", "channel_aes_key", "ntfy_token", "telegram_webhook_secret", "offsite_onedrive_refresh", "offsite_pass_onedrive", "offsite_pass_box", "offsite_pass_remote", "offsite_pass_smb", "offsite_pass_gdrive", "offsite_pass_folder", "offsite_box_client_secret", "offsite_remote_password", "offsite_smb_password", "claude_key", "smtp_password", "duckdns_token", "sms_twilio_token", "sms_webhook_secret", "telegram_bot_token", "textbelt_key", "offsite_passphrase", "gdrive_client_secret", "gdrive_refresh", "offsite_onedrive_device"}

def parse_now():
    """Now, as a naive datetime in the same form the database stores."""
    return datetime.datetime.fromisoformat(now()[:19].replace("T", " "))


def now():
    """The portal's time: corrected against national time servers and in the portal's time zone."""
    return timekeeper.now().isoformat(sep=" ")

def data_dir_of(path): return os.path.dirname(os.path.abspath(path))

def connect(path=None):
    con = sqlite3.connect(path or config.paths()["db"], timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON"); con.execute("PRAGMA journal_mode = WAL")
    return con

def begin_write(con):
    """Takes the write lock now (BEGIN IMMEDIATE, which waits like any write) unless a transaction is already open. Use it before a
    SAVEPOINT that reads and then writes: a savepoint opened outside a transaction starts a read transaction, and SQLite refuses its
    first write at once ("database is locked", no waiting) if another request committed in between (SD-009)."""
    if not con.in_transaction: con.execute("BEGIN IMMEDIATE")

def _columns(con, table): return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}

KEEP_TABLES = ("users", "settings", "subjects", "topics", "assessments", "questions", "attempts", "responses", "activity", "notifications", "user_channels", "notification_prefs", "channel_sends",
               "sessions", "ip_rules", "login_attempts", "known_ips", "assignments", "parent_links", "api_usage", "timetables", "timetable_blocks", "timetable_links", "journal", "user_mail", "claude_keys", "one_time_tokens", "error_reviews",
              "corrections", "exams", "evaluations", "deductions", "security_events")

def table_counts(con):
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in KEEP_TABLES if t in have}

def subject_years(con, default_year):
    cols = _columns(con, "subjects")
    if "year" in cols: return
    con.commit(); con.execute("PRAGMA foreign_keys = OFF")
    con.executescript(f"""
        BEGIN;
        CREATE TABLE subjects_new (id INTEGER PRIMARY KEY, name TEXT NOT NULL, year TEXT NOT NULL DEFAULT '{default_year}', UNIQUE(name, year));
        INSERT INTO subjects_new(id, name, year) SELECT id, name, '{default_year}' FROM subjects;
        DROP TABLE subjects;
        ALTER TABLE subjects_new RENAME TO subjects;
        COMMIT;""")
    con.execute("PRAGMA foreign_keys = ON")
    bad = con.execute("PRAGMA foreign_key_check").fetchall()
    if bad: raise RuntimeError(f"Subject year upgrade failed its check: {bad[:3]}")

def init(path=None):
    """Create or upgrade the database. Returns notes about anything that happened."""
    path = path or config.paths()["db"]; d = data_dir_of(path); notes = []
    config.ensure_dirs(d)
    r = backup.apply_pending_restore(d)
    if r: notes.append(r)
    existed = os.path.exists(path)
    con = connect(path)
    has_tables = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone() is not None
    ver = con.execute("PRAGMA user_version").fetchone()[0]
    if has_tables and ver == 0: ver = 1                      # a version-1 database
    if ver > LATEST:
        con.close()
        raise RuntimeError(f"This data folder was used by a newer version of the portal (database version {ver}; this program understands up to {LATEST}). "
                           "Install the newer version again, or restore an older backup. Nothing was changed.")
    before = table_counts(con) if (existed and has_tables and ver < LATEST) else None
    pre_backup = None
    if existed and has_tables and ver < LATEST:
        con.close(); bk = backup.make_backup(d, f"before-update-to-v{LATEST}"); con = connect(path); pre_backup = bk
        notes.append(f"Upgraded the database from version {ver} to {LATEST}. A backup was saved first: {os.path.basename(bk or '')}")
    con.executescript(SCHEMA)
    for v in range(max(ver, 1) + 1, LATEST + 1):
        for step in MIGRATIONS.get(v, []):
            if isinstance(step, tuple):
                t, c, typ = step
                if c not in _columns(con, t): con.execute(f"ALTER TABLE {t} ADD COLUMN {c} {typ}")
            elif step == "SUBJECT_YEARS": subject_years(con, "Year 7")
            else: con.execute(step)
    if not has_tables:
        for v in range(2, LATEST + 1):
            for step in MIGRATIONS.get(v, []):
                if isinstance(step, tuple):
                    t, c, typ = step
                    if c not in _columns(con, t): con.execute(f"ALTER TABLE {t} ADD COLUMN {c} {typ}")
                elif step == "SUBJECT_YEARS": subject_years(con, "Year 7")
                else: con.execute(step)
    for step in MIGRATIONS.get(LATEST, []):                      # columns added to this version's step during its development reach a data folder already on it
        if isinstance(step, tuple) and step[1] not in _columns(con, step[0]): con.execute(f"ALTER TABLE {step[0]} ADD COLUMN {step[1]} {step[2]}")
    if existed and has_tables and ver < 5:
        con.execute("UPDATE users SET year = 'Year 7' WHERE role = 'student' AND year IS NULL")
        notes.append("Version 5: subjects now belong to a school year. Existing subjects and students were put in Year 7; change a child's year on My children.")
    backfill_image_sizes(con, os.path.join(d, "media"))
    if "test_id" in _columns(con, "assignments") and "attempt_id" in _columns(con, "attempts"):      # test and attempt IDs: triggers for new rows, and a safe backfill
        from . import ids as _ids
        for trg in _ids.TRIGGERS: con.execute(trg)
        filled = _ids.ensure(con, datetime.date.today().strftime("%Y%m%d"))
        if filled and existed: notes.append(f"Version 33: gave {filled} existing pieces of work and attempts their test and attempt IDs.")
    if existed and has_tables and ver < 4:
        # version 4 brings separate admin and parent roles; keep existing parents working as before
        con.execute("UPDATE users SET admin_rights = 1 WHERE role = 'parent'")
        for p in con.execute("SELECT id FROM users WHERE role = 'parent'").fetchall():
            for st in con.execute("SELECT id FROM users WHERE role = 'student'").fetchall():
                con.execute("INSERT OR IGNORE INTO parent_links(parent_id, student_id, created_at) VALUES (?, ?, ?)", (p[0], st[0], now()))
        notes.append("Version 4: parents are now linked to their own children. Your existing parent account keeps admin rights and is linked to every student. Create a separate admin account under Admin > Users if you like.")
    if before is not None:
        after = table_counts(con); lost = {t: (n, after.get(t, 0)) for t, n in before.items() if after.get(t, 0) < n}
        if lost:
            con.rollback(); con.close()
            if pre_backup:
                backup.stage_restore(d, open(pre_backup, "rb").read()); backup.apply_pending_restore(d)
            raise RuntimeError(f"The upgrade would have lost data {lost}, so it was undone and the previous data restored. Please report this; nothing was lost.")
    con.execute(f"PRAGMA user_version = {LATEST}")
    for k, v in DEFAULTS.items():
        con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    for k in SECRET_KEYS:                                      # encrypt any plain secrets left by version 1
        row = con.execute("SELECT value FROM settings WHERE key = ?", (k,)).fetchone()
        if row and row[0] and not row[0].startswith(("dpapi:", "fernet:", "plain:")):
            con.execute("UPDATE settings SET value = ? WHERE key = ?", (secure.protect(row[0], d), k))
    con.commit(); con.close()
    return notes

def backfill_image_sizes(con, media_dir):
    """Questions added before version 2 don't know their picture sizes; read them from the picture files."""
    import json, re
    from .content import image_size
    rows = con.execute("SELECT id, images, extra FROM questions WHERE img_dims IS NULL AND (COALESCE(images, '') != '' OR extra LIKE '%img:%')").fetchall()
    cache = {}
    for r in rows:
        names = [n for n in (r["images"] or "").split(";") if n] + re.findall(r"img:([^\s|]+)", r["extra"] or "")
        dims = {}
        for n in names:
            if n not in cache:
                fp = os.path.join(media_dir, n)
                cache[n] = image_size(open(fp, "rb").read(64 * 1024)) if os.path.exists(fp) else None
            if cache[n]: dims[n] = cache[n]
        con.execute("UPDATE questions SET img_dims = ? WHERE id = ?", (json.dumps(dims), r["id"]))

def get_settings(con, path=None):
    d = data_dir_of(path or config.paths()["db"])
    raw = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM settings")}
    s = dict(DEFAULTS); s.update(raw)
    for k in SECRET_KEYS:
        s[k + "_method"] = secure.method(raw.get(k, ""))
        s[k] = secure.reveal(raw.get(k, ""), d)
    if s.get("claude_key_source") == "env":
        s["claude_key"] = os.environ.get("ANTHROPIC_API_KEY", "")
    return s

def set_setting(con, key, value, path=None):
    if key in SECRET_KEYS and value:
        value = secure.protect(value, data_dir_of(path or config.paths()["db"]))
    con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

def log(con, user_id, action, detail=""):
    con.execute("INSERT INTO activity(ts, user_id, action, detail) VALUES (?, ?, ?, ?)", (now(), user_id, action, detail))

URGENT_WORDS = ("blocked", "locked", "problem", "error", "failed", "rolled back", "failsafe", "temporary admin", "expired", "restored", "unblock")
IMPORTANT_WORDS = ("handed in", "ended", "marks", "set for", "surprise", "due", "waiting", "upgrade", "uploaded", "timetable")

def note_level(text):
    t = (text or "").lower()
    return "urgent" if any(w in t for w in URGENT_WORDS) else ("important" if any(w in t for w in IMPORTANT_WORDS) else "info")

NOTIFY_HOOK = None              # 38.0 (R3): studyportal/channels.on_notice sends each notice to the recipients' channels


def notify(con, text, link="", student_id=None, audience="all", level=None, ref=None):
    """audience: 'all', 'parents' (only parents linked to student_id) or 'admin'. level: urgent, important or info (worked out from the text if not given).
    ref says what the notice is about (asg:ID, corr:ID, err:ID, restore, offsite), so it can clear itself once that's done."""
    cols = [r[1] for r in con.execute("PRAGMA table_info(notifications)")]
    if "ref" in cols:
        nid = con.execute("INSERT INTO notifications(ts, text, link, student_id, audience, level, ref) VALUES (?, ?, ?, ?, ?, ?, ?)", (now(), text, link, student_id, audience, level or note_level(text), ref)).lastrowid
    else: nid = con.execute("INSERT INTO notifications(ts, text, link, student_id, audience, level) VALUES (?, ?, ?, ?, ?, ?)", (now(), text, link, student_id, audience, level or note_level(text))).lastrowid
    if NOTIFY_HOOK and "grp" in cols:
        try: NOTIFY_HOOK(con, text, link, student_id, audience, level, ref, note_id=nid)
        except Exception: pass

def subject_id(con, name, year="Year 7"):
    year = (year or "Year 7").strip()
    r = con.execute("SELECT id FROM subjects WHERE name = ? AND year = ?", (name, year)).fetchone()
    if r: return r["id"]
    return con.execute("INSERT INTO subjects(name, year) VALUES (?, ?)", (name, year)).lastrowid

def topic_id(con, sid, name):
    if not name: return None
    r = con.execute("SELECT id FROM topics WHERE subject_id = ? AND name = ?", (sid, name)).fetchone()
    if r: return r["id"]
    pos = con.execute("SELECT COALESCE(MAX(pos), 0) + 1 FROM topics WHERE subject_id = ?", (sid,)).fetchone()[0]
    return con.execute("INSERT INTO topics(subject_id, name, pos) VALUES (?, ?, ?)", (sid, name, pos)).lastrowid

def recompute_attempt(con, attempt_id):
    """Recalculate score; mark the attempt evaluated when every question has marks."""
    rows = con.execute("SELECT q.marks AS max, r.marks AS got FROM questions q JOIN attempts a ON a.assessment_id = q.assessment_id "
                       "LEFT JOIN responses r ON r.question_id = q.id AND r.attempt_id = a.id WHERE a.id = ?", (attempt_id,)).fetchall()
    mx = sum((r["max"] or 0) for r in rows); got = sum((r["got"] or 0) for r in rows if r["got"] is not None)
    complete = all(r["got"] is not None for r in rows) and len(rows) > 0
    con.execute("UPDATE attempts SET score = ?, max_score = ? WHERE id = ?", (got if complete else None, mx, attempt_id))
    return complete, got, mx

def recompute_assessment(con, assessment_id):
    total = con.execute("SELECT COALESCE(SUM(marks), 0) FROM questions WHERE assessment_id = ?", (assessment_id,)).fetchone()[0]
    con.execute("UPDATE assessments SET total_marks = ? WHERE id = ?", (total, assessment_id))
    for a in con.execute("SELECT id, status FROM attempts WHERE assessment_id = ?", (assessment_id,)).fetchall():
        complete, got, mx = recompute_attempt(con, a["id"])
        if a["status"] == "submitted" and complete:
            con.execute("UPDATE attempts SET status = 'evaluated', evaluated_at = COALESCE(evaluated_at, ?) WHERE id = ?", (now(), a["id"]))
    return total


# ---------------------------------------------------------------- permanent IDs, references and checks (version 11)
# Every link between tables, checked by the database itself (foreign keys where the table has them, triggers where it doesn't).
RELS = [("topics", "subject_id", "subjects", "cascade"), ("assessments", "subject_id", "subjects", "cascade"), ("assessments", "topic_id", "topics", "null"),
        ("questions", "assessment_id", "assessments", "cascade"), ("attempts", "assessment_id", "assessments", "cascade"), ("attempts", "student_id", "users", "cascade"),
        ("responses", "attempt_id", "attempts", "cascade"), ("responses", "question_id", "questions", "cascade"), ("assignments", "assessment_id", "assessments", "cascade"),
        ("assignments", "student_id", "users", "cascade"), ("parent_links", "parent_id", "users", "cascade"), ("parent_links", "student_id", "users", "cascade"),
        ("timetable_blocks", "timetable_id", "timetables", "cascade"), ("timetable_links", "student_id", "users", "cascade"), ("timetable_links", "timetable_id", "timetables", "cascade"),
        ("evaluations", "attempt_id", "attempts", "cascade"), ("deductions", "attempt_id", "attempts", "cascade"), ("deductions", "question_id", "questions", "cascade")]
KIND_ABBR = "CASE {k} WHEN 'Quiz' THEN 'QZ' WHEN 'Homework' THEN 'HW' WHEN 'Activity' THEN 'AC' WHEN 'Practice Test' THEN 'PT' WHEN 'Surprise Test' THEN 'ST' ELSE 'TS' END"
SUBJ_BASE = "'Y' || replace(replace(NEW.year, 'Year ', ''), ' ', '') || '-' || upper(substr(replace(NEW.name, ' ', ''), 1, 3))"

def _subject_code(year, name):
    return "Y" + re.sub(r"\D", "", year or "") + "-" + (re.sub(r"[^A-Za-z]", "", name or "X").upper()[:3] or "X")

def ensure_keys(con):
    """Gives every subject, topic, test and question a readable permanent ID, and makes the database check every link. Safe to run at every start."""
    used = {r[0] for r in con.execute("SELECT code FROM subjects WHERE code IS NOT NULL")}
    for r in con.execute("SELECT id, year, name FROM subjects WHERE code IS NULL ORDER BY id").fetchall():
        c = _subject_code(r["year"], r["name"]); c = c if c not in used else f"{c}-{r['id']}"; used.add(c)
        con.execute("UPDATE subjects SET code = ? WHERE id = ?", (c, r["id"]))
    con.execute("UPDATE topics SET code = (SELECT s.code FROM subjects s WHERE s.id = topics.subject_id) || '-T' || printf('%03d', id) WHERE code IS NULL")
    con.execute("UPDATE assessments SET uid = CASE WHEN generated = 1 THEN 'GEN-' || printf('%06d', id) ELSE (SELECT s.code FROM subjects s WHERE s.id = assessments.subject_id) || '-' || "
                + KIND_ABBR.format(k="kind") + " || '-' || id END WHERE uid IS NULL")
    con.execute("UPDATE questions SET uid = (SELECT s.code FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = questions.assessment_id) || '-Q' || printf('%05d', id) WHERE uid IS NULL AND source_qid IS NULL")
    con.execute("UPDATE questions SET uid = (SELECT o.uid FROM questions o WHERE o.id = questions.source_qid) WHERE uid IS NULL AND source_qid IS NOT NULL")
    con.execute("UPDATE questions SET uid = 'Q' || printf('%06d', id) WHERE uid IS NULL")
    trig = [
        f"CREATE TRIGGER IF NOT EXISTS id_subjects AFTER INSERT ON subjects WHEN NEW.code IS NULL BEGIN UPDATE subjects SET code = {SUBJ_BASE} || CASE WHEN EXISTS (SELECT 1 FROM subjects o WHERE o.code = {SUBJ_BASE} AND o.id != NEW.id) THEN '-' || NEW.id ELSE '' END WHERE id = NEW.id; END",
        "CREATE TRIGGER IF NOT EXISTS id_topics AFTER INSERT ON topics WHEN NEW.code IS NULL BEGIN UPDATE topics SET code = (SELECT code FROM subjects WHERE id = NEW.subject_id) || '-T' || printf('%03d', NEW.id) WHERE id = NEW.id; END",
        "CREATE TRIGGER IF NOT EXISTS id_assessments AFTER INSERT ON assessments WHEN NEW.uid IS NULL BEGIN UPDATE assessments SET uid = CASE WHEN NEW.generated = 1 THEN 'GEN-' || printf('%06d', NEW.id) "
        "ELSE (SELECT code FROM subjects WHERE id = NEW.subject_id) || '-' || " + KIND_ABBR.format(k="NEW.kind") + " || '-' || NEW.id END WHERE id = NEW.id; END",
        "CREATE TRIGGER IF NOT EXISTS id_questions AFTER INSERT ON questions WHEN NEW.uid IS NULL BEGIN UPDATE questions SET uid = COALESCE((SELECT uid FROM questions WHERE id = NEW.source_qid), "
        "(SELECT s.code FROM assessments x JOIN subjects s ON s.id = x.subject_id WHERE x.id = NEW.assessment_id) || '-Q' || printf('%05d', NEW.id)) WHERE id = NEW.id; END"]
    for child, col, parent, on_delete in RELS:
        if any(fk["from"] == col and fk["table"] == parent for fk in con.execute(f"PRAGMA foreign_key_list({child})")): continue      # the table already has a real foreign key
        msg = f"{child}.{col} must point to an existing {parent[:-1]}"
        trig += [f"CREATE TRIGGER IF NOT EXISTS fk_{child}_{col}_i BEFORE INSERT ON {child} WHEN NEW.{col} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {parent} WHERE id = NEW.{col}) BEGIN SELECT RAISE(ABORT, '{msg}'); END",
                 f"CREATE TRIGGER IF NOT EXISTS fk_{child}_{col}_u BEFORE UPDATE OF {col} ON {child} WHEN NEW.{col} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {parent} WHERE id = NEW.{col}) BEGIN SELECT RAISE(ABORT, '{msg}'); END",
                 f"CREATE TRIGGER IF NOT EXISTS fk_{child}_{col}_d AFTER DELETE ON {parent} BEGIN " + (f"UPDATE {child} SET {col} = NULL WHERE {col} = OLD.id;" if on_delete == "null" else f"DELETE FROM {child} WHERE {col} = OLD.id;") + " END"]
    # every account has a user type (least privilege): the default for its role unless one was chosen
    con.execute("UPDATE users SET user_type = CASE role WHEN 'admin' THEN 'admin' WHEN 'parent' THEN 'guardian' WHEN 'student' THEN 'student' ELSE role END WHERE user_type IS NULL")
    trig.append("CREATE TRIGGER IF NOT EXISTS default_user_type AFTER INSERT ON users WHEN NEW.user_type IS NULL BEGIN UPDATE users SET user_type = CASE NEW.role WHEN 'admin' THEN 'admin' "
                "WHEN 'parent' THEN 'guardian' WHEN 'student' THEN 'student' ELSE NEW.role END WHERE id = NEW.id; END")
    for t in trig: con.execute(t)
    for ix in ("CREATE INDEX IF NOT EXISTS ix_subjects_year ON subjects(year, name)", "CREATE INDEX IF NOT EXISTS ix_assess_part ON assessments(subject_id, topic_id, kind, active)",
               "CREATE INDEX IF NOT EXISTS ix_questions_uid ON questions(uid)", "CREATE INDEX IF NOT EXISTS ix_questions_asmt ON questions(assessment_id, pos)",
               "CREATE INDEX IF NOT EXISTS ix_attempts_student ON attempts(student_id, status)", "CREATE INDEX IF NOT EXISTS ix_responses_attempt ON responses(attempt_id, question_id)",
               "CREATE UNIQUE INDEX IF NOT EXISTS ux_subject_code ON subjects(code)", "CREATE UNIQUE INDEX IF NOT EXISTS ux_topic_code ON topics(code)",
               "CREATE UNIQUE INDEX IF NOT EXISTS ux_assessment_uid ON assessments(uid)"):
        con.execute(ix)
    try: con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_subject_year_name ON subjects(year, name)")
    except sqlite3.IntegrityError: pass                    # reported by check()
    con.commit()

def check(con):
    """A health check of the whole database: every link, every ID, every total. Returns problems in plain words."""
    probs, stats = [], {}
    r = con.execute("PRAGMA integrity_check").fetchone()[0]
    if r != "ok": probs.append(f"The database file reports damage: {r}")
    fk = con.execute("PRAGMA foreign_key_check").fetchall()
    if fk: probs.append(f"{len(fk)} row(s) point to something that no longer exists (database rules).")
    for child, col, parent, _ in RELS:
        n = con.execute(f"SELECT COUNT(*) FROM {child} WHERE {col} IS NOT NULL AND {col} NOT IN (SELECT id FROM {parent})").fetchone()[0]
        if n: probs.append(f"{n} {child} row(s) point to a missing {parent[:-1]} ({child}.{col}).")
    for t, c in (("subjects", "code"), ("topics", "code"), ("assessments", "uid"), ("questions", "uid")):
        n = con.execute(f"SELECT COUNT(*) FROM {t} WHERE {c} IS NULL").fetchone()[0]
        if n: probs.append(f"{n} {t} without a permanent ID.")
    d = con.execute("SELECT COUNT(*) FROM (SELECT year, name FROM subjects GROUP BY year, name HAVING COUNT(*) > 1)").fetchone()[0]
    if d: probs.append(f"{d} subject name(s) appear twice in the same year.")
    n = con.execute("SELECT COUNT(*) FROM assessments x WHERE abs(COALESCE(x.total_marks, 0) - (SELECT COALESCE(SUM(marks), 0) FROM questions q WHERE q.assessment_id = x.id)) > 0.001").fetchone()[0]
    if n: probs.append(f"{n} test(s) whose total marks don't match their questions.")
    n = con.execute("SELECT COUNT(*) FROM (SELECT q.uid FROM questions q JOIN assessments x ON x.id = q.assessment_id WHERE x.active = 1 AND x.generated = 0 GROUP BY q.uid HAVING COUNT(*) > 1)").fetchone()[0]
    stats.update(shared_questions=n)
    for t in ("subjects", "topics", "assessments", "questions", "attempts", "responses"): stats[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    return {"ok": not probs, "problems": probs, "stats": stats}
