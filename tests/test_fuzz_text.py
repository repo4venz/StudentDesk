"""Fuzzing (Phase 7) of the portal's text handling: secrets scrubbed from logs (typed passwords and single-use link tokens),
the log search (sql_filter), UK dates on pages (uk_date), the small markdown for question text (md), and test and attempt IDs.
Fixed seed and modest example counts here; FUZZ_LONG=1 for the long exploratory run (tests/fuzz_settings.py)."""
import datetime
import re
import string

import pytest
from hypothesis import assume, given, strategies as st

from studyportal import content, ids, v36
from studyportal.routes_v37 import scrub_link_path, uk_date
from tests.fuzz_settings import fuzz

# what scrub puts in place of a secret: a secret next to one of these is judged with the marker taken out, so "[removed]" + "xyz"
# never counts as the value "ed]xyz"
MARKERS = ("Bearer [removed]", "sk-ant-[removed]", "[removed token]", "[removed hash]", "[removed]", "[link]")
NO_NUL = st.characters(codec="utf-8", exclude_characters="\x00")          # text a request can carry (no lone surrogates), without NUL


def masked(out):
    for m in MARKERS: out = out.replace(m, "\x00")
    return out


# ------------------------------------------------------------------------------------------------ typed passwords never reach a log
@fuzz(400)
@given(before=st.text(), value=st.text(NO_NUL, min_size=4, max_size=40), after=st.text(),
       others=st.lists(st.text(NO_NUL, min_size=4, max_size=20), max_size=3))
def test_scrub_never_leaks_a_typed_password(before, value, after, others):
    out = v36.scrub(before + value + after, [value, *others])
    assert value not in masked(out)


VALUE_CHARS = string.ascii_letters + string.digits + "!$%()*+-./:<>?@[]^_`{|~"


@fuzz(200)
@given(key=st.sampled_from(["password", "new_password", "smtp_password", "passphrase", "client_secret", "api_key", "secret", "temp_password"]),
       sep=st.sampled_from(["=", ": ", "='", '": "', ":"]), value=st.text(VALUE_CHARS, min_size=4, max_size=40), before=st.text(max_size=30))
def test_scrub_removes_a_secret_written_as_key_and_value(key, sep, value, before):
    """A secret written as key=value (a form body, a JSON message, a query string) is removed even when its value wasn't typed in this request.
    This rule reads a value up to the first quote, &, comma, semicolon, } or space, so those characters aren't in the values here: a secret that
    starts with one is left, and one that contains one is cut there (Phase 7 hardening note P7-1). Typed passwords are removed whole by the
    first rule, whatever they contain (test_scrub_never_leaks_a_typed_password)."""
    assume(value not in before and value not in key)
    out = v36.scrub(f"{before} {key}{sep}{value}&next=1")
    assert value not in masked(out)


# ------------------------------------------------------------------------------------------------ single-use link tokens (37.0)
TOKEN = st.text(string.ascii_letters + string.digits + "-_", min_size=8, max_size=64)
LINK_KINDS = st.sampled_from(["activate", "reset", "set-password"])
CONTEXTS = st.sampled_from(["{p}", "GET {p} 200", "http://127.0.0.1:5000{p}", "https://portal.example.org{p}?code=1", "Referer: http://localhost:5000{p}",
                            '{{"path": "{p}", "status": 302}}', "next={p}&x=1"])


@fuzz(400)
@given(kind=LINK_KINDS, token=TOKEN, context=CONTEXTS, before=st.text(max_size=40), after=st.text(max_size=40))
def test_a_link_token_never_reaches_a_log(kind, token, context, before, after):
    assume(token not in before and token not in after)
    text = before + context.format(p=f"/{kind}/{token}") + after
    for scrub in (v36.scrub, scrub_link_path):
        assert token not in masked(scrub(text)), scrub.__name__


@fuzz(300)
@given(st.text())
def test_scrubbing_never_raises_and_keeps_plain_text(text):
    assert isinstance(v36.scrub(text), str) and isinstance(scrub_link_path(text), str)
    if not re.search(r"(?i)password|passwd|pwd|secret|token|key|bearer|eyJ|sk-ant-|scrypt|pep1|/(activate|reset|set-password)/|EwB|M\.C\d|1//0", text):
        assert v36.scrub(text) == text and scrub_link_path(text) == text


# ------------------------------------------------------------------------------------------------ log search: typed text matched literally
FIELD = st.one_of(st.none(), st.integers(), st.text(NO_NUL, max_size=30))


@fuzz(400)
@given(rows=st.lists(st.fixed_dictionaries({"a": st.text(NO_NUL, max_size=30), "b": FIELD}), max_size=8),
       q=st.one_of(st.text(NO_NUL, max_size=30), st.sampled_from(["%", "_", "\\", "%_", "' OR '1'='1", "\") OR 1=1 --", "a%", "\\%", "[a]", "*"])))
def test_log_search_matches_the_typed_text_literally(rows, q):
    """Every row with the text in either field, ignoring case, and no other: %, _, backslashes and quotes match themselves.
    (NUL is left out: SQLite's LIKE stops at a NUL, and a search box can't send one; see the Phase 7 notes.)"""
    got = v36.sql_filter(rows, q, ["a", "b"])
    qq = (q or "").strip()[:200]
    want = rows if not qq else [r for r in rows if any(qq.casefold() in str(v if v is not None else "").casefold() for v in (r["a"], r["b"]))]
    assert got == want


