"""Shared pytest setup for the hidden Ledgerline tests.

The harness puts the solution directory on PYTHONPATH. Each test gets a wall-clock
timeout (SIGALRM, Unix only) so one infinite loop cannot sink a whole category.
"""
import os
import signal

import pytest

DEFAULT_TIMEOUT = float(os.environ.get("LEDGERLINE_TEST_TIMEOUT", "10"))
PERF_TIMEOUT = float(os.environ.get("LEDGERLINE_PERF_TIMEOUT", "60"))


class PerTestTimeout(Exception):
    pass


def pytest_configure(config):
    config.addinivalue_line("markers", "perf: performance test with a longer timeout")


@pytest.fixture(autouse=True)
def _per_test_timeout(request):
    if not hasattr(signal, "SIGALRM"):
        yield
        return
    limit = PERF_TIMEOUT if request.node.get_closest_marker("perf") else DEFAULT_TIMEOUT

    def _handler(signum, frame):
        raise PerTestTimeout(f"test exceeded {limit:.0f}s")

    old = signal.signal(signal.SIGALRM, _handler)
    signal.setitimer(signal.ITIMER_REAL, limit)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
