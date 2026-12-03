"""scripts/run_tests.py with named modules or classes and --jobs (task
run-tests-jobs-with-named-modules): their classes run in --jobs processes,
planned as a full run plans them (longest first from the times file, the
same leftover checks, retries, output and exit codes), and the times file
is not written. Without --jobs a named run stays one quiet process
writing to the terminal; with --serial too it says in one line that --jobs
is not used.

The real runs use a copy of the runner on a tiny fake tree in a temp
folder (no real suite); each starts the runner, its fork server and at
most three test processes, which end with the runner."""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location(
    "run_tests_named_jobs", ROOT / "scripts" / "run_tests.py")
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)

PROBE = '''import unittest


class Long(unittest.TestCase):
    def test_one(self):
        pass

    def test_two(self):
        pass


class Short(unittest.TestCase):
    def test_one(self):
        pass


class NoTests(unittest.TestCase):
    pass
'''


class NamedUnits(unittest.TestCase):
    """What a named run with --jobs is made of: the units discover_units()
    makes for the whole suite."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.mod = "named_jobs_probe_%d" % os.getpid()
        Path(cls.dir, cls.mod + ".py").write_text(PROBE)
        sys.path.insert(0, cls.dir)

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(cls.dir)
        sys.modules.pop(cls.mod, None)
        shutil.rmtree(cls.dir, True)

    def test_a_module_is_its_classes_as_in_a_full_run(self):
        m = self.mod
        self.assertEqual(rt.named_units([m]), rt._module_units(m))
        self.assertEqual(rt.named_units([m]), [
            (m + ".Long", ["test_one", "test_two"], True),
            (m + ".Short", ["test_one"], True)])

    def test_classes_tests_and_unknown_names(self):
        m = self.mod
        got = rt.named_units([m + ".Short", m + ".Long.test_two", m,
                              "no_such_module_xyz", m + ".Nope",
                              m + ".Long.test_nope"])
        self.assertEqual(got, [
            (m + ".Short", ["test_one"], True),
            (m + ".Long.test_two", [], False),
            (m + ".Long", ["test_one", "test_two"], True),   # Short once
            ("no_such_module_xyz", [], False),   # its child reports it
            (m + ".Nope", [], False),
            (m + ".Long.test_nope", [], False)])

    def run_main(self, *argv, known=None):
        """main(argv) with run_unit faked: [(names, label, live)] and what
        it printed."""
        calls = []

        def fake_run_unit(names, verbosity, base_tmp, label, live=False,
                          machine=None):
            calls.append((list(names), label, live))
            return label, {"run": 1, "failures": [], "errors": [],
                           "unexpected": [], "skipped": 0, "times": {},
                           "seconds": 0, "wall": 0}, ""

        out = io.StringIO()
        with mock.patch.object(rt, "run_unit", fake_run_unit), \
                mock.patch.object(rt, "report", lambda *a, **k: 0), \
                mock.patch.object(rt, "sweep_chrome", lambda: None), \
                mock.patch.object(rt, "load_times",
                                  lambda: dict(known or {})), \
                redirect_stdout(out):
            self.assertEqual(rt.main(list(argv)), 0)
        return calls, out.getvalue()

    def test_without_jobs_one_quiet_process_as_before(self):
        m = self.mod
        names = [m + ".Short", m + ".Long"]
        calls, out = self.run_main(*names)
        self.assertEqual(calls, [(names, " ".join(names), True)])
        self.assertEqual(out, "")

    def test_with_jobs_a_process_per_class_longest_first(self):
        m = self.mod
        known = {m + ".Long.test_one": 1.4, m + ".Long.test_two": 1.4,
                 m + ".Short.test_one": 2.0}
        calls, out = self.run_main(m, "--jobs", "2", known=known)
        self.assertEqual(calls, [([m + ".Long"], m + ".Long", False),
                                 ([m + ".Short"], m + ".Short", False)])
        known[m + ".Short.test_one"] = 4.0
        calls, _ = self.run_main(m, "--jobs", "2", known=known)
        self.assertEqual([c[1] for c in calls], [m + ".Short", m + ".Long"])
        self.assertEqual(out, "")

    def test_serial_wins_and_says_so(self):
        m = self.mod
        calls, out = self.run_main(m, "--serial", "--jobs", "4")
        self.assertEqual(calls, [([m], m, True)])
        self.assertEqual(out, "[run_tests] runs the named tests serially, in "
                              "one process: --serial was given, so --jobs 4 "
                              "is not used\n")

    def test_a_full_run_without_jobs_still_uses_every_core(self):
        seen = []

        def fake_plan(units, known, jobs):
            seen.append(jobs)
            return []
        with mock.patch.object(rt, "plan", fake_plan), \
                mock.patch.object(rt, "discover_units", lambda qa: []):
            self.run_main()
        self.assertEqual(seen, [os.cpu_count() or 1])


DEMO = '''import os, subprocess, sys, time, unittest

REC = os.environ["DEMO_RECORDS"]


def record(name):
    """Note this test process's pid; with DEMO_TOGETHER=N, wait until N
    classes are running at once."""
    with open(os.path.join(REC, name + ".pid"), "w") as f:
        f.write(str(os.getpid()))
    want = int(os.environ.get("DEMO_TOGETHER") or 0)
    end = time.monotonic() + 60
    while len([n for n in os.listdir(REC) if n.endswith(".pid")]) < want:
        if time.monotonic() > end:
            raise AssertionError("the classes did not run side by side")
        time.sleep(0.02)


class A(unittest.TestCase):
    def test_a(self):
        record("A")


class B(unittest.TestCase):
    def test_b(self):
        record("B")


class C(unittest.TestCase):
    def test_c(self):
        record("C")


@unittest.skipUnless(os.environ.get("DEMO_FLIP"), "run by RealNamedRun")
class Flip(unittest.TestCase):
    def test_flip(self):
        first = not os.path.exists(os.path.join(REC, "flipped"))
        open(os.path.join(REC, "flipped"), "a").close()
        self.assertFalse(first, "lost a race")


@unittest.skipUnless(os.environ.get("DEMO_LEAVE"), "run by RealNamedRun")
class Leaves(unittest.TestCase):
    def test_leaves(self):
        # Ends by itself; the runner stops it first.
        p = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(30)",
                              os.environ["TMPDIR"]],
                             stdin=subprocess.DEVNULL)
        with open(os.path.join(REC, "left.pid"), "w") as f:
            f.write(str(p.pid))
'''


class RealNamedRun(unittest.TestCase):
    """A real run of a copy of the runner on a fake module of five
    classes, with a times file that makes each a work item of its own."""

    def setUp(self):
        self.tree = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tree, True)
        for d in ("scripts", "tests", "tmp", "rec"):
            (self.tree / d).mkdir()
        for name in ("run_tests.py", "check_machine.py"):
            shutil.copy(ROOT / "scripts" / name, self.tree / "scripts")
        shutil.copy(ROOT / "tests" / "serve_procs.py", self.tree / "tests")
        (self.tree / "tests" / "test_named_demo.py").write_text(DEMO)
        self.times = self.tree / "tmp" / "claude-pm-test-times.json"
        self.times.write_text(json.dumps(
            {"test_named_demo.%s.test_%s" % (c, c.lower()): 5.0
             for c in "ABC"}
            | {"test_named_demo.Flip.test_flip": 5.0,
               "test_named_demo.Leaves.test_leaves": 5.0}))
        self.rec = self.tree / "rec"

    def run_tests(self, *args, **env):
        full = dict(os.environ, TMPDIR=str(self.tree / "tmp"),
                    DEMO_RECORDS=str(self.rec), **env)
        p = subprocess.run([sys.executable,
                            str(self.tree / "scripts" / "run_tests.py"),
                            "--slowest", "0", "--slowest-classes", "0",
                            *args], cwd=str(self.tree), env=full,
                           capture_output=True, text=True, timeout=240,
                           stdin=subprocess.DEVNULL)
        return p, p.stdout.strip().splitlines()

    def pids(self):
        return {p.stem: int(p.read_text()) for p in self.rec.glob("*.pid")}

    def test_jobs_runs_the_classes_side_by_side(self):
        before = self.times.read_text()
        p, lines = self.run_tests("test_named_demo.A", "test_named_demo.B",
                                  "test_named_demo.C", "--jobs", "3",
                                  DEMO_TOGETHER="3")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertRegex(lines[-1], r"^Ran 3 tests in \d+\.\ds "
                                    r"\(3 processes, 3 jobs\): OK$")
        self.assertEqual(len(set(self.pids().values())), 3, self.pids())
        self.assertEqual(self.times.read_text(), before)   # only read

    def test_a_module_named_with_jobs_is_planned_by_class(self):
        p, lines = self.run_tests("test_named_demo", "--jobs", "2")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertRegex(lines[-1], r"^Ran 5 tests in \d+\.\ds \(5 "
                                    r"processes, 2 jobs\): OK \(skipped=2\)$")
        self.assertEqual(len(set(self.pids().values())), 3)

    def test_without_jobs_one_process_as_before(self):
        p, lines = self.run_tests("test_named_demo.A", "test_named_demo.B",
                                  "test_named_demo.C")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertRegex(lines[-1], r"^Ran 3 tests in \d+\.\ds "
                                    r"\(1 processes, serial\): OK$")
        self.assertEqual(len(set(self.pids().values())), 1)

    def test_a_failed_class_is_retried_on_its_own(self):
        p, lines = self.run_tests("test_named_demo", "--jobs", "3",
                                  "--retry-failed", "1", DEMO_FLIP="1")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        retries = [l for l in lines if l.startswith("retry ")]
        self.assertEqual(retries,
                         ["retry 1/1 test_named_demo.Flip (on its own)"])
        self.assertIn("FLAKY: test_named_demo.Flip.test_flip :: "
                      "AssertionError: True is not false : lost a race",
                      lines)
        self.assertRegex(lines[-1], r"^Ran 5 tests in .* \(5 processes, "
                                    r"3 jobs\): OK \(skipped=1, FLAKY=1, "
                                    r"passed on retry, see above\)$")

    def test_a_leftover_fails_the_class_that_left_it(self):
        p, lines = self.run_tests("test_named_demo", "--jobs", "3",
                                  DEMO_LEAVE="1")
        left = self.pids().get("left")
        if left:
            self.addCleanup(lambda: subprocess.run(
                ["kill", "-9", str(left)], capture_output=True))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("ERROR: test_named_demo.Leaves (left a helper process "
                      "running)  [test_named_demo.Leaves]", lines)
        self.assertIn("pid %d: " % left, p.stdout)
        self.assertRegex(lines[-1], r"^Ran 5 tests in .* \(5 processes, "
                                    r"3 jobs\): FAILED \(errors=1, "
                                    r"skipped=1\)$")


class CheckShKeepsNamedRunsAsBefore(unittest.TestCase):
    def test_check_jobs_is_not_passed_with_names(self):
        text = (ROOT / "scripts" / "check.sh").read_text()
        self.assertIn('if [[ -n "${CHECK_JOBS:-}" && $ONLY_N -eq 0 ]]; then',
                      text)


if __name__ == "__main__":
    unittest.main()
