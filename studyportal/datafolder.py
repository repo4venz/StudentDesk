"""Where the portal's data folder is, and the one-time move to the StudentDesk folder (38.0 R6, decisions D38-54 to D38-56).

Before 38.0 the data folder was called StudyDesk (or, by hand, "Study Desk", "Study Desk portal", "Study desk" or "study desk";
~/.studydesk outside Windows). From 38.0 it is called StudentDesk. The first start of 38.0 copies the old folder into StudentDesk,
checks the copy and only then uses it. The old folder is never changed or deleted: it stays as a spare copy, with a note saying where
the data went. An explicit STUDENTDESK_DATA or STUDYDESK_DATA is the person's own choice and is never moved.

Nothing here imports the rest of the portal, so config.py can use it while it is being imported."""
import datetime, json, os, pathlib, shutil, sqlite3, subprocess, sys, time

NAME = "StudentDesk"
LEGACY_NAMES = ("StudyDesk", "Study Desk", "Study Desk portal", "Study desk", "study desk", ".studydesk")
MARKER = "migration.json"                                  # in the new folder: where the data came from, and what was checked
NOTE = "MOVED TO StudentDesk.txt"                          # in the old folder: where the data went
DB = "portal.db"
DB_FILES = {DB, DB + "-wal", DB + "-shm", DB + "-journal"}
STAGING = "." + NAME + "-moving-"                          # a copy in progress, next to the new folder; renamed only once verified
LOCK_STALE = 2 * 3600                                      # a lock left by a start that was killed this long ago is ignored
MACHINE_ACL = ["/inheritance:r", "/grant:r", "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"]   # Administrators and SYSTEM only


def env(name):
    """A setting from the environment: STUDENTDESK_<name>, or the older STUDYDESK_<name> (still read, D38-52)."""
    return os.environ.get("STUDENTDESK_" + name) or os.environ.get("STUDYDESK_" + name)


def machine_base():
    return os.environ.get("PROGRAMDATA") or os.environ.get("ALLUSERSPROFILE") if os.name == "nt" else None


def user_base():
    """The usual place for a program's own data on this system."""
    if os.name == "nt": return os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    if sys.platform == "darwin": return os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def _key(p):
    """The same folder written two ways is one folder (Windows ignores case; links and '..' are resolved)."""
    try: return os.path.normcase(os.path.realpath(p))
    except OSError: return os.path.normcase(os.path.abspath(p))


def _is_link(p):
    try: return os.path.islink(p) or bool(getattr(os.path, "isjunction", lambda _: False)(p))
    except OSError: return True


def candidates(bases):
    """Folders where an older version may have kept the data: the fixed legacy names under the given base folders only (nothing typed
    by anyone is used as a path). Each real folder once, links left alone."""
    out, seen = [], set()
    for base in bases:
        if not base: continue
        for n in LEGACY_NAMES:
            p = os.path.join(base, n)
            if not os.path.isdir(p) or _is_link(p): continue
            k = _key(p)
            if k not in seen: seen.add(k); out.append(p)
    return out


def legacy_user_bases():
    b = [user_base()]
    if os.name != "nt": b.append(os.path.expanduser("~"))                     # ~/.studydesk before 38.0
    return b


def _db_time(p):
    try: return os.path.getmtime(os.path.join(p, DB))
    except OSError: return -1


def resolve():
    """(folder, pending): the folder to use now, and (old, new) when the data is still in a legacy folder waiting to be moved."""
    e = env("DATA")
    if e: return e, None
    mb = machine_base()
    if mb:
        m = os.path.join(mb, NAME)
        if os.path.isfile(os.path.join(m, "machine.flag")): return m, None
        for c in candidates([mb]):
            if os.path.isfile(os.path.join(c, "machine.flag")): return c, (c, m)
    u = os.path.join(user_base(), NAME)
    if os.path.isfile(os.path.join(u, DB)): return u, None
    found = [c for c in candidates(legacy_user_bases()) if os.path.isfile(os.path.join(c, DB))]
    if found:
        best = max(found, key=_db_time)                                        # several: the one used most recently
        return best, (best, u)
    return u, None


