"""Shared Hypothesis settings for the fuzz tests (tests/test_fuzz_*.py).

In the normal suite every fuzz test runs a modest number of examples from a fixed seed (derandomize), so a run is repeatable
and quick. FUZZ_LONG=1 turns each one into a long exploratory search with a random seed (50 times the examples), for the
one-off long run per target in Phase 7. Nothing is kept between runs (no example database in the repository)."""
import os

from hypothesis import HealthCheck, settings

LONG = os.environ.get("FUZZ_LONG") == "1"


def fuzz(examples):
    return settings(max_examples=examples * 50 if LONG else examples, derandomize=not LONG, deadline=None, database=None,
                    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow, HealthCheck.data_too_large,
                                           HealthCheck.filter_too_much])
