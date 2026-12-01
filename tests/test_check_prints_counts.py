"""scripts/check.sh prints the test runner's totals line on a green run, so
a passing run can be reported with exact counts (task
check-prints-test-counts). Runs a copy of check.sh in a stub tree whose
steps only print, so it takes a second and never recurses."""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NOISE = "test_x (test_a.X) ... ok\nsome chatter from a test\n"
TOTALS = "Ran 4568 tests in 1347.5s (40 processes, 4 jobs): OK (skipped=404)"
FLAKY_TOTALS = ("Ran 12 tests in 3.0s (2 processes, 4 jobs): OK "
                "(FLAKY=1, passed on retry, see above)")
BAR = "!" * 70
FLAKY_LOG = (NOISE + BAR + "\nFLAKY: 1 test(s) failed in the parallel run "
             "and passed when rerun on their own.\n"
             "FLAKY: test_a.X.test_y :: AssertionError: lost a race\n"
             + BAR + "\n" + "-" * 70 + "\n" + FLAKY_TOTALS + "\n")

RUN_TESTS = """import os, sys
sys.stdout.write(os.environ["STUB_OUT"])
sys.exit(int(os.environ.get("STUB_RC", "0")))
"""
PM = """#!/usr/bin/env python3
import sys
if "--json" in sys.argv:
    print('{"tasks": [{"slug": "a"}]}')
"""


class CheckPrintsTotals(unittest.TestCase):
    def setUp(self):
        self.tree = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tree, True)
        (self.tree / "scripts").mkdir()
        (self.tree / "pmtool").mkdir()
        (self.tree / "bin").mkdir()
        (self.tree / "pmtool" / "__init__.py").write_text("")
        shutil.copy(ROOT / "scripts" / "check.sh",
                    self.tree / "scripts" / "check.sh")
        for name in ("changelog.py", "logo.py", "reference.py"):
            (self.tree / "scripts" / name).write_text("")
        (self.tree / "scripts" / "run_tests.py").write_text(RUN_TESTS)
        pm = self.tree / "bin" / "pm"
        pm.write_text(PM)
        pm.chmod(pm.stat().st_mode | stat.S_IXUSR)

    def check(self, out, rc=0):
        env = dict(os.environ, STUB_OUT=out, STUB_RC=str(rc),
                   TMPDIR=str(self.tree))
        env.pop("PM_CHECK_RUNNING", None)
        return subprocess.run(
            ["bash", str(self.tree / "scripts" / "check.sh")], cwd="/",
            env=env, capture_output=True, text=True, timeout=60)

    def test_green_run_prints_the_totals_line_only(self):
        proc = self.check(NOISE + "-" * 70 + "\n" + TOTALS + "\n")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        i = lines.index("ok  tests")
        self.assertEqual(lines[i + 1], TOTALS)
        self.assertEqual(lines[i + 2], "ok  smoke")
        self.assertNotIn("chatter", proc.stdout)
        self.assertEqual(proc.stdout.count("Ran "), 1)

    def test_flaky_run_prints_the_banner_and_the_totals_once(self):
        proc = self.check(FLAKY_LOG)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = proc.stdout
        self.assertIn("FLAKY: test_a.X.test_y :: AssertionError", out)
        self.assertEqual(out.count(FLAKY_TOTALS), 1)
        lines = out.splitlines()
        self.assertEqual(lines[lines.index(FLAKY_TOTALS) + 1], "ok  smoke")
        self.assertNotIn("chatter", out)

    def test_steps_without_totals_print_nothing_extra(self):
        proc = self.check(NOISE)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(
            proc.stdout.splitlines(),
            ["ok  compile", "ok  changelog", "ok  logo", "ok  reference",
             "ok  tests", "ok  smoke"])

    def test_failing_run_still_prints_the_whole_log(self):
        failed = TOTALS.replace("OK (skipped=404)", "FAILED (failures=1)")
        proc = self.check(NOISE + failed + "\n", rc=1)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAIL tests", proc.stdout)
        self.assertIn("chatter", proc.stdout)
        self.assertIn(failed, proc.stdout)
        self.assertNotIn("ok  smoke", proc.stdout)


if __name__ == "__main__":
    unittest.main()
