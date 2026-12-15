"""Email notifications through any SMTP server: SSL/TLS (usually port 465), STARTTLS (usually 587) or none."""
import smtplib, ssl, threading, socket
from email.message import EmailMessage
from email.utils import make_msgid, formatdate

SECURITY = [("ssl", "SSL/TLS (usually port 465)"), ("starttls", "STARTTLS (usually port 587)"), ("none", "None (port 25, not recommended)")]

def _context(s):
    ctx = ssl.create_default_context()
    if s.get("smtp_verify", "1") != "1":                 # only for servers with self-signed certificates
        ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
    return ctx

NOT_SET_UP = "Email isn't set up yet, so nothing was sent."
STATUS = {}             # since the portal started: when the last email was sent, and when one last failed (and why), for Admin > Health

def configured(s):
    """The portal-wide mailbox is ready: server, port, transport security, sender and app secret (see v36.is_generic_email_configured)."""
    from .v36 import is_generic_email_configured
    return is_generic_email_configured(s)

def is_generic_email_configured(s):
    return configured(s)

def send(s, to, subject, body, attachments=()):
    rcpt = [a.strip() for a in (to or "").replace(";", ",").split(",") if a.strip()]
    if not (configured(s) and rcpt):
        return False, "Email isn't set up yet, so nothing was sent. An admin sets up the portal's mailbox in Admin > Shared email and Claude."
    sender = s.get("smtp_from") or s.get("smtp_user") or rcpt[0]
    from email.utils import formataddr
    msg = EmailMessage(); msg["Subject"] = subject; msg["From"] = formataddr((s.get("smtp_from_name") or "", sender)) if s.get("smtp_from_name") else sender; msg["To"] = ", ".join(rcpt)
    msg["Date"] = formatdate(localtime=True); msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] if "@" in sender else None)
    msg.set_content(body)
    for name, data in attachments:
        msg.add_attachment(data, maintype="application", subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=name)
    mode = s.get("smtp_security", "starttls"); port = int(s.get("smtp_port") or (465 if mode == "ssl" else 587))
    try:
        if mode == "ssl":
            m = smtplib.SMTP_SSL(s["smtp_host"], port, context=_context(s), timeout=30)
        else:
            m = smtplib.SMTP(s["smtp_host"], port, timeout=30); m.ehlo()
            if mode == "starttls": m.starttls(context=_context(s)); m.ehlo()
        with m:
            if s.get("smtp_user") and s.get("smtp_password"): m.login(s["smtp_user"], s["smtp_password"])
            m.send_message(msg, from_addr=s.get("smtp_user") if "@" in (s.get("smtp_user") or "") else sender, to_addrs=rcpt)
        STATUS["ok_at"] = __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M")
        return True, "Sent"
    except smtplib.SMTPAuthenticationError:
        return False, "The email couldn't be sent: the mail server refused the username or password. For Gmail and Outlook, use an app password, not your normal password."
    except ssl.SSLCertVerificationError:
        return False, "The email couldn't be sent: the mail server's security certificate isn't trusted. Check the server name, or untick certificate checking only for a home server you trust."
    except ssl.SSLError:
        return False, "The email couldn't be sent: a secure connection couldn't be made. Check the security setting matches the port (SSL/TLS for 465, STARTTLS for 587)."
    except (socket.timeout, TimeoutError):
        return False, "The email couldn't be sent: the mail server didn't answer. Check the server name and port."
    except smtplib.SMTPRecipientsRefused:
        return False, "The email couldn't be sent: the mail server refused the address it was going to. Check the email address."
    except Exception as e:
        from .friendly import why
        STATUS["fail_detail"] = __import__("studyportal.v36", fromlist=["scrub"]).scrub(f"{type(e).__name__}: {e}", [s.get("smtp_password")])[:200]
        return False, "The email couldn't be sent: " + why(e, "the mail server")[0].lower() + why(e, "the mail server")[1:]

ON_FAIL = None          # set by the app: records emails that couldn't be sent in the background, where nobody sees a message

def send_in_background(s, to, subject, body, attachments=(), on_done=None):
    def run():
        ok, info = send(s, to, subject, body, attachments)
        if not ok and not str(info).startswith("Email isn't set up yet"): STATUS.update(fail_at=__import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"), fail=str(info)[:160])
        if on_done: on_done(ok, info)
        elif not ok and ON_FAIL and not str(info).startswith("Email isn't set up yet"):
            try: ON_FAIL(info, to, subject)
            except Exception: pass
    threading.Thread(target=run, daemon=True).start()
