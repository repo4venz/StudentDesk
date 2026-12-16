"""Version 38 (R2): rate limits by address, account and kind of page, on top of the portal-wide flood limit.

Token buckets: each key holds up to `burst` tokens and gets `per_minute` back every minute, so a person working normally never
notices, while a script hammering the sign-in, code, search, upload, download or Claude pages is slowed to a trickle and told when
to try again (429 with Retry-After). Buckets are kept in memory and pruned, so a flood of new addresses can't grow them without limit.
The laptop itself is never limited (it can't lock itself out).
"""
import math, threading, time

# kind of page -> (endpoints, methods counted, per address (per minute, burst), per account (per minute, burst) or None)
GROUPS = {
    "signin": ({"login", "login_2fa", "reset_password", "reset_assigned_password", "activate", "setup_restore", "recovery_console"},
               {"POST"}, (10, 10), (5, 8)),
    "codes":  ({"login_code", "forgot_password", "activate_resend", "account_codes"},
               {"POST"}, (4, 5), (3, 4)),
    "search": ({"question_search", "student_attempts", "parent_results", "help_page", "parent_audit", "admin_errors", "jump", "parent_surprise_preview"},
               {"GET"}, (60, 40), None),
    "upload": ({"parent_upload_eval", "parent_upload_questions", "parent_upload_import", "admin_restore_file", "admin_restore_test"},
               {"POST"}, (8, 6), None),
    "export": ({"parent_download_one", "parent_download_many", "parent_export_all", "parent_export_assessment", "parent_audit_download", "admin_errors_download", "parent_backup_download"},
               {"GET", "POST"}, (20, 10), None),
    "claude": ({"parent_claude_mark", "parent_evaluate", "help_ask", "parent_test_claude"},
               {"POST"}, (6, 4), None),
}
_BY_ENDPOINT = {ep: name for name, (eps, *_r) in GROUPS.items() for ep in eps}


def group_of(endpoint, method):
    g = _BY_ENDPOINT.get(endpoint or "")
    return g if g and method in GROUPS[g][1] else None


class Buckets:
    def __init__(self, max_keys=50000):
        self.b = {}; self.lock = threading.Lock(); self.max_keys = max_keys; self.last_prune = time.time()

    def take(self, key, per_minute, burst, now=None):
        """(allowed, seconds until a token is back)."""
        now = time.time() if now is None else now
        rate = per_minute / 60.0
        with self.lock:
            tokens, t = self.b.get(key, (float(burst), now))
            tokens = min(float(burst), tokens + (now - t) * rate)
            if tokens >= 1:
                self.b[key] = (tokens - 1, now); ok, wait = True, 0
            else:
                self.b[key] = (tokens, now); ok, wait = False, max(1, math.ceil((1 - tokens) / rate))
            if len(self.b) > self.max_keys or now - self.last_prune > 300: self._prune(now)
            return ok, wait

    def _prune(self, now):
        """Drops buckets that are full again (nobody has used them for a while); if it's still too big, the oldest go."""
        self.last_prune = now
        for k in [k for k, (tok, t) in self.b.items() if now - t > 900]: self.b.pop(k, None)
        if len(self.b) > self.max_keys:
            for k, _ in sorted(self.b.items(), key=lambda kv: kv[1][1])[: len(self.b) - self.max_keys // 2]: self.b.pop(k, None)

    def size(self): return len(self.b)


def check(buckets, endpoint, method, ip, account=None, scale=1.0, now=None, scope=""):
    """(allowed, retry_after, group) for one request. scale < 1 tightens every limit (strict mode). scope is where the request comes from
    ('internet' or 'home'): each account has a bucket per scope, so guesses from the internet never slow the family down at home (V38-B12),
    just as a lock made by wrong passwords holds only for tries from the internet."""
    g = group_of(endpoint, method)
    if not g: return True, 0, None
    _eps, _m, per_ip, per_acct = GROUPS[g]
    ok, wait = buckets.take(("ip", g, ip), max(1, per_ip[0] * scale), max(1, int(per_ip[1] * scale)), now)
    if ok and per_acct and account:
        ok, wait = buckets.take(("acct", g, scope or "", str(account).strip().lower()[:80]), max(1, per_acct[0] * scale), max(1, int(per_acct[1] * scale)), now)
    return ok, wait, g
