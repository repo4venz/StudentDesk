"""Running the portal in the background: start without a window, show the banner for a while, stop with stop_portal.bat."""
import datetime, json, os, re, signal, subprocess, sys, time, urllib.error, urllib.request, ssl
from . import config, db, netsetup

def settings():
    p = config.ensure_dirs(); s = {}
    if os.path.exists(p["db"]):
        con = db.connect(p["db"])
        try: s = dict(con.execute("SELECT key, value FROM settings").fetchall())
        finally: con.close()
    port = int(os.environ.get("PORTAL_PORT") or s.get("port") or 5000)
    from . import tlsconf
    return p, port, tlsconf.home_scheme(s), (s.get("bind_host") or "0.0.0.0")      # HTTPS work: https only when HTTPS shares the home port

def pid_file(): return os.path.join(config.paths()["data"], "portal.pid")

def read_pid():
    try: return json.load(open(pid_file()))
    except Exception: return None

def server_pid_file(): return os.path.join(config.paths()["data"], "server.pid")     # written by serve.py at every start (V38-B34)

def listeners(netstat_text, port):
    """V38-B34: the process ids listening on this TCP port in `netstat -ano` output. A listening socket is the one whose far end is 0.0.0.0:0
    or [::]:0, which doesn't depend on the language Windows shows the state in ("LISTENING", "ABHÖREN" and so on)."""
    pids = set()
    for line in (netstat_text or "").splitlines():
        f = line.split()
        if len(f) >= 5 and f[0].upper() == "TCP" and f[1].rsplit(":", 1)[-1] == str(port) and f[2] in ("0.0.0.0:0", "[::]:0") and re.fullmatch(r"[0-9]+", f[-1]):
            pids.add(int(f[-1]))
    return pids

def listening_pids(port):
    """The processes listening on the port on this laptop (Windows), or None when it can't tell."""
    if os.name != "nt": return None
    try: return listeners(subprocess.run(["netstat", "-ano"], capture_output=True, text=True, errors="replace", timeout=60).stdout, port)
    except (OSError, subprocess.SubprocessError): return None

def task_server(port):
    """V38-B34 (SD-041): the portal's server when start_portal.bat didn't start it (the background task did), as {"pid", "supervisor"}; but only
    when the process listening on the portal's port is the one server.pid names, so a stale file or another program on the port gives None."""
    try:
        with open(server_pid_file(), encoding="utf-8") as f: srv = json.load(f)
        pid, sup = int(srv.get("pid") or 0), int(srv.get("supervisor") or 0)
    except (OSError, ValueError, TypeError, AttributeError): return None
    if not pid or pid not in (listening_pids(port) or ()): return None
    return {"pid": pid, "supervisor": sup}

def stop_task_server(found, port, scheme, confirm=True):
    """Stops the server task_server found: its supervisor (run.py) first, with everything it started, or it would start the server again."""
    if confirm and input("Stop the study portal for everyone at home? Type yes to stop: ").strip().lower() != "yes":
        print("Not stopped."); return 1
    for pid in (found["supervisor"], found["pid"]):
        if pid and alive(pid): subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    for _ in range(40):
        if not alive(found["pid"]) and not answering(port, scheme): break
        time.sleep(0.5)
    if alive(found["pid"]):
        print("The portal is running as the background task, and Windows didn't let this window stop it. Right-click stop_portal.bat, choose Run as "
              "administrator and type yes, or open PowerShell as administrator and run:  Stop-ScheduledTask -TaskName \"Student Desk portal\""); return 1
    try: os.remove(server_pid_file())
    except OSError: pass
    if answering(port, scheme): print("The portal may still be stopping; try again in a minute."); return 1
    print("The portal has stopped."); return 0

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
            found = task_server(port)                       # V38-B34 (SD-041): the background task's portal, when the process on the port is its server
            if found: return stop_task_server(found, port, scheme, confirm)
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
