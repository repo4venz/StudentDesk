"""The error log (Admin > Error log): every error anyone saw, and every failure in the background.

One JSON line per error in daily files (logs/errors/errors-YYYY-MM-DD.jsonl), like the audit log. Each entry records:
when (portal time, UTC and zone), an error code, the type (user input, access, security, failed operation, system error),
who saw it (account, role, address, page), the message they were shown, the technical error, and anything else useful.
People only ever see the plain message (friendly.py); the technical part stays here, for admins and auditors.
Reports written by version 24 (one .txt file each) are still listed and deleted by age."""
import datetime, hashlib, json, os, re, secrets, threading, time
from . import timekeeper

DEFAULT_KEEP_DAYS = 182          # about 6 months, for audit log and error log alike
MAX_DAY_BYTES = 20 * 1024 * 1024  # a flood of typing mistakes can't fill the disk: past this, only real failures are kept that day
KINDS = {"input": ("IN", "User input"), "access": ("AC", "Access"), "security": ("SE", "Security"), "operation": ("OP", "Failed operation"), "system": ("SY", "System error")}
SERIOUS = ("system", "operation")
FIELDS = ["id", "ts", "utc", "zone", "code", "kind", "title", "shown", "technical", "user", "role", "ip", "method", "path", "status", "area", "extra"]
_LOCK = threading.Lock()
LAST_FAILURE = {}      # when writing the error log last failed, and why (shown on the Error log page and Health)


def folder(data_dir):
    return os.path.join(data_dir, "logs", "errors")


def area_of(name):
    a = re.sub(r"^(parent|admin|student|settings)_", "", (name or "").lower())
    return re.sub(r"[^A-Z0-9-]+", "-", a.upper()).strip("-")[:16] or "PORTAL"


def code_for(kind, area, text=""):
    """A short, stable code: type, where, and four characters that stay the same for the same message (names and numbers left out)."""
    p = KINDS.get(kind, ("SY",))[0]; a = re.sub(r"[^A-Z0-9-]+", "", (area or "PORTAL").upper())[:16] or "PORTAL"
    norm = re.sub(r"\d+", "#", re.sub(r"'[^']*'|\"[^\"]*\"", "''", text or "")).strip().lower()
    return f"{p}-{a}-{hashlib.sha1(norm.encode()).hexdigest()[:4].upper()}" if norm else f"{p}-{a}"


def _zone():
    z = timekeeper.STATE.get("tz") or ""
    return z or "laptop time"


def record(data_dir, kind, title, shown="", technical="", code="", area="", user="", role="", ip="", method="", path="", status="", extra=None, ts=None):
    """Adds one entry and returns its id (empty if a flood of input errors was turned away today)."""
    kind = kind if kind in KINDS else "system"
    from .v36 import scrub
    title, shown, technical, path = scrub(title), scrub(shown), scrub(technical), scrub(path)
    now = ts or timekeeper.now(); utc = timekeeper.utcnow() if ts is None else None
    d = folder(data_dir); fp = os.path.join(d, f"errors-{now:%Y-%m-%d}.jsonl")
    try:
        if kind not in SERIOUS and os.path.exists(fp) and os.path.getsize(fp) > MAX_DAY_BYTES: return ""
    except OSError: pass
    eid = f"E{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
    e = {"id": eid, "ts": now.isoformat(sep=" ", timespec="seconds"), "utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ") if utc else "", "zone": _zone(),
         "code": code or code_for(kind, area, title or shown), "kind": kind, "title": str(title or "")[:300], "shown": str(shown or "")[:2000],
         "technical": str(technical or "")[:20000], "user": str(user or "")[:80], "role": str(role or "")[:20], "ip": str(ip or "")[:60], "method": str(method or "")[:8],
         "path": str(path or "")[:300], "status": str(status or ""), "area": area or "", "extra": extra or {}}
    line = json.dumps(e, ensure_ascii=False) + "\n"                 # one line per entry: newlines in anything typed can't fake extra entries
    try:
        with _LOCK:
            os.makedirs(d, exist_ok=True)
            with open(fp, "a", encoding="utf-8") as f: f.write(line)
        forget()                                                   # V38-B50: the rest of this page view sees the new entry
    except OSError as ex:                                          # never silent: the server log and the Error log page say why
        LAST_FAILURE.update(at=now.isoformat(sep=" ", timespec="seconds"), why=f"{type(ex).__name__}: {ex}"[:300], folder=d)
        import logging; logging.getLogger("studentdesk").error("Couldn't write the error log in %s: %s", d, ex)
        return ""
    return eid


