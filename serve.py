"""Runs the web server with the address, port and HTTPS settings chosen by the parent (Settings > Network).

HTTPS work (D2, D4): studyportal/tlsconf.py plans the listeners: home HTTP, home HTTPS (its own port, or HTTPS on the home port as
before), internet direct HTTPS and HTTP (origin "inet": always the internet), and the tunnel. HTTPS listeners use cheroot with a
certificate that is reloaded in place when it changes.

Version 38 (R2): two listeners. The LAN listener (the chosen address and port) takes direct connections only; forwarding headers are
ignored there. When Cloudflare Tunnel is on, a second listener on 127.0.0.1:<tunnel_port> takes cloudflared's connections, and
everything arriving on it counts as the internet (studyportal/origin.py). Both run waitress with limits on connections, time-outs and
request sizes. The development servers are never used: if waitress (or cheroot, for HTTPS) is missing, the portal says so.
"""
import datetime, ipaddress, json, os, socket, sys, threading, time
from studyportal.app import create_app
from studyportal import db, config, netsetup, origin, tlsconf

# waitress limits (R2): enough for a family, small enough that one flood can't take the laptop down
LIMITS = dict(threads=12, connection_limit=200, channel_timeout=30, cleanup_interval=10, backlog=256, asyncore_use_poll=True,
              max_request_header_size=64 * 1024, max_request_body_size=48 * 1024 * 1024, ident="Student Desk")


class Listener:
    """Tags every request with the listener it arrived on. A browser can't set this: it isn't a header."""
    def __init__(self, app, name): self.app, self.name = app, name
    def __call__(self, environ, start_response):
        environ[origin.LISTENER_KEY] = self.name
        if self.name == "tunnel": environ["wsgi.url_scheme"] = "https"      # visitors reach Cloudflare over HTTPS (CF-Visitor says when they didn't: app.py)
        return self.app(environ, start_response)

def can_bind(host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try: s.bind((host, port)); return True
    except OSError: return False
    finally: s.close()

def on_this_laptop_only(host):
    """True for an address only this laptop can reach (127.0.0.1, ::1, localhost)."""
    if (host or "").strip().lower() == "localhost": return True
    try: return ipaddress.ip_address((host or "").strip()).is_loopback
    except ValueError: return False

def server_pid_file(): return os.path.join(config.paths()["data"], "server.pid")

def write_server_pid(host, port):
    """V38-B34: which process is listening, so manage.py stop-server can stop a portal it didn't start (the background task's) once it has
    checked that the process on the port really is this one. Written at every start, removed when the server ends."""
    try: sup = int(config.env("SUPERVISOR_PID") or 0) or None
    except ValueError: sup = None
    try:
        with open(server_pid_file(), "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "supervisor": sup, "host": host, "port": port, "version": config.VERSION,
                       "started": datetime.datetime.now().isoformat(timespec="seconds")}, f)
    except OSError: pass

def forget_server_pid():
    """Removes server.pid if it is still this server's (a later start writes its own)."""
    try:
        with open(server_pid_file(), encoding="utf-8") as f: mine = json.load(f).get("pid") == os.getpid()
        if mine: os.remove(server_pid_file())
    except (OSError, ValueError, AttributeError): pass

