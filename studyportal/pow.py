"""Version 38 (R2): the built-in check that a person, not a script, is sending a sign-in form (D38-11).

No third party, no picture puzzles, and it works when the internet is down: the page gets a signed challenge, the browser finds a
number whose SHA-256 with the challenge starts with enough zero bits (a fraction of a second for one person, expensive for a
script sending thousands), and the server checks it once. A challenge is signed with the portal's own key, expires after
10 minutes and can be used only once.

    token = challenge(key, "login", bits)      -> put in the form (hidden field pow_token)
    ok, why = verify(key, "login", token, nonce)   (nonce from the hidden field pow_nonce, filled in by static/pow.js)
"""
import base64, hashlib, hmac, json, secrets, threading, time

TTL = 600                 # seconds a challenge stays valid
DEFAULT_BITS = 16         # about 65,000 tries: well under a second on a phone
STRICT_BITS = 19          # under attack: about half a million tries (a second or two on a phone)
MAX_BITS = 24

_used = {}                # challenge id -> expiry (single use); pruned as it grows
_lock = threading.Lock()


def _b64(b): return base64.urlsafe_b64encode(b).decode().rstrip("=")
def _unb64(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(key, payload):
    k = key if isinstance(key, bytes) else str(key).encode()
    return _b64(hmac.new(k, b"studentdesk-pow|" + payload.encode(), hashlib.sha256).digest())


def challenge(key, purpose, bits=DEFAULT_BITS, now=None):
    """A signed challenge for one form. purpose ties it to the form it was made for (login, code, reset, activate ...)."""
    bits = max(8, min(int(bits or DEFAULT_BITS), MAX_BITS))
    body = _b64(json.dumps({"p": purpose, "n": secrets.token_hex(16), "b": bits, "t": int(now if now is not None else time.time())}, separators=(",", ":")).encode())
    return f"{body}.{_sign(key, body)}"


def leading_zero_bits(digest):
    n = 0
    for byte in digest:
        if byte == 0: n += 8; continue
        n += 8 - byte.bit_length(); break
    return n


def solve(token, limit=1 << 26):
    """Finds a nonce (used by the tests; the browser does this in static/pow.js)."""
    data = json.loads(_unb64(token.split(".")[0]))
    pre = (data["n"] + ":").encode()
    for i in range(limit):
        if leading_zero_bits(hashlib.sha256(pre + str(i).encode()).digest()) >= data["b"]: return str(i)
    return None


def verify(key, purpose, token, nonce, min_bits=0, now=None):
    """(True, '') or (False, a reason for the log). Each challenge works once."""
    try:
        body, sig = (token or "").split(".", 1)
        if not hmac.compare_digest(sig, _sign(key, body)): return False, "bad signature"
        data = json.loads(_unb64(body))
    except (ValueError, TypeError, json.JSONDecodeError):
        return False, "malformed"
    t = int(now if now is not None else time.time())
    if data.get("p") != purpose: return False, "made for another form"
    if not isinstance(data.get("t"), int) or not (data["t"] - 30 <= t <= data["t"] + TTL): return False, "expired"
    if int(data.get("b", 0)) < min_bits: return False, "too easy for the current level"
    nonce = str(nonce or "")
    from .fieldrules import whole_number
    if not whole_number(nonce) or len(nonce) > 12: return False, "no answer"
    if leading_zero_bits(hashlib.sha256(f"{data['n']}:{nonce}".encode()).digest()) < int(data["b"]): return False, "wrong answer"
    with _lock:
        if len(_used) > 20000:
            for k in [k for k, exp in _used.items() if exp < t]: _used.pop(k, None)
        if data["n"] in _used: return False, "already used"
        _used[data["n"]] = t + TTL + 60
    return True, ""
