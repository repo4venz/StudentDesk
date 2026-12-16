"""Phase 9: OWASP ZAP scans of the LOCAL COPY only (http://127.0.0.1:5000), one role at a time, through ZAP's API.

    python tests/pen/zap_run.py <role> <out folder>        role: anon | student | parent | admin

ZAP must already run as a daemon on 127.0.0.1:8090 (started with -silent -notel); its API key is read from <out folder>\\zap.key.
Sign-ins come from the LoadTest family (tests/load/loadtest_accounts.py, <out folder>\\..\\p8\\loadtest_accounts.json).

Safety:
- the target is fixed to http://127.0.0.1:5000; ZAP runs in protected mode with only that site in scope, and every other URL
  (192.168.4.29 above all) is excluded from the proxy, the spider and the active scan;
- endpoints that could destroy data, lock the scan out, change the portal's network or reach real outside services (email,
  off-site storage, Claude, SMS) are excluded from the spider and the active scan (DANGER below);
- the role's session cookie is put on every request with a Replacer rule, so the scan stays signed in as that role."""
import json
import os
import re
import sys
import time

import requests

BASE = "http://127.0.0.1:5000"
ZAP = "http://127.0.0.1:8090"
B = re.escape(BASE)
NOT_LOCAL = r"^(?!http://127\.0\.0\.1:5000(/|$)).*"
DANGER = [r".*/logout.*", r".*/delete.*", r".*192\.168\.4\.29.*"] + [B + p for p in (
    r"/parent/backups.*", r"/admin/restore-.*", r"/setup.*", r"/admin/certs.*", r"/parent/firewall.*", r"/parent/network.*",
    r"/parent/restart.*", r"/admin/versions.*", r"/admin/time.*", r"/admin/offsite.*", r"/admin/sms.*", r"/admin/otp.*",
    r"/admin/general.*", r"/admin/users.*", r"/admin/errors/(test|resolve).*", r"/parent/settings.*", r"/settings/.*",
    r"/parent/claude-mark.*", r"/help/ask.*", r"/parent/students.*", r"/parent/child-email.*", r"/password.*", r"/account.*",
    r"/parent/security.*", r"/parent/content/load-banks.*", r"/parent/years.*", r"/parent/subject/.*", r"/parent/content/upload.*",
    r"/parent/content/questions/.*", r"/parent/content/[0-9]+/(marks|time|toggle|questions).*", r"/parent/corrections.*", r"/undo.*")]
SIGNED_IN_ONLY_OUT = [B + r"/login.*", B + r"/forgot.*"]        # authenticated scans leave the sign-in pages to the anonymous scan
HOMES = {"anon": "/login", "student": "/student", "parent": "/parent", "admin": "/parent"}


class Zap:
    def __init__(self, key):
        self.key = key; self.s = requests.Session(); self.s.trust_env = False

    def __call__(self, path, **params):
        r = self.s.get(f"{ZAP}/JSON/{path}/", params=dict(params, apikey=self.key), timeout=300)
        if r.status_code != 200: raise RuntimeError(f"ZAP {path}: {r.status_code} {r.text[:300]}")
        return r.json()

    def other(self, path, **params):
        r = self.s.get(f"{ZAP}/OTHER/{path}/", params=dict(params, apikey=self.key), timeout=300); r.raise_for_status(); return r.content


def browser():
    """A requests session that goes through ZAP (so ZAP records the traffic) and only to the local copy."""
    s = requests.Session(); s.trust_env = False; s.proxies = {"http": ZAP, "https": ZAP}
    real = s.request
    def guarded(method, url, *a, **k):
        if not (url == BASE or url.startswith(BASE + "/")): raise SystemExit(f"refused: {url} is not the local copy")
        return real(method, url, *a, **k)
    s.request = guarded
    return s


def csrf(html):
    m = re.search(r'name="csrf" value="([^"]+)"', html) or re.search(r'data-csrf="([^"]+)"', html)
    return m.group(1) if m else ""


def sign_in(s, user, pw):
    r = s.get(BASE + "/login"); r = s.post(BASE + "/login", data={"csrf": csrf(r.text), "username": user, "password": pw}, allow_redirects=False)
    if r.status_code not in (302, 303) or "/login" in r.headers.get("Location", "/login"): raise SystemExit(f"sign-in as {user} failed ({r.status_code})")
    return s.cookies.get("session")


def wait(z, kind, sid, label, limit_s):
    t0 = time.time()
    while True:
        st = int(z(f"{kind}/view/status", scanId=sid)["status"])
        print(f"  {label}: {st}%  ({int(time.time() - t0)} s)", flush=True)
        if st >= 100: return
        if time.time() - t0 > limit_s:
            z(f"{kind}/action/stop", scanId=sid); print(f"  {label}: stopped at the time limit"); return
        time.sleep(30)


