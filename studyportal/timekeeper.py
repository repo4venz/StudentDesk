"""Portal time: checked against national time servers (NTP) and shown in chosen time zones.
The portal can't change the Windows clock (that needs administrator rights), so it measures how far the
laptop's clock is out and corrects the portal's own time by that amount. Stored times use the portal's time zone."""
import datetime, re, socket, statistics, struct, threading, time
try:
    from zoneinfo import ZoneInfo, available_timezones
except ImportError:                                    # pragma: no cover
    ZoneInfo = None
GOV_SERVERS = ["ntp1.npl.co.uk", "ntp4.npl.co.uk", "ntp5.npl.co.uk", "time.nist.gov", "ptbtime1.ptb.de"]
STATE = {"offset": 0.0, "apply": True, "tz": "", "last": "", "ok": None}
NTP_EPOCH = 2208988800

def zone(name):
    if not name or ZoneInfo is None: return None
    try: return ZoneInfo(name)
    except Exception: return None

def valid_zone(name): return zone(name) is not None

def configure(tz="", offset=0.0, apply=True):
    STATE.update(tz=tz if valid_zone(tz) else "", offset=float(offset or 0), apply=bool(apply))

def utcnow():
    return datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=STATE["offset"] if STATE["apply"] else 0)

def now():
    """Naive date-time in the portal's time zone (or the laptop's own zone if none is set), corrected by NTP."""
    z = zone(STATE["tz"])
    return (utcnow().astimezone(z) if z else utcnow().astimezone()).replace(tzinfo=None, microsecond=0)

def today(): return now().date()

def offset_minutes():
    """V38-B28 (SD-034): the portal time zone's offset from UTC right now, in minutes (London: 0 in winter, 60 in summer). Stored next to a
    local time wherever the portal later measures how long ago that was, because local clock times jump an hour forward in March and
    repeat an hour in October."""
    u = utcnow(); z = zone(STATE["tz"]); aware = u.astimezone(z) if z else u.astimezone()
    return int(round(aware.utcoffset().total_seconds() / 60))

def seconds_since(local, offset=None):
    """Seconds since a stored local time: the clock difference, corrected by how much the zone's offset changed since it was stored, so
    it's right across the clock changes (and a change of the portal's time zone). Without a stored offset (rows from before 38.0) the plain
    clock difference, as before."""
    try:
        u = utcnow(); z = zone(STATE["tz"]); aware = u.astimezone(z) if z else u.astimezone()
        then = datetime.datetime.fromisoformat(str(local)[:19].replace("T", " "))
        secs = (aware.replace(tzinfo=None, microsecond=0) - then).total_seconds()
        if offset is not None and re.fullmatch(r"-?[0-9]{1,4}", str(offset)): secs -= (aware.utcoffset().total_seconds() / 60 - int(offset)) * 60
        return secs
    except (TypeError, ValueError): return 0.0

def convert(naive, from_tz, to_tz):
    fz, tz = zone(from_tz), zone(to_tz)
    if not tz: return naive
    aware = naive.replace(tzinfo=fz) if fz else naive.astimezone()
    return aware.astimezone(tz).replace(tzinfo=None)

def clock_in(tzname):
    z = zone(tzname)
    return utcnow().astimezone(z) if z else None

def sntp(server, timeout=3.0, port=123):
    """One SNTP request (RFC 4330). Returns offset and delay in seconds and the server's stratum."""
    packet = b"\x1b" + 47 * b"\0"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        t1 = time.time(); s.sendto(packet, (server, port)); data, _ = s.recvfrom(512); t4 = time.time()
    if len(data) < 48: raise ValueError("short reply")
    stratum = data[1]
    def ts(i): sec, frac = struct.unpack("!II", data[i:i + 8]); return sec - NTP_EPOCH + frac / 2 ** 32
    t2, t3 = ts(32), ts(40)
    if stratum == 0 or t3 == -NTP_EPOCH: raise ValueError("server refused (kiss-of-death or not synchronised)")
    return {"offset": ((t2 - t1) + (t3 - t4)) / 2, "delay": (t4 - t1) - (t3 - t2), "stratum": stratum}

def sync(servers, port=123, timeout=3.0):
    """Asks every server; uses the median offset of the good answers. Returns a report."""
    rows = []
    for srv in servers:
        try: r = sntp(srv, timeout, port); rows.append({"server": srv, "ok": True, **r})
        except Exception as e:
            from .friendly import why
            rows.append({"server": srv, "ok": False, "error": ("No answer in time" if "timed out" in str(e).lower() else "The server refused or isn't synchronised" if "refused" in str(e).lower() else why(e).rstrip("."))[:80]})
    good = [r for r in rows if r["ok"]]
    if not good: return {"ok": False, "rows": rows, "offset": None}
    off = statistics.median(r["offset"] for r in good)
    return {"ok": True, "rows": rows, "offset": off, "servers_ok": len(good)}

COMMON_ZONES = ["Europe/London", "Europe/Dublin", "Europe/Paris", "Europe/Berlin", "Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Asia/Tokyo", "Australia/Sydney",
                "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "America/Toronto", "Africa/Lagos", "Africa/Johannesburg", "UTC"]

def all_zones():
    try: return sorted(available_timezones())
    except Exception: return COMMON_ZONES

FREE_SERVERS = [
    ("ntp1.npl.co.uk", "UK National Physical Laboratory, server 1 (site A)"), ("ntp2.npl.co.uk", "UK National Physical Laboratory, server 2 (site A)"),
    ("ntp3.npl.co.uk", "UK National Physical Laboratory, server 3 (site A)"), ("ntp4.npl.co.uk", "UK National Physical Laboratory, server 4 (site B)"),
    ("ntp5.npl.co.uk", "UK National Physical Laboratory, server 5 (site C)"), ("time.nist.gov", "US National Institute of Standards and Technology"),
    ("ptbtime1.ptb.de", "Germany: PTB national metrology institute, server 1"), ("ptbtime2.ptb.de", "Germany: PTB national metrology institute, server 2"),
    ("uk.pool.ntp.org", "NTP Pool Project, UK volunteers"), ("europe.pool.ntp.org", "NTP Pool Project, Europe"), ("pool.ntp.org", "NTP Pool Project, worldwide"),
    ("time.cloudflare.com", "Cloudflare (free public time service)"), ("time.google.com", "Google Public NTP"), ("time.windows.com", "Microsoft (Windows default)"),
    ("time.apple.com", "Apple")]
