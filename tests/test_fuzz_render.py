"""Fuzzing (Phase 7): question text, shared text, options, tables and answers, as a parent or an import could write them, rendered on the
real pages (the child's test page and the parent's view of an attempt). Nothing written into a question can add a script, an event handler
or a javascript: link to a page. Fixed seed and modest example counts here; FUZZ_LONG=1 for the long exploratory run."""
import json
import re
from html.parser import HTMLParser

from hypothesis import given, strategies as st

from tests.fuzz_settings import fuzz

MARK = "zqx9"                                                        # what every payload runs; it must never reach a tag, an attribute or a script
PIECES = [f"<script>{MARK}()</script>", f"<img src=x onerror={MARK}()>", f'" onmouseover="{MARK}()', f"' onfocus='{MARK}()", f"javascript:{MARK}()",
          f"<svg onload={MARK}()>", f"<a href=javascript:{MARK}()>x</a>", f"</textarea><script>{MARK}()</script>", f"{{{{ {MARK} }}}}", f"{{% {MARK} %}}",
          "**", "____", "|", "#", "\n", "---", "img:", "note:", "words:", "_", "&lt;", "&#60;", "<", ">", '"', "'", "`", " "]
PAYLOAD = st.lists(st.sampled_from(PIECES), min_size=1, max_size=12).map("".join)


def is_script_url(v):
    """A browser runs a link only when its scheme is javascript:. It removes tabs and line breaks anywhere and spaces or control characters
    at the start first, so "  java\tscript:" counts; "/media/javascript:x" is a path on this portal and doesn't."""
    v = re.sub(r"[\t\n\r]", "", v or "").lstrip("".join(map(chr, range(0x21))))
    return v.lower().startswith("javascript:")


class Scan(HTMLParser):
    """Finds the mark anywhere a browser would run it: in a script element, an on* attribute, a javascript: URL, or as a tag of its own."""
    def __init__(self):
        super().__init__(convert_charrefs=True); self.found, self.in_script = [], False

    def handle_starttag(self, tag, attrs):
        if MARK in tag: self.found.append(f"tag {tag}")
        self.in_script = tag == "script"
        for k, v in attrs:
            if MARK in (k or ""): self.found.append(f"attribute name {k}")
            if (k or "").startswith("on") and MARK in (v or ""): self.found.append(f"{tag} {k}={v}")
            if k in ("href", "src", "action", "formaction", "xlink:href") and is_script_url(v) and MARK in v:
                self.found.append(f"{tag} {k}={v}")

    def handle_endtag(self, tag): self.in_script = False

    def handle_data(self, data):
        if self.in_script and MARK in data: self.found.append(f"script: {data[:80]}")


def scripts_in(html):
    s = Scan(); s.feed(html); s.close(); return s.found


@fuzz(60)
@given(text=PAYLOAD, shared=PAYLOAD, options=st.lists(PAYLOAD, min_size=2, max_size=4), table=PAYLOAD, answer=PAYLOAD, mcq=st.booleans())
def test_nothing_in_a_question_runs_on_the_childs_page_or_the_parents(portal, clients, text, shared, options, table, answer, mcq):
    p, tid = portal, portal.ids["in_progress"]
    qid = p.one("SELECT q.id FROM questions q JOIN attempts a ON a.assessment_id = q.assessment_id WHERE a.id = ? ORDER BY q.pos LIMIT 1", (tid,))[0]
    p.con.execute("UPDATE questions SET text = ?, shared = ?, options = ?, qtype = ?, extra = ?, answer = ? WHERE id = ?",
                  (text, shared, json.dumps(options), "MCQ" if mcq else "Table", table, "A" if mcq else answer, qid))
    p.con.execute("INSERT INTO responses(attempt_id, question_id, answer) VALUES (?,?,?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET answer = excluded.answer",
                  (tid, qid, answer))
    p.con.commit()
    for who, path in (("student", f"/attempt/{tid}"), ("parent", f"/parent/attempt/{tid}")):
        r = clients[who].get(path)
        assert r.status_code == 200, (who, path, r.status_code)
        found = scripts_in(r.get_data(as_text=True))
        assert not found, (who, path, found)


def test_the_scan_finds_a_script_wherever_a_browser_would_run_it():
    """The check above can't pass by missing things: each of these unescaped forms is found, and the same text escaped is not."""
    import html as _html
    for raw in (f"<script>{MARK}()</script>", f"<img src=x onerror={MARK}()>", f'<p title="" onmouseover="{MARK}()">', f"<a href=javascript:{MARK}()>x</a>",
                f"<svg onload={MARK}()>"):
        assert scripts_in(f"<div>{raw}</div>"), raw
        assert not scripts_in(f"<div>{_html.escape(raw)}</div>"), raw
    assert scripts_in(f'<a href=" java\tscript:{MARK}()">x</a>') and not scripts_in(f'<img src="/media/javascript:{MARK}()">')     # the scheme, not the text, decides