def _walk(src):
    """What to copy: folders, files (relative path, size) and the links skipped (never followed, so nothing outside the folder is read)."""
    folders, files, links = [], [], []
    for root, dirs, names in os.walk(src, followlinks=False):
        rel_root = os.path.relpath(root, src)
        kept = []
        for d in dirs:
            rel = os.path.normpath(os.path.join(rel_root, d))
            if _is_link(os.path.join(root, d)): links.append(rel)
            else: kept.append(d); folders.append(rel)
        dirs[:] = kept
        for n in names:
            full = os.path.join(root, n); rel = os.path.normpath(os.path.join(rel_root, n))
            if rel_root == "." and (n in DB_FILES or n in (NOTE, MARKER, "portal.pid", "server.pid") or n.endswith(".lock")): continue
            if _is_link(full): links.append(rel); continue
            files.append((rel, os.path.getsize(full)))
    return folders, files, links


def _tables(con):
    return sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"))


def _counts(con):
    return {t: con.execute('SELECT COUNT(*) FROM "' + t.replace('"', '""') + '"').fetchone()[0] for t in _tables(con)}


def _ro(path):
    """A read-only connection, so the old database is only read (no journal files are made next to it)."""
    return sqlite3.connect(pathlib.Path(os.path.abspath(path)).as_uri() + "?mode=ro", uri=True)


def _lock_machine(folder):
    """Administrators and SYSTEM only, as install_autostart.ps1 sets for the machine folder; done before any data goes in."""
    r = subprocess.run(["icacls", folder] + MACHINE_ACL, capture_output=True, text=True)
    if r.returncode != 0: raise OSError("couldn't limit the new folder to administrators (" + (r.stdout + r.stderr).strip()[:200] + ")")


def _stamp(): return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def copy_verified(src, dst, machine=False, reason="moved"):
    """Copies the data folder src to dst (which must not hold a portal yet) and checks the copy. Returns a summary dict.
    The copy is made in a hidden folder next to dst and renamed to dst only after it has been checked, so dst is either complete or absent.
    src is only read. Raises with a plain reason if anything doesn't match; then nothing is left behind."""
    parent = os.path.dirname(os.path.abspath(dst)); os.makedirs(parent, exist_ok=True)
    for old in os.listdir(parent):                                             # copies an earlier start didn't finish: the original is intact
        if old.startswith(STAGING): shutil.rmtree(os.path.join(parent, old), ignore_errors=True)
    folders, files, links = _walk(src)
    size = sum(s for _, s in files) + sum(os.path.getsize(os.path.join(src, f)) for f in DB_FILES if os.path.isfile(os.path.join(src, f)))
    free = shutil.disk_usage(parent).free
    if free < size * 1.1 + 64 * 1024 * 1024:
        raise OSError(f"not enough free space ({free // 2**20} MB free, about {size // 2**20} MB needed)")
    stage = os.path.join(parent, f"{STAGING}{_stamp()}-{os.getpid()}")
    os.mkdir(stage)
    try:
        if machine and os.name == "nt": _lock_machine(stage)
        for rel in folders: os.makedirs(os.path.join(stage, rel), exist_ok=True)
        for rel, _ in files:
            out = os.path.join(stage, rel); os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(os.path.join(src, rel), out)
        rows = tables = 0
        if os.path.isfile(os.path.join(src, DB)):
            a = _ro(os.path.join(src, DB)); b = sqlite3.connect(os.path.join(stage, DB))
            try:
                a.backup(b)                                                     # a consistent copy, whatever is in the write-ahead log
                ok = b.execute("PRAGMA integrity_check").fetchone()[0]
                if ok != "ok": raise OSError("the copied database didn't pass its integrity check (" + str(ok)[:120] + ")")
                ca, cb = _counts(a), _counts(b)
                if ca != cb: raise OSError("the copied database doesn't have the same tables and rows")
                tables, rows = len(cb), sum(cb.values())
            finally: a.close(); b.close()
        for rel, s in files:
            p = os.path.join(stage, rel)
            if not os.path.isfile(p) or os.path.getsize(p) != s: raise OSError(f"the copy of {rel} doesn't match the original")
        try: st = os.stat(os.path.join(src, DB)); src_db = {"mtime": st.st_mtime, "size": st.st_size}
        except OSError: src_db = None
        info = {"from": os.path.abspath(src), "to": os.path.abspath(dst), "at": datetime.datetime.now().isoformat(timespec="seconds"), "reason": reason,
                "files": len(files), "bytes": size, "tables": tables, "rows": rows, "source_db": src_db, "links_skipped": links}
        with open(os.path.join(stage, MARKER), "w", encoding="utf-8") as f: json.dump(info, f, indent=1)
        _rename(stage, dst)
        return info
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True); raise


