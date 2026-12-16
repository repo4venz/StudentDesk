"""Version 38.0 (R4, D38-29): help audiences for view-only relatives and auditors, a help page for signed-out visitors, no admin-only help
outside admins (help page, search, Ask Claude and the "Help for this page" link), and UK spelling and sentence case in every article."""
import re
import pytest
from studyportal import db, help_content as H, evaluator
from tests import run_all as R
from tests.conftest import csrf_of, text

ADMIN_ONLY = {a["id"] for a in H.A if set(a["roles"].split()) <= {"admin"}}
CAPS = {"anon": set(), "student": {"student"}, "parent": {"staff", "time", "parent", "content"}, "viewer": {"staff", "parent", "viewer"},
        "auditor": {"staff", "audit"}, "admin": {"staff", "time", "admin", "audit"}}


def ids_on(page):
    return set(re.findall(r'<section class="sheet helpart" id="([a-z0-9-]+)"', page))


def test_admin_only_articles_exist_and_reach_nobody_else():
    assert len(ADMIN_ONLY) > 30
    for role in ("anon", "student", "parent", "viewer", "auditor"):
        assert not ADMIN_ONLY & {a["id"] for a in H.for_role(CAPS[role])}, role
    assert ADMIN_ONLY <= {a["id"] for a in H.for_role(CAPS["admin"])}


@pytest.mark.parametrize("role", ["student", "parent", "viewer", "auditor"])
def test_help_page_and_search_never_show_admin_only_help(clients, role):
    c = clients[role]
    assert not ids_on(text(c.get("/help"))) & ADMIN_ONLY
    for q in ("backup", "offsite", "firewall", "Telegram bot", "uninstall", "password", "senders"):
        assert not ids_on(text(c.get("/help?q=" + q))) & ADMIN_ONLY, q


def test_viewers_and_auditors_get_their_own_help(clients):
    v = ids_on(text(clients["viewer"].get("/help")))
    assert {"getting-started-viewer", "week-summary", "review-page", "notification-locks", "codes"} <= v
    assert not {"settest", "timetable-parent", "surprise", "question-edit", "evaluate-work"} & v                 # parent actions they can't take
    a = ids_on(text(clients["auditor"].get("/help")))
    assert {"getting-started-auditor", "security-feed", "admin-audit", "under-attack", "error-log"} <= a
    assert not {"admin-senders", "cloudflare-tunnel", "uninstall", "admin-offsite", "error-review"} & a
    assert ids_on(text(clients["admin"].get("/help"))) >= ADMIN_ONLY | {"getting-started-viewer", "getting-started-auditor"}


def test_help_for_this_page_points_only_to_help_the_reader_can_see(clients):
    h = text(clients["auditor"].get("/admin/errors"))                                   # an auditor may read the error log
    link = re.search(r'<a class="pagehelp" href="([^"]+)"', h).group(1)
    assert "#error-review" not in link                                                   # the admin-only article about resolving errors
    assert "#security-feed" in re.search(r'<a class="pagehelp" href="([^"]+)"', text(clients["auditor"].get("/admin/security/feed"))).group(1)
    assert "#error-review" in re.search(r'<a class="pagehelp" href="([^"]+)"', text(clients["admin"].get("/admin/errors"))).group(1)


def test_ask_claude_only_reads_the_askers_own_help(portal, clients, monkeypatch):
    seen = []
    monkeypatch.setattr(evaluator, "call_claude", lambda key, model, system, question, **k: seen.append(system) or "Answer.")
    for k, v in {"help_claude": "1", "claude_key": "sk-ant-test-key-0000000000", "claude_shared_fallback": "1"}.items(): db.set_setting(portal.con, k, v, portal.db_path)
    portal.con.commit()
    for role in ("student", "viewer", "auditor"):
        c = clients[role]
        r = c.post("/help/ask", {"csrf": csrf_of(c, "/help"), "question": "How do I set up backups?"})
        assert r.get_json()["ok"], (role, r.get_json())
        titles = set(re.findall(r"^## (.+)$", seen[-1], re.M))
        assert titles and not titles & {a["title"] for a in H.A if a["id"] in ADMIN_ONLY}, role


def test_signed_out_help_page(portal):
    for c in (portal.client(), R.Client(portal.app, R.PUBLIC)):
        h = text(c.get("/help/signing-in"))
        assert "Help with signing in" in h and "Forgotten password" in h and "When you can't sign in from outside the home" in h
        assert ids_on(h) == {a["id"] for a in H.for_role(set())} and not ids_on(h) & ADMIN_ONLY
        assert "forgot" in ids_on(text(c.get("/help/signing-in?q=forgot"))) or "forgot-password" in ids_on(text(c.get("/help/signing-in?q=forgot")))
    assert "/help/signing-in" in text(portal.client().get("/login"))
    assert portal.client().get("/help", follow=False).status_code == 302                  # the full help still needs signing in


US = re.compile(r"\b(colou?rs?(?<!colour)(?<!colours)|favorites?|behaviors?|organiz\w*|recogniz\w*|analyz\w*|realiz\w*|summariz\w*|customiz\w*|prioritiz\w*|"
                r"apologiz\w*|minimiz\w*|maximiz\w*|optimiz\w*|authoriz\w*|synchroniz\w*|initializ\w*|categoriz\w*|memoriz\w*|center(?:ed|s)?|cancel(?:ed|ing)|"
                r"label(?:ed|ing)|travel(?:ed|ing)|gray|catalog|enroll(?:ed|ment)?|fulfill|judgment|defense|practic(?:ing|ed)|math|toward|model(?:ed|ing)|theater)\b", re.I)
PROPER = {"Claude", "Telegram", "Excel", "Google", "Microsoft", "OneDrive", "Box", "SFTP", "FTP", "NAS", "HTTPS", "ID", "IDs", "Windows", "Cloudflare", "Tunnel",
          "Textbelt", "Authy", "DuckDNS", "SMS", "QR", "Gmail", "SMB", "Let's", "Encrypt", "Drive", "Edge", "Chrome", "Firefox", "Safari", "Mac", "Android", "iPhone",
          "iPad", "Fix", "Student", "Desk", "I"}


def test_help_uses_uk_spelling():
    bad = [(a["id"], m.group(0)) for a in H.A for f in ("title", "summary", "body") for m in US.finditer(a[f])]
    assert not bad, bad


def test_help_titles_are_in_sentence_case():
    bad = []
    for a in H.A:
        t = re.sub(r"'[^']*'|\"[^\"]*\"", "", a["title"])                                 # a quoted label keeps its own capitals
        assert a["title"][:1].isupper() or a["title"][:1].isdigit(), a["title"]
        words = re.findall(r"[A-Za-z][\w'’-]*", t)[1:]
        bad += [(a["id"], w) for w in words if w[0].isupper() and w not in PROPER and not w.isupper()]
    assert not bad, bad


def test_every_section_lists_only_articles_that_exist():
    have = {a["id"] for a in H.A}
    for name, ids in H.SECTIONS:
        assert set(ids) <= have, (name, set(ids) - have)
    assert all(H.section_of(a["id"]) != "More help" for a in H.A if a["id"] in {"notifications-channels", "admin-senders", "notification-locks", "blocked-from-internet"})
