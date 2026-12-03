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

from tests.clock_jump import ClockJump

ROOT = Path(__file__).resolve().parent.parent

NOISE = "test_x (test_a.X) ... ok\nsome chatter from a test\n"
TOTALS = "Ran 4568 tests in 1347.5s (40 processes, 4 jobs): OK (skipped=404)"
FLAKY_TOTALS = ("Ran 12 tests in 3.0s (2 processes, 4 jobs): OK "
                "(FLAKY=1, passed on retry, see above)")
BAR = "!" * 70
SLOWEST_CLASSES = (
    "suite wall time 171.2s, CPU 1210s, 10 jobs; slowest 5 classes (budget "
    "60s each, reported, not enforced):\n"
    "    64.1s  test_real_home_guard.EveryCommandFromACopy  over budget\n"
    "    40.0s  test_update.RefusalTest\n"
    "    30.2s  test_a.B\n"
    "    20.0s  test_a.C\n"
    "    10.5s  test_a.D")
FLAKY_LOG = (NOISE + BAR + "\nFLAKY: 1 test(s) failed in the parallel run "
             "and passed when rerun on their own.\n"
             "FLAKY: test_a.X.test_y :: AssertionError: lost a race\n"
             + BAR + "\n" + "-" * 70 + "\n" + FLAKY_TOTALS + "\n")

RUN_TESTS = """import os, sys, time
from pathlib import Path
from clock_jump import ClockJump
if os.environ.get("STUB_JUMP"):
    ClockJump(os.environ["TMPDIR"]).jump(float(os.environ["STUB_JUMP"]))
Path(os.environ["CHECK_PID_FILE"]).write_text(str(os.getppid()))
if os.environ.get("STUB_PAUSE"):
    time.sleep(20)
sys.stdout.write(os.environ["STUB_OUT"])
sys.exit(int(os.environ.get("STUB_RC", "0")))
"""
PS = """#!/bin/sh
if [ "$1" != "-Aww" ]; then
    exec /bin/ps "$@"
fi
printf 'snapshot\\n' >> "$PS_CALLS"
root="$(cat "$CHECK_PID_FILE")"
printf '%s 1 %s 900.0 01:01 /run/check\\n' "$root" "$root"
printf '%s %s %s 800.0 02:03 /run/test\\n' 100002 "$root" 100002
printf '%s 1 %s 700.0 03:04 /run/reparented\\n' 100003 100002
printf '%s 1 %s 25.5 04:05 /outside/Video Encoder\\n' 100004 100004
"""
CPU_LINE = "  Outside CPU: 25.5%, elapsed 04:05, Video Encoder"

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
        shutil.copy(ROOT / "scripts" / "check_machine.py", self.tree / "scripts")
        ps = self.tree / "bin" / "ps"
        ps.write_text(PS)
        ps.chmod(0o700)
        self.ps_calls = self.tree / "ps-calls"
        for name in ("changelog.py", "logo.py", "reference.py"):
            (self.tree / "scripts" / name).write_text("")
        (self.tree / "scripts" / "run_tests.py").write_text(RUN_TESTS)
        pm = self.tree / "bin" / "pm"
        pm.write_text(PM)
        pm.chmod(pm.stat().st_mode | stat.S_IXUSR)

    def check(self, out, rc=0, **overrides):
        env = dict(os.environ, STUB_OUT=out, STUB_RC=str(rc),
                   TMPDIR=str(self.tree), PS_CALLS=str(self.ps_calls),
                   CHECK_PID_FILE=str(self.tree / "check-pid"))
        env.pop("CHECK_MAX_S", None)
        env.pop("PM_TEST_ONLY", None)
        env.update(overrides)
        env["PATH"] = str(self.tree / "bin") + os.pathsep + env["PATH"]
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (
            str(ROOT / "tests"), env.get("PYTHONPATH"))))
        env = ClockJump(str(self.tree)).env(env)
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
        lines = proc.stdout.splitlines()
        self.assertEqual(
            lines[:-3],
            ["ok  compile", "ok  changelog", "ok  logo", "ok  reference",
             "ok  tests", "ok  smoke"])
        self.assertRegex(lines[-3], r"^check\.sh: all steps passed in \d+ s$")

    def test_green_run_prints_the_wall_time_and_slowest_classes(self):
        """Every run shows the suite's wall time and its 5 slowest classes
        (test-suite-time-budget), after the totals line."""
        block = (SLOWEST_CLASSES + "\n")
        proc = self.check(NOISE + block + "-" * 70 + "\n" + TOTALS + "\n")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        i = lines.index(TOTALS)
        self.assertEqual(lines[i + 1:i + 7], SLOWEST_CLASSES.splitlines())
        self.assertEqual(lines[i + 7], "ok  smoke")
        self.assertEqual(proc.stdout.count("suite wall time"), 1)

    def test_check_end_reports_the_sleep_and_outside_cpu(self):
        proc = self.check(TOTALS + "\n", STUB_JUMP="900")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.splitlines()[-2:],
                         ["Machine sleep (check-end): 900.0s", CPU_LINE])
        self.assertEqual(self.ps_calls.read_text().splitlines(), ["snapshot"])

    def test_check_timeout_reports_the_sleep_and_outside_cpu(self):
        # Trigger Bash's deadline after the stub has jumped the Python
        # clock. A slow compile or startup cannot race the deadline.
        hook = self.tree / "bash-env"
        hook.write_text("""sleep() {
    command sleep "$@"
    if [[ "$1" == 0.5 && "$STEP_NAME" == tests && -s "$CHECK_PID_FILE" ]]; then
        SECONDS=$MAX_S
    fi
}
""")
        proc = self.check(TOTALS + "\n", CHECK_MAX_S="3600", STUB_JUMP="900",
                          STUB_PAUSE="1", BASH_ENV=str(hook))
        self.assertEqual(proc.returncode, 124, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        i = next(i for i, line in enumerate(lines)
                 if "past CHECK_MAX_S=3600" in line)
        self.assertEqual(lines[i + 1:i + 3],
                         ["Machine sleep (timeout): 900.0s", CPU_LINE])
        self.assertEqual(self.ps_calls.read_text().splitlines(), ["snapshot"])

    def test_success_keeps_a_timeout_report_from_before_the_retry(self):
        timeout = ("[run_tests] timed out after 30s (test_a.X)\n"
                   "Machine sleep (timeout): 900.0s\n" + CPU_LINE + "\n")
        log = FLAKY_LOG.replace("lost a race\n", "lost a race\n"
                                "Machine sleep (flaky): 900.0s\n"
                                + CPU_LINE + "\n")
        proc = self.check(timeout + log)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(timeout, proc.stdout)
        self.assertIn("lost a race\nMachine sleep (flaky): 900.0s\n"
                      + CPU_LINE, proc.stdout)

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
