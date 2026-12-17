"""Phase 11 (Windows scripts): stopping the background task must stop the whole portal.

The task 'Study Desk portal' runs  .venv\\Scripts\\python.exe run.py  (install_autostart.ps1). Stopping a task (Stop-ScheduledTask, which
upgrade_portal, rollback_portal, uninstall_autostart and uninstall_portal all rely on) ends the process the task started. run.py's server,
serve.py, is a second Python process started through the venv's python.exe, and it is not ended with it: it keeps listening on the portal's port.
Found by the administrator run of 17 Dec 2026 (SD-041); this test shows the same thing without administrator rights, by ending only the top
process exactly as stopping the task does."""
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

psutil = pytest.importorskip("psutil")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); return port


def running(c):
    """True while the process is still there (a process that ends between two questions to psutil counts as ended)."""
    try: return c.is_running() and c.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess: return False


def answering(port):
    try: urllib.request.urlopen(f"http://127.0.0.1:{port}/login", timeout=2); return True
    except urllib.error.HTTPError: return True
    except Exception: return False


@pytest.mark.skipif(os.name != "nt", reason="the background task and the venv launcher are Windows behaviour")
# SD-041, fixed in 38.0 (V38-B34)
def test_ending_the_process_the_background_task_started_stops_the_portal(tmp_path):
    data = tmp_path / "data"; data.mkdir(); port = free_port()
    env = dict(os.environ, STUDYDESK_DATA=str(data), PYTHONDONTWRITEBYTECODE="1", STUDYDESK_NO_THREADS="1")
    made = subprocess.run([sys.executable, "-c",
                           "import os, sys; sys.path.insert(0, os.getcwd()); from studyportal.app import create_app; from studyportal import db; "
                           "p = os.path.join(os.environ['STUDYDESK_DATA'], 'portal.db'); create_app(p); c = db.connect(p); "
                           f"db.set_setting(c, 'port', '{port}', p); db.set_setting(c, 'bind_host', '127.0.0.1', p); c.commit()"],
                          cwd=HERE, env=env, capture_output=True, text=True, timeout=300)
    assert made.returncode == 0, made.stderr[-800:]
    env.pop("STUDYDESK_NO_THREADS")
    top = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py")], cwd=HERE, env=env,          # what the task runs
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    family = []
    try:
        for _ in range(120):
            if answering(port): break
            time.sleep(0.5)
        else:
            pytest.fail("the portal didn't start")
        family = psutil.Process(top.pid).children(recursive=True)
        assert any("serve.py" in " ".join(c.cmdline()) for c in family), [c.cmdline() for c in family]
        top.kill()                                                         # Stop-ScheduledTask: TerminateProcess on the process the task started
        for _ in range(40):                                                # the same 20 seconds for the port and for every process to end
            left = [c for c in family if running(c)]
            if not answering(port) and not left: break
            time.sleep(0.5)
        assert not answering(port) and not left, f"still answering on {port}; still running: {[c.pid for c in left]}"
    finally:
        for c in family + [psutil.Process(top.pid)] if psutil.pid_exists(top.pid) else family:
            try: c.kill()
            except psutil.Error: pass
