"""Version 38 (R2): where a request comes from, decided once and in one place (D38-8, D38-9, fixes V38-B1).

The portal listens on two sockets (serve.py):
* the LAN listener (the address and port chosen on Admin > Network): every connection is direct, so the socket's own address is the
  client's. Forwarding headers (X-Forwarded-For, CF-Connecting-IP ...) are ignored there, because anyone on the network can send them.
* the tunnel listener on 127.0.0.1 (only when Cloudflare Tunnel is switched on): only cloudflared on this laptop connects to it.
  Everything arriving there is from the internet, and Cloudflare's CF-Connecting-IP header gives the visitor's address.
  A request there without a valid CF-Connecting-IP is refused.

* the internet listeners (HTTPS work, D4: direct access on the internet HTTPS and HTTP ports, tag "inet"): every connection is from the
  internet, whatever its address (a device at home that uses the public name is treated as the internet too, which is the stricter
  choice). The socket's own address is the visitor's; forwarding headers are ignored.

origin is one of:
* "laptop": the laptop itself (loopback on the LAN listener, with no forwarding headers);
* "home": an address inside the home network range (setting home_cidrs, default 192.168.0.0/16);
* "internet": everything else, including everything through the tunnel, and loopback connections that carry forwarding headers
  (cloudflared still pointed at the LAN port: those may come from anywhere, so they never count as the laptop).
"""
import ipaddress, threading

DEFAULT_HOME = "192.168.0.0/16"
LISTENER_KEY = "studentdesk.listener"
FORWARD_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Connecting-IP", "True-Client-IP", "X-Client-IP", "X-Forwarded-Host")
PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")]
MAX_RANGES = 8

_cache = {}
_lock = threading.Lock()


def _ip(v):
    try:
        a = ipaddress.ip_address((v or "").strip().split("%")[0])
    except ValueError:
        return None
    return a.ipv4_mapped if getattr(a, "ipv4_mapped", None) else a


def parse_home(value):
    """(networks, errors) for a home-range setting: CIDRs separated by commas, spaces or new lines; private ranges only."""
    nets, errors = [], []
    for part in [p for p in (value or "").replace(",", " ").split() if p]:
        try:
            n = ipaddress.ip_network(part, strict=False)
        except ValueError:
            errors.append(f"'{part[:40]}' isn't an address range like 192.168.4.0/24"); continue
        if not any(n.version == p.version and n.subnet_of(p) for p in PRIVATE):
            errors.append(f"{n} isn't a private home-network range (use part of 192.168.0.0/16, 10.0.0.0/8 or 172.16.0.0/12)"); continue
        if n not in nets: nets.append(n)
    if len(nets) > MAX_RANGES: errors.append(f"use at most {MAX_RANGES} ranges")
    return nets, errors


def home_networks(s):
    value = ((s or {}).get("home_cidrs") or DEFAULT_HOME).strip()
    with _lock:
        if value not in _cache:
            nets, _ = parse_home(value)
            _cache.clear(); _cache[value] = nets or parse_home(DEFAULT_HOME)[0]
        return _cache[value]


def in_home(ip, s):
    """True for the laptop itself or an address inside the home range."""
    a = _ip(ip)
    if a is None: return False
    if a.is_loopback: return True
    return any(a.version == n.version and a in n for n in home_networks(s))


def forwarded(headers):
    try:
        return [h for h in FORWARD_HEADERS if headers.get(h)]
    except Exception:
        return []


def classify(environ, headers, remote_addr, s):
    """{ip, origin, via, forwarded, problem} for one request."""
    tag = (environ or {}).get(LISTENER_KEY)
    via = tag if tag in ("tunnel", "inet") else "lan"
    fw = forwarded(headers)
    if via == "inet":                       # HTTPS work (D4): the direct internet listeners; forwarding headers are ignored there too
        return {"ip": remote_addr or "", "origin": "internet", "via": via, "forwarded": fw, "problem": None}
    if via == "tunnel":
        a = _ip(headers.get("CF-Connecting-IP") if headers is not None else "")
        if a is None or a.is_loopback or a.is_unspecified:
            return {"ip": remote_addr or "", "origin": "internet", "via": via, "forwarded": fw, "problem": "no-visitor-address"}
        return {"ip": str(a), "origin": "internet", "via": via, "forwarded": fw, "problem": None}
    ip = remote_addr or ""; a = _ip(ip)
    if a is not None and a.is_loopback:
        return {"ip": ip, "origin": "internet" if fw else "laptop", "via": via, "forwarded": fw, "problem": "forwarded-to-lan" if fw else None}
    return {"ip": ip, "origin": "home" if in_home(ip, s) else "internet", "via": via, "forwarded": fw, "problem": None}


def check_new_home(value, keep_ips):
    """(networks, errors) for a home range an admin wants to save. keep_ips are addresses that must stay at home (the admin's own and
    the laptop's LAN addresses), so nobody locks themselves out by mistake."""
    nets, errors = parse_home(value)
    if not nets and not errors: errors.append("give at least one range, for example 192.168.4.0/24")
    if errors: return nets, errors
    for ip in keep_ips or []:
        a = _ip(ip)
        if a is None or a.is_loopback or not any(a.version == p.version and a in p for p in PRIVATE): continue
        if not any(a.version == n.version and a in n for n in nets):
            errors.append(f"{a} (the address you're using now) would no longer be at home: include it, or make the change on the laptop itself")
    return nets, errors


def suggested_ranges(local_ips):
    """The /24 of each of this laptop's private IPv4 addresses (Admin > Network offers them)."""
    out = []
    for ip in local_ips or []:
        a = _ip(ip)
        if a is not None and a.version == 4 and any(a in p for p in PRIVATE[:3]):
            n = ipaddress.ip_network(f"{a}/24", strict=False)
            if str(n) not in out: out.append(str(n))
    return out