def _rename(a, b, tries=20):
    """os.rename, tried again for a few seconds: on Windows an antivirus or the search indexer may hold a file that was just written."""
    for i in range(tries):
        try: return os.rename(a, b)
        except PermissionError:
            if i == tries - 1 or os.name != "nt": raise
            time.sleep(0.25)


def _set_aside(folder, why):
    """Renames a folder out of the way (never deletes it). Returns the new name."""
    new = f"{folder} ({why} {_stamp()})"
    _rename(folder, new); return new


def _empty(folder):
    return all(not names for _, _, names in os.walk(folder))


def in_use(src):
    """Why another copy of the portal may still be using the old folder ("" if none is): its portal.pid names a live process other than this
    one, or something answers on the portal's port. Moving then would leave that copy writing to the old folder after the copy was made."""
    try:
        from . import launcher
        try: pid = int(json.load(open(os.path.join(src, "portal.pid"), encoding="utf-8")).get("pid") or 0)
        except (OSError, ValueError, AttributeError, TypeError): pid = 0
        if pid and pid != os.getpid() and launcher.alive(pid): return f"the portal is running from the old folder (process {pid})"
        _, port, scheme, _ = launcher.settings()
        if launcher.answering(port, scheme): return f"something is already answering on the portal's port {port}, probably the portal itself"
    except Exception: pass
    return ""


def migrate(src, dst, also=None):
    """The one-time move: copies the legacy folder src into dst, checks it, and leaves src untouched with a note.
    Returns (folder to use, message for admins, ok). Safe to call on every start: once dst holds a portal it does nothing."""
    if env("DATA"): return src, None, True
    if os.path.isfile(os.path.join(dst, DB)): return dst, None, True
    busy = IN_USE(src)
    if busy: return src, (f"The data folder wasn't moved to {dst} at this start: {busy}. Nothing was changed; it will be moved at a start when "
                          "no other copy of the portal is using the old folder."), False
    lock = os.path.abspath(dst) + ".lock"
    try:
        if os.path.exists(lock) and datetime.datetime.now().timestamp() - os.path.getmtime(lock) > LOCK_STALE: os.remove(lock)
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY); os.write(fd, str(os.getpid()).encode()); os.close(fd)
    except OSError:
        return src, f"The data folder wasn't moved to {dst} at this start: another start of the portal was moving it. Nothing was changed; it will be tried again.", False
    try:
        aside = None
        if os.path.isdir(dst):                                                   # a StudentDesk folder without a portal in it
            if _empty(dst): shutil.rmtree(dst)                                   # only empty folders: nothing to lose
            else: aside = _set_aside(dst, "set aside before the move")
        machine = os.path.isfile(os.path.join(src, "machine.flag"))
        info = copy_verified(src, dst, machine=machine)
        if also is None: also = [c for c in candidates(legacy_user_bases() + [machine_base()]) if _key(c) != _key(src) and os.path.isfile(os.path.join(c, DB))]
        if also: info["also_found"] = [os.path.abspath(a) for a in also]
        with open(os.path.join(dst, MARKER), "w", encoding="utf-8") as f: json.dump(info, f, indent=1)
        try:
            with open(os.path.join(src, NOTE), "w", encoding="utf-8") as f:
                f.write(f"Student Desk version 38 moved this data to {os.path.abspath(dst)} on {info['at']} and checked the copy "
                        f"({info['files']} files, {info['tables']} tables, {info['rows']} rows).\nThe portal no longer uses this folder. "
                        "It is kept as a spare copy: once you have checked the portal, you may delete it.\n")
        except OSError: pass
        msg = (f"The data folder is now {os.path.abspath(dst)} (Student Desk's new name). Everything was copied from {os.path.abspath(src)} and checked: "
               f"{info['files']} files and {info['rows']} rows in {info['tables']} tables. The old folder is kept, unchanged, as a spare copy.")
        if aside: msg += f" A StudentDesk folder that held no portal was renamed to {aside}."
        if info.get("links_skipped"): msg += f" {len(info['links_skipped'])} linked items weren't followed: check them in the old folder."
        if info.get("also_found"): msg += " Other old data folders were found and left as they are: " + "; ".join(info["also_found"]) + "."
        return dst, msg, True
    except Exception as e:
        return src, (f"The data folder couldn't be moved to {os.path.abspath(dst)}: {e}. Nothing was lost: the portal goes on using {os.path.abspath(src)}, "
                     "and the move will be tried again at the next start."), False
    finally:
        try: os.remove(lock)
        except OSError: pass