def exit_with_supervisor(pid=None, on_gone=None, poll=1.0):
    """V38-B34 (SD-041): ends this server as soon as the supervisor that started it (run.py) ends, however it ends. Stopping the background
    task ends only the process the task started; on Windows the venv's python.exe lets run.py's children (this server and its own launcher)
    out of the job that would end them with it, so the server kept listening. Returns the watching thread, or None without a supervisor."""
    if pid is None: pid = config.env("SUPERVISOR_PID")
    try: pid = int(pid)
    except (TypeError, ValueError): return None
    if pid <= 0: return None
    if on_gone is None:
        def on_gone(): forget_server_pid(); os._exit(0)
    def watch():
        if os.name == "nt":
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.restype = ctypes.c_void_p; k32.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
            k32.WaitForSingleObject.restype = ctypes.c_uint32; k32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
            h = k32.OpenProcess(0x00100000, False, pid)                      # SYNCHRONIZE: enough to wait for it to end
            if not h:
                if ctypes.get_last_error() != 87: return                   # not "no such process" (access denied, say): can't watch it, so keep serving
            elif k32.WaitForSingleObject(h, 0xFFFFFFFF) != 0: return       # returns 0 (WAIT_OBJECT_0) when the supervisor has ended
        elif os.getppid() == pid:
            while os.getppid() == pid: time.sleep(poll)                    # the parent went: this process was handed to another one
        else:
            while True:
                try: os.kill(pid, 0)
                except ProcessLookupError: break
                except PermissionError: pass
                time.sleep(poll)
        on_gone()
    t = threading.Thread(target=watch, daemon=True, name="supervisor-watch"); t.start()
    return t

def serve_one(app, l, s):
    """Runs one listener until it stops: cheroot with a reloadable certificate for HTTPS, waitress for HTTP."""
    wsgi_app = Listener(app, l["tag"])
    tlsconf.SERVING[l["port"]] = l["name"]
    if l["tls"]:
        from cheroot import wsgi
        cf, kf = tlsconf.slot_pair(s, l["tls"])
        server = wsgi.Server((l["host"], l["port"]), wsgi_app, numthreads=LIMITS["threads"], request_queue_size=LIMITS["backlog"], timeout=LIMITS["channel_timeout"],
                             max=2 * LIMITS["threads"], accepted_queue_size=LIMITS["connection_limit"], server_name="Student Desk")
        server.ssl_adapter = tlsconf.adapter(l["tls"], cf, kf)            # HTTPS work: certificates are swapped in place when renewed (no restart)
        try: server.start()
        finally: server.stop()
    else:
        import waitress
        waitress.serve(wsgi_app, host=l["host"], port=l["port"], **LIMITS)

def check_listeners(con, s, listeners, main_port):
    """Leaves out listeners that can't start, telling admins why. HTTPS never starts without a certificate that loads; the home port
    falls back to HTTP as before, but the internet HTTPS listener and an HTTPS tunnel listener stay off (they fail closed)."""
    try:
        import cheroot  # noqa: F401
        have_cheroot = True
    except ImportError:
        have_cheroot = False
    ready = []
    for l in listeners:
        if l["tls"]:
            cf, kf = tlsconf.slot_pair(s, l["tls"])
            why = None if have_cheroot else "its server (cheroot) isn't installed. Run the upgrade again to install it"
            if why is None and not netsetup.cert_info(cf, kf)[0]: why = "the certificate couldn't be loaded"
            if why:
                if l["name"] == "home":
                    db.notify(con, "HTTPS is switched on but " + ("the certificate couldn't be loaded" if have_cheroot else "its server (cheroot) isn't installed")
                              + ", so the portal started without HTTPS." + ("" if have_cheroot else " Run the upgrade again to install it."), audience="admin")
                    l = dict(l, tls=None, label="Home network (HTTP)")
                else:
                    db.notify(con, f"{l['label']} wasn't started because {why}. Nothing is served there without HTTPS. Fix it on Admin > HTTPS certificates, then restart the portal.", "/admin/certs", audience="admin")
                    continue
        if l["name"] != "home":
            low = 1024 if l["tag"] != "inet" else 1
            if l["port"] == main_port or not (low <= l["port"] <= 65535) or not can_bind(l["host"], l["port"]):
                if l["tag"] == "tunnel":
                    db.notify(con, f"Cloudflare Tunnel is on, but its listener couldn't use 127.0.0.1:{l['port']}, so the portal can't be reached through the tunnel. Choose another tunnel port on Admin > Network.", audience="admin")
                else:
                    db.notify(con, f"{l['label']} couldn't use port {l['port']} (another program may be using it), so it wasn't started. Choose another port on Admin > Network.", audience="admin")
                continue
        ready.append(l)
    return ready

