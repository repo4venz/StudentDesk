import re
"""Undo for parents' changes. Each change records the exact statements that reverse it; Undo runs them in one transaction."""
import json
from . import db

def snapshot(con, table, where, params=(), existing=False):
    """Statements that put rows back exactly as they are now.
    existing=False: the rows are about to be deleted, so Undo inserts them again (and stops, rather than overwrite, if something new took their place).
    existing=True: the rows stay, so Undo only sets their values back (never deleting them, which would also delete what belongs to them)."""
    out = []
    for r in con.execute(f"SELECT * FROM {table} WHERE {where}", params).fetchall():
        cols = r.keys()
        if existing:
            out.append({"sql": f"UPDATE {table} SET {', '.join(c + ' = ?' for c in cols if c != 'id')} WHERE id = ?", "params": [r[c] for c in cols if c != "id"] + [r["id"]]})
        else:
            out.append({"sql": f"INSERT INTO {table}({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", "params": [r[c] for c in cols]})
    return out

def values(con, table, col, where, params=()):
    """Statements that set one column back to its current value on each matching row."""
    return [{"sql": f"UPDATE {table} SET {col} = ? WHERE id = ?", "params": [r[col], r["id"]]} for r in con.execute(f"SELECT id, {col} FROM {table} WHERE {where}", params)]

def record(con, user_id, label, inverse):
    if not inverse: return None
    return con.execute("INSERT INTO journal(user_id, ts, label, inverse) VALUES (?,?,?,?)", (user_id, db.now(), label[:200], json.dumps(inverse))).lastrowid

def tests_touched(con, inverse):
    """The tests an undo would change: assessments named directly, and the tests of any questions it would change."""
    ids = set()
    for op in inverse:
        sql, prm = op.get("sql", ""), list(op.get("params") or [])
        low = sql.lower()
        if " assessments" in low and "set active = ?" in low and prm and prm[0] == 1: continue      # showing a test again harms nobody
        m_ = re.match(r"\s*update (assessments|questions) set (\w+) = \? where id = \?\s*$", low)
        if m_ and len(prm) == 2:                                                                     # restoring a value that hasn't changed changes nothing
            cur = con.execute(f"SELECT {m_.group(2)} FROM {m_.group(1)} WHERE id = ?", (prm[1],)).fetchone()
            if cur is not None and cur[0] == prm[0]: continue
        if " assessments" in low and "where id = ?" in low and prm: ids.add(prm[-1])
        if " questions" in low and "where id = ?" in low and prm:
            r = con.execute("SELECT assessment_id FROM questions WHERE id = ?", (prm[-1],)).fetchone()
            if r: ids.add(r[0])
        if low.startswith("insert into questions") and "assessment_id" in low:
            cols = [c.strip() for c in low[low.index("(") + 1:low.index(")")].split(",")]
            if "assessment_id" in cols and len(prm) > cols.index("assessment_id"): ids.add(prm[cols.index("assessment_id")])
    return {i for i in ids if isinstance(i, int)}


def undo(con, jid):
    j = con.execute("SELECT * FROM journal WHERE id = ?", (jid,)).fetchone()
    if not j or j["undone"]: return False, "That change was already undone."
    from . import scheduling
    inv = json.loads(j["inverse"])
    gone = [op["params"][-1] for op in inv if re.match(r"\s*delete from assignments where id = \?", op.get("sql", "").lower()) and op.get("params")]   # work this undo cancels
    for aid in tests_touched(con, inv):
        why = scheduling.in_use(con, aid, ignore_assignments=gone)
        if why: return False, f"This can't be undone right now: it would change a test that's in use ({why}). Undo it once that work has been evaluated. Nothing was changed."
    try:                                   # the database's own rules stay on, so deletions take their questions and answers with them
        for op in json.loads(j["inverse"]): con.execute(op["sql"], op["params"])
        con.execute("UPDATE journal SET undone = 1, undone_at = ? WHERE id = ?", (db.now(), jid))
        con.commit()
    except Exception as e:
        con.rollback()
        if "UNIQUE" in str(e) or "constraint" in str(e).lower():
            return False, "This can't be undone any more: newer changes now use the same items. Nothing was changed."
        return False, "This change couldn't be undone, so nothing was changed. If it matters, ask the admin to look at Admin > Error log."
    return True, f"Undone: {j['label']}"

def clean_orphans(con):
    """Removes rows left behind by version 9's undo (questions, attempts or answers whose test no longer exists)."""
    n = 0
    for sql in ("DELETE FROM responses WHERE attempt_id NOT IN (SELECT id FROM attempts) OR question_id NOT IN (SELECT id FROM questions)",
                "DELETE FROM assignments WHERE assessment_id NOT IN (SELECT id FROM assessments)",
                "DELETE FROM attempts WHERE assessment_id NOT IN (SELECT id FROM assessments)",
                "DELETE FROM questions WHERE assessment_id NOT IN (SELECT id FROM assessments)"):
        n += con.execute(sql).rowcount
    con.commit(); return n
