"""The hidden recovery ("god mode") account. It is not a portal user and appears nowhere in the portal.
It can only be set up and switched on from this laptop (manage.py), only works from this laptop (localhost),
only for a short time after being switched on, and can only recover the parent account."""
import json, os, secrets, datetime
from werkzeug.security import generate_password_hash, check_password_hash

def _f(data_dir, name): return os.path.join(data_dir, name)

def config(data_dir):
    try: return json.load(open(_f(data_dir, ".recovery.json")))
    except Exception: return None

def setup(data_dir, username, password):
    path = "r-" + secrets.token_urlsafe(9).replace("_", "x").replace("-", "y")
    json.dump({"username": username.strip().lower(), "hash": generate_password_hash(password), "path": path, "created": datetime.datetime.now().isoformat(timespec="seconds"), "failures": 0},
              open(_f(data_dir, ".recovery.json"), "w"))
    return path

def arm(data_dir, minutes=15):
    until = (datetime.datetime.now() + datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")
    json.dump({"until": until}, open(_f(data_dir, ".recovery_armed"), "w")); return until

def disarm(data_dir):
    try: os.remove(_f(data_dir, ".recovery_armed"))
    except OSError: pass

def armed_until(data_dir):
    try: return json.load(open(_f(data_dir, ".recovery_armed")))["until"]
    except Exception: return ""

def armed(data_dir):
    try: return datetime.datetime.fromisoformat(json.load(open(_f(data_dir, ".recovery_armed")))["until"]) > datetime.datetime.now()
    except Exception: return False

def check(data_dir, username, password):
    c = config(data_dir)
    if not c: return False
    pw_ok = check_password_hash(c["hash"], password)                # V38-B31: always checked, so a wrong name isn't answered faster
    ok = username.strip().lower() == c["username"] and pw_ok
    c["failures"] = 0 if ok else c.get("failures", 0) + 1
    json.dump(c, open(_f(data_dir, ".recovery.json"), "w"))
    if c["failures"] >= 5: disarm(data_dir)          # five wrong tries switch recovery off again
    return ok