def status(data_dir):
    """Whether the error log can be written right now, where, and its newest entry."""
    d = folder(data_dir); ok, why = True, ""
    try:
        os.makedirs(d, exist_ok=True); probe = os.path.join(d, ".write-test")
        with open(probe, "w") as f: f.write("ok")
        os.remove(probe)
    except OSError as ex: ok, why = False, f"{type(ex).__name__}: {ex}"[:300]
    newest = _newest(data_dir)          # V38-B50: only the end of the newest file
    return {"ok": ok and not (LAST_FAILURE and LAST_FAILURE.get("folder") == d and not newest), "why": why or LAST_FAILURE.get("why", ""), "folder": d,
            "newest": newest["ts"] if newest else "", "files": len([f for f in _files(data_dir) if f.startswith("errors-")])}


def write(data_dir, label, details, user="(system)", told="", kind="system", area="", code=""):
    """A failure with its technical detail (kept for version 24's callers). Returns the entry's id."""
    return record(data_dir, kind, label, shown=told, technical=details, user=user, area=area, code=code)


def _legacy(data_dir, fn):
    p = os.path.join(folder(data_dir), fn)
    try:
        with open(p, encoding="utf-8", errors="replace") as f: lines = f.read().split("\n")
    except OSError: return None
    m = re.match(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", fn)
    ts = f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}:{m.group(6)}" if m else ""
    told = next((l[len("What the person was told: "):] for l in lines[:6] if l.startswith("What the person was told: ")), "")
    user = next((l[len("User: "):] for l in lines[:4] if l.startswith("User: ")), "")
    body = "\n".join(lines[1:])
    return {"id": fn, "ts": ts, "utc": "", "zone": _zone(), "code": "SY-REPORT", "kind": "system", "title": lines[0] if lines else fn, "shown": told, "technical": body,
            "user": user, "role": "", "ip": "", "method": "", "path": "", "status": "", "area": "", "extra": {"from": "a version 24 report file"}}


def _files(data_dir):
    d = folder(data_dir)
    return sorted(os.listdir(d), reverse=True) if os.path.isdir(d) else []


# V38-B50 (SD-045): one page view reads each part of the error log at most once. The menu's task count, the admin home's
# "errors this week" and Health each read the last 7 days in full (five times per admin home), and every signed-in page read
# a whole day's file once per unread error notice. Now the first read is kept for the rest of that page view and later ones
# get copies. Background jobs have no page view, so they always read afresh.
CACHE_MAX = 200000          # more entries than this in one read: not kept, read again as before


def _cache():
    try:
        from flask import g, has_request_context
        if not has_request_context(): return None
        c = g.get("_error_log_read")
        if c is None: c = g._error_log_read = {}
        return c
    except Exception: return None


def forget():
    """The error log changed during this page view (an entry added, old days deleted): later reads see the change."""
    c = _cache()
    if c: c.clear()


def _range(data_dir, d1=None, d2=None):
    """entries(), read once per page view: a later ask for the same days gets copies of what was read."""
    c = _cache(); key = ("range", data_dir, d1 or "", d2 or "")
    if c is not None and key in c:
        for e in c[key]: yield dict(e)
        return
    got = [] if c is not None else None
    for e in entries(data_dir, d1, d2):
        if got is not None:
            got.append(e)
            if len(got) > CACHE_MAX: got = None
        yield dict(e) if c is not None else e
    if got is not None: c[key] = got          # kept only once every entry was read: a search that stopped early keeps nothing


def _newest(data_dir, tail=65536):
    """The newest entry (what next(entries(data_dir)) gives), reading only the end of the newest day's file. V38-B50: the
    error log's status (Health, the Error log page) read that whole file just for this."""
    def last(lines):
        for raw in reversed(lines):
            try: e = json.loads(raw)
            except (ValueError, RecursionError): continue
            if isinstance(e, dict) and e.get("id"): return e
        return None
    for fn in _files(data_dir):
        day = fn[7:17] if fn.startswith("errors-") else (f"{fn[:4]}-{fn[4:6]}-{fn[6:8]}" if re.match(r"\d{8}-", fn) else "")
        if not day or fn == "states.json": continue
        if fn.startswith("errors-") and fn.endswith(".jsonl"):
            p = os.path.join(folder(data_dir), fn)
            try:
                with open(p, "rb") as f:
                    size = f.seek(0, 2); start = max(0, size - tail); f.seek(start); lines = f.read().split(b"\n")
                e = last(lines[1:] if start else lines)          # past the start of the file, the first piece may be the end of a longer line
                if e is None and start:                          # nothing whole at the end: the whole file, as entries() reads it
                    with open(p, encoding="utf-8") as f: e = last(f.readlines())
            except (OSError, ValueError): continue          # unreadable: as if it weren't there
            if e is not None: return e
        elif fn.endswith(".txt"):
            e = _legacy(data_dir, fn)
            if e: return e
    return None


