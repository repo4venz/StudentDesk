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

def outdated(info=None):
    """When the portal started with start_portal.bat is still an older program than the one installed now (its files were replaced while it kept
    running, SD-001): the version it runs, or "" if its portal.pid comes from a version that didn't record one. None otherwise."""
    info = read_pid() if info is None else info
    if not info or not alive(info.get("pid")): return None
    v = info.get("version") or ""
    return None if v == config.VERSION else v

def outdated_lines(v):
    was = f"version {v}" if v else "an older version"
    return ["=" * 66, f" The portal that's running is still {was} of the program, but version {config.VERSION} is installed.",
            " Pages that are new or changed in this version won't open until it restarts.",
            " Double-click stop_portal.bat and type yes, then double-click start_portal.bat.",
            " (If the portal was started as administrator, run stop_portal.bat as administrator.)", "=" * 66]

def banner_lines(background=True):
    p, port, scheme, host = settings()
    L = ["=" * 66, f" Student Desk {config.VERSION} is running" + (" in the background." if background else ". Keep this window open."),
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
    old = outdated()
    print("\n".join(banner_lines(True) if old is None else outdated_lines(old)))
    if seconds > 0:
        print(f"\n This window closes by itself in {seconds} seconds. The portal keeps running.")
        time.sleep(seconds)
    return 0 if old is None else 2

def background(run_supervisor):
    """Runs the supervisor (run.py's main) without a window: output goes to logs/server.log, and a second start does nothing."""
    p, port, scheme, _ = settings()
    info = read_pid()
    if (info and alive(info.get("pid"))) or answering(port, scheme):
        print("The portal is already running."); return 0
    os.makedirs(os.path.join(p["data"], "logs"), exist_ok=True)
    log = open(os.path.join(p["data"], "logs", "server.log"), "a", buffering=1, encoding="utf-8")
    log.write(f"\n--- started in the background {datetime.datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
    with open(pid_file(), "w") as f:       # the version lets start_portal and server-status spot an old program left running after an upgrade (SD-001)
        json.dump({"pid": os.getpid(), "port": port, "started": datetime.datetime.now().isoformat(timespec="seconds"), "version": config.VERSION}, f)
    os.environ["STUDENTDESK_BACKGROUND"] = "1"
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
                  "To stop that, open PowerShell as administrator and run:  Stop-ScheduledTask -TaskName \"Student Desk portal\"\n"
                  "(if it was set up before version 38, the task is called \"Study Desk portal\")."); return 1
        try: os.remove(pid_file())
        except OSError: pass
        print("The portal isn't running."); return 0
    if confirm and input("Stop the study portal for everyone at home? Type yes to stop: ").strip().lower() != "yes":
        print("Not stopped."); return 1
    if os.name == "nt": subprocess.run(["taskkill", "/PID", str(info["pid"]), "/T", "/F"], capture_output=True)
    else:
        try: os.kill(info["pid"], signal.SIGTERM)
        except PermissionError: pass                      # reported below: the process is still there
    for _ in range(40):
        if not alive(info["pid"]) and not answering(port, scheme): break
        time.sleep(0.5)
    if alive(info["pid"]):
        # SD-002: keep portal.pid, so stop_portal.bat can find the portal again, and say why it didn't stop (usually: started as administrator)
        print("The portal is still running: Windows didn't let this window stop it. If it was started as administrator, right-click stop_portal.bat, "
              "choose Run as administrator and type yes. Otherwise wait a minute and try again."); return 1
    try: os.remove(pid_file())
    except OSError: pass
    if answering(port, scheme): print("The portal may still be stopping; try again in a minute."); return 1
    print("The portal has stopped."); return 0
