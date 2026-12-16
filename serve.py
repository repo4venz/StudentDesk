"""Runs the web server with the address, port and HTTPS settings chosen by the parent (Settings > Network)."""
import ipaddress, os, socket, sys
from studyportal.app import create_app
from studyportal import db, config, netsetup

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
    if s.get("https") == "1" and not https: db.notify(con, "HTTPS is switched on but the certificate couldn't be loaded, so the portal started without HTTPS.")
    con.commit(); con.close()
    scheme = "https" if https else "http"
    from studyportal import launcher
    _bl = launcher.banner_lines(background=os.environ.get("STUDYDESK_BACKGROUND") == "1")
    if s.get("internet_mode") != "off" and s.get("public_host"): _bl.insert(next(i for i, l in enumerate(_bl) if l.startswith((" Closing", " To stop"))), f" Over the internet:         {s.get('portal_url') or s.get('public_host')}")
    print("\n".join(_bl), flush=True)
    if https:
        try:
            from cheroot import wsgi
            from cheroot.ssl.builtin import BuiltinSSLAdapter
            server = wsgi.Server((host, port), app, numthreads=10)
            server.ssl_adapter = BuiltinSSLAdapter(s["cert_file"], s["key_file"])
            try: server.start()
            finally: server.stop()
        except ImportError:
            from werkzeug.serving import run_simple
            run_simple(host, port, app, threaded=True, ssl_context=(s["cert_file"], s["key_file"]))
    else:
        try:
            from waitress import serve
            serve(app, host=host, port=port, threads=10)
        except ImportError:
            app.run(host=host, port=port, threaded=True)

if __name__ == "__main__":
    main()
