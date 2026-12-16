"""Version 38 (R2) security pages for admins (auditors see them read-only).

* /admin/security/feed: every automatic and manual security action, with filters; an admin marks rows reviewed or as a false positive
  (which lifts the automatic block it caused).
* /admin/security/attack: "Under attack": live numbers, strict and maintenance mode, the browser check, rate limits, the detectors,
  signing everyone out, and blocks (block an address or range, make an automatic block permanent, lift a block).
* /admin/security/recovery: the recovery checklist after an incident: lift automatic actions, end strict and maintenance mode, unlock
  accounts, rotate the session key, sign everyone out, and the incident timeline (automatic and manual actions together).

Every query is parameterised; nothing here shows a password, code, key or token.
"""
import datetime, ipaddress, os, secrets, time
from flask import g, request, redirect, url_for, render_template, flash, abort, session
from . import db, guard, security, timekeeper, limits
from .fieldrules import whole_number

PER_PAGE = 50
KINDS = {"signin": "Sign-in attacks", "stuffing": "Credential stuffing", "account": "Attacks on one account", "probe": "Scanner probes",
         "violation": "Access-mode refusals", "ban": "Blocks", "rate": "Rate limits", "browser_check": "Browser check", "config": "Configuration",
         "strict": "Strict mode", "maintenance": "Maintenance mode", "recovery": "Recovery", "security_change": "Security changes", "lockout": "Account locks"}
SEVERITIES = ("info", "warning", "critical")
SWITCHES = (("pow_internet", "Ask for the browser check on every sign-in, code and reset form from the internet"),
            ("pow_home", "Ask for the browser check on the home network too"),
            ("rl_enabled", "Rate limits for sign-in, codes, search, uploads, downloads and Claude"))
DETECTOR_LABELS = (("det_guess_ip", "Password guessing from one address"), ("det_stuffing", "Credential stuffing (many accounts or many addresses)"),
                   ("det_account", "One account attacked from several addresses"), ("det_probe", "Scanner probes and trap pages"),
                   ("det_violations", "Repeated sign-ins to home-only accounts from the internet"))


def _since(days=0, hours=0):
    return (timekeeper.now() - datetime.timedelta(days=days, hours=hours)).replace(microsecond=0).isoformat(sep=" ")