# ------------------------------------------------------------------------------------------------ UK dates on pages (37.0)
@fuzz(300)
@given(value=st.one_of(st.none(), st.text(), st.integers(), st.floats(), st.dates(), st.datetimes(), st.dates().map(str), st.datetimes().map(str)),
       with_time=st.booleans())
def test_uk_date_always_returns_text_and_never_raises(value, with_time):
    assert isinstance(uk_date(value, with_time), str)


@fuzz(300)
@given(d=st.dates(min_value=datetime.date(1000, 1, 1)), t=st.times(), sep=st.sampled_from([" ", "T"]), with_time=st.booleans())
def test_uk_date_shows_a_stored_date_the_uk_way(d, t, sep, with_time):
    stored = f"{d.isoformat()}{sep}{t.isoformat(timespec='seconds')}"
    want = f"{d.day} {d:%b} {d.year}" + (f", {t:%H:%M}" if with_time else "")
    assert uk_date(stored, with_time) == want
    assert uk_date(d.isoformat(), with_time) == f"{d.day} {d:%b} {d.year}"


def iso_start(s):
    try: datetime.date.fromisoformat(s.strip()[:10]); return True
    except ValueError: return False


@fuzz(400)
@given(st.one_of(st.text(), st.from_regex(r"(TST|ATT)-\d{8}-[A-Z0-9]{4}", fullmatch=True), st.from_regex(r"[A-Za-z][\w .()-]{0,30}", fullmatch=True),
                 st.integers().map(str)))
def test_uk_date_leaves_anything_that_isnt_a_date_as_it_is(s):
    """Test IDs, codes, names and numbers are shown as they are (only surrounding spaces go)."""
    assume(not iso_start(s))
    assert uk_date(s) == s.strip() and uk_date(s, True) == s.strip()


# ------------------------------------------------------------------------------------------------ question text: no markup gets through
ALLOWED = re.compile(r'</?strong>|<span class="blank">|</span>|<br>')
DANGER = st.lists(st.sampled_from(list("<>\"'&*_/=\n ") + ["script", "img", "onerror", "javascript:", "alert(1)", "**", "____", "svg", "iframe"]), max_size=30).map("".join)


@fuzz(400)
@given(st.one_of(st.text(), DANGER))
def test_question_markdown_lets_no_markup_through(text):
    out = content.md(text)
    assert "<" not in ALLOWED.sub("", out) and ">" not in ALLOWED.sub("", out)
    plain = ALLOWED.sub("", out).replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#x27;", "'").replace("&amp;", "&")
    assert plain == text.replace("\n", "").replace("**", "") or "**" in text, "md changes more than bold, blanks and line breaks"


# ------------------------------------------------------------------------------------------------ test and attempt IDs
CANON = re.compile(r"(TST|ATT)-[0-9]{8}-[A-Z0-9]{4}", re.ASCII)


NON_ASCII_DIGIT = re.compile(r"(?![0-9])\d")


@fuzz(500)
@given(st.one_of(st.text(), st.from_regex(r"\s*(tst|att|TST|ATT)[-_ ][0-9]{8}[-_ ][a-zA-Z0-9]{4}\s*", fullmatch=True)))
def test_a_typed_id_is_either_refused_or_canonical(text):
    """What normalise accepts is always a canonical ASCII ID (what the database stores), so a lookup can't be steered.
    Digits from other scripts are SD-028 (open for 38.0; test_sd028_other_digits_are_not_an_id), so they're left out here."""
    assume(not NON_ASCII_DIGIT.search(text))
    got = ids.normalise(text)
    assert got is None or CANON.fullmatch(got), got


@fuzz(300)
@given(prefix=st.sampled_from(["TST", "ATT"]), day=st.dates().map(lambda d: d.strftime("%Y%m%d")), tail=st.text(ids.ALPHABET, min_size=4, max_size=4),
       spaces=st.lists(st.sampled_from([" ", "\t", "\n", "  "]), max_size=3), lower=st.booleans(), underscores=st.booleans())
def test_a_real_id_typed_loosely_is_found(prefix, day, tail, spaces, lower, underscores):
    real = f"{prefix}-{day}-{tail}"
    typed = real.lower() if lower else real
    if underscores: typed = typed.replace("-", "_")
    typed = "".join(spaces) + typed + "".join(reversed(spaces))
    assert ids.normalise(typed) == real


@fuzz(300)
@given(test_id=st.one_of(st.none(), st.text()), attempt_id=st.one_of(st.none(), st.text()), subject=st.one_of(st.none(), st.text()), kind=st.one_of(st.none(), st.text()))
def test_an_export_file_name_is_always_safe(test_id, attempt_id, subject, kind):
    name = ids.filename(test_id, attempt_id, subject, kind)
    assert re.fullmatch(r"[A-Z0-9-]+_[A-Z0-9-]+_[a-z0-9-]{1,30}_[A-Z]{3}\.xlsx", name, re.ASCII), name


@pytest.mark.xfail(strict=True, reason="SD-028 (open for 38.0): ids.PATTERN's \\d also matches digits from other scripts")
@pytest.mark.parametrize("typed", ["TST-٢٠٢٦١٢١٦-ABCD", "att-2026121٦-abcd", "TST_0000000٠_0000", "TST-２０２６１２１６-ABCD"])
def test_sd028_other_digits_are_not_an_id(typed):
    """Found by test_a_typed_id_is_either_refused_or_canonical: an ID typed with Arabic-Indic or full-width digits is taken as an ID (and then
    not found) instead of being refused as not an ID. Passes once PATTERN only takes 0-9."""
    assert ids.normalise(typed) is None
