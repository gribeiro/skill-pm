"""scripts/run_tests.py runs the same tests in --serial and parallel mode
(every tests/test*.py), and the QA squad's tests/qa suites only with --qa
(CHECK_QA=1 in scripts/check.sh). Bug qa-bug-serial-tests-run-qa-suite."""

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

spec = importlib.util.spec_from_file_location(
    "run_tests_under_test", ROOT / "scripts" / "run_tests.py")
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)

TOP = sorted(p.stem for p in TESTS.glob("test*.py"))
QA = sorted(f"tests.qa.{p.stem}" for p in (TESTS / "qa").glob("test*.py"))


def is_qa(name):
    return name.startswith(("qa.", "tests.qa."))


class ModuleSetTest(unittest.TestCase):
    def test_default_set_is_the_top_level_glob(self):
        self.assertEqual(sorted(rt.test_modules()), TOP)
        self.assertFalse([m for m in rt.test_modules() if is_qa(m)])

    def test_qa_adds_the_qa_suites(self):
        self.assertTrue(QA, "tests/qa has test modules")
        self.assertEqual(sorted(rt.test_modules(qa=True)), sorted(TOP + QA))

    def test_serial_suite_has_no_qa_tests(self):
        # The bug's repro: what the --serial child loads.
        rt.setup_path()
        suite = unittest.TestLoader().loadTestsFromNames(rt.test_modules())
        ids = [t.id() for t in rt.iter_tests(suite)]
        self.assertGreater(len(ids), 100)
        self.assertEqual([i for i in ids if is_qa(i)], [])


class ModeTest(unittest.TestCase):
    """Which names main() hands its child processes in each mode."""

    def names_run(self, *argv):
        seen = []

        def fake_run_unit(names, verbosity, base_tmp, label, live=False,
                          machine=None):
            seen.extend(names)
            return label, {"run": 1, "failures": [], "errors": [],
                           "unexpected": [], "skipped": 0, "times": {},
                           "seconds": 0, "wall": 0}, ""

        with mock.patch.object(rt, "run_unit", fake_run_unit), \
                mock.patch.object(rt, "report", lambda *a, **k: 0):
            rt.main(list(argv))
        return seen

    @staticmethod
    def ids(names):
        rt.setup_path()
        suite = unittest.TestLoader().loadTestsFromNames(names)
        return sorted(t.id() for t in rt.iter_tests(suite))

    def test_serial_and_parallel_run_the_same_tests(self):
        serial = self.ids(self.names_run("--serial"))
        parallel = self.ids(self.names_run("--jobs", "2"))
        self.assertEqual(self.names_run("--serial"), rt.test_modules())
        self.assertGreater(len(serial), 100)
        self.assertEqual(parallel, serial)
        self.assertEqual([i for i in serial if is_qa(i)], [])

    def test_qa_switch_in_both_modes(self):
        serial = self.ids(self.names_run("--serial", "--qa"))
        parallel = self.ids(self.names_run("--jobs", "2", "--qa"))
        self.assertEqual(self.names_run("--serial", "--qa"),
                         rt.test_modules(qa=True))
        self.assertEqual(parallel, serial)
        qa = {".".join(i.split(".")[:3]) for i in serial if is_qa(i)}
        self.assertEqual(qa, set(QA))

    def test_check_script_passes_check_qa_through(self):
        text = (ROOT / "scripts" / "check.sh").read_text()
        self.assertIn('if [[ "${CHECK_QA:-0}" == "1" ]]; then args+=(--qa); fi',
                      text)


if __name__ == "__main__":
    unittest.main()
