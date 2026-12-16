"""SD-013: the auditor (read-only) was offered changes on Admin > Security that are always refused (403): sign a device out,
sign out every other device, save the sign-in settings, send the weekly report now. Now it sees the values only, like Users
and Versions; an admin still gets every form."""
ADMIN_FORMS = ('name="act" value="revoke"', 'name="act" value="revoke_all"', 'name="act" value="settings"', 'name="act" value="report"')


def test_security_shows_the_auditor_the_values_without_forms(clients, portal):
    a = clients["auditor"]
    clients["parent"].get("/parent")                                              # another device signed in, so there's one to list
    page = a.text(a.get("/parent/security"))
    assert not [f for f in ADMIN_FORMS if f in page], "change forms offered"
    assert "You have read-only access." in page
    idle = portal.one("SELECT value FROM settings WHERE key = 'sec_idle_minutes'")
    assert f"<td>{idle[0] if idle else 30}</td>" in page
    assert "Devices signed in" in page and "Recent security events" in page   # everything it may read is still there


def test_an_admin_still_gets_every_form(clients):
    page = clients["admin"].text(clients["admin"].get("/parent/security"))
    assert all(f in page for f in ADMIN_FORMS)
