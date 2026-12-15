"""Keeps secrets (API key, email password, DNS token) encrypted at rest.
On Windows: DPAPI, tied to the Windows user account. Elsewhere: Fernet with a key file in the data folder."""
import base64, os, sys

def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes
    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))); blob_out = BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out))  # CRYPTPROTECT_UI_FORBIDDEN
    if not ok: raise OSError("DPAPI failed")
    try: return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally: ctypes.windll.kernel32.LocalFree(blob_out.pbData)

def _fernet(data_dir):
    from cryptography.fernet import Fernet
    kf = os.path.join(data_dir, "vault.key")
    if not os.path.exists(kf):
        with open(kf, "wb") as f: f.write(Fernet.generate_key())
        try: os.chmod(kf, 0o600)
        except OSError: pass
    return Fernet(open(kf, "rb").read())

def machine_mode(data_dir):
    """Installed for every Windows user: the portal runs as a background task, so secrets use a key file that only administrators can read
    (folder permissions), instead of Windows' per-user protection, which other accounts can't unlock."""
    return os.path.exists(os.path.join(data_dir, "machine.flag"))

def protect(value, data_dir):
    if not value: return ""
    raw = value.encode("utf-8")
    if os.name == "nt" and not machine_mode(data_dir):
        try: return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode()
        except Exception: pass
    try: return "fernet:" + _fernet(data_dir).encrypt(raw).decode()
    except Exception: return "plain:" + base64.b64encode(raw).decode()

def reveal(stored, data_dir):
    if not stored: return ""
    try:
        if stored.startswith("dpapi:"): return _dpapi(base64.b64decode(stored[6:]), False).decode("utf-8")
        if stored.startswith("fernet:"): return _fernet(data_dir).decrypt(stored[7:].encode()).decode("utf-8")
        if stored.startswith("plain:"): return base64.b64decode(stored[6:]).decode("utf-8")
    except Exception:
        return ""
    return stored  # an old unencrypted value from version 1

def method(stored):
    return {"dpapi": "Windows protected (DPAPI)", "fernet": "encrypted", "plain": "stored without encryption"}.get((stored or "").split(":")[0], "not encrypted") if stored else "not set"
