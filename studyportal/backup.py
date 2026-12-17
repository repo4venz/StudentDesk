"""Backups: automatic (daily, before updates, before deletions) and manual; restore is applied at the next start."""
import os, io, re, json, sqlite3, zipfile, datetime, threading, time, shutil
from . import config

# 38.0 R6 (D38-57): backups are named StudentDesk-backup-<stamp>-<reason>.zip. Those made before 38.0 (StudyDesk-backup-...) are still
# listed, restored and pruned, always in order of the date stamp in the name, so old and new names never shuffle which ones are kept.
PREFIX, OLD_PREFIX = "StudentDesk-backup-", "StudyDesk-backup-"
NAME = r"(?:StudentDesk|StudyDesk)-backup-[\w-]+\.zip"
def is_backup_name(fn): return bool(re.fullmatch(NAME, fn or ""))
def stamp_of(fn):
    m = re.match(r"(?:StudentDesk|StudyDesk)-backup-(\d{8}-\d{6})", fn or ""); return m.group(1) if m else ""

def _stamp(): return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

def backups_dir(data_dir):
    """Where backups on this laptop go: the admin's chosen folder, or the 'backups' folder inside the data folder."""
    try:
        import sqlite3 as _sq
        c = _sq.connect(os.path.join(data_dir, "portal.db")); r = c.execute("SELECT value FROM settings WHERE key = 'backup_dir'").fetchone(); c.close()
        if r and r[0] and os.path.isabs(r[0]): os.makedirs(r[0], exist_ok=True); return r[0]
    except Exception: pass
    return os.path.join(data_dir, "backups")

def _tidy_leftovers(p, folder, hours=6):
    """Half-made backup files and database copies left by a backup that was cut off (power cut, crash): removed once they're old enough
    that no backup can still be writing them. Only the portal's own names."""
    now = time.time()
    for d, pat in ((folder, r"(?:StudentDesk|StudyDesk)-backup-[\w-]+\.zip\.part"), (p["uploads"], r"snapshot-\d{8}-\d{6}\.db")):
        try:
            for fn in os.listdir(d):
                fp = os.path.join(d, fn)
                if re.fullmatch(pat, fn) and now - os.path.getmtime(fp) > hours * 3600: os.remove(fp)
        except OSError: pass

def make_backup(data_dir, reason="manual", keep=1000):
    """V38-B29 (SD-035): the zip is written as <name>.zip.part and renamed only once it's complete, so a backup cut off half-way (a full
    disk, a crash) never appears in the list or passes the check; on any error the part file and the database copy are removed and the
    error is raised for the caller to explain."""
    p = config.ensure_dirs(data_dir)
    if not os.path.exists(p["db"]): return None
    folder = backups_dir(data_dir); _tidy_leftovers(p, folder)
    name = f"{PREFIX}{_stamp()}-{reason}.zip"; out = os.path.join(folder, name); part = out + ".part"
    tmp = os.path.join(p["uploads"], f"snapshot-{_stamp()}.db")
    try:
        _write_backup(p, reason, tmp, part)
        os.replace(part, out)
    except BaseException:
        for fp in (part, tmp):
            try:
                if os.path.exists(fp): os.remove(fp)
            except OSError: pass
        raise
    try: os.remove(tmp)
    except OSError: pass
    prune(data_dir, keep)
    return out

def _write_backup(p, reason, tmp, part):
    src = sqlite3.connect(p["db"]); dst = sqlite3.connect(tmp)
    try:
        with dst: src.backup(dst)            # consistent copy even while the portal is running
    finally: src.close(); dst.close()
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(tmp, "portal.db")
        for fn in ("secret.key", "vault.key", "pepper.key"):
            if os.path.exists(os.path.join(p["data"], fn)): z.write(os.path.join(p["data"], fn), fn)
        lg = os.path.join(p["data"], "logs")                       # the audit trail and error reports travel with every backup
        if os.path.isdir(lg):
            for root_, _d, files_ in os.walk(lg):
                for fn_ in files_:
                    if fn_ == "server.log" or fn_.endswith((".pid", ".lock")): continue
                    full_ = os.path.join(root_, fn_); z.write(full_, os.path.relpath(full_, p["data"]).replace(os.sep, "/"))
        for folder in ("media", "certs"):
            for fn in os.listdir(p[folder]):
                if not fn.startswith("."): z.write(os.path.join(p[folder], fn), f"{folder}/{fn}")
        z.writestr("backup-info.json", json.dumps({"made": datetime.datetime.now().isoformat(), "reason": reason, "version": config.VERSION}))

