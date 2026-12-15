"""The original end-to-end check script (tests/run_all.py, 1124 checks across every role), run as part of pytest."""
import pytest


@pytest.mark.legacy
def test_original_end_to_end_checks_all_pass():
    import tests.run_all as R
    try: R.main(live=False)
    except SystemExit: pass
    failed = [(g, n, d) for g, n, ok, d in R.RESULTS if not ok]
    assert R.RESULTS and not failed, failed[:10]
