"""Program versions: a copy of the program is kept before each upgrade, so an admin can roll back (with the data backup made at that moment)."""
import json, os, shutil, datetime

SKIP = {".venv", "__pycache__", ".git", "data"}

def store(data_dir): return os.path.join(data_dir, "program_versions")

def snapshot_program(app_dir, data_dir, version, data_backup=""):
    d = os.path.join(store(data_dir), f"{version}-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}")
    shutil.copytree(app_dir, d, ignore=lambda p, names: [n for n in names if n in SKIP or n.endswith(".pyc")])
    json.dump({"version": version, "saved": datetime.datetime.now().isoformat(timespec="seconds"), "data_backup": data_backup}, open(os.path.join(d, "version.json"), "w"))
    return d

def list_snapshots(data_dir):
    out = []
    if os.path.isdir(store(data_dir)):
        for n in sorted(os.listdir(store(data_dir)), reverse=True):
            try: out.append(dict(json.load(open(os.path.join(store(data_dir), n, "version.json"))), name=n))
            except Exception: pass
    return out

def restore_program(data_dir, name, app_dir):
    """Copies a saved program back over the program folder (Python packages in .venv are left alone)."""
    src = os.path.join(store(data_dir), name)
    if not os.path.isfile(os.path.join(src, "version.json")): raise ValueError("No saved program version called " + name)
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src); dst = os.path.join(app_dir, rel) if rel != "." else app_dir
        os.makedirs(dst, exist_ok=True)
        for f in files:
            if f != "version.json": shutil.copy2(os.path.join(root, f), os.path.join(dst, f))
    return json.load(open(os.path.join(src, "version.json")))
