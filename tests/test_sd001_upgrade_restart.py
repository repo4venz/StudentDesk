"""SD-001 (found in UAT on 15 Dec 2026, error SY-PROGRESS-B2EF on the local copy): upgrade_portal replaced the program while a portal started
with start_portal.bat kept running. upgrade_portal only stopped the background task, so the old program (36.0) stayed in memory and met the new
templates on disk: Parent > Progress failed with "No filter named 'ukdatetime'". start_portal.bat then said "Study portal 37.0 is running", so the
old program was never restarted.

These tests check that:
* upgrade_portal and rollback_portal stop the portal however it was started, and change nothing if it's still running;
* start_portal's window and manage.py server-status say when an older program is still running, instead of naming the installed version;
* a page that fails while the program on disk is another version tells the admin to restart the portal, and the error report says why."""
import glob, http.server, json, os, re, socket, subprocess, sys, threading
import pytest
from tests.conftest import text
from studyportal import backup, config, launcher

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(APP, "studyportal", "config.py"), encoding="utf-8") as _f:
    ON_DISK = re.search(r'^VERSION = "([^"]+)"', _f.read(), re.M).group(1)


def script(name):
    with open(os.path.join(APP, name), encoding="utf-8") as f: return f.read()


# ============================================================================================== the scripts
@pytest.mark.parametrize("name, first_change", [("upgrade_portal.ps1", "manage.py backup-now"), ("rollback_portal.ps1", "manage.py rollback")])
def test_scripts_stop_the_portal_however_it_was_started_before_changing_anything(name, first_change):
    s = script(name); change = s.index(first_change)
    assert s.index('Stop-ScheduledTask -TaskName $Task.TaskName') < change                   # the background task, as before (38.0: by either name)
    assert s.index('@("Student Desk portal", "Study Desk portal")') < change
    stop = s.find("manage.py stop-server --yes")
    assert 0 <= stop < change, "a portal started with start_portal.bat must be stopped too"
    check = s.find("manage.py server-status", stop)
    assert 0 <= check < change, "the script must check that nothing answers any more"
    refusal = s[check:change]
    assert "Nothing has been changed" in refusal and "exit 1" in refusal, "a portal that is still running must stop the script before any change"


def test_upgrade_script_still_restarts_the_background_task_or_says_how_to_start_it():
    s = script("upgrade_portal.ps1")
    assert 'Start-ScheduledTask -TaskName $Task.TaskName' in s and "start_portal.bat" in s


# ============================================================================================== start_portal's window and server-status
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); return port


@pytest.fixture
def running(tmp_path, monkeypatch):
    """Something answering on a free port, and a data folder whose portal.pid names a live process (this one), written by a program of the given version."""
    srv = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path)); monkeypatch.setenv("STUDYDESK_DATA", str(tmp_path)); monkeypatch.setenv("PORTAL_PORT", str(srv.server_port))

    def write(version):
        info = {"pid": os.getpid(), "port": srv.server_port, "started": "2026-12-15T10:26:12"}
        if version: info["version"] = version
        with open(os.path.join(str(tmp_path), "portal.pid"), "w") as f: json.dump(info, f)
        return {**os.environ, "STUDYDESK_DATA": str(tmp_path), "PORTAL_PORT": str(srv.server_port)}
    yield write
    srv.shutdown(); srv.server_close()


@pytest.mark.parametrize("old, said", [("36.0", "version 36.0"), (None, "an older version")])
def test_start_portal_window_says_an_older_program_is_still_running(running, capsys, old, said):
    running(old)                                      # None: a portal.pid written before this fix, which has no version
    assert launcher.show_banner(0) == 2
    out = capsys.readouterr().out
    assert said in out and f"version {config.VERSION} is installed" in out and "stop_portal.bat" in out and "start_portal.bat" in out
    assert f"Student Desk {config.VERSION} is running" not in out, "it must not claim the installed version is the one running"


