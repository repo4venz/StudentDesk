"""Password storage. Passwords are never stored or encrypted: they are hashed one way (scrypt, memory-hard) after mixing in a secret
"pepper" kept outside the database. Without the pepper file, a stolen database can't even be used to guess passwords.
Old hashes (from earlier versions) still work and are upgraded the next time the person signs in."""
import hashlib, hmac, os, secrets
from werkzeug.security import generate_password_hash as _gen, check_password_hash as _check

METHOD = "scrypt:32768:8:1"          # about 32 MB of memory per guess
PREFIX = "pep1$"

def _data_dir():
    try:
        from flask import current_app
        return current_app.config["PATHS"]["data"]
    except Exception:
        from . import config
        return config.paths()["data"]

def pepper(data_dir=None):
    fn = os.path.join(data_dir or _data_dir(), "pepper.key")
    if not os.path.exists(fn):
        with open(fn, "w") as f: f.write(secrets.token_hex(32))
        try: os.chmod(fn, 0o600)
        except OSError: pass
    return bytes.fromhex(open(fn).read().strip())

def _mix(pw, data_dir=None):
    return hmac.new(pepper(data_dir), (pw or "").encode("utf-8"), hashlib.sha256).hexdigest()

def generate_password_hash(pw, data_dir=None):
    return PREFIX + _gen(_mix(pw, data_dir), method=METHOD)

def check_password_hash(stored, pw, data_dir=None):
    if not stored or pw is None: return False
    try:
        if stored.startswith(PREFIX): return _check(stored[len(PREFIX):], _mix(pw, data_dir))
        return _check(stored, pw)                      # an older, un-peppered hash
    except Exception:
        return False

def needs_upgrade(stored): return not (stored or "").startswith(PREFIX + METHOD.split(":")[0])