def entries(data_dir, d1=None, d2=None):
    """Every entry between two dates (YYYY-MM-DD, inclusive), newest first."""
    for fn in _files(data_dir):
        day = fn[7:17] if fn.startswith("errors-") else (f"{fn[:4]}-{fn[4:6]}-{fn[6:8]}" if re.match(r"\d{8}-", fn) else "")
        if not day or (d1 and day < d1) or (d2 and day > d2): continue
        if fn == "states.json": continue
        if fn.startswith("errors-") and fn.endswith(".jsonl"):
            try:
                with open(os.path.join(folder(data_dir), fn), encoding="utf-8") as f: lines = f.readlines()
            except OSError: continue
            for line in reversed(lines):
                try: e = json.loads(line)
                except ValueError: continue
                if isinstance(e, dict) and e.get("id"): yield e
        elif fn.endswith(".txt"):
            e = _legacy(data_dir, fn)
            if e: yield e


def search(data_dir, d1=None, d2=None, user="", kind="", code="", q="", kinds=None, limit=500):
    out = []; q = (q or "").lower().strip()[:200]; code = (code or "").upper().strip()[:40]
    for e in _range(data_dir, d1, d2):          # V38-B50: the same days are read once per page view
        if user and e.get("user") != user: continue
        if kind and e.get("kind") != kind: continue
        if kinds and e.get("kind") not in kinds: continue
        if code and not str(e.get("code", "")).upper().startswith(code): continue
        if q and q not in json.dumps(e, ensure_ascii=False).lower(): continue
        out.append(e)
        if len(out) >= limit: break
    return out


def get(data_dir, eid):
    """One entry by its id (or a version 24 report by its file name); None if it isn't there."""
    eid = str(eid or "")
    if re.fullmatch(r"E\d{8}-\d{6}-[0-9a-f]{6}", eid):
        day = f"{eid[1:5]}-{eid[5:7]}-{eid[7:9]}"
        c = _cache()
        if c is None: return next((e for e in entries(data_dir, day, day) if e.get("id") == eid), None)
        key = ("ids", data_dir, day)
        if key not in c:                      # V38-B50 (SD-045): each day is read once per page view, not once per unread error notice
            idx = {}
            for e in entries(data_dir, day, day): idx.setdefault(e["id"], e)
            c[key] = idx
        e = c[key].get(eid)
        return dict(e) if e is not None else None
    if re.fullmatch(r"\d{8}-\d{6}-[a-z0-9-]+\.txt", eid) and os.path.isfile(os.path.join(folder(data_dir), eid)): return _legacy(data_dir, eid)
    return None


def read(data_dir, eid):
    """The entry as text (everything in it), or None."""
    e = get(data_dir, eid)
    if not e: return None
    return "\n".join(f"{k}: {e.get(k) if k != 'extra' else json.dumps(e.get(k) or {}, ensure_ascii=False)}" for k in FIELDS if k != "technical") + "\n\n" + str(e.get("technical") or "")


def listing(data_dir, limit=300):
    return [{"name": e["id"], "when": e.get("ts", "")[:16], "title": e.get("title", "")} for e in search(data_dir, limit=limit)]


def count(data_dir, since_day, kinds=SERIOUS):
    return len(search(data_dir, d1=since_day, kinds=kinds, limit=100000))


def prune_reports(data_dir, keep_days, today=None):
    """Deletes error-log days (and version 24 report files) older than keep_days. Returns how many files were deleted."""
    d = folder(data_dir)
    if not os.path.isdir(d): return 0
    cut = ((today or timekeeper.now().date()) - datetime.timedelta(days=int(keep_days))).isoformat(); n = 0
    for fn in os.listdir(d):
        day = fn[7:17] if fn.startswith("errors-") else (f"{fn[:4]}-{fn[4:6]}-{fn[6:8]}" if re.match(r"\d{8}-", fn) else "")
        if day and day < cut:
            try: os.remove(os.path.join(d, fn)); n += 1
            except OSError: pass
    if n: forget()                            # V38-B50
    return n


def keep_days(settings):
    try: v = int(settings.get("log_keep_days") or DEFAULT_KEEP_DAYS)
    except (TypeError, ValueError): v = DEFAULT_KEEP_DAYS
    return min(3650, max(30, v))


def tidy(data_dir, settings, aud, today=None):
    """Deletes audit-log days and error-log days older than the admin's choice (default 182 days). Returns (audit days, error files) deleted."""
    days = keep_days(settings)
    a = aud.prune(days, today) or 0
    r = prune_reports(data_dir, days, today)
    if a or r:
        aud.write(category="system", action="Deleted old audit log and error log entries", user="(system)",
                  detail=f"kept {days} days: {a} day(s) of audit log and {r} day(s) or file(s) of the error log deleted")
    return a, r


