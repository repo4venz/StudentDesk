"""Version 38 (R2): automatic prevention.

Detectors watch sign-ins, traps, forged forms and access refusals; each one is on by default and can be switched off on
Admin > Security > Under attack (settings det_<name>). What they do:
* ask for the browser check (studyportal/pow.py) before the next sign-in from that address or for that account;
* ban an address for a while, escalating 15 minutes -> 1 hour -> 24 hours for repeat offenders (D38-12). Only an admin makes a ban permanent;
* switch on strict mode for 30 minutes (the check for everyone from the internet, tighter rate limits) during credential stuffing.
Never automatic: banning the laptop itself, banning a home-network address because of an internet-only rule, locking an account so its
owner can't get in (an attacked account is slowed down and checked, not locked), or signing everyone out.
Everything they do is a row in security_events, which the security feed (Admin > Security > Security feed) shows.
"""
import collections, datetime, threading, time
from . import db, timekeeper

DETECTORS = {
    "guess_ip":   {"label": "Password guessing from one address", "n": 5, "window": 900},
    "stuffing":   {"label": "Credential stuffing (many addresses or many usernames)", "n": 30, "addrs": 10, "users": 10, "window": 600},
    "account":    {"label": "One account attacked from several addresses", "n": 10, "window": 900},
    "probe":      {"label": "Probing for weaknesses (traps and attack patterns)", "n": 3, "window": 300},
    "violations": {"label": "Repeated access-mode refusals", "n": 5, "window": 600},
}
LADDER = (15, 60, 1440)                  # minutes: first, second and later automatic bans within a week
STRICT_MINUTES = 30
STEP_UP_AFTER = 3                        # wrong passwords from one address (or for one account) before the browser check is asked for


class Windows:
    """Sliding windows of (time, value) per key, in memory, pruned as they're used."""
    def __init__(self):
        self.d = collections.defaultdict(collections.deque); self.lock = threading.Lock()

    def add(self, key, value=None, now=None):
        with self.lock: self.d[key].append((time.time() if now is None else now, value))

    def _trim(self, key, window, now):
        q = self.d.get(key)
        if q is None: return collections.deque()
        while q and q[0][0] < now - window: q.popleft()
        if not q: self.d.pop(key, None)
        return q

    def count(self, key, window, now=None):
        now = time.time() if now is None else now
        with self.lock: return len(self._trim(key, window, now))

    def distinct(self, key, window, now=None):
        now = time.time() if now is None else now
        with self.lock: return len({v for _, v in self._trim(key, window, now)})

    def prune(self, max_age=86400, now=None):
        now = time.time() if now is None else now
        with self.lock:
            for k in list(self.d):
                self._trim(k, max_age, now)

    def clear(self):
        with self.lock: self.d.clear()


W = Windows()
STATE = {"strict_until": 0.0, "strict_why": ""}


def reset():
    """Empty detector windows and no automatic strict mode: a portal starts like this (there is one per process in normal use)."""
    W.clear(); STATE["strict_until"] = 0.0; STATE["strict_why"] = ""


def on(s, name): return (s or {}).get(f"det_{name}", "1") == "1"


def event(con, kind, severity, ip="", user_id=None, detail="", action="", auto=True, dedup=None):
    """One row in the security feed. A row with the same dedup key in the last 10 minutes is counted instead of repeated."""
    if dedup:
        since = (timekeeper.now() - datetime.timedelta(minutes=10)).replace(microsecond=0).isoformat(sep=" ")
        r = con.execute("SELECT id, detail FROM security_events WHERE dedup_key = ? AND ts >= ? ORDER BY id DESC LIMIT 1", (dedup, since)).fetchone()
        if r:
            con.execute("UPDATE security_events SET repeats = COALESCE(repeats, 1) + 1, last_ts = ? WHERE id = ?", (db.now(), r["id"])); return r["id"]
    return con.execute("INSERT INTO security_events(ts, kind, severity, ip, user_id, detail, action, auto, dedup_key, repeats, last_ts) VALUES (?,?,?,?,?,?,?,?,?,1,?)",
                       (db.now(), kind, severity, (ip or "")[:64], user_id, (detail or "")[:500], (action or "")[:200], 1 if auto else 0, dedup, db.now())).lastrowid


