"""Certificate jobs that touch the settings, the audit log and admins' notices (HTTPS work, D3, D4 and D7).

Used by Admin > HTTPS certificates and by the daily certificate job (routes_v4.start_background):
* the home certificate from the private CA: made, remade when the laptop's addresses or the portal's name change, renewed 30 days before
  it expires, and loaded straight away (no restart);
* Let's Encrypt certificates: installed into the internet slot (and the home slot where that is how the portal worked before);
* uploads and undo for either slot;
* expiry warnings at 30, 14 and 7 days and on the day, for certificates the portal can't renew itself.
Every step is written to the audit log (category security) and admins are told (bell, and their notification channels).
"""
import datetime, json, os

from . import certs, db, netsetup, tlsconf


def data_dir_of(db_path): return db.data_dir_of(db_path)


def audit(db_path, action, detail="", user="(system)"):
    from . import audit as _audit
    try: _audit.AuditLog(os.path.join(data_dir_of(db_path), "logs")).write(category="security", action=action, user=user, detail=detail[:400])
    except Exception: pass


def tell(con, text, link="/admin/certs"):
    db.notify(con, text, link, audience="admin")


def home_wanted(s):
    """(dns names, ip addresses) the home certificate should cover now."""
    return certs.home_names(netsetup.local_ips(), s.get("portal_fqdn", ""))


def ensure_ca(con, db_path, s):
    """The CA passphrase, making a new CA when there is none (or its key can't be opened on this computer)."""
    d = data_dir_of(db_path)
    pw = s.get("home_ca_pass") or ""
    if certs.ca_cert(d) is not None and pw:
        try:
            certs.ca_key(d, pw); return pw, False
        except certs.CertError: pass
    pw = certs.make_ca(d, [s.get("portal_fqdn", "")])
    db.set_setting(con, "home_ca_pass", pw, db_path)
    return pw, True


def new_ca(con, db_path, s, user="(system)"):
    """Makes a new private CA (devices must install its certificate again) and a home certificate from it."""
    d = data_dir_of(db_path)
    pw = certs.make_ca(d, [s.get("portal_fqdn", "")])
    db.set_setting(con, "home_ca_pass", pw, db_path)
    c = certs.ca_cert(d)
    audit(db_path, "Made a new home certificate authority", f"fingerprint {certs.fingerprint(c)}", user)
    s = dict(s, home_ca_pass=pw)
    return make_home_cert(con, db_path, s, user=user, reason="new certificate authority")


def make_home_cert(con, db_path, s, user="(system)", reason="made by an admin"):
    """Issues the home certificate from the private CA, installs it into the home slot and loads it. Returns (describe dict, notes)."""
    d = data_dir_of(db_path)
    pw, made = ensure_ca(con, db_path, s)
    if made: audit(db_path, "Made the home certificate authority", f"fingerprint {certs.fingerprint(certs.ca_cert(d))}", user)
    dns, ips = home_wanted(s)
    cp, kp, skipped = certs.issue_leaf(d, pw, dns, ips)
    cf, kf = certs.install(d, "home", cp, kp, current=(s.get("cert_file"), s.get("key_file")))
    for k, v in (("cert_file", cf), ("key_file", kf), ("home_cert_source", "ca")): db.set_setting(con, k, v, db_path)
    info = certs.describe(cf)
    notes = []
    if skipped: notes.append("Left out (the home certificate authority can't vouch for them): " + ", ".join(skipped) + ". Make a new certificate authority to include them.")
    audit(db_path, "Home HTTPS certificate made", f"{reason}; covers {', '.join(info['names'])}; expires {info['not_after']:%Y-%m-%d}; fingerprint {info['fingerprint']}", user)
    r = tlsconf.reload("home", cf, kf)
    if r == "idle" and s.get("https") != "1": notes.append("Switch HTTPS on for the home network (Admin > Network) and restart the portal to use it.")
    elif r == "idle": notes.append("Restart the portal to start using it.")
    elif r.startswith("failed"): notes.append("It couldn't be loaded, so the portal keeps the previous certificate: " + r[8:])
    return info, notes