def prune(data_dir, keep=30):
    files = list_backups(data_dir)
    autos = [f for f in files if is_backup_name(f["name"]) and not f["name"].endswith("-manual.zip")]   # only the portal's own files
    for f in autos[keep:]:
        try: os.remove(f["path"])
        except OSError: pass

def list_backups(data_dir):
    d = backups_dir(data_dir)
    if not os.path.isdir(d): return []
    out = []
    for fn in sorted(os.listdir(d), key=lambda n: (stamp_of(n), n), reverse=True):
        if fn.endswith(".zip"):
            fp = os.path.join(d, fn); st = os.stat(fp)
            pre = PREFIX if fn.startswith(PREFIX) else OLD_PREFIX
            out.append({"name": fn, "path": fp, "size": st.st_size, "when": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%a %d %b %Y, %H:%M"),
                        "reason": fn[len(pre) + 16:-4] if is_backup_name(fn) else ""})
    return out

def check_backup_zip(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            if "portal.db" not in names: return False, "This zip file isn't a portal backup (it has no portal.db)."
            with z.open("portal.db") as f:
                if f.read(16) != b"SQLite format 3\x00": return False, "The database inside the backup is damaged."
        return True, f"Backup OK ({sum(1 for n in names if n.startswith('media/'))} pictures)."
    except zipfile.BadZipFile:
        return False, "That file isn't a zip file."

def stage_restore(data_dir, data):
    ok, msg = check_backup_zip(data)
    if not ok: return ok, msg
    with open(os.path.join(config.paths(data_dir)["uploads"], "pending-restore.zip"), "wb") as f: f.write(data)
    return True, msg

def apply_pending_restore(data_dir):
    """Called at start-up before the database is opened."""
    p = config.ensure_dirs(data_dir); pending = os.path.join(p["uploads"], "pending-restore.zip")
    if not os.path.exists(pending): return None
    make_backup(data_dir, "before-restore")
    with zipfile.ZipFile(pending) as z:
        for extra in ("portal.db-wal", "portal.db-shm"):
            fp = os.path.join(p["data"], extra)
            if os.path.exists(fp): os.remove(fp)
        with z.open("portal.db") as src, open(p["db"], "wb") as dst: shutil.copyfileobj(src, dst)
        for n in z.namelist():
            if n.startswith(("media/", "certs/")) and not n.endswith("/") and ".." not in n:
                target = os.path.join(p["data"], *n.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(n) as src, open(target, "wb") as dst: shutil.copyfileobj(src, dst)
            elif n in ("secret.key", "vault.key", "pepper.key"):
                with z.open(n) as src, open(os.path.join(p["data"], n), "wb") as dst: shutil.copyfileobj(src, dst)
    os.remove(pending)
    return "Restored the backup."

def _setting(data_dir, key, default):
    try:
        import sqlite3 as _sq
        c = _sq.connect(os.path.join(data_dir, "portal.db")); r = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone(); c.close()
        return r[0] if r and r[0] else default
    except Exception: return default

def prune_by_age(data_dir, days, keep_min=3):
    """Deletes automatic backups older than `days` (manual ones are kept), always leaving the newest few."""
    cutoff = time.time() - int(days) * 86400
    autos = [f for f in list_backups(data_dir) if not f["name"].endswith("-manual.zip")]
    for f in autos[keep_min:]:
        try:
            if os.path.getmtime(f["path"]) < cutoff: os.remove(f["path"])
        except OSError: pass

def daily_tick(data_dir, today=None):
    """One check of the local schedule: a backup every N days (backup_every_days, default 1), deleted after N days (backup_keep_days, default 90)."""
    today = today or datetime.date.today(); every = max(1, int(_setting(data_dir, "backup_every_days", "1")))
    dates = [b["name"][17:25] for b in list_backups(data_dir) if b["reason"] == "daily"]
    last = max(dates) if dates else None
    if not last or (today - datetime.datetime.strptime(last, "%Y%m%d").date()).days >= every: make_backup(data_dir, "daily")
    prune_by_age(data_dir, max(1, int(_setting(data_dir, "backup_keep_days", "90"))))
    restore_check(data_dir)                         # once a week: prove the newest backup can really be restored

def _set(data_dir, key, value):
    import sqlite3 as _sq
    c = _sq.connect(os.path.join(data_dir, "portal.db")); c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value)); c.commit(); c.close()


