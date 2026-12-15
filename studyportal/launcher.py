"""Running the portal in the background: start without a window, show the banner for a while, stop with stop_portal.bat."""
import datetime, json, os, signal, subprocess, sys, time, urllib.error, urllib.request, ssl
from . import config, db, netsetup

def settings():
    p = config.ensure_dirs(); s = {}
    if os.path.exists(p["db"]):
        con = db.connect(p["db"])
        try: s = dict(con.execute("SELECT key, value FROM settings").fetchall())
        finally: con.close()
    port = int(os.environ.get("PORTAL_PORT") or s.get("port") or 5000)
    return p, port, ("https" if s.get("https") == "1" else "http"), (s.get("bind_host") or "0.0.0.0")

def pid_file(): return os.path.join(config.paths()["data"], "portal.pid")

def read_pid():
    try: return json.load(open(pid_file()))
    except Exception: return None

def alive(pid):
    if not pid: return False
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try: os.kill(pid, 0); return True
    except OSError: return False

def answering(port, scheme="http", host="127.0.0.1"):
    try:
        urllib.request.urlopen(f"{scheme}://{host}:{port}/login", timeout=2, context=ssl._create_unverified_context() if scheme == "https" else None); return True
    except urllib.error.HTTPError: return True
    except Exception: return False

def banner_lines(background=True):
    p, port, scheme, host = settings()
    L = ["=" * 66, f" Study portal {config.VERSION} is running" + (" in the background." if background else ". Keep this window open."),
         f" Data folder (kept safe between updates): {p['data']}", f" On this laptop:            {scheme}://localhost:{port}"]
    L += [f" On phones/tablets at home: {scheme}://{ip}:{port}" for ip in netsetup.local_ips() if host in ("0.0.0.0", ip)]
    L += ([" Closing this window does NOT stop the portal: it keeps running in the background.",
           " To stop it: double-click stop_portal.bat (it asks you to confirm)."] if background else [" To stop the portal, close this window or press Ctrl+C."])
    return L + ["=" * 66]

def show_banner(seconds=90):
    p, port, scheme, _ = settings()
    for _ in range(60):
        if answering(port, scheme): break
        time.sleep(0.5)
    else:
        print(f"The portal didn't start. See {os.path.join(p['data'], 'logs', 'server.log')}"); return 1
    print("\n".join(banner_lines(True)))
    if seconds > 0:
        print(f"\n This window closes by itself in {seconds} seconds. The portal keeps running.")
        time.sleep(seconds)
    return 0

def background(run_supervisor):
    """Runs the supervisor (run.py's main) without a window: output goes to logs/server.log, and a second start does nothing."""
    p, port, scheme, _ = settings()
    info = read_pid()
    if (info and alive(info.get("pid"))) or answering(port, scheme):
        print("The portal is already running."); return 0
    os.makedirs(os.path.join(p["data"], "logs"), exist_ok=True)
    log = open(os.path.join(p["data"], "logs", "server.log"), "a", buffering=1, encoding="utf-8")
    log.write(f"\n--- started in the background {datetime.datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
    json.dump({"pid": os.getpid(), "port": port, "started": datetime.datetime.now().isoformat(timespec="seconds")}, open(pid_file(), "w"))
    os.environ["STUDYDESK_BACKGROUND"] = "1"
    child = {}
    def stop(*_):
        if child.get("p") and child["p"].poll() is None: child["p"].terminate()
        try: os.remove(pid_file())
        except OSError: pass
        os._exit(0)
    signal.signal(signal.SIGTERM, stop)
    if hasattr(signal, "SIGBREAK"): signal.signal(signal.SIGBREAK, stop)
    try: run_supervisor(stdout=log, child=child)
    finally:
        try: os.remove(pid_file())
        except OSError: pass
    return 0

def stop_server(confirm=True):
    p, port, scheme, _ = settings()
    info = read_pid()
    if not info or not alive(info.get("pid")):
        if answering(port, scheme):
            print("The portal is running, but not from start_portal.bat (it's probably the background task that starts it for every Windows user).\n"
                  "To stop that, open PowerShell as administrator and run:  Stop-ScheduledTask -TaskName \"Study Desk portal\""); return 1
        try: os.remove(pid_file())
        except OSError: pass
        print("The portal isn't running."); return 0
    if confirm and input("Stop the study portal for everyone at home? Type yes to stop: ").strip().lower() != "yes":
        print("Not stopped."); return 1
    if os.name == "nt": subprocess.run(["taskkill", "/PID", str(info["pid"]), "/T", "/F"], capture_output=True)
    else: os.kill(info["pid"], signal.SIGTERM)
    for _ in range(40):
        if not alive(info["pid"]) and not answering(port, scheme): break
        time.sleep(0.5)
    try: os.remove(pid_file())
    except OSError: pass
    print("The portal has stopped." if not answering(port, scheme) else "The portal may still be stopping; try again in a minute."); return 0
