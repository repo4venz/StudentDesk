"""SD-003 (found by bandit B104 in Phase 2, 15 Dec 2026): when the configured address and port couldn't be used, serve.py started the portal on
0.0.0.0:5000 whatever address the admin had chosen. An admin who chose "this laptop only" (127.0.0.1) got a portal open to the whole home network.
A loopback choice must stay on the laptop; any other address keeps the old fallback (a fixed home address can disappear after a network change)."""
import sqlite3
import pytest
import waitress
import serve
from studyportal import config, db


@pytest.fixture
def started(tmp_path, monkeypatch):
    """Runs serve.main() against a temporary data folder with the given settings and busy addresses; returns where it listened and the notices."""
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path)); monkeypatch.setattr(config, "PENDING_MOVE", None); monkeypatch.delenv("PORTAL_PORT", raising=False)
    monkeypatch.setenv("STUDYDESK_NO_THREADS", "1")

    def run(settings, busy):
        serve.create_app()                                                         # makes the database, as the first start does
        con = sqlite3.connect(config.paths()["db"])
        for k, v in settings.items(): con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (k, v))
        con.commit(); con.close()
        got = {}
        monkeypatch.setattr(serve, "can_bind", lambda host, port: (host, port) not in busy)
        monkeypatch.setattr(waitress, "serve", lambda app, host=None, port=None, **k: got.update(host=host, port=port))
        serve.main()
        con = db.connect(config.paths()["db"])
        got["notes"] = [r[0] for r in con.execute("SELECT text FROM notifications ORDER BY id")]; con.close()
        return got
    return run


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_loopback_choice_stays_on_this_laptop_when_the_port_is_busy(started, host):
    got = started({"bind_host": host, "port": "5055"}, busy={(host, 5055)})
    assert got["host"] == host and got["port"] == 5000, f"fell back to {got['host']}:{got['port']}: the admin chose {host} (this laptop only)"
    assert any(host + ":5000" in n for n in got["notes"]), "the notice must name the address actually used"
    assert not any("all connections" in n for n in got["notes"])


def test_other_address_keeps_the_all_connections_fallback(started):
    got = started({"bind_host": "10.0.0.77", "port": "5055"}, busy={("10.0.0.77", 5055)})
    assert (got["host"], got["port"]) == ("0.0.0.0", 5000)


def test_default_address_and_free_port_are_unchanged(started):
    got = started({"port": "5055"}, busy=set())
    assert (got["host"], got["port"]) == ("0.0.0.0", 5055) and not any("Couldn't use" in n for n in got["notes"])