def background(data_dir, what, exc, area="BACKGROUND"):
    """A failure in a job that runs by itself (no one saw a message): recorded as a system error."""
    from .friendly import details, why
    try: return record(data_dir, "system", f"{what} failed", shown=f"Nobody saw a message: this runs by itself. In plain words: {why(exc)}", technical=details(exc), user="(scheduled)", area=area)
    except Exception: return ""


def start_tidying(db_path, aud):
    """Once a day (checked every hour), whatever else the portal is doing."""
    from . import db

    def loop():
        done = ""
        while True:
            try:
                today = timekeeper.now().strftime("%Y-%m-%d")
                if today != done:
                    con = db.connect(db_path); s = db.get_settings(con, db_path); con.close()
                    tidy(db.data_dir_of(db_path), s, aud); done = today
            except Exception as e: background(db.data_dir_of(db_path), "Deleting old logs", e, "TIDY")
            time.sleep(3600)
    threading.Thread(target=loop, daemon=True).start()


def summary(technical, n=160):
    """For a grid cell: the last line of a traceback (the error itself), or the start of anything else."""
    t = str(technical or "").strip()
    if t.startswith("Traceback") or "\nTraceback" in t:
        lines = [l for l in t.split("\n") if l.strip() and not l.startswith(" ")]
        t = lines[-1] if lines else t
    return t if len(t) <= n else t[:n] + "…"


def _states_path(data_dir): return os.path.join(folder(data_dir), "states.json")


def states(data_dir):
    try:
        with open(_states_path(data_dir), encoding="utf-8") as f: v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError): return {}


def set_state(data_dir, code, state, user):
    with _LOCK:
        st = states(data_dir); st[code] = {"state": state, "by": user, "at": timekeeper.now().isoformat(sep=" ", timespec="seconds")}
        os.makedirs(folder(data_dir), exist_ok=True)
        with open(_states_path(data_dir), "w", encoding="utf-8") as f: json.dump(st, f)


def state_of(code, last_ts, st):
    """new, acknowledged, resolved, or back (resolved, then it happened again)."""
    s = st.get(code)
    if not s or s.get("state") == "new": return "new"
    if s["state"] == "resolved" and last_ts > s.get("at", ""): return "back"
    return s["state"]


def grouped(rows, st):
    """One line per error code: how many, first and last time, the latest entry, and its state."""
    g = {}
    for e in rows:
        x = g.setdefault(e["code"], {"code": e["code"], "count": 0, "first": e["ts"], "last": e["ts"], "latest": e, "kinds": set(), "users": set()})
        x["count"] += 1; x["kinds"].add(e["kind"]); x["users"].add(e.get("user") or "")
        if e["ts"] < x["first"]: x["first"] = e["ts"]
        if e["ts"] > x["last"]: x["last"] = e["ts"]; x["latest"] = e
    out = sorted(g.values(), key=lambda x: x["last"], reverse=True)
    for x in out: x["state"] = state_of(x["code"], x["last"], st)
    return out


def open_count(data_dir, since_day, con=None):
    """The review queue's size: serious entries since that day that are still open (not resolved one by one or in a batch) and whose code isn't acknowledged.
    Every page uses this one count (Dashboard, Health, the to-do list)."""
    from . import v36, db as _db
    own = con is None
    try:
        if own: con = _db.connect(os.path.join(data_dir, "portal.db"))
        rv = v36.reviews(con)
    except Exception: rv = {}
    finally:
        if own and con is not None: con.close()
    return len(v36.flagged(search(data_dir, d1=since_day, kinds=SERIOUS, limit=100000), rv, states(data_dir)))


def defuse_csv(v):
    """A cell that a spreadsheet would run as a formula (=, +, -, @, tab, return) is kept as plain text."""
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def csv_bytes(rows):
    import csv, io
    b = io.StringIO(); w = csv.writer(b)
    cols = ["ts", "zone", "utc", "code", "kind", "title", "shown", "technical", "user", "role", "ip", "method", "path", "status", "extra", "id"]
    w.writerow(["Time (portal time to the second)", "Time zone", "UTC", "Code", "Type", "What went wrong", "Shown to the person", "Technical error", "Account", "Role", "IP address", "Method", "Page", "Status", "Other details", "Reference"])
    cell = lambda e, c: KINDS.get(e.get(c), ("", e.get(c)))[1] if c == "kind" else ("; ".join(f"{k}: {v}" for k, v in (e.get("extra") or {}).items()) if c == "extra" else e.get(c, ""))
    for e in rows: w.writerow([defuse_csv(cell(e, c)) for c in cols])
    return b.getvalue().encode("utf-8-sig")
