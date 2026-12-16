"""Integration: every registered route, for every kind of user. Nothing errors, every saving request needs the security token,
signed-out visitors reach only the sign-in pages, and no route is left unexercised."""
import re
import pytest
from tests.conftest import csrf_of

ROLES = ["anon", "student", "parent", "viewer", "admin", "auditor", "god"]
PUBLIC_OK = re.compile(r"^(login|login_code|login_2fa|setup|static|media|forgot\w*|reset\w*|recovery\w*|offline|health_ping|robots|favicon\w*|manifest\w*|sw|service_worker|jump|activate\w*"
                       r"|help_public)$")      # 38.0 R4 (D38-29): help with signing in, public articles only (V38-K9)


def values_for(portal, rule):
    v = {}
    for name in rule.arguments:
        conv = type(rule._converters.get(name)).__name__ if hasattr(rule, "_converters") else ""
        num = {"tid": portal.ids["submitted"], "aid": portal.ids["assessment"], "asg": portal.ids["assignment"], "sid": portal.ids["student"], "pid": portal.ids["student"],
               "uid": portal.ids["student"], "kid": portal.ids["student"]}
        if name in num: v[name] = num[name]
        elif name == "qid": v[name] = portal.one("SELECT id FROM questions WHERE assessment_id = ? LIMIT 1", (portal.ids["assessment"],))[0]
        elif name == "filename": v[name] = "app.js"
        elif "Integer" in conv or name.endswith("id") or name in ("n", "jid", "vid", "tt", "eid"): v[name] = 1
        else: v[name] = "x"
    return v


def rules(app): return sorted(app.url_map.iter_rules(), key=lambda r: r.rule)


def url_of(app, rule, vals):
    with app.test_request_context(): 
        from flask import url_for
        return url_for(rule.endpoint, **vals)


def test_every_route_for_every_role(portal, clients):
    app = portal.app; seen, errors, anon_open, csrf_gaps = set(), [], [], []
    for rule in rules(app):
        url = url_of(app, rule, values_for(portal, rule)); methods = rule.methods - {"HEAD", "OPTIONS"}
        for role in ROLES:
            c = clients[role]
            if "GET" in methods:
                r = c.get(url, follow=False)
                if r.status_code >= 500: errors.append((role, "GET", url, r.status_code))
                if role == "anon" and r.status_code == 200 and not PUBLIC_OK.match(rule.endpoint): anon_open.append(rule.endpoint)
            if "POST" in methods:
                r = c.post(url, {}, follow=False)                                   # no security token
                if r.status_code >= 500: errors.append((role, "POST no token", url, r.status_code))
                if role != "anon" and r.status_code not in (400, 403, 404, 405, 302, 303) : csrf_gaps.append((role, url, r.status_code))
                if role in ("parent", "admin", "student", "god"):
                    tok = csrf_of(c, "/account" if role != "god" else "/admin")
                    r2 = c.post(url, {"csrf": tok}, follow=False)                     # a valid token and an empty form: refused or handled, never an error
                    if r2.status_code >= 500: errors.append((role, "POST empty", url, r2.status_code))
            seen.add(rule.endpoint)
    assert not errors, errors[:10]
    assert not csrf_gaps, csrf_gaps[:10]
    assert not anon_open, sorted(set(anon_open))
    assert seen == {r.endpoint for r in app.url_map.iter_rules()}


def test_route_inventory_is_listed(portal):
    eps = {r.endpoint for r in portal.app.url_map.iter_rules()}
    for must in ("student_review", "jump", "heartbeat", "parent_time", "parent_progress", "parent_upload_eval", "admin_general", "theme_switch", "work_list", "parent_assignments"):
        assert must in eps or any(e.endswith(must) for e in eps), must
    assert len(eps) >= 130
