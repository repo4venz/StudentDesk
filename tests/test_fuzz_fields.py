"""Fuzzing (Phase 7) of the field rules every form goes through: lengths and shapes (fieldrules.problems), ports, email addresses,
usernames, times (timetable.parse_time), sign-in code targets (otp.valid_target) and the firewall's addresses (security).
Fixed seed and modest example counts here; FUZZ_LONG=1 for the long exploratory run (tests/fuzz_settings.py)."""
import ipaddress
import re

import pytest
from hypothesis import assume, given, strategies as st
from werkzeug.datastructures import MultiDict

from studyportal import fieldrules, origin, otp, security, timetable
from tests.fuzz_settings import fuzz

TEXT = st.text(st.characters(codec="utf-8"))                         # what a form can carry: any text without lone surrogates
NAMES = st.one_of(st.sampled_from(sorted(fieldrules.LIMITS)), st.sampled_from(fieldrules.SECRETS), st.sampled_from(["q1", "answer", "working2", "pass_x", "zz"]),
                  st.from_regex(r"[a-z_]{1,12}", fullmatch=True))
NON_ASCII_DIGIT = re.compile(r"(?![0-9])\d")
LINE_BREAKS = re.compile(r"[\r\n\x0b\x0c\x1c\x1d\x1e\x85  ]")


@fuzz(400)
@given(fields=st.lists(st.tuples(NAMES, st.one_of(TEXT, st.text(min_size=150, max_size=400), st.from_regex(r"\s*[0-9]{1,6}\s*", fullmatch=True))), max_size=6),
       endpoint=st.sampled_from(["anything", "admin_settings", "account", "login", "setup"]))
def test_field_rules_never_raise_and_refuse_anything_too_long(fields, endpoint):
    form = MultiDict(fields)
    out = fieldrules.problems(form, endpoint)
    assert isinstance(out, list) and all(isinstance(m, str) and m for m in out)
    if endpoint in fieldrules.SKIP_ENDPOINTS: return
    for name, value in fields:
        cap = fieldrules.LIMITS.get(name) or (fieldrules.SECRET_MAX if (name in fieldrules.SECRETS or name.startswith(("pass_", "pass2_"))) else fieldrules.SAFETY_MAX)
        if not fieldrules.FREE.match(name) and len(value) > cap:
            assert out, f"{name} with {len(value)} characters (limit {cap}) was accepted"


@fuzz(400)
@given(name=st.sampled_from(["port", "smtp_port", "public_port"]), value=st.one_of(TEXT, st.integers(-10, 70000).map(str), st.from_regex(r"\s*\d{1,5}\s*", fullmatch=True)))
def test_a_port_is_a_number_from_1_to_65535(name, value):
    """Digits from other scripts are SD-028 (open for 38.0; test_sd028_other_digits_are_not_a_port), so they're left out here."""
    assume(not NON_ASCII_DIGIT.search(value))
    ok = not fieldrules.problems(MultiDict([(name, value)]), "anything")
    v = value.strip()
    assert ok == (len(value) <= 5 and (not v or (fieldrules.whole_number(v) and 1 <= int(v) <= 65535))), (value, ok)


@pytest.mark.xfail(strict=True, reason="SD-028 (open for 38.0): the port rule's \\d also matches digits from other scripts")
@pytest.mark.parametrize("value", ["٥٨٧", "４４３", "8٠80"])
def test_sd028_other_digits_are_not_a_port(value):
    """Found by test_a_port_is_a_number_from_1_to_65535: '٥٨٧' (587 in Arabic-Indic digits) is accepted as a port and saved as typed, so
    the portal address built from the public port reads 'http://host:٥٨٧'. Passes once the rule only takes 0-9 (fieldrules.whole_number)."""
    assert fieldrules.problems(MultiDict([("public_port", value)]), "anything")


@fuzz(400)
@given(name=st.sampled_from(["email", "smtp_from", "parent_email"]), value=st.one_of(TEXT, st.emails().map(str),
       st.builds(lambda a, b, c: f"{a}{b}@{c}", st.emails().map(lambda e: e.split("@")[0]), st.sampled_from(["\r\nBcc: x@y.z", "\n", " ", "%0d%0a", ";", ","]), st.sampled_from(["example.com", "b.co"]))))
def test_an_accepted_email_address_can_never_add_a_mail_header(name, value):
    """No accepted address has a line break of any kind in it, so it can't add a header (Bcc:, To:) to an email the portal sends."""
    if not fieldrules.problems(MultiDict([(name, value)]), "anything") and value.strip():
        assert not LINE_BREAKS.search(value.strip()), repr(value)