def ban_minutes(con, ip):
    """The next step on the ladder for this address: automatic bans in the last 7 days decide it."""
    since = (timekeeper.now() - datetime.timedelta(days=7)).replace(microsecond=0).isoformat(sep=" ")
    n = con.execute("SELECT COUNT(*) FROM ip_rules WHERE cidr = ? AND action = 'block' AND source = 'auto' AND created_at >= ?", (ip, since)).fetchone()[0]
    return LADDER[min(n, len(LADDER) - 1)]


def strict(s, now=None):
    """Strict mode: switched on by an admin (sec_strict = 1) or automatically for a while during credential stuffing."""
    if (s or {}).get("sec_strict") == "1": return True
    return (time.time() if now is None else now) < STATE["strict_until"]


def start_strict(why, minutes=STRICT_MINUTES, now=None):
    now = time.time() if now is None else now
    was = now < STATE["strict_until"]
    STATE["strict_until"] = max(STATE["strict_until"], now + minutes * 60); STATE["strict_why"] = why
    return not was


def failed_signin(s, ip, origin, username, now=None):
    """Records one wrong password and says what the detectors want: {step_up, ban, stuffing, account_attacked}."""
    now = time.time() if now is None else now
    u = (username or "").strip().lower()[:80]
    W.add(("fail_ip", ip), u, now); W.add(("fail_all",), ip, now)
    if u: W.add(("fail_user", u), ip, now)
    out = {"step_up": False, "ban": False, "stuffing": False, "account_attacked": False}
    if origin == "laptop": return out
    d = DETECTORS
    ip_fails = W.count(("fail_ip", ip), d["guess_ip"]["window"], now)
    if ip_fails >= STEP_UP_AFTER: out["step_up"] = True
    if on(s, "guess_ip") and ip_fails >= d["guess_ip"]["n"]: out["ban"] = True
    if on(s, "stuffing"):
        many = W.count(("fail_all",), d["stuffing"]["window"], now) >= d["stuffing"]["n"] and W.distinct(("fail_all",), d["stuffing"]["window"], now) >= d["stuffing"]["addrs"]
        users = W.distinct(("fail_ip", ip), d["stuffing"]["window"], now) >= d["stuffing"]["users"]
        if many or users: out["stuffing"] = True
    if u and on(s, "account"):
        if W.count(("fail_user", u), d["account"]["window"], now) >= d["account"]["n"] and W.distinct(("fail_user", u), d["account"]["window"], now) >= 2:
            out["account_attacked"] = True
    return out


def needs_check(s, origin, ip, username=None, now=None):
    """Whether the browser check is asked for on a sign-in, code or reset form."""
    if origin == "laptop": return False
    if origin == "internet" and ((s or {}).get("pow_internet", "1") == "1" or strict(s, now)): return True
    if (s or {}).get("pow_home") == "1": return True
    now = time.time() if now is None else now
    if W.count(("fail_ip", ip), DETECTORS["guess_ip"]["window"], now) >= STEP_UP_AFTER: return True
    u = (username or "").strip().lower()[:80]
    if u and W.count(("fail_user", u), DETECTORS["account"]["window"], now) >= STEP_UP_AFTER: return True
    return False


def probe_hit(s, ip, now=None):
    """A trap or attack-pattern hit: True when the address should be banned now."""
    W.add(("probe", ip), None, now)
    return on(s, "probe") and W.count(("probe", ip), DETECTORS["probe"]["window"], now) >= DETECTORS["probe"]["n"]


def violation(s, ip, origin, now=None):
    """An access-mode refusal: (step_up, ban). Bans only addresses from the internet, never the home network."""
    W.add(("viol", ip), None, now)
    n = W.count(("viol", ip), DETECTORS["violations"]["window"], now)
    if not on(s, "violations") or origin != "internet": return False, False
    return n >= DETECTORS["violations"]["n"] - 2, n >= DETECTORS["violations"]["n"]


def counters(now=None):
    """Live numbers for the Under attack page."""
    now = time.time() if now is None else now
    return {"failed_10min": W.count(("fail_all",), 600, now), "addresses_10min": W.distinct(("fail_all",), 600, now),
            "strict": now < STATE["strict_until"], "strict_left_min": max(0, int((STATE["strict_until"] - now) // 60)), "strict_why": STATE["strict_why"]}
