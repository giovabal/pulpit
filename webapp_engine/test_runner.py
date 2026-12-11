"""The runner of ``manage.py test`` (``settings.TEST_RUNNER``).

Django's parallel runner (``--parallel``) runs the test classes in the processes of a ``multiprocessing.Pool``.
Those are daemonic, and a daemonic process cannot start processes of its own, so the tests of the worker
processes (``network.workers``, the calibration's) cannot run there: they fail, and a test that ends its worker
on purpose leaves the pool waiting for that class for ever. A test class that starts processes carries the tag
:data:`STARTS_PROCESSES` (``@tag(STARTS_PROCESSES)``); under ``--parallel`` it runs in the main process once the
pool is done, on the main test database, one class after the other. Without ``--parallel`` nothing changes.
"""

import itertools
import unittest
from collections.abc import Iterator

from django.test.runner import DiscoverRunner, ParallelTestSuite
from django.test.utils import iter_test_cases

STARTS_PROCESSES = "starts_processes"


def starts_processes(suite: unittest.TestSuite) -> bool:
    """Whether a test of *suite*, or its class, carries the :data:`STARTS_PROCESSES` tag."""
    for test in iter_test_cases(suite):
        method = getattr(test, getattr(test, "_testMethodName", ""), None)
        if STARTS_PROCESSES in {*getattr(test, "tags", ()), *getattr(method, "tags", ())}:
            return True
    return False


class ParallelThenHere(ParallelTestSuite):
    """Django's parallel suite, less the test classes that start processes: :meth:`set_apart` takes them out of
    the pool's share (``subsuites``) into ``here``, run in this process after the pool."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.here: list[unittest.TestSuite] = []

    def set_apart(self) -> None:
        apart = [starts_processes(suite) for suite in self.subsuites]
        self.here = [suite for suite, here in zip(self.subsuites, apart, strict=True) if here]
        self.subsuites = [suite for suite, here in zip(self.subsuites, apart, strict=True) if not here]

    def run(self, result: unittest.TestResult) -> unittest.TestResult:
        if self.subsuites:
            super().run(result)
        if self.here and not result.shouldStop:
            # One suite, not one run per class: unittest tears a class down when the next one starts, and a run
            # of its own would tear the last class of the run before down a second time.
            unittest.TestSuite(self.here).run(result)
        return result

    def __iter__(self) -> Iterator[unittest.TestSuite]:
        # Every test, those run here included: Django reads the databases the tests use through it.
        return itertools.chain(self.subsuites, self.here)


class PulpitTestRunner(DiscoverRunner):
    parallel_test_suite = ParallelThenHere

    def build_suite(self, *args, **kwargs) -> unittest.TestSuite:
        suite = super().build_suite(*args, **kwargs)
        if isinstance(suite, ParallelThenHere):
            suite.set_apart()
        return suite