def main(role, out):
    os.makedirs(out, exist_ok=True)
    z = Zap(open(os.path.join(out, "zap.key")).read().strip())
    z("core/action/newSession", name=os.path.join(out, f"zap-{role}"), overwrite="true")
    z("core/action/setMode", mode="protect")
    for rx in [NOT_LOCAL] + DANGER + (SIGNED_IN_ONLY_OUT if role != "anon" else []):     # never spidered or attacked
        z("spider/action/excludeFromScan", regex=rx); z("ascan/action/excludeFromScan", regex=rx)
    z("core/action/excludeFromProxy", regex=NOT_LOCAL)
    ctx = role; cid = z("context/action/newContext", contextName=ctx)["contextId"]
    z("context/action/includeInContext", contextName=ctx, regex=B + r"(/.*)?")
    for rx in DANGER + (SIGNED_IN_ONLY_OUT if role != "anon" else []): z("context/action/excludeFromContext", contextName=ctx, regex=rx)
    z("context/action/setContextInScope", contextName=ctx, booleanInScope="true")
    try: z("acsrf/action/addOptionToken", String="csrf")
    except RuntimeError: pass                                                       # already known
    z("spider/action/setOptionMaxDepth", Integer=6); z("spider/action/setOptionThreadCount", Integer=2)
    z("spider/action/setOptionMaxDuration", Integer=12); z("spider/action/setOptionPostForm", Boolean="true")
    z("ascan/action/setOptionThreadPerHost", Integer=3); z("ascan/action/setOptionMaxScanDurationInMins", Integer=75)
    z("ascan/action/setOptionMaxRuleDurationInMins", Integer=6); z("ascan/action/setOptionHandleAntiCSRFTokens", Boolean="true")
    for r in z("replacer/view/rules").get("rules", []): z("replacer/action/removeRule", description=r["description"])

    s = browser(); acc = json.load(open(os.path.join(os.path.dirname(out), "p8", "loadtest_accounts.json")))
    if role == "anon":
        for p in ("/login", "/forgot", "/activate", "/help", "/r-0000", "/reset/x", "/set-password/x", "/activate/x"):
            s.get(BASE + p)
        r = s.get(BASE + "/login"); s.post(BASE + "/login", data={"csrf": csrf(r.text), "username": "zap.nobody", "password": "not-a-password"})
        r = s.get(BASE + "/forgot"); s.post(BASE + "/forgot", data={"csrf": csrf(r.text), "username": "zap.nobody"})
    else:
        user, pw = {"student": lambda: (acc["students"][0]["username"], acc["students"][0]["password"]),
                    "parent": lambda: (acc["parents"][0]["username"], acc["parents"][0]["password"]),
                    "admin": lambda: (acc["admin"]["username"], acc["admin"]["password"])}[role]()
        cookie = sign_in(s, user, pw)
        z("replacer/action/addRule", description=f"session-{role}", enabled="true", matchType="REQ_HEADER", matchRegex="false",
          matchString="Cookie", replacement=f"session={cookie}", initiators="")
        print(f"signed in as {user}", flush=True)
        for p in ([HOMES[role]] + {"student": ["/student/progress", "/student/review", "/student/revise", "/student/mistakes", "/exams", "/help"],
                                   "parent": ["/parent/marking", "/parent/progress", "/parent/content", "/parent/timetables", "/parent/timers", "/parent/assign", "/help"],
                                   "admin": ["/parent/audit", "/admin/errors", "/parent/security", "/help"]}[role]):
            s.get(BASE + p)
    sid = z("spider/action/scan", url=BASE + HOMES[role], contextName=ctx, recurse="true")["scan"]
    wait(z, "spider", sid, "spider", 15 * 60)
    print("  urls found:", len(z("spider/view/results", scanId=sid)["results"]), flush=True)
    while int(z("pscan/view/recordsToScan")["recordsToScan"]) > 0: time.sleep(5)
    aid = z("ascan/action/scan", url=BASE + "/", recurse="true", inScopeOnly="true", contextId=cid)["scan"]
    wait(z, "ascan", aid, "active scan", 80 * 60)
    while int(z("pscan/view/recordsToScan")["recordsToScan"]) > 0: time.sleep(5)
    alerts = z("core/view/alerts", baseurl=BASE, start=0, count=100000)["alerts"]
    json.dump(alerts, open(os.path.join(out, f"zap-{role}-alerts.json"), "w"), indent=1)
    open(os.path.join(out, f"zap-{role}.html"), "wb").write(z.other("core/other/htmlreport"))
    summary = {}
    for a in alerts: summary.setdefault((a["risk"], a["alert"]), set()).add(a["url"].split("?")[0])
    with open(os.path.join(out, f"zap-{role}-summary.txt"), "w", encoding="utf-8") as f:
        for (risk, name), urls in sorted(summary.items(), key=lambda x: ["High", "Medium", "Low", "Informational"].index(x[0][0])):
            f.write(f"{risk}\t{name}\t{len(urls)} URLs\t{', '.join(sorted(urls)[:6])}\n")
    print(open(os.path.join(out, f"zap-{role}-summary.txt"), encoding="utf-8").read())
    if role != "anon": z("replacer/action/removeRule", description=f"session-{role}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
