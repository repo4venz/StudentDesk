"""Sign-in codes sent to each person's chosen place. Free choices: email, Telegram, ntfy (phone notifications), Textbelt (1 free text a day).
Paid choice: SMS through Twilio or another gateway (see sms.py). Each person chooses and confirms their own under My account."""
import json, re, secrets, urllib.parse, urllib.request
from . import mailer, sms

CHANNELS = {
    "telegram": ("Telegram message", "free", "Your Telegram, connected under My account > Notifications"),
    "ntfy": ("Phone notification (ntfy app)", "free", "Your ntfy topic, made by the portal under My account > Notifications"),
    "textbelt": ("Text message via Textbelt", "paid key", "Your mobile number, e.g. +447700900123"),
    "sms": ("Text message via Twilio or gateway", "paid", "Your mobile number, e.g. +447700900123"),
}
TELEGRAM_API = "https://api.telegram.org"
TEXTBELT_URL = "https://textbelt.com/text"

def enabled(s):
    on = {c.strip() for c in (s.get("otp_channels") or "").split(",") if c.strip()}
    if s.get("sms_enabled") == "1": on.add("sms")
    on.discard("email")          # email has its own sign-in code (Sign in with an email code), so it isn't a second step
    if not s.get("telegram_bot_token"): on.discard("telegram")
    return [c for c in CHANNELS if c in on]

def valid_target(channel, target):
    t = (target or "").strip()
    if channel == "email": return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", t))
    if channel == "telegram": return bool(re.fullmatch(r"-?[0-9]{5,15}", t))
    if channel == "ntfy": return bool(re.fullmatch(r"[A-Za-z0-9_-]{16,64}", t))
    return bool(re.fullmatch(r"\+[0-9]{8,15}", t))

def new_topic(): return "studentdesk-" + secrets.token_urlsafe(15).replace("_", "x").replace("-", "y")

def _post(url, data, headers=None, as_json=False):
    body = json.dumps(data).encode() if as_json else (data if isinstance(data, bytes) else urllib.parse.urlencode(data).encode())
    h = dict(headers or {}); h.setdefault("Content-Type", "application/json" if as_json else "application/x-www-form-urlencoded")
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h, method="POST"), timeout=20) as r:
        return r.status, r.read().decode("utf-8", "replace")

def send(s, channel, target, text, subject="Sign-in code"):
    if channel not in enabled(s): return False, "That way of sending codes isn't switched on by the admin."
    # 38.0 (D38-4, D38-6): Paid SMS is retired; codes never use the free Textbelt key (one text a day for the whole portal, kept for alerts)
    if channel == "sms": return False, "Text messages through Twilio or a gateway are no longer offered. Choose another way under My account."
    if channel == "textbelt" and (s.get("textbelt_key") or "textbelt").strip() == "textbelt":
        return False, "Codes aren't sent with Textbelt's free key. An admin can add a paid key, or choose another way under My account."
    try:
        if channel == "email": return mailer.send(s, target, subject, text)
        if channel == "telegram":
            st, body = _post(f"{TELEGRAM_API}/bot{s['telegram_bot_token']}/sendMessage", {"chat_id": target, "text": text, "protect_content": True}, as_json=True)
            return json.loads(body).get("ok", False), "Sent by Telegram" if st == 200 else "Telegram didn't accept the message. Check the bot token, and that you've pressed Start in a chat with the bot."
        if channel == "ntfy":
            hdr = {"Title": subject, "Content-Type": "text/plain", "Priority": "high"}
            if s.get("ntfy_token"): hdr["Authorization"] = "Bearer " + s["ntfy_token"]
            st, body = _post(f"{(s.get('ntfy_server') or 'https://ntfy.sh').rstrip('/')}/{target}", text.encode(), hdr)
            return 200 <= st < 300, "Sent to the ntfy app" if 200 <= st < 300 else "The ntfy server didn't accept the message. Check the server address and topic."
        if channel == "textbelt":
            st, body = _post(TEXTBELT_URL, {"phone": target, "message": text, "key": s.get("textbelt_key") or "textbelt"})
            r = json.loads(body)
            return bool(r.get("success")), "Sent by Textbelt" if r.get("success") else f"Textbelt didn't send the text ({r.get('error', 'no reason given')}). The free key allows one text a day."
        if channel == "sms": return sms.send(s, target, text)
    except Exception as e:
        from .friendly import why
        return False, "The code couldn't be sent: " + why(e, "the message service")[0].lower() + why(e, "the message service")[1:]
    return False, "Unknown way of sending."

def mask(channel, target):
    t = target or ""
    if channel == "email" and "@" in t: n, d = t.split("@", 1); return n[:2] + "•••@" + d
    if channel == "ntfy": return "ntfy topic " + t[:12] + "…"
    return sms.mask(t)
