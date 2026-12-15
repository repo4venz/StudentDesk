"""SD-002 (found on 15 Dec 2026 while restarting the local copy for SD-001): manage.py stop-server (stop_portal.bat) deleted portal.pid and exited 0
even when Windows refused to stop the portal ("Access is denied": it had been started as administrator). The portal kept running, and the next
stop_portal.bat wrongly said it was the background task and suggested Stop-ScheduledTask."""
import json, os, types
import pytest
from studyportal import config, launcher


@pytest.fixture
def pidfile(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path)); monkeypatch.setenv("PORTAL_PORT", "5999")
    fp = os.path.join(str(tmp_path), "portal.pid")
    with open(fp, "w") as f: json.dump({"pid": 34648, "port": 5999, "started": "2026-12-15T10:26:12"}, f)
    monkeypatch.setattr(launcher.time, "sleep", lambda s: None)
    return fp


def fake_kill(monkeypatch, state, refuse):
    """taskkill (Windows) or os.kill (elsewhere): refused, or the portal goes away."""
    calls = []

    def run(args, **k):
        calls.append(list(args))
        if not refuse: state["up"] = False
        return types.SimpleNamespace(returncode=128 if refuse else 0, stdout="", stderr="ERROR: Access is denied." if refuse else "")

    def kill(pid, sig):
        calls.append(["kill", pid])
        if refuse: raise PermissionError("Operation not permitted")
        state["up"] = False
    monkeypatch.setattr(launcher.subprocess, "run", run); monkeypatch.setattr(launcher.os, "kill", kill)
    monkeypatch.setattr(launcher, "alive", lambda pid: state["up"]); monkeypatch.setattr(launcher, "answering", lambda *a, **k: state["up"])
    return calls


def test_refused_stop_keeps_the_pid_file_and_says_to_use_administrator(pidfile, monkeypatch, capsys):
    calls = fake_kill(monkeypatch, {"up": True}, refuse=True)
    assert launcher.stop_server(confirm=False) != 0
    out = capsys.readouterr().out
    assert calls, "it must try to stop the portal"
    assert os.path.exists(pidfile), "portal.pid must stay while the portal still runs, so stop_portal.bat can find it again"
    assert "administrator" in out and "stop_portal.bat" in out and "has stopped" not in out


def test_successful_stop_still_removes_the_pid_file(pidfile, monkeypatch, capsys):
    fake_kill(monkeypatch, {"up": True}, refuse=False)
    assert launcher.stop_server(confirm=False) == 0
    assert "The portal has stopped." in capsys.readouterr().out and not os.path.exists(pidfile)