def install_upload(con, db_path, s, slot, cert_pem, key_pem, user="(system)"):
    """Checks and installs an uploaded certificate into a slot. Returns (ok, messages)."""
    want = []
    if slot == "internet":
        host = (s.get("public_host") or s.get("acme_domain") or "").strip().lower()
        if host: want.append(host)
    probs, warns, info = certs.check_pair(cert_pem, key_pem, want)
    if probs:
        audit(db_path, f"Refused an uploaded {slot} certificate", "; ".join(probs), user)
        return False, probs
    d = data_dir_of(db_path)
    cur = tlsconf.slot_pair(s, slot)
    cf, kf = certs.install(d, slot, certs.tidy_chain(cert_pem), key_pem if isinstance(key_pem, bytes) else key_pem.encode(), current=cur)
    keys = ("cert_file", "key_file", "home_cert_source") if slot == "home" else ("internet_cert_file", "internet_key_file", "internet_cert_source")
    for k, v in zip(keys, (cf, kf, "upload")): db.set_setting(con, k, v, db_path)
    audit(db_path, f"Uploaded a {slot} HTTPS certificate", f"covers {', '.join(info['names'])}; expires {info['not_after']:%Y-%m-%d}; fingerprint {info['fingerprint']}", user)
    r = tlsconf.reload(slot, cf, kf)
    msgs = [f"Certificate saved: covers {', '.join(info['names'])}, expires {info['not_after']:%d %b %Y}."] + warns
    msgs.append("It's in use now (no restart needed)." if r == "reloaded" else "Restart the portal to start using it." if r == "idle" else "It couldn't be loaded yet: " + r)
    return True, msgs


def undo_slot(con, db_path, s, slot, user="(system)"):
    d = data_dir_of(db_path)
    cf, kf = certs.undo(d, slot)
    keys = ("cert_file", "key_file", "home_cert_source") if slot == "home" else ("internet_cert_file", "internet_key_file", "internet_cert_source")
    for k, v in zip(keys, (cf, kf, certs.source_of(cf, d) if slot == "home" else (s.get("internet_cert_source") or "upload"))): db.set_setting(con, k, v, db_path)
    info = certs.describe(cf)
    audit(db_path, f"Went back to the previous {slot} HTTPS certificate", f"fingerprint {info['fingerprint'] if info else '?'}", user)
    tlsconf.reload(slot, cf, kf)
    return info


def after_issue(con, db_path, s, cf, kf, user="(system)"):
    """A new Let's Encrypt certificate (written by acme.issue): installed into the internet slot. Also used on the home port, as before this
    change, while the home slot is on Let's Encrypt or self-signed and there's no separate internet listener (internet off, or the older
    port-forwarding setup). Returns (where, reload results)."""
    d = data_dir_of(db_path)
    with open(cf, "rb") as f: cp = f.read()
    with open(kf, "rb") as f: kp = f.read()
    icf, ikf = certs.install(d, "internet", cp, kp, current=tlsconf.slot_pair(s, "internet"))
    for k, v in (("internet_cert_file", icf), ("internet_key_file", ikf), ("internet_cert_source", "letsencrypt")): db.set_setting(con, k, v, db_path)
    where = ["internet"]
    home_src = s.get("home_cert_source") or certs.source_of(s.get("cert_file"), d)
    if home_src == "letsencrypt" or (home_src in ("", "selfsigned") and s.get("internet_mode", "off") in ("off", "forward")):
        for k, v in (("cert_file", cf), ("key_file", kf), ("https", "1"), ("home_cert_source", "letsencrypt")): db.set_setting(con, k, v, db_path)
        where.append("home")
    res = {"internet": tlsconf.reload("internet", icf, ikf)}
    if "home" in where: res["home"] = tlsconf.reload("home", cf, kf)
    info = certs.describe(icf)
    audit(db_path, "Let's Encrypt certificate installed", f"for {', '.join(info['names'])}; expires {info['not_after']:%Y-%m-%d}; used for {' and '.join(where)}; fingerprint {info['fingerprint']}", user)
    return where, res


# ---------------------------------------------------------------------------------------------- the daily job
def slot_status(s, data_dir):
    """Both slots for pages and Health: {slot: {info, source, ok, auto, file}}."""
    out = {}
    for slot in certs.SLOTS:
        cf, kf = tlsconf.slot_pair(s, slot)
        info = certs.describe(cf) if cf else None
        src = (s.get("home_cert_source") if slot == "home" else s.get("internet_cert_source")) or certs.source_of(cf, data_dir)
        auto = (src == "ca" and s.get("home_cert_auto", "1") == "1") or (src == "letsencrypt" and s.get("acme_auto") == "1" and bool(s.get("acme_domain")))
        out[slot] = {"info": info, "source": src, "ok": bool(info) and certs.pair_ok(cf, kf) and not info["expired"], "auto": auto, "file": cf,
                     "used": (s.get("https") == "1") if slot == "home" else (tlsconf.direct_on(s) or (tlsconf.tunnel_on(s) and s.get("tunnel_https") == "1"))}
    return out


