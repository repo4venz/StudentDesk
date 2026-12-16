"""Optional off-site copies of every backup: Box, a NAS or server by SFTP/FTP, a home NAS by SMB, Google Drive and OneDrive.
Each destination is switched on or off on its own, only once it's fully set up, and keeps its own last result in plain words;
the technical detail of any failure goes to Admin > Error log. Copies can be encrypted with each destination's own passphrase,
so a lost NAS disk or cloud account doesn't expose the family's data.

38.0 (D38-15, V38-B9): every copy that leaves the laptop must be encrypted (a destination without a passphrase isn't ready, unless an
admin switches the rule off); the SFTP server's identity (host key) is remembered on the first copy and checked before the password is
sent; and a NAS share is used only when its address is inside the home network range."""
import datetime, subprocess, base64, glob, hashlib, hmac, json, math, os, shutil, socket, threading, time, traceback, urllib.error, urllib.parse, urllib.request, uuid
from . import db, backup, timekeeper, problems, origin
from .fieldrules import whole_number
from .friendly import Problem, why, details

OAUTH = "https://oauth2.googleapis.com"
DRIVE = "https://www.googleapis.com"
SCOPE = "https://www.googleapis.com/auth/drive.file"
MAGIC = b"SDBK1"

# 38.0 R6 (D38-57): copies are named StudentDesk-offsite-<stamp>; copies made before 38.0 (StudyDesk-offsite-...) are still listed, deleted
# and pruned, in order of the date stamp in the name. A destination saved without a folder keeps the folder it has always used.
COPY_PREFIX = "StudentDesk-offsite-"
OLD_FOLDER, OLD_DIR = "StudyDesk backups", "/StudyDesk"
DRIVE_NAMES = "(name contains 'StudentDesk-offsite-' or name contains 'StudyDesk-offsite-')"
def is_copy_name(n):
    import re as _re
    return bool(_re.fullmatch(COPY_NAME, n or ""))
def _order(n):
    import re as _re
    m = _re.search(r"-offsite-(\d{8}-\d{6})", n or ""); return (m.group(1) if m else "", n or "")

# ---------------------------------------------------------------- encryption
def _key(passphrase, salt):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    return base64.urlsafe_b64encode(PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=390000).derive(passphrase.encode()))

def encrypt(data, passphrase):
    from cryptography.fernet import Fernet
    salt = os.urandom(16); return MAGIC + salt + Fernet(_key(passphrase, salt)).encrypt(data)

def decrypt(blob, passphrase):
    from cryptography.fernet import Fernet, InvalidToken
    if not blob.startswith(MAGIC): return blob                       # a plain .zip backup
    try: return Fernet(_key(passphrase or "", blob[5:21])).decrypt(blob[21:])
    except InvalidToken: raise ValueError("The passphrase is wrong, or the file is damaged.")

# ---------------------------------------------------------------- a folder: the NAS share once signed in by SMB (and the old folder destination)
def to_folder(src_path, folder, keep, name):
    if not folder: raise Problem("No folder is set.")
    if not os.path.isdir(folder): raise Problem("The folder can't be reached. Check the NAS is switched on and the folder address is right.", f"Folder not found: {folder}")
    dst = os.path.join(folder, name); tmp = dst + ".part"
    shutil.copyfile(src_path, tmp); os.replace(tmp, dst)             # never leaves half a file behind
    old = sorted((f for f in glob.glob(os.path.join(folder, "*-offsite-*")) if is_copy_name(os.path.basename(f))), key=lambda f: _order(os.path.basename(f)), reverse=True)
    for f in old[int(keep):]:
        try: os.remove(f)
        except OSError: pass
    return dst

