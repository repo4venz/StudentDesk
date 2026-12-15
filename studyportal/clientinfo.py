"""Details about the device behind a request, for the audit log: its network hardware (MAC) address and name when it is on
the home network, the browser and system it uses, and this laptop's own name. Lookups run in the background and are cached."""
import os, re, socket, subprocess, threading, time

CACHE = {}            # ip -> {"mac": ..., "host": ..., "t": ...}
LOCK = threading.Lock()
SERVER = {"name": socket.gethostname()}
try: SERVER["fqdn"] = socket.getfqdn()
except Exception: SERVER["fqdn"] = SERVER["name"]
ARP_SOURCE = None     # tests may replace this with a function returning {ip: mac}

def arp_table():
    """IP -> MAC for devices this laptop has talked to on the local network."""
    if ARP_SOURCE: return ARP_SOURCE()
    table = {}
    try:
        if os.name == "nt":
            out = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=5).stdout
            for ip, mac in re.findall(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})", out): table[ip] = mac.replace("-", ":").lower()
        elif os.path.exists("/proc/net/arp"):
            for line in open("/proc/net/arp").read().splitlines()[1:]:
                p = line.split()
                if len(p) >= 4 and p[3] != "00:00:00:00:00:00": table[p[0]] = p[3].lower()
        else:
            out = subprocess.run(["arp", "-an"], capture_output=True, text=True, timeout=5).stdout
            for ip, mac in re.findall(r"\((\d+\.\d+\.\d+\.\d+)\) at ([0-9a-fA-F:]{11,17})", out): table[ip] = mac.lower()
    except Exception: pass
    return table

def _lookup(ip, private):
    mac = arp_table().get(ip, "") if private else ""
    with LOCK: CACHE[ip] = dict(CACHE.get(ip) or {}, mac=mac or ("not on the home network" if not private else "unknown"), host=(CACHE.get(ip) or {}).get("host", "looking up"), t=time.time())
    host = ""
    try:
        socket.setdefaulttimeout(2); host = socket.gethostbyaddr(ip)[0]
    except Exception: pass
    finally: socket.setdefaulttimeout(None)
    with LOCK: CACHE[ip] = {"mac": mac or ("not on the home network" if not private else "unknown"), "host": host or "unknown", "t": time.time()}

def describe(ip, private):
    """Returns cached details straight away and refreshes them in the background (every 10 minutes)."""
    if ip in ("127.0.0.1", "::1"): return {"mac": "this laptop", "host": SERVER["name"]}
    with LOCK: c = CACHE.get(ip)
    if not c or time.time() - c["t"] > 600:
        with LOCK: CACHE[ip] = dict(c or {"mac": "looking up", "host": "looking up"}, t=time.time())
        threading.Thread(target=_lookup, args=(ip, private), daemon=True).start()
    return c or {"mac": "looking up", "host": "looking up"}

def agent_summary(ua):
    ua = ua or ""
    browser = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("CriOS", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari"), ("Trident", "Internet Explorer")) if k in ua), "other")
    system = next((n for k, n in (("Windows NT 10", "Windows 10/11"), ("Windows", "Windows"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Mac OS X", "Mac"), ("CrOS", "ChromeOS"), ("Linux", "Linux")) if k in ua), "other")
    device = "phone" if ("Mobile" in ua or "iPhone" in ua) else ("tablet" if "iPad" in ua or "Tablet" in ua else "computer")
    if re.search(r"curl|wget|python|scrapy|httpclient|go-http|nikto|sqlmap|nmap|masscan|zgrab", ua, re.I): device = "script or tool"
    return f"{browser} on {system} ({device})"
