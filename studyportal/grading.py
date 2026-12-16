"""Version 38: detailed grading feedback, one review for every kind of marking, attempt counts and confidence states.

* Each mark lost can have its own reason (table `deductions`, one row per deduction). A question's current deductions have
  superseded_at IS NULL; marking the question again marks the old rows as superseded instead of deleting them.
* Every marking (by a parent in the portal, by Claude through the API, from Claude's uploaded workbook, or the automatic
  multiple-choice mark) is recorded in `evaluations`, with a snapshot of every question's result after it. The newest one is
  what the student sees; parents can look back at the earlier ones.
* Each answer records how and by whom it was marked (responses.eval_source, evaluated_by, evaluated_at), so a manual change
  after Claude is shown as such.
* "Attempts" means work handed in (submitted or evaluated), everywhere.
* The confidence choices ("How sure are you?") come from one portal-wide list that admins can rename, add to or hide.
"""
import hashlib, json, re
from . import db

KEEP = object()                                           # "leave this as it is" (a blank cell in an uploaded file)

SOURCE_LABELS = {"auto": "marked automatically (multiple choice)", "manual": "marked by a parent", "claude_api": "marked by Claude",
                 "claude_upload": "marked from Claude's uploaded file", "mixed": "marked in more than one way"}
HANDED_IN = ("submitted", "evaluated")
HANDED_IN_SQL = "status IN ('submitted', 'evaluated')"

# ------------------------------------------------------------------ confidence states
DEFAULT_CONFIDENCE = "sure:Sure,unsure:Not sure,guess:Guess"
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,19}$")
MAX_STATES = 8


def confidence_states(settings, include_hidden=False):
    """The confidence choices in order, as dicts {key, label, hidden}. The setting is 'key:Label' separated by commas; a leading '-'
    hides a state (it is no longer offered, but answers that used it still show its label)."""
    out, seen = [], set()
    for part in ((settings or {}).get("confidence_states") or DEFAULT_CONFIDENCE).split(","):
        part = part.strip(); hidden = part.startswith("-"); part = part.lstrip("-").strip()
        k, _, label = part.partition(":"); k = k.strip().lower(); label = label.strip()[:30]
        if not _KEY.match(k) or not label or k in seen: continue
        seen.add(k)
        if include_hidden or not hidden: out.append({"key": k, "label": label, "hidden": hidden})
    if not any(not s["hidden"] for s in out):
        return confidence_states({"confidence_states": DEFAULT_CONFIDENCE}, include_hidden)
    return out


def confidence_pairs(settings):
    """(key, label) pairs of the states a student can choose now."""
    return [(s["key"], s["label"]) for s in confidence_states(settings)]


def confidence_keys(settings):
    """The keys a student may send now (hidden states are no longer accepted)."""
    return {s["key"] for s in confidence_states(settings)}


def confidence_label(settings, key):
    for s in confidence_states(settings, include_hidden=True):
        if s["key"] == key: return s["label"]
    return key or ""


def slug(label, taken):
    base = re.sub(r"[^a-z0-9]+", "_", (label or "").lower()).strip("_")[:16] or "state"
    if not base[0].isalpha(): base = "s_" + base
    k, n = base, 2
    while k in taken: k, n = f"{base[:14]}_{n}", n + 1
    return k


def build_confidence_setting(current, keys, labels, hidden_keys):
    """Checks the admin form (one row per state; a new row has no key) and returns (setting value, errors). States are never removed,
    only hidden, so labels of old answers keep working."""
    errors, rows, seen_labels = [], [], set()
    existing = {s["key"]: s for s in confidence_states(current, include_hidden=True)}
    taken = set(existing)
    for k, label in zip(keys, labels):
        label = re.sub(r"\s+", " ", (label or "").strip())
        k = (k or "").strip().lower()
        if not label:
            if k in existing: errors.append(f"'{existing[k]['label']}' needs a name. To stop offering it, tick Hide instead."); continue
            continue                                       # an empty new row is ignored
        if len(label) > 30: errors.append(f"'{label[:30]}…' is too long: use up to 30 characters."); continue
        if re.search(r"[,:]", label): errors.append(f"'{label}': commas and colons can't be used in a name."); continue
        if label.lower() in seen_labels: errors.append(f"'{label}' is used twice."); continue
        seen_labels.add(label.lower())
        if k not in existing: k = slug(label, taken); taken.add(k)
        rows.append((k, label, k in hidden_keys))
    for k, s in existing.items():                          # a state left out of the form is kept, hidden
        if k not in {r[0] for r in rows}: rows.append((k, s["label"], True))
    if len(rows) > MAX_STATES: errors.append(f"Use at most {MAX_STATES} choices.")
    if not any(not h for _, _, h in rows): errors.append("Leave at least one choice that isn't hidden.")
    return ",".join(("-" if h else "") + f"{k}:{label}" for k, label, h in rows), errors