def verify_backup(path):
    """Opens a backup the way a restore would, in a scratch folder, and checks it: the database opens and passes SQLite's own check,
    it has accounts and settings, and the keys are there. Nothing in the portal is touched. Returns (ok, plain text)."""
    import tempfile
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "portal.db" not in names: return False, "the database is missing from the backup"
            if "backup-info.json" not in names: return False, "the backup wasn't finished (it has no backup-info.json, which is written last)"   # V38-B29
            if z.testzip() is not None: return False, "part of the backup file is damaged"
            missing = [k for k in ("secret.key", "pepper.key") if k not in names]
            with tempfile.TemporaryDirectory() as td:
                z.extract("portal.db", td); c = sqlite3.connect(os.path.join(td, "portal.db"))
                try:
                    ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                    users = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]; sets = c.execute("SELECT COUNT(*) FROM settings").fetchone()[0]
                finally: c.close()
        if not ok: return False, "the database inside failed its integrity check"
        if not users or not sets: return False, "the database inside has no accounts or settings"
        return True, f"opened, checked and complete ({users} accounts" + (f"; note: {', '.join(missing)} not included" if missing else "") + ")"
    except zipfile.BadZipFile: return False, "the file isn't a readable backup (damaged zip)"
    except Exception as e: return False, f"it couldn't be opened ({type(e).__name__})"


def restore_status(data_dir):
    v = _setting(data_dir, "restore_test", "")
    try: return json.loads(v) if v else None
    except ValueError: return None


def restore_check(data_dir, force=False):
    """Test-restores the newest backup once a week (or now, when forced). Failures go to the error log and the admins are told."""
    last = restore_status(data_dir)
    if not force and last and (datetime.datetime.now() - datetime.datetime.fromisoformat(last["when"])).days < 7: return last
    b = list_backups(data_dir)
    if not b: return None
    ok, text = verify_backup(b[0]["path"])
    r = {"ok": ok, "when": datetime.datetime.now().isoformat(sep=" ", timespec="seconds"), "name": b[0]["name"], "text": f"{b[0]['name']}: {text}"}
    _set(data_dir, "restore_test", json.dumps(r))
    if not ok:
        from . import problems
        problems.record(data_dir, "operation", "The weekly restore test failed", shown=f"Admins see on Health: {r['text']}", technical=r["text"], user="(scheduled)", area="RESTORE-TEST")
        import sqlite3 as _sq
        c = _sq.connect(os.path.join(data_dir, "portal.db"))
        c.execute("INSERT INTO notifications(ts, text, link, seen, audience, level) VALUES (?, ?, '/admin/health', 0, 'admin', 'urgent')", (datetime.datetime.now().isoformat(sep=" ", timespec="seconds"),
                  f"The restore test of the newest backup failed: {text}. Make a new backup and check Admin > Health."))
        c.commit(); c.close()
    return r


def start_daily_backups(data_dir):
    def loop():
        while True:
            try: daily_tick(data_dir)
            except Exception as e:
                from . import problems
                problems.background(data_dir, "The daily backup on this laptop", e, "BACKUP")
            time.sleep(3 * 3600)
    threading.Thread(target=loop, daemon=True).start()
