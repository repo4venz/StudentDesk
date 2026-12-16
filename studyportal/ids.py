"""Human-readable IDs for scheduled work and attempts: TST-20261214-A7K2 and ATT-20261214-M9P4.
Case-insensitive (always stored in capitals), no look-alike characters (no 0, O, 1 or I), unique (checked before use).
New rows get their IDs from database triggers, so every page that schedules or starts work is covered; ensure() fills any gaps."""
import re, secrets

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PATTERN = re.compile(r"^(TST|ATT)-([0-9]{8})-([A-Z0-9]{4})$")
TYPE_CODES = {"Practice Test": "TST", "Quiz": "QUZ", "Homework": "HWK", "Activity": "ACT", "Surprise Test": "SUR", "Practice": "PRC"}


def _suffix(): return "".join(secrets.choice(ALPHABET) for _ in range(4))


def _day(ts):
    d = re.sub(r"[^0-9]", "", str(ts or ""))[:8]
    return d if len(d) == 8 else None


def normalise(text):
    """What a person typed, tidied: capitals, no spaces; None unless it looks like a test or attempt ID."""
    t = re.sub(r"\s+", "", (text or "")).upper().replace("_", "-")
    return t if PATTERN.match(t) else None


def type_code(kind): return TYPE_CODES.get(kind or "", "TST")


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s or "subject")[:30]


def filename(test_id, attempt_id, subject, kind):
    """<test_id>_<attempt_id>_<subject-slug>_<type-code>.xlsx, with nothing in it that a file system or browser could misread."""
    safe = lambda x: re.sub(r"[^A-Z0-9-]", "", (x or "").upper()) or "UNKNOWN"
    return f"{safe(test_id)}_{safe(attempt_id)}_{slug(subject)}_{type_code(kind)}.xlsx"


def _new(con, prefix, day, taken_sql):
    for _ in range(50):
        v = f"{prefix}-{day}-{_suffix()}"
        if not any(con.execute(q, (v,)).fetchone() for q in taken_sql): return v
    raise RuntimeError("Couldn't find a free ID")


TEST_TAKEN = ("SELECT 1 FROM assignments WHERE test_id = ?", "SELECT 1 FROM attempts WHERE test_id = ?")
ATT_TAKEN = ("SELECT 1 FROM attempts WHERE attempt_id = ?",)


def ensure(con, today):
    """Gives every scheduled piece of work a test ID and every attempt an attempt ID and test ID (an attempt of scheduled work shares its test ID).
    Safe to run any number of times; only fills gaps. Returns how many were filled."""
    n = 0
    for r in con.execute("SELECT id, student_id, assessment_id, created_at FROM assignments WHERE test_id IS NULL OR test_id = ''").fetchall():
        # an attempt made for this work may already carry a test ID: reuse it, so the work and its attempt always share one ID
        t = con.execute("SELECT test_id FROM attempts WHERE student_id = ? AND assessment_id = ? AND started_at >= ? AND test_id IS NOT NULL AND test_id != '' "
                        "AND test_id NOT IN (SELECT test_id FROM assignments WHERE test_id IS NOT NULL) ORDER BY id LIMIT 1", (r["student_id"], r["assessment_id"], r["created_at"])).fetchone()
        con.execute("UPDATE assignments SET test_id = ? WHERE id = ?", (t["test_id"] if t else _new(con, "TST", _day(r["created_at"]) or today, TEST_TAKEN), r["id"])); n += 1
    for r in con.execute("SELECT id, started_at FROM attempts WHERE attempt_id IS NULL OR attempt_id = ''").fetchall():
        con.execute("UPDATE attempts SET attempt_id = ? WHERE id = ?", (_new(con, "ATT", _day(r["started_at"]) or today, ATT_TAKEN), r["id"])); n += 1
    for r in con.execute("SELECT t.id, t.student_id, t.assessment_id, t.started_at FROM attempts t WHERE t.test_id IS NULL OR t.test_id = ''").fetchall():
        a = con.execute("SELECT test_id FROM assignments WHERE student_id = ? AND assessment_id = ? AND created_at <= COALESCE(?, created_at) AND test_id IS NOT NULL "
                        "ORDER BY id DESC LIMIT 1", (r["student_id"], r["assessment_id"], r["started_at"])).fetchone()
        con.execute("UPDATE attempts SET test_id = ? WHERE id = ?", (a["test_id"] if a else _new(con, "TST", _day(r["started_at"]) or today, TEST_TAKEN), r["id"])); n += 1
    return n


_R = "substr('" + ALPHABET + "', (abs(random()) % 32) + 1, 1)"
RAND4 = " || ".join([_R] * 4)
TRIGGERS = [
    "CREATE TRIGGER IF NOT EXISTS trg_assignment_test_id AFTER INSERT ON assignments WHEN NEW.test_id IS NULL BEGIN "
    "UPDATE OR IGNORE assignments SET test_id = 'TST-' || strftime('%Y%m%d', COALESCE(NEW.created_at, 'now')) || '-' || " + RAND4 + " WHERE id = NEW.id; END",
    "CREATE TRIGGER IF NOT EXISTS trg_attempt_ids AFTER INSERT ON attempts WHEN NEW.attempt_id IS NULL BEGIN "
    "UPDATE OR IGNORE attempts SET attempt_id = 'ATT-' || strftime('%Y%m%d', COALESCE(NEW.started_at, 'now')) || '-' || " + RAND4 + ", "
    "test_id = COALESCE((SELECT a.test_id FROM assignments a WHERE a.student_id = NEW.student_id AND a.assessment_id = NEW.assessment_id "
    "AND a.created_at <= COALESCE(NEW.started_at, a.created_at) AND a.test_id IS NOT NULL ORDER BY a.id DESC LIMIT 1), "
    "'TST-' || strftime('%Y%m%d', COALESCE(NEW.started_at, 'now')) || '-' || " + RAND4 + ") WHERE id = NEW.id; END",
]