# ------------------------------------------------------------------ deductions
_DED = re.compile(r"^\s*[-−–]?\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:marks?)?\s*[:|–—-]\s*(.+?)\s*$", re.I)
MAX_DEDUCTIONS = 20
MAX_REASON = 500


def parse_deductions(text):
    """'-1: no unit given' per line (also '1 mark - ...', '−0.5 | ...'). Returns ([(marks_lost, reason)], errors)."""
    out, errors = [], []
    lines = [l for l in re.split(r"\r?\n|;\s*(?=[-−–]\s*\d)", text or "") if l.strip()]       # one per line, or '-1: x; -1: y' in one cell
    if len(lines) > MAX_DEDUCTIONS: errors.append(f"Use at most {MAX_DEDUCTIONS} deductions for one question."); lines = lines[:MAX_DEDUCTIONS]
    for n, line in enumerate(lines, 1):
        m = _DED.match(line)
        if not m: errors.append(f"deduction {n} ('{line.strip()[:40]}') should look like '-1: the reason'"); continue
        lost = float(m.group(1).replace(",", "."))
        if lost <= 0: errors.append(f"deduction {n}: the marks lost must be more than 0"); continue
        out.append((lost, clean_reason(m.group(2))))
    return out, errors


def clean_reason(text):
    """One line, no doubled spaces, at most MAX_REASON characters, so a reason survives the round trip through forms and workbooks."""
    return re.sub(r"\s+", " ", str(text or "")).strip()[:MAX_REASON]


def same_text(a, b):
    """Equal once line endings and outer spaces are ignored: a browser sends CRLF from a text box, and a file may add trailing spaces."""
    return (a or "").replace("\r\n", "\n").strip() == (b or "").replace("\r\n", "\n").strip()


def same_mark(a, b):
    if a is None or b is None: return a is None and b is None
    return abs(float(a) - float(b)) < 1e-4                # the form shows marks with %g, so 1.333333 comes back as 1.33333


def format_deductions(rows):
    """Back to the text form used in forms and workbooks: '-1: reason' per line. Rows are dicts with marks_lost and reason, or (marks, reason) pairs."""
    out = []
    for r in rows or []:
        lost, reason = (r["marks_lost"], r["reason"]) if hasattr(r, "keys") else (r[0], r[1])
        out.append(f"-{float(lost):g}: {reason}")
    return "\n".join(out)


def check_deductions(deds, awarded, max_marks):
    """(errors, warnings) for one question: deductions can't add up to more than the question's marks, and should add up to the marks lost."""
    if not deds or awarded is None: return [], []
    total = round(sum(d[0] for d in deds), 3); lost = round((max_marks or 0) - awarded, 3)
    if total > (max_marks or 0) + 1e-9: return [f"the deductions add up to {total:g}, more than the question's {max_marks or 0:g} marks"], []
    if abs(total - lost) > 1e-6: return [], [f"the deductions add up to {total:g} but {lost:g} mark{'' if lost == 1 else 's'} {'was' if lost == 1 else 'were'} lost"]
    return [], []


def deductions_for(con, attempt_id):
    """{question_id: [{marks_lost, reason}]} for the current marking of one attempt."""
    out = {}
    for r in con.execute("SELECT question_id, marks_lost, reason FROM deductions WHERE attempt_id = ? AND superseded_at IS NULL ORDER BY question_id, pos, id", (attempt_id,)):
        out.setdefault(r["question_id"], []).append({"marks_lost": r["marks_lost"], "reason": r["reason"]})
    return out