def banner_extras(s, others):
    """The start-up window's lines for the listeners besides the home port: home HTTPS (on this laptop and, when it listens on the home
    network, the addresses phones and tablets use), the internet ports, and the public address."""
    extra = []
    for l in others:
        if l["name"] == "home-https":
            extra += [f" Home network, HTTPS:        https://localhost:{l['port']}"]
            extra += [f" Phones/tablets, HTTPS:      https://{ip}:{l['port']}" for ip in netsetup.local_ips() if l["host"] in ("0.0.0.0", ip)]
        elif l["tag"] == "inet": extra += [f" {l['label'] + ':':<27}listening on port {l['port']}"]
    if s.get("internet_mode") != "off" and s.get("public_host"): extra.append(f" Over the internet:         {s.get('portal_url') or s.get('public_host')}")
    return extra

def main():
    exit_with_supervisor()                         # V38-B34 (SD-041): never outlive run.py, whatever stops it
    app = create_app()
    p = config.paths(); con = db.connect(p["db"]); s = db.get_settings(con, p["db"])
    host = s.get("bind_host") or "0.0.0.0"; port = int(os.environ.get("PORTAL_PORT") or s.get("port") or 5000)
    if not can_bind(host, port):
        if on_this_laptop_only(host):          # SD-003: the admin chose "this laptop only", so the fallback must not open the portal to the network
            msg = f"Couldn't use {host}:{port} (another program may be using it), so the portal started on {host}:5000 (this laptop only)."
            print("!! " + msg); db.notify(con, msg); port = 5000
        else:
            msg = f"Couldn't use {host}:{port} (another program may be using it), so the portal started on all connections, port 5000."
            print("!! " + msg); db.notify(con, msg); host, port = "0.0.0.0", 5000
        if not can_bind(host, port): print("!! Port 5000 is busy too. Close the other program and start again."); con.commit(); sys.exit(1)
    planned, notes = tlsconf.plan(s, port=port, host=host)            # HTTPS work: home HTTP and HTTPS ports, internet and tunnel listeners
    for n in notes: db.notify(con, n, "/parent/network", audience="admin")
    listeners = check_listeners(con, s, planned, port)
    con.commit(); con.close()
    try:
        import waitress
    except ImportError:
        print("!! The web server (waitress) isn't installed. Run the upgrade or install again; the portal can't start without it."); sys.exit(1)
    main_l, others = listeners[0], listeners[1:]
    from studyportal import launcher
    _bl = launcher.banner_lines(background=config.env("BACKGROUND") == "1")
    at = next((i for i, l in enumerate(_bl) if l.startswith((" Closing", " To stop"))), len(_bl) - 1)
    _bl[at:at] = banner_extras(s, others)
    for l in others:
        if l["tag"] == "tunnel": _bl.append(f" Cloudflare Tunnel listener: {'https' if l['tls'] else 'http'}://127.0.0.1:{l['port']} (point cloudflared's ingress here)")
    print("\n".join(_bl), flush=True)
    from studyportal import channels as _ch
    _ch.start_polling(p["db"])                     # 38.0 (D38-7): Telegram by long polling while there's no webhook; keeps the webhook in step with the tunnel
    for l in others:
        threading.Thread(target=serve_one, args=(app, l, s), daemon=True, name=f"{l['name']}-listener").start()
    if any(l["tls"] for l in listeners) and config.env("NO_THREADS") != "1": tlsconf.start_watcher(p["db"])
    write_server_pid(host, port)                   # V38-B34: lets manage.py stop-server stop a portal it didn't start, once it's sure it's this one
    try:
        if main_l["tls"]: serve_one(app, main_l, s)
        else:
            tlsconf.SERVING[main_l["port"]] = main_l["name"]
            waitress.serve(Listener(app, "lan"), host=main_l["host"], port=main_l["port"], **LIMITS)
    finally:
        forget_server_pid()

if __name__ == "__main__":
    main()