def register(app, h):
    login_required, log, audit_event, setv, caps, alert = h["login_required"], h["log"], h["audit_event"], h["setv"], h["caps"], h["alert"]
    AUD = app.config["AUDIT"]

    def admin_only():
        if "admin" not in caps(g.user): abort(403)

    def manual(kind, detail, severity="info"):
        """A manual action goes to the feed (auto = 0) and the audit log."""
        guard.event(g.con, kind, severity, g.ip, g.user["id"], detail, action="by " + g.user["username"], auto=False)
        audit_event("security", detail)

    # ------------------------------------------------------------------ security feed
    @app.route("/admin/security/feed", methods=["GET", "POST"])
    @login_required("audit")
    def admin_security_feed():
        if request.method == "POST":
            admin_only(); f = request.form; act = f.get("act")
            ids = [int(x) for x in f.getlist("id") if whole_number(str(x))][:200]
            if act in ("reviewed", "false_positive") and ids:
                note = "false positive" if act == "false_positive" else (f.get("note", "").strip()[:200] or "reviewed")
                q = ",".join("?" * len(ids))
                rows = g.con.execute(f"SELECT * FROM security_events WHERE id IN ({q})", ids).fetchall()
                g.con.execute(f"UPDATE security_events SET reviewed_by = ?, reviewed_at = ?, review_note = ? WHERE id IN ({q})", [g.user["id"], db.now(), note] + ids)
                lifted = 0
                if act == "false_positive":
                    for r in rows:
                        if r["ip"] and r["auto"]:
                            lifted += g.con.execute("DELETE FROM ip_rules WHERE cidr = ? AND action = 'block' AND source = 'auto'", (r["ip"],)).rowcount
                    audit_event("security", "Security feed: marked as a false positive", f"{len(rows)} row(s); {lifted} automatic block(s) lifted")
                    flash(f"Marked {len(rows)} row(s) as a false positive" + (f" and lifted {lifted} automatic block(s)." if lifted else "."), "ok")
                else:
                    audit_event("security", "Security feed: marked as reviewed", f"{len(rows)} row(s)"); flash(f"Marked {len(rows)} row(s) as reviewed.", "ok")
            elif act == "all_reviewed":
                n = g.con.execute("UPDATE security_events SET reviewed_by = ?, reviewed_at = ?, review_note = 'reviewed' WHERE reviewed_at IS NULL", (g.user["id"], db.now())).rowcount
                audit_event("security", "Security feed: marked everything as reviewed", f"{n} row(s)"); flash(f"Marked {n} row(s) as reviewed.", "ok")
            else: flash("Choose at least one row.", "error")
            return redirect(url_for("admin_security_feed", **{k: v for k, v in request.args.items() if k in ("kind", "severity", "q", "open", "page")}))
        a = request.args; where, args = [], []
        if a.get("kind") in KINDS: where.append("e.kind = ?"); args.append(a["kind"])
        if a.get("severity") in SEVERITIES: where.append("e.severity = ?"); args.append(a["severity"])
        if a.get("open") == "1": where.append("e.reviewed_at IS NULL")
        if a.get("who") in ("auto", "manual"): where.append("e.auto = ?"); args.append(1 if a["who"] == "auto" else 0)
        q = (a.get("q") or "").strip()[:80]
        if q: where.append("(e.ip LIKE ? OR e.detail LIKE ? OR u.username LIKE ?)"); args += [f"%{q}%"] * 3
        sql_w = (" WHERE " + " AND ".join(where)) if where else ""
        total = g.con.execute("SELECT COUNT(*) FROM security_events e LEFT JOIN users u ON u.id = e.user_id" + sql_w, args).fetchone()[0]
        page = max(1, min(int(a.get("page")) if whole_number(a.get("page") or "") else 1, max(1, (total + PER_PAGE - 1) // PER_PAGE)))
        rows = g.con.execute("SELECT e.*, u.username, r.username AS reviewer FROM security_events e LEFT JOIN users u ON u.id = e.user_id LEFT JOIN users r ON r.id = e.reviewed_by"
                             + sql_w + " ORDER BY e.id DESC LIMIT ? OFFSET ?", args + [PER_PAGE, (page - 1) * PER_PAGE]).fetchall()
        open_n = g.con.execute("SELECT COUNT(*) FROM security_events WHERE reviewed_at IS NULL").fetchone()[0]
        return render_template("admin_security_feed.html", rows=rows, total=total, page=page, pages=max(1, (total + PER_PAGE - 1) // PER_PAGE), open_n=open_n,
                               kinds=KINDS, severities=SEVERITIES, f=a, read_only="admin" not in caps(g.user))

    # ------------------------------------------------------------------ under attack
    @app.route("/admin/security/attack", methods=["GET", "POST"])
    @login_required("audit")
    def admin_under_attack():
        if request.method == "POST":
            admin_only(); f = request.form; act = f.get("act")
            if act == "strict_on":
                mins = int(f.get("minutes")) if whole_number(f.get("minutes", "")) and 5 <= int(f.get("minutes")) <= 1440 else guard.STRICT_MINUTES
                guard.start_strict(f"Started by {g.user['username']}", minutes=mins)
                manual("strict", f"Strict mode on for {mins} minutes", "warning"); flash(f"Strict mode is on for {mins} minutes.", "ok")
            elif act == "strict_keep":
                setv("sec_strict", "1"); manual("strict", "Strict mode on until switched off", "warning"); flash("Strict mode stays on until you switch it off.", "ok")
            elif act == "strict_off":
                setv("sec_strict", "0"); guard.STATE["strict_until"] = 0.0; guard.STATE["strict_why"] = ""
                manual("strict", "Strict mode off"); flash("Strict mode is off.", "ok")
            elif act == "maintenance":
                on = f.get("on") == "1"; setv("sec_maintenance", "1" if on else "0")
                manual("maintenance", "Maintenance mode on: only admins can use the portal" if on else "Maintenance mode off", "warning" if on else "info")
                if on: alert("security_change", "maintenance mode switched on", f"{g.user['username']} switched on maintenance mode: only admins can use the portal until it's switched off.")
                flash("Maintenance mode is on: only admins can use the portal." if on else "Maintenance mode is off.", "ok")
            elif act == "switches":
                changed = []
                for k, label in SWITCHES + DETECTOR_LABELS:
                    v = "1" if f.get(k) else "0"
                    if g.settings.get(k, "1" if k != "pow_home" else "0") != v: setv(k, v); changed.append(f"{label}: {'on' if v == '1' else 'off'}")
                am = (f.get("alert_min_minutes") or "").strip()
                if am and am != g.settings.get("alert_min_minutes"):
                    if whole_number(am) and 1 <= int(am) <= 1440: setv("alert_min_minutes", am); changed.append(f"Repeat alerts every {am} minutes")
                    else: flash("The time between repeat alerts must be from 1 to 1,440 minutes, so it wasn't changed.", "error")
                if changed:
                    manual("security_change", "Protection settings changed: " + "; ".join(changed))
                    alert("security_change", "protection settings changed", f"{g.user['username']} changed: " + "; ".join(changed) + ".")
                flash("Saved." if changed else "Nothing was changed.", "ok")
            elif act == "signout_all":
                n = g.con.execute("UPDATE sessions SET revoked = 1 WHERE revoked = 0 AND id != ?", (g.sess["id"] if g.get("sess") else "",)).rowcount
                manual("recovery", f"Signed out every other device ({n})", "warning"); flash(f"Signed out {n} other device(s). Everyone else must sign in again.", "ok")
            elif act == "block":
                cidr = (f.get("cidr") or "").strip()
                try:
                    net = ipaddress.ip_network(cidr, strict=False)
                except ValueError: net = None
                mins = (f.get("minutes") or "").strip()
                if net is None: flash("Enter an address or range, for example 203.0.113.7 or 203.0.113.0/24.", "error")
                elif security.in_cidrs(g.ip, [str(net)]) or security.in_cidrs("127.0.0.1", [str(net)]): flash("That would block your own device, so it wasn't added.", "error")
                elif net.num_addresses > 65536: flash("That range is too big to block here (the most is a /16).", "error")
                elif mins and not (whole_number(mins) and 1 <= int(mins) <= 525600): flash("Leave the minutes empty for a permanent block, or give 1 to 525,600.", "error")
                else:
                    until = (timekeeper.now() + datetime.timedelta(minutes=int(mins))).isoformat(sep=" ") if mins else None
                    g.con.execute("INSERT INTO ip_rules(cidr, action, note, created_at, expires_at, source, until_admin) VALUES (?, 'block', ?, ?, ?, 'manual', ?)",
                                  (str(net), (f.get("note") or "Blocked on Under attack").strip()[:120], db.now(), until, 0 if mins else 1))
                    manual("ban", f"Blocked {net}" + (f" for {mins} minutes" if mins else " until an admin removes it"), "warning"); flash(f"Blocked {net}.", "ok")
            elif act in ("permanent", "lift"):
                rid = f.get("rid", "")
                r = g.con.execute("SELECT * FROM ip_rules WHERE id = ? AND action = 'block'", (rid,)).fetchone()
                if not r: flash("That block has already gone.", "error")
                elif act == "permanent":
                    g.con.execute("UPDATE ip_rules SET expires_at = NULL, until_admin = 1 WHERE id = ?", (r["id"],))
                    manual("ban", f"Made the block on {r['cidr']} permanent", "warning"); flash(f"The block on {r['cidr']} stays until an admin removes it.", "ok")
                else:
                    g.con.execute("DELETE FROM ip_rules WHERE id = ?", (r["id"],)); manual("ban", f"Lifted the block on {r['cidr']}"); flash(f"Lifted the block on {r['cidr']}.", "ok")
            return redirect(url_for("admin_under_attack"))
        c = guard.counters()
        since = (timekeeper.now() - datetime.timedelta(minutes=10)).replace(microsecond=0).isoformat(sep=" ")
        c["blocked_10min"] = g.con.execute("SELECT COUNT(*) FROM ip_rules WHERE action = 'block' AND created_at >= ?", (since,)).fetchone()[0]
        c["limited_10min"] = sum(1 for t in app.config.get("LIMITED_REF", {}).values() if time.time() - t < 600)
        c["events_1h"] = g.con.execute("SELECT COUNT(*) FROM security_events WHERE ts >= ?", (_since(hours=1),)).fetchone()[0]
        c["critical_24h"] = g.con.execute("SELECT COUNT(*) FROM security_events WHERE severity = 'critical' AND ts >= ?", (_since(days=1),)).fetchone()[0]
        bans = security.rules(g.con, "block")
        top = g.con.execute("SELECT ip, COUNT(*) AS n, MAX(ts) AS last FROM login_attempts WHERE ok = 0 AND ts >= ? AND COALESCE(ip, '') != '' GROUP BY ip ORDER BY n DESC LIMIT 10", (_since(hours=1),)).fetchall()
        recent = g.con.execute("SELECT e.*, u.username FROM security_events e LEFT JOIN users u ON u.id = e.user_id ORDER BY e.id DESC LIMIT 10").fetchall()
        return render_template("admin_under_attack.html", c=c, bans=bans, top=top, recent=recent, switches=SWITCHES, detectors=DETECTOR_LABELS,
                               kinds=KINDS, strict_minutes=guard.STRICT_MINUTES, groups=limits.GROUPS, read_only="admin" not in caps(g.user))

    # ------------------------------------------------------------------ recovery checklist
    @app.route("/admin/security/recovery", methods=["GET", "POST"])
    @login_required("audit")
    def admin_security_recovery():
        if request.method == "POST":
            admin_only(); f = request.form; act = f.get("act")
            if act == "lift_auto":
                older = (f.get("older") or "").strip()
                if older == "1h": n = g.con.execute("DELETE FROM ip_rules WHERE action = 'block' AND source = 'auto' AND created_at <= ?", (_since(hours=1),)).rowcount
                else: n = g.con.execute("DELETE FROM ip_rules WHERE action = 'block' AND source = 'auto'").rowcount
                manual("recovery", f"Lifted {n} automatic block(s)" + (" more than an hour old" if older == "1h" else "")); flash(f"Lifted {n} automatic block(s).", "ok")
            elif act == "end_modes":
                setv("sec_strict", "0"); setv("sec_maintenance", "0"); guard.STATE["strict_until"] = 0.0; guard.STATE["strict_why"] = ""
                manual("recovery", "Ended strict mode and maintenance mode"); flash("Strict mode and maintenance mode are off.", "ok")
            elif act == "unlock":
                n = g.con.execute("UPDATE users SET locked_until = NULL, failed_logins = 0 WHERE locked_until IS NOT NULL").rowcount
                manual("recovery", f"Unlocked {n} account(s)"); flash(f"Unlocked {n} account(s).", "ok")
            elif act == "rotate_key":
                if (f.get("confirm") or "").strip().upper() != "ROTATE": flash("Type ROTATE to confirm. Nothing was changed.", "error")
                else:
                    path = app.config["PATHS"]["secret"]; new = secrets.token_hex(32); tmp = path + ".new"
                    with open(tmp, "w") as fh: fh.write(new)
                    os.replace(tmp, path)
                    app.secret_key = new
                    n = g.con.execute("UPDATE sessions SET revoked = 1 WHERE revoked = 0 AND id != ?", (g.sess["id"] if g.get("sess") else "",)).rowcount
                    manual("recovery", f"Rotated the session key; signed out {n} other device(s)", "warning")
                    alert("security_change", "session key rotated", f"{g.user['username']} rotated the portal's session key: every other device has been signed out.")
                    flash(f"New session key in use. {n} other device(s) were signed out; you stay signed in here.", "ok")
            elif act == "signout_all":
                n = g.con.execute("UPDATE sessions SET revoked = 1 WHERE revoked = 0 AND id != ?", (g.sess["id"] if g.get("sess") else "",)).rowcount
                manual("recovery", f"Signed out every other device ({n})", "warning"); flash(f"Signed out {n} other device(s).", "ok")
            return redirect(url_for("admin_security_recovery"))
        days = int(request.args.get("days")) if whole_number(request.args.get("days") or "") and 1 <= int(request.args.get("days")) <= 90 else 7
        since = _since(days=days)
        timeline = [{"ts": r["ts"], "auto": bool(r["auto"]), "what": r["detail"], "kind": KINDS.get(r["kind"], r["kind"]), "severity": r["severity"], "ip": r["ip"],
                     "who": r["action"] or "", "repeats": r["repeats"] or 1, "src": "feed"}
                    for r in g.con.execute("SELECT * FROM security_events WHERE ts >= ? ORDER BY id DESC LIMIT 400", (since,)).fetchall()]
        for e in AUD.read(category="security", limit=200) + AUD.read(category="firewall", limit=200):
            ts = str(e.get("ts") or "").replace("T", " ")
            if ts >= since and not any(t["src"] == "feed" and t["ts"][:16] == ts[:16] and t["what"] == e.get("action") for t in timeline):
                timeline.append({"ts": ts, "auto": not e.get("user"), "what": e.get("action", ""), "kind": "Audit log: " + str(e.get("category", "")), "severity": "info",
                                 "ip": e.get("ip", ""), "who": e.get("user") or "", "repeats": 1, "src": "audit"})
        timeline.sort(key=lambda t: t["ts"], reverse=True)
        st = {"auto_bans": g.con.execute("SELECT COUNT(*) FROM ip_rules WHERE action = 'block' AND source = 'auto' AND (expires_at IS NULL OR expires_at > ?)", (db.now(),)).fetchone()[0],
              "strict": guard.strict(g.settings), "maintenance": g.settings.get("sec_maintenance") == "1",
              "locked": g.con.execute("SELECT COUNT(*) FROM users WHERE locked_until > ?", (db.now(),)).fetchone()[0],
              "open": g.con.execute("SELECT COUNT(*) FROM security_events WHERE reviewed_at IS NULL").fetchone()[0],
              "sessions": g.con.execute("SELECT COUNT(*) FROM sessions WHERE revoked = 0").fetchone()[0]}
        return render_template("admin_security_recovery.html", st=st, timeline=timeline[:300], days=days, read_only="admin" not in caps(g.user))
