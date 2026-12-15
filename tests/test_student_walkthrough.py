"""Sits every built-in test as a student (tests/student_walkthrough.py) and fails on anything a student would trip over."""
from tests import student_walkthrough as W


def test_every_builtin_test_can_be_sat_and_makes_sense_on_its_own(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYDESK_DATA", str(tmp_path / "default"))
    done, tests, issues, n = W.run()
    assert len(done) == len(tests) >= 118 and n >= 1129
    assert not issues, issues[:20]