# ------------------------------------------------------------------ recording a marking
def begin(con, attempt_id, source, by_user=None, file_name=None, file_bytes=None):
    """Starts recording one marking of one attempt; returns its id."""
    sha = hashlib.sha256(file_bytes).hexdigest() if file_bytes else None
    return con.execute("INSERT INTO evaluations(attempt_id, source, by_user, file_name, file_sha256, created_at) VALUES (?,?,?,?,?,?)",
                       (attempt_id, source, by_user, (file_name or "")[:200] or None, sha, db.now())).lastrowid


def record(con, attempt_id, question_id, source, by_user=None, evaluation_id=None, marks=KEEP, feedback=KEEP, model_answer=KEEP, deductions=KEEP):
    """Saves one question's result. KEEP leaves a value as it is. When the mark changes and no deductions are given, the old deductions
    no longer fit, so they are set aside (kept in the history). Returns True if anything changed."""
    con.execute("INSERT INTO responses(attempt_id, question_id) VALUES (?, ?) ON CONFLICT(attempt_id, question_id) DO NOTHING", (attempt_id, question_id))
    old = con.execute("SELECT marks, feedback, model_answer FROM responses WHERE attempt_id = ? AND question_id = ?", (attempt_id, question_id)).fetchone()
    sets, args = [], []
    for col, v in (("feedback", feedback), ("model_answer", model_answer)):
        if v is KEEP: continue
        v = (v or "").replace("\r\n", "\n").strip()
        if not same_text(old[col], v): sets.append(f"{col} = ?"); args.append(v)
    mark_changed = marks is not KEEP and not same_mark(old["marks"], marks)
    if mark_changed: sets.append("marks = ?"); args.append(marks)
    now = db.now(); changed = bool(sets)
    if deductions is KEEP and mark_changed: deductions = []
    if deductions is not KEEP:
        cur = [(r["marks_lost"], r["reason"]) for r in con.execute("SELECT marks_lost, reason FROM deductions WHERE attempt_id = ? AND question_id = ? AND superseded_at IS NULL ORDER BY pos, id", (attempt_id, question_id))]
        new = [(float(a), clean_reason(b)) for a, b in deductions]
        if cur != new:
            con.execute("UPDATE deductions SET superseded_at = ? WHERE attempt_id = ? AND question_id = ? AND superseded_at IS NULL", (now, attempt_id, question_id))
            for pos, (lost, reason) in enumerate(new):
                con.execute("INSERT INTO deductions(attempt_id, question_id, evaluation_id, pos, marks_lost, reason, created_at) VALUES (?,?,?,?,?,?,?)",
                            (attempt_id, question_id, evaluation_id, pos, lost, reason[:MAX_REASON], now))
            changed = True
    if changed:
        sets += ["eval_source = ?", "evaluated_by = ?", "evaluated_at = ?"]; args += [source, by_user, now]
        con.execute(f"UPDATE responses SET {', '.join(sets)} WHERE attempt_id = ? AND question_id = ?", (*args, attempt_id, question_id))
    return changed