def maintenance(db_path, run_issue=None, today=None):
    """The daily certificate job. Returns a list of what it did (for tests and the log)."""
    did = []
    con = db.connect(db_path)
    try:
        s = db.get_settings(con, db_path); d = data_dir_of(db_path)
        st = slot_status(s, d)
        # 1. the home certificate from the private CA: renewed 30 days ahead, remade when an address or the portal's name changes
        if st["home"]["source"] == "ca" and s.get("home_cert_auto", "1") == "1":
            dns, ips = home_wanted(s)
            why = certs.leaf_out_of_date(s.get("cert_file"), dns, ips, certs.ca_cert(d))
            if why:
                try:
                    info, notes = make_home_cert(con, db_path, s, reason=f"renewed automatically ({why})")
                    tell(con, f"The home HTTPS certificate was renewed automatically ({why}). It now expires on {info['not_after']:%d %b %Y}." + (" " + " ".join(notes) if notes else ""))
                    did.append(("home renewed", why))
                except Exception as e:
                    from . import friendly
                    audit(db_path, "Renewing the home HTTPS certificate failed", friendly.why(e))
                    tell(con, "Renewing the home HTTPS certificate didn't work: " + friendly.why(e) + ". Open Admin > HTTPS certificates.")
                    did.append(("home failed", str(e)))
                con.commit(); s = db.get_settings(con, db_path); st = slot_status(s, d)
        # 2. Let's Encrypt: renewed when under 30 days are left
        le_files = [f for f in (s.get("internet_cert_file") if s.get("internet_cert_source") == "letsencrypt" else "", s.get("cert_file") if "letsencrypt" in (s.get("cert_file") or "") else "") if f]
        if s.get("acme_auto") == "1" and s.get("acme_domain") and le_files:
            left = min([x for x in (certs.days_left(f) for f in le_files) if x is not None] or [0])
            if left < certs.RENEW_DAYS and run_issue is not None:
                audit(db_path, "Renewing the Let's Encrypt certificate", f"{left} days left")
                run_issue(db_path, s); did.append(("letsencrypt renewal", left))
                s = db.get_settings(con, db_path); st = slot_status(s, d)
        # 3. warnings for certificates that aren't renewed automatically (or whose renewal keeps failing)
        sent = {}
        try: sent = json.loads(s.get("cert_alerts") or "{}")
        except ValueError: sent = {}
        changed = False
        for slot, x in st.items():
            info = x["info"]
            if not info or not x["used"]: continue
            key = f"{slot}:{info['fingerprint']}"
            done = sent.get(key, [])
            due = [t for t in certs.ALERT_DAYS if info["days_left"] <= t and t not in done]
            if not due: continue
            t = min(due)
            if x["auto"] and info["days_left"] > 7: continue          # the job renews it; say something only if renewal hasn't worked a week before
            what = "home network" if slot == "home" else "internet"
            if info["expired"]: msg = f"The {what} HTTPS certificate has expired ({info['not_after']:%d %b %Y}). Browsers now refuse it. Replace it on Admin > HTTPS certificates."
            else: msg = f"The {what} HTTPS certificate expires in {info['days_left']} days ({info['not_after']:%d %b %Y}). Replace or renew it on Admin > HTTPS certificates."
            tell(con, msg); audit(db_path, f"{what.capitalize()} HTTPS certificate expiry warning", f"{info['days_left']} days left; fingerprint {info['fingerprint']}")
            sent[key] = sorted(set(done) | {x_ for x_ in certs.ALERT_DAYS if x_ >= t}); changed = True; did.append(("alert", slot, t))
        if changed:
            sent = {k: v for k, v in sent.items() if any(k == f"{sl}:{(st[sl]['info'] or {}).get('fingerprint')}" for sl in st)}
            db.set_setting(con, "cert_alerts", json.dumps(sent), db_path)
        db.set_setting(con, "cert_status", f"checked {datetime.datetime.now():%Y-%m-%d %H:%M}", db_path)
        con.commit()
    finally:
        con.close()
    return did
