"""Changing one question safely.
- A test that's in use (scheduled, to do, being worked on or waiting for evaluation) is never changed.
- A test with past attempts gets a new version: the old one is hidden and keeps the exact wording its attempts answered.
- A test nobody has attempted is changed in place.
Used by on-screen question editing and by the built-in question bank corrections."""
import datetime, json
from . import scheduling

EDITABLE = ("text", "shared", "options", "answer", "marks", "images", "extra", "answer_images", "section", "qtype", "img_dims")


class InUse(Exception): pass


def _cols(con, table): return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def edit(con, qid, changes):
    """Applies changes (only the EDITABLE fields) to question qid. Returns (assessment_id, question_id, how) where how is 'in place' or 'new version'."""
    q = con.execute("SELECT * FROM questions WHERE id = ?", (qid,)).fetchone()
    if not q: raise KeyError("question")
    aid = q["assessment_id"]; why = scheduling.in_use(con, aid)
    if why: raise InUse(why)
    qcols = _cols(con, "questions"); ch = {k: v for k, v in changes.items() if k in EDITABLE and k in qcols}
    if "options" in ch and not isinstance(ch["options"], str): ch["options"] = json.dumps(ch["options"])
    if not ch: return aid, qid, "unchanged"
    attempted = con.execute("SELECT 1 FROM attempts WHERE assessment_id = ? LIMIT 1", (aid,)).fetchone()
    if not attempted:
        con.execute(f"UPDATE questions SET {', '.join(f'{k} = ?' for k in ch)} WHERE id = ?", (*ch.values(), qid))
        _retotal(con, aid); return aid, qid, "in place"
    acols = [c for c in _cols(con, "assessments") if c not in ("id", "uid")]          # the new version gets its own permanent ID (a database trigger assigns it)
    new_aid = con.execute(f"INSERT INTO assessments({', '.join(acols)}) SELECT {', '.join(acols)} FROM assessments WHERE id = ?", (aid,)).lastrowid
    con.execute("UPDATE assessments SET active = 0, code = code || ' (replaced ' || ? || ')' WHERE id = ?", (datetime.date.today().isoformat(), aid))
    rest = [c for c in qcols if c not in ("id", "assessment_id")]; new_qid = None
    for r in con.execute("SELECT * FROM questions WHERE assessment_id = ? ORDER BY pos", (aid,)).fetchall():
        vals = {c: r[c] for c in rest}
        if r["id"] == qid: vals.update(ch)
        nid = con.execute(f"INSERT INTO questions(assessment_id, {', '.join(rest)}) VALUES (?, {', '.join('?' * len(rest))})", (new_aid, *vals.values())).lastrowid
        if r["id"] == qid: new_qid = nid
    _retotal(con, new_aid)
    return new_aid, new_qid, "new version"


def _retotal(con, aid):
    con.execute("UPDATE assessments SET total_marks = (SELECT COALESCE(SUM(marks), 0) FROM questions WHERE assessment_id = ?) WHERE id = ?", (aid, aid))
