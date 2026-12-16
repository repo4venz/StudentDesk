"""Where things live. The data folder is kept OUTSIDE the program folder, so installing a new
version of the portal never touches the student's work, marks or settings."""
import os, shutil, sys
from . import datafolder as _df

VERSION = "37.1"
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def version_on_disk():
    """The version written in this program's config.py on disk now. It differs from VERSION when the program was replaced (upgraded or rolled
    back) while this process kept running with the old one in memory (SD-001). None if it can't be read."""
    try:
        with open(os.path.join(APP_DIR, "studyportal", "config.py"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("VERSION"): return line.split("=", 1)[1].strip().strip("\"'")
    except OSError: pass
    return None

env = _df.env           # STUDENTDESK_<name>, or the older STUDYDESK_<name> (38.0 R6, D38-52)
PENDING_MOVE = None      # (legacy folder, StudentDesk folder) while the data still waits for its one-time move (38.0 R6)

def machine_data_dir():
    """Where the data lives once the portal is installed to start at boot for every Windows user (install_autostart.ps1)."""
    base = _df.machine_base()
    return os.path.join(base, _df.NAME) if base else None

def default_data_dir():
    """STUDENTDESK_DATA (or the older STUDYDESK_DATA) if set; else the StudentDesk folder (38.0 R6, D38-54); else, until the one-time move
    has been done, the folder an older version used (StudyDesk and its variants), so the portal never starts without its data."""
    global PENDING_MOVE
    folder, PENDING_MOVE = _df.resolve()
    return folder

DATA_DIR = default_data_dir()

def move_data_folder():
    """The one-time move into the StudentDesk folder (38.0 R6, D38-55), when the data is still in a legacy folder. Copies, checks, then
    switches; the old folder is left as it was. Returns (message for admins or None, ok). Does nothing once done."""
    global DATA_DIR, PENDING_MOVE
    if not PENDING_MOVE: return None, True
    folder, msg, ok = _df.migrate(*PENDING_MOVE)
    if ok: DATA_DIR, PENDING_MOVE = folder, None
    return msg, ok

def paths(data_dir=None):
    d = data_dir or DATA_DIR
    return {"data": d, "db": os.path.join(d, "portal.db"), "media": os.path.join(d, "media"), "backups": os.path.join(d, "backups"),
            "uploads": os.path.join(d, "uploads"), "certs": os.path.join(d, "certs"), "secret": os.path.join(d, "secret.key")}

def ensure_dirs(data_dir=None):
    p = paths(data_dir)
    for k in ("data", "media", "backups", "uploads", "certs"):
        os.makedirs(p[k], exist_ok=True)
    return p

def adopt_legacy_data(data_dir=None):
    """Version 1 kept its data inside the program folder (data/portal.db and static/media).
    If the new data folder is empty and old data is found, copy it across once (the originals are left in place)."""
    p = ensure_dirs(data_dir)
    if os.path.exists(p["db"]):
        return None
    old_db = os.path.join(APP_DIR, "data", "portal.db")
    if not os.path.exists(old_db):
        return None
    shutil.copy2(old_db, p["db"])
    for extra in ("portal.db-wal", "portal.db-shm"):
        src = os.path.join(APP_DIR, "data", extra)
        if os.path.exists(src): shutil.copy2(src, os.path.join(p["data"], extra))
    old_key = os.path.join(APP_DIR, "data", "secret.key")
    if os.path.exists(old_key) and not os.path.exists(p["secret"]): shutil.copy2(old_key, p["secret"])
    old_media = os.path.join(APP_DIR, "static", "media")
    n = 0
    if os.path.isdir(old_media):
        for fn in os.listdir(old_media):
            if fn.startswith("."): continue
            dst = os.path.join(p["media"], fn)
            if not os.path.exists(dst): shutil.copy2(os.path.join(old_media, fn), dst); n += 1
    return f"Copied the data from the previous version ({old_db}) and {n} pictures into {p['data']}."