def status(folder):
    """For Admin > Health: where the data came from, and whether the old folder changed after the move (someone used an older version)."""
    try:
        with open(os.path.join(folder, MARKER), encoding="utf-8") as f: info = json.load(f)
    except (OSError, ValueError): return None
    changed = False
    src_db = info.get("source_db")
    try:
        st = os.stat(os.path.join(info.get("from", ""), DB))
        changed = bool(src_db) and (abs(st.st_mtime - src_db["mtime"]) > 2 or st.st_size != src_db["size"])
        present = True
    except OSError: present = False
    return dict(info, old_present=present, old_changed=changed)


def older_than_38(version):
    try: return tuple(int(x) for x in str(version).split(".")[:2]) < (38, 0)
    except ValueError: return False


def pre38_folder(machine):
    """The folder a version before 38.0 reads (its config.default_data_dir): ProgramData\\StudyDesk once installed for all users (it needs
    machine.flag there), else %LOCALAPPDATA%\\StudyDesk, or ~/.studydesk outside Windows."""
    if machine:
        b = os.environ.get("PROGRAMDATA") or os.environ.get("ALLUSERSPROFILE")
        return os.path.join(b, "StudyDesk") if b else None
    if os.name == "nt": return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "StudyDesk")
    return os.path.join(os.path.expanduser("~"), ".studydesk")


IN_USE = in_use          # tests replace this


def back_for_rollback(folder):
    """Rolling back to a version before 38.0 (D38-56). That version reads only its own folder (pre38_folder). If that folder is the one this
    data was moved from, still in place, it is used as it is: it holds the data from just before the upgrade. Otherwise the data is copied
    there (checked like the move; anything already there is renamed and kept), and the caller stages the pre-upgrade backup into it. Either
    way the StudentDesk folder is renamed and kept, so the next upgrade moves the older folder again, with any work done in the meantime.
    Returns (folder the older version will use, message, copied) or (folder, None, False) when nothing needs doing."""
    if env("DATA") or os.path.basename(os.path.normpath(folder)) != NAME: return folder, None, False
    machine = os.path.isfile(os.path.join(folder, "machine.flag"))
    old = pre38_folder(machine)
    if not old or _key(old) == _key(folder): return folder, None, False
    info = status(folder) or {}
    same = bool(info.get("from")) and _key(info["from"]) == _key(old) and os.path.isfile(os.path.join(old, DB))
    copied = False
    if not same:
        if os.path.isdir(old) and not _empty(old): _set_aside(old, "set aside at rollback")
        elif os.path.isdir(old): shutil.rmtree(old)
        copy_verified(folder, old, machine=machine, reason="copied back for a rollback"); copied = True
        try: os.remove(os.path.join(old, MARKER))
        except OSError: pass
    try: os.remove(os.path.join(old, NOTE))
    except OSError: pass
    aside = _set_aside(folder, "set aside at rollback")
    return old, f"the older version uses {old} again (the StudentDesk folder was renamed to {aside} and kept)", copied
