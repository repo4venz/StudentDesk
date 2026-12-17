"""Phase 9: bugs found by the defence checks on the local copy (tests/pen/defences_run.py, check 3: rate limit and flood ban).

SD-049 (open for 38.0, strict xfail): the requests of one flood each add their own block rule. On 17 Dec 2026 at 22:30, 960 requests in
18 s from 192.168.4.20 gave 7 identical rules ('901 requests in a minute (flood)' to '907 ...'), 7 'Security: blocked' notices to every
account, 7 audit lines and 7 alert emails where security emails are set; an admin has to remove the address 7 times on Admin > Firewall.
security.ban looks for a block rule and then adds one, so requests that look at the same moment all add one."""
import threading

import pytest

from studyportal import db, security

FLOOD = "901 requests in a minute (flood)"


@pytest.mark.xfail(strict=True, reason="SD-049 (open for 38.0): the requests of one flood each add their own block rule for the address")
def test_a_flood_of_requests_at_once_blocks_the_address_with_one_rule(portal, monkeypatch):
    path = portal.app.config["DB_PATH"]; ip = "192.0.2.49"                       # a documentation address
    real = security.matching_rule; gate = threading.Barrier(3, timeout=3)

    def looked(con, ip_, action):
        r = real(con, ip_, action)
        try: gate.wait()                                                         # the requests of one flood look at the same moment
        except threading.BrokenBarrierError: pass                                # a portal that makes them take turns doesn't wait for the others
        return r
    monkeypatch.setattr(security, "matching_rule", looked)
    made = []

    def one_request():
        con = db.connect(path)
        try: made.append(security.ban(con, ip, 60, FLOOD, until_admin=True)); con.commit()
        finally: con.close()
    ts = [threading.Thread(target=one_request) for _ in range(3)]
    for t in ts: t.start()
    for t in ts: t.join(60)
    con = db.connect(path)
    rules = con.execute("SELECT COUNT(*) FROM ip_rules WHERE cidr = ? AND action = 'block'", (ip,)).fetchone()[0]; con.close()
    assert len(made) == 3, "a request didn't finish"
    assert rules == 1, f"{rules} block rules for one address: an admin has to remove it {rules} times"
    assert made.count(True) == 1, f"{made.count(True)} 'blocked' alerts for one flood"           # ban() True = audit line, notice and email


def test_one_request_blocks_an_address_once(portal):
    """The same rule without the race: a second ban of a blocked address adds nothing and raises no second alert (passes on 37.1)."""
    path = portal.app.config["DB_PATH"]; ip = "192.0.2.50"
    con = db.connect(path)
    try:
        assert security.ban(con, ip, 60, FLOOD, until_admin=True) is True; con.commit()
        assert security.ban(con, ip, 60, FLOOD, until_admin=True) is False; con.commit()
        assert con.execute("SELECT COUNT(*) FROM ip_rules WHERE cidr = ? AND action = 'block'", (ip,)).fetchone()[0] == 1
    finally: con.close()
