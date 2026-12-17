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

_STAND_IN = PREFIX + _gen(secrets.token_hex(32), method=METHOD)   # made once, when the portal starts, never during a sign-in

def dummy_check(pw, data_dir=None):
    """V38-B31: the same work as checking a real password (the pepper, then scrypt with the same settings), for a name that doesn't exist
    or an account that can't sign in, so how long the answer takes doesn't tell real usernames apart. Always False."""
    check_password_hash(_STAND_IN, pw or "", data_dir)
    return False

def needs_upgrade(stored): return not (stored or "").startswith(PREFIX + METHOD.split(":")[0])
