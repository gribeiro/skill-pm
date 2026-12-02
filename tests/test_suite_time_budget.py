"""The test suite's time budget (task test-suite-time-budget):
scripts/run_tests.py times each class with its class and module set-up,
prints the suite's wall and CPU time and its slowest classes, schedules by
class time (splitting a long class with set-up when its tests dominate),
runs more jobs than cores on a quiet machine, and checks a unit's
leftovers with one ``ps`` call when it left nothing."""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def _runner():
    spec = importlib.util.spec_from_file_location(
        "run_tests_under_test", ROOT / "scripts" / "run_tests.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rt = _runner()

SLOW_SETUP = '''import time, unittest


class SlowSetUp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        time.sleep(0.6)

    def test_one(self):
        pass

    def test_two(self):
        pass


class Quick(unittest.TestCase):
    def test_quick(self):
        pass
'''


class DefaultJobs(unittest.TestCase):
    def test_quiet_machine_gets_half_as_many_again(self):
        self.assertEqual(rt.default_jobs(10, 0.5), 14)
        self.assertEqual(rt.default_jobs(10, 0.0), 15)
        self.assertEqual(rt.default_jobs(10, 3.0), 12)

    def test_never_fewer_than_the_cores(self):
        for load in (5.0, 10.0, 60.0, 200.0):
            self.assertEqual(rt.default_jobs(10, load), 10, load)
        self.assertEqual(rt.default_jobs(1, 0.0), 1)


class PlanByClassTime(unittest.TestCase):
    def test_a_long_class_with_cheap_setup_is_split(self):
        """Its tests are most of its time: chunks, each paying the set-up
        once, every test in exactly one chunk."""
        methods = ["test_%02d" % i for i in range(20)]
        known = {"m.C.%s" % m: 5.0 for m in methods}
        known[rt.CLASS_PREFIX + "m.C"] = 103.0   # 3 s of set-up
        items = rt.plan([("m.C", methods, False)], known, jobs=10)
        self.assertGreater(len(items), 1)
        names = sorted(n for _, ns, _ in items for n in ns)
        self.assertEqual(names, sorted("m.C." + m for m in methods))
        for label, _, est in items:
            self.assertTrue(label.startswith("m.C["), label)
            self.assertGreater(est, 3.0)

    def test_a_class_that_is_mostly_setup_is_not_split(self):
        methods = ["test_%02d" % i for i in range(20)]
        known = {"m.C.%s" % m: 0.5 for m in methods}
        known[rt.CLASS_PREFIX + "m.C"] = 110.0   # 100 s of set-up
        items = rt.plan([("m.C", methods, False)], known, jobs=10)
        self.assertEqual([(l, n) for l, n, _ in items], [("m.C", ["m.C"])])
        self.assertEqual(items[0][2], 110.0)

    def test_the_class_time_orders_the_plan(self):
        """A class whose set-up makes it the longest starts first, though
        its tests alone are short."""
        known = {"m.A.test_a": 4.0, "m.B.test_b": 0.5,
                 rt.CLASS_PREFIX + "m.B": 30.0}
        items = rt.plan([("m.A", ["test_a"], True),
                         ("m.B", ["test_b"], False)], known, jobs=4)
        self.assertEqual([l for l, _, _ in items], ["m.B", "m.A"])


class LeftoverCheckCost(unittest.TestCase):
    def test_one_ps_call_when_a_unit_left_nothing(self):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        procs = rt._serve_procs()
        calls = []
        real = procs._ps

        def counting():
            calls.append(1)
            return real()
        with mock.patch.object(procs, "_ps", counting):
            self.assertEqual(rt.servers_left(work), ([], [], []))
        self.assertEqual(len(calls), 1)

    def test_a_leftover_is_still_found_and_stopped(self):
        work = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, work, True)
        p = subprocess.Popen([sys.executable, "-c",
                              "import time, sys; time.sleep(60)", str(work)],
                             stdin=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        left, stuck, reports = rt.servers_left(work)
        self.assertEqual([pid for pid, _ in left], [p.pid])
        self.assertIsNotNone(p.wait(10))


class SlowestClassesPrinted(unittest.TestCase):
    """A real run in a copy of the runner: the class's time includes its
    setUpClass, and the summary names the slowest classes."""

    def test_class_time_includes_setup_and_is_printed(self):
        tree = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tree, True)
        (tree / "scripts").mkdir()
        (tree / "tests").mkdir()
        shutil.copy(ROOT / "scripts" / "run_tests.py", tree / "scripts")
        shutil.copy(ROOT / "tests" / "serve_procs.py", tree / "tests")
        (tree / "tests" / "test_budget_demo.py").write_text(SLOW_SETUP)
        env = dict(os.environ, TMPDIR=str(tree))
        p = subprocess.run([sys.executable, str(tree / "scripts" /
                                                 "run_tests.py"),
                            "test_budget_demo"], cwd=str(tree), env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        lines = p.stdout.splitlines()
        head = [i for i, l in enumerate(lines)
                if l.startswith("suite wall time ")]
        self.assertEqual(len(head), 1, p.stdout)
        self.assertRegex(lines[head[0]],
                         r"^suite wall time \d+\.\ds, CPU \d+s, 1 jobs; "
                         r"slowest 2 classes \(budget 60s each, reported, "
                         r"not enforced\):$")
        first = lines[head[0] + 1].split()
        self.assertEqual(first[1], "test_budget_demo.SlowSetUp", p.stdout)
        self.assertGreaterEqual(float(first[0].rstrip("s")), 0.6)
        self.assertIn("test_budget_demo.Quick", lines[head[0] + 2])


if __name__ == "__main__":
    unittest.main()