@fuzz(300)
@given(local=st.from_regex(r"[a-z0-9._+-]{1,20}", fullmatch=True), domain=st.from_regex(r"[a-z0-9-]{1,15}(\.[a-z]{2,6}){1,2}", fullmatch=True))
def test_an_ordinary_email_address_is_accepted(local, domain):
    assert not fieldrules.problems(MultiDict([("email", f"{local}@{domain}")]), "anything")
    assert otp.valid_target("email", f"{local}@{domain}")


USERNAME = re.compile(r"[a-z0-9._-]{3,30}")                         # the rule every page that makes or renames an account uses


@fuzz(300)
@given(TEXT)
def test_a_username_the_rule_accepts_is_plain_ascii(typed):
    u = typed.strip().lower()
    if USERNAME.fullmatch(u):
        assert u.isascii() and not LINE_BREAKS.search(u) and 3 <= len(u) <= 30


TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]|24:00", re.ASCII)


@fuzz(500)
@given(st.one_of(st.none(), TEXT, st.floats(allow_nan=True, allow_infinity=True), st.integers(-5, 5), st.times(), st.datetimes(),
                 st.from_regex(r"\s*\d{1,2}([:.]\d{2})?\s*(am|pm|AM|PM)?\s*", fullmatch=True)))
def test_a_timetable_time_is_always_hh_mm_or_refused(v):
    got = timetable.parse_time(v)
    assert got is None or TIME.fullmatch(got), (v, got)


@fuzz(200)
@given(h=st.integers(0, 23), m=st.integers(0, 59), style=st.sampled_from(["24", "12", "dot"]))
def test_a_timetable_time_written_any_usual_way_is_read(h, m, style):
    if style == "24": typed = f"{h}:{m:02d}"
    elif style == "dot": typed = f"{h}.{m:02d}"
    else: typed = f"{(h % 12) or 12}:{m:02d} {'PM' if h >= 12 else 'AM'}"
    assert timetable.parse_time(typed) == f"{h:02d}:{m:02d}"


@fuzz(400)
@given(channel=st.sampled_from(["email", "telegram", "ntfy", "sms"]), target=TEXT)
def test_a_sign_in_code_target_never_has_a_line_break(channel, target):
    if otp.valid_target(channel, target):
        assert not LINE_BREAKS.search(target.strip()), repr(target)


@fuzz(500)
@given(st.one_of(TEXT, st.ip_addresses().map(str), st.ip_addresses(v=6).map(lambda a: f"{a}%eth0"), st.from_regex(r"[0-9./:a-f%]{1,40}", fullmatch=True)))
def test_firewall_address_checks_never_raise(text):
    a = security.parse_ip(text)
    assert a is None or isinstance(a, (ipaddress.IPv4Address, ipaddress.IPv6Address))
    assert isinstance(security.is_private(text), bool) and isinstance(security.valid_cidr(text), bool)
    assert isinstance(security.in_cidrs(text, [text, "10.0.0.0/8", "nonsense", ""]), bool)


@fuzz(500)
@given(st.ip_addresses())
def test_only_home_network_addresses_count_as_private(a):
    base = getattr(a, "ipv4_mapped", None) or a                       # an IPv6-mapped IPv4 address counts as the IPv4 address
    # 38.0 (D38-9): home is the laptop itself plus the home range (setting home_cidrs, default 192.168.0.0/16); the other private ranges
    # (10/8, 172.16/12, fc00::/7) and link-local addresses no longer count as home. security.HOME_NETS is the pre-38.0 list, kept for reference.
    want = base.is_loopback or any(base in n for n in origin.home_networks(security.CURRENT) if n.version == base.version)
    assert security.is_private(str(a)) == want
    if want:
        assert base.is_private or base.is_loopback or base.is_link_local, a


@pytest.mark.xfail(strict=True, reason="SD-028 (open for 38.0): the code-target rules' \\d also match digits from other scripts")
@pytest.mark.parametrize("channel, target", [("sms", "+٤٤٧٧٠٠٩٠٠١٢٣"), ("telegram", "١٢٣٤٥٦٧٨")])
def test_sd028_other_digits_are_not_a_phone_number_or_chat(channel, target):
    """A phone number or Telegram chat typed in Arabic-Indic digits is accepted and saved, and then no code can reach it."""
    assert not otp.valid_target(channel, target)
