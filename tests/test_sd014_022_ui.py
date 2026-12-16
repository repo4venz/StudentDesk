"""Phase 5 findings fixed in the pages themselves (the browser checks are in test_sd014_022_browser.py).
SD-015: dates on pages were shown as 2026-12-19 instead of the UK form 37.0 promises (work list, the student's 'Start ... (due ...)'
reminders, score chart dates, Admin > Health, the 'was changed: now due ...' notice).
SD-019: the read-aloud buttons and the rows on Time spent had names that don't contain their visible words.
SD-021: chart links sat inside an SVG marked as an image (hidden from screen readers) and had no name.
SD-021a: a subject bar's link name didn't contain the words read inside the link (its tooltips, and the name and percentage
run together), and a long subject name was cut short."""
import datetime
import re
from html.parser import HTMLParser

from studyportal import charts, mailer, backup, timekeeper

ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
UK = re.compile(r"\b\d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4}\b")


class Visible(HTMLParser):
    """The words a person sees (tooltips included), leaving out code, IDs, form values and machine-readable dates."""
    SKIP = {"script", "style", "textarea", "code", "pre", "option"}
    VOID = {"input", "br", "img", "meta", "link", "hr", "source", "col", "wbr", "rect", "path", "circle", "line", "polyline"}
    def __init__(self):
        super().__init__(); self.skips = []; self.words = []
    def handle_starttag(self, tag, attrs):
        if tag in self.VOID: return
        a = dict(attrs); cls = (a.get("class") or "").split()
        self.skips.append(tag in self.SKIP or "ids" in cls or "data-iso" in a or bool(self.skips and self.skips[-1]))
    def handle_startendtag(self, tag, attrs): pass
    def handle_endtag(self, tag):
        if tag not in self.VOID and self.skips: self.skips.pop()
    def handle_data(self, data):
        if not (self.skips and self.skips[-1]) and data.strip(): self.words.append(data.strip())


def visible(html):
    v = Visible(); v.feed(html); return " | ".join(v.words)


def c_text(c, r): return c.text(r)


def iso_dates(c, path):
    r = c.get(path); assert r.status_code == 200, (path, r.status_code)
    text = visible(c.text(r))
    return [text[max(0, m.start() - 40):m.end() + 5] for m in ISO.finditer(text)]


def test_sd015_the_students_pages_show_uk_dates(clients, portal):
    s = clients["student"]
    soon = (timekeeper.today() + datetime.timedelta(days=9)).isoformat()                   # due later than 2 days: listed as 'Start ... (due ...)'
    portal.con.execute("UPDATE assignments SET due_date = ? WHERE student_id = ?", (soon, portal.ids["student"])); portal.con.commit()
    for path in ("/student", "/notifications", "/work", "/student/progress"):
        assert not iso_dates(s, path), (path, iso_dates(s, path))
    assert UK.search(visible(s.text(s.get("/student")))), "the desk shows the due dates the UK way"


def test_sd015_the_work_list_shows_uk_dates_to_a_parent_and_a_relative(clients):
    for who in ("parent", "viewer"):
        c = clients[who]
        assert not iso_dates(c, "/work"), (who, iso_dates(c, "/work"))
        assert UK.search(visible(c.text(c.get("/work")))), who


def test_sd015_admin_health_shows_when_email_was_last_sent_the_uk_way(clients, monkeypatch):
    monkeypatch.setattr(mailer, "configured", lambda s: True)
    monkeypatch.setitem(mailer.STATUS, "ok_at", "2026-12-16 01:12:44")
    monkeypatch.setitem(mailer.STATUS, "fail_at", "")                    # no email has failed since (other tests in the same run may have left one)
    when = (timekeeper.now() - datetime.timedelta(days=1)).isoformat(sep=" ", timespec="seconds")
    monkeypatch.setattr(backup, "restore_status", lambda d: {"ok": True, "when": when, "text": "Restored and checked"})
    a = clients["admin"]
    page = visible(a.text(a.get("/admin/health")))
    assert "last sent 16 Dec 2026, 01:12" in page, page[:2000]
    assert not iso_dates(a, "/admin/health"), iso_dates(a, "/admin/health")


def test_sd015_the_changed_work_notice_gives_the_new_date_the_uk_way(clients, portal):
    p = clients["parent"]; asg = portal.ids["assignment"]
    due = (timekeeper.today() + datetime.timedelta(days=5))
    r = p.post(f"/parent/assignments/{asg}", {"csrf": p.csrf(f"/parent/assignments/{asg}"), "due": due.isoformat(), "mode": "practice"})
    assert r.status_code == 200 and "Saved." in c_text(p, r), r.status_code                 # the client follows the redirect
    text = portal.one("SELECT text FROM notifications ORDER BY id DESC LIMIT 1")[0]
    assert f"now due {due.day} {due:%b %Y}" in text and not ISO.search(text), text


