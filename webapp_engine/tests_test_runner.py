"""The test runner: the classes that start processes run apart from Django's parallel pool."""

import unittest

from django.test import SimpleTestCase, tag

from webapp_engine.test_runner import STARTS_PROCESSES, ParallelThenHere, PulpitTestRunner, starts_processes


def _suite(case: type) -> unittest.TestSuite:
    return unittest.defaultTestLoader.loadTestsFromTestCase(case)


class TestRunnerTests(SimpleTestCase):
    def test_a_tagged_class_or_method_starts_processes(self) -> None:
        from network.tests_workers import BehindTests, RealWorkersTests

        self.assertTrue(starts_processes(_suite(RealWorkersTests)))
        self.assertFalse(starts_processes(_suite(BehindTests)))

        class OneMethod(unittest.TestCase):
            @tag(STARTS_PROCESSES)
            def test_spawns(self) -> None:
                pass

            def test_does_not(self) -> None:
                pass

        self.assertTrue(starts_processes(_suite(OneMethod)))

    def test_the_classes_set_apart_are_set_up_and_torn_down_once_each(self) -> None:
        calls: list[str] = []

        def case(name: str) -> type:
            @tag(STARTS_PROCESSES)
            class Case(unittest.TestCase):
                @classmethod
                def setUpClass(cls) -> None:
                    calls.append(f"set up {name}")

                @classmethod
                def tearDownClass(cls) -> None:
                    calls.append(f"tear down {name}")

                def test_one(self) -> None:
                    pass

                def test_two(self) -> None:
                    pass

            return Case

        suite = ParallelThenHere([_suite(case("A")), _suite(case("B"))], processes=2)
        suite.set_apart()
        self.assertEqual((len(suite.subsuites), len(suite.here)), (0, 2))
        self.assertEqual(len(list(suite)), 2)
        result = suite.run(unittest.TestResult())
        self.assertEqual((result.testsRun, result.errors, result.failures), (4, [], []))
        self.assertEqual(calls, ["set up A", "tear down A", "set up B", "tear down B"])

    def test_a_parallel_run_runs_the_workers_tests_here(self) -> None:
        suite = PulpitTestRunner(parallel=2, verbosity=0).build_suite(["network.tests_workers"])
        self.assertIsInstance(suite, ParallelThenHere)
        here = {type(test).__name__ for subsuite in suite.here for test in subsuite}
        self.assertEqual(here, {"RealWorkersTests"})
        self.assertTrue(suite.subsuites)
