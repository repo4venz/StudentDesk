"""Unit tests: colour schemes, static file versions and error pages."""
import re
import pytest
from studyportal import themes, config
from tests.conftest import csrf_of, text


@pytest.mark.parametrize("key, expected", [("warm-slate", "warm-slate"), ("royal-indigo", "royal-indigo"), ("neon-pink", None), ("", None), (None, None),
                                           ('"><script>', None), ("slate-night", None)])
def test_scheme_allow_list(key, expected):
    assert themes.valid(key) == expected


@pytest.mark.parametrize("scheme, mode, look", [("classic-navy-teal", "light", "classic-navy-teal"), ("classic-navy-teal", "dark", "dark-study"), ("warm-slate", "dark", "slate-night"),
                                                ("sage-parchment", "dark", "sage-night"), ("royal-indigo", "dark", "royal-night"), ("dark-study", "light", "study-light"),
                                                ("charcoal-espresso", "light", "espresso-light"), ("bogus", "dark", "dark-study"), ("warm-slate", "bogus", "warm-slate")])
def test_scheme_and_mode_resolve(scheme, mode, look):
    assert themes.resolve(scheme, mode, None)[0] == look


def test_every_look_meets_wcag_aa():
    assert themes.check() == []


def test_broken_saved_scheme_falls_back(portal, clients):
    portal.con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('ui_theme', 'not-a-scheme')"); portal.con.commit()
    assert 'data-theme="classic-navy-teal"' in clients["parent"].get("/parent").get_data(as_text=True)


def test_static_files_carry_the_version(clients):
    body = clients["student"].get("/student").get_data(as_text=True)
    for f in ("ui.css", "themes.css", "app.js"):
        assert f"/static/{f}?v={config.VERSION}" in body


LEAKS = ("Traceback", "File \"", "/home/", "studyportal/", "sqlite3", "SELECT ", "OperationalError", "Werkzeug")


@pytest.mark.parametrize("who, url, code", [("anon", "/no-such-page", 404), ("student", "/admin/users", 403), ("student", "/parent/content/1/delete", 405)])
def test_error_pages_are_styled_and_leak_nothing(clients, who, url, code):
    r = clients[who].get(url)
    body = r.get_data(as_text=True)
    assert r.status_code == code and "Error code" in body and 'class="sheet narrow"' in body
    assert not [x for x in LEAKS if x in body]


def test_server_error_page_hides_details_and_secrets(portal, clients):
    from studyportal import db as _db
    _db.set_setting(portal.con, "smtp_password", "Super-Secret-Mail-99", portal.db_path); portal.con.commit()
    real = portal.app.view_functions["help_page"]
    portal.app.view_functions["help_page"] = lambda: (_ for _ in ()).throw(RuntimeError("SELECT secret FROM users WHERE p = '/home/me/portal.db' Super-Secret-Mail-99"))
    try: r = clients["parent"].get("/help")
    finally: portal.app.view_functions["help_page"] = real
    body = r.get_data(as_text=True)
    assert r.status_code == 500 and "Error code" in body
    assert not [x for x in LEAKS + ("Super-Secret-Mail-99", "RuntimeError") if x in body]