def attempt_source(con, attempt_id):
    """How the attempt as a whole was marked, from its answers: one way, or 'mixed'. Answers marked before version 38 count as the attempt's old label."""
    a = con.execute("SELECT eval_source FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
    legacy = (a["eval_source"] if a else None) or None
    srcs = {r[0] or legacy for r in con.execute("SELECT r.eval_source FROM responses r JOIN questions q ON q.id = r.question_id WHERE r.attempt_id = ? AND r.marks IS NOT NULL AND q.marks > 0", (attempt_id,))}
    srcs.discard(None)
    if len(srcs) > 1: srcs.discard("auto")               # multiple-choice marks don't make the rest "mixed"
    return srcs.pop() if len(srcs) == 1 else ("mixed" if srcs else legacy)


def snapshot(con, attempt_id):
    deds = deductions_for(con, attempt_id); out = {}
    for r in con.execute("SELECT question_id, marks, feedback, model_answer, eval_source FROM responses WHERE attempt_id = ?", (attempt_id,)):
        out[str(r["question_id"])] = {"marks": r["marks"], "feedback": r["feedback"] or "", "model_answer": r["model_answer"] or "", "source": r["eval_source"],
                                      "deductions": [[d["marks_lost"], d["reason"]] for d in deds.get(r["question_id"], [])]}
    return out


def finish(con, evaluation_id, attempt_id, overall=None):
    """Closes a marking: works out the score, sets the attempt's status and label, records the snapshot and marks earlier markings as superseded.
    Returns (complete, score, max_score)."""
    complete, got, mx = db.recompute_attempt(con, attempt_id)
    a = con.execute("SELECT status FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
    src = attempt_source(con, attempt_id)
    if complete and a["status"] != "in_progress":
        con.execute("UPDATE attempts SET status = 'evaluated', eval_source = ?, evaluated_at = ? WHERE id = ?", (src, db.now(), attempt_id))
    elif a["status"] == "evaluated":
        con.execute("UPDATE attempts SET status = 'submitted', eval_source = ? WHERE id = ?", (src, attempt_id))
    elif src:
        con.execute("UPDATE attempts SET eval_source = ? WHERE id = ?", (src, attempt_id))
    snap = {"questions": snapshot(con, attempt_id)}
    if overall is not None: snap["overall"] = overall
    con.execute("UPDATE evaluations SET superseded_at = ? WHERE attempt_id = ? AND id != ? AND superseded_at IS NULL", (db.now(), attempt_id, evaluation_id))
    con.execute("UPDATE evaluations SET score = ?, max_score = ?, snapshot = ? WHERE id = ?", (got if complete else None, mx, json.dumps(snap, ensure_ascii=False), evaluation_id))
    return complete, got, mx


def history(con, attempt_id):
    """Every marking of an attempt, newest first, with who did it."""
    rows = con.execute("SELECT e.*, u.name AS by_name FROM evaluations e LEFT JOIN users u ON u.id = e.by_user WHERE e.attempt_id = ? ORDER BY e.id DESC", (attempt_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try: d["snap"] = json.loads(r["snapshot"] or "{}")
        except ValueError: d["snap"] = {}
        d["label"] = SOURCE_LABELS.get(r["source"], r["source"])
        out.append(d)
    return out


def tell_family(con, attempt_id, score, max_score, link_student, link_parent):
    """Tells the student and only their own parents that marks are ready (never other families)."""
    a = con.execute("SELECT t.student_id, t.attempt_id, x.code FROM attempts t JOIN assessments x ON x.id = t.assessment_id WHERE t.id = ?", (attempt_id,)).fetchone()
    label = a["attempt_id"] or f"attempt {attempt_id}"
    db.notify(con, f"Your marks are ready: {a['code']} ({score:g} / {max_score:g})", link_student, student_id=a["student_id"], audience="student", ref=f"marks:{attempt_id}")
    db.notify(con, f"Marked: {a['code']} ({label}), {score:g} / {max_score:g}", link_parent, student_id=a["student_id"], audience="parents", ref=f"marked:{attempt_id}")


# ------------------------------------------------------------------ attempts
def tries(con, student_id, assessment_id):
    """How many times this student has handed in this work."""
    return con.execute(f"SELECT COUNT(*) FROM attempts WHERE student_id = ? AND assessment_id = ? AND {HANDED_IN_SQL}", (student_id, assessment_id)).fetchone()[0]


def next_attempt_no(con, student_id, assessment_id):
    """The next attempt number: one more than the highest so far, so a deleted attempt's number is never used twice."""
    return (con.execute("SELECT MAX(attempt_no) FROM attempts WHERE student_id = ? AND assessment_id = ?", (student_id, assessment_id)).fetchone()[0] or 0) + 1


def siblings(con, attempt):
    """The handed-in attempts at the same work by the same student, oldest first, with their position (1, 2, 3 ...)."""
    rows = con.execute(f"SELECT id, attempt_no, attempt_id, status, score, max_score, submitted_at FROM attempts WHERE student_id = ? AND assessment_id = ? AND {HANDED_IN_SQL} "
                       "ORDER BY COALESCE(submitted_at, started_at), id", (attempt["student_id"], attempt["assessment_id"])).fetchall()
    return [dict(r, pos=i) for i, r in enumerate(rows, 1)]


def position(con, attempt):
    """(n, of): this attempt is the n-th of `of` handed in. n is None for unfinished work."""
    sib = siblings(con, attempt)
    n = next((s["pos"] for s in sib if s["id"] == attempt["id"]), None)
    return n, len(sib)