def test_start_portal_window_unchanged_when_the_running_program_is_the_installed_one(running, capsys):
    running(config.VERSION)
    assert launcher.show_banner(0) == 0
    out = capsys.readouterr().out
    assert f"Student Desk {config.VERSION} is running in the background" in out and "is installed" not in out


def test_server_status_says_an_older_program_is_still_running(running):
    env = running("36.0")
    r = subprocess.run([sys.executable, os.path.join(APP, "manage.py"), "server-status"], cwd=APP, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "Running at" in r.stdout                                 # exit codes unchanged: 0 running, 1 not running
    assert "version 36.0" in r.stdout and "stop_portal.bat" in r.stdout


def test_background_start_records_the_program_version(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path)); monkeypatch.setenv("PORTAL_PORT", str(free_port()))
    monkeypatch.setenv("STUDYDESK_BACKGROUND", "0"); monkeypatch.setenv("STUDENTDESK_BACKGROUND", "0")   # background() sets it; monkeypatch puts it back
    monkeypatch.setattr(launcher.signal, "signal", lambda *a: None)                       # don't replace pytest's own signal handlers
    seen = {}

    def supervisor(stdout=None, child=None):
        with open(launcher.pid_file()) as f: seen.update(json.load(f))
    assert launcher.background(supervisor) == 0
    assert seen.get("version") == config.VERSION and seen.get("pid") == os.getpid()


# ============================================================================================== the page that failed in UAT
def old_program_in_memory(portal):
    """Like the program upgrade_portal left running: no 37.0 date filters. A backup exists, so Admin > Dashboard shows its date
    (Jinja checks a filter inside an {% if %} only when that part of the page is shown)."""
    backup.make_backup(portal.dir, "sd001")
    for name in ("ukdate", "ukdatetime"): portal.app.jinja_env.filters.pop(name, None)
    if portal.app.jinja_env.cache is not None: portal.app.jinja_env.cache.clear()


def newest_error(portal, path):
    rows = []
    for fp in sorted(glob.glob(os.path.join(portal.dir, "logs", "errors", "errors-*.jsonl"))):
        with open(fp, encoding="utf-8") as f: rows += [json.loads(line) for line in f if line.strip()]
    rows = [r for r in rows if (r.get("path") or "").startswith(path)]
    return rows[-1] if rows else {}


def test_old_program_meeting_new_templates_tells_the_admin_to_restart(portal, monkeypatch):
    parent, admin = portal.client("parent"), portal.client("admin")
    # What upgrade_portal left running on the local copy: 36.0's code in memory (no 37.0 date filters) and 37.0's files on disk.
    old_program_in_memory(portal)
    monkeypatch.setattr(config, "VERSION", "36.0")

    r = parent.get("/parent/progress")
    assert r.status_code == 500
    assert "The admin has been told" in text(r)                                          # a parent still gets the plain message
    err = newest_error(portal, "/parent/progress")
    assert "No filter named 'ukdatetime'" in err.get("technical", "")                    # the error seen in UAT
    assert err["code"].startswith("SY-PROGRESS-")
    assert "version 36.0" in err["technical"] and f"version {ON_DISK} is installed" in err["technical"] and "Restart the portal" in err["technical"]

    r = admin.get("/admin")                                                               # admin_home.html uses ukdatetime too
    assert r.status_code == 500
    page = text(r)
    assert "version 36.0" in page and ON_DISK in page and "stop_portal.bat" in page and "start_portal.bat" in page


def test_ordinary_server_errors_are_unchanged(portal, monkeypatch):
    """When the program on disk is the one running, a server error reads as before (no restart advice)."""
    admin = portal.client("admin")
    old_program_in_memory(portal)                     # the same failure, but the program on disk is the one running
    r = admin.get("/admin")
    assert r.status_code == 500
    page = text(r)
    assert "Admin > Error log" in page and "stop_portal.bat" not in page
    assert "Restart the portal" not in newest_error(portal, "/admin").get("technical", "")