# ---------------------------------------------------------------- Google Drive
def _post(url, data, headers=None):
    req = urllib.request.Request(url, data=data if isinstance(data, bytes) else urllib.parse.urlencode(data).encode(), headers=headers or {}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r: return json.loads(r.read() or b"{}")

def _call(method, url, token, data=None, headers=None):
    h = {"Authorization": f"Bearer {token}"}; h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read(); return json.loads(body) if body else {}

def device_start(client_id):
    """Step 1 of the one-time sign-in: returns a code the admin types at google.com/device."""
    return _post(f"{OAUTH}/device/code", {"client_id": client_id, "scope": SCOPE})

def device_poll(client_id, client_secret, device_code):
    """Step 2: returns the refresh token once the admin has approved, or None while waiting."""
    try:
        r = _post(f"{OAUTH}/token", {"client_id": client_id, "client_secret": client_secret, "device_code": device_code, "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
    except urllib.error.HTTPError as e:
        err = json.loads(e.read() or b"{}").get("error", "")
        if err in ("authorization_pending", "slow_down"): return None
        if err == "expired_token": raise Problem("The sign-in code expired before it was approved. Press Sign in to Google Drive to get a new code.", f"Google said: {err}")
        if err == "access_denied": raise Problem("Access was refused on the Google page. Press Sign in to Google Drive and choose Allow.", f"Google said: {err}")
        raise Problem("Google didn't finish the sign-in. Press Sign in to Google Drive to start again.", f"Google said: {err or e.code}")
    return r.get("refresh_token")

def access_token(s):
    try:
        r = _post(f"{OAUTH}/token", {"client_id": s.get("gdrive_client_id", ""), "client_secret": s.get("gdrive_client_secret", ""), "refresh_token": s.get("gdrive_refresh", ""), "grant_type": "refresh_token"})
    except urllib.error.HTTPError as e:
        if e.code in (400, 401): raise Problem("The Google Drive sign-in has expired or was removed. Sign in to Google Drive again in its section.", f"Google answered {e.code}: {e.read()[:300]!r}")
        raise
    if "access_token" not in r: raise Problem("Google didn't accept the saved sign-in. Sign in to Google Drive again in its section.", str(r)[:300])
    return r["access_token"]

def drive_folder(token, name, known_id=""):
    if known_id: return known_id
    q = urllib.parse.quote(f"name = '{name}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false")
    found = _call("GET", f"{DRIVE}/drive/v3/files?q={q}&fields=files(id,name)", token).get("files", [])
    if found: return found[0]["id"]
    meta = json.dumps({"name": name, "mimeType": "application/vnd.google-apps.folder"}).encode()
    return _call("POST", f"{DRIVE}/drive/v3/files?fields=id", token, meta, {"Content-Type": "application/json"})["id"]

def to_drive(s, src_path, keep, name):
    token = access_token(s); folder = drive_folder(token, s.get("gdrive_folder") or OLD_FOLDER, s.get("gdrive_folder_id", ""))
    boundary = uuid.uuid4().hex
    meta = json.dumps({"name": name, "parents": [folder]}).encode()
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode() + meta +
            f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode() + open(src_path, "rb").read() + f"\r\n--{boundary}--\r\n".encode())
    up = _call("POST", f"{DRIVE}/upload/drive/v3/files?uploadType=multipart&fields=id,name,size", token, body, {"Content-Type": f"multipart/related; boundary={boundary}"})
    q = urllib.parse.quote(f"'{folder}' in parents and {DRIVE_NAMES} and trashed = false")
    files = sorted((f for f in _call("GET", f"{DRIVE}/drive/v3/files?q={q}&fields=files(id,name)&pageSize=200", token).get("files", []) if is_copy_name(f.get("name"))),
                   key=lambda f: _order(f["name"]), reverse=True)
    for f in files[int(keep):]:
        try: _call("DELETE", f"{DRIVE}/drive/v3/files/{f['id']}", token)
        except Exception: pass
    return folder, up.get("id")

# ---------------------------------------------------------------- one run, and the daily schedule
RUNNER = subprocess.run

def smb_root(path):
    """\\\\server\\share\\folder -> \\\\server\\share (what Windows connects to)."""
    parts = [p for p in path.replace("/", "\\").split("\\") if p]
    if len(parts) < 2: raise Problem("The NAS folder address must look like //nas/share/folder.")
    return "\\\\" + parts[0] + "\\" + parts[1]

RESOLVE = socket.getaddrinfo

def nas_outside_home(path, s):
    """The NAS addresses outside the home range ([] when all are inside, None when the name can't be looked up: the copy then says the
    NAS can't be found). Stops a backup, with the NAS password, going to a machine on another network."""
    parts = [p for p in (path or "").replace("/", "\\").split("\\") if p]
    if not parts: return None
    host = parts[0].strip("[]")
    try: addrs = {ai[4][0] for ai in RESOLVE(host, 445, 0, socket.SOCK_STREAM)}
    except (OSError, UnicodeError): return None
    return sorted(a for a in addrs if not origin.in_home(a.split("%")[0], s))

def smb_connect(path, user, password, s=None):
    """Signs in to the NAS share with its SMB username and password (Windows 'net use'), only for the copy."""
    if os.name != "nt" and RUNNER is subprocess.run: raise Problem("Copying to a NAS share works only when the portal runs on Windows.")
    out = nas_outside_home(path, s or {}) if s is not None else None
    if out: raise Problem("The NAS address is outside the home network range, so nothing was sent and its password wasn't used. Check the NAS folder address, "
                          "or add the NAS's network on Admin > Network.", f"{smb_root(path)} resolves to {', '.join(out)}, outside {(s or {}).get('home_cidrs') or origin.DEFAULT_HOME}")
    r = RUNNER(["net", "use", smb_root(path), password, "/user:" + user, "/persistent:no"], capture_output=True, text=True)
    if getattr(r, "returncode", 0) != 0:
        err = (getattr(r, "stderr", "") or "").strip()
        if "53" in err[:40] or "67" in err[:40] or "not found" in err.lower(): raise Problem("The NAS couldn't be found on the network. Check it's switched on and the folder address is right.", "net use: " + err[:400])
        raise Problem("The NAS refused the username or password.", "net use: " + err[:400])

def smb_disconnect(path):
    try: RUNNER(["net", "use", smb_root(path), "/delete", "/y"], capture_output=True, text=True)
    except Exception: pass

def _prune(names, keep):
    old = sorted((n for n in names if is_copy_name(n)), key=_order)
    return old[:-keep] if keep and len(old) > keep else []

def to_ftp(src, s, keep, name):
    """FTP (or FTP over TLS) with a username and password, on any port."""
    import ftplib
    ftp = (ftplib.FTP_TLS if s.get("offsite_ftp_tls") == "1" else ftplib.FTP)()
    ftp.connect(s.get("offsite_remote_host", ""), int(s.get("offsite_remote_port") or 21), timeout=60)
    ftp.login(s.get("offsite_remote_user", ""), s.get("offsite_remote_password", ""))
    if s.get("offsite_ftp_tls") == "1": ftp.prot_p()
    folder = s.get("offsite_remote_dir") or OLD_DIR
    try: ftp.cwd(folder)
    except ftplib.error_perm: ftp.mkd(folder); ftp.cwd(folder)
    with open(src, "rb") as fh: ftp.storbinary(f"STOR {name}", fh)
    for old in _prune(ftp.nlst(), keep): ftp.delete(old)
    ftp.quit(); return f"FTP {s.get('offsite_remote_host')}:{s.get('offsite_remote_port')}{folder}"

def host_fingerprint(key):
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")

def sftp_open(paramiko, s, pin=None):
    """A signed-in SFTP transport. V38-B9: the server's host key is checked before the password is sent; the first one seen is remembered
    (pin), and a different one later stops the copy."""
    t = paramiko.Transport((s.get("offsite_remote_host", ""), int(s.get("offsite_remote_port") or 22)))
    try:
        if not hasattr(t, "start_client"):                               # a stand-in transport without a handshake (the tests' fakes)
            t.connect(username=s.get("offsite_remote_user", ""), password=s.get("offsite_remote_password", "")); return t
        t.start_client(timeout=30)
        fp = host_fingerprint(t.get_remote_server_key()); known = (s.get("offsite_sftp_hostkey") or "").strip()
        if known and not hmac.compare_digest(known, fp):
            raise Problem("The SFTP server's identity has changed since the first copy, so nothing was sent and its password wasn't given. If you replaced or "
                          "reinstalled the server, press \"Forget the server's identity\" in the SFTP section, then try again.", f"host key {fp}; expected {known}")
        if not known and pin: pin(fp)
        t.auth_password(s.get("offsite_remote_user", ""), s.get("offsite_remote_password", ""))
        return t
    except Exception:
        t.close(); raise

def to_sftp(src, s, keep, name, pin=None):
    """SFTP (over SSH) with a username and password, on any port."""
    try: import paramiko
    except ImportError: raise Problem("A part the portal needs for SFTP isn't installed on this laptop. Run upgrade_portal as administrator to add it, then try again.", "The Python package 'paramiko' is missing.")
    t = sftp_open(paramiko, s, pin)
    try:
        sf = paramiko.SFTPClient.from_transport(t); folder = s.get("offsite_remote_dir") or OLD_DIR
        try: sf.stat(folder)
        except IOError: sf.mkdir(folder)
        sf.put(src, folder.rstrip("/") + "/" + name)
        for old in _prune(sf.listdir(folder), keep): sf.remove(folder.rstrip("/") + "/" + old)
        sf.close()
    finally: t.close()
    return f"SFTP {s.get('offsite_remote_host')}:{s.get('offsite_remote_port')}{s.get('offsite_remote_dir') or OLD_DIR}"

def box_client(s):
    """Box with Server-to-Server authentication (Client Credentials Grant), through the official box-sdk-gen SDK."""
    try: import box_sdk_gen as bx
    except ImportError: raise Problem("A part the portal needs for Box isn't installed on this laptop. Run upgrade_portal as administrator to add it, then try again.", "The Python package 'box-sdk-gen' is missing.")
    cfg = bx.CCGConfig(client_id=s.get("offsite_box_client_id", ""), client_secret=s.get("offsite_box_client_secret", ""),
                       enterprise_id=s.get("offsite_box_enterprise_id") or None, user_id=s.get("offsite_box_user_id") or None)
    return bx, bx.BoxClient(auth=bx.BoxCCGAuth(config=cfg))

def to_box(src, s, keep, name):
    """Uploads the backup into the chosen Box folder (shared with the app's service account) and keeps the newest copies."""
    folder = (s.get("offsite_box_folder_id") or "").strip()
    if not whole_number(folder): raise Problem("Box isn't fully set up: it needs the folder ID (the number at the end of the folder's web address).")
    bx, client = box_client(s)
    with open(src, "rb") as fh:
        client.uploads.upload_file(bx.UploadFileAttributes(name=name, parent=bx.UploadFileAttributesParentField(id=folder)), fh)
    items = client.folders.get_folder_items(folder, limit=1000)
    by_name = {e.name: e.id for e in (items.entries or []) if getattr(e, "type", "file") == "file"}
    for old in _prune(list(by_name), keep): client.files.delete_file_by_id(by_name[old])
    return f"Box folder {folder}"

def _http(method, url, data=None, headers=None):
    import urllib.request, urllib.error, json as _j
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=120) as r: code, body = r.status, r.read()
    except urllib.error.HTTPError as e: code, body = e.code, e.read()
    try: return code, _j.loads(body or b"{}")
    except ValueError: return code, {}

MS_LOGIN = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/{what}"
MS_GRAPH = "https://graph.microsoft.com/v1.0"
MS_SCOPE = "Files.ReadWrite offline_access"

def onedrive_start(client_id, tenant="consumers"):
    """Device sign-in: returns the code the admin enters at Microsoft's sign-in page."""
    import urllib.parse as _p
    code, r = _http("POST", MS_LOGIN.format(tenant=tenant or "consumers", what="devicecode"), _p.urlencode({"client_id": client_id, "scope": MS_SCOPE}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    if code != 200 or "device_code" not in r:
        raise Problem("Microsoft didn't accept the sign-in request. Check the Application (client) ID and the account type, and that the app allows public client flows.", str(r.get("error_description") or r.get("error") or f"Microsoft answered {code}")[:500])
    return r

def onedrive_poll(client_id, device_code, tenant="consumers"):
    """After the admin signed in: returns the refresh token, or None while Microsoft is still waiting."""
    import urllib.parse as _p
    code, r = _http("POST", MS_LOGIN.format(tenant=tenant or "consumers", what="token"), _p.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:device_code", "client_id": client_id, "device_code": device_code}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    if r.get("error") == "authorization_pending": return None
    if r.get("error") == "expired_token": raise Problem("The sign-in code expired before you signed in. Press Sign in to Microsoft to get a new code.", "Microsoft said: expired_token")
    if code != 200 or "refresh_token" not in r: raise Problem("Microsoft didn't finish the sign-in. Press Sign in to Microsoft to start again.", str(r.get("error_description") or r.get("error") or f"Microsoft answered {code}")[:500])
    return r["refresh_token"]

def to_onedrive(src, s, keep, name, save=None):
    """Uploads the backup to OneDrive with Microsoft Graph (an upload session, in 5 MB pieces) and keeps the newest copies."""
    import urllib.parse as _p
    tenant = s.get("offsite_onedrive_tenant") or "consumers"
    code, t = _http("POST", MS_LOGIN.format(tenant=tenant, what="token"), _p.urlencode({"grant_type": "refresh_token", "client_id": s.get("offsite_onedrive_client_id", ""), "refresh_token": s.get("offsite_onedrive_refresh", ""), "scope": MS_SCOPE}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    if code != 200 or "access_token" not in t: raise Problem("The OneDrive sign-in has expired or was removed. Sign in to Microsoft again in the OneDrive section.", str(t.get("error_description") or t.get("error") or code)[:500])
    if t.get("refresh_token") and save: save(t["refresh_token"])                     # Microsoft gives a new one each time
    auth = {"Authorization": "Bearer " + t["access_token"]}; folder = (s.get("offsite_onedrive_folder") or OLD_FOLDER).strip("/")
    q = _p.quote(f"{folder}/{name}")
    code, up = _http("POST", f"{MS_GRAPH}/me/drive/root:/{q}:/createUploadSession", b'{"item": {"@microsoft.graph.conflictBehavior": "replace"}}', dict(auth, **{"Content-Type": "application/json"}))
    if code not in (200, 201) or "uploadUrl" not in up: raise Problem("OneDrive didn't accept the upload. Check there's free space in your OneDrive and the folder name is allowed.", f"createUploadSession answered {code}: {str(up)[:300]}")
    total = os.path.getsize(src); step = 320 * 1024 * 16; pos = 0
    with open(src, "rb") as fh:
        while pos < total:
            chunk = fh.read(step); end = pos + len(chunk) - 1
            code, _r = _http("PUT", up["uploadUrl"], chunk, {"Content-Length": str(len(chunk)), "Content-Range": f"bytes {pos}-{end}/{total}"})
            if code not in (200, 201, 202): raise Problem("The upload to OneDrive stopped part-way. It will be tried again at the next backup.", f"Upload stopped at byte {pos} of {total} ({code})")
            pos = end + 1
    code, lst = _http("GET", f"{MS_GRAPH}/me/drive/root:/{_p.quote(folder)}:/children?$select=id,name&$top=999", None, auth)
    by_name = {i["name"]: i["id"] for i in (lst.get("value") or [])}
    for old in _prune(list(by_name), keep): _http("DELETE", f"{MS_GRAPH}/me/drive/items/{by_name[old]}", None, auth)
    return f"OneDrive folder '{folder}'"

# ---------------------------------------------------------------- destinations: set up?, switched on?, last result
DESTS = ("box", "remote", "smb", "gdrive", "onedrive", "folder")
SHOWN = ("box", "remote", "smb", "gdrive", "onedrive")          # 'folder' was removed in version 22; kept only while an old portal still has it on
DEST_NAMES = {"box": "Box", "remote": "SFTP/FTP server", "smb": "NAS (SMB)", "gdrive": "Google Drive", "onedrive": "OneDrive", "folder": "Folder (from an older version)"}
SECTION = {"box": "box", "remote": "sftp", "smb": "smb", "gdrive": "gdrive", "onedrive": "onedrive", "folder": "plan"}


def smb_ok(path):
    p = (path or "").strip()
    if not p.startswith(("//", "\\\\")): return False
    try: smb_root(p); return True
    except Problem: return False


def must_encrypt(s, x):
    """D38-15: copies to this destination leave the laptop, so they must be encrypted (the old folder destination is local)."""
    return x in SHOWN and (s.get("offsite_require_encryption") or "1") == "1"


def missing(s, x):
    """What a destination still needs before it can be switched on, in plain words (empty when it's ready)."""
    out = connection_missing(s, x)
    if must_encrypt(s, x) and not (s.get(f"offsite_pass_{x}") or "").strip():
        out.append("a passphrase to encrypt its copies (every copy that leaves this laptop must be encrypted)")
    return out


def connection_missing(s, x):
    """What a destination needs to be reached at all (listing and deleting its copies needs no passphrase)."""
    g = lambda k: (s.get(k) or "").strip()
    out = []
    if x == "box":
        if not g("offsite_box_client_id"): out.append("the Client ID")
        if not g("offsite_box_client_secret"): out.append("the Client Secret")
        if not (whole_number(g("offsite_box_enterprise_id")) or whole_number(g("offsite_box_user_id"))): out.append("the Enterprise ID")
        if not whole_number(g("offsite_box_folder_id")): out.append("the folder ID")
    elif x == "remote":
        if not g("offsite_remote_host"): out.append("the server name or address")
        if not g("offsite_remote_user"): out.append("the username")
        if not g("offsite_remote_password"): out.append("the password")
    elif x == "smb":
        if not smb_ok(g("offsite_smb_path")): out.append("the NAS folder address (like //nas/share/folder)")
        if not g("offsite_smb_user"): out.append("the NAS username")
        if not g("offsite_smb_password"): out.append("the NAS password")
    elif x == "gdrive":
        if not g("gdrive_client_id"): out.append("the OAuth client ID")
        if not g("gdrive_client_secret"): out.append("the client secret")
        if not g("gdrive_refresh"): out.append("a sign-in to Google")
    elif x == "onedrive":
        if not g("offsite_onedrive_client_id"): out.append("the Application (client) ID")
        if not g("offsite_onedrive_refresh"): out.append("a sign-in to Microsoft")
    elif x == "folder":
        if not g("offsite_folder"): out.append("the folder")
    return out


def ready(s, x): return not missing(s, x)


def and_list(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def needs_text(s, x):
    m = missing(s, x)
    return f"Not set up yet: it needs {and_list(m)}." if m else ""


def switched_on(s):
    return [x for x in DESTS if s.get(f"offsite_on_{x}") == "1"]


def result(s, x):
    """The destination's own last result: {ok, when, text, report, encrypted}, or None if it has never run."""
    try:
        r = json.loads(s.get(f"offsite_result_{x}") or "")
        return r if isinstance(r, dict) and "ok" in r else None
    except ValueError: return None


def overview(s):
    """One row per destination for the page and the Dashboard."""
    rows = []
    for x in DESTS:
        on = s.get(f"offsite_on_{x}") == "1"
        if x not in SHOWN and not on: continue
        m = missing(s, x)
        from .v36 import is_provider_ready
        rows.append({"key": x, "name": DEST_NAMES[x], "on": on, "ready": is_provider_ready(s, x), "complete": not connection_missing(s, x), "must_encrypt": must_encrypt(s, x),
                     "last_error": s.get(f"offsite_{x}_last_error") or "", "last_error_at": s.get(f"offsite_{x}_last_error_at") or "", "needs": needs_text(s, x), "needs_short": f"It needs {and_list(m)}." if m else "", "section": SECTION[x], "result": result(s, x),
                     "encrypted": bool(s.get(f"offsite_pass_{x}"))})
    return rows


LEGACY = {"folder": "folder", "gdrive": "gdrive", "smb": "smb", "box": "box", "sftp": "remote", "ftp": "remote"}

def adopt_legacy(con, s, path):
    """Before version 21 one destination was chosen (offsite_mode, plus 'Box as an extra copy' and one passphrase).
    Converts that once into the current plan, where each destination is switched on or off on its own. Returns True if it changed anything."""
    mode = s.get("offsite_mode") or "off"
    if mode == "multi": return False
    on = LEGACY.get(mode); also_box = s.get("offsite_box_also") == "1"
    for x in DESTS:
        if s.get(f"offsite_on_{x}") is None or mode != "off":
            db.set_setting(con, f"offsite_on_{x}", "1" if x == on or (x == "box" and also_box and mode != "off") else (s.get(f"offsite_on_{x}") or "0"), path)
    if mode in ("sftp", "ftp") and not s.get("offsite_remote_kind"): db.set_setting(con, "offsite_remote_kind", mode, path)
    pw = s.get("offsite_passphrase") if s.get("offsite_encrypt") == "1" else ""
    for x in ([on] if on else []) + (["box"] if also_box and mode != "off" else []):
        if pw and not s.get(f"offsite_pass_{x}"): db.set_setting(con, f"offsite_pass_{x}", pw, path)
    db.set_setting(con, "offsite_mode", "multi", path); db.set_setting(con, "offsite_box_also", "0", path)
    return True


def switch_off_unready(con, s, path):
    """A destination that's switched on but not fully set up can't work, so it's switched off. Returns their names."""
    off = []
    for x in DESTS:
        if s.get(f"offsite_on_{x}") == "1" and not ready(s, x):
            db.set_setting(con, f"offsite_on_{x}", "0", path); s[f"offsite_on_{x}"] = "0"; off.append(DEST_NAMES[x])
    return off


def legacy_status(text):
    """True for a 'last run' message written before version 24 (they listed raw errors from every destination)."""
    m = (text or "").split(": ", 1)[1] if ": " in (text or "") else ""
    return bool(text) and text.startswith(("ok ", "failed ")) and not m.startswith(("Backed up", "Not backed up", "No off-site destination"))


def record_status(con, path, s):
    """Puts the last-run message into the error log (once), split by destination when it came from an older version."""
    text = s.get("offsite_status") or ""
    if not text.startswith("failed ") or s.get("offsite_status_recorded") == text: return
    when = text[7:23]; body = text.split(": ", 1)[1] if ": " in text else text
    try: ts = datetime.datetime.fromisoformat(when)
    except ValueError: ts = None
    parts = [p.strip() for p in body.split("; ") if p.strip()] if legacy_status(text) else [body]
    for p in parts:
        dest = p.split(":", 1)[0] if ":" in p and len(p.split(":", 1)[0]) < 30 else "off-site"
        problems.record(db.data_dir_of(path), "operation", f"Off-site backup to {dest} failed" + (" (from before version 24)" if legacy_status(text) else ""),
                        shown=f"Admins saw on Off-site backups: {p}"[:2000], technical=p + ("\n\nRecorded before version 24: only this message was kept." if legacy_status(text) else ""),
                        user="(earlier run)", area="OFFSITE", ts=ts)
    db.set_setting(con, "offsite_status_recorded", text, path)


def tidy_settings(con, path, notify=True):
    """Run at every start: converts an old single-destination setting, then switches off destinations that aren't set up (admins are told why)."""
    s = db.get_settings(con, path)
    if legacy_status(s.get("offsite_status")):            # the raw message from an older version: kept in the error log, replaced by a plain one
        record_status(con, path, s)
        when = (s.get("offsite_status") or "")[7:23]
        db.set_setting(con, "offsite_status", f"failed {when}: The last off-site run before this version didn't work. Each destination's error is in the Error log; you can close this message.", path)
        db.set_setting(con, "offsite_status_recorded", db.get_settings(con, path).get("offsite_status"), path)
    adopt_legacy(con, s, path)
    s = db.get_settings(con, path)
    needs = {DEST_NAMES[x]: missing(s, x) for x in DESTS if s.get(f"offsite_on_{x}") == "1" and not ready(s, x)}
    off = switch_off_unready(con, s, path)
    if off:
        problems.record(db.data_dir_of(path), "operation", "Off-site destinations were switched off because they aren't fully set up",
                        shown=f"Admins were told: {and_list(off)} {'was' if len(off) == 1 else 'were'} switched off because {'it isn' if len(off) == 1 else 'they aren'}'t fully set up yet.",
                        technical="\n".join(f"{n}: switched on, but it needs {and_list(m)}" for n, m in needs.items()) + "\n\nBackups to these destinations would fail until they're set up.",
                        user="(start-up)", area="OFFSITE")
    if off and notify:
        db.notify(con, f"Off-site backups: {and_list(off)} {'was' if len(off) == 1 else 'were'} switched off because {'it isn' if len(off) == 1 else 'they aren'}'t fully set up yet. "
                       "Set each one up on Admin > Off-site backups, then switch it on in Destinations and schedule.", "/admin/offsite#plan", audience="admin", level="important")
    return off


def advice(x, plain):
    """Adds what to do next when the plain reason doesn't already say it."""
    if "username or password" in plain and "Check" not in plain:
        return plain + (" Check the NAS username and password in this section and press Save settings." if x == "smb" else
                        " Check the username and password in this section and press Save settings.")
    if plain.startswith("Something unexpected went wrong"):
        return plain + " Try 'Back up off-site now' again; if it happens again, the technical details show why."
    return plain


def _save_result(con, path, x, ok, text, report="", encrypted=False):
    db.set_setting(con, f"offsite_result_{x}", json.dumps({"ok": ok, "when": timekeeper.now().strftime("%Y-%m-%d %H:%M"), "text": text, "report": report, "encrypted": encrypted}), path)


def run_multi(con, s, d, db_path, reason):
    """Backs up to every destination that's switched on and set up, each encrypted with its own passphrase if one is set.
    Each destination keeps its own result; failures get an error report with the technical detail, and admins are told."""
    for x in [x for x in switched_on(s) if not ready(s, x)]:
        problems.record(d, "operation", f"Off-site backup to {DEST_NAMES[x]} skipped: not fully set up", shown=f"Not backed up: it isn't fully set up (it needs {and_list(missing(s, x))}), so it was switched off.",
                        technical=f"{DEST_NAMES[x]} was switched on but needs {and_list(missing(s, x))}. It was switched off.", user="(scheduled)" if reason == "daily" else "(admin)", area="OFFSITE")
        _save_result(con, db_path, x, False, f"Not backed up: it isn't fully set up (it needs {and_list(missing(s, x))}), so it was switched off. Set it up, then switch it on again.")
    switch_off_unready(con, s, db_path)
    on = [x for x in switched_on(s) if ready(s, x)]
    if not on:
        con.commit(); con.close()
        return False, "No off-site destination is switched on yet, so this backup stayed on this laptop. Set one up, then switch it on in Destinations and schedule."
    src = backup.make_backup(d, f"offsite-{reason}"); stamp = timekeeper.now().strftime("%Y%m%d-%H%M%S")
    keep = max(2, math.ceil(int(s.get("offsite_keep_days") or 182) / max(1, int(s.get("offsite_every_days") or 1))))
    done, bad = [], []
    for x in on:
        pw = s.get(f"offsite_pass_{x}") or ""; tmp = None
        try:
            if pw:
                name = f"{COPY_PREFIX}{stamp}.sdbk"; tmp = os.path.join(d, "uploads", f"{x}-{name}"); open(tmp, "wb").write(encrypt(open(src, "rb").read(), pw)); up = tmp
            else: name, up = f"{COPY_PREFIX}{stamp}.zip", src
            if x == "box": to_box(up, s, keep, name)
            elif x == "remote":
                if s.get("offsite_remote_kind") == "ftp": to_ftp(up, s, keep, name)
                else: to_sftp(up, s, keep, name, pin=lambda v: (db.set_setting(con, "offsite_sftp_hostkey", v, db_path), con.commit()))
            elif x == "smb":
                smb_connect(s.get("offsite_smb_path", ""), s.get("offsite_smb_user", ""), s.get("offsite_smb_password", ""), s)
                try: to_folder(up, s.get("offsite_smb_path", ""), keep, name)
                finally: smb_disconnect(s.get("offsite_smb_path", ""))
            elif x == "onedrive": to_onedrive(up, s, keep, name, save=lambda v: db.set_setting(con, "offsite_onedrive_refresh", v, db_path))
            elif x == "gdrive":
                fid, _ = to_drive(s, up, keep, name)
                if not s.get("gdrive_folder_id"): db.set_setting(con, "gdrive_folder_id", fid, db_path)
            else: to_folder(up, s.get("offsite_folder", ""), keep, name)
            done.append(DEST_NAMES[x])
            _save_result(con, db_path, x, True, "Backed up" + (" (encrypted with its passphrase)." if pw else "."), encrypted=bool(pw))
        except Exception as e:
            plain = advice(x, why(e, DEST_NAMES[x]))
            rep = problems.write(d, f"Off-site backup to {DEST_NAMES[x]} failed", details(e), user="(scheduled)" if reason == "daily" else "(admin)", told="Not backed up: " + plain[0].lower() + plain[1:],
                                 kind="operation", area="OFFSITE-" + {"remote": "SFTP"}.get(x, x.upper()))
            bad.append(DEST_NAMES[x]); _save_result(con, db_path, x, False, "Not backed up: " + plain[0].lower() + plain[1:], report=rep)
        finally:
            if tmp and os.path.exists(tmp): os.remove(tmp)
    ok = not bad
    when = timekeeper.now().strftime("%Y-%m-%d %H:%M")
    if ok: msg = f"Backed up off-site to {and_list(done)}."
    elif done: msg = f"Backed up to {and_list(done)}, but not to {and_list(bad)}: each destination's section below says what to do."
    else: msg = f"Not backed up to {and_list(bad)}: each destination's section below says what to do."
    db.set_setting(con, "offsite_status", ("ok " if ok else "failed ") + when + ": " + msg, db_path)
    db.set_setting(con, "offsite_last", timekeeper.now().strftime("%Y-%m-%d"), db_path)
    if bad: db.notify(con, f"Off-site backup to {and_list(bad)} failed. Admin > Off-site backups shows what to do.", "/admin/offsite", audience="admin", level="urgent", ref="offsite")
    db.log(con, None, "Off-site backup", msg[:200]); con.commit(); con.close()
    return ok, msg


def _days_since(last, now):
    try: return (now.date() - datetime.datetime.strptime(last[:10], "%Y-%m-%d").date()).days
    except Exception: return 9999


def run(db_path, reason="daily"):
    con = db.connect(db_path); s = db.get_settings(con, db_path); d = db.data_dir_of(db_path)
    if adopt_legacy(con, s, db_path): s = db.get_settings(con, db_path)
    return run_multi(con, s, d, db_path, reason)


def due(s, now=None):
    now = now or timekeeper.now()
    return (any(ready(s, x) for x in switched_on(s)) and _days_since(s.get("offsite_last"), now) >= max(1, int(s.get("offsite_every_days") or 1))
            and now.strftime("%H:%M") >= (s.get("offsite_time") or "02:00"))


def start_schedule(db_path):
    def loop():
        while True:
            try:
                con = db.connect(db_path); s = db.get_settings(con, db_path); con.close()
                if due(s): run(db_path, "daily")
            except Exception as e: problems.background(db.data_dir_of(db_path), "The off-site backup schedule", e, "OFFSITE")
            time.sleep(600)
    threading.Thread(target=loop, daemon=True).start()


# ---------------------------------------------------------------- copies already off-site: list them, and delete the ones the admin picks
COPY_NAME = r"(?:StudentDesk|StudyDesk)-offsite-\d{8}-\d{6}\.(zip|sdbk)"
LOCAL = lambda path: path            # the folder a NAS share is reached at (tests point this at a local folder)


def _when(name):
    import re as _re
    m = _re.search(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", name)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}:{m.group(6)}" if m else ""


def _copies(items):
    import re as _re
    out = [{"name": n, "id": i, "size": sz, "when": _when(n), "encrypted": n.endswith(".sdbk")} for n, i, sz in items if _re.fullmatch(COPY_NAME, n or "")]
    return sorted(out, key=lambda c: _order(c["name"]), reverse=True)


def _drive_folder_id(s, token):
    q = urllib.parse.quote(f"name = '{(s.get('gdrive_folder') or OLD_FOLDER).replace(chr(39), '')}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false")
    found = _call("GET", f"{DRIVE}/drive/v3/files?q={q}&fields=files(id,name)", token).get("files", [])
    return s.get("gdrive_folder_id") or (found[0]["id"] if found else "")


def _onedrive_auth(s, save=None):
    import urllib.parse as _p
    code, t = _http("POST", MS_LOGIN.format(tenant=s.get("offsite_onedrive_tenant") or "consumers", what="token"), _p.urlencode({"grant_type": "refresh_token", "client_id": s.get("offsite_onedrive_client_id", ""),
                    "refresh_token": s.get("offsite_onedrive_refresh", ""), "scope": MS_SCOPE}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    if code != 200 or "access_token" not in t: raise Problem("The OneDrive sign-in has expired or was removed. Sign in to Microsoft again in the OneDrive section.", str(t)[:300])
    if t.get("refresh_token") and save: save(t["refresh_token"])
    return {"Authorization": "Bearer " + t["access_token"]}


def copies(s, x, action="list", names=(), save=None, pin=None):
    """Lists the backups at a destination (newest first), or deletes the named ones. Only files named like the portal's own backups are ever touched.
    Returns the list, or (deleted names, names that couldn't be deleted)."""
    import re as _re
    if connection_missing(s, x): raise Problem(f"{DEST_NAMES[x]} isn't fully set up: it needs {and_list(connection_missing(s, x))}.")
    names = [n for n in names if _re.fullmatch(COPY_NAME, n or "")]
    done, bad = [], []
    if x in ("smb", "folder"):
        path = s.get("offsite_smb_path" if x == "smb" else "offsite_folder", "")
        if x == "smb": smb_connect(path, s.get("offsite_smb_user", ""), s.get("offsite_smb_password", ""), s)
        try:
            base = LOCAL(path)
            if not os.path.isdir(base): raise Problem("The folder can't be reached. Check the NAS is switched on and the folder address is right.", f"Folder not found: {path}")
            have = _copies((n, n, os.path.getsize(os.path.join(base, n))) for n in os.listdir(base))
            if action == "list": return have
            for n in names:
                if n in {c["name"] for c in have}:
                    try: os.remove(os.path.join(base, n)); done.append(n)
                    except OSError: bad.append(n)
                else: bad.append(n)
        finally:
            if x == "smb": smb_disconnect(path)
    elif x == "remote" and s.get("offsite_remote_kind") == "ftp":
        import ftplib
        ftp = (ftplib.FTP_TLS if s.get("offsite_ftp_tls") == "1" else ftplib.FTP)()
        ftp.connect(s.get("offsite_remote_host", ""), int(s.get("offsite_remote_port") or 21), timeout=60); ftp.login(s.get("offsite_remote_user", ""), s.get("offsite_remote_password", ""))
        if s.get("offsite_ftp_tls") == "1": ftp.prot_p()
        try:
            ftp.cwd(s.get("offsite_remote_dir") or OLD_DIR); have = _copies((n, n, 0) for n in ftp.nlst())
            if action == "list": return have
            for n in names:
                if n not in {c["name"] for c in have}: bad.append(n); continue
                try: ftp.delete(n); done.append(n)
                except Exception: bad.append(n)
        finally: ftp.quit()
    elif x == "remote":
        try: import paramiko
        except ImportError: raise Problem("A part the portal needs for SFTP isn't installed on this laptop. Run upgrade_portal as administrator to add it, then try again.", "paramiko is missing")
        t = sftp_open(paramiko, s, pin)
        try:
            sf = paramiko.SFTPClient.from_transport(t); folder = (s.get("offsite_remote_dir") or OLD_DIR).rstrip("/")
            have = _copies((n, n, 0) for n in sf.listdir(folder))
            if action == "list": sf.close(); return have
            for n in names:
                if n in {c["name"] for c in have}:
                    try: sf.remove(folder + "/" + n); done.append(n)
                    except Exception: bad.append(n)
                else: bad.append(n)
            sf.close()
        finally: t.close()
    elif x == "box":
        bx, client = box_client(s); folder = (s.get("offsite_box_folder_id") or "").strip()
        items = client.folders.get_folder_items(folder, limit=1000)
        have = _copies((e.name, e.id, getattr(e, "size", 0) or 0) for e in (items.entries or []) if getattr(e, "type", "file") == "file")
        if action == "list": return have
        ids = {c["name"]: c["id"] for c in have}
        for n in names:
            try: client.files.delete_file_by_id(ids[n]); done.append(n)
            except Exception: bad.append(n)
    elif x == "gdrive":
        token = access_token(s); fid = _drive_folder_id(s, token)
        if not fid: return [] if action == "list" else ([], list(names))
        q = urllib.parse.quote(f"'{fid}' in parents and {DRIVE_NAMES} and trashed = false")
        have = _copies((f["name"], f["id"], int(f.get("size") or 0)) for f in _call("GET", f"{DRIVE}/drive/v3/files?q={q}&fields=files(id,name,size)&pageSize=1000", token).get("files", []))
        if action == "list": return have
        ids = {c["name"]: c["id"] for c in have}
        for n in names:
            try: _call("DELETE", f"{DRIVE}/drive/v3/files/{ids[n]}", token); done.append(n)
            except Exception: bad.append(n)
    elif x == "onedrive":
        import urllib.parse as _p
        auth = _onedrive_auth(s, save); folder = (s.get("offsite_onedrive_folder") or OLD_FOLDER).strip("/")
        code, lst = _http("GET", f"{MS_GRAPH}/me/drive/root:/{_p.quote(folder)}:/children?$select=id,name,size&$top=999", None, auth)
        if code == 404: return [] if action == "list" else ([], list(names))
        if code != 200: raise Problem("OneDrive didn't list the folder. Try again later.", f"children answered {code}: {str(lst)[:300]}")
        have = _copies((i["name"], i["id"], int(i.get("size") or 0)) for i in (lst.get("value") or []))
        if action == "list": return have
        ids = {c["name"]: c["id"] for c in have}
        for n in names:
            code, _r = _http("DELETE", f"{MS_GRAPH}/me/drive/items/{ids[n]}", None, auth) if n in ids else (404, {})
            (done if code in (200, 204) else bad).append(n)
    return done, bad
