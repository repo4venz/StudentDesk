"""Phase 6: tests for the gaps the mutation run on security.py showed (mutmut run of 17 Dec 2026, test-results/p6/mutmut/triage.md):
2-step codes checked against the RFC 6238 test values, the time window they are accepted in, the secret's length, the setup link,
recovery codes, address ranges, automatic blocks that expire or wait for an admin, and the rate limiter's exact edges."""
import base64
import datetime
import hashlib
import json
import re

import pytest

from studyportal import security, timekeeper
import tests.run_all as R

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()          # the RFC 6238 SHA-1 test key, as an authenticator app gets it
STEP0 = 1_700_000_010                                                   # a step boundary (a multiple of 30)


# ------------------------------------------------------------------------------------------------ 2-step codes (TOTP)
@pytest.mark.parametrize("t, eight", [(59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"), (1234567890, "89005924"),
                                      (2000000000, "69279037"), (20000000000, "65353130")])
def test_codes_match_the_rfc_6238_test_values(t, eight):
    assert security.totp_code(RFC_SECRET, t, digits=8) == eight
    assert security.totp_code(RFC_SECRET, t) == eight[-6:]                # six digits by default, leading zeros kept


def test_codes_change_every_30_seconds_by_default():
    assert security.totp_code(RFC_SECRET, STEP0) == security.totp_code(RFC_SECRET, STEP0 + 29.9)
    assert security.totp_code(RFC_SECRET, STEP0) != security.totp_code(RFC_SECRET, STEP0 + 30)
    assert security.totp_code(RFC_SECRET, STEP0 - 0.1) == security.totp_code(RFC_SECRET, STEP0 - 30)
    assert security.totp_code(RFC_SECRET, 59, step=60) == security.totp_code(RFC_SECRET, 1)


def test_a_secret_typed_in_lower_case_or_without_padding_still_works():
    short = base64.b32encode(b"0123456789").decode().rstrip("=")         # 16 characters: no padding needed
    odd = base64.b32encode(b"abcdefg").decode()                          # needs padding back
    assert security.totp_code(RFC_SECRET.lower(), 59, digits=8) == "94287082"
    assert security.totp_code(odd.rstrip("="), 59) == security.totp_code(odd, 59)
    assert security.totp_code(short, 59) == security.totp_code(short + "", 59)


def test_without_a_time_the_code_is_for_now(monkeypatch):
    monkeypatch.setattr(security.time, "time", lambda: 1111111109.5)
    assert security.totp_code(RFC_SECRET) == "081804"


def at(monkeypatch, t): monkeypatch.setattr(security.time, "time", lambda: t)


def test_a_code_is_accepted_one_step_either_side_and_no_further(monkeypatch):
    s = security.totp_secret()
    for now in (STEP0 + 0.5, STEP0 + 15, STEP0 + 29.5):                  # the start, middle and end of a step
        at(monkeypatch, now)
        code = lambda k: security.totp_code(s, now + k * 30)
        assert security.totp_verify(s, code(0)) and security.totp_verify(s, code(-1)) and security.totp_verify(s, code(1)), now
        assert not security.totp_verify(s, code(-2)) and not security.totp_verify(s, code(2)), now
    at(monkeypatch, STEP0 + 0.5)
    assert security.totp_verify(s, security.totp_code(s, STEP0 - 60), window=2)
    assert not security.totp_verify(s, security.totp_code(s, STEP0 - 60), window=1)


def test_spaces_in_a_typed_code_are_ignored_but_anything_else_is_refused(monkeypatch):
    s = security.totp_secret(); at(monkeypatch, STEP0 + 15); c = security.totp_code(s, STEP0 + 15)
    assert security.totp_verify(s, f"{c[:3]} {c[3:]}") and security.totp_verify(s, f" {c}\t") and security.totp_verify(s, f"{c[:3]}\n{c[3:]}")
    for bad in (None, "", c[:5], c + "0", "abcdef", f"{c[:3]}-{c[3:]}"):
        assert security.totp_verify(s, bad) is False, bad


@pytest.mark.xfail(strict=True, reason="SD-042 (open for 38.0): a 2-step code typed with other digits (full-width, Arabic-Indic) makes "
                                        "totp_verify raise TypeError in hmac.compare_digest, so the 2-step page answers 500")
def test_a_2_step_code_typed_with_other_digits_is_just_a_wrong_code_not_an_error(portal):
    p = portal; secret = security.totp_secret()
    p.con.execute("UPDATE users SET totp_enabled = 1, totp_secret = ? WHERE username = 'parent'", (secret,)); p.con.commit()
    c = R.Client(p.app, ip="203.0.113.9")                                    # from the internet: 2-step is always asked
    c.login("parent", R.PW_PARENT)
    for code in ("\uff11\uff12\uff13\uff14\uff15\uff16", "\u0661\u0662\u0663\u0664\u0665\u0666"):     # １２３４５６ and ١٢٣٤٥٦
        r = c.post("/login/2fa", {"csrf": c.csrf("/login/2fa"), "code": code}, follow=False)
        assert r.status_code != 500, (code, r.status_code)
        assert security.totp_verify(secret, code) is False


def test_a_new_secret_is_20_random_bytes_in_base32_without_padding():
    a, b = security.totp_secret(), security.totp_secret()
    assert len(a) == 32 and re.fullmatch(r"[A-Z2-7]{32}", a) and a != b
    assert len(base64.b32decode(a)) == 20


def test_the_setup_link_for_an_authenticator_app():
    assert security.otpauth_uri("ABCDEF", "lt parent@x") == \
        "otpauth://totp/Student%20Desk:lt%20parent%40x?secret=ABCDEF&issuer=Student%20Desk&digits=6&period=30"
    assert security.otpauth_uri("ABCDEF", "gran", issuer="Home Desk") == \
        "otpauth://totp/Home%20Desk:gran?secret=ABCDEF&issuer=Home%20Desk&digits=6&period=30"


# ------------------------------------------------------------------------------------------------ recovery codes
def test_recovery_codes_are_eight_unique_codes_stored_only_as_hashes():
    codes, stored = security.new_recovery_codes()
    assert len(codes) == 8 and len(set(codes)) == 8
    assert all(re.fullmatch(r"[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}", c) for c in codes)
    assert json.loads(stored) == [hashlib.sha256(c.encode()).hexdigest() for c in codes]
    assert not any(c in stored for c in codes)
    assert len(security.new_recovery_codes(3)[0]) == 3 and len(json.loads(security.new_recovery_codes(3)[1])) == 3


def test_a_recovery_code_works_once_however_it_is_typed():
    codes, stored = security.new_recovery_codes()
    ok, left = security.use_recovery_code(stored, f"  {codes[2].upper()} ")
    assert ok is True and json.loads(left) == [h for i, h in enumerate(json.loads(stored)) if i != 2]
    assert security.use_recovery_code(left, codes[2]) == (False, left)                  # used up
    ok, left2 = security.use_recovery_code(left, codes[0])
    assert ok and len(json.loads(left2)) == 6


def test_a_wrong_or_missing_recovery_code_changes_nothing():
    codes, stored = security.new_recovery_codes()
    assert security.use_recovery_code(stored, "0000-0000-0000") == (False, stored)
    assert security.use_recovery_code(stored, None) == (False, stored)
    assert security.use_recovery_code(stored, "") == (False, stored)
    assert security.use_recovery_code(None, codes[0]) == (False, None)
    assert security.use_recovery_code("", codes[0]) == (False, "")


# ------------------------------------------------------------------------------------------------ address ranges
def test_ranges_written_with_host_bits_still_match():
    assert security.in_cidrs("192.168.4.7", ["192.168.4.20/24"])                     # what people type for "my home network"
    assert security.valid_cidr("192.168.4.20/24") and security.valid_cidr(" 10.0.0.0/8 ") and security.valid_cidr("2001:db8::1/64")


def test_a_bad_range_is_skipped_not_the_end_of_the_list():
    assert security.in_cidrs("10.1.2.3", ["not a range", "10.0.0.0/8"])
    assert not security.in_cidrs("10.1.2.3", ["not a range", "192.168.0.0/16"])


def test_something_that_is_not_an_address_never_matches():
    for ip in ("", None, "not-an-ip", "999.1.1.1"):
        assert security.in_cidrs(ip, ["0.0.0.0/0", "::/0"]) is False, ip


def test_valid_cidr_says_no_to_nonsense():
    for bad in ("", "nonsense", "10.0.0.0/33", "10.0.0", "192.168.4.0/24, 10.0.0.0/8"):
        assert security.valid_cidr(bad) is False, bad
    assert security.valid_cidr("203.0.113.7") is True


# ------------------------------------------------------------------------------------------------ automatic blocks
def rule_of(p, ip): return p.one("SELECT expires_at, until_admin, source, action, note FROM ip_rules WHERE cidr = ?", (ip,))


def test_an_automatic_block_expires_after_its_minutes_by_default(portal):
    before = timekeeper.now()
    assert security.ban(portal.con, "203.0.113.61", 45, "5 wrong passwords") is True
    expires, until_admin, source, action, note = rule_of(portal, "203.0.113.61")
    assert (until_admin, source, action, note) == (0, "auto", "block", "5 wrong passwords")
    when = datetime.datetime.fromisoformat(expires)
    assert before + datetime.timedelta(minutes=45) - datetime.timedelta(seconds=5) <= when <= timekeeper.now() + datetime.timedelta(minutes=45)


def test_a_block_until_an_admin_removes_it_never_expires(portal):
    assert security.ban(portal.con, "203.0.113.62", 45, "trap", until_admin=True) is True
    assert tuple(rule_of(portal, "203.0.113.62")[:2]) == (None, 1)


# ------------------------------------------------------------------------------------------------ the rate limiter's edges
def test_the_limit_th_request_is_allowed_and_the_next_one_is_not(monkeypatch):
    at(monkeypatch, 1000.0); rl = security.RateLimiter()
    assert [rl.hit("a", 3) for _ in range(4)] == [(True, 1), (True, 2), (True, 3), (False, 4)]
    assert rl.hit("b", 3) == (True, 1)                                                # each address counts on its own


def test_a_request_drops_out_exactly_one_window_later(monkeypatch):
    rl = security.RateLimiter()
    at(monkeypatch, 1000.0); rl.hit("a", 5)
    at(monkeypatch, 1060.0); assert rl.hit("a", 5) == (True, 2)                      # exactly 60 s later it still counts
    at(monkeypatch, 1060.5); assert rl.hit("a", 5) == (True, 2)                      # the first one has dropped out, the second hasn't
    at(monkeypatch, 1121.0); assert rl.hit("a", 5) == (True, 1)
    at(monkeypatch, 1121.0); assert rl.hit("a", 5, window=120) == (True, 2)