def test_sd019_read_aloud_buttons_are_named_by_their_visible_words(clients, portal):
    s = clients["student"]
    for path in (f"/attempt/{portal.ids['evaluated']}/summary", f"/attempt/{portal.ids['in_progress']}", "/student/flashcards"):
        page = s.text(s.get(path))
        labels = re.findall(r'class="readaloud"[^>]*aria-label="([^"]*)"', page)
        assert labels, path
        assert all(l.startswith("Read aloud") for l in labels), (path, labels[:3])


def test_sd019_time_spent_rows_are_named_by_their_visible_words(clients):
    page = clients["parent"].text(clients["parent"].get("/parent/time"))
    rows = re.findall(r'<details class="trow"><summary([^>]*)>\s*<span class="tname"><strong>([^<]*)</strong>', page)
    assert len(rows) >= 2
    for attrs, shown in rows:                                         # named by what it shows, or by a name that starts with it
        label = re.search(r'aria-label="([^"]*)"', attrs)
        assert label is None or label.group(1).startswith(shown.strip()), (attrs, shown)


def test_sd021_a_chart_with_links_is_a_named_group_of_named_links():
    svg = charts.pie([("Not started", 3, "#999", "/a"), ("Done", 5, "#0a0", "/b"), ("Empty", 0, "#000", "/c")], "Work this week")
    head = svg[:svg.index(">")]
    assert 'role="group"' in head and 'aria-label="Work this week"' in head and 'role="img"' not in head
    legend = re.findall(r'<a href="([^"]*)" aria-label="([^"]*)">', svg)
    assert ("/a", "Not started (3)") in legend and ("/b", "Done (5)") in legend       # the words the legend shows
    slices = re.findall(r'<a href="[^"]*"[^>]*tabindex="-1"[^>]*aria-hidden="true"', svg)
    assert len(slices) == 2                                          # the slices go to the same pages as the legend rows: mouse only
    bars = charts.bars([("Biology", 72, "3 tests", "/x")], "By subject")
    assert 'role="group"' in bars[:bars.index(">")] and 'aria-label="Biology 72%, 3 tests"' in bars
    plain = charts.pie([("A", 1, "#999", None)], "No links")
    assert 'role="img"' in plain[:plain.index(">")]                  # a chart without links stays one image


def _words(text):
    """Words as axe compares them (WCAG 2.5.3): lower case, punctuation and anything in brackets dropped."""
    while True:
        t = re.sub(r"\([^()]*\)", "", text)
        if t == text: break
        text = t
    return re.findall(r"\w+", text.lower())


def _inside(word_list, name):
    return any(name[i:i + len(word_list)] == word_list for i in range(len(name) - len(word_list) + 1))


def test_sd021a_the_words_inside_each_bar_link_are_in_its_name_in_order():
    long_name, one_word = "English Language and Literature Studies", "Supercalifragilisticexpialidocious"
    svg = charts.bars([("Biology", 72, "3 tests", "/s/1"), ("Chemistry", 45, "", "/s/2"), (long_name, 58, "1 test", "/s/3"),
                       (one_word, 40, "", "/s/4")], "My subjects")
    links = re.findall(r'<a href="([^"]*)" aria-label="([^"]*)">(.*?)</a>', svg)
    assert len(links) == 4
    for href, name, inner in links:
        text = " ".join(t for t in re.findall(r">([^<]*)<", ">" + inner + "<") if t.strip())   # every text node, tooltips included, as axe reads it
        assert _inside(_words(text), _words(name)), (href, name, text)
        assert "<title>" not in inner, href                                   # a tooltip inside the link would be read as its words
    assert [n for _, n, _ in links] == ["Biology 72%, 3 tests", "Chemistry 45%", f"{long_name} 58%, 1 test", f"{one_word} 40%"]
    shown = [re.search(r'class="lg"[^>]*>([^<]*)<', inner).group(1).strip() for _, _, inner in links]
    assert shown == ["Biology", "Chemistry", long_name, one_word]           # whole names, never cut
    assert "<title>Biology: 72% 3 tests</title>" in svg and "<title>English Language and Literature Studies: 58% 1 test</title>" in svg  # the mouse tooltip stays
