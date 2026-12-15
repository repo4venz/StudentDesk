"""Text-message (SMS) codes for 2-step sign-in. Optional and off by default (sending texts usually costs money).
Providers: Twilio, or any web SMS gateway that accepts a JSON POST."""
import base64, json, urllib.request, urllib.parse, urllib.error

PROVIDERS = [("twilio", "Twilio"), ("webhook", "Another SMS gateway (web address that accepts JSON)")]

def send(s, to, text):
    if s.get("sms_enabled") != "1": return False, "Text messages are switched off."
    if not to: return False, "No mobile number."
    try:
        if s.get("sms_provider") == "twilio":
            sid, tok, frm = s.get("sms_twilio_sid", ""), s.get("sms_twilio_token", ""), s.get("sms_twilio_from", "")
            if not (sid and tok and frm): return False, "Twilio details are missing."
            req = urllib.request.Request(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", method="POST",
                                         data=urllib.parse.urlencode({"To": to, "From": frm, "Body": text}).encode(),
                                         headers={"Authorization": "Basic " + base64.b64encode(f"{sid}:{tok}".encode()).decode()})
        else:
            url = s.get("sms_webhook_url", "")
            if not url.startswith("https://"): return False, "The gateway address must start with https://"
            h = {"Content-Type": "application/json"}
            if s.get("sms_webhook_secret"): h["Authorization"] = "Bearer " + s["sms_webhook_secret"]
            req = urllib.request.Request(url, method="POST", data=json.dumps({"to": to, "text": text}).encode(), headers=h)
        with urllib.request.urlopen(req, timeout=20) as r:
            return 200 <= r.status < 300, f"Sent (status {r.status})"
    except urllib.error.HTTPError as e:
        return False, f"The SMS service refused the message ({e.code}). Check the account has credit."
    except Exception as e:
        from .friendly import why
        return False, "The text couldn't be sent: " + why(e, "the SMS service")[0].lower() + why(e, "the SMS service")[1:]

def mask(phone):
    p = (phone or "").strip(); return (p[:3] + "•" * max(0, len(p) - 6) + p[-3:]) if len(p) > 6 else p
