"""Runs the web server with the address, port and HTTPS settings chosen by the parent (Settings > Network).

Version 38 (R2): two listeners. The LAN listener (the chosen address and port) takes direct connections only; forwarding headers are
ignored there. When Cloudflare Tunnel is on, a second listener on 127.0.0.1:<tunnel_port> takes cloudflared's connections, and
everything arriving on it counts as the internet (studyportal/origin.py). Both run waitress with limits on connections, time-outs and
request sizes. The development servers are never used: if waitress (or cheroot, for HTTPS) is missing, the portal says so.
"""
import ipaddress, os, socket, sys, threading
from studyportal.app import create_app
from studyportal import db, config, netsetup, origin

# waitress limits (R2): enough for a family, small enough that one flood can't take the laptop down
LIMITS = dict(threads=12, connection_limit=200, channel_timeout=30, cleanup_interval=10, backlog=256, asyncore_use_poll=True,
              max_request_header_size=64 * 1024, max_request_body_size=48 * 1024 * 1024, ident="Student Desk")


class Listener:
    """Tags every request with the listener it arrived on. A browser can't set this: it isn't a header."""
    def __init__(self, app, name): self.app, self.name = app, name
    def __call__(self, environ, start_response):
        environ[origin.LISTENER_KEY] = self.name
        if self.name == "tunnel": environ["wsgi.url_scheme"] = "https"      # visitors reach Cloudflare over HTTPS; cloudflared forwards to us on the laptop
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

def main():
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
    https = s.get("https") == "1" and netsetup.cert_info(s.get("cert_file"), s.get("key_file"))[0]
    if s.get("https") == "1" and not https: db.notify(con, "HTTPS is switched on but the certificate couldn't be loaded, so the portal started without HTTPS.", audience="admin")
    if https:
        try: import cheroot  # noqa: F401
        except ImportError:
            https = False; db.notify(con, "HTTPS is switched on but its server (cheroot) isn't installed, so the portal started without HTTPS. Run the upgrade again to install it.", audience="admin")
    tunnel = None
    if s.get("internet_mode") == "tunnel":
        try: tp = int(s.get("tunnel_port") or 5081)
        except ValueError: tp = 5081
        if tp != port and 1024 <= tp <= 65535 and can_bind("127.0.0.1", tp): tunnel = tp
        else: db.notify(con, f"Cloudflare Tunnel is on, but its listener couldn't use 127.0.0.1:{tp}, so the portal can't be reached through the tunnel. Choose another tunnel port on Admin > Network.", audience="admin")
    con.commit(); con.close()
    try:
        import waitress
    except ImportError:
        print("!! The web server (waitress) isn't installed. Run the upgrade or install again; the portal can't start without it."); sys.exit(1)
    scheme = "https" if https else "http"
    from studyportal import launcher
    _bl = launcher.banner_lines(background=os.environ.get("STUDYDESK_BACKGROUND") == "1")
    if s.get("internet_mode") != "off" and s.get("public_host"): _bl.insert(next(i for i, l in enumerate(_bl) if l.startswith((" Closing", " To stop"))), f" Over the internet:         {s.get('portal_url') or s.get('public_host')}")
    if tunnel: _bl.append(f" Cloudflare Tunnel listener: http://127.0.0.1:{tunnel} (point cloudflared's ingress here)")
    print("\n".join(_bl), flush=True)
    from studyportal import channels as _ch
    _ch.start_polling(p["db"])                     # 38.0 (D38-7): Telegram by long polling while there's no webhook; keeps the webhook in step with the tunnel
    if tunnel:
        threading.Thread(target=waitress.serve, kwargs=dict(app=Listener(app, "tunnel"), host="127.0.0.1", port=tunnel, **LIMITS), daemon=True, name="tunnel-listener").start()
    lan = Listener(app, "lan")
    if https:
        from cheroot import wsgi
        from cheroot.ssl.builtin import BuiltinSSLAdapter
        server = wsgi.Server((host, port), lan, numthreads=LIMITS["threads"], request_queue_size=LIMITS["backlog"], timeout=LIMITS["channel_timeout"],
                             max=2 * LIMITS["threads"], accepted_queue_size=LIMITS["connection_limit"], server_name="Student Desk")
        server.ssl_adapter = BuiltinSSLAdapter(s["cert_file"], s["key_file"])
        try: server.start()
        finally: server.stop()
    else:
        waitress.serve(lan, host=host, port=port, **LIMITS)

if __name__ == "__main__":
    main()
